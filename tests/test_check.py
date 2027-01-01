#!/usr/bin/env python3
"""Milestone 5 slice 5.1: `onx check`.

5.0 closed VERIFIED_SUCCESS (2026-12-30) and 5.1 is the
official current slice; its own VERIFIED_SUCCESS still needs
a green Windows CI on the same (unpushed) batch -- PLAN.md
records that, and nothing here claims closure.  These tests
pin the design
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
* owner decision 2026-12-31: the check prover budget is 0.2s
  per entry; a contract beyond it degrades to declared
  unproven with its runtime check kept (in the warning text
  and in generated code), never proven, never silently
  dropped, and check returns instead of hanging;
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
* sixth adversarial review: one bad ui element/prop inside
  a column hid every sibling error behind it (the nested
  element/prop is the collection unit now, up to the
  50-diagnostic cap, sibling expressions included), and
  JSON machine-fix verification recompiled the whole file
  per candidate without bound (a 10000-line file with 49
  candidates ran past 120s): verification is skipped when
  other errors remain in the entry -- it would downgrade
  to manual anyway -- identical fixed programs verify
  once from cache, at most 8 recompiles run within 2
  seconds per envelope, and skipped verification is
  declared as machine_fix_verification in checks_skipped.
* re-review of the ui-collection fix: a long broken props
  line was quadratic (the whole line remainder in every
  repeated error, thousands of errors manufactured past
  the collect bound), a broken ui block inside an
  imported helper reported its first internal error
  instead of the one structural ONX-E5004 and hid the
  importer's own error, and one tab inside a column hid
  the whole block behind a single diagnostic.
* second re-review: the at_least lower-bound flag was
  lost on the structural path (syntax/duplicate/missing
  import/ui top-level code, directory included), so a
  truncated ui collection declared an exact dropped
  count; exactly 1000 collected errors is now exact with
  contracts proven on ui and non-ui paths alike.  A long
  type name made E2004 quadratic (unanchored copy/module
  slot patterns) and repeated whole ~3 times per
  diagnostic; the patterns are anchored to the name-run
  start and long names are capped at the declared
  display bound in diagnostics.py.
* third re-review: the structural paths inside
  extract_ui itself (second ui block, broken ui header,
  raw NUL, doubled BOM) dropped every collected ui item
  error and the at_least flag behind the one structural
  diagnostic; the display cap was bypassed by quoted
  text with spaces/commas and by generated name lists
  (missing cases/fields, a module's definitions); the
  read-only-parameter machine fix was lost past the
  display cap; and the cap hash was 32-bit.  All five
  are pinned by Review51StructuralUiAndDisplayBoundsTest
  with before/after sizes; 5.1 is not claimed closed.
* defensive summary hardening: a manufactured sink or
  envelope carrying ONX-W8003 without summary_total
  still emits truncated/total (shown-severity lower
  bounds, no invented dropped allocation), and the
  cycle-enumeration at_least flag is read before dedup
  so a marked cycle copy deduped away cannot lose it;
  pinned by Review51SummaryHardeningTest.
* at_least below the cap: a collection/cycle-enumeration
  bound hit declares its lower bound (ONX-W8003 dropped
  0, summary truncated/at_least/total, text and JSON)
  even when dedup shrinks the unique total to 50 or
  below -- six hardlink names of one dense cyclic module
  dedup to six cycle errors and still declare it, as
  LSP already did; no bound hit, no extra fields, and
  the verdict never moves.  Corrupt/contradictory
  manufactured totals and W8003 declarations likewise
  never leave exact, duplicated or as a raw exception,
  and guard eviction keeps errors before warnings;
  pinned by Review51SummaryHardeningTest.
* LSP/check at_least consistency on the structural path:
  the collect-bound flag rides the escaping structural
  error (second ui block, syntax, duplicate, missing
  import, NUL, doubled BOM) and LSP used to drop it --
  check declared W8003 shown 49 / dropped 952 /
  at_least for 1001 unknown ui properties plus a second
  block while LSP published the same counts as exact.
  LSP now reads the same flag check reads; 999/1000
  boundaries stay exact in both.  Pinned here, beside
  the check cases it must agree with, by
  StructuralAtLeastLspConsistencyTest.
* fourth adversarial re-review: one file open under two
  names (symlink/hardlink alias) split its diagnostics
  by open order in LSP and over two span names in a
  directory check -- every open URI now shows the full
  distinct set and every directory span the one kept
  name; the semantic-validation skip declaration was
  lost when a ui file arrived through an importer
  (duplicate definition plus ui: check main/directory
  and LSP main-only presented the hidden names as
  complete) and is now declared wherever the ui file
  was reached, with no-skip controls; and a requires
  counterexample labelled the caller's value when
  caller and callee share a parameter name instead of
  suppressing the callee's.  Pinned by
  AliasIdentityAndImportedUiSemanticTest.

* concurrent-arrival review: a broken .onx file (or
  broken symlink, or nested project) added to a checked
  directory after enumeration, a manifest planted beside
  a plain entry, and an import-shadow sibling arriving
  beside a loaded local module all used to leave rc=0
  "check ok" beside a tree the verdict never judged;
  the enumerated tree/manifest/module state is now
  re-judged before the verdict and in the success guard
  (ONX-E7402 stale), pinned by
  Review51ConcurrentArrivalTest.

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


def file_uri(path):
    """The file:// URI a real client sends for ``path``.

    pathname2url already yields ///C:/... for a Windows
    drive path, so prefixing "file://" made file://///C:/...
    (CI run 88): the server echoed that spelling for open
    documents but published an unopened imported file under
    the correct file:///C:/..., so every LSP case whose
    target was not open looked up a URI nobody published
    on and saw no diagnostics.  Same construction as
    lsp.path_to_uri for a plain local path.
    """
    import urllib.request
    url = urllib.request.pathname2url(os.path.abspath(path))
    if url.startswith("///"):
        return "file:" + url
    return "file://" + url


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

    def assert_unproven_warnings_accounted(self, doc):
        """Every unproven contract is accounted for: shown as
        an ONX-W8002 warning, or counted in the declared
        ONX-W8003 truncation drop.  The diagnostic list is
        capped, so past the cap shown warnings alone are
        fewer than unproven contracts -- that is declared
        truncation, not a lost warning, as long as
        shown + dropped == unproven and the summary total
        still counts them all."""
        warnings = [d for d in doc["diagnostics"]
                    if d["code"] == "ONX-W8002"]
        truncation = [d for d in doc["diagnostics"]
                      if d["code"] == "ONX-W8003"]
        self.assertLessEqual(len(truncation), 1)
        dropped = (truncation[0]["data"]["dropped"]
                   if truncation else 0)
        self.assertEqual(doc["summary"]["truncated"],
                         bool(truncation))
        self.assertEqual(len(warnings) + dropped,
                         doc["contracts"]["unproven"])
        self.assertEqual(doc["summary"]["total"]["warnings"],
                         doc["contracts"]["unproven"])
        return warnings, dropped

    def test_study_tasks_directory(self):
        proc, doc = check_json(
            os.path.join(ROOT, "examples", "study_tasks"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(doc["ok"])
        # User contracts only: stdlib contracts are not counted.
        self.assertGreater(doc["contracts"]["unproven"], 0)
        self.assert_unproven_warnings_accounted(doc)

    def test_unproven_warnings_past_diagnostic_cap_accounted(self):
        # Permanent case (full-discovery failure 2026-12-31):
        # study_tasks grew past the 50-diagnostic cap (56
        # unproven), so 49 W8002 warnings were shown and 7
        # declared dropped; the old assertion demanded
        # shown == unproven.  Pin the accounting on a
        # synthetic file past the cap so it holds even if
        # the example later shrinks below it.
        source = "".join(
            f"def f{i}(s: str) -> str:\n"
            "    ensures len(result) >= 0\n"
            "    return s\n\n" for i in range(60))
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx", source)
            proc, doc = check_json("main.onx", cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["contracts"]["unproven"], 60)
        warnings, dropped = \
            self.assert_unproven_warnings_accounted(doc)
        self.assertGreater(dropped, 0)
        self.assertLess(len(warnings), 60)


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
                              "notes": 0, "truncated": True,
                              "at_least": False,
                              "total": {"errors": 60,
                                        "warnings": 0,
                                        "notes": 0}})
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

    def test_summary_total_51_errors_and_no_truncation(self):
        # A consumer reading summary alone must not mistake
        # the shown count for the total: 51 errors show 49
        # plus ONX-W8003, and summary.total names all 51.
        # At exactly the cap nothing is truncated and the
        # truncated/total fields are absent (shown is the
        # total), so no envelope claims a cut it did not make.
        with tempfile.TemporaryDirectory() as tmp:
            for count, expected in (
                    (51, {"errors": 49, "warnings": 1,
                          "notes": 0, "truncated": True,
                          "at_least": False,
                          "total": {"errors": 51,
                                    "warnings": 0,
                                    "notes": 0}}),
                    (50, {"errors": 50, "warnings": 0,
                          "notes": 0})):
                source = "".join(
                    f'def f{i}() -> int:\n    return "x"\n'
                    for i in range(count))
                write(tmp, "many.onx", source)
                proc, doc = check_json("many.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1, count)
                self.assertEqual(len(doc["diagnostics"]), 50,
                                 count)
                self.assertEqual(doc["summary"], expected,
                                 count)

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
            # The summary totals are lower bounds too, in
            # the summary itself, not only in the
            # truncation diagnostic's data.
            self.assertEqual(doc["summary"],
                             {"errors": 49, "warnings": 1,
                              "notes": 0, "truncated": True,
                              "at_least": True,
                              "total": {"errors": 1000,
                                        "warnings": 0,
                                        "notes": 0}})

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

    # Owner decision 2026-12-31 («خليها ماشي الاتنين من
    # عشرة»): the check prover budget is 0.2s per entry.
    # This parity contract is the stdlib is_even shape: even
    # under the 10s build budget it ends unproven after
    # seconds of proving, so under check's 0.2s it must
    # degrade to declared unproven -- runtime check kept,
    # never proven, never silently dropped -- and check
    # must return promptly instead of spending build-scale
    # prover time or hanging.
    HARD = ("def is_even(value: int) -> bool:\n"
            "    ensures result == (value % 2 == 0)\n"
            "    return value % 2 == 0\n"
            "print(is_even(4))\n")

    def test_prover_budget_owner_decision_0_2s_per_entry(self):
        self.assertEqual(
            onyx_module.CHECK_CONTRACT_BUDGET_SECONDS, 0.2)
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "hard.onx", self.HARD)
            start = time.perf_counter()
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "onyx.py"),
                 "check", "--format", "json", "hard.onx"],
                cwd=tmp, capture_output=True, text=True,
                timeout=30)
            elapsed = time.perf_counter() - start
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # Coarse anti-hang bound only: build-scale
            # proving of this contract takes seconds, and
            # the precise p95 gates live in
            # tools/check_timing.py.
            self.assertLess(elapsed, 5.0)
            doc = json.loads(proc.stdout)
            self.assertTrue(doc["ok"])
            self.assertEqual(doc["contracts"],
                             {"proven": 0, "unproven": 1,
                              "broken": 0})
            warnings = [d for d in doc["diagnostics"]
                        if d["code"] == "ONX-W8002"]
            self.assertEqual(len(warnings), 1)
            self.assertIn("unproven",
                          warnings[0]["message"]["en"])
            self.assertIn("runtime check kept",
                          warnings[0]["message"]["en"])
            self.assertIn("check prover budget 0.2s per entry",
                          proc.stderr)
        # Not deleted: generated code for the same
        # budget-degraded status still carries the runtime
        # contract check (a proven contract would lose it).
        compiler = onyx_module.Compiler(
            self.HARD,
            contract_budget=(
                onyx_module.CHECK_CONTRACT_BUDGET_SECONDS),
            collect_errors=True, check_mode=True)
        compiler.validate()
        self.assertIn(
            "contract violated: ensures "
            "result == (value % 2 == 0)",
            compiler.generate())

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


class NestedProjectBreaksTest(unittest.TestCase):
    """Tenth 5.4 re-review: anything named onx.toml used
    to hide a nested tree, the skip was absent from JSON,
    a self-link announced the root as nested, and 20000
    nested projects flooded the announcement outside
    every directory limit."""

    VALID = ('[package]\nname = "inner"\n'
             'version = "0.1.0"\nedition = 1\n')

    def _proj(self, tmp):
        write(tmp, "proj/main.onx",
              "def main() -> None:\n    print(1)\n")
        write(tmp, "proj/inner/bad.onx",
              'def g() -> int:\n    return "no"\n')
        return os.path.join(tmp, "proj", "inner", "onx.toml")

    def test_fake_manifest_never_hides_nested_tree(self):
        for kind in ("dir", "broken_link", "fifo",
                     "garbage", "symlink_valid",
                     "hardlink_valid"):
            with self.subTest(kind=kind), \
                    tempfile.TemporaryDirectory() as tmp:
                manifest_path = self._proj(tmp)
                try:
                    if kind == "dir":
                        os.makedirs(manifest_path)
                    elif kind == "broken_link":
                        os.symlink("nope", manifest_path)
                    elif kind == "fifo":
                        if not hasattr(os, "mkfifo"):
                            self.skipTest("no mkfifo")
                        os.mkfifo(manifest_path)
                    elif kind == "garbage":
                        write(tmp, "proj/inner/onx.toml",
                              "garbage!!!\n")
                    elif kind == "symlink_valid":
                        write(tmp, "elsewhere.toml", self.VALID)
                        os.symlink(
                            os.path.join(tmp,
                                         "elsewhere.toml"),
                            manifest_path)
                    else:
                        write(tmp, "elsewhere.toml", self.VALID)
                        os.link(os.path.join(
                            tmp, "elsewhere.toml"),
                            manifest_path)
                except (OSError, NotImplementedError) as e:
                    self.skipTest(f"{kind} unavailable: {e}")
                proc = run_onx(["check", "proj"], cwd=tmp)
                # Explicit manifest error AND the bad file
                # it used to hide, never rc=0, never a
                # skipped-nested announcement.
                self.assertEqual(proc.returncode, 1,
                                 (kind, proc.stdout,
                                  proc.stderr))
                self.assertIn("type mismatch", proc.stderr)
                self.assertNotIn("skipped nested",
                                 proc.stdout + proc.stderr)
                self.assertTrue(
                    "not a regular file" in proc.stderr
                    or "manifest" in proc.stderr
                    or "hard link" in proc.stderr,
                    (kind, proc.stderr))

    def test_symlink_under_fake_manifest_reports_file(self):
        # Dedup keeps the first name of a file: a root
        # symlink (aaa.onx, or main.onx itself) to a file
        # under a fake nested manifest used to miss
        # context_for's textual-prefix match, collide
        # with the fake manifest's gate on discovery, and
        # never be compiled -- undefined_xyz hidden
        # behind the manifest error alone.  Membership
        # is by real path now, so the file's own error
        # always reports beside the manifest error.
        for link_name in ("aaa.onx", "main.onx"):
            with self.subTest(link=link_name), \
                    tempfile.TemporaryDirectory() as tmp:
                if link_name != "main.onx":
                    write(tmp, "proj/main.onx",
                          "def main() -> None:\n"
                          "    print(1)\n")
                write(tmp, "proj/inner/onx.toml",
                      "garbage!!!\n")
                real = write(
                    tmp, "proj/inner/real.onx",
                    "def f() -> int:\n"
                    "    return undefined_xyz\n")
                try:
                    os.symlink(
                        real,
                        os.path.join(tmp, "proj", link_name))
                except (OSError, NotImplementedError) as e:
                    self.skipTest(
                        f"symlinks unavailable: {e}")
                proc = run_onx(["check", "proj"], cwd=tmp)
                self.assertEqual(proc.returncode, 1,
                                 (proc.stdout, proc.stderr))
                self.assertIn("undefined_xyz", proc.stderr)
                self.assertIn("manifest", proc.stderr)

    def test_root_gate_failure_declares_nested_unseen(self):
        # The root package gate fails before the walk:
        # nested projects below were never enumerated,
        # so total 0 must not read as an exact count --
        # incomplete/truncated set and nested_projects
        # declared in checks_skipped, in text too.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> None:\n    print(1)\n")
            write(tmp, "proj/onx.toml", "garbage!!!\n")
            write(tmp, "proj/inner/onx.toml", self.VALID)
            write(tmp, "proj/inner/bad.onx",
                  'def g() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1,
                             (proc.stdout, proc.stderr))
            self.assertEqual(
                doc["skipped_nested"],
                {"total": 0, "shown": [],
                 "truncated": True, "incomplete": True})
            self.assertIn("nested_projects",
                          doc["checks_skipped"])
            proc = run_onx(["check", "proj"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("nested projects not enumerated",
                          proc.stderr)

    def test_nested_total_incomplete_at_directory_cap(self):
        # Past the directory cap the walk stops with
        # nested projects uncounted (9999 reported of
        # 10005 at the real cap): the count is a lower
        # bound and must say so -- incomplete/truncated
        # in JSON, "at least" in text -- never an exact
        # total.  The cap is patched small; the shape is
        # the real one.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> None:\n    print(1)\n")
            for i in range(12):
                write(tmp, f"proj/n{i:02d}/onx.toml",
                      '[package]\nname = "n%d"\n'
                      'version = "0.1.0"\nedition = 1\n' % i)
            proj = os.path.join(tmp, "proj")
            skipped, incomplete = [], []
            with mock.patch.object(
                    onyx_module,
                    "CHECK_DIR_DIRECTORY_LIMIT", 5):
                files, errors = \
                    onyx_module._check_dir_files(
                        proj, skipped=skipped,
                        incomplete=incomplete)
            self.assertEqual(files, [])
            self.assertTrue(errors)
            self.assertEqual(incomplete, [True])
            self.assertLess(len(skipped), 12)
            sink = {"diagnostics": [], "contracts": None,
                    "path": proj}
            saved = onyx_module._diag_sink
            onyx_module._diag_sink = sink
            stderr = io.StringIO()
            try:
                with mock.patch.object(
                        onyx_module,
                        "CHECK_DIR_DIRECTORY_LIMIT", 5):
                    with contextlib.redirect_stderr(stderr):
                        rc = onyx_module.cmd_check(proj)
            finally:
                onyx_module._diag_sink = saved
            self.assertEqual(rc, 1)
            nested = sink["skipped_nested"]
            self.assertLess(nested["total"], 12)
            self.assertTrue(nested["incomplete"])
            self.assertTrue(nested["truncated"])
            self.assertIn("nested_projects",
                          sink["checks_skipped"])
            self.assertIn("at least", stderr.getvalue())
            self.assertIn("enumeration incomplete",
                          stderr.getvalue())

    def test_valid_nested_declared_in_text_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/inner/onx.toml", self.VALID)
            self._proj(tmp)
            proc = run_onx(["check", "proj"], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("skipped nested project",
                          proc.stdout)
            self.assertIn(os.path.join("proj", "inner"),
                          proc.stdout)
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(doc["ok"])
            self.assertEqual(
                doc["skipped_nested"],
                {"total": 1, "shown": ["proj/inner"],
                 "truncated": False, "incomplete": False})
            self.assertIn("nested_projects",
                          doc["checks_skipped"])
            self.assertIn("embedded_tests",
                          doc["checks_skipped"])
            # Absolute spelling: same display form.
            proc, doc = check_json(
                os.path.join(tmp, "proj"), cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(doc["skipped_nested"]["shown"],
                             ["proj/inner"])
            # A file check skipped none and says so: the
            # field is always in a check envelope.
            proc, doc = check_json("proj/main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                doc["skipped_nested"],
                {"total": 0, "shown": [],
                 "truncated": False, "incomplete": False})

    def test_self_link_is_not_a_nested_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/onx.toml",
                  '[package]\nname = "proj"\n'
                  'version = "0.1.0"\nedition = 1\n')
            write(tmp, "proj/main.onx",
                  "def main() -> None:\n    print(1)\n")
            proc = run_onx(["pkg", "lock", "proj"], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            try:
                os.symlink(os.path.join(tmp, "proj"),
                           os.path.join(tmp, "proj", "self"),
                           target_is_directory=True)
            except (OSError, NotImplementedError) as e:
                self.skipTest(f"symlinks unavailable: {e}")
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(doc["skipped_nested"]["total"], 0)
            self.assertNotIn("nested_projects",
                             doc["checks_skipped"])
            proc = run_onx(["check", "proj"], cwd=tmp)
            self.assertNotIn("skipped nested", proc.stdout)

    def test_many_nested_announcement_truncated(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> None:\n    print(1)\n")
            for i in range(30):
                write(tmp, f"proj/n{i:02d}/onx.toml",
                      '[package]\nname = "n%d"\n'
                      'version = "0.1.0"\nedition = 1\n' % i)
                write(tmp, f"proj/n{i:02d}/bad.onx",
                      'def g() -> int:\n    return "no"\n')
            proc = run_onx(["check", "proj"], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("30 total", proc.stdout)
            self.assertIn("announcement truncated",
                          proc.stdout)
            self.assertLess(len(proc.stdout), 3000)
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(doc["skipped_nested"]["total"],
                             30)
            self.assertEqual(
                len(doc["skipped_nested"]["shown"]),
                onyx_module.CHECK_NESTED_ANNOUNCE_LIMIT)
            self.assertTrue(doc["skipped_nested"]["truncated"])
            # Nested projects count toward the directory
            # cap, and validated manifest bytes toward
            # their declared total: past either, the walk
            # refuses explicitly and checks nothing
            # partially.
            proj = os.path.join(tmp, "proj")
            with mock.patch.object(
                    onyx_module,
                    "CHECK_DIR_DIRECTORY_LIMIT", 10):
                files, errors = \
                    onyx_module._check_dir_files(
                        proj, skipped=[])
            self.assertEqual(files, [])
            self.assertTrue(any(
                "directories" in e.diagnostic.message_en
                for e in errors), errors)
            with mock.patch.object(
                    onyx_module,
                    "CHECK_NESTED_MANIFEST_BYTES", 10):
                files, errors = \
                    onyx_module._check_dir_files(
                        proj, skipped=[])
            self.assertEqual(files, [])
            self.assertTrue(any(
                "nested-project manifests"
                in e.diagnostic.message_en
                for e in errors), errors)

    def test_nested_announcement_char_cap(self):
        shown, total = onyx_module._nested_announcement(
            ["proj/" + "x" * 5000])
        self.assertEqual(total, 1)
        self.assertEqual(len(shown), 1)
        self.assertLessEqual(
            len(shown[0]),
            onyx_module.CHECK_NESTED_ANNOUNCE_CHARS)
        shown, total = onyx_module._nested_announcement(
            [f"proj/{i:03d}/" + "y" * 200
             for i in range(50)])
        self.assertEqual(total, 50)
        self.assertLessEqual(
            len(", ".join(shown)),
            onyx_module.CHECK_NESTED_ANNOUNCE_CHARS)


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
                         "packages.py", "fingerprint.py",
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
            # Shown counts in summary, real totals beside
            # them: 50 shown warnings must not read as the
            # total beside contracts.unproven 60.
            self.assertEqual(doc["summary"],
                             {"errors": 0, "warnings": 50,
                              "notes": 0, "truncated": True,
                              "at_least": False,
                              "total": {"errors": 0,
                                        "warnings": 60,
                                        "notes": 0}})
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
                              "notes": 0, "truncated": True,
                              "at_least": False,
                              "total": {"errors": 40,
                                        "warnings": 40,
                                        "notes": 0}})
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
                         "packages.py", "fingerprint.py",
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
                         "packages.py", "fingerprint.py",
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

    def test_file_uri_matches_server_spelling(self):
        # CI run 88: the LSP test helpers built
        # "file://" + pathname2url(path), which is
        # file://///C:/... on Windows; the server echoed
        # it for open documents but published unopened
        # imports under file:///C:/..., so those cases saw
        # no diagnostics.  The helper must spell the URI
        # exactly as the server does for the same path.
        import lsp as lsp_module
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "helper.onx")
            self.assertEqual(file_uri(path),
                             lsp_module.path_to_uri(path))
            self.assertFalse(
                file_uri(path).startswith("file:////"),
                file_uri(path))

    def test_display_path_short_long_spelling(self):
        # Run 68: on Windows the entry dir spelled with an
        # 8.3 short component (RUNNER~1) while the diagnostic
        # file was spelled long (runneradmin), so relpath
        # escaped the tree and spans collapsed to the
        # basename (helper.onx, not proj/helper.onx).  Both
        # sides expand through _long_path first.  The
        # simulated roots carry this platform's root spelling
        # (CI run 88: bare "/short" on Windows abspaths onto
        # the current drive, the fake mapping never matched,
        # and the case failed on the simulation, not the
        # display logic).
        def rooted(*parts):
            if os.name == "nt":
                return os.path.join("C:\\", *parts)
            return os.path.join("/", *parts)
        short = rooted("short")
        long = rooted("long")
        mapping = {os.path.join(short, "proj"):
                   os.path.join(long, "proj"),
                   short: long}
        def fake_long(path):
            for short_root, long_root in mapping.items():
                if path == short_root or path.startswith(
                        short_root + os.sep):
                    return long_root + path[len(short_root):]
            return path
        with mock.patch.object(onyx_module, "_long_path",
                               fake_long):
            self.assertEqual(
                onyx_module._display_path(
                    os.path.join(long, "proj", "helper.onx"),
                    short),
                "proj/helper.onx")
            self.assertEqual(
                onyx_module._display_path(
                    os.path.join(short, "proj", "helper.onx"),
                    long),
                "proj/helper.onx")
            # Genuinely outside still reduces to basename.
            self.assertEqual(
                onyx_module._display_path(
                    rooted("elsewhere", "helper.onx"), short),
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
            # The unreadable subtree was never enumerated,
            # so nested projects inside it are uncounted:
            # incomplete, and declared skipped.
            self.assertEqual(
                sink["checks_skipped"],
                ["contracts", "embedded_tests",
                 "nested_projects"])
            self.assertTrue(
                sink["skipped_nested"]["incomplete"])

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
                         "packages.py", "fingerprint.py",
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


class Review51SixthBreaksTest(unittest.TestCase):
    """Sixth adversarial review, two breaks:

    (1) One ui error inside a column hid its siblings:
    _parse_ui_element raised the first prop/unknown-element
    error and top-level recovery skipped the whole column,
    so sibling prop errors and sibling expression errors
    never reported.  The nested element/prop is the
    collection unit now.

    (2) JSON machine-fix verification recompiled the file
    per candidate without bound: a 10000-line file with 49
    candidate errors ran past 120s, although every
    verification was doomed by the other 48 errors.
    Verification is skipped when other errors remain in
    the entry, identical fixed programs verify once
    (cache), and a declared numeric/time budget bounds
    the rest, declared in checks_skipped.
    """

    def _codes(self, doc):
        return [(d["code"], d["span"]["start"]["line"])
                for d in doc["diagnostics"]]

    def test_ui_nested_element_and_prop_errors_all_reported(self):
        source = (
            'ui App:\n    window title="t"\n'
            "    state n = 0\n    column:\n"
            '        text "a" bogus=1 size=999\n'
            '        text f"{missing1}"\n'
            '        label "x"\n'
            '        text "b" color=red weight=heavy\n'
            "        row:\n"
            '            text f"{missing2}"\n'
            '            text "c" bogus=2\n'
            '        text f"{missing3}"\n'
            "    action go:\n        n = 1\n"
            '    button "go" on_click=go\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            # Every element/prop error, and every sibling
            # expression error, in one run: the first bad
            # prop (line 5) hides nothing behind it.
            self.assertEqual(self._codes(doc), [
                ("ONX-E6002", 5), ("ONX-E6003", 5),
                ("ONX-E6001", 6), ("ONX-E6002", 7),
                ("ONX-E6003", 8), ("ONX-E6003", 8),
                ("ONX-E6001", 10), ("ONX-E6002", 11),
                ("ONX-E6001", 12)])
            messages = [d["message"]["en"]
                        for d in doc["diagnostics"]]
            for name in ("missing1", "missing2", "missing3"):
                self.assertTrue(
                    any(name in m for m in messages), name)

    def test_ui_broken_container_and_content_hide_no_siblings(self):
        # Header props, a missing colon, an empty column,
        # an unknown container with broken children,
        # triple-quoted/broken content with bad props, and
        # misindented elements: each is its own unit and
        # none hides the elements or actions behind it
        # (on_click=go resolves, so the action was read).
        source = (
            'ui App:\n    window title="t" bogus=1 extra=2\n'
            "    state n = 0\n"
            "    column padding=999 align=diagonal bogus=3:\n"
            "        button Save on_click=go style=banana\n"
            '        button "x"\n'
            "        column:\n"
            "        row\n"
            '            text f"{missing_row}"\n'
            "        panel:\n"
            '            text f"{missing_panel}"\n'
            '            label "y"\n'
            '        text """triple""" size=999\n'
            "        text @ size=888\n"
            '            text f"{missing_indent}"\n'
            '      text f"{missing_misindented}"\n'
            "    action go:\n        n = 1\n")
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(self._codes(doc), [
                ("ONX-E6002", 2), ("ONX-E6002", 2),
                ("ONX-E6003", 4), ("ONX-E6003", 4),
                ("ONX-E6002", 4), ("ONX-E6003", 5),
                ("ONX-E6003", 5), ("ONX-E6004", 6),
                ("ONX-E6004", 7), ("ONX-E6001", 8),
                ("ONX-E6001", 9), ("ONX-E6002", 10),
                ("ONX-E6001", 11), ("ONX-E6002", 12),
                ("ONX-E6003", 13), ("ONX-E6003", 13),
                ("ONX-E6003", 14), ("ONX-E6003", 14),
                ("ONX-E6001", 15), ("ONX-E6001", 15),
                ("ONX-E6001", 16), ("ONX-E6001", 16)])
            # No cascade on top: the broken style does not
            # invent a second-primary error, and the
            # salvaged on_click does not invent a missing
            # on_click for the label-broken button.
            messages = [d["message"]["en"]
                        for d in doc["diagnostics"]]
            self.assertFalse(any("only one primary" in m
                                 for m in messages))
            self.assertEqual(
                sum("every button needs on_click" in m
                    for m in messages), 1)

    def test_ui_many_nested_errors_up_to_fifty_cap(self):
        lines = ['ui App:', '    window title="t"',
                 "    state n = 0", "    column:"]
        lines += [f'        text "x{i}" bogus={i}'
                  for i in range(60)]
        lines += ["    action go:", "        n = 1",
                  '    button "go" on_click=go']
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", "\n".join(lines) + "\n")
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(len(doc["diagnostics"]), 50)
            self.assertEqual(doc["summary"],
                             {"errors": 49, "warnings": 1,
                              "notes": 0, "truncated": True,
                              "at_least": False,
                              "total": {"errors": 60,
                                        "warnings": 0,
                                        "notes": 0}})
            truncation = doc["diagnostics"][-1]
            self.assertEqual(truncation["code"], "ONX-W8003")
            self.assertEqual(truncation["data"]["dropped"], 11)

    def test_ui_nested_build_still_first_error(self):
        source = (
            'ui App:\n    window title="t"\n'
            "    state n = 0\n    column:\n"
            '        text "a" bogus=1\n'
            '        text f"{missing1}"\n'
            "    action go:\n        n = 1\n"
            '    button "go" on_click=go\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc = run_onx(["emit-ui", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('unknown text property "bogus"',
                          proc.stderr)
            self.assertNotIn("missing1", proc.stderr)

    def test_ui_surrogate_and_deep_nesting_hide_no_siblings(self):
        # JsGen's element scan used to raise on the first
        # lone surrogate, hiding sibling expression errors
        # even though their prop errors (parse time) showed.
        source = (
            'ui App:\n    window title="t"\n'
            "    state n = 0\n    column:\n"
            '        text "\\ud800"\n'
            '        text f"{missing1}"\n'
            '        text "b" bogus=1\n'
            "    action go:\n        n = 1\n"
            '    button "go" on_click=go\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(self._codes(doc), [
                ("ONX-E6001", 5), ("ONX-E6001", 6),
                ("ONX-E6002", 7)])
        # Past the nesting limit, the deep subtree is one
        # diagnostic and the sibling after it still reports.
        lines = ['ui App:', '    window title="t"',
                 "    state n = 0", "    column:"]
        for i in range(105):
            lines.append("        " + "    " * i + "column:")
        lines.append("        " + "    " * 105 + 'text "deep"')
        lines.append('        text f"{missing_after_deep}"')
        lines += ["    action go:", "        n = 1",
                  '    button "go" on_click=go']
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "deep.onx", "\n".join(lines) + "\n")
            proc, doc = check_json("deep.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [code for code, _line in self._codes(doc)],
                ["ONX-E6001", "ONX-E6001"])
            self.assertIn(
                "missing_after_deep",
                doc["diagnostics"][1]["message"]["en"])

    COPY_ERROR = ("def f(xs: list[int]) -> int:\n"
                  "    ys = xs\n    return 1\n")

    def test_machine_fix_skipped_when_other_errors_remain(self):
        with tempfile.TemporaryDirectory() as tmp:
            # One candidate, no other error: verified and
            # machine_applicable, nothing declared skipped.
            write(tmp, "one.onx",
                  self.COPY_ERROR + "print(f([1]))\n")
            proc, doc = check_json("one.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [d["fix"]["kind"] for d in doc["diagnostics"]],
                ["machine_applicable"])
            self.assertNotIn("machine_fix_verification",
                             doc["checks_skipped"])
            # Two candidates in one entry: each verification
            # would fail on the other error and downgrade
            # to manual anyway, so neither recompiles and
            # the skip is declared.
            write(tmp, "two.onx",
                  self.COPY_ERROR
                  + "def g(xs: list[int]) -> int:\n"
                    "    ys = xs\n    return 2\n"
                    "print(f([1]) + g([2]))\n")
            proc, doc = check_json("two.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [d["fix"]["kind"] for d in doc["diagnostics"]],
                ["manual", "manual"])
            self.assertIn("machine_fix_verification",
                          doc["checks_skipped"])

    def test_machine_fix_other_entry_error_does_not_block(self):
        # A directory check: the orphan's error is not part
        # of main's program, so main's candidate still
        # verifies instead of being skipped with it.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  self.COPY_ERROR + "print(f([1]))\n")
            write(tmp, "proj/orphan.onx",
                  'def h() -> int:\n    return "no"\n')
            proc, doc = check_json("proj", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            kinds = {d["span"]["file"]: d["fix"]["kind"]
                     for d in doc["diagnostics"]}
            self.assertEqual(kinds["proj/main.onx"],
                             "machine_applicable")
            self.assertEqual(kinds["proj/orphan.onx"], "manual")
            self.assertNotIn("machine_fix_verification",
                             doc["checks_skipped"])

    def test_machine_fix_numeric_cap_declared(self):
        # Ten entries, each with one candidate and no other
        # error in its entry: at most the declared limit
        # verify, the rest downgrade to manual with the
        # skip declared -- never ten recompiles, never a
        # silent unverified machine_applicable.
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(10):
                # Distinct fixed programs: identical ones
                # would verify once from cache (below) and
                # never reach the numeric cap.
                write(tmp, f"many/a{i}.onx",
                      "def f(xs: list[int]) -> int:\n"
                      f"    ys = xs\n    return {i}\n")
            proc, doc = check_json("many", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            kinds = [d["fix"]["kind"]
                     for d in doc["diagnostics"]]
            self.assertEqual(len(kinds), 10)
            self.assertGreaterEqual(
                kinds.count("machine_applicable"), 1)
            self.assertLessEqual(
                kinds.count("machine_applicable"),
                onyx_module.MACHINE_FIX_VERIFY_LIMIT)
            self.assertGreaterEqual(kinds.count("manual"), 1)
            self.assertIn("machine_fix_verification",
                          doc["checks_skipped"])
            # Identical entries verify once from cache:
            # all ten are machine_applicable and nothing
            # is declared skipped.
            for i in range(10):
                write(tmp, f"same/a{i}.onx", self.COPY_ERROR)
            proc, doc = check_json("same", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [d["fix"]["kind"] for d in doc["diagnostics"]],
                ["machine_applicable"] * 10)
            self.assertNotIn("machine_fix_verification",
                             doc["checks_skipped"])

    def test_machine_fix_cache_and_time_budget(self):
        # Declared budget, in --help with the same numbers.
        self.assertEqual(onyx_module.MACHINE_FIX_VERIFY_LIMIT, 8)
        self.assertEqual(
            onyx_module.MACHINE_FIX_VERIFY_SECONDS, 2.0)
        help_proc = run_onx(["--help"])
        self.assertIn("at most 8", help_proc.stdout)
        self.assertIn("2 seconds of verification time",
                      help_proc.stdout)
        self.assertIn("machine_fix_verification",
                      help_proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            source = self.COPY_ERROR + "print(f([1]))\n"
            path = write(tmp, "m.onx", source)
            diag = diagnostics.make_diagnostic(
                "assigning a list[int] value here would alias "
                "or silently copy it; write .copy() for an "
                "explicit copy",
                line=2, col=5, code="ONX-E2004", file=path)
            diag.enrich("m.onx", source,
                        source.encode("utf-8"))
            self.assertEqual(diag.fix_kind, "machine_applicable")
            sink = {"path": path, "command": "check"}
            fake = mock.Mock()
            fake.ui = None
            fake.generate.return_value = ""
            state = {"cache": {}, "count": 0, "deadline": None,
                     "skipped": False, "entry_sources": {}}
            with mock.patch.object(
                    onyx_module, "Compiler",
                    return_value=fake) as compiler:
                # Identical fixed program: verified once,
                # the second candidate is a cache hit and
                # spends no budget -- including through a
                # different entry file with identical
                # source in the same directory.
                self.assertTrue(onyx_module._verify_machine_fix(
                    diag, path, source, sink, state=state))
                self.assertTrue(onyx_module._verify_machine_fix(
                    diag, path, source, sink, state=state))
                other_path = write(tmp, "other.onx", source)
                self.assertTrue(onyx_module._verify_machine_fix(
                    diag, other_path, source,
                    {"path": other_path, "command": "check"},
                    state=state))
                self.assertEqual(compiler.call_count, 1)
                self.assertEqual(state["count"], 1)
                # Numeric budget spent: skipped, declared,
                # no recompile.
                spent = {"cache": {},
                         "count": onyx_module
                         .MACHINE_FIX_VERIFY_LIMIT,
                         "deadline": None, "skipped": False,
                         "entry_sources": {}}
                self.assertFalse(onyx_module._verify_machine_fix(
                    diag, path, source, sink, state=spent))
                self.assertTrue(spent["skipped"])
                self.assertEqual(compiler.call_count, 1)
                # Time budget spent: same.
                expired = {"cache": {}, "count": 0,
                           "deadline": time.monotonic() - 1,
                           "skipped": False,
                           "entry_sources": {}}
                self.assertFalse(onyx_module._verify_machine_fix(
                    diag, path, source, sink, state=expired))
                self.assertTrue(expired["skipped"])
                self.assertEqual(compiler.call_count, 1)

    def test_json_check_large_file_many_candidates_bounded(self):
        # The review case: 10000+ lines, 49 candidate
        # errors.  It ran past 120s when every candidate
        # recompiled the file; now no candidate recompiles
        # (the other 48 errors remain in its entry) and
        # the envelope costs about one check.
        parts = []
        for i in range(2500):
            parts.append(
                f"def f{i}(x: int) -> int:\n"
                f"    y = x + {i}\n    return y\n\n")
        for i in range(49):
            parts.append(
                f"def g{i}(xs: list[int]) -> int:\n"
                "    ys = xs\n    return 1\n")
        parts.append("print(f0(1))\n")
        source = "".join(parts)
        self.assertGreater(source.count("\n"), 10000)
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "big.onx", source)
            started = time.monotonic()
            proc, doc = check_json("big.onx", cwd=tmp)
            elapsed = time.monotonic() - started
            print(f"large JSON check (10148 lines, 49 "
                  f"candidates): {elapsed:.2f}s")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertLess(
                elapsed, 15,
                f"large JSON check took {elapsed:.2f}s")
            self.assertEqual(doc["summary"]["errors"], 49)
            self.assertEqual(
                {d["fix"]["kind"] for d in doc["diagnostics"]},
                {"manual"})
            self.assertIn("machine_fix_verification",
                          doc["checks_skipped"])


class Review51UiCollectionFollowupTest(unittest.TestCase):
    """Re-review breaks in the ui-collection fix itself."""

    def test_long_broken_props_line_bounded(self):
        # 1600 repetitions of junk + a duplicate prop on
        # one 16KB line: the near-context carried the
        # whole line remainder in every error and ~3200
        # errors were manufactured past the 1000 collect
        # bound, so JSON check took ~10s and emitted
        # ~842KB despite the 50-diagnostic cap.  Now the
        # context is capped at 80 chars and ui collection
        # stops creating errors at the declared bound.
        source = ('ui App:\n    column:\n        text "x"'
                  + " @ size=20" * 1600 + "\n")
        _blanked, spec = onyx_module.extract_ui(
            source, collect_errors=True)
        self.assertEqual(len(spec["errors"]),
                         onyx_module.COLLECT_ERROR_LIMIT)
        self.assertTrue(spec["errors_truncated"])
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            started = time.monotonic()
            proc, doc = check_json("m.onx", cwd=tmp)
            elapsed = time.monotonic() - started
            print(f"long broken props line (1600 repeats): "
                  f"{elapsed:.2f}s, "
                  f"{len(proc.stdout.encode('utf-8'))} bytes")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            # Coarse gate only (the size/message/bound
            # asserts above are the deterministic part):
            # ~0.9s unloaded, against ~10.5s before.
            self.assertLess(elapsed, 8)
            self.assertLess(
                len(proc.stdout.encode("utf-8")), 200_000)
            self.assertEqual(len(doc["diagnostics"]), 50)
            truncation = doc["diagnostics"][-1]
            self.assertEqual(truncation["code"], "ONX-W8003")
            self.assertTrue(truncation["data"]["at_least"])
            self.assertGreaterEqual(
                truncation["data"]["dropped"], 951)
            for diag in doc["diagnostics"][:-1]:
                self.assertLess(len(diag["message"]["en"]), 200)

    def test_imported_broken_ui_is_one_structural_error(self):
        # The helper's ui is forbidden as a whole: its
        # internal bogus prop / undefined name / unknown
        # element are not reported at all, the one
        # ONX-E5004 replaces them, and main's own type
        # error is collected in the same run -- file and
        # directory alike, exactly as with a clean helper
        # ui.  Build raises the same one error first.
        main = ('import h\n\ndef main():\n'
                '    x: int = "s"\n    print(x)\n')
        broken = ('def f() -> int:\n    return 1\n\nui H:\n'
                  '    column:\n        text "x" bogus=1\n'
                  '        text f"{missing_h}"\n'
                  '        label "y"\n')
        clean = ('def f() -> int:\n    return 1\n\nui H:\n'
                 '    column:\n        text "x"\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "main.onx", main)
            for helper in (broken, clean):
                write(tmp, "h.onx", helper)
                for target in ("main.onx", "."):
                    proc, doc = check_json(target, cwd=tmp)
                    self.assertEqual(proc.returncode, 1,
                                     proc.stderr)
                    self.assertEqual(
                        [(d["code"], d["span"]["file"],
                          d["span"]["start"]["line"])
                         for d in doc["diagnostics"]],
                        [("ONX-E5004", "main.onx", 1),
                         ("ONX-E1001", "main.onx", 4)],
                        (helper, target))
                    messages = [d["message"]["en"]
                                for d in doc["diagnostics"]]
                    for hidden in ("bogus", "missing_h",
                                   "label"):
                        self.assertFalse(
                            any(hidden in m for m in messages),
                            (hidden, messages))
                    self.assertIsNotNone(doc["contracts"])
            write(tmp, "h.onx", broken)
            proc = run_onx(["build", "main.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('module "h" has a ui block',
                          proc.stderr)
            self.assertNotIn("bogus", proc.stderr)

    def test_tab_in_column_collected_like_misindent(self):
        # One tab-indented element used to abort the whole
        # ui parse before collection: one diagnostic,
        # contracts null, siblings hidden.  Now the tab
        # is the line's own error and the element and its
        # siblings are checked, as a misindented
        # element's are; build still raises it first.
        source = ('ui App:\n    column:\n'
                  '\t\ttext f"{missing1}" bogus=1\n'
                  '        text f"{missing2}"\n'
                  '        label "y"\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"])
                 for d in doc["diagnostics"]],
                [("ONX-E6001", 3), ("ONX-E6001", 3),
                 ("ONX-E6002", 3), ("ONX-E6001", 4),
                 ("ONX-E6002", 5)])
            messages = [d["message"]["en"]
                        for d in doc["diagnostics"]]
            self.assertIn("use spaces, not tabs", messages[0])
            self.assertTrue(any("missing1" in m
                                for m in messages))
            self.assertTrue(any("missing2" in m
                                for m in messages))
            self.assertIsNotNone(doc["contracts"])
            proc = run_onx(["emit-ui", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("use spaces, not tabs", proc.stderr)
            self.assertNotIn("bogus", proc.stderr)
            self.assertNotIn("missing1", proc.stderr)
            # A tab inside an action body likewise: the
            # statement and its sibling still report, at
            # their raw columns.
            write(tmp, "a.onx",
                  'ui App:\n    state count = 0\n'
                  '    column:\n        text f"{count}"\n'
                  '        button "Go" on_click=go\n'
                  '    action go:\n'
                  '\t\tcount = missing_act\n'
                  '        count = "s"\n')
            proc, doc = check_json("a.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [(d["code"], d["span"]["start"]["line"],
                  d["span"]["start"]["column"])
                 for d in doc["diagnostics"]],
                [("ONX-E6001", 7, 1), ("ONX-E6001", 7, 11),
                 ("ONX-E1001", 8, 9)])
            self.assertIsNotNone(doc["contracts"])


class Review51AtLeastAndLongNameTest(unittest.TestCase):
    """Second re-review: at_least lost on structural paths,
    and quadratic/size blowup from a long type name."""

    @staticmethod
    def _ui_props(count):
        props = " ".join(f"bogus{i}=1" for i in range(count))
        return ('ui App:\n    column:\n'
                f'        text "x" {props}\n')

    def _truncation(self, doc):
        self.assertEqual(len(doc["diagnostics"]), 50)
        truncation = doc["diagnostics"][-1]
        self.assertEqual(truncation["code"], "ONX-W8003")
        self.assertEqual(truncation["data"]["shown"], 49)
        return truncation

    def test_collect_bound_boundaries_with_and_without_structural(self):
        # 999/1000/1001 unknown ui properties, alone and
        # behind a syntax error.  Exactly the 1000 collect
        # bound alone is an exact count (no at_least,
        # contracts still proven); past it the count is a
        # declared lower bound on every path.  Behind a
        # syntax error semantic validation cannot run, so
        # even 999/1000 properties are a declared lower
        # bound (semantic_validation in checks_skipped):
        # a missing name in the block could still hide
        # behind the syntax error, and the total must not
        # read complete.  Past the bound ui collection
        # stops in the constructor, before contract
        # proving, so contracts are declared skipped
        # there -- never claimed.
        cases = [
            # (ui errors, structural prefix, dropped,
            #  at_least, contracts present)
            (999, "", 950, False, True),
            (1000, "", 951, False, True),
            (1001, "", 951, True, False),
            (999, "x = = 1\n", 951, True, False),
            (1000, "x = = 1\n", 952, True, False),
            (1001, "x = = 1\n", 952, True, False),
        ]
        for count, prefix, dropped, at_least, contracts in cases:
            with self.subTest(count=count, structural=bool(prefix)):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx",
                          prefix + self._ui_props(count))
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    truncation = self._truncation(doc)
                    self.assertEqual(
                        truncation["data"]["dropped"], dropped)
                    if at_least:
                        self.assertTrue(
                            truncation["data"]["at_least"])
                        self.assertIn(
                            "at least",
                            truncation["message"]["en"])
                        self.assertIn(
                            "على الأقل",
                            truncation["message"]["ar"])
                        self.assertIn("at least", proc.stderr)
                    else:
                        self.assertNotIn(
                            "at_least", truncation["data"])
                        self.assertNotIn(
                            "at least",
                            truncation["message"]["en"])
                    if contracts:
                        self.assertIsNotNone(doc["contracts"])
                    else:
                        # Absent key, declared in
                        # checks_skipped -- never a claimed
                        # verdict.
                        self.assertIsNone(doc.get("contracts"))
                        self.assertIn("contracts",
                                      doc["checks_skipped"])
                        if prefix:
                            self.assertIn(
                                "semantic_validation",
                                doc["checks_skipped"])

    def test_at_least_survives_every_structural_path(self):
        # The same 1001 ui properties behind each
        # structural rejection, and in a directory check:
        # every path declares the lower bound.
        ui = self._ui_props(1001)
        cases = [
            ("syntax", {"m.onx": "x = = 1\n" + ui},
             "m.onx", "ONX-E0001"),
            ("ui top-level code", {"m.onx": "x = 1\n" + ui},
             "m.onx", "ONX-E6005"),
            ("duplicate def",
             {"m.onx": "def f() -> int:\n    return 1\n"
                       "def f() -> int:\n    return 2\n" + ui},
             "m.onx", "ONX-E2002"),
            ("missing import",
             {"m.onx": "import nope\n" + ui},
             "m.onx", "ONX-E5001"),
            ("directory",
             {"proj/main.onx": "x = = 1\n" + ui},
             "proj", "ONX-E0001"),
        ]
        for label, files, target, code in cases:
            with self.subTest(path=label):
                with tempfile.TemporaryDirectory() as tmp:
                    for name, source in files.items():
                        write(tmp, name, source)
                    proc, doc = check_json(target, cwd=tmp)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    truncation = self._truncation(doc)
                    self.assertEqual(
                        truncation["data"]["dropped"], 952)
                    self.assertTrue(truncation["data"]["at_least"])
                    self.assertIn(
                        "at least 1001 diagnostics",
                        truncation["message"]["en"])
                    self.assertIn(
                        code,
                        [d["code"] for d in doc["diagnostics"]])
        # Text mode declares the same lower bound.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", "x = = 1\n" + ui)
            proc = run_onx(["check", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("at least 952 dropped", proc.stderr)

    def test_non_ui_collect_bound_boundaries(self):
        # The ordinary (validate-time) collection path at
        # the same boundary: exactly 1000 is exact with
        # contracts proven, 1001 is a lower bound.
        for count, dropped, at_least in (
                (1000, 951, False), (1001, 951, True)):
            with self.subTest(count=count):
                source = "def main() -> None:\n" + "".join(
                    f"    print(undefined_{i})\n"
                    for i in range(count))
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    truncation = self._truncation(doc)
                    self.assertEqual(
                        truncation["data"]["dropped"], dropped)
                    self.assertEqual(
                        bool(truncation["data"].get("at_least")),
                        at_least)
                    self.assertIsNotNone(doc["contracts"])

    def test_long_type_name_e2004_bounded(self):
        # A struct named with 20000/50000 chars: one
        # E2004 used to take 3.53s/12.47s (unanchored
        # copy/module slot patterns backtracking at every
        # position inside the name repeated in the Arabic
        # half) and repeat the name whole ~3 times.
        # Declared bounds: under 8s and 20KB of JSON,
        # message under 300 chars naming the full length.
        for length in (20000, 50000):
            with self.subTest(length=length):
                name = "A" + "a" * (length - 1)
                source = (f"struct {name}:\n    v: int\n"
                          f"x = {name}(1)\ny: int = x\nprint(y)\n")
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    started = time.monotonic()
                    proc, doc = check_json("m.onx", cwd=tmp)
                    elapsed = time.monotonic() - started
                    print(f"E2004 name {length}: {elapsed:.2f}s, "
                          f"{len(proc.stdout.encode())} bytes")
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    self.assertLess(elapsed, 8)
                    self.assertLess(
                        len(proc.stdout.encode("utf-8")), 20_000)
                    self.assertEqual(len(doc["diagnostics"]), 1)
                    diag = doc["diagnostics"][0]
                    self.assertEqual(diag["code"], "ONX-E2004")
                    self.assertLess(len(diag["message"]["en"]), 300)
                    self.assertLess(len(diag["message"]["ar"]), 300)
                    self.assertIn(f"({length} chars #",
                                  diag["message"]["en"])
                    self.assertTrue(
                        diag["fix"]["title"]["en"].startswith(
                            "copy explicitly with .copy()"))

    def test_long_type_name_many_errors_and_ui_props_bounded(self):
        # 49 alias errors against a 50000-char struct name
        # used to take ~32s and emit 7.4MB of JSON;
        # declared bounds: under 15s and 200KB.
        name = "A" + "a" * 49999
        source = (f"struct {name}:\n    v: int\n"
                  f"x = {name}(1)\n"
                  + "".join(f"y{i} = x\n" for i in range(49))
                  + "print(x.v)\n")
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            started = time.monotonic()
            proc, doc = check_json("m.onx", cwd=tmp)
            elapsed = time.monotonic() - started
            print(f"49 E2004 name 50000: {elapsed:.2f}s, "
                  f"{len(proc.stdout.encode())} bytes")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertLess(elapsed, 15)
            self.assertLess(len(proc.stdout.encode("utf-8")),
                            200_000)
            self.assertLess(len(proc.stderr.encode("utf-8")),
                            200_000)
            self.assertEqual(len(doc["diagnostics"]), 49)
            self.assertEqual(
                {d["code"] for d in doc["diagnostics"]},
                {"ONX-E2004"})
            for diag in doc["diagnostics"]:
                self.assertLess(len(diag["message"]["en"]), 300)
        # Five ui properties named with 100000 chars used
        # to emit 1.5MB; declared bound: under 50KB.
        props = " ".join("b" + "o" * 99999 + f"{i}=1"
                         for i in range(5))
        source = ('ui App:\n    column:\n'
                  f'        text "x" {props}\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            started = time.monotonic()
            proc, doc = check_json("m.onx", cwd=tmp)
            elapsed = time.monotonic() - started
            print(f"5 ui props 100000: {elapsed:.2f}s, "
                  f"{len(proc.stdout.encode())} bytes")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertLess(elapsed, 20)
            self.assertLess(len(proc.stdout.encode("utf-8")),
                            50_000)
            self.assertEqual(len(doc["diagnostics"]), 5)
            for diag in doc["diagnostics"]:
                self.assertEqual(diag["code"], "ONX-E6002")
                self.assertLess(len(diag["message"]["en"]), 300)
                self.assertLess(len(diag["data"]["name"]), 150)
                self.assertIn("(100001 chars #",
                              diag["data"]["name"])

    def test_long_name_cap_boundary_and_family_anchors(self):
        # Exact up to the declared limit, capped past it,
        # and two long names sharing a prefix stay
        # distinct through the length+hash marker.
        exact = "x" * diagnostics.LONG_NAME_EXACT_LIMIT
        diag = diagnostics.make_diagnostic(
            f'undefined variable "{exact}"')
        self.assertEqual(diag.data["name"], exact)
        over = "x" * (diagnostics.LONG_NAME_EXACT_LIMIT + 1)
        diag = diagnostics.make_diagnostic(
            f'undefined variable "{over}"')
        self.assertIn(
            f"({len(over)} chars #", diag.data["name"])
        self.assertLess(len(diag.data["name"]), 150)
        first = diagnostics.cap_long_names("a" * 300 + "b" * 300)
        second = diagnostics.cap_long_names("a" * 300 + "c" * 300)
        self.assertNotEqual(first, second)
        # The anchored copy/module slots still strip the
        # whole name, so family selection is unchanged:
        # a loop copy named field and a module named
        # binding keep their own fix families.
        self.assertEqual(
            onyx_module._fix_family_text("x = field.copy()"),
            "x = x.copy()")
        self.assertIn(
            "no x.onx",
            onyx_module._fix_family_text(
                'cannot find module "binding": '
                "no binding.onx next to this file"))
        self.assertEqual(
            onyx_module._fix_family_text(
                "keep one of helper.onx/helper.onyx"),
            "keep one of x.onx/x.onx")
        fix = onyx_module._fix_for_m3_message(
            '"field" is a loop copy, so changing it would '
            "not change the list; copy it to a variable "
            "first: x = field.copy()")
        self.assertTrue(fix[0].startswith(
            "copy explicitly with .copy()"))
        fix = onyx_module._fix_for_m3_message(
            'cannot find module "binding": '
            "no binding.onx next to this file")
        self.assertTrue(fix[0].startswith(
            "import one local module by name"))


class Review51StructuralUiAndDisplayBoundsTest(unittest.TestCase):
    """Third re-review of 5.1: five confirmed breaks.

    1. Structural paths inside extract_ui (second ui
       block, broken ui header, raw NUL, doubled BOM)
       dropped all collected ui errors and at_least:
       60 unknown properties + a second block was one
       ONX-E6004, summary 1 error; 1001 properties was
       still one diagnostic, no ONX-W8003.
    2. The display cap was bypassed by quoted text with
       spaces/commas: a duplicate test name of 24999
       chars ("word word ...") had message.en 25035 and
       data.name 24999, JSON 76328 bytes; at 249999
       chars JSON was 751332 bytes.  Same for a duplicate
       match case / dict key and a contract compared
       against a long string (data.contract 25006+).
    3. Generated name lists were unbounded: an enum with
       20000 variants missing one case had message.en
       188929, data.missing 19999 items, JSON 808314
       bytes; a struct with 20000 fields JSON 299383;
       a module defining 2000 names JSON 27291+ for one
       diagnostic.
    4. A read-only parameter named with 257 chars lost
       its machine fix (manual, no edits) where 256 was
       machine_applicable, because _machine_edits
       compared source tokens with the capped data.name.
    5. The cap hash was 8 hex (32 bits): two 300-char
       names sharing the first 80 chars and the hash
       were found after ~67984 tries, giving identical
       message.en and data.name.  The hash is now 16 hex
       (64 bits) -- practical distinction, documented
       as not a mathematical guarantee.
    """

    @staticmethod
    def _ui_props(count):
        props = " ".join(f"bogus{i}=1" for i in range(count))
        return ('ui App:\n    column:\n'
                f'        text "x" {props}\n')

    def test_structural_ui_paths_keep_collected_errors(self):
        # Every structural escape from extract_ui carries
        # the collected ui errors and the truncation flag,
        # with an honest count in JSON and text: 3 props
        # shows the structural code itself, 60 props is
        # 61 total / 12 dropped exact, 1001 props is a
        # declared lower bound (at least 1001, 952 dropped).
        suffixes = [
            ("second block",
             'ui Other:\n    column:\n        text "y"\n',
             "ONX-E6004"),
            ("broken header", "ui\n", "ONX-E6001"),
            ("nul", "\x00\n", "ONX-E0004"),
        ]
        for label, suffix, code in suffixes:
            for count, dropped, at_least in (
                    (3, None, False), (60, 12, False),
                    (1001, 952, True)):
                with self.subTest(path=label, count=count):
                    with tempfile.TemporaryDirectory() as tmp:
                        write(tmp, "m.onx",
                              self._ui_props(count) + suffix)
                        proc, doc = check_json("m.onx", cwd=tmp)
                        self.assertEqual(proc.returncode, 1,
                                         proc.stderr)
                        codes = [d["code"]
                                 for d in doc["diagnostics"]]
                        if dropped is None:
                            self.assertEqual(
                                sorted(codes),
                                sorted(["ONX-E6002"] * 3 + [code]))
                            self.assertEqual(
                                doc["summary"]["errors"], 4)
                        else:
                            self.assertEqual(len(codes), 50)
                            truncation = doc["diagnostics"][-1]
                            self.assertEqual(
                                truncation["code"], "ONX-W8003")
                            self.assertEqual(
                                truncation["data"]["shown"], 49)
                            self.assertEqual(
                                truncation["data"]["dropped"],
                                dropped)
                            self.assertEqual(
                                bool(truncation["data"].get(
                                    "at_least")), at_least)
                            if at_least:
                                self.assertIn(
                                    "at least 1001 diagnostics",
                                    truncation["message"]["en"])
                            else:
                                self.assertIn(
                                    "of 61 diagnostics",
                                    truncation["message"]["en"])
        # Doubled BOM: the BOM error is at line 1, so it is
        # shown itself even at 60/1001 properties.
        for count, dropped, at_least in (
                (3, None, False), (60, 12, False),
                (1001, 952, True)):
            with self.subTest(path="double bom", count=count):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx",
                          "\ufeff\ufeff" + self._ui_props(count))
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1,
                                     proc.stderr)
                    codes = [d["code"] for d in doc["diagnostics"]]
                    self.assertIn("ONX-E0004", codes)
                    if dropped is None:
                        self.assertEqual(doc["summary"]["errors"], 4)
                    else:
                        truncation = doc["diagnostics"][-1]
                        self.assertEqual(
                            truncation["data"]["dropped"], dropped)
                        self.assertEqual(
                            bool(truncation["data"].get("at_least")),
                            at_least)
        # Text mode declares the same honest total.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", self._ui_props(60)
                  + 'ui Other:\n    column:\n        text "y"\n')
            proc = run_onx(["check", "m.onx"], cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("showing 49 of 61 diagnostics",
                          proc.stderr)
            self.assertIn("check failed: 49 error(s), "
                          "1 warning(s)", proc.stderr)

    def test_quoted_long_text_capped_everywhere(self):
        # Quoted text with spaces/commas is capped in the
        # message, data.detail, data.name and
        # data.contract alike, with length + 16-hex hash
        # declared.  Before: JSON 76328 bytes (24999-char
        # test name) / 751332 (249999); after: under 4KB.
        word = " ".join(["word"] * 5000)
        self.assertEqual(len(word), 24999)
        cases = [
            ("duplicate test name",
             f'test "{word}":\n    assert True\n'
             f'test "{word}":\n    assert True\n',
             "ONX-E2002", "name"),
            ("duplicate match case",
             f'def main() -> None:\n    x = "{word}"\n'
             f'    match x:\n        case "{word}":\n'
             f'            print(1)\n        case "{word}":\n'
             '            print(2)\n        case _:\n'
             '            print(3)\n',
             "ONX-E4003", "name"),
            ("duplicate dict key",
             f'def main() -> None:\n'
             f'    d = {{"{word}": 1, "{word}": 2}}\n'
             '    print(d)\n',
             "ONX-E1008", None),
            ("contract long string",
             f'def f() -> str:\n'
             f'    ensures result == "{word}"\n'
             '    return "x"\ndef main() -> None:\n'
             '    print(f())\n',
             "ONX-W8002", "contract"),
        ]
        for label, source, code, data_key in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    print(f"{label}: "
                          f"{len(proc.stdout.encode())} bytes")
                    self.assertLess(
                        len(proc.stdout.encode("utf-8")), 4000)
                    self.assertLess(
                        len(proc.stderr.encode("utf-8")), 4000)
                    self.assertEqual(len(doc["diagnostics"]), 1)
                    diag = doc["diagnostics"][0]
                    self.assertEqual(diag["code"], code)
                    self.assertLess(len(diag["message"]["en"]), 300)
                    self.assertLess(
                        len(diag["data"]["detail"]), 300)
                    self.assertRegex(
                        diag["message"]["en"],
                        r"\(24999 chars #[0-9a-f]{16}\)")
                    if data_key is not None:
                        self.assertLess(
                            len(diag["data"][data_key]), 150)
                        self.assertRegex(
                            diag["data"][data_key],
                            r"\(24999 chars #[0-9a-f]{16}\)")
        # Ten times longer is the same size, not ten times.
        big = " ".join(["word"] * 50000)
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx",
                  f'test "{big}":\n    assert True\n'
                  f'test "{big}":\n    assert True\n')
            proc, doc = check_json("m.onx", cwd=tmp)
            print(f"duplicate test name 249999: "
                  f"{len(proc.stdout.encode())} bytes")
            self.assertLess(len(proc.stdout.encode("utf-8")), 4000)
            diag = doc["diagnostics"][0]
            self.assertIn("(249999 chars #", diag["data"]["name"])
            self.assertLess(len(diag["data"]["name"]), 150)

    def test_generated_lists_capped_with_declared_total(self):
        # Message/detail/stderr lists and data.missing are
        # capped with the total declared.  Before: enum
        # JSON 808314 bytes, struct 299383, module 27291+;
        # after: each under 6KB, message under 400 chars.
        variants = "\n".join(f"    V{i}" for i in range(20000))
        fields = "\n".join(f"    f{i}: int" for i in range(20000))
        cases = [
            ("enum missing cases",
             {"m.onx": f"enum E:\n{variants}\n"
                       "def main() -> None:\n    x = E.V0\n"
                       "    match x:\n        case E.V0:\n"
                       "            print(1)\n"},
             "ONX-E4002", "19999 items total"),
            ("struct missing fields",
             {"m.onx": f"struct S:\n{fields}\n"
                       "def main() -> None:\n    s = S(f0=1)\n"
                       "    print(s.f0)\n"},
             "ONX-E1004", "19999 items total"),
            ("struct fields list",
             {"m.onx": f"struct S:\n{fields}\n"
                       "def main() -> None:\n"
                       "    s = S("
                       + ", ".join(f"f{i}={i}"
                                   for i in range(20000))
                       + ")\n    print(s.nope)\n"},
             "ONX-E2001", "20000 items total"),
            ("enum variants list",
             {"m.onx": f"enum E:\n{variants}\n"
                       "def main() -> None:\n    x = E.nope\n"
                       "    print(x)\n"},
             "ONX-E2001", "20000 items total"),
            ("module defines",
             {"m.onx": "import helper\n"
                       "def main() -> None:\n"
                       "    print(helper.nope)\n",
              "helper.onx": "\n".join(
                  f"def fn{i}() -> int:\n    return {i}"
                  for i in range(2000)) + "\n"},
             "ONX-E5003", "2000 items total"),
        ]
        for label, files, code, marker in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    for name, source in files.items():
                        write(tmp, name, source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    print(f"{label}: "
                          f"{len(proc.stdout.encode())} bytes")
                    self.assertEqual(proc.returncode, 1,
                                     proc.stderr)
                    self.assertLess(
                        len(proc.stdout.encode("utf-8")), 6000)
                    self.assertLess(
                        len(proc.stderr.encode("utf-8")), 6000)
                    diag = next(
                        d for d in doc["diagnostics"]
                        if d["code"] == code)
                    self.assertLess(len(diag["message"]["en"]), 400)
                    self.assertLess(
                        len(diag["data"]["detail"]), 400)
                    self.assertIn(marker, diag["message"]["en"])
                    self.assertIn("more)", diag["message"]["en"])
                    if code == "ONX-E4002":
                        # data.missing: shown items plus a
                        # declared-total marker element, not
                        # 19999 entries.
                        missing = diag["data"]["missing"]
                        self.assertLessEqual(
                            len(missing),
                            diagnostics.LONG_LIST_SHOWN_ITEMS + 1)
                        self.assertIn("19999 items total",
                                      missing[-1])

    def test_read_only_parameter_machine_fix_past_display_cap(self):
        # 256 was machine_applicable, 257 manual with no
        # edits; the fix now uses the exact name through
        # an internal channel, so 257 and 5000 stay
        # machine_applicable (verified by recompilation
        # in the envelope) while data.name stays capped.
        for length in (257, 5000):
            with self.subTest(length=length):
                name = "p" + "a" * (length - 1)
                source = (f"def f({name}: list[int]) -> None:\n"
                          f"    {name}.append(1)\n"
                          "def main() -> None:\n"
                          "    xs = [1]\n    f(xs)\n")
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1,
                                     proc.stderr)
                    self.assertEqual(len(doc["diagnostics"]), 1)
                    diag = doc["diagnostics"][0]
                    self.assertEqual(diag["code"], "ONX-E1007")
                    self.assertLess(len(diag["data"]["name"]), 150)
                    self.assertIn(f"({length} chars #",
                                  diag["data"]["name"])
                    self.assertEqual(diag["fix"]["kind"],
                                     "machine_applicable")
                    self.assertEqual(len(diag["fix"]["edits"]), 1)
                    edit = diag["fix"]["edits"][0]
                    self.assertEqual(edit["replacement"], "mut ")
                    self.assertEqual(
                        edit["span"]["start"]["line"], 1)
                    self.assertEqual(
                        edit["span"]["start"]["column"], 7)

    def test_cap_hash_is_16_hex_practical_distinction(self):
        # 16 hex digits (64 bits), documented in
        # diagnostics.py as practical distinction, not a
        # mathematical guarantee; names sharing the shown
        # prefix and length stay distinct through it.
        import re as _re
        self.assertEqual(diagnostics.LONG_NAME_HASH_HEX, 16)
        first = diagnostics.cap_long_names("a" * 300)
        self.assertRegex(first, r"\(300 chars #[0-9a-f]{16}\)$")
        second = diagnostics.cap_long_names("a" * 299 + "b")
        self.assertNotEqual(first, second)
        # Quoted form carries the same marker as data.
        word = " ".join(["word"] * 100)
        diag = diagnostics.make_diagnostic(
            f'duplicate test name "{word}"')
        marker = _re.search(r"\(\d+ chars #[0-9a-f]{16}\)",
                            diag.message_en)
        self.assertIsNotNone(marker)
        self.assertIn(marker.group(0), diag.data["name"])


class Review51SummaryHardeningTest(unittest.TestCase):
    """Defensive hardening of the summary semantics.

    States no CLI path is known to build, pinned so a
    future entry source cannot reopen them silently:
    (1) a sink/envelope carrying ONX-W8003 without a
    summary_total used to emit W8003 beside a summary
    with no truncated/total at all; (2) the cycle
    at_least flag was read from unique_errors after
    dedup, so a marked cycle copy deduped away in favour
    of an unmarked copy lost the lower-bound declaration
    (directory coverage happened to rescue the strongest
    CLI example).  The known CLI results are unchanged:
    51 errors, 60 warnings, the 40/40 mix, at_least
    1001 and the 50w/60w guard cases are pinned by
    MultiErrorTest, Review51BreaksTest,
    Review51AtLeastAndLongNameTest and test_packages.

    A reachable break of the same family: the bound flag
    was only read inside the over-cap branch, so a bound
    hit whose unique total deduped to 50 or below (six
    hardlink names of one dense cyclic module: six cycle
    errors) declared nothing in text, JSON or directory
    check, while LSP declared W8003 dropped 0/at_least
    on the same project.  The bound now declares at any
    unique total, and the manufactured corrupt/
    contradictory declaration states around it (totals
    contradicting a severity, negative/corrupt values,
    corrupt shown/dropped/data, repeated W8003, guard
    eviction order) are pinned with it.
    """

    def _warnings_plus_truncation(self, shown=49, total=60):
        diags = [
            diagnostics.make_diagnostic(
                f"unproven contract {i}",
                code="ONX-W8002", file="m.onx",
                line=i + 1, col=1)
            for i in range(shown)]
        diags.append(onyx_module._make_truncation_diagnostic(
            shown, total, False))
        return diags

    def test_guard_sink_without_summary_total(self):
        # Manufactured sink: 49 warnings + W8003 (49 of
        # 60), no summary_total.  The guard error must
        # leave a capped envelope whose summary carries
        # truncated/total; the dropped severities are
        # unknowable, so the totals are the shown real
        # severities plus the guard error, declared
        # at_least, while W8003's own count stays exact
        # (49 of 61) with no invented bound claim.
        diags = self._warnings_plus_truncation()
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {"diagnostics": diags}
        try:
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed", code="ONX-E7402",
                    file="m.onx"))
            sink = onyx_module._diag_sink
            self.assertEqual(
                sink["summary_total"],
                {"errors": 1, "warnings": 49, "notes": 0,
                 "at_least": True})
            doc = diagnostics.envelope(
                "check", "test", sink["diagnostics"],
                ok=False,
                summary_total=sink.get("summary_total"))
            # A repeated guard failure folds the same way:
            # one more error in the lower-bound total, the
            # cap and the W8003 count move with it.
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed again", code="ONX-E7402",
                    file="m.onx"))
            doc2 = diagnostics.envelope(
                "check", "test", sink["diagnostics"],
                ok=False,
                summary_total=sink.get("summary_total"))
        finally:
            onyx_module._diag_sink = saved
        self.assertEqual(len(doc["diagnostics"]), 50)
        self.assertEqual(
            doc["summary"],
            {"errors": 1, "warnings": 49, "notes": 0,
             "truncated": True, "at_least": True,
             "total": {"errors": 1, "warnings": 49,
                       "notes": 0}})
        truncation = doc["diagnostics"][-1]
        self.assertEqual(truncation["code"], "ONX-W8003")
        self.assertEqual(truncation["data"],
                         {"shown": 49, "dropped": 12})
        self.assertIn("49 of 61 diagnostics",
                      truncation["message"]["en"])
        self.assertEqual(len(doc2["diagnostics"]), 50)
        self.assertEqual(
            doc2["summary"]["total"],
            {"errors": 2, "warnings": 49, "notes": 0})
        self.assertTrue(doc2["summary"]["at_least"])
        self.assertEqual(doc2["diagnostics"][-1]["data"],
                         {"shown": 49, "dropped": 13})

    def test_envelope_w8003_without_summary_total(self):
        # The envelope itself is the last line: W8003 in,
        # truncated/total out, even with no summary_total
        # from the caller.  Totals are shown-severity
        # lower bounds when anything was dropped, exact
        # only when W8003 declares nothing dropped.
        doc = diagnostics.envelope(
            "check", "test",
            self._warnings_plus_truncation(), ok=False)
        self.assertEqual(
            doc["summary"],
            {"errors": 0, "warnings": 50, "notes": 0,
             "truncated": True, "at_least": True,
             "total": {"errors": 0, "warnings": 49,
                       "notes": 0}})
        exact = diagnostics.envelope(
            "check", "test",
            self._warnings_plus_truncation(shown=49, total=49),
            ok=False)
        self.assertEqual(
            exact["summary"],
            {"errors": 0, "warnings": 50, "notes": 0,
             "truncated": True, "at_least": False,
             "total": {"errors": 0, "warnings": 49,
                       "notes": 0}})
        # A supplied total beside an at_least W8003 never
        # reads as exact, and the caller's dict is not
        # edited to say so.
        diags = self._warnings_plus_truncation()
        diags[-1] = onyx_module._make_truncation_diagnostic(
            49, 60, True)
        supplied = {"errors": 0, "warnings": 60, "notes": 0,
                    "at_least": False}
        doc = diagnostics.envelope(
            "check", "test", diags, ok=False,
            summary_total=supplied)
        self.assertTrue(doc["summary"]["at_least"])
        self.assertEqual(
            doc["summary"]["total"],
            {"errors": 0, "warnings": 60, "notes": 0})
        self.assertFalse(supplied["at_least"])

    def _check_with_errors(self, errors):
        result = {"path": "m.onx", "errors": errors,
                  "contracts": [], "reached": set(),
                  "verifier_ran": True,
                  "collect_truncated": False,
                  "snapshot": None}
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {
            "diagnostics": [], "contracts": None,
            "path": "m.onx"}
        try:
            with mock.patch.object(
                    onyx_module, "_check_one_entry",
                    return_value=result), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = onyx_module.cmd_check("m.onx")
            return rc, onyx_module._diag_sink
        finally:
            onyx_module._diag_sink = saved

    def test_cycle_at_least_survives_dedup(self):
        # Manufactured entry result: one cycle reached
        # twice (same dedup cause), only one copy marked
        # enumeration-truncated, plus 55 plain errors so
        # the cap truncates.  Whichever copy dedup keeps,
        # the bound was hit and the total is a lower
        # bound; with no marked copy it stays exact.
        def cycle(line, marked):
            error = onyx_module.OnyxError(
                "import cycle detected: a.onx -> b.onx "
                "-> a.onx",
                code="ONX-E5002", file="m.onx",
                line=line, col=1)
            error._check_cycle_cause = (("a.onx", "b.onx"),)
            if marked:
                error._check_cycle_enumeration_truncated = \
                    True
            return error

        def plain(count=55):
            return [
                onyx_module.OnyxError(
                    f"plain error {i}", code="ONX-E1001",
                    file="m.onx", line=10 + i, col=1)
                for i in range(count)]

        for label, copies, at_least in (
                ("unmarked kept, marked deduped",
                 [cycle(1, False), cycle(2, True)], True),
                ("marked kept, unmarked deduped",
                 [cycle(1, True), cycle(2, False)], True),
                ("no marked copy",
                 [cycle(1, False), cycle(2, False)], False)):
            with self.subTest(label=label):
                rc, sink = self._check_with_errors(
                    copies + plain())
                self.assertEqual(rc, 1)
                self.assertEqual(len(sink["diagnostics"]), 50)
                self.assertEqual(
                    sink["summary_total"],
                    {"errors": 56, "warnings": 0, "notes": 0,
                     "at_least": at_least})
                truncation = sink["diagnostics"][-1]
                self.assertEqual(truncation.code, "ONX-W8003")
                self.assertEqual(
                    bool(truncation.data.get("at_least")),
                    at_least)
                if at_least:
                    self.assertIn("at least 56 diagnostics",
                                  truncation.message_en)
                else:
                    self.assertIn("49 of 56 diagnostics",
                                  truncation.message_en)

    # -- at_least at or below the cap -------------------

    def _manufactured_cycle(self, line, marked):
        error = onyx_module.OnyxError(
            "import cycle detected: a.onx -> b.onx "
            "-> a.onx",
            code="ONX-E5002", file="m.onx",
            line=line, col=1)
        error._check_cycle_cause = (("a.onx", "b.onx"),)
        if marked:
            error._check_cycle_enumeration_truncated = True
        return error

    def _plain_errors(self, count, start=10):
        return [
            onyx_module.OnyxError(
                f"plain error {i}", code="ONX-E1001",
                file="m.onx", line=start + i, col=1)
            for i in range(count)]

    def _check_manufactured(self, errors,
                            collect_truncated=False,
                            deny_warnings=False):
        result = {"path": "m.onx", "errors": errors,
                  "contracts": [], "reached": set(),
                  "verifier_ran": True,
                  "collect_truncated": collect_truncated,
                  "snapshot": None}
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {
            "diagnostics": [], "contracts": None,
            "path": "m.onx"}
        err = io.StringIO()
        try:
            with mock.patch.object(
                    onyx_module, "_check_one_entry",
                    return_value=result), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                rc = onyx_module.cmd_check(
                    "m.onx", deny_warnings=deny_warnings)
            return rc, onyx_module._diag_sink, err.getvalue()
        finally:
            onyx_module._diag_sink = saved

    def _assert_notice(self, diag, shown, dropped,
                       at_least=True):
        self.assertEqual(diag.code, "ONX-W8003")
        self.assertEqual(diag.data["shown"], shown)
        self.assertEqual(diag.data["dropped"], dropped)
        if at_least:
            self.assertIs(diag.data.get("at_least"), True)
        else:
            self.assertNotIn("at_least", diag.data)

    def _sink_notice(self, sink):
        notices = [d for d in sink["diagnostics"]
                   if d.code == "ONX-W8003"]
        self.assertEqual(len(notices), 1)
        return notices[0]

    def test_hardlink_dense_cycles_declare_at_least(self):
        # The reachable break, real files: six hardlink
        # names of one module importing all six names.
        # Cycle enumeration hits its 200 bound (every
        # cycle error is marked), dedup shrinks the unique
        # total to six -- and check used to present those
        # six as the whole list in JSON, text and
        # directory mode, while LSP declared W8003
        # dropped 0 / at_least on the same project.
        with tempfile.TemporaryDirectory() as tmp:
            content = "".join(
                f"import m{i}\n" for i in range(6))
            first = os.path.join(tmp, "m0.onx")
            with open(first, "w", encoding="utf-8") as f:
                f.write(content)
            try:
                for i in range(1, 6):
                    os.link(first, os.path.join(
                        tmp, f"m{i}.onx"))
            except OSError as exc:
                self.skipTest(
                    f"hardlinks unavailable here: {exc}")
            if len({onyx_module._file_identity(
                    os.path.join(tmp, f"m{i}.onx"))
                    for i in range(6)}) != 1:
                self.skipTest(
                    "hardlink identity not shared on this "
                    "filesystem; manufactured cases cover it")
            main = os.path.join(tmp, "main.onx")
            with open(main, "w", encoding="utf-8") as f:
                f.write("import m0\n")
            for label, target in (("file", main),
                                  ("directory", tmp)):
                with self.subTest(label=label):
                    proc, doc = check_json(target)
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(
                        [d["code"]
                         for d in doc["diagnostics"]],
                        ["ONX-E5002"] * 6 + ["ONX-W8003"])
                    self.assertEqual(
                        doc["summary"],
                        {"errors": 6, "warnings": 1,
                         "notes": 0, "truncated": True,
                         "at_least": True,
                         "total": {"errors": 6,
                                   "warnings": 0,
                                   "notes": 0}})
                    truncation = doc["diagnostics"][-1]
                    self.assertEqual(
                        truncation["data"]["shown"], 6)
                    self.assertEqual(
                        truncation["data"]["dropped"], 0)
                    self.assertIs(
                        truncation["data"]["at_least"], True)
                    self.assertIn(
                        "may be truncated",
                        truncation["message"]["en"])
                    self.assertIn(
                        "more may exist",
                        truncation["message"]["en"])
            proc = run_onx(["check", main])
            self.assertEqual(proc.returncode, 1)
            self.assertIn(
                "warning: diagnostic list may be "
                "truncated: showing 6 diagnostics",
                proc.stderr)
            self.assertIn(
                "check failed: 6 error(s), 1 warning(s)",
                proc.stderr)

    def test_at_least_at_and_below_cap_manufactured(self):
        # Unique totals 50 / 10 / 1 with the enumeration
        # bound hit: at exactly the cap the notice takes
        # a shown slot (49 + W8003, at least 1 dropped,
        # as in LSP); below it every real diagnostic
        # stays shown beside the notice (dropped 0).
        for total, shown, dropped in (
                (50, 49, 1), (10, 10, 0), (1, 1, 0)):
            with self.subTest(total=total):
                rc, sink, err = self._check_manufactured(
                    [self._manufactured_cycle(1, True)]
                    + self._plain_errors(total - 1))
                self.assertEqual(rc, 1)
                self.assertEqual(
                    len(sink["diagnostics"]), shown + 1)
                self.assertEqual(
                    sink["summary_total"],
                    {"errors": total, "warnings": 0,
                     "notes": 0, "at_least": True})
                self._assert_notice(
                    sink["diagnostics"][-1], shown, dropped)
                doc = diagnostics.envelope(
                    "check", "test", sink["diagnostics"],
                    ok=False,
                    summary_total=sink["summary_total"])
                self.assertEqual(
                    doc["summary"],
                    {"errors": shown, "warnings": 1,
                     "notes": 0, "truncated": True,
                     "at_least": True,
                     "total": {"errors": total,
                               "warnings": 0, "notes": 0}})
                if dropped:
                    self.assertIn("at least 50 diagnostics",
                                  err)
                    self.assertIn(
                        "check failed: 49 error(s), "
                        "1 warning(s)", err)
                else:
                    self.assertIn("may be truncated", err)
                    self.assertIn(
                        f"check failed: {total} error(s), "
                        "1 warning(s)", err)
        # The marked copy deduped away or kept: at a
        # below-cap unique total either way the bound
        # declares (the flag is read before dedup).
        for label, copies in (
                ("marked deduped",
                 [self._manufactured_cycle(1, False),
                  self._manufactured_cycle(2, True)]),
                ("marked kept",
                 [self._manufactured_cycle(1, True),
                  self._manufactured_cycle(2, False)])):
            with self.subTest(label=label):
                rc, sink, _err = self._check_manufactured(
                    copies + self._plain_errors(9))
                self.assertEqual(rc, 1)
                self.assertEqual(len(sink["diagnostics"]), 11)
                self._assert_notice(
                    sink["diagnostics"][-1], 10, 0)
                self.assertTrue(
                    sink["summary_total"]["at_least"])
        # The collection bound declares the same way, and
        # the notice alone never moves the verdict: no
        # real diagnostic, bound hit, still rc 0 even
        # under --deny-warnings (the notice is not a
        # counted warning for the verdict).
        rc, sink, err = self._check_manufactured(
            self._plain_errors(10), collect_truncated=True)
        self.assertEqual(rc, 1)
        self._assert_notice(sink["diagnostics"][-1], 10, 0)
        rc, sink, err = self._check_manufactured(
            [], collect_truncated=True, deny_warnings=True)
        self.assertEqual(rc, 0)
        self.assertEqual(
            [d.code for d in sink["diagnostics"]],
            ["ONX-W8003"])
        self._assert_notice(sink["diagnostics"][-1], 0, 0)
        self.assertEqual(
            sink["summary_total"],
            {"errors": 0, "warnings": 0, "notes": 0,
             "at_least": True})
        self.assertIn("may be truncated", err)

    def test_no_bound_no_extra_fields_control(self):
        # Control: no bound hit at a below-cap or
        # exactly-cap total -- no W8003, no summary_total,
        # no truncated/at_least/total in the envelope.
        for total in (10, 50):
            with self.subTest(total=total):
                rc, sink, err = self._check_manufactured(
                    [self._manufactured_cycle(1, False)]
                    + self._plain_errors(total - 1))
                self.assertEqual(rc, 1)
                self.assertEqual(
                    len(sink["diagnostics"]), total)
                self.assertNotIn(
                    "ONX-W8003",
                    [d.code for d in sink["diagnostics"]])
                self.assertIsNone(sink["summary_total"])
                doc = diagnostics.envelope(
                    "check", "test", sink["diagnostics"],
                    ok=False,
                    summary_total=sink["summary_total"])
                self.assertEqual(
                    doc["summary"],
                    {"errors": total, "warnings": 0,
                     "notes": 0})
                self.assertNotIn("truncated", err)

    def test_at_least_from_orphan_entry_survives_dedup(self):
        # Directory check: the marked cycle copy arrives
        # from an orphan entry (checked because main does
        # not reach it) and dedups against main's unmarked
        # copy -- or the marked copy is main's own and the
        # orphan's unmarked copy dedups away.  Either way
        # the below-cap unique total declares the bound.
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("main.onx", "orphan.onx"):
                with open(os.path.join(tmp, name), "w",
                          encoding="utf-8") as f:
                    f.write("print(1)\n")
            for label, main_marked in (
                    ("orphan marked", False),
                    ("main marked", True)):
                with self.subTest(label=label):
                    def fake_entry(path, fast,
                                   package_modules=None):
                        base = os.path.basename(path)
                        if base == "main.onx":
                            errors = [
                                self._manufactured_cycle(
                                    1, main_marked)] \
                                + self._plain_errors(9)
                        else:
                            errors = [
                                self._manufactured_cycle(
                                    2, not main_marked)]
                        return {
                            "path": path, "errors": errors,
                            "contracts": [],
                            "reached": {
                                onyx_module._file_identity(
                                    path)},
                            "verifier_ran": True,
                            "collect_truncated": False,
                            "snapshot": None}
                    saved = onyx_module._diag_sink
                    onyx_module._diag_sink = {
                        "diagnostics": [], "contracts": None,
                        "path": tmp}
                    try:
                        with mock.patch.object(
                                onyx_module,
                                "_check_one_entry",
                                side_effect=fake_entry), \
                                contextlib.redirect_stdout(
                                    io.StringIO()), \
                                contextlib.redirect_stderr(
                                    io.StringIO()):
                            rc = onyx_module.cmd_check(tmp)
                        sink = onyx_module._diag_sink
                    finally:
                        onyx_module._diag_sink = saved
                    self.assertEqual(rc, 1)
                    self.assertEqual(
                        len(sink["diagnostics"]), 11)
                    self._assert_notice(
                        sink["diagnostics"][-1], 10, 0)
                    self.assertEqual(
                        sink["summary_total"],
                        {"errors": 10, "warnings": 0,
                         "notes": 0, "at_least": True})

    # -- corrupt / contradictory manufactured states ----

    def _real_diags(self, errors=0, warnings=0):
        diags = [
            diagnostics.make_diagnostic(
                f"error {i}", code="ONX-E1001",
                file="m.onx", line=i + 1, col=1)
            for i in range(errors)]
        diags += [
            diagnostics.make_diagnostic(
                f"warning {i}", code="ONX-W8002",
                file="m.onx", line=100 + i, col=1)
            for i in range(warnings)]
        return diags

    def test_envelope_corrupt_total_never_exact(self):
        # A supplied total contradicting a shown severity,
        # carrying negative/non-integer/missing values, or
        # not a dict at all; corrupt shown/dropped/data on
        # W8003.  None leaves exact, none raises raw: the
        # summary is at_least with shown lower bounds
        # where the supplied value was impossible, and the
        # notice carries the reconciled declaration.
        def truncation(shown, total, at_least=False):
            return onyx_module._make_truncation_diagnostic(
                shown, total, at_least)

        cases = []
        cases.append((
            "per-severity contradiction",
            self._real_diags(errors=49)
            + [truncation(49, 60)],
            {"errors": 0, "warnings": 60, "notes": 0,
             "at_least": False},
            {"errors": 49, "warnings": 60, "notes": 0},
            {"shown": 49, "dropped": 11}))
        cases.append((
            "negative value",
            self._real_diags(warnings=49)
            + [truncation(49, 60)],
            {"errors": -1, "warnings": 61, "notes": 0,
             "at_least": False},
            {"errors": 0, "warnings": 61, "notes": 0},
            {"shown": 49, "dropped": 11}))
        cases.append((
            "sum above W8003 total",
            self._real_diags(warnings=49)
            + [truncation(49, 60)],
            {"errors": 0, "warnings": 100, "notes": 0,
             "at_least": False},
            {"errors": 0, "warnings": 100, "notes": 0},
            {"shown": 49, "dropped": 11}))
        bad_shown = truncation(49, 49)
        bad_shown.data["shown"] = "x"
        cases.append((
            "corrupt shown",
            self._real_diags(warnings=49) + [bad_shown],
            {"errors": 0, "warnings": 49, "notes": 0,
             "at_least": False},
            {"errors": 0, "warnings": 49, "notes": 0},
            {"shown": 49, "dropped": 0, "at_least": True}))
        bad_dropped = truncation(49, 60)
        bad_dropped.data["dropped"] = -5
        cases.append((
            "negative dropped",
            self._real_diags(warnings=49) + [bad_dropped],
            {"errors": 0, "warnings": 49, "notes": 0,
             "at_least": False},
            {"errors": 0, "warnings": 49, "notes": 0},
            {"shown": 49, "dropped": 0, "at_least": True}))
        bad_data = truncation(1, 2)
        bad_data.data = "junk"
        cases.append((
            "corrupt W8003 data",
            self._real_diags(warnings=1) + [bad_data],
            None,
            {"errors": 0, "warnings": 1, "notes": 0},
            {"shown": 1, "dropped": 0, "at_least": True}))
        cases.append((
            "summary_total not a dict",
            self._real_diags(warnings=1),
            "junk",
            {"errors": 0, "warnings": 1, "notes": 0},
            None))
        cases.append((
            "summary_total corrupt values",
            self._real_diags(warnings=1),
            {"errors": "1", "warnings": True},
            {"errors": 0, "warnings": 1, "notes": 0},
            None))
        cases.append((
            "no W8003, contradicting total",
            self._real_diags(errors=3),
            {"errors": 0, "warnings": 3, "notes": 0,
             "at_least": False},
            {"errors": 3, "warnings": 3, "notes": 0},
            None))
        for label, diags, supplied, total, data in cases:
            with self.subTest(label=label):
                supplied_copy = (
                    dict(supplied)
                    if isinstance(supplied, dict)
                    else supplied)
                doc = diagnostics.envelope(
                    "check", "test", diags, ok=False,
                    summary_total=supplied)
                self.assertTrue(doc["summary"]["truncated"])
                self.assertTrue(doc["summary"]["at_least"])
                self.assertEqual(doc["summary"]["total"],
                                 total)
                if data is not None:
                    notices = [
                        d for d in doc["diagnostics"]
                        if d["code"] == "ONX-W8003"]
                    self.assertEqual(len(notices), 1)
                    for key, value in data.items():
                        self.assertEqual(
                            notices[0]["data"][key], value)
                # The caller's total is never edited.
                self.assertEqual(supplied, supplied_copy)
        # Corrupt data on an ordinary diagnostic degrades
        # to no data instead of a raw exception.
        diag = self._real_diags(warnings=1)[0]
        diag.data = "junk"
        doc = diagnostics.envelope(
            "check", "test", [diag], ok=True)
        self.assertEqual(doc["diagnostics"][0]["data"], {})
        self.assertEqual(
            doc["summary"],
            {"errors": 0, "warnings": 1, "notes": 0})

    def test_multiple_w8003_collapse_to_one(self):
        # Envelope: disagreeing notices collapse to the
        # one reconciled lower-bound declaration;
        # identical duplicates collapse to their one
        # exact declaration beside a consistent total.
        diags = self._real_diags(warnings=48) + [
            onyx_module._make_truncation_diagnostic(
                48, 50, False),
            onyx_module._make_truncation_diagnostic(
                48, 99, True)]
        doc = diagnostics.envelope(
            "check", "test", diags, ok=False)
        notices = [d for d in doc["diagnostics"]
                   if d["code"] == "ONX-W8003"]
        self.assertEqual(len(doc["diagnostics"]), 49)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["data"]["shown"], 48)
        self.assertEqual(notices[0]["data"]["dropped"], 51)
        self.assertIs(notices[0]["data"]["at_least"], True)
        self.assertEqual(
            doc["summary"],
            {"errors": 0, "warnings": 49, "notes": 0,
             "truncated": True, "at_least": True,
             "total": {"errors": 0, "warnings": 48,
                       "notes": 0}})
        diags = self._real_diags(warnings=48) + [
            onyx_module._make_truncation_diagnostic(
                48, 60, False),
            onyx_module._make_truncation_diagnostic(
                48, 60, False)]
        doc = diagnostics.envelope(
            "check", "test", diags, ok=False,
            summary_total={"errors": 0, "warnings": 60,
                           "notes": 0, "at_least": False})
        notices = [d for d in doc["diagnostics"]
                   if d["code"] == "ONX-W8003"]
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["data"]["dropped"], 12)
        self.assertNotIn("at_least", notices[0]["data"])
        self.assertFalse(doc["summary"]["at_least"])
        self.assertEqual(doc["summary"]["warnings"], 49)
        # Guard: the same collapse in the sink, the guard
        # error folded into the reconciled total.
        for label, notices_in, dropped, at_least in (
                ("disagreeing",
                 [onyx_module._make_truncation_diagnostic(
                      48, 60, False),
                  onyx_module._make_truncation_diagnostic(
                      48, 99, True)], 51, True),
                ("identical",
                 [onyx_module._make_truncation_diagnostic(
                      48, 60, False),
                  onyx_module._make_truncation_diagnostic(
                      48, 60, False)], 12, False)):
            with self.subTest(label=label):
                sink_diags = self._real_diags(warnings=48) \
                    + notices_in
                saved = onyx_module._diag_sink
                onyx_module._diag_sink = {
                    "diagnostics": sink_diags}
                try:
                    onyx_module._record_check_guard_diagnostic(
                        diagnostics.make_diagnostic(
                            "guard failed",
                            code="ONX-E7402", file="m.onx"))
                    sink = onyx_module._diag_sink
                finally:
                    onyx_module._diag_sink = saved
                notices = [
                    d for d in sink["diagnostics"]
                    if d.code == "ONX-W8003"]
                self.assertEqual(len(sink["diagnostics"]), 50)
                self.assertEqual(len(notices), 1)
                self.assertEqual(
                    notices[0].data["shown"], 49)
                self.assertEqual(
                    notices[0].data["dropped"], dropped)
                self.assertEqual(
                    bool(notices[0].data.get("at_least")),
                    at_least)
                self.assertTrue(
                    sink["summary_total"]["at_least"])

    def test_guard_corrupt_declaration_not_exact(self):
        # The guard rewrites W8003 as it folds its error
        # in; from a corrupt shown/dropped/data it must
        # not invent an exact count -- the rewritten
        # notice is a declared lower bound.
        for label, mutate in (
                ("corrupt dropped",
                 lambda d: d.data.update(dropped="x")),
                ("negative dropped",
                 lambda d: d.data.update(dropped=-5)),
                ("corrupt shown",
                 lambda d: d.data.update(shown="x")),
                ("corrupt data",
                 lambda d: setattr(d, "data", "junk"))):
            with self.subTest(label=label):
                notice = \
                    onyx_module._make_truncation_diagnostic(
                        49, 60, False)
                mutate(notice)
                saved = onyx_module._diag_sink
                onyx_module._diag_sink = {
                    "diagnostics":
                        self._real_diags(warnings=49)
                        + [notice]}
                try:
                    onyx_module._record_check_guard_diagnostic(
                        diagnostics.make_diagnostic(
                            "guard failed",
                            code="ONX-E7402", file="m.onx"))
                    sink = onyx_module._diag_sink
                finally:
                    onyx_module._diag_sink = saved
                self.assertEqual(len(sink["diagnostics"]), 50)
                rewritten = self._sink_notice(sink)
                self.assertIs(
                    rewritten.data.get("at_least"), True)
                self.assertIn("at least",
                              rewritten.message_en)
                self.assertTrue(
                    sink["summary_total"]["at_least"])
        # A corrupt summary_total in the sink neither
        # crashes the guard nor leaves exact totals;
        # W8003 keeps its own exact count.
        for label, supplied in (
                ("not a dict", "junk"),
                ("corrupt value",
                 {"errors": "x", "warnings": 60,
                  "notes": 0, "at_least": False}),
                ("missing keys", {"warnings": 60}),
                ("contradicting severity",
                 {"errors": 0, "warnings": 60, "notes": 0,
                  "at_least": False})):
            with self.subTest(label=label):
                diags = self._real_diags(warnings=49) + [
                    onyx_module._make_truncation_diagnostic(
                        49, 60, False)]
                if label == "contradicting severity":
                    # 49 errors shown, yet the supplied
                    # total claims 0 errors / 60 warnings.
                    diags = self._real_diags(errors=49) + [
                        onyx_module
                        ._make_truncation_diagnostic(
                            49, 60, False)]
                saved = onyx_module._diag_sink
                onyx_module._diag_sink = {
                    "diagnostics": diags,
                    "summary_total": supplied}
                try:
                    onyx_module._record_check_guard_diagnostic(
                        diagnostics.make_diagnostic(
                            "guard failed",
                            code="ONX-E7402", file="m.onx"))
                    sink = onyx_module._diag_sink
                finally:
                    onyx_module._diag_sink = saved
                self.assertEqual(len(sink["diagnostics"]), 50)
                self.assertTrue(
                    sink["summary_total"]["at_least"])
                self._assert_notice(
                    self._sink_notice(sink), 49, 12,
                    at_least=False)

    def test_guard_eviction_keeps_errors_first(self):
        # Mixed sink at the cap: the guard error evicts a
        # warning (then a note before a warning), never an
        # error while a lower severity is shown -- the
        # mirror of the cap selection.
        diags = self._real_diags(errors=25, warnings=24) + [
            onyx_module._make_truncation_diagnostic(
                49, 60, False)]
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {
            "diagnostics": diags,
            "summary_total": {"errors": 25, "warnings": 35,
                              "notes": 0,
                              "at_least": False}}
        try:
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed", code="ONX-E7402",
                    file="m.onx"))
            sink = onyx_module._diag_sink
        finally:
            onyx_module._diag_sink = saved
        self.assertEqual(len(sink["diagnostics"]), 50)
        self.assertEqual(
            sum(1 for d in sink["diagnostics"]
                if d.severity == "error"), 26)
        self.assertEqual(
            sum(1 for d in sink["diagnostics"]
                if d.code == "ONX-W8002"), 23)
        self.assertEqual(
            sink["summary_total"],
            {"errors": 26, "warnings": 35, "notes": 0,
             "at_least": False})
        self._assert_notice(
            self._sink_notice(sink), 49, 12, at_least=False)
        # A note gives way before a warning.
        note = diagnostics.make_diagnostic(
            "a note", code="ONX-W8002", file="m.onx",
            line=999, col=1)
        note.severity = "note"
        diags = self._real_diags(errors=24, warnings=24) \
            + [note,
               onyx_module._make_truncation_diagnostic(
                   49, 60, False)]
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {
            "diagnostics": diags,
            "summary_total": {"errors": 24, "warnings": 24,
                              "notes": 12,
                              "at_least": False}}
        try:
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed", code="ONX-E7402",
                    file="m.onx"))
            sink = onyx_module._diag_sink
        finally:
            onyx_module._diag_sink = saved
        self.assertNotIn(note, sink["diagnostics"])
        self.assertEqual(
            sum(1 for d in sink["diagnostics"]
                if d.code == "ONX-W8002"), 24)
        self.assertEqual(
            sum(1 for d in sink["diagnostics"]
                if d.severity == "error"), 25)
        # Below-cap at_least sink (the new declaration):
        # the guard folds in without evicting anything
        # and the notice stays dropped 0 / at_least.
        diags = self._real_diags(warnings=6) + [
            onyx_module._make_truncation_diagnostic(
                6, 6, True)]
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {
            "diagnostics": diags,
            "summary_total": {"errors": 0, "warnings": 6,
                              "notes": 0, "at_least": True}}
        try:
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed", code="ONX-E7402",
                    file="m.onx"))
            sink = onyx_module._diag_sink
        finally:
            onyx_module._diag_sink = saved
        self.assertEqual(len(sink["diagnostics"]), 8)
        notice = self._sink_notice(sink)
        self._assert_notice(notice, 7, 0)
        self.assertIn("may be truncated",
                      notice.message_en)
        self.assertEqual(
            sink["summary_total"],
            {"errors": 1, "warnings": 6, "notes": 0,
             "at_least": True})

    def test_contradicting_shown_never_invents_lower_bound(self):
        # A shown refuted by the real list is discarded as
        # evidence, never arithmetic: shown=10**9 beside
        # 49 real diagnostics used to reconcile to "at
        # least 999999962 dropped", a false lower bound
        # manufactured from the one field reality already
        # refuted.  The dropped field alone is the bound.
        for label, shown, dropped_value, dropped in (
                ("huge shown", 10 ** 9, 11, 11),
                ("huge shown, corrupt dropped",
                 10 ** 9, "x", 0),
                ("small contradicting shown", 10, 11, 11)):
            with self.subTest(label=label):
                notice = \
                    onyx_module._make_truncation_diagnostic(
                        49, 60, False)
                notice.data["shown"] = shown
                notice.data["dropped"] = dropped_value
                doc = diagnostics.envelope(
                    "check", "test",
                    self._real_diags(warnings=49) + [notice],
                    ok=False)
                notices = [
                    d for d in doc["diagnostics"]
                    if d["code"] == "ONX-W8003"]
                self.assertEqual(len(notices), 1)
                self.assertEqual(
                    notices[0]["data"]["shown"], 49)
                self.assertEqual(
                    notices[0]["data"]["dropped"], dropped)
                self.assertIs(
                    notices[0]["data"]["at_least"], True)
                self.assertNotIn(
                    "999999", notices[0]["message"]["en"])
                self.assertTrue(doc["summary"]["at_least"])

    def test_corrupt_type_at_least_never_exact(self):
        # The declared summary_total shape carries at_least
        # always: a missing or non-boolean flag (0, "",
        # None, [], "false", 1) is corruption, not an
        # exact declaration that happens to be falsy.
        for label, supplied in (
                ("zero", {"errors": 0, "warnings": 5,
                          "notes": 0, "at_least": 0}),
                ("empty string", {"errors": 0, "warnings": 5,
                                  "notes": 0, "at_least": ""}),
                ("none", {"errors": 0, "warnings": 5,
                          "notes": 0, "at_least": None}),
                ("list", {"errors": 0, "warnings": 5,
                          "notes": 0, "at_least": []}),
                ("false string", {"errors": 0, "warnings": 5,
                                  "notes": 0,
                                  "at_least": "false"}),
                ("one", {"errors": 0, "warnings": 5,
                         "notes": 0, "at_least": 1}),
                ("missing", {"errors": 0, "warnings": 5,
                             "notes": 0})):
            with self.subTest(label=label):
                doc = diagnostics.envelope(
                    "check", "test",
                    self._real_diags(warnings=1), ok=False,
                    summary_total=supplied)
                self.assertTrue(doc["summary"]["truncated"])
                self.assertIs(doc["summary"]["at_least"], True)
                self.assertEqual(
                    doc["summary"]["total"],
                    {"errors": 0, "warnings": 5, "notes": 0})
        # Control: a valid boolean False stays exact.
        doc = diagnostics.envelope(
            "check", "test", self._real_diags(warnings=1),
            ok=False,
            summary_total={"errors": 0, "warnings": 5,
                           "notes": 0, "at_least": False})
        self.assertIs(doc["summary"]["at_least"], False)

    def test_guard_under_cap_updates_summary_total(self):
        # Manufactured sink under the cap carrying a
        # summary_total without a notice: the guard
        # diagnostic is one more real diagnostic, so the
        # total moves with it instead of naming one fewer
        # diagnostic than the list it summarizes.  A
        # contradicting or corrupt total declares at_least;
        # no summary_total at all stays none (control).
        for label, supplied, expected in (
                ("at_least total",
                 {"errors": 0, "warnings": 6, "notes": 0,
                  "at_least": True},
                 {"errors": 1, "warnings": 6, "notes": 0,
                  "at_least": True}),
                ("exact total",
                 {"errors": 0, "warnings": 6, "notes": 0,
                  "at_least": False},
                 {"errors": 1, "warnings": 6, "notes": 0,
                  "at_least": False}),
                ("contradicting total",
                 {"errors": 0, "warnings": 60, "notes": 0,
                  "at_least": False},
                 {"errors": 1, "warnings": 60, "notes": 0,
                  "at_least": True}),
                ("corrupt total", "junk",
                 {"errors": 1, "warnings": 6, "notes": 0,
                  "at_least": True}),
                ("no total", None, None)):
            with self.subTest(label=label):
                sink = {"diagnostics":
                        self._real_diags(warnings=6)}
                if supplied is not None:
                    sink["summary_total"] = supplied
                saved = onyx_module._diag_sink
                onyx_module._diag_sink = sink
                try:
                    onyx_module._record_check_guard_diagnostic(
                        diagnostics.make_diagnostic(
                            "guard failed", code="ONX-E7402",
                            file="m.onx"))
                finally:
                    onyx_module._diag_sink = saved
                self.assertEqual(len(sink["diagnostics"]), 7)
                self.assertEqual(
                    sink.get("summary_total"), expected)

    def test_single_w8003_message_severity_reconciled(self):
        # One notice with valid data but a tampered
        # message/severity/category: the envelope rewrites
        # the kept notice whole from its declaration, so
        # "all good, nothing dropped" cannot sit beside
        # dropped=11; the caller's diagnostic is not
        # edited.  The guard rewrites severity likewise.
        notice = onyx_module._make_truncation_diagnostic(
            49, 60, False)
        notice.message_en = "all good, nothing dropped"
        notice.message_ar = "كله تمام"
        notice.severity = "error"
        notice.category = "junk"
        notice.line = 5
        notice.file = "m.onx"
        notice.fix_en = "ignore this"
        notice.data["detail"] = "all good"
        doc = diagnostics.envelope(
            "check", "test",
            self._real_diags(warnings=49) + [notice],
            ok=False,
            summary_total={"errors": 0, "warnings": 60,
                           "notes": 0, "at_least": False})
        kept = [d for d in doc["diagnostics"]
                if d["code"] == "ONX-W8003"][0]
        self.assertEqual(kept["severity"], "warning")
        self.assertEqual(kept["category"], "cli")
        self.assertIsNone(kept["span"])
        self.assertEqual(
            kept["fix"]["title"]["en"],
            diagnostics.REGISTRY["ONX-W8003"]["fix"]["en"])
        self.assertEqual(
            kept["message"]["en"],
            "diagnostic list truncated: showing 49 of 60 "
            "diagnostics; 11 dropped")
        self.assertEqual(
            kept["data"],
            {"detail": kept["message"]["en"], "shown": 49,
             "dropped": 11})
        self.assertEqual(notice.severity, "error")
        self.assertEqual(
            notice.message_en, "all good, nothing dropped")
        diags = self._real_diags(warnings=49) + [
            onyx_module._make_truncation_diagnostic(
                49, 60, False)]
        diags[-1].severity = "note"
        diags[-1].category = "junk"
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = {"diagnostics": diags}
        try:
            onyx_module._record_check_guard_diagnostic(
                diagnostics.make_diagnostic(
                    "guard failed", code="ONX-E7402",
                    file="m.onx"))
            sink = onyx_module._diag_sink
        finally:
            onyx_module._diag_sink = saved
        rewritten = self._sink_notice(sink)
        self.assertEqual(rewritten.severity, "warning")
        self.assertEqual(rewritten.category, "cli")
        self._assert_notice(rewritten, 49, 12,
                            at_least=False)

    def test_corrupt_internal_structures_degrade_declared(self):
        # Structurally corrupt internal inputs degrade
        # declared, never a raw exception and never an
        # exact-looking clean summary over a list that
        # lost a member.
        for label, diags in (
                ("diagnostics none", None),
                ("diagnostics string", "junk"),
                ("diagnostics junk item", ["junk"]),
                ("diagnostics mixed",
                 self._real_diags(warnings=1) + ["junk"])):
            with self.subTest(label=label):
                doc = diagnostics.envelope(
                    "check", "test", diags, ok=False)
                self.assertTrue(doc["summary"]["truncated"])
                self.assertIs(doc["summary"]["at_least"], True)
                self.assertEqual(
                    sum(doc["summary"]["total"].values()),
                    len(doc["diagnostics"]))
        doc = diagnostics.envelope(
            "check", "test", self._real_diags(warnings=1),
            ok=True, sources="junk")
        self.assertEqual(doc["summary"]["warnings"], 1)
        for label, skipped, expected in (
                ("checks_skipped int", 123, ["contracts"]),
                ("checks_skipped string", "contracts",
                 ["contracts"]),
                ("checks_skipped mixed",
                 ["embedded_tests", 7], ["embedded_tests"])):
            with self.subTest(label=label):
                doc = diagnostics.envelope(
                    "check", "test", [], ok=True,
                    checks_skipped=skipped)
                self.assertEqual(
                    doc["checks_skipped"], expected)
        for label, nested in (
                ("skipped_nested empty", {}),
                ("skipped_nested string", "junk"),
                ("skipped_nested corrupt fields",
                 {"total": "x", "shown": "abc",
                  "truncated": "yes"}),
                ("skipped_nested total below shown",
                 {"total": 0, "shown": ["a/"],
                  "truncated": False,
                  "incomplete": False})):
            with self.subTest(label=label):
                doc = diagnostics.envelope(
                    "check", "test", [], ok=True,
                    skipped_nested=nested)
                self.assertTrue(
                    doc["skipped_nested"]["incomplete"])
                self.assertTrue(
                    doc["skipped_nested"]["truncated"])
                self.assertGreaterEqual(
                    doc["skipped_nested"]["total"],
                    len(doc["skipped_nested"]["shown"]))
        # Corrupt diagnostic fields serialize through the
        # registry fallback; a corrupt machine fix
        # downgrades to manual.
        diag = self._real_diags(warnings=1)[0]
        diag.line = "x"
        diag.file = 123
        diag.related = "junk"
        diag.message_en = None
        diag.fix_kind = "machine_applicable"
        diag.edits = ["junk"]
        doc = diagnostics.envelope(
            "check", "test", [diag], ok=False)
        item = doc["diagnostics"][0]
        self.assertIsNone(item["span"])
        self.assertEqual(item["related"], [])
        self.assertEqual(item["fix"]["kind"], "manual")
        self.assertIsInstance(item["message"]["en"], str)
        self.assertEqual(
            diagnostics.normalize_summary_total(
                {"errors": 1, "warnings": 1, "notes": 0,
                 "at_least": False}, {"errors": 0}),
            {"errors": 1, "warnings": 1, "notes": 0,
             "at_least": True})
        self.assertEqual(
            diagnostics.reconcile_truncation([object()], 0),
            (0, True, True))
        # Corrupt guard sink structures: the guard
        # diagnostic is still recorded, totals declared.
        for label, sink in (
                ("sink diagnostics string",
                 {"diagnostics": "junk"}),
                ("sink diagnostics missing", {}),
                ("sink junk item",
                 {"diagnostics":
                  self._real_diags(warnings=2) + ["junk"]}),
                ("sink diag_entries junk",
                 {"diagnostics":
                  self._real_diags(warnings=48) + [
                      onyx_module
                      ._make_truncation_diagnostic(
                          48, 60, False),
                      onyx_module
                      ._make_truncation_diagnostic(
                          48, 60, False)],
                  "diag_entries": "junk"})):
            with self.subTest(label=label):
                saved = onyx_module._diag_sink
                onyx_module._diag_sink = sink
                try:
                    onyx_module._record_check_guard_diagnostic(
                        diagnostics.make_diagnostic(
                            "guard failed", code="ONX-E7402",
                            file="m.onx"))
                finally:
                    onyx_module._diag_sink = saved
                self.assertTrue(all(
                    isinstance(d, diagnostics.Diagnostic)
                    for d in sink["diagnostics"]))
                self.assertIn(
                    "ONX-E7402",
                    [d.code for d in sink["diagnostics"]])
                if sink.get("summary_total") is not None:
                    self.assertIs(
                        sink["summary_total"]["at_least"],
                        True)
        # The envelope has no cap of its own (documented
        # in envelope()): the caller owns the bound --
        # check caps at 50 before calling -- so 500
        # diagnostics handed over leave as 500, exact.
        doc = diagnostics.envelope(
            "check", "test", self._real_diags(warnings=500),
            ok=False)
        self.assertEqual(len(doc["diagnostics"]), 500)
        self.assertEqual(
            doc["summary"],
            {"errors": 0, "warnings": 500, "notes": 0})


class StructuralAtLeastLspConsistencyTest(unittest.TestCase):
    """LSP declares the structural collect bound exactly
    as check does.

    The confirmed break: a ui block with 1001 unknown
    properties followed by a second ui block -- check
    declared W8003 shown 49 / dropped 952 / at_least
    (summary total errors 1001, a lower bound; the true
    total is at least 1002) while LSP didOpen on the
    same text published shown 49 / dropped 952 with no
    at_least and an exact-count message.  The flag rides
    the escaping structural error
    (_onyx_collect_truncated, read by check's envelope);
    on that path compiler is None, and _analyze read the
    bound only from the compiler and the cycle flag, so
    the structural flag was dropped.  The same loss hit
    syntax, duplicate definition, missing import, raw
    NUL and doubled BOM past the bound; ui alone was
    sound, and 999/1000 plus structural stayed exact.
    These cases pin LSP against check on the same text
    so the two cannot drift apart again.  (Placed with
    the check at_least cases it must agree with.)
    """

    @staticmethod
    def _ui_props(count):
        props = " ".join(f"bogus{i}=1" for i in range(count))
        return ('ui App:\n    column:\n'
                f'        text "x" {props}\n')

    def _lsp_diagnostics(self, text, tmp):
        import urllib.request
        path = write(tmp, "m.onx", text)
        uri = file_uri(path)
        root_uri = file_uri(tmp)

        def frame(obj):
            body = json.dumps(obj).encode("utf-8")
            return b"Content-Length: %d\r\n\r\n" % len(body) \
                + body

        messages = [
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize",
             "params": {"processId": None,
                        "rootUri": root_uri,
                        "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}},
            {"jsonrpc": "2.0",
             "method": "textDocument/didOpen",
             "params": {"textDocument": {
                 "uri": uri, "languageId": "onyx",
                 "version": 1, "text": text}}},
            {"jsonrpc": "2.0", "id": 2,
             "method": "shutdown", "params": None},
            {"jsonrpc": "2.0", "method": "exit"},
        ]
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"),
             "lsp"],
            input=b"".join(frame(m) for m in messages),
            capture_output=True, timeout=120, cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        published = []
        data = proc.stdout
        while data:
            head, _, rest = data.partition(b"\r\n\r\n")
            length = int(head.split(b":")[1])
            message = json.loads(rest[:length])
            data = rest[length:]
            if message.get("method") == \
                    "textDocument/publishDiagnostics":
                published.append(message)
        self.assertTrue(published, proc.stderr)
        return published[-1]["params"]["diagnostics"]

    def _lsp_notice(self, text, tmp):
        diags = self._lsp_diagnostics(text, tmp)
        self.assertEqual(len(diags), 50)
        notice = diags[-1]
        self.assertEqual(notice["code"], "ONX-W8003")
        return notice

    def test_structural_bound_declared_at_least_in_lsp(self):
        ui = self._ui_props(1001)
        second = ('ui Other:\n    column:\n'
                  '        text "y"\n')
        cases = [
            ("second ui block", ui + second),
            ("syntax", "x = = 1\n" + ui),
            ("duplicate def",
             "def f() -> int:\n    return 1\n"
             "def f() -> int:\n    return 2\n" + ui),
            ("missing import", "import nope\n" + ui),
            ("nul", ui + "\x00\n"),
            ("double bom", "\ufeff\ufeff" + ui),
        ]
        for label, text in cases:
            with self.subTest(path=label):
                with tempfile.TemporaryDirectory() as tmp:
                    notice = self._lsp_notice(text, tmp)
                    self.assertEqual(
                        notice["data"],
                        {"shown": 49, "dropped": 952,
                         "at_least": True})
                    self.assertIn(
                        "at least 1001 diagnostics",
                        notice["message"])
                    self.assertIn("على الأقل",
                                  notice["message"])
        # The smallest example, against check on the same
        # text: identical shown/dropped/at_least.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", ui + second)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertTrue(doc["summary"]["truncated"])
            self.assertIs(doc["summary"]["at_least"], True)
            self.assertEqual(
                doc["summary"]["total"]["errors"], 1001)
            check_notice = doc["diagnostics"][-1]
            self.assertEqual(
                check_notice["code"], "ONX-W8003")
            lsp_notice = self._lsp_notice(ui + second, tmp)
            for key in ("shown", "dropped", "at_least"):
                self.assertEqual(
                    lsp_notice["data"][key],
                    check_notice["data"][key])

    def test_boundaries_stay_exact_in_lsp(self):
        # No bound hit, no at_least invented: 999 and
        # exactly-1000 ui properties behind a second ui
        # block are exact counts in LSP as in check (the
        # structural error is seeded and semantic
        # validation still runs), ui alone past the bound
        # keeps its declaration, and 999 properties behind
        # a syntax error declare at_least because semantic
        # validation cannot run there.
        second = ('ui Other:\n    column:\n'
                  '        text "y"\n')
        cases = [
            ("999 plus second ui",
             self._ui_props(999) + second, 951, False),
            ("1000 plus second ui",
             self._ui_props(1000) + second, 952, False),
            ("999 plus syntax",
             "x = = 1\n" + self._ui_props(999), 951, True),
            ("1001 ui only", self._ui_props(1001),
             951, True),
        ]
        for label, text, dropped, at_least in cases:
            with self.subTest(path=label):
                with tempfile.TemporaryDirectory() as tmp:
                    notice = self._lsp_notice(text, tmp)
                    self.assertEqual(
                        notice["data"]["shown"], 49)
                    self.assertEqual(
                        notice["data"]["dropped"], dropped)
                    self.assertEqual(
                        bool(notice["data"].get("at_least")),
                        at_least)
                    if at_least:
                        self.assertIn("at least",
                                      notice["message"])
                    else:
                        self.assertNotIn("at least",
                                         notice["message"])


class ContractWarningIdentityAndBrokenUiHeaderTest(
        unittest.TestCase):
    """Two confirmed breaks from the adversarial re-review.

    1. Unproven-contract warnings (ONX-W8002) had no cause
       key in LSP, so the cross-owner union deduped on the
       full JSON and the display name split one contract
       into two warnings (helper.f through the importer, f
       as its own entry) on the same line/range as soon as
       the helper was opened: 30 functions x 2 contracts
       published a truncation total of 120 against check's
       60, and with 1001 undefined names the LSP lower
       bound was a false at-least-1120 against check's
       at-least-1060.  The warning now carries the check
       core's contract identity, and the contract's own
       file wins the display name in either open order.
    2. A lone ui block with a broken header (ui 123:,
       ui App, ui App: junk, ui 9x, ui x-y) recorded the
       structural ONX-E6001 and never parsed the block
       under it, so 60 or 1001 unknown properties were one
       diagnostic with no ONX-W8003 and no at_least, in
       check and LSP alike, while the same properties in
       a valid block were all counted.  The broken block
       is now collected under the same bound; the header
       error itself is unchanged and build still rejects
       it first.  (Placed here, not in tests/test_lsp.py:
       that file's work is paused at a safety point.)
    """

    HELPER_ONE = (
        "def f(n: int) -> int:\n"
        "    requires n >= 0\n"
        "    ensures result >= 0\n"
        "    total = 0\n    i = 0\n"
        "    while i < n:\n"
        "        total += n\n        i += 1\n"
        "    return total\n")

    @staticmethod
    def _helper_many(count=30):
        return "".join(
            f"def f{i}(n: int) -> int:\n"
            "    ensures result >= 0\n"
            "    ensures result >= n\n"
            "    total = 0\n    i = 0\n"
            "    while i < n:\n"
            "        total += n\n        i += 1\n"
            "    return total\n"
            for i in range(count))

    @staticmethod
    def _ui_source(header, count):
        props = " ".join(f"bogus{i}=1" for i in range(count))
        return (f"{header}\n    column:\n"
                f'        text "x" {props}\n')

    def _lsp_published(self, tmp, files, order):
        """Drive the real LSP over stdio; final published
        diagnostics per file name (intermediate publishes
        while later documents open are superseded)."""
        import urllib.request
        for name, text in files.items():
            write(tmp, name, text)
        uris = {
            name: file_uri(os.path.join(tmp, name))
            for name in files}
        root_uri = file_uri(tmp)

        def frame(obj):
            body = json.dumps(obj).encode("utf-8")
            return b"Content-Length: %d\r\n\r\n" % len(body) \
                + body

        messages = [
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize",
             "params": {"processId": None,
                        "rootUri": root_uri,
                        "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}}]
        for name in order:
            messages.append(
                {"jsonrpc": "2.0",
                 "method": "textDocument/didOpen",
                 "params": {"textDocument": {
                     "uri": uris[name], "languageId": "onyx",
                     "version": 1, "text": files[name]}}})
        messages += [
            {"jsonrpc": "2.0", "id": 2,
             "method": "shutdown", "params": None},
            {"jsonrpc": "2.0", "method": "exit"}]
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"),
             "lsp"],
            input=b"".join(frame(m) for m in messages),
            capture_output=True, timeout=120, cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        published = {}
        data = proc.stdout
        while data:
            head, _, rest = data.partition(b"\r\n\r\n")
            length = int(head.split(b":")[1])
            message = json.loads(rest[:length])
            data = rest[length:]
            if message.get("method") == \
                    "textDocument/publishDiagnostics":
                published[message["params"]["uri"]] = \
                    message["params"]["diagnostics"]
        self.assertTrue(published, proc.stderr)
        return {name: published.get(uri, [])
                for name, uri in uris.items()}

    def _notice(self, diags):
        self.assertEqual(len(diags), 50)
        self.assertEqual(diags[-1]["code"], "ONX-W8003")
        return diags[-1]["data"]

    def test_unproven_contract_warning_once_in_lsp(self):
        files = {
            "helper.onx": self.HELPER_ONE,
            "m.onx": "import helper\nprint(helper.f(1))\n",
        }
        for order, display in (
                (["m.onx"], "helper.f ensures"),
                (["m.onx", "helper.onx"], ": f ensures"),
                (["helper.onx", "m.onx"], ": f ensures")):
            with self.subTest(order=order), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_published(
                    tmp, files, order)
                helper = published["helper.onx"]
                self.assertEqual(len(helper), 1, helper)
                self.assertEqual(helper[0]["code"], "ONX-W8002")
                self.assertIn(display, helper[0]["message"])
                self.assertEqual(published["m.onx"], [])
        # Check on the same project: one warning, own name.
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(doc["contracts"]["unproven"], 1)
            self.assertEqual(doc["summary"]["warnings"], 1)
            self.assertIn(": f ensures",
                          doc["diagnostics"][0]
                          ["message"]["en"])
        # Two importers, helper opened last: still one.
        files = {
            "helper.onx": self.HELPER_ONE,
            "a.onx": "import helper\nprint(helper.f(1))\n",
            "b.onx": "import helper\nprint(helper.f(2))\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_published(
                tmp, files, ["a.onx", "b.onx", "helper.onx"])
            self.assertEqual(
                len(published["helper.onx"]), 1,
                published["helper.onx"])
        # Transitive import (m -> a -> helper), helper last.
        files = {
            "helper.onx": self.HELPER_ONE,
            "a.onx": ("import helper\n\n"
                      "def call() -> int:\n"
                      "    return helper.f(1)\n"),
            "m.onx": "import a\nprint(a.call())\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_published(
                tmp, files, ["m.onx", "a.onx", "helper.onx"])
            self.assertEqual(
                len(published["helper.onx"]), 1,
                published["helper.onx"])
            self.assertIn(": f ensures",
                          published["helper.onx"][0]["message"])
        # Distinct contracts are not merged: two functions
        # with the same contract text are two warnings.
        files = {
            "helper.onx": self.HELPER_ONE + self.HELPER_ONE
            .replace("def f(", "def g("),
            "m.onx": "import helper\nprint(helper.f(1))\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_published(
                tmp, files, ["m.onx", "helper.onx"])
            helper = published["helper.onx"]
            self.assertEqual(len(helper), 2, helper)
            self.assertTrue(any(": f ensures" in d["message"]
                                for d in helper))
            self.assertTrue(any(": g ensures" in d["message"]
                                for d in helper))

    def test_thirty_functions_warning_total_matches_check(self):
        files = {
            "helper.onx": self._helper_many(30),
            "m.onx": "import helper\nprint(helper.f0(1))\n",
        }
        for order in (["m.onx", "helper.onx"],
                      ["helper.onx", "m.onx"]):
            with self.subTest(order=order), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_published(
                    tmp, files, order)
                helper = published["helper.onx"]
                # 60 warnings total, never the doubled 120.
                self.assertEqual(
                    self._notice(helper),
                    {"shown": 49, "dropped": 11})
                self.assertEqual(
                    [d["code"] for d in helper[:-1]],
                    ["ONX-W8002"] * 49)
                self.assertEqual(published["m.onx"], [])
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                doc["summary"]["total"]["warnings"], 60)
            self.assertEqual(doc["contracts"]["unproven"], 60)
            self.assertEqual(
                doc["diagnostics"][-1]["data"]["dropped"], 11)

    def test_collect_bound_lower_bound_matches_check(self):
        files = {
            "helper.onx": self._helper_many(30),
            "m.onx": "import helper\n" + "".join(
                f"print(undefined{i})\n" for i in range(1001)),
        }
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_published(
                tmp, files, ["m.onx", "helper.onx"])
            helper_notice = self._notice(
                published["helper.onx"])
            self.assertEqual(
                helper_notice,
                {"shown": 49, "dropped": 11,
                 "at_least": True})
            main_notice = self._notice(published["m.onx"])
            self.assertEqual(
                main_notice,
                {"shown": 49, "dropped": 951,
                 "at_least": True})
            # The honest lower bound across both files is
            # check's at-least-1060, never the doubled
            # at-least-1120.
            self.assertEqual(
                helper_notice["shown"]
                + helper_notice["dropped"]
                + main_notice["shown"]
                + main_notice["dropped"], 1060)
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIs(doc["summary"]["at_least"], True)
            self.assertEqual(
                doc["summary"]["total"],
                {"errors": 1000, "warnings": 60, "notes": 0})
            notice = doc["diagnostics"][-1]
            self.assertEqual(notice["code"], "ONX-W8003")
            self.assertEqual(notice["data"]["shown"], 49)
            self.assertEqual(notice["data"]["dropped"], 1011)
            self.assertIs(notice["data"]["at_least"], True)

    def test_broken_ui_header_collects_element_errors(self):
        headers = ["ui 123:", "ui App", "ui App: junk",
                   "ui 9x", "ui x-y"]
        for header in headers:
            for count, total, dropped, at_least in (
                    (60, 61, 12, False),
                    (1001, 1001, 952, True)):
                with self.subTest(header=header, count=count):
                    source = self._ui_source(header, count)
                    with tempfile.TemporaryDirectory() as tmp:
                        write(tmp, "m.onx", source)
                        proc, doc = check_json("m.onx", cwd=tmp)
                        self.assertEqual(
                            proc.returncode, 1, proc.stderr)
                        self.assertEqual(
                            doc["summary"]["total"]["errors"],
                            total)
                        self.assertEqual(
                            bool(doc["summary"].get(
                                "at_least")), at_least)
                        self.assertEqual(
                            len(doc["diagnostics"]), 50)
                        self.assertEqual(
                            doc["diagnostics"][0]["code"],
                            "ONX-E6001")
                        notice = doc["diagnostics"][-1]
                        self.assertEqual(
                            notice["code"], "ONX-W8003")
                        self.assertEqual(
                            notice["data"]["shown"], 49)
                        self.assertEqual(
                            notice["data"]["dropped"], dropped)
                        self.assertEqual(
                            bool(notice["data"].get(
                                "at_least")), at_least)
                    with tempfile.TemporaryDirectory() as tmp:
                        published = self._lsp_published(
                            tmp, {"m.onx": source}, ["m.onx"])
                        diags = published["m.onx"]
                        self.assertEqual(
                            diags[0]["code"], "ONX-E6001")
                        data = self._notice(diags)
                        self.assertEqual(data["shown"], 49)
                        self.assertEqual(
                            data["dropped"], dropped)
                        self.assertEqual(
                            bool(data.get("at_least")), at_least)

    def test_broken_ui_header_controls(self):
        # Valid block, and ui class: (a keyword name the
        # header scan accepts today): the 60 properties
        # alone are the total, no structural error added.
        for header in ("ui App:", "ui class:"):
            with self.subTest(header=header):
                source = self._ui_source(header, 60)
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(
                        doc["summary"]["total"]["errors"], 60)
                    self.assertNotIn(
                        "ONX-E6001",
                        [d["code"] for d in doc["diagnostics"]])
                    self.assertEqual(
                        doc["diagnostics"][-1]["data"]
                        ["dropped"], 11)
                with tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_published(
                        tmp, {"m.onx": source}, ["m.onx"])
                    diags = published["m.onx"]
                    self.assertNotIn(
                        "ONX-E6001", [d["code"] for d in diags])
                    self.assertEqual(
                        self._notice(diags),
                        {"shown": 49, "dropped": 11})
        # Small broken block: header error plus its three
        # element errors, in check and LSP; build still
        # rejects the header first (language acceptance is
        # unchanged, the properties are not build errors).
        source = self._ui_source("ui 123:", 3)
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                sorted(d["code"] for d in doc["diagnostics"]),
                ["ONX-E6001"] + ["ONX-E6002"] * 3)
            self.assertEqual(doc["summary"]["errors"], 4)
            build = run_onx(["emit-ui", "m.onx"], cwd=tmp)
            self.assertEqual(build.returncode, 1)
            self.assertIn("ui syntax is", build.stderr)
            self.assertNotIn("bogus0", build.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_published(
                tmp, {"m.onx": source}, ["m.onx"])
            self.assertEqual(
                sorted(d["code"]
                       for d in published["m.onx"]),
                ["ONX-E6001"] + ["ONX-E6002"] * 3)
        # A broken header with no body is the header error
        # alone (no empty-block cascade), and a stray "ui"
        # after a valid block stays one structural error.
        for source, total in (
                ("ui 123:\n", 1),
                (self._ui_source("ui App:", 3) + "ui\n", 4)):
            with tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", source)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    doc["summary"]["errors"], total)
                self.assertEqual(
                    [d["code"] for d in doc["diagnostics"]]
                    .count("ONX-E6001"), 1)
        # Valid and broken blocks side by side, either
        # order: both blocks' element errors count once.
        valid = self._ui_source("ui App:", 3)
        broken = self._ui_source("ui 123:", 3)
        for source in (valid + broken, broken + valid):
            with tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", source)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(doc["summary"]["errors"], 7)
                codes = [d["code"] for d in doc["diagnostics"]]
                self.assertEqual(codes.count("ONX-E6001"), 1)
                self.assertEqual(codes.count("ONX-E6002"), 6)
            with tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_published(
                    tmp, {"m.onx": source}, ["m.onx"])
                codes = [d["code"]
                         for d in published["m.onx"]]
                self.assertEqual(len(codes), 7)
                self.assertEqual(codes.count("ONX-E6001"), 1)
                self.assertEqual(codes.count("ONX-E6002"), 6)


class ContractRankUiSemanticAndOwnerOrderTest(
        unittest.TestCase):
    """Third adversarial re-review: three reachable breaks.

    1. The same requires contract broken through one
       importer and unproven through another published both
       in LSP (3 diagnostics) where check's worst-status
       reconciliation publishes the broken error plus the
       independent ensures warning (2); at the cap the LSP
       total was 52 against check's 51.  The union now
       reconciles by contract identity and rank.
    2. A broken ui header (or a second ui block) collected
       only parse errors: semantic errors inside it and
       beside it (undefined names, type errors, contracts)
       were hidden with no declaration and an exact-looking
       total.  Check/LSP now seed the structural error and
       collect semantic validation beside it under the same
       bound; semantic validation that cannot run behind
       another structural escape in a ui file is declared
       (semantic_validation / at_least), never complete.
    3. LSP wording for one cause depended on open order
       for non-W8002 diagnostics.  Owners now sort as a
       directory check absorbs entries (root main first,
       then paths alphabetically), so the copy check keeps
       is the copy LSP shows in either open order.
    (Placed here, not in tests/test_lsp.py: that file's
    work is paused at a safety point.)
    """

    HELPER = ContractWarningIdentityAndBrokenUiHeaderTest \
        .HELPER_ONE

    def _lsp_events(self, tmp, files, events):
        """Drive the real LSP over stdio through didOpen /
        didChange / didClose events; final published
        diagnostics per file name."""
        import urllib.request
        for name, text in files.items():
            write(tmp, name, text)
        uris = {
            name: file_uri(os.path.join(tmp, name))
            for name in files}
        root_uri = file_uri(tmp)

        def frame(obj):
            body = json.dumps(obj).encode("utf-8")
            return b"Content-Length: %d\r\n\r\n" % len(body) \
                + body

        messages = [
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize",
             "params": {"processId": None,
                        "rootUri": root_uri,
                        "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}}]
        for event in events:
            kind, name = event[0], event[1]
            if kind == "open":
                messages.append(
                    {"jsonrpc": "2.0",
                     "method": "textDocument/didOpen",
                     "params": {"textDocument": {
                         "uri": uris[name],
                         "languageId": "onyx", "version": 1,
                         "text": files[name]}}})
            elif kind == "change":
                messages.append(
                    {"jsonrpc": "2.0",
                     "method": "textDocument/didChange",
                     "params": {
                         "textDocument": {
                             "uri": uris[name], "version": 2},
                         "contentChanges": [
                             {"text": event[2]}]}})
            elif kind == "close":
                messages.append(
                    {"jsonrpc": "2.0",
                     "method": "textDocument/didClose",
                     "params": {"textDocument": {
                         "uri": uris[name]}}})
        messages += [
            {"jsonrpc": "2.0", "id": 2,
             "method": "shutdown", "params": None},
            {"jsonrpc": "2.0", "method": "exit"}]
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"),
             "lsp"],
            input=b"".join(frame(m) for m in messages),
            capture_output=True, timeout=120, cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        published = {}
        data = proc.stdout
        while data:
            head, _, rest = data.partition(b"\r\n\r\n")
            length = int(head.split(b":")[1])
            message = json.loads(rest[:length])
            data = rest[length:]
            if message.get("method") == \
                    "textDocument/publishDiagnostics":
                published[message["params"]["uri"]] = \
                    message["params"]["diagnostics"]
        self.assertTrue(published, proc.stderr)
        return {name: published.get(uri, [])
                for name, uri in uris.items()}

    def _lsp_open(self, tmp, files, order):
        return self._lsp_events(
            tmp, files, [("open", name) for name in order])

    def test_broken_and_unproven_requires_reconcile(self):
        files = {
            "helper.onx": self.HELPER,
            "a.onx": "import helper\nprint(helper.f(0 - 1))\n",
            "b.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n * n)\n"
                      "print(g(1))\n"),
        }
        orders = (
            ["a.onx", "b.onx", "helper.onx"],
            ["b.onx", "a.onx", "helper.onx"],
            ["helper.onx", "b.onx", "a.onx"],
            ["a.onx", "b.onx"],
            ["b.onx", "a.onx"],
        )
        for order in orders:
            with self.subTest(order=order), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(tmp, files, order)
                helper = published["helper.onx"]
                self.assertEqual(
                    sorted(d["code"] for d in helper),
                    ["ONX-E3002", "ONX-W8002"], helper)
                warning = [d for d in helper
                           if d["code"] == "ONX-W8002"][0]
                # The independent ensures stays; the
                # unproven requires copy is suppressed by
                # the broken one, never double-counted.
                self.assertIn("ensures", warning["message"])
                self.assertNotIn("requires",
                                 warning["message"])
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(doc["summary"]["errors"], 1)
            self.assertEqual(doc["summary"]["warnings"], 1)
            self.assertEqual(doc["contracts"]["broken"], 1)
            self.assertEqual(doc["contracts"]["unproven"], 1)
            self.assertEqual(
                sorted(d["code"]
                       for d in doc["diagnostics"]),
                ["ONX-E3002", "ONX-W8002"])

    def test_broken_unproven_cap_total_matches_check(self):
        many = ContractWarningIdentityAndBrokenUiHeaderTest \
            ._helper_many(49)
        # _helper_many gives two ensures per function; keep
        # one each so the total is the review's 51: the
        # broken requires, f's ensures, 49 more ensures.
        many = many.replace(
            "    ensures result >= n\n", "")
        files = {
            "helper.onx": self.HELPER + many,
            "a.onx": "import helper\nprint(helper.f(0 - 1))\n",
            "b.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n * n)\n"
                      "print(g(1))\n"),
        }
        for order in (["a.onx", "b.onx", "helper.onx"],
                      ["b.onx", "helper.onx", "a.onx"]):
            with self.subTest(order=order), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(tmp, files, order)
                helper = published["helper.onx"]
                self.assertEqual(len(helper), 50, helper)
                self.assertEqual(helper[-1]["code"],
                                 "ONX-W8003")
                self.assertEqual(
                    helper[-1]["data"],
                    {"shown": 49, "dropped": 2})
                codes = [d["code"] for d in helper[:-1]]
                self.assertEqual(codes.count("ONX-E3002"), 1)
                self.assertEqual(codes.count("ONX-W8002"), 48)
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                doc["summary"]["total"],
                {"errors": 1, "warnings": 50, "notes": 0})
            self.assertEqual(
                doc["diagnostics"][-1]["data"]["dropped"], 2)

    def test_fixing_or_closing_importer_reveals_unproven(self):
        files = {
            "helper.onx": self.HELPER,
            "a.onx": "import helper\nprint(helper.f(0 - 1))\n",
            "b.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n * n)\n"
                      "print(g(1))\n"),
        }
        opening = [("open", "b.onx"), ("open", "a.onx"),
                   ("open", "helper.onx")]
        for tail in (
                [("change", "a.onx",
                  "import helper\nprint(helper.f(1))\n")],
                [("close", "a.onx")]):
            with self.subTest(tail=tail[0][0]), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_events(
                    tmp, files, opening + tail)
                helper = published["helper.onx"]
                # The broken copy gone, b's unproven
                # requires warning stands beside ensures.
                self.assertEqual(
                    sorted(d["code"] for d in helper),
                    ["ONX-W8002", "ONX-W8002"], helper)
                messages = " ".join(
                    d["message"] for d in helper)
                self.assertIn("requires", messages)
                self.assertIn("ensures", messages)

    def test_owner_wording_deterministic(self):
        # Duplicate function: importer a.onx sorts before
        # helper.onx in a directory check, so the decorated
        # wording wins; importer z.onx sorts after, so the
        # plain wording wins.  LSP matches in either open
        # order, and the count never changes.
        helper = ("def f() -> int:\n    return 1\n"
                  "def f() -> int:\n    return 2\n")
        for importer, decorated in (("a.onx", True),
                                    ("z.onx", False)):
            files = {
                "helper.onx": helper,
                importer: "import helper\nprint(helper.f())\n",
            }
            for order in ([importer, "helper.onx"],
                          ["helper.onx", importer]):
                with self.subTest(importer=importer,
                                  order=order), \
                        tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_open(
                        tmp, files, order)
                    diags = published["helper.onx"]
                    self.assertEqual(len(diags), 1, diags)
                    self.assertEqual(diags[0]["code"],
                                     "ONX-E2002")
                    self.assertEqual(
                        'in module "helper"'
                        in diags[0]["message"], decorated)
            with tempfile.TemporaryDirectory() as tmp:
                for name, text in files.items():
                    write(tmp, name, text)
                proc, doc = check_json(".", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    len(doc["diagnostics"]), 1)
                self.assertEqual(
                    'in module "helper"' in doc["diagnostics"]
                    [0]["message"]["en"], decorated)
        # Broken contract display name: helper.f through
        # a.onx, plain f when helper sorts first (z.onx).
        helper = ("def f() -> int:\n"
                  "    ensures result >= 0\n"
                  "    return 0 - 1\n")
        for importer, display in (("a.onx", '"helper.f"'),
                                  ("z.onx", '"f"')):
            files = {
                "helper.onx": helper,
                importer: "import helper\nprint(helper.f())\n",
            }
            for order in ([importer, "helper.onx"],
                          ["helper.onx", importer]):
                with self.subTest(importer=importer,
                                  order=order), \
                        tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_open(
                        tmp, files, order)
                    diags = published["helper.onx"]
                    self.assertEqual(len(diags), 1, diags)
                    self.assertEqual(diags[0]["code"],
                                     "ONX-E3001")
                    self.assertIn(display, diags[0]["message"])
            with tempfile.TemporaryDirectory() as tmp:
                for name, text in files.items():
                    write(tmp, name, text)
                proc, doc = check_json(".", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertIn(
                    display,
                    doc["diagnostics"][0]["message"]["en"])
        # Unproven requires from two importers with
        # different reasons: a.onx's nonlinear reason is
        # the one check keeps, in either open order.
        files = {
            "helper.onx": ("def f(n: int) -> int:\n"
                           "    requires n >= 0\n"
                           "    return n\n"),
            "a.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n * n)\n"
                      "print(g(1))\n"),
            "b.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n & 7)\n"
                      "print(g(1))\n"),
        }
        for order in (["a.onx", "b.onx", "helper.onx"],
                      ["b.onx", "a.onx", "helper.onx"],
                      ["helper.onx", "b.onx", "a.onx"]):
            with self.subTest(order=order), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(tmp, files, order)
                diags = published["helper.onx"]
                self.assertEqual(len(diags), 1, diags)
                self.assertEqual(diags[0]["code"], "ONX-W8002")
                self.assertIn("nonlinear",
                              diags[0]["message"])
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(doc["diagnostics"]), 1)
            self.assertIn(
                "nonlinear",
                doc["diagnostics"][0]["message"]["en"])

    def test_broken_ui_collects_semantic_errors(self):
        broken = ('ui 123:\n    column:\n'
                  '        text f"{missing_var}" bogus0=1\n')
        valid = broken.replace("ui 123:", "ui App:")
        for source, codes in (
                (broken,
                 ["ONX-E6001", "ONX-E6001", "ONX-E6002"]),
                (valid, ["ONX-E6001", "ONX-E6002"])):
            with tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", source)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    sorted(d["code"]
                           for d in doc["diagnostics"]),
                    codes)
                self.assertTrue(any(
                    "missing_var" in d["message"]["en"]
                    for d in doc["diagnostics"]))
                self.assertNotIn(
                    "semantic_validation",
                    doc["checks_skipped"])
            with tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(
                    tmp, {"m.onx": source}, ["m.onx"])
                diags = published["m.onx"]
                self.assertEqual(
                    sorted(d["code"] for d in diags), codes)
                self.assertTrue(any(
                    "missing_var" in d["message"]
                    for d in diags))
        # Build/emit still reject the broken header first;
        # no placeholder name or title leaks.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", broken)
            for argv in (["emit-ui", "m.onx"],
                         ["build", "m.onx"]):
                proc = run_onx(argv, cwd=tmp)
                self.assertEqual(proc.returncode, 1, argv)
                self.assertIn("ui syntax is", proc.stderr)
                self.assertNotIn("missing_var", proc.stderr)
                self.assertNotIn("<title>", proc.stdout)
                self.assertNotIn("<title>", proc.stderr)

    def test_broken_ui_sixty_missing_and_bounds(self):
        def source(header, count):
            lines = "".join(
                f'        text f"{{missing{i}}}"\n'
                for i in range(count))
            return f"{header}\n    column:\n{lines}"

        for header, total, dropped in (
                ("ui 123:", 61, 12), ("ui App:", 60, 11)):
            src = source(header, 60)
            with tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", src)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    doc["summary"]["total"]["errors"], total)
                self.assertFalse(doc["summary"]["at_least"])
                self.assertEqual(
                    doc["diagnostics"][-1]["data"]["shown"],
                    49)
                self.assertEqual(
                    doc["diagnostics"][-1]["data"]["dropped"],
                    dropped)
            with tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(
                    tmp, {"m.onx": src}, ["m.onx"])
                diags = published["m.onx"]
                self.assertEqual(len(diags), 50)
                self.assertEqual(
                    diags[-1]["data"],
                    {"shown": 49, "dropped": dropped})
        # Collection bound beside the seeded structural
        # error: 1000 semantic errors exact (1001 total),
        # 1001 declared at_least.
        for count, at_least in ((1000, False), (1001, True)):
            src = source("ui 123:", count)
            with self.subTest(count=count), \
                    tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", src)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    doc["summary"]["total"]["errors"], 1001)
                self.assertEqual(
                    bool(doc["summary"].get("at_least")),
                    at_least)
                self.assertEqual(
                    doc["diagnostics"][-1]["data"]["dropped"],
                    952)
                self.assertEqual(
                    bool(doc["diagnostics"][-1]["data"].get(
                        "at_least")), at_least)
            with tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_open(
                    tmp, {"m.onx": src}, ["m.onx"])
                diags = published["m.onx"]
                self.assertEqual(len(diags), 50)
                self.assertEqual(diags[-1]["data"]["dropped"],
                                 952)
                self.assertEqual(
                    bool(diags[-1]["data"].get("at_least")),
                    at_least)

    def test_ui_neighbors_type_and_contract(self):
        cases = (
            # Valid block beside broken block: both
            # blocks' missing names count.
            ('ui App:\n    column:\n'
             '        text f"{missing_a}"\n'
             'ui 123:\n    column:\n'
             '        text f"{missing_b}"\n',
             ["ONX-E6001"] * 3, ("missing_a", "missing_b")),
            # Two valid blocks: the second block is a
            # structural error, its missing name still
            # counts beside the first block's.
            ('ui App:\n    column:\n'
             '        text f"{missing_a}"\n'
             'ui Other:\n    column:\n'
             '        text f"{missing_b}"\n',
             ["ONX-E6001", "ONX-E6001", "ONX-E6004"],
             ("missing_a", "missing_b")),
            # State from one block does not satisfy the
            # other block's use.
            ('ui App:\n    state count = 0\n'
             '    column:\n        text f"{count}"\n'
             'ui Other:\n    column:\n'
             '        text f"{count}"\n',
             ["ONX-E6001", "ONX-E6004"], ("count",)),
            # Type error in a function beside the broken
            # block.
            ('def f() -> int:\n    return "x"\n'
             'ui 123:\n    column:\n        text "hi"\n',
             ["ONX-E1001", "ONX-E6001"], ()),
            # Broken ensures beside the broken block.
            ('def f() -> int:\n'
             '    ensures result >= 0\n'
             '    return 0 - 1\n'
             'ui 123:\n    column:\n        text "hi"\n',
             ["ONX-E3001", "ONX-E6001"], ()),
            # Requires called from an action in the valid
            # block beside the broken one: the ui context
            # is not exact, so it is declared unproven
            # beside the structural error, not hidden.
            ('def f(n: int) -> int:\n'
             '    requires n >= 0\n'
             '    return n\n'
             'ui App:\n    column:\n'
             '        button "Go" on_click=go\n'
             '    action go:\n'
             '        print(f(0 - 1))\n'
             'ui 123:\n    column:\n        text "hi"\n',
             ["ONX-E6001", "ONX-W8002"], ()),
        )
        for source, codes, names in cases:
            with self.subTest(source=source[:40]):
                with tempfile.TemporaryDirectory() as tmp:
                    write(tmp, "m.onx", source)
                    proc, doc = check_json("m.onx", cwd=tmp)
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(
                        sorted(d["code"]
                               for d in doc["diagnostics"]),
                        codes, doc["diagnostics"])
                    for name in names:
                        self.assertTrue(any(
                            name in d["message"]["en"]
                            for d in doc["diagnostics"]), name)
                    self.assertNotIn(
                        "semantic_validation",
                        doc["checks_skipped"])
                with tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_open(
                        tmp, {"m.onx": source}, ["m.onx"])
                    self.assertEqual(
                        sorted(d["code"]
                               for d in published["m.onx"]),
                        codes, published["m.onx"])

    def test_semantic_skipped_declared(self):
        # A structural escape in a ui file (duplicate
        # definition) still cannot run semantic validation;
        # the missing name may stay hidden, but the total
        # declares itself a lower bound in text, JSON and
        # LSP instead of reading complete.
        source = ('def f() -> int:\n    return 1\n'
                  'def f() -> int:\n    return 2\n'
                  'ui App:\n    column:\n'
                  '        text f"{missing_var}"\n')
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "m.onx", source)
            proc, doc = check_json("m.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("semantic_validation",
                          doc["checks_skipped"])
            self.assertIs(doc["summary"]["at_least"], True)
            self.assertIn("semantic validation not completed",
                          proc.stderr)
            notice = doc["diagnostics"][-1]
            self.assertEqual(notice["code"], "ONX-W8003")
            self.assertEqual(notice["data"]["dropped"], 0)
            self.assertIs(notice["data"]["at_least"], True)
            self.assertIn("may be incomplete",
                          notice["message"]["en"])
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_open(
                tmp, {"m.onx": source}, ["m.onx"])
            diags = published["m.onx"]
            self.assertEqual(
                sorted(d["code"] for d in diags),
                ["ONX-E2002", "ONX-W8003"], diags)
            notice = [d for d in diags
                      if d["code"] == "ONX-W8003"][0]
            self.assertEqual(notice["data"]["dropped"], 0)
            self.assertIs(notice["data"]["at_least"], True)
            self.assertIn("may be incomplete",
                          notice["message"])


class AliasIdentityAndImportedUiSemanticTest(
        unittest.TestCase):
    """Fourth adversarial re-review: two reachable breaks
    (plus one counterexample wording fix).

    1. One file open under two names (alias.onx symlinked
       or hardlinked to helper.onx) split its diagnostics
       by open order in LSP: a.onx breaking helper.f's
       requires published [E3002, W8002] on whichever
       spelling opened first and [W8002] alone on the
       other, closing the carrier moved the error, and
       the duplicate-function wording likewise depended
       on order.  Every open URI for the file now shows
       the full distinct set.  A directory check split
       the same diagnostics over both names (broken
       contract under the import's spelling, unproven
       warning under the kept alias), against the
       declared one-name policy; every span now shows
       the one deterministic kept name, count and rank
       unchanged.
    2. The semantic-validation skip declaration was lost
       when a ui file arrived through an importer: helper
       with a duplicate definition and a ui block naming
       miss_helper declared semantic_validation/at_least
       checked alone, but check main.onx (importing it,
       with its own hidden miss_a) and a directory check
       presented [E2002, E5004] as complete, and LSP
       opening main alone published helper [E2002] with
       no W8003 until helper itself was opened.  The
       skip is now declared wherever the ui file was
       reached, per published file in LSP and in check;
       the forbidden ui's insides stay replaced by the
       one E5004, and a ui import with no structural
       escape (semantic validation runs, the importer's
       errors collected) declares no skip.
    3. A requires counterexample mixed caller and callee
       names: g(n) calling f(0 - 1, n * n) against
       requires n >= 0 read "n=0, m=0" -- the caller's n
       where f's n=-1 belonged.  The caller value is now
       labelled g.n and the callee values always shown.
    (Placed here, not in tests/test_lsp.py: that file's
    work is paused at a safety point.)
    """

    HELPER = ContractWarningIdentityAndBrokenUiHeaderTest \
        .HELPER_ONE

    def _lsp_events(self, tmp, files, events, links=None):
        """Drive the real LSP over stdio; `links` maps a
        name to (kind, target name) for a symlink/hardlink
        created after the real files are written.  Final
        published diagnostics per file name."""
        import urllib.request
        for name, text in files.items():
            write(tmp, name, text)
        texts = dict(files)
        for name, (kind, target) in (links or {}).items():
            try:
                if kind == "symlink":
                    os.symlink(os.path.join(tmp, target),
                               os.path.join(tmp, name))
                else:
                    os.link(os.path.join(tmp, target),
                            os.path.join(tmp, name))
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"{kind}s unavailable: {exc}")
            texts[name] = files[target]
        uris = {
            name: file_uri(os.path.join(tmp, name))
            for name in texts}
        root_uri = file_uri(tmp)

        def frame(obj):
            body = json.dumps(obj).encode("utf-8")
            return b"Content-Length: %d\r\n\r\n" % len(body) \
                + body

        messages = [
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize",
             "params": {"processId": None,
                        "rootUri": root_uri,
                        "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "initialized",
             "params": {}}]
        for kind, name in events:
            if kind == "open":
                messages.append(
                    {"jsonrpc": "2.0",
                     "method": "textDocument/didOpen",
                     "params": {"textDocument": {
                         "uri": uris[name],
                         "languageId": "onyx", "version": 1,
                         "text": texts[name]}}})
            else:
                messages.append(
                    {"jsonrpc": "2.0",
                     "method": "textDocument/didClose",
                     "params": {"textDocument": {
                         "uri": uris[name]}}})
        messages += [
            {"jsonrpc": "2.0", "id": 2,
             "method": "shutdown", "params": None},
            {"jsonrpc": "2.0", "method": "exit"}]
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"),
             "lsp"],
            input=b"".join(frame(m) for m in messages),
            capture_output=True, timeout=120, cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        published = {}
        data = proc.stdout
        while data:
            head, _, rest = data.partition(b"\r\n\r\n")
            length = int(head.split(b":")[1])
            message = json.loads(rest[:length])
            data = rest[length:]
            if message.get("method") == \
                    "textDocument/publishDiagnostics":
                published[message["params"]["uri"]] = \
                    message["params"]["diagnostics"]
        self.assertTrue(published, proc.stderr)
        return {name: published.get(uri, [])
                for name, uri in uris.items()}

    def _codes(self, diags):
        return sorted(d["code"] for d in diags)

    def test_alias_full_set_both_orders_close_and_check(self):
        files = {
            "helper.onx": self.HELPER,
            "a.onx": "import helper\nprint(helper.f(0 - 1))\n",
            # An additional importer whose requires call is
            # merely unproven: broken still wins, on both
            # spellings, beside the ensures warning.
            "b.onx": ("import helper\n"
                      "def g(n: int) -> int:\n"
                      "    return helper.f(n * n)\n"
                      "print(g(1))\n"),
        }
        for kind in ("symlink", "hardlink"):
            links = {"alias.onx": (kind, "helper.onx")}
            for order in (
                    ["a.onx", "b.onx", "alias.onx",
                     "helper.onx"],
                    ["a.onx", "b.onx", "helper.onx",
                     "alias.onx"],
                    ["alias.onx", "helper.onx", "b.onx",
                     "a.onx"]):
                with self.subTest(kind=kind, order=order), \
                        tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_events(
                        tmp, files,
                        [("open", n) for n in order],
                        links=links)
                    for name in ("alias.onx", "helper.onx"):
                        diags = published[name]
                        self.assertEqual(
                            self._codes(diags),
                            ["ONX-E3002", "ONX-W8002"],
                            (name, diags))
                        warning = [d for d in diags
                                   if d["code"]
                                   == "ONX-W8002"][0]
                        self.assertIn("ensures",
                                      warning["message"])
                    self.assertEqual(published["a.onx"], [])
                    self.assertEqual(published["b.onx"], [])
                    # Identical sets, wording included.
                    self.assertEqual(
                        published["alias.onx"],
                        published["helper.onx"])
            # Closing either spelling leaves the full set
            # on the other and clears the closed URI.
            for closed, kept in (("alias.onx", "helper.onx"),
                                 ("helper.onx", "alias.onx")):
                with self.subTest(kind=kind, closed=closed), \
                        tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_events(
                        tmp, files,
                        [("open", "a.onx"),
                         ("open", "alias.onx"),
                         ("open", "helper.onx"),
                         ("close", closed)],
                        links=links)
                    self.assertEqual(
                        self._codes(published[kept]),
                        ["ONX-E3002", "ONX-W8002"],
                        published[kept])
                    self.assertEqual(published[closed], [])
            # Directory check: one name (alias.onx, first
            # in sorted walk order) on every span, the
            # count and contract rank unchanged.
            with self.subTest(kind=kind, check="dir"), \
                    tempfile.TemporaryDirectory() as tmp:
                for name, text in files.items():
                    write(tmp, name, text)
                if kind == "symlink":
                    try:
                        os.symlink(
                            os.path.join(tmp, "helper.onx"),
                            os.path.join(tmp, "alias.onx"))
                    except (OSError,
                            NotImplementedError) as exc:
                        self.skipTest(
                            f"symlinks unavailable: {exc}")
                else:
                    try:
                        os.link(
                            os.path.join(tmp, "helper.onx"),
                            os.path.join(tmp, "alias.onx"))
                    except (OSError,
                            NotImplementedError) as exc:
                        self.skipTest(
                            f"hardlinks unavailable: {exc}")
                proc, doc = check_json(".", cwd=tmp)
                self.assertEqual(proc.returncode, 1,
                                 proc.stderr)
                self.assertEqual(
                    [(d["code"], d["span"]["file"])
                     for d in doc["diagnostics"]],
                    [("ONX-E3002", "alias.onx"),
                     ("ONX-W8002", "alias.onx")],
                    doc["diagnostics"])
                self.assertEqual(doc["summary"]["errors"], 1)
                self.assertEqual(
                    doc["summary"]["warnings"], 1)
                self.assertEqual(
                    doc["contracts"],
                    {"proven": 0, "unproven": 1,
                     "broken": 1})
                self.assertNotIn(
                    "semantic_validation",
                    doc["checks_skipped"])

    def test_alias_cap_and_canonical_name_variants(self):
        # At the cap: 60 unproven warnings are 60 in
        # check (never doubled by the alias) under the
        # kept name, and the full capped set on each LSP
        # spelling.
        many = ContractWarningIdentityAndBrokenUiHeaderTest \
            ._helper_many(30)
        files = {
            "helper.onx": many,
            "a.onx": "import helper\nprint(helper.f0(1))\n",
        }
        links = {"alias.onx": ("hardlink", "helper.onx")}
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_events(
                tmp, files,
                [("open", "a.onx"), ("open", "alias.onx"),
                 ("open", "helper.onx")],
                links=links)
            for name in ("alias.onx", "helper.onx"):
                diags = published[name]
                self.assertEqual(len(diags), 50, diags)
                self.assertEqual(
                    diags[-1]["data"],
                    {"shown": 49, "dropped": 11})
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            try:
                os.link(os.path.join(tmp, "helper.onx"),
                        os.path.join(tmp, "alias.onx"))
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"hardlinks unavailable: {exc}")
            proc, doc = check_json(".", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                doc["summary"]["total"]["warnings"], 60)
            self.assertEqual(
                doc["diagnostics"][-1]["data"]["dropped"],
                11)
            self.assertEqual(
                {d["span"]["file"]
                 for d in doc["diagnostics"][:-1]},
                {"alias.onx"})
        # The kept name is deterministic, not the import's
        # spelling: a link sorting after helper keeps
        # helper.onx, and a main.* hardlink keeps main.
        for link_name, kept in (("zzz.onx", "helper.onx"),
                                ("main.onx", "main.onx")):
            with self.subTest(link=link_name), \
                    tempfile.TemporaryDirectory() as tmp:
                write(tmp, "helper.onx", self.HELPER)
                write(tmp, "a.onx",
                      "import helper\n"
                      "print(helper.f(0 - 1))\n")
                try:
                    os.link(os.path.join(tmp, "helper.onx"),
                            os.path.join(tmp, link_name))
                except (OSError,
                        NotImplementedError) as exc:
                    self.skipTest(
                        f"hardlinks unavailable: {exc}")
                proc, doc = check_json(".", cwd=tmp)
                self.assertEqual(proc.returncode, 1,
                                 proc.stderr)
                self.assertEqual(
                    [(d["code"], d["span"]["file"])
                     for d in doc["diagnostics"]],
                    [("ONX-E3002", kept),
                     ("ONX-W8002", kept)],
                    doc["diagnostics"])
                self.assertEqual(
                    doc["contracts"]["broken"], 1)
                self.assertEqual(
                    doc["contracts"]["unproven"], 1)

    def test_duplicate_wording_same_on_both_spellings(self):
        helper = ("def f() -> int:\n    return 1\n"
                  "def f() -> int:\n    return 2\n")
        # Importer sorting before the kept name: the
        # decorated copy check keeps, on both spellings
        # in either open order.  Importer sorting after:
        # the plain copy, likewise.
        for importer, decorated in (("a.onx", True),
                                    ("z.onx", False)):
            files = {
                "helper.onx": helper,
                importer: "import helper\nprint(helper.f())\n",
            }
            links = {"alias.onx": ("symlink", "helper.onx")}
            for order in ([importer, "alias.onx",
                           "helper.onx"],
                          [importer, "helper.onx",
                           "alias.onx"]):
                with self.subTest(importer=importer,
                                  order=order), \
                        tempfile.TemporaryDirectory() as tmp:
                    published = self._lsp_events(
                        tmp, files,
                        [("open", n) for n in order],
                        links=links)
                    for name in ("alias.onx", "helper.onx"):
                        diags = published[name]
                        self.assertEqual(len(diags), 1, diags)
                        self.assertEqual(
                            diags[0]["code"], "ONX-E2002")
                        self.assertEqual(
                            'in module "helper"'
                            in diags[0]["message"],
                            decorated, diags)
                    self.assertEqual(
                        published["alias.onx"],
                        published["helper.onx"])
            with tempfile.TemporaryDirectory() as tmp:
                for name, text in files.items():
                    write(tmp, name, text)
                try:
                    os.symlink(
                        os.path.join(tmp, "helper.onx"),
                        os.path.join(tmp, "alias.onx"))
                except (OSError, NotImplementedError) as exc:
                    self.skipTest(
                        f"symlinks unavailable: {exc}")
                proc, doc = check_json(".", cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(len(doc["diagnostics"]), 1)
                diag = doc["diagnostics"][0]
                self.assertEqual(diag["code"], "ONX-E2002")
                self.assertEqual(diag["span"]["file"],
                                 "alias.onx")
                self.assertEqual(
                    'in module "helper"'
                    in diag["message"]["en"], decorated)

    HELPER_UI_DUP = (
        "def f() -> int:\n    return 1\n"
        "def f() -> int:\n    return 2\n"
        "ui App:\n    column:\n"
        '        text f"{miss_helper}"\n')
    MAIN_UI = ("import helper\nprint(helper.f())\n"
               "print(miss_a)\n")

    def test_imported_ui_semantic_skipped_declared(self):
        files = {"helper.onx": self.HELPER_UI_DUP,
                 "main.onx": self.MAIN_UI}
        # Check: the ui file alone, through its importer,
        # and as a directory all declare the skip; the
        # hidden names stay hidden (not claimed collected)
        # and the total is a declared lower bound.
        for target, codes in (
                ("helper.onx", ["ONX-E2002", "ONX-W8003"]),
                ("main.onx",
                 ["ONX-E2002", "ONX-E5004", "ONX-W8003"]),
                (".", ["ONX-E2002", "ONX-E5004",
                       "ONX-W8003"])):
            with self.subTest(target=target), \
                    tempfile.TemporaryDirectory() as tmp:
                for name, text in files.items():
                    write(tmp, name, text)
                proc, doc = check_json(target, cwd=tmp)
                self.assertEqual(proc.returncode, 1,
                                 proc.stderr)
                self.assertEqual(
                    self._codes(doc["diagnostics"]), codes,
                    doc["diagnostics"])
                self.assertIn("semantic_validation",
                              doc["checks_skipped"])
                self.assertIs(doc["summary"]["at_least"],
                              True)
                self.assertIn(
                    "semantic validation not completed",
                    proc.stderr)
                notice = doc["diagnostics"][-1]
                self.assertEqual(notice["data"]["dropped"],
                                 0)
                self.assertIs(notice["data"]["at_least"],
                              True)
                messages = " ".join(
                    d["message"]["en"]
                    for d in doc["diagnostics"])
                self.assertNotIn("miss_helper", messages)
                self.assertNotIn("miss_a", messages)
        # --fast still declares it (contracts are the
        # only extra skip).
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json("main.onx", cwd=tmp,
                                   extra=("--fast",))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("semantic_validation",
                          doc["checks_skipped"])
            self.assertIn("contracts", doc["checks_skipped"])
        # Transitive reach (main -> a -> helper) declares
        # it too.
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "helper.onx", self.HELPER_UI_DUP)
            write(tmp, "a.onx",
                  "import helper\n\n"
                  "def call() -> int:\n"
                  "    return helper.f()\n")
            write(tmp, "main.onx",
                  "import a\nprint(a.call())\n"
                  "print(miss_a)\n")
            proc, doc = check_json("main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("semantic_validation",
                          doc["checks_skipped"])
            self.assertIs(doc["summary"]["at_least"], True)
            self.assertEqual(
                self._codes(doc["diagnostics"]),
                ["ONX-E2002", "ONX-E5004", "ONX-W8003"])
        # LSP: opening main alone declares the
        # incompleteness on both published files; opening
        # helper (before or after) changes nothing, and
        # closing helper leaves main's declaration whole.
        for events in (
                [("open", "main.onx")],
                [("open", "main.onx"), ("open", "helper.onx")],
                [("open", "helper.onx"), ("open", "main.onx")],
                [("open", "main.onx"), ("open", "helper.onx"),
                 ("close", "helper.onx")]):
            with self.subTest(events=events), \
                    tempfile.TemporaryDirectory() as tmp:
                published = self._lsp_events(
                    tmp, files, events)
                self.assertEqual(
                    self._codes(published["main.onx"]),
                    ["ONX-E5004", "ONX-W8003"],
                    published["main.onx"])
                self.assertEqual(
                    self._codes(published["helper.onx"]),
                    ["ONX-E2002", "ONX-W8003"],
                    published["helper.onx"])
                for name in ("main.onx", "helper.onx"):
                    notice = [d for d in published[name]
                              if d["code"] == "ONX-W8003"][0]
                    self.assertEqual(
                        notice["data"]["dropped"], 0)
                    self.assertIs(
                        notice["data"]["at_least"], True)
                    self.assertIn("may be incomplete",
                                  notice["message"])

    def test_semantic_skipped_controls_no_skip(self):
        # Imported ui, no structural escape: semantic
        # validation runs, the importer's own missing
        # name is collected beside the one E5004, and no
        # skip is declared in check or LSP.
        helper_ui = (
            "def f() -> int:\n    return 1\n"
            "ui App:\n    column:\n"
            '        text f"{miss_helper}"\n')
        files = {"helper.onx": helper_ui,
                 "main.onx": self.MAIN_UI}
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json("main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                self._codes(doc["diagnostics"]),
                ["ONX-E2001", "ONX-E5004"],
                doc["diagnostics"])
            self.assertTrue(any(
                "miss_a" in d["message"]["en"]
                for d in doc["diagnostics"]))
            self.assertNotIn("semantic_validation",
                             doc["checks_skipped"])
            self.assertFalse(doc["summary"].get("at_least"))
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_events(
                tmp, files, [("open", "main.onx")])
            self.assertEqual(
                self._codes(published["main.onx"]),
                ["ONX-E2001", "ONX-E5004"],
                published["main.onx"])
            self.assertEqual(published["helper.onx"], [])
        # Duplicate definition with no ui anywhere: the
        # declared structural pattern, no semantic skip
        # invented.
        files = {
            "helper.onx": ("def f() -> int:\n    return 1\n"
                           "def f() -> int:\n    return 2\n"),
            "main.onx": self.MAIN_UI,
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            proc, doc = check_json("main.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                self._codes(doc["diagnostics"]),
                ["ONX-E2002"], doc["diagnostics"])
            self.assertNotIn("semantic_validation",
                             doc["checks_skipped"])
            self.assertFalse(doc["summary"].get("at_least"))
        with tempfile.TemporaryDirectory() as tmp:
            published = self._lsp_events(
                tmp, files, [("open", "main.onx")])
            self.assertEqual(
                self._codes(published["helper.onx"]),
                ["ONX-E2002"], published["helper.onx"])
            self.assertEqual(published["main.onx"], [])

    def test_counterexample_caller_callee_name_collision(self):
        cases = (
            # Shared name: the caller's value is labelled
            # with its function, f's own n=-1 shown.
            ("def f(n: int, m: int) -> int:\n"
             "    requires n >= 0\n    return n + m\n"
             "def g(n: int) -> int:\n"
             "    return f(0 - 1, n * n)\nprint(g(1))\n",
             "counterexample: g.n=0, n=-1, m=0"),
            # No shared name: unchanged wording.
            ("def f(n: int, m: int) -> int:\n"
             "    requires n >= 0\n    return n + m\n"
             "def g(x: int) -> int:\n"
             "    return f(0 - 1, x * x)\nprint(g(1))\n",
             "counterexample: x=0, n=-1, m=0"),
            # The caller's n alone used to stand for both.
            ("def f(n: int) -> int:\n"
             "    requires n >= 0\n    return n\n"
             "def g(n: int) -> int:\n"
             "    return f(n - 1)\nprint(g(1))\n",
             "counterexample: g.n=0, n=-1"),
        )
        for source, shown in cases:
            with self.subTest(shown=shown), \
                    tempfile.TemporaryDirectory() as tmp:
                write(tmp, "m.onx", source)
                proc, doc = check_json("m.onx", cwd=tmp)
                self.assertEqual(proc.returncode, 1,
                                 proc.stderr)
                self.assertEqual(len(doc["diagnostics"]), 1)
                self.assertIn(
                    shown,
                    doc["diagnostics"][0]["message"]["en"])



class Review51ConcurrentArrivalTest(unittest.TestCase):
    """Arrivals during check must not be blessed.

    The per-entry snapshots bind files that were read;
    they cannot see a file that arrives after the
    directory walk.  Each case mutates the tree after
    the first entry has been checked (deterministic
    stand-in for a writer racing a seconds-long check)
    and requires an explicit stale refusal, never
    "check ok" beside the unjudged arrival.  Controls
    without the mutation stay clean.
    """

    def _run_mutating(self, target, mutate):
        real = onyx_module._check_one_entry
        done = []

        def wrapper(path, fast, package_modules=None):
            result = real(path, fast,
                          package_modules=package_modules)
            if not done:
                done.append(True)
                mutate()
            return result

        sink = {"diagnostics": [], "contracts": None,
                "path": target}
        saved = onyx_module._diag_sink
        onyx_module._diag_sink = sink
        stdout, stderr = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(
                    onyx_module, "_check_one_entry",
                    wrapper), \
                    contextlib.redirect_stdout(stdout), \
                    contextlib.redirect_stderr(stderr):
                rc = onyx_module.cmd_check(target)
        finally:
            onyx_module._diag_sink = saved
        return rc, sink, stdout.getvalue(), stderr.getvalue()

    def _assert_stale(self, target, mutate):
        rc, sink, stdout, stderr = self._run_mutating(
            target, mutate)
        self.assertEqual(rc, 1, stdout + stderr)
        self.assertNotIn("check ok", stdout)
        self.assertIn("changed during check", stderr)
        self.assertEqual(
            [diag.code for diag in sink["diagnostics"]],
            ["ONX-E7402"])

    def test_broken_file_arriving_in_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> int:\n    return 0\n")
            proj = os.path.join(tmp, "proj")
            self._assert_stale(proj, lambda: write(
                tmp, "proj/zzz_new.onx",
                "def g() -> int:\n"
                "    return undefined_new\n"))

    def test_broken_symlink_arriving_in_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> int:\n    return 0\n")
            proj = os.path.join(tmp, "proj")
            self._assert_stale(proj, lambda: os.symlink(
                "/nonexistent-onyx-check-target",
                os.path.join(proj, "zzz_link.onx")))

    def test_nested_project_arriving_in_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> int:\n    return 0\n")
            proj = os.path.join(tmp, "proj")

            def arrive():
                write(tmp, "proj/nested/onx.toml",
                      '[package]\nname = "nested"\n'
                      'version = "0.1.0"\nedition = 1\n')
                write(tmp, "proj/nested/bad.onx",
                      "def g() -> int:\n"
                      "    return undefined_nested\n")

            self._assert_stale(proj, arrive)

    def test_manifest_planted_beside_plain_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = write(tmp, "main.onx",
                         "def main() -> int:\n"
                         "    return 0\n")
            self._assert_stale(main, lambda: write(
                tmp, "onx.toml",
                '[package]\nname = "app"\n'
                'version = "0.1.0"\nedition = 1\n'))

    def test_import_shadow_sibling_arriving(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = write(
                tmp, "main.onx",
                "import helper\n\n"
                "def main() -> int:\n"
                "    return helper.value()\n")
            write(tmp, "helper.onyx",
                  "def value() -> int:\n    return 1\n")
            self._assert_stale(main, lambda: write(
                tmp, "helper.onx",
                "def value() -> int:\n"
                "    return undefined_shadow\n"))

    def test_arrival_json_envelope_agrees(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> int:\n    return 0\n")
            proj = os.path.join(tmp, "proj")
            real = onyx_module._check_one_entry
            done = []

            def wrapper(path, fast, package_modules=None):
                result = real(
                    path, fast,
                    package_modules=package_modules)
                if not done:
                    done.append(True)
                    write(tmp, "proj/zzz_new.onx",
                          "def g() -> int:\n"
                          "    return undefined_new\n")
                return result

            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.object(
                    onyx_module, "_check_one_entry",
                    wrapper), \
                    contextlib.redirect_stdout(stdout), \
                    contextlib.redirect_stderr(stderr):
                rc = onyx_module.main(
                    ["check", "--format", "json", proj])
            self.assertEqual(rc, 1, stderr.getvalue())
            doc = json.loads(stdout.getvalue())
            self.assertFalse(doc["ok"])
            self.assertEqual(
                [item["code"]
                 for item in doc["diagnostics"]],
                ["ONX-E7402"])
            self.assertEqual(doc["summary"]["errors"], 1)

    def test_no_arrival_control_stays_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "proj/main.onx",
                  "def main() -> int:\n    return 0\n")
            proj = os.path.join(tmp, "proj")
            rc, sink, stdout, stderr = self._run_mutating(
                proj, lambda: None)
            self.assertEqual(rc, 0, stdout + stderr)
            self.assertIn("check ok", stdout)
            self.assertEqual(sink["diagnostics"], [])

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

    def test_check_startup_loads_no_formatter_or_rules(self):
        # Run 90 check_timing: stdlib/nums.onx p95 346ms
        # over the 300ms target with the prover budget
        # exhausted, so startup overhead is the margin.
        # Importing the compiler must not load the
        # formatter (fmt only) or compile the diagnostics
        # classification rules (first error only).
        # Run 94 (nums p95 328ms): subprocess and secrets
        # (build/run/test only) are lazy too, and first
        # use still gets the real module.  The package
        # manager is lazy as well: a plain check with no
        # onx.toml beside the entry (stdlib/nums.onx,
        # the timing target itself) never loads it --
        # source fingerprints live in fingerprint.py.
        proc = subprocess.run(
            [sys.executable, "-c",
             "import sys, onyx, diagnostics;"
             "assert 'formatter' not in sys.modules;"
             "assert 'subprocess' not in sys.modules;"
             "assert 'secrets' not in sys.modules;"
             "assert 'packages' not in sys.modules;"
             "assert diagnostics._COMPILED is None;"
             "assert onyx.main(['check',"
             " 'stdlib/nums.onx']) == 0;"
             "assert 'packages' not in sys.modules;"
             "assert 'subprocess' not in sys.modules;"
             "assert onyx.formatter is not None;"
             "assert onyx.subprocess.PIPE is not None;"
             "assert 'subprocess' in sys.modules;"
             "assert len(onyx.secrets.token_hex(4)) == 8;"
             "assert onyx._packages.MAX_LOCK_BYTES > 0;"
             "assert 'packages' in sys.modules;"
             "assert diagnostics.classify("
             "'file not found: x') == 'ONX-E7001'"],
            cwd=ROOT, capture_output=True, text=True,
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)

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
