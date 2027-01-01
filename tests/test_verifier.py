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

    def test_integer_fm_and_fractional_atoms_stay_exact(self):
        # Run 94: integral constraints eliminate in plain
        # ints (only model bounds divide, as Fractions);
        # a genuinely fractional coefficient still rides
        # as a Fraction.  Both must decide exactly --
        # never through float division.
        from fractions import Fraction
        bounds = {"x": (verifier.I64_MIN, verifier.I64_MAX),
                  "y": (verifier.I64_MIN, verifier.I64_MAX)}
        # x + y <= 3 and x - y <= 1 give 2x <= 4: the
        # vertex (2, 1) is the largest x, so x >= 2 is
        # sat and x >= 3 is unsat.
        base = [
            verifier.atom_le(({"x": 1, "y": 1}, 0), 3),
            verifier.atom_le(({"x": 1, "y": -1}, 0), 1)]
        status, model = verifier.solve(verifier.f_and(
            base + [verifier.atom_le(({"x": -1}, 0), -2)]),
            bounds)
        self.assertEqual(status, "sat")
        self.assertEqual(model["x"], 2)
        self.assertEqual(
            verifier.solve(verifier.f_and(
                base + [verifier.atom_le(({"x": -1}, 0), -3)]),
                bounds)[0], "unsat")
        # (1/2)x <= 1 with x >= 3 is unsat; x >= 2 sat
        # with a model that really satisfies it.
        half = ("le", {"x": Fraction(1, 2)}, Fraction(1))
        self.assertEqual(
            verifier.solve(verifier.f_and([
                half, verifier.atom_le(({"x": -1}, 0), -3)]),
                bounds)[0], "unsat")
        status, model = verifier.solve(verifier.f_and([
            half, verifier.atom_le(({"x": -1}, 0), -2)]),
            bounds)
        self.assertEqual(status, "sat")
        self.assertEqual(model["x"], 2)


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
        # No upper bound on n, so ensures result == n + 1 is
        # unproven (overflow is possible for some input satisfying
        # requires) and its runtime check must stay in the JS,
        # next to the unproven requires check.  This used to read
        # examples/counter.onx, but counter gained the JS-exact
        # bound requires n < 9007199254740991 (2026-12-31), which
        # makes its ensures proven and its check correctly
        # deleted -- the stale premise failed Windows CI run 85
        # (step 8, test_verifier.py) and locally alike.
        source = (
            "def inc(n: int) -> int:\n"
            "    requires n >= 0\n"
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
            "        count = inc(count)\n")
        compiler = onyx.Compiler(source)
        html = onyx.generate_ui_html(compiler)
        self.assertIn("contract violated: requires n >= 0", html)
        self.assertIn("contract violated: ensures result == n + 1",
                      html)
        report = "\n".join(compiler.contract_report)
        self.assertIn("inc ensures result == n + 1 (line 3): "
                      "unproven", report)
        # The counter example itself, permanent case for the
        # other side: with the 2^53 bound its ensures is proven,
        # so only the two requires checks remain in its JS.
        with open(os.path.join(ROOT, "examples", "counter.onx"),
                  encoding="utf-8") as f:
            counter = f.read()
        compiler = onyx.Compiler(counter)
        html = onyx.generate_ui_html(compiler)
        self.assertIn("contract violated: requires n >= 0", html)
        self.assertIn("contract violated: requires "
                      "n < 9007199254740991", html)
        self.assertNotIn("contract violated: ensures", html)


