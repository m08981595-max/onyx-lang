#!/usr/bin/env python3
"""Permanent cases for the five Claude-review fixes (PLAN.md,
"أهداف إصلاح ملاحظات Claude", 2026-12-30):

1. JavaScript-reserved names (top/location/...) are reserved in
   UI context only; ordinary code accepts them.
2. `expr?` error propagation.
3. `return xs` moves a local list/dict without .copy().
4. print/str/f-string of list/dict/struct in a declared format.
5. checked_add/sub/mul/div return result[int].

Run:  python3 tests/test_claude_fixes.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import onyx  # noqa: E402

ONYX = os.path.join(ROOT, "onyx.py")
NODE = shutil.which("node")


def run_source(source, files=None):
    """Build+run a one-file program; (returncode, stdout, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "main.onx")
        with open(path, "wb") as f:
            f.write(source.encode("utf-8"))
        for name, content in (files or {}).items():
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(content.encode("utf-8"))
        exe = os.path.join(tmp, "program.exe" if sys.platform == "win32"
                           else "program")
        build = subprocess.run(
            [sys.executable, ONYX, "build", path, "-o", exe, "--quiet"],
            capture_output=True, cwd=tmp)
        if build.returncode != 0:
            return (build.returncode,
                    build.stdout.decode("utf-8"),
                    build.stderr.decode("utf-8"))
        proc = subprocess.run([exe], capture_output=True, cwd=tmp)
        return (proc.returncode, proc.stdout.decode("utf-8"),
                proc.stderr.decode("utf-8"))


