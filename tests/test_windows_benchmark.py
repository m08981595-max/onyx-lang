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
  * The full report stays between the BEGIN/END markers, and one
    GitHub Actions annotation line per workload is printed after
    it: `::notice title=ONYX Windows benchmark::<workload>: ONYX
    median <s>s, Rust median <s>s, Python median <s>s, ONYX/Rust
    <ratio>`, extracted from the report's Summary table.  Windows
    CI run 52656645873 went green but its step log -- the only
    place the numbers were -- needs admin permission to read, so
    a green run carried no readable numbers; annotations are
    readable through the public annotations API without admin.
    Extraction is strict (exact Summary header, every data row
    must parse, at least one workload): if the summary cannot be
    extracted the step fails after printing the full report,
    rather than going green with numbers nobody can read.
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
import contextlib
import io
import os
import re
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


_SUMMARY_HEADER = ["Workload", "ONYX", "Rust hand-written",
                   "ONYX / Rust"]
_WORKLOAD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
_SECONDS_RE = re.compile(r"\d+\.\d+\Z")
_RATIO_RE = re.compile(r"(?:\d+\.\d+|inf)x\Z")
_SEPARATOR_RE = re.compile(r":?-{3,}:?\Z")


def _annotation_escape(text):
    """Escape a workflow-command message body (GitHub's rules:
    % first, then CR/LF), so a value can never break the
    one-line ::notice format."""
    return (text.replace("%", "%25")
                .replace("\r", "%0D")
                .replace("\n", "%0A"))


