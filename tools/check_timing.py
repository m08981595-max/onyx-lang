#!/usr/bin/env python3
"""Raw timing for `onx check` (milestone 5.1 preparation).

Method, stated so the numbers can be reproduced and challenged:
wall-clock subprocess time of the real launcher (`onx check`),
20 warm runs per target after one `--version` run has created
the Python bytecode cache the way any non-check command does
(check itself writes nothing, cache included).  p50/p95/max in
milliseconds, nearest-rank p95.  Targets from
MILESTONE5-DESIGN.md section 4: p95 warm <= 300ms for one corpus
file, <= 2s for the study_tasks project, <= 5s for a generated
10,000-line file.  A cold-cache single run (fresh tool copy, no
__pycache__) is printed separately and is not hidden inside the
warm numbers.

Every target prints one raw line --
``<label>: p50=<ms>ms p95=<ms>ms max=<ms>ms target<=<ms>ms
OK|OVER TARGET raw=[<20 runs>]`` -- then the cold-cache line,
then ``ALL TARGETS OK`` or ``SOME TARGETS MISSED``.  The exit
code is 0 only when every target is met and every check (warm
and cold) succeeded: an over-target p95 or a failed check exits
non-zero, never hidden behind printed numbers.  The Windows CI
hook (tests/test_windows_benchmark.py) republishes these exact
lines as annotations; keep the format in sync with its strict
parser, whose unit tests fail loudly if it drifts.

Windows: the launcher is invoked as ``sys.executable onx`` (the
extensionless script is Python, so no .cmd shim is needed) and
child output is decoded as UTF-8 with replacement, never the
locale encoding, so Arabic diagnostics cannot crash the timing
run on a cp1252 console.

Run: python3 tools/check_timing.py
"""
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = 20
# Every file the cold-cache copy needs: onx plus every module
# onyx.py imports at startup (packages.py included -- run 68
# cold rc=1 was its absence) and the diagnostics registry.
# tests/test_windows_benchmark.py guards this list against
# onyx.py's startup imports so a new module cannot silently
# break the cold run again.
TOOL_FILES = ("onx", "onyx.py", "frontend.py", "verifier.py",
              "diagnostics.py", "formatter.py", "packages.py",
              "fingerprint.py", "diagnostics_registry.json")


def timed(argv, cwd=ROOT, env=None):
    start = time.perf_counter()
    proc = subprocess.run(argv, cwd=cwd, env=env,
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          timeout=120)
    return (time.perf_counter() - start) * 1000, proc


def stats(times):
    ordered = sorted(times)
    p50 = ordered[len(ordered) // 2]
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    return p50, p95, ordered[-1]


def measure(label, path, target_ms):
    times = []
    for _ in range(RUNS):
        try:
            elapsed, proc = timed(
                [sys.executable, os.path.join(ROOT, "onx"),
                 "check", path])
        except subprocess.TimeoutExpired:
            print(f"{label}: CHECK TIMED OUT after 120s",
                  flush=True)
            return False
        if proc.returncode != 0:
            print(f"{label}: CHECK FAILED rc={proc.returncode}\n"
                  f"{proc.stdout}{proc.stderr}", flush=True)
            return False
        times.append(elapsed)
    p50, p95, worst = stats(times)
    verdict = "OK" if p95 <= target_ms else "OVER TARGET"
    print(f"{label}: p50={p50:.0f}ms p95={p95:.0f}ms "
          f"max={worst:.0f}ms target<={target_ms}ms {verdict} "
          f"raw={[round(t) for t in times]}", flush=True)
    return p95 <= target_ms


def main():
    # Failure output can carry Arabic diagnostics; never crash
    # printing it on a cp1252 Windows console.  The CI hook also
    # defaults PYTHONUTF8=1 for its children.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    try:
        return _main()
    except OSError as exc:
        # Missing corpus/tool files etc.: a printed failure with
        # the verdict line the CI hook parses, never a bare
        # traceback with no verdict.
        print(f"check timing FAILED rc=1: {exc}", flush=True)
        print("SOME TARGETS MISSED", flush=True)
        return 1


def _main():
    # Warm the bytecode cache as any non-check command does.
    try:
        warm = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onx"),
             "--version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60)
    except subprocess.TimeoutExpired:
        print("warm-up `onx --version` TIMED OUT after 60s",
              flush=True)
        print("SOME TARGETS MISSED", flush=True)
        return 1
    if warm.returncode != 0:
        print(f"warm-up `onx --version` FAILED "
              f"rc={warm.returncode}\n{warm.stdout}{warm.stderr}",
              flush=True)
        print("SOME TARGETS MISSED", flush=True)
        return 1
    ok = True
    corpus = []
    for folder in ("examples", "stdlib"):
        for name in sorted(os.listdir(os.path.join(ROOT, folder))):
            if name.endswith(".onx"):
                # Forward slash in the label on every platform,
                # so published lines are identical in shape on
                # Windows and Linux.
                corpus.append((f"{folder}/{name}",
                               os.path.join(ROOT, folder, name)))
    for label, path in corpus:
        ok = measure(label, path, 300) and ok
    ok = measure("examples/study_tasks (project)",
                 os.path.join(ROOT, "examples", "study_tasks"),
                 2000) and ok
    with tempfile.TemporaryDirectory() as tmp:
        big = os.path.join(tmp, "big.onx")
        with open(big, "w", encoding="utf-8") as f:
            for i in range(2500):
                f.write(f"def f{i}(x: int) -> int:\n"
                        f"    y = x + {i}\n    return y\n\n")
            f.write("print(f0(1))\n")
        ok = measure("generated 10001-line file", big, 5000) and ok
        # Cold cache: fresh tool copy, no __pycache__ anywhere.
        # Every module onyx.py imports at startup must be in the
        # copy (formatter.py included) or the cold run measures
        # an import failure, not a cold check.
        tool = os.path.join(tmp, "tool")
        os.makedirs(tool)
        for name in TOOL_FILES:
            shutil.copy(os.path.join(ROOT, name),
                        os.path.join(tool, name))
        shutil.copytree(os.path.join(ROOT, "stdlib"),
                        os.path.join(tool, "stdlib"))
        try:
            elapsed, proc = timed(
                [sys.executable, os.path.join(tool, "onx"), "check",
                 os.path.join(ROOT, "examples", "hello.onx")])
        except subprocess.TimeoutExpired:
            print("cold-cache single run (hello.onx, no bytecode "
                  "cache): TIMED OUT after 120s", flush=True)
            ok = False
        else:
            print(f"cold-cache single run (hello.onx, no bytecode "
                  f"cache): {elapsed:.0f}ms rc={proc.returncode} "
                  f"(check writes no cache, so a fresh clone stays "
                  f"cold until a non-check command runs)",
                  flush=True)
            if proc.returncode != 0:
                print(f"{proc.stdout}{proc.stderr}", flush=True)
                ok = False
    print("ALL TARGETS OK" if ok else "SOME TARGETS MISSED",
          flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
