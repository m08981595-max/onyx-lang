#!/usr/bin/env python3
"""Windows benchmark raw numbers via the existing CI test steps.

Why this exists: the GitHub identity used for pushes cannot modify
.github/workflows/* (403, the Workflows privilege is separate from
Contents), so the workflow on GitHub has no benchmark step yet.  The
steps it does run end with `python tests/test_ui_js.py`, so that file
calls maybe_run() below after its own tests pass.  This hook is the
actual Windows CI path today -- there is no benchmark step and no
milestone-4 step in the workflow on GitHub.  It is a temporary,
explicit bridge, not a hidden side effect:

  * It runs ONLY on a Windows GitHub Actions runner
    (sys.platform == "win32" and GITHUB_ACTIONS == "true"), so local
    runs -- including on a personal Windows PC -- and Linux runs are
    unaffected apart from one printed skip line.
  * ONYX_WINDOWS_BENCH=1 forces it anywhere (local verification);
    ONYX_WINDOWS_BENCH=0 disables it even in Windows CI.
  * Before measuring, it runs tests/test_milestone4.py (the
    milestone-4 copy-report / borrowed-split tests the remote
    workflow also has no step for); a milestone-4 failure fails
    this step and the benchmark does not run, so numbers are
    never printed for a build whose milestone-4 tests failed.
  * It then runs the full suite exactly as the intended workflow
    step would: benchmarks/run_suite.py with its defaults
    7 timed runs per variant, Python variant included).  The only
    difference is --out points at a temp file whose contents are then
    printed to stdout between the BEGIN/END markers below, because a
    file written in the runner workspace is discarded with the runner
    while stdout is the CI log.  Nothing is uploaded or committed.
  * A milestone-4 or benchmark failure (output mismatch, build
    failure, ...) makes the calling test file exit non-zero: the
    CI step goes red.  The failure is never swallowed to keep CI
    green.
  * windows-latest is Windows Server, not Windows 11 and not a
    personal device; the numbers are CI proof at that level only.
    Limit of the gate: win32 + GITHUB_ACTIONS=true also fires on
    a self-hosted Windows runner, which this gate cannot tell
    apart from GitHub-hosted windows-latest -- the runner label
    in the CI log decides what machine actually produced the
    numbers, and a self-hosted run is not Windows Server proof.
    The closing line therefore claims Windows Server only for
    the unforced CI path, and even there names this limit; a
    forced local run (ONYX_WINDOWS_BENCH=1, which also runs
    milestone-4 first) never claims to be Windows Server CI.

Removal: once .github/workflows/windows.yml is pushed with its own
milestone-4 and benchmark steps (owner edit via the GitHub web UI,
or a Workflows-scoped identity), delete the hook at the end of
tests/test_ui_js.py and this file in the same change, otherwise
milestone-4 and the benchmark suite each run twice per CI run.

Optional overrides, printed in the banner and reflected in the report
itself, so they can never silently change what was measured:
  ONYX_WINDOWS_BENCH_RUNS=<positive int>   -> run_suite.py --runs
  ONYX_WINDOWS_BENCH_ONLY=<name,name>      -> run_suite.py --only

Run directly:  python3 tests/test_windows_benchmark.py
  (gate unit tests, then the benchmark if the gate is open)
Force a mini local run (milestone-4 tests run first, then the
mini benchmark; the closing line does not claim Windows Server):
  ONYX_WINDOWS_BENCH=1 ONYX_WINDOWS_BENCH_ONLY=compute \
      ONYX_WINDOWS_BENCH_RUNS=1 python3 tests/test_windows_benchmark.py
"""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_SUITE = os.path.join(ROOT, "benchmarks", "run_suite.py")
MILESTONE4 = os.path.join(ROOT, "tests", "test_milestone4.py")

BEGIN_MARKER = "===== ONYX WINDOWS BENCHMARK RAW RESULTS BEGIN ====="
END_MARKER = "===== ONYX WINDOWS BENCHMARK RAW RESULTS END ====="

_TRUE = ("1", "on", "yes", "true")
_FALSE = ("0", "off", "no", "false")


