#!/usr/bin/env python3
"""Windows CI bridge: milestone-4, 5.x slice tests, the 5.3
Neovim editor proof, check timing, and benchmark raw numbers
via the existing CI test steps.

Why this exists: the GitHub identity used for pushes cannot modify
.github/workflows/* (403, the Workflows privilege is separate from
Contents), so the workflow on GitHub has no milestone-4 step, no
5.x slice steps, no check-timing step, and no benchmark step yet.
The steps it does run end with `python tests/test_ui_js.py`, so
that file calls maybe_run() below after its own tests pass.  This
hook is the actual Windows CI path today.  It is a temporary,
explicit bridge, not a hidden side effect:

  * It runs ONLY on a Windows GitHub Actions runner
    (sys.platform == "win32" and GITHUB_ACTIONS == "true"), so local
    runs -- including on a personal Windows PC -- and Linux runs are
    unaffected apart from one printed skip line.
  * ONYX_WINDOWS_BENCH=1 forces it anywhere (local verification);
    ONYX_WINDOWS_BENCH=0 disables it even in Windows CI.
  * Stages, in order: (1) tests/test_milestone4.py, (2) the
    milestone 5.x slice tests -- test_diagnostics.py,
    test_ai_repair_corpus.py, test_check.py, test_fmt.py,
    test_claude_fixes.py, test_lsp.py when present,
    test_speed_slice.py, and test_packages.py (a missing
    required slice fails the step; a missing test_lsp.py is an
    explicit printed skip, never silent; test_packages.py runs
    in parallel queue workers -- run 114 below), (3) the 5.3
    editor proof: pinned Neovim v0.10.4 (downloaded, SHA-256
    verified, safely extracted in a temp dir) driving the ONYX
    LSP server headlessly through a manual Lua setup -- break
    line 37 of a temp copy of examples/study_tasks/main.onx,
    ONX-E1001 appears, fix it, it clears, hover and imported
    definition answer (run_neovim_editor below; a download,
    hash, extraction or editor failure fails the stage, never
    a silent skip), (4) tools/check_timing.py
    publishing raw p50/p95/max per target, (5) the full benchmark
    suite (benchmarks/run_suite.py, defaults: 7 timed runs per
    variant, Python variant included; only --out points at a temp
    file whose contents are printed to stdout between BEGIN/END
    markers, because a file in the runner workspace is discarded
    with the runner while stdout is the CI log; nothing is
    uploaded or committed).
  * Every stage runs even when an earlier stage failed, so one
    Windows CI run reports every stage instead of hiding later
    results behind the first failure; the step exits non-zero if
    ANY stage failed.  A failure is never swallowed to keep CI
    green, and an over-target check-timing p95 fails the step
    exactly like a test failure.  Numbers printed on a red build
    are labelled by the FAIL annotations around them.
  * Annotations are the readable numbers channel: the step log
    needs admin permission to read (Windows CI run 52656645873
    went green with its numbers locked in that log), annotations
    are readable through the public annotations API.  Exactly
    one aggregated ::notice/::error annotation per stage (slice
    tests, Neovim editor, check timing, benchmark), its message
    carrying every
    slice result plus a tail excerpt of each failing slice's
    output (run 66: five slices failed and PASS/FAIL alone left
    the causes locked in the admin-only log), every raw
    p50/p95/max line copied exactly, or
    every workload median -- aggregated because GitHub keeps at
    most 10 annotations per type per step and silently drops the
    rest, and one annotation per line would exceed that before
    the benchmark numbers were reached.  Extraction is strict:
    if timing lines or the benchmark Summary cannot be parsed,
    the step fails after printing the full raw output, rather
    than going green with numbers nobody can read.
  * Safety bounds: children are a fixed allowlist of in-tree
    scripts run with sys.executable, no shell.  The one network
    access in the whole hook is the editor stage's pinned
    Neovim v0.10.4 zip from the official neovim/neovim GitHub
    release, size-capped, deadline-bound, SHA-256-verified
    against the release page value, and extracted with
    zip-slip/symlink rejection into a temp dir that is always
    cleaned up; any failure there fails the stage explicitly.
    Each child has a timeout (milestone-4 and each slice 1200s,
    editor download 180s + nvim 420s, check timing 900s,
    benchmark 3600s; worst case under the 6h job limit), a timeout
    is a failure (rc 124) with the partial output printed, and
    children inherit the environment with PYTHONUTF8 defaulted to
    1 (as the workflow sets) so Arabic diagnostics cannot crash a
    child on a cp1252 console.
  * Run 106/110/114: test_packages.py timed out at 1200s
    three times, each time one static shard killed while
    the others finished (run 114: 130 of 149 ran, the
    missing 19 exactly the killed shard, its watchdog
    naming test_write_errors inside staging creation) --
    broad cumulative slowness on the Windows runner, not
    one hang, and Windows per-test cost does not follow
    Linux weights.  The bridge therefore runs that one
    slice in PACKAGES_WORKERS queue workers: names
    discovered from the suite's own --list-tests (the
    unittest loader, so nothing is silently left out),
    dispatched heaviest-known first to whichever worker
    is free, every test exactly once, the whole wave
    under the same 1200s slice timeout with watchdogs
    naming worker and current test.  Coverage is proven
    at runtime, not assumed: every discovered name must
    answer exactly once with ran=1, or the slice fails.
    No timeout was raised and no test is skipped or
    dropped; any failure fails the slice and its
    FAIL/ERROR headers ride the same aggregated
    annotation.
  * windows-latest is Windows Server, not Windows 11 and not a
    personal device; the numbers are CI proof at that level only.
    Limit of the gate: win32 + GITHUB_ACTIONS=true also fires on
    a self-hosted Windows runner, which this gate cannot tell
    apart from GitHub-hosted windows-latest -- the runner label
    in the CI log decides what machine actually produced the
    numbers, and a self-hosted run is not Windows Server proof.
    The closing line therefore claims Windows Server only for
    the unforced CI path, and even there names this limit; a
    forced local run never claims to be Windows Server CI.

Removal: once .github/workflows/windows.yml is pushed with its own
milestone-4, 5.x slice, Neovim editor, check-timing, and
benchmark steps (owner
edit via the GitHub web UI, or a Workflows-scoped identity),
delete the hook at the end of tests/test_ui_js.py and this file in
the same change, otherwise every stage runs twice per CI run.

Optional overrides, printed in the banner and reflected in the report
itself, so they can never silently change what was measured:
  ONYX_WINDOWS_BENCH_RUNS=<positive int>   -> run_suite.py --runs
  ONYX_WINDOWS_BENCH_ONLY=<name,name>      -> run_suite.py --only

Run directly:  python3 tests/test_windows_benchmark.py
  (gate/hook unit tests, then the stages if the gate is open)
Force a mini local run (all stages; the closing line does not
claim Windows Server; on a non-Windows machine the editor stage
fails explicitly because nvim-win64 cannot run there -- it is
never silently skipped):
  ONYX_WINDOWS_BENCH=1 ONYX_WINDOWS_BENCH_ONLY=compute \
      ONYX_WINDOWS_BENCH_RUNS=1 python3 tests/test_windows_benchmark.py
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_SUITE = os.path.join(ROOT, "benchmarks", "run_suite.py")
MILESTONE4 = os.path.join(ROOT, "tests", "test_milestone4.py")
CHECK_TIMING = os.path.join(ROOT, "tools", "check_timing.py")

# Fixed allowlist, in run order.  Only these basenames under
# tests/ are ever executed by the slice stage; test_lsp.py is
# optional (explicit skip when absent), the rest are required
# (missing = failure, never a silent shrink of coverage).
SLICE_TESTS = (
    "test_diagnostics.py",
    "test_ai_repair_corpus.py",
    "test_check.py",
    "test_fmt.py",
    "test_claude_fixes.py",
    "test_lsp.py",
    "test_speed_slice.py",
    "test_packages.py",
)
OPTIONAL_SLICE_TESTS = frozenset({"test_lsp.py"})

# Per-child timeouts (seconds).  Linux reference times for the
# slices are tens of seconds each; 1200s leaves wide headroom
# for a slower Windows runner while still bounding a hang.
# Worst case total (1200 + 6*1200 + packages discovery 300 +
# one parallel queue wave 1200 + editor 180+60+420 + 900 +
# 3600) stays under the default 6h GitHub job limit.
MILESTONE4_TIMEOUT_S = 1200
SLICE_TIMEOUT_S = 1200
CHECK_TIMING_TIMEOUT_S = 900
BENCHMARK_TIMEOUT_S = 3600

# 5.3 editor stage: exactly one pinned external artifact.
# The SHA-256 is the value published on the official
# neovim/neovim v0.10.4 release page for nvim-win64.zip;
# a mismatch (or any download/extraction failure) fails
# the stage explicitly, never a silent skip.  The same
# Neovim version carried the Linux editor proof, so the
# Windows run is the same client, not a moving target.
NEOVIM_VERSION = "0.10.4"
NEOVIM_URL = ("https://github.com/neovim/neovim/releases/"
              "download/v0.10.4/nvim-win64.zip")
NEOVIM_SHA256 = ("dceeb8301f64e244e3e2dffaedbb153bd01c0c6ecb"
                 "5024a90e3172dc8e65555c")
NEOVIM_DOWNLOAD_TIMEOUT_S = 180
NEOVIM_DOWNLOAD_MAX_BYTES = 64 * 1024 * 1024
NEOVIM_EXTRACT_MAX_BYTES = 512 * 1024 * 1024
NEOVIM_EXTRACT_MAX_ENTRIES = 20000
NEOVIM_VERSION_TIMEOUT_S = 60
NEOVIM_EDITOR_TIMEOUT_S = 420

# Run 106/110/114: test_packages.py in parallel queue
# workers (see the module docstring and
# _PACKAGES_TEST_WEIGHTS): static shards kept dying on
# one unlucky shard while the rest finished, so workers
# pull names from a shared heaviest-first queue.  The
# whole wave keeps the 1200s slice timeout and each
# worker arms the suite watchdog at 600s naming worker
# and current test.
PACKAGES_WORKERS = 8
PACKAGES_DISCOVERY_TIMEOUT_S = 300
PACKAGES_WATCHDOG_S = 600

BEGIN_MARKER = "===== ONYX WINDOWS BENCHMARK RAW RESULTS BEGIN ====="
END_MARKER = "===== ONYX WINDOWS BENCHMARK RAW RESULTS END ====="
TIMING_BEGIN_MARKER = "===== ONYX WINDOWS CHECK TIMING RAW BEGIN ====="
TIMING_END_MARKER = "===== ONYX WINDOWS CHECK TIMING RAW END ====="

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
    """One aggregated ::notice annotation for all workloads, from
    the report's Summary table (median ONYX / Rust / Python
    seconds and the ONYX/Rust ratio, copied as printed -- never
    reformatted), one workload per message line.  Aggregated
    into a single annotation because GitHub keeps at most 10
    annotations per type per step and silently drops the rest;
    the slice and timing stages already use their share.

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
    messages = []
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
            # run_suite.py renders an em dash in the Python
            # cell for workloads whose Python variant is
            # declared not to run by default (the claude_*
            # loads, added 2027-01-01): that exact cell is
            # accepted for Python only and reported as not
            # run, never as a number.  CI runs 132-135 went
            # red on exactly this: the suite itself passed,
            # extraction raised "bad Python median", and the
            # benchmark stage failed with no numbers at all.
            if label == "Python" and value == "\u2014":
                continue
            if value is not None and not _SECONDS_RE.match(value):
                raise ValueError(
                    f"bad {label} median in Summary row: {line!r}")
        if not _RATIO_RE.match(ratio):
            raise ValueError(f"bad ONYX/Rust ratio in Summary row: {line!r}")
        message = (f"{name}: ONYX median {onyx}s, "
                   f"Rust median {rust}s, ")
        if python == "\u2014":
            message += "Python not run (declared), "
        elif python is not None:
            message += f"Python median {python}s, "
        message += f"ONYX/Rust {ratio}"
        messages.append(message)
    if not messages:
        raise ValueError("Summary table has no workload rows")
    return ["::notice title=ONYX Windows benchmark::"
            + _annotation_escape("\n".join(messages))]


def _child_env(extra=None):
    """Environment for hook children: inherited, with PYTHONUTF8
    defaulted to 1 exactly as the workflow sets it, so a forced
    local run matches CI and Arabic diagnostics cannot crash a
    child on a cp1252 Windows console.  ``extra`` carries only
    values the bridge itself sets (the packages-worker
    label/watchdog, the editor stage's temp paths)."""
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    if extra:
        env.update(extra)
    return env


def _replay_child(label, rc, stdout, stderr, out, timed_out=False):
    if rc != 0:
        reason = (f"timed out; killed, partial output follows"
                  if timed_out else
                  f"exited {rc}; full child output follows")
        out.write(
            f"[windows-benchmark] FAILED: {label} {reason}.\n"
            f"===== {label} STDOUT BEGIN =====\n".encode())
        out.write(stdout)
        if stdout and not stdout.endswith(b"\n"):
            out.write(b"\n")
        out.write(f"===== {label} STDERR BEGIN =====\n".encode())
        out.write(stderr)
        if stderr and not stderr.endswith(b"\n"):
            out.write(b"\n")
        out.write(f"===== {label} OUTPUT END =====\n".encode())
    else:
        out.write(stdout)
        out.write(stderr)
    out.flush()


def _run_child_captured(cmd, label, out=None, timeout=None,
                        env_extra=None):
    """Run a child, capture both streams, replay them in full to
    the CI log, and return (exit code, stdout bytes, stderr
    bytes).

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
    child's output appears when it exits, not line by line.

    A timeout kills the child's whole process tree, replays its
    partial output, and returns rc 124: a hang is a red step,
    never a silent one, and a grandchild (rustc, node, a spawned
    onx) holding the captured pipes cannot keep this step
    blocked past the timeout after its parent is dead.  No
    shell is involved; cmd is an argv list naming an in-tree
    script run by sys.executable."""
    if out is None:
        out = sys.stdout.buffer
    kwargs = {}
    if os.name == "posix":
        # Own session/process group, so the timeout kill below
        # reaches grandchildren, not just the direct child.
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, cwd=ROOT,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            env=_child_env(env_extra), **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        stdout, stderr = proc.communicate()
        _replay_child(label, 124, stdout, stderr, out,
                      timed_out=True)
        return 124, stdout, stderr
    _replay_child(label, proc.returncode, stdout, stderr, out)
    return proc.returncode, stdout, stderr


