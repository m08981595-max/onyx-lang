#!/usr/bin/env python3
"""Tests for the milestone-0 differential tool (tools/differential.py).

Run: python3 tests/test_differential.py
The full 250-case sweep runs via: python3 tools/differential.py
(exit 1 while silent differences remain — that is the milestone-0 gate).
These tests pin the tool's behaviour and the currently known findings so a
regression or a fix is noticed, not silently absorbed.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import differential as diff  # noqa: E402


class TransformTest(unittest.TestCase):
    def test_requires_becomes_assert(self):
        py = diff.to_cpython(
            "def f(x: int) -> int:\n    requires x > 0\n    return x\n")
        self.assertIn("assert (x > 0)", py)

    def test_ensures_asserts_on_result(self):
        src = ("def f(x: int) -> int:\n"
               "    ensures result == x + 1\n"
               "    return x + 1\n"
               "print(f(41))\n")
        py = diff.to_cpython(src)
        self.assertIn("assert (__onyx_result == x + 1)", py)
        ns = {}
        exec(compile(py, "<case>", "exec"), ns)

    def test_ensures_violation_raises_in_cpython(self):
        src = ("def f(x: int) -> int:\n"
               "    ensures result > 100\n"
               "    return x\n"
               "print(f(1))\n")
        with self.assertRaises(AssertionError):
            exec(compile(diff.to_cpython(src), "<case>", "exec"), {})


class ClassifyTest(unittest.TestCase):
    def test_match(self):
        self.assertEqual(diff.classify(0, "3\n", 0, "3\n", ""), "match")

    def test_silent_diff(self):
        self.assertEqual(diff.classify(0, "3\n", 0, "2\n", ""), "silent_diff")

    def test_explicit_reject(self):
        self.assertEqual(
            diff.classify(0, "1\n", 1, "", "error: line 1: unsupported"),
            "explicit_reject")

    def test_compiler_bug(self):
        self.assertEqual(
            diff.classify(0, "1\n", 1, "",
                          "error: rustc rejected the generated code"),
            "compiler_bug")

    def test_both_error_and_runtime_diff(self):
        self.assertEqual(diff.classify(1, "", 1, "", "error: division by zero"),
                         "both_error")
        self.assertEqual(diff.classify(0, "1\n", 1, "", "error: division by zero"),
                         "runtime_diff")


class LiveCasesTest(unittest.TestCase):
    """Real runs for the plan's table cases; pins known v0.1 findings."""

    @classmethod
    def setUpClass(cls):
        cls.by_name = {name: src for name, src in diff.CASES}

    def run_named(self, name):
        return diff.run_case(name, self.by_name[name])

    def test_plan_neg_mod_floordiv_matches(self):
        r = self.run_named("plan_neg_mod_floordiv")
        self.assertEqual(r["kind"], "match", r)

    def test_plan_big_int_matches(self):
        r = self.run_named("plan_big_int_2_53")
        self.assertEqual(r["kind"], "match", r)

    def test_fixed_formatting_cases_now_match(self):
        for name in ("plan_len_arabic", "plan_print_float_1_0",
                     "plan_print_true"):
            with self.subTest(name=name):
                r = self.run_named(name)
                self.assertEqual(r["kind"], "match", r)

    def test_list_decisions_are_explicit_rejects(self):
        # Decisions 1-2: formerly silent differences are now loud rejects.
        for name in ("plan_append_param_len", "list_alias_assign"):
            with self.subTest(name=name):
                r = self.run_named(name)
                self.assertEqual(r["kind"], "explicit_reject", r)
        for name in ("list_mut_param", "list_copy_explicit"):
            with self.subTest(name=name):
                r = self.run_named(name)
                self.assertEqual(r["kind"], "match", r)

    def test_unsupported_is_explicit_reject(self):
        r = self.run_named("unsupported_try")
        self.assertEqual(r["kind"], "explicit_reject", r)

    def test_case_count_at_least_first_slice(self):
        self.assertGreaterEqual(len(diff.CASES), 250)


if __name__ == "__main__":
    unittest.main()
