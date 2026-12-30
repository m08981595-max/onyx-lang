# ONYX benchmark suite — Windows results (CI summary)

- Date: 2026-12-30
- Machine: GitHub Actions `windows-latest` runner (**Windows Server** —
  not Windows 11 and not a personal machine)
- Source: commit `8a71544`, CI run
  https://github.com/m08981595-max/onyx-lang/actions/runs/52657949147
  (green). The numbers below are the medians reported in that run's
  annotations; the **full raw report** (every timed run, minimum,
  binary size, and build time per variant) is in the run log itself,
  between the suite's BEGIN/END markers — it is not reproduced here,
  because the runner's workspace file is discarded with the runner
  and only the annotation medians were carried over.
- Method: same suite and fairness rules as
  [`README.md`](README.md) and [`RESULTS-linux.md`](RESULTS-linux.md):
  outputs verified identical across variants before timing (with the
  documented CRLF→LF fold for Python on Windows), 1 warmup (the
  verification run) + **7 timed whole-process wall-clock runs** per
  variant, interleaved round-robin with rotating order; **median**
  reported. ONYX safe mode (overflow checks on, contracts runtime,
  mandatory embedded tests inside the build) vs hand-written Rust
  built with the identical rustc flags (`--edition 2021 -O`,
  overflow-checks=on, debuginfo=0, strip=symbols) vs Python
  (interpreter, startup included). The Windows path inside CI is the
  temporary hook at the end of `tests/test_ui_js.py`
  (`tests/test_windows_benchmark.py`): it runs
  `tests/test_milestone4.py` first — its failure fails the step and
  the benchmark never starts — then this suite, printing the raw
  report to the CI log.
- Limits: one CI runner, five workloads, one run of the suite.
  Medians are rounded to 3 decimals in the annotations, so a ratio
  recomputed from the rounded medians can differ in the last digit
  from the reported ratio (e.g. structs); the reported ratio is the
  one from the run. The faster workloads (`strings`, `structs`) are
  ~0.03–0.04s, so process startup is a visible part of their numbers
  and their ratios are noisier. These are raw numbers for tracking
  codegen overhead against hand-written Rust — not a "fastest
  language" claim, and no promise for other workloads or machines.

## Summary (median seconds per run, 7 runs)

| Workload | ONYX | Rust hand-written | ONYX / Rust | Python |
|---|---:|---:|---:|---:|
| compute | 0.202 | 0.203 | 1.00x | 4.758 |
| strings | 0.028 | 0.029 | 0.97x | 0.079 |
| lists | 0.128 | 0.129 | 0.99x | 1.734 |
| allocation | 0.108 | 0.154 | 0.70x | 0.837 |
| structs | 0.042 | 0.041 | 1.01x | 5.606 |

Every workload is inside the milestone-4 target — no slower than
hand-written Rust by more than 20% — on this runner and these five
workloads, with the target unchanged. `allocation` at 0.70x is this
workload only, not a general claim. Linux numbers from the last full
suite run are in [`RESULTS-linux.md`](RESULTS-linux.md); the two
machines differ, so compare ratios within each file, not absolute
times across files.
