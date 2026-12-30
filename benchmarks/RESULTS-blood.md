# ONYX vs Blood v0.0.27 — head-to-head raw results (after borrowed split)

- Date: 2026-12-30T09:03:01Z (run start; EET 11:03). This is a
  re-measurement after the borrowed-`split` escape analysis, on the
  then-current ONYX working tree; the earlier same-day post-split run
  (04:33Z) and the pre-split v0.0.26 run are kept as history below.
- Machine: InstaBox `vivid-rocket-0689`, 4 vCPUs, AMD EPYC (model string as
  reported by /proc/cpuinfo), 7.8 GiB RAM, Linux 6.18.60-instabox x86_64,
  glibc 2.41. **All three variants ran on this same machine**, so the
  ONYX/Blood/Rust comparison below is same-machine. Numbers in
  `RESULTS-linux.md` are from a different machine and whatever
  ONYX build that file's header records — see the cross-machine
  note at the end.
- Toolchains: Blood `blood 0.0.27 (#b574eb11, store vintage #b6a0044a)`
  (official release archive, see provenance below; latest release at run
  time per the GitHub API, re-checked 2026-12-30T09:02Z,
  published 2026-12-30T03:19:07Z);
  rustc 1.99.0 (b940084d7 2026-09-28); Python 3.13.5 (ONYX compiler host);
  clang 19.1.7 (Blood's linker dependency).
- ONYX build measured: a snapshot of the working tree taken
  2026-12-30T09:02Z, after the borrowed-`split` escape analysis landed
  (the `strings` build report announced `borrowed split: 1 site(s)`).
  Snapshot SHA-256: `onyx.py`
  `6b60ab40409dc36c59aeb8b74c98079ec02a005d050813e2379fc946cd659e78`,
  `frontend.py`
  `5d9fcd3af92960438e2761c9355de0b0a16bb19f3f77748eb96ec5076fe990d0`,
  `verifier.py`
  `e591224e822f90999ab2f82aceedc7c3496af334e540b966eb8f4bb596fd4c68`,
  `diagnostics.py`
  `3f4ba2287aa1b4bd47e71855c0fa54edbca609d93821fe6453caf16e51c73752`.
  The hashes were re-verified on the InstaBox machine after transfer,
  and the working tree still matched them when this report was
  written; the numbers are tied to the snapshot above, not to whatever
  `onyx.py` contains at reading time.
- Workloads: the five milestone-4 workloads in `benchmarks/workloads/`
  (`compute`, `strings`, `lists`, `allocation`, `structs`), translated to
  Blood with the same algorithm and the same sizes (sources in the
  appendix; unchanged from the v0.0.26 run and accepted as-is by
  v0.0.27). ONYX ran the unmodified `.onx` files; hand-written Rust ran
  the unmodified `.rs` files with the same rustc flags as `run_suite.py`
  (`--edition 2021 -O -C overflow-checks=on -C debuginfo=0
  -C strip=symbols`).
- Method: outputs verified byte-identical across all three variants
  before timing (that run is the warmup), then 7 timed whole-process
  wall-clock runs per variant, interleaved round-robin with rotating
  order, output re-verified on every timed run. Median reported, raw runs
  kept. Build time is a single sample per variant.
- Build-time asymmetry, stated plainly: the ONYX build includes the
  mandatory embedded tests running inside the build. The Blood build
  (`blood build --release`) does **not** run tests; `blood test` was run
  separately before each build (all passed 1/1; the per-workload test
  times are listed with each workload). Blood ran with an isolated fresh
  `HOME`, so its incremental cache in `~/.cache/blood` (~33 MB by the end
  of the run) started cold and warmed during the suite; its build times
  are single samples under that condition. ONYX/rustc have no such cache
  in this setup.
- One machine, five workloads, one run of the suite. Each workload's
  result stands alone below — no overall winner and no "fastest
  language" claim for either side.

## Blood provenance and safety

- Downloaded only on the isolated InstaBox machine, never installed
  locally: `blood-0.0.27-linux-x86_64.tar.gz` (149,756,344 bytes) and
  `SHA256SUMS.txt` from the official `anomalyco/blood` GitHub release
  `v0.0.27` (the latest release at run time, checked through the GitHub
  API on the machine itself before downloading).
- SHA-256 verified before extraction or execution:
  `cf8ed8424b7a6bf28425c3464ba9f4d4c005bd0a3c424a14df612ece0e28878a`
  — `sha256sum -c` against `SHA256SUMS.txt` reported OK, and the hash
  matches both the GitHub API asset digest and the hash printed in the
  v0.0.27 release notes.
- No install script was run; the archive was extracted in a scratch
  directory with an isolated `HOME` and `./blood` executed from there.
  After the run the whole scratch directory (454 MB: archive, extracted
  toolchain, packages, binaries, ONYX snapshot, and the ~33 MB
  isolated `~/.cache/blood`) was deleted from InstaBox and verified
  absent, `~/.cache/blood` in the real home was verified absent,
  `/data` free space returned to its pre-run value (8.7 GiB
  available), and the machine was suspended back to its prior state.
- Blood is early pre-alpha per its own README and release notes
  (ownership-checker gaps, unaudited crypto/TLS); this measurement says
  nothing about safety.

## Summary (median seconds per run, same machine)

| Workload | ONYX (safe) | Blood 0.0.27 (--release) | ONYX / Blood | Rust hand-written |
|---|---:|---:|---:|---:|
| compute | 0.168 | 0.175 | 0.97x | 0.169 |
| strings | 0.014 | 0.010 | 1.51x | 0.012 |
| lists | 0.114 | 0.920 | 0.12x | 0.113 |
| allocation | 0.035 | 0.075 | 0.47x | 0.072 |
| structs | 0.032 | 0.029 | 1.09x | 0.031 |

Reading, workload by workload (no aggregate verdict): `compute` is a
three-way tie within noise (0.168 / 0.175 / 0.169). On `strings`, Blood
is ~1.5x faster than ONYX by median (0.010 vs 0.014) and ~1.3x faster
than the hand-written Rust mirror (0.012) — the Rust mirror pays
`chars().count()` for ONYX `len` semantics while Blood `.len()` is the
stored byte length (ASCII here, so outputs agree, but the work differs;
that part of the gap is semantics, not codegen). At 8–21 ms per run the
`strings` medians are noisy (Blood's own runs span 0.008–0.021 s); the
earlier same-day run measured Blood 0.008 vs ONYX 0.014 (~1.7x). This
is the post-borrowed-`split` number: the same workload measured ONYX
0.041 vs Blood 0.008 (~4.9x) before the escape analysis. On `lists`,
ONYX is ~8.1x faster than Blood (0.114 vs 0.920) — Blood's 5M-element
push/sort/reverse/clone path is the outlier of the suite (consistent
across all 7 runs, 0.889–0.974 s; cause not isolated — sort
implementation vs growth policy not separated), and the result
describes this integer-list workload only. On `allocation`, ONYX is
~2.1x faster than Blood in this workload (0.035 vs 0.075; ONYX also
measures below the hand-written Rust mirror, 0.072, whose `format!`
label build differs from ONYX's fused `+ str(int)` codegen — see the
translation notes). On `structs`, Blood is ~1.1x ahead by median
(0.029 vs 0.032), at ~30 ms where process startup is a visible
fraction and the raw ranges overlap.

## Per-workload raw results

### compute — data-dependent integer loop, 40M iterations

- Verified identical output (all variants): `20000273086826`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.73 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.168 | 0.168 | 0.168, 0.168, 0.172, 0.171, 0.168, 0.168, 0.176 | 342,384 B | 0.51 |
| Blood 0.0.27 | 0.175 | 0.173 | 0.186, 0.175, 0.174, 0.177, 0.174, 0.175, 0.173 | 194,888 B | 0.74 |
| Rust (hand-written) | 0.169 | 0.168 | 0.169, 0.168, 0.168, 0.176, 0.168, 0.169, 0.170 | 337,584 B | 0.06 |

### strings — join / split / upper / len over 200 words, 6000 rounds

- Verified identical output (all variants): `9474000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.61 s, run separately before the build).
- ONYX build report announced `borrowed split: 1 site(s)` for this workload (parts borrow the source text, no per-part allocation).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.014 | 0.014 | 0.015, 0.014, 0.014, 0.017, 0.014, 0.014, 0.016 | 358,448 B | 1.01 |
| Blood 0.0.27 | 0.010 | 0.008 | 0.021, 0.010, 0.009, 0.009, 0.008, 0.015, 0.010 | 264,520 B | 0.54 |
| Rust (hand-written) | 0.012 | 0.012 | 0.012, 0.015, 0.012, 0.012, 0.012, 0.012, 0.016 | 346,816 B | 0.14 |

### lists — append 5M LCG values, sort, reverse, iterate, copy, iterate

- Verified identical output (all variants): `480624877`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.70 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.114 | 0.110 | 0.111, 0.116, 0.114, 0.119, 0.110, 0.114, 0.112 | 349,064 B | 0.77 |
| Blood 0.0.27 | 0.920 | 0.889 | 0.941, 0.920, 0.907, 0.889, 0.933, 0.915, 0.974 | 215,368 B | 1.01 |
| Rust (hand-written) | 0.113 | 0.111 | 0.111, 0.114, 0.113, 0.114, 0.117, 0.112, 0.112 | 344,192 B | 0.18 |

### allocation — 2M short-lived list literals + built strings

- Verified identical output (all variants): `2000020780000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.54 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.035 | 0.034 | 0.037, 0.036, 0.035, 0.034, 0.036, 0.035, 0.034 | 345,024 B | 0.54 |
| Blood 0.0.27 | 0.075 | 0.074 | 0.074, 0.074, 0.075, 0.076, 0.074, 0.077, 0.076 | 203,080 B | 0.56 |
| Rust (hand-written) | 0.072 | 0.069 | 0.073, 0.069, 0.072, 0.069, 0.075, 0.070, 0.074 | 339,432 B | 0.07 |

### structs — list of 2000 structs updated by index, 20000 passes

- Verified identical output (all variants): `285897000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.55 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.032 | 0.029 | 0.029, 0.032, 0.029, 0.034, 0.037, 0.034, 0.029 | 343,864 B | 0.49 |
| Blood 0.0.27 | 0.029 | 0.026 | 0.029, 0.026, 0.028, 0.034, 0.033, 0.032, 0.026 | 203,080 B | 0.54 |
| Rust (hand-written) | 0.031 | 0.029 | 0.030, 0.031, 0.029, 0.036, 0.037, 0.029, 0.033 | 338,984 B | 0.08 |
## Fairness limits and translation notes

- Same machine, same algorithm, same sizes, byte-identical outputs,
  interleaved timing — the runtime comparison is as fair as this setup
  gets. Remaining asymmetries:
  - **Overflow semantics:** ONYX safe mode and the Rust mirror run with
    overflow checks on. Blood's default integer-overflow behaviour in
    `--release` was not separately verified (no workload overflows i64,
    so it cannot affect these numbers, but "safe vs safe" is only proven
    for ONYX/Rust here).
  - **`len` semantics (strings, allocation):** ONYX `len(str)` counts
    characters; Blood `.len()` is byte length. ASCII-only data makes the
    outputs identical, but Blood does less work per call. The Rust
    mirror deliberately pays `chars().count()`; Blood has no equivalent
    in the translation.
  - **Translation choices:** Blood has no string `+`, so `allocation`
    builds the label with `push` + interpolation, while ONYX's
    `"item-" + str(i % 1000)` now compiles to a single allocation with
    the integer written directly into the result string (the fused
    `str(int)` codegen); the Rust mirror uses `format!`. These are
    three different label-building paths for the same output, which is
    part of what the `allocation` numbers measure. `lists` copy is
    `xs.clone()` (ONYX `.copy()`). `structs` index conversion
    `j.to_u64()` is required by Blood's `Vec` indexing. No pre-sizing
    (`with_capacity`) anywhere, matching the ONYX/Rust versions. Blood
    code is a direct translation, not idiomatically optimized; a Blood
    expert might do better, especially on `lists`.
  - **Build times** are single samples with the cache/test asymmetries
    stated above; treat them as workflow indication, not a verdict.
  - **Binary size:** Blood binaries are smaller (195–265 KB vs ONYX
    342–358 KB). Blood links only libc; ONYX/Rust also link libgcc_s.
    Neither is stripped beyond ONYX/Rust's `strip=symbols` rustc flag;
    Blood's `--release` output was taken as produced.
  - Shared/virtualized machine: absolute times will move on other
    hardware; ratios on this machine are the result. `strings` runs are
    ~8–21 ms and `structs` ~30 ms, so process startup is a visible
    fraction there and the ratios are noisier than the longer workloads.

## Previous runs (historical)

The first post-split head-to-head (2026-12-30T04:33Z, same InstaBox
machine, same Blood v0.0.27 archive, ONYX snapshot
`onyx.py 64e8a157…` from before that day's milestone-5 work) measured
these medians: compute ONYX 0.170 / Blood 0.175 / Rust 0.170, strings
0.014 / 0.008 / 0.013, lists 0.115 / 0.952 / 0.119, allocation
0.038 / 0.076 / 0.069, structs 0.032 / 0.029 / 0.031. The re-measurement
above (09:03Z, current tree) agrees within run-to-run noise on every
workload; the largest median move is Blood `strings` 0.008 → 0.010,
inside its own raw spread.

The first head-to-head (2026-12-29, same InstaBox machine, Blood
v0.0.26, ONYX **before** the borrowed-`split` escape analysis and before
the fused `str(int)` allocation codegen) measured these medians:
compute ONYX 0.173 / Blood 0.176, strings 0.041 / 0.008, lists
0.119 / 0.991, allocation 0.089 / 0.074, structs 0.030 / 0.027. Those
numbers are history, not a baseline to mix with the table above: both
compilers changed since (Blood 0.0.26 → 0.0.27, ONYX gained borrowed
split and fused string building), so per-workload deltas cannot be
attributed to one side alone without re-running the old pair.

## Cross-machine note vs RESULTS-linux.md

`RESULTS-linux.md` is regenerated by `benchmarks/run_suite.py` on
whatever machine runs it, so its date, machine, toolchains and
medians are whatever that file's own header records at reading
time; this report deliberately quotes none of them, because a
copied median goes stale the next time the suite re-runs. The
two reports are also from different machines and different ONYX
builds, so no machine-vs-codegen split can be proven by comparing
them. Do not compare Blood's numbers above against
`RESULTS-linux.md` directly; compare against the same-machine
ONYX column in the summary table above.

## Appendix: Blood translations used

Each workload was its own package (`blood new <name>`, entry
`<name>.main`) with this `main.blood`; `blood test` ran the embedded
small-case tests (same values as the `.onx` tests) before building.

```blood
// compute
namespace compute
pub fn compute(n: i64) -> i64 {
    let x: i64 = 1
    let acc: i64 = 0
    let i: i64 = 0
    while i < n {
        x = (x * 31 + i) % 1000003
        acc = acc + x
        i = i + 1
    }
    acc
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("${compute(40000000)}\n")?
}
test "compute small cases" {
    assert compute(0) == 0
    assert compute(1) == 31
    assert compute(10) == 2916811
}
```

```blood
// strings
namespace strings
pub fn strings_work(rounds: i64) -> i64 {
    let words: Vec<str> = []
    let i: i64 = 0
    while i < 200 {
        words.push("word${i % 100}")
        i = i + 1
    }
    let total: i64 = 0
    let r: i64 = 0
    while r < rounds {
        let text = std.text.join(words, ",")
        let parts = text.split(",")
        total = total + parts.len().to_i64() + text.upper().len().to_i64()
        r = r + 1
    }
    total
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("${strings_work(6000)}\n")?
}
test "strings small cases" {
    assert strings_work(0) == 0
    assert strings_work(1) == 1579
    assert strings_work(3) == 4737
}
```

```blood
// lists
namespace lists
pub fn lists_work(n: i64) -> i64 {
    let xs: Vec<i64> = []
    let x: i64 = 1
    let i: i64 = 0
    while i < n {
        x = (x * 1103515245 + 12345) % 100000
        xs.push(x)
        i = i + 1
    }
    xs.sort()
    xs.reverse()
    let total: i64 = 0
    for v in xs {
        total = total + v % 97
    }
    let ys = xs.clone()
    for v in ys {
        total = total + v % 89
    }
    total
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("${lists_work(5000000)}\n")?
}
test "lists small cases" {
    assert lists_work(0) == 0
    assert lists_work(5) == 432
    assert lists_work(100) == 9535
}
```

```blood
// allocation
namespace allocation
pub fn allocation_work(rounds: i64) -> i64 {
    let total: i64 = 0
    let i: i64 = 0
    while i < rounds {
        let xs: Vec<i64> = [i, i + 1, i + 2, i + 3, i + 4, i + 5, i + 6, i + 7]
        let label = "item-"
        label.push("${i % 1000}")
        total = total + xs[3] + label.len().to_i64()
        i = i + 1
    }
    total
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("${allocation_work(2000000)}\n")?
}
test "allocation small cases" {
    assert allocation_work(0) == 0
    assert allocation_work(3) == 30
    assert allocation_work(1000) == 510390
}
```

```blood
// structs
namespace structs
pub struct Particle { name: str, x: i64, y: i64, vx: i64, vy: i64 }
pub fn structs_work(n: i64, passes: i64) -> i64 {
    let pts: Vec<Particle> = []
    let i: i64 = 0
    while i < n {
        pts.push(Particle { name: "particle", x: i, y: i * 2, vx: (i % 7) + 1, vy: (i % 5) + 1 })
        i = i + 1
    }
    let p: i64 = 0
    while p < passes {
        let j: i64 = 0
        while j < n {
            pts[j.to_u64()].x = pts[j.to_u64()].x + pts[j.to_u64()].vx
            pts[j.to_u64()].y = pts[j.to_u64()].y + pts[j.to_u64()].vy
            j = j + 1
        }
        p = p + 1
    }
    let total: i64 = 0
    for pt in pts {
        total = total + pt.x + pt.y
    }
    total
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("${structs_work(2000, 20000)}\n")?
}
test "structs small cases" {
    assert structs_work(0, 5) == 0
    assert structs_work(3, 2) == 33
    assert structs_work(10, 10) == 775
}
```