def build_ui(source):
    """Build a ui file; (returncode, html, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "app.onx")
        out = os.path.join(tmp, "app.html")
        with open(src, "wb") as f:
            f.write(source.encode("utf-8"))
        proc = subprocess.run(
            [sys.executable, ONYX, "build", src, "-o", out, "--quiet"],
            capture_output=True, cwd=tmp)
        html = ""
        if os.path.exists(out):
            with open(out, encoding="utf-8") as f:
                html = f.read()
        return (proc.returncode, html,
                proc.stderr.decode("utf-8"))


class RejectMixin:
    def assert_rejected(self, source, needle):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler(source).validate()
        self.assertIn(needle, str(ctx.exception))


class TestJsNamesUiOnly(RejectMixin, unittest.TestCase):
    """Fix 1: top/location/... free in ordinary code, reserved in ui."""

    def test_top_function_and_variable_run(self):
        rc, out, err = run_source(
            "def top(x: int) -> int:\n"
            "    return x + 1\n"
            "location = top(41)\n"
            "print(location)\n")
        self.assertEqual((rc, out), (0, "42\n"), err)

    def test_js_names_as_variables_run(self):
        names = ["top", "location", "parent", "history", "navigator",
                 "screen", "length", "window", "document", "console",
                 "state", "render", "name", "status", "Math", "JSON",
                 "new", "delete", "function", "var", "void", "this",
                 "default", "switch", "throw", "debugger", "export",
                 "extends", "instanceof", "eval", "arguments",
                 "constructor", "prototype", "alert", "undefined",
                 "NaN", "Infinity", "globalThis", "innerWidth",
                 "frames", "opener", "closed", "Error", "Object",
                 "Array", "String", "Number", "Boolean", "Symbol",
                 "Promise", "Reflect", "Proxy", "BigInt", "parseInt",
                 "parseFloat", "implements", "interface", "package",
                 "private", "protected", "public"]
        lines = [f"{name} = {i}" for i, name in enumerate(names)]
        lines.append("print(" + " + ".join(names) + ")")
        rc, out, err = run_source("\n".join(lines) + "\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, f"{sum(range(len(names)))}\n")

    def test_js_names_as_functions_run(self):
        names = ["top", "location", "history", "length", "window",
                 "Math", "String", "Error", "new", "delete",
                 "function", "render", "state", "console", "name"]
        lines = []
        for i, name in enumerate(names):
            lines.append(f"def {name}() -> int:\n    return {i}")
        lines.append("print(" + " + ".join(f"{n}()" for n in names) + ")")
        rc, out, err = run_source("\n".join(lines) + "\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, f"{sum(range(len(names)))}\n")

    def test_js_name_as_parameter_field_variant(self):
        rc, out, err = run_source(
            "struct Box:\n    top: int\n    length: int\n"
            "enum Kind:\n    top\n    location\n"
            "def f(top: int, history: int) -> int:\n"
            "    return top + history\n"
            "b = Box(top=3, length=4)\n"
            "print(f(b.top, b.length))\n"
            "print(Kind.top)\n")
        self.assertEqual((rc, out), (0, "7\ntop\n"), err)

    def test_rust_and_syntax_names_still_reserved(self):
        for src in ("type = 1\nprint(type)\n",
                    "def match(x: int) -> int:\n    return x\nprint(1)\n",
                    "self = 1\nprint(self)\n",
                    "result = 1\nprint(result)\n"):
            with self.subTest(src=src):
                self.assert_rejected(src, "reserved name")

    UI = ("ui App:\n"
          "    window title=\"x\"\n"
          "    state count = 0\n"
          "    column:\n"
          "        text f\"{count}\"\n"
          "        button \"go\" on_click=go\n"
          "    action go:\n"
          "        count = count + 1\n")

    def test_ui_state_action_top_rejected(self):
        for src in (self.UI.replace("state count", "state top")
                    .replace("{count}", "{top}")
                    .replace("count = count", "top = top"),
                    self.UI.replace("on_click=go", "on_click=top")
                    .replace("action go:", "action top:")):
            rc, _html, err = build_ui(src)
            self.assertNotEqual(rc, 0, src)
            self.assertIn("reserved name", err)

    def test_ui_reachable_function_top_rejected(self):
        src = ("def top(x: int) -> int:\n    return x + 1\n"
               + self.UI.replace("count = count + 1",
                                 "count = top(count)"))
        rc, _html, err = build_ui(src)
        self.assertNotEqual(rc, 0)
        self.assertIn('"top" is a reserved name', err)

    def test_ui_unreachable_function_top_allowed(self):
        # Never emitted to JavaScript, so no browser global is touched.
        src = ("def top(x: int) -> int:\n    return x + 1\n"
               "test \"top works\":\n    assert top(1) == 2\n"
               + self.UI)
        rc, html, err = build_ui(src)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("function top", html)

    def test_ui_local_and_param_top_rejected(self):
        src = self.UI.replace("count = count + 1",
                              "top = 1\n        count = top")
        rc, _html, err = build_ui(src)
        self.assertNotEqual(rc, 0)
        self.assertIn('"top" is a reserved name', err)
        src = ("def inc(top: int) -> int:\n    return top + 1\n"
               + self.UI.replace("count = count + 1",
                                 "count = inc(count)"))
        rc, _html, err = build_ui(src)
        self.assertNotEqual(rc, 0)
        self.assertIn('"top" is a reserved name', err)

    @unittest.skipUnless(NODE, "node not available")
    def test_ui_counter_still_runs_in_node(self):
        import re
        rc, html, err = build_ui(self.UI)
        self.assertEqual(rc, 0, err)
        script = re.search(r"<script>\n(.*)\n</script>", html,
                           re.DOTALL).group(1)
        harness = (
            "const els = {};\n"
            "function el(id){ if(!els[id]) els[id] = {id,"
            " textContent:'', _click:null,"
            " addEventListener(ev, fn){ this._click = fn; }};"
            " return els[id]; }\n"
            "global.document = { getElementById: el };\n")
        driver = ("els['onyx-button-1']._click();\n"
                  "console.log(els['onyx-text-1'].textContent);\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "run.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(harness + script + "\n" + driver)
            proc = subprocess.run([NODE, path], capture_output=True,
                                  text=True, encoding="utf-8")
        self.assertEqual((proc.returncode, proc.stdout), (0, "1\n"),
                         proc.stderr)

    def test_js_name_module_import(self):
        rc, out, err = run_source(
            "import top\nprint(top.value())\n",
            files={"top.onx": "def value() -> int:\n"
                              "    return 7\n"})
        self.assertEqual((rc, out), (0, "7\n"), err)


class TestPropagate(RejectMixin, unittest.TestCase):
    """Fix 2: expr? propagates err, unwraps ok, rejects misuse."""

    def test_propagate_ok_and_err(self):
        rc, out, err = run_source(
            "def parse2(a: str, b: str) -> result[int]:\n"
            "    x = parse_int(a)?\n"
            "    y = parse_int(b)?\n"
            "    return ok(x + y)\n"
            "def show(r: result[int]) -> None:\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            print(v)\n"
            "        case err(e):\n"
            "            print(e)\n"
            "show(parse2(\"20\", \"22\"))\n"
            "show(parse2(\"20\", \"x\"))\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[0], "42")
        self.assertIn("cannot parse int", out.splitlines()[1])

    def test_propagate_in_expression_and_dict_index(self):
        rc, out, err = run_source(
            "def f(d: dict[str, int]) -> result[int]:\n"
            "    return ok(d[\"a\"]? + parse_int(\"1\")?)\n"
            "match f({\"a\": 41}):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "match f({}):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[0], "42")
        self.assertEqual(len(out.splitlines()), 2)

    def test_propagate_result_variable_discharges(self):
        rc, out, err = run_source(
            "def f(r: result[int]) -> result[int]:\n"
            "    return ok(r? + 1)\n"
            "match f(err(\"boom\")):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertEqual((rc, out), (0, "boom\n"), err)

    def test_propagate_other_inner_type(self):
        # err is always str, so result[int] may propagate result[str].
        onyx.Compiler(
            "def f() -> result[int]:\n"
            "    s = read_file(\"nope\")?\n"
            "    return ok(len(s))\nprint(1)\n").generate()

    def test_propagate_rejected_where_return_not_result(self):
        self.assert_rejected(
            "def f() -> int:\n"
            "    return parse_int(\"1\")?\nprint(f())\n",
            "error propagation with ?")
        self.assert_rejected(
            "x = parse_int(\"1\")?\nprint(x)\n",
            "error propagation with ?")
        self.assert_rejected(
            "def main() -> None:\n"
            "    x = parse_int(\"1\")?\n    print(x)\n",
            "error propagation with ?")
        self.assert_rejected(
            "test \"t\":\n    x = parse_int(\"1\")?\n"
            "    assert x == 1\nprint(1)\n",
            "error propagation with ?")

    def test_propagate_non_result_rejected(self):
        self.assert_rejected(
            "def f() -> result[int]:\n"
            "    return ok(1?)\nprint(1)\n",
            "needs a result value")

    def test_propagate_in_contract_rejected(self):
        self.assert_rejected(
            "def f(r: result[int]) -> result[int]:\n"
            "    ensures True or r? == 1\n"
            "    return r\nprint(1)\n",
            "not allowed in a contract")

    def test_propagate_ensures_checked_on_err_path(self):
        # ensures is_ok(result) must fail loudly when ? propagates
        # an err, exactly as on a written return err(...).
        rc, out, err = run_source(
            "def f(s: str) -> result[int]:\n"
            "    ensures is_ok(result)\n"
            "    return ok(parse_int(s)?)\n"
            "match f(\"x\"):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertNotEqual(rc, 0)
        self.assertIn("contract violated: ensures", err)

    def test_propagate_pending_other_result_rejected(self):
        # The err path would ignore r, so this is rejected.
        self.assert_rejected(
            "def f() -> result[int]:\n"
            "    r = parse_int(\"1\")\n"
            "    x = parse_int(\"2\")?\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            return ok(v + x)\n"
            "        case err(e):\n"
            "            return err(e)\n"
            "print(1)\n",
            "never handled")

    # Review break (2026-12-30): a pending result passed as an
    # argument before a ? in the same call was discharged when
    # the argument was generated, before the call ever ran, so
    # the ? err path dropped its err silently.  The pass now
    # discharges only once every argument is generated (the
    # call actually executes), so all these forms reject.
    PASS_G = ("def g(r: result[int], x: int) -> result[int]:\n"
              "    return ok(r? + x)\n")

    def test_pass_before_propagate_param_rejected(self):
        self.assert_rejected(
            self.PASS_G +
            "def f(r: result[int]) -> result[int]:\n"
            "    return g(r, parse_int(\"x\")?)\n"
            "print(1)\n",
            "never handled")

    def test_pass_before_propagate_local_rejected(self):
        self.assert_rejected(
            self.PASS_G +
            "def f() -> result[int]:\n"
            "    r: result[int] = err(\"ORIGINAL\")\n"
            "    return g(r, parse_int(\"x\")?)\n"
            "print(1)\n",
            "never handled")
        self.assert_rejected(
            self.PASS_G +
            "def f() -> result[int]:\n"
            "    r = parse_int(\"1\")\n"
            "    x = g(r, parse_int(\"x\")?)\n"
            "    return x\n"
            "print(1)\n",
            "never handled")

    def test_pass_before_propagate_match_head_rejected(self):
        self.assert_rejected(
            self.PASS_G +
            "def f(r: result[int]) -> result[int]:\n"
            "    match g(r, parse_int(\"x\")?):\n"
            "        case ok(v):\n"
            "            return ok(v)\n"
            "        case err(e):\n"
            "            return err(e)\n"
            "print(1)\n",
            "never handled")

    def test_pass_before_propagate_other_forms_rejected(self):
        # .copy() of the pending result, a ? inside a conditional
        # argument, and a ? in a while head: the call carrying
        # the pending result has not run when ? returns.
        self.assert_rejected(
            self.PASS_G +
            "def f(r: result[int]) -> result[int]:\n"
            "    return g(r.copy(), parse_int(\"x\")?)\n"
            "print(1)\n",
            "never handled")
        self.assert_rejected(
            self.PASS_G +
            "def f(r: result[int], c: bool) -> result[int]:\n"
            "    return g(r, parse_int(\"x\")? if c else 1)\n"
            "print(1)\n",
            "never handled")
        self.assert_rejected(
            "def g(r: result[int], x: int) -> bool:\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            return v == x\n"
            "        case err(e):\n"
            "            return False\n"
            "def f(r: result[int]) -> result[int]:\n"
            "    while g(r, parse_int(\"x\")?):\n"
            "        return ok(1)\n"
            "    return ok(0)\n"
            "print(1)\n",
            "never handled")

    def test_pass_before_propagate_imported_handler_rejected(self):
        rc, _out, err = run_source(
            "import helper\n"
            "def f(r: result[int]) -> result[int]:\n"
            "    return helper.g(r, parse_int(\"x\")?)\n"
            "print(1)\n",
            files={"helper.onx":
                   "def g(r: result[int], x: int) -> result[int]:\n"
                   "    return ok(r? + x)\n"})
        self.assertNotEqual(rc, 0)
        self.assertIn("never handled", err)

    def test_pass_completed_before_propagate_still_runs(self):
        # A nested call that completes before the ? really has
        # handled r, and a pass in an earlier statement likewise;
        # g(r, r?) propagates r's own err, so nothing is lost.
        rc, out, err = run_source(
            "def g(r: result[int]) -> int:\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            return v\n"
            "        case err(e):\n"
            "            return 0\n"
            "def f(r: result[int]) -> result[int]:\n"
            "    return ok(g(r) + parse_int(\"x\")?)\n"
            "match f(err(\"ORIGINAL\")):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertEqual(rc, 0, err)
        self.assertIn("cannot parse int", out)
        rc, out, err = run_source(
            self.PASS_G +
            "def f(r: result[int]) -> result[int]:\n"
            "    return g(r, r?)\n"
            "match f(err(\"ORIGINAL\")):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "match f(ok(20)):\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertEqual((rc, out), (0, "ORIGINAL\n40\n"), err)

    def test_propagate_assign_target_rejected(self):
        with self.assertRaises(onyx.OnyxError):
            onyx.Compiler(
                "def f() -> result[int]:\n"
                "    x? = 1\n    return ok(1)\nprint(1)\n"
            ).validate()

    def test_formatter_keeps_propagate_glued(self):
        import formatter
        src = ("def f() -> result[int]:\n"
               "    x = parse_int( \"1\" )? + 1\n"
               "    return ok(x)\n")
        out = formatter.format_source(src)
        self.assertIn('parse_int("1")? + 1', out)
        self.assertEqual(formatter.format_source(out), out)


class TestReturnMove(RejectMixin, unittest.TestCase):
    """Fix 3: return xs moves a local list/dict; aliasing stays out."""

    def test_return_local_list_runs(self):
        rc, out, err = run_source(
            "def make(n: int) -> list[int]:\n"
            "    xs = [1, 2]\n"
            "    xs.append(n)\n"
            "    return xs\n"
            "ys = make(3)\n"
            "ys.append(4)\n"
            "print(len(ys), ys[2], ys[3])\n")
        self.assertEqual((rc, out), (0, "4 3 4\n"), err)

    def test_return_local_dict_runs(self):
        rc, out, err = run_source(
            "def make() -> dict[str, int]:\n"
            "    d = {\"a\": 1}\n"
            "    d[\"b\"] = 2\n"
            "    return d\n"
            "print(len(make()))\n")
        self.assertEqual((rc, out), (0, "2\n"), err)

    def test_return_move_generates_no_clone(self):
        compiler = onyx.Compiler(
            "def make() -> list[int]:\n"
            "    xs = [1, 2]\n"
            "    return xs\n"
            "print(len(make()))\n")
        rust = compiler.generate()
        self.assertIn("return xs;", rust)
        self.assertNotIn("xs.clone()", rust)
        self.assertEqual(compiler.copy_sites, [])

    def test_return_param_list_still_rejected(self):
        self.assert_rejected(
            "def f(xs: list[int]) -> list[int]:\n"
            "    return xs\nprint(1)\n",
            ".copy() for an explicit copy")
        self.assert_rejected(
            "def f(mut xs: list[int]) -> list[int]:\n"
            "    return xs\nprint(1)\n",
            ".copy() for an explicit copy")
        self.assert_rejected(
            "def f(d: dict[str, int]) -> dict[str, int]:\n"
            "    return d\nprint(1)\n",
            ".copy() for an explicit copy")

    def test_alias_assign_still_rejected(self):
        self.assert_rejected(
            "xs = [1, 2]\nys = xs\nprint(len(ys))\n",
            ".copy() for an explicit copy")

    def test_return_reassigned_param_name_still_needs_copy(self):
        # Conservative boundary: a parameter name stays a parameter
        # for the move rule even after reassignment (on another
        # path it may still alias the caller); use a new local
        # name for a fresh list, which then moves.
        self.assert_rejected(
            "def f(xs: list[int]) -> list[int]:\n"
            "    xs = [9]\n"
            "    return xs\nprint(1)\n",
            ".copy() for an explicit copy")
        rc, out, err = run_source(
            "def f(xs: list[int]) -> list[int]:\n"
            "    ys = xs.copy()\n"
            "    ys.append(9)\n"
            "    return ys\n"
            "zs = [1]\n"
            "ws = f(zs)\n"
            "print(len(zs), len(ws))\n")
        self.assertEqual((rc, out), (0, "1 2\n"), err)

    def test_return_while_iterating_still_needs_copy(self):
        self.assert_rejected(
            "def f() -> list[int]:\n"
            "    xs = [1, 2]\n"
            "    for x in xs:\n"
            "        return xs\n"
            "    return xs\n"
            "print(len(f()))\n",
            ".copy() for an explicit copy")

    def test_return_local_in_branch_and_ensures(self):
        rc, out, err = run_source(
            "def f(c: bool) -> list[int]:\n"
            "    ensures len(result) > 0\n"
            "    if c:\n"
            "        xs = [1]\n"
            "        return xs\n"
            "    ys = [2, 3]\n"
            "    return ys\n"
            "print(len(f(True)), len(f(False)))\n")
        self.assertEqual((rc, out), (0, "1 2\n"), err)


class TestPrintContainers(RejectMixin, unittest.TestCase):
    """Fix 4: print/str/f-string of list/dict/struct, declared form."""

    def test_print_list_matches_python_repr(self):
        rc, out, err = run_source(
            "print([1, 2, 3])\n"
            "print(['a', \"b'c\", 'd\"e', 'مرحبا', 'a\\nb', ''])\n"
            "print([True, False])\n"
            "print([1.0, 0.5, -0.0])\n"
            "print([[1, 2], [3]])\n"
            "xs: list[int] = []\n"
            "print(xs)\n")
        expected = "".join(repr(v) + "\n" for v in (
            [1, 2, 3],
            ['a', "b'c", 'd"e', 'مرحبا', 'a\nb', ''],
            [True, False],
            [1.0, 0.5, -0.0],
            [[1, 2], [3]],
            []))
        self.assertEqual((rc, out), (0, expected), err)

    def test_print_str_repr_escapes_match_python(self):
        # Non-printable / quote / backslash escapes in elements.
        rc, out, err = run_source(
            "print(['\\x01\\x1f\\x7f', 'a\\\\b', "
            "'\\u00a0', '\\u200b', '\\t\\r'])\n")
        expected = repr(['\x01\x1f\x7f', 'a\\b',
                         '\u00a0', '\u200b', '\t\r']) + "\n"
        self.assertEqual((rc, out), (0, expected), err)

    def test_print_dict_insertion_order_matches_python(self):
        rc, out, err = run_source(
            "d = {'a': 1, 'b': 2}\n"
            "d['a'] = 10\n"
            "d['c'] = 3\n"
            "print(d)\n"
            "e: dict[str, int] = {}\n"
            "print(e)\n"
            "print({1: 'x', 2: 'y'})\n")
        d = {'a': 1, 'b': 2}
        d['a'] = 10
        d['c'] = 3
        expected = repr(d) + "\n{}\n" + repr({1: 'x', 2: 'y'}) + "\n"
        self.assertEqual((rc, out), (0, expected), err)

    def test_print_struct_declared_form(self):
        rc, out, err = run_source(
            "struct Task:\n"
            "    title: str\n"
            "    done: bool\n"
            "    tags: list[str]\n"
            "t = Task(title='x', done=False, tags=['a', 'b'])\n"
            "print(t)\n"
            "print([t.copy()])\n")
        self.assertEqual(
            (rc, out),
            (0, "Task(title='x', done=False, tags=['a', 'b'])\n"
                "[Task(title='x', done=False, tags=['a', 'b'])]\n"),
            err)

    def test_print_enum_in_list_and_fstring_and_str(self):
        rc, out, err = run_source(
            "enum Kind:\n    food\n    tool\n"
            "xs = [1, 2]\n"
            "print([Kind.food, Kind.tool])\n"
            "print(f'xs={xs}')\n"
            "print(str(xs) + '!')\n")
        self.assertEqual((rc, out),
                         (0, "[food, tool]\nxs=[1, 2]\n[1, 2]!\n"),
                         err)

    def test_print_result_still_rejected(self):
        self.assert_rejected(
            "r = parse_int('1')\nprint(r)\n",
            "print cannot print a result")
        self.assert_rejected(
            "print(parse_int('1'))\n",
            "print cannot print a result")

    def test_print_split_parts(self):
        rc, out, err = run_source(
            "parts = 'a,b,c'.split(',')\n"
            "print(parts)\n")
        self.assertEqual((rc, out), (0, "['a', 'b', 'c']\n"), err)


class TestCheckedArith(RejectMixin, unittest.TestCase):
    """Fix 5: checked_* return result; ordinary overflow still loud."""

    SHOW = ("def show(r: result[int]) -> None:\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            print(v)\n"
            "        case err(e):\n"
            "            print(e)\n")

    def test_checked_ok_values(self):
        rc, out, err = run_source(
            self.SHOW +
            "show(checked_add(40, 2))\n"
            "show(checked_sub(40, 2))\n"
            "show(checked_mul(6, 7))\n"
            "show(checked_div(84, 2))\n"
            "show(checked_div(-7, 2))\n")
        self.assertEqual((rc, out), (0, "42\n38\n42\n42\n-4\n"),
                         err)

    def test_checked_overflow_is_err_value(self):
        rc, out, err = run_source(
            self.SHOW +
            "big = 9223372036854775807\n"
            "show(checked_add(big, 1))\n"
            "show(checked_sub(-big, 2))\n"
            "show(checked_mul(big, 2))\n"
            "show(checked_div(1, 0))\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines(), [
            "integer overflow in checked_add",
            "integer overflow in checked_sub",
            "integer overflow in checked_mul",
            "division by zero in checked_div"])

    def test_checked_min_div_neg_one_is_err(self):
        rc, out, err = run_source(
            self.SHOW +
            "def f() -> result[int]:\n"
            "    m = -9223372036854775807 - 1\n"
            "    return ok(checked_div(m, -1)?)\n"
            "show(f())\n")
        self.assertEqual((rc, out),
                         (0, "integer overflow in checked_div\n"),
                         err)

    def test_checked_result_must_be_handled(self):
        self.assert_rejected(
            "r = checked_add(1, 2)\nprint(1)\n",
            "never handled")
        self.assert_rejected(
            "checked_add(1, 2)\nprint(1)\n",
            "discarded")

    def test_checked_wrong_args_rejected(self):
        self.assert_rejected(
            "r = checked_add(1)\nprint(1)\n", "checked_add")
        self.assert_rejected(
            "def f() -> result[int]:\n"
            "    return ok(checked_add(1.0, 2)?)\nprint(1)\n",
            "needs int arguments")

    def test_ordinary_overflow_still_fails_with_line(self):
        rc, out, err = run_source(
            "big = 9223372036854775807\n"
            "print(big + 1)\n")
        self.assertNotEqual(rc, 0)
        self.assertIn("integer overflow in + (line 2)", err)

    def test_checked_name_is_builtin_reserved(self):
        self.assert_rejected(
            "def checked_add(a: int, b: int) -> int:\n"
            "    return a + b\nprint(1)\n",
            "reserved name")


if __name__ == "__main__":
    unittest.main()