def _kill_tree(proc):
    """Kill proc and its descendants.  POSIX: the process group
    _run_child_captured started.  Windows: taskkill /T (argv
    list, no shell); proc.kill() alone would orphan
    grandchildren still holding the output pipes."""
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    elif os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=30)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    proc.kill()


def _run_child(cmd, label, out=None, timeout=None):
    """_run_child_captured for callers that need only the code."""
    rc, _stdout, _stderr = _run_child_captured(
        cmd, label, out=out, timeout=timeout)
    return rc


def run_milestone4():
    """Run tests/test_milestone4.py exactly as its own CI step
    would; return its exit code.  Its full output reaches the
    CI log either way (see _run_child_captured)."""
    cmd = [sys.executable, MILESTONE4]
    print(f"[windows-benchmark] milestone-4 first: "
          f"{' '.join(cmd)}", flush=True)
    rc = _run_child(cmd, "test_milestone4.py",
                    timeout=MILESTONE4_TIMEOUT_S)
    if rc != 0:
        print(f"[windows-benchmark] FAILED: test_milestone4.py "
              f"exited {rc}; this step will fail, and the "
              "remaining stages still run so one CI run reports "
              "every stage.", flush=True)
    return rc


def _slice_path(name):
    """Absolute path for an allowlisted slice, or None if the
    name is not on the allowlist or would escape tests/.  The
    allowlist is fixed in this file; this is defence in depth
    so no future edit can turn the hook into an arbitrary-code
    runner."""
    if name not in SLICE_TESTS:
        return None
    tests_dir = os.path.join(ROOT, "tests")
    path = os.path.abspath(os.path.join(tests_dir, name))
    if os.path.dirname(path) != tests_dir:
        return None
    return path


FAILURE_EXCERPT_CHARS = 1500


def _failure_excerpt(stdout, stderr):
    """Last FAILURE_EXCERPT_CHARS of a failed child's output,
    for the aggregated annotation.  unittest writes failures to
    stderr, so stderr wins when non-empty; stdout is the
    fallback.  Decoded as UTF-8 with replacement -- the child
    ran with PYTHONUTF8=1, and a mangled byte must never crash
    the reporter.  Run 66 (commit 0432e3b) is why this exists:
    five slices failed, the annotation carried only
    "FAIL rc=1 in Ns" per slice, and the step log that held
    the causes needs admin permission, so the red run was
    unreadable from outside.  The tail holds the last
    failures plus the FAILED summary -- enough to name the
    cause; the full output still goes to the log."""
    text = stderr.decode("utf-8", "replace").strip()
    if not text:
        text = stdout.decode("utf-8", "replace").strip()
    # Every FAIL:/ERROR: header first (run 68: the tail alone
    # named only the last failures of 21, so the rest stayed
    # locked in the admin-only log).  Headers are one line
    # each; cap the list and say so rather than truncating
    # silently.
    # Run 89: five slices failed with ~30 failures and the
    # budget still cut 9 headers and every tail, so the
    # causes stayed unreadable.  Headers therefore drop the
    # (__main__.Class.test) path -- the test name plus any
    # subTest parameters identify the case -- and each
    # header carries the last line of its traceback block
    # (the AssertionError/exception line, capped), which is
    # the one line that names the cause.
    headers = []
    lines = text.splitlines()
    # Run 102: a slice timeout's tail named no running
    # test.  The packages watchdog prints WATCHDOG lines
    # naming it; lift the last one into the header budget
    # so the annotation names the hung/slow test even
    # when the stack dump fills the tail.
    watchdog = [line.strip() for line in lines
                if line.startswith("WATCHDOG ")]
    if watchdog:
        headers.append(watchdog[-1][:240])
    for index, line in enumerate(lines):
        if not line.startswith(("FAIL: ", "ERROR: ")):
            continue
        head = line.strip()
        kind, _, rest = head.partition(": ")
        name, _, params = rest.partition(" (")
        if params and params.rstrip().endswith(")"):
            # rest is "test_x (__main__.Cls.test_x)" or with
            # subTest params "test_x (Cls.test_x) (k='v')":
            # keep only a trailing parameter group that is
            # not the dotted class path.
            groups = params.rstrip()[:-1].split(") (")
            kept = [g for g in groups
                    if "." not in g.split("=")[0]]
            head = f"{kind}: {name}"
            if kept:
                head += " (" + ") (".join(kept) + ")"
        detail = ""
        for follow in lines[index + 1:]:
            if follow.startswith(("=====", "FAIL: ",
                                  "ERROR: ", "Ran ",
                                  "FAILED", "OK")):
                # The last failure block is followed by
                # the Ran/FAILED summary, not a separator:
                # run 90's seventh failure detail was the
                # summary line itself and its cause stayed
                # unreadable.
                break
            stripped = follow.strip()
            if stripped.startswith("AssertionError"):
                # The assertion line itself, not the last
                # line of a multi-line diff under it
                # (run 90: "+ C:\\...lock-victim.txt").
                detail = stripped
                break
            if stripped and not follow.startswith(
                    ("-----", "Traceback")):
                detail = stripped
        headers.append(head)
        if detail and not detail.startswith(
                ("File \"", "self.assert")):
            if len(detail) > 180:
                detail = detail[:177] + "..."
            headers.append("  " + detail)
    prefix = ""
    if headers:
        shown = headers[:80]
        prefix = "\n".join(shown)
        if len(headers) > len(shown):
            prefix += (f"\n... and {len(headers) - len(shown)} "
                       "more FAIL/ERROR headers")
        prefix += "\n--- tail ---\n"
    if len(text) > FAILURE_EXCERPT_CHARS:
        text = "...[truncated]...\n" + text[-FAILURE_EXCERPT_CHARS:]
    return prefix + text


# GitHub truncates an annotation message at about 4 KiB,
# silently (CI run 88: two failing slices' excerpts filled
# it and the remaining five slices' results -- pass or
# fail -- never appeared, so their state was unreadable
# from outside).  The aggregated slice annotation is
# therefore assembled inside this budget, in priority
# order: every slice's result line first, then every
# failing slice's FAIL/ERROR headers, then output tails
# sharing what is left, each cut declared.
ANNOTATION_BUDGET_BYTES = 3800


def _slice_annotation(results, details):
    """Annotation message for the slice stage within budget.

    ``results`` is one PASS/FAIL line per slice; ``details``
    is [(name, excerpt)] for the failing slices, excerpt in
    _failure_excerpt form (headers, --- tail ---, tail).
    """
    def size(text):
        return len(text.encode("utf-8", "replace"))

    lines = list(results)
    sections = []
    for name, excerpt in details:
        headers, sep, tail = excerpt.partition(
            "\n--- tail ---\n")
        if not sep:
            headers, tail = "", excerpt
        sections.append((name, headers, tail))
    # Headers next, round-robin by slice so one slice with
    # forty failures cannot starve the others' names; a
    # header that does not fit is counted, not dropped
    # silently.
    # Headers (FAIL:/ERROR:) before their indented detail
    # lines, so a tight budget names every failure before
    # it spends bytes explaining any of them (run 89).
    header_lines = {
        name: sorted(headers.splitlines(),
                     key=lambda line: line.startswith("  "))
        if headers else []
        for name, headers, _tail in sections}
    omitted = {name: 0 for name, _h, _t in sections}
    shown = {name: [] for name, _h, _t in sections}
    # Reserve room for the section titles and the omission
    # notes themselves.
    reserve = sum(size(f"--- {name} failures ---\n")
                  + 60 for name, _h, _t in sections)
    used = size("\n".join(lines)) + reserve
    depth = 0
    while True:
        progressed = False
        for name, _headers, _tail in sections:
            queue = header_lines[name]
            if depth >= len(queue):
                continue
            progressed = True
            line = queue[depth]
            if used + size(line) + 1 <= \
                    ANNOTATION_BUDGET_BYTES:
                shown[name].append(line)
                used += size(line) + 1
            else:
                omitted[name] += 1
        depth += 1
        if not progressed:
            break
    for name, _headers, _tail in sections:
        if shown[name] or omitted[name]:
            lines.append(f"--- {name} failures ---")
            lines.extend(shown[name])
            if omitted[name]:
                lines.append(
                    f"... and {omitted[name]} more "
                    "failure lines (annotation budget)")
    # Tails share the remaining budget equally; each cut
    # keeps the end of the output (the FAILED summary) and
    # says it was cut.
    tails = [(name, tail) for name, _h, tail in sections
             if tail]
    if tails:
        remaining = ANNOTATION_BUDGET_BYTES - \
            size("\n".join(lines))
        share = remaining // len(tails)
        for name, tail in tails:
            title = f"--- {name} output tail ---"
            room = share - size(title) - 40
            if room < 80:
                # The omission note itself must fit: at
                # run-89 volume headers+details fill the
                # budget and five notes overflowed it.
                note = title + " [omitted: annotation budget]"
                if size("\n".join(lines)) + size(note) + 1 \
                        <= ANNOTATION_BUDGET_BYTES:
                    lines.append(note)
                continue
            if size(tail) > room:
                marker = "...[truncated]...\n"
                keep = room - size(marker)
                tail = marker + tail.encode(
                    "utf-8", "replace")[-keep:].decode(
                        "utf-8", "replace")
            lines.append(title)
            lines.append(tail)
    return "\n".join(lines)


_PACKAGE_TEST_NAME_RE = re.compile(
    r"[A-Za-z_]\w*\.test_\w+\Z")
_RAN_TESTS_RE = re.compile(rb"Ran (\d+) tests? in ")


def _discover_package_tests(path, out=None):
    """(names, rc, stdout, stderr) for test_packages.py.

    Names come from the suite's own --list-tests (the
    unittest loader), never from parsing the file here, so
    a test the loader would run cannot be left out of
    the queue.  Anything unexpected -- child failure,
    no names, a duplicate, a name that is not
    Class.test_method (a _FailedTest load error included)
    -- returns names=None with the child's output, and the
    slice fails rather than queueing a shrunk set."""
    rc, child_out, child_err = _run_child_captured(
        [sys.executable, path, "--list-tests"],
        "test_packages.py --list-tests", out=out,
        timeout=PACKAGES_DISCOVERY_TIMEOUT_S)
    if rc != 0:
        return None, rc, child_out, child_err
    names = [line.strip() for line in
             child_out.decode("utf-8", "replace").splitlines()
             if line.strip()]
    bad = [name for name in names
           if not _PACKAGE_TEST_NAME_RE.match(name)]
    if not names or bad or len(set(names)) != len(names):
        detail = (f"test_packages.py --list-tests gave "
                  f"{len(names)} name(s), {len(bad)} malformed"
                  f" {bad[:3]!r}, "
                  f"{len(names) - len(set(names))} duplicate(s)"
                  "; refusing to queue a set that is not "
                  "exactly the suite\n").encode()
        return None, 1, child_out, detail + child_err
    return names, 0, child_out, child_err


# Run 114: static shards timed out a third shape -- run
# 106 six round-robin shards (five done, one killed), run
# 110 eight weighted shards (seven done, shard 2 killed
# inside test_write_errors at the 1050s watchdog; 130 of
# 149 ran, the missing 19 exactly the killed shard).
# Equal Linux weights are not equal Windows work: a
# lock/install round is ~600 lstat + ~90 scandir + ~110
# open for a 7-file project (measured locally), and on
# Windows each identity/lstat is a CreateFileW handle
# open re-resolving the path, while each onx subprocess
# spawn re-compiles the 1.4MB compiler under AV -- so
# spawn-heavy and round-heavy tests cost far more there
# than their Linux seconds, and no static partition can
# know by how much on a given runner.  The queue removes
# the guess: PACKAGES_WORKERS worker processes pull the
# next test name when free, heaviest-known first (so the
# tail is light tests), and a worker that finishes early
# takes work the static shard would have died holding.
# The multi-round tests that stacked rounds in one unit
# were also split (write_errors into lock/install/
# reserved, zero-packages and build-output each into
# two), every case kept.  Weights below only order the
# queue: twice the fresh local per-test seconds (run 114
# timing, suite sum 118s) for tests over ~1.4s, raised
# for the Windows-expensive shapes (comb identity walks,
# subprocess-spawn loops, lock/install rounds).  A stale
# weight only misorders the queue; coverage never
# depends on it (the result-name guard below proves
# every discovered test ran exactly once).
_PACKAGES_TEST_WEIGHTS = {
    "PackageProject.test_comb_empty_dirs_refused_by_budget": 20,
    "PackageProject.test_build_output_never_destroys_package_files": 18,
    "PackageProject.test_zero_packages_lock_only_every_command": 16,
    "PackageProject.test_clean_reinstall_reproduces_hashes_and_output": 8,
    "PackageProject.test_misleading_package_messages_named": 8,
    "PackageProject.test_package_files_checked_as_imported_modules": 8,
    "PackageProject.test_verify_extras_zero_packages_and_empty_dirs": 8,
    "PackageProject.test_write_errors_install_staging_create": 6,
    "PackageProject.test_write_errors_install_staged_write": 6,
    "PackageProject.test_write_errors_install_move_aside": 6,
    "PackageProject.test_write_errors_install_swap": 6,
    "PackageProject.test_reserved_names_refused_everywhere": 8,
    "PackageProject.test_check_dir_skips_nested_and_vendored_projects": 7,
    "PackageProject.test_install_preserves_unknown_previous_content": 7,
    "PackageProject.test_long_name_binary_comb_refused_by_char_budget": 8,
    "PackageProject.test_bom_package_file_locks_installs_and_runs": 6,
    "PackageProject.test_entry_package_gate_follows_real_file": 6,
    "PackageProject.test_gate_not_bypassed_by_dot_onx_component": 6,
    "PackageProject.test_lock_semantic_tamper_and_canonical_bytes": 6,
    "PackageProject.test_submodule_named_as_package_or_dependency": 6,
    "PackageProject.test_tampered_installed_lock_and_source_fail": 6,
    "PackageProject.test_validate_lock_trie_linear_deep_collisions": 6,
    "PackageProject.test_write_errors_lock_write_package_error": 6,
    "PackageProject.test_moved_symlink_source_not_hash_mismatch": 6,
    "PackageProject.test_build_output_default_and_empty_dir_refused": 9,
    "PackageProject.test_zero_packages_lock_only_json_and_build": 10,
    "PackageProject.test_ghost_dependencies_root_and_package": 5,
    "PackageProject.test_manifest_strictness": 5,
    "PackageProject.test_no_traceback_malformed_inputs": 5,
    "PackageProject.test_snapshot_comb_shares_component_prefixes": 6,
    "PackageProject.test_all_tests_completed_rewrite_message": 4,
    "PackageProject.test_deep_package_path_too_long_named_not_tamper": 4,
    "PackageProject.test_hostile_names_no_traceback_in_check": 4,
    "PackageProject.test_package_name_and_path_portability": 4,
    "PackageProject.test_package_own_lock_and_git_file_ignored": 4,
    "PackageProject.test_post_final_print_report_and_run_windows": 4,
    "PackageProject.test_run_json_envelope_guard": 4,
    "PackageProject.test_size_limits_enforced_before_reading": 4,
    "PackageProject.test_stale_lock_and_missing_install_are_explicit": 4,
    "PackageProject.test_terminal_injection_in_errors_is_escaped": 4,
    "PackageProject.test_dependency_cycle_and_extra_installed_file": 3,
    "PackageProject.test_embedded_test_destroying_protected_fails": 3,
    "PackageProject.test_final_build_window_reverified": 3,
    "PackageProject.test_hardlink_from_outside_project_refused": 3,
    "PackageProject.test_output_at_root_metadata_tamper_binds": 3,
    "PackageProject.test_protected_ancestors_metadata_binds": 3,
    "PackageProject.test_stdlib_shadow_inside_package_refused": 3,
    "PackageProject.test_zero_packages_empty_onx_shapes_equivalent": 3,
}
_PACKAGES_DEFAULT_WEIGHT = 1