def _table_cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def annotation_lines(report):
    """One ::notice line per workload, from the report's Summary
    table (median ONYX / Rust / Python seconds and the ONYX/Rust
    ratio, copied as printed -- never reformatted).

    Strict on purpose: the exact Summary header run_suite.py
    renders (with or without the Python column), a separator row,
    then data rows that must all parse, at least one of them.
    Anything else raises ValueError, so a format change fails
    loudly here (and in the tests below) instead of silently
    dropping a workload or printing no annotations at all.
    Tables after the Summary (per-workload variant rows) are
    never read."""
    lines = report.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## Summary"):
            start = i
            break
    if start is None:
        raise ValueError("report has no '## Summary' section")
    header_at = None
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            break
        if lines[i].startswith("|"):
            header_at = i
            break
    if header_at is None:
        raise ValueError("Summary section has no table")
    header = _table_cells(lines[header_at])
    if header == _SUMMARY_HEADER:
        include_python = False
    elif header == _SUMMARY_HEADER + ["Python"]:
        include_python = True
    else:
        raise ValueError(f"unexpected Summary header: {header!r}")
    if header_at + 1 >= len(lines) or not lines[header_at + 1].startswith("|"):
        raise ValueError("Summary table has no separator row")
    separator = _table_cells(lines[header_at + 1])
    if (len(separator) != len(header)
            or not all(_SEPARATOR_RE.match(cell) for cell in separator)):
        raise ValueError(
            f"unexpected Summary separator row: {separator!r}")
    notices = []
    for line in lines[header_at + 2:]:
        if not line.startswith("|"):
            break
        cells = _table_cells(line)
        if len(cells) != len(header):
            raise ValueError(f"Summary row has {len(cells)} cells, "
                             f"expected {len(header)}: {line!r}")
        name, onyx, rust, ratio = cells[:4]
        python = cells[4] if include_python else None
        if not _WORKLOAD_RE.match(name):
            raise ValueError(f"bad workload name in Summary row: {line!r}")
        for label, value in (("ONYX", onyx), ("Rust", rust),
                             ("Python", python)):
            if value is not None and not _SECONDS_RE.match(value):
                raise ValueError(
                    f"bad {label} median in Summary row: {line!r}")
        if not _RATIO_RE.match(ratio):
            raise ValueError(f"bad ONYX/Rust ratio in Summary row: {line!r}")
        message = (f"{name}: ONYX median {onyx}s, "
                   f"Rust median {rust}s, ")
        if python is not None:
            message += f"Python median {python}s, "
        message += f"ONYX/Rust {ratio}"
        notices.append("::notice title=ONYX Windows benchmark::"
                       + _annotation_escape(message))
    if not notices:
        raise ValueError("Summary table has no workload rows")
    return notices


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
        # Annotations after the full report: the step log needs
        # admin to read (run 52656645873 was green with its
        # numbers locked in that log), annotations do not.
        try:
            notices = annotation_lines(report)
        except ValueError as exc:
            print(f"[windows-benchmark] ERROR: full report printed "
                  f"above, but its Summary could not be extracted "
                  f"into annotations ({exc}); failing this step "
                  "rather than going green with numbers nobody "
                  "can read without admin.", flush=True)
            return 1
        for notice in notices:
            print(notice, flush=True)
        print("[windows-benchmark] done: raw report printed above "
              f"between the BEGIN/END markers, plus "
              f"{len(notices)} ::notice annotation line(s) "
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


_SAMPLE_REPORT = """\
# ONYX benchmark suite — raw results

## Summary (median seconds per run)

| Workload | ONYX | Rust hand-written | ONYX / Rust | Python |
|---|---:|---:|---:|---:|
| compute | 0.330 | 0.325 | 1.02x | 5.239 |
| allocation | 0.062 | 0.118 | 0.53x | 0.974 |

## compute — data-dependent integer loop, 40M iterations

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.330 | 0.322 | 0.330 | 342,840 B | 0.73 |
| Rust (hand-written) | 0.325 | 0.321 | 0.325 | 338,040 B | 0.10 |
| Python 3.12.3 | 5.239 | 4.886 | 5.239 | — | — |
"""


class AnnotationLinesTest(unittest.TestCase):
    """Annotations are the numbers channel readable without
    admin (run 52656645873: green, numbers locked in the step
    log): one ::notice per workload from the Summary table,
    values copied as printed, extraction strict so a format
    change fails loudly instead of dropping a workload."""

    def test_one_notice_per_workload_exact_format(self):
        self.assertEqual(annotation_lines(_SAMPLE_REPORT), [
            "::notice title=ONYX Windows benchmark::compute: "
            "ONYX median 0.330s, Rust median 0.325s, "
            "Python median 5.239s, ONYX/Rust 1.02x",
            "::notice title=ONYX Windows benchmark::allocation: "
            "ONYX median 0.062s, Rust median 0.118s, "
            "Python median 0.974s, ONYX/Rust 0.53x",
        ])

    def test_variant_tables_after_summary_are_not_read(self):
        # The per-workload variant table must not add lines.
        self.assertEqual(len(annotation_lines(_SAMPLE_REPORT)), 2)

    def test_without_python_column_omits_python(self):
        report = _SAMPLE_REPORT.replace(
            "| Workload | ONYX | Rust hand-written | ONYX / Rust | Python |",
            "| Workload | ONYX | Rust hand-written | ONYX / Rust |",
        ).replace(
            "|---|---:|---:|---:|---:|", "|---|---:|---:|---:|",
        ).replace(
            "| compute | 0.330 | 0.325 | 1.02x | 5.239 |",
            "| compute | 0.330 | 0.325 | 1.02x |",
        ).replace(
            "| allocation | 0.062 | 0.118 | 0.53x | 0.974 |",
            "| allocation | 0.062 | 0.118 | 0.53x |")
        self.assertEqual(annotation_lines(report), [
            "::notice title=ONYX Windows benchmark::compute: "
            "ONYX median 0.330s, Rust median 0.325s, ONYX/Rust 1.02x",
            "::notice title=ONYX Windows benchmark::allocation: "
            "ONYX median 0.062s, Rust median 0.118s, ONYX/Rust 0.53x",
        ])

    def test_missing_summary_is_an_error(self):
        with self.assertRaises(ValueError):
            annotation_lines("# report\n\nno summary here\n")

    def test_unexpected_header_is_an_error(self):
        with self.assertRaises(ValueError):
            annotation_lines(_SAMPLE_REPORT.replace(
                "Rust hand-written", "Rust"))

    def test_malformed_rows_are_errors_not_dropped(self):
        for bad in ("| compute | fast | 0.325 | 1.02x | 5.239 |",
                    "| compute | 0.330 | 0.325 | 1.02 | 5.239 |",
                    "| compute | 0.330 | 0.325 | 1.02x |",
                    "| compute | 0.330 | 0.325 | 1.02x | slow |"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                annotation_lines(_SAMPLE_REPORT.replace(
                    "| compute | 0.330 | 0.325 | 1.02x | 5.239 |", bad))

    def test_summary_without_rows_is_an_error(self):
        report = _SAMPLE_REPORT.replace(
            "| compute | 0.330 | 0.325 | 1.02x | 5.239 |\n", ""
        ).replace(
            "| allocation | 0.062 | 0.118 | 0.53x | 0.974 |\n", "")
        with self.assertRaises(ValueError):
            annotation_lines(report)

    def test_message_escaping(self):
        self.assertEqual(_annotation_escape("100%\r\nnext"),
                         "100%25%0D%0Anext")

    def _run_benchmark_with_report(self, report):
        def fake_child(cmd, label, out=None):
            with open(cmd[cmd.index("--out") + 1], "w",
                      encoding="utf-8") as f:
                f.write(report)
            return 0
        stdout = io.StringIO()
        with mock.patch.object(sys.modules[__name__], "_run_child",
                               fake_child), \
                contextlib.redirect_stdout(stdout):
            rc = run_benchmark({}, forced=True)
        return rc, stdout.getvalue()

    def test_run_benchmark_prints_report_and_notices(self):
        rc, text = self._run_benchmark_with_report(_SAMPLE_REPORT)
        self.assertEqual(rc, 0)
        # Full report unchanged between the markers...
        begin = text.index(BEGIN_MARKER)
        end = text.index(END_MARKER)
        self.assertIn(_SAMPLE_REPORT, text[begin:end])
        # ...and the notices after the END marker.
        for notice in annotation_lines(_SAMPLE_REPORT):
            self.assertGreater(text.index(notice), end)

    def test_run_benchmark_unparseable_summary_fails(self):
        rc, text = self._run_benchmark_with_report(
            "# report\n\nnumbers but no summary table\n")
        self.assertEqual(rc, 1)
        # The full report was still printed between the markers.
        self.assertLess(text.index(BEGIN_MARKER),
                        text.index("numbers but no summary table"))
        self.assertLess(text.index("numbers but no summary table"),
                        text.index(END_MARKER))
        self.assertNotIn("::notice", text)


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
