# ONYX vs Blood v0.0.28 — head-to-head raw results (after counted split + fused len)

- Date: 2026-12-30T20:35:27Z (run start; EET 22:35), suite finished
  20:35:54Z. This is a re-measurement after the counted-`split`
  and fused-`len(upper/lower/split)` lowerings, the shared
  index check in place assignment, and borrowed struct
  iteration, against the then-latest Blood release (still
  v0.0.28, checked through the GitHub API on the machine
  itself before downloading) and the then-current ONYX
  working tree. The earlier same-day runs (19:37Z after
  borrowed `split`, 09:03Z and 04:33Z with v0.0.27, and the
  pre-split v0.0.26 run) are kept as history below. A first
  run of this suite at 20:33:07Z, minutes earlier and before
  borrowed struct iteration landed, is also recorded below
  as a repeatability check; the table is the 20:35Z run.
- Machine: InstaBox `vivid-rocket-0689`, 4 vCPUs, AMD EPYC (model string as
  reported by /proc/cpuinfo), 7.8 GiB RAM, Linux 6.18.60-instabox x86_64,
  glibc 2.41. **All three variants ran on this same machine**, so the
  ONYX/Blood/Rust comparison below is same-machine. Numbers in
  `RESULTS-linux.md` are from a different machine and whatever
  ONYX build that file's header records — see the cross-machine
  note at the end.
