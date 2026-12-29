# ONYX benchmark suite — raw results

- Date: 2026-12-29T21:56:21+00:00
- Machine: AMD EPYC 9D25 126-Core Processor, 4 CPUs visible, Linux 7.0.0-58-generic (x86_64)
- Toolchains: rustc 1.100.1 (20ddd0171 2026-11-25); Python 3.12.3 (/usr/bin/python3)
- ONYX source: git unknown (not a git checkout?)
- Variants: ONYX safe mode (overflow checks ON, contracts runtime, mandatory embedded tests inside the build) vs hand-written Rust built with the identical rustc flags (--edition 2021 -O, overflow-checks=on, debuginfo=0, strip=symbols) vs Python 3.12.3 (interpreter, startup included).
- Method: outputs verified byte-identical across variants before timing; 1 warmup (the verification run) + 7 timed whole-process wall-clock runs per variant, interleaved round-robin with rotating order; median reported, raw runs kept. Build time is a single sample per variant; the ONYX build includes running the embedded tests (mandatory), the Rust build is rustc only.
- One machine, five workloads. These are raw numbers for tracking codegen overhead against hand-written Rust — not a 'fastest language' claim. Fairness rules and per-workload notes: benchmarks/README.md.

## Summary (median seconds per run)

| Workload | ONYX | Rust hand-written | ONYX / Rust | Python |
|---|---:|---:|---:|---:|
| compute | 0.327 | 0.327 | 1.00x | 5.422 |
| strings | 0.076 | 0.020 | 3.76x | 0.087 |
| lists | 0.212 | 0.210 | 1.01x | 2.042 |
| allocation | 0.088 | 0.115 | 0.76x | 0.960 |
| structs | 0.049 | 0.048 | 1.02x | 7.488 |

## compute — data-dependent integer loop, 40M iterations

- Verified identical output (all variants): `20000273086826`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.327 | 0.323 | 0.325, 0.332, 0.328, 0.323, 0.327, 0.327, 0.324 | 342,840 B | 0.78 |
| Rust (hand-written) | 0.327 | 0.322 | 0.325, 0.327, 0.326, 0.389, 0.341, 0.335, 0.322 | 338,040 B | 0.10 |
| Python 3.12.3 | 5.422 | 5.109 | 5.109, 5.762, 5.433, 5.422, 5.257, 5.888, 5.297 | — | — |

## strings — join / split / upper / len over 200 words, 6000 rounds

- Verified identical output (all variants): `9474000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.076 | 0.073 | 0.073, 0.076, 0.073, 0.074, 0.077, 0.080, 0.097 | 363,240 B | 2.25 |
| Rust (hand-written) | 0.020 | 0.020 | 0.020, 0.020, 0.020, 0.020, 0.020, 0.022, 0.020 | 347,608 B | 0.42 |
| Python 3.12.3 | 0.087 | 0.086 | 0.086, 0.087, 0.086, 0.088, 0.126, 0.093, 0.086 | — | — |

## lists — append 5M LCG values, sort, reverse, iterate, copy, iterate

- Verified identical output (all variants): `480624877`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.212 | 0.203 | 0.212, 0.221, 0.217, 0.207, 0.236, 0.203, 0.207 | 349,520 B | 1.68 |
| Rust (hand-written) | 0.210 | 0.201 | 0.203, 0.210, 0.303, 0.245, 0.205, 0.201, 0.213 | 344,664 B | 0.37 |
| Python 3.12.3 | 2.042 | 1.799 | 2.099, 2.118, 1.904, 1.906, 2.042, 1.799, 2.282 | — | — |

## allocation — 2M short-lived list literals + built strings

- Verified identical output (all variants): `2000020780000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.088 | 0.083 | 0.083, 0.088, 0.093, 0.088, 0.085, 0.107, 0.087 | 345,224 B | 0.87 |
| Rust (hand-written) | 0.115 | 0.113 | 0.113, 0.114, 0.116, 0.114, 0.115, 0.136, 0.201 | 339,872 B | 0.12 |
| Python 3.12.3 | 0.960 | 0.880 | 0.880, 1.075, 1.064, 0.922, 0.909, 0.960, 0.975 | — | — |

## structs — list of 2000 structs updated by index, 20000 passes (structs_work(2000, 20000))

- Verified identical output (all variants): `285897000`
- Embedded tests: passed (`onx test`, and again inside the timed build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.049 | 0.047 | 0.047, 0.058, 0.087, 0.060, 0.047, 0.049, 0.048 | 344,320 B | 0.87 |
| Rust (hand-written) | 0.048 | 0.047 | 0.047, 0.047, 0.047, 0.048, 0.051, 0.049, 0.080 | 339,456 B | 0.19 |
| Python 3.12.3 | 7.488 | 6.913 | 7.894, 6.965, 7.508, 7.488, 7.245, 7.503, 6.913 | — | — |