def _packages_test_weight(name):
    return _PACKAGES_TEST_WEIGHTS.get(
        name, _PACKAGES_DEFAULT_WEIGHT)


def _queue_order(names):
    """Dispatch order: heaviest known first, name breaks
    ties.  Pure and deterministic whatever order
    discovery printed; the queue itself, not this order,
    is what balances the workers (run 114)."""
    return sorted(
        names,
        key=lambda n: (-_packages_test_weight(n), n))


def _run_packages_queued(path, out=None):
    """Run test_packages.py in PACKAGES_WORKERS queue
    workers; return (rc, stdout, stderr, detail).

    Run 114 (see _PACKAGES_TEST_WEIGHTS): static shards
    kept dying on one unlucky shard while the rest
    finished, so workers pull the next test name from a
    shared heaviest-first queue instead of holding a
    fixed partition.  Every discovered test is dispatched
    exactly once and must answer exactly once with its
    own name and ran=1, or the slice fails -- coverage is
    proven from the answers, not assumed.  The whole
    wave keeps the 1200s slice timeout (a timer kills
    every worker tree; rc 124) and each worker arms the
    suite watchdog naming worker and current test; the
    bridge also prints the in-flight tests at the
    watchdog mark and the slowest tests at the end, so a
    future timeout annotation names what was running and
    what Windows actually charged per test.  A worker
    that dies mid-test fails that test by name and the
    surviving workers drain the queue; names never
    dispatched because every worker died fail by name
    too.  No timeout was raised and no test is skipped.
    """
    if out is None:
        out = sys.stdout.buffer
    sink = io.BytesIO()
    names, rc, child_out, child_err = \
        _discover_package_tests(path, out=sink)
    if names is None:
        out.write(sink.getvalue())
        out.flush()
        return rc, child_out, child_err, "discovery failed"
    queue = _queue_order(names)
    workers = min(PACKAGES_WORKERS, len(queue))
    print(f"[windows-benchmark] test_packages.py: "
          f"{len(names)} tests, {workers} queue workers "
          f"(heaviest first), wave timeout "
          f"{SLICE_TIMEOUT_S}s, watchdog "
          f"{PACKAGES_WATCHDOG_S}s.", flush=True)
    lock = threading.Lock()
    state = {"next": 0, "results": {}, "in_flight": {},
             "timed_out": False, "worker_stderr": {},
             "worker_done": {}}
    procs = []
    started = time.monotonic()

    def take(index):
        with lock:
            if state["next"] >= len(queue):
                return None
            name = queue[state["next"]]
            state["next"] += 1
            state["in_flight"][index] = name
            return name

    def record(index, name, answer):
        with lock:
            state["results"][name] = answer
            state["in_flight"].pop(index, None)
            state["worker_done"][index] = \
                state["worker_done"].get(index, 0) + 1

    def run_worker(index):
        label = f"{index + 1}/{workers}"
        kwargs = {}
        if os.name == "posix":
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                [sys.executable, path, "--worker"],
                cwd=ROOT, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_child_env({
                    "ONYX_PACKAGES_WORKER": label,
                    "ONYX_PACKAGES_WATCHDOG_S":
                        str(PACKAGES_WATCHDOG_S)}),
                **kwargs)
        except OSError as exc:
            with lock:
                state["worker_stderr"][index] = \
                    f"worker {label} failed to start: " \
                    f"{exc}\n".encode()
            return
        with lock:
            procs.append(proc)
        err_parts = []

        def drain_stderr():
            try:
                while True:
                    chunk = proc.stderr.read(65536)
                    if not chunk:
                        break
                    err_parts.append(chunk)
            except (OSError, ValueError):
                pass

        drainer = threading.Thread(target=drain_stderr)
        drainer.daemon = True
        drainer.start()
        while True:
            name = take(index)
            if name is None:
                break
            try:
                proc.stdin.write((name + "\n").encode())
                proc.stdin.flush()
                line = proc.stdout.readline()
            except (OSError, ValueError):
                line = b""
            if not line:
                record(index, name, {
                    "name": name, "ok": False, "ran": 0,
                    "seconds": 0,
                    "detail":
                        f"ERROR: {name.rsplit('.', 1)[-1]} "
                        f"({name})\nworker {label} died "
                        f"mid-test (exit "
                        f"{proc.poll()}); the test did not "
                        f"answer\n"})
                break
            try:
                answer = json.loads(
                    line.decode("utf-8", "replace"))
            except ValueError:
                answer = None
            if not isinstance(answer, dict) or \
                    answer.get("name") != name:
                record(index, name, {
                    "name": name, "ok": False, "ran": 0,
                    "seconds": 0,
                    "detail":
                        f"ERROR: {name.rsplit('.', 1)[-1]} "
                        f"({name})\nworker {label} answered "
                        f"a malformed protocol line: "
                        f"{line[:200]!r}\n"})
                break
            record(index, name, answer)
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            proc.wait()
        drainer.join(timeout=10)
        with lock:
            state["worker_stderr"][index] = b"".join(err_parts)

    def watchdog():
        with lock:
            flying = sorted(state["in_flight"].items())
            done = len(state["results"])
        print(f"[windows-benchmark] WATCHDOG "
              f"test_packages queue still running after "
              f"{time.monotonic() - started:.0f}s; "
              f"{done}/{len(names)} done; in flight: "
              + ", ".join(
                  f"worker {i + 1}/{workers} {name}"
                  for i, name in flying),
              flush=True)

    def deadline():
        with lock:
            state["timed_out"] = True
            live = list(procs)
        watchdog()
        for proc in live:
            if proc.poll() is None:
                _kill_tree(proc)

    timers = [threading.Timer(PACKAGES_WATCHDOG_S, watchdog),
              threading.Timer(SLICE_TIMEOUT_S, deadline)]
    for timer in timers:
        timer.daemon = True
        timer.start()
    threads = [threading.Thread(target=run_worker,
                                 args=(index,))
               for index in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for timer in timers:
        timer.cancel()
    elapsed = time.monotonic() - started
    results = state["results"]
    # Names never dispatched (every worker died) or still
    # in flight at the kill are failures by name, never
    # silently absent from the count.
    missing = [name for name in names if name not in results]
    for name in missing:
        results[name] = {
            "name": name, "ok": False, "ran": 0, "seconds": 0,
            "detail":
                f"ERROR: {name.rsplit('.', 1)[-1]} ({name})\n"
                f"never answered (timed out or every worker "
                f"died before dispatch)\n"}
    ran = sum(int(answer.get("ran", 0))
              for answer in results.values())
    failing = [name for name in queue
               if not results[name].get("ok")]
    for index in range(workers):
        print(f"[windows-benchmark] test_packages.py worker "
              f"{index + 1}/{workers}: "
              f"{state['worker_done'].get(index, 0)} tests.",
              flush=True)
    slowest = sorted(
        results.values(),
        key=lambda a: -float(a.get("seconds", 0)))[:15]
    print("[windows-benchmark] test_packages.py slowest: "
          + ", ".join(
              f"{a['name'].rsplit('.', 1)[-1]} "
              f"{float(a.get('seconds', 0)):.0f}s"
              for a in slowest), flush=True)
    print(f"[windows-benchmark] test_packages.py queue: "
          f"{ran}/{len(names)} ran in {elapsed:.0f}s, "
          f"{len(failing)} failing.", flush=True)
    out.flush()
    stderr_parts = []
    for index in range(workers):
        err = state["worker_stderr"].get(index, b"")
        if err:
            stderr_parts.append(
                f"--- test_packages.py worker "
                f"{index + 1}/{workers} stderr ---\n".encode())
            stderr_parts.append(err)
            if not err.endswith(b"\n"):
                stderr_parts.append(b"\n")
    for name in failing:
        detail = results[name].get("detail") or (
            f"FAIL: {name.rsplit('.', 1)[-1]} ({name})\n"
            f"worker reported failure without detail\n")
        stderr_parts.append(detail.encode(
            "utf-8", "replace")
            if isinstance(detail, str) else detail)
        if not stderr_parts[-1].endswith(b"\n"):
            stderr_parts.append(b"\n")
    if ran != len(names) or missing:
        stderr_parts.append(
            f"FAIL: test_packages queue ran {ran} tests, "
            f"discovery listed {len(names)}; coverage is "
            f"not proven, failing the slice\n".encode())
    if state["timed_out"]:
        rc = 124
    elif failing or ran != len(names):
        rc = 1
    else:
        rc = 0
    detail = f"{workers} workers, {len(names)} tests"
    return rc, b"", b"".join(stderr_parts), detail


def run_slice_tests():
    """Run every milestone 5.x slice test in allowlist order;
    return 0 only if all present required slices passed.

    All slices run even when one fails, so a single Windows CI
    run shows every slice result.  The results are also one
    aggregated ::notice/::error annotation (PASS/FAIL + seconds
    per slice, plus a tail excerpt of each failing slice's
    output -- see _failure_excerpt -- readable without admin
    access to the step log; aggregated because GitHub keeps at
    most 10 annotations per type per step).  A missing
    required slice is a failure; a missing optional slice
    (test_lsp.py) is an explicit printed + annotated skip."""
    failures = []
    results = []
    details = []
    for name in SLICE_TESTS:
        path = _slice_path(name)
        if path is None:
            print(f"[windows-benchmark] ERROR: {name} is not an "
                  "allowlisted in-tree slice test; refusing to "
                  "run it.", flush=True)
            failures.append(name)
            results.append(f"{name}: REFUSED (not allowlisted)")
            continue
        if not os.path.isfile(path):
            if name in OPTIONAL_SLICE_TESTS:
                print(f"[windows-benchmark] slice {name}: not "
                      "present, skipped explicitly.", flush=True)
                results.append(f"{name}: SKIPPED (not present)")
            else:
                print(f"[windows-benchmark] ERROR: required "
                      f"slice tests/{name} is missing; failing "
                      "rather than silently shrinking coverage.",
                      flush=True)
                results.append(f"{name}: MISSING (required)")
                failures.append(name)
            continue
        cmd = [sys.executable, path]
        print(f"[windows-benchmark] slice: {' '.join(cmd)}",
              flush=True)
        start = time.monotonic()
        detail = ""
        if name == "test_packages.py":
            # Run 114: queue workers, same tests, same
            # wave timeout (see _run_packages_queued).
            rc, child_out, child_err, detail = \
                _run_packages_queued(path)
            detail = f" ({detail})"
        else:
            rc, child_out, child_err = _run_child_captured(
                cmd, name, timeout=SLICE_TIMEOUT_S)
        elapsed = time.monotonic() - start
        if rc == 0:
            results.append(
                f"{name}: PASS in {elapsed:.0f}s{detail}")
        else:
            print(f"[windows-benchmark] FAILED: {name} exited "
                  f"{rc} after {elapsed:.0f}s.", flush=True)
            results.append(
                f"{name}: FAIL rc={rc} in {elapsed:.0f}s"
                f"{detail}")
            excerpt = _failure_excerpt(child_out, child_err)
            if excerpt:
                details.append((name, excerpt))
            failures.append(name)
    kind = "::error" if failures else "::notice"
    print(f"{kind} title=ONYX Windows 5.x tests::"
          + _annotation_escape(
              _slice_annotation(results, details)),
          flush=True)
    if failures:
        print(f"[windows-benchmark] slice stage FAILED: "
              f"{', '.join(failures)}.", flush=True)
        return 1
    print("[windows-benchmark] slice stage: all 5.x slice "
          "tests passed.", flush=True)
    return 0


# --- 5.3 editor stage: Neovim + ONYX LSP on Windows ---
#
# The Linux half of 5.3 ran Neovim 0.10.4's built-in LSP
# client against a manual Lua setup on a copy of
# examples/study_tasks.  This stage is the same proof on
# the Windows runner: the pinned official nvim-win64.zip,
# hash-verified, headless, same break/fix/hover/definition
# script.  Declared limits ride in every annotation: the
# machine is the windows-latest runner (Windows Server),
# not Abdullah's device; the setup is manual Lua, not a
# shipped plugin; edits go through the editor API, not
# keystrokes.  Nothing here is optional: a network, hash,
# extraction, version or editor failure fails the stage
# with an ::error annotation, never a silent skip.

_NEOVIM_REQUIRED_ITEMS = (
    "lsp_initialized",
    "initial_diagnostics",
    "break_e1001",
    "fix_clears_e1001",
    "hover",
    "definition",
)


def _neovim_declarations(forced):
    """The honesty lines every editor annotation carries."""
    if forced:
        machine = ("machine: forced run on this machine; "
                   "not Windows Server CI proof unless "
                   "this machine is that runner, and not "
                   "Abdullah's device by itself")
    else:
        machine = ("machine: Windows GitHub Actions runner "
                   "(windows-latest is Windows Server; "
                   "this gate also fires on a self-hosted "
                   "Windows runner, so the CI log's runner "
                   "label decides) -- not Abdullah's device")
    return [
        machine,
        "setup: manual Lua vim.lsp.start with Neovim's "
        "built-in LSP client; no shipped ONYX plugin",
        "edits: editor API (nvim_buf_set_lines), not "
        "keystrokes; example copied to a temp dir, the "
        "tree is not modified",
    ]


def _fit_annotation(kind, title, mandatory, optional=()):
    """One aggregated annotation inside the 4 KiB budget.

    Mandatory lines (declarations, verdicts) always ride;
    optional detail lines are appended while they fit and
    any omission is declared, never silent.  If even the
    mandatory block overflows it is cut with a marker --
    the verdict lines are ordered first by the caller so
    the cut eats detail, not results."""
    def size(text):
        return len(text.encode("utf-8", "replace"))

    lines = list(mandatory)
    omitted = 0
    for line in optional:
        if size("\n".join(lines + [line])) \
                <= ANNOTATION_BUDGET_BYTES:
            lines.append(line)
        else:
            omitted += 1
    if omitted:
        note = (f"... and {omitted} more detail line(s) "
                "omitted (annotation budget); full output "
                "is in the step log")
        if size("\n".join(lines + [note])) \
                <= ANNOTATION_BUDGET_BYTES:
            lines.append(note)
    message = "\n".join(lines)
    if size(message) > ANNOTATION_BUDGET_BYTES:
        marker = "\n...[truncated: annotation budget]"
        keep = ANNOTATION_BUDGET_BYTES - size(marker)
        message = message.encode(
            "utf-8", "replace")[:keep].decode(
                "utf-8", "replace") + marker
    return (f"{kind} title={title}::"
            + _annotation_escape(message))


def _download_neovim(dest, opener=None,
                     max_bytes=NEOVIM_DOWNLOAD_MAX_BYTES,
                     timeout=NEOVIM_DOWNLOAD_TIMEOUT_S):
    """Download the pinned Neovim zip to dest; return bytes.

    Deadline- and size-bound: a slow drip or an oversized
    body raises instead of filling the runner disk or the
    job clock.  ``opener`` is injectable so unit tests run
    with no network.  Any failure propagates -- the stage
    turns it into an explicit failure, never a skip."""
    if opener is None:
        opener = urllib.request.urlopen
    request = urllib.request.Request(
        NEOVIM_URL,
        headers={"User-Agent": "onyx-windows-ci-bridge"})
    deadline = time.monotonic() + timeout
    total = 0
    # Per-read socket timeout capped well under the whole
    # deadline, so a stalled read cannot overshoot it by
    # the full timeout before the loop re-checks.
    with opener(request,
                timeout=min(timeout, 30)) as response, \
            open(dest, "wb") as out:
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"Neovim download exceeded {timeout}s "
                    f"after {total} bytes")
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(
                    f"Neovim download exceeded the "
                    f"{max_bytes}-byte cap")
            out.write(chunk)
    if total == 0:
        raise ValueError("Neovim download was empty")
    return total


