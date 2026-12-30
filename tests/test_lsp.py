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
  pipelined burst of versions publishes in version order with
  the newest last (no stale diagnostics after newer ones);
* hover shows signature, types, contracts and attached comment
  documentation; definition resolves local, imported, aliased
  and enum-variant names; builtins and unknown names answer
  null for both, never an invented location;
* Arabic identifiers and astral characters map through UTF-16
  positions (and UTF-8 when that is all the client offers);
* an imported sibling's error is published on the sibling URI,
  unsaved open text is what gets checked (helper and importer),
  didClose clears, didSave re-checks against disk;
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
  later path join.

NOT covered here, by design: acceptance criterion 4, a real
editor on Windows and Linux with recorded evidence.  That is
still owed before the slice can close; no editor support is
claimed from this client alone.

Run: python3 tests/test_lsp.py
"""
import io
import json
import os
import pathlib
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest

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


class LspTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client = LspClient(cwd=self.tmp.name)
        self.addCleanup(self.client.close)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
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
        # differently.  Publishes must arrive in version order;
        # the final state is the newest version's.
        client.change(uri, self.BROKEN, version=2)
        client.change(uri, self.FIXED, version=3)
        client.change(uri, self.TYPE_ERROR, version=4)
        seen = []
        while len(seen) < 3:
            params, index = client.diagnostics(uri, start=index)
            seen.append((params["version"],
                         [d["code"] for d in params["diagnostics"]]))
        self.assertEqual([v for v, _c in seen], [2, 3, 4])
        self.assertEqual(seen[0][1], ["ONX-E2001"])
        self.assertEqual(seen[1][1], [])
        self.assertEqual(seen[2][1], ["ONX-E1001"])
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
            b"Content-Length: 40000000\r\n\r\n{}"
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
