#!/usr/bin/env python3
"""Milestone 5 slice 5.1 preparation: `onx check` (local only).

5.0 is not VERIFIED_SUCCESS yet (push/CI and independent review
pending), so this slice is preparation, not a formal transition
or closure; PLAN.md records that.  These tests pin the design
acceptance criteria in MILESTONE5-DESIGN.md section 2 (5.1) and
section 4:

* every examples/ + stdlib/ file checks clean;
* every erroneous 5.0 golden fails check with the same code,
  with the declared exceptions that check does not run embedded
  tests, does not run the program, and never invokes rustc;
* check writes nothing (tree hashes identical, no bytecode
  cache created) and succeeds with no rustc anywhere while
  build fails explicitly with ONX-E7002;
* independent errors are all reported without cascade, capped
  at 50 diagnostics in total (warnings included) with the
  ONX-W8003 truncation diagnostic last;
* the adversarial-review breaks stay fixed: directory walk
  policy (symlinks/cycles/excluded/unreadable), one contract
  counted once, ui duplicate/element errors, requires not
  hidden behind ensures or an earlier call, no bytecode
  cache from any entry point, check --help/--version, and
  three independent errors inside one body.
* a broken contract fails, an unproven contract passes with a
  counted warning, --fast skips the verifier and declares it in
  text and JSON checks_skipped, --deny-warnings fails warnings;
* a directory checks main plus unimported files;
* second adversarial review: an imported helper's syntax/lex/
  structure/duplicate/unreadable failure counts once in a
  directory check, poison crosses into nested if/while/for/
  match/ui bodies without leaking out of a branch, the -m
  entry neither deletes a prior cache nor leaves its own
  under PYTHONPYCACHEPREFIX (stale-cache residue declared),
  a 444 directory names permission as the cause, and the
  .ONX extension policy is declared and consistent.
* third adversarial review: one import cycle counts once
  however many entries/rotations reach it (never filling
  the 50 cap), a poisoned name rebound inside a block does
  not cascade as misleading E2006, proj/. and proj/sub/..
  spans match proj, walk errors declare contracts in
  checks_skipped like unreadable entries, the --help cache
  residue is scoped per entry honestly, and a broken ui
  window/state line does not hide element/action errors.
* fourth adversarial review: distinct elementary import
  cycles sharing a node never merge (each is a diagnostic,
  enumeration bounded with an honest "at least" count), a
  poisoned name with a known intended type reports a
  wrong-type rebind inside a block and an independent
  error after it in the same statement, a duplicate ui
  window/state/action is checked as its own unit (body,
  value, title) while the first definition wins, an empty
  directory says "no .onx files found" (never "file not
  found"), and alias-span / symlinked-main import
  resolution follow the path as given, as declared in
  section 4.
* fifth adversarial review: calling a poisoned name with a
  known intended type reports "is a variable, not a
  function" as the independent misuse it is (block, rebind
  right or wrong, inferred placeholder, every type,
  function/test/ui), while a truly undefined or
  uninferable poisoned name's call stays suppressed as
  cascade with no phantom diagnostic.
* fifth adversarial review of the 5.3 preparation: a raw
  NUL in an imported helper is one ONX-E0004 whose JSON
  span names the helper at the NUL's own line/column (the
  pre-lexer rejection used to carry no file, so the span
  named the entry file), counted once in a directory.

Run: python3 tests/test_check.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = os.path.join(ROOT, "tests", "golden_diagnostics")
sys.path.insert(0, ROOT)
import diagnostics  # noqa: E402
import onyx as onyx_module  # noqa: E402


def run_onx(argv, cwd=None, env=None):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "onyx.py")] + argv,
        cwd=cwd or ROOT, env=env, capture_output=True, text=True,
        timeout=120)


def check_json(path, cwd=None, extra=()):
    proc = run_onx(["check", "--format", "json", path] + list(extra),
                   cwd=cwd)
    return proc, json.loads(proc.stdout)


def write(tmp, name, source):
    path = os.path.join(tmp, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(source)
    return path


class CorpusTest(unittest.TestCase):
    def test_examples_and_stdlib_check_clean(self):
        files = []
        for folder in ("examples", "stdlib"):
            for root, _dirs, names in os.walk(
                    os.path.join(ROOT, folder)):
                for name in sorted(names):
                    if name.endswith(".onx"):
                        files.append(os.path.join(root, name))
        self.assertGreaterEqual(len(files), 13)
        for path in files:
            with self.subTest(path=os.path.relpath(path, ROOT)):
                proc, doc = check_json(path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(doc["ok"])
                self.assertEqual(doc["command"], "check")
                self.assertEqual(doc["summary"]["errors"], 0)
                self.assertEqual(doc["checks_skipped"],
                                 ["embedded_tests"])
                self.assertIn("contracts", doc)
                self.assertEqual(doc["contracts"]["broken"], 0)

    def test_study_tasks_directory(self):
        proc, doc = check_json(
            os.path.join(ROOT, "examples", "study_tasks"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(doc["ok"])
        # User contracts only: stdlib contracts are not counted.
        self.assertGreater(doc["contracts"]["unproven"], 0)
        warnings = [d for d in doc["diagnostics"]
                    if d["code"] == "ONX-W8002"]
        self.assertEqual(len(warnings),
                         doc["contracts"]["unproven"])


class GoldenCrossTest(unittest.TestCase):
    # Declared exceptions: check does not run embedded tests
    # (E7201 failing test, W8001 no tests), does not run the
    # program (E7301), and never invokes rustc (E7002 missing,
    # E9001 rejecting).  Those golden programs are valid to
    # check; every other erroneous golden must fail with the
    # same code build/emit fails with.
    # ONX-E7501 (not formatted, 5.2 preparation) is a fmt
    # --check verdict on a valid program; check must pass it.
    PASSES_CHECK = {"ONX-E7002", "ONX-E7201", "ONX-E7301",
                    "ONX-E7501", "ONX-E9001", "ONX-W8001",
                    "ONX-W8002"}

    def test_golden_codes_cross_check(self):
        active = sorted(
            code for code, entry in diagnostics.REGISTRY.items()
            if entry["status"] == "active")
        for code in active:
            with self.subTest(code=code), \
                    tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(GOLDEN, code + ".onx"),
                          encoding="utf-8") as f:
                    source = f.read()
                if code == "ONX-E7001":
                    proc, doc = check_json("missing.onx", cwd=tmp)
                elif code == "ONX-E7101":
                    proc = run_onx(["check", "--format", "json"],
                                   cwd=tmp)
                    doc = json.loads(proc.stdout)
                elif code in ("ONX-E7401", "ONX-E7402",
                              "ONX-E7403", "ONX-E7404"):
                    # Package goldens (5.4 preparation): the
                    # same project scenario as the diagnostics
                    # golden, but check itself must fail with
                    # the package code before compiling.
                    write(tmp, "greeter/onx.toml",
                          '[package]\nname = "greeter"\n'
                          'version = "1.0.0"\nedition = 1\n')
                    write(tmp, "greeter/greeter.onx", source)
                    dep = ('greeter = { version = "1.0.0", '
                           'path = "../greeter" }')
                    if code == "ONX-E7403":
                        dep = ('greeter = { version = "9.9.9", '
                               'path = "../greeter" }')
                    elif code == "ONX-E7404":
                        dep = ('greeter = { version = "1.0.0", '
                               'url = "https://example.invalid/'
                               'greeter" }')
                    write(tmp, "app/onx.toml",
                          '[package]\nname = "app"\n'
                          'version = "0.1.0"\nedition = 1\n'
                          '[dependencies]\n' + dep + "\n")
                    write(tmp, "app/main.onx",
                          "import greeter\n\n"
                          "def main() -> None:\n"
                          "    print(greeter.greet())\n")
                    if code == "ONX-E7402":
                        for sub in ("lock", "install"):
                            setup = run_onx(["pkg", sub, "app"],
                                            cwd=tmp)
                            self.assertEqual(
                                setup.returncode, 0, setup.stderr)
                        with open(os.path.join(
                                tmp, "app", ".onx", "packages",
                                "greeter", "greeter.onx"),
                                "ab") as f:
                            f.write(b" ")
                    proc, doc = check_json("app", cwd=tmp)
                elif code == "ONX-E5002":
                    write(tmp, "main.onx", source)
                    write(tmp, "helper.onx",
                          "import main\n\ndef value() -> int:\n"
                          "    return 1\n")
                    proc, doc = check_json("main.onx", cwd=tmp)
                else:
                    write(tmp, code + ".onx", source)
                    proc, doc = check_json(code + ".onx", cwd=tmp)
                codes = [d["code"] for d in doc["diagnostics"]]
                if code in self.PASSES_CHECK:
                    self.assertEqual(proc.returncode, 0,
                                     (code, proc.stderr))
                    self.assertTrue(doc["ok"], code)
                    if code == "ONX-W8002":
                        self.assertIn(code, codes)
                        self.assertEqual(
                            doc["contracts"]["unproven"], 1)
                    if code == "ONX-W8001":
                        # Tests are skipped, declared, not warned.
                        self.assertNotIn(code, codes)
                        self.assertIn("embedded_tests",
                                      doc["checks_skipped"])
                else:
                    # Usage errors keep exit 2, as in build.
                    self.assertEqual(
                        proc.returncode,
                        2 if code == "ONX-E7101" else 1,
                        (code, proc.stderr))
                    self.assertFalse(doc["ok"], code)
                    self.assertIn(code, codes)


class MultiErrorTest(unittest.TestCase):
    def test_three_independent_errors_no_cascade(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "multi.onx",
                  'def a() -> int:\n    return "x"\n'
                  'def b() -> int:\n    return missing_name\n'
                  'def c(xs: list[int]) -> int:\n'
                  '    ys = xs\n    return 1\n'
                  'print(a())\n')
            proc, doc = check_json("multi.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", 2), ("ONX-E2001", 4),
                 ("ONX-E2004", 6)])

    def test_top_level_cascade_suppressed(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "cascade.onx",
                  'x: int = "no"\nprint(x + 1)\n'
                  'y: int = "also no"\nprint(y)\n')
            proc, doc = check_json("cascade.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # x failing must not cascade into print(x + 1);
            # y is independent and still reported.
            self.assertEqual(
                [d["span"]["start"]["line"]
                 for d in doc["diagnostics"]], [1, 3])

    def test_fifty_cap_with_truncation_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = "".join(
                f'def f{i}() -> int:\n    return "x"\n'
                for i in range(60))
            write(tmp, "many.onx", source)
            proc, doc = check_json("many.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # 50 diagnostics in total: 49 errors plus the
            # truncation warning, last, in JSON and text.
            self.assertEqual(len(doc["diagnostics"]), 50)
            self.assertEqual(doc["summary"],
                             {"errors": 49, "warnings": 1,
                              "notes": 0})
            truncation = doc["diagnostics"][-1]
            self.assertEqual(truncation["code"], "ONX-W8003")
            self.assertEqual(truncation["data"]["shown"], 49)
            self.assertEqual(truncation["data"]["dropped"], 11)
            self.assertIn("49 of 60 diagnostics",
                          truncation["message"]["en"])
            self.assertIn("اتقصّت",
                          truncation["message"]["ar"])
            text = run_onx(["check", "many.onx"], cwd=tmp)
            self.assertIn("diagnostic list truncated",
                          text.stderr)
            self.assertIn("49 error(s), 1 warning(s)",
                          text.stderr)
            diag_lines = [line for line in
                          text.stderr.splitlines()
                          if line.startswith(("error: ",
                                              "warning: "))]
            self.assertEqual(len(diag_lines), 50)
            self.assertIn("truncated", diag_lines[-1])

    def test_collect_bound_declares_at_least_count(self):
        # Third 5.3 review, break 5: a file with thousands of
        # errors took seconds to collect all of them before
        # the 50-diagnostic cap applied.  Collection is now
        # bounded per entry (1000) and classification is
        # cached by template; past the bound the truncation
        # count is declared a lower bound, never exact.
        with tempfile.TemporaryDirectory() as tmp:
            source = "def main() -> None:\n" + "".join(
                f"    print(undefined_{i})\n" for i in range(2000))
            write(tmp, "many.onx", source)
            started = time.monotonic()
            proc, doc = check_json("many.onx", cwd=tmp)
            elapsed = time.monotonic() - started
            self.assertEqual(proc.returncode, 1)
            self.assertLess(elapsed, 10,
                            f"2000-error check took {elapsed:.2f}s")
            self.assertEqual(len(doc["diagnostics"]), 50)
            truncation = doc["diagnostics"][-1]
            self.assertEqual(truncation["code"], "ONX-W8003")
            self.assertEqual(truncation["data"]["shown"], 49)
            self.assertEqual(truncation["data"]["dropped"], 951)
            self.assertTrue(truncation["data"]["at_least"])
            self.assertIn("at least", truncation["message"]["en"])
            self.assertIn("على الأقل", truncation["message"]["ar"])

    def test_multiple_broken_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "broken2.onx",
                  "def f(x: int) -> int:\n"
                  "    ensures result > x\n    return x\n"
                  "def g(x: int) -> int:\n"
                  "    ensures result < x\n    return x\n"
                  "print(f(1) + g(1))\n")
            proc, doc = check_json("broken2.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E3001", "ONX-E3001"])
            self.assertEqual(doc["contracts"]["broken"], 2)


class ContractModeTest(unittest.TestCase):
    BROKEN = ("def f(x: int) -> int:\n"
              "    ensures result > x\n    return x\n"
              "print(f(1))\n")
    UNPROVEN = ("def square(n: int) -> int:\n"
                "    requires n >= 0\n"
                "    ensures result >= 0\n"
                "    total = 0\n    i = 0\n"
                "    while i < n:\n"
                "        total += n\n        i += 1\n"
                "    return total\nprint(square(3))\n")

    def test_broken_contract_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "broken.onx", self.BROKEN)
            proc = run_onx(["check", "broken.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("contract broken", proc.stderr)
            self.assertIn("counterexample", proc.stderr)

    def test_unproven_passes_with_counted_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "unproven.onx", self.UNPROVEN)
            proc, doc = check_json("unproven.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(doc["ok"])
            self.assertEqual(doc["contracts"]["unproven"], 1)
            self.assertIn("1 unproven", proc.stderr)
            text = run_onx(["check", "unproven.onx"], cwd=tmp)
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("1 unproven", text.stdout)
            self.assertIn("embedded tests not run", text.stdout)

    def test_fast_skips_verifier_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "broken.onx", self.BROKEN)
            proc = run_onx(["check", "--fast", "broken.onx"],
                           cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("contracts skipped (--fast)",
                          proc.stdout)
            proc, doc = check_json("broken.onx", cwd=tmp,
                                   extra=["--fast"])
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(doc["ok"])
            self.assertNotIn("contracts", doc)
            self.assertEqual(doc["checks_skipped"],
                             ["contracts", "embedded_tests"])

    def test_deny_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "unproven.onx", self.UNPROVEN)
            proc = run_onx(
                ["check", "--deny-warnings", "unproven.onx"],
                cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("--deny-warnings", proc.stderr)
            proc, doc = check_json(
                "unproven.onx", cwd=tmp,
                extra=["--deny-warnings"])
            self.assertEqual(proc.returncode, 1)
            self.assertFalse(doc["ok"])

    def test_fast_and_deny_only_valid_with_check(self):
        for argv in (["build", "--fast", "x.onx"],
                     ["build", "--deny-warnings", "x.onx"],
                     ["check", "-o", "out", "x.onx"],
                     ["check", "--unchecked-overflow", "x.onx"],
                     ["check", "--tests", "x.onx"]):
            with self.subTest(argv=argv):
                proc = run_onx(argv)
                self.assertEqual(proc.returncode, 2, proc.stderr)


class DirectoryTest(unittest.TestCase):
    def test_unimported_file_in_directory_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx", 'print("hi")\n')
            write(tmp, "proj/orphan.onx",
                  'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["file"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", "proj/orphan.onx")])

    def test_directory_without_main_checks_every_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/a.onx", 'print("a")\n')
            write(tmp, "proj/b.onx",
                  'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ONX-E1001",
                          [d["code"] for d in doc["diagnostics"]])

    def test_empty_directory_is_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "empty"))
            proc, doc = check_json("empty", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(doc["diagnostics"][0]["code"],
                             "ONX-E7001")
            self.assertIn("no .onx files",
                          doc["diagnostics"][0]["message"]["en"])

    def test_shared_import_error_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/helper.onx",
                  'def g() -> int:\n    return "no"\n')
            write(tmp, "proj/a.onx",
                  "import helper\nprint(helper.g())\n")
            write(tmp, "proj/b.onx",
                  "import helper\nprint(helper.g())\n")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            errors = [d for d in doc["diagnostics"]
                      if d["severity"] == "error"]
            self.assertEqual(len(errors), 1, doc["diagnostics"])


class NoWriteNoRustcTest(unittest.TestCase):
    def _tree_hashes(self, root):
        hashes = {}
        for base, _dirs, names in os.walk(root):
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as f:
                    hashes[os.path.relpath(path, root)] = \
                        hashlib.sha256(f.read()).hexdigest()
        return hashes

    def test_check_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = os.path.join(tmp, "tool")
            os.makedirs(tool)
            for name in ("onx", "onyx.py", "frontend.py",
                         "verifier.py", "diagnostics.py", "formatter.py",
                         "packages.py",
                         "diagnostics_registry.json"):
                shutil.copy(os.path.join(ROOT, name),
                            os.path.join(tool, name))
            shutil.copytree(os.path.join(ROOT, "stdlib"),
                            os.path.join(tool, "stdlib"))
            write(tmp, "proj/main.onx",
                  "import helper\nprint(helper.value())\n")
            write(tmp, "proj/helper.onx",
                  "def value() -> int:\n    return 1\n")
            before = self._tree_hashes(tmp)
            proc = subprocess.run(
                [sys.executable, os.path.join(tool, "onx"),
                 "check", os.path.join(tmp, "proj")],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(before, self._tree_hashes(tmp))
            self.assertFalse(os.path.exists(
                os.path.join(tool, "__pycache__")))

    def test_check_without_rustc_build_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx",
                  'test "t":\n    assert 1 == 1\nprint(1)\n')
            env = dict(os.environ)
            env["HOME"] = os.path.join(tmp, "home")
            env["USERPROFILE"] = env["HOME"]
            env["PATH"] = os.path.join(tmp, "no-such-bin")
            os.makedirs(env["HOME"])
            proc = run_onx(["check", "main.onx"], cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = run_onx(
                ["build", "--format", "json", "main.onx",
                 "-o", "prog"], cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 1)
            doc = json.loads(proc.stdout)
            self.assertIn("ONX-E7002",
                          [d["code"] for d in doc["diagnostics"]])
            self.assertFalse(os.path.exists(
                os.path.join(tmp, "prog")))


class Review51BreaksTest(unittest.TestCase):
    """Permanent cases for the adversarial 5.1 review breaks
    (PLAN.md): each numbered break gets a failing-before case."""

    # (1) directory walk policy
    def test_symlinked_dir_followed_cycle_safe_excluded_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx", 'print("hi")\n')
            write(tmp, "outside/orphan.onx",
                  'def g() -> int:\n    return "no"\n')
            try:
                os.symlink(os.path.join(tmp, "outside"),
                           os.path.join(tmp, "proj", "sub"),
                           target_is_directory=True)
                os.symlink(os.path.join(tmp, "proj"),
                           os.path.join(tmp, "outside", "loop"),
                           target_is_directory=True)
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"symlinks unavailable: {e}")
            for excluded in (".git", "__pycache__", ".venv"):
                write(tmp, f"proj/{excluded}/bad.onx",
                      'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # The broken orphan behind the symlink is found
            # once; the cycle does not loop or duplicate it,
            # and excluded dirs contribute nothing.
            self.assertEqual(
                [(d["code"], d["span"]["file"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", "proj/sub/orphan.onx")])
            # Pointing check at an excluded dir walks it.
            proc, doc = check_json("proj/.git", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ONX-E1001",
                          [d["code"] for d in doc["diagnostics"]])

    def test_unreadable_directory_is_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx", 'print("hi")\n')
            write(tmp, "proj/sub/orphan.onx",
                  'def g() -> int:\n    return "no"\n')
            real_scandir = os.scandir

            def fake_scandir(path="."):
                if os.path.basename(str(path)) == "sub":
                    raise PermissionError(
                        13, "Permission denied", str(path))
                return real_scandir(path)

            with mock.patch.object(onyx_module.os, "scandir",
                                   fake_scandir):
                files, errors = onyx_module._check_dir_files(
                    os.path.join(tmp, "proj"))
            self.assertEqual([os.path.basename(f) for f in files],
                             ["main.onx"])
            self.assertEqual(len(errors), 1)
            self.assertEqual(errors[0].code, "ONX-E7001")
            self.assertIn("cannot read directory",
                          errors[0].diagnostic.message_en)

    def test_broken_symlink_is_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx", 'print("hi")\n')
            try:
                os.symlink(os.path.join(tmp, "nowhere"),
                           os.path.join(tmp, "proj", "dangling"))
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"symlinks unavailable: {e}")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E7001"])
            self.assertIn("broken symlink",
                          doc["diagnostics"][0]["message"]["en"])

    def test_unreadable_file_message_names_real_cause(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "m.onx", "print(1)\n")
            with mock.patch.object(
                    onyx_module.os, "open",
                    side_effect=PermissionError(
                        13, "Permission denied", path)):
                with self.assertRaises(
                        onyx_module.OnyxError) as caught:
                    onyx_module.read_source(path)
            message = caught.exception.diagnostic.message_en
            self.assertIn("cannot read", message)
            self.assertIn("Permission denied", message)
            self.assertNotIn("not a regular file", message)

    # (2) one contract counted once; hardlink duplicate
    def test_contract_counted_once_without_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/helper.onx",
                  "def f(x: int) -> int:\n"
                  "    ensures result > x\n    return x\n"
                  "def good(x: int) -> int:\n"
                  "    requires x >= 0\n"
                  "    ensures result >= 0\n"
                  "    return x\n")
            write(tmp, "proj/a.onx",
                  "import helper\nprint(helper.f(1) + helper.good(1))\n")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E3001"])
            self.assertEqual(doc["contracts"],
                             {"proven": 2, "unproven": 0,
                              "broken": 1})

    def test_unproven_contract_counted_once_without_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/helper.onx",
                  "def f(n: int) -> int:\n"
                  "    requires n >= 0\n"
                  "    ensures result >= 0\n"
                  "    total = 0\n    i = 0\n"
                  "    while i < n:\n"
                  "        total += n\n        i += 1\n"
                  "    return total\n")
            write(tmp, "proj/a.onx",
                  "import helper\n"
                  "def call(n: int) -> int:\n"
                  "    return helper.f(n * n)\n"
                  "print(call(3))\n")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # requires + ensures: two contracts, not four.
            self.assertEqual(doc["contracts"]["unproven"], 2)
            self.assertEqual(
                len([d for d in doc["diagnostics"]
                     if d["code"] == "ONX-W8002"]), 2)

    def test_hardlink_duplicate_checked_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx", 'print("hi")\n')
            target = write(tmp, "proj/bad.onx",
                           'def g() -> int:\n    return "no"\n')
            try:
                os.link(target, os.path.join(tmp, "proj",
                                             "alias.onx"))
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"hardlinks unavailable: {e}")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 1)
            self.assertEqual(doc["diagnostics"][0]["code"],
                             "ONX-E1001")

    # (3) ui duplicate + element errors hiding actions
    def test_ui_function_error_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  'def f() -> int:\n    return "no"\n'
                  'ui App:\n    window title="t"\n'
                  '    state n = 0\n    text f"{f()}"\n'
                  '    action go:\n        n = f()\n'
                  '    button "go" on_click=go\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", 2)])

    def test_ui_element_errors_do_not_hide_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  'ui App:\n    window title="t"\n'
                  '    state n = 0\n'
                  '    text f"{missing1}"\n'
                  '    text f"{missing2}"\n'
                  '    action go:\n        n = "no"\n'
                  '    button "go" on_click=go\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E6001", 4), ("ONX-E6001", 5),
                 ("ONX-E1001", 7)])

    # (4) cap includes warnings; text/JSON identical
    def test_cap_includes_warnings_text_json_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = "".join(
                f"def f{i}(n: int) -> int:\n"
                f"    ensures result >= 0\n"
                f"    total = 0\n    i = 0\n"
                f"    while i < n:\n"
                f"        total += n\n        i += 1\n"
                f"    return total\n" for i in range(60))
            write(tmp, "m.onx", source + "print(f0(1))\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(doc["diagnostics"]), 50)
            self.assertEqual(doc["diagnostics"][-1]["code"],
                             "ONX-W8003")
            self.assertEqual(doc["summary"]["warnings"], 50)
            self.assertEqual(doc["contracts"]["unproven"], 60)
            text = run_onx(["check", "m.onx"], cwd=tmp)
            self.assertIn("0 error(s), 50 warning(s)",
                          text.stdout)
            self.assertIn("49 of 60 diagnostics", text.stderr)

    def test_cap_mixed_errors_kept_before_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors = "".join(
                f'def e{i}() -> int:\n    return "x"\n'
                for i in range(40))
            warnings = "".join(
                f"def w{i}(n: int) -> int:\n"
                f"    ensures result >= 0\n"
                f"    total = 0\n    i = 0\n"
                f"    while i < n:\n"
                f"        total += n\n        i += 1\n"
                f"    return total\n" for i in range(40))
            write(tmp, "m.onx", errors + warnings + "print(w0(1))\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 50)
            self.assertEqual(doc["summary"],
                             {"errors": 40, "warnings": 10,
                              "notes": 0})
            self.assertEqual(doc["diagnostics"][-1]["code"],
                             "ONX-W8003")
            text = run_onx(["check", "m.onx"], cwd=tmp)
            self.assertIn("40 error(s), 10 warning(s)",
                          text.stderr)

    # (5) requires not hidden
    def test_requires_not_hidden_behind_ensures(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  "def f(x: int) -> int:\n"
                  "    ensures result > x\n    return x\n"
                  "def g(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "print(f(1) + g(0))\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E3001", "ONX-E3002"])
            self.assertEqual(doc["contracts"]["broken"], 2)
            self.assertEqual(doc["contracts"]["unproven"], 0)

    def test_two_broken_requires_both_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  "def g(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "def h(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "print(g(0))\nprint(h(0))\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E3002", "ONX-E3002"])
            self.assertEqual(doc["contracts"]["broken"], 2)
            # Same expression, and no phantom broken behind a
            # false guard or in ui state (counter stays clean
            # in CorpusTest).
            write(tmp, "same.onx",
                  "def g(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "def h(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "print(g(0) + h(0))\n")
            proc, doc = check_json("same.onx", cwd=tmp)
            self.assertEqual(doc["contracts"]["broken"], 2)
            write(tmp, "guard.onx",
                  "def h(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n"
                  "if False:\n    print(h(0))\nprint(1)\n")
            proc, doc = check_json("guard.onx", cwd=tmp)
            self.assertNotIn(
                "ONX-E3002",
                [d["code"] for d in doc["diagnostics"]])

    # (6) no cache from any entry point
    def test_no_bytecode_cache_from_any_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = os.path.join(tmp, "tool")
            os.makedirs(tool)
            for name in ("onx", "onyx.py", "frontend.py",
                         "verifier.py", "diagnostics.py", "formatter.py",
                         "packages.py",
                         "diagnostics_registry.json"):
                shutil.copy(os.path.join(ROOT, name),
                            os.path.join(tool, name))
            shutil.copytree(os.path.join(ROOT, "stdlib"),
                            os.path.join(tool, "stdlib"))
            write(tmp, "proj/main.onx", "print(1)\n")
            entries = [
                [sys.executable, os.path.join(tool, "onx"),
                 "check", os.path.join(tmp, "proj")],
                [sys.executable, os.path.join(tool, "onyx.py"),
                 "check", os.path.join(tmp, "proj")],
                [sys.executable, "-m", "onyx", "check",
                 os.path.join(tmp, "proj")],
            ]
            for argv in entries:
                with self.subTest(argv=argv[1:3]):
                    proc = subprocess.run(
                        argv, cwd=tool, capture_output=True,
                        text=True, timeout=120)
                    self.assertEqual(proc.returncode, 0,
                                     proc.stderr)
                    for base, dirs, _files in os.walk(tmp):
                        self.assertNotIn("__pycache__", dirs,
                                         base)

    # (7) check --help/--version; duplicate flags documented
    def test_check_help_version_and_duplicate_flags(self):
        proc = run_onx(["check", "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("onx check", proc.stdout)
        proc = run_onx(["check", "--version"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("onx (ONYX)", proc.stdout)
        proc = run_onx(["check", "--format", "json", "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["command"], "check")
        self.assertTrue(doc["ok"])
        self.assertIn("onx check", doc["output"])
        proc = run_onx(["check", "--format", "json",
                        "--version"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("onx (ONYX)",
                      json.loads(proc.stdout)["output"])
        for argv in (["check", "--help", "junk"],
                     ["check", "--version", "junk"],
                     ["check", "m.onx", "--help"],
                     ["check", "--fast", "--fast", "m.onx"],
                     ["check", "--deny-warnings",
                      "--deny-warnings", "m.onx"]):
            with self.subTest(argv=argv):
                proc = run_onx(argv)
                self.assertEqual(proc.returncode, 2, proc.stderr)

    # section 2-4: three independent errors in one body
    def test_three_errors_in_one_body_no_cascade(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  'def f() -> int:\n    x: int = "a"\n'
                  '    print(x + 1)\n    y: int = "b"\n'
                  '    return "c"\nprint(f())\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # x's failure must not cascade into print(x + 1);
            # the three independent errors all report.
            self.assertEqual(
                [d["span"]["start"]["line"]
                 for d in doc["diagnostics"]], [2, 4, 5])
            write(tmp, "hdr.onx",
                  'def f() -> int:\n    if "no":\n'
                  '        x: int = "a"\n'
                  '    y: int = "b"\n    return 1\n'
                  'print(f())\n')
            proc, doc = check_json("hdr.onx", cwd=tmp)
            self.assertEqual(
                [d["span"]["start"]["line"]
                 for d in doc["diagnostics"]], [2, 3, 4])


class Review51SecondBreaksTest(unittest.TestCase):
    """Permanent cases for the second adversarial 5.1 review
    breaks (PLAN.md): each numbered break and note gets a
    failing-before case."""

    # (1) imported helper failure counted once in a directory
    def test_imported_helper_failure_counted_once(self):
        helpers = {
            "syntax": "def f(:\n",
            "lex": "def f() -> int:\n    return 1 $\n",
            "duplicate": ("def f() -> int:\n    return 1\n"
                          "def f() -> int:\n    return 2\n"),
            "structure": "struct S:\n    x: int\n    x: int\n",
            "signature": "def f(x) -> int:\n    return 1\n",
            # Raw NUL: rejected before the lexer runs; the
            # span must still name the helper (5.3 fifth
            # review), counted once like the others.
            "nul": "# docs \x00 here\ndef f() -> int:\n"
                   "    return 1\n",
        }
        arrangements = {
            "main": {"main.onx": "import helper\n"
                                  "print(1)\n"},
            "no-main-two-importers": {
                "a.onx": "import helper\nprint(1)\n",
                "b.onx": "import helper\nprint(2)\n"},
            "diamond": {
                "main.onx": "import a\nimport b\nprint(1)\n",
                "a.onx": "import helper\n"
                         "def fa() -> int:\n    return 1\n",
                "b.onx": "import helper\n"
                         "def fb() -> int:\n    return 2\n"},
        }
        for kind, helper in helpers.items():
            for arrangement, files in arrangements.items():
                with self.subTest(kind=kind,
                                  arrangement=arrangement):
                    with tempfile.TemporaryDirectory() as tmp:
                        for name, source in files.items():
                            write(tmp, f"proj/{name}", source)
                        write(tmp, "proj/helper.onx", helper)
                        proc, doc = check_json("proj", cwd=tmp)
                        self.assertEqual(proc.returncode, 1)
                        self.assertEqual(
                            len(doc["diagnostics"]), 1,
                            doc["diagnostics"])
                        self.assertEqual(
                            doc["diagnostics"][0]["span"]["file"],
                            "proj/helper.onx")
                        self.assertEqual(
                            doc["summary"]["errors"], 1)

    def test_nul_in_imported_helper_span_names_helper(self):
        # 5.3 fifth review: the pre-lexer NUL rejection in an
        # imported module carried no file, so `onx check
        # --format json` named the entry file at the helper's
        # line/column.  The span names the helper, at the
        # NUL's own position, however deep it sits.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx",
                  "import helper\nprint(helper.inc(1))\n")
            write(tmp, "helper.onx",
                  "# docs \x00 here\n"
                  "def inc(x: int) -> int:\n"
                  "    return x + 1\n")
            proc, doc = check_json("main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 1,
                             doc["diagnostics"])
            diag = doc["diagnostics"][0]
            self.assertEqual(diag["code"], "ONX-E0004")
            self.assertEqual(diag["span"]["file"], "helper.onx")
            self.assertEqual(diag["span"]["start"]["line"], 1)
            self.assertEqual(diag["span"]["start"]["column"], 8)
            # Deep in the helper, past the importer's end:
            # still the helper's line, not clamped to main.
            write(tmp, "helper.onx",
                  "\n" * 20 + "# \x00\n"
                  "def inc(x: int) -> int:\n"
                  "    return x + 1\n")
            proc, doc = check_json("main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 1,
                             doc["diagnostics"])
            diag = doc["diagnostics"][0]
            self.assertEqual(diag["code"], "ONX-E0004")
            self.assertEqual(diag["span"]["file"], "helper.onx")
            self.assertEqual(diag["span"]["start"]["line"], 21)
            self.assertEqual(diag["span"]["start"]["column"], 3)

    def test_unreadable_helper_counted_once(self):
        # Permission failure simulated at os.open (the suite
        # may run as root, where mode 000 still reads): the
        # import route and the orphan-entry route must report
        # the one unreadable cause once, in both arrangements.
        real_open = os.open

        def fake_open(path, flags, mode=0o777, **kwargs):
            if str(path).endswith("helper.onx"):
                raise PermissionError(
                    13, "Permission denied", str(path))
            return real_open(path, flags, mode, **kwargs)

        for entry in ("main.onx", "a.onx"):
            with self.subTest(entry=entry):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, f"proj/{entry}",
                          "import helper\nprint(helper.f())\n")
                    write(tmp, "proj/helper.onx",
                          "def f() -> int:\n    return 1\n")
                    stderr = io.StringIO()
                    with mock.patch.object(
                            onyx_module.os, "open", fake_open):
                        with contextlib.redirect_stderr(stderr):
                            rc = onyx_module.cmd_check(
                                os.path.join(tmp, "proj"))
                    self.assertEqual(rc, 1)
                    self.assertEqual(
                        stderr.getvalue().count(
                            "cannot read the source file"), 1,
                        stderr.getvalue())
                    self.assertIn("1 error(s)",
                                  stderr.getvalue())

    def test_fifo_and_broken_link_helper_counted_once(self):
        for kind in ("fifo", "broken"):
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "proj/main.onx",
                          "import helper\nprint(helper.f())\n")
                    helper = os.path.join(tmp, "proj",
                                          "helper.onx")
                    try:
                        if kind == "fifo":
                            os.mkfifo(helper)
                        else:
                            os.symlink(
                                os.path.join(tmp, "proj",
                                             "nowhere"), helper)
                    except (OSError, NotImplementedError,
                            AttributeError) as e:
                        # os.mkfifo does not exist on Windows
                        # (AttributeError, run 68's one error).
                        self.skipTest(f"{kind} unavailable: {e}")
                    proc, doc = check_json("proj", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(len(doc["diagnostics"]), 1,
                                     doc["diagnostics"])

    # (2) poison crosses into nested bodies, never leaks out
    def test_poison_crosses_nested_bodies(self):
        bodies = {
            "if": "if True:\n    print(y + 1)\n",
            "while": "while True:\n    print(y + 1)\n"
                     "    break\n",
            "for": "for i in range(1):\n    print(y + 1)\n",
            "match": "match 1:\n    case 1:\n"
                     "        print(y + 1)\n"
                     "    case _:\n        print(0)\n",
            "deep": "if True:\n    while True:\n"
                    "        for i in range(1):\n"
                    "            print(y + 1)\n"
                    "        break\n",
            "header": "if y > 0:\n    print(1)\n",
        }
        for kind, body in bodies.items():
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx",
                          'y: int = "a"\n' + body)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    # The failed definition alone; no phantom
                    # undefined "y" from the nested body.
                    self.assertEqual(
                        [(d["code"],
                          d["span"]["start"]["line"])
                         for d in doc["diagnostics"]],
                        [("ONX-E1001", 1)])
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "fn.onx",
                  'def f() -> int:\n    y: int = "a"\n'
                  "    if True:\n        return y + 1\n"
                  "    return 0\nprint(f())\n"
                  'test "t":\n    z: int = "b"\n'
                  "    while True:\n"
                  "        assert z + 1 > 0\n"
                  "        break\n")
            proc, doc = check_json("fn.onx", cwd=tmp)
            self.assertEqual(
                [d["span"]["start"]["line"]
                 for d in doc["diagnostics"]], [2, 8])

    def test_poison_does_not_leak_or_hide_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Failed inside a branch: a genuine use after the
            # branch is still undefined (no leak), while an
            # independent nested error still reports.
            write(tmp, "m.onx",
                  'y: int = "a"\n'
                  "if True:\n    print(y + 1)\n"
                  "    print(missing)\n"
                  '    z: int = "b"\n'
                  "print(z + 1)\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            # z was declared (with a bad value) inside the
            # branch, so the use after it is the true
            # created-inside-a-block error, not undefined.
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", 1), ("ONX-E2001", 4),
                 ("ONX-E1001", 5), ("ONX-E2006", 6)])

    def test_poison_crosses_nested_ui_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  'ui App:\n    window title="t"\n'
                  "    state n = 0\n"
                  '    text "hi"\n'
                  "    action go:\n"
                  '        y: int = "a"\n'
                  "        if True:\n"
                  "            n = y + 1\n"
                  "        while True:\n"
                  "            n = y + 2\n"
                  "            break\n"
                  "        for i in range(1):\n"
                  "            n = y + 3\n"
                  '    button "go" on_click=go\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", 6)])

    # (3) -m cache: prior preserved, prefix cleaned, stale
    # residue declared (loader overwrites before ONYX runs;
    # the loader-written file is removed, stale bytes are
    # not restored -- see PLAN.md / design section 4).
    def _tool_copy(self, tmp):
        tool = os.path.join(tmp, "tool")
        os.makedirs(tool)
        for name in ("onx", "onyx.py", "frontend.py",
                     "verifier.py", "diagnostics.py", "formatter.py",
                         "packages.py",
                     "diagnostics_registry.json"):
            shutil.copy(os.path.join(ROOT, name),
                        os.path.join(tool, name))
        shutil.copytree(os.path.join(ROOT, "stdlib"),
                        os.path.join(tool, "stdlib"))
        write(tmp, "proj/main.onx", "print(1)\n")
        return tool

    def _pyc_files(self, base):
        found = []
        for root, _dirs, names in os.walk(base):
            for name in names:
                if name.endswith(".pyc"):
                    found.append(os.path.join(root, name))
        return sorted(found)

    def test_m_entry_preserves_prior_cache_and_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = self._tool_copy(tmp)
            proc = subprocess.run(
                [sys.executable, "-m", "onyx", "--version"],
                cwd=tool, capture_output=True, text=True,
                timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            warm = self._pyc_files(tool)
            self.assertTrue(any(
                os.path.basename(p).startswith("onyx.")
                for p in warm), warm)
            # Clock skew: a valid warm cache stamped in the
            # future is a prior file, not this run's writing.
            future = time.time() + 86400
            for path in warm:
                os.utime(path, (future, future))
            def snapshot(path):
                with open(path, "rb") as f:
                    return f.read(), os.stat(path).st_mtime

            before = {p: snapshot(p) for p in warm}
            proc = subprocess.run(
                [sys.executable, "-m", "onyx", "check",
                 os.path.join(tmp, "proj")],
                cwd=tool, capture_output=True, text=True,
                timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            after = {p: snapshot(p)
                     if os.path.exists(p) else None
                     for p in warm}
            self.assertEqual(before, after)
        with tempfile.TemporaryDirectory() as tmp:
            tool = self._tool_copy(tmp)
            prefix = os.path.join(tmp, "prefix")
            env = dict(os.environ,
                       PYTHONPYCACHEPREFIX=prefix)
            proc = subprocess.run(
                [sys.executable, "-m", "onyx", "check",
                 os.path.join(tmp, "proj")],
                cwd=tool, env=env, capture_output=True,
                text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # No ONYX tool cache is left under the prefix
            # (CPython's own stdlib startup cache there is
            # written before ONYX code runs; declared).
            left = [p for p in self._pyc_files(prefix)
                    if os.path.basename(p).startswith(
                        ("onyx.", "frontend.", "verifier.",
                         "diagnostics."))]
            self.assertEqual(left, [])
            self.assertEqual(self._pyc_files(tool), [])

    def test_m_entry_stale_cache_declared_residue(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = self._tool_copy(tmp)
            subprocess.run(
                [sys.executable, "-m", "onyx", "--version"],
                cwd=tool, capture_output=True, text=True,
                timeout=120)
            source = os.path.join(tool, "onyx.py")
            with open(source, "a", encoding="utf-8") as f:
                f.write("\n# stale-cache marker\n")
            proc = subprocess.run(
                [sys.executable, "-m", "onyx", "check",
                 os.path.join(tmp, "proj")],
                cwd=tool, capture_output=True, text=True,
                timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # The loader overwrote the stale onyx cache
            # before ONYX ran; check removes the file it
            # wrote rather than leaving a fresh cache behind.
            left = [os.path.basename(p)
                    for p in self._pyc_files(tool)]
            self.assertFalse(any(
                name.startswith("onyx.") for name in left),
                left)

    # Notes: 444 directory message; .ONX extension policy
    def test_traverseless_directory_names_permission(self):
        # Mode 444 (list, no traverse): lstat of the file
        # inside fails with permission, simulated here so
        # the case also holds when the suite runs as root.
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "sub/orphan.onx", "print(1)\n")
            with mock.patch.object(
                    onyx_module.os, "lstat",
                    side_effect=PermissionError(
                        13, "Permission denied", path)):
                with self.assertRaises(
                        onyx_module.OnyxError) as caught:
                    onyx_module.read_source(path)
            message = caught.exception.diagnostic.message_en
            self.assertIn("cannot read", message)
            self.assertIn("Permission denied", message)
            self.assertNotIn("not found", message)

    def test_uppercase_extension_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            # An orphan .ONX is project source: never a
            # silent success beside a clean main.
            write(tmp, "proj/main.onx", "print(1)\n")
            write(tmp, "proj/upper.ONX",
                  'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["file"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", "proj/upper.ONX")])
            # A lone MAIN.ONX is the directory entry point,
            # and pointing check at a .ONX file checks it.
            write(tmp, "only/MAIN.ONX", "print(1)\n")
            proc, doc = check_json("only", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(doc["ok"])
            proc, doc = check_json("proj/upper.ONX", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 1)


class Review51ThirdBreaksTest(unittest.TestCase):
    """Permanent cases for the third adversarial 5.1 review
    breaks and notes (PLAN.md)."""

    # (1) one import cycle, one diagnostic, any rotation
    def test_import_cycle_counted_once_any_entry(self):
        arrangements = {
            "no-main": {
                "a.onx": "import b\ndef fa() -> int:\n"
                         "    return 1\n",
                "b.onx": "import a\ndef fb() -> int:\n"
                         "    return 2\n"},
            "main-and-orphan": {
                "main.onx": "import a\nprint(1)\n",
                "a.onx": "import b\ndef fa() -> int:\n"
                         "    return 1\n",
                "b.onx": "import a\ndef fb() -> int:\n"
                         "    return 2\n",
                "orphan.onx": "import b\nprint(2)\n"},
            "three-cycle": {
                "a.onx": "import b\ndef fa() -> int:\n"
                         "    return 1\n",
                "b.onx": "import c\ndef fb() -> int:\n"
                         "    return 2\n",
                "c.onx": "import a\ndef fc() -> int:\n"
                         "    return 3\n"},
        }
        for arrangement, files in arrangements.items():
            with self.subTest(arrangement=arrangement):
                with tempfile.TemporaryDirectory() as tmp:
                    for name, source in files.items():
                        write(tmp, f"proj/{name}", source)
                    proc, doc = check_json("proj", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(
                        [d["code"] for d in doc["diagnostics"]],
                        ["ONX-E5002"], doc["diagnostics"])
                    self.assertEqual(doc["summary"]["errors"], 1)

    def test_import_cycle_does_not_fill_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(60):
                write(tmp, f"proj/m{i}.onx",
                      f"import m{(i + 1) % 60}\n"
                      f"def f{i}() -> int:\n    return {i}\n")
            write(tmp, "proj/bad.onx",
                  'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # The cycle once plus the independent error; no
            # rotations filling the cap, no truncation.
            self.assertEqual(
                sorted(d["code"] for d in doc["diagnostics"]),
                ["ONX-E1001", "ONX-E5002"])
            self.assertNotIn(
                "ONX-W8003",
                [d["code"] for d in doc["diagnostics"]])

    def test_two_distinct_cycles_both_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            for first, second in (("a", "b"), ("c", "d")):
                write(tmp, f"proj/{first}.onx",
                      f"import {second}\n"
                      f"def f{first}() -> int:\n"
                      "    return 1\n")
                write(tmp, f"proj/{second}.onx",
                      f"import {first}\n"
                      f"def f{second}() -> int:\n"
                      "    return 2\n")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E5002", "ONX-E5002"])

    # (2) poisoned name rebound in a block: no phantom E2006
    def test_poison_rebind_in_block_no_e2006(self):
        cases = {
            "if": 'y: int = "a"\nif True:\n    y = 5\n'
                  "print(y + 1)\n",
            "while": 'y: int = "a"\nwhile True:\n    y = 5\n'
                     "    break\nprint(y + 1)\n",
            "match": 'y: int = "a"\nmatch 1:\n    case 1:\n'
                     "        y = 5\n    case _:\n"
                     "        print(0)\nprint(y + 1)\n",
            "for": 'y: int = "a"\nfor y in range(1):\n'
                   "    print(y)\nprint(y + 1)\n",
            "case": "def f() -> result[int]:\n"
                    "    return ok(1)\n"
                    'y: int = "a"\nmatch f():\n'
                    "    case ok(y):\n        print(y)\n"
                    "    case err(e):\n        print(e)\n"
                    "print(y + 1)\n",
            "function": 'def f() -> int:\n    y: int = "a"\n'
                        "    if True:\n        y = 5\n"
                        "    return y + 1\nprint(f())\n",
            "test": 'test "t":\n    y: int = "a"\n'
                    "    while True:\n        y = 5\n"
                    "        break\n    assert y + 1 > 0\n",
            "ui-if": 'ui App:\n    window title="t"\n'
                     "    state n = 0\n"
                     '    text "hi"\n    action go:\n'
                     '        y: int = "a"\n'
                     "        if True:\n            y = 5\n"
                     "        n = y + 1\n"
                     '    button "go" on_click=go\n',
            "ui-while": 'ui App:\n    window title="t"\n'
                        "    state n = 0\n"
                        '    text "hi"\n    action go:\n'
                        '        y: int = "a"\n'
                        "        while True:\n"
                        "            y = 5\n"
                        "            break\n"
                        "        n = y + 1\n"
                        '    button "go" on_click=go\n',
            "ui-for": 'ui App:\n    window title="t"\n'
                      "    state n = 0\n"
                      '    text "hi"\n    action go:\n'
                      '        y: int = "a"\n'
                      "        for y in range(1):\n"
                      "            n = y\n"
                      "        n = y + 1\n"
                      '    button "go" on_click=go\n',
        }
        for kind, source in cases.items():
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    # The failed definition alone; no
                    # misleading E2006 from the later use.
                    self.assertEqual(
                        [d["code"] for d in doc["diagnostics"]],
                        ["ONX-E1001"], doc["diagnostics"])

    def test_genuine_block_local_e2006_still_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            # No failed outer definition: created-inside-a-
            # block is the true cause and still reports, and
            # an independent error after a poisoned rebind
            # is not hidden either.
            write(tmp, "m.onx",
                  "if True:\n    y = 5\nprint(y + 1)\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(
                [d["code"] for d in doc["diagnostics"]],
                ["ONX-E2006"])
            write(tmp, "n.onx",
                  'y: int = "a"\nif True:\n    y = 5\n'
                  'print(y + 1)\nz: int = "b"\n')
            proc, doc = check_json("n.onx", cwd=tmp)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", 1), ("ONX-E1001", 5)])

    # Note: span spelling proj/. and proj/sub/..
    def test_directory_path_spellings_same_json_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/orphan.onx",
                  'def g() -> int:\n    return "no"\n')
            os.makedirs(os.path.join(tmp, "proj", "sub"))
            outputs = []
            for form in ("proj", "./proj", "proj/", "proj//",
                         "proj/.", "proj/sub/..",
                         os.path.join(tmp, "proj")):
                with self.subTest(form=form):
                    proc = run_onx(
                        ["check", "--format", "json", form],
                        cwd=tmp)
                    self.assertEqual(proc.returncode, 1,
                                     proc.stderr)
                    outputs.append(proc.stdout)
                    doc = json.loads(proc.stdout)
                    self.assertEqual(
                        doc["diagnostics"][0]["span"]["file"],
                        "proj/orphan.onx")
            self.assertEqual(len(set(outputs)), 1)

    def test_display_path_short_long_spelling(self):
        # Run 68: on Windows the entry dir spelled with an
        # 8.3 short component (RUNNER~1) while the diagnostic
        # file was spelled long (runneradmin), so relpath
        # escaped the tree and spans collapsed to the
        # basename (helper.onx, not proj/helper.onx).  Both
        # sides expand through _long_path first.
        mapping = {"/short/proj": "/long/proj",
                   "/short": "/long"}
        def fake_long(path):
            for short, long in mapping.items():
                if path == short or path.startswith(short + "/"):
                    return long + path[len(short):]
            return path
        with mock.patch.object(onyx_module, "_long_path",
                               fake_long):
            self.assertEqual(
                onyx_module._display_path(
                    "/long/proj/helper.onx", "/short"),
                "proj/helper.onx")
            self.assertEqual(
                onyx_module._display_path(
                    "/short/proj/helper.onx", "/long"),
                "proj/helper.onx")
            # Genuinely outside still reduces to basename.
            self.assertEqual(
                onyx_module._display_path(
                    "/elsewhere/helper.onx", "/short"),
                "helper.onx")

    def test_directory_symlink_dotdot_walks_resolved(self):
        # proj/link/.. is the link target's parent, not
        # proj: lexical cancellation would check the wrong
        # directory silently.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "elsewhere/orphan.onx",
                  'def g() -> int:\n    return "no"\n')
            write(tmp, "proj/other.onx",
                  'def h() -> int:\n    return "no"\n')
            os.makedirs(os.path.join(tmp, "elsewhere", "deep"))
            try:
                os.symlink(
                    os.path.join(tmp, "elsewhere", "deep"),
                    os.path.join(tmp, "proj", "link"),
                    target_is_directory=True)
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"symlinks unavailable: {e}")
            proc, doc = check_json("proj/link/..", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                [(d["code"], d["span"]["file"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", "elsewhere/orphan.onx")])

    # Note: checks_skipped consistency for walk errors
    def test_walk_error_declares_contracts_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def f(x: int) -> int:\n"
                  "    ensures result >= 0\n"
                  "    total = 0\n    i = 0\n"
                  "    while i < x:\n"
                  "        total += x\n        i += 1\n"
                  "    return total\nprint(f(1))\n")
            try:
                os.symlink(os.path.join(tmp, "proj", "nowhere"),
                           os.path.join(tmp, "proj",
                                        "broken.onx"))
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"symlinks unavailable: {e}")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            # Counts cover the completed entry, and the
            # incomplete directory is declared exactly as
            # an unreadable entry file declares it.
            self.assertEqual(doc["contracts"]["unproven"], 1)
            self.assertEqual(
                doc["checks_skipped"],
                ["contracts", "embedded_tests"])

    def test_unreadable_subdir_declares_contracts_skipped(self):
        # Permission failure simulated at os.scandir (the
        # suite may run as root, where mode 000 still reads).
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def f(x: int) -> int:\n"
                  "    ensures result >= 0\n"
                  "    total = 0\n    i = 0\n"
                  "    while i < x:\n"
                  "        total += x\n        i += 1\n"
                  "    return total\nprint(f(1))\n")
            write(tmp, "proj/sub/orphan.onx", "print(1)\n")
            real_scandir = os.scandir

            def fake_scandir(path):
                if str(path).endswith("sub"):
                    raise PermissionError(
                        13, "Permission denied", str(path))
                return real_scandir(path)

            sink = {"diagnostics": [], "contracts": None,
                    "path": os.path.join(tmp, "proj")}
            saved = onyx_module._diag_sink
            onyx_module._diag_sink = sink
            try:
                with mock.patch.object(
                        onyx_module.os, "scandir",
                        fake_scandir):
                    with contextlib.redirect_stderr(
                            io.StringIO()):
                        rc = onyx_module.cmd_check(
                            os.path.join(tmp, "proj"))
            finally:
                onyx_module._diag_sink = saved
            self.assertEqual(rc, 1)
            self.assertEqual(sink["contracts"]["unproven"], 1)
            self.assertEqual(
                sink["checks_skipped"],
                ["contracts", "embedded_tests"])

    # Note: --help cache residue scope, any entry
    def test_help_cache_residue_scope_and_prefix(self):
        proc = run_onx(["check", "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # CPython's stdlib startup cache under the prefix is
        # a residue of every entry, not only -m; the stale
        # tool-cache overwrite is the -m-only part.
        self.assertIn("declared residue from any", proc.stdout)
        self.assertIn("stdlib startup cache", proc.stdout)
        self.assertIn("with -m, CPython's loader also",
                      proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            tool = os.path.join(tmp, "tool")
            os.makedirs(tool)
            for name in ("onx", "onyx.py", "frontend.py",
                         "verifier.py", "diagnostics.py", "formatter.py",
                         "packages.py",
                         "diagnostics_registry.json"):
                shutil.copy(os.path.join(ROOT, name),
                            os.path.join(tool, name))
            shutil.copytree(os.path.join(ROOT, "stdlib"),
                            os.path.join(tool, "stdlib"))
            write(tmp, "proj/main.onx", "print(1)\n")
            prefix = os.path.join(tmp, "prefix")
            env = dict(os.environ,
                       PYTHONPYCACHEPREFIX=prefix)
            entries = [
                [sys.executable, os.path.join(tool, "onx")],
                [sys.executable, os.path.join(tool, "onyx.py")],
                [sys.executable, "-m", "onyx"],
            ]
            for argv in entries:
                with self.subTest(argv=argv[1:]):
                    proc = subprocess.run(
                        argv + ["check",
                                os.path.join(tmp, "proj")],
                        cwd=tool, env=env, capture_output=True,
                        text=True, timeout=120)
                    self.assertEqual(proc.returncode, 0,
                                     proc.stderr)
                    # No ONYX tool cache is left, in the
                    # prefix or beside the tool, from any
                    # entry (CPython's own stdlib startup
                    # cache under the prefix is declared).
                    left = []
                    for base in (prefix, tool):
                        for root, _dirs, names in os.walk(base):
                            for name in names:
                                if name.endswith(".pyc") and \
                                        name.startswith(
                                            ("onyx.",
                                             "frontend.",
                                             "verifier.",
                                             "diagnostics.")):
                                    left.append(
                                        os.path.join(root,
                                                     name))
                    self.assertEqual(left, [])

    # Note: broken ui window/state hides nothing in check
    def test_broken_ui_window_state_hides_nothing(self):
        heads = {
            "window": '    window title=5\n    state n = 0\n',
            "window-duplicate": '    window title="t"\n'
                                '    window title="u"\n'
                                "    state n = 0\n",
            "state": '    window title="t"\n'
                     "    state n = [1]\n",
            "state-duplicate": '    window title="t"\n'
                               "    state n = 0\n"
                               "    state n = 1\n",
            "state-huge": '    window title="t"\n'
                          "    state n = "
                          "9999999999999999999\n",
        }
        for kind, head in heads.items():
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx",
                          "ui App:\n" + head
                          + '    text f"{missing1}"\n'
                          "    action go:\n"
                          '        n = "no"\n'
                          '    button "go" on_click=go\n')
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    codes = [d["code"]
                             for d in doc["diagnostics"]]
                    # Head error + independent element error
                    # + independent action error.
                    self.assertEqual(len(codes), 3,
                                     doc["diagnostics"])
                    self.assertIn("ONX-E6001", codes)
                    self.assertIn("ONX-E1001", codes)
        with tempfile.TemporaryDirectory() as tmp:
            # A button with no on_click is collected by
            # validation and must not crash rendering or
            # hide the independent element/action errors.
            write(tmp, "m.onx",
                  'ui App:\n    window title="t"\n'
                  "    state n = 0\n"
                  '    text f"{missing1}"\n'
                  "    action go:\n"
                  '        n = "no"\n'
                  '    button "go"\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                sorted(d["code"] for d in doc["diagnostics"]),
                ["ONX-E1001", "ONX-E6001", "ONX-E6004"])

    def test_broken_ui_build_still_first_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  "ui App:\n"
                  "    window title=5\n"
                  "    state n = 0\n"
                  '    text f"{missing1}"\n'
                  "    action go:\n"
                  '        n = "no"\n'
                  '    button "go" on_click=go\n')
            proc = run_onx(["emit-ui", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("window title", proc.stderr)
            self.assertNotIn("missing1", proc.stderr)


class Review51FourthBreaksTest(unittest.TestCase):
    """Fourth adversarial review of the 5.1 preparation:
    shared-node import cycles, poisoned-name rebinds, and
    duplicate ui items, plus the empty-directory message
    and the declared alias/main-link path policy."""

    @staticmethod
    def _codes(doc):
        return [(d["code"], d["span"]["start"]["line"])
                for d in doc["diagnostics"]]

    @staticmethod
    def _cycle_messages(doc):
        return sorted(
            d["message"]["en"].split(";")[0]
            for d in doc["diagnostics"]
            if d["code"] == "ONX-E5002")

    def _check_source(self, source, name="main.onx"):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/" + name, source)
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            return doc

    def _check_graph(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in files.items():
                write(tmp, "proj/" + name, source)
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            return doc

    @staticmethod
    def _module(*imports):
        lines = [f"import {name}" for name in imports]
        lines.append("def f() -> int:\n    return 1")
        return "\n".join(lines) + "\n"

    def test_cycles_sharing_a_node_never_merge(self):
        families = {
            "share a": (
                {"main.onx": "import a\nprint(1)\n",
                 "a.onx": self._module("b", "c"),
                 "b.onx": self._module("a"),
                 "c.onx": self._module("a")},
                ["import cycle detected: a.onx -> b.onx -> a.onx",
                 "import cycle detected: a.onx -> c.onx -> a.onx"]),
            "figure eight": (
                {"main.onx": "import a\nprint(1)\n",
                 "a.onx": self._module("b"),
                 "b.onx": self._module("a", "c"),
                 "c.onx": self._module("b")},
                ["import cycle detected: a.onx -> b.onx -> a.onx",
                 "import cycle detected: b.onx -> c.onx -> b.onx"]),
            "self plus other": (
                {"main.onx": "import a\nprint(1)\n",
                 "a.onx": self._module("a", "b"),
                 "b.onx": self._module("a")},
                ["import cycle detected: a.onx -> a.onx",
                 "import cycle detected: a.onx -> b.onx -> a.onx"]),
            "chord": (
                {"main.onx": "import a\nprint(1)\n",
                 "a.onx": self._module("b", "c"),
                 "b.onx": self._module("c", "a"),
                 "c.onx": self._module("a")},
                ["import cycle detected: a.onx -> b.onx -> a.onx",
                 "import cycle detected: a.onx -> b.onx -> "
                 "c.onx -> a.onx",
                 "import cycle detected: a.onx -> c.onx -> a.onx"]),
        }
        for label, (files, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_graph(files)
                self.assertEqual(self._cycle_messages(doc),
                                 sorted(expected))
                self.assertEqual(len(doc["diagnostics"]),
                                 len(expected))

    def test_cycle_rotations_still_count_once(self):
        # main and an orphan reach the same two cycles from
        # different entries: two diagnostics, no rotations.
        doc = self._check_graph({
            "main.onx": "import a\nprint(1)\n",
            "orphan.onx": "import c\nprint(2)\n",
            "a.onx": self._module("b", "c"),
            "b.onx": self._module("a"),
            "c.onx": self._module("a")})
        self.assertEqual(len(doc["diagnostics"]), 2)
        self.assertEqual(len(self._cycle_messages(doc)), 2)

    def test_elementary_cycle_helper(self):
        cycles, truncated = onyx_module._elementary_cycles(
            ["a", "b", "c"],
            {"a": ["b", "c"], "b": ["c", "a"], "c": ["a"]}, 200)
        self.assertFalse(truncated)
        self.assertEqual(
            sorted(tuple(c) for c in cycles),
            [("a", "b"), ("a", "b", "c"), ("a", "c")])
        cycles, truncated = onyx_module._elementary_cycles(
            ["a"], {"a": ["a"]}, 200)
        self.assertEqual(cycles, [["a"]])
        self.assertFalse(truncated)
        dense = {f"m{i}": [f"m{j}" for j in range(8) if j != i]
                 for i in range(8)}
        cycles, truncated = onyx_module._elementary_cycles(
            sorted(dense), dense, 200)
        self.assertEqual(len(cycles), 200)
        self.assertTrue(truncated)

    def test_many_shared_cycles_exact_truncation(self):
        files = {"main.onx": "import a\nprint(1)\n",
                 "a.onx": self._module(
                     *[f"b{i}" for i in range(55)])}
        for i in range(55):
            files[f"b{i}.onx"] = self._module("a")
        doc = self._check_graph(files)
        self.assertEqual(len(doc["diagnostics"]), 50)
        truncation = doc["diagnostics"][-1]
        self.assertEqual(truncation["code"], "ONX-W8003")
        self.assertEqual(truncation["data"]["shown"], 49)
        self.assertEqual(truncation["data"]["dropped"], 6)
        self.assertNotIn("at_least", truncation["data"])

    def test_dense_cycles_bounded_at_least(self):
        files = {}
        for i in range(8):
            files[f"m{i}.onx"] = self._module(
                *[f"m{j}" for j in range(8) if j != i])
        doc = self._check_graph(files)
        self.assertEqual(len(doc["diagnostics"]), 50)
        truncation = doc["diagnostics"][-1]
        self.assertEqual(truncation["code"], "ONX-W8003")
        self.assertTrue(truncation["data"]["at_least"])
        self.assertIn("at least", truncation["message"]["en"])

    def test_cycle_with_broken_branch_reports_both(self):
        for label, main, extra, code in (
                ("syntax", "import a\nimport bad\nprint(1)\n",
                 {"bad.onx": "x = = 1\n"}, "ONX-E0001"),
                ("missing", "import a\nimport nope\nprint(1)\n",
                 {}, "ONX-E5001")):
            with self.subTest(branch=label):
                files = {"main.onx": main,
                         "a.onx": self._module("b"),
                         "b.onx": self._module("a")}
                files.update(extra)
                doc = self._check_graph(files)
                self.assertEqual(
                    sorted(d["code"] for d in doc["diagnostics"]),
                    sorted(["ONX-E5002", code]))

    def test_build_cycle_still_first_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx", "import a\nprint(1)\n")
            write(tmp, "a.onx", self._module("b", "c"))
            write(tmp, "b.onx", self._module("a"))
            write(tmp, "c.onx", self._module("a"))
            proc = run_onx(["emit-rust", "main.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                proc.stderr.count("import cycle detected"), 1)

    def test_poisoned_rebind_wrong_type_in_block(self):
        families = {
            "if": ('y: int = "a"\nif True:\n    y = "s"\n'
                   "print(y + 1)\n",
                   [("ONX-E1001", 1), ("ONX-E1001", 3)]),
            "while": ('y: int = "a"\nwhile True:\n    y = "s"\n'
                      "    break\n",
                      [("ONX-E1001", 1), ("ONX-E1001", 3)]),
            "match": ('y: int = "a"\nmatch 1:\n    case 1:\n'
                      '        y = "s"\n    case _:\n'
                      "        print(0)\n",
                      [("ONX-E1001", 1), ("ONX-E1001", 4)]),
            "for": ('y: int = "a"\nfor y in ["s"]:\n'
                    "    print(y)\n",
                    [("ONX-E1001", 1), ("ONX-E1001", 2)]),
            "for range": ("y: str = 1\nfor y in range(3):\n"
                          "    print(y)\n",
                          [("ONX-E1001", 1), ("ONX-E1001", 2)]),
            "case binding": (
                'def f() -> result[str]:\n    return ok("x")\n'
                'y: int = "a"\nmatch f():\n    case ok(y):\n'
                "        print(y)\n    case err(e):\n"
                "        print(e)\n",
                [("ONX-E1001", 3), ("ONX-E1001", 5)]),
            "function": ('def f() -> int:\n    y: int = "a"\n'
                         '    if True:\n        y = "s"\n'
                         "    return y\nprint(f())\n",
                         [("ONX-E1001", 2), ("ONX-E1001", 4)]),
            "test": ('test "t":\n    y: int = "a"\n'
                     '    if True:\n        y = "s"\nprint(1)\n',
                     [("ONX-E1001", 2), ("ONX-E1001", 4)]),
            "aug": ('y: int = "a"\nif True:\n    y += "s"\n',
                    [("ONX-E1001", 1), ("ONX-E1006", 3)]),
            "ann redeclare": ('y: int = "a"\nif True:\n'
                              '    y: str = "s"\n',
                              [("ONX-E1001", 1),
                               ("ONX-E2002", 3)]),
            "plain inferable": (
                "def g(x: int) -> int:\n    return x\n"
                'y = g("s")\nif True:\n    y = "t"\n',
                [("ONX-E1001", 3), ("ONX-E1001", 5)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)

    def test_poisoned_rebind_right_type_stays_clean(self):
        families = {
            "if": 'y: int = "a"\nif True:\n    y = 5\nprint(y + 1)\n',
            "for": ('y: int = "a"\nfor y in [1]:\n'
                    "    print(y)\nprint(y + 1)\n"),
            "case binding": (
                "def f() -> result[int]:\n    return ok(1)\n"
                'y: int = "a"\nmatch f():\n    case ok(y):\n'
                "        print(y)\n    case err(e):\n"
                "        print(e)\n"),
            "aug": 'y: int = "a"\nif True:\n    y += 1\nprint(y)\n',
        }
        for label, source in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(len(doc["diagnostics"]), 1)
                self.assertEqual(doc["diagnostics"][0]["code"],
                                 "ONX-E1001")

    def test_error_after_poisoned_name_same_statement(self):
        doc = self._check_source(
            'y: int = "a"\nprint(y + missing)\n'
            "print(missing + y)\n")
        self.assertEqual(
            self._codes(doc),
            [("ONX-E1001", 1), ("ONX-E2001", 2),
             ("ONX-E2001", 3)])

    def test_uninferable_poison_stays_suppressed(self):
        doc = self._check_source(
            "y = missing + 1\nprint(y + missing2)\n")
        self.assertEqual(self._codes(doc), [("ONX-E2001", 1)])

    def test_genuine_block_local_still_e2006(self):
        doc = self._check_source("if True:\n    z = 1\nprint(z)\n")
        self.assertEqual(self._codes(doc), [("ONX-E2006", 3)])

    def test_ui_poisoned_rebind(self):
        base = ('ui App:\n    window title="t"\n'
                "    state n = 0\n    text \"hi\"\n"
                "    action go:\n")
        tail = '    button "go" on_click=go\n'
        families = {
            "if wrong": (base + '        y: int = "a"\n'
                         "        if True:\n"
                         '            y = "s"\n' + tail,
                         [("ONX-E1001", 6), ("ONX-E1001", 8)]),
            "for wrong": (base + "        y: str = 1\n"
                          "        for y in range(3):\n"
                          "            n = y\n" + tail,
                          [("ONX-E1001", 6), ("ONX-E1001", 7)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)
        doc = self._check_source(
            base + '        y: int = "a"\n'
            "        if True:\n            y = 5\n"
            "        n = y\n" + tail)
        self.assertEqual(self._codes(doc), [("ONX-E1001", 6)])

    def test_duplicate_action_body_collected(self):
        base = ('ui App:\n    window title="t"\n'
                "    state n = 0\n    text \"hi\"\n"
                "    action go:\n        n = 1\n")
        tail = '    button "go" on_click=go\n'
        doc = self._check_source(
            base + "    action go:\n"
            '        n = "s"\n        print(missing)\n' + tail)
        self.assertEqual(
            self._codes(doc),
            [("ONX-E6004", 7), ("ONX-E1001", 8),
             ("ONX-E6001", 9)])
        doc = self._check_source(
            base + "    action go:\n        n = = 2\n" + tail)
        self.assertEqual(
            self._codes(doc),
            [("ONX-E6004", 7), ("ONX-E6001", 8)])
        doc = self._check_source(
            base + "    action go:\n" + tail)
        self.assertEqual(
            sorted(self._codes(doc)),
            [("ONX-E6004", 7), ("ONX-E6004", 7)])
        doc = self._check_source(
            base + "    action go:\n"
            '        n = "a"\n'
            "    action go:\n        print(missing)\n" + tail)
        self.assertEqual(
            self._codes(doc),
            [("ONX-E6004", 7), ("ONX-E1001", 8),
             ("ONX-E6004", 9), ("ONX-E6001", 10)])

    def test_duplicate_state_and_window_checked(self):
        tail = ('    text "hi"\n    action go:\n'
                "        n = 1\n"
                '    button "go" on_click=go\n')
        families = {
            "state list": (
                'ui App:\n    window title="t"\n'
                "    state n = 0\n    state n = [1]\n" + tail,
                [("ONX-E6004", 4), ("ONX-E6003", 4)]),
            "state huge": (
                'ui App:\n    window title="t"\n'
                "    state n = 0\n"
                "    state n = 99999999999999999999\n" + tail,
                [("ONX-E6004", 4), ("ONX-E1009", 4)]),
            "state surrogate": (
                'ui App:\n    window title="t"\n'
                "    state n = 0\n"
                '    state n = "\\ud800"\n' + tail,
                [("ONX-E6004", 4), ("ONX-E6001", 4)]),
            "window bad title": (
                'ui App:\n    window title="t"\n'
                "    window title=5\n    state n = 0\n" + tail,
                [("ONX-E6004", 3), ("ONX-E6003", 3)]),
            "window unknown prop": (
                'ui App:\n    window title="t"\n'
                '    window title="u" bogus=1\n'
                "    state n = 0\n" + tail,
                [("ONX-E6004", 3), ("ONX-E6002", 3)]),
            "window surrogate": (
                'ui App:\n    window title="t"\n'
                '    window title="\\ud800"\n'
                "    state n = 0\n" + tail,
                [("ONX-E6004", 3), ("ONX-E6001", 3)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)

    def test_duplicate_ui_build_still_first_error(self):
        source = ('ui App:\n    window title="t"\n'
                  "    state n = 0\n    text \"hi\"\n"
                  "    action go:\n        n = 1\n"
                  "    action go:\n"
                  '        n = "s"\n        print(missing)\n'
                  '    button "go" on_click=go\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc = run_onx(["emit-ui", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('duplicate action "go"', proc.stderr)
            self.assertNotIn("missing", proc.stderr)

    def test_empty_directory_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "proj"))
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(doc["diagnostics"]), 1)
            diag = doc["diagnostics"][0]
            self.assertEqual(diag["code"], "ONX-E7001")
            self.assertIn("no .onx files found in directory",
                          diag["message"]["en"])
            self.assertNotIn("file not found",
                             diag["message"]["en"])
            proc = run_onx(["check", "proj"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("no .onx files found", proc.stderr)
            self.assertNotIn("file not found", proc.stderr)

    def test_alias_span_and_main_link_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/real/orphan.onx",
                  'x: int = "s"\nprint(x)\n')
            try:
                os.symlink("real", os.path.join(tmp, "proj/alias"),
                           target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [d["span"]["file"] for d in doc["diagnostics"]],
                ["proj/alias/orphan.onx"])
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "shared/real_main.onx",
                  "import helper\nprint(helper.f())\n")
            write(tmp, "shared/helper.onx",
                  "def f() -> int:\n    return 1\n")
            write(tmp, "proj/helper.onx",
                  'def f() -> int:\n    return "s"\n')
            try:
                os.symlink(os.path.join(tmp, "shared/real_main.onx"),
                           os.path.join(tmp, "proj/main.onx"))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            # Imports resolve beside the link: the broken
            # proj/helper.onx is the one reported, not the
            # sound shared/helper.onx beside the target.
            self.assertEqual(
                [(d["code"], d["span"]["file"])
                 for d in doc["diagnostics"]],
                [("ONX-E1001", "proj/helper.onx")])

class Review51FifthBreaksTest(unittest.TestCase):
    """Fifth adversarial review of the 5.1 preparation:
    calling a poisoned name with a known intended type
    (``y: int = "a"`` then ``y()``) was swallowed whole by
    E2001 cascade suppression, although the sound program
    reports "is a variable, not a function" and fixing the
    definition would not make ``y`` callable.  The misuse
    is independent and reports in every family; a truly
    undefined or uninferable poisoned name's call remains
    cascade and stays suppressed."""

    @staticmethod
    def _codes(doc):
        return [(d["code"], d["span"]["start"]["line"])
                for d in doc["diagnostics"]]

    def _check_source(self, source, name="main.onx"):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/" + name, source)
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            return doc

    def test_poisoned_call_reports_not_a_function(self):
        families = {
            "basic": ('y: int = "a"\nprint(y())\n',
                      [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "with arg": ('y: int = "a"\nprint(y(1))\n',
                         [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "assign": ('y: int = "a"\nz = y()\n',
                       [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "condition": ('y: int = "a"\nif y():\n'
                          "    print(1)\n",
                          [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "block": ('y: int = "a"\nif True:\n'
                      "    if True:\n        print(y())\n",
                      [("ONX-E1001", 1), ("ONX-E2001", 4)]),
            "rebind right in block": (
                'y: int = "a"\nif True:\n    y = 5\n'
                "    print(y())\n",
                [("ONX-E1001", 1), ("ONX-E2001", 4)]),
            "rebind right then after block": (
                'y: int = "a"\nif True:\n    y = 5\n'
                "print(y())\n",
                [("ONX-E1001", 1), ("ONX-E2001", 4)]),
            "rebind right top level": (
                'y: int = "a"\ny = 5\nprint(y())\n',
                [("ONX-E1001", 1), ("ONX-E2001", 3)]),
            "rebind wrong top level": (
                'y: int = "a"\ny = "s"\nprint(y())\n',
                [("ONX-E1001", 1), ("ONX-E1001", 2),
                 ("ONX-E2001", 3)]),
            "rebind wrong in block": (
                'y: int = "a"\nif True:\n    y = "s"\n'
                "print(y())\n",
                [("ONX-E1001", 1), ("ONX-E1001", 3),
                 ("ONX-E2001", 4)]),
            "inferred placeholder": (
                "def g(x: int) -> int:\n    return x\n"
                'y = g("s")\nprint(y())\n',
                [("ONX-E1001", 3), ("ONX-E2001", 4)]),
            "str type": ("y: str = 1\nprint(y())\n",
                         [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "list type": ('y: list[int] = "a"\nprint(y())\n',
                          [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "struct type": ("struct P:\n    x: int\n"
                            'y: P = "a"\nprint(y())\n',
                            [("ONX-E1001", 3),
                             ("ONX-E2001", 4)]),
            "enum type": ("enum E:\n    a\n    b\n"
                          'y: E = "s"\nprint(y())\n',
                          [("ONX-E1001", 4),
                           ("ONX-E2001", 5)]),
            "function": ("def f() -> int:\n"
                         '    y: int = "a"\n'
                         "    print(y())\n    return 1\n"
                         "print(f())\n",
                         [("ONX-E1001", 2), ("ONX-E2001", 3)]),
            "test": ('test "t":\n    y: int = "a"\n'
                     "    print(y())\nprint(1)\n",
                     [("ONX-E1001", 2), ("ONX-E2001", 3)]),
            "for variable": ('y: int = "a"\n'
                             "for y in [1]:\n"
                             "    print(y())\n",
                             [("ONX-E1001", 1),
                              ("ONX-E2001", 3)]),
            "case binding": (
                "def f() -> result[int]:\n"
                "    return ok(1)\n"
                'y: int = "a"\nmatch f():\n'
                "    case ok(y):\n        print(y())\n"
                "    case err(e):\n        print(e)\n",
                [("ONX-E1001", 3), ("ONX-E2001", 6)]),
            "two calls": ('y: int = "a"\nprint(y())\n'
                          "print(y())\n",
                          [("ONX-E1001", 1), ("ONX-E2001", 2),
                           ("ONX-E2001", 3)]),
            "declared type, missing value": (
                "y: int = missing\nprint(y())\n",
                [("ONX-E2001", 1), ("ONX-E2001", 2)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)
                for diag in doc["diagnostics"]:
                    if diag["code"] == "ONX-E2001" and \
                            diag["span"]["start"]["line"] != 1:
                        self.assertIn(
                            "is a variable, not a function",
                            diag["message"]["en"])

    def test_poisoned_call_in_ui_action(self):
        base = ('ui App:\n    window title="t"\n'
                "    state n = 0\n    text \"hi\"\n"
                "    action go:\n")
        tail = '    button "go" on_click=go\n'
        families = {
            "basic": (base + '        y: int = "a"\n'
                      "        print(y())\n" + tail,
                      [("ONX-E1001", 6), ("ONX-E2001", 7)]),
            "condition": (base + '        y: int = "a"\n'
                          "        if y():\n"
                          "            n = 1\n" + tail,
                          [("ONX-E1001", 6),
                           ("ONX-E2001", 7)]),
            "rebind right in block": (
                base + '        y: int = "a"\n'
                "        if True:\n            y = 5\n"
                "            print(y())\n" + tail,
                [("ONX-E1001", 6), ("ONX-E2001", 9)]),
            "inferred placeholder": (
                "def g(x: int) -> int:\n    return x\n"
                + base + '        y = g("s")\n'
                "        print(y())\n" + tail,
                [("ONX-E1001", 8), ("ONX-E2001", 9)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)
                self.assertIn(
                    "is a variable, not a function",
                    doc["diagnostics"][-1]["message"]["en"])
        # The sound ui program says the same (local and
        # state alike), so the poisoned form is no phantom.
        for label, body in (("clean local",
                             "        y = 5\n"
                             "        print(y())\n"),
                            ("clean state",
                             "        print(n())\n")):
            with self.subTest(family=label):
                doc = self._check_source(base + body + tail)
                self.assertEqual(len(doc["diagnostics"]), 1)
                self.assertEqual(
                    doc["diagnostics"][0]["code"], "ONX-E2001")
                self.assertIn(
                    "is a variable, not a function",
                    doc["diagnostics"][0]["message"]["en"])

    def test_undefined_call_no_phantom_cascade(self):
        # Uninferable poison: the call is the first
        # failure's cascade and stays suppressed, in both
        # backends; a plain undefined call reports once.
        families = {
            "uninferable": (
                "y = missing\nprint(y())\n",
                [("ONX-E2001", 1)]),
            "undefined": ("print(missing())\n",
                          [("ONX-E2001", 1)]),
            "undefined after poison": (
                'y: int = "a"\nprint(missing())\n',
                [("ONX-E1001", 1), ("ONX-E2001", 2)]),
            "ui uninferable": (
                'ui App:\n    window title="t"\n'
                "    state n = 0\n    text \"hi\"\n"
                "    action go:\n"
                "        y = missing\n"
                "        print(y())\n"
                '    button "go" on_click=go\n',
                [("ONX-E6001", 6)]),
        }
        for label, (source, expected) in families.items():
            with self.subTest(family=label):
                doc = self._check_source(source)
                self.assertEqual(self._codes(doc), expected)

    def test_build_still_first_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx",
                  'y: int = "a"\nprint(y())\n')
            proc = run_onx(["emit-rust", "main.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("type mismatch", proc.stderr)
            self.assertNotIn("not a function", proc.stderr)


class TimingSmokeTest(unittest.TestCase):
    """Coarse gates; raw p50/p95/max numbers come from
    tools/check_timing.py (20 warm runs) in the slice report."""

    def _timed_check(self, path):
        start = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onx"),
             "check", path],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        return time.perf_counter() - start, proc

    def test_single_file_and_project_timing(self):
        # Warm the bytecode cache the way any non-check command
        # does; check itself writes nothing.
        subprocess.run([sys.executable, os.path.join(ROOT, "onx"),
                        "--version"], capture_output=True,
                       timeout=60)
        times = []
        for _ in range(5):
            elapsed, proc = self._timed_check(
                os.path.join(ROOT, "examples", "hello.onx"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            times.append(elapsed)
        median = statistics.median(times)
        if sys.platform == "win32":
            # Windows process startup on CI runners makes this
            # coarse in-suite median gate flaky; the dedicated
            # check_timing stage (tools/check_timing.py, 20
            # warm runs) covers the timing gate there.  Print
            # the numbers instead of asserting them here.
            print(f"check timing (median gate skipped on "
                  f"win32; check_timing stage covers it): "
                  f"times={times} median={median:.3f}s")
        else:
            self.assertLess(median, 0.3, times)
        elapsed, proc = self._timed_check(
            os.path.join(ROOT, "examples", "study_tasks"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLess(elapsed, 2.0)

    def test_ten_thousand_line_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = "".join(
                f"def f{i}(x: int) -> int:\n"
                f"    y = x + {i}\n    return y\n\n"
                for i in range(2500)) + "print(f0(1))\n"
            path = write(tmp, "big.onx", source)
            start = time.perf_counter()
            proc = run_onx(["check", path], cwd=tmp)
            elapsed = time.perf_counter() - start
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertLess(elapsed, 5.0)


if __name__ == "__main__":
    unittest.main()
