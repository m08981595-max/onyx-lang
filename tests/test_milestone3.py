#!/usr/bin/env python3
"""Milestone 3 tests: a real program in ONYX.

Error values (result[T] must be handled), struct/enum/match,
dict, import (local modules + stdlib, cycles rejected), files,
input, program args, and the 500+ line study_tasks program run
through realistic command scenarios.

Run:  python3 tests/test_milestone3.py
"""
import ntpath
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import onyx  # noqa: E402

ONYX = os.path.join(ROOT, "onyx.py")


class _Proc:
    """Completed process with stdout/stderr decoded exactly.

    Text-mode capture would translate newlines on Windows and
    hide real line-ending differences; bytes are decoded as
    UTF-8 with no translation, on every platform alike.
    """

    def __init__(self, proc):
        self.returncode = proc.returncode
        self.stdout = proc.stdout.decode("utf-8")
        self.stderr = proc.stderr.decode("utf-8")


def _canon_path(path):
    """One spelling for path comparisons in tests.

    Windows realpath/readlink may return the extended-length
    form (\\\\?\\C:\\...) for the file a test built as
    C:\\..., and a temp dir may be spelled with a short 8.3
    name where realpath returns the long one (Windows CI run
    52562073286).  Absolute paths are realpath-resolved and
    the extended prefix stripped, so both spellings compare
    equal -- while a genuinely different file still differs.
    Relative symlink targets are compared as stored.
    """
    text = str(path)
    if os.path.isabs(text):
        text = os.path.realpath(text)
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif len(text) > 6 and text.startswith("\\\\?\\") \
            and text[5] == ":":
        text = text[4:]
    return os.path.normcase(text)


def _canon_paths(paths):
    return [_canon_path(p) for p in paths]


def run_source(source, args=(), stdin="", files=None):
    """Build+run a one-file program in a temp dir; return proc.

    Source and fixture files are written as exact UTF-8 bytes,
    never text mode: on Windows, text mode translates "\n" to
    "\r\n" while writing, so a fixture written as "a\r\nb\r\n"
    landed on disk as "a\r\r\nb\r\r\n" and the CRLF test saw
    '5\n6\n' instead of '3\n4\n' (Windows CI run 52525032723).
    The language semantics were right; the harness was not.
    Exact bytes make the fixture identical on Windows/Linux.
    """
    tmp = tempfile.mkdtemp(prefix="onyx-m3-")
    path = os.path.join(tmp, "main.onx")
    with open(path, "wb") as f:
        f.write(source.encode("utf-8"))
    for name, content in (files or {}).items():
        with open(os.path.join(tmp, name), "wb") as f:
            f.write(content.encode("utf-8"))
    exe = os.path.join(tmp, "program.exe" if sys.platform == "win32"
                       else "program")
    build = _Proc(subprocess.run(
        [sys.executable, ONYX, "build", path, "-o", exe, "--quiet"],
        capture_output=True, cwd=tmp))
    if build.returncode != 0:
        return build, tmp
    proc = _Proc(subprocess.run(
        [exe] + list(args), input=stdin.encode("utf-8"),
        capture_output=True, cwd=tmp))
    return proc, tmp


class RejectMixin:
    def assert_rejected(self, source, needle, base_dir=None):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler(source, base_dir=base_dir).generate()
        self.assertIn(needle, str(ctx.exception))


class TestResultValues(RejectMixin, unittest.TestCase):
    def test_handled_result_runs(self):
        proc, _ = run_source(
            'def parse(s: str) -> result[int]:\n'
            '    return parse_int(s)\n'
            'match parse("42"):\n'
            '    case ok(v):\n'
            '        print(v + 1)\n'
            '    case err(e):\n'
            '        print(e)\n'
            'match parse("x"):\n'
            '    case ok(v):\n'
            '        print(v)\n'
            '    case err(e):\n'
            '        print("handled")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "43\nhandled\n")

    def test_discarded_result_rejected(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\nf()\n',
            "is discarded")

    def test_unhandled_result_variable_rejected(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\nr = f()\nprint(1)\n',
            "never handled")

    def test_overwritten_result_rejected(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\n'
            'r = f()\nr = f()\n'
            'match r:\n    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print(e)\n',
            "before it was handled")

    def test_match_missing_err_rejected(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\n'
            'match f():\n    case ok(v):\n        print(v)\n',
            "must handle both ok and err")

    def test_result_ignored_inside_block_rejected(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\n'
            'if True:\n    r = f()\n    print(1)\n',
            "never handled")
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\n'
            'for i in range(2):\n    r = f()\n    print(i)\n',
            "never handled")

    def test_err_needs_declared_type(self):
        self.assert_rejected('r = err("boom")\nprint(1)\n',
                             "needs a declared result type")

    def test_result_not_printable_or_comparable(self):
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\nprint(f())\n',
            "print cannot print a result[int]")
        self.assert_rejected(
            'def f() -> result[int]:\n    return ok(1)\n'
            'print(f() == f())\n',
            "a result cannot be compared")


class TestStructEnumMatch(RejectMixin, unittest.TestCase):
    SRC = (
        'struct Task:\n    title: str\n    done: bool\n'
        'enum Status:\n    todo\n    doing\n    done\n')

    def test_struct_enum_match_runs(self):
        proc, _ = run_source(self.SRC +
            't = Task(title="study", done=False)\n'
            't.done = True\n'
            's = Status.doing\n'
            'print(t.title, t.done, s)\n'
            'match s:\n'
            '    case Status.todo:\n        print("todo")\n'
            '    case Status.doing:\n        print("doing")\n'
            '    case Status.done:\n        print("done")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "study True doing\ndoing\n")

    def test_match_not_exhaustive_rejected(self):
        self.assert_rejected(self.SRC +
            's = Status.todo\n'
            'match s:\n'
            '    case Status.todo:\n        print(1)\n'
            '    case Status.done:\n        print(2)\n',
            "not exhaustive; missing case(s): Status.doing")

    def test_struct_alias_rejected_copy_explicit(self):
        self.assert_rejected(self.SRC +
            't = Task(title="x", done=False)\nu = t\nprint(u.title)\n',
            ".copy() for an explicit copy")

    def test_struct_param_read_only_without_mut(self):
        self.assert_rejected(self.SRC +
            'def finish(t: Task) -> None:\n    t.done = True\n'
            't = Task(title="x", done=False)\nfinish(t)\n',
            "read-only parameter")

    def test_mut_struct_param_visible_to_caller(self):
        proc, _ = run_source(self.SRC +
            'def finish(mut t: Task) -> None:\n    t.done = True\n'
            't = Task(title="x", done=False)\nfinish(t)\n'
            'print(t.done)\n')
        self.assertEqual(proc.stdout, "True\n", proc.stderr)

    def test_struct_construction_errors(self):
        self.assert_rejected(self.SRC + 't = Task(title="x")\n',
                             "missing field(s): done")
        self.assert_rejected(self.SRC +
                             't = Task(title="x", done=False, extra=1)\n',
                             'has no field "extra"')
        self.assert_rejected(self.SRC + 't = Task("x")\n',
                             "takes 2 field value(s)")

    def test_unknown_field_and_variant(self):
        self.assert_rejected(self.SRC +
            't = Task(title="x", done=False)\nprint(t.nope)\n',
            'has no field "nope"')
        self.assert_rejected(self.SRC + 's = Status.later\n',
                             'has no variant "later"')

    def test_recursive_struct_rejected(self):
        self.assert_rejected(
            'struct Node:\n    next: Node\n    value: int\nprint(1)\n',
            "contains itself directly")

    def test_list_of_structs_and_field_assign_through_index(self):
        proc, _ = run_source(self.SRC +
            'xs: list[Task] = [Task(title="a", done=False), '
            'Task(title="b", done=False)]\n'
            'xs[1].done = True\n'
            'for t in xs:\n    print(t.title, t.done)\n')
        self.assertEqual(proc.stdout, "a False\nb True\n", proc.stderr)


class TestDict(RejectMixin, unittest.TestCase):
    def test_dict_round_trip_insertion_order(self):
        proc, _ = run_source(
            'd: dict[str, int] = {"b": 2}\n'
            'd["a"] = 1\n'
            'd["b"] = 20\n'
            'for k in d:\n    print(k)\n'
            'match d["b"]:\n'
            '    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print(e)\n'
            'match d.remove("a"):\n'
            '    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print(e)\n'
            'print(len(d), "a" in d)\n')
        self.assertEqual(proc.stdout, "b\na\n20\n1\n1 False\n",
                         proc.stderr)

    def test_missing_key_is_error_value(self):
        proc, _ = run_source(
            'd = {"a": 1}\n'
            'match d["missing"]:\n'
            '    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print("missing handled")\n')
        self.assertEqual(proc.stdout, "missing handled\n", proc.stderr)

    def test_dict_alias_and_duplicate_key_rejected(self):
        self.assert_rejected('d = {"a": 1}\ne = d\nprint(len(e))\n',
                             ".copy() for an explicit copy")
        self.assert_rejected('d = {"a": 1, "a": 2}\nprint(len(d))\n',
                             "duplicate dict key")

    def test_empty_dict_needs_type(self):
        self.assert_rejected('d = {}\nprint(len(d))\n',
                             "an empty dict needs a declared type")


class TestImport(RejectMixin, unittest.TestCase):
    def test_local_module_qualified_and_from(self):
        proc, _ = run_source(
            'import helper\nfrom helper import Kind\n'
            'items: list[helper.Item] = []\n'
            'items.append(helper.Item(name="pen", qty=4))\n'
            'print(helper.total(items), Kind.tool)\n',
            files={"helper.onx":
                   'struct Item:\n    name: str\n    qty: int\n'
                   'enum Kind:\n    food\n    tool\n'
                   'def total(items: list[Item]) -> int:\n'
                   '    sum = 0\n'
                   '    for it in items:\n'
                   '        sum = sum + it.qty\n'
                   '    return sum\n'
                   'test "helper total":\n'
                   '    assert total([Item(name="a", qty=2)]) == 2\n'})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "4 tool\n")

    def test_stdlib_import(self):
        proc, _ = run_source(
            'import nums\nimport text\nimport lists\n'
            'print(nums.clamp(99, 0, 10), text.repeat("ab", 2), '
            'lists.sum_ints([1, 2, 3]))\n')
        self.assertEqual(proc.stdout, "10 abab 6\n", proc.stderr)

    def test_import_cycle_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.onx"), "w") as f:
                f.write("import b\ndef fa() -> int:\n    return 1\n")
            with open(os.path.join(tmp, "b.onx"), "w") as f:
                f.write("import a\ndef fb() -> int:\n    return 2\n")
            self.assert_rejected("import a\nprint(a.fa())\n",
                                 "import cycle", base_dir=tmp)

    def test_import_unknown_and_star_rejected(self):
        self.assert_rejected("import nope_module\nprint(1)\n",
                             'cannot find module "nope_module"')
        self.assert_rejected("from nums import *\nprint(1)\n",
                             "import * is not supported")
        self.assert_rejected("from nums import nope\nprint(1)\n",
                             'has no "nope"')

    def test_imported_top_level_code_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "side.onx"), "w") as f:
                f.write('print("side effect")\n'
                         'def f() -> int:\n    return 1\n')
            self.assert_rejected("import side\nprint(side.f())\n",
                                 "may only contain", base_dir=tmp)


class TestFilesInputArgs(unittest.TestCase):
    def test_files_input_args(self):
        proc, tmp = run_source(
            'match args():\n'
            '    case ok(a):\n        print(len(a), a[0])\n'
            '    case err(e):\n        print(e)\n'
            'match write_file("out.txt", "one\\ntwo\\n"):\n'
            '    case ok(n):\n        print("wrote", n)\n'
            '    case err(e):\n        print(e)\n'
            'match append_file("out.txt", "three\\n"):\n'
            '    case ok(n):\n        print("appended", n)\n'
            '    case err(e):\n        print(e)\n'
            'match read_file("out.txt"):\n'
            '    case ok(text):\n        print(len(text.split("\\n")))\n'
            '    case err(e):\n        print(e)\n'
            'print(file_exists("out.txt"), file_exists("nope.txt"))\n'
            'match input("name? "):\n'
            '    case ok(line):\n        print(f"hi {line}")\n'
            '    case err(e):\n        print(e)\n'
            'match read_file("nope.txt"):\n'
            '    case ok(text):\n        print(text)\n'
            '    case err(e):\n        print("read error handled")\n',
            args=["first", "second"], stdin="Abdullah\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout,
            "2 first\nwrote 8\nappended 6\n4\nTrue False\n"
            "name? hi Abdullah\nread error handled\n")
        with open(os.path.join(tmp, "out.txt"), "rb") as f:
            self.assertEqual(f.read(), b"one\ntwo\nthree\n")

    def test_input_eof_is_error_value(self):
        proc, _ = run_source(
            'match input():\n'
            '    case ok(line):\n        print(line)\n'
            '    case err(e):\n        print("eof handled")\n',
            stdin="")
        self.assertEqual(proc.stdout, "eof handled\n", proc.stderr)

    def test_crlf_read_normalized_write_exact(self):
        # One semantics on Windows and Linux: read_file normalizes
        # CRLF and CR to \n; write_file writes exactly the bytes
        # given.  Fixtures are exact bytes (see run_source): the
        # Windows CI failure '5\n6\n' != '3\n4\n' (run
        # 52525032723) was the harness writing "a\r\nb\r\n" in
        # text mode, which became "a\r\r\nb\r\r\n" on disk.
        proc, tmp = run_source(
            'match read_file("crlf.txt"):\n'
            '    case ok(text):\n'
            '        print(len(text.split("\\n")))\n'
            '        match write_file("copy.txt", text):\n'
            '            case ok(n):\n                print(n)\n'
            '            case err(e):\n                print(e)\n'
            '    case err(e):\n        print(e)\n'
            'match read_file("cr.txt"):\n'
            '    case ok(text):\n'
            '        print(len(text.split("\\n")))\n'
            '    case err(e):\n        print(e)\n',
            files={"crlf.txt": "a\r\nb\r\n",
                   "cr.txt": "a\rb\r"})
        self.assertEqual(proc.stdout, "3\n4\n3\n", proc.stderr)
        with open(os.path.join(tmp, "crlf.txt"), "rb") as f:
            self.assertEqual(f.read(), b"a\r\nb\r\n")
        with open(os.path.join(tmp, "copy.txt"), "rb") as f:
            self.assertEqual(f.read(), b"a\nb\n")


