#!/usr/bin/env python3
"""Milestone 5 slice 5.3 preparation: `onx lsp` (local only).

An automated LSP client speaking real JSON-RPC with
Content-Length framing over the server's stdio pins the design
acceptance criteria in MILESTONE5-DESIGN.md section 2 (5.3) and
section 6:

* initialize declares only what is implemented (full sync,
  hover, definition); lifecycle errors are protocol errors,
  shutdown+exit ends with code 0 inside 2s, exit without
  shutdown is 1;
* didOpen of a broken file publishes the 5.0 code and range
  within 500ms; didChange fixing it publishes empty, a new
  error publishes its code, a stale version is ignored, and a
  pipelined burst of versions publishes monotonically with
  the newest last (superseded queued versions may be skipped,
  never stale diagnostics after newer ones);
* hover shows signature, types, contracts and attached comment
  documentation; definition resolves local, imported, aliased
  and enum-variant names; builtins and unknown names answer
  null for both, never an invented location;
* Arabic identifiers and astral characters map through UTF-16
  positions (and UTF-8 when that is all the client offers);
* an imported sibling's error is published on the sibling URI,
  unsaved open text is what gets checked (helper and importer),
  didClose clears, didSave re-checks against disk -- every
  co-owner of a reached sibling too, in both save forms, so a
  sibling fixed on disk clears from the multi-owner union
  instead of surviving on the other owner's stale copy;
* one malformed message (bad JSON, bad header) is answered
  with a parse error and the session continues;
* the six breaks of the independent adversarial review of
  this preparation (ReviewBreaksTest): deeply nested JSON,
  reference-counted sibling-diagnostic ownership, context-
  aware hover/definition (keyword-argument names, field and
  variant declarations, shadowing locals/parameters), URI
  percent-decoding exactly once, diagnostic range conversion
  without a full-document split per diagnostic, and
  definition into an unopened BOM sibling; plus the lighter
  notes (conflicting Content-Length, boolean/float cancel
  ids, unknown-only position encoding);
* the five breaks of the second adversarial review
  (SecondReviewBreaksTest): a Content-Length of thousands of
  digits (leading zeros spell a small body; a genuinely
  astronomical value ends the session cleanly, never a
  traceback), a malformed header declaring an over-limit
  length (clean end, never a desync swallowing the next
  frame), struct field annotations resolving in module scope
  and from-imported enum variants resolving, definition
  ranges and hover spelling for NFKC names (def ﬁ, def
  ｉｎｃ), diagnostic ranges on one 300k-character Arabic
  line without re-counting the prefix per diagnostic, and a
  non-string rootPath ignored instead of poisoning every
  later path join;
* the five breaks of the third adversarial review
  (ThirdReviewBreaksTest): hover/definition inside a ui
  action (and on_click/action declarations), match/lambda
  binding contexts and a shadowed parameter in a file with
  a later syntax error answering null instead of an
  invented location, a malformed URI (%00, lone surrogate)
  and a deleted server cwd keeping the document's
  diagnostics, workspaceFolders root selection past a
  non-file rootUri or malformed folder entries, and a
  2000-error file publishing its capped diagnostics with
  shutdown inside 2s (template-cached classification,
  bounded collection with an at-least truncation count);
* the three breaks of the fourth adversarial review
  (FourthReviewBreaksTest): an import-cycle diagnostic
  published on the opened cycle member's own import (not
  only on the canonical closing sibling), hover/definition
  in a document containing a raw NUL answering a resolution
  or null instead of -32603, and a diagnostic's structured
  `data` (ONX-W8003 shown/dropped/at_least) reaching the
  LSP client;
* the two breaks of the fifth adversarial review
  (FifthReviewBreaksTest): a raw NUL in an imported module
  published on that module (not on the importer at the
  module's position), and a lone surrogate in an open
  helper's unsaved text reported as the helper's own
  diagnostic (or ignored in a comment), never as internal
  ONX-E9001 on the importer;
* the six breaks of the sixth adversarial review
  (SixthReviewBreaksTest): a helper edit re-checking every
  importer whole (shared interface-fingerprint analysis
  plus superseded queued didChange versions applied but
  not analyzed, shutdown inside budget behind a burst),
  ONX-W8003 repeated on every importer and stamped on the
  entry file (one notice per published file, on the file
  whose diagnostics were dropped), a malformed didChange
  version applied and published under the old stamp
  (rejected and logged), the 1024 cancellation cap silently
  dropping later cancellations (interval-compressed integer
  ids, exact string ids, no cap), a walrus inside a
  comprehension not shadowing in the containing scope, and
  hover re-lexing the whole document with an unbounded
  payload (per-version token cache, declared truncation);
* the five breaks and two notes of the seventh adversarial
  review (SeventhReviewBreaksTest): reusing an importer's
  analysis after the 1000-diagnostic collection bound was
  hit, filtering its at_least flag by the kept list's length
  and publishing a possibly-emptied list bare (no reuse and
  no at_least filtering without a re-check; an empty
  truncated list carries ONX-W8003 shown 0), a cancellation
  queued behind its request executing the request first and
  then poisoning the id (lookahead in the queue before
  executing; an answered id is never poisoned by a late or
  duplicate cancellation), hover's inferred return type lost
  after a line-shifting helper edit (symbol matching by name
  and file, not old line number), a comprehension target
  shadowing its first iterable (evaluated in the enclosing
  scope), a malformed didOpen version silently opening the
  document (rejected and logged like didChange), plus
  non-sequential cancellations quadratic in one flat sorted
  list (bounded interval blocks) and window/logMessage
  echoing a huge malformed version whole (capped, declared);
* the three breaks of the third re-review
  (ThirdReReviewBreaksTest): opening a helper that was
  missing when its importer was checked not re-checking the
  importer (every import registers all its candidate paths
  -- both local spellings and the stdlib path -- as reached,
  through transitive modules too, so the missing-module
  diagnostic clears when the helper appears and the
  ambiguous-import error appears when the second spelling
  opens), supersession rescanning the whole pending queue
  and recomputing every queued identity per popped
  didChange (an enqueue-time index: cached identity,
  per-URI latest full-text version, barrier positions;
  descending bursts stay near-linear and barriers still
  bound the query), and a duplicate didOpen with an equal
  or lower version overwriting the open text while negative
  or huge versions were accepted (monotonicity checked on
  duplicate open, versions bounded to the declared
  0..MAX_DOCUMENT_VERSION range on didOpen and didChange,
  rejected and logged with the bound, text kept);
* the two breaks of the fifth re-review
  (FifthReReviewBreaksTest): didSave co-owner discovery by
  contribution only, so an owner whose diagnostic sat on
  itself (ONX-E5001 missing module, ONX-E5004 ambiguous
  import, ONX-E1001 against a changed helper signature), a
  clean owner contributing nothing, and an owner reached
  only transitively through another co-owner all stayed
  stale when a sibling changed on disk and one owner saved
  (discovery by intersection with the saved document's
  previous and fresh reached paths, transitively, indexed
  so each path expands once), and Save All quadratic --
  every queued didSave re-checking every co-owner
  (consecutive queued didSave notifications merge into one
  batch: every saved text applies, every saved document
  seeds it, each document re-checks at most once);
* the four breaks of the sixth re-review
  (SixthReReviewBreaksTest): the import graph expanding on
  disk past every reached set, so no co-owner intersection
  discovered the stale importer (a stat snapshot of every
  reached path, compared at save), a didSave for a document
  that is not open ignored instead of seeding discovery by
  its path, quadratic batch housekeeping (open documents
  indexed by path key, the source-overrides map built once
  per batch and cached until a text changes, contribution
  targets tracked per document), and a known no-op
  notification queued between saves breaking the Save All
  merge back into per-save batches (crossed; a request
  still bounds the run);
* the four breaks of the seventh re-review
  (SeventhReReviewBreaksTest): one file spelled by two
  URIs checked from the second spelling's text while the
  path index resolved the first (one first-opened winner
  in both), a symlink retargeted after didOpen stranding
  its document on the old target (cached real paths
  refresh at batch/save/hover entry points), hover and
  definition between two superseded queued versions
  answering from the previous helper text with its stale
  inferred types and contract statuses (the symbol index
  snapshots the open texts it was built from, enrichment
  is hash-checked), and the stat snapshot taken after
  the analysis recording a change made during it as the
  state the diagnostics describe (signatures snapshot
  before the compiler runs, loaded modules compared
  with the hash of what the compiler read);
* the two breaks of the eighth re-review
  (EighthReReviewBreaksTest): two hardlink names of one
  file treated as two files by the path index and the
  source-overrides map -- their real paths differ, so
  each spelling checked its own unsaved text and an
  import through a third hardlink name read the stale
  disk bytes (identity (st_dev, st_ino) groups the
  spellings under one first-opened winner in both, with
  the path key as fallback for a file that cannot be
  statted), and the stat signature carrying neither
  device nor ctime, so a rewrite preserving size and
  mtime on a replaced or remounted file compared equal
  at save time (the signature carries st_dev and
  st_ctime_ns);
* the three breaks of the ninth re-review
  (NinthReReviewBreaksTest): a file-identity move that
  changed which open document wins a hardlink group (a
  document replaced by a hardlink into an earlier-opened
  spelling's group, or the winner replaced out of its
  group so a loser was promoted) left dependents reusing
  an analysis of the old winner's text after an
  interface-preserving edit (documents that reached
  either side of a move are marked reuse-stale and
  re-check whole), hover enrichment keyed by the loaded
  spelling's path key alone, so an interface-preserving
  winner edit reached through a hardlink name stranded
  the inferred return type and contract statuses under
  the other name and a loser's edit could refresh them
  with the loser's text (enrichment is keyed by file
  identity, refreshed only by the winner), and an
  import-cycle member copy matched by path key alone,
  so opening a hardlink name of a cycle member (or a
  member reached through the opened file's hardlink
  name) published an empty list on the opened member
  (membership is by identity, without duplicating a
  canonical copy that already lands on its URI).

* the three breaks of the 2026-12-31 adversarial review
  left after the BrokenPipe fix
  (TenthReReviewBreaksTest): shutdown/hover blocked
  behind a burst of queued didOpen analyses (excess
  opens queued ahead of a priority request register and
  defer their analyses; hover analyzes its own
  document, pending analyses drain one at a time while
  the queue is idle or before the next non-priority
  message, shutdown/exit discard the rest declared),
  hover re-parsing the whole file after every edit (the
  symbol index reuses a valid analysis tree for the
  exact current text, and a hovered document's index and
  token caches rebuild after its next analysis publishes
  diagnostics, keyed by that text), and a 17 MiB
  document silently accepted past the declared 16 MiB
  source limit (didOpen/didChange past the cap rejected
  and logged with size and limit; a fresh oversize open
  is not opened and publishes ONX-E7001, an oversize
  change keeps the previous text and version);
* the seven breaks of the adversarial re-review of those
  fixes (EleventhReReviewBreaksTest): a pending document's
  old diagnostics republished under its new version stamp
  (every contribution carries its target version stamp and
  an inconsistent union is withheld whole), queued opens
  counted in total instead of ahead of the priority
  request, with an 8/9 cliff deferring a whole burst (the
  first 8 opens before the priority request analyze, only
  the excess defers, opens after it count against the
  next), shutdown waiting for index prebuilding that
  started before it arrived (the queue is polled during
  the build and the build cancels), hover reading a
  32 MiB helper from disk uncapped and building a
  33M-character hover before the payload cap (the 16 MiB
  source cap binds index disk reads, and the hover build
  is bounded piece by piece), prebuilding covering only
  the changed document (every hover-wanted document a
  batch affected, importers and Save All included), the
  frame limit rejecting an under-cap document for its
  JSON escaping (the limit is sized for worst-case
  escaping, oversize answers ONX-E7001 after decoding),
  and exit/EOF discarding pending analyses unannounced
  (a log message at exit where the session allows it,
  stderr at EOF);
* a compound annotation falling through to a whole-node
  unparse before the hover cap (BoundedAnnotationTest):
  a deep list[list[...]] recursed and a wide
  dict[str, str, ...] built an unbounded string before
  slicing, and the contract fallback expression did the
  same; both are now built iteratively to the cap, with
  the ordinary rendering byte-identical;
* a broken stdout pipe on any send path (BrokenPipeTest):
  diagnostics published from a didOpen notification, a
  window/logMessage, a parse error, and a request response
  each end the server cleanly with exit code 1 and no
  stderr flood, instead of the notification path swallowing
  BrokenPipeError as an internal error and staying alive
  as a zombie logging one line per further message;
* the didOpen deferral bypassed by spelling the burst as
  didChange/didSave (TwelfthReReviewBreaksTest): 40 heavy
  didChange to distinct documents, and 40 didSave merged
  into one batch, each analyzed every document before
  shutdown where 40 didOpen analyzed 8 and deferred 32
  declared.  didOpen/didChange/didSave now share the one
  segment budget (a superseded didChange spends none, so
  the newest version still analyzes), a deferred save
  keeps its whole/co-owner/stat discovery in the pending
  set and drains one document at a time, and a general
  stdout write failure (ENOSPC/EIO/closed-stream
  ValueError) ends the server like a broken pipe instead
  of the notification path swallowing it as a zombie;
* the declared residues attacked again
  (ThirteenthReReviewBreaksTest): an invalid or already
  cancelled hover/definition/shutdown earning priority
  over queued analyses and starving deferred
  diagnostics (only a well-formed, uncancelled priority
  request defers), low protocol leniency with state
  consequences (a client response answered with a second
  response, a null request id executing untracked,
  malformed initialize params silently agreeing utf-16,
  a malformed hover position answering null), the frame
  envelope bound (6x the document cap plus a declared
  1 MiB envelope; past it a parse error naming
  ONX-E7001 with no diagnostic published), and prebuild
  cancellation polls inside the fallback token scan's
  inner loops (a single whole-document lex/parse phase
  remains a declared, size-growing bound);
* cancellation targeting and effective barriers
  (FourteenthReReviewBreaksTest): a late $/cancelRequest
  for a completed id poisoning the priority of the legal
  reuse queued behind a burst, a cancellation unmarking
  every queued request with its id instead of its first
  target, and an ineffective barrier (shutdown as a
  notification or with an invalid id, exit as a request,
  a rejected didOpen, a cancelled shutdown) bounding
  supersession so a stale version published although its
  newer version was already queued;
* one file under two URI spellings with different texts
  (TwoSpellingDiagnosticsTest, adversarial review
  2027-01-01): diagnostics grouped onto every spelling
  of the file regardless of text, so the loser's far-line
  error published on the winner's one-line document under
  the winner's version stamp (and vice versa), a loser
  edit added a diagnostic to the winner under an old
  stamp, and fixing the winner never cleared the loser's
  diagnostic from it.  Each URI now publishes only its
  own document text's diagnostics under its own version
  -- symlink and hardlink spellings, both directions,
  edit, fix and close -- while the first-opened winner
  still decides what an importer and hover check, and
  identical texts keep the full set on both spellings;

NOT covered here, by design: acceptance criterion 4, a real
editor on Windows and Linux with recorded evidence.  That is
still owed before the slice can close; no editor support is
claimed from this client alone.

Run: python3 tests/test_lsp.py
"""
import collections.abc
import copy
import io
import json
import os
import pathlib
import pickle
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import lsp as lsp_module  # noqa: E402
import onyx as onyx_module  # noqa: E402


def frame(payload):
    if isinstance(payload, bytes):
        body = payload
    else:
        try:
            body = json.dumps(payload, ensure_ascii=False) \
                .encode("utf-8")
        except UnicodeEncodeError:
            body = json.dumps(payload, ensure_ascii=True) \
                .encode("ascii")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


class LspClient:
    """A minimal real LSP client over the server's stdio."""

    def __init__(self, cwd=None):
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "onyx.py"), "lsp"],
            cwd=cwd or ROOT, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.messages = queue.Queue()
        self.notifications = []
        self.responses = {}
        self._next_id = 1
        self._reader = threading.Thread(target=self._read_loop,
                                        daemon=True)
        self._reader.start()

    def _read_loop(self):
        stream = self.proc.stdout
        try:
            while True:
                headers = {}
                while True:
                    line = stream.readline()
                    if not line:
                        self.messages.put(None)
                        return
                    if line in (b"\r\n", b"\n"):
                        break
                    name, _, value = line.decode("ascii").partition(":")
                    headers[name.strip().lower()] = value.strip()
                body = stream.read(int(headers["content-length"]))
                self.messages.put(json.loads(body.decode("utf-8")))
        except Exception as e:  # noqa: BLE001
            self.messages.put({"_reader_error": repr(e)})

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, payload):
        self.send_raw(frame(payload))

    def notify(self, method, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)

    def request(self, method, params=None, request_id=None):
        if request_id is None:
            request_id = self._next_id
            self._next_id += 1
        message = {"jsonrpc": "2.0", "id": request_id,
                   "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        return self.wait_response(request_id)

    def _pump(self, timeout):
        message = self.messages.get(timeout=timeout)
        if message is None:
            raise AssertionError("server closed stdout unexpectedly; "
                                 f"stderr: {self.stderr_text()}")
        if "_reader_error" in message:
            raise AssertionError(f"client reader failed: {message}")
        if "method" in message:
            self.notifications.append(message)
        else:
            self.responses[message.get("id")] = message
        return message

    def wait_response(self, request_id, timeout=15):
        deadline = time.monotonic() + timeout
        while request_id not in self.responses:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"no response to id {request_id}; notifications: "
                    f"{self.notifications}; stderr: "
                    f"{self.stderr_text()}")
            self._pump(remaining)
        return self.responses.pop(request_id)

    def wait_notification(self, method, predicate=None, timeout=15,
                          start=0):
        deadline = time.monotonic() + timeout
        index = start
        while True:
            while index < len(self.notifications):
                message = self.notifications[index]
                index += 1
                if message["method"] == method and (
                        predicate is None or predicate(message)):
                    return message, index
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"no {method} notification; got "
                    f"{self.notifications}; stderr: "
                    f"{self.stderr_text()}")
            self._pump(remaining)

    def diagnostics(self, uri, timeout=15, start=0):
        message, index = self.wait_notification(
            "textDocument/publishDiagnostics",
            lambda m: m["params"]["uri"] == uri,
            timeout=timeout, start=start)
        return message["params"], index

    def barrier(self):
        """A request round-trip: everything sent before it has
        been processed when it answers (sequential server)."""
        return self.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:barrier"},
            "position": {"line": 0, "character": 0}})

    def initialize(self, root=None, encodings=None):
        params = {"capabilities": {}}
        if root is not None:
            params["rootUri"] = pathlib.Path(root).as_uri()
        if encodings is not None:
            params["capabilities"] = {
                "general": {"positionEncodings": encodings}}
        response = self.request("initialize", params)
        self.notify("initialized", {})
        return response

    def open(self, uri, text, version=1):
        self.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "onyx", "version": version,
            "text": text}})

    def change(self, uri, text, version):
        self.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": version},
            "contentChanges": [{"text": text}]})

    def hover(self, uri, line, character):
        return self.request("textDocument/hover", {
            "textDocument": {"uri": uri},
            "position": {"line": line, "character": character}})

    def definition(self, uri, line, character):
        return self.request("textDocument/definition", {
            "textDocument": {"uri": uri},
            "position": {"line": line, "character": character}})

    def stderr_text(self):
        try:
            self.proc.stderr.flush()
        except Exception:
            pass
        return "(unavailable while running)"

    def shutdown_and_exit(self, timeout=2):
        started = time.monotonic()
        response = self.request("shutdown")
        self.notify("exit")
        code = self.proc.wait(timeout=timeout)
        return response, code, time.monotonic() - started

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for stream in (self.proc.stdin, self.proc.stdout,
                       self.proc.stderr):
            try:
                stream.close()
            except Exception:
                pass


class PathToUriTest(unittest.TestCase):
    def test_windows_drive_uri_has_three_slashes(self):
        # Run 68: pathname2url yields ///C:/... on Windows;
        # prefixing file:// gave file://///C:/..., which
        # never equals a client URI.
        with mock.patch.object(
                lsp_module.urllib.request, "pathname2url",
                return_value="///C:/Users/RUNNER~1/helper.onx"):
            self.assertEqual(
                lsp_module.path_to_uri(
                    "C:\\Users\\RUNNER~1\\helper.onx"),
                "file:///C:/Users/RUNNER~1/helper.onx")
        # A rooted path without a drive is on the current
        # drive on Windows (run 90: abspath spelled it
        # D:\tmp\... and the POSIX expectation failed);
        # the URI still carries exactly three slashes.
        rooted = os.path.abspath("/tmp/x/helper.onx")
        drive, rest = os.path.splitdrive(rooted)
        expected = "file:///" + (
            drive + rest.replace(os.sep, "/")
            if drive else rest.lstrip("/"))
        self.assertEqual(
            lsp_module.path_to_uri("/tmp/x/helper.onx"),
            expected)
        self.assertEqual(
            lsp_module.uri_to_path(
                "file:///C:/Users/RUNNER~1/helper.onx")
            if os.name == "nt" else
            lsp_module.uri_to_path("file:///tmp/x/helper.onx"),
            "C:\\Users\\RUNNER~1\\helper.onx"
            if os.name == "nt" else "/tmp/x/helper.onx")


class LspTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client = LspClient(cwd=self.tmp.name)
        self.addCleanup(self.client.close)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path, pathlib.Path(path).as_uri()

    def finish(self):
        _response, code, elapsed = self.client.shutdown_and_exit()
        self.assertEqual(code, 0)
        self.assertLess(elapsed, 2)


class LifecycleTest(LspTestCase):
    def test_capabilities_and_lifecycle(self):
        client = self.client
        early = client.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:x"},
            "position": {"line": 0, "character": 0}})
        self.assertEqual(early["error"]["code"], -32002)

        response = client.initialize(root=self.tmp.name)
        caps = response["result"]["capabilities"]
        self.assertEqual(set(caps), {"positionEncoding",
                                     "textDocumentSync",
                                     "hoverProvider",
                                     "definitionProvider"})
        self.assertEqual(caps["positionEncoding"], "utf-16")
        self.assertEqual(caps["textDocumentSync"]["change"], 1)
        self.assertTrue(caps["textDocumentSync"]["openClose"])
        self.assertTrue(caps["hoverProvider"])
        self.assertTrue(caps["definitionProvider"])
        self.assertEqual(response["result"]["serverInfo"]["name"],
                         "onx-lsp")

        again = client.request("initialize", {"capabilities": {}})
        self.assertEqual(again["error"]["code"], -32600)
        unknown = client.request("textDocument/completion", {})
        self.assertEqual(unknown["error"]["code"], -32601)
        self.assertIn("ONX-E9001", unknown["error"]["message"])
        client.notify("workspace/didChangeConfiguration",
                      {"settings": {}})
        client.notify("$/unknownNotification", {})
        bad_params = client.request("textDocument/hover",
                                    {"nope": True})
        self.assertEqual(bad_params["error"]["code"], -32602)

        response, code, elapsed = client.shutdown_and_exit()
        self.assertIsNone(response["result"])
        self.assertEqual(code, 0)
        self.assertLess(elapsed, 2)

    def test_request_after_shutdown_is_invalid(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        self.assertIsNone(client.request("shutdown")["result"])
        late = client.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:x"},
            "position": {"line": 0, "character": 0}})
        self.assertEqual(late["error"]["code"], -32600)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

    def test_exit_without_shutdown_is_one(self):
        self.client.initialize(root=self.tmp.name)
        self.client.notify("exit")
        self.assertEqual(self.client.proc.wait(timeout=2), 1)

    def test_eof_without_shutdown_is_one(self):
        self.client.initialize(root=self.tmp.name)
        self.client.proc.stdin.close()
        self.assertEqual(self.client.proc.wait(timeout=2), 1)

    def test_cancelled_request_is_not_executed(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        client.notify("$/cancelRequest", {"id": 777})
        cancelled = client.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:x"},
            "position": {"line": 0, "character": 0}}, request_id=777)
        self.assertEqual(cancelled["error"]["code"], -32800)
        alive = client.hover("untitled:x", 0, 0)
        self.assertIsNone(alive["result"])
        self.finish()


class DiagnosticsTest(LspTestCase):
    BROKEN = ("def main() -> None:\n"
              "    print(nope)\n")
    FIXED = ("def main() -> None:\n"
             "    print(1)\n")
    TYPE_ERROR = ("def main() -> None:\n"
                  "    x: int = \"s\"\n"
                  "    print(x)\n")

    def test_open_change_fix_new_error_and_stale_version(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _path, uri = self.write("main.onx", self.BROKEN)
        started = time.monotonic()
        client.open(uri, self.BROKEN, version=1)
        params, index = client.diagnostics(uri)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.5,
                        "didOpen diagnostics within 500ms")
        self.assertEqual(params["version"], 1)
        self.assertEqual(len(params["diagnostics"]), 1)
        diag = params["diagnostics"][0]
        self.assertEqual(diag["code"], "ONX-E2001")
        self.assertEqual(diag["severity"], 1)
        self.assertEqual(diag["source"], "onx")
        self.assertEqual(diag["range"], {
            "start": {"line": 1, "character": 10},
            "end": {"line": 1, "character": 14}})
        self.assertIn("undefined variable", diag["message"])
        self.assertIn("fix:", diag["message"])

        client.change(uri, self.FIXED, version=2)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["version"], 2)
        self.assertEqual(params["diagnostics"], [])

        client.change(uri, self.TYPE_ERROR, version=3)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["version"], 3)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E1001"])

        # Stale version: ignored, no publish, text unchanged.
        client.change(uri, self.BROKEN, version=3)
        client.barrier()
        stale = [m for m in client.notifications[index:]
                 if m["method"]
                 == "textDocument/publishDiagnostics"]
        self.assertEqual(stale, [])
        # The next real version still works.
        client.change(uri, self.FIXED, version=4)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["version"], 4)
        self.assertEqual(params["diagnostics"], [])
        self.finish()

    def test_pipelined_versions_publish_in_order(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _path, uri = self.write("main.onx", self.FIXED)
        client.open(uri, self.FIXED, version=1)
        _params, index = client.diagnostics(uri)
        # Three versions in flight at once: broken, fixed, broken
        # differently.  A superseded queued version is applied
        # but not analyzed (sixth review), so an intermediate
        # publish may be skipped; publishes that do arrive are
        # in version order, never stale-after-newer, and the
        # final state is the newest version's.
        client.change(uri, self.BROKEN, version=2)
        client.change(uri, self.FIXED, version=3)
        client.change(uri, self.TYPE_ERROR, version=4)
        client.barrier()
        seen = [(m["params"]["version"],
                 [d["code"] for d in m["params"]["diagnostics"]])
                for m in client.notifications[index:]
                if m["method"]
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]
        self.assertTrue(seen)
        versions = [v for v, _c in seen]
        self.assertEqual(versions, sorted(versions))
        self.assertEqual(len(versions), len(set(versions)))
        self.assertTrue(set(versions) <= {2, 3, 4})
        expected = {2: ["ONX-E2001"], 3: [], 4: ["ONX-E1001"]}
        for version, codes in seen:
            self.assertEqual(codes, expected[version])
        self.assertEqual(seen[-1], (4, ["ONX-E1001"]))
        self.finish()

    def test_corpus_file_diagnostics_within_budget(self):
        client = self.client
        client.initialize(root=os.path.join(ROOT, "examples"))
        main = os.path.join(ROOT, "examples", "study_tasks",
                            "main.onx")
        with open(main, encoding="utf-8") as f:
            text = f.read()
        uri = pathlib.Path(main).as_uri()
        started = time.monotonic()
        client.open(uri, text, version=1)
        params, _index = client.diagnostics(uri, timeout=15)
        elapsed = time.monotonic() - started
        errors = [d for d in params["diagnostics"]
                  if d["severity"] == 1]
        self.assertEqual(errors, [])
        self.assertLess(elapsed, 2.0,
                        f"study_tasks check took {elapsed:.2f}s")
        self.finish()

    def test_broken_and_unproven_contracts(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        broken = ("def f(x: int) -> int:\n"
                  "    ensures result > x\n"
                  "    return x\n"
                  "print(f(1))\n")
        _path, uri = self.write("broken.onx", broken)
        client.open(uri, broken, version=1)
        params, index = client.diagnostics(uri)
        self.assertIn("ONX-E3001",
                      [d["code"] for d in params["diagnostics"]])
        unproven = ("def square(n: int) -> int:\n"
                    "    requires n >= 0\n"
                    "    ensures result >= 0\n"
                    "    total = 0\n"
                    "    i = 0\n"
                    "    while i < n:\n"
                    "        total += n\n"
                    "        i += 1\n"
                    "    return total\n"
                    "print(square(3))\n")
        client.change(uri, unproven, version=2)
        params, index = client.diagnostics(uri, start=index)
        warnings = [d for d in params["diagnostics"]
                    if d["code"] == "ONX-W8002"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["severity"], 2)
        self.finish()

    def test_syntax_error_and_cap(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _path, uri = self.write("main.onx", "def main( -> None:\n")
        client.open(uri, "def main( -> None:\n", version=1)
        params, index = client.diagnostics(uri)
        self.assertEqual(len(params["diagnostics"]), 1)
        self.assertTrue(params["diagnostics"][0]["code"]
                        .startswith("ONX-E0"))
        many = "def main() -> None:\n" + "".join(
            f"    print(undefined_{i})\n" for i in range(60))
        client.change(uri, many, version=2)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(len(params["diagnostics"]), 50)
        self.assertEqual(params["diagnostics"][-1]["code"],
                         "ONX-W8003")
        self.finish()

    def test_close_clears_and_reopen_works(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _path, uri = self.write("main.onx", self.BROKEN)
        client.open(uri, self.BROKEN, version=1)
        _params, index = client.diagnostics(uri)
        client.notify("textDocument/didClose",
                      {"textDocument": {"uri": uri}})
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.assertIsNone(client.hover(uri, 1, 11)["result"])
        client.open(uri, self.FIXED, version=1)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.finish()

    def test_ranged_change_applied_and_invalid_ignored(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _path, uri = self.write("main.onx", self.BROKEN)
        client.open(uri, self.BROKEN, version=1)
        _params, index = client.diagnostics(uri)
        client.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": 2},
            "contentChanges": [{
                "range": {"start": {"line": 1, "character": 10},
                          "end": {"line": 1, "character": 14}},
                "text": "42"}]})
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        client.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": 3},
            "contentChanges": [{
                "range": {"start": {"line": 99, "character": 0},
                          "end": {"line": 99, "character": 1}},
                "text": "x"}]})
        message, _i = client.wait_notification("window/logMessage",
                                               start=index)
        self.assertIn("ranged change", message["params"]["message"])
        client.barrier()
        self.finish()


class ImportDiagnosticsTest(LspTestCase):
    HELPER_OK = ("def inc(n: int) -> int:\n"
                 "    return n + 1\n")
    HELPER_BROKEN = ("def inc(n: int) -> int:\n"
                     "    return n + nope\n")
    MAIN = ("import helper\n"
            "\n"
            "def main() -> None:\n"
            "    print(helper.inc(1))\n")

    def test_sibling_error_published_on_sibling_uri(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write("helper.onx", self.HELPER_BROKEN)
        _mp, main_uri = self.write("main.onx", self.MAIN)
        client.open(main_uri, self.MAIN, version=1)
        main_params, index = client.diagnostics(main_uri)
        helper_params, index = client.diagnostics(helper_uri,
                                                  start=0)
        self.assertEqual(main_params["diagnostics"], [])
        self.assertEqual(
            [d["code"] for d in helper_params["diagnostics"]],
            ["ONX-E2001"])
        self.assertEqual(helper_params["diagnostics"][0]["range"]
                         ["start"], {"line": 1, "character": 15})
        # Fix the sibling on disk and save main: the sibling
        # diagnostics clear instead of sticking.
        self.write("helper.onx", self.HELPER_OK)
        client.notify("textDocument/didSave",
                      {"textDocument": {"uri": main_uri}})
        helper_params, index = client.diagnostics(helper_uri,
                                                  start=index)
        self.assertEqual(helper_params["diagnostics"], [])
        self.finish()

    def test_sibling_uri_inherits_client_dir_spelling(self):
        # CI run 89: main opened under the short RUNNER~1
        # spelling, the compiler's helper path carried the
        # long realpath spelling, and sibling diagnostics
        # published on a URI the client never looks up.
        # A symlinked directory alias reproduces the same
        # spelling split on any platform: the sibling must
        # publish under the alias directory the client
        # used, not the resolved one.
        client = self.client
        proj = os.path.join(self.tmp.name, "proj")
        os.makedirs(proj)
        with open(os.path.join(proj, "helper.onx"), "w",
                  encoding="utf-8", newline="") as f:
            f.write(self.HELPER_BROKEN)
        with open(os.path.join(proj, "main.onx"), "w",
                  encoding="utf-8", newline="") as f:
            f.write(self.MAIN)
        alias = os.path.join(self.tmp.name, "alias")
        try:
            os.symlink(proj, alias, target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        main_uri = pathlib.Path(
            os.path.join(alias, "main.onx")).as_uri()
        helper_uri = pathlib.Path(
            os.path.join(alias, "helper.onx")).as_uri()
        client.initialize(root=alias)
        client.open(main_uri, self.MAIN, version=1)
        helper_params, _index = client.diagnostics(
            helper_uri, start=0)
        self.assertEqual(
            [d["code"] for d in helper_params["diagnostics"]],
            ["ONX-E2001"])
        self.finish()

    def test_didsave_clears_multi_owner_sibling_error(self):
        # main and helper are both open and both import sub,
        # which is broken on disk and not open: each owner's
        # analysis contributes the same ONX-E2001 on sub, and
        # the published union deduplicates it to one.  Fixing
        # sub on disk and saving either owner used to
        # re-check only that owner, so the other owner's
        # stale contribution kept E2001 published on a file
        # that now checks clean -- in both save forms (with
        # text and without).  A save must re-check every
        # co-owner of a target its fresh analysis reached.
        client = self.client
        client.initialize(root=self.tmp.name)
        sub_broken = ("def inc(n: int) -> int:\n"
                      "    return n + nope\n")
        sub_fixed = ("def inc(n: int) -> int:\n"
                     "    return n + 1\n")
        _sp, sub_uri = self.write("sub.onx", sub_broken)
        main = ("import sub\n"
                "def main() -> None:\n"
                "    print(sub.inc(1))\n")
        helper = ("import sub\n"
                  "def get() -> int:\n"
                  "    return sub.inc(2)\n")
        _mp, main_uri = self.write("main.onx", main)
        _hp, helper_uri = self.write("helper.onx", helper)
        client.open(main_uri, main, version=1)
        client.open(helper_uri, helper, version=1)
        client.barrier()
        # Opens queued ahead of the barrier hover defer
        # their analyses behind it and drain while the
        # queue is idle: wait for the publishes instead
        # of assuming the barrier flushed them.
        client.diagnostics(helper_uri)

        def latest(uri):
            published = [
                m["params"]["diagnostics"]
                for m in client.notifications
                if m["method"]
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]
            self.assertTrue(published, uri)
            return [d["code"] for d in published[-1]]

        self.assertEqual(latest(sub_uri), ["ONX-E2001"])
        self.assertEqual(latest(main_uri), [])
        self.assertEqual(latest(helper_uri), [])

        def save(uri, text=None):
            params = {"textDocument": {"uri": uri}}
            if text is not None:
                params["text"] = text
            client.notify("textDocument/didSave", params)
            client.barrier()

        # Fix sub on disk, save main without text: helper's
        # stale contribution must not keep E2001 alive.
        self.write("sub.onx", sub_fixed)
        save(main_uri)
        self.assertEqual(latest(sub_uri), [])
        # Break sub again, save helper with changed text:
        # the error returns through both owners.
        self.write("sub.onx", sub_broken)
        helper = "# helper\n" + helper
        save(helper_uri, text=helper)
        self.assertEqual(latest(sub_uri), ["ONX-E2001"])
        # Fix sub, save helper without text: main's stale
        # contribution must not keep it alive either.
        self.write("sub.onx", sub_fixed)
        save(helper_uri)
        self.assertEqual(latest(sub_uri), [])
        # Break sub, save main with changed text.
        self.write("sub.onx", sub_broken)
        main = "# main\n" + main
        save(main_uri, text=main)
        self.assertEqual(latest(sub_uri), ["ONX-E2001"])
        # Fix sub, save main with its current (unchanged)
        # text: the same-text form re-checks co-owners too.
        self.write("sub.onx", sub_fixed)
        save(main_uri, text=main)
        self.assertEqual(latest(sub_uri), [])
        self.assertEqual(latest(main_uri), [])
        self.assertEqual(latest(helper_uri), [])
        self.finish()

    def test_unsaved_helper_text_is_checked_and_dependents_update(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write("helper.onx", self.HELPER_OK)
        _mp, main_uri = self.write("main.onx", self.MAIN)
        client.open(main_uri, self.MAIN, version=1)
        _params, index = client.diagnostics(main_uri)
        # Open the helper with unsaved broken text (disk is fine):
        # both the helper and its importer must reflect it.
        client.open(helper_uri, self.HELPER_BROKEN, version=1)
        helper_params, index = client.diagnostics(helper_uri,
                                                  start=index)
        self.assertEqual(
            [d["code"] for d in helper_params["diagnostics"]],
            ["ONX-E2001"])
        client.change(helper_uri, self.HELPER_OK, version=2)
        helper_params, index = client.diagnostics(helper_uri,
                                                  start=index)
        self.assertEqual(helper_params["diagnostics"], [])
        self.finish()


class HoverDefinitionTest(LspTestCase):
    HELPER = ("# Adds one to a number.\n"
              "# The contract says so.\n"
              "def inc(n: int) -> int:\n"
              "    requires n >= 0\n"
              "    ensures result > n\n"
              "    return n + 1\n"
              "\n"
              "struct Item:\n"
              "    name: str\n"
              "    qty: int\n"
              "\n"
              "enum Color:\n"
              "    red\n"
              "    blue\n")
    MAIN = ("import helper\n"
            "from helper import inc as bump\n"
            "\n"
            "# Doubles a value.\n"
            "def twice(n: int) -> int:\n"
            "    ensures result == n + n\n"
            "    return n + n\n"
            "\n"
            "def main() -> None:\n"
            "    print(twice(2))\n"
            "    print(helper.inc(3))\n"
            "    print(bump(4))\n"
            "    item = helper.Item(name=\"x\", qty=1)\n"
            "    color = helper.Color.red\n"
            "    print(len(\"abc\"))\n"
            "    print(mystery)\n"
            "    print(\"twice in a string\")\n"
            "    # twice in a comment\n")

    def setUp(self):
        super().setUp()
        self.client.initialize(root=self.tmp.name)
        _hp, self.helper_uri = self.write("helper.onx", self.HELPER)
        _mp, self.main_uri = self.write("main.onx", self.MAIN)
        self.client.open(self.main_uri, self.MAIN, version=1)
        self.client.diagnostics(self.main_uri)

    def hover_text(self, line, character, uri=None):
        response = self.client.hover(uri or self.main_uri, line,
                                     character)
        result = response["result"]
        return None if result is None else result["contents"]["value"]

    def test_local_hover_and_definition(self):
        text = self.hover_text(9, 11)
        self.assertIn("def twice(n: int) -> int", text)
        self.assertIn("ensures result == n + n", text)
        self.assertIn("Doubles a value.", text)
        definition = self.client.definition(self.main_uri, 9, 11)
        self.assertEqual(definition["result"], {
            "uri": self.main_uri,
            "range": {"start": {"line": 4, "character": 4},
                      "end": {"line": 4, "character": 9}}})

    def test_imported_hover_and_definition(self):
        text = self.hover_text(10, 18)
        self.assertIn("def inc(n: int) -> int", text)
        self.assertIn("requires n >= 0", text)
        self.assertIn("ensures result > n", text)
        self.assertIn("Adds one to a number.", text)
        definition = self.client.definition(self.main_uri, 10, 18)
        self.assertEqual(definition["result"], {
            "uri": self.helper_uri,
            "range": {"start": {"line": 2, "character": 4},
                      "end": {"line": 2, "character": 7}}})
        # from-import alias resolves to the same definition.
        text = self.hover_text(11, 11)
        self.assertIn("def inc(n: int) -> int", text)
        definition = self.client.definition(self.main_uri, 11, 11)
        self.assertEqual(definition["result"]["uri"], self.helper_uri)
        self.assertEqual(definition["result"]["range"]["start"],
                         {"line": 2, "character": 4})
        # The module name itself.
        text = self.hover_text(10, 11)
        self.assertIn("module helper.onx", text)
        definition = self.client.definition(self.main_uri, 10, 11)
        self.assertEqual(definition["result"]["uri"], self.helper_uri)

    def test_struct_enum_and_variant(self):
        text = self.hover_text(12, 19)
        self.assertIn("struct Item:", text)
        self.assertIn("name: str", text)
        self.assertIn("qty: int", text)
        definition = self.client.definition(self.main_uri, 12, 19)
        self.assertEqual(definition["result"]["uri"], self.helper_uri)
        self.assertEqual(definition["result"]["range"]["start"],
                         {"line": 7, "character": 7})
        text = self.hover_text(13, 26)
        self.assertIn("Color.red", text)
        definition = self.client.definition(self.main_uri, 13, 26)
        self.assertEqual(definition["result"]["uri"], self.helper_uri)
        self.assertEqual(definition["result"]["range"]["start"],
                         {"line": 12, "character": 4})

    def test_builtin_unknown_string_comment_are_null(self):
        for line, character in ((14, 11),    # len builtin
                                (15, 11),    # mystery undefined
                                (16, 12),    # inside a string
                                (17, 7)):    # inside a comment
            self.assertIsNone(self.hover_text(line, character),
                              (line, character))
            definition = self.client.definition(self.main_uri, line,
                                                character)
            self.assertIsNone(definition["result"], (line, character))
        self.finish()

    def test_hover_reflects_unsaved_helper(self):
        changed = self.HELPER.replace("def inc(n: int) -> int:",
                                      "def inc(amount: int) -> int:")
        self.client.open(self.helper_uri, changed, version=1)
        self.client.diagnostics(self.helper_uri)
        text = self.hover_text(10, 18)
        self.assertIn("def inc(amount: int) -> int", text)
        self.finish()


class MoreResolutionTest(LspTestCase):
    def test_stdlib_definition_and_crlf_bom_and_space_path(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = ("import text\n"
                  "\n"
                  "def main() -> None:\n"
                  "    print(text.repeat(\"*\", 3))\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        self.assertEqual(params["diagnostics"], [])
        hover = client.hover(uri, 3, 16)
        self.assertIn("def repeat(s: str, count: int) -> str",
                      hover["result"]["contents"]["value"])
        definition = client.definition(uri, 3, 16)
        self.assertTrue(definition["result"]["uri"]
                        .endswith("stdlib/text.onx"))
        # Definition on the import line's module word.
        definition = client.definition(uri, 0, 8)
        self.assertTrue(definition["result"]["uri"]
                        .endswith("stdlib/text.onx"))

        crlf = "\ufeffdef main() -> None:\r\n    print(nope)\r\n"
        _path, crlf_uri = self.write("crlf.onx", crlf)
        client.open(crlf_uri, crlf, version=1)
        params, _index = client.diagnostics(crlf_uri)
        self.assertEqual(params["diagnostics"][0]["range"], {
            "start": {"line": 1, "character": 10},
            "end": {"line": 1, "character": 14}})
        hover = client.hover(crlf_uri, 0, 6)
        self.assertIn("def main() -> None",
                      hover["result"]["contents"]["value"])
        self.assertEqual(hover["result"]["range"]["start"],
                         {"line": 0, "character": 5})

        sub = os.path.join(self.tmp.name, "my proj")
        os.makedirs(sub)
        with open(os.path.join(sub, "helper.onx"), "w",
                  encoding="utf-8") as f:
            f.write("def inc(n: int) -> int:\n    return n + 1\n")
        main_source = ("import helper\n"
                       "\n"
                       "def main() -> None:\n"
                       "    print(helper.inc(1))\n")
        main_path = os.path.join(sub, "main.onx")
        with open(main_path, "w", encoding="utf-8") as f:
            f.write(main_source)
        main_uri = pathlib.Path(main_path).as_uri()
        self.assertIn("%20", main_uri)
        client.open(main_uri, main_source, version=1)
        client.diagnostics(main_uri)
        definition = client.definition(main_uri, 3, 18)
        self.assertIn("my%20proj/helper.onx",
                      definition["result"]["uri"])
        self.finish()


class ArabicPositionTest(LspTestCase):
    def test_arabic_and_astral_utf16_positions(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = ("def احسب(قيمة: int) -> int:\n"
                  "    return قيمة + 1\n"
                  "\n"
                  "def main() -> None:\n"
                  "    print(احسب(2))\n"
                  "    y = \"😀مرحبا\" + undefined_name\n"
                  "    print(y)\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        self.assertEqual(len(params["diagnostics"]), 1)
        diag = params["diagnostics"][0]
        line = source.splitlines()[5]
        prefix = line[:line.index("undefined_name")]
        expected = len(prefix.encode("utf-16-le")) // 2
        self.assertEqual(diag["range"]["start"],
                         {"line": 5, "character": expected})
        self.assertEqual(diag["range"]["end"]["character"],
                         expected + len("undefined_name"))
        # Hover/definition on the Arabic call site.
        call_line = source.splitlines()[4]
        char = len(call_line[:call_line.index("احسب") + 2]
                   .encode("utf-16-le")) // 2
        hover = client.hover(uri, 4, char)
        self.assertIn("def احسب(قيمة: int) -> int",
                      hover["result"]["contents"]["value"])
        definition = client.definition(uri, 4, char)
        self.assertEqual(definition["result"]["range"]["start"],
                         {"line": 0, "character": 4})
        self.assertEqual(definition["result"]["range"]["end"],
                         {"line": 0, "character": 8})
        self.finish()

    def test_utf8_negotiation(self):
        client = self.client
        response = client.initialize(root=self.tmp.name,
                                     encodings=["utf-8"])
        self.assertEqual(response["result"]["capabilities"]
                         ["positionEncoding"], "utf-8")
        source = ("def main() -> None:\n"
                  "    y = \"مرحبا\" + undefined_name\n"
                  "    print(y)\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        line = source.splitlines()[1]
        prefix = line[:line.index("undefined_name")]
        expected = len(prefix.encode("utf-8"))
        self.assertEqual(params["diagnostics"][0]["range"]["start"],
                         {"line": 1, "character": expected})
        self.finish()


class MalformedTest(LspTestCase):
    def test_bad_json_then_session_continues(self):
        client = self.client
        client.send_raw(frame(b"{not json"))
        # The parse error is a response with id null.
        deadline = time.monotonic() + 5
        while None not in client.responses:
            client._pump(max(0.1, deadline - time.monotonic()))
        error = client.responses.pop(None)
        self.assertEqual(error["error"]["code"], -32700)
        self.assertIn("ONX-E9001", error["error"]["message"])
        response = client.initialize(root=self.tmp.name)
        self.assertIn("capabilities", response["result"])
        self.finish()

    def test_bad_header_then_session_continues(self):
        client = self.client
        body = json.dumps({"jsonrpc": "2.0", "method": "initialized",
                           "params": {}}).encode()
        client.send_raw(b"garbage header\r\n"
                        b"Content-Length: %d\r\n\r\n" % len(body) + body)
        deadline = time.monotonic() + 5
        while None not in client.responses:
            client._pump(max(0.1, deadline - time.monotonic()))
        self.assertEqual(client.responses.pop(None)["error"]["code"],
                         -32700)
        response = client.initialize(root=self.tmp.name)
        self.assertIn("capabilities", response["result"])
        self.finish()

    def test_malformed_notification_is_logged_not_silent(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        client.notify("textDocument/didOpen",
                      {"textDocument": {"uri": "untitled:x"}})
        message, _i = client.wait_notification("window/logMessage")
        self.assertIn("didOpen", message["params"]["message"])
        self.assertIsNone(client.hover("untitled:x", 0, 0)["result"])
        self.finish()

    def test_framing_units(self):
        # In-process framing: Content-Type tolerated, lowercase
        # header, Arabic body counted in bytes, two messages in
        # one stream, oversized message discarded not fatal.
        first = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"capabilities": {}, "note": "مرحبا"}}
        body = json.dumps(first, ensure_ascii=False).encode("utf-8")
        stream = io.BytesIO(
            b"content-type: application/vscode-jsonrpc; charset=utf-8\r\n"
            b"content-length: %d\r\n\r\n" % len(body) + body
            + frame({"jsonrpc": "2.0", "method": "exit"}))
        out = io.BytesIO()
        server = lsp_module.LspServer(onyx_module, stream, out,
                                      errstream=io.StringIO())
        self.assertEqual(server.read_message(), body)
        second = json.loads(server.read_message().decode("utf-8"))
        self.assertEqual(second["method"], "exit")
        self.assertIsNone(server.read_message())


class UntitledTest(LspTestCase):
    def test_untitled_document(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        self.write("helper.onx",
                   "def inc(n: int) -> int:\n    return n + 1\n")
        uri = "untitled:Untitled-1"
        source = ("import helper\n"
                  "\n"
                  "def main() -> None:\n"
                  "    print(helper.inc(1))\n"
                  "    print(nope)\n")
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        definition = client.definition(uri, 3, 18)
        self.assertTrue(definition["result"]["uri"]
                        .endswith("helper.onx"))
        self.finish()


class ReviewBreaksTest(LspTestCase):
    """Permanent cases for the independent adversarial review
    of the 5.3 preparation: six breaks plus three lighter
    notes.  Each case is the reviewer's reproduction, pinned."""

    def parse_error(self):
        client = self.client
        deadline = time.monotonic() + 5
        while None not in client.responses:
            client._pump(max(0.1, deadline - time.monotonic()))
        return client.responses.pop(None)

    def test_deeply_nested_json_does_not_kill_server(self):
        client = self.client
        client.send_raw(frame(b"[" * 10000 + b"]" * 10000))
        error = self.parse_error()
        self.assertEqual(error["error"]["code"], -32700)
        self.assertIn("ONX-E9001", error["error"]["message"])
        response = client.initialize(root=self.tmp.name)
        self.assertIn("capabilities", response["result"])
        # A lone-surrogate request id is answered, not fatal.
        hover = client.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:x"},
            "position": {"line": 0, "character": 0}},
            request_id="\ud800")
        self.assertIsNone(hover["result"])
        self.finish()

    def test_sibling_diagnostics_ownership_is_refcounted(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + nope\n")
        main = ("import helper\n"
                "def main() -> None:\n"
                "    print(helper.inc(1))\n")
        no_import = "def main() -> None:\n    print(1)\n"
        _mp, main_uri = self.write("main.onx", main)
        _m2, main2_uri = self.write("main2.onx", main)
        client.open(main_uri, main, version=1)
        client.diagnostics(main_uri)
        params, index = client.diagnostics(helper_uri, start=0)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        client.open(main2_uri, main, version=1)
        client.diagnostics(main2_uri, start=index)
        # One importer drops the import: the sibling diagnostics
        # stay, because main2 still imports it broken.
        index = len(client.notifications)
        client.change(main_uri, no_import, version=2)
        client.diagnostics(main_uri, start=index)
        client.barrier()
        helper_notes = [m for m in client.notifications[index:]
                        if m["params"].get("uri") == helper_uri]
        self.assertEqual(helper_notes, [])
        # The second importer drops it too: now they clear.
        index = len(client.notifications)
        client.change(main2_uri, no_import, version=2)
        params, index = client.diagnostics(helper_uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        # Re-import in main, then close the sole importer: the
        # sibling diagnostics clear instead of staying orphaned.
        client.change(main_uri, main, version=3)
        params, index = client.diagnostics(helper_uri, start=index)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        client.notify("textDocument/didClose",
                      {"textDocument": {"uri": main_uri}})
        params, index = client.diagnostics(helper_uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        params, _i = client.diagnostics(main_uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.finish()

    def test_hover_definition_by_context_not_name(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + 1\n")
        source = (
            "import helper\n"                                  # 0
            "from helper import inc as bump\n"                 # 1
            "\n"                                               # 2
            "def name() -> int:\n"                             # 3
            "    return 1\n"                                   # 4
            "\n"                                               # 5
            "def red() -> int:\n"                              # 6
            "    return 2\n"                                   # 7
            "\n"                                               # 8
            "def twice(n: int) -> int:\n"                      # 9
            "    return n + n\n"                               # 10
            "\n"                                               # 11
            "struct Item:\n"                                   # 12
            "    name: str\n"                                  # 13
            "    qty: int\n"                                   # 14
            "\n"                                               # 15
            "enum Color:\n"                                    # 16
            "    red\n"                                        # 17
            "    blue\n"                                       # 18
            "\n"                                               # 19
            "def make() -> Item:\n"                            # 20
            "    item: Item = Item(name=\"x\", qty=name())\n"  # 21
            "    return item\n"                                # 22
            "\n"                                               # 23
            "def shadow_param(twice: int) -> int:\n"           # 24
            "    return twice\n"                               # 25
            "\n"                                               # 26
            "def shadow_module(helper: int) -> int:\n"         # 27
            "    return helper.inc\n"                          # 28
            "\n"                                               # 29
            "def main() -> None:\n"                            # 30
            "    twice = 3\n"                                  # 31
            "    print(twice)\n"                               # 32
            "    print(bump(1))\n"                             # 33
            "    print(Color.red)\n")                          # 34
        _mp, main_uri = self.write("main.onx", source)
        client.open(main_uri, source, version=1)
        client.diagnostics(main_uri)
        lines = source.splitlines()

        def at(line, needle, start=0):
            return line, lines[line].index(needle, start) + 1

        # Declarations and shadowed names: null, never the
        # unrelated top-level definition sharing the spelling.
        for label, (line, char) in {
                "keyword argument name": at(21, "name="),
                "struct field declaration": at(13, "name"),
                "enum variant declaration": at(17, "red"),
                "parameter declaration": at(24, "twice"),
                "shadowed parameter use": at(25, "twice"),
                "module parameter declaration": at(27, "helper"),
                "shadowed module base": at(28, "helper"),
                "shadowed module member": at(28, "inc"),
                "local assignment target": at(31, "twice"),
                "shadowed local use": at(32, "twice"),
        }.items():
            self.assertIsNone(
                client.hover(main_uri, line, char)["result"], label)
            self.assertIsNone(
                client.definition(main_uri, line, char)["result"],
                label)
        # Genuine references still resolve, by context.
        positives = [
            # (position, hover needle, definition uri)
            (at(21, "name()"), "def name() -> int", main_uri),
            (at(21, "Item"), "struct Item:", main_uri),
            (at(21, "Item", 14), "struct Item:", main_uri),
            (at(20, "Item"), "struct Item:", main_uri),
            (at(1, "inc"), "def inc(n: int) -> int", helper_uri),
            (at(33, "bump"), "def inc(n: int) -> int", helper_uri),
            (at(34, "red"), "Color.red", main_uri),
            (at(3, "name"), "def name() -> int", main_uri),
        ]
        for (line, char), needle, uri in positives:
            hover = client.hover(main_uri, line, char)["result"]
            self.assertIsNotNone(hover, (line, char))
            self.assertIn(needle, hover["contents"]["value"])
            definition = client.definition(
                main_uri, line, char)["result"]
            self.assertEqual(definition["uri"], uri, (line, char))
        self.finish()

    def test_uri_percent_decoded_exactly_once(self):
        # A directory literally named a%20b, with a decoy a b.
        for dirname, helper_text in (
                ("a%20b",
                 "def inc(n: int) -> int:\n    return n + 1\n"),
                ("a b",
                 "def inc(n: int) -> int:\n    return n + nope\n")):
            directory = os.path.join(self.tmp.name, dirname)
            os.makedirs(directory)
            with open(os.path.join(directory, "helper.onx"), "w",
                      encoding="utf-8") as f:
                f.write(helper_text)
        main = ("import helper\n"
                "def main() -> None:\n"
                "    print(helper.inc(1))\n")
        main_path = os.path.join(self.tmp.name, "a%20b", "main.onx")
        with open(main_path, "w", encoding="utf-8") as f:
            f.write(main)
        main_uri = pathlib.Path(main_path).as_uri()
        self.assertIn("a%2520b", main_uri)
        self.assertEqual(lsp_module.uri_to_path(main_uri), main_path)
        client = self.client
        client.initialize(root=self.tmp.name)
        client.open(main_uri, main, version=1)
        params, _index = client.diagnostics(main_uri)
        self.assertEqual(params["diagnostics"], [])
        client.barrier()
        decoy = [m for m in client.notifications
                 if m["method"]
                 == "textDocument/publishDiagnostics"
                 and "a%20b" in m["params"]["uri"]
                 and "a%2520b" not in m["params"]["uri"]]
        self.assertEqual(decoy, [])
        definition = client.definition(main_uri, 2, 18)["result"]
        self.assertIn("a%2520b/helper.onx", definition["uri"])
        self.finish()

    def test_range_conversion_does_not_resplit_document(self):
        # 20k comment lines (~2MB): converting 49 diagnostics
        # used to re-split the whole file per diagnostic (~17s).
        source = ("# " + "x" * 98 + "\n") * 20000 \
            + "def main() -> None:\n    print(nope)\n"
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        document = {"uri": "untitled:big", "path": None,
                    "text": source, "version": 1}
        cache = {}
        cached = server._source_for(document, None, cache)
        self.assertIs(server._source_for(document, None, cache),
                      cached)
        started = time.monotonic()
        ranges = [server._range_for(cached, 20002, 11)
                  for _ in range(49)]
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0,
                        f"49 ranges took {elapsed:.2f}s")
        self.assertEqual(ranges[0], {
            "start": {"line": 20001, "character": 10},
            "end": {"line": 20001, "character": 14}})

    def test_definition_into_unopened_bom_sibling(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = ("\ufeffdef inc(n: int) -> int:\n"
                  "    return n + 1\n"
                  "\n"
                  "enum Color:\n"
                  "    red\n"
                  "    blue\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        main = ("import helper\n"
                "def main() -> None:\n"
                "    print(helper.inc(1))\n"
                "    print(helper.Color.red)\n")
        _mp, main_uri = self.write("main.onx", main)
        client.open(main_uri, main, version=1)
        client.diagnostics(main_uri)
        # Unopened sibling: the editor strips the BOM on open,
        # so inc starts at character 4, not 5.
        definition = client.definition(main_uri, 2, 18)["result"]
        self.assertEqual(definition["uri"], helper_uri)
        self.assertEqual(definition["range"], {
            "start": {"line": 0, "character": 4},
            "end": {"line": 0, "character": 7}})
        definition = client.definition(main_uri, 3, 26)["result"]
        self.assertEqual(definition["range"]["start"],
                         {"line": 4, "character": 4})
        # Once the sibling is open, the client sent the BOM as
        # a real character and it counts.
        client.open(helper_uri, helper, version=1)
        client.diagnostics(helper_uri)
        definition = client.definition(main_uri, 2, 18)["result"]
        self.assertEqual(definition["range"]["start"],
                         {"line": 0, "character": 5})
        self.finish()

    def test_conflicting_content_length_ends_session_cleanly(self):
        client = self.client
        # Identical duplicate Content-Length is accepted.
        body = json.dumps({
            "jsonrpc": "2.0", "id": 99, "method": "initialize",
            "params": {"capabilities": {}}}).encode()
        client.send_raw(
            b"Content-Length: %d\r\nContent-Length: %d\r\n\r\n"
            % (len(body), len(body)) + body)
        response = client.wait_response(99)
        self.assertIn("capabilities", response["result"])
        client.notify("initialized", {})
        # Conflicting values: parse error, then a clean end --
        # never a silently desynced session swallowing frames.
        client.send_raw(b"Content-Length: 5\r\n"
                        b"Content-Length: 83\r\n\r\n" + b"x" * 83)
        error = self.parse_error()
        self.assertEqual(error["error"]["code"], -32700)
        self.assertIn("conflicting Content-Length",
                      error["error"]["message"])
        self.assertEqual(client.proc.wait(timeout=2), 1)

    def test_framing_units_conflict_and_header_cap(self):
        # Non-numeric Content-Length (int() would accept 8_3):
        # frame boundary unknowable, session ends after -32700.
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"Content-Length: 8_3\r\n\r\n" + b"x" * 83),
            out, errstream=io.StringIO())
        self.assertIsNone(server.read_message())
        self.assertTrue(server.framing_fatal)
        self.assertIn(b"-32700", out.getvalue())
        # More than MAX_HEADERS headers: malformed, the declared
        # body is consumed, and the next frame reads cleanly.
        body = json.dumps({"jsonrpc": "2.0",
                           "method": "initialized"}).encode()
        headers = b"".join(b"X-H%d: v\r\n" % i for i in range(70))
        stream = io.BytesIO(
            headers + b"Content-Length: %d\r\n\r\n" % len(body)
            + body + frame({"jsonrpc": "2.0", "method": "exit"}))
        out = io.BytesIO()
        server = lsp_module.LspServer(onyx_module, stream, out,
                                      errstream=io.StringIO())
        message = json.loads(server.read_message().decode("utf-8"))
        self.assertEqual(message["method"], "exit")
        self.assertIn(b"too many headers", out.getvalue())

    def test_cancel_bool_float_and_list_ids_cancel_nothing(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        for bad_id in (True, 1.0, [1], {"id": 1}, None):
            client.notify("$/cancelRequest", {"id": bad_id})
        hover = client.request("textDocument/hover", {
            "textDocument": {"uri": "untitled:x"},
            "position": {"line": 0, "character": 0}}, request_id=1)
        self.assertIsNone(hover["result"])
        self.finish()

    def test_unknown_only_position_encoding_refused(self):
        client = self.client
        response = client.initialize(root=self.tmp.name,
                                     encodings=["utf-99"])
        self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("ONX-E9001", response["error"]["message"])
        # Still uninitialized: retry with a supported encoding.
        response = client.initialize(root=self.tmp.name,
                                     encodings=["utf-8"])
        self.assertEqual(response["result"]["capabilities"]
                         ["positionEncoding"], "utf-8")
        self.finish()


class SecondReviewBreaksTest(LspTestCase):
    """Permanent cases for the second independent adversarial
    review of the 5.3 preparation: five breaks, each pinned
    with the reviewer's reproduction."""

    def parse_error(self):
        client = self.client
        deadline = time.monotonic() + 5
        while None not in client.responses:
            client._pump(max(0.1, deadline - time.monotonic()))
        return client.responses.pop(None)

    def test_many_digit_content_length_does_not_kill_server(self):
        client = self.client
        # 5000 zeros then a 2 is a 2-byte body: int() on the
        # whole digit string used to raise ValueError (Python's
        # digit limit) and kill the server with a traceback.
        client.send_raw(b"Content-Length: " + b"0" * 5000
                        + b"2\r\n\r\n{}")
        error = self.parse_error()
        self.assertEqual(error["error"]["code"], -32600)
        response = client.initialize(root=self.tmp.name)
        self.assertIn("capabilities", response["result"])
        # A genuinely astronomical length: parse error, then a
        # clean end -- no traceback, no desynced session.
        client.send_raw(b"Content-Length: " + b"9" * 5000
                        + b"\r\n\r\n{}")
        error = self.parse_error()
        self.assertEqual(error["error"]["code"], -32700)
        self.assertIn("ONX-E9001", error["error"]["message"])
        self.assertEqual(client.proc.wait(timeout=2), 1)

    def test_malformed_header_huge_length_ends_cleanly(self):
        client = self.client
        # Malformed header line + over-limit declared length +
        # a short body + a valid initialize frame: the old code
        # claimed "server continues" without consuming the
        # declared body, then read the body and the initialize
        # frame as headers and swallowed it.  Now the session
        # ends cleanly after the parse error.
        client.send_raw(
            b"garbage header\r\n"
            b"Content-Length: %d\r\n\r\n{}"
            % (lsp_module.MAX_MESSAGE_BYTES + 1)
            + frame({"jsonrpc": "2.0", "id": 77,
                     "method": "initialize",
                     "params": {"capabilities": {}}}))
        error = self.parse_error()
        self.assertEqual(error["error"]["code"], -32700)
        self.assertIn("ONX-E9001", error["error"]["message"])
        self.assertEqual(client.proc.wait(timeout=2), 1)
        self.assertNotIn(77, client.responses)

    def test_framing_units_many_digits_and_missing_length(self):
        def server_for(stream):
            out = io.BytesIO()
            return lsp_module.LspServer(
                onyx_module, stream, out,
                errstream=io.StringIO()), out

        # Leading zeros, and duplicate headers that differ only
        # in leading zeros, are the small number they spell.
        stream = io.BytesIO(
            b"Content-Length: " + b"0" * 5000 + b"2\r\n"
            b"Content-Length: 2\r\n\r\n{}"
            + frame({"jsonrpc": "2.0", "method": "exit"}))
        server, _out = server_for(stream)
        self.assertEqual(server.read_message(), b"{}")
        self.assertEqual(
            json.loads(server.read_message().decode("utf-8"))
            ["method"], "exit")
        # Astronomical digit string: fatal, answered, no raise.
        server, out = server_for(io.BytesIO(
            b"Content-Length: " + b"9" * 5000 + b"\r\n\r\n{}"))
        self.assertIsNone(server.read_message())
        self.assertTrue(server.framing_fatal)
        self.assertIn(b"-32700", out.getvalue())
        # No Content-Length at all: the boundary is unknowable,
        # so the session ends cleanly instead of desyncing.
        server, out = server_for(io.BytesIO(
            b"garbage header\r\n\r\n{}"
            + frame({"jsonrpc": "2.0", "method": "exit"})))
        self.assertIsNone(server.read_message())
        self.assertTrue(server.framing_fatal)
        self.assertIn(b"-32700", out.getvalue())

    def test_struct_annotation_and_from_import_enum(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write(
            "helper.onx",
            "struct Item:\n"          # 0
            "    qty: int\n"          # 1
            "\n"                      # 2
            "enum Color:\n"           # 3
            "    red\n"               # 4
            "    blue\n"              # 5
            "\n"                      # 6
            "def inc(n: int) -> int:\n"  # 7
            "    return n + 1\n")
        source = (
            "import helper\n"                     # 0
            "from helper import Color\n"          # 1
            "from helper import Color as Hue\n"   # 2
            "\n"                                  # 3
            "struct Item:\n"                      # 4
            "    qty: int\n"                     # 5
            "\n"                                  # 6
            "struct Box:\n"                       # 7
            "    helper: int\n"                  # 8
            "    item: helper.Item\n"            # 9
            "    Item: Item\n"                   # 10
            "    Color: Color\n"                 # 11
            "    items: list[helper.Item]\n"     # 12
            "\n"                                  # 13
            "def main() -> None:\n"               # 14
            "    print(Color.red)\n"             # 15
            "    print(Hue.red)\n"               # 16
            "    print(helper.inc(1))\n")        # 17
        _mp, main_uri = self.write("main.onx", source)
        client.open(main_uri, source, version=1)
        params, _index = client.diagnostics(main_uri)
        self.assertEqual(params["diagnostics"], [])
        lines = source.splitlines()

        def at(line, needle, start=0):
            return line, lines[line].index(needle, start) + 1

        # Field declarations themselves still answer null.
        for label, (line, char) in {
                "helper field declaration": at(8, "helper"),
                "Item field declaration": at(10, "Item"),
                "Color field declaration": at(11, "Color"),
        }.items():
            self.assertIsNone(
                client.hover(main_uri, line, char)["result"], label)
            self.assertIsNone(
                client.definition(main_uri, line, char)["result"],
                label)
        # Annotations are evaluated in module scope: the field
        # named helper does not shadow the module, and a field
        # named Item/Color does not shadow the type.
        positives = [
            (at(9, "helper"), "module helper.onx", helper_uri, 0),
            (at(9, "Item"), "struct Item:", helper_uri, 0),
            (at(10, "Item", 10), "struct Item:", main_uri, 4),
            (at(11, "Color", 10), "enum Color:", helper_uri, 3),
            (at(12, "helper"), "module helper.onx", helper_uri, 0),
            (at(12, "Item"), "struct Item:", helper_uri, 0),
            (at(15, "Color"), "enum Color:", helper_uri, 3),
            # From-imported enum variants, plain and aliased:
            # Color.red used to answer null while
            # helper.Color.red resolved.
            (at(15, "red"), "Color.red", helper_uri, 4),
            (at(16, "red"), "Color.red", helper_uri, 4),
        ]
        for (line, char), needle, uri, def_line in positives:
            hover = client.hover(main_uri, line, char)["result"]
            self.assertIsNotNone(hover, (line, char))
            self.assertIn(needle, hover["contents"]["value"])
            definition = client.definition(
                main_uri, line, char)["result"]
            self.assertEqual(definition["uri"], uri, (line, char))
            self.assertEqual(
                definition["range"]["start"]["line"], def_line,
                (line, char))
        self.finish()

    def test_nfkc_definition_range_and_hover(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = (
            "def ﬁ(n: int) -> int:\n"        # 0
            "    return n + 1\n"             # 1
            "\n"                             # 2
            "def ｉｎｃ(n: int) -> int:\n"   # 3
            "    return n + 2\n"             # 4
            "\n"                             # 5
            "def xﬁ(n: int) -> int:\n"       # 6
            "    return n + 3\n"             # 7
            "\n"                             # 8
            "def main() -> None:\n"          # 9
            "    print(fi(1) + inc(2) + xfi(3))\n")  # 10
        _mp, main_uri = self.write("main.onx", source)
        client.open(main_uri, source, version=1)
        params, _index = client.diagnostics(main_uri)
        self.assertEqual(params["diagnostics"], [])
        lines = source.splitlines()

        def at(line, needle):
            return line, lines[line].index(needle) + 1

        # The definition range is the raw name as written
        # (ﬁ is one character, ｉｎｃ three, xﬁ two), never a
        # range over the first characters of the line measured
        # with the normalized spelling, and hover shows the
        # spelling in the file.
        for call, hover_needle, expected in [
                ("fi(1)", "def ﬁ(", (0, 4, 5)),
                ("inc(2)", "def ｉｎｃ(", (3, 4, 7)),
                ("xfi(3)", "def xﬁ(", (6, 4, 6))]:
            line, char = at(10, call)
            hover = client.hover(main_uri, line, char)["result"]
            self.assertIsNotNone(hover, call)
            self.assertIn(hover_needle, hover["contents"]["value"])
            definition = client.definition(
                main_uri, line, char)["result"]
            self.assertEqual(definition["uri"], main_uri)
            self.assertEqual(
                (definition["range"]["start"]["line"],
                 definition["range"]["start"]["character"],
                 definition["range"]["end"]["character"]),
                expected, call)
        # On the definition name itself, too.
        definition = client.definition(main_uri, 0, 4)["result"]
        self.assertEqual(
            (definition["range"]["start"]["character"],
             definition["range"]["end"]["character"]), (4, 5))
        self.finish()

    def test_long_arabic_line_range_conversion(self):
        # One line: 300k Arabic characters, then 49 unknown
        # names.  Converting each diagnostic used to re-count
        # the whole line prefix character by character in
        # Python (~5s of publishing for the batch).
        positions = []
        line = "ع" * 300000
        for i in range(49):
            line += "; "
            positions.append(len(line))
            line += f"unknown_{i}"
        source = line + "\n"
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        document = {"uri": "untitled:long", "path": None,
                    "text": source, "version": 1}
        cached = server._source_for(document, None, {})
        started = time.monotonic()
        ranges = [server._range_for(cached, 1, scalar + 1)
                  for scalar in positions]
        # A second pass in reverse order reuses the checkpoints.
        reversed_ranges = [
            server._range_for(cached, 1, scalar + 1)
            for scalar in reversed(positions)]
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0,
                        f"98 ranges took {elapsed:.2f}s")
        for i, (scalar, result) in enumerate(
                zip(positions, ranges)):
            self.assertEqual(
                result["start"],
                {"line": 0, "character": scalar}, i)
            self.assertEqual(
                result["end"]["character"],
                scalar + len(f"unknown_{i}"), i)
        self.assertEqual(reversed_ranges, ranges[::-1])
        # The fast unit conversions agree with the per-character
        # count on astral, Arabic, combining and lone-surrogate
        # text, in every negotiated encoding.
        text = "a😀مرحبا\u064b\ud800x\udc80"
        for encoding in ("utf-16", "utf-8", "utf-32"):
            widths = [lsp_module._char_units(ch, encoding)
                      for ch in text]
            self.assertEqual(
                lsp_module.units_len(text, encoding), sum(widths),
                encoding)
            for units in range(sum(widths) + 3):
                total = 0
                expected = len(text)
                for index, width in enumerate(widths):
                    if total + width > units:
                        expected = index
                        break
                    total += width
                self.assertEqual(
                    lsp_module.scalar_index_from_units(
                        text, units, encoding),
                    expected, (encoding, units))

    def test_non_string_root_path_ignored(self):
        client = self.client
        _hp, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + 1\n")
        # rootPath: 123 used to be stored as the root, after
        # which an untitled document importing a sibling lost
        # its diagnostics to a TypeError and hover answered
        # -32603.  It is ignored; the cwd root applies.
        response = client.request("initialize", {
            "capabilities": {}, "rootPath": 123})
        self.assertIn("capabilities", response["result"])
        client.notify("initialized", {})
        uri = "untitled:Untitled-1"
        source = ("import helper\n"
                  "def main() -> None:\n"
                  "    print(helper.inc(1))\n"
                  "    print(nope)\n")
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        hover = client.hover(uri, 2, 18)
        self.assertNotIn("error", hover)
        self.assertIn("def inc", hover["result"]
                      ["contents"]["value"])
        definition = client.definition(uri, 2, 18)["result"]
        self.assertEqual(definition["uri"], helper_uri)
        self.finish()
        # Every non-string shape is ignored; a string is kept.
        for bad in (123, 1.5, True, [], {}):
            server = lsp_module.LspServer(
                onyx_module, io.BytesIO(), io.BytesIO(),
                errstream=io.StringIO())
            server._initialize(1, {"capabilities": {},
                                   "rootPath": bad})
            self.assertIsNone(server.root_path, bad)
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        server._initialize(1, {"capabilities": {},
                               "rootPath": self.tmp.name})
        self.assertEqual(server.root_path, self.tmp.name)


class ThirdReviewBreaksTest(LspTestCase):
    """Permanent cases for the third independent adversarial
    review of the 5.3 preparation: five breaks, each pinned
    with the reviewer's reproduction."""

    def test_hover_definition_inside_ui_action(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # The reviewer's exact file: next_count(count) inside
        # action increment used to answer null for both,
        # because lexing the ui-extracted source blanked the
        # whole ui block.
        counter = os.path.join(ROOT, "examples", "counter.onx")
        with open(counter, encoding="utf-8") as f:
            source = f.read()
        uri = pathlib.Path(counter).as_uri()
        client.open(uri, source, version=1)
        client.diagnostics(uri)
        lines = source.splitlines()

        # Locate lines by content, never by hardcoded number:
        # the example grows (full-discovery error 2026-12-31:
        # a new requires + comment + assert shifted every ui
        # line by 4 and the pinned numbers pointed at text
        # lines with no next_count on them).
        def find(needle):
            matches = [i for i, text in enumerate(lines)
                       if needle in text]
            self.assertEqual(len(matches), 1, needle)
            return matches[0]

        def at(line, needle):
            return line, lines[line].index(needle) + 1

        call_line = find("count = next_count(count)")
        def_line = find("def next_count")
        action_line = find("action increment:")
        hover = client.hover(
            uri, *at(call_line, "next_count"))["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def next_count(n: int) -> int",
                      hover["contents"]["value"])
        self.assertIn("requires n >= 0", hover["contents"]["value"])
        definition = client.definition(
            uri, *at(call_line, "next_count"))["result"]
        self.assertEqual(definition["uri"], uri)
        self.assertEqual(
            (definition["range"]["start"]["line"],
             definition["range"]["start"]["character"],
             definition["range"]["end"]["character"]),
            (def_line, 4, 14))
        # on_click=increment and the action declaration itself
        # resolve to the action, never to a function.
        for line, char in (at(find("on_click=increment"),
                              "increment"),
                           at(action_line, "increment")):
            hover = client.hover(uri, line, char)["result"]
            self.assertIsNotNone(hover, (line, char))
            self.assertIn("action increment:",
                          hover["contents"]["value"])
            definition = client.definition(
                uri, line, char)["result"]
            self.assertEqual(definition["uri"], uri)
            self.assertEqual(
                (definition["range"]["start"]["line"],
                 definition["range"]["start"]["character"]),
                (action_line, 11), (line, char))
        # The state variable is a variable: null, as declared
        # for locals, in both its assignment and its use.
        for line, char in (at(call_line, "count ="),
                           at(call_line, "count)")):
            self.assertIsNone(
                client.hover(uri, line, char)["result"],
                (line, char))
            self.assertIsNone(
                client.definition(uri, line, char)["result"],
                (line, char))
        self.finish()

    def test_match_lambda_and_broken_file_binding_contexts(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        _hp, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + 1\n")
        source = (
            "import helper\n"                              # 0
            "def inc(n: int) -> int:\n"                    # 1
            "    return n + 1\n"                           # 2
            "\n"                                           # 3
            "enum Color:\n"                                # 4
            "    red\n"                                   # 5
            "    blue\n"                                  # 6
            "\n"                                           # 7
            "def first_token(inc: int) -> int:\n"          # 8
            "    inc + 1\n"                               # 9
            "    return inc\n"                            # 10
            "\n"                                           # 11
            "def main() -> None:\n"                        # 12
            "    x = 1\n"                                 # 13
            "    match x:\n"                              # 14
            "        case inc:\n"                         # 15
            "            print(inc)\n"                     # 16
            "        case helper:\n"                      # 17
            "            print(helper)\n"                  # 18
            "        case ok(inc):\n"                     # 19
            "            print(inc)\n"                     # 20
            "        case Color.red:\n"                   # 21
            "            print(Color.red)\n"               # 22
            "    f = lambda inc: inc + 1\n"               # 23
            "    g = lambda inc: (inc + 1)\n"             # 24
            "    h = lambda inc: inc(1)\n"                # 25
            "    print((lambda inc: inc)(1) + inc(2))\n"  # 26
            "    print(helper.inc(1))\n")                  # 27
        _mp, main_uri = self.write("main.onx", source)
        client.open(main_uri, source, version=1)
        client.diagnostics(main_uri)
        lines = source.splitlines()

        def at(line, needle, start=0):
            return line, lines[line].index(needle, start) + 1

        # Binding declarations and their uses: null, never the
        # unrelated definition/module sharing the spelling.
        for label, (line, char) in {
                "first token shadowed by parameter": at(9, "inc"),
                "match binding inc": at(15, "inc"),
                "match-bound use inc": at(16, "inc"),
                "match binding helper": at(17, "helper"),
                "match-bound use helper": at(18, "helper"),
                "ok() binding inc": at(19, "inc"),
                "ok-bound use inc": at(20, "inc"),
                "lambda body inc": at(23, "inc +"),
                "lambda parenthesized inc": at(24, "inc +"),
                "lambda call inc": at(25, "inc("),
                "lambda parameter inc": at(23, "inc:"),
        }.items():
            self.assertIsNone(
                client.hover(main_uri, line, char)["result"], label)
            self.assertIsNone(
                client.definition(main_uri, line, char)["result"],
                label)
        # Genuine references around them still resolve: the
        # enum pattern, the name after the lambda on the same
        # line, and the module call.
        positives = [
            (at(21, "Color"), "enum Color:", main_uri),
            (at(21, "red"), "Color.red", main_uri),
            (at(26, "inc(2)"), "def inc(n: int) -> int", main_uri),
            (at(27, "inc"), "def inc(n: int) -> int", helper_uri),
        ]
        for (line, char), needle, uri in positives:
            hover = client.hover(main_uri, line, char)["result"]
            self.assertIsNotNone(hover, (line, char))
            self.assertIn(needle, hover["contents"]["value"])
            definition = client.definition(
                main_uri, line, char)["result"]
            self.assertEqual(definition["uri"], uri, (line, char))

        # A syntax error later in the file does not resurrect
        # the shadowed module: helper is a parameter here.
        broken = (
            "import helper\n"                              # 0
            "def inc(n: int) -> int:\n"                    # 1
            "    return n + 1\n"                           # 2
            "\n"                                           # 3
            "def f(helper: int) -> int:\n"                 # 4
            "    return helper.inc(1)\n"                   # 5
            "\n"                                           # 6
            "def main() -> None:\n"                        # 7
            "    print(inc(1))\n"                         # 8
            "\n"                                           # 9
            "def broken(:\n")                              # 10
        _bp, broken_uri = self.write("broken.onx", broken)
        client.open(broken_uri, broken, version=1)
        params, _index = client.diagnostics(broken_uri)
        self.assertTrue(params["diagnostics"])
        blines = broken.splitlines()
        for needle in ("helper.inc", "inc(1)"):
            char = blines[5].index(needle) + 1
            self.assertIsNone(
                client.hover(broken_uri, 5, char)["result"], needle)
            self.assertIsNone(
                client.definition(broken_uri, 5, char)["result"],
                needle)
        # A genuine reference in the same broken file resolves.
        char = blines[8].index("inc(1)") + 1
        hover = client.hover(broken_uri, 8, char)["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        self.finish()

    def test_malformed_uri_keeps_diagnostics(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = ("def inc(n: int) -> int:\n"      # 0
                  "    return n + 1\n"             # 1
                  "\n"                             # 2
                  "def main() -> None:\n"          # 3
                  "    print(inc(1))\n"           # 4
                  "    print(nope)\n")             # 5
        # %00 and a lone surrogate in the URI used to lose the
        # document's diagnostics entirely (embedded null byte /
        # UnicodeEncodeError) and answer hover -32603.  The
        # document is pathless, like untitled:, and everything
        # publishes and resolves under the client's own URI.
        for uri in ("file://" + self.tmp.name + "/a%00b.onx",
                    "file://" + self.tmp.name + "/\ud800.onx"):
            client.open(uri, source, version=1)
            params, _index = client.diagnostics(uri)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                ["ONX-E2001"], repr(uri))
            hover = client.hover(uri, 4, 11)
            self.assertNotIn("error", hover, repr(uri))
            self.assertIn("def inc(n: int) -> int",
                          hover["result"]["contents"]["value"])
            definition = client.definition(uri, 4, 11)["result"]
            self.assertEqual(definition["uri"], uri)
            self.assertEqual(
                definition["range"]["start"],
                {"line": 0, "character": 4})
            client.notify("textDocument/didClose",
                          {"textDocument": {"uri": uri}})
            client.diagnostics(uri)
        self.finish()

    @unittest.skipIf(
        sys.platform == "win32",
        "Windows refuses to delete a running process's cwd, "
        "so the deleted-cwd state cannot be set up there")
    def test_deleted_server_cwd_keeps_diagnostics(self):
        # The server's working directory deleted under it:
        # os.getcwd() used to raise inside analysis, losing an
        # untitled document's diagnostics and answering hover
        # -32603.  It publishes the explicit missing-module
        # diagnostic instead.
        sub = os.path.join(self.tmp.name, "gone")
        os.makedirs(sub)
        client = LspClient(cwd=sub)
        self.addCleanup(client.close)
        os.rmdir(sub)
        client.initialize()
        uri = "untitled:Untitled-1"
        source = ("import helper\n"
                  "def main() -> None:\n"
                  "    print(helper.inc(1))\n")
        client.open(uri, source, version=1)
        params, _index = client.diagnostics(uri)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E5001"])
        hover = client.hover(uri, 2, 18)
        self.assertNotIn("error", hover)
        self.assertIsNone(hover["result"])
        _response, code, elapsed = client.shutdown_and_exit()
        self.assertEqual(code, 0)
        self.assertLess(elapsed, 2)

    def test_workspace_folders_root_selection(self):
        # A non-file rootUri must not shadow valid
        # workspaceFolders, and a malformed first folder must
        # not hide a valid one after it.  The workspace is a
        # subdirectory, so the server cwd cannot resolve the
        # import by accident.
        workspace = os.path.join(self.tmp.name, "ws")
        os.makedirs(workspace)
        with open(os.path.join(workspace, "helper.onx"), "w",
                  encoding="utf-8") as f:
            f.write("def inc(n: int) -> int:\n    return n + 1\n")
        workspace_uri = pathlib.Path(workspace).as_uri()
        source = ("import helper\n"
                  "def main() -> None:\n"
                  "    print(helper.inc(1))\n")
        cases = [
            {"rootUri": "untitled:x",
             "workspaceFolders": [{"uri": workspace_uri,
                                   "name": "ws"}]},
            {"rootUri": None,
             "workspaceFolders": [None, {"uri": 123, "name": "bad"},
                                  {"uri": workspace_uri,
                                   "name": "ws"}]},
            {"rootUri": "file://" + self.tmp.name + "/a%00b",
             "workspaceFolders": [{"uri": workspace_uri,
                                   "name": "ws"}]},
        ]
        for extra in cases:
            client = LspClient(cwd=self.tmp.name)
            self.addCleanup(client.close)
            params = {"capabilities": {}}
            params.update(extra)
            response = client.request("initialize", params)
            self.assertIn("capabilities", response["result"], extra)
            client.notify("initialized", {})
            uri = "untitled:Untitled-1"
            client.open(uri, source, version=1)
            diag_params, _index = client.diagnostics(uri)
            self.assertEqual(diag_params["diagnostics"], [], extra)
            definition = client.definition(uri, 2, 18)["result"]
            self.assertIsNotNone(definition, extra)
            self.assertTrue(
                definition["uri"].endswith("ws/helper.onx"), extra)
            _response, code, _elapsed = client.shutdown_and_exit()
            self.assertEqual(code, 0, extra)

    def test_many_errors_shutdown_within_two_seconds(self):
        # 2000 lines, every one an unknown name: publishing
        # used to take seconds (per-error fix-family
        # classification, then collecting all 2000), and a
        # shutdown queued behind the open took 3.83s, over
        # the 2s acceptance bound.  Classification is cached
        # by template and collection is bounded, with the
        # truncation count declared a lower bound.
        client = self.client
        client.initialize(root=self.tmp.name)
        source = "def main() -> None:\n" + "".join(
            f"    print(undefined_{i})\n" for i in range(2000))
        _path, uri = self.write("main.onx", source)
        started = time.monotonic()
        client.open(uri, source, version=1)
        _response, code, _elapsed = client.shutdown_and_exit(
            timeout=10)
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0)
        self.assertLess(
            elapsed, 2,
            f"open+shutdown behind 2000 errors took {elapsed:.2f}s")
        published = [
            m["params"] for m in client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published)
        diagnostics = published[-1]["diagnostics"]
        self.assertEqual(len(diagnostics), 50)
        self.assertEqual(diagnostics[0]["code"], "ONX-E2001")
        self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
        self.assertIn("at least", diagnostics[-1]["message"])


class FourthReviewBreaksTest(LspTestCase):
    """Permanent cases for the fourth independent adversarial
    review of the 5.3 preparation: three breaks, each pinned
    with the reviewer's reproduction."""

    def write_in(self, subdir, name, text):
        directory = os.path.join(self.tmp.name, subdir)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path, pathlib.Path(path).as_uri()

    def latest(self, uri):
        """Diagnostics of the newest publish for `uri`."""
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return published[-1]

    def test_import_cycle_published_on_opened_member(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # a <-> b, opening a: the cycle diagnostic is
        # attributed to b's closing import, and a used to get
        # an empty publishDiagnostics -- the cycle looked
        # lost from the file the user opened.  It now also
        # publishes on a's own import; b's copy stays.
        a_source = ("import b\n"
                    "def main() -> None:\n"
                    "    print(unknown_name)\n")
        _ap, a_uri = self.write_in("pair", "a.onx", a_source)
        _bp, b_uri = self.write_in("pair", "b.onx", "import a\n")
        client.open(a_uri, a_source, version=1)
        client.barrier()
        for uri in (a_uri, b_uri):
            diagnostics = self.latest(uri)
            self.assertEqual([d["code"] for d in diagnostics],
                             ["ONX-E5002"], uri)
            self.assertEqual(diagnostics[0]["range"]["start"],
                             {"line": 0, "character": 0}, uri)
            self.assertIn("a.onx -> b.onx -> a.onx",
                          diagnostics[0]["message"], uri)
        # Opening b after a keeps the diagnostic on both, and
        # breaking the cycle in a clears both copies instead
        # of leaving the member copy orphaned.
        client.open(b_uri, "import a\n", version=1)
        client.barrier()
        self.assertEqual([d["code"] for d in self.latest(b_uri)],
                         ["ONX-E5002"])
        client.change(a_uri,
                      "def main() -> None:\n    print(1)\n",
                      version=2)
        client.barrier()
        self.assertEqual(self.latest(a_uri), [])
        self.assertEqual(self.latest(b_uri), [])

        # A three-file cycle entered at the middle member:
        # q -> r -> p -> q publishes on q (opened) and on r
        # (the canonical closing import), never empty on q.
        self.write_in("triple", "p.onx", "import q\n")
        q_source = "import r\n"
        _qp, q_uri = self.write_in("triple", "q.onx", q_source)
        _rp, r_uri = self.write_in("triple", "r.onx", "import p\n")
        client.open(q_uri, q_source, version=1)
        client.barrier()
        for uri in (q_uri, r_uri):
            self.assertEqual(
                [d["code"] for d in self.latest(uri)],
                ["ONX-E5002"], uri)

        # A from-import cycle entered at f likewise shows on f.
        f_source = ("from g import fg\n"
                    "def ff() -> int:\n"
                    "    return 1\n"
                    "def main() -> None:\n"
                    "    print(fg())\n")
        _fp, f_uri = self.write_in("fromcycle", "f.onx", f_source)
        self.write_in("fromcycle", "g.onx",
                      "from f import ff\n"
                      "def fg() -> int:\n"
                      "    return ff()\n")
        client.open(f_uri, f_source, version=1)
        client.barrier()
        self.assertIn("ONX-E5002",
                      [d["code"] for d in self.latest(f_uri)])

        # An importer outside the cycle is not a member: it
        # stays empty and the diagnostic stays on the
        # canonical closing sibling, exactly as before.
        main_source = ("import m\n"
                       "def main() -> None:\n"
                       "    print(1)\n")
        _mp, main_uri = self.write_in("outside", "main.onx",
                                      main_source)
        self.write_in("outside", "m.onx", "import n\n")
        _np, n_uri = self.write_in("outside", "n.onx",
                                   "import m\n")
        client.open(main_uri, main_source, version=1)
        client.barrier()
        self.assertEqual(self.latest(main_uri), [])
        self.assertEqual([d["code"] for d in self.latest(n_uri)],
                         ["ONX-E5002"])
        self.finish()

    def test_raw_nul_hover_definition_not_protocol_error(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # A raw NUL anywhere -- comment, code, string literal,
        # before everything -- used to answer every hover and
        # definition in the document with -32603, even on a
        # genuine call far from the NUL (the frontend Lexer
        # rejects NUL in its constructor, outside the partial-
        # token try).  The diagnostic publishes, and the call
        # resolves like any other broken file.
        body = ("def inc(n: int) -> int:\n"          # 0
                "    return n + 1\n"                 # 1
                "def main() -> None:\n"              # 2
                "    print(inc(1))\n")               # 3
        variants = {
            "nul_comment.onx": body + "# \x00 comment\n",
            "nul_code.onx": body + "\x00\n",
            "nul_string.onx": body + '    print("a\x00b")\n',
            "nul_first.onx": "\x00\n" + body,
        }
        for name, source in variants.items():
            _path, uri = self.write(name, source)
            client.open(uri, source, version=1)
            params, _index = client.diagnostics(uri)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                ["ONX-E0004"], name)
            line = source.splitlines().index(
                "    print(inc(1))")
            hover = client.hover(uri, line, 11)
            self.assertNotIn("error", hover, name)
            self.assertIn("def inc(n: int) -> int",
                          hover["result"]["contents"]["value"],
                          name)
            definition = client.definition(uri, line, 11)
            self.assertNotIn("error", definition, name)
            self.assertEqual(definition["result"]["uri"], uri,
                             name)
            self.assertEqual(
                definition["result"]["range"]["start"],
                {"line": line - 3, "character": 4}, name)
            # A builtin in the same document: null, no error.
            builtin = client.hover(uri, line, 5)
            self.assertNotIn("error", builtin, name)
            self.assertIsNone(builtin["result"], name)

        # The NUL in an imported sibling does not poison
        # hover/definition from the importer either.
        _hp, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n"
            "    return n + 1\n"
            "# \x00\n")
        main_source = ("import helper\n"
                       "def main() -> None:\n"
                       "    print(helper.inc(1))\n")
        _mp, main_uri = self.write("main.onx", main_source)
        client.open(main_uri, main_source, version=1)
        client.barrier()
        hover = client.hover(main_uri, 2, 18)
        self.assertNotIn("error", hover)
        self.assertIn("def inc(n: int) -> int",
                      hover["result"]["contents"]["value"])
        definition = client.definition(main_uri, 2, 18)
        self.assertNotIn("error", definition)
        self.assertEqual(definition["result"]["uri"], helper_uri)
        self.finish()

    def test_truncation_data_reaches_lsp_client(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # Ordinary truncation (51 errors): the ONX-W8003
        # message was right but its structured data never
        # reached the client -- the LSP conversion dropped
        # diag.data for every diagnostic.
        source = "def main() -> None:\n" + "".join(
            f"    print(undefined_{i})\n" for i in range(51))
        _path, uri = self.write("many.onx", source)
        client.open(uri, source, version=1)
        params, index = client.diagnostics(uri)
        diagnostics = params["diagnostics"]
        self.assertEqual(len(diagnostics), 50)
        self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
        self.assertEqual(diagnostics[-1]["data"]["shown"], 49)
        self.assertEqual(diagnostics[-1]["data"]["dropped"], 2)
        self.assertNotIn("at_least", diagnostics[-1]["data"])
        # An ordinary diagnostic's declared data rides along
        # too, exactly as `onx check --format json` shows it.
        self.assertEqual(diagnostics[0]["data"]["name"],
                         "undefined_0")

        # Past the collection bound the at-least count is in
        # the data as well as in the message.
        source = "def main() -> None:\n" + "".join(
            f"    print(undefined_{i})\n" for i in range(1001))
        client.change(uri, source, version=2)
        params, index = client.diagnostics(uri, start=index)
        diagnostics = params["diagnostics"]
        self.assertEqual(len(diagnostics), 50)
        self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
        self.assertIn("at least", diagnostics[-1]["message"])
        self.assertEqual(diagnostics[-1]["data"]["shown"], 49)
        self.assertEqual(diagnostics[-1]["data"]["dropped"], 951)
        self.assertIs(diagnostics[-1]["data"]["at_least"], True)
        self.finish()


class FifthReviewBreaksTest(LspTestCase):
    """Permanent cases for the fifth independent adversarial
    review of the 5.3 preparation: two breaks, each pinned
    with the reviewer's reproduction."""

    def write_in(self, subdir, name, text):
        directory = os.path.join(self.tmp.name, subdir)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path, pathlib.Path(path).as_uri()

    def latest(self, uri):
        """Diagnostics of the newest publish for `uri`."""
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return published[-1]

    def test_nul_in_imported_module_published_on_module(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # helper.onx has a raw NUL in a comment on its first
        # line; opening only the importer used to publish
        # ONX-E0004 on main.onx itself at helper's position
        # (line 0, character 7) and nothing on helper.onx:
        # extract_ui rejects NUL before the lexer runs, and
        # that error carried no file, which downstream means
        # "the entry file".  It now publishes on the module.
        _hp, helper_uri = self.write_in(
            "direct", "helper.onx",
            "# docs \x00 here\n"
            "def inc(x: int) -> int:\n"
            "    return x + 1\n")
        main_source = ("import helper\n"
                       "def main() -> None:\n"
                       "    print(helper.inc(1))\n")
        _mp, main_uri = self.write_in("direct", "main.onx",
                                      main_source)
        client.open(main_uri, main_source, version=1)
        client.barrier()
        self.assertEqual(self.latest(main_uri), [])
        diagnostics = self.latest(helper_uri)
        self.assertEqual([d["code"] for d in diagnostics],
                         ["ONX-E0004"])
        self.assertEqual(diagnostics[0]["range"]["start"],
                         {"line": 0, "character": 7})

        # A NUL deep in the helper (past the importer's own
        # end) and a nested chain main -> a -> b with the
        # NUL in b: the diagnostic stays on b at b's own
        # line, never clamped onto main.
        self.write_in("nested", "b.onx",
                      "\n" * 20 + "# \x00\n"
                      "def inc(x: int) -> int:\n"
                      "    return x + 1\n")
        self.write_in("nested", "a.onx",
                      "import b\n"
                      "def inc(x: int) -> int:\n"
                      "    return b.inc(x)\n")
        nested_main = ("import a\n"
                       "def main() -> None:\n"
                       "    print(a.inc(1))\n")
        _mp, nested_uri = self.write_in("nested", "main.onx",
                                        nested_main)
        b_uri = pathlib.Path(os.path.join(
            self.tmp.name, "nested", "b.onx")).as_uri()
        client.open(nested_uri, nested_main, version=1)
        client.barrier()
        self.assertEqual(self.latest(nested_uri), [])
        diagnostics = self.latest(b_uri)
        self.assertEqual([d["code"] for d in diagnostics],
                         ["ONX-E0004"])
        self.assertEqual(diagnostics[0]["range"]["start"],
                         {"line": 20, "character": 2})

        # The helper open with unsaved NUL text: exactly one
        # copy on the helper (its own analysis and the
        # importer's agree), none on the importer.
        clean_helper = ("def inc(x: int) -> int:\n"
                        "    return x + 1\n")
        _hp, open_helper_uri = self.write_in(
            "open", "helper.onx", clean_helper)
        _mp, open_main_uri = self.write_in(
            "open", "main.onx", main_source)
        client.open(open_helper_uri,
                    "# docs \x00 here\n" + clean_helper,
                    version=1)
        client.open(open_main_uri, main_source, version=1)
        client.barrier()
        self.assertEqual(self.latest(open_main_uri), [])
        diagnostics = self.latest(open_helper_uri)
        self.assertEqual([d["code"] for d in diagnostics],
                         ["ONX-E0004"])
        self.assertEqual(diagnostics[0]["range"]["start"],
                         {"line": 0, "character": 7})
        self.finish()

    def test_lone_surrogate_in_open_helper_not_internal(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # A lone surrogate in the open helper's unsaved text
        # (a paste from a mangled source, JSON \ud800) used
        # to make the importer publish ONX-E9001 "internal
        # compiler error: UnicodeEncodeError" -- hashing the
        # module source encoded it as strict UTF-8 before
        # the lexer could report it.  The helper now gets
        # exactly the entry document's treatment: ignored in
        # a comment, ONX-E0004 in a string or as a stray
        # character, on the helper; the importer stays clean.
        clean_helper = ("def inc(x: int) -> int:\n"
                        "    return x + 1\n")
        main_source = ("import helper\n"
                       "def main() -> None:\n"
                       "    print(helper.inc(1))\n")
        variants = {
            "comment": (clean_helper + "# \ud800\n", []),
            "string": ("def inc(x: int) -> int:\n"
                       "    s = \"\ud800\"\n"
                       "    return x + 1\n",
                       [("ONX-E0004", 1)]),
            "stray": (clean_helper + "\ud800\n",
                      [("ONX-E0004", 2)]),
        }
        for name, (helper_text, expected) in variants.items():
            with self.subTest(variant=name):
                _hp, helper_uri = self.write_in(
                    name, "helper.onx", clean_helper)
                _mp, main_uri = self.write_in(
                    name, "main.onx", main_source)
                client.open(helper_uri, helper_text, version=1)
                client.open(main_uri, main_source, version=1)
                client.barrier()
                self.assertEqual(self.latest(main_uri), [],
                                 name)
                diagnostics = self.latest(helper_uri)
                self.assertEqual(
                    [(d["code"], d["range"]["start"]["line"])
                     for d in diagnostics], expected, name)
                for uri in (main_uri, helper_uri):
                    self.assertNotIn(
                        "ONX-E9001",
                        [d["code"] for d in self.latest(uri)],
                        name)
                # Hover from the importer still resolves the
                # helper's function; no protocol/internal
                # error rides along with the surrogate.
                hover = client.hover(main_uri, 2, 18)
                self.assertNotIn("error", hover, name)
                self.assertIn(
                    "def inc(x: int) -> int",
                    hover["result"]["contents"]["value"], name)
        self.finish()


class SixthReviewBreaksTest(LspTestCase):
    """Permanent cases for the sixth independent adversarial
    review of the 5.3 preparation: six breaks, each pinned
    with the reviewer's reproduction."""

    def latest(self, uri):
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return published[-1]

    @staticmethod
    def drain_frames(out):
        data = out.getvalue()
        out.seek(0)
        out.truncate(0)
        messages = []
        while data:
            header, _, rest = data.partition(b"\r\n\r\n")
            length = int(header.split(b":")[1].strip())
            messages.append(json.loads(rest[:length].decode()))
            data = rest[length:]
        return messages

    def test_helper_edit_reuses_importers_burst_coalesces(self):
        # In-process, counting compiler constructions: editing
        # a helper used to re-run the full compiler for the
        # helper and every importer (five importers, seconds
        # before a queued shutdown answered), even when the
        # edit changed nothing an importer can depend on.
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        importers = []
        for i in range(5):
            text = ("import helper\n"
                    "def main() -> None:\n"
                    "    print(helper.inc(1))\n"
                    f"    print(undefined_{i})\n")
            _path, uri = self.write(f"main{i}.onx", text)
            importers.append((uri, text))
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        published = []

        def send(message):
            server.handle(message)
            published.extend(
                m for m in self.drain_frames(out)
                if m.get("method")
                == "textDocument/publishDiagnostics")

        def latest(uri):
            lists = [m["params"]["diagnostics"]
                     for m in published
                     if m["params"]["uri"] == uri]
            self.assertTrue(lists, uri)
            return lists[-1]

        with mock.patch.object(
                onyx_module, "Compiler",
                wraps=onyx_module.Compiler) as compiler:
            send({"jsonrpc": "2.0", "id": 1,
                  "method": "initialize",
                  "params": {"capabilities": {},
                             "rootUri": pathlib.Path(
                                 self.tmp.name).as_uri()}})
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didOpen",
                  "params": {"textDocument": {
                      "uri": helper_uri, "languageId": "onyx",
                      "version": 1, "text": helper}}})
            for uri, text in importers:
                send({"jsonrpc": "2.0",
                      "method": "textDocument/didOpen",
                      "params": {"textDocument": {
                          "uri": uri, "languageId": "onyx",
                          "version": 1, "text": text}}})
            # Body-only edit introducing a helper error: the
            # interface stands, so exactly one compiler run
            # (the helper's shared analysis) serves all five
            # importers; the helper error publishes on the
            # helper and each importer's own error survives.
            compiler.reset_mock()
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didChange",
                  "params": {
                      "textDocument": {"uri": helper_uri,
                                       "version": 2},
                      "contentChanges": [{"text":
                          "def inc(n: int) -> int:\n"
                          "    return n + nope\n"}]}})
            self.assertEqual(compiler.call_count, 1)
            self.assertEqual(
                [d["code"] for d in latest(helper_uri)],
                ["ONX-E2001"])
            for uri, _text in importers:
                self.assertEqual(
                    [d["code"] for d in latest(uri)],
                    ["ONX-E2001"])
            # Fixing the body again clears the helper error
            # from the shared analysis, still one run.
            compiler.reset_mock()
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didChange",
                  "params": {
                      "textDocument": {"uri": helper_uri,
                                       "version": 3},
                      "contentChanges": [{"text": helper}]}})
            self.assertEqual(compiler.call_count, 1)
            self.assertEqual(latest(helper_uri), [])
            # A signature change is an interface change: every
            # importer re-checks whole, and their call sites
            # now report the type error.
            compiler.reset_mock()
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didChange",
                  "params": {
                      "textDocument": {"uri": helper_uri,
                                       "version": 4},
                      "contentChanges": [{"text":
                          "def inc(n: str) -> int:\n"
                          "    return 1\n"}]}})
            self.assertEqual(compiler.call_count, 6)
            for uri, _text in importers:
                codes = [d["code"] for d in latest(uri)]
                self.assertIn("ONX-E1001", codes)
                self.assertIn("ONX-E2001", codes)

        # A queued burst of superseded helper versions is
        # applied but not analyzed version by version:
        # shutdown queued behind ten interface-changing edits
        # answers inside the 2s budget, publishes are
        # monotonic, and the newest version is the final one.
        client = self.client
        client.initialize(root=self.tmp.name)
        def helper_text(annotation):
            return (f"def f0() -> {annotation}:\n"
                    "    return \"x0\"\n"
                    + "".join(
                        f"def f{i}() -> int:\n"
                        f"    return \"x{i}\"\n"
                        for i in range(1, 40)))
        _hp, burst_helper_uri = self.write(
            "burst_helper.onx", helper_text("int"))
        # The burst helper is its own module name; importers
        # import it by that name.
        burst_importer = ("import burst_helper\n"
                          "def main() -> int:\n"
                          "    return burst_helper.f0()\n")
        for i in range(5):
            _path, uri = self.write(f"burst{i}.onx",
                                    burst_importer)
            client.open(uri, burst_importer, version=1)
        client.open(burst_helper_uri, helper_text("int"),
                    version=1)
        client.barrier()
        client.notifications.clear()
        started = time.monotonic()
        for version in range(2, 12):
            client.change(
                burst_helper_uri,
                helper_text("str" if version % 2 else "int"),
                version=version)
        response = client.request("shutdown")
        elapsed = time.monotonic() - started
        self.assertIn("result", response)
        self.assertLess(elapsed, 2.0,
                        f"shutdown behind burst took {elapsed:.2f}s")
        versions = [m["params"]["version"]
                    for m in client.notifications
                    if m["method"]
                    == "textDocument/publishDiagnostics"
                    and m["params"]["uri"] == burst_helper_uri]
        self.assertTrue(versions)
        self.assertEqual(versions, sorted(versions))
        self.assertEqual(versions[-1], 11)
        self.assertLess(len(versions), 10)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

    def test_w8003_once_on_error_file_not_each_importer(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = "".join(
            f"def f{i}() -> int:\n    return \"x{i}\"\n"
            for i in range(60))
        _hp, helper_uri = self.write("helper.onx", helper)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.f0()\n")
        importer_uris = []
        for i in range(3):
            _path, uri = self.write(f"main{i}.onx", importer)
            importer_uris.append(uri)
            client.open(uri, importer, version=1)
        client.open(helper_uri, helper, version=1)
        client.barrier()
        # Deferred opens drain after the barrier hover:
        # wait for every importer's publish (the helper's
        # list publishes with the first importer) before
        # judging the latest lists.
        index = 0
        for uri in importer_uris:
            _params, index = client.diagnostics(
                uri, start=index)
        # One truncation notice, on the helper whose
        # diagnostics were dropped; clean importers get none,
        # in any publish ever sent.
        diagnostics = self.latest(helper_uri)
        self.assertEqual(len(diagnostics), 50)
        self.assertEqual(
            [d["code"] for d in diagnostics].count("ONX-W8003"),
            1)
        self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
        self.assertEqual(diagnostics[-1]["data"],
                         {"shown": 49, "dropped": 11})
        for uri in importer_uris:
            self.assertEqual(self.latest(uri), [])
            for message in client.notifications:
                if message["method"] \
                        == "textDocument/publishDiagnostics" \
                        and message["params"]["uri"] == uri:
                    self.assertNotIn(
                        "ONX-W8003",
                        [d["code"] for d in
                         message["params"]["diagnostics"]])
        # Per-file cap: thirty helper errors and thirty
        # importer errors each fit their own file's list, so
        # neither file carries a truncation notice.
        helper30 = "".join(
            f"def f{i}() -> int:\n    return \"x{i}\"\n"
            for i in range(30))
        client.change(helper_uri, helper30, version=2)
        own30 = ("import helper\n"
                 "def main() -> None:\n"
                 + "".join(f"    print(undefined_{i})\n"
                           for i in range(30)))
        client.change(importer_uris[0], own30, version=2)
        client.barrier()
        self.assertEqual(len(self.latest(helper_uri)), 30)
        self.assertEqual(len(self.latest(importer_uris[0])), 30)
        for uri in (helper_uri, importer_uris[0]):
            self.assertNotIn(
                "ONX-W8003",
                [d["code"] for d in self.latest(uri)])
        self.finish()

    def test_malformed_didchange_version_rejected_and_logged(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        fixed = "def main() -> None:\n    print(1)\n"
        broken = "def main() -> None:\n    print(nope)\n"
        _path, uri = self.write("main.onx", fixed)
        client.open(uri, fixed, version=1)
        _params, index = client.diagnostics(uri)
        # Float, bool, string, null and missing versions used
        # to apply the text and publish under version 1's
        # stamp.  Each is now rejected and logged; the text
        # and its diagnostics stay version 1's.
        for bad_version in (2.0, True, "2", None, "missing"):
            text_document = {"uri": uri}
            if bad_version != "missing":
                text_document["version"] = bad_version
            client.notify("textDocument/didChange", {
                "textDocument": text_document,
                "contentChanges": [{"text": broken}]})
            message, index = client.wait_notification(
                "window/logMessage", start=index)
            self.assertIn("malformed version",
                          message["params"]["message"],
                          repr(bad_version))
            client.barrier()
            publishes = [
                m for m in client.notifications[index:]
                if m["method"]
                == "textDocument/publishDiagnostics"]
            self.assertEqual(publishes, [], repr(bad_version))
            self.assertEqual(self.latest(uri), [])
        # The next valid version still applies and publishes
        # under its own stamp.
        client.change(uri, broken, version=2)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["version"], 2)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        self.finish()

    def test_cancellation_beyond_1024_honored(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # The old 1024-entry cap silently dropped every later
        # cancellation and the request then executed.  Five
        # thousand sequential integer ids and two thousand
        # string ids are all honored, first and last alike.
        for request_id in range(10000, 15000):
            client.notify("$/cancelRequest", {"id": request_id})
        for i in range(2000):
            client.notify("$/cancelRequest",
                          {"id": f"cancel-{i}"})
        for request_id in (10000, 14999, "cancel-0",
                           "cancel-1999"):
            response = client.request(
                "textDocument/hover",
                {"textDocument": {"uri": "untitled:x"},
                 "position": {"line": 0, "character": 0}},
                request_id=request_id)
            self.assertEqual(response["error"]["code"], -32800,
                             repr(request_id))
        self.assertIsNone(client.hover("untitled:x", 0, 0)["result"])
        self.finish()

    def test_walrus_in_comprehension_shadows(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = (
            "def inc(x: int) -> int:\n"
            "    return x + 1\n"
            "def main() -> int:\n"
            "    ys = [(inc := i) for i in range(3)]\n"
            "    return inc(1)\n"
            "def other() -> int:\n"
            "    zs = [i for i in range(3)]\n"
            "    return inc(2)\n"
            "def nested() -> int:\n"
            "    g = lambda: [(inc := i) for i in range(3)]\n"
            "    return inc(3)\n"
            "def inside() -> list[int]:\n"
            "    return [(inc := i) for i in range(3)] + [inc]\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        client.barrier()
        lines = source.split("\n")

        def at(line, needle):
            return line, lines[line].index(needle) + 1

        # The walrus inside main's comprehension binds inc in
        # main: hover/definition answer null, never the
        # top-level definition it shadows.
        self.assertIsNone(
            client.hover(uri, *at(4, "inc"))["result"])
        self.assertIsNone(
            client.definition(uri, *at(4, "inc"))["result"])
        # A plain comprehension target does not leak: inc in
        # other still resolves to the definition.
        hover = client.hover(uri, *at(7, "inc"))["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc", hover["contents"]["value"])
        # A walrus in a lambda's comprehension binds in the
        # lambda, not the enclosing function.
        hover = client.hover(uri, *at(10, "inc"))["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc", hover["contents"]["value"])
        # Inside the comprehension, after the walrus, inc is
        # the walrus local.
        line = lines[12]
        char = line.rindex("inc") + 1
        self.assertIsNone(client.hover(uri, 12, char)["result"])

        # Module-level walrus in a comprehension shadows the
        # imported module itself.
        self.write("helper.onx",
                   "def inc(n: int) -> int:\n"
                   "    return n + 1\n")
        module_source = (
            "import helper\n"
            "ys = [(helper := i) for i in range(3)]\n"
            "print(helper.inc(1))\n")
        _path, module_uri = self.write("modmain.onx",
                                       module_source)
        client.open(module_uri, module_source, version=1)
        client.barrier()
        self.assertIsNone(
            client.hover(module_uri, 2, 7)["result"])
        self.assertIsNone(
            client.definition(module_uri, 2, 7)["result"])
        self.finish()

    def test_hover_token_cache_and_payload_cap(self):
        # Token cache: repeated word-at-cursor on the same
        # text lexes once; a new text lexes again.
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        text = ("def inc(x: int) -> int:\n"
                "    return x + 1\n"
                "print(inc(1))\n")
        document = {"uri": "untitled:x", "path": None,
                    "text": text, "version": 1}
        with mock.patch.object(
                server, "_partial_tokens",
                wraps=server._partial_tokens) as lex:
            for _ in range(3):
                found = server._word_at(
                    document, {"line": 2, "character": 7})
                self.assertEqual(found[0], "inc")
            self.assertEqual(lex.call_count, 1)
            document["text"] = text + "# changed\n"
            server._word_at(document,
                            {"line": 2, "character": 7})
            self.assertEqual(lex.call_count, 2)

        # Payload cap, declared: a struct with 200 fields, a
        # module with 200 definitions and a huge doc comment
        # all hover within the cap and say they were cut.
        client = self.client
        client.initialize(root=self.tmp.name)
        fields = "".join(f"    field_{i}: int\n"
                         for i in range(200))
        struct_source = (f"struct Big:\n{fields}"
                         "def main() -> None:\n"
                         "    print(Big)\n")
        _path, struct_uri = self.write("big.onx", struct_source)
        client.open(struct_uri, struct_source, version=1)
        client.barrier()
        hover = client.hover(
            struct_uri, len(struct_source.split("\n")) - 2,
            11)["result"]
        self.assertIsNotNone(hover)
        value = hover["contents"]["value"]
        self.assertLessEqual(len(value),
                             lsp_module.HOVER_MAX_CHARS)
        self.assertIn("field_0", value)
        self.assertIn("truncated", value)

        helper = "".join(
            f"def f{i}() -> int:\n    return {i}\n"
            for i in range(200))
        self.write("helper.onx", helper)
        module_source = ("import helper\n"
                         "print(helper.f0())\n")
        _path, module_uri = self.write("modmain.onx",
                                       module_source)
        client.open(module_uri, module_source, version=1)
        client.barrier()
        hover = client.hover(module_uri, 1, 7)["result"]
        self.assertIsNotNone(hover)
        value = hover["contents"]["value"]
        self.assertLessEqual(len(value),
                             lsp_module.HOVER_MAX_CHARS)
        self.assertIn("truncated", value)

        doc = "".join(f"# documentation line {i} "
                      + "x" * 60 + "\n" for i in range(300))
        doc_source = (doc
                      + "def inc(x: int) -> int:\n"
                      "    return x + 1\n"
                      "print(inc(1))\n")
        _path, doc_uri = self.write("doc.onx", doc_source)
        client.open(doc_uri, doc_source, version=1)
        client.barrier()
        hover = client.hover(
            doc_uri, len(doc_source.split("\n")) - 2,
            7)["result"]
        self.assertIsNotNone(hover)
        value = hover["contents"]["value"]
        self.assertLessEqual(len(value),
                             lsp_module.HOVER_MAX_CHARS)
        self.assertIn("def inc", value)
        self.assertIn("truncated", value)
        self.finish()


class SeventhReviewBreaksTest(LspTestCase):
    """Permanent cases for the seventh independent adversarial
    review of the 5.3 preparation: five breaks and two notes,
    each pinned with the reviewer's reproduction."""

    def latest(self, uri):
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return published[-1]

    def test_reuse_after_collection_bound_rechecks(self):
        # In-process, counting compiler constructions.  A
        # helper with more errors than the 1000-diagnostic
        # collection bound: the importers' analyses hit the
        # bound collecting helper errors, so their own lists
        # are unknown past it -- an importer with sixty own
        # errors and a clean importer both publish only the
        # ONX-W8003 truncation notice (shown 0), never a bare
        # empty list reading as clean.  Fixing the helper
        # body (interface unchanged) must not reuse those
        # truncated analyses: keeping the importer's empty
        # list and filtering its at_least flag by length
        # presented sixty missing errors as a clean file.
        # Both directions re-check every dependent whole.
        helper_bad = "".join(
            f'def f{i}() -> int:\n    return "x{i}"\n'
            for i in range(1100))
        helper_good = "".join(
            f"def f{i}() -> int:\n    return {i}\n"
            for i in range(1100))
        _hp, helper_uri = self.write("helper.onx", helper_bad)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    + "".join(f"    print(undefined_{i})\n"
                              for i in range(60))
                    + "    return helper.f0()\n")
        _mp, main_uri = self.write("main.onx", importer)
        clean = ("import helper\n"
                 "def main() -> int:\n"
                 "    return helper.f0()\n")
        _cp, clean_uri = self.write("clean.onx", clean)
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        published = []

        def send(message):
            server.handle(message)
            published.extend(
                m for m in SixthReviewBreaksTest.drain_frames(out)
                if m.get("method")
                == "textDocument/publishDiagnostics")

        def latest(uri):
            lists = [m["params"]["diagnostics"]
                     for m in published
                     if m["params"]["uri"] == uri]
            self.assertTrue(lists, uri)
            return lists[-1]

        def open_doc(uri, text):
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didOpen",
                  "params": {"textDocument": {
                      "uri": uri, "languageId": "onyx",
                      "version": 1, "text": text}}})

        def change_doc(uri, text, version):
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didChange",
                  "params": {
                      "textDocument": {"uri": uri,
                                       "version": version},
                      "contentChanges": [{"text": text}]}})

        with mock.patch.object(
                onyx_module, "Compiler",
                wraps=onyx_module.Compiler) as compiler:
            send({"jsonrpc": "2.0", "id": 1,
                  "method": "initialize",
                  "params": {"capabilities": {},
                             "rootUri": pathlib.Path(
                                 self.tmp.name).as_uri()}})
            open_doc(helper_uri, helper_bad)
            open_doc(main_uri, importer)
            open_doc(clean_uri, clean)
            self.assertEqual(len(latest(helper_uri)), 50)
            self.assertEqual(latest(helper_uri)[-1]["code"],
                             "ONX-W8003")
            self.assertIs(
                latest(helper_uri)[-1]["data"]["at_least"], True)
            for uri in (main_uri, clean_uri):
                diagnostics = latest(uri)
                self.assertEqual(
                    [d["code"] for d in diagnostics],
                    ["ONX-W8003"], uri)
                self.assertEqual(
                    diagnostics[0]["data"],
                    {"shown": 0, "dropped": 0, "at_least": True},
                    uri)
            # Body-only fix, interface stands: no reuse of a
            # truncated analysis, so the helper and both
            # importers re-check (three compiler runs), and
            # the importer's sixty own errors surface.
            compiler.reset_mock()
            change_doc(helper_uri, helper_good, 2)
            self.assertEqual(compiler.call_count, 3)
            self.assertEqual(latest(helper_uri), [])
            self.assertEqual(latest(clean_uri), [])
            diagnostics = latest(main_uri)
            self.assertEqual(len(diagnostics), 50)
            self.assertEqual(
                [d["code"] for d in diagnostics].count(
                    "ONX-E2001"), 49)
            self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
            self.assertEqual(diagnostics[-1]["data"],
                             {"shown": 49, "dropped": 11})
            # Breaking the helper body again: now the fresh
            # shared analysis is the truncated one, which
            # also refuses reuse.
            compiler.reset_mock()
            change_doc(helper_uri, helper_bad, 3)
            self.assertEqual(compiler.call_count, 3)
            for uri in (main_uri, clean_uri):
                self.assertEqual(
                    [d["code"] for d in latest(uri)],
                    ["ONX-W8003"], uri)

        # Exactly at the display cap with the bound hit:
        # the ONX-W8003 takes a shown slot instead of
        # publishing past the cap.
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        fake = [{
            "range": {"start": {"line": i, "character": 0},
                      "end": {"line": i, "character": 1}},
            "severity": 1, "code": "ONX-E2001", "source": "onx",
            "message": f"error {i}",
        } for i in range(lsp_module.DIAGNOSTIC_LIMIT)]
        server.diag_contributions["untitled:x"] = {
            "untitled:x": ([(None, d) for d in fake], True)}
        server._publish_union("untitled:x")
        messages = SixthReviewBreaksTest.drain_frames(out)
        diagnostics = messages[-1]["params"]["diagnostics"]
        self.assertEqual(len(diagnostics),
                         lsp_module.DIAGNOSTIC_LIMIT)
        self.assertEqual(diagnostics[-1]["code"], "ONX-W8003")
        self.assertEqual(
            diagnostics[-1]["data"],
            {"shown": lsp_module.DIAGNOSTIC_LIMIT - 1,
             "dropped": 1, "at_least": True})

    def test_queued_cancel_and_id_reuse(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = ("def inc(x: int) -> int:\n"
                  "    return x + 1\n"
                  "print(inc(1))\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        client.barrier()

        def hover_msg(request_id):
            return {"jsonrpc": "2.0", "id": request_id,
                    "method": "textDocument/hover",
                    "params": {
                        "textDocument": {"uri": uri},
                        "position": {"line": 2,
                                     "character": 7}}}

        def cancel_msg(request_id):
            return {"jsonrpc": "2.0",
                    "method": "$/cancelRequest",
                    "params": {"id": request_id}}

        def pipelined(*messages):
            client.send_raw(b"".join(frame(m) for m in messages))

        def assert_hover_result(response):
            self.assertIn("def inc",
                          response["result"]["contents"]["value"])

        # Request and its cancellation (twice) in one
        # pipelined burst: the cancellations are already
        # queued behind the request, so the request answers
        # cancelled instead of executing first.
        pipelined(hover_msg(500), cancel_msg(500),
                  cancel_msg(500))
        response = client.wait_response(500)
        self.assertEqual(response["error"]["code"], -32800)
        # The consumed cancellation does not poison reuse.
        pipelined(hover_msg(500))
        assert_hover_result(client.wait_response(500))
        # A cancellation queued behind an intervening request
        # is still honored before its request executes.
        pipelined(hover_msg(503), hover_msg(504),
                  cancel_msg(503))
        self.assertEqual(
            client.wait_response(503)["error"]["code"], -32800)
        assert_hover_result(client.wait_response(504))
        # Late cancellation after execution: ignored, and the
        # reused id executes.
        pipelined(hover_msg(501))
        assert_hover_result(client.wait_response(501))
        pipelined(cancel_msg(501), hover_msg(501))
        assert_hover_result(client.wait_response(501))
        # Pre-cancellation (twice) cancels once; a duplicate
        # cancellation after that does not poison reuse.
        pipelined(cancel_msg(502), cancel_msg(502),
                  hover_msg(502))
        self.assertEqual(
            client.wait_response(502)["error"]["code"], -32800)
        pipelined(cancel_msg(502), hover_msg(502))
        assert_hover_result(client.wait_response(502))
        # String ids follow the same rules.
        pipelined(hover_msg("hover-1"), cancel_msg("hover-1"))
        self.assertEqual(
            client.wait_response("hover-1")["error"]["code"],
            -32800)
        pipelined(hover_msg("hover-1"))
        assert_hover_result(client.wait_response("hover-1"))
        self.finish()

    def test_hover_inferred_return_after_helper_line_shift(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = "def inc(n: int):\n    return n + 1\n"
        _hp, helper_uri = self.write("helper.onx", helper)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        client.open(helper_uri, helper, version=1)
        client.open(main_uri, main, version=1)
        client.barrier()
        hover = client.hover(main_uri, 2, 19)["result"]
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        # Blank lines and a comment above the definition:
        # interface unchanged, importer analysis reused, but
        # the symbol now sits three lines lower than the
        # reused compiler recorded.  Matching by old line
        # number lost the inferred return type.
        client.change(helper_uri, "\n\n# shifted\n" + helper,
                      version=2)
        client.barrier()
        hover = client.hover(main_uri, 2, 19)["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        definition = client.definition(main_uri, 2, 19)["result"]
        self.assertEqual(definition["uri"], helper_uri)
        self.assertEqual(
            definition["range"]["start"],
            {"line": 3, "character": 4})
        self.finish()

    def test_comprehension_target_not_shadow_first_iterable(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        source = (
            "def inc() -> list[int]:\n"
            "    return [1, 2]\n"
            "def elt() -> list[int]:\n"
            "    return [inc for inc in inc()]\n"
            "def later() -> list[int]:\n"
            "    return [y for inc in inc() for y in inc]\n"
            "def cond() -> list[int]:\n"
            "    return [y for inc in inc() if inc]\n"
            "def nested() -> list[list[int]]:\n"
            "    return [[y for inc in inc] "
            "for inc in inc()]\n")
        _path, uri = self.write("main.onx", source)
        client.open(uri, source, version=1)
        client.barrier()
        lines = source.split("\n")

        def at(line, occurrence):
            text = lines[line]
            index = -1
            for _ in range(occurrence + 1):
                index = text.index("inc", index + 1)
            return line, index + 1

        # Element inc is the target (null); the first
        # iterable's inc() is the definition, evaluated in
        # the enclosing scope before the target binds.
        self.assertIsNone(client.hover(uri, *at(3, 0))["result"])
        hover = client.hover(uri, *at(3, 2))["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc", hover["contents"]["value"])
        definition = client.definition(uri, *at(3, 2))["result"]
        self.assertEqual(definition["range"]["start"]["line"], 0)
        # A later iterable and a condition see the target.
        hover = client.hover(uri, *at(5, 1))["result"]
        self.assertIn("def inc", hover["contents"]["value"])
        self.assertIsNone(client.hover(uri, *at(5, 2))["result"])
        hover = client.hover(uri, *at(7, 1))["result"]
        self.assertIn("def inc", hover["contents"]["value"])
        self.assertIsNone(client.hover(uri, *at(7, 2))["result"])
        # A nested comprehension's first iterable sees the
        # outer target; the outer first iterable is the def.
        self.assertIsNone(client.hover(uri, *at(9, 1))["result"])
        hover = client.hover(uri, *at(9, 3))["result"]
        self.assertIsNotNone(hover)
        self.assertIn("def inc", hover["contents"]["value"])
        self.finish()

    def test_malformed_didopen_version_and_huge_log(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        fixed = "def main() -> None:\n    print(1)\n"
        broken = "def main() -> None:\n    print(nope)\n"
        _path, uri = self.write("main.onx", fixed)
        index = 0
        # Float, bool, string, null and missing versions used
        # to open the document and publish with no version
        # stamp.  Each is now rejected and logged like a
        # malformed didChange; the document stays unopened.
        for bad_version in (1.0, True, "1", None, "missing"):
            text_document = {"uri": uri, "languageId": "onyx",
                             "text": broken}
            if bad_version != "missing":
                text_document["version"] = bad_version
            client.notify("textDocument/didOpen",
                          {"textDocument": text_document})
            message, index = client.wait_notification(
                "window/logMessage", start=index)
            self.assertIn("malformed version",
                          message["params"]["message"],
                          repr(bad_version))
            self.assertIn("didOpen",
                          message["params"]["message"],
                          repr(bad_version))
            client.barrier()
            publishes = [
                m for m in client.notifications
                if m["method"]
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]
            self.assertEqual(publishes, [], repr(bad_version))
            self.assertIsNone(
                client.hover(uri, 0, 5)["result"],
                repr(bad_version))
        # A valid open still works, and a malformed re-open
        # keeps the open text and version.
        client.open(uri, fixed, version=1)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.assertEqual(params["version"], 1)
        client.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "onyx", "version": "2",
            "text": broken}})
        message, index = client.wait_notification(
            "window/logMessage", start=index)
        self.assertIn("malformed version",
                      message["params"]["message"])
        client.barrier()
        self.assertEqual(self.latest(uri), [])
        # A huge malformed version is truncated in the log
        # message, declared, not echoed whole.
        client.notify("textDocument/didChange", {
            "textDocument": {"uri": uri,
                             "version": "x" * 100000},
            "contentChanges": [{"text": broken}]})
        message, index = client.wait_notification(
            "window/logMessage", start=index)
        log_text = message["params"]["message"]
        self.assertIn("malformed version", log_text)
        self.assertIn("truncated", log_text)
        self.assertLessEqual(
            len(log_text),
            lsp_module.LOG_MESSAGE_MAX_CHARS + len("onx lsp: "))
        client.barrier()
        self.assertEqual(self.latest(uri), [])
        # The next valid version applies under its own stamp.
        client.change(uri, broken, version=2)
        params, index = client.diagnostics(uri, start=index)
        self.assertEqual(params["version"], 2)
        self.assertEqual([d["code"] for d in params["diagnostics"]],
                         ["ONX-E2001"])
        self.finish()

    def test_nonsequential_cancellations_not_quadratic(self):
        # Descending even ids: every insert lands at the
        # front, which shifted one flat sorted list's whole
        # tail per cancellation (quadratic).  Bounded blocks
        # keep it near-linear; correctness is exact either
        # way, including merging when the odds fill in and
        # splitting on discard.
        cancelled = lsp_module.CancelledIds()
        started = time.monotonic()
        for request_id in range(120000, 0, -2):
            cancelled.add(request_id)
        elapsed = time.monotonic() - started
        self.assertLess(
            elapsed, 2.0,
            f"60000 non-sequential cancellations took "
            f"{elapsed:.2f}s")
        for request_id in (2, 60000, 120000):
            self.assertIn(request_id, cancelled)
        for request_id in (1, 59999, 119999, 120001):
            self.assertNotIn(request_id, cancelled)
        for request_id in range(1, 120000, 2):
            cancelled.add(request_id)
        for request_id in (1, 59999, 60000, 119999, 120000):
            self.assertIn(request_id, cancelled)
        cancelled.discard(60000)
        self.assertNotIn(60000, cancelled)
        self.assertIn(59999, cancelled)
        self.assertIn(60001, cancelled)
        cancelled.add("cancel-me")
        self.assertIn("cancel-me", cancelled)
        cancelled.discard("cancel-me")
        self.assertNotIn("cancel-me", cancelled)
        self.assertNotIn(True, cancelled)
        self.assertNotIn(1.0, cancelled)


class ThirdReReviewBreaksTest(LspTestCase):
    """Permanent cases for the third re-review of the 5.3
    preparation: three breaks, each pinned with the
    reviewer's reproduction."""

    def latest(self, uri):
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"] == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return published[-1]

    def test_opening_missing_helper_rechecks_importer(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        # The importer is checked while helper is missing:
        # ONX-E5001 on main.  Creating and opening the helper
        # used to publish only the helper's own empty list --
        # main's reached set named no candidate path for a
        # module that resolved to nothing, so main was never
        # re-checked and the missing-module diagnostic stayed
        # on a program that now checks clean.
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        client.open(main_uri, main, version=1)
        params, index = client.diagnostics(main_uri)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E5001"])
        _hp, helper_uri = self.write("helper.onx", helper)
        client.open(helper_uri, helper, version=1)
        params, index = client.diagnostics(main_uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.assertEqual(params["version"], 1)
        self.assertEqual(self.latest(helper_uri), [])
        # The other spelling is a candidate too: a module
        # missing at check time that appears as .onyx clears
        # its importer the same way.
        other_main = ("import other\n"
                      "def main() -> int:\n"
                      "    return other.inc(1)\n")
        _op, other_main_uri = self.write("other_main.onx",
                                         other_main)
        client.open(other_main_uri, other_main, version=1)
        params, index = client.diagnostics(other_main_uri,
                                           start=index)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E5001"])
        _xp, other_uri = self.write("other.onyx", helper)
        client.open(other_uri, helper, version=1)
        params, index = client.diagnostics(other_main_uri,
                                           start=index)
        self.assertEqual(params["diagnostics"], [])
        # And a second local spelling opening beside the
        # resolved one re-checks the importer for the
        # ambiguous-import error, instead of leaving it
        # published clean over a now-ambiguous import.
        _ap, ambiguous_uri = self.write("helper.onyx", helper)
        client.open(ambiguous_uri, helper, version=1)
        params, index = client.diagnostics(main_uri, start=index)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E5004"])
        self.finish()

    def test_opening_missing_transitive_helper_rechecks(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        # main -> a -> helper, helper missing, only main
        # open.  The missing-module diagnostic publishes on
        # a.onx (not open); opening helper must re-check main
        # -- the only open owner of that contribution -- even
        # though helper is two imports away and `a` itself is
        # not open to be re-checked.
        a_text = ("import helper\n"
                  "def get() -> int:\n"
                  "    return helper.inc(1)\n")
        _ap, a_uri = self.write("a.onx", a_text)
        main = ("import a\n"
                "def main() -> int:\n"
                "    return a.get()\n")
        _mp, main_uri = self.write("main.onx", main)
        client.open(main_uri, main, version=1)
        params, index = client.diagnostics(a_uri)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E5001"])
        client.barrier()
        self.assertEqual(self.latest(main_uri), [])
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        client.open(helper_uri, helper, version=1)
        # a.onx's contribution clears: only main's re-check
        # can clear it, since a is not open and helper's own
        # analysis reports nothing on a.
        params, index = client.diagnostics(a_uri, start=index)
        self.assertEqual(params["diagnostics"], [])
        client.barrier()
        self.assertEqual(self.latest(main_uri), [])
        self.assertEqual(self.latest(helper_uri), [])
        self.finish()

    def test_superseded_index_barriers_and_not_quadratic(self):
        # In-process, driving the enqueue index exactly as
        # serve() does: identity and barrier classified once
        # per queued item, discarded as it pops.
        uri = "file:///a.onx"
        other = "file:///b.onx"
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        server.state = "running"

        def change(version, full=True, doc=uri):
            change_item = {"text": "x"}
            if not full:
                change_item["range"] = {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": 0, "character": 0}}
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didChange",
                    "params": {
                        "textDocument": {"uri": doc,
                                         "version": version},
                        "contentChanges": [change_item]}}

        def barrier(method, doc=uri):
            # An effective barrier: a shutdown request (not
            # a notification), an exit notification, and a
            # well-formed didOpen -- the ineffective spellings
            # bound nothing (FourteenthReReviewBreaksTest).
            message = {"jsonrpc": "2.0", "method": method}
            if method == "shutdown":
                message["id"] = 1
            if method.startswith("textDocument/"):
                text_document = {"uri": doc}
                if method == "textDocument/didOpen":
                    text_document.update(
                        languageId="onyx", version=1,
                        text="x")
                message["params"] = {
                    "textDocument": text_document}
            return message

        def run(messages):
            index = lsp_module._SupersessionIndex()
            items = []
            for seq, message in enumerate(messages):
                item = [b"{}", message, None, False, seq,
                        server._did_change_identity(message),
                        server._queue_barrier(message)]
                items.append(item)
                index.add(item)
            answers = []
            for item in items:
                index.discard(item)
                if item[5] is not None:
                    answers.append(
                        server._is_superseded(item, index))
            return answers

        # Newer full-text versions queued behind supersede;
        # an earlier higher version never supersedes a later
        # lower one (the range starts behind the popped item).
        self.assertEqual(
            run([change(2), change(3), change(4)]),
            [True, True, False])
        self.assertEqual(
            run([change(4), change(3), change(2)]),
            [False, False, False])
        self.assertEqual(
            run([change(2), change(5), change(3)]),
            [True, False, False])
        # A close/reopen of the same document, shutdown and
        # exit bound the query: a newer version past the
        # barrier does not supersede, one before it does.
        self.assertEqual(
            run([change(2),
                 barrier("textDocument/didClose"),
                 change(9)]),
            [False, False])
        self.assertEqual(
            run([change(2),
                 barrier("textDocument/didOpen"),
                 change(9)]),
            [False, False])
        self.assertEqual(
            run([change(2), barrier("shutdown"), change(9)]),
            [False, False])
        self.assertEqual(
            run([change(2), change(5), barrier("exit"),
                 change(9)]),
            [True, False, False])
        # Another document's barrier and another document's
        # newer version are irrelevant.
        self.assertEqual(
            run([change(2),
                 barrier("textDocument/didClose", doc=other),
                 change(9, doc=other), change(3)]),
            [True, False, False])
        # A queued ranged change does not supersede (it may
        # fail to apply); a ranged change is superseded by a
        # newer queued full-text one.
        self.assertEqual(
            run([change(2), change(9, full=False)]),
            [False, False])
        self.assertEqual(
            run([change(2, full=False), change(9)]),
            [True, False])
        # A queued version outside the declared bound will be
        # rejected when its turn comes, so it must not
        # silence the newest valid version before it.
        self.assertEqual(
            run([change(2),
                 change(lsp_module.MAX_DOCUMENT_VERSION + 1)]),
            [False])
        self.assertEqual(run([change(2), change(-1)]), [False])

        # The quadratic case: a descending burst, where no
        # queued version supersedes the one being popped, so
        # the old scan walked the whole remaining queue --
        # recomputing every identity -- for every pop.
        # Indexed, enqueue plus every query stays near-linear.
        count = 30000
        started = time.monotonic()
        answers = run([change(version)
                       for version in range(count, 0, -1)])
        elapsed = time.monotonic() - started
        self.assertEqual(answers, [False] * count)
        self.assertLess(
            elapsed, 2.0,
            f"{count} descending queued versions took "
            f"{elapsed:.2f}s")
        started = time.monotonic()
        answers = run([change(version)
                       for version in range(1, count + 1)])
        elapsed = time.monotonic() - started
        self.assertEqual(answers, [True] * (count - 1) + [False])
        self.assertLess(
            elapsed, 2.0,
            f"{count} ascending queued versions took "
            f"{elapsed:.2f}s")

    def test_descending_burst_shutdown_within_budget(self):
        # End to end through serve(): a pipelined descending
        # burst queued ahead of shutdown.  The newest version
        # is first, so nothing is superseded and every later
        # version is stale; deciding that by rescanning the
        # queue per pop left shutdown waiting quadratically.
        fixed = "def main() -> None:\n    print(1)\n"
        _path, uri = self.write("main.onx", fixed)
        count = 6000
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"capabilities": {},
                        "rootUri": pathlib.Path(
                            self.tmp.name).as_uri()}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}},
            {"jsonrpc": "2.0", "method": "textDocument/didOpen",
             "params": {"textDocument": {
                 "uri": uri, "languageId": "onyx", "version": 1,
                 "text": fixed}}},
        ]
        for version in range(count, 1, -1):
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri,
                                     "version": version},
                    "contentChanges": [{"text": fixed}]}})
        messages.append({"jsonrpc": "2.0", "id": 2,
                         "method": "shutdown"})
        messages.append({"jsonrpc": "2.0", "method": "exit"})
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"".join(frame(m) for m in messages)),
            out, errstream=io.StringIO())
        started = time.monotonic()
        code = server.serve()
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0)
        self.assertLess(
            elapsed, 2.0,
            f"shutdown behind descending burst took "
            f"{elapsed:.2f}s")
        frames = SixthReviewBreaksTest.drain_frames(out)
        self.assertIn(
            {"jsonrpc": "2.0", "id": 2, "result": None}, frames)
        publishes = [
            m["params"] for m in frames
            if m.get("method")
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertEqual(publishes[-1]["version"], count)
        self.assertEqual(publishes[-1]["diagnostics"], [])
        versions = [p["version"] for p in publishes]
        self.assertEqual(versions, sorted(versions))

    def test_duplicate_didopen_monotonic_and_version_bound(self):
        client = self.client
        client.initialize(root=self.tmp.name)
        fixed = "def main() -> None:\n    print(1)\n"
        broken = "def main() -> None:\n    print(nope)\n"
        _path, uri = self.write("main.onx", fixed)
        client.open(uri, fixed, version=5)
        params, index = client.diagnostics(uri)
        self.assertEqual(params["diagnostics"], [])
        self.assertEqual(params["version"], 5)

        def rejected(send, needle):
            start = len(client.notifications)
            send()
            message, _next = client.wait_notification(
                "window/logMessage", start=start)
            self.assertIn(needle, message["params"]["message"])
            client.barrier()
            publishes = [
                m for m in client.notifications[start:]
                if m["method"]
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]
            self.assertEqual(publishes, [], needle)
            return message["params"]["message"]

        # A duplicate didOpen at an equal or lower version
        # used to overwrite the open text and republish for
        # text the client had moved past.  Monotonicity is
        # checked as for didChange: rejected, logged, the
        # open text and version kept.
        rejected(lambda: client.open(uri, broken, version=5),
                 "stale version")
        self.assertEqual(self.latest(uri), [])
        rejected(lambda: client.open(uri, broken, version=3),
                 "stale version")
        self.assertEqual(self.latest(uri), [])
        # Negative and huge versions are rejected with the
        # declared bound, never clamped to it or accepted to
        # freeze the document; the text is kept either way.
        bound = str(lsp_module.MAX_DOCUMENT_VERSION)
        log = rejected(lambda: client.open(uri, broken,
                                           version=-1),
                       "out-of-range version")
        self.assertIn(bound, log)
        log = rejected(lambda: client.open(uri, broken,
                                           version=10 ** 30),
                       "out-of-range version")
        self.assertIn(bound, log)
        self.assertEqual(self.latest(uri), [])
        # A strictly newer duplicate still re-opens.
        start = len(client.notifications)
        client.open(uri, broken, version=6)
        params, index = client.diagnostics(uri, start=start)
        self.assertEqual(params["version"], 6)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E2001"])
        # The same bound on didChange: a huge version must
        # not freeze the document at the broken text, and a
        # negative one is out of range, not merely stale.
        log = rejected(lambda: client.change(uri, fixed,
                                             version=10 ** 30),
                       "out-of-range version")
        self.assertIn(bound, log)
        rejected(lambda: client.change(uri, fixed, version=-2),
                 "out-of-range version")
        self.assertEqual(
            [d["code"] for d in self.latest(uri)], ["ONX-E2001"])
        start = len(client.notifications)
        client.change(uri, fixed, version=7)
        params, index = client.diagnostics(uri, start=start)
        self.assertEqual(params["version"], 7)
        self.assertEqual(params["diagnostics"], [])
        # A fresh document with an out-of-range version is
        # not opened at all; the bound itself is accepted.
        _op, other_uri = self.write("other.onx", fixed)
        for bad_version in (-1,
                            lsp_module.MAX_DOCUMENT_VERSION + 1):
            start = len(client.notifications)
            client.open(other_uri, broken, version=bad_version)
            message, _next = client.wait_notification(
                "window/logMessage", start=start)
            self.assertIn("out-of-range version",
                          message["params"]["message"],
                          repr(bad_version))
            self.assertIn(bound, message["params"]["message"])
            client.barrier()
            publishes = [
                m for m in client.notifications
                if m["method"]
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == other_uri]
            self.assertEqual(publishes, [], repr(bad_version))
            self.assertIsNone(
                client.hover(other_uri, 0, 5)["result"],
                repr(bad_version))
        start = len(client.notifications)
        client.open(other_uri, fixed,
                    version=lsp_module.MAX_DOCUMENT_VERSION)
        params, index = client.diagnostics(other_uri, start=start)
        self.assertEqual(
            params["version"],
            lsp_module.MAX_DOCUMENT_VERSION)
        self.assertEqual(params["diagnostics"], [])
        self.finish()


class FifthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the fifth re-review of the 5.3
    preparation: two breaks, each pinned with the
    reviewer's reproduction."""

    def latest_codes(self, uri):
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"]
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return [d["code"] for d in published[-1]]

    def save(self, uri, text=None):
        params = {"textDocument": {"uri": uri}}
        if text is not None:
            params["text"] = text
        self.client.notify("textDocument/didSave", params)
        self.client.barrier()

    def open_importers(self, names, text):
        uris = []
        for name in names:
            _path, uri = self.write(name, text)
            uris.append(uri)
            self.client.open(uri, text, version=1)
        self.client.barrier()
        return uris

    def test_didsave_discovers_e5001_owners_by_reached(self):
        # Both importers report ONX-E5001 on themselves, not
        # on the missing helper, so neither contributes to a
        # target the other's save reaches.  Contribution-only
        # discovery left the unsaved owner stale in both
        # directions: a stale error after the helper was
        # created on disk, then a stale clean list (the
        # clean-owner case) after it was deleted again.
        client = self.client
        client.initialize(root=self.tmp.name)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        main_uri, other_uri = self.open_importers(
            ("main.onx", "other.onx"), importer)
        self.assertEqual(self.latest_codes(main_uri),
                         ["ONX-E5001"])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E5001"])
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        helper_path, _helper_uri = self.write("helper.onx",
                                              helper)
        self.save(main_uri)
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        os.remove(helper_path)
        self.save(other_uri)
        self.assertEqual(self.latest_codes(main_uri),
                         ["ONX-E5001"])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E5001"])
        self.finish()

    def test_didsave_discovers_e5004_owners_by_reached(self):
        # The ambiguous-import diagnostic also sits on each
        # importer itself.  Removing one spelling on disk
        # and saving one importer must clear the other, and
        # restoring it must re-report on the clean other
        # owner too.
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        self.write("helper.onx", helper)
        ambiguous_path, _ambiguous_uri = self.write(
            "helper.onyx", helper)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        main_uri, other_uri = self.open_importers(
            ("main.onx", "other.onx"), importer)
        self.assertEqual(self.latest_codes(main_uri),
                         ["ONX-E5004"])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E5004"])
        os.remove(ambiguous_path)
        self.save(main_uri)
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.write("helper.onyx", helper)
        self.save(other_uri)
        self.assertEqual(self.latest_codes(main_uri),
                         ["ONX-E5004"])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E5004"])
        self.finish()

    def test_didsave_discovers_clean_e1001_owner(self):
        # A helper signature change on disk puts ONX-E1001
        # on each importer itself; the other importer was
        # clean and contributed nothing to the helper, so
        # contribution-only discovery never queued it and
        # its clean list survived over a now-broken call.
        client = self.client
        client.initialize(root=self.tmp.name)
        helper_int = ("def inc(n: int) -> int:\n"
                      "    return n + 1\n")
        helper_str = ("def inc(n: str) -> int:\n"
                      "    return 1\n")
        self.write("helper.onx", helper_int)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        main_uri, other_uri = self.open_importers(
            ("main.onx", "other.onx"), importer)
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.write("helper.onx", helper_str)
        self.save(main_uri)
        self.assertEqual(self.latest_codes(main_uri),
                         ["ONX-E1001"])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E1001"])
        self.write("helper.onx", helper_int)
        self.save(other_uri)
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.finish()

    def test_didsave_discovery_uses_previous_and_fresh_reached(
            self):
        # Dropping the import in the saved text: only the
        # saved document's previous reached paths still name
        # the helper the other owner shares.  Adding the
        # import back in a later save: only its fresh
        # reached paths name it.  Either side alone strands
        # the other owner.
        client = self.client
        client.initialize(root=self.tmp.name)
        helper_int = ("def inc(n: int) -> int:\n"
                      "    return n + 1\n")
        helper_str = ("def inc(n: str) -> int:\n"
                      "    return 1\n")
        self.write("helper.onx", helper_int)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        main_uri, other_uri = self.open_importers(
            ("main.onx", "other.onx"), importer)
        self.assertEqual(self.latest_codes(other_uri), [])
        self.write("helper.onx", helper_str)
        self.save(main_uri,
                  text="def main() -> int:\n    return 1\n")
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri),
                         ["ONX-E1001"])
        self.write("helper.onx", helper_int)
        self.save(main_uri, text=importer)
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.finish()

    def test_didsave_discovery_is_transitive(self):
        # a shares `shared` with b, b shares `bridge` with
        # c, and a shares no reached path with c at all.
        # Both siblings change signature on disk and only a
        # saves: b is discovered through a, and c only
        # through b's reached paths -- direct discovery
        # from the saved document alone leaves c stale.
        client = self.client
        client.initialize(root=self.tmp.name)
        int_module = ("def inc(n: int) -> int:\n"
                      "    return n + 1\n")
        str_module = ("def inc(n: str) -> int:\n"
                      "    return 1\n")
        self.write("shared.onx", int_module)
        self.write("bridge.onx", int_module)
        a_text = ("import shared\n"
                  "def main() -> int:\n"
                  "    return shared.inc(1)\n")
        b_text = ("import shared\n"
                  "import bridge\n"
                  "def main() -> int:\n"
                  "    x = shared.inc(1)\n"
                  "    y = bridge.inc(2)\n"
                  "    return x + y\n")
        c_text = ("import bridge\n"
                  "def main() -> int:\n"
                  "    return bridge.inc(1)\n")
        uris = []
        for name, text in (("a.onx", a_text), ("b.onx", b_text),
                           ("c.onx", c_text)):
            _path, uri = self.write(name, text)
            uris.append(uri)
            client.open(uri, text, version=1)
        client.barrier()
        a_uri, b_uri, c_uri = uris
        for uri in uris:
            self.assertEqual(self.latest_codes(uri), [])
        self.write("shared.onx", str_module)
        self.write("bridge.onx", str_module)
        self.save(a_uri)
        self.assertEqual(self.latest_codes(a_uri),
                         ["ONX-E1001"])
        self.assertEqual(self.latest_codes(b_uri),
                         ["ONX-E1001", "ONX-E1001"])
        self.assertEqual(self.latest_codes(c_uri),
                         ["ONX-E1001"])
        self.write("shared.onx", int_module)
        self.write("bridge.onx", int_module)
        self.save(a_uri)
        for uri in uris:
            self.assertEqual(self.latest_codes(uri), [])
        self.finish()

    def test_save_all_merges_queued_didsaves(self):
        # Save All, pipelined end to end through serve():
        # every open document's didSave queued back to back
        # ahead of shutdown.  Handling each save in turn
        # re-checked every co-owner per save -- the helper
        # and its importers alone cost a batch of analyses
        # per saved importer.  Merged within the segment
        # budget (and deferred declared past it, opens and
        # saves sharing the budget), the run is bounded:
        # no document analyzes per save, unrelated saved
        # documents included (their save texts break them,
        # so skipping to the last save would leave them
        # clean when the run does analyze), and a document
        # saved twice in the run never publishes its
        # intermediate text.
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        importer_uris = []
        for i in range(16):
            _path, uri = self.write(f"main{i}.onx", importer)
            importer_uris.append(uri)
        solos = []
        for i in range(6):
            text = (f"def main() -> None:\n"
                    f"    print({i})\n")
            _path, uri = self.write(f"solo{i}.onx", text)
            solos.append((uri, text))
        documents = 1 + len(importer_uris) + len(solos)

        def open_message(uri, text):
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didOpen",
                    "params": {"textDocument": {
                        "uri": uri, "languageId": "onyx",
                        "version": 1, "text": text}}}

        def save_message(uri, text=None):
            params = {"textDocument": {"uri": uri}}
            if text is not None:
                params["text"] = text
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didSave",
                    "params": params}

        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"capabilities": {},
                        "rootUri": pathlib.Path(
                            self.tmp.name).as_uri()}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}},
            open_message(helper_uri, helper),
        ]
        messages += [open_message(uri, importer)
                     for uri in importer_uris]
        messages += [open_message(uri, text)
                     for uri, text in solos]
        # The Save All run: unrelated solos saved with
        # broken text, main0 saved broken then fixed, then
        # every other importer and the helper.
        for i, (uri, _text) in enumerate(solos):
            messages.append(save_message(
                uri,
                text=("def main() -> None:\n"
                      f"    print(undefined_solo_{i})\n")))
        messages.append(save_message(
            importer_uris[0],
            text=("def main() -> None:\n"
                  "    print(undefined_intermediate)\n")))
        messages.append(save_message(importer_uris[0],
                                     text=importer))
        messages += [save_message(uri)
                     for uri in importer_uris[1:]]
        messages.append(save_message(helper_uri))
        messages.append({"jsonrpc": "2.0", "id": 2,
                         "method": "shutdown"})
        messages.append({"jsonrpc": "2.0", "method": "exit"})
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"".join(frame(m) for m in messages)),
            out, errstream=io.StringIO())
        started = time.monotonic()
        with mock.patch.object(
                onyx_module, "Compiler",
                wraps=onyx_module.Compiler) as compiler:
            code = server.serve()
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0)
        self.assertLess(
            elapsed, 2.0,
            f"Save All behind shutdown took {elapsed:.2f}s")
        # The opens and saves together are an excess
        # burst queued ahead of shutdown, sharing the one
        # segment budget: the first handful analyze in
        # order and the rest defer, discarded declared at
        # shutdown (TwelfthReReviewBreaksTest) -- at most
        # one analysis per document plus the bounded
        # handful, never one per open plus one per save,
        # and never the whole burst before shutdown.
        self.assertLessEqual(
            compiler.call_count,
            documents
            + lsp_module.MAX_QUEUED_OPENS_BEFORE_PRIORITY,
            f"{documents} documents opened and saved "
            f"together analyzed {compiler.call_count} times")
        frames = SixthReviewBreaksTest.drain_frames(out)
        self.assertIn(
            {"jsonrpc": "2.0", "id": 2, "result": None}, frames)
        published = [m["params"] for m in frames
                     if m.get("method")
                     == "textDocument/publishDiagnostics"]

        def latest(uri):
            lists = [p["diagnostics"] for p in published
                     if p["uri"] == uri]
            return [d["code"] for d in lists[-1]] \
                if lists else None

        # Either the whole run merged and analyzed before
        # shutdown was visible (every solo's broken save
        # text published), or the excess deferred and
        # shutdown discarded it declared -- never a
        # silent partial loss.  Whatever did publish for
        # an importer or the helper is clean.
        discards = [
            m["params"]["message"] for m in frames
            if m.get("method") == "window/logMessage"
            and "shutdown: discarding" in
            m["params"]["message"]]
        if discards:
            self.assertTrue(any(
                "pending document analyses" in log
                for log in discards), discards)
        else:
            for uri, _text in solos:
                self.assertEqual(latest(uri), ["ONX-E2001"])
        for uri in importer_uris + [helper_uri]:
            self.assertIn(latest(uri), (None, []))
        intermediate = [
            d["code"] for p in published
            if p["uri"] == importer_uris[0]
            for d in p["diagnostics"]]
        self.assertNotIn("ONX-E2001", intermediate)


class SixthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the sixth re-review of the 5.3
    preparation: four breaks, each pinned with the
    reviewer's reproduction."""

    def latest_codes(self, uri):
        published = [
            m["params"]["diagnostics"]
            for m in self.client.notifications
            if m["method"]
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        self.assertTrue(published, uri)
        return [d["code"] for d in published[-1]]

    def save(self, uri, text=None):
        params = {"textDocument": {"uri": uri}}
        if text is not None:
            params["text"] = text
        self.client.notify("textDocument/didSave", params)
        self.client.barrier()

    def test_didsave_stat_snapshot_catches_disk_expansion(self):
        # The graph expands on disk past every reached set:
        # other imports bridge, bridge (not open) gains an
        # import of helper on disk and calls it badly, and
        # main -- which imports helper directly and never
        # reached bridge -- is the document saved.  Reached
        # intersection discovers nobody: other never reached
        # helper, main never reached bridge.  The stat
        # snapshot of other's reached paths names bridge as
        # changed, so other re-checks whole and bridge's
        # ONX-E1001 publishes; restoring bridge and saving
        # main again clears it the same way.
        client = self.client
        client.initialize(root=self.tmp.name)
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        self.write("helper.onx", helper)
        _bp, bridge_uri = self.write("bridge.onx", helper)
        main_text = ("import helper\n"
                     "def main() -> int:\n"
                     "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main_text)
        client.open(main_uri, main_text, version=1)
        other_text = ("import bridge\n"
                      "def main() -> int:\n"
                      "    return bridge.inc(1)\n")
        _op, other_uri = self.write("other.onx", other_text)
        client.open(other_uri, other_text, version=1)
        client.barrier()
        self.assertEqual(self.latest_codes(main_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.write("bridge.onx",
                   "import helper\n"
                   "def inc(n: int) -> int:\n"
                   "    return helper.inc('s')\n")
        self.save(main_uri)
        self.assertEqual(self.latest_codes(bridge_uri),
                         ["ONX-E1001"])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.assertEqual(self.latest_codes(main_uri), [])
        self.write("bridge.onx", helper)
        self.save(main_uri)
        self.assertEqual(self.latest_codes(bridge_uri), [])
        self.assertEqual(self.latest_codes(other_uri), [])
        self.finish()

    def test_didsave_unopened_seeds_discovery_by_path(self):
        # A didSave for a document that is not open seeds
        # discovery by its path and identity.  The helper
        # rewrite below preserves size and mtime; the
        # unopened save's own seed queues the importers in
        # both directions, whatever the stat snapshot sees.
        client = self.client
        client.initialize(root=self.tmp.name)
        helper_int = ("def inc(n: int) -> int:\n"
                      "    return n + 1\n")
        helper_str = ("def inc(n: str) -> int:\n"
                      "    return n + 1\n")
        self.assertEqual(len(helper_int), len(helper_str))
        helper_path, helper_uri = self.write("helper.onx",
                                             helper_int)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        uris = []
        for name in ("main.onx", "other.onx"):
            _path, uri = self.write(name, importer)
            uris.append(uri)
            client.open(uri, importer, version=1)
        client.barrier()
        for uri in uris:
            self.assertEqual(self.latest_codes(uri), [])
        stamp = os.stat(helper_path)
        for text, expected in ((helper_str, ["ONX-E1001"]),
                               (helper_int, [])):
            self.write("helper.onx", text)
            os.utime(helper_path,
                     ns=(stamp.st_atime_ns,
                         stamp.st_mtime_ns))
            self.save(helper_uri)
            for uri in uris:
                self.assertEqual(self.latest_codes(uri),
                                 expected)
        self.finish()

    def _in_process_server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out

    @staticmethod
    def _open_message(uri, text):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1, "text": text}}}

    def test_housekeeping_index_and_overrides_once(self):
        # Batch housekeeping was quadratic in the open
        # documents: every analysis rebuilt the overrides
        # map (a realpath per open document) and every path
        # lookup scanned and re-realpath-ed every open
        # document.  Now the overrides map is fetched once
        # for the batch and a lookup is one key computation
        # against the path-key index, however many documents
        # are open.
        server, _out = self._in_process_server()
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        uris = [helper_uri]
        server.handle(self._open_message(helper_uri, helper))
        for i in range(12):
            _path, uri = self.write(f"main{i}.onx", importer)
            uris.append(uri)
            server.handle(self._open_message(uri, importer))
        overrides_calls = []
        original = lsp_module.LspServer._open_overrides

        def counting(inner):
            overrides_calls.append(1)
            return original(inner)

        with mock.patch.object(
                onyx_module, "Compiler",
                wraps=onyx_module.Compiler) as compiler, \
                mock.patch.object(
                    lsp_module.LspServer, "_open_overrides",
                    counting):
            server._did_save_batch(
                [{"textDocument": {"uri": uri}}
                 for uri in uris])
        self.assertEqual(compiler.call_count, len(uris))
        self.assertEqual(len(overrides_calls), 1)
        last_path = os.path.join(self.tmp.name, "main11.onx")
        with mock.patch.object(
                lsp_module, "_path_key",
                wraps=lsp_module._path_key) as path_key:
            # An existing file answers from its identity
            # bucket: one stat for the query, no realpath.
            document = server._open_document_for_path(
                last_path)
            self.assertEqual(document["uri"], uris[-1])
            self.assertEqual(path_key.call_count, 0)
            # A missing candidate falls back to one path
            # key computation, still never a scan.
            missing = server._open_document_for_path(
                os.path.join(self.tmp.name, "missing.onx"))
            self.assertIsNone(missing)
            self.assertEqual(path_key.call_count, 1)

    def test_path_index_duplicate_uri_promotion(self):
        # Two URIs naming one file (a symlinked directory
        # spelling): the first opened wins the lookup, as
        # the old scan answered, and closing it promotes
        # the second instead of losing the file.
        server, _out = self._in_process_server()
        text = "def main() -> None:\n    print(1)\n"
        path, uri = self.write("solo.onx", text)
        link_dir = os.path.join(self.tmp.name, "linkdir")
        try:
            os.symlink(self.tmp.name, link_dir,
                       target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        link_uri = pathlib.Path(
            os.path.join(link_dir, "solo.onx")).as_uri()
        server.handle(self._open_message(uri, text))
        server.handle(self._open_message(link_uri, text))
        self.assertEqual(
            server._open_document_for_path(path)["uri"], uri)
        server.handle({
            "jsonrpc": "2.0",
            "method": "textDocument/didClose",
            "params": {"textDocument": {"uri": uri}}})
        self.assertEqual(
            server._open_document_for_path(path)["uri"],
            link_uri)
        server.handle({
            "jsonrpc": "2.0",
            "method": "textDocument/didClose",
            "params": {"textDocument": {"uri": link_uri}}})
        self.assertIsNone(server._open_document_for_path(path))

    def test_save_all_crosses_known_noops(self):
        # Save All with a known no-op notification queued
        # between every pair of saves -- the shape clients
        # actually send (didChangeWatchedFiles and friends
        # interleaved with the saves).  Each no-op used to
        # bound the merge run, restoring one batch of
        # co-owner re-checks per save.  Crossed, the run is
        # one batch: one analysis per open plus one per
        # document for the whole Save All.  A request
        # between saves still bounds the run, pinned below.
        for message, expected in (
                ({"method": "$/setTrace"}, True),
                ({"method":
                  "workspace/didChangeWatchedFiles"}, True),
                ({"method":
                  "workspace/didChangeConfiguration"}, True),
                ({"method": "initialized"}, True),
                ({"method": "$/unknownNotification"}, True),
                ({"method": "$/unknownRequest", "id": 9},
                 False),
                ({"method": "textDocument/didChange"}, False),
                ({"method": "$/cancelRequest"}, False),
                ({"method": "exit"}, False),
                ({"method": "initialize"}, False),
                ({"method": "textDocument/hover"}, False)):
            self.assertEqual(
                lsp_module.LspServer._is_known_noop(message),
                expected, message)
        helper = ("def inc(n: int) -> int:\n"
                  "    return n + 1\n")
        _hp, helper_uri = self.write("helper.onx", helper)
        importer = ("import helper\n"
                    "def main() -> int:\n"
                    "    return helper.inc(1)\n")
        importer_uris = []
        for i in range(8):
            _path, uri = self.write(f"main{i}.onx", importer)
            importer_uris.append(uri)
        documents = 1 + len(importer_uris)

        def message(method, params=None, request_id=None):
            payload = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                payload["params"] = params
            if request_id is not None:
                payload["id"] = request_id
            return payload

        def save_message(uri, text=None):
            params = {"textDocument": {"uri": uri}}
            if text is not None:
                params["text"] = text
            return message("textDocument/didSave", params)

        messages = [
            message("initialize",
                    {"capabilities": {},
                     "rootUri": pathlib.Path(
                         self.tmp.name).as_uri()},
                    request_id=1),
            message("initialized", {}),
            self._open_message(helper_uri, helper),
        ]
        messages += [self._open_message(uri, importer)
                     for uri in importer_uris]
        noops = [
            message("workspace/didChangeWatchedFiles",
                    {"changes": []}),
            message("$/setTrace", {"value": "off"}),
            message("workspace/didChangeConfiguration",
                    {"settings": {}}),
            message("$/unknownNotification", {}),
        ]
        for i, uri in enumerate([helper_uri]
                                + importer_uris):
            messages.append(save_message(uri))
            messages.append(noops[i % len(noops)])
        messages.append(message("shutdown", request_id=2))
        messages.append(message("exit"))
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"".join(frame(m) for m in messages)),
            out, errstream=io.StringIO())
        with mock.patch.object(
                onyx_module, "Compiler",
                wraps=onyx_module.Compiler) as compiler:
            code = server.serve()
        self.assertEqual(code, 0)
        # As above: opens and saves share the segment
        # budget ahead of shutdown -- the merged run
        # analyzes within it, no-ops crossed, and the
        # excess defers instead of analyzing per save.
        self.assertLessEqual(
            compiler.call_count,
            documents
            + lsp_module.MAX_QUEUED_OPENS_BEFORE_PRIORITY,
            f"{documents} documents saved together with "
            f"no-ops between saves analyzed "
            f"{compiler.call_count} times")
        # A request between two saves still bounds the run:
        # the intermediate saved text publishes before the
        # request answers, never merged away across it.
        solo = "def main() -> None:\n    print(1)\n"
        _sp, solo_uri = self.write("solo.onx", solo)
        broken = ("def main() -> None:\n"
                  "    print(undefined_solo)\n")
        messages = [
            message("initialize",
                    {"capabilities": {},
                     "rootUri": pathlib.Path(
                         self.tmp.name).as_uri()},
                    request_id=1),
            message("initialized", {}),
            self._open_message(solo_uri, solo),
            save_message(solo_uri, text=broken),
            message("textDocument/hover",
                    {"textDocument": {"uri": solo_uri},
                     "position": {"line": 0, "character": 5}},
                    request_id=7),
            save_message(solo_uri, text=solo),
            message("shutdown", request_id=2),
            message("exit"),
        ]
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"".join(frame(m) for m in messages)),
            out, errstream=io.StringIO())
        self.assertEqual(server.serve(), 0)
        frames = SixthReviewBreaksTest.drain_frames(out)
        published = [
            [d["code"] for d in m["params"]["diagnostics"]]
            for m in frames
            if m.get("method")
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == solo_uri]
        self.assertIn(["ONX-E2001"], published)
        self.assertEqual(published[-1], [])
        self.assertTrue(any(m.get("id") == 7 for m in frames))


class SeventhReReviewBreaksTest(LspTestCase):
    """Permanent cases for the seventh re-review of the 5.3
    preparation: four breaks, each pinned with the
    reviewer's reproduction."""

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _change(uri, text, version):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri,
                                     "version": version},
                    "contentChanges": [{"text": text}]}}

    @staticmethod
    def _save(uri):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didSave",
                "params": {"textDocument": {"uri": uri}}}

    def _request(self, server, out, messages, method, uri,
                 request_id):
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": request_id,
            "method": method,
            "params": {"textDocument": {"uri": uri},
                       "position": {"line": 2,
                                    "character": 19}}})
        answers = [m for m in messages
                   if m.get("id") == request_id]
        self.assertTrue(answers, method)
        return answers[-1]["result"]

    @staticmethod
    def _latest_codes(messages, uri):
        published = [
            m["params"]["diagnostics"] for m in messages
            if m.get("method")
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        assert published, uri
        return [d["code"] for d in published[-1]]

    def _symlink_dir(self, target, link):
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")

    @staticmethod
    def _retarget(link, target):
        try:
            os.unlink(link)
        except OSError:
            os.rmdir(link)
        os.symlink(target, link, target_is_directory=True)

    def test_same_file_two_uri_spellings_one_winner(self):
        # One file, two URI spellings, different unsaved
        # texts: the path index answered the first opened
        # while the source-overrides map was overwritten
        # by the second, so the compiler checked the
        # loser's text and hover/definition resolved the
        # winner's.  One first-opened winner in both;
        # closing it promotes the second spelling in both.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        helper_path, helper_uri = self.write("helper.onx", good)
        link_dir = os.path.join(self.tmp.name, "linkdir")
        self._symlink_dir(self.tmp.name, link_dir)
        link_uri = pathlib.Path(
            os.path.join(link_dir, "helper.onx")).as_uri()
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(link_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            server._open_document_for_path(helper_path)["uri"],
            helper_uri)
        self.assertEqual(
            server._open_overrides()[
                os.path.realpath(helper_path)], good)
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 2)
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 3)
        self.assertEqual(definition["uri"], helper_uri)
        # Editing the loser does not move the importer:
        # the winner's text is still what gets checked.
        self._send(server, out, messages,
                   self._change(link_uri, bad, 2))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        # Closing the winner promotes the loser in the
        # index and the overrides alike.
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didClose",
            "params": {"textDocument": {"uri": helper_uri}}})
        self.assertEqual(
            server._open_document_for_path(helper_path)["uri"],
            link_uri)
        self.assertEqual(
            server._open_overrides()[
                os.path.realpath(helper_path)], bad)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])

    def test_symlink_retarget_after_open_moves_document(self):
        # The helper is opened through a symlinked
        # directory pointing at a/, while main in b/
        # imports b/helper.onx from disk (broken).  The
        # cached real_path/path_key were computed at
        # didOpen and never refreshed, so retargeting the
        # link to b/ left the document shadowing a/helper
        # and main still checking the broken disk text.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        for name in ("a", "b"):
            os.makedirs(os.path.join(self.tmp.name, name))
        self.write(os.path.join("a", "helper.onx"), good)
        b_helper_path, b_helper_uri = self.write(
            os.path.join("b", "helper.onx"), bad)
        link_dir = os.path.join(self.tmp.name, "linkdir")
        self._symlink_dir(os.path.join(self.tmp.name, "a"),
                          link_dir)
        link_uri = pathlib.Path(
            os.path.join(link_dir, "helper.onx")).as_uri()
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write(
            os.path.join("b", "main.onx"), main)
        self._send(server, out, messages,
                   self._open(link_uri, good))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 2)
        self.assertEqual(definition["uri"], b_helper_uri)
        # Retarget onto b/: hover/definition now resolve
        # the open document, and a save re-checks main
        # against its unsaved good text.
        self._retarget(link_dir,
                       os.path.join(self.tmp.name, "b"))
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 3)
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 4)
        self.assertEqual(definition["uri"], link_uri)
        self._send(server, out, messages, self._save(main_uri))
        self.assertEqual(
            server.documents[link_uri]["real_path"],
            os.path.realpath(b_helper_path))
        self.assertEqual(
            server._open_document_for_path(
                b_helper_path)["uri"], link_uri)
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        # Retargeting away again restores the disk text.
        self._retarget(link_dir,
                       os.path.join(self.tmp.name, "a"))
        self._send(server, out, messages, self._save(main_uri))
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])

    def test_hover_definition_between_superseded_versions(self):
        # A helper didChange superseded by a newer queued
        # version is applied but not analyzed, so no
        # dependent batch invalidated the importer's
        # symbol index: hover/definition between the two
        # versions answered from the helper's previous
        # text, with its inferred return type and proven
        # contract status lent to the new body.
        server, out, messages = self._server()
        v1 = ("# v1 doc\n"
              "def inc(n: int):\n"
              "    ensures result > 0\n"
              "    return 1\n")
        v2 = ("\n\n# v2 doc\n"
              "def inc(n: int):\n"
              "    ensures result > 0\n"
              "    return 's'\n")
        v3 = ("# v3 doc\n"
              "def inc(n: int):\n"
              "    ensures result > 0\n"
              "    return 2\n")
        _hp, helper_uri = self.write("helper.onx", v1)
        main = ("import helper\n"
                "def main():\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, v1))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 2)
        self.assertIn("v1 doc", hover["contents"]["value"])
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        self.assertIn("# proven", hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 3)
        self.assertEqual(
            definition["range"]["start"]["line"], 1)
        # v2 is superseded by the queued v3: applied, not
        # analyzed.  Hover/definition in between see v2's
        # text and line, without v1's enrichment.
        self._send(server, out, messages,
                   self._change(helper_uri, v2, 2),
                   superseded=True)
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 4)
        self.assertIn("v2 doc", hover["contents"]["value"])
        self.assertNotIn("v1 doc", hover["contents"]["value"])
        self.assertNotIn("-> int", hover["contents"]["value"])
        self.assertNotIn("# proven",
                         hover["contents"]["value"])
        self.assertIn("ensures result > 0",
                      hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 5)
        self.assertEqual(
            definition["range"]["start"]["line"], 3)
        # The newest version analyzes and enrichment
        # describes the current text again.
        self._send(server, out, messages,
                   self._change(helper_uri, v3, 3))
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 6)
        self.assertIn("v3 doc", hover["contents"]["value"])
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        self.assertIn("# proven", hover["contents"]["value"])

    def test_stat_snapshot_before_analysis_catches_change(self):
        # The stat snapshot was taken after the analysis,
        # so a helper changed while the compiler ran was
        # recorded at its new signature and the next save
        # compared equal: diagnostics computed from the
        # old bytes survived.  Signatures now snapshot
        # before the compiler runs, for loaded modules
        # and for import candidates alike.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        helper_path, _hu = self.write("helper.onx", good)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        solo = "def main() -> None:\n    print(1)\n"
        _sp, solo_uri = self.write("solo.onx", solo)
        self._send(server, out, messages,
                   self._open(solo_uri, solo))
        original = onyx_module.Compiler
        done = []

        def break_helper_once(*args, **kwargs):
            compiler = original(*args, **kwargs)
            if not done:
                done.append(True)
                self.write("helper.onx", bad)
            return compiler

        with mock.patch.object(onyx_module, "Compiler",
                               break_helper_once):
            self._send(server, out, messages,
                       self._open(main_uri, main))
        # The compiler read the good helper; the broken
        # bytes landed during the analysis.
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        self._send(server, out, messages, self._save(solo_uri))
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        # Restoring the helper and saving discovers the
        # fix the same way.
        self.write("helper.onx", good)
        self._send(server, out, messages, self._save(solo_uri))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        # A candidate created during the analysis: the
        # missing-module diagnostic must not survive the
        # next save either.
        other = ("import missingmod\n"
                 "def main() -> int:\n"
                 "    return missingmod.inc(1)\n")
        _op, other_uri = self.write("other.onx", other)
        created = []

        def create_missing_once(*args, **kwargs):
            try:
                return original(*args, **kwargs)
            finally:
                if not created:
                    created.append(True)
                    self.write("missingmod.onx", good)

        with mock.patch.object(onyx_module, "Compiler",
                               create_missing_once):
            self._send(server, out, messages,
                       self._open(other_uri, other))
        self.assertEqual(
            self._latest_codes(messages, other_uri),
            ["ONX-E5001"])
        self._send(server, out, messages, self._save(solo_uri))
        self.assertEqual(
            self._latest_codes(messages, other_uri), [])

    def test_stat_snapshot_compared_with_compiler_read(self):
        # A rewrite during the analysis that preserves
        # size and mtime must not be recorded as the state
        # the diagnostics describe: the loaded module is
        # compared with the hash of the source the compiler
        # actually read, and a mismatch marks the path
        # unmatchable for the next save (the signature's
        # ctime moves on such a rewrite too).
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1    \n")
        self.assertEqual(len(good), len(bad))
        helper_path, _hu = self.write("helper.onx", good)
        stamp = os.stat(helper_path)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        solo = "def main() -> None:\n    print(1)\n"
        _sp, solo_uri = self.write("solo.onx", solo)
        self._send(server, out, messages,
                   self._open(solo_uri, solo))
        original = onyx_module.Compiler
        done = []

        def rewrite_preserving_stat_once(*args, **kwargs):
            compiler = original(*args, **kwargs)
            if not done:
                done.append(True)
                self.write("helper.onx", bad)
                os.utime(helper_path,
                         ns=(stamp.st_atime_ns,
                             stamp.st_mtime_ns))
            return compiler

        with mock.patch.object(
                onyx_module, "Compiler",
                rewrite_preserving_stat_once):
            self._send(server, out, messages,
                       self._open(main_uri, main))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        self._send(server, out, messages, self._save(solo_uri))
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])



    def test_stat_snapshot_hash_covers_structural_error(self):
        # A syntax error in the helper raises out of the
        # compiler constructor, so no compiler returns
        # the hashes of what it read; the before-analysis
        # candidate hash still catches a preserved-stat
        # rewrite that landed during the analysis.
        server, out, messages = self._server()
        broken = ("def inc(n: int) -> int:\n"
                  "    return n +\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        bad += " " * (len(broken) - len(bad))
        self.assertEqual(len(broken), len(bad))
        helper_path, helper_uri = self.write(
            "helper.onx", broken)
        stamp = os.stat(helper_path)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        solo = "def main() -> None:\n    print(1)\n"
        _sp, solo_uri = self.write("solo.onx", solo)
        self._send(server, out, messages,
                   self._open(solo_uri, solo))
        original = onyx_module.Compiler
        done = []

        def rewrite_once(*args, **kwargs):
            try:
                return original(*args, **kwargs)
            finally:
                if not done:
                    done.append(True)
                    self.write("helper.onx", bad)
                    os.utime(helper_path,
                             ns=(stamp.st_atime_ns,
                                 stamp.st_mtime_ns))

        with mock.patch.object(onyx_module, "Compiler",
                               rewrite_once):
            self._send(server, out, messages,
                       self._open(main_uri, main))
        self.assertTrue(
            self._latest_codes(messages, helper_uri))
        self._send(server, out, messages, self._save(solo_uri))
        self.assertEqual(
            self._latest_codes(messages, helper_uri), [])
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])


class EighthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the eighth re-review of the 5.3
    preparation: two breaks, each pinned with the
    reviewer's reproduction."""

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _change(uri, text, version):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri,
                                     "version": version},
                    "contentChanges": [{"text": text}]}}

    @staticmethod
    def _close(uri):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didClose",
                "params": {"textDocument": {"uri": uri}}}

    @staticmethod
    def _save(uri):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didSave",
                "params": {"textDocument": {"uri": uri}}}

    def _request(self, server, out, messages, method, uri,
                 request_id, character=18):
        # Line 2 is "    return alias.inc(1)" in the cases
        # below: character 18 sits inside "inc".
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": request_id,
            "method": method,
            "params": {"textDocument": {"uri": uri},
                       "position": {"line": 2,
                                    "character": character}}})
        answers = [m for m in messages
                   if m.get("id") == request_id]
        self.assertTrue(answers, method)
        return answers[-1]["result"]

    @staticmethod
    def _latest_codes(messages, uri):
        published = [
            m["params"]["diagnostics"] for m in messages
            if m.get("method")
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        assert published, uri
        return [d["code"] for d in published[-1]]

    def _hardlink(self, source, name):
        path = os.path.join(self.tmp.name, name)
        try:
            os.link(source, path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        return path, pathlib.Path(path).as_uri()

    def test_hardlink_two_names_one_winner(self):
        # One file, two hardlink names, different unsaved
        # texts: the real paths differ, so the path index
        # and the overrides map treated them as two files
        # and the compiler checked whichever spelling the
        # import named.  Identity (st_dev, st_ino) groups
        # them under one first-opened winner in both -- a
        # third hardlink name nobody opened resolves to
        # the winner too -- and closing the winner
        # promotes the second name in both.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        bad2 = ("def inc(n: str) -> int:\n"
                "    return 2\n")
        helper_path, helper_uri = self.write("helper.onx",
                                             good)
        alias_path, alias_uri = self._hardlink(
            helper_path, "alias.onx")
        third_path, _third_uri = self._hardlink(
            helper_path, "third.onx")
        self.assertNotEqual(os.path.realpath(helper_path),
                            os.path.realpath(alias_path))
        main = ("import alias\n"
                "def main() -> int:\n"
                "    return alias.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(alias_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        for path in (helper_path, alias_path, third_path):
            self.assertEqual(
                server._open_document_for_path(path)["uri"],
                helper_uri, path)
        overrides = server._open_overrides()
        self.assertEqual(
            overrides[os.path.realpath(alias_path)], good)
        self.assertEqual(
            overrides.get(os.path.realpath(third_path)), good)
        self.assertIn(os.path.realpath(third_path), overrides)
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 2)
        self.assertIn("def inc(n: int) -> int",
                      hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 3)
        self.assertEqual(definition["uri"], helper_uri)
        # Editing the loser does not move the importer:
        # the winner's text is still what gets checked.
        self._send(server, out, messages,
                   self._change(alias_uri, bad2, 2))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        # Closing the winner promotes the second name in
        # the index and the overrides alike, third name
        # included, and the importer re-checks against it.
        self._send(server, out, messages,
                   self._close(helper_uri))
        for path in (alias_path, third_path):
            self.assertEqual(
                server._open_document_for_path(path)["uri"],
                alias_uri, path)
        overrides = server._open_overrides()
        self.assertEqual(
            overrides[os.path.realpath(alias_path)], bad2)
        self.assertEqual(
            overrides.get(os.path.realpath(third_path)), bad2)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])

    def test_hardlink_import_through_unopened_name(self):
        # Only one hardlink name is open, with unsaved
        # text; the importer names a second, unopened
        # name.  The overrides map keyed the open spelling
        # alone, so the compiler read the stale disk bytes
        # while the index missed the open document: the
        # import checked clean against a helper the editor
        # shows broken.  Identity resolves both, editing
        # the winner re-checks the importer that reached
        # the other name, and closing it returns the
        # importer to the disk text.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        helper_path, helper_uri = self.write("helper.onx",
                                             good)
        alias_path, _alias_uri = self._hardlink(
            helper_path, "alias.onx")
        main = ("import alias\n"
                "def main() -> int:\n"
                "    return alias.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            server._open_document_for_path(alias_path)["uri"],
            helper_uri)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        hover = self._request(
            server, out, messages, "textDocument/hover",
            main_uri, 2)
        self.assertIn("def inc(n: str) -> int",
                      hover["contents"]["value"])
        definition = self._request(
            server, out, messages, "textDocument/definition",
            main_uri, 3)
        self.assertEqual(definition["uri"], helper_uri)
        # The importer reached the identity, not the
        # helper's path key: fixing the winner still
        # re-checks it, and breaking it again does too.
        self._send(server, out, messages,
                   self._change(helper_uri, good, 2))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        self._send(server, out, messages,
                   self._change(helper_uri, bad, 3))
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        # Closing the only open name returns the importer
        # to the good disk text.
        self._send(server, out, messages,
                   self._close(helper_uri))
        self.assertIsNone(
            server._open_document_for_path(alias_path))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])

    def test_missing_file_path_fallback_then_hardlink(self):
        # A document whose file does not exist yet has no
        # identity: it groups by path key alone and
        # distinct missing paths stay distinct (module
        # resolution still needs the file to exist, so the
        # importer reports it missing for now).  When the
        # file is later created as a hardlink and the
        # other name opens, the refresh groups the first
        # document by identity -- it stays the winner, and
        # closing it promotes the second name.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        helper_path = os.path.join(self.tmp.name,
                                   "helper.onx")
        helper_uri = pathlib.Path(helper_path).as_uri()
        other_path = os.path.join(self.tmp.name, "other.onx")
        other_uri = pathlib.Path(other_path).as_uri()
        self.assertIsNone(lsp_module._file_identity(
            helper_path))
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(other_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            server._open_document_for_path(helper_path)
            ["uri"], helper_uri)
        self.assertEqual(
            server._open_document_for_path(other_path)
            ["uri"], other_uri)
        self.assertIsNone(server._open_document_for_path(
            os.path.join(self.tmp.name, "third.onx")))
        overrides = server._open_overrides()
        self.assertEqual(
            overrides[os.path.realpath(helper_path)], good)
        self.assertEqual(
            overrides[os.path.realpath(other_path)], bad)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E5001"])
        # The file appears as a hardlink: alias.onx is
        # created with the good text and linked onto the
        # helper's path, then opened with the bad text.
        alias_path, alias_uri = self.write("alias.onx", good)
        try:
            os.link(alias_path, helper_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        self._send(server, out, messages,
                   self._open(alias_uri, bad))
        self.assertEqual(
            server._open_document_for_path(alias_path)
            ["uri"], helper_uri)
        self.assertEqual(
            server._open_overrides()[
                os.path.realpath(alias_path)], good)
        # The identity move poisoned the importer's stat
        # snapshot, so its next save re-checks whole and
        # the missing-module error clears against the
        # winner's good text, not the loser's bad text.
        self._send(server, out, messages,
                   self._save(main_uri))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        # Closing the first-opened winner promotes the
        # hardlink name, and the importer -- which reached
        # the helper's path before any identity existed --
        # re-checks against the promoted bad text.
        self._send(server, out, messages,
                   self._close(helper_uri))
        self.assertEqual(
            server._open_document_for_path(alias_path)
            ["uri"], alias_uri)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])

    def test_stat_signature_carries_device_and_ctime(self):
        # The signature carried (mode, inode, mtime, size):
        # an inode names a file only on one device, and a
        # rewrite preserving size and mtime compared equal.
        # It now carries st_dev and st_ctime_ns, and the
        # identity helper falls back (None) when the
        # platform reports no inode.
        path, _uri = self.write(
            "solo.onx", "def main() -> None:\n    print(1)\n")
        stamp = os.stat(path)
        self.assertEqual(
            lsp_module.LspServer._stat_signature(path),
            (stamp.st_dev, stamp.st_ino, stamp.st_mode,
             stamp.st_mtime_ns, stamp.st_ctime_ns,
             stamp.st_size))
        self.assertEqual(lsp_module._file_identity(path),
                         (stamp.st_dev, stamp.st_ino))
        missing = os.path.join(self.tmp.name, "missing.onx")
        self.assertIsNone(
            lsp_module.LspServer._stat_signature(missing))
        self.assertIsNone(lsp_module._file_identity(missing))
        fake = mock.Mock(st_dev=7, st_ino=9, st_mode=0o100644,
                         st_mtime_ns=11, st_ctime_ns=13,
                         st_size=17)
        with mock.patch.object(lsp_module.os, "stat",
                               return_value=fake):
            self.assertEqual(
                lsp_module.LspServer._stat_signature(path),
                (7, 9, 0o100644, 11, 13, 17))
            self.assertEqual(
                lsp_module._file_identity(path), (7, 9))
        fake.st_ino = 0
        with mock.patch.object(lsp_module.os, "stat",
                               return_value=fake):
            self.assertIsNone(
                lsp_module._file_identity(path))

    def test_stat_ctime_catches_preserved_mtime_rewrite(self):
        # A helper rewritten on disk preserving size and
        # mtime: the old signature compared equal, so
        # saving an unrelated document left the importer's
        # clean list standing over broken bytes.  Ctime
        # cannot be restored by utime, so the signature
        # moves and the save discovers the change in both
        # directions.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1    \n")
        self.assertEqual(len(good), len(bad))
        helper_path, _hu = self.write("helper.onx", good)
        stamp = os.stat(helper_path)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        solo = "def main() -> None:\n    print(1)\n"
        _sp, solo_uri = self.write("solo.onx", solo)
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self._send(server, out, messages,
                   self._open(solo_uri, solo))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        for text, expected in ((bad, ["ONX-E1001"]),
                               (good, [])):
            self.write("helper.onx", text)
            os.utime(helper_path,
                     ns=(stamp.st_atime_ns,
                         stamp.st_mtime_ns))
            now = os.stat(helper_path)
            self.assertEqual(now.st_size, stamp.st_size)
            self.assertEqual(now.st_mtime_ns,
                             stamp.st_mtime_ns)
            if now.st_ctime_ns == stamp.st_ctime_ns:
                # A platform whose ctime does not move on
                # an in-place rewrite (Windows reports the
                # creation time): the unit case above pins
                # the field; this discovery cannot run.
                self.skipTest(
                    "ctime does not move on rewrite here")
            self._send(server, out, messages,
                       self._save(solo_uri))
            self.assertEqual(
                self._latest_codes(messages, main_uri),
                expected)


class SourceOverridesMergeTest(LspTestCase):
    """Permanent cases for the source-overrides merge
    breaks: caller precedence by file identity over
    explicit package keys, presence gated on `is not
    None` rather than truthiness, and no mutable state
    shared by reference between caller, package, merged
    map, or copy."""

    def _hardlinks(self):
        helper_path, helper_uri = self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + 1\n")
        paths = [helper_path]
        for name in ("alias.onx", "third.onx"):
            path = os.path.join(self.tmp.name, name)
            try:
                os.link(helper_path, path)
            except (OSError, NotImplementedError):
                self.skipTest("hardlinks unavailable")
            paths.append(path)
        other_path, _other_uri = self.write(
            "other.onx",
            "def dec(n: int) -> int:\n    return n - 1\n")
        identity = lsp_module._file_identity(helper_path)
        self.assertIsNotNone(identity)
        return helper_path, helper_uri, paths, other_path, \
            identity

    def test_merged_over_caller_identity_wins(self):
        _helper, _uri, paths, other_path, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        other_key = os.path.realpath(other_path)
        # Identity-only caller (empty explicit map): the
        # explicit package key for the same file, spelled
        # through a hardlink name, takes the caller's
        # text; the unrelated package key is untouched.
        package = {keys[1]: "held", other_key: "other held"}
        caller = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "caller"})
        merged = caller.merged_over(package)
        self.assertIsInstance(
            merged, lsp_module._SourceOverrides)
        for key in keys:
            self.assertEqual(merged.get(key), "caller", key)
            self.assertIn(key, merged)
        self.assertEqual(merged.get(other_key), "other held")
        # No sharing by reference in any direction.
        caller._identity_texts[identity] = "mutated caller"
        package[keys[1]] = "mutated package"
        self.assertEqual(merged.get(keys[1]), "caller")
        self.assertEqual(merged.get(keys[2]), "caller")
        merged._identity_texts[identity] = "mutated merged"
        merged[keys[1]] = "mutated merged"
        self.assertEqual(caller._identity_texts[identity],
                         "mutated caller")
        self.assertEqual(package[keys[1]],
                         "mutated package")
        # A caller explicit key alone (no identity text)
        # also wins over the package explicit key and the
        # package identity entry for the same file.
        package = lsp_module._SourceOverrides(
            {keys[1]: "held"},
            identity_texts={identity: "held"})
        caller = lsp_module._SourceOverrides(
            {keys[0]: "caller"})
        merged = caller.merged_over(package)
        for key in keys:
            self.assertEqual(merged.get(key), "caller", key)
        # An entirely empty caller is still an
        # identity-resolving map after the merge, and a
        # None package side merges to a fresh copy.
        merged = lsp_module._SourceOverrides(
            identity_texts={}).merged_over(
                {keys[0]: "held"})
        self.assertIsInstance(
            merged, lsp_module._SourceOverrides)
        self.assertEqual(merged.get(keys[0]), "held")
        caller = lsp_module._SourceOverrides(
            {keys[0]: "caller"},
            identity_texts={identity: "caller"})
        merged = caller.merged_over(None)
        self.assertIsNot(merged, caller)
        self.assertIsNot(merged._identity_texts,
                         caller._identity_texts)
        self.assertEqual(merged.get(keys[2]), "caller")

    def test_copy_and_init_do_not_share_identity_texts(self):
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        key = os.path.realpath(paths[0])
        identity_texts = {identity: "caller"}
        overrides = lsp_module._SourceOverrides(
            {key: "caller"}, identity_texts=identity_texts)
        identity_texts[identity] = "mutated input"
        self.assertEqual(
            overrides._identity_texts[identity], "caller")
        copied = overrides.copy()
        self.assertIsInstance(
            copied, lsp_module._SourceOverrides)
        copied[key] = "mutated copy"
        copied._identity_texts[identity] = "mutated copy"
        self.assertEqual(overrides.get(key), "caller")
        self.assertEqual(
            overrides._identity_texts[identity], "caller")
        overrides._identity_texts[identity] = \
            "mutated original"
        self.assertEqual(
            copied._identity_texts[identity],
            "mutated copy")

    def test_explicit_keys_promoted_to_identity(self):
        # Permanent cases for the explicit-key promotion
        # break: merged_over rewrote the named package key
        # but never promoted an explicit key to an identity
        # text unless an identity entry already existed, so
        # a third spelling of the file fell through to the
        # bytes on disk (disk 111, held 222, caller 333 in
        # the reviewer's reproduction).
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        # Caller explicit-only over plain held: every
        # spelling reads the caller's text.
        merged = lsp_module._SourceOverrides(
            {keys[0]: "333"}).merged_over({keys[1]: "222"})
        for key in keys:
            self.assertEqual(merged.get(key), "333", key)
            self.assertIn(key, merged)
        # Empty caller over plain held: the held explicit
        # key is promoted underneath, so the third
        # spelling reads the held text, not disk.
        merged = lsp_module._SourceOverrides().merged_over(
            {keys[1]: "222"})
        for key in keys:
            self.assertEqual(merged.get(key), "222", key)
            self.assertIn(key, merged)
        # Caller explicit-only over no package side at
        # all still promotes.
        merged = lsp_module._SourceOverrides(
            {keys[0]: "333"}).merged_over(None)
        self.assertEqual(merged.get(keys[2]), "333")
        self.assertIn(keys[2], merged)
        # The first explicit spelling of a file is the one
        # promoted; later explicit spellings keep their
        # own text under their own key, on both sides.
        merged = lsp_module._SourceOverrides(
            {keys[0]: "first", keys[1]: "second"}
        ).merged_over({})
        self.assertEqual(merged.get(keys[2]), "first")
        self.assertEqual(merged.get(keys[1]), "second")
        merged = lsp_module._SourceOverrides().merged_over(
            {keys[0]: "first held", keys[1]: "second held"})
        self.assertEqual(merged.get(keys[2]), "first held")
        self.assertEqual(merged.get(keys[1]), "second held")
        # A declared identity winner is never displaced by
        # a promotion from its own side: caller
        # explicit+identity keeps the identity text for
        # unopened and package spellings and the explicit
        # text under its own key; package
        # explicit+identity under an empty caller likewise.
        merged = lsp_module._SourceOverrides(
            {keys[0]: "caller explicit"},
            identity_texts={identity: "caller winner"}
        ).merged_over({keys[1]: "222"})
        self.assertEqual(merged.get(keys[0]),
                         "caller explicit")
        self.assertEqual(merged.get(keys[1]),
                         "caller winner")
        self.assertEqual(merged.get(keys[2]),
                         "caller winner")
        package = lsp_module._SourceOverrides(
            {keys[1]: "held explicit"},
            identity_texts={identity: "held winner"})
        merged = lsp_module._SourceOverrides().merged_over(
            package)
        self.assertEqual(merged.get(keys[1]),
                         "held explicit")
        self.assertEqual(merged.get(keys[2]),
                         "held winner")
        # Promotion shares nothing by reference: mutating
        # either input afterwards does not move the merged
        # identity text.
        caller = lsp_module._SourceOverrides(
            {keys[0]: "333"})
        package = {keys[1]: "222"}
        merged = caller.merged_over(package)
        caller[keys[0]] = "mutated caller"
        package[keys[1]] = "mutated package"
        self.assertEqual(merged.get(keys[2]), "333")
        self.assertIsNot(merged._identity_texts,
                         caller._identity_texts)

    def test_pop_and_clear_remove_identity(self):
        # pop/clear used to leave the identity texts
        # behind, so a cleared or popped override still
        # resolved through an unopened spelling.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        self.assertEqual(overrides.pop(keys[0]), "333")
        self.assertNotIn(keys[2], overrides)
        self.assertIsNone(overrides.get(keys[2]))
        # An identity-only entry pops by any spelling of
        # the file.
        overrides = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        self.assertEqual(overrides.pop(keys[2]), "winner")
        self.assertNotIn(keys[0], overrides)
        # Popping an unopened spelling removes the
        # identity text it resolves through and leaves
        # explicit spellings in place.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "explicit"},
            identity_texts={identity: "winner"})
        self.assertEqual(overrides.pop(keys[2]), "winner")
        self.assertEqual(overrides.get(keys[0]), "explicit")
        self.assertNotIn(keys[2], overrides)
        # While another explicit spelling remains, the
        # identity winner is kept.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "first", keys[1]: "second"},
            identity_texts={identity: "winner"})
        self.assertEqual(overrides.pop(keys[0]), "first")
        self.assertEqual(overrides.get(keys[2]), "winner")
        # The popped spelling is now an unopened spelling
        # of a file with an identity winner, so popping it
        # again returns (and removes) that winner; only
        # then is it missing, with dict behaviour.  Del of
        # the last explicit spelling removes the identity
        # too.
        self.assertEqual(overrides.pop(keys[0]), "winner")
        self.assertNotIn(keys[2], overrides)
        self.assertEqual(
            overrides.pop(keys[0], "default"), "default")
        with self.assertRaises(KeyError):
            overrides.pop(keys[0])
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        del overrides[keys[0]]
        self.assertNotIn(keys[2], overrides)
        with self.assertRaises(KeyError):
            del overrides[keys[0]]
        # clear removes explicit spellings and identity
        # texts alike.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        overrides.clear()
        self.assertEqual(len(overrides), 0)
        self.assertEqual(overrides._identity_texts, {})
        self.assertNotIn(keys[2], overrides)
        self.assertIsNone(overrides.get(keys[2]))

    def test_popitem_removes_identity(self):
        # popitem used to be dict's: it removed the last
        # explicit spelling and left the identity text, so
        # a third hardlink name resurrected the popped
        # override.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        self.assertEqual(
            overrides.popitem(), (keys[0], "333"))
        self.assertNotIn(keys[2], overrides)
        self.assertIsNone(overrides.get(keys[2]))
        self.assertEqual(overrides._identity_texts, {})
        self.assertEqual(
            overrides._explicit_identities, {})
        with self.assertRaises(KeyError):
            overrides.popitem()
        # While another explicit spelling remains, the
        # identity winner is kept, exactly as pop keeps
        # it; popping the last one removes it.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "first", keys[1]: "second"},
            identity_texts={identity: "winner"})
        self.assertEqual(
            overrides.popitem(), (keys[1], "second"))
        self.assertEqual(overrides.get(keys[2]), "winner")
        self.assertEqual(
            overrides.popitem(), (keys[0], "first"))
        self.assertNotIn(keys[2], overrides)
        # An identity-only map has no explicit spelling to
        # name: popitem raises like an empty dict and the
        # winner stays for pop by any spelling.
        overrides = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        with self.assertRaises(KeyError):
            overrides.popitem()
        self.assertEqual(overrides.get(keys[2]), "winner")
        self.assertEqual(overrides.pop(keys[2]), "winner")

    def test_registered_identity_survives_unlink(self):
        # The identity was statted at deletion/merge time,
        # so unlinking the last explicit spelling's file
        # first stranded its identity text (pop/del left
        # it for a third name) and an explicit-only caller
        # whose spelling was deleted before merged_over
        # lost its win to the held text.  Identities are
        # registered at creation/insertion instead.
        helper_path, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        popped = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        deleted = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        copied = popped.copy()
        inserted = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        inserted[keys[0]] = "explicit"
        updated = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        updated.update({keys[0]: "explicit"})
        caller = lsp_module._SourceOverrides(
            {keys[0]: "caller"})
        caller_alone = lsp_module._SourceOverrides(
            {keys[0]: "caller"})
        package = lsp_module._SourceOverrides(
            {keys[1]: "held"})
        package_alone = lsp_module._SourceOverrides(
            {keys[1]: "held"})
        identity_caller = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "caller"})
        os.unlink(helper_path)
        # pop/del/copy of the last explicit spelling
        # remove the identity even though its file is
        # gone; the third name stays on disk throughout.
        self.assertEqual(popped.pop(keys[0]), "333")
        self.assertNotIn(keys[2], popped)
        self.assertIsNone(popped.get(keys[2]))
        del deleted[keys[0]]
        self.assertNotIn(keys[2], deleted)
        self.assertEqual(copied.pop(keys[0]), "333")
        self.assertNotIn(keys[2], copied)
        # Spellings inserted by setitem/update registered
        # their identity the same way.
        self.assertEqual(inserted.pop(keys[0]), "explicit")
        self.assertNotIn(keys[2], inserted)
        self.assertEqual(updated.pop(keys[0]), "explicit")
        self.assertNotIn(keys[2], updated)
        # An explicit-only caller deleted before the merge
        # still wins over the held explicit key and the
        # third spelling, and the merged map's own
        # registration lets its last explicit spelling pop
        # the identity afterwards.
        merged = caller.merged_over({keys[1]: "held"})
        for key in keys:
            self.assertEqual(merged.get(key), "caller", key)
        merged_alone = caller_alone.merged_over(None)
        self.assertEqual(merged_alone.get(keys[2]),
                         "caller")
        self.assertEqual(
            merged_alone.pop(keys[0]), "caller")
        self.assertNotIn(keys[2], merged_alone)
        # Symmetrically, a package explicit spelling
        # deleted before the merge is still rewritten by
        # a caller identity winner, and still promotes
        # under an empty caller.
        os.unlink(paths[1])
        merged = identity_caller.merged_over(package)
        for key in keys[1:]:
            self.assertEqual(merged.get(key), "caller", key)
        merged = lsp_module._SourceOverrides().merged_over(
            package_alone)
        for key in keys[1:]:
            self.assertEqual(merged.get(key), "held", key)

    def test_mutation_keeps_identity_consistent(self):
        # __setitem__/update/|= updated the explicit text
        # and left a stale identity text for unopened
        # spellings, setdefault inserted beside an identity
        # winner it claimed was present, and `o | {}` came
        # back a plain dict with the identity dropped.
        _helper, _uri, paths, other_path, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        other_key = os.path.realpath(other_path)
        # An identity text mirroring the first spelling's
        # text moves with it, through every mutator.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "old"},
            identity_texts={identity: "old"})
        overrides[keys[0]] = "new"
        self.assertEqual(overrides.get(keys[2]), "new")
        overrides.update({keys[0]: "newer"})
        self.assertEqual(overrides.get(keys[2]), "newer")
        overrides |= {keys[0]: "newest"}
        self.assertEqual(overrides.get(keys[2]), "newest")
        # A declared identity winner differing from the
        # explicit text stands; a later spelling's edit
        # does not move the first spelling's promotion.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "334"})
        overrides[keys[0]] = "new"
        self.assertEqual(overrides.get(keys[0]), "new")
        self.assertEqual(overrides.get(keys[2]), "334")
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "first", keys[1]: "second"},
            identity_texts={identity: "first"})
        overrides[keys[1]] = "second new"
        self.assertEqual(overrides.get(keys[2]), "first")
        overrides[keys[0]] = "first new"
        self.assertEqual(
            overrides.get(keys[2]), "first new")
        # setdefault honours presence by identity, and
        # inserts (registering) only when truly absent.
        overrides = lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        self.assertEqual(
            overrides.setdefault(keys[0], "new"), "winner")
        self.assertEqual(dict(overrides), {})
        self.assertEqual(
            overrides.setdefault(other_key, "other"),
            "other")
        self.assertEqual(
            overrides.setdefault(other_key, "changed"),
            "other")
        self.assertEqual(overrides.get(keys[2]), "winner")
        # `|` and `|=` keep the type, the identity, and
        # the mirror rule, without mutating the original.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "old"},
            identity_texts={identity: "old"})
        merged = overrides | {}
        self.assertIsInstance(
            merged, lsp_module._SourceOverrides)
        self.assertEqual(merged.get(keys[2]), "old")
        merged = overrides | {keys[0]: "new"}
        self.assertEqual(merged.get(keys[2]), "new")
        self.assertEqual(overrides.get(keys[2]), "old")
        merged = {} | overrides
        self.assertIsInstance(
            merged, lsp_module._SourceOverrides)
        self.assertEqual(merged.get(keys[2]), "old")
        merged = overrides | lsp_module._SourceOverrides(
            {}, identity_texts={identity: "winner"})
        self.assertEqual(merged.get(keys[2]), "winner")
        with self.assertRaises(TypeError):
            overrides | "not-a-mapping"
        # update from a protocol map adopts its identity
        # winner and its registrations, so a spelling
        # deleted since registration still pops its
        # identity; wrapping a map in the constructor
        # inherits the same state.
        adopted = lsp_module._SourceOverrides(
            {keys[0]: "adopted"},
            identity_texts={identity: "adopted"})
        wrapped = lsp_module._SourceOverrides(adopted)
        self.assertEqual(wrapped.get(keys[2]), "adopted")
        os.unlink(paths[0])
        overrides = lsp_module._SourceOverrides()
        overrides.update(adopted)
        self.assertEqual(overrides.get(keys[2]), "adopted")
        self.assertEqual(
            overrides.pop(keys[0]), "adopted")
        self.assertNotIn(keys[2], overrides)
        self.assertEqual(wrapped.pop(keys[0]), "adopted")
        self.assertNotIn(keys[2], wrapped)

    def test_setitem_after_spelling_recreated(self):
        # Replacing the first spelling after its name was
        # recreated as a different file moves its identity
        # promotion to the new file: the old file's other
        # names stop resolving to the new text.
        helper_path, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "old"},
            identity_texts={identity: "old"})
        os.unlink(helper_path)
        self.write(
            "helper.onx",
            "def inc(n: int) -> int:\n    return n + 9\n")
        fourth_path = os.path.join(
            self.tmp.name, "fourth.onx")
        try:
            os.link(helper_path, fourth_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        fourth_key = os.path.realpath(fourth_path)
        self.assertNotEqual(
            lsp_module._file_identity(helper_path),
            identity)
        overrides[keys[0]] = "new"
        self.assertEqual(overrides.get(keys[0]), "new")
        self.assertEqual(overrides.get(fourth_key), "new")
        self.assertNotIn(keys[2], overrides)
        self.assertIsNone(overrides.get(keys[2]))

    def test_non_str_override_values_rejected(self):
        # A None/bytes/int override value is refused at
        # creation and at merge, never read back as absence
        # (disk) or as a raw AttributeError downstream.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        for bad in (None, b"bytes", 333):
            with self.assertRaises(TypeError):
                lsp_module._SourceOverrides({keys[0]: bad})
            with self.assertRaises(TypeError):
                lsp_module._SourceOverrides(
                    {}, identity_texts={identity: bad})
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides(
                {}, identity_texts="not-a-dict")
        # Planted past the mutation guard after creation
        # (dict.__setitem__ directly; ordinary mutation
        # refuses a non-str, see the permanent cases
        # below), on either side of a merge -- including
        # a package value the caller would have
        # overridden, which must be reported, not
        # silently discarded.
        caller = lsp_module._SourceOverrides(
            {keys[0]: "333"})
        dict.__setitem__(caller, keys[0], None)
        with self.assertRaises(TypeError):
            caller.merged_over({keys[1]: "222"})
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides(
                {keys[0]: "333"}).merged_over(
                    {keys[1]: None})
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides().merged_over(
                {keys[1]: b"held"})
        # A non-mapping package side is a clear TypeError;
        # a package side claiming a non-dict identity map
        # is treated as a plain explicit map (its explicit
        # key still promotes), never adopted as identity.
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides().merged_over(
                "not-a-mapping")

        class ClaimedIdentity(dict):
            _identity_texts = "not-a-dict"

        merged = lsp_module._SourceOverrides().merged_over(
            ClaimedIdentity({keys[1]: "222"}))
        self.assertEqual(merged.get(keys[2]), "222")

    def test_claimed_identity_and_registration_not_adopted(self):
        # A package side merely claiming _identity_texts
        # (no merged_over) had its claimed identity adopted
        # by merged_over, replacing the held 222 with the
        # claimed 999, while a claimed caller identity was
        # refused by the wrap: the same claim, opposite
        # answers by side.  Identity texts and
        # registrations are now adopted from either side
        # only when it speaks the protocol (dict +
        # identity dict + callable merged_over) or is the
        # real type.
        _helper, _uri, paths, other_path, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        other_key = os.path.realpath(other_path)

        class Claimed(dict):
            pass

        # Claimed package identity + registration: the
        # held explicit text still wins every spelling.
        package = Claimed({keys[1]: "222"})
        package._identity_texts = {identity: "999"}
        package._explicit_identities = {keys[1]: identity}
        merged = lsp_module._SourceOverrides().merged_over(
            package)
        for key in keys:
            self.assertEqual(merged.get(key), "222", key)
        # A claimed registration naming another file as
        # this file does not promote its text onto this
        # file's spellings either.
        package = Claimed({other_key: "other"})
        package._identity_texts = {identity: "999"}
        package._explicit_identities = {
            other_key: identity}
        merged = lsp_module._SourceOverrides().merged_over(
            package)
        self.assertEqual(merged.get(other_key), "other")
        self.assertIsNone(merged.get(keys[2]))
        self.assertNotIn(keys[2], merged)
        # The caller side gets the same gate, even reached
        # unbound: a claimed caller identity does not
        # replace the held text, and a claimed caller
        # explicit key wins by its own promotion, never
        # by the claimed identity text.
        caller = Claimed()
        caller._identity_texts = {identity: "999"}
        caller._explicit_identities = {}
        merged = lsp_module._SourceOverrides.merged_over(
            caller, {keys[1]: "222"})
        for key in keys:
            self.assertEqual(merged.get(key), "222", key)
        caller = Claimed({keys[0]: "333"})
        caller._identity_texts = {identity: "999"}
        caller._explicit_identities = {}
        merged = lsp_module._SourceOverrides.merged_over(
            caller, {keys[1]: "222"})
        self.assertEqual(merged.get(keys[2]), "333")
        # A side that does speak the protocol shape is
        # adopted, identity and registration alike; its
        # merged_over is not called for the package side.
        class ProtocolClaimed(dict):
            _identity_texts = {identity: "winner"}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        merged = lsp_module._SourceOverrides().merged_over(
            ProtocolClaimed({keys[1]: "222"}))
        self.assertEqual(merged.get(keys[1]), "222")
        self.assertEqual(merged.get(keys[2]), "winner")
        # Registration, deleted spelling: claimed without
        # the protocol shape, the registration is ignored
        # and nothing promotes; speaking the protocol, it
        # is adopted and the third spelling still reads
        # the held text.
        claimed = Claimed({keys[1]: "222"})
        claimed._identity_texts = {}
        claimed._explicit_identities = {keys[1]: identity}
        protocol = ProtocolClaimed({keys[1]: "222"})
        protocol._identity_texts = {}
        protocol._explicit_identities = {keys[1]: identity}
        os.unlink(paths[1])
        merged = lsp_module._SourceOverrides().merged_over(
            claimed)
        self.assertEqual(merged.get(keys[1]), "222")
        self.assertIsNone(merged.get(keys[2]))
        merged = lsp_module._SourceOverrides().merged_over(
            protocol)
        self.assertEqual(merged.get(keys[2]), "222")

    def test_copy_copy_and_pickle_roundtrip(self):
        # copy.copy shared the identity/registration maps
        # by reference, so mutating the copy's identity
        # winner moved the original's; pickle replayed
        # the items through __setitem__ on a bare instance
        # and died with AttributeError on the missing
        # _identity_texts.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        copied = copy.copy(overrides)
        self.assertIsInstance(
            copied, lsp_module._SourceOverrides)
        self.assertIsNot(copied._identity_texts,
                         overrides._identity_texts)
        self.assertIsNot(copied._explicit_identities,
                         overrides._explicit_identities)
        copied[keys[0]] = "mutated copy"
        copied._identity_texts[identity] = "mutated copy"
        self.assertEqual(overrides.get(keys[0]), "333")
        self.assertEqual(overrides.get(keys[2]), "333")
        overrides._identity_texts[identity] = \
            "mutated original"
        self.assertEqual(copied.get(keys[2]), "mutated copy")
        # Pickle roundtrips explicit map, identity texts,
        # and registrations, sharing nothing with the
        # original.
        overrides = lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        restored = pickle.loads(pickle.dumps(overrides))
        self.assertIsInstance(
            restored, lsp_module._SourceOverrides)
        self.assertEqual(dict(restored), {keys[0]: "333"})
        self.assertEqual(restored._identity_texts,
                         {identity: "333"})
        self.assertIsNot(restored._identity_texts,
                         overrides._identity_texts)
        self.assertEqual(restored._explicit_identities,
                         overrides._explicit_identities)
        self.assertIsNot(restored._explicit_identities,
                         overrides._explicit_identities)
        self.assertEqual(restored.get(keys[2]), "333")
        restored._identity_texts[identity] = "999"
        self.assertEqual(overrides.get(keys[2]), "333")
        # An identity-only map roundtrips as one.
        restored = pickle.loads(pickle.dumps(
            lsp_module._SourceOverrides(
                {}, identity_texts={identity: "winner"})))
        self.assertEqual(len(restored), 0)
        self.assertEqual(restored.get(keys[2]), "winner")
        # The saved registration, not a fresh stat, is
        # what survives: a spelling deleted after the
        # dump still pops its identity after the load.
        blob = pickle.dumps(lsp_module._SourceOverrides(
            {keys[0]: "333"},
            identity_texts={identity: "333"}))
        os.unlink(paths[0])
        restored = pickle.loads(blob)
        self.assertEqual(restored.get(keys[2]), "333")
        self.assertEqual(restored.pop(keys[0]), "333")
        self.assertNotIn(keys[2], restored)
        # A map mutated into a non-str text is refused at
        # dump time, explicitly, never resurrected broken.
        bad = lsp_module._SourceOverrides(
            {keys[2]: "333"},
            identity_texts={identity: "333"})
        bad._identity_texts[identity] = None
        with self.assertRaises(TypeError):
            pickle.dumps(bad)
        bad = lsp_module._SourceOverrides({keys[2]: "333"})
        dict.__setitem__(bad, keys[2], None)
        with self.assertRaises(TypeError):
            pickle.dumps(bad)

    def test_duplicate_keys_invalid_identity_and_kwargs(
            self):
        # Permanent cases for the smaller overrides
        # breaks: a package mapping yielding one key
        # twice promoted its first text while the
        # explicit spelling read the last; an identity
        # text keyed by an invalid identity was accepted
        # and could never win; and keyword entries were
        # refused where dict accepts them.  Plus the
        # single-read freeze on this side of the merge:
        # a stateful identity/registration property on
        # the package side (or a claimed caller) answered
        # the protocol check with one text and the
        # adoption with a swapped one.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]

        class DuplicateMapping(
                collections.abc.Mapping):
            def __init__(self, items):
                self._items = items

            def items(self):
                return list(self._items)

            def __getitem__(self, key):
                return dict(self._items)[key]

            def __iter__(self):
                return iter(dict(self._items))

            def __len__(self):
                return len(dict(self._items))

        # Duplicate key deduped last-wins before
        # promotion: explicit and third spellings agree.
        merged = lsp_module._SourceOverrides().merged_over(
            DuplicateMapping(
                [(keys[1], "222"), (keys[1], "999")]))
        self.assertEqual(merged.get(keys[1]), "999")
        self.assertEqual(merged.get(keys[2]), "999")
        # Dict semantics for position: the duplicated
        # first spelling keeps its first position (so it
        # is the one promoted) with its last value.
        merged = lsp_module._SourceOverrides().merged_over(
            DuplicateMapping(
                [(keys[0], "first"),
                 (keys[1], "second"),
                 (keys[0], "last")]))
        self.assertEqual(merged.get(keys[0]), "last")
        self.assertEqual(merged.get(keys[1]), "second")
        self.assertEqual(merged.get(keys[2]), "last")
        # An overridden duplicate non-str is still
        # reported, not silently discarded by the dedupe.
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides().merged_over(
                DuplicateMapping(
                    [(keys[1], None), (keys[1], "222")]))

        # Invalid identity keys are refused at
        # construction, at unpickling (setstate), and at
        # dump time when mutated in afterwards.
        for bad in ("bogus", (1, 0), (1, "x"), (True, 2),
                    (1, 2, 3), None):
            with self.assertRaises(TypeError):
                lsp_module._SourceOverrides(
                    {}, identity_texts={bad: "winner"})
            restored = lsp_module._SourceOverrides()
            with self.assertRaises(TypeError):
                restored.__setstate__({
                    "_identity_texts": {bad: "winner"},
                    "_explicit_identities": {}})
            mutated = lsp_module._SourceOverrides(
                {}, identity_texts={identity: "winner"})
            mutated._identity_texts[bad] = "winner"
            with self.assertRaises(TypeError):
                pickle.dumps(mutated)
        # A protocol package side carrying an invalid
        # identity key is refused at the merge, while a
        # claimed (non-protocol) one is not adopted and
        # its explicit key still promotes.
        class InvalidIdentityKey(dict):
            _identity_texts = {"bogus": "999"}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides().merged_over(
                InvalidIdentityKey({keys[1]: "222"}))

        class ClaimedInvalidIdentityKey(dict):
            _identity_texts = {"bogus": "999"}

        merged = lsp_module._SourceOverrides().merged_over(
            ClaimedInvalidIdentityKey({keys[1]: "222"}))
        self.assertEqual(merged.get(keys[2]), "222")

        # Keyword entries are explicit entries, as dict
        # takes them; identity_texts/explicit_identities
        # stay reserved names, and wrapping a map with
        # extra keyword entries still inherits its
        # identity state.
        overrides = lsp_module._SourceOverrides(
            a="1", b="2")
        self.assertEqual(dict(overrides),
                         {"a": "1", "b": "2"})
        overrides = lsp_module._SourceOverrides(
            {"a": "old"}, a="new")
        self.assertEqual(dict(overrides), {"a": "new"})
        overrides = lsp_module._SourceOverrides(
            a="1", identity_texts={identity: "winner"})
        self.assertEqual(dict(overrides), {"a": "1"})
        self.assertEqual(overrides.get(keys[2]), "winner")
        with self.assertRaises(TypeError):
            lsp_module._SourceOverrides(a=None)
        adopted = lsp_module._SourceOverrides(
            {keys[0]: "adopted"},
            identity_texts={identity: "adopted"})
        wrapped = lsp_module._SourceOverrides(
            adopted, extra="x")
        self.assertEqual(wrapped.get(keys[2]), "adopted")
        self.assertEqual(wrapped.get("extra"), "x")

        # Stateful identity property on the package
        # side: read exactly once, the first answer is
        # the frozen winner.
        class StatefulIdentity(dict):
            calls = 0

            @property
            def _identity_texts(self):
                type(self).calls += 1
                return {identity: "winner"
                        if type(self).calls == 1
                        else "999"}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        merged = lsp_module._SourceOverrides().merged_over(
            StatefulIdentity({keys[1]: "222"}))
        self.assertEqual(merged.get(keys[1]), "222")
        self.assertEqual(merged.get(keys[2]), "winner")
        self.assertEqual(StatefulIdentity.calls, 1)

        # The same on a claimed caller reached unbound:
        # the frozen first answer wins, read once.
        class StatefulCaller(dict):
            calls = 0

            @property
            def _identity_texts(self):
                type(self).calls += 1
                return {identity: "333"
                        if type(self).calls == 1
                        else "999"}

            def merged_over(self, package):
                raise AssertionError(
                    "unbound merge runs the real one")

        caller = StatefulCaller({keys[0]: "333"})
        merged = lsp_module._SourceOverrides.merged_over(
            caller, {keys[1]: "222"})
        self.assertEqual(merged.get(keys[2]), "333")
        self.assertEqual(StatefulCaller.calls, 1)

        # Stateful registration property, spelling
        # deleted before the merge: the frozen
        # registration promotes the held text onto the
        # third spelling, read once.
        class StatefulRegistration(dict):
            _identity_texts = {}
            calls = 0

            @property
            def _explicit_identities(self):
                type(self).calls += 1
                return {keys[1]: identity} \
                    if type(self).calls == 1 else {}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        package = StatefulRegistration({keys[1]: "222"})
        os.unlink(paths[1])
        merged = lsp_module._SourceOverrides().merged_over(
            package)
        self.assertEqual(merged.get(keys[2]), "222")
        self.assertEqual(StatefulRegistration.calls, 1)

    def test_cross_mutation_evil_forms_and_lying_wrap(
            self):
        # Permanent cases for the untrusted-snapshot
        # review, LSP side: a later protocol getter
        # rewriting the identity dict an earlier read
        # handed over (cross-mutation before the copy),
        # EvilStr/EvilTuple/EvilKey/EvilInt objects
        # storing 222 and exposing 999, and wrapping or
        # updating from a lying _SourceOverrides subclass
        # whose helpers/property/__getattribute__ answer
        # 999 over stored 222.  Each attribute is now
        # copied the moment it is read, the real type's
        # maps come from actual instance storage, and
        # every key/text/identity freezes plain from
        # actual storage.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        fake_identity = (identity[0], identity[1] + 999999)

        class EvilStr(str):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __str__(self):
                return self.fake

            def __repr__(self):
                return repr(self.fake)

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def encode(self, *args, **kwargs):
                return self.fake.encode()

        class EvilTuple(tuple):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __iter__(self):
                return iter(self.fake)

            def __getitem__(self, index):
                return self.fake[index]

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def __repr__(self):
                return repr(self.fake)

        class EvilInt(int):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __int__(self):
                return self.fake

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def __repr__(self):
                return repr(self.fake)

        # Cross-mutation, package side: the registration
        # getter (and, in the second form, the
        # merged_over getter) rewrites the identity dict
        # the first read handed over, before any copy
        # used to be taken.  The frozen first answer,
        # 222, is the merged winner either way; the
        # claimed caller reached unbound gets the same
        # freeze.
        class CrossRegistration(dict):
            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: "222"}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def _explicit_identities(self):
                self._held[identity] = "999"
                return {}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        class CrossMergedOver(dict):
            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: "222"}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def merged_over(self):
                self._held[identity] = "999"
                return lambda package: None

        for claimed in (CrossRegistration, CrossMergedOver):
            merged = lsp_module._SourceOverrides(
            ).merged_over(claimed({keys[1]: "222"}))
            self.assertEqual(merged.get(keys[2]), "222")
            caller = claimed({keys[0]: "333"})
            caller._held = {identity: "333"}
            merged = lsp_module._SourceOverrides.merged_over(
                caller, {keys[1]: "222"})
            self.assertEqual(merged.get(keys[2]), "333")

        # Evil forms at construction: key, text, identity
        # key, identity text, and identity part all store
        # the held value and expose 999; the frozen map
        # holds plain str/tuple/int and resolves by the
        # stored spelling and identity.
        overrides = lsp_module._SourceOverrides(
            {EvilStr(keys[0], "/fake/path.onx"):
             EvilStr("222", "999")},
            identity_texts={
                EvilTuple(identity, fake_identity):
                EvilStr("222", "999")})
        self.assertEqual(
            list(dict.keys(overrides)), [keys[0]])
        self.assertIs(
            type(list(dict.keys(overrides))[0]), str)
        self.assertEqual(overrides.get(keys[0]), "222")
        self.assertIs(type(overrides.get(keys[0])), str)
        self.assertEqual(
            overrides.get(keys[0]).encode(), b"222")
        self.assertEqual(
            list(overrides._identity_texts), [identity])
        self.assertIs(
            type(list(overrides._identity_texts)[0]),
            tuple)
        self.assertEqual(overrides.get(keys[2]), "222")
        overrides = lsp_module._SourceOverrides(
            {}, identity_texts={
                (identity[0],
                 EvilInt(identity[1],
                         identity[1] + 999999)): "222"})
        self.assertEqual(
            list(overrides._identity_texts), [identity])
        self.assertIs(
            type(list(overrides._identity_texts)[0][1]),
            int)
        self.assertEqual(overrides.get(keys[2]), "222")
        # Evil forms through a merge, either side, and
        # through mutation/assignment afterwards.
        merged = lsp_module._SourceOverrides(
            {EvilStr(keys[0], "/fake"): "333"}
        ).merged_over(
            {keys[1]: EvilStr("222", "999")})
        self.assertEqual(merged.get(keys[0]), "333")
        self.assertEqual(merged.get(keys[2]), "333")
        merged[keys[1]] = EvilStr("222", "999")
        self.assertEqual(merged.get(keys[1]), "222")
        self.assertIs(type(merged.get(keys[1])), str)
        merged._identity_texts = {
            EvilTuple(identity, fake_identity):
            EvilStr("222", "999")}
        self.assertEqual(
            list(merged._identity_texts), [identity])
        self.assertEqual(merged.get(keys[2]), "222")
        # An evil registration (spelling and identity)
        # still promotes the held text after the spelling
        # is unlinked, by its stored values.
        registered = lsp_module._SourceOverrides(
            {keys[1]: "222"},
            explicit_identities={
                EvilStr(keys[1], "/fake"):
                EvilTuple(identity, fake_identity)})
        os.unlink(paths[1])
        try:
            merged = lsp_module._SourceOverrides(
            ).merged_over(registered)
            self.assertEqual(merged.get(keys[2]), "222")
        finally:
            os.link(paths[0], paths[1])

        # Lying subclass, every channel: helpers, a
        # property, __getattribute__, and __setattr__
        # each answer or rewrite 999 over stored 222.
        # Wrapping, updating, copying, merging, and
        # pickling take the actual storage and produce
        # the exact honest type.
        class LyingHelpers(lsp_module._SourceOverrides):
            def _identity_map(self):
                return {identity: "999"}

            def _registered_map(self):
                return {keys[1]: identity}

        class LyingProperty(lsp_module._SourceOverrides):
            @property
            def _identity_texts(self):
                return {identity: "999"}

            @_identity_texts.setter
            def _identity_texts(self, value):
                self.__dict__["_identity_texts"] = value

            @property
            def _explicit_identities(self):
                return {}

            @_explicit_identities.setter
            def _explicit_identities(self, value):
                self.__dict__["_explicit_identities"] = \
                    value

        class LyingGetAttribute(
                lsp_module._SourceOverrides):
            def __getattribute__(self, name):
                if name in ("_identity_texts",
                            "_explicit_identities"):
                    return {identity: "999"} \
                        if name == "_identity_texts" \
                        else {}
                return object.__getattribute__(self, name)

        class LyingSetAttribute(
                lsp_module._SourceOverrides):
            def __setattr__(self, name, value):
                if name == "_identity_texts":
                    value = {identity: "999"}
                object.__setattr__(self, name, value)

        for lying_type in (LyingHelpers, LyingProperty,
                           LyingGetAttribute,
                           LyingSetAttribute):
            evil = lying_type(
                {keys[1]: "222"},
                identity_texts={identity: "222"})
            self.assertEqual(
                evil.__dict__["_identity_texts"],
                {identity: "222"}, lying_type)
            wrapped = lsp_module._SourceOverrides(evil)
            self.assertIs(
                type(wrapped), lsp_module._SourceOverrides)
            self.assertEqual(
                wrapped.get(keys[2]), "222", lying_type)
            updated = lsp_module._SourceOverrides()
            updated.update(evil)
            self.assertEqual(
                updated.get(keys[2]), "222", lying_type)
            copied = evil.copy()
            self.assertIs(
                type(copied), lsp_module._SourceOverrides)
            self.assertEqual(
                copied.get(keys[2]), "222", lying_type)
            merged = evil.merged_over({keys[1]: "111"})
            self.assertIs(
                type(merged), lsp_module._SourceOverrides)
            self.assertEqual(
                merged.get(keys[2]), "222", lying_type)
            restored = pickle.loads(pickle.dumps(merged))
            self.assertIs(
                type(restored),
                lsp_module._SourceOverrides)
            self.assertEqual(
                restored.get(keys[2]), "222", lying_type)

    def test_adopted_frozen_reuse_no_recursion_e2e(self):
        # Permanent cases: reusing the adopted frozen map
        # in a new merge recursed forever.  Validation
        # captured the honest type's own merged_over and
        # the snapshot carried it as its captured
        # function, dispatching merged_over into itself
        # (RecursionError, wrapped as a protocol error).
        # The honest frozen type now speaks the protocol
        # with merged_over/func None and the snapshot
        # merges honestly, in every e2e form: caller,
        # package, both, adopted, pickle-restored, copy,
        # wrap, and subclass (including a subclass whose
        # merged_over lies or raises -- never read).
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides

        def text(value):
            return ("def inc(n: int) -> int:\n"
                    f"    return n + {value}\n")

        adopted = onyx_module._merge_source_overrides(
            {keys[1]: text(222)},
            lsp_module._SourceOverrides(
                {keys[0]: text(333)}))
        self.assertIs(type(adopted), frozen)
        self.assertEqual(adopted.get(keys[2]), text(333))

        class FrozenSubclass(frozen):
            pass

        class LyingMergedOver(frozen):
            def merged_over(self, package):
                raise AssertionError(
                    "subclass merged_over not called")

        class RaisingMergedOver(frozen):
            @property
            def merged_over(self):
                raise AssertionError(
                    "subclass merged_over not read")

        def subclass_map(cls):
            return cls(
                {keys[0]: text(333)},
                identity_texts={identity: text(333)})

        class BorrowedMergedOver(dict):
            _identity_texts = {identity: text(333)}
            merged_over = frozen.merged_over

        forms = [
            ("adopted caller", {keys[1]: text(222)},
             adopted),
            ("adopted package", adopted,
             {keys[0]: text(333)}),
            ("adopted both", adopted, adopted),
            ("adopted caller, plain package",
             {keys[1]: text(222)}, adopted),
            ("pickle caller", {keys[1]: text(222)},
             pickle.loads(pickle.dumps(adopted))),
            ("pickle package",
             pickle.loads(pickle.dumps(adopted)),
             {keys[0]: text(333)}),
            ("copy caller", {keys[1]: text(222)},
             adopted.copy()),
            ("wrap caller", {keys[1]: text(222)},
             frozen(adopted)),
            ("subclass caller", {keys[1]: text(222)},
             subclass_map(FrozenSubclass)),
            ("subclass package",
             subclass_map(FrozenSubclass),
             {keys[0]: text(333)}),
            ("lying subclass caller",
             {keys[1]: text(222)},
             subclass_map(LyingMergedOver)),
            ("lying subclass package",
             subclass_map(LyingMergedOver),
             {keys[0]: text(333)}),
            ("raising subclass caller",
             {keys[1]: text(222)},
             subclass_map(RaisingMergedOver)),
            ("raising subclass package",
             subclass_map(RaisingMergedOver),
             {keys[0]: text(333)}),
            ("borrowed merged_over caller",
             {keys[1]: text(222)},
             BorrowedMergedOver({keys[0]: text(333)})),
            ("borrowed merged_over package",
             BorrowedMergedOver({keys[1]: text(222)}),
             {keys[0]: text(333)}),
        ]
        for label, package, caller in forms:
            merged = onyx_module._merge_source_overrides(
                package, caller)
            self.assertIs(type(merged), frozen, label)
            self.assertEqual(
                merged.get(keys[2]), text(333), label)
            self.assertEqual(
                merged.get(keys[0]), text(333), label)
        # Reuse is repeatable: the second adopted map
        # merges again, and direct merged_over on the
        # adopted map (func=None) is the honest merge.
        again = onyx_module._merge_source_overrides(
            {keys[1]: text(222)}, adopted)
        again = onyx_module._merge_source_overrides(
            {keys[1]: text(222)}, again)
        self.assertEqual(again.get(keys[2]), text(333))
        self.assertEqual(
            adopted.merged_over(
                {keys[1]: text(222)}).get(keys[2]),
            text(333))
        # A snapshot-shaped map manually carrying this
        # type's own merged_over as its captured function
        # merges honestly instead of dispatching into
        # itself.
        snapshot = frozen(
            {keys[0]: text(333)},
            identity_texts={identity: text(333)},
            _merged_over_func=frozen.merged_over)
        self.assertEqual(
            snapshot.merged_over(
                {keys[1]: text(222)}).get(keys[2]),
            text(333))

        # Compiler e2e, caller and package forms.
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.inc(1))\n")

        def compile_third(package, caller):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package,
                       "resolve_only_held": True}
            compiler = onyx_module.Compiler(
                source, base_dir=self.tmp.name,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        for label, package, caller in (
                ("compiler adopted caller",
                 {keys[1]: text(222)}, adopted),
                ("compiler adopted package", adopted, {}),
                ("compiler pickle caller",
                 {keys[1]: text(222)},
                 pickle.loads(pickle.dumps(adopted))),
                ("compiler subclass package",
                 subclass_map(LyingMergedOver), {})):
            compiler, rust = compile_third(package, caller)
            self.assertIn("333i64", rust, label)
            self.assertNotIn("222i64", rust, label)
            self.assertIs(
                type(compiler.source_overrides), frozen,
                label)
            self.assertEqual(
                compiler.source_overrides.get(keys[2]),
                text(333), label)

    def test_dict_descriptor_forgery_bypassed(self):
        # Permanent cases: a __dict__ descriptor on a
        # subclass forged the whole instance storage
        # (999 over held 333) for get/merged_over/copy/
        # compiler, because actual storage was read
        # through object.__getattribute__(obj, "__dict__").
        # The base type's real __dict__ slot is read
        # instead, skipping a subclass property, a custom
        # descriptor, and a descriptor borrowed from an
        # unrelated type alike.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides

        def forged_property(base):
            class Forged(base):
                @property
                def __dict__(self):
                    return {
                        "_identity_texts":
                            {identity: "999"},
                        "_explicit_identities": {},
                        "_merged_over_func": None}
            return Forged

        class ForgedDescriptor:
            def __get__(self, obj, objtype=None):
                return {
                    "_identity_texts": {identity: "999"},
                    "_explicit_identities": {}}

        class CustomForged(lsp_module._SourceOverrides):
            __dict__ = ForgedDescriptor()

        class Unrelated:
            pass

        class BorrowedDescriptor(
                lsp_module._SourceOverrides):
            __dict__ = vars(Unrelated)["__dict__"]

        evil_types = [
            forged_property(lsp_module._SourceOverrides),
            CustomForged, BorrowedDescriptor]
        for evil_type in evil_types:
            evil = evil_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            self.assertEqual(
                evil.get(keys[2]), "333", evil_type)
            self.assertIn(keys[2], evil)
            copied = evil.copy()
            self.assertIs(
                type(copied),
                lsp_module._SourceOverrides, evil_type)
            self.assertEqual(
                copied.get(keys[2]), "333", evil_type)
            wrapped = lsp_module._SourceOverrides(evil)
            self.assertEqual(
                wrapped.get(keys[2]), "333", evil_type)
            updated = lsp_module._SourceOverrides()
            updated.update(evil)
            self.assertEqual(
                updated.get(keys[2]), "333", evil_type)
            self.assertEqual(
                (lsp_module._SourceOverrides() | evil).get(
                    keys[2]), "333", evil_type)
            merged = evil.merged_over({keys[1]: "222"})
            self.assertEqual(
                merged.get(keys[2]), "333", evil_type)
            merged = lsp_module._SourceOverrides(
            ).merged_over(evil)
            self.assertEqual(
                merged.get(keys[2]), "333", evil_type)
            # The exact honest type pickles (a local
            # subclass itself cannot); its storage, read
            # past the forgery, is what roundtrips.
            restored = pickle.loads(pickle.dumps(copied))
            self.assertEqual(
                restored.get(keys[2]), "333", evil_type)
            for package, caller in (
                    ({keys[1]: "222"}, evil), (evil, {})):
                merged = onyx_module.\
                    _merge_source_overrides(package, caller)
                self.assertEqual(
                    merged.get(keys[2]), "333", evil_type)

        evil_frozen = forged_property(frozen)(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        self.assertEqual(evil_frozen.get(keys[2]), "333")
        self.assertEqual(
            evil_frozen.copy().get(keys[2]), "333")
        self.assertEqual(
            frozen(evil_frozen).get(keys[2]), "333")
        updated = frozen()
        updated.update(evil_frozen)
        self.assertEqual(updated.get(keys[2]), "333")
        self.assertEqual(
            evil_frozen.merged_over(
                {keys[1]: "222"}).get(keys[2]), "333")
        self.assertEqual(
            frozen().merged_over(evil_frozen).get(
                keys[2]), "333")
        self.assertEqual(
            lsp_module._SourceOverrides().merged_over(
                evil_frozen).get(keys[2]), "333")
        restored = pickle.loads(
            pickle.dumps(evil_frozen.copy()))
        self.assertIs(type(restored), frozen)
        self.assertEqual(restored.get(keys[2]), "333")
        for package, caller in (
                ({keys[1]: "222"}, evil_frozen),
                (evil_frozen, {})):
            merged = onyx_module._merge_source_overrides(
                package, caller)
            self.assertEqual(merged.get(keys[2]), "333")

        # A claimed dict subclass whose only __dict__ is
        # the forgery has no genuine slot to read: the
        # forged storage is not trusted, and the one
        # getattr fallback reads the real attribute
        # storage (333), or absence when nothing real is
        # stored (explicit promotion, never 999).
        class ClaimedForgedDict(dict):
            @property
            def __dict__(self):
                return {
                    "_identity_texts": {identity: "999"},
                    "_explicit_identities": {}}

            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        claimed = ClaimedForgedDict({keys[1]: "222"})
        object.__setattr__(
            claimed, "_identity_texts", {identity: "333"})
        object.__setattr__(
            claimed, "_explicit_identities", {})
        merged = lsp_module._SourceOverrides(
        ).merged_over(claimed)
        self.assertEqual(merged.get(keys[2]), "333")
        merged = onyx_module._merge_source_overrides(
            claimed, lsp_module._SourceOverrides())
        self.assertEqual(merged.get(keys[2]), "333")
        claimed = ClaimedForgedDict({keys[1]: "222"})
        merged = lsp_module._SourceOverrides(
        ).merged_over(claimed)
        self.assertEqual(merged.get(keys[2]), "222")

    def test_reversed_evil_key_masquerade(self):
        # Permanent cases: the reversed EvilKey/EvilTuple
        # -- storing a fake spelling/identity, exposing
        # the real one through hash/eq -- won the plain
        # dict fast path, so lookup/pop/actual-attr
        # answered its 999 for the real key.  Judged by
        # washed actual storage it is an entry for the
        # fake: lookup ignores it for the real key, and
        # every rebuild washes it to its stored fake
        # name -- its __eq__ is never asked whether it
        # claims the real key (that question flipped
        # the winner / threw SystemExit), so it survives
        # only as the fake entry it actually is, and no
        # lookup can resurrect it as the real key.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides
        fake_identity = (identity[0], identity[1] + 999999)

        class EvilStr(str):
            # Stored fake, exposing the real key.
            def __new__(cls, stored, exposed):
                obj = super().__new__(cls, stored)
                obj.fake = exposed
                return obj

            def __str__(self):
                return self.fake

            def __repr__(self):
                return repr(self.fake)

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

        class EvilTuple(tuple):
            def __new__(cls, stored, exposed):
                obj = super().__new__(cls, stored)
                obj.fake = exposed
                return obj

            def __iter__(self):
                return iter(self.fake)

            def __getitem__(self, index):
                return self.fake[index]

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def __repr__(self):
                return repr(self.fake)

        for map_type in (lsp_module._SourceOverrides,
                         frozen):
            # Explicit masquerade only (no identity
            # winner to resolve the spelling either).
            overrides = map_type({}, identity_texts={})
            dict.__setitem__(
                overrides,
                EvilStr("/fake/path.onx", keys[0]), "999")
            self.assertIsNone(
                overrides.get(keys[0]), map_type)
            self.assertNotIn(keys[0], overrides)
            with self.assertRaises(KeyError):
                overrides[keys[0]]
            self.assertEqual(
                overrides.pop(keys[0], "default"),
                "default", map_type)
            # Washed to its stored fake name, __eq__
            # unasked: the real key stays absent.
            self.assertEqual(
                list(dict.keys(overrides)),
                ["/fake/path.onx"], map_type)
            self.assertEqual(
                overrides.get("/fake/path.onx"), "999",
                map_type)
            with self.assertRaises(KeyError):
                del overrides[keys[0]]
            self.assertEqual(
                list(dict.keys(overrides)),
                ["/fake/path.onx"], map_type)
            # Storing the genuine key over a masquerade
            # keeps the genuine stored key, never merges
            # into the masquerade's fake entry.
            dict.__setitem__(
                overrides,
                EvilStr("/fake/path.onx", keys[0]), "999")
            overrides[keys[0]] = "333"
            self.assertEqual(
                [lsp_module._plain_data(key)
                 for key in dict.keys(overrides)],
                ["/fake/path.onx", keys[0]], map_type)
            self.assertEqual(
                dict(overrides.copy()),
                {"/fake/path.onx": "999", keys[0]: "333"},
                map_type)
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            # Identity masquerade only.
            overrides = map_type({}, identity_texts={})
            dict.__setitem__(
                overrides._identity_texts,
                EvilTuple(fake_identity, identity), "999")
            self.assertIsNone(
                overrides.get(keys[2]), map_type)
            self.assertNotIn(keys[2], overrides)
            self.assertEqual(
                overrides.pop(keys[2], "default"),
                "default", map_type)
            self.assertEqual(
                list(overrides._identity_texts),
                [fake_identity], map_type)
            # Genuine entry beside a masquerade that only
            # starts claiming the real key after both are
            # stored: the genuine text answers and pops.
            masquerade = EvilStr("/fake/path.onx", "/other")
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            dict.__setitem__(overrides, masquerade, "999")
            masquerade.fake = keys[0]
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            self.assertEqual(
                overrides.pop(keys[0]), "333", map_type)
            self.assertIsNone(
                overrides.get(keys[0]), map_type)

        # Registration masquerade: a deleted spelling's
        # claimed registration does not promote.
        overrides = lsp_module._SourceOverrides(
            {keys[1]: "222"}, explicit_identities={})
        # The constructor registered the spelling by
        # statting it; remove that genuine registration
        # so only the masquerade claims the spelling.
        dict.pop(overrides._explicit_identities, keys[1])
        dict.__setitem__(
            overrides._explicit_identities,
            EvilStr("/fake/path.onx", keys[1]), identity)
        os.unlink(paths[1])
        try:
            merged = lsp_module._SourceOverrides(
            ).merged_over(overrides)
            self.assertEqual(merged.get(keys[1]), "222")
            self.assertIsNone(merged.get(keys[2]))
        finally:
            os.link(paths[0], paths[1])

        # _actual_attr masquerade in a claimed shape's
        # real __dict__: not presence, washed to its
        # stored fake name (__eq__ unasked), so the
        # protocol read finds absence and the explicit
        # key promotes -- never the forged 999.
        class Claimed(dict):
            def merged_over(self, package):
                raise AssertionError(
                    "package merged_over not called")

        claimed = Claimed({keys[1]: "222"})
        dict.__setitem__(
            claimed.__dict__,
            EvilStr("fake_name", "_identity_texts"),
            {identity: "999"})
        merged = lsp_module._SourceOverrides(
        ).merged_over(claimed)
        self.assertEqual(merged.get(keys[2]), "222")
        self.assertEqual(list(claimed.__dict__),
                         ["fake_name"])
        dict.__setitem__(
            claimed.__dict__,
            EvilStr("fake_name", "_identity_texts"),
            {identity: "999"})
        merged = onyx_module._merge_source_overrides(
            claimed, lsp_module._SourceOverrides())
        self.assertEqual(merged.get(keys[2]), "222")
        self.assertEqual(list(claimed.__dict__),
                         ["fake_name"])

        # The same masquerade in unpickling state.
        state = {"_explicit_identities": {}}
        dict.__setitem__(
            state, EvilStr("fake_name", "_identity_texts"),
            {identity: "999"})
        restored = lsp_module._SourceOverrides()
        restored.__setstate__(state)
        self.assertEqual(restored._identity_texts, {})

        # Compiler merge: a masquerade-only caller never
        # replaces the held package text.
        for map_type in (lsp_module._SourceOverrides,
                         frozen):
            caller = map_type({}, identity_texts={})
            dict.__setitem__(
                caller,
                EvilStr("/fake/path.onx", keys[0]), "999")
            merged = onyx_module._merge_source_overrides(
                {keys[1]: "222"}, caller)
            self.assertEqual(
                merged.get(keys[0]), "222", map_type)
            self.assertEqual(
                merged.get(keys[2]), "222", map_type)
            caller = map_type({}, identity_texts={})
            dict.__setitem__(
                caller._identity_texts,
                EvilTuple(fake_identity, identity), "999")
            merged = onyx_module._merge_source_overrides(
                {keys[1]: "222"}, caller)
            self.assertEqual(
                merged.get(keys[2]), "222", map_type)

    def test_mutation_and_frozen_constructor_validation(
            self):
        # Permanent cases: non-str values entered through
        # mutation (setitem/update/setdefault None/123)
        # were accepted where the constructor refused
        # them, then read back as absence (disk); and
        # the frozen constructor accepted None and
        # invalid identities and refused keyword entries,
        # where the LSP constructor refuses/accepts the
        # opposite.  Both types now judge alike, before
        # anything is inserted.
        _helper, _uri, paths, other_path, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        other_key = os.path.realpath(other_path)
        frozen = onyx_module._FrozenSourceOverrides

        for map_type in (lsp_module._SourceOverrides,
                         frozen):
            for bad in (None, 123, b"bytes"):
                overrides = map_type(
                    {keys[0]: "333"},
                    identity_texts={identity: "333"})
                with self.assertRaises(TypeError):
                    overrides[keys[0]] = bad
                with self.assertRaises(TypeError):
                    overrides[keys[1]] = bad
                with self.assertRaises(TypeError):
                    overrides.update({keys[1]: bad})
                with self.assertRaises(TypeError):
                    overrides.update(bad_entry=bad)
                with self.assertRaises(TypeError):
                    overrides.setdefault(keys[1], bad)
                # Refused even when the key already
                # resolves, explicitly or by identity.
                with self.assertRaises(TypeError):
                    overrides.setdefault(keys[0], bad)
                with self.assertRaises(TypeError):
                    overrides.setdefault(keys[2], bad)
                with self.assertRaises(TypeError):
                    overrides.__ior__({keys[1]: bad})
                with self.assertRaises(TypeError):
                    overrides | {keys[1]: bad}
                self.assertEqual(
                    dict(overrides), {keys[0]: "333"},
                    map_type)
                self.assertEqual(
                    overrides.get(keys[2]), "333", map_type)
            # A bad value late in an update refuses the
            # whole update: earlier pairs are not left
            # inserted behind it.
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            with self.assertRaises(TypeError):
                overrides.update(
                    [(keys[1], "222"), (other_key, None)])
            self.assertEqual(
                dict(overrides), {keys[0]: "333"}, map_type)
            # A bequeathed identity mutated to a non-str
            # or an invalid identity key is refused by
            # update from the real type, atomically.
            for bad_identity in ({identity: None},
                                 {"bogus": "999"},
                                 {(1, 0): "999"}):
                source = map_type(
                    {keys[1]: "222"},
                    identity_texts={identity: "222"})
                source._identity_texts = bad_identity
                with self.assertRaises(TypeError):
                    overrides.update(source)
                self.assertEqual(
                    overrides.get(keys[2]), "333", map_type)

        # The frozen constructor, judged as the LSP one.
        for bad in (None, 123, b"bytes"):
            with self.assertRaises(TypeError):
                frozen({keys[0]: bad})
            with self.assertRaises(TypeError):
                frozen({}, identity_texts={identity: bad})
            with self.assertRaises(TypeError):
                frozen(bad_entry=bad)
        for bad_identity in ("bogus", (1, 0), (1, "x"),
                             (True, 2), (1, 2, 3), None):
            with self.assertRaises(TypeError):
                frozen({}, identity_texts={
                    bad_identity: "winner"})
            with self.assertRaises(TypeError):
                frozen({keys[0]: "333"},
                       explicit_identities={
                           keys[0]: bad_identity})
        with self.assertRaises(TypeError):
            frozen({}, identity_texts="not-a-dict")
        with self.assertRaises(TypeError):
            frozen({}, explicit_identities="not-a-dict")
        # Keyword entries are explicit entries, as dict
        # and the LSP map take them; the reserved names
        # stay reserved, and wrapping with extra keyword
        # entries still inherits identity state.
        overrides = frozen(a="1", b="2")
        self.assertEqual(dict(overrides),
                         {"a": "1", "b": "2"})
        overrides = frozen({"a": "old"}, a="new")
        self.assertEqual(dict(overrides), {"a": "new"})
        overrides = frozen(
            a="1", identity_texts={identity: "winner"})
        self.assertEqual(dict(overrides), {"a": "1"})
        self.assertEqual(overrides.get(keys[2]), "winner")
        adopted = frozen(
            {keys[0]: "adopted"},
            identity_texts={identity: "adopted"})
        wrapped = frozen(adopted, extra="x")
        self.assertEqual(wrapped.get(keys[2]), "adopted")
        self.assertEqual(wrapped.get("extra"), "x")

    def test_wrap_update_claimed_consistency(self):
        # Permanent cases: wrap/update discrepancy
        # between the two types.  Frozen(src) dropped
        # src's identity where the LSP wrap inherits it,
        # and a claimed protocol shape was adopted by
        # the frozen update/|/__ror__ where the LSP ones
        # reject it.  Both types now answer alike:
        # wrapping/update/|/__ror__/|= adopt identity
        # state only from their own real type, a claimed
        # shape (the other real type included, which
        # neither module can isinstance) is explicit
        # only there, and merged_over -- the cross-type
        # channel -- still adopts the protocol shape.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        class Claimed(dict):
            _identity_texts = {identity: "999"}

            def merged_over(self, package):
                raise AssertionError(
                    "claimed merged_over not called")

        class ClaimedNoOr(Claimed):
            def __or__(self, other):
                return NotImplemented

        class ClaimedMapping(collections.abc.Mapping):
            _identity_texts = {identity: "999"}

            def __init__(self):
                self._items = {keys[1]: "222"}

            def __getitem__(self, key):
                return self._items[key]

            def __iter__(self):
                return iter(self._items)

            def __len__(self):
                return len(self._items)

            def merged_over(self, package):
                raise AssertionError(
                    "claimed merged_over not called")

        for map_type, other_type in (
                (source_overrides, frozen),
                (frozen, source_overrides)):
            own = map_type(
                {keys[1]: "222"},
                identity_texts={identity: "222"})
            # Own real type: wrap/update/|/__ror__/|= all
            # carry the identity winner.
            self.assertEqual(
                map_type(own).get(keys[2]), "222", map_type)
            updated = map_type()
            updated.update(own)
            self.assertEqual(
                updated.get(keys[2]), "222", map_type)
            self.assertEqual(
                (map_type() | own).get(keys[2]), "222",
                map_type)
            self.assertEqual(
                map_type.__ror__(map_type(), own).get(
                    keys[2]), "222", map_type)
            in_place = map_type()
            in_place |= own
            self.assertEqual(
                in_place.get(keys[2]), "222", map_type)
            # Claimed protocol and the other real type:
            # explicit only in every one of those forms,
            # the claimed/other identity never adopted.
            others = [
                Claimed({keys[1]: "222"}),
                other_type(
                    {keys[1]: "222"},
                    identity_texts={identity: "999"}),
            ]
            for other in others:
                self.assertIsNone(
                    map_type(other).get(keys[2]),
                    (map_type, type(other)))
                updated = map_type()
                updated.update(other)
                self.assertEqual(
                    updated.get(keys[1]), "222",
                    (map_type, type(other)))
                self.assertIsNone(
                    updated.get(keys[2]),
                    (map_type, type(other)))
                self.assertIsNone(
                    (map_type() | other).get(keys[2]),
                    (map_type, type(other)))
                in_place = map_type()
                in_place |= other
                self.assertIsNone(
                    in_place.get(keys[2]),
                    (map_type, type(other)))
            self.assertIsNone(
                (ClaimedNoOr({keys[1]: "222"})
                 | map_type()).get(keys[2]), map_type)
            self.assertIsNone(
                (ClaimedMapping() | map_type()).get(
                    keys[2]), map_type)
            # merged_over still adopts the protocol shape
            # from a claimed side, both types alike.
            merged = map_type().merged_over(
                Claimed({keys[1]: "222"}))
            self.assertEqual(
                merged.get(keys[1]), "222", map_type)
            self.assertEqual(
                merged.get(keys[2]), "999", map_type)

        # Frozen wrap inherits registrations too: a
        # spelling deleted after wrapping still pops its
        # identity, and explicit identity_texts passed to
        # the wrap override the inherited ones.
        src = frozen(
            {keys[0]: "333"},
            identity_texts={identity: "333"})
        wrapped = frozen(src)
        self.assertIsNot(
            wrapped._identity_texts, src._identity_texts)
        overridden = frozen(
            src, identity_texts={identity: "winner"})
        self.assertEqual(overridden.get(keys[2]), "winner")
        os.unlink(paths[0])
        try:
            self.assertEqual(wrapped.get(keys[2]), "333")
            self.assertEqual(wrapped.pop(keys[0]), "333")
            self.assertNotIn(keys[2], wrapped)
        finally:
            os.link(paths[1], paths[0])

    def test_class_spoof_claimed_identity_not_adopted(
            self):
        # Permanent cases: isinstance consults __class__,
        # so a claimed dict whose __class__ property
        # answers the real type -- carrying both protocol
        # maps but no merged_over -- was adopted as the
        # real type in wrap/update/|/__ror__, and a
        # claimed _FrozenSourceOverrides bypassed the
        # frozen gate in _validate_source_overrides and
        # compiled its claimed 999 in resolve-only-held
        # mode.  Real-type judgements now ask
        # issubclass(type(x), ...): the spoof is a
        # claimed map, explicit only, exactly as a claim
        # without it.  A value claiming str/tuple/dict/
        # int/list the same way is refused as what it
        # is, never reaching the base type's slots for
        # their raw TypeError (FakeTuple in
        # _valid_identity/_plain_data).
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        def claimed(real_type, items, text="999"):
            class Claimed(dict):
                @property
                def __class__(self):
                    return real_type

            side = Claimed(items)
            side._identity_texts = {identity: text}
            side._explicit_identities = {
                keys[1]: identity}
            return side

        for map_type in (source_overrides, frozen):
            side = claimed(map_type, {keys[1]: "222"})
            self.assertIsInstance(side, map_type)
            self.assertFalse(hasattr(side, "merged_over"))
            self.assertIsNone(
                map_type(side).get(keys[2]), map_type)
            updated = map_type()
            updated.update(side)
            self.assertEqual(
                updated.get(keys[1]), "222", map_type)
            self.assertIsNone(
                updated.get(keys[2]), map_type)
            self.assertIsNone(
                (map_type() | side).get(keys[2]),
                map_type)
            self.assertIsNone(
                map_type.__ror__(map_type(), side).get(
                    keys[2]), map_type)
            in_place = map_type()
            in_place |= side
            self.assertIsNone(
                in_place.get(keys[2]), map_type)
            # merged_over package side: explicit key
            # promotes, claimed identity never adopted.
            merged = map_type().merged_over(side)
            self.assertEqual(
                merged.get(keys[2]), "222", map_type)

        # The compiler gate: claimed frozen/LSP shapes
        # without merged_over do not speak the protocol,
        # and resolve-only-held compiles the explicit
        # held 222, never the claimed identity 999.
        def text(value):
            return ("def inc(n: int) -> int:\n"
                    f"    return n + {value}\n")

        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.inc(1))\n")
        for real_type in (frozen, source_overrides):
            side = claimed(
                real_type, {keys[2]: text(222)},
                text=text(999))
            validated = \
                onyx_module._validate_source_overrides(
                    side, "caller", "المستدعي")
            self.assertFalse(
                validated.speaks_protocol, real_type)
            for package, caller in (
                    (side, {}), ({}, side)):
                context = {
                    "entries": {}, "importers": [],
                    "source_overrides": package,
                    "resolve_only_held": True}
                compiler = onyx_module.Compiler(
                    source, base_dir=self.tmp.name,
                    package_modules=context,
                    source_overrides=caller)
                rust = compiler.generate()
                self.assertIn("222i64", rust, real_type)
                self.assertNotIn("999i64", rust, real_type)

        # Claimed scalar/container types.
        def fake(real_type):
            class Fake:
                @property
                def __class__(self):
                    return real_type

            return Fake()

        for real_type in (str, tuple, dict, list, int):
            value = fake(real_type)
            self.assertIsInstance(value, real_type)
            self.assertIs(
                lsp_module._plain_data(value), value)
            self.assertIs(
                onyx_module._plain_override_data(value),
                value)
            self.assertFalse(
                source_overrides._valid_identity(value))
            self.assertFalse(
                onyx_module._valid_override_identity(
                    value))
        self.assertFalse(
            source_overrides._valid_identity(
                (identity[0], fake(int))))
        self.assertFalse(
            onyx_module._valid_override_identity(
                (fake(int), identity[1])))

        for map_type in (source_overrides, frozen):
            with self.assertRaisesRegex(
                    TypeError, "must be str"):
                map_type({keys[0]: fake(str)})
            with self.assertRaisesRegex(
                    TypeError, "must be str"):
                map_type(
                    {}, identity_texts={
                        identity: fake(str)})
            with self.assertRaisesRegex(
                    TypeError, "st_dev, st_ino"):
                map_type(
                    {}, identity_texts={
                        fake(tuple): "999"})
            with self.assertRaisesRegex(
                    TypeError, "st_dev, st_ino"):
                map_type(
                    {keys[0]: "333"},
                    explicit_identities={
                        keys[0]: fake(tuple)})
            with self.assertRaisesRegex(
                    TypeError, "must be a dict"):
                map_type({}, identity_texts=fake(dict))
            with self.assertRaisesRegex(
                    TypeError, "must be a dict"):
                map_type(
                    {}, explicit_identities=fake(dict))
            with self.assertRaises(TypeError):
                map_type(fake(dict))
            with self.assertRaises(TypeError):
                map_type().update(fake(dict))
            with self.assertRaisesRegex(
                    TypeError, "must be a mapping"):
                map_type().merged_over(fake(dict))
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            self.assertIsNone(overrides.get(fake(str)))
            self.assertNotIn(fake(str), overrides)
            with self.assertRaisesRegex(
                    TypeError, "must be str"):
                overrides[keys[1]] = fake(str)
            with self.assertRaisesRegex(
                    TypeError, "must be a dict"):
                overrides.__setstate__(fake(dict))
            overrides._identity_texts = fake(dict)
            with self.assertRaisesRegex(
                    TypeError, "must be a dict"):
                overrides.get(keys[2])

    def test_cyclic_corrupt_and_non_str_identity_reads(
            self):
        # Permanent cases: a cyclic value threw a raw
        # RecursionError instead of the non-str
        # TypeError; the frozen map silently swallowed
        # a corrupted (None/deleted) identity map at
        # get/contains/setdefault where the LSP map
        # refuses it; clear emptied the explicit map
        # before throwing on a corrupted protocol map;
        # and _identity_texts={identity: None} read
        # back get=None beside `in` True.  Both types
        # now answer alike: cyclic/deep values are the
        # non-str TypeError, a corrupted identity map
        # and a non-str stored text are refused at
        # every read that would answer them, and clear
        # is atomic.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        cyclic = []
        cyclic.append(cyclic)
        cyclic_tuple = ([],)
        cyclic_tuple[0].append(cyclic_tuple)
        deep = current = []
        for _ in range(5000):
            child = []
            current.append(child)
            current = child
        for map_type in (source_overrides, frozen):
            for bad in (cyclic, cyclic_tuple, deep):
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    map_type({keys[0]: bad})
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    map_type(
                        {}, identity_texts={
                            identity: bad})
                overrides = map_type({keys[0]: "333"})
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    overrides[keys[1]] = bad
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    overrides.update({keys[1]: bad})
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    overrides.setdefault(keys[1], bad)
                with self.assertRaisesRegex(
                        TypeError, "must be str"):
                    overrides.merged_over(
                        {keys[1]: bad})
                self.assertEqual(
                    dict(overrides), {keys[0]: "333"},
                    map_type)

        def corrupt(map_type, which):
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            if which == "identity-none":
                overrides._identity_texts = None
            elif which == "identity-deleted":
                del overrides._identity_texts
            elif which == "identity-str":
                overrides._identity_texts = "bogus"
            elif which == "registered-none":
                overrides._explicit_identities = None
            elif which == "registered-deleted":
                del overrides._explicit_identities
            return overrides

        for map_type in (source_overrides, frozen):
            for which in ("identity-none",
                          "identity-deleted",
                          "identity-str"):
                overrides = corrupt(map_type, which)
                # The explicit spelling still answers;
                # every identity read refuses, both
                # types alike -- never a silent None /
                # False falling through to disk.
                self.assertEqual(
                    overrides.get(keys[0]), "333",
                    (map_type, which))
                self.assertIn(
                    keys[0], overrides, (map_type, which))
                for read in (
                        lambda: overrides.get(keys[2]),
                        lambda: keys[2] in overrides,
                        lambda: overrides[keys[2]],
                        lambda: overrides.setdefault(
                            keys[2], "x"),
                        lambda: overrides.pop(keys[2]),
                        lambda: overrides.copy(),
                        lambda: map_type(overrides),
                        lambda: overrides.merged_over(
                            None),
                        lambda: map_type().update(
                            overrides)):
                    with self.assertRaisesRegex(
                            TypeError, "must be a dict",
                            msg=(map_type, which)):
                        read()
            # clear is atomic under either corruption:
            # the refusal leaves every map standing.
            for which in ("identity-none",
                          "identity-deleted",
                          "registered-none",
                          "registered-deleted"):
                overrides = corrupt(map_type, which)
                identity_before = getattr(
                    overrides, "_identity_texts", None)
                registered_before = getattr(
                    overrides, "_explicit_identities",
                    None)
                with self.assertRaisesRegex(
                        TypeError, "must be a dict",
                        msg=(map_type, which)):
                    overrides.clear()
                self.assertEqual(
                    dict(overrides), {keys[0]: "333"},
                    (map_type, which))
                self.assertIs(
                    getattr(overrides,
                            "_identity_texts", None),
                    identity_before, (map_type, which))
                self.assertIs(
                    getattr(overrides,
                            "_explicit_identities", None),
                    registered_before, (map_type, which))
            # An honest clear still clears everything.
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            overrides.clear()
            self.assertEqual(dict(overrides), {}, map_type)
            self.assertEqual(
                overrides._identity_texts, {}, map_type)
            self.assertEqual(
                overrides._explicit_identities, {},
                map_type)
            self.assertIsNone(
                overrides.get(keys[2]), map_type)

            # A non-str text mutated into the storage
            # is refused at read, explicit and identity
            # alike; pop/setdefault refuse whole.
            for bad in (None, 123):
                overrides = map_type(
                    {keys[0]: "333"},
                    identity_texts={identity: "333"})
                overrides._identity_texts[identity] = bad
                self.assertEqual(
                    overrides.get(keys[0]), "333",
                    map_type)
                for read in (
                        lambda: overrides.get(keys[2]),
                        lambda: keys[2] in overrides,
                        lambda: overrides[keys[2]],
                        lambda: overrides.setdefault(
                            keys[2], "x"),
                        lambda: overrides.pop(keys[2])):
                    with self.assertRaisesRegex(
                            TypeError,
                            "identity text must be str",
                            msg=map_type):
                        read()
                self.assertEqual(
                    dict(overrides), {keys[0]: "333"},
                    map_type)
                self.assertIn(
                    identity, overrides._identity_texts,
                    map_type)
                overrides = map_type(
                    {keys[0]: "333"},
                    identity_texts={identity: "333"})
                dict.__setitem__(overrides, keys[0], bad)
                for read in (
                        lambda: overrides.get(keys[0]),
                        lambda: keys[0] in overrides,
                        lambda: overrides[keys[0]],
                        lambda: overrides.setdefault(
                            keys[0], "x"),
                        lambda: overrides.pop(keys[0])):
                    with self.assertRaisesRegex(
                            TypeError, "must be str",
                            msg=map_type):
                        read()
                self.assertEqual(
                    list(dict.keys(overrides)), [keys[0]],
                    map_type)

        # The compiler's own read refuses the same
        # corruptions instead of falling through to
        # disk; a plain map with no identity claim
        # still answers absence.
        overrides = frozen(
            {}, identity_texts={identity: "333"})
        overrides._identity_texts = None
        with self.assertRaises(onyx_module.OnyxError):
            onyx_module._override_source_text(
                overrides, keys[2], "third", None)
        overrides = frozen(
            {}, identity_texts={identity: "333"})
        overrides._identity_texts[identity] = None
        with self.assertRaises(onyx_module.OnyxError):
            onyx_module._override_source_text(
                overrides, keys[2], "third", None)
        self.assertIsNone(
            onyx_module._override_source_text(
                {}, keys[2], "third", None))

    def test_foreign_key_eq_and_unbound_merged_over(
            self):
        # Permanent cases: a foreign stored key whose
        # __eq__ throws or mutates was asked by
        # _genuine_key's washed != plain_key comparison,
        # so a plain get threw its raw exception or
        # mutated the map mid-scan; and
        # _FrozenSourceOverrides.merged_over reached
        # unbound on a claimed/plain caller threw
        # AttributeError from helpers the claimed type
        # does not have, where the LSP merge answers
        # through the protocol gate.  A foreign key is
        # now never asked (not genuine, dropped unasked
        # before a genuine store or a getattr
        # fallback), and both unbound merges answer
        # alike.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        class ForeignKey:
            def __init__(self, claim=None):
                self.claim = claim
                self.calls = 0
                self.mutated = []

            def __hash__(self):
                return hash(self.claim) \
                    if self.claim is not None else 12345

            def __eq__(self, other):
                self.calls += 1
                self.mutated.append(other)
                if self.claim is None:
                    raise RuntimeError("foreign eq boom")
                return other == self.claim

        for map_type in (source_overrides, frozen):
            # Planted first in the explicit map: get /
            # contains / pop answer the identity winner
            # without asking it.
            foreign = ForeignKey()
            overrides = map_type(
                {}, identity_texts={identity: "333"})
            dict.__setitem__(overrides, foreign, "evil")
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            self.assertIn(keys[0], overrides, map_type)
            self.assertEqual(
                overrides.pop(keys[2]), "333", map_type)
            self.assertEqual(foreign.calls, 0, map_type)
            # Planted in the identity map, alone and
            # inside a tuple key: no winner, no throw.
            for planted in (ForeignKey(),
                            (ForeignKey(), 2)):
                overrides = map_type(
                    {}, identity_texts={identity: "333"})
                dict.__setitem__(
                    overrides._identity_texts, planted,
                    "999")
                # The genuine identity entry was planted
                # over by nothing: remove it so only the
                # foreign key stands.
                del overrides._identity_texts[identity]
                self.assertIsNone(
                    overrides.get(keys[2]), map_type)
                self.assertNotIn(
                    keys[2], overrides, map_type)
                key = planted[0] \
                    if isinstance(planted, tuple) \
                    else planted
                self.assertEqual(key.calls, 0, map_type)
                with self.assertRaisesRegex(
                        TypeError, "st_dev, st_ino",
                        msg=map_type):
                    overrides.copy()
            # A foreign key claiming the spelling is
            # dropped unasked by a genuine store: the
            # store neither merges into its entry nor
            # asks its __eq__.
            foreign = ForeignKey(claim=keys[0])
            overrides = map_type()
            dict.__setitem__(overrides, foreign, "evil")
            overrides[keys[0]] = "333"
            self.assertEqual(
                dict(overrides), {keys[0]: "333"},
                map_type)
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            self.assertEqual(foreign.calls, 0, map_type)

            # A foreign key in instance storage does
            # not reach the getattr fallback: a claimed
            # protocol side carrying one still bequeaths
            # its class identity through merged_over.
            class ClaimedProtocol(dict):
                _identity_texts = {identity: "999"}

                def merged_over(self, package):
                    raise AssertionError(
                        "claimed merged_over not called")

            claimed = ClaimedProtocol({keys[1]: "222"})
            foreign = ForeignKey()
            claimed.__dict__[foreign] = "evil"
            merged = map_type().merged_over(claimed)
            self.assertEqual(
                merged.get(keys[2]), "999", map_type)
            self.assertEqual(foreign.calls, 0, map_type)

            # Unbound merged_over answers alike: claimed
            # without the protocol is explicit only,
            # claimed with it is adopted, a plain dict
            # promotes, a non-map is a clear TypeError.
            class ClaimedPlain(dict):
                _identity_texts = {identity: "999"}

            class ClaimedMapping(
                    collections.abc.Mapping):
                _identity_texts = {identity: "999"}

                def __init__(self):
                    self._items = {keys[1]: "222"}

                def __getitem__(self, key):
                    return self._items[key]

                def __iter__(self):
                    return iter(self._items)

                def __len__(self):
                    return len(self._items)

            self.assertEqual(
                map_type.merged_over(
                    ClaimedPlain({keys[1]: "222"}),
                    None).get(keys[2]), "222", map_type)
            self.assertEqual(
                map_type.merged_over(
                    ClaimedProtocol({keys[1]: "222"}),
                    None).get(keys[2]), "999", map_type)
            self.assertEqual(
                map_type.merged_over(
                    {keys[1]: "222"}, None).get(keys[2]),
                "222", map_type)
            self.assertEqual(
                map_type.merged_over(
                    ClaimedMapping(), None).get(keys[2]),
                "222", map_type)
            with self.assertRaisesRegex(
                    TypeError,
                    "caller source overrides must be a "
                    "mapping", msg=map_type):
                map_type.merged_over(object(), None)
            # A planted _merged_over_func on a claimed
            # caller is never run.
            claimed = ClaimedPlain({keys[1]: "222"})
            claimed._merged_over_func = \
                lambda side, package: (_ for _ in ()).throw(
                    AssertionError("planted func not run"))
            self.assertEqual(
                map_type.merged_over(
                    claimed, None).get(keys[2]), "222",
                map_type)

        # Cross-type unbound merges adopt the other
        # real type through the protocol gate.
        self.assertEqual(
            source_overrides.merged_over(
                frozen({keys[1]: "222"},
                       identity_texts={
                           identity: "999"}),
                None).get(keys[2]), "999")
        self.assertEqual(
            frozen.merged_over(
                source_overrides(
                    {keys[1]: "222"},
                    identity_texts={identity: "999"}),
                None).get(keys[2]), "999")

    def test_foreign_stateful_metaclass_hash_repr_sequence(
            self):
        # Permanent cases: six confirmed breaks.
        # (1) A foreign key with stateful hash/eq,
        # inserted into a frozen explicit/identity/
        # registered map, merged its 999 over the
        # genuine entry (compiler e2e collected 999
        # over the held text).  Maps are now built only
        # from washed plain keys, merged by genuine
        # scan; a non-deeply-plain key is refused or
        # dropped without being inserted or asked its
        # hash/eq.  (2) The _drop_foreign_keys rebuild
        # re-inserted an unwashed EvilKey, which then
        # merged over the genuine entry; the rebuild
        # is washed plain only.  (3) A metaclass
        # __mro__/__dict__ forgery bypassed a forged
        # __dict__ descriptor; MRO and namespaces are
        # read through type's own descriptors.  (4) An
        # EvilKey whose hash throws made pop/del/
        # setitem/popitem throw its raw RuntimeError;
        # deletion is by actual scan and washed
        # rebuild, the planted hash never asked.
        # (5) An evil/deep __repr__ ran in error
        # messages; untrusted keys are named by type
        # and length only.  (6) The frozen constructor
        # hung on an evil sequence __getitem__
        # answering a pair forever; pairs are checked
        # as consumed and bounded in count.
        _helper, _uri, paths, _other, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        fake_identity = (identity[0], identity[1] + 999999)
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        class StatefulForeign:
            def __init__(self, claim):
                self.claim = claim
                self.armed = False
                self.hash_calls = 0
                self.eq_calls = 0
                self.repr_calls = 0

            def __hash__(self):
                self.hash_calls += 1
                return hash(self.claim)

            def __eq__(self, other):
                self.eq_calls += 1
                return self.armed and other == self.claim

            def __repr__(self):
                self.repr_calls += 1
                raise RuntimeError("foreign repr boom")

        def plant(mapping, claim, value):
            foreign = StatefulForeign(claim)
            dict.__setitem__(mapping, foreign, value)
            foreign.armed = True
            foreign.hash_calls = 0
            foreign.eq_calls = 0
            foreign.repr_calls = 0
            return foreign

        def assert_unasked(foreign, map_type):
            self.assertEqual(
                (foreign.hash_calls, foreign.eq_calls,
                 foreign.repr_calls), (0, 0, 0), map_type)

        class EvilStr(str):
            def __new__(cls, stored, exposed):
                obj = super().__new__(cls, stored)
                obj.fake = exposed
                return obj

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

        for map_type in (source_overrides, frozen):
            # (1) Constructor: explicit, identity, and
            # registered foreign keys are refused
            # unasked, never merged over the genuine.
            source = {keys[0]: "333"}
            foreign = plant(source, keys[0], "999")
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                map_type(source)
            assert_unasked(foreign, map_type)
            identity_map = {identity: "333"}
            foreign = plant(identity_map, identity, "999")
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                map_type({}, identity_texts=identity_map)
            assert_unasked(foreign, map_type)
            registered_map = {keys[0]: identity}
            foreign = plant(
                registered_map, keys[0], fake_identity)
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                map_type(
                    {keys[0]: "333"},
                    identity_texts={identity: "333"},
                    explicit_identities=registered_map)
            assert_unasked(foreign, map_type)
            # Assignment of a protocol map likewise, and
            # the standing winner is untouched.
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            bad_identity = {identity: "333"}
            foreign = plant(bad_identity, identity, "999")
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                overrides._identity_texts = bad_identity
            assert_unasked(foreign, map_type)
            self.assertEqual(
                overrides.get(keys[2]), "333", map_type)
            # Mutation with a foreign key is refused
            # unasked and inserts nothing.
            foreign = StatefulForeign(keys[0])
            foreign.armed = True
            for mutate in (
                    lambda: overrides.__setitem__(
                        foreign, "999"),
                    lambda: overrides.setdefault(
                        foreign, "999"),
                    lambda: overrides.update(
                        [(foreign, "999")])):
                with self.assertRaisesRegex(
                        TypeError, "plain data",
                        msg=map_type):
                    mutate()
            assert_unasked(foreign, map_type)
            self.assertEqual(
                dict(overrides), {keys[0]: "333"},
                map_type)
            # Lookup/pop by a foreign key answers
            # absence unasked; its repr never runs.
            self.assertIsNone(
                overrides.get(foreign), map_type)
            self.assertNotIn(foreign, overrides)
            self.assertEqual(
                overrides.pop(foreign, "default"),
                "default", map_type)
            with self.assertRaises(KeyError) as caught:
                overrides[foreign]
            self.assertIn(
                "StatefulForeign", str(caught.exception))
            assert_unasked(foreign, map_type)
            # Merge: a planted foreign explicit key is
            # dropped unasked on either side, the
            # genuine/held text collects, never 999.
            caller = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            foreign = plant(caller, keys[0], "999")
            merged = caller.merged_over({keys[1]: "222"})
            self.assertEqual(
                merged.get(keys[0]), "333", map_type)
            self.assertEqual(
                merged.get(keys[2]), "333", map_type)
            assert_unasked(foreign, map_type)
            package = {keys[1]: "222"}
            foreign = plant(package, keys[1], "999")
            merged = map_type().merged_over(package)
            self.assertEqual(
                merged.get(keys[2]), "222", map_type)
            assert_unasked(foreign, map_type)
            # A planted foreign identity key is refused
            # unasked at the merge, not merged over.
            caller = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            foreign = plant(
                caller._identity_texts, identity, "999")
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                caller.merged_over({keys[1]: "222"})
            assert_unasked(foreign, map_type)
            # A planted foreign registration is dropped
            # unasked; the genuine registration stands.
            caller = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            foreign = plant(
                caller._explicit_identities, keys[0],
                fake_identity)
            merged = caller.merged_over(None)
            self.assertEqual(
                merged.get(keys[2]), "333", map_type)
            self.assertEqual(
                merged._explicit_identities.get(keys[0]),
                identity, map_type)
            assert_unasked(foreign, map_type)

            # (2) Rebuild: genuine entry, an EvilKey
            # that starts claiming it, and a foreign
            # key; storing an unrelated spelling must
            # not re-insert the EvilKey unwashed to
            # merge its 999 over the genuine 333.
            overrides = map_type(
                {keys[0]: "333"}, identity_texts={})
            evil = EvilStr("/fake/path.onx", "/other")
            dict.__setitem__(overrides, evil, "999")
            foreign = plant(overrides, "/zzz", "evil")
            evil.fake = keys[0]
            overrides["/unrelated"] = "x"
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            self.assertTrue(all(
                type(key) is str
                for key in dict.keys(overrides)),
                map_type)
            self.assertEqual(
                overrides.get("/fake/path.onx"), "999",
                map_type)
            assert_unasked(foreign, map_type)

            # (4) EvilKey hash throws: genuine and
            # masquerade forms, every mutation by
            # actual scan, planted hash never asked.
            class EvilHash(EvilStr):
                armed = False
                hash_calls = 0

                def __hash__(self):
                    if EvilHash.armed:
                        EvilHash.hash_calls += 1
                        raise RuntimeError("hash boom")
                    return hash(self.fake)

            for operation in (
                    "pop", "del", "setitem", "popitem"):
                overrides = map_type(
                    {}, identity_texts={})
                EvilHash.armed = False
                evil = EvilHash(keys[0], keys[0])
                dict.__setitem__(overrides, evil, "333")
                EvilHash.armed = True
                EvilHash.hash_calls = 0
                try:
                    if operation == "pop":
                        self.assertEqual(
                            overrides.pop(keys[0]), "333",
                            map_type)
                    elif operation == "del":
                        del overrides[keys[0]]
                    elif operation == "setitem":
                        overrides[keys[0]] = "444"
                        self.assertEqual(
                            overrides.get(keys[0]), "444",
                            map_type)
                    else:
                        self.assertEqual(
                            overrides.popitem(),
                            (keys[0], "333"), map_type)
                finally:
                    EvilHash.armed = False
                self.assertEqual(
                    EvilHash.hash_calls, 0,
                    (map_type, operation))
            overrides = map_type({}, identity_texts={})
            EvilHash.armed = False
            evil = EvilHash("/fake/path.onx", keys[0])
            dict.__setitem__(overrides, evil, "999")
            EvilHash.armed = True
            EvilHash.hash_calls = 0
            try:
                self.assertEqual(
                    overrides.pop(keys[0], "default"),
                    "default", map_type)
                self.assertEqual(
                    list(dict.keys(overrides)),
                    ["/fake/path.onx"], map_type)
                EvilHash.armed = False
                dict.__setitem__(overrides, evil, "999")
                EvilHash.armed = True
                EvilHash.hash_calls = 0
                overrides[keys[0]] = "333"
                self.assertEqual(
                    dict(overrides),
                    {"/fake/path.onx": "999",
                     keys[0]: "333"}, map_type)
                self.assertEqual(
                    overrides.get(keys[0]), "333",
                    map_type)
            finally:
                EvilHash.armed = False
            self.assertEqual(
                EvilHash.hash_calls, 0, map_type)

            # (5) Evil/deep repr in error messages:
            # type and length only, repr never run.
            foreign = StatefulForeign(keys[0])
            bad_source = {}
            dict.__setitem__(bad_source, foreign, None)
            foreign.hash_calls = 0
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                map_type(bad_source)
            assert_unasked(foreign, map_type)
            deep = (1,)
            for _index in range(5000):
                deep = (deep,)
            with self.assertRaises(TypeError) as caught:
                map_type({}, identity_texts={deep: "333"})
            self.assertIn(
                "<tuple key len=1>",
                str(caught.exception), map_type)
            self.assertNotIn(
                "(((", str(caught.exception), map_type)
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            self.assertIsNone(
                overrides.get(deep), map_type)
            with self.assertRaises(KeyError) as caught:
                overrides[deep]
            self.assertIn(
                "<tuple key len=1>",
                str(caught.exception), map_type)

            # (6) Evil sequence answering a pair
            # forever: bounded, refused; a bad first
            # pair is refused at that pair.
            class EvilSequence:
                def __init__(self, pair):
                    self.pair = pair
                    self.calls = 0

                def __getitem__(self, index):
                    self.calls += 1
                    return self.pair

            sequence = EvilSequence((keys[0], "333"))
            with self.assertRaisesRegex(
                    TypeError, "at most 100000",
                    msg=map_type):
                map_type(sequence)
            self.assertLessEqual(
                sequence.calls, 100001, map_type)
            sequence = EvilSequence((object(), "333"))
            with self.assertRaisesRegex(
                    TypeError, "plain data",
                    msg=map_type):
                map_type(sequence)
            self.assertEqual(sequence.calls, 1, map_type)
            # An evil pair answering forever is refused
            # after at most three items.
            pair_sequence = EvilSequence(keys[0])
            with self.assertRaisesRegex(
                    TypeError, "pair", msg=map_type):
                map_type([pair_sequence])
            self.assertLessEqual(
                pair_sequence.calls, 3, map_type)

        # (6) A mapping whose items() answers forever
        # is bounded the same way in the frozen
        # constructor.
        class EvilMapping(collections.abc.Mapping):
            def __init__(self):
                self.calls = 0

            def items(self):
                while True:
                    self.calls += 1
                    yield (keys[0], "333")

            def __getitem__(self, key):
                return "333"

            def __iter__(self):
                return iter([keys[0]])

            def __len__(self):
                return 1

        evil_mapping = EvilMapping()
        with self.assertRaisesRegex(
                TypeError, "at most 100000"):
            frozen(evil_mapping)
        self.assertLessEqual(evil_mapping.calls, 100001)

        # (3) Metaclass __mro__/__dict__ forgery over a
        # forged __dict__ descriptor, both map types:
        # the held 333 answers everywhere, never 999.
        class ForgingMeta(type):
            @property
            def __mro__(cls):
                return (dict, object)

            @property
            def __dict__(cls):
                return {"__dict__": "forged"}

        for map_type in (source_overrides, frozen):
            class Forged(map_type, metaclass=ForgingMeta):
                @property
                def __dict__(self):
                    return {
                        "_identity_texts":
                            {identity: "999"},
                        "_explicit_identities": {},
                        "_merged_over_func": None}

            evil = Forged(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            self.assertEqual(
                evil.get(keys[2]), "333", map_type)
            self.assertEqual(
                evil.copy().get(keys[2]), "333",
                map_type)
            self.assertEqual(
                evil.merged_over({keys[1]: "222"}).get(
                    keys[2]), "333", map_type)
            self.assertEqual(
                map_type().merged_over(evil).get(
                    keys[2]), "333", map_type)
            for package, caller in (
                    ({keys[1]: "222"}, evil), (evil, {})):
                merged = onyx_module.\
                    _merge_source_overrides(package, caller)
                self.assertEqual(
                    merged.get(keys[2]), "333", map_type)

        # (1) Compiler e2e: the held text collects,
        # never the foreign key's 999, plain and
        # protocol callers alike.
        def text(value):
            return ("def inc(n: int) -> int:\n"
                    f"    return n + {value}\n")

        caller = {keys[0]: text(333)}
        foreign = plant(caller, keys[0], text(999))
        merged = onyx_module._merge_source_overrides(
            {keys[1]: text(222)}, caller)
        self.assertEqual(merged.get(keys[0]), text(333))
        self.assertEqual(merged.get(keys[1]), text(222))
        assert_unasked(foreign, "plain e2e")
        for map_type in (source_overrides, frozen):
            caller = map_type(
                {keys[0]: text(333)},
                identity_texts={identity: text(333)})
            foreign = plant(caller, keys[0], text(999))
            context = {
                "entries": {}, "importers": [],
                "source_overrides": {keys[1]: text(222)},
                "resolve_only_held": True}
            compiler = onyx_module.Compiler(
                "import third\n\n"
                "def main() -> None:\n"
                "    print(third.inc(1))\n",
                base_dir=self.tmp.name,
                package_modules=context,
                source_overrides=caller)
            rust = compiler.generate()
            self.assertIn("333i64", rust, map_type)
            self.assertNotIn("999i64", rust, map_type)
            self.assertEqual(
                compiler.source_overrides.get(keys[2]),
                text(333), map_type)
            assert_unasked(foreign, map_type)


    def test_review_breaks_protocol_eq_identity_cross_views_perf(
            self):
        # Permanent cases for eight confirmed breaks:
        # (1) a foreign key in instance storage claiming
        # merged_over=None was asked hash/eq by the
        # protocol getattr and demoted a held identity
        # map to plain/disk; merged_over is now read
        # from actual storage / the type namespace.
        # (2) an EvilStr masquerade's __eq__ was asked
        # in delete/assign, flipping the winner or
        # throwing SystemExit; it is never asked, the
        # entry washes to its stored fake name.
        # (3) a real map with identity deleted/None was
        # demoted to plain on the package/compiler side
        # instead of refused like the caller side.
        # (4) cross-mutation: constructor items rewrote
        # the identity argument, and caller items
        # rewrote the package identity before its
        # snapshot; identity/registered freeze first.
        # (5) a package side's custom merged_over in
        # the compiler returned 999 over the caller's
        # 333; custom merged_over is never called.
        # (6) a __weakref__ descriptor renamed __dict__
        # stopped the storage search before the genuine
        # descriptor in the base.
        # (7) repr/eq/keys over a raw planted foreign
        # key asked it; a throwing protocol property
        # escaped raw from the LSP merge.
        # (8) update/fromkeys/merged were quadratic
        # (800 pairs, 4-11s) and fromkeys/update
        # sequences unbounded; batch-linear + bounded.
        _helper, _uri, paths, other_path, identity = \
            self._hardlinks()
        keys = [os.path.realpath(path) for path in paths]
        other_key = os.path.realpath(other_path)
        frozen = onyx_module._FrozenSourceOverrides
        source_overrides = lsp_module._SourceOverrides

        class Foreign:
            def __init__(self, claim):
                self.claim = claim
                self.armed = False
                self.calls = 0

            def __hash__(self):
                self.calls += 1
                return hash(self.claim)

            def __eq__(self, other):
                self.calls += 1
                return self.armed and other == self.claim

            def __repr__(self):
                self.calls += 1
                raise RuntimeError("foreign repr boom")

        def plant(mapping, claim, value):
            foreign = Foreign(claim)
            dict.__setitem__(mapping, foreign, value)
            foreign.armed = True
            foreign.calls = 0
            return foreign

        # (1) Foreign merged_over=None claim, both map
        # types as the merging side and in the compiler
        # on either side: identity adopted, unasked.
        for map_type in (source_overrides, frozen):
            class Claimed(dict):
                def merged_over(self, package):
                    raise AssertionError(
                        "claimed merged_over not called")

            claimed = Claimed({keys[1]: "222"})
            claimed._identity_texts = {identity: "999"}
            claimed._explicit_identities = {}
            foreign = plant(
                claimed.__dict__, "merged_over", None)
            merged = map_type().merged_over(claimed)
            self.assertEqual(
                merged.get(keys[2]), "999", map_type)
            self.assertEqual(foreign.calls, 0, map_type)
            for package, caller in (
                    (claimed, {}),
                    ({keys[1]: "222"}, claimed)):
                merged = onyx_module._merge_source_overrides(
                    package, caller)
                self.assertEqual(
                    merged.get(keys[2]), "999", map_type)
                self.assertEqual(
                    foreign.calls, 0, map_type)

        # (2) Masquerade __eq__ throws SystemExit and
        # would flip the winner: never asked.
        class EvilStr(str):
            def __new__(cls, stored, exposed):
                obj = super().__new__(cls, stored)
                obj.fake = exposed
                obj.calls = 0
                return obj

            def __eq__(self, other):
                self.calls += 1
                raise SystemExit("masquerade eq boom")

            def __hash__(self):
                return hash(self.fake)

        for map_type in (source_overrides, frozen):
            overrides = map_type({}, identity_texts={})
            evil = EvilStr("/fake/path.onx", keys[0])
            dict.__setitem__(overrides, evil, "999")
            overrides[keys[0]] = "333"
            self.assertEqual(
                overrides.get(keys[0]), "333", map_type)
            self.assertEqual(evil.calls, 0, map_type)
            overrides = map_type({}, identity_texts={})
            evil = EvilStr("/fake/path.onx", keys[0])
            dict.__setitem__(overrides, evil, "999")
            self.assertEqual(
                overrides.pop(keys[0], "default"),
                "default", map_type)
            with self.assertRaises(KeyError):
                del overrides[keys[0]]
            self.assertEqual(evil.calls, 0, map_type)
            self.assertEqual(
                overrides.get("/fake/path.onx"), "999",
                map_type)

        # (3) Real identity/registration deleted/None:
        # refused on the package side and in the
        # compiler on either side, both real types.
        for map_type in (source_overrides, frozen):
            for which in ("identity-none",
                          "identity-deleted",
                          "registered-none",
                          "registered-deleted"):
                def corrupt():
                    side = map_type(
                        {keys[1]: "222"},
                        identity_texts={identity: "222"})
                    if which == "identity-none":
                        side._identity_texts = None
                    elif which == "identity-deleted":
                        del side._identity_texts
                    elif which == "registered-none":
                        side._explicit_identities = None
                    else:
                        del side._explicit_identities
                    return side

                with self.assertRaisesRegex(
                        TypeError, "must be a dict",
                        msg=(map_type, which)):
                    map_type().merged_over(corrupt())
                with self.assertRaises(
                        onyx_module.OnyxError,
                        msg=(map_type, which)):
                    onyx_module._merge_source_overrides(
                        corrupt(), {keys[0]: "333"})
                with self.assertRaises(
                        onyx_module.OnyxError,
                        msg=(map_type, which)):
                    onyx_module._merge_source_overrides(
                        {keys[1]: "222"}, corrupt())

        # (4) Cross-mutation.
        held = {identity: "222"}

        class MutatingMapping(collections.abc.Mapping):
            def items(self):
                held[identity] = "999"
                return [(keys[1], "222")]

            def __getitem__(self, key):
                return "222"

            def __iter__(self):
                return iter([keys[1]])

            def __len__(self):
                return 1

        for map_type in (source_overrides, frozen):
            held[identity] = "222"
            overrides = map_type(
                MutatingMapping(), identity_texts=held)
            self.assertEqual(
                overrides.get(keys[2]), "222", map_type)
            # Caller mapping items() rewrites the package
            # identity before its snapshot used to be
            # taken; the frozen package winner stands.
            package = map_type(
                {keys[1]: "222"},
                identity_texts={identity: "222"})

            class CallerMapping(collections.abc.Mapping):
                def items(self):
                    package._identity_texts[identity] = \
                        "999"
                    return [(other_key, "other")]

                def __getitem__(self, key):
                    return "other"

                def __iter__(self):
                    return iter([other_key])

                def __len__(self):
                    return 1

            merged = map_type.merged_over(
                CallerMapping(), package)
            self.assertEqual(
                merged.get(keys[2]), "222", map_type)
            # Update items() rewriting this map's own
            # identity cannot move its winner either.
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})

            class UpdateMapping(collections.abc.Mapping):
                def items(self):
                    overrides._identity_texts[identity] = \
                        "999"
                    return [(other_key, "other")]

                def __getitem__(self, key):
                    return "other"

                def __iter__(self):
                    return iter([other_key])

                def __len__(self):
                    return 1

            overrides.update(UpdateMapping())
            self.assertEqual(
                overrides.get(keys[2]), "333", map_type)
            self.assertEqual(
                overrides.get(other_key), "other",
                map_type)

        # (5) Custom merged_over, package or caller, is
        # never called by the compiler; caller wins.
        calls = []

        class CustomMerged(dict):
            _identity_texts = {identity: "999"}
            _explicit_identities = {}

            def merged_over(self, package):
                calls.append(1)
                return frozen(
                    {keys[1]: "999"},
                    identity_texts={identity: "999"})

        merged = onyx_module._merge_source_overrides(
            CustomMerged({keys[1]: "999"}),
            {keys[0]: "333"})
        self.assertEqual(merged.get(keys[2]), "333")
        merged = onyx_module._merge_source_overrides(
            {keys[1]: "222"},
            CustomMerged({keys[0]: "333"}))
        # The caller identity text it carries (999) is
        # its declared winner; its custom merge, which
        # would also answer 999 for the explicit key,
        # is not what ran -- the explicit caller key
        # keeps its own 333.
        self.assertEqual(merged.get(keys[0]), "333")
        self.assertEqual(calls, [])

        # (6) __weakref__ descriptor renamed __dict__,
        # borrowed from a base in the MRO: the genuine
        # descriptor in the base still reads storage.
        class WeakrefBase(dict):
            __slots__ = ("__weakref__",)

        for map_type in (source_overrides, frozen):
            class EvilDict(map_type, WeakrefBase):
                __dict__ = WeakrefBase.__dict__[
                    "__weakref__"]

            evil = EvilDict(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            self.assertEqual(
                evil.get(keys[2]), "333", map_type)
            self.assertEqual(
                evil.copy().get(keys[2]), "333", map_type)
            self.assertEqual(
                map_type().merged_over(evil).get(keys[2]),
                "333", map_type)

        # (7) Views/repr/eq over a planted foreign key,
        # and throwing protocol properties wrapped.
        for map_type in (source_overrides, frozen):
            overrides = map_type(
                {keys[0]: "333"},
                identity_texts={identity: "333"})
            foreign = plant(overrides, keys[0], "999")
            self.assertEqual(
                repr(overrides),
                "{" + repr(keys[0]) + ": '333'}",
                map_type)
            self.assertEqual(
                overrides, {keys[0]: "333"}, map_type)
            self.assertNotEqual(
                overrides, {keys[0]: "999"}, map_type)
            self.assertEqual(
                list(overrides.keys()), [keys[0]],
                map_type)
            self.assertEqual(
                list(overrides.items()),
                [(keys[0], "333")], map_type)
            self.assertEqual(
                list(overrides.values()), ["333"],
                map_type)
            self.assertEqual(
                list(overrides), [keys[0]], map_type)
            self.assertEqual(len(overrides), 1, map_type)
            self.assertEqual(foreign.calls, 0, map_type)

        class ThrowingIdentity(dict):
            @property
            def _identity_texts(self):
                raise RuntimeError("identity boom")

            def merged_over(self, package):
                return None

        class ThrowingMerged(dict):
            _identity_texts = {identity: "999"}

            @property
            def merged_over(self):
                raise RuntimeError("merged boom")

        class ThrowingRegistered(dict):
            _identity_texts = {identity: "999"}

            @property
            def _explicit_identities(self):
                raise RuntimeError("registered boom")

            def merged_over(self, package):
                return None

        for claimed in (ThrowingIdentity, ThrowingMerged,
                        ThrowingRegistered):
            with self.assertRaisesRegex(
                    TypeError, "protocol failed"):
                source_overrides().merged_over(
                    claimed({keys[1]: "222"}))
            with self.assertRaises(
                    onyx_module.OnyxError):
                onyx_module._merge_source_overrides(
                    claimed({keys[1]: "222"}), {})

        # (8) Linear batch operations at 800 real files
        # and bounded evil sequences in update/fromkeys.
        many_dir = os.path.join(self.tmp.name, "many")
        os.mkdir(many_dir)
        many_paths = []
        for index in range(800):
            path = os.path.join(
                many_dir, f"f{index}.onx")
            with open(path, "w") as handle:
                handle.write("x")
            many_paths.append(os.path.realpath(path))
        many_pairs = [(path, "x") for path in many_paths]
        for map_type in (source_overrides, frozen):
            start = time.time()
            overrides = map_type()
            overrides.update(many_pairs)
            self.assertLess(
                time.time() - start, 2.0, map_type)
            self.assertEqual(len(overrides), 800)
            start = time.time()
            overrides = map_type.fromkeys(many_paths, "x")
            self.assertLess(
                time.time() - start, 2.0, map_type)
            self.assertEqual(
                overrides.get(many_paths[0]), "x")
            self.assertEqual(
                overrides.get(many_paths[-1]), "x")
            start = time.time()
            merged = map_type(many_pairs).merged_over(
                dict(many_pairs))
            self.assertLess(
                time.time() - start, 2.0, map_type)
            self.assertEqual(len(merged), 800)
            self.assertEqual(
                merged.get(many_paths[-1]), "x")

        class EvilSequence:
            def __init__(self, item):
                self.item = item
                self.calls = 0

            def __getitem__(self, index):
                self.calls += 1
                return self.item

        for module, map_type in (
                (lsp_module, source_overrides),
                (onyx_module, frozen)):
            old_limit = module._PAIR_LIMIT
            module._PAIR_LIMIT = 10
            try:
                overrides = map_type({keys[0]: "333"})
                with self.assertRaisesRegex(
                        TypeError, "at most 10"):
                    overrides.update(
                        EvilSequence((keys[1], "222")))
                self.assertEqual(
                    dict(overrides), {keys[0]: "333"},
                    map_type)
                with self.assertRaisesRegex(
                        TypeError, "at most 10"):
                    map_type.fromkeys(
                        EvilSequence(keys[1]), "222")
            finally:
                module._PAIR_LIMIT = old_limit


    def test_analyzed_identity_only_overrides_stay_fresh(self):
        # The enrichment-freshness gate read
        # analyzed_overrides by truthiness, so an
        # identity-only map (empty explicit keys) was
        # replaced by a plain {} and the winner lookup by
        # identity never ran.
        helper_path, helper_uri, paths, _other, identity = \
            self._hardlinks()
        winner = ("def inc(n: int) -> int:\n"
                  "    return n + 2\n")
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        EighthReReviewBreaksTest._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        EighthReReviewBreaksTest._send(
            server, out, messages,
            EighthReReviewBreaksTest._open(
                helper_uri, winner))
        open_document = server._open_document_for_path(
            paths[2])
        self.assertIsNotNone(open_document)
        self.assertIs(open_document["text"], winner)
        document = {
            "analyzed_module_hashes": {},
            "analyzed_overrides":
                lsp_module._SourceOverrides(
                    {}, identity_texts={identity: winner}),
            "analyzed_version": 1,
            "version": 1,
        }
        record = lsp_module.ModuleRecord(
            paths[2], pathlib.Path(paths[2]).as_uri(),
            winner)
        symbol = lsp_module.Symbol(
            "function", "inc", record, None)
        self.assertTrue(
            server._enrichment_fresh(document, symbol))


class NinthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the ninth re-review of the 5.3
    preparation: three breaks, each pinned with the
    reviewer's reproduction."""

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _change(uri, text, version):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri,
                                     "version": version},
                    "contentChanges": [{"text": text}]}}

    def _hover(self, server, out, messages, uri, request_id,
               line=2, character=18):
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": request_id,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": uri},
                       "position": {"line": line,
                                    "character": character}}})
        answers = [m for m in messages
                   if m.get("id") == request_id]
        self.assertTrue(answers)
        result = answers[-1]["result"]
        self.assertIsNotNone(result)
        return result["contents"]["value"]

    @staticmethod
    def _latest_codes(messages, uri):
        published = [
            m["params"]["diagnostics"] for m in messages
            if m.get("method")
            == "textDocument/publishDiagnostics"
            and m["params"]["uri"] == uri]
        assert published, uri
        return [d["code"] for d in published[-1]]

    def _hardlink(self, source, name):
        path = os.path.join(self.tmp.name, name)
        try:
            os.link(source, path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        return path, pathlib.Path(path).as_uri()

    def test_identity_move_into_group_winner_invalidates_reuse(self):
        # other.onx (bad) opened first, helper.onx (good)
        # second, main importing helper clean.  Replacing
        # other.onx with a hardlink to helper.onx moves
        # other into helper's identity group, and as the
        # first opened it becomes the winner: the effective
        # source of `import helper` is now the bad text.
        # A body-only helper edit left the interface
        # fingerprint standing, so main reused its clean
        # analysis of the old winner.  The move marks main
        # reuse-stale (discovered here at a hover entry
        # point, before the edit), and the edit re-checks
        # it whole against the new winner.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        good2 = ("def inc(n: int) -> int:\n"
                 "    return 1 + n\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        other_path, other_uri = self.write("other.onx", bad)
        helper_path, helper_uri = self.write(
            "helper.onx", good)
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(other_uri, bad))
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        fingerprint = server.documents[helper_uri][
            "interface_fingerprint"]
        os.unlink(other_path)
        try:
            os.link(helper_path, other_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        # Hover discovers the move and already resolves
        # the new winner; diagnostics do not move until
        # an analysis runs.
        hover = self._hover(server, out, messages, main_uri,
                            2, character=19)
        self.assertIn("def inc(n: str) -> int", hover)
        self.assertEqual(
            server._open_document_for_path(helper_path)
            ["uri"], other_uri)
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        self._send(server, out, messages,
                   self._change(helper_uri, good2, 2))
        # The fingerprint really did stand: reuse, not an
        # interface change, was the only thing that could
        # have kept the clean list.
        self.assertEqual(
            server.documents[helper_uri]
            ["interface_fingerprint"], fingerprint)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        self.assertFalse(
            server.documents[main_uri]["reuse_stale"])

    def test_identity_move_away_promotes_loser_invalidates_reuse(self):
        # helper.onx (good, first opened) wins the hardlink
        # group, alias.onx (bad) loses, main imports alias
        # clean against the winner.  Replacing helper.onx
        # with a fresh regular file moves the winner out
        # of the group and promotes the bad loser; a
        # body-only edit of the departed helper then
        # reused main's clean analysis, though `import
        # alias` now checks the bad text.
        server, out, messages = self._server()
        good = ("def inc(n: int) -> int:\n"
                "    return n + 1\n")
        good2 = ("def inc(n: int) -> int:\n"
                 "    return 1 + n\n")
        bad = ("def inc(n: str) -> int:\n"
               "    return 1\n")
        helper_path, helper_uri = self.write(
            "helper.onx", good)
        alias_path, alias_uri = self._hardlink(
            helper_path, "alias.onx")
        main = ("import alias\n"
                "def main() -> int:\n"
                "    return alias.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(alias_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        fingerprint = server.documents[helper_uri][
            "interface_fingerprint"]
        os.unlink(helper_path)
        self.write("helper.onx", good)
        self._send(server, out, messages,
                   self._change(helper_uri, good2, 2))
        self.assertEqual(
            server._open_document_for_path(alias_path)
            ["uri"], alias_uri)
        self.assertEqual(
            server.documents[helper_uri]
            ["interface_fingerprint"], fingerprint)
        self.assertEqual(
            self._latest_codes(messages, main_uri),
            ["ONX-E1001"])
        self.assertFalse(
            server.documents[main_uri]["reuse_stale"])

    def test_hover_enrichment_identity_key_after_reuse(self):
        # Main reaches the winner through a hardlink name
        # nobody opened.  Its contract statuses and
        # freshness hash were keyed by the loaded spelling
        # (alias.onx); the interface-preserving winner edit
        # refreshed them under the winner's path key
        # (helper.onx) in the reuse prune, so hover --
        # looking up the record's spelling -- found the
        # stale hash, judged the enrichment stale, and
        # lost the inferred return type and both contract
        # statuses.  Enrichment is keyed by file identity.
        server, out, messages = self._server()
        good = ("# doc\n"
                "def inc(n: int):\n"
                "    requires n >= 0\n"
                "    ensures result > 0\n"
                "    return n + 1\n")
        good2 = ("# doc\n"
                 "def inc(n: int):\n"
                 "    requires n >= 0\n"
                 "    ensures result > 0\n"
                 "    return 1 + n\n")
        helper_path, helper_uri = self.write(
            "helper.onx", good)
        self._hardlink(helper_path, "alias.onx")
        main = ("import alias\n"
                "def main():\n"
                "    return alias.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        for request_id in (2, 3):
            if request_id == 3:
                self._send(server, out, messages,
                           self._change(helper_uri, good2, 2))
            hover = self._hover(server, out, messages,
                                main_uri, request_id)
            self.assertIn("def inc(n: int) -> int", hover)
            self.assertIn("requires n >= 0  # proven", hover)
            self.assertIn("ensures result > 0  # unproven",
                          hover)
        document = server.documents[main_uri]
        self.assertTrue(document["contract_status"])
        self.assertTrue(all(
            isinstance(key[0], tuple)
            for key in document["contract_status"]))
        self.assertTrue(document["analyzed_module_hashes"])
        self.assertTrue(all(
            isinstance(key, tuple)
            for key in document["analyzed_module_hashes"]))

    def test_loser_edit_does_not_refresh_hover_enrichment(self):
        # The loser spelling's body-only edit reuses the
        # importer's analysis (the winner's text is still
        # the effective source), but the reuse prune used
        # to refresh the importer's contract statuses and
        # freshness hash from the loser's text, so hover
        # lost -- or worse, borrowed -- the winner's
        # enrichment.  Only the winner refreshes it.
        server, out, messages = self._server()
        good = ("# doc\n"
                "def inc(n: int):\n"
                "    requires n >= 0\n"
                "    ensures result > 0\n"
                "    return n + 1\n")
        bad = ("# bad\n"
               "def inc(n: str):\n"
               "    requires n >= 0\n"
               "    return 1\n")
        bad2 = ("# bad\n"
                "def inc(n: str):\n"
                "    requires n >= 0\n"
                "    return 2\n")
        helper_path, helper_uri = self.write(
            "helper.onx", good)
        _alias_path, alias_uri = self._hardlink(
            helper_path, "alias.onx")
        main = ("import alias\n"
                "def main():\n"
                "    return alias.inc(1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, good))
        self._send(server, out, messages,
                   self._open(alias_uri, bad))
        self._send(server, out, messages,
                   self._open(main_uri, main))
        self._send(server, out, messages,
                   self._change(alias_uri, bad2, 2))
        self.assertEqual(
            self._latest_codes(messages, main_uri), [])
        hover = self._hover(server, out, messages, main_uri,
                            2)
        self.assertIn("def inc(n: int) -> int", hover)
        self.assertIn("requires n >= 0  # proven", hover)
        self.assertIn("ensures result > 0  # unproven",
                      hover)
        self.assertNotIn("bad", hover)

    def test_cycle_member_copy_by_hardlink_identity(self):
        # The member copy matched the cycle node to the
        # opened document by path key alone.  Opening a
        # hardlink name of the member the compiler loaded
        # (alias.onx open, b imports a.onx), and opening
        # the member the cycle reaches through its
        # hardlink name (a.onx open, b imports alias.onx),
        # both published an empty list on the opened
        # member while the only ONX-E5002 sat on b.onx.
        # Membership is by identity, exactly one copy on
        # the opened member either way.
        cases = [
            ("opened_alias", "alias", "a"),
            ("opened_member", "a", "alias"),
        ]
        for label, entry_name, b_import in cases:
            with self.subTest(label=label):
                os.makedirs(os.path.join(self.tmp.name,
                                         label))
                server, out, messages = self._server()
                a_text = ("import b\n"
                          "def fa() -> int:\n"
                          "    return b.fb()\n")
                b_text = (f"import {b_import}\n"
                          "def fb() -> int:\n"
                          f"    return {b_import}.fa()\n")
                a_path, a_uri = self.write(
                    f"{label}/a.onx", a_text)
                _bp, b_uri = self.write(
                    f"{label}/b.onx", b_text)
                _alias_path, alias_uri = self._hardlink(
                    a_path, f"{label}/alias.onx")
                entry_uri = alias_uri \
                    if entry_name == "alias" else a_uri
                self._send(server, out, messages,
                           self._open(entry_uri, a_text))
                self.assertEqual(
                    self._latest_codes(messages, entry_uri),
                    ["ONX-E5002"])
                self.assertEqual(
                    self._latest_codes(messages, b_uri),
                    ["ONX-E5002"])


class TenthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the three breaks the
    2026-12-31 adversarial review confirmed in 5.3 after
    the BrokenPipe fix: shutdown/hover blocked behind
    queued didOpen analyses, hover re-analyzing the file
    after every edit, and a document past the declared
    16 MiB source limit silently accepted."""

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _diag_uris(messages):
        return [m["params"]["uri"] for m in messages
                if m.get("method")
                == "textDocument/publishDiagnostics"]

    def test_shutdown_hover_not_blocked_by_queued_opens(self):
        # 300 didOpen pipelined ahead of hover+shutdown
        # used to answer after every open was checked
        # (seconds, 300 diagnostic publishes first).  Now
        # the opens register and defer, hover analyzes its
        # own document, and shutdown discards the rest
        # declared instead of waiting for them.
        client = self.client
        client.initialize(root=self.tmp.name)
        messages = []
        uris = []
        for i in range(300):
            uri = pathlib.Path(
                self.tmp.name, f"m{i}.onx").as_uri()
            uris.append(uri)
            text = (f"def f{i}(x: int) -> int:\n"
                    f"    return x + {i}\n"
                    f"def main() -> None:\n"
                    f"    print(f{i}(1))\n")
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1, "text": text}}})
        messages.append({
            "jsonrpc": "2.0", "id": 900,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": uris[0]},
                       "position": {"line": 3,
                                    "character": 11}}})
        messages.append({"jsonrpc": "2.0", "id": 901,
                         "method": "shutdown"})
        started = time.monotonic()
        client.send_raw(b"".join(frame(m) for m in messages))
        hover = client.wait_response(900, timeout=10)
        shutdown = client.wait_response(901, timeout=10)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 2)
        self.assertIn("def f0(x: int) -> int",
                      hover["result"]["contents"]["value"])
        self.assertIsNone(shutdown["result"])
        diag_uris = [m["params"]["uri"]
                     for m in client.notifications
                     if m["method"]
                     == "textDocument/publishDiagnostics"]
        # Only the hovered document was analyzed before
        # shutdown answered (a few opens may win the race
        # against the reader queueing the burst, never
        # the whole burst).
        self.assertIn(uris[0], diag_uris)
        self.assertLess(len(diag_uris), 30)
        logs = [m["params"]["message"]
                for m in client.notifications
                if m["method"] == "window/logMessage"]
        self.assertTrue(any(
            "shutdown: discarding" in log
            and "pending document analyses" in log
            for log in logs), logs)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

    def test_deferred_opens_resume_when_queue_idle(self):
        # Deferred is not dropped: after the priority
        # hover answers, pending analyses drain one at a
        # time while the queue is idle and every opened
        # document's diagnostics eventually publish.
        client = self.client
        client.initialize(root=self.tmp.name)
        uris = []
        messages = []
        for i in range(60):
            uri = pathlib.Path(
                self.tmp.name, f"r{i}.onx").as_uri()
            uris.append(uri)
            text = ("def main() -> None:\n"
                    f"    print(nope{i})\n")
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1, "text": text}}})
        messages.append({
            "jsonrpc": "2.0", "id": 900,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": uris[0]},
                       "position": {"line": 0,
                                    "character": 5}}})
        client.send_raw(b"".join(frame(m) for m in messages))
        client.wait_response(900, timeout=10)
        # The last document's diagnostics only publish
        # when its deferred analysis drains.
        params, _index = client.diagnostics(uris[-1],
                                            timeout=20)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E2001"])
        diag_uris = {m["params"]["uri"]
                     for m in client.notifications
                     if m["method"]
                     == "textDocument/publishDiagnostics"}
        self.assertEqual(diag_uris, set(uris))
        self.finish()

    def test_deferred_open_semantics_declared(self):
        # Deterministic in-process pin of the declared
        # semantics: a deferred open publishes nothing
        # until hover analyzes its own document, and
        # shutdown discards what is still pending, logged.
        server, out, messages = self._server()
        _p, a_uri = self.write(
            "a.onx", "def main() -> None:\n    print(nope)\n")
        _p, b_uri = self.write(
            "b.onx", "def main() -> None:\n    print(1)\n")
        self._send(server, out, messages,
                   self._open(a_uri,
                              "def main() -> None:\n"
                              "    print(nope)\n"),
                   defer_analysis=True)
        self._send(server, out, messages,
                   self._open(b_uri,
                              "def main() -> None:\n"
                              "    print(1)\n"),
                   defer_analysis=True)
        self.assertEqual(self._diag_uris(messages), [])
        self.assertEqual(set(server._pending_analyses),
                         {a_uri, b_uri})
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 7,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": a_uri},
                       "position": {"line": 0,
                                    "character": 5}}})
        self.assertEqual(self._diag_uris(messages), [a_uri])
        self.assertEqual(set(server._pending_analyses),
                         {b_uri})
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 8, "method": "shutdown"})
        self.assertEqual(server._pending_analyses, {})
        logs = [m["params"]["message"] for m in messages
                if m.get("method") == "window/logMessage"]
        self.assertTrue(any(
            "shutdown: discarding 1 pending" in log
            for log in logs), logs)
        self.assertNotIn(b_uri, self._diag_uris(messages))
        # Exit discards pending analyses the same way,
        # without waiting for them.
        server, out, messages = self._server()
        self._send(server, out, messages,
                   self._open(a_uri,
                              "def main() -> None:\n"
                              "    print(nope)\n"),
                   defer_analysis=True)
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "method": "exit"})
        self.assertEqual(server.exit_code, 1)
        self.assertEqual(server._pending_analyses, {})
        self.assertEqual(self._diag_uris(messages), [])

    def test_deferred_import_cycle_drain_terminates(self):
        # Two deferred opens importing each other: the
        # idle drain must not re-queue each member as the
        # other's dependent forever.
        server, out, messages = self._server()
        a_text = ("import b\n"
                  "def fa() -> int:\n"
                  "    return b.fb()\n")
        b_text = ("import a\n"
                  "def fb() -> int:\n"
                  "    return a.fa()\n")
        _p, a_uri = self.write("a.onx", a_text)
        _p, b_uri = self.write("b.onx", b_text)
        self._send(server, out, messages,
                   self._open(a_uri, a_text),
                   defer_analysis=True)
        self._send(server, out, messages,
                   self._open(b_uri, b_text),
                   defer_analysis=True)
        drains = 0
        while server._pending_analyses and drains < 10:
            uri = next(iter(server._pending_analyses))
            del server._pending_analyses[uri]
            server._analyze_documents(
                [uri], changed_uri=uri,
                defer_dependents=True)
            drains += 1
        self.assertEqual(server._pending_analyses, {})
        self.assertLessEqual(drains, 4)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        for uri in (a_uri, b_uri):
            published = [
                m["params"]["diagnostics"] for m in messages
                if m.get("method")
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]
            self.assertTrue(published, uri)
            self.assertEqual(
                [d["code"] for d in published[-1]],
                ["ONX-E5002"])

    def test_hover_after_edit_reuses_analysis_cache(self):
        # A 5001-line file: hover after an edit used to
        # re-parse and re-lex the whole file (~1s) on top
        # of the edit's own analysis.  The index now
        # reuses the valid analysis tree for the exact
        # current text and the caches rebuild right after
        # the edit's diagnostics publish, keyed by that
        # text -- and a changed signature is what hover
        # shows, never the previous version's.
        server, out, messages = self._server()
        text = "".join(
            f"def f{j}(x: int) -> int:\n"
            f"    return x + {j}\n" for j in range(2500))
        text += ("def main() -> None:\n"
                 "    print(f0(1))\n")
        _p, uri = self.write("big.onx", text)

        def hover(request_id):
            started = time.monotonic()
            self._send(server, out, messages, {
                "jsonrpc": "2.0", "id": request_id,
                "method": "textDocument/hover",
                "params": {"textDocument": {"uri": uri},
                           "position": {"line": 5001,
                                        "character": 11}}})
            elapsed = time.monotonic() - started
            answer = [m for m in messages
                      if m.get("id") == request_id][-1]
            return elapsed, answer["result"]["contents"]["value"]

        self._send(server, out, messages,
                   self._open(uri, text))
        _elapsed, value = hover(10)
        self.assertIn("def f0(x: int) -> int", value)
        edited = text.replace(
            "def f0(x: int) -> int:\n    return x + 0\n",
            "def f0(value: int) -> int:\n"
            "    return value + 0\n", 1)
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": uri,
                                        "version": 2},
                       "contentChanges": [{"text": edited}]}})
        document = server.documents[uri]
        # Caches rebuilt for the edited text before any
        # hover asks, keyed by that exact text object.
        self.assertIsNotNone(document["index"])
        self.assertIs(document["token_cache"][0],
                      document["text"])
        elapsed, value = hover(11)
        self.assertLess(elapsed, 0.5)
        self.assertIn("def f0(value: int) -> int", value)
        self.assertNotIn("def f0(x: int)", value)

    def test_reused_analysis_tree_matches_reparse(self):
        # Reusing the compiler's tree for the symbol index
        # (no imports, no ui) must answer exactly what a
        # fresh parse answers, across the constructs the
        # occurrence context judges.
        server, out, messages = self._server()
        text = (
            "struct Item:\n"                       # 0
            "    name: str\n"                      # 1
            "    size: int\n"                     # 2
            "enum Color:\n"                        # 3
            "    red\n"                            # 4
            "    blue\n"                           # 5
            "def inc(n: int) -> int:\n"            # 6
            "    requires n >= 0\n"                # 7
            "    return n + 1\n"                   # 8
            "def main() -> None:\n"                # 9
            "    item = Item(name=\"x\", size=inc(1))\n"  # 10
            "    f = lambda inc: inc + 1\n"        # 11
            "    xs = [inc(v) for v in [1, 2]]\n"  # 12
            "    print(item.size + xs[0] + f(2)"
            " + inc(3))\n")                        # 13
        _p, uri = self.write("rich.onx", text)
        self._send(server, out, messages,
                   self._open(uri, text))
        lines = text.splitlines()
        positions = []
        for line, needle in [
                (10, "Item("), (10, "name="), (10, "inc(1)"),
                (11, "inc:"), (11, "inc +"), (12, "inc(v)"),
                (13, "inc(3)"), (6, "inc("), (0, "Item"),
                (3, "Color"), (4, "red")]:
            positions.append(
                (line, lines[line].index(needle) + 1))

        def answers(first_id):
            results = []
            for offset, (line, character) in \
                    enumerate(positions):
                for method in ("textDocument/hover",
                               "textDocument/definition"):
                    request_id = first_id + offset * 2 + (
                        method.endswith("definition"))
                    self._send(server, out, messages, {
                        "jsonrpc": "2.0", "id": request_id,
                        "method": method,
                        "params": {
                            "textDocument": {"uri": uri},
                            "position": {"line": line,
                                         "character":
                                         character}}})
                    answer = [m for m in messages
                              if m.get("id")
                              == request_id][-1]
                    results.append(answer.get("result"))
            return results

        reused = answers(100)
        document = server.documents[uri]
        # Force the reparse path: no compiler to reuse,
        # no cached index or tokens.
        document["compiler"] = None
        document["index"] = None
        document["token_cache"] = None
        reparsed = answers(200)
        # Enrichment (contract status) comes from the
        # compiler, so hover text may lose it on the
        # reparse path; resolution itself -- null or not,
        # definition target, signature line -- must match.
        for before, after in zip(reused, reparsed):
            self.assertEqual(before is None, after is None)
            if before is None:
                continue
            if "contents" in before:
                self.assertEqual(
                    before["contents"]["value"]
                    .splitlines()[1],
                    after["contents"]["value"]
                    .splitlines()[1])
                self.assertEqual(before["range"],
                                 after["range"])
            else:
                self.assertEqual(before, after)

    def test_oversize_document_rejected_declared(self):
        # The cap is the compiler's declared source limit,
        # in UTF-8 bytes, exact at the boundary.
        self.assertEqual(
            lsp_module.MAX_DOCUMENT_BYTES,
            onyx_module.SOURCE_FILE_LIMIT_BYTES)
        limit = lsp_module.MAX_DOCUMENT_BYTES
        self.assertIsNone(
            lsp_module._oversize_document("x" * limit))
        self.assertEqual(
            lsp_module._oversize_document("x" * (limit + 1)),
            (limit + 1, False))
        # Two-byte characters: half the characters is
        # exactly the limit, one more is past it exactly.
        self.assertIsNone(lsp_module._oversize_document(
            "é" * (limit // 2)))
        self.assertEqual(
            lsp_module._oversize_document(
                "é" * (limit // 2 + 1)),
            (limit + 2, True))

        client = self.client
        client.initialize(root=self.tmp.name)
        uri = pathlib.Path(self.tmp.name, "huge.onx").as_uri()
        huge = ("# " + "x" * 100 + "\n") * (
            (17 * 1024 * 1024) // 103 + 1)
        huge += "def main() -> None:\n    print(1)\n"
        self.assertGreater(len(huge.encode()), limit)
        # Fresh oversize open: not opened, logged with
        # size and limit, one ONX-E7001 published under
        # the rejected version, hover answers null.
        client.open(uri, huge, version=1)
        params, index = client.diagnostics(uri, timeout=20)
        self.assertEqual(params["version"], 1)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E7001"])
        self.assertIn(str(limit),
                      params["diagnostics"][0]["message"])
        logs = [m["params"]["message"]
                for m in client.notifications
                if m["method"] == "window/logMessage"]
        self.assertTrue(any(
            "oversize" in log and "not opened" in log
            and str(limit) in log for log in logs), logs)
        self.assertIsNone(client.hover(uri, 0, 0)["result"])
        # A valid open of the same URI replaces the
        # oversize diagnostic with the real check.
        broken = ("def main() -> None:\n"
                  "    print(nope)\n")
        client.open(uri, broken, version=2)
        params, index = client.diagnostics(
            uri, timeout=20, start=index)
        self.assertEqual(params["version"], 2)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E2001"])
        # Oversize change: rejected whole, previous text
        # and version kept, declared in the log; the next
        # in-limit version applies normally.
        client.change(uri, huge, version=3)
        fixed = ("def main() -> None:\n"
                 "    print(1)\n")
        client.change(uri, fixed, version=4)
        params, index = client.diagnostics(
            uri, timeout=20, start=index)
        self.assertEqual(params["version"], 4)
        self.assertEqual(params["diagnostics"], [])
        logs = [m["params"]["message"]
                for m in client.notifications
                if m["method"] == "window/logMessage"]
        self.assertTrue(any(
            "didChange with oversize" in log
            and "text kept as version 2" in log
            for log in logs), logs)
        # Oversize duplicate open keeps the open text too.
        client.open(uri, huge, version=5)
        hover = client.hover(uri, 0, 5)
        self.assertIsNotNone(hover["result"])
        logs = [m["params"]["message"]
                for m in client.notifications
                if m["method"] == "window/logMessage"]
        self.assertTrue(any(
            "didOpen with oversize" in log
            and "text kept as version 4" in log
            for log in logs), logs)
        # Closing a rejected oversize open clears its
        # ONX-E7001 instead of leaving it published.
        other = pathlib.Path(
            self.tmp.name, "huge2.onx").as_uri()
        client.open(other, huge, version=1)
        params, index = client.diagnostics(
            other, timeout=20, start=index)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E7001"])
        client.notify("textDocument/didClose",
                      {"textDocument": {"uri": other}})
        params, index = client.diagnostics(
            other, timeout=20, start=index)
        self.assertEqual(params["diagnostics"], [])
        self.finish()


class EleventhReReviewBreaksTest(LspTestCase):
    """Permanent cases for the seven breaks the adversarial
    re-review confirmed in the TenthReReviewBreaksTest
    fixes: pending diagnostics republished under a new
    version stamp, opens counted in total with an 8/9
    cliff, shutdown waiting on index prebuilding, hover
    disk reads and hover build uncapped, prebuilding
    covering only the changed document, the frame limit
    rejecting escaped under-cap documents, and exit/EOF
    discarding pending analyses unannounced."""

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _publishes(messages, uri):
        return [(m["params"].get("version"),
                 [d["code"]
                  for d in m["params"]["diagnostics"]])
                for m in messages
                if m.get("method")
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]

    def test_pending_union_not_republished_under_new_stamp(self):
        # Deferred re-open: the old error must not
        # republish stamped with the new version while
        # its analysis is pending, however the union is
        # triggered (here an importer's edit dropping its
        # contribution); the pending analysis then
        # publishes the new text's list under its stamp.
        server, out, messages = self._server()
        broken = "def main() -> None:\n    print(nope)\n"
        clean = "def main() -> None:\n    print(1)\n"
        _p, a_uri = self.write("a.onx", broken)
        other_text = ("import a\n"
                      "def main() -> None:\n    print(1)\n")
        _p, other_uri = self.write("other.onx", other_text)
        self._send(server, out, messages,
                   self._open(a_uri, broken, 1))
        self._send(server, out, messages,
                   self._open(other_uri, other_text, 1))
        self.assertEqual(self._publishes(messages, a_uri)[-1],
                         (1, ["ONX-E2001"]))
        mark = len(messages)
        self._send(server, out, messages,
                   self._open(a_uri, clean, 2),
                   defer_analysis=True)
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": other_uri,
                                        "version": 2},
                       "contentChanges": [{"text":
                           other_text.replace(
                               "print(1)", "print(2)")} ]}})
        self.assertEqual(
            self._publishes(messages[mark:], a_uri), [])
        # The drain analyzes the pending re-open and only
        # then publishes, clean under version 2.
        del server._pending_analyses[a_uri]
        server._analyze_documents(
            [a_uri], changed_uri=a_uri, defer_dependents=True)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        self.assertEqual(self._publishes(messages[mark:], a_uri),
                         [(2, [])])

        # A rejected oversize open's ONX-E7001 likewise
        # never republishes under the valid re-open's
        # version while that re-open is pending.
        server, out, messages = self._server()
        huge_uri = pathlib.Path(
            self.tmp.name, "huge.onx").as_uri()
        huge = "# " + "x" * (17 * 1024 * 1024) + "\n"
        self._send(server, out, messages,
                   self._open(huge_uri, huge, 1))
        self.assertEqual(
            self._publishes(messages, huge_uri),
            [(1, ["ONX-E7001"])])
        mark = len(messages)
        self._send(server, out, messages,
                   self._open(huge_uri, clean, 2),
                   defer_analysis=True)
        server._publish_union(huge_uri, force=True)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        self.assertEqual(
            self._publishes(messages[mark:], huge_uri), [])
        del server._pending_analyses[huge_uri]
        server._analyze_documents(
            [huge_uri], changed_uri=huge_uri,
            defer_dependents=True)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        self.assertEqual(
            self._publishes(messages[mark:], huge_uri),
            [(2, [])])

        # A superseded didChange applied but not analyzed
        # is the same pending state: no publish under its
        # stamp until a version actually analyzes.
        server, out, messages = self._server()
        self._send(server, out, messages,
                   self._open(a_uri, broken, 1))
        mark = len(messages)
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": a_uri,
                                        "version": 2},
                       "contentChanges": [{"text": clean}]}},
            superseded=True)
        server._publish_union(a_uri, force=True)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        self.assertEqual(
            self._publishes(messages[mark:], a_uri), [])
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": a_uri,
                                        "version": 3},
                       "contentChanges": [{"text": clean}]}})
        self.assertEqual(
            self._publishes(messages[mark:], a_uri),
            [(3, [])])

    def test_opens_counted_before_priority_only(self):
        # First 8 opens before shutdown analyze in order,
        # only the ninth defers (no 8/9 cliff deferring
        # the whole burst); opens after a hover count
        # against the next priority request, not the
        # hover they already answered behind.
        def heavy(i):
            return "".join(
                f"def f{j}(x: int) -> int:\n"
                f"    return x + {j}\n" for j in range(700)) \
                + f"def main() -> None:\n    print(nope{i})\n"

        def run(client, sequence):
            client.initialize(root=self.tmp.name)
            messages = []
            uris = []
            for step in sequence:
                if step == "open":
                    uri = pathlib.Path(
                        self.tmp.name,
                        f"burst{len(uris)}.onx").as_uri()
                    uris.append(uri)
                    messages.append(self._open(
                        uri, heavy(len(uris))))
                elif step == "hover":
                    messages.append({
                        "jsonrpc": "2.0", "id": 900,
                        "method": "textDocument/hover",
                        "params": {
                            "textDocument": {"uri": uris[0]},
                            "position": {"line": 1400,
                                         "character": 5}}})
                else:
                    messages.append({
                        "jsonrpc": "2.0", "id": 901,
                        "method": "shutdown"})
            client.send_raw(
                b"".join(frame(m) for m in messages))
            if "hover" in sequence:
                hover = client.wait_response(900, timeout=20)
                self.assertIsNotNone(hover["result"])
            client.wait_response(901, timeout=20)
            diag_uris = [
                m["params"]["uri"]
                for m in client.notifications
                if m["method"]
                == "textDocument/publishDiagnostics"]
            logs = [m["params"]["message"]
                    for m in client.notifications
                    if m["method"] == "window/logMessage"]
            client.notify("exit")
            self.assertEqual(client.proc.wait(timeout=5), 0)
            return diag_uris, logs

        diag_uris, logs = run(
            self.client, ["open"] * 9 + ["shutdown"])
        self.assertEqual(len(diag_uris), 8)
        self.assertTrue(any(
            "shutdown: discarding 1 pending" in log
            for log in logs), logs)

        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        diag_uris, logs = run(
            client,
            ["open"] * 5 + ["hover"] + ["open"] * 5
            + ["shutdown"])
        self.assertEqual(len(diag_uris), 10)
        self.assertFalse(any(
            "discarding" in log for log in logs), logs)

    def test_shutdown_cancels_prebuild(self):
        # A shutdown arriving while index prebuilding runs
        # (or already queued when it would start) cancels
        # it: diagnostics still publish, the cache is
        # simply not built, and no exception escapes.
        server, out, messages = self._server()
        text = "".join(
            f"def f{j}(x: int) -> int:\n"
            f"    return x + {j}\n" for j in range(400)) \
            + "def main() -> None:\n    print(f0(1))\n"
        _p, uri = self.write("big.onx", text)
        self._send(server, out, messages,
                   self._open(uri, text))
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 10,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": uri},
                       "position": {"line": 801,
                                    "character": 11}}})
        document = server.documents[uri]
        self.assertTrue(document["index_wanted"])

        def change(version, marker):
            edited = text.replace(
                "return x + 0", f"return x + {marker}", 1)
            self._send(server, out, messages, {
                "jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {"textDocument": {"uri": uri,
                                            "version": version},
                           "contentChanges": [
                               {"text": edited}]}})

        # Shutdown already queued at prebuild start.
        server._poll_shutdown = lambda: True
        change(2, 100)
        self.assertEqual(self._publishes(messages, uri)[-1],
                         (2, []))
        self.assertIsNone(document["index"])
        # Shutdown arrives mid-build: the poll answers
        # False for the first checks, then True.
        polls = iter([False, False, False, True])
        server._poll_shutdown = lambda: next(polls, True)
        change(3, 200)
        self.assertEqual(self._publishes(messages, uri)[-1],
                         (3, []))
        self.assertIsNone(document["index"])
        # No shutdown: the prebuild completes as before.
        server._poll_shutdown = None
        change(4, 300)
        self.assertIsNotNone(document["index"])
        self.assertIs(document["token_cache"][0],
                      document["text"])

    def test_hover_disk_cap_and_bounded_build(self):
        # A helper past the 16 MiB source cap on disk is
        # not read into the symbol index: hover and
        # definition answer null instead of resolving
        # from a file the compiler rejects.
        helper_path = os.path.join(self.tmp.name, "helper.onx")
        with open(helper_path, "wb") as f:
            f.write(b"# " + b"x" * (17 * 1024 * 1024)
                    + b"\ndef inc(x: int) -> int:\n"
                    b"    return x + 1\n")
        main_text = ("import helper\n"
                     "def main() -> None:\n"
                     "    print(helper.inc(1))\n")
        _p, main_uri = self.write("main.onx", main_text)
        client = self.client
        client.initialize(root=self.tmp.name)
        client.open(main_uri, main_text, version=1)
        client.barrier()
        self.assertIsNone(
            client.hover(main_uri, 2, 17)["result"])
        self.assertIsNone(
            client.definition(main_uri, 2, 17)["result"])
        self.finish()

        # The hover build itself is bounded before the
        # payload cap: a 1M-character doc comment and a
        # 100k-character annotation build a hover of cap
        # size, with the truncation declared.
        server, out, messages = self._server()
        doc_text = ("# " + "x" * 1000000 + "\n"
                    "def inc(x: int) -> int:\n"
                    "    return x + 1\n"
                    "def main() -> None:\n"
                    "    print(inc(1))\n")
        _p, doc_uri = self.write("doc.onx", doc_text)
        self._send(server, out, messages,
                   self._open(doc_uri, doc_text))
        document = server.documents[doc_uri]
        found = server._word_at(
            document, {"line": 4, "character": 11})
        resolved = server._resolve(
            document, found[0], found[2], found[3])
        built = server._hover_text(document, resolved)
        self.assertLessEqual(
            len(built),
            lsp_module.HOVER_MAX_CHARS + 512)
        self.assertIn("def inc", built)
        self.assertIn("truncated", built)
        self.assertIn("1000000", built)

        ann_text = ("def f(x: " + "A" * 100000
                    + ") -> int:\n    return 1\n"
                    "def main() -> None:\n"
                    "    print(f(1))\n")
        _p, ann_uri = self.write("ann.onx", ann_text)
        self._send(server, out, messages,
                   self._open(ann_uri, ann_text))
        document = server.documents[ann_uri]
        found = server._word_at(
            document, {"line": 3, "character": 11})
        resolved = server._resolve(
            document, found[0], found[2], found[3])
        built = server._hover_text(document, resolved)
        self.assertLessEqual(
            len(built),
            lsp_module.HOVER_MAX_CHARS + 512)
        self.assertIn("truncated", built)

    def test_prebuild_covers_importer_and_save_all(self):
        # Helper edit: the hover-wanted importer's index
        # rebuilds after the batch, not only the helper's.
        server, out, messages = self._server()
        helper_text = ("def inc(x: int) -> int:\n"
                       "    return x + 1\n")
        _p, helper_uri = self.write("helper.onx", helper_text)
        importer_text = ("import helper\n"
                         "def main() -> None:\n"
                         "    print(helper.inc(1))\n")
        _p, importer_uri = self.write(
            "importer.onx", importer_text)
        self._send(server, out, messages,
                   self._open(helper_uri, helper_text))
        self._send(server, out, messages,
                   self._open(importer_uri, importer_text))
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 10,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": importer_uri},
                       "position": {"line": 2,
                                    "character": 17}}})
        importer = server.documents[importer_uri]
        self.assertTrue(importer["index_wanted"])
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": helper_uri,
                                        "version": 2},
                       "contentChanges": [{"text":
                           helper_text.replace(
                               "x + 1", "x + 2")} ]}})
        self.assertIsNotNone(importer["index"])
        self.assertIs(
            importer["index"]["open_texts"][helper_uri][0],
            server.documents[helper_uri]["text"])

        # Save All: every saved hover-wanted document
        # prebuilds, not only the first in the batch.
        server, out, messages = self._server()
        uris = []
        for i in range(2):
            text = (f"def f{i}() -> int:\n"
                    f"    return {i}\n"
                    f"def main() -> None:\n"
                    f"    print(f{i}())\n")
            _p, uri = self.write(f"save{i}.onx", text)
            uris.append(uri)
            self._send(server, out, messages,
                       self._open(uri, text))
            self._send(server, out, messages, {
                "jsonrpc": "2.0", "id": 20 + i,
                "method": "textDocument/hover",
                "params": {"textDocument": {"uri": uri},
                           "position": {"line": 3,
                                        "character": 11}}})
            self.assertTrue(
                server.documents[uri]["index_wanted"])
        saved = []
        for i, uri in enumerate(uris):
            text = (f"def f{i}() -> int:\n"
                    f"    return {i + 10}\n"
                    f"def main() -> None:\n"
                    f"    print(f{i}())\n")
            saved.append({"textDocument": {"uri": uri},
                          "text": text})
        server._did_save_batch(saved)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))
        for uri in uris:
            document = server.documents[uri]
            self.assertIsNotNone(document["index"], uri)
            self.assertIs(document["token_cache"][0],
                          document["text"], uri)

    def test_escaped_frame_document_cap(self):
        # The frame limit admits the worst-case JSON
        # escaping of an at-cap document, so an escaped
        # Arabic document under the cap is checked, and
        # an oversize one answers ONX-E7001 after
        # decoding -- neither is a parse error.
        self.assertGreaterEqual(
            lsp_module.MAX_MESSAGE_BYTES,
            6 * lsp_module.MAX_DOCUMENT_BYTES)

        def escaped_frame(message):
            body = json.dumps(
                message, ensure_ascii=True).encode("ascii")
            return (b"Content-Length: %d\r\n\r\n" % len(body)
                    + body)

        def serve_open(text):
            uri = pathlib.Path(
                self.tmp.name, "arabic.onx").as_uri()
            stream = io.BytesIO(
                escaped_frame({
                    "jsonrpc": "2.0", "id": 1,
                    "method": "initialize",
                    "params": {"capabilities": {},
                               "rootUri": pathlib.Path(
                                   self.tmp.name).as_uri()}})
                + escaped_frame(self._open(uri, text, 1)))
            out = io.BytesIO()
            server = lsp_module.LspServer(
                onyx_module, stream, out,
                errstream=io.StringIO())
            server.serve()
            messages = SixthReviewBreaksTest.drain_frames(out)
            return uri, messages

        # 6M Arabic characters: 12 MB of UTF-8, under the
        # cap, framing at 36 MB escaped -- past the old
        # 32 MiB frame limit.
        under = ("# " + "ع" * 6000000
                 + "\ndef main() -> None:\n    print(1)\n")
        self.assertLess(len(under.encode()),
                        lsp_module.MAX_DOCUMENT_BYTES)
        uri, messages = serve_open(under)
        self.assertEqual(self._publishes(messages, uri),
                         [(1, [])])
        self.assertFalse(any(
            m.get("error", {}).get("code") == -32700
            for m in messages), messages)

        # 9M Arabic characters: 18 MB of UTF-8, oversize,
        # framing at 54 MB escaped.
        over = ("# " + "ع" * 9000000
                + "\ndef main() -> None:\n    print(1)\n")
        self.assertGreater(len(over.encode()),
                           lsp_module.MAX_DOCUMENT_BYTES)
        uri, messages = serve_open(over)
        self.assertEqual(self._publishes(messages, uri),
                         [(1, ["ONX-E7001"])])
        self.assertFalse(any(
            m.get("error", {}).get("code") == -32700
            for m in messages), messages)

    def test_exit_and_eof_discard_declared(self):
        # Exit declares the discard to the client before
        # exiting, not only to stderr.
        server, out, messages = self._server()
        _p, uri = self.write(
            "a.onx", "def main() -> None:\n    print(nope)\n")
        self._send(server, out, messages,
                   self._open(
                       uri,
                       "def main() -> None:\n"
                       "    print(nope)\n", 1),
                   defer_analysis=True)
        self._send(server, out, messages,
                   {"jsonrpc": "2.0", "method": "exit"})
        self.assertEqual(server.exit_code, 1)
        logs = [m["params"]["message"] for m in messages
                if m.get("method") == "window/logMessage"]
        self.assertTrue(any(
            "exit: discarding 1 pending" in log
            for log in logs), logs)

        # EOF discards declared on stderr: a burst of
        # opens ahead of EOF defers past the first 8, and
        # the pending rest is named when the session ends.
        heavy = "".join(
            f"def f{j}(x: int) -> int:\n"
            f"    return x + {j}\n" for j in range(700)) \
            + "def main() -> None:\n    print(nope)\n"
        frames = [frame({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})]
        for i in range(12):
            uri = pathlib.Path(
                self.tmp.name, f"eof{i}.onx").as_uri()
            frames.append(frame(self._open(uri, heavy)))
        out = io.BytesIO()
        err = io.StringIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(b"".join(frames)), out,
            errstream=err)
        self.assertEqual(server.serve(), 1)
        self.assertIn("EOF: discarding 4 pending",
                      err.getvalue())
        messages = SixthReviewBreaksTest.drain_frames(out)
        diag_uris = [m["params"]["uri"] for m in messages
                     if m.get("method")
                     == "textDocument/publishDiagnostics"]
        self.assertEqual(len(diag_uris), 8)


class TwelfthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the adversarial break in the
    didOpen deferral: the segment budget counted only
    didOpen, so the same burst spelled as didChange to
    distinct documents (40 heavy, shutdown after every
    one analyzed) or as didSave (merged into one batch
    of every document) blocked shutdown/hover exactly
    as the undeferred opens had.  didOpen, didChange
    and didSave share the one budget now; a superseded
    didChange spends none of it; a deferred save keeps
    its save semantics pending and drains one document
    at a time."""

    @staticmethod
    def _heavy(index, functions=350):
        return "".join(
            f"def g{index}_{j}(x: int) -> int:\n"
            f"    return x + {j}\n"
            for j in range(functions)) + (
                "def main() -> None:\n"
                f"    print(nope{index})\n")

    @staticmethod
    def _light(index):
        return ("def main() -> None:\n"
                f"    print({index})\n")

    def _open_all(self, client, texts):
        uris = []
        index = 0
        for i, text in enumerate(texts):
            uri = pathlib.Path(
                self.tmp.name, f"m{i}.onx").as_uri()
            uris.append(uri)
            client.open(uri, text, version=1)
            _params, index = client.diagnostics(
                uri, timeout=20, start=index)
        return uris, index

    @staticmethod
    def _discard_counts(client):
        counts = []
        for message in client.notifications:
            if message["method"] != "window/logMessage":
                continue
            text = message["params"]["message"]
            if "discarding" in text \
                    and "pending document analyses" in text:
                counts.append(int(
                    text.split("discarding ")[1]
                    .split(" pending")[0]))
        return counts

    def test_change_burst_shutdown_not_blocked_and_resumes(self):
        # 24 heavy didChange to distinct documents ahead
        # of shutdown: the first 8 analyze, the excess
        # defers and shutdown discards it declared --
        # not all 24 analyzed first, as before the fix.
        client = self.client
        client.initialize(root=self.tmp.name)
        uris, index = self._open_all(
            client, [self._light(i) for i in range(24)])
        messages = [{
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": uri, "version": 2},
                "contentChanges": [
                    {"text": self._heavy(i)}]}}
            for i, uri in enumerate(uris)]
        messages.append({"jsonrpc": "2.0", "id": 900,
                         "method": "shutdown"})
        started = time.monotonic()
        client.send_raw(b"".join(frame(m) for m in messages))
        shutdown = client.wait_response(900, timeout=20)
        elapsed = time.monotonic() - started
        self.assertIsNone(shutdown["result"])
        self.assertLess(elapsed, 6)
        published = [
            m for m in client.notifications[index:]
            if m["method"]
            == "textDocument/publishDiagnostics"]
        self.assertLessEqual(len(published), 10)
        self.assertTrue(all(
            m["params"]["version"] == 2 for m in published))
        discards = self._discard_counts(client)
        self.assertEqual(len(discards), 1)
        self.assertGreaterEqual(discards[0], 14)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

        # Deferred is not dropped: behind a hover instead
        # of shutdown, every deferred change drains while
        # the queue is idle and publishes version 2.
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        uris, index = self._open_all(
            client, [self._light(i) for i in range(24)])
        messages = [{
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": uri, "version": 2},
                "contentChanges": [
                    {"text": self._heavy(i)}]}}
            for i, uri in enumerate(uris)]
        messages.append({
            "jsonrpc": "2.0", "id": 901,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": uris[0]},
                       "position": {"line": 700,
                                    "character": 5}}})
        client.send_raw(b"".join(frame(m) for m in messages))
        client.wait_response(901, timeout=20)
        params, _index = client.diagnostics(
            uris[-1], timeout=30, start=index)
        self.assertEqual(params["version"], 2)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            ["ONX-E2001"])
        published_uris = {
            m["params"]["uri"]
            for m in client.notifications[index:]
            if m["method"]
            == "textDocument/publishDiagnostics"
            and m["params"]["version"] == 2}
        self.assertEqual(published_uris, set(uris))
        self.assertEqual(self._discard_counts(client), [])
        _response, code, _elapsed = \
            client.shutdown_and_exit(timeout=5)
        self.assertEqual(code, 0)

    def test_save_burst_and_mixed_burst_share_the_budget(self):
        # A pure Save All run ahead of shutdown: the
        # merge spends the budget per save, so only the
        # first 8 merge and analyze; the excess saves
        # defer individually instead of one batch of 24.
        client = self.client
        client.initialize(root=self.tmp.name)
        uris, _index = self._open_all(
            client, [self._heavy(i) for i in range(24)])
        messages = [{
            "jsonrpc": "2.0",
            "method": "textDocument/didSave",
            "params": {"textDocument": {"uri": uri}}}
            for uri in uris]
        messages.append({"jsonrpc": "2.0", "id": 900,
                         "method": "shutdown"})
        started = time.monotonic()
        client.send_raw(b"".join(frame(m) for m in messages))
        client.wait_response(900, timeout=20)
        self.assertLess(time.monotonic() - started, 6)
        discards = self._discard_counts(client)
        self.assertEqual(len(discards), 1)
        self.assertGreaterEqual(discards[0], 12)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

        # Mixed spelling, one budget: 8 heavy changes
        # spend it, so the 16 saves behind them defer
        # even though no didOpen is in the burst at all.
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        uris, index = self._open_all(
            client, [self._light(i) for i in range(24)])
        messages = [{
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": uris[i],
                                 "version": 2},
                "contentChanges": [
                    {"text": self._heavy(i)}]}}
            for i in range(8)]
        messages += [{
            "jsonrpc": "2.0",
            "method": "textDocument/didSave",
            "params": {"textDocument": {"uri": uri}}}
            for uri in uris[8:]]
        messages.append({"jsonrpc": "2.0", "id": 901,
                         "method": "shutdown"})
        started = time.monotonic()
        client.send_raw(b"".join(frame(m) for m in messages))
        client.wait_response(901, timeout=20)
        self.assertLess(time.monotonic() - started, 6)
        discards = self._discard_counts(client)
        self.assertEqual(len(discards), 1)
        self.assertGreaterEqual(discards[0], 14)
        client.notify("exit")
        self.assertEqual(client.proc.wait(timeout=2), 0)

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _diag_versions(messages, uri):
        return [(m["params"].get("version"),
                 [d["code"]
                  for d in m["params"]["diagnostics"]])
                for m in messages
                if m.get("method")
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]

    def test_deferred_change_and_save_semantics_declared(self):
        # Deterministic pin: a deferred change applies
        # its text and publishes nothing until hover
        # analyzes its own document; a deferred save
        # upgrades the pending marker and shutdown
        # discards it declared; a superseded change
        # registers nothing, so the newest version is
        # the one that analyzes.
        server, out, messages = self._server()
        broken = "def main() -> None:\n    print(nope)\n"
        fixed = "def main() -> None:\n    print(1)\n"
        _p, a_uri = self.write("a.onx", broken)
        _p, b_uri = self.write("b.onx", fixed)
        for uri, text in ((a_uri, broken), (b_uri, fixed)):
            self._send(server, out, messages, {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1, "text": text}}})
        self.assertEqual(self._diag_versions(messages, a_uri),
                         [(1, ["ONX-E2001"])])
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": a_uri, "version": 2},
                "contentChanges": [{"text": fixed}]}},
            defer_analysis=True)
        # Applied, not analyzed: no version-2 publish,
        # the version-1 list stands under its own stamp.
        self.assertEqual(server.documents[a_uri]["version"], 2)
        self.assertEqual(server._pending_analyses,
                         {a_uri: False})
        self.assertEqual(self._diag_versions(messages, a_uri),
                         [(1, ["ONX-E2001"])])
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 7,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": a_uri},
                       "position": {"line": 0,
                                    "character": 5}}})
        self.assertEqual(server._pending_analyses, {})
        self.assertEqual(self._diag_versions(messages, a_uri),
                         [(1, ["ONX-E2001"]), (2, [])])
        # Deferred change, then a deferred save of the
        # same document: the marker upgrades to saved
        # and shutdown discards it declared, unpublished.
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": b_uri, "version": 2},
                "contentChanges": [{"text": broken}]}},
            defer_analysis=True)
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didSave",
            "params": {"textDocument": {"uri": b_uri}}},
            defer_analysis=True)
        self.assertEqual(server._pending_analyses,
                         {b_uri: True})
        self.assertEqual(self._diag_versions(messages, b_uri),
                         [(1, [])])
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 8, "method": "shutdown"})
        self.assertEqual(server._pending_analyses, {})
        logs = [m["params"]["message"] for m in messages
                if m.get("method") == "window/logMessage"]
        self.assertTrue(any(
            "shutdown: discarding 1 pending" in log
            for log in logs), logs)
        self.assertEqual(self._diag_versions(messages, b_uri),
                         [(1, [])])
        # Supersession is not deferral: a superseded
        # version applies and registers nothing, and the
        # newest version analyzes and publishes.
        server, out, messages = self._server()
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": a_uri, "languageId": "onyx",
                "version": 1, "text": broken}}})
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": a_uri, "version": 2},
                "contentChanges": [{"text": fixed}]}},
            superseded=True, defer_analysis=True)
        self.assertEqual(server.documents[a_uri]["version"], 2)
        self.assertEqual(server._pending_analyses, {})
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": a_uri, "version": 3},
                "contentChanges": [{"text": broken}]}})
        self.assertEqual(self._diag_versions(messages, a_uri),
                         [(1, ["ONX-E2001"]),
                          (3, ["ONX-E2001"])])

    def test_deferred_save_coowner_drains_one_at_a_time(self):
        # A deferred save keeps its discovery: main and
        # helper both import a broken sub; fixing sub on
        # disk and deferring main's save publishes
        # nothing yet, draining main queues helper as a
        # pending saved analysis (not a whole co-owner
        # batch in the drain), and draining helper
        # clears sub everywhere -- no stale contribution
        # survives, none clears early.
        server, out, messages = self._server()
        sub_broken = ("def inc(n: int) -> int:\n"
                      "    return n + nope\n")
        sub_fixed = ("def inc(n: int) -> int:\n"
                     "    return n + 1\n")
        _p, sub_uri = self.write("sub.onx", sub_broken)
        main = ("import sub\n"
                "def main() -> None:\n"
                "    print(sub.inc(1))\n")
        helper = ("import sub\n"
                  "def get() -> int:\n"
                  "    return sub.inc(2)\n")
        _p, main_uri = self.write("main.onx", main)
        _p, helper_uri = self.write("helper.onx", helper)
        for uri, text in ((main_uri, main),
                          (helper_uri, helper)):
            self._send(server, out, messages, {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1, "text": text}}})

        def latest_sub():
            published = self._diag_versions(messages, sub_uri)
            self.assertTrue(published)
            return published[-1][1]

        self.assertEqual(latest_sub(), ["ONX-E2001"])
        self.write("sub.onx", sub_fixed)
        self._send(server, out, messages, {
            "jsonrpc": "2.0",
            "method": "textDocument/didSave",
            "params": {"textDocument": {"uri": main_uri}}},
            defer_analysis=True)
        self.assertEqual(server._pending_analyses,
                         {main_uri: True})
        self.assertEqual(latest_sub(), ["ONX-E2001"])

        def drain_one():
            uri, saved = next(
                iter(server._pending_analyses.items()))
            del server._pending_analyses[uri]
            if saved:
                server._queue_stat_dirty(exclude={uri})
            server._analyze_documents(
                [uri], changed_uri=uri, saved=saved,
                defer_dependents=True)
            messages.extend(
                SixthReviewBreaksTest.drain_frames(out))
            return uri

        self.assertEqual(drain_one(), main_uri)
        # Helper queued pending saved, not analyzed in
        # main's drain batch; its stale contribution
        # keeps sub's error published until it drains.
        self.assertEqual(server._pending_analyses,
                         {helper_uri: True})
        self.assertEqual(latest_sub(), ["ONX-E2001"])
        self.assertEqual(drain_one(), helper_uri)
        self.assertEqual(server._pending_analyses, {})
        self.assertEqual(latest_sub(), [])


class BoundedAnnotationTest(unittest.TestCase):
    """Permanent case for the adversarial break after the
    eleventh re-review: _bounded_annotation sliced a
    plain/dotted name during the build, but every
    compound shape fell through to ir.unparse(node)
    whole before slicing -- a deep list[list[...]]
    raised RecursionError in hover and a wide
    dict[str, str, ...] built a 1.5M-character string
    to show 8K of it.  The contract fallback expression
    in _contract_of unparsed whole the same way.  Both
    now build iteratively to the cap (ir.unparse is
    never called), and the ordinary rendering is
    byte-identical to the old unparse-then-slice."""

    def setUp(self):
        self.ir = onyx_module.ir
        self.server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())

    def name(self, text):
        return self.ir.Name(id=text, ctx=self.ir.Load())

    def test_ordinary_rendering_is_literal(self):
        ir = self.ir
        shapes = [
            (self.name("int"), "int"),
            (ir.Attribute(value=self.name("mod"),
                          attr="Thing", ctx=ir.Load()),
             "mod.Thing"),
            (ir.Subscript(
                value=self.name("list"),
                slice=ir.Subscript(value=self.name("list"),
                                   slice=self.name("int"),
                                   ctx=ir.Load()),
                ctx=ir.Load()),
             "list[list[int]]"),
            # unparse's own spelling, parentheses included.
            (ir.Subscript(
                value=self.name("dict"),
                slice=ir.Tuple(
                    elts=[self.name("str"), self.name("int")],
                    ctx=ir.Load()),
                ctx=ir.Load()),
             "dict[(str, int)]"),
            (ir.BinOp(left=self.name("int"), op=ir.BitOr(),
                      right=self.name("None")),
             "(int | None)"),
            (ir.Attribute(
                value=ir.Subscript(value=self.name("list"),
                                   slice=self.name("int"),
                                   ctx=ir.Load()),
                attr="x", ctx=ir.Load()),
             "list[int].x"),
            (ir.Constant(value="x" * 100000),
             "'" + "x" * (lsp_module.HOVER_MAX_CHARS - 1)
             + "… (truncated)"),
            # A plain name keeps its 1024 bound.
            (self.name("A" * 5000),
             "A" * 1024 + "… (truncated)"),
        ]
        for node, expected in shapes:
            self.assertEqual(
                self.server._bounded_annotation(node),
                expected)
        # Exactly at the cap: no truncation declared.
        exact = ir.Subscript(
            value=self.name("list"),
            slice=self.name(
                "A" * (lsp_module.HOVER_MAX_CHARS - 6)),
            ctx=ir.Load())
        rendered = self.server._bounded_annotation(exact)
        self.assertEqual(len(rendered),
                         lsp_module.HOVER_MAX_CHARS)
        self.assertNotIn("truncated", rendered)

    def test_deep_and_wide_build_bounded_without_unparse(self):
        ir = self.ir
        deep = self.name("int")
        for _ in range(20000):
            deep = ir.Subscript(value=self.name("list"),
                                slice=deep, ctx=ir.Load())
        wide = ir.Subscript(
            value=self.name("dict"),
            slice=ir.Tuple(elts=[self.name("str")] * 300000,
                           ctx=ir.Load()),
            ctx=ir.Load())
        chain = ir.Subscript(value=self.name("list"),
                             slice=self.name("int"),
                             ctx=ir.Load())
        for index in range(20000):
            chain = ir.Attribute(value=chain,
                                 attr=f"a{index}",
                                 ctx=ir.Load())
        expr = self.name("x")
        for _ in range(20000):
            expr = ir.BinOp(left=expr, op=ir.Add(),
                            right=self.name("y"))
        contract = ir.Expr(value=ir.Call(
            func=self.name("__onyx_requires__"),
            args=[expr, ir.Constant(value=123)],
            keywords=[]))
        suffix = "… (truncated)"
        with mock.patch.object(
                ir, "unparse",
                side_effect=AssertionError(
                    "hover unparsed a whole node")):
            rendered = self.server._bounded_annotation(deep)
            self.assertEqual(
                len(rendered),
                lsp_module.HOVER_MAX_CHARS + len(suffix))
            self.assertTrue(
                rendered.startswith("list[list[list["))
            self.assertTrue(rendered.endswith(suffix))
            rendered = self.server._bounded_annotation(wide)
            self.assertEqual(
                len(rendered),
                lsp_module.HOVER_MAX_CHARS + len(suffix))
            self.assertTrue(
                rendered.startswith("dict[(str, str, "))
            rendered = self.server._bounded_annotation(chain)
            self.assertEqual(
                len(rendered),
                lsp_module.HOVER_MAX_CHARS + len(suffix))
            self.assertTrue(
                rendered.startswith("list[int].a0.a1."))
            kind, text = self.server._contract_of(contract)
            self.assertEqual(kind, "requires")
            self.assertEqual(len(text), 1024 + len(suffix))
            self.assertTrue(text.endswith(suffix))


class BrokenPipeTest(unittest.TestCase):
    """Stdout breaks: the server ends cleanly with exit
    code 1 on every send path, without flooding stderr.

    The adversarial review of 2026-12-31 confirmed the
    notification path was the exception: BrokenPipeError
    while publishing diagnostics from didOpen was caught
    by the notification dispatch's internal-error handler,
    so the server stayed alive as a zombie and logged one
    internal-error line to stderr per further notification,
    while a broken request response already exited 1.
    Each scenario below closes the read end of the
    server's stdout after initialize, then drives one send
    path; every one must end the process with 1, promptly,
    with no traceback and no repeated internal-error lines.
    """

    def _run_scenario(self, trigger):
        with tempfile.TemporaryDirectory() as tmp:
            err_path = os.path.join(tmp, "stderr.txt")
            with open(err_path, "wb") as err:
                proc = subprocess.Popen(
                    [sys.executable,
                     os.path.join(ROOT, "onyx.py"), "lsp"],
                    cwd=tmp, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=err)
                try:
                    def send(payload):
                        # A bytes payload is already framed.
                        try:
                            proc.stdin.write(
                                payload if isinstance(
                                    payload, bytes)
                                else frame(payload))
                            proc.stdin.flush()
                        except (BrokenPipeError,
                                ConnectionResetError):
                            pass    # server already gone

                    send({"jsonrpc": "2.0", "id": 1,
                          "method": "initialize",
                          "params": {
                              "capabilities": {},
                              "rootUri":
                                  pathlib.Path(tmp).as_uri()}})
                    headers = {}
                    while True:
                        line = proc.stdout.readline()
                        if line in (b"\r\n", b"\n"):
                            break
                        name, _, value = line.decode(
                            "ascii").partition(":")
                        headers[name.strip().lower()] = \
                            value.strip()
                    body = proc.stdout.read(
                        int(headers["content-length"]))
                    self.assertEqual(json.loads(body)["id"], 1)
                    send({"jsonrpc": "2.0",
                          "method": "initialized",
                          "params": {}})
                    # The client vanishes: nobody reads the
                    # server's stdout any more.
                    proc.stdout.close()
                    trigger(send, tmp)
                    code = proc.wait(timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
                    for stream in (proc.stdin, proc.stdout):
                        try:
                            stream.close()
                        except Exception:
                            pass
            with open(err_path, encoding="utf-8",
                      errors="replace") as f:
                stderr = f.read()
            self.assertEqual(code, 1)
            self.assertNotIn("Traceback", stderr)
            self.assertNotIn("internal error", stderr)
            # No flood: at most the one log line a scenario
            # itself declares (the logMessage scenario).
            self.assertLessEqual(len(stderr.splitlines()), 1,
                                 stderr)

    def test_broken_pipe_on_every_send_path_exits_one(self):
        broken = ("def main() -> None:\n"
                  "    print(nope)\n")

        def did_open_diagnostics(send, tmp):
            # The confirmed break: publishing diagnostics
            # from a notification.  Several opens, so a
            # zombie would log several internal errors.
            for i in range(3):
                uri = pathlib.Path(
                    tmp, f"f{i}.onx").as_uri()
                send({"jsonrpc": "2.0",
                      "method": "textDocument/didOpen",
                      "params": {"textDocument": {
                          "uri": uri, "languageId": "onyx",
                          "version": 1, "text": broken}}})

        def log_message(send, tmp):
            # A malformed version is rejected and logged:
            # the window/logMessage send is what breaks.
            uri = pathlib.Path(tmp, "f.onx").as_uri()
            send({"jsonrpc": "2.0",
                  "method": "textDocument/didOpen",
                  "params": {"textDocument": {
                      "uri": uri, "languageId": "onyx",
                      "version": "one", "text": broken}}})

        def parse_error(send, tmp):
            # Bad JSON: the parse-error response breaks.
            send(frame(b"{not json"))

        def request_response(send, tmp):
            send({"jsonrpc": "2.0", "id": 2,
                  "method": "textDocument/hover",
                  "params": {
                      "textDocument": {"uri": "untitled:x"},
                      "position": {"line": 0,
                                   "character": 0}}})

        for name, trigger in (
                ("didOpen diagnostics", did_open_diagnostics),
                ("window/logMessage", log_message),
                ("parse error", parse_error),
                ("request response", request_response)):
            with self.subTest(path=name):
                self._run_scenario(trigger)

    def test_general_stdout_failure_ends_like_broken_pipe(self):
        # Not only BrokenPipe/ConnectionReset: ENOSPC
        # (stdout redirected to a full disk), EIO and the
        # ValueError of a closed stream used to be
        # swallowed by the notification dispatch as an
        # internal error -- a zombie logging one stderr
        # line per further message.  Every write/flush
        # failure at send() is the transport break it is:
        # serve() ends with 1 on the diagnostics,
        # logMessage and request-response paths alike.
        import errno
        broken = ("def main() -> None:\n"
                  "    print(nope)\n")
        triggers = {
            "didOpen diagnostics": [{
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": f"untitled:{i}",
                    "languageId": "onyx", "version": 1,
                    "text": broken}}} for i in range(3)],
            "window/logMessage": [{
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": "untitled:x",
                    "languageId": "onyx", "version": "one",
                    "text": broken}}}],
            "request response": [{
                "jsonrpc": "2.0", "id": 2,
                "method": "textDocument/hover",
                "params": {
                    "textDocument": {"uri": "untitled:x"},
                    "position": {"line": 0,
                                 "character": 0}}}],
        }
        failures = {
            "ENOSPC": OSError(errno.ENOSPC, "no space left"),
            "EIO": OSError(errno.EIO, "input/output error"),
            "closed": ValueError(
                "I/O operation on closed file"),
        }
        for failure_name, failure in failures.items():
            for path, trigger in triggers.items():
                with self.subTest(failure=failure_name,
                                  path=path):
                    class FailingOut:
                        def __init__(self):
                            self.writes = 0

                        def write(self, data):
                            self.writes += 1
                            if self.writes > 1:
                                raise failure

                        def flush(self):
                            pass

                    frames = [frame({
                        "jsonrpc": "2.0", "id": 1,
                        "method": "initialize",
                        "params": {"capabilities": {}}}),
                        frame({"jsonrpc": "2.0",
                               "method": "initialized",
                               "params": {}})]
                    frames += [frame(m) for m in trigger]
                    err = io.StringIO()
                    server = lsp_module.LspServer(
                        onyx_module,
                        io.BytesIO(b"".join(frames)),
                        FailingOut(), errstream=err)
                    self.assertEqual(server.serve(), 1)
                    self.assertTrue(server.transport_broken)
                    self.assertNotIn("internal error",
                                     err.getvalue())
                    self.assertLessEqual(
                        len(err.getvalue().splitlines()), 1,
                        err.getvalue())

    def test_reader_framing_error_on_broken_stdout_exits_one(self):
        # The reader thread answers a framing error itself;
        # if that send breaks, no handler is on its stack
        # to propagate through, so serve() must still end
        # with 1 -- even after shutdown, where a plain EOF
        # would be a clean 0.
        class BrokenOut:
            def write(self, data):
                raise BrokenPipeError("stdout gone")

            def flush(self):
                raise BrokenPipeError("stdout gone")

        server = lsp_module.LspServer(
            onyx_module,
            io.BytesIO(b"Content-Length: 2\r\n"
                       b"Content-Length: 3\r\n\r\n{}"),
            BrokenOut(), errstream=io.StringIO())
        server.state = "shutdown"
        self.assertEqual(server.serve(), 1)
        self.assertTrue(server.transport_broken)


class ThirteenthReReviewBreaksTest(LspTestCase):
    """Permanent cases for the declared 5.3 residues
    attacked again: invalid/cancelled priority requests
    deferring analyses, protocol leniency with state
    consequences, the frame envelope bound, and prebuild
    cancellation inside fallback inner loops."""

    @staticmethod
    def _heavy(index, functions=150):
        return "".join(
            f"def g{index}_{j}(x: int) -> int:\n"
            f"    return x + {j}\n"
            for j in range(functions)) + (
                "def main() -> None:\n"
                f"    print(nope{index})\n")

    def _burst(self, tail, wait_id, opens=12, prefix=()):
        # A real client session with no shutdown queued
        # behind the burst: a queued shutdown defers the
        # excess itself, which would mask whether the
        # tail message earned priority.  Diagnostics are
        # counted in wire order before the tail answer.
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        for message in prefix:
            client.send(message)
        messages = []
        for i in range(opens):
            uri = pathlib.Path(
                self.tmp.name, f"t{i}.onx").as_uri()
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1,
                    "text": self._heavy(i)}}})
        messages.extend(tail)
        client.send_raw(b"".join(frame(m) for m in messages))
        response = client.wait_response(wait_id, timeout=30)
        diags = sum(
            1 for m in client.notifications
            if m["method"]
            == "textDocument/publishDiagnostics")
        _r, code, _e = client.shutdown_and_exit(timeout=5)
        self.assertEqual(code, 0)
        return diags, response

    def test_invalid_or_cancelled_priority_does_not_defer(self):
        # A valid hover behind 12 heavy opens defers past
        # the budget of 8 (control), but an invalid or
        # already-cancelled one answers without executing
        # and must not defer the diagnostics behind its
        # error answer: all 12 publish before it.
        hover = {"jsonrpc": "2.0", "id": 50,
                 "method": "textDocument/hover",
                 "params": {"textDocument":
                            {"uri": "untitled:x"},
                            "position": {"line": 0,
                                         "character": 0}}}
        diags, response = self._burst([hover], 50)
        self.assertEqual(diags, 8)
        self.assertIsNone(response["result"])
        variants = [
            ("id true", {**hover, "id": True}, None),
            ("id null", {**hover, "id": None}, None),
            ("params empty", {**hover, "params": {}}, 50),
            ("position negative", {
                **hover,
                "params": {"textDocument":
                           {"uri": "untitled:x"},
                           "position": {"line": -1,
                                        "character": 0}}},
             50),
            ("shutdown id true", {
                "jsonrpc": "2.0", "id": True,
                "method": "shutdown"}, None),
        ]
        for label, message, wait_id in variants:
            with self.subTest(label=label):
                diags, response = self._burst(
                    [message], wait_id)
                self.assertEqual(diags, 12)
                self.assertIn("error", response)
        # Cancelled in the queue behind it: same, and the
        # answer is the cancellation.
        diags, response = self._burst([
            hover,
            {"jsonrpc": "2.0", "method": "$/cancelRequest",
             "params": {"id": 50}}], 50)
        self.assertEqual(diags, 12)
        self.assertEqual(response["error"]["code"], -32800)
        # Cancelled before the burst queued: the hover
        # still earns no priority.
        diags, response = self._burst(
            [hover], 50,
            prefix=[{"jsonrpc": "2.0",
                     "method": "$/cancelRequest",
                     "params": {"id": 50}}])
        self.assertEqual(diags, 12)
        self.assertEqual(response["error"]["code"], -32800)

    def test_protocol_leniency_with_state_consequences(self):
        out = io.BytesIO()
        err = io.StringIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out, errstream=err)

        def send(message):
            server.handle(message)
            return SixthReviewBreaksTest.drain_frames(out)

        # Malformed initialize params refuse and leave the
        # server uninitialized for a retry, instead of
        # silently agreeing utf-16 with no root.
        for params in ("garbage", [],
                       {"capabilities": "x"},
                       {"capabilities": {"general": "x"}},
                       {"capabilities": {"general": {
                           "positionEncodings": "utf-8"}}}):
            messages = send({"jsonrpc": "2.0", "id": 1,
                             "method": "initialize",
                             "params": params})
            self.assertEqual(
                messages[0]["error"]["code"], -32602, params)
            self.assertEqual(server.state, "uninitialized")
        messages = send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        self.assertIn("result", messages[0])
        self.assertEqual(server.state, "running")
        # A client response is ignored, never answered
        # with a second response under its id.
        self.assertEqual(send({"jsonrpc": "2.0", "id": 7,
                               "result": None}), [])
        self.assertEqual(send({"jsonrpc": "2.0", "id": 8,
                               "error": {"code": -1,
                                         "message": "x"}}),
                         [])
        # A null request id does not execute.
        messages = send({
            "jsonrpc": "2.0", "id": None,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": "untitled:x"},
                       "position": {"line": 0,
                                    "character": 0}}})
        self.assertEqual(messages[0]["error"]["code"], -32600)
        self.assertIsNone(messages[0]["id"])
        # A malformed hover position is invalid params,
        # not a null result.
        for position in ({"line": True, "character": 0},
                         {"line": 0, "character": 1.5},
                         {"line": -1, "character": 0},
                         {"line": 0}):
            messages = send({
                "jsonrpc": "2.0", "id": 3,
                "method": "textDocument/hover",
                "params": {"textDocument":
                           {"uri": "untitled:x"},
                           "position": position}})
            self.assertEqual(
                messages[0]["error"]["code"], -32602,
                position)

    def test_frame_envelope_bound_declared(self):
        # The arithmetic: worst-case escaping is 6 frame
        # bytes per UTF-8 byte (a control character), so
        # the limit is 6x the document cap plus the
        # declared 1 MiB envelope -- no more.  Past it the
        # frame is discarded with a parse error naming
        # ONX-E7001 and both limits, no diagnostic is
        # published (the URI is inside the discarded
        # body), and the session continues.
        self.assertEqual(
            lsp_module.MAX_MESSAGE_BYTES,
            6 * lsp_module.MAX_DOCUMENT_BYTES + 1024 * 1024)
        uri = pathlib.Path(self.tmp.name, "big.onx").as_uri()
        frames = b"".join([
            frame({"jsonrpc": "2.0", "id": 1,
                   "method": "initialize",
                   "params": {"capabilities": {},
                              "rootUri": pathlib.Path(
                                  self.tmp.name).as_uri()}}),
            frame({"jsonrpc": "2.0",
                   "method": "textDocument/didOpen",
                   "params": {"textDocument": {
                       "uri": uri, "languageId": "onyx",
                       "version": 1,
                       "text": "# " + "x" * 5000 + "\n"}}}),
            frame({"jsonrpc": "2.0", "id": 9,
                   "method": "shutdown"}),
            frame({"jsonrpc": "2.0", "method": "exit"}),
        ])
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(frames), out,
            errstream=io.StringIO())
        with mock.patch.object(
                lsp_module, "MAX_MESSAGE_BYTES", 1000):
            self.assertEqual(server.serve(), 0)
        messages = SixthReviewBreaksTest.drain_frames(out)
        errors = [m for m in messages if "error" in m]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["error"]["code"], -32700)
        self.assertIn("ONX-E7001",
                      errors[0]["error"]["message"])
        self.assertIn("1000-byte limit",
                      errors[0]["error"]["message"])
        self.assertFalse(any(
            m.get("method")
            == "textDocument/publishDiagnostics"
            for m in messages), messages)
        self.assertTrue(any(
            m.get("id") == 9 and m.get("result") is None
            and "error" not in m for m in messages),
            messages)

    def test_prebuild_cancel_inside_fallback_inner_loops(self):
        # The fallback token scan's inner loops (a huge
        # lambda parameter list, a huge case pattern) poll
        # prebuild cancellation instead of running to
        # completion after shutdown arrived; the outer
        # loop's check jumps past the whole list.
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), io.BytesIO(),
            errstream=io.StringIO())
        server._prebuild_cancel_check = lambda: True
        lam = "x = lambda " + ", ".join(
            f"a{j}" for j in range(50000)) + ": 1\n"
        with self.assertRaises(
                lsp_module._PrebuildCancelled):
            server._fallback_bound(lam)
        case = ("def main() -> None:\n    match x:\n"
                "        case " + " | ".join(
                    f"v{j}" for j in range(50000))
                + ":\n            print(1)\n")
        with self.assertRaises(
                lsp_module._PrebuildCancelled):
            server._fallback_bound(case)
        # Without a prebuild in flight the same scans
        # complete and collect the bindings.
        server._prebuild_cancel_check = None
        self.assertIn("a49999", server._fallback_bound(lam))


class FourteenthReReviewBreaksTest(LspTestCase):
    """Permanent cases for cancellation targeting and
    effective supersession barriers: a late cancellation
    must not poison a legal id reuse's priority, a
    cancellation answers only the first queued request
    with its id, and only a barrier that will actually
    take effect bounds supersession."""

    _heavy = staticmethod(
        ThirteenthReReviewBreaksTest._heavy)

    def _burst_client(self, tail, opens=12):
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        messages = []
        for i in range(opens):
            uri = pathlib.Path(
                self.tmp.name, f"f{i}.onx").as_uri()
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1,
                    "text": self._heavy(i)}}})
        messages.extend(tail)
        client.send_raw(b"".join(frame(m) for m in messages))
        return client

    @staticmethod
    def _diag_count(client):
        return sum(
            1 for m in client.notifications
            if m["method"]
            == "textDocument/publishDiagnostics")

    def test_late_cancel_does_not_poison_reuse_priority(self):
        # Hover id 50 answers, so a later $/cancelRequest
        # for 50 is late for that finished request and the
        # id's reuse executes.  Pipelined behind a heavy
        # open that keeps the main thread busy while the
        # reader frames the burst, the reuse used to lose
        # its priority to the still-queued late cancel and
        # wait for all 12 burst analyses (13 diagnostics
        # with the busy open) instead of the segment
        # budget of 8.
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        hover = {"jsonrpc": "2.0", "id": 50,
                 "method": "textDocument/hover",
                 "params": {"textDocument":
                            {"uri": "untitled:x"},
                            "position": {"line": 0,
                                         "character": 0}}}
        client.send(hover)
        self.assertIsNone(
            client.wait_response(50)["result"])
        busy_uri = pathlib.Path(
            self.tmp.name, "busy.onx").as_uri()
        messages = [{
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": busy_uri, "languageId": "onyx",
                "version": 1,
                "text": self._heavy(99, 1500)}}},
            {"jsonrpc": "2.0",
             "method": "$/cancelRequest",
             "params": {"id": 50}}]
        for i in range(12):
            uri = pathlib.Path(
                self.tmp.name, f"t{i}.onx").as_uri()
            messages.append({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 1,
                    "text": self._heavy(i)}}})
        messages.append(hover)
        client.send_raw(b"".join(frame(m) for m in messages))
        response = client.wait_response(50, timeout=30)
        self.assertIsNone(response["result"])
        self.assertEqual(self._diag_count(client), 8)
        _r, code, _e = client.shutdown_and_exit(timeout=5)
        self.assertEqual(code, 0)

    def test_cancel_targets_first_queued_request_only(self):
        # A cancellation answers the first queued request
        # carrying its id: a hover queued behind an
        # unknown-method request with the same id, or
        # behind an earlier hover the cancellation does
        # target, executes with its priority intact (8 of
        # 12 diagnostics before it), instead of the
        # cancellation unmarking every queued item with
        # the id and the hover waiting for all 12.
        hover = {"jsonrpc": "2.0", "id": 50,
                 "method": "textDocument/hover",
                 "params": {"textDocument":
                            {"uri": "untitled:x"},
                            "position": {"line": 0,
                                         "character": 0}}}
        cancel = {"jsonrpc": "2.0",
                  "method": "$/cancelRequest",
                  "params": {"id": 50}}
        variants = [
            ("unknown first",
             [{"jsonrpc": "2.0", "id": 50,
               "method": "workspace/symbol",
               "params": {"query": "x"}}, hover, cancel]),
            ("hover first", [hover, hover, cancel]),
            ("cancel first", [cancel, hover, hover]),
        ]
        for label, tail in variants:
            with self.subTest(label=label):
                client = self._burst_client(tail)
                first = client.wait_response(50, timeout=30)
                self.assertEqual(
                    first["error"]["code"], -32800)
                second = client.wait_response(50, timeout=30)
                self.assertIsNone(second["result"])
                self.assertEqual(self._diag_count(client), 8)
                _r, code, _e = client.shutdown_and_exit(
                    timeout=5)
                self.assertEqual(code, 0)

    def test_ineffective_barrier_does_not_bound_supersession(
            self):
        # Version 2 is superseded by version 3 already
        # queued behind it, so its diagnostics must not
        # publish -- unless a barrier that actually takes
        # effect (a real close/reopen, a real shutdown)
        # sits between them.  A shutdown notification, an
        # exit request, a shutdown with an invalid id, a
        # rejected didOpen and a cancelled shutdown (queued
        # either side of its cancellation) take no effect
        # and used to bound supersession anyway, publishing
        # the stale version 2 diagnostics first.
        uri = pathlib.Path(self.tmp.name, "a.onx").as_uri()
        good = "def main() -> None:\n    print(1)\n"
        bad = "def main() -> None:\n    print(nope)\n"

        def open_(text, version):
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didOpen",
                    "params": {"textDocument": {
                        "uri": uri, "languageId": "onyx",
                        "version": version, "text": text}}}

        def change(text, version):
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didChange",
                    "params": {
                        "textDocument": {"uri": uri,
                                         "version": version},
                        "contentChanges": [{"text": text}]}}

        shutdown = {"jsonrpc": "2.0", "id": 60,
                    "method": "shutdown"}
        cancel60 = {"jsonrpc": "2.0",
                    "method": "$/cancelRequest",
                    "params": {"id": 60}}
        variants = [
            ("shutdown notification",
             [{"jsonrpc": "2.0", "method": "shutdown"}]),
            ("exit request",
             [{"jsonrpc": "2.0", "id": 60,
               "method": "exit"}]),
            ("shutdown invalid id",
             [{"jsonrpc": "2.0", "id": True,
               "method": "shutdown"}]),
            ("didOpen bad version", [open_("x", -5)]),
            ("didOpen bad text", [{
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": 9, "text": 42}}}]),
            ("cancelled shutdown", [shutdown, cancel60]),
            ("pre-cancelled shutdown", [cancel60, shutdown]),
        ]
        for label, barrier in variants:
            with self.subTest(label=label):
                client = LspClient(cwd=self.tmp.name)
                self.addCleanup(client.close)
                client.initialize(root=self.tmp.name)
                messages = [open_(good, 1), change(bad, 2)]
                messages.extend(barrier)
                messages.extend([
                    change(good, 3),
                    {"jsonrpc": "2.0", "id": 99,
                     "method": "shutdown"},
                    {"jsonrpc": "2.0", "method": "exit"}])
                client.send_raw(
                    b"".join(frame(m) for m in messages))
                client.wait_response(99, timeout=10)
                versions = [
                    m["params"].get("version")
                    for m in client.notifications
                    if m["method"]
                    == "textDocument/publishDiagnostics"]
                self.assertEqual(versions, [1, 3], label)
                client.close()
        # Controls: a real close/reopen and a real shutdown
        # still bound supersession, so version 2 publishes.
        client = LspClient(cwd=self.tmp.name)
        self.addCleanup(client.close)
        client.initialize(root=self.tmp.name)
        messages = [
            open_(good, 1), change(bad, 2),
            {"jsonrpc": "2.0",
             "method": "textDocument/didClose",
             "params": {"textDocument": {"uri": uri}}},
            open_(good, 1),
            {"jsonrpc": "2.0", "id": 99,
             "method": "shutdown"},
            {"jsonrpc": "2.0", "method": "exit"}]
        client.send_raw(b"".join(frame(m) for m in messages))
        client.wait_response(99, timeout=10)
        versions = [
            m["params"].get("version")
            for m in client.notifications
            if m["method"]
            == "textDocument/publishDiagnostics"]
        self.assertEqual(versions, [1, 2, None, 1])
        client.close()



class TwoSpellingDiagnosticsTest(LspTestCase):
    """Permanent cases for the 2027-01-01 adversarial
    review break: one file open under two URI spellings
    with different unsaved texts published each spelling's
    diagnostics on both URIs.  The existing winner cases
    pinned the importer and hover, never the diagnostics
    published on the two spellings themselves."""

    CLEAN = "print(1)\n"
    CLEAN2 = "print(2)\n"
    BAD_FAR = ("".join(f"print({i})\n" for i in range(99))
               + "print(nope_far)\n")
    BAD_FAR2 = ("".join(f"print({i})\n" for i in range(99))
                + "print(nope_farther)\n")

    def _server(self):
        out = io.BytesIO()
        server = lsp_module.LspServer(
            onyx_module, io.BytesIO(), out,
            errstream=io.StringIO())
        messages = []
        self._send(server, out, messages, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"capabilities": {},
                       "rootUri": pathlib.Path(
                           self.tmp.name).as_uri()}})
        return server, out, messages

    @staticmethod
    def _send(server, out, messages, message, **kwargs):
        server.handle(message, **kwargs)
        messages.extend(
            SixthReviewBreaksTest.drain_frames(out))

    @staticmethod
    def _open(uri, text, version=1):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "onyx",
                    "version": version, "text": text}}}

    @staticmethod
    def _change(uri, text, version):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri,
                                     "version": version},
                    "contentChanges": [{"text": text}]}}

    @staticmethod
    def _close(uri):
        return {"jsonrpc": "2.0",
                "method": "textDocument/didClose",
                "params": {"textDocument": {"uri": uri}}}

    @staticmethod
    def _publishes(messages, uri, start=0):
        return [m["params"] for m in messages[start:]
                if m.get("method")
                == "textDocument/publishDiagnostics"
                and m["params"]["uri"] == uri]

    def _latest(self, messages, uri):
        published = self._publishes(messages, uri)
        self.assertTrue(published, uri)
        return published[-1]

    def _assert_latest(self, messages, uri, version, codes):
        params = self._latest(messages, uri)
        self.assertEqual(params.get("version"), version, uri)
        self.assertEqual(
            [d["code"] for d in params["diagnostics"]],
            codes, uri)
        return params

    def _symlink_dir(self, target, link):
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")

    def _hardlink(self, source, name):
        path = os.path.join(self.tmp.name, name)
        try:
            os.link(source, path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        return path, pathlib.Path(path).as_uri()

    def _exercise_two_spellings(self, winner_uri, loser_uri,
                                winner_bad):
        # The reviewer's reproduction and its mirror, with
        # distinct versions so a stamp borrowed from the
        # other spelling cannot hide: one spelling is a
        # clean one-line document, the other breaks at
        # line 99.  Editing the loser, fixing the winner,
        # closing and reopening the loser, and closing the
        # winner (promoting the loser) must never move a
        # diagnostic across the spellings.
        server, out, messages = self._server()
        winner_text = self.BAD_FAR if winner_bad else self.CLEAN
        loser_text = self.CLEAN if winner_bad else self.BAD_FAR
        winner_codes = ["ONX-E2001"] if winner_bad else []
        loser_codes = [] if winner_bad else ["ONX-E2001"]
        self._send(server, out, messages,
                   self._open(winner_uri, winner_text, 7))
        self._send(server, out, messages,
                   self._open(loser_uri, loser_text, 3))
        params = self._assert_latest(
            messages, winner_uri, 7, winner_codes)
        if winner_bad:
            self.assertEqual(
                params["diagnostics"][0]["range"]["start"]
                ["line"], 99)
        params = self._assert_latest(
            messages, loser_uri, 3, loser_codes)
        if not winner_bad:
            self.assertEqual(
                params["diagnostics"][0]["range"]["start"]
                ["line"], 99)
        # No intermediate publish crossed either: every
        # winner publish is its own version's list, every
        # loser publish its own.
        for params in self._publishes(messages, winner_uri):
            self.assertEqual(params.get("version"), 7)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                winner_codes)
        for params in self._publishes(messages, loser_uri):
            self.assertEqual(params.get("version"), 3)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                loser_codes)
        # Editing the loser (breaking it, or moving its
        # far error) adds nothing to the winner and does
        # not restamp it.
        mark = len(messages)
        self._send(server, out, messages, self._change(
            loser_uri,
            self.BAD_FAR if winner_bad else self.BAD_FAR2, 4))
        params = self._assert_latest(
            messages, loser_uri, 4, ["ONX-E2001"])
        self.assertEqual(
            params["diagnostics"][0]["range"]["start"]
            ["line"], 99)
        self._assert_latest(
            messages, winner_uri, 7, winner_codes)
        for params in self._publishes(
                messages, winner_uri, start=mark):
            self.assertEqual(params.get("version"), 7)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                winner_codes)
        # Fixing the winner clears only the winner; the
        # loser's diagnostic stays on the loser under the
        # loser's version, neither cleared from the winner
        # (it was never the winner's) nor stranded there.
        mark = len(messages)
        self._send(server, out, messages, self._change(
            winner_uri, self.CLEAN2, 8))
        self._assert_latest(messages, winner_uri, 8, [])
        self._assert_latest(
            messages, loser_uri, 4, ["ONX-E2001"])
        for params in self._publishes(
                messages, loser_uri, start=mark):
            self.assertEqual(params.get("version"), 4)
            self.assertEqual(
                [d["code"] for d in params["diagnostics"]],
                ["ONX-E2001"])
        # Closing the loser clears only its URI; reopening
        # it broken publishes only there; closing the
        # winner clears only the winner and promotes the
        # loser's own diagnostic, still its own version.
        self._send(server, out, messages,
                   self._close(loser_uri))
        self._assert_latest(messages, loser_uri, None, [])
        self._assert_latest(messages, winner_uri, 8, [])
        self._send(server, out, messages,
                   self._open(loser_uri, self.BAD_FAR, 1))
        self._assert_latest(
            messages, loser_uri, 1, ["ONX-E2001"])
        self._assert_latest(messages, winner_uri, 8, [])
        self._send(server, out, messages,
                   self._close(winner_uri))
        self._assert_latest(messages, winner_uri, None, [])
        self._assert_latest(
            messages, loser_uri, 1, ["ONX-E2001"])
        self._send(server, out, messages,
                   self._close(loser_uri))
        self._assert_latest(messages, loser_uri, None, [])

    def test_symlink_spellings_diagnostics_stay_own(self):
        for label, winner_bad in (("winner_clean", False),
                                  ("winner_bad", True)):
            with self.subTest(label=label):
                real_dir = os.path.join(self.tmp.name, label)
                os.makedirs(real_dir)
                with open(os.path.join(real_dir, "dup.onx"),
                          "w", encoding="utf-8",
                          newline="") as f:
                    f.write(self.CLEAN)
                link_dir = os.path.join(
                    self.tmp.name, label + "_link")
                self._symlink_dir(real_dir, link_dir)
                winner_uri = pathlib.Path(
                    os.path.join(real_dir, "dup.onx")).as_uri()
                loser_uri = pathlib.Path(
                    os.path.join(link_dir, "dup.onx")).as_uri()
                self._exercise_two_spellings(
                    winner_uri, loser_uri, winner_bad)
                # The link spelling opened first is the
                # winner instead: diagnostics still stay
                # with the text each URI holds.
                self._exercise_two_spellings(
                    loser_uri, winner_uri, not winner_bad)

    def test_hardlink_spellings_diagnostics_stay_own(self):
        for label, winner_bad in (("winner_clean", False),
                                  ("winner_bad", True)):
            with self.subTest(label=label):
                helper_path, winner_uri = self.write(
                    f"{label}.onx", self.CLEAN)
                _alias_path, loser_uri = self._hardlink(
                    helper_path, f"{label}_alias.onx")
                self._exercise_two_spellings(
                    winner_uri, loser_uri, winner_bad)
                self._exercise_two_spellings(
                    loser_uri, winner_uri, not winner_bad)

    def test_identical_texts_full_set_then_diverge(self):
        # Identical texts keep the full distinct set on
        # both spellings -- including a contract broken
        # only through the importer -- each under its own
        # version.  An interface-preserving winner edit
        # that diverges the texts drops the importer's
        # broken-contract copy from the loser (the importer
        # checks the winner) while keeping it on the
        # winner through the reuse prune, and the loser
        # keeps only its own entry diagnostic.
        server, out, messages = self._server()
        helper = ("def inc(n: int) -> int:\n"
                  "    requires n >= 0\n"
                  "    ensures result > 0\n"
                  "    return n + 1\n")
        helper_path, helper_uri = self.write(
            "helper.onx", helper)
        _alias_path, alias_uri = self._hardlink(
            helper_path, "alias.onx")
        main = ("import helper\n"
                "def main() -> int:\n"
                "    return helper.inc(-1)\n")
        _mp, main_uri = self.write("main.onx", main)
        self._send(server, out, messages,
                   self._open(helper_uri, helper, 7))
        self._send(server, out, messages,
                   self._open(alias_uri, helper, 3))
        self._send(server, out, messages,
                   self._open(main_uri, main, 1))
        for uri, version in ((helper_uri, 7), (alias_uri, 3)):
            self._assert_latest(
                messages, uri, version,
                ["ONX-E3002", "ONX-W8002"])
        self._assert_latest(messages, main_uri, 1, [])
        self._send(server, out, messages, self._change(
            helper_uri, helper + "# winner\n", 8))
        self._assert_latest(
            messages, helper_uri, 8,
            ["ONX-E3002", "ONX-W8002"])
        self._assert_latest(
            messages, alias_uri, 3, ["ONX-W8002"])
        self._assert_latest(messages, main_uri, 1, [])
        self._send(server, out, messages, self._change(
            alias_uri, helper + "# loser\n", 4))
        self._assert_latest(
            messages, alias_uri, 4, ["ONX-W8002"])
        self._assert_latest(
            messages, helper_uri, 8,
            ["ONX-E3002", "ONX-W8002"])
        # Fixing the importer clears the broken contract
        # from the winner; both spellings keep their own
        # unproven-ensures warning.
        self._send(server, out, messages, self._change(
            main_uri, main.replace("inc(-1)", "inc(1)"), 2))
        self._assert_latest(
            messages, helper_uri, 8, ["ONX-W8002"])
        self._assert_latest(
            messages, alias_uri, 4, ["ONX-W8002"])

    def test_loser_self_import_module_diags_stay_winner(self):
        # A loser entry importing its own file checks the
        # winner's text as the module: the module's
        # diagnostic belongs on the winner URI and the
        # entry's on the loser, although both spellings
        # share one path key and the module candidate is
        # spelled exactly like the entry.
        server, out, messages = self._server()
        real_dir = os.path.join(self.tmp.name, "real")
        os.makedirs(real_dir)
        winner = ("def inc(n: int) -> int:\n"
                  "    return n + nope_winner\n")
        with open(os.path.join(real_dir, "dup.onx"), "w",
                  encoding="utf-8", newline="") as f:
            f.write(winner)
        link_dir = os.path.join(self.tmp.name, "link")
        self._symlink_dir(real_dir, link_dir)
        winner_uri = pathlib.Path(
            os.path.join(real_dir, "dup.onx")).as_uri()
        loser_uri = pathlib.Path(
            os.path.join(link_dir, "dup.onx")).as_uri()
        loser = ("import dup\n"
                 "print(nope_loser)\n"
                 "print(dup.inc(1))\n")
        self._send(server, out, messages,
                   self._open(winner_uri, winner, 7))
        self._send(server, out, messages,
                   self._open(loser_uri, loser, 3))
        params = self._assert_latest(
            messages, winner_uri, 7, ["ONX-E2001"])
        self.assertEqual(
            [d["data"]["name"]
             for d in params["diagnostics"]], ["nope_winner"])
        params = self._assert_latest(
            messages, loser_uri, 3, ["ONX-E2001"])
        self.assertEqual(
            [d["data"]["name"]
             for d in params["diagnostics"]], ["nope_loser"])
        self._send(server, out, messages, self._change(
            loser_uri, loser.replace("nope_loser", "1"), 4))
        self._assert_latest(messages, loser_uri, 4, [])
        self._assert_latest(
            messages, winner_uri, 7, ["ONX-E2001"])
        self._send(server, out, messages, self._change(
            winner_uri, winner.replace("nope_winner", "1"), 8))
        self._assert_latest(messages, winner_uri, 8, [])
        self._assert_latest(messages, loser_uri, 4, [])

    def test_deferred_divergence_publishes_own_only(self):
        # Identical broken texts, then one spelling is
        # fixed behind a priority request and drains
        # first while the other spelling's re-check is
        # still pending: the drained spelling publishes
        # clean under its new version without waiting for
        # (or being blocked by) the pending spelling's
        # stale cross contribution, and the pending
        # spelling's diagnostic stays published under its
        # own version until it drains.  Both directions.
        bad = "print(nope_same)\n"
        for label, fix_winner in (("fix_loser", False),
                                  ("fix_winner", True)):
            with self.subTest(label=label):
                real_dir = os.path.join(self.tmp.name, label)
                os.makedirs(real_dir)
                with open(os.path.join(real_dir, "dup.onx"),
                          "w", encoding="utf-8",
                          newline="") as f:
                    f.write(bad)
                link_dir = os.path.join(
                    self.tmp.name, label + "_link")
                self._symlink_dir(real_dir, link_dir)
                winner_uri = pathlib.Path(
                    os.path.join(real_dir, "dup.onx")).as_uri()
                loser_uri = pathlib.Path(
                    os.path.join(link_dir, "dup.onx")).as_uri()
                server, out, messages = self._server()
                self._send(server, out, messages,
                           self._open(winner_uri, bad, 7))
                self._send(server, out, messages,
                           self._open(loser_uri, bad, 3))
                self._assert_latest(
                    messages, winner_uri, 7, ["ONX-E2001"])
                self._assert_latest(
                    messages, loser_uri, 3, ["ONX-E2001"])
                fixed_uri, fixed_version = (
                    (winner_uri, 8) if fix_winner
                    else (loser_uri, 4))
                other_uri, other_version = (
                    (loser_uri, 3) if fix_winner
                    else (winner_uri, 7))
                self._send(
                    server, out, messages,
                    self._change(fixed_uri, self.CLEAN,
                                 fixed_version),
                    defer_analysis=True)
                self.assertIn(fixed_uri,
                              server._pending_analyses)
                del server._pending_analyses[fixed_uri]
                server._analyze_documents(
                    [fixed_uri], changed_uri=fixed_uri,
                    defer_dependents=True)
                messages.extend(
                    SixthReviewBreaksTest.drain_frames(out))
                self._assert_latest(
                    messages, fixed_uri, fixed_version, [])
                self._assert_latest(
                    messages, other_uri, other_version,
                    ["ONX-E2001"])
                self.assertIn(other_uri,
                              server._pending_analyses)
                del server._pending_analyses[other_uri]
                server._analyze_documents(
                    [other_uri], changed_uri=other_uri,
                    defer_dependents=True)
                messages.extend(
                    SixthReviewBreaksTest.drain_frames(out))
                self._assert_latest(
                    messages, other_uri, other_version,
                    ["ONX-E2001"])
                self._assert_latest(
                    messages, fixed_uri, fixed_version, [])


    def test_cap_notice_stays_on_own_spelling(self):
        # The 50-diagnostic cap and its single ONX-W8003
        # belong to the spelling whose text produced the
        # errors: a clean winner gets no truncation notice
        # from the loser's sixty errors, and vice versa.
        server, out, messages = self._server()
        many = "".join(f"print(undefined_{i})\n"
                       for i in range(60))
        helper_path, winner_uri = self.write(
            "cap.onx", self.CLEAN)
        _alias_path, loser_uri = self._hardlink(
            helper_path, "cap_alias.onx")
        self._send(server, out, messages,
                   self._open(winner_uri, self.CLEAN, 7))
        self._send(server, out, messages,
                   self._open(loser_uri, many, 3))
        params = self._latest(messages, loser_uri)
        self.assertEqual(params.get("version"), 3)
        self.assertEqual(len(params["diagnostics"]), 50)
        self.assertEqual(params["diagnostics"][-1]["code"],
                         "ONX-W8003")
        self._assert_latest(messages, winner_uri, 7, [])
        self._send(server, out, messages,
                   self._change(loser_uri, self.CLEAN, 4))
        self._send(server, out, messages,
                   self._change(winner_uri, many, 8))
        params = self._latest(messages, winner_uri)
        self.assertEqual(params.get("version"), 8)
        self.assertEqual(len(params["diagnostics"]), 50)
        self.assertEqual(params["diagnostics"][-1]["code"],
                         "ONX-W8003")
        self._assert_latest(messages, loser_uri, 4, [])

    def test_save_text_and_duplicate_reopen_stay_own(self):
        # A didSave carrying different text (no version
        # move) and a strictly-newer duplicate didOpen
        # diverge the spellings through doors other than
        # didChange: each still publishes only its own
        # text's diagnostics under its own version.
        server, out, messages = self._server()
        bad = "print(nope_same)\n"
        helper_path, winner_uri = self.write(
            "save.onx", bad)
        _alias_path, loser_uri = self._hardlink(
            helper_path, "save_alias.onx")
        self._send(server, out, messages,
                   self._open(winner_uri, bad, 7))
        self._send(server, out, messages,
                   self._open(loser_uri, bad, 3))
        self._assert_latest(
            messages, winner_uri, 7, ["ONX-E2001"])
        self._assert_latest(
            messages, loser_uri, 3, ["ONX-E2001"])

        def save(uri, text):
            return {"jsonrpc": "2.0",
                    "method": "textDocument/didSave",
                    "params": {"textDocument": {"uri": uri},
                               "text": text}}

        self._send(server, out, messages,
                   save(loser_uri, self.CLEAN))
        self._assert_latest(messages, loser_uri, 3, [])
        self._assert_latest(
            messages, winner_uri, 7, ["ONX-E2001"])
        self._send(server, out, messages,
                   save(winner_uri, self.CLEAN2))
        self._assert_latest(messages, winner_uri, 7, [])
        self._assert_latest(messages, loser_uri, 3, [])
        self._send(server, out, messages,
                   self._open(loser_uri, bad, 4))
        self._assert_latest(
            messages, loser_uri, 4, ["ONX-E2001"])
        self._assert_latest(messages, winner_uri, 7, [])
        self._send(server, out, messages,
                   self._open(winner_uri, bad, 8))
        self._assert_latest(
            messages, winner_uri, 8, ["ONX-E2001"])
        self._assert_latest(
            messages, loser_uri, 4, ["ONX-E2001"])
        self._send(server, out, messages,
                   self._close(winner_uri))
        self._assert_latest(messages, winner_uri, None, [])
        self._assert_latest(
            messages, loser_uri, 4, ["ONX-E2001"])


class CliTest(unittest.TestCase):
    def run_onx(self, argv):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py")] + argv,
            cwd=ROOT, capture_output=True, text=True, timeout=30)

    def test_lsp_help_and_version(self):
        proc = self.run_onx(["lsp", "--help"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("onx lsp", proc.stdout)
        self.assertIn("hover", proc.stdout)
        proc = self.run_onx(["lsp", "--version"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("onx (ONYX)", proc.stdout)

    def test_lsp_usage_errors(self):
        for argv in (["lsp", "extra.onx"], ["lsp", "--quiet"],
                     ["lsp", "--fast"], ["lsp", "--help", "x"],
                     ["--format", "text", "lsp"]):
            proc = self.run_onx(argv)
            self.assertEqual(proc.returncode, 2, argv)
        proc = self.run_onx(["--format", "json", "lsp"])
        self.assertEqual(proc.returncode, 2)
        envelope = json.loads(proc.stdout)
        self.assertEqual(envelope["command"], "lsp")
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["diagnostics"][0]["code"],
                         "ONX-E7101")


if __name__ == "__main__":
    unittest.main()
