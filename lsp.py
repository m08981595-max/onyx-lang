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
  client that sends them anyway is not silently desynced).
  A didOpen or didChange with a malformed version (float,
  bool, string, null, missing) is rejected and logged, never
  opened/applied and published under no stamp or the
  previous version's stamp; the log text itself is capped,
  so a huge malformed version is truncated in it, declared.
  Versions are bounded to 0..MAX_DOCUMENT_VERSION (the LSP
  32-bit integer range): a negative or over-bound version is
  rejected and logged with the bound, never clamped silently
  or accepted to poison monotonicity for every later edit.
  A duplicate didOpen for an already-open document whose
  version is equal to or lower than the open version is
  likewise rejected and logged, keeping the open text; only
  a strictly newer duplicate re-opens.  A queued didChange
  superseded by a newer queued version is applied but not
  analyzed, so a typing burst does not re-check the document
  and every importer per version while shutdown waits behind
  it; publishes stay monotonic.  Supersession is decided
  from an index built as messages queue (identity cached per
  queued item, latest full-text versions indexed per URI,
  close/reopen and shutdown/exit barriers indexed by queue
  position), never by rescanning the whole queue per
  message, which made a pipelined burst quadratic.
  Cancellation ($/cancelRequest) is honored without a cap:
  integer ids are interval-compressed (in bounded blocks,
  so non-sequential cancellations are not quadratic), string
  ids remembered exactly, and no cancellation is silently
  dropped.  A cancellation already queued behind its
  request is honored before the request executes, and a
  cancellation arriving after its request was answered
  (executed or cancelled) never poisons a later reuse of
  the id;
* textDocument/publishDiagnostics from the same check core as
  `onx check` (5.0 diagnostics, 5.1 collect mode and prover
  budget): stable ONX- code in the `code` field, English/Arabic
  message and fix, related information, unproven contracts as
  warnings, a 50-diagnostic cap per published file with a
  single ONX-W8003 last on the file whose diagnostics were
  dropped (never repeated on every importer of that file).
  Collection itself is bounded per entry (1000 diagnostics,
  far above the display cap); past that bound the truncation
  count is declared a lower bound ("at least", data.at_least)
  instead of collecting thousands of errors before the cap,
  and a list the bound may have emptied still carries its
  ONX-W8003 (shown 0) instead of reading as clean.  A broken
  ui header or second ui block still collects the semantic
  errors inside and beside it (the structural error is
  seeded, never accepted); semantic validation that cannot
  run behind another structural escape in a ui file -- the
  entry file, or an imported module carrying a ui block --
  is declared the same at_least way, on every file the
  analysis publishes to.  One file open under two names
  (a symlink spelling or two hardlink names) shows the
  full distinct diagnostic set on each open URI, never a
  share split by open order.  One cause reported by
  several owners shows the copy a directory check keeps
  (root main first, then entry paths alphabetically, never
  open order), and contracts reconcile by identity and
  rank (proven < unproven < broken), so a contract broken
  through one importer does not also publish as unproven
  through another.
  A document URI whose path cannot be a filesystem path
  (%00, a lone surrogate) is pathless, like untitled:: its
  diagnostics publish under the client's own URI and imports
  resolve against the workspace root.  That root is the first
  usable file path among rootUri, workspaceFolders (malformed
  entries skipped) and rootPath; a non-file rootUri does not
  shadow valid workspace folders, and a deleted server working
  directory falls back instead of losing diagnostics.
  Diagnostics are grouped by file, so an error in an imported
  sibling is published on that sibling's URI, and editing an
  open helper updates the open documents that import it:
  when the edit leaves the helper's interface fingerprint
  (signatures, contracts and statuses, structs, enums,
  top-level statements, transitive modules) unchanged, the
  helper's fresh analysis is shared and importers keep their
  previous own diagnostics instead of each re-running the
  full compiler; an interface change re-checks them whole,
  and so does any edit where either analysis hit the
  collection bound -- a truncated list is never filtered or
  kept as if it were complete.
  Converted diagnostics are cached across owners keyed by
  the exact source texts they range into.
  An import-cycle diagnostic (ONX-E5002) is attributed to the
  cycle's canonical closing import; when the opened document
  is itself a member of the cycle -- by file identity too,
  so a hardlink name of the member the compiler loaded, or
  a member reached through the opened file's hardlink name,
  counts -- the same diagnostic is
  also published on the opened member's own import statement,
  so opening a file inside a cycle never shows it an empty
  list while the only copy sits on an unopened sibling.  The
  structured `data` of a diagnostic (the truncation counts
  shown/dropped/at_least of ONX-W8003 included) is carried
  into the LSP diagnostic's `data` field, exactly as
  `onx check --format json` declares it.
  Ownership of a URI's diagnostics is reference-counted by
  contribution: what is published is the union over every open
  entry reporting on it, so one importer dropping a broken
  sibling cannot clear diagnostics another importer still
  reports, and closing the last owner clears them.  A didSave
  (with text or without) re-checks every co-owner sharing a
  reached path with the saved document's previous or fresh
  analysis -- not only owners contributing diagnostics to a
  reached target, since a missing/ambiguous-module or type
  diagnostic sits on the importer itself and a clean owner
  contributes nothing -- transitively, as each re-checked
  owner's reached paths pull in their own co-owners, so a
  sibling fixed on disk clears everywhere instead of
  surviving on another owner's stale contribution or stale
  clean list.  Each analysis also snapshots the stat
  signature (device, inode, mode, mtime, ctime, size, or
  missing) of every
  reached path before the compiler runs -- and compares
  each loaded module against the hash of the source the
  compiler read, so a change during the analysis itself
  (even one preserving size and mtime) is not recorded as
  the state the diagnostics describe -- and a save
  compares those snapshots: a
  sibling changed on disk so its imports expand the graph
  past what its importers last reached -- a bridge module
  that now imports a broken helper no co-owner of the saved
  document ever reached -- re-checks its importers whole,
  instead of discovery by reached-path intersection alone
  stranding them.  A didSave for a document that is not
  open seeds the same discovery by its path and identity:
  every open owner that reached that file, under any
  hardlink name, re-checks whole.  Consecutive
  didSave notifications already queued together (Save All)
  merge into one batch: every saved text applies, each
  document re-checks at most once, instead of every save
  re-checking every co-owner; a known no-op notification
  queued between saves (initialized, $/setTrace,
  workspace/didChangeConfiguration,
  workspace/didChangeWatchedFiles, an unknown notification
  the base protocol says to ignore) does not break the run,
  since clients interleave exactly those with Save All.
  Open documents are indexed by file identity
  (st_dev, st_ino) with the path key as fallback when a
  document cannot be statted (a file not created yet, a
  dangling link, an inode the platform does not report),
  and the source-overrides map is built once per analysis
  batch (cached until a text opens, changes, saves or
  closes), so batch housekeeping stays near-linear in the
  open documents instead of rescanning and re-realpath-ing
  every one per analysis, diagnostic and lookup.  One
  file spelled by two URIs -- a symlinked spelling or two
  hardlink names, whose real paths differ -- has one
  winner, the first opened, in both the index and the
  overrides map; an import through a third hardlink name
  nobody opened resolves to that winner by identity too,
  never to the stale bytes on disk.  Cached real paths
  and identities refresh at batch, save and hover entry
  points, so a symlink retargeted after didOpen (or a
  file replaced by, or created as, a hardlink) moves its
  document to the file its URI now names instead of
  shadowing the old target forever.  Such a move can
  change which open document wins a hardlink group, so
  every document that reached either side of it is marked
  reuse-stale: its previous analysis may describe the old
  winner's text, and it re-checks whole instead of reusing
  that analysis after a later interface-preserving edit.
  Unsaved text of every open document is what gets checked
  (source overrides), never the stale bytes on disk.  Every
  import an analysis scans registers all of the module's
  candidate paths (both local spellings and the stdlib
  path) as reached, not only the file that resolved: a
  module that was missing when its importer was checked
  re-checks that importer when the helper is later created
  and opened, a second local spelling opening re-checks it
  for the ambiguous-import error, and a local file opening
  over a stdlib module re-checks it for the shadow -- the
  same through a transitive module the compiler reached;
* textDocument/hover: signature with types, contracts (with
  their check status when known) and the attached comment
  documentation for a function/struct/enum defined locally or
  in an imported module, including calls inside a `ui action`
  body; an `action name:` declaration and an
  `on_click=name` reference hover as that action; null for
  builtins and unknown names.  Inferred types are matched
  to the definition by name and file, not by line number,
  so a line-shifting helper edit does not lose the inferred
  return type from an importer's hover.  Enrichment
  (inferred types, contract statuses, the freshness hash)
  is keyed by file identity where the file has one, not
  the loaded spelling's path key alone, so a definition
  reached through a hardlink name keeps its enrichment
  after an interface-preserving edit of the winner, and
  a loser's edit never refreshes it with the loser's
  text.  Hover and
  definition between two superseded queued versions see
  the text of the version already applied from the queue
  (the symbol index snapshots the open texts it was built
  from), without borrowing the previous version's
  inferred types or contract statuses.  Lines and lexer
  tokens are cached per document version (no full re-lex
  per hover), and the hover payload is capped with the
  truncation declared in the payload itself;
* textDocument/definition: the definition name range, locally
  and in an imported sibling module (qualified `mod.name`,
  `from mod import name`, aliases, enum variants, ui actions
  from their declaration or `on_click`); null for builtins
  and unknown names -- never an invented location.
  Resolution follows the syntactic context of the occurrence,
  not the bare name: keyword-argument names, struct field and
  enum variant declarations, parameters and locals shadowing
  a definition or module (a walrus target inside a
  comprehension binds in the containing scope and shadows
  there; a comprehension target shadows its element and
  later iterables but not its first iterable, which is
  evaluated in the enclosing scope), match-pattern bindings
  and lambda
  parameters (including the first name of the lambda body)
  all answer null, as does a shadowed name in a file with a
  later syntax error; a genuine reference in that same broken
  file still resolves when its context is recoverable.  A raw
  NUL character in the document is a published diagnostic
  (ONX-E0004), never a protocol error: hover/definition on a
  genuine reference away from the NUL still resolve, and on
  anything else answer null.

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
comments or f-string fields, not on names in ui element text,
and not on local or ui state variables.

