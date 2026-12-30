# AI repair experiment — slice 5.0 results

- Date: 2026-12-30 (re-run after the 5.0 review fixes; the earlier run's repairs were not saved, so its result was not replayable evidence and is superseded by this one)
- Repairing model: Muse Spark (subagent, depth 2/2)
- Protocol: diagnostic.json regenerated from the fixed tool and the contract/result category label corrected before the trial; repairs authored from each case .onx files and diagnostic.json only; expected.txt read only by this runner, after building, to judge stdout; at most 3 build attempts per case (onx build main.onx -o prog, then run).
- Success = build succeeded within 3 attempts, program exited 0, and stdout matched `expected.txt` exactly.
- Evidence: repaired files in `repaired/<case>/`, the per-attempt log in `attempts.json`, and `python3 tests/ai_repair_corpus/replay.py` replays all saved repairs end to end (build + run + stdout compare).

## Total: 50/50 — target ≥40/50: MET

| Category | Passed |
|---|---|
| syntax | 10/10 |
| type | 10/10 |
| name | 10/10 |
| contract/result | 10/10 |
| import | 10/10 |

## Per case

| Case | Category | Result | Build attempts |
|---|---|---|---|
| syntax-01 | syntax | success | 1 |
| syntax-02 | syntax | success | 1 |
| syntax-03 | syntax | success | 1 |
| syntax-04 | syntax | success | 1 |
| syntax-05 | syntax | success | 1 |
| syntax-06 | syntax | success | 1 |
| syntax-07 | syntax | success | 1 |
| syntax-08 | syntax | success | 1 |
| syntax-09 | syntax | success | 1 |
| syntax-10 | syntax | success | 1 |
| type-01 | type | success | 1 |
| type-02 | type | success | 1 |
| type-03 | type | success | 1 |
| type-04 | type | success | 1 |
| type-05 | type | success | 1 |
| type-06 | type | success | 1 |
| type-07 | type | success | 1 |
| type-08 | type | success | 1 |
| type-09 | type | success | 1 |
| type-10 | type | success | 1 |
| name-01 | name | success | 1 |
| name-02 | name | success | 1 |
| name-03 | name | success | 1 |
| name-04 | name | success | 1 |
| name-05 | name | success | 1 |
| name-06 | name | success | 1 |
| name-07 | name | success | 1 |
| name-08 | name | success | 1 |
| name-09 | name | success | 1 |
| name-10 | name | success | 1 |
| contract-01 | contract/result | success | 1 |
| contract-02 | contract/result | success | 1 |
| contract-03 | contract/result | success | 1 |
| contract-04 | contract/result | success | 1 |
| contract-05 | contract/result | success | 1 |
| contract-06 | contract/result | success | 1 |
| contract-07 | contract/result | success | 1 |
| contract-08 | contract/result | success | 1 |
| contract-09 | contract/result | success | 1 |
| contract-10 | contract/result | success | 1 |
| import-01 | import | success | 1 |
| import-02 | import | success | 1 |
| import-03 | import | success | 1 |
| import-04 | import | success | 1 |
| import-05 | import | success | 1 |
| import-06 | import | success | 1 |
| import-07 | import | success | 1 |
| import-08 | import | success | 1 |
| import-09 | import | success | 1 |
| import-10 | import | success | 1 |

## Notes

- All 50 cases passed on the first build attempt in this re-run, including `name-04` (reserved `len` renamed directly to `value`).
- No repair was revised after seeing `expected.txt`; the runner read it only to judge stdout.
