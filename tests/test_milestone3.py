#!/usr/bin/env python3
"""Milestone 3 tests: a real program in ONYX.

Error values (result[T] must be handled), struct/enum/match,
dict, import (local modules + stdlib, cycles rejected), files,
input, program args, and the 500+ line study_tasks program run
through realistic command scenarios.

Run:  python3 tests/test_milestone3.py
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import onyx  # noqa: E402

ONYX = os.path.join(ROOT, "onyx.py")


def run_source(source, args=(), stdin="", files=None):
    """Build+run a one-file program in a temp dir; return proc."""
    tmp = tempfile.mkdtemp(prefix="onyx-m3-")
    path = os.path.join(tmp, "main.onx")
    with open(path, "w", encoding="utf-8") as f:
        f.write(source)
    for name, content in (files or {}).items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(content)
    exe = os.path.join(tmp, "program.exe" if sys.platform == "win32"
                       else "program")
    build = subprocess.run(
        [sys.executable, ONYX, "build", path, "-o", exe, "--quiet"],
        capture_output=True, text=True, encoding="utf-8", cwd=tmp)
    if build.returncode != 0:
        return build, tmp
    proc = subprocess.run([exe] + list(args), input=stdin,
                          capture_output=True, text=True,
                          encoding="utf-8", cwd=tmp)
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
            'a = args()\nprint(len(a), a[0])\n'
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
        proc, tmp = run_source(
            'match read_file("crlf.txt"):\n'
            '    case ok(text):\n'
            '        print(len(text.split("\\n")))\n'
            '        match write_file("copy.txt", text):\n'
            '            case ok(n):\n                print(n)\n'
            '            case err(e):\n                print(e)\n'
            '    case err(e):\n        print(e)\n',
            files={"crlf.txt": "a\r\nb\r\n"})
        self.assertEqual(proc.stdout, "3\n4\n", proc.stderr)
        with open(os.path.join(tmp, "copy.txt"), "rb") as f:
            self.assertEqual(f.read(), b"a\nb\n")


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
            build = subprocess.run(
                [sys.executable, ONYX, "build",
                 os.path.join(folder, "main.onx"), "-o", exe, "--quiet"],
                capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(build.returncode, 0, build.stderr)

            def run(*argv, stdin=""):
                return subprocess.run([exe] + list(argv), input=stdin,
                                      capture_output=True, text=True,
                                      encoding="utf-8", cwd=tmp)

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
                      encoding="utf-8") as f:
                saved = f.read()
            self.assertIn("1\tArabic mission 3\tArabic\t5\tdone\t90",
                          saved)


if __name__ == "__main__":
    unittest.main()
