#!/usr/bin/env python3
"""Automated tests for ONYX v0.1.

Run:  python3 -m unittest discover -s tests -v
  or: python3 tests/test_onyx.py
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONYX = os.path.join(ROOT, "onyx.py")


def run_cli(args, cwd=None):
    return subprocess.run([sys.executable, ONYX] + args,
                          capture_output=True, text=True, cwd=cwd)


class OnyxTestCase(unittest.TestCase):
    def run_source(self, source, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prog.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            return run_cli(["run", path] + (extra or []))

    def build_source(self, source, extra=None):
        tmp = tempfile.mkdtemp(prefix="onyx-test-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, "prog.onx")
        out = os.path.join(tmp, "prog")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        proc = run_cli(["build", path, "-o", out] + (extra or []))
        return proc, out


class TestExamples(OnyxTestCase):
    def check_example(self, name, expected_lines):
        proc = run_cli(["run", os.path.join(ROOT, "examples", name)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for line in expected_lines:
            self.assertIn(line, proc.stdout)
        self.assertIn("embedded test(s) passed", proc.stdout)

    def test_hello(self):
        self.check_example("hello.onx", ["Hello, Abdullah!"])

    def test_fib(self):
        self.check_example("fib.onx", ["fib(20) = 6765", "sum 1..100 = 5050"])

    def test_contracts(self):
        self.check_example("contracts.onx",
                           ["balance after withdraw = 180",
                            "clamped score = 100"])

    def test_lists(self):
        self.check_example("lists.onx",
                           ["score 95: excellent", "best = 95, count = 3"])


class TestContracts(OnyxTestCase):
    def test_requires_violation_fails_clearly(self):
        # Milestone 2: a requires that is provably violated at a call
        # site breaks the build with a counterexample, before running.
        proc = self.run_source(
            "def withdraw(balance: int, amount: int) -> int:\n"
            "    requires amount <= balance\n"
            "    ensures result >= 0\n"
            "    return balance - amount\n"
            "print(withdraw(50, 999))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract broken: requires amount <= balance", proc.stderr)
        self.assertIn("counterexample: balance=50, amount=999", proc.stderr)
        self.assertIn('"withdraw"', proc.stderr)

    def test_ensures_violation_fails_clearly(self):
        # Milestone 2: a provably false ensures breaks the build with
        # a verified counterexample instead of failing at runtime.
        proc = self.run_source(
            "def broken(n: int) -> int:\n"
            "    ensures result > 100\n"
            "    return n\n"
            "print(broken(5))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract broken: ensures result > 100", proc.stderr)
        self.assertIn("counterexample: n=0", proc.stderr)

    def test_contract_not_in_function_start_rejected(self):
        proc = self.run_source(
            "def f(n: int) -> int:\n"
            "    x = n + 1\n"
            "    requires n > 0\n"
            "    return x\n"
            "print(f(1))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("must come first", proc.stderr)


class TestEmbeddedTests(OnyxTestCase):
    def test_failing_embedded_test_fails_build_and_no_binary(self):
        proc, out = self.build_source(
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
            "\n"
            'test "addition works":\n'
            "    assert add(2, 2) == 5\n"
            "\n"
            "print(add(2, 2))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_passing_embedded_test_builds_and_tests_excluded(self):
        source = (
            "def add(a: int, b: int) -> int:\n"
            "    ensures result == a + b\n"
            "    return a + b\n"
            "\n"
            'test "addition works":\n'
            "    assert add(2, 3) == 5\n"
            "\n"
            "print(add(2, 3))\n")
        proc, out = self.build_source(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(out))
        run = subprocess.run([out], capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), "5")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prog.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            final = run_cli(["emit-rust", path])
            self.assertNotIn("addition works", final.stdout)
            self.assertNotIn("__onyx_test_", final.stdout)
            runner = run_cli(["emit-rust", path, "--tests"])
            self.assertIn("addition works", runner.stdout)


class TestSafety(OnyxTestCase):
    def test_generated_rust_has_no_unsafe(self):
        examples = os.path.join(ROOT, "examples")
        paths = []
        for dirpath, _dirs, files in os.walk(examples):
            for name in files:
                if name.endswith(".onx"):
                    paths.append(os.path.join(dirpath, name))
        self.assertTrue(paths)
        for path in paths:
            proc = run_cli(["emit-rust", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("unsafe", proc.stdout, path)

    def test_overflow_checked_in_safe_mode(self):
        proc = self.run_source(
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
            "print(add(9223372036854775807, 1))\n")
        self.assertNotEqual(proc.returncode, 0)

    def test_overflow_wraps_only_when_unchecked_requested(self):
        proc = self.run_source(
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
            "print(add(9223372036854775807, 1))\n",
            extra=["--unchecked-overflow"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("-9223372036854775808", proc.stdout)

    def test_division_by_zero_fails_clearly(self):
        proc = self.run_source("x = 10\ny = 0\nprint(x / y)\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("division by zero", proc.stderr)

    def test_python_floor_division_and_modulo_semantics(self):
        proc = self.run_source(
            "print(-7 // 2)\nprint(-7 % 2)\nprint(7 % -2)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines()
                 if ln.strip() in ("-4", "1", "-1")]
        self.assertEqual(lines, ["-4", "1", "-1"])


class TestPythonFormattingAndRuntimeLines(OnyxTestCase):
    def test_bool_float_len_match_python(self):
        proc = self.run_source(
            "print(True)\nprint(False)\nprint(1.0)\nprint(1 / 3)\n"
            "print(10000000000000000.0)\nprint(0.00001)\nprint(-0.0)\n"
            'print(len("مرحبا"))\nprint(len("a🦅b"))\n'
            'print(f"{True} {2.5}")\nprint(str(1.0))\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for line in ("True", "False", "1.0", "0.3333333333333333", "1e+16",
                     "1e-05", "-0.0", "5", "3", "True 2.5"):
            self.assertIn("\n" + line + "\n", "\n" + proc.stdout)

    def test_constant_overflow_rejected_with_onyx_line(self):
        proc = self.run_source("print(9223372036854775807 + 1)\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("error: line 1: constant integer overflow", proc.stderr)
        self.assertNotIn("rustc rejected", proc.stderr)

    def test_runtime_errors_carry_onyx_line(self):
        cases = [
            ("x = 10\ny = 0\nprint(x // y)\n", "division by zero (line 3)"),
            ("xs = [1, 2]\nprint(xs[5])\n", "list index out of range (line 2)"),
            ("def add(a: int, b: int) -> int:\n    return a + b\n"
             "print(add(9223372036854775807, 1))\n",
             "integer overflow in + (line 2)"),
            ("x = 1\ny = 0\nprint(x % y)\n", "modulo by zero (line 3)"),
        ]
        for source, needle in cases:
            with self.subTest(needle=needle):
                proc = self.run_source(source)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(needle, proc.stderr)
                self.assertNotIn("panicked", proc.stderr)


class TestSignElision(OnyxTestCase):
    """Sign-proven % and // elide the correction; semantics never change."""

    def emit_rust(self, source, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prog.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            proc = run_cli(["emit-rust", path] + (extra or []))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout

    def test_mod_and_floordiv_sign_table(self):
        cases = []
        for a in (-7, -6, 0, 6, 7):
            for b in (-2, 2):
                cases.append((a, b))
        lines = []
        expected = []
        for a, b in cases:
            lines.append(f"print({a} % {b})")
            lines.append(f"print({a} // {b})")
            expected.append(str(a % b))
            expected.append(str(a // b))
        proc = self.run_source("\n".join(lines) + "\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = [ln.strip() for ln in proc.stdout.splitlines()
               if ln.strip() in set(expected)]
        self.assertEqual(got, expected)

    def test_min_mod_minus_one_is_zero_not_panic(self):
        proc = self.run_source(
            "x = -9223372036854775808\n"
            "print(x % -1)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("\n0\n", "\n" + proc.stdout)

    def test_min_floordiv_minus_one_fails_clearly(self):
        proc = self.run_source(
            "x = -9223372036854775808\n"
            "print(x // -1)\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("integer overflow in //", proc.stderr)
        self.assertNotIn("panicked", proc.stderr)

    def test_mod_by_zero_fails_clearly(self):
        proc = self.run_source("x = 10\ny = 0\nprint(x % y)\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("modulo by zero", proc.stderr)

    def test_elision_when_signs_proven_by_assignments(self):
        rust = self.emit_rust(
            "def compute(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    ensures result >= 0\n"
            "    x = 1\n"
            "    i = 0\n"
            "    while i < n:\n"
            "        x = (x * 31 + i) % 1000003\n"
            "        i += 1\n"
            "    return x\n"
            "print(compute(10))\n")
        # only the prelude definition of the helper remains, no call
        self.assertEqual(rust.count("__onyx_mod("), 1)
        self.assertIn("% 1000003i64", rust)

    def test_elision_from_requires_contract(self):
        rust = self.emit_rust(
            "def f(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    return n % 3 + n // 3\n"
            "print(f(10))\n")
        self.assertEqual(rust.count("__onyx_mod("), 1)
        self.assertEqual(rust.count("__onyx_floordiv("), 1)

    def test_no_elision_without_proof(self):
        rust = self.emit_rust(
            "def f(n: int) -> int:\n"
            "    return n % 3\n"
            "print(f(10))\n")
        self.assertGreaterEqual(rust.count("__onyx_mod("), 2)

    def test_no_elision_in_unchecked_mode(self):
        rust = self.emit_rust(
            "def f(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    return n % 3\n"
            "print(f(10))\n",
            extra=["--unchecked-overflow"])
        self.assertGreaterEqual(rust.count("__onyx_mod("), 2)

    def test_no_elision_when_variable_can_be_negative(self):
        proc = self.run_source(
            "x = 7\n"
            "x = -7\n"
            "print(x % 2)\n"
            "print(x // 2)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("\n1\n", "\n" + proc.stdout)
        self.assertIn("\n-4\n", "\n" + proc.stdout)
        rust = self.emit_rust("x = 7\nx = -7\nprint(x % 2)\n")
        self.assertGreaterEqual(rust.count("__onyx_mod("), 2)


class TestNoSilentIntFloat(OnyxTestCase):
    def test_mixed_uses_rejected_arithmetic_ok(self):
        for src in ("print(max(3.5, 9))\n", "xs = [1, 2.5]\nprint(xs[0])\n",
                    "y: float = 2\nprint(y)\n",
                    "x = 1 if True else 2.5\nprint(x)\n"):
            proc = self.run_source(src)
            self.assertNotEqual(proc.returncode, 0, src)
            self.assertIn("no silent int-to-float", proc.stderr)
        proc = self.run_source("print(1 + 0.5)\nprint(7 / 2)\nprint(2 < 2.5)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("1.5\n3.5\nTrue\n"), proc.stdout)


class TestListDecisionsAndTypes(OnyxTestCase):
    def test_mut_copy_and_rejects(self):
        proc = self.run_source(
            "def add(mut xs: list[int], v: int) -> int:\n"
            "    xs.append(v)\n    return len(xs)\n"
            "xs = [1, 2]\nprint(add(xs, 3))\nprint(len(xs))\n"
            "ys = xs.copy()\nys.append(4)\n"
            "print(len(xs))\nprint(len(ys))\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith("3\n3\n3\n4\n"), proc.stdout)
        for src, needle in (
            ("def add(xs: list[int], v: int) -> int:\n    xs.append(v)\n"
             "    return len(xs)\nxs = [1]\nprint(add(xs, 2))\n", "mut"),
            ("xs = [1]\nys = xs\nprint(len(ys))\n", "copy()"),
            ("def f(x) -> int:\n    return x + 1\nprint(f(1))\n",
             "needs a type"),
            ("def f(n: int) -> int:\n    ensures result == n + 1\n"
             "    n = n + 1\n    return n\nprint(f(1))\n", "ensures"),
        ):
            proc = self.run_source(src)
            self.assertNotEqual(proc.returncode, 0, src)
            self.assertIn(needle, proc.stderr)


class TestIdentity(OnyxTestCase):
    def test_examples_use_onx_extension(self):
        names = []
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "examples")):
            names.extend(files)
        self.assertTrue(names)
        self.assertTrue(
            all(n.endswith((".onx", ".md")) for n in names), names)
        self.assertFalse(any(n.endswith(".onyx") for n in names), names)

    def test_onx_command_runs(self):
        onx = os.path.join(ROOT, "onx")
        if os.name == "nt":
            self.assertTrue(os.path.exists(os.path.join(ROOT, "onx.cmd")))
            launcher = [sys.executable, onx]
        else:
            self.assertTrue(os.access(onx, os.X_OK), "onx must be executable")
            launcher = [onx]
        proc = subprocess.run(launcher + ["--version"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("onx (ONYX)", proc.stdout)
        proc = subprocess.run(
            launcher + ["run", os.path.join(ROOT, "examples", "hello.onx")],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Hello, Abdullah!", proc.stdout)

    def test_legacy_onyx_extension_still_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "legacy.onyx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("print(6 * 7)\n")
            proc = run_cli(["run", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("42", proc.stdout)


class TestRejections(OnyxTestCase):
    def assert_rejected(self, source, needle):
        proc, out = self.build_source(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(needle, proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_import_unknown_module_rejected(self):
        # Milestone 3: local ONYX modules import fine; a module that
        # is neither a sibling .onx file nor stdlib is rejected.
        self.assert_rejected("import os\nprint(1)\n",
                             'cannot find module "os"')

    def test_class_rejected(self):
        self.assert_rejected("class Foo:\n    pass\n", "unsupported: class")

    def test_dict_missing_key_must_be_handled(self):
        # d[key] is a result: printing it directly is refused.
        self.assert_rejected('d = {"a": 1}\nprint(d["a"])\n',
                             "print cannot print a result[int]")

    def test_comprehension_rejected(self):
        self.assert_rejected("xs = [i * 2 for i in range(3)]\nprint(xs)\n",
                             "list comprehension")

    def test_type_mismatch_rejected(self):
        self.assert_rejected('x = 1\nx = "hi"\nprint(x)\n', "type mismatch")

    def test_undefined_variable_rejected(self):
        self.assert_rejected("print(nope)\n", 'undefined variable "nope"')

    def test_truthiness_rejected(self):
        self.assert_rejected("x = 1\nif x:\n    print(x)\n", "must be bool")


class TestLanguageFeatures(OnyxTestCase):
    def test_loops_strings_lists(self):
        proc = self.run_source(
            'names = ["a", "bb", "ccc"]\n'
            "total = 0\n"
            "for name in names:\n"
            "    total += len(name)\n"
            "i = 0\n"
            "while i < 3:\n"
            "    i += 1\n"
            "evens: list[int] = []\n"
            "for n in range(0, 10, 2):\n"
            "    evens.append(n)\n"
            'print(f"total={total} i={i} last={evens[-1]}")\n'
            'print("x" in names)\n'
            'print("hello".upper())\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("total=6 i=3 last=8", proc.stdout)
        self.assertIn("False", proc.stdout)
        self.assertIn("HELLO", proc.stdout)

    def test_assert_in_function(self):
        proc = self.run_source(
            "def half(n: int) -> int:\n"
            "    assert n % 2 == 0, \"n must be even\"\n"
            "    return n // 2\n"
            "print(half(7))\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("assertion failed", proc.stderr)
        self.assertIn("n must be even", proc.stderr)


class TestUi(OnyxTestCase):
    def build_ui(self, source):
        tmp = tempfile.mkdtemp(prefix="onyx-ui-test-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, "app.onx")
        out = os.path.join(tmp, "app.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        proc = run_cli(["build", path, "-o", out])
        html = ""
        if os.path.exists(out):
            with open(out, encoding="utf-8") as f:
                html = f.read()
        return proc, out, html

    def test_counter_example_builds_single_file_ui(self):
        proc = run_cli(["build", os.path.join(ROOT, "examples", "counter.onx"),
                        "-o", os.path.join(tempfile.mkdtemp(), "counter.html")])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("embedded test(s) passed", proc.stdout)
        self.assertIn("transitional stage", proc.stdout)

    def test_ui_html_is_self_contained_and_has_state_and_actions(self):
        with open(os.path.join(ROOT, "examples", "counter.onx"),
                  encoding="utf-8") as f:
            source = f.read()
        proc, _out, html = self.build_ui(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("عداد ONYX", html)
        self.assertIn("زوّد العداد", html)
        self.assertIn('const state = {"count": 0}', html)
        self.assertIn("__action_increment", html)
        self.assertIn("contract violated: requires n >= 0", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("src=", html)

    def test_ui_interaction_logic_with_node_dom_stub(self):
        node = __import__("shutil").which("node")
        if not node:
            self.skipTest("node not available")
        with open(os.path.join(ROOT, "examples", "counter.onx"),
                  encoding="utf-8") as f:
            source = f.read()
        _proc, _out, html = self.build_ui(source)
        import re
        script = re.search(r"<script>\n(.*)\n</script>", html, re.DOTALL).group(1)
        harness = (
            "const els = {};\n"
            "function el(id){ if(!els[id]) els[id] = {id, textContent:'', _click:null,"
            " addEventListener(ev, fn){ this._click = fn; }}; return els[id]; }\n"
            "global.document = { getElementById: el };\n"
            + script + "\n"
            "el('onyx-button-1')._click(); el('onyx-button-1')._click();\n"
            "if (!el('onyx-text-1').textContent.endsWith('2')) process.exit(1);\n"
            "el('onyx-button-2')._click();\n"
            "if (!el('onyx-text-1').textContent.endsWith('0')) process.exit(2);\n"
            "console.log('INTERACTION OK');\n")
        with tempfile.TemporaryDirectory() as tmp:
            js_path = os.path.join(tmp, "harness.js")
            with open(js_path, "w", encoding="utf-8") as f:
                f.write(harness)
            proc = subprocess.run([node, js_path], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("INTERACTION OK", proc.stdout)

    def test_failing_embedded_test_blocks_ui_build(self):
        proc, out, _html = self.build_ui(
            'test "broken":\n'
            "    assert 1 == 2\n"
            "\n"
            "ui App:\n"
            '    window title="x"\n'
            "    column padding=10:\n"
            '        text "hi"\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(os.path.exists(out))

    def test_unknown_ui_element_rejected(self):
        proc, out, _html = self.build_ui(
            "ui App:\n"
            "    column padding=10:\n"
            '        video "movie.mp4"\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown ui element", proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_two_primary_buttons_rejected(self):
        proc, _out, _html = self.build_ui(
            "ui App:\n"
            "    state n = 0\n"
            "    column padding=10:\n"
            '        button "a" on_click=inc\n'
            '        button "b" on_click=inc\n'
            "    action inc:\n"
            "        n += 1\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("only one primary button", proc.stderr)

    def test_dead_button_rejected(self):
        proc, _out, _html = self.build_ui(
            "ui App:\n"
            "    column padding=10:\n"
            '        button "does nothing"\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no dead buttons", proc.stderr)

    def test_ui_with_top_level_code_rejected(self):
        proc, _out, _html = self.build_ui(
            'print("hi")\n'
            "\n"
            "ui App:\n"
            "    column padding=10:\n"
            '        text "hi"\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("cannot have top-level code", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
