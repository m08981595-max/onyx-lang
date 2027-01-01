#!/usr/bin/env python3
"""ONYX benchmark suite: fair, rerunnable, raw numbers only.

For every workload in benchmarks/workloads/ there are three variants
running the same algorithm and printing identical output:

  <name>.onx  ONYX (safe mode: overflow checks ON, contracts runtime,
              mandatory embedded tests run as part of the build)
  <name>.rs   hand-written Rust, built with the exact rustc flags the
              ONYX compiler uses for its generated code
              (--edition 2021 -O, overflow-checks=on, debuginfo=0,
              strip=symbols), so safe is compared with safe
  <name>.py   Python (optional reference, --skip-python to omit)

The runner builds everything into a temp directory, verifies that all
variants print identical output (exact bytes after CRLF line endings
are normalized to LF -- Python's text-mode stdout on Windows
translates "\\n" to "\\r\\n" while Rust/ONYX write "\\n" only, so a
raw byte comparison fails every workload on Windows for a line
ending, not a result; see normalize_output) before timing anything,
then times whole-process wall clock over repeated runs, interleaving
the variants round-robin (rotating the order each round) so machine
drift does not systematically favour one variant. It reports medians
plus every raw run, build times (ONYX build time includes the
mandatory embedded tests), and binary sizes.

This measures codegen overhead against hand-written Rust on one
machine. It does not prove any "fastest language" claim, and the
report says so. See benchmarks/README.md for the fairness rules and
per-workload notes.

Usage:
  python3 benchmarks/run_suite.py [--runs 7] [--skip-python]
                                  [--only compute,lists]
                                  [--out benchmarks/RESULTS-linux.md]

Default report path: benchmarks/RESULTS-<platform>.md
All build artifacts live in a temp directory and are deleted after.
"""
import argparse
import datetime
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORKLOADS_DIR = os.path.join(HERE, "workloads")

# Fixed order and one-line description per workload. Adding a workload
# means adding its three files plus one line here.  An entry may carry
# (args, python): argv for every variant ("{tmp}" expands to the suite
# temp dir, where file workloads put their data file so it is deleted
# with the suite), and whether the Python variant runs by default.
# The claude_* workloads are the independent benchmark's loads at its
# full sizes (seed 7); their Python mirrors exist for correctness
# spot-checks but do not run by default -- at full size the Python
# structs loop alone would dominate the suite's wall time.
WORKLOADS = [
    ("compute", "data-dependent integer loop, 40M iterations"),
    ("strings", "join / split / upper / len over 200 words, 6000 rounds"),
    ("lists", "append 5M LCG values, sort, reverse, iterate, copy, iterate"),
    ("allocation", "2M short-lived list literals + built strings"),
    ("structs", "list of 2000 structs updated by index, 20000 passes "
                "(structs_work(2000, 20000))"),
    ("claude_structs",
     "independent benchmark: 2000 structs, field updates with two "
     "branches, one replacement per pass, n=100000 seed=7",
     ["100000", "7"], False),
    ("claude_fileio",
     "independent benchmark: 20 rounds write + 50 appends + read/parse "
     "100k lines, n=100000 seed=7",
     ["100000", "7", "{tmp}/claude_fileio.csv"], False),
    ("claude_mixed",
     "independent benchmark: 5 rounds CSV generate/write/read/parse to "
     "structs, aggregate, sort, report, n=200000 seed=7",
     ["200000", "7", "{tmp}/claude_mixed.csv"], False),
]


def workload_entry(entry):
    """(name, desc, args, python) with defaults for short entries."""
    name, desc = entry[0], entry[1]
    args = entry[2] if len(entry) > 2 else []
    python = entry[3] if len(entry) > 3 else True
    return name, desc, args, python

EXE_SUFFIX = ".exe" if sys.platform == "win32" else ""


def find_rustc():
    names = ("rustc.exe", "rustc") if sys.platform == "win32" else ("rustc",)
    for name in names:
        candidate = os.path.expanduser(os.path.join("~/.cargo/bin", name))
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("rustc")
    if found:
        return found
    raise SystemExit("rustc not found (looked in ~/.cargo/bin and PATH)")


