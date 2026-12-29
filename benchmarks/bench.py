#!/usr/bin/env python3
"""Fair benchmark: same algorithm in Python, ONYX v0.1, hand-written
Rust and C++ (-O3). Multiple runs, median reported, raw times kept.

Algorithm (identical in every language, data-dependent so it cannot be
collapsed to a closed form by the optimizer):

    x = 1
    i = 0
    while i < 20_000_000:
        x = (x * 31 + i) % 1000003
        i += 1
    print(x)

Writes BENCHMARK.md in the project root. All binaries live in a temp
directory and are deleted afterwards.
"""
import datetime
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = 20_000_000
RUNS = 9

ONYX_SRC = f'''\
def compute(n: int) -> int:
    requires n >= 0
    ensures result >= 0
    x = 1
    i = 0
    while i < n:
        x = (x * 31 + i) % 1000003
        i += 1
    return x

test "compute small cases":
    assert compute(0) == 1
    assert compute(1) == 31

print(compute({N}))
'''

PYTHON_SRC = f'''\
def compute(n):
    x = 1
    i = 0
    while i < n:
        x = (x * 31 + i) % 1000003
        i += 1
    return x

print(compute({N}))
'''

RUST_SRC = f'''\
fn compute(n: i64) -> i64 {{
    let mut x: i64 = 1;
    let mut i: i64 = 0;
    while i < n {{
        x = (x * 31 + i) % 1000003;
        i += 1;
    }}
    x
}}

fn main() {{
    println!("{{}}", compute({N}));
}}
'''

CPP_SRC = f'''\
#include <cstdio>
static long long compute(long long n) {{
    long long x = 1;
    long long i = 0;
    while (i < n) {{
        x = (x * 31 + i) % 1000003;
        i += 1;
    }}
    return x;
}}
int main() {{
    std::printf("%lld\\n", compute({N}LL));
    return 0;
}}
'''


def timed(cmd, runs=RUNS):
    times, output = [], None
    for _ in range(runs):
        start = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        times.append(time.perf_counter() - start)
        if proc.returncode != 0:
            raise SystemExit(f"command failed: {cmd}\n{proc.stderr}")
        output = proc.stdout.strip()
    return times, output


