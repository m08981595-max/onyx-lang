#!/usr/bin/env python3
"""Minimal ONYX language server (milestone 5, slice 5.3 preparation).

`onx lsp` speaks JSON-RPC 2.0 over stdio with Content-Length
framing.  The declared scope is exactly what is implemented --
nothing else is advertised in the initialize result:

* initialize / initialized / shutdown / exit, with the LSP
  lifecycle rules (requests before initialize get -32002,
  requests after shutdown get -32600, exit is 0 only after
  shutdown, 1 otherwise);
* textDocument/didOpen / didChange / didClose / didSave with
  full-document sync (ranged changes are also applied, so a
  client that sends them anyway is not silently desynced);
* textDocument/publishDiagnostics from the same check core as
  `onx check` (5.0 diagnostics, 5.1 collect mode and prover
  budget): stable ONX- code in the `code` field, English/Arabic
  message and fix, related information, unproven contracts as
  warnings, the same 50-diagnostic cap with ONX-W8003 last.
  Diagnostics are grouped by file, so an error in an imported
  sibling is published on that sibling's URI, and editing an
  open helper re-checks the open documents that import it.
  Ownership of a URI's diagnostics is reference-counted by
  contribution: what is published is the union over every open
  entry reporting on it, so one importer dropping a broken
  sibling cannot clear diagnostics another importer still
  reports, and closing the last owner clears them.
  Unsaved text of every open document is what gets checked
  (source overrides), never the stale bytes on disk;
* textDocument/hover: signature with types, contracts (with
  their check status when known) and the attached comment
  documentation for a function/struct/enum defined locally or
  in an imported module; null for builtins and unknown names;
* textDocument/definition: the definition name range, locally
  and in an imported sibling module (qualified `mod.name`,
  `from mod import name`, aliases, enum variants); null for
  builtins and unknown names -- never an invented location.
  Resolution follows the syntactic context of the occurrence,
  not the bare name: keyword-argument names, struct field and
  enum variant declarations, parameters and locals shadowing
  a definition or module all answer null.

A malformed message (bad JSON however deeply nested, a bad
header block with a known Content-Length within the size
limit) is answered with a parse error, its declared body is
consumed, and the session continues.  A header block whose
frame boundary is unknowable or unusable -- conflicting,
non-numeric or missing Content-Length, a digit string whose
value is astronomically over the limit, or a malformed block
declaring an over-limit length -- ends the session cleanly
after the parse error instead of desyncing silently and
swallowing the next frame.  Leading zeros in Content-Length
are ordinary digits: 5000 zeros and a 2 is a 2-byte body.

Positions are converted between the compiler's 1-based Unicode
scalar columns and the negotiated LSP position encoding
(utf-16 by default; utf-8 / utf-32 when the client offers only
those), so Arabic text and astral characters land correctly.

Out of scope for 1.0, and not advertised: completion, rename,
code actions, references, formatting over LSP, workspace
symbols, watched-files registration.  Hover/definition work on
plain and module-qualified names, not on names inside strings,
comments or f-string fields, and not on local variables.

This slice is local preparation: it is tested by an automated
LSP client in tests/test_lsp.py.  A real-editor run on Windows
and Linux (acceptance criterion 4 of slice 5.3) is still owed;
no editor support is claimed until that evidence exists.
"""
import bisect
import codecs
import contextlib
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

MAX_MESSAGE_BYTES = 32 * 1024 * 1024
MAX_HEADER_LINE = 8192
MAX_HEADERS = 64
DIAGNOSTIC_LIMIT = 50


def _length_key(value):
    """Comparison key for a raw Content-Length value: leading
    zeros spell the same number, so 0002 and 2 do not conflict."""
    if value.isdigit():
        return value.lstrip(b"0") or b"0"
    return value


def _parse_content_length(raw):
    """(length, astronomical) for a digits-only header value.

    The value is read from its significant digits only: int()
    on a 5000-digit header raises ValueError (Python's digit
    conversion limit) and used to kill the server, and 5000
    zeros followed by a 2 is a perfectly good 2-byte body.
    More significant digits than the size limit has means the
    declared body is astronomically over the limit -- no body
    the client can actually send satisfies it, so the frame
    boundary is unusable, reported as astronomical.
    """
    significant = raw.lstrip(b"0") or b"0"
    if len(significant) > len(str(MAX_MESSAGE_BYTES)):
        return None, True
    return int(significant), False

# JSON-RPC / LSP error codes used by this server.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
SERVER_NOT_INITIALIZED = -32002
REQUEST_CANCELLED = -32800


# ---------------------------------------------------------------------------
# Position encoding conversion.
#
# The compiler counts columns in Unicode scalars (1-based, a leading
# BOM excluded).  LSP counts `character` in the negotiated encoding:
# UTF-16 code units by default.  Arabic letters are one UTF-16 unit
# each, combining marks one each, astral characters two; in UTF-8
# the same text counts bytes.  Every conversion goes through the
# actual line text, never through a byte/scalar shortcut.
# ---------------------------------------------------------------------------

_LINE_BREAK_RE = re.compile(r"\r\n|\r|\n")


def split_lines(text):
    """Line contents without breaks; a trailing break leaves a
    final empty line, as LSP positions see the document.

    Only LF/CRLF/CR break a line (not the extra Unicode line
    boundaries str.splitlines would split on, which the compiler
    does not treat as breaks).  The regex split runs in C: the
    old character loop made every diagnostic on a large file pay
    a full-document scan.
    """
    return _LINE_BREAK_RE.split(text)


def _char_units(ch, encoding):
    if encoding == "utf-8":
        try:
            return len(ch.encode("utf-8", "surrogateescape"))
        except UnicodeEncodeError:
            # A lone surrogate outside the surrogateescape range
            # (a client sent \ud800 in JSON): count its 3-byte
            # CESU-8 form instead of raising into the session.
            return 3
    if encoding == "utf-32":
        return 1
    return 2 if ord(ch) > 0xFFFF else 1


def units_len(text, encoding):
    """Encoding units in `text`, counted by the C encoder.

    The old per-character Python sum made every diagnostic on
    one very long line (300k Arabic characters, 49 errors)
    re-scan the whole line prefix in Python, twice per range:
    ~5s before publishing.  Encoding is the same count in C.
    """
    if encoding == "utf-32":
        return len(text)
    if encoding == "utf-8":
        try:
            return len(text.encode("utf-8", "surrogateescape"))
        except UnicodeEncodeError:
            return sum(_char_units(ch, encoding) for ch in text)
    # utf-16: surrogatepass keeps a lone surrogate at one unit,
    # exactly as _char_units counts it; astral characters are
    # two units.
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def scalar_index_from_units(line, units, encoding):
    """Scalar index in `line` for an LSP `character` count.

    A count landing inside a multi-unit character (the middle of
    a surrogate pair or a UTF-8 sequence) clamps to that
    character's start; a count past the end clamps to the end.
    The conversion encodes/decodes in C: a character loop over
    a 300k-character line made hover on that line quadratic
    with the diagnostics already published for it.
    """
    if units <= 0:
        return 0
    if encoding == "utf-32":
        return min(units, len(line))
    if encoding == "utf-8":
        try:
            encoded = line.encode("utf-8", "surrogateescape")
        except UnicodeEncodeError:
            encoded = None
        if encoded is not None:
            if units >= len(encoded):
                return len(line)
            # An incremental decoder buffers a trailing partial
            # sequence instead of emitting it, which is exactly
            # the clamp to that character's start; bytes that
            # came from surrogateescape round-trip as one scalar.
            decoder = codecs.getincrementaldecoder(
                "utf-8")("surrogateescape")
            return len(decoder.decode(encoded[:units], False))
    else:  # utf-16
        encoded = line.encode("utf-16-le", "surrogatepass")
        if units * 2 >= len(encoded):
            return len(line)
        decoded = encoded[:units * 2].decode(
            "utf-16-le", "surrogatepass")
        if decoded and 0xD800 <= ord(decoded[-1]) <= 0xDBFF:
            # The count may land between the halves of a pair
            # (clamp to the character's start) or just after a
            # genuine lone high surrogate (keep it): the next
            # unit being a low surrogate decides.
            following = int.from_bytes(
                encoded[units * 2:units * 2 + 2], "little")
            if 0xDC00 <= following <= 0xDFFF:
                return len(decoded) - 1
        return len(decoded)
    total = 0
    for index, ch in enumerate(line):
        width = _char_units(ch, encoding)
        if total + width > units:
            return index
        total += width
    return len(line)


def position_to_scalar(lines, position, encoding):
    """(line_index, scalar_index) for an LSP position, or None."""
    if not isinstance(position, dict):
        return None
    line = position.get("line")
    character = position.get("character")
    if not isinstance(line, int) or isinstance(line, bool):
        return None
    if not isinstance(character, int) or isinstance(character, bool):
        return None
    if line < 0 or character < 0 or line >= len(lines):
        return None
    return line, scalar_index_from_units(lines[line], character,
                                         encoding)


def scalar_to_position(lines, line_index, scalar_index, encoding):
    line_index = max(0, min(line_index, len(lines) - 1))
    text = lines[line_index]
    scalar_index = max(0, min(scalar_index, len(text)))
    return {"line": line_index,
            "character": units_len(text[:scalar_index], encoding)}


# ---------------------------------------------------------------------------
# URI <-> path.
# ---------------------------------------------------------------------------

def uri_to_path(uri):
    """Filesystem path for a file:// URI, else None (untitled:,
    in-memory schemes and the like have no path; imports from
    such a document resolve against the workspace root)."""
    if not isinstance(uri, str):
        return None
    try:
        parts = urllib.parse.urlsplit(uri)
    except ValueError:
        return None
    if parts.scheme != "file":
        return None
    if parts.netloc and parts.netloc.lower() != "localhost":
        # UNC share: file://server/share/file.onx.  Percent
        # escapes are decoded exactly once, here: a directory
        # literally named "a%20b" arrives as "a%2520b" and must
        # stay "a%20b", never become "a b" (a different file).
        path = urllib.parse.unquote(parts.path)
        if os.name == "nt":
            return "\\\\" + parts.netloc + path.replace("/", "\\")
        return "//" + parts.netloc + path
    # url2pathname percent-decodes itself; unquoting before it
    # decoded twice and resolved a%2520b to the wrong directory.
    return urllib.request.url2pathname(parts.path)