This slice is local preparation: it is tested by an automated
LSP client in tests/test_lsp.py.  A real-editor run on Windows
and Linux (acceptance criterion 4 of slice 5.3) is still owed;
no editor support is claimed until that evidence exists.
"""
import ast
import bisect
import codecs
import collections
import contextlib
import copy
import hashlib
import itertools
import json
import os
import queue
import re
import stat
import sys
import threading
import types
import unicodedata
import urllib.parse
import urllib.request

MAX_MESSAGE_BYTES = 32 * 1024 * 1024
MAX_HEADER_LINE = 8192
MAX_HEADERS = 64
DIAGNOSTIC_LIMIT = 50
# Document versions are LSP integers (signed 32-bit) and a
# version counter only moves forward from zero: the declared
# accepted range is 0..MAX_DOCUMENT_VERSION.  A negative or
# over-bound version is rejected and logged with this bound
# (never silently clamped, which would publish diagnostics
# under a stamp the client never sent, and never accepted,
# which would leave no later edit able to exceed it).
MAX_DOCUMENT_VERSION = 2 ** 31 - 1
# Hover payload cap, in characters.  A module with thousands of
# definitions, a struct with thousands of fields or a huge doc
# comment used to produce an unbounded hover payload; past this
# cap the payload is truncated and the truncation is declared
# in the payload itself (never a silent cut).
HOVER_MAX_CHARS = 8192
HOVER_MAX_ITEMS = 50
# window/logMessage cap, in characters: a malformed version
# (or uri, or cancel id) can be a 100k-character string, and
# echoing it whole into the log notification made the cure
# bigger than the message.  Past this cap the log text is
# truncated and the truncation is declared in it.
LOG_MESSAGE_MAX_CHARS = 1024
# A reached_stat signature no real stat can equal: the file
# changed while its analysis ran (or a symlink retargeted
# onto/away from it), so the next save must re-check the
# document whole instead of comparing equal to the bytes
# the analysis never read.
_STAT_UNMATCHABLE = ("changed-during-analysis",)
# Method classification for the Save All merge in serve():
# a queued run of didSave notifications merges into one
# batch, and a known no-op notification between two saves
# must not break the run -- clients interleave
# didChangeWatchedFiles / didChangeConfiguration / setTrace
# with Save All, and treating each as a barrier restored
# the quadratic per-save co-owner re-check the merge
# removed.  A no-op is a notification this server answers
# with no output and no state change: the four dispatched
# to nothing below, plus any unknown notification, which
# the base protocol says to ignore.  Everything else -- a
# request (even an unknown one, which is answered), a
# document notification, $/cancelRequest, exit, a malformed
# message -- keeps its turn and bounds the run.  Keep these
# sets in step with the dispatch in _handle_message.
_REQUEST_METHODS = frozenset((
    "initialize", "shutdown",
    "textDocument/hover", "textDocument/definition"))
_NOTIFICATION_METHODS = frozenset((
    "initialized", "exit",
    "textDocument/didOpen", "textDocument/didChange",
    "textDocument/didClose", "textDocument/didSave",
    "$/cancelRequest", "$/setTrace",
    "workspace/didChangeConfiguration",
    "workspace/didChangeWatchedFiles"))
_NOOP_NOTIFICATIONS = frozenset((
    "initialized", "$/setTrace",
    "workspace/didChangeConfiguration",
    "workspace/didChangeWatchedFiles"))


def _short_repr(value):
    """Bounded repr for client-supplied values in log text.

    A malformed version can be a huge string, a huge nested
    list, or (in-process) an int with more digits than
    Python will stringify; repr() of any of those must not
    build an unbounded log message or raise into dispatch.
    """
    if isinstance(value, str):
        if len(value) <= 60:
            return repr(value)
        return (f"{value[:60]!r}… (truncated, "
                f"{len(value)} characters total)")
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        return f"<{type(value).__name__} with {len(value)} item(s)>"
    if isinstance(value, int) and not isinstance(value, bool) \
            and value.bit_length() > 200:
        return f"<huge int ({value.bit_length()} bits)>"
    try:
        text = repr(value)
    except Exception:  # noqa: BLE001 - logging must not raise
        return f"<{type(value).__name__}>"
    if len(text) <= 80:
        return text
    return f"{text[:80]}… (truncated, {len(text)} characters total)"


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

def _valid_path_text(path):
    """A path string the filesystem calls can actually take.

    An embedded NUL (a URI carrying %00) makes realpath/abspath
    raise ValueError and a lone surrogate (\\ud800 in JSON)
    makes them raise UnicodeEncodeError; storing either as a
    document path lost the document's diagnostics entirely
    and answered hover with -32603.  Such a URI is treated as
    pathless, like untitled:: diagnostics publish under the
    client's URI and imports resolve against the workspace
    root, instead of the document vanishing.
    """
    return isinstance(path, str) and bool(path) \
        and "\x00" not in path \
        and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in path)


def uri_to_path(uri):
    """Filesystem path for a file:// URI, else None (untitled:,
    in-memory schemes and the like have no path; imports from
    such a document resolve against the workspace root)."""
    if not _valid_path_text(uri):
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
            path = "\\\\" + parts.netloc + path.replace("/", "\\")
        else:
            path = "//" + parts.netloc + path
        return path if _valid_path_text(path) else None
    # url2pathname percent-decodes itself; unquoting before it
    # decoded twice and resolved a%2520b to the wrong directory.
    path = urllib.request.url2pathname(parts.path)
    return path if _valid_path_text(path) else None


def path_to_uri(path):
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\"):
        rest = absolute[2:].replace("\\", "/")
        return "file://" + "/".join(
            urllib.parse.quote(part) for part in rest.split("/"))
    try:
        url = urllib.request.pathname2url(absolute)
        # pathname2url already yields ///C:/... for a Windows
        # drive path; prefixing file:// made file://///C:/...
        # (run 68), which no client URI ever equals.
        if url.startswith("///"):
            return "file:" + url
        return "file://" + url
    except UnicodeEncodeError:
        # A sibling filename with bytes that are not valid
        # UTF-8 arrives surrogateescape-encoded; quote the
        # raw bytes instead of raising into the session.
        return "file://" + urllib.parse.quote_from_bytes(
            os.fsencode(absolute))


def _path_key(path):
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.realpath(path))
    except (ValueError, UnicodeEncodeError):
        # A path with an embedded NUL or lone surrogate can
        # still be a dictionary key; it must never raise into
        # analysis or hover.
        return os.path.normcase(path)


def _file_identity(path):
    """(st_dev, st_ino) for `path`, or None when the file
    has no usable identity: it cannot be statted (missing,
    a dangling link, an unusable spelling) or the platform
    reports no inode (st_ino 0, which would otherwise make
    every file on a device one file).  Two hardlink names
    share an identity while their real paths differ, so
    identity -- not the path key -- is what says two
    spellings name one file; callers fall back to the path
    key when this answers None.  Stat never opens the
    file, so a FIFO candidate cannot block the lookup."""
    if not path:
        return None
    try:
        result = os.stat(path)
    except (OSError, ValueError, UnicodeEncodeError):
        return None
    if not result.st_ino:
        return None
    return (result.st_dev, result.st_ino)


def _identity_or_path_key(path):
    """The key hover enrichment is stored under for `path`:
    its file identity when it has one, else its path key.

    Two hardlink names share an identity while their path
    keys differ, and enrichment is produced under whichever
    spelling the compiler loaded (the import's name) while
    hover looks it up under whichever spelling the symbol
    record carries (the winner's or the import's, after a
    reuse refresh under the edited spelling): keying by
    path key alone stranded the inferred types and contract
    statuses under the other name, so hover lost them after
    an interface-preserving edit of the winner reached
    through a hardlink name.  The path key remains the
    fallback for a file that cannot be statted."""
    identity = _file_identity(path)
    return identity if identity is not None \
        else _path_key(path)


def _same_file(path_a, path_b):
    """True when two spellings name one file: equal path
    keys, or one shared file identity (hardlink names,
    whose real paths -- and path keys -- differ)."""
    if not path_a or not path_b:
        return False
    if _path_key(path_a) == _path_key(path_b):
        return True
    identity = _file_identity(path_a)
    return identity is not None \
        and identity == _file_identity(path_b)


def _real_isinstance(value, classes):
    """True when value's actual type is `classes`.

    isinstance() consults the __class__ attribute, so a
    claimed dict whose __class__ property answers
    _SourceOverrides (or dict/str/tuple) passes
    isinstance for a type it is not: a claimed map with
    no merged_over was adopted as the real type in
    wrap/update, and a FakeTuple/FakeStr reached the
    base type's slots and threw their raw TypeError.
    issubclass(type(value), ...) never asks the object,
    so every real-type judgement in the overrides code
    goes through here."""
    return issubclass(type(value), classes)


def _plain_str(value):
    """The actual characters of a str, as a plain str.

    A str subclass can store one text (222) and expose
    another (999) through __str__/__repr__/__eq__/
    __hash__/encode; str(value) and value.encode() answer
    the exposure.  str.__str__ answers the storage, as an
    exact str whose equality, hash, and encoding are the
    stored text's own.  A value that merely claims str
    through __class__ is not a str at all and is left as
    it stands for the caller's validation to refuse."""
    if type(value) is str:
        return value
    return str.__str__(value) \
        if _real_isinstance(value, str) else value


def _plain_scalar(value):
    """(True, plain) for a real str/int/float/bytes/
    bool/None value, plain-ified from actual storage;
    (False, None) for anything else.  Bool is left bool
    (it is never a valid identity part, and plain-ifying
    it to 1 would launder it into one)."""
    if value is None or type(value) is bool:
        return True, value
    if _real_isinstance(value, str):
        return True, _plain_str(value)
    if _real_isinstance(value, int):
        return True, value if type(value) is int \
            else int.__int__(value)
    if _real_isinstance(value, float):
        return True, value if type(value) is float \
            else float.__float__(value)
    if _real_isinstance(value, bytes):
        return True, value if type(value) is bytes \
            else bytes.__bytes__(value)
    return False, None


def _plain_data(value):
    """A plain copy of a str/tuple/list/int value, from
    its actual storage: EvilStr/EvilTuple/EvilInt objects
    store 222 and expose 999 through iteration,
    indexing, equality, and hashing, so every key, text,
    and identity is converted through the base type's
    own slots when it is validated or frozen.  Anything
    else -- including a value merely claiming str/tuple
    through __class__, which is not that type at all --
    is left as it stands for the caller's validation to
    judge.  Containers are copied iteratively with a
    memo, never recursively: a cyclic value
    (cyc = []; cyc.append(cyc)) used to throw a raw
    RecursionError where the caller's non-str TypeError
    belongs, and a deeply nested one likewise; a cycle
    is preserved as a plain cycle and shared parts stay
    shared, so validation still judges the value it was
    handed."""
    if value is None or type(value) in (
            str, int, float, bytes, bool):
        return value
    if type(value) is tuple and all(
            part is None or type(part) in (
                str, int, float, bytes, bool)
            for part in value):
        # An exact identity tuple is already plain;
        # the iterative copy below was the hot path of
        # every merge at 800 pairs.
        return value
    if type(value) is list and all(
            part is None or type(part) in (
                str, int, float, bytes, bool)
            for part in value):
        return list(value)
    is_scalar, plain = _plain_scalar(value)
    if is_scalar:
        return plain
    if not _real_isinstance(value, (tuple, list)):
        return value
    memo = {}
    results = []
    stack = [(value, False)]
    while stack:
        current, expanded = stack.pop()
        if expanded:
            count = tuple.__len__(current) \
                if _real_isinstance(current, tuple) \
                else list.__len__(current)
            children = results[len(results) - count:] \
                if count else []
            del results[len(results) - count:]
            if _real_isinstance(current, tuple):
                plain = tuple(children)
                memo[id(current)] = plain
                results.append(plain)
            else:
                placeholder = memo[id(current)]
                placeholder.extend(children)
                results.append(placeholder)
            continue
        is_scalar, plain = _plain_scalar(current)
        if is_scalar:
            results.append(plain)
            continue
        if not _real_isinstance(current, (tuple, list)):
            results.append(current)
            continue
        if id(current) in memo:
            results.append(memo[id(current)])
            continue
        if _real_isinstance(current, list):
            # Placeholder first, so a list containing
            # itself (or a tuple containing it) copies
            # as a plain cycle instead of recursing.
            memo[id(current)] = []
            parts = list(list.__iter__(current))
        else:
            parts = list(tuple.__iter__(current))
        stack.append((current, True))
        for part in reversed(parts):
            stack.append((part, False))
    return results[0]


def _deeply_plain(value):
    """True when value is exact plain data all the way
    down: exact str/int/float/bytes/bool/None, or an
    exact tuple/list of deeply plain parts.  Only such
    a value may be compared with == without asking
    foreign code: a foreign key's __eq__ can throw or
    mutate the map being scanned, and a tuple holding
    one asks it just the same."""
    seen = set()
    stack = [value]
    while stack:
        current = stack.pop()
        if current is None or type(current) in (
                str, int, float, bytes, bool):
            continue
        if type(current) in (tuple, list):
            if id(current) in seen:
                continue
            seen.add(id(current))
            stack.extend(current)
            continue
        return False
    return True


# The real MRO / namespace / name of a class, read
# through `type`'s own descriptors: attribute lookup
# on a class is subject to its metaclass, whose
# __mro__/__dict__/__name__ property can forge the
# answer (a forged __mro__ excluding the subclass
# that carries a forged __dict__ property bypassed
# the forgery check and read the forged storage).
_TYPE_MRO_DESCRIPTOR = type.__dict__["__mro__"]
_TYPE_DICT_DESCRIPTOR = type.__dict__["__dict__"]
_TYPE_NAME_DESCRIPTOR = type.__dict__["__name__"]
_GETSET_OBJCLASS_DESCRIPTOR = \
    types.GetSetDescriptorType.__dict__["__objclass__"]
_GETSET_NAME_DESCRIPTOR = \
    types.GetSetDescriptorType.__dict__["__name__"]
# Pairs materialized from an iterable or a mapping's
# items() are bounded: an evil sequence whose
# __getitem__ answers a pair forever (no __len__, no
# IndexError) hung list()/dict() in the constructor.
# A real dict/list/tuple/set is read from its actual
# storage, finite by construction, and is not bounded
# here; each pair is shape-checked as it is consumed,
# before the next one is asked for.
_PAIR_LIMIT = 100000


def _safe_type_name(value):
    """type(value)'s real name, never a metaclass
    __name__ answer (which can throw, lie, or be
    huge) in an error message."""
    try:
        name = _TYPE_NAME_DESCRIPTOR.__get__(type(value))
    except Exception:
        return "object"
    if type(name) is not str:
        return "object"
    return name[:128]


def _shallow_plain(value):
    """True for plain data small enough to repr in an
    error message: bounded depth, nodes, text length,
    and integer size, judged iteratively so a deeply
    nested or cyclic value answers False instead of
    recursing."""
    stack = [(value, 0)]
    nodes = 0
    while stack:
        current, depth = stack.pop()
        nodes += 1
        if nodes > 32 or depth > 4:
            return False
        if current is None or type(current) in (
                float, bool):
            continue
        if type(current) is int:
            if current.bit_length() > 4096:
                return False
            continue
        if type(current) in (str, bytes):
            if len(current) > 256:
                return False
            continue
        if type(current) in (tuple, list):
            stack.extend(
                (part, depth + 1) for part in current)
            continue
        return False
    return True


def _key_label(value, kind="key"):
    """A key named in an error message without asking
    its __repr__: a shallow plain washed key reprs as
    itself (a spelling, an identity tuple); anything
    else -- a foreign key whose __repr__ throws or
    lies, a deeply nested or huge plain key whose
    repr recurses or floods -- is type and length
    only, the length read through the base type's
    slot when there is one, never __len__."""
    washed = _plain_data(value)
    if _shallow_plain(washed):
        return repr(washed)
    length = None
    if _real_isinstance(value, str):
        length = str.__len__(value)
    elif _real_isinstance(value, tuple):
        length = tuple.__len__(value)
    elif _real_isinstance(value, list):
        length = list.__len__(value)
    elif _real_isinstance(value, bytes):
        length = bytes.__len__(value)
    elif _real_isinstance(value, dict):
        length = dict.__len__(value)
    elif _real_isinstance(value, (set, frozenset)):
        length = len(value) if type(value) in (
            set, frozenset) else None
    name = _safe_type_name(value)
    if length is None:
        return f"<{name} {kind}>"
    return f"<{name} {kind} len={length}>"


def _safe_value(value):
    """A stored value safe to hand out in a view, a
    repr, or an equality answer: washed plain when it
    is plain data, else its safe label -- a foreign
    value planted raw in the storage is never asked
    its __repr__/__eq__ by our own answers."""
    washed = _plain_data(value)
    return washed if _deeply_plain(washed) \
        else _key_label(value, kind="value")


def _key_error_arg(value):
    """The KeyError argument for a missing key: the
    shallow plain key itself, else its safe label, so
    str(KeyError) never runs an evil or deep repr."""
    washed = _plain_data(value)
    return washed if _shallow_plain(washed) \
        else _key_label(value)


def _plain_keys_equal(left, right):
    """Equality of two deeply plain keys without
    asking foreign code and without recursing: a
    deeply nested tuple key's == recursed raw, and a
    tuple holding a foreign part asked its __eq__.
    Numeric keys merge across int/float/bool exactly
    as dict merges them, nested parts included."""
    if not _deeply_plain(left) or not _deeply_plain(right):
        return False
    stack = [(left, right)]
    seen = set()
    while stack:
        first, second = stack.pop()
        if first is second:
            continue
        if type(first) in (int, float, bool) and \
                type(second) in (int, float, bool):
            if first != second:
                return False
            continue
        if type(first) is not type(second):
            return False
        if type(first) in (tuple, list):
            if len(first) != len(second):
                return False
            pair = (id(first), id(second))
            if pair in seen:
                continue
            seen.add(pair)
            stack.extend(zip(first, second))
            continue
        if first != second:
            return False
    return True


def _washed_plain_key(key):
    """(True, washed, hash) for a key whose washed
    form is deeply plain and hashable; (False,
    washed, None) otherwise, without ever asking the
    original key's __hash__/__eq__: a foreign key is
    not plain data, however its hash/eq claim a real
    spelling or identity, and a washed tuple holding
    a list (or nested past the hash recursion limit)
    cannot be a dict key at all."""
    if key is None or type(key) in (
            str, int, float, bytes, bool):
        return True, key, hash(key)
    washed = _plain_data(key)
    if not _deeply_plain(washed):
        return False, washed, None
    try:
        return True, washed, hash(washed)
    except MemoryError:
        raise
    except Exception:
        return False, washed, None


def _plain_map_from_pairs(pairs, reject_bad_key=False,
                          last_wins=True,
                          check_pair=None,
                          wash_values=True):
    """A plain dict built only from washed plain
    keys, duplicates merged over the washed
    plain keys alone -- never by
    inserting into a dict a foreign or unwashed
    EvilKey already stands in, whose stateful
    hash/eq merged its 999 over the genuine entry
    (explicit, identity, and registered maps alike),
    and never by inserting the foreign key itself,
    whose hash/eq would be asked by the next genuine
    store.  A non-deeply-plain washed key is refused
    (reject_bad_key) or dropped, unasked either way.
    check_pair(washed_key, value) may refuse a pair
    by raising, or drop it by returning False, as
    each pair is consumed.  Values are washed plain
    unless wash_values is False (rebuilding a live
    mapping in place preserves its values exactly).
    """
    out = []
    # Index over the washed plain keys only: they are
    # exact plain data, so a dict lookup asks no foreign
    # hash/eq, and hash-colliding plain keys (int keys
    # sharing one hash) merge in C instead of a Python
    # equality scan per bucket entry (1600 colliding
    # keys were quadratic).  Numeric keys merge across
    # int/float/bool exactly as dict merges them, and a
    # NaN key merges only with itself, as the scan did.
    index = {}
    for key, value in pairs:
        washed_key = key if key is None or type(key) in (
            str, int, float, bytes, bool) \
            else _plain_data(key)
        washed_value = value if not wash_values or \
            value is None or type(value) in (
                str, int, float, bytes, bool) \
            else _plain_data(value)
        if check_pair is not None and check_pair(
                washed_key, washed_value) is False:
            continue
        ok, washed_key, _hash_value = \
            _washed_plain_key(washed_key)
        if not ok:
            if reject_bad_key:
                raise TypeError(
                    "source override key must be plain "
                    "data (a spelling or (st_dev, "
                    f"st_ino) identity), not "
                    f"{_key_label(key)}")
            continue
        position = index.get(washed_key)
        if position is None:
            index[washed_key] = len(out)
            out.append((washed_key, washed_value))
        elif last_wins:
            out[position] = (
                out[position][0], washed_value)
    try:
        return dict(out)
    except MemoryError:
        raise
    except Exception:
        raise TypeError(
            "source override key must be plain data") \
            from None


def _rebuild_plain_mapping(mapping, plain_map):
    """Replace a live mapping's entries with a plain
    map's, by actual scan: clear, then insert only
    washed plain keys, so no planted key's hash/eq
    is asked by the rebuild itself.  The old entries
    are held until the rebuild is complete: releasing
    a planted EvilStr value mid-rebuild ran its
    weakref finalizer inside the clear, and the
    finalizer replaced the identity binding (or
    re-added the identity being removed) before the
    remaining entries landed.  Held here, it runs
    when this frame returns, where the caller's
    binding/content enforcement re-imposes the
    intended state."""
    _keepalive = list(dict.items(mapping))
    dict.clear(mapping)
    for key, value in dict.items(plain_map):
        dict.__setitem__(mapping, key, value)


def _washed_pair(pair):
    """One (key, text) pair, washed plain, shape-
    checked before anything else is consumed: a real
    tuple/list pair is judged by its actual storage;
    any other pair is iterated for at most three
    items, so an evil sequence pair answering forever
    is refused instead of unpacked forever."""
    if type(pair) in (tuple, list):
        if len(pair) != 2:
            raise TypeError(
                "source override entry must be a "
                "(key, text) pair, not "
                f"{_key_label(pair)}")
        return _plain_data(pair[0]), _plain_data(pair[1])
    washed = _plain_data(pair)
    if type(washed) in (tuple, list):
        if len(washed) != 2:
            raise TypeError(
                "source override entry must be a "
                "(key, text) pair, not "
                f"{_key_label(pair)}")
        return washed[0], washed[1]
    try:
        iterator = iter(pair)
    except TypeError:
        raise TypeError(
            "source override entry must be a "
            "(key, text) pair, not "
            f"{_key_label(pair)}") from None
    items = []
    for item in iterator:
        items.append(item)
        if len(items) > 2:
            raise TypeError(
                "source override entry must be a "
                "(key, text) pair, not "
                f"{_key_label(pair)}")
    if len(items) != 2:
        raise TypeError(
            "source override entry must be a "
            "(key, text) pair, not "
            f"{_key_label(pair)}")
    return _plain_data(items[0]), _plain_data(items[1])


def _bounded_washed_pairs(source):
    """Washed (key, text) pairs from a dict's actual
    storage, a real container's actual storage, a
    mapping's items(), or an iterable/sequence --
    the last two bounded (see _PAIR_LIMIT) and each
    pair shape-checked as consumed, so an evil
    sequence __getitem__ answering a pair forever
    is refused at the bound instead of hanging
    list()/dict() in the constructor."""
    if _real_isinstance(source, dict):
        for pair in dict.items(source):
            yield _washed_pair(pair)
        return
    bounded = True
    if _real_isinstance(source, list):
        iterable = list.__iter__(source)
        bounded = False
    elif _real_isinstance(source, tuple):
        iterable = tuple.__iter__(source)
        bounded = False
    elif _real_isinstance(source, set):
        iterable = set.__iter__(source)
        bounded = False
    elif _real_isinstance(source, frozenset):
        iterable = frozenset.__iter__(source)
        bounded = False
    elif _real_isinstance(
            source, collections.abc.Mapping):
        iterable = source.items()
    else:
        iterable = source
    count = 0
    for pair in iterable:
        count += 1
        if bounded and count > _PAIR_LIMIT:
            raise TypeError(
                "source overrides from an iterable or "
                f"mapping must have at most "
                f"{_PAIR_LIMIT} entries")
        yield _washed_pair(pair)


def _namespace_entry(base, name):
    """(present, entry) for `name` in a class namespace,
    scanned by genuine plain name: a namespace lookup
    by hash/eq could ask a planted EvilStr/foreign key
    claiming the name, exactly as an instance-storage
    lookup could."""
    namespace = _TYPE_DICT_DESCRIPTOR.__get__(base)
    for key, entry in namespace.items():
        if type(key) is str and key == name:
            return True, entry
    return False, None


def _protocol_attr(obj, name, getattr_fallback=False):
    """(present, value) for a protocol attribute, read
    without ever asking a planted key or a lying
    __getattribute__: actual instance storage first
    (see _actual_attr), then the type
    namespace entry in MRO order, binding a descriptor
    found there (a function, a property) through its
    own type's __get__.  A foreign key in the instance
    storage claiming `merged_over` with value None
    used to be asked its hash/eq by the getattr that
    judged the protocol, demoting a held identity map
    to a plain map that fell through to disk; the
    namespace read never consults that key, and a
    genuine instance entry answers before it.  With
    getattr_fallback (identity/registration only) a
    shape whose real storage hides behind a forged
    __dict__ descriptor still answers its stored
    attribute through one getattr, as before; a
    throwing property/descriptor propagates for the
    caller to wrap."""
    present, value = _actual_attr(obj, name)
    if present:
        return True, value
    for base in _TYPE_MRO_DESCRIPTOR.__get__(type(obj)):
        present, entry = _namespace_entry(base, name)
        if not present:
            continue
        for entry_base in _TYPE_MRO_DESCRIPTOR.__get__(
                type(entry)):
            has_get, getter = _namespace_entry(
                entry_base, "__get__")
            if has_get:
                return True, getter(entry, obj, type(obj))
        return True, entry
    if getattr_fallback:
        value = getattr(obj, name, None)
        return value is not None, value
    return False, None


def _real_merged_over_name(captured):
    """True when `captured` is one of the two real
    map types' own merged_over bound to an instance
    of that type (or a subclass): the compiler cannot
    isinstance the LSP type (and the LSP snapshot
    cannot isinstance the frozen type), so a real map
    whose registration map was deleted is otherwise
    indistinguishable from a claimed protocol shape
    that never carried one.  A claimed shape merely
    borrowing the honest merged_over function is not
    the real type -- its MRO carries neither real
    name -- and spoofing a real name in the MRO only
    earns a refusal."""
    try:
        func = getattr(captured, "__func__", None)
        qualname = getattr(
            func if func is not None else captured,
            "__qualname__", None)
    except (KeyboardInterrupt, MemoryError):
        # Deliberately raw: an interrupt is the user's,
        # and wrapping an allocation failure only masks
        # it.  Every other BaseException from foreign
        # code (SystemExit included) is a protocol
        # failure, never its raw exception.
        raise
    except BaseException as exc:
        raise TypeError(
            "source override protocol failed "
            f"({_safe_type_name(exc)}); refusing "
            "to fall back to the file on disk") \
            from None
    if qualname not in (
            "_SourceOverrides.merged_over",
            "_FrozenSourceOverrides.merged_over"):
        return False
    try:
        owner = getattr(captured, "__self__", None)
    except (KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:
        raise TypeError(
            "source override protocol failed "
            f"({_safe_type_name(exc)}); refusing "
            "to fall back to the file on disk") \
            from None
    if owner is None:
        return False
    return any(
        _TYPE_NAME_DESCRIPTOR.__get__(base) in (
            "_SourceOverrides",
            "_FrozenSourceOverrides")
        for base in _TYPE_MRO_DESCRIPTOR.__get__(
            type(owner)))


def _actual_instance_dict(obj):
    """obj's real instance __dict__, or None.

    `object.__getattribute__(obj, "__dict__")` is not
    actual storage when a subclass replaces `__dict__`
    itself with a descriptor: a property posing as
    `__dict__` answers a forged storage (999) over the
    held one (333), and every reader that trusted it
    took the forgery.  The genuine `__dict__` slot is
    the getset descriptor a base class in the MRO
    carries in its own namespace; a subclass property
    (or a descriptor borrowed from an unrelated type,
    whose __objclass__ is not in the MRO) is skipped,
    and the base descriptor reads the real storage.
    The MRO and each namespace are read through
    `type`'s own descriptors, never attribute lookup:
    a metaclass __mro__ property forging the MRO
    without the subclass that carries the forged
    __dict__ (or a metaclass __dict__ forging every
    namespace) bypassed the forgery check entirely
    and the fallback read the forged storage.  When
    no genuine descriptor survives in the real MRO
    there is no storage to trust here: None, and the
    caller's one getattr fallback reads the attribute
    itself from real storage instead."""
    cls = type(obj)
    mro = _TYPE_MRO_DESCRIPTOR.__get__(cls)
    forged = False
    for base in mro:
        present, descriptor = _namespace_entry(
            base, "__dict__")
        if not present:
            continue
        # Only the genuine __dict__ getset descriptor
        # reads storage: a __weakref__ descriptor (or
        # any other getset) renamed __dict__ in a
        # subclass -- its __objclass__ a base in the
        # MRO, so the old check accepted it -- answered
        # a weakref/None and the search stopped there,
        # never reaching the genuine descriptor in the
        # base.  Anything that is not the genuine slot
        # is a forgery to skip, not an answer.
        if type(descriptor) is \
                types.GetSetDescriptorType and \
                _GETSET_NAME_DESCRIPTOR.__get__(
                    descriptor) == "__dict__" and \
                any(candidate is
                    _GETSET_OBJCLASS_DESCRIPTOR.__get__(
                        descriptor)
                    for candidate in mro):
            try:
                storage = descriptor.__get__(obj, cls)
            except (TypeError, AttributeError):
                continue
            if _real_isinstance(storage, dict):
                return storage
            continue
        forged = True
    if forged:
        return None
    try:
        storage = object.__getattribute__(obj, "__dict__")
    except AttributeError:
        return None
    return storage \
        if _real_isinstance(storage, dict) else None


def _key_claims(key, plain_key):
    """Always False: a stored key's masquerade claim
    is never probed.  Asking a reversed EvilStr's
    __eq__ whether it claims plain_key ran foreign
    code inside deletion/assignment -- it flipped the
    winner to its 999 by mutating the map mid-scan,
    or threw SystemExit straight out of pop/setitem
    (only Exception was caught).  The claim needs no
    answer: every rebuild washes a kept masquerade to
    its stored fake key, where it can no longer claim
    the real key through any lookup, and a foreign
    key is dropped unasked by the same rebuild.  The
    entry therefore survives under its stored name,
    judged by storage exactly as lookup judges it."""
    return False


def _genuine_key(key, plain_key):
    """True when a stored key really is plain_key,
    judged by its washed actual storage: an EvilKey
    storing the real spelling and exposing a fake one
    is genuine, a reversed one storing the fake is
    not, and a foreign object merely claiming equality
    with a str/tuple key is not either.  The comparison
    itself never asks foreign code and never recurses:
    a washed key (or a tuple holding a foreign part)
    that is not deeply plain is not genuine, full
    stop -- comparing it with == ran a foreign __eq__
    that could throw out of a plain get or mutate the
    map mid-scan, and a deeply nested plain key's ==
    recursed raw."""
    if key is plain_key:
        return _deeply_plain(plain_key)
    if type(key) in (str, int, float, bytes, bool) \
            and type(plain_key) in \
            (str, int, float, bytes, bool):
        # Exact plain scalars compare as themselves,
        # numeric kinds merging as dict merges them;
        # no foreign code, no washing scan.  This is
        # the hot path of every lookup scan.
        if type(key) in (int, float, bool) and \
                type(plain_key) in (int, float, bool):
            return key == plain_key
        return type(key) is type(plain_key) \
            and key == plain_key
    washed = _plain_data(key)
    if not _deeply_plain(washed) or \
            not _deeply_plain(plain_key):
        return False
    return _plain_keys_equal(washed, plain_key)


def _drop_foreign_keys(mapping):
    """Rebuild a live mapping from washed plain keys
    only, by actual scan, without ever hashing or
    comparing a planted key.

    A foreign key claiming a plain key through
    stateful hash/eq would otherwise merge a later
    genuine store into its entry (dict.__setitem__
    asks the stored key) or be merged over by one,
    and an unwashed EvilKey kept by an earlier
    rebuild did exactly that: storing an unrelated
    spelling rebuilt the map, re-inserted the
    EvilKey as it stood, and its claimed equality
    merged its 999 over the genuine entry.  Such a
    key is never a spelling, an identity, or an
    attribute name, so dropping it loses no entry
    this code could ever answer for; a real-subclass
    (EvilKey/EvilTuple) entry is kept under its
    washed stored key, first genuine entry winning
    exactly as the lookup scan answered it.  The
    rebuild always runs -- an early return when
    nothing foreign stood left the unwashed EvilKey
    for the next plain store to merge into."""
    plain_map = _plain_map_from_pairs(
        list(dict.items(mapping)), last_wins=False,
        wash_values=False)
    _rebuild_plain_mapping(mapping, plain_map)


def _exact_plain_key(key):
    """True for a key that is exact plain data of a
    shallow shape (a spelling, an identity tuple):
    its hash/eq are the plain type's own, so a dict
    operation over only such keys asks no foreign
    code.  A subclass key, a foreign key, a tuple
    holding either, or a deeply nested tuple answers
    False and takes the washed-rebuild path."""
    if key is None or type(key) in (
            str, int, float, bytes, bool):
        return True
    if type(key) is tuple and len(key) <= 4:
        return all(part is None or type(part) in (
            str, int, float, bytes, bool)
            for part in key)
    return False


_EXACT_SCALAR_TYPES = frozenset(
    (str, int, float, bytes, bool, type(None)))


def _all_exact_plain_keys(mapping):
    """True when every stored key is exact plain data
    a dict operation may hash/compare in C without
    asking foreign code: exact scalar keys, or exact
    tuple keys whose parts are exact scalars (or
    tuples, which a shallow plain key's comparison
    never descends into).  Judged by the set of key
    types, a C-level scan with no per-key Python
    call: the per-key genuine scan made every get /
    setitem / pop quadratic in map size (800 keys,
    hundreds of thousands of genuine-key calls).  A
    subclass, foreign, or mixed scalar+tuple key
    answers False and takes the genuine scan."""
    key_types = set(map(type, dict.keys(mapping)))
    if key_types <= _EXACT_SCALAR_TYPES:
        return True
    if key_types == {tuple}:
        part_types = set(map(
            type, itertools.chain.from_iterable(
                dict.keys(mapping))))
        return part_types <= \
            _EXACT_SCALAR_TYPES | {tuple}
    return False


def _lookup_plain_entry(mapping, plain_key,
                        default=None):
    """plain_key's genuine entry, judged by actual
    storage in both evil directions (see the map
    types' _lookup_plain): a dict lookup when every
    stored key is exact plain (no planted hash/eq
    can be asked, no masquerade can win), else the
    genuine scan, first genuine entry winning."""
    if not _deeply_plain(plain_key):
        return default
    if _exact_plain_key(plain_key) and \
            _all_exact_plain_keys(mapping):
        missing = object()
        value = dict.get(mapping, plain_key, missing)
        return default if value is missing else value
    return _lookup_plain_scan(mapping, plain_key,
                              default)


def _lookup_plain_scan(mapping, plain_key,
                       default=None):
    for key, text in list(dict.items(mapping)):
        if type(key) is str and type(plain_key) is str:
            if key == plain_key:
                return text
            continue
        if _genuine_key(key, plain_key):
            return text
    return default


def _pop_plain_entry(mapping, plain_key,
                     default=None):
    """Pop plain_key's genuine entry (see the map
    types' _pop_plain): dict.pop when only exact
    plain keys stand, else a washed rebuild of the
    remaining entries, masquerades kept washed to
    their stored fake key, foreign keys dropped
    unasked."""
    if not _deeply_plain(plain_key):
        return default
    if _exact_plain_key(plain_key) and \
            _all_exact_plain_keys(mapping):
        missing = object()
        value = dict.pop(mapping, plain_key, missing)
        return default if value is missing else value
    missing = object()
    value = missing
    keep = []
    for key, text in list(dict.items(mapping)):
        if type(key) is str and \
                type(plain_key) is str:
            genuine = key == plain_key
        else:
            genuine = _genuine_key(
                key, plain_key)
        if genuine:
            if value is missing:
                value = text
        else:
            keep.append((key, text))
    _rebuild_plain_mapping(
        mapping,
        _plain_map_from_pairs(
            keep, last_wins=False,
            wash_values=False))
    return default if value is missing else value


def _store_plain_entry(mapping, plain_key, value):
    """Store plain_key's entry without asking a
    planted key's hash/eq (see the map types'
    _store_plain).  The replaced value is held until
    the store lands: releasing a planted EvilStr
    mid-store ran its weakref finalizer inside the
    operation, replacing the identity binding before
    the caller's enforcement could re-impose it."""
    ok, washed_key, _hash = _washed_plain_key(
        plain_key)
    if not ok:
        raise TypeError(
            "source override key must be plain "
            "data (a spelling or (st_dev, st_ino) "
            f"identity), not {_key_label(plain_key)}")
    _keepalive = _lookup_plain_entry(
        mapping, washed_key)
    if _exact_plain_key(washed_key) and \
            _all_exact_plain_keys(mapping):
        dict.__setitem__(mapping, washed_key, value)
        return
    _pop_plain_entry(mapping, washed_key)
    dict.__setitem__(mapping, washed_key, value)


def _actual_attr(obj, name):
    """(present, value) for `name` in obj's actual
    instance storage, never through a property or an
    overridden __getattribute__ posing as it: a lying
    subclass stores the held identity map (222) in its
    __dict__ and answers 999 to attribute reads, and
    wrapping/updating/merging it must take the storage,
    not the answer.  The storage dict itself is read
    past a forged `__dict__` descriptor (see
    _actual_instance_dict), and an entry whose key
    merely masquerades as `name` (reversed EvilKey:
    stored fake, exposing `name`) is not presence: it
    is deleted from the real storage by washed
    rebuild, so a caller's getattr fallback cannot
    resurrect it through the instance-dict lookup its
    eq would win.  A foreign key in the storage is
    dropped unasked by the same rebuild: left
    standing, the getattr fallback would ask its
    __eq__ through that lookup."""
    storage = _actual_instance_dict(obj)
    if storage is None:
        return False, None
    snapshot = list(dict.items(storage))
    for key, value in snapshot:
        if _genuine_key(key, name):
            return True, value
    # Rebuild washed: a masquerade key is kept under
    # its stored fake name (its __eq__ is never asked,
    # see _key_claims), a foreign key dropped
    # unasked, so no later lookup can resurrect either
    # as `name`.
    _rebuild_plain_mapping(
        storage,
        _plain_map_from_pairs(
            snapshot, last_wins=False,
            wash_values=False))
    return False, None



def _storage_entry(obj, name):
    """(present, value) for `name` in obj's actual
    instance storage, by genuine plain name, without
    rebuilding the storage or asking a planted key:
    the read-only probe the shadow/binding checks
    use, where _actual_attr's washed rebuild would
    itself release a planted value's finalizer."""
    storage = _actual_instance_dict(obj)
    if storage is None:
        return False, None
    for key, value in list(dict.items(storage)):
        if _genuine_key(key, name):
            return True, value
    return False, None


def _merged_over_shadowed(obj):
    """True when `merged_over` is shadowed on a map
    carrying the real protocol shape: an instance
    entry over the type's own merged_over, or a
    plain non-callable namespace entry (a subclass's
    `merged_over = None`) over a real map type's.

    Shadowing demoted a held identity map to a plain
    map in the compiler (caller identity 333 lost to
    the package 999, third spelling to disk) while
    the LSP merge, reading actual storage, still
    answered 333 -- the same map, opposite winners
    by channel, preserved through pickle.  Deleting
    `_explicit_identities` and shadowing with a
    lambda likewise hid the real type from the
    deleted-registration refusal.  A claimed shape
    in real form (identity and/or registration maps
    in actual storage) is judged the same: its
    protocol merged_over belongs on its type, never
    in instance storage.  A foreign/masquerade key
    claiming the name is not presence (genuine scan,
    unasked), a descriptor entry (property, custom
    method) is not a plain shadow, and a plain dict
    carrying no protocol map is not shadowed."""
    storage = _actual_instance_dict(obj)
    identity_present = registered_present = False
    merged_present = False
    if storage is not None:
        for key in list(dict.keys(storage)):
            if _genuine_key(
                    key, "_identity_texts"):
                identity_present = True
            elif _genuine_key(
                    key, "_explicit_identities"):
                registered_present = True
            elif _genuine_key(
                    key, "merged_over"):
                merged_present = True
    mro = _TYPE_MRO_DESCRIPTOR.__get__(type(obj))
    real_base = any(
        _TYPE_NAME_DESCRIPTOR.__get__(base) in (
            "_SourceOverrides",
            "_FrozenSourceOverrides")
        for base in mro)
    real_shape = real_base or identity_present or \
        registered_present
    if merged_present and real_shape:
        return True
    if not real_shape:
        return False
    for base in mro:
        present, entry = _namespace_entry(
            base, "merged_over")
        if not present:
            continue
        for entry_base in \
                _TYPE_MRO_DESCRIPTOR.__get__(
                    type(entry)):
            has_get, _getter = _namespace_entry(
                entry_base, "__get__")
            if has_get:
                return False
        return not callable(entry)
    return False


def _check_merged_over_shadow(obj):
    if _merged_over_shadowed(obj):
        raise TypeError(
            "source override merged_over must not "
            "be shadowed on an identity-resolving "
            "map; refusing to demote it to a plain "
            "map and fall back to the file on disk")


def _enforce_protocol_state(obj, identity_live,
                            registered_live,
                            fixes=()):
    """Re-impose the protocol bindings (and the
    affected entries in `fixes`: (mapping, key,
    present, value)) after foreign code may have
    run inside an operation.

    A mapping whose items() replaced or deleted the
    `_identity_texts` / `_explicit_identities`
    binding during update left the writeback in the
    old, unbound dict while reads took the planted
    binding (999 over the held 333, or a silently
    broken map); a weakref finalizer of a planted
    EvilStr value did the same inside pop/setitem,
    resurrecting a popped identity or overriding
    the text just stored.  The captured live maps
    are therefore rebound into actual storage and
    the affected entries re-applied, then verified
    after the planted objects held during the
    rebind are released -- releasing them is what
    runs the finalizer, which may plant again, so
    the loop repeats (bounded) until the state
    stands as intended."""
    missing = object()
    for _attempt in range(100):
        keepalive = []
        storage = _actual_instance_dict(obj)
        for name, live in (
                ("_identity_texts", identity_live),
                ("_explicit_identities",
                 registered_live)):
            if live is None:
                continue
            if storage is not None:
                present, current = _storage_entry(
                    obj, name)
                if not present or current is not live:
                    if present:
                        keepalive.append(current)
                    dict.__setitem__(
                        storage, name, live)
            else:
                object.__setattr__(obj, name, live)
        for mapping, key, present, value in fixes:
            current = _lookup_plain_entry(
                mapping, key, missing)
            if present:
                if current is missing or \
                        current is not value:
                    if current is not missing:
                        keepalive.append(current)
                    _store_plain_entry(
                        mapping, key, value)
            elif current is not missing:
                keepalive.append(current)
                _pop_plain_entry(mapping, key)
        del keepalive
        storage = _actual_instance_dict(obj)
        if storage is not None:
            bound = True
            for name, live in (
                    ("_identity_texts",
                     identity_live),
                    ("_explicit_identities",
                     registered_live)):
                if live is None:
                    continue
                present, current = _storage_entry(
                    obj, name)
                if not present or current is not live:
                    bound = False
                    break
            if not bound:
                continue
        settled = True
        for mapping, key, present, value in fixes:
            current = _lookup_plain_entry(
                mapping, key, missing)
            if present:
                if current is missing or \
                        current is not value:
                    settled = False
                    break
            elif current is not missing:
                settled = False
                break
        if settled:
            return
    raise TypeError(
        "source override protocol state kept "
        "changing under foreign finalizers; "
        "refusing to answer from a planted map")


def _enforce_plain_maps(obj, identity_live,
                        registered_live, intended):
    """Write every intended plain map back into its
    live mapping and rebind the protocol maps,
    verified after planted objects are released
    (see _enforce_protocol_state): update/clear
    writeback, where a finalizer or an evil items()
    may have replaced a binding, deleted it, or
    mutated a live map's contents after the
    snapshots were taken.  `intended` is
    ((live mapping, plain map), ...)."""
    for _attempt in range(100):
        keepalive = []
        for mapping, plain_map in intended:
            keepalive.extend(
                dict.values(mapping))
            keepalive.extend(
                dict.keys(mapping))
            _rebuild_plain_mapping(mapping, plain_map)
        storage = _actual_instance_dict(obj)
        for name, live in (
                ("_identity_texts", identity_live),
                ("_explicit_identities",
                 registered_live)):
            if live is None:
                continue
            if storage is not None:
                present, current = _storage_entry(
                    obj, name)
                if not present or current is not live:
                    if present:
                        keepalive.append(current)
                    dict.__setitem__(
                        storage, name, live)
            else:
                object.__setattr__(obj, name, live)
        del keepalive
        storage = _actual_instance_dict(obj)
        if storage is not None:
            bound = True
            for name, live in (
                    ("_identity_texts",
                     identity_live),
                    ("_explicit_identities",
                     registered_live)):
                if live is None:
                    continue
                present, current = _storage_entry(
                    obj, name)
                if not present or current is not live:
                    bound = False
                    break
            if not bound:
                continue
        settled = True
        for mapping, plain_map in intended:
            if tuple(map(id, dict.keys(mapping))) != \
                    tuple(map(
                        id, dict.keys(plain_map))) or \
                    tuple(map(
                        id, dict.values(mapping))) != \
                    tuple(map(
                        id, dict.values(plain_map))):
                settled = False
                break
        if settled:
            return
    raise TypeError(
        "source override protocol state kept "
        "changing under foreign finalizers; "
        "refusing to answer from a planted map")


class _SourceOverrides(dict):
    """{realpath: winner text} for the compiler, resolving
    a hardlink name nobody opened by file identity.

    The compiler looks the map up by the candidate's exact
    realpath.  A symlinked spelling realpaths onto the open
    document's key, but a hardlink name realpaths to
    itself: keying only the open spellings let an import
    through a third hardlink name read the stale bytes on
    disk while hover and the path index resolved the open
    winner.  An exact key still wins first (the fallback
    for a document that could not be statted); on a miss
    the candidate is statted and its (st_dev, st_ino)
    identity answers with the first-opened winner's text.
    The resolved alias is not inserted: the map is a
    per-batch snapshot, and its items stay exactly the
    open spellings.

    Every explicit spelling's identity is registered when
    the spelling is created or inserted
    (`_explicit_identities`: spelling -> identity), while
    the file can still be statted.  Deletion and merging
    consult that registration before statting again, so
    unlinking the last explicit spelling's file does not
    strand its identity text for a third name to
    resurrect, and an explicit-only caller whose spelling
    was deleted before `merged_over` still wins by file.
    A spelling inserted while its file cannot be statted
    registers nothing until a later insertion, copy, or
    merge can stat it.

    Mutation keeps the two maps consistent: replacing the
    first explicit spelling of a file whose identity text
    mirrors its old text moves the identity text with it
    (a declared identity winner that differs from the
    explicit text is left standing), `setdefault` honours
    presence by identity, and `|`, `|=`, `update`, and
    `copy` carry the identity texts and registrations
    instead of dropping them into a plain dict.  A
    non-str text is refused by every mutation
    (`__setitem__`, `update`, `setdefault`) exactly as
    by the constructor, before anything is inserted:
    accepting a None there let it read back as absence
    and fall through to disk.  Wrapping, `update`, `|`,
    and `__ror__` adopt identity state only from this
    real type; a claimed protocol shape is an explicit
    map there, on this side and the compiler's frozen
    map alike -- the protocol shape is adopted only by
    `merged_over`, the cross-type merge channel.
    `copy.copy` is `copy`, and pickling roundtrips the
    explicit map, the identity texts, and the
    registrations as fresh copies.  Construction takes
    keyword entries exactly as `dict` does
    (`_SourceOverrides(a="...")`); `identity_texts` and
    `explicit_identities` are the two reserved keyword
    names and are never entries.  An identity text keyed
    by anything but a valid (st_dev, st_ino) identity is
    refused at construction and at unpickling: such a key
    can never match a statted file, so accepting it only
    hid a caller bug behind a winner that never wins.

    Nothing here trusts a subclass or a claimed protocol
    shape beyond its actual storage: wrapping, updating,
    copying, and merging read the identity and
    registration maps from the instance __dict__ (never
    through helpers, properties, or __getattribute__ a
    lying subclass overrides), each protocol attribute
    is copied the moment it is read -- before the next
    attribute is read, so a later getter cannot rewrite
    the dict an earlier one handed over -- and every
    key, text, and identity is frozen to a plain
    str/tuple/int from its actual storage, so an
    EvilStr/EvilTuple/EvilKey storing 222 cannot expose
    999 through equality, hashing, or encoding once it
    has been validated or frozen.  The reversed forms
    -- storing a fake spelling/identity, exposing the
    real one through hash/eq -- are judged by storage
    too: lookup ignores them for the real key, every
    rebuild washes them to their stored fake name
    (their __eq__ is never asked), and a
    `__dict__` descriptor on a subclass forging the
    whole instance storage is bypassed for the base
    type's real slot.  Real-type judgements never ask
    isinstance, which consults __class__: a claimed dict
    whose __class__ property answers this type (with no
    merged_over) is a claimed map, explicit only in
    wrap/update, exactly as a claim without the spoof
    is; a value claiming str/tuple/dict the same way is
    refused as the non-str/non-dict it is.  A non-str
    text mutated into the storage is refused at every
    read that would answer it, and clear judges both
    protocol maps before clearing anything."""

    @staticmethod
    def _valid_identity(identity):
        # Judged by actual tuple storage: an EvilTuple
        # storing (dev, ino) and exposing another pair
        # through __iter__/__getitem__/__len__ is the
        # stored pair, and an EvilInt part is its stored
        # int (0 stored is invalid however it displays).
        # A value merely claiming tuple/int through
        # __class__ is not one: it answers False here,
        # never the base slot's raw TypeError.
        if type(identity) is tuple and \
                len(identity) == 2 and \
                type(identity[0]) is int and \
                type(identity[1]) is int:
            return identity[1] != 0
        return _real_isinstance(identity, tuple) and \
            tuple.__len__(identity) == 2 and \
            all(_real_isinstance(part, int) and
                not _real_isinstance(part, bool)
                for part in tuple.__iter__(identity)) and \
            _plain_data(tuple.__getitem__(identity, 1)) != 0

    @classmethod
    def _actual_map(cls, value):
        """A plain-dict copy of a dict's actual storage,
        never its possibly overridden items()/keys(),
        built only from washed plain keys with
        duplicates merged by genuine scan.  A foreign
        key whose stateful hash/eq claims a genuine
        spelling or identity is refused with a
        TypeError, never inserted -- inserting it (or
        inserting the genuine key beside it) asked its
        hash/eq and merged its 999 over the genuine
        entry, in the explicit, identity, and
        registered maps alike."""
        return _plain_map_from_pairs(
            list(dict.items(value)),
            reject_bad_key=True)

    @staticmethod
    def _checked_text(text, key=None, identity=False):
        """A stored text judged at read time, plain.

        Construction and mutation refuse a non-str text,
        but one mutated into the storage afterwards read
        back through get as None -- indistinguishable
        from absence, falling through to disk -- while
        `in` still answered True.  Every read that
        answers a stored text therefore judges it here,
        explicit and identity alike: a non-str (a claimed
        str through __class__ included) is a TypeError,
        never absence.  The key is named by safe label,
        never its repr."""
        plain = _plain_data(text)
        if not _real_isinstance(plain, str):
            if identity:
                raise TypeError(
                    "source override identity text must "
                    f"be str, not {_safe_type_name(plain)}")
            raise TypeError(
                f"source override for {_key_label(key)} "
                f"must be str, not "
                f"{_safe_type_name(plain)}")
        return plain

    @staticmethod
    def _lookup_plain(mapping, plain_key, default=None):
        # Judged by actual storage in both evil
        # directions, exactly as the other map type's
        # lookup: an EvilKey storing the spelling and
        # lying about its hash hides the entry from
        # the plain hash, and a reversed EvilKey
        # storing a fake spelling and exposing the
        # real one through eq wins the plain fast
        # path for an entry that is not the real
        # key's at all.  _lookup_plain_entry answers
        # by dict lookup only when every stored key
        # is exact plain (no planted hash/eq can be
        # asked, no masquerade can win), else by the
        # genuine scan; a non-deeply-plain key answers
        # the default unasked.
        return _lookup_plain_entry(
            mapping, plain_key, default)


    @staticmethod
    def _pop_plain(mapping, plain_key, default=None):
        # Pop plain_key's genuine entry by actual
        # storage: a reversed EvilKey claiming
        # plain_key is kept only washed to its stored
        # fake key (its __eq__ is never asked), so
        # storing the genuine key afterwards cannot
        # merge into it and a later lookup cannot
        # resurrect it as plain_key.  Deletion is
        # dict.pop only when exact plain keys stand,
        # else a washed rebuild of the remaining
        # entries, never dict.pop on a planted key:
        # an EvilKey whose hash throws made pop, del,
        # setitem, and popitem throw its raw
        # RuntimeError.  Foreign keys are dropped
        # unasked by the rebuild.
        return _pop_plain_entry(
            mapping, plain_key, default)


    @classmethod
    def _store_plain(cls, mapping, plain_key, value):
        # Store without asking a planted key's
        # hash/eq: the pop rebuild drops foreign keys
        # unasked and washes EvilKeys (a masquerade
        # to its stored fake key, its __eq__ unasked),
        # so the plain store cannot merge into a
        # planted entry.
        _store_plain_entry(mapping, plain_key, value)


    def _identity_map(self):
        # Actual instance storage, never a property
        # or __getattribute__ answer; internal
        # callers reach this through the class so a
        # subclass override of the helper itself is
        # never dispatched either.  A shadowed
        # merged_over is refused here, at every read
        # of the identity map, so no channel (get,
        # merge, copy, pickle) demotes the held map
        # to plain/disk while another answers 333.
        _check_merged_over_shadow(self)
        _present, identity_texts = _actual_attr(
            self, "_identity_texts")
        if not _real_isinstance(identity_texts, dict):
            raise TypeError(
                "source override identity texts must "
                f"be a dict, not "
                f"{_safe_type_name(identity_texts)}")
        return identity_texts


    def _registered_map(self):
        _present, registered = _actual_attr(
            self, "_explicit_identities")
        if not _real_isinstance(registered, dict):
            raise TypeError(
                "source override explicit identities must "
                f"be a dict, not {_safe_type_name(registered)}")
        return registered

    @classmethod
    def _speaks_protocol(cls, side):
        """True when `side` may bequeath identity texts
        and registrations: the real protocol type, or a
        dict carrying the protocol shape -- an
        `_identity_texts` dict plus a callable
        `merged_over` (the same shape the compiler's
        _is_source_overrides checks).  A plain mapping
        merely claiming the attribute names, on either
        side of a merge, is an explicit map only: its
        claimed identity and registrations are never
        adopted, so a package-side claim cannot replace
        the held text any more than a caller-side claim
        can.  This is a probe only; adoption goes
        through _side_snapshot, which reads each
        attribute once and copies it before reading the
        next, so judging here and re-reading there can
        never be the merge's answer."""
        if _real_isinstance(side, _SourceOverrides):
            return True
        if not _real_isinstance(side, dict):
            return False
        try:
            _present, identity_texts = _protocol_attr(
                side, "_identity_texts",
                getattr_fallback=True)
            if not _real_isinstance(identity_texts, dict):
                return False
            _present, merged_over = _protocol_attr(
                side, "merged_over")
            return callable(merged_over)
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException:
            return False

    @classmethod
    def _side_identity_texts(cls, side):
        return cls._side_snapshot(side)[0]

    @classmethod
    def _side_registered(cls, side):
        return cls._side_snapshot(side)[1]

    @classmethod
    def _frozen_registrations(cls, registered):
        """Registrations frozen from actual storage:
        only valid identities, built only from washed
        plain spelling keys by genuine scan.  A foreign
        spelling key claiming a genuine spelling is
        dropped unasked, never inserted to merge its
        fake identity over the genuine registration."""
        if not _real_isinstance(registered, dict):
            return {}
        return _plain_map_from_pairs(
            (key, identity_value)
            for key, identity_value in
            dict.items(registered)
            if cls._valid_identity(identity_value))

    @classmethod
    def _side_snapshot_storage(cls, side):
        """Identity/registration data frozen from
        actual storage (or a plain namespace dict)
        with no foreign code run, or None for a
        non-dict side.

        Both merge sides are frozen this way before
        either side's protocol getter or items() is
        allowed to run: a package getter (or a
        weakref finalizer inside its items())
        rewriting the caller's identity dict before
        the caller was read flipped the winner from
        the held 333 to 999.  A property-backed map
        is not captured here -- reading it is the
        foreign code this freeze precedes -- and is
        read, once and frozen immediately, by
        _side_snapshot_inner, caller side first."""
        if not _real_isinstance(side, dict):
            return None
        result = {"shadowed":
                  _merged_over_shadowed(side)}
        mro = _TYPE_MRO_DESCRIPTOR.__get__(type(side))
        for name, key in (
                ("_identity_texts", "identity"),
                ("_explicit_identities",
                 "registered")):
            present, value = _storage_entry(side, name)
            if not present:
                for base in mro:
                    found, entry = _namespace_entry(
                        base, name)
                    if not found:
                        continue
                    if _real_isinstance(entry, dict):
                        present, value = True, entry
                    break
            result[key + "_present"] = present
            result[key + "_value"] = value
            if present and _real_isinstance(
                    value, dict):
                result[key] = cls._actual_map(value) \
                    if key == "identity" else \
                    cls._frozen_registrations(value)
            else:
                result[key] = None
        return result

    @classmethod
    def _side_snapshot(cls, side, prefrozen=None):
        """(identity texts, registrations) frozen from
        one read of each protocol attribute, each copied
        the moment it is read.

        Judging the protocol shape and then re-reading
        `_identity_texts` / `_explicit_identities` for
        the adoption let a stateful property answer the
        shape check with the held text (222) and the
        adoption with a swapped one (999); reading both
        attributes and only then copying let the second
        getter (`_explicit_identities`, or `merged_over`
        itself) rewrite the dict the first one handed
        over before the copy.  Each attribute is
        therefore read exactly once here -- actual
        instance storage first, then the type namespace,
        never a getattr a planted foreign key claiming
        `merged_over` could answer (see _protocol_attr)
        -- and frozen from its actual dict storage
        before the next attribute is read; the merge
        works only on the frozen copies.  Storage data
        may arrive prefrozen by
        _side_snapshot_storage, taken from both sides
        before any foreign code ran.  The real
        type's maps come from its actual instance
        storage, never through a lying subclass's
        property, helper, or __getattribute__, and a
        real map whose identity (or registration) map
        was deleted or set to None is refused here
        exactly as the caller side refuses it, on
        either side of the merge -- demoting it to a
        plain map silently fell through to disk.  A
        shadowed merged_over (instance entry, or a
        subclass's plain non-callable) on a map in
        real shape is refused the same way, never
        demoted.  The
        protocol gate for a claimed dict is: its one
        identity read is a dict and its one
        `merged_over` read is callable -- a claimed
        identity without that shape freezes to nothing,
        on either side, unless it carries the rest of
        the real shape (a callable `merged_over` plus a
        registration dict) with the identity map itself
        deleted/None, which is a broken real map, not
        a claim, and is refused the same way.  A
        throwing protocol property is wrapped in a
        TypeError, never its raw exception -- SystemExit
        and every other BaseException included, except
        KeyboardInterrupt (the user's interrupt) and
        MemoryError, which stay raw deliberately."""
        try:
            return cls._side_snapshot_inner(
                side, prefrozen)
        except TypeError:
            raise
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:
            raise TypeError(
                "source override protocol failed "
                f"({_safe_type_name(exc)}); refusing "
                "to fall back to the file on disk") \
                from None


    @classmethod
    def _side_snapshot_inner(cls, side, prefrozen=None):
        if prefrozen is None:
            prefrozen = cls._side_snapshot_storage(side)
        if prefrozen is not None and \
                prefrozen["shadowed"]:
            _check_merged_over_shadow(side)
        if _real_isinstance(side, _SourceOverrides):
            # The real type: a deleted/None/non-dict
            # identity or registration map refuses,
            # caller and package alike.
            if prefrozen["identity"] is None:
                _SourceOverrides._identity_map(side)
            if prefrozen["registered"] is None and \
                    not prefrozen["registered_present"]:
                _SourceOverrides._registered_map(side)
            if prefrozen["registered_present"] and \
                    not _real_isinstance(
                        prefrozen["registered_value"],
                        dict):
                _SourceOverrides._registered_map(side)
            return prefrozen["identity"], \
                prefrozen["registered"] or {}
        if not _real_isinstance(side, dict):
            return {}, {}
        if prefrozen["identity_present"]:
            identity_texts = \
                prefrozen["identity_value"]
            identity = prefrozen["identity"]
        else:
            _present, identity_texts = _protocol_attr(
                side, "_identity_texts",
                getattr_fallback=True)
            identity = cls._actual_map(identity_texts) \
                if _real_isinstance(
                    identity_texts, dict) else None
        # Frozen now, before `merged_over` is read: that
        # getter (or the registration getter after it)
        # rewriting this very dict cannot move the copy.
        merged_present, merged_over = _protocol_attr(
            side, "merged_over")
        if identity is None or not callable(merged_over):
            if merged_present and \
                    not callable(merged_over) and \
                    (identity is not None or
                     prefrozen["identity_present"] or
                     prefrozen["registered_present"]):
                # merged_over present but shadowed to a
                # non-callable on a map carrying the
                # protocol maps: refused, never demoted
                # to plain/disk.
                raise TypeError(
                    "source override merged_over must "
                    "not be shadowed on an "
                    "identity-resolving map; refusing "
                    "to demote it to a plain map and "
                    "fall back to the file on disk")
            if identity is None and \
                    callable(merged_over) and \
                    _real_merged_over_name(merged_over):
                raise TypeError(
                    "source override identity texts "
                    "must be a dict, not "
                    f"{_safe_type_name(identity_texts)}")
            if identity is None and \
                    callable(merged_over):
                if prefrozen["registered_present"]:
                    registered = \
                        prefrozen["registered_value"]
                else:
                    _present, registered = \
                        _protocol_attr(
                            side,
                            "_explicit_identities",
                            getattr_fallback=True)
                if _real_isinstance(registered, dict):
                    raise TypeError(
                        "source override identity texts "
                        "must be a dict, not "
                        f"{_safe_type_name(identity_texts)}")
            return {}, {}
        if prefrozen["registered_present"]:
            registered = prefrozen["registered_value"]
            registrations = prefrozen["registered"]
        else:
            _present, registered = _protocol_attr(
                side, "_explicit_identities",
                getattr_fallback=True)
            registrations = \
                cls._frozen_registrations(registered)
        if _real_merged_over_name(merged_over) and \
                not _real_isinstance(registered, dict):
            raise TypeError(
                "source override explicit identities "
                "must be a dict, not "
                f"{_safe_type_name(registered)}")
        return identity, registrations or {}


    @classmethod
    def _identity_for(cls, key, registered):
        """The identity registered for `key`, else the
        identity it stats to now.  Registration first: it
        names the file the explicit text was inserted
        for, even after that spelling is unlinked or the
        name is recreated as a different file."""
        plain_key = _plain_data(key)
        identity = cls._lookup_plain(
            registered, plain_key) \
            if _real_isinstance(registered, dict) else None
        if cls._valid_identity(identity):
            return _plain_data(identity)
        if _real_isinstance(plain_key, str):
            return _file_identity(plain_key)
        return None

    @staticmethod
    def _materialize_pairs(args, kwargs,
                           check_text=False):
        """Explicit (key, text) pairs from dict-style
        arguments, frozen plain.  A dict argument is
        read from its actual storage, never through
        keys()/__getitem__/items() a lying subclass
        overrides; any other mapping or iterable is
        consumed bounded, each pair shape-checked as
        it arrives, so an evil sequence whose
        __getitem__ answers a pair forever is refused
        at the bound instead of hanging list()/dict()
        in the constructor."""
        if len(args) > 1:
            raise TypeError(
                "expected at most 1 argument, got "
                f"{len(args)}")
        pairs = []
        source_pairs = _bounded_washed_pairs(args[0]) \
            if args else ()
        for key, text in source_pairs:
            # Each pair judged as consumed, before the
            # next is asked for: a foreign key (or, for
            # update, a non-str text) in an evil
            # sequence is refused at that pair, not
            # after the whole bounded consumption.
            ok, _washed, _hash = _washed_plain_key(key)
            if not ok:
                raise TypeError(
                    "source override key must be plain "
                    "data (a spelling or (st_dev, "
                    f"st_ino) identity), not "
                    f"{_key_label(key)}")
            if check_text and \
                    not _real_isinstance(text, str):
                raise TypeError(
                    f"source override for "
                    f"{_key_label(key)} must be str, "
                    f"not {_safe_type_name(text)}")
            pairs.append((key, text))
        pairs.extend(
            (_plain_data(key), _plain_data(text))
            for key, text in kwargs.items())
        return pairs

    def __setattr__(self, name, value):
        # Assigning either protocol map freezes a plain
        # copy of its actual storage at assignment time,
        # so an EvilKey/EvilTuple planted by assignment
        # cannot expose its display value to later reads,
        # and mutating the assigned dict afterwards does
        # not move this map.  A non-dict assignment is
        # stored as it stands, for the readers that
        # refuse it to refuse exactly what was assigned.
        if name in ("_identity_texts",
                    "_explicit_identities") and \
                _real_isinstance(value, dict):
            value = _SourceOverrides._actual_map(value)
        object.__setattr__(self, name, value)

    def __init__(self, *args, identity_texts=None,
                 explicit_identities=None, **kwargs):
        # Foreign code in the arguments (a mapping's
        # items(), a protocol getter) that throws --
        # SystemExit included -- answers a TypeError,
        # never its raw exception; KeyboardInterrupt
        # and MemoryError stay raw deliberately.
        try:
            _SourceOverrides._init_inner(self, *args, identity_texts=identity_texts,
                explicit_identities=explicit_identities,
                **kwargs)
        except TypeError:
            raise
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:
            raise TypeError(
                "source override protocol failed "
                f"({_safe_type_name(exc)}); refusing "
                "to fall back to the file on disk") \
                from None

    def _init_inner(self, *args, identity_texts=None,
                 explicit_identities=None, **kwargs):
        # Keyword entries are explicit entries, exactly
        # as dict takes them; identity_texts and
        # explicit_identities above are the reserved
        # names.  A single mapping carrying the protocol
        # (another _SourceOverrides) bequeaths its
        # identity texts and registrations unless they
        # are passed explicitly, so wrapping a map never
        # silently drops identity resolution the way
        # `o | {}` used to drop it into a plain dict.
        # The bequest is read from the source's actual
        # instance storage and frozen plain the moment
        # each map is read: a lying subclass's
        # _identity_map/_registered_map helpers, property,
        # or __getattribute__ answering 999 over stored
        # 222 is never consulted.
        source = args[0] if len(args) == 1 else None
        inherited_identity = None
        inherited_registered = {}
        if _real_isinstance(source, _SourceOverrides):
            # Only the real protocol type bequeaths: a
            # plain mapping merely claiming the attribute
            # names is an explicit map, its claimed
            # identity never adopted.
            inherited_identity = self._actual_map(
                _SourceOverrides._identity_map(source))
            inherited_registered = self._actual_map(
                _SourceOverrides._registered_map(source))
        if identity_texts is not None and \
                not _real_isinstance(identity_texts, dict):
            raise TypeError(
                "source override identity texts must be a "
                f"dict, not {_safe_type_name(identity_texts)}")
        if explicit_identities is not None and \
                not _real_isinstance(explicit_identities, dict):
            raise TypeError(
                "source override explicit identities must "
                "be a dict, not "
                f"{_safe_type_name(explicit_identities)}")
        # Copied and frozen plain, never shared by
        # reference: the caller may keep mutating its own
        # map (the server's cache) while a merged copy is
        # compiling, and the reverse.  Presence is
        # `is not None`, not truthiness: an empty explicit
        # map carrying only identity texts is still an
        # identity-resolving map.
        frozen_identity = self._actual_map(identity_texts) \
            if identity_texts is not None \
            else inherited_identity
        frozen_registered = self._actual_map(
            explicit_identities) \
            if explicit_identities is not None \
            else inherited_registered
        # Explicit entries deduped last-wins with dict
        # semantics (first position, last value), keys
        # and texts already plain.
        explicit = _plain_map_from_pairs(
            self._materialize_pairs(args, kwargs),
            reject_bad_key=True)
        dict.__init__(self, explicit)
        object.__setattr__(
            self, "_identity_texts",
            frozen_identity
            if frozen_identity is not None else {})
        # Every value is source text.  A None (or bytes/int)
        # value must fail here, at creation: downstream a
        # None read back through .get is indistinguishable
        # from "no override", so it used to pass the
        # resolve-only-held membership check and then fall
        # through to the bytes on disk.
        for key, text in dict.items(self):
            if not _real_isinstance(text, str):
                raise TypeError(
                    f"source override for {_key_label(key)} must be "
                    f"str, not {_safe_type_name(text)}")
        for identity, text in dict.items(
                frozen_identity or {}):
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override identity text key "
                    "must be a (st_dev, st_ino) tuple, "
                    f"not {_key_label(identity)}")
            if not _real_isinstance(text, str):
                raise TypeError(
                    "source override identity text must be "
                    f"str, not {_safe_type_name(text)}")
        # Register each explicit spelling's identity now,
        # while it can still be statted; a registration
        # handed in (copy/merge, or inherited) wins over
        # statting again, because the spelling may since
        # have been unlinked or recreated.
        registered_pairs = []
        for key in dict.keys(self):
            # frozen_registered is a plain washed map and
            # key is plain: a dict lookup asks no foreign
            # code and keeps construction linear (a scan
            # per spelling was quadratic at 800 pairs).
            identity = frozen_registered.get(key)
            if identity is not None and \
                    not self._valid_identity(identity):
                raise TypeError(
                    "source override explicit identity "
                    f"for {_key_label(key)} must be a (st_dev, "
                    f"st_ino) tuple, not {_key_label(identity)}")
            if identity is None and _real_isinstance(key, str):
                identity = _file_identity(key)
            if identity is not None:
                registered_pairs.append(
                    (key, _plain_data(identity)))
        object.__setattr__(
            self, "_explicit_identities",
            _plain_map_from_pairs(registered_pairs))


    def _plain_explicit_map(self):
        """The explicit map as a plain dict snapshot:
        washed plain keys/values, foreign keys dropped
        unasked, first genuine entry winning -- the
        basis for keys/items/values/iter/len/repr/eq,
        so none of them asks a planted foreign key's
        hash/eq/repr or hands it out raw."""
        return _plain_map_from_pairs(
            list(dict.items(self)), last_wins=False)

    def keys(self):
        return _SourceOverrides._plain_explicit_map(self).keys()

    def items(self):
        plain_map = _SourceOverrides._plain_explicit_map(self)
        return {key: _safe_value(value)
                 for key, value in plain_map.items()}.items()

    def values(self):
        plain_map = _SourceOverrides._plain_explicit_map(self)
        return {key: _safe_value(value)
                 for key, value in plain_map.items()}.values()

    def __iter__(self):
        return iter(_SourceOverrides._plain_explicit_map(self))

    def __len__(self):
        return len(_SourceOverrides._plain_explicit_map(self))

    def __repr__(self):
        plain_map = _SourceOverrides._plain_explicit_map(self)
        parts = [
            f"{_key_label(key)}: "
            f"{_key_label(_safe_value(value), kind='value')}"
            for key, value in plain_map.items()]
        return "{" + ", ".join(parts) + "}"

    def __eq__(self, other):
        if not _real_isinstance(other, dict):
            return NotImplemented
        mine = _SourceOverrides._plain_explicit_map(self)
        theirs = _plain_map_from_pairs(
            list(dict.items(other)), last_wins=False)
        if len(mine) != len(theirs):
            return False
        missing = object()
        for key, value in mine.items():
            other_value = theirs.get(key, missing)
            if other_value is missing:
                return False
            washed = _plain_data(value)
            other_washed = _plain_data(other_value)
            if _deeply_plain(washed) and \
                    _deeply_plain(other_washed):
                if not _plain_keys_equal(
                        washed, other_washed):
                    return False
            elif value is not other_value:
                return False
        return True

    __hash__ = None

    @classmethod
    def fromkeys(cls, iterable, value=None):
        try:
            return cls._fromkeys_inner(iterable, value)
        except TypeError:
            raise
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:
            raise TypeError(
                "source override protocol failed "
                f"({_safe_type_name(exc)}); refusing "
                "to fall back to the file on disk") \
                from None

    @classmethod
    def _fromkeys_inner(cls, iterable, value=None):
        """A new map with every key mapped to `value`
        (a source text, judged as the constructor
        judges it).  Keys are consumed bounded when
        the iterable is not a real container -- an evil
        sequence answering a key forever is refused at
        the bound instead of hanging dict.fromkeys --
        each key washed plain and judged as consumed,
        and construction is the linear constructor,
        never a per-key __setitem__ rebuild (800 keys
        took seconds through the inherited fromkeys)."""
        plain_value = _plain_data(value)
        if not _real_isinstance(plain_value, str):
            raise TypeError(
                "source override text must be str, not "
                f"{_safe_type_name(plain_value)}")
        if _real_isinstance(iterable, dict):
            keys = list(dict.keys(iterable))
            bounded = False
        elif _real_isinstance(iterable, list):
            keys = list(list.__iter__(iterable))
            bounded = False
        elif _real_isinstance(iterable, tuple):
            keys = list(tuple.__iter__(iterable))
            bounded = False
        elif _real_isinstance(iterable, (set, frozenset)):
            keys = list(set.__iter__(iterable)) \
                if _real_isinstance(iterable, set) \
                else list(frozenset.__iter__(iterable))
            bounded = False
        else:
            keys = iterable
            bounded = True
        pairs = []
        count = 0
        for key in keys:
            count += 1
            if bounded and count > _PAIR_LIMIT:
                raise TypeError(
                    "source overrides from an iterable "
                    f"must have at most {_PAIR_LIMIT} "
                    "entries")
            plain_key = _plain_data(key)
            ok, plain_key, _hash = \
                _washed_plain_key(plain_key)
            if not ok:
                raise TypeError(
                    "source override key must be plain "
                    "data (a spelling or (st_dev, "
                    f"st_ino) identity), not "
                    f"{_key_label(key)}")
            pairs.append((plain_key, plain_value))
        return _SourceOverrides(pairs)


    @classmethod
    def _identity_for_plain(cls, key, registered):
        """_identity_for over a plain washed registered
        map: a dict lookup, not a scan per spelling
        (the merge/promotion loops were quadratic)."""
        identity = registered.get(key) \
            if _real_isinstance(registered, dict) else None
        if cls._valid_identity(identity):
            return _plain_data(identity)
        if _real_isinstance(key, str):
            return _file_identity(key)
        return None

    def get(self, key, default=None):
        plain_key = _plain_data(key)
        missing = object()
        value = self._lookup_plain(
            self, plain_key, missing)
        if value is not missing:
            return _SourceOverrides._checked_text(value, plain_key)
        if _real_isinstance(plain_key, str):
            identity = _file_identity(plain_key)
            if identity is not None:
                winner = self._lookup_plain(
                    _SourceOverrides._identity_map(self),
                    identity, missing)
                if winner is not missing:
                    return _SourceOverrides._checked_text(
                        winner, identity=True)
        return default

    def __contains__(self, key):
        plain_key = _plain_data(key)
        missing = object()
        value = self._lookup_plain(
            self, plain_key, missing)
        if value is not missing:
            # Presence of a non-str text is not presence
            # of an override: judged exactly as get
            # judges it, never True beside a None get.
            _SourceOverrides._checked_text(value, plain_key)
            return True
        if _real_isinstance(plain_key, str):
            identity = _file_identity(plain_key)
            if identity is None:
                return False
            winner = self._lookup_plain(
                _SourceOverrides._identity_map(self),
                identity, missing)
            if winner is missing:
                return False
            _SourceOverrides._checked_text(winner, identity=True)
            return True
        return False

    def __getitem__(self, key):
        missing = object()
        value = _SourceOverrides.get(self, key, missing)
        if value is missing:
            raise KeyError(_key_error_arg(key))
        return value

    def _first_spelling_of(self, identity, registered):
        # First explicit spelling of `identity`, in
        # explicit order: registrations consulted by
        # dict lookup (exact plain spelling keys) or
        # one plain registered map, statting only
        # unregistered spellings, cached per call.
        # Rebuilding the registered map through the
        # genuine scan on every call made a single
        # setitem/pop quadratic in map size.
        if _real_isinstance(registered, dict) and \
                _all_exact_plain_keys(registered):
            registered_plain = registered
        elif _real_isinstance(registered, dict):
            registered_plain = _plain_map_from_pairs(
                list(dict.items(registered)),
                last_wins=False)
        else:
            registered_plain = {}
        stat_cache = {}
        for other in dict.keys(self):
            plain_other = _plain_data(other)
            if type(plain_other) is not str:
                ok, plain_other, _hash = \
                    _washed_plain_key(plain_other)
                if not ok:
                    continue
            ident = registered_plain.get(plain_other) \
                if type(plain_other) is str else None
            if _SourceOverrides._valid_identity(ident):
                ident = _plain_data(ident)
            elif type(plain_other) is str:
                if plain_other not in stat_cache:
                    stat_cache[plain_other] = \
                        _file_identity(
                            plain_other)
                ident = stat_cache[plain_other]
            else:
                ident = None
            if ident == identity:
                return plain_other
        return None

    def _is_first_spelling_of(self, plain_key,
                              identity, registered):
        """True when plain_key is the first explicit
        spelling of `identity`: the scan stops at
        plain_key itself, so replacing a spelling
        never scans (or stats) the spellings after
        it, and no registered map is rebuilt."""
        if _real_isinstance(registered, dict) and \
                _all_exact_plain_keys(registered):
            registered_plain = registered
        elif _real_isinstance(registered, dict):
            registered_plain = _plain_map_from_pairs(
                list(dict.items(registered)),
                last_wins=False)
        else:
            registered_plain = {}
        stat_cache = {}
        for other in dict.keys(self):
            plain_other = _plain_data(other)
            if type(plain_other) is str and \
                    plain_other == plain_key:
                return True
            if type(plain_other) is not str:
                ok, plain_other, _hash = \
                    _washed_plain_key(plain_other)
                if not ok:
                    continue
                if plain_other == plain_key:
                    return True
            ident = registered_plain.get(plain_other) \
                if type(plain_other) is str else None
            if _SourceOverrides._valid_identity(ident):
                ident = _plain_data(ident)
            elif type(plain_other) is str:
                if plain_other not in stat_cache:
                    stat_cache[plain_other] = \
                        _file_identity(
                            plain_other)
                ident = stat_cache[plain_other]
            else:
                ident = None
            if ident == identity:
                return False
        return False


    def __setitem__(self, key, text):
        # Replacing the first explicit spelling moves
        # an identity text mirroring its old text, a
        # declared winner stands, registrations follow
        # the spelling.  A non-str text is refused
        # here, as at construction: a None stored by
        # mutation read back as absence (disk).  The
        # intended entries are decided from snapshots
        # taken before any store, then re-imposed by
        # _enforce_protocol_state: releasing a planted
        # EvilStr old value runs its weakref finalizer
        # inside the store, and the finalizer replaced
        # the identity binding with a planted 999 over
        # the text just stored.
        plain_key = _plain_data(key)
        plain_text = _plain_data(text)
        if not _real_isinstance(plain_text, str):
            raise TypeError(
                f"source override for {_key_label(plain_key)} must "
                f"be str, not {_safe_type_name(plain_text)}")
        ok, plain_key, _hash = \
            _washed_plain_key(plain_key)
        if not ok:
            raise TypeError(
                "source override key must be plain "
                "data (a spelling or (st_dev, st_ino) "
                f"identity), not {_key_label(key)}")
        identity_texts = \
            _SourceOverrides._identity_map(self)
        registered = \
            _SourceOverrides._registered_map(self)
        missing = object()
        old_text = self._lookup_plain(
            self, plain_key, missing)
        present = old_text is not missing
        old_plain = _plain_data(old_text) \
            if present else missing
        known = _SourceOverrides._identity_for(
            plain_key, registered)
        current = _file_identity(plain_key) \
            if _real_isinstance(plain_key, str) else None
        first_known = present and known is not None and \
            _SourceOverrides._is_first_spelling_of(
                self, plain_key, known, registered)
        first_current = present and \
            current is not None and \
            _SourceOverrides._is_first_spelling_of(
                self, plain_key, current, registered)
        known_winner = self._lookup_plain(
            identity_texts, known, missing) \
            if known is not None else missing
        current_winner = self._lookup_plain(
            identity_texts, current, missing) \
            if current is not None else missing
        mirror_known = first_known and \
            _plain_keys_equal(
                _plain_data(known_winner),
                old_plain)
        mirror_current = first_current and \
            _plain_keys_equal(
                _plain_data(current_winner),
                old_plain)
        identity = current if current is not None \
            else known
        fixes = [(self, plain_key, True, plain_text),
                 (registered, plain_key,
                  identity is not None, identity)]
        if mirror_known:
            if current is None or current == known:
                fixes.append((identity_texts, known,
                              True, plain_text))
            else:
                fixes.append((identity_texts, known,
                              False, None))
                if current_winner is missing:
                    fixes.append(
                        (identity_texts, current,
                         True, plain_text))
                else:
                    fixes.append(
                        (identity_texts, current,
                         True, current_winner))
        elif mirror_current:
            fixes.append((identity_texts, current,
                          True, plain_text))
        else:
            if known is not None and \
                    known_winner is not missing:
                fixes.append((identity_texts, known,
                              True, known_winner))
            if current is not None and \
                    current != known and \
                    current_winner is not missing:
                fixes.append((identity_texts, current,
                              True, current_winner))
        # Release the planted old value before the
        # stores, so its finalizer runs inside this
        # operation, where enforcement answers it,
        # not after return.
        del old_text
        try:
            self._store_plain(self, plain_key, plain_text)
            if identity is not None:
                self._store_plain(
                    registered, plain_key, identity)
            else:
                self._pop_plain(registered, plain_key)
            if mirror_known:
                if current is None or current == known:
                    self._store_plain(
                        identity_texts, known, plain_text)
                else:
                    self._pop_plain(identity_texts, known)
                    if current_winner is missing:
                        self._store_plain(
                            identity_texts, current,
                            plain_text)
            elif mirror_current:
                self._store_plain(
                    identity_texts, current, plain_text)
        finally:
            _enforce_protocol_state(
                self, identity_texts, registered, fixes)


    def update(self, *args, **kwargs):
        # A refused update restores the pre-update
        # state whole: foreign items() that replaced
        # a protocol binding (or mutated a live map)
        # and then threw -- SystemExit included --
        # left the planted binding standing behind
        # the refusal.  The refusal itself is a
        # TypeError, never the raw exception;
        # KeyboardInterrupt and MemoryError stay raw.
        identity_live = registered_live = None
        pre_state = None
        if len(args) <= 1:
            try:
                identity_live = \
                    _SourceOverrides._identity_map(self)
                registered_live = \
                    _SourceOverrides._registered_map(self)
                pre_state = (
                    (self, _plain_map_from_pairs(
                        list(dict.items(self)),
                        last_wins=False,
                        wash_values=False)),
                    (identity_live,
                     _plain_map_from_pairs(
                         list(dict.items(
                             identity_live)),
                         last_wins=False,
                         wash_values=False)),
                    (registered_live,
                     _plain_map_from_pairs(
                         list(dict.items(
                             registered_live)),
                         last_wins=False,
                         wash_values=False)))
            except BaseException:
                identity_live = registered_live = None
                pre_state = None
        try:
            return _SourceOverrides._update_batch(self, *args, **kwargs)
        except BaseException as exc:
            if pre_state is not None:
                _enforce_plain_maps(
                    self, identity_live,
                    registered_live, pre_state)
            if isinstance(exc, TypeError):
                raise
            if isinstance(
                    exc, (KeyboardInterrupt,
                          MemoryError)):
                raise
            raise TypeError(
                "source override protocol failed "
                f"({_safe_type_name(exc)}); refusing "
                "to fall back to the file on disk") \
                from None

    def _update_batch(self, *args, **kwargs):
        """Insert every pair, identity-consistent, in
        one linear batch.

        Sequential __setitem__ per pair rescanned and
        rebuilt the whole map for every spelling
        (800 pairs took 4-11s); the batch below
        replicates its semantics exactly -- explicit
        position/value, registration by stat, identity
        mirroring when the first spelling of a file is
        replaced, bequeathed identity/registrations
        from the real type applied after the pairs --
        over plain snapshot indexes, writing the live
        maps back once.  Everything is judged before
        anything is written: a non-str text or foreign
        key late in the update refuses the whole
        update, and the snapshots are taken before the
        pairs are consumed, so an evil mapping whose
        items() rewrites this map's identity (or the
        other side's) cannot move the winner.  Pairs
        from a non-container iterable/mapping are
        bounded and judged as consumed."""
        if len(args) > 1:
            raise TypeError(
                "expected at most 1 argument, got "
                f"{len(args)}")
        other = args[0] if args else None
        if _real_isinstance(other, _SourceOverrides):
            other_identity = self._actual_map(
                _SourceOverrides._identity_map(other))
            other_registered = \
                self._frozen_registrations(
                    _SourceOverrides._registered_map(other))
        else:
            other_identity = {}
            other_registered = {}
        identity_live = _SourceOverrides._identity_map(self)
        registered_live = _SourceOverrides._registered_map(self)
        explicit = _plain_map_from_pairs(
            list(dict.items(self)), last_wins=False)
        identity_texts = _plain_map_from_pairs(
            list(dict.items(identity_live)),
            last_wins=False)
        registered = _plain_map_from_pairs(
            list(dict.items(registered_live)),
            last_wins=False)
        pairs = []
        source_pairs = _bounded_washed_pairs(other) \
            if args else ()
        for key, text in source_pairs:
            if not _real_isinstance(text, str):
                raise TypeError(
                    f"source override for "
                    f"{_key_label(key)} must be str, "
                    f"not {_safe_type_name(text)}")
            ok, _washed, _hash = _washed_plain_key(key)
            if not ok:
                raise TypeError(
                    "source override key must be plain "
                    "data (a spelling or (st_dev, "
                    f"st_ino) identity), not "
                    f"{_key_label(key)}")
            pairs.append((key, text))
        pairs.extend(
            (_plain_data(key), _plain_data(text))
            for key, text in kwargs.items())
        for key, text in pairs:
            if not _real_isinstance(text, str):
                raise TypeError(
                    f"source override for {_key_label(key)} must "
                    f"be str, not {_safe_type_name(text)}")
            ok, _washed, _hash = _washed_plain_key(key)
            if not ok:
                raise TypeError(
                    "source override key must be plain "
                    "data (a spelling or (st_dev, "
                    f"st_ino) identity), not "
                    f"{_key_label(key)}")
        for identity, text in other_identity.items():
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override identity text key "
                    "must be a (st_dev, st_ino) tuple, "
                    f"not {_key_label(identity)}")
            if not _real_isinstance(text, str):
                raise TypeError(
                    "source override identity text must "
                    f"be str, not {_safe_type_name(text)}")
        stat_cache = {}

        def current_identity(key):
            if not _real_isinstance(key, str):
                return None
            if key not in stat_cache:
                stat_cache[key] = _file_identity(key)
            return stat_cache[key]

        def known_identity(key):
            reg = registered.get(key)
            if self._valid_identity(reg):
                return _plain_data(reg)
            return current_identity(key)

        positions = {key: index for index, key
                      in enumerate(explicit)}
        next_position = len(positions)
        spellings = {}
        assignment = {}
        first_cache = {}
        for key in explicit:
            ident = known_identity(key)
            assignment[key] = ident
            if ident is not None:
                spellings.setdefault(ident, {})[key] = \
                    positions[key]

        def first_of(ident):
            if ident in first_cache:
                return first_cache[ident]
            group = spellings.get(ident)
            first = min(group, key=group.get) \
                if group else None
            first_cache[ident] = first
            return first

        missing = object()
        for key, text in pairs:
            old_text = explicit.get(key, missing)
            present = old_text is not missing
            known = known_identity(key)
            current = current_identity(key)
            first_known = present and known is not None \
                and first_of(known) == key
            first_current = present and \
                current is not None \
                and first_of(current) == key
            if not present:
                positions[key] = next_position
                next_position += 1
            explicit[key] = text
            ident = current if current is not None \
                else known
            if ident is not None:
                registered[key] = ident
            else:
                registered.pop(key, None)
            old_ident = assignment.get(key)
            if old_ident != ident:
                if old_ident is not None:
                    group = spellings.get(old_ident)
                    if group is not None:
                        group.pop(key, None)
                    if first_cache.get(old_ident) == key:
                        first_cache.pop(old_ident, None)
                if ident is not None:
                    group = spellings.setdefault(ident, {})
                    group[key] = positions[key]
                    cached = first_cache.get(ident, missing)
                    if cached is missing:
                        # Group may predate the batch;
                        # its first spelling is by
                        # explicit position, not this key.
                        first_cache[ident] = min(
                            group, key=group.get)
                    elif cached is None or \
                            positions[key] < \
                            positions[cached]:
                        first_cache[ident] = key
                assignment[key] = ident
            elif ident is not None and key not in \
                    spellings.get(ident, {}):
                group = spellings.setdefault(ident, {})
                group[key] = positions[key]
                if ident not in first_cache:
                    first_cache[ident] = min(
                        group, key=group.get)
            if first_known and _plain_keys_equal(
                    _plain_data(identity_texts.get(
                        known, missing)),
                    _plain_data(old_text)):
                if current is None or current == known:
                    identity_texts[known] = text
                else:
                    identity_texts.pop(known, None)
                    if current not in identity_texts:
                        identity_texts[current] = text
            elif first_current and _plain_keys_equal(
                    _plain_data(identity_texts.get(
                        current, missing)),
                    _plain_data(old_text)):
                identity_texts[current] = text
        for key, identity in other_registered.items():
            if key in explicit:
                registered[key] = identity
        identity_texts.update(other_identity)
        # Writeback enforced, bindings included: an
        # evil items() that replaced or deleted a
        # protocol binding during consumption left
        # the old writeback in an unbound dict while
        # reads took the planted binding.
        _enforce_plain_maps(
            self, identity_live, registered_live,
            ((self, explicit),
             (identity_live, identity_texts),
             (registered_live, registered)))


    def setdefault(self, key, default=None):
        plain_key = _plain_data(key)
        plain_default = _plain_data(default)
        if not _real_isinstance(plain_default, str):
            # Refused even when the key already
            # resolves: the default is a source text
            # this map was asked to hold.
            raise TypeError(
                f"source override for {_key_label(plain_key)} must "
                f"be str, not "
                f"{_safe_type_name(plain_default)}")
        ok, plain_key, _hash = \
            _washed_plain_key(plain_key)
        if not ok:
            raise TypeError(
                "source override key must be plain "
                "data (a spelling or (st_dev, st_ino) "
                f"identity), not {_key_label(key)}")
        missing = object()
        value = self._lookup_plain(
            self, plain_key, missing)
        if value is not missing:
            return _SourceOverrides._checked_text(
                value, plain_key)
        # Presence by identity is presence: a spelling
        # of a file with an identity winner already
        # resolves, so setdefault answers the winner
        # instead of inserting a divergent explicit
        # text beside it.
        identity = _file_identity(plain_key) \
            if _real_isinstance(plain_key, str) else None
        if identity is not None:
            identity_texts = \
                _SourceOverrides._identity_map(self)
            winner = self._lookup_plain(
                identity_texts, identity, missing)
            if winner is not missing:
                checked = _SourceOverrides._checked_text(
                    winner, identity=True)
                _enforce_protocol_state(
                    self, identity_texts, None,
                    [(identity_texts, identity,
                      True, winner)])
                return checked
        _SourceOverrides.__setitem__(
            self, plain_key, plain_default)
        return plain_default


    def pop(self, key, *default):
        """Remove one spelling, identity included.

        Popping the last explicit spelling of a file
        also removes its identity text, so a third
        hardlink name cannot resurrect the popped
        override; popping an unopened spelling
        removes (and returns) the identity text it
        resolves through, leaving any explicit
        spellings in place.  While another explicit
        spelling remains, the identity winner is
        kept.  The registered identity is consulted
        before statting, so popping after unlink
        still removes the identity text.  Intended
        entries are re-imposed after the pops: a
        planted EvilStr value's weakref finalizer,
        released by the pop, replaced the identity
        binding with a planted 999 and resurrected
        the popped winner for a third spelling."""
        if len(default) > 1:
            raise TypeError(
                "pop expected at most 2 arguments, got "
                f"{len(default) + 1}")
        plain_key = _plain_data(key)
        identity_texts = \
            _SourceOverrides._identity_map(self)
        registered = \
            _SourceOverrides._registered_map(self)
        missing = object()
        # The answered text is judged before anything
        # is removed: a non-str mutated into the
        # storage refuses the pop whole, entry still
        # standing, exactly as get refuses it.
        peek = self._lookup_plain(
            self, plain_key, missing)
        checked = None
        current_peek = _file_identity(
            plain_key) \
            if _real_isinstance(plain_key, str) else None
        registered_peek = self._lookup_plain(
            registered, plain_key)
        if not _SourceOverrides._valid_identity(registered_peek):
            registered_peek = None
        else:
            registered_peek = _plain_data(
                registered_peek)
        winners = {}
        for identity in (current_peek,
                         registered_peek):
            if identity is not None and \
                    identity not in winners:
                winners[identity] = self._lookup_plain(
                    identity_texts, identity, missing)
        if peek is not missing:
            checked = _SourceOverrides._checked_text(
                peek, plain_key)
        else:
            for identity in (current_peek,
                             registered_peek):
                if identity is not None and \
                        winners[identity] is not missing:
                    checked = _SourceOverrides._checked_text(
                        winners[identity],
                        identity=True)
                    break
        value = self._pop_plain(self, plain_key, missing)
        present = value is not missing
        # Release planted values inside the operation,
        # where enforcement answers their finalizers.
        del peek, value
        registered_identity = self._pop_plain(
            registered, plain_key)
        if not _SourceOverrides._valid_identity(registered_identity):
            registered_identity = None
        else:
            registered_identity = _plain_data(
                registered_identity)
        current_identity = current_peek
        fixes = [(self, plain_key, False, None),
                 (registered, plain_key, False, None)]
        outcome = None
        if not present:
            for identity in (current_identity,
                             registered_identity):
                if identity is None:
                    continue
                fixes.append(
                    (identity_texts, identity,
                     False, None))
                if winners.get(
                        identity, missing) \
                        is not missing:
                    outcome = ("return", checked)
                    break
            if outcome is None:
                outcome = ("return", default[0]) \
                    if default else ("raise", None)
        else:
            identities = {
                identity for identity in
                (registered_identity, current_identity)
                if identity is not None}
            for identity in identities:
                remaining = _SourceOverrides._first_spelling_of(
                    self, identity, registered) \
                    is not None
                if not remaining:
                    fixes.append(
                        (identity_texts, identity,
                         False, None))
                elif winners.get(
                        identity, missing) \
                        is not missing:
                    fixes.append(
                        (identity_texts, identity,
                         True, winners[identity]))
            outcome = ("return", checked)
        del winners
        # Attempt the identity removals themselves:
        # the washed rebuild is what washes a
        # masquerade identity key to its stored fake
        # identity, even when no genuine winner stood.
        for mapping, fix_key, fix_present, _value \
                in fixes:
            if mapping is identity_texts and \
                    not fix_present:
                self._pop_plain(
                    identity_texts, fix_key)
        _enforce_protocol_state(
            self, identity_texts, registered, fixes)
        if outcome[0] == "raise":
            raise KeyError(_key_error_arg(plain_key))
        return outcome[1]


    def popitem(self):
        """Remove the last explicit spelling, identity
        included, exactly as pop does: leaving the
        identity text behind let a third hardlink name
        resurrect the popped override.  An identity-only
        map has no explicit spelling to name, so it raises
        KeyError like an empty dict and keeps its winner
        for pop by any spelling of the file."""
        # The last genuine explicit spelling, by actual
        # scan: a planted EvilKey whose hash throws is
        # popped through pop's washed rebuild, never
        # asked its hash, and a foreign key standing
        # last is dropped unasked instead of naming a
        # spelling it is not.
        for key in reversed(list(dict.keys(self))):
            ok, plain_key, _hash = \
                _washed_plain_key(key)
            if ok:
                return plain_key, \
                    _SourceOverrides.pop(self, plain_key)
        _drop_foreign_keys(self)
        raise KeyError(
            "popitem(): dictionary is empty")

    def __delitem__(self, key):
        missing = object()
        if _SourceOverrides.pop(
                self, key, missing) is missing:
            raise KeyError(_key_error_arg(key))

    def clear(self):
        """Remove every explicit spelling, every
        identity text, and every registration.
        Both protocol maps are judged before anything
        is cleared: with a corrupted identity or
        registration map, clear used to empty the
        explicit map and only then throw.  The empty
        state is enforced after planted values are
        released, whose finalizers could otherwise
        replace a binding or re-add an entry."""
        identity_texts = \
            _SourceOverrides._identity_map(self)
        registered = \
            _SourceOverrides._registered_map(self)
        _enforce_plain_maps(
            self, identity_texts, registered,
            ((self, {}), (identity_texts, {}),
             (registered, {})))


    def copy(self):
        # The exact honest type, built from actual
        # storage frozen plain: copying a lying
        # subclass never carries its helpers or
        # display values, and a shadowed merged_over
        # is refused by _identity_map.
        identity_texts = \
            _SourceOverrides._identity_map(self)
        registered = \
            _SourceOverrides._registered_map(self)
        result = _SourceOverrides(
            self._actual_map(self),
            identity_texts=self._actual_map(
                identity_texts),
            explicit_identities=self._actual_map(
                registered))
        _enforce_protocol_state(
            self, identity_texts, registered)
        return result


    # copy.copy must not share the identity/registration
    # maps by reference (the default shallow copy did, so
    # mutating the copy's identity winner moved the
    # original's): it is exactly copy().
    __copy__ = copy

    def __getstate__(self):
        # Pickle state: plain frozen copies of both maps,
        # validated here so a map mutated into a non-dict
        # or a non-str text is refused at dump time with
        # a TypeError, not resurrected broken at load.
        identity_texts = _SourceOverrides._identity_map(
            self)
        registered = _SourceOverrides._registered_map(
            self)
        for key, text in dict.items(self):
            if not _real_isinstance(text, str):
                raise TypeError(
                    f"source override for "
                    f"{_key_label(key)} must be "
                    f"str, not {_safe_type_name(text)}")
        for identity, text in dict.items(identity_texts):
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override identity text key "
                    "must be a (st_dev, st_ino) tuple, not "
                    f"{_key_label(identity)}")
            if not _real_isinstance(text, str):
                raise TypeError(
                    "source override identity text must be "
                    f"str, not {_safe_type_name(text)}")
        for identity in dict.values(registered):
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override explicit identity "
                    "must be a (st_dev, st_ino) tuple, not "
                    f"{_key_label(identity)}")
        # Real storage past a forged __dict__ descriptor
        # on a subclass, exactly as _actual_attr reads
        # it: pickling the forgery resurrected 999.
        storage = _actual_instance_dict(self)
        # Built only from washed plain names by genuine
        # scan: a foreign key in the storage claiming
        # "_identity_texts" is dropped unasked, never
        # inserted for the protocol entries below to
        # merge into.
        state_pairs = list(dict.items(storage)) \
            if _real_isinstance(storage, dict) else []
        state_pairs.append((
            "_identity_texts",
            self._actual_map(identity_texts)))
        state_pairs.append((
            "_explicit_identities",
            self._actual_map(registered)))
        return _plain_map_from_pairs(state_pairs)

    def __setstate__(self, state):
        if not _real_isinstance(state, dict):
            raise TypeError(
                "source override state must be a dict, not "
                f"{_safe_type_name(state)}")
        _missing = object()
        if self._lookup_plain(
                state, "merged_over",
                _missing) is not _missing:
            raise TypeError(
                "source override merged_over must "
                "not be shadowed on an "
                "identity-resolving map; refusing "
                "to restore it from pickle state")
        identity_texts = self._lookup_plain(
            state, "_identity_texts", {})
        if not _real_isinstance(identity_texts, dict):
            raise TypeError(
                "source override identity texts must be a "
                f"dict, not {_safe_type_name(identity_texts)}")
        frozen_identity = self._actual_map(identity_texts)
        registered = self._lookup_plain(
            state, "_explicit_identities", {})
        if not _real_isinstance(registered, dict):
            raise TypeError(
                "source override explicit identities must "
                f"be a dict, not {_safe_type_name(registered)}")
        frozen_registered = self._actual_map(registered)
        for identity, text in frozen_identity.items():
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override identity text key "
                    "must be a (st_dev, st_ino) tuple, not "
                    f"{_key_label(identity)}")
            if not _real_isinstance(text, str):
                raise TypeError(
                    "source override identity text must be "
                    f"str, not {_safe_type_name(text)}")
        for identity in frozen_registered.values():
            if not self._valid_identity(identity):
                raise TypeError(
                    "source override explicit identity "
                    "must be a (st_dev, st_ino) tuple, not "
                    f"{_key_label(identity)}")
        for name, value in dict.items(state):
            plain_name = _plain_data(name)
            if _real_isinstance(plain_name, str) and \
                    plain_name not in (
                        "_identity_texts",
                        "_explicit_identities"):
                object.__setattr__(
                    self, plain_name, _plain_data(value))
        # Frozen copies, never shared with the state
        # dict, set past any __setattr__ a subclass
        # poses, so a later mutation of either moves
        # only itself.
        object.__setattr__(
            self, "_identity_texts", frozen_identity)
        object.__setattr__(
            self, "_explicit_identities", frozen_registered)

    def __reduce_ex__(self, protocol):
        # Reconstruct through the constructor with the
        # explicit map, then restore the identity and
        # registration maps from state.  The default dict
        # reduction created a bare instance and replayed
        # the items through __setitem__ before the state
        # landed, which died on the missing
        # _identity_texts (AttributeError); here the
        # constructor builds a whole map first, and the
        # saved registrations then overwrite the ones it
        # re-statted, so a spelling deleted since it was
        # registered keeps its identity across the
        # roundtrip.
        return (type(self),
                (self._actual_map(self),),
                _SourceOverrides.__getstate__(self))

    def __or__(self, other):
        if not _real_isinstance(
                other, collections.abc.Mapping):
            return NotImplemented
        merged = _SourceOverrides.copy(self)
        _SourceOverrides.update(merged, other)
        return merged

    def __ror__(self, other):
        if not _real_isinstance(
                other, collections.abc.Mapping):
            return NotImplemented
        merged = _SourceOverrides(other)
        _SourceOverrides.update(merged, self)
        return merged

    def __ior__(self, other):
        _SourceOverrides.update(self, other)
        return self

    def merged_over(self, package_overrides):
        # Foreign code in either side (a protocol
        # getter, items()) that throws -- SystemExit
        # included -- answers a TypeError, never its
        # raw exception; KeyboardInterrupt and
        # MemoryError stay raw deliberately.  Neither
        # side's own merged_over is ever called here:
        # the merge is computed from frozen data.
        try:
            return _SourceOverrides._merged_over_inner(
                self, package_overrides)
        except TypeError:
            raise
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:
            raise TypeError(
                "source override protocol failed "
                f"({_safe_type_name(exc)}); refusing "
                "to fall back to the file on disk") \
                from None

    def _merged_over_inner(self, package_overrides):
        """A new _SourceOverrides: this (caller) map merged
        over the package context's held overrides.

        Caller precedence is by file, not by spelling: an
        explicit package key naming the same identity as a
        caller identity text -- or as a caller explicit
        key -- takes the caller's text, so an import
        resolving through the package spelling cannot read
        the held bytes over the open winner the caller
        named through another hardlink name.  Package keys
        for other files keep their held text, and a package
        identity map, when present, survives under the
        caller's identity texts.  Nothing is shared by
        reference with either input: the explicit map and
        the identity texts are both fresh copies, so
        mutating the merged map, the caller, or the package
        map afterwards moves none of the others.

        Explicit keys are promoted to identity texts from
        both sides -- the package side underneath, the
        caller side over it -- because rewriting the named
        package key alone left a third spelling of the
        file (another hardlink name nobody named) with no
        identity entry at all, falling through to the
        bytes on disk.  The first explicit spelling of a
        file is the one promoted.  An identity text
        already present is the declared winner for
        unopened spellings and is never displaced by a
        promotion from its own side: a package explicit
        key does not override the package identity text,
        and a caller explicit key does not override the
        caller identity text -- but either caller form
        overrides everything the package side contributed
        for that file.

        Identities come from each side's registrations
        before statting again, so a spelling deleted since
        it was inserted still promotes, still wins, and is
        still rewritten; the merged map registers every
        spelling it carries the same way.  Identity texts
        and registrations are adopted from a side only
        when that side speaks the protocol (see
        _speaks_protocol), caller and package alike: a
        claimed `_identity_texts` without `merged_over`
        is an explicit map, never an identity winner.
        Each side's identity texts and registrations are
        frozen from a single read of each attribute,
        copied before the next attribute is read (see
        _side_snapshot): a stateful property that answers
        the protocol check with the held text and the
        adoption with a swapped one, or a mutator that
        rewrites the dict it first handed over -- in the
        `merged_over` or registration getter -- cannot
        move the merged winner.  The real type's maps are
        read from actual instance storage, never through
        a lying subclass's helpers.  Every key, text, and
        identity is frozen plain from actual storage, so
        an EvilStr/EvilTuple/EvilKey storing 222 merges
        as 222 however it displays.  A package mapping
        whose items() yields a key twice is deduped
        last-wins (dict semantics) before any promotion,
        so the explicit spelling and the third spelling
        of its file cannot disagree about which text
        won."""
        if package_overrides is not None and not _real_isinstance(
                package_overrides, collections.abc.Mapping):
            raise TypeError(
                "package source overrides must be a "
                "mapping, not "
                f"{_safe_type_name(package_overrides)}")
        if not (_real_isinstance(self, dict) or
                _real_isinstance(
                    self, collections.abc.Mapping)):
            # merged_over reached unbound on a non-map:
            # a clear TypeError, never the raw descriptor
            # error dict.items(self) threw.
            raise TypeError(
                "caller source overrides must be a "
                f"mapping, not {_safe_type_name(self)}")
        # Freeze order against cross-mutation: a dict
        # side's explicit entries come from actual
        # storage (no foreign code runs), so they are
        # frozen first, before any protocol getter can
        # rewrite that storage; both sides' identity /
        # registration maps are frozen next, before any
        # non-dict mapping's items() is consumed, so a
        # caller mapping whose items() rewrites the
        # package identity dict (or the reverse) cannot
        # move a frozen winner.  Materializing once,
        # bounded and pair-checked as consumed where a
        # mapping's items() answers: validating one
        # answer and merging a second would smuggle an
        # unvalidated text in, and an evil items()
        # answering forever would hang the merge.
        caller_items = list(_bounded_washed_pairs(self)) \
            if _real_isinstance(self, dict) else None
        package_items = list(_bounded_washed_pairs(
            package_overrides)) \
            if _real_isinstance(package_overrides, dict) \
            else None
        # Both sides' storage data frozen before any
        # protocol getter or items() runs on either
        # side, then the caller snapshot finished
        # before the package side's foreign code: a
        # package getter/finalizer rewriting the
        # caller's identity dict cannot move the
        # frozen winner.
        caller_prefrozen = \
            _SourceOverrides._side_snapshot_storage(self)
        package_prefrozen = \
            _SourceOverrides._side_snapshot_storage(
                package_overrides) \
            if package_overrides is not None else None
        caller_identity, caller_registered = \
            _SourceOverrides._side_snapshot(
                self, caller_prefrozen)
        package_identity = {}
        package_registered = {}
        if package_overrides is not None:
            package_identity, package_registered = \
                _SourceOverrides._side_snapshot(
                    package_overrides,
                    package_prefrozen)
        if caller_items is None:
            caller_items = list(
                _bounded_washed_pairs(self))
        if package_items is None:
            package_items = list(_bounded_washed_pairs(
                package_overrides)) \
                if package_overrides is not None else []
        # Validate before merging, not only in the result's
        # constructor: an overridden non-str value would
        # otherwise be silently discarded by the merge
        # instead of reported (see __init__).
        for items, identity_texts in (
                (package_items, package_identity),
                (caller_items, caller_identity)):
            for key, text in items:
                if not _real_isinstance(text, str):
                    raise TypeError(
                        f"source override for {_key_label(key)} must "
                        f"be str, not {_safe_type_name(text)}")
            for identity, text in \
                    identity_texts.items():
                if not _SourceOverrides._valid_identity(
                        identity):
                    raise TypeError(
                        "source override identity text "
                        "key must be a (st_dev, st_ino) "
                        f"tuple, not {_key_label(identity)}")
                if not _real_isinstance(text, str):
                    raise TypeError(
                        "source override identity text "
                        "must be str, not "
                        f"{_safe_type_name(text)}")
        # Dedupe duplicate keys last-wins before any
        # promotion or rewriting (first position, last
        # value), built only from washed plain keys by
        # genuine scan: a foreign key whose stateful
        # hash/eq claims a genuine spelling is dropped
        # unasked, never inserted to merge its 999 over
        # the genuine entry, and a mapping yielding one
        # spelling twice promotes its last text, the
        # one the explicit spelling itself reads.  The
        # validation above still judged every yielded
        # value, duplicates included, so an overridden
        # non-str is reported, not discarded.
        package_items = list(_plain_map_from_pairs(
            package_items).items())
        caller_items = list(_plain_map_from_pairs(
            caller_items).items())
        missing = object()
        # Promote the first package explicit spelling of
        # each file under any package identity winner, so
        # an empty caller over plain held overrides still
        # resolves a third spelling to the held text, not
        # to disk.
        package_promotions = []
        for key, text in package_items:
            identity = _SourceOverrides._identity_for_plain(
                key, package_registered)
            if identity is not None and \
                    package_identity.get(
                        identity, missing) is missing:
                package_promotions.append(
                    (identity, text))
        package_promotions = _plain_map_from_pairs(
            package_promotions, last_wins=False)
        # Caller texts by identity, for the package keys
        # below: the identity text when there is one (the
        # winner every unopened spelling resolves to),
        # else the first caller explicit spelling of the
        # file, promoted into the identity texts over
        # whatever the package side contributed -- a
        # package identity entry or a promoted package
        # explicit key -- so a third spelling cannot fall
        # back to the held text or to disk.  A caller
        # identity text is the winner and no caller
        # explicit key displaces it.  Every merge here
        # is a genuine-scan build from washed plain
        # keys, never a dict update into a map a planted
        # key could stand in.
        caller_promotions = []
        for key, text in caller_items:
            identity = _SourceOverrides._identity_for_plain(
                key, caller_registered)
            if identity is not None and \
                    caller_identity.get(
                        identity, missing) is missing:
                caller_promotions.append(
                    (identity, text))
        caller_promotions = _plain_map_from_pairs(
            caller_promotions, last_wins=False)
        identity_texts = _plain_map_from_pairs(
            list(package_identity.items()) +
            list(package_promotions.items()) +
            list(caller_identity.items()) +
            list(caller_promotions.items()))
        caller_by_identity = _plain_map_from_pairs(
            list(caller_identity.items()) +
            list(caller_promotions.items()))
        merged_pairs = []
        registered_pairs = []
        for key, text in package_items:
            identity = _SourceOverrides._identity_for_plain(
                key, package_registered)
            winner = caller_by_identity.get(
                identity, missing) \
                if identity is not None else missing
            merged_pairs.append((
                key, text if winner is missing
                else winner))
            if identity is not None:
                registered_pairs.append((key, identity))
        for key, text in caller_items:
            merged_pairs.append((key, text))
            identity = _SourceOverrides._identity_for_plain(
                key, caller_registered)
            if identity is not None:
                registered_pairs.append((key, identity))
            # A caller spelling with no known identity
            # keeps any registration the package side had
            # for that same spelling, already recorded
            # above: the file it names is known from that
            # side even if the caller inserted it while it
            # could not be statted.
        merged = _plain_map_from_pairs(merged_pairs)
        merged_registered = _plain_map_from_pairs(
            registered_pairs)
        return _SourceOverrides(
            merged, identity_texts=identity_texts,
            explicit_identities=merged_registered)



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
        self.ui = None            # ui spec (actions/states), if any
        # Binding names found by token scan when the entry did
        # not parse: a shadowed name in a broken file answers
        # null, never an invented location (see _resolve).
        self.fallback_bound = set()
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


