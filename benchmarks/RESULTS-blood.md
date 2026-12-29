# ONYX vs Blood v0.0.26 — head-to-head raw results

- Date: 2026-12-29T21:21Z (run start; EET 23:21)
- Machine: InstaBox `vivid-rocket-0689`, 4 vCPUs, AMD EPYC (model string as
  reported by /proc/cpuinfo), 7.8 GiB RAM, Linux 6.18.60-instabox x86_64,
  glibc 2.41. **All three variants ran on this same machine**, so the
  ONYX/Blood/Rust comparison below is same-machine. Numbers in
  `RESULTS-linux.md` are from a different (local) machine and an earlier
  ONYX build — see the cross-machine note at the end.
- Toolchains: Blood `blood 0.0.26 (#9278c48e, store vintage #33f2e756)`
  (official release archive, see provenance below); rustc 1.99.0
  (b940084d7 2026-09-28); Python 3.13.5 (ONYX compiler host);
  clang 19.1.7 (Blood's linker dependency).
- Workloads: the five milestone-4 workloads in `benchmarks/workloads/`
  (`compute`, `strings`, `lists`, `allocation`, `structs`), translated to
  Blood with the same algorithm and the same sizes (sources in the
  appendix). ONYX ran the unmodified `.onx` files; hand-written Rust ran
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
  separately before each build (all passed; cached re-runs measured
  0.028–0.033 s per package afterwards). Blood also reuses an incremental
  cache in `~/.cache/blood` (37 MB after the run), warm from the first
  probe build, so its build times are warm-cache numbers. ONYX/rustc have
  no such cache in this setup.
- One machine, five workloads, one run of the suite. Raw numbers only —
  not a "fastest language" claim for either side.

## Blood provenance and safety

- Downloaded only on the isolated InstaBox machine, never installed
  locally: `blood-0.0.26-linux-x86_64.tar.gz` (144,212,448 bytes) and
  `SHA256SUMS.txt` from the official `anomalyco/blood` GitHub release
  `v0.0.26`.
- SHA-256 verified before extraction or execution:
  `48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6`
  — `sha256sum -c` reported OK, and the hash matches the one printed in
  the v0.0.26 release notes.
- No install script was run; the archive was extracted in a scratch
  directory and `./blood` executed from there. All benchmark files,
  the extracted toolchain, and `~/.cache/blood` were deleted from
  InstaBox after the run.
- Blood is early pre-alpha per its own README (ownership-checker gaps,
  unaudited crypto/TLS); this measurement says nothing about safety.

## Summary (median seconds per run, same machine)

| Workload | ONYX (safe) | Blood 0.0.26 (--release) | ONYX / Blood | Rust hand-written |
|---|---:|---:|---:|---:|
| compute | 0.173 | 0.176 | 0.98x | 0.175 |
| strings | 0.041 | 0.008 | 4.86x | 0.013 |
| lists | 0.119 | 0.991 | 0.12x | 0.120 |
| allocation | 0.089 | 0.074 | 1.21x | 0.071 |
| structs | 0.030 | 0.027 | 1.14x | 0.030 |

Reading: compute is a three-way tie. Blood is ~4.9x faster than ONYX on
`strings` (and ~1.6x faster than the hand-written Rust mirror, which pays
`chars().count()` for ONYX `len` semantics while Blood `.len()` is the
stored byte length — ASCII here, so outputs agree, but the work differs;
that part of the gap is semantics, not codegen). ONYX is ~8.3x faster
than Blood on `lists` — Blood's 5M-element push/sort/reverse/clone path
is the outlier of the suite (consistent across all 7 runs, 0.90–1.05 s;
cause not isolated — sort implementation vs growth policy not separated).
`allocation` and `structs` are close, Blood 1.1–1.2x ahead.

## Per-workload raw results

### compute — data-dependent integer loop, 40M iterations

- Verified identical output (all variants): `20000273086826`
- Embedded tests: ONYX passed; Blood `blood test` passed (1/1).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.173 | 0.169 | 0.169, 0.207, 0.174, 0.171, 0.170, 0.173, 0.175 | 342,384 B | 0.50 |
| Blood 0.0.26 | 0.176 | 0.171 | 0.176, 0.185, 0.187, 0.176, 0.173, 0.171, 0.189 | 207,176 B | 0.58 |
| Rust (hand-written) | 0.175 | 0.169 | 0.169, 0.178, 0.175, 0.179, 0.174, 0.169, 0.175 | 337,584 B | 0.07 |

### strings — join / split / upper / len over 200 words, 6000 rounds

- Verified identical output (all variants): `9474000`
- Embedded tests: ONYX passed; Blood `blood test` passed (1/1).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.041 | 0.040 | 0.044, 0.041, 0.041, 0.045, 0.040, 0.041, 0.040 | 362,592 B | 1.17 |
| Blood 0.0.26 | 0.008 | 0.008 | 0.009, 0.008, 0.008, 0.009, 0.008, 0.008, 0.010 | 276,808 B | 0.68 |
| Rust (hand-written) | 0.013 | 0.013 | 0.013, 0.013, 0.015, 0.013, 0.014, 0.019, 0.013 | 346,832 B | 0.16 |

### lists — append 5M LCG values, sort, reverse, iterate, copy, iterate

- Verified identical output (all variants): `480624877`
- Embedded tests: ONYX passed; Blood `blood test` passed (1/1).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.119 | 0.116 | 0.119, 0.124, 0.117, 0.119, 0.125, 0.116, 0.121 | 349,064 B | 0.72 |
| Blood 0.0.26 | 0.991 | 0.899 | 0.899, 0.954, 1.001, 0.991, 1.038, 0.986, 1.054 | 231,752 B | 0.84 |
| Rust (hand-written) | 0.120 | 0.116 | 0.120, 0.132, 0.135, 0.124, 0.119, 0.116, 0.118 | 344,208 B | 0.18 |

### allocation — 2M short-lived list literals + built strings

- Verified identical output (all variants): `2000020780000`
- Embedded tests: ONYX passed; Blood `blood test` passed (1/1).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.089 | 0.086 | 0.098, 0.087, 0.087, 0.094, 0.091, 0.089, 0.086 | 342,904 B | 0.48 |
| Blood 0.0.26 | 0.074 | 0.072 | 0.072, 0.075, 0.074, 0.072, 0.074, 0.073, 0.074 | 219,464 B | 0.57 |
| Rust (hand-written) | 0.071 | 0.069 | 0.071, 0.069, 0.072, 0.071, 0.069, 0.072, 0.071 | 339,448 B | 0.08 |

### structs — list of 2000 structs updated by index, 20000 passes

- Verified identical output (all variants): `285897000`
- Embedded tests: ONYX passed; Blood `blood test` passed (1/1).
- Note: `RESULTS-linux.md` and `benchmarks/README.md` describe this
  workload as "120 structs, 200 passes", but the current
  `workloads/structs.onx` runs `structs_work(2000, 20000)` and prints
  `285897000` — the same output recorded in `RESULTS-linux.md`, so that
  run already used the current sizes and only the description text is
  stale. This run used the file as-is for all three variants.

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.030 | 0.029 | 0.033, 0.030, 0.032, 0.029, 0.032, 0.030, 0.029 | 343,864 B | 0.49 |
| Blood 0.0.26 | 0.027 | 0.026 | 0.027, 0.029, 0.027, 0.031, 0.026, 0.028, 0.026 | 219,464 B | 0.56 |
| Rust (hand-written) | 0.030 | 0.029 | 0.029, 0.030, 0.029, 0.029, 0.034, 0.030, 0.031 | 338,984 B | 0.09 |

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
    builds the label with `push` + interpolation (ONYX `+` lowers to
    `format!` with extra copies — that difference is part of each
    language's current surface). `lists` copy is `xs.clone()` (ONYX
    `.copy()`). `structs` index conversion `j.to_u64()` is required by
    Blood's `Vec` indexing. No pre-sizing (`with_capacity`) anywhere,
    matching the ONYX/Rust versions. Blood code is a direct translation,
    not idiomatically optimized; a Blood expert might do better,
    especially on `lists`.
  - **Build times** are single samples with the cache/test asymmetries
    stated above; treat them as workflow indication, not a verdict.
  - **Binary size:** Blood binaries are smaller (207–277 KB vs ONYX
    342–363 KB). Blood links only libc; ONYX/Rust also link libgcc_s.
    Neither is stripped beyond ONYX/Rust's `strip=symbols` rustc flag;
    Blood's `--release` output was taken as produced.
  - Shared/virtualized machine: absolute times will move on other
    hardware; ratios on this machine are the result. `structs` runs are
    ~30 ms, so process startup is a visible fraction there and in
    Blood `strings` (~8 ms).

## Cross-machine note vs RESULTS-linux.md

`RESULTS-linux.md` (2026-12-29, local machine, rustc 1.100.1) recorded
ONYX medians: compute 0.332, strings 0.190, lists 0.208, allocation
0.202, structs 0.047. On InstaBox the same ONYX workloads ran
0.173 / 0.041 / 0.119 / 0.089 / 0.030. The InstaBox machine is roughly
1.7–2.3x faster on compute/lists/allocation/structs, so those gaps are
mostly machine. `strings` improved 4.6x, beyond the machine factor,
consistent with milestone-4 codegen work landing after that report —
but with machine and code both changed, the split cannot be proven from
these two reports alone. Do not compare Blood's numbers above against
`RESULTS-linux.md` directly; compare against the same-machine ONYX
column.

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