# Declared per-command wall cap (SECURITY-AUDIT.md O3): a
# hung workload/build must stop the suite explicitly, not
# hang it forever.  Generous next to every workload here.
RUN_CAPTURE_TIMEOUT_SECONDS = 600


def run_capture(cmd, timeout=RUN_CAPTURE_TIMEOUT_SECONDS):
    try:
        return subprocess.run(cmd, capture_output=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(
            f"command timed out after {timeout} seconds "
            f"(declared limit): {' '.join(cmd)}")


def normalize_output(data):
    """Output bytes with CRLF line endings folded to LF.

    The Python variant's print() goes through text-mode stdout,
    which on Windows translates "\\n" to "\\r\\n"; the Rust and
    ONYX variants write "\\n" only (println! does no CRT
    translation).  Comparing raw bytes therefore reported
    OUTPUT MISMATCH on the first workload in Windows CI
    (run 52655087920) even though every variant printed the
    same result.  Only the CRLF pair is folded: a lone "\\r" or
    any other byte difference is still a real mismatch."""
    return data.replace(b"\r\n", b"\n")


def build_timed(cmd, what):
    start = time.perf_counter()
    proc = run_capture(cmd)
    elapsed = time.perf_counter() - start
    if proc.returncode != 0:
        raise SystemExit(
            f"build failed ({what}): {' '.join(cmd)}\n"
            + proc.stdout.decode("utf-8", "replace")
            + proc.stderr.decode("utf-8", "replace"))
    return elapsed, proc


def timed_run(cmd, expected_stdout, what):
    start = time.perf_counter()
    proc = run_capture(cmd)
    elapsed = time.perf_counter() - start
    if proc.returncode != 0:
        raise SystemExit(
            f"run failed ({what}): {' '.join(cmd)}\n"
            + proc.stdout.decode("utf-8", "replace")
            + proc.stderr.decode("utf-8", "replace"))
    if normalize_output(proc.stdout) != expected_stdout:
        raise SystemExit(
            f"OUTPUT MISMATCH during timing ({what}): "
            f"expected {expected_stdout!r}, got {proc.stdout!r}")
    return elapsed


def version_of(cmd):
    proc = run_capture(cmd)
    text = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
    return text.splitlines()[0] if text else "unknown"


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def git_state():
    try:
        head = run_capture(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"])
        if head.returncode != 0:
            return "unknown (not a git checkout?)"
        commit = head.stdout.decode().strip()
        status = run_capture(["git", "-C", ROOT, "status", "--porcelain"])
        dirty = bool(status.stdout.strip())
        return commit + (" (working tree dirty)" if dirty else " (clean)")
    except OSError:
        return "unknown"


class Variant:
    def __init__(self, label, cmd, build_seconds, binary_size):
        self.label = label
        self.cmd = cmd
        self.build_seconds = build_seconds      # None for Python
        self.binary_size = binary_size          # None for Python
        self.times = []


def build_workload(name, tmp, rustc, include_python, args=()):
    """Build all variants of one workload; return (variants, stdout)."""
    onx_src = os.path.join(WORKLOADS_DIR, name + ".onx")
    rs_src = os.path.join(WORKLOADS_DIR, name + ".rs")
    py_src = os.path.join(WORKLOADS_DIR, name + ".py")
    for path in (onx_src, rs_src) + ((py_src,) if include_python else ()):
        if not os.path.isfile(path):
            raise SystemExit(f"missing workload file: {path}")

    variants = []
    argv = [a.replace("{tmp}", tmp) for a in args]

    # ONYX: embedded tests are mandatory and run inside the build;
    # run them explicitly first so the report can state they passed,
    # then time the full build (which runs them again, as in real use).
    test_proc = run_capture(
        [sys.executable, os.path.join(ROOT, "onyx.py"), "test", onx_src])
    if test_proc.returncode != 0:
        raise SystemExit(
            f"embedded tests failed for {name}.onx:\n"
            + test_proc.stdout.decode("utf-8", "replace")
            + test_proc.stderr.decode("utf-8", "replace"))
    onyx_exe = os.path.join(tmp, name + "-onyx" + EXE_SUFFIX)
    build_s, _ = build_timed(
        [sys.executable, os.path.join(ROOT, "onyx.py"),
         "build", onx_src, "-o", onyx_exe],
        f"{name} ONYX")
    variants.append(Variant("ONYX (safe)", [onyx_exe] + argv,
                            build_s, os.path.getsize(onyx_exe)))

    # Hand-written Rust: identical rustc flags to ONYX codegen output.
    rust_exe = os.path.join(tmp, name + "-rust" + EXE_SUFFIX)
    build_s, _ = build_timed(
        [rustc, "--edition", "2021", "-O",
         "-C", "overflow-checks=on",
         "-C", "debuginfo=0", "-C", "strip=symbols",
         rs_src, "-o", rust_exe],
        f"{name} Rust")
    variants.append(Variant("Rust (hand-written)",
                                [rust_exe] + argv,
                            build_s, os.path.getsize(rust_exe)))

    if include_python:
        variants.append(Variant(
            f"Python {platform.python_version()}",
            [sys.executable, py_src] + argv, None, None))

    # Verify identical output (CRLF-normalized) before timing
    # (also the warmup run).
    outputs = []
    for variant in variants:
        proc = run_capture(variant.cmd)
        if proc.returncode != 0:
            raise SystemExit(
                f"verification run failed ({name} / {variant.label}):\n"
                + proc.stdout.decode("utf-8", "replace")
                + proc.stderr.decode("utf-8", "replace"))
        outputs.append(normalize_output(proc.stdout))
    if len(set(outputs)) != 1:
        detail = "\n".join(
            f"  {v.label}: {out!r} (CRLF-normalized)"
            for v, out in zip(variants, outputs))
        raise SystemExit(f"OUTPUT MISMATCH in workload {name}:\n{detail}")
    return variants, outputs[0]


def time_workload(name, variants, expected_stdout, runs):
    # Round-robin with rotating order: round r starts at variant r % k.
    k = len(variants)
    for r in range(runs):
        for offset in range(k):
            variant = variants[(r + offset) % k]
            variant.times.append(timed_run(
                variant.cmd, expected_stdout, f"{name} / {variant.label}"))


def fmt_seconds(t):
    return f"{t:.3f}"


def render_report(results, runs, include_python, rustc):
    lines = []
    lines.append("# ONYX benchmark suite — raw results")
    lines.append("")
    lines.append(f"- Date: {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines.append(f"- Machine: {cpu_model()}, {os.cpu_count()} CPUs visible, "
                 f"{platform.system()} {platform.release()} ({platform.machine()})")
    lines.append(f"- Toolchains: {version_of([rustc, '--version'])}; "
                 f"Python {platform.python_version()} ({sys.executable})")
    lines.append(f"- ONYX source: git {git_state()}")
    lines.append("- Variants: ONYX safe mode (overflow checks ON, contracts "
                 "runtime, mandatory embedded tests inside the build) vs "
                 "hand-written Rust built with the identical rustc flags "
                 "(--edition 2021 -O, overflow-checks=on, debuginfo=0, "
                 "strip=symbols)"
                 + (f" vs Python {platform.python_version()} (interpreter, "
                    "startup included)." if include_python else "."))
    lines.append(f"- Method: outputs verified identical across variants "
                 "(exact bytes after CRLF-to-LF normalization, for "
                 "Python text-mode stdout on Windows) "
                 f"before timing; 1 warmup (the verification run) + {runs} "
                 "timed whole-process wall-clock runs per variant, "
                 "interleaved round-robin with rotating order; median "
                 "reported, raw runs kept. Build time is a single sample "
                 "per variant; the ONYX build includes running the "
                 "embedded tests (mandatory), the Rust build is rustc only.")
    lines.append(f"- One machine, {len(results)} workloads. These are raw numbers for "
                 "tracking codegen overhead against hand-written Rust — "
                 "not a 'fastest language' claim. Fairness rules and "
                 "per-workload notes: benchmarks/README.md.")
    lines.append("")
    lines.append("## Summary (median seconds per run)")
    lines.append("")
    header = "| Workload | ONYX | Rust hand-written | ONYX / Rust |"
    if include_python:
        header += " Python |"
    lines.append(header)
    lines.append("|---|---:|---:|---:|" + ("---:|" if include_python else ""))
    for name, _desc, variants, _out in results:
        medians = [statistics.median(v.times) for v in variants]
        ratio = medians[0] / medians[1] if medians[1] > 0 else float("inf")
        row = (f"| {name} | {fmt_seconds(medians[0])} | "
               f"{fmt_seconds(medians[1])} | {ratio:.2f}x |")
        if include_python:
            row += (f" {fmt_seconds(medians[2])} |"
                    if len(medians) > 2 else " — |")
        lines.append(row)
    lines.append("")
    for name, desc, variants, out in results:
        lines.append(f"## {name} — {desc}")
        lines.append("")
        lines.append(f"- Verified identical output (all variants): "
                     f"`{out.decode('utf-8', 'replace').strip()}`")
        lines.append("- Embedded tests: passed (`onx test`, and again "
                     "inside the timed build).")
        lines.append("")
        lines.append("| Variant | Median (s) | Min (s) | Raw runs (s) | "
                     "Binary size | Build time (s) |")
        lines.append("|---|---:|---:|---|---:|---:|")
        for v in variants:
            raw = ", ".join(fmt_seconds(t) for t in v.times)
            size = f"{v.binary_size:,} B" if v.binary_size else "—"
            build = f"{v.build_seconds:.2f}" if v.build_seconds is not None else "—"
            lines.append(
                f"| {v.label} | {fmt_seconds(statistics.median(v.times))} | "
                f"{fmt_seconds(min(v.times))} | {raw} | {size} | {build} |")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=7,
                        help="timed runs per variant (default 7)")
    parser.add_argument("--skip-python", action="store_true",
                        help="omit the Python reference variant")
    parser.add_argument("--only", default="",
                        help="comma-separated workload names to run")
    parser.add_argument("--out", default="",
                        help="report path (default "
                             "benchmarks/RESULTS-<platform>.md)")
    args = parser.parse_args()
    if args.runs < 1:
        raise SystemExit("--runs must be >= 1")

    selected = WORKLOADS
    if args.only:
        wanted = [w.strip() for w in args.only.split(",") if w.strip()]
        known = {entry[0] for entry in WORKLOADS}
        unknown = [w for w in wanted if w not in known]
        if unknown:
            raise SystemExit(f"unknown workload(s): {', '.join(unknown)} "
                             f"(known: {', '.join(sorted(known))})")
        selected = [e for e in WORKLOADS if e[0] in wanted]

    rustc = find_rustc()
    include_python = not args.skip_python
    results = []
    with tempfile.TemporaryDirectory(
            prefix="onyx-bench-suite-",
            ignore_cleanup_errors=True) as tmp:
        for entry in selected:
            name, desc, wargs, wpython = workload_entry(entry)
            print(f"[{name}] building + verifying outputs...", flush=True)
            variants, out = build_workload(
                name, tmp, rustc, include_python and wpython, wargs)
            print(f"[{name}] output verified: "
                  f"{out.decode('utf-8', 'replace').strip()!r}; "
                  f"timing {args.runs} runs/variant...", flush=True)
            time_workload(name, variants, out, args.runs)
            for v in variants:
                print(f"[{name}] {v.label}: median "
                      f"{fmt_seconds(statistics.median(v.times))}s "
                      f"(raw: {', '.join(fmt_seconds(t) for t in v.times)})")
            results.append((name, desc, variants, out))

    report = render_report(results, args.runs, include_python, rustc)
    out_path = args.out or os.path.join(
        HERE, f"RESULTS-{platform.system().lower()}.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"\nreport written to {out_path}")


if __name__ == "__main__":
    main()