- Toolchains: Blood `blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)`
  (official release archive, see provenance below; latest release at run
  time per the GitHub API, checked on the machine itself before
  downloading, published 2026-12-30T09:29:24Z);
  rustc 1.99.0 (b940084d7 2026-09-28); Python 3.13.5 (ONYX compiler host);
  clang 19.1.7 (Blood's linker dependency). `BLOOD_CPU`/`BLOOD_JOBS`
  were unset (Blood defaults).
- ONYX build measured: a snapshot of the working tree taken
  2026-12-30T20:34Z, after the lowerings above landed (the
  `strings` build report announced the counted split site;
  the `structs` build report listed no copies). Snapshot
  SHA-256: `onyx.py`
  `ad0ecd6a06739d3cc0eafbdc54897b141a396a0176a70c5fd65ab06284c41266`,
  `frontend.py`
  `3ebdc18abaa784b79b163b9c4f7bdd2280209f5eb0c627b2256bb57c201ac88d`,
  `verifier.py`
  `08dcc74cf0204da11498ed63a6cfb20fa1e3b39a742102c82438d23cb0026f65`,
  `diagnostics.py`
  `f17fcfa278e074bf0bbfda685b9ddc2a25fb1e7e6ea9119e9333b81f2a78e7ee`,
  `formatter.py`
  `56086f230e9fe7b9c497227697dddc3b8e287242a61bd7d8b969d62e105c7692`,
  `packages.py`
  `9d12fa33da0429c965b370c9617b54a52b5ffa853ae9a6ede368fd0ac2aea165`,
  `diagnostics_registry.json`
  `f9aba6c3c75e3a656abc3239024dbdbf1be8134621e6916300a3781334701985`,
  `onx`
  `5c4690ead149fb77fecadadb1f5a732cc510fe147866aafb32e6ff913a2ce4e7`.
  The hashes were re-verified on the InstaBox machine after transfer;
  the numbers are tied to the snapshot above, not to whatever
  `onyx.py` contains at reading time. (`packages.py` differs
  from the 19:37Z snapshot: parallel milestone-5 work touched
  it between runs; it does not affect these workloads'
  generated code, and the other files except `onyx.py` are
  byte-identical to that snapshot.)
- Workloads: the five milestone-4 workloads in `benchmarks/workloads/`
  (`compute`, `strings`, `lists`, `allocation`, `structs`), translated to
  Blood with the same algorithm and the same sizes (sources in the
  appendix; unchanged from the v0.0.26 run and accepted as-is by
  v0.0.27 and v0.0.28). ONYX ran the unmodified `.onx` files;
  hand-written Rust ran the unmodified `.rs` files with the same rustc
  flags as `run_suite.py` (`--edition 2021 -O -C overflow-checks=on
  -C debuginfo=0 -C strip=symbols`).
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
  `HOME`, so its incremental cache in `~/.cache/blood` started cold and
  warmed during the suite; its build times are single samples under that
  condition. ONYX/rustc have no such cache in this setup.
- One machine, five workloads, two runs of the suite minutes
  apart. Each workload's result stands alone below — no
  overall winner and no "fastest language" claim for either
  side. In particular this run does **not** show ONYX
  beating Blood in general: Blood is still ahead on
  `strings` and `structs` below, by the medians stated.

## Blood provenance and safety

- Downloaded only on the isolated InstaBox machine, never installed
  locally: `blood-0.0.28-linux-x86_64.tar.gz` (149,681,457 bytes) and
  `SHA256SUMS.txt` (631 bytes) from the official `anomalyco/blood`
  GitHub release `v0.0.28` (the latest release at run time, checked
  through the GitHub API on the machine itself before downloading).
- SHA-256 verified before extraction or execution:
  `6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b`
  — checked against `SHA256SUMS.txt`, and the hash matches the
  GitHub API asset digest. `SHA256SUMS.txt` itself hashed to
  `4aeba791cf32f29ca111e3b9774d04d0cbb91a7f79244fd4e271384c8a890150`,
  matching its GitHub API asset digest.
- No install script was run; the archive was extracted in a scratch
  directory with an isolated `HOME` and `./blood` executed from there.
  After the run the whole scratch directory (470,337,664 bytes
  including both runs' archives, extracted toolchain, packages,
  binaries, ONYX snapshot, and the isolated `~/.cache/blood`) was
  deleted from InstaBox and verified absent, `~/.cache/blood` in the
  real home was verified absent, `/data` free space returned to its
  pre-run value (8.7 GiB available), and the machine was suspended
  back to its prior state.
- Blood is early pre-alpha per its own README and release notes
  (ownership-checker gaps, unaudited crypto/TLS); this measurement says
  nothing about safety.

## What changed in ONYX since the 19:37Z run, and why

Diagnosis from the generated Rust of the 19:37Z snapshot,
then the fix for each cause — all safe Rust, no `unsafe`,
and no silent difference from CPython (permanent cases in
`tests/test_milestone4.py`, differential cases in
`tools/differential.py`; the full differential run after
these changes is recorded in `COMPARISON.md`):

- `strings`: `len(text.upper())` allocated the uppercased
  string (1,379 bytes, 6,000 times), scanned it to build it,
  then scanned it again to count characters; `parts =
  text.split(",")` allocated a `Vec<&str>` (borrowed parts,
  no per-part allocation) although only `len(parts)` was
  read. Now `len(s.upper())` / `len(s.lower())` count by
  scanning `s` with no allocation — ASCII is one SIMD
  `is_ascii` scan returning the byte length, non-ASCII sums
  the exact per-character case-mapping counts, expansions
  (ß → SS) and the CPython exception characters included,
  with a test pinning the exception tables to the ones
  `upper`/`lower` themselves use — and a split result read
  only through `len()` is counted by scanning for
  separators, materializing no parts list at all (same
  empty-separator failure, same overlapping-separator
  count). Direct `len(s.split(sep))` / `len(s.split())`
  fuse the same way. What remains per round is the `join`
  allocation and copy, one separator scan, and one ASCII
  scan; Blood's `.len()` is still the stored byte length
  (O(1) after its `upper()`), so part of the remaining gap
  is semantics, not codegen — ONYX `len` counts characters
  for any Unicode input, and that did not change.
- `structs`: `pts[j].x = pts[j].x + pts[j].vx` resolved the
  index — negative-index adjustment plus bounds check —
  three times per statement (six per inner iteration), and
  the final `for pt in pts` cloned every struct, `name`
  string included, to read two integers. Now a place
  assignment whose RHS is pure (no call can mutate the list
  or the index) and starts with that same element shares
  one resolved index for every read and the store, with the
  first runtime failure preserved exactly; augmented
  assignment shares its already-resolved index the same
  way; and struct iteration that reads only scalar fields
  borrows each element instead of cloning it. The constant
  `name: "particle"` still allocates one owned string per
  struct at construction (2,000 allocations, once — measured
  not to be the gap), and the checked-overflow adds remain:
  the hand-written Rust mirror with overflow checks on
  measures the same as ONYX here, so the remaining gap to
  Blood is consistent with overflow semantics and struct
  layout (`String` field vs Blood's `str`), not with index
  checks LLVM had mostly already optimized away. That is
  why this run's `structs` median barely moved despite the
  generated code dropping from six index resolutions to
  two per iteration.

## Summary (median seconds per run, same machine)

| Workload | ONYX (safe) | Blood 0.0.28 (--release) | ONYX / Blood | Rust hand-written |
|---|---:|---:|---:|---:|
| compute | 0.170 | 0.175 | 0.98x | 0.171 |
| strings | 0.012 | 0.009 | 1.36x | 0.013 |
| lists | 0.115 | 0.982 | 0.12x | 0.113 |
| allocation | 0.035 | 0.076 | 0.46x | 0.071 |
| structs | 0.032 | 0.028 | 1.13x | 0.031 |

Reading, workload by workload (no aggregate verdict): `compute` is a
three-way tie within noise (0.170 / 0.175 / 0.171). On `strings`, Blood
is ~1.36x faster than ONYX by median (0.009 vs 0.012), narrowed from
~1.70x at 19:37Z by the counted split and fused `len(upper)`
above; ONYX now measures below the hand-written Rust mirror
(0.013), whose `to_uppercase().chars().count()` still
allocates and rescans. The Rust mirror and ONYX both pay
character-count `len` semantics while Blood `.len()` is the
stored byte length (ASCII here, so outputs agree, but the work differs;
that part of the gap is semantics, not codegen). At 8–13 ms per run the
`strings` medians are noisy; the repeat run minutes earlier
measured ONYX 0.012 / Blood 0.009
(~1.39x), so read the gap as a ~1.37–1.39x band at
this scale, not a precise constant. A scaled diagnostic
(10x rounds, same machine, not the headline workload)
measured ONYX 0.109 vs Blood 0.077 (~1.42x), so the gap is
per-round work, not process startup. On `lists`, ONYX is
~8.5x faster than Blood (0.115 vs 0.982) — Blood's
5M-element push/sort/reverse/clone path is the outlier of the suite
(consistent across all 7 runs; cause not isolated — sort
implementation vs growth policy not separated), and the result
describes this integer-list workload only. On `allocation`, ONYX is
~2.2x faster than Blood in this workload (0.035 vs 0.076; ONYX also
measures below the hand-written Rust mirror, 0.071, whose `format!`
label build differs from ONYX's fused `+ str(int)` codegen — see the
translation notes). On `structs`, Blood is ~1.13x ahead by median
(0.028 vs 0.032), essentially unchanged from 19:37Z
(~1.11x) for the reasons in the diagnosis above; the repeat
run measured ONYX 0.030 / Blood 0.027
(~1.11x), and a scaled diagnostic (10x passes) measured
ONYX 0.286 vs Blood 0.259 (~1.10x), so the gap is per-iteration
work at ~30 ms scale, absolute ~3 ms in the headline workload.

Repeat run (20:33:07Z, same machine and Blood archive,
ONYX snapshot before borrowed struct iteration; medians):
compute ONYX 0.171 / Blood 0.175, strings ONYX 0.012 / Blood 0.009, lists ONYX 0.114 / Blood 0.925, allocation ONYX 0.035 / Blood 0.075, structs ONYX 0.030 / Blood 0.027. It agrees with the table within run-to-run noise on
every workload; the two ONYX snapshots differ only in the
`structs` iteration lowering.

## Per-workload raw results

### compute — data-dependent integer loop, 40M iterations

- Verified identical output (all variants): `20000273086826`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.61 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.170 | 0.169 | 0.171, 0.170, 0.169, 0.172, 0.170, 0.170, 0.174 | 342,384 B | 0.59 |
| Blood 0.0.28 | 0.175 | 0.172 | 0.176, 0.173, 0.177, 0.176, 0.175, 0.172, 0.174 | 194,888 B | 0.79 |
| Rust (hand-written) | 0.171 | 0.170 | 0.172, 0.170, 0.171, 0.172, 0.171, 0.170, 0.184 | 337,584 B | 0.07 |

### strings — join / split / upper / len over 200 words, 6000 rounds

- Verified identical output (all variants): `9474000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.61 s, run separately before the build).
- ONYX build report announced `borrowed split: 1 site(s)` for this workload, counted form: the split result is read only through `len(parts)`, so no parts list is materialized at all, and `len(text.upper())` is counted by scanning the text without building the uppercased string (see the diagnosis section below).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.012 | 0.012 | 0.012, 0.012, 0.013, 0.012, 0.012, 0.012, 0.012 | 350,320 B | 0.62 |
| Blood 0.0.28 | 0.009 | 0.008 | 0.009, 0.009, 0.008, 0.009, 0.010, 0.009, 0.009 | 264,520 B | 0.61 |
| Rust (hand-written) | 0.013 | 0.012 | 0.013, 0.017, 0.013, 0.012, 0.015, 0.013, 0.013 | 346,816 B | 0.14 |

### lists — append 5M LCG values, sort, reverse, iterate, copy, iterate

- Verified identical output (all variants): `480624877`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.72 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.115 | 0.111 | 0.152, 0.113, 0.111, 0.116, 0.112, 0.115, 0.118 | 349,064 B | 0.68 |
| Blood 0.0.28 | 0.982 | 0.900 | 0.963, 0.982, 0.916, 1.245, 0.987, 0.984, 0.900 | 215,368 B | 0.95 |
| Rust (hand-written) | 0.113 | 0.112 | 0.114, 0.112, 0.112, 0.138, 0.113, 0.113, 0.117 | 344,192 B | 0.19 |

### allocation — 2M short-lived list literals + built strings

- Verified identical output (all variants): `2000020780000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.52 s, run separately before the build).

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.035 | 0.035 | 0.035, 0.035, 0.035, 0.036, 0.038, 0.035, 0.038 | 345,024 B | 0.51 |
| Blood 0.0.28 | 0.076 | 0.073 | 0.078, 0.076, 0.076, 0.079, 0.076, 0.074, 0.073 | 203,080 B | 0.53 |
| Rust (hand-written) | 0.071 | 0.069 | 0.069, 0.071, 0.070, 0.071, 0.071, 0.071, 0.070 | 339,432 B | 0.09 |

### structs — list of 2000 structs updated by index, 20000 passes

- Verified identical output (all variants): `285897000`
- Embedded tests: ONYX passed (inside build); Blood `blood test` passed (1/1, 0.55 s, run separately before the build).
- ONYX build report listed no copies for this workload: the final `for pt in pts` reads only scalar fields, so each element borrows instead of cloning the struct (and its `name` string) per iteration.

| Variant | Median (s) | Min (s) | Raw runs (s) | Binary size | Build time (s) |
|---|---:|---:|---|---:|---:|
| ONYX (safe) | 0.032 | 0.030 | 0.032, 0.030, 0.033, 0.031, 0.030, 0.032, 0.032 | 343,568 B | 0.51 |
| Blood 0.0.28 | 0.028 | 0.027 | 0.027, 0.030, 0.027, 0.031, 0.029, 0.028, 0.027 | 203,080 B | 0.55 |
| Rust (hand-written) | 0.031 | 0.029 | 0.030, 0.030, 0.029, 0.031, 0.031, 0.032, 0.032 | 338,984 B | 0.10 |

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
    outputs identical, but Blood does less work per call: after its
    `upper()` allocation its length is O(1), while ONYX scans the text
    once to count the uppercased characters without allocating. The
    Rust mirror deliberately pays `to_uppercase().chars().count()`.
  - **Translation choices:** Blood has no string `+`, so `allocation`
    builds the label with `push` + interpolation, while ONYX's
    `"item-" + str(i % 1000)` compiles to a single allocation with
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
    342–350 KB). Blood links only libc; ONYX/Rust also link libgcc_s.
    Neither is stripped beyond ONYX/Rust's `strip=symbols` rustc flag;
    Blood's `--release` output was taken as produced.
  - Shared/virtualized machine: absolute times will move on other
    hardware; ratios on this machine are the result. `strings` runs are
    ~8–13 ms and `structs` ~27–33 ms, so process startup is a visible
    fraction there and the ratios are noisier than the longer workloads;
    the scaled diagnostics in the reading above separate startup from
    per-round work for those two.