def version(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).strip().splitlines()
    return text[0] if text else "unknown"


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def main():
    rustc = os.path.expanduser("~/.cargo/bin/rustc")
    if not os.path.exists(rustc):
        rustc = "rustc"
    rows = []  # (label, times, output, binary_size_or_None, build_seconds)
    with tempfile.TemporaryDirectory(prefix="onyx-bench-") as tmp:
        def write(name, content):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return path

        def build_timed(cmd):
            start = time.perf_counter()
            proc = subprocess.run(cmd, capture_output=True, text=True)
            elapsed = time.perf_counter() - start
            if proc.returncode != 0:
                raise SystemExit(f"build failed: {cmd}\n{proc.stdout}\n{proc.stderr}")
            return elapsed

        onyx_path = write("bench.onx", ONYX_SRC)
        # mandatory embedded tests run once here, as in a real build
        build_timed([sys.executable, os.path.join(ROOT, "onyx.py"),
                     "test", onyx_path])

        variants = []
        for label, extra in [
            ("ONYX v0.1 — safe (overflow-checks ON, contracts runtime)",
             []),
            ("ONYX v0.1 — unchecked-overflow (overflow-checks OFF)",
             ["--unchecked-overflow"]),
        ]:
            exe = os.path.join(tmp, "onyx-" + ("safe" if not extra else "fast"))
            build_s = build_timed([sys.executable, os.path.join(ROOT, "onyx.py"),
                                   "build", onyx_path, "-o", exe] + extra)
            variants.append((label, [exe], os.path.getsize(exe), build_s))

        rust_path = write("bench.rs", RUST_SRC)
        for label, overflow in [
            ("Rust hand-written — rustc -O (overflow-checks OFF, rustc default)", "off"),
            ("Rust hand-written — rustc -O, overflow-checks ON", "on"),
        ]:
            exe = os.path.join(tmp, "rust-" + overflow)
            build_s = build_timed([rustc, "--edition", "2021", "-O",
                                   "-C", f"overflow-checks={overflow}",
                                   "-C", "debuginfo=0", "-C", "strip=symbols",
                                   rust_path, "-o", exe])
            variants.append((label, [exe], os.path.getsize(exe), build_s))

        cpp_path = write("bench.cpp", CPP_SRC)
        cpp_exe = os.path.join(tmp, "cpp")
        build_s = build_timed(["g++", "-O3", "-std=c++17", "-s",
                               cpp_path, "-o", cpp_exe])
        variants.append(("C++ hand-written — g++ -O3", [cpp_exe],
                         os.path.getsize(cpp_exe), build_s))

        for label, cmd, size, build_s in variants:
            times, output = timed(cmd)
            rows.append((label, times, output, size, build_s))

        py_path = write("bench.py", PYTHON_SRC)
        times, output = timed([sys.executable, py_path])
        rows.append((f"Python {platform.python_version()} (interpreter)",
                     times, output, None, None))

    outputs = {r[2] for r in rows}
    if len(outputs) != 1:
        raise SystemExit(f"OUTPUT MISMATCH between languages: {outputs}")
    result = rows[0][2]

    lines = []
    lines.append("# Benchmark — ONYX v0.1 (after sign-proof codegen)")
    lines.append("")
    lines.append(f"- Date: {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines.append(f"- Machine: {cpu_model()}, {os.cpu_count()} CPUs visible, "
                 f"{platform.system()} {platform.release()} ({platform.machine()})")
    lines.append(f"- Toolchains: {version([rustc, '--version'])}; "
                 f"{version(['g++', '--version'])}; Python {platform.python_version()}")
    lines.append(f"- Algorithm: identical loop in every language, N = {N:,}, "
                 f"`x = (x * 31 + i) % 1000003` (data-dependent; no closed form).")
    lines.append(f"- Verified identical output from every variant: `{result}`")
    lines.append(f"- Method: {RUNS} runs each, wall-clock of the whole process, "
                 "median reported; raw times below. One machine, one algorithm — "
                 "this does NOT prove any 'fastest language' claim.")
    lines.append("")
    lines.append("| Variant | Median (s) | Raw runs (s) | Binary size | Build time (s) |")
    lines.append("|---|---:|---|---:|---:|")
    for label, times, _out, size, build_s in rows:
        raw = ", ".join(f"{t:.3f}" for t in times)
        size_s = f"{size:,} B" if size else "—"
        build_cell = f"{build_s:.2f}" if build_s is not None else "—"
        lines.append(f"| {label} | {statistics.median(times):.3f} | {raw} | "
                     f"{size_s} | {build_cell} |")
    lines.append("")
    lines.append("## Before this optimization (first measurement, 2026-12-29)")
    lines.append("")
    lines.append("Same algorithm and protocol, 5 runs, median. This is the "
                 "baseline the sign-proof codegen was measured against; a "
                 "same-day rerun of the unoptimized compiler gave safe "
                 "0.185 s vs hand-written Rust (overflow ON) 0.164 s, so the "
                 "first safe median (0.209 s) carried visible noise.")
    lines.append("")
    lines.append("| Variant | Median before (s) | Binary size before |")
    lines.append("|---|---:|---:|")
    lines.append("| ONYX v0.1 — safe | 0.209 | 340,136 B |")
    lines.append("| ONYX v0.1 — unchecked-overflow | 0.188 | 340,136 B |")
    lines.append("| Rust hand-written — overflow OFF | 0.166 | 337,768 B |")
    lines.append("| Rust hand-written — overflow ON | 0.164 | 337,768 B |")
    lines.append("| C++ hand-written — g++ -O3 | 0.152 | 14,472 B |")
    lines.append("| Python 3.12.3 | 2.141 | — |")
    lines.append("")
    lines.append("Notes:")
    lines.append("")
    lines.append("- ONYX v0.1 transpiles to Rust, so its speed ceiling is Rust "
                 "itself; any gap vs hand-written Rust is codegen overhead, "
                 "not magic.")
    lines.append("- What changed: the compiler now proves operand signs "
                 "(from assignments and `requires`/`ensures` contracts) and, "
                 "in safe mode, elides the Python-semantics sign correction "
                 "in `%`/`//` when the proof shows Rust's truncating "
                 "operators already match Python's floor semantics "
                 "(here: dividend >= 0, divisor > 0). Assembly before: an "
                 "extra `lea`/`test`/`cmovns` per iteration in the serial "
                 "dependency chain on `x`. The general helper also got a "
                 "sign branch (predictable in loops) and a clear "
                 "`i64::MIN % -1 == 0` case instead of a Rust panic. "
                 "Semantics are unchanged and covered by sign-table tests.")
    lines.append("- Why unchecked-overflow does not get the elision: the "
                 "sign proof assumes overflow fails instead of wrapping, "
                 "which is exactly safe mode's guarantee. With wrapping, "
                 "the dividend could go negative and the correction is "
                 "still owed, so unchecked keeps the (now faster) helper. "
                 "Safe is compared with safe, unchecked with unchecked.")
    lines.append("- Contracts (`requires`/`ensures`) run once per `compute` "
                 "call here, so their cost is invisible in this benchmark; "
                 "a per-iteration contract would cost more until "
                 "compile-time proof removes it. Note the `requires n >= 0` "
                 "contract is also what feeds the sign proof — verification "
                 "paying for speed, in miniature.")
    lines.append("- ONYX build time includes running the embedded tests first "
                 "(mandatory) plus rustc; hand-written Rust/C++ build times are "
                 "compiler only. That is the honest comparison of the workflows.")
    lines.append("- Python time includes interpreter startup; the loop dominates it.")
    lines.append("- Binary size: ONYX/Rust binaries statically link the Rust "
                 "standard library (~340 KB here); the C++ binary is far smaller. "
                 "Size is part of the score, not hidden. Measured and "
                 "rejected for the default build: fat LTO shrinks the binary "
                 "to ~292 KB but takes build time from ~0.1 s to ~3.8 s on "
                 "this file; it belongs in an explicit release profile, "
                 "not the default.")
    lines.append("- Windows: NOT TESTED. Other algorithms (strings, lists, "
                 "allocation-heavy code) will rank differently; see SPEC.md for "
                 "the measurement rules before quoting any number.")
    lines.append("")
    report = "\n".join(lines)
    with open(os.path.join(ROOT, "BENCHMARK.md"), "w", encoding="utf-8") as f:
        f.write(report)
    print(report)


if __name__ == "__main__":
    main()