def benchmark_gate(env, platform):
    """Return (enabled, reason).  Pure, so the trigger is unit-tested
    for platforms this machine is not."""
    flag = env.get("ONYX_WINDOWS_BENCH", "").strip().lower()
    if flag in _FALSE:
        return False, f"disabled by ONYX_WINDOWS_BENCH={flag}"
    if flag in _TRUE:
        return True, f"forced by ONYX_WINDOWS_BENCH={flag}"
    if flag:
        return False, (f"unrecognised ONYX_WINDOWS_BENCH={flag!r} "
                       "(use 1 to force, 0 to disable); not running")
    if platform == "win32" and env.get("GITHUB_ACTIONS") == "true":
        return True, "Windows GitHub Actions runner"
    return False, ("only on a Windows GitHub Actions runner "
                   "(or ONYX_WINDOWS_BENCH=1 to force)")


def _suite_command(env, report_path):
    """Build the run_suite.py command, or raise ValueError with the
    reason an override is invalid (never silently ignored)."""
    cmd = [sys.executable, RUN_SUITE, "--out", report_path]
    runs = env.get("ONYX_WINDOWS_BENCH_RUNS", "").strip()
    if runs:
        if not runs.isdigit() or int(runs) < 1:
            raise ValueError(
                f"ONYX_WINDOWS_BENCH_RUNS={runs!r} is not a positive "
                "integer")
        cmd += ["--runs", runs]
    only = env.get("ONYX_WINDOWS_BENCH_ONLY", "").strip()
    if only:
        cmd += ["--only", only]
    return cmd


def _closing_note(forced):
    """What the printed numbers may honestly be called.  A forced
    local run is this machine, whatever it is; the unforced CI
    path is a Windows GitHub Actions runner, with the self-hosted
    limit named instead of a blanket Windows Server claim."""
    if forced:
        return ("forced run on this machine; not Windows Server "
                "CI numbers unless this machine is that runner")
    return ("Windows GitHub Actions runner numbers; "
            "windows-latest is Windows Server, but this gate also "
            "fires on a self-hosted Windows runner, so the runner "
            "label in the CI log decides what machine this was -- "
            "not a personal Windows 11 device proof by itself")


def _run_child(cmd, label, out=None):
    """Run a child, capture both streams, and replay them in
    full to the CI log; return the exit code.

    Captured-and-replayed, not inherited: when Windows CI run
    52655087920 went red, the step log available afterwards
    did not show which child failed or why, and the raw logs
    need admin permission this project does not have.  On
    failure the child's complete stdout and stderr are
    printed between explicit markers, so the cause is in the
    log itself; on success both streams are echoed as they
    would have appeared.  Bytes are written through
    unchanged (Arabic diagnostics included), never decoded
    with a locale encoding.  The cost is live progress: a
    child's output appears when it exits, not line by line."""
    if out is None:
        out = sys.stdout.buffer
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True)
    if proc.returncode != 0:
        out.write(
            f"[windows-benchmark] FAILED: {label} exited "
            f"{proc.returncode}; full child output follows.\n"
            f"===== {label} STDOUT BEGIN =====\n".encode())
        out.write(proc.stdout)
        if proc.stdout and not proc.stdout.endswith(b"\n"):
            out.write(b"\n")
        out.write(f"===== {label} STDERR BEGIN =====\n".encode())
        out.write(proc.stderr)
        if proc.stderr and not proc.stderr.endswith(b"\n"):
            out.write(b"\n")
        out.write(f"===== {label} OUTPUT END =====\n".encode())
    else:
        out.write(proc.stdout)
        out.write(proc.stderr)
    out.flush()
    return proc.returncode


def run_milestone4():
    """Run tests/test_milestone4.py exactly as its own CI step
    would; return its exit code.  Its full output reaches the
    CI log either way (see _run_child)."""
    cmd = [sys.executable, MILESTONE4]
    print(f"[windows-benchmark] milestone-4 first: "
          f"{' '.join(cmd)}", flush=True)
    rc = _run_child(cmd, "test_milestone4.py")
    if rc != 0:
        print(f"[windows-benchmark] FAILED: test_milestone4.py "
              f"exited {rc}; failing this step and "
              "not running the benchmark.", flush=True)
    return rc