class CancelledIds:
    """Request ids remembered for the session (cancelled
    before they arrived, or already answered).

    A cancellation must be honored whenever its request
    eventually arrives, so no id is ever dropped: the old
    1024-entry cap silently discarded every later cancellation
    and the supposedly cancelled request then executed.
    Integer ids (the overwhelmingly common case, and usually
    sequential) are stored as merged intervals, so a flood of
    sequential cancellations stays a bounded structure; string
    ids are remembered exactly for the session.  Nothing is
    evicted, silently or otherwise.

    The intervals live in bounded blocks (sqrt decomposition):
    one flat sorted list made a flood of non-sequential
    cancellations quadratic -- every insert shifted the tail
    of the list -- while a block insert shifts at most one
    block and finding the block is a binary search over block
    starts, so descending, strided or random ids stay fast.
    """

    _BLOCK_LIMIT = 512

    def __init__(self):
        # [[starts, ends], ...]: blocks in order, each block's
        # starts sorted, intervals merged and non-adjacent
        # across the whole structure.
        self._blocks = []
        self._block_starts = []   # first start of each block
        self._strings = set()

    def _locate(self, request_id):
        """(block index, interval index) of the interval that
        could contain request_id: the last interval starting
        at or before it.  (-1, -1) when every interval starts
        after it."""
        block = bisect.bisect_right(
            self._block_starts, request_id) - 1
        if block < 0:
            return -1, -1
        starts = self._blocks[block][0]
        at = bisect.bisect_right(starts, request_id) - 1
        if at < 0:
            # Unreachable while _block_starts mirrors the
            # blocks; keep the predecessor in the prior block.
            if block == 0:
                return -1, -1
            return block - 1, len(self._blocks[block - 1][0]) - 1
        return block, at

    def _interval(self, block, at):
        if block < 0:
            return None
        starts, ends = self._blocks[block]
        if not 0 <= at < len(starts):
            return None
        return starts[at], ends[at]

    def _next_interval(self, block, at):
        """(block, at) of the interval after (block, at), which
        may be (-1, -1) for "before the first"."""
        if block < 0:
            return (0, 0) if self._blocks else (-1, -1)
        if at + 1 < len(self._blocks[block][0]):
            return block, at + 1
        if block + 1 < len(self._blocks):
            return block + 1, 0
        return -1, -1

    def _split_block(self, block):
        starts, ends = self._blocks[block]
        if len(starts) <= self._BLOCK_LIMIT:
            return
        half = len(starts) // 2
        self._blocks[block] = [starts[:half], ends[:half]]
        self._blocks.insert(block + 1,
                            [starts[half:], ends[half:]])
        self._block_starts.insert(block + 1, starts[half])

    def _insert_interval(self, block, at, start, end):
        """Insert a new interval after (block, at); (-1, -1)
        inserts at the very beginning."""
        if block < 0:
            if not self._blocks:
                self._blocks.append([[start], [end]])
                self._block_starts.append(start)
                return
            block, at = 0, -1
        starts, ends = self._blocks[block]
        starts.insert(at + 1, start)
        ends.insert(at + 1, end)
        if at + 1 == 0:
            self._block_starts[block] = start
        self._split_block(block)

    def _delete_interval(self, block, at):
        starts, ends = self._blocks[block]
        del starts[at]
        del ends[at]
        if not starts:
            del self._blocks[block]
            del self._block_starts[block]
        elif at == 0:
            self._block_starts[block] = starts[0]

    def _set_start(self, block, at, start):
        self._blocks[block][0][at] = start
        if at == 0:
            self._block_starts[block] = start

    def __contains__(self, request_id):
        if isinstance(request_id, str):
            return request_id in self._strings
        if not isinstance(request_id, int) \
                or isinstance(request_id, bool):
            return False
        interval = self._interval(*self._locate(request_id))
        return interval is not None and request_id <= interval[1]

    def add(self, request_id):
        if isinstance(request_id, str):
            self._strings.add(request_id)
            return
        block, at = self._locate(request_id)
        before = self._interval(block, at)
        if before is not None and request_id <= before[1]:
            return    # already inside an interval
        after_block, after_at = self._next_interval(block, at)
        after = self._interval(after_block, after_at)
        merge_before = before is not None \
            and before[1] >= request_id - 1
        merge_after = after is not None \
            and after[0] <= request_id + 1
        if merge_before and merge_after:
            self._blocks[block][1][at] = max(before[1], after[1])
            self._delete_interval(after_block, after_at)
        elif merge_before:
            self._blocks[block][1][at] = max(before[1],
                                             request_id)
        elif merge_after:
            self._set_start(after_block, after_at,
                            min(after[0], request_id))
            self._blocks[after_block][1][after_at] = max(
                after[1], request_id)
        else:
            self._insert_interval(block, at,
                                  request_id, request_id)

    def discard(self, request_id):
        if isinstance(request_id, str):
            self._strings.discard(request_id)
            return
        if not isinstance(request_id, int) \
                or isinstance(request_id, bool):
            return
        block, at = self._locate(request_id)
        interval = self._interval(block, at)
        if interval is None or request_id > interval[1]:
            return
        start, end = interval
        if start == end:
            self._delete_interval(block, at)
        elif request_id == start:
            self._set_start(block, at, start + 1)
        elif request_id == end:
            self._blocks[block][1][at] = end - 1
        else:
            self._blocks[block][1][at] = request_id - 1
            self._insert_interval(block, at,
                                  request_id + 1, end)

