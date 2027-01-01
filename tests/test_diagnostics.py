#!/usr/bin/env python3
"""Milestone 5 slice 5.0: structured diagnostics (JSON).

Run: python3 tests/test_diagnostics.py

Golden corpus: tests/golden_diagnostics/<CODE>.onx + <CODE>.json,
one per registered code -- the count test fails if the registry
and the corpus drift apart in either direction.  Expected JSON is
literal except tool.version.
"""
import ast
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = os.path.join(ROOT, "tests", "golden_diagnostics")
sys.path.insert(0, ROOT)
import diagnostics  # noqa: E402
import onyx  # noqa: E402


def run_golden(code, tmp):
    """Run one golden case in tmp; return (rc, envelope, stderr)."""
    src_name = code + ".onx"
    with open(os.path.join(GOLDEN, src_name), encoding="utf-8") as f:
        source = f.read()
    env = dict(os.environ)
    argv = [sys.executable, os.path.join(ROOT, "onyx.py")]
    if code == "ONX-E5002":
        with open(os.path.join(tmp, "main.onx"), "w",
                  encoding="utf-8", newline="") as f:
            f.write(source)
        with open(os.path.join(tmp, "helper.onx"), "w",
                  encoding="utf-8", newline="") as f:
            f.write("import main\n\ndef value() -> int:\n"
                    "    return 1\n")
        argv += ["emit-rust", "--format", "json", "main.onx"]
    elif code in ("ONX-E9001", "ONX-E7002"):
        with open(os.path.join(tmp, src_name), "w",
                  encoding="utf-8", newline="") as f:
            f.write(source)
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        env["HOME"] = home
        # expanduser on Windows reads USERPROFILE, not
        # HOME: without this the real ~/.cargo/bin/rustc
        # is found and E7002 never fires (run 68).
        env["USERPROFILE"] = home
        if code == "ONX-E9001":
            bindir = os.path.join(home, ".cargo", "bin")
            os.makedirs(bindir)
            fake = os.path.join(bindir, "rustc")
            with open(fake, "w", encoding="utf-8", newline="") as f:
                f.write("#!/bin/sh\necho 'fake rustc failure' >&2\n"
                        "exit 1\n")
            os.chmod(fake, 0o755)
        else:
            env["PATH"] = os.path.join(tmp, "no-such-bin")
        argv += ["build", "--format", "json", src_name, "-o", "prog"]
    elif code in ("ONX-E7401", "ONX-E7402", "ONX-E7403",
                  "ONX-E7404"):
        # Package diagnostics (5.4 preparation) need a project:
        # app depends on a local greeter whose entry module is
        # the golden source.  E7401: verify with no lock.
        # E7402: lock+install, then tamper one installed byte.
        # E7403: pin a version the package is not.  E7404: a
        # network source, refused and never fetched.
        def write(path, text):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        write(os.path.join(tmp, "greeter", "onx.toml"),
              '[package]\nname = "greeter"\n'
              'version = "1.0.0"\nedition = 1\n')
        write(os.path.join(tmp, "greeter", "greeter.onx"), source)
        dep = ('greeter = { version = "1.0.0", '
               'path = "../greeter" }')
        if code == "ONX-E7403":
            dep = ('greeter = { version = "9.9.9", '
                   'path = "../greeter" }')
        elif code == "ONX-E7404":
            dep = ('greeter = { version = "1.0.0", '
                   'url = "https://example.invalid/greeter" }')
        write(os.path.join(tmp, "app", "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              'edition = 1\n[dependencies]\n' + dep + "\n")
        write(os.path.join(tmp, "app", "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet())\n")
        if code == "ONX-E7402":
            for sub in ("lock", "install"):
                setup = subprocess.run(
                    argv + ["pkg", sub, "app"], cwd=tmp, env=env,
                    capture_output=True, text=True, timeout=120)
                assert setup.returncode == 0, setup.stderr
            with open(os.path.join(
                    tmp, "app", ".onx", "packages", "greeter",
                    "greeter.onx"), "ab") as f:
                f.write(b" ")
            argv += ["pkg", "verify", "--format", "json", "app"]
        elif code == "ONX-E7401":
            argv += ["pkg", "verify", "--format", "json", "app"]
        else:
            argv += ["pkg", "lock", "--format", "json", "app"]
    elif code == "ONX-E7001":
        argv += ["emit-rust", "--format", "json", "missing.onx"]
    elif code == "ONX-E7101":
        argv += ["build", "--format", "json"]
    else:
        with open(os.path.join(tmp, src_name), "w",
                  encoding="utf-8", newline="") as f:
            f.write(source)
        if code == "ONX-W8003":
            # Truncation only exists in `onx check` multi-error
            # collection (5.1 preparation): 51 independent
            # errors, 49 shown plus W8003 last (50 total),
            # 2 dropped.
            argv += ["check", "--format", "json", src_name]
        elif code == "ONX-E7501":
            # Not-formatted only exists in `onx fmt --check`
            # (5.2 preparation).
            argv += ["fmt", "--check", "--format", "json", src_name]
        elif code == "ONX-E7201":
            argv += ["test", "--format", "json", src_name]
        elif code == "ONX-E7301":
            argv += ["run", "--format", "json", src_name]
        elif code in ("ONX-W8001", "ONX-W8002"):
            argv += ["build", "--format", "json", src_name,
                      "-o", "prog"]
        else:
            argv += ["emit-rust", "--format", "json", src_name]
    proc = subprocess.run(argv, cwd=tmp, env=env,
                          capture_output=True, text=True, timeout=120)
    envelope = json.loads(proc.stdout)
    envelope["tool"]["version"] = "<version>"
    return proc.returncode, envelope, proc.stderr


class RegistryTest(unittest.TestCase):
    def test_registry_shape(self):
        codes = list(diagnostics.REGISTRY)
        self.assertEqual(len(codes), len(set(codes)))
        for code, entry in diagnostics.REGISTRY.items():
            self.assertRegex(code, r"^ONX-[EW]\d{4}$")
            self.assertIn(entry["severity"],
                          ("error", "warning", "note"))
            self.assertIn(entry["category"],
                          ("syntax", "name", "type", "contract",
                           "result", "import", "ui", "package",
                           "format", "io", "toolchain", "cli",
                           "test", "runtime", "internal"))
            self.assertIn(entry["status"], ("active", "retired"))
            if entry["status"] == "retired":
                # A retired code names its replacement and is
                # never emitted again.
                self.assertIn(entry["replacement"],
                              diagnostics.REGISTRY, code)
                self.assertEqual(
                    diagnostics.REGISTRY[entry["replacement"]]
                    ["status"], "active", code)
            # Only ONX-E9001 is internal: user/environment errors
            # (missing file, CLI, tests, program exit, missing
            # rustc) carry their own E7xxx codes/categories.
            if entry["category"] == "internal":
                self.assertEqual(code, "ONX-E9001")
            self.assertTrue(entry["message"]["en"].strip(), code)
            self.assertTrue(entry["message"]["ar"].strip(), code)
            self.assertTrue(entry["fix"]["en"].strip(), code)
            self.assertTrue(entry["fix"]["ar"].strip(), code)
            self.assertEqual(entry["docs_anchor"], f"errors/{code}")
            self.assertIn("detail", entry["data_keys"], code)

    def test_golden_count_equals_registry_count(self):
        # One golden per active code; retired codes have none.
        active = sorted(c for c, e in diagnostics.REGISTRY.items()
                        if e["status"] == "active")
        sources = sorted(f[:-4] for f in os.listdir(GOLDEN)
                         if f.endswith(".onx"))
        expected = sorted(f[:-5] for f in os.listdir(GOLDEN)
                          if f.endswith(".json"))
        self.assertEqual(sources, active)
        self.assertEqual(expected, active)
        self.assertEqual(len(sources), len(active))

    def test_classifier_covers_all_message_templates(self):
        # Every literal error-message template in the compiler
        # classifies to a real family; only genuine internal/io/
        # cli/test/program-exit families may land on E7xxx/E9001.
        # Indirect channels count too: ui _err, frontend err_at/bad,
        # verifier BrokenContract, and the message lists handed to
        # _gen_str_operands (whose "can only add a string..." once
        # fell through to ONX-E9001 because no err(...) literal
        # carried it).  A template with an explicit code= is a
        # deliberate classification, checked only for E9001.
        positions = {  # callee -> (message arg index, hint)
            "err": (1, None), "_ui_error": (0, "ui"),
            "_err": (2, "ui"), "OnyxError": (0, None),
            "_syntax": (0, "syntax"), "error": (0, "syntax"),
            "err_at": (1, "syntax"), "bad": (0, "syntax"),
            "_report_error": (0, None),
            "make_diagnostic": (0, None),
            "BrokenContract": (0, "contract"),
            "_gen_str_operands": (2, None),
        }
        genuine_env = {
            "ONX-E9001": "rustc",
            "ONX-E7002": "rustc not found",
            "ONX-E7001": "output path|could not write|"
                         "not a regular file|file not found",
            "ONX-E7101": "usage|only valid with|"
                         "needs an output path|is not valid here",
            "ONX-E7201": "embedded tests",
            "ONX-E7301": "program exited with",
        }
        import re
        templates = set()
        for fn in ("onyx.py", "frontend.py", "verifier.py"):
            with open(os.path.join(ROOT, fn), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            # Name -> assigned template, resolved only inside
            # _gen_str_operands message lists (receiver_msg).
            assigned = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and \
                        len(node.targets) == 1 and \
                        isinstance(node.targets[0], ast.Name):
                    assigned.setdefault(node.targets[0].id,
                                        []).append(node.value)

            def expand(expr, resolve_names=False, depth=0):
                if depth > 6:
                    return
                if isinstance(expr, ast.Constant) and \
                        isinstance(expr.value, str):
                    yield expr.value
                elif isinstance(expr, ast.JoinedStr):
                    yield "".join(
                        str(v.value) if isinstance(v, ast.Constant)
                        else "X" for v in expr.values)
                elif isinstance(expr, ast.BinOp) and \
                        isinstance(expr.op, ast.Add):
                    if isinstance(expr.left, (ast.List, ast.Tuple)) \
                            or isinstance(expr.right,
                                          (ast.List, ast.Tuple)):
                        yield from expand(expr.left, resolve_names,
                                          depth + 1)
                        yield from expand(expr.right, resolve_names,
                                          depth + 1)
                    else:
                        for left in expand(expr.left, resolve_names,
                                           depth + 1):
                            for right in expand(expr.right,
                                                resolve_names,
                                                depth + 1):
                                yield left + right
                elif isinstance(expr, ast.IfExp):
                    yield from expand(expr.body, resolve_names,
                                      depth + 1)
                    yield from expand(expr.orelse, resolve_names,
                                      depth + 1)
                elif isinstance(expr, (ast.List, ast.Tuple)):
                    for elt in expr.elts:
                        yield from expand(elt, resolve_names,
                                          depth + 1)
                elif isinstance(expr, ast.BinOp) and \
                        isinstance(expr.op, ast.Mult):
                    yield from expand(expr.left, resolve_names,
                                      depth + 1)
                elif isinstance(expr, ast.Call) and \
                        getattr(expr.func, "attr", None) == "format":
                    yield from expand(expr.func.value, resolve_names,
                                      depth + 1)
                elif resolve_names and isinstance(expr, ast.Name):
                    for value in assigned.get(expr.id, []):
                        yield from expand(value, resolve_names,
                                          depth + 1)

            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "id", None) or \
                    getattr(node.func, "attr", None)
                if name not in positions:
                    continue
                pos, hint = positions[name]
                keywords = {k.arg: k.value for k in node.keywords
                            if k.arg}
                explicit = keywords.get("code")
                if isinstance(explicit, ast.Constant):
                    if explicit.value == "ONX-E9001" and node.args:
                        for text in expand(node.args[0]):
                            # Only a genuine compiler defect may
                            # carry E9001, named as one.
                            self.assertTrue(
                                "rustc" in text
                                or "internal compiler error" in text,
                                text)
                    continue
                if isinstance(keywords.get("hint"), ast.Constant):
                    hint = keywords["hint"].value
                if name == "bad" and not node.args:
                    arg = ast.Constant(value="invalid number")
                elif name == "_report_error" and \
                        "message" in keywords:
                    arg = keywords["message"]
                elif len(node.args) > pos:
                    arg = node.args[pos]
                else:
                    continue
                for text in expand(
                        arg,
                        resolve_names=name == "_gen_str_operands"):
                    if name == "_report_error" and \
                            text.startswith("error: "):
                        text = text[len("error: "):]
                    templates.add((text, hint, name))
        self.assertGreater(len(templates), 400)
        # The indirect string-operand messages are really reached.
        texts = {text for text, _hint, _name in templates}
        self.assertIn("can only add a string to a string", texts)
        self.assertIn("split(sep) needs a string separator", texts)
        self.assertTrue(any(t.endswith("needs a string, got {t}")
                            for t in texts))
        self.assertTrue(any(t.endswith("(...) needs a string")
                            for t in texts))
        for text, hint, name in templates:
            # err() diverts to _ui_error only on an explicit
            # hint="ui" (extracted above), never by scanning
            # the message text for "ui block"/"ui code".
            code = diagnostics.classify(text, hint=hint)
            if code in genuine_env:
                self.assertRegex(text, genuine_env[code],
                                 f"{code}: {text}")

    def test_classifier_families(self):
        cases = {
            "syntax error: expected ':'": "ONX-E0001",
            "unterminated string literal": "ONX-E0002",
            "type mismatch: expected int, got str": "ONX-E1001",
            "undefined variable \"x\"": "ONX-E2001",
            "contract broken: ensures result > x": "ONX-E3001",
            "the result assigned to \"r\" is never handled":
                "ONX-E4001",
            "cannot find module \"nope\"": "ONX-E5001",
            # Resolve-only-held refusal: an import refusal
            # (E5004, like ambiguous/undeclared beside it),
            # never an internal error.
            'import "evil" resolves to a local file that is '
            "not in the held package bytes being checked":
                "ONX-E5004",
            "unknown ui element \"banana\"": "ONX-E6002",
            # Corrupted identity map in source overrides: the
            # same API type error (E1001) as a protocol
            # failure, never an internal error.
            'source overrides for module "helper" carry '
            "identity texts that are not a dict (list); "
            "refusing to fall back to the file on disk":
                "ONX-E1001",
            "rustc rejected the generated code": "ONX-E9001",
            # String-operand type errors (once ONX-E9001): the
            # messages reach err() only via _gen_str_operands.
            "can only add a string to a string": "ONX-E1006",
            "split(sep) needs a string separator": "ONX-E1006",
            "upper() needs a string, got int": "ONX-E1006",
            "starts_with(...) needs a string": "ONX-E1006",
            # print/f-string/str() of a non-result value is a
            # type error; E4004 is only for an actual result.
            "print cannot print a list[int]; use its length":
                "ONX-E1006",
            "cannot put a dict[str, int] in an f-string; "
            "use its length": "ONX-E1006",
            "print cannot print a Task; use one of its fields":
                "ONX-E1006",
            "cannot convert list[int] to str; use its length":
                "ONX-E1006",
            "print cannot print a result[int]; match it":
                "ONX-E4004",
            "cannot put a result[int] in an f-string; match it":
                "ONX-E4004",
            "cannot convert result[int] to str; match it":
                "ONX-E4004",
        }
        for message, code in cases.items():
            self.assertEqual(diagnostics.classify(message), code,
                             message)


class GoldenTest(unittest.TestCase):
    def test_every_golden(self):
        for code in sorted(c for c, e in
                           diagnostics.REGISTRY.items()
                           if e["status"] == "active"):
            if code == "ONX-E9001" and sys.platform == "win32":
                # The fake rustc is a POSIX sh script named
                # rustc (no .exe): Windows cannot execute it,
                # so this subtest cannot set up its failure
                # there.  Every other golden still runs.
                with self.subTest(code=code):
                    self.skipTest(
                        "fake rustc is a POSIX sh script; "
                        "Windows cannot execute it as rustc")
                continue
            with self.subTest(code=code), \
                    tempfile.TemporaryDirectory() as tmp:
                rc, envelope, _stderr = run_golden(code, tmp)
                with open(os.path.join(GOLDEN, code + ".json"),
                          encoding="utf-8") as f:
                    expected = json.load(f)
                self.assertEqual(envelope, expected)
                codes = [d["code"] for d in envelope["diagnostics"]]
                if code == "ONX-W8003":
                    # Truncation (5.1 check preparation): 50
                    # diagnostics in total, W8003 last; it is
                    # the one golden that is not a lone
                    # diagnostic.
                    self.assertEqual(codes[-1], code)
                    self.assertEqual(codes[:-1],
                                     ["ONX-E1001"] * 49)
                    diag = envelope["diagnostics"][-1]
                    self.assertEqual(diag["data"]["shown"], 49)
                    self.assertEqual(diag["data"]["dropped"], 2)
                    # 51 real errors: shown counts in
                    # summary, the real total beside them.
                    self.assertEqual(
                        envelope["summary"],
                        {"errors": 49, "warnings": 1,
                         "notes": 0, "truncated": True,
                         "at_least": False,
                         "total": {"errors": 51,
                                   "warnings": 0,
                                   "notes": 0}})
                    self.assertEqual(rc, 1)
                    self.assertFalse(envelope["ok"])
                    continue
                self.assertEqual(codes, [code])
                diag = envelope["diagnostics"][0]
                self.assertTrue(diag["message"]["en"].strip())
                self.assertTrue(diag["message"]["ar"].strip())
                self.assertTrue(diag["fix"]["title"]["en"].strip())
                self.assertTrue(diag["fix"]["title"]["ar"].strip())
                self.assertLessEqual(
                    set(diag["data"]),
                    set(diagnostics.REGISTRY[code]["data_keys"]))
                if diag["severity"] == "warning":
                    self.assertEqual(rc, 0)
                    self.assertTrue(envelope["ok"])
                else:
                    self.assertNotEqual(rc, 0)
                    self.assertFalse(envelope["ok"])

    def test_machine_applicable_fixes_actually_fix(self):
        checked = 0
        for code in sorted(c for c, e in
                           diagnostics.REGISTRY.items()
                           if e["status"] == "active"):
            with open(os.path.join(GOLDEN, code + ".json"),
                      encoding="utf-8") as f:
                expected = json.load(f)
            diag = expected["diagnostics"][0]
            if diag["fix"]["kind"] != "machine_applicable":
                continue
            checked += 1
            with self.subTest(code=code), \
                    tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(GOLDEN, code + ".onx"),
                          encoding="utf-8") as f:
                    source = f.read()
                fixed = apply_edits(source, diag)
                name = code + ".onx"
                with open(os.path.join(tmp, name), "w",
                          encoding="utf-8") as f:
                    f.write(fixed)
                proc = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "onyx.py"),
                     "emit-rust", "--format", "json", name],
                    cwd=tmp, capture_output=True, text=True,
                    timeout=120)
                envelope = json.loads(proc.stdout)
                new_codes = [d["code"]
                             for d in envelope["diagnostics"]]
                self.assertNotIn(code, new_codes)
                self.assertEqual(
                    [c for c in new_codes
                     if diagnostics.REGISTRY[c]["severity"]
                     == "error"], [])
        # The proven machine-fix families: unterminated string,
        # int-to-float literal, alias copy, read-only mut,
        # duplicate import.  Fewer means a fix silently downgraded.
        self.assertGreaterEqual(checked, 5)

    def test_more_machine_fixes(self):
        cases = [
            "if True\n    print(1)\n",          # missing colon
            "print((1 + 2)\n",                  # unclosed bracket
        ]
        for source in cases:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "prog.onx")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(source)
                proc = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "onyx.py"),
                     "emit-rust", "--format", "json", "prog.onx"],
                    cwd=tmp, capture_output=True, text=True,
                    timeout=120)
                envelope = json.loads(proc.stdout)
                diag = envelope["diagnostics"][0]
                self.assertEqual(diag["fix"]["kind"],
                                 "machine_applicable", source)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(apply_edits(source, diag))
                proc = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "onyx.py"),
                     "emit-rust", "--format", "json", "prog.onx"],
                    cwd=tmp, capture_output=True, text=True,
                    timeout=120)
                self.assertEqual(proc.returncode, 0, proc.stderr)


