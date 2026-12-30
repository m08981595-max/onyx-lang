#!/usr/bin/env python3
"""Benchmark suite harness tests (permanent; not part of the
temporary Windows-benchmark hook, which is deleted once the
workflow gains its own steps).

Regression pinned here: Windows CI run 52655087920 failed the
test_ui_js step after ~48s -- UI tests, milestone-4 tests,
then the suite's first workload.  The Python variant's
print() goes through text-mode stdout, which on Windows
translates "\\n" to "\\r\\n"; Rust/ONYX println! writes "\\n"
only.  run_suite compared raw bytes, so verification reported
OUTPUT MISMATCH for a line ending, not a result.  Outputs are
now compared after CRLF-to-LF normalization, and only that:
any other byte difference still stops the suite.
"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "onyx_run_suite",
    os.path.join(ROOT, "benchmarks", "run_suite.py"))
run_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_suite)


class NormalizeOutputTest(unittest.TestCase):
    def test_crlf_folds_to_lf(self):
        self.assertEqual(
            run_suite.normalize_output(b"123\r\n456\r\n"),
            b"123\n456\n")

    def test_lf_unchanged(self):
        self.assertEqual(
            run_suite.normalize_output(b"123\n"), b"123\n")

    def test_lone_cr_is_a_real_difference(self):
        self.assertNotEqual(
            run_suite.normalize_output(b"123\r456\n"),
            b"123\n456\n")

    def test_windows_python_print_matches_rust_println(self):
        # Simulate the Windows Python variant exactly: text-mode
        # stdout with CRLF translation, printing the result.
        code = ("import sys;"
                " sys.stdout.reconfigure(newline='\\r\\n');"
                " print(20000273086826)")
        proc = run_suite.run_capture([sys.executable, "-c", code])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"20000273086826\r\n")
        self.assertEqual(run_suite.normalize_output(proc.stdout),
                         b"20000273086826\n")


class TimedRunOutputTest(unittest.TestCase):
    def test_crlf_run_accepted_against_lf_expected(self):
        code = ("import sys;"
                " sys.stdout.buffer.write(b'42\\r\\n')")
        elapsed = run_suite.timed_run(
            [sys.executable, "-c", code], b"42\n", "crlf")
        self.assertGreaterEqual(elapsed, 0)

    def test_real_mismatch_still_rejected(self):
        code = "print(43)"
        with self.assertRaises(SystemExit) as ctx:
            run_suite.timed_run(
                [sys.executable, "-c", code], b"42\n", "mismatch")
        self.assertIn("OUTPUT MISMATCH", str(ctx.exception))

    def test_failed_run_reports_stdout_and_stderr(self):
        code = ("import sys; print('some-out');"
                " print('some-err', file=sys.stderr);"
                " sys.exit(2)")
        with self.assertRaises(SystemExit) as ctx:
            run_suite.timed_run(
                [sys.executable, "-c", code], b"", "failing")
        self.assertIn("some-out", str(ctx.exception))
        self.assertIn("some-err", str(ctx.exception))


class RunCaptureTimeoutTest(unittest.TestCase):
    """SECURITY-AUDIT.md O3: a hung command stops the suite
    explicitly at the declared cap instead of hanging it."""

    def test_timeout_is_explicit(self):
        code = "import time; time.sleep(30)"
        with self.assertRaises(SystemExit) as ctx:
            run_suite.run_capture(
                [sys.executable, "-c", code], timeout=1)
        self.assertIn("timed out after 1 seconds",
                      str(ctx.exception))

    def test_declared_default_cap(self):
        self.assertEqual(run_suite.RUN_CAPTURE_TIMEOUT_SECONDS,
                         600)


if __name__ == "__main__":
    unittest.main(verbosity=2)
