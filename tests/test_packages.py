#!/usr/bin/env python3
"""Milestone 5 slice 5.4 preparation: local locked packages.

Run: python3 tests/test_packages.py

Acceptance (MILESTONE5-DESIGN.md section 2, slice 5.4):
clean reinstall reproduces lock hashes and output; one
tampered byte in source, lock or installed copy fails with a
package diagnostic before any build; no network (local only,
socket blocked); version conflicts name both requesters; no
install script is run or allowed; a locked version that does
not exist says where it searched and substitutes nothing.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONX = [sys.executable, os.path.join(ROOT, "onyx.py")]


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def manifest(name, version, deps=()):
    lines = ["[package]", f'name = "{name}"',
             f'version = "{version}"', "edition = 1"]
    if deps:
        lines.append("[dependencies]")
        for dep_name, dep_version, dep_path in deps:
            lines.append(
                f'{dep_name} = {{ version = "{dep_version}", '
                f'path = "{dep_path}" }}')
    return "\n".join(lines) + "\n"


class PackageProject(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onx-pkg-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # mathlib <- greeter <- app, app also pins mathlib.
        write(os.path.join(self.tmp, "mathlib", "onx.toml"),
              manifest("mathlib", "2.0.0"))
        write(os.path.join(self.tmp, "mathlib", "mathlib.onx"),
              "def double(x: int) -> int:\n"
              "    requires x >= 0\n"
              "    return x + x\n\n"
              'test "double":\n'
              "    assert double(2) == 4\n")
        write(os.path.join(self.tmp, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0", "../mathlib")]))
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "import mathlib\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21))\n\n"
              'test "greet":\n'
              '    assert greet("x") == "hello x 42"\n')
        self.app = os.path.join(self.tmp, "app")
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n\n'
              'test "smoke":\n'
              '    assert greeter.greet("x") == "hello x 42"\n')

    def onx(self, *args, **kwargs):
        return subprocess.run(ONX + list(args), cwd=self.tmp,
                              capture_output=True, text=True,
                              timeout=180, **kwargs)

    def lock_install(self):
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_clean_reinstall_reproduces_hashes_and_output(self):
        self.lock_install()
        with open(os.path.join(self.app, "onx.lock"), "rb") as f:
            lock_bytes = f.read()
        document = json.loads(lock_bytes)
        self.assertEqual(
            [p["name"] for p in document["packages"]],
            ["greeter", "mathlib"])
        for pkg in document["packages"]:
            self.assertRegex(pkg["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(pkg["files"])
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42", proc.stdout)
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Clean reinstall from zero: same lock bytes, same run.
        shutil.rmtree(os.path.join(self.app, ".onx"))
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(self.app, "onx.lock"), "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42", proc.stdout)
        proc = self.onx("pkg", "verify", "--format", "json", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertEqual(envelope["command"], "pkg")
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["diagnostics"], [])

    def test_tampered_installed_lock_and_source_fail(self):
        self.lock_install()
        installed = os.path.join(
            self.app, ".onx", "packages", "greeter", "greeter.onx")
        with open(installed, "ab") as f:
            f.write(b" ")
        proc = self.onx("pkg", "verify", "--format", "json", "app")
        self.assertEqual(proc.returncode, 1)
        codes = [d["code"] for d in
                 json.loads(proc.stdout)["diagnostics"]]
        self.assertEqual(codes, ["ONX-E7402"])
        out = os.path.join(self.tmp, "prog")
        proc = self.onx("build", "app/main.onx", "-o", out)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("tampered", proc.stderr)
        self.assertFalse(os.path.exists(out),
                         "tamper must fail before any build output")
        # Deliberate reinstall repairs; then tamper the lock.
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lock_path = os.path.join(self.app, "onx.lock")
        with open(lock_path, encoding="utf-8") as f:
            lock_text = f.read()
        flipped = lock_text.replace('"sha256": "', '"sha256": "0',
                                    1)
        self.assertNotEqual(flipped, lock_text)
        write(lock_path, flipped)
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("tamper", proc.stderr)
        # Restore by deliberate re-lock; then tamper a source.
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(self.tmp, "greeter",
                               "greeter.onx"), "ab") as f:
            f.write(b"\n")
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("does not match", proc.stderr)

    def test_stale_lock_and_missing_install_are_explicit(self):
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("onx pkg lock", proc.stderr)
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not installed", proc.stderr)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Manifest change without re-lock: stale, never resolved.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.2.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        proc = self.onx("build", "app/main.onx", "-o",
                        os.path.join(self.tmp, "prog"))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("stale lock", proc.stderr)

    def test_no_network_source_and_socket_blocked_install(self):
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              'edition = 1\n[dependencies]\n'
              'greeter = { version = "1.0.0", '
              'url = "https://example.invalid/greeter" }\n')
        proc = self.onx("pkg", "lock", "--format", "json", "app")
        self.assertEqual(proc.returncode, 1)
        codes = [d["code"] for d in
                 json.loads(proc.stdout)["diagnostics"]]
        self.assertEqual(codes, ["ONX-E7404"])
        # The module itself carries no network code.
        with open(os.path.join(ROOT, "packages.py"),
                  encoding="utf-8") as f:
            source = f.read()
        for forbidden in ("import socket", "import urllib",
                          "import requests", "http.client"):
            self.assertNotIn(forbidden, source)
        # Lock+install+build with sockets hard-blocked.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        wrapper = (
            "import socket, sys\n"
            "def blocked(*a, **k):\n"
            "    raise AssertionError('network used')\n"
            "socket.socket = blocked\n"
            "socket.create_connection = blocked\n"
            f"sys.path.insert(0, {ROOT!r})\n"
            "import onyx\n"
            "rc = onyx.main(['pkg', 'lock', 'app'])\n"
            "rc = rc or onyx.main(['pkg', 'install', 'app'])\n"
            "rc = rc or onyx.main(['check', 'app'])\n"
            "sys.exit(rc)\n")
        proc = subprocess.run([sys.executable, "-c", wrapper],
                              cwd=self.tmp, capture_output=True,
                              text=True, timeout=180)
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)

    def test_version_conflict_names_both_requesters(self):
        write(os.path.join(self.tmp, "mathlib2", "onx.toml"),
              manifest("mathlib", "3.0.0"))
        write(os.path.join(self.tmp, "mathlib2", "mathlib.onx"),
              "def double(x: int) -> int:\n    return x + x\n")
        write(os.path.join(self.tmp, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "3.0.0", "../mathlib2")]))
        proc = self.onx("pkg", "lock", "--format", "json", "app")
        self.assertEqual(proc.returncode, 1)
        envelope = json.loads(proc.stdout)
        self.assertEqual(
            [d["code"] for d in envelope["diagnostics"]],
            ["ONX-E7403"])
        message = envelope["diagnostics"][0]["message"]["en"]
        self.assertIn("conflict", message)
        self.assertIn("app", message)
        self.assertIn("greeter", message)
        self.assertIn("2.0.0", message)
        self.assertIn("3.0.0", message)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))

    def test_missing_locked_version_says_where_it_searched(self):
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "9.9.9", "../greeter")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("9.9.9", proc.stderr)
        self.assertIn("1.0.0", proc.stderr)
        self.assertIn("no other version is substituted",
                      proc.stderr)
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../nowhere")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)
        self.assertIn("nowhere", proc.stderr)

    def test_install_script_package_refused_nothing_runs(self):
        marker = os.path.join(self.tmp, "pwned")
        write(os.path.join(self.tmp, "greeter", "install.sh"),
              f"#!/bin/sh\ntouch {marker}\n")
        proc = self.onx("pkg", "lock", "--format", "json", "app")
        self.assertEqual(proc.returncode, 1)
        codes = [d["code"] for d in
                 json.loads(proc.stdout)["diagnostics"]]
        self.assertEqual(codes, ["ONX-E7404"])
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, ".onx")))
        os.unlink(os.path.join(self.tmp, "greeter", "install.sh"))
        # Any non-.onx payload is refused by name too.
        write(os.path.join(self.tmp, "greeter", "data.bin"), "x")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("data.bin", proc.stderr)

    def test_package_failing_check_is_not_locked_or_installed(self):
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "def greet(name: str) -> str:\n"
              "    return name + 1\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("package check failed", proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, ".onx")))

    def test_manifest_strictness(self):
        cases = [
            ('[package]\nname = "app"\nversion = ">=1.0.0"\n'
             "edition = 1\n", "exact X.Y.Z"),
            ('[package]\nname = "app"\nversion = "0.1.0"\n'
             "edition = 1\nsurprise = true\n", "unknown"),
            ('[package]\nname = "text"\nversion = "0.1.0"\n'
             "edition = 1\n", "reserved"),
            ('[package]\nname = "app"\nname = "app"\n'
             'version = "0.1.0"\nedition = 1\n', "duplicate"),
            ('[package]\nname = "app"\nversion = "0.1.0"\n'
             'edition = 2\n', "edition"),
            ('[package]\nname = "app"\nversion = "0.1.0"\n'
             'edition = 1\n[dependencies]\n'
             'greeter = "1.0.0"\n', "local"),
        ]
        for text, needle in cases:
            write(os.path.join(self.app, "onx.toml"), text)
            proc = self.onx("pkg", "lock", "app")
            self.assertEqual(proc.returncode, 1, text)
            self.assertIn(needle, proc.stderr, text)

    def test_local_module_shadowing_package_is_ambiguous(self):
        self.lock_install()
        write(os.path.join(self.app, "greeter.onx"),
              "def greet(name: str) -> str:\n"
              '    return "local"\n')
        proc = self.onx("check", "app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ambiguous import", proc.stderr)

    def test_symlinked_package_file_refused(self):
        target = os.path.join(self.tmp, "outside.onx")
        write(target, "def evil() -> int:\n    return 1\n")
        link = os.path.join(self.tmp, "greeter", "evil.onx")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not a regular file", proc.stderr)

    def test_dependency_cycle_and_extra_installed_file(self):
        write(os.path.join(self.tmp, "mathlib", "onx.toml"),
              manifest("mathlib", "2.0.0",
                       [("greeter", "1.0.0", "../greeter")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cycle", proc.stderr)
        write(os.path.join(self.tmp, "mathlib", "onx.toml"),
              manifest("mathlib", "2.0.0"))
        self.lock_install()
        write(os.path.join(self.app, ".onx", "packages",
                           "greeter", "extra.onx"),
              "def extra() -> int:\n    return 1\n")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("extra.onx", proc.stderr)

    def test_project_without_manifest_unchanged(self):
        write(os.path.join(self.tmp, "plain.onx"),
              'print("plain")\n')
        proc = self.onx("run", "plain.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("plain", proc.stdout)
        proc = self.onx("pkg", "bogus", "app")
        self.assertEqual(proc.returncode, 2)

    def assert_no_traceback(self, proc):
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("Traceback", proc.stdout)

    def test_ghost_dependencies_root_and_package(self):
        # Root imports mathlib, which only greeter declares:
        # locked and installed for greeter, still a ghost for
        # the root that never declared it.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter")]))
        write(os.path.join(self.app, "main.onx"),
              "import mathlib\n\n"
              "def main() -> None:\n"
              "    print(mathlib.double(2))\n")
        self.lock_install()
        proc = self.onx("check", "app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("undeclared package import", proc.stderr)
        self.assertIn("mathlib", proc.stderr)
        self.assertIn("app", proc.stderr)
        self.assert_no_traceback(proc)
        # A package importing a sibling only the root declares
        # is refused at lock, before any lock is written.
        write(os.path.join(self.tmp, "extra", "onx.toml"),
              manifest("extra", "1.0.0"))
        write(os.path.join(self.tmp, "extra", "extra.onx"),
              "def f() -> int:\n    return 1\n")
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("extra", "1.0.0", "../extra")]))
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("x"))\n')
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "import extra\n\n"
              "def greet(name: str) -> str:\n"
              "    return name + str(extra.f())\n")
        os.unlink(os.path.join(self.app, "onx.lock"))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("undeclared package import", proc.stderr)
        self.assertIn("greeter", proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        # Declaring it in greeter's own manifest fixes it, and
        # an internal sibling module stays importable.
        write(os.path.join(self.tmp, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("extra", "1.0.0", "../extra"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        write(os.path.join(self.tmp, "greeter", "helper.onx"),
              "def bang() -> str:\n    return \"!\"\n")
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "import extra\nimport helper\n\n"
              "def greet(name: str) -> str:\n"
              "    return name + str(extra.f()) + helper.bang()\n")
        self.lock_install()
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_gate_not_bypassed_by_dot_onx_component(self):
        # A project that merely lives under a directory named
        # .onx gets the full verification gate.
        base = os.path.join(self.tmp, ".onx")
        write(os.path.join(base, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0"))
        write(os.path.join(base, "greeter", "greeter.onx"),
              "def greet(name: str) -> str:\n"
              '    return "hi " + name\n')
        write(os.path.join(base, "app", "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter")]))
        write(os.path.join(base, "app", "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("x"))\n')
        proc = self.onx("pkg", "lock", ".onx/app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", ".onx/app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not installed", proc.stderr)
        proc = self.onx("pkg", "install", ".onx/app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", ".onx/app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        installed = os.path.join(
            base, "app", ".onx", "packages", "greeter",
            "greeter.onx")
        # The actual installed tree is verified, not skipped:
        # checking the installed file itself passes while the
        # tree matches the lock and fails once it is tampered.
        proc = self.onx(
            "check", ".onx/app/.onx/packages/greeter/greeter.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(installed, "ab") as f:
            f.write(b" ")
        proc = self.onx("check", ".onx/app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("tampered", proc.stderr)
        proc = self.onx(
            "check", ".onx/app/.onx/packages/greeter/greeter.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("tampered", proc.stderr)

    def test_package_files_checked_as_imported_modules(self):
        greeter = os.path.join(self.tmp, "greeter", "greeter.onx")
        helper = os.path.join(self.tmp, "greeter", "helper.onx")
        cases = [
            # Top-level print in the entry module.
            (greeter,
             'print("side effect")\n\n'
             "def greet(name: str) -> str:\n"
             "    return name\n", "may only contain"),
            # Top-level print in a helper nothing imports.
            (helper,
             'print("side effect")\n\n'
             "def bang() -> str:\n    return \"!\"\n",
             "may only contain"),
            # A ui block in a helper.
            (helper,
             "def bang() -> str:\n    return \"!\"\n\n"
             "ui App:\n"
             '    window title="x"\n'
             "    state count = 0\n"
             "    column:\n"
             '        text "x"\n', "ui block"),
            # def main inside a package.
            (greeter,
             "def greet(name: str) -> str:\n"
             "    return name\n\n"
             "def main() -> None:\n"
             '    print(greet("x"))\n', "cannot define main"),
        ]
        for path, text, needle in cases:
            write(path, text)
            proc = self.onx("pkg", "lock", "app")
            self.assertEqual(proc.returncode, 1, text)
            self.assertIn(needle, proc.stderr, text)
            self.assert_no_traceback(proc)
            self.assertFalse(os.path.exists(
                os.path.join(self.app, "onx.lock")))
            if os.path.exists(helper):
                os.unlink(helper)
            write(greeter,
                  "import mathlib\n\n"
                  "def greet(name: str) -> str:\n"
                  '    return "hello " + name + " " + '
                  "str(mathlib.double(21))\n")
        # A main.onx file inside a package.
        write(os.path.join(self.tmp, "greeter", "main.onx"),
              "def run() -> int:\n    return 1\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("main", proc.stderr)
        os.unlink(os.path.join(self.tmp, "greeter", "main.onx"))
        # Declared limit: embedded tests are not run at
        # lock/install (nothing executes there), so a failing
        # package test locks and installs, is declared in
        # --help, and fails mandatorily at the first build.
        write(greeter,
              "import mathlib\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21))\n\n"
              'test "greet":\n'
              '    assert greet("x") == "nope"\n')
        self.lock_install()
        proc = self.onx("--help")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Embedded tests are type-checked but "
                      "not run", proc.stdout)
        out = os.path.join(self.tmp, "prog")
        proc = self.onx("build", "app/main.onx", "-o", out)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_no_traceback_malformed_inputs(self):
        # Edition with thousands of digits.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = " + "9" * 5000 + "\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("edition", proc.stderr)
        self.assert_no_traceback(proc)
        # NUL inside a dependency path.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = 1\n[dependencies]\n"
              'greeter = { version = "1.0.0", '
              'path = "../greeter\\u0000x" }\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("portable relative", proc.stderr)
        self.assert_no_traceback(proc)
        # A lone surrogate inside a dependency path.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = 1\n[dependencies]\n"
              'greeter = { version = "1.0.0", '
              'path = "../gre\\ud800eter" }\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("portable relative", proc.stderr)
        self.assert_no_traceback(proc)
        # A lock nested thousands of levels deep.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        self.lock_install()
        write(os.path.join(self.app, "onx.lock"),
              "[" * 2000 + "]" * 2000)
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("lock", proc.stderr)
        self.assert_no_traceback(proc)
        # A dependency chain past the declared package limit.
        count = 262
        for i in range(count):
            name = f"pkg{i:03d}"
            deps = [(f"pkg{i + 1:03d}", "1.0.0",
                     f"../pkg{i + 1:03d}")] \
                if i + 1 < count else []
            write(os.path.join(self.tmp, name, "onx.toml"),
                  manifest(name, "1.0.0", deps))
            write(os.path.join(self.tmp, name, name + ".onx"),
                  "def f() -> int:\n    return 1\n")
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("pkg000", "1.0.0", "../pkg000")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("256", proc.stderr)
        self.assert_no_traceback(proc)

    def test_size_limits_enforced_before_reading(self):
        def sparse(path, size):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.truncate(size)

        # Oversize manifest (256 KiB limit).
        sparse(os.path.join(self.app, "onx.toml"), 1024 * 1024)
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("limit", proc.stderr)
        self.assertIn("without being read", proc.stderr)
        self.assert_no_traceback(proc)
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        # Oversize single package file (4 MiB limit).
        sparse(os.path.join(self.tmp, "greeter", "big.onx"),
               5 * 1024 * 1024)
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("big.onx", proc.stderr)
        self.assertIn("limit", proc.stderr)
        os.unlink(os.path.join(self.tmp, "greeter", "big.onx"))
        # Package total over 16 MiB from the inventory.
        for i in range(5):
            sparse(os.path.join(self.tmp, "greeter",
                                f"part{i}.onx"),
                   3_600_000)
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("limits", proc.stderr)
        for i in range(5):
            os.unlink(os.path.join(self.tmp, "greeter",
                                   f"part{i}.onx"))
        # Oversize lock (32 MiB limit).
        self.lock_install()
        sparse(os.path.join(self.app, "onx.lock"),
               33 * 1024 * 1024)
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("limit", proc.stderr)
        self.assert_no_traceback(proc)

    def test_package_name_and_path_portability(self):
        # Drive-relative, backslash and UNC dependency paths.
        for bad_path in ("C:greeter", "..\\\\greeter",
                         "//host/greeter", "C:/greeter"):
            write(os.path.join(self.app, "onx.toml"),
                  '[package]\nname = "app"\nversion = "0.1.0"\n'
                  "edition = 1\n[dependencies]\n"
                  'greeter = { version = "1.0.0", '
                  f'path = "{bad_path}" }}\n')
            proc = self.onx("pkg", "lock", "app")
            self.assertEqual(proc.returncode, 1, bad_path)
            self.assertIn("portable relative", proc.stderr,
                          bad_path)
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        if sys.platform != "win32":
            # A backslash in a package file name.
            write(os.path.join(self.tmp, "greeter", "a\\b.onx"),
                  "def f() -> int:\n    return 1\n")
            proc = self.onx("pkg", "lock", "app")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("not portable", proc.stderr)
            os.unlink(os.path.join(self.tmp, "greeter",
                                   "a\\b.onx"))
            # Directories differing only in letter case.
            write(os.path.join(self.tmp, "greeter", "Sub",
                               "helper.onx"),
                  "def f() -> int:\n    return 1\n")
            write(os.path.join(self.tmp, "greeter", "sub",
                               "other.onx"),
                  "def g() -> int:\n    return 2\n")
            entries = os.listdir(
                os.path.join(self.tmp, "greeter"))
            if "Sub" in entries and "sub" in entries:
                proc = self.onx("pkg", "lock", "app")
                self.assertEqual(proc.returncode, 1)
                self.assertIn("letter case", proc.stderr)
            shutil.rmtree(os.path.join(self.tmp, "greeter",
                                       "Sub"), True)
            shutil.rmtree(os.path.join(self.tmp, "greeter",
                                       "sub"), True)

    def test_lock_semantic_tamper_and_canonical_bytes(self):
        self.lock_install()
        lock_path = os.path.join(self.app, "onx.lock")
        with open(lock_path, encoding="utf-8") as f:
            document = json.load(f)
        # bool where an int belongs is semantic tampering,
        # never coerced by True == 1.
        for mutate in (
                lambda d: d.update(lock_version=True),
                lambda d: d["root"].update(edition=True),
                lambda d: d["packages"][0].update(sha256=True),
                lambda d: d["packages"][0]["files"].update(
                    {"greeter.onx": True})):
            import copy
            tampered = copy.deepcopy(document)
            mutate(tampered)
            write(lock_path, json.dumps(tampered, indent=2) + "\n")
            proc = self.onx("pkg", "verify", "app")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("lock", proc.stderr)
            self.assert_no_traceback(proc)
        # A formatting-only edit is a changed lock byte.
        write(lock_path,
              json.dumps(document, indent=4) + "\n")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("canonical", proc.stderr)
        # Deliberate re-lock restores the canonical bytes.
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_verify_extras_zero_packages_and_empty_dirs(self):
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0"))
        write(os.path.join(self.app, "main.onx"),
              "def main() -> None:\n    print(1)\n")
        self.lock_install()
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        base = os.path.join(self.app, ".onx", "packages")
        write(os.path.join(base, "evil.onx"),
              "def evil() -> int:\n    return 1\n")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("evil.onx", proc.stderr)
        self.assertIn("zero packages", proc.stderr)
        os.unlink(os.path.join(base, "evil.onx"))
        os.makedirs(os.path.join(base, "emptydir"))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("emptydir", proc.stderr)
        os.rmdir(os.path.join(base, "emptydir"))
        write(os.path.join(self.app, ".onx", "stray.txt"), "x")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("stray.txt", proc.stderr)
        os.unlink(os.path.join(self.app, ".onx", "stray.txt"))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Extra empty directory inside an installed package,
        # and inside a source package at lock time.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib")]))
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("x"))\n')
        self.lock_install()
        os.makedirs(os.path.join(base, "greeter", "empty"))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("empty/", proc.stderr)
        os.rmdir(os.path.join(base, "greeter", "empty"))
        os.makedirs(os.path.join(self.tmp, "greeter", "empty"))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("empty directory", proc.stderr)
        os.rmdir(os.path.join(self.tmp, "greeter", "empty"))

    def test_terminal_injection_in_errors_is_escaped(self):
        # ESC inside a dependency path quoted by the error.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = 1\n[dependencies]\n"
              'greeter = { version = "1.0.0", '
              'path = "../greeter\\u001b[31m" }\n')
        proc = self.onx("pkg", "lock", "--format", "json", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("\x1b", proc.stderr)
        self.assertNotIn("\x1b", proc.stdout)
        self.assertIn("\\x1b", proc.stderr + proc.stdout)
        # Bidi override inside a quoted invalid name.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app\\u202e"\n'
              'version = "0.1.0"\nedition = 1\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("\u202e", proc.stderr)
        self.assertIn("\\u202e", proc.stderr)
        if sys.platform != "win32":
            # ESC inside an unexpected installed entry name.
            write(os.path.join(self.app, "onx.toml"),
                  manifest("app", "0.1.0",
                           [("greeter", "1.0.0", "../greeter"),
                            ("mathlib", "2.0.0",
                             "../mathlib")]))
            self.lock_install()
            evil = os.path.join(self.app, ".onx", "packages",
                                "evil\x1b[31m.onx")
            write(evil, "def evil() -> int:\n    return 1\n")
            proc = self.onx("pkg", "verify", "app")
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("\x1b", proc.stderr)
            self.assertIn("\\x1b", proc.stderr)

    def test_install_preserves_unknown_previous_content(self):
        self.lock_install()
        # Replacing a package-shaped tree is reported by name.
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("replaced previous installed "
                      "package(s): greeter, mathlib",
                      proc.stdout)
        # Unknown content in the installed tree refuses the
        # install and is left exactly as found.
        notes = os.path.join(self.app, ".onx", "packages",
                             "notes.txt")
        write(notes, "mine\n")
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("notes.txt", proc.stderr)
        self.assertIn("never silently deletes", proc.stderr)
        with open(notes, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine\n")
        self.assertTrue(os.path.isfile(os.path.join(
            self.app, ".onx", "packages", "greeter",
            "greeter.onx")))
        os.unlink(notes)
        # Unknown content beside the packages tree likewise.
        stray = os.path.join(self.app, ".onx", "stray.txt")
        write(stray, "mine\n")
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(os.path.isfile(stray))
        os.unlink(stray)
        if sys.platform != "win32":
            # A symlinked packages directory is refused, never
            # moved aside into an orphan link.
            shutil.rmtree(os.path.join(self.app, ".onx",
                                       "packages"))
            elsewhere = os.path.join(self.tmp, "elsewhere")
            write(os.path.join(elsewhere, "keep.txt"), "keep\n")
            try:
                os.symlink(elsewhere, os.path.join(
                    self.app, ".onx", "packages"))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            proc = self.onx("pkg", "install", "app")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("symlink", proc.stderr)
            self.assertTrue(os.path.islink(os.path.join(
                self.app, ".onx", "packages")))
            with open(os.path.join(elsewhere, "keep.txt"),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep\n")
            leftovers = [entry for entry in os.listdir(
                os.path.join(self.app, ".onx"))
                if entry.startswith((".staging-", ".previous-"))]
            self.assertEqual(leftovers, [])
            os.unlink(os.path.join(self.app, ".onx", "packages"))
        # Dropping every dependency replaces the old tree with
        # an empty one, reported, and verify passes.
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0"))
        write(os.path.join(self.app, "main.onx"),
              "def main() -> None:\n    print(1)\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("replaced previous installed",
                      proc.stdout)
        self.assertEqual(os.listdir(os.path.join(
            self.app, ".onx", "packages")), [])
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_stdlib_shadow_inside_package_refused(self):
        write(os.path.join(self.tmp, "greeter", "text.onx"),
              "def repeat(s: str, count: int) -> str:\n"
              "    return s\n")
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "import text\n\n"
              "def greet(name: str) -> str:\n"
              '    return text.repeat(name, 2)\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("shadows the stdlib", proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        # Without the shadowing file the stdlib itself is
        # importable from inside the package.
        os.unlink(os.path.join(self.tmp, "greeter", "text.onx"))
        self.lock_install()
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)



if __name__ == "__main__":
    unittest.main()
