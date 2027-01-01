#!/usr/bin/env python3
"""Milestone 1 tests: ONYX's own frontend (lexer/parser/IR).

The tree-equivalence tests use CPython's `ast` as an oracle — in the
tests only. The compiler itself must not import `ast` at all; that is
checked directly. The full 100k fuzz gate lives in
tools/fuzz_frontend.py; a smaller seeded run is part of this suite so
CI exercises it on every push.

Run:  python3 tests/test_frontend.py
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import frontend as fe  # noqa: E402
import onyx  # noqa: E402
import differential  # noqa: E402
import fuzz_frontend  # noqa: E402

_DROP_FIELDS = {"kind", "type_comment", "type_params", "type_ignores"}


def _dump(node):
    if isinstance(node, (fe.Node, ast.AST)):
        if type(node).__name__ == "alias":
            return ("alias", node.name)
        fields = []
        for field in node._fields:
            if field in _DROP_FIELDS:
                continue
            value = getattr(node, field)
            if field == "names" and isinstance(value, list):
                value = tuple(("alias", x) if isinstance(x, str)
                              else _dump(x) for x in value)
            else:
                value = _dump(value)
            fields.append((field, value))
        return (type(node).__name__, tuple(fields))
    if isinstance(node, list):
        items = [_dump(x) for x in node]
        # CPython versions differ on empty Constant in f-string format_spec
        items = [x for x in items
                 if x != ("Constant", (("value", ""),))]
        return tuple(items)
    return node


SNIPPETS = [
    "x = 1 + 2 * 3 ** 2 ** 3\n", "x = -2 ** 2\nprint(x)\n",
    "x = 2 ** -1\n", "x = a if b else c if d else e\n",
    "x = not a and b or c\n", "x = 1 < 2 <= 3\n",
    "x = a in b\nx = a not in b\nx = a is not b\n",
    "x = a | b ^ c & d << 2 >> 1\n", "x = ~a + +b - -c\n",
    "x = f(1, 2, k=3, *a, **kw)\n", "x = a.b.c(1)[2].d\n",
    "x = [1, 2, *a]\n", "x = (1, 2)\n", "x = 1, 2\n", "x = ()\n",
    "x = {'a': 1, **b}\n", "x = {1, 2}\n", "x = {}\n",
    "x = [i*2 for i in xs if i > 0 for j in ys]\n",
    "x = {k: v for k, v in items}\n", "x = (i for i in xs)\n",
    "x = {i for i in xs}\n",
    "x = lambda a, b=1, *c, d, **e: a + b\n",
    "x = (y := 5)\n", "x = a[1:2]\nx = a[::2]\nx = a[:]\n",
    "def f(a: int, b=2, *c: int, d: str, e=3, **f) -> int:\n"
    "    return a\n",
    "def f(a, /, b):\n    pass\n",
    "@dec\n@dec2(1)\ndef f():\n    pass\n",
    "async def f():\n    await g()\n",
    "class C(A, metaclass=M):\n    x = 1\n",
    "if a:\n    x = 1\nelif b:\n    x = 2\nelse:\n    x = 3\n",
    "while a:\n    break\nelse:\n    pass\n",
    "for a, b in xs:\n    continue\nelse:\n    pass\n",
    "try:\n    x = 1\nexcept ValueError as e:\n    pass\nexcept:\n"
    "    pass\nelse:\n    pass\nfinally:\n    pass\n",
    "with open('f') as fh, lock():\n    pass\n",
    "import os.path as p, sys\n", "from a.b import c as d, e\n",
    "from . import x\n",
    "global x, y\n", "def f():\n    nonlocal x\n",
    "del x, y[0]\n", "raise ValueError('x') from e\n", "raise\n",
    "assert x, 'msg'\n", "def f():\n    return 1, 2\n",
    "x = yield 5\n", "x = yield from g()\n",
    "x: int = 5\ny: list[int]\n", "x += 1\nx //= 2\nx **= 3\n",
    "a = b = 1\n", "a, b = 1, 2\n", "[a, *b] = xs\n",
    "x = 'a' 'b' f'c{d}' 'e'\n", "x = f'{a!r:>10}'\n",
    "x = f'{{literal}} {a}'\n", "x = f'{a:{width}}'\n",
    "x = rb'raw\\n'\n", "x = 0x1F + 0o17 + 0b101 + 1_000_000\n",
    "x = 1.5e-3 + .5 + 5. + 1e6\n", "x = 3j\n",
    "x = 'a\\n\\x41\\u0042\\101'\n", "x = '''multi\nline'''\n",
    "print(1); print(2)\n", "if a: print(1); print(2)\n",
    "x = (\n    1 +\n    2)\n", "x = 1 + \\\n    2\n",
    "def f():\n    '''doc'''\n    return 1\n",
    "x = a if b else c\n", "x = -x ** 2\n", "x = (-x) ** 2\n",
    "match = 5\nprint(match)\n", "x = match(1)\n",
    "x = [1,2,3][0]\n", "print(*xs)\n", "x = a @ b\n",
    "async def f():\n    async for x in y:\n        pass\n"
    "    async with z:\n        pass\n",
]


class TreeEquivalenceTest(unittest.TestCase):
    def test_snippets_match_cpython_tree(self):
        for src in SNIPPETS:
            with self.subTest(src=src[:40]):
                self.assertEqual(
                    _dump(ast.parse(src)),
                    _dump(fe.parse_module(src, onyx_syntax=False)[0]))

    def test_differential_cases_match_cpython_tree(self):
        compared = 0
        for name, src in differential.CASES:
            if any(k in src for k in ("requires ", "ensures ", 'test "',
                                      "mut ", "ui ", "\nmatch ")):
                # ONYX-only syntax (match has ONYX's own IR:
                # cases/MatchCase, milestone 3), covered by the
                # milestone-3 suite instead of tree equivalence.
                continue
            try:
                expected = _dump(ast.parse(src))
            except SyntaxError:
                continue
            with self.subTest(case=name):
                self.assertEqual(expected, _dump(fe.parse_module(src)[0]))
            compared += 1
        self.assertGreaterEqual(compared, 150)

    def test_fast_paths_keep_exact_semantics(self):
        # Run 94 check_timing margin: walk collects
        # children inline, operators match by first
        # character, ASCII names scan/normalize in one
        # match, rust_str_literal escapes via a table.
        # Each fast path must be indistinguishable from
        # the straightforward form it replaced.
        def reference_walk(node):
            yield node
            for child in fe.iter_child_nodes(node):
                yield from reference_walk(child)

        for src in SNIPPETS:
            tree = fe.parse_module(src, onyx_syntax=False)[0]
            self.assertEqual(
                [type(n).__name__ for n in fe.walk(tree)],
                [type(n).__name__
                 for n in reference_walk(tree)], src[:40])
        # ASCII run followed by a wider name character
        # is one candidate name, not the ASCII prefix.
        self.assertEqual(fe.scan_name("abc"), 3)
        self.assertEqual(fe.scan_name("abc "), 3)
        self.assertEqual(fe.scan_name("abc\u064e"), 4)
        self.assertEqual(fe.normalize_name("abc_1", 1, 1),
                         "abc_1")
        with self.assertRaises(fe.FrontendSyntaxError):
            fe.normalize_name("x\u00b2", 1, 1)
        # Longest operator still wins within its group.
        tree = fe.parse_module("x **= 2\ny = a // b\n")[0]
        self.assertEqual(type(tree.body[0].op).__name__,
                         "Pow")
        self.assertEqual(type(tree.body[1].value.op).__name__,
                         "FloorDiv")

        def reference_literal(s):
            out = []
            for ch in s:
                if ch == '"':
                    out.append('\\"')
                elif ch == "\\":
                    out.append("\\\\")
                elif ch == "\n":
                    out.append("\\n")
                elif ch == "\r":
                    out.append("\\r")
                elif ch == "\t":
                    out.append("\\t")
                elif ord(ch) < 0x20 or \
                        0x202a <= ord(ch) <= 0x202e or \
                        0x2066 <= ord(ch) <= 0x2069:
                    out.append("\\u{%x}" % ord(ch))
                else:
                    out.append(ch)
            return '"' + "".join(out) + '"'

        sample = "".join(
            chr(code) for code in
            (*range(0x00, 0x300), *range(0x2020, 0x2070),
             0x7f, 0x627, 0x1f600))
        self.assertEqual(onyx.rust_str_literal(sample),
                         reference_literal(sample))


class NativeOnyxSyntaxTest(unittest.TestCase):
    def test_contracts_test_and_mut_parse_natively(self):
        src = ("def add(mut xs: list[int], v: int) -> int:\n"
               "    requires v > 0\n"
               "    ensures result == len(xs)\n"
               "    xs.append(v)\n"
               "    return len(xs)\n"
               "\n"
               "test \"add appends\":\n"
               "    assert add([1], 2) == 2\n")
        tree, tests = fe.parse_module(src)
        self.assertEqual(tests, [("add appends", 7)])
        fn = tree.body[0]
        self.assertEqual(fn.args.args[0].arg, "__onyx_mut_xs")
        kinds = [s.value.func.id for s in fn.body[:2]]
        self.assertEqual(kinds, ["__onyx_requires__", "__onyx_ensures__"])
        self.assertEqual(fn.body[0].value.args[1].value, "v > 0")
        self.assertEqual(tree.body[1].name, "__onyx_test_0")

    def test_duplicate_test_name_rejected(self):
        with self.assertRaises(fe.FrontendSyntaxError):
            fe.parse_module('test "a":\n    pass\ntest "a":\n    pass\n')

    def test_indented_test_rejected(self):
        with self.assertRaises(fe.FrontendSyntaxError) as ctx:
            fe.parse_module('if True:\n    test "a":\n        pass\n')
        self.assertIn("top level", str(ctx.exception))


class SyntaxErrorTest(unittest.TestCase):
    def assert_syntax(self, src, line, col_part):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler(src)
        message = str(ctx.exception)
        self.assertIn(f"line {line}:", message)
        self.assertIn("syntax error", message)
        self.assertIn(col_part, message)
        self.assertIn("fix:", message)
        self.assertIn("إصلاح:", message)

    def test_missing_colon_has_column_and_fix(self):
        self.assert_syntax("def f(x: int)\n    return x\n", 1, "column 14")

    def test_unterminated_string(self):
        self.assert_syntax('x = "abc\n', 1, "column 5")

    def test_bad_indent(self):
        self.assert_syntax("if True:\n    x = 1\n  y = 2\n", 3, "column")

    def test_missing_expression(self):
        self.assert_syntax("x = \n", 1, "column")

    def test_unclosed_bracket(self):
        self.assert_syntax("print((1 + 2)\n", 1, "column")

    def test_invalid_number(self):
        self.assert_syntax("x = 0123\n", 1, "column 5")


class Milestone1ReviewBreaksTest(unittest.TestCase):
    """Permanent cases for the milestone-1 independent-review breaks."""

    def assert_rejected(self, src, line, col):
        with self.assertRaises(onyx.OnyxError) as ctx:
            compiler = onyx.Compiler(src)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
        message = str(ctx.exception)
        self.assertIn(f"line {line}:", message)
        self.assertIn(f"(column {col})", message)
        self.assertIn("fix:", message)
        self.assertIn("إصلاح:", message)
        return message

    def test_unicode_digit_literals_rejected_not_crash(self):
        # Non-Nd digits (², ①) used to crash with ValueError; Arabic
        # Nd digits were silently accepted. CPython rejects all of
        # these in numeric literals, so ONYX rejects them explicitly.
        for src, col in (("x = ²\n", 5), ("x = ①\n", 5),
                         ("x = ١٢٣\n", 5), ("x = 1٣\n", 5),
                         ("x = .٥\n", 6), ("x = 1e٣\n", 5),
                         ("x = 1²\n", 5)):
            with self.subTest(src=src):
                self.assert_rejected(src, 1, col)

    def test_number_underscore_and_leading_zero_rules(self):
        for src in ("x = 0x__1\n", "x = 0b__1\n", "x = 0o__1\n",
                    "x = 0_1\n", "x = 01\n"):
            with self.subTest(src=src):
                self.assert_rejected(src, 1, 5)
        for src in ("x = 0_0\nprint(x)\n", "x = 0x_1\nprint(x)\n",
                    "x = 01.0\nprint(x)\n", "x = 1_000\nprint(x)\n"):
            with self.subTest(src=src):
                onyx.Compiler(src).generate()  # CPython accepts these

    def test_nfkc_names_collide_like_cpython(self):
        rust = onyx.Compiler("ｘ = 1\nx = 2\nprint(ｘ)\n").generate()
        self.assertIn("let mut x: i64 = 1", rust)
        self.assertNotIn("ｘ", rust)
        rust = onyx.Compiler("ﬁ = 1\nprint(fi)\n").generate()
        self.assertIn("let mut fi: i64 = 1", rust)
        self.assertNotIn("ﬁ", rust)
        # A name that only looks like a keyword after NFKC is rejected
        # explicitly, never silently turned into the keyword.
        self.assert_rejected("ｄｅｆ = 1\n", 1, 1)

    def test_non_xid_names_rejected_before_rustc(self):
        self.assert_rejected("x² = 5\nprint(x²)\n", 1, 2)
        self.assert_rejected("x·y = 5\n", 1, 2)
        self.assert_rejected("℘ = 5\n", 1, 1)
        # Arabic names and Arabic-Indic digits inside a name are XID.
        onyx.Compiler("عدد = 5\nprint(عدد)\n").generate()
        onyx.Compiler("x٣ = 5\nprint(x٣)\n").generate()

    def test_test_name_surrogate_and_triple_rejected(self):
        self.assert_rejected(
            'test "\\ud800":\n    assert True\nprint(1)\n', 1, 6)
        self.assert_rejected(
            'test """name""":\n    assert True\nprint(1)\n', 1, 6)
        self.assert_rejected(
            "test 'name':\n    assert True\nprint(1)\n", 1, 6)
        self.assert_rejected(
            'test f"name":\n    assert True\nprint(1)\n', 1, 6)

    def test_empty_fstring_is_empty_string(self):
        for src in ('print(f"")\n', "print(f'')\n",
                    'x = f""\nprint(len(x))\n',
                    'print(f"" "a")\n'):
            with self.subTest(src=src):
                onyx.Compiler(src).generate()
        tree, _tests = fe.parse_module('x = f""\n')
        joined = tree.body[0].value
        self.assertEqual([p.value for p in joined.values], [""])
        html = onyx.generate_ui_html(onyx.Compiler(
            'ui App:\n    column:\n        text f""\n'))
        self.assertIn("<p", html)

    def test_ui_triple_string_in_action_preserved_exactly(self):
        src = ("ui App:\n"
               '    state msg = ""\n'
               "    column:\n"
               "        text msg\n"
               '        button "Go" on_click=go\n'
               "    action go:\n"
               '        msg = """\n'
               "        hello\n"
               "          world\n"
               "\n"
               '        end"""\n')
        html = onyx.generate_ui_html(onyx.Compiler(src))
        self.assertIn(
            r'"\n        hello\n          world\n\n        end"', html)

    def test_ui_triple_string_content_at_column_zero(self):
        src = ("ui App:\n"
               '    state msg = ""\n'
               "    column:\n"
               "        text msg\n"
               '        button "Go" on_click=go\n'
               "    action go:\n"
               '        msg = """\n'
               "hello\n"
               '"""\n')
        html = onyx.generate_ui_html(onyx.Compiler(src))
        self.assertIn(r'"\nhello\n"', html)

    def test_ui_action_error_line_after_blank_lines(self):
        src = ("ui App:\n"
               "    state count = 0\n"
               "    column:\n"
               "        text count\n"
               '        button "Go" on_click=go\n'
               "    action go:\n"
               "        count = 1\n"
               "\n"
               "\n"
               '        count = "x" + \n')
        self.assert_rejected(src, 10, 23)

    def test_ui_action_bracket_and_comment_continuation(self):
        src = ("ui App:\n"
               "    state count = 0\n"
               "    column:\n"
               "        text count\n"
               '        button "Go" on_click=go\n'
               "    action go:\n"
               "# a comment at column zero\n"
               "        count = (1 +\n"
               "2)\n")
        html = onyx.generate_ui_html(onyx.Compiler(src))
        self.assertIn("state.count = __onyxCheckInt((1 + 2), 8)", html)

    def test_ui_window_duplicate_and_unquoted_rejected(self):
        self.assert_rejected(
            'ui App:\n    window title="A"\n    window title="B"\n'
            '    column:\n        text "hi"\n', 3, 5)
        self.assert_rejected(
            "ui App:\n    window title=Hello\n"
            '    column:\n        text "hi"\n', 2, 18)
        self.assert_rejected(
            "ui App:\n    window title=123\n"
            '    column:\n        text "hi"\n', 2, 18)

    def test_ui_errors_carry_column_and_fix(self):
        # Unknown element: column of the element keyword.
        self.assert_rejected(
            'ui App:\n    column:\n        text "hi"\n'
            '        slider "x"\n', 4, 9)
        # Bad prop value: column of the value, not the line start.
        self.assert_rejected(
            'ui App:\n    column padding=999:\n        text "hi"\n',
            2, 20)
        # Unknown prop: column of the key.
        self.assert_rejected(
            'ui App:\n    column colour=red:\n        text "hi"\n',
            2, 12)
        # Arabic digits in a ui prop are not an int literal.
        self.assert_rejected(
            'ui App:\n    column padding=١٢:\n        text "hi"\n',
            2, 20)
        # State literal: column of the literal.
        self.assert_rejected(
            'ui App:\n    state count = 0x__1\n'
            '    column:\n        text "hi"\n', 2, 19)
        # Text f-string: column inside the string in the file.
        self.assert_rejected(
            'ui App:\n    column:\n        text f"{count +}" size=20\n',
            3, 24)
        # Undefined name in text: its real line/column, never line 1.
        self.assert_rejected(
            'ui App:\n    column:\n        text f"{nope}"\n', 3, 17)

    def test_ui_depth_errors_carry_real_line(self):
        deep_action = (
            "ui App:\n    state count = 0\n    column:\n"
            "        text count\n"
            '        button "Go" on_click=go\n'
            "    action go:\n"
            "        count = " + "(" * 300 + "1" + ")" * 300 + "\n")
        message = self.assert_rejected(deep_action, 7, 237)
        self.assertIn("nested too deeply", message)
        lines = ["ui App:"]
        for i in range(105):
            lines.append("    " * (i + 1) + "column:")
        lines.append("    " * 106 + 'text "hi"')
        message = self.assert_rejected("\n".join(lines) + "\n", 103, 409)
        self.assertIn("nested too deeply", message)


