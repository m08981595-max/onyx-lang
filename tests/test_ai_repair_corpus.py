#!/usr/bin/env python3
"""Milestone 5 slice 5.0 item 5: the AI-repair corpus guard.

tests/ai_repair_corpus/ holds 50 intentionally broken programs
(10 syntax, 10 type, 10 name/scope, 10 contract/result, 10 import),
each with the diagnostic.json the tool actually emitted and the
stdout expected after a repair.  This test re-runs every case and
asserts the emitted envelope is byte-for-byte the stored
diagnostic.json, so the corpus cannot drift silently when
diagnostics change.  The repair trial itself (model + JSON only,
3 attempts, target >=40/50) is described in
tests/ai_repair_corpus/README.md; its evidence -- the repaired
files under repaired/, the per-attempt log attempts.json, and the
replay script replay.py -- is checked for shape here and can be
re-run end to end with ``python3 tests/ai_repair_corpus/replay.py``.

Run: python3 tests/test_ai_repair_corpus.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, "tests", "ai_repair_corpus")

CATEGORY_OK = {
    "syntax": {"syntax"},
    "type": {"type"},
    "name": {"name"},
    "contract/result": {"contract", "result"},
    "import": {"import"},
}


def load_manifest():
    with open(os.path.join(CORPUS, "manifest.json"),
              encoding="utf-8") as f:
        return json.load(f)


class CorpusShapeTest(unittest.TestCase):
    def test_checkout_line_endings_pinned_lf(self):
        # Permanent guard for Windows CI run 66 (commit 0432e3b):
        # the stored diagnostic.json files carry byte offsets into
        # the corpus .onx sources, so a checkout that rewrites LF
        # to CRLF (Git for Windows' core.autocrlf=true default,
        # no .gitattributes) shifts every offset after line 1 and
        # this corpus -- plus the other golden/offset slice
        # suites -- fails on Windows while passing on Linux.
        # Reproduced locally by converting the tree to CRLF:
        # 35 corpus subtests failed on offset drift alone
        # (e.g. offset 48 where the stored envelope says 45).
        # The repo-level pin is the fix; removing it reopens the
        # failure, so its presence is asserted here.
        with open(os.path.join(ROOT, ".gitattributes"),
                  encoding="utf-8") as f:
            rules = [line.strip() for line in f
                     if line.strip() and not line.startswith("#")]
        self.assertIn("* text=auto eol=lf", rules)

    def test_fifty_cases_ten_per_category(self):
        manifest = load_manifest()
        self.assertEqual(manifest["case_count"], 50)
        self.assertEqual(len(manifest["cases"]), 50)
        self.assertEqual(manifest["categories"],
                         {c: 10 for c in CATEGORY_OK})
        ids = [c["id"] for c in manifest["cases"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_files_and_expected_output_present(self):
        for case in load_manifest()["cases"]:
            for key in ("entry", "expected_stdout_file",
                        "diagnostic_file"):
                path = os.path.join(CORPUS, case[key])
                self.assertTrue(os.path.isfile(path),
                                f"{case['id']}: missing {case[key]}")
            for rel in case["support_files"]:
                self.assertTrue(
                    os.path.isfile(os.path.join(CORPUS, rel)),
                    f"{case['id']}: missing support {rel}")
            with open(os.path.join(CORPUS,
                                   case["expected_stdout_file"]),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), case["expected_stdout"],
                                 case["id"])
            self.assertTrue(case["expected_stdout"].endswith("\n"),
                            case["id"])

    def test_stored_diagnostic_is_one_error_with_recorded_code(self):
        for case in load_manifest()["cases"]:
            with open(os.path.join(CORPUS, case["diagnostic_file"]),
                      encoding="utf-8") as f:
                envelope = json.load(f)
            self.assertFalse(envelope["ok"], case["id"])
            self.assertEqual(len(envelope["diagnostics"]), 1,
                             case["id"])
            diag = envelope["diagnostics"][0]
            self.assertEqual(diag["code"], case["diagnostic_code"],
                             case["id"])
            self.assertEqual(diag["category"],
                             case["diagnostic_category"], case["id"])
            self.assertIn(diag["category"],
                          CATEGORY_OK[case["category"]], case["id"])
            self.assertEqual(diag["severity"], "error", case["id"])


class CorpusStillBrokenTest(unittest.TestCase):
    def test_every_case_fails_with_exactly_its_one_code(self):
        for case in load_manifest()["cases"]:
            with self.subTest(case=case["id"]):
                with tempfile.TemporaryDirectory() as tmp:
                    case_dir = os.path.join(CORPUS, case["id"])
                    for name in os.listdir(case_dir):
                        if name.endswith(".onx"):
                            shutil.copyfile(
                                os.path.join(case_dir, name),
                                os.path.join(tmp, name))
                    proc = subprocess.run(
                        [sys.executable, os.path.join(ROOT, "onyx.py"),
                         "build", "--format", "json", "main.onx",
                         "-o", "prog"],
                        cwd=tmp, capture_output=True, text=True,
                        timeout=120)
                    self.assertNotEqual(proc.returncode, 0, case["id"])
                    self.assertEqual(proc.returncode,
                                     case["exit_code"], case["id"])
                    # Literal guard: the whole envelope, byte for
                    # byte, is the stored diagnostic.json -- not
                    # just the same code.
                    with open(os.path.join(
                            CORPUS, case["diagnostic_file"]),
                            encoding="utf-8") as f:
                        self.assertEqual(proc.stdout, f.read(),
                                         case["id"])
                    envelope = json.loads(proc.stdout)
                    self.assertEqual(len(envelope["diagnostics"]), 1,
                                     case["id"])
                    self.assertEqual(
                        envelope["diagnostics"][0]["code"],
                        case["diagnostic_code"], case["id"])
                    self.assertFalse(
                        os.path.exists(os.path.join(tmp, "prog")),
                        case["id"])


class RepairEvidenceTest(unittest.TestCase):
    """The saved trial evidence: repaired files + attempt log."""

    def test_repaired_files_and_attempt_log_cover_every_case(self):
        manifest = load_manifest()
        with open(os.path.join(CORPUS, "attempts.json"),
                  encoding="utf-8") as f:
            log = json.load(f)
        self.assertEqual(log["case_count"], 50)
        self.assertGreaterEqual(log["passed"], 40)
        by_id = {entry["id"]: entry for entry in log["cases"]}
        self.assertEqual(sorted(by_id),
                         sorted(c["id"] for c in manifest["cases"]))
        for case in manifest["cases"]:
            entry = by_id[case["id"]]
            self.assertTrue(entry["success"], case["id"])
            self.assertGreaterEqual(len(entry["attempts"]), 1)
            self.assertLessEqual(len(entry["attempts"]), 3)
            last = entry["attempts"][-1]
            self.assertEqual(last["build_exit_code"], 0, case["id"])
            self.assertEqual(last["run_exit_code"], 0, case["id"])
            self.assertTrue(last["stdout_matches_expected"],
                            case["id"])
            repaired_dir = os.path.join(CORPUS, "repaired",
                                        case["id"])
            self.assertTrue(os.path.isfile(
                os.path.join(repaired_dir, "main.onx")), case["id"])
            for rel in case["support_files"]:
                self.assertTrue(os.path.isfile(os.path.join(
                    repaired_dir, os.path.basename(rel))),
                    case["id"])
        self.assertTrue(os.path.isfile(
            os.path.join(CORPUS, "replay.py")))


if __name__ == "__main__":
    unittest.main()