class TestResultPathAnalysis(RejectMixin, unittest.TestCase):
    """Decision 5 path analysis: handling in one branch only is
    ignoring on the other paths (independent review, milestone 3).
    """

    H = 'def f() -> result[int]:\n    return ok(1)\n'
    M = ('match r:\n    case ok(v):\n        print(v)\n'
         '    case err(e):\n        print(e)\n')

    def indent(self, text, pad="    "):
        return "".join(pad + line + "\n"
                       for line in text.rstrip("\n").split("\n"))

    def test_handling_in_one_branch_only_rejected(self):
        m = self.indent(self.M)
        cases = [
            # if False / if without else / elif only
            self.H + 'r = f()\nif False:\n' + m + 'print(1)\n',
            self.H + 'r = f()\nif True:\n    print(1)\nelif True:\n'
            + m,
            # while False / for (may run zero times)
            self.H + 'r = f()\nwhile False:\n' + m + 'print(1)\n',
            self.H + 'r = f()\nn = 2\nfor i in range(n):\n' + m,
            # one match case handles, the other does not
            self.H + 'r = f()\ns = 1\nmatch s:\n    case 1:\n'
            + self.indent(self.M, "        ")
            + '    case _:\n        print(0)\n',
            # early return / exit / break / continue ignore it
            self.H + 'def g() -> int:\n    r = f()\n'
            '    if True:\n        return 0\n'
            + self.indent(self.M)
            + '    return 1\nprint(g())\n',
            self.H + 'r = f()\nexit(0)\n',
            self.H + 'for i in range(2):\n    r = f()\n'
            '    if i == 0:\n        break\n'
            + self.indent(self.M),
            self.H + 'for i in range(2):\n    r = f()\n'
            '    continue\n',
            # overwritten after a mere read/copy (sub-read)
            self.H + 'r = f()\ns = r.copy()\n'
            'match s:\n    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print(e)\n'
            'r = f()\n' + self.M,
            # handled only in a conditional-expression branch or
            # after a short-circuit
            self.H + 'def h(r: result[int]) -> int:\n'
            '    match r:\n        case ok(v):\n'
            '            return v\n        case err(e):\n'
            '            return 0\n'
            'r = f()\nc = True\nx = h(r) if c else 0\nprint(x)\n',
            self.H + 'def h(r: result[int]) -> bool:\n'
            '    match r:\n        case ok(v):\n'
            '            return True\n        case err(e):\n'
            '            return False\n'
            'r = f()\nif False and h(r):\n    print(1)\n',
            # assigned every iteration, handled only after the loop:
            # intermediate results are overwritten unhandled
            self.H + 'r = ok(0)\n' + self.M
            + 'for i in range(3):\n    r = f()\n' + self.M,
            # dead handling after return does not discharge
            self.H + 'def g() -> int:\n    r = f()\n'
            '    return 0\n'
            + self.indent(self.M)
            + '    return 1\nprint(g())\n',
            # case _ / ok+wildcard swallow the error
            self.H + 'r = f()\nmatch r:\n    case _:\n'
            '        print(1)\n',
            self.H + 'r = f()\nmatch r:\n    case ok(v):\n'
            '        print(v)\n    case _:\n        print(1)\n',
            # nested result binding left unhandled in the ok case
            'def f() -> result[result[int]]:\n'
            '    return ok(ok(1))\n'
            'match f():\n    case ok(v):\n        print(1)\n'
            '    case err(e):\n        print(e)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError):
                    onyx.Compiler(src).generate()

    def test_handling_on_every_path_accepted(self):
        m = self.indent(self.M)
        cases = [
            # handled before branching
            self.H + 'r = f()\n' + self.M
            + 'if True:\n    print(1)\n',
            # handled in every branch (if/else, elif/else)
            self.H + 'r = f()\nif True:\n' + m + 'else:\n' + m,
            self.H + 'r = f()\nx = 1\nif x == 1:\n' + m
            + 'elif x == 2:\n' + m + 'else:\n' + m,
            # handled in every match case
            self.H + 'r = f()\ns = 1\nmatch s:\n    case 1:\n'
            + self.indent(self.M, "        ")
            + '    case _:\n'
            + self.indent(self.M, "        "),
            # assigned and handled inside the loop, every iteration
            self.H + 'for i in range(3):\n    r = f()\n' + m,
            # break path handled after the loop
            self.H + 'r = f()\nfor i in range(2):\n'
            '    if i == 0:\n        break\n' + self.M,
            # nested result binding handled in the ok case
            'def f() -> result[result[int]]:\n'
            '    return ok(ok(1))\n'
            'match f():\n    case ok(v):\n'
            '        match v:\n'
            '            case ok(x):\n                print(x)\n'
            '            case err(e):\n                print(e)\n'
            '    case err(e):\n        print(e)\n',
            # constant paths that provably run the handling
            self.H + 'r = f()\nif True:\n' + m,
            self.H + 'r = f()\nwhile True:\n' + m
            + '    break\n',
            self.H + 'r = f()\nfor i in range(3):\n' + m,
            # conditional assignment, then handled
            self.H + 'r = f() if True else f()\n' + self.M,
            # dict lookup assigned, then handled
            'd = {"a": 1}\nr = d["a"]\n' + self.M,
        ]
        for src in cases:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()  # must not raise

    def test_handling_in_all_branches_runs(self):
        proc, _ = run_source(
            self.H + 'r = f()\nif False:\n'
            + self.indent(self.M) + 'else:\n'
            + self.indent(self.M))
        self.assertEqual(proc.stdout, "1\n", proc.stderr)


class TestResultParameter(RejectMixin, unittest.TestCase):
    """A result parameter is the callee's responsibility."""

    def test_ignoring_callee_rejected(self):
        cases = [
            # unused parameter, never called
            'def ignore(r: result[int]) -> None:\n    print(1)\n'
            'print(1)\n',
            # passed a result, callee ignores it
            'def f() -> result[int]:\n    return ok(1)\n'
            'def ignore(r: result[int]) -> None:\n    print(1)\n'
            'r = f()\nignore(r)\n',
            # handled in one branch only
            'def h(r: result[int], c: bool) -> None:\n'
            '    if c:\n        match r:\n'
            '            case ok(v):\n                print(v)\n'
            '            case err(e):\n                print(e)\n'
            'print(1)\n',
            # merely copied, then dropped
            'def h(r: result[int]) -> None:\n'
            '    s = r.copy()\n    print(1)\nprint(1)\n',
            # pass-only cycles: nobody ever matches
            'def g(r: result[int]) -> None:\n    g(r)\nprint(1)\n',
            'def g(r: result[int]) -> None:\n    h(r)\n'
            'def h(r: result[int]) -> None:\n    g(r)\nprint(1)\n',
            # genuine handling only in dead code does not break
            # a pass-only cycle
            'def g(r: result[int]) -> None:\n'
            '    if False:\n        match r:\n'
            '            case ok(v):\n                print(v)\n'
            '            case err(e):\n                print(e)\n'
            '    else:\n        h(r)\n'
            'def h(r: result[int]) -> None:\n    g(r)\nprint(1)\n',
            # main returning a result: nobody handles it
            'def main() -> result[int]:\n    return err("boom")\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError):
                    onyx.Compiler(src).generate()

    def test_handling_callee_accepted(self):
        cases = [
            # match it
            'def h(r: result[int]) -> None:\n'
            '    match r:\n        case ok(v):\n'
            '            print(v)\n        case err(e):\n'
            '            print(e)\nprint(1)\n',
            # return it (transfer to caller, no .copy() needed)
            'def ident(r: result[int]) -> result[int]:\n'
            '    return r\nprint(1)\n',
            # pass it to a handler
            'def h(r: result[int]) -> None:\n'
            '    match r:\n        case ok(v):\n'
            '            print(v)\n        case err(e):\n'
            '            print(e)\n'
            'def g(r: result[int]) -> None:\n    h(r)\nprint(1)\n',
            # recursive handler with a genuine base case
            'def g(r: result[int], n: int) -> None:\n'
            '    if n == 0:\n        match r:\n'
            '            case ok(v):\n                print(v)\n'
            '            case err(e):\n                print(e)\n'
            '    else:\n        g(r, n - 1)\nprint(1)\n',
            # handled in every branch
            'def h(r: result[int], c: bool) -> int:\n'
            '    if c:\n        match r:\n'
            '            case ok(v):\n                return v\n'
            '            case err(e):\n                return 0\n'
            '    else:\n        return 0\nprint(1)\n',
        ]
        # The last case returns 0 on the else path without
        # handling r: it must be rejected, so check it separately.
        for src in cases[:-1]:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()
        with self.assertRaises(onyx.OnyxError):
            onyx.Compiler(cases[-1]).generate()

    def test_pass_to_handler_runs(self):
        proc, _ = run_source(
            'def f() -> result[int]:\n    return err("boom")\n'
            'def h(r: result[int]) -> None:\n'
            '    match r:\n        case ok(v):\n'
            '            print(v)\n        case err(e):\n'
            '            print("handled", e)\n'
            'r = f()\nh(r)\n')
        self.assertEqual(proc.stdout, "handled boom\n", proc.stderr)


class TestResultContainers(RejectMixin, unittest.TestCase):
    """No result inside a container in this stage (explicit
    rejection with the alternative, never a dropped obligation).
    """

    H = 'def f() -> result[int]:\n    return ok(1)\n'

    def test_result_in_container_rejected(self):
        cases = [
            self.H + 'r = f()\nxs = [r]\nprint(len(xs))\n',
            self.H + 'xs = [f()]\nprint(len(xs))\n',
            self.H + 'r = f()\nxs = [r.copy()]\nprint(len(xs))\n',
            'xs: list[result[int]] = []\nprint(len(xs))\n',
            'def g(xs: list[list[result[int]]]) -> int:\n'
            '    return len(xs)\nprint(1)\n',
            'def g() -> list[result[int]]:\n'
            '    return [ok(1)]\nprint(1)\n',
            self.H + 'r = f()\nd = {"a": r}\nprint(len(d))\n',
            self.H + 'd = {"a": f()}\nprint(len(d))\n',
            'd: dict[str, result[int]] = {}\nprint(len(d))\n',
            'struct Box:\n    r: result[int]\nprint(1)\n',
            'struct Box:\n    rs: list[result[int]]\nprint(1)\n',
            # append / insert / index / dict-key / field stores
            self.H + 'xs = [1]\nxs.append(f())\nprint(len(xs))\n',
            self.H + 'xs = [1]\nxs.insert(0, f())\n'
            'print(len(xs))\n',
            self.H + 'xs = [1]\nxs[0] = f()\nprint(xs[0])\n',
            self.H + 'd = {"a": 1}\nd["b"] = f()\nprint(len(d))\n',
            'struct Box:\n    n: int\n'
            + self.H + 'b = Box(n=f())\nprint(b.n)\n',
            'struct Box:\n    n: int\n'
            + self.H + 'b = Box(n=1)\nb.n = f()\nprint(b.n)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("match", str(ctx.exception))

    def test_match_first_then_store_runs(self):
        proc, _ = run_source(
            self.H + 'xs: list[int] = []\nmatch f():\n'
            '    case ok(v):\n        xs.append(v)\n'
            '    case err(e):\n        print(e)\n'
            'print(xs[0])\n')
        self.assertEqual(proc.stdout, "1\n", proc.stderr)


class TestMatchExhaustiveness(RejectMixin, unittest.TestCase):
    SRC = ('enum Status:\n    todo\n    doing\n    done\n')

    def test_unqualified_and_dead_cases_rejected(self):
        cases = [
            # case todo: binds every variant, disguised as a case
            (self.SRC + 's = Status.done\nmatch s:\n'
             '    case todo:\n        print("todo")\n',
             "Status.todo"),
            (self.SRC + 's = Status.done\nmatch s:\n'
             '    case x:\n        print(x)\n',
             "would catch every variant"),
            # dead case after case _
            (self.SRC + 's = Status.done\nmatch s:\n'
             '    case _:\n        print(1)\n'
             '    case Status.todo:\n        print(2)\n',
             "dead case"),
            # dead wildcard after every variant
            (self.SRC + 's = Status.done\nmatch s:\n'
             '    case Status.todo:\n        print(1)\n'
             '    case Status.doing:\n        print(2)\n'
             '    case Status.done:\n        print(3)\n'
             '    case _:\n        print(4)\n',
             "dead case"),
            # dead case after a scalar binding / wildcard
            ('x = 3\nmatch x:\n    case y:\n        print(y)\n'
             '    case 3:\n        print(3)\n',
             "dead case"),
            ('x = 3\nmatch x:\n    case _:\n        print(1)\n'
             '    case 3:\n        print(3)\n',
             "dead case"),
            # wildcard inside an or-pattern
            (self.SRC + 's = Status.done\nmatch s:\n'
             '    case Status.todo | _:\n        print(1)\n',
             "or-pattern"),
            # dead wildcard after True/False
            ('x = True\nmatch x:\n    case True:\n        print(1)\n'
             '    case False:\n        print(0)\n'
             '    case _:\n        print(2)\n',
             "dead case"),
        ]
        for src, needle in cases:
            with self.subTest(src=src):
                self.assert_rejected(src, needle)

    def test_explicit_cases_accepted(self):
        cases = [
            self.SRC + 's = Status.done\nmatch s:\n'
            '    case Status.todo:\n        print(1)\n'
            '    case _:\n        print(2)\n',
            self.SRC + 's = Status.done\nmatch s:\n'
            '    case Status.todo | Status.doing:\n'
            '        print(1)\n    case Status.done:\n'
            '        print(2)\n',
            'x = 3\nmatch x:\n    case 1:\n        print(1)\n'
            '    case y:\n        print(y)\n',
            'x = "a"\nmatch x:\n    case "a":\n        print(1)\n'
            '    case _:\n        print(2)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                onyx.Compiler(src).generate()


class TestStdlibContracts(unittest.TestCase):
    """Permanent audit: 22/22 stdlib functions carry a contract
    and an embedded test that calls them."""

    def test_every_stdlib_function_has_contract_and_test(self):
        import re
        total = 0
        for module in ("nums", "text", "lists"):
            path = os.path.join(ROOT, "stdlib", module + ".onx")
            with open(path, encoding="utf-8") as f:
                source = f.read()
            test_text = source[source.index("\ntest "):]
            defs = list(re.finditer(r"^def (\w+)\(", source,
                                    re.MULTILINE))
            self.assertTrue(defs, module)
            for i, match in enumerate(defs):
                name = match.group(1)
                end = (defs[i + 1].start() if i + 1 < len(defs)
                       else source.index("\ntest "))
                body = source[match.start():end]
                total += 1
                with self.subTest(module=module, function=name):
                    self.assertRegex(
                        body, r"(?m)^\s+(requires|ensures)\b",
                        f"{module}.{name} has no contract")
                    self.assertIn(
                        name + "(", test_text,
                        f"{module}.{name} is not called by any "
                        f"embedded test")
        self.assertEqual(total, 22)

    def test_result_contracts_are_real(self):
        # The four functions that had no contract (plus percent)
        # now state when they are ok, in ensures.  Percent is the
        # one exception to the exact iff shape: its old ensures
        # is_ok(result) == (total > 0) was unsatisfiable in int
        # (percent(i64::MAX, 1) has no int answer) and its body
        # overflowed forming part * 100 even when the percent
        # itself was small (percent(i64::MAX, i64::MAX) == 100).
        # It now states the err side and the guaranteed-ok range,
        # and returns err for a percent too large for int.
        expected = {
            "lists.onx": [
                "ensures is_ok(result) == (len(values) > 0)",
                "ensures is_ok(result) == (needle in values)",
            ],
            "text.onx": [
                "ensures is_ok(result) == (len(needle) > 0)",
            ],
            "nums.onx": [
                "ensures total > 0 or is_err(result)",
                "ensures total <= 0 or part // total "
                ">= 92233720368547758 or is_ok(result)",
            ],
        }
        for filename, needles in expected.items():
            with open(os.path.join(ROOT, "stdlib", filename),
                      encoding="utf-8") as f:
                source = f.read()
            for needle in needles:
                self.assertIn(needle, source)

    def test_result_predicates_are_contract_only(self):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler(
                'def f() -> result[int]:\n    return ok(1)\n'
                'r = f()\nprint(is_ok(r))\n').generate()
        self.assertIn("only for contracts", str(ctx.exception))
        # In a contract they are accepted (runtime-checked).
        onyx.Compiler(
            'def f(xs: list[int]) -> result[int]:\n'
            '    ensures is_ok(result) == (len(xs) > 0)\n'
            '    ensures ok_or(result, -1) >= -1\n'
            '    if len(xs) == 0:\n'
            '        return err("empty")\n'
            '    return ok(xs[0])\nprint(1)\n').generate()


    def test_no_tautology_contracts_in_stdlib(self):
        # Adversarial review regression: sum_ints carried
        # "ensures len(values) >= 0" and join_ints carried
        # "ensures len(result) >= 0" -- contracts no wrong
        # implementation could ever violate.  The strengthened
        # contracts pin empty/one-element cases exactly where
        # the contract language has no fold, and state the exact
        # result where it can (sign, min3/max3 membership,
        # abs_diff domain, pad width, index_of element).
        needles = {
            "lists.onx": [
                "ensures len(values) != 0 or result == 0",
                "ensures len(values) != 1 or result == values[0]",
                "ensures is_err(result) or "
                "values[ok_or(result, 0)] == needle",
                "ensures len(values) == 0 or "
                "result[0] == values[len(values) - 1]",
            ],
            "nums.onx": [
                "ensures result == (1 if value > 0 else "
                "(-1 if value < 0 else 0))",
                "requires a < 0 or b >= a - 9223372036854775807",
                "ensures result == a or result == b or result == c",
                "ensures result == 0 or "
                "(a % result == 0 and b % result == 0)",
            ],
            "text.onx": [
                "ensures len(result) == max(len(s), width)",
                "ensures len(values) != 0 or result == \"\"",
                "ensures len(values) != 1 or "
                "result == str(values[0])",
            ],
        }
        for filename, wanted in needles.items():
            with open(os.path.join(ROOT, "stdlib", filename),
                      encoding="utf-8") as f:
                source = f.read()
            self.assertNotIn("ensures len(values) >= 0", source)
            self.assertNotIn("ensures len(result) >= 0", source)
            for needle in wanted:
                self.assertIn(needle, source, filename)

    def test_stdlib_extremes_run(self):
        # The embedded stdlib tests run mandatorily on import;
        # this also exercises the fixed extremes end to end.
        proc, _ = run_source(
            "import nums\nimport text\nimport lists\n"
            "match nums.percent(9223372036854775807, "
            "9223372036854775807):\n"
            "    case ok(v):\n        print(v)\n"
            "    case err(e):\n        print(e)\n"
            "match nums.percent(9223372036854775807, 1):\n"
            "    case ok(v):\n        print(v)\n"
            "    case err(e):\n        print(\"too large\")\n"
            "print(nums.abs_diff(-1, -9223372036854775808))\n"
            "print(text.lines(\"a\\r\\nb\")[0], "
            "text.lines(\"a\\r\\nb\")[1])\n"
            "match text.count_occurrences(\"aaa\", \"aa\"):\n"
            "    case ok(v):\n        print(v)\n"
            "    case err(e):\n        print(e)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout,
                         "100\ntoo large\n9223372036854775807\n"
                         "a b\n1\n")

    def test_every_example_function_has_contract_or_exemption(self):
        # Every function in examples/ carries a contract, except
        # the named exemptions: None-returning entry/print
        # functions (no result to state, no caller precondition;
        # sort_for_display is also mut, where ensures is refused),
        # the interactive command and ask (input-driven),
        # load_tasks (its result depends on the file system), and
        # add_task (its validation failures are err values, so a
        # requires would turn a handled error into a contract
        # failure).  A new example function must join one side
        # or the other explicitly.
        import re
        exempt = {
            ("examples/study_tasks/main.onx", "print_help"),
            ("examples/study_tasks/main.onx", "ask"),
            ("examples/study_tasks/main.onx", "command_interactive"),
            ("examples/study_tasks/main.onx", "main"),
            ("examples/study_tasks/report.onx", "print_stats"),
            ("examples/study_tasks/store.onx", "add_task"),
            ("examples/study_tasks/store.onx", "sort_for_display"),
            ("examples/study_tasks/store.onx", "load_tasks"),
        }
        checked = 0
        for base, _dirs, files in os.walk(
                os.path.join(ROOT, "examples")):
            for filename in sorted(files):
                if not filename.endswith(".onx"):
                    continue
                path = os.path.join(base, filename)
                rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
                with open(path, encoding="utf-8") as f:
                    source = f.read()
                code = source.split("\ntest ")[0]
                defs = list(re.finditer(r"^def (\w+)\(", code,
                                        re.MULTILINE))
                for i, match in enumerate(defs):
                    name = match.group(1)
                    end = (defs[i + 1].start()
                           if i + 1 < len(defs) else len(code))
                    body = code[match.start():end]
                    checked += 1
                    if (rel, name) in exempt:
                        continue
                    with self.subTest(file=rel, function=name):
                        self.assertRegex(
                            body, r"(?m)^\s+(requires|ensures)\b",
                            f"{rel} {name} has no contract and is "
                            f"not a named exemption")
        self.assertGreaterEqual(checked, 40)


class TestMilestone3Minors(RejectMixin, unittest.TestCase):
    UI = ('ui App:\n    window title="x"\n    state count = 0\n'
          '    column:\n        text "hi"\n'
          '        button "Go" on_click=go\n'
          '    action go:\n        count = 1\n')

    def test_ui_dict_result_signature_rejected_even_unused(self):
        for src in (
                'def h(r: result[int]) -> int:\n    return 1\n',
                'def h(d: dict[str, int]) -> int:\n    return 1\n',
                'def h() -> result[int]:\n    return ok(1)\n',
                'def h() -> dict[str, int]:\n'
                '    return {"a": 1}\n'):
            with self.subTest(src=src):
                self.assert_rejected(src + self.UI,
                                     "not supported in a file "
                                     "with a ui block")

    def test_ambiguous_helper_module_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for filename, value in (("helper.onx", 1),
                                    ("helper.onyx", 2)):
                with open(os.path.join(tmp, filename), "wb") as f:
                    f.write(f"def f() -> int:\n    return {value}\n"
                            .encode("utf-8"))
            self.assert_rejected(
                "import helper\nprint(helper.f())\n",
                "ambiguous import", base_dir=tmp)
            # One spelling alone still imports fine.
            os.remove(os.path.join(tmp, "helper.onyx"))
            onyx.Compiler("import helper\nprint(helper.f())\n",
                          base_dir=tmp).generate()

    def test_milestone3_errors_carry_bilingual_fix(self):
        cases = [
            'def f() -> result[int]:\n    return ok(1)\n'
            'r = f()\nprint(1)\n',
            'enum Status:\n    todo\n    done\n'
            's = Status.done\nmatch s:\n    case todo:\n'
            '        print(1)\n',
            'd = {"a": 1, "a": 2}\nprint(len(d))\n',
            'import nope_module\nprint(1)\n',
            'struct Box:\n    r: result[int]\nprint(1)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("fix:", str(ctx.exception))
                self.assertIn("إصلاح:", str(ctx.exception))

    def test_struct_return_transfer(self):
        # Returning a struct/result variable transfers it (no
        # .copy() needed); assigning one still needs .copy().
        proc, _ = run_source(
            'struct Task:\n    title: str\n    done: bool\n'
            'def finish(t: Task) -> Task:\n'
            '    u = t.copy()\n    u.done = True\n    return u\n'
            't = Task(title="x", done=False)\n'
            'print(finish(t).done, t.done)\n')
        self.assertEqual(proc.stdout, "True False\n", proc.stderr)
        self.assert_rejected(
            'struct Task:\n    title: str\n'
            't = Task(title="x")\nu = t\nprint(u.title)\n',
            ".copy() for an explicit copy")
        # Returning a list/dict variable would alias in Python, so
        # it still needs an explicit .copy() (differential gate).
        self.assert_rejected(
            'def f(xs: list[int]) -> list[int]:\n'
            '    return xs\nprint(1)\n',
            ".copy() for an explicit copy")
        self.assert_rejected(
            'def f(d: dict[str, int]) -> dict[str, int]:\n'
            '    return d\nprint(1)\n',
            ".copy() for an explicit copy")


class TestReview2Fixes(RejectMixin, unittest.TestCase):
    """Second independent review of milestone 3: shadowing an
    imported name, dead bool binding cases, args() panicking on
    non-UTF-8, Python whitespace in split(), deep struct chains
    crashing the compiler, struct field evaluation order, and
    the exit-code range / ok-err fixes."""

    HELPER = (
        'struct Item:\n    qty: int\n'
        'enum Kind:\n    food\n    tool\n'
        'def qty() -> int:\n    return 99\n')

    def test_shadowing_imported_name_rejected(self):
        cases = [
            # from-imported function shadowed by a parameter:
            # qty() used to call the imported function silently
            'from helper import qty\n'
            'def f(qty: int) -> int:\n    return qty()\n'
            'print(f(1))\n',
            'from helper import qty\n'
            'def f(qty: int) -> int:\n    return qty\n'
            'print(f(1))\n',
            # from-imported struct / enum shadowed by a parameter
            'from helper import Item\n'
            'def f(Item: int) -> int:\n'
            '    x = Item(qty=1)\n    return x.qty\nprint(f(1))\n',
            'from helper import Kind\n'
            'def f(Kind: int) -> int:\n    return Kind\n'
            'print(f(1))\n',
            # module name shadowed by a parameter, including
            # when the parameter type names the module
            'import helper\n'
            'def f(helper: helper.Item) -> int:\n'
            '    return helper.qty()\nprint(1)\n',
            'import helper\n'
            'def f(helper: int) -> int:\n'
            '    return helper.qty()\nprint(f(1))\n',
            # aliases are the imported names too
            'from helper import qty as amount\n'
            'def f(amount: int) -> int:\n    return amount()\n'
            'print(f(1))\n',
            'import helper as h\n'
            'def f(h: int) -> int:\n    return h.qty()\n'
            'print(f(1))\n',
            # mut parameter
            'from helper import qty\n'
            'def f(mut qty: list[int]) -> int:\n'
            '    return qty()\nprint(1)\n',
            # locals of every binding form
            'from helper import qty\n'
            'def f() -> int:\n    qty = 5\n    return qty()\n'
            'print(f())\n',
            'import helper\n'
            'def f() -> int:\n    helper = 5\n'
            '    return helper.qty()\nprint(f())\n',
            'from helper import qty\n'
            'qty: int = 5\nprint(qty)\n',
            'from helper import qty\n'
            'for qty in [1, 2]:\n    print(qty)\n',
            'from helper import qty\n'
            'x = 3\nmatch x:\n    case qty:\n'
            '        print(qty)\n',
            'from helper import qty\n'
            'def f() -> result[int]:\n    return ok(1)\n'
            'match f():\n    case ok(qty):\n'
            '        print(qty)\n    case err(e):\n'
            '        print(e)\n',
            'from helper import qty\nqty = 5\nprint(qty)\n',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "helper.onx"), "wb") as f:
                f.write(self.HELPER.encode("utf-8"))
            for src in cases:
                with self.subTest(src=src):
                    with self.assertRaises(onyx.OnyxError) as ctx:
                        onyx.Compiler(src, base_dir=tmp).generate()
                    self.assertIn("shadows", str(ctx.exception))
                    self.assertIn("fix:", str(ctx.exception))
                    self.assertIn("إصلاح:", str(ctx.exception))
            # Not shadowing: a parameter whose name is only a
            # field, a name from a module this file did not
            # import, and ordinary qualified use all still work.
            onyx.Compiler(
                'import helper\n'
                'def f(qty: int, text: int) -> int:\n'
                '    item = helper.Item(qty=qty)\n'
                '    return item.qty + text + helper.qty()\n'
                'print(f(1, 2))\n', base_dir=tmp).generate()

    def test_shadowing_inside_imported_module_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = {
                # parameter shadows the module's own function
                "own.onx":
                    'def qty() -> int:\n    return 99\n'
                    'def f(qty: int) -> int:\n'
                    '    return qty()\n',
                # parameter shadows a module it imports
                "base.onx":
                    'def qty() -> int:\n    return 99\n',
                "mid.onx":
                    'import base\n'
                    'def f(base: int) -> int:\n'
                    '    return base.qty()\n',
            }
            for name, content in files.items():
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(content.encode("utf-8"))
            self.assert_rejected("import own\nprint(1)\n",
                                 "shadows", base_dir=tmp)
            self.assert_rejected("import mid\nprint(1)\n",
                                 "shadows", base_dir=tmp)

    def test_dead_bool_binding_case_rejected(self):
        cases = [
            'x = True\nmatch x:\n    case True:\n'
            '        print(1)\n    case False:\n'
            '        print(0)\n    case y:\n        print(2)\n',
            'x = True\nmatch x:\n    case True | False:\n'
            '        print(1)\n    case y:\n        print(2)\n',
            'x = False\nmatch x:\n    case False | True:\n'
            '        print(1)\n    case y:\n        print(2)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                self.assert_rejected(src, "dead case y")
        # A binding after only one bool value is still alive.
        proc, _ = run_source(
            'x = False\nmatch x:\n    case True:\n'
            '        print(1)\n    case y:\n'
            '        print(y)\n')
        self.assertEqual(proc.stdout, "False\n", proc.stderr)

    def test_args_is_a_handled_result(self):
        self.assert_rejected("args()\nprint(1)\n", "is discarded")
        self.assert_rejected("a = args()\nprint(1)\n",
                             "never handled")
        self.assert_rejected("print(args())\n",
                             "print cannot print a "
                             "result[list[str]]")

    @unittest.skipIf(sys.platform == "win32",
                     "argv is wide-char on Windows; a non-UTF-8 "
                     "byte argument cannot be passed there")
    def test_args_non_utf8_is_error_value_not_panic(self):
        proc, tmp = run_source(
            'match args():\n'
            '    case ok(argv):\n'
            '        print(len(argv), argv[0])\n'
            '    case err(e):\n'
            '        print(f"handled: {e}")\n',
            args=["مرحبا"])
        self.assertEqual(proc.stdout, "1 مرحبا\n", proc.stderr)
        exe = os.path.join(tmp, "program")
        for argv, needle in (
                ([b"\xff"], "argument 1 is not valid UTF-8"),
                ([b"ok", b"\xff"],
                 "argument 2 is not valid UTF-8")):
            bad = subprocess.run([exe] + argv, capture_output=True)
            self.assertEqual(bad.returncode, 0, bad.stderr)
            self.assertIn(needle, bad.stdout.decode("utf-8"))
            self.assertNotIn(b"panic", bad.stderr)

    def test_split_strip_parse_python_whitespace(self):
        # Every CPython whitespace separator, including the
        # U+001C-U+001F set Rust split_whitespace misses and
        # U+000B/U+000C/U+0085.
        proc, _ = run_source(
            'for sep in ["\\x1c", "\\x1d", "\\x1e", "\\x1f", '
            '"\\x85", "\\x0b", "\\x0c", "\\xa0", "\\u1680", '
            '"\\u2003", "\\u2028", "\\u2029", "\\u202f", '
            '"\\u205f", "\\u3000", "\\t", "\\n", "\\r", " "]:\n'
            '    parts = ("a" + sep + "b").split()\n'
            '    print(len(parts), parts[0], parts[1])\n'
            'print(len(" \\x1c\\x85 a \\x0b\\x0c b \\x1f ".split()))\n'
            'print(len("".split()), len(" \\x1c\\x85 ".split()))\n'
            'print(len("\\x1c\\x85\\x0b x \\x0c\\x1f".strip()))\n'
            'print(int("\\x85 12 \\x0b"))\n'
            'print(float("\\x0c1.5\\xa0"))\n'
            'match parse_int("\\x1c12"):\n'
            '    case ok(v):\n        print(v)\n'
            '    case err(e):\n        print("parse rejected")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout,
                         "2 a b\n" * 19
                         + "2\n0 0\n1\n12\n1.5\nparse rejected\n")

    def test_parse_int_ascii_fast_path_and_fallback(self):
        # The ASCII fast path (optional sign + ASCII digits
        # after trim, parsed in place) must be indistinguishable
        # from the full Python-semantics path: underscores and
        # Unicode digits still work through the fallback, and
        # every malformed or overflowing shape still errors.
        proc, _ = run_source(
            'def show(s: str) -> None:\n'
            '    match parse_int(s):\n'
            '        case ok(v):\n'
            '            print(v)\n'
            '        case err(e):\n'
            '            print("err")\n'
            'def main() -> None:\n'
            '    for s in ["42", "+42", "-42", "007", "-0", "0",\n'
            '              " 42 ", "\\t-13\\n", "\\xa042\\u2003",\n'
            '              "9223372036854775807",\n'
            '              "-9223372036854775808",\n'
            '              "00000000000000000000042",\n'
            '              "1_000", "1_0_0", "٤٢", "４２", "4٢",\n'
            '              "1__000", "_100", "100_", "+_100",\n'
            '              "9223372036854775808",\n'
            '              "-9223372036854775809",\n'
            '              "0009223372036854775808",\n'
            '              "99999999999999999999999999",\n'
            '              "+", "-", "", "   ", "4 2", "42a",\n'
            '              "++42", "+-42", "−42", "\\x1c42"]:\n'
            '        show(s)\n'
            '    print(int("  +007 "))\n'
            '    print(int("1_000"))\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "".join(
            line + "\n" for line in [
                "42", "42", "-42", "7", "0", "0",
                "42", "-13", "42",
                "9223372036854775807",
                "-9223372036854775808",
                "42",
                "1000", "100", "42", "42", "42",
                "err", "err", "err", "err",
                "err", "err", "err", "err",
                "err", "err", "err", "err",
                "err", "err", "err", "err", "err", "err",
                "7", "1000"]))
        # Overflow through int(...) keeps the loud line error.
        proc, _ = run_source('print(int("9223372036854775808"))\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(
            "invalid integer literal in int(...) conversion (line 1)",
            proc.stderr)

    def test_parse_float_ascii_fast_path_and_fallback(self):
        # Same contract for float: plain decimal shapes take
        # the fast path; inf/nan words, underscores, and
        # Unicode digits keep the full path and its results.
        proc, _ = run_source(
            'def show(s: str) -> None:\n'
            '    match parse_float(s):\n'
            '        case ok(v):\n'
            '            print(v)\n'
            '        case err(e):\n'
            '            print("err")\n'
            'def main() -> None:\n'
            '    for s in ["1.5", "+1.5", "-1.5", "42", "007.50",\n'
            '              ".5", "5.", "5.e2", "-.5", "+.5e-2",\n'
            '              "1e3", "1E-3", "1e+3", " 1.5 ", "0.1",\n'
            '              "1e999", "-1e999", "1e-999", "-0.0",\n'
            '              "1_000.5", "1e1_0", "١.٥",\n'
            '              "inf", "+inf", "-inf", "Infinity", "INF",\n'
            '              "nan", "-nan", "+nan",\n'
            '              "1__0.5", "_1.5", "1.5_", "1_.5", "1._5",\n'
            '              "1e_3", "1_e3", "", "+", ".", "e3",\n'
            '              "1e", "1e+", "1.2.3", "1,5"]:\n'
            '        show(s)\n'
            '    print(float(" .5e2 "))\n'
            '    print(float("1_000.5"))\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "".join(
            line + "\n" for line in [
                "1.5", "1.5", "-1.5", "42.0", "7.5",
                "0.5", "5.0", "500.0", "-0.5", "0.005",
                "1000.0", "0.001", "1000.0", "1.5", "0.1",
                "inf", "-inf", "0.0", "-0.0",
                "1000.5", "10000000000.0", "1.5",
                "inf", "inf", "-inf", "inf", "inf",
                "nan", "nan", "nan",
                "err", "err", "err", "err", "err",
                "err", "err", "err", "err", "err", "err",
                "err", "err", "err", "err",
                "50.0", "1000.5"]))

    def test_deep_struct_chain_and_cycle(self):
        n = 13000
        lines = []
        for i in range(n, 0, -1):
            if i == 1:
                lines.append("struct S1:\n    v: int\n")
            else:
                lines.append(f"struct S{i}:\n    x: S{i - 1}\n")
        lines.append("print(1)\n")
        # Valid chain in reverse definition order: no
        # RecursionError, generated Rust names every struct.
        rust = onyx.Compiler("".join(lines)).generate()
        self.assertIn(f"struct S{n} ", rust)
        # The same chain closed into a cycle is an ONYX error
        # at a line, with a fix -- not a traceback.
        lines[lines.index("struct S1:\n    v: int\n")] = \
            f"struct S1:\n    x: S{n}\n"
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.Compiler("".join(lines)).generate()
        self.assertIn("contains itself directly",
                      str(ctx.exception))
        self.assertIn("fix:", str(ctx.exception))

    def test_deep_result_pass_chain(self):
        n = 13000
        lines = []
        for i in range(n - 1):
            lines.append(
                f"def f{i}(r: result[int]) -> None:\n"
                f"    f{i + 1}(r)\n")
        lines.append(
            f"def f{n - 1}(r: result[int]) -> None:\n"
            "    match r:\n        case ok(v):\n"
            "            print(v)\n        case err(e):\n"
            "            print(e)\nprint(1)\n")
        onyx.Compiler("".join(lines)).generate()

    def test_import_chain_cap_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            count = 505
            for i in range(count):
                if i + 1 < count:
                    content = f"import m{i + 1}\n"
                else:
                    content = ""
                content += "def f() -> int:\n    return 1\n"
                with open(os.path.join(tmp, f"m{i}.onx"),
                          "wb") as fh:
                    fh.write(content.encode("utf-8"))
            self.assert_rejected("import m0\nprint(m0.f())\n",
                                 "import chain is too deep",
                                 base_dir=tmp)

    def test_struct_field_evaluation_order_is_written_order(self):
        proc, _ = run_source(
            'struct P:\n    a: int\n    b: int\n    c: int\n'
            'struct Inner:\n    x: int\n    y: int\n'
            'struct Outer:\n    inner: Inner\n    z: int\n'
            'def trace(v: int) -> int:\n'
            '    print(v)\n    return v\n'
            'p = P(c=trace(3), a=trace(1), b=trace(2))\n'
            'print(p.a, p.b, p.c)\n'
            'q = P(trace(4), trace(5), trace(6))\n'
            'print(q.a, q.b, q.c)\n'
            'o = Outer(z=trace(9), '
            'inner=Inner(y=trace(8), x=trace(7)))\n'
            'print(o.inner.x, o.inner.y, o.z)\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout,
            "3\n1\n2\n1 2 3\n4\n5\n6\n4 5 6\n"
            "9\n8\n7\n7 8 9\n")

    def test_exit_code_range(self):
        for src in ("exit(256)\n", "exit(-1)\n",
                    "exit(4294967296)\n", "exit(200 + 100)\n"):
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("0..=255", str(ctx.exception))
                self.assertIn("fix:", str(ctx.exception))
                self.assertIn("إصلاح:", str(ctx.exception))
        proc, _ = run_source("print(1)\nexit(255)\nprint(2)\n")
        self.assertEqual(proc.returncode, 255)
        self.assertEqual(proc.stdout, "1\n")
        proc, _ = run_source(
            "code = 256\nprint(1)\nexit(code)\nprint(2)\n")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "1\n")
        self.assertIn("outside the declared range 0..=255",
                      proc.stderr)
        self.assertIn("line 3", proc.stderr)

    def test_ok_err_errors_carry_bilingual_fix(self):
        cases = [
            'def f() -> result[int]:\n    return ok()\nprint(1)\n',
            'def f() -> result[int]:\n    return ok(1, 2)\n'
            'print(1)\n',
            'def f() -> result[int]:\n    return err()\nprint(1)\n',
            'def f() -> result[int]:\n    return err(1)\n'
            'print(1)\n',
            'r = err("boom")\nprint(1)\n',
        ]
        for src in cases:
            with self.subTest(src=src):
                with self.assertRaises(onyx.OnyxError) as ctx:
                    onyx.Compiler(src).generate()
                self.assertIn("fix:", str(ctx.exception))
                self.assertIn("إصلاح:", str(ctx.exception))


class TestReview3ExitInTests(RejectMixin, unittest.TestCase):
    """Review 3 break: exit(0) inside an embedded test killed the
    test runner with success, so a failing test after it never
    ran and the program still built.  Two layers now: exit() in
    test context (directly, or in a function only tests call) is
    a compile error, and the runner counts per-test completion
    markers with a per-run token, so any early end -- exit()
    through shared program code, crash, signal, hang -- fails
    the build explicitly.  Controls: exit() in the program
    itself, top-level exit(), and healthy tests still work."""

    def build(self, source, files=None, quiet=True):
        """Build in a fresh tmp dir; {tmp} in source/files is the
        dir.  Returns (build proc, tmp, exe path)."""
        tmp = tempfile.mkdtemp(prefix="onyx-m3-exit-")
        # Forward slashes: the path is embedded in ONYX string
        # literals, where Windows backslashes would be escapes;
        # Windows accepts "/" in paths.
        shown = tmp.replace("\\", "/")
        path = os.path.join(tmp, "main.onx")
        with open(path, "wb") as f:
            f.write(source.replace("{tmp}", shown).encode("utf-8"))
        for name, content in (files or {}).items():
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(content.replace("{tmp}", shown).encode("utf-8"))
        exe = os.path.join(tmp, "program.exe" if sys.platform == "win32"
                           else "program")
        cmd = [sys.executable, ONYX, "build", path, "-o", exe]
        if quiet:
            cmd.append("--quiet")
        proc = _Proc(subprocess.run(cmd, capture_output=True, cwd=tmp))
        return proc, tmp, exe

    def test_direct_exit_in_test_rejected(self):
        for code in ("0", "1"):
            with self.subTest(code=code):
                self.assert_rejected(
                    'test "killer":\n'
                    f'    exit({code})\n'
                    'test "must fail":\n'
                    '    assert 1 == 2\n'
                    'def main():\n'
                    '    print("m")\n',
                    "not allowed inside embedded test")

    def test_early_return_in_test_rejected(self):
        self.assert_rejected(
            'test "t":\n'
            '    return\n'
            '    assert 1 == 2\n'
            'def main():\n'
            '    print("m")\n',
            "return is not allowed inside embedded test")

    def test_exit_in_imported_module_test_rejected(self):
        tmp = tempfile.mkdtemp(prefix="onyx-m3-exit-")
        with open(os.path.join(tmp, "helper.onx"), "wb") as f:
            f.write(b'test "bad":\n    exit(0)\n')
        self.assert_rejected(
            'import helper\ndef main():\n    print("m")\n',
            "not allowed inside embedded test", base_dir=tmp)

    def test_test_only_function_exit_rejected(self):
        # Directly, transitively, in a contract, and imported.
        self.assert_rejected(
            'def quit_now():\n    exit(0)\n'
            'test "t":\n    quit_now()\n'
            'def main():\n    print("m")\n',
            'function "quit_now"')
        self.assert_rejected(
            'def inner():\n    exit(0)\n'
            'def outer():\n    inner()\n'
            'test "t":\n    outer()\n'
            'def main():\n    print("m")\n',
            'function "inner"')
        self.assert_rejected(
            'def f(x: int) -> int:\n'
            '    ensures exit(0) == 0\n'
            '    return x\n'
            'test "t":\n    assert f(1) == 1\n'
            'def main():\n    print("m")\n',
            'function "f"')
        tmp = tempfile.mkdtemp(prefix="onyx-m3-exit-")
        with open(os.path.join(tmp, "helper.onx"), "wb") as f:
            f.write(b'def helper_quit():\n    exit(0)\n')
        self.assert_rejected(
            'import helper\n'
            'test "t":\n    helper.helper_quit()\n'
            'def main():\n    print("m")\n',
            '"helper.helper_quit"', base_dir=tmp)

    def test_shared_exit_zero_in_test_fails_build(self):
        # quit_now is program code (main calls it too), so it
        # compiles; taking the exit inside a test must fail the
        # build by marker count.  Forged success lines printed by
        # the test itself do not count.
        proc, tmp, exe = self.build(
            'def quit_now(code: int):\n'
            '    exit(code)\n'
            'def main():\n'
            '    if False:\n'
            '        quit_now(0)\n'
            '    print("m")\n'
            'test "shared exit":\n'
            '    print("all 2 embedded test(s) passed")\n'
            '    print("__ONYX_TEST_DONE__ deadbeef 0")\n'
            '    quit_now(0)\n'
            'test "must fail":\n'
            '    assert 1 == 2\n')
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertIn("only 0 of 2", proc.stderr)
        self.assertFalse(os.path.exists(exe))
        # `onx test` fails the same way.
        proc = _Proc(subprocess.run(
            [sys.executable, ONYX, "test",
             os.path.join(tmp, "main.onx")],
            capture_output=True, cwd=tmp))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("embedded tests FAILED", proc.stderr)

    def test_shared_exit_one_in_test_fails_build(self):
        proc, _tmp, exe = self.build(
            'def quit_now(code: int):\n'
            '    exit(code)\n'
            'def main():\n'
            '    if False:\n'
            '        quit_now(1)\n'
            '    print("m")\n'
            'test "exits 1":\n'
            '    quit_now(1)\n'
            'test "never runs":\n'
            '    assert 1 == 1\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertFalse(os.path.exists(exe))

    def test_exit_in_program_itself_still_works(self):
        proc, _tmp = run_source(
            'def quit_now(code: int):\n'
            '    exit(code)\n'
            'test "fine":\n'
            '    assert 1 == 1\n'
            'def main():\n'
            '    print("before")\n'
            '    quit_now(3)\n'
            '    print("after")\n')
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertEqual(proc.stdout, "before\n")
        # Shared function whose exit branch the test does not
        # take: tests pass, main exits.
        proc, _tmp = run_source(
            'def maybe_quit(flag: bool):\n'
            '    if flag:\n'
            '        exit(0)\n'
            'test "does not quit":\n'
            '    maybe_quit(False)\n'
            '    assert 1 == 1\n'
            'def main():\n'
            '    maybe_quit(True)\n'
            '    print("never")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        # Dead function with exit(), called from nowhere: fine.
        onyx.Compiler(
            'def unused():\n    exit(0)\n'
            'test "fine":\n    assert 1 == 1\n'
            'def main():\n    print("m")\n').generate()

    def test_top_level_exit_does_not_skip_tests(self):
        # Top-level code never runs in the test runner: a failing
        # test still fails the build, and a passing build's
        # program exits at the top-level exit().
        proc, _tmp, exe = self.build(
            'test "must fail":\n'
            '    assert 1 == 2\n'
            'exit(0)\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertFalse(os.path.exists(exe))
        proc, _tmp = run_source(
            'test "fine":\n'
            '    assert 1 == 1\n'
            'print("start")\n'
            'exit(0)\n'
            'print("never")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "start\n")

    def test_healthy_tests_pass_and_marker_not_leaked(self):
        proc, _tmp, exe = self.build(
            'test "one":\n    assert 1 == 1\n'
            'test "two":\n    assert 2 == 2\n'
            'def main():\n    print("m")\n', quiet=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("all 2 embedded test(s) passed", proc.stdout)
        self.assertNotIn("__ONYX_TEST_DONE__", proc.stdout)
        self.assertTrue(os.path.exists(exe))

    def test_crashing_test_fails_build(self):
        proc, _tmp, exe = self.build(
            'def boom(n: int) -> int:\n'
            '    return boom(n + 1)\n'
            'def main():\n'
            '    if False:\n'
            '        print(boom(0))\n'
            '    print("m")\n'
            'test "crashes":\n'
            '    print(boom(0))\n'
            'test "never runs":\n'
            '    assert 1 == 2\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("embedded tests FAILED", proc.stderr)
        self.assertIn("only 0 of 2", proc.stderr)
        self.assertFalse(os.path.exists(exe))

    def test_hanging_test_times_out_explicitly(self):
        import contextlib
        import io
        source = ('test "hangs":\n'
                  '    x = 0\n'
                  '    while True:\n'
                  '        x = 0\n'
                  'def main():\n'
                  '    print("m")\n')
        compiler = onyx.Compiler(source)
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            passed = onyx.run_embedded_tests(compiler, source,
                                             timeout=2)
        self.assertFalse(passed)
        self.assertIn("timed out", stderr.getvalue())
        self.assertIn("only 0 of 1", stderr.getvalue())

    def test_input_in_test_gets_eof_not_a_hang(self):
        proc, _tmp, exe = self.build(
            'test "reads input":\n'
            '    match input():\n'
            '        case ok(s):\n'
            '            assert False\n'
            '        case err(e):\n'
            '            assert len(e) > 0\n'
            'def main():\n'
            '    print("m")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(exe))

    def test_test_rewriting_source_fails_build(self):
        proc, _tmp, exe = self.build(
            'test "rewrites source":\n'
            '    match write_file("{tmp}/main.onx", "print(1)\\n"):\n'
            '        case ok(v):\n'
            '            assert True\n'
            '        case err(e):\n'
            '            assert False\n'
            'def main():\n'
            '    print("m")\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("source changed", proc.stderr)
        self.assertFalse(os.path.exists(exe))

    def test_test_rewriting_imported_module_fails_build(self):
        proc, _tmp, exe = self.build(
            'import helper\n'
            'test "rewrites helper":\n'
            '    match write_file("{tmp}/helper.onx", '
            '"def value() -> int:\\n    return 2\\n"):\n'
            '        case ok(v):\n'
            '            assert True\n'
            '        case err(e):\n'
            '            assert False\n'
            'def main():\n'
            '    print(helper.value())\n',
            files={"helper.onx":
                   'def value() -> int:\n    return 1\n'})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("source changed", proc.stderr)
        self.assertFalse(os.path.exists(exe))

    def test_test_clobbering_output_cannot_corrupt_artifact(self):
        # The artifact is written after the tests from generated
        # code, and relative writes land in the runner's isolated
        # temp cwd: the built program is the real one either way.
        proc, tmp, exe = self.build(
            'test "clobbers":\n'
            '    match write_file("{tmp}/program", ""):\n'
            '        case ok(v):\n'
            '            assert True\n'
            '        case err(e):\n'
            '            assert True\n'
            '    match write_file("{tmp}/program.exe", ""):\n'
            '        case ok(v):\n'
            '            assert True\n'
            '        case err(e):\n'
            '            assert True\n'
            '    match write_file("relative.txt", "x"):\n'
            '        case ok(v):\n'
            '            assert True\n'
            '        case err(e):\n'
            '            assert True\n'
            'def main():\n'
            '    print("real program")\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(tmp, "relative.txt")))
        proc = _Proc(subprocess.run([exe], capture_output=True,
                                    cwd=tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "real program\n")


class TestReview4OutputClashAndFlood(unittest.TestCase):
    """Review 4 breaks: (1) `onx build main.onx -o helper.onx`
    succeeded and silently replaced the imported module with
    the ELF binary; (2) a test printing without bound inflated
    the compiler parent's memory (956 MB in 3.7 s) because the
    runner's output was captured with no cap.  Now the output
    path is rejected before any writing if it is the source or
    any imported module (local/transitive/stdlib, symlink,
    hardlink, Windows case), and runner output is streamed
    under a declared per-stream cap that kills the runner and
    fails explicitly with the completed count.  A test that
    rewrites its source/module by absolute path leaves it
    restored, not destroyed."""

    HELPER = ('def value() -> int:\n'
              '    return 1\n'
              'test "helper value":\n'
              '    assert value() == 1\n')
    MAIN = ('import helper\n'
            'test "main value":\n'
            '    assert helper.value() == 1\n'
            'def main():\n'
            '    print(helper.value())\n')

    def make(self, files):
        tmp = tempfile.mkdtemp(prefix="onyx-m3-r4-")
        for name, content in files.items():
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(content.encode("utf-8"))
        return tmp

    def build(self, tmp, source="main.onx", output="program"):
        out = output if os.path.isabs(output) \
            else os.path.join(tmp, output)
        proc = _Proc(subprocess.run(
            [sys.executable, ONYX, "build",
             os.path.join(tmp, source), "-o", out, "--quiet"],
            capture_output=True, cwd=tmp))
        return proc, out

    def bytes_of(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_output_is_imported_module_rejected(self):
        tmp = self.make({"main.onx": self.MAIN,
                         "helper.onx": self.HELPER})
        helper = os.path.join(tmp, "helper.onx")
        before = self.bytes_of(helper)
        proc, _ = self.build(tmp, output="helper.onx")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("imported module", proc.stderr)
        self.assertEqual(self.bytes_of(helper), before)
        # Control: a normal output still builds and runs.
        proc, exe = self.build(tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.bytes_of(helper), before)
        run = _Proc(subprocess.run([exe], capture_output=True,
                                   cwd=tmp))
        self.assertEqual(run.stdout, "1\n")

    def test_output_is_transitive_module_rejected(self):
        tmp = self.make({
            "main.onx": self.MAIN,
            "helper.onx": ('import deep\n'
                           'def value() -> int:\n'
                           '    return deep.value()\n'),
            "deep.onx": self.HELPER})
        deep = os.path.join(tmp, "deep.onx")
        before = self.bytes_of(deep)
        proc, _ = self.build(tmp, output="deep.onx")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("imported module", proc.stderr)
        self.assertEqual(self.bytes_of(deep), before)

    def test_output_is_stdlib_module_rejected(self):
        tmp = self.make({
            "main.onx": ('import nums\n'
                         'test "clamp":\n'
                         '    assert nums.clamp(99, 0, 10) == 10\n'
                         'def main():\n'
                         '    print(nums.clamp(99, 0, 10))\n')})
        stdlib = os.path.join(ROOT, "stdlib", "nums.onx")
        before = self.bytes_of(stdlib)
        proc, _ = self.build(tmp, output=stdlib)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("imported module", proc.stderr)
        self.assertEqual(self.bytes_of(stdlib), before)

    def test_output_symlink_to_module_rejected(self):
        tmp = self.make({"main.onx": self.MAIN,
                         "helper.onx": self.HELPER})
        helper = os.path.join(tmp, "helper.onx")
        before = self.bytes_of(helper)
        link = os.path.join(tmp, "link-out")
        try:
            os.symlink(helper, link)
        except OSError:
            self.skipTest("symlinks not available here")
        proc, _ = self.build(tmp, output=link)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("imported module", proc.stderr)
        self.assertEqual(self.bytes_of(helper), before)
        self.assertTrue(os.path.islink(link))
        # A symlinked parent directory resolves the same way.
        linkdir = os.path.join(tmp, "linkdir")
        try:
            os.symlink(tmp, linkdir, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks not available here")
        proc, _ = self.build(
            tmp, output=os.path.join(linkdir, "helper.onx"))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.bytes_of(helper), before)

    def test_output_hardlink_to_module_rejected(self):
        tmp = self.make({"main.onx": self.MAIN,
                         "helper.onx": self.HELPER})
        helper = os.path.join(tmp, "helper.onx")
        before = self.bytes_of(helper)
        hard = os.path.join(tmp, "hard-out")
        try:
            os.link(helper, hard)
        except OSError:
            self.skipTest("hardlinks not available here")
        proc, _ = self.build(tmp, output=hard)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("imported module", proc.stderr)
        self.assertEqual(self.bytes_of(helper), before)
        self.assertEqual(self.bytes_of(hard), before)

    def test_output_windows_case_variant_rejected(self):
        # On Windows HELPER.ONX is helper.onx (normcase folds
        # case); simulate that normcase on any platform and
        # check the clash logic, then the real build on Windows.
        tmp = self.make({"main.onx": self.MAIN,
                         "helper.onx": self.HELPER})
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        upper = os.path.join(tmp, "HELPER.ONX")
        import unittest.mock
        with unittest.mock.patch.object(
                onyx.os.path, "normcase", ntpath.normcase):
            clash = onyx._output_clash(
                upper, os.path.join(tmp, "main.onx"), compiler)
        self.assertIsNotNone(clash)
        self.assertEqual(clash[0], "module")
        if sys.platform == "win32":
            helper = os.path.join(tmp, "helper.onx")
            before = self.bytes_of(helper)
            proc, _ = self.build(tmp, output=upper)
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(self.bytes_of(helper), before)

    def test_ui_output_clash_rejected(self):
        ui = ('def next_count(n: int) -> int:\n'
              '    return n + 1\n'
              'test "next":\n'
              '    assert next_count(0) == 1\n'
              'ui App:\n'
              '    window title="T"\n'
              '    state count = 0\n'
              '    column padding=28 gap=16 align=center:\n'
              '        text f"count: {count}" size=40 weight=bold\n'
              '        button "go" on_click=increment\n'
              '    action increment:\n'
              '        count = next_count(count)\n')
        tmp = self.make({"app.onx": ui, "helper.onx": self.HELPER})
        app = os.path.join(tmp, "app.onx")
        before = self.bytes_of(app)
        # -o over the UI source itself, and via a symlink to it.
        proc, _ = self.build(tmp, source="app.onx",
                             output="app.onx")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("source file", proc.stderr)
        self.assertEqual(self.bytes_of(app), before)
        link = os.path.join(tmp, "link.html")
        try:
            os.symlink(app, link)
        except OSError:
            link = None
        if link is not None:
            proc, _ = self.build(tmp, source="app.onx",
                                 output=link)
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(self.bytes_of(app), before)
        # Control: the UI still builds to a real HTML file.
        proc, html = self.build(tmp, source="app.onx",
                                output="app.html")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"<html", self.bytes_of(html))
        # A ui file importing a module is rejected before any
        # writing, so -o over that module destroys nothing.
        tmp2 = self.make({
            "app.onx": "import helper\n" + ui,
            "helper.onx": self.HELPER})
        helper = os.path.join(tmp2, "helper.onx")
        before = self.bytes_of(helper)
        proc, _ = self.build(tmp2, source="app.onx",
                             output="helper.onx")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.bytes_of(helper), before)

    def test_test_rewriting_module_restores_it(self):
        # Absolute-path write_file/append_file over a module or
        # the source: build fails explicitly AND the file is
        # restored byte-for-byte, not left destroyed.
        for target, fn in (("helper.onx", "write_file"),
                           ("helper.onx", "append_file"),
                           ("main.onx", "write_file")):
            with self.subTest(target=target, fn=fn):
                tmp = tempfile.mkdtemp(prefix="onyx-m3-r4-")
                shown = tmp.replace("\\", "/")
                main = (
                    'import helper\n'
                    'test "rewrites":\n'
                    f'    match {fn}("{shown}/{target}", "junk\\n"):\n'
                    '        case ok(v):\n'
                    '            assert True\n'
                    '        case err(e):\n'
                    '            assert False\n'
                    'def main():\n'
                    '    print(helper.value())\n')
                with open(os.path.join(tmp, "main.onx"), "wb") as f:
                    f.write(main.encode("utf-8"))
                with open(os.path.join(tmp, "helper.onx"), "wb") as f:
                    f.write(self.HELPER.encode("utf-8"))
                victim = os.path.join(tmp, target)
                before = self.bytes_of(victim)
                proc, exe = self.build(tmp)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("source changed", proc.stderr)
                self.assertIn("restored", proc.stderr)
                self.assertEqual(self.bytes_of(victim), before)
                self.assertFalse(os.path.exists(exe))

    def test_stale_source_not_reverted(self):
        # Edited between compile and test run: fail before
        # running, and the newer content is left alone.
        import contextlib
        import io
        tmp = self.make({"main.onx": self.MAIN,
                         "helper.onx": self.HELPER})
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        edited = self.HELPER.replace("return 1", "return 2")
        helper = os.path.join(tmp, "helper.onx")
        with open(helper, "wb") as f:
            f.write(edited.encode("utf-8"))
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            passed = onyx.run_embedded_tests(
                compiler, self.MAIN,
                source_path=os.path.join(tmp, "main.onx"))
        self.assertFalse(passed)
        self.assertIn("changed after it was compiled",
                      stderr.getvalue())
        self.assertEqual(self.bytes_of(helper),
                         edited.encode("utf-8"))

    def test_flooding_test_stopped_at_cap(self):
        # Short timeout proves the cap, not the 120 s timeout,
        # stops it: explicit failure, exact completed count
        # (first test done, flooding test not), bounded output.
        import contextlib
        import io
        source = ('test "passes first":\n'
                  '    assert 1 == 1\n'
                  'test "floods":\n'
                  '    while True:\n'
                  '        print("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'
                  'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")\n'
                  'def main():\n'
                  '    print("m")\n')
        compiler = onyx.Compiler(source)
        stdout, stderr = io.StringIO(), io.StringIO()
        start = time.monotonic()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            passed = onyx.run_embedded_tests(compiler, source,
                                             timeout=10)
        elapsed = time.monotonic() - start
        self.assertFalse(passed)
        self.assertLess(elapsed, 8)
        self.assertIn("output limit", stderr.getvalue())
        self.assertIn("only 1 of 2", stderr.getvalue())
        self.assertIn('"floods"', stderr.getvalue())
        self.assertNotIn("timed out", stderr.getvalue())
        self.assertLess(len(stdout.getvalue()), 200000)

    def test_flooding_build_fails_without_binary(self):
        tmp = self.make({
            "main.onx": ('test "floods":\n'
                         '    while True:\n'
                         '        print("xxxxxxxxxxxxxxxxxxxxxx'
                         'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")\n'
                         'def main():\n'
                         '    print("m")\n')})
        start = time.monotonic()
        proc, exe = self.build(tmp)
        self.assertLess(time.monotonic() - start, 30)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("output limit", proc.stderr)
        self.assertIn("only 0 of 1", proc.stderr)
        self.assertFalse(os.path.exists(exe))
        self.assertLess(len(proc.stdout), 200000)

    def test_capped_runner_stderr_flood_and_markers(self):
        # stderr floods while a stdout marker arrives split
        # across writes: overflow is stderr, retained bytes are
        # capped, and the marker still counts exactly.  The
        # marker line ends "\r\n", split between the "\r" and
        # the "\n": a child writing it in text mode on Windows
        # has "\n" translated to "\r\n" by the CRT, and the
        # counter used to drop such a marker entirely
        # (completed [] != [12], Windows CI run 52554925125).
        # Buffer writes make the exact bytes identical on
        # every platform, so this locks the CRLF case on
        # Linux too instead of only where text mode creates it.
        script = (
            "import sys, time\n"
            "out = sys.stdout.buffer\n"
            "out.write(b'__ONYX_TEST_DONE__ tok ')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'1')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'2\\r')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'\\n')\n"
            "out.flush()\n"
            "while True:\n"
            "    sys.stderr.write('e' * 4096)\n")
        start = time.monotonic()
        result = onyx._run_capped(
            [sys.executable, "-c", script], timeout=10,
            output_limit=65536,
            marker_prefix="__ONYX_TEST_DONE__ tok ")
        self.assertLess(time.monotonic() - start, 8)
        self.assertEqual(result.overflow, ("stderr",))
        self.assertFalse(result.timed_out)
        self.assertLessEqual(len(result.stderr), 65536)
        self.assertGreater(result.totals["stderr"], 65536)
        self.assertEqual(result.completed, [12])

    def test_capped_runner_exact_limit_boundary(self):
        limit = 65536
        ok_script = ("import sys\n"
                     f"sys.stdout.write('x' * {limit})\n")
        result = onyx._run_capped(
            [sys.executable, "-c", ok_script], timeout=10,
            output_limit=limit)
        self.assertEqual(result.overflow, ())
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(result.stdout), limit)
        over_script = ("import sys\n"
                       f"sys.stdout.write('x' * {limit + 1})\n")
        result = onyx._run_capped(
            [sys.executable, "-c", over_script], timeout=10,
            output_limit=limit)
        self.assertEqual(result.overflow, ("stdout",))
        self.assertEqual(len(result.stdout), limit)


    def test_capped_runner_marker_line_endings(self):
        # LF, CRLF, and digits split across writes all count;
        # a marker with no line ending yet does not.
        script = (
            "import sys, time\n"
            "out = sys.stdout.buffer\n"
            "out.write(b'__ONYX_TEST_DONE__ tok 0\\n')\n"
            "out.write(b'__ONYX_TEST_DONE__ tok 1\\r\\n')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'__ONYX_TEST_DONE__ tok ')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'2\\r')\n"
            "out.flush(); time.sleep(0.05)\n"
            "out.write(b'\\n')\n"
            "out.flush()\n")
        result = onyx._run_capped(
            [sys.executable, "-c", script], timeout=10,
            output_limit=65536,
            marker_prefix="__ONYX_TEST_DONE__ tok ")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.overflow, ())
        self.assertEqual(result.completed, [0, 1, 2])


class TestReview5SymlinkSnapshot(unittest.TestCase):
    """Review 5 break: building a source through a file symlink
    while a test rewrote the real file by absolute path left
    the real source destroyed as junk, unlinked the user's
    symlink into a regular file, and still claimed "restored"
    -- the snapshot keyed the source by its unresolved path
    and restore unlinked any symlink found there.  Now the
    snapshot keys every file by realpath (source like modules)
    and records each named path's component link states, so
    the real target is restored byte-for-byte, an original
    link stays a link, only a link planted/retargeted during
    the run is undone, and "restored" is claimed only after
    re-verification.  Directory symlinks, modules through a
    symlink, hardlinks, and UI sources follow the same rule.
    """

    HELPER = ('def value() -> int:\n'
              '    return 1\n'
              'test "helper value":\n'
              '    assert value() == 1\n')

    def make_tmp(self):
        return tempfile.mkdtemp(prefix="onyx-m3-r5-")

    def write(self, path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(content.encode("utf-8"))

    def bytes_of(self, path):
        with open(path, "rb") as f:
            return f.read()

    def link(self, target, path, directory=False):
        try:
            os.symlink(target, path, target_is_directory=directory)
        except OSError:
            self.skipTest("symlinks not available here")

    def build(self, tmp, source_path, output="program"):
        out = os.path.join(tmp, output)
        proc = _Proc(subprocess.run(
            [sys.executable, ONYX, "build", source_path,
             "-o", out, "--quiet"],
            capture_output=True, cwd=tmp))
        return proc, out

    def rewriting_main(self, target):
        shown = target.replace("\\", "/")
        return ('test "rewrites":\n'
                f'    match write_file("{shown}", "junk"):\n'
                '        case ok(v):\n'
                '            assert True\n'
                '        case err(e):\n'
                '            assert False\n'
                'def main():\n'
                '    print("m")\n')

    def assert_restored_build_failed(self, proc, exe):
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("source changed", proc.stderr)
        self.assertIn("was restored", proc.stderr)
        self.assertFalse(os.path.exists(exe))

    def test_source_file_symlink_real_path_rewrite(self):
        # The review break itself, plus writing via the link.
        for via in ("real", "link"):
            with self.subTest(via=via):
                tmp = self.make_tmp()
                real = os.path.join(tmp, "real", "main.onx")
                link = os.path.join(tmp, "link.onx")
                source = self.rewriting_main(
                    real if via == "real" else link)
                self.write(real, source)
                self.link(real, link)
                proc, exe = self.build(tmp, link)
                self.assert_restored_build_failed(proc, exe)
                self.assertEqual(self.bytes_of(real),
                                 source.encode("utf-8"))
                self.assertTrue(os.path.islink(link))
                self.assertEqual(_canon_path(os.readlink(link)), _canon_path(real))

    def test_source_dir_symlink_real_path_rewrite(self):
        for via in ("real", "link"):
            with self.subTest(via=via):
                tmp = self.make_tmp()
                realdir = os.path.join(tmp, "realdir")
                real = os.path.join(realdir, "main.onx")
                linkdir = os.path.join(tmp, "linkdir")
                source = self.rewriting_main(
                    real if via == "real"
                    else os.path.join(linkdir, "main.onx"))
                self.write(real, source)
                self.link(realdir, linkdir, directory=True)
                proc, exe = self.build(
                    tmp, os.path.join(linkdir, "main.onx"))
                self.assert_restored_build_failed(proc, exe)
                self.assertEqual(self.bytes_of(real),
                                 source.encode("utf-8"))
                self.assertTrue(os.path.islink(linkdir))
                self.assertEqual(_canon_path(os.readlink(linkdir)), _canon_path(realdir))

    def test_module_symlink_real_path_rewrite(self):
        for via in ("real", "link"):
            with self.subTest(via=via):
                tmp = self.make_tmp()
                impl = os.path.join(tmp, "real", "helper_impl.onx")
                helper_link = os.path.join(tmp, "helper.onx")
                target = impl if via == "real" else helper_link
                shown = target.replace("\\", "/")
                main = ('import helper\n'
                        'test "rewrites helper":\n'
                        f'    match write_file("{shown}", "junk"):\n'
                        '        case ok(v):\n'
                        '            assert True\n'
                        '        case err(e):\n'
                        '            assert False\n'
                        'def main():\n'
                        '    print(helper.value())\n')
                self.write(os.path.join(tmp, "main.onx"), main)
                self.write(impl, self.HELPER)
                self.link(impl, helper_link)
                proc, exe = self.build(
                    tmp, os.path.join(tmp, "main.onx"))
                self.assert_restored_build_failed(proc, exe)
                self.assertEqual(self.bytes_of(impl),
                                 self.HELPER.encode("utf-8"))
                self.assertTrue(os.path.islink(helper_link))
                self.assertEqual(_canon_path(os.readlink(helper_link)), _canon_path(impl))

    def test_ui_source_symlink_real_path_rewrite(self):
        # A ui file cannot call write_file itself (milestone-3
        # builtins are rejected there), so the rewrite is the
        # concurrent-editor case against the same snapshot the
        # UI build path takes; the control build through the
        # link proves that path leaves the link a link.
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "app.onx")
        link = os.path.join(tmp, "app_link.onx")
        ui = ('def next_count(n: int) -> int:\n'
              '    return n + 1\n'
              'test "next":\n'
              '    assert next_count(0) == 1\n'
              'ui App:\n'
              '    window title="T"\n'
              '    state count = 0\n'
              '    column padding=28 gap=16 align=center:\n'
              '        text f"count: {count}" size=40 weight=bold\n'
              '        button "go" on_click=increment\n'
              '    action increment:\n'
              '        count = next_count(count)\n')
        self.write(real, ui)
        self.link(real, link)
        proc, html = self.build(tmp, link, output="app.html")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"<html", self.bytes_of(html))
        self.assertTrue(os.path.islink(link))
        compiler = onyx.Compiler(ui, base_dir=tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, ui, link)
        self.assertEqual(stale, [])
        self.write(real, "junk")
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual((_canon_paths(changed),
                          _canon_paths(restored), failed),
                         (_canon_paths([link]),
                          _canon_paths([link]), []))
        self.assertEqual(self.bytes_of(real), ui.encode("utf-8"))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(_canon_path(os.readlink(link)), _canon_path(real))

    def test_hardlinked_source_alias_rewrite(self):
        tmp = self.make_tmp()
        main = os.path.join(tmp, "main.onx")
        alias = os.path.join(tmp, "alias.onx")
        source = self.rewriting_main(alias)
        self.write(main, source)
        try:
            os.link(main, alias)
        except OSError:
            self.skipTest("hardlinks not available here")
        proc, exe = self.build(tmp, main)
        self.assert_restored_build_failed(proc, exe)
        self.assertEqual(self.bytes_of(main),
                         source.encode("utf-8"))
        self.assertEqual(self.bytes_of(alias),
                         source.encode("utf-8"))
        self.assertTrue(os.path.samefile(main, alias))

    def test_identical_rewrite_control_passes(self):
        # Rewriting a module (and, through a symlink, the
        # source) with byte-identical content is not a change:
        # the build passes and the link stays a link.
        tmp = self.make_tmp()
        helper = os.path.join(tmp, "helper.onx")
        shown = helper.replace("\\", "/")
        helper_literal = self.HELPER.replace("\\", "\\\\") \
            .replace('"', '\\"').replace("\n", "\\n")
        main = ('import helper\n'
                'test "identical rewrite":\n'
                f'    match write_file("{shown}", '
                f'"{helper_literal}"):\n'
                '        case ok(v):\n'
                '            assert True\n'
                '        case err(e):\n'
                '            assert False\n'
                'def main():\n'
                '    print(helper.value())\n')
        self.write(os.path.join(tmp, "main.onx"), main)
        self.write(helper, self.HELPER)
        proc, exe = self.build(tmp, os.path.join(tmp, "main.onx"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(exe))
        self.assertEqual(self.bytes_of(helper),
                         self.HELPER.encode("utf-8"))

    def test_sibling_identical_and_utime_not_changed(self):
        # A plain source/module binds bytes, links,
        # identity, mode and link count -- not its own
        # or its parent directory's times.  A new file
        # beside it (the build output itself), a
        # byte-identical rewrite and a utime therefore
        # name nothing changed, while junk bytes with
        # mtime put back are still caught by content.
        # (Protected manifest/lock/package entries keep
        # the strict time binding; see test_packages.)
        tmp = self.make_tmp()
        self.plain_project(tmp)
        helper = os.path.join(tmp, "helper.onx")
        snapshot = self.snapshot(tmp)
        self.write(os.path.join(tmp, "program"), "")
        self.write(helper, self.HELPER)
        os.utime(helper, (1000000000, 1000000000))
        self.assertEqual(onyx._restore_snapshot(snapshot),
                         ([], [], []))
        snapshot = self.snapshot(tmp)
        before = os.stat(helper)
        self.write(helper, "junk")
        os.utime(helper, ns=(before.st_atime_ns,
                             before.st_mtime_ns))
        changed, restored, failed = \
            onyx._restore_snapshot(snapshot)
        self.assertEqual((_canon_paths(changed),
                          _canon_paths(restored), failed),
                         (_canon_paths([helper]),
                          _canon_paths([helper]), []))
        self.assertEqual(self.bytes_of(helper),
                         self.HELPER.encode("utf-8"))

    # -- direct snapshot/restore tamper cases ----------------
    # ONYX test code can only write/append; planting,
    # retargeting, or deleting links during the run is what a
    # concurrent editor/process could do, so those states are
    # exercised against the snapshot/restore pair directly.

    MAIN = ('import helper\n'
            'test "main value":\n'
            '    assert helper.value() == 1\n'
            'def main():\n'
            '    print(helper.value())\n')

    def snapshot(self, tmp, source=None, source_name="main.onx"):
        source = self.MAIN if source is None else source
        compiler = onyx.Compiler(source, base_dir=tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, source, os.path.join(tmp, source_name))
        self.assertEqual(stale, [])
        return snapshot

    def plain_project(self, tmp):
        self.write(os.path.join(tmp, "main.onx"), self.MAIN)
        self.write(os.path.join(tmp, "helper.onx"), self.HELPER)

    def test_planted_symlink_over_regular_source(self):
        for victim_content in ("victim\n", self.MAIN):
            with self.subTest(identical=victim_content == self.MAIN):
                tmp = self.make_tmp()
                self.plain_project(tmp)
                main = os.path.join(tmp, "main.onx")
                victim = os.path.join(tmp, "victim.txt")
                self.write(victim, victim_content)
                snapshot = self.snapshot(tmp)
                os.unlink(main)
                self.link(victim, main)
                changed, restored, failed = \
                    onyx._restore_snapshot(snapshot)
                self.assertEqual(_canon_paths(changed), _canon_paths([main]))
                self.assertEqual(_canon_paths(restored), _canon_paths([main]))
                self.assertEqual(failed, [])
                self.assertFalse(os.path.islink(main))
                self.assertEqual(self.bytes_of(main),
                                 self.MAIN.encode("utf-8"))
                self.assertEqual(self.bytes_of(victim),
                                 victim_content.encode("utf-8"))

    def test_planted_symlink_over_regular_module(self):
        tmp = self.make_tmp()
        self.plain_project(tmp)
        helper = os.path.join(tmp, "helper.onx")
        victim = os.path.join(tmp, "victim.txt")
        self.write(victim, self.HELPER)  # identical bytes
        snapshot = self.snapshot(tmp)
        os.unlink(helper)
        self.link(victim, helper)
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual(len(changed), 1)
        self.assertEqual(restored, changed)
        self.assertEqual(failed, [])
        self.assertFalse(os.path.islink(helper))
        self.assertEqual(self.bytes_of(helper),
                         self.HELPER.encode("utf-8"))
        self.assertEqual(self.bytes_of(victim),
                         self.HELPER.encode("utf-8"))

    def test_original_symlink_replaced_or_deleted(self):
        for tamper in ("regular-identical", "regular-junk",
                       "deleted", "retargeted"):
            with self.subTest(tamper=tamper):
                tmp = self.make_tmp()
                real = os.path.join(tmp, "real", "main.onx")
                link = os.path.join(tmp, "link.onx")
                victim = os.path.join(tmp, "victim.txt")
                self.write(real, self.MAIN)
                self.write(os.path.join(tmp, "real", "helper.onx"),
                           self.HELPER)
                self.write(victim, "victim\n")
                self.link(real, link)
                # Imports resolve next to the named source path.
                self.link(os.path.join(tmp, "real", "helper.onx"),
                          os.path.join(tmp, "helper.onx"))
                compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
                snapshot, stale = onyx._snapshot_sources(
                    compiler, self.MAIN, link)
                self.assertEqual(stale, [])
                if tamper == "deleted":
                    os.unlink(link)
                elif tamper == "retargeted":
                    os.unlink(link)
                    self.link(victim, link)
                    self.write(real, "junk")
                else:
                    os.unlink(link)
                    self.write(link, self.MAIN
                               if tamper == "regular-identical"
                               else "junk")
                changed, restored, failed = \
                    onyx._restore_snapshot(snapshot)
                self.assertEqual(_canon_paths(changed), _canon_paths([link]))
                self.assertEqual(_canon_paths(restored), _canon_paths([link]))
                self.assertEqual(failed, [])
                self.assertTrue(os.path.islink(link))
                self.assertEqual(_canon_path(os.readlink(link)), _canon_path(real))
                self.assertEqual(self.bytes_of(real),
                                 self.MAIN.encode("utf-8"))
                self.assertEqual(self.bytes_of(victim),
                                 b"victim\n")

    def test_dir_symlink_retargeted(self):
        tmp = self.make_tmp()
        realdir = os.path.join(tmp, "realdir")
        otherdir = os.path.join(tmp, "otherdir")
        linkdir = os.path.join(tmp, "linkdir")
        self.write(os.path.join(realdir, "main.onx"), self.MAIN)
        self.write(os.path.join(realdir, "helper.onx"), self.HELPER)
        self.write(os.path.join(otherdir, "main.onx"), self.MAIN)
        self.link(realdir, linkdir, directory=True)
        compiler = onyx.Compiler(self.MAIN, base_dir=linkdir)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN,
            os.path.join(linkdir, "main.onx"))
        self.assertEqual(stale, [])
        os.unlink(linkdir)
        self.link(otherdir, linkdir, directory=True)
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual(len(changed), 1)
        self.assertEqual(restored, changed)
        self.assertEqual(failed, [])
        self.assertTrue(os.path.islink(linkdir))
        self.assertEqual(_canon_path(os.readlink(linkdir)), _canon_path(realdir))
        self.assertEqual(
            self.bytes_of(os.path.join(otherdir, "main.onx")),
            self.MAIN.encode("utf-8"))

    def test_deleted_source_restored(self):
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        snapshot = self.snapshot(tmp)
        os.unlink(main)
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual((_canon_paths(changed),
                          _canon_paths(restored), failed),
                         (_canon_paths([main]),
                          _canon_paths([main]), []))
        self.assertEqual(self.bytes_of(main),
                         self.MAIN.encode("utf-8"))

    def test_hardlink_identity_loss_reported_not_restored(self):
        # Replacing a hardlinked source with an identical
        # regular file keeps the bytes but breaks the alias;
        # that cannot be relinked, so it is reported as not
        # restored instead of a silent pass or a false claim.
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        alias = os.path.join(tmp, "alias.onx")
        try:
            os.link(main, alias)
        except OSError:
            self.skipTest("hardlinks not available here")
        snapshot = self.snapshot(tmp)
        os.unlink(main)
        self.write(main, self.MAIN)
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual(_canon_paths(changed), _canon_paths([main]))
        self.assertEqual(restored, [])
        self.assertEqual(_canon_paths(failed), _canon_paths([main]))
        self.assertEqual(self.bytes_of(main),
                         self.MAIN.encode("utf-8"))
        self.assertEqual(self.bytes_of(alias),
                         self.MAIN.encode("utf-8"))

    def test_unrestorable_source_reported(self):
        # A non-empty directory where the source was: restore
        # must not delete its contents, and must say so.
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        snapshot = self.snapshot(tmp)
        os.unlink(main)
        os.mkdir(main)
        self.write(os.path.join(main, "keep.txt"), "keep\n")
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual((_canon_paths(changed),
                          restored, _canon_paths(failed)),
                         (_canon_paths([main]), [],
                          _canon_paths([main])))
        self.assertEqual(
            self.bytes_of(os.path.join(main, "keep.txt")),
            b"keep\n")

    def test_relative_and_chained_symlinks(self):
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "main.onx")
        self.write(real, self.MAIN)
        self.write(os.path.join(tmp, "real", "helper.onx"),
                   self.HELPER)
        relative = os.path.join(tmp, "relative.onx")
        self.link(os.path.join("real", "main.onx"), relative)
        chain = os.path.join(tmp, "chain.onx")
        self.link(relative, chain)
        self.link(os.path.join(tmp, "real", "helper.onx"),
                  os.path.join(tmp, "helper.onx"))
        for named in (relative, chain):
            with self.subTest(named=os.path.basename(named)):
                compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
                snapshot, stale = onyx._snapshot_sources(
                    compiler, self.MAIN, named)
                self.assertEqual(stale, [])
                self.write(real, "junk")
                changed, restored, failed = \
                    onyx._restore_snapshot(snapshot)
                self.assertEqual((_canon_paths(changed),
                                  _canon_paths(restored), failed),
                                 (_canon_paths([named]),
                                  _canon_paths([named]), []))
                self.assertEqual(self.bytes_of(real),
                                 self.MAIN.encode("utf-8"))
                self.assertEqual(_canon_path(os.readlink(relative)), _canon_path(os.path.join("real", "main.onx")))
                self.assertEqual(_canon_path(os.readlink(chain)), _canon_path(relative))

    def test_relative_source_path_through_symlink(self):
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "main.onx")
        link = os.path.join(tmp, "link.onx")
        source = self.rewriting_main(real)
        self.write(real, source)
        self.link(real, link)
        proc, exe = self.build(tmp, "link.onx")
        self.assert_restored_build_failed(proc, exe)
        self.assertEqual(self.bytes_of(real),
                         source.encode("utf-8"))
        self.assertTrue(os.path.islink(link))

    def test_module_through_dir_symlink_rewrite(self):
        tmp = self.make_tmp()
        realdir = os.path.join(tmp, "realdir")
        linkdir = os.path.join(tmp, "linkdir")
        helper = os.path.join(realdir, "helper.onx")
        shown = helper.replace("\\", "/")
        main = ('import helper\n'
                'test "rewrites helper":\n'
                f'    match write_file("{shown}", "junk"):\n'
                '        case ok(v):\n'
                '            assert True\n'
                '        case err(e):\n'
                '            assert False\n'
                'def main():\n'
                '    print(helper.value())\n')
        self.write(os.path.join(realdir, "main.onx"), main)
        self.write(helper, self.HELPER)
        self.link(realdir, linkdir, directory=True)
        proc, exe = self.build(
            tmp, os.path.join(linkdir, "main.onx"))
        self.assert_restored_build_failed(proc, exe)
        self.assertEqual(self.bytes_of(helper),
                         self.HELPER.encode("utf-8"))
        self.assertTrue(os.path.islink(linkdir))
        self.assertEqual(_canon_path(os.readlink(linkdir)), _canon_path(realdir))

    def test_stale_through_retargeted_symlink_not_touched(self):
        # Retargeted between compile and snapshot to different
        # content: stale, fail before running, touch nothing.
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "main.onx")
        other = os.path.join(tmp, "other.onx")
        link = os.path.join(tmp, "link.onx")
        self.write(real, self.MAIN)
        self.write(os.path.join(tmp, "real", "helper.onx"),
                   self.HELPER)
        self.write(other, "other\n")
        self.link(real, link)
        self.link(os.path.join(tmp, "real", "helper.onx"),
                  os.path.join(tmp, "helper.onx"))
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        os.unlink(link)
        self.link(other, link)
        _snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN, link)
        self.assertEqual(_canon_paths(stale), _canon_paths([link]))
        self.assertEqual(_canon_path(os.readlink(link)), _canon_path(other))
        self.assertEqual(self.bytes_of(other), b"other\n")
        self.assertEqual(self.bytes_of(real),
                         self.MAIN.encode("utf-8"))

    def test_readonly_junked_source_restored(self):
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        snapshot = self.snapshot(tmp)
        self.write(main, "junk")
        os.chmod(main, 0o444)
        try:
            changed, restored, failed = \
                onyx._restore_snapshot(snapshot)
        finally:
            os.chmod(main, 0o644)
        self.assertEqual((_canon_paths(changed),
                          _canon_paths(restored), failed),
                         (_canon_paths([main]),
                          _canon_paths([main]), []))
        self.assertEqual(self.bytes_of(main),
                         self.MAIN.encode("utf-8"))

    def test_planted_dir_symlink_over_project(self):
        # The whole project directory replaced by a link to a
        # victim directory holding an identical main.onx:
        # restore recreates the real directory and files and
        # never writes into the victim.
        tmp = self.make_tmp()
        proj = os.path.join(tmp, "proj")
        victim = os.path.join(tmp, "victim")
        self.write(os.path.join(proj, "main.onx"), self.MAIN)
        self.write(os.path.join(proj, "helper.onx"), self.HELPER)
        self.write(os.path.join(victim, "main.onx"), self.MAIN)
        compiler = onyx.Compiler(self.MAIN, base_dir=proj)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN, os.path.join(proj, "main.onx"))
        self.assertEqual(stale, [])
        os.rename(proj, os.path.join(tmp, "proj_saved"))
        self.link(victim, proj, directory=True)
        changed, restored, failed = onyx._restore_snapshot(snapshot)
        self.assertEqual(sorted(_canon_paths(restored)),
                         sorted(_canon_paths(changed)))
        self.assertEqual(failed, [])
        self.assertFalse(os.path.islink(proj))
        self.assertEqual(
            self.bytes_of(os.path.join(proj, "main.onx")),
            self.MAIN.encode("utf-8"))
        self.assertEqual(
            self.bytes_of(os.path.join(proj, "helper.onx")),
            self.HELPER.encode("utf-8"))
        self.assertEqual(
            self.bytes_of(os.path.join(victim, "main.onx")),
            self.MAIN.encode("utf-8"))
        self.assertFalse(os.path.exists(
            os.path.join(victim, "helper.onx")))

    def windows_capabilities(self):
        """Windows descriptor limits, simulated on Linux.

        Windows CI (Python 3.12) rejects a numeric fd in
        os.utime with TypeError, has no os.fchmod/fchown,
        no listxattr, no dir_fd/O_NOFOLLOW/O_PATH, and
        os.open cannot open a directory.  On Windows this
        is a no-op and the real handle forms run; on
        Linux the same limits are patched in explicitly
        and only the _windows_* seams are faked with the
        descriptor-bound Linux equivalents (/proc/self/fd
        utime, fchmod, O_PATH/O_NOFOLLOW open), so the
        restore flow itself -- identity checks, verdicts,
        victim refusal -- is the code under test either
        way.  This is the regression case for CI run
        52955559286, where os.utime(fd) crashed the
        restore and a planted directory link left an
        empty recreated project directory.
        """
        import contextlib
        import unittest.mock as mock
        if sys.platform == "win32":
            return contextlib.nullcontext()
        if not os.path.isdir("/proc/self/fd"):
            self.skipTest("no /proc/self/fd to simulate "
                          "handle-bound repair")
        real_utime = os.utime
        real_fchmod = os.fchmod
        real_open = os.open
        real_listdir = os.listdir
        o_path = getattr(os, "O_PATH", 0)
        o_nofollow = getattr(os, "O_NOFOLLOW", 0)

        def win_utime(path, *args, **kwargs):
            if isinstance(path, int):
                raise TypeError(
                    "utime: path should be string, bytes "
                    "or os.PathLike, not int")
            return real_utime(path, *args, **kwargs)

        def win_open(path, flags, mode=0o777, *,
                     dir_fd=None):
            if dir_fd is not None:
                raise NotImplementedError(
                    "dir_fd unavailable on this platform")
            if os.path.isdir(path) \
                    and not os.path.islink(path):
                raise PermissionError(
                    13, "Permission denied", str(path))
            return real_open(path, flags, mode)

        def win_listdir(path=None):
            if isinstance(path, int):
                raise TypeError(
                    "listdir: path should be string, "
                    "bytes or os.PathLike, not int")
            return real_listdir(
                "." if path is None else path)

        def fake_windows_open(path):
            # CreateFileW backup-semantics +
            # open-reparse-point, Linux spelling: a link
            # opens as itself, anything else no-follow.
            if os.path.islink(path):
                return real_open(
                    path, o_path | o_nofollow)
            return real_open(
                path, os.O_RDONLY | o_nofollow)

        def fake_set_file_time(fd, atime_ns, mtime_ns):
            real_utime(f"/proc/self/fd/{fd}",
                       ns=(atime_ns, mtime_ns),
                       follow_symlinks=True)

        stack = contextlib.ExitStack()
        for target, name, value in (
                (os, "utime", win_utime),
                (os, "open", win_open),
                (os, "listdir", win_listdir),
                (os, "listxattr", None),
                (os, "getxattr", None),
                (os, "setxattr", None),
                (os, "removexattr", None),
                (os, "fchmod", None),
                (os, "fchown", None),
                (os, "getuid", None),
                (os, "O_PATH", None),
                (os, "O_NOFOLLOW", 0),
                (os, "O_DIRECTORY", 0),
                (os, "O_NONBLOCK", 0),
                (os, "supports_dir_fd", set()),
                (os, "supports_follow_symlinks", set()),
                (onyx, "_FD_UTIME_SUPPORTED", False),
                (onyx, "_FD_LISTDIR_SUPPORTED", False),
                (onyx, "_FCHMOD_SUPPORTED", False),
                (onyx, "_WINDOWS_METADATA_OPEN", True),
                (onyx, "_windows_open_for_metadata",
                 fake_windows_open),
                (onyx, "_windows_set_file_time",
                 fake_set_file_time),
                (onyx, "_windows_fchmod",
                 lambda fd, mode: real_fchmod(fd, mode))):
            stack.enter_context(
                mock.patch.object(target, name, value))
        return stack

    def test_windows_bound_metadata_primitives(self):
        # The primitives themselves, under Windows
        # limits: os.utime(fd) is refused, yet times and
        # mode land on the checked descriptor for a file
        # and for a directory os.open cannot open.
        tmp = self.make_tmp()
        path = os.path.join(tmp, "main.onx")
        self.write(path, self.MAIN)
        with self.windows_capabilities():
            fd = os.open(path, os.O_RDONLY)
            try:
                with self.assertRaises(TypeError):
                    os.utime(fd, ns=(1000000000,
                                     1000000000))
                onyx._utime_bound(fd, 1000000000,
                                  1000000000)
                self.assertEqual(
                    os.fstat(fd).st_mtime_ns, 1000000000)
                onyx._fchmod_bound(fd, 0o444)
                self.assertEqual(
                    os.fstat(fd).st_mode & 0o222, 0)
                onyx._fchmod_bound(fd, 0o644)
                self.assertNotEqual(
                    os.fstat(fd).st_mode & 0o222, 0)
            finally:
                os.close(fd)
            fd = onyx._open_for_metadata(tmp)
            try:
                onyx._utime_bound(fd, 1000000000,
                                  1000000000)
                self.assertEqual(
                    os.fstat(fd).st_mtime_ns, 1000000000)
            finally:
                os.close(fd)

    def test_windows_reopen_denied_falls_back_to_checked_handle(self):
        # CI run 87 (dd095e8): ReOpenFile refused with
        # WinError 5 on the directory handle
        # _windows_open_for_metadata had already opened
        # with FILE_WRITE_ATTRIBUTES, while the plain
        # read-only file descriptor reopened fine.  The
        # repair must then use the checked descriptor's
        # own handle (same file object, unowned -- the
        # caller must not CloseHandle it), and any other
        # ReOpenFile error still raises explicitly.
        import ctypes
        import types
        import unittest.mock as mock

        def fake_ctypes(error):
            return types.SimpleNamespace(
                c_void_p=ctypes.c_void_p,
                c_uint32=ctypes.c_uint32,
                get_last_error=lambda: error,
                WinError=lambda code: PermissionError(
                    code, "fake WinError"))

        def run_reopen(reopened, error):
            kernel32 = types.SimpleNamespace(
                ReOpenFile=lambda *args: reopened)
            with mock.patch.object(
                    onyx, "_windows_handle_from_fd",
                    lambda fd: (fake_ctypes(error),
                                kernel32, 4242)):
                return onyx._windows_reopen_for_write_attributes(7)

        _ct, _k32, handle, owned = run_reopen(
            ctypes.c_void_p(-1).value, 5)
        self.assertEqual((handle, owned), (4242, False))
        with self.assertRaises(PermissionError):
            run_reopen(0, 32)
        _ct, _k32, handle, owned = run_reopen(999, 0)
        self.assertEqual((handle, owned), (999, True))

        # The unowned fallback handle is never closed by
        # the repair; an owned reopened one is.
        for owned, expected_closes in ((False, []),
                                       (True, [4242])):
            closes = []
            kernel32 = types.SimpleNamespace(
                SetFileTime=lambda *args: 1,
                CloseHandle=closes.append)
            with mock.patch.object(
                    onyx,
                    "_windows_reopen_for_write_attributes",
                    lambda fd: (ctypes, kernel32, 4242,
                                owned)):
                onyx._windows_set_file_time(
                    7, 1000000000, 1000000000)
            self.assertEqual(closes, expected_closes)

    def test_windows_planted_dir_symlink_restored(self):
        # The planted-dir case under Windows limits: the
        # recreated project directory is bound by handle,
        # both files are recreated inside it, the victim
        # directory is never written, and the verdict is
        # restored -- xattrs/ADS are outside the Windows
        # identity, not a capture failure blocking it.
        tmp = self.make_tmp()
        proj = os.path.join(tmp, "proj")
        victim = os.path.join(tmp, "victim")
        self.write(os.path.join(proj, "main.onx"),
                   self.MAIN)
        self.write(os.path.join(proj, "helper.onx"),
                   self.HELPER)
        self.write(os.path.join(victim, "main.onx"),
                   self.MAIN)
        victim_mtime = os.lstat(victim).st_mtime_ns
        with self.windows_capabilities():
            compiler = onyx.Compiler(
                self.MAIN, base_dir=proj)
            snapshot, stale = onyx._snapshot_sources(
                compiler, self.MAIN,
                os.path.join(proj, "main.onx"))
            self.assertEqual(stale, [])
            os.rename(proj,
                      os.path.join(tmp, "proj_saved"))
            self.link(victim, proj, directory=True)
            changed, restored, failed = \
                onyx._restore_snapshot(snapshot)
            self.assertEqual(
                sorted(_canon_paths(restored)),
                sorted(_canon_paths(changed)))
            self.assertEqual(failed, [])
            self.assertFalse(os.path.islink(proj))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(proj, "main.onx")),
                self.MAIN.encode("utf-8"))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(proj, "helper.onx")),
                self.HELPER.encode("utf-8"))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(victim, "main.onx")),
                self.MAIN.encode("utf-8"))
            self.assertFalse(os.path.exists(
                os.path.join(victim, "helper.onx")))
            self.assertEqual(
                os.lstat(victim).st_mtime_ns,
                victim_mtime)

    def planted_junction(self, path):
        """A Windows junction simulated at ``path``.

        A real junction's lstat reports a plain
        directory (S_IFDIR), never S_IFLNK, carrying
        the FILE_ATTRIBUTE_REPARSE_POINT bit in
        st_file_attributes (and os.path.isjunction
        names it a link); rmdir removes the link
        itself, never its target.  An empty real
        directory plus lstat/isjunction patched to
        that directory's own identity (inode and
        times, not its path: the project directory
        restore recreates is a different entry and
        no junction) reproduces exactly the shape
        restore judges, on every platform.  Returns
        the patch context; the directory is created
        here and left for restore to remove (or
        refuse).
        """
        import contextlib
        import unittest.mock as mock
        os.mkdir(path)
        st = os.lstat(path)
        planted = (st.st_dev, st.st_ino,
                   st.st_mtime_ns, st.st_ctime_ns)
        real_lstat = os.lstat

        def is_planted(current):
            return (current.st_dev, current.st_ino,
                    current.st_mtime_ns,
                    current.st_ctime_ns) == planted

        def fake_isjunction(candidate):
            try:
                current = real_lstat(candidate)
            except OSError:
                return False
            return is_planted(current)

        class ReparseStat:
            def __init__(self, current):
                self._st = current
                self.st_file_attributes = \
                    getattr(current, "st_file_attributes",
                            0x10) | 0x400

            def __getattr__(self, name):
                return getattr(self._st, name)

        def fake_lstat(candidate, *args, **kwargs):
            current = real_lstat(candidate, *args, **kwargs)
            return ReparseStat(current) \
                if is_planted(current) else current

        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch(
            "os.path.isjunction", fake_isjunction,
            create=True))
        stack.enter_context(mock.patch.object(
            os, "lstat", fake_lstat))
        return stack

    def test_windows_planted_junction_over_project(self):
        # A junction planted where the project
        # directory was, under Windows limits.  Its
        # lstat is a plain directory, so the victim
        # check alone refused it as a directory --
        # strict and non-strict alike -- and the
        # files were never restored.  A plain
        # (non-strict) entry now removes the junction
        # link itself (rmdir, in _unlink_bound only)
        # and recreates the directory and files, the
        # junction's target untouched; a protected
        # (strict) entry still refuses it exactly
        # like a planted symlink and leaves it
        # standing, target untouched.
        tmp = self.make_tmp()
        proj = os.path.join(tmp, "proj")
        victim = os.path.join(tmp, "victim")
        self.write(os.path.join(proj, "main.onx"),
                   self.MAIN)
        self.write(os.path.join(proj, "helper.onx"),
                   self.HELPER)
        self.write(os.path.join(victim, "main.onx"),
                   self.MAIN)
        victim_mtime = os.lstat(victim).st_mtime_ns
        with self.windows_capabilities():
            compiler = onyx.Compiler(
                self.MAIN, base_dir=proj)
            snapshot, stale = onyx._snapshot_sources(
                compiler, self.MAIN,
                os.path.join(proj, "main.onx"))
            self.assertEqual(stale, [])
            saved = os.path.join(tmp, "proj_saved")
            os.rename(proj, saved)
            with self.planted_junction(proj):
                changed, restored, failed = \
                    onyx._restore_snapshot(snapshot)
            self.assertEqual(
                sorted(_canon_paths(changed)),
                sorted(_canon_paths([
                    os.path.join(proj, "main.onx"),
                    os.path.join(proj, "helper.onx")])))
            self.assertEqual(
                sorted(_canon_paths(restored)),
                sorted(_canon_paths(changed)))
            self.assertEqual(failed, [])
            self.assertFalse(os.path.islink(proj))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(proj, "main.onx")),
                self.MAIN.encode("utf-8"))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(proj, "helper.onx")),
                self.HELPER.encode("utf-8"))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(victim, "main.onx")),
                self.MAIN.encode("utf-8"))
            self.assertFalse(os.path.exists(
                os.path.join(victim, "helper.onx")))
            self.assertEqual(
                os.lstat(victim).st_mtime_ns,
                victim_mtime)
            # Strict: the same planted junction at a
            # protected component's place refuses.
            strict_proj = os.path.join(
                tmp, "strict_proj")
            saved_st = os.lstat(saved)
            recorded_identity = (
                saved_st.st_dev, saved_st.st_ino,
                saved_st.st_mode & 0o7777,
                saved_st.st_ctime_ns,
                saved_st.st_mtime_ns,
                saved_st.st_atime_ns,
                saved_st.st_uid, saved_st.st_gid)
            tmp_st = os.lstat(tmp)
            with self.planted_junction(strict_proj):
                with self.assertRaises(OSError):
                    onyx._restore_component(
                        strict_proj, ("plain",), True,
                        is_final=False,
                        recorded_identity=
                        recorded_identity,
                        parent_identity=(
                            tmp_st.st_dev,
                            tmp_st.st_ino),
                        strict=True)
                self.assertTrue(
                    os.path.isdir(strict_proj))
            self.assertEqual(
                self.bytes_of(
                    os.path.join(victim, "main.onx")),
                self.MAIN.encode("utf-8"))
            self.assertFalse(os.path.exists(
                os.path.join(victim, "helper.onx")))
            self.assertEqual(
                os.lstat(victim).st_mtime_ns,
                victim_mtime)

    def test_partial_xattr_absence_blocks_restored(self):
        # listxattr present, getxattr absent: the
        # platform has xattrs this capture cannot
        # read, so they are unobservable and a changed
        # entry is never claimed restored, however
        # exact the bytes put back.  _platform_has_
        # xattrs once required both functions, marking
        # the component xattrs=None, unobservable=False
        # while _snapshot_xattrs returned (None, True)
        # for the same state -- a false restored claim
        # in partial absence.  (Where listxattr itself
        # is absent -- Windows -- xattrs/ADS are the
        # declared outside-identity limit instead; the
        # fake listxattr here keeps that case out.)
        import unittest.mock as mock
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        listxattr = getattr(os, "listxattr", None)
        if not callable(listxattr):
            listxattr = lambda *args, **kwargs: []
        with mock.patch.object(os, "listxattr",
                               listxattr, create=True), \
                mock.patch.object(os, "getxattr", None,
                                  create=True):
            self.assertTrue(onyx._platform_has_xattrs())
            self.assertEqual(
                onyx._snapshot_xattrs(main), (None, True))
            snapshot = self.snapshot(tmp)
            self.write(main, "junk")
            changed, restored, failed = \
                onyx._restore_snapshot(snapshot)
        self.assertEqual(_canon_paths(changed),
                         _canon_paths([main]))
        self.assertEqual(restored, [])
        self.assertEqual(_canon_paths(failed),
                         _canon_paths([main]))
        self.assertEqual(self.bytes_of(main),
                         self.MAIN.encode("utf-8"))

    def test_windows_readonly_junked_source_restored(self):
        # Mode repair with no os.fchmod: the read-only
        # retry and the metadata repair both bind to the
        # recorded inode through the handle form.
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        with self.windows_capabilities():
            snapshot = self.snapshot(tmp)
            recorded_mtime = os.lstat(main).st_mtime_ns
            self.write(main, "junk")
            os.chmod(main, 0o444)
            try:
                changed, restored, failed = \
                    onyx._restore_snapshot(snapshot)
            finally:
                os.chmod(main, 0o644)
            self.assertEqual(
                (_canon_paths(changed),
                 _canon_paths(restored), failed),
                (_canon_paths([main]),
                 _canon_paths([main]), []))
            self.assertEqual(self.bytes_of(main),
                             self.MAIN.encode("utf-8"))
            self.assertEqual(os.lstat(main).st_mtime_ns,
                             recorded_mtime)

    def test_windows_metadata_repair_refuses_victim(self):
        # Identity binding under Windows limits: a hard
        # link to an outside victim swapped onto the
        # path before repair is refused untouched, and a
        # symlink's own times repair through its handle
        # without touching the target.
        tmp = self.make_tmp()
        self.plain_project(tmp)
        main = os.path.join(tmp, "main.onx")
        victim = os.path.join(tmp, "victim.txt")
        self.write(victim, "victim\n")
        os.chmod(victim, 0o600)
        victim_stat = os.lstat(victim)
        link = os.path.join(tmp, "link.onx")
        self.link(main, link)
        with self.windows_capabilities():
            st = os.lstat(main)
            identity = (st.st_dev, st.st_ino,
                        st.st_mode & 0o7777,
                        st.st_ctime_ns, st.st_mtime_ns,
                        st.st_atime_ns, st.st_uid,
                        st.st_gid)
            os.unlink(main)
            try:
                os.link(victim, main)
            except OSError:
                self.skipTest(
                    "hardlinks not available here")
            with self.assertRaises(OSError):
                onyx._restore_metadata(
                    main, identity, None)
            self.assertEqual(self.bytes_of(victim),
                             b"victim\n")
            self.assertEqual(
                os.lstat(victim).st_mtime_ns,
                victim_stat.st_mtime_ns)
            self.assertEqual(
                os.lstat(victim).st_mode & 0o7777,
                victim_stat.st_mode & 0o7777)
            # Symlink times: repair the link itself.
            link_st = os.lstat(link)
            # Recorded times a second behind the link's
            # own: repair must move the link, not the
            # target (os.utime follow_symlinks=False is
            # itself unavailable on Windows, so the
            # tamper is spelled as the recorded state).
            link_identity = (
                link_st.st_dev, link_st.st_ino,
                link_st.st_mode & 0o7777,
                link_st.st_ctime_ns,
                link_st.st_mtime_ns - 1000000000,
                link_st.st_atime_ns - 1000000000,
                link_st.st_uid, link_st.st_gid)
            target_mtime = os.lstat(victim).st_mtime_ns
            onyx._restore_metadata(
                link, link_identity, None)
            self.assertEqual(
                os.lstat(link).st_mtime_ns,
                link_identity[4])
            self.assertEqual(
                os.lstat(victim).st_mtime_ns,
                target_mtime)

    def test_restore_message_matches_outcome(self):
        # Through run_embedded_tests with the runner replaced
        # by a tamper: the message claims "restored" only for
        # what re-verification proved, and names the rest.
        import contextlib
        import io
        import unittest.mock
        for tamper_helper in (False, True):
            with self.subTest(tamper_helper=tamper_helper):
                tmp = self.make_tmp()
                self.plain_project(tmp)
                main = os.path.join(tmp, "main.onx")
                helper = os.path.join(tmp, "helper.onx")
                compiler = onyx.Compiler(self.MAIN, base_dir=tmp)

                real_run = onyx._run_capped

                def fake_run(argv, **kwargs):
                    if not kwargs.get("marker_prefix"):
                        return real_run(argv, **kwargs)
                    os.unlink(main)
                    os.mkdir(main)
                    with open(os.path.join(main, "keep.txt"),
                              "wb") as f:
                        f.write(b"keep\n")
                    if tamper_helper:
                        with open(helper, "wb") as f:
                            f.write(b"junk")
                    return onyx._CappedResult(
                        b"", b"", 0, False, (),
                        list(range(len(compiler.test_names))),
                        {"stdout": 0, "stderr": 0})

                stderr = io.StringIO()
                with unittest.mock.patch.object(
                        onyx, "_run_capped", fake_run), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(stderr):
                    passed = onyx.run_embedded_tests(
                        compiler, self.MAIN, source_path=main)
                self.assertFalse(passed)
                message = stderr.getvalue()
                self.assertIn("source changed", message)
                if tamper_helper:
                    self.assertIn("restored to pre-test content:",
                                  message)
                    self.assertIn("could not be fully restored:",
                                  message)
                    self.assertEqual(self.bytes_of(helper),
                                     self.HELPER.encode("utf-8"))
                else:
                    self.assertIn("could not be restored", message)
                    self.assertNotIn("was restored", message)
                self.assertEqual(
                    self.bytes_of(os.path.join(main, "keep.txt")),
                    b"keep\n")