class Milestone1SecondReviewBreaksTest(unittest.TestCase):
    """Permanent cases for the second milestone-1 review breaks."""

    def assert_rejected(self, src, line, col):
        with self.assertRaises(onyx.OnyxError) as ctx:
            compiler = onyx.Compiler(src)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
        message = str(ctx.exception)
        self.assertIn(f"line {line}:", message)
        self.assertIn(f"(column {col})", message)
        self.assertIn("fix:", message)
        self.assertIn("إصلاح:", message)
        return message

    def test_bom_offsets_unified_ui_test_and_contract(self):
        bom = "\ufeff"
        # A ui block after a BOM is still a ui block, and its errors
        # keep their real line/column (columns count from the first
        # real character, not from the BOM).
        html = onyx.generate_ui_html(onyx.Compiler(
            bom + 'ui App:\n    column:\n        text "hi"\n'))
        self.assertIn("<p", html)
        self.assert_rejected(
            bom + 'ui App:\n    column:\n        slider "x"\n', 3, 9)
        # A test block after a BOM parses (the name slice used to
        # shift by one and reject it).
        compiler = onyx.Compiler(
            bom + 'test "t":\n    assert True\nprint(1)\n')
        self.assertEqual(compiler.test_names, [("t", 1)])
        compiler.generate()
        # Contract condition text is complete after a BOM: the slice
        # used to lose its last character ("x > 10" for "x > 100").
        # The loop body and loop call site keep both contracts
        # unproven (milestone 2), so their runtime checks and texts
        # stay in the generated Rust.
        rust = onyx.Compiler(
            bom + "def f(x: int) -> int:\n"
            "    requires x > 100\n"
            "    ensures result > 100\n"
            "    y = x\n"
            "    while y > 1000:\n"
            "        y = y - 1\n"
            "    return x\n"
            "xs = [101]\n"
            "for v in xs:\n"
            "    print(f(v))\n").generate()
        self.assertIn("requires x > 100 in function", rust)
        self.assertIn("ensures result > 100 in function", rust)
        # Plain code and its error columns agree with the no-BOM file.
        onyx.Compiler(bom + "print(1)\n").generate()
        self.assert_rejected(bom + "x = ²\n", 1, 5)

    def test_depth_errors_in_normal_code_carry_column_and_fix(self):
        # Flat chains build a deep tree without parser recursion;
        # they used to report a line with no column and no fix.
        for src in ("x = " + "1 + " * 5000 + "1\n",
                    "x = " + "True and " * 5000 + "True\n",
                    "x = " + "not " * 5000 + "True\n",
                    "x = a" + ".b" * 5000 + "\n"):
            with self.subTest(src=src[:30]):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                message = str(ctx.exception)
                self.assertIn("line 1:", message)
                self.assertIn("nested too deeply", message)
                self.assertIn("(column ", message)
                self.assertNotIn("(column 1)", message)
                self.assertIn("fix:", message)
                self.assertIn("إصلاح:", message)
        # The and-chain points at the start of the expression.
        self.assert_rejected(
            "x = " + "True and " * 5000 + "True\n", 1, 5)

    def test_surrogate_errors_in_normal_code_carry_column_and_fix(self):
        self.assert_rejected('x = "\\ud800"\nprint(x)\n', 1, 5)
        self.assert_rejected('x = f"ab\\udfff"\nprint(x)\n', 1, 7)
        self.assert_rejected('assert True, "\\ud800"\n', 1, 14)
        self.assert_rejected('x = 1\ny = "ab\\ud800cd"\n', 2, 5)

    def test_tab_space_mixing_rejected_like_cpython_taberror(self):
        for src in ("if True:\n\tprint(1)\n        print(2)\n",
                    "if True:\n        print(1)\n\tprint(2)\n",
                    "if True:\n \tprint(1)\n\t print(2)\n",
                    "if True:\n    if True:\n\tprint(1)\n"):
            with self.subTest(src=repr(src)):
                message = self.assert_rejected(src, 3, 1)
                self.assertIn("inconsistent use of tabs and spaces",
                              message)
                self.assertIn("TabError", message)
        # Consistent tabs, consistent spaces, the same mixture on
        # every line, blank/comment lines and bracket continuations
        # are all accepted, as in CPython.
        for src in ("if True:\n\tprint(1)\n\tprint(2)\n",
                    "if True:\n    print(1)\n    print(2)\n",
                    "if True:\n \t print(1)\n \t print(2)\n",
                    "if True:\n\tprint(1)\n        # note\n\tprint(2)\n",
                    "x = (1 +\n\t2)\nprint(x)\n"):
            with self.subTest(src=repr(src)):
                onyx.Compiler(src).generate()

    def test_arabic_ui_names_and_comment_after_header(self):
        html = onyx.generate_ui_html(onyx.Compiler(
            "ui تطبيق: # تعليق بعد الترويسة\n"
            "    state عدد = 0\n"
            "    column:\n"
            "        text عدد\n"
            '        button "زود" on_click=زود\n'
            "    action زود:\n"
            "        عدد = عدد + 1\n"))
        self.assertIn("function __action_زود()", html)
        self.assertIn("state.عدد", html)
        self.assertIn('lang="ar"', html)
        # A comment after an English header is accepted too.
        onyx.generate_ui_html(onyx.Compiler(
            'ui App: # hello: world\n    column:\n        text "hi"\n'))
        # A non-XID ui name is still rejected explicitly, with the
        # column of the name.
        self.assert_rejected(
            'ui App:\n    state x² = 0\n    column:\n        text "hi"\n',
            2, 12)

    def test_nul_in_source_rejected(self):
        self.assert_rejected("x = 1\x00\nprint(x)\n", 1, 6)
        self.assert_rejected('x = "a\x00b"\nprint(x)\n', 1, 7)
        self.assert_rejected("# hi\x00\nprint(1)\n", 1, 5)
        self.assert_rejected(
            'ui App:\n    column:\n        text "a\x00b"\n', 3, 16)
        # An escaped NUL inside a string is text, not source NUL.
        onyx.Compiler('x = "a\\x00b"\nprint(x)\n').generate()


