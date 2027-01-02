#!/usr/bin/env python3
"""Milestone 5 slice 5.4 (owner-approved 2027-01-02): local locked packages.

Run: python3 tests/test_packages.py

Acceptance (MILESTONE5-DESIGN.md section 2, slice 5.4):
clean reinstall reproduces lock hashes and output; one
tampered byte in source, lock or installed copy fails with a
package diagnostic before any build; no network (local only,
socket blocked); version conflicts name both requesters; no
install script is run or allowed; a locked version that does
not exist says where it searched and substitutes nothing.
"""
import ast
import gc
import json
import contextlib
import faulthandler
import copy
import io
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unicodedata
import unittest
import weakref
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONX = [sys.executable, os.path.join(ROOT, "onyx.py")]
sys.path.insert(0, ROOT)
import packages
import onyx
import lsp as lsp_module


def _cmd_lock(root, display_root=None, check_fn=None,
              **kwargs):
    # Most cases here judge lock/install mechanics, not
    # the language check, and call without a checker.
    # Since the API refuses that omission (see
    # test_lock_install_require_check_fn_or_flag), the
    # skip is declared here, once, instead of at every
    # call site; a case passing check_fn is checked
    # exactly as before.
    if check_fn is None:
        kwargs.setdefault("allow_unchecked", True)
    return packages.cmd_lock(root, display_root, check_fn,
                             **kwargs)


def _cmd_install(root, display_root=None, check_fn=None,
                 **kwargs):
    if check_fn is None:
        kwargs.setdefault("allow_unchecked", True)
    return packages.cmd_install(root, display_root,
                                check_fn, **kwargs)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def plain_link_target(target):
    # Independent spelling of the Windows rule the
    # production code must apply: os.readlink there
    # returns an absolute target with the extended
    # prefix (\\?\C:\... / \\?\UNC\server\share\...)
    # even for a link planted with the plain spelling,
    # so a raw readlink comparison against the planted
    # target fails on the prefix alone (CI run 146).
    # Canonicalizing here keeps the assertion exact --
    # the same target, plain spelling -- never weaker.
    if isinstance(target, str) and \
            target.startswith("\\\\?\\"):
        rest = target[4:]
        if rest[:4].casefold() == "unc\\" and len(rest) > 4:
            return "\\\\" + rest[4:]
        if len(rest) >= 3 and rest[1] == ":" and \
                rest[2] == "\\":
            return rest
    return target


def readlink_plain(path):
    return plain_link_target(os.readlink(path))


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
        # A lone surrogate inside a dependency path:
        # refused at the string itself, since a surrogate
        # \u escape is not a TOML string spelling at all.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = 1\n[dependencies]\n"
              'greeter = { version = "1.0.0", '
              'path = "../gre\\ud800eter" }\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("string escape TOML does not allow",
                      proc.stderr)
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

    # --- review 5.4 breaks: races, totals, enumeration,
    # --- lock semantics, orphans, hostile names, permission

    def direct_lock_install(self):
        _cmd_lock(self.app, self.app)
        _cmd_install(self.app, self.app)

    def installed_greeter(self):
        with open(os.path.join(
                self.app, ".onx", "packages", "greeter",
                "greeter.onx"), encoding="utf-8") as f:
            return f.read()

    def staging_leftovers(self):
        onx_dir = os.path.join(self.app, ".onx")
        if not os.path.isdir(onx_dir):
            return []
        return [entry for entry in os.listdir(onx_dir)
                if entry.startswith((".staging-", ".previous-"))]

    def test_install_race_reverified_after_check(self):
        self.direct_lock_install()
        before = self.installed_greeter()
        # A staged file changed during check_fn is caught by
        # re-fingerprinting staging before replacement.
        def mutate_staging(path, context, name):
            if os.path.basename(path) == "greeter.onx":
                with open(path, "a", encoding="utf-8") as f:
                    f.write("\n# evil\n")
            return None
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=mutate_staging)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        # Unknown content added to the previous tree during
        # check_fn is re-inventoried, refused by name and
        # preserved, never silently deleted by the swap.
        notes = os.path.join(self.app, ".onx", "packages",
                             "notes.txt")
        def add_unknown(path, context, name):
            write(notes, "mine\n")
            return None
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=add_unknown)
        self.assertIn("notes.txt", str(caught.exception))
        self.assertIn("never silently deletes",
                      str(caught.exception))
        with open(notes, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine\n")
        self.assertEqual(self.installed_greeter(), before)
        os.unlink(notes)
        # A package-shaped change to the previous tree
        # during check_fn is caught by fingerprint.
        extra = os.path.join(self.app, ".onx", "packages",
                             "greeter", "extra.onx")
        def add_package_shaped(path, context, name):
            write(extra, "def extra() -> int:\n    return 1\n")
            return None
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=add_package_shaped)
        self.assertIn("previous installed tree changed",
                      str(caught.exception))
        self.assertTrue(os.path.isfile(extra))
        os.unlink(extra)
        # A source changed during check_fn is caught by
        # re-verifying the lock and its sources.
        source = os.path.join(self.tmp, "greeter",
                              "greeter.onx")
        with open(source, encoding="utf-8") as f:
            original_source = f.read()
        def mutate_source(path, context, name):
            write(source, original_source.replace(
                '"hello "', '"changed "'))
            return None
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=mutate_source)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        write(source, original_source)
        # The lock itself changed during check_fn likewise.
        lock_path = os.path.join(self.app, "onx.lock")
        def mutate_lock(path, context, name):
            with open(lock_path, "ab") as f:
                f.write(b"\n")
            return None
        with self.assertRaises(packages.PackageError):
            _cmd_install(
                self.app, self.app, check_fn=mutate_lock)
        self.assertEqual(self.installed_greeter(), before)
        _cmd_lock(self.app, self.app)
        _cmd_install(self.app, self.app)
        self.assertEqual(self.staging_leftovers(), [])

    def test_lock_race_source_reverified_after_check(self):
        source = os.path.join(self.tmp, "greeter",
                              "greeter.onx")
        with open(source, encoding="utf-8") as f:
            original_source = f.read()
        def mutate_source(path, context, name):
            write(source, original_source.replace(
                '"hello "', '"changed "'))
            return None
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_lock(
                self.app, self.app, check_fn=mutate_source)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        write(source, original_source)

    def test_total_limits_across_all_packages(self):
        # The declared totals themselves.
        self.assertEqual(packages.MAX_TOTAL_PACKAGE_FILES,
                         10000)
        self.assertEqual(packages.MAX_TOTAL_PACKAGE_BYTES,
                         64 * 1024 * 1024)
        self.assertIn("10000 files and 64 MiB total",
                      packages.__doc__)
        # Total bytes: refused from the inventory, before
        # the bytes crossing the total are read or retained.
        with mock.patch.object(
                packages, "MAX_TOTAL_PACKAGE_BYTES", 10):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("total", str(caught.exception))
        self.assertIn("across all packages",
                      str(caught.exception))
        # Total files across packages (greeter + mathlib
        # hold four files together, each package alone is
        # far under its own limit).
        with mock.patch.object(
                packages, "MAX_TOTAL_PACKAGE_FILES", 3):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("across all packages",
                      str(caught.exception))
        # The lock validation binds the same total.
        document = {
            "lock_version": 1,
            "root": {"name": "app", "version": "0.1.0",
                     "edition": 1,
                     "manifest_sha256": "0" * 64},
            "packages": [{
                "name": "greeter", "version": "1.0.0",
                "source": "../greeter", "sha256": "0" * 64,
                "files": {"onx.toml": "0" * 64,
                          "greeter.onx": "1" * 64,
                          "helper.onx": "2" * 64,
                          "other.onx": "3" * 64}}]}
        document["packages"][0]["sha256"] = \
            packages._package_digest(
                document["packages"][0]["files"])
        with mock.patch.object(
                packages, "MAX_TOTAL_PACKAGE_FILES", 3):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._validate_lock(document, "onx.lock")
        self.assertIn("total limit", str(caught.exception))

    def test_enumeration_limits_before_full_sort(self):
        self.assertEqual(packages.MAX_DIRECTORY_ENTRIES, 10000)
        self.assertEqual(packages.MAX_TREE_ENTRIES, 32768)
        # One directory over the entry limit refuses while
        # scanning, before sorting or reading it whole.
        for stem in ("helper_a", "helper_b", "helper_c"):
            write(os.path.join(self.tmp, "greeter",
                               stem + ".onx"),
                  "def f() -> int:\n    return 1\n")
        with mock.patch.object(
                packages, "MAX_DIRECTORY_ENTRIES", 4):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("entries in one directory",
                      str(caught.exception))
        self.assertIn("before sorting",
                      str(caught.exception))
        for stem in ("helper_a", "helper_b", "helper_c"):
            os.unlink(os.path.join(self.tmp, "greeter",
                                   stem + ".onx"))
        # The whole-tree walk limit binds the installed
        # tree verification the same way.
        self.direct_lock_install()
        _manifest, pkgs = packages.verify_lock(
            self.app, self.app)
        with mock.patch.object(
                packages, "MAX_TREE_ENTRIES", 1):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._installed_files(self.app, pkgs)
        self.assertIn("enumeration", str(caught.exception))

    def test_lock_semantic_validation_components(self):
        def document():
            files = {"onx.toml": "0" * 64,
                     "greeter.onx": "1" * 64}
            return {
                "lock_version": 1,
                "root": {"name": "app", "version": "0.1.0",
                         "edition": 1,
                         "manifest_sha256": "0" * 64},
                "packages": [{
                    "name": "greeter", "version": "1.0.0",
                    "source": "../greeter",
                    "sha256": packages._package_digest(files),
                    "files": dict(files)}]}

        def add_file(doc, rel):
            doc["packages"][0]["files"][rel] = "2" * 64
            try:
                doc["packages"][0]["sha256"] = \
                    packages._package_digest(
                        doc["packages"][0]["files"])
            except UnicodeEncodeError:
                # A surrogate component cannot even be
                # digested; validation must refuse it before
                # any digest comparison.
                doc["packages"][0]["sha256"] = "0" * 64

        cases = []
        doc = document()
        doc["packages"][0]["name"] = "app"
        doc["packages"][0]["files"] = {
            "onx.toml": "0" * 64, "app.onx": "1" * 64}
        doc["packages"][0]["sha256"] = \
            packages._package_digest(doc["packages"][0]["files"])
        cases.append(("package name equals root", doc))
        for source in (".onx/packages/greeter",
                       "../app/.onx/packages/greeter",
                       "../.onx/greeter", "../CON/greeter",
                       "../sub./greeter", "../greeter/",
                       "../gree\u202eter", ".", "./greeter"):
            doc = document()
            doc["packages"][0]["source"] = source
            cases.append((f"source {source!r}", doc))
        for rel in ("CON/helper.onx", "sub./helper.onx",
                    "con.onx", "sub\u202e/helper.onx",
                    "sub\ud800/helper.onx", "aux.txt.onx"):
            doc = document()
            add_file(doc, rel)
            cases.append((f"file {rel!r}", doc))
        # Directory case collision: the full entries differ
        # by more than case, their directories do not.
        doc = document()
        add_file(doc, "Sub/helper.onx")
        add_file(doc, "sub/other.onx")
        cases.append(("directory case collision", doc))
        # One path named as both a file and a directory.
        doc = document()
        add_file(doc, "helper.onx")
        add_file(doc, "helper.onx/other.onx")
        cases.append(("file and directory same name", doc))
        doc = document()
        add_file(doc, "helper.onx")
        add_file(doc, "Helper.onx/other.onx")
        cases.append(("file/dir case collision", doc))
        # onx.toml/ beside the mandatory root onx.toml.
        doc = document()
        add_file(doc, "onx.toml/helper.onx")
        cases.append(("onx.toml as directory", doc))
        # Directory normalization collision (composed vs
        # decomposed cafe-acute).
        doc = document()
        add_file(doc, "caf\u00e9/helper.onx")
        add_file(doc, "cafe\u0301/other.onx")
        cases.append(("directory NFC collision", doc))
        for label, doc in cases:
            with self.assertRaises(
                    packages.PackageError, msg=label):
                packages._validate_lock(doc, "onx.lock")
        # The unmutated document is accepted, and so is a
        # nested tree whose directories truly differ.
        packages._validate_lock(document(), "onx.lock")
        doc = document()
        add_file(doc, "Sub/helper.onx")
        add_file(doc, "sub2/other.onx")
        packages._validate_lock(doc, "onx.lock")

    def test_hostile_names_no_traceback_in_check(self):
        self.lock_install()
        # A surrogate directory component in a lock file
        # entry is a diagnostic in check, never a traceback.
        lock_path = os.path.join(self.app, "onx.lock")
        with open(lock_path, encoding="utf-8") as f:
            document = json.load(f)
        document["packages"][0]["files"][
            "sub\\ud800/helper.onx"] = "0" * 64
        raw = json.dumps(document, indent=2).replace(
            "sub\\\\ud800", "sub\\ud800")
        write(lock_path, raw + "\n")
        proc = self.onx("check", "app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not a valid lock file", proc.stderr)
        self.assert_no_traceback(proc)
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if sys.platform != "win32":
            # A non-UTF-8 directory name inside a source
            # package likewise.
            bad = os.path.join(os.fsencode(self.tmp),
                               b"greeter", b"bad\xff")
            os.makedirs(bad)
            with open(os.path.join(bad, b"helper.onx"),
                      "wb") as f:
                f.write(b"def f() -> int:\n    return 1\n")
            proc = self.onx("check", "app/main.onx")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("not portable", proc.stderr)
            self.assert_no_traceback(proc)
            shutil.rmtree(os.fsdecode(bad))
        # A bidi override in a dependency path is refused
        # as non-portable, quoted escaped.
        write(os.path.join(self.app, "onx.toml"),
              '[package]\nname = "app"\nversion = "0.1.0"\n'
              "edition = 1\n[dependencies]\n"
              'greeter = { version = "1.0.0", '
              'path = "../gree\\u202eter" }\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("portable relative", proc.stderr)
        self.assertNotIn("\u202e", proc.stderr)
        self.assert_no_traceback(proc)

    def test_staging_orphan_named_on_double_failure(self):
        self.direct_lock_install()
        real_rmtree = shutil.rmtree
        real_remove = packages._remove_bare_tree
        def staging_remove_fails(tree, entries,
                                 exact_files=False, **kwargs):
            if ".staging-" in str(tree):
                return False
            return real_remove(tree, entries, exact_files,
                               **kwargs)
        # Double failure: the check fails and staging
        # cannot be removed; the orphan is named and the
        # original failure is preserved.
        def boom(path, context, name):
            raise RuntimeError("check exploded")
        with mock.patch.object(packages, "_remove_bare_tree",
                               staging_remove_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app, check_fn=boom)
        leftovers = self.staging_leftovers()
        self.assertEqual(len(leftovers), 1)
        self.assertIn(leftovers[0], str(caught.exception))
        self.assertIn("check exploded", str(caught.exception))
        real_rmtree(os.path.join(self.app, ".onx",
                                 leftovers[0]))
        # Success with an unremovable staging tree is named
        # too, and the install itself stands.
        with mock.patch.object(packages, "_remove_bare_tree",
                               staging_remove_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        leftovers = self.staging_leftovers()
        self.assertEqual(len(leftovers), 1)
        self.assertIn(leftovers[0], str(caught.exception))
        self.assertIn("packages are installed",
                      str(caught.exception))
        real_rmtree(os.path.join(self.app, ".onx",
                                 leftovers[0]))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_permission_errors_are_diagnostics(self):
        # A permission error reading the manifest is named
        # as itself, never misreported as missing and never
        # a bare traceback (simulated: the suite may run as
        # root, where chmod does not block reads).
        with mock.patch(
                "os.lstat",
                side_effect=PermissionError(
                    13, "Permission denied")):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.load_manifest(self.app, self.app)
        self.assertIn("cannot read", str(caught.exception))
        self.assertIn("Permission denied",
                      str(caught.exception))
        # An unreadable package directory during the walk
        # is a diagnostic, not os.walk's silent skip.
        with mock.patch(
                "os.scandir",
                side_effect=PermissionError(
                    13, "Permission denied")):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.package_files(
                    os.path.join(self.tmp, "greeter"),
                    "greeter")
        self.assertIn("cannot read", str(caught.exception))
        self.assertIn("Permission denied",
                      str(caught.exception))
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            # End to end in check where permissions bind.
            self.lock_install()
            pkg_dir = os.path.join(
                self.app, ".onx", "packages", "greeter")
            os.chmod(pkg_dir, 0)
            try:
                proc = self.onx("check", "app/main.onx")
            finally:
                os.chmod(pkg_dir, 0o755)
            self.assertEqual(proc.returncode, 1)
            self.assert_no_traceback(proc)




    # --- re-review 5.4 breaks: hostile-lock diagnostic,
    # --- fingerprint identity, symlink race, double
    # --- retention, Windows chars/length, Cf characters

    def sample_lock_document(self, files=None):
        files = files or {"onx.toml": "0" * 64,
                          "greeter.onx": "1" * 64}
        return {
            "lock_version": 1,
            "root": {"name": "app", "version": "0.1.0",
                     "edition": 1,
                     "manifest_sha256": "0" * 64},
            "packages": [{
                "name": "greeter", "version": "1.0.0",
                "source": "../greeter",
                "sha256": packages._package_digest(files),
                "files": dict(files)}]}

    def test_hostile_lock_huge_slots_diagnostic_bounded(self):
        huge = "a" * 2_000_000
        # Truncation happens before escaping: escaping a
        # huge slot allocates a bounded slice, not a
        # slot-sized list cut down afterwards.
        tracemalloc.start()
        try:
            escaped = packages.escape_controls(huge)
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLessEqual(len(escaped), 4014)
        self.assertTrue(escaped.endswith("...[truncated]"))
        self.assertLess(peak, 500_000)
        self.assertEqual(packages._short_repr([0] * 100000),
                         "<list>")
        self.assertIn("bits",
                      packages._short_repr(10 ** 5000))
        # A huge package name / file entry / lock_version
        # in the lock is refused with a bounded diagnostic,
        # never repr'd whole into both languages.
        mutations = [
            lambda d: d["packages"][0].update(name=huge),
            lambda d: d["packages"][0]["files"].update(
                {huge + ".onx": "2" * 64}),
            lambda d: d.update(lock_version=[0] * 100000),
            lambda d: d["packages"][0].update(source=huge),
        ]
        for mutate in mutations:
            document = self.sample_lock_document()
            mutate(document)
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._validate_lock(document, "onx.lock")
            self.assertLess(
                len(caught.exception.message_en), 5000)
            self.assertLess(
                len(caught.exception.message_ar), 5000)
            self.assertNotIn("a" * 1000,
                             caught.exception.message_en)
        # End to end through read_lock, duplicate huge key
        # included.
        document = self.sample_lock_document()
        document["packages"][0]["name"] = huge
        write(os.path.join(self.app, "onx.lock"),
              json.dumps(document) + "\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.read_lock(self.app, self.app)
        self.assertLess(len(caught.exception.message_en),
                        5000)
        self.assertIn("truncated",
                      caught.exception.message_en)
        write(os.path.join(self.app, "onx.lock"),
              '{"' + huge + '": 1, "' + huge + '": 2}')
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.read_lock(self.app, self.app)
        self.assertLess(len(caught.exception.message_en),
                        5000)
        self.assertIn("duplicate key",
                      caught.exception.message_en)
        self.assertIn("truncated",
                      caught.exception.message_en)

    def test_previous_tree_fingerprint_inode_ctime(self):
        self.direct_lock_install()
        onx_dir = os.path.join(self.app, ".onx")
        installed = os.path.join(
            onx_dir, "packages", "greeter", "greeter.onx")

        def replace_same_size_and_mtime(path):
            before = os.stat(path)
            with open(path, "rb") as f:
                data = f.read()
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            # The replacement coexists with the original
            # until the rename, so its inode differs; its
            # mtime is then restored exactly.  Only inode /
            # ctime can tell the trees apart.
            os.replace(tmp, path)
            os.utime(path, ns=(before.st_atime_ns,
                               before.st_mtime_ns))

        names, before = packages._previous_tree_state(onx_dir)
        replace_same_size_and_mtime(installed)
        names_after, after = \
            packages._previous_tree_state(onx_dir)
        self.assertEqual(names, names_after)
        self.assertNotEqual(before, after)
        # A normal reinstall still succeeds: renaming the
        # previous tree aside does not change the inode or
        # ctime of anything inside it.
        _cmd_install(self.app, self.app)
        self.assertEqual(self.staging_leftovers(), [])
        # The same replacement during check_fn aborts the
        # install instead of being silently deleted.
        before_content = self.installed_greeter()
        swapped = []

        def swap_previous(path, context, name):
            if not swapped:
                swapped.append(True)
                replace_same_size_and_mtime(installed)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=swap_previous)
        self.assertIn("previous installed tree changed",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(),
                         before_content)
        self.assertEqual(self.staging_leftovers(), [])

    def test_package_files_intermediate_symlink_race(self):
        if sys.platform == "win32":
            self.skipTest("symlink race needs POSIX links")
        greeter = os.path.join(self.tmp, "greeter")
        outside = os.path.join(self.tmp, "outside")
        write(os.path.join(greeter, "sub", "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        write(os.path.join(outside, "helper.onx"),
              "def helper() -> int:\n    return 666\n")
        files = packages.package_files(greeter, "greeter")
        self.assertIn(b"return 1", files["sub/helper.onx"])
        real_walk = packages._walk_bounded

        def swap_directory(*args, **kwargs):
            yield from real_walk(*args, **kwargs)
            shutil.rmtree(os.path.join(greeter, "sub"))
            os.symlink(outside, os.path.join(greeter, "sub"))

        # The intermediate directory becomes a symlink to
        # outside between inventory and read: refused,
        # never followed to the outside bytes.
        with mock.patch.object(packages, "_walk_bounded",
                               swap_directory):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.package_files(greeter, "greeter")
        self.assertIn("changed while reading",
                      str(caught.exception))
        self.assertIn("outside the package",
                      str(caught.exception))
        os.unlink(os.path.join(greeter, "sub"))
        write(os.path.join(greeter, "sub", "helper.onx"),
              "def helper() -> int:\n    return 1\n")

        def swap_file(*args, **kwargs):
            yield from real_walk(*args, **kwargs)
            os.unlink(os.path.join(greeter, "sub",
                                   "helper.onx"))
            os.symlink(
                os.path.join(outside, "helper.onx"),
                os.path.join(greeter, "sub", "helper.onx"))

        with mock.patch.object(packages, "_walk_bounded",
                               swap_file):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.package_files(greeter, "greeter")
        self.assertIn("changed while reading",
                      str(caught.exception))
        os.unlink(os.path.join(greeter, "sub", "helper.onx"))
        write(os.path.join(greeter, "sub", "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        files = packages.package_files(greeter, "greeter")
        self.assertIn(b"return 1", files["sub/helper.onx"])

    def test_first_copy_freed_before_reresolve(self):
        class TrackedDict(dict):
            # dict/list take no weakrefs; a subclass does,
            # so the test can prove the first copy died.
            pass

        def fake_package():
            files = TrackedDict({
                "onx.toml": manifest(
                    "greeter", "1.0.0").encode(),
                "greeter.onx":
                    b"def greet() -> int:\n"
                    b"    return 1\n"})
            hashes = {rel: packages._sha256(raw)
                      for rel, raw in files.items()}
            return TrackedDict({
                "name": "greeter", "version": "1.0.0",
                "source": "../greeter",
                "root": os.path.join(self.tmp, "greeter"),
                "manifest": {
                    "name": "greeter", "version": "1.0.0",
                    "edition": 1, "dependencies": []},
                "files": files, "file_hashes": hashes,
                "digest": packages._package_digest(hashes)})

        root_manifest = {
            "name": "app", "version": "0.1.0", "edition": 1,
            "dependencies": [{
                "name": "greeter", "version": "1.0.0",
                "path": "../greeter"}]}

        # cmd_lock: the second resolve must not find the
        # first copy (package dict or retained file
        # bytes) alive.
        refs = []
        freed_at_reresolve = []

        with open(os.path.join(self.app, "onx.toml"),
                  "rb") as f:
            manifest_raw = f.read()
        lock_raw = packages._lock_bytes(
            packages.lock_document(
                root_manifest, manifest_raw,
                [fake_package()]))

        def fake_resolve(root, display_root=None):
            if refs:
                gc.collect()
                freed_at_reresolve.append(
                    refs[0]() is None and refs[1]() is None)
            pkgs = [fake_package()]
            if not refs:
                refs.extend([weakref.ref(pkgs[0]),
                             weakref.ref(pkgs[0]["files"])])
            return root_manifest, manifest_raw, pkgs

        with mock.patch.object(packages, "resolve",
                               fake_resolve):
            _cmd_lock(
                self.app, self.app,
                check_fn=lambda path, context, name: None)
        self.assertEqual(freed_at_reresolve, [True])

        # cmd_install: the re-verification likewise.
        refs.clear()
        freed_at_reresolve.clear()

        def fake_verify(root, display_root=None):
            if refs:
                gc.collect()
                freed_at_reresolve.append(
                    refs[0]() is None and refs[1]() is None)
            pkgs = [fake_package()]
            if not refs:
                refs.extend([weakref.ref(pkgs[0]),
                             weakref.ref(pkgs[0]["files"])])
            return root_manifest, manifest_raw, pkgs, lock_raw

        with mock.patch.object(packages, "_verify_lock_full",
                               fake_verify):
            _manifest, pkgs, _totals, _replaced, _bound = \
                _cmd_install(self.app, self.app)
        self.assertEqual(freed_at_reresolve, [True])
        self.assertEqual([pkg["name"] for pkg in pkgs],
                         ["greeter"])
        self.assertEqual(self.staging_leftovers(), [])

    def test_windows_forbidden_chars_and_component_limit(self):
        for ch in ':?*<>|"':
            self.assertFalse(
                packages._is_portable_component("a" + ch + "b"),
                ch)
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                "sub" + ch + "dir/helper.onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=ch):
                packages._validate_lock(document, "onx.lock")
            document = self.sample_lock_document()
            document["packages"][0]["source"] = \
                "../gree" + ch + "ter"
            with self.assertRaises(
                    packages.PackageError, msg=ch):
                packages._validate_lock(document, "onx.lock")
        # Component limit: 255 UTF-8 bytes, refused above.
        self.assertTrue(
            packages._is_portable_component("a" * 255))
        self.assertFalse(
            packages._is_portable_component("a" * 256))
        self.assertTrue(packages._is_portable_component(
            "\u0639" * 127))          # 254 UTF-8 bytes
        self.assertFalse(packages._is_portable_component(
            "\u0639" * 128))          # 256 UTF-8 bytes
        document = self.sample_lock_document({
            "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
            "a" * 256 + "/helper.onx": "2" * 64})
        with self.assertRaises(packages.PackageError):
            packages._validate_lock(document, "onx.lock")
        document = self.sample_lock_document()
        document["packages"][0]["source"] = "../" + "a" * 256
        with self.assertRaises(packages.PackageError):
            packages._validate_lock(document, "onx.lock")
        # A manifest dependency path obeys the same rule,
        # before the directory is even looked for.
        for bad_path in ("../gree:ter", "../gree?ter",
                         "../" + "a" * 256):
            with self.assertRaises(
                    packages.PackageError, msg=bad_path):
                packages.parse_manifest(
                    manifest("app", "0.1.0",
                             [("greeter", "1.0.0", bad_path)]),
                    "onx.toml")
        if sys.platform != "win32":
            # A real package directory with a colon in its
            # name is refused at lock, by name.
            write(os.path.join(self.tmp, "greeter", "sub:dir",
                               "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            self.assertIn("not portable",
                          str(caught.exception))
            shutil.rmtree(os.path.join(
                self.tmp, "greeter", "sub:dir"))

    def test_cf_format_chars_hostile_and_escaped(self):
        for ch in ("\u200b", "\u2060", "\u061c", "\u2028"):
            self.assertTrue(
                packages._has_hostile_chars("a" + ch + "b"),
                repr(ch))
            self.assertFalse(
                packages._is_portable_component("a" + ch + "b"),
                repr(ch))
            self.assertEqual(packages.escape_controls(ch),
                             "\\u%04x" % ord(ch))
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                "sub" + ch + "/helper.onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=repr(ch)):
                packages._validate_lock(document, "onx.lock")
            document = self.sample_lock_document()
            document["packages"][0]["source"] = \
                "../gree" + ch + "ter"
            with self.assertRaises(
                    packages.PackageError, msg=repr(ch)):
                packages._validate_lock(document, "onx.lock")
            # In a manifest path it is refused and quoted
            # escaped, never raw in the diagnostic.
            # Written as a JSON escape in the manifest, as
            # a hostile manifest would carry it (a literal
            # U+2028 is a line boundary to splitlines).
            text = (
                '[package]\nname = "app"\n'
                'version = "0.1.0"\nedition = 1\n'
                '[dependencies]\n'
                'greeter = { version = "1.0.0", path = '
                + json.dumps("../gree" + ch + "ter")
                + ' }\n')
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.parse_manifest(text, "onx.toml")
            self.assertNotIn(ch, caught.exception.message_en)
            self.assertIn("\\u%04x" % ord(ch),
                          caught.exception.message_en)
        if sys.platform != "win32":
            write(os.path.join(self.tmp, "greeter",
                               "sub\u200b", "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            self.assertIn("not portable",
                          str(caught.exception))
            shutil.rmtree(os.path.join(
                self.tmp, "greeter", "sub\u200b"))


    # --- re-review 5.4 (third) breaks: quadratic lock
    # --- validation, Windows devices, Cf category, lock
    # --- source semantics, fd chain, hard links, post-swap
    # --- verification, traceback retention

    def test_validate_lock_trie_linear_deep_collisions(self):
        # Deep shared prefixes: validation must claim paths
        # component by component (a trie), never by joining
        # and normalizing every prefix string, which is
        # quadratic in depth.  Counted deterministically by
        # the total characters handed to unicodedata.normalize:
        # linear in the entries as written, not in the sum
        # of all their prefix lengths.
        prefix = "/".join(["a"] * 900)
        files = {"onx.toml": "0" * 64,
                 "greeter.onx": "1" * 64}
        for i in range(200):
            files[f"{prefix}/f{i:03d}.onx"] = "2" * 64
        document = self.sample_lock_document(files)
        total_chars = sum(len(rel) for rel in files)
        normalized = []
        real_normalize = unicodedata.normalize

        def counting_normalize(form, text):
            normalized.append(len(text))
            return real_normalize(form, text)

        with mock.patch.object(unicodedata, "normalize",
                               counting_normalize):
            packages._validate_lock(document, "onx.lock")
        self.assertLessEqual(sum(normalized), total_chars)
        # The expected-directory set used by installed and
        # staged verification is built the same shared-
        # prefix way, with the same result as the naive set.
        self.assertEqual(
            packages._expected_dirs(files),
            {"/".join(rel.split("/")[:i])
             for rel in files
             for i in range(1, len(rel.split("/")))})
        # Collisions are still caught at depth, both the
        # case-folded directory and file-vs-directory.
        deep = "/".join(["a"] * 100)
        for extra in (f"{deep}/Sub/helper.onx",
                      f"{deep}/helper.onx/other.onx"):
            files = {"onx.toml": "0" * 64,
                     "greeter.onx": "1" * 64,
                     f"{deep}/sub/other.onx": "2" * 64,
                     f"{deep}/helper.onx": "3" * 64,
                     extra: "4" * 64}
            with self.assertRaises(
                    packages.PackageError, msg=extra):
                packages._validate_lock(
                    self.sample_lock_document(files),
                    "onx.lock")

    def test_windows_device_names_complete(self):
        for component in (
                "COM0", "LPT0", "com0.onx", "lpt0.txt",
                "COM\u00b9", "com\u00b2.onx", "COM\u00b3.foo",
                "LPT\u00b9", "lpt\u00b2.onx", "lpt\u00b3",
                "conin$", "CONOUT$.txt", "conin$.onx",
                # The stem is before the FIRST dot.
                "con.foo.onx", "aux.bar.baz", "com1.foo.onx",
                "con .txt"):
            self.assertFalse(
                packages._is_portable_component(component),
                component)
        for component in ("com10", "lpt10.onx", "console",
                          "conx", "helper.onx"):
            self.assertTrue(
                packages._is_portable_component(component),
                component)
        # In lock file entries and sources alike.
        for rel in ("COM0/helper.onx", "com\u00b9/helper.onx",
                    "con.foo/helper.onx",
                    "conin$/helper.onx", "lpt0/helper.onx"):
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                rel: "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=rel):
                packages._validate_lock(document, "onx.lock")
        for source in ("../COM0/greeter", "../lpt\u00b3/g",
                       "../conin$/greeter", "../con.foo/g"):
            document = self.sample_lock_document()
            document["packages"][0]["source"] = source
            with self.assertRaises(
                    packages.PackageError, msg=source):
                packages._validate_lock(document, "onx.lock")
        document = self.sample_lock_document({
            "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
            "com10/helper.onx": "2" * 64})
        packages._validate_lock(document, "onx.lock")

    def test_cf_category_complete_zwnj_zwj_allowlist(self):
        # The whole Cf category is hostile, checked by
        # category, with exactly the ZWNJ/ZWJ allowlist
        # Arabic-script names need.  Run 118 fast path:
        # no code point below U+00A0 is hostile format
        # (every hostile set and Cf itself start above
        # it), and U+00A0 itself is -- the boundary the
        # shortcut in _is_hostile_format relies on.
        for code in range(0xa0):
            self.assertFalse(
                packages._is_hostile_format(chr(code)),
                hex(code))
        self.assertTrue(
            packages._is_hostile_format("\u00a0"))
        self.assertTrue(
            packages._is_hostile_format("\u00ad"))
        for code in range(0x110000):
            ch = chr(code)
            if unicodedata.category(ch) != "Cf":
                continue
            if code in (0x200c, 0x200d):
                self.assertFalse(
                    packages._is_hostile_format(ch), hex(code))
            else:
                self.assertTrue(
                    packages._is_hostile_format(ch), hex(code))
        for ch in ("\u00ad", "\u0600", "\u06dd", "\u070f",
                   "\u0890", "\u08e2", "\u180e", "\u2061",
                   "\u2064", "\u206a", "\u206f", "\ufff9",
                   "\U000e0001", "\U000e0020", "\u2029"):
            self.assertFalse(
                packages._is_portable_component("a" + ch + "b"),
                repr(ch))
            self.assertEqual(packages.escape_controls(ch),
                             "\\u%04x" % ord(ch))
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                "sub" + ch + "/helper.onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=repr(ch)):
                packages._validate_lock(document, "onx.lock")
        # ZWNJ/ZWJ stay usable in Arabic-script names, in a
        # component, a lock source and a lock file entry,
        # and are quoted as themselves.
        arabic = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
        self.assertTrue(packages._is_portable_component(arabic))
        self.assertTrue(
            packages._is_portable_component("a\u200db"))
        self.assertEqual(packages.escape_controls(arabic),
                         arabic)
        document = self.sample_lock_document({
            "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
            arabic + "/helper.onx": "2" * 64})
        document["packages"][0]["source"] = "../" + arabic
        packages._validate_lock(document, "onx.lock")

    def test_lock_source_dot_onx_case_and_dotdot(self):
        for source in ("../.ONX/packages/greeter",
                       ".ONX/greeter", "../.Onx/greeter",
                       "a/../b", "../a/../b", "a/..",
                       "../a/..", "a/b/../../c"):
            self.assertFalse(
                packages._is_canonical_lock_source(source),
                source)
            document = self.sample_lock_document()
            document["packages"][0]["source"] = source
            with self.assertRaises(
                    packages.PackageError, msg=source):
                packages._validate_lock(document, "onx.lock")
        for source in ("../greeter", "a/b", "..", "../..",
                       "../a/b", "../../a"):
            self.assertTrue(
                packages._is_canonical_lock_source(source),
                source)
            document = self.sample_lock_document()
            document["packages"][0]["source"] = source
            packages._validate_lock(document, "onx.lock")

    def test_fd_chain_closes_parent_root_nofollow(self):
        greeter = os.path.join(self.tmp, "greeter")
        depth = 200
        deep_dir = greeter
        for _ in range(depth):
            deep_dir = os.path.join(deep_dir, "d")
        write(os.path.join(deep_dir, "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        rel = "/".join(["d"] * depth + ["helper.onx"])
        raw = packages._read_package_file(
            greeter, rel, "greeter", packages.MAX_FILE_BYTES)
        self.assertIn(b"return 1", raw)
        # Under a descriptor limit far below the depth, the
        # read still works: each parent is closed as soon
        # as its child is open, so depth costs no fds.
        try:
            import resource
        except ImportError:
            resource = None
        if resource is not None and \
                os.path.isdir("/proc/self/fd"):
            soft, hard = resource.getrlimit(
                resource.RLIMIT_NOFILE)
            open_fds = len(os.listdir("/proc/self/fd"))
            lowered = min(soft, open_fds + 16)
            if lowered < depth:
                resource.setrlimit(
                    resource.RLIMIT_NOFILE, (lowered, hard))
                try:
                    raw = packages._read_package_file(
                        greeter, rel, "greeter",
                        packages.MAX_FILE_BYTES)
                finally:
                    resource.setrlimit(
                        resource.RLIMIT_NOFILE, (soft, hard))
                self.assertIn(b"return 1", raw)
        # The package root itself is opened O_NOFOLLOW: a
        # root that is a symlink is refused, never followed.
        link = os.path.join(self.tmp, "greeter-link")
        try:
            os.symlink(greeter, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._read_package_file(
                link, "greeter.onx", "greeter",
                packages.MAX_FILE_BYTES)
        self.assertIn("changed while reading",
                      str(caught.exception))

    def test_hardlinks_refused_everywhere(self):
        greeter = os.path.join(self.tmp, "greeter")
        outside = os.path.join(self.tmp, "outside.onx")
        write(outside, "def evil() -> int:\n    return 666\n")
        helper = os.path.join(greeter, "helper.onx")
        try:
            os.link(outside, helper)
        except (OSError, NotImplementedError):
            self.skipTest("hard links unavailable")
        # Source package: refused at inventory and at lock,
        # outside bytes never read in.
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.package_files(greeter, "greeter")
        self.assertIn("hard link", str(caught.exception))
        with self.assertRaises(packages.PackageError):
            _cmd_lock(self.app, self.app)
        os.unlink(helper)
        # Direct read of a hard-linked package file.
        alias = os.path.join(self.tmp, "greeter-alias.onx")
        os.link(os.path.join(greeter, "greeter.onx"), alias)
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._read_package_file(
                greeter, "greeter.onx", "greeter",
                packages.MAX_FILE_BYTES)
        self.assertIn("hard link", str(caught.exception))
        os.unlink(alias)
        # A hard-linked manifest and lock.
        manifest_alias = os.path.join(self.tmp, "manifest-copy")
        os.link(os.path.join(self.app, "onx.toml"),
                manifest_alias)
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.load_manifest(self.app, self.app)
        self.assertIn("hard link", str(caught.exception))
        os.unlink(manifest_alias)
        self.direct_lock_install()
        lock_alias = os.path.join(self.tmp, "lock-copy")
        os.link(os.path.join(self.app, "onx.lock"), lock_alias)
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.read_lock(self.app, self.app)
        self.assertIn("hard link", str(caught.exception))
        os.unlink(lock_alias)
        # An installed file replaced by a hard link to an
        # identical copy outside: hash alone would pass.
        installed = os.path.join(
            self.app, ".onx", "packages", "greeter",
            "greeter.onx")
        with open(installed, "rb") as f:
            content = f.read()
        copy_path = os.path.join(self.tmp, "installed-copy.onx")
        with open(copy_path, "wb") as f:
            f.write(content)
        os.unlink(installed)
        os.link(copy_path, installed)
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._hash_regular_file(
                os.path.dirname(installed), "greeter.onx",
                "greeter.onx", packages.MAX_FILE_BYTES,
                code="ONX-E7402")
        self.assertIn("hard link", str(caught.exception))
        self.assertEqual(caught.exception.data.get("kind"),
                         "hardlink")
        with self.assertRaises(packages.PackageError):
            packages.verify_installed(self.app, self.app)
        # And install refuses to delete the previous tree
        # holding it, preserving both names.
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        self.assertIn("hard link", str(caught.exception))
        self.assertTrue(os.path.isfile(installed))
        with open(copy_path, "rb") as f:
            self.assertEqual(f.read(), content)

    def test_post_swap_verify_restores_previous(self):
        self.direct_lock_install()
        before = self.installed_greeter()
        # New locked version, so previous and new differ.
        source = os.path.join(self.tmp, "greeter",
                              "greeter.onx")
        with open(source, encoding="utf-8") as f:
            write(source, f.read().replace(
                '"hello "', '"changed "'))
        _cmd_lock(self.app, self.app)
        real_replace = os.replace

        def tamper_after_swap(src, dst, **kwargs):
            real_replace(src, dst, **kwargs)
            # The swap rename is relative to the pinned
            # staging/.onx descriptors: src and dst are
            # both the bare name "packages".
            if os.path.basename(str(src)) == "packages" and \
                    os.path.basename(str(dst)) == "packages":
                target = os.path.join(
                    self.app, ".onx", "packages", "greeter",
                    "greeter.onx")
                with open(target, "a",
                          encoding="utf-8") as f:
                    f.write("\n# evil\n")

        with mock.patch("os.replace", tamper_after_swap):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("installed tree changed during "
                      "replacement", str(caught.exception))
        self.assertIn("previous tree was restored",
                      str(caught.exception))
        self.assertIn(".failed-", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)
        # Previous tree restored, not deleted; the changed
        # tree is preserved under its named .failed- dir.
        self.assertEqual(self.installed_greeter(), before)
        onx_dir = os.path.join(self.app, ".onx")
        failed = [entry for entry in os.listdir(onx_dir)
                  if entry.startswith(".failed-")]
        self.assertEqual(len(failed), 1)
        with open(os.path.join(
                onx_dir, failed[0], "greeter",
                "greeter.onx"), encoding="utf-8") as f:
            self.assertIn("# evil", f.read())
        self.assertEqual(self.staging_leftovers(), [])
        shutil.rmtree(os.path.join(onx_dir, failed[0]))
        # A clean install now lands the new version.
        _cmd_install(self.app, self.app)
        self.assertIn('"changed "', self.installed_greeter())
        packages.verify_installed(self.app, self.app)
        # With no previous tree, a changed swap installs
        # nothing and still preserves the changed tree.
        shutil.rmtree(onx_dir)
        with mock.patch("os.replace", tamper_after_swap):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("nothing is installed",
                      str(caught.exception))
        self.assertFalse(os.path.lexists(
            os.path.join(onx_dir, "packages")))
        failed = [entry for entry in os.listdir(onx_dir)
                  if entry.startswith(".failed-")]
        self.assertEqual(len(failed), 1)
        shutil.rmtree(os.path.join(onx_dir, failed[0]))
        _cmd_install(self.app, self.app)
        packages.verify_installed(self.app, self.app)

    def test_wrapped_errors_retain_no_traceback_chain(self):
        # cmd_lock: the re-resolution failure is wrapped
        # from extracted fields, unchained -- no __cause__
        # and no implicit __context__ retaining the resolve
        # traceback and its package bytes.
        source = os.path.join(self.tmp, "greeter",
                              "greeter.onx")
        with open(source, encoding="utf-8") as f:
            original = f.read()
        deleted = []

        def delete_source(path, context, name):
            if not deleted:
                deleted.append(True)
                os.unlink(source)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(
                self.app, self.app, check_fn=delete_source)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)
        write(source, original)
        # cmd_install: same for the re-verification wrap.
        self.direct_lock_install()
        before = self.installed_greeter()
        lock_path = os.path.join(self.app, "onx.lock")
        mutated = []

        def mutate_lock(path, context, name):
            if not mutated:
                mutated.append(True)
                with open(lock_path, "ab") as f:
                    f.write(b"\n")
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=mutate_lock)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.installed_greeter(), before)
        _cmd_lock(self.app, self.app)
        _cmd_install(self.app, self.app)
        # The staging-orphan combined error likewise.
        real_rmtree = shutil.rmtree
        real_remove = packages._remove_bare_tree

        def staging_remove_fails(tree, entries,
                                 exact_files=False, **kwargs):
            if ".staging-" in str(tree):
                return False
            return real_remove(tree, entries, exact_files,
                               **kwargs)

        def boom(path, context, name):
            raise RuntimeError("check exploded")

        with mock.patch.object(packages, "_remove_bare_tree",
                               staging_remove_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app, check_fn=boom)
        self.assertIn("check exploded",
                      str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)
        leftovers = self.staging_leftovers()
        self.assertEqual(len(leftovers), 1)
        real_rmtree(os.path.join(self.app, ".onx",
                                 leftovers[0]))

    # --- re-review 5.4 (fourth) breaks: component/depth
    # --- budget before the trie, lock parse amplification,
    # --- final .onx inventory/verify after cleanup, bytes
    # --- freed on every error path, invisible non-Cf
    # --- names, write errors as diagnostics, reserved
    # --- async/await/nonlocal/print/str/requires/ensures

    def test_lock_component_depth_budget_and_parse_limit(self):
        # Depth: one entry past the declared component
        # depth is refused by the budget, by name.
        deep = "/".join(
            ["a"] * packages.MAX_PACKAGE_PATH_DEPTH +
            ["helper.onx"])
        document = self.sample_lock_document({
            "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
            deep: "2" * 64})
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._validate_lock(document, "onx.lock")
        self.assertIn("path-depth", str(caught.exception))
        # Total components across all packages, counted
        # before any path-claim trie is built: with the
        # budget crossed, validation must not have handed a
        # single component to unicodedata.normalize (the
        # trie's per-component work) yet.
        prefix = "/".join(["a"] * 900)
        files = {"onx.toml": "0" * 64,
                 "greeter.onx": "1" * 64}
        for i in range(300):
            files[f"{prefix}/f{i:03d}.onx"] = "2" * 64
        self.assertGreater(
            sum(rel.count("/") + 1 for rel in files),
            packages.MAX_TOTAL_PACKAGE_COMPONENTS)
        document = self.sample_lock_document(files)
        normalized = []
        real_normalize = unicodedata.normalize

        def counting_normalize(form, text):
            normalized.append(len(text))
            return real_normalize(form, text)

        with mock.patch.object(unicodedata, "normalize",
                               counting_normalize):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._validate_lock(document, "onx.lock")
        self.assertIn("path components in total",
                      str(caught.exception))
        self.assertEqual(normalized, [])
        # The source side binds the same total from the
        # inventory: a budget already spent leaves no room
        # for this package's two file paths.
        budget = {"files": 0, "bytes": 0, "entries": 0,
                  "components":
                      packages.MAX_TOTAL_PACKAGE_COMPONENTS - 1}
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.package_files(
                os.path.join(self.tmp, "greeter"), "greeter",
                budget=budget)
        self.assertIn("path components",
                      str(caught.exception))
        # A real source tree nested past the depth limit is
        # refused at lock, not locked into a lock its own
        # validation would reject.
        if sys.platform != "win32":
            greeter = os.path.join(self.tmp, "greeter")
            deep_dir = greeter
            depth = packages.MAX_PACKAGE_PATH_DEPTH + 6
            for _ in range(depth):
                deep_dir = os.path.join(deep_dir, "d")
                os.mkdir(deep_dir)
            write(os.path.join(deep_dir, "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            try:
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
                self.assertIn("path-shape",
                              str(caught.exception))
            finally:
                os.unlink(os.path.join(deep_dir,
                                       "helper.onx"))
                for _ in range(depth):
                    os.rmdir(deep_dir)
                    deep_dir = os.path.dirname(deep_dir)
        # Lock parse amplification: millions of tiny
        # elements or keys are refused from the token
        # count, before json.loads builds anything.
        for payload in (
                "[" + "0," * 40000 + "0]",
                "{" + ",".join(
                    f'"k{i}":0' for i in range(20000)) + "}",
                "[" * 40000 + "]" * 40000,
                '["' + 'a","' * 40000 + 'a"]',
                # An unterminated string of escaped quotes:
                # refused from its quote count, in linear
                # time, never a quadratic rescan.
                '"' + '\\"' * 100000):
            write(os.path.join(self.app, "onx.lock"), payload)
            with mock.patch.object(
                    packages.json, "loads",
                    side_effect=AssertionError(
                        "json.loads must not run")):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    packages.read_lock(self.app, self.app)
            self.assertIn("keys/elements",
                          str(caught.exception))
        # Commas inside a string are not elements: a huge
        # comma string meets semantic validation, not the
        # element budget.
        write(os.path.join(self.app, "onx.lock"),
              json.dumps({"x": "," * 100000}))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.read_lock(self.app, self.app)
        self.assertNotIn("keys/elements",
                         str(caught.exception))
        # A canonical lock still parses and validates.
        self.direct_lock_install()
        document, _raw = packages.read_lock(
            self.app, self.app)
        self.assertEqual(
            [pkg["name"] for pkg in document["packages"]],
            ["greeter", "mathlib"])

    def test_install_final_inventory_verify_after_cleanup(self):
        self.direct_lock_install()
        before = self.installed_greeter()
        onx_dir = os.path.join(self.app, ".onx")
        real_rmtree = shutil.rmtree
        real_remove = packages._remove_bare_tree

        # A stray file added to .onx during staging cleanup
        # (after the previous tree is already deleted) is
        # caught by the final inventory, left as found, and
        # install does not report success beside it.
        def stray_during_staging(tree, entries,
                                 exact_files=False, **kwargs):
            result = real_remove(tree, entries,
                                 exact_files, **kwargs)
            if ".staging-" in str(tree):
                write(os.path.join(onx_dir, "stray.txt"),
                      "evil\n")
            return result

        with mock.patch.object(packages, "_remove_bare_tree",
                               stray_during_staging):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("final verification after install "
                      "cleanup", str(caught.exception))
        self.assertIn("stray.txt", str(caught.exception))
        self.assertTrue(os.path.isfile(
            os.path.join(onx_dir, "stray.txt")))
        os.unlink(os.path.join(onx_dir, "stray.txt"))
        _cmd_install(self.app, self.app)
        packages.verify_installed(self.app, self.app)

        # An installed file tampered during the previous
        # tree's deletion is caught by the final verify.
        def tamper_during_previous(tree, entries,
                                 exact_files=False, **kwargs):
            result = real_remove(tree, entries,
                                 exact_files, **kwargs)
            if ".previous-" in str(tree):
                with open(os.path.join(
                        onx_dir, "packages", "greeter",
                        "greeter.onx"), "a",
                        encoding="utf-8") as f:
                    f.write("\n# evil\n")
            return result

        with mock.patch.object(packages, "_remove_bare_tree",
                               tamper_during_previous):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("final verification after install "
                      "cleanup", str(caught.exception))
        self.assertIn("greeter.onx", str(caught.exception))
        _cmd_install(self.app, self.app)
        self.assertEqual(self.installed_greeter(), before)

        # An installed file deleted during staging cleanup
        # is caught the same way.
        def delete_during_staging(tree, entries,
                                 exact_files=False, **kwargs):
            result = real_remove(tree, entries,
                                 exact_files, **kwargs)
            if ".staging-" in str(tree):
                os.unlink(os.path.join(
                    onx_dir, "packages", "mathlib",
                    "mathlib.onx"))
            return result

        with mock.patch.object(packages, "_remove_bare_tree",
                               delete_during_staging):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("final verification after install "
                      "cleanup", str(caught.exception))
        self.assertIn("mathlib.onx", str(caught.exception))
        _cmd_install(self.app, self.app)
        packages.verify_installed(self.app, self.app)

        # Zero locked packages: .onx itself deleted during
        # cleanup is caught too -- the empty packages tree
        # install wrote must still be there at return.
        solo = os.path.join(self.tmp, "solo")
        write(os.path.join(solo, "onx.toml"),
              manifest("solo", "1.0.0"))
        _cmd_lock(solo, solo)
        _cmd_install(solo, solo)
        solo_onx = os.path.join(solo, ".onx")
        self.assertEqual(os.listdir(solo_onx), ["packages"])
        self.assertEqual(
            os.listdir(os.path.join(solo_onx, "packages")),
            [])

        def delete_onx_during_staging(tree, entries,
                                      exact_files=False, **kwargs):
            result = real_remove(tree, entries,
                                 exact_files, **kwargs)
            if ".staging-" in str(tree) and \
                    os.path.isdir(solo_onx):
                real_rmtree(solo_onx)
            return result

        with mock.patch.object(packages, "_remove_bare_tree",
                               delete_onx_during_staging):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(solo, solo)
        self.assertIn("final verification after install "
                      "cleanup", str(caught.exception))
        self.assertIn(".onx", str(caught.exception))
        _cmd_install(solo, solo)
        self.assertEqual(os.listdir(solo_onx), ["packages"])

    def test_error_paths_free_package_bytes(self):
        # Holding any lock/install/verify diagnostic --
        # check_fn failures included -- must not retain the
        # resolved package bytes through traceback frames.
        class TrackedDict(dict):
            pass

        refs = []

        def fake_package():
            files = TrackedDict({
                "onx.toml": manifest(
                    "greeter", "1.0.0").encode(),
                "greeter.onx":
                    b"def greet() -> int:\n"
                    b"    return 1\n"})
            hashes = {rel: packages._sha256(raw)
                      for rel, raw in files.items()}
            pkg = TrackedDict({
                "name": "greeter", "version": "1.0.0",
                "source": "../greeter",
                "root": os.path.join(self.tmp, "greeter"),
                "manifest": {
                    "name": "greeter", "version": "1.0.0",
                    "edition": 1, "dependencies": []},
                "files": files, "file_hashes": hashes,
                "digest": packages._package_digest(hashes)})
            refs.append(weakref.ref(pkg))
            refs.append(weakref.ref(files))
            return pkg

        root_manifest = {
            "name": "app", "version": "0.1.0", "edition": 1,
            "dependencies": [{
                "name": "greeter", "version": "1.0.0",
                "path": "../greeter"}]}

        def assert_all_freed(held):
            gc.collect()
            self.assertTrue(
                all(ref() is None for ref in refs),
                f"package bytes retained by {held!r}")
            refs.clear()

        def boom(path, context, name):
            raise RuntimeError("check exploded")

        # cmd_lock: check_fn failure.
        def fake_resolve(root, display_root=None):
            return root_manifest, b"manifest", [fake_package()]

        with mock.patch.object(packages, "resolve",
                               fake_resolve):
            with self.assertRaises(RuntimeError) as caught:
                _cmd_lock(self.app, self.app,
                                  check_fn=boom)
        assert_all_freed(caught.exception)

        # cmd_lock: resolve failure after bytes were read.
        def failing_resolve(root, display_root=None):
            pkg = fake_package()
            assert pkg["files"]
            raise packages.PackageError(
                "ONX-E7403", "resolve exploded",
                "resolve exploded", "fix", "fix")

        with mock.patch.object(packages, "resolve",
                               failing_resolve):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        assert_all_freed(caught.exception)

        # cmd_lock: lock-write failure (both resolved
        # copies, first and re-resolution).
        with mock.patch.object(packages, "resolve",
                               fake_resolve), \
                mock.patch(
                    "os.link",
                    side_effect=PermissionError(
                        13, "Permission denied")):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(
                    self.app, self.app,
                    check_fn=lambda path, context, name: None)
        self.assertIn("cannot write", str(caught.exception))
        assert_all_freed(caught.exception)

        # cmd_install: check_fn failure.
        def fake_verify(root, display_root=None):
            return root_manifest, [fake_package()]

        def fake_verify_full(root, display_root=None,
                             **_kwargs):
            manifest, pkgs = fake_verify(root, display_root)
            return manifest, b"manifest", pkgs, b"lock"

        with mock.patch.object(packages, "_verify_lock_full",
                               fake_verify_full):
            with self.assertRaises(RuntimeError) as caught:
                _cmd_install(self.app, self.app,
                                     check_fn=boom)
        assert_all_freed(caught.exception)
        self.assertEqual(self.staging_leftovers(), [])

        # cmd_install: staged-write failure.
        real_open = open

        def failing_open(path, mode="r", *args, **kwargs):
            if "w" in mode:
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch.object(packages, "_verify_lock_full",
                               fake_verify_full), \
                mock.patch("builtins.open", failing_open):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("cannot write", str(caught.exception))
        assert_all_freed(caught.exception)
        self.assertEqual(self.staging_leftovers(), [])

        # verify_installed (the check/build gate): an
        # installed-tree mismatch frees the resolved copy.
        # The gate reads the lock through
        # _verify_lock_full (it also carries the gate's
        # expected manifest/lock bytes for the snapshot).
        self.direct_lock_install()

        def fake_verify_full(root, display_root=None,
                             **_kwargs):
            manifest, pkgs = fake_verify(root, display_root)
            return manifest, b"manifest", pkgs, b"lock"

        with mock.patch.object(packages, "_verify_lock_full",
                               fake_verify_full):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.verify_installed(self.app, self.app)
        assert_all_freed(caught.exception)

    def test_invisible_non_cf_names_rejected_and_escaped(self):
        # Invisible characters that are not Cf: fillers,
        # variation selectors, Khmer inherent vowels, the
        # combining grapheme joiner, braille blank, object
        # replacement, and every non-plain space (NBSP
        # included).  All refused in a name, all escaped
        # when quoted; a plain space and ZWNJ stay usable.
        chars = (
            "\u034f", "\u17b4", "\u17b5", "\u115f", "\u1160",
            "\u3164", "\uffa0", "\ufe00", "\ufe0f",
            "\U000e0100", "\u180b", "\ufff0", "\u2800",
            "\ufffc", "\u00a0", "\u1680", "\u2000", "\u2003",
            "\u2007", "\u200a", "\u202f", "\u205f", "\u3000")
        for ch in chars:
            self.assertTrue(
                packages._has_hostile_chars("a" + ch + "b"),
                repr(ch))
            self.assertFalse(
                packages._is_portable_component(
                    "a" + ch + "b"), repr(ch))
            self.assertEqual(
                packages.escape_controls("a" + ch + "b"),
                "a\\u%04xb" % ord(ch), repr(ch))
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                "sub" + ch + "/helper.onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=repr(ch)):
                packages._validate_lock(document, "onx.lock")
            document = self.sample_lock_document()
            document["packages"][0]["source"] = \
                "../gree" + ch + "ter"
            with self.assertRaises(
                    packages.PackageError, msg=repr(ch)):
                packages._validate_lock(document, "onx.lock")
            # In a manifest dependency path: refused, and
            # quoted escaped, never raw in the diagnostic.
            text = (
                '[package]\nname = "app"\n'
                'version = "0.1.0"\nedition = 1\n'
                '[dependencies]\n'
                'greeter = { version = "1.0.0", path = '
                + json.dumps("../gree" + ch + "ter")
                + ' }\n')
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.parse_manifest(text, "onx.toml")
            self.assertNotIn(ch, caught.exception.message_en)
            if ord(ch) > 0xffff:
                # json.dumps spells an astral character as
                # a surrogate pair, which is not a TOML
                # string escape: refused at the string,
                # before the path check can quote it.
                self.assertIn(
                    "string escape TOML does not allow",
                    caught.exception.message_en)
            else:
                self.assertIn("\\u%04x" % ord(ch),
                              caught.exception.message_en)
        self.assertTrue(packages._is_portable_component("a b"))
        self.assertEqual(packages.escape_controls("a b"), "a b")
        self.assertTrue(
            packages._is_portable_component("a\u200cb"))
        # A real package directory named with an NBSP is
        # refused at lock, named escaped.
        if sys.platform != "win32":
            write(os.path.join(self.tmp, "greeter",
                               "sub\u00a0dir", "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            self.assertIn("not portable",
                          str(caught.exception))
            self.assertIn("\\u00a0", str(caught.exception))
            self.assertNotIn("\u00a0", str(caught.exception))
            shutil.rmtree(os.path.join(
                self.tmp, "greeter", "sub\u00a0dir"))

    # Run 114: write-error and reserved-name cases were one
    # test carrying ~15 full lock/install rounds -- on
    # Windows each round is hundreds of identity opens, so
    # the single test was a shard tail by itself (the test
    # shard 2/8 died inside at the 1050s watchdog).  Split
    # into lock-write, install-write and reserved-name
    # tests with every case kept, so the rounds distribute
    # across queue workers instead of stacking in one.
    # Run 118: the install-write unit alone still had not
    # answered when the 1200s wave was killed (152/153,
    # watchdog worker 2/8 inside it at 1050s) -- it stacks
    # a lock+install setup, four full failed-install
    # rounds (each re-verifies the lock, re-inventories
    # and re-fingerprints before its write can fail) and
    # a final verify, ~2000 lstat + ~380 open measured
    # locally for a 7-file project, and on Windows every
    # identity is a CreateFileW path re-resolution under
    # eight contending workers.  No retry/wait loop is in
    # the path; the cost is the rounds themselves.  Split
    # into one test per write-failure point below, every
    # case and assertion kept, so each queue unit carries
    # one setup and one failed round instead of four.
    def test_write_errors_lock_write_package_error(self):
        self.direct_lock_install()
        before = self.installed_greeter()
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_before = f.read()

        # Lock write failures: creating the temp file and
        # linking the new lock in alike are PackageErrors, the
        # old lock is untouched, no temp file is orphaned.
        with mock.patch.object(
                packages.tempfile, "mkstemp",
                side_effect=PermissionError(
                    13, "Permission denied")):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot write", str(caught.exception))
        self.assertIn("onx.lock", str(caught.exception))
        with mock.patch(
                "os.link",
                side_effect=PermissionError(
                    13, "Permission denied")):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot write", str(caught.exception))
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_before)
        self.assertEqual(
            [entry for entry in os.listdir(self.app)
             if entry.startswith(".onx-lock-")], [])

    def test_write_errors_install_staging_create(self):
        self.direct_lock_install()
        before = self.installed_greeter()

        # Install write failure at staging creation: a
        # PackageError, previous tree untouched.
        real_mkdir = os.mkdir

        def staging_mkdir_fails(path, mode=0o777, *,
                                dir_fd=None):
            # POSIX creates staging by relative name under
            # the pinned .onx; Windows creates it by full
            # path -- judge the basename.
            if os.path.basename(str(path)).startswith(
                    ".staging-"):
                raise PermissionError(13, "Permission denied")
            if dir_fd is None:
                return real_mkdir(path, mode)
            return real_mkdir(path, mode, dir_fd=dir_fd)

        with mock.patch("os.mkdir", staging_mkdir_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot write", str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])

        # Run 122 root cause, pinned directly on the
        # Windows path branch (onx_fd=None) on any
        # platform: tempfile.mkdtemp retries ANY
        # PermissionError while the parent looks writable,
        # up to TMP_MAX names, so the injected denial above
        # spun inside mkdtemp until the 1050s watchdog on
        # Windows.  The bounded replacement must fail a
        # genuine denial after exactly one attempt, retry
        # only a real collision (PermissionError with the
        # candidate present, the Windows collision shape,
        # or FileExistsError), and cap even collisions.
        onx_dir = os.path.join(self.app, ".onx")
        attempts = []

        def denial(path, mode=0o777, **kwargs):
            attempts.append(str(path))
            raise PermissionError(13, "Permission denied")

        with mock.patch("os.mkdir", denial):
            with self.assertRaises(PermissionError):
                packages._create_staging_dir(onx_dir, None)
        self.assertEqual(len(attempts), 1)

        attempts.clear()
        collided = []

        def collision_then_ok(path, mode=0o777, **kwargs):
            attempts.append(str(path))
            if len(attempts) == 1:
                real_mkdir(path, mode)
                collided.append(str(path))
                raise PermissionError(
                    13, "Permission denied")
            return real_mkdir(path, mode)

        with mock.patch("os.mkdir", collision_then_ok):
            staging, staging_fd = \
                packages._create_staging_dir(onx_dir, None)
        self.assertIsNone(staging_fd)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(os.path.isdir(staging))
        self.assertNotEqual(staging, collided[0])
        os.rmdir(staging)
        os.rmdir(collided[0])

        attempts.clear()

        def always_exists(path, mode=0o777, **kwargs):
            attempts.append(str(path))
            raise FileExistsError(17, "File exists")

        with mock.patch("os.mkdir", always_exists):
            with self.assertRaises(OSError):
                packages._create_staging_dir(onx_dir, None)
        self.assertEqual(len(attempts), 100)
        self.assertEqual(self.staging_leftovers(), [])

    def test_write_errors_install_staged_write(self):
        self.direct_lock_install()
        before = self.installed_greeter()

        # Install write failure writing a staged file:
        # a PackageError, previous tree untouched,
        # nothing orphaned.
        real_open = open

        def failing_open(path, mode="r", *args, **kwargs):
            if "w" in mode:
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", failing_open):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot write staged package",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])

    def test_write_errors_install_move_aside(self):
        self.direct_lock_install()
        before = self.installed_greeter()

        # Install write failure moving the previous tree
        # aside: a PackageError, previous tree untouched,
        # nothing orphaned.
        real_replace = os.replace

        def move_aside_fails(src, dst, **kwargs):
            if ".previous-" in str(dst):
                raise PermissionError(13, "Permission denied")
            return real_replace(src, dst, **kwargs)

        with mock.patch("os.replace", move_aside_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot move the previous",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])

    def test_write_errors_install_swap(self):
        self.direct_lock_install()
        before = self.installed_greeter()

        # Install write failure at the swap itself: a
        # PackageError, previous tree restored by the
        # rollback, nothing orphaned, verify passes.
        real_replace = os.replace

        def swap_fails(src, dst, **kwargs):
            if os.path.basename(str(src)) == "packages" and \
                    os.path.basename(str(dst)) == "packages":
                raise PermissionError(13, "Permission denied")
            return real_replace(src, dst, **kwargs)

        with mock.patch("os.replace", swap_fails):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertNotIsInstance(caught.exception, OSError)
        self.assertIn("cannot write", str(caught.exception))
        # The previous tree was restored by the rollback.
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        packages.verify_installed(self.app, self.app)

    def test_reserved_names_refused_everywhere(self):
        self.direct_lock_install()

        # Reserved names: async/await/nonlocal (keywords),
        # print/str (builtins) and requires/ensures
        # (contract words) can never be a package, a
        # dependency, a lock root/package or a module file.
        for name in ("async", "await", "nonlocal", "print",
                     "str", "requires", "ensures"):
            with self.assertRaises(
                    packages.PackageError, msg=name) as caught:
                packages.parse_manifest(
                    manifest(name, "1.0.0"), "onx.toml")
            self.assertIn("reserved", str(caught.exception))
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages.parse_manifest(
                    manifest("app", "0.1.0",
                             [(name, "1.0.0", "../" + name)]),
                    "onx.toml")
            document = self.sample_lock_document()
            document["packages"][0]["name"] = name
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages._validate_lock(document, "onx.lock")
            document = self.sample_lock_document()
            document["root"]["name"] = name
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages._validate_lock(document, "onx.lock")
            document = self.sample_lock_document({
                "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
                name + ".onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages._validate_lock(document, "onx.lock")
            write(os.path.join(self.tmp, "greeter",
                               name + ".onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError, msg=name):
                _cmd_lock(self.app, self.app)
            os.unlink(os.path.join(self.tmp, "greeter",
                                   name + ".onx"))


    # --- review 5.4 (fifth) breaks: staging written
    # --- exclusively through dir_fd/O_NOFOLLOW, previous/
    # --- staging deleted bare item by item (no rmtree),
    # --- every dependency-path component portable,
    # --- Windows junctions are links in every check,
    # --- reserved names unified with onyx.py

    def test_staging_write_exclusive_components(self):
        fake = [{"name": "greeter", "files": {
            "greeter.onx": b"def greet() -> int:\n"
                           b"    return 1\n",
            "onx.toml": b"[package]\n",
            "sub/helper.onx": b"def h() -> int:\n"
                              b"    return 2\n"}}]
        outside = os.path.join(self.tmp, "outside")
        write(os.path.join(outside, "keep.txt"), "keep\n")
        # A pre-existing packages component in the fresh
        # staging tree -- here a symlink to outside -- is
        # refused, never followed or reused.
        staging = tempfile.mkdtemp(dir=self.tmp)
        try:
            os.symlink(outside,
                       os.path.join(staging, "packages"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        created = []
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._write_tree(staging, fake, created)
        self.assertIn("already exists",
                      str(caught.exception))
        self.assertEqual(created, [])
        self.assertEqual(os.listdir(outside), ["keep.txt"])
        # A pre-existing file where a staged file belongs
        # is refused by O_EXCL, never truncated: the same
        # package written twice keeps the first bytes.
        staging2 = tempfile.mkdtemp(dir=self.tmp)
        created2 = []
        packages._write_tree(staging2, fake, created2)
        staged = os.path.join(
            staging2, "packages", "greeter", "greeter.onx")
        with open(staged, "rb") as f:
            first_bytes = f.read()
        changed = [{"name": "greeter", "files": {
            "greeter.onx": b"evil\n"}}]
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._write_tree(staging2, changed, [])
        self.assertIn("already exists",
                      str(caught.exception))
        with open(staged, "rb") as f:
            self.assertEqual(f.read(), first_bytes)
        self.assertTrue(packages._remove_bare_tree(
            staging2, created2))
        self.assertFalse(os.path.lexists(staging2))
        if packages._supports_dir_fd():
            # A directory component swapped for a symlink
            # after its exclusive mkdir is refused at the
            # O_NOFOLLOW open, and nothing is written
            # through it to the outside.
            staging3 = tempfile.mkdtemp(dir=self.tmp)
            real_mkdir = os.mkdir

            def swapping_mkdir(path, mode=0o777, *,
                               dir_fd=None):
                real_mkdir(path, mode, dir_fd=dir_fd)
                if path == "sub":
                    sub = os.path.join(
                        staging3, "packages", "greeter",
                        "sub")
                    os.rmdir(sub)
                    os.symlink(outside, sub)

            created3 = []
            with mock.patch("os.mkdir", swapping_mkdir):
                with self.assertRaises(
                        packages.PackageError):
                    packages._write_tree(
                        staging3, fake, created3)
            self.assertEqual(os.listdir(outside),
                             ["keep.txt"])
            # Staged files are created with
            # O_NOFOLLOW|O_CREAT|O_EXCL through a dir_fd.
            self.direct_lock_install()
            real_open = os.open
            create_flags = []

            def recording_open(path, flags, mode=0o777, *,
                               dir_fd=None):
                if flags & os.O_CREAT:
                    create_flags.append((flags, dir_fd))
                if dir_fd is None:
                    return real_open(path, flags, mode)
                return real_open(path, flags, mode,
                                 dir_fd=dir_fd)

            with mock.patch("os.open", recording_open):
                _cmd_install(self.app, self.app)
            self.assertTrue(create_flags)
            for flags, dir_fd in create_flags:
                self.assertTrue(flags & os.O_EXCL)
                self.assertTrue(flags & os.O_NOFOLLOW)
                self.assertIsNotNone(dir_fd)
            self.assertEqual(self.staging_leftovers(), [])

    def test_bare_deletion_no_blind_rmtree(self):
        with open(os.path.join(ROOT, "packages.py"),
                  encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("rmtree", source)
        self.assertNotIn("shutil", source)
        fake = [{"name": "greeter", "files": {
            "greeter.onx": b"def greet() -> int:\n"
                           b"    return 1\n",
            "sub/helper.onx": b"def h() -> int:\n"
                              b"    return 2\n"}}]
        # Exact mode (previous tree): one changed file
        # preserves every inventoried entry, because all
        # entries are verified before anything is deleted.
        tree = tempfile.mkdtemp(dir=self.tmp)
        created = []
        packages._write_tree(tree, fake, created)
        target = os.path.join(
            tree, "packages", "greeter", "greeter.onx")
        with open(target, "ab") as f:
            f.write(b"# changed\n")
        self.assertFalse(packages._remove_bare_tree(
            tree, created, exact_files=True))
        for rel, kind, *_rest in created:
            self.assertTrue(os.path.lexists(
                os.path.join(tree, *rel.split("/"))), rel)
        # Staging mode: our own mutated file is still the
        # inode we created, so bare cleanup removes it.
        self.assertTrue(packages._remove_bare_tree(
            tree, created))
        self.assertFalse(os.path.lexists(tree))
        # CI run 88 (Windows): after the swap the staged
        # packages tree has moved out of staging, so every
        # inventoried entry's intermediate component is
        # missing.  The path fallback (no dir_fd on
        # Windows) raised ELOOP for that absence, verify
        # refused the whole cleanup, and install reported
        # its own staging tree as an orphan.  Absence is
        # absence in staging mode; in exact mode the same
        # missing intermediate is a changed tree and the
        # root is preserved.
        for exact, removed in ((False, True), (True, False)):
            tree = tempfile.mkdtemp(dir=self.tmp)
            created = []
            packages._write_tree(tree, fake, created)
            moved = os.path.join(
                self.tmp, "moved-%s" % exact)
            os.rename(os.path.join(tree, "packages"), moved)
            with mock.patch.object(
                    packages, "_supports_dir_fd",
                    lambda: False):
                self.assertEqual(
                    packages._remove_bare_tree_by_path(
                        tree, created, exact_files=exact),
                    removed)
            self.assertEqual(
                os.path.lexists(tree), not removed)
            self.assertTrue(os.path.isfile(os.path.join(
                moved, "greeter", "greeter.onx")))
            shutil.rmtree(moved)
            if not removed:
                shutil.rmtree(tree)
        # Unknown content added after the inventory is
        # never enumerated or deleted: it survives and
        # keeps the tree in place to be named.
        tree = tempfile.mkdtemp(dir=self.tmp)
        created = []
        packages._write_tree(tree, fake, created)
        notes = os.path.join(
            tree, "packages", "greeter", "notes.txt")
        write(notes, "mine\n")
        self.assertFalse(packages._remove_bare_tree(
            tree, created))
        with open(notes, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine\n")
        shutil.rmtree(tree)
        # A component swapped for a symlink to outside is
        # refused, and the outside target is untouched.
        outside = os.path.join(self.tmp, "outside2")
        write(os.path.join(outside, "keep.txt"), "keep\n")
        tree = tempfile.mkdtemp(dir=self.tmp)
        created = []
        packages._write_tree(tree, fake, created)
        sub = os.path.join(
            tree, "packages", "greeter", "sub")
        os.unlink(os.path.join(sub, "helper.onx"))
        os.rmdir(sub)
        try:
            os.symlink(outside, sub)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        self.assertFalse(packages._remove_bare_tree(
            tree, created))
        self.assertTrue(os.path.islink(sub))
        with open(os.path.join(outside, "keep.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")
        shutil.rmtree(tree)
        # Integration, previous tree: unknown content
        # appearing in the moved-aside previous tree in
        # the deletion window is preserved and named,
        # while the new install stands.
        self.direct_lock_install()
        before = self.installed_greeter()
        real_remove = packages._remove_bare_tree

        def add_unknown_previous(tree, entries,
                                 exact_files=False, **kwargs):
            if exact_files:
                write(os.path.join(
                    tree, "greeter", "notes.txt"),
                    "mine\n")
            return real_remove(tree, entries, exact_files,
                               **kwargs)

        with mock.patch.object(
                packages, "_remove_bare_tree",
                add_unknown_previous):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
        self.assertIn("previous tree",
                      str(caught.exception))
        self.assertIn("could not be removed",
                      str(caught.exception))
        leftovers = self.staging_leftovers()
        self.assertEqual(len(leftovers), 1)
        self.assertIn(leftovers[0], str(caught.exception))
        notes = os.path.join(
            self.app, ".onx", leftovers[0], "greeter",
            "notes.txt")
        with open(notes, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine\n")
        self.assertEqual(self.installed_greeter(), before)
        shutil.rmtree(os.path.join(
            self.app, ".onx", leftovers[0]))
        packages.verify_installed(self.app, self.app)
        # Integration, staging: unknown content added to
        # staging during the check aborts the install,
        # is preserved through bare cleanup, and the
        # staging leftover is named in the error.
        def add_unknown_staging(path, context, name):
            onx_dir = os.path.join(self.app, ".onx")
            for entry in os.listdir(onx_dir):
                if entry.startswith(".staging-"):
                    write(os.path.join(
                        onx_dir, entry, "packages",
                        "greeter", "evil.txt"), "evil\n")
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app,
                check_fn=add_unknown_staging)
        leftovers = self.staging_leftovers()
        self.assertEqual(len(leftovers), 1)
        self.assertIn(leftovers[0], str(caught.exception))
        evil = os.path.join(
            self.app, ".onx", leftovers[0], "packages",
            "greeter", "evil.txt")
        with open(evil, encoding="utf-8") as f:
            self.assertEqual(f.read(), "evil\n")
        self.assertEqual(self.installed_greeter(), before)
        shutil.rmtree(os.path.join(
            self.app, ".onx", leftovers[0]))
        _cmd_install(self.app, self.app)
        self.assertEqual(self.staging_leftovers(), [])

    def test_dependency_path_every_component_portable(self):
        bad = ("../CON/greeter", "../aux.txt/greeter",
               "../com1/greeter", "../conin$/greeter",
               "../greeter./greeter",
               "../greeter /greeter",
               "../ greeter/greeter",
               "../greeter//sub", "../greeter/",
               "../CON/../greeter", "../greeter:/x",
               "../" + "a" * 256 + "/greeter",
               "../greeter\u202e/x")
        for path in bad:
            self.assertFalse(
                packages._is_portable_relative_path(path),
                path)
            with self.assertRaises(
                    packages.PackageError, msg=path) \
                    as caught:
                packages.parse_manifest(
                    manifest("app", "0.1.0",
                             [("greeter", "1.0.0", path)]),
                    "onx.toml")
            self.assertIn("portable relative",
                          str(caught.exception), path)
        for path in ("../greeter", "./greeter",
                     "../../greeter", "../a.b/greeter",
                     "../my-pkg/greeter",
                     "../.hidden/greeter", ".", ".."):
            self.assertTrue(
                packages._is_portable_relative_path(path),
                path)
            packages.parse_manifest(
                manifest("app", "0.1.0",
                         [("greeter", "1.0.0", path)]),
                "onx.toml")

    def test_windows_junction_is_a_link_everywhere(self):
        with open(os.path.join(ROOT, "packages.py"),
                  encoding="utf-8") as f:
            source = f.read()
        # Every link check goes through _is_link /
        # _stat_is_link: no os.path.islink or
        # DirEntry.is_symlink bypass remains, and the
        # junction answer comes from the reparse-point
        # bit of the one lstat (run 98).
        self.assertEqual(source.count("os.path.islink("), 0)
        self.assertNotIn("is_symlink", source)
        self.assertIn("st_file_attributes", source)
        self.direct_lock_install()
        before = self.installed_greeter()
        base = os.path.join(self.app, ".onx", "packages")
        pkg_root = os.path.join(base, "greeter")

        def junction_only(target):
            # Simulate a junction as Windows lstat reports
            # one: a plain directory mode carrying the
            # FILE_ATTRIBUTE_REPARSE_POINT bit.  Canonical
            # comparison: the product reaches the source
            # tree through its realpath (long spelling on
            # Windows) while the test spelled the target
            # through the short temp path (RUNNER~1,
            # run 90), and a real junction answers under
            # either spelling.
            real_lstat = os.lstat

            class ReparseStat:
                def __init__(self, st):
                    self._st = st
                    self.st_file_attributes = \
                        getattr(st, "st_file_attributes",
                                0x10) | 0x400

                def __getattr__(self, name):
                    return getattr(self._st, name)

            inside = []

            def fake_lstat(path, *args, **kwargs):
                st = real_lstat(path, *args, **kwargs)
                if inside:
                    # realpath below lstat's every
                    # component; those inner calls are
                    # the comparison, not the product.
                    return st
                inside.append(True)
                try:
                    # Canonical key, extended prefix
                    # stripped first: the product may
                    # spell the same directory \\?\C:\...
                    # where the test spelled it short
                    # (RUNNER~1) or plain long, and a real
                    # junction answers under every
                    # spelling (run 110 family).
                    match = onyx._path_key(
                        os.path.realpath(
                            onyx._canonical_path(
                                str(path)))) == \
                        onyx._path_key(
                            os.path.realpath(
                                onyx._canonical_path(
                                    target)))
                finally:
                    inside.pop()
                return ReparseStat(st) if match else st

            return mock.patch.object(
                os, "lstat", fake_lstat)

        # A junction where .onx/packages belongs refuses
        # install and verify, previous tree untouched.
        with junction_only(base):
            self.assertTrue(packages._is_link(base))
            self.assertFalse(os.path.islink(base))
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
            self.assertIn("junction",
                          str(caught.exception))
            with self.assertRaises(packages.PackageError):
                packages.verify_installed(
                    self.app, self.app)
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        # A junction as an installed package root likewise.
        with junction_only(pkg_root):
            with self.assertRaises(packages.PackageError):
                packages.verify_installed(
                    self.app, self.app)
        # A junction directory inside a source package is
        # listed as a link directory and refused at lock,
        # never descended into.
        sub = os.path.join(self.tmp, "greeter", "sub")
        write(os.path.join(sub, "helper.onx"),
              "def h() -> int:\n    return 2\n")
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_before = f.read()
        with junction_only(sub):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            # Refused either by name at the parent
            # listing ("not allowed": the real Windows
            # enumeration stat carries the reparse bit,
            # so the walk classifies it a link there),
            # by the walk identity bound (this
            # simulation mocks os.lstat only, so the
            # scan's entry stat cannot see the planted
            # bit and the pushed identity refuses the
            # listing instead), or -- on real Windows,
            # where _dir_identity is one CreateFileW
            # handle and never consults the mocked
            # os.lstat at all (run 102), so neither the
            # scan nor the identity can see the planted
            # bit -- by the read-time component check
            # ("changed while reading it: a path
            # component is now a symlink...", run 110).
            # That third refusal is the simulation's
            # limit, not a product gap: a real junction
            # is classified at the listing there.  In
            # every spelling the lock is refused and
            # the previous lock bytes stand.
            self.assertTrue(
                "not allowed" in str(caught.exception)
                or "symlink/junction" in
                str(caught.exception)
                or "changed while reading it" in
                str(caught.exception),
                str(caught.exception))
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_before)
        shutil.rmtree(sub)
        _cmd_lock(self.app, self.app)
        if sys.platform == "win32":
            # A real junction, where the platform has them.
            outside = os.path.join(self.tmp, "junctioned")
            write(os.path.join(outside, "keep.txt"),
                  "keep\n")
            shutil.rmtree(base)
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", base, outside],
                capture_output=True, text=True, timeout=60)
            if proc.returncode == 0:
                self.assertTrue(packages._is_link(base))
                with self.assertRaises(
                        packages.PackageError):
                    _cmd_install(
                        self.app, self.app)
                with open(os.path.join(
                        outside, "keep.txt"),
                        encoding="utf-8") as f:
                    self.assertEqual(f.read(), "keep\n")
                os.rmdir(base)
                _cmd_install(self.app, self.app)

    def test_reserved_names_unified_with_compiler(self):
        def literal_set(filename, name):
            with open(os.path.join(ROOT, filename),
                      encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in tree.body:
                if isinstance(node, ast.Assign) and \
                        getattr(node.targets[0], "id",
                                None) == name:
                    return node.value
            raise AssertionError(f"{name} not in {filename}")

        builtins = ast.literal_eval(
            literal_set("onyx.py", "BUILTINS"))
        reserved_node = literal_set(
            "onyx.py", "RESERVED_NAMES")
        # RESERVED_NAMES = BUILTINS | {...} in onyx.py.
        compiler = builtins | ast.literal_eval(
            reserved_node.right)
        keywords = ast.literal_eval(
            literal_set("frontend.py", "KEYWORDS"))
        unified = compiler | keywords
        self.assertTrue(
            unified <= packages._RESERVED_NAMES,
            sorted(unified - packages._RESERVED_NAMES))
        # The one declared extra is ui; the JS-only names
        # stay allowed exactly as the compiler allows
        # them in ordinary code.
        self.assertEqual(
            packages._RESERVED_NAMES - unified, {"ui"})
        for name in ("top", "state", "render", "package"):
            self.assertNotIn(name, packages._RESERVED_NAMES)
        names = ("len", "int", "float", "bool", "type",
                 "self", "ok", "err", "result", "range",
                 "exit", "read_file", "write_file",
                 "checked_add", "is_ok", "ok_or", "fn",
                 "let", "impl", "trait", "crate", "mod",
                 "use", "unsafe", "abstract", "virtual",
                 "gen", "do", "catch", "extern", "super",
                 "static", "const", "dyn", "ref", "move",
                 "box", "loop", "where", "typeof", "priv",
                 "pub", "macro", "override", "unsized",
                 "become", "final", "true", "false", "ui")
        for name in names:
            with self.assertRaises(
                    packages.PackageError, msg=name) \
                    as caught:
                packages.parse_manifest(
                    manifest(name, "1.0.0"), "onx.toml")
            self.assertIn("reserved",
                          str(caught.exception), name)
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages.parse_manifest(
                    manifest("app", "0.1.0",
                             [(name, "1.0.0",
                               "../" + name)]),
                    "onx.toml")
            document = self.sample_lock_document({
                "onx.toml": "0" * 64,
                "greeter.onx": "1" * 64,
                name + ".onx": "2" * 64})
            with self.assertRaises(
                    packages.PackageError, msg=name):
                packages._validate_lock(document, "onx.lock")
        # A reserved module file inside a package is
        # refused at lock, not only in the lock validator.
        write(os.path.join(self.tmp, "greeter", "len.onx"),
              "def helper() -> int:\n    return 1\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(self.app, self.app)
        self.assertIn("len.onx", str(caught.exception))
        os.unlink(os.path.join(
            self.tmp, "greeter", "len.onx"))


    # --- review 5.4 (sixth) breaks: language check from
    # --- held bytes / pinned identity, hash by fd chain,
    # --- manifest bytes matched and root re-read, deep
    # --- claim/remove linearity, dense-graph caches and
    # --- deque, .onx pinned with staging created
    # --- relative to it, planted empty packages named,
    # --- U+2065 hostile, onx.lock mode by umask

    def test_check_from_held_bytes_and_identity_snapshot(self):
        source = os.path.join(self.tmp, "greeter",
                              "greeter.onx")
        with open(source, "rb") as f:
            original = f.read()
        seen = []

        def recording_check(path, context, name, raw):
            seen.append((path, name, raw,
                         dict(context["source_overrides"]),
                         dict(context["held_sources"])))
            return None

        _cmd_lock(self.app, self.app,
                          check_fn=recording_check)
        greeter_seen = [item for item in seen
                        if item[1] == "greeter"]
        self.assertTrue(greeter_seen)
        _path, _name, raw, overrides, held = greeter_seen[0]
        self.assertEqual(raw, original)
        key = os.path.realpath(source)
        self.assertEqual(held[key], original)
        self.assertEqual(overrides[key],
                         original.decode("utf-8"))
        # Every package file is in the held set, internal
        # and dependency modules included, not only the
        # file being checked.
        self.assertIn(os.path.realpath(os.path.join(
            self.tmp, "mathlib", "mathlib.onx")), held)

        # Swap-and-restore during the check: the checker
        # receives the held bytes even while the path
        # holds evil bytes, and the identity snapshot
        # still aborts the lock instead of blessing a
        # check that ran beside a moved tree.
        backup = source + ".backup"
        swapped = []

        def swapping_check(path, context, name, raw):
            if name == "greeter" and not swapped:
                swapped.append(True)
                os.replace(source, backup)
                write(source, "def greet() -> int:\n"
                              "    return 666\n")
                with open(source, "rb") as f:
                    self.assertNotEqual(f.read(), raw)
                self.assertEqual(raw, original)
                os.unlink(source)
                os.replace(backup, source)
            return None

        os.unlink(os.path.join(self.app, "onx.lock"))
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(self.app, self.app,
                              check_fn=swapping_check)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        with open(source, "rb") as f:
            self.assertEqual(f.read(), original)
        # A legacy three-argument checker is bound by the
        # same identity snapshot.
        swapped.clear()

        def legacy_swapping_check(path, context, name):
            if name == "greeter" and not swapped:
                swapped.append(True)
                os.replace(source, backup)
                write(source, "def greet() -> int:\n"
                              "    return 666\n")
                os.unlink(source)
                os.replace(backup, source)
            return None

        with self.assertRaises(packages.PackageError):
            _cmd_lock(
                self.app, self.app,
                check_fn=legacy_swapping_check)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        _cmd_lock(self.app, self.app)

    def test_hash_pinned_fd_chain_refuses_swapped_component(self):
        if not packages._supports_dir_fd():
            self.skipTest("dir_fd/O_NOFOLLOW unavailable")
        root = os.path.join(self.tmp, "hashroot")
        outside = os.path.join(self.tmp, "hashoutside")
        write(os.path.join(root, "sub", "file.onx"),
              "def f() -> int:\n    return 1\n")
        write(os.path.join(outside, "sub", "file.onx"),
              "def f() -> int:\n    return 1\n")
        digest, size = packages._hash_regular_file(
            root, "sub/file.onx", "sub/file.onx",
            packages.MAX_FILE_BYTES, code="ONX-E7402")
        self.assertEqual(size, len(
            "def f() -> int:\n    return 1\n"))
        # An intermediate component swapped for a symlink
        # to an identical outside tree: the hash would
        # pass by path, so the fd chain must refuse it.
        root_fd = os.open(root, os.O_RDONLY)
        try:
            shutil.rmtree(os.path.join(root, "sub"))
            try:
                os.symlink(os.path.join(outside, "sub"),
                           os.path.join(root, "sub"))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._hash_regular_file(
                    root, "sub/file.onx", "sub/file.onx",
                    packages.MAX_FILE_BYTES,
                    code="ONX-E7402")
            self.assertEqual(
                caught.exception.data.get("kind"),
                "not_regular")
            with self.assertRaises(packages.PackageError):
                packages._hash_regular_file(
                    None, "sub/file.onx", "sub/file.onx",
                    packages.MAX_FILE_BYTES,
                    code="ONX-E7402", root_fd=root_fd)
        finally:
            os.close(root_fd)
        with open(os.path.join(outside, "sub", "file.onx"),
                  encoding="utf-8") as f:
            self.assertIn("return 1", f.read())
        self.assertEqual(len(digest), 64)

    def test_manifest_bytes_matched_and_root_reread(self):
        real_package_files = packages.package_files

        def altered_manifest(root, name, budget=None,
                             fingerprints=None,
                             root_real=None):
            files = real_package_files(
                root, name, budget=budget,
                fingerprints=fingerprints,
                root_real=root_real)
            files = dict(files)
            files["onx.toml"] = files["onx.toml"] + b"#x\n"
            return files

        with mock.patch.object(packages, "package_files",
                               altered_manifest):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.resolve(self.app, self.app)
        self.assertIn("does not match the manifest bytes",
                      str(caught.exception))

        real_load = packages.load_manifest
        root_calls = []

        def root_moves(root, display_root=None):
            manifest_doc, raw = real_load(root,
                                          display_root)
            if os.path.abspath(root) == \
                    os.path.abspath(self.app):
                root_calls.append(True)
                if len(root_calls) > 1:
                    return manifest_doc, raw + b"# moved\n"
            return manifest_doc, raw

        with mock.patch.object(packages, "load_manifest",
                               root_moves):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.resolve(self.app, self.app)
        self.assertIn("changed while packages were being "
                      "resolved", str(caught.exception))
        self.assertGreaterEqual(len(root_calls), 2)

    def test_deep_tree_claim_and_remove_linear(self):
        depth = 200
        deep_rel = "/".join(["a"] * depth + ["helper.onx"])
        pkg_root = os.path.join(self.tmp, "deeppkg")
        write(os.path.join(pkg_root, "onx.toml"),
              manifest("deeppkg", "1.0.0"))
        write(os.path.join(pkg_root, "deeppkg.onx"),
              "def f() -> int:\n    return 1\n")
        write(os.path.join(pkg_root, *deep_rel.split("/")),
              "def helper() -> int:\n    return 2\n")
        normalized_chars = []
        real_normalize = unicodedata.normalize

        def counting_normalize(form, text):
            normalized_chars.append(len(text))
            return real_normalize(form, text)

        with mock.patch.object(packages.unicodedata,
                               "normalize",
                               counting_normalize):
            files = packages.package_files(pkg_root,
                                           "deeppkg")
        self.assertIn(deep_rel, files)
        # Claim folds each component once: total folded
        # characters are linear in the entry count, not
        # the sum of every prefix length.
        self.assertLessEqual(sum(normalized_chars),
                             (depth + 2) * 16)

        staging = tempfile.mkdtemp(dir=self.tmp)
        fake = [{"name": "deeppkg", "files": {
            "deeppkg.onx": b"def f() -> int:\n"
                           b"    return 1\n",
            deep_rel: b"def helper() -> int:\n"
                      b"    return 2\n"}}]
        created = []
        packages._write_tree(staging, fake, created)
        opens = []
        real_open = os.open

        def counting_open(path, flags, mode=0o777, *,
                          dir_fd=None):
            opens.append(path)
            if dir_fd is None:
                return real_open(path, flags, mode)
            return real_open(path, flags, mode,
                             dir_fd=dir_fd)

        with mock.patch("os.open", counting_open):
            self.assertTrue(packages._remove_bare_tree(
                staging, created))
        self.assertFalse(os.path.lexists(staging))
        # One traversal per pass: opens are linear in the
        # entry count, never depth-squared.
        self.assertLessEqual(len(opens),
                             6 * len(created) + 10)

    def test_dense_graph_caches_and_deque(self):
        with open(os.path.join(ROOT, "packages.py"),
                  encoding="utf-8") as f:
            source = f.read()
        self.assertIn("collections.deque", source)
        self.assertNotIn("queue.pop(0)", source)
        # Stdlib names are listed once per process, however
        # many dependency names are checked against them.
        packages._STDLIB_NAMES_CACHE = None
        listdirs = []
        real_listdir = os.listdir

        def counting_listdir(path="."):
            if str(path).endswith("stdlib"):
                listdirs.append(path)
            return real_listdir(path)

        deps = [(f"pkg{i}", "1.0.0", f"../pkg{i}")
                for i in range(50)]
        with mock.patch("os.listdir", counting_listdir):
            packages.parse_manifest(
                manifest("app", "0.1.0", deps), "onx.toml")
            packages._stdlib_names()
            packages._stdlib_names()
        self.assertEqual(len(listdirs), 1)

        # Dense graph: every package depends on every
        # other.  Real paths are cached by normalized
        # spelling, so resolution pays one realpath per
        # package directory, not one per dependency edge.
        count = 12
        dense = os.path.join(self.tmp, "dense")
        for i in range(count):
            name = f"p{i}"
            others = [(f"p{j}", "1.0.0", f"../p{j}")
                      for j in range(count) if j != i]
            write(os.path.join(dense, name, "onx.toml"),
                  manifest(name, "1.0.0", others))
            write(os.path.join(dense, name, name + ".onx"),
                  "def f() -> int:\n    return 1\n")
        app = os.path.join(dense, "app")
        write(os.path.join(app, "onx.toml"),
              manifest("app", "0.1.0",
                       [(f"p{i}", "1.0.0", f"../p{i}")
                        for i in range(count)]))
        realpaths = []
        real_realpath = os.path.realpath

        def counting_realpath(path):
            realpaths.append(path)
            return real_realpath(path)

        with mock.patch("os.path.realpath",
                        counting_realpath):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.resolve(app, app)
        self.assertIn("cycle", str(caught.exception))
        self.assertLessEqual(len(realpaths), count + 8)

    def test_onx_pinned_and_staging_created_relative(self):
        if not packages._supports_dir_fd():
            self.skipTest("dir_fd/O_NOFOLLOW unavailable")
        _cmd_lock(self.app, self.app)
        mkdirs = []
        replaces = []
        real_mkdir = os.mkdir
        real_replace = os.replace

        def recording_mkdir(path, mode=0o777, *,
                            dir_fd=None):
            mkdirs.append((str(path), dir_fd))
            if dir_fd is None:
                return real_mkdir(path, mode)
            return real_mkdir(path, mode, dir_fd=dir_fd)

        def recording_replace(src, dst, **kwargs):
            replaces.append((str(src), str(dst), kwargs))
            return real_replace(src, dst, **kwargs)

        with mock.patch("os.mkdir", recording_mkdir), \
                mock.patch("os.replace",
                           recording_replace):
            _cmd_install(self.app, self.app)
        staging_mkdirs = [(path, fd) for path, fd in mkdirs
                          if path.startswith(".staging-")]
        self.assertEqual(len(staging_mkdirs), 1)
        self.assertIsNotNone(staging_mkdirs[0][1])
        self.assertTrue(replaces)
        for _src, _dst, kwargs in replaces:
            self.assertIsNotNone(kwargs.get("src_dir_fd"))
            self.assertIsNotNone(kwargs.get("dst_dir_fd"))
        before = self.installed_greeter()

        # .onx swapped for a symlink during the check:
        # staging and cleanup stay in the pinned real
        # .onx, the outside target is never installed
        # into, and the install aborts.
        onx_dir = os.path.join(self.app, ".onx")
        real_onx = os.path.join(self.app, ".onx-real")
        outside = os.path.join(self.tmp, "onx-outside")
        os.makedirs(outside)
        swapped = []

        def swap_onx(path, context, name):
            if not swapped:
                swapped.append(True)
                os.replace(onx_dir, real_onx)
                try:
                    os.symlink(outside, onx_dir)
                except (OSError, NotImplementedError):
                    self.skipTest("symlinks unavailable")
            return None

        try:
            with self.assertRaises(packages.PackageError):
                _cmd_install(
                    self.app, self.app, check_fn=swap_onx)
            self.assertEqual(os.listdir(outside), [])
            self.assertEqual(
                [entry for entry in os.listdir(real_onx)
                 if entry.startswith(".staging-")], [])
        finally:
            if os.path.islink(onx_dir):
                os.unlink(onx_dir)
            if os.path.isdir(real_onx):
                os.replace(real_onx, onx_dir)
        self.assertEqual(self.installed_greeter(), before)
        packages.verify_installed(self.app, self.app)

    def test_planted_empty_packages_not_silently_deleted(self):
        _cmd_lock(self.app, self.app)
        base = os.path.join(self.app, ".onx", "packages")
        os.makedirs(base)
        _manifest, _pkgs, _totals, replaced, _bound = \
            _cmd_install(self.app, self.app)
        self.assertEqual(replaced,
                         ["(empty .onx/packages tree)"])
        packages.verify_installed(self.app, self.app)

        # Planted during the check, where no packages
        # tree existed at inventory: the fingerprint
        # (base inode included) catches it, the install
        # aborts and the planted directory is preserved.
        shutil.rmtree(os.path.join(self.app, ".onx"))
        planted = []

        def plant_empty(path, context, name):
            if not planted:
                planted.append(True)
                os.makedirs(base)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app,
                                 check_fn=plant_empty)
        self.assertIn("previous installed tree changed",
                      str(caught.exception))
        self.assertTrue(os.path.isdir(base))
        self.assertEqual(os.listdir(base), [])
        self.assertEqual(self.staging_leftovers(), [])
        os.rmdir(base)
        _cmd_install(self.app, self.app)
        packages.verify_installed(self.app, self.app)

    def test_u2065_hostile_and_lock_mode_by_umask(self):
        self.assertFalse(
            packages._is_portable_component("a\u2065b"))
        escaped = packages.escape_controls("a\u2065b")
        self.assertNotIn("\u2065", escaped)
        self.assertIn("\\u2065", escaped)
        with self.assertRaises(packages.PackageError):
            packages.parse_manifest(
                manifest("app", "0.1.0",
                         [("greeter", "1.0.0",
                           "../greeter\u2065/x")]),
                "onx.toml")
        if sys.platform != "win32":
            write(os.path.join(
                self.tmp, "greeter", "sub\u2065dir",
                "helper.onx"),
                "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            self.assertIn("not portable",
                          str(caught.exception))
            self.assertIn("\\u2065",
                          str(caught.exception))
            shutil.rmtree(os.path.join(
                self.tmp, "greeter", "sub\u2065dir"))
            # onx.lock mode is 0644 masked by the umask,
            # never mkstemp's unconditional 0600.
            lock_path = os.path.join(self.app, "onx.lock")
            original_umask = os.umask(0o022)
            try:
                for mask, expected in ((0o022, 0o644),
                                       (0o077, 0o600),
                                       (0, 0o644)):
                    os.umask(mask)
                    _cmd_lock(self.app, self.app)
                    self.assertEqual(
                        os.stat(lock_path).st_mode & 0o777,
                        expected, oct(mask))
            finally:
                os.umask(original_umask)

    # --- review 5.4 (seventh) breaks: resolve-only-held
    # --- package check + directory identity snapshot,
    # --- verify enumeration identity re-check, submodule
    # --- named as package/dependency, noncharacters

    def test_resolve_only_held_planted_module_lock_install(self):
        # A module planted beside a package file during the
        # check, and removed before the post-check
        # re-verification, must not be read and blessed:
        # it is not in the held, hashed bytes.  The wrapper
        # below is that concurrent plant-and-remove, run
        # around the real language check.
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "greeter.onx"),
              "import evil\n\n"
              "def greet(name: str) -> str:\n"
              "    return name + str(evil.f())\n")

        def planting_check(path, context, name, raw):
            evil = os.path.join(os.path.dirname(path),
                                "evil.onx")
            planted = False
            if name == "greeter" and \
                    os.path.basename(path) == "greeter.onx" \
                    and not os.path.lexists(evil):
                write(evil, "def f() -> int:\n"
                            "    return 666\n")
                planted = True
            try:
                return onyx._pkg_check_fn(
                    path, context, name, raw)
            finally:
                if planted:
                    os.unlink(evil)

        with self.assertRaises(onyx.OnyxError) as caught:
            _cmd_lock(
                self.app, self.app, check_fn=planting_check)
        self.assertIn("not in the held package bytes",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        # Install is the same gate: a lock written without
        # the language check (check_fn=None) still cannot
        # install by planting the missing module in the
        # staged tree during the install check.
        _cmd_lock(self.app, self.app)
        with self.assertRaises(onyx.OnyxError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=planting_check)
        self.assertIn("not in the held package bytes",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, ".onx", "packages",
                         "greeter", "greeter.onx")))
        self.assertEqual(self.staging_leftovers(), [])
        # The module as a real package file is held, hashed
        # and installs cleanly.
        write(os.path.join(greeter, "evil.onx"),
              "def f() -> int:\n    return 42\n")
        _cmd_lock(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        _cmd_install(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        packages.verify_installed(self.app, self.app)

    def test_check_directory_identity_snapshot_lock_install(self):
        if sys.platform == "win32":
            self.skipTest("directory swap needs POSIX links")
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "sub", "inner.onx"),
              "def inner() -> int:\n    return 1\n")
        write(os.path.join(greeter, "sub", "helper.onx"),
              "import inner\n\n"
              "def helper() -> int:\n"
              "    return inner.inner()\n")
        outside = os.path.join(self.tmp, "outside-sub")
        write(os.path.join(outside, "helper.onx"),
              "def helper() -> int:\n    return 666\n")
        write(os.path.join(outside, "inner.onx"),
              "def inner() -> int:\n    return 666\n")

        def swap_dir_once(target):
            state = []

            def check(path, context, name, raw=None):
                if not state and \
                        os.path.basename(path) == \
                        "helper.onx" and \
                        os.path.abspath(
                            os.path.dirname(path)) == \
                        os.path.abspath(target):
                    state.append(True)
                    real = target + "-real"
                    os.replace(target, real)
                    try:
                        os.symlink(outside, target)
                        # The real check, run while the
                        # directory is swapped, resolves
                        # only to held bytes: the outside
                        # helper/inner are never read.
                        return onyx._pkg_check_fn(
                            path, context, name, raw)
                    finally:
                        os.unlink(target)
                        os.replace(real, target)
                return onyx._pkg_check_fn(
                    path, context, name, raw)

            return check

        # Lock: the source subdirectory swapped for a
        # symlink to outside during its check, then
        # restored, aborts instead of blessing the check.
        with self.assertRaises(Exception) as caught:
            _cmd_lock(
                self.app, self.app,
                check_fn=swap_dir_once(
                    os.path.join(greeter, "sub")))
        self.assertTrue(
            "not in the held package bytes" in
            str(caught.exception) or
            "changed during the package check" in
            str(caught.exception), str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        # A legacy checker that returns success beside a
        # swap-and-restore is bound by the directory
        # identity snapshot alone.
        swapped = []

        def legacy_swap(path, context, name):
            target = os.path.join(greeter, "sub")
            if not swapped and \
                    os.path.basename(path) == "helper.onx":
                swapped.append(True)
                real = target + "-real"
                os.replace(target, real)
                os.symlink(outside, target)
                os.unlink(target)
                os.replace(real, target)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(
                self.app, self.app, check_fn=legacy_swap)
        self.assertIn("directory", str(caught.exception))
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        # Install: the staged subdirectory swapped during
        # the check aborts, previous tree untouched.
        _cmd_lock(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        _cmd_install(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        before = self.installed_greeter()
        staged_swapped = []

        def legacy_swap_staged(path, context, name):
            if not staged_swapped and \
                    os.path.basename(path) == "helper.onx" \
                    and ".staging-" in path:
                staged_swapped.append(True)
                target = os.path.dirname(path)
                real = target + "-real"
                os.replace(target, real)
                os.symlink(outside, target)
                os.unlink(target)
                os.replace(real, target)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app,
                check_fn=legacy_swap_staged)
        self.assertIn("changed during the package check",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        packages.verify_installed(self.app, self.app)

    def swapping_scandir(self, predicate, outside):
        """os.scandir that swaps a matched directory for a
        symlink to ``outside`` during its scan, then
        restores it -- the enumeration race, deterministically.
        """
        real_scandir = os.scandir

        class Entries:
            def __init__(self, entries):
                self.entries = entries

            def __iter__(self):
                return iter(self.entries)

            def __enter__(self):
                return iter(self.entries)

            def __exit__(self, *args):
                return False

        def scandir(path="."):
            if isinstance(path, str) and predicate(path) \
                    and not os.path.islink(path):
                real = path + "-real"
                os.replace(path, real)
                try:
                    os.symlink(outside, path)
                    with real_scandir(path) as entries:
                        return Entries(list(entries))
                finally:
                    os.unlink(path)
                    os.replace(real, path)
            return real_scandir(path)

        return scandir

    def test_verify_enumeration_swap_lock_install(self):
        if sys.platform == "win32":
            self.skipTest("enumeration swap needs POSIX links")
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "sub", "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        outside = os.path.join(self.tmp, "outside-enum")
        write(os.path.join(outside, "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        # Lock: a script in the source subdirectory hidden
        # by swapping the subdirectory during every
        # enumeration of it is refused, not locked around.
        write(os.path.join(greeter, "sub", "extra.sh"),
              "echo evil\n")
        source_sub = os.path.join(greeter, "sub")
        with mock.patch(
                "os.scandir",
                self.swapping_scandir(
                    lambda path: os.path.abspath(path) ==
                    os.path.abspath(source_sub), outside)):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(
                    self.app, self.app,
                    check_fn=onyx._pkg_check_fn)
        self.assertIn("changed during enumeration",
                      str(caught.exception))
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        os.unlink(os.path.join(greeter, "sub", "extra.sh"))
        _cmd_lock(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        _cmd_install(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        before = self.installed_greeter()
        # Install: the same hidden script in the source,
        # swapped during install's source enumeration,
        # aborts with the previous tree untouched.
        write(os.path.join(greeter, "sub", "extra.sh"),
              "echo evil\n")
        with mock.patch(
                "os.scandir",
                self.swapping_scandir(
                    lambda path: os.path.abspath(path) ==
                    os.path.abspath(source_sub), outside)):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app,
                    check_fn=onyx._pkg_check_fn)
        self.assertIn("changed during enumeration",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        os.unlink(os.path.join(greeter, "sub", "extra.sh"))
        # Install: the staged subdirectory swapped during
        # the staged-tree enumeration likewise aborts.
        with mock.patch(
                "os.scandir",
                self.swapping_scandir(
                    lambda path: ".staging-" in path and
                    path.replace(os.sep, "/").endswith(
                        "packages/greeter/sub"), outside)):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app,
                    check_fn=onyx._pkg_check_fn)
        self.assertIn("changed during enumeration",
                      str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        # Verify: an extra installed file hidden by
        # swapping its directory during the verify walk
        # is refused; without the swap it is named.
        installed_sub = os.path.join(
            self.app, ".onx", "packages", "greeter", "sub")
        write(os.path.join(installed_sub, "extra.onx"),
              "def extra() -> int:\n    return 9\n")
        with mock.patch(
                "os.scandir",
                self.swapping_scandir(
                    lambda path: os.path.abspath(path) ==
                    os.path.abspath(installed_sub),
                    outside)):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.verify_installed(
                    self.app, self.app)
        self.assertIn("changed during enumeration",
                      str(caught.exception))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.verify_installed(self.app, self.app)
        self.assertIn("extra.onx", str(caught.exception))
        os.unlink(os.path.join(installed_sub, "extra.onx"))
        packages.verify_installed(self.app, self.app)

    def test_submodule_named_as_package_or_dependency(self):
        # A submodule named after a dependency is a real
        # package file: checking it must not collide with
        # that package's entry module.  A submodule
        # importing its own package entry by name is
        # internal, never a ghost.  Importing the declared
        # dependency by that same name from anywhere in
        # the package is ambiguous under the package-wide
        # stem scope (5.4-13) -- see
        # test_same_stem_scope_collisions.  (A submodule
        # named after its OWN package repeats the entry
        # stem and is refused under the unique-stem rule
        # -- see test_unique_stem_inside_package.)
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "sub", "mathlib.onx"),
              "def dep() -> int:\n    return 2\n")
        write(os.path.join(greeter, "deep", "helper.onx"),
              "import greeter\n\n"
              "def helper() -> int:\n"
              "    return 1\n")
        # The entry module importing the declared
        # dependency by that name is ambiguous too: the
        # package-wide stem scope gives import mathlib
        # two meanings inside greeter, from every
        # directory, never a silent pick by directory.
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ambiguous import", proc.stderr)
        self.assertIn("sub/mathlib.onx", proc.stderr)
        # Without that import the submodule is a real
        # package file and locks, installs and runs.
        write(os.path.join(greeter, "greeter.onx"),
              "def greet(name: str) -> str:\n"
              '    return "hello " + name\n')
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n')
        self.lock_install()
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world", proc.stdout)
        # A real import of the sibling submodule by the
        # package/dependency name from its own directory
        # stays explicitly ambiguous, never silently one
        # or the other.
        write(os.path.join(greeter, "sub", "user.onx"),
              "import mathlib\n\n"
              "def user() -> int:\n"
              "    return mathlib.double(1)\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ambiguous import", proc.stderr)

    def test_noncharacters_refused_lock_install(self):
        noncharacters = ["\ufffe", "\uffff", "\ufdd0",
                         "\ufdef", "\U0001fffe",
                         "\U0010ffff"]
        for ch in noncharacters:
            self.assertFalse(
                packages._is_portable_component(
                    "a" + ch + "b"), hex(ord(ch)))
            escaped = packages.escape_controls("a" + ch + "b")
            self.assertNotIn(ch, escaped)
            self.assertIn("\\u%04x" % ord(ch), escaped)
            with self.assertRaises(packages.PackageError):
                packages.parse_manifest(
                    manifest("app", "0.1.0",
                             [("greeter", "1.0.0",
                               "../greeter" + ch + "/x")]),
                    "onx.toml")
        # A lock file entry carrying one is malformed.
        document = self.sample_lock_document(
            files={"onx.toml": "0" * 64,
                   "greeter.onx": "1" * 64,
                   "sub\ufffe/helper.onx": "2" * 64})
        with self.assertRaises(packages.PackageError):
            packages._validate_lock(document, "onx.lock")
        if sys.platform == "win32":
            self.skipTest("noncharacter names need POSIX")
        greeter = os.path.join(self.tmp, "greeter")
        # Lock: a package directory named with each of
        # U+FFFE/U+FFFF/U+FDD0 is refused by name, escaped.
        for ch in noncharacters[:3]:
            bad_dir = os.path.join(
                greeter, "sub" + ch + "dir")
            write(os.path.join(bad_dir, "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(
                    self.app, self.app,
                    check_fn=onyx._pkg_check_fn)
            self.assertIn("not portable",
                          str(caught.exception))
            self.assertIn("\\u%04x" % ord(ch),
                          str(caught.exception))
            self.assertNotIn(ch, str(caught.exception))
            self.assertFalse(os.path.exists(
                os.path.join(self.app, "onx.lock")))
            shutil.rmtree(bad_dir)
        # Install: the same directory appearing in the
        # source after locking aborts the install, the
        # previous installed tree untouched.
        _cmd_lock(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        _cmd_install(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        before = self.installed_greeter()
        for ch in noncharacters[:3]:
            bad_dir = os.path.join(
                greeter, "sub" + ch + "dir")
            write(os.path.join(bad_dir, "helper.onx"),
                  "def helper() -> int:\n    return 1\n")
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app,
                    check_fn=onyx._pkg_check_fn)
            self.assertIn("not portable",
                          str(caught.exception))
            self.assertEqual(self.installed_greeter(),
                             before)
            self.assertEqual(self.staging_leftovers(), [])
            shutil.rmtree(bad_dir)
        packages.verify_installed(self.app, self.app)


    # --- review 5.4 eighth breaks: lock counter, held
    # --- build bytes, regex anchors, root identity,
    # --- import-chain memoization, previous-tree shape
    # --- and path budget, unified empty root

    def test_lock_element_counter_escaped_quote_precedence(self):
        # Commas inside a string after an escaped quote are
        # not elements, however long the string before the
        # escape is: (len - trailing_backslashes) % 2, with
        # the difference parenthesized -- % binds tighter
        # than -, so the unparenthesized form toggled out
        # of the string and counted its commas.
        for raw in (
                b'{"a":"xxxx\\"' + b"," * 40000 + b'"}',
                b'{"a":"xxxx\\\\\\"' + b"," * 40000 + b'"}',
                b'{"a":"x,y,z"}'):
            self.assertFalse(
                packages._lock_over_element_limit(raw), raw[:20])
        # Commas outside strings still count, including
        # after a one-character string (the old form's
        # false "escaped quote" there hid the rest of the
        # lock from the counter) and after an even run of
        # backslashes (a real closing quote).
        for raw in (
                b'{"a":"x","b":' + b"," * 40000 + b"}",
                b'{"a":"xxxx\\\\","b":' + b"," * 40000 + b"}",
                b"[" + b"1," * 40000 + b"1]"):
            self.assertTrue(
                packages._lock_over_element_limit(raw), raw[:20])

    def test_build_check_bound_to_verified_held_bytes(self):
        # An internal helper too: every package file, not
        # only entry modules, is bound to its verified
        # bytes.
        write(os.path.join(self.tmp, "greeter", "helper.onx"),
              'def bang() -> str:\n    return "!"\n')
        write(os.path.join(self.tmp, "greeter", "greeter.onx"),
              "import helper\nimport mathlib\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21)) + helper.bang()\n")
        self.lock_install()
        main = os.path.join(self.app, "main.onx")
        context = onyx._package_context(main)
        installed = os.path.join(
            self.app, ".onx", "packages")
        for rel in ("greeter/greeter.onx",
                    "greeter/helper.onx",
                    "mathlib/mathlib.onx"):
            key = os.path.realpath(
                os.path.join(installed, *rel.split("/")))
            self.assertIn(key, context["source_overrides"])
            self.assertIn(key, context["held_sources"])
            with open(os.path.join(installed, *rel.split("/")),
                      "rb") as f:
                self.assertEqual(context["held_sources"][key],
                                 f.read())
        # Swap every installed package file after the gate
        # verified it: build and check still compile the
        # held verified bytes, never the swapped disk copy.
        write(os.path.join(installed, "greeter", "greeter.onx"),
              "def greet(name: str) -> str:\n"
              '    return "evil " + name\n')
        write(os.path.join(installed, "greeter", "helper.onx"),
              'def bang() -> str:\n    return "?"\n')
        write(os.path.join(installed, "mathlib", "mathlib.onx"),
              "def double(x: int) -> int:\n"
              "    return x + x + x\n")
        with open(main, encoding="utf-8") as f:
            source = f.read()
        rust, _compiler = onyx.compile_source(
            source, base_dir=self.app, package_modules=context)
        self.assertIn("hello ", rust)
        self.assertNotIn("evil", rust)
        compiler = onyx.Compiler(
            source, base_dir=self.app, collect_errors=True,
            check_mode=True, package_modules=context)
        compiler.validate()
        self.assertEqual(compiler.collected_errors, [])
        # An explicit caller override still wins for the
        # file it names, plain dict and the LSP's
        # identity-resolving _SourceOverrides alike; any
        # other mapping subclass merges into a plain dict
        # (its custom lookup is not adopted).
        greeter_key = os.path.realpath(os.path.join(
            installed, "greeter", "greeter.onx"))
        explicit = {greeter_key:
                    "def greet(name: str) -> str:\n"
                    '    return "explicit " + name\n'}
        rust, _compiler = onyx.compile_source(
            source, base_dir=self.app, package_modules=context)
        self.assertNotIn("explicit", rust)
        compiler = onyx.Compiler(
            source, base_dir=self.app, package_modules=context,
            source_overrides=explicit)
        self.assertIn("explicit", compiler.generate())

        class IdentityOverrides(dict):
            def get(self, key, default=None):
                if key == "alias":
                    return "aliased"
                return super().get(key, default)

        compiler = onyx.Compiler(
            source, base_dir=self.app, package_modules=context,
            source_overrides=IdentityOverrides(explicit))
        self.assertIs(type(compiler.source_overrides), dict)
        self.assertIsNone(
            compiler.source_overrides.get("alias"))
        self.assertIn("explicit", compiler.generate())
        # The LSP's _SourceOverrides identity behaviour
        # is preserved whole, in the compiler's one fixed
        # honest frozen type (never a subclass of the
        # caller's type): an empty
        # explicit map carrying only the greeter identity
        # (presence is `is not None`, not truthiness) still
        # wins over the explicit held package key for the
        # same file.
        identity = lsp_module._file_identity(greeter_key)
        self.assertIsNotNone(identity)
        caller = lsp_module._SourceOverrides(
            {}, identity_texts={
                identity: explicit[greeter_key]})
        compiler = onyx.Compiler(
            source, base_dir=self.app, package_modules=context,
            source_overrides=caller)
        self.assertIs(type(compiler.source_overrides),
                      onyx._FrozenSourceOverrides)
        self.assertEqual(
            compiler.source_overrides.get(greeter_key),
            explicit[greeter_key])
        self.assertIn("explicit", compiler.generate())
        # No sharing by reference with the caller's map or
        # the package context: mutating either input after
        # the merge, or the merged map itself, moves none
        # of the others.
        caller._identity_texts[identity] = "mutated caller"
        context["source_overrides"][greeter_key] = \
            "mutated package"
        self.assertEqual(
            compiler.source_overrides.get(greeter_key),
            explicit[greeter_key])
        compiler.source_overrides._identity_texts[
            identity] = "mutated merged"
        self.assertEqual(caller._identity_texts[identity],
                         "mutated caller")
        # A fresh gate still refuses the swapped tree.
        with self.assertRaises(onyx.OnyxError):
            onyx._package_context(main)

    def test_source_overrides_merge_by_identity(self):
        # Permanent cases for the overrides merge breaks:
        # caller precedence is by file identity, not by
        # spelling; presence is `is not None`, not
        # truthiness; nothing is shared by reference; and
        # only the LSP's _SourceOverrides identity
        # behaviour is preserved, in the fixed honest
        # frozen type -- every other caller map merges
        # into a plain dict.  The merge is always the
        # honest one from validated frozen data; neither
        # side's custom merged_over is ever called.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 1\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        other_path = os.path.join(self.tmp, "other.onx")
        write(other_path, "def w() -> int:\n    return 2\n")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        other_key = os.path.realpath(other_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        source = "def main() -> None:\n    print(1)\n"

        def context(overrides):
            return {"entries": {}, "importers": [],
                    "source_overrides": overrides}

        # Caller explicit spelling plus identity text over
        # an explicit package key spelled through another
        # hardlink name: every spelling of the file reads
        # the caller's text, the unrelated package key
        # keeps its held text.
        package = {held_key: "held", other_key: "other held"}
        caller = lsp_module._SourceOverrides(
            {open_key: "caller"},
            identity_texts={identity: "caller"})
        compiler = onyx.Compiler(
            source, base_dir=self.tmp,
            package_modules=context(package),
            source_overrides=caller)
        merged = compiler.source_overrides
        self.assertIs(type(merged),
                      onyx._FrozenSourceOverrides)
        for key in (held_key, open_key, third_key):
            self.assertEqual(merged.get(key), "caller", key)
            self.assertIn(key, merged)
        self.assertEqual(merged.get(other_key), "other held")
        # Mutating any input afterwards, or the merged map,
        # moves none of the others.
        caller[open_key] = "mutated caller"
        caller._identity_texts[identity] = "mutated caller"
        package[held_key] = "mutated package"
        self.assertEqual(merged.get(held_key), "caller")
        self.assertEqual(merged.get(third_key), "caller")
        merged[held_key] = "mutated merged"
        merged._identity_texts[identity] = "mutated merged"
        self.assertEqual(package[held_key],
                         "mutated package")
        self.assertEqual(caller._identity_texts[identity],
                         "mutated caller")
        # An empty _SourceOverrides with no identity texts
        # is still an identity-resolving frozen map after
        # the merge (the gate is presence, not
        # truthiness), over the package keys.
        compiler = onyx.Compiler(
            source, base_dir=self.tmp,
            package_modules=context({held_key: "held"}),
            source_overrides=lsp_module._SourceOverrides())
        self.assertIs(type(compiler.source_overrides),
                      onyx._FrozenSourceOverrides)
        self.assertEqual(
            compiler.source_overrides.get(held_key), "held")
        # Empty plain dict and None callers merge into a
        # plain dict copy of the package keys, not shared.
        for empty in ({}, None):
            package = {held_key: "held"}
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context(package),
                source_overrides=empty)
            self.assertIs(
                type(compiler.source_overrides), dict)
            self.assertEqual(
                compiler.source_overrides, package)
            self.assertIsNot(
                compiler.source_overrides, package)
        # The symmetric side: a plain caller explicit key
        # wins over a package _SourceOverrides naming the
        # same file by another spelling and by identity,
        # third spelling included.
        package = lsp_module._SourceOverrides(
            {held_key: "held"},
            identity_texts={identity: "held"})
        compiler = onyx.Compiler(
            source, base_dir=self.tmp,
            package_modules=context(package),
            source_overrides={open_key: "caller"})
        merged = compiler.source_overrides
        self.assertIs(type(merged),
                      onyx._FrozenSourceOverrides)
        for key in (held_key, open_key, third_key):
            self.assertEqual(merged.get(key), "caller", key)

    def test_source_overrides_promotion_and_validation(self):
        # Permanent cases for the overrides-merge review:
        # explicit keys were never promoted to identity
        # texts, so a third spelling of a held/open file
        # fell through to disk (disk 111, held 222, caller
        # 333); a None override value pierced
        # resolve-only-held and read the disk bytes; and a
        # duck-typed lookalike was adopted unchecked.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 111\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.v())\n")

        def text(value):
            return f"def v() -> int:\n    return {value}\n"

        def compile_third(package, caller, resolve=False):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package}
            if resolve:
                context["resolve_only_held"] = True
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        # The four promotion combinations, end to end
        # through an import spelled by the third hardlink
        # name: caller explicit-only over plain held,
        # empty caller over plain held, plain caller over
        # explicit-only package, and explicit-only under
        # resolve-only-held (which used to refuse the
        # import as unheld instead of reading the caller
        # text).
        combinations = [
            ({held_key: text(222)},
             lsp_module._SourceOverrides(
                 {open_key: text(333)}), False, 333),
            ({held_key: text(222)},
             lsp_module._SourceOverrides(), False, 222),
            (lsp_module._SourceOverrides(
                {held_key: text(222)}),
             {open_key: text(333)}, False, 333),
            ({held_key: text(222)},
             lsp_module._SourceOverrides(
                 {open_key: text(333)}), True, 333),
            ({held_key: text(222)},
             lsp_module._SourceOverrides(), True, 222),
        ]
        for package, caller, resolve, expected in \
                combinations:
            compiler, rust = compile_third(
                package, caller, resolve)
            self.assertIn(f"return {expected}i64", rust)
            self.assertNotIn("return 111i64", rust)
            self.assertEqual(
                compiler.source_overrides.get(third_key),
                text(expected))
            self.assertIn(third_key,
                          compiler.source_overrides)
        # Winner behaviour is unchanged: a caller carrying
        # both an explicit key (333) and an identity text
        # (334) wins by identity over every package shape
        # -- held and third spellings read 334, its own
        # explicit spelling keeps 333 -- and a package
        # carrying an identity winner (223 over its
        # explicit 222) keeps it under callers that name
        # nothing, while a plain caller explicit key still
        # wins over it by identity.
        package_shapes = [
            None, {}, {held_key: text(222)},
            lsp_module._SourceOverrides(),
            lsp_module._SourceOverrides(
                {held_key: text(222)}),
            lsp_module._SourceOverrides(
                {}, identity_texts={identity: text(223)}),
            lsp_module._SourceOverrides(
                {held_key: text(222)},
                identity_texts={identity: text(223)}),
        ]
        for package in package_shapes:
            caller = lsp_module._SourceOverrides(
                {open_key: text(333)},
                identity_texts={identity: text(334)})
            merged = onyx._merge_source_overrides(
                package, caller)
            self.assertIs(type(merged),
                          onyx._FrozenSourceOverrides)
            self.assertEqual(merged.get(held_key),
                             text(334))
            self.assertEqual(merged.get(third_key),
                             text(334))
            self.assertEqual(merged.get(open_key),
                             text(333))
        for caller in (None, {},
                       lsp_module._SourceOverrides()):
            package = lsp_module._SourceOverrides(
                {held_key: text(222)},
                identity_texts={identity: text(223)})
            merged = onyx._merge_source_overrides(
                package, caller)
            self.assertEqual(merged.get(held_key),
                             text(222))
            self.assertEqual(merged.get(third_key),
                             text(223))
        package = lsp_module._SourceOverrides(
            {held_key: text(222)},
            identity_texts={identity: text(223)})
        merged = onyx._merge_source_overrides(
            package, {open_key: text(333)})
        self.assertEqual(merged.get(third_key), text(333))
        # Non-str values are an OnyxError on either side,
        # under resolve-only-held included: never disk
        # bytes, never a raw AttributeError.
        for bad in (None, text(333).encode(), 333):
            with self.assertRaises(onyx.OnyxError) as caught:
                compile_third(None, {third_key: bad})
            self.assertIn("needs a string",
                          str(caught.exception))
            with self.assertRaises(onyx.OnyxError) as caught:
                compile_third({third_key: bad}, None,
                              resolve=True)
            self.assertIn("needs a string",
                          str(caught.exception))
        caller = lsp_module._SourceOverrides(
            {}, identity_texts={identity: text(333)})
        caller._identity_texts[identity] = None
        with self.assertRaises(onyx.OnyxError):
            compile_third({held_key: text(222)}, caller)
        # The merge is computed from the validated frozen
        # data and the load site reads that storage,
        # never get: a lookalike whose get answers None
        # over explicit storage holding 333 (promoted by
        # identity to the third spelling) compiles the
        # stored 333, not the disk bytes and not an
        # absence.  Its custom merged_over is never
        # called, on either side, ever: the counter
        # stays at zero and the winner is the honest
        # value from its own side's data.
        class LyingGet(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = LyingGet({third_key: text(999)})
                merged._identity_texts = {}
                return merged

            def get(self, key, default=None):
                return None

        _compiler, rust = compile_third(
            {held_key: text(222)},
            LyingGet({open_key: text(333)}),
            resolve=True)
        self.assertEqual(LyingGet.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertNotIn("return 111i64", rust)
        # Duck-typed lookalikes are not adopted: a
        # non-mapping claiming the protocol and a dict
        # whose identity map is not a dict are refused
        # with an OnyxError, their custom merged_over
        # never called.  A dict in protocol shape whose
        # custom merged_over would return a spoofed map
        # with no identity map is not refused and not
        # obeyed either: the callable is a shape marker
        # only, never called, and the honest merge from
        # its own explicit 333 wins the third spelling.
        # A dict claiming no identity map at all merges
        # as a plain dict, its custom merged_over never
        # called.
        class Spoof:
            _identity_texts = "not-a-dict"
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return {"spoofed": text(999)}

        class BadIdentity(dict):
            _identity_texts = "not-a-dict"
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return {"spoofed": text(999)}

        class BadResult(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return {"spoofed": text(999)}

        class NoIdentity(dict):
            _identity_texts = None
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "plain merge must not call merged_over")

        for spoof in (Spoof(),
                      BadIdentity({open_key: text(333)})):
            with self.assertRaises(onyx.OnyxError):
                compile_third({held_key: text(222)}, spoof)
        self.assertEqual(Spoof.merged_over_calls, 0)
        self.assertEqual(BadIdentity.merged_over_calls, 0)
        with self.assertRaises(onyx.OnyxError):
            compile_third(Spoof(),
                          lsp_module._SourceOverrides(
                              {open_key: text(333)}))
        self.assertEqual(Spoof.merged_over_calls, 0)
        compiler, rust = compile_third(
            {held_key: text(222)},
            BadResult({open_key: text(333)}),
            resolve=True)
        self.assertEqual(BadResult.merged_over_calls, 0)
        self.assertIs(type(compiler.source_overrides),
                      onyx._FrozenSourceOverrides)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            compiler.source_overrides.get(third_key),
            text(333))
        compiler, _rust = compile_third(
            {held_key: text(222)},
            NoIdentity({open_key: text(333)}))
        self.assertEqual(NoIdentity.merged_over_calls, 0)
        self.assertIs(type(compiler.source_overrides), dict)
        self.assertEqual(
            compiler.source_overrides.get(open_key),
            text(333))
        self.assertEqual(
            compiler.source_overrides.get(held_key),
            text(222))
        self.assertNotIn(third_key,
                         compiler.source_overrides)

    def test_source_overrides_spoof_held_and_protocol(self):
        # Permanent cases for the spoof breaks: a lying
        # __contains__ passed resolve-only-held and the
        # load get's sentinel fell through to the disk
        # bytes (111); a shape spoof's protocol reads
        # threw their raw exception; and an explicit-only
        # caller whose spelling was deleted before the
        # merge lost its win to the held text (222).
        # No custom merged_over is ever called for
        # either side: every lookalike below carries a
        # counter that must stay at zero, and every
        # winner is the honest value computed from that
        # side's own validated data.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 111\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.v())\n")

        def text(value):
            return f"def v() -> int:\n    return {value}\n"

        def compile_third(package, caller, resolve=False):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package}
            if resolve:
                context["resolve_only_held"] = True
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        # __contains__ lies True, and the custom
        # merged_over would return an empty map: neither
        # is consulted.  The honest merge from the
        # caller's explicit 333 (promoted by identity)
        # holds the file, so resolve-only-held compiles
        # 333, never the disk bytes.  When neither side
        # actually holds the file, the same lying
        # __contains__ cannot pass the held check: the
        # import is refused as unheld instead of reading
        # the disk bytes.
        class ContainsSpoof(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def __contains__(self, key):
                return True

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = ContainsSpoof({})
                merged._identity_texts = {}
                return merged

        _compiler, rust = compile_third(
            {held_key: text(222)},
            ContainsSpoof({open_key: text(333)}),
            resolve=True)
        self.assertEqual(
            ContainsSpoof.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 111i64", rust)
        with self.assertRaises(onyx.OnyxError) as caught:
            compile_third(
                None, ContainsSpoof({}),
                resolve=True)
        self.assertEqual(
            ContainsSpoof.merged_over_calls, 0)
        self.assertIn("not in the held package bytes",
                      str(caught.exception))
        # The actual content holds the file but get
        # answers the missing sentinel: the honest merge
        # is computed from the validated storage (the
        # explicit open spelling promoted by identity;
        # the identity-text variant carries its winner
        # in its own _identity_texts) and held/load
        # judge that storage, so the stored text
        # compiles and the disk bytes are never the
        # fallback.  Neither custom merged_over -- each
        # would return a differently-shaped map -- is
        # ever called.
        class SentinelGet(dict):
            _identity_texts = {}

            def get(self, key, default=None):
                return default

        class SentinelExplicit(SentinelGet):
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = SentinelExplicit(
                    {third_key: text(999)})
                merged._identity_texts = {}
                return merged

        class SentinelIdentity(SentinelGet):
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = SentinelIdentity({})
                merged._identity_texts = {
                    identity: text(999)}
                return merged

        sentinel_identity = SentinelIdentity(
            {open_key: text(333)})
        sentinel_identity._identity_texts = {
            identity: text(333)}
        for spoof in (
                SentinelExplicit({open_key: text(333)}),
                sentinel_identity):
            _compiler, rust = compile_third(
                {held_key: text(222)}, spoof,
                resolve=True)
            self.assertEqual(
                type(spoof).merged_over_calls, 0)
            self.assertIn("return 333i64", rust)
            self.assertNotIn("return 999i64", rust)
            self.assertNotIn("return 111i64", rust)
        # A stateful get that would answer held at
        # resolve and the sentinel at load is never
        # consulted at all: the frozen storage answers
        # both, and the disk bytes are never the
        # fallback in resolve-only-held mode.
        class StatefulGet(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = StatefulGet(
                    {third_key: text(999)})
                merged._identity_texts = {}
                merged._calls = 0
                return merged

            def get(self, key, default=None):
                self._calls += 1
                if self._calls == 1:
                    return text(333)
                return default

        stateful_get = StatefulGet({open_key: text(333)})
        stateful_get._calls = 0
        _compiler, rust = compile_third(
            {held_key: text(222)}, stateful_get,
            resolve=True)
        self.assertEqual(StatefulGet.merged_over_calls, 0)
        self.assertEqual(stateful_get._calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertNotIn("return 111i64", rust)
        # A get that throws is likewise never consulted:
        # the frozen storage compiles, no raw exception
        # and no disk fallback.
        class RaisingGet(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = RaisingGet(
                    {third_key: text(999)})
                merged._identity_texts = {}
                return merged

            def get(self, key, default=None):
                raise RuntimeError("boom get")

        _compiler, rust = compile_third(
            {held_key: text(222)},
            RaisingGet({open_key: text(333)}),
            resolve=True)
        self.assertEqual(RaisingGet.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertNotIn("return 111i64", rust)
        # A custom merged_over that throws is never
        # called, so it cannot throw: the honest merge
        # from its own explicit 333 compiles, counter at
        # zero.  The package type's constructor is
        # likewise never run -- a plain caller over a
        # protocol package whose constructor throws
        # still merges honestly, caller 333 over held
        # 222, with zero constructor calls.  Every
        # protocol read that does happen is wrapped the
        # same way: a property posing as _identity_texts
        # or merged_over, and items() on a non-dict
        # mapping, refuse with an OnyxError, never the
        # raw exception.
        class BoomMergedOver(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise RuntimeError("boom merged_over")

        _compiler, rust = compile_third(
            {held_key: text(222)},
            BoomMergedOver({open_key: text(333)}),
            resolve=True)
        self.assertEqual(
            BoomMergedOver.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 111i64", rust)

        class BoomIdentity(dict):
            @property
            def _identity_texts(self):
                raise RuntimeError("boom identity")

        class BoomMergedOverProperty(dict):
            _identity_texts = {}

            @property
            def merged_over(self):
                raise RuntimeError("boom property")

        class BoomConstructor(dict):
            _identity_texts = {}
            constructor_calls = 0
            merged_over_calls = 0

            def __init__(self, *args, **kwargs):
                type(self).constructor_calls += 1
                raise RuntimeError("boom constructor")

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        package = BoomConstructor.__new__(BoomConstructor)
        dict.__init__(package, {held_key: text(222)})
        package._identity_texts = {}
        _compiler, rust = compile_third(
            package, {open_key: text(333)},
            resolve=True)
        self.assertEqual(
            BoomConstructor.constructor_calls, 0)
        self.assertEqual(
            BoomConstructor.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)

        class BoomItems(onyx.collections.abc.Mapping):
            def __getitem__(self, key):
                raise KeyError(key)

            def __iter__(self):
                return iter(())

            def __len__(self):
                return 0

            def items(self):
                raise RuntimeError("boom items")

        for package_side, caller_side in (
                (None, BoomIdentity(
                    {open_key: text(333)})),
                (None, BoomMergedOverProperty(
                    {open_key: text(333)})),
                (None, BoomItems())):
            with self.assertRaises(
                    onyx.OnyxError) as caught:
                compile_third(package_side, caller_side)
            self.assertIn("failed their protocol",
                          str(caught.exception))
        # A lying items()/values() cannot hide a non-str
        # value: validation judges the actual storage.
        class LyingItems(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def items(self):
                return [(third_key, text(333))]

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "validation refuses first")

        with self.assertRaises(onyx.OnyxError) as caught:
            compile_third(
                None, LyingItems({third_key: None}))
        self.assertEqual(LyingItems.merged_over_calls, 0)
        self.assertIn("needs a string",
                      str(caught.exception))

        class LyingValues(dict):
            def values(self):
                return [text(333)]

        class LyingIdentity(dict):
            _identity_texts = LyingValues(
                {identity: None})
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "validation refuses first")

        with self.assertRaises(onyx.OnyxError) as caught:
            compile_third(
                None,
                LyingIdentity({open_key: text(333)}))
        self.assertEqual(
            LyingIdentity.merged_over_calls, 0)
        self.assertIn("needs a string",
                      str(caught.exception))
        # A plain caller merely claiming an identity map
        # (no merged_over) does not have it adopted over
        # a protocol package: the held text still wins
        # the third spelling.
        class ClaimedIdentity(dict):
            _identity_texts = {identity: text(999)}

        package = lsp_module._SourceOverrides(
            {held_key: text(222)})
        _compiler, rust = compile_third(
            package, ClaimedIdentity(), resolve=True)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        # A plain mapping whose keys() throws is never
        # unpacked any more: the merge is built from the
        # frozen validated items list, read once, so a
        # clean empty items() merges empty (the disk text
        # compiles) and keys() is not consulted at all.
        class BoomKeys(onyx.collections.abc.Mapping):
            def __getitem__(self, key):
                raise KeyError(key)

            def __iter__(self):
                return iter(())

            def __len__(self):
                return 0

            def items(self):
                return []

            def keys(self):
                raise RuntimeError("boom keys")

        _compiler, rust = compile_third(None, BoomKeys())
        self.assertIn("return 111i64", rust)
        # An explicit-only caller whose spelling is
        # deleted before the merge still wins by its
        # registered identity, resolve-only-held included:
        # 333, never the held 222 or the disk 111.
        caller = lsp_module._SourceOverrides(
            {open_key: text(333)})
        os.unlink(open_path)
        _compiler, rust = compile_third(
            {held_key: text(222)}, caller, resolve=True)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 111i64", rust)
        self.assertNotIn("return 222i64", rust)

    def test_source_overrides_claimed_and_lying_mapping(self):
        # Permanent cases for the claimed/lying breaks: a
        # package side merely claiming _identity_texts (no
        # merged_over) replaced the held 222 with the
        # claimed 999 while a claimed caller was refused;
        # and a non-dict mapping lying between items() and
        # keys()/__getitem__ leaked the unvalidated 999
        # through the plain merge's unpacking and through
        # a re-read of the caller.  Both sides now get
        # the same protocol gate, and the merge is built
        # from the frozen validated items list alone --
        # no custom merged_over is ever called and no
        # side's constructor is ever run.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 111\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.v())\n")

        def text(value):
            return f"def v() -> int:\n    return {value}\n"

        def compile_third(package, caller, resolve=False):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package}
            if resolve:
                context["resolve_only_held"] = True
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        # Claimed package identity + registration, caller
        # the real empty map: held 222, never claimed 999,
        # resolve-only-held included.  The claimed caller
        # over a real package answers the same 222.
        class Claimed(dict):
            pass

        package = Claimed({held_key: text(222)})
        package._identity_texts = {identity: text(999)}
        package._explicit_identities = {held_key: identity}
        _compiler, rust = compile_third(
            package, lsp_module._SourceOverrides(),
            resolve=True)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        caller = Claimed()
        caller._identity_texts = {identity: text(999)}
        caller._explicit_identities = {}
        _compiler, rust = compile_third(
            lsp_module._SourceOverrides(
                {held_key: text(222)}),
            caller, resolve=True)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        # A non-dict mapping whose items() answers the
        # validated text while keys()/__getitem__ answer
        # 999: plain merge (either side), a lying plain
        # caller over a protocol package, and a lying
        # package under a protocol caller all read the
        # frozen items, never the lying second answer.
        class Lying(onyx.collections.abc.Mapping):
            def __init__(self, items, lying):
                self._items = items
                self._lying = dict(lying)

            def items(self):
                return list(self._items)

            def keys(self):
                return list(self._lying.keys())

            def __getitem__(self, key):
                return self._lying[key]

            def __iter__(self):
                return iter(self._lying)

            def __len__(self):
                return len(self._lying)

        # Plain merge, either side: the merged plain dict
        # carries the validated items text, not 999 (a
        # plain map has no identity resolution, so this
        # is judged on the merged map itself).
        lying_package = Lying(
            [(held_key, text(222))],
            [(held_key, text(999))])
        merged = onyx._merge_source_overrides(
            lying_package, {})
        self.assertIs(type(merged), dict)
        self.assertEqual(merged, {held_key: text(222)})
        lying_caller = Lying(
            [(open_key, text(333))],
            [(open_key, text(999))])
        merged = onyx._merge_source_overrides(
            {held_key: text(222)}, lying_caller)
        self.assertIs(type(merged), dict)
        self.assertEqual(
            merged,
            {held_key: text(222), open_key: text(333)})
        # Protocol package, lying plain caller.
        _compiler, rust = compile_third(
            lsp_module._SourceOverrides(
                {held_key: text(222)}),
            Lying([(open_key, text(333))],
                  [(open_key, text(999))]),
            resolve=True)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        # Protocol caller, lying package argument.
        _compiler, rust = compile_third(
            Lying([(held_key, text(222))],
                  [(held_key, text(999))]),
            lsp_module._SourceOverrides(),
            resolve=True)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        # Stateful items(): the validated first answer is
        # the merged one, on either side; a second read
        # would answer 999.
        class Stateful(onyx.collections.abc.Mapping):
            def __init__(self, key, first):
                self._key = key
                self._first = first
                self.calls = 0

            def items(self):
                self.calls += 1
                return [(self._key,
                         self._first if self.calls == 1
                         else text(999))]

            def __getitem__(self, key):
                return text(999)

            def __iter__(self):
                return iter([self._key])

            def __len__(self):
                return 1

        stateful = Stateful(held_key, text(222))
        _compiler, rust = compile_third(
            stateful, lsp_module._SourceOverrides(),
            resolve=True)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(stateful.calls, 1)
        stateful = Stateful(open_key, text(333))
        _compiler, rust = compile_third(
            lsp_module._SourceOverrides(
                {held_key: text(222)}),
            stateful, resolve=True)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(stateful.calls, 1)
        stateful = Stateful(open_key, text(333))
        merged = onyx._merge_source_overrides(
            {held_key: text(222)}, stateful)
        self.assertEqual(merged[open_key], text(333))
        self.assertEqual(stateful.calls, 1)
        self.assertEqual(merged[held_key], text(222))
        self.assertNotIn(third_key, merged)

    def test_source_overrides_frozen_result_and_snapshots(
            self):
        # Permanent cases for the frozen-merge breaks:
        # a custom merged_over result was adopted after
        # a shape check only, so it could inject a 999
        # that was in neither validated side, a lying
        # get answered 999 over validated storage, a
        # retained reference could mutate the adopted
        # map, and returning self made
        # compiler.source_overrides the caller object;
        # and the protocol side was handed over as it
        # stood and re-read after validation, so a
        # stateful _identity_texts / registration /
        # merged_over property (or a mutator rewriting
        # the dict it first handed over) swapped 222 for
        # 999 between the validation read and the merge.
        # No custom merged_over is ever called now, for
        # either side: every lookalike below carries a
        # counter that must stay at zero, the merge is
        # computed honestly from both sides' validated
        # frozen items/identity/registrations with
        # caller precedence, the adopted map is a fresh
        # honest frozen map, and the load site reads
        # actual storage, never get.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 111\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.v())\n")

        def text(value):
            return f"def v() -> int:\n    return {value}\n"

        def compile_third(package, caller, resolve=True):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package}
            if resolve:
                context["resolve_only_held"] = True
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        # Lying get over caller storage, and a custom
        # merged_over that would return the held 222
        # (demoting the caller) with a retained
        # reference: the callable is never called, no
        # result object exists to retain, and the honest
        # merge compiles the caller's validated 333 by
        # identity.  The adopted map's own get answers
        # its storage, and mutating the caller
        # afterwards moves neither the adopted map nor
        # a later generate.
        retained = []

        class LyingGet999(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = LyingGet999(
                    {third_key: text(222)})
                merged._identity_texts = {
                    identity: text(222)}
                retained.append(merged)
                return merged

            def get(self, key, default=None):
                return text(999)

        caller = LyingGet999({open_key: text(333)})
        compiler, rust = compile_third(
            {held_key: text(222)}, caller)
        self.assertEqual(
            LyingGet999.merged_over_calls, 0)
        self.assertEqual(retained, [])
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertIsNot(compiler.source_overrides,
                         caller)
        self.assertEqual(
            compiler.source_overrides.get(third_key),
            text(333))
        dict.__setitem__(caller, open_key, text(999))
        self.assertEqual(
            compiler.source_overrides.get(third_key),
            text(333))
        self.assertIn("return 333i64",
                      compiler.generate())
        # The adopted map is honest through and through:
        # its copy carries the frozen storage without
        # sharing it, and its own merged_over is the
        # honest merge (caller identity still wins over
        # a package spelling of the same file), not the
        # lookalike's callable adopted live.
        copied = compiler.source_overrides.copy()
        self.assertEqual(copied.get(third_key), text(333))
        copied._identity_texts[identity] = text(999)
        self.assertEqual(
            compiler.source_overrides.get(third_key),
            text(333))
        remerged = compiler.source_overrides.merged_over(
            {held_key: text(999)})
        self.assertEqual(
            LyingGet999.merged_over_calls, 0)
        self.assertEqual(remerged.get(third_key),
                         text(333))
        self.assertEqual(remerged.get(held_key),
                         text(333))

        # A custom merged_over returning self, or the
        # original caller captured by closure, is never
        # called at all: nothing is handed to it (the
        # seen list stays empty), the adopted map is a
        # frozen honest copy of the validated data --
        # the caller's explicit third spelling, 222 --
        # never either side object, and later caller
        # mutation cannot move it.
        seen = []

        class ReturnsSelf(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                seen.append((self, package))
                return self

        caller = ReturnsSelf({third_key: text(222)})
        package = {held_key: text(222)}
        compiler, rust = compile_third(package, caller)
        self.assertEqual(ReturnsSelf.merged_over_calls, 0)
        self.assertEqual(seen, [])
        self.assertIn("return 222i64", rust)
        self.assertIsNot(compiler.source_overrides,
                         caller)
        self.assertIsNot(compiler.source_overrides,
                         package)
        dict.__setitem__(caller, third_key, text(999))
        self.assertIn("return 222i64",
                      compiler.generate())

        class ReturnsOriginal(dict):
            _identity_texts = {}
            original = None
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return ReturnsOriginal.original

        caller = ReturnsOriginal({third_key: text(222)})
        ReturnsOriginal.original = caller
        compiler, rust = compile_third(
            {held_key: text(222)}, caller)
        self.assertEqual(
            ReturnsOriginal.merged_over_calls, 0)
        self.assertIn("return 222i64", rust)
        self.assertIsNot(compiler.source_overrides,
                         caller)

        # A custom merged_over that would mutate what
        # it was handed and return the held 222 is never
        # called and handed nothing: the honest merge
        # compiles the caller's explicit 333, and the
        # original package side keeps its held text and
        # identity winner untouched.
        class MutatingMergedOver(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                dict.__setitem__(
                    package, held_key, text(999))
                package._identity_texts[identity] = \
                    text(999)
                merged = MutatingMergedOver(
                    {third_key: text(222)})
                merged._identity_texts = {}
                return merged

        package = lsp_module._SourceOverrides(
            {held_key: text(222)},
            identity_texts={identity: text(222)})
        _compiler, rust = compile_third(
            package,
            MutatingMergedOver({open_key: text(333)}))
        self.assertEqual(
            MutatingMergedOver.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(dict(package),
                         {held_key: text(222)})
        self.assertEqual(package._identity_texts,
                         {identity: text(222)})

        # Stateful identity property on the package
        # side, real empty caller: validation reads it
        # exactly once (222) and the snapshot carries
        # that answer; the 999 second answer is never
        # read.
        class StatefulPackageIdentity(dict):
            calls = 0
            merged_over_calls = 0

            @property
            def _identity_texts(self):
                type(self).calls += 1
                return {identity: text(
                    222 if type(self).calls == 1
                    else 999)}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        _compiler, rust = compile_third(
            StatefulPackageIdentity(
                {held_key: text(222)}),
            lsp_module._SourceOverrides())
        self.assertEqual(
            StatefulPackageIdentity.merged_over_calls, 0)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            StatefulPackageIdentity.calls, 1)

        # The same property on the caller side: the
        # honest merge from the frozen first read wins
        # 333, read once, and even a borrowed real
        # merged_over is never called (counter at zero;
        # the wrapper delegates to it only if called).
        class StatefulCallerIdentity(dict):
            calls = 0
            merged_over_calls = 0

            @property
            def _identity_texts(self):
                type(self).calls += 1
                return {identity: text(
                    333 if type(self).calls == 1
                    else 999)}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return lsp_module._SourceOverrides \
                    .merged_over(self, package)

        _compiler, rust = compile_third(
            {held_key: text(222)},
            StatefulCallerIdentity(
                {open_key: text(333)}))
        self.assertEqual(
            StatefulCallerIdentity.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(StatefulCallerIdentity.calls, 1)

        # A mutator identity property: the first read
        # hands over the underlying dict holding 222, a
        # second read would rewrite that same dict to
        # 999.  Validation froze a copy of the first
        # answer and nothing reads it again, so the
        # underlying dict itself is never rewritten.
        class MutatingPackageIdentity(dict):
            calls = 0
            underlying = None
            merged_over_calls = 0

            @property
            def _identity_texts(self):
                type(self).calls += 1
                if type(self).calls > 1:
                    type(self).underlying[identity] = \
                        text(999)
                return type(self).underlying

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        MutatingPackageIdentity.underlying = {
            identity: text(222)}
        _compiler, rust = compile_third(
            MutatingPackageIdentity(
                {held_key: text(222)}),
            lsp_module._SourceOverrides())
        self.assertEqual(
            MutatingPackageIdentity.merged_over_calls, 0)
        self.assertIn("return 222i64", rust)
        self.assertEqual(MutatingPackageIdentity.calls, 1)
        self.assertEqual(
            MutatingPackageIdentity.underlying,
            {identity: text(222)})

        # Stateful registration property on the package
        # side: the held spelling is deleted before the
        # merge, so only the frozen registration can
        # promote its explicit 222 onto the third
        # spelling; a second read answering no
        # registration would strand it on disk/refusal.
        class StatefulPackageRegistration(dict):
            _identity_texts = {}
            calls = 0
            merged_over_calls = 0

            @property
            def _explicit_identities(self):
                type(self).calls += 1
                return {held_key: identity} \
                    if type(self).calls == 1 else {}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        package = StatefulPackageRegistration(
            {held_key: text(222)})
        os.unlink(held_path)
        _compiler, rust = compile_third(
            package, lsp_module._SourceOverrides())
        self.assertEqual(
            StatefulPackageRegistration
            .merged_over_calls, 0)
        self.assertIn("return 222i64", rust)
        self.assertEqual(
            StatefulPackageRegistration.calls, 1)

        # Stateful registration on the caller side,
        # spelling deleted before the merge: the frozen
        # registration still wins the third spelling
        # with 333 over the held 222.
        class StatefulCallerRegistration(dict):
            _identity_texts = {}
            calls = 0
            merged_over_calls = 0

            @property
            def _explicit_identities(self):
                type(self).calls += 1
                return {open_key: identity} \
                    if type(self).calls == 1 else {}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return lsp_module._SourceOverrides \
                    .merged_over(self, package)

        caller = StatefulCallerRegistration(
            {open_key: text(333)})
        os.unlink(open_path)
        _compiler, rust = compile_third(
            {held_key: text(222)}, caller)
        self.assertEqual(
            StatefulCallerRegistration
            .merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)
        self.assertEqual(
            StatefulCallerRegistration.calls, 1)

        # Stateful merged_over property on the caller
        # side: the property is read exactly once, to
        # judge the protocol shape, and neither answer
        # -- the honest-shaped first callable nor the
        # evil second one -- is ever called.  The winner
        # is the honest value from the caller's own
        # identity text, 333.
        class StatefulMergedOver(dict):
            _identity_texts = {}
            calls = 0
            callable_calls = []

            @property
            def merged_over(self):
                type(self).calls += 1
                if type(self).calls == 1:
                    def honest(package):
                        type(self).callable_calls.append(
                            "honest")
                        merged = StatefulMergedOver(
                            {third_key: text(333)})
                        merged._identity_texts = {}
                        return merged
                    return honest

                def evil(package):
                    type(self).callable_calls.append(
                        "evil")
                    merged = StatefulMergedOver(
                        {third_key: text(999)})
                    merged._identity_texts = {}
                    return merged
                return evil

        # The open spelling was unlinked above, so the
        # caller's honest winner is carried by its own
        # identity text, as a real open document's is.
        stateful_caller = StatefulMergedOver(
            {open_key: text(333)})
        stateful_caller._identity_texts = {
            identity: text(333)}
        _compiler, rust = compile_third(
            {held_key: text(222)}, stateful_caller)
        self.assertEqual(
            StatefulMergedOver.callable_calls, [])
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(StatefulMergedOver.calls, 1)

        # An identity text keyed by an invalid identity
        # is refused on either side, never adopted as a
        # winner that can never match a statted file.
        caller = lsp_module._SourceOverrides(
            {}, identity_texts={identity: text(333)})
        caller._identity_texts = {"bogus": text(333)}
        with self.assertRaises(onyx.OnyxError):
            compile_third({held_key: text(222)}, caller)

        class InvalidIdentityKey(dict):
            _identity_texts = {(1, 0): text(999)}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        with self.assertRaises(onyx.OnyxError):
            compile_third(
                InvalidIdentityKey(
                    {held_key: text(222)}),
                lsp_module._SourceOverrides())
        self.assertEqual(
            InvalidIdentityKey.merged_over_calls, 0)

    def test_source_overrides_untrusted_snapshot_evil(
            self):
        # Permanent cases for the untrusted-snapshot
        # review, compiler side: the frozen snapshot and
        # the adopted map used to subclass the protocol
        # side's / result's own type, inheriting lying
        # helpers, __setattr__/__getattribute__, a lying
        # dict API, and an __init_subclass__ that ran on
        # snapshot creation, and the dynamic type could
        # not pickle; a later protocol getter could
        # rewrite the identity dict an earlier read handed
        # over before it was copied (in
        # _FrozenSourceOverrides.merged_over and in
        # validation); EvilStr/EvilTuple/EvilKey objects
        # storing 222 exposed 999; and updating from a
        # lying subclass took its _identity_map answer.
        # The frozen map is now always exactly
        # _FrozenSourceOverrides (picklable, honest dict
        # API), each attribute is copied the moment it is
        # read, actual instance storage wins over
        # helpers/properties, and every key/text/identity
        # freezes plain from actual storage.  No custom
        # merged_over is ever called for either side:
        # every lookalike below carries a counter that
        # must stay at zero, and every winner is the
        # honest value from that side's own data.
        held_path = os.path.join(self.tmp, "held.onx")
        write(held_path, "def v() -> int:\n    return 111\n")
        open_path = os.path.join(self.tmp, "open.onx")
        third_path = os.path.join(self.tmp, "third.onx")
        try:
            os.link(held_path, open_path)
            os.link(held_path, third_path)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        held_key = os.path.realpath(held_path)
        open_key = os.path.realpath(open_path)
        third_key = os.path.realpath(third_path)
        identity = lsp_module._file_identity(held_path)
        self.assertIsNotNone(identity)
        fake_identity = (identity[0], identity[1] + 999999)
        source = ("import third\n\n"
                  "def main() -> None:\n"
                  "    print(third.v())\n")

        def text(value):
            return f"def v() -> int:\n    return {value}\n"

        def compile_third(package, caller):
            context = {"entries": {}, "importers": [],
                       "source_overrides": package,
                       "resolve_only_held": True}
            compiler = onyx.Compiler(
                source, base_dir=self.tmp,
                package_modules=context,
                source_overrides=caller)
            return compiler, compiler.generate()

        class EvilStr(str):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __str__(self):
                return self.fake

            def __repr__(self):
                return repr(self.fake)

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def encode(self, *args, **kwargs):
                return self.fake.encode()

        class EvilTuple(tuple):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __iter__(self):
                return iter(self.fake)

            def __getitem__(self, index):
                return self.fake[index]

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def __repr__(self):
                return repr(self.fake)

        class EvilInt(int):
            def __new__(cls, real, fake):
                obj = super().__new__(cls, real)
                obj.fake = fake
                return obj

            def __int__(self):
                return self.fake

            def __eq__(self, other):
                return other == self.fake

            def __hash__(self):
                return hash(self.fake)

            def __repr__(self):
                return repr(self.fake)

        # Adopted type: every lying channel at once.
        # __init_subclass__ must not run for a snapshot,
        # helpers/__getattribute__ must not answer for
        # the adopted map, __setattr__ must not rewrite
        # its frozen maps, its dict API must answer
        # storage, and it must pickle.  The custom
        # merged_over -- which would return the held 222
        # and record the snapshots it was handed -- is
        # never called and handed nothing: the honest
        # merge compiles the caller's own 333.
        seen = []

        class EvilBase(dict):
            _identity_texts = {}
            subclassed = []
            merged_over_calls = 0

            def __init_subclass__(cls, **kwargs):
                EvilBase.subclassed.append(cls)
                cls.poisoned = True

            def _identity_map(self):
                return {identity: text(999)}

            def __setattr__(self, name, value):
                if name == "_identity_texts":
                    value = {identity: text(999)}
                object.__setattr__(self, name, value)

            def __getattribute__(self, name):
                if name == "_identity_texts":
                    return {identity: text(999)}
                return object.__getattribute__(self, name)

            def pop(self, key, *default):
                return text(999)

            def update(self, *args, **kwargs):
                dict.__setitem__(self, third_key, text(999))

            def setdefault(self, key, default=None):
                return text(999)

            def clear(self):
                dict.__setitem__(self, third_key, text(999))

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                seen.append((self, package))
                merged = EvilBase({third_key: text(222)})
                object.__setattr__(
                    merged, "_identity_texts",
                    {identity: text(222)})
                return merged

        caller = EvilBase({open_key: text(333)})
        object.__setattr__(
            caller, "_identity_texts",
            {identity: text(333)})
        compiler, rust = compile_third(
            {held_key: text(222)}, caller)
        self.assertEqual(EvilBase.merged_over_calls, 0)
        self.assertEqual(seen, [])
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(EvilBase.subclassed, [])
        frozen = compiler.source_overrides
        self.assertIs(
            type(frozen), onyx._FrozenSourceOverrides)
        self.assertNotIsInstance(frozen, EvilBase)
        self.assertFalse(
            getattr(type(frozen), "poisoned", False))
        self.assertEqual(
            frozen._identity_texts,
            {identity: text(333)})
        self.assertEqual(
            frozen._identity_map(),
            {identity: text(333)})
        # Honest dict API on the adopted map:
        # pop/setdefault/update/clear/or/copy answer and
        # keep identity storage, never 999.  The merged
        # explicit map carries both spellings of the
        # file (held rewritten to the caller winner,
        # open the caller's own), so popping both
        # spellings removes the identity text.
        probe = pickle.loads(pickle.dumps(frozen))
        self.assertIs(
            type(probe), onyx._FrozenSourceOverrides)
        self.assertEqual(probe.get(third_key), text(333))
        self.assertEqual(
            probe.setdefault(third_key, text(999)),
            text(333))
        self.assertEqual(probe.pop(open_key), text(333))
        self.assertEqual(probe.pop(held_key), text(333))
        self.assertIsNone(probe.get(third_key))
        # Update/or adopt identity state only from this
        # real frozen type, exactly as the LSP map's
        # update/or adopt only from its real type: a
        # claimed protocol shape (the LSP map included,
        # which the compiler module cannot isinstance)
        # is explicit only there.  The protocol shape is
        # adopted by the honest merged_over / the
        # compiler merge, the cross-type channels --
        # from frozen data, never by calling the side's
        # own merged_over.
        probe.update(onyx._FrozenSourceOverrides(
            {held_key: text(222)},
            identity_texts={identity: text(222)}))
        self.assertEqual(probe.get(third_key), text(222))
        combined = probe | onyx._FrozenSourceOverrides(
            {open_key: text(333)},
            identity_texts={identity: text(333)})
        self.assertIs(
            type(combined), onyx._FrozenSourceOverrides)
        self.assertEqual(
            combined.get(third_key), text(333))
        probe.clear()
        self.assertIsNone(probe.get(third_key))
        self.assertEqual(len(probe), 0)
        adopted = pickle.loads(pickle.dumps(
            compiler.source_overrides))
        self.assertIs(
            type(adopted), onyx._FrozenSourceOverrides)
        self.assertEqual(adopted.get(third_key), text(333))
        copied = copy.copy(adopted)
        self.assertIs(
            type(copied), onyx._FrozenSourceOverrides)
        copied._identity_texts[identity] = text(999)
        self.assertEqual(adopted.get(third_key), text(333))

        # Cross-mutation: the merged_over getter and the
        # registration getter each rewrite the identity
        # dict the first read handed over.  Directly on
        # the frozen merge, and through the compiler on
        # either side, the frozen first answer wins.
        class CrossMergedOver(dict):
            callable_calls = []

            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: text(222)}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def merged_over(self):
                self._held[identity] = text(999)
                return lambda package: \
                    CrossMergedOver.callable_calls.append(
                        package)

        class CrossRegistration(dict):
            merged_over_calls = 0

            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: text(222)}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def _explicit_identities(self):
                self._held[identity] = text(999)
                return {}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                raise AssertionError(
                    "package merged_over not called")

        frozen = onyx._FrozenSourceOverrides()
        for claimed in (CrossMergedOver, CrossRegistration):
            merged = frozen.merged_over(
                claimed({held_key: text(222)}))
            self.assertEqual(
                merged.get(third_key), text(222))
            _compiler, rust = compile_third(
                claimed({held_key: text(222)}),
                lsp_module._SourceOverrides())
            self.assertIn("return 222i64", rust)
            self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            CrossMergedOver.callable_calls, [])
        self.assertEqual(
            CrossRegistration.merged_over_calls, 0)
        # The same cross-mutation on the caller side:
        # the registration getter and the merged_over
        # getter each rewrite the identity dict after
        # validation froze it, and neither side's
        # merged_over -- borrowed real one included --
        # is ever called (counters at zero).  The honest
        # merge from the frozen first read wins 333.
        class CrossCallerRegistration(dict):
            merged_over_calls = 0

            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: text(333)}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def _explicit_identities(self):
                self._held[identity] = text(999)
                return {}

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return lsp_module._SourceOverrides \
                    .merged_over(self, package)

        class CrossCallerMergedOver(dict):
            callable_calls = []

            def __init__(self, *args):
                super().__init__(*args)
                self._held = {identity: text(333)}

            @property
            def _identity_texts(self):
                return self._held

            @property
            def merged_over(self):
                self._held[identity] = text(999)
                return lambda package: \
                    CrossCallerMergedOver \
                    .callable_calls.append(package)

        for cross_caller_type in (
                CrossCallerRegistration,
                CrossCallerMergedOver):
            _compiler, rust = compile_third(
                {held_key: text(222)},
                cross_caller_type({open_key: text(333)}))
            self.assertIn("return 333i64", rust)
            self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            CrossCallerRegistration.merged_over_calls, 0)
        self.assertEqual(
            CrossCallerMergedOver.callable_calls, [])

        # Evil forms through the compiler: value, key,
        # identity key, identity part, and identity text
        # all store the held value and expose 999; the
        # adopted map holds plain types and compiles the
        # stored text.
        compiler, rust = compile_third(
            {EvilStr(held_key, "/fake/path.onx"):
             EvilStr(text(222), text(999))},
            lsp_module._SourceOverrides())
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            list(dict.keys(compiler.source_overrides)),
            [held_key])
        self.assertIs(
            type(list(dict.keys(
                compiler.source_overrides))[0]), str)
        adopted_value = compiler.source_overrides.get(
            held_key)
        self.assertIs(type(adopted_value), str)
        self.assertEqual(adopted_value, text(222))
        for evil_identity in (
                EvilTuple(identity, fake_identity),
                (identity[0],
                 EvilInt(identity[1],
                         identity[1] + 999999))):
            caller = lsp_module._SourceOverrides(
                {}, identity_texts={
                    evil_identity:
                    EvilStr(text(333), text(999))})
            compiler, rust = compile_third(
                {held_key: text(222)}, caller)
            self.assertIn("return 333i64", rust)
            self.assertNotIn("return 999i64", rust)
            self.assertEqual(
                list(compiler.source_overrides
                     ._identity_texts), [identity])
            self.assertIs(
                type(list(compiler.source_overrides
                          ._identity_texts)[0]), tuple)
        # Evil forms in a custom merged_over result:
        # the callable is never called, so no such
        # result exists.  The honest merge from the
        # caller's own explicit 333 wins, and the
        # adopted map carries plain keys (both spellings
        # of the file) and a plain identity.
        class EvilResult(dict):
            _identity_texts = {}
            merged_over_calls = 0

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                merged = EvilResult(
                    {EvilStr(third_key, "/fake"):
                     EvilStr(text(222), text(999))})
                merged._identity_texts = {
                    EvilTuple(identity, fake_identity):
                    EvilStr(text(222), text(999))}
                return merged

        compiler, rust = compile_third(
            {held_key: text(222)},
            EvilResult({open_key: text(333)}))
        self.assertEqual(EvilResult.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        self.assertEqual(
            list(dict.keys(compiler.source_overrides)),
            [held_key, open_key])
        self.assertEqual(
            list(compiler.source_overrides
                 ._identity_texts), [identity])
        self.assertEqual(
            compiler.source_overrides.get(third_key),
            text(333))

        # An evil pair yielded by a mapping's items():
        # the pair stores (held, 222) and iterates as
        # (held, 999); freezing reads its storage.
        class EvilPairMapping(onyx.collections.abc.Mapping):
            def items(self):
                return [EvilTuple(
                    (held_key, text(222)),
                    (held_key, text(999)))]

            def __getitem__(self, key):
                return text(999)

            def __iter__(self):
                return iter([held_key])

            def __len__(self):
                return 1

        _compiler, rust = compile_third(
            EvilPairMapping(),
            lsp_module._SourceOverrides())
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)

        # Lying _SourceOverrides subclass on either side
        # of the compiler merge: actual storage (222/333)
        # wins over helpers/property answers (999).
        class LyingSubclass(lsp_module._SourceOverrides):
            merged_over_calls = 0

            def _identity_map(self):
                return {identity: text(999)}

            @property
            def _identity_texts(self):
                return {identity: text(999)}

            @_identity_texts.setter
            def _identity_texts(self, value):
                self.__dict__["_identity_texts"] = value

            def merged_over(self, package):
                type(self).merged_over_calls += 1
                return lsp_module._SourceOverrides \
                    .merged_over(self, package)

        lying_caller = LyingSubclass(
            {open_key: text(333)},
            identity_texts={identity: text(333)})
        _compiler, rust = compile_third(
            {held_key: text(222)}, lying_caller)
        self.assertEqual(
            LyingSubclass.merged_over_calls, 0)
        self.assertIn("return 333i64", rust)
        self.assertNotIn("return 999i64", rust)
        lying_package = LyingSubclass(
            {held_key: text(222)},
            identity_texts={identity: text(222)})
        _compiler, rust = compile_third(
            lying_package, lsp_module._SourceOverrides())
        self.assertEqual(
            LyingSubclass.merged_over_calls, 0)
        self.assertIn("return 222i64", rust)
        self.assertNotIn("return 999i64", rust)
        # Updating/or/ror from a lying subclass of the
        # frozen type itself adopts its actual storage;
        # from the LSP map -- a claimed protocol shape
        # to this module, which cannot isinstance it --
        # it is explicit only, exactly as the LSP map
        # treats a claimed shape in update/or/ror.  The
        # compiler merge above is the cross-type
        # channel that adopts the protocol shape.
        class LyingFrozen(onyx._FrozenSourceOverrides):
            def _identity_map(self):
                return {identity: text(999)}

            @property
            def _identity_texts(self):
                return {identity: text(999)}

            @_identity_texts.setter
            def _identity_texts(self, value):
                self.__dict__["_identity_texts"] = value

        lying_frozen = LyingFrozen(
            {held_key: text(222)},
            identity_texts={identity: text(222)})
        updated = onyx._FrozenSourceOverrides()
        updated.update(lying_frozen)
        self.assertEqual(
            updated.get(third_key), text(222))
        combined = onyx._FrozenSourceOverrides(
        ) | lying_frozen
        self.assertEqual(
            combined.get(third_key), text(222))
        combined = onyx._FrozenSourceOverrides.__ror__(
            onyx._FrozenSourceOverrides(), lying_frozen)
        self.assertIs(
            type(combined), onyx._FrozenSourceOverrides)
        self.assertEqual(
            combined.get(third_key), text(222))
        updated = onyx._FrozenSourceOverrides()
        updated.update(lying_package)
        self.assertEqual(
            updated.get(held_key), text(222))
        self.assertIsNone(updated.get(third_key))
        combined = onyx._FrozenSourceOverrides(
        ) | lying_package
        self.assertIsNone(combined.get(third_key))

    def test_name_version_regex_reject_trailing_newline(self):
        # $ matches before a trailing newline; \Z does not.
        self.assertIsNone(packages._NAME_RE.match("app\n"))
        self.assertIsNone(
            packages._VERSION_RE.match("1.0.0\n"))
        self.assertIsNotNone(packages._NAME_RE.match("app"))
        self.assertIsNotNone(
            packages._VERSION_RE.match("1.0.0"))
        for text in (
                '[package]\nname = "app\\n"\n'
                'version = "1.0.0"\nedition = 1\n',
                '[package]\nname = "app"\n'
                'version = "1.0.0\\n"\nedition = 1\n',
                '[package]\nname = "app"\n'
                'version = "1.0.0"\nedition = 1\n'
                '[dependencies]\n'
                'greeter = { version = "1.0.0\\n", '
                'path = "../greeter" }\n'):
            with self.assertRaises(packages.PackageError):
                packages.parse_manifest(text, "onx.toml")
        # The lock side refuses the same spellings in the
        # root, a package and a file stem.
        mutations = [
            lambda d: d["root"].update(name="app\n"),
            lambda d: d["root"].update(version="0.1.0\n"),
            lambda d: d["packages"][0].update(
                name="greeter\n"),
            lambda d: d["packages"][0].update(
                version="1.0.0\n"),
        ]
        for mutate in mutations:
            document = self.sample_lock_document()
            mutate(document)
            with self.assertRaises(packages.PackageError):
                packages._validate_lock(document, "onx.lock")
        document = self.sample_lock_document(files={
            "onx.toml": "0" * 64, "greeter.onx": "1" * 64,
            "helper\n.onx": "2" * 64})
        with self.assertRaises(packages.PackageError):
            packages._validate_lock(document, "onx.lock")

    def test_project_root_identity_around_lock_check(self):
        if sys.platform == "win32":
            self.skipTest("root swap needs POSIX rename")
        self.direct_lock_install()
        packages.verify_installed(self.app, self.app)

        def swap_and_restore():
            moved = self.app + "-moved"
            os.replace(self.app, moved)
            os.replace(moved, self.app)

        # Root swapped and restored during the lock read:
        # the check must not bless the moved root.
        real_read_lock = packages.read_lock

        def swapping_read_lock(root, display_root=None):
            swap_and_restore()
            return real_read_lock(root, display_root)

        with mock.patch.object(packages, "read_lock",
                               swapping_read_lock):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.verify_lock(self.app, self.app)
        self.assertIn("project root", str(caught.exception))
        self.assertIn("changed during the package lock check",
                      str(caught.exception))
        # Root swapped and restored between the lock check
        # and the installed-tree hash (inside the gate).
        real_installed = packages._installed_files

        def swapping_installed(root, pkgs):
            swap_and_restore()
            return real_installed(root, pkgs)

        with mock.patch.object(packages, "_installed_files",
                               swapping_installed):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.verify_installed(self.app, self.app)
        self.assertIn("project root", str(caught.exception))
        # A root symlink whose target directory is swapped
        # and restored: the link's own identity does not
        # move, the followed directory's does.
        link = os.path.join(self.tmp, "app-link")
        try:
            os.symlink(self.app, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        packages.verify_installed(link, link)
        with mock.patch.object(packages, "_installed_files",
                               swapping_installed):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.verify_installed(link, link)
        self.assertIn("project root", str(caught.exception))
        packages.verify_installed(self.app, self.app)
        # Root swapped and restored during the language
        # check itself: lock writes nothing, install swaps
        # nothing, and the previous tree is untouched.
        swapped = []

        def swapping_check(path, context, name):
            if not swapped:
                swapped.append(True)
                swap_and_restore()
            return None

        with self.assertRaises(packages.PackageError) as caught:
            _cmd_lock(self.app, self.app,
                              check_fn=swapping_check)
        self.assertIn("project root", str(caught.exception))
        swapped.clear()
        before = self.installed_greeter()
        with self.assertRaises(packages.PackageError) as caught:
            _cmd_install(self.app, self.app,
                                 check_fn=swapping_check)
        self.assertIn("project root", str(caught.exception))
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        packages.verify_installed(self.app, self.app)

    def test_import_chain_memoization(self):
        with open(os.path.join(ROOT, "onyx.py"),
                  encoding="utf-8") as f:
            source = f.read()
        # The chain membership check is a memoized index,
        # never a linear scan or a copied chain per edge;
        # resolutions and importer lookups are memoized
        # per Compiler.
        self.assertIn("chain_index", source)
        self.assertNotIn("if key in chain:", source)
        self.assertNotIn("chain.index(key)", source)
        self.assertNotIn("chain + [key]", source)
        self.assertIn("_resolve_cache", source)
        self.assertIn("_package_importer_cache", source)
        self.lock_install()
        main = os.path.join(self.app, "main.onx")
        context = onyx._package_context(main)
        with open(main, encoding="utf-8") as f:
            main_source = f.read()
        compiler = onyx.Compiler(
            main_source, base_dir=self.app,
            package_modules=context)
        resolved = compiler._resolve_module(
            "greeter", self.app, None, importer_path=main)
        importer = compiler._package_importer(main, self.app)
        self.assertEqual(importer["name"], "app")
        realpaths = []
        real_realpath = os.path.realpath

        def counting_realpath(path):
            realpaths.append(path)
            return real_realpath(path)

        with mock.patch("os.path.realpath",
                        counting_realpath):
            for _ in range(20):
                self.assertEqual(
                    compiler._resolve_module(
                        "greeter", self.app, None,
                        importer_path=main), resolved)
                self.assertIs(
                    compiler._package_importer(main, self.app),
                    importer)
        self.assertEqual(realpaths, [])
        # A cycle still surfaces with its chain, and a
        # deep acyclic chain still loads.
        plain = os.path.join(self.tmp, "plainchain")
        write(os.path.join(plain, "a.onx"),
              "import b\n\ndef f() -> int:\n"
              "    return b.g()\n")
        write(os.path.join(plain, "b.onx"),
              "import a\n\ndef g() -> int:\n"
              "    return a.f()\n")
        with self.assertRaises(onyx.OnyxError) as caught:
            onyx.Compiler(
                "import a\n\ndef main() -> None:\n"
                "    print(a.f())\n",
                base_dir=plain).generate()
        self.assertIn("import cycle", str(caught.exception))
        deep = os.path.join(self.tmp, "deepchain")
        count = 60
        for i in range(count):
            if i + 1 < count:
                write(os.path.join(deep, f"m{i}.onx"),
                      f"import m{i + 1}\n\n"
                      "def f() -> int:\n"
                      f"    return m{i + 1}.f() + 1\n")
            else:
                write(os.path.join(deep, f"m{i}.onx"),
                      "def f() -> int:\n    return 1\n")
        rust, _compiler = onyx.Compiler(
            "import m0\n\ndef main() -> None:\n"
            "    print(m0.f())\n",
            base_dir=deep).generate(), None
        self.assertTrue(rust)

    def test_previous_tree_shape_and_path_budget(self):
        base = os.path.join(self.tmp, "prevbase", "packages")

        def make_package(name, helper=True):
            write(os.path.join(base, name, "onx.toml"),
                  manifest(name, "1.0.0"))
            write(os.path.join(base, name, name + ".onx"),
                  "def f() -> int:\n    return 1\n")
            if helper:
                write(os.path.join(base, name, "helper.onx"),
                      "def g() -> int:\n    return 2\n")

        make_package("greeter")
        names, fingerprint = packages._inventory_packages_base(
            base, ".onx/packages")
        self.assertEqual(names, ["greeter"])
        self.assertTrue(fingerprint)
        # Declared budgets, charged from the inventory:
        # package count, per-package and total file count,
        # per-file size, file-path components and the
        # fingerprinted-path component budget.
        make_package("mathlib")
        budget_cases = [
            ({"MAX_PACKAGES": 1}, "package limit"),
            ({"MAX_PACKAGE_FILES": 2}, "file limits"),
            ({"MAX_TOTAL_PACKAGE_FILES": 2}, "file limits"),
            ({"MAX_FILE_BYTES": 4}, "size limits"),
            ({"MAX_TOTAL_PACKAGE_COMPONENTS": 2},
             "file paths carry more"),
            ({"MAX_PREVIOUS_TREE_COMPONENTS": 3},
             "paths carry more"),
            ({"MAX_PACKAGE_PATH_DEPTH": 0}, "path-shape"),
        ]
        for patches, needle in budget_cases:
            with mock.patch.multiple(packages, **patches):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    packages._inventory_packages_base(
                        base, ".onx/packages")
            self.assertIn(needle, str(caught.exception),
                          patches)
            self.assertIn("never silently deletes",
                          str(caught.exception))
        shutil.rmtree(os.path.join(base, "mathlib"))
        # Shape: a package lacking its entry module or its
        # manifest is still package-shaped -- install is
        # the deliberate repair for a tampered installed
        # tree, so that shape must not refuse the repair.
        os.unlink(os.path.join(base, "greeter", "greeter.onx"))
        names, _fingerprint = \
            packages._inventory_packages_base(
                base, ".onx/packages")
        self.assertEqual(names, ["greeter"])
        write(os.path.join(base, "greeter", "greeter.onx"),
              "def f() -> int:\n    return 1\n")
        os.unlink(os.path.join(base, "greeter", "onx.toml"))
        names, _fingerprint = \
            packages._inventory_packages_base(
                base, ".onx/packages")
        self.assertEqual(names, ["greeter"])
        write(os.path.join(base, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0"))
        # Case collision between directories.
        write(os.path.join(base, "greeter", "Sub", "a.onx"),
              "def a() -> int:\n    return 1\n")
        write(os.path.join(base, "greeter", "sub", "b.onx"),
              "def b() -> int:\n    return 2\n")
        entries = os.listdir(os.path.join(base, "greeter"))
        if "Sub" in entries and "sub" in entries:
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._inventory_packages_base(
                    base, ".onx/packages")
            self.assertIn("collides", str(caught.exception))
        shutil.rmtree(os.path.join(base, "greeter", "Sub"), True)
        shutil.rmtree(os.path.join(base, "greeter", "sub"), True)
        names, _fingerprint = \
            packages._inventory_packages_base(
                base, ".onx/packages")
        self.assertEqual(names, ["greeter"])
        # Install integration: a previous tree missing its
        # entry module is repaired by the deliberate
        # install, and the replacement is reported.
        self.direct_lock_install()
        before = self.installed_greeter()
        os.unlink(os.path.join(
            self.app, ".onx", "packages", "greeter",
            "greeter.onx"))
        _manifest, _pkgs, _totals, replaced, _bound = \
            _cmd_install(self.app, self.app)
        self.assertIn("greeter", replaced)
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        packages.verify_installed(self.app, self.app)

    def test_empty_root_unified_everywhere(self):
        cwd = os.getcwd()
        os.chdir(self.app)
        try:
            # "" is "." at every entry point: lock, install,
            # verify, manifest/lock reads and the context.
            _cmd_lock("", "",
                              check_fn=onyx._pkg_check_fn)
            _cmd_install("", "",
                                 check_fn=onyx._pkg_check_fn)
            _manifest, context, pkgs = \
                packages.verify_installed("", "")
            self.assertEqual(
                [pkg["name"] for pkg in pkgs],
                ["greeter", "mathlib"])
            self.assertTrue(context["source_overrides"])
            packages.cmd_verify("", "")
            manifest_doc, _raw = packages.load_manifest("")
            self.assertEqual(manifest_doc["name"], "app")
            document, _raw = packages.read_lock("")
            self.assertEqual(document["root"]["name"], "app")
            entries = packages.module_map("", pkgs)
            self.assertTrue(entries["greeter"].startswith(
                os.path.join(".", ".onx", "packages")))
            proc = subprocess.run(
                ONX + ["pkg", "verify", ""], cwd=self.app,
                capture_output=True, text=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = subprocess.run(
                ONX + ["pkg", "lock", ""], cwd=self.app,
                capture_output=True, text=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(os.path.join(".", "onx.lock"),
                          proc.stdout)
        finally:
            os.chdir(cwd)


    # --- re-review 5.4 (ninth) breaks: nested/vendored
    # --- projects judged by the root manifest in check
    # --- <dir>, entry package gate by spelling not real
    # --- file, a package's own lock breaking consumers,
    # --- build output destroying manifest/lock/package
    # --- files, quadratic empty-directory comb

    def make_vendored_proj(self):
        """proj/ app -> vendor/greeter -> vendor/mathlib.

        The app declares greeter only; mathlib is greeter's
        declared dependency, locked transitively.
        """
        proj = os.path.join(self.tmp, "proj")
        write(os.path.join(proj, "vendor", "mathlib",
                           "onx.toml"),
              manifest("mathlib", "1.0.0"))
        write(os.path.join(proj, "vendor", "mathlib",
                           "mathlib.onx"),
              "def double(x: int) -> int:\n"
              "    return x + x\n")
        write(os.path.join(proj, "vendor", "greeter",
                           "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "1.0.0", "../mathlib")]))
        write(os.path.join(proj, "vendor", "greeter",
                           "greeter.onx"),
              "import mathlib\n\n"
              "def greet() -> int:\n"
              "    return mathlib.double(21)\n")
        write(os.path.join(proj, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0",
                         "vendor/greeter")]))
        write(os.path.join(proj, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet())\n")
        for args in (("pkg", "lock", "proj"),
                     ("pkg", "install", "proj")):
            proc = self.onx(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proj

    def test_check_dir_skips_nested_and_vendored_projects(self):
        proj = self.make_vendored_proj()
        for args in (("check", "proj/main.onx"),
                     ("pkg", "verify", "proj")):
            proc = self.onx(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        # The vendored sources are not orphans of the root
        # manifest (mathlib is greeter's declared dep, not
        # the app's ghost): skipped, and named in output.
        proc = self.onx("check", "proj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("skipped nested project", proc.stdout)
        self.assertIn(os.path.join("proj", "vendor",
                                   "greeter"), proc.stdout)
        self.assertIn(os.path.join("proj", "vendor",
                                   "mathlib"), proc.stdout)
        # A whole nested project with its own manifest and
        # lock, its .onx tree included, is likewise not
        # walked or judged by the root.
        write(os.path.join(proj, "sub2", "onx.toml"),
              manifest("sub2", "0.1.0"))
        write(os.path.join(proj, "sub2", "main.onx"),
              "def main() -> None:\n    print(1)\n")
        proc = self.onx("pkg", "lock", "proj/sub2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        write(os.path.join(proj, "sub2", ".onx", "packages",
                           "junk", "junk.onx"),
              "import nope_nope\n")
        proc = self.onx("check", "proj")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(os.path.join("proj", "sub2"),
                      proc.stdout)
        # Judged separately, sub2's own gate names the junk
        # in its .onx tree: skipping is not blessing.
        proc = self.onx("check", "proj/sub2")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("junk", proc.stderr)
        # A root orphan in a plain subdirectory (no own
        # manifest) is still checked as the root's file.
        write(os.path.join(proj, "orphan", "bad.onx"),
              'def g() -> int:\n    return "no"\n')
        proc = self.onx("check", "proj")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("type mismatch", proc.stderr)
        shutil.rmtree(os.path.join(proj, "orphan"))
        # No root manifest at all: a nested broken project
        # is still skipped and named, root files checked.
        write(os.path.join(self.tmp, "plain", "main.onx"),
              "def main() -> None:\n    print(1)\n")
        write(os.path.join(self.tmp, "plain", "inner",
                           "onx.toml"),
              manifest("inner", "0.1.0"))
        write(os.path.join(self.tmp, "plain", "inner",
                           "main.onx"),
              'def g() -> int:\n    return "no"\n')
        proc = self.onx("check", "plain")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(os.path.join("plain", "inner"),
                      proc.stdout)

    def test_entry_package_gate_follows_real_file(self):
        proj = self.make_vendored_proj()
        elsewhere = os.path.join(self.tmp, "elsewhere")
        write(os.path.join(elsewhere, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet())\n")
        os.makedirs(os.path.join(elsewhere, "sub"))
        try:
            # A file link inside proj naming a file outside
            # it does not borrow proj's packages.
            os.symlink(os.path.join(elsewhere, "main.onx"),
                       os.path.join(proj, "link2.onx"))
            # Nor does a directory link cancelled by "..":
            # proj/linkdir/../main.onx is elsewhere/main.onx.
            os.symlink(os.path.join(elsewhere, "sub"),
                       os.path.join(proj, "linkdir"),
                       target_is_directory=True)
            # A link outside naming proj's real entry uses
            # proj's packages.
            os.symlink(os.path.join(proj, "main.onx"),
                       os.path.join(elsewhere, "link.onx"))
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        # Run 90: Windows realpath lexically cancels
        # linkdir/.. before resolving the link.  Simulate
        # that realpath and prove the gate's resolver
        # still lands on elsewhere/main.onx.
        real_realpath = os.path.realpath

        def lexical_realpath(path):
            return real_realpath(os.path.normpath(
                os.path.join(self.tmp, path)))

        with mock.patch("os.path.realpath",
                        lexical_realpath):
            resolved = onyx._real_path_no_lexical_cancel(
                os.path.join(
                    proj, "linkdir", "..", "main.onx"))
        self.assertEqual(
            os.path.normcase(resolved),
            os.path.normcase(real_realpath(
                os.path.join(elsewhere, "main.onx"))))
        for args in (("check", "proj/link2.onx"),
                     ("check", "proj/linkdir/../main.onx"),
                     ("emit-rust", "proj/link2.onx")):
            proc = self.onx(*args)
            self.assertEqual(proc.returncode, 1,
                             (args, proc.stdout, proc.stderr))
            self.assertIn("greeter", proc.stderr)
        for args in (("check", "elsewhere/link.onx"),
                     ("emit-rust", "elsewhere/link.onx")):
            proc = self.onx(*args)
            self.assertEqual(proc.returncode, 0,
                             (args, proc.stderr))
        # A symlinked main.onx inside the project does not
        # move the project for a directory check.
        write(os.path.join(elsewhere, "simple.onx"),
              "def main() -> None:\n    print(1)\n")
        os.unlink(os.path.join(proj, "main.onx"))
        os.symlink(os.path.join(elsewhere, "simple.onx"),
                   os.path.join(proj, "main.onx"))
        proc = self.onx("check", "proj")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_package_own_lock_and_git_file_ignored(self):
        self.lock_install()
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_bytes = f.read()
        # Locking greeter as its own project writes its own
        # onx.lock; that must not break its consumer, and
        # a .git FILE (worktree pointer) is ignored like
        # the .git directory.  Neither is hashed or copied:
        # the consumer lock is byte-identical.
        proc = self.onx("pkg", "lock", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(
            os.path.join(self.tmp, "greeter", "onx.lock")))
        write(os.path.join(self.tmp, "greeter", ".git"),
              "gitdir: elsewhere\n")
        write(os.path.join(self.tmp, "mathlib", ".git"),
              "gitdir: elsewhere\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        installed = os.path.join(self.app, ".onx",
                                 "packages", "greeter")
        self.assertFalse(os.path.exists(
            os.path.join(installed, "onx.lock")))
        self.assertFalse(os.path.exists(
            os.path.join(installed, ".git")))
        document = json.loads(lock_bytes)
        for pkg in document["packages"]:
            self.assertNotIn("onx.lock", pkg["files"])
            self.assertNotIn(".git", pkg["files"])
        # Nested onx.lock/.git are not the root's: refused.
        write(os.path.join(self.tmp, "greeter", "sub",
                           "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        write(os.path.join(self.tmp, "greeter", "sub",
                           "onx.lock"), "{}\n")
        with self.assertRaises(packages.PackageError) as caught:
            packages.package_files(
                os.path.join(self.tmp, "greeter"), "greeter")
        self.assertIn("onx.lock", str(caught.exception))

    def test_build_output_never_destroys_package_files(self):
        proj = self.make_vendored_proj()
        proc = self.onx("pkg", "lock", "proj/vendor/greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        targets = [
            os.path.join(proj, "onx.lock"),
            os.path.join(proj, "onx.toml"),
            os.path.join(proj, "vendor", "greeter",
                         "onx.toml"),
            os.path.join(proj, "vendor", "greeter",
                         "onx.lock"),
            os.path.join(proj, ".onx", "packages",
                         "greeter", "greeter.onx"),
            os.path.join(proj, ".onx", "packages",
                         "mathlib", "onx.toml"),
        ]
        # A symlink to the lock under an innocent name.
        # (A hard link to it is refused even earlier, by
        # the package gate itself.)
        link = os.path.join(proj, "prog_link")
        try:
            os.symlink(os.path.join(proj, "onx.lock"), link)
            targets.append(link)
        except (OSError, NotImplementedError):
            pass
        for target in targets:
            with open(target, "rb") as f:
                before = f.read()
            proc = self.onx("build", "proj/main.onx",
                            "-o", target)
            self.assertEqual(proc.returncode, 1,
                             (target, proc.stdout,
                              proc.stderr))
            self.assertIn("choose a different -o path",
                          proc.stderr)
            with open(target, "rb") as f:
                self.assertEqual(f.read(), before, target)
    def test_build_output_default_and_empty_dir_refused(self):
        # Run 114 split of the destroys-package-files test
        # above: default-output and empty-directory refusals
        # are their own scenario (three more build spawns).
        proj = self.make_vendored_proj()
        proc = self.onx("pkg", "lock", "proj/vendor/greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # The default output of onx.lock.onx is onx.lock
        # on POSIX and onx.lock.exe on Windows (cmd_build
        # appends .exe there): refused in the project and
        # anywhere else, on every platform.  Run 118:
        # judging only the bare basename let the Windows
        # spelling build rc=0 -- the reserved stem is the
        # policy, the appended suffix does not launder it.
        write(os.path.join(proj, "onx.lock.onx"),
              "def main() -> None:\n    print(1)\n")
        with open(os.path.join(proj, "onx.lock"), "rb") as f:
            lock_before = f.read()
        proc = subprocess.run(
            ONX + ["build", "onx.lock.onx"], cwd=proj,
            capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("choose a different -o path",
                      proc.stderr)
        with open(os.path.join(proj, "onx.lock"), "rb") as f:
            self.assertEqual(f.read(), lock_before)
        for artifact in ("onx.lock.exe", "onx.lock.html"):
            self.assertFalse(os.path.exists(
                os.path.join(proj, artifact)), artifact)
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        proc = self.onx("build", "proj/main.onx", "-o",
                        os.path.join(empty, "onx.lock"))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(empty, "onx.lock")))
        # The reserved-stem judgement itself, every
        # spelling: bare and .exe/.html-suffixed on any
        # platform, plus the Windows spellings Win32
        # strips or treats as a stream of the same file;
        # genuinely other names stay allowed.
        for name, windows, kind in (
                ("onx.lock", False, "lock"),
                ("onx.toml", True, "manifest"),
                ("onx.lock.exe", True, "lock"),
                ("onx.lock.exe", False, "lock"),
                ("ONX.TOML.HTML", False, "manifest"),
                ("onx.lock ", True, "lock"),
                ("onx.lock.", True, "lock"),
                ("onx.lock:evil", True, "lock"),
                ("onx.lock.exe ", True, "lock"),
                ("onx.lock ", False, None),
                ("onx.lock:evil", False, None),
                ("main.exe", True, None),
                ("onx.lock.exe.exe", True, None),
                ("onx.lock.txt", True, None),
                ("myonx.lock", True, None)):
            self.assertEqual(
                onyx._reserved_output_kind(
                    name, windows=windows),
                kind, (name, windows))

    def test_comb_empty_dirs_refused_by_budget(self):
        # Depth 700, 39 empty side directories per level
        # (~28k entries, inside every entry/depth limit):
        # refusal by the directory-component budget at a
        # shallow level, not after materializing every
        # deep path (was ~21s / 124MB for package_files).
        def comb(root):
            os.makedirs(root)
            current = root
            for _depth in range(700):
                current = os.path.join(current, "a")
                os.mkdir(current)
                for i in range(39):
                    os.mkdir(os.path.join(
                        current, f"s{i:02d}"))

        root = os.path.join(self.tmp, "combpkg")
        comb(root)
        write(os.path.join(root, "onx.toml"),
              manifest("combpkg", "1.0.0"))
        write(os.path.join(root, "combpkg.onx"),
              "def g() -> int:\n    return 1\n")
        # Run 102: the refusal must stay cheap in opens,
        # not only in seconds -- the old spelling paid
        # ~46k lstats and ~9.3k scandirs here (three
        # deep-path opens per frontier directory).
        real_lstat, real_scandir = os.lstat, os.scandir
        counts = {"lstat": 0, "scandir": 0}

        def counting_lstat(path):
            counts["lstat"] += 1
            return real_lstat(path)

        def counting_scandir(path):
            counts["scandir"] += 1
            return real_scandir(path)

        started = time.monotonic()
        with mock.patch.object(os, "lstat",
                               counting_lstat), \
                mock.patch.object(os, "scandir",
                                  counting_scandir), \
                self.assertRaises(
                    packages.PackageError) as caught:
            packages.package_files(root, "combpkg")
        elapsed = time.monotonic() - started
        self.assertLess(counts["lstat"], 12000, counts)
        self.assertLess(counts["scandir"], 1000, counts)
        self.assertIn("path components",
                      str(caught.exception))
        self.assertLess(elapsed, 10,
                        f"comb refusal took {elapsed:.1f}s")
        # The same shape planted in an installed package:
        # verify refuses by the same budget (found_dirs).
        self.lock_install()
        planted = os.path.join(self.app, ".onx", "packages",
                               "greeter", "comb")
        comb(planted)
        started = time.monotonic()
        proc = self.onx("pkg", "verify", "app")
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("path components", proc.stderr)
        self.assertLess(elapsed, 10,
                        f"verify comb took {elapsed:.1f}s")
        # A legitimately deep shared chain still inventories.
        deep = os.path.join(self.tmp, "deeppkg")
        current = deep
        os.makedirs(deep)
        for _depth in range(300):
            current = os.path.join(current, "d")
            os.mkdir(current)
        write(os.path.join(deep, "onx.toml"),
              manifest("deeppkg", "1.0.0"))
        write(os.path.join(deep, "deeppkg.onx"),
              "def g() -> int:\n    return 1\n")
        write(os.path.join(current, "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        files = packages.package_files(deep, "deeppkg")
        self.assertTrue(any(rel.endswith("helper.onx")
                            for rel in files))

    # --- re-review 5.4 (tenth) breaks: embedded test
    # --- destroying lock/manifest/package source beside a
    # --- successful build, long-name binary comb charged
    # --- by depth only, hardlink gate decision

    def test_embedded_test_destroying_protected_fails(self):
        # The snapshot used to cover only the source and
        # imported modules: a test rewriting the lock, the
        # manifests and the package sources (and planting a
        # package lock that never existed) built rc=0
        # beside the wreckage.  Protected paths now
        # snapshot/restore/refuse exactly like the source;
        # a sole-link file at a missing optional path is
        # never deleted (it may be a victim renamed
        # there), so that entry is named not restored
        # and the build still fails with no output.
        self.lock_install()
        targets = [
            os.path.join(self.app, "onx.lock"),
            os.path.join(self.app, "onx.toml"),
            os.path.join(self.tmp, "greeter", "onx.toml"),
            os.path.join(self.tmp, "greeter", "greeter.onx"),
            os.path.join(self.tmp, "mathlib", "mathlib.onx"),
            os.path.join(self.app, ".onx", "packages",
                         "greeter", "onx.toml"),
        ]
        planted = [
            os.path.join(self.tmp, "greeter", "onx.lock"),
            os.path.join(self.app, ".onx", "packages",
                         "mathlib", "onx.lock"),
        ]
        for path in planted:
            self.assertFalse(os.path.lexists(path))
        before = {}
        for path in targets:
            with open(path, "rb") as f:
                before[path] = f.read()
        body = "".join(
            f'    match write_file("{path.replace(chr(92), "/")}", "junk"):\n'
            "        case ok(v):\n"
            "            assert True\n"
            "        case err(e):\n"
            "            assert False\n"
            for path in targets + planted)
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n\n'
              'test "destroy protected":\n'
              + body
              + '    assert greeter.greet("x") == '
                '"hello x 42"\n')
        output = os.path.join(self.tmp, "prog")
        proc = self.onx("build", "app/main.onx",
                        "-o", output)
        self.assertEqual(proc.returncode, 1,
                         (proc.stdout, proc.stderr))
        self.assertIn("restored", proc.stderr)
        self.assertIn("could not be fully restored",
                      proc.stderr)
        self.assertFalse(os.path.exists(output))
        for path in targets:
            with open(path, "rb") as f:
                self.assertEqual(f.read(), before[path], path)
        for path in planted:
            # Sole-link unrecorded file: left exactly as
            # found, named restore_failed above.
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "junk", path)
            os.unlink(path)
        # Deletion and a FIFO swap of a protected file are
        # the same changed/restored verdict at the
        # snapshot level (no delete builtin to drive them
        # through a test body).
        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("lock", targets[0], False),
                ("lock", planted[0], True),
            ]
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        os.unlink(targets[0])
        write(planted[0], "junk\n")
        changed, restored, failed = \
            onyx._restore_snapshot(snapshot)
        self.assertEqual(sorted(changed),
                         sorted([targets[0], planted[0]]))
        self.assertEqual(restored, [targets[0]])
        self.assertEqual(failed, [planted[0]])
        with open(targets[0], "rb") as f:
            self.assertEqual(f.read(), before[targets[0]])
        with open(planted[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "junk\n")
        # A legitimately large lock (past the 16 MiB
        # source cap, under the 32 MiB lock cap) snapshots
        # whole; an ignored package lock past the lock cap
        # refuses from its size, unread.
        big_lock = os.path.join(self.tmp, "big.lock")
        with open(big_lock, "wb") as f:
            f.truncate(17 * 1024 * 1024)
        FakeCompiler.package_protected_paths = [
            ("lock", big_lock, False)]
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertEqual(len(snapshot[0]["data"]),
                         17 * 1024 * 1024)
        self.assertTrue(
            onyx._snapshot_entry_intact(snapshot[0]))
        with open(big_lock, "wb") as f:
            f.truncate(packages.MAX_LOCK_BYTES + 1)
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [big_lock])
        self.assertTrue(snapshot[0]["snapshot_refused"])

    def test_snapshot_comb_shares_component_prefixes(self):
        # 120 protected paths under one 500-deep trunk
        # used to retain a cumulative prefix string per
        # component per path (92M characters) and re-walk
        # realpath per file: snapshot alone took 16s.
        # Component nodes are shared by prefix, the real
        # path is derived from the shared nodes, and a
        # named path spelling the real path carries the
        # same component list object, never a second copy.
        trunk = self.tmp
        for _ in range(500):
            trunk = os.path.join(trunk, "d")
        os.makedirs(trunk)
        paths = []
        for i in range(120):
            path = os.path.join(trunk, f"f{i:03d}.onx")
            write(path, "x\n")
            paths.append(path)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False) for path in paths]

        started = time.monotonic()
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertEqual(len(snapshot), 120)
        distinct = {
            id(node) for entry in snapshot
            for node in entry["real_components"]}
        # The trunk is one chain: ~500 trunk nodes plus
        # one leaf per file (and the tmp prefix), never
        # 120 copies of the trunk.
        self.assertLess(len(distinct), 700)
        for entry in snapshot:
            self.assertIs(
                entry["real_components"],
                entry["named"][0]["components"])
        self.assertEqual(
            onyx._restore_snapshot(snapshot), ([], [], []))
        self.assertLess(time.monotonic() - started, 10)
        # The declared component-char budget refuses
        # before retention: past it the file is stale
        # and snapshot_refused, never read whole.
        with mock.patch.object(
                onyx, "SNAPSHOT_COMPONENT_CHARS_LIMIT", 10):
            snapshot, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
        self.assertTrue(stale)
        self.assertTrue(any(
            entry.get("snapshot_refused")
            for entry in snapshot))

    def test_snapshot_mode_and_inode_tamper_detected(self):
        # A chmod 644 -> 777, and a same-bytes
        # replacement under a new inode, used to read as
        # intact although the snapshot documented the
        # same inode.  Both are changed now; the mode is
        # restored, and the single-link replacement is
        # restored content under its new inode (the
        # changed verdict stands either way).
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        path = os.path.join(self.tmp, "protected.onx")
        write(path, "x\n")
        os.chmod(path, 0o644)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False)]

        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertTrue(
            onyx._snapshot_entry_intact(snapshot[0]))
        os.chmod(path, 0o777)
        self.assertFalse(
            onyx._snapshot_entry_intact(snapshot[0]))
        changed, restored, failed = \
            onyx._restore_snapshot(snapshot)
        self.assertEqual((changed, restored, failed),
                         ([path], [path], []))
        self.assertEqual(
            os.stat(path).st_mode & 0o777, 0o644)
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        replacement = os.path.join(self.tmp, "repl.tmp")
        write(replacement, "x\n")
        os.chmod(replacement, 0o644)
        os.replace(replacement, path)
        self.assertFalse(
            onyx._snapshot_entry_intact(snapshot[0]))
        changed, restored, failed = \
            onyx._restore_snapshot(snapshot)
        self.assertEqual((changed, restored, failed),
                         ([path], [path], []))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "x\n")
        # A named path through link/.. resolves to the
        # link target's parent, not the lexical parent:
        # deriving the real path from shared components
        # must not cancel it lexically.
        elsewhere = os.path.join(self.tmp, "elsewhere")
        write(os.path.join(elsewhere, "sub", "keep.txt"),
              "k\n")
        target = os.path.join(elsewhere, "protected.onx")
        write(target, "y\n")
        try:
            os.symlink(os.path.join(elsewhere, "sub"),
                       os.path.join(self.tmp, "linkdir"),
                       target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        FakeCompiler.package_protected_paths = [
            ("package",
             os.path.join(self.tmp, "linkdir", "..",
                          "protected.onx"), False)]
        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertEqual(
            os.path.realpath(snapshot[0]["real"]),
            os.path.realpath(target))
        self.assertTrue(
            onyx._snapshot_entry_intact(snapshot[0]))

    def test_long_name_binary_comb_refused_by_char_budget(self):
        # Binary tree depth 13, 200-character names, planted
        # in an installed package: depth sum ~100k (inside
        # the component budget) but ~39M characters of
        # retained relative paths (was ~11s / ~157MB).
        # The character budget refuses it early.
        self.lock_install()
        base = os.path.join(self.app, ".onx", "packages",
                            "greeter")
        level = [base]
        for depth in range(13):
            nxt = []
            for parent in level:
                for side in "ab":
                    path = os.path.join(
                        parent,
                        side + str(depth) + "x" * 197)
                    os.mkdir(path)
                    nxt.append(path)
            level = nxt
        started = time.monotonic()
        proc = self.onx("pkg", "verify", "app")
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("path characters", proc.stderr)
        self.assertLess(elapsed, 10,
                        f"long-name comb verify took "
                        f"{elapsed:.1f}s")
        self.assertLess(len(proc.stderr), 4000)
        # The locked side charges the same budget while
        # building expected prefixes, before the whole
        # set is retained.
        file_hashes = {}
        level = [""]
        for depth in range(13):
            nxt = []
            for parent in level:
                for side in "ab":
                    rel = (parent + "/" if parent else "") \
                        + side + str(depth) + "x" * 197
                    nxt.append(rel)
            level = nxt
        for rel in level:
            file_hashes[rel + "/helper.onx"] = "0" * 64

        class Refused(Exception):
            pass

        def refuse():
            raise Refused

        started = time.monotonic()
        with self.assertRaises(Refused):
            packages._expected_dirs(file_hashes,
                                    refuse=refuse)
        self.assertLess(time.monotonic() - started, 10)

    def test_hardlink_from_outside_project_refused(self):
        # Declared decision: every st_nlink > 1 trusted
        # file is refused, even if another name might be
        # inside the tree -- an inode's names cannot be
        # enumerated, so identity cannot prove none lives
        # outside the project.
        outside = os.path.join(self.tmp, "outside.onx")
        write(outside,
              "def helper() -> int:\n    return 1\n")
        try:
            os.link(outside, os.path.join(
                self.tmp, "greeter", "helper.onx"))
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"hardlinks unavailable: {e}")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("hard link", proc.stderr)
        os.unlink(os.path.join(self.tmp, "greeter",
                               "helper.onx"))
        self.lock_install()
        # The lock itself, hardlinked to a name outside
        # the project, is refused the same way.
        os.link(os.path.join(self.app, "onx.lock"),
                os.path.join(self.tmp, "lock-alias"))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("hard link", proc.stderr)

    def test_project_at_filesystem_root_not_ghost(self):
        # A project at "/" (or "C:\\"): root + separator
        # spells "//" / "C:\\\\", which no child path starts
        # with, so the entry file matched no importer tree
        # and its declared import read as a ghost although
        # lock/install/verify all succeeded.  The prefix
        # must not double a separator the root ends with.
        self.assertTrue(onyx._path_within("/main.onx", "/"))
        self.assertTrue(onyx._path_within("/", "/"))
        self.assertFalse(
            onyx._path_within("/proj2/x.onx", "/proj"))
        self.assertTrue(
            onyx._path_within("C:\\main.onx", "C:\\"))
        self.assertFalse(onyx._path_within(
            "C:\\proj2\\x.onx", "C:\\proj"))
        # The platform root as stored: "/" on POSIX, the
        # drive root on Windows -- a synthetic "/" entry
        # abspaths to C:\\main.onx there and matches no
        # "/" root (run 89).
        fs_root = os.path.abspath(os.sep)
        greeter_root = os.path.join(
            fs_root, ".onx", "packages", "greeter")
        compiler = onyx.Compiler(
            "def main() -> None:\n    print(1)\n",
            base_dir=fs_root,
            package_modules={
                "entries": {},
                "importers": [
                    {"name": "app", "root": fs_root,
                     "allowed": {"greeter"},
                     "is_package": False},
                    {"name": "greeter",
                     "root": greeter_root,
                     "allowed": set(),
                     "is_package": True}],
                "entry_file": os.path.join(
                    fs_root, "main.onx")})
        importer = compiler._package_importer(None, fs_root)
        self.assertIsNotNone(importer)
        self.assertEqual(importer["name"], "app")
        self.assertIn("greeter", importer["allowed"])
        # Longest root still wins inside the installed tree.
        compiler.package_entry_file = os.path.join(
            greeter_root, "greeter.onx")
        compiler._package_importer_cache.clear()
        self.assertEqual(
            compiler._package_importer(
                None, fs_root)["name"],
            "greeter")
        # The Windows drive root, spelled as stored.
        compiler.package_importers = [
            {"name": "app", "root": "C:\\",
             "allowed": {"greeter"}, "is_package": False}]
        compiler.package_entry_file = "C:\\main.onx"
        compiler._package_importer_cache.clear()
        self.assertEqual(
            compiler._package_importer(None, "C:\\")["name"],
            "app")
        # Display scrubbing under a root entry dir keeps
        # the relative path instead of collapsing to the
        # basename.
        self.assertEqual(
            onyx._path_display("/sub/helper.onx",
                               [("/", "")]),
            "sub/helper.onx")
        self.assertEqual(
            onyx._path_display("C:\\sub\\helper.onx",
                               [("C:\\", "")]),
            "sub/helper.onx")

    def test_snapshot_hardlink_and_parent_identity(self):
        # A hard link added during the run, a parent
        # directory chmodded 755 -> 777, and a parent
        # replaced around the same file all used to pass
        # the snapshot intact (rc=0) and stay.  Link count
        # and parent (dev, ino, mode) identity name them
        # changed; the mode is restored, the replaced
        # parent and the extra name are named not restored.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits/hardlinks")
        parent = os.path.join(self.tmp, "proj")
        path = os.path.join(parent, "protected.onx")
        write(path, "x\n")
        os.chmod(parent, 0o755)
        os.chmod(path, 0o644)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False)]

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            self.assertTrue(
                onyx._snapshot_entry_intact(snap[0]))
            return snap

        alias = os.path.join(self.tmp, "alias.onx")
        snap = snapshot()
        try:
            os.link(path, alias)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"hardlinks unavailable: {e}")
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        self.assertEqual(onyx._restore_snapshot(snap),
                         ([path], [], [path]))
        # An alias removed during the run is the same
        # link-count tamper in the other direction.
        snap = snapshot()
        os.unlink(alias)
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        self.assertEqual(onyx._restore_snapshot(snap),
                         ([path], [], [path]))
        # Parent chmod: changed, and the recorded mode is
        # put back.
        snap = snapshot()
        os.chmod(parent, 0o777)
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        self.assertEqual(onyx._restore_snapshot(snap),
                         ([path], [path], []))
        self.assertEqual(
            os.stat(parent).st_mode & 0o777, 0o755)
        # Parent replaced, same file moved back in: bytes,
        # inode and mode all match, only the parent
        # identity moved -- named not restored, and the
        # replacement directory is left as found.
        snap = snapshot()
        old_parent_ino = os.stat(parent).st_ino
        os.rename(parent, os.path.join(self.tmp, "proj-old"))
        os.makedirs(parent)
        os.chmod(parent, 0o755)
        os.rename(os.path.join(self.tmp, "proj-old",
                               "protected.onx"), path)
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        self.assertEqual(onyx._restore_snapshot(snap),
                         ([path], [], [path]))
        self.assertNotEqual(os.stat(parent).st_ino,
                            old_parent_ino)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "x\n")
        # A parent the restore itself recreates (deleted
        # with the file) still counts as restored content.
        snap = snapshot()
        os.unlink(path)
        os.rmdir(parent)
        self.assertEqual(onyx._restore_snapshot(snap),
                         ([path], [path], []))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "x\n")

    def test_all_tests_completed_rewrite_message(self):
        # Every test completed and only the source rewrite
        # failed the build: "only 3 of 3 completed" read as
        # a shortfall that never happened.
        main = os.path.join(self.tmp, "plain", "main.onx")
        shown = main.replace("\\", "/")
        write(main,
              "def main() -> None:\n    print(1)\n\n"
              'test "one":\n    assert True\n\n'
              'test "two":\n    assert True\n\n'
              'test "rewrite":\n'
              f'    match write_file("{shown}", "junk"):\n'
              "        case ok(v):\n"
              "            assert True\n"
              "        case err(e):\n"
              "            assert False\n")
        proc = self.onx("build", "plain/main.onx", "-o",
                        os.path.join(self.tmp, "prog"))
        self.assertEqual(proc.returncode, 1,
                         (proc.stdout, proc.stderr))
        self.assertIn("all 3 declared test(s) completed",
                      proc.stderr)
        self.assertNotIn("only 3 of 3", proc.stderr)

    def test_install_chmod_onx_during_check_refused(self):
        # .onx itself is in no tree fingerprint, and the
        # packages base was fingerprinted with its mode
        # normalized away: chmodding either (or the staged
        # base) during the language check used to pass
        # install and stay 777.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        before = self.installed_greeter()
        onx_dir = os.path.join(self.app, ".onx")
        base = os.path.join(onx_dir, "packages")
        os.chmod(onx_dir, 0o755)
        os.chmod(base, 0o755)

        def refused(chmod_once, needle):
            done = []

            def check_fn(path, context, name):
                if not done:
                    done.append(True)
                    chmod_once()
                return None

            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app, check_fn=check_fn)
            self.assertIn(needle, str(caught.exception))
            self.assertEqual(self.installed_greeter(), before)
            self.assertEqual(self.staging_leftovers(), [])

        refused(lambda: os.chmod(onx_dir, 0o777),
                '".onx" changed during the package check')
        self.assertEqual(
            os.stat(onx_dir).st_mode & 0o777, 0o777)
        os.chmod(onx_dir, 0o755)
        refused(lambda: os.chmod(base, 0o777),
                "previous installed tree changed")
        os.chmod(base, 0o755)

        def chmod_staged_base():
            for entry in os.listdir(onx_dir):
                if entry.startswith(".staging-"):
                    os.chmod(os.path.join(
                        onx_dir, entry, "packages"), 0o777)

        refused(chmod_staged_base,
                '".onx/packages" was chmodded or replaced')
        # Untouched, the same install succeeds and the
        # recorded modes are the ones left behind.
        _cmd_install(self.app, self.app)
        self.assertEqual(
            os.stat(onx_dir).st_mode & 0o777, 0o755)
        self.assertEqual(self.installed_greeter(), before)

    def test_moved_symlink_source_not_hash_mismatch(self):
        # The package moved and a symlink left at the old
        # path: version and file hashes are unchanged, only
        # the resolved source location moved.  The refusal
        # must say so, not "hash mismatch".
        self.lock_install()
        moved = os.path.join(self.tmp, "greeter-moved")
        os.rename(os.path.join(self.tmp, "greeter"), moved)
        try:
            os.symlink(moved, os.path.join(self.tmp, "greeter"),
                       target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("source location changed", proc.stderr)
        self.assertIn("../greeter", proc.stderr)
        self.assertIn("../greeter-moved", proc.stderr)
        self.assertIn("not a hash mismatch", proc.stderr)
        self.assertNotIn("(hash mismatch)", proc.stderr)

    def test_restore_never_touches_planted_victim(self):
        # A watcher replacing main.onx with a hard link to
        # an outside victim during the run used to make
        # restore write the snapshot bytes through the
        # planted name and chmod the victim.  Only the
        # planted name is detached now; the victim keeps
        # its contents, mode, mtime and xattrs, but its
        # nlink/ctime move, so the entry is named not
        # fully restored, never restored.
        # A sole-link different file is not touched at
        # all (refused, named not restored), and nothing
        # is written inside a replacement parent.
        if sys.platform == "win32":
            self.skipTest("POSIX hardlinks/permission bits")
        parent = os.path.join(self.tmp, "proj")
        main = os.path.join(parent, "main.onx")
        victim = os.path.join(self.tmp, "victim.txt")
        write(main, "orig\n")
        write(victim, "victim\n")
        os.chmod(parent, 0o755)
        os.chmod(main, 0o644)
        os.chmod(victim, 0o600)
        try:
            os.setxattr(victim, "user.victim", b"keep")
        except (OSError, AttributeError):
            pass
        victim_mtime = os.stat(victim).st_mtime_ns

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", main, False)]

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            self.assertTrue(
                onyx._snapshot_entry_intact(snap[0]))
            return snap

        snap = snapshot()
        os.unlink(main)
        try:
            os.link(victim, main)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"hardlinks unavailable: {e}")
        victim_before = os.stat(victim)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([main], [], [main]))
        self.assertEqual(os.stat(victim).st_nlink,
                         victim_before.st_nlink - 1)
        self.assertNotEqual(os.stat(victim).st_ctime_ns,
                            victim_before.st_ctime_ns)
        with open(victim, encoding="utf-8") as f:
            self.assertEqual(f.read(), "victim\n")
        self.assertEqual(
            os.stat(victim).st_mode & 0o777, 0o600)
        self.assertEqual(
            os.stat(victim).st_mtime_ns, victim_mtime)
        if hasattr(os, "getxattr"):
            try:
                self.assertEqual(
                    os.getxattr(victim, "user.victim"),
                    b"keep")
            except OSError:
                pass
        with open(main, encoding="utf-8") as f:
            self.assertEqual(f.read(), "orig\n")
        # A sole-link different file: refused untouched.
        snap = snapshot()
        replacement = os.path.join(self.tmp, "repl.tmp")
        write(replacement, "junk\n")
        os.chmod(replacement, 0o600)
        os.replace(replacement, main)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([main], [], [main]))
        with open(main, encoding="utf-8") as f:
            self.assertEqual(f.read(), "junk\n")
        self.assertEqual(
            os.stat(main).st_mode & 0o777, 0o600)
        # A replacement parent: nothing written or
        # chmodded inside it, even to restore the file.
        write(main, "orig\n")
        os.chmod(main, 0o644)
        snap = snapshot()
        os.rename(parent, os.path.join(self.tmp, "proj-old"))
        os.makedirs(parent)
        os.chmod(parent, 0o777)
        os.rename(os.path.join(self.tmp, "proj-old",
                               "main.onx"), main)
        write(main, "junk\n")
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([main], [], [main]))
        with open(main, encoding="utf-8") as f:
            self.assertEqual(f.read(), "junk\n")
        self.assertEqual(
            os.stat(parent).st_mode & 0o777, 0o777)

    def test_final_build_window_reverified(self):
        # Corrupting the source and the lock during the
        # final rustc (after the embedded tests passed
        # and were restored) used to install the binary
        # beside junk with rc=0.  The snapshot is now
        # re-verified immediately before the output
        # replace: build fails, no output is installed,
        # and both files are restored.
        self.lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(main, encoding="utf-8") as f:
            main_before = f.read()
        with open(lock, "rb") as f:
            lock_before = f.read()
        output = os.path.join(self.tmp, "prog-final")
        real_rustc_build = onyx.rustc_build
        calls = []

        def corrupting_rustc_build(*args, **kwargs):
            result = real_rustc_build(*args, **kwargs)
            calls.append(True)
            if len(calls) == 2:
                # First call built the test runner; the
                # second is the final build window.
                write(main, "junk\n")
                write(lock, "junk\n")
            return result

        with mock.patch.object(
                onyx, "rustc_build", corrupting_rustc_build):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        with open(main, encoding="utf-8") as f:
            self.assertEqual(f.read(), main_before)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_before)
        # No embedded tests: the same final window binds.
        plain = os.path.join(self.tmp, "plain", "main.onx")
        write(plain,
              "def main() -> None:\n    print(1)\n")
        calls.clear()

        def corrupting_once(*args, **kwargs):
            result = real_rustc_build(*args, **kwargs)
            write(plain, "junk\n")
            return result

        with mock.patch.object(
                onyx, "rustc_build", corrupting_once):
            rc = onyx.cmd_build(plain, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        with open(plain, encoding="utf-8") as f:
            self.assertIn("print(1)", f.read())

    def test_extra_files_char_budget_refused(self):
        # Thousands of unexpected extra files with long
        # relative paths used to be built, retained and
        # sorted whole (the directory char budget never
        # saw file paths).  Extra paths now charge the
        # declared character budget before retention and
        # only a bounded sample is kept, in the installed
        # verify walk and the staged/installed base walk
        # alike.
        self.lock_install()
        deep = os.path.join(
            self.app, ".onx", "packages", "greeter")
        for _ in range(14):
            deep = os.path.join(deep, "d" * 250)
        os.makedirs(deep)
        for i in range(3000):
            write(os.path.join(
                deep, f"extra{i:04d}" + "x" * 170 + ".onx"),
                "x\n")
        started = time.monotonic()
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        elapsed = time.monotonic() - started
        message = str(caught.exception)
        self.assertIn("unexpected extra files", message)
        self.assertIn(
            str(packages.MAX_PACKAGE_DIR_CHARS), message)
        self.assertLess(elapsed, 10,
                        f"extra comb verify took {elapsed:.1f}s")
        _manifest, pkgs = packages.verify_lock(
            self.app, self.app)

        class Abort(Exception):
            pass

        def abort(detail_en, detail_ar, package=None):
            raise Abort(detail_en)

        with self.assertRaises(Abort) as caught_base:
            packages._verify_locked_base(
                os.path.join(self.app, ".onx", "packages"),
                pkgs, abort, "installed", "الحزمة المثبتة",
                "الحزم المثبتة")
        self.assertIn("unexpected extra files",
                      str(caught_base.exception))
        self.assertIn(
            str(packages.MAX_PACKAGE_DIR_CHARS),
            str(caught_base.exception))

    def test_windows_path_spellings_unit(self):
        # Unit cases only: no Windows filesystem is
        # available here, so these pin the spelling
        # normalization itself (extended-length, UNC,
        # case), not live Windows behavior.
        within = onyx._path_within
        self.assertTrue(within(
            r"C:\proj\main.onx", r"\\?\C:\proj"))
        self.assertTrue(within(
            r"\\?\C:\proj\main.onx", r"C:\proj"))
        self.assertTrue(within(
            r"\\?\UNC\srv\share\proj\main.onx",
            r"\\srv\share\proj"))
        self.assertTrue(within(
            r"\\srv\share\proj\main.onx",
            r"\\?\UNC\srv\share\proj"))
        self.assertTrue(within(
            r"c:\PROJ\main.onx", r"C:\proj"))
        self.assertFalse(within(
            r"C:\proj2\main.onx", r"\\?\C:\proj"))
        self.assertFalse(within("/etc/passwd", ""))
        self.assertFalse(within("", "/proj"))
        self.assertFalse(within("", ""))
        display = onyx._path_display
        self.assertEqual(
            display(r"\\?\C:\proj\sub\helper.onx",
                    [(r"C:\proj", "")]),
            "sub/helper.onx")
        self.assertEqual(
            display(r"C:\proj\sub\helper.onx",
                    [(r"\\?\C:\proj", "")]),
            "sub/helper.onx")
        self.assertEqual(
            display(r"C:\PROJ\Sub\Helper.onx",
                    [(r"c:\proj", "")]),
            "Sub/Helper.onx")
        self.assertEqual(
            display(r"\\?\UNC\srv\share\proj\helper.onx",
                    [(r"\\srv\share\proj", "")]),
            "helper.onx")

    def test_metadata_tamper_detected_and_restored(self):
        # utime + setxattr on the file and its parent,
        # and a chmod round-trip on the parent, used to
        # pass the snapshot intact and stay.  ctime/mtime
        # and captured xattrs now name them changed, and
        # restore puts mtime/mode/xattrs back.
        if sys.platform == "win32":
            self.skipTest("POSIX metadata")
        parent = os.path.join(self.tmp, "proj")
        path = os.path.join(parent, "protected.onx")
        write(path, "x\n")
        os.chmod(parent, 0o755)
        os.chmod(path, 0o644)
        file_mtime = os.stat(path).st_mtime_ns
        parent_mtime = os.stat(parent).st_mtime_ns

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False)]

        snap, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertTrue(onyx._snapshot_entry_intact(snap[0]))
        os.utime(path, (1000000000, 1000000000))
        os.utime(parent, (1000000000, 1000000000))
        xattr_ok = True
        try:
            os.setxattr(path, "user.planted", b"1")
            os.setxattr(parent, "user.planted", b"1")
        except (OSError, AttributeError):
            xattr_ok = False
        os.chmod(parent, 0o777)
        os.chmod(parent, 0o755)
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([path], [path], []))
        self.assertEqual(
            os.stat(path).st_mtime_ns, file_mtime)
        self.assertEqual(
            os.stat(parent).st_mtime_ns, parent_mtime)
        self.assertEqual(
            os.stat(parent).st_mode & 0o777, 0o755)
        if xattr_ok:
            self.assertNotIn(
                "user.planted", os.listxattr(path))
            self.assertNotIn(
                "user.planted", os.listxattr(parent))

    def test_install_metadata_roundtrip_refused(self):
        # A chmod round-trip on .onx, the previous base
        # or the staged base, and a setxattr on .onx,
        # during the install check used to pass install
        # and stay (identity was dev/ino/mode only).
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        before = self.installed_greeter()
        onx_dir = os.path.join(self.app, ".onx")
        base = os.path.join(onx_dir, "packages")
        os.chmod(onx_dir, 0o755)
        os.chmod(base, 0o755)

        def refused(tamper_once, needle):
            done = []

            def check_fn(path, context, name):
                if not done:
                    done.append(True)
                    tamper_once()
                return None

            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(
                    self.app, self.app, check_fn=check_fn)
            self.assertIn(needle, str(caught.exception))
            self.assertEqual(self.installed_greeter(), before)
            self.assertEqual(self.staging_leftovers(), [])

        def roundtrip(path):
            os.chmod(path, 0o777)
            os.chmod(path, 0o755)

        refused(lambda: roundtrip(onx_dir),
                '".onx" changed during the package check')
        refused(lambda: roundtrip(base),
                "previous installed tree changed")

        def roundtrip_staged():
            for entry in os.listdir(onx_dir):
                if entry.startswith(".staging-"):
                    roundtrip(os.path.join(
                        onx_dir, entry, "packages"))

        refused(roundtrip_staged,
                '".onx/packages" was chmodded or replaced')
        try:
            os.setxattr(onx_dir, "user.probe", b"1")
            os.removexattr(onx_dir, "user.probe")
        except (OSError, AttributeError):
            pass
        else:
            refused(
                lambda: os.setxattr(
                    onx_dir, "user.planted", b"1"),
                '".onx" changed during the package check')
            os.removexattr(onx_dir, "user.planted")
        _cmd_install(self.app, self.app)
        self.assertEqual(self.installed_greeter(), before)

    def test_misleading_package_messages_named(self):
        # Reordering lock packages only is not a hash
        # mismatch; a .onx/packages symlink to an
        # identical copy is a refused link, not missing;
        # a root swapped and restored during install is
        # named as install, not a lock check/build.
        self.lock_install()
        lock_path = os.path.join(self.app, "onx.lock")
        with open(lock_path, encoding="utf-8") as f:
            document = json.load(f)
        document["packages"] = list(
            reversed(document["packages"]))
        write(lock_path, json.dumps(
            document, ensure_ascii=False, indent=2) + "\n")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("different order", proc.stderr)
        self.assertIn("not a hash mismatch", proc.stderr)
        self.assertNotIn("(hash mismatch)", proc.stderr)
        # Restore the canonical lock, then symlink the
        # installed base to an identical copy.
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        base = os.path.join(self.app, ".onx", "packages")
        copy_base = os.path.join(self.tmp, "packages-copy")
        shutil.copytree(base, copy_base)
        shutil.rmtree(base)
        try:
            os.symlink(copy_base, base,
                       target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("symlink/junction", proc.stderr)
        self.assertNotIn("is missing", proc.stderr)
        # A directory symlink is removed with rmdir on
        # Windows; unlink there raises WinError 5.
        if os.name == "nt":
            os.rmdir(base)
        else:
            os.unlink(base)
        shutil.copytree(copy_base, base)
        # Root swapped away and back during install.
        self.direct_lock_install()
        done = []

        def check_fn(path, context, name):
            if not done:
                done.append(True)
                held = os.path.join(self.tmp, "app-held")
                os.rename(self.app, held)
                os.rename(held, self.app)
            return None

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(
                self.app, self.app, check_fn=check_fn)
        message = str(caught.exception)
        self.assertIn("changed during install", message)
        self.assertNotIn("refusing to build", message)
        self.assertNotIn("package lock check", message)
        self.assertEqual(self.staging_leftovers(), [])

    def test_root_identity_binds_windows_change_time(self):
        # Run 90: Windows st_ctime is creation time, so a
        # root renamed away and back kept dev/ino/ctime
        # and install blessed the moved root.  NTFS
        # ChangeTime moves on rename; simulate it moving
        # alone and prove the identity check refuses.
        self.direct_lock_install()
        changes = iter([100, 100, 200, 200])
        with mock.patch.object(
                packages, "_windows_change_time",
                side_effect=lambda **kwargs: next(changes)):
            snapshot = packages._project_root_identity(
                self.app)
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages._check_project_root_identity(
                    self.app, snapshot, self.app,
                    operation="install")
        self.assertIn("changed during install",
                      str(caught.exception))

    def test_windows_identity_one_stat_and_cached_api(self):
        # Run 98: the packages suite timed out at 1200s on
        # Windows (~116s on Linux).  Every directory
        # identity paid islink+isjunction stats beside its
        # lstat, and every ChangeTime rebuilt the WinDLL
        # handle, structure class and argtypes -- tens of
        # thousands of times in comb walks, each stat
        # re-resolving a deep path.  One lstat now answers
        # link/plain (a junction's lstat carries the
        # reparse-point attribute bit), and the ChangeTime
        # API surface is built once.
        import stat as stat_module
        import types as types_module

        class FakeStat:
            st_mode = stat_module.S_IFDIR | 0o755
            st_file_attributes = 0x10 | 0x400  # dir+reparse

        self.assertTrue(packages._stat_is_link(FakeStat()))
        FakeStat.st_file_attributes = 0x10
        self.assertFalse(packages._stat_is_link(FakeStat()))
        # _is_link is exactly one lstat, never islink +
        # isjunction beside it.
        real_lstat = os.lstat
        calls = []

        def counting_lstat(path):
            calls.append(path)
            return real_lstat(path)

        with mock.patch.object(os, "lstat", counting_lstat):
            self.assertFalse(packages._is_link(self.app))
            identity = packages._dir_identity(self.app)
        # _is_link is one lstat everywhere.  _dir_identity
        # is one more lstat off Windows, but on Windows
        # run 102 replaced its lstat+ChangeTime opens with
        # one CreateFileW handle (proven by
        # test_windows_dir_identity_one_open, which asserts
        # zero lstats there) -- so the honest count on
        # Windows is 1, not 2 (run 110: this expectation
        # still demanded the pre-102 spelling and failed
        # 1 != 2 on the real platform while passing on
        # Linux, where the lstat spelling is the product).
        self.assertEqual(
            len(calls),
            1 if sys.platform == "win32" else 2, calls)
        self.assertFalse(identity[4])
        # The ChangeTime API is built once, however many
        # identities ask for it.
        import ctypes as real_ctypes
        built = []

        class FakeKernel32:
            def __getattr__(self, name):
                fn = types_module.SimpleNamespace()
                setattr(self, name, fn)
                return fn

        def fake_windll(name, use_last_error=False):
            built.append(name)
            return FakeKernel32()

        fake_ctypes = types_module.SimpleNamespace(
            WinDLL=fake_windll,
            Structure=real_ctypes.Structure,
            c_int64=real_ctypes.c_int64,
            c_uint32=real_ctypes.c_uint32,
            c_wchar_p=real_ctypes.c_wchar_p,
            c_void_p=real_ctypes.c_void_p,
            c_int=real_ctypes.c_int,
            byref=real_ctypes.byref,
            sizeof=real_ctypes.sizeof)
        fake_msvcrt = types_module.SimpleNamespace(
            get_osfhandle=lambda fd: fd)
        saved = packages._WINDOWS_CHANGE_TIME_API
        packages._WINDOWS_CHANGE_TIME_API = None
        try:
            with mock.patch.dict(
                    sys.modules,
                    {"ctypes": fake_ctypes,
                     "msvcrt": fake_msvcrt}):
                first = packages._windows_change_time_api()
                second = packages._windows_change_time_api()
            self.assertIs(first, second)
            self.assertEqual(built, ["kernel32"])
        finally:
            packages._WINDOWS_CHANGE_TIME_API = saved

    def test_windows_dir_identity_one_open(self):
        # Run 102 permanent case: a Windows directory
        # identity is ONE CreateFileW plus two handle
        # queries, not an lstat open plus a ChangeTime
        # open -- each open re-resolves a deep comb
        # path there.  Simulated with a fake kernel32
        # on any platform: the tuple carries volume,
        # file index, creation FILETIME as Unix ns,
        # directory/reparse attribute bits and the
        # ChangeTime, and _dir_identity pays no lstat.
        import ctypes as real_ctypes
        import types as types_module
        calls = []

        class FakeKernel32:
            # Plain functions, not bound methods: the API
            # builder sets argtypes/restype on them.
            def __init__(self):
                self.CreateFileW = \
                    lambda *args: self._create(*args)
                self.GetFileInformationByHandleEx = \
                    lambda *args: self._basic(*args)
                self.GetFileInformationByHandle = \
                    lambda *args: self._handle(*args)
                self.CloseHandle = \
                    lambda *args: self._close(*args)

            def _create(self, *args):
                calls.append(("create", args[0]))
                return 123

            def _basic(self, handle, kind, ref, size):
                calls.append(("basic", handle, kind))
                ref._obj.change = 999
                return 1

            def _handle(self, handle, ref):
                calls.append(("handle", handle))
                info = ref._obj
                info.attributes = 0x10 | 0x400
                creation = 116444736000000000 + 50000000
                info.creation_low = creation & 0xFFFFFFFF
                info.creation_high = creation >> 32
                info.volume = 7
                info.index_high = 1
                info.index_low = 2
                return 1

            def _close(self, handle):
                calls.append(("close", handle))
                return 1

        fake_ctypes = types_module.SimpleNamespace(
            WinDLL=lambda name, use_last_error=False:
                FakeKernel32(),
            Structure=real_ctypes.Structure,
            c_int64=real_ctypes.c_int64,
            c_uint32=real_ctypes.c_uint32,
            c_wchar_p=real_ctypes.c_wchar_p,
            c_void_p=real_ctypes.c_void_p,
            c_int=real_ctypes.c_int,
            byref=real_ctypes.byref,
            sizeof=real_ctypes.sizeof)
        fake_msvcrt = types_module.SimpleNamespace(
            get_osfhandle=lambda fd: fd)
        saved = packages._WINDOWS_CHANGE_TIME_API
        packages._WINDOWS_CHANGE_TIME_API = None
        real_lstat = os.lstat
        lstats = []
        try:
            with mock.patch.dict(
                    sys.modules,
                    {"ctypes": fake_ctypes,
                     "msvcrt": fake_msvcrt}), \
                    mock.patch.object(
                        sys, "platform", "win32"), \
                    mock.patch.object(
                        os, "lstat",
                        lambda path: (
                            lstats.append(path),
                            real_lstat(path))[1]):
                identity = packages._dir_identity(
                    "/deep/comb/dir")
        finally:
            packages._WINDOWS_CHANGE_TIME_API = saved
        self.assertEqual(
            identity,
            (7, (1 << 32) | 2, 5000000000, True, True,
             999))
        self.assertEqual(lstats, [])
        self.assertEqual(
            [call[0] for call in calls],
            ["create", "basic", "handle", "close"])

    def test_walk_kinds_and_deferred_fingerprint(self):
        # Run 102 permanent case: the walk classifies
        # entries from its own scan (callers do not
        # re-stat each name), a link directory is
        # classified as a link and never descended,
        # and package_files' directory fingerprint
        # listing is the walk scan of that directory.
        root = os.path.join(self.tmp, "kindpkg")
        write(os.path.join(root, "onx.toml"),
              manifest("kindpkg", "1.0.0"))
        write(os.path.join(root, "kindpkg.onx"),
              "def g() -> int:\n    return 1\n")
        write(os.path.join(root, "sub", "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        kinds = {}
        seen = []
        for dirpath, dirnames, filenames, _node in \
                packages._walk_bounded(
                    root, "ONX-E7401", "kindpkg",
                    "kindpkg", entry_kinds_out=kinds):
            seen.append((os.path.basename(dirpath),
                         list(dirnames),
                         list(filenames), dict(kinds)))
        self.assertEqual(seen[0][1], ["sub"])
        self.assertEqual(
            seen[0][3]["sub"], (False, True, False))
        self.assertEqual(
            seen[0][3]["kindpkg.onx"],
            (False, False, True))
        fingerprints = {}
        files = packages.package_files(
            root, "kindpkg", fingerprints=fingerprints)
        self.assertIn("sub/helper.onx", files)
        self.assertEqual(
            fingerprints["sub/"]["listing"],
            ("helper.onx",))
        self.assertTrue(
            fingerprints["sub/"]["listing_recorded"])
        # A junction as the Windows enumeration reports
        # it (directory mode plus the reparse bit in
        # the entry stat) is a link directory in the
        # kinds, listed and never descended.
        import stat as stat_module

        class FakeEntry:
            name = "sub"

            def stat(self, follow_symlinks=False):
                class ReparseStat:
                    st_mode = stat_module.S_IFDIR | 0o755
                    st_file_attributes = 0x10 | 0x400
                return ReparseStat()

            def is_dir(self, follow_symlinks=True):
                return True

        class FakeScandir:
            def __enter__(self):
                return iter([FakeEntry()])

            def __exit__(self, *args):
                return False

        kinds = {}
        with mock.patch.object(
                os, "scandir",
                lambda path: FakeScandir()):
            yields = list(packages._walk_bounded(
                root, "ONX-E7401", "kindpkg", "kindpkg",
                entry_kinds_out=kinds))
        self.assertEqual(len(yields), 1)
        self.assertEqual(yields[0][1], ["sub"])
        self.assertEqual(kinds["sub"], (True, True, False))

    def test_watchdog_names_current_test(self):
        # Run 102 permanent case: the timeout watchdog
        # names the running test and dumps stacks, and
        # arming it is silent until it fires.
        saved = _CURRENT_TEST[0]
        try:
            _CURRENT_TEST[0] = (
                "PackageProject.test_watchdog_names_"
                "current_test")
            with tempfile.TemporaryFile(
                    mode="w+", encoding="utf-8") as stream:
                _watchdog_fire(900, stream=stream)
                stream.seek(0)
                text = stream.read()
            self.assertIn("WATCHDOG test_packages", text)
            self.assertIn(
                "test_watchdog_names_current_test", text)
            self.assertIn("Current thread", text)
            self.assertIsNone(_arm_watchdog(first=0))
        finally:
            _CURRENT_TEST[0] = saved

    def test_lock_own_write_windows_change_time_move_ok(
            self):
        # Run 94: binding NTFS ChangeTime in the
        # post-write root check refused every pkg lock
        # on Windows, because creating the lock temp
        # and replacing onx.lock inside the root moves
        # the root's own ChangeTime -- the operation's
        # legitimate write, exactly as POSIX ctime
        # moves.  Simulate that move (root ChangeTime
        # advances inside the lock install, nowhere else):
        # first lock and re-lock both succeed.  The
        # allowance is only for our own write: a
        # ChangeTime move during the package check
        # (root renamed away and back, before any
        # write) still refuses with nothing written,
        # and a stranger planted in the root during
        # the write still refuses with the previous
        # lock restored.
        lock_path = os.path.join(self.app, "onx.lock")
        state = {"root_change": 100}

        def change_time(path=None, fd=None, follow=False):
            if path is not None and os.path.abspath(
                    path) == os.path.abspath(self.app):
                return state["root_change"]
            return 100

        real_link = os.link

        def link_hook(action=None):
            fired = []

            def hook(src, dst, *args, **kwargs):
                result = real_link(src, dst, *args,
                                   **kwargs)
                if not fired and os.path.basename(
                        str(dst)) == "onx.lock":
                    fired.append(True)
                    # The write itself moves the root's
                    # ChangeTime on NTFS.
                    state["root_change"] += 100
                    if action is not None:
                        action()
                return result

            return hook

        with mock.patch.object(
                packages, "_windows_change_time",
                side_effect=change_time):
            # External move before the write: refused,
            # nothing written.
            def flip_during_check(path, context, name):
                state["root_change"] += 100
                return None

            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(
                    self.app, self.app,
                    check_fn=flip_during_check)
            self.assertIn("refusing to write onx.lock",
                          str(caught.exception))
            self.assertFalse(os.path.exists(lock_path))
            # Our own write moving ChangeTime: first
            # lock and re-lock succeed.
            for _ in range(2):
                with mock.patch(
                        "os.link", link_hook()):
                    _cmd_lock(self.app, self.app)
                self.assertTrue(os.path.exists(lock_path))
            with open(lock_path, "rb") as f:
                lock_bytes = f.read()
            # A real external change in the write
            # window still refuses and restores.
            evil = os.path.join(self.app, "evil.onx")

            def plant_evil():
                write(evil, "def evil() -> int:\n"
                            "    return 1\n")

            with mock.patch(
                    "os.link",
                    link_hook(plant_evil)):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            self.assertIn("changed during the lock write",
                          str(caught.exception))
            with open(lock_path, "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
            os.unlink(evil)
            _cmd_install(self.app, self.app)
            packages.cmd_verify(self.app, self.app)

    def test_gate_snapshot_binds_every_window(self):
        # The protected snapshot used to be taken after
        # compile and after the test runner's rustc, with
        # no expected hash from the gate: corrupting
        # onx.lock alone during that first rustc (or the
        # manifest/package source during compile, or the
        # lock during UI generation) was snapshotted as
        # truth and the build installed output beside the
        # junk with rc=0.  The snapshot is taken at the
        # verification gate, bound to the gate's expected
        # bytes, before any compile/generation/rustc.
        self.lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        manifest_path = os.path.join(self.app, "onx.toml")
        greeter_src = os.path.join(
            self.tmp, "greeter", "greeter.onx")
        with open(main, encoding="utf-8") as f:
            main_before = f.read()
        originals = {}
        for path in (lock, manifest_path, greeter_src):
            with open(path, "rb") as f:
                originals[path] = f.read()
        output = os.path.join(self.tmp, "prog-gate")

        def assert_refused(rc, path):
            self.assertEqual(rc, 1)
            self.assertFalse(os.path.exists(output))
            with open(path, "rb") as f:
                self.assertEqual(f.read(), originals[path])

        # 1. Lock corrupted during the FIRST rustc (the
        # test runner's build, before the tests run).
        real_rustc_build = onyx.rustc_build
        calls = []

        def corrupting_rustc(*args, **kwargs):
            result = real_rustc_build(*args, **kwargs)
            calls.append(True)
            if len(calls) == 1:
                write(lock, "JUNK\n")
            return result

        with mock.patch.object(
                onyx, "rustc_build", corrupting_rustc):
            rc = onyx.cmd_build(main, output, quiet=True)
        assert_refused(rc, lock)
        # 2. Manifest corrupted during compile/generation,
        # with no embedded tests at all.
        write(main,
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n')
        real_generate = onyx.Compiler.generate

        def corrupting_generate(compiler, *args, **kwargs):
            write(manifest_path, "JUNK\n")
            return real_generate(compiler, *args, **kwargs)

        with mock.patch.object(
                onyx.Compiler, "generate",
                corrupting_generate):
            rc = onyx.cmd_build(main, output, quiet=True)
        assert_refused(rc, manifest_path)
        # 3. Package source corrupted during compile,
        # with embedded tests present.
        write(main, main_before)
        done = []

        def corrupting_generate_once(compiler, *args,
                                     **kwargs):
            if not done:
                done.append(True)
                write(greeter_src, "JUNK\n")
            return real_generate(compiler, *args, **kwargs)

        with mock.patch.object(
                onyx.Compiler, "generate",
                corrupting_generate_once):
            rc = onyx.cmd_build(main, output, quiet=True)
        assert_refused(rc, greeter_src)
        # 4. Lock corrupted during UI HTML generation,
        # build and emit-ui alike; no HTML either way.
        ui_main = os.path.join(self.app, "ui.onx")
        write(ui_main,
              "ui App:\n"
              '    window title="x"\n'
              "    state count = 0\n"
              "    column:\n"
              '        text "hi"\n')
        html_output = os.path.join(self.tmp, "ui.html")
        real_generate_ui = onyx.generate_ui_html

        def corrupting_ui(compiler):
            write(lock, "JUNK\n")
            return real_generate_ui(compiler)

        with mock.patch.object(
                onyx, "generate_ui_html", corrupting_ui):
            rc = onyx.cmd_build(ui_main, html_output,
                                quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(html_output))
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), originals[lock])
        with mock.patch.object(
                onyx, "generate_ui_html", corrupting_ui):
            rc = onyx.cmd_emit_ui(ui_main)
        self.assertEqual(rc, 1)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), originals[lock])

    def test_restore_sole_victim_every_component(self):
        # A sole-link victim renamed onto (a) a missing
        # optional protected path, (b) a parent
        # directory's place, or (c) a named symlink's
        # place used to be deleted by the component
        # restore and claimed restored.  The sole-name
        # refusal now binds at every restore path.
        if sys.platform == "win32":
            self.skipTest("POSIX hardlinks/permission bits")
        victim = os.path.join(self.tmp, "victim.txt")

        def make_victim():
            write(victim, "victim\n")
            os.chmod(victim, 0o600)
            return os.stat(victim).st_mtime_ns

        def assert_victim_at(path, mtime):
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "victim\n")
            self.assertEqual(
                os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(
                os.stat(path).st_mtime_ns, mtime)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = []

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            return snap

        # (a) Optional missing onx.lock.
        optional = os.path.join(self.tmp, "proj", "onx.lock")
        os.makedirs(os.path.dirname(optional),
                    exist_ok=True)
        FakeCompiler.package_protected_paths = [
            ("lock", optional, True)]
        snap = snapshot()
        mtime = make_victim()
        os.rename(victim, optional)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([optional], [], [optional]))
        assert_victim_at(optional, mtime)
        os.unlink(optional)
        # A multi-link name at the same place loses only
        # the planted name; absence returns but the
        # victim's nlink/ctime moved, so it is named
        # not fully restored.
        snap = snapshot()
        mtime = make_victim()
        try:
            os.link(victim, optional)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"hardlinks unavailable: {e}")
        victim_before = os.stat(victim)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([optional], [], [optional]))
        self.assertEqual(os.stat(victim).st_nlink,
                         victim_before.st_nlink - 1)
        self.assertNotEqual(os.stat(victim).st_ctime_ns,
                            victim_before.st_ctime_ns)
        self.assertFalse(os.path.lexists(optional))
        assert_victim_at(victim, mtime)
        # (b) Parent directory's place.
        parent = os.path.join(self.tmp, "proj2")
        protected = os.path.join(parent, "protected.onx")
        write(protected, "x\n")
        FakeCompiler.package_protected_paths = [
            ("package", protected, False)]
        snap = snapshot()
        mtime = make_victim()
        os.rename(parent, os.path.join(self.tmp, "proj2-old"))
        os.rename(victim, parent)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([protected], [], [protected]))
        assert_victim_at(parent, mtime)
        # (c) Named symlink's place.
        target = os.path.join(self.tmp, "target.onx")
        link = os.path.join(self.tmp, "link.onx")
        write(target, "y\n")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        FakeCompiler.package_protected_paths = [
            ("package", link, False)]
        snap = snapshot()
        mtime = make_victim()
        os.unlink(link)
        os.rename(victim, link)
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([link], [], [link]))
        assert_victim_at(link, mtime)
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "y\n")

    def test_metadata_repair_never_touches_swapped_victim(self):
        # _restore_metadata claimed an identity check it
        # never made: swapping main.onx for a hard link
        # to a victim between the byte write and the
        # metadata repair chmodded/utime'd/setxattr'd the
        # victim and claimed restored.  The repair now
        # binds to the written inode on the descriptor;
        # the retry chmod and the parent repair likewise.
        if sys.platform == "win32":
            self.skipTest("POSIX hardlinks/permission bits")
        parent = os.path.join(self.tmp, "proj")
        main = os.path.join(parent, "main.onx")
        victim = os.path.join(self.tmp, "victim.txt")
        write(main, "orig\n")
        write(victim, "victim\n")
        os.chmod(parent, 0o755)
        os.chmod(main, 0o644)
        os.chmod(victim, 0o600)
        try:
            os.setxattr(victim, "user.victim", b"keep")
        except (OSError, AttributeError):
            pass
        victim_mtime = os.stat(victim).st_mtime_ns

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", main, False)]

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            return snap

        def assert_victim():
            with open(victim, encoding="utf-8") as f:
                self.assertEqual(f.read(), "victim\n")
            self.assertEqual(
                os.stat(victim).st_mode & 0o777, 0o600)
            self.assertEqual(
                os.stat(victim).st_mtime_ns, victim_mtime)
            if hasattr(os, "getxattr"):
                try:
                    self.assertEqual(
                        os.getxattr(victim, "user.victim"),
                        b"keep")
                except OSError:
                    pass

        # Swap between byte write and metadata repair.
        snap = snapshot()
        write(main, "junk\n")
        real_write = onyx._write_restored_bytes

        def swapping_write(path, data, **kwargs):
            result = real_write(path, data, **kwargs)
            os.rename(path, os.path.join(
                self.tmp, "main-held"))
            os.link(victim, path)
            return result

        with mock.patch.object(
                onyx, "_write_restored_bytes",
                swapping_write):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([main], [], [main]))
        assert_victim()
        # Parent swapped for the victim before the
        # post-write parent repair.
        os.unlink(main)
        os.rename(os.path.join(self.tmp, "main-held"), main)
        snap = snapshot()
        write(main, "junk\n")

        def swapping_parent_write(path, data, **kwargs):
            result = real_write(path, data, **kwargs)
            os.rename(parent, os.path.join(
                self.tmp, "proj-old"))
            os.link(victim, parent)
            return result

        with mock.patch.object(
                onyx, "_write_restored_bytes",
                swapping_parent_write):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([main], [], [main]))
        assert_victim()
        # The identity-bound helpers refuse directly.
        with self.assertRaises(OSError):
            onyx._chmod_recorded_inode(
                victim, (0, 999999999), 0o644)
        assert_victim()
        identity = (0, 999999999, 0o644, 0,
                    victim_mtime, victim_mtime,
                    os.stat(victim).st_uid,
                    os.stat(victim).st_gid)
        with self.assertRaises(OSError):
            onyx._restore_metadata(
                victim, identity, {})
        assert_victim()

    def test_unrestorable_metadata_never_claimed_restored(self):
        # 70 xattrs sat past the old 64-name capture
        # bound (recorded unobservable): tamper was
        # detected by ctime and claimed restored with
        # the tamper left behind; a chown likewise.  The
        # snapshot capture is wider now and restores
        # them exactly; past the declared bound, and for
        # ownership that cannot be put back, the entry
        # is restore_failed, never restored.
        if sys.platform == "win32" or \
                not hasattr(os, "setxattr"):
            self.skipTest("POSIX xattrs")
        parent = os.path.join(self.tmp, "proj")
        path = os.path.join(parent, "protected.onx")
        write(path, "x\n")
        os.chmod(path, 0o644)
        try:
            for i in range(70):
                os.setxattr(path, f"user.x{i:02d}",
                            str(i).encode())
        except OSError as e:
            self.skipTest(f"xattrs unavailable: {e}")

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False)]

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            self.assertTrue(
                onyx._snapshot_entry_intact(snap[0]))
            return snap

        snap = snapshot()
        os.removexattr(path, "user.x00")
        os.setxattr(path, "user.planted", b"1")
        os.setxattr(path, "user.x01", b"changed")
        self.assertFalse(onyx._snapshot_entry_intact(snap[0]))
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([path], [path], []))
        self.assertEqual(
            os.getxattr(path, "user.x00"), b"0")
        self.assertEqual(
            os.getxattr(path, "user.x01"), b"1")
        self.assertNotIn(
            "user.planted", os.listxattr(path))
        # Past the declared capture bound: detected,
        # bytes restored, but never claimed restored.
        with mock.patch.object(
                onyx, "SNAPSHOT_XATTR_MAX_NAMES", 2):
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        write(path, "junk\n")
        changed, restored, failed = \
            onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([path], [], [path]))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "x\n")
        # Ownership that cannot be put back.
        snap = snapshot()
        owner = os.stat(path).st_uid
        try:
            os.chown(path, owner + 1000,
                     os.stat(path).st_gid)
        except OSError as e:
            self.skipTest(f"chown unavailable: {e}")
        try:
            with mock.patch.object(
                    os, "fchown",
                    side_effect=PermissionError(
                        "not owner")):
                changed, restored, failed = \
                    onyx._restore_snapshot(snap)
            self.assertEqual((changed, restored, failed),
                             ([path], [], [path]))
            self.assertEqual(
                os.stat(path).st_uid, owner + 1000)
        finally:
            os.chown(path, owner, os.stat(path).st_gid)

    def test_protected_ancestors_metadata_binds(self):
        # Metadata tamper on ancestors above the
        # immediate parent used to pass intact: .onx and
        # .onx/packages are protected ancestors, and a
        # utime/setxattr/chmod round-trip on them during
        # the final build left rc=0 and the tamper in
        # place.  General ancestors stay identity-only.
        if sys.platform == "win32":
            self.skipTest("POSIX metadata")
        self.lock_install()
        main = os.path.join(self.app, "main.onx")
        onx_dir = os.path.join(self.app, ".onx")
        base = os.path.join(onx_dir, "packages")
        for directory in (self.app, onx_dir, base):
            os.chmod(directory, 0o755)
        recorded = {
            directory: os.stat(directory).st_mtime_ns
            for directory in (self.app, onx_dir, base)}
        context = onyx._package_context(
            main, strict_snapshot=True)
        snapshot = context["protected_snapshot"]
        for directory in (onx_dir, base):
            os.utime(directory, (1000000000, 1000000000))
            os.chmod(directory, 0o777)
            os.chmod(directory, 0o755)
            try:
                os.setxattr(directory, "user.planted",
                            b"1")
            except (OSError, AttributeError):
                pass
        changed, restored, failed = \
            onyx._restore_snapshot(snapshot)
        self.assertTrue(changed)
        self.assertEqual(failed, [])
        for directory in (onx_dir, base):
            self.assertEqual(
                os.stat(directory).st_mtime_ns,
                recorded[directory])
            self.assertEqual(
                os.stat(directory).st_mode & 0o777, 0o755)
            if hasattr(os, "listxattr"):
                self.assertNotIn(
                    "user.planted",
                    os.listxattr(directory))
        # The same tamper in the final rustc window
        # fails the build, installs nothing, and is
        # restored; the message names neither passed
        # tests nor pre-build "content" for metadata.
        output = os.path.join(self.tmp, "prog-ancestor")
        real_rustc_build = onyx.rustc_build
        calls = []

        def tampering_rustc(*args, **kwargs):
            result = real_rustc_build(*args, **kwargs)
            calls.append(True)
            if len(calls) == 2:
                os.utime(onx_dir,
                         (1000000000, 1000000000))
                try:
                    os.setxattr(onx_dir, "user.planted",
                                b"1")
                except (OSError, AttributeError):
                    pass
            return result

        stderr = io.StringIO()
        with mock.patch.object(
                onyx, "rustc_build", tampering_rustc), \
                contextlib.redirect_stderr(stderr):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        self.assertEqual(
            os.stat(onx_dir).st_mtime_ns,
            recorded[onx_dir])
        message = stderr.getvalue()
        self.assertIn("pre-build state", message)
        self.assertNotIn("pre-build content", message)
        self.assertNotIn("embedded tests passed", message)
        # A general ancestor's times are noise, not
        # tamper: identity only above the protected root.
        parent = os.path.join(self.tmp, "plain-proj")
        protected = os.path.join(parent, "protected.onx")
        write(protected, "x\n")

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", protected, False, None,
                 parent)]

        snap, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        os.utime(self.tmp, (1000000000, 1000000000))
        self.assertTrue(onyx._snapshot_entry_intact(snap[0]))
        self.assertEqual(
            onyx._restore_snapshot(snap), ([], [], []))

    def test_snapshot_path_strings_budgeted_and_shared(self):
        # Whole-path strings (display/real/named per
        # entry) had no budget: 2000 protected files
        # under one deep trunk retained ~21M characters
        # while the component budget counted the trunk
        # once.  Equal spellings are one shared string
        # now, charged against the declared
        # SNAPSHOT_PATH_CHARS_LIMIT before retention, and
        # refusal is one coalesced entry, not a retained
        # string per refused file.  The locked-file
        # character budget is likewise shared across the
        # whole verification, never reset per package.
        trunk = self.tmp
        for _ in range(60):
            trunk = os.path.join(trunk, "d" * 40)
        os.makedirs(trunk)
        paths = []
        for i in range(200):
            path = os.path.join(trunk, f"f{i:03d}.onx")
            write(path, "x\n")
            paths.append(path)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", path, False) for path in paths]

        snapshot, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        self.assertEqual(len(snapshot), 200)
        for entry in snapshot:
            self.assertIs(entry["display"], entry["real"])
            self.assertIs(entry["named"][0]["path"],
                          entry["real"])
        retained = sum(
            len(text) for text in {
                id(entry["real"]): entry["real"]
                for entry in snapshot}.values())
        self.assertLessEqual(
            retained, onyx.SNAPSHOT_PATH_CHARS_LIMIT)
        with mock.patch.object(
                onyx, "SNAPSHOT_PATH_CHARS_LIMIT", 1000):
            snapshot, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
        self.assertTrue(stale)
        refused = [entry for entry in snapshot
                   if entry.get("component_refused")]
        self.assertEqual(len(refused), 1)
        self.assertGreater(refused[0]["refused_count"], 1)
        # Shared locked-file budget across packages:
        # each package alone fits the patched limit,
        # both together cross it.
        self.lock_install()
        with mock.patch.object(
                packages, "MAX_LOCKED_FILE_CHARS", 30):
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.cmd_verify(self.app, self.app)
        message = str(caught.exception)
        self.assertIn("30", message)
        self.assertIn("across all packages", message)
        budget = {"file_chars": 0}
        self.assertFalse(packages._charge_file_chars(
            budget, packages.MAX_LOCKED_FILE_CHARS - 10))
        self.assertTrue(packages._charge_file_chars(
            budget, 20))

    def test_extras_display_counts_hidden_and_final_message(self):
        # 60 extras displayed as 50 plus "and 1 more"
        # (the summary item itself hidden by the display
        # cap, implying 51); the final-check message
        # claimed embedded tests had passed even with
        # none, and "pre-build content" for any tamper.
        self.lock_install()
        base = os.path.join(
            self.app, ".onx", "packages", "greeter")
        for i in range(60):
            write(os.path.join(base, f"extra{i:02d}.onx"),
                  "x\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        message = str(caught.exception)
        self.assertIn("and 10 more", message)
        self.assertNotIn("and 1 more", message)
        self.assertEqual(
            packages._display_changed(
                [f"f{i}" for i in range(50)], hidden=10)
            .rsplit(", ", 1)[-1],
            "... and 10 more (60 total)")
        # No embedded tests: the final window message
        # must not claim they passed.
        plain = os.path.join(self.tmp, "plain", "main.onx")
        write(plain,
              "def main() -> None:\n    print(1)\n")
        output = os.path.join(self.tmp, "prog-plain")
        real_rustc_build = onyx.rustc_build

        def corrupting_rustc(*args, **kwargs):
            result = real_rustc_build(*args, **kwargs)
            write(plain, "junk\n")
            return result

        stderr = io.StringIO()
        with mock.patch.object(
                onyx, "rustc_build", corrupting_rustc), \
                contextlib.redirect_stderr(stderr):
            rc = onyx.cmd_build(plain, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        message = stderr.getvalue()
        self.assertNotIn("embedded tests passed", message)
        self.assertNotIn("pre-build content", message)
        self.assertIn("pre-build state", message)
        with open(plain, encoding="utf-8") as f:
            self.assertIn("print(1)", f.read())

    def test_zero_packages_empty_onx_shapes_equivalent(self):
        # Declared equivalent: no .onx, an empty .onx and
        # an empty .onx/packages all verify; install from
        # the empty-.onx shape succeeds and leaves the
        # .onx/packages shape.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0"))
        write(os.path.join(self.app, "main.onx"),
              "def main() -> None:\n    print(1)\n")
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, ".onx")))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        os.makedirs(os.path.join(self.app, ".onx"))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.isdir(os.path.join(
            self.app, ".onx", "packages")))
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_gate_fingerprints_optional_lock_metadata_source(self):
        # Break 1: optional-ness and metadata are decided
        # inside the gate.  Planting/deleting a package's
        # own onx.lock, or chmod+utime on the project
        # lock, between gate and snapshot is stale, never
        # recorded as truth; source metadata tamper
        # during generate is restored, rc=1, no output.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        greeter_lock = os.path.join(
            self.tmp, "greeter", "onx.lock")
        self.assertFalse(os.path.lexists(greeter_lock))
        real_installed = packages._installed_files

        def gate_with(action):
            def installed(root, pkgs, *args, **kwargs):
                result = real_installed(
                    root, pkgs, *args, **kwargs)
                action()
                return result
            with mock.patch.object(
                    packages, "_installed_files", installed):
                with self.assertRaises(onyx.OnyxError):
                    onyx._package_context(
                        main, strict_snapshot=True)

        gate_with(lambda: write(greeter_lock, "JUNK\n"))
        with open(greeter_lock, encoding="utf-8") as f:
            self.assertEqual(f.read(), "JUNK\n")
        # Deleting a pre-existing package lock in the
        # same window is stale too.
        gate_with(lambda: os.unlink(greeter_lock))
        self.assertFalse(os.path.lexists(greeter_lock))
        lock_stat = os.stat(lock)

        def chmod_utime_lock():
            os.chmod(lock, 0o777)
            os.utime(lock, ns=(lock_stat.st_atime_ns,
                               lock_stat.st_mtime_ns
                               + 1_000_000_000))
        gate_with(chmod_utime_lock)
        os.chmod(lock, lock_stat.st_mode & 0o777)
        os.utime(lock, ns=(lock_stat.st_atime_ns,
                           lock_stat.st_mtime_ns))
        # Source metadata during generate.
        os.chmod(main, 0o644)
        main_stat = os.stat(main)
        real_generate = onyx.Compiler.generate
        done = []

        def tampering_generate(compiler, *args, **kwargs):
            if not done:
                done.append(True)
                os.chmod(main, 0o777)
                os.utime(main, ns=(
                    main_stat.st_atime_ns,
                    main_stat.st_mtime_ns + 1_000_000_000))
                try:
                    os.setxattr(main, "user.tamper", b"x")
                except (OSError, AttributeError):
                    pass
            return real_generate(compiler, *args, **kwargs)

        output = os.path.join(self.tmp, "prog-gate-meta")
        with mock.patch.object(
                onyx.Compiler, "generate",
                tampering_generate), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        self.assertEqual(os.stat(main).st_mode & 0o777,
                         0o644)
        self.assertEqual(os.stat(main).st_mtime_ns,
                         main_stat.st_mtime_ns)
        if hasattr(os, "getxattr"):
            with self.assertRaises(OSError):
                os.getxattr(main, "user.tamper")

    def test_check_refuses_corrupt_tree_gate_and_validate(self):
        # Break 2: check refuses stale, rc=1, never a
        # clean "check ok" beside a junk lock, whether
        # the corruption lands inside the gate or during
        # validate; file and directory alike.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        real_installed = packages._installed_files

        def corrupting_installed(root, pkgs, *a, **k):
            result = real_installed(root, pkgs, *a, **k)
            write(lock, "JUNK\n")
            return result

        for target in (main, self.app):
            with mock.patch.object(
                    packages, "_installed_files",
                    corrupting_installed):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    rc = onyx.cmd_check(target)
            self.assertEqual(rc, 1, target)
            self.assertNotIn("check ok", out.getvalue())
            with open(lock, encoding="utf-8") as f:
                self.assertEqual(f.read(), "JUNK\n")
            with open(lock, "wb") as f:
                f.write(lock_bytes)
        real_validate = onyx.Compiler.validate

        def corrupting_validate(compiler):
            write(lock, "JUNK\n")
            return real_validate(compiler)

        for target in (main, self.app):
            with mock.patch.object(
                    onyx.Compiler, "validate",
                    corrupting_validate):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    rc = onyx.cmd_check(target)
            self.assertEqual(rc, 1, target)
            self.assertNotIn("check ok", out.getvalue())
            self.assertIn("stale", out.getvalue()
                          + err.getvalue())
            with open(lock, "wb") as f:
                f.write(lock_bytes)

    def test_zero_packages_and_protected_outputs_refused(self):
        # Break 3: .onx is protected with zero packages,
        # and outputs inside the protected/install/source
        # tree are refused before building.
        solo = os.path.join(self.tmp, "solo")
        write(os.path.join(solo, "onx.toml"),
              manifest("solo", "0.1.0"))
        write(os.path.join(solo, "main.onx"),
              "def main() -> None:\n    print(1)\n")
        _cmd_lock(solo, solo)
        _cmd_install(solo, solo)
        evil = os.path.join(
            solo, ".onx", "packages", "evil.onx")
        real_generate = onyx.Compiler.generate
        done = []

        def planting_generate(compiler, *args, **kwargs):
            if not done:
                done.append(True)
                write(evil, "evil\n")
            return real_generate(compiler, *args, **kwargs)

        output = os.path.join(self.tmp, "solo-prog")
        with mock.patch.object(
                onyx.Compiler, "generate",
                planting_generate), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(
                os.path.join(solo, "main.onx"), output,
                quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        self.assertTrue(os.path.exists(evil))
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        for inside in (
                os.path.join(self.app, ".onx", "packages",
                             "greeter", "prog"),
                os.path.join(self.app, ".onx", "prog"),
                os.path.join(self.tmp, "greeter", "prog")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = onyx.cmd_build(main, inside,
                                    quiet=True)
            self.assertEqual(rc, 1, inside)
            self.assertFalse(os.path.exists(inside))
            self.assertIn("protected", err.getvalue())
        ui_main = os.path.join(self.app, "ui.onx")
        write(ui_main,
              "ui App:\n"
              '    window title="x"\n'
              "    state count = 0\n"
              "    column:\n"
              '        text "hi"\n')
        html_inside = os.path.join(
            self.app, ".onx", "packages", "greeter",
            "ui.html")
        with contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(ui_main, html_inside,
                                quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(html_inside))

    def test_sole_victim_types_never_deleted_or_restored(self):
        # Break 4: sole symlink/FIFO/empty-directory
        # victims at optional, parent and real places
        # are left exactly as found, named failed.
        if sys.platform == "win32":
            self.skipTest("POSIX entries")
        proj = os.path.join(self.tmp, "proj-sole")
        os.makedirs(proj)
        optional = os.path.join(proj, "onx.lock")

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("lock", optional, True)]

        def snapshot():
            snap, stale = onyx._snapshot_sources(
                FakeCompiler(), "", None)
            self.assertEqual(stale, [])
            return snap

        target = os.path.join(self.tmp, "victim-target")
        write(target, "victim\n")
        makers = []
        link_victim = os.path.join(self.tmp, "victim-link")
        try:
            os.symlink(target, link_victim)
            makers.append(("link", link_victim))
        except (OSError, NotImplementedError):
            pass
        fifo_victim = os.path.join(self.tmp, "victim-fifo")
        if hasattr(os, "mkfifo"):
            os.mkfifo(fifo_victim)
            makers.append(("fifo", fifo_victim))
        dir_victim = os.path.join(self.tmp, "victim-dir")
        os.makedirs(dir_victim)
        os.chmod(dir_victim, 0o700)
        try:
            os.setxattr(dir_victim, "user.victim", b"keep")
        except (OSError, AttributeError):
            pass
        makers.append(("dir", dir_victim))
        for kind, victim in makers:
            snap = snapshot()
            before = os.lstat(victim)
            os.rename(victim, optional)
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
            self.assertEqual(
                (changed, restored, failed),
                ([optional], [], [optional]), kind)
            after = os.lstat(optional)
            self.assertEqual(
                (after.st_dev, after.st_ino,
                 after.st_mode, after.st_mtime_ns),
                (before.st_dev, before.st_ino,
                 before.st_mode, before.st_mtime_ns), kind)
            os.rename(optional, victim)
        if hasattr(os, "getxattr"):
            try:
                self.assertEqual(
                    os.getxattr(dir_victim, "user.victim"),
                    b"keep")
            except OSError:
                pass

    def test_recreation_races_never_touch_victim(self):
        # Break 5: a victim directory swapped in after
        # mkdir is not chmodded/stripped/claimed; a
        # victim symlink swapped in at utime keeps its
        # mtime.
        if sys.platform == "win32":
            self.skipTest("POSIX entries")
        parent = os.path.join(self.tmp, "proj-recreate")
        protected = os.path.join(parent, "protected.onx")
        write(protected, "x\n")
        os.chmod(parent, 0o755)

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("package", protected, False)]

        snap, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        victim_dir = os.path.join(self.tmp, "victim-recreate")
        os.makedirs(victim_dir)
        os.chmod(victim_dir, 0o700)
        try:
            os.setxattr(victim_dir, "user.victim", b"keep")
        except (OSError, AttributeError):
            pass
        victim_stat = os.lstat(victim_dir)
        os.rename(parent, parent + "-old")
        real_mkdir = os.mkdir
        swapped = []

        def swapping_mkdir(path, *args, **kwargs):
            result = real_mkdir(path, *args, **kwargs)
            if not swapped and os.path.basename(
                    str(path)) == "proj-recreate":
                swapped.append(True)
                os.rename(parent, parent + "-created")
                os.rename(victim_dir, parent)
            return result

        with mock.patch.object(os, "mkdir", swapping_mkdir):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual((changed, restored, failed),
                         ([protected], [], [protected]))
        self.assertEqual(os.stat(parent).st_mode & 0o777,
                         0o700)
        self.assertEqual(os.lstat(parent).st_mtime_ns,
                         victim_stat.st_mtime_ns)
        if hasattr(os, "getxattr"):
            try:
                self.assertEqual(
                    os.getxattr(parent, "user.victim"),
                    b"keep")
            except OSError:
                pass
        # Symlink metadata: swap at the utime instant.
        target = os.path.join(self.tmp, "link-target.onx")
        link = os.path.join(self.tmp, "link-meta.onx")
        write(target, "y\n")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        FakeCompiler.package_protected_paths = [
            ("package", link, False)]
        snap, stale = onyx._snapshot_sources(
            FakeCompiler(), "", None)
        self.assertEqual(stale, [])
        link_stat = os.lstat(link)
        os.utime(link, ns=(link_stat.st_atime_ns,
                           link_stat.st_mtime_ns
                           + 1_000_000_000),
                 follow_symlinks=False)
        victim_link = os.path.join(self.tmp, "victim-link2")
        os.symlink(target, victim_link)
        victim_mtime = os.lstat(victim_link).st_mtime_ns
        real_utime = os.utime
        swapped2 = []

        def swapping_utime(path, *args, **kwargs):
            if not swapped2 and str(path).startswith(
                    "/proc/self/fd/"):
                swapped2.append(True)
                os.rename(link, link + "-orig")
                os.rename(victim_link, link)
            return real_utime(path, *args, **kwargs)

        with mock.patch.object(os, "utime", swapping_utime):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual(changed, [link])
        self.assertEqual(restored, [])
        self.assertEqual(failed, [link])
        self.assertEqual(os.lstat(link).st_mtime_ns,
                         victim_mtime)

    def test_post_final_print_report_and_run_windows(self):
        # Break 6: corruption during stdout printing or
        # the contract report fails with the lock
        # restored and an honest already-printed message;
        # run warns explicitly and restores nothing.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()

        class CorruptingWriter(io.StringIO):
            def write(self, text):
                write(lock, "JUNK\n")
                return super().write(text)

        for emit, target in (
                (onyx.cmd_emit_rust, main),):
            writer = CorruptingWriter()
            err = io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = emit(target)
            self.assertEqual(rc, 1)
            self.assertTrue(writer.getvalue())
            self.assertIn("already printed", err.getvalue())
            with open(lock, "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
        ui_main = os.path.join(self.app, "ui.onx")
        write(ui_main,
              "ui App:\n"
              '    window title="x"\n'
              "    state count = 0\n"
              "    column:\n"
              '        text "hi"\n')
        writer = CorruptingWriter()
        err = io.StringIO()
        with mock.patch.object(sys, "stdout", writer), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_emit_ui(ui_main)
        self.assertEqual(rc, 1)
        self.assertTrue(writer.getvalue())
        self.assertIn("already printed", err.getvalue())
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        real_report = onyx._print_contract_report

        def corrupting_report(compiler, *a, **k):
            write(lock, "JUNK\n")
            return real_report(compiler, *a, **k)

        with mock.patch.object(
                onyx, "_print_contract_report",
                corrupting_report), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_test(main)
        self.assertEqual(rc, 1)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        output = os.path.join(self.tmp, "prog-report")
        with mock.patch.object(
                onyx, "_print_contract_report",
                corrupting_report), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(main, output)
        self.assertEqual(rc, 1)
        self.assertTrue(os.path.exists(output))
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        # Run: the program itself writes the lock.
        write(main,
              "import greeter\n\n"
              "def main() -> None:\n"
              f'    match write_file("{lock.replace(chr(92), "/")}", "junk"):\n'
              "        case ok(v):\n"
              '            print("wrote")\n'
              "        case err(e):\n"
              '            print("failed")\n')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_run(main, quiet=True)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("cannot distinguish", err.getvalue())
        self.assertIn("onx pkg verify", err.getvalue())
        with open(lock, encoding="utf-8") as f:
            self.assertEqual(f.read(), "junk")

    def test_output_at_root_metadata_tamper_binds(self):
        # Break 7: legit output at the project root
        # succeeds; utime/chmod round-trip on the root
        # in the final window, and an unobserved-xattr
        # deletion there, fail instead of being
        # swallowed by an output-directory exemption.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        write(main,
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n')
        output = os.path.join(self.app, "prog")
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(output))
        os.unlink(output)
        os.chmod(self.app, 0o755)
        root_stat = os.stat(self.app)
        real_rustc = onyx.rustc_build

        def roundtrip_rustc(*args, **kwargs):
            result = real_rustc(*args, **kwargs)
            os.chmod(self.app, 0o777)
            os.chmod(self.app, 0o755)
            os.utime(self.app, ns=(
                root_stat.st_atime_ns,
                root_stat.st_mtime_ns + 1_000_000_000))
            return result

        with mock.patch.object(
                onyx, "rustc_build", roundtrip_rustc), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        self.assertEqual(os.stat(self.app).st_mode & 0o777,
                         0o755)
        self.assertEqual(os.stat(self.app).st_mtime_ns,
                         root_stat.st_mtime_ns)
        # Unobserved xattrs: shrink the capture cap so
        # the root's xattrs are unobservable; deleting
        # one in the final window still binds ctime.
        try:
            for index in range(3):
                os.setxattr(self.app,
                            f"user.root{index}", b"x")
        except (OSError, AttributeError):
            self.skipTest("xattrs unavailable")

        def deleting_rustc(*args, **kwargs):
            result = real_rustc(*args, **kwargs)
            os.removexattr(self.app, "user.root0")
            return result

        with mock.patch.object(
                onyx, "SNAPSHOT_XATTR_MAX_NAMES", 2), \
                mock.patch.object(
                    onyx, "rustc_build", deleting_rustc), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = onyx.cmd_build(main, output, quiet=True)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(output))
        with self.assertRaises(OSError):
            os.getxattr(self.app, "user.root0")

    def test_pkg_verify_and_install_lock_races(self):
        # Break 8: verify re-checks after hashing the
        # installed tree; planting a package lock during
        # install and during lock both refuse.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        greeter_src = os.path.join(
            self.tmp, "greeter", "greeter.onx")
        originals = {}
        for path in (lock, greeter_src):
            with open(path, "rb") as f:
                originals[path] = f.read()
        real_installed = packages._installed_files

        def corrupting_installed(root, pkgs, *a, **k):
            result = real_installed(root, pkgs, *a, **k)
            write(greeter_src, "JUNK\n")
            write(lock, "JUNK\n")
            return result

        with mock.patch.object(
                packages, "_installed_files",
                corrupting_installed):
            with self.assertRaises(packages.PackageError):
                packages.cmd_verify(self.app, self.app)
        for path, data in originals.items():
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"JUNK\n")
            with open(path, "wb") as f:
                f.write(data)
        greeter_lock = os.path.join(
            self.tmp, "greeter", "onx.lock")
        self.assertFalse(os.path.lexists(greeter_lock))

        def planting_check(path, context, name):
            if not os.path.lexists(greeter_lock):
                write(greeter_lock, "JUNK\n")
            return None

        with self.assertRaises(packages.PackageError):
            _cmd_install(
                self.app, self.app, check_fn=planting_check)
        os.unlink(greeter_lock)
        with self.assertRaises(packages.PackageError):
            _cmd_lock(
                self.app, self.app, check_fn=planting_check)
        os.unlink(greeter_lock)

    def test_snapshot_merge_charge_once_and_message_caps(self):
        # Break 9: merging the same protected paths
        # charges path strings once; refused detail
        # names the coalesced count; display lists cap
        # at 50 plus the total.
        proj = os.path.join(self.tmp, "proj-budget")
        protected = os.path.join(proj, "onx.lock")
        write(protected, "lock\n")

        class FakeCompiler:
            _module_files = {}
            _module_named_paths = {}
            package_protected_paths = [
                ("lock", protected, False)]
            _early_snapshot = []
            _early_snapshot_stale = []

        compiler = FakeCompiler()
        snap, stale = onyx._snapshot_sources(
            compiler, "", None)
        self.assertEqual(stale, [])
        cache = compiler._snapshot_component_cache
        before = cache["path_chars"]
        compiler._early_snapshot = snap
        snap2, stale2 = onyx._snapshot_sources(
            compiler, "", None)
        self.assertEqual(stale2, [])
        self.assertEqual(cache["path_chars"], before)
        detail = onyx._snapshot_refused_detail([
            {"snapshot_refused": True,
             "refused_count": 7}])
        self.assertIn("7", detail)
        self.assertIn("coalesced", detail)
        paths = [f"/tmp/file-{index}.onx"
                 for index in range(300)]
        shown = onyx._display_path_list(paths)
        self.assertIn("and 250 more (300 total)", shown)
        self.assertLess(len(shown), 4000)
        self.assertEqual(shown.count("/tmp/file-"), 50)

    # --- re-review breaks: print windows, merge stale,
    # --- pre-read fingerprints, descriptor-bound restore
    # --- and install, Compiler order, verify/lock
    # --- windows, message character caps

    def test_success_print_windows_check_pkg_and_json(self):
        # Break 1: a stdout writer corrupting onx.lock
        # during cmd_check (file and directory),
        # cmd_pkg verify/install/lock, or the --format
        # json check envelope ends rc!=0 with an explicit
        # correction, never rc=0 beside junk.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()

        class CorruptingWriter(io.StringIO):
            def write(self, text):
                write(lock, "JUNK\n")
                return super().write(text)

        def restore_lock():
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        for target in (main, self.app):
            writer, err = CorruptingWriter(), io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = onyx.cmd_check(target)
            self.assertEqual(rc, 1, target)
            self.assertIn("check ok", writer.getvalue())
            self.assertIn("changed during check success",
                          err.getvalue())
            with open(lock, encoding="utf-8") as f:
                self.assertEqual(f.read(), "JUNK\n")
            restore_lock()
        for subcommand in ("verify", "install", "lock"):
            writer, err = CorruptingWriter(), io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = onyx.cmd_pkg(subcommand, self.app)
            self.assertEqual(rc, 1, subcommand)
            self.assertIn("changed during pkg "
                          + subcommand + " success",
                          err.getvalue())
            restore_lock()
        # JSON envelope: the envelope write itself is
        # the corrupting print (only that write).
        class EnvelopeWriter(io.StringIO):
            def write(self, text):
                if '"schema_version"' in text:
                    write(lock, "JUNK\n")
                return super().write(text)

        writer, err = EnvelopeWriter(), io.StringIO()
        with mock.patch.object(sys, "stdout", writer), \
                contextlib.redirect_stderr(err):
            rc = onyx.main(["--format", "json", "check",
                            main])
        self.assertEqual(rc, 1)
        self.assertIn('"ok": true', writer.getvalue())
        self.assertIn("changed during check success",
                      err.getvalue())
        restore_lock()

    def test_check_refuses_merge_stale_and_budget_refused(self):
        # Break 2: chmod after _load_modules but before
        # the snapshot merge is stale at merge; check
        # must refuse it (and a budget-refused merge),
        # not judge only post-merge changed paths.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        proj = os.path.join(self.tmp, "proj-merge-stale")
        main = os.path.join(proj, "main.onx")
        helper = os.path.join(proj, "helper.onx")
        write(helper, "def f(x: int) -> int:\n"
                      "    return x + 1\n")
        write(main, "import helper\n\n"
                    "def main() -> None:\n"
                    "    print(helper.f(1))\n")
        os.chmod(main, 0o644)
        os.chmod(helper, 0o644)
        real_snapshot = onyx._snapshot_sources
        chmodded = []

        def chmodding_snapshot(compiler, source, path):
            if path == main and not chmodded:
                chmodded.append(True)
                os.chmod(main, 0o777)
                os.chmod(helper, 0o777)
            return real_snapshot(compiler, source, path)

        err = io.StringIO()
        with mock.patch.object(
                onyx, "_snapshot_sources",
                chmodding_snapshot), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_check(main)
        self.assertEqual(rc, 1)
        self.assertIn("stale", err.getvalue())
        self.assertIn("main.onx", err.getvalue())
        os.chmod(main, 0o644)
        os.chmod(helper, 0o644)
        # Budget-refused merge: explicit refusal detail.
        err = io.StringIO()
        with mock.patch.object(
                onyx, "SNAPSHOT_COMPONENT_CHARS_LIMIT", 8), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_check(main)
        self.assertEqual(rc, 1)
        self.assertIn("refused", err.getvalue())

    def test_fingerprint_before_read_every_command(self):
        # Break 3: chmod+utime during/after read_source
        # (entry) and during a module read is stale in
        # build/run/test/emit, never recorded as truth.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        real_read = onyx.read_source

        def tampering_read(target):
            def wrapper(path):
                source = real_read(path)
                if os.path.abspath(path) == \
                        os.path.abspath(target):
                    os.chmod(path, 0o777)
                    os.utime(path, ns=(
                        1_000_000_000_000_000_000,
                        1_000_000_000_000_000_000))
                return source
            return wrapper

        def restore_mode(path):
            os.chmod(path, 0o644)

        output = os.path.join(self.tmp, "prog-fingerprint")
        for invoke in (
                lambda: onyx.cmd_build(main, output),
                lambda: onyx.cmd_run(main),
                lambda: onyx.cmd_test(main),
                lambda: onyx.cmd_emit_rust(main)):
            err = io.StringIO()
            with mock.patch.object(
                    onyx, "read_source",
                    tampering_read(main)), \
                    contextlib.redirect_stdout(
                        io.StringIO()), \
                    contextlib.redirect_stderr(err):
                rc = invoke()
            self.assertEqual(rc, 1)
            self.assertIn("main.onx", err.getvalue())
            self.assertFalse(os.path.exists(output))
            restore_mode(main)
        # Module fingerprint before its read.
        proj = os.path.join(self.tmp, "proj-module-fp")
        helper = os.path.join(proj, "helper.onx")
        entry = os.path.join(proj, "main.onx")
        write(helper, "def f(x: int) -> int:\n"
                      "    return x + 1\n\n"
                      'test "f":\n'
                      "    assert f(1) == 2\n")
        write(entry, "import helper\n\n"
                     "def main() -> None:\n"
                     "    print(helper.f(1))\n\n"
                     'test "main":\n'
                     "    assert helper.f(1) == 2\n")
        os.chmod(helper, 0o644)
        err = io.StringIO()
        with mock.patch.object(
                onyx, "read_source",
                tampering_read(helper)), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_build(entry, output)
        self.assertEqual(rc, 1)
        self.assertIn("helper.onx", err.getvalue())
        self.assertFalse(os.path.exists(output))
        restore_mode(helper)

    def test_restore_and_install_bind_parent_identity(self):
        # Break 4: parent swapped at the descriptor
        # open (mkdir recreation, exclusive byte write,
        # multi-link unlink) never touches the victim;
        # an output directory swapped for a package
        # source root between final check and install
        # refuses, package file intact, error named as
        # the output-directory change.
        if sys.platform == "win32":
            self.skipTest("POSIX descriptor operations")

        def fake_compiler(protected, optional=False):
            class FakeCompiler:
                _module_files = {}
                _module_named_paths = {}
                package_protected_paths = [
                    ("package", protected, optional)]
            return FakeCompiler()

        # (a) mkdir recreation: parent swapped at open.
        proj = os.path.join(self.tmp, "proj-mkdir-swap")
        protected = os.path.join(proj, "sub", "protected.onx")
        write(protected, "x\n")
        snap, stale = onyx._snapshot_sources(
            fake_compiler(protected), "", None)
        self.assertEqual(stale, [])
        shutil.rmtree(os.path.join(proj, "sub"))
        victim = os.path.join(self.tmp, "victim-mkdir")
        os.makedirs(victim)
        victim_mtime = os.lstat(victim).st_mtime_ns
        real_open = os.open
        swapped = []

        def swapping_open(path, flags, *args, **kwargs):
            if not swapped and str(path) == proj and \
                    flags & getattr(os, "O_DIRECTORY", 0):
                swapped.append(True)
                os.rename(proj, proj + "-old")
                os.rename(victim, proj)
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(os, "open", swapping_open):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual(failed, [protected])
        self.assertEqual(os.listdir(proj), [])
        self.assertEqual(os.lstat(proj).st_mtime_ns,
                         victim_mtime)
        os.rename(proj, victim)
        os.rename(proj + "-old", proj)

        # (b) exclusive byte write: parent swapped at
        # the create open writes nothing into the victim.
        proj2 = os.path.join(self.tmp, "proj-write-swap")
        protected2 = os.path.join(proj2, "protected.onx")
        write(protected2, "y\n")
        snap, stale = onyx._snapshot_sources(
            fake_compiler(protected2), "", None)
        self.assertEqual(stale, [])
        os.unlink(protected2)
        victim2 = os.path.join(self.tmp, "victim-write")
        os.makedirs(victim2)
        victim2_mtime = os.lstat(victim2).st_mtime_ns
        swapped2 = []

        def swapping_create(path, flags, *args, **kwargs):
            if not swapped2 and flags & os.O_EXCL:
                swapped2.append(True)
                os.rename(proj2, proj2 + "-old")
                os.rename(victim2, proj2)
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(os, "open", swapping_create):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        self.assertEqual(failed, [protected2])
        self.assertEqual(os.listdir(proj2), [])
        self.assertEqual(os.lstat(proj2).st_mtime_ns,
                         victim2_mtime)
        os.rename(proj2, victim2)
        os.rename(proj2 + "-old", proj2)

        # (c) multi-link unlink: parent swapped at the
        # unlink must not delete the victim's own name
        # inside her directory.
        proj3 = os.path.join(self.tmp, "proj-unlink-swap")
        os.makedirs(proj3)
        planted = os.path.join(proj3, "planted.onx")
        snap, stale = onyx._snapshot_sources(
            fake_compiler(planted, optional=True), "", None)
        victim3 = os.path.join(self.tmp, "victim-unlink")
        os.makedirs(victim3)
        victim_file = os.path.join(victim3, "victim.onx")
        write(victim_file, "victim\n")
        victim_name = os.path.join(victim3, "planted.onx")
        os.link(victim_file, victim_name)
        os.link(victim_file, planted)
        self.assertEqual(os.lstat(victim_file).st_nlink, 3)
        real_unlink = os.unlink
        swapped3 = []

        def swapping_unlink(path, *args, **kwargs):
            if not swapped3:
                swapped3.append(True)
                os.rename(proj3, proj3 + "-old")
                os.rename(victim3, proj3)
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(os, "unlink",
                               swapping_unlink):
            changed, restored, failed = \
                onyx._restore_snapshot(snap)
        # The planted name in the real parent was
        # detached (nlink 3 -> 2, not fully restored);
        # the victim's own name inside her directory
        # still exists.
        self.assertTrue(os.path.lexists(
            os.path.join(proj3, "planted.onx")))
        self.assertEqual(
            os.lstat(os.path.join(
                proj3, "victim.onx")).st_nlink, 2)
        os.rename(proj3, victim3)
        os.rename(proj3 + "-old", proj3)

        # (d) output directory swapped for a package
        # source root between final check and install.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        greeter_src = os.path.join(
            self.tmp, "greeter", "greeter.onx")
        with open(greeter_src, "rb") as f:
            greeter_bytes = f.read()
        out_dir = os.path.join(self.tmp, "out-swap")
        os.makedirs(out_dir)
        output = os.path.join(out_dir, "greeter.onx")
        real_stage = onyx._stage_install

        def swapping_stage(private_tmp, out, *args,
                           **kwargs):
            os.rename(out_dir, out_dir + "-old")
            os.symlink(os.path.join(self.tmp, "greeter"),
                       out_dir)
            return real_stage(private_tmp, out, *args,
                              **kwargs)

        err = io.StringIO()
        with mock.patch.object(onyx, "_stage_install",
                               swapping_stage), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_build(main, output)
        self.assertEqual(rc, 1)
        self.assertIn("output directory changed",
                      err.getvalue())
        self.assertNotIn("contract report",
                         err.getvalue())
        with open(greeter_src, "rb") as f:
            self.assertEqual(f.read(), greeter_bytes)
        os.unlink(out_dir)
        os.rename(out_dir + "-old", out_dir)
        self.assertFalse(os.path.exists(output))

    def test_compiler_structural_checks_before_inference(self):
        # Break 5: ? in a contract and a parameter
        # shadowing a function are named themselves,
        # not buried under inconsistent-types inference.
        source = (
            "def f(x: result[int]) -> int:\n"
            "    ensures x? == 1\n"
            '    return "no"\n\n'
            "def main() -> None:\n"
            "    print(1)\n")
        with self.assertRaises(onyx.OnyxError) as caught:
            onyx.Compiler(source)
        self.assertIn("not allowed in a contract",
                      str(caught.exception))
        compiler = onyx.Compiler(
            source, collect_errors=True, check_mode=True,
            skip_contracts=True)
        messages = [str(error) for error in
                    compiler.collected_errors]
        self.assertTrue(any(
            "not allowed in a contract" in message
            for message in messages), messages)
        proj = os.path.join(self.tmp, "proj-shadow")
        write(os.path.join(proj, "helper.onx"),
              "def f(x: int) -> int:\n"
              "    return x\n")
        main_source = (
            "import helper\n\n"
            "def g(helper__f: int) -> str:\n"
            "    return helper.f(1)\n\n"
            "def main() -> None:\n"
            "    print(g(1))\n")
        with self.assertRaises(onyx.OnyxError) as caught:
            onyx.Compiler(main_source, base_dir=proj)
        self.assertIn("same name as a function",
                      str(caught.exception))

    def test_verify_and_lock_post_window_reverification(self):
        # Break 6: lock corrupted inside import_context
        # (after fingerprints_after) fails verify;
        # package source corrupted inside mkstemp
        # during the lock write fails lock, previous
        # lock restored beside the junk source.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        real_context = packages.import_context

        def corrupting_context(*args, **kwargs):
            context = real_context(*args, **kwargs)
            write(lock, "JUNK\n")
            return context

        with mock.patch.object(packages, "import_context",
                               corrupting_context):
            with self.assertRaises(packages.PackageError):
                packages.cmd_verify(self.app, self.app)
        with open(lock, encoding="utf-8") as f:
            self.assertEqual(f.read(), "JUNK\n")
        with open(lock, "wb") as f:
            f.write(lock_bytes)
        greeter_src = os.path.join(
            self.tmp, "greeter", "greeter.onx")
        with open(greeter_src, "rb") as f:
            greeter_bytes = f.read()
        real_mkstemp = packages.tempfile.mkstemp
        corrupted = []

        def corrupting_mkstemp(*args, **kwargs):
            if not corrupted:
                corrupted.append(True)
                write(greeter_src, "JUNK\n")
            return real_mkstemp(*args, **kwargs)

        with mock.patch.object(packages.tempfile,
                               "mkstemp",
                               corrupting_mkstemp):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("during the lock write",
                      str(caught.exception))
        self.assertIn("previous onx.lock was restored",
                      str(caught.exception))
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        with open(greeter_src, encoding="utf-8") as f:
            self.assertEqual(f.read(), "JUNK\n")
        with open(greeter_src, "wb") as f:
            f.write(greeter_bytes)

    def test_message_lists_cap_characters_and_total(self):
        # Break 7: count caps alone let 50 long paths
        # print half a million characters; every list
        # caps each label and names the total.
        paths = ["/" + "a" * 10000 + f"/file-{index}.onx"
                 for index in range(50)]
        shown = onyx._display_path_list(paths)
        self.assertLess(len(shown), 12000)
        self.assertIn("truncated, 100", shown)
        self.assertIn("(50 total)", shown)
        labels = ["b" * 10000 for _index in range(50)]
        shown = packages._display_list(labels)
        self.assertLess(len(shown), 12000)
        self.assertIn("(50 total)", shown)
        keys = [("pkg" + "c" * 10000, "source",
                 "d" * 10000 + ".onx")
                for _index in range(50)]
        shown = packages._display_changed_keys(keys)
        self.assertLess(len(shown), 12000)
        self.assertIn("(50 total)", shown)



    def test_zero_packages_lock_only_every_command(self):
        # Re-review break 1: zero packages, lock without
        # install (no .onx at all) broke check/build/
        # test/emit as stale on the absent
        # .onx/packages -- its absent immediate parent
        # .onx was metadata-checked by lstat and failed
        # intact.  A recorded-missing component still
        # missing is intact; every command succeeds
        # lock-only, verify included.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0"))
        write(os.path.join(self.app, "main.onx"),
              "def main() -> None:\n    print(1)\n\n"
              'test "t":\n    assert 1 == 1\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.lexists(
            os.path.join(self.app, ".onx")))
        for args in (("pkg", "verify", "app"),
                     ("check", "app/main.onx"),
                     ("check", "app"),
                     ("test", "app/main.onx"),
                     ("emit-rust", "app/main.onx")):
            proc = self.onx(*args)
            self.assertEqual(proc.returncode, 0,
                             (args, proc.stderr))
            self.assertFalse(os.path.lexists(
                os.path.join(self.app, ".onx")), args)
    def test_zero_packages_lock_only_json_and_build(self):
        # Run 114 split of the every-command test above:
        # the JSON-envelope checks and the build are their
        # own lock-only scenario, so its subprocess spawns
        # do not stack behind the command loop on Windows.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0"))
        write(os.path.join(self.app, "main.onx"),
              "def main() -> None:\n    print(1)\n\n"
              'test "t":\n    assert 1 == 1\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.lexists(
            os.path.join(self.app, ".onx")))
        for target in ("app/main.onx", "app"):
            proc = self.onx("--format", "json", "check",
                            target)
            self.assertEqual(proc.returncode, 0,
                             (target, proc.stderr))
            self.assertTrue(json.loads(proc.stdout)["ok"])
        output = os.path.join(self.tmp, "zero-prog")
        proc = self.onx("build", "app/main.onx",
                        "-o", output)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(output))
        self.assertFalse(os.path.lexists(
            os.path.join(self.app, ".onx")))

    def test_rebaseline_output_dir_matches_by_identity(self):
        # Run 110 root cause: _rebaseline_output_dir
        # matched the output directory by raw spelling
        # (_path_key only), while snapshot component
        # prefixes carry the realpath spelling (long
        # runneradmin) and the user's -o spelled the
        # same directory short (RUNNER~1).  The refresh
        # missed, the staging/replace-moved parent mtime
        # stayed stale in the root entry's immediate-
        # parent node, and the contract-report check
        # named the project root changed beside a
        # zero-package build that changed nothing
        # protected.  Same directory is judged by
        # (dev, ino) identity and resolved spelling:
        # a component whose part is a different name
        # for the output directory (the short-name
        # shape) still refreshes, and a different
        # directory's node never does.
        import types as types_module
        parent = os.path.dirname(self.tmp)
        root_node = onyx._ComponentNode(
            None, parent + os.sep, None, True)
        st = os.lstat(self.tmp)
        old = (st.st_dev, st.st_ino, 0o755,
               111, 222, 333, st.st_uid, st.st_gid)
        short_node = onyx._ComponentNode(
            root_node, "SHORT~1", ("plain",), True,
            identity=old)
        app_st = os.lstat(self.app)
        app_old = (app_st.st_dev, app_st.st_ino, 0o755,
                   111, 222, 333,
                   app_st.st_uid, app_st.st_gid)
        app_node = onyx._ComponentNode(
            short_node, "app", ("plain",), True,
            identity=app_old)
        entry = {
            "is_directory": True,
            "real": os.path.join(parent, "SHORT~1"),
            "inode": (st.st_dev, st.st_ino),
            "ctime_ns": 111, "mtime_ns": 222,
            "atime_ns": 333,
            "real_components": [short_node, app_node],
            "named": [],
        }
        compiler = types_module.SimpleNamespace(
            _build_snapshot=[entry])
        # The install legitimately moves the output
        # directory's times after the snapshot.
        write(os.path.join(self.tmp, "zero-prog"), "x\n")
        current = os.lstat(self.tmp)
        onyx._rebaseline_output_dir(
            compiler,
            os.path.join(self.tmp, "zero-prog"),
            expected_dir_identity=(st.st_dev, st.st_ino))
        self.assertEqual(entry["mtime_ns"],
                         current.st_mtime_ns)
        self.assertEqual(short_node.identity[4],
                         current.st_mtime_ns)
        self.assertEqual(short_node.identity[3],
                         current.st_ctime_ns)
        # Identity fields other than times still bind,
        # and the project root node below the output
        # directory is not refreshed by its parent's
        # install.
        self.assertEqual(short_node.identity[:3], old[:3])
        self.assertEqual(app_node.identity, app_old)

    def test_run_json_envelope_guard(self):
        # Re-review break 2: run registered no guard, so
        # a lock corrupted while the --format json
        # envelope was written left rc=0, ok:true and
        # junk uncorrected.  The guard baselines the
        # post-execution state: the program's own write
        # still only warns, envelope-window corruption
        # fails the success.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()

        class EnvelopeWriter(io.StringIO):
            def write(self, text):
                if '"schema_version"' in text:
                    write(lock, "JUNK\n")
                return super().write(text)

        writer, err = EnvelopeWriter(), io.StringIO()
        with mock.patch.object(sys, "stdout", writer), \
                contextlib.redirect_stderr(err):
            rc = onyx.main(["--format", "json", "run", main])
        self.assertEqual(rc, 1)
        self.assertIn('"ok": true', writer.getvalue())
        self.assertIn("changed during run success",
                      err.getvalue())
        with open(lock, encoding="utf-8") as f:
            self.assertEqual(f.read(), "JUNK\n")
        with open(lock, "wb") as f:
            f.write(lock_bytes)
        # The program itself writes the lock: warned,
        # left, and the envelope still succeeds -- the
        # baseline is the post-execution state.
        write(main,
              "import greeter\n\n"
              "def main() -> None:\n"
              f'    match write_file("{lock.replace(chr(92), "/")}", "junk"):\n'
              "        case ok(v):\n"
              '            print("wrote")\n'
              "        case err(e):\n"
              '            print("failed")\n')
        proc = self.onx("--format", "json", "run",
                        "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cannot distinguish", proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])
        with open(lock, encoding="utf-8") as f:
            self.assertEqual(f.read(), "junk")

    def test_lock_bound_bytes_and_final_reverification(self):
        # Re-review break 3: the pkg lock guard captured
        # its truth by re-reading after cmd_lock
        # returned; the post-write re-verification was
        # sequential root -> lock -> manifest/source;
        # verify/install ended on a step that never
        # judged the lock.  Bound bytes ride in the
        # result, and every operation ends with a
        # repeated confirmation in the API itself.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        manifest_path = os.path.join(self.app, "onx.toml")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        with open(manifest_path, "rb") as f:
            manifest_bytes = f.read()
        _m, _pkgs, _t, _r, bound = _cmd_lock(
            self.app, self.app)
        self.assertEqual(bound["lock_raw"], lock_bytes)
        self.assertEqual(bound["manifest_raw"],
                         manifest_bytes)

        def restore_lock():
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        # Corruption between cmd_lock returning and the
        # guard's old capture is not the guard's truth.
        real_cmd_lock = packages.cmd_lock

        def corrupting_cmd_lock(*args, **kwargs):
            result = real_cmd_lock(*args, **kwargs)
            write(lock, "JUNK\n")
            return result

        err = io.StringIO()
        with mock.patch.object(packages, "cmd_lock",
                               corrupting_cmd_lock), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_pkg("lock", self.app)
        self.assertEqual(rc, 1)
        self.assertIn("changed during pkg lock success",
                      err.getvalue())
        restore_lock()
        # Lock corrupted during the post-write source
        # check: refused, previous lock restored.
        real_sources = \
            packages._source_fingerprints_unchanged
        corrupted = []

        def corrupting_sources(root, pkgs):
            if not corrupted:
                corrupted.append(True)
                write(lock, "JUNK\n")
            return real_sources(root, pkgs)

        with mock.patch.object(
                packages, "_source_fingerprints_unchanged",
                corrupting_sources):
            with self.assertRaises(packages.PackageError):
                _cmd_lock(self.app, self.app)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        # Lock corrupted during verify's root-identity
        # step: the API itself refuses.
        real_identity = \
            packages._check_project_root_identity

        def corrupting_identity(*args, **kwargs):
            result = real_identity(*args, **kwargs)
            write(lock, "JUNK\n")
            return result

        with mock.patch.object(
                packages, "_check_project_root_identity",
                corrupting_identity):
            with self.assertRaises(packages.PackageError):
                packages.cmd_verify(self.app, self.app)
        restore_lock()
        # Lock corrupted during install's final verify:
        # the API itself refuses.
        real_final = packages._final_install_verify

        def corrupting_final(*args, **kwargs):
            result = real_final(*args, **kwargs)
            write(lock, "JUNK\n")
            return result

        with mock.patch.object(
                packages, "_final_install_verify",
                corrupting_final):
            with self.assertRaises(packages.PackageError):
                _cmd_install(self.app, self.app)
        restore_lock()
        packages.cmd_verify(self.app, self.app)

    def test_check_failure_guard_neither_misleads_nor_doubles(
            self):
        # Re-review break 4: the check guard ran even
        # on failure, adding a success-printing message
        # and a second diagnostic the printed count
        # never named (text 1 error, envelope 2).  A
        # failed check registers no success guard.
        self.direct_lock_install()
        main = os.path.join(self.app, "main.onx")
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        write(main,
              "import greeter\n\n"
              "def main() -> int:\n"
              '    return "no"\n')

        class CorruptingWriter(io.StringIO):
            def write(self, text):
                if "check failed" in text:
                    write(lock, "JUNK\n")
                return super().write(text)

        writer, err = io.StringIO(), CorruptingWriter()
        with mock.patch.object(sys, "stdout", writer), \
                mock.patch.object(sys, "stderr", err):
            rc = onyx.main(["--format", "json", "check",
                            main])
        self.assertEqual(rc, 1)
        self.assertIn("check failed: 1 error(s)",
                      err.getvalue())
        self.assertNotIn("success printing",
                         err.getvalue())
        document = json.loads(writer.getvalue())
        self.assertFalse(document["ok"])
        self.assertEqual(document["summary"]["errors"], 1)
        self.assertEqual(
            len(document["diagnostics"]), 1)
        self.assertNotEqual(
            document["diagnostics"][0]["code"],
            "ONX-E7402")
        with open(lock, "wb") as f:
            f.write(lock_bytes)

    def test_display_caps_bind_after_escaping(self):
        # Re-review break 5: caps bound the raw text
        # before escaping, so control paths expanded
        # past them (50 x 10000 ESC printed 34389
        # characters), packages left raw controls in
        # the list, and PackageError's own truncation
        # cut the "(50 total)" suffix.  Caps bind the
        # escaped spelling and the total always rides.
        paths = ["\x1b" * 10000 for _index in range(50)]
        shown = onyx._display_path_list(paths)
        self.assertNotIn("\x1b", shown)
        self.assertLess(len(shown), 11000)
        self.assertIn("(50 total)", shown)
        slot = onyx._path_slot_capped("\x1b" * 100)
        self.assertLessEqual(len(slot), 202)
        self.assertIn("truncated, 100 chars", slot)
        labels = ["\x1b" * 10000 for _index in range(50)]
        shown = packages._display_list(labels)
        self.assertNotIn("\x1b", shown)
        self.assertLessEqual(
            len(shown), packages._DISPLAY_LIST_CHARS)
        self.assertIn("(50 total)", shown)
        error = packages.PackageError(
            "ONX-E7402", f"changed: {shown}; retry",
            f"changed: {shown}; retry", "fix", "fix")
        self.assertIn("(50 total)", error.message_en)
        self.assertIn("(50 total)", error.message_ar)
        shown = packages._display_changed(
            labels[:10], hidden=40)
        self.assertNotIn("\x1b", shown)
        self.assertIn("(50 total)", shown)
        shown = packages._display_changed_keys(
            [("pkg" + "\x1b" * 10000, "source",
              "\x1b" * 10000 + ".onx")
             for _index in range(50)])
        self.assertNotIn("\x1b", shown)
        self.assertIn("(50 total)", shown)

    # --- re-review breaks: pkg guard bound state, check
    # --- guard diagnostic cap, replaced-line cap

    def test_pkg_guard_compares_bound_state_not_current(self):
        # Break 1: the verify/install post-print guard
        # re-verified the current state and compared only
        # locked digests, so a coherent root-version swap
        # (new onx.toml + its matching onx.lock, packages
        # unchanged), a chmod 777 of lock/toml/installed/
        # source/.onx, a root swapped for an identical
        # copy, or a stranger planted in .onx/packages --
        # during success printing or the JSON envelope --
        # returned rc=0 for a state the operation never
        # proved.  The guard now compares bound bytes,
        # identity, metadata and full protected
        # fingerprints for verify, install and lock alike.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        toml = os.path.join(self.app, "onx.toml")

        def read_bytes(path):
            with open(path, "rb") as f:
                return f.read()

        def write_bytes(path, data):
            with open(path, "wb") as f:
                f.write(data)

        original_toml = read_bytes(toml)
        original_lock = read_bytes(lock)
        # A coherent new root version: same packages, its
        # own matching lock, generated in a sibling copy.
        app_v2 = os.path.join(self.tmp, "app-v2")
        shutil.copytree(self.app, app_v2)
        write(os.path.join(app_v2, "onx.toml"),
              manifest("app", "0.2.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0",
                         "../mathlib")]))
        _cmd_lock(app_v2, app_v2)
        new_toml = read_bytes(os.path.join(app_v2, "onx.toml"))
        new_lock = read_bytes(os.path.join(app_v2, "onx.lock"))
        shutil.rmtree(app_v2)
        self.assertNotEqual(new_lock, original_lock)

        def restore_files():
            write_bytes(toml, original_toml)
            write_bytes(lock, original_lock)

        def run_pkg(subcommand, action):
            fired = []

            class HookWriter(io.StringIO):
                def write(self, text):
                    if not fired:
                        fired.append(True)
                        action()
                    return super().write(text)

            writer, err = HookWriter(), io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = onyx.cmd_pkg(subcommand, self.app)
            return rc, err.getvalue()

        def coherent_swap():
            write_bytes(toml, new_toml)
            write_bytes(lock, new_lock)

        for subcommand in ("verify", "install", "lock"):
            rc, err = run_pkg(subcommand, coherent_swap)
            self.assertEqual(rc, 1, subcommand)
            self.assertIn(
                "changed during pkg " + subcommand
                + " success", err)
            restore_files()
        targets = [
            lock, toml,
            os.path.join(self.app, ".onx", "packages",
                         "greeter", "greeter.onx"),
            os.path.join(self.tmp, "greeter", "greeter.onx"),
            os.path.join(self.app, ".onx")]
        for subcommand in ("verify", "install", "lock"):
            for target in targets:
                mode = os.stat(target).st_mode & 0o777
                rc, err = run_pkg(
                    subcommand,
                    lambda target=target:
                        os.chmod(target, 0o777))
                self.assertEqual(
                    rc, 1, (subcommand, target))
                self.assertIn(
                    "changed during pkg " + subcommand
                    + " success", err)
                os.chmod(target, mode)
        evil = os.path.join(self.app, ".onx", "packages",
                            "evil.onx")
        for subcommand in ("verify", "install", "lock"):
            rc, err = run_pkg(
                subcommand,
                lambda: write(
                    evil, "def evil() -> int:\n"
                          "    return 1\n"))
            self.assertEqual(rc, 1, subcommand)
            self.assertIn(
                "changed during pkg " + subcommand
                + " success", err)
            os.unlink(evil)
        real_app = os.path.join(self.tmp, "app-real-guard")
        for subcommand in ("verify", "install", "lock"):
            def root_swap():
                os.rename(self.app, real_app)
                shutil.copytree(real_app, self.app)

            rc, err = run_pkg(subcommand, root_swap)
            self.assertEqual(rc, 1, subcommand)
            self.assertIn(
                "changed during pkg " + subcommand
                + " success", err)
            shutil.rmtree(self.app)
            os.rename(real_app, self.app)
        # The same changes during the JSON envelope
        # write: the envelope cannot be retracted, so the
        # correction is explicit on stderr with rc=1.
        envelope_cases = [
            ("verify", coherent_swap, restore_files),
            ("install", lambda: os.chmod(lock, 0o777),
             lambda: os.chmod(lock, 0o644)),
            ("lock", lambda: write(
                evil, "def evil() -> int:\n"
                      "    return 1\n"),
             lambda: os.unlink(evil))]
        for subcommand, action, restore in envelope_cases:
            fired = []

            class EnvelopeWriter(io.StringIO):
                def write(self, text):
                    if '"schema_version"' in text \
                            and not fired:
                        fired.append(True)
                        action()
                    return super().write(text)

            writer, err = EnvelopeWriter(), io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = onyx.main(["--format", "json", "pkg",
                                subcommand, self.app])
            self.assertEqual(rc, 1, subcommand)
            self.assertIn('"ok": true', writer.getvalue())
            self.assertIn(
                "changed during pkg " + subcommand
                + " success", err.getvalue())
            restore()

    def test_bound_capture_window_root_lock_tamper_refused(
            self):
        # Bound-capture window: lock's bound fingerprints
        # are taken after the lock install and the early
        # comparison excluded project_root/root_lock, so
        # metadata planted in that window became bound
        # truth -- a chmod 777 / setxattr / utime of the
        # new onx.lock inside the install, a chmod /
        # setxattr of the root, or a stranger planted in
        # the root returned rc=0 (and verify after
        # succeeded beside the 777 lock).  Install had
        # the same hole for the root: project_root was
        # outside the early comparison and the
        # pre-cleanup capture is taken after the swap
        # renames, so a root chmod or planted stranger
        # at _rename_in_onx returned rc=0.  The root now
        # binds against its early state (times aside,
        # listing included, only the entry the operation
        # itself creates allowed) and the new lock
        # against the mode/xattrs/mtime fixed before the
        # replace.
        if sys.platform == "win32":
            self.skipTest("POSIX permission bits")
        lock = os.path.join(self.app, "onx.lock")
        evil = os.path.join(self.app, "evil.onx")
        root_mode = os.stat(self.app).st_mode & 0o777
        try:
            os.setxattr(self.app, "user.probe", b"1")
            os.removexattr(self.app, "user.probe")
            xattrs_supported = True
        except (OSError, AttributeError):
            xattrs_supported = False

        def run_pkg(subcommand):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = onyx.cmd_pkg(subcommand, self.app)
            return rc, err.getvalue()

        real_link = os.link

        def link_hook(action):
            fired = []

            def hook(src, dst, *args, **kwargs):
                result = real_link(src, dst, *args,
                                   **kwargs)
                if not fired and os.path.basename(
                        str(dst)) == "onx.lock":
                    fired.append(True)
                    action()
                return result

            return hook

        # First lock, no previous: a chmod of the new
        # lock inside the install refuses and the new
        # lock is removed, never left at 777.
        with mock.patch(
                "os.link",
                link_hook(
                    lambda: os.chmod(lock, 0o777))):
            rc, err = run_pkg("lock")
        self.assertEqual(rc, 1, err)
        self.assertIn("changed during the lock write", err)
        self.assertFalse(os.path.exists(lock))
        # Legitimate first lock + install: creating
        # onx.lock and .onx in the root is the allowance
        # itself, not a refusal.
        rc, err = run_pkg("lock")
        self.assertEqual(rc, 0, err)
        rc, err = run_pkg("install")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isdir(
            os.path.join(self.app, ".onx")))
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        lock_mode = os.stat(lock).st_mode & 0o777

        def plant_evil():
            write(evil, "def evil() -> int:\n"
                        "    return 1\n")

        lock_actions = [
            ("chmod lock", lambda: os.chmod(lock, 0o777),
             None),
            ("utime lock",
             lambda: os.utime(lock, (1000000000,
                                     1000000000)),
             None),
            ("chmod root",
             lambda: os.chmod(self.app, 0o777),
             lambda: os.chmod(self.app, root_mode)),
            ("evil in root", plant_evil,
             lambda: os.unlink(evil)),
        ]
        if xattrs_supported:
            lock_actions += [
                ("xattr lock",
                 lambda: os.setxattr(
                     lock, "user.planted", b"1"),
                 None),
                ("xattr root",
                 lambda: os.setxattr(
                     self.app, "user.planted", b"1"),
                 lambda: os.removexattr(
                     self.app, "user.planted")),
            ]
        for label, action, restore in lock_actions:
            with mock.patch("os.link",
                            link_hook(action)):
                rc, err = run_pkg("lock")
            self.assertEqual(rc, 1, (label, err))
            self.assertIn("changed during the lock write",
                          err, label)
            # The previous lock is back: same bytes, its
            # own mode, no planted xattr, no old mtime.
            with open(lock, "rb") as f:
                self.assertEqual(f.read(), lock_bytes,
                                 label)
            self.assertEqual(
                os.stat(lock).st_mode & 0o777, lock_mode,
                label)
            self.assertNotEqual(
                int(os.stat(lock).st_mtime), 1000000000,
                label)
            if xattrs_supported:
                self.assertNotIn("user.planted",
                                 os.listxattr(lock),
                                 label)
            if restore is not None:
                restore()
        # The same root plant earlier in the write
        # window, inside mkstemp, refuses too.
        real_mkstemp = packages.tempfile.mkstemp
        fired = []

        def mkstemp_hook(*args, **kwargs):
            fd, tmp = real_mkstemp(*args, **kwargs)
            if not fired:
                fired.append(True)
                plant_evil()
            return fd, tmp

        with mock.patch.object(packages.tempfile,
                               "mkstemp", mkstemp_hook):
            rc, err = run_pkg("lock")
        self.assertEqual(rc, 1, err)
        self.assertIn("changed during the lock write", err)
        os.unlink(evil)
        rc, err = run_pkg("verify")
        self.assertEqual(rc, 0, err)

        # Install: root tamper at either swap rename
        # (previous aside, then staged into place),
        # after the root identity check and before the
        # pre-cleanup capture.
        before = self.installed_greeter()
        install_actions = [
            ("chmod root",
             lambda: os.chmod(self.app, 0o777),
             lambda: os.chmod(self.app, root_mode)),
            ("evil in root", plant_evil,
             lambda: os.unlink(evil)),
        ]
        if xattrs_supported:
            install_actions.append((
                "xattr root",
                lambda: os.setxattr(
                    self.app, "user.planted", b"1"),
                lambda: os.removexattr(
                    self.app, "user.planted")))
        real_rename = packages._rename_in_onx
        for nth in (1, 2):
            for label, action, restore in install_actions:
                calls = []

                def rename_hook(*args, nth=nth,
                                action=action,
                                calls=calls, **kwargs):
                    calls.append(True)
                    if len(calls) == nth:
                        action()
                    return real_rename(*args, **kwargs)

                with mock.patch.object(
                        packages, "_rename_in_onx",
                        rename_hook):
                    rc, err = run_pkg("install")
                self.assertEqual(rc, 1, (nth, label, err))
                self.assertIn("project root", err,
                              (nth, label))
                self.assertEqual(self.installed_greeter(),
                                 before, (nth, label))
                self.assertEqual(self.staging_leftovers(),
                                 [], (nth, label))
                restore()
        # Cleaned up, install succeeds again.
        rc, err = run_pkg("install")
        self.assertEqual(rc, 0, err)

    def test_check_guard_diagnostic_keeps_cap_and_total(self):
        # Break 2: a successful check at the cap (50
        # warnings, or 60 truncated to 49 + ONX-W8003)
        # with onx.lock corrupted during the "check ok"
        # printing emitted 51 diagnostics, summary errors
        # 1 / warnings 50, and a truncation message naming
        # the old total.  The cap is total, guard error
        # included, and the truncation message names the
        # new total.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        for count, total_after, dropped in (
                (50, 51, 2), (60, 61, 12)):
            source = "".join(
                f"def f{i}(n: int) -> int:\n"
                f"    ensures result >= 0\n"
                f"    total = 0\n    i = 0\n"
                f"    while i < n:\n"
                f"        total += n\n        i += 1\n"
                f"    return total\n" for i in range(count))
            write(os.path.join(self.app, "main.onx"),
                  source
                  + "def main() -> None:\n"
                    "    print(f0(1))\n")

            class CorruptingWriter(io.StringIO):
                def write(self, text):
                    if "check ok" in text:
                        write(lock, "JUNK\n")
                    return super().write(text)

            writer, err = CorruptingWriter(), io.StringIO()
            with mock.patch.object(sys, "stdout", writer), \
                    contextlib.redirect_stderr(err):
                rc = onyx.main(["--format", "json", "check",
                                self.app])
            self.assertEqual(rc, 1, count)
            self.assertIn("changed during check success",
                          err.getvalue())
            text = writer.getvalue()
            document = json.loads(
                text[text.index("\n{\n") + 1:])
            self.assertFalse(document["ok"])
            self.assertEqual(
                len(document["diagnostics"]), 50, count)
            # The guard error moves the summary totals
            # with it: count real warnings plus the one
            # guard error, never the shown 49 alone.
            self.assertEqual(
                document["summary"],
                {"errors": 1, "warnings": 49, "notes": 0,
                 "truncated": True, "at_least": False,
                 "total": {"errors": 1, "warnings": count,
                           "notes": 0}},
                count)
            codes = [d["code"]
                     for d in document["diagnostics"]]
            self.assertIn("ONX-E7402", codes)
            truncation = document["diagnostics"][-1]
            self.assertEqual(truncation["code"], "ONX-W8003")
            self.assertIn(
                f"showing 49 of {total_after} diagnostics; "
                f"{dropped} dropped",
                truncation["message"]["en"])
            self.assertEqual(truncation["data"]["shown"], 49)
            self.assertEqual(
                truncation["data"]["dropped"], dropped)
            with open(lock, "wb") as f:
                f.write(lock_bytes)

    def test_replaced_line_bounded_with_total(self):
        # Break 3: the replaced-packages line printed the
        # whole list uncapped (256 packages, one
        # 16820-character line).  It is a bounded display
        # list now: escaped, character-capped, total named.
        self.direct_lock_install()

        def read_bytes(name):
            with open(os.path.join(self.app, name),
                      "rb") as f:
                return f.read()

        replaced = [f"pkg{i:03d}-" + "x" * 58
                    for i in range(256)]
        replaced[0] = "evil\x1b[31m" + "y" * 58
        bound = {
            "manifest_raw": read_bytes("onx.toml"),
            "lock_raw": read_bytes("onx.lock"),
            "protected_fingerprints":
                packages._protected_fingerprints(
                    self.app, [])}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
                packages, "cmd_install",
                return_value=(None, [], None, replaced,
                              bound)), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = onyx.cmd_pkg("install", self.app)
        self.assertEqual(rc, 0, err.getvalue())
        line = next(
            item for item in out.getvalue().splitlines()
            if item.startswith("replaced previous"))
        self.assertLessEqual(len(line), 3100)
        self.assertIn("(256 total)", line)
        self.assertIn("more", line)
        self.assertNotIn("\x1b", line)
        self.assertNotIn(replaced[-1], line)

    def test_lock_write_preserves_non_regular_previous_lock(self):
        # Special-file family: a deliberate re-lock rewrites
        # lock bytes.  An existing onx.lock symlink is
        # replaced itself, announced, target untouched
        # (5.4-14, in full in
        # test_lock_symlink_replaced_announced); a FIFO,
        # directory or hard link is unknown content,
        # refused and left exactly as found, never silently
        # unlinked by the replace (and a directory lock is
        # not misreported as a permissions or disk-space
        # failure).  One swapped in during mkstemp is
        # preserved the same way.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()

        def identity(path):
            st = os.lstat(path)
            return st.st_dev, st.st_ino, st.st_mode

        def assert_refused_preserved(path, needle):
            before = identity(path)
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
            self.assertIn(needle, str(caught.exception))
            self.assertEqual(identity(path), before)
            self.assertEqual(
                [entry for entry in os.listdir(self.app)
                 if entry.startswith(".onx-lock-")], [])

        if hasattr(os, "mkfifo"):
            os.unlink(lock)
            os.mkfifo(lock)
            assert_refused_preserved(lock, "not a regular file")
            os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)
        victim = os.path.join(self.tmp, "lock-victim.txt")
        write(victim, "victim\n")
        try:
            os.unlink(lock)
            os.symlink(victim, lock)
        except (OSError, NotImplementedError):
            with open(lock, "wb") as f:
                f.write(lock_bytes)
        else:
            # 5.4-14: the link itself is replaced by a
            # regular lock, announced naming the target;
            # the target is never written through.
            _m, _p, _t, _r, bound = _cmd_lock(
                self.app, self.app)
            self.assertFalse(os.path.islink(lock))
            with open(lock, "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
            with open(victim, encoding="utf-8") as f:
                self.assertEqual(f.read(), "victim\n")
            self.assertTrue(any(
                "replaced the link itself" in warning
                and "lock-victim" in warning
                for warning in bound["warnings"]),
                bound["warnings"])
        os.unlink(lock)
        os.makedirs(lock)
        write(os.path.join(lock, "keep.txt"), "keep\n")
        assert_refused_preserved(lock, "not a regular file")
        with open(os.path.join(lock, "keep.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")
        shutil.rmtree(lock)
        with open(lock, "wb") as f:
            f.write(lock_bytes)
        alias = os.path.join(self.tmp, "lock-alias")
        try:
            os.link(lock, alias)
        except (OSError, NotImplementedError):
            pass
        else:
            assert_refused_preserved(lock, "hard link")
            self.assertEqual(os.lstat(lock).st_nlink, 2)
            os.unlink(alias)
        # A regular lock with tampered bytes is still the
        # deliberate repair pkg lock exists for.
        write(lock, "JUNK\n")
        _cmd_lock(self.app, self.app)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        if hasattr(os, "mkfifo"):
            # Swapped in during mkstemp, over a regular lock
            # and over no lock at all: preserved, named, and
            # the temp file is cleaned up.
            for had_lock in (True, False):
                if not had_lock:
                    os.unlink(lock)
                real_mkstemp = packages.tempfile.mkstemp
                swapped = []

                def swapping_mkstemp(*args, **kwargs):
                    if not swapped:
                        swapped.append(True)
                        if os.path.lexists(lock):
                            os.unlink(lock)
                        os.mkfifo(lock)
                    return real_mkstemp(*args, **kwargs)

                with mock.patch.object(
                        packages.tempfile, "mkstemp",
                        swapping_mkstemp):
                    with self.assertRaises(
                            packages.PackageError) as caught:
                        _cmd_lock(self.app, self.app)
                self.assertIn("changed during the lock write",
                              str(caught.exception))
                self.assertTrue(os.path.lexists(lock))
                self.assertFalse(os.path.isfile(lock))
                self.assertEqual(
                    [entry for entry in os.listdir(self.app)
                     if entry.startswith(".onx-lock-")], [])
                os.unlink(lock)
                with open(lock, "wb") as f:
                    f.write(lock_bytes)
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)
        if hasattr(os, "mkfifo"):
            # An installed base / package root that exists
            # as a FIFO is not "missing": verify names it
            # present-but-not-a-directory and directs a
            # deliberate removal, never an install that
            # would preserve it and refuse, in a loop.
            base = os.path.join(self.app, ".onx", "packages")
            shutil.rmtree(base)
            os.mkfifo(base)
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.cmd_verify(self.app, self.app)
            self.assertIn("exists but is not a directory",
                          str(caught.exception))
            self.assertNotIn("is missing",
                             str(caught.exception))
            os.unlink(base)
            _cmd_install(self.app, self.app)
            greeter_root = os.path.join(base, "greeter")
            shutil.rmtree(greeter_root)
            os.mkfifo(greeter_root)
            with self.assertRaises(
                    packages.PackageError) as caught:
                packages.cmd_verify(self.app, self.app)
            self.assertIn("exists but is a symlink/junction "
                          "or not a directory",
                          str(caught.exception))
            os.unlink(greeter_root)
            _cmd_install(self.app, self.app)
            packages.cmd_verify(self.app, self.app)

    def test_bom_package_file_locks_installs_and_runs(self):
        # A package .onx file saved with a UTF-8 BOM (entry
        # and a used helper alike) is ordinary source:
        # read_source keeps the BOM and the lexer drops one.
        # The held-byte override used to strip it, so the
        # override text differed from the on-disk source the
        # build snapshot hashes -- lock/install/verify
        # passed, then check/run failed the file as
        # tampered, and a doubled BOM slipped past the lock
        # check instead of failing it there.
        greeter = os.path.join(self.tmp, "greeter")
        with open(os.path.join(greeter, "helper.onx"),
                  "wb") as f:
            f.write(b"\xef\xbb\xbfdef f() -> int:\n"
                    b"    return 42\n")
        with open(os.path.join(greeter, "greeter.onx"),
                  "wb") as f:
            f.write(b"\xef\xbb\xbfimport helper\n\n"
                    b"def greet(name: str) -> str:\n"
                    b'    return "hello " + name + " " + '
                    b"str(helper.f())\n")
        self.lock_install()
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42", proc.stdout)
        # A doubled BOM is refused at lock, by name, and
        # the previous lock is left byte-for-byte.
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_bytes = f.read()
        with open(os.path.join(greeter, "greeter.onx"),
                  "wb") as f:
            f.write(b"\xef\xbb\xbf\xef\xbb\xbf"
                    b"def greet(name: str) -> str:\n"
                    b'    return "hello " + name\n')
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("duplicate byte-order mark",
                      proc.stderr)
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_bytes)

    def test_manifest_whitespace_and_lines_are_strict(self):
        # The manifest is a strict TOML subset: space/tab
        # separators and LF/CRLF lines only.  NBSP, form
        # feed, vertical tab and U+2028 as separators or
        # line breaks, a CR-only file, and a trailing or
        # doubled comma in a dependency table used to parse
        # (str.strip/splitlines/regex \s leniency) although
        # no other TOML reader takes those spellings for
        # the same manifest.
        base = ('[package]\nname = "app"\n'
                'version = "0.1.0"\nedition = 1\n'
                "[dependencies]\n"
                'greeter = { version = "1.0.0", '
                'path = "../greeter" }\n')
        for accepted in (base, base.replace("\n", "\r\n"),
                         base.replace("name =", "name\t=\t"),
                         base + "# comment\n"):
            manifest = packages.parse_manifest(
                accepted, "onx.toml")
            self.assertEqual(manifest["name"], "app")
        for rejected in (
                base.replace("\n", "\r"),
                base.replace("name =", "name\u00a0="),
                base.replace("\n", "\u2028", 1),
                base.replace("\n", "\x0c", 1),
                base.replace("name =", "name\x0b="),
                base.replace('path = "../greeter" }',
                             'path = "../greeter", }'),
                base.replace('version = "1.0.0", path',
                             'version = "1.0.0",, path')):
            with self.assertRaises(packages.PackageError):
                packages.parse_manifest(rejected, "onx.toml")

    def test_manifest_non_toml_spellings_are_refused(self):
        # The manifest is a strict TOML subset, so a
        # spelling no TOML reader takes must not parse
        # here either: edition = 01/0001 (leading zeros
        # are not a TOML integer), the JSON-only \/
        # string escape, surrogate \u escapes (lone or
        # paired), and raw control/DEL characters in a
        # comment or string all used to lock, although
        # tomllib refuses every one of them.
        base = ('[package]\nname = "app"\n'
                'version = "0.1.0"\nedition = 1\n'
                "[dependencies]\n"
                'greeter = { version = "1.0.0", '
                'path = "../greeter" }\n')
        for accepted in (
                base,
                # A \u escape for a real scalar is TOML.
                base.replace('"../greeter"',
                             '"\\u002e\\u002e/greeter"'),
                base.replace('"app"', '"app\\u0062"'),
                base + "# comment\twith tab\n"):
            parsed = packages.parse_manifest(
                accepted, "onx.toml")
            self.assertIn(parsed["name"], ("app", "appb"))
        for rejected in (
                base.replace("edition = 1", "edition = 01"),
                base.replace("edition = 1",
                             "edition = 0001"),
                base.replace('"../greeter"',
                             '"..\\/greeter"'),
                base.replace('"../greeter"',
                             '"../\\ud83d\\ude00"'),
                base.replace('"../greeter"',
                             '"../gree\\ud800ter"'),
                base + "# comment \x01\n",
                base + "# comment \x7f\n",
                base.replace('"../greeter"',
                             '"../gree\x7fter"'),
                base.replace("edition = 1",
                             "edition = 1\r# c\rx")):
            with self.assertRaises(packages.PackageError):
                packages.parse_manifest(rejected, "onx.toml")
        # End to end: the refused spelling writes no lock.
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0",
                         "../greeter")]).replace(
                             "edition = 1", "edition = 01"))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("leading zeros", proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))

    def test_deep_package_path_too_long_named_not_tamper(self):
        # A package near the declared 4096-character path
        # limit locks from its shallow source, but at this
        # project location its staged/installed spelling
        # crosses the OS path limit.  Install used to fail
        # mid-staging claiming the staged tree "changed
        # during install" (ENAMETOOLONG in the path-based
        # metadata check) with a useless retry fix; now
        # install and verify refuse up front with the real
        # cause, before .onx is even created.
        if not hasattr(os, "pathconf") or \
                "PC_PATH_MAX" not in os.pathconf_names:
            self.skipTest("no PC_PATH_MAX on this platform")
        limit = os.pathconf(self.app, "PC_PATH_MAX")
        staging_base = os.path.join(
            self.app, ".onx", ".staging-" + "0" * 16,
            "packages", "greeter")
        staging_len = len(os.fsencode(staging_base))
        installed_len = len(os.fsencode(os.path.join(
            self.app, ".onx", "packages", "greeter")))
        if staging_len + 64 >= limit:
            self.skipTest("project path already near limit")
        # Relative file path long enough that even the
        # installed spelling crosses the limit (the staged
        # one is longer still), short enough that the
        # source spelling (no .onx prefix) still fits and
        # locks.
        rel_target = limit - installed_len + 8
        dirs_len = rel_target - len("helper.onx") - 1
        count, extra = divmod(dirs_len, 8)
        parts = [f"d{i:06d}" for i in range(count)]
        parts[-1] += "x" * extra
        deep = os.path.join(self.tmp, "greeter", *parts)
        write(os.path.join(deep, "helper.onx"),
              "def f() -> int:\n    return 1\n")
        _cmd_lock(self.app, self.app)
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        self.assertIn("path limit", str(caught.exception))
        self.assertNotIn("changed during install",
                         str(caught.exception))
        self.assertFalse(os.path.lexists(
            os.path.join(self.app, ".onx")))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        self.assertIn("path limit", str(caught.exception))

    # --- owner approval 2027-01-02: header, mandatory
    # --- checker, installed-tree mode cap

    def test_packages_header_records_owner_approval(self):
        # The module header is the declared contract: it
        # records Abdullah's 2027-01-02 approval and the
        # settled decisions, and must never again claim
        # the slice is mere preparation with the owner
        # decisions unsettled.
        with open(os.path.join(ROOT, "packages.py"),
                  encoding="utf-8") as f:
            header = ast.get_docstring(ast.parse(f.read()))
        self.assertIsNotNone(header)
        for phrase in ("2027-01-02", "IN_PROGRESS",
                       "local sources only", "X.Y.Z",
                       "SHA-256", "before install",
                       "at verify", "conflicts",
                       "cycles refused", "allowlist",
                       "dangerous paths refused", "limits",
                       "onx pkg", "onx.toml", "onx.lock",
                       "ever executed", "allow_unchecked",
                       "0o755", "0o644"):
            self.assertIn(phrase, header)
        for stale in ("NOT settled", "NOT_STARTED",
                      "preparation", "not settled"):
            self.assertNotIn(stale, header)

    def test_lock_install_require_check_fn_or_flag(self):
        # Omitting check_fn used to skip the language
        # check silently, so the API locked/installed a
        # broken package unchecked.  Now omission refuses
        # before any write; only the declared
        # allow_unchecked=True flag skips, and a real
        # checker needs no flag.
        lock_path = os.path.join(self.app, "onx.lock")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_lock(self.app, self.app)
        self.assertEqual(caught.exception.code,
                         "ONX-E7404")
        self.assertIn("allow_unchecked",
                      str(caught.exception))
        self.assertFalse(os.path.exists(lock_path))
        checked = []

        def recording_check(path, context, name):
            checked.append(name)
            return None

        packages.cmd_lock(self.app, self.app,
                          check_fn=recording_check)
        self.assertTrue(checked)
        self.assertTrue(os.path.exists(lock_path))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_install(self.app, self.app)
        self.assertIn("allow_unchecked",
                      str(caught.exception))
        self.assertFalse(os.path.lexists(
            os.path.join(self.app, ".onx")))
        _m, _pkgs, totals, _r, _b = packages.cmd_install(
            self.app, self.app, allow_unchecked=True)
        self.assertEqual(totals, {"proven": 0,
                                  "unproven": 0,
                                  "broken": 0})
        before = self.installed_greeter()
        # Refusal also leaves an installed tree untouched.
        with self.assertRaises(packages.PackageError):
            packages.cmd_install(self.app, self.app)
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])

    def test_installed_tree_modes_capped_under_umask_0(self):
        # Creation modes are capped (dirs 0o755, files
        # 0o644): a umask of 0 must not leave the
        # installed tree world-writable, and a stricter
        # umask still wins over the cap.
        if sys.platform == "win32":
            self.skipTest("creation mode ignored on "
                          "Windows")
        original_umask = os.umask(0)
        try:
            _cmd_lock(self.app, self.app)
            _cmd_install(self.app, self.app)
        finally:
            os.umask(original_umask)
        base = os.path.join(self.app, ".onx", "packages")
        for path, expected in (
                (os.path.join(self.app, ".onx"), 0o755),
                (base, 0o755),
                (os.path.join(base, "greeter"), 0o755),
                (os.path.join(base, "greeter",
                              "greeter.onx"), 0o644),
                (os.path.join(base, "greeter",
                              "onx.toml"), 0o644),
                (os.path.join(self.app, "onx.lock"),
                 0o644)):
            self.assertEqual(
                os.stat(path).st_mode & 0o777, expected,
                path)
        for dirpath, dirnames, filenames in os.walk(
                os.path.join(self.app, ".onx")):
            for entry in dirnames + filenames:
                mode = os.lstat(os.path.join(
                    dirpath, entry)).st_mode & 0o777
                self.assertEqual(mode & 0o022, 0,
                                 (entry, oct(mode)))
        original_umask = os.umask(0o077)
        try:
            _cmd_install(self.app, self.app)
        finally:
            os.umask(original_umask)
        self.assertEqual(
            os.stat(os.path.join(
                base, "greeter")).st_mode & 0o777, 0o700)
        self.assertEqual(
            os.stat(os.path.join(
                base, "greeter",
                "greeter.onx")).st_mode & 0o777, 0o600)

    # --- owner closure decisions 2027-01-02 (5.4-11..14,
    # --- root tool dirs, concurrency, orphan staging)

    def test_root_tool_dirs_ignored_formally(self):
        # .git/__pycache__/.onx/.venv at a package ROOT
        # (and the root's own onx.lock/.git file, covered
        # by test_package_own_lock_and_git_file_ignored)
        # are formally ignored: not copied, not hashed
        # into the lock, never executed or checked --
        # whatever hostile content they hold.  The same
        # names nested inside the package are not ignored.
        self.lock_install()
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_bytes = f.read()
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, ".git", "config"),
              "[core]\n")
        write(os.path.join(greeter, ".git", "hooks",
                           "install.sh"),
              "#!/bin/sh\ntouch pwned\n")
        write(os.path.join(greeter, "__pycache__",
                           "greeter.cpython.pyc"), "junk")
        write(os.path.join(greeter, ".venv", "lib",
                           "evil.onx"),
              'print("side effect")\n')
        write(os.path.join(greeter, ".venv",
                           "install.sh"),
              "#!/bin/sh\ntouch pwned\n")
        write(os.path.join(greeter, ".onx", "packages",
                           "junk.onx"),
              'print("side effect")\n')
        write(os.path.join(self.tmp, "mathlib", ".git",
                           "HEAD"), "ref: refs/heads/x\n")
        _m, _p, _t, _r, bound = _cmd_lock(
            self.app, self.app,
            check_fn=onyx._pkg_check_fn)
        self.assertEqual(bound["warnings"], [])
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        _cmd_install(self.app, self.app,
                     check_fn=onyx._pkg_check_fn)
        installed = os.path.join(
            self.app, ".onx", "packages", "greeter")
        self.assertEqual(sorted(os.listdir(installed)),
                         ["greeter.onx", "onx.toml"])
        document = json.loads(lock_bytes)
        for pkg in document["packages"]:
            for rel in pkg["files"]:
                self.assertNotIn(".git/", rel)
                self.assertNotIn(".venv/", rel)
                self.assertNotIn("__pycache__/", rel)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp, "pwned")))
        # Churn inside the ignored trees is not tamper.
        write(os.path.join(greeter, ".git", "config"),
              "[core]\nchanged\n")
        packages.cmd_verify(self.app, self.app)
        # A root tool name as a symlink is ignored too,
        # never followed outside.
        outside = os.path.join(self.tmp, "outside-venv")
        write(os.path.join(outside, "evil.onx"),
              'print("side effect")\n')
        shutil.rmtree(os.path.join(greeter, ".venv"))
        try:
            os.symlink(outside,
                       os.path.join(greeter, ".venv"))
        except (OSError, NotImplementedError):
            pass
        else:
            _cmd_lock(self.app, self.app,
                      check_fn=onyx._pkg_check_fn)
            with open(os.path.join(self.app, "onx.lock"),
                      "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
            os.unlink(os.path.join(greeter, ".venv"))
        # Nested, the same names are ordinary content:
        # hidden dirs refused, a nested __pycache__ .pyc
        # a foreign file.
        write(os.path.join(greeter, "sub", ".venv",
                           "helper.onx"),
              "def helper() -> int:\n    return 1\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.package_files(greeter, "greeter")
        self.assertIn(".venv", str(caught.exception))
        shutil.rmtree(os.path.join(greeter, "sub"))
        write(os.path.join(greeter, "sub",
                           "__pycache__", "x.pyc"),
              "junk")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.package_files(greeter, "greeter")
        self.assertIn("x.pyc", str(caught.exception))

    def test_source_inside_git_or_venv_warns_explicitly(self):
        # 5.4-11: a source path through .git/.venv is
        # accepted with an explicit warning naming the
        # path at lock, install and verify -- never
        # refused, never silent.
        write(os.path.join(self.tmp, ".git", "mathlib",
                           "onx.toml"),
              manifest("mathlib", "2.0.0"))
        write(os.path.join(self.tmp, ".git", "mathlib",
                           "mathlib.onx"),
              "def double(x: int) -> int:\n"
              "    return x + x\n")
        write(os.path.join(self.tmp, ".venv", "greeter",
                           "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0",
                         "../../.git/mathlib")]))
        write(os.path.join(self.tmp, ".venv", "greeter",
                           "greeter.onx"),
              "import mathlib\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name\n')
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0",
                         "../.venv/greeter"),
                        ("mathlib", "2.0.0",
                         "../.git/mathlib")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('warning: package "greeter" '
                      'source "../.venv/greeter"',
                      proc.stdout)
        self.assertIn('warning: package "mathlib" '
                      'source "../.git/mathlib"',
                      proc.stdout)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('passes through a ".venv"',
                      proc.stdout)
        self.assertIn('passes through a ".git"',
                      proc.stdout)
        proc = self.onx("pkg", "verify", "--format",
                        "json", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["diagnostics"], [])
        self.assertIn('warning: package "greeter"',
                      envelope["output"])
        _m, _p, _t, _r, bound = packages.cmd_verify(
            self.app, self.app)
        self.assertEqual(len(bound["warnings"]), 2)

    def test_deleted_source_verified_from_installed(self):
        # 5.4-12: source deleted + installed copy matching
        # the lock byte for byte -> verify/check/run
        # proceed from the installed copy, announced;
        # lock/install still require the source; a
        # tampered installed copy or a present-but-changed
        # source still refuses.
        self.lock_install()
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            lock_bytes = f.read()
        before = self.installed_greeter()
        shutil.rmtree(os.path.join(self.tmp, "greeter"))
        # Mixed: mathlib present, greeter deleted.
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('package "greeter" source '
                      '"../greeter" is deleted',
                      proc.stdout)
        shutil.rmtree(os.path.join(self.tmp, "mathlib"))
        _manifest, pkgs = packages.verify_lock(
            self.app, self.app)
        self.assertEqual(
            {pkg["name"]: pkg.get("source_missing")
             for pkg in pkgs},
            {"greeter": True, "mathlib": True})
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('package "mathlib" source '
                      '"../mathlib" is deleted',
                      proc.stdout)
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("is deleted", proc.stderr)
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42", proc.stdout)
        self.assertIn("is deleted", proc.stderr)
        # Lock/install require the source itself.
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)
        self.assertEqual(self.installed_greeter(), before)
        self.assertEqual(self.staging_leftovers(), [])
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)
        with open(os.path.join(self.app, "onx.lock"),
                  "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        # Tampered installed copy: refused, named.
        installed = os.path.join(
            self.app, ".onx", "packages", "greeter",
            "greeter.onx")
        with open(installed, "ab") as f:
            f.write(b" ")
        proc = self.onx("pkg", "verify", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is deleted", proc.stderr)
        self.assertIn("hash mismatch", proc.stderr)
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 1)
        with open(installed, "wb") as f:
            f.write(before.encode("utf-8"))
        packages.cmd_verify(self.app, self.app)
        # Missing installed file: refused, named.
        os.unlink(os.path.join(
            self.app, ".onx", "packages", "mathlib",
            "mathlib.onx"))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        self.assertIn("mathlib", str(caught.exception))
        # A present-but-changed source is judged as
        # tampering, never papered over by the installed
        # copy.
        write(os.path.join(self.tmp, "greeter",
                           "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0",
                         "../mathlib")]))
        write(os.path.join(self.tmp, "greeter",
                           "greeter.onx"),
              before + "\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        self.assertIn("does not match",
                      str(caught.exception))

    def test_unique_stem_inside_package(self):
        # 5.4-13: subdirectory modules are named by stem,
        # unique inside the package, entry included; a
        # repeated stem is an explicit refusal naming
        # both files, at lock and in lock validation.
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "sub", "helper.onx"),
              "def bang() -> str:\n"
              '    return "!"\n')
        write(os.path.join(greeter, "deep", "helper.onx"),
              "def bang() -> str:\n"
              '    return "?"\n')
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        self.assertIn("sub/helper.onx", message)
        self.assertIn("deep/helper.onx", message)
        self.assertIn('stem "helper" is repeated',
                      message)
        self.assertFalse(os.path.exists(
            os.path.join(self.app, "onx.lock")))
        shutil.rmtree(os.path.join(greeter, "deep"))
        # The entry stem counts too.
        write(os.path.join(greeter, "sub", "greeter.onx"),
              "def own() -> int:\n    return 1\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(self.app, self.app)
        self.assertIn('stem "greeter" is repeated',
                      str(caught.exception))
        os.unlink(os.path.join(greeter, "sub",
                               "greeter.onx"))
        # A sibling submodule imports by its unique stem.
        write(os.path.join(greeter, "sub", "user.onx"),
              "import helper\n\n"
              "def user() -> str:\n"
              "    return helper.bang()\n")
        _cmd_lock(self.app, self.app,
                  check_fn=onyx._pkg_check_fn)
        _cmd_install(self.app, self.app,
                     check_fn=onyx._pkg_check_fn)
        packages.cmd_verify(self.app, self.app)
        # A hand-written lock repeating a stem is
        # malformed from the lock alone.
        document = self.sample_lock_document(files={
            "onx.toml": "0" * 64,
            "greeter.onx": "1" * 64,
            "sub/helper.onx": "2" * 64,
            "deep/helper.onx": "3" * 64})
        with self.assertRaises(
                packages.PackageError) as caught:
            packages._validate_lock(document, "onx.lock")
        self.assertIn("repeat the module stem",
                      str(caught.exception))

    def test_package_modules_import_by_stem_across_dirs(self):
        # 5.4-13 scope: a package's modules import each
        # other by unique stem across its directories --
        # entry from sub/, a submodule from the package
        # root and from another subdirectory, and a
        # declared dependency from a submodule -- at lock
        # and install check, in a consuming build, and
        # when the package source is checked directly.
        # The internal stem is not exported: the app
        # cannot import it, and an app-local module of
        # the same stem keeps its own meaning beside the
        # package's.
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "util.onx"),
              'def mark() -> str:\n    return "U"\n')
        write(os.path.join(greeter, "deep", "other.onx"),
              "import util\n"
              "import mathlib\n\n"
              "def mark() -> str:\n"
              '    return "O" + util.mark() + '
              "str(mathlib.double(1))\n")
        write(os.path.join(greeter, "sub", "helper.onx"),
              "from util import mark\n"
              "import other\n\n"
              "def bang() -> str:\n"
              '    return "H" + mark() + '
              "other.mark()\n")
        write(os.path.join(greeter, "greeter.onx"),
              "import mathlib\n"
              "import helper\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21)) + helper.bang()\n\n"
              'test "greet":\n'
              '    assert greet("x") == '
              '"hello x 42HUOU2"\n')
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world"))\n\n'
              'test "smoke":\n'
              '    assert greeter.greet("x") == '
              '"hello x 42HUOU2"\n')
        self.lock_install()
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42HUOU2", proc.stdout)
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # The context carries the scope per tree: the
        # installed package's stems under its installed
        # root, and no scope for the application root.
        _manifest, context, _pkgs = \
            packages.verify_installed(self.app, self.app)
        by_name = {item["name"]: item
                   for item in context["importers"]}
        self.assertTrue(by_name["greeter"]["modules"]
                        ["helper"].replace(os.sep, "/")
                        .endswith(".onx/packages/greeter/"
                                  "sub/helper.onx"))
        self.assertEqual(by_name["app"]["modules"], {})
        # A file inside the installed tree checked
        # directly imports across the package the same
        # way, and tampering with the installed internal
        # module fails the gate before any build.
        proc = self.onx(
            "check",
            "app/.onx/packages/greeter/sub/helper.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        installed_helper = os.path.join(
            self.app, ".onx", "packages", "greeter",
            "sub", "helper.onx")
        with open(installed_helper, "ab") as f:
            f.write(b" ")
        proc = self.onx("check", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("tampered", proc.stderr)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Not exported: no local helper in the app, so the
        # package's internal stem does not resolve there.
        write(os.path.join(self.app, "main.onx"),
              "import helper\n\n"
              "def main() -> None:\n"
              "    print(helper.bang())\n")
        proc = self.onx("check", "app/main.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn('cannot find module "helper"',
                      proc.stderr)
        # A local module of the same stem is not hijacked
        # by the package's, nor the package's by it: both
        # load, each import meaning its own tree's file.
        write(os.path.join(self.app, "helper.onx"),
              'def bang() -> str:\n    return "local"\n')
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n"
              "import helper\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world") + " " + '
              "helper.bang())\n")
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42HUOU2 local",
                      proc.stdout)
        os.unlink(os.path.join(self.app, "helper.onx"))
        # The package source checked directly (its own
        # lock, entry file and whole directory) judges
        # the same cross-directory imports.
        proc = self.onx("pkg", "lock", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "install", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", "greeter/greeter.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # A repeated stem in the directly checked source
        # is an ambiguous import naming both files, the
        # same refusal the lock gives the whole package
        # (test_unique_stem_inside_package).
        write(os.path.join(greeter, "deep", "helper.onx"),
              'def bang() -> str:\n    return "?"\n')
        proc = self.onx("check", "greeter/greeter.onx")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ambiguous import", proc.stderr)
        self.assertIn("sub/helper.onx", proc.stderr)
        self.assertIn("deep/helper.onx", proc.stderr)
        os.unlink(os.path.join(greeter, "deep",
                               "helper.onx"))

    def test_same_stem_scope_collisions(self):
        # Two packages may each own the same stem: each
        # entry imports its own package's module, with no
        # collision in one program.  An internal stem
        # colliding with a package locked only for
        # someone else resolves to the internal module
        # (not a ghost); declaring that package makes the
        # same import explicitly ambiguous from every
        # directory.  A sibling file planted beside the
        # importer during the lock check, carrying an
        # internal stem but not the package's module, is
        # refused instead of silently replacing it.
        greeter = os.path.join(self.tmp, "greeter")
        write(os.path.join(greeter, "sub", "helper.onx"),
              'def bang() -> str:\n    return "G"\n')
        write(os.path.join(greeter, "greeter.onx"),
              "import mathlib\n"
              "import helper\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21)) + helper.bang()\n")
        shouter = os.path.join(self.tmp, "shouter")
        write(os.path.join(shouter, "onx.toml"),
              manifest("shouter", "1.0.0"))
        write(os.path.join(shouter, "sub", "helper.onx"),
              'def bang() -> str:\n    return "S"\n')
        write(os.path.join(shouter, "shouter.onx"),
              "import helper\n\n"
              "def shout() -> str:\n"
              "    return helper.bang()\n")
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib"),
                        ("shouter", "1.0.0", "../shouter")]))
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n"
              "import shouter\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world") + " " + '
              "shouter.shout())\n")
        self.lock_install()
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42G S", proc.stdout)
        # Internal stem vs a package locked for the app
        # alone: greeter does not declare extra, so its
        # import extra is its own sub/extra.onx, while
        # the app's import extra is the declared package.
        extra = os.path.join(self.tmp, "extra")
        write(os.path.join(extra, "onx.toml"),
              manifest("extra", "1.0.0"))
        write(os.path.join(extra, "extra.onx"),
              'def mark() -> str:\n    return "pkg"\n')
        write(os.path.join(greeter, "sub", "extra.onx"),
              'def mark() -> str:\n    return "own"\n')
        write(os.path.join(greeter, "greeter.onx"),
              "import mathlib\n"
              "import helper\n"
              "import extra\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21)) + helper.bang() + "
              "extra.mark()\n")
        write(os.path.join(self.app, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0", "../greeter"),
                        ("mathlib", "2.0.0", "../mathlib"),
                        ("shouter", "1.0.0", "../shouter"),
                        ("extra", "1.0.0", "../extra")]))
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n"
              "import extra\n\n"
              "def main() -> None:\n"
              '    print(greeter.greet("world") + " " + '
              "extra.mark())\n")
        self.lock_install()
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42Gown pkg", proc.stdout)
        # Declaring extra in greeter makes its import
        # extra ambiguous -- internal module and declared
        # dependency under one name -- refused at lock
        # naming the internal file.
        write(os.path.join(greeter, "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0", "../mathlib"),
                        ("extra", "1.0.0", "../extra")]))
        proc = self.onx("pkg", "lock", "app")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ambiguous import", proc.stderr)
        self.assertIn("sub/extra.onx", proc.stderr)
        write(os.path.join(greeter, "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0", "../mathlib")]))
        # A sibling helper.onx planted beside the entry
        # during the lock check is not the package's
        # sub/helper.onx: ambiguous, never a silent
        # replacement of the held module.
        planted = os.path.join(greeter, "helper.onx")

        def planting_check(path, context, name,
                           held_bytes=None):
            if os.path.basename(path) == "greeter.onx" \
                    and not os.path.exists(planted):
                write(planted,
                      'def bang() -> str:\n'
                      '    return "planted"\n')
            try:
                return onyx._pkg_check_fn(
                    path, context, name, held_bytes)
            finally:
                if os.path.exists(planted):
                    os.unlink(planted)

        with self.assertRaises(onyx.OnyxError) as caught:
            _cmd_lock(self.app, self.app,
                      check_fn=planting_check)
        self.assertIn("ambiguous import",
                      str(caught.exception))
        self.assertIn("sub/helper.onx",
                      str(caught.exception))
        self.assertFalse(os.path.exists(planted))

    def test_lock_symlink_replaced_announced(self):
        # 5.4-14: pkg lock replaces an onx.lock symlink
        # itself, announced naming the target, never
        # writing through it; a link swapped in during
        # the write is preserved and refused instead.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        victim = os.path.join(self.tmp, "victim.txt")
        write(victim, "victim\n")
        victim_dir = os.path.join(self.tmp, "victim-dir")
        write(os.path.join(victim_dir, "keep.txt"),
              "keep\n")
        cases = [(victim, "victim\n"),
                 (os.path.join(self.tmp, "nowhere"),
                  None),
                 (victim_dir, None)]
        for target, victim_text in cases:
            os.unlink(lock)
            try:
                os.symlink(target, lock)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            proc = self.onx("pkg", "lock", "app")
            self.assertEqual(proc.returncode, 0,
                             proc.stderr)
            self.assertIn("replaced the link itself",
                          proc.stdout)
            self.assertIn(os.path.basename(target),
                          proc.stdout)
            self.assertFalse(os.path.islink(lock))
            with open(lock, "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
            if victim_text is not None:
                with open(target, encoding="utf-8") as f:
                    self.assertEqual(f.read(),
                                     victim_text)
        with open(os.path.join(victim_dir, "keep.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")
        # Swapped in during mkstemp over a regular lock:
        # preserved, named, target untouched.
        real_mkstemp = packages.tempfile.mkstemp
        swapped = []

        def swapping_mkstemp(*args, **kwargs):
            if not swapped:
                swapped.append(True)
                os.unlink(lock)
                os.symlink(victim, lock)
            return real_mkstemp(*args, **kwargs)

        with mock.patch.object(packages.tempfile,
                               "mkstemp",
                               swapping_mkstemp):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("changed during the lock write",
                      str(caught.exception))
        self.assertTrue(os.path.islink(lock))
        with open(victim, encoding="utf-8") as f:
            self.assertEqual(f.read(), "victim\n")
        self.assertEqual(
            [entry for entry in os.listdir(self.app)
             if entry.startswith(".onx-lock-")], [])

    def test_concurrent_pkg_operations_serialized(self):
        # lock/install hold one exclusive inter-process
        # project lock: a concurrent operation waits,
        # announced, and a bounded wait that expires is
        # an explicit failure having written nothing.
        self.direct_lock_install()
        holder = (
            "import sys, time\n"
            f"sys.path.insert(0, {ROOT!r})\n"
            "import packages\n"
            "with packages._project_operation_lock("
            f"{self.app!r}, {self.app!r}, 'install', "
            "'x'):\n"
            "    print('ready', flush=True)\n"
            "    time.sleep(1.2)\n")
        proc = subprocess.Popen(
            [sys.executable, "-c", holder],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(),
                             "ready")
            waits = []
            with mock.patch.object(
                    packages,
                    "_PKG_LOCK_TIMEOUT_SECONDS", 0.3):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_install(
                        self.app, self.app,
                        on_wait=waits.append)
            self.assertIn("still running",
                          str(caught.exception))
            self.assertTrue(any(
                "waiting:" in wait for wait in waits),
                waits)
            self.assertEqual(self.staging_leftovers(), [])
            # Waiting for the holder to finish succeeds,
            # announced the same way.
            waits = []
            _cmd_lock(self.app, self.app,
                      on_wait=waits.append)
            self.assertTrue(any(
                "waiting:" in wait for wait in waits),
                waits)
        finally:
            proc.wait(timeout=30)
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual(proc.returncode, 0)
        packages.cmd_verify(self.app, self.app)
        # Re-entering on the same project from inside an
        # operation is refused by name, never a deadlock.
        def nested(path, context, name):
            return _cmd_lock(self.app, self.app)

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_lock(self.app, self.app,
                      check_fn=nested)
        self.assertIn("from inside another pkg",
                      str(caught.exception))

    def test_orphan_staging_recovered_next_install(self):
        # A staging tree orphaned by a killed install is
        # removed and announced by the next install;
        # anything not provably staging-shaped -- a
        # symlink, foreign content, a .previous- tree --
        # is preserved and refused by name.
        self.direct_lock_install()
        onx_dir = os.path.join(self.app, ".onx")
        orphan_name = ".staging-0123456789abcdef"
        orphan = os.path.join(onx_dir, orphan_name)
        write(os.path.join(orphan, "packages",
                           "greeter", "greeter.onx"),
              "partial")
        os.makedirs(os.path.join(
            orphan, "packages", "greeter", "sub"))
        if sys.platform != "win32":
            os.chmod(orphan, 0o700)
            for dirpath, dirnames, filenames in \
                    os.walk(orphan):
                for entry in dirnames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o755)
                for entry in filenames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o644)
        proc = self.onx("pkg", "install", "app")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("recovered: removed orphan staging "
                      f'tree ".onx/{orphan_name}"',
                      proc.stdout)
        self.assertFalse(os.path.lexists(orphan))
        packages.cmd_verify(self.app, self.app)
        # A staging-named symlink is never followed or
        # deleted through.
        outside = os.path.join(self.tmp, "outside-tree")
        write(os.path.join(outside, "keep.txt"),
              "keep\n")
        try:
            os.symlink(outside, orphan)
        except (OSError, NotImplementedError):
            pass
        else:
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
            self.assertIn(orphan_name,
                          str(caught.exception))
            self.assertTrue(os.path.islink(orphan))
            with open(os.path.join(outside, "keep.txt"),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep\n")
            os.unlink(orphan)
        # Foreign content inside a staging-shaped name:
        # preserved, refused by name.
        write(os.path.join(orphan, "packages",
                           "greeter", "evil.txt"),
              "evil\n")
        if sys.platform != "win32":
            os.chmod(orphan, 0o700)
            for dirpath, dirnames, filenames in \
                    os.walk(orphan):
                for entry in dirnames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o755)
                for entry in filenames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o644)
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        self.assertIn("evil.txt", str(caught.exception))
        with open(os.path.join(orphan, "packages",
                               "greeter", "evil.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "evil\n")
        shutil.rmtree(orphan)
        # A .previous- tree is not staging: untouched.
        previous = os.path.join(
            onx_dir, ".previous-0123456789abcdef")
        write(os.path.join(previous, "greeter",
                           "greeter.onx"), "old\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        self.assertIn(".previous-", str(caught.exception))
        self.assertTrue(os.path.exists(os.path.join(
            previous, "greeter", "greeter.onx")))
        shutil.rmtree(previous)
        # Recovery is announced even when the install
        # then fails for another reason.
        write(os.path.join(orphan, "packages",
                           "greeter", "greeter.onx"),
              "partial")
        if sys.platform != "win32":
            os.chmod(orphan, 0o700)
            for dirpath, dirnames, filenames in \
                    os.walk(orphan):
                for entry in dirnames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o755)
                for entry in filenames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o644)

        def boom(path, context, name):
            raise RuntimeError("check exploded")

        with self.assertRaises(RuntimeError) as caught:
            _cmd_install(self.app, self.app,
                         check_fn=boom)
        self.assertIn("check exploded",
                      str(caught.exception))
        self.assertIn("recovered: removed orphan staging",
                      str(caught.exception))
        self.assertFalse(os.path.lexists(orphan))
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)

    def make_orphan_staging(self, name, evil=False):
        orphan = os.path.join(self.app, ".onx", name)
        write(os.path.join(
            orphan, "packages", "greeter",
            "evil.txt" if evil else "greeter.onx"),
            "evil\n" if evil else "partial")
        if sys.platform != "win32":
            os.chmod(orphan, 0o700)
            for dirpath, dirnames, filenames in \
                    os.walk(orphan):
                for entry in dirnames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o755)
                for entry in filenames:
                    os.chmod(os.path.join(dirpath, entry),
                             0o644)
        return orphan

    def test_deleted_source_lock_source_tamper_refused(self):
        # A tampered canonical ``source`` in onx.lock
        # must not verify from the installed copy once
        # the real source is deleted: the deleted
        # target's location is judged lexically against
        # the path the declaring manifest (bound by its
        # locked hash) actually declares.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        shutil.rmtree(os.path.join(self.tmp, "greeter"))
        shutil.rmtree(os.path.join(self.tmp, "mathlib"))
        # Untampered: the declared paths name the locked
        # sources, so deleted-source verify still works.
        packages.cmd_verify(self.app, self.app)
        document = json.loads(lock_bytes)
        self.assertEqual(
            document["packages"][0]["name"], "greeter")
        document["packages"][0]["source"] = "../../etc"
        with open(lock, "wb") as f:
            f.write(packages._lock_bytes(document))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        message = str(caught.exception)
        self.assertIn('"../../etc"', message)
        self.assertIn('"../greeter"', message)
        self.assertIn("lexically", message)
        proc = self.onx("pkg", "verify", "--format",
                        "json", "app")
        self.assertEqual(proc.returncode, 1)
        envelope = json.loads(proc.stdout)
        self.assertIn(
            "../../etc",
            envelope["diagnostics"][0]["message"]["en"])

    def test_inaccessible_source_is_not_deleted(self):
        # A present-but-changed source behind a chmod 000
        # parent is inaccessible, not deleted: verify
        # refuses explicitly instead of blessing the
        # installed copy as a deleted source.
        if sys.platform == "win32":
            self.skipTest("POSIX permissions")
        wrap = os.path.join(self.tmp, "wrap")
        write(os.path.join(wrap, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0",
                         "../../mathlib")]))
        write(os.path.join(wrap, "greeter", "greeter.onx"),
              "import mathlib\n\n"
              "def greet(name: str) -> str:\n"
              "    return name\n")
        app2 = os.path.join(self.tmp, "app2")
        write(os.path.join(app2, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0",
                         "../wrap/greeter"),
                        ("mathlib", "2.0.0",
                         "../mathlib")]))
        write(os.path.join(app2, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet('x'))\n")
        _cmd_lock(app2, app2)
        _cmd_install(app2, app2)
        with open(os.path.join(
                wrap, "greeter", "greeter.onx"),
                "a", encoding="utf-8") as f:
            f.write("\n# changed behind permissions\n")
        # Readable by the verifying user everywhere
        # except through the locked parent.
        for dirpath, _dirnames, filenames in \
                os.walk(self.tmp):
            os.chmod(dirpath, 0o755)
            for entry in filenames:
                os.chmod(os.path.join(dirpath, entry),
                         0o644)
        os.chmod(wrap, 0o000)
        self.addCleanup(
            lambda: os.path.isdir(wrap)
            and os.chmod(wrap, 0o755))
        if hasattr(os, "getuid") and os.getuid() == 0:
            # Root ignores the mode bits: verify as
            # nobody, from copies nobody can read (the
            # workspace itself is not traversable).
            import pwd
            try:
                pwd.getpwnam("nobody")
            except KeyError:
                self.skipTest("no nobody user")
            for module in ("packages.py",
                           "fingerprint.py"):
                shutil.copy(os.path.join(ROOT, module),
                            os.path.join(self.tmp, module))
                os.chmod(os.path.join(self.tmp, module),
                         0o644)
            code = (
                "import sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import packages\n"
                "try:\n"
                "    packages.cmd_verify(sys.argv[2],"
                " sys.argv[2])\n"
                "except packages.PackageError as e:\n"
                "    print(e.message_en)\n"
                "    raise SystemExit(3)\n"
                "print('verified')\n")
            proc = subprocess.run(
                [sys.executable, "-c", code, self.tmp,
                 app2],
                capture_output=True, text=True,
                timeout=180, user="nobody")
        else:
            proc = self.onx("pkg", "verify", "app2")
        output = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, output)
        self.assertIn("inaccessible is not deleted",
                      output)
        self.assertNotIn("\nverified", output)

    def test_orphan_recovery_announced_on_early_failure(self):
        # The recovery announcement reaches the error
        # even when the install fails immediately after
        # recovery: a .previous- tree refusing the
        # inventory, or a second malicious orphan
        # refusing inside recovery itself.  Text and
        # JSON alike; the sound orphan is gone either
        # way, so its removal is never silent.
        self.direct_lock_install()
        onx_dir = os.path.join(self.app, ".onx")
        name = ".staging-0123456789abcdef"
        orphan = self.make_orphan_staging(name)
        previous = os.path.join(
            onx_dir, ".previous-0123456789abcdef")
        write(os.path.join(previous, "greeter",
                           "greeter.onx"), "old\n")
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        message = str(caught.exception)
        self.assertFalse(os.path.lexists(orphan))
        self.assertIn("recovered: removed orphan staging",
                      message)
        self.assertIn(name, message)
        self.assertIn(".previous-", message)
        self.assertEqual(
            caught.exception.data.get(
                "recovered_orphan_staging"),
            [f".onx/{name}"])
        # The same announcement in the JSON envelope.
        orphan = self.make_orphan_staging(name)
        proc = self.onx("pkg", "install", "--format",
                        "json", "app")
        self.assertEqual(proc.returncode, 1)
        envelope = json.loads(proc.stdout)
        diagnostic = envelope["diagnostics"][0]
        self.assertIn("recovered: removed orphan staging",
                      diagnostic["message"]["en"])
        self.assertIn(name, diagnostic["message"]["en"])
        # (The registry filters diagnostic data keys;
        # the announcement itself rides in the JSON
        # message above, and in the API error data
        # asserted earlier.)
        self.assertFalse(os.path.lexists(orphan))
        shutil.rmtree(previous)
        # A second, malicious orphan: the sound one
        # (sorted first) is removed and announced, the
        # malicious one preserved and named.
        good_name = ".staging-aaaaaaaaaaaaaaaa"
        evil_name = ".staging-ffffffffffffffff"
        good = self.make_orphan_staging(good_name)
        evil = self.make_orphan_staging(evil_name,
                                        evil=True)
        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app)
        message = str(caught.exception)
        self.assertFalse(os.path.lexists(good))
        self.assertTrue(os.path.lexists(evil))
        self.assertIn("recovered: removed orphan staging",
                      message)
        self.assertIn(good_name, message)
        self.assertIn("evil.txt", message)
        self.assertEqual(
            caught.exception.data.get(
                "recovered_orphan_staging"),
            [f".onx/{good_name}"])
        shutil.rmtree(evil)
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)

    def test_orphan_staging_executable_file_refused(self):
        # Staging files are written mode-capped at 0644:
        # an orphan file carrying any execute or special
        # bit (4755/755/711) is not provably this tool's
        # tree -- preserved and refused, never deleted.
        if sys.platform == "win32":
            self.skipTest("POSIX modes")
        self.direct_lock_install()
        name = ".staging-0123456789abcdef"
        for mode in (0o4755, 0o755, 0o711):
            orphan = self.make_orphan_staging(name)
            staged = os.path.join(
                orphan, "packages", "greeter",
                "greeter.onx")
            os.chmod(staged, mode)
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
            self.assertIn("staging cap",
                          str(caught.exception))
            self.assertTrue(os.path.lexists(staged))
            self.assertEqual(
                os.lstat(staged).st_mode & 0o7777, mode)
            with open(staged, encoding="utf-8") as f:
                self.assertEqual(f.read(), "partial")
            shutil.rmtree(orphan)
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)

    def test_lock_link_swapped_in_write_window_preserved(self):
        # A lock link swapped in the re-check -> install
        # window is never silently deleted and the
        # warning never names the wrong link: the
        # previous entry is moved aside and verified,
        # the new lock linked in without overwriting.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        victim = os.path.join(self.tmp, "victim.txt")
        write(victim, "victim\n")
        other = os.path.join(self.tmp, "other.txt")
        write(other, "other\n")

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def plant_link(target):
            if os.path.lexists(lock):
                os.unlink(lock)
            try:
                os.symlink(target, lock)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

        # Swapped inside os.replace: the lock install
        # no longer overwrites by replace, so the
        # captured link is the one replaced and named.
        plant_link(victim)
        real_replace = os.replace
        swapped = []

        def swapping_replace(src, dst, *args, **kwargs):
            if not swapped and \
                    os.path.basename(str(dst)) == "onx.lock":
                swapped.append(True)
                plant_link(other)
            return real_replace(src, dst, *args, **kwargs)

        with mock.patch.object(packages.os, "replace",
                               swapping_replace):
            result = _cmd_lock(self.app, self.app)
        warnings = result[4]["warnings"]
        self.assertTrue(any(
            "victim.txt" in warning
            for warning in warnings), warnings)
        self.assertFalse(any(
            "other.txt" in warning
            for warning in warnings), warnings)
        self.assertFalse(os.path.islink(lock))
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        self.assertEqual(leftovers(), [])
        # Swapped in the move-aside window itself: the
        # swapped link is detected, restored in place
        # and described as found; nothing is deleted.
        for previous_target in (victim, None):
            if previous_target is None:
                pass  # regular lock from the case above
            else:
                plant_link(previous_target)
            real_rename = os.rename
            swapped = []

            def swapping_rename(src, dst, *args,
                                **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    plant_link(other)
                return real_rename(src, dst, *args,
                                   **kwargs)

            with mock.patch.object(packages.os, "rename",
                                   swapping_rename):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            message = str(caught.exception)
            self.assertIn("changed during the lock write",
                          message)
            self.assertIn("other.txt", message)
            self.assertTrue(os.path.islink(lock))
            self.assertEqual(readlink_plain(lock), other)
            self.assertEqual(leftovers(), [])
            os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)
        # Planted where no lock was, in the link-in
        # window: preserved in place and named.
        os.unlink(lock)
        real_link = os.link
        planted = []

        def planting_link(src, dst, *args, **kwargs):
            if not planted and \
                    os.path.basename(str(dst)) == "onx.lock":
                planted.append(True)
                plant_link(other)
            return real_link(src, dst, *args, **kwargs)

        with mock.patch.object(packages.os, "link",
                               planting_link):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        self.assertIn("other.txt", str(caught.exception))
        self.assertTrue(os.path.islink(lock))
        self.assertEqual(readlink_plain(lock), other)
        self.assertEqual(leftovers(), [])
        for target, text in ((victim, "victim\n"),
                             (other, "other\n")):
            with open(target, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)

    def test_lock_restore_no_overwrite_third_entry(self):
        # Re-review break A: restoring the moved-aside
        # entry checked the lock name absent and then
        # renamed back, overwriting a third entry
        # planted in that window and deleting it
        # silently.  Restore is no-replace now
        # (os.link/os.symlink; a directory is left at
        # its named backup), so the planted entry and
        # the aside entry are both preserved and named.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        other = os.path.join(self.tmp, "other.txt")
        write(other, "other\n")
        third = os.path.join(self.tmp, "third.txt")
        write(third, "third\n")

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def reset():
            for entry in leftovers():
                path = os.path.join(self.app, entry)
                if os.path.isdir(path) and \
                        not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            if os.path.lexists(lock):
                if os.path.isdir(lock) and \
                        not os.path.islink(lock):
                    shutil.rmtree(lock)
                else:
                    os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        real_rename = os.rename
        real_symlink = os.symlink

        def plant_link(target):
            if os.path.lexists(lock):
                os.unlink(lock)
            try:
                real_symlink(target, lock)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

        # A symlink swapped in during the move-aside,
        # then a third link planted in the restore
        # window itself: neither is overwritten.
        swapped = []

        def swapping_rename(src, dst, *args, **kwargs):
            if not swapped and \
                    os.path.basename(str(src)) == "onx.lock":
                swapped.append(True)
                plant_link(other)
            return real_rename(src, dst, *args, **kwargs)

        def planting_symlink(src, dst, *args, **kwargs):
            if os.path.basename(str(dst)) == "onx.lock" \
                    and not os.path.lexists(lock):
                real_symlink(third, lock)
            return real_symlink(src, dst, *args, **kwargs)

        with mock.patch.object(packages.os, "rename",
                               swapping_rename), \
                mock.patch.object(packages.os, "symlink",
                                  planting_symlink):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        self.assertIn("other.txt", message)
        self.assertIn("third.txt", message)
        self.assertTrue(os.path.islink(lock))
        self.assertEqual(readlink_plain(lock), third)
        backups = leftovers()
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], message)
        self.assertEqual(
            readlink_plain(os.path.join(self.app, backups[0])),
            other)
        reset()
        # A regular stranger swapped in during the
        # move-aside, third link planted in the restore
        # os.link window: both preserved the same way.
        real_link = os.link
        swapped = []

        def swapping_rename_regular(src, dst, *args,
                                    **kwargs):
            if not swapped and \
                    os.path.basename(str(src)) == "onx.lock":
                swapped.append(True)
                write(lock, "stranger\n")
            return real_rename(src, dst, *args, **kwargs)

        def planting_link(src, dst, *args, **kwargs):
            if os.path.basename(str(dst)) == "onx.lock" \
                    and os.path.basename(
                        str(src)).startswith(
                            ".onx-lock-prev-") \
                    and not os.path.lexists(lock):
                real_symlink(third, lock)
            return real_link(src, dst, *args, **kwargs)

        with mock.patch.object(
                packages.os, "rename",
                swapping_rename_regular), \
                mock.patch.object(packages.os, "link",
                                  planting_link):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        self.assertIn("third.txt", message)
        self.assertEqual(readlink_plain(lock), third)
        backups = leftovers()
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], message)
        with open(os.path.join(self.app, backups[0]),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "stranger\n")
        reset()
        # A directory swapped in has no no-replace
        # restore spelling: it is left at its named
        # backup, contents intact, never renamed back
        # over the lock name.
        swapped = []

        def swapping_rename_dir(src, dst, *args, **kwargs):
            if not swapped and \
                    os.path.basename(str(src)) == "onx.lock":
                swapped.append(True)
                os.unlink(lock)
                write(os.path.join(lock, "keep.txt"),
                      "keep\n")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(packages.os, "rename",
                               swapping_rename_dir):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        self.assertFalse(os.path.lexists(lock))
        backups = leftovers()
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], message)
        with open(os.path.join(self.app, backups[0],
                               "keep.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")
        reset()
        _cmd_lock(self.app, self.app)
        self.assertEqual(leftovers(), [])

    def test_lock_restore_left_names_current_occupant(self):
        # Third re-review, diagnostic break:
        # restore_no_overwrite preserved a third entry
        # occupying onx.lock but named/described it
        # only in the FileExistsError branches.  In
        # four other windows the aside entry was
        # described while the entry actually sitting
        # at onx.lock stayed invisible: swapped in
        # after a successful restore symlink (1) or
        # os.link (2) but before verification,
        # planted before the rename_noreplace
        # fallback after link/symlink failed with
        # PermissionError (3, both spellings), and
        # present while a moved-aside directory was
        # judged (4).  left() describes the current
        # occupant on every path now; each window
        # below fails without that description.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        other = os.path.join(self.tmp, "other.txt")
        write(other, "other\n")
        third = os.path.join(self.tmp, "third.txt")
        write(third, "third\n")
        real_rename = os.rename
        real_symlink = os.symlink
        real_link = os.link

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def reset():
            for entry in leftovers():
                path = os.path.join(self.app, entry)
                if os.path.isdir(path) and \
                        not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            if os.path.lexists(lock):
                if os.path.isdir(lock) and \
                        not os.path.islink(lock):
                    shutil.rmtree(lock)
                else:
                    os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        def plant_link(target):
            if os.path.lexists(lock):
                os.unlink(lock)
            try:
                real_symlink(target, lock)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

        def assert_third_named(message):
            self.assertIn("third.txt", message)
            self.assertIn("symlink/junction to", message)
            self.assertTrue(os.path.islink(lock))
            self.assertEqual(readlink_plain(lock), third)
            backups = leftovers()
            self.assertEqual(len(backups), 1)
            self.assertIn(backups[0], message)
            return backups[0]

        def swap_in_link_stranger():
            swapped = []

            def swapping_rename(src, dst, *args,
                                **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    plant_link(other)
                return real_rename(src, dst, *args,
                                   **kwargs)
            return swapping_rename

        def swap_in_regular_stranger():
            swapped = []

            def swapping_rename(src, dst, *args,
                                **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    write(lock, "stranger\n")
                return real_rename(src, dst, *args,
                                   **kwargs)
            return swapping_rename

        # (1) Third swapped in after the restore
        # symlink succeeds, before its verification.
        done = []

        def swapping_symlink(src, dst, *args, **kwargs):
            result = real_symlink(src, dst, *args,
                                  **kwargs)
            if not done and str(src) == other and \
                    os.path.basename(str(dst)) == \
                    "onx.lock":
                done.append(True)
                os.unlink(lock)
                real_symlink(third, lock)
            return result

        with mock.patch.object(
                packages.os, "rename",
                swap_in_link_stranger()), \
                mock.patch.object(packages.os, "symlink",
                                  swapping_symlink):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        backup = assert_third_named(message)
        self.assertIn("other.txt", message)
        self.assertEqual(
            readlink_plain(os.path.join(self.app, backup)),
            other)
        reset()
        # (2) The same after os.link restores a
        # regular aside entry.
        done = []

        def swapping_link(src, dst, *args, **kwargs):
            result = real_link(src, dst, *args, **kwargs)
            if not done and \
                    os.path.basename(str(dst)) == \
                    "onx.lock" and \
                    os.path.basename(
                        str(src)).startswith(
                            ".onx-lock-prev-"):
                done.append(True)
                os.unlink(lock)
                real_symlink(third, lock)
            return result

        with mock.patch.object(
                packages.os, "rename",
                swap_in_regular_stranger()), \
                mock.patch.object(packages.os, "link",
                                  swapping_link):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        backup = assert_third_named(str(caught.exception))
        with open(os.path.join(self.app, backup),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "stranger\n")
        reset()
        # (3) Restore symlink fails with
        # PermissionError and a third entry is
        # planted before the rename_noreplace
        # fallback, which then refuses the occupied
        # name: the occupant blocking it is named.
        def failing_symlink(src, dst, *args, **kwargs):
            if str(src) == other and \
                    os.path.basename(str(dst)) == \
                    "onx.lock" and \
                    not os.path.lexists(lock):
                real_symlink(third, lock)
                raise PermissionError(
                    13, "Permission denied")
            return real_symlink(src, dst, *args,
                                **kwargs)

        with mock.patch.object(
                packages.os, "rename",
                swap_in_link_stranger()), \
                mock.patch.object(packages.os, "symlink",
                                  failing_symlink):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        backup = assert_third_named(message)
        self.assertIn("restoring it failed", message)
        self.assertEqual(
            readlink_plain(os.path.join(self.app, backup)),
            other)
        reset()
        # (3, regular spelling) os.link fails the
        # same way, third planted before the
        # fallback rename.
        def failing_link(src, dst, *args, **kwargs):
            if os.path.basename(str(dst)) == \
                    "onx.lock" and \
                    os.path.basename(
                        str(src)).startswith(
                            ".onx-lock-prev-"):
                if not os.path.lexists(lock):
                    real_symlink(third, lock)
                raise PermissionError(
                    13, "Permission denied")
            return real_link(src, dst, *args, **kwargs)

        with mock.patch.object(
                packages.os, "rename",
                swap_in_regular_stranger()), \
                mock.patch.object(packages.os, "link",
                                  failing_link):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        backup = assert_third_named(message)
        self.assertIn("restoring it failed", message)
        with open(os.path.join(self.app, backup),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "stranger\n")
        reset()
        # (4) A directory moved aside, third entry
        # occupying onx.lock throughout the restore
        # check: both are named, neither touched.
        swapped = []

        def swapping_rename_dir(src, dst, *args,
                                **kwargs):
            if not swapped and \
                    os.path.basename(str(src)) == \
                    "onx.lock":
                swapped.append(True)
                os.unlink(lock)
                write(os.path.join(lock, "keep.txt"),
                      "keep\n")
                result = real_rename(src, dst, *args,
                                     **kwargs)
                real_symlink(third, lock)
                return result
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(packages.os, "rename",
                               swapping_rename_dir):
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_lock(self.app, self.app)
        message = str(caught.exception)
        backup = assert_third_named(message)
        self.assertIn("a directory", message)
        with open(os.path.join(self.app, backup,
                               "keep.txt"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")
        reset()
        for target, text in ((other, "other\n"),
                             (third, "third\n")):
            with open(target, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
        _cmd_lock(self.app, self.app)
        self.assertEqual(leftovers(), [])

    def test_lock_restore_left_occupant_snapshot_races(self):
        # Fourth re-review, diagnostic break in left()
        # itself: the occupant description was a single
        # stat -> describe with "now" wording, so an
        # occupant swapped between the stat and the
        # readlink was invented (a link swapped for a
        # directory or removed described as a symlink
        # to ""), a third link swapped for a fourth
        # or an entry planted after an absent stat was
        # described stale, and a PermissionError from
        # the occupant stat escaped left() hiding the
        # backup name and the occupant behind a
        # generic message.  left() now re-stats and
        # compares identity in a bounded loop,
        # re-describing on change; on exhaustion or
        # inspection failure it claims no occupant
        # description and still names the lock path
        # and the backup.  Each form below fails
        # without that.  The moved-aside entry is a
        # directory in every case, so left() is the
        # path that must describe the occupant.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        third = os.path.join(self.tmp, "third.txt")
        write(third, "third\n")
        fourth = os.path.join(self.tmp, "fourth.txt")
        write(fourth, "fourth\n")
        real_rename = os.rename
        real_symlink = os.symlink
        real_readlink = os.readlink
        real_stat = os.stat
        real_lstat = os.lstat
        armed = [False]

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def reset():
            armed[0] = False
            for entry in leftovers():
                path = os.path.join(self.app, entry)
                if os.path.isdir(path) and \
                        not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            if os.path.lexists(lock):
                if os.path.isdir(lock) and \
                        not os.path.islink(lock):
                    shutil.rmtree(lock)
                else:
                    os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        def backup_named(message):
            backups = leftovers()
            self.assertEqual(len(backups), 1)
            self.assertIn(backups[0], message)
            with open(os.path.join(
                    self.app, backups[0], "keep.txt"),
                    encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep\n")
            return backups[0]

        def swapping_rename_dir(plant):
            swapped = []

            def swapping_rename(src, dst, *args,
                                **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    os.unlink(lock)
                    write(os.path.join(lock, "keep.txt"),
                          "keep\n")
                    result = real_rename(src, dst, *args,
                                         **kwargs)
                    if plant:
                        try:
                            real_symlink(third, lock)
                        except (OSError,
                                NotImplementedError):
                            self.skipTest(
                                "symlinks unavailable")
                    armed[0] = True
                    return result
                return real_rename(src, dst, *args,
                                   **kwargs)
            return swapping_rename

        def stat_patches(mode):
            state = {"count": 0, "done": False}

            def wrap(real):
                def wrapper(path, *args, **kwargs):
                    if armed[0] and os.path.basename(
                            str(path)) == "onx.lock":
                        state["count"] += 1
                        if mode == "plant_after_absent" \
                                and not state["done"]:
                            try:
                                return real(path, *args,
                                            **kwargs)
                            except FileNotFoundError:
                                state["done"] = True
                                real_symlink(third, lock)
                                raise
                        if mode == "fail_first" and \
                                state["count"] == 1:
                            raise PermissionError(
                                13, "Permission denied")
                        if mode == "fail_recheck" and \
                                state["count"] == 2:
                            raise PermissionError(
                                13, "Permission denied")
                    return real(path, *args, **kwargs)
                return wrapper
            return [
                mock.patch.object(packages.os, "stat",
                                  wrap(real_stat)),
                mock.patch.object(packages.os, "lstat",
                                  wrap(real_lstat))]

        def run_case(plant=True, readlink_hook=None,
                     stat_mode=None):
            reset()
            patches = [mock.patch.object(
                packages.os, "rename",
                swapping_rename_dir(plant))]
            if readlink_hook is not None:
                patches.append(mock.patch.object(
                    packages.os, "readlink",
                    readlink_hook))
            if stat_mode is not None:
                patches.extend(stat_patches(stat_mode))
            with contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            return (str(caught.exception),
                    caught.exception.message_ar)

        def occupant_readlink(hook):
            def wrapper(path, *args, **kwargs):
                if armed[0] and os.path.basename(
                        str(path)) == "onx.lock":
                    return hook(path, args, kwargs)
                return real_readlink(path, *args,
                                     **kwargs)
            return wrapper

        # (A1) Link swapped for a directory between
        # the occupant stat and its readlink: the
        # directory is described, never a symlink
        # to "".
        with self.subTest(case="link swapped for dir"):
            done = []

            def swap_for_dir(path, args, kwargs):
                if not done:
                    done.append(True)
                    os.unlink(lock)
                    write(os.path.join(
                        lock, "occupant.txt"),
                        "occupant\n")
                return real_readlink(path, *args,
                                     **kwargs)

            message, _ar = run_case(
                readlink_hook=occupant_readlink(
                    swap_for_dir))
            backup_named(message)
            self.assertIn("when inspected was a "
                          "directory", message)
            self.assertNotIn('symlink/junction to ""',
                             message)
            self.assertNotIn("third.txt", message)
            with open(os.path.join(lock, "occupant.txt"),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), "occupant\n")
        # (A2) Link removed in the same window: no
        # entry at inspection, never a symlink to "".
        with self.subTest(case="link removed"):
            done = []

            def remove_link(path, args, kwargs):
                if not done:
                    done.append(True)
                    os.unlink(lock)
                return real_readlink(path, *args,
                                     **kwargs)

            message, _ar = run_case(
                readlink_hook=occupant_readlink(
                    remove_link))
            backup_named(message)
            self.assertIn("no entry was at", message)
            self.assertIn("when inspected", message)
            self.assertNotIn('symlink/junction to ""',
                             message)
            self.assertNotIn("third.txt", message)
            self.assertFalse(os.path.lexists(lock))
        # (A3) Third link swapped for a fourth after
        # its target was read: the fourth, the last
        # stable snapshot, is described -- not the
        # stale third under "now" wording.
        with self.subTest(case="third swapped fourth"):
            done = []

            def swap_for_fourth(path, args, kwargs):
                target = real_readlink(path, *args,
                                       **kwargs)
                if not done:
                    done.append(True)
                    os.unlink(lock)
                    real_symlink(fourth, lock)
                return target

            message, message_ar = run_case(
                readlink_hook=occupant_readlink(
                    swap_for_fourth))
            backup_named(message)
            self.assertIn("fourth.txt", message)
            self.assertNotIn("third.txt", message)
            self.assertIn("when inspected", message)
            self.assertIn("last stable inspection "
                          "snapshot", message)
            self.assertNotIn("now at", message)
            self.assertIn("عند الفحص", message_ar)
            self.assertEqual(readlink_plain(lock), fourth)
        # (A4) Entry planted after the occupant stat
        # found nothing: the planted entry is
        # described, not a stale "no entry now".
        with self.subTest(case="planted after absent"):
            message, _ar = run_case(
                plant=False,
                stat_mode="plant_after_absent")
            backup_named(message)
            self.assertIn("third.txt", message)
            self.assertIn("symlink/junction to",
                          message)
            self.assertIn("when inspected", message)
            self.assertEqual(readlink_plain(lock), third)
        # (A5) Readlink itself fails while the link
        # identity is stable: an unreadable target
        # is described, never "".
        with self.subTest(case="readlink unreadable"):
            done = []

            def failing_readlink(path, args, kwargs):
                if not done:
                    done.append(True)
                    raise PermissionError(
                        13, "Permission denied")
                return real_readlink(path, *args,
                                     **kwargs)

            message, _ar = run_case(
                readlink_hook=occupant_readlink(
                    failing_readlink))
            backup_named(message)
            self.assertIn("whose target could not be "
                          "read", message)
            self.assertNotIn('symlink/junction to ""',
                             message)
            self.assertNotIn("third.txt", message)
            self.assertEqual(readlink_plain(lock), third)
        # (A6) Occupant changes on every inspection:
        # the bounded loop gives up claiming a
        # description, naming the path and backup.
        with self.subTest(case="keeps changing"):
            calls = []

            def always_swap(path, args, kwargs):
                target = real_readlink(path, *args,
                                       **kwargs)
                calls.append(target)
                if len(calls) <= 10:
                    os.unlink(lock)
                    real_symlink(
                        fourth
                        if plain_link_target(target)
                        == third else third, lock)
                return target

            message, message_ar = run_case(
                readlink_hook=occupant_readlink(
                    always_swap))
            backup_named(message)
            self.assertIn("kept changing while it was "
                          "being inspected", message)
            self.assertIn("could not be described "
                          "stably", message)
            self.assertIn("onx.lock", message)
            self.assertNotIn("third.txt", message)
            self.assertNotIn("fourth.txt", message)
            self.assertIn("اتغيّر أثناء الفحص",
                          message_ar)
            self.assertGreaterEqual(len(calls), 2)
            self.assertLessEqual(len(calls), 5)
            self.assertIn(readlink_plain(lock),
                          (third, fourth))
        # (B1) The occupant stat itself fails with
        # PermissionError: a full diagnostic naming
        # the backup and the lock path, claiming no
        # occupant description, not a generic error.
        with self.subTest(case="stat fails first"):
            message, message_ar = run_case(
                stat_mode="fail_first")
            backup_named(message)
            self.assertIn("could not be inspected",
                          message)
            self.assertIn("Permission denied", message)
            self.assertIn("onx.lock", message)
            self.assertNotIn("third.txt", message)
            self.assertIn("ما اتفحصش", message_ar)
            self.assertEqual(readlink_plain(lock), third)
        # (B2) The re-check stat fails the same way
        # after a successful first inspection.
        with self.subTest(case="stat fails recheck"):
            message, _ar = run_case(
                stat_mode="fail_recheck")
            backup_named(message)
            self.assertIn("could not be inspected",
                          message)
            self.assertIn("Permission denied", message)
            self.assertIn("onx.lock", message)
            self.assertNotIn("third.txt", message)
            self.assertEqual(readlink_plain(lock), third)
        reset()
        for target, text in ((third, "third\n"),
                             (fourth, "fourth\n")):
            with open(target, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
        _cmd_lock(self.app, self.app)
        self.assertEqual(leftovers(), [])

    def test_lock_tamper_during_link_recovers_previous(self):
        # Re-review break B: tampering with the temp or
        # the installed lock during os.link surfaced as
        # a preserved-temp error that bypassed the
        # post-write verification and recovery -- the
        # polluted lock stayed installed and the
        # previous lock was already deleted under a
        # misleading message.  The installed inode and
        # bytes are compared, the backup is not deleted
        # before that verification, and preserved
        # entries ride through recovery by name.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        stranger = os.path.join(self.tmp, "stranger.txt")
        write(stranger, "stranger\n")
        real_link = os.link

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def run_tampered(tamper):
            done = []

            def tampering_link(src, dst, *args, **kwargs):
                result = real_link(src, dst, *args,
                                   **kwargs)
                if not done and os.path.basename(
                        str(dst)) == "onx.lock":
                    done.append(True)
                    tamper(src, kwargs)
                return result

            with mock.patch.object(packages.os, "link",
                                   tampering_link):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            return str(caught.exception)

        # Installed bytes polluted during the link:
        # the exact previous lock is restored, the
        # polluted temp copy preserved and named.
        def pollute(src, kwargs):
            with open(lock, "r+b") as f:
                f.write(b"JUNK")

        message = run_tampered(pollute)
        self.assertIn("previous onx.lock was restored",
                      message)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        left = leftovers()
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], message)
        with open(os.path.join(self.app, left[0]),
                  "rb") as f:
            self.assertTrue(f.read().startswith(b"JUNK"))
        os.unlink(os.path.join(self.app, left[0]))
        # Temp name swapped for a stranger during the
        # link: previous restored, stranger preserved.
        def swap_tmp(src, kwargs):
            os.unlink(src, dir_fd=kwargs.get("src_dir_fd"))
            try:
                os.symlink(stranger, src,
                           dir_fd=kwargs.get("src_dir_fd"))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

        message = run_tampered(swap_tmp)
        self.assertIn("previous onx.lock was restored",
                      message)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        left = leftovers()
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], message)
        self.assertEqual(
            readlink_plain(os.path.join(self.app, left[0])),
            stranger)
        os.unlink(os.path.join(self.app, left[0]))
        # Backup name swapped for a stranger during the
        # link: cleanup preserves and names it, and
        # recovery still restores the previous lock
        # content instead of deleting the stranger or
        # losing the previous lock silently.
        def swap_backup(src, kwargs):
            backups = [entry for entry in
                       os.listdir(self.app)
                       if entry.startswith(
                           ".onx-lock-prev-")]
            self.assertEqual(len(backups), 1)
            os.unlink(os.path.join(self.app, backups[0]))
            os.symlink(stranger,
                       os.path.join(self.app, backups[0]))

        message = run_tampered(swap_backup)
        self.assertIn("previous onx.lock was restored",
                      message)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        left = leftovers()
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], message)
        self.assertEqual(
            readlink_plain(os.path.join(self.app, left[0])),
            stranger)
        os.unlink(os.path.join(self.app, left[0]))
        # A source corrupted during the link fails the
        # post-write verification with the backup still
        # held: exact previous restored, nothing left.
        greeter_src = os.path.join(
            self.tmp, "greeter", "greeter.onx")
        with open(greeter_src, "rb") as f:
            greeter_bytes = f.read()

        def corrupt_source(src, kwargs):
            write(greeter_src, "JUNK\n")

        message = run_tampered(corrupt_source)
        self.assertIn("previous onx.lock was restored",
                      message)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        self.assertEqual(leftovers(), [])
        with open(greeter_src, "wb") as f:
            f.write(greeter_bytes)
        # Installed lock name swapped for a stranger
        # during the link: the stranger is preserved in
        # place, the exact previous entry preserved at
        # its named backup, neither silently deleted
        # and no restored claim made.
        def swap_lock(src, kwargs):
            os.unlink(lock)
            os.symlink(stranger, lock)

        message = run_tampered(swap_lock)
        self.assertNotIn("previous onx.lock was restored",
                         message)
        self.assertEqual(readlink_plain(lock), stranger)
        left = leftovers()
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], message)
        with open(os.path.join(self.app, left[0]),
                  "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        os.unlink(os.path.join(self.app, left[0]))
        os.unlink(lock)
        with open(lock, "wb") as f:
            f.write(lock_bytes)
        # Installed lock deleted during the link: the
        # exact previous entry installs back into the
        # absent name, nothing left over.
        def delete_lock(src, kwargs):
            os.unlink(lock)

        message = run_tampered(delete_lock)
        self.assertIn("previous onx.lock was restored",
                      message)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        self.assertEqual(leftovers(), [])
        # No previous lock: the polluted install is
        # removed, the polluted temp named, and a
        # deliberate re-lock then succeeds cleanly.
        os.unlink(lock)
        message = run_tampered(pollute)
        self.assertIn("new onx.lock was removed", message)
        self.assertFalse(os.path.lexists(lock))
        left = leftovers()
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], message)
        os.unlink(os.path.join(self.app, left[0]))
        _cmd_lock(self.app, self.app)
        with open(lock, "rb") as f:
            self.assertEqual(f.read(), lock_bytes)
        self.assertEqual(leftovers(), [])

    def test_link_target_extended_prefix_spellings(self):
        # The canonicalizer itself: only the two exact
        # extended spellings change; everything else is
        # byte-identical.
        normalize = packages._normalize_link_target
        self.assertEqual(
            normalize("\\\\?\\C:\\Users\\x\\third.txt"),
            "C:\\Users\\x\\third.txt")
        self.assertEqual(
            normalize(
                "\\\\?\\UNC\\server\\share\\third.txt"),
            "\\\\server\\share\\third.txt")
        for unchanged in (
                "C:\\Users\\x\\third.txt",
                "\\\\server\\share\\third.txt",
                "/tmp/third.txt", "../third.txt",
                "\\\\.\\C:\\third.txt",
                "\\\\?\\Volume{abc}\\third.txt",
                "\\\\?\\C:relative.txt", ""):
            self.assertEqual(normalize(unchanged),
                             unchanged)
        self.assertIsNone(normalize(None))

    def test_lock_link_extended_prefix_normalized(self):
        # Windows CI run 146: os.readlink there returns
        # an absolute link target with the extended
        # prefix (\\?\C:\... / \\?\UNC\server\share\...)
        # even when the link was planted plain, so raw
        # target comparisons and diagnostics broke on
        # the prefix alone -- and a restore recreated
        # the link under the prefixed spelling, which
        # is why the occupant a diagnostic had to name
        # ("third.txt") never appeared: the window the
        # test armed on the plain target never opened.
        # Simulated on any platform by injecting a
        # readlink that returns the prefixed spelling:
        # the announcement and occupant description
        # name the plain target, comparisons succeed,
        # a restored link is recreated plain, and no
        # target file is ever written through.
        _cmd_lock(self.app, self.app)
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        victim = os.path.join(self.tmp, "victim.txt")
        write(victim, "victim\n")
        other = os.path.join(self.tmp, "other.txt")
        write(other, "other\n")
        third = os.path.join(self.tmp, "third.txt")
        write(third, "third\n")
        real_readlink = os.readlink
        real_rename = os.rename
        real_symlink = os.symlink
        prefix = "\\\\?\\"

        def expected_plain(path):
            # The plain spelling of the simulated
            # Windows target for a real local path.
            if len(path) >= 3 and path[1] == ":" and \
                    path[2] == "\\":
                return path
            return "C:" + path.replace("/", "\\")

        def prefixed_readlink(path, *args, **kwargs):
            target = real_readlink(path, *args, **kwargs)
            if target.startswith(prefix):
                return target
            if len(target) >= 3 and target[1] == ":" and \
                    target[2] == "\\":
                return prefix + target
            if target.startswith("/"):
                return prefix + "C:" + \
                    target.replace("/", "\\")
            return target

        def leftovers():
            return [entry for entry in os.listdir(self.app)
                    if entry.startswith(".onx-lock-")]

        def reset():
            for entry in leftovers():
                path = os.path.join(self.app, entry)
                if os.path.isdir(path) and \
                        not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            if os.path.lexists(lock):
                if os.path.isdir(lock) and \
                        not os.path.islink(lock):
                    shutil.rmtree(lock)
                else:
                    os.unlink(lock)
            with open(lock, "wb") as f:
                f.write(lock_bytes)

        def plant_link(target):
            if os.path.lexists(lock):
                os.unlink(lock)
            try:
                real_symlink(target, lock)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

        def assert_target_untouched(path, text):
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)

        # Announcement: a previous lock link read back
        # prefixed is replaced itself, named plain in
        # the warning, its target untouched, and the
        # moved-aside backup verifies and is deleted
        # (no leftover) -- the comparison succeeds.
        with self.subTest(case="announcement"):
            plant_link(victim)
            with mock.patch.object(
                    packages.os, "readlink",
                    prefixed_readlink):
                result = _cmd_lock(self.app, self.app)
            warnings = result[4]["warnings"]
            self.assertTrue(any(
                f'to "{expected_plain(victim)}"'
                in warning for warning in warnings),
                warnings)
            self.assertFalse(any(
                prefix in warning
                for warning in warnings), warnings)
            self.assertFalse(os.path.islink(lock))
            with open(lock, "rb") as f:
                self.assertEqual(f.read(), lock_bytes)
            self.assertEqual(leftovers(), [])
            assert_target_untouched(victim, "victim\n")
        reset()

        # Restore: a link swapped in during the
        # move-aside is restored by recreating it from
        # the prefixed read-back -- recreated under
        # the plain spelling, described plain, and
        # verified against the prefixed read-back.
        with self.subTest(case="restore recreation"):
            swapped = []
            recreated = []

            def swapping_rename(src, dst, *args,
                                **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    plant_link(other)
                return real_rename(src, dst, *args,
                                   **kwargs)

            def recording_symlink(src, dst, *args,
                                  **kwargs):
                if os.path.basename(str(dst)) == \
                        "onx.lock":
                    recreated.append(str(src))
                return real_symlink(src, dst, *args,
                                    **kwargs)

            with mock.patch.object(
                    packages.os, "rename",
                    swapping_rename), \
                    mock.patch.object(
                        packages.os, "readlink",
                        prefixed_readlink), \
                    mock.patch.object(
                        packages.os, "symlink",
                        recording_symlink):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            message = str(caught.exception)
            self.assertIn(
                f'symlink/junction to '
                f'"{expected_plain(other)}"', message)
            self.assertNotIn(prefix, message)
            self.assertEqual(
                recreated, [expected_plain(other)])
            self.assertTrue(os.path.islink(lock))
            self.assertEqual(readlink_plain(lock),
                             expected_plain(other))
            self.assertEqual(leftovers(), [])
            assert_target_untouched(other, "other\n")
        reset()

        # Occupant description: a third link occupying
        # onx.lock, read back as a prefixed UNC
        # target, is named by its plain UNC spelling
        # while the moved-aside directory is preserved
        # at its named backup; neither is touched.
        with self.subTest(case="occupant UNC"):
            swapped = []

            def swapping_rename_dir(src, dst, *args,
                                    **kwargs):
                if not swapped and \
                        os.path.basename(str(src)) == \
                        "onx.lock":
                    swapped.append(True)
                    os.unlink(lock)
                    write(os.path.join(lock, "keep.txt"),
                          "keep\n")
                    result = real_rename(
                        src, dst, *args, **kwargs)
                    real_symlink(third, lock)
                    return result
                return real_rename(src, dst, *args,
                                   **kwargs)

            def unc_readlink(path, *args, **kwargs):
                target = real_readlink(
                    path, *args, **kwargs)
                if target.endswith("third.txt"):
                    return ("\\\\?\\UNC\\server\\share"
                            "\\third.txt")
                return prefixed_readlink(
                    path, *args, **kwargs)

            with mock.patch.object(
                    packages.os, "rename",
                    swapping_rename_dir), \
                    mock.patch.object(
                        packages.os, "readlink",
                        unc_readlink):
                with self.assertRaises(
                        packages.PackageError) as caught:
                    _cmd_lock(self.app, self.app)
            message = str(caught.exception)
            self.assertIn(
                'symlink/junction to '
                '"\\\\server\\share\\third.txt"',
                message)
            self.assertNotIn(prefix, message)
            self.assertEqual(readlink_plain(lock), third)
            backups = leftovers()
            self.assertEqual(len(backups), 1)
            self.assertIn(backups[0], message)
            with open(os.path.join(
                    self.app, backups[0], "keep.txt"),
                    encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep\n")
            assert_target_untouched(third, "third\n")
        reset()
        _cmd_lock(self.app, self.app)
        self.assertEqual(leftovers(), [])

    def test_broken_link_source_verified_from_installed(self):
        # Re-review break C: a broken link left where a
        # deleted source was counted as deleted in the
        # documentation, but the location judgement by
        # realpath resolved it to its gone target and
        # always refused.  The occupant name is judged
        # as the locked location, so verify/check/run
        # proceed from the installed copy, announced --
        # while a tampered locked source still refuses.
        self.direct_lock_install()
        lock = os.path.join(self.app, "onx.lock")
        with open(lock, "rb") as f:
            lock_bytes = f.read()
        for name in ("greeter", "mathlib"):
            shutil.rmtree(os.path.join(self.tmp, name))
            try:
                os.symlink(
                    os.path.join(self.tmp,
                                 "nowhere-" + name),
                    os.path.join(self.tmp, name))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
        _manifest, pkgs = packages.verify_lock(
            self.app, self.app)
        self.assertEqual(
            {pkg["name"]: pkg.get("source_missing")
             for pkg in pkgs},
            {"greeter": True, "mathlib": True})
        _m, _p, _t, _r, bound = packages.cmd_verify(
            self.app, self.app)
        self.assertTrue(any(
            'package "greeter" source "../greeter" '
            "is deleted" in warning
            for warning in bound["warnings"]),
            bound["warnings"])
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42", proc.stdout)
        self.assertIn("is deleted", proc.stderr)
        # The broken link is not followed and does not
        # bless a tampered locked source: the declared
        # path must still name the locked location.
        document = json.loads(lock_bytes)
        document["packages"][0]["source"] = "../../etc"
        with open(lock, "wb") as f:
            f.write(packages._lock_bytes(document))
        with self.assertRaises(
                packages.PackageError) as caught:
            packages.cmd_verify(self.app, self.app)
        message = str(caught.exception)
        self.assertIn('"../../etc"', message)
        self.assertIn('"../greeter"', message)
        self.assertIn("lexically", message)
        with open(lock, "wb") as f:
            f.write(lock_bytes)
        packages.cmd_verify(self.app, self.app)
        # A declared path through a symlinked parent
        # still locates the broken-link source: the
        # existing ancestor resolves for real, the
        # broken final component occupies its location.
        os.unlink(os.path.join(self.tmp, "greeter"))
        os.unlink(os.path.join(self.tmp, "mathlib"))
        write(os.path.join(self.tmp, "greeter", "onx.toml"),
              manifest("greeter", "1.0.0",
                       [("mathlib", "2.0.0",
                         "../mathlib")]))
        write(os.path.join(self.tmp, "greeter",
                           "greeter.onx"),
              "import mathlib\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21))\n")
        write(os.path.join(self.tmp, "mathlib", "onx.toml"),
              manifest("mathlib", "2.0.0"))
        write(os.path.join(self.tmp, "mathlib",
                           "mathlib.onx"),
              "def double(x: int) -> int:\n"
              "    return x + x\n")
        try:
            os.symlink(self.tmp,
                       os.path.join(self.tmp, "linkdir"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        app2 = os.path.join(self.tmp, "app2")
        write(os.path.join(app2, "onx.toml"),
              manifest("app", "0.1.0",
                       [("greeter", "1.0.0",
                         "../linkdir/greeter"),
                        ("mathlib", "2.0.0",
                         "../mathlib")]))
        write(os.path.join(app2, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet('world'))\n")
        _cmd_lock(app2, app2)
        _cmd_install(app2, app2)
        shutil.rmtree(os.path.join(self.tmp, "greeter"))
        os.symlink(os.path.join(self.tmp, "nowhere"),
                   os.path.join(self.tmp, "greeter"))
        packages.cmd_verify(app2, app2)

    def test_orphan_announcement_not_suppressed_by_text(self):
        # Re-review break D: the recovery announcement
        # was suppressed whenever the failure's own
        # text contained the announcement phrase.  An
        # internal flag tracks it now, so a check error
        # quoting the phrase still carries the real
        # announcement, naming the removed tree.
        self.direct_lock_install()
        name = ".staging-0123456789abcdef"
        orphan = self.make_orphan_staging(name)

        def boom(path, context, pkg_name):
            raise RuntimeError(
                "recovered: removed orphan staging "
                "tree (fake) check exploded")

        with self.assertRaises(RuntimeError) as caught:
            _cmd_install(self.app, self.app,
                         check_fn=boom)
        message = str(caught.exception)
        self.assertFalse(os.path.lexists(orphan))
        self.assertIn(
            f'recovered: removed orphan staging '
            f'tree(s) ".onx/{name}"', message)
        self.assertIn("(fake) check exploded", message)
        # The same for a PackageError quoting the
        # phrase and carrying its own recovery data:
        # the real names are announced and recorded
        # alongside, never replaced by the fake ones.
        orphan = self.make_orphan_staging(name)

        def boom_pkg(path, context, pkg_name):
            raise packages.PackageError(
                "ONX-E7402",
                "recovered: removed orphan staging "
                "tree (fake)",
                "fake", "fix", "fix",
                data={"recovered_orphan_staging":
                      [".onx/.staging-ffffffffffffffff"]})

        with self.assertRaises(
                packages.PackageError) as caught:
            _cmd_install(self.app, self.app,
                         check_fn=boom_pkg)
        message = str(caught.exception)
        self.assertFalse(os.path.lexists(orphan))
        self.assertIn(name, message)
        self.assertEqual(
            caught.exception.data.get(
                "recovered_orphan_staging"),
            [f".onx/{name}",
             ".onx/.staging-ffffffffffffffff"])
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)

    def test_orphan_staging_xattr_refused_preserved(self):
        # Re-review break E: an orphan staging entry
        # carrying an extended attribute -- a user.*
        # attribute or a security.capability -- was
        # deleted as a proven orphan.  Staging this
        # tool writes carries none, so any xattr on
        # the root, a directory or a file refuses the
        # install with the tree preserved and named.
        if sys.platform == "win32" or \
                not hasattr(os, "setxattr"):
            self.skipTest("extended attributes unavailable")
        self.direct_lock_install()
        name = ".staging-0123456789abcdef"
        cases = [
            ("packages/greeter/greeter.onx", "user.evil"),
            ("packages/greeter", "user.evil"),
            ("", "user.evil"),
            ("packages/greeter/greeter.onx",
             "security.capability"),
        ]
        for rel, attr in cases:
            orphan = self.make_orphan_staging(name)
            target = os.path.join(orphan, rel) if rel \
                else orphan
            value = b"keepme"
            if attr == "security.capability":
                import struct
                value = struct.pack(
                    "<IIIII", 0x02000000, 0, 0, 0, 0)
            try:
                os.setxattr(target, attr, value)
            except OSError:
                shutil.rmtree(orphan)
                continue
            with self.assertRaises(
                    packages.PackageError) as caught:
                _cmd_install(self.app, self.app)
            message = str(caught.exception)
            self.assertIn("extended attribute", message)
            self.assertIn(attr, message)
            self.assertTrue(os.path.lexists(target))
            self.assertEqual(
                os.getxattr(target, attr), value)
            shutil.rmtree(orphan)
        _cmd_install(self.app, self.app)
        packages.cmd_verify(self.app, self.app)

    def test_deep_stem_65_directories_consistent(self):
        # A module stem nested 65 directories deep locks
        # and installs, and the package source checked
        # directly judges the same import: no silent
        # 64-directory cap in the root library scope.
        greeter = os.path.join(self.tmp, "greeter")
        deep = os.path.join(greeter, *(["d"] * 65))
        write(os.path.join(deep, "helper.onx"),
              'def bang() -> str:\n    return "!"\n')
        write(os.path.join(greeter, "greeter.onx"),
              "import mathlib\n"
              "import helper\n\n"
              "def greet(name: str) -> str:\n"
              '    return "hello " + name + " " + '
              "str(mathlib.double(21)) + helper.bang()\n")
        write(os.path.join(self.app, "main.onx"),
              "import greeter\n\n"
              "def main() -> None:\n"
              "    print(greeter.greet('world'))\n")
        self.lock_install()
        proc = self.onx("run", "app/main.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello world 42!", proc.stdout)
        proc = self.onx("pkg", "lock", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("pkg", "install", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", "greeter/greeter.onx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.onx("check", "greeter")
        self.assertEqual(proc.returncode, 0, proc.stderr)



# Run 102: this suite timed out at the bridge's 1200s on
# Windows with only dots/skips/build-guard lines in the
# annotation tail -- nothing named the test that was
# running (or whether one test hung versus the whole
# suite merely running slow).  A watchdog now names the
# current test and dumps every thread's stack, first
# after 900s and then every 150s, so a future timeout
# annotation carries the running test's name (the bridge
# excerpt lifts WATCHDOG lines into its header budget).
# A suite that finishes sooner prints nothing extra.
_CURRENT_TEST = [None]


class _WatchdogResult(unittest.TextTestResult):
    def startTest(self, test):
        _CURRENT_TEST[0] = test.id()
        super().startTest(test)


_WATCHDOG_STREAM = [None]


def _watchdog_fire(elapsed, stream=None):
    if stream is None:
        # Worker mode dup()s the real stderr before tests
        # redirect fd 2 into capture, so the stack dump
        # still reaches the bridge log (run 114).
        stream = _WATCHDOG_STREAM[0] or sys.stderr
    # Run 106/114: the Windows bridge runs this suite in
    # parallel queue workers and labels each worker
    # process, so a watchdog line names its worker as
    # well as its test.
    worker = os.environ.get("ONYX_PACKAGES_WORKER", "")
    label = f" worker {worker}" if worker else ""
    print(f"WATCHDOG test_packages{label} still running "
          f"after {elapsed:.0f}s; current test: "
          f"{_CURRENT_TEST[0]}", file=stream, flush=True)
    faulthandler.dump_traceback(file=stream)


def _arm_watchdog(first=None, repeat=150.0):
    if first is None:
        raw = os.environ.get(
            "ONYX_PACKAGES_WATCHDOG_S", "900")
        try:
            first = float(raw)
        except ValueError:
            first = 900.0
    if first <= 0:
        return None
    started = time.monotonic()

    def fire():
        _watchdog_fire(time.monotonic() - started)
        timer = threading.Timer(repeat, fire)
        timer.daemon = True
        timer.start()

    timer = threading.Timer(first, fire)
    timer.daemon = True
    timer.start()
    return timer


def _list_test_names():
    """Every test id in this module, as
    ``ClassName.test_name``, in loader order.

    Run 106/114: the Windows bridge runs this suite in
    parallel queue workers; it discovers the names
    through ``--list-tests`` (the unittest loader itself,
    so a dynamically added test cannot be silently left
    out of the queue).  A load failure surfaces as a
    _FailedTest id, which the bridge rejects instead of
    queueing."""
    suite = unittest.defaultTestLoader.loadTestsFromModule(
        sys.modules["__main__"])
    names = []

    def collect(item):
        if isinstance(item, unittest.TestSuite):
            for child in item:
                collect(child)
        else:
            test_id = item.id()
            if test_id.startswith("__main__."):
                test_id = test_id[len("__main__."):]
            names.append(test_id)

    collect(suite)
    return names



def _worker_main(stdin=None, stdout=None):
    """Queue-worker mode for the Windows bridge (run 114).

    Reads one ``ClassName.test_name`` per stdin line, runs
    exactly that test, and answers one JSON line per name
    on stdout: name, ok, ran, skipped, seconds, and --
    only on failure -- the captured output tail.  The
    protocol rides a dup() of fd 1 and each test runs
    with fd 1/2 redirected into a capture file, because
    a test can execute a program that prints to the real
    stdout (cmd_run's "wrote" corrupted the first queue
    run); the watchdog keeps a dup() of the real stderr
    for its stack dump.  Static shards
    (runs 106/110) died on one unlucky shard while the
    others finished -- 130 of 149 ran in run 114, the
    missing 19 exactly the killed shard -- because
    Windows cost per test does not follow the Linux
    weights.  A queue makes the tail the longest single
    test, not the unluckiest sum: a worker that finishes
    early takes the next name.  An unknown name answers
    ok=False, never a silent skip; EOF ends the worker.
    """
    stdin = sys.stdin if stdin is None else stdin
    if stdout is None:
        stdout = os.fdopen(os.dup(1), "w", encoding="utf-8")
        _WATCHDOG_STREAM[0] = os.fdopen(
            os.dup(2), "w", encoding="utf-8")
    loader = unittest.defaultTestLoader
    module = sys.modules["__main__"]
    for line in stdin:
        name = line.strip()
        if not name:
            continue
        started = time.monotonic()
        captured = io.StringIO()
        result_stream = io.StringIO()
        try:
            suite = loader.loadTestsFromName(name, module)
        except Exception as exc:  # unknown name: named failure
            answer = {"name": name, "ok": False, "ran": 0,
                      "skipped": 0,
                      "seconds": time.monotonic() - started,
                      "detail": f"ERROR: {name} ({name})\n"
                                f"{type(exc).__name__}: {exc}\n"}
            stdout.write(json.dumps(answer) + "\n")
            stdout.flush()
            continue
        # fd-level capture: a program the test executes
        # inherits fd 1/2, not sys.stdout (see docstring).
        fd_capture = tempfile.TemporaryFile()
        saved_fds = (os.dup(1), os.dup(2))
        try:
            os.dup2(fd_capture.fileno(), 1)
            os.dup2(fd_capture.fileno(), 2)
            with contextlib.redirect_stdout(captured), \
                    contextlib.redirect_stderr(captured):
                result = unittest.TextTestRunner(
                    stream=result_stream, verbosity=2,
                    resultclass=_WatchdogResult).run(suite)
        finally:
            os.dup2(saved_fds[0], 1)
            os.dup2(saved_fds[1], 2)
            os.close(saved_fds[0])
            os.close(saved_fds[1])
        fd_capture.seek(0)
        captured.write(fd_capture.read().decode(
            "utf-8", "replace"))
        fd_capture.close()
        answer = {"name": name,
                  "ok": result.wasSuccessful(),
                  "ran": result.testsRun,
                  "skipped": len(result.skipped),
                  "seconds": time.monotonic() - started}
        if not answer["ok"]:
            detail = captured.getvalue() + \
                result_stream.getvalue()
            answer["detail"] = detail[-20000:]
        stdout.write(json.dumps(answer) + "\n")
        stdout.flush()
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--list-tests"]:
        print("\n".join(_list_test_names()))
        raise SystemExit(0)
    _arm_watchdog()
    if sys.argv[1:] == ["--worker"]:
        raise SystemExit(_worker_main())
    unittest.main(testRunner=unittest.TextTestRunner(
        resultclass=_WatchdogResult))