class TestReview6FifoAndOutputRedirect(unittest.TestCase):
    """Review 6 breaks: (1) a FIFO where a source/module/
    snapshot file was expected hung the compiler forever on
    a blocking open/read/write; (2) redirecting the output
    directory onto the project directory during the embedded
    tests made the artifact overwrite the source/module/UI
    source with rc=0, because the output clash was only
    checked before the tests.  Plus the Windows CI failure
    (run 52562073286): realpath/readlink extended-length
    spellings (\\\\?\\C:\\...) compared raw against plain
    C:\\... spellings of the same file.  Now only regular
    files are ever opened (type checked first, non-blocking
    open, fstat re-check), the output clash is re-checked at
    the actual write after the tests, and path comparison
    canonicalizes the extended prefix without hiding a
    genuinely different path."""

    HELPER = TestReview5SymlinkSnapshot.HELPER
    MAIN = TestReview5SymlinkSnapshot.MAIN
    UI = ('def next_count(n: int) -> int:\n'
          '    return n + 1\n'
          'test "next":\n'
          '    assert next_count(0) == 1\n'
          'ui App:\n'
          '    window title="T"\n'
          '    state count = 0\n'
          '    column padding=28 gap=16 align=center:\n'
          '        text f"count: {count}" size=40 weight=bold\n'
          '        button "go" on_click=increment\n'
          '    action increment:\n'
          '        count = next_count(count)\n')

    def make_tmp(self):
        return tempfile.mkdtemp(prefix="onyx-m3-r6-")

    def write(self, path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(content.encode("utf-8"))

    def bytes_of(self, path):
        with open(path, "rb") as f:
            return f.read()

    def link(self, target, path, directory=False):
        try:
            os.symlink(target, path, target_is_directory=directory)
        except OSError:
            self.skipTest("symlinks not available here")

    def fifo(self, path):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFOs not available here")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.mkfifo(path)

    def build_proc(self, tmp, source_path, output):
        # A timeout turns a regression hang into a failure
        # instead of a stuck suite.
        return _Proc(subprocess.run(
            [sys.executable, ONYX, "build", source_path,
             "-o", output, "--quiet"],
            capture_output=True, cwd=tmp, timeout=30))

    def deadline(self, fn, seconds=15):
        """Run fn() with a hard deadline where signals exist,
        so a blocking-open regression fails instead of
        hanging the whole suite."""
        try:
            import signal
        except ImportError:
            return fn()
        if not hasattr(signal, "setitimer"):
            return fn()

        def handler(signum, frame):
            raise TimeoutError("blocked on a non-regular file")

        old = signal.signal(signal.SIGALRM, handler)
        signal.setitimer(signal.ITIMER_REAL, seconds)
        try:
            return fn()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)

    def plain_project(self, tmp):
        self.write(os.path.join(tmp, "main.onx"), self.MAIN)
        self.write(os.path.join(tmp, "helper.onx"), self.HELPER)

    def snapshot(self, tmp, source=None, source_name="main.onx",
                 base_dir=None):
        source = self.MAIN if source is None else source
        compiler = onyx.Compiler(source,
                                 base_dir=base_dir or tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, source, os.path.join(tmp, source_name))
        self.assertEqual(stale, [])
        return snapshot

    # -- break 1: FIFO / non-regular source and module -----

    def test_source_fifo_rejected_not_hang(self):
        tmp = self.make_tmp()
        fifo = os.path.join(tmp, "main.onx")
        self.fifo(fifo)
        proc = self.build_proc(tmp, fifo,
                               os.path.join(tmp, "program"))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("not a regular file", proc.stderr)
        self.assertFalse(os.path.exists(
            os.path.join(tmp, "program")))
        # The FIFO itself is left alone.
        self.assertFalse(onyx._is_regular_file(fifo))
        self.assertTrue(os.path.lexists(fifo))

    def test_source_symlink_to_fifo_and_directory_rejected(self):
        tmp = self.make_tmp()
        fifo = os.path.join(tmp, "pipe.onx")
        self.fifo(fifo)
        link = os.path.join(tmp, "link.onx")
        self.link(fifo, link)
        for source in (link, tmp):
            with self.subTest(source=source):
                proc = self.build_proc(
                    tmp, source, os.path.join(tmp, "program"))
                self.assertNotEqual(proc.returncode, 0,
                                    proc.stdout)
                self.assertIn("not a regular file", proc.stderr)
        if os.path.exists("/dev/null"):
            proc = self.build_proc(tmp, "/dev/null",
                                   os.path.join(tmp, "program"))
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("not a regular file", proc.stderr)

    def test_module_fifo_variants_rejected(self):
        cases = ("local-fifo", "stdlib-shadow", "onyx-fifo",
                 "symlink-to-fifo", "directory")
        for case in cases:
            with self.subTest(case=case):
                tmp = self.make_tmp()
                if case == "stdlib-shadow":
                    main = ('import nums\n'
                            'test "clamp":\n'
                            '    assert nums.clamp(99, 0, 10) '
                            '== 10\n'
                            'def main():\n'
                            '    print(nums.clamp(99, 0, 10))\n')
                    self.write(os.path.join(tmp, "main.onx"),
                               main)
                    self.fifo(os.path.join(tmp, "nums.onx"))
                else:
                    self.write(os.path.join(tmp, "main.onx"),
                               self.MAIN)
                    if case == "local-fifo":
                        self.fifo(os.path.join(tmp, "helper.onx"))
                    elif case == "onyx-fifo":
                        self.write(os.path.join(tmp, "helper.onx"),
                                   self.HELPER)
                        self.fifo(os.path.join(tmp, "helper.onyx"))
                    elif case == "symlink-to-fifo":
                        pipe = os.path.join(tmp, "pipe.onx")
                        self.fifo(pipe)
                        self.link(pipe,
                                  os.path.join(tmp, "helper.onx"))
                    else:
                        os.mkdir(os.path.join(tmp, "helper.onx"))
                proc = self.build_proc(
                    tmp, os.path.join(tmp, "main.onx"),
                    os.path.join(tmp, "program"))
                self.assertNotEqual(proc.returncode, 0,
                                    proc.stdout)
                self.assertIn("not a regular file", proc.stderr)
                self.assertFalse(os.path.exists(
                    os.path.join(tmp, "program")))

    def test_snapshot_fifo_is_stale_not_hang(self):
        # Swapped for a FIFO between compile and snapshot:
        # explicit stale failure, FIFO untouched, no hang --
        # for the source and for an imported module.
        for victim in ("main.onx", "helper.onx"):
            with self.subTest(victim=victim):
                tmp = self.make_tmp()
                self.plain_project(tmp)
                compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
                path = os.path.join(tmp, victim)
                os.unlink(path)
                self.fifo(path)
                _snapshot, stale = self.deadline(
                    lambda: onyx._snapshot_sources(
                        compiler, self.MAIN,
                        os.path.join(tmp, "main.onx")))
                self.assertEqual(
                    _canon_paths(stale),
                    _canon_paths([path]))
                self.assertTrue(os.path.lexists(path))
                self.assertFalse(onyx._is_regular_file(path))

    def test_restore_fifo_source_and_module(self):
        for victim, content in (("main.onx", self.MAIN),
                                ("helper.onx", self.HELPER)):
            with self.subTest(victim=victim):
                tmp = self.make_tmp()
                self.plain_project(tmp)
                snapshot = self.snapshot(tmp)
                path = os.path.join(tmp, victim)
                os.unlink(path)
                self.fifo(path)
                changed, restored, failed = self.deadline(
                    lambda: onyx._restore_snapshot(snapshot))
                self.assertEqual(_canon_paths(changed),
                                 _canon_paths([path]))
                self.assertEqual(_canon_paths(restored),
                                 _canon_paths([path]))
                self.assertEqual(failed, [])
                self.assertTrue(onyx._is_regular_file(path))
                self.assertEqual(self.bytes_of(path),
                                 content.encode("utf-8"))

    def test_restore_fifo_through_symlinks_and_ui(self):
        # Real file behind a source symlink replaced by FIFO.
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "main.onx")
        link = os.path.join(tmp, "link.onx")
        self.write(real, self.MAIN)
        self.write(os.path.join(tmp, "real", "helper.onx"),
                   self.HELPER)
        self.link(real, link)
        self.link(os.path.join(tmp, "real", "helper.onx"),
                  os.path.join(tmp, "helper.onx"))
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN, link)
        self.assertEqual(stale, [])
        os.unlink(real)
        self.fifo(real)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual(_canon_paths(restored),
                         _canon_paths([link]))
        self.assertEqual(failed, [])
        self.assertEqual(self.bytes_of(real),
                         self.MAIN.encode("utf-8"))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(_canon_path(os.readlink(link)),
                         _canon_path(real))
        # Module behind a symlink, same pattern.
        tmp = self.make_tmp()
        impl = os.path.join(tmp, "real", "helper_impl.onx")
        self.write(os.path.join(tmp, "main.onx"), self.MAIN)
        self.write(impl, self.HELPER)
        self.link(impl, os.path.join(tmp, "helper.onx"))
        snapshot = self.snapshot(tmp)
        os.unlink(impl)
        self.fifo(impl)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual(_canon_paths(restored),
                         _canon_paths(changed))
        self.assertEqual(failed, [])
        self.assertEqual(self.bytes_of(impl),
                         self.HELPER.encode("utf-8"))
        self.assertTrue(os.path.islink(
            os.path.join(tmp, "helper.onx")))
        # UI source replaced by a FIFO during the run.
        tmp = self.make_tmp()
        app = os.path.join(tmp, "app.onx")
        self.write(app, self.UI)
        compiler = onyx.Compiler(self.UI, base_dir=tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.UI, app)
        self.assertEqual(stale, [])
        os.unlink(app)
        self.fifo(app)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual((_canon_paths(changed),
                          _canon_paths(restored), failed),
                         (_canon_paths([app]),
                          _canon_paths([app]), []))
        self.assertEqual(self.bytes_of(app),
                         self.UI.encode("utf-8"))

    def test_restore_fifo_parent_directory(self):
        # The whole project directory replaced by a FIFO, and
        # a directory symlink replaced by a FIFO: both are
        # undone without opening the pipe.
        tmp = self.make_tmp()
        proj = os.path.join(tmp, "proj")
        self.write(os.path.join(proj, "main.onx"), self.MAIN)
        self.write(os.path.join(proj, "helper.onx"), self.HELPER)
        compiler = onyx.Compiler(self.MAIN, base_dir=proj)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN, os.path.join(proj, "main.onx"))
        self.assertEqual(stale, [])
        os.rename(proj, os.path.join(tmp, "proj_saved"))
        self.fifo(proj)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual(sorted(_canon_paths(restored)),
                         sorted(_canon_paths(changed)))
        self.assertEqual(failed, [])
        self.assertTrue(os.path.isdir(proj))
        self.assertFalse(os.path.islink(proj))
        self.assertEqual(
            self.bytes_of(os.path.join(proj, "main.onx")),
            self.MAIN.encode("utf-8"))
        self.assertEqual(
            self.bytes_of(os.path.join(proj, "helper.onx")),
            self.HELPER.encode("utf-8"))
        # Directory symlink replaced by a FIFO.
        tmp = self.make_tmp()
        realdir = os.path.join(tmp, "realdir")
        linkdir = os.path.join(tmp, "linkdir")
        self.write(os.path.join(realdir, "main.onx"), self.MAIN)
        self.write(os.path.join(realdir, "helper.onx"),
                   self.HELPER)
        self.link(realdir, linkdir, directory=True)
        compiler = onyx.Compiler(self.MAIN, base_dir=linkdir)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN,
            os.path.join(linkdir, "main.onx"))
        self.assertEqual(stale, [])
        os.unlink(linkdir)
        self.fifo(linkdir)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual(_canon_paths(restored),
                         _canon_paths(changed))
        self.assertEqual(failed, [])
        self.assertTrue(os.path.islink(linkdir))
        self.assertEqual(_canon_path(os.readlink(linkdir)),
                         _canon_path(realdir))
        self.assertEqual(
            self.bytes_of(os.path.join(realdir, "main.onx")),
            self.MAIN.encode("utf-8"))

    def test_output_fifo_refused(self):
        tmp = self.make_tmp()
        self.plain_project(tmp)
        fifo = os.path.join(tmp, "program")
        self.fifo(fifo)
        proc = self.build_proc(tmp, os.path.join(tmp, "main.onx"),
                               fifo)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("not a regular file", proc.stderr)
        self.assertTrue(os.path.lexists(fifo))
        self.assertFalse(onyx._is_regular_file(fifo))
        self.assertEqual(
            self.bytes_of(os.path.join(tmp, "helper.onx")),
            self.HELPER.encode("utf-8"))
        # Default output name occupied by a FIFO: same refusal.
        tmp = self.make_tmp()
        self.plain_project(tmp)
        self.fifo(os.path.join(tmp, "main"))
        proc = _Proc(subprocess.run(
            [sys.executable, ONYX, "build", "main.onx",
             "--quiet"], capture_output=True, cwd=tmp,
            timeout=30))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("not a regular file", proc.stderr)
        self.assertTrue(os.path.lexists(
            os.path.join(tmp, "main")))

    # -- Windows extended-length path normalization --------

    def test_canonical_windows_paths(self):
        canon = onyx._canonical_path
        self.assertEqual(canon("\\\\?\\C:\\proj\\main.onx"),
                         "C:\\proj\\main.onx")
        self.assertEqual(canon("\\\\?\\UNC\\srv\\share\\main.onx"),
                         "\\\\srv\\share\\main.onx")
        self.assertEqual(canon("C:\\proj\\main.onx"),
                         "C:\\proj\\main.onx")
        self.assertEqual(canon("real/main.onx"), "real/main.onx")
        # A volume path is not a drive path: stripping would
        # change what it names, so it is left alone.
        volume = "\\\\?\\Volume{abc}\\main.onx"
        self.assertEqual(canon(volume), volume)
        # Keys unify spelling (and, under Windows normcase,
        # case) without hiding a genuinely different file.
        import unittest.mock
        with unittest.mock.patch.object(
                onyx.os.path, "normcase", ntpath.normcase):
            self.assertEqual(
                onyx._path_key("\\\\?\\C:\\PROJ\\HELPER.ONX"),
                onyx._path_key("C:\\proj\\helper.onx"))
            self.assertNotEqual(
                onyx._path_key("\\\\?\\C:\\proj\\helper.onx"),
                onyx._path_key("C:\\proj\\other.onx"))
            self.assertEqual(
                onyx._path_key("\\\\?\\UNC\\srv\\share\\a.onx"),
                onyx._path_key("\\\\srv\\share\\a.onx"))
        # Link-state equality follows the same rule; a real
        # retarget still differs.
        self.assertTrue(onyx._link_states_equal(
            ("link", "\\\\?\\C:\\proj\\main.onx"),
            ("link", "C:\\proj\\main.onx")))
        self.assertFalse(onyx._link_states_equal(
            ("link", "\\\\?\\C:\\proj\\main.onx"),
            ("link", "C:\\proj\\other.onx")))
        self.assertFalse(onyx._link_states_equal(
            ("link", "C:\\proj\\main.onx"), ("plain",)))
        # Snapshot display paths never carry the prefix, even
        # where realpath returns it (Windows).
        tmp = self.make_tmp()
        self.plain_project(tmp)
        snapshot = self.snapshot(tmp)
        for entry in snapshot:
            self.assertFalse(
                entry["display"].startswith("\\\\?\\"),
                entry["display"])
        if sys.platform == "win32":
            real = os.path.join(tmp, "helper.onx")
            self.assertTrue(onyx._same_path("\\\\?\\" + real,
                                            real))
            self.assertFalse(onyx._same_path(
                "\\\\?\\" + real,
                os.path.join(tmp, "main.onx")))


    # -- break 2: output directory redirected during tests -

    def tamper_build(self, main_path, output, tamper,
                     n_tests=None):
        """cmd_build with tamper() run during the test phase.

        With n_tests, the real snapshot/restore wraps a fake
        runner (the tamper happens while tests run); without,
        run_embedded_tests itself is replaced by the tamper
        (the vulnerable window is the same: between the
        pre-test clash check and the artifact write)."""
        import contextlib
        import io
        import unittest.mock
        stderr = io.StringIO()
        if n_tests is None:
            def fake_tests(compiler, source, quiet=False,
                           source_path=None):
                tamper()
                return True
            patcher = unittest.mock.patch.object(
                onyx, "run_embedded_tests", fake_tests)
        else:
            real_run = onyx._run_capped

            def fake_run(argv, **kwargs):
                if not kwargs.get("marker_prefix"):
                    return real_run(argv, **kwargs)
                tamper()
                return onyx._CappedResult(
                    b"", b"", 0, False, (),
                    list(range(n_tests)),
                    {"stdout": 0, "stderr": 0})
            patcher = unittest.mock.patch.object(
                onyx, "_run_capped", fake_run)
        with patcher, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            rc = onyx.cmd_build(main_path, output, quiet=True)
        return rc, stderr.getvalue()

    def redirect_setup(self, tmp, files, main_rel="proj/main.onx",
                       out_rel="out/helper.onx"):
        for rel, content in files.items():
            self.write(os.path.join(tmp, rel), content)
        os.makedirs(os.path.join(tmp, "out"), exist_ok=True)
        return (os.path.join(tmp, main_rel),
                os.path.join(tmp, out_rel))

    def replace_dir_with_link(self, path, target):
        import shutil
        if os.path.islink(path):
            os.unlink(path)
        elif os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.unlink(path)
        self.link(target, path, directory=True)

    def test_output_dir_redirected_native_module(self):
        # The review break itself, through the real
        # snapshot/restore around the runner.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(tmp, {
            "proj/main.onx": self.MAIN,
            "proj/helper.onx": self.HELPER})
        proj = os.path.join(tmp, "proj")
        rc, stderr = self.tamper_build(
            main, out,
            lambda: self.replace_dir_with_link(
                os.path.join(tmp, "out"), proj),
            n_tests=2)
        self.assertEqual(rc, 1, stderr)
        self.assertIn("imported module", stderr)
        self.assertEqual(self.bytes_of(
            os.path.join(proj, "helper.onx")),
            self.HELPER.encode("utf-8"))
        self.assertEqual(self.bytes_of(main),
                         self.MAIN.encode("utf-8"))
        self.assertEqual(
            [n for n in os.listdir(proj)
             if n.startswith(".onx-")], [])

    def test_output_dir_redirected_ui_source(self):
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/app.onx": self.UI},
            main_rel="proj/app.onx", out_rel="out/app.onx")
        proj = os.path.join(tmp, "proj")
        rc, stderr = self.tamper_build(
            main, out,
            lambda: self.replace_dir_with_link(
                os.path.join(tmp, "out"), proj),
            n_tests=1)
        self.assertEqual(rc, 1, stderr)
        self.assertIn("source file", stderr)
        self.assertEqual(self.bytes_of(main),
                         self.UI.encode("utf-8"))
        self.assertEqual(
            [n for n in os.listdir(proj)
             if n.startswith(".onx-")], [])

    def test_output_redirect_variants_refused(self):
        # Source, transitive module, stdlib module, deeper
        # parent chain, retargeted directory symlink, and
        # the Windows case spelling -- each refused at write
        # time with the victim byte-identical.
        deep_helper = ('import deep\n'
                       'def value() -> int:\n'
                       '    return deep.value()\n')
        nums_main = ('import nums\n'
                     'test "clamp":\n'
                     '    assert nums.clamp(99, 0, 10) == 10\n'
                     'def main():\n'
                     '    print(nums.clamp(99, 0, 10))\n')
        cases = [
            ("source", {"proj/main.onx": self.MAIN,
                        "proj/helper.onx": self.HELPER},
             "proj/main.onx", "out/main.onx", "proj",
             "proj/main.onx", self.MAIN),
            ("transitive", {"proj/main.onx": self.MAIN,
                            "proj/helper.onx": deep_helper,
                            "proj/deep.onx": self.HELPER},
             "proj/main.onx", "out/deep.onx", "proj",
             "proj/deep.onx", self.HELPER),
            ("stdlib", {"proj/main.onx": nums_main},
             "proj/main.onx", "out/nums.onx", None,
             os.path.join(ROOT, "stdlib", "nums.onx"), None),
            ("deeper", {"proj/sub/main.onx": self.MAIN,
                        "proj/sub/helper.onx": self.HELPER},
             "proj/sub/main.onx", "out/sub/helper.onx", "proj",
             "proj/sub/helper.onx", self.HELPER),
        ]
        for name, files, main_rel, out_rel, target_rel, \
                victim_rel, victim_content in cases:
            with self.subTest(case=name):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, files, main_rel, out_rel)
                if name == "deeper":
                    os.makedirs(os.path.join(tmp, "out", "sub"),
                                exist_ok=True)
                target = os.path.join(ROOT, "stdlib") \
                    if target_rel is None \
                    else os.path.join(tmp, target_rel)
                victim = victim_rel if os.path.isabs(victim_rel) \
                    else os.path.join(tmp, victim_rel)
                before = self.bytes_of(victim)
                rc, stderr = self.tamper_build(
                    main, out,
                    lambda: self.replace_dir_with_link(
                        os.path.join(tmp, "out"), target))
                self.assertEqual(rc, 1, stderr)
                self.assertIn("itself", stderr)
                self.assertEqual(self.bytes_of(victim), before)
        # Directory symlink originally pointing at a safe
        # directory, retargeted onto the project.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(tmp, {
            "proj/main.onx": self.MAIN,
            "proj/helper.onx": self.HELPER})
        safe = os.path.join(tmp, "safe")
        os.makedirs(safe)
        import shutil
        shutil.rmtree(os.path.join(tmp, "out"))
        self.link(safe, os.path.join(tmp, "out"),
                  directory=True)
        rc, stderr = self.tamper_build(
            main, out,
            lambda: self.replace_dir_with_link(
                os.path.join(tmp, "out"),
                os.path.join(tmp, "proj")))
        self.assertEqual(rc, 1, stderr)
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "proj", "helper.onx")),
            self.HELPER.encode("utf-8"))
        # Windows case spelling at write time (normcase
        # simulated on any platform; real on Windows).
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/main.onx": self.MAIN,
                  "proj/helper.onx": self.HELPER},
            out_rel="out/HELPER.ONX")
        import unittest.mock
        with unittest.mock.patch.object(
                onyx.os.path, "normcase", ntpath.normcase):
            rc, stderr = self.tamper_build(
                main, out,
                lambda: self.replace_dir_with_link(
                    os.path.join(tmp, "out"),
                    os.path.join(tmp, "proj")))
        self.assertEqual(rc, 1, stderr)
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "proj", "helper.onx")),
            self.HELPER.encode("utf-8"))

    def test_output_redirect_safe_control_and_no_tests(self):
        # Redirection to a genuinely safe directory still
        # builds: the guard refuses destruction, not change.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(tmp, {
            "proj/main.onx": self.MAIN,
            "proj/helper.onx": self.HELPER})
        safe = os.path.join(tmp, "safe")
        os.makedirs(safe)
        rc, stderr = self.tamper_build(
            main, out,
            lambda: self.replace_dir_with_link(
                os.path.join(tmp, "out"), safe))
        self.assertEqual(rc, 0, stderr)
        artifact = os.path.join(safe, "helper.onx")
        self.assertTrue(onyx._is_regular_file(artifact))
        run = _Proc(subprocess.run([artifact],
                                   capture_output=True,
                                   timeout=30))
        self.assertEqual(run.stdout, "1\n")
        self.assertEqual(
            [n for n in os.listdir(safe)
             if n.startswith(".onx-")], [])
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "proj", "helper.onx")),
            self.HELPER.encode("utf-8"))
        # A file with no embedded tests goes through the same
        # write-time check (native and UI).
        for name, content, main_rel, out_rel in (
                ("native", 'def main():\n    print(1)\n',
                 "proj/main.onx", "out/main.onx"),
                ("ui", self.UI.replace(
                    'test "next":\n'
                    '    assert next_count(0) == 1\n', ""),
                 "proj/app.onx", "out/app.onx")):
            with self.subTest(case=name):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {main_rel: content}, main_rel, out_rel)
                rc, stderr = self.tamper_build(
                    main, out,
                    lambda: self.replace_dir_with_link(
                        os.path.join(tmp, "out"),
                        os.path.join(tmp, "proj")))
                self.assertEqual(rc, 1, stderr)
                self.assertIn("source file", stderr)
                self.assertEqual(self.bytes_of(main),
                                 content.encode("utf-8"))

    def test_output_tamper_variants_refused(self):
        # Output directory deleted / replaced by a FIFO, and
        # the output file itself planted as FIFO, symlink to
        # a module, or hardlink to a module during the tests.
        import shutil

        def delete_out(tmp):
            shutil.rmtree(os.path.join(tmp, "out"))

        def fifo_out(tmp):
            shutil.rmtree(os.path.join(tmp, "out"))
            self.fifo(os.path.join(tmp, "out"))

        def fifo_output(tmp):
            self.fifo(os.path.join(tmp, "out", "program"))

        def link_output(tmp):
            self.link(os.path.join(tmp, "proj", "helper.onx"),
                      os.path.join(tmp, "out", "program"))

        def hardlink_output(tmp):
            try:
                os.link(os.path.join(tmp, "proj", "helper.onx"),
                        os.path.join(tmp, "out", "program"))
            except OSError:
                self.skipTest("hardlinks not available here")

        cases = [("deleted-dir", delete_out, "output directory"),
                 ("fifo-dir", fifo_out, "output directory"),
                 ("fifo-output", fifo_output,
                  "not a regular file"),
                 ("symlink-output", link_output,
                  "imported module"),
                 ("hardlink-output", hardlink_output,
                  "imported module")]
        for name, tamper, needle in cases:
            with self.subTest(case=name):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {"proj/main.onx": self.MAIN,
                          "proj/helper.onx": self.HELPER},
                    out_rel="out/program")
                rc, stderr = self.deadline(
                    lambda: self.tamper_build(
                        main, out, lambda: tamper(tmp)))
                self.assertEqual(rc, 1, stderr)
                self.assertIn(needle, stderr)
                self.assertEqual(self.bytes_of(
                    os.path.join(tmp, "proj", "helper.onx")),
                    self.HELPER.encode("utf-8"))
                self.assertEqual(self.bytes_of(main),
                                 self.MAIN.encode("utf-8"))


    def test_fifo_link_replaced_socket_and_broken_links(self):
        # The symlink itself replaced by a FIFO (real file
        # intact): link recreated, real bytes untouched.
        tmp = self.make_tmp()
        real = os.path.join(tmp, "real", "main.onx")
        link = os.path.join(tmp, "link.onx")
        self.write(real, self.MAIN)
        self.write(os.path.join(tmp, "real", "helper.onx"),
                   self.HELPER)
        self.link(real, link)
        self.link(os.path.join(tmp, "real", "helper.onx"),
                  os.path.join(tmp, "helper.onx"))
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        snapshot, stale = onyx._snapshot_sources(
            compiler, self.MAIN, link)
        self.assertEqual(stale, [])
        os.unlink(link)
        self.fifo(link)
        changed, restored, failed = self.deadline(
            lambda: onyx._restore_snapshot(snapshot))
        self.assertEqual(_canon_paths(restored),
                         _canon_paths([link]))
        self.assertEqual(failed, [])
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.bytes_of(real),
                         self.MAIN.encode("utf-8"))
        # A unix socket where the source was: same undo.
        try:
            import socket
        except ImportError:
            socket = None
        if socket is not None and hasattr(socket, "AF_UNIX"):
            tmp = self.make_tmp()
            self.plain_project(tmp)
            snapshot = self.snapshot(tmp)
            main = os.path.join(tmp, "main.onx")
            os.unlink(main)
            sock = socket.socket(socket.AF_UNIX)
            try:
                sock.bind(main)
                changed, restored, failed = self.deadline(
                    lambda: onyx._restore_snapshot(snapshot))
            finally:
                sock.close()
            self.assertEqual(_canon_paths(restored),
                             _canon_paths([main]))
            self.assertEqual(failed, [])
            self.assertEqual(self.bytes_of(main),
                             self.MAIN.encode("utf-8"))
        # Broken symlinks as source and as module: explicit
        # not-a-regular-file, no fall-through, no hang.
        tmp = self.make_tmp()
        broken = os.path.join(tmp, "broken.onx")
        self.link(os.path.join(tmp, "missing.onx"), broken)
        proc = self.build_proc(tmp, broken,
                               os.path.join(tmp, "program"))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("not a regular file", proc.stderr)
        tmp = self.make_tmp()
        self.write(os.path.join(tmp, "main.onx"), self.MAIN)
        self.link(os.path.join(tmp, "missing.onx"),
                  os.path.join(tmp, "helper.onx"))
        proc = self.build_proc(tmp, os.path.join(tmp, "main.onx"),
                               os.path.join(tmp, "program"))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("not a regular file", proc.stderr)
        # The low-level helpers themselves never block.
        tmp = self.make_tmp()
        fifo = os.path.join(tmp, "pipe")
        self.fifo(fifo)
        self.assertIsNone(self.deadline(
            lambda: onyx._read_regular_bytes(fifo)))
        with self.assertRaises(OSError):
            self.deadline(
                lambda: onyx._write_restored_bytes(fifo, b"x"))
        self.assertTrue(os.path.lexists(fifo))

    def test_fifo_during_runner_and_stale_integration(self):
        # Through run_embedded_tests: a FIFO swapped in for
        # the source/module during the run is restored and
        # the build fails explicitly; a FIFO already there at
        # snapshot time is stale and left untouched.
        for victim, content in (("main.onx", self.MAIN),
                                ("helper.onx", self.HELPER)):
            with self.subTest(victim=victim):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {"proj/main.onx": self.MAIN,
                          "proj/helper.onx": self.HELPER},
                    out_rel="out/program")

                def tamper(victim=victim):
                    path = os.path.join(tmp, "proj", victim)
                    os.unlink(path)
                    self.fifo(path)

                rc, stderr = self.deadline(
                    lambda: self.tamper_build(
                        main, out, tamper, n_tests=2))
                self.assertEqual(rc, 1, stderr)
                self.assertIn("source changed", stderr)
                self.assertIn("was restored", stderr)
                self.assertEqual(self.bytes_of(
                    os.path.join(tmp, "proj", victim)),
                    content.encode("utf-8"))
                self.assertFalse(os.path.exists(out))
        import contextlib
        import io
        tmp = self.make_tmp()
        self.plain_project(tmp)
        compiler = onyx.Compiler(self.MAIN, base_dir=tmp)
        main = os.path.join(tmp, "main.onx")
        os.unlink(main)
        self.fifo(main)
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            passed = self.deadline(
                lambda: onyx.run_embedded_tests(
                    compiler, self.MAIN, source_path=main))
        self.assertFalse(passed)
        self.assertIn("source changed", stderr.getvalue())
        self.assertTrue(os.path.lexists(main))
        self.assertFalse(onyx._is_regular_file(main))

    def test_output_moved_source_or_module_refused(self):
        # The source/module file itself moved onto the output
        # path: path checks alone miss it (the original path
        # is missing), the recorded inode catches it.
        for name, victim_rel, content in (
                ("module", "proj/helper.onx", self.HELPER),
                ("source", "proj/main.onx", self.MAIN)):
            with self.subTest(case=name):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {"proj/main.onx": self.MAIN,
                          "proj/helper.onx": self.HELPER},
                    out_rel="out/program")
                victim = os.path.join(tmp, victim_rel)
                rc, stderr = self.tamper_build(
                    main, out, lambda: os.rename(victim, out))
                self.assertEqual(rc, 1, stderr)
                self.assertIn("itself", stderr)
                self.assertEqual(self.bytes_of(out),
                                 content.encode("utf-8"))
        # UI source moved onto the output path.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/app.onx": self.UI},
            main_rel="proj/app.onx", out_rel="out/app.html")
        rc, stderr = self.tamper_build(
            main, out, lambda: os.rename(main, out))
        self.assertEqual(rc, 1, stderr)
        self.assertEqual(self.bytes_of(out),
                         self.UI.encode("utf-8"))

    def test_redirect_or_move_during_rustc_refused(self):
        # Tamper after the pre-write check, while rustc runs:
        # the check immediately before the final replace is
        # the one that must catch it.
        import contextlib
        import io
        import unittest.mock
        for name in ("redirect", "move-module"):
            with self.subTest(case=name):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {"proj/main.onx": self.MAIN,
                          "proj/helper.onx": self.HELPER},
                    out_rel="out/helper.onx"
                    if name == "redirect" else "out/program")
                real_rustc = onyx.rustc_build
                done = []

                def fake_rustc(rust, output_path,
                               overflow_checks=True):
                    if not done:
                        done.append(True)
                        if name == "redirect":
                            self.replace_dir_with_link(
                                os.path.join(tmp, "out"),
                                os.path.join(tmp, "proj"))
                        else:
                            os.rename(
                                os.path.join(tmp, "proj",
                                             "helper.onx"),
                                out)
                    return real_rustc(rust, output_path,
                                      overflow_checks)

                stderr = io.StringIO()
                with unittest.mock.patch.object(
                        onyx, "run_embedded_tests",
                        lambda *a, **k: True), \
                        unittest.mock.patch.object(
                            onyx, "rustc_build", fake_rustc), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(stderr):
                    rc = onyx.cmd_build(main, out, quiet=True)
                self.assertEqual(rc, 1, stderr.getvalue())
                self.assertIn("itself", stderr.getvalue())
                victim = os.path.join(tmp, "proj", "helper.onx")
                if name == "redirect":
                    self.assertEqual(self.bytes_of(victim),
                                     self.HELPER.encode("utf-8"))
                    self.assertEqual(
                        [n for n in os.listdir(
                            os.path.join(tmp, "proj"))
                         if n.startswith(".onx-")], [])
                else:
                    self.assertEqual(self.bytes_of(out),
                                     self.HELPER.encode("utf-8"))
                    self.assertEqual(
                        [n for n in os.listdir(
                            os.path.join(tmp, "out"))
                         if n.startswith(".onx-")], [])

    def test_linker_companions_never_left_behind(self):
        # Windows CI run 52568373294: the MSVC linker dropped
        # .onx-out-<tmp>.pdb beside the temp .exe, and the
        # refusal cleanup removed only the temp itself, so
        # the .pdb stayed in the project.  The fix links in a
        # private temp directory and installs only the
        # binary, so companions never land beside the
        # destination at all.
        #
        # Simulation note (CI run 52572246687): companions
        # are linker *output*, so the fake below creates them
        # after the real rustc returns, not before.  Planting
        # an invalid .pdb before the real linker runs -- the
        # previous simulation -- is something a real linker
        # never does to itself in its fresh output directory,
        # and on Windows it fails the build outright
        # (LNK1201: the linker tries to write into the
        # corrupt pre-existing .pdb).  That planted-at-the-
        # destination case is realistic, though, and is
        # covered separately below: invalid companions beside
        # the final output must neither fail the build nor be
        # overwritten or deleted.
        #
        # Simulate the linker companions (.pdb/.exp/.lib/
        # .ilk/.iobj/.ipdb/.dwp/.manifest + a .dSYM
        # directory) on every platform: success, refusal
        # (redirect and move), rustc failure, output
        # overflow, and an exception out of rustc_build must
        # all leave no companion and no temp behind -- and a
        # same-named file that pre-existed untouched must
        # survive.
        import contextlib
        import io
        import unittest.mock
        real_run = onyx._run_capped
        rustc_outputs = []

        def make_companions(rustc_output):
            stem = rustc_output[:-4] \
                if rustc_output.lower().endswith(".exe") \
                else rustc_output
            for ext in (".pdb", ".exp", ".lib", ".ilk",
                        ".iobj", ".ipdb", ".dwp", ".manifest"):
                with open(stem + ext, "wb") as f:
                    f.write(b"linker companion")
            with open(rustc_output + ".manifest", "wb") as f:
                f.write(b"linker companion")
            dsym = rustc_output + ".dSYM"
            os.makedirs(dsym, exist_ok=True)
            with open(os.path.join(dsym, "debug"), "wb") as f:
                f.write(b"linker companion")

        def fake_run(mode, tamper=None):
            def run(argv, **kwargs):
                if kwargs.get("marker_prefix") \
                        or "-o" not in argv:
                    return real_run(argv, **kwargs)
                rustc_output = argv[argv.index("-o") + 1]
                rustc_outputs.append(rustc_output)
                if tamper is not None:
                    tamper()
                if mode == "failure":
                    make_companions(rustc_output)
                    with open(rustc_output, "wb") as f:
                        f.write(b"partial binary")
                    return onyx._CappedResult(
                        b"", b"boom", 1, False, (),
                        [], {"stdout": 0, "stderr": 4})
                if mode == "overflow":
                    make_companions(rustc_output)
                    return onyx._CappedResult(
                        b"", b"flood", 1, False, ("stderr",),
                        [], {"stdout": 0, "stderr": 5})
                result = real_run(argv, **kwargs)
                # Companions are what the linker leaves
                # behind, so they appear only now.
                make_companions(rustc_output)
                return result
            return run

        def build(main, out, run):
            stderr = io.StringIO()
            with unittest.mock.patch.object(
                    onyx, "run_embedded_tests",
                    lambda *a, **k: True), \
                    unittest.mock.patch.object(
                        onyx, "_run_capped", run), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(stderr):
                rc = onyx.cmd_build(main, out, quiet=True)
            return rc, stderr.getvalue()

        def listing(tmp, rel):
            return sorted(os.listdir(os.path.join(tmp, rel)))

        # Refusal: output dir redirected onto the project
        # during rustc; the project must end up exactly as it
        # was (companions were in the private build dir, the
        # installed temp is swept by the refusal).
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/main.onx": self.MAIN,
                  "proj/helper.onx": self.HELPER},
            out_rel="out/helper.onx")
        rc, stderr = build(main, out, fake_run(
            "success",
            tamper=lambda: self.replace_dir_with_link(
                os.path.join(tmp, "out"),
                os.path.join(tmp, "proj"))))
        self.assertEqual(rc, 1, stderr)
        self.assertIn("itself", stderr)
        self.assertEqual(listing(tmp, "proj"),
                         ["helper.onx", "main.onx"])
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "proj", "helper.onx")),
            self.HELPER.encode("utf-8"))

        # Refusal: module moved onto the output during rustc;
        # no companion or temp in the output dir, the moved
        # module itself stays.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/main.onx": self.MAIN,
                  "proj/helper.onx": self.HELPER},
            out_rel="out/program")
        rc, stderr = build(main, out, fake_run(
            "success",
            tamper=lambda: os.rename(
                os.path.join(tmp, "proj", "helper.onx"), out)))
        self.assertEqual(rc, 1, stderr)
        self.assertEqual(listing(tmp, "out"), ["program"])
        self.assertEqual(self.bytes_of(out),
                         self.HELPER.encode("utf-8"))

        # Success with invalid companions already beside the
        # final output (the planted/user case that failed
        # LNK1201 on Windows): the build succeeds, only the
        # artifact is added, and every pre-existing companion
        # -- .pdb/.ilk/... files and a .dSYM directory -- is
        # byte-for-byte untouched.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/main.onx": self.MAIN,
                  "proj/helper.onx": self.HELPER},
            out_rel="out/program")
        planted = []
        for ext in (".pdb", ".exp", ".lib", ".ilk", ".iobj",
                    ".ipdb", ".dwp", ".manifest"):
            name = "program" + ext
            self.write(os.path.join(tmp, "out", name),
                       "user " + ext)
            planted.append(name)
        self.write(os.path.join(tmp, "out",
                                "program.exe.manifest"),
                   "user manifest")
        planted.append("program.exe.manifest")
        os.makedirs(os.path.join(tmp, "out", "program.dSYM"))
        self.write(os.path.join(tmp, "out", "program.dSYM",
                                "debug"),
                   "user dsym")
        planted.append("program.dSYM")
        rc, stderr = build(main, out, fake_run("success"))
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(listing(tmp, "out"),
                         sorted(planted + ["program"]))
        for ext in (".pdb", ".exp", ".lib", ".ilk", ".iobj",
                    ".ipdb", ".dwp", ".manifest"):
            self.assertEqual(self.bytes_of(
                os.path.join(tmp, "out", "program" + ext)),
                ("user " + ext).encode("utf-8"))
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "out", "program.dSYM",
                         "debug")), b"user dsym")
        self.assertEqual(listing(tmp, "proj"),
                         ["helper.onx", "main.onx"])

        # rustc failure and output overflow: explicit error,
        # no partial binary, no companion, no temp.
        for mode in ("failure", "overflow"):
            with self.subTest(mode=mode):
                tmp = self.make_tmp()
                main, out = self.redirect_setup(
                    tmp, {"proj/main.onx": self.MAIN,
                          "proj/helper.onx": self.HELPER},
                    out_rel="out/program")
                with self.assertRaises(onyx.OnyxError):
                    build(main, out, fake_run(mode))
                self.assertEqual(listing(tmp, "out"), [])
                self.assertEqual(listing(tmp, "proj"),
                                 ["helper.onx", "main.onx"])

        # An exception out of rustc_build itself (companions
        # already created) still cleans the temp namespace.
        tmp = self.make_tmp()
        main, out = self.redirect_setup(
            tmp, {"proj/main.onx": self.MAIN,
                  "proj/helper.onx": self.HELPER},
            out_rel="out/program")

        def exploding_rustc(rust, output_path,
                            overflow_checks=True):
            make_companions(output_path + ".exe")
            with open(output_path + ".exe", "wb") as f:
                f.write(b"intermediate")
            raise RuntimeError("simulated rustc crash")

        with unittest.mock.patch.object(
                onyx, "run_embedded_tests",
                lambda *a, **k: True), \
                unittest.mock.patch.object(
                    onyx, "rustc_build", exploding_rustc), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(RuntimeError):
                onyx.cmd_build(main, out, quiet=True)
        self.assertEqual(listing(tmp, "out"), [])

        # rustc_build directly, Windows-style .exe output,
        # with invalid companions already beside it: success,
        # and the pre-existing .pdb/.ilk are preserved
        # byte-for-byte (the linker never saw them; on
        # Windows an invalid .pdb beside its -o is LNK1201).
        rust = 'fn main() { println!("hi"); }\n'
        tmp = self.make_tmp()
        exe = os.path.join(tmp, "program.exe")
        self.write(os.path.join(tmp, "program.pdb"),
                   "not a pdb")
        self.write(os.path.join(tmp, "program.ilk"),
                   "user ilk")
        with unittest.mock.patch.object(
                onyx, "_run_capped", fake_run("success")):
            onyx.rustc_build(rust, exe)
        self.assertEqual(sorted(os.listdir(tmp)),
                         ["program.exe", "program.ilk",
                          "program.pdb"])
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "program.pdb")), b"not a pdb")
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "program.ilk")), b"user ilk")

        # rustc_build failure with a pre-existing output:
        # output and its pre-existing .pdb preserved, the
        # companions the linker made in its private dir gone.
        def companions_only(argv, **kwargs):
            rustc_output = argv[argv.index("-o") + 1]
            rustc_outputs.append(rustc_output)
            make_companions(rustc_output)
            return onyx._CappedResult(
                b"", b"boom", 1, False, (),
                [], {"stdout": 0, "stderr": 4})

        tmp = self.make_tmp()
        exe = os.path.join(tmp, "program.exe")
        self.write(exe, "previous binary")
        self.write(os.path.join(tmp, "program.pdb"),
                   "not a pdb")
        with unittest.mock.patch.object(
                onyx, "_run_capped", companions_only):
            with self.assertRaises(onyx.OnyxError):
                onyx.rustc_build(rust, exe)
        self.assertEqual(sorted(os.listdir(tmp)),
                         ["program.exe", "program.pdb"])
        self.assertEqual(self.bytes_of(exe),
                         b"previous binary")
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "program.pdb")), b"not a pdb")

        # rustc_build failure with no pre-existing output:
        # no partial binary installed, no companion left, and
        # a pre-existing .pdb still preserved.
        tmp = self.make_tmp()
        exe = os.path.join(tmp, "program.exe")
        self.write(os.path.join(tmp, "program.pdb"),
                   "not a pdb")
        with unittest.mock.patch.object(
                onyx, "_run_capped", fake_run("failure")):
            with self.assertRaises(onyx.OnyxError):
                onyx.rustc_build(rust, exe)
        self.assertEqual(sorted(os.listdir(tmp)),
                         ["program.pdb"])
        self.assertEqual(self.bytes_of(
            os.path.join(tmp, "program.pdb")), b"not a pdb")

        # A directory planted at the destination while rustc
        # runs: explicit refusal at install time, the
        # directory preserved, no staging temp left behind.
        tmp = self.make_tmp()
        exe = os.path.join(tmp, "program.exe")
        with unittest.mock.patch.object(
                onyx, "_run_capped",
                fake_run("success",
                         tamper=lambda: os.makedirs(exe))):
            with self.assertRaises(onyx.OnyxError):
                onyx.rustc_build(rust, exe)
        self.assertEqual(sorted(os.listdir(tmp)),
                         ["program.exe"])
        self.assertTrue(os.path.isdir(exe))
        self.assertEqual(os.listdir(exe), [])

        # Every rustc invocation above linked in a private
        # temp directory -- never in a destination/project
        # directory -- and that directory is gone afterwards,
        # companions and all.
        self.assertTrue(rustc_outputs)
        for rustc_output in rustc_outputs:
            self.assertTrue(
                os.path.basename(rustc_output).startswith(
                    "onyx-build-output"), rustc_output)
            self.assertFalse(
                os.path.exists(os.path.dirname(rustc_output)),
                rustc_output)


