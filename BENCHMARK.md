# Benchmark — ONYX v0.1 (after sign-proof codegen)

- Date: 2026-12-29T02:23:38+00:00
- Machine: AMD EPYC 9D25 126-Core Processor, 4 CPUs visible, Linux 7.0.0-58-generic (x86_64)
- Toolchains: rustc 1.100.1 (20ddd0171 2026-11-25); g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0; Python 3.12.3
- Algorithm: identical loop in every language, N = 20,000,000, `x = (x * 31 + i) % 1000003` (data-dependent; no closed form).
- Verified identical output from every variant: `405554`
- Method: 9 runs each, wall-clock of the whole process, median reported; raw times below. One machine, one algorithm — this does NOT prove any 'fastest language' claim.

| Variant | Median (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---|---:|---:|
| ONYX v0.1 — safe (overflow-checks ON, contracts runtime) | 0.163 | 0.163, 0.162, 0.162, 0.164, 0.166, 0.162, 0.164, 0.163, 0.163 | 340,104 B | 0.33 |
| ONYX v0.1 — unchecked-overflow (overflow-checks OFF) | 0.174 | 0.176, 0.174, 0.174, 0.174, 0.173, 0.174, 0.176, 0.173, 0.175 | 337,784 B | 0.32 |
| Rust hand-written — rustc -O (overflow-checks OFF, rustc default) | 0.164 | 0.164, 0.163, 0.166, 0.164, 0.166, 0.165, 0.164, 0.167, 0.163 | 337,768 B | 0.10 |
| Rust hand-written — rustc -O, overflow-checks ON | 0.163 | 0.166, 0.162, 0.162, 0.162, 0.163, 0.163, 0.162, 0.163, 0.165 | 337,768 B | 0.11 |
| C++ hand-written — g++ -O3 | 0.153 | 0.151, 0.153, 0.154, 0.153, 0.153, 0.151, 0.152, 0.152, 0.178 | 14,472 B | 0.15 |
| Python 3.12.3 (interpreter) | 1.982 | 2.046, 1.976, 1.879, 2.223, 1.993, 1.996, 1.974, 1.955, 1.982 | — | — |

## Before this optimization (first measurement, 2026-12-29)

Same algorithm and protocol, 5 runs, median. This is the baseline the sign-proof codegen was measured against; a same-day rerun of the unoptimized compiler gave safe 0.185 s vs hand-written Rust (overflow ON) 0.164 s, so the first safe median (0.209 s) carried visible noise.

| Variant | Median before (s) | Binary size before |
|---|---:|---:|
| ONYX v0.1 — safe | 0.209 | 340,136 B |
| ONYX v0.1 — unchecked-overflow | 0.188 | 340,136 B |
| Rust hand-written — overflow OFF | 0.166 | 337,768 B |
| Rust hand-written — overflow ON | 0.164 | 337,768 B |
| C++ hand-written — g++ -O3 | 0.152 | 14,472 B |
| Python 3.12.3 | 2.141 | — |

Notes:

- ONYX v0.1 transpiles to Rust, so its speed ceiling is Rust itself; any gap vs hand-written Rust is codegen overhead, not magic.
- What changed: the compiler now proves operand signs (from assignments and `requires`/`ensures` contracts) and, in safe mode, elides the Python-semantics sign correction in `%`/`//` when the proof shows Rust's truncating operators already match Python's floor semantics (here: dividend >= 0, divisor > 0). Assembly before: an extra `lea`/`test`/`cmovns` per iteration in the serial dependency chain on `x`. The general helper also got a sign branch (predictable in loops) and a clear `i64::MIN % -1 == 0` case instead of a Rust panic. Semantics are unchanged and covered by sign-table tests.
- Why unchecked-overflow does not get the elision: the sign proof assumes overflow fails instead of wrapping, which is exactly safe mode's guarantee. With wrapping, the dividend could go negative and the correction is still owed, so unchecked keeps the (now faster) helper. Safe is compared with safe, unchecked with unchecked.
- Contracts (`requires`/`ensures`) run once per `compute` call here, so their cost is invisible in this benchmark; a per-iteration contract would cost more until compile-time proof removes it. Note the `requires n >= 0` contract is also what feeds the sign proof — verification paying for speed, in miniature.
- ONYX build time includes running the embedded tests first (mandatory) plus rustc; hand-written Rust/C++ build times are compiler only. That is the honest comparison of the workflows.
- Python time includes interpreter startup; the loop dominates it.
- Binary size: ONYX/Rust binaries statically link the Rust standard library (~340 KB here); the C++ binary is far smaller. Size is part of the score, not hidden. Measured and rejected for the default build: fat LTO shrinks the binary to ~292 KB but takes build time from ~0.1 s to ~3.8 s on this file; it belongs in an explicit release profile, not the default.
- Windows: NOT TESTED. Other algorithms (strings, lists, allocation-heavy code) will rank differently; see SPEC.md for the measurement rules before quoting any number.
