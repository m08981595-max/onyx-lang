#!/usr/bin/env python3
"""Replay the saved AI-repair trial evidence.

For every case in manifest.json, copy the repaired .onx files
from repaired/<case>/ into a temp directory, build them
(``onx build main.onx -o prog``, embedded tests included), run
the program, and compare stdout with expected.txt exactly.

Usage: python3 tests/ai_repair_corpus/replay.py [--case ID ...]
Exit code 0 when every replayed case passes, 1 otherwise.
This replays the saved repairs; it does not re-run the model
trial itself (see attempts.json / RESULTS.md for that log).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

CORPUS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(CORPUS))


def replay_case(case):
    repaired = os.path.join(CORPUS, "repaired", case["id"])
    with tempfile.TemporaryDirectory() as tmp:
        for name in os.listdir(repaired):
            if name.endswith(".onx"):
                shutil.copyfile(os.path.join(repaired, name),
                                os.path.join(tmp, name))
        build = subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"),
             "build", "main.onx", "-o", "prog"],
            cwd=tmp, capture_output=True, text=True, timeout=300)
        if build.returncode != 0:
            return False, build.returncode, None, "", build.stderr
        run = subprocess.run([os.path.join(tmp, "prog")], cwd=tmp,
                             capture_output=True, text=True,
                             timeout=60)
        with open(os.path.join(CORPUS,
                               case["expected_stdout_file"]),
                  encoding="utf-8") as f:
            expected = f.read()
        ok = run.returncode == 0 and run.stdout == expected
        return ok, build.returncode, run.returncode, run.stdout, \
            run.stderr


def main(argv):
    with open(os.path.join(CORPUS, "manifest.json"),
              encoding="utf-8") as f:
        manifest = json.load(f)
    cases = manifest["cases"]
    if argv[:1] == ["--case"]:
        wanted = set(argv[1:])
        cases = [c for c in cases if c["id"] in wanted]
    passed = 0
    for case in cases:
        ok, build_rc, run_rc, stdout, stderr = replay_case(case)
        passed += ok
        print(f"{case['id']}: {'pass' if ok else 'FAIL'} "
              f"(build={build_rc} run={run_rc} "
              f"stdout={stdout!r})")
        if not ok and stderr:
            print(stderr, file=sys.stderr)
    print(f"{passed}/{len(cases)} repaired cases replayed "
          f"successfully")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