class TestStudyTasksProgram(unittest.TestCase):
    def test_program_is_500_plus_lines_in_3_plus_files(self):
        folder = os.path.join(ROOT, "examples", "study_tasks")
        files = [f for f in os.listdir(folder) if f.endswith(".onx")]
        self.assertGreaterEqual(len(files), 3)
        total = 0
        for name in files:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                total += len(f.readlines())
        self.assertGreaterEqual(total, 500)

    def test_realistic_scenarios(self):
        folder = os.path.join(ROOT, "examples", "study_tasks")
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "study_tasks.exe"
                               if sys.platform == "win32"
                               else "study_tasks")
            build = _Proc(subprocess.run(
                [sys.executable, ONYX, "build",
                 os.path.join(folder, "main.onx"), "-o", exe, "--quiet"],
                capture_output=True))
            self.assertEqual(build.returncode, 0, build.stderr)

            def run(*argv, stdin=""):
                # Exact bytes in/out (no Windows newline translation).
                return _Proc(subprocess.run(
                    [exe] + list(argv),
                    input=stdin.encode("utf-8"),
                    capture_output=True, cwd=tmp))

            proc = run("add", "Arabic", "5", "90", "2026-12-30",
                       "Arabic", "mission", "3")
            self.assertEqual(proc.stdout, "added #1: Arabic mission 3\n")
            run("add", "English", "3", "60", "2026-12-31",
                "English", "lecture", "2")
            run("add", "History", "2", "45", "2026-12-20",
                "History", "week", "3")
            proc = run("list")
            self.assertIn("#1 [todo]", proc.stdout)
            self.assertIn("Arabic mission 3", proc.stdout)
            self.assertEqual(run("start", "2").stdout,
                             "#2 is now doing\n")
            self.assertEqual(run("done", "1").stdout,
                             "#1 is now done\n")
            proc = run("stats")
            self.assertIn("tasks: 3", proc.stdout)
            self.assertIn("completed: 33%", proc.stdout)
            self.assertIn("open minutes: 105", proc.stdout)
            proc = run("search", "english")
            self.assertIn("English lecture 2", proc.stdout)
            self.assertNotIn("Arabic mission", proc.stdout)
            proc = run("overdue", "2026-12-29")
            self.assertIn("History week 3", proc.stdout)
            proc = run("interactive",
                       stdin="Maths\nHomework\n4\n30\n2027-01-03\n")
            self.assertIn("added #4: Homework", proc.stdout)
            proc = run("remove", "4")
            self.assertEqual(proc.stdout, "removed #4: Homework\n")
            proc = run("done", "99")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("error: no task with id 99", proc.stdout)
            proc = run("add", "Arabic", "9", "30", "2026-12-30", "x")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("priority must be between 1 and 5",
                          proc.stdout)
            with open(os.path.join(tmp, "study_tasks.txt"),
                      "rb") as f:
                saved = f.read().decode("utf-8")
            self.assertNotIn("\r", saved)
            self.assertIn("1\tArabic mission 3\tArabic\t5\tdone\t90",
                          saved)
            # A carriage return in the title is rejected at add
            # time (it would poison the data file), and an
            # impossible calendar date is rejected too; neither
            # writes anything.
            proc = run("add", "Arabic", "5", "90", "2026-12-30",
                       "bad\rtitle")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("carriage return", proc.stdout)
            proc = run("add", "Arabic", "5", "90", "2026-02-31",
                       "impossible")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("real calendar date", proc.stdout)
            with open(os.path.join(tmp, "study_tasks.txt"),
                      "rb") as f:
                self.assertEqual(f.read().decode("utf-8"), saved)
            # Duplicate ids in the data file are corruption,
            # reported with the line of the second copy.
            with open(os.path.join(tmp, "dup.txt"), "wb") as f:
                f.write(b"# study-tasks v1\n"
                        b"1\tA\tArabic\t5\ttodo\t90\t2026-12-30\n"
                        b"1\tB\tEnglish\t3\ttodo\t60\t2026-12-31\n")
            proc = run("--file", "dup.txt", "list")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("dup.txt line 3: duplicate task id 1",
                          proc.stdout)
            # Extra arguments are refused, never silently
            # ignored: "done 1 2" must not complete only task 1
            # while looking like it completed both.
            for argv in (("done", "1", "2"), ("list", "all", "x"),
                         ("stats", "x"), ("help", "x"),
                         ("overdue", "2026-12-29", "x"),
                         ("remove", "1", "2")):
                proc = run(*argv)
                self.assertEqual(proc.returncode, 1, argv)
                self.assertIn("error:", proc.stdout, argv)
            proc = run("done", "0")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("no task with id 0", proc.stdout)
            proc = run("search", "")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("search needs a word", proc.stdout)
            proc = run("--file")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("--file needs a non-empty path",
                          proc.stdout)
            # Minutes are bounded so open-minutes sums cannot
            # overflow int.
            proc = run("add", "Arabic", "5", "100001",
                       "2026-12-30", "too long")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("minutes must be between 1 and 100000",
                          proc.stdout)
            # A UTF-8 BOM from a Windows editor loads fine.
            with open(os.path.join(tmp, "bom.txt"), "wb") as f:
                f.write(b"\xef\xbb\xbf# study-tasks v1\n"
                        b"1\tA\tArabic\t5\ttodo\t90\t2026-12-30\n")
            proc = run("--file", "bom.txt", "list")
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("Arabic", proc.stdout)
            if sys.platform != "win32":
                # A non-UTF-8 argument is a handled error value
                # with exit 1, never a Rust panic.
                bad = subprocess.run([exe, b"\xff"],
                                     capture_output=True, cwd=tmp)
                self.assertEqual(bad.returncode, 1)
                self.assertIn(b"not valid UTF-8", bad.stdout)
                self.assertNotIn(b"panic", bad.stderr)


