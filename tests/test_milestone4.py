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


def prog_path(tmp):
    """Built-program path inside a temp dir.  Windows gets the
    .exe suffix every other harness in this repo uses
    (test_milestone3, run_suite, onyx cmd_run): a bare "prog"
    relies on CreateProcess extension-appending rules for a
    path with no extension, which is exactly the kind of
    platform assumption that fails only in Windows CI."""
    return os.path.join(
        tmp, "prog.exe" if sys.platform == "win32" else "prog")


class ProgPathTest(unittest.TestCase):
    """Windows CI regression guard: the built program's name
    carries .exe on win32 and no suffix elsewhere, matching
    every other harness (see prog_path)."""

    def test_suffix_matches_platform(self):
        path = prog_path("tmpdir")
        if sys.platform == "win32":
            self.assertTrue(path.endswith("prog.exe"), path)
        else:
            self.assertTrue(path.endswith("prog"), path)
            self.assertFalse(path.endswith(".exe"), path)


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

    # Adversarial review 2026-12-31: struct repr interpolated
    # the operand reference once per field, so print(p) on a
    # 4-field struct generated 4 clones while the report listed
    # 1 -- hidden copies -- and print(make()) called make()
    # once per field, repeating its side effects.  The operand
    # was bound once to a temp; a later same-day review found
    # that single clone itself wasteful (print only reads), so
    # the operand now borrows and no clone remains at all.
    def test_struct_repr_borrows_not_per_field(self):
        lines, rust = report_for(
            "struct P:\n"
            "    a: str\n"
            "    b: str\n"
            "    c: str\n"
            "    d: int\n"
            "\n"
            "def main():\n"
            "    p = P(a=\"1\", b=\"2\", c=\"3\", d=4)\n"
            "    print(p)\n"
            "    print(str(p))\n"
            "    print(f\"{p}\")\n")
        self.assertIn("copies: none", lines[0])
        self.assertEqual(rust.count("p.clone()"), 0)

    def test_nested_struct_repr_borrows(self):
        lines, rust = report_for(
            "struct Inner:\n"
            "    a: str\n"
            "    b: str\n"
            "    c: str\n"
            "\n"
            "struct Outer:\n"
            "    inner: Inner\n"
            "    name: str\n"
            "\n"
            "def main():\n"
            "    o = Outer(inner=Inner(a=\"1\", b=\"2\", c=\"3\"),"
            " name=\"x\")\n"
            "    print(o)\n")
        self.assertIn("copies: none", lines[0])
        self.assertEqual(rust.count("o.clone()"), 0)

    def test_struct_repr_evaluates_operand_once(self):
        out, _ = run_program(
            "struct P:\n"
            "    a: int\n"
            "    b: int\n"
            "    c: int\n"
            "\n"
            "def make() -> P:\n"
            "    print(\"make called\")\n"
            "    return P(a=1, b=2, c=3)\n"
            "\n"
            "def main():\n"
            "    print(make())\n"
            "    print(str(make()))\n"
            "    s = f\"{make()}\"\n"
            "    print(s)\n")
        self.assertEqual(out.count("make called"), 3)
        self.assertEqual(out.count("P(a=1, b=2, c=3)"), 3)

    def test_report_stable_across_regeneration(self):
        source = ("def main():\n    xs = [1]\n    ys = xs.copy()\n"
                  "    print(len(ys))\n")
        _, compiler = onyx.compile_source(source, include_tests=False)
        first = compiler.copy_report()
        compiler.generate(include_tests=True)
        compiler.generate(include_tests=False)
        self.assertEqual(first, compiler.copy_report())

    # Review reproduction: the result obligation pending at the
    # while body's end flows back to its entry, so _gen_loop_body
    # generates the body twice and keeps only the last pass.  The
    # copy report must do the same: the two .copy()s inside the
    # loop are one site each in the generated Rust (the match
    # subject borrows now), so the total is the 4 actual
    # .clone()s in main, not 6 with the first pass's sites
    # left behind.
    LOOP_COPY_SOURCE = (
        "def f() -> result[int]:\n"
        "    return ok(1)\n"
        "\n"
        "def main():\n"
        "    xs = [1, 2]\n"
        "    a = xs.copy()\n"
        "    b = xs.copy()\n"
        "    r = f()\n"
        "    match r:\n"
        "        case ok(v):\n"
        "            print(v)\n"
        "        case err(e):\n"
        "            print(len(e))\n"
        "    i = 0\n"
        "    while i < 2:\n"
        "        match r:\n"
        "            case ok(v):\n"
        "                print(v)\n"
        "            case err(e):\n"
        "                print(len(e))\n"
        "        r = f()\n"
        "        p = xs.copy()\n"
        "        q = xs.copy()\n"
        "        print(len(p) + len(q))\n"
        "        i = i + 1\n"
        "    match r:\n"
        "        case ok(v):\n"
        "            print(v)\n"
        "        case err(e):\n"
        "            print(len(e))\n"
        "    print(len(a) + len(b))\n")

    def test_loop_body_regeneration_counts_copies_once(self):
        lines, rust = report_for(self.LOOP_COPY_SOURCE)
        self.assertIn("copies: 4 site(s)", lines[0])
        self.assertEqual(len(lines), 1 + 4)
        main = rust[rust.index("fn __onyx_user_main"):]
        self.assertEqual(main.count(".clone()"), 4)

    def test_two_copies_on_one_line_in_regenerated_loop(self):
        # Rolling the sites back per pass, not deduplicating by
        # line: two genuine copies sharing a line inside the
        # regenerated body stay two sites (still 4 in total).
        source = self.LOOP_COPY_SOURCE.replace(
            "        p = xs.copy()\n        q = xs.copy()\n",
            "        p = xs.copy(); q = xs.copy()\n")
        lines, rust = report_for(source)
        self.assertIn("copies: 4 site(s)", lines[0])
        same_line = [line for line in lines
                     if "line 22: explicit .copy()" in line]
        self.assertEqual(len(same_line), 2)
        main = rust[rust.index("fn __onyx_user_main"):]
        self.assertEqual(main.count(".clone()"), 4)

    # Review reproduction: an ensures condition is generated once
    # but injected at every return, so a copy inside it exists
    # once per return in the generated Rust.  The report used to
    # record it once, at generation: two returns, two textual
    # clones, report said 1.  Sites are now recorded at each
    # injection, so the report matches the generated code.
    def test_ensures_copy_counted_at_each_return(self):
        lines, rust = report_for(
            "def f(xs: list[int], flag: bool) -> int:\n"
            "    ensures result == len(xs.copy())\n"
            "    if flag:\n"
            "        return len(xs)\n"
            "    return len(xs)\n"
            "\n"
            "def main():\n"
            "    print(f([1, 2], True))\n")
        self.assertIn("copies: 2 site(s)", lines[0])
        self.assertEqual(
            lines[1:],
            ["  line 2: explicit .copy() of list[int]"] * 2)
        body = rust[rust.index("fn f("):rust.index("fn __onyx_user_main")]
        self.assertEqual(body.count("contract violated: ensures"), 2)
        self.assertEqual(body.count(".clone()"), 2)

    def test_ensures_copy_single_return_counted_once(self):
        # Recording at injection must not double-count the one
        # injection a single return makes.
        lines, rust = report_for(
            "def f(xs: list[int]) -> int:\n"
            "    ensures result == len(xs.copy())\n"
            "    return len(xs)\n"
            "\n"
            "def main():\n"
            "    print(f([1]))\n")
        self.assertEqual(
            lines,
            ["copies: 1 site(s) (every copy in generated code, "
             "none hidden):",
             "  line 2: explicit .copy() of list[int]"])
        body = rust[rust.index("fn f("):rust.index("fn __onyx_user_main")]
        self.assertEqual(body.count(".clone()"), 1)

    def test_ensures_index_read_counted_at_each_return(self):
        # Variant of the same break without an explicit .copy():
        # ensures result == xs[0] used to clone result and the
        # element at each return; comparison operands borrow
        # now, so line 2 contributes no site at either return
        # and only the two return element reads remain.
        lines, rust = report_for(
            "def f(xs: list[str], flag: bool) -> str:\n"
            "    ensures result == xs[0]\n"
            "    if flag:\n"
            "        return xs[0]\n"
            "    return xs[0]\n"
            "\n"
            "def main():\n"
            "    print(f([\"a\"], True))\n")
        self.assertIn("copies: 2 site(s)", lines[0])
        self.assertEqual(
            [line for line in lines if "line 2:" in line], [])
        body = rust[rust.index("fn f("):rust.index("fn __onyx_user_main")]
        self.assertEqual(body.count("contract violated: ensures"), 2)
        # No textual clone; the two return element reads go
        # through __onyx_get, the ensures reads borrow.
        self.assertEqual(body.count(".clone()"), 0)
        self.assertEqual(body.count("__onyx_get"), 2)

    def test_requires_copy_counted_once_with_two_returns(self):
        # requires has no similar pattern: it is emitted once at
        # function entry, however many returns follow, so its
        # copy stays one site and one textual clone.
        lines, rust = report_for(
            "def f(xs: list[int], flag: bool) -> int:\n"
            "    requires len(xs.copy()) > 0\n"
            "    if flag:\n"
            "        return len(xs)\n"
            "    return 0\n"
            "\n"
            "def main():\n"
            "    print(f([1], True))\n")
        self.assertIn("copies: 1 site(s)", lines[0])
        self.assertEqual(
            lines[1:], ["  line 2: explicit .copy() of list[int]"])
        body = rust[rust.index("fn f("):rust.index("fn __onyx_user_main")]
        self.assertEqual(body.count("contract violated: requires"), 1)
        self.assertEqual(body.count(".clone()"), 1)

    def test_ensures_copy_in_regenerated_loop_counted_per_return(self):
        # The return inside the loop is generated in every
        # fixpoint pass of the loop body; only the last pass is
        # kept, so its ensures injection counts once, like the
        # return after the loop: two injections, two sites, and
        # the report total equals the textual clones in f.
        lines, rust = report_for(
            "def g() -> result[int]:\n"
            "    return ok(1)\n"
            "\n"
            "def f(xs: list[int]) -> int:\n"
            "    ensures result == len(xs.copy())\n"
            "    r = g()\n"
            "    i = 0\n"
            "    while i < 2:\n"
            "        match r:\n"
            "            case ok(v):\n"
            "                print(v)\n"
            "            case err(e):\n"
            "                print(len(e))\n"
            "        r = g()\n"
            "        if i == 1:\n"
            "            match r:\n"
            "                case ok(v):\n"
            "                    print(v)\n"
            "                case err(e):\n"
            "                    print(len(e))\n"
            "            return len(xs)\n"
            "        i = i + 1\n"
            "    match r:\n"
            "        case ok(v):\n"
            "            print(v)\n"
            "        case err(e):\n"
            "            print(len(e))\n"
            "    return len(xs)\n"
            "\n"
            "def main():\n"
            "    print(f([1, 2]))\n")
        self.assertEqual(
            [line for line in lines if "line 5:" in line],
            ["  line 5: explicit .copy() of list[int]"] * 2)
        body = rust[rust.index("fn f("):rust.index("fn __onyx_user_main")]
        self.assertEqual(body.count("contract violated: ensures"), 2)
        self.assertIn(f"copies: {body.count('.clone()')} site(s)",
                      lines[0])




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
    with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
        exe = prog_path(tmp)
        onyx.rustc_build(rust, exe)
        proc = subprocess.run([exe], capture_output=True,
                              text=True, encoding="utf-8",
                              errors="replace")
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
    """Review 2 break 2: keys()/values() collected a Vec even
    for scalar elements; that container copy was missing from
    the report (copies: none) when keys/values were int.  The
    adversarial milestone-4 review then removed the collect
    itself: iteration borrows the dict directly, so scalar
    and string keys/values have no copy site at all."""

    def test_values_int_iteration_no_collect(self):
        lines, _rust = report_for(
            "def main():\n"
            "    d = {\"a\": 1}\n"
            "    for v in d.values():\n"
            "        print(v)\n")
        self.assertIn("copies: none", "\n".join(lines))
        self.assertNotIn(".collect", _rust.split("fn main")[1])

    def test_keys_int_iteration_no_collect(self):
        # Review 3: ks = d.keys() is rejected (view only);
        # for-head iteration borrows the dict, no collect.
        lines, _rust = report_for(
            "def main():\n"
            "    d = {1: \"a\"}\n"
            "    for k in d.keys():\n"
            "        print(k)\n")
        self.assertIn("copies: none", "\n".join(lines))
        self.assertNotIn(".collect", _rust.split("fn main")[1])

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


