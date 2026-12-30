# ONYX benchmark suite — raw results

- Date: 2026-12-30T00:36:30+00:00
- Machine: AMD EPYC 9D25 126-Core Processor, 4 CPUs visible, Linux 7.0.0-58-generic (x86_64)
- Toolchains: rustc 1.100.1 (20ddd0171 2026-11-25); Python 3.12.3 (/usr/bin/python3)
- ONYX source: git unknown (not a git checkout?)
- Variants: ONYX safe mode (overflow checks ON, contracts runtime, mandatory embedded tests inside the build) vs hand-written Rust built with the identical rustc flags (--edition 2021 -O, overflow-checks=on, debuginfo=0, strip=symbols) vs Python 3.12.3 (interpreter, startup included).
- Method: outputs verified byte-identical across variants before timing; 1 warmup (the verification run) + 7 timed whole-process wall-clock runs per variant, interleaved round-robin with rotating order; median reported, raw runs kept. Build time is a single sample per variant; the ONYX build includes running the embedded tests (mandatory), the Rust build is rustc only.
- One machine, five workloads. These are raw numbers for tracking codegen overhead against hand-written Rust — not a 'fastest language' claim. Fairness rules and per-workload notes: benchmarks/README.md.

## Summary (median seconds per run)

| Workload | ONYX | Rust hand-written | ONYX / Rust | Python |
|---|---:|---:|---:|---:|
| compute | 0.330 | 0.325 | 1.02x | 5.239 |
| strings | 0.022 | 0.020 | 1.09x | 0.087 |
| lists | 0.220 | 0.214 | 1.03x | 1.974 |
| allocation | 0.062 | 0.118 | 0.53x | 0.974 |
| structs | 0.047 | 0.048 | 0.99x | 6.947 |

## compute — data-dependent integer loop, 40M iterations

- Verified identical output (all variants): `20000273086826`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.330 | 0.322 | 0.331, 0.383, 0.330, 0.329, 0.322, 0.363, 0.322 | 342,840 B | 0.73 |
| Rust (hand-written) | 0.325 | 0.321 | 0.411, 0.387, 0.352, 0.321, 0.324, 0.324, 0.325 | 338,040 B | 0.10 |
| Python 3.12.3 | 5.239 | 4.886 | 4.886, 5.377, 5.434, 5.168, 5.239, 5.166, 5.405 | — | — |

## strings — join / split / upper / len over 200 words, 6000 rounds

- Verified identical output (all variants): `9474000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.022 | 0.021 | 0.022, 0.023, 0.022, 0.024, 0.022, 0.021, 0.021 | 359,224 B | 1.82 |
| Rust (hand-written) | 0.020 | 0.020 | 0.021, 0.021, 0.023, 0.020, 0.020, 0.020, 0.020 | 347,608 B | 0.25 |
| Python 3.12.3 | 0.087 | 0.085 | 0.131, 0.085, 0.087, 0.086, 0.085, 0.088, 0.087 | — | — |

## lists — append 5M LCG values, sort, reverse, iterate, copy, iterate

- Verified identical output (all variants): `480624877`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.220 | 0.204 | 0.301, 0.315, 0.230, 0.220, 0.217, 0.216, 0.204 | 349,520 B | 1.14 |
| Rust (hand-written) | 0.214 | 0.204 | 0.204, 0.213, 0.259, 0.214, 0.243, 0.204, 0.247 | 344,664 B | 0.32 |
| Python 3.12.3 | 1.974 | 1.879 | 2.008, 2.129, 1.904, 2.010, 1.879, 1.904, 1.974 | — | — |

## allocation — 2M short-lived list literals + built strings

- Verified identical output (all variants): `2000020780000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.062 | 0.061 | 0.064, 0.066, 0.062, 0.062, 0.064, 0.062, 0.061 | 345,448 B | 0.92 |
| Rust (hand-written) | 0.118 | 0.113 | 0.131, 0.120, 0.118, 0.128, 0.118, 0.113, 0.114 | 339,872 B | 0.13 |
| Python 3.12.3 | 0.974 | 0.880 | 1.046, 0.880, 0.915, 0.974, 1.108, 0.978, 0.907 | — | — |

## structs — list of 2000 structs updated by index, 20000 passes (structs_work(2000, 20000))

- Verified identical output (all variants): `285897000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.047 | 0.047 | 0.061, 0.047, 0.056, 0.047, 0.047, 0.048, 0.047 | 344,320 B | 0.82 |
| Rust (hand-written) | 0.048 | 0.046 | 0.077, 0.047, 0.046, 0.046, 0.055, 0.048, 0.048 | 339,456 B | 0.15 |
| Python 3.12.3 | 6.947 | 6.616 | 6.616, 6.653, 6.761, 7.141, 6.999, 6.947, 7.292 | — | — |