def path_to_uri(path):
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\"):
        rest = absolute[2:].replace("\\", "/")
        return "file://" + "/".join(
            urllib.parse.quote(part) for part in rest.split("/"))
    return "file://" + urllib.request.pathname2url(absolute)


def _path_key(path):
    if not path:
        return ""
    return os.path.normcase(os.path.realpath(path))


# ---------------------------------------------------------------------------
# Symbols: a lightweight index over the entry document and the
# modules it imports (transitively), built from the frontend IR.
# It is independent of the type checker, so hover/definition keep
# working in a file that currently has type errors; when the last
# check of the document produced a compiler, its inferred types
# and contract statuses enrich the hover text.
# ---------------------------------------------------------------------------

class Symbol:
    def __init__(self, kind, name, record, node):
        self.kind = kind          # function | struct | enum
        self.name = name          # name as defined in its module
        self.record = record      # owning ModuleRecord
        self.node = node


class ModuleRecord:
    def __init__(self, path, uri, text, from_open_document=False):
        self.path = path          # filesystem path or None
        self.uri = uri
        self.text = text
        self.lines = split_lines(text)
        self.own = {}             # name -> Symbol
        self.alias_map = {}       # local alias -> ModuleRecord
        self.from_map = {}        # local name -> (record, orig name)
        self.module_words = {}    # module name as written -> record
        self.tree = None
        self.parse_error = None
        # True when `text` is the client's open-document text
        # (a leading BOM is then a real character in the
        # editor); False for bytes read from disk, where the
        # editor strips the BOM when it opens the file, so
        # positions into this record must not count it.
        self.from_open_document = from_open_document
        # Occurrence context for hover/definition (entry only):
        # name/keyword/arg/alias positions and bound-name scopes,
        # so resolution follows the syntactic context of the
        # occurrence, never the bare name alone.
        self.context = None