## Previous runs (historical)

The previous head-to-head (2026-12-30T19:37Z, same InstaBox
machine, Blood v0.0.28, ONYX after borrowed `split` but
before counted split / fused `len` / shared index check /
borrowed struct iteration) measured these medians: compute
ONYX 0.170 / Blood 0.175 / Rust 0.170, strings 0.015 /
0.009 / 0.013, lists 0.119 / 0.963 / 0.115, allocation
0.036 / 0.075 / 0.071, structs 0.030 / 0.027 / 0.031. The
`strings` improvement above (0.015 → 0.012) is the
counted-split and fused-`len` lowerings; `structs` did not
move beyond noise, for the reasons stated. Both compilers
also changed in other respects between runs (ONYX gained
milestone-5 work; `packages.py` changed), so per-workload
deltas on the other three workloads cannot be attributed
to one side alone.

The post-split v0.0.27 runs that day (09:03Z and 04:33Z,
same machine) measured: compute ONYX 0.168 / Blood 0.175 /
Rust 0.169, strings 0.014 / 0.010 / 0.012, lists 0.114 /
0.920 / 0.113, allocation 0.035 / 0.075 / 0.072, structs
0.032 / 0.029 / 0.031 (09:03Z); and compute 0.170 / 0.175 /
0.170, strings 0.014 / 0.008 / 0.013, lists 0.115 / 0.952 /
0.119, allocation 0.038 / 0.076 / 0.069, structs 0.032 /
0.029 / 0.031 (04:33Z).

The first head-to-head (2026-12-29, same InstaBox machine, Blood
v0.0.26, ONYX **before** the borrowed-`split` escape analysis and before
the fused `str(int)` allocation codegen) measured these medians:
compute ONYX 0.173 / Blood 0.176, strings 0.041 / 0.008, lists
0.119 / 0.991, allocation 0.089 / 0.074, structs 0.030 / 0.027. Those
numbers are history, not a baseline to mix with the table above: both
compilers changed since (Blood 0.0.26 → 0.0.28, ONYX gained borrowed
and counted split, fused string building and fused `len`), so
per-workload deltas cannot be attributed to one side alone without
re-running the old pair.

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