class _QueuedChangeVersions:
    """Full-text didChange versions queued for one URI, in
    queue order, answering "the newest version queued after
    position X and before position Y" in logarithmic time.

    Deciding supersession used to rescan the whole pending
    queue for every didChange popped -- recomputing each
    queued message's identity on every scan -- so a
    pipelined burst of N versions cost O(N^2) identity
    computations before shutdown queued behind it answered.
    Versions here are indexed once, as their message queues,
    in an append-only segment tree keyed by queue position:
    append and range-maximum query are both O(log N), and
    the barrier position Y (the first queued close/reopen of
    the document, or shutdown/exit/EOF) bounds the range, so
    a newer version queued past a barrier never supersedes
    one before it.  Entries at or before the position being
    popped are dead -- later queries start after them -- and
    are pruned in bulk once they dominate, so a long session
    retains a bounded tail per URI, not every version ever
    typed.
    """

    def __init__(self):
        self._seqs = []       # queue positions, increasing
        self._versions = []   # parallel full-text versions
        self._capacity = 1
        # Iterative segment tree over _versions, leaves past
        # the end and empty ranges reading -1 (valid versions
        # are >= 0, so -1 is "none").
        self._tree = [-1, -1]

    def __len__(self):
        return len(self._seqs)

    def _rebuild(self, capacity):
        self._capacity = capacity
        tree = [-1] * (2 * capacity)
        tree[capacity:capacity + len(self._versions)] = \
            self._versions
        for index in range(capacity - 1, 0, -1):
            tree[index] = max(tree[2 * index],
                              tree[2 * index + 1])
        self._tree = tree

    def append(self, seq, version):
        if len(self._seqs) == self._capacity:
            self._rebuild(self._capacity * 2)
        index = len(self._seqs)
        self._seqs.append(seq)
        self._versions.append(version)
        node = self._capacity + index
        self._tree[node] = version
        node //= 2
        while node:
            best = max(self._tree[2 * node],
                       self._tree[2 * node + 1])
            if self._tree[node] == best:
                # Ancestors already hold this maximum; the
                # rest of the path cannot change either.
                # (Still correct to stop: every ancestor's
                # stored value is the max of its children,
                # and neither child on this path changed.)
                break
            self._tree[node] = best
            node //= 2

    def prune(self, upto_seq):
        """Drop entries queued at or before `upto_seq` once
        they are numerous and dominate the index; the rebuild
        is amortized against the appends that filled it."""
        dead = bisect.bisect_right(self._seqs, upto_seq)
        if dead >= 1024 and dead * 2 >= len(self._seqs):
            self._seqs = self._seqs[dead:]
            self._versions = self._versions[dead:]
            capacity = 1
            while capacity < len(self._seqs):
                capacity *= 2
            self._rebuild(capacity)

    def max_between(self, after_seq, before_seq):
        """Newest version queued strictly after `after_seq`
        and strictly before `before_seq` (None: unbounded),
        or None when no full-text change is queued there."""
        lo = bisect.bisect_right(self._seqs, after_seq)
        hi = len(self._seqs) if before_seq is None else \
            bisect.bisect_left(self._seqs, before_seq)
        if lo >= hi:
            return None
        lo += self._capacity
        hi += self._capacity
        best = -1
        while lo < hi:
            if lo & 1:
                best = max(best, self._tree[lo])
                lo += 1
            if hi & 1:
                hi -= 1
                best = max(best, self._tree[hi])
            lo //= 2
            hi //= 2
        return best if best >= 0 else None