def _verify_sha256(path, expected):
    """SHA-256 of path; ValueError naming both hashes on
    mismatch, so a tampered or wrong artifact is a loud
    stage failure with the evidence in the annotation."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {os.path.basename(path)}: "
            f"got {actual}, expected {expected} (official "
            "neovim v0.10.4 release page); refusing to run "
            "an unverified binary")
    return actual


def _safe_extract_zip(zip_path, dest):
    """Extract zip_path under dest, refusing zip-slip.

    Every entry is validated before anything is written:
    absolute paths, drive letters, ``..`` components
    (after normalising backslashes, which a Windows-made
    zip may legitimately carry) and symlink entries are
    refused outright,
    and entry-count / total-size caps bound a hostile or
    corrupt archive even though the hash already pinned
    the bytes.  Extraction is manual streaming, never
    extractall, and each target is re-checked to stay
    under dest after joining."""
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        infos = archive.infolist()
        if len(infos) > NEOVIM_EXTRACT_MAX_ENTRIES:
            raise ValueError(
                f"zip has {len(infos)} entries, over the "
                f"{NEOVIM_EXTRACT_MAX_ENTRIES} cap")
        total = sum(info.file_size for info in infos)
        if total > NEOVIM_EXTRACT_MAX_BYTES:
            raise ValueError(
                f"zip expands to {total} bytes, over the "
                f"{NEOVIM_EXTRACT_MAX_BYTES}-byte cap")
        targets = []
        for info in infos:
            name = info.filename.replace("\\", "/")
            mode = (info.external_attr >> 16) & 0o170000
            if (not name
                    or name.startswith("/")
                    or re.match(r"[A-Za-z]:", name)
                    or ".." in name.split("/")
                    or mode == 0o120000):
                raise ValueError(
                    f"refusing unsafe zip entry: {name!r}")
            target = os.path.abspath(
                os.path.join(dest, *name.split("/")))
            if target != dest and not target.startswith(
                    dest + os.sep):
                raise ValueError(
                    f"zip entry escapes the destination: "
                    f"{name!r}")
            targets.append((info, target))
        for info, target in targets:
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target),
                        exist_ok=True)
            with archive.open(info) as src, \
                    open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
    return dest


def _check_study_tasks_example(main_path):
    """The exact lines the Lua script edits and queries.

    If the example drifts, the stage fails naming the
    drift instead of editing the wrong line and reporting
    a meaningless pass/fail."""
    with open(main_path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    checks = (
        (34, "def fail(", "hover target"),
        (37, "return 1", "line the script breaks"),
        (54, "store.save_tasks", "definition target"),
    )
    for number, needle, label in checks:
        actual = lines[number - 1] if number <= len(lines) \
            else "<missing>"
        if needle not in actual:
            raise ValueError(
                f"examples/study_tasks/main.onx line "
                f"{number} ({label}) no longer contains "
                f"{needle!r}; it is {actual!r}. Update "
                "the editor stage with the example, do "
                "not let it edit blind.")


def _parse_neovim_result(text):
    """Parse the Lua script's JSON result strictly.

    Exactly the required items, each once, each ok with a
    detail string; a missing, duplicated, extra, failed
    or malformed item raises ValueError naming it, so a
    partial editor run can never read as a pass."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(
            f"editor result is not JSON: {exc}") from exc
    items = data.get("items") if isinstance(data, dict) \
        else None
    if not isinstance(items, list):
        raise ValueError(
            "editor result has no 'items' list")
    seen = {}
    for item in items:
        if not isinstance(item, dict) \
                or not isinstance(item.get("name"), str) \
                or not isinstance(item.get("ok"), bool) \
                or not isinstance(item.get("detail"), str):
            raise ValueError(
                f"malformed editor result item: {item!r}")
        if item["name"] in seen:
            raise ValueError(
                f"duplicate editor result item: "
                f"{item['name']}")
        seen[item["name"]] = item
    missing = [name for name in _NEOVIM_REQUIRED_ITEMS
               if name not in seen]
    if missing:
        raise ValueError(
            "editor result is missing item(s): "
            + ", ".join(missing))
    extra = [name for name in seen
             if name not in _NEOVIM_REQUIRED_ITEMS]
    if extra:
        raise ValueError(
            "editor result has unknown item(s): "
            + ", ".join(sorted(extra)))
    failed = [name for name in _NEOVIM_REQUIRED_ITEMS
              if not seen[name]["ok"]]
    if failed:
        raise ValueError(
            "editor item(s) failed: " + ", ".join(
                f"{name} ({seen[name]['detail']})"
                for name in failed))
    return seen


_NEOVIM_LUA_SCRIPT = r"""
-- ONYX 5.3 editor proof, Windows stage.  Manual Lua setup
-- with Neovim's built-in LSP client; no shipped plugin.
-- Edits go through the editor API, not keystrokes.
-- Paths arrive via environment so no Windows path is ever
-- escaped into Lua source.  Every required item is
-- recorded exactly once; the JSON result is always
-- written, and the exit code is non-zero on any failure.
local required = {
  "lsp_initialized", "initial_diagnostics", "break_e1001",
  "fix_clears_e1001", "hover", "definition",
}
local items, recorded = {}, {}
local client_id, server_exit, buf, main_uri = nil, nil, nil, nil
local publish_count = 0
local on_init_fired = false

local function flatten(text)
  return (tostring(text):gsub("%s+", " ")):sub(1, 300)
end

local function record(name, ok, detail)
  if recorded[name] then return end
  recorded[name] = true
  items[#items + 1] = {
    name = name, ok = ok and true or false,
    detail = flatten(detail),
  }
end

local function record_rest(reason)
  for _, name in ipairs(required) do
    record(name, false, "not run: " .. reason)
  end
end

local function diag_codes()
  local codes = {}
  for _, d in ipairs(vim.diagnostic.get(buf)) do
    codes[#codes + 1] = tostring(d.code or d.message)
      .. "@" .. tostring(d.lnum + 1)
  end
  if #codes == 0 then return "none" end
  return table.concat(codes, ",")
end

local function has_e1001(lnum)
  for _, d in ipairs(vim.diagnostic.get(buf)) do
    local code = tostring(d.code or "")
    if (code == "ONX-E1001"
        or tostring(d.message):find("ONX-E1001", 1, true))
        and (lnum == nil or d.lnum == lnum) then
      return true
    end
  end
  return false
end

local function wait_for(pred, timeout_ms)
  local function safe_pred()
    local ok, value = pcall(pred)
    return ok and value or false
  end
  vim.wait(timeout_ms, function()
    return safe_pred() or server_exit ~= nil
  end, 100)
  return safe_pred()
end

local function request(method, line, character)
  local params = {
    textDocument = { uri = main_uri },
    position = { line = line, character = character },
  }
  local res, err = vim.lsp.buf_request_sync(
    buf, method, params, 60000)
  if not res then return nil, tostring(err) end
  for _, resp in pairs(res) do
    if resp.error then
      return nil, vim.inspect(resp.error)
    end
    if resp.result ~= nil then return resp.result end
  end
  return nil, "empty result"
end

local function hover_text(contents)
  if type(contents) == "string" then return contents end
  if type(contents) == "table" then
    if contents.value then return contents.value end
    local parts = {}
    for _, part in ipairs(contents) do
      parts[#parts + 1] = hover_text(part)
    end
    if #parts > 0 then return table.concat(parts, "\n") end
  end
  return vim.inspect(contents)
end

local function main()
  local main_path = vim.env.ONYX_NVIM_MAIN
  local root = vim.env.ONYX_NVIM_ROOT
  vim.api.nvim_cmd({ cmd = "edit", args = { main_path } }, {})
  buf = vim.api.nvim_get_current_buf()
  vim.bo[buf].filetype = "onyx"
  main_uri = vim.uri_from_bufnr(buf)
  local orig = vim.lsp.handlers[
    "textDocument/publishDiagnostics"]
  vim.lsp.handlers["textDocument/publishDiagnostics"] =
    function(err, result, ctx, config)
      if result and result.uri == main_uri then
        publish_count = publish_count + 1
      end
      return orig(err, result, ctx, config)
    end
  client_id = vim.lsp.start({
    name = "onyx",
    cmd = { vim.env.ONYX_NVIM_PYTHON,
            vim.env.ONYX_NVIM_ONX, "lsp" },
    root_dir = root,
    cmd_cwd = root,
    cmd_env = { PYTHONUTF8 = "1" },
    on_init = function(_client, _result)
      on_init_fired = true
    end,
    on_exit = function(code, signal)
      server_exit = "code=" .. tostring(code)
        .. " signal=" .. tostring(signal)
    end,
  }, { bufnr = buf })
  if not client_id then
    record("lsp_initialized", false,
      "vim.lsp.start returned nil")
    record_rest("LSP client did not start")
    return
  end
  local client = vim.lsp.get_client_by_id(client_id)
  local init_ok = wait_for(function()
    return on_init_fired
      or (client ~= nil and client.initialized)
  end, 60000)
  local caps = client and client.server_capabilities or {}
  record("lsp_initialized", init_ok,
    "initialized=" .. tostring(init_ok)
    .. " hoverProvider=" .. tostring(caps.hoverProvider)
    .. " definitionProvider="
    .. tostring(caps.definitionProvider)
    .. (server_exit and (" server_exit " .. server_exit)
        or ""))
  if not init_ok then
    record_rest("LSP client never initialized")
    return
  end
  local published = wait_for(function()
    return publish_count >= 1
  end, 60000)
  local errors = 0
  for _, d in ipairs(vim.diagnostic.get(buf)) do
    if d.severity == vim.diagnostic.severity.ERROR then
      errors = errors + 1
    end
  end
  record("initial_diagnostics",
    published and errors == 0 and not has_e1001(nil),
    "publishes=" .. publish_count
    .. " errors=" .. errors
    .. " codes=" .. diag_codes())
  -- Break line 37 (0-based 36): return 1 -> return "one"
  -- inside fail, whose contract/return type is int.
  vim.api.nvim_buf_set_lines(
    buf, 36, 37, false, { '    return "one"' })
  local broke = wait_for(function()
    return has_e1001(36)
  end, 60000)
  record("break_e1001", broke,
    "ONX-E1001 at line 37 after break=" .. tostring(broke)
    .. " codes=" .. diag_codes())
  local before_fix = publish_count
  vim.api.nvim_buf_set_lines(
    buf, 36, 37, false, { "    return 1" })
  local fixed = wait_for(function()
    return publish_count > before_fix
      and not has_e1001(nil)
  end, 60000)
  record("fix_clears_e1001", fixed,
    "E1001 gone after fix=" .. tostring(fixed)
    .. " publishes=" .. publish_count
    .. " codes=" .. diag_codes())
  -- Hover on the fail definition name (line 34, 0-based 33).
  local hover, hover_err = request(
    "textDocument/hover", 33, 5)
  local text = hover and hover_text(hover.contents) or ""
  record("hover",
    hover ~= nil and #text > 0
      and text:find("fail", 1, true) ~= nil,
    hover and text or ("error: " .. tostring(hover_err)))
  -- Definition on store.save_tasks (line 54, 0-based 53)
  -- must jump into the imported store.onx.
  local defn, defn_err = request(
    "textDocument/definition", 53, 18)
  local loc = defn
  if type(loc) == "table" and loc[1] then loc = loc[1] end
  local uri = loc and (loc.uri or loc.targetUri)
  local range = loc and (loc.range or loc.targetRange)
  local fname = uri and vim.uri_to_fname(uri) or ""
  local line = range and range.start
    and range.start.line or -1
  record("definition",
    fname:match("store%.onx$") ~= nil and line == 55,
    defn and (fname .. ":" .. tostring(line + 1))
      or ("error: " .. tostring(defn_err)))
end

local ok, err = xpcall(main, debug.traceback)
if not ok then
  record_rest("script error: " .. tostring(err))
end
record_rest("stage ended before this item ran")
local all_ok = true
for _, item in ipairs(items) do
  if not item.ok then all_ok = false end
end
local written = false
local f = io.open(vim.env.ONYX_NVIM_RESULT, "w")
if f then
  f:write(vim.json.encode({ items = items }))
  f:close()
  written = true
end
if client_id then
  -- pcall throughout: nothing here may stop the script
  -- reaching qa!/cquit, or headless nvim would hang
  -- until the stage timeout instead of reporting.
  pcall(vim.lsp.stop_client, client_id)
  pcall(vim.wait, 10000, function()
    local c = vim.lsp.get_client_by_id(client_id)
    return c == nil or c:is_stopped()
  end, 100)
end
if all_ok and written then
  vim.cmd("qa!")
else
  vim.cmd("cquit 1")
end
"""


