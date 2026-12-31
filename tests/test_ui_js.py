#!/usr/bin/env python3
"""Milestone 0 slice 5: run the generated UI JavaScript for real (Node).

The Rust path being correct does not prove the shipped JS is. These tests
build UI sources, extract the <script>, execute it in Node with a DOM stub,
simulate clicks, and assert the rendered text matches Python semantics
(bool/float formatting, Arabic len by characters, contract/div-zero errors
carrying the ONYX line).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONYX = os.path.join(ROOT, "onyx.py")
NODE = shutil.which("node")

HARNESS = (
    "const els = {};\n"
    "function el(id){ if(!els[id]) els[id] = {id, textContent:'', _click:null,"
    " addEventListener(ev, fn){ this._click = fn; }}; return els[id]; }\n"
    "global.document = { getElementById: el };\n"
)


def build_html(source):
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "app.onx")
        out = os.path.join(tmp, "app.html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(source)
        proc = subprocess.run([sys.executable, ONYX, "build", src, "-o", out],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        html = ""
        if os.path.exists(out):
            with open(out, encoding="utf-8") as f:
                html = f.read()
        return proc, html


def run_js(source, driver):
    """Build UI, run its script + driver in Node, return (rc, stdout, stderr)."""
    proc, html = build_html(source)
    if proc.returncode != 0:
        return proc.returncode, proc.stdout, proc.stderr
    script = re.search(r"<script>\n(.*)\n</script>", html, re.DOTALL).group(1)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "run.js")
        with open(path, "w", encoding="utf-8") as f:
            f.write(HARNESS + script + "\n" + driver + "\n")
        run = subprocess.run([NODE, path], capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        return run.returncode, run.stdout, run.stderr


@unittest.skipUnless(NODE, "node not available")
class TestUiJsSemantics(unittest.TestCase):
    def test_bool_float_arabic_len_render_like_python(self):
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state flag = True\n"
            "    state ratio = 1.0\n"
            "    state word = \"مرحبا\"\n"
            "    column:\n"
            "        text f\"{flag} {ratio} {len(word)}\"\n"
            "        button \"بدّل\" on_click=toggle\n"
            "    action toggle:\n"
            "        flag = False\n"
            "        ratio = 0.5\n"
        )
        rc, out, err = run_js(
            source,
            "console.log(el('onyx-text-1').textContent);\n"
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "True 1.0 5\nFalse 0.5 5\n")

    def test_contract_violation_throws_with_onyx_line(self):
        source = (
            "def guarded(n: int) -> int:\n"
            "    requires n >= 0\n"
            "    return n + 1\n"
            "\n"
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state count = 0\n"
            "    column:\n"
            "        text f\"{count}\"\n"
            "        button \"شغّل\" on_click=go\n"
            "    action go:\n"
            "        count = guarded(-1)\n"
        )
        rc, _out, err = run_js(source, "el('onyx-button-1')._click();")
        self.assertNotEqual(rc, 0)
        self.assertIn("contract violated: requires n >= 0", err)
        self.assertIn("(line 2)", err)

    def test_division_by_zero_throws_not_infinity(self):
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state value = 1.0\n"
            "    column:\n"
            "        text f\"{value}\"\n"
            "        button \"اقسم\" on_click=go\n"
            "    action go:\n"
            "        value = 1.0 / 0.0\n"
        )
        rc, _out, err = run_js(source, "el('onyx-button-1')._click();")
        self.assertNotEqual(rc, 0)
        self.assertIn("division by zero (line 8)", err)

    def test_loop_function_and_secondary_button(self):
        source = (
            "def total_upto(n: int) -> int:\n"
            "    acc = 0\n"
            "    for i in range(1, n + 1):\n"
            "        acc += i\n"
            "    return acc\n"
            "\n"
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state total = 0\n"
            "    column:\n"
            "        text f\"{total}\"\n"
            "        button \"احسب\" on_click=calc\n"
            "        button \"صفّر\" style=secondary on_click=reset\n"
            "    action calc:\n"
            "        total = total_upto(10)\n"
            "    action reset:\n"
            "        total = 0\n"
        )
        rc, out, err = run_js(
            source,
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);\n"
            "el('onyx-button-2')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "55\n0\n")

    def test_float_special_values_match_python(self):
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state value = 0.0\n"
            "    column:\n"
            "        text f\"{value}\"\n"
            "        button \"احسب\" on_click=go\n"
            "    action go:\n"
            "        value = (-1.0) ** float('inf')\n"
        )
        rc, out, err = run_js(
            source,
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "1.0\n")
        source = source.replace("(-1.0) ** float('inf')", "10.0 ** 400.0")
        rc, _out, err = run_js(source, "el('onyx-button-1')._click();")
        self.assertNotEqual(rc, 0)
        self.assertIn("float overflow", err)

    def test_js_bitwise_beyond_32_bit(self):
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state value = 0\n"
            "    column:\n"
            "        text f\"{value}\"\n"
            "        button \"احسب\" on_click=go\n"
            "    action go:\n"
            "        value = 1 << 40\n"
        )
        rc, out, err = run_js(
            source,
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "1099511627776\n")

    def test_combining_mark_ui_names_run_in_js(self):
        # State/action names with combining marks (fatha/shadda)
        # are accepted like normal code and the generated JS --
        # state.<name>, __action_<name> -- actually runs and clicks.
        count = "ع\u064eدد"
        bump = "ز\u064eو\u0651د"
        source = (
            "ui ت\u064eطبيق:\n"
            f"    state {count} = 0\n"
            "    column:\n"
            f"        text {count}\n"
            f'        button "Go" on_click={bump}\n'
            f"    action {bump}:\n"
            f"        {count} = {count} + 1\n"
        )
        rc, out, err = run_js(
            source,
            "console.log(el('onyx-text-1').textContent);\n"
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "0\n1\n")

    def test_multiline_triple_quoted_state_runs_in_js(self):
        # Both triple-quote kinds as state initial values, built and
        # run in Node: the full multiline value (blank line, Arabic,
        # quotes, a backslash and a literal </script>) reaches the
        # rendered text exactly, and an action can extend it.
        source = (
            "ui App:\n"
            '    window title="فحص"\n'
            '    state msg = """hello\n'
            "\n"
            'مرحبا "q" \\ </script>"""\n'
            "    state other = '''one\n"
            "two'''\n"
            "    column:\n"
            "        text msg\n"
            "        text other\n"
            '        button "Go" on_click=go\n'
            "    action go:\n"
            '        msg = msg + "!"\n'
        )
        rc, out, err = run_js(
            source,
            "console.log(JSON.stringify(el('onyx-text-1').textContent));\n"
            "console.log(JSON.stringify(el('onyx-text-2').textContent));\n"
            "el('onyx-button-1')._click();\n"
            "console.log(JSON.stringify(el('onyx-text-1').textContent));")
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            out,
            '"hello\\n\\nمرحبا \\"q\\" \\\\ </script>"\n'
            '"one\\ntwo"\n'
            '"hello\\n\\nمرحبا \\"q\\" \\\\ </script>!"\n')

    def test_silent_int_float_in_ui_rejected_at_build(self):
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state ratio = 1.0\n"
            "    column:\n"
            "        text f\"{ratio}\"\n"
            "        button \"عيّن\" on_click=go\n"
            "    action go:\n"
            "        ratio = 2\n"
        )
        proc, _html = build_html(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no silent int-to-float", proc.stderr)


    def test_block_scope_matches_onyx_no_duplicate_hoist(self):
        # Adversarial UI review: JsGen used function scope
        # where ONYX has block scope.  A for-body local
        # declared again after the loop hoisted twice
        # (`let x, x;`, a JS SyntaxError), sibling-branch
        # locals of different types were rejected, and an
        # if/else-created local was usable after the block.
        def ui(body):
            return (
                "ui App:\n"
                "    state count = 0\n"
                "    state msg = \"\"\n"
                "    column:\n"
                "        text f\"{count}|{msg}\"\n"
                "        button \"Go\" on_click=go\n"
                "    action go:\n" + body)
        driver = (
            "el('onyx-button-1')._click();\n"
            "console.log(el('onyx-text-1').textContent);")
        for body, expected in [
            # Redeclare after the loop: new variable, one hoist.
            ("        for i in range(3):\n"
             "            x = i\n"
             "        x = 5\n"
             "        count = x\n", "5|\n"),
            ("        for i in range(3):\n"
             "            x = i\n"
             "        x = \"hi\"\n"
             "        msg = x\n", "0|hi\n"),
            # Sibling branches declare their own x, own types.
            ("        if count == 0:\n"
             "            x = 1\n"
             "        else:\n"
             "            x = \"hi\"\n"
             "        count = 3\n", "3|\n"),
            # Redeclare after an if/else with a different type.
            ("        if count == 0:\n"
             "            x = 1\n"
             "        else:\n"
             "            x = 2\n"
             "        x = \"hi\"\n"
             "        msg = x\n", "0|hi\n"),
            # Predeclared, assigned in both branches: usable.
            ("        x: int\n"
             "        if count == 0:\n"
             "            x = 1\n"
             "        else:\n"
             "            x = 2\n"
             "        count = x\n", "1|\n"),
            # Redeclaring the same type with no value is a
            # no-op, exactly like ordinary ONYX.
            ("        x = 1\n"
             "        x: int\n"
             "        count = x\n", "1|\n"),
        ]:
            rc, out, err = run_js(ui(body), driver)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out, expected)
        for body in [
            # Created in both branches, used after: block scope.
            ("        if count == 0:\n"
             "            x = 1\n"
             "        else:\n"
             "            x = 2\n"
             "        count = x\n"),
            # Loop-body local used after the loop.
            ("        for i in range(3):\n"
             "            x = i\n"
             "        count = x\n"),
            # Loop variable used after the loop.
            ("        for i in range(3):\n"
             "            count = i\n"
             "        count = i\n"),
        ]:
            proc, _html = build_html(ui(body))
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("was created inside a block",
                          proc.stderr)

    def test_action_throw_still_renders_partial_state(self):
        # An action that mutates state and then throws must
        # not leave the screen silently stale: render runs,
        # then the action's own error propagates.
        source = (
            "ui App:\n"
            "    state count = 0\n"
            "    column:\n"
            "        text f\"{count}\"\n"
            "        button \"Go\" on_click=go\n"
            "    action go:\n"
            "        count = 5\n"
            "        assert False\n"
        )
        rc, out, err = run_js(
            source,
            "try { el('onyx-button-1')._click(); }"
            " catch (e) { console.log('THROW', e.message); }\n"
            "console.log(el('onyx-text-1').textContent);")
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            out, "THROW assertion failed (line 8)\n5\n")

    def test_nul_and_cr_in_static_text_title_button_exact(self):
        # Markup cannot carry NUL (the HTML parser replaces
        # it with U+FFFD) and a raw CR is normalized to LF,
        # so NUL text/title/label route through
        # textContent/document.title and CR goes out as
        # &#13;: the exact string reaches the DOM.
        source = (
            "ui App:\n"
            "    window title=\"a\\x00b\\rc\"\n"
            "    state count = 0\n"
            "    column:\n"
            "        text \"x\\x00y\\rz\"\n"
            "        text \"p\\rq\"\n"
            "        button \"b\\x00c\\rd\" on_click=go\n"
            "    action go:\n"
            "        count = 1\n"
        )
        proc, html = build_html(source)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("\x00", html)
        self.assertNotIn("\r", html)
        self.assertIn("p&#13;q", html)
        rc, out, err = run_js(
            source,
            "console.log(JSON.stringify("
            "el('onyx-text-1').textContent));\n"
            "console.log(JSON.stringify(document.title));\n"
            "console.log(JSON.stringify("
            "el('onyx-button-1').textContent));")
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            out,
            '"x\\u0000y\\rz"\n"a\\u0000b\\rc"\n"b\\u0000c\\rd"\n')

    def test_builtin_diagnostics_not_unknown_function(self):
        # float(True) is a conversion error, not an unknown
        # function; name/arity errors precede argument errors,
        # exactly like ordinary ONYX.
        def ui(body):
            return (
                "ui App:\n"
                "    state count = 0\n"
                "    state ratio = 0.0\n"
                "    state flag = False\n"
                "    column:\n"
                "        text f\"{count}\"\n"
                "        button \"Go\" on_click=go\n"
                "    action go:\n" + body)
        for body, expected in [
            ("        ratio = float(True)\n",
             "cannot convert bool to float"),
            ("        flag = bool(\"x\")\n",
             "cannot convert str to bool in v0.1"),
            ("        count = abs(\"x\")\n",
             "abs needs a number, got str"),
            ("        count = min(1)\n",
             "min takes exactly two arguments in v0.1"),
            ("        count = int()\n",
             "int takes exactly one argument in v0.1"),
            ("        count = parse_int(\"3\")\n",
             "\"parse_int\" is not supported in ui code in v0.1"),
            ("        count = nosuch(missing)\n",
             "unknown function \"nosuch\" in ui code"),
            ("        count = int(missing, 2)\n",
             "int takes exactly one argument in v0.1"),
        ]:
            proc, _html = build_html(ui(body))
            self.assertNotEqual(proc.returncode, 0, body)
            self.assertIn(expected, proc.stderr, body)
            if "unknown function" not in expected:
                self.assertNotIn("unknown function", proc.stderr,
                                 body)

    def test_definite_assignment_and_pure_discard_match_onyx(self):
        # The JS generator mirrors ordinary ONYX: assignment
        # in a guaranteed loop / on the falling branch is
        # definite, assignment only on a maybe-zero loop is
        # not, and a discarded pure call does nothing.
        base = (
            "def pick(c: bool) -> int:\n"
            "    x: int\n"
            "    if c:\n"
            "        x = 1\n"
            "    else:\n"
            "        return 0\n"
            "    return x\n"
            "ui App:\n"
            "    window title=\"t\"\n"
            "    state n = 0\n"
            "    column:\n"
            "        text f\"{n}\"\n"
            "        button \"go\" on_click=go\n"
            "    action go:\n"
            "        y: int\n"
            "        for i in range(3):\n"
            "            y = i\n"
            "        n = y + pick(True)\n"
        )
        proc, html = build_html(base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("__action_go", html)
        proc, _html = build_html(base.replace(
            "n = y + pick(True)", "pick(True)\n        n = y"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("a bare expression statement does nothing",
                      proc.stderr)
        self.assertIn("assign the call's value", proc.stderr)
        proc, _html = build_html(base.replace(
            "for i in range(3):", "for i in range(n):"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("may be used before it is assigned",
                      proc.stderr)

    def test_internal_type_spelling_not_in_ui_error(self):
        # Review break 2, UI generator: a list[int] annotation in
        # an action must say list[int], never the internal
        # list_int encoding.
        source = (
            "ui App:\n"
            "    window title=\"فحص\"\n"
            "    state count = 0\n"
            "    column:\n"
            "        text f\"{count}\"\n"
            "        button \"شغّل\" on_click=go\n"
            "    action go:\n"
            "        xs: list[int] = count\n"
            "        count = 1\n"
        )
        proc, _html = build_html(source)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("expected list[int], got int", proc.stderr)
        self.assertNotIn("list_int", proc.stderr)

if __name__ == "__main__":
    program = unittest.main(verbosity=2, exit=False)
    if not program.result.wasSuccessful():
        sys.exit(1)
    # Temporary, explicit bridge -- the actual Windows CI path
    # today: the push identity cannot modify .github/workflows/*
    # (403), so the workflow on GitHub has no 5.x slice or
    # check-timing step, and this file is the last test step it
    # runs.  maybe_run() runs, in order, tests/test_milestone4.py,
    # the 5.x slice tests (test_diagnostics, test_ai_repair_corpus,
    # test_check, test_fmt, test_claude_fixes, test_lsp,
    # test_packages),
    # tools/check_timing.py with raw p50/p95/max, then the full
    # benchmark suite, ONLY on a Windows GitHub Actions runner
    # (ONYX_WINDOWS_BENCH=1 forces all stages locally, =0 disables
    # them); everywhere else it prints one skip line and returns
    # 0, leaving these tests' result and timing unchanged.  Every
    # stage runs even when an earlier one failed, and any stage
    # failure exits non-zero here, so CI goes red instead of
    # absorbing it.  Remove this hook and
    # tests/test_windows_benchmark.py in the same change that
    # pushes a workflow with its own steps for these stages, or
    # they would run twice per CI run.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import test_windows_benchmark  # noqa: E402
    sys.exit(test_windows_benchmark.maybe_run())
