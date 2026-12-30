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


def timed(argv, cwd=ROOT, env=None):
    start = time.perf_counter()
    proc = subprocess.run(argv, cwd=cwd, env=env,
                          capture_output=True, text=True,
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
        elapsed, proc = timed(
            [sys.executable, os.path.join(ROOT, "onx"),
             "check", path])
        if proc.returncode != 0:
            print(f"{label}: CHECK FAILED rc={proc.returncode}\n"
                  f"{proc.stderr}")
            return False
        times.append(elapsed)
    p50, p95, worst = stats(times)
    verdict = "OK" if p95 <= target_ms else "OVER TARGET"
    print(f"{label}: p50={p50:.0f}ms p95={p95:.0f}ms "
          f"max={worst:.0f}ms target<={target_ms}ms {verdict} "
          f"raw={[round(t) for t in times]}")
    return p95 <= target_ms


def main():
    # Warm the bytecode cache as any non-check command does.
    subprocess.run([sys.executable, os.path.join(ROOT, "onx"),
                    "--version"], capture_output=True, timeout=60)
    ok = True
    corpus = []
    for folder in ("examples", "stdlib"):
        for name in sorted(os.listdir(os.path.join(ROOT, folder))):
            if name.endswith(".onx"):
                corpus.append(os.path.join(folder, name))
    for rel in corpus:
        ok = measure(rel, os.path.join(ROOT, rel), 300) and ok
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
        tool = os.path.join(tmp, "tool")
        os.makedirs(tool)
        for name in ("onx", "onyx.py", "frontend.py",
                     "verifier.py", "diagnostics.py",
                     "diagnostics_registry.json"):
            shutil.copy(os.path.join(ROOT, name),
                        os.path.join(tool, name))
        shutil.copytree(os.path.join(ROOT, "stdlib"),
                        os.path.join(tool, "stdlib"))
        elapsed, proc = timed(
            [sys.executable, os.path.join(tool, "onx"), "check",
             os.path.join(ROOT, "examples", "hello.onx")])
        print(f"cold-cache single run (hello.onx, no bytecode "
              f"cache): {elapsed:.0f}ms rc={proc.returncode} "
              f"(check writes no cache, so a fresh clone stays "
              f"cold until a non-check command runs)")
    print("ALL TARGETS OK" if ok else "SOME TARGETS MISSED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