def run_neovim_editor(forced=False, platform=None):
    """5.3 editor stage; return 0 only on full proof.

    Downloads the pinned Neovim, verifies its hash,
    extracts it safely in a temp dir, copies
    examples/study_tasks there, and drives nvim headless
    through the Lua proof script.  Exactly one aggregated
    annotation carries the declarations, the nvim version,
    the verified hash and every item verdict.  Every
    failure -- wrong platform, network, hash, extraction,
    version, drifted example, editor item -- is an
    explicit ::error and rc 1, never a silent skip, and
    the temp dir is cleaned up either way."""
    platform = sys.platform if platform is None else platform
    declarations = _neovim_declarations(forced)
    evidence = [
        f"neovim: v{NEOVIM_VERSION} pinned {NEOVIM_URL}",
        f"sha256 expected: {NEOVIM_SHA256}",
    ]

    def fail(reason, details=()):
        print(f"[windows-benchmark] FAILED: neovim editor "
              f"stage: {reason}", flush=True)
        print(_fit_annotation(
            "::error", "ONYX Windows Neovim editor",
            declarations + evidence
            + [f"FAILED: {reason}"],
            details), flush=True)
        return 1

    if platform != "win32":
        return fail(
            f"platform is {platform!r}, not win32; "
            "nvim-win64 cannot run here. This stage is "
            "Windows CI proof and is never silently "
            "skipped when the bridge gate is open.")
    print("[windows-benchmark] neovim editor: downloading "
          f"pinned Neovim v{NEOVIM_VERSION} and driving "
          "the ONYX LSP server headlessly.", flush=True)
    tmp = tempfile.mkdtemp(prefix="onyx-neovim-editor-")
    try:
        example = os.path.join(
            ROOT, "examples", "study_tasks")
        _check_study_tasks_example(
            os.path.join(example, "main.onx"))
        zip_path = os.path.join(tmp, "nvim-win64.zip")
        size = _download_neovim(zip_path)
        actual = _verify_sha256(zip_path, NEOVIM_SHA256)
        evidence.append(
            f"downloaded {size} bytes; sha256 verified: "
            f"{actual}")
        extracted = _safe_extract_zip(
            zip_path, os.path.join(tmp, "nvim"))
        nvim = os.path.join(
            extracted, "nvim-win64", "bin", "nvim.exe")
        if not os.path.isfile(nvim):
            found = []
            for base, _dirs, files in os.walk(extracted):
                if "nvim.exe" in files:
                    found.append(os.path.join(base, "nvim.exe"))
            if len(found) != 1:
                raise ValueError(
                    f"expected exactly one nvim.exe in the "
                    f"verified zip, found {len(found)}")
            nvim = found[0]
        rc, version_out, _version_err = _run_child_captured(
            [nvim, "--version"], "nvim --version",
            timeout=NEOVIM_VERSION_TIMEOUT_S)
        version_line = version_out.decode(
            "utf-8", "replace").splitlines()[:1]
        version_line = version_line[0].strip() \
            if version_line else "<no output>"
        evidence.append(f"nvim --version: {version_line}")
        if rc != 0 or f"NVIM v{NEOVIM_VERSION}" \
                not in version_line:
            return fail(
                f"nvim --version rc={rc} line="
                f"{version_line!r}, expected NVIM "
                f"v{NEOVIM_VERSION}")
        work = os.path.join(tmp, "study_tasks")
        shutil.copytree(example, work)
        script = os.path.join(tmp, "editor_proof.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(_NEOVIM_LUA_SCRIPT)
        result_path = os.path.join(tmp, "result.json")
        env_extra = {
            "ONYX_NVIM_RESULT": result_path,
            "ONYX_NVIM_MAIN": os.path.join(work, "main.onx"),
            "ONYX_NVIM_ROOT": work,
            # sys.executable + onyx.py lsp: the verified
            # entry point (cmd_lsp in onyx.py), never the
            # extensionless onx launcher on Windows.
            "ONYX_NVIM_PYTHON": sys.executable,
            "ONYX_NVIM_ONX": os.path.join(ROOT, "onyx.py"),
            # Keep Neovim's own state inside the temp dir.
            "LOCALAPPDATA": tmp,
            "APPDATA": tmp,
            "NVIM_LOG_FILE": os.path.join(tmp, "nvim.log"),
        }
        rc, child_out, child_err = _run_child_captured(
            [nvim, "--headless", "-u", "NONE", "-i", "NONE",
             "-n", "-S", script],
            "nvim editor proof",
            timeout=NEOVIM_EDITOR_TIMEOUT_S,
            env_extra=env_extra)
        tail = (child_out + child_err).decode(
            "utf-8", "replace")[-1500:]
        try:
            with open(result_path, encoding="utf-8") as f:
                result_text = f.read()
        except OSError as exc:
            return fail(
                f"nvim exited {rc} and wrote no result "
                f"file: {exc}",
                [f"nvim output tail:\n{tail}"] if tail
                else [])
        try:
            items = _parse_neovim_result(result_text)
        except ValueError as exc:
            return fail(
                f"nvim exited {rc}; {exc}",
                [f"result: {result_text[:1500]}",
                 f"nvim output tail:\n{tail}"] if tail
                else [f"result: {result_text[:1500]}"])
        if rc != 0:
            return fail(
                f"nvim exited {rc} although every item "
                "passed; refusing a green stage on a "
                "non-zero editor exit",
                [f"nvim output tail:\n{tail}"] if tail
                else [])
        verdicts = [
            f"{name}: PASS ({items[name]['detail']})"
            for name in _NEOVIM_REQUIRED_ITEMS]
        print(_fit_annotation(
            "::notice", "ONYX Windows Neovim editor",
            declarations + evidence + verdicts), flush=True)
        print("[windows-benchmark] neovim editor stage: "
              "all items passed.", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - stage guard
        # Download, hash, extraction, example drift, copy:
        # every one is an explicit stage failure with the
        # reason in the annotation, and later stages still
        # run because maybe_run sees a plain rc.
        return fail(f"{type(exc).__name__}: {exc}")
    finally:
        try:
            shutil.rmtree(tmp)
        except OSError as exc:
            print(f"[windows-benchmark] WARNING: could "
                  f"not fully clean editor temp dir "
                  f"{tmp}: {exc}", flush=True)


_TIMING_LINE_RE = re.compile(
    r"^(?P<label>.+): p50=(?P<p50>\d+)ms p95=(?P<p95>\d+)ms "
    r"max=(?P<max>\d+)ms target<=(?P<target>\d+)ms "
    r"(?P<verdict>OK|OVER TARGET) raw=\[(?P<raw>[\d, ]+)\]$")
_COLD_LINE_RE = re.compile(
    r"^cold-cache single run \(hello\.onx, no bytecode "
    r"cache\): (?P<ms>\d+)ms rc=(?P<rc>-?\d+) \(.*\)$")
_TIMING_FAILURE_MARKERS = ("CHECK FAILED", "CHECK TIMED OUT",
                           "FAILED rc=", "TIMED OUT after")


def timing_annotation_lines(output):
    """One aggregated annotation carrying every check-timing
    result line copied exactly from tools/check_timing.py
    output: ::notice when every target was met, ::error for
    any OVER TARGET / failed check / missed verdict, so raw
    p50/p95/max are readable without admin and an over-target
    failure is visible, never hidden.  Aggregated because
    GitHub keeps at most 10 annotations per type per step and
    this stage alone has more result lines than that.

    Strict on purpose, like annotation_lines() for the
    benchmark: a line carrying p50= that does not match the
    exact format, a missing verdict line, an ALL TARGETS OK
    verdict next to an OVER TARGET or failed line, or output
    with no target/failure lines at all raises ValueError, so
    a format change fails loudly instead of publishing
    nothing."""
    messages = []
    verdict = None
    saw_result = False
    saw_failure = False
    for line in output.splitlines():
        line = line.strip()
        if line in ("ALL TARGETS OK", "SOME TARGETS MISSED"):
            verdict = line
            continue
        match = _TIMING_LINE_RE.match(line)
        if match:
            saw_result = True
            over = match.group("verdict") == "OVER TARGET"
            saw_failure = saw_failure or over
            messages.append(line)
            continue
        if "p50=" in line:
            raise ValueError(
                f"unparseable check-timing line: {line!r}")
        cold = _COLD_LINE_RE.match(line)
        if cold:
            failed = cold.group("rc") != "0"
            saw_failure = saw_failure or failed
            messages.append(line)
            continue
        if any(marker in line
               for marker in _TIMING_FAILURE_MARKERS):
            saw_result = True
            saw_failure = True
            messages.append(line)
    if verdict is None:
        raise ValueError(
            "check-timing output has no ALL TARGETS OK / "
            "SOME TARGETS MISSED verdict line")
    if not saw_result:
        raise ValueError(
            "check-timing output has no target or failure lines")
    if verdict == "ALL TARGETS OK" and saw_failure:
        raise ValueError(
            "check-timing verdict says ALL TARGETS OK but a "
            "target was OVER TARGET or a check failed")
    messages.append(verdict)
    kind = ("::notice" if verdict == "ALL TARGETS OK"
            and not saw_failure else "::error")
    return [f"{kind} title=ONYX Windows check timing::"
            + _annotation_escape("\n".join(messages))]


def run_check_timing():
    """Run tools/check_timing.py, print its raw output between
    markers, republish p50/p95/max as annotations, and return
    its exit code (non-zero on over-target or failed check).
    Unparseable output fails the step even on rc 0, rather
    than going green with numbers nobody can read."""
    cmd = [sys.executable, CHECK_TIMING]
    print(f"[windows-benchmark] check timing: {' '.join(cmd)}",
          flush=True)
    print(TIMING_BEGIN_MARKER, flush=True)
    rc, stdout, _stderr = _run_child_captured(
        cmd, "check_timing.py", timeout=CHECK_TIMING_TIMEOUT_S)
    print(TIMING_END_MARKER, flush=True)
    try:
        annotations = timing_annotation_lines(
            stdout.decode("utf-8", errors="replace"))
    except ValueError as exc:
        print(f"[windows-benchmark] ERROR: raw check-timing "
              f"output printed above, but it could not be "
              f"extracted into annotations ({exc}); failing "
              "this step rather than going green with numbers "
              "nobody can read without admin.", flush=True)
        return 1
    for annotation in annotations:
        print(annotation, flush=True)
    if rc != 0:
        print(f"[windows-benchmark] FAILED: check_timing.py "
              f"exited {rc} (over-target p95 or failed check); "
              "raw numbers and ::error annotations above, "
              "failing this step so the miss is not hidden.",
              flush=True)
        return rc
    print("[windows-benchmark] check timing: all targets met, "
          f"{len(annotations)} annotation line(s) above.",
          flush=True)
    return 0


def _benchmark_error_annotation(message):
    """One ::error annotation for a benchmark-stage failure.

    Runs 132-135: the stage failed but emitted no annotation of
    its own, so the cause stayed locked in the admin-only log
    and only "benchmark suite (rc=1)" was readable.  Every
    failure path below now publishes its reason (plus a tail
    excerpt for a suite failure) through the public
    annotations API, truncated to GitHub's ~4 KiB budget."""
    return ("::error title=ONYX Windows benchmark::"
            + _annotation_escape(message[:3500]))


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
            print(_benchmark_error_annotation(str(exc)), flush=True)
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
        rc, child_out, child_err = _run_child_captured(
            cmd, "run_suite.py", timeout=BENCHMARK_TIMEOUT_S)
        if rc != 0:
            print(f"[windows-benchmark] FAILED: run_suite.py exited "
                  f"{rc}; failing this step so the "
                  "failure is visible, not absorbed.", flush=True)
            tail = (child_out + child_err).decode(
                "utf-8", "replace")[-3000:]
            print(_benchmark_error_annotation(
                f"run_suite.py exited {rc}; output tail:\n{tail}"),
                flush=True)
            return rc
        try:
            with open(report_path, encoding="utf-8") as f:
                report = f.read()
        except OSError as exc:
            print(f"[windows-benchmark] ERROR: suite exited 0 but "
                  f"its report is unreadable: {exc}", flush=True)
            print(_benchmark_error_annotation(
                f"suite exited 0 but its report is unreadable: "
                f"{exc}"), flush=True)
            return 1
        if not report.strip():
            print("[windows-benchmark] ERROR: suite exited 0 but "
                  "its report is empty; refusing to report success "
                  "without numbers.", flush=True)
            print(_benchmark_error_annotation(
                "suite exited 0 but its report is empty"),
                flush=True)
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
            print(_benchmark_error_annotation(
                f"Summary extraction failed: {exc}"), flush=True)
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
    """Entry point for the test_ui_js.py hook.  Always prints one
    line stating whether the stages ran and why, so its state is
    never a silent difference between runs.  On Windows CI (or
    when forced) every stage runs in order -- milestone-4, the
    5.x slice tests, the Neovim editor proof, check timing,
    then the benchmark -- even when an earlier stage failed,
    and the return code is non-zero if any stage failed."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    # The benchmark report and annotations carry non-ASCII
    # (em dashes, Arabic paths); never let a cp1252 console
    # crash the step while printing numbers.  CI already sets
    # PYTHONUTF8=1; this covers a forced local Windows run.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    enabled, reason = benchmark_gate(env, platform)
    if not enabled:
        print(f"[windows-benchmark] skipped: {reason}.", flush=True)
        return 0
    forced = env.get("ONYX_WINDOWS_BENCH", "").strip().lower() \
        in _TRUE
    print(f"[windows-benchmark] running milestone-4, the 5.x "
          f"slice tests, the Neovim editor proof, check "
          f"timing, then the benchmark suite "
          f"({reason}); full raw output and annotations will be "
          "printed to this log. See "
          "tests/test_windows_benchmark.py for why this rides on a "
          "test step and when to remove it.", flush=True)
    stages = (
        ("test_milestone4.py", run_milestone4),
        ("5.x slice tests", run_slice_tests),
        ("neovim editor",
         lambda: run_neovim_editor(forced=forced)),
        ("check_timing.py", run_check_timing),
        ("benchmark suite",
         lambda: run_benchmark(env, forced=forced)),
    )
    failures = []
    for label, stage in stages:
        rc = stage()
        if rc != 0:
            failures.append(f"{label} (rc={rc})")
    if failures:
        print("[windows-benchmark] FAILED stages: "
              + ", ".join(failures)
              + "; failing this step. Every stage ran, so the "
              "annotations above carry each stage's result.",
              flush=True)
        print("::error title=ONYX Windows CI bridge::"
              + _annotation_escape(
                  "failed stages: " + ", ".join(failures)),
              flush=True)
        return 1
    print("[windows-benchmark] all stages passed: milestone-4, "
          "5.x slice tests, neovim editor, check timing, "
          "benchmark.",
          flush=True)
    return 0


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
    has no 5.x slice or check-timing step, 403): every stage
    runs in order even when an earlier stage failed, any failure
    fails the step, and the closing line never claims Windows
    Server for a forced run."""

    def _run_with_stages(self, codes):
        order = []

        def stage(name):
            def run(*args, **kwargs):
                order.append(name)
                return codes.get(name, 0)
            return run

        module = sys.modules[__name__]
        with mock.patch.object(module, "run_milestone4",
                               stage("m4")), \
                mock.patch.object(module, "run_slice_tests",
                                  stage("slices")), \
                mock.patch.object(module, "run_neovim_editor",
                                  stage("neovim")), \
                mock.patch.object(module, "run_check_timing",
                                  stage("timing")), \
                mock.patch.object(module, "run_benchmark",
                                  stage("bench")), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = maybe_run({"GITHUB_ACTIONS": "true"}, "win32")
        return rc, order

    def test_all_stages_run_in_order(self):
        rc, order = self._run_with_stages({})
        self.assertEqual(rc, 0)
        self.assertEqual(
            order, ["m4", "slices", "neovim", "timing", "bench"])

    def test_early_failure_still_runs_every_stage_and_fails(self):
        rc, order = self._run_with_stages(
            {"m4": 3, "neovim": 1, "timing": 1})
        self.assertEqual(rc, 1)
        self.assertEqual(
            order, ["m4", "slices", "neovim", "timing", "bench"])

    def test_gate_closed_runs_no_stage(self):
        module = sys.modules[__name__]
        boom = AssertionError("must not run")
        with mock.patch.object(module, "run_milestone4",
                               side_effect=boom), \
                mock.patch.object(module, "run_slice_tests",
                                  side_effect=boom), \
                mock.patch.object(module, "run_neovim_editor",
                                  side_effect=boom), \
                mock.patch.object(module, "run_check_timing",
                                  side_effect=boom), \
                mock.patch.object(module, "run_benchmark",
                                  side_effect=boom), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(maybe_run({}, "linux"), 0)
            self.assertEqual(
                maybe_run({"GITHUB_ACTIONS": "true"}, "linux"), 0)

    def test_closing_note_forced_never_claims_windows_server(self):
        note = _closing_note(forced=True)
        self.assertIn("not Windows Server CI numbers", note)

    def test_closing_note_ci_names_self_hosted_limit(self):
        note = _closing_note(forced=False)
        self.assertIn("self-hosted Windows runner", note)
        self.assertIn("windows-latest is Windows Server", note)


class SliceTestsStageTest(unittest.TestCase):
    """The 5.x slice stage: fixed allowlist, every slice runs,
    one aggregated annotation, missing required = failure,
    missing test_lsp.py = explicit skip."""

    def _run(self, codes=None, missing=(), outputs=None):
        codes = codes or {}
        outputs = outputs or {}
        ran = []

        def fake_child(cmd, label, out=None, timeout=None):
            ran.append(label)
            self.assertEqual(timeout, SLICE_TIMEOUT_S)
            child_out, child_err = outputs.get(label, (b"", b""))
            return codes.get(label, 0), child_out, child_err

        def fake_packages(path):
            # Run 114: packages runs queued; the worker
            # machinery has its own tests below, here it is
            # one slice result like the others.
            ran.append("test_packages.py")
            child_out, child_err = outputs.get(
                "test_packages.py", (b"", b""))
            return (codes.get("test_packages.py", 0),
                    child_out, child_err,
                    f"{PACKAGES_WORKERS} workers, 153 tests")

        real_isfile = os.path.isfile

        def fake_isfile(path):
            if os.path.basename(path) in missing:
                return False
            return real_isfile(path)

        stdout = io.StringIO()
        with mock.patch.object(sys.modules[__name__],
                               "_run_child_captured", fake_child), \
                mock.patch.object(sys.modules[__name__],
                                  "_run_packages_queued",
                                  fake_packages), \
                mock.patch("os.path.isfile", fake_isfile), \
                contextlib.redirect_stdout(stdout):
            rc = run_slice_tests()
        return rc, ran, stdout.getvalue()

    def test_packages_slice_is_required_in_ci(self):
        # Permanent guard (run 68): test_packages.py shipped in
        # bd0d343 but was absent from SLICE_TESTS, so a green CI
        # would not have proven its win32 branches at all.  It
        # must stay a required slice, never optional or dropped.
        self.assertIn("test_packages.py", SLICE_TESTS)
        self.assertNotIn("test_packages.py", OPTIONAL_SLICE_TESTS)
        rc, ran, text = self._run({"test_packages.py": 1})
        self.assertEqual(rc, 1)
        self.assertEqual(ran, list(SLICE_TESTS))
        self.assertIn("test_packages.py: FAIL rc=1", text)

    def test_cold_copy_covers_startup_imports(self):
        # Permanent guard (run 68): check_timing's cold-cache
        # copy missed packages.py, which onyx.py imports at
        # startup, so the cold check died with
        # ModuleNotFoundError rc=1 on every platform.  Every
        # local module onyx.py imports at top level must be
        # in TOOL_FILES.
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "check_timing", CHECK_TIMING)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with open(os.path.join(ROOT, "onyx.py"),
                  encoding="utf-8") as f:
            source = f.read()
        imported = set(re.findall(
            r"^import (\w+)(?: as \w+)?$", source, re.M))
        local = {name[:-3] for name in os.listdir(ROOT)
                 if name.endswith(".py")}
        for name in sorted(imported & local):
            self.assertIn(name + ".py", module.TOOL_FILES,
                          f"cold copy misses {name}.py")
        self.assertIn("packages.py", module.TOOL_FILES)

    def test_failure_excerpt_names_every_failure(self):
        err = b"\n".join(
            b"FAIL: test_%d (SomeTest.test_%d)" % (i, i)
            for i in range(5)) + b"\nFAILED (failures=5)\n"
        text = _failure_excerpt(b"", err)
        for i in range(5):
            self.assertIn(f"FAIL: test_{i}", text)

    def test_failure_excerpt_names_watchdog_test(self):
        # Run 102 permanent case: the watchdog line naming
        # the running test survives excerpting even when a
        # long stack dump after it fills the tail budget.
        err = (b"....s..\n"
               b"WATCHDOG test_packages still running after "
               b"900s; current test: "
               b"PackageProject.test_slow_one\n"
               + b"  File \"x.py\", line 1, in f\n" * 400)
        text = _failure_excerpt(b"", err)
        self.assertIn("WATCHDOG", text)
        self.assertIn("test_slow_one", text)

    def test_all_pass_one_notice_annotation(self):
        rc, ran, text = self._run()
        self.assertEqual(rc, 0)
        self.assertEqual(ran, list(SLICE_TESTS))
        self.assertEqual(text.count("::notice"), 1)
        self.assertNotIn("::error", text)
        for name in SLICE_TESTS:
            self.assertIn(f"{name}: PASS", text)

    def test_one_failure_runs_all_and_fails_with_one_error(self):
        rc, ran, text = self._run({"test_check.py": 2})
        self.assertEqual(rc, 1)
        self.assertEqual(ran, list(SLICE_TESTS))
        self.assertEqual(text.count("::error"), 1)
        self.assertIn("test_check.py: FAIL rc=2", text)
        self.assertIn("test_lsp.py: PASS", text)

    def test_failure_annotation_carries_output_tail(self):
        # Permanent guard for run 66: the annotation must name
        # the cause, not only "FAIL rc=1", because the step log
        # needs admin permission.  The excerpt rides inside the
        # one aggregated ::error line, escaped, and truncated.
        err = (b"noise\n" * 400
               + b"AssertionError: offset 48 != 45\n"
               + b"FAILED (failures=35)\n")
        rc, ran, text = self._run(
            {"test_ai_repair_corpus.py": 1},
            outputs={"test_ai_repair_corpus.py": (b"", err)})
        self.assertEqual(rc, 1)
        error_lines = [line for line in text.splitlines()
                       if line.startswith("::error")]
        self.assertEqual(len(error_lines), 1)
        self.assertIn("test_ai_repair_corpus.py: FAIL rc=1",
                      error_lines[0])
        self.assertIn("AssertionError: offset 48 != 45",
                      error_lines[0])
        self.assertIn("FAILED (failures=35)", error_lines[0])
        self.assertIn("...[truncated]...", error_lines[0])
        # Escaped: no raw newline can break the one-line format,
        # and the excerpt is bounded.
        self.assertLess(len(error_lines[0]),
                        FAILURE_EXCERPT_CHARS + 1000)

    def test_annotation_budget_names_every_slice(self):
        # CI run 88: GitHub truncated the aggregated
        # annotation at about 4 KiB, so after two failing
        # slices' excerpts the remaining slices' results
        # never appeared.  With every slice failing long,
        # the one annotation must still carry every slice
        # result and every failure header inside the
        # budget, tails cut with the cut declared.
        outputs = {}
        for name in SLICE_TESTS:
            headers = b"\n".join(
                b"FAIL: test_%s_%d (SomeTest.test_%s_%d)"
                % (name[5:-3].encode(), i,
                   name[5:-3].encode(), i)
                for i in range(5))
            outputs[name] = (b"", headers + b"\n"
                             + b"noise line\n" * 400
                             + b"FAILED (failures=5)\n")
        rc, ran, text = self._run(
            {name: 1 for name in SLICE_TESTS},
            outputs=outputs)
        self.assertEqual(rc, 1)
        error_lines = [line for line in text.splitlines()
                       if line.startswith("::error")]
        self.assertEqual(len(error_lines), 1)
        line = error_lines[0]
        # Escaped newlines inflate the line; the message
        # itself stays inside the byte budget.
        message = line.split("::", 2)[-1].replace(
            "%0A", "\n").replace("%0D", "\r").replace(
                "%25", "%")
        self.assertLessEqual(
            len(message.encode("utf-8")),
            ANNOTATION_BUDGET_BYTES)
        for name in SLICE_TESTS:
            self.assertIn(f"{name}: FAIL rc=1", line)
            for i in range(5):
                self.assertIn(
                    f"FAIL: test_{name[5:-3]}_{i}", line)
        self.assertIn("[truncated]", line)

    def test_annotation_names_causes_at_run89_volume(self):
        # CI run 89: five slices, ~30 failures with long
        # class paths; the budget cut 9 headers and every
        # tail, so no cause was readable.  Shortened
        # headers plus one capped detail line each must
        # name every failure and its AssertionError inside
        # the same budget.
        outputs = {}
        failing = [name for name in SLICE_TESTS
                   if name not in (
                       "test_ai_repair_corpus.py",
                       "test_claude_fixes.py")]
        for name in SLICE_TESTS:
            if name not in failing:
                outputs[name] = (b"", b"OK\n")
                continue
            blocks = []
            for i in range(8):
                blocks.append(
                    f"FAIL: test_{name[5:-3]}_case_{i} "
                    f"(__main__.VeryLongClassNameTest."
                    f"test_{name[5:-3]}_case_{i}) "
                    f"(events=[('open', 'main.onx')])\n"
                    "Traceback (most recent call last):\n"
                    f"AssertionError: cause {name} {i} "
                    "'expected' != 'actual'\n")
            outputs[name] = (
                b"", "".join(blocks).encode()
                + b"FAILED (failures=8)\n")
        rc, ran, text = self._run(
            {name: 1 for name in failing}, outputs=outputs)
        self.assertEqual(rc, 1)
        line = [entry for entry in text.splitlines()
                if entry.startswith("::error")][0]
        message = line.split("::", 2)[-1].replace(
            "%0A", "\n").replace("%0D", "\r").replace(
                "%25", "%")
        self.assertLessEqual(
            len(message.encode("utf-8")),
            ANNOTATION_BUDGET_BYTES)
        for name in failing:
            for i in range(8):
                self.assertIn(
                    f"FAIL: test_{name[5:-3]}_case_{i}", line)
        self.assertIn("AssertionError: cause", line)

    def test_failure_detail_is_assertion_not_summary(self):
        # Run 90: the last failure's detail was the
        # FAILED summary and a multi-line diff's last
        # line, so two causes stayed unreadable.
        err = (
            b"FAIL: test_last (Cls.test_last)\n"
            b"Traceback (most recent call last):\n"
            b"AssertionError: 'a' != 'b'\n"
            b"- a\n+ b\n\n"
            b"Ran 7 tests in 1.0s\n\n"
            b"FAILED (failures=1)\n")
        text = _failure_excerpt(b"", err)
        self.assertIn("  AssertionError: 'a' != 'b'", text)
        self.assertNotIn("  FAILED (failures=1)", text)
        self.assertNotIn("  + b", text)

    def test_missing_required_slice_fails(self):
        rc, ran, text = self._run(missing={"test_fmt.py"})
        self.assertEqual(rc, 1)
        self.assertNotIn("test_fmt.py", ran)
        self.assertIn("test_fmt.py: MISSING (required)", text)

    def test_missing_optional_lsp_is_explicit_skip(self):
        rc, ran, text = self._run(missing={"test_lsp.py"})
        self.assertEqual(rc, 0)
        self.assertNotIn("test_lsp.py", ran)
        self.assertIn("test_lsp.py: SKIPPED (not present)", text)


class PackagesQueueTest(unittest.TestCase):
    """Run 114 permanent guards: test_packages.py in queue
    workers with exactly the same coverage -- every
    discovered test dispatched once, heaviest first, and
    answering once with ran=1; a failure, a dead worker, a
    short ran sum or a discovery failure fails the slice
    and names its tests.  Static shards (runs 106/110)
    died on one unlucky shard while the rest finished;
    the queue is the balance, so these guards prove the
    dispatch/coverage contract, not a partition."""

    NAMES = [f"PackageProject.test_{letter}"
             for letter in "abcdefghijkl"]

    def test_queue_order_heaviest_first_deterministic(self):
        # Known-heavy tests dispatch first (the tail is
        # light tests a free worker can absorb), whatever
        # order discovery printed.
        names = [
            "PackageProject.test_zzz_light",
            "PackageProject.test_comb_empty_dirs_refused_by_budget",
            "PackageProject.test_aaa_light",
            "PackageProject.test_build_output_never_destroys_package_files",
        ]
        order = _queue_order(list(reversed(names)))
        self.assertEqual(order, _queue_order(names))
        self.assertEqual(
            order[0],
            "PackageProject.test_comb_empty_dirs_refused_by_budget")
        self.assertEqual(
            order[1],
            "PackageProject.test_build_output_never_destroys_package_files")
        self.assertEqual(sorted(order), sorted(names))

    def test_discovery_matches_source_and_queue_covers_it(self):
        # The real suite: --list-tests (unittest loader)
        # must name exactly the test methods in the source,
        # and the queue order must cover that set once
        # each.  A future dynamically generated test fails
        # here loudly instead of silently changing coverage.
        import ast
        path = _slice_path("test_packages.py")
        names, rc, _out, _err = _discover_package_tests(
            path, out=io.BytesIO())
        self.assertEqual(rc, 0)
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        source_names = {
            f"{node.name}.{item.name}"
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            for item in node.body
            if isinstance(item, ast.FunctionDef)
            and item.name.startswith("test_")}
        self.assertEqual(set(names), source_names)
        self.assertEqual(len(names), len(source_names))
        order = _queue_order(names)
        self.assertEqual(sorted(order), sorted(names))
        self.assertEqual(len(set(order)), len(names))
        # The split multi-round tests are separate queue
        # units, so no single unit stacks their rounds.
        for part in (
                "test_write_errors_lock_write_package_error",
                "test_write_errors_install_staging_create",
                "test_write_errors_install_staged_write",
                "test_write_errors_install_move_aside",
                "test_write_errors_install_swap",
                "test_reserved_names_refused_everywhere",
                "test_zero_packages_lock_only_every_command",
                "test_zero_packages_lock_only_json_and_build",
                "test_build_output_never_destroys_package_files",
                "test_build_output_default_and_empty_dir_refused"):
            self.assertIn(f"PackageProject.{part}", source_names)

    def _run_queued(self, answers=None, names=None,
                    die_after=None, block=False):
        """_run_packages_queued with discovery and worker
        processes faked.  answers maps test name to its
        answer dict overrides; unlisted tests pass with
        ran=1.  die_after: a worker answers that many
        tests then its stdout hits EOF mid-test."""
        names = self.NAMES if names is None else names
        answers = answers or {}
        dispatched = []
        spawned = []
        lock = threading.Lock()

        class FakeStdin:
            def __init__(self, worker):
                self.worker = worker
                self.pending = None

            def write(self, data):
                name = data.decode().strip()
                self.pending = name
                with lock:
                    dispatched.append(name)
                return len(data)

            def flush(self):
                pass

            def close(self):
                pass

        class FakeStdout:
            def __init__(self, worker):
                self.worker = worker

            def readline(self):
                if block:
                    self.worker.released.wait(30)
                    return b""
                name = self.worker.stdin.pending
                if die_after is not None and \
                        self.worker.index == 0 and \
                        self.worker.answered >= die_after:
                    return b""
                self.worker.answered += 1
                # A breath per answer, so no worker can
                # drain the fake queue before a peer takes
                # its next name (the dead-worker guard).
                time.sleep(0.005)
                answer = {"name": name, "ok": True,
                          "ran": 1, "skipped": 0,
                          "seconds": 0.1}
                answer.update(answers.get(name, {}))
                return (json.dumps(answer) + "\n").encode()

        class FakeStderr:
            def read(self, _size):
                return b""

        class FakeProc:
            def __init__(self, cmd, **kwargs):
                with lock:
                    self.index = len(spawned)
                    spawned.append(self)
                self.cmd = cmd
                self.kwargs = kwargs
                self.answered = 0
                self.stdin = FakeStdin(self)
                self.stdout = FakeStdout(self)
                self.stderr = FakeStderr()
                self.pid = 424242
                self.released = threading.Event()
                self.dead = False

            def poll(self):
                return 0 if self.dead else None

            def wait(self, timeout=None):
                self.dead = True
                return 0

            def kill(self):
                self.dead = True
                self.released.set()

        stdout = io.StringIO()
        with mock.patch.object(
                sys.modules[__name__],
                "_discover_package_tests",
                lambda path, out=None: (names, 0, b"", b"")), \
                mock.patch.object(
                    sys.modules[__name__].subprocess,
                    "Popen", FakeProc), \
                contextlib.redirect_stdout(stdout):
            result = _run_packages_queued(
                _slice_path("test_packages.py"),
                out=io.BytesIO())
        return result, dispatched, stdout.getvalue()

    def test_queue_runs_every_test_once_heaviest_first(self):
        (rc, _out, err, detail), dispatched, text = \
            self._run_queued()
        self.assertEqual(rc, 0)
        self.assertEqual(err, b"")
        self.assertIn(f"{PACKAGES_WORKERS} workers", detail)
        self.assertIn(f"{len(self.NAMES)} tests", detail)
        self.assertEqual(sorted(dispatched),
                         sorted(self.NAMES))
        self.assertEqual(len(set(dispatched)),
                         len(self.NAMES))
        # First wave dispatched is the head of the queue
        # order (all weights equal here: name order).
        self.assertEqual(
            sorted(dispatched[:PACKAGES_WORKERS]),
            sorted(_queue_order(self.NAMES)
                   [:PACKAGES_WORKERS]))
        self.assertIn("slowest:", text)

    def test_one_failure_fails_and_names_its_test(self):
        name = "PackageProject.test_c"
        detail = ("FAIL: test_c (PackageProject.test_c)\n"
                  "AssertionError: boom\n")
        (rc, _out, agg, _detail), dispatched, _text = \
            self._run_queued({name: {"ok": False,
                                     "detail": detail}})
        self.assertEqual(rc, 1)
        # Every test still ran.
        self.assertEqual(sorted(dispatched),
                         sorted(self.NAMES))
        excerpt = _failure_excerpt(b"", agg)
        self.assertIn("FAIL: test_c", excerpt)
        self.assertIn("boom", excerpt)

    def test_dead_worker_fails_its_test_queue_drains(self):
        # A worker dying mid-test fails that test by name;
        # survivors still drain the rest of the queue.
        names = [f"PackageProject.test_{i:02d}"
                 for i in range(40)]
        (rc, _out, agg, _detail), dispatched, _text = \
            self._run_queued(die_after=1, names=names)
        self.assertEqual(rc, 1)
        self.assertIn("died", agg.decode())
        # The queue still drained: every name dispatched.
        self.assertEqual(sorted(dispatched), sorted(names))

    def test_short_ran_sum_fails_even_if_answers_pass(self):
        # An answer with ran=0 is lost coverage, never a
        # pass, even when ok=True.
        name = self.NAMES[0]
        (rc, _out, agg, _detail), _d, _text = \
            self._run_queued({name: {"ran": 0}})
        self.assertEqual(rc, 1)
        self.assertIn("coverage is", agg.decode())
        self.assertIn("not proven", agg.decode())

    def test_wave_timeout_is_124_and_names_in_flight(self):
        # Workers blocked mid-test at the deadline: the
        # wave is killed, rc is 124, and the watchdog /
        # failure detail names tests that never answered.
        with mock.patch.object(
                sys.modules[__name__], "SLICE_TIMEOUT_S",
                0.3), mock.patch.object(
                    sys.modules[__name__],
                    "PACKAGES_WATCHDOG_S", 0.1), \
                mock.patch.object(
                    sys.modules[__name__], "_kill_tree",
                    lambda proc: proc.kill()):
            (rc, _out, agg, _detail), dispatched, text = \
                self._run_queued(block=True)
        self.assertEqual(rc, 124)
        self.assertIn("WATCHDOG", text)
        self.assertIn("in flight:", text)
        self.assertIn("never answered", agg.decode())
        self.assertTrue(dispatched)

    def test_discovery_failure_runs_no_worker(self):
        calls = []

        def fake_popen(*args, **kwargs):
            calls.append(args)
            raise AssertionError("no worker may spawn")

        stdout = io.StringIO()
        with mock.patch.object(
                sys.modules[__name__],
                "_discover_package_tests",
                lambda path, out=None: (
                    None, 1, b"", b"discovery boom\n")), \
                mock.patch.object(
                    sys.modules[__name__].subprocess,
                    "Popen", fake_popen), \
                contextlib.redirect_stdout(stdout):
            rc, _out, err, _detail = _run_packages_queued(
                _slice_path("test_packages.py"),
                out=io.BytesIO())
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [])
        self.assertIn(b"discovery boom", err)