class LspServer:
    def __init__(self, onyx, instream, outstream, errstream=None):
        self.onyx = onyx
        self.instream = instream
        self.outstream = outstream
        self.errstream = errstream or sys.stderr
        self.state = "uninitialized"   # -> running -> shutdown
        self.encoding = "utf-16"
        self.root_path = None
        self.documents = {}            # uri -> document dict
        self.document_order = []       # uris in open order
        self.published = {}            # uri -> (version, payload)
        # uri -> {owner uri: [diagnostic]}: every open entry
        # that reports diagnostics on a URI owns a contribution;
        # what is published is the union, so one importer
        # dropping a broken sibling cannot clear diagnostics
        # another importer still reports, and closing the last
        # owner clears them instead of leaving them orphaned.
        self.diag_contributions = {}
        self.cancelled = set()
        self.exit_code = None
        self.framing_fatal = False

    # -- transport ---------------------------------------------------

    def log(self, message):
        try:
            print(f"onx lsp: {message}", file=self.errstream,
                  flush=True)
        except Exception:
            pass

    def send(self, payload):
        try:
            body = json.dumps(payload, ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8")
        except UnicodeEncodeError:
            # A lone surrogate in a client-supplied id or document
            # text cannot be UTF-8 encoded raw; escaped JSON
            # carries it exactly and the session survives.
            body = json.dumps(payload, ensure_ascii=True,
                              separators=(",", ":")).encode("ascii")
        header = (f"Content-Length: {len(body)}\r\n\r\n"
                  .encode("ascii"))
        self.outstream.write(header + body)
        self.outstream.flush()

    def send_result(self, request_id, result):
        self.send({"jsonrpc": "2.0", "id": request_id,
                   "result": result})

    def send_error(self, request_id, code, message):
        self.send({"jsonrpc": "2.0", "id": request_id,
                   "error": {"code": code, "message": message}})

    def notify(self, method, params):
        self.send({"jsonrpc": "2.0", "method": method,
                   "params": params})

    def log_message(self, message):
        """window/logMessage: a malformed notification must not
        vanish silently, and a notification has no response
        channel of its own."""
        self.log(message)
        if self.state == "running":
            try:
                self.notify("window/logMessage",
                            {"type": 1, "message": f"onx lsp: {message}"})
            except Exception:
                pass

    def read_message(self):
        """One framed message as bytes, or None at end of stream.

        A malformed header block whose Content-Length is still
        known and within the size limit is answered with a
        parse error, the declared body is consumed, and reading
        continues with the next header block: one malformed
        message does not kill the server.  A block whose frame
        boundary is unknowable or unusable -- conflicting,
        non-numeric or missing Content-Length, a digit string
        whose value is astronomically over the limit, or a
        malformed block declaring an over-limit length (its
        body cannot be consumed without swallowing whatever
        follows) -- answers a parse error and ends the session
        cleanly instead of claiming it continues while desynced.
        Identical duplicate Content-Length headers are accepted
        (leading zeros do not make two values conflict), and a
        long run of leading zeros is just the small number it
        spells: the value is read from its significant digits,
        never by int() on thousands of digits, whose conversion
        limit used to kill the server with a traceback.
        EOF in the middle of a body ends the session (the client
        went away; there is nobody left to answer).
        """
        while True:
            headers = {}
            malformed = None
            conflicting = False
            header_count = 0
            while True:
                line = self.instream.readline(MAX_HEADER_LINE + 2)
                if not line:
                    return None
                if len(line) > MAX_HEADER_LINE:
                    malformed = "header line too long"
                    header_count += 1
                    # Consume the rest of this physical line.
                    while line and not line.endswith(b"\n"):
                        line = self.instream.readline(
                            MAX_HEADER_LINE + 2)
                    continue
                stripped = line.strip()
                if not stripped:
                    break
                header_count += 1
                if header_count > MAX_HEADERS:
                    malformed = "too many headers"
                if b":" not in stripped:
                    malformed = f"malformed header line {stripped!r}"
                    continue
                name, _, value = stripped.partition(b":")
                name = name.strip().lower()
                value = value.strip()
                if name == b"content-length":
                    if name in headers and _length_key(
                            headers[name]) != _length_key(value):
                        conflicting = True
                    headers.setdefault(name, value)
                # Content-Type and unknown headers are ignored,
                # as the base protocol requires.
            raw_length = headers.get(b"content-length")
            # Digits only: int() would also accept "8_3", "+8"
            # and "-8", none of which is a Content-Length.
            length = None
            astronomical = False
            if raw_length is not None and raw_length.isdigit():
                length, astronomical = _parse_content_length(
                    raw_length)
            if conflicting or astronomical or (
                    raw_length is not None and length is None):
                if conflicting:
                    detail = "conflicting Content-Length headers"
                elif astronomical:
                    detail = (
                        "Content-Length declares a body "
                        "astronomically over the "
                        f"{MAX_MESSAGE_BYTES}-byte limit")
                else:
                    detail = ("Content-Length is not a number: "
                              f"{raw_length!r}")
                self.send_error(
                    None, PARSE_ERROR,
                    f"ONX-E9001: {detail}; the frame boundary is "
                    "unknowable, so the session ends instead of "
                    "desyncing silently")
                self.framing_fatal = True
                return None
            if malformed is not None or raw_length is None:
                if length is None:
                    # No usable length: whatever body follows
                    # cannot be told apart from the next header
                    # block, so continuing would desync and
                    # swallow the next frame.  End cleanly.
                    self.send_error(
                        None, PARSE_ERROR,
                        "ONX-E9001: malformed LSP header block "
                        f"({malformed or 'missing Content-Length'}"
                        "); the frame boundary is unknowable, so "
                        "the session ends instead of desyncing "
                        "silently")
                    self.framing_fatal = True
                    return None
                if length > MAX_MESSAGE_BYTES:
                    # A malformed block declaring an over-limit
                    # body: consuming the declared length would
                    # swallow the next frame as body, and not
                    # consuming it desyncs the same way.  End
                    # cleanly after the parse error.
                    self.send_error(
                        None, PARSE_ERROR,
                        "ONX-E9001: malformed LSP header block "
                        f"({malformed}) with a declared length of "
                        f"{length} bytes over the "
                        f"{MAX_MESSAGE_BYTES}-byte limit; the "
                        "session ends instead of desyncing "
                        "silently")
                    self.framing_fatal = True
                    return None
                self.send_error(
                    None, PARSE_ERROR,
                    "ONX-E9001: malformed LSP header block "
                    f"({malformed}); message discarded, server "
                    "continues")
                # Still consume the declared body so the next
                # header block starts at a frame boundary.
                if not self._discard(length):
                    return None
                continue
            if length > MAX_MESSAGE_BYTES:
                self.send_error(
                    None, PARSE_ERROR,
                    f"ONX-E9001: message of {length} bytes exceeds "
                    f"the {MAX_MESSAGE_BYTES}-byte limit; discarded, "
                    "server continues")
                if not self._discard(length):
                    return None
                continue
            body = self._read_exactly(length)
            if body is None:
                return None
            return body

    def _read_exactly(self, length):
        chunks = []
        remaining = length
        while remaining > 0:
            chunk = self.instream.read(min(remaining, 65536))
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _discard(self, length):
        remaining = length
        while remaining > 0:
            chunk = self.instream.read(min(remaining, 65536))
            if not chunk:
                return False
            remaining -= len(chunk)
        return True

    def serve(self):
        while self.exit_code is None:
            body = self.read_message()
            if body is None:
                # EOF: clean only if shutdown was received; a
                # framing-fatal header block is never clean.
                if self.framing_fatal:
                    return 1
                return 0 if self.state == "shutdown" else 1
            try:
                message = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError,
                    RecursionError) as e:
                # RecursionError: JSON nested deeper than the
                # parser stack (e.g. [[[...]]] x10000) is one
                # malformed message, not a server death.
                self.send_error(
                    None, PARSE_ERROR,
                    f"ONX-E9001: message is not valid JSON ({e}); "
                    "discarded, server continues")
                continue
            try:
                self.handle(message)
            except (BrokenPipeError, ConnectionResetError):
                return 1
            except Exception as e:  # noqa: BLE001 - server must live
                self.log(f"internal error handling message: {e!r}")
                request_id = message.get("id") \
                    if isinstance(message, dict) else None
                if isinstance(message, dict) and "id" in message \
                        and "method" in message:
                    try:
                        self.send_error(
                            request_id, INTERNAL_ERROR,
                            f"ONX-E9001: internal language-server "
                            f"error: {type(e).__name__}: {e}")
                    except Exception:
                        return 1
        return self.exit_code

    # -- dispatch ------------------------------------------------------

    def handle(self, message):
        if not isinstance(message, dict) \
                or not isinstance(message.get("method"), str):
            request_id = message.get("id") \
                if isinstance(message, dict) else None
            if isinstance(request_id, bool):
                request_id = None
            self.send_error(
                request_id, INVALID_REQUEST,
                "ONX-E9001: not a JSON-RPC request or notification "
                "(an object with a string method is required)")
            return
        method = message["method"]
        params = message.get("params")
        is_request = "id" in message
        request_id = message.get("id")
        if is_request and (isinstance(request_id, bool)
                           or not isinstance(request_id,
                                             (str, int, type(None)))):
            self.send_error(None, INVALID_REQUEST,
                            "ONX-E9001: request id must be a string, "
                            "number or null")
            return
        if method == "exit" and not is_request:
            self.exit_code = 0 if self.state == "shutdown" else 1
            return
        if self.state == "uninitialized":
            if method == "initialize" and is_request:
                self._initialize(request_id, params)
            elif is_request:
                self.send_error(
                    request_id, SERVER_NOT_INITIALIZED,
                    "ONX-E9001: server not initialized; send "
                    "initialize first")
            # Notifications before initialize (other than exit,
            # handled above) are dropped, per the base protocol.
            return
        if self.state == "shutdown":
            if is_request:
                self.send_error(
                    request_id, INVALID_REQUEST,
                    "ONX-E9001: server is shut down; only the exit "
                    "notification is accepted now")
            return
        if is_request and request_id in self.cancelled:
            self.cancelled.discard(request_id)
            self.send_error(request_id, REQUEST_CANCELLED,
                            "request cancelled by the client")
            return
        handler = {
            "initialize": self._initialize_again,
            "shutdown": self._shutdown,
            "textDocument/hover": self._hover,
            "textDocument/definition": self._definition,
        }.get(method)
        if handler is not None:
            if not is_request:
                self.log_message(
                    f"{method} is a request, not a notification; "
                    "ignored")
                return
            handler(request_id, params)
            return
        notification = {
            "initialized": lambda p: None,
            "textDocument/didOpen": self._did_open,
            "textDocument/didChange": self._did_change,
            "textDocument/didClose": self._did_close,
            "textDocument/didSave": self._did_save,
            "$/cancelRequest": self._cancel,
            "$/setTrace": lambda p: None,
            "workspace/didChangeConfiguration": lambda p: None,
            "workspace/didChangeWatchedFiles": lambda p: None,
        }.get(method)
        if notification is not None:
            if is_request:
                self.send_error(
                    request_id, METHOD_NOT_FOUND,
                    f"ONX-E9001: {method} is a notification, not a "
                    "request this server answers")
                return
            try:
                notification(params)
            except Exception as e:  # noqa: BLE001
                self.log_message(
                    f"internal error in {method}: "
                    f"{type(e).__name__}: {e} (ONX-E9001)")
            return
        if is_request:
            self.send_error(
                request_id, METHOD_NOT_FOUND,
                f"ONX-E9001: method not supported by onx lsp: "
                f"{method} (supported: hover, definition, "
                "diagnostics via didOpen/didChange)")
        # Unknown notifications are ignored, per the base protocol.

    def _cancel(self, params):
        if not isinstance(params, dict) or "id" not in params:
            return
        request_id = params["id"]
        # Only a real request id can be cancelled: True and 1.0
        # hash-equal 1 in Python and would cancel request 1,
        # and an unhashable id must not raise here.
        if isinstance(request_id, bool) \
                or not isinstance(request_id, (str, int)):
            self.log_message(
                f"$/cancelRequest with a non-request id "
                f"{request_id!r}; ignored")
            return
        if len(self.cancelled) < 1024:
            self.cancelled.add(request_id)

    # -- lifecycle -----------------------------------------------------

    def _initialize(self, request_id, params):
        if not isinstance(params, dict):
            params = {}
        general = params.get("capabilities", {})
        if isinstance(general, dict):
            general = general.get("general", {})
        offered = general.get("positionEncodings") \
            if isinstance(general, dict) else None
        if isinstance(offered, list) and offered:
            for candidate in ("utf-16", "utf-8", "utf-32"):
                if candidate in offered:
                    self.encoding = candidate
                    break
            else:
                # The client offered encodings and none is one
                # this server speaks: answering with an encoding
                # it did not offer would desync every position.
                # Refuse initialize (state stays uninitialized,
                # so the client can retry with a supported
                # encoding) instead of inventing agreement.
                self.send_error(
                    request_id, INVALID_PARAMS,
                    "ONX-E9001: no supported position encoding in "
                    f"{offered!r}; this server speaks utf-16, "
                    "utf-8 and utf-32")
                return
        root_uri = params.get("rootUri")
        folders = params.get("workspaceFolders")
        if not root_uri and isinstance(folders, list) and folders:
            first = folders[0]
            if isinstance(first, dict):
                root_uri = first.get("uri")
        # rootPath is a deprecated string path; a non-string
        # value (123, a list) is ignored, never stored: storing
        # it poisoned every later path join, so an untitled
        # document importing a sibling lost its diagnostics to
        # a TypeError instead of publishing them.
        root_path = params.get("rootPath")
        self.root_path = uri_to_path(root_uri) or (
            root_path if isinstance(root_path, str) and root_path
            else None)
        self.state = "running"
        self.send_result(request_id, {
            "capabilities": {
                "positionEncoding": self.encoding,
                "textDocumentSync": {
                    "openClose": True,
                    "change": 1,       # Full
                    "save": {"includeText": False},
                },
                "hoverProvider": True,
                "definitionProvider": True,
            },
            "serverInfo": {"name": "onx-lsp",
                           "version": self.onyx.VERSION},
        })

    def _initialize_again(self, request_id, params):
        self.send_error(request_id, INVALID_REQUEST,
                        "ONX-E9001: initialize was already received; "
                        "one initialize per session")

    def _shutdown(self, request_id, params):
        self.state = "shutdown"
        self.send_result(request_id, None)

    # -- documents -----------------------------------------------------

    def _document_params(self, params, method):
        """(uri, text_document) or (None, None) after logging."""
        if not isinstance(params, dict):
            self.log_message(f"{method}: params must be an object; "
                             "ignored")
            return None, None
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict) \
                or not isinstance(text_document.get("uri"), str):
            self.log_message(f"{method}: textDocument.uri is "
                             "required; ignored")
            return None, None
        return text_document["uri"], text_document

    def _did_open(self, params):
        uri, text_document = self._document_params(params, "didOpen")
        if uri is None:
            return
        text = text_document.get("text")
        if not isinstance(text, str):
            self.log_message("didOpen: textDocument.text must be a "
                             "string; ignored")
            return
        version = text_document.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            version = None
        if uri not in self.documents:
            self.document_order.append(uri)
        self.documents[uri] = {
            "uri": uri,
            "path": uri_to_path(uri),
            "text": text,
            "version": version,
            "reached": set(),
            "compiler": None,
            "contract_status": {},
            "index": None,
            "analyzed_version": object(),
        }
        self._analyze_with_dependents(uri)

    def _did_change(self, params):
        uri, text_document = self._document_params(params, "didChange")
        if uri is None:
            return
        document = self.documents.get(uri)
        if document is None:
            self.log_message(f"didChange for a document that is not "
                             f"open ({uri}); ignored")
            return
        version = text_document.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            version = None
        if version is not None and document["version"] is not None \
                and version <= document["version"]:
            # A stale version must never overwrite newer text or
            # publish diagnostics for text the client has moved
            # past.
            self.log_message(
                f"didChange with stale version {version} "
                f"(current {document['version']}) for {uri}; ignored")
            return
        changes = params.get("contentChanges")
        if not isinstance(changes, list) or not changes:
            self.log_message("didChange: contentChanges must be a "
                             "non-empty list; ignored")
            return
        text = document["text"]
        for change in changes:
            if not isinstance(change, dict) \
                    or not isinstance(change.get("text"), str):
                self.log_message("didChange: every change needs a "
                                 "text string; whole change ignored")
                return
            change_range = change.get("range")
            if change_range is None:
                text = change["text"]
            else:
                applied = self._apply_ranged_change(
                    text, change_range, change["text"])
                if applied is None:
                    self.log_message(
                        "didChange: ranged change does not fit the "
                        "current text; whole change ignored, text "
                        "kept as it was")
                    return
                text = applied
        document["text"] = text
        if version is not None:
            document["version"] = version
        self._analyze_with_dependents(uri)

    def _apply_ranged_change(self, text, change_range, replacement):
        if not isinstance(change_range, dict):
            return None
        lines = split_lines(text)
        start = position_to_scalar(lines, change_range.get("start"),
                                   self.encoding)
        end = position_to_scalar(lines, change_range.get("end"),
                                 self.encoding)
        if start is None or end is None or end < start:
            return None
        offsets = []
        offset = 0
        for line in lines:
            offsets.append(offset)
            offset += len(line)
            # Skip the break that follows this line in the text.
            rest = text[offset:offset + 2]
            if rest.startswith("\r\n"):
                offset += 2
            elif rest[:1] in ("\r", "\n"):
                offset += 1
        start_offset = offsets[start[0]] + start[1]
        end_offset = offsets[end[0]] + end[1]
        return text[:start_offset] + replacement + text[end_offset:]

    def _did_close(self, params):
        uri, _td = self._document_params(params, "didClose")
        if uri is None:
            return
        document = self.documents.pop(uri, None)
        if uri in self.document_order:
            self.document_order.remove(uri)
        if document is None:
            return
        # Drop this entry's diagnostic contributions everywhere:
        # a sibling only it reported on clears instead of staying
        # published with no open owner, and the closed URI itself
        # republishes whatever other open entries still report
        # on it (usually nothing: an explicit empty list).
        affected = [target for target, owners
                    in self.diag_contributions.items()
                    if uri in owners]
        for target in affected:
            del self.diag_contributions[target][uri]
            if not self.diag_contributions[target]:
                del self.diag_contributions[target]
        # Documents that imported it now see the on-disk text.
        # Re-analyze them before publishing anything, so no
        # intermediate union computed from the closed document's
        # unsaved text is ever published.
        dependents = []
        if document["path"]:
            key = _path_key(document["path"])
            for other_uri in list(self.document_order):
                other = self.documents.get(other_uri)
                if other is not None and key in other["reached"]:
                    dependents.append(other)
        self._analyze_batch(dependents,
                            extra_affected=set(affected) | {uri},
                            force_uris={uri})

    def _did_save(self, params):
        uri, _td = self._document_params(params, "didSave")
        if uri is None:
            return
        document = self.documents.get(uri)
        if document is None:
            return
        text = params.get("text") if isinstance(params, dict) else None
        if isinstance(text, str) and text != document["text"]:
            # includeText is declared false; a client that sends
            # the text anyway is taken at its word.
            document["text"] = text
            self._analyze_with_dependents(uri)
        else:
            # The saved bytes (and any sibling saved with them)
            # may differ from what the last check read from disk.
            self._analyze_and_publish(document)

    def _analyze_with_dependents(self, uri):
        """Analyze `uri` and every other open document whose
        last check reached this document's file (an unsaved
        helper edit changes the importer's diagnostics too),
        publishing only the final unions: an intermediate union
        would republish a dependent's stale contribution under
        the edited document's new version."""
        document = self.documents.get(uri)
        if document is None:
            return
        batch = [document]
        if document["path"]:
            key = _path_key(document["path"])
            for other_uri in list(self.document_order):
                if other_uri == uri:
                    continue
                other = self.documents.get(other_uri)
                if other is not None and key in other["reached"]:
                    batch.append(other)
        self._analyze_batch(batch)

    # -- analysis: the check core over in-memory text ------------------

    def _open_overrides(self):
        overrides = {}
        for document in self.documents.values():
            if document["path"]:
                overrides[os.path.realpath(document["path"])] = \
                    document["text"]
        return overrides

    def _open_document_for_path(self, path):
        key = _path_key(path)
        for uri in self.document_order:
            document = self.documents.get(uri)
            if document is not None and document["path"] \
                    and _path_key(document["path"]) == key:
                return document
        return None

    def _analyze_and_publish(self, document):
        self._analyze_batch([document])

    def _analyze_batch(self, documents, extra_affected=(),
                       force_uris=()):
        """Analyze each document, replace all their diagnostic
        contributions, then publish each affected URI's union
        once.  A URI an entry previously reported on and no
        longer does loses that entry's contribution (fixed
        sibling errors clear), but a URI another open entry
        still reports on keeps that entry's diagnostics --
        ownership is reference-counted by contribution, never
        cleared by one owner leaving."""
        affected = set(extra_affected)
        for document in documents:
            grouped, reached = self._analyze(document)
            document["reached"] = reached
            owner = document["uri"]
            previous = {target for target, owners
                        in self.diag_contributions.items()
                        if owner in owners}
            for uri in previous - set(grouped):
                del self.diag_contributions[uri][owner]
                if not self.diag_contributions[uri]:
                    del self.diag_contributions[uri]
                affected.add(uri)
            for uri, diagnostics in grouped.items():
                self.diag_contributions.setdefault(uri, {})[owner] \
                    = diagnostics
                affected.add(uri)
        for uri in sorted(affected):
            self._publish_union(uri, force=uri in force_uris)

    def _publish_union(self, uri, force=False):
        """Publish the union of every owner's diagnostics for
        `uri`, deduplicated, in owner open order."""
        owners = self.diag_contributions.get(uri, {})
        ordered = [owner for owner in self.document_order
                   if owner in owners]
        ordered += sorted(owner for owner in owners
                          if owner not in ordered)
        diagnostics = []
        seen = set()
        for owner in ordered:
            for diag in owners[owner]:
                key = json.dumps(diag, ensure_ascii=False,
                                 sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    diagnostics.append(diag)
        document = self.documents.get(uri)
        version = document["version"] if document else None
        payload = json.dumps(diagnostics, ensure_ascii=False,
                             sort_keys=True)
        if not force \
                and self.published.get(uri) == (version, payload):
            return
        self.published[uri] = (version, payload)
        params = {"uri": uri, "diagnostics": diagnostics}
        if version is not None:
            params["version"] = version
        self.notify("textDocument/publishDiagnostics", params)

    def _analyze(self, document):
        """({uri: [LSP diagnostic]}, reached path keys).

        Runs the same compiler configuration as `onx check`:
        collect mode, check mode, the declared 0.2s prover
        budget, embedded tests not run, nothing written, rustc
        never invoked.  Unproven contracts are warnings, exactly
        as in check; a broken contract is an error diagnostic.
        """
        onyx = self.onyx
        entry_path = document["path"]
        base_dir = os.path.dirname(os.path.abspath(entry_path)) \
            if entry_path else (self.root_path or os.getcwd())
        errors = []
        warnings = []
        compiler = None
        contract_status = {}
        reached = set()
        if entry_path:
            reached.add(_path_key(entry_path))
        saved_sink = onyx._diag_sink
        onyx._diag_sink = None
        try:
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    compiler = onyx.Compiler(
                        document["text"],
                        base_dir=base_dir,
                        contract_budget=
                        onyx.CHECK_CONTRACT_BUDGET_SECONDS,
                        collect_errors=True,
                        check_mode=True,
                        source_overrides=self._open_overrides())
                except onyx.OnyxError as e:
                    collected = list(getattr(
                        e, "_onyx_collected_errors", []))
                    errors = collected + [e] \
                        if all(item is not e for item in collected) \
                        else collected
                    reached.update(
                        _path_key(p) for p in getattr(
                            e, "_onyx_attempted_files", ()))
                if compiler is not None:
                    reached.update(
                        _path_key(p) for p in
                        list(compiler._module_files)
                        + list(compiler._attempted_module_files))
                    entries = onyx._check_contract_entries(
                        compiler, entry_path or document["uri"])
                    for _key, status, diag in entries or []:
                        if status == "unproven" and diag is not None:
                            warnings.append(diag)
                    contract_status = self._contract_status_map(
                        compiler, entry_path)
                    try:
                        compiler.validate()
                    except onyx.OnyxError as e:
                        compiler._collect_error(e)
                    errors = list(compiler.collected_errors)
        except Exception as e:  # noqa: BLE001 - report, never die
            self.log(f"check core failed for {document['uri']}: {e!r}")
            errors = [onyx.OnyxError(
                f"internal compiler error: {type(e).__name__}: {e} "
                "(this is a compiler bug; please report it with "
                "the source file)",
                code="ONX-E9001", file=entry_path)]
            compiler = None
        finally:
            onyx._diag_sink = saved_sink
        document["compiler"] = compiler
        document["contract_status"] = contract_status
        document["analyzed_version"] = document["version"]
        document["index"] = None

        # Deduplicate one cause reached twice, cap at the same
        # 50 diagnostics as check (errors before warnings, the
        # truncation diagnostic last).
        seen = set()
        unique_errors = []
        for error in errors:
            key = onyx._check_dedup_key(error)
            if key not in seen:
                seen.add(key)
                unique_errors.append(error)
        error_diags = [error.diagnostic for error in unique_errors]
        for diag in error_diags + warnings:
            if diag.file is None:
                diag.file = entry_path
        def order(diag):
            return (diag.file or "", diag.line or 0, diag.col or 0,
                    diag.code, diag.message_en)
        priority = sorted(error_diags, key=order) \
            + sorted(warnings, key=order)
        truncation = None
        if len(priority) > DIAGNOSTIC_LIMIT:
            shown = priority[:DIAGNOSTIC_LIMIT - 1]
            dropped = len(priority) - len(shown)
            en = (f"diagnostic list truncated: showing "
                  f"{len(shown)} of {len(priority)} diagnostics; "
                  f"{dropped} dropped")
            ar = (f"قائمة التشخيصات اتقصّت: معروض {len(shown)} من "
                  f"{len(priority)} تشخيص؛ {dropped} اتحذف من العرض")
            truncation = self.onyx.diagnostics.make_diagnostic(
                en, code="ONX-W8003",
                data={"shown": len(shown), "dropped": dropped},
                message_en=en, message_ar=ar)
            truncation.file = entry_path
        else:
            shown = priority
        shown = sorted(shown, key=order)
        if truncation is not None:
            shown = shown + [truncation]

        grouped = {document["uri"]: []}
        # One split (and at most one disk read) per source file
        # for the whole batch: converting each diagnostic used
        # to re-split the entire file, which made 49 diagnostics
        # on a 2MB file take ~17s before publishing.
        source_cache = {}
        for diag in shown:
            uri, lsp_diag = self._to_lsp_diagnostic(
                document, diag, source_cache)
            grouped.setdefault(uri, []).append(lsp_diag)
        # A syntax error can keep the compiler from reaching an
        # imported helper at all; a cheap line scan for import
        # statements still names it, so dependent re-checks
        # trigger when that helper changes.  (The full symbol
        # index is built lazily for hover/definition: parsing
        # the document a second time on every keystroke doubled
        # the check cost on a 10k-line file.)
        importer_dir = os.path.dirname(
            os.path.abspath(entry_path)) if entry_path else (
                self.root_path or os.getcwd())
        for line in split_lines(document["text"]):
            match = re.match(
                r"\s*(?:from\s+([^\s#]+)\s+import\b"
                r"|import\s+([^\s#]+))", line)
            if not match:
                continue
            modname = match.group(1) or match.group(2)
            if "." in modname:
                continue
            target = self._resolve_module_path(modname, importer_dir)
            if target:
                reached.add(_path_key(target))
        return grouped, reached

    def _contract_status_map(self, compiler, entry_path):
        """{(path key, kind, text, line): status} for hover.

        Read from the verifier the same way check reads it;
        stdlib contracts are skipped there and here.
        """
        result = {}
        verifier_obj = getattr(compiler, "contract_verifier", None)
        if verifier_obj is None:
            return result
        for name in verifier_obj.functions:
            for index, (kind, stmt, _cond, text) in enumerate(
                    verifier_obj.contracts_of(name)):
                stmt_file = getattr(stmt, "_onyx_file_path", None)
                if self.onyx._is_stdlib_path(stmt_file):
                    continue
                status, _reason = verifier_obj.statuses.get(
                    (name, index), ("unproven", "not analyzed"))
                result[(_path_key(stmt_file or entry_path), kind,
                        text, stmt.lineno)] = status
        return result

    def _source_for(self, document, path, cache):
        """(text, is_open_text, plain_lines, diag_lines,
        unit_cache) for a diagnostic file, cached per analysis
        batch in `cache` so a file is read and split once
        however many diagnostics (and related entries) point
        into it.  unit_cache carries _range_for's per-line
        encoding-unit checkpoints for the same batch."""
        if path is None or (document["path"] and _path_key(path)
                            == _path_key(document["path"])):
            key = ""
            text, is_open = document["text"], True
        else:
            key = _path_key(path)
            if key in cache:
                return cache[key]
            open_document = self._open_document_for_path(path)
            if open_document is not None:
                text, is_open = open_document["text"], True
            else:
                try:
                    with open(path, "rb") as f:
                        text = f.read().decode(
                            "utf-8", "surrogateescape")
                    is_open = False
                except OSError:
                    text, is_open = None, False
        if key in cache and cache[key][0] is text:
            return cache[key]
        if text is None:
            source = (None, False, None, None, {})
        else:
            diag_lines = self.onyx.diagnostics._split_lines(text)
            source = (text, is_open,
                      [line_text for line_text, _term in diag_lines],
                      diag_lines, {})
        cache[key] = source
        return source

    def _range_for(self, source, line, col):
        """LSP range for a 1-based compiler line/column.

        `source` is a _source_for tuple (text, is_open_text,
        plain_lines, diag_lines, unit_cache) split once for the
        batch.  The end is the end of the token at the position
        (the same token-end rule the 5.0 JSON spans use),
        converted through the line text into the negotiated
        encoding.  Unit counts are checkpointed per line in
        unit_cache: 49 diagnostics near the end of one
        300k-character Arabic line used to each re-count the
        whole line prefix from zero (~5s of publishing); now
        each conversion counts only from the nearest earlier
        checkpoint on that line, so the batch pays for the
        line once.  A positionless diagnostic gets the zero
        range at the top of the file rather than an invented
        token.
        """
        if line is None:
            zero = {"line": 0, "character": 0}
            return {"start": dict(zero), "end": dict(zero)}
        col = col or 1
        source_text, is_open_text, lines, diag_lines, \
            unit_cache = source
        if source_text is None:
            start = {"line": line - 1, "character": col - 1}
            end = {"line": line - 1, "character": col}
            return {"start": start, "end": end}
        end_line, end_col = self.onyx.diagnostics._token_end(
            source_text, line, col, lines=diag_lines)
        def convert(ln, cl):
            index = max(0, min(ln - 1, len(lines) - 1))
            text = lines[index]
            scalar = cl - 1
            bom_stripped = False
            if index == 0 and text.startswith("\ufeff"):
                # Compiler columns exclude the BOM.  In an open
                # document the client sent the BOM as a real
                # character, so it counts; in a file the editor
                # has not opened, the editor strips the BOM when
                # it opens the file, so it must not count.
                if is_open_text:
                    scalar += 1
                else:
                    text = text[1:]
                    bom_stripped = True
            scalar = max(0, min(scalar, len(text)))
            # Checkpointed unit count: (scalar, units) pairs for
            # this line, kept sorted; count only the stretch
            # from the nearest checkpoint at or before scalar.
            checkpoints = unit_cache.setdefault(
                (index, bom_stripped), [(0, 0)])
            at = bisect.bisect_right(
                checkpoints, (scalar, float("inf"))) - 1
            base_scalar, base_units = checkpoints[at]
            if base_scalar == scalar:
                units = base_units
            else:
                units = base_units + units_len(
                    text[base_scalar:scalar], self.encoding)
                checkpoints.insert(at + 1, (scalar, units))
            return {"line": index, "character": units}
        start = convert(line, col)
        end = convert(end_line, end_col)
        if end["line"] == start["line"] \
                and end["character"] < start["character"]:
            end = dict(start)
        return {"start": start, "end": end}

    def _to_lsp_diagnostic(self, document, diag, source_cache):
        path = diag.file
        if path is None or (document["path"] and _path_key(path)
                            == _path_key(document["path"])):
            uri = document["uri"]
        else:
            open_document = self._open_document_for_path(path)
            uri = open_document["uri"] if open_document \
                else path_to_uri(path)
        source = self._source_for(document, path, source_cache)
        severity = {"error": 1, "warning": 2, "note": 3,
                    "information": 3, "hint": 4}.get(diag.severity, 1)
        message = diag.message_en
        if diag.message_ar:
            message += f" / {diag.message_ar}"
        if diag.fix_en:
            message += f"\nfix: {diag.fix_en}"
            if diag.fix_ar:
                message += f" / {diag.fix_ar}"
        result = {
            "range": self._range_for(source, diag.line, diag.col),
            "severity": severity,
            "code": diag.code,
            "source": "onx",
            "message": message,
        }
        related = []
        for entry in diag.related or []:
            r_line, r_col, label_en, label_ar = entry[:4]
            r_file = entry[4] if len(entry) > 4 else path
            if r_file is None or (document["path"]
                                  and _path_key(r_file)
                                  == _path_key(document["path"])):
                r_uri = document["uri"]
            else:
                r_open = self._open_document_for_path(r_file)
                r_uri = r_open["uri"] if r_open \
                    else path_to_uri(r_file)
            r_source = self._source_for(document, r_file,
                                        source_cache)
            label = label_en
            if label_ar:
                label += f" / {label_ar}"
            related.append({
                "location": {
                    "uri": r_uri,
                    "range": self._range_for(r_source, r_line,
                                             r_col),
                },
                "message": label,
            })
        if related:
            result["relatedInformation"] = related
        return uri, result

    # -- symbol index ----------------------------------------------------

    def _resolve_module_path(self, modname, importer_dir):
        """The module file the compiler would load, or None.

        Local .onx/.onyx next to the importer first (an open
        document counts even before it exists on disk), then the
        standard library.  Both local spellings present is the
        compiler's ambiguous-import error; the index resolves
        neither rather than guessing.
        """
        candidates = []
        if importer_dir:
            candidates.append(os.path.join(importer_dir,
                                           modname + ".onx"))
            candidates.append(os.path.join(importer_dir,
                                           modname + ".onyx"))
        stdlib = os.path.join(
            os.path.dirname(os.path.abspath(self.onyx.__file__)),
            "stdlib", modname + ".onx")
        local = candidates[:]
        present = [p for p in local
                   if os.path.isfile(p)
                   or self._open_document_for_path(p) is not None]
        if len(present) > 1:
            return None
        if present:
            return os.path.realpath(present[0])
        if os.path.isfile(stdlib):
            return os.path.realpath(stdlib)
        return None

    def _build_index(self, document):
        """{'entry': record, 'records': [record, ...]} for a doc."""
        onyx = self.onyx
        ir = onyx.ir
        records = []
        by_key = {}

        def make_record(path, uri, text, from_open_document=False):
            record = ModuleRecord(path, uri, text,
                                  from_open_document)
            records.append(record)
            if path:
                by_key[_path_key(path)] = record
            # Parse for definitions/imports.  A syntax error
            # leaves the record with no definitions (diagnostics
            # already say why); imports are still scanned by line
            # so dependent tracking and module words survive.
            try:
                source, _ui = onyx.extract_ui(text,
                                              collect_errors=True)
                tree, _tests = ir.parse_module(source)
                record.tree = tree
            except Exception as e:  # noqa: BLE001
                record.parse_error = e
                return record
            for stmt in tree.body:
                if isinstance(stmt, (ir.FunctionDef,
                                     ir.AsyncFunctionDef)):
                    if stmt.name.startswith("__onyx_test_"):
                        continue
                    record.own.setdefault(
                        stmt.name,
                        Symbol("function", stmt.name, record, stmt))
                elif isinstance(stmt, ir.StructDef):
                    record.own.setdefault(
                        stmt.name,
                        Symbol("struct", stmt.name, record, stmt))
                elif isinstance(stmt, ir.EnumDef):
                    record.own.setdefault(
                        stmt.name,
                        Symbol("enum", stmt.name, record, stmt))
            return record

        def load(path, uri, text, depth, from_open_document=False):
            if path and _path_key(path) in by_key:
                return by_key[_path_key(path)]
            record = make_record(path, uri, text,
                                 from_open_document)
            if depth > 64:
                return record
            importer_dir = os.path.dirname(os.path.abspath(path)) \
                if path else (self.root_path or os.getcwd())
            imports = []   # (modname, [(orig, local)], alias or None)
            if record.tree is not None:
                for stmt in record.tree.body:
                    if isinstance(stmt, ir.Import):
                        for alias in stmt.names:
                            imports.append(
                                (alias.name, None,
                                 alias.asname or alias.name))
                    elif isinstance(stmt, ir.ImportFrom):
                        if stmt.module:
                            imports.append(
                                (stmt.module,
                                 [(a.name, a.asname or a.name)
                                  for a in stmt.names], None))
            else:
                for line in record.lines:
                    match = re.match(
                        r"\s*import\s+([^\s#]+)(?:\s+as\s+(\S+))?",
                        line)
                    if match:
                        imports.append((match.group(1), None,
                                        match.group(2)
                                        or match.group(1)))
                        continue
                    match = re.match(r"\s*from\s+([^\s#]+)\s+import\s+",
                                     line)
                    if match:
                        imports.append((match.group(1), [], None))
            for modname, from_names, alias in imports:
                if "." in modname or not modname:
                    continue
                target_path = self._resolve_module_path(
                    modname, importer_dir)
                if target_path is None:
                    continue
                open_document = self._open_document_for_path(
                    target_path)
                if open_document is not None:
                    target = load(target_path, open_document["uri"],
                                  open_document["text"], depth + 1,
                                  from_open_document=True)
                else:
                    try:
                        with open(target_path, "rb") as f:
                            target_text = f.read().decode(
                                "utf-8", "surrogateescape")
                    except OSError:
                        continue
                    target = load(target_path,
                                  path_to_uri(target_path),
                                  target_text, depth + 1)
                record.module_words.setdefault(modname, target)
                if alias is not None:
                    record.alias_map.setdefault(alias, target)
                for orig, local in from_names or []:
                    record.from_map.setdefault(local, (target, orig))
            return record

        entry = load(document["path"], document["uri"],
                     document["text"], 0, from_open_document=True)
        # The entry record must carry the client's exact URI and
        # current text even if the same file was first reached
        # through an import cycle.
        entry.uri = document["uri"]
        entry.text = document["text"]
        entry.lines = split_lines(document["text"])
        entry.from_open_document = True
        if entry.tree is not None and entry.context is None:
            entry.context = self._build_context(entry.tree)
        return {"entry": entry, "records": records}

    def _index_for(self, document):
        if document.get("index") is not None and \
                document.get("analyzed_version") == document["version"]:
            return document["index"]
        index = self._build_index(document)
        document["index"] = index
        return index

    # -- occurrence context ------------------------------------------------
    #
    # Hover/definition resolve by the syntactic context of the
    # occurrence, never by bare name: a keyword-argument name, a
    # struct field declaration, an enum variant declaration, a
    # parameter or a local variable that shadows a top-level
    # definition or module must answer null, not jump to the
    # unrelated top-level name.  The context is built once per
    # index from the entry tree: exact positions of Name /
    # keyword / arg / alias nodes, definition lines, and the
    # bound-name set of every scope (module variables, function
    # parameters and locals, lambda/comprehension targets,
    # struct fields, enum variants).

    def _collect_bound(self, ir, nodes, bound, add_def_names,
                       add_imports):
        stack = list(nodes)
        while stack:
            node = stack.pop()
            if isinstance(node, (ir.FunctionDef,
                                 ir.AsyncFunctionDef, ir.ClassDef,
                                 ir.StructDef, ir.EnumDef)):
                # A nested definition binds its name in the
                # enclosing scope; its body is a new scope.
                if add_def_names:
                    bound.add(node.name)
                continue
            if isinstance(node, (ir.Lambda, ir.ListComp,
                                 ir.SetComp, ir.DictComp,
                                 ir.GeneratorExp)):
                # Own scope: targets/params do not leak out.
                continue
            if isinstance(node, ir.Name) \
                    and isinstance(node.ctx, ir.Store):
                bound.add(node.id)
            elif isinstance(node, ir.ExceptHandler) and node.name:
                bound.add(node.name)
            elif isinstance(node, ir.Import):
                if add_imports:
                    for alias in node.names:
                        bound.add(alias.asname
                                  or alias.name.split(".")[0])
                continue
            elif isinstance(node, ir.ImportFrom):
                if add_imports:
                    for alias in node.names:
                        bound.add(alias.asname or alias.name)
                continue
            stack.extend(ir.iter_child_nodes(node))

    def _build_context(self, tree):
        ir = self.onyx.ir
        context = {
            "names": {},       # (line, col) -> (id, ctx, variant?)
            "keywords": {},    # (line, col) -> keyword arg name
            "args": {},        # (line, col) -> parameter name
            "aliases": {},     # (line, col) -> (kind, module, name,
                               #                 asname)
            "defs": {},        # line -> [(kind, name, node)]
            "except_names": set(),   # (line, name)
            "global_names": set(),   # (line, name)
            "module_bound": set(),
            "scopes": [],      # (start_line, start_col, end_line,
                               #  bound set, scope kind)
            # (start_line, start_col, end_line) of struct field
            # annotations: an annotation is evaluated in the
            # module scope, not the field scope, so a field
            # named helper does not shadow the module in
            # `item: helper.Item` on the next line.
            "struct_annotations": [],
        }
        self._collect_bound(ir, tree.body,
                            context["module_bound"],
                            add_def_names=False, add_imports=False)

        def param_names(arguments):
            names = set()
            if arguments is None:
                return names
            args = list(arguments.posonlyargs or []) \
                + list(arguments.args or []) \
                + list(arguments.kwonlyargs or [])
            if arguments.vararg is not None:
                args.append(arguments.vararg)
            if arguments.kwarg is not None:
                args.append(arguments.kwarg)
            for arg in args:
                name = arg.arg
                if name.startswith("__onyx_mut_"):
                    name = name[len("__onyx_mut_"):]
                names.add(name)
            return names

        def max_line(node):
            return max((child.lineno for child in ir.walk(node)),
                       default=node.lineno)

        # Iterative walk with parents (deep trees must not crash).
        stack = [(tree, None, None)]
        while stack:
            node, parent, grandparent = stack.pop()
            if isinstance(node, ir.Name):
                variant_decl = isinstance(parent, ir.Expr) \
                    and isinstance(grandparent, ir.EnumDef)
                context["names"][(node.lineno,
                                  node.col_offset)] = (
                    node.id, type(node.ctx).__name__, variant_decl)
            elif isinstance(node, ir.keyword) and node.arg:
                context["keywords"][(node.lineno,
                                     node.col_offset)] = node.arg
            elif isinstance(node, ir.arg):
                name = node.arg
                if name.startswith("__onyx_mut_"):
                    name = name[len("__onyx_mut_"):]
                context["args"][(node.lineno,
                                 node.col_offset)] = name
            elif isinstance(node, ir.alias):
                if isinstance(parent, ir.ImportFrom):
                    context["aliases"][(node.lineno,
                                        node.col_offset)] = (
                        "from", parent.module, node.name,
                        node.asname)
                elif isinstance(parent, ir.Import):
                    context["aliases"][(node.lineno,
                                        node.col_offset)] = (
                        "import", None, node.name, node.asname)
            elif isinstance(node, (ir.FunctionDef,
                                   ir.AsyncFunctionDef)):
                context["defs"].setdefault(node.lineno, []).append(
                    ("function", node.name, node))
                bound = param_names(node.args)
                self._collect_bound(ir, node.body, bound,
                                    add_def_names=True,
                                    add_imports=True)
                if node.body:
                    start = node.body[0]
                    context["scopes"].append(
                        (start.lineno, start.col_offset,
                         max_line(node), bound, "function"))
            elif isinstance(node, ir.StructDef):
                context["defs"].setdefault(node.lineno, []).append(
                    ("struct", node.name, node))
                bound = {stmt.target.id for stmt in node.body
                         if isinstance(stmt, ir.AnnAssign)
                         and isinstance(stmt.target, ir.Name)}
                for stmt in node.body:
                    if isinstance(stmt, ir.AnnAssign) \
                            and stmt.annotation is not None \
                            and isinstance(stmt.target, ir.Name):
                        # The annotation node's own col_offset
                        # points at its operator, not its first
                        # name (helper.Item reports the dot), so
                        # the span starts just after the field
                        # name: everything after it on the field
                        # line(s) is the annotation, a struct
                        # body being one field per line, no values.
                        context["struct_annotations"].append((
                            stmt.lineno,
                            stmt.target.col_offset + 1,
                            max_line(stmt.annotation)))
                if node.body:
                    start = node.body[0]
                    context["scopes"].append(
                        (start.lineno, start.col_offset,
                         max_line(node), bound, "struct"))
            elif isinstance(node, ir.EnumDef):
                context["defs"].setdefault(node.lineno, []).append(
                    ("enum", node.name, node))
                bound = {stmt.value.id for stmt in node.body
                         if isinstance(stmt, ir.Expr)
                         and isinstance(stmt.value, ir.Name)}
                if node.body:
                    start = node.body[0]
                    context["scopes"].append(
                        (start.lineno, start.col_offset,
                         max_line(node), bound, "enum"))
            elif isinstance(node, ir.Lambda):
                context["scopes"].append(
                    (node.body.lineno, node.body.col_offset,
                     max_line(node), param_names(node.args),
                     "lambda"))
            elif isinstance(node, (ir.ListComp, ir.SetComp,
                                   ir.DictComp, ir.GeneratorExp)):
                bound = set()
                for generator in node.generators or []:
                    self._collect_bound(ir, [generator.target],
                                        bound, add_def_names=False,
                                        add_imports=False)
                context["scopes"].append(
                    (node.lineno, node.col_offset,
                     max_line(node), bound, "comprehension"))
            elif isinstance(node, ir.ExceptHandler) and node.name:
                context["except_names"].add((node.lineno, node.name))
            elif isinstance(node, (ir.Global, ir.Nonlocal)):
                for name in node.names or []:
                    context["global_names"].add((node.lineno, name))
            for child in ir.iter_child_nodes(node):
                stack.append((child, node, parent))
        return context

    def _bound_at(self, context, line, col, skip_struct=False):
        """Names bound as variables at (line, col): module-level
        variables plus every enclosing scope's bound set.
        skip_struct drops struct field scopes: a field
        annotation is evaluated in the enclosing (module)
        scope, so field names do not shadow it."""
        bound = set(context["module_bound"])
        for start_line, start_col, end_line, names, kind \
                in context["scopes"]:
            if skip_struct and kind == "struct":
                continue
            if (line, col) >= (start_line, start_col) \
                    and line <= end_line:
                bound |= names
        return bound

    def _in_struct_annotation(self, context, line, col):
        return any((line, col) >= (start_line, start_col)
                   and line <= end_line
                   for start_line, start_col, end_line
                   in context["struct_annotations"])

    # -- word at cursor ----------------------------------------------------

    def _word_at(self, document, position):
        """(word, range, previous_words, occurrence) at a position.

        The name token comes from the frontend lexer over the
        ui-extracted source, so a name inside a string or comment
        is not a word here.  `previous_words` is the dotted chain
        before it (['helper'] for helper.inc, ['helper', 'Color']
        for helper.Color.red), from adjacent lexer tokens.
        `occurrence` carries the compiler line/column of the
        token and its significant neighbour tokens, so _resolve
        can judge the syntactic context of this occurrence.
        """
        onyx = self.onyx
        ir = onyx.ir
        lines = split_lines(document["text"])
        scalar = position_to_scalar(lines, position, self.encoding)
        if scalar is None:
            return None
        line_index, scalar_index = scalar
        # Compiler columns exclude a leading BOM.
        if line_index == 0 and lines[0].startswith("\ufeff"):
            if scalar_index == 0:
                return None
            scalar_index -= 1
        try:
            source, _ui = onyx.extract_ui(document["text"],
                                          collect_errors=True)
        except Exception:  # noqa: BLE001
            source = document["text"]
        lexer = ir.Lexer(source)
        try:
            tokens = lexer.tokenize()
        except Exception:  # noqa: BLE001 - partial tokens still map
            tokens = lexer.tokens
        extracted_lines = split_lines(source)
        for index, token in enumerate(tokens):
            if token.kind != "NAME" or token.line != line_index + 1:
                continue
            start = token.col - 1
            line_text = extracted_lines[token.line - 1] \
                if token.line - 1 < len(extracted_lines) else ""
            if line_text.startswith("\ufeff"):
                line_text = line_text[1:]
            end = ir.scan_name(line_text, start) \
                if start < len(line_text) else start
            if end == start:
                end = start + len(token.value or "")
            # Cursor on the name, or immediately after its last
            # character (where editors leave it after typing).
            if not (start <= scalar_index <= end):
                continue
            if scalar_index == end and end < len(line_text) \
                    and ir._is_name_char(line_text[end]):
                continue
            previous = []
            cursor = index
            while cursor >= 2 \
                    and tokens[cursor - 1].kind == "OP" \
                    and tokens[cursor - 1].value == "." \
                    and tokens[cursor - 2].kind == "NAME":
                previous.insert(0, tokens[cursor - 2].value)
                cursor -= 2

            def significant(step_from, step):
                probe = step_from + step
                while 0 <= probe < len(tokens):
                    neighbour = tokens[probe]
                    if neighbour.kind not in (
                            "NEWLINE", "INDENT", "DEDENT", "END"):
                        return neighbour.value \
                            if neighbour.kind in ("NAME", "OP") \
                            else None
                    probe += step
                return None

            occurrence = {
                "line": token.line,
                "col": start,
                "prev": significant(index, -1),
                "next": significant(index, 1),
                "chain_prev": significant(cursor, -1),
            }
            bom = 1 if line_index == 0 \
                and lines[0].startswith("\ufeff") else 0
            word_range = {
                "start": scalar_to_position(
                    lines, line_index, start + bom, self.encoding),
                "end": scalar_to_position(
                    lines, line_index, end + bom, self.encoding),
            }
            return token.value, word_range, previous, occurrence
        return None

    def _occurrence_verdict(self, entry, context, word,
                            occurrence, bound):
        """Context verdict for a plain (undotted) occurrence.

        Returns ('decided', result) when the syntactic context
        settles the answer -- a declaration, a shadowed name, a
        definition occurrence, an import occurrence -- or None
        to let plain name resolution proceed for a genuine
        reference.
        """
        line, col = occurrence["line"], occurrence["col"]
        prev = occurrence["prev"]
        if prev in ("def", "struct", "enum", "class"):
            # The definition name itself resolves to that very
            # definition (a duplicate definition hovers itself,
            # never the first one sharing the name).
            for kind, name, node in context["defs"].get(line, []):
                if name == word and kind == (
                        "function" if prev == "def" else prev):
                    return ("decided",
                            ("symbol", Symbol(kind, name, entry,
                                              node)))
            return ("decided", None)
        if context["keywords"].get((line, col)) == word:
            # Keyword-argument name: Item(name="x") is the field
            # name, not a top-level def name() that shares it.
            return ("decided", None)
        if (line, col) in context["args"]:
            return ("decided", None)   # parameter declaration
        alias = context["aliases"].get((line, col))
        if alias is not None:
            kind, module, name, _asname = alias
            if kind == "from":
                record = entry.module_words.get(module)
                symbol = record.own.get(name) if record else None
                return ("decided",
                        ("symbol", symbol) if symbol else None)
            record = entry.module_words.get(name)
            return ("decided",
                    ("module", record) if record else None)
        if prev == "as" \
                and (line, word) in context["except_names"]:
            return ("decided", None)
        if prev in ("global", "nonlocal", ",") \
                and (line, word) in context["global_names"]:
            return ("decided", None)
        name_node = context["names"].get((line, col))
        if name_node is not None:
            node_id, ctx, variant_decl = name_node
            if node_id != word or ctx != "Load" or variant_decl:
                # Assignment/annotation/for target, delete, or
                # an enum variant declaration: not a reference.
                return ("decided", None)
            if word in bound:
                # A local/parameter/module variable shadows the
                # definition or module of the same spelling.
                return ("decided", None)
            return None   # genuine reference: resolve by name
        if prev in ("import", "from", "as", ","):
            # Module word or import alias (no Name node exists
            # for either): resolve by name.
            return None
        # No node and no import context: the occurrence is in
        # extracted ui text or another non-reference position.
        # Answering by bare name here is how invented locations
        # happened, so it is null.
        return ("decided", None)

    def _resolve(self, document, word, previous, occurrence):
        """What this occurrence refers to: ('symbol', Symbol),
        ('variant', Symbol, variant_name, variant_node),
        ('module', record), or None (builtin/unknown/local).

        Context first, name second: declarations (keyword
        argument, struct field, enum variant, parameter,
        assignment target), shadowed names (a local/parameter/
        module variable with the same spelling as a definition
        or module) and stores answer None, never the unrelated
        top-level definition that happens to share the name.
        """
        index = self._index_for(document)
        entry = index["entry"]
        context = entry.context
        line, col = occurrence["line"], occurrence["col"]
        bound = self._bound_at(
            context, line, col,
            skip_struct=context is not None
            and self._in_struct_annotation(context, line, col)) \
            if context is not None else set()
        if previous:
            if previous[0] in bound:
                # The chain base is a local/parameter/module
                # variable shadowing the module or enum.
                return None
            if (occurrence["next"] == "="
                    and occurrence["chain_prev"] != ":") \
                    or (occurrence["next"] == ":"
                        and occurrence["chain_prev"]
                        not in ("[", "{", ",")) \
                    or occurrence["chain_prev"] == "del":
                # Attribute store / annotated store / delete:
                # not a reference to the definition.  (After an
                # annotation colon, `x: helper.Item = ...`, the
                # attribute is the type reference, not a store.)
                return None
            record = entry.alias_map.get(previous[0])
            if record is None:
                # Enum.variant in this file, an enum brought in
                # by from-import (`from helper import Color`,
                # then Color.red -- also under an `as` alias),
                # or a field/method on a value: only the enum
                # cases resolve.
                if len(previous) == 1:
                    symbol = entry.own.get(previous[0])
                    if symbol is None \
                            and previous[0] in entry.from_map:
                        owner, orig = entry.from_map[previous[0]]
                        symbol = owner.own.get(orig)
                    if symbol is not None and symbol.kind == "enum":
                        variant = self._variant_node(symbol, word)
                        if variant is not None:
                            return ("variant", symbol, word, variant)
                return None
            if len(previous) == 1:
                symbol = record.own.get(word)
                return ("symbol", symbol) if symbol else None
            if len(previous) == 2:
                symbol = record.own.get(previous[1])
                if symbol is not None and symbol.kind == "enum":
                    variant = self._variant_node(symbol, word)
                    if variant is not None:
                        return ("variant", symbol, word, variant)
            return None
        if context is None:
            # Unparseable entry: no tree to judge context from,
            # so the token neighbours are the only evidence.  A
            # name directly before = or : is a declaration or
            # keyword argument, not a reference (an annotation
            # reference in a broken file is the accepted loss).
            if occurrence["next"] in ("=", ":") \
                    and occurrence["prev"] not in (
                        "def", "struct", "enum"):
                return None
        else:
            verdict = self._occurrence_verdict(
                entry, context, word, occurrence, bound)
            if verdict is not None:
                # ('decided', result): context alone settles it,
                # including decided-None for declarations and
                # shadowed names.
                return verdict[1]
        symbol = entry.own.get(word)
        if symbol is not None:
            return ("symbol", symbol)
        if word in entry.from_map:
            record, orig = entry.from_map[word]
            symbol = record.own.get(orig)
            return ("symbol", symbol) if symbol else None
        if word in entry.alias_map:
            return ("module", entry.alias_map[word])
        if word in entry.module_words:
            return ("module", entry.module_words[word])
        return None

    def _variant_node(self, symbol, variant):
        ir = self.onyx.ir
        for stmt in symbol.node.body:
            if isinstance(stmt, ir.Expr) \
                    and isinstance(stmt.value, ir.Name) \
                    and stmt.value.id == variant:
                return stmt.value
        return None

    # -- hover / definition ------------------------------------------------

    def _position_params(self, request_id, params, method):
        if not isinstance(params, dict):
            self.send_error(request_id, INVALID_PARAMS,
                            f"ONX-E9001: {method} params must be "
                            "an object")
            return None, None
        text_document = params.get("textDocument")
        uri = text_document.get("uri") \
            if isinstance(text_document, dict) else None
        if not isinstance(uri, str) \
                or not isinstance(params.get("position"), dict):
            self.send_error(
                request_id, INVALID_PARAMS,
                f"ONX-E9001: {method} needs textDocument.uri and "
                "position")
            return None, None
        document = self.documents.get(uri)
        if document is None:
            # Not open: no text to answer from, and inventing one
            # from disk would answer about a different version
            # than the client is showing.  Null, not an error.
            self.send_result(request_id, None)
            return None, None
        return document, params["position"]

    def _hover(self, request_id, params):
        document, position = self._position_params(
            request_id, params, "textDocument/hover")
        if document is None:
            return
        found = self._word_at(document, position)
        if found is None:
            self.send_result(request_id, None)
            return
        word, word_range, previous, occurrence = found
        resolved = self._resolve(document, word, previous,
                                 occurrence)
        if resolved is None:
            self.send_result(request_id, None)
            return
        text = self._hover_text(document, resolved)
        if text is None:
            self.send_result(request_id, None)
            return
        self.send_result(request_id, {
            "contents": {"kind": "markdown", "value": text},
            "range": word_range,
        })

    def _definition(self, request_id, params):
        document, position = self._position_params(
            request_id, params, "textDocument/definition")
        if document is None:
            return
        found = self._word_at(document, position)
        if found is None:
            self.send_result(request_id, None)
            return
        word, _range, previous, occurrence = found
        resolved = self._resolve(document, word, previous,
                                 occurrence)
        if resolved is None:
            self.send_result(request_id, None)
            return
        if resolved[0] == "module":
            record = resolved[1]
            zero = {"line": 0, "character": 0}
            self.send_result(request_id, {
                "uri": record.uri,
                "range": {"start": dict(zero), "end": dict(zero)},
            })
            return
        if resolved[0] == "variant":
            _kind, symbol, variant, node = resolved
            self.send_result(request_id, {
                "uri": symbol.record.uri,
                "range": self._name_range(
                    symbol.record, node.lineno,
                    node.col_offset + 1, variant),
            })
            return
        symbol = resolved[1]
        self.send_result(request_id, {
            "uri": symbol.record.uri,
            "range": self._definition_name_range(symbol),
        })

    def _record_position(self, record, index, raw_scalar):
        """LSP position for a scalar index into a record's raw
        line text.  A leading BOM counts only when the record
        is the client's open document (the client sent it as a
        character); for a sibling read from disk the editor
        strips the BOM on open, so counting it landed
        definition one character inside the name."""
        text = record.lines[index]
        scalar = raw_scalar
        if index == 0 and text.startswith("\ufeff") \
                and not record.from_open_document:
            text = text[1:]
            scalar -= 1
        scalar = max(0, min(scalar, len(text)))
        return {"line": index,
                "character": units_len(text[:scalar],
                                       self.encoding)}

    def _raw_name_span(self, record, index, start, name):
        """(raw spelling, end index) of the name at raw scalar
        `start` on a record line, when that raw name NFKC-
        normalizes to `name`; else (name, start + len(name)).

        Names are stored NFKC-normalized (def ﬁ is fi, def
        ｉｎｃ is inc), so the raw spelling in the file can be
        shorter or longer than the stored name; measuring the
        range with the normalized length invented a range over
        the start of the line."""
        text = record.lines[index]
        end = self.onyx.ir.scan_name(text, start) \
            if 0 <= start < len(text) else start
        if end > start:
            raw = text[start:end]
            if unicodedata.normalize("NFKC", raw) == name:
                return raw, end
        return name, start + len(name)

    def _name_range(self, record, line, col, name):
        """LSP range of `name` at a 1-based compiler line/col in
        a module record's text."""
        lines = record.lines
        index = max(0, min(line - 1, len(lines) - 1))
        text = lines[index]
        bom = 1 if index == 0 and text.startswith("\ufeff") else 0
        start = col - 1 + bom
        _raw, end = self._raw_name_span(record, index, start, name)
        return {
            "start": self._record_position(record, index, start),
            "end": self._record_position(record, index, end),
        }

    def _definition_name_span(self, symbol):
        """(line index, start, end, raw spelling) of the defined
        name itself (after def/struct/enum), found by scanning
        the definition line's raw names and matching each
        against the stored name under NFKC -- searching the raw
        line for the normalized spelling never finds def ﬁ or
        def ｉｎｃ, and the old fallback returned a range over
        the first characters of the line.  None when the scan
        cannot see it (multi-line or decorated spelling)."""
        node = symbol.node
        record = symbol.record
        lines = record.lines
        index = max(0, min(node.lineno - 1, len(lines) - 1))
        text = lines[index]
        bom = 1 if index == 0 and text.startswith("\ufeff") else 0
        cursor = node.col_offset + bom
        scan_name = self.onyx.ir.scan_name
        while cursor < len(text):
            end = scan_name(text, cursor)
            if end > cursor:
                raw = text[cursor:end]
                if unicodedata.normalize(
                        "NFKC", raw) == symbol.name:
                    return index, cursor, end, raw
                cursor = end
            else:
                cursor += 1
        return None

    def _definition_name_range(self, symbol):
        """Range of the defined name itself (after def/struct/
        enum), found by scanning the definition line."""
        span = self._definition_name_span(symbol)
        if span is None:
            # Multi-line or decorated spelling the scan cannot
            # see: the definition line start, honestly coarse.
            node = symbol.node
            return self._name_range(symbol.record, node.lineno,
                                    node.col_offset + 1, symbol.name)
        index, start, end, _raw = span
        return {
            "start": self._record_position(
                symbol.record, index, start),
            "end": self._record_position(symbol.record, index, end),
        }

    def _raw_name_at_node(self, record, node, name):
        index = max(0, min(node.lineno - 1, len(record.lines) - 1))
        text = record.lines[index]
        bom = 1 if index == 0 and text.startswith("\ufeff") else 0
        raw, _end = self._raw_name_span(
            record, index, node.col_offset + bom, name)
        return raw

    def _raw_definition_name(self, symbol):
        """The name as spelled in the file (ﬁ, ｉｎｃ), for
        hover: the normalized spelling is a different text
        than the one the user wrote and is looking at."""
        span = self._definition_name_span(symbol)
        return span[3] if span is not None else symbol.name

    # -- hover text ----------------------------------------------------------

    def _compiler_symbol(self, document, symbol):
        """(FnSig or struct/enum info, contract statuses) from
        the last check of this document, when it matches."""
        compiler = document.get("compiler")
        if compiler is None or document.get("analyzed_version") \
                != document["version"]:
            return None
        record_path = symbol.record.path
        entry_path = document["path"]
        def matches(node):
            if node is None or node.lineno != symbol.node.lineno:
                return False
            if getattr(node, "_onyx_original_name", None) \
                    != symbol.name:
                return False
            node_path = getattr(node, "_onyx_file_path", None)
            if node_path is None:
                return record_path is None or (
                    entry_path is not None
                    and _path_key(record_path) == _path_key(entry_path))
            return record_path is not None and \
                _path_key(node_path) == _path_key(record_path)
        if symbol.kind == "function":
            for sig in compiler.functions.values():
                if matches(sig.node):
                    return sig
        elif symbol.kind == "struct":
            for info in compiler.structs.values():
                if matches(info["node"]):
                    return info
        elif symbol.kind == "enum":
            for info in compiler.enums.values():
                if matches(info["node"]):
                    return info
        return None

    def _doc_comment(self, symbol):
        """Contiguous # comment block directly above a definition."""
        lines = symbol.record.lines
        index = symbol.node.lineno - 2
        block = []
        while index >= 0:
            stripped = lines[index].strip()
            if not stripped.startswith("#"):
                break
            if index == 0 and stripped.startswith("#!"):
                break
            block.append(stripped.lstrip("#").strip())
            index -= 1
        block.reverse()
        while block and not block[0]:
            block.pop(0)
        while block and not block[-1]:
            block.pop()
        return "\n".join(block)

    def _hover_text(self, document, resolved):
        onyx = self.onyx
        ir = onyx.ir
        if resolved[0] == "module":
            record = resolved[1]
            name = os.path.basename(record.path) \
                if record.path else record.uri
            names = ", ".join(sorted(record.own)) or "(no definitions)"
            return (f"```onyx\nmodule {name}\n```\n\n"
                    f"defines: {names}")
        if resolved[0] == "variant":
            _kind, symbol, variant, node = resolved
            record = symbol.record
            raw_variant = self._raw_name_at_node(
                record, node, variant)
            raw_enum = self._raw_definition_name(symbol)
            return (f"```onyx\n{raw_enum}.{raw_variant}\n```\n\n"
                    f"variant of enum {raw_enum}")
        symbol = resolved[1]
        node = symbol.node
        raw_name = self._raw_definition_name(symbol)
        compiled = self._compiler_symbol(document, symbol)
        lines_out = []
        if symbol.kind == "function":
            params = []
            compiled_params = compiled.params \
                if compiled is not None else []
            args = list(node.args.args or [])
            for position, arg in enumerate(args):
                raw = arg.arg
                mut = raw.startswith("__onyx_mut_")
                name = raw[len("__onyx_mut_"):] if mut else raw
                annotation = ir.unparse(arg.annotation) \
                    if arg.annotation is not None else None
                if annotation is None and position < len(
                        compiled_params) \
                        and compiled_params[position][1]:
                    annotation = onyx.disp_type(
                        compiled_params[position][1])
                piece = ("mut " if mut else "") + name
                if annotation:
                    piece += f": {annotation}"
                params.append(piece)
            signature = f"def {raw_name}({', '.join(params)})"
            returns = ir.unparse(node.returns) \
                if node.returns is not None else None
            if returns is None and compiled is not None \
                    and compiled.ret:
                returns = "None" if compiled.ret == "void" \
                    else onyx.disp_type(compiled.ret)
            if returns:
                signature += f" -> {returns}"
            lines_out.append(signature)
            for stmt in node.body:
                contract = self._contract_of(stmt)
                if contract is None:
                    continue
                kind, text = contract
                status = document.get("contract_status", {}).get(
                    (_path_key(symbol.record.path), kind, text,
                     stmt.lineno))
                suffix = f"  # {status}" if status else ""
                lines_out.append(f"    {kind} {text}{suffix}")
        elif symbol.kind == "struct":
            lines_out.append(f"struct {raw_name}:")
            compiled_fields = {}
            if compiled is not None:
                compiled_fields = dict(compiled["fields"])
            for stmt in node.body:
                if isinstance(stmt, ir.AnnAssign) \
                        and isinstance(stmt.target, ir.Name):
                    field = stmt.target.id
                    raw_field = self._raw_name_at_node(
                        symbol.record, stmt.target, field)
                    annotation = ir.unparse(stmt.annotation) \
                        if stmt.annotation is not None else None
                    if annotation is None and field in compiled_fields:
                        annotation = onyx.disp_type(
                            compiled_fields[field])
                    lines_out.append(
                        f"    {raw_field}: {annotation}"
                        if annotation else f"    {raw_field}")
        elif symbol.kind == "enum":
            lines_out.append(f"enum {raw_name}:")
            for stmt in node.body:
                if isinstance(stmt, ir.Expr) \
                        and isinstance(stmt.value, ir.Name):
                    lines_out.append("    " + self._raw_name_at_node(
                        symbol.record, stmt.value, stmt.value.id))
        text = "```onyx\n" + "\n".join(lines_out) + "\n```"
        doc = self._doc_comment(symbol)
        if doc:
            text += f"\n\n{doc}"
        return text

    def _contract_of(self, stmt):
        ir = self.onyx.ir
        if not isinstance(stmt, ir.Expr) \
                or not isinstance(stmt.value, ir.Call):
            return None
        func = stmt.value.func
        if not isinstance(func, ir.Name):
            return None
        kind = {"__onyx_requires__": "requires",
                "__onyx_ensures__": "ensures"}.get(func.id)
        if kind is None or len(stmt.value.args) < 2:
            return None
        text_node = stmt.value.args[1]
        if isinstance(text_node, ir.Constant) \
                and isinstance(text_node.value, str):
            return kind, text_node.value
        return kind, ir.unparse(stmt.value.args[0])


def serve_stdio(onyx):
    """Run the server on stdin/stdout (binary, framed by
    Content-Length, never by lines)."""
    if sys.platform == "win32":
        # Text-mode stdio would translate \n to \r\n inside
        # framed bodies and corrupt Content-Length accounting.
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    server = LspServer(onyx, sys.stdin.buffer, sys.stdout.buffer)
    return server.serve()