def run_benchmark(env, forced=False):
    """Run the suite, print the full raw report to stdout between the
    markers, and return the exit code to propagate (0 only if the
    suite succeeded and its report was printed)."""
    with tempfile.TemporaryDirectory(
            prefix="onyx-windows-bench-") as tmp:
        report_path = os.path.join(tmp, "RESULTS-windows.md")
        try:
            cmd = _suite_command(env, report_path)
        except ValueError as exc:
            print(f"[windows-benchmark] ERROR: {exc}", flush=True)
            return 1
        print(f"[windows-benchmark] command: {' '.join(cmd)}",
              flush=True)
        for key in ("GITHUB_SHA", "GITHUB_REF"):
            if env.get(key):
                print(f"[windows-benchmark] {key}={env[key]}",
                      flush=True)
        # Capture and replay in full (see _run_child): on
        # failure the suite's complete stdout/stderr -- the
        # OUTPUT MISMATCH detail, the rustc diagnostics --
        # is printed between markers in this log.
        rc = _run_child(cmd, "run_suite.py")
        if rc != 0:
            print(f"[windows-benchmark] FAILED: run_suite.py exited "
                  f"{rc}; failing this step so the "
                  "failure is visible, not absorbed.", flush=True)
            return rc
        try:
            with open(report_path, encoding="utf-8") as f:
                report = f.read()
        except OSError as exc:
            print(f"[windows-benchmark] ERROR: suite exited 0 but "
                  f"its report is unreadable: {exc}", flush=True)
            return 1
        if not report.strip():
            print("[windows-benchmark] ERROR: suite exited 0 but "
                  "its report is empty; refusing to report success "
                  "without numbers.", flush=True)
            return 1
        print(BEGIN_MARKER, flush=True)
        print(report, end="" if report.endswith("\n") else "\n",
              flush=True)
        print(END_MARKER, flush=True)
        print("[windows-benchmark] done: raw report printed above "
              f"between the BEGIN/END markers "
              f"({_closing_note(forced)}).",
              flush=True)
        return 0


