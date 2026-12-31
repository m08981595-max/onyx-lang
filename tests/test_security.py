#!/usr/bin/env python3
"""SECURITY-AUDIT.md confirmed findings F1-F4, permanent cases.

F1: building is execution -- the warning is in --help and
README, tests stay mandatory (no --no-tests), and
check/emit-rust execute nothing while build runs the tests.
F2: the embedded-test runner is resource-capped (memory,
per-file size, work-directory total, CPU) with the applied
limits reported per platform.
F3: rustc has a declared timeout and its whole tree is
killed at it.
F4: one source/module file is size-capped and one directory
check is count-capped, both failing explicitly at the bound.
F5: the test work-directory quota also caps entry count, so
an empty-file flood cannot exhaust inodes under the byte cap.
F6: the test runner does not inherit the builder's
environment, so secrets in it cannot reach test code.
F7: imported modules are capped in total (count and source
bytes), not only per file.

Run: python3 tests/test_security.py
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import onyx  # noqa: E402

ONX = [sys.executable, os.path.join(ROOT, "onyx.py")]


def run_onx(args, cwd=None):
    return subprocess.run(ONX + args, capture_output=True,
                          text=True, cwd=cwd, timeout=120)


class F1BuildIsExecutionTest(unittest.TestCase):
    def test_warning_in_help_and_readme(self):
        self.assertIn("WARNING — building is execution",
                      onyx.USAGE)
        self.assertIn("Never build a .onx", onyx.USAGE)
        self.assertIn("check or\nemit-rust, which never "
                      "execute", onyx.USAGE)
        with open(os.path.join(ROOT, "README.md"),
                  encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("تحذير — البناء تنفيذ", readme)
        self.assertIn("مش عزل (sandbox)", readme)

    def test_check_and_emit_rust_execute_nothing_build_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "marker.txt")
            main = os.path.join(tmp, "main.onx")
            with open(main, "w", encoding="utf-8") as f:
                f.write(
                    'test "side effect":\n'
                    f'    match write_file("{marker}", "ran"):\n'
                    '        case ok(n):\n'
                    '            assert True\n'
                    '        case err(e):\n'
                    '            assert False\n'
                    'def main():\n'
                    '    print("m")\n')
            proc = run_onx(["check", main])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(os.path.exists(marker),
                             "check executed the test")
            proc = run_onx(["emit-rust", main])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(os.path.exists(marker),
                             "emit-rust executed the test")
            # No skip flag exists: mandatory means mandatory.
            proc = run_onx(["build", "--no-tests", main,
                            "-o", os.path.join(tmp, "prog")])
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(os.path.exists(marker))
            proc = run_onx(["build", main, "-o",
                            os.path.join(tmp, "prog")])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(os.path.exists(marker),
                            "build did not run the embedded test")


class F2TestRunnerResourceLimitsTest(unittest.TestCase):
    LIMITS = {"memory_bytes": 256 * 1024 * 1024,
              "file_size_bytes": 1024 * 1024,
              "cpu_seconds": 10,
              "work_dir_bytes": 1024 * 1024}

    def test_declared_limit_values(self):
        self.assertEqual(onyx.TEST_RUNNER_MEMORY_LIMIT_BYTES,
                         1024 * 1024 * 1024)
        self.assertEqual(onyx.TEST_RUNNER_FILE_SIZE_LIMIT_BYTES,
                         64 * 1024 * 1024)
        self.assertEqual(onyx.TEST_RUNNER_WORK_DIR_LIMIT_BYTES,
                         256 * 1024 * 1024)
        self.assertEqual(onyx.TEST_RUNNER_TIMEOUT_SECONDS, 120)

    def test_memory_cap_stops_allocation(self):
        result = onyx._run_capped(
            [sys.executable, "-c",
             "x = bytearray(2 * 1024 ** 3); print(len(x))"],
            timeout=30, resource_limits=dict(self.LIMITS))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"2147483648", result.stdout)
        self.assertIn("memory", result.limits_applied)

    @unittest.skipUnless(os.name == "posix",
                         "RLIMIT_FSIZE is POSIX; Windows "
                         "declares file_size unapplied instead")
    def test_file_size_cap_bounds_one_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = onyx._run_capped(
                [sys.executable, "-c",
                 "open('big', 'wb').write(b'x' * 10000000)"],
                cwd=tmp, timeout=30,
                resource_limits=dict(self.LIMITS))
            self.assertNotEqual(result.returncode, 0)
            self.assertLessEqual(
                os.path.getsize(os.path.join(tmp, "big")),
                self.LIMITS["file_size_bytes"])
            self.assertIn("file_size", result.limits_applied)

    def test_work_dir_quota_kills_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = ("import time\n"
                    "for i in range(200):\n"
                    "    open(f'f{i}', 'wb').write(b'x' * 100000)\n"
                    "    time.sleep(0.01)\n")
            limits = dict(self.LIMITS)
            limits["file_size_bytes"] = 64 * 1024 * 1024
            start = time.monotonic()
            result = onyx._run_capped(
                [sys.executable, "-c", code], cwd=tmp,
                timeout=30, resource_limits=limits)
            self.assertLess(time.monotonic() - start, 15)
            self.assertEqual(result.limit_exceeded, "work_dir")
            self.assertIn("work_dir", result.limits_applied)

    @unittest.skipUnless(os.name == "posix",
                         "RLIMIT_CPU signal mapping is POSIX")
    def test_cpu_cap_reports_as_timeout(self):
        start = time.monotonic()
        result = onyx._run_capped(
            [sys.executable, "-c", "while True: pass"],
            timeout=30, resource_limits={"cpu_seconds": 1})
        self.assertLess(time.monotonic() - start, 15)
        self.assertTrue(result.timed_out)
        self.assertIn("cpu", result.limits_applied)

    @unittest.skipIf(sys.platform == "win32",
                     "per-file size cap is declared unapplied "
                     "on Windows (Job Objects have no such "
                     "limit); the applied-names case covers it")
    def test_onyx_test_cannot_write_past_file_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = os.path.join(tmp, "main.onx")
            with open(main, "w", encoding="utf-8") as f:
                f.write(
                    'test "writes a huge file":\n'
                    '    s = "x"\n'
                    '    i = 0\n'
                    '    while i < 27:\n'
                    '        s = s + s\n'
                    '        i = i + 1\n'
                    '    match write_file("big.txt", s):\n'
                    '        case ok(n):\n'
                    '            assert False\n'
                    '        case err(e):\n'
                    '            assert True\n'
                    'def main():\n'
                    '    print("m")\n')
            proc = run_onx(["build", main, "-o",
                            os.path.join(tmp, "prog")])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(
                os.path.exists(os.path.join(tmp, "big.txt")))


class F3RustcTimeoutTest(unittest.TestCase):
    def test_declared_rustc_timeout(self):
        self.assertEqual(onyx.RUSTC_TIMEOUT_SECONDS, 300)

    def test_rustc_build_passes_timeout_and_names_it(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen.update(kwargs)
            return onyx._CappedResult(
                b"", b"", -9, True, (), [],
                {"stdout": 0, "stderr": 0})

        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(
                    onyx, "_run_capped", fake_run):
            out = os.path.join(tmp, "prog")
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.rustc_build("fn main() {}", out)
            self.assertEqual(seen.get("timeout"),
                             onyx.RUSTC_TIMEOUT_SECONDS)
            self.assertIn("rustc timed out after 300 seconds",
                          str(ctx.exception))
            self.assertFalse(os.path.exists(out))

    @unittest.skipUnless(os.name == "posix",
                         "fake rustc is a POSIX sh script")
    def test_hanging_rustc_tree_is_killed(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "grandchild-ran")
            fake = os.path.join(tmp, "rustc")
            with open(fake, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n"
                        f"(sleep 2; touch {marker}) &\n"
                        "sleep 30\n")
            os.chmod(fake, 0o755)
            out = os.path.join(tmp, "prog")
            start = time.monotonic()
            with unittest.mock.patch.object(
                    onyx, "find_rustc", lambda: fake):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.rustc_build("fn main() {}", out,
                                     timeout=1)
            self.assertLess(time.monotonic() - start, 10)
            self.assertIn("rustc timed out after 1 seconds",
                          str(ctx.exception))
            self.assertFalse(os.path.exists(out))
            time.sleep(2.5)
            self.assertFalse(
                os.path.exists(marker),
                "rustc grandchild survived the timeout kill")


class F4SizeAndCountLimitsTest(unittest.TestCase):
    def test_declared_limit_values(self):
        self.assertEqual(onyx.SOURCE_FILE_LIMIT_BYTES,
                         16 * 1024 * 1024)
        self.assertEqual(onyx.CHECK_DIR_FILE_LIMIT, 1000)
        self.assertEqual(onyx.CHECK_DIR_DIRECTORY_LIMIT, 10000)
        self.assertEqual(onyx.CHECK_DIR_ENTRY_LIMIT, 100000)

    def test_read_regular_bytes_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f.onx")
            with open(path, "wb") as f:
                f.write(b"x" * 100)
            self.assertEqual(
                len(onyx._read_regular_bytes(path, max_bytes=100)),
                100)
            self.assertIsNone(
                onyx._read_regular_bytes(path, max_bytes=99))

    def test_oversized_source_refused_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "big.onx")
            with open(path, "wb") as f:
                f.truncate(onyx.SOURCE_FILE_LIMIT_BYTES + 1)
            start = time.monotonic()
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.read_source(path)
            self.assertLess(time.monotonic() - start, 5)
            self.assertIn("16777216", str(ctx.exception))
            proc = run_onx(["check", path])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("16 MiB", proc.stderr)

    def test_oversized_module_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "helper.onx"), "wb") as f:
                f.truncate(onyx.SOURCE_FILE_LIMIT_BYTES + 1)
            main = os.path.join(tmp, "main.onx")
            with open(main, "w", encoding="utf-8") as f:
                f.write("import helper\nprint(1)\n")
            proc = run_onx(["check", main])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("16 MiB", proc.stderr)

    def _write_files(self, tmp, count):
        for i in range(count):
            with open(os.path.join(tmp, f"f{i}.onx"), "w",
                      encoding="utf-8") as f:
                f.write("print(1)\n")

    def test_check_dir_file_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_files(tmp, 4)
            with unittest.mock.patch.object(
                    onyx, "CHECK_DIR_FILE_LIMIT", 3):
                files, errors = onyx._check_dir_files(tmp)
            self.assertEqual(files, [])
            self.assertEqual(len(errors), 1)
            self.assertIn("more than 3 unique .onx files",
                          str(errors[0]))
            proc = run_onx(["check", tmp])
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_check_dir_file_limit_via_cli_at_real_bound(self):
        # The real bound is 1000; the monkeypatched case above
        # pins the mechanism, this pins the declared text.
        self.assertIn("1000 unique .onx files", onyx.USAGE)

    def test_check_dir_directory_and_entry_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(4):
                os.makedirs(os.path.join(tmp, f"d{i}"))
            with unittest.mock.patch.object(
                    onyx, "CHECK_DIR_DIRECTORY_LIMIT", 3):
                files, errors = onyx._check_dir_files(tmp)
            self.assertEqual(files, [])
            self.assertIn("more than 3 directories",
                          str(errors[0]))
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(5):
                with open(os.path.join(tmp, f"x{i}.txt"), "w") as f:
                    f.write("x")
            with unittest.mock.patch.object(
                    onyx, "CHECK_DIR_ENTRY_LIMIT", 3):
                files, errors = onyx._check_dir_files(tmp)
            self.assertEqual(files, [])
            self.assertIn("more than 3 directory entries",
                          str(errors[0]))

    def test_hardlinked_file_counts_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = os.path.join(tmp, "a.onx")
            with open(first, "w", encoding="utf-8") as f:
                f.write("print(1)\n")
            try:
                os.link(first, os.path.join(tmp, "b.onx"))
            except OSError:
                self.skipTest("hardlinks unsupported here")
            with unittest.mock.patch.object(
                    onyx, "CHECK_DIR_FILE_LIMIT", 1):
                files, errors = onyx._check_dir_files(tmp)
            self.assertEqual(errors, [])
            self.assertEqual(len(files), 1)


class F5WorkDirEntryLimitTest(unittest.TestCase):
    def test_declared_entry_limit(self):
        self.assertEqual(
            onyx.TEST_RUNNER_WORK_DIR_ENTRY_LIMIT, 10000)
        self.assertIn("10000 entries", onyx.USAGE)

    def test_empty_file_flood_is_stopped_by_entry_cap(self):
        # Zero bytes written: the 256 MiB byte quota alone
        # never trips on this shape.
        with tempfile.TemporaryDirectory() as tmp:
            code = ("import time\n"
                    "for i in range(30000):\n"
                    "    open(f'f{i}', 'wb').close()\n"
                    "    time.sleep(0.001)\n")
            start = time.monotonic()
            result = onyx._run_capped(
                [sys.executable, "-c", code], cwd=tmp,
                timeout=30,
                resource_limits={
                    "work_dir_bytes":
                        onyx.TEST_RUNNER_WORK_DIR_LIMIT_BYTES,
                    "work_dir_entries": 50})
            self.assertLess(time.monotonic() - start, 15)
            self.assertEqual(result.limit_exceeded,
                             "work_dir_entries")
            self.assertIn("work_dir", result.limits_applied)
            self.assertLess(len(os.listdir(tmp)), 5000)


class F6TestRunnerEnvTest(unittest.TestCase):
    def test_env_allowlist_drops_secrets(self):
        with unittest.mock.patch.dict(
                os.environ,
                {"ONYX_TEST_SECRET": "marker-value",
                 "LANG": "C.UTF-8"}):
            env = onyx._test_runner_env()
        self.assertNotIn("ONYX_TEST_SECRET", env)
        self.assertEqual(env.get("LANG"), "C.UTF-8")

    @unittest.skipUnless(os.name == "posix",
                         "/proc/self/environ is POSIX")
    def test_embedded_test_cannot_read_builder_env(self):
        # The language has no environment builtin; the leak
        # was read_file("/proc/self/environ") printing the
        # inherited environment into the build log.
        with tempfile.TemporaryDirectory() as tmp:
            main = os.path.join(tmp, "main.onx")
            with open(main, "w", encoding="utf-8") as f:
                f.write(
                    'test "env":\n'
                    '    match read_file('
                    '"/proc/self/environ"):\n'
                    '        case ok(s):\n'
                    '            print(s)\n'
                    '        case err(e):\n'
                    '            print("no-proc")\n'
                    'def main():\n'
                    '    print("m")\n')
            with unittest.mock.patch.dict(
                    os.environ,
                    {"ONYX_TEST_SECRET": "marker-value-9f3"}):
                proc = run_onx(["test", main])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("marker-value-9f3",
                             proc.stdout + proc.stderr)


class F7ImportedModuleTotalsTest(unittest.TestCase):
    def test_declared_total_limits(self):
        self.assertEqual(onyx.IMPORTED_MODULE_COUNT_LIMIT,
                         10000)
        self.assertEqual(
            onyx.IMPORTED_SOURCE_TOTAL_LIMIT_BYTES,
            64 * 1024 * 1024)
        self.assertIn("10000\n      distinct modules",
                      onyx.USAGE)

    def _modules(self, tmp, count=3):
        for i in range(count):
            with open(os.path.join(tmp, f"m{i}.onx"), "w",
                      encoding="utf-8") as f:
                f.write(f"def f{i}() -> int:\n"
                        f"    return {i}\n")
        return "".join(f"import m{i}\n"
                       for i in range(count)) + "print(1)\n"

    def test_module_count_total_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self._modules(tmp)
            with unittest.mock.patch.object(
                    onyx, "IMPORTED_MODULE_COUNT_LIMIT", 2):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.compile_source(src, base_dir=tmp)
            self.assertIn("too many imported modules",
                          str(ctx.exception))
            # At the real bound the same program compiles.
            onyx.compile_source(src, base_dir=tmp)

    def test_module_bytes_total_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self._modules(tmp)
            with unittest.mock.patch.object(
                    onyx,
                    "IMPORTED_SOURCE_TOTAL_LIMIT_BYTES", 10):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.compile_source(src, base_dir=tmp)
            self.assertIn("imported modules total over",
                          str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