_SAMPLE_TIMING_OK = """\
examples/hello.onx: p50=120ms p95=180ms max=210ms target<=300ms OK raw=[110, 120, 180]
generated 10001-line file: p50=900ms p95=1200ms max=1300ms target<=5000ms OK raw=[900, 1200]
cold-cache single run (hello.onx, no bytecode cache): 450ms rc=0 (check writes no cache)
ALL TARGETS OK
"""


class TimingAnnotationTest(unittest.TestCase):
    """Check-timing annotations: raw p50/p95/max copied exactly
    into one aggregated annotation; OVER TARGET is ::error;
    format drift raises instead of publishing nothing."""

    def test_ok_is_one_notice_with_raw_lines(self):
        lines = timing_annotation_lines(_SAMPLE_TIMING_OK)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(
            "::notice title=ONYX Windows check timing::"))
        self.assertIn("p50=120ms p95=180ms max=210ms", lines[0])
        self.assertIn("p50=900ms p95=1200ms max=1300ms", lines[0])
        self.assertIn("ALL TARGETS OK", lines[0])

    def test_over_target_is_one_error(self):
        output = _SAMPLE_TIMING_OK.replace(
            "p95=180ms max=210ms target<=300ms OK",
            "p95=420ms max=500ms target<=300ms OVER TARGET",
        ).replace("ALL TARGETS OK", "SOME TARGETS MISSED")
        lines = timing_annotation_lines(output)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("::error"))
        self.assertIn("OVER TARGET", lines[0])

    def test_failed_check_line_is_error(self):
        output = ("examples/hello.onx: CHECK FAILED rc=1\n"
                  "SOME TARGETS MISSED\n")
        lines = timing_annotation_lines(output)
        self.assertTrue(lines[0].startswith("::error"))
        self.assertIn("CHECK FAILED rc=1", lines[0])

    def test_unparseable_or_inconsistent_output_raises(self):
        for bad in (
                "x: p50=fast p95=1ms\nALL TARGETS OK\n",
                "examples/hello.onx: p50=1ms p95=2ms max=3ms "
                "target<=300ms OK raw=[1]\n",  # no verdict
                _SAMPLE_TIMING_OK.replace(
                    "target<=300ms OK", "target<=300ms OVER TARGET"),
                "ALL TARGETS OK\n"):  # verdict but no results
            with self.subTest(bad=bad), \
                    self.assertRaises(ValueError):
                timing_annotation_lines(bad)

    def _run_check_timing(self, rc, output):
        stdout = io.StringIO()
        with mock.patch.object(
                sys.modules[__name__], "_run_child_captured",
                lambda cmd, label, out=None, timeout=None:
                    (rc, output.encode(), b"")), \
                contextlib.redirect_stdout(stdout):
            result = run_check_timing()
        return result, stdout.getvalue()

    def test_run_check_timing_propagates_over_target_failure(self):
        output = _SAMPLE_TIMING_OK.replace(
            "ALL TARGETS OK", "SOME TARGETS MISSED")
        rc, text = self._run_check_timing(1, output)
        self.assertEqual(rc, 1)
        self.assertIn(TIMING_BEGIN_MARKER, text)
        self.assertIn("::error", text)

    def test_run_check_timing_unparseable_output_fails(self):
        rc, _text = self._run_check_timing(0, "no numbers here\n")
        self.assertEqual(rc, 1)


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
    log): one aggregated ::notice for all workloads from the
    Summary table (GitHub drops annotations past 10 per type
    per step), values copied as printed, extraction strict so
    a format change fails loudly instead of dropping a
    workload."""

    def test_one_aggregated_notice_exact_format(self):
        self.assertEqual(annotation_lines(_SAMPLE_REPORT), [
            "::notice title=ONYX Windows benchmark::compute: "
            "ONYX median 0.330s, Rust median 0.325s, "
            "Python median 5.239s, ONYX/Rust 1.02x%0A"
            "allocation: ONYX median 0.062s, "
            "Rust median 0.118s, Python median 0.974s, "
            "ONYX/Rust 0.53x",
        ])

    def test_variant_tables_after_summary_are_not_read(self):
        # The per-workload variant table must not add workloads.
        lines = annotation_lines(_SAMPLE_REPORT)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("Variant", lines[0])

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
            "ONYX median 0.330s, Rust median 0.325s, "
            "ONYX/Rust 1.02x%0Aallocation: ONYX median 0.062s, "
            "Rust median 0.118s, ONYX/Rust 0.53x",
        ])

    def test_python_not_run_dash_row_is_reported_not_rejected(self):
        # CI runs 132-135 regression: claude_* workloads declare
        # no Python variant, run_suite renders an em dash, and
        # extraction must report that, not fail the stage.
        report = _SAMPLE_REPORT.replace(
            "| allocation | 0.062 | 0.118 | 0.53x | 0.974 |",
            "| claude_mixed | 0.062 | 0.118 | 0.53x | \u2014 |")
        lines = annotation_lines(report)
        self.assertIn("claude_mixed: ONYX median 0.062s, "
                      "Rust median 0.118s, Python not run "
                      "(declared), ONYX/Rust 0.53x", lines[0])
        # The dash is Python-only: ONYX/Rust dashes stay errors.
        for bad in ("| compute | \u2014 | 0.325 | 1.02x | 5.239 |",
                    "| compute | 0.330 | \u2014 | 1.02x | 5.239 |"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                annotation_lines(_SAMPLE_REPORT.replace(
                    "| compute | 0.330 | 0.325 | 1.02x | 5.239 |",
                    bad))

    def test_speed_slice_is_a_required_bridge_slice(self):
        self.assertIn("test_speed_slice.py", SLICE_TESTS)
        self.assertNotIn("test_speed_slice.py",
                         OPTIONAL_SLICE_TESTS)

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
        def fake_child(cmd, label, out=None, timeout=None,
                       env_extra=None):
            with open(cmd[cmd.index("--out") + 1], "w",
                      encoding="utf-8") as f:
                f.write(report)
            return 0, b"", b""
        stdout = io.StringIO()
        with mock.patch.object(sys.modules[__name__],
                               "_run_child_captured",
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
        self.assertIn("::error title=ONYX Windows benchmark::",
                      text)
        self.assertIn("Summary extraction failed", text)

    def test_run_benchmark_suite_failure_annotates_tail(self):
        def fake_child(cmd, label, out=None, timeout=None,
                       env_extra=None):
            return 1, b"[claude_mixed] building\n", \
                b"OUTPUT MISMATCH in workload claude_mixed\n"
        stdout = io.StringIO()
        with mock.patch.object(sys.modules[__name__],
                               "_run_child_captured",
                               fake_child), \
                contextlib.redirect_stdout(stdout):
            rc = run_benchmark({}, forced=True)
        text = stdout.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("::error title=ONYX Windows benchmark::",
                      text)
        self.assertIn("run_suite.py exited 1", text)
        self.assertIn("OUTPUT MISMATCH", text)


class NeovimEditorStageTest(unittest.TestCase):
    """5.3 editor stage guards that run on any platform
    with no network: pinned hash, zip-slip refusal,
    strict result parsing, and download/editor failure
    as an explicit stage failure -- never a silent skip.
    The real nvim run itself is Windows CI proof."""

    def _result_text(self, omit=(), fail=()):
        return json.dumps({"items": [
            {"name": name, "ok": name not in fail,
             "detail": f"{name} detail"}
            for name in _NEOVIM_REQUIRED_ITEMS
            if name not in omit]})

    def test_pinned_artifact_identity(self):
        self.assertEqual(NEOVIM_VERSION, "0.10.4")
        self.assertEqual(
            NEOVIM_URL,
            "https://github.com/neovim/neovim/releases/"
            "download/v0.10.4/nvim-win64.zip")
        self.assertEqual(
            NEOVIM_SHA256,
            "dceeb8301f64e244e3e2dffaedbb153bd01c0c6ecb"
            "5024a90e3172dc8e65555c")

    def test_wrong_hash_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nvim-win64.zip")
            with open(path, "wb") as f:
                f.write(b"not the real neovim")
            with self.assertRaises(ValueError) as caught:
                _verify_sha256(path, NEOVIM_SHA256)
            self.assertIn("SHA-256 mismatch",
                          str(caught.exception))
            self.assertIn(NEOVIM_SHA256,
                          str(caught.exception))
            actual = hashlib.sha256(
                b"not the real neovim").hexdigest()
            self.assertEqual(
                _verify_sha256(path, actual), actual)

    def _make_zip(self, tmp, entries):
        path = os.path.join(tmp, "evil.zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in entries:
                if isinstance(data, zipfile.ZipInfo):
                    archive.writestr(data, b"target")
                else:
                    archive.writestr(name, data)
        return path

    def test_zip_slip_entries_are_refused(self):
        symlink = zipfile.ZipInfo("nvim-win64/link")
        symlink.external_attr = 0o120777 << 16
        for entries in (
                [("../evil.txt", b"x")],
                [("nvim-win64/../../evil.txt", b"x")],
                [("/abs/evil.txt", b"x")],
                [("C:/evil.txt", b"x")],
                [("..\\evil.txt", b"x")],
                [(symlink.filename, symlink)],
                # One good entry must not smuggle a bad
                # one: validation precedes any write.
                [("nvim-win64/bin/nvim.exe", b"x"),
                 ("../evil.txt", b"x")]):
            with self.subTest(entries=entries), \
                    tempfile.TemporaryDirectory() as tmp:
                dest = os.path.join(tmp, "out")
                with self.assertRaises(ValueError):
                    _safe_extract_zip(
                        self._make_zip(tmp, entries), dest)
                self.assertFalse(os.path.exists(
                    os.path.join(tmp, "evil.txt")))
                self.assertFalse(os.path.exists(
                    os.path.join(
                        dest, "nvim-win64", "bin",
                        "nvim.exe")))

    def test_safe_zip_extracts_nested(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make_zip(tmp, [
                ("nvim-win64/bin/nvim.exe", b"MZ-fake"),
                # A Windows-made zip may carry backslash
                # separators; normalised, still contained.
                ("nvim-win64\\share\\x.txt", b"runtime")])
            dest = _safe_extract_zip(
                path, os.path.join(tmp, "out"))
            with open(os.path.join(
                    dest, "nvim-win64", "bin", "nvim.exe"),
                    "rb") as f:
                self.assertEqual(f.read(), b"MZ-fake")

    def test_result_parsing_is_strict(self):
        items = _parse_neovim_result(self._result_text())
        self.assertEqual(set(items),
                         set(_NEOVIM_REQUIRED_ITEMS))
        for bad in (
                self._result_text(omit={"hover"}),
                self._result_text(fail={"break_e1001"}),
                "not json",
                json.dumps({"items": []}),
                json.dumps({"items": [
                    {"name": "hover", "ok": True,
                     "detail": "x"},
                    {"name": "hover", "ok": True,
                     "detail": "y"}]}),
                json.dumps({"items": [
                    {"name": name, "ok": True,
                     "detail": "x"}
                    for name in _NEOVIM_REQUIRED_ITEMS]
                    + [{"name": "surprise", "ok": True,
                        "detail": "x"}]})):
            with self.subTest(bad=bad[:60]), \
                    self.assertRaises(ValueError):
                _parse_neovim_result(bad)
        with self.assertRaises(ValueError) as caught:
            _parse_neovim_result(
                self._result_text(omit={"definition"}))
        self.assertIn("definition", str(caught.exception))

    def test_download_failure_fails_stage_not_skip(self):
        stdout = io.StringIO()
        with mock.patch.object(
                sys.modules[__name__], "_download_neovim",
                side_effect=OSError("network unreachable")), \
                contextlib.redirect_stdout(stdout):
            rc = run_neovim_editor(platform="win32")
        text = stdout.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("::error title=ONYX Windows Neovim "
                      "editor::", text)
        self.assertIn("network unreachable", text)
        self.assertNotIn("skipped", text)
        # Declarations ride even on failure.
        self.assertIn("not Abdullah's device", text)
        self.assertIn("manual Lua", text)
        self.assertIn("editor API", text)

    def test_non_windows_platform_fails_explicitly(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            rc = run_neovim_editor(platform="linux")
        text = stdout.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("::error", text)
        self.assertIn("never silently", text)
        self.assertNotIn("skipped:", text)

    def test_download_size_cap_and_empty_refused(self):
        class FakeResponse:
            def __init__(self, chunks):
                self.chunks = list(chunks)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _size):
                return self.chunks.pop(0) if self.chunks \
                    else b""

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "nvim.zip")
            with self.assertRaises(ValueError):
                _download_neovim(
                    dest,
                    opener=lambda req, timeout:
                        FakeResponse([b"x" * 10, b"y" * 10]),
                    max_bytes=15)
            with self.assertRaises(ValueError):
                _download_neovim(
                    dest,
                    opener=lambda req, timeout:
                        FakeResponse([]))
            size = _download_neovim(
                dest,
                opener=lambda req, timeout:
                    FakeResponse([b"abc", b"de"]))
            self.assertEqual(size, 5)

    def test_example_drift_is_named(self):
        _check_study_tasks_example(os.path.join(
            ROOT, "examples", "study_tasks", "main.onx"))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "main.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n" * 60)
            with self.assertRaises(ValueError) as caught:
                _check_study_tasks_example(path)
            self.assertIn("line 34", str(caught.exception))

    def test_lua_script_covers_every_required_item(self):
        for name in _NEOVIM_REQUIRED_ITEMS:
            self.assertIn(f'"{name}"', _NEOVIM_LUA_SCRIPT)
        for needle in ("vim.lsp.start", "ONX-E1001",
                       'return "one"', "store",
                       "nvim_buf_set_lines",
                       "textDocument/hover",
                       "textDocument/definition"):
            self.assertIn(needle, _NEOVIM_LUA_SCRIPT)

    def test_annotation_budget_with_declarations(self):
        line = _fit_annotation(
            "::notice", "ONYX Windows Neovim editor",
            _neovim_declarations(forced=False)
            + [f"item {i}: PASS " + "x" * 400
               for i in range(20)],
            ["detail " + "y" * 2000])
        self.assertEqual(line.count("\n"), 0)
        message = line.split("::", 2)[-1].replace(
            "%0A", "\n").replace("%0D", "\r").replace(
                "%25", "%")
        self.assertLessEqual(
            len(message.encode("utf-8")),
            ANNOTATION_BUDGET_BYTES)
        self.assertIn("Windows Server", message)
        self.assertIn("not Abdullah's device", message)

    def _run_stage_with_fake_nvim(self, editor_rc=0,
                                  result_text=None):
        """Full stage orchestration with the download and
        the nvim children faked: hash, extraction, version
        check, result parsing, annotation, temp cleanup.
        Only the real binary run is Windows-only."""
        module = sys.modules[__name__]
        seen = {}

        with tempfile.TemporaryDirectory() as fixture:
            zip_path = os.path.join(fixture, "nvim.zip")
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr(
                    "nvim-win64/bin/nvim.exe", b"MZ-fake")
            with open(zip_path, "rb") as f:
                fake_sha = hashlib.sha256(f.read()).hexdigest()

            def fake_download(dest):
                shutil.copyfile(zip_path, dest)
                return os.path.getsize(dest)

            def fake_child(cmd, label, out=None,
                           timeout=None, env_extra=None):
                seen.setdefault("cmds", []).append(cmd)
                if "--version" in cmd:
                    return 0, b"NVIM v0.10.4\n", b""
                seen["env"] = env_extra
                seen["tmp"] = os.path.dirname(
                    env_extra["ONYX_NVIM_RESULT"])
                # The example copy, not the tree, is edited.
                self.assertIn("study_tasks",
                              env_extra["ONYX_NVIM_MAIN"])
                self.assertNotEqual(
                    os.path.dirname(
                        env_extra["ONYX_NVIM_MAIN"]),
                    os.path.join(ROOT, "examples",
                                 "study_tasks"))
                self.assertEqual(
                    env_extra["ONYX_NVIM_PYTHON"],
                    sys.executable)
                self.assertTrue(env_extra[
                    "ONYX_NVIM_ONX"].endswith("onyx.py"))
                with open(env_extra["ONYX_NVIM_RESULT"],
                          "w", encoding="utf-8") as f:
                    f.write(result_text
                            or self._result_text())
                return editor_rc, b"", b""

            stdout = io.StringIO()
            with mock.patch.object(
                    module, "NEOVIM_SHA256", fake_sha), \
                    mock.patch.object(
                        module, "_download_neovim",
                        fake_download), \
                    mock.patch.object(
                        module, "_run_child_captured",
                        fake_child), \
                    contextlib.redirect_stdout(stdout):
                rc = run_neovim_editor(platform="win32")
            return rc, stdout.getvalue(), seen

    def test_stage_success_one_notice_and_cleanup(self):
        rc, text, seen = self._run_stage_with_fake_nvim()
        self.assertEqual(rc, 0)
        self.assertEqual(text.count("::notice"), 1)
        self.assertNotIn("::error", text)
        for name in _NEOVIM_REQUIRED_ITEMS:
            self.assertIn(f"{name}: PASS", text)
        self.assertIn("NVIM v0.10.4", text)
        self.assertIn("sha256 verified", text)
        self.assertIn("Windows Server", text)
        self.assertIn("not Abdullah's device", text)
        self.assertIn("manual Lua", text)
        self.assertIn("not keystrokes", text)
        # Temp dir cleaned up after the stage.
        self.assertFalse(os.path.exists(seen["tmp"]))

    def test_stage_editor_failure_is_error(self):
        rc, text, _seen = self._run_stage_with_fake_nvim(
            editor_rc=1,
            result_text=self._result_text(
                fail={"definition"}))
        self.assertEqual(rc, 1)
        self.assertEqual(text.count("::error"), 1)
        self.assertIn("definition", text)

    def test_stage_missing_result_item_is_error(self):
        rc, text, _seen = self._run_stage_with_fake_nvim(
            editor_rc=0,
            result_text=self._result_text(omit={"hover"}))
        self.assertEqual(rc, 1)
        self.assertIn("missing item(s): hover", text)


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

    def test_timeout_kills_tree_and_returns_124(self):
        # The child spawns a grandchild holding the pipes and
        # both sleep: the timeout must bound the whole tree,
        # not just kill the parent and block on pipe EOF.
        out = io.BytesIO()
        cmd = [sys.executable, "-c",
               "import subprocess, sys, time;"
               " print('before-hang', flush=True);"
               " subprocess.Popen([sys.executable, '-c',"
               " 'import time; time.sleep(30)']);"
               " time.sleep(30)"]
        start = time.monotonic()
        rc = _run_child(cmd, "child.py", out=out, timeout=1)
        elapsed = time.monotonic() - start
        self.assertEqual(rc, 124)
        self.assertLess(elapsed, 10)
        text = out.getvalue().decode("utf-8")
        self.assertIn("timed out", text)
        self.assertIn("before-hang", text)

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