def maybe_run(env=None, platform=None):
    """Entry point for the test_ui_js.py hook.  Always prints one line
    stating whether the milestone-4 tests and benchmark ran and
    why, so its state is never a silent difference between runs.
    On Windows CI (or when forced) milestone-4 runs first and its
    failure fails the step before any measuring happens."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    enabled, reason = benchmark_gate(env, platform)
    if not enabled:
        print(f"[windows-benchmark] skipped: {reason}.", flush=True)
        return 0
    forced = env.get("ONYX_WINDOWS_BENCH", "").strip().lower() \
        in _TRUE
    print(f"[windows-benchmark] running tests/test_milestone4.py, "
          f"then the benchmark suite ({reason}); full raw report "
          "will be printed to this log. See "
          "tests/test_windows_benchmark.py for why this rides on a "
          "test step and when to remove it.", flush=True)
    rc = run_milestone4()
    if rc != 0:
        return rc
    return run_benchmark(env, forced=forced)


class BenchmarkGateTest(unittest.TestCase):
    """The trigger itself, for every platform combination.  These run
    everywhere (including unittest discovery) and are instant; the
    benchmark they guard runs only through maybe_run()."""

    def test_windows_github_actions_runs(self):
        enabled, _ = benchmark_gate({"GITHUB_ACTIONS": "true"}, "win32")
        self.assertTrue(enabled)

    def test_personal_windows_pc_does_not_run(self):
        enabled, _ = benchmark_gate({}, "win32")
        self.assertFalse(enabled)

    def test_linux_ci_does_not_run(self):
        enabled, _ = benchmark_gate({"GITHUB_ACTIONS": "true"}, "linux")
        self.assertFalse(enabled)

    def test_local_linux_does_not_run(self):
        enabled, _ = benchmark_gate({}, "linux")
        self.assertFalse(enabled)

    def test_force_on_anywhere(self):
        enabled, _ = benchmark_gate({"ONYX_WINDOWS_BENCH": "1"}, "linux")
        self.assertTrue(enabled)

    def test_force_off_beats_windows_ci(self):
        enabled, _ = benchmark_gate(
            {"ONYX_WINDOWS_BENCH": "0", "GITHUB_ACTIONS": "true"},
            "win32")
        self.assertFalse(enabled)

    def test_unrecognised_flag_does_not_run(self):
        enabled, reason = benchmark_gate(
            {"ONYX_WINDOWS_BENCH": "maybe", "GITHUB_ACTIONS": "true"},
            "win32")
        self.assertFalse(enabled)
        self.assertIn("unrecognised", reason)

    def test_default_command_is_full_suite(self):
        cmd = _suite_command({}, "/tmp/report.md")
        self.assertEqual(
            cmd, [sys.executable, RUN_SUITE, "--out", "/tmp/report.md"])

    def test_overrides_are_passed_through(self):
        cmd = _suite_command(
            {"ONYX_WINDOWS_BENCH_RUNS": "1",
             "ONYX_WINDOWS_BENCH_ONLY": "compute"}, "/tmp/report.md")
        self.assertEqual(cmd[-4:], ["--runs", "1", "--only", "compute"])

    def test_invalid_runs_override_is_an_error_not_ignored(self):
        with self.assertRaises(ValueError):
            _suite_command({"ONYX_WINDOWS_BENCH_RUNS": "seven"},
                           "/tmp/report.md")
        with self.assertRaises(ValueError):
            _suite_command({"ONYX_WINDOWS_BENCH_RUNS": "0"},
                           "/tmp/report.md")


class Milestone4HookTest(unittest.TestCase):
    """The hook is the actual Windows CI path (the remote workflow
    has no milestone-4 or benchmark step, 403): milestone-4 runs
    first, its failure fails the step before measuring, and the
    closing line never claims Windows Server for a forced run."""

    def test_milestone4_runs_before_benchmark(self):
        order = []
        with mock.patch.object(
                sys.modules[__name__], "run_milestone4",
                lambda: order.append("m4") or 0), \
                mock.patch.object(
                    sys.modules[__name__], "run_benchmark",
                    lambda env, forced=False:
                        order.append("bench") or 0):
            rc = maybe_run({"GITHUB_ACTIONS": "true"}, "win32")
        self.assertEqual(rc, 0)
        self.assertEqual(order, ["m4", "bench"])

    def test_milestone4_failure_fails_step_without_benchmark(self):
        order = []
        with mock.patch.object(
                sys.modules[__name__], "run_milestone4",
                lambda: order.append("m4") or 3), \
                mock.patch.object(
                    sys.modules[__name__], "run_benchmark",
                    lambda env, forced=False:
                        order.append("bench") or 0):
            rc = maybe_run({"GITHUB_ACTIONS": "true"}, "win32")
        self.assertEqual(rc, 3)
        self.assertEqual(order, ["m4"])

    def test_gate_closed_runs_neither(self):
        with mock.patch.object(
                sys.modules[__name__], "run_milestone4",
                side_effect=AssertionError("must not run")), \
                mock.patch.object(
                    sys.modules[__name__], "run_benchmark",
                    side_effect=AssertionError("must not run")):
            self.assertEqual(maybe_run({}, "linux"), 0)

    def test_closing_note_forced_never_claims_windows_server(self):
        note = _closing_note(forced=True)
        self.assertIn("not Windows Server CI numbers", note)

    def test_closing_note_ci_names_self_hosted_limit(self):
        note = _closing_note(forced=False)
        self.assertIn("self-hosted Windows runner", note)
        self.assertIn("windows-latest is Windows Server", note)


class ChildOutputTest(unittest.TestCase):
    """Diagnosability (Windows CI run 52655087920 went red
    with no usable log): a failing child's complete stdout
    and stderr are printed between markers, byte for byte;
    a succeeding child's output is echoed unchanged."""

    def test_failure_prints_full_stdout_and_stderr(self):
        out = io.BytesIO()
        cmd = [sys.executable, "-c",
               "import sys; print('out-line');"
               " sys.stderr.buffer.write("
               "'err-سبب\\n'.encode('utf-8'));"
               " sys.exit(3)"]
        rc = _run_child(cmd, "child.py", out=out)
        self.assertEqual(rc, 3)
        text = out.getvalue().decode("utf-8")
        self.assertIn("FAILED: child.py exited 3", text)
        self.assertIn("===== child.py STDOUT BEGIN =====", text)
        self.assertIn("out-line", text)
        self.assertIn("===== child.py STDERR BEGIN =====", text)
        self.assertIn("err-سبب", text)
        self.assertIn("===== child.py OUTPUT END =====", text)
        # Order: stdout block before stderr block before end.
        self.assertLess(text.index("out-line"),
                        text.index("err-سبب"))
        self.assertLess(text.index("err-سبب"),
                        text.index("OUTPUT END"))

    def test_success_echoes_output_without_failure_markers(self):
        out = io.BytesIO()
        cmd = [sys.executable, "-c",
               "import sys; print('ok-line');"
               " print('warn-line', file=sys.stderr)"]
        rc = _run_child(cmd, "child.py", out=out)
        self.assertEqual(rc, 0)
        text = out.getvalue().decode("utf-8")
        self.assertIn("ok-line", text)
        self.assertIn("warn-line", text)
        self.assertNotIn("FAILED", text)


if __name__ == "__main__":
    program = unittest.main(verbosity=2, exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    sys.exit(maybe_run())