def run_checked(source):
    """Compile once, build with rustc, run; return
    (stdout, report_text, rust).  A borrow the analysis wrongly
    accepted fails here as a rustc rejection."""
    rust, compiler = onyx.compile_source(source, include_tests=False)
    onyx._assert_no_unsafe(rust)
    with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
        exe = prog_path(tmp)
        onyx.rustc_build(rust, exe)
        proc = subprocess.run([exe], capture_output=True,
                              text=True, encoding="utf-8",
                              errors="replace")
    if proc.returncode != 0:
        raise AssertionError(
            f"program failed rc={proc.returncode}: {proc.stderr}")
    return proc.stdout, "\n".join(compiler.copy_report()), rust


def owned_split_calls(rust):
    # The prelude always defines both owned helpers; calls are
    # the occurrences beyond those two definitions.
    return rust.count("__onyx_split(") \
        + rust.count("__onyx_split_ws(") - 2


class SplitEscapeTest(unittest.TestCase):
    """Borrowed split (SPLIT-ESCAPE-DESIGN.md option A): a split
    result proven local lowers to Vec<&str> with no per-part
    allocation, announced in the copy report; any doubt keeps
    the owned lowering with identical values and errors; a
    program rejected today stays rejected with the same error.
    Case numbers below are the design's permanent-case list."""

    def check_borrowed(self, source, expected, sites=1):
        out, report, rust = run_checked(source)
        self.assertEqual(out, expected)
        self.assertIn(f"borrowed split: {sites} site(s)", report)
        self.assertEqual(report.count("split lowered to borrowed"),
                         sites)
        self.assertNotIn("split parts materialized", report)
        self.assertNotIn("list_str_ref", report)
        self.assertNotIn("list_str_ref", rust)
        self.assertNotIn("str_ref", report)
        return report, rust

    def check_owned(self, source, expected):
        out, report, rust = run_checked(source)
        self.assertEqual(out, expected)
        self.assertNotIn("borrowed split", report)
        self.assertGreaterEqual(owned_split_calls(rust), 1)
        self.assertNotIn("split parts materialized", report)
        return report, rust

    def check_rejected(self, source, needle):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.compile_source(source, include_tests=False)
        text = str(ctx.exception)
        self.assertIn(needle, text)
        self.assertNotIn("list_str_ref", text)
        self.assertNotIn("str_ref", text)

    def check_runtime_fails(self, source, needle, borrowed):
        rust, compiler = onyx.compile_source(
            source, include_tests=False)
        report = "\n".join(compiler.copy_report())
        if borrowed:
            self.assertIn("borrowed split: 1 site(s)", report)
        else:
            self.assertNotIn("borrowed split", report)
        with tempfile.TemporaryDirectory(
                    ignore_cleanup_errors=True) as tmp:
            exe = prog_path(tmp)
            onyx.rustc_build(rust, exe)
            proc = subprocess.run([exe], capture_output=True,
                                  text=True, encoding="utf-8",
                                  errors="replace")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(needle, proc.stderr)

    # -- 1-16: accepted (borrowed) --------------------------------
    def test_01_workload_pattern(self):
        self.check_borrowed(
            "def work(rounds: int) -> int:\n"
            "    words: list[str] = []\n"
            "    i = 0\n"
            "    while i < 3:\n"
            "        words.append(f\"word{i}\")\n"
            "        i += 1\n"
            "    total = 0\n"
            "    r = 0\n"
            "    while r < rounds:\n"
            "        text = \",\".join(words)\n"
            "        parts = text.split(\",\")\n"
            "        total += len(parts) + len(text.upper())\n"
            "        r += 1\n"
            "    return total\n"
            "print(work(2))\n",
            "40\n")

    def test_02_index_reads(self):
        report, _rust = self.check_borrowed(
            "text = \"a,bb,c\"\n"
            "parts = text.split(\",\")\n"
            "print(parts[0])\n"
            "print(len(parts[-1]))\n"
            "print(parts[len(parts) - 1])\n"
            "print(parts[0] == \"a\")\n"
            "print(parts[1] + \"!\")\n"
            "print(f\"[{parts[2]}]\")\n",
            "a\n1\nc\nTrue\nbb!\n[c]\n")
        # Element reads borrow now: no element-read copy site.
        self.assertNotIn("list element read", report)

    def test_03_store_element_materializes_listed(self):
        report, _rust = self.check_borrowed(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "first = parts[0]\n"
            "print(first)\n"
            "print(len(parts))\n",
            "a\n2\n")
        self.assertIn("implicit read of str", report)

    def test_04_return_element_and_len_with_contracts(self):
        self.check_borrowed(
            "def first(text: str) -> str:\n"
            "    requires len(text) > 0\n"
            "    ensures len(result) >= 0\n"
            "    parts = text.split(\",\")\n"
            "    return parts[0]\n"
            "\n"
            "def count(text: str) -> int:\n"
            "    requires len(text) > 0\n"
            "    ensures result >= 1\n"
            "    parts = text.split(\",\")\n"
            "    return len(parts)\n"
            "\n"
            "print(first(\"a,b\"))\n"
            "print(count(\"a,b,c\"))\n",
            "a\n3\n", sites=2)

    def test_05_for_and_nested_for(self):
        self.check_borrowed(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "out: list[str] = []\n"
            "for p in parts:\n"
            "    print(p)\n"
            "    out.append(p)\n"
            "print(out[1])\n"
            "for p in parts:\n"
            "    for q in parts:\n"
            "        print(p + q)\n",
            "a\nb\nb\naa\nab\nba\nbb\n")

    def test_06_join(self):
        self.check_borrowed(
            "text = \"a,b,c\"\n"
            "parts = text.split(\",\")\n"
            "print(\"-\".join(parts))\n"
            "print(\"+\".join(parts))\n"
            "print(parts[0].join(parts))\n"
            "print(len(parts))\n",
            "a-b-c\na+b+c\naabac\n3\n")

    def test_07_param_source_read_after(self):
        self.check_borrowed(
            "def f(text: str) -> int:\n"
            "    parts = text.split(\",\")\n"
            "    print(text)\n"
            "    print(parts[1])\n"
            "    return len(parts)\n"
            "print(f(\"a,b\"))\n",
            "a,b\nb\n2\n")

    def test_08_annotated_assign(self):
        # Annotated assignment lowers like plain assignment:
        # len-only reads count without materializing parts,
        # a part read keeps the borrowed Vec<&str>.
        report, rust = self.check_borrowed(
            "text = \"a,b\"\n"
            "parts: list[str] = text.split(\",\")\n"
            "print(len(parts))\n",
            "2\n")
        self.assertIn("counted without materializing", report)
        self.assertIn("let parts: i64", rust)
        _report, rust = self.check_borrowed(
            "text = \"a,b\"\n"
            "parts: list[str] = text.split(\",\")\n"
            "print(parts[0])\n",
            "a\n")
        self.assertIn("let parts: Vec<&str>", rust)

    def test_09_split_ws_python_whitespace(self):
        self.check_borrowed(
            "text = \" \\x1c\\x85 a \\x0b\\x0c b \\x1f \"\n"
            "parts = text.split()\n"
            "print(len(parts))\n"
            "print(parts[0])\n"
            "print(parts[1])\n",
            "2\na\nb\n")

    def test_10_separator_forms(self):
        self.check_borrowed(
            "def sep() -> str:\n"
            "    return \";\"\n"
            "text = \"a;b\"\n"
            "s = \";\"\n"
            "p1 = text.split(s)\n"
            "p2 = text.split(sep())\n"
            "print(len(p1) + len(p2))\n",
            "4\n", sites=2)
        self.check_borrowed(
            "text = \",\"\n"
            "parts = text.split(text)\n"
            "print(len(parts))\n",
            "2\n")

    def test_11_branches_loops_early_exit(self):
        self.check_borrowed(
            "text = \"a,b\"\n"
            "if len(text) > 0:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n"
            "q = text.split(\",\")\n"
            "if len(text) > 0:\n"
            "    print(len(q))\n"
            "else:\n"
            "    print(q[0])\n",
            "2\n2\n", sites=2)
        self.check_borrowed(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "i = 0\n"
            "while i < 3:\n"
            "    i += 1\n"
            "    if i == 1:\n"
            "        continue\n"
            "    print(len(parts))\n"
            "    break\n",
            "2\n")

    def test_12_two_splits_and_element_split(self):
        self.check_borrowed(
            "text = \"a,b;c\"\n"
            "p1 = text.split(\",\")\n"
            "p2 = text.split(\";\")\n"
            "print(len(p1) + len(p2))\n",
            "4\n", sites=2)
        _report, rust = self.check_borrowed(
            "text = \"a;b,c\"\n"
            "parts = text.split(\",\")\n"
            "sub = parts[0].split(\";\")\n"
            "print(len(parts) + len(sub))\n"
            "print(sub[1])\n",
            "4\nb\n", sites=1)
        # The element split stays owned beside the borrowed one.
        self.assertEqual(owned_split_calls(rust), 1)

    def test_13_element_contexts(self):
        self.check_borrowed(
            "def show(x: str) -> int:\n"
            "    return len(x)\n"
            "text = \"a,bb\"\n"
            "parts = text.split(\",\")\n"
            "print(show(parts[1]))\n"
            "match parts[0]:\n"
            "    case \"a\":\n"
            "        print(1)\n"
            "    case _:\n"
            "        print(2)\n"
            "d = {parts[0]: 7}\n"
            "print(len(d))\n"
            "xs = [parts[0], parts[1]]\n"
            "print(xs[1])\n",
            "2\n1\n1\nbb\n")

    def test_14_source_writes_before_and_dead_code(self):
        self.check_borrowed(
            "text = \"x\"\n"
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n",
            "2\n")
        self.check_borrowed(
            "text = \"\"\n"
            "i = 0\n"
            "while i < 2:\n"
            "    text = \"a,b\"\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n"
            "    i += 1\n",
            "2\n2\n")
        self.check_borrowed(
            "text = \"a,b\"\n"
            "if False:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n"
            "print(1)\n",
            "1\n")

    def test_15_top_level_test_and_import(self):
        # Top level is every check above; here the embedded-test
        # borrow works but stays out of the program report, and
        # an imported borrow names its file.
        source = ("def main():\n"
                  "    print(1)\n"
                  "\n"
                  "test \"split\":\n"
                  "    text = \"a,b\"\n"
                  "    parts = text.split(\",\")\n"
                  "    assert len(parts) == 2\n")
        _rust, compiler = onyx.compile_source(
            source, include_tests=False)
        with contextlib.redirect_stdout(io.StringIO()):
            passed = onyx.run_embedded_tests(compiler, source)
        self.assertTrue(passed)
        self.assertNotIn("borrowed split",
                         "\n".join(compiler.copy_report()))
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "helper.onx"), "w",
                      encoding="utf-8") as f:
                f.write("def count(text: str) -> int:\n"
                        "    parts = text.split(\",\")\n"
                        "    return len(parts)\n")
            _rust, compiler = onyx.compile_source(
                "import helper\n"
                "\n"
                "def main():\n"
                "    print(helper.count(\"a,b\"))\n",
                include_tests=False, base_dir=tmp)
        self.assertIn("helper.onx line 2: split lowered to "
                      "borrowed parts",
                      "\n".join(compiler.copy_report()))

    def test_16_boundaries(self):
        self.check_borrowed(
            "empty = \"\"\n"
            "p1 = empty.split(\",\")\n"
            "print(len(p1))\n"
            "print(len(p1[0]))\n"
            "text = \"abc\"\n"
            "p2 = text.split(\",\")\n"
            "print(len(p2))\n"
            "edges = \",a,\"\n"
            "p3 = edges.split(\",\")\n"
            "print(len(p3))\n"
            "print(len(p3[0]) + len(p3[2]))\n"
            "arabic = \"أ,ب\"\n"
            "p4 = arabic.split(\",\")\n"
            "print(p4[1])\n",
            "1\n0\n1\n3\n0\nب\n", sites=4)
        self.check_runtime_fails(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(parts[5])\n",
            "list index out of range (line 3)", borrowed=True)

    # -- 17-25: cancelled (owned, works as today) ------------------
    def test_17_result_rebound(self):
        self.check_owned(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n"
            "parts = [\"x\"]\n"
            "print(len(parts))\n",
            "2\n1\n")
        self.check_owned(
            "text = \"a,b\"\n"
            "parts: list[str]\n"
            "if len(text) > 0:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n",
            "2\n")
        self.check_owned(
            "def f(parts: list[str], text: str) -> int:\n"
            "    parts = text.split(\",\")\n"
            "    return len(parts)\n"
            "print(f([\"z\"], \"a,b\"))\n",
            "2\n")
        # Reusing a loop variable's name is rejected today; the
        # cancellation keeps that exact rejection.
        self.check_rejected(
            "text = \"a,b\"\n"
            "for parts in [\"x\"]:\n"
            "    print(parts)\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n",
            "is a loop/match variable")

    def test_18_result_escapes(self):
        self.check_owned(
            "def show(xs: list[str]) -> int:\n"
            "    return len(xs)\n"
            "def zap(mut xs: list[str]) -> int:\n"
            "    xs.append(\"c\")\n"
            "    return len(xs)\n"
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(show(parts))\n"
            "print(zap(parts))\n",
            "2\n3\n")
        self.check_owned(
            "struct Box:\n"
            "    items: list[str]\n"
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "ys = parts.copy()\n"
            "xs = [parts.copy()]\n"
            "d = {\"k\": parts.copy()}\n"
            "bx = Box(items=parts.copy())\n"
            "print(len(ys) + len(xs) + len(d) + len(bx.items))\n",
            "6\n")
        # ok(parts) is rejected today by the alias rule; the
        # cancellation keeps that exact rejection.
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "r = ok(parts)\n"
            "print(1)\n",
            "would alias or silently copy")

    def test_19_result_mutated(self):
        self.check_owned(
            "text = \"b,a\"\n"
            "parts = text.split(\",\")\n"
            "parts.append(\"c\")\n"
            "parts.insert(0, \"z\")\n"
            "parts.sort()\n"
            "parts.reverse()\n"
            "print(parts[0])\n"
            "r = parts.pop()\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "r2 = parts.remove_at(0)\n"
            "match r2:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "parts[0] = \"x\"\n"
            "print(parts[0])\n"
            "print(len(parts))\n",
            "z\na\nz\nx\n2\n")
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "parts += [\"c\"]\n"
            "print(len(parts))\n",
            "arithmetic needs numbers")

    def test_20_source_written_after(self):
        for source, expected in (
                ("text = \"a,b\"\n"
                 "parts = text.split(\",\")\n"
                 "print(len(parts))\n"
                 "text = \"x\"\n"
                 "print(text)\n", "2\nx\n"),
                ("text = \"a,b\"\n"
                 "parts = text.split(\",\")\n"
                 "print(len(parts))\n"
                 "text += \"x\"\n"
                 "print(text)\n", "2\na,bx\n"),
                ("text = \"a,b\"\n"
                 "parts = text.split(\",\")\n"
                 "if len(parts) > 0:\n"
                 "    text = \"x\"\n"
                 "print(text)\n", "x\n"),
                # After the last use still cancels: no liveness
                # analysis in this version, by design.
                ("text = \"a,b\"\n"
                 "parts = text.split(\",\")\n"
                 "print(len(parts))\n"
                 "text = \"x\"\n"
                 "print(1)\n", "2\n1\n"),
                ("text = \"a,b\"\n"
                 "parts = text.split(\",\")\n"
                 "i = 0\n"
                 "while i < 1:\n"
                 "    print(len(parts))\n"
                 "    text = \"x\"\n"
                 "    i += 1\n"
                 "print(text)\n", "2\nx\n")):
            self.check_owned(source, expected)
        # mut/for/match writes to a str source are already
        # rejected today (mut is list/dict/struct only; loop and
        # match variables may not shadow); cancelling keeps
        # those exact errors.
        self.check_rejected(
            "def zap(mut s: str) -> int:\n"
            "    return 1\n"
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(zap(text))\n",
            "mut is only for list, dict or struct")
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n"
            "for text in [\"x\"]:\n"
            "    print(text)\n",
            "would shadow the existing variable")

    def test_21_source_not_local_str(self):
        self.check_owned(
            "struct Box:\n"
            "    name: str\n"
            "def make() -> str:\n"
            "    return \"a,b\"\n"
            "bx = Box(name=\"a,b\")\n"
            "names = [\"a,b\"]\n"
            "words = [\"a\", \"b\"]\n"
            "text = \"a,b\"\n"
            "p1 = bx.name.split(\",\")\n"
            "p2 = names[0].split(\",\")\n"
            "p3 = make().split(\",\")\n"
            "p4 = \"a,b\".split(\",\")\n"
            "p5 = text.upper().split(\",\")\n"
            "p6 = \",\".join(words).split(\",\")\n"
            "print(len(p1) + len(p2) + len(p3) + len(p4)\n"
            "      + len(p5) + len(p6))\n",
            "12\n")
        # Speed slice: a loop-variable source now borrows too
        # (nested split); the value is unchanged.
        self.check_borrowed(
            "names = [\"a,b\"]\n"
            "for text in names:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n",
            "2\n")
        self.check_owned(
            "r = ok(\"a,b\")\n"
            "match r:\n"
            "    case ok(text):\n"
            "        parts = text.split(\",\")\n"
            "        print(len(parts))\n"
            "    case err(e):\n"
            "        print(e)\n",
            "2\n")
        # A mut str parameter cannot be declared today, so a
        # param_mut str source cannot arise; the analysis still
        # guards the kind, and the declaration error is today's.
        self.check_rejected(
            "def f(mut text: str) -> int:\n"
            "    parts = text.split(\",\")\n"
            "    return len(parts)\n"
            "print(f(\"a,b\"))\n",
            "mut is only for list, dict or struct")

    def test_22_separator_mutates_or_mentions(self):
        # The receiver-snapshot family stays owned and correct.
        self.check_owned(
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
        self.check_owned(
            "parts = [\"z\"]\n"
            "text = \"a,b\"\n"
            "parts = text.split(parts[0])\n"
            "print(len(parts))\n",
            "1\n")

    def test_23_result_other_contexts(self):
        self.check_owned(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "print(\"a\" in parts)\n",
            "True\n")
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "match parts:\n"
            "    case _:\n"
            "        print(1)\n",
            "match on a list[str] is not supported")
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "if parts:\n"
            "    print(1)\n",
            "must be bool")
        self.check_rejected(
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "assert parts\n",
            "assert needs a bool")

    def test_24_use_before_def_and_shadowing(self):
        self.check_rejected(
            "text = \"a,b\"\n"
            "i = 0\n"
            "while i < 1:\n"
            "    print(len(parts))\n"
            "    parts = text.split(\",\")\n"
            "    i += 1\n",
            "undefined variable \"parts\"")
        self.check_owned(
            "text = \"a,b\"\n"
            "if len(text) > 0:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n"
            "else:\n"
            "    parts = [\"x\"]\n"
            "    print(len(parts))\n",
            "2\n")
        self.check_owned(
            "text = \"a,b\"\n"
            "if len(text) > 0:\n"
            "    parts = [\"x\"]\n"
            "    print(len(parts))\n"
            "else:\n"
            "    parts = text.split(\",\")\n"
            "    print(len(parts))\n",
            "1\n")

    def test_25_empty_separator_both_paths(self):
        self.check_runtime_fails(
            "text = \"a,b\"\n"
            "parts = text.split(\"\")\n"
            "print(len(parts))\n",
            "split separator must not be empty (line 2)",
            borrowed=True)
        self.check_runtime_fails(
            "text = \"a,b\"\n"
            "sep = \"\"\n"
            "parts = text.split(sep)\n"
            "print(len(parts))\n",
            "split separator must not be empty (line 3)",
            borrowed=True)
        self.check_runtime_fails(
            "text = \"a,b\"\n"
            "parts = text.split(\"\")\n"
            "parts.append(\"c\")\n"
            "print(len(parts))\n",
            "split separator must not be empty (line 2)",
            borrowed=False)

    # -- 26: today's rejections stay rejections --------------------
    def test_26_rejections_unchanged(self):
        # Returning a local split list (Claude fix 3, move) and
        # printing it (fix 4) are accepted now; both are covered
        # in tests/test_claude_fixes.py.  The rejections below
        # are unchanged.
        cases = (
            ("text = \"a,b\"\n"
             "parts = text.split(\",\")\n"
             "q = parts\n"
             "print(len(q))\n",
             "would alias or silently copy"),
            ("text = \"a,b\"\n"
             "parts = text.split(\",\")\n"
             "print(parts == parts)\n",
             "comparing a list[str] with a list[str]"),
            ("text = \"a,b\"\n"
             "parts = text.split(\",\")\n"
             "q = parts.split(\",\")\n"
             "print(len(q))\n",
             "split() needs a string, got list[str]"),
            ("text = \"a,b\"\n"
             "if len(text) > 0:\n"
             "    parts = text.split(\",\")\n"
             "    print(len(parts))\n"
             "print(len(parts))\n",
             "was created inside a block"),
            ("text = \"a,b\"\n"
             "parts = text.split(\",\", \";\")\n"
             "print(len(parts))\n",
             "split() takes no argument"),
            ("xs = [1]\n"
             "parts = xs.split(\",\")\n"
             "print(len(parts))\n",
             "split() needs a string, got list[int]"),
            ("def zap(mut xs: list[str]) -> int:\n"
             "    return len(xs)\n"
             "text = \"a,b\"\n"
             "parts = text.split(\",\")\n"
             "print(zap(parts[0]))\n",
             "pass a variable"),
        )
        for source, needle in cases:
            with self.subTest(needle=needle):
                self.check_rejected(source, needle)

    # -- 27: differential cases exist (run by the tool itself) -----
    def test_27_differential_borrowed_cases_present(self):
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "tools", "differential.py")
        spec = importlib.util.spec_from_file_location(
            "onyx_differential", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        names = [name for name, _src in module.CASES]
        self.assertIn("string_split_borrowed_pattern", names)
        self.assertIn("string_split_ws_borrowed_pattern", names)

    # -- 28: separator kinds on the fast split paths --------------
    # __onyx_split/__onyx_split_ref dispatch at runtime: a
    # one-byte (ASCII) separator splits on the char pattern, a
    # multi-byte separator (one Unicode char or several) on the
    # &str pattern, both into a bounded capacity estimate with
    # no matches() pre-scan. Every kind must give CPython's
    # parts on both the borrowed and the owned path, and the
    # empty separator must still fail on both (test_25 covers
    # the literal/variable borrowed forms).
    def test_28_separator_kinds_borrowed_and_owned(self):
        _report, rust = self.check_borrowed(
            "text = \"a,bb,,c,\"\n"
            "p1 = text.split(\",\")\n"
            "print(len(p1))\n"
            "print(len(p1[2]))\n"
            "print(\"-\".join(p1))\n"
            "multi = \"a::b::::c\"\n"
            "p2 = multi.split(\"::\")\n"
            "print(len(p2))\n"
            "print(p2[1])\n"
            "print(len(p2[2]))\n"
            "overlap = \"aaaa\"\n"
            "p3 = overlap.split(\"aa\")\n"
            "print(len(p3))\n"
            "uni = \"aébé\"\n"
            "p4 = uni.split(\"é\")\n"
            "print(len(p4))\n"
            "print(p4[1])\n"
            "arabic = \"أ،ب،ج\"\n"
            "p5 = arabic.split(\"،\")\n"
            "print(len(p5))\n"
            "print(p5[1])\n"
            "emoji = \"🦅,x\"\n"
            "p6 = emoji.split(\",\")\n"
            "print(len(p6[0]))\n",
            "5\n0\na-bb--c-\n4\nb\n0\n3\n3\nb\n3\nب\n1\n",
            sites=6)
        # The fast paths are really the generated ones: bounded
        # capacity estimate, one-byte char dispatch, and no
        # matches() pre-scan in the split helpers -- matches()
        # appears only in __onyx_split_count, where counting
        # matches is the whole operation (the len-only p3).
        self.assertIn("__onyx_split_capacity", rust)
        self.assertIn("sep.as_bytes()[0] as char", rust)
        self.assertEqual(rust.count("s.matches(sep)"), 1)
        # Separator kind is a runtime property: variable and
        # call-result separators of each kind dispatch the same.
        self.check_borrowed(
            "def sep() -> str:\n"
            "    return \"::\"\n"
            "text = \"a::b,c\"\n"
            "s = \",\"\n"
            "p1 = text.split(s)\n"
            "p2 = text.split(sep())\n"
            "e = \"é\"\n"
            "uni = \"aéb\"\n"
            "p3 = uni.split(e)\n"
            "print(len(p1) + len(p2) + len(p3))\n",
            "6\n", sites=3)
        # Owned path (append forces materialized parts): same
        # kinds, same parts.
        self.check_owned(
            "text = \"a,bb,,c,\"\n"
            "p1 = text.split(\",\")\n"
            "p1.append(\"z\")\n"
            "print(len(p1))\n"
            "print(\"-\".join(p1))\n"
            "multi = \"aaa\"\n"
            "p2 = multi.split(\"aa\")\n"
            "p2.append(\"z\")\n"
            "print(len(p2))\n"
            "print(p2[1])\n"
            "uni = \"aébé\"\n"
            "p3 = uni.split(\"é\")\n"
            "p3.append(\"z\")\n"
            "print(len(p3))\n"
            "print(p3[1])\n",
            "6\na-bb--c--z\n3\na\n4\nb\n")
        # Empty separator from a variable on the owned path
        # fails with the same message and line as borrowed.
        self.check_runtime_fails(
            "text = \"a,b\"\n"
            "sep = \"\"\n"
            "parts = text.split(sep)\n"
            "parts.append(\"c\")\n"
            "print(len(parts))\n",
            "split separator must not be empty (line 3)",
            borrowed=False)


class BorrowedOwnedUnifyTest(unittest.TestCase):
    """Independent-review break 1: a conditional mixing a borrowed
    str (split part / loop variable, internal str_ref) with an
    owned str was rejected as "str and str", although the owned
    lowering of the same program works.  The borrowed branch now
    materializes inside its branch, listed in the copy report,
    in every context: plain ternary, return, join receiver, list
    literal and for-loop variable.  Same output borrowed or owned.
    """

    def test_ternary_both_orders_borrowed_equals_owned(self):
        source = (
            "text = \"a,b\"\n"
            "parts = text.split(\",\")\n"
            "owned = \"z\"\n"
            "print(parts[0] if True else owned)\n"
            "print(parts[1] if False else owned)\n"
            "print(owned if True else parts[0])\n"
            "print(owned if False else parts[1])\n"
            "x = parts[0] if len(parts) > 1 else owned\n"
            "print(x)\n")
        out, report, _rust = run_checked(source)
        self.assertEqual(out, "a\nz\nz\nb\na\n")
        self.assertIn("borrowed split: 1 site(s)", report)
        # Materializing the borrowed branch is a listed copy.
        self.assertIn("implicit read of str", report)
        self.assertNotIn("split parts materialized", report)
        # Forcing the owned lowering (append escapes the whitelist)
        # must produce byte-identical output.
        owned_out, owned_report, _ = run_checked(
            source + "parts.append(\"q\")\n")
        self.assertEqual(owned_out, out)
        self.assertNotIn("borrowed split", owned_report)

    def test_ternary_in_return_join_list_and_for(self):
        out, report, _rust = run_checked(
            "def pick(flag: bool) -> str:\n"
            "    text = \"a,b\"\n"
            "    parts = text.split(\",\")\n"
            "    owned = \"z\"\n"
            "    return parts[0] if flag else owned\n"
            "\n"
            "text = \"x-y\"\n"
            "parts = text.split(\"-\")\n"
            "owned = \"-\"\n"
            "flag = True\n"
            "xs = [\"p\", \"q\"]\n"
            "print(pick(True))\n"
            "print(pick(False))\n"
            "print((parts[0] if flag else owned).join(xs))\n"
            "print((owned if flag else parts[1]).join(xs))\n"
            "ys = [parts[1] if flag else owned, \"r\"]\n"
            "print(ys[0])\n"
            "r: result[str] = ok(\"m\")\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v if flag else owned)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "for w in parts:\n"
            "    z = w if flag else owned\n"
            "    print(z)\n")
        self.assertEqual(out, "a\nz\npxq\np-q\ny\nm\nx\ny\n")
        self.assertIn("borrowed split: 2 site(s)", report)
        self.assertIn("implicit read of str", report)
        self.assertNotIn("split parts materialized", report)

    def test_loop_variable_over_owned_list_mixes(self):
        out, _compiler = run_program(
            "words = [\"a\", \"b\"]\n"
            "owned = \"z\"\n"
            "flag = False\n"
            "for w in words:\n"
            "    print(w if flag else owned)\n"
            "    print(owned if flag else w)\n")
        self.assertEqual(out, "z\na\nz\nb\n")

    def test_two_borrowed_splits_on_one_line_count_two(self):
        # Review break 3: the borrowed-split dedup key was
        # (file, line), so two splits on one line counted as one
        # site.  Inside a loop body the same two sites are
        # regenerated by the fixpoint and must still count two,
        # not one and not four.
        out, report, _rust = run_checked(
            "text = \"a,b;c,d\"\n"
            "for i in range(2):\n"
            "    p1 = text.split(\",\"); p2 = text.split(\";\")\n"
            "    print(len(p1))\n"
            "    print(len(p2))\n")
        self.assertEqual(out, "3\n2\n3\n2\n")
        self.assertIn("borrowed split: 2 site(s)", report)
        self.assertEqual(report.count("split lowered to borrowed"), 2)
        self.assertIn('for "p1"', report)
        self.assertIn('for "p2"', report)


class InternalTypeLeakTest(unittest.TestCase):
    """Independent-review break 2: internal type spellings
    (str_ref / list_str_ref / list_int / ...) leaked into error
    messages through raw {t} interpolation.  Every such site now
    goes through disp_type (verifier._disp_type there)."""

    def check_rejected(self, source, needle):
        with self.assertRaises(onyx.OnyxError) as ctx:
            onyx.compile_source(source, include_tests=False)
        text = str(ctx.exception)
        self.assertIn(needle, text)
        for leak in ("str_ref", "list_str", "list_int", "dict<"):
            self.assertNotIn(leak, text)

    def test_borrowed_part_in_error_messages(self):
        head = "text = \"a,b\"\nparts = text.split(\",\")\n"
        cases = [
            (head + "print(abs(parts[0]))\n",
             "abs needs a number, got str"),
            (head + "print(bool(parts[0]))\n",
             "cannot convert str to bool"),
            (head + "print(parts[0] - 1)\n",
             "arithmetic needs numbers, got str and int"),
            (head + "print(1 - parts[0])\n",
             "arithmetic needs numbers, got int and str"),
            (head + "print(parts[0] if True else 1)\n",
             "conditional branches have different types: "
             "str and int"),
            (head + "print(float(parts))\n",
             "cannot convert list[str] to float"),
            ("xs = [1]\nprint(int(xs))\n",
             "cannot convert list[int] to int"),
            ("def f() -> list[str]:\n    return\nprint(1)\n",
             "must return a list[str]"),
            ("def f(flag: bool):\n"
             "    if flag:\n"
             "        return [1]\n"
             "    return \"x\"\n"
             "print(1)\n",
             "inconsistent types ['list[int]', 'str']"),
        ]
        for source, needle in cases:
            with self.subTest(needle=needle):
                self.check_rejected(source, needle)

    def test_verifier_disp_type_never_leaks(self):
        import verifier
        self.assertEqual(verifier._disp_type("str_ref"), "str")
        self.assertEqual(verifier._disp_type("list_str_ref"),
                         "list[str]")
        self.assertEqual(
            verifier._disp_type("dict<list_str,int>"),
            "dict[list[str], int]")
        self.assertEqual(
            verifier._disp_type("list_dict<str,list_int>"),
            "list[dict[str, list[int]]]")


class StringLenCountTest(unittest.TestCase):
    """len(str) counts characters via __onyx_char_count: exact
    byte length on ASCII, chars().count() otherwise. ASCII,
    Arabic, emoji, late-non-ASCII, upper-expansion and every
    borrow shape (name, field, element, borrowed element,
    literal, fresh upper result) must keep CPython's count."""

    def test_len_char_count_kinds(self):
        out, _report, rust = run_checked(
            BOX +
            "text = \"hello\"\n"
            "print(len(text))\n"
            "print(len(\"\"))\n"
            "print(len(\"مرحبا\"))\n"
            "print(len(\"a🦅b\"))\n"
            "late = \"xxxxé\"\n"
            "print(len(late))\n"
            "print(len(\"Hello\".upper()))\n"
            "print(len(\"straße\".upper()))\n"
            "bx = Box(name=\"abcd\", sep=\",\")\n"
            "print(len(bx.name))\n"
            "names = [\"abc\", \"de\"]\n"
            "print(len(names[0]))\n"
            "pair = \"a,bb\"\n"
            "parts = pair.split(\",\")\n"
            "print(len(parts[1]))\n")
        self.assertEqual(out, "5\n0\n5\n3\n5\n5\n7\n4\n3\n2\n")
        self.assertIn("__onyx_char_count", rust)


    def test_borrowed_struct_iteration_scalar_fields(self):
        # for pt in pts reading only fields borrows each
        # element: no cloned Particle (and no cloned name
        # String) per iteration, and no copy site -- including
        # reading the String field in place.  Escaping the
        # whole struct keeps the cloned lowering, listed.
        head = ("struct Pt:\n"
                "    name: str\n"
                "    x: int\n"
                "\n"
                "pts: list[Pt] = [Pt(name=\"a\", x=1), "
                "Pt(name=\"bb\", x=2)]\n")
        out, report, rust = run_checked(
            head +
            "total = 0\n"
            "for pt in pts:\n"
            "    total += pt.x\n"
            "print(total)\n")
        self.assertEqual(out, "3\n")
        self.assertIn("copies: none", report)
        self.assertNotIn(".cloned()", rust.split("fn main")[1])
        out, report, _rust = run_checked(
            head +
            "for pt in pts:\n"
            "    print(pt.name)\n")
        self.assertEqual(out, "a\nbb\n")
        self.assertIn("copies: none", report)
        out, report, _rust = run_checked(
            head +
            "copies: list[Pt] = []\n"
            "for pt in pts:\n"
            "    copies.append(pt.copy())\n"
            "print(copies[1].x)\n")
        self.assertEqual(out, "2\n")
        self.assertIn("list element read of Pt", report)


class LenFusionTest(unittest.TestCase):
    """len(s.upper()) / len(s.lower()) / len(s.split(...))
    compute the count by scanning, with no materialized
    string or parts list, and exactly CPython's count:
    case expansions (sharp s, ligatures, dotted capital I),
    CPython exception chars Rust maps differently, Greek
    sigma context (which sigma, never how many), overlapping
    and multi-byte separators, empty text, whitespace split.
    A split result read only through len() is counted the
    same way; any other read keeps the borrowed parts."""

    def test_len_upper_lower_counts(self):
        out, _report, rust = run_checked(
            "print(len(\"Hello\".upper()))\n"
            "print(len(\"straße\".upper()))\n"
            "print(len(\"straße\".lower()))\n"
            "print(len(\"\ufb00\u0149\u01f0\u0390\u0587\".upper()))\n"
            "print(len(\"\u019bx\".upper()))\n"
            "print(len(\"\".upper()))\n"
            "print(len(\"مرحبا\".upper()))\n"
            "print(len(\"\u0130\u03a3\u03a3\".lower()))\n"
            "print(len(\"\u039f\u03a3\".lower()))\n"
            "print(len(\"\u1c89\u1c8a\".lower()))\n"
            "text = \"AbC\"\n"
            "print(len(text.lower()) + len(text.upper()))\n")
        self.assertEqual(out, "5\n7\n6\n11\n2\n0\n5\n4\n2\n2\n6\n")
        self.assertIn("__onyx_upper_char_count", rust)
        self.assertIn("__onyx_lower_char_count", rust)

    def test_case_exception_arms_cannot_drift(self):
        # The count helpers duplicate the case helpers'
        # CPython exception arms; pin the lists equal so a
        # future table update cannot change one without the
        # other and silently split len(s.upper()) from
        # len of the string s.upper() builds.
        import re
        prelude = onyx.prelude()

        def arms(fn):
            body = re.search(
                r"fn " + fn + r"\(s: &str\).*?\n\}\n",
                prelude, re.S).group(0)
            return re.findall(r"'(\\u\{[0-9a-f]+\})' =>", body)

        self.assertEqual(arms("__onyx_upper"),
                         arms("__onyx_upper_char_count"))
        self.assertEqual(arms("__onyx_lower"),
                         arms("__onyx_lower_char_count"))
        self.assertGreater(len(arms("__onyx_upper")), 50)

    def test_len_split_counts(self):
        out, _report, rust = run_checked(
            "print(len(\"a,bb,,c,\".split(\",\")))\n"
            "print(len(\"\".split(\",\")))\n"
            "print(len(\"aaa\".split(\"aa\")))\n"
            "print(len(\"aébé\".split(\"é\")))\n"
            "print(len(\"xyz\".split(\"q\")))\n"
            "print(len(\"  a  b\\tc\\n\".split()))\n"
            "print(len(\"\".split()))\n"
            "print(len(\"   \".split()))\n"
            "sep = \",\"\n"
            "text = \"x,y,z\"\n"
            "print(len(text.split(sep)))\n")
        self.assertEqual(out, "5\n1\n2\n3\n1\n3\n0\n0\n3\n")
        self.assertIn("__onyx_split_count", rust)
        self.assertIn("__onyx_split_ws_count", rust)

    def test_counted_split_variable(self):
        out, report, rust = run_checked(
            "text = \"a,bb,c\"\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n"
            "print(len(parts) + 10)\n"
            "ws = \" one two  three \"\n"
            "pieces = ws.split()\n"
            "print(len(pieces))\n")
        self.assertEqual(out, "3\n13\n3\n")
        self.assertIn("counted without materializing", report)
        self.assertIn("__onyx_split_count", rust)
        self.assertNotIn("Vec<&str> = ", rust.split(
            "fn main")[1] if "fn main" in rust else rust)

    def test_split_read_beyond_len_stays_borrowed(self):
        out, report, rust = run_checked(
            "text = \"a,bb,c\"\n"
            "parts = text.split(\",\")\n"
            "print(len(parts))\n"
            "print(parts[1])\n")
        self.assertEqual(out, "3\nbb\n")
        self.assertIn("split lowered to borrowed parts", report)
        self.assertNotIn("counted without materializing", report)
        self.assertIn("__onyx_split_ref", rust)

    def test_len_fusion_errors_unchanged(self):
        for source, needle in [
                ("x = 5\nprint(len(x.upper()))\n",
                 "upper() needs a string, got int"),
                ("x = 5\nprint(len(x.split(\",\")))\n",
                 "split() needs a string, got int"),
                ("text = \"a\"\nprint(len(text.upper(1)))\n",
                 "upper() takes no arguments"),
                ("text = \"a\"\n"
                 "print(len(text.split(\",\", \";\")))\n",
                 "split() takes no argument"),
                ("text = \"a\"\nprint(len(text.split(5)))\n",
                 "split(sep) needs a string separator")]:
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.compile_source(source, include_tests=False)
            self.assertIn(needle, str(ctx.exception))

    def test_counted_split_empty_separator_fails(self):
        rust, _compiler = onyx.compile_source(
            "text = \"a,b\"\nsep = \"\"\n"
            "parts = text.split(sep)\nprint(len(parts))\n",
            include_tests=False)
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            exe = prog_path(tmp)
            onyx.rustc_build(rust, exe)
            proc = subprocess.run([exe], capture_output=True,
                                  text=True, encoding="utf-8",
                                  errors="replace")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("split separator must not be empty (line 3)",
                      proc.stderr)


class IndexCheckSharingTest(unittest.TestCase):
    """pts[j].x = pts[j].x + pts[j].vx resolves the index
    once when the RHS is pure and starts with that element;
    a call in the RHS, or an earlier RHS failure, keeps the
    ordinary per-read checks and Python's failure order."""

    PT = ("struct Pt:\n"
          "    x: int\n"
          "    vx: int\n"
          "\n")

    def test_shared_index_values_and_code(self):
        out, _report, rust = run_checked(
            self.PT +
            "pts: list[Pt] = []\n"
            "i = 0\n"
            "while i < 3:\n"
            "    pts.append(Pt(x=i, vx=2))\n"
            "    i += 1\n"
            "j = -1\n"
            "pts[j].x = pts[j].x + pts[j].vx\n"
            "j = 0\n"
            "while j < 3:\n"
            "    pts[j].x += pts[j].vx\n"
            "    j += 1\n"
            "print(pts[0].x + pts[1].x + pts[2].x)\n")
        self.assertEqual(out, "11\n")
        main = rust.split("fn main")[1]
        # Two statements share their index: one bounds check
        # each; the final print reads three elements
        # separately (three more checks). Speed slice: the
        # while j < 3 field loop converts to iter_mut, so it
        # emits no index check at all (was one shared check).
        self.assertEqual(main.count("__onyx_index_usize"), 4)

    def test_call_in_rhs_keeps_per_read_checks(self):
        out, _report, rust = run_checked(
            self.PT +
            "def grow(mut pts: list[Pt]) -> int:\n"
            "    pts.append(Pt(x=9, vx=1))\n"
            "    return 10\n"
            "\n"
            "pts: list[Pt] = [Pt(x=1, vx=2)]\n"
            "j = 0\n"
            "pts[j].x = pts[j].x + grow(pts)\n"
            "print(pts[0].x)\n"
            "print(len(pts))\n")
        self.assertEqual(out, "11\n2\n")
        main = rust.split("fn main")[1]
        self.assertGreater(main.count("__onyx_index_usize"), 2)

    def run_failing(self, source):
        rust, _compiler = onyx.compile_source(
            source, include_tests=False)
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            exe = prog_path(tmp)
            onyx.rustc_build(rust, exe)
            return subprocess.run([exe], capture_output=True,
                                  text=True, encoding="utf-8",
                                  errors="replace")

    def test_first_failure_order_preserved(self):
        # Out-of-range element is the leftmost operand: the
        # index failure comes first, as in Python.
        proc = self.run_failing(
            self.PT +
            "pts: list[Pt] = [Pt(x=1, vx=2)]\n"
            "j = 5\n"
            "pts[j].x = pts[j].x // 0\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("list index out of range (line 7)",
                      proc.stderr)
        # Division is leftmost: it fails before the index is
        # ever read, so no sharing may preempt it.
        proc = self.run_failing(
            self.PT +
            "pts: list[Pt] = [Pt(x=1, vx=2)]\n"
            "j = 5\n"
            "pts[j].x = 1 // 0 + pts[j].x\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("division by zero (line 7)", proc.stderr)


class ReadOnlyOperandBorrowTest(unittest.TestCase):
    """Adversarial milestone-4 review (2026-12-31): comparison,
    `in`, print/str()/f-string, int()/float() parsing and
    string += only read their operand, but cloned it first --
    s == t cloned both strings (73x hand-written Rust in a
    loop), "a" in xs cloned the whole list (24x), "ell" in s
    cloned s (8x), print(s)/print(xs)/print(p) cloned the
    value, int(s) cloned before parsing, s += t cloned t and
    s += "x" allocated a temp String per evaluation.  Dict
    iteration collected a Vec and cloned every string key
    (4.7x), struct iteration cloned the element when a String
    field was read in place (2.9x), and a transient split
    (for/index/join/in) allocated a String per part (2.6x).
    All borrow now; a later operand that may mutate the root
    snapshot-clones first, listed, with Python's value and
    evaluation order unchanged."""

    def check(self, source, expected, copies="copies: none"):
        out, report, rust = run_checked(source)
        self.assertEqual(out, expected)
        self.assertIn(copies, report)
        return report, rust

    def test_compare_and_in_borrow(self):
        _report, rust = self.check(
            's = "hello world"\n'
            't = "hello world"\n'
            'xs = ["a", "b"]\n'
            'd = {"a": 1}\n'
            'print(s == t)\n'
            'print(s < "z")\n'
            'print(xs[0] == "a")\n'
            'print("a" in xs)\n'
            'print("z" not in xs)\n'
            'print("a" in d)\n'
            'print("world" in s)\n'
            'for w in xs:\n'
            '    print(w in xs)\n'
            '    print(w in d)\n',
            "True\nTrue\nTrue\nTrue\nTrue\nTrue\nTrue\n"
            "True\nTrue\nTrue\nFalse\n")
        main = rust.split("fn main")[1]
        self.assertNotIn(".clone()", main)

    def test_compare_snapshot_when_right_mutates_left(self):
        out, report, _rust = run_checked(
            BOX +
            "def zap(mut bx: Box) -> str:\n"
            '    bx.name = "changed"\n'
            '    return "orig"\n'
            "\n"
            'bx = Box(name="orig", sep=",")\n'
            "print(bx.name == zap(bx))\n"
            "print(bx.name)\n")
        self.assertEqual(out, "True\nchanged\n")
        self.assertIn("field read of str", report)

    def test_print_str_fstring_borrow(self):
        _report, rust = self.check(
            's = "hi"\n'
            'xs = ["a", "bb"]\n'
            'd = {"a": 1}\n'
            "print(s)\n"
            "print(str(s))\n"
            'print(f"{s}!")\n'
            "print(xs)\n"
            "print(str(xs))\n"
            "print(d)\n"
            "print(True, 1.5, 3)\n",
            "hi\nhi\nhi!\n['a', 'bb']\n['a', 'bb']\n"
            "{'a': 1}\nTrue 1.5 3\n")
        self.assertNotIn(".clone()", rust.split("fn main")[1])

    def test_print_snapshot_when_later_arg_mutates(self):
        out, report, _rust = run_checked(
            BOX +
            "def zap(mut bx: Box) -> str:\n"
            '    bx.name = "changed"\n'
            '    return "!"\n'
            "\n"
            'bx = Box(name="orig", sep=",")\n'
            "print(bx.name, zap(bx))\n"
            'print(f"{bx.name}{zap(bx)}")\n'
            "print(bx.name)\n")
        self.assertEqual(out, "orig !\nchanged!\nchanged\n")
        self.assertIn("field read of str", report)

    def test_conversion_borrows(self):
        self.check(
            's = "42"\n'
            'f = "1.5"\n'
            "print(int(s) + 1)\n"
            "print(float(f))\n"
            'print(int("7"))\n',
            "43\n1.5\n7\n")

    def test_aug_concat_borrows_rhs(self):
        out, report, rust = run_checked(
            's = "a"\n'
            't = "b"\n'
            "s += t\n"
            's += "x"\n'
            "s += s\n"
            "print(s)\n")
        self.assertEqual(out, "abxabx\n")
        # Only s += s snapshot-clones, listed.
        self.assertIn("copies: 1 site(s)", report)
        self.assertIn("implicit read of str", report)
        main = rust.split("fn main")[1]
        self.assertEqual(main.count(".clone()"), 1)
        self.assertNotIn('"x".to_string()', main)

    def test_place_aug_concat_borrows_rhs(self):
        out, report, _rust = run_checked(
            BOX +
            'bx = Box(name="hi", sep=",")\n'
            'bx.name += "!"\n'
            't = "?"\n'
            "bx.name += t\n"
            "bx.name += bx.sep\n"
            "print(bx.name)\n")
        self.assertEqual(out, "hi!?,\n")
        # Only bx.name += bx.sep snapshot-clones, listed.
        self.assertIn("copies: 1 site(s)", report)
        self.assertIn("field read of str", report)

    def test_dict_iteration_borrows(self):
        _report, rust = self.check(
            'd = {"a": "x", "bb": "yy"}\n'
            "for k in d:\n"
            "    print(k, len(k))\n"
            "for k in d.keys():\n"
            "    print(k.upper())\n"
            "for v in d.values():\n"
            "    print(len(v))\n",
            "a 1\nbb 2\nA\nBB\n1\n2\n")
        main = rust.split("fn main")[1]
        self.assertNotIn(".collect", main)
        self.assertNotIn(".clone()", main)

    def test_dict_value_materializes_listed(self):
        out, report, _rust = run_checked(
            'd = {"a": "x"}\n'
            "for v in d.values():\n"
            "    s = v\n"
            "    print(s)\n")
        self.assertEqual(out, "x\n")
        self.assertIn("implicit read of str", report)

    def test_struct_iteration_string_field_borrows(self):
        self.check(
            "struct Pt:\n"
            "    name: str\n"
            "    x: int\n"
            "\n"
            'pts = [Pt(name="aa", x=1), Pt(name="bbb", x=2)]\n'
            "total = 0\n"
            "for pt in pts:\n"
            "    total += len(pt.name) + pt.x\n"
            "    print(pt.name.upper())\n"
            "print(total)\n",
            "AA\nBBB\n8\n")

    def test_transient_split_borrows(self):
        _report, rust = self.check(
            's = "a,bb,c"\n'
            'for p in s.split(","):\n'
            "    print(p, len(p))\n"
            'print(";".join(s.split(",")))\n'
            'print("bb" in s.split(","))\n'
            'print("z" not in s.split(","))\n',
            "a 1\nbb 2\nc 1\na;bb;c\nTrue\nTrue\n")
        main = rust.split("fn main")[1]
        self.assertIn("__onyx_split_ref", main)
        self.assertNotIn("__onyx_split(", main)

    def test_transient_split_index_borrows_one_part(self):
        out, report, rust = run_checked(
            's = "a,bb,c"\n'
            'print(s.split(",")[1])\n'
            'print(s.split(",")[-1])\n')
        self.assertEqual(out, "bb\nc\n")
        # Speed slice: printing the transient part borrows it;
        # no materialized copy remains.
        self.assertIn("copies: none", report)
        self.assertNotIn("__onyx_split(",
                         rust.split("fn main")[1])

    def test_transient_split_body_writes_source_owned(self):
        # Python materialized the parts before the body ran,
        # so writing the source inside keeps seeing old parts:
        # the owned lowering, never a rejection or new text.
        self.check(
            's = "a,b"\n'
            'for p in s.split(","):\n'
            '    s = "x,y,z"\n'
            "    print(p)\n"
            "print(s)\n",
            "a\nb\nx,y,z\n")

    def test_transient_split_fresh_source(self):
        self.check(
            "def make() -> str:\n"
            '    return "x,y"\n'
            "\n"
            'for p in make().split(","):\n'
            "    print(p)\n"
            'print("-".join(make().split(",")))\n',
            "x\ny\nx-y\n")



    def test_dict_key_borrows(self):
        out, report, rust = run_checked(
            'd = {"hello": 1, "x": 2}\n'
            's = "hello"\n'
            "r = d[s]\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            'r = d["x"]\n'
            "match r:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "r = d.remove(s)\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v)\n"
            "    case err(e):\n"
            "        print(e)\n"
            "print(len(d))\n")
        self.assertEqual(out, "1\n2\n1\n1\n")
        self.assertIn("copies: none", report)
        self.assertNotIn("s.clone()", rust.split("fn main")[1])

    def test_match_subject_borrows(self):
        self.check(
            's = "hello"\n'
            "match s:\n"
            '    case "hello":\n'
            "        print(1)\n"
            "    case _:\n"
            "        print(0)\n"
            "match s:\n"
            "    case x:\n"
            "        print(x, len(x))\n",
            "1\nhello 5\n")
        out, report, _rust = run_checked(
            "def f() -> result[str]:\n"
            '    return ok("hello")\n'
            "\n"
            "r = f()\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(len(v), v.upper())\n"
            "        t = v\n"
            "        print(t)\n"
            "    case err(e):\n"
            "        print(e)\n")
        self.assertEqual(out, "5 HELLO\nhello\n")
        # Only t = v materializes, listed.
        self.assertIn("copies: 1 site(s)", report)
        self.check(
            "def g() -> result[int]:\n"
            '    return err("bad")\n'
            "\n"
            "r = g()\n"
            "match r:\n"
            "    case ok(v):\n"
            "        print(v + 1)\n"
            "    case err(e):\n"
            "        print(e, len(e))\n",
            "bad 3\n")




if __name__ == "__main__":
    unittest.main()