def _failure_annotation(result):
    """One aggregated ::error annotation naming every failing
    test, or "" when the run succeeded.

    Same shape as the ui_js bridge (tests/test_windows_
    benchmark.py _failure_excerpt): every FAIL:/ERROR: header
    first -- capped at 40 with the overflow counted out loud,
    never truncated silently -- then a bounded tail excerpt of
    the tracebacks, all escaped into one workflow-command line.
    Windows CI run #86 failed this step with only "Process
    completed with exit code 1" in the public annotations and
    the step log behind admin auth, so the red run named no
    test at all; this line is readable through the public
    annotations API without auth.  Aggregated into a single
    annotation because GitHub keeps at most 10 annotations per
    type per step and silently drops the rest."""
    entries = ([("FAIL", test, tb) for test, tb in result.failures]
               + [("ERROR", test, tb)
                  for test, tb in result.errors])
    if not entries:
        return ""
    headers = [f"{kind}: {test.id()}"
               for kind, test, _tb in entries]
    shown = headers[:40]
    lines = list(shown)
    if len(headers) > len(shown):
        lines.append(f"... and {len(headers) - len(shown)} "
                     "more FAIL/ERROR headers")
    lines.append("--- tail ---")
    tail = "\n".join(tb.strip() for _kind, _test, tb in entries)
    if len(tail) > 1500:
        tail = "...[truncated]...\n" + tail[-1500:]
    lines.append(tail)
    message = "\n".join(lines)
    escaped = (message.replace("%", "%25")
                      .replace("\r", "%0D")
                      .replace("\n", "%0A"))
    return "::error title=ONYX Milestone 3 tests::" + escaped


