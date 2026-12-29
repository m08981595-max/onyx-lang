#!/usr/bin/env python3
"""Milestone-2 contract verification tests.

Every contract is proven (runtime check removed), unproven (runtime
check kept, reported), or broken (build fails with a verified
counterexample).  Proof accounts for i64 overflow.

Run:  python3 tests/test_verifier.py
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import onyx  # noqa: E402
import verifier  # noqa: E402

ONYX = os.path.join(ROOT, "onyx.py")


def run_cli(args):
    return subprocess.run([sys.executable, ONYX] + args,
                          capture_output=True, text=True)


class VerifierTestCase(unittest.TestCase):
    def run_source(self, source, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prog.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            return run_cli(["run", path] + (extra or []))

    def build_source(self, source, extra=None):
        tmp = tempfile.mkdtemp(prefix="onyx-verifier-test-")
        self.addCleanup(lambda: __import__("shutil").rmtree(
            tmp, ignore_errors=True))
        path = os.path.join(tmp, "prog.onx")
        out = os.path.join(tmp, "prog")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        proc = run_cli(["build", path, "-o", out] + (extra or []))
        return proc, out

    def emit_rust(self, source, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prog.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            proc = run_cli(["emit-rust", path] + (extra or []))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout

    def report(self, source):
        return onyx.Compiler(source).contract_report


class TestSolver(unittest.TestCase):
    def test_integer_reasoning_not_just_rationals(self):
        # 2*x == 1 and 0 < x < 1 are rationally satisfiable but have
        # no integer solution; the solver must say unsat.
        bounds = {"x": (verifier.I64_MIN, verifier.I64_MAX)}
        two_x_eq_1 = verifier.f_and([
            verifier.atom_le(({ "x": 2}, 0), 1),
            verifier.atom_le(({"x": -2}, 0), -1)])
        self.assertEqual(verifier.solve(two_x_eq_1, bounds)[0], "unsat")
        between = verifier.f_and([
            verifier.atom_le(({"x": -1}, 0), -1),
            verifier.atom_le(({"x": 1}, 0), 0)])
        self.assertEqual(verifier.solve(between, bounds)[0], "unsat")

    def test_sat_model_really_satisfies(self):
        bounds = {"x": (verifier.I64_MIN, verifier.I64_MAX),
                  "y": (verifier.I64_MIN, verifier.I64_MAX)}
        formula = verifier.f_or([
            verifier.atom_le(({"x": 1, "y": 1}, 0), -5),
            verifier.atom_le(({"x": -1}, 0), -10)])
        status, model = verifier.solve(formula, bounds)
        self.assertEqual(status, "sat")
        self.assertTrue(verifier.formula_eval(formula, model))


class TestProven(VerifierTestCase):
    def test_simple_proven_and_check_removed_from_rust(self):
        source = (
            "def withdraw(balance: int, amount: int) -> int:\n"
            "    requires amount > 0\n"
            "    requires amount <= balance\n"
            "    ensures result >= 0\n"
            "    ensures result == balance - amount\n"
            "    return balance - amount\n"
            "print(withdraw(250, 70))\n")
        proc = self.run_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("withdraw ensures result >= 0 (line 4): proven",
                      proc.stdout)
        self.assertTrue(proc.stdout.endswith("180\n"), proc.stdout)
        rust = self.emit_rust(source)
        self.assertNotIn("contract violated", rust)

    def test_compound_proven_branches_locals_abs_min_max(self):
        source = (
            "def clamp(value: int, low: int, high: int) -> int:\n"
            "    requires low <= high\n"
            "    ensures result >= low\n"
            "    ensures result <= high\n"
            "    if value < low:\n"
            "        return low\n"
            "    if value > high:\n"
            "        return high\n"
            "    return value\n"
            "def score(n: int) -> int:\n"
            "    requires n >= -100\n"
            "    requires n <= 100\n"
            "    ensures result >= 0\n"
            "    ensures result <= 100\n"
            "    capped = min(abs(n), 100)\n"
            "    return max(capped, 0)\n"
            "print(clamp(120, 0, 100))\n"
            "print(score(-42))\n")
        report = "\n".join(self.report(source))
        self.assertNotIn("unproven", report)
        rust = self.emit_rust(source)
        self.assertNotIn("contract violated", rust)
        proc = self.run_source(source)
        self.assertTrue(proc.stdout.endswith("100\n42\n"), proc.stdout)

    def test_bool_and_divmod_floor_semantics_proven(self):
        source = (
            "def rem3(n: int) -> int:\n"
            "    requires n < 0\n"
            "    ensures result >= 0\n"
            "    ensures result < 3\n"
            "    return n % 3\n"
            "def half(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    ensures result >= 0\n"
            "    ensures result <= n\n"
            "    return n // 2\n"
            "def both(a: bool, b: bool) -> bool:\n"
            "    ensures result == (a and b)\n"
            "    return a and b\n"
            "def negate(b: bool) -> bool:\n"
            "    ensures result != b\n"
            "    return not b\n"
            "print(rem3(-7))\n"
            "print(half(7))\n"
            "print(both(True, False))\n"
            "print(negate(True))\n")
        report = "\n".join(self.report(source))
        self.assertNotIn("unproven", report, report)
        proc = self.run_source(source)
        self.assertTrue(proc.stdout.endswith("2\n3\nFalse\nFalse\n"),
                        proc.stdout)

    def test_integer_parity_proven_when_bounded(self):
        source = (
            "def even(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    requires n <= 100\n"
            "    ensures result != 1\n"
            "    ensures result >= 0\n"
            "    return 2 * n\n"
            "print(even(21))\n")
        report = "\n".join(self.report(source))
        self.assertNotIn("unproven", report, report)

    def test_requires_proven_from_branch_and_caller_requires(self):
        source = (
            "def f(n: int) -> int:\n"
            "    requires n > 0\n"
            "    return n\n"
            "def g(x: int) -> int:\n"
            "    if x > 0:\n"
            "        return f(x)\n"
            "    return 0\n"
            "def h(y: int) -> int:\n"
            "    requires y > 0\n"
            "    return f(y)\n"
            "print(g(-1))\n"
            "print(h(3))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires n > 0 (line 2): proven", report)
        self.assertIn("h requires y > 0 (line 9): proven", report)

    def test_requires_proven_through_callee_ensures(self):
        source = (
            "def clamp(value: int, low: int, high: int) -> int:\n"
            "    requires low <= high\n"
            "    ensures result >= low\n"
            "    ensures result <= high\n"
            "    if value < low:\n"
            "        return low\n"
            "    if value > high:\n"
            "        return high\n"
            "    return value\n"
            "def nonneg(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    return n\n"
            "def apply_it(v: int) -> int:\n"
            "    y = clamp(v, 0, 10)\n"
            "    return nonneg(y)\n"
            "print(apply_it(-5))\n")
        report = "\n".join(self.report(source))
        self.assertIn("nonneg requires n >= 0", report)
        self.assertNotIn("unproven", report, report)


class TestBroken(VerifierTestCase):
    def test_broken_ensures_counterexample_is_real_and_no_output(self):
        source = (
            "def broken(n: int) -> int:\n"
            "    requires n >= 10\n"
            "    ensures result > 100\n"
            "    return n\n"
            "print(broken(10))\n")
        proc, out = self.build_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(os.path.exists(out))
        self.assertIn("line 3: contract broken: ensures result > 100",
                      proc.stderr)
        match = re.search(r"counterexample: n=(\d+)", proc.stderr)
        self.assertIsNotNone(match, proc.stderr)
        n = int(match.group(1))
        # The counterexample really violates the contract when run:
        # the same function without the contract returns n <= 100.
        self.assertGreaterEqual(n, 10)
        check = self.run_source(
            "def broken(n: int) -> int:\n"
            "    return n\n"
            f"print(broken({n}))\n")
        self.assertTrue(check.stdout.endswith(f"{n}\n"), check.stdout)
        self.assertLessEqual(n, 100)

    def test_broken_requires_at_call_site(self):
        proc = self.run_source(
            "def f(n: int) -> int:\n"
            "    requires n > 0\n"
            "    return n\n"
            "print(f(-1))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("line 2: contract broken: requires n > 0",
                      proc.stderr)
        self.assertIn("call at line 4", proc.stderr)
        self.assertIn("n=-1", proc.stderr)

    def test_forwarding_without_requires_is_broken_modularly(self):
        # g can be called with x <= 0, so f's requires is not
        # guaranteed at the call inside g: broken, with x as the
        # counterexample, even though this program calls g(5).
        proc = self.run_source(
            "def f(n: int) -> int:\n"
            "    requires n > 0\n"
            "    return n\n"
            "def g(x: int) -> int:\n"
            "    return f(x)\n"
            "print(g(5))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract broken: requires n > 0", proc.stderr)
        self.assertIn("x=0", proc.stderr)


class TestOverflow(VerifierTestCase):
    def test_overflow_prevents_false_proof(self):
        # ensures result > x with return x + 1 looks true on
        # unbounded integers, but at i64::MAX the addition overflows:
        # unproven, runtime check kept, never claimed proven.
        source = (
            "def inc(x: int) -> int:\n"
            "    ensures result > x\n"
            "    return x + 1\n"
            "print(inc(41))\n")
        report = "\n".join(self.report(source))
        self.assertIn("unproven (overflow is possible", report)
        rust = self.emit_rust(source)
        self.assertIn("contract violated: ensures result > x", rust)
        proc = self.run_source(source)
        self.assertTrue(proc.stdout.endswith("42\n"), proc.stdout)
        # At i64::MAX it fails loudly with overflow, not silently.
        proc = self.run_source(source.replace("inc(41)",
                                              "inc(9223372036854775807)"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("overflow", proc.stderr)

    def test_bounded_version_is_proven(self):
        source = (
            "def inc(x: int) -> int:\n"
            "    requires x < 9223372036854775807\n"
            "    ensures result > x\n"
            "    ensures result == x + 1\n"
            "    return x + 1\n"
            "print(inc(41))\n")
        report = "\n".join(self.report(source))
        self.assertNotIn("unproven", report, report)
        self.assertNotIn("contract violated", self.emit_rust(source))

    def test_unchecked_overflow_keeps_proven_check(self):
        source = (
            "def inc(x: int) -> int:\n"
            "    requires x < 9223372036854775807\n"
            "    ensures result > x\n"
            "    return x + 1\n"
            "print(inc(41))\n")
        self.assertNotIn("contract violated", self.emit_rust(source))
        rust = self.emit_rust(source, extra=["--unchecked-overflow"])
        self.assertIn("contract violated: ensures result > x", rust)


class TestUnproven(VerifierTestCase):
    def test_out_of_scope_stays_runtime_and_is_reported(self):
        source = (
            "def square(n: int) -> int:\n"
            "    ensures result >= 0\n"
            "    return n * n\n"
            "def total(xs: list[int]) -> int:\n"
            "    requires len(xs) > 0\n"
            "    return len(xs)\n"
            "def looped(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    ensures result >= 0\n"
            "    total2 = 0\n"
            "    i = 0\n"
            "    while i < n:\n"
            "        total2 += 1\n"
            "        i += 1\n"
            "    return total2\n"
            "print(square(3))\n"
            "print(total([1, 2]))\n"
            "print(looped(3))\n")
        report = "\n".join(self.report(source))
        self.assertIn("square ensures result >= 0 (line 2): unproven",
                      report)
        self.assertIn("total requires len(xs) > 0 (line 5): unproven",
                      report)
        self.assertIn("looped ensures result >= 0 (line 9): unproven",
                      report)
        rust = self.emit_rust(source)
        self.assertIn("contract violated: ensures result >= 0", rust)
        self.assertIn("contract violated: requires len(xs) > 0", rust)
        proc = self.run_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("9\n2\n3\n"), proc.stdout)

    def test_unproven_requires_still_fails_at_runtime(self):
        # Call inside a loop: not proven, not declared broken; the
        # runtime check remains and catches the bad value.
        proc = self.run_source(
            "def f(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    return n\n"
            "xs = [3, -1]\n"
            "for v in xs:\n"
            "    print(f(v))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract violated: requires n >= 0", proc.stderr)
        self.assertIn("unproven (call inside a loop)", proc.stdout)

    def test_unproven_ensures_still_fails_at_runtime(self):
        proc = self.run_source(
            "def f(n: int) -> int:\n"
            "    ensures result >= 0\n"
            "    total = n\n"
            "    i = 0\n"
            "    while i < 1:\n"
            "        i += 1\n"
            "    return total\n"
            "print(f(-5))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract violated: ensures result >= 0",
                      proc.stderr)


class TestReportAndUi(VerifierTestCase):
    def test_build_report_and_quiet_stdout_is_exact(self):
        source = (
            "def inc(x: int) -> int:\n"
            "    requires x >= 0\n"
            "    requires x < 100\n"
            "    ensures result == x + 1\n"
            "    return x + 1\n"
            "print(inc(41))\n")
        proc, _out = self.build_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("contract report:", proc.stdout)
        self.assertIn("inc ensures result == x + 1 (line 4): proven",
                      proc.stdout)
        quiet = self.run_source(source, extra=["--quiet"])
        self.assertEqual(quiet.stdout, "42\n")

    def test_proven_contract_check_removed_from_js(self):
        source = (
            "def inc(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    requires n < 100\n"
            "    ensures result == n + 1\n"
            "    return n + 1\n"
            "\n"
            "ui App:\n"
            "    window title=\"t\"\n"
            "    state count = 0\n"
            "    column:\n"
            "        text f\"{count}\"\n"
            "        button \"go\" on_click=go\n"
            "    action go:\n"
            "        count = inc(41)\n")
        compiler = onyx.Compiler(source)
        html = onyx.generate_ui_html(compiler)
        self.assertNotIn("contract violated", html)
        report = "\n".join(compiler.contract_report)
        self.assertNotIn("unproven", report, report)

    def test_unproven_contract_check_kept_in_js(self):
        with open(os.path.join(ROOT, "examples", "counter.onx"),
                  encoding="utf-8") as f:
            source = f.read()
        compiler = onyx.Compiler(source)
        html = onyx.generate_ui_html(compiler)
        self.assertIn("contract violated: requires n >= 0", html)
        self.assertIn("contract violated: ensures result == n + 1", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