class TestMilestone2ReviewBreaks(VerifierTestCase):
    """Permanent cases for the independent milestone-2 review."""

    # 1) Phantom broken: execution never reaches the call.
    def test_unmentioned_arg_failure_is_not_broken(self):
        # g(y) requires y == 0 and calls f(-1, 10 // y): the
        # division fails before the call in every valid execution,
        # so f's requires must not be declared broken.
        source = (
            "def f(a: int, b: int) -> int:\n"
            "    requires a > 0\n"
            "    return a\n"
            "def g(y: int) -> int:\n"
            "    requires y == 0\n"
            "    return f(-1, 10 // y)\n"
            "print(g(0))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires a > 0 (line 2): unproven", report)
        self.assertIn("not reachable", report)
        proc = self.run_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract broken", proc.stderr)
        self.assertIn("division by zero", proc.stderr)

    def test_preceding_sibling_failure_is_not_broken(self):
        source = (
            "def f(a: int) -> int:\n"
            "    requires a > 0\n"
            "    return a\n"
            "def g(y: int) -> int:\n"
            "    requires y == 0\n"
            "    return (10 // y) + f(-1)\n"
            "print(g(0))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires a > 0 (line 2): unproven", report)
        self.assertIn("not reachable", report)
        proc = self.run_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract broken", proc.stderr)

    def test_overflowing_unmentioned_arg_is_not_broken(self):
        # Variable overflow in an unmentioned argument.
        source = (
            "def f(a: int, b: int) -> int:\n"
            "    requires a > 0\n"
            "    return a\n"
            "def g(y: int) -> int:\n"
            "    requires y == 9223372036854775807\n"
            "    return f(-1, y + 1)\n"
            "print(g(9223372036854775807))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires a > 0 (line 2): unproven", report)
        proc = self.run_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract broken", proc.stderr)
        self.assertIn("overflow", proc.stderr)
        # Constant overflow variant: explicit rejection, not broken.
        const_source = (
            "def f(a: int, b: int) -> int:\n"
            "    requires a > 0\n"
            "    return a\n"
            "def g(y: int) -> int:\n"
            "    return f(-1, 9223372036854775807 + 1)\n"
            "print(g(0))\n")
        report = "\n".join(self.report(const_source))
        self.assertIn("f requires a > 0 (line 2): unproven", report)
        proc = self.run_source(const_source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract broken", proc.stderr)
        self.assertIn("constant integer overflow", proc.stderr)

    def test_reachable_call_is_still_broken(self):
        # Positive control: when the preceding evaluation really
        # succeeds, the same shapes are still broken, with a
        # counterexample validated by executing the caller.
        for source in (
                "def f(a: int, b: int) -> int:\n"
                "    requires a > 0\n"
                "    return a\n"
                "def g(y: int) -> int:\n"
                "    requires y > 0\n"
                "    return f(-1, 10 // y)\n"
                "print(g(1))\n",
                "def f(a: int) -> int:\n"
                "    requires a > 0\n"
                "    return a\n"
                "def g(y: int) -> int:\n"
                "    requires y > 0\n"
                "    return (10 // y) + f(-1)\n"
                "print(g(1))\n"):
            proc = self.run_source(source)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("contract broken: requires a > 0", proc.stderr)

    # 2) def main() with a contract must not crash the compiler.
    def test_main_with_requires_and_ensures(self):
        proc = self.run_source(
            "def main() -> int:\n"
            "    requires True\n"
            "    print(1)\n"
            "    return 0\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("main requires True (line 2): proven", proc.stdout)
        self.assertTrue(proc.stdout.endswith("1\n"), proc.stdout)
        report = "\n".join(self.report(
            "def main() -> int:\n"
            "    ensures result == 0\n"
            "    return 0\n"))
        self.assertIn("main ensures result == 0 (line 2): proven", report)

    def test_main_with_false_requires_is_broken_not_a_crash(self):
        proc = self.run_source(
            "def main() -> int:\n"
            "    requires False\n"
            "    print(1)\n"
            "    return 0\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract broken: requires False", proc.stderr)
        self.assertIn("no arguments", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("TypeError", proc.stderr)

    # 3) Constant folding is size-capped before the arithmetic.
    def test_power_tower_does_not_hang(self):
        import time
        tower = "2"
        for _ in range(6):
            tower = f"({tower} ** 64)"
        for source in (
                f"def f(x: int) -> int:\n"
                f"    ensures result == {tower}\n"
                f"    return x\n"
                f"print(f(1))\n",
                f"def f(x: int) -> int:\n"
                f"    ensures result > 0\n"
                f"    return {tower}\n"
                f"print(f(1))\n",
                # Multiplication / addition towers are capped too.
                "def f(x: int) -> int:\n"
                "    ensures result == ((2 ** 64) * (2 ** 64)) + "
                "((2 ** 64) * (2 ** 64))\n"
                "    return x\n"
                "print(f(1))\n"):
            start = time.monotonic()
            report = "\n".join(self.report(source))
            self.assertLess(time.monotonic() - start, 5)
            self.assertIn("unproven", report)
            proc = self.run_source(source)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("constant integer overflow", proc.stderr)
        # Without a contract the same tower is rejected explicitly
        # and immediately, as before.
        start = time.monotonic()
        proc = self.run_source(
            f"def f(x: int) -> int:\n"
            f"    return {tower}\n"
            f"print(f(1))\n")
        self.assertLess(time.monotonic() - start, 10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("constant integer overflow", proc.stderr)

    # 4) One total prover budget per build.
    def test_total_time_budget_caps_many_hard_contracts(self):
        import random
        import time
        from unittest import mock
        rng = random.Random(1)
        parts = []
        for fi in range(4):
            coeffs = [rng.randint(1, 100000) for _ in range(16)]
            target = sum(coeffs) // 2
            params = ", ".join(f"x{i}: int" for i in range(16))
            expr = " + ".join(f"{c} * x{i}"
                               for i, c in enumerate(coeffs))
            req = "\n".join(
                f"    requires x{i} >= 0\n    requires x{i} <= 1"
                for i in range(16))
            parts.append(
                f"def f{fi}({params}) -> int:\n{req}\n"
                f"    ensures result != {target}\n"
                f"    return {expr}\n")
        parts.append("print(1)\n")
        source = "".join(parts)
        with mock.patch.object(verifier, "_TOTAL_TIME_BUDGET", 1.5):
            start = time.monotonic()
            report = "\n".join(self.report(source))
            elapsed = time.monotonic() - start
        # Four subset-sum contracts at ~2s each would accumulate
        # linearly without the total budget.
        self.assertLess(elapsed, 7)
        self.assertIn("prover time budget for this build exceeded",
                      report)
        self.assertIn("unproven", report)

    # 5) Parenthesized contract conditions are contracts.
    def test_parenthesized_contract_condition(self):
        source = (
            "def f(a: int, b: int) -> int:\n"
            "    requires a < b\n"
            "    ensures (a) < b\n"
            "    return a\n"
            "def g(x: int) -> int:\n"
            "    requires (x > 0)\n"
            "    ensures (result) > 0\n"
            "    return x\n"
            "print(f(1, 2))\n"
            "print(g(3))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f ensures (a) < b (line 3): proven", report)
        self.assertIn("g requires (x > 0) (line 6): proven", report)
        self.assertNotIn("unproven", report, report)
        proc = self.run_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("1\n3\n"), proc.stdout)

    # 6) No proven report before a later generation rejection.
    def test_no_report_when_ui_generation_rejects(self):
        source = (
            "def inc(x: int) -> int:\n"
            "    requires x >= 0\n"
            "    requires x < 100\n"
            "    ensures result == x + 1\n"
            "    return x + 1\n"
            "\n"
            "ui App:\n"
            "    window title=\"t\"\n"
            "    state count = 0\n"
            "    column:\n"
            "        text f\"{count}\"\n"
            "        button \"go\" on_click=go\n"
            "    action go:\n"
            "        i = 0\n"
            "        while i < 2:\n"
            "            count = other = inc(count)\n"
            "            i += 1\n")
        proc, out = self.build_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract report", proc.stdout)
        self.assertNotIn("proven", proc.stdout)
        self.assertIn("only simple assignment", proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_no_report_when_embedded_tests_fail(self):
        source = (
            "def inc(x: int) -> int:\n"
            "    requires x >= 0\n"
            "    requires x < 100\n"
            "    ensures result == x + 1\n"
            "    return x + 1\n"
            "test \"deliberately wrong\":\n"
            "    assert inc(1) == 3\n"
            "print(inc(1))\n")
        proc, out = self.build_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("contract report", proc.stdout)
        self.assertNotIn("proven", proc.stdout)
        self.assertFalse(os.path.exists(out))


class TestMilestone2SecondReviewBreaks(VerifierTestCase):
    """Permanent cases for the second independent milestone-2 review.

    The fatal break: a conditional expression whose condition
    contains a user call (``x = 1 if f(-1) > 0 else 2`` with a
    ``requires`` anywhere in the file) crashed the verifier with a
    raw TypeError, because the condition's unknown safety (None)
    reached ``f_and`` unchecked in int_expr/bool_expr.  Unknown
    safety must degrade to declared unproven -- never a crash,
    never a false proof -- while a call that itself exactly
    violates its requires is still broken with a counterexample.
    """

    F = ("def f(n: int) -> int:\n"
         "    requires n > 0\n"
         "    return n\n")

    def assert_no_crash(self, proc):
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("TypeError", proc.stderr)

    def test_conditional_condition_call_variants(self):
        # (source, expected report fragment, expected last stdout)
        ok_variants = {
            "int ifexp, valid call": (
                self.F + "x = 1 if f(1) > 0 else 2\nprint(x)\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "call without contract, requires elsewhere": (
                self.F
                + "def g(n: int) -> int:\n    return n + 1\n"
                + "x = 1 if g(1) > 0 else 2\nprint(x)\n",
                "f requires n > 0 (line 2):", "1\n"),
            "bool ifexp": (
                self.F + "b = True if f(1) > 0 else False\nprint(b)\n",
                "f requires n > 0 (line 2): proven", "True\n"),
            "inside print": (
                self.F + "print(1 if f(1) > 0 else 2)\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "inside function": (
                self.F
                + "def h() -> int:\n"
                + "    x = 1 if f(1) > 0 else 2\n    return x\n"
                + "print(h())\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "inside embedded test": (
                self.F
                + "test \"t\":\n"
                + "    x = 1 if f(1) > 0 else 2\n    assert x == 1\n"
                + "print(7)\n",
                "f requires n > 0 (line 2): proven", "7\n"),
            "nested conditional": (
                self.F
                + "x = (1 if f(1) > 0 else 2) if f(2) > 0 else 3\n"
                + "print(x)\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "min() in condition": (
                self.F + "x = 1 if min(f(1), 2) > 0 else 2\nprint(x)\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "and in condition": (
                self.F
                + "x = 1 if f(1) > 0 and True else 2\nprint(x)\n",
                "f requires n > 0 (line 2): proven", "1\n"),
            "bool-returning call as condition": (
                "def fb(n: int) -> bool:\n"
                "    requires n > 0\n"
                "    return n > 1\n"
                "x = 1 if fb(2) else 2\nprint(x)\n",
                "fb requires n > 0 (line 2): proven", "1\n"),
            "short-circuited call is unproven, not broken": (
                self.F
                + "x = 1 if True or f(-1) > 0 else 2\nprint(x)\n",
                "f requires n > 0 (line 2): unproven", "1\n"),
        }
        for name, (source, fragment, tail) in ok_variants.items():
            with self.subTest(variant=name):
                report = "\n".join(self.report(source))
                self.assertIn(fragment, report)
                proc = self.run_source(source)
                self.assert_no_crash(proc)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(proc.stdout.endswith(tail), proc.stdout)

    def test_conditional_condition_violating_call_is_broken(self):
        # The call in the condition itself violates requires in an
        # exact context: broken with a verified counterexample,
        # not a crash and not quietly unproven.
        broken_variants = {
            "int ifexp": self.F + "x = 1 if f(-1) > 0 else 2\nprint(x)\n",
            "bool ifexp": self.F
            + "b = True if f(-1) > 0 else False\nprint(b)\n",
            "inside print": self.F + "print(1 if f(-1) > 0 else 2)\n",
            "inside function": self.F
            + "def h() -> int:\n"
            + "    x = 1 if f(-1) > 0 else 2\n    return x\n"
            + "print(h())\n",
            "nested conditional": self.F
            + "x = (1 if f(1) > 0 else 2) if f(-2) > 0 else 3\nprint(x)\n",
            "min() in condition": self.F
            + "x = 1 if min(f(-1), 2) > 0 else 2\nprint(x)\n",
            "and in condition": self.F
            + "x = 1 if f(-1) > 0 and True else 2\nprint(x)\n",
        }
        for name, source in broken_variants.items():
            with self.subTest(variant=name):
                proc = self.run_source(source)
                self.assert_no_crash(proc)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("contract broken: requires n > 0",
                              proc.stderr)

    def test_ensures_body_and_condition_with_conditional_call(self):
        # Body returns a conditional whose condition calls f: the
        # ensures is unproven (call inside a verified body), f's
        # requires is proven from h's own requires, program runs.
        source = (
            self.F
            + "def h(n: int) -> int:\n"
            + "    requires n > 0\n"
            + "    ensures result >= 0\n"
            + "    return 1 if f(n) > 0 else 2\n"
            + "print(h(1))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires n > 0 (line 2): proven", report)
        self.assertIn("h ensures result >= 0 (line 6): unproven", report)
        proc = self.run_source(source)
        self.assert_no_crash(proc)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("1\n"), proc.stdout)
        # The ensures condition itself contains the conditional call.
        source = (
            self.F
            + "def h(n: int) -> int:\n"
            + "    requires n > 0\n"
            + "    ensures (1 if f(n) > 0 else 2) >= 0\n"
            + "    return n\n"
            + "print(h(1))\n")
        report = "\n".join(self.report(source))
        self.assertIn("h ensures (1 if f(n) > 0 else 2) >= 0 "
                      "(line 6): unproven", report)
        proc = self.run_source(source)
        self.assert_no_crash(proc)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("1\n"), proc.stdout)

    def test_unknown_safety_is_declared_unproven_not_proven(self):
        # A preceding conditional-with-call makes the safety of the
        # context unknown: the later violating call must be declared
        # unproven with its runtime check kept (and the check really
        # fires), never proven and never declared broken.
        source = (
            self.F
            + "def g(n: int) -> int:\n    return n + 1\n"
            + "x = 1 if g(1) > 0 else 2\n"
            + "print(f(-1))\n")
        report = "\n".join(self.report(source))
        self.assertIn("f requires n > 0 (line 2): unproven", report)
        self.assertIn("runtime check kept", report)
        self.assertIn("contract violated: requires n > 0",
                      self.emit_rust(source))
        proc = self.run_source(source)
        self.assert_no_crash(proc)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract violated: requires n > 0", proc.stderr)
        self.assertNotIn("contract broken", proc.stderr)

    def test_conditional_call_in_ui_action(self):
        source = (
            self.F
            + "\nui App:\n"
            + "    window title=\"t\"\n"
            + "    state count = 0\n"
            + "    column:\n"
            + "        text f\"{count}\"\n"
            + "        button \"go\" on_click=go\n"
            + "    action go:\n"
            + "        count = 1 if f(count + 1) > 0 else 2\n")
        compiler = onyx.Compiler(source)
        report = "\n".join(compiler.contract_report)
        self.assertIn("f requires n > 0 (line 2): unproven", report)
        html = onyx.generate_ui_html(compiler)
        self.assertIn("contract violated: requires n > 0", html)

    def test_contract_fuzz_seeded_zero_crashes(self):
        # Permanent generated-program fuzz (contracts + calls +
        # conditionals), fixed seed; the full gate runs the tool
        # with a larger count.
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import fuzz_contracts
        result = fuzz_contracts.run(500, seed=20261229)
        self.assertEqual(result["count"], 500)
        self.assertEqual(result["crashes"], [],
                         result["crashes"][:1])

    # Secondary note: --unchecked-overflow on a ui file printed
    # "runtime check kept" while the JS removed the proven check.
    UI_PROVEN = (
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

    def test_unchecked_overflow_rejected_for_ui_files(self):
        proc, out = self.build_source(
            self.UI_PROVEN, extra=["--unchecked-overflow"])
        self.assert_no_crash(proc)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("--unchecked-overflow is not valid for ui files",
                      proc.stderr)
        self.assertNotIn("contract report", proc.stdout)
        self.assertNotIn("proven", proc.stdout)
        self.assertFalse(os.path.exists(out))

    def test_unchecked_overflow_js_keeps_proven_check(self):
        # Even constructed programmatically, the JS backend mirrors
        # Rust: in unchecked mode the proven check stays, matching
        # the report's "runtime check kept".
        compiler = onyx.Compiler(self.UI_PROVEN, overflow_checks=False)
        report = "\n".join(compiler.contract_report)
        self.assertIn("runtime check kept in --unchecked-overflow mode",
                      report)
        html = onyx.generate_ui_html(compiler)
        self.assertIn("contract violated: requires n >= 0", html)
        self.assertIn("contract violated: ensures result == n + 1", html)
        # And in safe mode the proven check is still removed.
        compiler = onyx.Compiler(self.UI_PROVEN)
        html = onyx.generate_ui_html(compiler)
        self.assertNotIn("contract violated", html)


class TestMilestone2ThirdReviewBreaks(VerifierTestCase):
    """Permanent cases for the third independent milestone-2 review.

    The break: exponential hang in translation.  A bool conditional
    nested in its own condition --
    ``ensures result == (p if (p if ... x > 0 ... else q) else q)``
    -- doubled its formula per level (the condition was mentioned
    positively and negated in the result, the safety and the
    definitions, and ``f_not`` traversed the whole copy), so depth
    14 took 11.56s, depth 16 took 23.98s and depth 18 hung past
    30s, outside the declared 10s build budget, because the
    deadline was only checked inside solve(), never during
    translation.  The same shape in the return body hung the same
    way.  Fix: any subformula a construction would mention more
    than once is shared through a fresh bool variable with one
    definition above a small threshold, and every translation
    entry point (int_expr/bool_expr/expr_safety and the
    formula-building sites around them) checks a formula-size cap,
    a total work cap and the build deadline, degrading to declared
    unproven (size/time reason, runtime check kept).  The time
    assertions below use a generous cap: they exist to catch a
    return of the exponential hang (depth 18 was >30s), not to
    benchmark the solver, whose own node/time budgets still bound
    each query inside the 10s build budget.
    """

    TIME_CAP = 20.0

    @staticmethod
    def nested_bool(depth):
        expr = "x > 0"
        for _ in range(depth):
            expr = f"(p if ({expr}) else q)"
        return expr

    def timed_report(self, source):
        import time
        start = time.monotonic()
        compiler = onyx.Compiler(source)
        elapsed = time.monotonic() - start
        self.assertLess(
            elapsed, self.TIME_CAP,
            f"compilation took {elapsed:.1f}s; the exponential "
            "translation hang is back")
        return "\n".join(compiler.contract_report)

    def assert_proven_or_declared_unproven(self, report, fragment):
        line = next(l for l in report.splitlines() if fragment in l)
        self.assertTrue(
            "proven — runtime check removed" in line
            or "unproven (" in line
            and "runtime check kept" in line,
            line)
        self.assertNotIn("broken", line)

    def test_nested_bool_conditional_depth24_ensures_and_body(self):
        nested = self.nested_bool(24)
        source = (
            "def f(p: bool, q: bool, x: int) -> bool:\n"
            f"    ensures result == {nested}\n"
            f"    return {nested}\n"
            "print(f(True, False, 1))\n")
        report = self.timed_report(source)
        self.assert_proven_or_declared_unproven(
            report, "f ensures result ==")

    def test_nested_bool_conditional_in_int_body(self):
        nested = self.nested_bool(18)
        source = (
            "def f(p: bool, q: bool, x: int) -> int:\n"
            "    ensures result >= 0\n"
            "    ensures result <= 1\n"
            f"    return 1 if {nested} else 0\n"
            "print(f(True, False, 1))\n")
        report = self.timed_report(source)
        self.assert_proven_or_declared_unproven(
            report, "f ensures result >= 0")

    def test_small_conditional_still_proven(self):
        # No mass downgrade: the small shape proves exactly as
        # before, with its runtime check removed.
        nested = self.nested_bool(2)
        source = (
            "def f(p: bool, q: bool, x: int) -> bool:\n"
            f"    ensures result == {nested}\n"
            f"    return {nested}\n"
            "print(f(True, False, 1))\n")
        report = self.timed_report(source)
        self.assertIn("proven — runtime check removed", report)

    def test_other_duplication_shapes_do_not_hang(self):
        # Bool equality chain: equivalence mentions both sides
        # twice, so chaining it used to double per level.
        eq = "p"
        for _ in range(18):
            eq = f"({eq} == q)"
        # Bool local reused twice per assignment: the stored
        # formula used to double per assignment.
        env_lines = [
            "def f(p: bool, q: bool) -> bool:",
            "    ensures result == (p and q)",
            "    b0 = p and q"]
        for i in range(1, 19):
            env_lines.append(f"    b{i} = b{i - 1} and b{i - 1}")
        env_lines += ["    return b18", "print(f(True, True))"]
        # Long and-chain: the short-circuit reachability guard is
        # mentioned for every later operand.
        chain = " and ".join(["p"] * 50)
        # abs/min/max/divmod nesting (fresh-variable results) and
        # coefficient doubling through assignments.
        abs_expr = "x"
        for _ in range(12):
            abs_expr = f"abs({abs_expr})"
        minmax_expr = "x"
        for i in range(12):
            minmax_expr = (f"min(x, max(x, {minmax_expr}))" if i % 2
                           else f"max(x, min(x, {minmax_expr}))")
        divmod_expr = "x"
        for _ in range(12):
            divmod_expr = f"({divmod_expr} // 2)"
        coeff_lines = [
            "def f(x: int) -> int:",
            "    requires x >= 0",
            "    requires x <= 1",
            "    ensures result >= 0",
            "    a0 = x"]
        for i in range(1, 40):
            coeff_lines.append(f"    a{i} = a{i - 1} + a{i - 1}")
        coeff_lines += ["    return a39", "print(f(1))"]
        shapes = {
            "bool equality chain": (
                "def f(p: bool, q: bool) -> bool:\n"
                f"    ensures result == {eq}\n"
                f"    return {eq}\n"
                "print(f(True, True))\n",
                "f ensures result =="),
            "bool local reuse": (
                "\n".join(env_lines) + "\n",
                "f ensures result =="),
            "long and chain": (
                "def f(p: bool) -> bool:\n"
                f"    ensures result == ({chain})\n"
                f"    return {chain}\n"
                "print(f(True))\n",
                "f ensures result =="),
            "nested abs": (
                "def f(x: int) -> int:\n"
                "    requires x >= -100\n"
                "    ensures result >= 0\n"
                f"    return {abs_expr}\n"
                "print(f(-5))\n",
                "f ensures result >= 0"),
            "nested min/max": (
                "def f(x: int) -> int:\n"
                "    ensures result == x\n"
                f"    return {minmax_expr}\n"
                "print(f(5))\n",
                "f ensures result == x"),
            "nested divmod": (
                "def f(x: int) -> int:\n"
                f"    ensures result == {divmod_expr}\n"
                f"    return {divmod_expr}\n"
                "print(f(100))\n",
                "f ensures result =="),
            "coefficient doubling": (
                "\n".join(coeff_lines) + "\n",
                "f ensures result >= 0"),
        }
        for label, (source, fragment) in shapes.items():
            with self.subTest(shape=label):
                report = self.timed_report(source)
                self.assert_proven_or_declared_unproven(report, fragment)

    def test_call_ensures_inlining_chain_degrades_declared(self):
        # Each callee's ensures mentions the previous function
        # twice; inlining ensures per call site used to multiply
        # the translation work per level.  It now stops at the
        # declared size/work cap, with the reason in the report.
        lines = ["def f0(x: int) -> int:",
                 "    requires x >= 0",
                 "    ensures result >= 0",
                 "    return x"]
        for i in range(1, 21):
            lines += [f"def f{i}(x: int) -> int:",
                      "    requires x >= 0",
                      f"    ensures result >= 0 and f{i - 1}(x) >= 0"
                      f" and f{i - 1}(x) >= 0",
                      "    return x"]
        lines += ["y = f20(1)", "print(y)"]
        report = self.timed_report("\n".join(lines) + "\n")
        self.assertIn("prover size limit", report)
        self.assertIn("runtime check kept", report)

    def test_concrete_evaluation_is_single_pass(self):
        # Counterexample validation used to try int evaluation and
        # then bool evaluation, re-evaluating a nested conditional's
        # test on the second attempt -- doubling per level.  Depth
        # 60 must now evaluate in well under the generous cap.
        import time
        import frontend as ir
        source = ("def f(p: bool, q: bool, x: int) -> bool:\n"
                  f"    return {self.nested_bool(60)}\n")
        tree, _tests = ir.parse_module(source)
        return_node = tree.body[0].body[0]
        start = time.monotonic()
        value = verifier.concrete_bool(
            return_node.value, {"p": True, "q": False, "x": 1})
        elapsed = time.monotonic() - start
        self.assertTrue(value)
        self.assertLess(elapsed, 5.0)


class TestShortCircuitSiblingSafety(VerifierTestCase):
    """Adversarial review (2026-12-31): a preceding sibling's
    safety/definitions are assumed by a call's proven query, so
    they must only cover what really evaluates before the call.
    A short-circuited BoolOp operand that never evaluates used to
    prove the following call's requires falsely (check removed,
    violating call ran silently)."""

    K = ("def k(z: int) -> int:\n"
         "    requires z != 0\n"
         "    return z\n")

    def test_unevaluated_boolop_operand_safety_is_not_assumed(self):
        for label, expr in (
                ("or", "x == 0 or 10 // x > 1"),
                ("and", "x != 0 and 10 // x > 1"),
                ("nested-list", "[x == 0 or 10 // x > 1, k(x)]")):
            with self.subTest(shape=label):
                if label == "nested-list":
                    stmt = f"    print({expr})\n"
                else:
                    stmt = f"    print({expr}, k(x))\n"
                proc = self.run_source(
                    self.K
                    + "def h(x: int) -> int:\n"
                    + stmt
                    + "    return x\n"
                    + "print(h(0))\n")
                # x == 0 reaches k(x) by short-circuit: broken
                # with a verified counterexample, never proven.
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("contract broken: requires z != 0",
                              proc.stderr)
                self.assertIn("x=0", proc.stderr)

    def test_unevaluated_call_ensures_defs_do_not_leak(self):
        # The g(x) operand never evaluates at x == 0 (the first
        # operand decides the or); its inlined ensures definitions
        # must not prove k's requires in the following argument.
        source = (
            "def g(x: int) -> int:\n"
            "    requires x > 0\n"
            "    ensures result == x\n"
            "    ensures result > 0\n"
            "    return x\n"
            "def k(z: int) -> int:\n"
            "    requires z > 0\n"
            "    return z\n"
            "def h(x: int) -> int:\n"
            "    print(x <= 0 or len(\"a\") // x > 1 or g(x) > 0,"
            " k(x))\n"
            "    return x\n"
            "print(h(0))\n")
        report = "\n".join(self.report(source))
        self.assertIn("k requires z > 0", report)
        self.assertIn("runtime check kept", report)
        self.assertNotIn("k requires z > 0 (line 8): proven", report)
        proc = self.run_source(source)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("contract violated: requires z > 0",
                      proc.stderr + proc.stdout)

    def test_first_boolop_operand_safety_still_proves(self):
        # Positive control: the division is the first operand, so
        # it really evaluates before k(x) and its safety (x != 0)
        # legitimately proves the requires.
        source = (self.K
                  + "def h(x: int) -> int:\n"
                  + "    print(10 // x > 1 or x == 0, k(x))\n"
                  + "    return x\n"
                  + "print(h(5))\n")
        report = "\n".join(self.report(source))
        self.assertIn("k requires z != 0 (line 2): proven", report)
        proc = self.run_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("True 5\n5\n"),
                        proc.stdout)

    def test_dict_literal_evaluation_order(self):
        # {0: k(x), 10 // x: 1} evaluates the first value before
        # the second key; assuming the key's safety first proved
        # k's requires falsely.
        source = (self.K
                  + "def h(x: int) -> int:\n"
                  + "    d = {0: k(x), 10 // x: 1}\n"
                  + "    return x\n"
                  + "print(h(0))\n")
        report = "\n".join(self.report(source))
        self.assertIn("k requires z != 0", report)
        self.assertNotIn("k requires z != 0 (line 2): proven",
                         report)
        self.assertIn("runtime check kept", report)

    def test_ensures_cannot_reference_body_local(self):
        # An ensures speaks about parameters and result only; a
        # body local used to leak into its translation, be proven,
        # and have its (ungeneratable) runtime check removed.
        source = ("def g(x: int) -> int:\n"
                  "    requires x < 100\n"
                  "    ensures result == y\n"
                  "    y = x + 1\n"
                  "    return y\n"
                  "print(g(5))\n")
        report = "\n".join(self.report(source))
        self.assertNotIn("g ensures result == y (line 3): proven",
                         report)
        self.assertIn("runtime check kept", report)
        proc = self.run_source(source)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn('undefined variable "y"', proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