class Milestone1ThirdReviewBreaksTest(unittest.TestCase):
    """Permanent cases for the third milestone-1 review breaks."""

    def assert_rejected(self, src, line, col):
        with self.assertRaises(onyx.OnyxError) as ctx:
            compiler = onyx.Compiler(src)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
        message = str(ctx.exception)
        self.assertIn(f"line {line}:", message)
        self.assertIn(f"(column {col})", message)
        self.assertIn("fix:", message)
        self.assertIn("إصلاح:", message)
        return message

    def test_double_bom_rejected_once_in_total(self):
        bom = "\ufeff"
        # One BOM is stripped; a second one is an explicit error at
        # line 1, column 1 (like CPython reading a UTF-8 file), in
        # plain code, a ui block, a test block and a contract alike.
        # It used to be stripped once by extract_ui and again by the
        # parser, so doubled BOMs were silently accepted.
        for src in (
                bom * 2 + "x = 1\nprint(x)\n",
                bom * 3 + "x = 1\nprint(x)\n",
                bom * 2 + 'ui App:\n    column:\n        text "hi"\n',
                bom * 2 + 'test "t":\n    assert True\nprint(1)\n',
                bom * 2 + "def f(x: int) -> int:\n"
                "    requires x > 100\n"
                "    ensures result > 100\n"
                "    return x + 1\nprint(f(101))\n"):
            with self.subTest(src=repr(src[:12])):
                message = self.assert_rejected(src, 1, 1)
                self.assertIn("duplicate byte-order mark (BOM)", message)
        # The frontend entry points reject it too, not only Compiler.
        with self.assertRaises(fe.FrontendSyntaxError) as ctx:
            fe.parse_module(bom * 2 + "x = 1\n")
        self.assertEqual((ctx.exception.line, ctx.exception.col), (1, 1))
        # A single BOM still works everywhere (see also the second
        # review's BOM test), and BOMs inside a string or a comment
        # are content, not a file mark.
        onyx.Compiler(bom + "print(1)\n").generate()
        onyx.Compiler("# " + bom * 2 + '\nx = "' + bom * 2 + '"\n'
                      "print(len(x))\n").generate()

    def test_stray_bom_in_sub_source_rejected_with_position(self):
        bom = "\ufeff"
        # Sub-sources are not files: a BOM at the start of a ui
        # action body, an f-string field or a state literal is a
        # stray mid-file character, never a second stripped BOM.
        self.assert_rejected(
            "ui App:\n    state count = 0\n    column:\n"
            "        text count\n"
            '        button "Go" on_click=go\n'
            "    action go:\n        " + bom + "count = count + 1\n",
            7, 9)
        self.assert_rejected(
            'x = 1\nprint(f"{' + bom + 'x}")\n', 2, 10)
        self.assert_rejected(
            "ui App:\n    state count = " + bom + "0\n"
            "    column:\n        text count\n", 2, 19)

    def test_combining_mark_ui_names_accepted_like_normal_code(self):
        # Names with combining marks (fatha/shadda) are XID and
        # normal code accepts them; the ui header, state, text,
        # on_click and action must capture them as one name too.
        app = "ت\u064eطبيق"        # ui name with a fatha
        count = "ع\u064eدد"         # state name with a fatha
        bump = "ز\u064eو\u0651د"   # action name, fatha + shadda
        compiler = onyx.Compiler(
            f"ui {app}:\n"
            f"    state {count} = 0\n"
            "    column:\n"
            f"        text {count}\n"
            f'        text f"{{{count}}}"\n'
            f'        button "Go" on_click={bump}\n'
            f"    action {bump}:\n"
            f"        {count} = {count} + 1\n")
        self.assertEqual(compiler.ui["name"], app)
        self.assertEqual(list(compiler.ui["states"]), [count])
        self.assertEqual(list(compiler.ui["actions"]), [bump])
        html = onyx.generate_ui_html(compiler)
        self.assertIn(f"state.{count}", html)
        self.assertIn(f"function __action_{bump}()", html)
        # NFKC still unifies spellings: a state declared with a
        # combining acute is the same name as the precomposed
        # reference in text/action, exactly as in normal code.
        compiler = onyx.Compiler(
            "ui App:\n"
            "    state e\u0301tat = 0\n"
            "    column:\n"
            "        text \u00e9tat\n"
            '        button "Go" on_click=go\n'
            "    action go:\n"
            "        \u00e9tat = \u00e9tat + 1\n")
        self.assertEqual(list(compiler.ui["states"]), ["\u00e9tat"])
        self.assertIn("state.\u00e9tat",
                      onyx.generate_ui_html(compiler))

    def test_combining_mark_plus_non_xid_ui_name_rejected_at_char(self):
        # A combining-mark name followed by a non-XID character is
        # still rejected explicitly, at that character's column, in
        # every ui position -- never truncated to the valid prefix.
        count_bad = "ع\u064eدد\u00b2"
        bump_bad = "ز\u064eو\u0651د\u00b2"
        self.assert_rejected(
            "ui ت\u064eطبيق\u00b2:\n    column:\n"
            '        text "hi"\n', 1, 10)
        self.assert_rejected(
            f"ui App:\n    state {count_bad} = 0\n"
            '    column:\n        text "hi"\n', 2, 15)
        self.assert_rejected(
            "ui App:\n    column:\n"
            '        text "hi"\n'
            f"    action {bump_bad}:\n        pass\n", 4, 17)
        self.assert_rejected(
            "ui App:\n    state count = 0\n    column:\n"
            "        text count\n"
            f'        button "Go" on_click={bump_bad}\n'
            "    action go:\n        count = count + 1\n", 5, 35)
        self.assert_rejected(
            "ui App:\n    state count = 0\n    column:\n"
            f"        text {count_bad}\n", 4, 18)


