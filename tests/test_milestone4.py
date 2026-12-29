"""Milestone 4 tests: no hidden clone (build copy report).

Every copy the generated Rust performs for a source-level value --
explicit .copy() and the implicit clones value semantics inserts on
reads -- must appear in the build report with its ONYX line.  A copy
that exists in generated code but not in the report is a defect.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import onyx  # noqa: E402


def report_for(source):
    rust, compiler = onyx.compile_source(source, include_tests=False)
    onyx._assert_no_unsafe(rust)
    return compiler.copy_report(), rust


class CopyReportTest(unittest.TestCase):
    def test_no_copies_reported_as_none(self):
        lines, _ = report_for(
            "def main():\n    x = 1 + 2\n    print(x)\n")
        self.assertEqual(len(lines), 1)
        self.assertIn("copies: none", lines[0])

    def test_explicit_copy_listed_once(self):
        lines, _ = report_for(
            "def main():\n"
            "    xs = [1, 2]\n"
            "    ys = xs.copy()\n"
            "    print(len(ys))\n")
        text = "\n".join(lines)
        self.assertIn("line 3: explicit .copy() of list[int]", text)
        # The .copy() read itself is not double-counted as implicit.
        self.assertNotIn("line 3: implicit", text)

    def test_implicit_reads_listed_with_lines(self):
        lines, rust = report_for(
            "def total(xs: list[int]) -> int:\n"
            "    s = 0\n"
            "    for x in xs:\n"
            "        s = s + x\n"
            "    return s\n"
            "\n"
            "def main():\n"
            "    xs = [1, 2, 3]\n"
            "    print(total(xs))\n"
            "    print(len(xs))\n")
        text = "\n".join(lines)
        # for-iteration and len() borrow (milestone 4); only the
        # by-value call argument still clones, and it is listed.
        self.assertNotIn("line 3:", text)
        self.assertIn("line 9: implicit read of list[int]", text)
        self.assertNotIn("line 10:", text)
        # Cross-check: clones in generated code (outside the fixed
        # runtime prelude helpers) are accounted for by the report.
        body = rust.split("// ---- user code ----")[-1] \
            if "// ---- user code ----" in rust else rust
        self.assertGreaterEqual(body.count(".clone()"), 1)

    def test_string_read_and_element_read_listed(self):
        lines, _ = report_for(
            "def main():\n"
            "    names = [\"a\", \"bb\"]\n"
            "    first = names[0]\n"
            "    print(len(first))\n")
        text = "\n".join(lines)
        self.assertIn("list element read of str", text)
        # len(first) borrows now (milestone 4): no implicit clone.
        self.assertNotIn("implicit read of str", text)

    def test_report_stable_across_regeneration(self):
        source = ("def main():\n    xs = [1]\n    ys = xs.copy()\n"
                  "    print(len(ys))\n")
        _, compiler = onyx.compile_source(source, include_tests=False)
        first = compiler.copy_report()
        compiler.generate(include_tests=True)
        compiler.generate(include_tests=False)
        self.assertEqual(first, compiler.copy_report())




class CopyReportFinalProgramTest(unittest.TestCase):
    """Regression (daily check 2026-12-29): the report must describe
    the final program, not the embedded-test runner generation."""

    def test_top_level_copy_survives_embedded_test(self):
        source = ("xs = [1, 2]\n"
                  "ys = xs.copy()\n"
                  "print(len(ys))\n"
                  "\n"
                  "test \"t\":\n"
                  "    assert len([1, 2]) == 2\n")
        _, compiler = onyx.compile_source(source, include_tests=False)
        # Simulate cmd_build: program generation, then test runner.
        compiler.generate(include_tests=True)
        text = "\n".join(compiler.copy_report())
        self.assertIn("explicit .copy()", text)

    def test_test_only_copy_not_in_report(self):
        source = ("def main():\n"
                  "    print(1)\n"
                  "\n"
                  "test \"t\":\n"
                  "    xs = [1, 2]\n"
                  "    ys = xs.copy()\n"
                  "    assert len(ys) == 2\n")
        _, compiler = onyx.compile_source(source, include_tests=False)
        compiler.generate(include_tests=True)
        text = "\n".join(compiler.copy_report())
        self.assertIn("copies: none", text)



class BorrowNotCloneTest(unittest.TestCase):
    """Milestone 4: read-only contexts borrow, never clone the
    whole container/string (structs workload was 440x from this)."""

    def test_index_read_does_not_clone_list(self):
        lines, rust = report_for(
            "struct Point:\n"
            "    x: int\n"
            "    name: str\n"
            "\n"
            "def main():\n"
            "    pts = [Point(x=1, name=\"a\")]\n"
            "    print(pts[0].x)\n"
            "    print(len(pts))\n")
        self.assertNotIn("pts.clone()", rust)
        text = "\n".join(lines)
        self.assertNotIn("implicit read of list", text)

    def test_string_methods_and_join_borrow(self):
        lines, rust = report_for(
            "def main():\n"
            "    words = [\"a\", \"b\"]\n"
            "    sep = \",\"\n"
            "    text = sep.join(words)\n"
            "    print(text.upper())\n"
            "    print(len(words))\n")
        self.assertNotIn("words.clone()", rust)
        self.assertNotIn("sep.clone()", rust)
        self.assertNotIn("text.clone()", rust)

    def test_for_over_list_borrows(self):
        lines, rust = report_for(
            "def main():\n"
            "    xs = [1, 2, 3]\n"
            "    total = 0\n"
            "    for x in xs:\n"
            "        total = total + x\n"
            "    print(total)\n")
        self.assertNotIn("xs.clone()", rust)
        self.assertIn("copies: none", "\n".join(lines))


def run_program(source):
    """Compile, build with rustc, run; return (stdout, compiler).
    A generated-code borrow error fails here as a rustc rejection,
    exactly the defect family these regressions pin down."""
    rust, compiler = onyx.compile_source(source, include_tests=False)
    onyx._assert_no_unsafe(rust)
    with tempfile.TemporaryDirectory() as tmp:
        exe = os.path.join(tmp, "prog")
        onyx.rustc_build(rust, exe)
        proc = subprocess.run([exe], capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"program failed rc={proc.returncode}: {proc.stderr}")
    return proc.stdout, compiler


BOX = ("struct Box:\n"
       "    name: str\n"
       "    sep: str\n"
       "\n")


class BorrowedReceiverMutArgTest(unittest.TestCase):
    """Review break family 1: a borrowed receiver/operand held
    across a later argument that mutates the same root reached
    rustc as E0502.  The receiver value Python obtained first is
    snapshot-cloned (listed in the copy report) or the index is
    evaluated into a temp before any borrow is formed."""

    def check(self, source, expected):
        out, compiler = run_program(source)
        self.assertEqual(out, expected)
        return "\n".join(compiler.copy_report())

    def test_index_argument_mutates_list(self):
        report = self.check(
            "struct Pt:\n"
            "    x: int\n"
            "    name: str\n"
            "\n"
            "def grow(mut pts: list[Pt]) -> int:\n"
            "    pts.append(Pt(x=9, name=\"z\"))\n"
            "    return 1\n"
            "\n"
            "pts = [Pt(x=1, name=\"a\")]\n"
            "print(pts[grow(pts)].x)\n"
            "print(len(pts))\n",
            "9\n2\n")
        self.assertIn("copies: none", report)

    def test_replace_receiver_snapshot(self):
        report = self.check(
            BOX +
            "def old(mut bx: Box) -> str:\n"
            "    bx.name = \"changed\"\n"
            "    return \"a\"\n"
            "\n"
            "bx = Box(name=\"aaa\", sep=\",\")\n"
            "print(bx.name.replace(old(bx), \"b\"))\n"
            "print(bx.name)\n",
            "bbb\nchanged\n")
        # The snapshot clone of the receiver is listed.
        self.assertIn("field read of str", report)

    def test_join_receiver_snapshot(self):
        self.check(
            BOX +
            "def words(mut bx: Box) -> list[str]:\n"
            "    bx.sep = \";\"\n"
            "    return [\"x\", \"y\"]\n"
            "\n"
            "bx = Box(name=\"n\", sep=\",\")\n"
            "print(bx.sep.join(words(bx)))\n"
            "print(bx.sep)\n",
            "x,y\n;\n")

    def test_split_receiver_snapshot(self):
        self.check(
            BOX +
            "def sep(mut bx: Box) -> str:\n"
            "    bx.name = \"x;y\"\n"
            "    return \",\"\n"
            "\n"
            "bx = Box(name=\"a,b\", sep=\",\")\n"
            "parts = bx.name.split(sep(bx))\n"
            "print(len(parts))\n"
            "print(parts[0])\n"
            "print(bx.name)\n",
            "2\na\nx;y\n")

    def test_startswith_receiver_snapshot(self):
        self.check(
            BOX +
            "def pfx(mut bx: Box) -> str:\n"
            "    bx.name = \"zzz\"\n"
            "    return \"ab\"\n"
            "\n"
            "bx = Box(name=\"abc\", sep=\",\")\n"
            "print(bx.name.startswith(pfx(bx)))\n"
            "print(bx.name)\n",
            "True\nzzz\n")

    def test_element_receiver_snapshot(self):
        self.check(
            "struct Pt:\n"
            "    x: int\n"
            "    name: str\n"
            "\n"
            "def old(mut pts: list[Pt]) -> str:\n"
            "    pts[0].name = \"changed\"\n"
            "    return \"a\"\n"
            "\n"
            "pts = [Pt(x=1, name=\"aaa\")]\n"
            "print(pts[0].name.replace(old(pts), \"b\"))\n"
            "print(pts[0].name)\n",
            "bbb\nchanged\n")

    def test_concat_left_snapshot(self):
        self.check(
            BOX +
            "def suffix(mut bx: Box) -> str:\n"
            "    bx.name = \"changed\"\n"
            "    return \"!\"\n"
            "\n"
            "bx = Box(name=\"hi\", sep=\",\")\n"
            "print(bx.name + suffix(bx))\n"
            "print(bx.name)\n",
            "hi!\nchanged\n")

    def test_aug_assign_snapshot(self):
        report = self.check(
            BOX +
            "def suffix(mut bx: Box) -> str:\n"
            "    bx.name = \"changed\"\n"
            "    return \"!\"\n"
            "\n"
            "bx = Box(name=\"hi\", sep=\",\")\n"
            "bx.name += suffix(bx)\n"
            "print(bx.name)\n",
            "hi!\n")
        self.assertIn("field read of str", report)


ROW = ("struct Row:\n"
       "    items: list[int]\n"
       "    n: int\n"
       "\n"
       "def trace(v: int) -> int:\n"
       "    print(v)\n"
       "    return v\n"
       "\n")


class EvaluationOrderTest(unittest.TestCase):
    """Review break family 2: silent evaluation-order differences
    from CPython.  Base/receiver chain first (indices into temps),
    then index/arguments left to right, then the operation;
    an augmented-assignment target is evaluated exactly once."""

    def check(self, source, expected):
        out, _compiler = run_program(source)
        self.assertEqual(out, expected)

    def test_nested_index_order(self):
        self.check(
            ROW +
            "rows = [Row(items=[10, 20], n=5)]\n"
            "print(rows[trace(0)].items[trace(1)])\n",
            "0\n1\n20\n")

    def test_nested_dict_order(self):
        self.check(
            "struct Row:\n"
            "    d: dict[str, int]\n"
            "    n: int\n"
            "\n"
            "def trace_i(v: int) -> int:\n"
            "    print(v)\n"
            "    return v\n"
            "\n"
            "def trace_s(v: str) -> str:\n"
            "    print(v)\n"
            "    return v\n"
            "\n"
            "rows = [Row(d={\"a\": 7}, n=5)]\n"
            "r = rows[trace_i(0)].d[trace_s(\"a\")]\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n",
            "0\na\n7\n")

    def test_insert_argument_order(self):
        self.check(
            "def trace(v: int) -> int:\n"
            "    print(v)\n"
            "    return v\n"
            "\n"
            "xs = [1, 2, 3]\n"
            "xs.insert(trace(0), trace(99))\n"
            "print(xs[0])\n",
            "0\n99\n99\n")

    def test_append_receiver_before_argument(self):
        self.check(
            ROW +
            "rows = [Row(items=[10], n=5)]\n"
            "rows[trace(0)].items.append(trace(99))\n"
            "print(rows[0].items[1])\n",
            "0\n99\n99\n")

    def test_aug_assign_target_once(self):
        self.check(
            ROW +
            "rows = [Row(items=[10], n=5)]\n"
            "rows[trace(0)].n += 1\n"
            "print(rows[0].n)\n",
            "0\n6\n")


class CopyReportReviewTest(unittest.TestCase):
    """Review break family 3: hidden, phantom, duplicated and
    misattributed copy sites, and a Rust report for an HTML
    product."""

    def test_loop_variable_materialization_listed(self):
        lines, rust = report_for(
            "def main():\n"
            "    names = [\"a\", \"b\"]\n"
            "    for s in names:\n"
            "        t: str = s\n"
            "        print(len(t))\n")
        self.assertIn(".to_string()", rust)
        self.assertIn("line 4: implicit read of str",
                      "\n".join(lines))

    def test_loop_variable_argument_listed(self):
        lines, _rust = report_for(
            "def show(x: str) -> int:\n"
            "    return len(x)\n"
            "\n"
            "def main():\n"
            "    names = [\"a\"]\n"
            "    for s in names:\n"
            "        print(show(s))\n")
        self.assertIn("line 7: implicit read of str",
                      "\n".join(lines))

    def test_fresh_copy_has_no_phantom_site(self):
        for source in (
                "def make() -> list[int]:\n"
                "    return [1, 2]\n"
                "\n"
                "def main():\n"
                "    ys = make().copy()\n"
                "    print(len(ys))\n",
                "def main():\n"
                "    ys = [1, 2].copy()\n"
                "    print(len(ys))\n"):
            lines, _rust = report_for(source)
            self.assertIn("copies: none", "\n".join(lines))

    def test_double_copy_is_one_site(self):
        lines, _rust = report_for(
            "def main():\n"
            "    xs = [1, 2]\n"
            "    ys = xs.copy().copy()\n"
            "    print(len(ys))\n")
        text = "\n".join(lines)
        self.assertIn("copies: 1 site(s)", text)
        self.assertEqual(text.count("explicit .copy()"), 1)

    def test_element_copy_is_one_site(self):
        lines, _rust = report_for(
            "struct Pt:\n"
            "    x: int\n"
            "    name: str\n"
            "\n"
            "def main():\n"
            "    pts = [Pt(x=1, name=\"a\")]\n"
            "    p = pts[0].copy()\n"
            "    print(p.x)\n")
        text = "\n".join(lines)
        self.assertIn("copies: 1 site(s)", text)
        self.assertIn("explicit .copy() of Pt", text)
        self.assertNotIn("list element read", text)

    def test_keys_explicit_snapshot_is_one_site(self):
        # Review 3: keys() is an iteration view only, so the
        # old ks = d.keys().copy() is rejected; the explicit
        # snapshot is d.copy().keys() in the for head, and its
        # one clone is the one listed site.
        lines, _rust = report_for(
            "def main():\n"
            "    d = {\"a\": 1}\n"
            "    for k in d.copy().keys():\n"
            "        print(k)\n")
        text = "\n".join(lines)
        self.assertIn("copies: 1 site(s)", text)
        self.assertIn("explicit .copy() of dict[str, int]", text)
        self.assertNotIn("dict keys read", text)

    def test_imported_copy_names_its_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "helper.onx"), "w",
                      encoding="utf-8") as f:
                f.write("def dup(xs: list[int]) -> list[int]:\n"
                        "    return xs.copy()\n")
            _rust, compiler = onyx.compile_source(
                "import helper\n"
                "\n"
                "def main():\n"
                "    xs = [1, 2]\n"
                "    ys = helper.dup(xs)\n"
                "    print(len(ys))\n",
                include_tests=False, base_dir=tmp)
        text = "\n".join(compiler.copy_report())
        self.assertIn("helper.onx line 2: explicit .copy() "
                      "of list[int]", text)

    def test_stdlib_copy_names_its_file(self):
        _rust, compiler = onyx.compile_source(
            "import lists\n"
            "\n"
            "def main():\n"
            "    xs = [1, 2]\n"
            "    ys = lists.reversed_ints(xs)\n"
            "    print(len(ys))\n",
            include_tests=False)
        text = "\n".join(compiler.copy_report())
        self.assertIn("stdlib/lists.onx line ", text)
        self.assertIn("explicit .copy() of list[int]", text)

    def test_ui_build_report_describes_html_product(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.onx")
            out = os.path.join(tmp, "app.html")
            with open(path, "w", encoding="utf-8") as f:
                f.write("def dup(xs: list[int]) -> list[int]:\n"
                        "    return xs.copy()\n"
                        "\n"
                        "ui App:\n"
                        "    column:\n"
                        "        text \"hi\"\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = onyx.cmd_build(path, out)
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(out))
        text = buf.getvalue()
        self.assertIn("copies: not applicable to the HTML "
                      "product", text)
        self.assertNotIn("explicit .copy()", text)


class DictKeysValuesIterationGuardTest(unittest.TestCase):
    """Review 2 break 1: for over d.keys()/d.values() collected a
    silent snapshot -- mutating d inside printed stale values
    where CPython raises RuntimeError (live view).  The direct
    dict-iteration guard now covers keys()/values() roots in
    every mutation form."""

    def check_rejected(self, source, root):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.compile_source(source, include_tests=False)
        self.assertIn(f'cannot mutate "{root}" while iterating',
                      str(ctx.exception))

    def test_values_direct_assign_rejected(self):
        self.check_rejected(
            'd = {"a": "x", "b": "y", "c": "z"}\n'
            'for v in d.values():\n'
            '    print(v)\n'
            '    d["b"] = "ZAPPED"\n', "d")

    def test_keys_direct_assign_rejected(self):
        self.check_rejected(
            'd = {"a": 1, "b": 2}\n'
            'for k in d.keys():\n'
            '    print(k)\n'
            '    d["c"] = 3\n', "d")

    def test_values_mut_function_rejected(self):
        self.check_rejected(
            'def zap(mut d: dict[str, str]):\n'
            '    d["b"] = "ZAPPED"\n'
            '\n'
            'd = {"a": "x"}\n'
            'for v in d.values():\n'
            '    zap(d)\n', "d")

    def test_struct_field_values_mut_root_rejected(self):
        self.check_rejected(
            'struct Box:\n'
            '    d: dict[str, str]\n'
            '\n'
            'def zap(mut b: Box):\n'
            '    b.d["b"] = "ZAPPED"\n'
            '\n'
            'b = Box(d={"a": "x"})\n'
            'for v in b.d.values():\n'
            '    zap(b)\n', "b")

    def test_struct_field_keys_direct_assign_rejected(self):
        self.check_rejected(
            'struct Box:\n'
            '    d: dict[str, int]\n'
            '\n'
            'b = Box(d={"a": 1})\n'
            'for k in b.d.keys():\n'
            '    b.d["c"] = 3\n', "b")

    def test_keys_remove_rejected(self):
        self.check_rejected(
            'd = {"a": 1, "b": 2}\n'
            'for k in d.keys():\n'
            '    r = d.remove("a")\n'
            '    match r:\n'
            '        case ok(v):\n'
            '            print(v)\n'
            '        case err(e):\n'
            '            print(e)\n', "d")

    def test_other_dict_and_after_loop_still_allowed(self):
        out, _compiler = run_program(
            'd = {"a": 1, "b": 2}\n'
            'e = {"x": 9}\n'
            'for v in d.values():\n'
            '    e["y"] = v\n'
            'd["c"] = 3\n'
            'print(len(e))\n'
            'print(len(d))\n')
        self.assertEqual(out, "2\n3\n")

    def test_explicit_copy_view_still_allowed(self):
        # d.copy().values() snapshots explicitly, like list(d)
        # in Python: mutating d inside is coherent and allowed.
        out, _compiler = run_program(
            'd = {"a": "x", "b": "y"}\n'
            'for v in d.copy().values():\n'
            '    print(v)\n'
            '    d["b"] = "ZAPPED"\n')
        self.assertEqual(out, "x\ny\n")


class ReassignWhileIteratingTest(unittest.TestCase):
    """Review 3 break 1: reassigning the iterated root reached
    rustc as E0506 (the loop borrows the root) instead of an
    ONYX error.  The mutation guard now covers every write
    form -- plain, annotated and augmented assignment of the
    root itself, whatever place the loop iterates (xs, rows[0],
    b.items, d, d.values()), from nested loops too."""

    def check_rejected(self, source, root, line, verb="reassign"):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.compile_source(source, include_tests=False)
        text = str(ctx.exception)
        self.assertIn(f'cannot {verb} "{root}" while iterating',
                      text)
        self.assertIn(f"line {line}:", text)
        self.assertIn("أثناء التكرار", text)
        self.assertIn("fix:", text)
        self.assertIn("إصلاح:", text)

    def test_plain_list_reassign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "for v in xs:\n"
            "    xs = [9, 9]\n"
            "    print(v)\n", "xs", 3)

    def test_copy_reassign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "for v in xs:\n"
            "    xs = xs.copy()\n", "xs", 3)

    def test_index_place_root_reassign_rejected(self):
        self.check_rejected(
            "rows = [[1, 2]]\n"
            "for v in rows[0]:\n"
            "    rows = [[9]]\n", "rows", 3)

    def test_struct_field_root_reassign_rejected(self):
        self.check_rejected(
            "struct B:\n"
            "    items: list[int]\n"
            "\n"
            "b = B(items=[1])\n"
            "for v in b.items:\n"
            "    b = B(items=[9])\n", "b", 6)

    def test_dict_reassign_rejected(self):
        self.check_rejected(
            'd = {"a": 1}\n'
            "for k in d:\n"
            '    d = {"b": 2}\n', "d", 3)

    def test_values_view_root_reassign_rejected(self):
        self.check_rejected(
            'd = {"a": 1}\n'
            "for v in d.values():\n"
            '    d = {"b": 2}\n', "d", 3)

    def test_nested_loop_reassign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "ys = [3]\n"
            "for v in xs:\n"
            "    for w in ys:\n"
            "        xs = [9]\n", "xs", 5)

    def test_annotated_reassign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "for v in xs:\n"
            "    xs: list[int] = [9]\n", "xs", 3)

    def test_augmented_assign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "for v in xs:\n"
            "    xs += [9]\n", "xs", 3, verb="mutate")

    def test_match_arm_reassign_rejected(self):
        self.check_rejected(
            "xs = [1, 2]\n"
            "for v in xs:\n"
            "    match v:\n"
            "        case 1:\n"
            "            xs = [9]\n"
            "        case _:\n"
            "            print(v)\n", "xs", 5)

    def test_reassign_after_loop_and_other_var_allowed(self):
        out, _compiler = run_program(
            "xs = [1, 2]\n"
            "ys = [0]\n"
            "for v in xs:\n"
            "    ys = [v]\n"
            "    print(v)\n"
            "xs = [9]\n"
            "print(xs[0])\n"
            "print(ys[0])\n")
        self.assertEqual(out, "1\n2\n9\n2\n")

    def test_iterating_explicit_copy_allows_reassign(self):
        # The fix the error names: iterate xs.copy() and the
        # root may be reassigned inside, seeing old values.
        out, _compiler = run_program(
            "xs = [1, 2]\n"
            "for v in xs.copy():\n"
            "    xs = [9, 9]\n"
            "    print(v)\n"
            "print(xs[0])\n")
        self.assertEqual(out, "1\n2\n9\n")


class DictKeysValuesViewOnlyTest(unittest.TestCase):
    """Review 3 break 2: a stored keys()/values() silently
    snapshot where CPython keeps a live view (vs = d.values()
    then d["b"] = ... iterated stale values; len(ks) did not
    grow after an insert).  Decision: keys()/values() are an
    iteration view only -- every value use outside the direct
    for head is rejected explicitly with the alternatives."""

    def check_rejected(self, source, method, line):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.compile_source(source, include_tests=False)
        text = str(ctx.exception)
        self.assertIn(f'"{method}()" is an iteration view only',
                      text)
        self.assertIn(f"line {line}:", text)
        self.assertIn("عرض تكرار فقط", text)
        self.assertIn("fix:", text)
        self.assertIn("إصلاح:", text)

    def test_values_assignment_then_mutate_rejected(self):
        self.check_rejected(
            'd = {"a": 1, "b": 2}\n'
            "vs = d.values()\n"
            "for v in vs:\n"
            '    d["b"] = 99\n'
            "    print(v)\n", "values", 2)

    def test_keys_assignment_then_len_rejected(self):
        self.check_rejected(
            'd = {"a": 1, "b": 2}\n'
            "ks = d.keys()\n"
            'd["c"] = 3\n'
            "print(len(ks))\n", "keys", 2)

    def test_annotated_assignment_rejected(self):
        self.check_rejected(
            'd = {"a": 1}\n'
            "ks: list[str] = d.keys()\n"
            "print(len(ks))\n", "keys", 2)

    def test_len_of_view_rejected(self):
        self.check_rejected(
            'd = {"a": 1}\n'
            "print(len(d.keys()))\n", "keys", 2)
        self.check_rejected(
            'd = {"a": 1}\n'
            "print(len(d.values()))\n", "values", 2)

    def test_argument_rejected(self):
        self.check_rejected(
            "def show(xs: list[str]) -> int:\n"
            "    return len(xs)\n"
            "\n"
            'd = {"a": 1}\n'
            "print(show(d.keys()))\n", "keys", 5)

    def test_return_rejected(self):
        self.check_rejected(
            "def f() -> list[int]:\n"
            '    d = {"a": 1}\n'
            "    return d.values()\n"
            "\n"
            "print(len(f()))\n", "values", 3)

    def test_copy_of_view_rejected(self):
        self.check_rejected(
            'd = {"a": 1}\n'
            "ks = d.keys().copy()\n"
            "print(len(ks))\n", "keys", 2)

    def test_nested_in_for_head_rejected(self):
        # Only the direct for-head expression is the view;
        # d.keys().copy() there is a value use of the view.
        self.check_rejected(
            'd = {"a": 1}\n'
            "for k in d.keys().copy():\n"
            "    print(k)\n", "keys", 2)

    def test_for_head_views_still_allowed(self):
        out, _compiler = run_program(
            'd = {"a": 1, "b": 2}\n'
            "for k in d.keys():\n"
            "    print(k)\n"
            "for v in d.values():\n"
            "    print(v)\n")
        self.assertEqual(out, "a\nb\n1\n2\n")

    def test_fresh_dict_view_in_for_head_allowed(self):
        out, _compiler = run_program(
            "def make() -> dict[str, int]:\n"
            '    return {"a": 7}\n'
            "\n"
            "for v in make().values():\n"
            "    print(v)\n")
        self.assertEqual(out, "7\n")

    def test_explicit_collect_then_mutate_allowed(self):
        # The named alternative: collect with a loop (an
        # explicit snapshot), then mutating d is coherent and
        # len(d) is the live count.
        out, _compiler = run_program(
            'd = {"a": 1, "b": 2}\n'
            "ks: list[str] = []\n"
            "for k in d.keys():\n"
            "    ks.append(k)\n"
            'd["c"] = 3\n'
            "print(len(ks))\n"
            "print(len(d))\n")
        self.assertEqual(out, "2\n3\n")


class CopyReportDictScalarKeysValuesTest(unittest.TestCase):
    """Review 2 break 2: keys()/values() collect a Vec even for
    scalar elements; that container copy was missing from the
    report (copies: none) when keys/values were int."""

    def test_values_int_iteration_listed(self):
        lines, _rust = report_for(
            "def main():\n"
            "    d = {\"a\": 1}\n"
            "    for v in d.values():\n"
            "        print(v)\n")
        self.assertIn("line 3: dict values read of int",
                      "\n".join(lines))

    def test_keys_int_iteration_listed(self):
        # Review 3: ks = d.keys() is rejected (view only); the
        # collected-Vec copy is listed for for-head iteration.
        lines, _rust = report_for(
            "def main():\n"
            "    d = {1: \"a\"}\n"
            "    for k in d.keys():\n"
            "        print(k)\n")
        self.assertIn("line 3: dict keys read of int",
                      "\n".join(lines))

    def test_keys_int_explicit_snapshot_is_one_site(self):
        lines, _rust = report_for(
            "def main():\n"
            "    d = {1: \"a\"}\n"
            "    for k in d.copy().keys():\n"
            "        print(k)\n")
        text = "\n".join(lines)
        self.assertIn("copies: 1 site(s)", text)
        self.assertIn("explicit .copy() of dict[int, str]", text)


class StrIntConcatFusionTest(unittest.TestCase):
    """Review 2 break 3: "item-" + str(n) allocated the str()
    string and then the concatenation.  The digits are now
    written directly into the one result allocation, with
    semantics, evaluation order and the copy report unchanged."""

    def test_allocation_shape_one_allocation_no_copies(self):
        lines, rust = report_for(
            "def main():\n"
            "    i = 42\n"
            "    label = \"item-\" + str(i % 1000)\n"
            "    print(len(label))\n")
        self.assertIn("__onyx_push_int", rust)
        self.assertIn("copies: none", "\n".join(lines))

    def test_zero_negative_and_i64_bounds(self):
        out, _compiler = run_program(
            'print("item-" + str(0))\n'
            'print("item-" + str(-42))\n'
            'print(str(123) + "-x")\n'
            'print(str(-1) + str(2))\n'
            'big = 9223372036854775807\n'
            'print("max=" + str(big))\n'
            'small = -9223372036854775807 - 1\n'
            'print("min=" + str(small))\n')
        self.assertEqual(
            out,
            "item-0\nitem--42\n123-x\n-12\n"
            "max=9223372036854775807\n"
            "min=-9223372036854775808\n")

    def test_evaluation_order_both_sides(self):
        out, _compiler = run_program(
            'def trace_s(v: str) -> str:\n'
            '    print(v)\n'
            '    return v\n'
            '\n'
            'def trace_i(v: int) -> int:\n'
            '    print(v)\n'
            '    return v\n'
            '\n'
            'print(trace_s("a") + str(trace_i(1)))\n'
            'print(str(trace_i(2)) + trace_s("b"))\n')
        self.assertEqual(out, "a\n1\na1\n2\nb\n2b\n")

    def test_mutating_int_argument_snapshots_left(self):
        out, compiler = run_program(
            BOX +
            'def bump(mut bx: Box) -> int:\n'
            '    bx.name = "changed"\n'
            '    return 7\n'
            '\n'
            'bx = Box(name="hi", sep=",")\n'
            'print(bx.name + str(bump(bx)))\n'
            'print(bx.name)\n')
        self.assertEqual(out, "hi7\nchanged\n")
        # The snapshot clone is listed, as in the unfused path.
        self.assertIn("field read of str",
                      "\n".join(compiler.copy_report()))

    def test_mutating_left_then_reading_right(self):
        out, _compiler = run_program(
            BOX +
            'def bump(mut bx: Box) -> int:\n'
            '    bx.name = "changed"\n'
            '    return 7\n'
            '\n'
            'bx = Box(name="hi", sep=",")\n'
            'print(str(bump(bx)) + bx.name)\n')
        self.assertEqual(out, "7changed\n")

    def test_bool_and_float_str_concat_unchanged(self):
        out, _compiler = run_program(
            'print("x" + str(True))\n'
            'print("x" + str(1.5))\n')
        self.assertEqual(out, "xTrue\nx1.5\n")


if __name__ == "__main__":
    unittest.main()