def apply_edits(source, diag):
    """Apply machine edits by byte offset, descending."""
    data = source.encode("utf-8")
    edits = sorted(diag["fix"]["edits"],
                   key=lambda e: e["span"]["start"]["byte_offset"],
                   reverse=True)
    for edit in edits:
        start = edit["span"]["start"]["byte_offset"]
        end = edit["span"]["end"]["byte_offset"]
        data = data[:start] + edit["replacement"].encode("utf-8") \
            + data[end:]
    return data.decode("utf-8")


class EnvelopeTest(unittest.TestCase):
    def run_cli(self, argv, tmp):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py")] + argv,
            cwd=tmp, capture_output=True, text=True, timeout=120)

    def test_build_json_exit_matches_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "ok.onx"), "w") as f:
                f.write('test "t":\n    assert 1 == 1\nprint(42)\n')
            with open(os.path.join(tmp, "bad.onx"), "w") as f:
                f.write("print(nope)\n")
            for name in ("ok.onx", "bad.onx"):
                text = self.run_cli(["build", name, "-o", "prog"], tmp)
                js = self.run_cli(
                    ["build", "--format", "json", name, "-o", "prog"],
                    tmp)
                self.assertEqual(text.returncode, js.returncode, name)
                envelope = json.loads(js.stdout)  # stdout is pure JSON
                self.assertEqual(envelope["ok"],
                                 text.returncode == 0)
                self.assertEqual(envelope["command"], "build")
                self.assertIn("contracts", envelope)
            # Deterministic: same input, same bytes.
            again = self.run_cli(
                ["build", "--format", "json", "bad.onx", "-o", "prog"],
                tmp)
            self.assertEqual(js.stdout, again.stdout)

    def test_run_json_program_output_on_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "prog.onx"), "w") as f:
                f.write('test "t":\n    assert 1 == 1\n'
                        'print("hello from program")\n')
            proc = self.run_cli(
                ["run", "--format", "json", "prog.onx"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            envelope = json.loads(proc.stdout)
            self.assertTrue(envelope["ok"])
            self.assertIn("hello from program", proc.stderr)
            self.assertNotIn("hello from program", proc.stdout)

    def test_emit_rust_json_output_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "prog.onx"), "w") as f:
                f.write("print(1)\n")
            proc = self.run_cli(
                ["emit-rust", "--format=json", "prog.onx"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            envelope = json.loads(proc.stdout)
            self.assertIn("fn main", envelope["output"])

    def test_usage_and_invalid_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.run_cli(["build", "--format", "json"], tmp)
            self.assertEqual(proc.returncode, 2)
            envelope = json.loads(proc.stdout)
            self.assertEqual(envelope["diagnostics"][0]["code"],
                             "ONX-E7101")
            proc = self.run_cli(
                ["build", "--format", "xml", "x.onx"], tmp)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("invalid --format", proc.stderr)
            proc = self.run_cli(["--version", "--format", "json"], tmp)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("onx (ONYX)",
                          json.loads(proc.stdout)["output"])

    def test_span_offsets_with_arabic(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = 'x = "مرحبا" + nope\n'
            with open(os.path.join(tmp, "prog.onx"), "w",
                      encoding="utf-8") as f:
                f.write(source)
            proc = self.run_cli(
                ["emit-rust", "--format", "json", "prog.onx"], tmp)
            envelope = json.loads(proc.stdout)
            span = envelope["diagnostics"][0]["span"]
            # Column counts Unicode scalars; byte_offset counts
            # UTF-8 bytes (Arabic letters are 2 bytes each).
            start = span["start"]
            self.assertEqual(
                source.encode("utf-8")[start["byte_offset"]:
                                       span["end"]["byte_offset"]],
                b"nope")
            self.assertEqual(start["column"],
                             source.index("nope") + 1)
            self.assertEqual(start["utf16_column"], start["column"])

    def test_every_rejection_has_registered_code(self):
        sources = [
            "x = = 1\n", "print(nope)\n", "x: int = \"a\"\n",
            "import nope_module_xyz\n",
            "def f() -> result[int]:\n    return ok(1)\nf()\n",
        ]
        for source in sources:
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.Compiler(source).generate()
            self.assertIn(ctx.exception.diagnostic.code,
                          diagnostics.REGISTRY)

    def test_string_operand_type_errors_are_e1006_not_internal(self):
        # Durable cases for the _gen_str_operands families: a
        # user type error must never be reported as a compiler
        # bug (ONX-E9001).  The golden corpus holds one case per
        # registered code, so these live here, not as goldens.
        sources = [
            'print("10" + 5)\n',
            'print(5 + "10")\n',
            's = "a,b"\nprint(s.split(5))\n',
            's = "a,b"\nparts = s.split(5)\nprint(parts)\n',
            "x = 5\nprint(x.upper())\n",
            'xs = [1]\nprint(xs.join(["a"]))\n',
            's = "abc"\nprint(s.startswith(5))\n',
            's = "abc"\nprint(s.endswith(5))\n',
        ]
        for source in sources:
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.Compiler(source).generate()
            self.assertEqual(ctx.exception.diagnostic.code,
                             "ONX-E1006", source)

    def test_consumer_ignores_unknown_fields(self):
        # Schema 1.x additions must not break a 1.0 consumer.
        doc = diagnostics.envelope("build", "0.1.0", [], ok=True)
        doc["future_field"] = {"anything": True}
        doc["diagnostics"] = []
        parsed = json.loads(json.dumps(doc))
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["summary"]["errors"], 0)


class LoneSurrogateSourceTest(unittest.TestCase):
    """A lone surrogate in source text must not traceback.

    A \\ud800 pasted into an open document (LSP JSON) reached
    diagnostics._byte_len through _source_index/_position and
    Diagnostic.enrich's strict UTF-8 encode, raising
    UnicodeEncodeError instead of publishing ONX-E0004.
    Declared counting, matching lsp.py: surrogateescape chars
    (U+DC80..U+DCFF, undecodable bytes from disk) count one
    byte; any other lone surrogate (U+D800..U+DC7F) counts
    its three-byte CESU-8/WTF-8 form.
    """

    def test_byte_len_and_encode(self):
        cases = [
            ("aمرحبا\U0001f600", "aمرحبا\U0001f600".encode()),
            ("\ud800", b"\xed\xa0\x80"),
            ("\udc00", b"\xed\xb0\x80"),
            ("\udc7f", b"\xed\xb1\xbf"),
            ("\udc80", b"\x80"),
            ("\udcff", b"\xff"),
            ("a\ud800\udc80\udc00z",
             b"a\xed\xa0\x80\x80\xed\xb0\x80z"),
        ]
        for text, expected in cases:
            with self.subTest(text=ascii(text)):
                self.assertEqual(
                    diagnostics._encode_source(text), expected)
                self.assertEqual(
                    diagnostics._byte_len(text), len(expected))

    def test_position_enrich_and_span_after_surrogate(self):
        source = "a\ud800b\n\udc80c\n"
        # b sits after a (1 byte) + the surrogate (3 bytes);
        # line 2 starts after the LF, its first char is a
        # one-byte surrogateescape char.
        self.assertEqual(diagnostics._position(source, 1, 3),
                         (4, 3))
        self.assertEqual(diagnostics._position(source, 2, 2),
                         (7, 2))
        diag = diagnostics.Diagnostic(
            "ONX-E0004", "bad character", "حرف غير صالح",
            line=1, col=3, file="m.onx")
        diag.enrich("m.onx", source)
        self.assertEqual(
            diag.source_sha256,
            hashlib.sha256(
                b"a\xed\xa0\x80b\n\x80c\n").hexdigest())
        span = diag.to_dict(source)["span"]
        self.assertEqual(span["start"]["byte_offset"], 4)
        self.assertEqual(span["start"]["column"], 3)


class _DiagnoseMixin:
    def run_cli(self, argv, tmp):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py")] + argv,
            cwd=tmp, capture_output=True, text=True, timeout=120)

    def diagnose(self, source, files=None, argv=None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        if source is not None:
            if isinstance(source, bytes):
                with open(os.path.join(tmp, "main.onx"),
                          "wb") as f:
                    f.write(source)
            else:
                with open(os.path.join(tmp, "main.onx"), "w",
                          newline="") as f:
                    f.write(source)
        for name, text in (files or {}).items():
            with open(os.path.join(tmp, name), "w",
                      encoding="utf-8", newline="") as f:
                f.write(text)
        proc = self.run_cli(
            argv or ["emit-rust", "--format", "json", "main.onx"],
            tmp)
        return tmp, proc, json.loads(proc.stdout)

class Review50Test(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the ten 5.0 review breaks (1-9 here;
    break 10 is the AI-repair corpus guard)."""

    # Break 1: machine_applicable must actually fix, 100%.
    def test_machine_fixes_verified_or_downgraded(self):
        helper = {"helper.onx": "def v() -> int:\n    return 1\n"}
        cases = [
            ("x = 'a\"b\n", None, "machine_applicable"),
            ('x = """abc\n', None, "machine_applicable"),
            ("x = '''abc\n", None, "machine_applicable"),
            ("print((1) # comment", None, "machine_applicable"),
            ("print(((1)\n", None, "machine_applicable"),
            ("if True # :\n    print(1)\n", None,
             "machine_applicable"),
            ("def add(xs: list[int]) -> int:\n"
             "    xs.append(3)\n    return len(xs)\n"
             "print(add([1]))\n", None, "manual"),
            ("def add(xs: list[int]) -> int:\n"
             "    xs.append(3)\n    xs = [9]\n"
             "    return len(xs)\n"
             "ys: list[int] = [1]\nprint(add(ys))\n", None, "manual"),
            ("def add(xs: list[int]) -> int:\n"
             "    xs.append(3)\n    return len(xs)\n"
             "ys: list[int] = [1]\nprint(add(ys))\n", None,
             "machine_applicable"),
            ("import helper; import helper\n"
             "print(helper.v())\n", helper, "manual"),
            ("import helper\nimport helper # keep\n"
             "print(helper.v())\n", helper, "machine_applicable"),
            ("import helper\nimport helper\n"
             "print(helper.v())\n", helper, "machine_applicable"),
        ]
        for source, files, kind in cases:
            with self.subTest(source=source):
                tmp, _proc, envelope = self.diagnose(source, files)
                diag = envelope["diagnostics"][0]
                self.assertEqual(diag["fix"]["kind"], kind, source)
                if kind != "machine_applicable":
                    continue
                fixed = apply_edits(source, diag)
                if "# keep" in source:
                    self.assertIn("# keep", fixed)
                with open(os.path.join(tmp, "main.onx"), "w",
                          encoding="utf-8") as f:
                    f.write(fixed)
                proc = self.run_cli(
                    ["emit-rust", "--format", "json", "main.onx"],
                    tmp)
                self.assertEqual(proc.returncode, 0,
                                 (source, fixed, proc.stderr))
                self.assertEqual(
                    [d for d in json.loads(proc.stdout)
                     ["diagnostics"]
                     if d["severity"] == "error"], [])

    # Break 2: user names never change the classification.
    def test_classifier_ignores_user_names(self):
        cases = [
            ("print(shadows)\n", "ONX-E2001"),
            ('d = {"a": 1, "a": 2}\nprint(d)\n', "ONX-E1008"),
            ("enum E:\n    a\nprint(E.b)\n", "ONX-E2001"),
            ("struct S:\n    shadows: int\n"
             "s = S(shadows=1)\nprint(s.nope)\n", "ONX-E2001"),
            ("enum E:\n    shadows\nprint(E.nope)\n", "ONX-E2001"),
        ]
        for source, code in cases:
            _tmp, _proc, envelope = self.diagnose(source)
            self.assertEqual(envelope["diagnostics"][0]["code"],
                             code, source)
        self.assertEqual(
            diagnostics.classify('undefined variable "shadows"'),
            "ONX-E2001")
        self.assertEqual(
            diagnostics.classify("duplicate dict key 'shadows'"),
            "ONX-E1008")
        self.assertEqual(
            diagnostics.classify(
                'enum E has no variant "b"; its variants are: '
                'shadows'), "ONX-E2001")

    # Break 3: only E9001 is internal, with an honest message.
    def test_user_errors_are_not_internal(self):
        for code, entry in diagnostics.REGISTRY.items():
            if entry["category"] == "internal":
                self.assertEqual(code, "ONX-E9001")
            if entry["status"] == "retired":
                self.assertNotEqual(entry["category"], "internal")
        _tmp, proc, envelope = self.diagnose(
            None, argv=["emit-rust", "--format", "json",
                        "missing.onx"])
        diag = envelope["diagnostics"][0]
        self.assertEqual((diag["code"], diag["category"]),
                         ("ONX-E7001", "io"))
        _tmp, proc, envelope = self.diagnose(
            "print(1)\n", argv=["test", "--format", "json",
                                "main.onx"])
        diag = envelope["diagnostics"][0]
        self.assertEqual((diag["code"], diag["category"]),
                         ("ONX-E7201", "test"))
        honest = diagnostics.make_diagnostic("something unclassified")
        self.assertEqual(honest.code, "ONX-E9001")
        self.assertIn("compiler bug", honest.message_en)

    # Break 4: one broken contract counts once.
    def test_broken_contract_counted_once(self):
        for source in (
                "def f(x: int) -> int:\n"
                "    ensures result > x\n    return x\nprint(f(1))\n",
                "def f(x: int) -> int:\n"
                "    requires x > 0\n    return x\nprint(f(0))\n"):
            _tmp, _proc, envelope = self.diagnose(source)
            self.assertEqual(envelope["contracts"]["broken"], 1,
                             source)

    # Break 5: bilingual message not truncated at the first /.
    def test_e4001_bilingual_message_whole(self):
        _tmp, _proc, envelope = self.diagnose(
            "def f() -> result[int]:\n    return ok(1)\n"
            "r = f()\nprint(1)\n")
        message = envelope["diagnostics"][0]["message"]
        self.assertTrue(message["en"].endswith(
            "case err(e) so the error cannot be silently ignored"),
            message)
        self.assertTrue(message["ar"].startswith("النتيجة"),
                        message)
        self.assertNotIn("case err(e) so", message["ar"])

    # Break 6: spans -- CR only, Arabic diacritics, clipped ends,
    # invalid UTF-8.
    def test_spans(self):
        _tmp, _proc, envelope = self.diagnose(
            b"x = 1\rprint(nope)\r")
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(
            (span["start"]["line"], span["start"]["byte_offset"],
             span["end"]["byte_offset"]), (2, 12, 16))
        _tmp, _proc, envelope = self.diagnose("print(مُتغيّر)\n")
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(span["end"]["column"],
                         span["start"]["column"] + len("مُتغيّر"))
        _tmp, _proc, envelope = self.diagnose(
            b'x = "a"\nprint(\xff)\n')
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(
            (span["start"]["byte_offset"],
             span["end"]["byte_offset"]), (14, 15))
        _tmp, _proc, envelope = self.diagnose('x = """abc\n')
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(span["end"]["column"], 11)

    # Break 7: JSON deterministic across cwd, no stdlib leak/spam,
    # no absolute paths.
    def test_json_deterministic_across_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "proj")
            os.makedirs(os.path.join(proj, "sub"))
            with open(os.path.join(proj, "main.onx"), "w") as f:
                f.write("import helper\nprint(helper.nope())\n")
            with open(os.path.join(proj, "helper.onx"), "w") as f:
                f.write("def v() -> int:\n    return 1\n")
            outputs = []
            for cwd, arg in ((proj, "main.onx"),
                             (tmp, "proj/main.onx"),
                             (os.path.join(proj, "sub"),
                              "../main.onx"),
                             ("/", os.path.join(proj, "main.onx"))):
                proc = subprocess.run(
                    [sys.executable,
                     os.path.join(ROOT, "onyx.py"),
                     "emit-rust", "--format", "json", arg],
                    cwd=cwd, capture_output=True, text=True,
                    timeout=120)
                outputs.append(proc.stdout)
            self.assertEqual(len(set(outputs)), 1, outputs)
            self.assertNotIn(tmp, outputs[0])
            self.assertIn('"file": "main.onx"', outputs[0])
        _tmp, _proc, envelope = self.diagnose(
            "import lists\nxs: list[int] = [1]\n"
            "print(lists.sum_ints(xs))\n")
        self.assertEqual(envelope["diagnostics"], [])
        self.assertEqual(envelope["contracts"],
                         {"proven": 0, "unproven": 0, "broken": 0})

    # Break 8: --format before the command / wrong value.
    def test_format_positions_and_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "main.onx"), "w") as f:
                f.write("print(1)\n")
            proc = self.run_cli(
                ["--format", "json", "emit-rust", "main.onx"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["ok"])
            proc = self.run_cli(
                ["--format=json", "--version"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("onx (ONYX)",
                          json.loads(proc.stdout)["output"])
            for argv in (["--format", "xml", "emit-rust", "main.onx"],
                         ["emit-rust", "--format", "xml", "main.onx"],
                         ["emit-rust", "--format"],
                         ["--format", "json"],
                         ["--format"]):
                proc = self.run_cli(argv, tmp)
                self.assertEqual(proc.returncode, 2, argv)
                envelope = json.loads(proc.stdout)
                diag = envelope["diagnostics"][0]
                self.assertEqual(
                    (diag["code"], diag["category"]),
                    ("ONX-E7101", "cli"), argv)
                self.assertFalse(envelope["ok"])

    # Break 9: data.name is the actually missing import name.
    def test_import_missing_name_data(self):
        _tmp, _proc, envelope = self.diagnose(
            "from helper import nope\nprint(1)\n",
            {"helper.onx": "def v() -> int:\n    return 1\n"})
        data = envelope["diagnostics"][0]["data"]
        self.assertEqual(data["name"], "nope")
        self.assertEqual(data["module"], "helper")
        _tmp, _proc, envelope = self.diagnose(
            "import lists\nprint(lists.nope())\n")
        data = envelope["diagnostics"][0]["data"]
        self.assertEqual(data["name"], "nope")
        self.assertEqual(data["module"], "lists")


class Review50SecondTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the second 5.0 review breaks."""

    # 1: a literal containing " / " + Arabic must not truncate
    # the bilingual message (dict key, contract, test name).
    def test_bilingual_literal_with_slash_arabic(self):
        cases = [
            ('d = {"a / عربي": 1, "a / عربي": 2}\nprint(d)\n',
             "duplicate dict key 'a / عربي' in one literal; "
             "keep one entry"),
            ('def f(s: str) -> str:\n'
             '    ensures result == "a / عربي"\n'
             '    return s\nprint(f("b"))\n',
             'contract is unproven (return type str is out of '
             'proof scope) — runtime check kept: f ensures '
             'result == "a / عربي"'),
            ('test "a / عربي":\n    assert 1 == 1\n'
             'test "a / عربي":\n    assert 1 == 1\nprint(1)\n',
             'syntax error: duplicate test name "a / عربي"'),
        ]
        for source, expected_en in cases:
            _tmp, _proc, envelope = self.diagnose(source)
            message = envelope["diagnostics"][0]["message"]
            self.assertEqual(message["en"], expected_en, source)
            self.assertFalse(message["ar"].startswith("عربي"),
                             message)
            self.assertTrue(message["ar"].strip(), message)

    # 2: broken contract in an imported file: span in that file,
    # display name helper.f (never helper__f), requires related
    # at the actual call site in the entry file.
    def test_imported_broken_contract(self):
        helper_ensures = {"helper.onx":
                          "def f(x: int) -> int:\n"
                          "    ensures result > x\n"
                          "    return x\n"}
        _tmp, _proc, envelope = self.diagnose(
            "import helper\nprint(helper.f(1))\n", helper_ensures)
        diag = envelope["diagnostics"][0]
        self.assertEqual(diag["code"], "ONX-E3001")
        self.assertEqual(diag["span"]["file"], "helper.onx")
        self.assertEqual(
            (diag["span"]["start"]["line"],
             diag["span"]["start"]["column"]), (2, 5))
        self.assertEqual(diag["data"]["function"], "helper.f")
        self.assertNotIn("helper__f", json.dumps(envelope))
        self.assertEqual(diag["related"], [])

        helper_requires = {"helper.onx":
                           "def f(x: int) -> int:\n"
                           "    requires x > 0\n"
                           "    return x\n"}
        _tmp, _proc, envelope = self.diagnose(
            "import helper\nprint(helper.f(0))\n",
            helper_requires)
        diag = envelope["diagnostics"][0]
        self.assertEqual(diag["code"], "ONX-E3002")
        self.assertEqual(diag["span"]["file"], "helper.onx")
        self.assertEqual(
            (diag["span"]["start"]["line"],
             diag["span"]["start"]["column"]), (2, 5))
        self.assertEqual(diag["data"]["function"], "helper.f")
        self.assertEqual(diag["data"]["call_line"], 2)
        self.assertNotIn("helper__f", json.dumps(envelope))
        self.assertEqual(len(diag["related"]), 1)
        related = diag["related"][0]["span"]
        self.assertEqual(related["file"], "main.onx")
        self.assertEqual(
            (related["start"]["line"],
             related["start"]["column"]), (2, 7))

    # 3: JSON envelope in an ASCII locale, no traceback.
    def test_envelope_in_ascii_locale(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "main.onx"), "w",
                      encoding="utf-8") as f:
                f.write('print("مرحبا")\nprint(nope)\n')
            env = dict(os.environ, LC_ALL="C", LANG="C",
                       PYTHONUTF8="0")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "onyx.py"),
                 "emit-rust", "--format", "json", "main.onx"],
                cwd=tmp, capture_output=True, env=env, timeout=120)
            self.assertNotIn(b"Traceback", proc.stderr)
            envelope = json.loads(proc.stdout.decode("utf-8"))
            self.assertFalse(envelope["ok"])
            self.assertTrue(
                envelope["diagnostics"][0]["message"]["ar"])

    # 4: a filename that is not valid UTF-8 still yields JSON.
    # Windows filenames are UTF-16 and argv is Unicode, so a
    # byte name that is not valid UTF-8 cannot exist there
    # (CI run 88: os.open on the bytes path raised
    # UnicodeDecodeError inside the test itself).  The
    # surrogateescape form such a name takes on POSIX is
    # pinned on every platform by the next case.
    @unittest.skipIf(
        sys.platform == "win32",
        "invalid-UTF-8 byte filenames cannot exist on "
        "Windows (UTF-16 names, Unicode argv)")
    def test_invalid_utf8_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = b"bad-\xff.onx"
            fd = os.open(os.path.join(os.fsencode(tmp), name),
                         os.O_CREAT | os.O_WRONLY)
            os.write(fd, b"print(nope)\n")
            os.close(fd)
            for arg in (name, b"miss-\xff.onx"):
                proc = subprocess.run(
                    [sys.executable.encode(),
                     os.path.join(ROOT, "onyx.py").encode(),
                     b"emit-rust", b"--format", b"json", arg],
                    cwd=os.fsencode(tmp), capture_output=True,
                    timeout=120)
                self.assertNotIn(b"Traceback", proc.stderr)
                envelope = json.loads(
                    proc.stdout.decode("utf-8"))  # strict: valid
                diag = envelope["diagnostics"][0]
                shown = (diag["span"]["file"] if diag["span"]
                         else diag["data"]["file"])
                self.assertIn("\ufffd", shown)

    def test_surrogate_filename_envelope_safe(self):
        # The form an invalid-UTF-8 filename takes inside
        # the process (surrogateescape) must reach JSON as
        # U+FFFD in message and data alike, encodable as
        # strict UTF-8 -- on Windows too, where the byte
        # name itself cannot be created.
        diag = diagnostics.make_diagnostic(
            'file not found: "bad-\udcff.onx"')
        envelope = diagnostics.envelope(
            "emit-rust", "0.1.0", [diag], ok=False)
        text = json.dumps(envelope, ensure_ascii=False)
        text.encode("utf-8")  # strict: no lone surrogate
        shown = envelope["diagnostics"][0]
        self.assertIn("\ufffd", shown["message"]["en"])
        self.assertIn("\ufffd", shown["data"]["detail"])

    # 5: path scrubbing at component boundaries, no absolute
    # path leaks into the envelope.
    def test_path_scrubbing_boundaries(self):
        self.assertEqual(
            onyx._scrub_paths("/tmp/x/project2/nope",
                              [("/tmp/x/proj", "")]), "nope")
        self.assertEqual(
            onyx._scrub_paths("at /tmp/x/proj/main.onx here",
                              [("/tmp/x/proj", "")]),
            "at main.onx here")
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "proj")
            os.makedirs(proj)
            with open(os.path.join(proj, "main.onx"), "w") as f:
                f.write("print(1)\n")
            for output in (os.path.join(tmp, "project2", "nope",
                                        "out"),
                           "/etc/nope-onyx/out"):
                proc = self.run_cli(
                    ["build", "--format", "json", "main.onx",
                     "-o", output], proj)
                self.assertEqual(proc.returncode, 1)
                self.assertNotIn(tmp, proc.stdout)
                self.assertNotIn("/etc/", proc.stdout)
                self.assertNotIn("ect2", proc.stdout)
                envelope = json.loads(proc.stdout)
                self.assertTrue(
                    envelope["diagnostics"][0]["message"]["en"]
                    .startswith("output directory does not exist: "))

    # 6: CLI --version junk, duplicate --format, --format build.
    def test_cli_version_and_format_abuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "main.onx"), "w") as f:
                f.write("print(1)\n")
            cases = [
                (["--version", "junk", "--format", "json"],
                 "--version"),
                (["--format", "json", "--version", "junk"],
                 "--version"),
                (["emit-rust", "--format", "json", "--format",
                  "text", "main.onx"], "emit-rust"),
                (["emit-rust", "--format", "text", "--format=json",
                  "main.onx"], "emit-rust"),
                (["--format=json", "--format=json", "emit-rust",
                  "main.onx"], "emit-rust"),
                (["--format", "build", "main.onx"], ""),
            ]
            for argv, command in cases:
                proc = self.run_cli(argv, tmp)
                self.assertEqual(proc.returncode, 2, argv)
                envelope = json.loads(proc.stdout)
                self.assertFalse(envelope["ok"], argv)
                self.assertEqual(envelope["command"], command,
                                 argv)
                self.assertEqual(
                    envelope["diagnostics"][0]["code"],
                    "ONX-E7101", argv)
            proc = self.run_cli(["--version", "junk"], tmp)
            self.assertEqual(proc.returncode, 2)

    # 7: data.expected/actual for compound types.
    def test_expected_actual_compound_types(self):
        cases = [
            ('x: dict[str, list[int]] = 1\nprint(x)\n',
             "dict[str, list[int]]", "int"),
            ('def f(xs: list[dict[str, int]]) -> int:\n'
             '    return 1\nprint(f(1))\n',
             "list[dict[str, int]]", "int"),
            ('x: int = {"a": 1}\nprint(x)\n',
             "int", "dict[str, int]"),
            ('x: result[dict[str, int]] = 1\nprint(x)\n',
             "result[dict[str, int]]", "int"),
        ]
        for source, expected, actual in cases:
            _tmp, _proc, envelope = self.diagnose(source)
            data = envelope["diagnostics"][0]["data"]
            self.assertEqual(data.get("expected"), expected,
                             source)
            self.assertEqual(data.get("actual"), actual, source)

    # 8: span ends for 1.5e-3 and a multiline triple string.
    def test_span_ends_number_and_triple_string(self):
        source = "x: int = 1.5e-3\nprint(x)\n"
        _tmp, _proc, envelope = self.diagnose(source)
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(
            source.encode()[span["start"]["byte_offset"]:
                            span["end"]["byte_offset"]],
            b"1.5e-3")
        source = 'x: int = """abc\ndef"""\nprint(x)\n'
        _tmp, _proc, envelope = self.diagnose(source)
        span = envelope["diagnostics"][0]["span"]
        self.assertEqual(
            (span["end"]["line"], span["end"]["column"]), (2, 7))
        self.assertEqual(
            source.encode()[span["start"]["byte_offset"]:
                            span["end"]["byte_offset"]],
            b'"""abc\ndef"""')

    # 9: duplicate-import edit span on the last line with no
    # trailing newline ends at EOF on that line.
    def test_duplicate_import_last_line_no_newline(self):
        source = ("import helper\nprint(helper.v())\n"
                  "import helper")
        tmp, _proc, envelope = self.diagnose(
            source,
            {"helper.onx": "def v() -> int:\n    return 1\n"})
        diag = envelope["diagnostics"][0]
        self.assertEqual(diag["fix"]["kind"],
                         "machine_applicable")
        edit = diag["fix"]["edits"][0]["span"]
        self.assertEqual(
            (edit["start"]["line"], edit["start"]["column"]),
            (3, 1))
        self.assertEqual(
            (edit["end"]["line"], edit["end"]["column"]),
            (3, len("import helper") + 1))
        self.assertEqual(edit["end"]["byte_offset"],
                         len(source.encode()))
        fixed = apply_edits(source, diag)
        with open(os.path.join(tmp, "main.onx"), "w",
                  encoding="utf-8") as f:
            f.write(fixed)
        proc = self.run_cli(
            ["emit-rust", "--format", "json", "main.onx"], tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    # 10: fix title is not polluted by a user type name.
    def test_fix_title_not_polluted_by_type_name(self):
        cases = [
            ("struct Import:\n    x: int\n"
             "s = Import(x=1)\nprint(s.nope)\n",
             "give every field"),
            ("enum Match:\n    a\nprint(Match.nope)\n",
             "write one variant"),
            ("struct Match:\n    x: int\n"
             "s = Match(x=1)\nprint(s.nope)\n",
             "give every field"),
            ("enum Import:\n    a\nprint(Import.nope)\n",
             "write one variant"),
            ('struct Dict:\n    x: int\nprint(Dict(x="a"))\n',
             "pass or assign a value of the expected type"),
            ('x: dict[str, int] = 1\nprint(x)\n',
             "pass or assign a value of the expected type"),
        ]
        for source, fix_start in cases:
            _tmp, _proc, envelope = self.diagnose(source)
            title = envelope["diagnostics"][0]["fix"]["title"]
            self.assertTrue(title["en"].startswith(fix_start),
                            (source, title))

    # Written decision: warnings are never machine_applicable,
    # and a warning coexisting with (or appearing after) a
    # machine fix does not invalidate it.
    def test_machine_fix_with_warnings(self):
        source = ("import helper\n"
                  "x: float = 1\n"
                  "print(helper.f(\"a\"))\n")
        tmp, _proc, envelope = self.diagnose(
            source,
            {"helper.onx":
             "def f(s: str) -> str:\n"
             "    ensures result == s\n    return s\n"})
        by_code = {d["code"]: d for d in envelope["diagnostics"]}
        self.assertIn("ONX-W8002", by_code)
        self.assertEqual(by_code["ONX-W8002"]["fix"]["kind"],
                         "manual")
        self.assertEqual(by_code["ONX-W8002"]["fix"]["edits"], [])
        diag = by_code["ONX-E1002"]
        self.assertEqual(diag["fix"]["kind"],
                         "machine_applicable")
        with open(os.path.join(tmp, "main.onx"), "w",
                  encoding="utf-8") as f:
            f.write(apply_edits(source, diag))
        proc = self.run_cli(
            ["build", "--format", "json", "main.onx",
             "-o", "prog"], tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertTrue(envelope["ok"])
        codes = [d["code"] for d in envelope["diagnostics"]]
        # W8002 remains, W8001 (no embedded tests) now appears;
        # neither is an error and neither downgraded the fix.
        self.assertIn("ONX-W8001", codes)
        self.assertIn("ONX-W8002", codes)
        self.assertEqual(
            [d for d in envelope["diagnostics"]
             if d["severity"] == "error"], [])
        for warning in envelope["diagnostics"]:
            self.assertEqual(warning["fix"]["kind"], "manual")
            self.assertEqual(warning["fix"]["edits"], [])

class Review50ThirdTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the third 5.0 review breaks + minors."""

    # Break 1: unquoted Arabic names must not pollute message.en
    # with the whole Arabic half (or leave message.ar generic),
    # across the templates that embed a name unquoted; the
    # counterexample survives in both halves.
    def test_bilingual_unquoted_arabic_names(self):
        cases = [
            ("def f(محمد: list[int]) -> int:\n"
             "    محمد.append(1)\n    return 1\n"
             "xs: list[int] = [1]\nprint(f(xs))\n",
             "def f(mut محمد: list[int])",
             '"محمد" للقراءة فقط'),
            ("struct محمد:\n    x: محمد\nprint(1)\n",
             "(محمد -> محمد); use list[...]",
             "بيحتوي نفسه مباشرة (محمد -> محمد)"),
            ("x = True\nmatch x:\n    case True:\n"
             "        print(1)\n    case False:\n"
             "        print(2)\n    case محمد:\n"
             "        print(3)\n",
             "dead case محمد: every value",
             "حالة محمد ميتة"),
            ("enum حالة:\n    أ\n    ب\nx = حالة.أ\nmatch x:\n"
             "    case حالة.أ:\n        print(1)\n",
             "missing case(s): حالة.ب",
             "الـmatch ناقص حالات"),
            ("struct محمد:\n    x: int\na = محمد(x=1)\n"
             "b = a\nprint(b.x)\n",
             "assigning a محمد value here would alias",
             "إسناد محمد مرفوض"),
            ("def f(محمد) -> int:\n    return 1\nprint(f(1))\n",
             "write def f(محمد: int)",
             "نوع الوسيط"),
            ("enum حالة:\n    أ\n    ب\nx = حالة.أ\nmatch x:\n"
             "    case محمد:\n        print(1)\n",
             'binding pattern "محمد" on a حالة',
             "يبتلع كل حالات حالة"),
            ("def f(محمد: int, علي: int) -> int:\n"
             "    ensures result > محمد + علي\n"
             "    return محمد\nprint(f(1, 2))\n",
             "counterexample: محمد=0, علي=0",
             "المثال المضاد: محمد=0, علي=0"),
            ("def f(محمد: int) -> int:\n"
             "    requires محمد > 0\n    return محمد\n"
             "print(f(0))\n",
             "counterexample: محمد=0",
             "المثال المضاد: محمد=0"),
        ]
        for source, en_part, ar_part in cases:
            _tmp, _proc, envelope = self.diagnose(source)
            message = envelope["diagnostics"][0]["message"]
            self.assertIn(en_part, message["en"], source)
            self.assertIn(ar_part, message["ar"], source)
            # The Arabic half is not dumped into message.en:
            # no Arabic prose run there, only isolated names.
            self.assertNotIn(ar_part, message["en"], source)
        # A division between Arabic names in an English-only
        # message is not a bilingual separator.
        en, ar = diagnostics._split_bilingual(
            "contract is unproven (x) — runtime check kept: "
            "f ensures result == محمد / علي + حسن")
        self.assertIsNone(ar)
        self.assertTrue(en.endswith("محمد / علي + حسن"))

    # Break 2: the unproven-contract reason names helper.f,
    # never the internal helper__f (int call, bool call, and a
    # call inside the imported module itself).
    def test_w8002_reason_display_name(self):
        helper = {"helper.onx":
                  "def f(x: int) -> int:\n    return x + 1\n"
                  "def b(x: int) -> bool:\n    return x > 0\n"}
        cases = [
            ("import helper\ndef g(x: int) -> int:\n"
             "    ensures result == helper.f(x)\n"
             "    return x + 1\nprint(g(1))\n",
             'call to "helper.f"'),
            ("import helper\ndef g(x: int) -> bool:\n"
             "    ensures result == True\n"
             "    return helper.b(x)\nprint(g(1))\n",
             'call to "helper.b"'),
        ]
        for source, reason_part in cases:
            _tmp, proc, envelope = self.diagnose(source, helper)
            # Diagnostics only: emit-rust's output field is
            # generated Rust, where helper__f is the real name.
            self.assertNotIn(
                "helper__",
                json.dumps(envelope["diagnostics"]))
            warnings = [d for d in envelope["diagnostics"]
                        if d["code"] == "ONX-W8002"]
            self.assertTrue(warnings, envelope)
            self.assertIn(reason_part,
                          warnings[0]["data"]["reason"])
        _tmp, proc, envelope = self.diagnose(
            "import helper\nprint(helper.f(1))\n",
            {"helper.onx":
             "def f(x: int) -> int:\n"
             "    ensures result > x\n    return g(x)\n"
             "def g(x: int) -> int:\n    return x + 1\n"})
        self.assertNotIn("helper__",
                         json.dumps(envelope["diagnostics"]))
        warnings = [d for d in envelope["diagnostics"]
                    if d["code"] == "ONX-W8002"]
        self.assertIn('call to "helper.g"',
                      warnings[0]["data"]["reason"])

    # Break 3: path scrubbing never rewrites inside a user
    # literal, an output path with spaces scrubs whole, and
    # the envelope bytes are identical across locations/cwd.
    def test_path_scrubbing_literal_and_determinism(self):
        self.assertEqual(
            onyx._scrub_paths(
                "duplicate dict key '/tmp/x/proj/secret "
                "/etc/passwd end' in one literal",
                [("/tmp/x/proj", "")]),
            "duplicate dict key '/tmp/x/proj/secret "
            "/etc/passwd end' in one literal")
        self.assertEqual(
            onyx._scrub_paths(
                "output directory does not exist: "
                "/tmp/x/proj out/no such",
                [("/tmp/x/proj", "")]),
            "output directory does not exist: no such")
        self.assertEqual(
            onyx._scrub_paths(
                'module "helper" at /var/my dir/helper.onx '
                "is not a regular file", []),
            'module "helper" at helper.onx '
            "is not a regular file")
        with tempfile.TemporaryDirectory() as base:
            outputs = []
            for loc in ("a proj", os.path.join("deep", "nested b")):
                proj = os.path.join(base, loc)
                os.makedirs(proj)
                lit = f"{base}/a proj/secret /etc/passwd end"
                # Escape for the ONYX string literal: a
                # Windows base (C:\\Users\\RUNNER~1) written
                # raw is an invalid \\U escape, not the
                # duplicate-key literal under test (run 68).
                lit_src = lit.replace("\\", "\\\\").replace(
                    '"', '\\"')
                source = (f'd = {{"{lit_src}": 1, '
                          f'"{lit_src}": 2}}\n'
                          "print(d)\n")
                with open(os.path.join(proj, "main.onx"), "w",
                          encoding="utf-8") as f:
                    f.write(source)
                for cwd, arg in (
                        (proj, "main.onx"),
                        (base, os.path.join(loc, "main.onx")),
                        ("/", os.path.join(proj, "main.onx"))):
                    proc = subprocess.run(
                        [sys.executable,
                         os.path.join(ROOT, "onyx.py"),
                         "emit-rust", "--format", "json", arg],
                        cwd=cwd, capture_output=True, text=True,
                        timeout=120)
                    outputs.append(proc.stdout)
            self.assertEqual(len(set(outputs)), 1, outputs)
            self.assertIn("/etc/passwd end", outputs[0])
            # Output path with spaces: whole-path scrub, same
            # bytes from two different project locations.
            outputs = []
            for loc in ("a proj", "b"):
                proj = os.path.join(base, loc)
                os.makedirs(proj, exist_ok=True)
                with open(os.path.join(proj, "ok.onx"), "w") as f:
                    f.write('test "t":\n    assert 1 == 1\n'
                            "print(1)\n")
                out = os.path.join(base, loc + " out dir",
                                   "no such", "prog")
                proc = self.run_cli(
                    ["build", "--format", "json", "ok.onx",
                     "-o", out], proj)
                self.assertEqual(proc.returncode, 1)
                outputs.append(proc.stdout)
                envelope = json.loads(proc.stdout)
                diag = envelope["diagnostics"][0]
                self.assertEqual(
                    diag["message"]["en"],
                    'output directory does not exist: "no such"')
                self.assertEqual(diag["data"]["file"], "prog")
                self.assertNotIn(base, proc.stdout)
            self.assertEqual(len(set(outputs)), 1, outputs)

    # Minor: --help junk is a usage error like --version junk,
    # and checks_skipped is consistent in every envelope:
    # contracts absent <=> ["contracts"], present <=> [].
    def test_help_junk_and_checks_skipped_consistency(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "main.onx"), "w") as f:
                f.write("print(1)\n")
            for argv in (["--help", "junk"],
                         ["-h", "junk"],
                         ["help", "junk"],
                         ["--help", "junk", "--format", "json"],
                         ["--format", "json", "--help", "junk"]):
                proc = self.run_cli(argv, tmp)
                self.assertEqual(proc.returncode, 2, argv)
            forms = [
                ["--help", "--format", "json"],
                ["--help", "junk", "--format", "json"],
                ["--version", "--format", "json"],
                ["--version", "junk", "--format", "json"],
                ["bogus", "--format", "json"],
                ["build", "--format", "json"],
                ["--format", "xml", "build", "main.onx"],
                ["--format", "build", "main.onx"],
                ["emit-rust", "--format", "json", "main.onx"],
                ["emit-rust", "--format", "json", "missing.onx"],
            ]
            for argv in forms:
                proc = self.run_cli(argv, tmp)
                envelope = json.loads(proc.stdout)
                if "contracts" in envelope:
                    self.assertEqual(
                        envelope["checks_skipped"], [], argv)
                else:
                    self.assertEqual(
                        envelope["checks_skipped"], ["contracts"],
                        argv)

    # Minor: data.name for a long mut parameter (>80 chars),
    # and the read-only machine fix that depends on it.
    def test_long_mut_parameter_data_name(self):
        long_name = "x" * 100
        _tmp, _proc, envelope = self.diagnose(
            f"def f(mut {long_name}: list[int]) -> int:\n"
            f"    {long_name}.append(1)\n    return 1\n"
            "print(f([1]))\n")
        diag = envelope["diagnostics"][0]
        self.assertEqual(diag["code"], "ONX-E1007")
        self.assertEqual(diag["data"]["name"], long_name)
        _tmp, _proc, envelope = self.diagnose(
            f"def f({long_name}: list[int]) -> int:\n"
            f"    {long_name}.append(1)\n    return 1\n"
            "ys: list[int] = [1]\nprint(f(ys))\n")
        diag = envelope["diagnostics"][0]
        self.assertEqual(diag["data"]["name"], long_name)
        self.assertEqual(diag["fix"]["kind"],
                         "machine_applicable")

    # Minor: E5003 fix titles name the actual repair, not the
    # generic import-cycle/helper.onx family text.
    def test_e5003_fix_titles(self):
        helper = {"helper.onx":
                  "def v() -> int:\n    return 1\n"}
        cases = [
            ("import helper\nimport helper\n"
             "print(helper.v())\n",
             "remove the duplicate import"),
            ("from helper import nope\nprint(1)\n",
             "import a name the module defines"),
            ("from helper import v\ndef v() -> int:\n"
             "    return 2\nprint(v())\n",
             "alias the imported name with as"),
        ]
        for source, title_start in cases:
            _tmp, _proc, envelope = self.diagnose(source, helper)
            diag = envelope["diagnostics"][0]
            self.assertEqual(diag["code"], "ONX-E5003", source)
            self.assertTrue(
                diag["fix"]["title"]["en"].startswith(title_start),
                (source, diag["fix"]["title"]))
            self.assertNotIn("helper.onx/helper.onyx",
                             diag["fix"]["title"]["en"])


class Review50FourthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the fourth 5.0 review break."""

    # Break 4: print / an f-string (and str()) of a non-result
    # value -- list, dict, struct, void -- was dressed as
    # ONX-E4004/result in the Arabic message, with the struct
    # family's fix ("give every field a type...") selected by
    # the word "field" in the advice.  It is a type error
    # (ONX-E1006) with Arabic and a fix naming what that type
    # offers; E4004 is only for an actual result value, whose
    # f-string fix was the struct fix too.
    def test_print_fstring_non_result_is_type_error(self):
        struct_src = ("struct Task:\n    title: str\n"
                      "    done: bool\n"
                      "t = Task(title=\"x\", done=False)\n")
        result_src = ("def f() -> result[int]:\n"
                      "    return ok(1)\n")
        # (source, code, category, en part, ar part,
        #  fix en part, fix ar part)
        # list/dict/struct are printable since Claude fix 4
        # (declared repr form; tests/test_claude_fixes.py);
        # void and result keep their type/result errors here.
        cases = [
            ("def f():\n    print(1)\nprint(f())\n",
             "ONX-E1006", "type",
             "print cannot print a void; the call gives back "
             "no value",
             "print ما يقدرش يطبع void؛ الدالة ما بترجعش قيمة",
             "call the void function as its own statement",
             "نادي الدالة اللي ما بترجعش قيمة كجملة لوحدها"),
            ("def f():\n    print(1)\nprint(f\"{f()}\")\n",
             "ONX-E1006", "type",
             "cannot put a void in an f-string",
             "ما ينفعش تحط void في f-string",
             "call the void function as its own statement",
             "نادي الدالة اللي ما بترجعش قيمة كجملة لوحدها"),
            # An actual result value keeps E4004/result, with
            # the match advice and fix in both languages.
            (result_src + "print(f())\n", "ONX-E4004", "result",
             "print cannot print a result[int]; match it with "
             "case ok(v) / case err(e) first",
             "print ما يقدرش يطبع result[int]؛ عالِجه بـmatch",
             "handle the result on every path",
             "عالِج الـresult على كل مسار"),
            (result_src + "print(f\"{f()}\")\n", "ONX-E4004",
             "result",
             "cannot put a result[int] in an f-string; match "
             "it with case ok(v) / case err(e) first",
             "ما ينفعش تحط result[int] في f-string؛ عالِجه "
             "بـmatch",
             "handle the result on every path",
             "عالِج الـresult على كل مسار"),
            (result_src + "print(str(f()))\n", "ONX-E4004",
             "result",
             "cannot convert result[int] to str; match it",
             "ما ينفعش تحويل result[int] لـstr؛ عالِجه بـmatch",
             "handle the result on every path",
             "عالِج الـresult على كل مسار"),
        ]
        for (source, code, category, en_part, ar_part,
             fix_en_part, fix_ar_part) in cases:
            with self.subTest(source=source):
                _tmp, _proc, envelope = self.diagnose(source)
                diag = envelope["diagnostics"][0]
                self.assertEqual(diag["code"], code, source)
                self.assertEqual(diag["category"], category,
                                 source)
                self.assertIn(en_part, diag["message"]["en"],
                              source)
                self.assertIn(ar_part, diag["message"]["ar"],
                              source)
                self.assertIn(fix_en_part,
                              diag["fix"]["title"]["en"], source)
                self.assertIn(fix_ar_part,
                              diag["fix"]["title"]["ar"], source)
                # Never the struct-copy fix, and a non-result
                # value never wears the result Arabic generic.
                self.assertNotIn("give every field",
                                 diag["fix"]["title"]["en"],
                                 source)
                if code != "ONX-E4004":
                    self.assertNotIn(
                        "استعمال result في موضع لا يعالجها",
                        diag["message"]["ar"], source)

    # Break 4 (span): an rb/br literal's span covers the whole
    # literal -- prefix, quotes and content -- not just the
    # two prefix letters; triple-quoted and upper-case forms
    # included (u"..." was the same shape).
    def test_rb_br_span_covers_whole_literal(self):
        cases = [
            ('x = rb"abc" + 1\nprint(x)\n', b'rb"abc"'),
            ("x = br'abc' + 1\nprint(x)\n", b"br'abc'"),
            ('x = RB"abc" + 1\nprint(x)\n', b'RB"abc"'),
            ("x = Br'abc' + 1\nprint(x)\n", b"Br'abc'"),
            ('x = rb"""abc\ndef""" + 1\nprint(x)\n',
             b'rb"""abc\ndef"""'),
            ("x = br'''abc\ndef''' + 1\nprint(x)\n",
             b"br'''abc\ndef'''"),
            ('x: int = u"abc"\nprint(x)\n', b'u"abc"'),
        ]
        for source, literal in cases:
            with self.subTest(source=source):
                _tmp, _proc, envelope = self.diagnose(source)
                span = envelope["diagnostics"][0]["span"]
                self.assertEqual(
                    source.encode()[
                        span["start"]["byte_offset"]:
                        span["end"]["byte_offset"]],
                    literal, source)
                if b"\n" in literal:
                    self.assertEqual(span["end"]["line"], 2,
                                     source)


class Review50FifthTest(unittest.TestCase):
    """Durable case for the fifth 5.0 review break."""

    # Break 5: path scrubbing resolved a nameless path
    # (``./``, ``../``, ``/``) through abspath, so the JSON
    # named the caller's cwd (or its parent) and the same
    # command from two directories produced different bytes
    # -- as the source, and as ``-o`` output (where the
    # given-parent key ``.`` rewrote the dot in ``./``
    # itself).  A nameless path now displays exactly as the
    # user wrote it, for source and output alike.
    def test_nameless_paths_same_bytes_from_two_directories(self):
        commands = []
        for token in ("./", "../", "/", ".", "..", "./../",
                      "a/..", "a/."):
            commands.append((["build", token, "--format",
                              "json"], token))
            commands.append((["build", "main.onx", "-o", token,
                              "--format", "json"], token))
        with tempfile.TemporaryDirectory() as base:
            cwds = []
            # Both the cwd name and its parent's name differ,
            # so ``./`` and ``../`` would each leak a
            # different name if resolved through abspath.
            for parent, leaf in (("alpha", "x"), ("beta", "y")):
                cwd = os.path.join(base, parent, leaf)
                os.makedirs(os.path.join(cwd, "a"))
                with open(os.path.join(cwd, "main.onx"), "w",
                          encoding="utf-8") as f:
                    f.write("print(1)\n")
                cwds.append(cwd)
            for argv, token in commands:
                with self.subTest(argv=argv):
                    procs = [
                        subprocess.run(
                            [sys.executable,
                             os.path.join(ROOT, "onyx.py")] + argv,
                            cwd=cwd, capture_output=True,
                            timeout=120)
                        for cwd in cwds]
                    self.assertEqual(procs[0].returncode,
                                     procs[1].returncode)
                    self.assertEqual(procs[0].stdout,
                                     procs[1].stdout)
                    envelope = json.loads(procs[0].stdout)
                    diag = envelope["diagnostics"][0]
                    self.assertEqual(diag["code"], "ONX-E7001")
                    self.assertEqual(diag["data"]["file"], token)
                    self.assertIn(token, diag["message"]["en"])
                    for name in ("alpha", "beta", "x", "y"):
                        self.assertNotIn(
                            f" {name} ", diag["message"]["en"])


class Review50SixthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the sixth 5.0 review break."""

    # Break 6: a lowercase unquoted user name -- dict, binding,
    # field, variant or append -- embedded in a message chose
    # that word's fix-title family: assigning a dict value
    # (alias) got the dict fix, def f(mut binding: ...) in the
    # read-only advice got the pattern fix, x = field.copy()
    # in the loop-copy advice got the struct fix, match on a
    # append got the remove_at fix, struct field has no field
    # got the result-in-container fix, def f(variant: int) in
    # the missing-annotation advice got the enum fix.  The
    # embedded slots are stripped in _fix_family_text and the
    # read-only/alias family is matched before the
    # binding/import/dict/field/variant/append families; the
    # template's own prose still selects its family.
    NAMES = ("dict", "binding", "field", "variant", "append")
    COPY_FIX = "copy explicitly with .copy(), or declare the " \
               "parameter mut"

    def test_lowercase_unquoted_name_fix_families(self):
        # (message template, expected fix-title start or None
        # for the registry fix) for every name, every form.
        forms = [
            ("assigning a {n} value here would alias or "
             "silently copy it; write .copy() for an explicit "
             "copy / إسناد {n} مرفوض؛ اكتب .copy() للنسخ الصريح",
             self.COPY_FIX),
            ('"{n}" is a read-only parameter here; declare it '
             "mut to let this function change the caller value: "
             "def f(mut {n}: list[int]) / "
             '"{n}" للقراءة فقط؛ اكتب mut قبلها',
             self.COPY_FIX),
            ('"s" is a read-only parameter here; declare it '
             "mut to let this function change the caller value: "
             "def f(mut s: {n})",
             self.COPY_FIX),
            ('"{n}" is a loop copy, so changing it would not '
             "change the list; copy it to a variable first: "
             "x = {n}.copy()",
             self.COPY_FIX),
            ("match on a {n} is not supported; match an enum, "
             "a result, or a scalar, and use if for fields",
             "match an enum, a result or a scalar"),
            ('struct {n} has no field "nope"; its fields are: x',
             "give every field a type and a value"),
            ('enum {n} has no variant "nope"; '
             "its variants are: a",
             "write one variant per line"),
            ("a {n} has no field .nope; fields belong to "
             "structs, variants to enums (Enum.variant)",
             "give every field a type and a value"),
            ('parameter "{n}" needs a type: write '
             "def f({n}: int) (or float, bool, str, list[int], "
             "dict[str, int], result[int], or a struct/enum) / "
             'نوع الوسيط "{n}" إجباري؛ اكتب {n}: int',
             None),
            ("cannot convert {n} to int", None),
        ]
        for template, fix_start in forms:
            for name in self.NAMES:
                message = template.format(n=name)
                with self.subTest(message=message):
                    fix = onyx._fix_for_m3_message(message)
                    if fix_start is None:
                        self.assertIsNone(fix, message)
                    else:
                        self.assertIsNotNone(fix, message)
                        self.assertTrue(
                            fix[0].startswith(fix_start),
                            (message, fix))
        # The template's own prose words still select their
        # family: stripping slots must not strip the language.
        legit = [
            ('duplicate dict key "a"',
             "declare the type, e.g. d: dict[str, int]"),
            ("an empty dict needs a declared type, e.g. "
             "d: dict[str, int] = {}",
             "declare the type, e.g. d: dict[str, int]"),
            ('unqualified binding pattern "todo" on a Status '
             "would catch every variant, not just one case; "
             "write case Status.todo: for that variant",
             "name each case explicitly"),
            ('struct Task has no field "nope"; '
             "its fields are: title",
             "give every field a type and a value"),
            ('enum Status has no variant "nope"; '
             "its variants are: todo",
             "write one variant per line"),
            ("append takes exactly one argument",
             "use xs.remove_at(i) / d.remove(key)"),
            ('cannot find module "binding": no binding.onx '
             "next to this file",
             "import one local module by name"),
            ("match on a dict[str, int] is not supported; "
             "match an enum, a result, or a scalar, and use "
             "if for fields",
             "match an enum, a result or a scalar"),
        ]
        for message, fix_start in legit:
            with self.subTest(message=message):
                fix = onyx._fix_for_m3_message(message)
                self.assertIsNotNone(fix, message)
                self.assertTrue(fix[0].startswith(fix_start),
                                (message, fix))

    def test_lowercase_name_programs_end_to_end(self):
        # The six forms as programs, one breaking name each,
        # plus the enum-field and convert-append companions.
        # (source, code, fix en start, fix ar part)
        cases = [
            # 1: alias of a struct named dict.
            ("struct dict:\n    x: int\na = dict(x=1)\n"
             "b = a\nprint(b.x)\n",
             "ONX-E2004", self.COPY_FIX, "انسخ صراحة بـ.copy()"),
            # 2: read-only parameter named binding, mutated
            # by append.
            ("def f(binding: list[int]) -> int:\n"
             "    binding.append(1)\n    return 1\n"
             "xs: list[int] = [1]\nprint(f(xs))\n",
             "ONX-E1007", self.COPY_FIX, "انسخ صراحة بـ.copy()"),
            # 3: loop copy named field.
            ("rows: list[list[int]] = [[1]]\n"
             "for field in rows:\n    field[0] = 2\n"
             "print(1)\n",
             "ONX-E2004", self.COPY_FIX, "انسخ صراحة بـ.copy()"),
            # 4: match on a struct named append.
            ("struct append:\n    x: int\na = append(x=1)\n"
             "match a:\n    case _:\n        print(1)\n",
             "ONX-E1006", "match an enum, a result or a scalar",
             "طابِق enum أو result أو قيمة بسيطة"),
            # 5: struct named field, missing field.
            ("struct field:\n    x: int\na = field(x=1)\n"
             "print(a.nope)\n",
             "ONX-E2001", "give every field a type and a value",
             "ادّي كل حقل نوع وقيمة"),
            # 6: parameter named variant, no annotation.
            ("def f(variant) -> int:\n    return 1\n"
             "print(f(1))\n",
             "ONX-E1003", "annotate the type explicitly",
             "اكتب النوع صراحة"),
            # Companions: enum named field, convert append,
            # read-only parameter typed variant.
            ("enum field:\n    a\nprint(field.nope)\n",
             "ONX-E2001", "write one variant per line",
             "اكتب variant واحد في كل سطر"),
            ("struct append:\n    x: int\na = append(x=1)\n"
             "print(int(a))\n",
             "ONX-E1006",
             "use operands of the types this operation needs",
             "استعمل معاملات بالأنواع"),
            ("struct variant:\n    x: int\n"
             "def f(s: variant) -> int:\n    s.x = 2\n"
             "    return s.x\na = variant(x=1)\nprint(f(a))\n",
             "ONX-E1007", self.COPY_FIX, "انسخ صراحة بـ.copy()"),
        ]
        for source, code, fix_en, fix_ar in cases:
            with self.subTest(source=source):
                _tmp, _proc, envelope = self.diagnose(source)
                diag = envelope["diagnostics"][0]
                self.assertEqual(diag["code"], code, source)
                title = diag["fix"]["title"]
                self.assertTrue(title["en"].startswith(fix_en),
                                (source, title))
                self.assertIn(fix_ar, title["ar"], source)


class Review50SeventhTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the seventh 5.0 review breaks."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    def assert_differential(self, zebra, trapped, code,
                            zebra_files=None, trapped_files=None):
        """The trapped name/key changes nothing but the name in
        the message: same code, category and fix titles as the
        innocent zebra form."""
        z = self.diag(zebra, zebra_files)
        t = self.diag(trapped, trapped_files)
        for diag, source in ((z, zebra), (t, trapped)):
            self.assertEqual(diag["code"], code, source)
        self.assertEqual(t["category"], z["category"], trapped)
        self.assertEqual(t["fix"]["title"], z["fix"]["title"],
                         trapped)
        return z, t

    # Break 1: err() selected the ui/depth/surrogate fix
    # family by raw substring scan of the message, so a user
    # name "surrogate" (quoted, or unquoted in an expected-
    # type slot) and dict keys spelled "nested too deeply" /
    # "ui block" / "ui code" hijacked that family: undefined
    # "surrogate" got the ui state fix, a duplicate "ui
    # block" key got the ui duplicate fix instead of the dict
    # fix.  The family now comes from the caller's explicit
    # hint="ui"/"nested"/"surrogate", never from message text.
    def test_surrogate_name_and_phrase_keys_differential(self):
        # Quoted name: undefined variable.
        z, t = self.assert_differential(
            "print(zebra)\n", "print(surrogate)\n", "ONX-E2001")
        self.assertIn('undefined variable "surrogate"',
                      t["message"]["en"])
        self.assertTrue(z["fix"]["title"]["en"].startswith(
            "define it first"))
        # Unquoted name in the expected-type slot (no slot
        # stripping covers "expected <type>", so this is the
        # case that rules out strip-before-scan alone).
        self.assert_differential(
            "struct zebra:\n    x: int\n"
            "def f(a: zebra) -> int:\n    return 1\n"
            "print(f(1))\n",
            "struct surrogate:\n    x: int\n"
            "def f(a: surrogate) -> int:\n    return 1\n"
            "print(f(1))\n",
            "ONX-E1001")
        # Phrase dict keys: duplicate key is a dict error with
        # the dict fix, whatever the key spells.
        zebra_key = 'd = {"zebra": 1, "zebra": 2}\nprint(1)\n'
        for key in ("surrogate", "nested too deeply",
                    "ui block", "ui code"):
            with self.subTest(key=key):
                _z, t = self.assert_differential(
                    zebra_key,
                    'd = {"%s": 1, "%s": 2}\nprint(1)\n'
                    % (key, key),
                    "ONX-E1008")
                self.assertIn("duplicate dict key '%s'" % key,
                              t["message"]["en"])
                self.assertTrue(
                    t["fix"]["title"]["en"].startswith(
                        "declare the type"), t["fix"]["title"])

    # Break 2: the E2002 rule's bare "clashes with" fired on
    # a user type named clashes in a compare slot ("cannot
    # compare clashes with int" / "comparing a clashes with
    # a list[int]"), turning a type error E1006 into a
    # redeclaration E2002 with the rename fix.  The phrase is
    # now constrained to its import context; the genuine
    # imported-name clash stays E5003.
    def test_clashes_name_differential(self):
        for tail in ("print(a < 1)\n", "print(a < [1])\n"):
            with self.subTest(tail=tail):
                _z, t = self.assert_differential(
                    "struct zebra:\n    x: int\n"
                    "a = zebra(x=1)\n" + tail,
                    "struct clashes:\n    x: int\n"
                    "a = clashes(x=1)\n" + tail,
                    "ONX-E1006")
                self.assertIn("clashes with", t["message"]["en"])
        self.assertEqual(
            diagnostics.classify("cannot compare clashes with int"),
            "ONX-E1006")
        self.assertEqual(
            diagnostics.classify(
                'imported name "clashes" clashes with a '
                "definition in this file"),
            "ONX-E5003")
        # Genuine import clash, zebra and clashes alike.
        for name in ("zebra", "clashes"):
            with self.subTest(name=name):
                diag = self.diag(
                    "from helper import %s\n"
                    "def %s() -> int:\n    return 2\n"
                    "print(%s())\n" % (name, name, name),
                    {"helper.onx":
                     "def %s() -> int:\n    return 1\n" % name})
                self.assertEqual(diag["code"], "ONX-E5003")
                self.assertTrue(
                    diag["fix"]["title"]["en"].startswith(
                        "alias the imported name with as"),
                    diag["fix"]["title"])

    # The genuine families keep their code and fix through
    # the explicit hint: lone surrogate and nesting depth in
    # the main file and an imported module, a nested type
    # annotation, and every ui-block rejection err() used to
    # divert by substring (imported ui module, milestone-3
    # construct in a ui file, top-level code, main()).
    def test_genuine_ui_nested_surrogate_keep_fix(self):
        ui_head = ('ui App:\n    window title="Hi"\n'
                   '    text "hi"\n')
        cases = [
            ('x = "\\ud800"\nprint(x)\n', None,
             "ONX-E0004", "remove the surrogate escape"),
            ("import helper\nprint(helper.v())\n",
             {"helper.onx": 'def v() -> int:\n'
                            '    x = "\\ud800"\n'
                            "    return 1\n"},
             "ONX-E0004", "remove the surrogate escape"),
            ("x: " + "list[" * 10 + "int" + "]" * 10
             + " = []\nprint(1)\n", None,
             "ONX-E0006",
             "split it into smaller steps or reduce the nesting"),
            ("x = " + "1 + " * 5000 + "1\nprint(x)\n", None,
             "ONX-E0006",
             "split it into smaller steps or reduce the nesting"),
            ("import helper\nprint(helper.v())\n",
             {"helper.onx": "def v() -> int:\n    return "
                            + "1 + " * 5000 + "1\n"},
             "ONX-E0006",
             "split it into smaller steps or reduce the nesting"),
            ("import helper\nprint(helper.v())\n",
             {"helper.onx": ui_head
                            + "def v() -> int:\n    return 1\n"},
             "ONX-E5004", "check the ui block syntax"),
            (ui_head + "struct Task:\n    title: str\n", None,
             "ONX-E6005", "check the ui block syntax"),
            (ui_head + "print(1)\n", None,
             "ONX-E6005", "check the ui block syntax"),
            (ui_head + "def main() -> int:\n    return 1\n",
             None, "ONX-E6005", "check the ui block syntax"),
        ]
        for source, files, code, fix_start in cases:
            with self.subTest(source=source[:60], code=code):
                diag = self.diag(source, files)
                self.assertEqual(diag["code"], code, source[:60])
                self.assertTrue(
                    diag["fix"]["title"]["en"].startswith(
                        fix_start),
                    (source[:60], diag["fix"]["title"]))


class Review50EighthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the eighth 5.0 review breaks."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    def assert_differential(self, zebra, trapped, code):
        """The trapped name/key changes nothing but the name in
        the message: same code, category and fix titles as the
        innocent zebra form."""
        z = self.diag(zebra)
        t = self.diag(trapped)
        for diag, source in ((z, zebra), (t, trapped)):
            self.assertEqual(diag["code"], code, source)
        self.assertEqual(t["category"], z["category"], trapped)
        self.assertEqual(t["fix"]["title"], z["fix"]["title"],
                         trapped)
        return z, t

    # Break 1: a type named discarded/exhaustive/arithmetic in
    # an unquoted type slot hijacked the code -- '"p" is
    # discarded' (mut enum parameter) became E4001, 'not
    # exhaustive' (dict key type) E4002, 'expected arithmetic,
    # got int' E1006.  _classify_text strips the type slots
    # (compound spellings keep their head: result[X]) and the
    # three rules are constrained to their template context
    # (discarded; an error value / is not exhaustive /
    # arithmetic needs numbers|on bool).  The genuine forms
    # keep their code.
    def test_type_name_discarded_exhaustive_arithmetic(self):
        forms = [
            ("enum {n}:\n    a\n"
             "def f(mut p: {n}) -> int:\n    return 1\n"
             "print(1)\n", "discarded", "ONX-E1007"),
            ("enum {n}:\n    a\nd = {{{n}.a: 1}}\nprint(1)\n",
             "exhaustive", "ONX-E1008"),
            ("struct {n}:\n    x: int\n"
             "def f(a: {n}) -> int:\n    return 1\n"
             "print(f(1))\n", "arithmetic", "ONX-E1001"),
        ]
        for template, name, code in forms:
            with self.subTest(name=name):
                _z, t = self.assert_differential(
                    template.format(n="zebra"),
                    template.format(n=name), code)
                self.assertIn(name, t["message"]["en"])
        # The genuine families keep code and fix, the trapped
        # name included where it is the real subject.
        genuine = [
            ("def f() -> result[int]:\n    return ok(1)\n"
             "f()\nprint(1)\n", "ONX-E4001",
             "handle the result on every path"),
            ("enum exhaustive:\n    a\n    b\n"
             "x = exhaustive.a\nmatch x:\n"
             "    case exhaustive.a:\n        print(1)\n",
             "ONX-E4002", "name each case explicitly"),
            ("struct arithmetic:\n    x: int\n"
             "a = arithmetic(x=1)\nprint(a + 1)\n",
             "ONX-E1006", "use operands of the types"),
        ]
        for source, code, fix_start in genuine:
            with self.subTest(source=source):
                diag = self.diag(source)
                self.assertEqual(diag["code"], code, source)
                self.assertTrue(
                    diag["fix"]["title"]["en"].startswith(
                        fix_start),
                    (source, diag["fix"]["title"]))
        self.assertEqual(
            diagnostics.classify(
                'mut is only for list, dict or struct '
                'parameters; "p" is discarded'),
            "ONX-E1007")
        self.assertEqual(
            diagnostics.classify(
                "a dict key must be int, str or bool, "
                "not exhaustive"),
            "ONX-E1008")
        self.assertEqual(
            diagnostics.classify(
                "type mismatch: expected arithmetic, got int"),
            "ONX-E1001")
        # "body" after struct/enum is prose, not a name slot:
        # stripping it lost the E1008 struct/enum-body family.
        self.assertEqual(
            diagnostics.classify(
                "a struct body is one field per line: "
                "title: str"),
            "ONX-E1008")
        self.assertEqual(
            diagnostics.classify(
                "an enum body is one variant per line"),
            "ONX-E1008")

    # Break 2: three unquoted slots in _fix_family_text let a
    # lowercase name pick the fix family -- 'found dict and
    # int' (list element), 'def dict(...)' (cannot-infer
    # advice), 'use a variant like dict.a' / 'like zebra.dict'
    # (enum or variant name).  Each slot is stripped by its
    # template anchor; the template prose still selects its
    # family.
    NAMES = ("dict", "binding", "field", "variant", "append")

    def test_fix_slots_found_def_like_differential(self):
        forms = [
            ("struct {n}:\n    x: int\n"
             "xs = [{n}(x=1), 1]\nprint(1)\n", "ONX-E1008"),
            ("def {n}(x: int):\n    return {n}(x)\n"
             "print(1)\n", "ONX-E1003"),
            ("enum {n}:\n    a\nprint({n}())\n", "ONX-E2001"),
            ("enum zebra:\n    {n}\nprint(zebra())\n",
             "ONX-E2001"),
        ]
        for template, code in forms:
            zebra = template.format(n="zebra")
            for name in self.NAMES:
                with self.subTest(template=template, name=name):
                    self.assert_differential(
                        zebra, template.format(n=name), code)
        # The template's own prose still selects its family.
        legit = [
            ('duplicate dict key "a"',
             "declare the type, e.g. d: dict[str, int]"),
            ('enum Status has no variant "nope"; '
             "its variants are: todo",
             "write one variant per line"),
            ("a list must hold one type; found zebra and int",
             None),
        ]
        for message, fix_start in legit:
            with self.subTest(message=message):
                fix = onyx._fix_for_m3_message(message)
                if fix_start is None:
                    self.assertIsNone(fix, message)
                else:
                    self.assertIsNotNone(fix, message)
                    self.assertTrue(fix[0].startswith(fix_start),
                                    (message, fix))

    # Break 3: a phrase inside a user literal injected
    # data.expected/actual -- a duplicate dict key spelled
    # 'expected int, got str' reported expected=int,
    # actual=str.  _extract_data masks every quoted literal
    # before all its extractors (expected/actual, module,
    # function, contract, counterexample, call_line, missing,
    # name) and resolves genuine quoted names back, so the
    # template's own quoted name/module still land in data.
    def test_literal_phrase_does_not_inject_data(self):
        zebra_key = 'd = {"zebra": 1, "zebra": 2}\nprint(1)\n'
        z = self.diag(zebra_key)
        self.assertEqual(set(z["data"]), {"detail"})
        for key in ("expected int, got str",
                    'module "evil" has no "nope"',
                    "call at line 9",
                    "missing: a, b"):
            with self.subTest(key=key):
                source = ("d = {'%s': 1, '%s': 2}\nprint(1)\n"
                          % (key, key))
                t = self.diag(source)
                self.assertEqual(t["code"], z["code"], source)
                self.assertEqual(t["fix"]["title"],
                                 z["fix"]["title"], source)
                self.assertEqual(set(t["data"]), {"detail"},
                                 source)
                self.assertIn(key, t["message"]["en"])
        # Every extractor, at message level: the phrase inside
        # the literal injects nothing, whatever code asks.
        trapped = ("duplicate dict key 'expected int, got str "
                   "module \"evil\" has no \"nope\" call at "
                   "line 9 missing: a, b' in one literal")
        for code in ("ONX-E1008", "ONX-E5003", "ONX-E3002",
                     "ONX-E4002", "ONX-E2001"):
            with self.subTest(code=code):
                data = diagnostics._extract_data(
                    code, trapped, None)
                self.assertEqual(set(data), {"detail"}, code)
        # Genuine extraction still works: expected/actual from
        # a real mismatch, module/name from the template's
        # quoted slots, contract/counterexample/call_line with
        # a literal phrase inside the contract itself.
        data = diagnostics._extract_data(
            "ONX-E1001",
            "type mismatch: expected zebra, got int", None)
        self.assertEqual(data["expected"], "zebra")
        self.assertEqual(data["actual"], "int")
        data = diagnostics._extract_data(
            "ONX-E5003",
            'module "helper" has no "nope"; it defines: value',
            None)
        self.assertEqual(data["module"], "helper")
        self.assertEqual(data["name"], "nope")
        data = diagnostics._extract_data(
            "ONX-E3002",
            'contract broken: requires s == "in function" '
            'in function "f"; counterexample: '
            's="call at line 9" (verified); call at line 3',
            None)
        self.assertEqual(data["function"], "f")
        self.assertEqual(data["contract"], 's == "in function"')
        self.assertEqual(data["counterexample"],
                         's="call at line 9"')
        self.assertEqual(data["call_line"], 3)

    # Note: the mut/for/copy fix titles were the dict family
    # even with an innocent zebra type, because each template
    # names dict in its own prose ('mut is only for list,
    # dict or struct', 'for can iterate over ..., or dict
    # keys', 'copy() is for list/dict/struct/result values').
    # Each now has its own family before dict, trapped type
    # name or zebra alike.
    def test_mut_for_copy_fix_titles(self):
        cases = [
            ("enum {n}:\n    a\n"
             "def f(mut p: {n}) -> int:\n    return 1\n"
             "print(1)\n", "ONX-E1007",
             "remove mut, or change the parameter type",
             "شيل mut"),
            ("struct {n}:\n    x: int\na = {n}(x=1)\n"
             "for i in a:\n    print(i)\n", "ONX-E1006",
             "iterate over range(...), a list, or dict keys",
             "كرّر على range(...)"),
            ("enum {n}:\n    a\nx = {n}.a.copy()\nprint(1)\n",
             "ONX-E1006",
             "copy only a list, dict, struct or result value",
             "انسخ قيمة list"),
        ]
        for template, code, fix_en, fix_ar in cases:
            for name in ("zebra", "dict"):
                with self.subTest(template=template, name=name):
                    diag = self.diag(template.format(n=name))
                    self.assertEqual(diag["code"], code)
                    title = diag["fix"]["title"]
                    self.assertTrue(
                        title["en"].startswith(fix_en), title)
                    self.assertIn(fix_ar, title["ar"], title)
                    self.assertFalse(
                        title["en"].startswith(
                            "declare the type"), title)


class Review50NinthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the ninth 5.0 review breaks."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    # Break 1: a type name containing "__" was displayed with
    # a dot (struct x__y reported as expected x.y), because
    # disp_type guessed every "__" was import mangling.  The
    # encoded type now carries the display name recorded where
    # mangling happens: a local name is copied exactly as
    # written, an imported one as module.Name (its own "__"
    # intact), and a local x__y clashing with an imported x.y
    # -- one internal name for two source names -- is an
    # explicit duplicate naming both as written.
    def test_type_name_double_underscore_display(self):
        cases = [
            ("struct x__y:\n    a: int\n"
             "def f(p: x__y) -> int:\n    return 1\n"
             "print(f(1))\n", None, "x__y"),
            ("enum x__y:\n    a\n"
             "def f(p: x__y) -> int:\n    return 1\n"
             "print(f(1))\n", None, "x__y"),
            ("struct x__y:\n    a: int\n"
             "def f(p: list[x__y]) -> int:\n    return 1\n"
             "print(f(1))\n", None, "list[x__y]"),
            ("import helper\n"
             "def f(p: helper.Item) -> int:\n    return 1\n"
             "print(f(1))\n",
             {"helper.onx": "struct Item:\n    a: int\n"},
             "helper.Item"),
            ("import helper\n"
             "def f(p: helper.x__y) -> int:\n    return 1\n"
             "print(f(1))\n",
             {"helper.onx": "struct x__y:\n    a: int\n"},
             "helper.x__y"),
            ("import my__mod\n"
             "def f(p: my__mod.Item) -> int:\n    return 1\n"
             "print(f(1))\n",
             {"my__mod.onx": "struct Item:\n    a: int\n"},
             "my__mod.Item"),
        ]
        for source, files, expected in cases:
            with self.subTest(expected=expected):
                diag = self.diag(source, files)
                self.assertEqual(diag["code"], "ONX-E1001", source)
                self.assertEqual(diag["data"]["expected"], expected)
                self.assertEqual(diag["data"]["actual"], "int")
                self.assertIn("expected " + expected + ", got int",
                              diag["message"]["en"])
        # The same spelling in the other type-name slots.
        diag = self.diag("enum x__y:\n    a\nx = x__y.nope\n"
                         "print(1)\n")
        self.assertIn("enum x__y has no variant",
                      diag["message"]["en"])
        diag = self.diag("struct x__y:\n    a: int\n"
                         "a = x__y()\nprint(1)\n")
        self.assertIn("x__y(...) takes 1 field value(s)",
                      diag["message"]["en"])
        # A valid program using both spellings still builds:
        # annotation, construction and inference agree on the
        # encoded type.
        for source, files in [
                ("struct x__y:\n    a: int\n"
                 "enum e__f:\n    a\n"
                 "def f(p: x__y) -> e__f:\n    return e__f.a\n"
                 "print(f(x__y(a=1)))\n", None),
                ("import helper\n"
                 "def f(p: helper.x__y) -> int:\n"
                 "    return p.a\n"
                 "print(f(helper.x__y(a=1)))\n",
                 {"helper.onx": "struct x__y:\n    a: int\n"})]:
            _tmp, proc, envelope = self.diagnose(source, files)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(envelope["ok"], envelope)
        # Local x__y vs imported x.y: one internal name, two
        # source names -- explicit, both copied as written.
        diag = self.diag(
            "import x\nstruct x__y:\n    a: int\nprint(1)\n",
            {"x.onx": "struct y:\n    a: int\n"})
        self.assertEqual(diag["code"], "ONX-E2002")
        self.assertEqual(diag["data"]["name"], "x__y")
        self.assertIn('"x__y" and "x.y"', diag["message"]["en"])
        # The verifier's spelling of the same types agrees.
        self.assertEqual(onyx.disp_type("struct:x__y"), "x__y")
        self.assertEqual(
            onyx.verifier._disp_type(
                "struct:helper.x__y\x1fhelper__x__y"),
            "helper.x__y")

    # Break 2: a literal starting with " / عربي" broke the
    # bilingual split and data.detail/name.  repr spells the
    # dict key ' / عربي' (single quotes, content starting with
    # a space); the opening quote was read as a lone quote mark
    # because a space follows it, so the " / " inside the
    # user's literal became the bilingual separator and the
    # English half (hence data.detail) was truncated at the
    # quote.  The template's quote pair defines the literal
    # whatever its content starts with; the split is on the
    # template, never on user content.
    def test_literal_starting_space_slash_arabic(self):
        for key in (" / عربي", "  / عربي", "/ عربي",
                    " / عربي / more text here"):
            with self.subTest(key=key):
                source = ('d = {"%s": 1, "%s": 2}\nprint(d)\n'
                          % (key, key))
                diag = self.diag(source)
                self.assertEqual(diag["code"], "ONX-E1008", source)
                expected_en = ("duplicate dict key '%s' in one "
                               "literal; keep one entry" % key)
                self.assertEqual(diag["message"]["en"], expected_en)
                self.assertEqual(diag["data"]["detail"],
                                 expected_en)
                self.assertFalse(
                    diag["message"]["ar"].startswith("عربي"),
                    diag["message"])
        # A trapped phrase after the leading space injects no
        # data either: masking sees the whole literal.
        key = " expected int, got str / عربي"
        diag = self.diag('d = {"%s": 1, "%s": 2}\nprint(d)\n'
                         % (key, key))
        self.assertEqual(set(diag["data"]), {"detail"})
        self.assertIn(key, diag["message"]["en"])
        # The name slot: a test name starting the same way is
        # copied whole into data.name.
        diag = self.diag(
            'test " / عربي":\n    assert 1 == 1\n'
            'test " / عربي":\n    assert 1 == 1\nprint(1)\n')
        self.assertEqual(diag["data"]["name"], " / عربي")
        self.assertEqual(
            diag["message"]["en"],
            'syntax error: duplicate test name " / عربي"')
        # Message level: the template separator after the
        # literal is the split; an apostrophe in prose and one
        # inside the literal are not quote delimiters.
        en, ar = diagnostics._split_bilingual(
            "duplicate dict key ' / عربي' in one literal "
            "/ مفتاح مكرر في نفس الـliteral")
        self.assertEqual(
            en, "duplicate dict key ' / عربي' in one literal")
        self.assertEqual(ar, "مفتاح مكرر في نفس الـliteral")
        en, ar = diagnostics._split_bilingual(
            "duplicate dict key ' / caller's عربي' in one "
            "literal; keep one entry")
        self.assertIsNone(ar)
        self.assertIn("caller's عربي", en)
        en, ar = diagnostics._split_bilingual(
            "caller's struct is wrong / بنية المستدعي غلط")
        self.assertEqual(en, "caller's struct is wrong")
        self.assertEqual(ar, "بنية المستدعي غلط")
        # Path scrubbing likewise never rewrites inside the
        # literal, leading space or not.
        self.assertEqual(
            onyx._scrub_paths(
                "duplicate dict key ' /tmp/x/proj/secret' "
                "in one literal",
                [("/tmp/x/proj", "")]),
            "duplicate dict key ' /tmp/x/proj/secret' "
            "in one literal")

    # Break 3: a reserved field/variant named result took the
    # struct-field / enum-variant fix family ("give every
    # field a type...", "write one variant per line...").
    # A reserved name is its own family in whatever slot it
    # sits: choose a different name.  A type or field merely
    # named "reserved" keeps its own family's fix.
    def test_reserved_field_variant_result_fix(self):
        for source in ("struct S:\n    result: int\nprint(1)\n",
                       "enum E:\n    result\nprint(1)\n",
                       "struct S:\n    print: int\nprint(1)\n",
                       "enum E:\n    type\nprint(1)\n"):
            with self.subTest(source=source):
                diag = self.diag(source)
                self.assertEqual(diag["code"], "ONX-E2003", source)
                self.assertEqual(
                    diag["fix"]["title"],
                    {"en": "choose a different name",
                     "ar": "اختار اسمًا تاني"})
        self.assertEqual(
            self.diag("struct S:\n    result: int\n"
                      "print(1)\n")["data"]["name"], "result")
        # Not hijacked by the word itself: a struct named
        # reserved aliased whole keeps the copy fix (printing
        # it whole is legal since Claude fix 4), and a
        # duplicate field named reserved keeps the struct
        # family.
        diag = self.diag("struct reserved:\n    x: int\n"
                         "a = reserved(x=1)\nb = a\nprint(1)\n")
        self.assertNotEqual(diag["fix"]["title"]["en"],
                            "choose a different name")
        diag = self.diag("struct S:\n    reserved: int\n"
                         "    reserved: int\nprint(1)\n")
        self.assertEqual(diag["code"], "ONX-E2002")
        self.assertNotEqual(diag["fix"]["title"]["en"],
                            "choose a different name")

    # Break 4: a type name with Arabic diacritics (نيّات, the
    # shadda is a combining mark) dropped data.expected/
    # actual -- validating with [\w.]+ rejected the name, and
    # scanning the actual type with isalnum truncated it at
    # the first mark (ني).  Combining marks are identifier
    # characters, as in the frontend; the name is copied whole
    # in plain, compound and qualified spellings.
    def test_diacritic_type_expected_actual(self):
        cases = [
            ("struct نيّات:\n    a: int\n"
             "def f(p: نيّات) -> int:\n    return 1\n"
             "print(f(1))\n", None, "نيّات", "int"),
            ("struct نيّات:\n    a: int\n"
             "def f(p: int) -> int:\n    return 1\n"
             "a = نيّات(a=1)\nprint(f(a))\n",
             None, "int", "نيّات"),
            ("struct مُحَمَّد:\n    a: int\n"
             "def f(p: list[مُحَمَّد]) -> int:\n"
             "    return 1\nprint(f(1))\n",
             None, "list[مُحَمَّد]", "int"),
            ("struct نيّات:\n    a: int\n"
             "def f(p: dict[str, نيّات]) -> int:\n"
             "    return 1\nprint(f(1))\n",
             None, "dict[str, نيّات]", "int"),
            ("import helper\n"
             "def f(p: helper.نيّات) -> int:\n    return 1\n"
             "print(f(1))\n",
             {"helper.onx": "struct نيّات:\n    a: int\n"},
             "helper.نيّات", "int"),
        ]
        for source, files, expected, actual in cases:
            with self.subTest(expected=expected, actual=actual):
                diag = self.diag(source, files)
                self.assertEqual(diag["code"], "ONX-E1001", source)
                self.assertEqual(diag["data"]["expected"],
                                 expected)
                self.assertEqual(diag["data"]["actual"], actual)
        # Missing-case names with diacritics survive whole too.
        diag = self.diag(
            "enum نيّات:\n    أ\n    ب\n"
            "x = نيّات.أ\nmatch x:\n"
            "    case نيّات.أ:\n        print(1)\n")
        self.assertEqual(diag["code"], "ONX-E4002")
        self.assertEqual(diag["data"]["missing"], ["نيّات.ب"])
        # Message level: prose is still not a type spelling.
        self.assertEqual(
            diagnostics._expected_actual(
                "type mismatch: expected نيّات, got list[نيّات]"),
            ("نيّات", "list[نيّات]"))
        self.assertIsNone(diagnostics._expected_actual(
            "expected a dict key, got int"))


class Review50TenthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the tenth 5.0 review breaks."""

    def diag(self, source, files=None, argv=None):
        _tmp, _proc, envelope = self.diagnose(source, files, argv)
        return envelope["diagnostics"][0]

    # Break 1: a test name containing a double quote followed
    # by " / " + Arabic truncated the message and corrupted
    # data: inserted raw into test "{name}", the inner quote
    # ended the quoted span early, so the " / " inside the name
    # posed as the bilingual separator -- message.en (hence
    # data.detail) stopped at the quote, message.ar started
    # inside the name, and data.name kept only the part before
    # it.  The name is now escaped at every insertion into a
    # message template (duplicate, return, exit, first
    # incomplete test) and unescaped back to the exact name in
    # data.name.
    def test_test_name_quote_slash_arabic(self):
        name = 'a" / عربي كلام كثير هنا للتجربة'
        spelled = '"a\\" / عربي كلام كثير هنا للتجربة"'
        header = 'test "a\\" / عربي كلام كثير هنا للتجربة":\n'
        cases = [
            (header + "    assert 1 == 1\n" + header
             + "    assert 1 == 1\nprint(1)\n",
             "ONX-E2002",
             "syntax error: duplicate test name " + spelled),
            (header + "    return\nprint(1)\n",
             "ONX-E1005",
             "return is not allowed inside embedded test "
             + spelled + ": returning early would silently "
             "skip the asserts after it; a test ends by "
             "falling off its end"),
            (header + "    exit(0)\nprint(1)\n",
             "ONX-E2007",
             "exit() is not allowed inside embedded test "
             + spelled + ": exiting the test runner early "
             "would skip the remaining mandatory tests "
             "silently, so no test may end the process"),
        ]
        for source, code, expected_en in cases:
            with self.subTest(code=code):
                diag = self.diag(source)
                self.assertEqual(diag["code"], code, source)
                self.assertEqual(diag["message"]["en"],
                                 expected_en)
                self.assertEqual(diag["data"]["detail"],
                                 expected_en)
                self.assertEqual(diag["data"]["name"], name)
                self.assertFalse(
                    diag["message"]["ar"].startswith("عربي"),
                    diag["message"])
        # The Arabic halves of return/exit carry the same
        # escaped name, whole, after their own template text.
        diag = self.diag(header + "    return\nprint(1)\n")
        self.assertIn(spelled, diag["message"]["ar"])
        # Same family: a trailing backslash (which escaped the
        # template's closing quote), an actual newline and the
        # masking placeholder characters in the name all stay
        # one literal, with data.name exact.
        for spelled_source, exact in (
                ('test "a\\\\":\n', "a\\"),
                ('test "a\\n / عربي كلام كثير":\n',
                 "a\n / عربي كلام كثير"),
                ('test "a\\x01\\x02 / عربي كلام كثير":\n',
                 "a\x01\x02 / عربي كلام كثير")):
            with self.subTest(name=exact):
                diag = self.diag(
                    spelled_source + "    assert 1 == 1\n"
                    + spelled_source
                    + "    assert 1 == 1\nprint(1)\n")
                self.assertEqual(diag["code"], "ONX-E2002")
                self.assertEqual(diag["data"]["name"], exact)
                self.assertEqual(diag["data"]["detail"],
                                 diag["message"]["en"])
                self.assertFalse(
                    diag["message"]["ar"].startswith("عربي"),
                    diag["message"])
        # First incomplete test in the embedded-test failure:
        # the whole English message survives the name.
        diag = self.diag(
            header + "    assert 1 == 2\nprint(1)\n",
            argv=["test", "--format", "json", "main.onx"])
        self.assertEqual(diag["code"], "ONX-E7201")
        self.assertIn("first test that did not complete: "
                      + spelled, diag["message"]["en"])
        self.assertTrue(diag["message"]["en"].endswith(
            "every declared test must run and pass"),
            diag["message"])
        self.assertFalse(
            diag["message"]["ar"].startswith("عربي"),
            diag["message"])

    # Break 2: a name over 80 chars fell out of data.name
    # silently in the generic quoted fallback (duplicate test
    # name and the embedded-test templates reach data.name
    # through it).  The cap is gone and the test-name shapes
    # are claimed specifically, so a long name lands whole.
    def test_long_name_data_name(self):
        long_name = "x" * 100
        header = 'test "%s":\n' % long_name
        cases = [
            (header + "    assert 1 == 1\n" + header
             + "    assert 1 == 1\nprint(1)\n", "ONX-E2002"),
            (header + "    return\nprint(1)\n", "ONX-E1005"),
            (header + "    exit(0)\nprint(1)\n", "ONX-E2007"),
        ]
        for source, code in cases:
            with self.subTest(code=code):
                diag = self.diag(source)
                self.assertEqual(diag["code"], code, source)
                self.assertEqual(diag["data"]["name"], long_name)
        # Boundary and the generic fallback itself: 80 and 81
        # chars both land, and a long first quoted token is
        # the name, not a shorter quoted token after it.
        for length in (80, 81, 200):
            name = "y" * length
            diag = diagnostics.make_diagnostic(
                '"%s" is already a function name' % name)
            self.assertEqual(diag.data["name"], name)
        long_name = "z" * 100
        diag = diagnostics.make_diagnostic(
            '"%s" is already a function name; "short" '
            "is taken" % long_name)
        self.assertEqual(diag.data["name"], long_name)


class Review50EleventhTest(_DiagnoseMixin, unittest.TestCase):
    def test_windows_stripped_path_components(self):
        # Run 90: Win32 strips trailing dots/spaces per
        # component when opening, so the output pre-check
        # judges existence on the stripped spelling.
        strip = onyx._windows_stripped_path
        sep = os.sep
        self.assertEqual(
            strip("outdir " + sep + "x"),
            "outdir" + sep + "x")
        self.assertEqual(
            strip("a." + sep + "b " + sep + "c.. "),
            sep.join(["a", "b", "c"]))
        # Navigation components are never cut.
        self.assertEqual(
            strip(".." + sep + "." + sep + "x "),
            sep.join(["..", ".", "x"]))

    def test_read_source_windows_stripped_spelling(self):
        # Run 98: the source spelling "outdir / <trap>"
        # (trailing space on an intermediate component)
        # answered "file not found" on Windows for an
        # existing directory, while the build output
        # pre-check on the same spelling correctly named
        # it a directory -- read_source judged existence
        # on the unstripped spelling Win32 stat/open does
        # not resolve.  It now judges (and reads) the
        # stripped spelling, like the output check, while
        # the diagnostic keeps the user's spelling.
        # Simulated on any platform by naming os.name
        # "nt" for the call: on POSIX the unstripped
        # spelling genuinely does not exist, so this
        # fails without the fix everywhere.
        from unittest import mock
        with tempfile.TemporaryDirectory() as base:
            os.makedirs(os.path.join(base, "outdir", " lead"))
            with open(os.path.join(base, "outdir", "main.onx"),
                      "w", encoding="utf-8") as f:
                f.write("print(1)\n")
            spelled_dir = os.path.join(
                base, "outdir ", " lead")
            spelled_file = os.path.join(
                base, "outdir ", "main.onx")
            with mock.patch.object(os, "name", "nt"):
                with self.assertRaises(
                        onyx.OnyxError) as caught:
                    onyx.read_source(spelled_dir)
                self.assertEqual(
                    caught.exception.code, "ONX-E7001")
                message = str(caught.exception)
                self.assertIn(
                    "is not a regular file", message)
                # Run 106: the path slot is quote_literal,
                # which doubles every backslash, so on
                # Windows the message really carries
                # 'outdir \\ lead"' (two backslash bytes)
                # and expecting one sep byte failed there
                # while passing on POSIX.  Assert the exact
                # quoted slot -- the user's spelling, the
                # trailing space on "outdir " and the
                # leading space on " lead" included -- in
                # the form the product contract defines,
                # plus the two spaced components on their
                # own, so no escaping representation can
                # make this brittle again.
                self.assertEqual(
                    diagnostics.quote_literal(
                        "outdir \\ lead"),
                    '"outdir \\\\ lead"')
                self.assertIn(
                    diagnostics.quote_literal(spelled_dir),
                    message)
                self.assertIn("outdir ", message)
                self.assertIn(" lead", message)
                self.assertEqual(
                    onyx.read_source(spelled_file),
                    "print(1)\n")
                with self.assertRaises(FileNotFoundError):
                    onyx.read_source(os.path.join(
                        base, "outdir ", "missing.onx"))
    """Durable cases for the eleventh 5.0 review breaks."""

    def diag(self, source, files=None, argv=None):
        _tmp, _proc, envelope = self.diagnose(source, files, argv)
        return envelope["diagnostics"][0]

    # Break 1: the internal helper__zebra leaked into the
    # arity, undefined-variable and assign templates (and
    # data.name, extracted from the message).  Every template
    # that can name an imported definition now displays it as
    # written in the source -- helper.zebra -- however it was
    # reached (qualified, from-import, or module alias).
    def test_imported_name_display_all_templates(self):
        helper = {"helper.onx":
                  "def zebra(x: int) -> int:\n    return x\n"
                  "struct Item:\n    a: int\n"
                  "enum E:\n    a\n    b\n"}
        cases = [
            # arity (qualified, from-import, alias)
            ("import helper\nprint(helper.zebra(1, 2))\n",
             "ONX-E1004",
             '"helper.zebra" takes 1 argument(s), got 2',
             "helper.zebra"),
            ("from helper import zebra\nprint(zebra(1, 2))\n",
             "ONX-E1004",
             '"helper.zebra" takes 1 argument(s), got 2',
             "helper.zebra"),
            ("import helper as h\nprint(h.zebra(1, 2))\n",
             "ONX-E1004",
             '"helper.zebra" takes 1 argument(s), got 2',
             "helper.zebra"),
            # undefined: a definition used as a value
            ("import helper\nprint(helper.zebra)\n",
             "ONX-E2001", 'undefined variable "helper.zebra"',
             "helper.zebra"),
            ("import helper\nprint(helper.Item)\n",
             "ONX-E2001", 'undefined variable "helper.Item"',
             "helper.Item"),
            ("from helper import zebra\nprint(zebra)\n",
             "ONX-E2001", 'undefined variable "helper.zebra"',
             "helper.zebra"),
            # assign: plain, annotated, augmented, for, match
            ("import helper\nhelper.zebra = 1\nprint(1)\n",
             "ONX-E2002",
             '"helper.zebra" is already a function name',
             "helper.zebra"),
            ("import helper\nhelper.zebra: int = 1\nprint(1)\n",
             "ONX-E2002",
             '"helper.zebra" is already a function name',
             "helper.zebra"),
            ("import helper\nhelper.zebra += 1\nprint(1)\n",
             "ONX-E2001", 'undefined variable "helper.zebra"',
             "helper.zebra"),
            ("import helper\nhelper.Item = 1\nprint(1)\n",
             "ONX-E2002",
             '"helper.Item" is already a struct/enum name',
             "helper.Item"),
            ("import helper\nfor helper.zebra in [1]:\n"
             "    print(1)\n",
             "ONX-E2002",
             '"helper.zebra" is already a function name',
             "helper.zebra"),
            ("import helper\nx = 1\nmatch x:\n"
             "    case helper.zebra:\n        print(1)\n",
             "ONX-E2002",
             '"helper.zebra" is already a function name',
             "helper.zebra"),
            # the same spelling in the neighbouring templates
            ("import helper\n"
             "def f(p: helper.zebra) -> int:\n"
             "    return 1\nprint(f(1))\n",
             "ONX-E2005", 'unknown type "helper.zebra"',
             "helper.zebra"),
        ]
        for source, code, en_part, name in cases:
            with self.subTest(source=source):
                diag = self.diag(source, helper)
                self.assertEqual(diag["code"], code, source)
                self.assertIn(en_part, diag["message"]["en"])
                self.assertEqual(diag["data"]["name"], name)
                self.assertNotIn("helper__", json.dumps(diag))
        # Templates raised inside the imported module itself:
        # return, inconsistent/cannot-infer, must-return, and
        # the result pass-only cycle.
        inside = [
            ("def zebra(x: int) -> int:\n    return\n",
             "ONX-E1005",
             'function "helper.zebra" must return a int'),
            ("def zebra(x: int):\n    if x > 0:\n"
             "        return 1\n    return \"a\"\n",
             "ONX-E1005",
             'function "helper.zebra" returns inconsistent'),
            ("def zebra(x: int):\n    return zebra(x)\n",
             "ONX-E1003",
             'cannot infer the return type of "helper.zebra"'),
            ("def zebra(x: int) -> int:\n    if x > 0:\n"
             "        return 1\n",
             "ONX-E1005",
             'function "helper.zebra" must return a int '
             "on every path"),
            ("def zebra(r: result[int]) -> int:\n"
             "    return yak(r)\n"
             "def yak(r: result[int]) -> int:\n"
             "    return zebra(r)\n",
             "ONX-E4001", '"helper.yak" parameter "r"'),
        ]
        for helper_src, code, en_part in inside:
            with self.subTest(helper=helper_src):
                main = ("import helper\n"
                        "print(helper.zebra(ok(1)))\n"
                        if "result[int]" in helper_src else
                        "import helper\n"
                        "print(helper.zebra(1))\n")
                diag = self.diag(main,
                                 {"helper.onx": helper_src})
                self.assertEqual(diag["code"], code, helper_src)
                self.assertIn(en_part, diag["message"]["en"])
                self.assertNotIn("helper__", json.dumps(diag))
        # The unproven-contract reason names it as written too.
        _tmp, _proc, envelope = self.diagnose(
            "import helper\nprint(helper.zebra(1))\n",
            {"helper.onx":
             "def yak(x: int) -> int:\n    return x\n"
             "def zebra(x: int) -> int:\n"
             "    ensures result == x + yak\n"
             "    return x\n"})
        warnings = [d for d in envelope["diagnostics"]
                    if d["code"] == "ONX-W8002"]
        self.assertTrue(warnings, envelope)
        self.assertEqual(
            warnings[0]["data"]["reason"],
            '"helper.yak" is not a known int here')
        self.assertNotIn(
            "helper__", json.dumps(envelope["diagnostics"]))

    # Break 2: a path containing " / " plus Arabic truncated
    # the bilingual message (the path slot was unquoted, so
    # the " / " inside the path posed as the separator).
    # Every path slot is now one quoted/escaped literal in
    # both halves, marked for the envelope scrubber so the
    # display form -- not the absolute spelling -- is shown.
    def test_path_slot_quoted_bilingual(self):
        trap = " عربي كلام كثير هنا"
        # On-disk directory names cannot carry a trailing
        # space on Windows (Win32 strips it per component,
        # and a cwd spelled with one is invalid there --
        # CI run 88 errored in this case), so the created
        # tree drops it there; the path *arguments* below
        # keep the " / " trap spelling on every platform,
        # which is what the quoted-slot assertions judge.
        disk_space = "" if sys.platform == "win32" else " "
        with tempfile.TemporaryDirectory() as base:
            proj = os.path.join(base, "a" + disk_space, trap)
            os.makedirs(proj)
            with open(os.path.join(proj, "main.onx"), "w",
                      encoding="utf-8") as f:
                f.write("print(1)\n")
            os.makedirs(os.path.join(
                proj, "outdir" + disk_space, trap))

            last_proc = []

            def run(argv):
                proc = self.run_cli(argv, proj)
                last_proc[:] = [proc]
                self.assertEqual(proc.returncode, 1, proc.stderr)
                envelope = json.loads(proc.stdout)
                self.assertNotIn(base, proc.stdout)
                return envelope["diagnostics"][0]

            # Output directory missing (CLI pre-check).
            diag = run(["build", "--format", "json", "main.onx",
                        "-o", "out /" + trap + "/prog"])
            self.assertEqual(
                diag["message"]["en"],
                'output directory does not exist: '
                '"out / عربي كلام كثير هنا"')
            self.assertEqual(diag["data"]["detail"],
                             diag["message"]["en"])
            self.assertFalse(
                diag["message"]["ar"].startswith("عربي"))
            # Output is a directory with the trap in its name.
            # The human line keeps the user's spelling
            # exactly ("outdir / ..."); the envelope slot
            # is the deterministic display form, relative
            # to the entry dir regardless of how the path
            # was spelled (_display_path), so an existing
            # directory displays by its on-disk name --
            # which on Windows cannot carry the trailing
            # space Win32 strips (run 94: the envelope
            # said "outdir/ ..." and the old expectation
            # demanded the user's spelling there too).
            diag = run(["build", "--format", "json", "main.onx",
                        "-o", "outdir /" + trap])
            self.assertIn(
                '"outdir / عربي كلام كثير هنا"',
                last_proc[0].stderr)
            self.assertEqual(
                diag["message"]["en"],
                'output path is not a file: '
                '"outdir' + disk_space
                + '/ عربي كلام كثير هنا"')
            self.assertFalse(
                diag["message"]["ar"].startswith("عربي"))
            # Missing source and non-regular source.
            diag = run(["emit-rust", "--format", "json",
                        "missing /" + trap + ".onx"])
            self.assertEqual(
                diag["message"]["en"],
                'file not found: " عربي كلام كثير هنا.onx"')
            self.assertFalse(
                diag["message"]["ar"].startswith("عربي"))
            diag = run(["emit-rust", "--format", "json",
                        "outdir /" + trap])
            self.assertEqual(
                diag["message"]["en"],
                'the source file " عربي كلام كثير هنا" is not '
                "a regular file (a FIFO, directory, device, "
                "or broken link cannot be compiled)")
            self.assertFalse(
                diag["message"]["ar"].startswith("عربي"))
            # Bilingual template: a non-regular module in the
            # trap project -- both halves whole, display form.
            with open(os.path.join(proj, "main2.onx"), "w",
                      encoding="utf-8") as f:
                f.write("import helper\nprint(helper.f(1))\n")
            os.makedirs(os.path.join(proj, "helper.onx"))
            diag = run(["emit-rust", "--format", "json",
                        "main2.onx"])
            self.assertEqual(diag["code"], "ONX-E5004")
            self.assertEqual(
                diag["message"]["en"],
                'module "helper" at "helper.onx" is not a '
                "regular file (a FIFO, directory, device, or "
                "broken link cannot be imported)")
            self.assertEqual(
                diag["message"]["ar"],
                'الوحدة "helper" في "helper.onx" ليست ملفًا '
                "عاديًا ولا يمكن استيرادها")
            self.assertEqual(diag["data"]["module"], "helper")
            self.assertEqual(diag["data"]["name"], "helper")
            # Bilingual clash template: output is the module.
            os.rmdir(os.path.join(proj, "helper.onx"))
            with open(os.path.join(proj, "helper.onx"), "w",
                      encoding="utf-8") as f:
                f.write("def zebra(x: int) -> int:\n"
                        "    return x\n")
            with open(os.path.join(proj, "main.onx"), "w",
                      encoding="utf-8") as f:
                f.write('import helper\ntest "t":\n'
                        "    assert 1 == 1\n"
                        "print(helper.zebra(1))\n")
            diag = run(["build", "--format", "json", "main.onx",
                        "-o", "helper.onx"])
            self.assertEqual(
                diag["message"]["en"],
                'output path "helper.onx" is an imported '
                'module itself ("helper.onx"); building '
                "would overwrite it — choose a different "
                "-o path")
            self.assertEqual(
                diag["message"]["ar"],
                "مسار المخرجات هو وحدة مستوردة نفسه والبناء "
                "هيمحوه؛ اختر مسار -o تاني")
        # The same trap project in two locations: same bytes.
        outputs = []
        with tempfile.TemporaryDirectory() as base:
            for loc in ("one", "deep two"):
                proj = os.path.join(
                    base, loc + disk_space, trap)
                os.makedirs(proj)
                with open(os.path.join(proj, "main.onx"), "w",
                          encoding="utf-8") as f:
                    f.write("import helper\n"
                            "print(helper.f(1))\n")
                os.makedirs(os.path.join(proj, "helper.onx"))
                proc = self.run_cli(
                    ["emit-rust", "--format", "json", "main.onx"],
                    proj)
                outputs.append(proc.stdout)
            self.assertEqual(len(set(outputs)), 1, outputs)
        # Direct bilingual templates behind the CLI pre-checks:
        # output-write errors and the rustc install refusal.
        compiler = onyx.Compiler("print(1)\n")
        with tempfile.TemporaryDirectory() as base:
            missing_dir = os.path.join(base, "out ", trap)
            text, paths = onyx._output_write_error(
                os.path.join(missing_dir, "prog"),
                os.path.join(base, "main.onx"), compiler)
            diag = diagnostics.make_diagnostic(
                text[len("error: "):], code="ONX-E7001",
                scrub_paths=paths)
            self.assertIn("does not exist", diag.message_en)
            self.assertIn("choose a different -o path",
                          diag.message_en)
            self.assertTrue(diag.message_ar.startswith(
                "مجلد المخرجات غير موجود:"))
            self.assertIn("اختر مسار -o تاني", diag.message_ar)
            self.assertFalse(
                diag.message_ar.startswith("عربي كلام"))
            fifo_dir = os.path.join(
                base, "outdir" + disk_space, trap)
            os.makedirs(fifo_dir)
            text, paths = onyx._output_write_error(
                fifo_dir, os.path.join(base, "main.onx"),
                compiler)
            diag = diagnostics.make_diagnostic(
                text[len("error: "):], code="ONX-E7001",
                scrub_paths=paths)
            self.assertIn("refusing to replace it",
                          diag.message_en)
            self.assertIn("لن نستبدله", diag.message_ar)
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.rustc_build("fn main() {}", fifo_dir)
            diag = ctx.exception.diagnostic
            self.assertIn("refusing to write the binary there",
                          diag.message_en)
            self.assertIn("لن نكتب الملف التنفيذي هناك",
                          diag.message_ar)
            self.assertEqual(diag.scrub_paths, [fifo_dir])
        # A quote/backslash/newline in the path cannot end
        # the slot early either.
        nasty = 'a"b\\c\n / عربي كلام كثير هنا/prog'
        en, ar = diagnostics._split_bilingual(
            "output directory does not exist: "
            + onyx._path_slot(nasty)
            + " / مجلد المخرجات غير موجود: "
            + onyx._path_slot(nasty))
        self.assertEqual(
            en, "output directory does not exist: "
            + onyx._path_slot(nasty))
        self.assertEqual(
            ar, "مجلد المخرجات غير موجود: "
            + onyx._path_slot(nasty))
        # Scrubbing: a marked quoted path becomes its quoted
        # display form; an unmarked quoted user literal that
        # merely equals a path stays verbatim.
        marked = "/tmp/x/proj out / عربي كلام/no such"
        self.assertEqual(
            onyx._scrub_paths(
                'output directory does not exist: "%s"'
                % marked,
                [("/tmp/x/proj", "")],
                quoted_known=[(marked, "no such")]),
            'output directory does not exist: "no such"')
        self.assertEqual(
            onyx._scrub_paths(
                'duplicate dict key "%s" in one literal'
                % marked,
                [("/tmp/x/proj", "")]),
            'duplicate dict key "%s" in one literal' % marked)

    # Break 3: data.name for a duplicate literal match case
    # depended on repr's quote choice (present for "a'b",
    # absent for 'abc' / 'a"b').  One spelling now: a string
    # case is the escaped double-quoted literal and data.name
    # is the exact string, empty included; int/bool/enum/
    # ok/err keep their plain spelling as the name.
    def test_duplicate_case_data_name_unified(self):
        literals = [
            ('"abc"', "abc"),
            ('"a\'b"', "a'b"),
            ("'a\"b'", 'a"b'),
            ('"a\'\\"b"', "a'\"b"),
            ('" / عربي كلام كثير هنا"', " / عربي كلام كثير هنا"),
            ('"a\\\\b"', "a\\b"),
            ('""', ""),
            ('"a\\nb"', "a\nb"),
            ('"a\\x01\\x02b"', "a\x01\x02b"),
            ('"%s"' % ("x" * 100), "x" * 100),
        ]
        for spelled, exact in literals:
            with self.subTest(literal=spelled):
                source = ('x = "s"\nmatch x:\n'
                          "    case %s:\n        print(1)\n"
                          "    case %s:\n        print(2)\n"
                          "    case _:\n        print(3)\n"
                          % (spelled, spelled))
                diag = self.diag(source)
                self.assertEqual(diag["code"], "ONX-E4003")
                self.assertEqual(
                    diag["message"]["en"],
                    "duplicate case for %s; each case must "
                    "cover something new"
                    % diagnostics.quote_literal(exact))
                self.assertEqual(diag["data"]["name"], exact)
                self.assertEqual(diag["data"]["detail"],
                                 diag["message"]["en"])
                self.assertFalse(
                    diag["message"]["ar"].startswith("عربي"))
        # The non-string literal kinds name their subject too.
        cases = [
            ("x = 1\nmatch x:\n    case 1:\n        print(1)\n"
             "    case 1:\n        print(2)\n"
             "    case _:\n        print(3)\n", "1"),
            ("x = True\nmatch x:\n    case True:\n"
             "        print(1)\n    case True:\n"
             "        print(2)\n", "True"),
            ("enum E:\n    a\n    b\nx = E.a\nmatch x:\n"
             "    case E.a:\n        print(1)\n"
             "    case E.a:\n        print(2)\n"
             "    case E.b:\n        print(3)\n", "E.a"),
            ("def f() -> result[int]:\n    return ok(1)\n"
             "r = f()\nmatch r:\n    case ok(v):\n"
             "        print(v)\n    case ok(w):\n"
             "        print(w)\n    case err(e):\n"
             "        print(e)\n", "ok"),
            ('x = "s"\nmatch x:\n    case "abc" | "abc":\n'
             "        print(1)\n    case _:\n"
             "        print(2)\n", "abc"),
        ]
        for source, name in cases:
            with self.subTest(name=name):
                diag = self.diag(source)
                self.assertEqual(diag["code"], "ONX-E4003")
                self.assertEqual(diag["data"]["name"], name)


class Review50TwelfthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the twelfth 5.0 review break."""

    def diag(self, source, files=None, argv=None):
        _tmp, _proc, envelope = self.diagnose(source, files, argv)
        return envelope["diagnostics"][0]

    # The break: _parse_props matched property keys with an
    # ASCII-only regex, so a non-ASCII property name (Arabic,
    # Greek, fullwidth) failed to parse at all and was reported
    # as ui syntax ONX-E6001 instead of the unknown property it
    # is, ONX-E6002. The key is now captured/normalized like
    # every other ONYX identifier (lexer scan, combining marks
    # included, XID + NFKC), so an unknown name is named as
    # unknown at its own column, with the span covering the raw
    # key as written.
    def test_non_ascii_ui_property_is_unknown_e6002(self):
        cases = [
            # (key as written, normalized name in the message,
            #  span end column: start 12 + raw key length)
            ("لون", "لون", 15),
            ("ل\u064eون", "ل\u064eون", 16),  # Arabic + fatha
            ("χρώμα", "χρώμα", 17),
            ("ｃｏｌｏｕｒ", "colour", 18),  # fullwidth unknown
            ("colour", "colour", 18),  # ASCII control
        ]
        for raw_key, name, end_col in cases:
            with self.subTest(key=raw_key):
                diag = self.diag(
                    "ui App:\n"
                    f"    column {raw_key}=red:\n"
                    '        text "hi"\n')
                self.assertEqual(diag["code"], "ONX-E6002")
                self.assertEqual(
                    diag["message"]["en"],
                    f'unknown column property "{name}"; allowed: '
                    "['align', 'gap', 'padding']")
                self.assertEqual(diag["data"]["name"], name)
                self.assertEqual(
                    (diag["span"]["start"]["line"],
                     diag["span"]["start"]["column"],
                     diag["span"]["end"]["line"],
                     diag["span"]["end"]["column"]),
                    (2, 12, 2, end_col))

    # A fullwidth spelling of a real property normalizes (NFKC)
    # to that property -- the same unification names get in
    # normal code and ui state/action/on_click already had --
    # on window, container, text and button keys alike, and it
    # takes effect, not merely parses.
    def test_fullwidth_ui_property_normalizes_nfkc(self):
        compiler = onyx.Compiler(
            "ui App:\n"
            '    window ｔｉｔｌｅ="T"\n'
            "    state n = 0\n"
            "    column ｐａｄｄｉｎｇ=24:\n"
            '        text "hi" ｓｉｚｅ=28\n'
            '        button "Go" ｏｎ＿ｃｌｉｃｋ=go\n'
            "    action go:\n"
            "        n = n + 1\n")
        compiler.generate()
        self.assertEqual(compiler.ui["title"], "T")
        column = compiler.ui["elements"][0]
        self.assertEqual(column["props"], {"padding": 24})
        self.assertEqual(column["children"][0]["props"],
                         {"size": 28})
        self.assertEqual(column["children"][1]["props"],
                         {"on_click": "go"})
        html = onyx.generate_ui_html(compiler)
        self.assertIn("padding:24px", html)
        self.assertIn("font-size:28px", html)
        # Duplicates are judged on the normalized key: size and
        # its fullwidth spelling are one property given twice.
        diag = self.diag(
            "ui App:\n"
            "    column:\n"
            '        text "hi" size=28 ｓｉｚｅ=30\n')
        self.assertEqual(diag["code"], "ONX-E6004")
        self.assertEqual(diag["message"]["en"],
                         'duplicate text property "size"')
        self.assertEqual(diag["data"]["name"], "size")
        self.assertEqual(
            (diag["span"]["start"]["line"],
             diag["span"]["start"]["column"],
             diag["span"]["end"]["column"]), (3, 27, 31))

    # Widening the key to Unicode identifiers does not widen it
    # to anything: a non-XID key is still rejected explicitly
    # like a non-XID ui name (ONX-E6001 at the offending
    # character), and a key that is not an identifier at all
    # still does not parse as properties.
    def test_non_xid_ui_property_key_still_e6001(self):
        diag = self.diag(
            "ui App:\n"
            "    column x²=1:\n"
            '        text "hi"\n')
        self.assertEqual(diag["code"], "ONX-E6001")
        self.assertIn("is not XID_Continue", diag["message"]["en"])
        self.assertEqual(
            (diag["span"]["start"]["line"],
             diag["span"]["start"]["column"]), (2, 13))
        for raw_key in ("1x", "padding-x"):
            with self.subTest(key=raw_key):
                diag = self.diag(
                    "ui App:\n"
                    f"    column {raw_key}=1:\n"
                    '        text "hi"\n')
                self.assertEqual(diag["code"], "ONX-E6001")
                self.assertIn("cannot parse column properties",
                              diag["message"]["en"])


class Review50ThirteenthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the thirteenth 5.0 review break."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    def assert_differential(self, zebra, trapped, code):
        """The trapped name changes nothing but the name in
        the message: same code, category and fix titles as the
        innocent zebra form."""
        z = self.diag(zebra)
        t = self.diag(trapped)
        for diag, source in ((z, zebra), (t, trapped)):
            self.assertEqual(diag["code"], code, source)
        self.assertEqual(t["category"], z["category"], trapped)
        self.assertEqual(t["fix"]["title"], z["fix"]["title"],
                         trapped)
        return z, t

    # The break: a non-composable combining mark before a trap
    # word in a valid name hijacked fix.title.  Mn/Mc marks are
    # XID_Continue, so q + U+0301 + "dict" and x + U+093E +
    # "dict" are valid names, and neither mark composes with
    # the letter before it, so NFKC keeps the name whole in
    # the message.  But \w does not match Mn/Mc, so every
    # [\w.]+ stripping slot in _classify_text/_fix_family_text
    # matched only the letter before the mark and left "dict"
    # standing as a separate word, and _family_has's (?<![\w])
    # boundary agreed it was one: "found q<mark>dict and int"
    # got the dict fix, match/enum/def/convert forms likewise
    # for binding/field/variant/append.  The identifier class
    # (diagnostics._ident_class) now includes Mn/Mc in the
    # stripping slots of both functions and in _family_has's
    # boundaries, so the name strips whole and the trap word
    # is inside a name, never a word.  Pc connector punctuation
    # is the same break (x + U+203F + "dict", and the other
    # NFKC-surviving Pc U+2040/U+2054; the rest normalize to
    # "_"), as are U+2118/U+212E in a name's interior -- all
    # XID_Continue, none matched by \w -- so the class covers
    # those too and the cases below pin every one.
    MARK_NAMES = ("q\u0301dict",      # Mn, non-composable
                  "x\u093edict",      # Mc, non-composable
                  "x\u203fdict",      # Pc UNDERTIE
                  "x\u2040dict",      # Pc CHARACTER TIE
                  "x\u2054dict",      # Pc INVERTED UNDERTIE
                  "x\u2118dict",      # Sm, Other_ID_Start interior
                  "x\u212edict",      # So, Other_ID_Start interior
                  "q\u0301binding", "q\u0301field",
                  "q\u0301variant", "q\u0301append",
                  "x\u203fbinding", "x\u203ffield")

    def test_mark_names_are_valid_and_non_composable(self):
        for name in self.MARK_NAMES:
            with self.subTest(name=name):
                mark = name[1]
                self.assertTrue(
                    unicodedata.category(mark)
                    in ("Mn", "Mc", "Pc")
                    or mark in "\u2118\u212e", name)
                # NFKC does not compose/normalize it away: the
                # name reaches the message exactly as written.
                self.assertEqual(
                    unicodedata.normalize("NFKC", name), name)
        # And such a name is a working name, not an error.
        for name in ("q\u0301dict", "x\u093edict",
                     "x\u203fdict", "x\u2118dict"):
            with self.subTest(name=name):
                _tmp, proc, envelope = self.diagnose(
                    "struct %s:\n    x: int\n"
                    "a = %s(x=1)\nprint(a.x)\n" % (name, name))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(envelope["ok"], envelope)

    def test_mark_before_trap_word_differential(self):
        forms = [
            ("struct {n}:\n    x: int\n"
             "xs = [{n}(x=1), 1]\nprint(1)\n", "ONX-E1008"),
            ("struct {n}:\n    x: int\na = {n}(x=1)\n"
             "match a:\n    case _:\n        print(1)\n",
             "ONX-E1006"),
            ("enum {n}:\n    a\nprint({n}())\n", "ONX-E2001"),
            ("def {n}(x: int):\n    return {n}(x)\nprint(1)\n",
             "ONX-E1003"),
        ]
        for template, code in forms:
            zebra = template.format(n="zebra")
            for name in self.MARK_NAMES:
                with self.subTest(template=template, name=name):
                    _z, t = self.assert_differential(
                        zebra, template.format(n=name), code)
                    self.assertIn(name, t["message"]["en"])

    # The same mark in the other unquoted slots (variant side
    # of like, convert, missing annotation, struct name,
    # expected type, alias, mut parameter, dict key type):
    # Mn and Mc spellings of the dict trap, differential
    # against zebra in code and fix title alike.
    def test_mark_in_other_slots_differential(self):
        forms = [
            ("enum zebra:\n    {n}\nprint(zebra())\n",
             "ONX-E2001"),
            ("struct {n}:\n    x: int\na = {n}(x=1)\n"
             "print(int(a))\n", "ONX-E1006"),
            ("def f({n}) -> int:\n    return 1\nprint(f(1))\n",
             "ONX-E1003"),
            ("struct {n}:\n    x: int\na = {n}(x=1)\n"
             "print(a.nope)\n", "ONX-E2001"),
            ("struct {n}:\n    x: int\n"
             "def f(a: {n}) -> int:\n    return 1\n"
             "print(f(1))\n", "ONX-E1001"),
            ("struct {n}:\n    x: int\na = {n}(x=1)\n"
             "b = a\nprint(b.x)\n", "ONX-E2004"),
            ("enum {n}:\n    a\n"
             "def f(mut p: {n}) -> int:\n    return 1\n"
             "print(1)\n", "ONX-E1007"),
            ("enum {n}:\n    a\nd = {{{n}.a: 1}}\nprint(1)\n",
             "ONX-E1008"),
        ]
        for template, code in forms:
            zebra = template.format(n="zebra")
            for name in ("q\u0301dict", "x\u093edict",
                         "x\u203fdict"):
                with self.subTest(template=template, name=name):
                    self.assert_differential(
                        zebra, template.format(n=name), code)

    # Every stripping slot at message level, classify and fix
    # alike, plus the _family_has boundary itself and the
    # capitalized/body spellings of the same split.  The
    # template's own prose still selects its family.
    def test_mark_slots_and_boundary_message_level(self):
        templates = [
            "a list must hold one type; found {n} and int",
            "assigning a {n} value here would alias or "
            "silently copy it",
            "match on a {n} is not supported",
            'struct {n} has no field "nope"; its fields are: x',
            'enum {n} has no variant "nope"; '
            "its variants are: a",
            "cannot convert {n} to int",
            "expected {n}, got int",
            '"p" is {n}',
            "a dict key must be int, str or bool, not {n}",
            "cannot compare {n} with int",
            "def {n}(...) -> int:",
            "use a variant like {n}.a",
            "use a variant like zebra.{n}",
            'parameter "{n}" needs a type: '
            "write def f({n}: int)",
            "x = {n}.copy()",
            "missing case(s): {n}, other / x",
            "case {n}.a:",
            "dead case {n}.a:",
            "duplicate case for {n}.a;",
            "a {n} has no field .nope",
            "{n}(...) takes 1 field value(s) (x)",
            'field "x" cannot be a {n}',
            "إسناد {n} مرفوض",
            'cannot find module "x": no {n}.onx '
            "next to this file",
            "print cannot print a {n}",
            "this {n} is discarded",
            "a {n} cannot be stored",
            "must return a {n}",
            "different types: {n} and int",
            "in on a {n}",
            "cannot index a {n}",
            "construct {n} either by position",
            "variant of {n}, not this",
            "on a {n} would catch every variant",
            "e.g. {n}: int",
            "use {n}.<name>",
            "so .{n} is not a variant",
            "already {n}, cannot redeclare as int",
            "comparing a {n} with a int",
            "cannot assign a field on a {n}",
            "cannot put a {n} in an f-string",
            "{n} puts a result inside a container",
            "{n}(...) is missing field(s): x",
        ]
        names = self.MARK_NAMES + (
            "Q\u0301dict",       # capitalized, mark, trap
            "X\u203fdict",       # capitalized, Pc, trap
            "body\u0301dict",    # struct/enum body guard
            "body\u203fdict",    # body guard, Pc spelling
            "dict\u0301x",       # trap word, then mark
            "dict\u203fx",       # trap word, then Pc
            "q\u0301discarded", "q\u0301exhaustive",
            "q\u0301arithmetic", "q\u0301clashes")
        for template in templates:
            zebra = template.format(n="zebra")
            ref = (diagnostics.classify(zebra),
                   onyx._fix_family_text(zebra),
                   onyx._fix_for_m3_message(zebra))
            for name in names:
                message = template.format(n=name)
                with self.subTest(template=template, name=name):
                    self.assertEqual(
                        (diagnostics.classify(message),
                         onyx._fix_family_text(message),
                         onyx._fix_for_m3_message(message)),
                        ref, message)
        # The boundary itself: a trap word touching a mark is
        # inside a name; the prose word still matches.
        self.assertFalse(onyx._family_has("q\u0301dict", "dict"))
        self.assertFalse(onyx._family_has("x\u093edict", "dict"))
        self.assertFalse(onyx._family_has("x\u203fdict", "dict"))
        self.assertFalse(onyx._family_has("x\u2118dict", "dict"))
        self.assertFalse(onyx._family_has("dict\u0301x", "dict"))
        self.assertFalse(onyx._family_has("dict\u203fx", "dict"))
        self.assertTrue(onyx._family_has("a dict here", "dict"))
        self.assertTrue(
            onyx._family_has("dict[str, int]", "dict"))
        # Genuine families keep code and fix: stripping the
        # marked name must not strip the language.
        genuine = [
            ('duplicate dict key "a"', "ONX-E1008",
             "declare the type, e.g. d: dict[str, int]"),
            ("append takes exactly one argument", "ONX-E1004",
             "use xs.remove_at(i) / d.remove(key)"),
            ("a struct body is one field per line: title: str",
             "ONX-E1008", "give every field a type and a value"),
            ("an enum body is one variant per line", "ONX-E1008",
             "write one variant per line"),
            ("match on a dict[str, int] is not supported",
             "ONX-E1006", "match an enum, a result or a scalar"),
            ("this result[int] is discarded; an error value "
             "is lost", "ONX-E4001",
             "handle the result on every path"),
            ('imported name "clashes" clashes with a '
             "definition in this file", "ONX-E5003",
             "alias the imported name with as"),
        ]
        for message, code, fix_start in genuine:
            with self.subTest(message=message):
                self.assertEqual(
                    diagnostics.classify(message), code, message)
                fix = onyx._fix_for_m3_message(message)
                self.assertIsNotNone(fix, message)
                self.assertTrue(fix[0].startswith(fix_start),
                                (message, fix))

    # The Pc name is one name everywhere else too, not only in
    # classification: data.expected copies it whole (it was
    # dropped), the span covers it whole (it ended at the
    # connector), and the alias .copy() machine fix applies to
    # a Pc-named variable exactly as to a plain one.
    def test_pc_name_data_span_and_machine_fix(self):
        diag = self.diag(
            "struct x\u203fdict:\n    x: int\n"
            "def f(a: x\u203fdict) -> int:\n    return 1\n"
            "print(f(1))\n")
        self.assertEqual(diag["code"], "ONX-E1001")
        self.assertEqual(diag["data"]["expected"], "x\u203fdict")
        self.assertEqual(diag["data"]["actual"], "int")
        diag = self.diag("print(x\u203fdict)\n")
        self.assertEqual(diag["code"], "ONX-E2001")
        self.assertEqual(
            (diag["span"]["start"]["column"],
             diag["span"]["end"]["column"]), (7, 13))
        diag = self.diag(
            "struct S:\n    x: int\nx\u203fv = S(x=1)\n"
            "b = x\u203fv\nprint(b.x)\n")
        self.assertEqual(diag["code"], "ONX-E2004")
        self.assertEqual(diag["fix"]["kind"],
                         "machine_applicable")
        self.assertEqual(
            diag["fix"]["edits"][0]["replacement"], ".copy()")


class Review50FourteenthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the fourteenth 5.0 review breaks."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    # Break 1: a type name starting with a mark (U+1885 is
    # XID_Start, category Mn, so ᢅdict is a valid name) lost
    # data.expected/actual: _is_type_spelling rejected any
    # name whose first character was a mark.  The Pc/mark
    # interior cases already copied whole; the mark-initial
    # name does too, plain and inside list[...].
    def test_mark_initial_type_name_data(self):
        for spelling in ("\u1885dict", "list[\u1885dict]"):
            with self.subTest(spelling=spelling):
                diag = self.diag(
                    "struct \u1885dict:\n    x: int\n"
                    f"def f(a: {spelling}) -> int:\n"
                    "    return 1\nprint(f(1))\n")
                self.assertEqual(diag["code"], "ONX-E1001")
                self.assertEqual(diag["data"]["expected"],
                                 spelling)
                self.assertEqual(diag["data"]["actual"], "int")

    # Break 2: the read-only-parameter machine fix searched
    # the def line for the normalized data.name, so a
    # parameter spelled with an NFKC variant (fullwidth dict,
    # diſcarded) silently downgraded to manual while the plain
    # spelling was machine_applicable.  The parameter token is
    # now matched by NFKC form, and the edit inserts mut
    # before the spelling as written.
    def test_mut_machine_fix_nfkc_spelled_parameter(self):
        for spelling in ("\uff44\uff49\uff43\uff54",
                         "di\u017fcarded"):
            with self.subTest(spelling=spelling):
                diag = self.diag(
                    f"def f({spelling}: list[int]) -> int:\n"
                    f"    {spelling}.append(1)\n"
                    "    return 1\nxs: list[int] = [1]\n"
                    "print(f(xs))\n")
                self.assertEqual(diag["code"], "ONX-E1007")
                self.assertEqual(diag["fix"]["kind"],
                                 "machine_applicable")
                edit = diag["fix"]["edits"][0]
                self.assertEqual(edit["replacement"], "mut ")
                self.assertEqual(
                    (edit["span"]["start"]["line"],
                     edit["span"]["start"]["column"]), (1, 7))


class Review50FifteenthTest(_DiagnoseMixin, unittest.TestCase):
    """Durable cases for the fifteenth 5.0 review break."""

    def diag(self, source, files=None):
        _tmp, _proc, envelope = self.diagnose(source, files)
        return envelope["diagnostics"][0]

    # Break: data.name was fabricated from a ui guidance
    # example -- "..." (window title="..."), "hello" (e.g.
    # text "hello") and "Save" (e.g. button "Save") -- by the
    # generic quoted fallback, in templates that name no
    # subject at all.  Guidance examples are excluded from
    # that fallback, so these diagnostics carry no name.
    def test_ui_guidance_examples_are_not_data_name(self):
        cases = [
            ('ui App:\n    window\n    text "hi"\n',
             "ONX-E6001", 'window needs title="..."'),
            ('ui App:\n    window title=Hi\n    text "hi"\n',
             "ONX-E6003",
             'window title must be a quoted string: '
             'window title="..."'),
            ('ui App:\n    window title="Hi"\n    column:\n'
             '        text @\n',
             "ONX-E6003",
             "text needs a string, a state name or an "
             'f-string, e.g. text "hello" size=20'),
            ('ui App:\n    window title="Hi"\n    column:\n'
             '        button @\n',
             "ONX-E6003",
             'button needs a label string, e.g. '
             'button "Save" on_click=save'),
        ]
        for source, code, en in cases:
            with self.subTest(message=en):
                diag = self.diag(source)
                self.assertEqual(diag["code"], code, source)
                self.assertEqual(diag["message"]["en"], en)
                self.assertNotIn("name", diag["data"], diag)

    # The exclusion is by guidance position, not by spelling:
    # the same words as a genuine subject still land in
    # data.name -- a duplicate state named Save/hello, a
    # subject quoted before the guidance example, a literal
    # "..." in subject position, and a subject whose own
    # text contains "e.g." (masked, so it cannot cut the
    # fallback search short).
    def test_genuine_subjects_named_like_examples_keep_name(self):
        for spelling in ("Save", "hello"):
            with self.subTest(spelling=spelling):
                diag = self.diag(
                    'ui App:\n    window title="Hi"\n'
                    f'    state {spelling} = 0\n'
                    f'    state {spelling} = 1\n'
                    '    text "hi"\n')
                self.assertEqual(diag["code"], "ONX-E6004")
                self.assertEqual(diag["data"]["name"], spelling)
        genuine = [
            ('"Save" is already a function name', "Save"),
            ('"hello" is already a function name; e.g. '
             'button "Save" on_click=save', "hello"),
            ('"..." is already a function name', "..."),
            ('"a e.g. b" is already a function name',
             "a e.g. b"),
        ]
        for message, name in genuine:
            with self.subTest(message=message):
                diag = diagnostics.make_diagnostic(message)
                self.assertEqual(diag.data["name"], name)


class Review50SixteenthTest(unittest.TestCase):
    """Manufactured corruption of the envelope and the
    CLI sink (new family): the envelope docstring
    promises structurally corrupt internal inputs
    degrade declared, never a raw exception -- but a
    data value the envelope cannot serialize (set,
    bytes, NaN, a several-thousand-digit int), a
    corrupt contracts shape, tampered severity/category,
    a retired code, overlapping or precondition-less
    machine edits, and a corrupt sink reaching
    _emit_json_envelope all crashed the emitter or left
    non-strict JSON (a NaN token) on stdout."""

    SRC = 'x: int = "s"\n'

    def diag(self):
        return diagnostics.make_diagnostic(
            "type mismatch: expected int, got str",
            line=1, col=1, file="a.onx")

    def strict(self, doc):
        payload = json.dumps(
            doc, ensure_ascii=False, allow_nan=False)
        return json.loads(
            payload,
            parse_constant=lambda name: (_ for _ in ()).throw(
                ValueError(name)))

    def test_corrupt_data_and_envelope_fields_degrade(self):
        for label, value in (
                ("set", {1, 2}), ("bytes", b"x"),
                ("nan", float("nan")), ("inf", float("inf")),
                ("huge int", 10 ** 5000),
                ("nested set", {"a": {1}}),
                ("deep", [[[[[[[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]]]]]])):
            with self.subTest(label=label):
                diag = self.diag()
                diag.data = {"detail": "kept",
                             "expected": value}
                doc = self.strict(diagnostics.envelope(
                    "check", "1", [diag], ok=False,
                    sources={"a.onx": self.SRC}))
                data = doc["diagnostics"][0]["data"]
                self.assertEqual(data.get("detail"), "kept")
                self.assertNotIn("expected", data)
        # A lone surrogate becomes U+FFFD, so the payload
        # encodes as UTF-8, not only as an escaped dump.
        diag = self.diag()
        diag.message_en = "\ud800bad"
        doc = diagnostics.envelope(
            "check", "1", [diag], ok=False,
            sources={"a.onx": self.SRC})
        json.dumps(doc, ensure_ascii=False).encode("utf-8")
        self.assertIn("\ufffd",
                      doc["diagnostics"][0]["message"]["en"])
        # Corrupt envelope fields: contracts omits and
        # declares its reason, ok fails closed, a
        # non-string output drops, checks_skipped
        # deduplicates.
        for index, contracts in enumerate(("junk", {"proven": float("nan"),
                                    "unproven": 0,
                                    "broken": 0},
                          {"proven": -1, "unproven": 0,
                           "broken": 0},
                          {"proven": 10 ** 5000,
                           "unproven": 0, "broken": 0},
                          {"proven": 0})):
            with self.subTest(contracts=index):
                doc = self.strict(diagnostics.envelope(
                    "check", "1", [], ok="yes",
                    contracts=contracts, output=b"x",
                    checks_skipped=["embedded_tests",
                                    "embedded_tests"]))
                self.assertNotIn("contracts", doc)
                self.assertEqual(
                    doc["checks_skipped"],
                    ["contracts", "embedded_tests"])
                self.assertIs(doc["ok"], False)
                self.assertNotIn("output", doc)

    def test_registry_severity_category_and_retired_code(self):
        diag = self.diag()
        diag.severity = "warning"
        diag.category = "ui"
        doc = diagnostics.envelope(
            "check", "1", [diag], ok=False,
            sources={"a.onx": self.SRC})
        item = doc["diagnostics"][0]
        self.assertEqual(item["severity"], "error")
        self.assertEqual(item["category"], "type")
        self.assertEqual(doc["summary"]["errors"], 1)
        self.assertEqual(doc["summary"]["warnings"], 0)
        diag = self.diag()
        diag.code = "ONX-E9002"  # retired; replacement E7002
        doc = diagnostics.envelope(
            "check", "1", [diag], ok=False,
            sources={"a.onx": self.SRC})
        self.assertEqual(doc["diagnostics"][0]["code"],
                         "ONX-E7002")

    def test_unapplicable_machine_edits_downgrade(self):
        sha = "a" * 64
        for label, edits, precondition in (
                ("reversed", [(1, 5, 1, 2, "x")], sha),
                ("overlap", [(1, 1, 1, 5, "x"),
                             (1, 3, 1, 8, "y")], sha),
                ("two inserts one point",
                 [(1, 2, 1, 2, "x"), (1, 2, 1, 2, "y")], sha),
                ("unsorted", [(2, 1, 2, 2, "x"),
                              (1, 1, 1, 2, "y")], sha),
                ("no precondition", [(1, 1, 1, 2, "x")], None),
                ("bad precondition", [(1, 1, 1, 2, "x")], "zz")):
            with self.subTest(label=label):
                diag = self.diag()
                diag.fix_kind = "machine_applicable"
                diag.edits = edits
                diag.source_sha256 = precondition
                doc = diagnostics.envelope(
                    "check", "1", [diag], ok=False,
                    sources={"a.onx": self.SRC})
                fix = doc["diagnostics"][0]["fix"]
                self.assertEqual(fix["kind"], "manual")
                self.assertEqual(fix["edits"], [])
        # Control: a sorted non-overlapping edit with its
        # precondition stays machine_applicable.
        diag = self.diag()
        diag.fix_kind = "machine_applicable"
        diag.edits = [(1, 1, 1, 2, "y")]
        diag.source_sha256 = sha
        doc = diagnostics.envelope(
            "check", "1", [diag], ok=False,
            sources={"a.onx": self.SRC})
        fix = doc["diagnostics"][0]["fix"]
        self.assertEqual(fix["kind"], "machine_applicable")
        self.assertEqual(
            fix["precondition"]["source_sha256"], sha)

    def test_import_resource_caps_are_not_internal(self):
        # The declared imported-module caps (count and
        # total source bytes) are import refusals; both
        # templates fell through to ONX-E9001, dressing a
        # user resource limit as a compiler bug.
        for message in (
                'too many imported modules: over 10000 '
                'distinct modules in one program (at "m2")',
                'imported modules total over 67108864 '
                'bytes of source in one program (at "m2")'):
            diag = diagnostics.make_diagnostic(message)
            self.assertEqual(diag.code, "ONX-E5004", message)
            self.assertEqual(diag.category, "import")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for i in range(3):
            with open(os.path.join(tmp, f"m{i}.onx"), "w",
                      encoding="utf-8") as f:
                f.write(f"def f{i}() -> int:\n"
                        f"    return {i}\n")
        source = "import m0\nimport m1\nimport m2\nprint(1)\n"
        saved = onyx.IMPORTED_MODULE_COUNT_LIMIT
        onyx.IMPORTED_MODULE_COUNT_LIMIT = 2
        try:
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.compile_source(source, base_dir=tmp)
        finally:
            onyx.IMPORTED_MODULE_COUNT_LIMIT = saved
        self.assertEqual(ctx.exception.diagnostic.code,
                         "ONX-E5004")

    def test_corrupt_sink_still_emits_envelope(self):
        def emit(sink, output=None):
            saved = onyx._diag_sink
            onyx._diag_sink = sink
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    onyx._emit_json_envelope(
                        "check", 1, output)
            finally:
                onyx._diag_sink = saved
            return self.strict(json.loads(
                buf.getvalue(),
                parse_constant=lambda name: (_ for _ in ()
                                             ).throw(
                                                 ValueError(
                                                     name))))

        base = {"diagnostics": [self.diag()],
                "contracts": {"proven": 0, "unproven": 0,
                              "broken": 0},
                "path": "a.onx"}
        doc = emit(dict(base))
        self.assertEqual(doc["diagnostics"][0]["code"],
                         "ONX-E1001")
        for label, sink in (
                ("diagnostics str",
                 {"diagnostics": "junk", "path": "a.onx"}),
                ("diagnostics none",
                 {"diagnostics": None, "path": "a.onx"}),
                ("sink not dict", "junk"),
                ("contracts nan",
                 dict(base, contracts={
                     "proven": float("nan"),
                     "unproven": 0, "broken": 0})),
                ("checks_skipped int",
                 dict(base, checks_skipped=123)),
                ("checks_skipped str",
                 dict(base, checks_skipped="contracts")),
                ("skipped_nested str",
                 dict(base, skipped_nested="junk")),
                ("skipped_nested missing keys",
                 dict(base, skipped_nested={"total": 1})),
                ("path int", dict(base, path=123)),
                ("output int", dict(base, output=123))):
            with self.subTest(label=label):
                doc = emit(sink)
                self.assertEqual(doc["command"], "check")
                self.assertIs(doc["ok"], False)
        # A string checks_skipped is one name, never its
        # characters.
        doc = emit(dict(base, checks_skipped="contracts"))
        self.assertEqual(doc["checks_skipped"], ["contracts"])
        # Corrupt per-diagnostic sink fields drop or
        # degrade; the diagnostic itself still leaves.
        for label, mutate in (
                ("related str",
                 lambda d: setattr(d, "related", "junk")),
                ("related short",
                 lambda d: setattr(d, "related", [(1, 1)])),
                ("scrub_paths int",
                 lambda d: setattr(d, "scrub_paths", [123])),
                ("file int", lambda d: setattr(d, "file", 123)),
                ("message none",
                 lambda d: setattr(d, "message_en", None)),
                ("data expected set",
                 lambda d: d.data.update(expected={1}))):
            with self.subTest(label=label):
                diag = self.diag()
                mutate(diag)
                doc = emit({"diagnostics": [diag],
                            "contracts": None,
                            "path": "a.onx"})
                self.assertEqual(
                    doc["diagnostics"][0]["code"], "ONX-E1001")
        doc = emit(dict(base), output=b"junk")
        self.assertNotIn("output", doc)


if __name__ == "__main__":
    unittest.main()