class Milestone1FourthReviewBreaksTest(unittest.TestCase):
    """Permanent cases for the fourth milestone-1 review breaks."""

    def assert_rejected(self, src, line, col):
        with self.assertRaises(onyx.OnyxError) as ctx:
            compiler = onyx.Compiler(src)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
        message = str(ctx.exception)
        self.assertIn(f"line {line}:", message)
        self.assertIn(f"(column {col})", message)
        self.assertIn("fix:", message)
        self.assertIn("إصلاح:", message)
        return message

    def test_multiline_triple_quoted_state_accepted_exactly(self):
        # GRAMMAR says state = literal and triple-quoted strings are
        # string literals, so a multiline one is a state value --
        # both quote kinds, blank lines and raw leading/trailing
        # spaces preserved, following ui items not swallowed.
        compiler = onyx.Compiler(
            "ui App:\n"
            '    window title="T"\n'
            '    state msg = """hello   \n'
            "\n"
            '  world"""\n'
            "    state other = '''one\n"
            "two'''\n"
            "    state n = 3\n"
            "    column:\n"
            "        text msg\n"
            "        text other\n"
            "        text n\n"
            '        button "Go" on_click=go\n'
            "    action go:\n"
            '        msg = msg + "!"\n')
        compiler.generate()
        self.assertEqual(compiler.ui["states"]["msg"],
                         "hello   \n\n  world")
        self.assertEqual(compiler.ui["states"]["other"], "one\ntwo")
        self.assertEqual(compiler.ui["states"]["n"], 3)
        html = onyx.generate_ui_html(compiler)
        self.assertIn('"msg": "hello   \\n\\n  world"', html)
        self.assertIn("white-space:pre-wrap", html)

    def test_error_after_multiline_state_keeps_real_line_and_col(self):
        # Element, column-child, button and action errors after a
        # multiline state point at their own line/column.
        self.assert_rejected(
            'ui App:\n    state msg = """hello\n\nworld"""\n'
            "    bogus x\n    text msg\n", 5, 5)
        self.assert_rejected(
            'ui App:\n    state msg = """a\n\nb"""\n'
            "    column:\n        bogus x\n", 6, 9)
        self.assert_rejected(
            'ui App:\n    state msg = """a\nb"""\n'
            '    text msg\n    button "Go" on_click=nope\n'
            "    action go:\n        pass\n", 5, 26)
        self.assert_rejected(
            'ui App:\n    state msg = """hello\nworld"""\n'
            '    text msg\n    button "Go" on_click=go\n'
            "    action go:\n        msg = undefined_name\n", 7, 15)
        # Junk after the closing quotes is rejected on its own line.
        self.assert_rejected(
            'ui App:\n    state msg = """a\nb""" junk\n'
            "    text msg\n", 3, 6)
        # A surrogate escape on a continuation line is reported
        # there, not on the state line.
        self.assert_rejected(
            'ui App:\n    state msg = """a\n\\ud800"""\n'
            "    text msg\n", 3, 1)
        # Unclosed: the fix really is to close the string, reported
        # at the value's own line/column.
        message = self.assert_rejected(
            'ui App:\n    state msg = """hello\nworld\n'
            "    text msg\n", 2, 17)
        self.assertIn("close the string", message)

    def test_non_utf8_source_rejected_with_line_col_and_fix(self):
        # A latin-1 file used to leak a raw Python UnicodeDecodeError
        # with no line/column/fix from every command. Now every
        # source-reading entry point rejects it explicitly, the
        # column counting characters (Arabic before the bad byte),
        # not bytes.
        data = 'x = 1\nprint("مرحبا'.encode("utf-8") + b"\xe9\")\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "latin1.onx")
            with open(path, "wb") as f:
                f.write(data)
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.read_source(path)
            message = str(ctx.exception)
            self.assertIn("line 2:", message)
            self.assertIn("(column 13)", message)
            self.assertIn("not valid UTF-8", message)
            self.assertIn("save the file as UTF-8", message)
            self.assertIn("احفظ الملف بترميز UTF-8", message)
            self.assertNotIn("codec can't decode", message)
            for argv in (["build", path, "-o", os.path.join(tmp, "x")],
                         ["run", path], ["test", path],
                         ["emit-rust", path], ["emit-ui", path]):
                with self.subTest(argv=argv[0]):
                    proc = subprocess.run(
                        [sys.executable, os.path.join(ROOT, "onyx.py")]
                        + argv, capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("line 2:", proc.stderr)
                    self.assertIn("(column 13)", proc.stderr)
                    self.assertIn("احفظ الملف بترميز UTF-8",
                                  proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)
        # Position details: truncated UTF-8 at EOF, a bad byte after
        # the one allowed BOM (BOM does not count in the column),
        # and CRLF line endings.
        for data, line, col in (
                (b'print("caf\xc3', 1, 11),
                (b"\xef\xbb\xbf" + b'print("caf\xe9")\n', 1, 11),
                (b'x = 1\r\nprint("caf\xe9")\r\n', 2, 11)):
            with self.subTest(data=data):
                with tempfile.TemporaryDirectory() as tmp:
                    path = os.path.join(tmp, "bad.onx")
                    with open(path, "wb") as f:
                        f.write(data)
                    with self.assertRaises(onyx.OnyxError) as ctx:
                        onyx.read_source(path)
                    self.assertEqual(
                        (ctx.exception.line, ctx.exception.col),
                        (line, col))


class NoPythonAstTest(unittest.TestCase):
    def test_compiler_does_not_import_ast(self):
        code = ("import sys; sys.path.insert(0, %r); import onyx; "
                "onyx.compile_source('print(1)'); "
                "assert 'ast' not in sys.modules, 'ast imported'; "
                "print('no-ast ok')") % ROOT
        proc = subprocess.run([sys.executable, "-c", code],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("no-ast ok", proc.stdout)

    def test_no_ast_reference_in_compiler_sources(self):
        # packages.py is loaded by onyx.py for package
        # projects, and fingerprint.py at every startup, so
        # both are compiler sources for this rule too (a
        # top-level ``import inspect`` in packages once
        # pulled in ast transitively).
        for name in ("onyx.py", "frontend.py", "packages.py",
                     "fingerprint.py"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("import ast", text, name)
            self.assertNotIn("ast.parse", text, name)
            self.assertNotIn("ast.walk", text, name)


class ReturnPathAnalysisTest(unittest.TestCase):
    """A declared return type must hold on every path.

    Regression family: the old check looked only at the last
    statement, and treated any `return` anywhere inside a
    `while True` body as proof. That falsely rejected a return
    followed by dead code, and falsely accepted a conditional or
    unreachable return inside `while True` whose break path fell
    off the end of the function into a runtime "missing return"
    with no ONYX line.
    """

    ACCEPTED = (
        # Dead code after a return does not un-return the function.
        "def f() -> int:\n    return 1\n    print(2)\nprint(f())\n",
        "def f() -> int:\n    return 1\n    pass\nprint(f())\n",
        "def f(a: int) -> int:\n    if a > 0:\n        return 1\n"
        "        print(9)\n    else:\n        return 2\n    print(3)\n"
        "print(f(1))\n",
        "def f(a: int) -> int:\n    match a:\n        case 1:\n"
        "            return 1\n            print(9)\n        case _:\n"
        "            return 2\nprint(f(1))\n",
        "def f() -> int:\n    while True:\n        return 1\n"
        "    print(2)\nprint(f())\n",
        # Search loop: conditional return, otherwise iterate.
        # Control never reaches past the loop.
        "def f(a: int) -> int:\n    while True:\n"
        "        if a > 0:\n            return 1\n        a = a + 1\n"
        "print(f(0))\n",
    )

    REJECTED = (
        # A break path out of `while True` falls off the end,
        # however many returns the body merely contains.
        "def f(a: int) -> int:\n    while True:\n"
        "        if a > 0:\n            return 1\n        break\n"
        "print(f(0))\n",
        "def f() -> int:\n    while True:\n        break\n"
        "        return 1\nprint(f())\n",
        "def f() -> int:\n    while True:\n        continue\n"
        "        return 1\nprint(f())\n",
        "def f() -> int:\n    while True:\n"
        "        for i in range(0):\n            return 1\n"
        "        break\nprint(f())\n",
        "def f(a: int) -> int:\n    while True:\n        match a:\n"
        "            case 1:\n                return 1\n"
        "            case _:\n                break\nprint(f(2))\n",
        "def f() -> int:\n    while True:\n        while True:\n"
        "            break\n            return 1\n        break\n"
        "print(f())\n",
        # No reachable return at all still rejects, as before.
        "def f() -> int:\n    while True:\n        pass\nprint(f())\n",
        "def f(a: int) -> int:\n    if a > 0:\n        return 1\n"
        "print(f(1))\n",
    )

    def test_return_on_every_path_accepted(self):
        for src in self.ACCEPTED:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()

    def test_fall_off_the_end_rejected_at_compile_time(self):
        for src in self.REJECTED:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("must return a int on every path",
                              str(ctx.exception))

    def test_dead_code_is_still_type_checked(self):
        # Accepting dead code after a return must not stop the
        # checker from reporting errors inside it, at their line.
        src = ("def f() -> int:\n    return 1\n"
               "    print(undefined)\nprint(f())\n")
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler(src).generate()
        self.assertIn("line 3:", str(ctx.exception))
        self.assertIn("undefined", str(ctx.exception))


class DefiniteAssignmentTest(unittest.TestCase):
    """`x: int` then assignment: a read is accepted exactly
    when every path that can reach it assigned x.

    Regression family: the merge intersected every branch
    whether it fell through or not, and loops restored the
    entry state unconditionally -- so an else that returns, a
    constant branch, a non-empty literal range and a
    while True that assigns before its break were all falsely
    rejected as "may be used before it is assigned".
    """

    ACCEPTED = (
        # One branch assigns, the other never falls through.
        "def f(c: bool) -> int:\n    x: int\n    if c:\n"
        "        x = 1\n    else:\n        return 0\n"
        "    return x\nprint(f(True))\n",
        "def f(c: bool) -> int:\n    x: int\n    if c:\n"
        "        return 0\n    else:\n        x = 2\n"
        "    return x\nprint(f(True))\n",
        "x: int\nif 1 == 2:\n    exit(0)\nelse:\n    x = 2\nprint(x)\n",
        # Elif chain: the returning arm does not block.
        "def f(n: int) -> int:\n    x: int\n    if n == 1:\n"
        "        x = 1\n    elif n == 2:\n        return 0\n"
        "    else:\n        x = 3\n    return x\nprint(f(1))\n",
        # Constant branches prune the dead side.
        "x: int\nif True:\n    x = 1\nprint(x)\n",
        "x: int\nif False:\n    pass\nelse:\n    x = 2\nprint(x)\n",
        "x: int\nif True:\n    x = 1\nelse:\n    pass\nprint(x)\n",
        # Match: an exiting or constant-dead case does not block.
        "enum S:\n    a\n    b\ndef f(s: S) -> int:\n    x: int\n"
        "    match s:\n        case S.a:\n            x = 1\n"
        "        case S.b:\n            return 0\n"
        "    return x\nprint(f(S.a))\n",
        "x: int\nmatch 1:\n    case 1:\n        x = 1\n"
        "    case _:\n        pass\nprint(x)\n",
        # Guaranteed loops assign before any fall-through.
        "x: int\nfor i in range(3):\n    x = i\nprint(x)\n",
        "x: int\nfor i in [7, 8]:\n    x = i\nprint(x)\n",
        "x: int\nwhile True:\n    x = 1\n    break\nprint(x)\n",
        "def f(c: bool) -> int:\n    x: int\n    while True:\n"
        "        x = 1\n        if c:\n            break\n"
        "    return x\nprint(f(True))\n",
        "def f(c: bool) -> int:\n    x: int\n"
        "    for i in range(3):\n        x = i\n"
        "        if c:\n            continue\n"
        "    return x\nprint(f(True))\n",
        # Declared containers/struct/enum/result, same rule.
        "struct P:\n    x: int\n    s: str\np: P\nif True:\n"
        "    p = P(x=1, s=\"a\")\nprint(p.x)\n",
        "enum S:\n    a\n    b\ns: S\nif True:\n    s = S.b\n"
        "print(s)\n",
        "r: result[int]\nif True:\n    r = ok(1)\nmatch r:\n"
        "    case ok(v):\n        print(v)\n"
        "    case err(e):\n        print(e)\n",
    )

    REJECTED = (
        # A falling path that does not assign still rejects.
        "x: int\nif 1 < 2:\n    x = 1\nprint(x)\n",
        "x: int\nif False:\n    x = 1\nprint(x)\n",
        "x: int\ni = 0\nwhile i < 3:\n    x = i\n    i += 1\n"
        "print(x)\n",
        "n = 3\nx: int\nfor i in range(n):\n    x = i\nprint(x)\n",
        "x: int\nfor i in range(0):\n    x = i\nprint(x)\n",
        # Break/continue before the assignment is a reaching
        # path that never assigned.
        "def f(c: bool) -> int:\n    x: int\n    while True:\n"
        "        if c:\n            break\n        x = 1\n"
        "        break\n    return x\nprint(f(True))\n",
        "def f(c: bool) -> int:\n    x: int\n"
        "    for i in range(3):\n        if c:\n"
        "            continue\n        x = i\n"
        "    return x\nprint(f(True))\n",
        # First iteration reads before any assignment.
        "x: int\nfor i in range(3):\n    print(x)\n    x = i\n",
        # A falling match case that does not assign.
        "enum S:\n    a\n    b\ndef f(s: S) -> int:\n    x: int\n"
        "    match s:\n        case S.a:\n            pass\n"
        "        case S.b:\n            return 0\n"
        "    return x\nprint(f(S.a))\n",
        "x: int\nmatch 1:\n    case 1:\n        pass\n"
        "    case _:\n        x = 1\nprint(x)\n",
        # Mutation channels are reads too.
        "ys: list[int]\nys.append(1)\nprint(ys)\n",
        "def add(mut xs: list[int]):\n    xs.append(1)\n"
        "ys: list[int]\nadd(ys)\nprint(ys)\n",
    )

    def test_assigned_on_every_reaching_path_accepted(self):
        for src in self.ACCEPTED:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()

    def test_unassigned_on_a_reaching_path_rejected(self):
        for src in self.REJECTED:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("may be used before it is assigned",
                              str(ctx.exception))

    def test_declaration_default_is_unobservable(self):
        # The generated default exists only so rustc does not
        # reject what ONYX proved assigned (it does not prune
        # constant branches); reading before assignment is
        # still the error above, never the default.
        rust = onyx.Compiler(
            "x: int\nif True:\n    x = 1\nprint(x)\n").generate()
        self.assertIn("let mut x: i64 = 0;", rust)
        with self.assertRaises(onyx.OnyxError):
            onyx.Compiler("x: int\nprint(x)\n").generate()


class DiscardedPureCallTest(unittest.TestCase):
    """A call statement that provably does nothing but return
    a thrown-away value is the bare-expression mistake one
    call deep. A call with an effect may discard its value.
    """

    REJECTED = (
        "def f(n: int) -> int:\n    return n + 1\nf(1)\n",
        "xs = [1, 2]\nlen(xs)\nprint(2)\n",
        "s = \"a\"\ns.upper()\nprint(s)\n",
        # Transitive and recursive purity.
        "def g() -> int:\n    return 1\n"
        "def f() -> int:\n    return g() + 1\nf()\n",
        "def f(n: int) -> int:\n    if n <= 0:\n"
        "        return 0\n    return f(n - 1) + 1\nf(3)\n",
        # A contract does not make the call an effect.
        "def f(n: int) -> int:\n    requires n > 0\n"
        "    return n\nf(1)\n",
        # Observation alone: the value was the whole point.
        "file_exists(\"x\")\nprint(1)\n",
        "struct P:\n    x: int\nP(x=1)\nprint(1)\n",
        # Even uncalled, and even in dead code, as a bare
        # expression is.
        "def g() -> int:\n    return 1\ndef f() -> int:\n"
        "    g()\n    return 2\nprint(1)\n",
        "def f() -> int:\n    return 1\nif False:\n    f()\n"
        "print(1)\n",
    )

    ACCEPTED = (
        # Effect inside, value incidental.
        "def f(n: int) -> int:\n    print(n)\n"
        "    return n + 1\nf(1)\n",
        "def g() -> int:\n    print(1)\n    return 1\n"
        "def f() -> int:\n    return g() + 1\nf()\n",
        # Mutation through mut / a mutating method.
        "def add(mut xs: list[int]) -> int:\n"
        "    xs.append(3)\n    return len(xs)\n"
        "ys = [1]\nadd(ys)\nprint(ys)\n",
        "xs = [1]\nxs.append(2)\nprint(xs)\n",
        # An assert inside is the call's purpose.
        "def f(n: int) -> int:\n    assert n > 0\n"
        "    return n\nf(1)\nprint(2)\n",
        # The effect is in an argument / receiver.
        "def g() -> int:\n    print(1)\n    return 1\n"
        "def f(n: int) -> int:\n    return n + 1\nf(g())\n",
        "def g() -> str:\n    print(1)\n    return \"a\"\n"
        "g().upper()\n",
        # Void calls have no value to throw away.
        "def f():\n    pass\nf()\nprint(1)\n",
        "print(1)\n",
    )

    def test_pure_call_discarded_rejected(self):
        for src in self.REJECTED:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn(
                    "a bare expression statement does nothing",
                    str(ctx.exception))
                self.assertIn("assign the call's value",
                              str(ctx.exception))

    def test_effectful_call_discarded_accepted(self):
        for src in self.ACCEPTED:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()


class RobustnessTest(unittest.TestCase):
    def test_deep_nesting_is_explicit_error_not_crash(self):
        for src in ("print(" + "(" * 5000 + "1" + ")" * 5000 + ")\n",
                    "x = " + "-" * 5000 + "1\n",
                    "x = " + "1 + " * 5000 + "1\n",
                    "x = " + "a and " * 5000 + "a\n"):
            with self.assertRaises(onyx.OnyxError):
                onyx.Compiler(src).generate()

    def test_unsupported_constructs_rejected_by_name(self):
        # match/dict/import became supported in milestone 3; these
        # remain explicit rejections by name.
        for src, needle in (
                ("x = {1, 2}\n", "set"),
                ("class Foo:\n    pass\n", "class"),
                ("x = lambda a: a\n", "lambda")):
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.Compiler(src).generate()
            self.assertIn(needle, str(ctx.exception).lower())

    def test_fuzz_seeded_no_crashes(self):
        result = fuzz_frontend.run(count=5000, seed=20261229)
        self.assertEqual(result["crashes"], [])
        self.assertEqual(result["count"], 5000)


if __name__ == "__main__":
    unittest.main()