class FailureAnnotationTest(unittest.TestCase):
    """Permanent guard for the ::error failure annotation
    above (CI run #86 named no failing test from outside)."""

    def _result_with(self, failures, errors):
        result = unittest.TestResult()
        def _named(name):
            def _test():
                pass
            _test.__name__ = name
            _test.__qualname__ = name
            return unittest.FunctionTestCase(_test)

        for name in failures:
            result.addFailure(
                _named(name),
                (AssertionError, AssertionError("boom %\n"),
                 None))
        for name in errors:
            result.addError(
                _named(name),
                (RuntimeError, RuntimeError("bang"), None))
        return result

    def test_annotation_names_every_failure_and_error(self):
        result = self._result_with(["test_alpha", "test_beta"],
                                   ["test_gamma"])
        line = _failure_annotation(result)
        self.assertTrue(line.startswith(
            "::error title=ONYX Milestone 3 tests::"))
        self.assertNotIn("\n", line)
        for name in ("test_alpha", "test_beta", "test_gamma"):
            self.assertIn(name, line)
        self.assertIn("FAIL:", line)
        self.assertIn("ERROR:", line)
        # Workflow-command escaping: the raw % and newline from
        # the traceback never reach the annotation unescaped.
        self.assertIn("%25", line)
        self.assertIn("%0A", line)

    def test_annotation_empty_on_success_and_caps_headers(self):
        self.assertEqual(
            _failure_annotation(unittest.TestResult()), "")
        result = self._result_with(
            [f"test_{i}" for i in range(45)], [])
        line = _failure_annotation(result)
        self.assertIn("... and 5 more FAIL/ERROR headers", line)
        self.assertIn("test_0", line)
        self.assertIn("test_39", line)

    def test_main_prints_annotation_only_on_failure(self):
        import contextlib
        import io
        from unittest import mock

        class _Program:
            def __init__(self, result):
                self.result = result

        failing = self._result_with(["test_alpha"], [])
        out = io.StringIO()
        with mock.patch.object(
                unittest, "main",
                return_value=_Program(failing)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(_main(), 1)
        self.assertIn("::error", out.getvalue())
        self.assertIn("test_alpha", out.getvalue())

        out = io.StringIO()
        with mock.patch.object(
                unittest, "main",
                return_value=_Program(unittest.TestResult())), \
                contextlib.redirect_stdout(out):
            self.assertEqual(_main(), 0)
        self.assertNotIn("::error", out.getvalue())


def _main():
    program = unittest.main(exit=False)
    annotation = _failure_annotation(program.result)
    if annotation:
        print(annotation, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main())
