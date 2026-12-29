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
                                      "mut ", "ui ")):
                continue  # ONYX-only syntax, covered natively below
            try:
                expected = _dump(ast.parse(src))
            except SyntaxError:
                continue
            with self.subTest(case=name):
                self.assertEqual(expected, _dump(fe.parse_module(src)[0]))
            compared += 1
        self.assertGreaterEqual(compared, 150)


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
        for name in ("onyx.py", "frontend.py"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("import ast", text, name)
            self.assertNotIn("ast.parse", text, name)
            self.assertNotIn("ast.walk", text, name)


class RobustnessTest(unittest.TestCase):
    def test_deep_nesting_is_explicit_error_not_crash(self):
        for src in ("print(" + "(" * 5000 + "1" + ")" * 5000 + ")\n",
                    "x = " + "-" * 5000 + "1\n",
                    "x = " + "1 + " * 5000 + "1\n",
                    "x = " + "a and " * 5000 + "a\n"):
            with self.assertRaises(onyx.OnyxError):
                onyx.Compiler(src).generate()

    def test_unsupported_constructs_rejected_by_name(self):
        for src, needle in (
                ("match x:\n    case 1:\n        pass\n", "match"),
                ("x = {1: 2}\n", "dict"),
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