class _SupersessionIndex:
    """Queued-message index deciding didChange supersession.

    Built incrementally as messages queue (see LspServer.
    serve): each item registers its cached didChange identity
    and barrier classification once, at enqueue, and is
    discarded as it pops.  The query for the item being
    popped -- the newest full-text version queued behind it
    for the same URI, before the first queued barrier (a
    close/reopen of that document, or shutdown/exit/EOF) --
    is one range query in that URI's _QueuedChangeVersions,
    bounded by the earliest barrier position.  Rescanning
    the pending queue and recomputing every queued identity
    per popped message made a pipelined burst quadratic.
    """

    def __init__(self):
        self._queued_changes = {}   # uri -> _QueuedChangeVersions
        self._global_barriers = collections.deque()
        self._uri_barriers = {}     # uri -> deque of seq

    def add(self, item):
        """Register a just-queued item's identity/barrier."""
        identity = item[5]
        if identity is not None and identity[2]:
            self._queued_changes.setdefault(
                identity[0], _QueuedChangeVersions()).append(
                    item[4], identity[1])
        barrier = item[6]
        if barrier is not None:
            if barrier[0] == "global":
                self._global_barriers.append(item[4])
            else:
                self._uri_barriers.setdefault(
                    barrier[1], collections.deque()).append(
                        item[4])

    def discard(self, item):
        """The item popped: its barrier no longer bounds
        queries for the items behind it.  Barriers pop in
        queue order, so a discarded barrier is at the front
        of its deque."""
        barrier = item[6]
        if barrier is None:
            return
        if barrier[0] == "global":
            if self._global_barriers \
                    and self._global_barriers[0] == item[4]:
                self._global_barriers.popleft()
        else:
            barriers = self._uri_barriers.get(barrier[1])
            if barriers and barriers[0] == item[4]:
                barriers.popleft()
                if not barriers:
                    del self._uri_barriers[barrier[1]]

    def latest_queued(self, item):
        """Newest full-text version queued behind `item` for
        its URI before the first barrier, or None."""
        identity = item[5]
        if identity is None:
            return None
        index = self._queued_changes.get(identity[0])
        if index is None:
            return None
        index.prune(item[4])
        limit = self._global_barriers[0] \
            if self._global_barriers else None
        barriers = self._uri_barriers.get(identity[0])
        if barriers and (limit is None
                         or barriers[0] < limit):
            limit = barriers[0]
        latest = index.max_between(item[4], limit)
        if not index:
            del self._queued_changes[identity[0]]
        return latest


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
        # uri -> index in document_order, so publishing a
        # union orders its owners without scanning every open
        # document per published URI (a batch publishing N
        # unions over N open documents was quadratic).
        self._document_position = {}
        # (st_dev, st_ino) identity or path key ->
        # {uri: document} in open order: which open document
        # a filesystem path belongs to, answered from the
        # index instead of scanning every open document and
        # re-realpath-ing its path per lookup -- analysis,
        # diagnostic conversion and module resolution look
        # paths up per module and per diagnostic, so the
        # scan made a batch quadratic in the open documents.
        # A document is indexed under its path key always
        # and under its file identity when it has one: two
        # URIs can name one file (a symlinked spelling, or
        # two hardlink names whose real paths differ), the
        # first opened wins the identity bucket exactly as
        # the old scan answered, and closing it promotes the
        # next.  The path bucket is the fallback for a
        # document or a query that cannot be statted.
        self._documents_by_identity = {}
        # realpath -> unsaved text for every open document,
        # built once and cached until a text opens, changes,
        # saves or closes: rebuilding it (a realpath per open
        # document) inside every analysis made a batch of N
        # documents pay N rebuilds.  The compiler only reads
        # the map, so one batch shares it whole.
        self._overrides_cache = None
        self.published = {}            # uri -> (version, payload)
        # uri -> {owner uri: [diagnostic]}: every open entry
        # that reports diagnostics on a URI owns a contribution;
        # what is published is the union, so one importer
        # dropping a broken sibling cannot clear diagnostics
        # another importer still reports, and closing the last
        # owner clears them instead of leaving them orphaned.
        # uri -> {owner uri: (diagnostics, at_least)}; at_least
        # declares that the owner's collection bound was hit,
        # so a capped union's dropped count is a lower bound.
        self.diag_contributions = {}
        self.cancelled = CancelledIds()
        # Ids already answered (executed or cancelled): a
        # $/cancelRequest that arrives after its request was
        # answered is a late cancellation for that finished
        # request, never a pre-cancellation of a future
        # request reusing the id -- remembering it as
        # cancelled used to poison the reused id, which then
        # answered -32800 without executing.
        self.completed = CancelledIds()
        self.exit_code = None
        self.framing_fatal = False
        self._send_lock = threading.Lock()
        # Converted-diagnostic cache shared across owners: the
        # same helper diagnostic reached through five importers
        # is converted (range, token end, encoding units) once,
        # keyed by the diagnostic and the exact source texts it
        # ranges into, so a hit can never be stale.
        self._diag_conversion_cache = {}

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
        # The reader thread can send a parse error while the
        # main thread sends a response; frames must not
        # interleave on the wire.
        with self._send_lock:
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
        channel of its own.  The text is capped (declared in
        the text itself): a malformed version or uri can be
        arbitrarily long client input, and echoing it whole
        made the log notification unbounded."""
        if len(message) > LOG_MESSAGE_MAX_CHARS:
            note = (f"… (log message truncated to "
                    f"{LOG_MESSAGE_MAX_CHARS} of {len(message)} "
                    f"characters)")
            message = message[:LOG_MESSAGE_MAX_CHARS
                              - len(note)] + note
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
        # A reader thread frames messages into a queue while
        # the main thread handles them, so a burst the client
        # already sent is visible as a queue: a didChange whose
        # newer version is already queued is applied but not
        # analyzed (see _did_change), instead of re-checking
        # the document and every importer per queued version
        # while shutdown waits behind the burst.  Framing
        # parse errors are sent by the reader as it meets
        # them; frame writes are locked in send().
        incoming = queue.Queue()

        def reader():
            try:
                while True:
                    body = self.read_message()
                    incoming.put(body)
                    if body is None:
                        return
            except Exception:  # noqa: BLE001 - EOF equivalent
                incoming.put(None)

        threading.Thread(target=reader, daemon=True,
                         name="onx-lsp-reader").start()
        # Pending items are [body, parsed, parse_error,
        # consumed, seq, identity, barrier]; parsed is filled
        # when the item is queued (once, cached for
        # lookahead), consumed marks a $/cancelRequest already
        # honored by lookahead, so it is skipped when its turn
        # comes instead of poisoning the id for a later reuse,
        # seq is the item's queue position, identity is its
        # cached didChange identity (uri, version, full-text)
        # or None, and barrier is ("global", None) for
        # shutdown/exit/EOF, ("uri", uri) for a didOpen/
        # didClose of that document, else None.
        pending = collections.deque()
        # id -> deque of queued cancel items for that id, in
        # queue order.  A cancellation the client already sent
        # behind its request is in this index before the
        # request is popped, so the request is answered
        # cancelled instead of executing first and meeting its
        # cancellation afterwards.  Indexing on enqueue keeps
        # the lookahead O(1) per message; scanning the whole
        # queue per request made a pipelined burst quadratic.
        queued_cancels = {}
        # The supersession index, built on enqueue the same
        # way (see _SupersessionIndex): deciding whether the
        # didChange being popped is superseded is one indexed
        # range query, not a rescan of the whole queue
        # recomputing every queued identity, which made a
        # burst of N versions O(N^2).
        supersession = _SupersessionIndex()
        next_seq = 0

        def enqueue(body):
            nonlocal next_seq
            item = [body, None, None, False, next_seq, None,
                    None]
            next_seq += 1
            pending.append(item)
            if body is None:
                item[6] = ("global", None)
                supersession.add(item)
                return
            message, parse_error = self._parse_body(item)
            if parse_error is not None:
                return
            is_cancel, cancel_id = self._cancel_id_of(message)
            if is_cancel:
                queued_cancels.setdefault(
                    cancel_id,
                    collections.deque()).append(item)
            item[5] = self._did_change_identity(message)
            item[6] = self._queue_barrier(message)
            supersession.add(item)

        while self.exit_code is None:
            if not pending:
                enqueue(incoming.get())
            while True:
                try:
                    enqueue(incoming.get_nowait())
                except queue.Empty:
                    break
            item = pending.popleft()
            supersession.discard(item)
            if item[3]:
                continue    # cancel honored by lookahead below
            body = item[0]
            if body is None:
                # EOF: clean only if shutdown was received; a
                # framing-fatal header block is never clean.
                if self.framing_fatal:
                    return 1
                return 0 if self.state == "shutdown" else 1
            message, parse_error = self._parse_body(item)
            if parse_error is not None:
                self.send_error(
                    None, PARSE_ERROR,
                    f"ONX-E9001: message is not valid JSON "
                    f"({parse_error}); discarded, server "
                    f"continues")
                continue
            is_cancel, cancel_id = self._cancel_id_of(message)
            if is_cancel:
                # This cancel is being processed now, so it is
                # no longer queued behind any request: take it
                # out of the lookahead index before handling.
                entries = queued_cancels.get(cancel_id)
                if entries:
                    if entries[0] is item:
                        entries.popleft()
                    else:
                        for entry in list(entries):
                            if entry is item:
                                entries.remove(entry)
                                break
                    if not entries:
                        del queued_cancels[cancel_id]
            else:
                is_request, request_id = \
                    self._request_id_of(message)
                if is_request and request_id in queued_cancels:
                    # The client already cancelled this request
                    # and the cancellation is queued behind it:
                    # answer cancelled without executing, and
                    # consume the queued cancellation(s) so
                    # they cannot poison a later reuse of the
                    # id when their turn comes.
                    for entry in queued_cancels.pop(request_id):
                        entry[3] = True
                    self.cancelled.discard(request_id)
                    self.completed.add(request_id)
                    try:
                        self.send_error(
                            request_id, REQUEST_CANCELLED,
                            "request cancelled by the client")
                    except (BrokenPipeError,
                            ConnectionResetError):
                        return 1
                    continue
            # Save All queues one didSave per dirty document
            # back to back.  Handling each in turn re-checked
            # the saved document and every co-owner per save,
            # so N saved importers of one helper cost N
            # batches of N analyses while shutdown waited
            # behind them.  Consecutive didSave notifications
            # already accumulated in the queue therefore merge
            # into one batch (see _did_save_batch): every
            # saved text applies in order, every saved
            # document is a seed, and each document re-checks
            # at most once.  A known no-op notification queued
            # between two saves (didChangeWatchedFiles,
            # didChangeConfiguration, $/setTrace, initialized,
            # an unknown notification -- no output, no state)
            # is crossed, not a barrier: clients interleave
            # exactly those with Save All, and bounding the
            # run at each one restored the quadratic per-save
            # re-check.  A $/cancelRequest already honored by
            # lookahead is crossed the same way; its turn
            # would only skip it.  Anything else queued
            # between two saves -- a request, an edit, a
            # malformed save -- is a barrier: the saves on
            # either side keep their order relative to it and
            # merge only with their own run.
            if self.state == "running" \
                    and self._did_save_identity(message) \
                    is not None:
                save_params = [message.get("params")]
                while pending:
                    following = pending[0]
                    if following[0] is None:
                        break
                    if following[3]:
                        pending.popleft()
                        supersession.discard(following)
                        continue
                    following_message, following_error = \
                        self._parse_body(following)
                    if following_error is not None:
                        break
                    if self._did_save_identity(
                            following_message) is not None:
                        pending.popleft()
                        supersession.discard(following)
                        save_params.append(
                            following_message.get("params"))
                        continue
                    if self._is_known_noop(following_message):
                        pending.popleft()
                        supersession.discard(following)
                        continue
                    break
                if len(save_params) > 1:
                    try:
                        self._did_save_batch(save_params)
                    except (BrokenPipeError,
                            ConnectionResetError):
                        return 1
                    except Exception as e:  # noqa: BLE001
                        self.log_message(
                            f"internal error in "
                            f"textDocument/didSave: "
                            f"{type(e).__name__}: {e} "
                            f"(ONX-E9001)")
                    continue
            superseded = self._is_superseded(item, supersession)
            try:
                self.handle(message, superseded=superseded)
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

    def _parse_body(self, item):
        """(message, parse_error) for a pending item, cached."""
        if item[1] is None and item[2] is None:
            try:
                item[1] = json.loads(item[0].decode("utf-8"))
            except (UnicodeDecodeError, ValueError,
                    RecursionError) as e:
                # RecursionError: JSON nested deeper than the
                # parser stack (e.g. [[[...]]] x10000) is one
                # malformed message, not a server death.
                item[2] = e
        return item[1], item[2]

    @staticmethod
    def _valid_request_id(value):
        # Only a real request id can be cancelled or completed:
        # True and 1.0 hash-equal 1 in Python and would cancel
        # (or complete) request 1.
        return isinstance(value, (str, int)) \
            and not isinstance(value, bool)

    @classmethod
    def _cancel_id_of(cls, message):
        """(True, id) for a $/cancelRequest notification with
        a real request id, else (False, None)."""
        if not isinstance(message, dict) or "id" in message \
                or message.get("method") != "$/cancelRequest":
            return False, None
        params = message.get("params")
        if not isinstance(params, dict) or "id" not in params:
            return False, None
        if not cls._valid_request_id(params["id"]):
            return False, None
        return True, params["id"]

    @classmethod
    def _request_id_of(cls, message):
        """(True, id) for a request with a real request id,
        else (False, None)."""
        if not isinstance(message, dict) or "id" not in message \
                or not isinstance(message.get("method"), str):
            return False, None
        if not cls._valid_request_id(message["id"]):
            return False, None
        return True, message["id"]

    @staticmethod
    def _did_change_identity(message):
        """(uri, version, full_text) for a well-formed
        didChange notification, else None.  Computed once,
        when the message queues, and cached on its pending
        item: recomputing it for every queued message on
        every supersession scan was the quadratic term in a
        pipelined burst.  A version outside the declared
        0..MAX_DOCUMENT_VERSION range has no identity: it
        will be rejected when its turn comes, so it must not
        supersede (and thereby silence) the newest valid
        version queued before it."""
        if not isinstance(message, dict) or "id" in message \
                or message.get("method") \
                != "textDocument/didChange":
            return None
        params = message.get("params")
        if not isinstance(params, dict):
            return None
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict) \
                or not isinstance(text_document.get("uri"), str):
            return None
        version = text_document.get("version")
        if not isinstance(version, int) \
                or isinstance(version, bool) \
                or not 0 <= version <= MAX_DOCUMENT_VERSION:
            return None
        changes = params.get("contentChanges")
        if not isinstance(changes, list) or not changes:
            return None
        full_text = all(
            isinstance(change, dict)
            and isinstance(change.get("text"), str)
            and change.get("range") is None
            for change in changes)
        return text_document["uri"], version, full_text

    @staticmethod
    def _did_save_identity(message):
        """The saved URI for a well-formed didSave
        notification, else None.  Only such notifications
        merge with a queued run of saves (see serve): a
        didSave sent as a request, or one whose params name
        no document, keeps its own turn and its own error or
        log line, and bounds the run on either side."""
        if not isinstance(message, dict) or "id" in message \
                or message.get("method") \
                != "textDocument/didSave":
            return None
        params = message.get("params")
        if not isinstance(params, dict):
            return None
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict) \
                or not isinstance(text_document.get("uri"), str):
            return None
        return text_document["uri"]

    @staticmethod
    def _is_known_noop(message):
        """True for a notification the running server answers
        with no output and no state change (see
        _NOOP_NOTIFICATIONS): the four dispatched to nothing,
        and any unknown notification, which the base protocol
        says to ignore.  Only such a message may be crossed
        by the Save All merge in serve(); a request -- even
        an unknown one, which is answered METHOD_NOT_FOUND --
        a document notification, $/cancelRequest, exit and a
        malformed message all keep their turn."""
        if not isinstance(message, dict) or "id" in message:
            return False
        method = message.get("method")
        if not isinstance(method, str):
            return False
        return method in _NOOP_NOTIFICATIONS or (
            method not in _REQUEST_METHODS
            and method not in _NOTIFICATION_METHODS)

    @staticmethod
    def _queue_barrier(message):
        """("global", None) for shutdown/exit, ("uri", uri)
        for a didOpen/didClose of that document, else None:
        the queued messages a supersession query must not
        look past, classified once when the message queues."""
        if not isinstance(message, dict):
            return None
        method = message.get("method")
        if method in ("shutdown", "exit"):
            return "global", None
        if method in ("textDocument/didOpen",
                      "textDocument/didClose"):
            params = message.get("params")
            text_document = params.get("textDocument") \
                if isinstance(params, dict) else None
            if isinstance(text_document, dict) \
                    and isinstance(text_document.get("uri"),
                                   str):
                return "uri", text_document["uri"]
        return None

    def _is_superseded(self, item, supersession):
        """True when a newer full-text didChange for the same
        document is already queued behind this one, so this
        version's analysis would publish diagnostics the
        client has already moved past.  A change queued past
        a close/reopen of the document or past shutdown/exit
        (or EOF) does not supersede this one, and neither
        does a queued ranged change -- if it then fails to
        apply, this version is the newest text and its
        diagnostics must publish.  Answered from the enqueue
        index (cached identity, per-URI latest-version index,
        barrier positions), never by rescanning the queue."""
        identity = item[5]
        if identity is None:
            return False
        latest = supersession.latest_queued(item)
        if self.state != "running":
            return False
        return latest is not None and latest > identity[1]

    # -- dispatch ------------------------------------------------------

    def handle(self, message, superseded=False):
        try:
            self._handle_message(message, superseded=superseded)
        finally:
            # Every answered request completes its id, however
            # it was answered (result, lifecycle error,
            # cancelled, internal error on its way out): a
            # cancellation arriving afterwards is late for
            # this finished request and must not poison a
            # later reuse of the id, and a pre-cancellation
            # recorded for it is spent either way.
            if isinstance(message, dict) and "id" in message \
                    and self._valid_request_id(message["id"]):
                self.cancelled.discard(message["id"])
                self.completed.add(message["id"])

    def _handle_message(self, message, superseded=False):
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
            "textDocument/didChange": lambda p: self._did_change(
                p, analyze=not superseded),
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
        if not self._valid_request_id(request_id):
            self.log_message(
                f"$/cancelRequest with a non-request id "
                f"{_short_repr(request_id)}; ignored")
            return
        if request_id in self.completed:
            # Late cancellation: the request it names was
            # already answered (executed or cancelled), so
            # this must not be remembered against a future
            # request reusing the id.
            return
        # No cap, silent or otherwise: every cancellation is
        # remembered (integer ids interval-compressed, see
        # CancelledIds) and honored whenever the request
        # arrives.  The old 1024 cap silently dropped later
        # cancellations, which then executed as if never
        # cancelled.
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
        # Workspace root, in order: a usable file rootUri,
        # else the first usable workspaceFolders entry, else a
        # usable rootPath.  A non-file rootUri (untitled:x)
        # must not shadow valid workspace folders, and one
        # malformed folder entry (null, a non-string uri) must
        # not hide a valid folder after it -- either used to
        # leave the root unset, so an untitled document
        # importing a sibling got ONX-E5001 and definition
        # null despite the client declaring a workspace.
        self.root_path = uri_to_path(params.get("rootUri"))
        folders = params.get("workspaceFolders")
        if self.root_path is None and isinstance(folders, list):
            for folder in folders:
                if isinstance(folder, dict):
                    self.root_path = uri_to_path(folder.get("uri"))
                    if self.root_path is not None:
                        break
        # rootPath is a deprecated string path; a non-string
        # value (123, a list) is ignored, never stored: storing
        # it poisoned every later path join, so an untitled
        # document importing a sibling lost its diagnostics to
        # a TypeError instead of publishing them.  A string
        # with an embedded NUL or lone surrogate is ignored
        # the same way.
        root_path = params.get("rootPath")
        if self.root_path is None and _valid_path_text(root_path):
            self.root_path = root_path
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
        version = text_document.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            # Same rule as didChange: a malformed version
            # (float, bool, string, null, missing) is rejected
            # and logged, never silently opened and published
            # with no version stamp.  A document already open
            # keeps its previous text and version.
            document = self.documents.get(uri)
            kept = (f", text kept as version "
                    f"{_short_repr(document['version'])}"
                    if document is not None
                    else ", document not opened")
            self.log_message(
                f"didOpen with malformed version "
                f"{_short_repr(version)} for {uri}; ignored{kept}")
            return
        if not 0 <= version <= MAX_DOCUMENT_VERSION:
            # A negative or over-bound version is rejected
            # with the declared bound, never clamped to it
            # (diagnostics would publish under a stamp the
            # client never sent) and never accepted (a huge
            # version leaves no later edit able to exceed it,
            # so the document would freeze at this text; a
            # negative one breaks the counter's floor).  An
            # already-open document keeps its text and version.
            document = self.documents.get(uri)
            kept = (f", text kept as version "
                    f"{_short_repr(document['version'])}"
                    if document is not None
                    else ", document not opened")
            self.log_message(
                f"didOpen with out-of-range version "
                f"{_short_repr(version)} for {uri}; versions "
                f"must be between 0 and "
                f"{MAX_DOCUMENT_VERSION}; ignored{kept}")
            return
        text = text_document.get("text")
        if not isinstance(text, str):
            self.log_message("didOpen: textDocument.text must be a "
                             "string; ignored")
            return
        document = self.documents.get(uri)
        if document is not None \
                and version <= document["version"]:
            # Duplicate didOpen for an already-open document
            # (the client should didClose first): monotonicity
            # is checked exactly as for didChange, so an equal
            # or lower version never overwrites the open text
            # or republishes diagnostics for text the client
            # has moved past.  Only a strictly newer duplicate
            # re-opens, replacing the document below.
            self.log_message(
                f"didOpen with stale version "
                f"{_short_repr(version)} (current "
                f"{_short_repr(document['version'])}) for {uri}; "
                f"duplicate open ignored, text kept as version "
                f"{_short_repr(document['version'])}")
            return
        # A symlink an open document was opened through may
        # have been retargeted since: refresh the cached
        # real paths before this document joins the index,
        # so the winner for one file spelled two ways is
        # decided on where the spellings point now.
        self._refresh_document_paths()
        if uri not in self.documents:
            self._document_position[uri] = \
                len(self.document_order)
            self.document_order.append(uri)
        path = uri_to_path(uri)
        # A strictly newer duplicate re-open replaces the
        # document object, but its diagnostic contributions
        # under this URI are still published until the fresh
        # analysis replaces them: carry the target set over,
        # or the fresh _replace_contributions would not know
        # which stale targets to drop.
        previous = self.documents.get(uri)
        self.documents[uri] = {
            "uri": uri,
            "path": path,
            # Cached, and refreshed at batch/hover/save
            # entry points (see _refresh_document_paths):
            # recomputing the key/realpath per lookup,
            # diagnostic and analysis was the quadratic
            # housekeeping term, but caching it forever
            # stranded the document on the old target when
            # a symlink it was opened through retargeted.
            "path_key": _path_key(path) if path else "",
            "real_path": os.path.realpath(path) if path
            else None,
            # (st_dev, st_ino) of the file the URI names
            # now, or None when it cannot be statted: the
            # hardlink identity the path index and the
            # overrides group on, refreshed with the pair
            # above (see _refresh_document_paths).
            "file_identity": _file_identity(path)
            if path else None,
            "text": text,
            "version": version,
            "reached": set(),
            # {reached path key: (path, stat signature)} at
            # the last analysis; a save compares it to notice
            # a sibling changed on disk past the reached
            # graph (see _did_save_batch).
            "reached_stat": {},
            # Target URIs this owner currently contributes
            # diagnostics to, so replacing or dropping its
            # contributions never scans every target.
            "contribution_targets": set(
                previous.get("contribution_targets") or ())
            if previous is not None else set(),
            "compiler": None,
            "contract_status": {},
            "index": None,
            "analyzed_version": object(),
            # What the last analysis actually read, for
            # hover enrichment freshness: the shared
            # source-overrides map it ran with, and
            # {module identity-or-path key: sha256 of the
            # source the compiler read} (see
            # _enrichment_fresh).  A
            # superseded helper edit applied but not
            # analyzed must not lend its predecessor's
            # inferred types or contract statuses to hover.
            "analyzed_overrides": None,
            "analyzed_module_hashes": {},
            # Interface fingerprint of the last analysis (see
            # _interface_fingerprint): an edit that leaves it
            # unchanged cannot change an importer's own
            # diagnostics, so dependents reuse their previous
            # analysis instead of re-checking the whole program
            # per importer.
            "interface_fingerprint": None,
            # True when a file-identity (or path) move
            # discovered since the last analysis may have
            # changed which open document wins a file this
            # document reached: its previous analysis then
            # describes a different winner's text, so it
            # must re-check whole instead of reusing that
            # analysis after an interface-preserving edit
            # (see _refresh_document_paths).  Cleared by
            # the next whole analysis of this document.
            "reuse_stale": False,
            # (text object, lines, tokens) for hover/definition:
            # lexing the whole document per hover made hover on
            # a large file pay a full lex every time.
            "token_cache": None,
        }
        if previous is not None:
            # The replaced object may sit in an identity
            # bucket the new one does not (the file was
            # replaced between the two opens): unindex it,
            # or a hardlink lookup keeps answering with the
            # stale document object and its old text.
            self._unindex_document(previous)
        self._index_document(self.documents[uri])
        self._overrides_cache = None
        self._analyze_with_dependents(uri)

    def _did_change(self, params, analyze=True):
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
            # A malformed version (float, bool, string, null,
            # missing) must not be applied and then published
            # under the previous version's stamp: the client
            # would read diagnostics for new text as if they
            # belonged to the old version.  Reject the whole
            # change, declared via window/logMessage, and keep
            # the text the last valid version described.
            self.log_message(
                f"didChange with malformed version "
                f"{_short_repr(version)} for {uri}; ignored, "
                f"text kept as version "
                f"{_short_repr(document['version'])}")
            return
        if not 0 <= version <= MAX_DOCUMENT_VERSION:
            # Same declared bound as didOpen: a negative or
            # over-bound version is rejected and logged with
            # the bound, never clamped or accepted to freeze
            # the document at this text.
            self.log_message(
                f"didChange with out-of-range version "
                f"{_short_repr(version)} for {uri}; versions "
                f"must be between 0 and "
                f"{MAX_DOCUMENT_VERSION}; ignored, text kept "
                f"as version "
                f"{_short_repr(document['version'])}")
            return
        if document["version"] is not None \
                and version <= document["version"]:
            # A stale version must never overwrite newer text or
            # publish diagnostics for text the client has moved
            # past.
            self.log_message(
                f"didChange with stale version "
                f"{_short_repr(version)} (current "
                f"{_short_repr(document['version'])}) for {uri}; "
                f"ignored")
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
        document["version"] = version
        self._overrides_cache = None
        # A superseded version (a newer didChange for this
        # document is already queued behind this one) is
        # applied -- a later ranged change builds on its text
        # -- but not analyzed: analyzing every queued version
        # of a helper re-checked the helper and every importer
        # per keystroke burst, and shutdown queued behind the
        # burst waited seconds for diagnostics nobody would
        # read.  The newest queued version analyzes and
        # publishes; versions publish monotonically, never
        # stale-after-newer.
        if analyze:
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
        # Refresh first: a retargeted symlink moves the
        # closing document (and every other open one) to
        # its current target, so unindexing removes the
        # entry that is actually indexed and dependents
        # of either the old or the new target re-check.
        retargeted_old_keys = set()
        for changed, old_key, _new_key, old_identity \
                in self._refresh_document_paths():
            if changed["uri"] != uri:
                continue
            if old_key:
                retargeted_old_keys.add(old_key)
            if old_identity is not None:
                retargeted_old_keys.add(old_identity)
        document = self.documents.pop(uri, None)
        position = self._document_position.pop(uri, None)
        if position is not None:
            del self.document_order[position]
            for later in self.document_order[position:]:
                self._document_position[later] -= 1
        if document is None:
            return
        self._unindex_document(document)
        self._overrides_cache = None
        # Drop this entry's diagnostic contributions everywhere:
        # a sibling only it reported on clears instead of staying
        # published with no open owner, and the closed URI itself
        # republishes whatever other open entries still report
        # on it (usually nothing: an explicit empty list).  The
        # document's own target set names them; scanning every
        # contribution target per close made closing N
        # documents quadratic.
        affected = list(document.get("contribution_targets")
                        or ())
        for target in affected:
            owners = self.diag_contributions.get(target)
            if owners is not None and uri in owners:
                del owners[uri]
                if not owners:
                    del self.diag_contributions[target]
        document["contribution_targets"] = set()
        # Documents that imported it now see the on-disk text.
        # Re-analyze them before publishing anything, so no
        # intermediate union computed from the closed document's
        # unsaved text is ever published.
        dependents = []
        if document["path"]:
            # By identity too: an importer that reached a
            # hardlink name of this file never reached its
            # path key, and closing the winner changes what
            # that importer checks all the same.
            keys = retargeted_old_keys | {
                self._document_path_key(document)}
            identity = self._document_file_identity(document)
            if identity is not None:
                keys.add(identity)
            for other_uri in list(self.document_order):
                other = self.documents.get(other_uri)
                if other is not None and not keys.isdisjoint(
                        other["reached"]):
                    dependents.append(other)
        self._analyze_batch(dependents,
                            extra_affected=set(affected) | {uri},
                            force_uris={uri})

    def _did_save(self, params):
        self._did_save_batch([params])

    def _did_save_batch(self, params_list):
        """One save, or a queued run of saves merged by
        serve() (Save All).  Every saved text applies in
        order -- a document saved twice in the run keeps its
        last text and is analyzed once, on that text, never
        publishing the intermediate one -- and every saved
        open document seeds the one analysis batch, so an
        unrelated document in the run is re-checked too,
        not skipped for the last save in the queue.

        Both save forms (text sent or not, changed or not)
        say the bytes on disk may differ from what the last
        check read -- the saved file's, and any sibling
        saved with it.  Re-checking only the saved documents
        left every other open owner sharing a reached path
        holding its stale state: main and helper both
        importing a broken sub kept sub's ONX-E2001 published
        after sub was fixed on disk and either owner was
        saved, because the other owner's copy survived in
        the union, and an owner whose diagnostic sat on
        itself (missing or ambiguous module, a type error
        against a changed helper signature) or who was clean
        contributed nothing to any reached target, so
        contribution-based discovery never queued it at all.
        A save therefore also re-checks each co-owner whose
        reached paths intersect a saved document's previous
        or fresh reached paths, transitively (see
        _analyze_batch).

        Intersection alone cannot see the graph expand on
        disk: bridge, imported by other, gains an import of
        a broken helper on disk, while main (which imports
        helper directly) saves -- other never reached helper
        and main never reached bridge, so no reached sets
        intersect and other's stale clean list survives over
        a now-broken bridge.  Each analysis therefore
        snapshots the stat signature of every reached path,
        and a save compares every open document's snapshot
        (each distinct path statted once for the batch): a
        document whose reached file changed, appeared or
        vanished on disk since its last check seeds the
        batch and re-checks whole, whatever was saved.

        A didSave for a document that is not open is a seed
        too, by its path and identity: the client is saying
        that file's disk bytes were just written, so every
        open owner that reached the file -- under this
        spelling or a hardlink name -- re-checks whole;
        ignoring it left a helper created and saved outside
        the editor's open set clearing nobody.  The seed is
        by path, not by stat comparison, so it holds even
        when the write preserved size and mtime."""
        # A symlink retargeted since a document opened
        # moves it to a different file: refresh the cached
        # real paths (poisoning the stat snapshots of
        # documents that reached either target, so they
        # seed below) before any seed or stat comparison
        # judges the old target.
        self._refresh_document_paths()
        saved_uris = []
        seen = set()
        unopened_keys = set()
        for params in params_list:
            uri, _td = self._document_params(params, "didSave")
            if uri is None:
                continue
            document = self.documents.get(uri)
            if document is None:
                path = uri_to_path(uri)
                if path:
                    unopened_keys.add(_path_key(path))
                    # And by identity: an owner that reached
                    # a hardlink name of the saved file
                    # reached neither this spelling nor its
                    # path key.
                    identity = _file_identity(path)
                    if identity is not None:
                        unopened_keys.add(identity)
                continue
            text = params.get("text") \
                if isinstance(params, dict) else None
            if isinstance(text, str) \
                    and text != document["text"]:
                # includeText is declared false; a client that
                # sends the text anyway is taken at its word.
                document["text"] = text
                self._overrides_cache = None
            if uri not in seen:
                seen.add(uri)
                saved_uris.append(uri)
        seed_uris = list(saved_uris)
        if unopened_keys:
            for uri in self.document_order:
                if uri in seen:
                    continue
                document = self.documents.get(uri)
                if document is not None \
                        and not unopened_keys.isdisjoint(
                            document["reached"]):
                    seen.add(uri)
                    seed_uris.append(uri)
        for uri in self._stat_dirty_uris():
            if uri not in seen:
                seen.add(uri)
                seed_uris.append(uri)
        if seed_uris:
            self._analyze_documents(
                seed_uris,
                changed_uri=saved_uris[0] if saved_uris
                else seed_uris[0],
                saved=True)

    @staticmethod
    def _stat_signature(path):
        """(st_dev, st_ino, mode, mtime_ns, ctime_ns, size)
        for `path`, or None when it cannot be statted
        (missing, a dangling link, an unusable spelling).
        The device joins the inode -- an inode number alone
        names a file only on one device, so a path remounted
        or replaced from another device could compare equal
        on inode, size and a preserved mtime -- and ctime
        joins mtime: a rewrite that preserves size and
        restores mtime still moves ctime (no utime sets it
        back), so the save-time comparison sees a change
        the old signature called unchanged.  Stat never
        opens the file, so a FIFO candidate cannot block
        the comparison."""
        try:
            result = os.stat(path)
        except (OSError, ValueError, UnicodeEncodeError):
            return None
        return (result.st_dev, result.st_ino, result.st_mode,
                result.st_mtime_ns, result.st_ctime_ns,
                result.st_size)

    def _stat_dirty_uris(self):
        """Open documents whose reached-path stat snapshot
        no longer matches the disk: a file they reached
        changed, appeared or vanished since their last
        analysis, so that analysis -- including the graph
        it reached -- may be stale.  Each distinct reached
        path is statted once for the whole comparison,
        however many documents reached it.  A document with
        reached paths but no snapshot (its analysis never
        completed one) counts as dirty: re-checking is the
        safe side."""
        dirty = []
        signatures = {}
        for uri in self.document_order:
            document = self.documents.get(uri)
            if document is None:
                continue
            snapshot = document.get("reached_stat")
            if not snapshot:
                if document.get("reached"):
                    dirty.append(uri)
                continue
            for key, (path, signature) in snapshot.items():
                if key not in signatures:
                    signatures[key] = \
                        self._stat_signature(path)
                if signatures[key] != signature:
                    dirty.append(uri)
                    break
        return dirty

    def _analyze_with_dependents(self, uri, saved=False):
        self._analyze_documents([uri], changed_uri=uri,
                                saved=saved)

    def _analyze_documents(self, seed_uris, changed_uri,
                           saved=False):
        """Analyze the seed documents and every other open
        document whose last check reached a seed's file (an
        unsaved helper edit changes the importer's
        diagnostics too), publishing only the final unions:
        an intermediate union would republish a dependent's
        stale contribution under the edited document's new
        version.  With `saved`, the seeds re-check whole and
        the batch also re-checks co-owners sharing a reached
        path whole, because a save means disk bytes the
        other owners' contributions were computed from may
        have changed under them."""
        # Refresh retargeted symlinks before choosing
        # dependents: a seed that moved targets pulls in
        # the documents that reached its old target as
        # well as its new one (their reached sets still
        # name the old key).
        retargeted = self._refresh_document_paths()
        seeds = []
        seed_uri_set = set()
        for uri in seed_uris:
            document = self.documents.get(uri)
            if document is not None and uri not in seed_uri_set:
                seed_uri_set.add(uri)
                seeds.append(document)
        if not seeds:
            return
        batch = list(seeds)
        # Path keys and file identities alike: an importer
        # that reached a hardlink name of a seed's file
        # reached its identity, never the seed's path key,
        # and a seed whose identity just moved (retarget,
        # replacement) still owes its old identity's
        # importers a re-check.
        seed_keys = {self._document_path_key(document)
                     for document in seeds if document["path"]}
        seed_keys |= {
            identity for document in seeds
            if (identity := self._document_file_identity(
                document)) is not None}
        for changed, old_key, _new_key, old_identity \
                in retargeted:
            if changed["uri"] not in seed_uri_set:
                continue
            if old_key:
                seed_keys.add(old_key)
            if old_identity is not None:
                seed_keys.add(old_identity)
        if seed_keys:
            for other_uri in list(self.document_order):
                if other_uri in seed_uri_set:
                    continue
                other = self.documents.get(other_uri)
                if other is not None \
                        and not seed_keys.isdisjoint(other["reached"]):
                    batch.append(other)
        self._analyze_batch(
            batch, changed_uri=changed_uri,
            recheck_co_owners=saved,
            forced_uris=seed_uri_set if saved else ())

    def _safe_base_dir(self):
        """Directory imports of a pathless document resolve
        against: the workspace root, else the server cwd, else
        the filesystem root.  os.getcwd() raises when the
        server's working directory was deleted under it; that
        used to lose an untitled document's diagnostics and
        answer hover -32603 instead of publishing the explicit
        missing-module diagnostic."""
        if self.root_path:
            return self.root_path
        try:
            return os.getcwd()
        except OSError:
            return os.path.abspath(os.sep)

    # -- analysis: the check core over in-memory text ------------------

    @staticmethod
    def _document_path_key(document):
        """The document's cached path key (computed and
        cached on first use for a document dict built
        without one).  The cache is refreshed at batch,
        save and hover entry points, never per lookup:
        a symlink the document was opened through can
        retarget under it, and a key cached forever
        stranded the document on the old target."""
        key = document.get("path_key")
        if key is None:
            key = _path_key(document["path"]) \
                if document.get("path") else ""
            document["path_key"] = key
        return key

    @staticmethod
    def _document_file_identity(document):
        """The document's cached (st_dev, st_ino) identity,
        or None when its file cannot be statted (computed
        and cached on first use for a document dict built
        without one).  Refreshed with the path key at
        batch, save and hover entry points, never per
        lookup: a file created, deleted or replaced under
        an open document changes which hardlink group it
        belongs to, and an identity cached forever would
        keep grouping it with the old file."""
        if "file_identity" not in document:
            document["file_identity"] = _file_identity(
                document["path"]) \
                if document.get("path") else None
        return document["file_identity"]

    def _document_index_keys(self, document):
        """The index keys a document sits under: its path
        key always (the fallback spelling), plus its file
        identity when it has one (the hardlink group)."""
        keys = [self._document_path_key(document)]
        identity = self._document_file_identity(document)
        if identity is not None:
            keys.append(identity)
        return keys

    def _index_document(self, document):
        if document.get("path"):
            for key in self._document_index_keys(document):
                bucket = self._documents_by_identity \
                    .setdefault(key, {})
                # Re-opening the same URI replaces the
                # document object in its open-order slot; a
                # second URI naming the same file queues
                # behind the first.  The bucket stays in
                # open order even when a retargeted symlink
                # (or a file created as a hardlink) moves a
                # document into a bucket another spelling
                # already holds: the first opened wins the
                # file, whichever target each spelling
                # pointed at when it opened.
                bucket[document["uri"]] = document
                if len(bucket) > 1:
                    self._documents_by_identity[key] = {
                        uri: bucket[uri] for uri in sorted(
                            bucket,
                            key=lambda uri:
                            self._document_position.get(
                                uri,
                                len(self.document_order)))}

    def _unindex_document(self, document):
        if document.get("path"):
            for key in self._document_index_keys(document):
                bucket = self._documents_by_identity.get(key)
                if bucket is not None:
                    bucket.pop(document["uri"], None)
                    if not bucket:
                        del self._documents_by_identity[key]

    def _refresh_document_paths(self):
        """Re-resolve every open document's real path and
        file identity; return [(document, old path key,
        new path key, old identity)] for the ones a
        retargeted symlink or a replaced/created/deleted
        file moved.

        The cached real_path/path_key/identity triple is
        what the path index and the source-overrides map
        key on, and it was computed once at didOpen:
        retarget the link a helper was opened through and
        the index kept answering for the old file while
        the overrides kept shadowing it, so the document's
        unsaved text applied to a file its URI no longer
        names and the file it now names read from disk.
        Identity moves without the real path moving too:
        a document opened before its file existed joins
        the hardlink group of the file later created at
        its path, and a file replaced under an open
        document leaves its old group.  Refreshing runs
        once per batch/save/hover entry point -- one
        realpath and one stat per open document, never
        per lookup or per analysis -- and a move
        reindexes the document, drops the overrides
        cache, invalidates the symbol index of every
        document that reached either target (by path key
        or by identity), poisons those documents'
        stat snapshots so the next save re-checks them
        whole even when nothing else discovers them, and
        marks them reuse-stale: a move can change which
        open document wins the file (a document replaced
        by a hardlink into a group an earlier-opened
        spelling wins, or the winner replaced out of its
        group so a loser is promoted), and a dependent
        whose last analysis read the old winner must not
        reuse it after a later interface-preserving edit
        of either spelling -- the fingerprint compares
        the edited document alone and cannot see that
        the effective source became another document's
        text.  The mark is state, not a batch-local
        signal, because the move may be discovered at a
        hover entry point long before that edit."""
        changed = []
        for uri in list(self.document_order):
            document = self.documents.get(uri)
            if document is None or not document.get("path"):
                continue
            try:
                real_path = os.path.realpath(document["path"])
            except (ValueError, UnicodeEncodeError):
                continue
            path_key = os.path.normcase(real_path)
            identity = _file_identity(document["path"])
            if real_path == document.get("real_path") \
                    and path_key == document.get("path_key") \
                    and identity == self \
                    ._document_file_identity(document):
                continue
            old_key = document.get("path_key") or ""
            old_identity = self._document_file_identity(
                document)
            self._unindex_document(document)
            document["real_path"] = real_path
            document["path_key"] = path_key
            document["file_identity"] = identity
            self._index_document(document)
            document["index"] = None
            changed.append((document, old_key, path_key,
                            old_identity))
        if changed:
            self._overrides_cache = None
            changed_keys = {key for _document, old_key, new_key,
                            _old_identity in changed
                            for key in (old_key, new_key) if key}
            # Reached sets name identities as well as path
            # keys (a hardlink name reached is its identity,
            # not the open spelling's key), so index
            # invalidation judges both; the stat snapshots
            # are keyed by path key alone, so poisoning
            # stays with changed_keys.
            changed_reached = set(changed_keys)
            for document, _old, _new, old_identity in changed:
                if old_identity is not None:
                    changed_reached.add(old_identity)
                identity = self._document_file_identity(
                    document)
                if identity is not None:
                    changed_reached.add(identity)
            changed_uris = {document["uri"]
                            for document, _old, _new, _ident
                            in changed}
            for uri in self.document_order:
                document = self.documents.get(uri)
                if document is None:
                    continue
                if uri in changed_uris or not changed_reached \
                        .isdisjoint(document.get("reached")
                                    or ()):
                    document["index"] = None
                    document["reuse_stale"] = True
                    reached_stat = document.get("reached_stat") \
                        or {}
                    for key in changed_keys & set(reached_stat):
                        reached_stat[key] = (
                            reached_stat[key][0],
                            _STAT_UNMATCHABLE)
        return changed

    def _open_overrides(self):
        """{realpath: unsaved text} for every open document,
        built once and cached until a text opens, changes,
        saves or closes (each of those clears the cache).
        A batch fetches it once and shares it across its
        analyses; the compiler only reads the map.  Keys are
        the documents' cached realpaths, so building it is
        a dict pass with no filesystem calls.

        One file spelled by two URIs has one winner --
        the first opened, the same document the identity
        index answers with.  The winner group is the file
        identity (st_dev, st_ino), so two hardlink names
        group together though their real paths differ;
        a document that cannot be statted groups by its
        path key, the fallback spelling.  Building this
        map in dict order with later spellings overwriting
        earlier ones made the compiler check the second
        spelling's text while hover, definition and
        diagnostic grouping resolved the first, so the two
        halves of the server disagreed about what the file
        says.  A candidate spelled as a third hardlink
        name nobody opened resolves by identity on lookup
        (see _SourceOverrides), not from disk."""
        if self._overrides_cache is None:
            overrides = {}
            identity_texts = {}
            ordered = [self.documents[uri]
                       for uri in self.document_order
                       if uri in self.documents]
            ordered += [document for uri, document
                        in self.documents.items()
                        if uri not in self._document_position]
            winner_text_by_group = {}
            for document in ordered:
                if document["path"]:
                    real_path = document.get("real_path")
                    if real_path is None:
                        real_path = os.path.realpath(
                            document["path"])
                        document["real_path"] = real_path
                    identity = self._document_file_identity(
                        document)
                    group = identity if identity is not None \
                        else self._document_path_key(document)
                    # Every spelling's realpath maps to the
                    # winner's text: spellings can differ
                    # only in case on a case-insensitive
                    # filesystem, and the compiler looks the
                    # map up by the candidate's exact
                    # realpath, so keying only the winner's
                    # spelling would let a candidate spelled
                    # like the loser read the loser (or disk).
                    winner_text = winner_text_by_group \
                        .setdefault(group, document["text"])
                    overrides[real_path] = winner_text
                    if identity is not None:
                        identity_texts.setdefault(
                            identity, winner_text)
            self._overrides_cache = _SourceOverrides(
                overrides, identity_texts=identity_texts)
        return self._overrides_cache

    def _open_document_for_path(self, path):
        """The first-opened open document naming `path`, from
        the identity index: one stat for the query, never a
        scan re-realpath-ing every open document per lookup.
        Identity answers first, so a hardlink name -- opened
        or not -- resolves to the group's winner; the path
        key is the fallback when the query cannot be
        statted (a missing candidate spelled like an open
        document) or its identity bucket is empty (the
        document was opened before its file existed and no
        refresh has grouped it yet)."""
        if not path:
            return None
        identity = _file_identity(path)
        if identity is not None:
            bucket = self._documents_by_identity.get(identity)
            if bucket:
                return next(iter(bucket.values()))
        bucket = self._documents_by_identity.get(
            _path_key(path))
        if bucket:
            return next(iter(bucket.values()))
        return None

    def _is_identity_winner(self, document):
        """True when `document` is the first-opened winner
        of its file-identity group (or of its path-key
        fallback group when it cannot be statted): its
        text is the one the overrides map checks for every
        spelling of the file.  A loser's edit changes no
        effective source, so it must not refresh a
        dependent's hover enrichment with the loser's
        contract statuses or text hash."""
        if not document.get("path"):
            return True
        identity = self._document_file_identity(document)
        key = identity if identity is not None \
            else self._document_path_key(document)
        bucket = self._documents_by_identity.get(key)
        if not bucket:
            return True
        return next(iter(bucket.values())) is document

    def _replace_contributions(self, document, grouped, at_least,
                               affected):
        owner = document["uri"]
        # The document's own target set, not a scan of every
        # contribution target: replacing each of N owners in
        # a batch used to rescan all targets per owner.
        previous = document.get("contribution_targets") or set()
        for uri in previous - set(grouped):
            owners = self.diag_contributions.get(uri)
            if owners is not None and owner in owners:
                del owners[owner]
                if not owners:
                    del self.diag_contributions[uri]
            affected.add(uri)
        for uri, diagnostics in grouped.items():
            self.diag_contributions.setdefault(uri, {})[owner] \
                = (diagnostics, at_least)
            affected.add(uri)
        document["contribution_targets"] = set(grouped)

    @staticmethod
    def _diag_identity(cause_key, diag):
        return cause_key or json.dumps(
            diag, ensure_ascii=False, sort_keys=True)

    def _analyze_batch(self, documents, extra_affected=(),
                       force_uris=(), changed_uri=None,
                       recheck_co_owners=False,
                       forced_uris=()):
        """Analyze each document, replace all their diagnostic
        contributions, then publish each affected URI's union
        once.  A URI an entry previously reported on and no
        longer does loses that entry's contribution (fixed
        sibling errors clear), but a URI another open entry
        still reports on keeps that entry's diagnostics --
        ownership is reference-counted by contribution, never
        cleared by one owner leaving.

        When the batch is one edited document plus its
        dependents and the edit left the edited document's
        interface fingerprint unchanged (signatures, contracts
        and their statuses, structs, enums, top-level
        statements, transitive modules -- everything an
        importer's own diagnostics can depend on), dependents
        are not re-checked whole: editing a helper used to
        re-run the full compiler once per importer (five
        importers, seconds before shutdown queued behind the
        edit answered).  A dependent keeps its previous
        contribution, pruned of the diagnostics the edited
        document's own fresh analysis now owns, so helper
        errors still update from the shared analysis and
        importer errors stay exactly as last computed.  Any
        interface change, or no fingerprint (syntax/structural
        failure), re-checks every dependent whole, and so
        does a file-identity move since the dependent last
        checked (reuse_stale, set by
        _refresh_document_paths): the move may have changed
        which open document wins a hardlink group the
        dependent reached, so its previous analysis may
        describe another document's text however unchanged
        the edited document's own interface is.

        With `recheck_co_owners` (a didSave: disk bytes may
        have changed), every other open document whose
        reached paths intersect the previous or fresh
        reached paths of a document analyzed in this batch
        is queued for a whole re-check, never the reuse
        prune: its diagnostics were computed from the old
        disk bytes, and pruning them against the saved
        owner's identities could delete a diagnostic it
        still truly reports.  The previous paths count, so
        dropping an import in the saved text does not strand
        the other owners, and the fresh paths count, so
        adding one discovers them.  Intersection, not
        contribution: a missing-module (ONX-E5001),
        ambiguous-import (ONX-E5004) or type (ONX-E1001)
        diagnostic is published on the importer itself, and
        a clean owner contributes nothing anywhere, so
        discovering co-owners only through contributions to
        a reached target left exactly those owners stale --
        a stale error after the sibling was fixed on disk,
        or a stale clean list after it broke.  Owners
        contributing to a reached or previously contributed
        target are queued as well.  Discovery runs after
        each fresh analysis, so it sees the paths that
        analysis actually reached, and a re-checked
        co-owner's own previous/fresh reached paths pull in
        their co-owners in turn (transitive discovery: a
        document sharing no path with the saved one is
        still reached through a co-owner bridging to it);
        each document re-checks whole at most once per
        batch.  Discovery itself is indexed -- reached-path
        and contribution owners are mapped once for the
        batch and each path/target expands once -- so a
        Save All batch of N documents is N analyses with
        near-linear discovery, not N scans of every owner.
        """
        affected = set(extra_affected)
        # The source overrides once for the whole batch:
        # no text changes while a batch analyzes, and the
        # compiler only reads the map, so every analysis
        # shares this one instead of rebuilding it (a
        # realpath per open document) per document.
        overrides = self._open_overrides()
        changed = None
        changed_old_fingerprint = None
        changed_old_identities = {}
        changed_old_reached = set()
        changed_reuse_stale = False
        if changed_uri is not None:
            changed = self.documents.get(changed_uri)
        if changed is not None and changed in documents:
            changed_old_fingerprint = changed.get(
                "interface_fingerprint")
            # Captured before the fresh analysis clears
            # it: the edited document itself moved identity
            # (or path) since the dependents last checked,
            # so which document wins its file may have
            # changed under them even when its own
            # interface fingerprint stands.
            changed_reuse_stale = bool(
                changed.get("reuse_stale"))
            changed_old_reached = set(changed.get("reached") or ())
            for target in changed.get("contribution_targets") \
                    or ():
                owners = self.diag_contributions.get(target)
                if owners is not None \
                        and changed_uri in owners:
                    changed_old_identities[target] = {
                        self._diag_identity(cause_key, diag)
                        for cause_key, diag in owners[changed_uri][0]}
            documents = [changed] + [d for d in documents
                                     if d is not changed]
        changed_grouped = {}
        changed_at_least = False
        reuse_dependents = False
        # The batch is a queue: a save's co-owner discovery
        # appends owners a fresh analysis proves stale.
        # `pending` holds queued URIs not yet processed,
        # `forced` those that must re-check whole (never the
        # reuse prune), `whole` those already re-checked
        # whole in this batch, whose fresh contributions
        # need no second run.
        documents = list(documents)
        pending = {document["uri"] for document in documents}
        forced = set(forced_uris)
        whole = set()
        # Co-owner discovery index for a save batch, built
        # once from the pre-batch state: which open documents
        # reached each path, which owners contribute to each
        # target URI and to each target path, and each
        # owner's contribution targets.  A document's entry
        # here is its state before this batch -- exactly the
        # stale state discovery must judge -- and each path
        # or target expands at most once (the `expanded`
        # sets), so discovering through every re-checked
        # co-owner stays near-linear in the total reached
        # paths instead of rescanning every owner and every
        # contribution per analysis.
        discovery = None
        if recheck_co_owners:
            reached_owners = {}
            owner_targets = {}
            for owner_uri in self.document_order:
                owner = self.documents.get(owner_uri)
                if owner is None:
                    continue
                for key in owner.get("reached") or ():
                    reached_owners.setdefault(key, []) \
                        .append(owner_uri)
                owner_targets[owner_uri] = set(
                    owner.get("contribution_targets") or ())
            contribution_by_target = {}
            contribution_by_path = {}
            for target, owners in \
                    self.diag_contributions.items():
                contribution_by_target[target] = list(owners)
                target_document = self.documents.get(target)
                target_keys = []
                if target_document is not None \
                        and target_document["path"]:
                    target_keys.append(
                        self._document_path_key(
                            target_document))
                    identity = self._document_file_identity(
                        target_document)
                    if identity is not None:
                        target_keys.append(identity)
                else:
                    target_path = uri_to_path(target)
                    if target_path:
                        target_keys.append(
                            _path_key(target_path))
                        identity = _file_identity(target_path)
                        if identity is not None:
                            target_keys.append(identity)
                for target_key in target_keys:
                    if target_key:
                        contribution_by_path.setdefault(
                            target_key, []) \
                            .extend(owners)
            discovery = {
                "reached_owners": reached_owners,
                "contribution_by_target":
                    contribution_by_target,
                "contribution_by_path": contribution_by_path,
                "owner_targets": owner_targets,
                "expanded_reached": set(),
                "expanded_contribution_paths": set(),
                "expanded_targets": set(),
            }
        index = 0
        while index < len(documents):
            document = documents[index]
            index += 1
            pending.discard(document["uri"])
            previous_targets = set(
                discovery["owner_targets"].get(
                    document["uri"], ())) \
                if recheck_co_owners else set()
            previous_reached = set(document.get("reached") or ()) \
                if recheck_co_owners else set()
            if document is changed:
                grouped, reached, at_least = self._analyze(
                    document, overrides)
                document["reached"] = reached
                changed_grouped = grouped
                changed_at_least = at_least
                self._replace_contributions(
                    document, grouped, at_least, affected)
                whole.add(document["uri"])
                new_fingerprint = document.get(
                    "interface_fingerprint")
                reuse_dependents = bool(
                    not changed_reuse_stale
                    and changed_old_fingerprint is not None
                    and new_fingerprint is not None
                    and new_fingerprint == changed_old_fingerprint)
                if recheck_co_owners:
                    self._queue_co_owners(
                        document, grouped, previous_targets,
                        previous_reached | reached, documents,
                        pending, forced, whole, discovery)
                continue
            if document["uri"] not in forced \
                    and reuse_dependents \
                    and self._reuse_dependent(
                        document, changed, changed_old_identities,
                        changed_grouped, changed_old_reached,
                        changed_at_least, affected):
                if recheck_co_owners:
                    # A pruned dependent still bridges
                    # discovery: documents sharing its reached
                    # paths may be stale from the same disk
                    # change even though this document's own
                    # list was kept.
                    self._queue_co_owners(
                        document, {}, previous_targets,
                        previous_reached, documents,
                        pending, forced, whole, discovery)
                continue
            grouped, reached, at_least = self._analyze(
                document, overrides)
            document["reached"] = reached
            self._replace_contributions(
                document, grouped, at_least, affected)
            whole.add(document["uri"])
            if recheck_co_owners:
                self._queue_co_owners(
                    document, grouped, previous_targets,
                    previous_reached | reached, documents,
                    pending, forced, whole, discovery)
        for uri in sorted(affected):
            self._publish_union(uri, force=uri in force_uris)

    def _queue_co_owners(self, document, grouped,
                         previous_targets, reached_keys,
                         documents, pending, forced, whole,
                         discovery):
        """Queue every other open co-owner of `document`:
        every document whose pre-batch reached paths
        intersect `reached_keys` (the document's previous
        and fresh reached paths), plus every owner
        contributing to a target the fresh analysis grouped
        on, a target whose path it reached, or a target it
        contributed to before.  Intersection is the primary
        rule, not contribution: an importer-own diagnostic
        (ONX-E5001/E5004/E1001) and a clean owner leave no
        contribution on the shared sibling for
        contribution-based discovery to find.  Queued owners
        re-check whole: a save means the disk bytes their
        diagnostics were computed from may have changed, so
        neither keeping nor pruning them against the saved
        owner's analysis is sound.  Each reached path,
        contribution path and target expands once per batch
        through the discovery index, so transitive
        discovery over N co-owners is not N rescans."""
        def queue(owner_uri):
            if owner_uri == document["uri"] \
                    or owner_uri in whole:
                return
            owner = self.documents.get(owner_uri)
            if owner is None:
                return
            forced.add(owner_uri)
            if owner_uri not in pending:
                # Not queued yet, or already processed by
                # the reuse prune before this discovery:
                # either way it still owes a whole
                # re-check in this batch.
                documents.append(owner)
                pending.add(owner_uri)

        # Reached keys mix path-key strings with identity
        # tuples; repr orders them without comparing the
        # two kinds against each other.
        for key in sorted(reached_keys, key=repr):
            if key not in discovery["expanded_reached"]:
                discovery["expanded_reached"].add(key)
                for owner_uri in discovery["reached_owners"] \
                        .get(key, ()):
                    queue(owner_uri)
            if key not in \
                    discovery["expanded_contribution_paths"]:
                discovery["expanded_contribution_paths"] \
                    .add(key)
                for owner_uri in \
                        discovery["contribution_by_path"] \
                        .get(key, ()):
                    queue(owner_uri)
        for target in sorted(previous_targets | set(grouped)):
            if target in discovery["expanded_targets"]:
                continue
            discovery["expanded_targets"].add(target)
            for owner_uri in \
                    discovery["contribution_by_target"] \
                    .get(target, ()):
                queue(owner_uri)

    def _reuse_dependent(self, document, changed,
                         changed_old_identities, changed_grouped,
                         changed_old_reached, changed_at_least,
                         affected):
        """Keep a dependent's previous analysis after an
        interface-preserving helper edit.  False when there is
        no previous analysis to keep, and False whenever
        either analysis hit the collection bound: a truncated
        list is not a complete list to filter or keep -- the
        importer's own diagnostics past the bound were never
        collected, so keeping its short (or empty) list after
        the helper is fixed would present missing diagnostics
        as a clean file, and dropping its at_least flag
        because the kept list fits the display cap declared
        that incomplete list whole.  Only a fresh re-check
        knows what the bound hid.  False too when a
        file-identity move since this document last checked
        may have changed which open document wins a file it
        reached (reuse_stale): the kept analysis may
        describe the old winner's text, and an unchanged
        interface fingerprint of the edited spelling cannot
        prove otherwise."""
        if document.get("reuse_stale"):
            return False
        owner = document["uri"]
        # The document's own target set, not a scan of every
        # contribution target per dependent.
        targets = [target for target in
                   document.get("contribution_targets") or ()
                   if owner in self.diag_contributions.get(
                       target, {})]
        if not targets:
            return False
        if document.get("analyzed_version") != document["version"]:
            return False
        if changed_at_least or any(
                self.diag_contributions[target][owner][1]
                for target in targets):
            return False
        # Hover/definition must see the helper's current text
        # (a line-shifting edit moves definitions), so the
        # dependent's symbol index rebuilds on next use; its
        # contract statuses for the changed file come from
        # the shared fresh analysis.
        document["index"] = None
        if changed["path"] \
                and self._is_identity_winner(changed):
            # Enrichment is keyed by file identity, not the
            # edited spelling's path key: the dependent may
            # have reached the file through a hardlink name
            # (its statuses and hash sit under the identity,
            # hover looks them up by the record's identity),
            # and refreshing under the winner's path key
            # alone stranded the fresh entries beside the
            # stale ones hover actually read.  The path key
            # is filtered too, for entries recorded before
            # the file had an identity.  A loser edit skips
            # this entirely (the guard above): the winner's
            # text is still the effective source, and the
            # dependent's enrichment still describes it.
            identity = self._document_file_identity(changed)
            changed_keys = {
                self._document_path_key(changed)}
            if identity is not None:
                changed_keys.add(identity)
            changed_key = identity if identity is not None \
                else self._document_path_key(changed)
            statuses = {
                key: status for key, status
                in document.get("contract_status", {}).items()
                if key[0] not in changed_keys}
            statuses.update(changed.get("contract_status", {}))
            document["contract_status"] = statuses
            # The unchanged interface fingerprint is what
            # lets hover keep the dependent compiler's
            # inferred types for the changed file (a
            # line-shifting edit must not lose them): mark
            # the changed file's current text as the text
            # that enrichment describes, exactly as the
            # contract statuses above were refreshed.  A
            # superseded edit never reaches this reuse, so
            # its text stays unmarked and hover suppresses
            # the stale enrichment instead.
            hashes = dict(
                document.get("analyzed_module_hashes") or {})
            hashes[changed_key] = hashlib.sha256(
                changed["text"].encode(
                    "utf-8", "surrogatepass")).hexdigest()
            document["analyzed_module_hashes"] = hashes
        shared_keys = set(changed_old_reached)
        shared_keys |= set(changed.get("reached") or ())
        if changed["path"]:
            shared_keys.add(self._document_path_key(changed))
            identity = self._document_file_identity(changed)
            if identity is not None:
                shared_keys.add(identity)
        for target in targets:
            diagnostics, old_at_least = \
                self.diag_contributions[target][owner]
            affected.add(target)
            if target == owner:
                # The importer's own diagnostics cannot change
                # when the helper interface did not.  The
                # at_least flag is carried whole, never
                # filtered by the kept list's length: the gate
                # above already refused reuse when either
                # analysis hit the bound, so both flags are
                # False here, and a future caller that reaches
                # this with a bound hit still declares it.
                at_least = changed_at_least or old_at_least
                self.diag_contributions[target][owner] = (
                    diagnostics, at_least)
                continue
            target_document = self.documents.get(target)
            target_keys = set()
            if target_document is not None \
                    and target_document["path"]:
                target_keys.add(self._document_path_key(
                    target_document))
                identity = self._document_file_identity(
                    target_document)
                if identity is not None:
                    target_keys.add(identity)
            else:
                target_path = uri_to_path(target)
                if target_path:
                    target_keys.add(_path_key(target_path))
                    identity = _file_identity(target_path)
                    if identity is not None:
                        target_keys.add(identity)
            if not target_keys \
                    or target_keys.isdisjoint(shared_keys):
                # A file only this importer reaches: the helper
                # edit cannot have changed its diagnostics.
                continue
            # A file the edited document also reaches: its
            # diagnostics are now owned by the edited
            # document's fresh shared analysis.  Drop the
            # dependent's copies of causes that analysis owned
            # before or owns now (stale helper errors must not
            # survive beside the fresh ones); keep a cause
            # only this importer ever reported there.
            owned = set(changed_old_identities.get(target, ()))
            owned |= {self._diag_identity(cause_key, diag)
                      for cause_key, diag
                      in changed_grouped.get(target, [])}
            kept = [(cause_key, diag)
                    for cause_key, diag in diagnostics
                    if self._diag_identity(cause_key, diag)
                    not in owned]
            if kept:
                self.diag_contributions[target][owner] = (
                    kept, changed_at_least or old_at_least)
            else:
                del self.diag_contributions[target][owner]
                if not self.diag_contributions[target]:
                    del self.diag_contributions[target]
                targets_set = document.get(
                    "contribution_targets")
                if targets_set is not None:
                    targets_set.discard(target)
        return True

    def _truncation_diagnostic(self, shown, dropped, at_least):
        """The single ONX-W8003 for one published URI: it
        belongs to the file whose diagnostics were truncated,
        declared once there, never repeated on every importer
        of that file."""
        if dropped:
            if at_least:
                en = (f"diagnostic list truncated: showing "
                      f"{shown} of at least {shown + dropped} "
                      f"diagnostics; at least {dropped} dropped "
                      f"(diagnostic collection may be incomplete)")
                ar = (f"قائمة التشخيصات اتقصّت: معروض {shown} "
                      f"من {shown + dropped} تشخيص على الأقل؛ "
                      f"{dropped} على الأقل اتحذف من العرض "
                      f"(جمع التشخيصات ممكن يكون غير مكتمل)")
                data = {"shown": shown, "dropped": dropped,
                        "at_least": True}
            else:
                en = (f"diagnostic list truncated: showing "
                      f"{shown} of {shown + dropped} "
                      f"diagnostics; {dropped} dropped")
                ar = (f"قائمة التشخيصات اتقصّت: معروض {shown} "
                      f"من {shown + dropped} تشخيص؛ {dropped} "
                      f"اتحذف من العرض")
                data = {"shown": shown, "dropped": dropped}
        else:
            en = (f"diagnostic list may be truncated: showing "
                  f"{shown} diagnostics; diagnostic collection "
                  f"may be incomplete, more may exist")
            ar = (f"قائمة التشخيصات ممكن تكون اتقصّت: معروض "
                  f"{shown} تشخيص؛ جمع التشخيصات ممكن يكون غير مكتمل، "
                  f"وممكن يكون فيه أكتر")
            data = {"shown": shown, "dropped": 0,
                    "at_least": True}
        zero = {"line": 0, "character": 0}
        return {
            "range": {"start": dict(zero), "end": dict(zero)},
            "severity": 2,
            "code": "ONX-W8003",
            "source": "onx",
            "message": f"{en} / {ar}",
            "data": data,
        }

    def _publish_union(self, uri, force=False):
        """Publish the union of every owner's diagnostics for
        `uri`, deduplicated, capped per published file: past
        DIAGNOSTIC_LIMIT the list shows DIAGNOSTIC_LIMIT - 1
        diagnostics (errors before warnings) plus one
        ONX-W8003 on this URI -- the file whose diagnostics
        were dropped.  The cap used to run per entry analysis
        and stamp its W8003 on the entry file, so a helper
        with sixty errors put a truncation notice on every
        importer and repeated it per owner.

        Which owner's wording of one cause is shown is
        deterministic and check-consistent, never open
        order: owners sort as a directory check absorbs
        entries (the workspace root's main entry first,
        then entry paths alphabetically; pathless owners
        last by URI), so helper.bad vs bad, a duplicate
        "in module helper", and an unproven-requires reason
        from two importers resolve to the same copy check
        keeps however the files were opened.  Contracts
        reconcile by identity and rank as check does
        (proven < unproven < broken): a broken contract
        from one importer suppresses the same contract's
        unproven warning from another instead of publishing
        both, while a distinct contract (an ensures beside
        the broken requires) is untouched; at equal rank
        the contract's own file wins the unproven display
        name (f, not helper.f), exactly as check prefers
        the contract's own entry."""
        owners = self.diag_contributions.get(uri, {})

        def owner_order(owner):
            document = self.documents.get(owner)
            path = document["path"] if document else \
                uri_to_path(owner)
            if not path:
                return (2, "", owner)
            main = 1
            if self.root_path and os.path.basename(
                    path).lower() in ("main.onx", "main.onyx") \
                    and os.path.normpath(
                        os.path.dirname(os.path.abspath(path))) \
                    == os.path.normpath(
                        os.path.abspath(self.root_path)):
                main = 0
            return (main, path, owner)

        ordered = sorted(owners, key=owner_order)
        diagnostics = []
        # identity -> (index, contract rank, owner)
        seen = {}
        at_least = False
        for owner in ordered:
            owner_diagnostics, owner_at_least = owners[owner]
            at_least = at_least or owner_at_least
            for cause_key, diag in owner_diagnostics:
                # One cause reported by two owners counts
                # once, by the check core's cause identity
                # (which strips the import-route decoration:
                # a helper syntax error is "syntax error: ..."
                # from its own analysis and 'syntax error in
                # module "helper" (...): ...' from its
                # importer's, and full-JSON dedup published
                # both copies on the helper; a contract keys
                # on the contract statement, so helper.f and
                # f are one contract).  Diagnostics without
                # a cause key (cycle member copies) dedup by
                # their exact published form.
                key = self._diag_identity(cause_key, diag)
                rank = 0
                if cause_key is not None and cause_key.startswith(
                        "('contract',"):
                    try:
                        parsed = ast.literal_eval(cause_key)
                    except (SyntaxError, ValueError):
                        parsed = None
                    if isinstance(parsed, tuple) \
                            and len(parsed) == 3 \
                            and parsed[0] == "contract":
                        # Identity ignores status; rank
                        # decides which status is shown.
                        key = ("contract", parsed[1])
                        rank = {"proven": 0, "unproven": 1,
                                "broken": 2}.get(parsed[2], 1)
                old = seen.get(key)
                if old is None:
                    seen[key] = (len(diagnostics), rank, owner)
                    diagnostics.append(diag)
                elif rank > old[1]:
                    diagnostics[old[0]] = diag
                    seen[key] = (old[0], rank, owner)
                elif rank == 1 and old[1] == 1 \
                        and owner == uri and old[2] != uri:
                    # The contract's own file wins the
                    # unproven display name however the files
                    # were opened, exactly as check prefers
                    # the contract's own entry.
                    diagnostics[old[0]] = diag
                    seen[key] = (old[0], rank, owner)
        if len(diagnostics) > DIAGNOSTIC_LIMIT or (
                at_least
                and len(diagnostics) == DIAGNOSTIC_LIMIT):
            # Exactly at the cap with the collection bound
            # hit also truncates: appending ONX-W8003 to a
            # full list would publish past the cap, so one
            # shown diagnostic gives way to the notice and
            # the dropped count stays a lower bound.
            by_severity = sorted(
                diagnostics, key=lambda d: d.get("severity", 1))
            shown = by_severity[:DIAGNOSTIC_LIMIT - 1]
            dropped = len(diagnostics) - len(shown)
            shown.sort(key=lambda d: (
                d["range"]["start"]["line"],
                d["range"]["start"]["character"],
                d.get("code", ""), d.get("message", "")))
            diagnostics = shown + [self._truncation_diagnostic(
                len(shown), dropped, at_least)]
        else:
            # Position order, as before the per-file cap:
            # selection priority (errors first) is only for
            # choosing what fits, not for display order.
            diagnostics = sorted(diagnostics, key=lambda d: (
                d["range"]["start"]["line"],
                d["range"]["start"]["character"],
                d.get("code", ""), d.get("message", "")))
            if at_least:
                # Collection bound hit but this file's list
                # fits: the list may still be incomplete,
                # declared here rather than silently presented
                # as whole.  An empty list is no exception:
                # when the bound was hit collecting a broken
                # helper's errors, this file's own diagnostics
                # may never have been reached, so an empty
                # list presented bare reads as "clean" when
                # the truth is "unknown past the bound" -- it
                # carries the same ONX-W8003 (shown 0).
                diagnostics = diagnostics + [
                    self._truncation_diagnostic(
                        len(diagnostics), 0, True)]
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

    @staticmethod
    def _import_names(lines):
        """Module names a line scan sees imported, in order.

        A leading BOM (the compiler excludes it from
        columns) must not hide a first-line import."""
        names = []
        for line in lines:
            if "import" not in line:
                continue
            match = re.match(
                r"\s*(?:from\s+([^\s#]+)\s+import\b"
                r"|import\s+([^\s#]+))",
                line.lstrip("\ufeff"))
            if match:
                names.append(match.group(1) or match.group(2))
        return names

    def _read_regular_text(self, path):
        """Text of a regular file, or None: never blocks on
        a FIFO (opened non-blocking, then fstat-checked),
        never reads past the compiler's source size limit,
        and decodes the way diagnostic conversion does."""
        limit = getattr(self.onyx, "SOURCE_FILE_LIMIT_BYTES",
                        16 * 1024 * 1024)
        try:
            fd = os.open(path, os.O_RDONLY
                         | getattr(os, "O_NONBLOCK", 0)
                         | getattr(os, "O_BINARY", 0))
        except (OSError, ValueError, UnicodeEncodeError):
            return None
        try:
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) \
                        or info.st_size > limit:
                    return None
                data = stream.read(limit + 1)
        except OSError:
            return None
        if len(data) > limit:
            return None
        return data.decode("utf-8", "surrogateescape")

    def _stat_snapshot_before(self, document, importer_dir,
                              entry_lines):
        """({path key: (path, stat signature)},
        {path key: sha256 of the candidate text}) taken
        before the compiler runs, for every path this
        analysis can reach: the entry, every path the
        previous analysis reached, and every import
        candidate of the entry and, transitively, of
        each candidate file's current text (the open
        winner's text, or the bytes on disk).  The text
        hashes cover a structural error, where the
        compiler raises before returning the hashes of
        what it read: a preserved-stat rewrite during
        such an analysis still compares unequal.

        Snapshotting at the end of the analysis, as this
        used to, recorded the signature of whatever the
        file had become while the compiler ran: a helper
        fixed (or broken, or created) during the check
        compared equal at the next save, so the stale
        diagnostics the check had just published from
        the old bytes survived the very save meant to
        discover the change.  A before-signature makes
        any change during the analysis a signature
        difference at save time; a reached path no
        before-scan could name (a locked package entry)
        is marked unmatchable instead of trusted."""
        snapshot = {}

        def record(path):
            key = _path_key(path)
            if key not in snapshot:
                snapshot[key] = (path,
                                 self._stat_signature(path))
            return key

        if document["path"]:
            record(document["path"])
        for path, _signature in (
                document.get("reached_stat") or {}).values():
            record(path)
        queue = [(entry_lines, importer_dir)]
        scanned_imports = set()
        visited_files = set()
        text_hashes = {}
        while queue:
            lines, scan_dir = queue.pop()
            for modname in self._import_names(lines):
                if "." in modname \
                        or (scan_dir, modname) in scanned_imports:
                    continue
                scanned_imports.add((scan_dir, modname))
                for candidate in self._module_candidate_paths(
                        modname, scan_dir):
                    key = record(candidate)
                    if key in visited_files:
                        continue
                    visited_files.add(key)
                    open_document = \
                        self._open_document_for_path(candidate)
                    if open_document is not None:
                        text = open_document["text"]
                        hashed = text
                    else:
                        text = self._read_regular_text(candidate)
                        hashed = text.replace("\r\n", "\n") \
                            .replace("\r", "\n") \
                            if text is not None else None
                    if text is not None:
                        text_hashes[key] = hashlib.sha256(
                            hashed.encode(
                                "utf-8",
                                "surrogatepass")).hexdigest()
                        queue.append((
                            split_lines(text),
                            os.path.dirname(
                                os.path.abspath(candidate))))
        return snapshot, text_hashes

    def _analyze(self, document, overrides=None):
        """({uri: [(cause key or None, LSP diagnostic)]},
        reached path keys and file identities, at_least).
        `overrides` is the
        batch's shared source-overrides map (see
        _analyze_batch); fetched here only for a direct
        caller.  The stat signature of every reached path
        is snapshotted before the compiler runs (and the
        loaded modules' hashes compared with what the
        compiler read), for the save-time comparison in
        _did_save_batch.

        No display cap runs here: the 50-diagnostic cap is
        per published file in _publish_union, so the single
        ONX-W8003 lands on the file whose diagnostics were
        dropped instead of repeating on every importer.
        Collection itself stays bounded by the check core
        (1000); at_least declares that bound was hit.

        Runs the same compiler configuration as `onx check`:
        collect mode, check mode, the declared 0.2s prover
        budget, embedded tests not run, nothing written, rustc
        never invoked.  Unproven contracts are warnings, exactly
        as in check; a broken contract is an error diagnostic.
        """
        onyx = self.onyx
        entry_path = document["path"]
        base_dir = os.path.dirname(os.path.abspath(entry_path)) \
            if entry_path else self._safe_base_dir()
        errors = []
        warnings = []
        compiler = None
        # The collect-bound flag on the structural path:
        # when construction raises (syntax, duplicate
        # definition, missing import, a second ui block,
        # NUL, doubled BOM) there is no compiler to read
        # _collect_bound_reached from, and the flag rides
        # the escaping error instead -- exactly the flag
        # onx check reads there.  Dropping it published
        # W8003 as an exact count ("49 of 1001; 952
        # dropped") for a true total of at least 1002.
        structural_collect_truncated = False
        # Semantic validation skipped behind a structural
        # escape in a ui file: declared through at_least
        # (the ONX-W8003 may-be-truncated notice), exactly
        # as check declares it in checks_skipped/summary.
        structural_semantic_skipped = False
        # (file identity, kind, line, col) -> contract key
        # for contracts this analysis proved broken, so the
        # broken error carries the contract identity and
        # _publish_union can reconcile it against another
        # owner's unproven warning for the same contract.
        broken_contract_keys = {}
        contract_status = {}
        # Reached path key -> the path as reached, so the
        # stat snapshot names the spelling the analysis
        # actually used (a retargeted symlink is then a
        # signature change, not a new key nobody compares).
        reached_paths = {}
        # Module files the compiler loaded or attempted, kept
        # for the import scan below: their imports' candidate
        # paths are reached through this entry too.
        module_paths = []
        # {module path: sha256 of the source the compiler
        # read}, for the end-of-analysis comparison and
        # for hover enrichment freshness.
        module_hashes = {}
        if entry_path:
            reached_paths[self._document_path_key(document)] \
                = entry_path
        if overrides is None:
            # A direct caller bypasses the batch entry
            # points that refresh retargeted symlinks.
            self._refresh_document_paths()
            overrides = self._open_overrides()
        entry_lines = split_lines(document["text"])
        # Before the compiler reads anything: the stat
        # signatures this analysis is judged against at
        # the next save (see _stat_snapshot_before).
        before_stat, before_hashes = \
            self._stat_snapshot_before(
                document, base_dir, entry_lines)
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
                        source_overrides=overrides)
                except onyx.OnyxError as e:
                    structural_collect_truncated = bool(
                        getattr(e, "_onyx_collect_truncated",
                                False))
                    structural_semantic_skipped = bool(
                        getattr(e, "_onyx_semantic_skipped",
                                False))
                    collected = list(getattr(
                        e, "_onyx_collected_errors", []))
                    errors = collected + [e] \
                        if all(item is not e for item in collected) \
                        else collected
                    module_paths = list(getattr(
                        e, "_onyx_attempted_files", ()))
                    for module_path in module_paths:
                        reached_paths.setdefault(
                            _path_key(module_path), module_path)
                if compiler is not None:
                    module_hashes = dict(compiler._module_files)
                    module_paths = \
                        list(compiler._module_files) \
                        + list(compiler._attempted_module_files)
                    for module_path in module_paths:
                        reached_paths.setdefault(
                            _path_key(module_path), module_path)
                    entries = onyx._check_contract_entries(
                        compiler, entry_path or document["uri"])
                    for key, status, diag in entries or []:
                        if status == "broken":
                            broken_contract_keys[
                                (key[0], key[1], key[3],
                                 key[4])] = key
                        if status == "unproven" and diag is not None:
                            # The check core's contract identity
                            # (file identity + kind + text +
                            # position), never the display name,
                            # plus the status rank: the same
                            # contract reached through an
                            # importer is helper.f and as its
                            # own entry is f, and full-JSON
                            # dedup in _publish_union published
                            # both copies -- double-counting
                            # every unproven contract (and
                            # inflating the truncation lower
                            # bound) as soon as the helper
                            # itself was opened; and a broken
                            # copy from another importer must
                            # suppress this warning, as check's
                            # worst-status-wins does.
                            diag._lsp_cause_key = repr(
                                ("contract", key, status))
                            warnings.append(diag)
                    contract_status = self._contract_status_map(
                        compiler, entry_path)
                    try:
                        compiler.validate()
                    except onyx.OnyxError as e:
                        structural_collect_truncated = \
                            structural_collect_truncated or bool(
                                getattr(
                                    e,
                                    "_onyx_collect_truncated",
                                    False))
                        structural_semantic_skipped = \
                            structural_semantic_skipped or bool(
                                getattr(
                                    e,
                                    "_onyx_semantic_skipped",
                                    False))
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
            # The structural list was replaced whole by the
            # internal-error diagnostic; its bound flag no
            # longer describes what is published.
            structural_collect_truncated = False
            structural_semantic_skipped = False
        finally:
            onyx._diag_sink = saved_sink
        document["compiler"] = compiler
        document["contract_status"] = contract_status
        document["analyzed_version"] = document["version"]
        document["analyzed_overrides"] = overrides
        # Keyed by file identity where the module has one,
        # not the loaded spelling's path key alone: hover
        # may look the file up under a hardlink name (see
        # _identity_or_path_key).
        document["analyzed_module_hashes"] = {
            _identity_or_path_key(path): digest
            for path, digest in module_hashes.items()}
        document["index"] = None
        # This whole analysis describes the current
        # identity/winner state; a later identity move
        # marks it stale again in _refresh_document_paths.
        document["reuse_stale"] = False
        document["interface_fingerprint"] = \
            self._interface_fingerprint(
                document, compiler, contract_status)

        # The cycle-enumeration bound is read BEFORE dedup,
        # exactly as in onx check: dedup may keep the
        # unmarked copy of a cycle and drop the marked one,
        # and the bound was hit either way.
        cycle_enumeration_truncated = any(
            getattr(error,
                    "_check_cycle_enumeration_truncated",
                    False)
            for error in errors)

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
        error_diags = []
        for error in unique_errors:
            diag = error.diagnostic
            error_diags.append(diag)
            # An import cycle is attributed to its canonical
            # closing import, which is some other member's
            # file whenever the opened document is a different
            # member of the cycle: opening a.onx (a -> b -> a)
            # published an empty list on a.onx and the only
            # ONX-E5002 on b.onx, which the user may not have
            # open, so the cycle looked lost.  Publish the same
            # diagnostic on the opened member's own import
            # statement too (the sibling copy stays).  The
            # copy counts toward the same 50-diagnostic cap
            # below, so the truncation count stays honest.
            # Membership is by file identity as well as path
            # key: the opened document may be a hardlink name
            # of the member the compiler loaded (opening
            # alias.onx, b imports a.onx), or the cycle may
            # reach the opened file through its hardlink name
            # (opening a.onx, b imports alias.onx) -- either
            # way the member node and the entry spell one
            # file with different path keys, and matching by
            # path key alone left the opened member empty.
            if diag.code != "ONX-E5002" or not entry_path \
                    or not diag.file:
                continue
            if _path_key(diag.file) == _path_key(entry_path) \
                    or self._open_document_for_path(
                        diag.file) is document:
                # The canonical copy already publishes on
                # this document's URI (its own spelling, or
                # a hardlink spelling whose winner this
                # document is): a member copy would duplicate
                # it there.  A loser spelling still gets its
                # copy -- the canonical copy grouped onto the
                # winner's URI, not this one's.
                continue
            cycle_imports = getattr(
                error, "_check_cycle_imports", {})
            # The entry's exact spelling first, then any
            # hardlink spelling of the same file.
            member_at = cycle_imports.get(entry_path)
            if member_at is None:
                for node, at in cycle_imports.items():
                    if _path_key(node) == _path_key(entry_path):
                        member_at = at
                        break
            if member_at is None:
                for node, at in cycle_imports.items():
                    if _same_file(node, entry_path):
                        member_at = at
                        break
            if member_at is not None:
                member = copy.copy(diag)
                member.file = entry_path
                member.line, member.col = member_at
                error_diags.append(member)
        for diag in error_diags + warnings:
            if diag.file is None:
                diag.file = entry_path
        # Cause identity for the cross-owner union dedup in
        # _publish_union, computed only now that a file-less
        # diagnostic has been attributed to the entry file:
        # the same helper failure reached as its own entry
        # and through an importer must key identically.
        for error in unique_errors:
            diag = error.diagnostic
            contract_key = None
            if diag.code in ("ONX-E3001", "ONX-E3002"):
                contract_key = broken_contract_keys.get((
                    onyx._file_identity(
                        diag.file or entry_path),
                    "ensures" if diag.code == "ONX-E3001"
                    else "requires",
                    diag.line, diag.col))
            if contract_key is not None:
                # The contract identity with its broken
                # rank, so _publish_union suppresses the
                # same contract's unproven warning from
                # another owner (check's worst status wins)
                # instead of publishing both.
                diag._lsp_cause_key = repr(
                    ("contract", contract_key, "broken"))
            else:
                diag._lsp_cause_key = repr(
                    onyx._check_dedup_key(error))
        def order(diag):
            return (diag.file or "", diag.line or 0, diag.col or 0,
                    diag.code, diag.message_en)
        # Errors before warnings for the per-file cap selection
        # in _publish_union; within each class, position order.
        # The cycle member copy counts toward that cap like any
        # other diagnostic on its file.
        shown = sorted(error_diags, key=order) \
            + sorted(warnings, key=order)
        # Collection is bounded per entry (and import-cycle
        # enumeration is bounded too): past either bound any
        # total is a lower bound and says so, exactly as
        # onx check declares it, instead of an exact count
        # it is not.  On the structural path the bound flag
        # rides the escaping error (compiler is None there),
        # so it is read from that capture too -- the same
        # flag check's envelope reads, neither invented
        # below the bound nor dropped past it.
        at_least = bool(
            compiler is not None
            and getattr(compiler, "_collect_bound_reached",
                        False)) \
            or structural_collect_truncated \
            or structural_semantic_skipped \
            or cycle_enumeration_truncated

        grouped = {document["uri"]: []}
        # One split (and at most one disk read) per source file
        # for the whole batch: converting each diagnostic used
        # to re-split the entire file, which made 49 diagnostics
        # on a 2MB file take ~17s before publishing.
        source_cache = {}
        for diag in shown:
            uri, lsp_diag = self._to_lsp_diagnostic(
                document, diag, source_cache)
            # One file open under two names (a symlink
            # spelling, two hardlink names) shows the full
            # distinct diagnostic set on EACH open URI.
            # Grouping onto the identity winner alone split
            # the set by open order: with a.onx breaking
            # helper.f's requires and alias.onx linked to
            # helper.onx, opening a, alias, helper published
            # [E3002, W8002] on alias and [W8002] alone on
            # helper -- the broken contract vanished from
            # one spelling of the very file it sits in, and
            # reversing the open order reversed which
            # spelling lost it; closing the carrier moved it
            # to the other.  The winner still decides whose
            # unsaved text is checked (the overrides map);
            # it no longer decides who may see the result.
            # The primary URI stays in the set, so a file
            # nobody opened still publishes on its own URI,
            # and the per-URI union dedupes by cause, so no
            # diagnostic counts twice on one URI.
            targets = {uri}
            if diag.file:
                identity = _file_identity(diag.file)
                if identity is not None:
                    targets.update(
                        self._documents_by_identity.get(
                            identity, ()))
            for target in targets:
                grouped.setdefault(target, []).append(
                    (getattr(diag, "_lsp_cause_key", None),
                     lsp_diag))
        # A syntax error can keep the compiler from reaching an
        # imported helper at all; a cheap line scan for import
        # statements still names it, so dependent re-checks
        # trigger when that helper changes.  (The full symbol
        # index is built lazily for hover/definition: parsing
        # the document a second time on every keystroke doubled
        # the check cost on a 10k-line file.)
        #
        # The scan registers every candidate path of every
        # import it sees, not only the file that resolved: a
        # module missing at check time resolved to nothing, so
        # no candidate was reached and opening the helper once
        # created never re-checked its importer -- the
        # missing-module diagnostic stayed published on a
        # program that now checks clean.  The same holds for
        # the second local spelling (opening it makes the
        # import ambiguous) and a local file over a stdlib
        # module (opening it shadows the stdlib).  The scan
        # also covers each module file the compiler reached,
        # so a helper missing behind a transitive import
        # (main -> a -> helper) is registered on main too:
        # `a` may not be open, so nobody else's reached set
        # would trigger main's re-check when helper opens.
        importer_dir = os.path.dirname(
            os.path.abspath(entry_path)) if entry_path else \
            self._safe_base_dir()
        scan = [(entry_lines, importer_dir)]
        scanned_keys = set()
        if entry_path:
            scanned_keys.add(self._document_path_key(document))
        for path in module_paths:
            key = _path_key(path)
            if key in scanned_keys:
                continue
            scanned_keys.add(key)
            open_document = self._open_document_for_path(path)
            if open_document is not None:
                lines = split_lines(open_document["text"])
            elif os.path.isfile(path):
                # Only a regular file is read back (an attempted
                # FIFO/directory candidate must never block the
                # scan); source_cache shares the read and the
                # split with diagnostic conversion.
                lines = self._source_for(
                    document, path, source_cache)[2]
            else:
                continue
            if lines is not None:
                scan.append((lines, os.path.dirname(
                    os.path.abspath(path))))
        seen_imports = set()
        for lines, scan_dir in scan:
            for modname in self._import_names(lines):
                if "." in modname:
                    continue
                if (scan_dir, modname) in seen_imports:
                    continue
                seen_imports.add((scan_dir, modname))
                for candidate in self._module_candidate_paths(
                        modname, scan_dir):
                    reached_paths.setdefault(
                        _path_key(candidate), candidate)
        # The reached paths carry the stat signatures
        # from before the compiler ran (see
        # _stat_snapshot_before), never signatures taken
        # now: the next save compares (see
        # _stat_dirty_uris), so a sibling that changed on
        # disk -- during this analysis, or after it,
        # expanding the import graph past what this
        # document reached, where reached-path
        # intersection with the saved document cannot see
        # it -- still re-checks this document whole.  A
        # reached path the before-scan could not name is
        # unmatchable, not trusted at its current
        # signature.
        reached_stat = {}
        for key, path in reached_paths.items():
            before = before_stat.get(key)
            reached_stat[key] = (
                path, before[1] if before is not None
                else _STAT_UNMATCHABLE)
        document["reached_stat"] = reached_stat
        # Compare every loaded or attempted module with
        # what the compiler actually read: a rewrite
        # during the analysis that preserved size and
        # mtime is invisible to the stat comparison, but
        # its hash is not the hash of the source that
        # produced these diagnostics, so that path is
        # unmatchable and the next save re-checks whole.
        # The expected hash is the compiler's own record
        # of the source it read, or -- when a structural
        # error raised before any compiler returned --
        # the before-analysis hash of the candidate text.
        # The text compared is the open winner's unsaved
        # text when the file is open (what the override
        # gave the compiler), else a fresh regular-file
        # read normalized the way the compiler's
        # read_source normalizes line endings.
        expected_hashes = {}
        for module_path in module_paths:
            key = _path_key(module_path)
            if key in before_hashes:
                expected_hashes[module_path] = \
                    before_hashes[key]
        expected_hashes.update(module_hashes)
        for module_path, digest in expected_hashes.items():
            key = _path_key(module_path)
            if key not in reached_stat:
                continue
            open_document = self._open_document_for_path(
                module_path)
            if open_document is not None:
                text = open_document["text"]
            else:
                raw = self._read_regular_text(module_path)
                text = raw.replace("\r\n", "\n") \
                    .replace("\r", "\n") \
                    if raw is not None else None
            if text is None or hashlib.sha256(
                    text.encode(
                        "utf-8", "surrogatepass")
            ).hexdigest() != digest:
                reached_stat[key] = (reached_stat[key][0],
                                     _STAT_UNMATCHABLE)
        # Reached names path keys and file identities: an
        # importer that reached a hardlink name of an open
        # helper reached neither the helper's spelling nor
        # its path key, so dependent and co-owner discovery
        # keyed on path keys alone stranded it when the
        # winner's text changed or the winner closed.  The
        # identity comes from the before-analysis signature
        # where there is one (its first two fields), else
        # from a fresh stat (a candidate created during the
        # analysis); a path that still cannot be statted
        # contributes its path key alone, the fallback.
        reached = set(reached_paths)
        for key, path in reached_paths.items():
            before = before_stat.get(key)
            signature = before[1] if before is not None \
                else None
            if signature is not None and signature[1]:
                reached.add((signature[0], signature[1]))
            else:
                identity = _file_identity(path)
                if identity is not None:
                    reached.add(identity)
        return grouped, reached, at_least

    def _interface_fingerprint(self, document, compiler,
                               contract_status):
        """Hash of everything an importer's own diagnostics
        can depend on from this document's analysis, or None
        when there is no compiler to fingerprint (syntax or
        structural failure: dependents then re-check whole).

        Function signatures as inferred (parameter names and
        types, return type, defaults, decorators), contract
        texts with their proven/unproven/broken statuses,
        struct fields, enum variants, top-level statements
        (exported variables and their values), display names,
        import edges and the exact transitive module sources.
        A body-only edit that changes none of these -- fixing
        or introducing an error inside a helper function whose
        signature stands -- cannot change an importer's own
        diagnostics; the helper's diagnostics themselves come
        from the helper's fresh shared analysis.  Anything
        this fingerprint cannot see returns None, which is
        always safe: dependents re-check whole.
        """
        if compiler is None:
            return None
        ir = self.onyx.ir
        entry_path = document["path"]

        def unparse(node):
            return ir.unparse(node) if node is not None else None

        def file_key(node):
            path = getattr(node, "_onyx_file_path", None) \
                or entry_path
            return _path_key(path) if path else ""

        try:
            functions = []
            for name in sorted(compiler.functions):
                sig = compiler.functions[name]
                node = sig.node
                args = node.args
                arg_shape = []
                if args is not None:
                    for arg in list(args.posonlyargs or []) \
                            + list(args.args or []) \
                            + list(args.kwonlyargs or []):
                        arg_shape.append(
                            (arg.arg, unparse(arg.annotation)))
                    for special in (args.vararg, args.kwarg):
                        arg_shape.append(
                            (special.arg,
                             unparse(special.annotation))
                            if special is not None else None)
                functions.append((
                    name,
                    getattr(node, "_onyx_original_name", name),
                    file_key(node),
                    type(node).__name__,
                    tuple(repr(param) for param in sig.params),
                    repr(sig.ret), bool(sig.ret_annotated),
                    tuple(arg_shape),
                    tuple(unparse(d) for d in
                          (args.defaults or []))
                    if args is not None else (),
                    tuple(unparse(d) for d in
                          (args.kw_defaults or []))
                    if args is not None else (),
                    tuple(unparse(d) for d in
                          (node.decorator_list or [])),
                    unparse(node.returns),
                ))
            structs = []
            for name in sorted(compiler.structs):
                info = compiler.structs[name]
                fields = info.get("fields") or []
                structs.append((
                    name, file_key(info.get("node")),
                    tuple(repr(field) for field in fields)))
            enums = []
            for name in sorted(compiler.enums):
                info = compiler.enums[name]
                enums.append((
                    name, file_key(info.get("node")),
                    tuple(repr(variant) for variant
                          in info.get("variants") or ())))
            ui = getattr(compiler, "ui", None)
            ui_shape = None
            if ui is not None:
                ui_shape = (
                    tuple(sorted(ui.get("states", {}))),
                    tuple(sorted(ui.get("actions", {}))),
                    tuple(sorted(
                        name for name, _action
                        in ui.get("extra_actions", []))),
                )
            components = (
                tuple(functions), tuple(structs), tuple(enums),
                tuple(unparse(stmt)
                      for stmt in compiler.top_stmts),
                tuple(sorted(
                    (repr(key), status)
                    for key, status in contract_status.items())),
                tuple(sorted(compiler.imported_names)),
                tuple(sorted(compiler.display_names.items())),
                tuple(sorted(
                    (_path_key(path), digest)
                    for path, digest
                    in compiler._module_files.items())),
                repr(sorted(
                    (repr(key), repr(value))
                    for key, value in
                    getattr(compiler, "_import_edges",
                            {}).items())),
                ui_shape,
            )
            return hashlib.sha256(
                repr(components).encode(
                    "utf-8", "surrogatepass")).hexdigest()
        except Exception:  # noqa: BLE001 - no fingerprint, recheck
            return None

    def _contract_status_map(self, compiler, entry_path):
        """{(identity-or-path key, kind, text, line): status}
        for hover.  The file key is the identity where the
        file has one, not the loaded spelling's path key
        alone, so a status produced through one hardlink
        name is found from the other (see
        _identity_or_path_key).

        Read from the verifier the same way check reads it;
        stdlib contracts are skipped there and here.
        """
        result = {}
        verifier_obj = getattr(compiler, "contract_verifier", None)
        if verifier_obj is None:
            return result
        # One stat per distinct file, not per contract.
        file_keys = {}
        for name in verifier_obj.functions:
            for index, (kind, stmt, _cond, text) in enumerate(
                    verifier_obj.contracts_of(name)):
                stmt_file = getattr(stmt, "_onyx_file_path", None)
                if self.onyx._is_stdlib_path(stmt_file):
                    continue
                status, _reason = verifier_obj.statuses.get(
                    (name, index), ("unproven", "not analyzed"))
                path = stmt_file or entry_path
                if path not in file_keys:
                    file_keys[path] = \
                        _identity_or_path_key(path)
                result[(file_keys[path], kind,
                        text, stmt.lineno)] = status
        return result

    def _source_for(self, document, path, cache):
        """(text, is_open_text, plain_lines, diag_lines,
        unit_cache, digest) for a diagnostic file, cached per
        analysis batch in `cache` so a file is read and split
        once however many diagnostics (and related entries)
        point into it.  unit_cache carries _range_for's
        per-line encoding-unit checkpoints for the same batch;
        digest identifies the exact text for the shared
        converted-diagnostic cache."""
        if path is None or (document["path"] and _path_key(path)
                            == self._document_path_key(document)):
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
            source = (None, False, None, None, {}, None)
        else:
            diag_lines = self.onyx.diagnostics._split_lines(text)
            source = (text, is_open,
                      [line_text for line_text, _term in diag_lines],
                      diag_lines, {},
                      hashlib.sha256(text.encode(
                          "utf-8", "surrogatepass")).hexdigest())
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
            unit_cache, _digest = source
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
                            == self._document_path_key(document)):
            uri = document["uri"]
        else:
            open_document = self._open_document_for_path(path)
            uri = open_document["uri"] if open_document \
                else path_to_uri(path)
        source = self._source_for(document, path, source_cache)
        related_entries = []
        for entry in diag.related or []:
            r_line, r_col, label_en, label_ar = entry[:4]
            r_file = entry[4] if len(entry) > 4 else path
            if r_file is None or (document["path"]
                                  and _path_key(r_file)
                                  == self._document_path_key(document)):
                r_uri = document["uri"]
            else:
                r_open = self._open_document_for_path(r_file)
                r_uri = r_open["uri"] if r_open \
                    else path_to_uri(r_file)
            r_source = self._source_for(document, r_file,
                                        source_cache)
            related_entries.append(
                (r_uri, r_source, r_line, r_col,
                 label_en, label_ar))
        # Shared conversion cache: the same helper diagnostic
        # reached through every importer converts once.  The
        # key carries the diagnostic's full identity and the
        # digest of every source text it ranges into (plus
        # open/BOM status and the negotiated encoding), so a
        # hit is exact, never a stale range.
        cache_key = (
            uri, self.encoding, diag.code, diag.severity,
            diag.line, diag.col, diag.message_en, diag.message_ar,
            diag.fix_en, diag.fix_ar,
            repr(sorted((diag.data or {}).items())),
            source[5], source[1],
            tuple((r_uri, r_source[5], r_source[1], r_line,
                   r_col, label_en, label_ar)
                  for r_uri, r_source, r_line, r_col,
                  label_en, label_ar in related_entries),
        )
        cached = self._diag_conversion_cache.get(cache_key)
        if cached is not None:
            return uri, copy.deepcopy(cached)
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
        if diag.data:
            # The structured data is part of the declared
            # diagnostic contract (a name/detail where the
            # registry declares one): `onx check --format json`
            # carries it, and dropping it here left LSP clients
            # with only the human message.
            result["data"] = dict(diag.data)
        related = []
        for r_uri, r_source, r_line, r_col, label_en, label_ar \
                in related_entries:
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
        if len(self._diag_conversion_cache) >= 8192:
            # Bounded: dropping the whole cache only costs
            # reconversion, never correctness.
            self._diag_conversion_cache.clear()
        self._diag_conversion_cache[cache_key] = \
            copy.deepcopy(result)
        return uri, result

    # -- symbol index ----------------------------------------------------

    def _module_candidate_paths(self, modname, importer_dir):
        """Every path `import modname` from `importer_dir`
        could resolve to, in resolution order: the local
        .onx and .onyx spellings next to the importer, then
        the standard library.  Analysis registers all of them
        as reached (see _analyze): opening any one can change
        what the import means -- a missing module appearing, a
        second spelling making it ambiguous, a local file
        shadowing the stdlib -- so the importer must re-check
        when any candidate opens, changes or closes, not only
        the file that happened to resolve last time."""
        candidates = []
        if importer_dir:
            candidates.append(os.path.join(importer_dir,
                                           modname + ".onx"))
            candidates.append(os.path.join(importer_dir,
                                           modname + ".onyx"))
        candidates.append(os.path.join(
            os.path.dirname(os.path.abspath(self.onyx.__file__)),
            "stdlib", modname + ".onx"))
        return candidates

    def _resolve_module_path(self, modname, importer_dir):
        """The module file the compiler would load, or None.

        Local .onx/.onyx next to the importer first (an open
        document counts even before it exists on disk), then the
        standard library.  Both local spellings present is the
        compiler's ambiguous-import error; the index resolves
        neither rather than guessing.
        """
        candidates = self._module_candidate_paths(
            modname, importer_dir)
        stdlib = candidates[-1]
        local = candidates[:-1]
        present = [p for p in local
                   if os.path.isfile(p)
                   or self._open_document_for_path(p) is not None]
        if len(present) > 1:
            return None
        if present:
            # Preserve the importer's spelling (a Windows
            # 8.3 short temp dir stays short): realpath
            # expanded RUNNER~1 to runneradmin, so the
            # definition URI never equalled the client's
            # URI for the same file (run 68).  Identity
            # comparisons go through _path_key, which
            # realpaths separately.
            return present[0]
        if os.path.isfile(stdlib):
            return stdlib
        return None

    def _salvage_parse(self, source):
        """Best-effort tree for a source with syntax errors.

        The error line is replaced by `pass` at its own indent
        (line count and every other position preserved) and
        parsing retried, bounded: hover/definition then know
        the definitions and scopes around the error instead of
        resolving by bare name.  The original parse error is
        kept on the record, and _fallback_bound covers the
        bindings a replaced line may have carried.  None when
        no salvage parses.
        """
        ir = self.onyx.ir
        lines = source.split("\n")
        attempts = 16 if len(source) < 50000 else 4
        for _attempt in range(attempts):
            try:
                tree, _tests = ir.parse_module("\n".join(lines))
                return tree
            except ir.FrontendSyntaxError as e:
                if not 1 <= e.line <= len(lines):
                    return None
                raw = lines[e.line - 1]
                indent = raw[:len(raw) - len(raw.lstrip())]
                replacement = indent + "pass"
                lines[e.line - 1] = "" if raw == replacement \
                    else replacement
            except Exception:  # noqa: BLE001
                return None
        try:
            tree, _tests = ir.parse_module("\n".join(lines))
            return tree
        except Exception:  # noqa: BLE001
            return None

    def _partial_tokens(self, source):
        """(tokens, lexed_to_the_end) for `source`; never
        raises.

        The frontend Lexer rejects a raw NUL in its
        constructor, before tokenize() -- constructing it
        outside the try used to escape hover/definition as a
        -32603 protocol error for any document containing a
        raw NUL, even on a genuine call far from it.  A NUL
        is blanked to a space first (same length, so every
        line/column is preserved): the NUL itself is already
        a published ONX-E0004 diagnostic, and the names
        around it keep resolving like any other broken file.
        """
        lexer = None
        try:
            lexer = self.onyx.ir.Lexer(
                source.replace("\x00", " "))
            return lexer.tokenize(), True
        except Exception:  # noqa: BLE001 - partial tokens scan
            return (list(lexer.tokens)
                    if lexer is not None else []), False

    def _fallback_bound(self, source):
        """Binding names by token scan, for a broken entry.

        When the entry does not parse, the tree scopes are
        salvaged at best and a replaced line can lose the very
        parameter that shadows a module: `def f(helper: int)`
        with a syntax error later used to hover helper.inc as
        the module.  This scan collects the names bound
        anywhere in the file (parameters, lambda parameters,
        match/for/comprehension targets, with/except aliases,
        assignment and annotation targets, enum variants);
        _resolve treats them as bound everywhere in the broken
        file.  That can answer null for a genuine reference in
        another scope of a file that does not compile -- the
        accepted loss, never an invented location.
        """
        ir = self.onyx.ir
        tokens, _complete = self._partial_tokens(source)
        bound = set()
        # Significant tokens with statement markers kept, so
        # line-start assignment targets are visible.
        toks = [t for t in tokens if t.kind != "END"]

        def value(index):
            if 0 <= index < len(toks):
                token = toks[index]
                return token.value if token.kind in (
                    "NAME", "OP") else token.kind
            return None

        def params_bound(start, end_op):
            """Parameter names from token index start (just
            after '(' or 'lambda') to the matching end_op."""
            depth = 0
            segment_start = True
            index = start
            while index < len(toks):
                token = toks[index]
                val = value(index)
                if depth == 0 and val == end_op:
                    return index
                if val in ("(", "[", "{"):
                    depth += 1
                    segment_start = False
                elif val in (")", "]", "}"):
                    if depth == 0:
                        return index
                    depth -= 1
                    segment_start = False
                elif depth == 0 and val == ",":
                    segment_start = True
                elif depth == 0 and segment_start \
                        and token.kind == "NAME":
                    if val == "mut":
                        pass    # the parameter name follows
                    else:
                        bound.add(val)
                        segment_start = False
                elif depth == 0 and val in ("*", "**"):
                    segment_start = True
                elif depth == 0:
                    segment_start = False
                index += 1
            return index

        index = 0
        while index < len(toks):
            token = toks[index]
            val = value(index)
            if token.kind == "NAME" and val == "def":
                # def NAME ( params ): NAME itself is a
                # definition, not a binding shadow.
                probe = index + 1
                if probe < len(toks) \
                        and toks[probe].kind == "NAME":
                    probe += 1
                if value(probe) == "(":
                    index = params_bound(probe + 1, ")")
                    continue
            elif token.kind == "NAME" and val == "lambda":
                index = params_bound(index + 1, ":")
                continue
            elif token.kind == "NAME" and val == "for":
                probe = index + 1
                depth = 0
                while probe < len(toks):
                    pval = value(probe)
                    if depth == 0 and pval == "in":
                        break
                    if pval in ("(", "[", "{"):
                        depth += 1
                    elif pval in (")", "]", "}"):
                        depth -= 1
                    elif toks[probe].kind == "NAME":
                        bound.add(pval)
                    probe += 1
                index = probe
                continue
            elif token.kind == "NAME" and val == "case":
                probe = index + 1
                depth = 0
                segment_start = True
                while probe < len(toks):
                    pval = value(probe)
                    if depth == 0 and pval == ":":
                        break
                    if pval in ("(", "[", "{"):
                        # ok(v) / err(e): the inner name binds.
                        if depth == 0 and probe + 1 < len(toks) \
                                and toks[probe + 1].kind == "NAME" \
                                and value(probe - 1) in (
                                    "ok", "err"):
                            bound.add(value(probe + 1))
                        depth += 1
                        segment_start = False
                    elif pval in (")", "]", "}"):
                        depth -= 1
                        segment_start = False
                    elif depth == 0 and pval == "|":
                        segment_start = True
                    elif depth == 0 and segment_start \
                            and toks[probe].kind == "NAME" \
                            and value(probe + 1) != ".":
                        bound.add(pval)
                        segment_start = False
                    elif depth == 0:
                        segment_start = False
                    probe += 1
                index = probe
                continue
            elif token.kind == "NAME" and val == "as":
                # with/except alias binds; import/from alias is
                # a module name and must keep resolving.
                probe = index - 1
                line_start = None
                while probe >= 0 and toks[probe].kind not in (
                        "NEWLINE", "INDENT", "DEDENT"):
                    if toks[probe].kind == "NAME":
                        line_start = value(probe)
                    probe -= 1
                if line_start not in ("import", "from") \
                        and index + 1 < len(toks) \
                        and toks[index + 1].kind == "NAME":
                    bound.add(value(index + 1))
            elif val == ":=" and index > 0 \
                    and toks[index - 1].kind == "NAME":
                bound.add(value(index - 1))
            elif token.kind == "NAME" and (
                    index == 0 or toks[index - 1].kind in (
                        "NEWLINE", "INDENT", "DEDENT")
                    or value(index - 1) in (";", ":")):
                # Assignment / annotation target(s) at a
                # statement start: NAME (, NAME)* (=|+=|...|:)
                names = [val]
                probe = index + 1
                while value(probe) == "," \
                        and probe + 1 < len(toks) \
                        and toks[probe + 1].kind == "NAME":
                    names.append(value(probe + 1))
                    probe += 2
                if value(probe) in ("=", "+=", "-=", "*=", "/=",
                                    "//=", "%=", ":"):
                    bound.update(names)
            index += 1
        # Enum variant lines (single name under an enum header).
        enum_indent = None
        for raw in split_lines(source):
            stripped = raw.strip()
            indent = len(raw) - len(raw.lstrip())
            if re.match(r"enum\s+", stripped):
                enum_indent = indent
                continue
            if enum_indent is not None:
                if stripped and indent <= enum_indent:
                    enum_indent = None
                elif stripped and not stripped.startswith("#"):
                    end = ir.scan_name(stripped, 0)
                    if end and not stripped[end:].strip():
                        bound.add(unicodedata.normalize(
                            "NFKC", stripped[:end]))
        return bound

    def _build_index(self, document):
        """{'entry': record, 'records': [record, ...],
        'open_texts': {uri: (text, path key)}} for a doc.
        open_texts snapshots every open document whose
        text this index was built from, so _index_for can
        tell when one of them moved -- a superseded
        didChange applied but not analyzed invalidates
        no dependent's index, and hover between the two
        queued versions answered from the previous
        version's helper text."""
        onyx = self.onyx
        ir = onyx.ir
        records = []
        by_key = {}
        open_texts = {}

        def make_record(path, uri, text, from_open_document=False):
            record = ModuleRecord(path, uri, text,
                                  from_open_document)
            records.append(record)
            if path:
                by_key[_path_key(path)] = record
            # Parse for definitions/imports, keeping the ui
            # spec: action bodies are real code with original
            # line/column, so hover/definition inside an action
            # resolve like anywhere else.  A syntax error does
            # not leave the record empty either: a salvaged
            # parse (error lines replaced by pass, positions
            # preserved) still knows the definitions and scopes
            # around the error, and a token scan of binding
            # names (fallback_bound) keeps a shadowed name in
            # the broken file answering null instead of jumping
            # to the unrelated definition it shadows.  Imports
            # are still scanned by line when no tree survives,
            # so dependent tracking and module words survive.
            source = text
            try:
                source, record.ui = onyx.extract_ui(
                    text, collect_errors=True)
            except Exception as e:  # noqa: BLE001
                record.parse_error = e
            tree = None
            try:
                tree, _tests = ir.parse_module(source)
            except Exception as e:  # noqa: BLE001
                if record.parse_error is None:
                    record.parse_error = e
                tree = self._salvage_parse(source)
                record.fallback_bound = \
                    self._fallback_bound(source)
            record.tree = tree
            if tree is None:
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
            if from_open_document:
                # Recorded even on a by_key hit: the same
                # file reached first as the entry can be
                # reached again as the open winner of a
                # second spelling, and either text moving
                # must rebuild this index.
                open_texts[uri] = (
                    text, _path_key(path) if path else "")
            if path and _path_key(path) in by_key:
                return by_key[_path_key(path)]
            record = make_record(path, uri, text,
                                 from_open_document)
            if depth > 64:
                return record
            importer_dir = os.path.dirname(os.path.abspath(path)) \
                if path else self._safe_base_dir()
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
            entry.context = self._build_context(
                entry.tree, entry.ui, entry.lines)
        return {"entry": entry, "records": records,
                "open_texts": open_texts}

    def _index_for(self, document):
        """The document's symbol index, rebuilt when any
        open text it was built from has moved.

        Judging freshness by the entry's analyzed version
        alone missed the helper: a queued didChange
        superseded by a newer queued version is applied
        but not analyzed, so no dependent batch ran to
        invalidate the importer's index, and a hover or
        definition between the two versions resolved
        against the helper's previous text -- old
        signature, old doc comment, old definition line.
        The snapshot compares the exact text objects (and
        path keys, for a retargeted symlink) the index
        was built from; a closed document rebuilds too."""
        index = document.get("index")
        if index is not None:
            snapshot = index.get("open_texts") or {}
            if snapshot and all(
                    (current := self.documents.get(uri))
                    is not None
                    and current["text"] is text
                    and self._document_path_key(current) == key
                    for uri, (text, key) in snapshot.items()):
                return index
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

    def _walrus_targets(self, ir, node, bound):
        """Walrus (:=) targets in `node` that bind in the scope
        containing `node`.

        A walrus inside a comprehension binds in the containing
        scope, not the comprehension's own (PEP 572 semantics,
        which the compiler follows): `[(inc := i) for i in xs]`
        makes inc a local of the enclosing function/module, so
        a later inc(...) is that local, never the top-level
        definition it shadows.  Skipping comprehensions whole
        in _collect_bound missed exactly that shadow.  A walrus
        in a nested lambda/function body binds there instead;
        one in its defaults/decorators/annotations is evaluated
        in the containing scope and binds here.
        """
        stack = [node]
        while stack:
            current = stack.pop()
            if isinstance(current, ir.NamedExpr):
                if isinstance(current.target, ir.Name):
                    bound.add(current.target.id)
                stack.append(current.value)
                continue
            if isinstance(current, ir.Lambda):
                args = current.args
                if args is not None:
                    stack.extend(args.defaults or [])
                    stack.extend(d for d in
                                 (args.kw_defaults or [])
                                 if d is not None)
                continue
            if isinstance(current, (ir.FunctionDef,
                                    ir.AsyncFunctionDef)):
                stack.extend(current.decorator_list or [])
                if current.returns is not None:
                    stack.append(current.returns)
                args = current.args
                if args is not None:
                    stack.extend(args.defaults or [])
                    stack.extend(d for d in
                                 (args.kw_defaults or [])
                                 if d is not None)
                    for arg in list(args.posonlyargs or []) \
                            + list(args.args or []) \
                            + list(args.kwonlyargs or []) \
                            + [a for a in (args.vararg, args.kwarg)
                               if a is not None]:
                        if arg.annotation is not None:
                            stack.append(arg.annotation)
                continue
            if isinstance(current, ir.ClassDef):
                stack.extend(current.decorator_list or [])
                stack.extend(current.bases or [])
                stack.extend(current.keywords or [])
                continue
            if isinstance(current, (ir.StructDef, ir.EnumDef)):
                continue
            stack.extend(ir.iter_child_nodes(current))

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
                # Walrus targets in its defaults/decorators/
                # annotations still bind here.
                if add_def_names:
                    bound.add(node.name)
                self._walrus_targets(ir, node, bound)
                continue
            if isinstance(node, (ir.Lambda, ir.ListComp,
                                 ir.SetComp, ir.DictComp,
                                 ir.GeneratorExp)):
                # Own scope: comprehension targets and lambda
                # parameters do not leak out -- but a walrus
                # inside a comprehension binds in this
                # containing scope, and one in a lambda default
                # is evaluated here.
                self._walrus_targets(ir, node, bound)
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

    def _build_context(self, tree, ui=None, lines=None):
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
            # (start_line, start_col, end_line, end_col, bound
            # set, scope kind, excluded span or None); the end
            # is exclusive, so a name after a
            # lambda/comprehension on the same line is outside
            # its scope again.  The excluded span is a
            # comprehension's first iterable, which is
            # evaluated in the enclosing scope: its target
            # does not shadow names there, though it shadows
            # the element expression written before it.
            "scopes": [],
            # (start_line, start_col, end_line) of struct field
            # annotations: an annotation is evaluated in the
            # module scope, not the field scope, so a field
            # named helper does not shadow the module in
            # `item: helper.Item` on the next line.
            "struct_annotations": [],
            # Match pattern binding occurrences (case inc:,
            # case ok(inc):): declarations, never references
            # to a definition or module sharing the spelling.
            "pattern_bindings": set(),
            # ui action declarations and on_click references:
            # (line, col) -> (name, decl_line, decl_col).
            "ui_action_decls": {},
            "ui_action_refs": {},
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
            return max((child.lineno for child in ir.walk(node)
                        if not isinstance(child, ir._Op)),
                       default=node.lineno)

        def span_len(node):
            if isinstance(node, ir.Name):
                return len(node.id)
            if isinstance(node, ir.Attribute):
                return 1 + len(node.attr)
            if isinstance(node, ir.keyword):
                return len(node.arg or "")
            if isinstance(node, ir.arg):
                return len(node.arg)
            if isinstance(node, ir.alias):
                return len(node.name)
            return 1

        def min_pos(node):
            """First (line, col) any descendant starts at.

            A compound node's own col_offset points at its
            operator, not its first name (lambda inc: inc + 1
            reports the +, lambda inc: (inc + 1) the operator
            after the parenthesis), so a lambda scope starting
            at body.col_offset let the body's first name escape
            the parameter's shadow and hover the unrelated
            top-level definition.  The earliest descendant
            position is where the body actually starts; lambda
            defaults sit before it and keep resolving outward.
            """
            return min(
                ((child.lineno, child.col_offset)
                 for child in ir.walk(node)
                 if not isinstance(child, ir._Op)),
                default=(node.lineno, node.col_offset))

        def max_pos(node):
            """Exclusive end (line, col) of a node's span."""
            return max(
                ((child.lineno,
                  child.col_offset + span_len(child))
                 for child in ir.walk(node)
                 if not isinstance(child, ir._Op)),
                default=(node.lineno, node.col_offset + 1))

        def walrus_names(node):
            # Walrus targets binding in the scope that owns
            # `node` (a lambda body or a comprehension): one
            # inside a nested comprehension binds in that
            # owning scope, so it shadows there too; the old
            # scan skipped comprehensions whole and missed it.
            # Comprehension targets themselves are not walrus
            # targets and do not leak into the owning scope.
            names = set()
            self._walrus_targets(ir, node, names)
            return names

        def pattern_bindings(pattern):
            """[(name, node)] a match pattern binds."""
            if isinstance(pattern, ir.Tuple):
                out = []
                for part in pattern.elts or []:
                    out.extend(pattern_bindings(part))
                return out
            if isinstance(pattern, ir.Name) and pattern.id != "_":
                return [(pattern.id, pattern)]
            if isinstance(pattern, ir.Call) and pattern.args \
                    and isinstance(pattern.args[0], ir.Name) \
                    and pattern.args[0].id != "_":
                return [(pattern.args[0].id, pattern.args[0])]
            return []

        # ui actions: bodies are walked like function bodies
        # (their nodes carry original line/column), with the
        # state names bound in the action scope.  Element
        # expressions are not walked: a name in an f-string
        # field or a text state reference stays null, as
        # declared.  on_click=<action> and the action
        # declaration itself resolve to the action.
        action_roots = []
        if ui:
            states = set(ui.get("states", {}))
            first_decl = {}

            def decl_col(line, name):
                if not lines or not 1 <= line <= len(lines):
                    return 0
                text = lines[line - 1]
                bom = 1 if line == 1 \
                    and text.startswith("\ufeff") else 0
                cursor = bom
                seen_action = False
                while cursor < len(text):
                    end = ir.scan_name(text, cursor)
                    if end > cursor:
                        raw = text[cursor:end]
                        if seen_action and unicodedata.normalize(
                                "NFKC", raw) == name:
                            return cursor - bom
                        if unicodedata.normalize(
                                "NFKC", raw) == "action":
                            seen_action = True
                        cursor = end
                    else:
                        cursor += 1
                return 0

            actions = list(ui.get("actions", {}).items()) \
                + list(ui.get("extra_actions", []))
            for name, action in actions:
                line = action.get("line") or 1
                col = decl_col(line, name)
                context["ui_action_decls"][(line, col)] = (
                    name, line, col)
                first_decl.setdefault(name, (line, col))
                stmts = action.get("stmts") or []
                action_roots.extend(stmts)
                if stmts:
                    bound = set(states)
                    self._collect_bound(
                        ir, stmts, bound, add_def_names=True,
                        add_imports=True)
                    start = min_pos(stmts[0])
                    end = max(max_pos(stmt) for stmt in stmts)
                    context["scopes"].append(
                        (start[0], start[1], end[0], end[1],
                         bound, "ui_action", None))

            def visit_elements(elements):
                for element in elements or []:
                    if element.get("kind") == "button":
                        name = element.get("props", {}).get(
                            "on_click")
                        positions = element.get(
                            "prop_positions", {})
                        if name in first_decl \
                                and "on_click" in positions:
                            _key_col, value_col, _raw = \
                                positions["on_click"]
                            decl_line, decl_at = first_decl[name]
                            context["ui_action_refs"][(
                                element["line"],
                                value_col - 1)] = (
                                name, decl_line, decl_at)
                    visit_elements(element.get("children"))

            visit_elements(ui.get("elements"))

        # Iterative walk with parents (deep trees must not crash).
        stack = [(tree, None, None)]
        stack.extend((stmt, None, None) for stmt in action_roots)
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
                    start = min_pos(node.body[0])
                    context["scopes"].append(
                        (start[0], start[1],
                         *max_pos(node), bound, "function", None))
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
                    start = min_pos(node.body[0])
                    context["scopes"].append(
                        (start[0], start[1],
                         *max_pos(node), bound, "struct", None))
            elif isinstance(node, ir.EnumDef):
                context["defs"].setdefault(node.lineno, []).append(
                    ("enum", node.name, node))
                bound = {stmt.value.id for stmt in node.body
                         if isinstance(stmt, ir.Expr)
                         and isinstance(stmt.value, ir.Name)}
                if node.body:
                    start = min_pos(node.body[0])
                    context["scopes"].append(
                        (start[0], start[1],
                         *max_pos(node), bound, "enum", None))
            elif isinstance(node, ir.Lambda):
                bound = param_names(node.args) \
                    | walrus_names(node.body)
                start = min_pos(node.body)
                end = max_pos(node.body)
                context["scopes"].append(
                    (start[0], start[1], end[0], end[1], bound,
                     "lambda", None))
            elif isinstance(node, (ir.ListComp, ir.SetComp,
                                   ir.DictComp, ir.GeneratorExp)):
                bound = walrus_names(node)
                for generator in node.generators or []:
                    self._collect_bound(ir, [generator.target],
                                        bound, add_def_names=False,
                                        add_imports=False)
                end = max_pos(node)
                # The first iterable is evaluated in the
                # enclosing scope, before the target binds:
                # [inc for inc in inc()] hovers the iterable's
                # inc as the definition and the element's inc
                # as the target.  The scope span alone cannot
                # say that (the element is written before the
                # iterable), so the first iterable's span is
                # excluded from this scope's shadowing; later
                # iterables and conditions stay shadowed, and
                # an outer scope's binding still applies inside
                # the exclusion (a nested comprehension's first
                # iterable sees the outer target).
                excluded = None
                generators = node.generators or []
                if generators:
                    first_iter = generators[0].iter
                    iter_start = min_pos(first_iter)
                    iter_end = max_pos(first_iter)
                    excluded = (iter_start[0], iter_start[1],
                                iter_end[0], iter_end[1])
                context["scopes"].append(
                    (node.lineno, node.col_offset,
                     end[0], end[1], bound, "comprehension",
                     excluded))
            elif isinstance(node, ir.MatchCase):
                bindings = pattern_bindings(node.pattern)
                for _name, binding_node in bindings:
                    context["pattern_bindings"].add(
                        (binding_node.lineno,
                         binding_node.col_offset))
                if bindings and node.body:
                    start = min_pos(node.body[0])
                    context["scopes"].append(
                        (start[0], start[1], *max_pos(node),
                         {name for name, _n in bindings},
                         "match", None))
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
        for start_line, start_col, end_line, end_col, names, \
                kind, excluded in context["scopes"]:
            if skip_struct and kind == "struct":
                continue
            if not (start_line, start_col) <= (line, col) \
                    < (end_line, end_col):
                continue
            if excluded is not None and (
                    excluded[0], excluded[1]) <= (line, col) \
                    < (excluded[2], excluded[3]):
                # A comprehension's first iterable: evaluated
                # in the enclosing scope, so this scope's
                # target does not shadow there.
                continue
            bound |= names
        return bound

    def _in_struct_annotation(self, context, line, col):
        return any((line, col) >= (start_line, start_col)
                   and line <= end_line
                   for start_line, start_col, end_line
                   in context["struct_annotations"])

    # -- word at cursor ----------------------------------------------------

    def _document_tokens(self, document):
        """(lines, tokens, tokens_by_line) for a document,
        cached on the document keyed by its exact text object:
        hover/definition used to re-lex (and re-split) the
        whole document on every request, so hover on a large
        file paid a full lex per cursor move.  The cache holds
        a reference to the text it was built from and is
        replaced wholesale when the text object changes, so it
        can never answer for a superseded version.  Tokens are
        indexed by line, so finding the word at the cursor
        does not scan every token in the file either."""
        cache = document.get("token_cache")
        if cache is not None and cache[0] is document["text"]:
            return cache[1], cache[2], cache[3]
        onyx = self.onyx
        text = document["text"]
        lines = split_lines(text)
        # _partial_tokens blanks a raw NUL (the Lexer rejects
        # it in its constructor, which used to escape here as
        # a -32603 protocol error) and never raises.
        tokens, complete = self._partial_tokens(text)
        if not complete:
            # If the original does not lex to the end (a ui
            # line the lexer rejects), merge the ui-extracted
            # source's tokens, so code outside the ui block
            # keeps answering.
            try:
                extracted, _ui = onyx.extract_ui(
                    text, collect_errors=True)
            except Exception:  # noqa: BLE001
                extracted = None
            if extracted is not None:
                seen = {(t.kind, t.line, t.col, t.value)
                        for t in tokens}
                extra, _done = self._partial_tokens(extracted)
                tokens.extend(
                    t for t in extra
                    if (t.kind, t.line, t.col, t.value)
                    not in seen)
                tokens.sort(key=lambda t: (t.line, t.col))
        by_line = {}
        for index, token in enumerate(tokens):
            if token.kind == "NAME":
                by_line.setdefault(token.line, []).append(
                    (index, token))
        document["token_cache"] = (text, lines, tokens, by_line)
        return lines, tokens, by_line

    def _word_at(self, document, position):
        """(word, range, previous_words, occurrence) at a position.

        The name token comes from the frontend lexer over the
        original source, so a name inside a string or comment
        is not a word here and a call inside a ui action body
        is one (lexing the ui-extracted source blanked the
        whole ui block, so hover/definition inside an action
        answered null for a plain function call).
        `previous_words` is the dotted chain before it
        (['helper'] for helper.inc, ['helper', 'Color'] for
        helper.Color.red), from adjacent lexer tokens.
        `occurrence` carries the compiler line/column of the
        token and its significant neighbour tokens, so _resolve
        can judge the syntactic context of this occurrence.
        Lines and tokens come from the per-document cache
        (_document_tokens), not a fresh lex per request.
        """
        ir = self.onyx.ir
        lines, tokens, by_line = self._document_tokens(document)
        scalar = position_to_scalar(lines, position, self.encoding)
        if scalar is None:
            return None
        line_index, scalar_index = scalar
        # Compiler columns exclude a leading BOM.
        if line_index == 0 and lines[0].startswith("\ufeff"):
            if scalar_index == 0:
                return None
            scalar_index -= 1
        extracted_lines = lines
        for index, token in by_line.get(line_index + 1, ()):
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
        ui_action = context["ui_action_decls"].get((line, col)) \
            or context["ui_action_refs"].get((line, col))
        if ui_action is not None and ui_action[0] == word:
            # action increment: / on_click=increment resolves
            # to that action declaration, never to a function
            # that happens to share the spelling.
            name, decl_line, decl_col = ui_action
            return ("decided",
                    ("ui_action", entry, name, decl_line, decl_col))
        if (line, col) in context["pattern_bindings"]:
            # case inc: / case ok(inc): binds a match variable;
            # it is a declaration, not the definition/module
            # of the same spelling.
            return ("decided", None)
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
        # ui element text or another non-reference position.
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
        if entry.parse_error is not None:
            # Broken entry: salvaged scopes may have lost the
            # binding that shadows this name (its line was the
            # syntax error), so every token-scanned binding
            # name counts as bound.  A genuine reference in
            # another scope of a file that does not compile
            # answering null is the accepted loss.
            bound |= entry.fallback_bound
        if previous:
            if previous[0] in bound:
                # The chain base is a local/parameter/module
                # variable shadowing the module or enum.
                return None
            if (occurrence["next"] == "="
                    and occurrence["chain_prev"] != ":") \
                    or (occurrence["next"] == ":"
                        and occurrence["chain_prev"]
                        not in ("[", "{", ",", "case")) \
                    or occurrence["chain_prev"] == "del":
                # Attribute store / annotated store / delete:
                # not a reference to the definition.  (After an
                # annotation colon, `x: helper.Item = ...`, the
                # attribute is the type reference, not a store;
                # in `case Color.red:` the colon ends the
                # pattern, and the variant is a reference.)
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
            if word in bound and occurrence["prev"] not in (
                    "def", "struct", "enum", "class",
                    "import", "from", "as", ","):
                # A binding name (parameter, match/for target,
                # local) in a file with no tree at all: null,
                # never the shadowed definition/module.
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
        # A retargeted symlink moves an open document to
        # a different file; resolve against where the
        # spellings point now, not at didOpen.
        self._refresh_document_paths()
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
            "contents": {"kind": "markdown",
                         "value": self._cap_hover_text(text)},
            "range": word_range,
        })

    def _definition(self, request_id, params):
        document, position = self._position_params(
            request_id, params, "textDocument/definition")
        if document is None:
            return
        self._refresh_document_paths()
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
        if resolved[0] == "ui_action":
            _kind, record, name, decl_line, decl_col = resolved
            self.send_result(request_id, {
                "uri": record.uri,
                "range": self._name_range(
                    record, decl_line, decl_col + 1, name),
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

    def _enrichment_fresh(self, document, symbol):
        """True when the last analysis's enrichment
        (inferred types, contract statuses) describes
        the symbol record's current text.

        The index rebuilds from current open texts, so
        hover between two superseded queued versions
        sees the newer helper text -- but the importer's
        compiler and contract statuses still describe
        the version before the queue, and lending them
        to the new text showed the old inferred return
        type and a proven status the new body may have
        broken.  Freshness is the hash of the source
        the compiler read for that file, keyed by file
        identity where it has one (refreshed for
        a changed file whose interface fingerprint let
        the importer reuse its analysis, see
        _reuse_dependent) so a record spelled through a
        hardlink name finds the hash recorded under the
        other name; without a hash, the open
        winner's text must be the exact text the
        analysis ran with."""
        record = symbol.record
        if not record.path:
            return document.get("analyzed_version") \
                == document["version"]
        digest = (document.get("analyzed_module_hashes")
                  or {}).get(
                      _identity_or_path_key(record.path))
        if digest is not None:
            text = record.text
            if not record.from_open_document:
                text = text.replace("\r\n", "\n") \
                    .replace("\r", "\n")
            return hashlib.sha256(
                text.encode("utf-8", "surrogatepass")
            ).hexdigest() == digest
        open_document = self._open_document_for_path(
            record.path)
        if open_document is None:
            return True
        # `is not None`, not truthiness: an identity-only
        # overrides map is empty by explicit keys yet still
        # resolves the winner's spelling by identity.
        analyzed = document.get("analyzed_overrides")
        if analyzed is None:
            analyzed = {}
        return analyzed.get(
            open_document.get("real_path")) \
            is open_document["text"]

    def _compiler_symbol(self, document, symbol):
        """FnSig or struct/enum info from the last check of
        this document, when it matches the symbol.

        Matching is by original name and defining file
        (by identity, so a definition the compiler loaded
        through one hardlink name matches a record spelled
        through the other), never
        by line number: the symbol index is rebuilt from the
        helper's current text after a line-shifting edit,
        while a reused importer's compiler still holds the
        definition at its old line, and requiring the lines
        to agree lost the inferred return/parameter types
        from hover after blank lines were added above the
        definition.  The line is only a tie-breaker when
        several candidates share name and file; a single
        candidate is the definition whatever line it sits on
        now.  Several candidates with no line agreement are
        ambiguous and answer None rather than borrowing an
        unrelated definition's inferred types."""
        compiler = document.get("compiler")
        if compiler is None or document.get("analyzed_version") \
                != document["version"]:
            return None
        if not self._enrichment_fresh(document, symbol):
            return None
        record_path = symbol.record.path
        entry_path = document["path"]

        def matches(node):
            if node is None:
                return False
            if getattr(node, "_onyx_original_name", None) \
                    != symbol.name:
                return False
            node_path = getattr(node, "_onyx_file_path", None)
            if node_path is None:
                return record_path is None or (
                    entry_path is not None
                    and _same_file(record_path, entry_path))
            return record_path is not None and \
                _same_file(node_path, record_path)

        if symbol.kind == "function":
            pool = [(sig, sig.node)
                    for sig in compiler.functions.values()]
        elif symbol.kind == "struct":
            pool = [(info, info["node"])
                    for info in compiler.structs.values()]
        elif symbol.kind == "enum":
            pool = [(info, info["node"])
                    for info in compiler.enums.values()]
        else:
            return None
        candidates = [(value, node) for value, node in pool
                      if matches(node)]
        if len(candidates) == 1:
            return candidates[0][0]
        for value, node in candidates:
            if node.lineno == symbol.node.lineno:
                return value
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

    @staticmethod
    def _cap_hover_text(text):
        """Hover payload bounded at HOVER_MAX_CHARS, with the
        truncation declared in the payload: a huge doc comment
        or signature used to produce an unbounded payload, and
        a silent cut would present a partial signature as
        whole.  The code fence is closed before the notice."""
        if len(text) <= HOVER_MAX_CHARS:
            return text
        reserve = 192
        body = text[:HOVER_MAX_CHARS - reserve]
        if body.count("```") % 2:
            body += "\n```"
        note = (f"\n\n… hover truncated at {len(body)} of "
                f"{len(text)} characters (cap "
                f"{HOVER_MAX_CHARS}) / اتقصّ عرض الهوفر عند "
                f"{len(body)} من {len(text)} حرف")
        result = body + note
        while len(result) > HOVER_MAX_CHARS:
            body = body[:-(len(result) - HOVER_MAX_CHARS)]
            if body.count("```") % 2 and not body.endswith("```"):
                body += "\n```"
            note = (f"\n\n… hover truncated at {len(body)} of "
                    f"{len(text)} characters (cap "
                    f"{HOVER_MAX_CHARS}) / اتقصّ عرض الهوفر عند "
                    f"{len(body)} من {len(text)} حرف")
            result = body + note
        return result

    @staticmethod
    def _hover_items(items, noun):
        """Item lines bounded at HOVER_MAX_ITEMS with the
        remainder declared, so building the payload for a
        struct/enum/module with thousands of entries does not
        build an unbounded string first and cap it after."""
        if len(items) <= HOVER_MAX_ITEMS:
            return items
        return items[:HOVER_MAX_ITEMS] + [
            f"    … and {len(items) - HOVER_MAX_ITEMS} more "
            f"{noun} (truncated)"]

    def _hover_text(self, document, resolved):
        onyx = self.onyx
        ir = onyx.ir
        if resolved[0] == "module":
            record = resolved[1]
            name = os.path.basename(record.path) \
                if record.path else record.uri
            all_names = sorted(record.own)
            names = ", ".join(all_names[:HOVER_MAX_ITEMS]) \
                or "(no definitions)"
            if len(all_names) > HOVER_MAX_ITEMS:
                names += (f", … and "
                          f"{len(all_names) - HOVER_MAX_ITEMS} "
                          f"more definitions (truncated)")
            return (f"```onyx\nmodule {name}\n```\n\n"
                    f"defines: {names}")
        if resolved[0] == "ui_action":
            _kind, record, name, decl_line, decl_col = resolved
            index = max(0, min(decl_line - 1,
                               len(record.lines) - 1))
            text = record.lines[index]
            bom = 1 if index == 0 \
                and text.startswith("\ufeff") else 0
            raw, _end = self._raw_name_span(
                record, index, decl_col + bom, name)
            return f"```onyx\naction {raw}:\n```"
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
            contract_lines = []
            for stmt in node.body:
                contract = self._contract_of(stmt)
                if contract is None:
                    continue
                kind, text = contract
                # A status from an analysis of a previous
                # version of this file (a superseded edit
                # is applied but not analyzed) must not
                # decorate the current contract text.
                status = document.get("contract_status", {}).get(
                    (_identity_or_path_key(symbol.record.path),
                     kind, text, stmt.lineno)) \
                    if self._enrichment_fresh(document, symbol) \
                    else None
                suffix = f"  # {status}" if status else ""
                contract_lines.append(
                    f"    {kind} {text}{suffix}")
            lines_out.extend(self._hover_items(
                contract_lines, "contracts"))
        elif symbol.kind == "struct":
            lines_out.append(f"struct {raw_name}:")
            compiled_fields = {}
            if compiled is not None:
                compiled_fields = dict(compiled["fields"])
            field_lines = []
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
                    field_lines.append(
                        f"    {raw_field}: {annotation}"
                        if annotation else f"    {raw_field}")
            lines_out.extend(self._hover_items(
                field_lines, "fields"))
        elif symbol.kind == "enum":
            lines_out.append(f"enum {raw_name}:")
            variant_lines = []
            for stmt in node.body:
                if isinstance(stmt, ir.Expr) \
                        and isinstance(stmt.value, ir.Name):
                    variant_lines.append(
                        "    " + self._raw_name_at_node(
                            symbol.record, stmt.value,
                            stmt.value.id))
            lines_out.extend(self._hover_items(
                variant_lines, "variants"))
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
    code = server.serve()
    # The reader thread may still be blocked in a buffered
    # stdin read (the client sent exit and kept the pipe
    # open); returning into normal interpreter shutdown then
    # aborts finalizing stdin (_enter_buffered_busy) instead
    # of exiting with the server's code.  Every frame was
    # flushed as sent, so exit the process directly.
    try:
        sys.stdout.buffer.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    os._exit(code)
