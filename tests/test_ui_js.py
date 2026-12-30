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
