"""Speed slice tests: nested borrowed split, immediate element
consumption, concatenation chains, index-loop iter_mut, and the
reshaped overflow helpers.

Every case pins values (and, where the lowering is the point,
the generated shape): a borrow the analysis wrongly accepted
fails here as a rustc rejection, and a fallback that silently
changed a value fails the output assertion.  Escape and
source-mutation cases are permanent: they must keep the owned
lowering or materialize exactly the escaping part, listed.
"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import onyx  # noqa: E402


def prog_path(tmp):
    return os.path.join(
        tmp, "prog.exe" if sys.platform == "win32" else "prog")


def run_checked(source, overflow_checks=True):
    rust, compiler = onyx.compile_source(
        source, include_tests=False,
        overflow_checks=overflow_checks)
    onyx._assert_no_unsafe(rust)
    with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
        exe = prog_path(tmp)
        onyx.rustc_build(rust, exe)
        proc = subprocess.run([exe], capture_output=True,
                              text=True, encoding="utf-8",
                              errors="replace")
    return (proc.returncode, proc.stdout, proc.stderr,
            "\n".join(compiler.copy_report()), rust)


def user_code(rust):
    for marker in ("fn __onyx_user_main", "fn main"):
        pos = rust.rfind(marker)
        if pos >= 0:
            return rust[pos:]
    return rust


class NestedSplitTest(unittest.TestCase):
    def test_inner_split_borrows_and_element_consumption(self):
        rc, out, err, report, _rust = run_checked(
            'text = "a,1\\nb,22\\nc,333"\n'
            'total = 0\n'
            'for line in text.split("\\n"):\n'
            '    f = line.split(",")\n'
            '    match parse_int(f[1]):\n'
            '        case ok(v):\n'
            '            total += v + len(f[0])\n'
            '        case err(e):\n'
            '            print(e)\n'
            'print(total)\n')
        self.assertEqual((rc, out), (0, "359\n"), err)
        self.assertIn("borrowed split: 1 site(s)", report)
        self.assertIn("copies: none", report)

    def test_inner_split_counted_and_whitespace(self):
        rc, out, err, report, _rust = run_checked(
            'text = "a,b,c\\nd  e"\n'
            'for line in text.split("\\n"):\n'
            '    f = line.split(",")\n'
            '    print(len(f))\n'
            '    g = line.split()\n'
            '    print(g[0])\n')
        self.assertEqual((rc, out), (0, "3\na,b,c\n1\nd\n"), err)
        self.assertIn("counted without materializing", report)

    def test_escaping_element_materializes_listed(self):
        rc, out, err, report, _rust = run_checked(
            'text = "a,1\\nb,2"\n'
            'kept: list[str] = []\n'
            'for line in text.split("\\n"):\n'
            '    f = line.split(",")\n'
            '    kept.append(f[0])\n'
            'print(kept[1])\n')
        self.assertEqual((rc, out), (0, "b\n"), err)
        self.assertIn("borrowed split: 1 site(s)", report)
        self.assertIn("implicit read of str", report)

    def test_escaping_list_stays_owned(self):
        rc, out, err, report, _rust = run_checked(
            'def show(xs: list[str]) -> int:\n'
            '    return len(xs)\n'
            'text = "a,b\\nc,d"\n'
            'for line in text.split("\\n"):\n'
            '    f = line.split(",")\n'
            '    print(show(f))\n')
        self.assertEqual((rc, out), (0, "2\n2\n"), err)
        self.assertNotIn("borrowed split", report)

    def test_source_written_in_body_keeps_outer_owned(self):
        # The outer parts were materialized before the write,
        # so the loop still sees the original lines; the
        # inner split borrows the owned element.
        rc, out, err, _report, _rust = run_checked(
            'text = "a,b\\nc,d"\n'
            'for line in text.split("\\n"):\n'
            '    f = line.split(",")\n'
            '    print(f[0])\n'
            '    text = "x,y"\n'
            'print(text)\n')
        self.assertEqual((rc, out), (0, "a\nc\nx,y\n"), err)

    def test_place_write_in_body_keeps_outer_owned(self):
        # Review 2027-01-02: a place target (bx.name = ...,
        # rows[0] = ..., +=) writes through the split source
        # root while the root Name stays ctx=Load; the body
        # check missed it and rustc rejected E0506.  Every
        # shape keeps the owned parts Python materialized.
        for source, expected in (
                ('struct Box:\n'
                 '    name: str\n'
                 'bx = Box(name="a,b\\nc,d")\n'
                 'for line in bx.name.split("\\n"):\n'
                 '    print(line)\n'
                 '    bx.name = "x,y"\n'
                 'print(bx.name)\n',
                 "a,b\nc,d\nx,y\n"),
                ('rows = ["a,b\\nc,d"]\n'
                 'for line in rows[0].split("\\n"):\n'
                 '    print(line)\n'
                 '    rows[0] = "x,y"\n'
                 'print(rows[0])\n',
                 "a,b\nc,d\nx,y\n"),
                ('struct Box:\n'
                 '    name: str\n'
                 'bx = Box(name="a\\nb")\n'
                 'for line in bx.name.split("\\n"):\n'
                 '    print(line)\n'
                 '    bx.name += "!"\n'
                 'print(bx.name)\n',
                 "a\nb\na\nb!!\n"),
                ('rows = ["a\\nb"]\n'
                 'for line in rows[0].split("\\n"):\n'
                 '    print(line)\n'
                 '    rows[0] += "!"\n'
                 'print(rows[0])\n',
                 "a\nb\na\nb!!\n")):
            rc, out, err, _report, _rust = run_checked(source)
            self.assertEqual((rc, out), (0, expected), err)

    def test_fresh_receiver_element_in_print_str_int(self):
        # Review 2027-01-02: print(make().split(",")[0]) and
        # kin -- the fresh source temp died inside the lets
        # block and the &str element escaped it (rustc E0597).
        # The chosen part materializes, listed; place
        # receivers keep the borrowed element, no copy.
        for source, expected in (
                ('def make() -> str:\n'
                 '    return "a,b"\n'
                 'print(make().split(",")[0])\n', "a\n"),
                ('def make() -> str:\n'
                 '    return "a,b"\n'
                 'print(str(make().split(",")[0]))\n', "a\n"),
                ('def make() -> str:\n'
                 '    return "42,7"\n'
                 'print(int(make().split(",")[0]))\n', "42\n"),
                ('def make() -> str:\n'
                 '    return "1.5,7"\n'
                 'print(float(make().split(",")[0]))\n', "1.5\n"),
                ('s = "a"\n'
                 'print((s + ",b").split(",")[0])\n', "a\n"),
                ('s = "a,b"\n'
                 'print(s.upper().split(",")[0])\n', "A\n"),
                ('xs = ["a", "b"]\n'
                 'print(",".join(xs).split(",")[0])\n', "a\n"),
                ('def make() -> str:\n'
                 '    return "a,b"\n'
                 'print(len(make().split(",")[0]))\n', "1\n"),
                ('def make() -> str:\n'
                 '    return "a,b"\n'
                 'print(make().split(",")[0] == "a")\n',
                 "True\n")):
            rc, out, err, report, _rust = run_checked(source)
            self.assertEqual((rc, out), (0, expected), err)
        rc, out, err, report, _rust = run_checked(
            'def make() -> str:\n'
            '    return "a,b"\n'
            'print(make().split(",")[0])\n')
        self.assertIn("list element read", report)
        rc, out, err, report, _rust = run_checked(
            'struct Box:\n'
            '    name: str\n'
            'bx = Box(name="a,b")\n'
            'print(bx.name.split(",")[0])\n')
        self.assertEqual((rc, out), (0, "a\n"), err)
        self.assertIn("copies: none", report)

    def test_snapshot_receiver_element_escapes_listed(self):
        # Review 2027-01-02: bx.name.split(sep(bx))[0] where
        # sep(mut b) rewrites b.name -- the receiver is a
        # place, but the separator mutating its root makes
        # _gen_str_operands snapshot-clone it into a temp
        # inside the lets, so the borrowed element escaped
        # the caller's block exactly like a fresh receiver
        # (rustc E0597 in print/str/f-string).  The chosen
        # part materializes, listed next to the snapshot
        # clone; the value is the pre-mutation part, and a
        # place receiver the separator does not mutate
        # keeps the borrowed element with no copy.
        prelude = (
            'struct Box:\n'
            '    name: str\n'
            'def sep(mut b: Box) -> str:\n'
            '    b.name = "CHANGED,ZZZ"\n'
            '    return ","\n'
            'def main():\n'
            '    bx = Box(name="orig,second")\n')
        for source, expected in (
                (prelude +
                 '    print(bx.name.split(sep(bx))[0])\n'
                 '    print(bx.name)\n',
                 "orig\nCHANGED,ZZZ\n"),
                (prelude +
                 '    print(str(bx.name.split(sep(bx))[0]))\n'
                 '    print(bx.name)\n',
                 "orig\nCHANGED,ZZZ\n"),
                (prelude +
                 '    print(f"{bx.name.split(sep(bx))[0]}!")\n'
                 '    print(bx.name)\n',
                 "orig!\nCHANGED,ZZZ\n"),
                (prelude +
                 '    print(len(str(bx.name.split(sep(bx))[0])))\n'
                 '    print(bx.name)\n',
                 "4\nCHANGED,ZZZ\n"),
                (prelude +
                 '    print(str(bx.name.split(sep(bx))[0]) + "!")\n'
                 '    print(bx.name)\n',
                 "orig!\nCHANGED,ZZZ\n"),
                ('def sep(mut rows: list[str]) -> str:\n'
                 '    rows[0] = "CHANGED,ZZZ"\n'
                 '    return ","\n'
                 'def main():\n'
                 '    rows = ["orig,second"]\n'
                 '    print(rows[0].split(sep(rows))[0])\n'
                 '    print(rows[0])\n',
                 "orig\nCHANGED,ZZZ\n")):
            rc, out, err, report, _rust = run_checked(source)
            self.assertEqual((rc, out), (0, expected), err)
            # Snapshot clone + materialized element, both
            # listed -- no silent copy.
            self.assertIn("copies: 2 site(s)", report)
            self.assertIn("list element read of str", report)
        rc, out, err, report, _rust = run_checked(
            prelude + '    print(bx.name.split(sep(bx))[0])\n')
        self.assertEqual((rc, out), (0, "orig\n"), err)
        self.assertIn("field read of str", report)
        # Sound place receivers stay borrowed, no copy.
        rc, out, err, report, _rust = run_checked(
            'struct Box:\n'
            '    name: str\n'
            'bx = Box(name="a,b")\n'
            'rows = ["c,d"]\n'
            'print(bx.name.split(",")[0])\n'
            'print(rows[0].split(",")[0])\n'
            'print(str(bx.name.split(",")[1]))\n')
        self.assertEqual((rc, out), (0, "a\nc\nb\n"), err)
        self.assertIn("copies: none", report)

    def test_fresh_struct_field_print_str(self):
        # Review 2027-01-02: print(make().name) and
        # str(make().name) -- gen_borrow borrowed the field
        # of the owned temporary (&(make().name)) and the
        # bound reference outlived it (rustc E0716).  The
        # field moves out of the temporary instead, as in
        # the owned lowering: no clone, no copy site.
        prelude = (
            'struct Box:\n'
            '    name: str\n'
            'def make() -> Box:\n'
            '    return Box(name="hello")\n')
        for source, expected in (
                (prelude + 'print(make().name)\n', "hello\n"),
                (prelude + 'print(str(make().name))\n',
                 "hello\n"),
                (prelude + 'print(f"{make().name}!")\n',
                 "hello!\n"),
                ('struct Inner:\n'
                 '    name: str\n'
                 'struct Outer:\n'
                 '    inner: Inner\n'
                 'def make() -> Outer:\n'
                 '    return Outer(inner=Inner(name="deep"))\n'
                 'print(make().inner.name)\n'
                 'print(str(make().inner.name))\n',
                 "deep\ndeep\n")):
            rc, out, err, report, _rust = run_checked(source)
            self.assertEqual((rc, out), (0, expected), err)
            self.assertIn("copies: none", report)

    def test_transient_element_parse_len_contains(self):
        rc, out, err, report, _rust = run_checked(
            's = "abc,42,xyz"\n'
            'match parse_int(s.split(",")[1]):\n'
            '    case ok(v):\n'
            '        print(v)\n'
            '    case err(e):\n'
            '        print(e)\n'
            'print(len(s.split(",")[2]))\n'
            'print("b" in s.split(",")[0])\n'
            'print(s.split(",")[0] == "abc")\n'
            'parts = s.split(",")\n'
            'match parse_float(parts[1]):\n'
            '    case ok(v):\n'
            '        print(v)\n'
            '    case err(e):\n'
            '        print(e)\n')
        self.assertEqual(
            (rc, out), (0, "42\n3\nTrue\nTrue\n42.0\n"), err)
        self.assertIn("copies: none", report)

    def test_index_mutating_receiver_root_owned_parts(self):
        rc, out, err, _report, _rust = run_checked(
            'struct Box:\n'
            '    name: str\n'
            'def grow(mut b: Box) -> int:\n'
            '    b.name = "x,y,z"\n'
            '    return 1\n'
            'def main():\n'
            '    bx = Box(name="a,b")\n'
            '    print(bx.name.split(",")[grow(bx)])\n'
            '    print(bx.name)\n'
            '    print(len(bx.name.split(",")[grow(bx)]))\n')
        self.assertEqual((rc, out), (0, "b\nx,y,z\n1\n"), err)


class ConcatChainTest(unittest.TestCase):
    def test_chain_one_allocation_values_and_order(self):
        rc, out, err, _report, rust = run_checked(
            'def trace(v: int) -> str:\n'
            '    print(v)\n'
            '    return str(v)\n'
            'a = "x"\n'
            'print(a + "-" + str(42) + "-" + a + str(-7))\n'
            'print("a" + ("b" + "c") + "d")\n'
            'print(trace(1) + "-" + trace(2) + "-" + trace(3))\n')
        self.assertEqual(
            (rc, out),
            (0, "x-42-x-7\nabcd\n1\n2\n3\n1-2-3\n"), err)
        # Three chains, one allocation each.
        self.assertEqual(
            user_code(rust).count("String::with_capacity"), 3)

    def test_chain_source_mutated_by_later_leaf(self):
        rc, out, err, _report, _rust = run_checked(
            'struct Box:\n'
            '    name: str\n'
            'def suffix(mut b: Box) -> str:\n'
            '    b.name = "CHANGED"\n'
            '    return "!"\n'
            'def main():\n'
            '    bx = Box(name="orig")\n'
            '    print(bx.name + "-" + suffix(bx) + "-end")\n'
            '    print(bx.name)\n')
        self.assertEqual(
            (rc, out), (0, "orig-!-end\nCHANGED\n"), err)

    def test_chain_self_and_augassign(self):
        rc, out, err, _report, _rust = run_checked(
            's = "ab"\n'
            's = s + "-" + s + "-"\n'
            'print(s)\n'
            't = "a"\n'
            't += "-" + str(42) + "-b"\n'
            'print(t)\n'
            'u = "ab"\n'
            'u += "-" + u + "-"\n'
            'print(u)\n')
        self.assertEqual(
            (rc, out), (0, "ab-ab-\na-42-b\nab-ab-\n"), err)

    def test_chain_rejected_shapes_keep_errors(self):
        for source, needle in (
                ('print("a" + 1 + "b")\n',
                 "can only add a string to a string"),
                ('xs = [1]\nprint(xs + xs + "a")\n',
                 "arithmetic needs numbers"),
                ('print(1 + "a" + "b")\n',
                 "can only add a string to a string")):
            with self.assertRaises(onyx.OnyxError) as ctx:
                onyx.compile_source(source, include_tests=False)
            self.assertIn(needle, str(ctx.exception))


P_STRUCT = (
    'struct P:\n'
    '    x: int\n'
    '    name: str\n'
    '    items: list[int]\n')


class IterMutTest(unittest.TestCase):
    def check(self, source, expected, iter_mut=True):
        rc, out, err, _report, rust = run_checked(source)
        self.assertEqual((rc, out), (0, expected), err)
        self.assertEqual(
            ".iter_mut().enumerate()" in rust,
            iter_mut, user_code(rust))

    def test_len_bound_break_and_j_after(self):
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[1]), '
            'P(x=2, name="bb", items=[2, 3]), '
            'P(x=3, name="c", items=[])]\n'
            'j = 0\n'
            'while j < len(pts):\n'
            '    if pts[j].x == 3:\n'
            '        break\n'
            '    pts[j].x = pts[j].x + 10\n'
            '    print(j)\n'
            '    print(pts[j].x + len(pts[j].name) '
            '+ len(pts[j].items))\n'
            '    j += 1\n'
            'print(j)\n'
            'print(pts[2].x)\n',
            "0\n13\n1\n16\n2\n3\n")

    def test_literal_and_variable_bounds(self):
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[]), '
            'P(x=2, name="b", items=[]), '
            'P(x=3, name="c", items=[])]\n'
            'j = 0\n'
            'while j < 2:\n'
            '    pts[j].x = pts[j].x * 10\n'
            '    j += 1\n'
            'print(pts[2].x)\n'
            'print(j)\n'
            'n = 1\n'
            'j = 0\n'
            'while j < n:\n'
            '    pts[j].x += 100\n'
            '    j += 1\n'
            'print(pts[0].x)\n'
            'print(j)\n',
            "3\n2\n110\n1\n")

    def test_bound_past_end_fails_at_first_access_line(self):
        rc, out, err, _report, rust = run_checked(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[])]\n'
            'j = 0\n'
            'while j < 3:\n'
            '    pts[j].x = pts[j].x + 1\n'
            '    print(pts[j].x)\n'
            '    j += 1\n')
        self.assertEqual(rc, 1)
        self.assertEqual(out, "2\n")
        self.assertIn(
            "list index out of range (line 8)", err)
        self.assertIn(".iter_mut().enumerate()", rust)

    def test_empty_and_return_early(self):
        self.check(
            P_STRUCT +
            'def f(pts: list[P]) -> int:\n'
            '    j = 0\n'
            '    while j < len(pts):\n'
            '        if pts[j].x > 1:\n'
            '            return pts[j].x\n'
            '        j += 1\n'
            '    return 0\n'
            'empty: list[P] = []\n'
            'print(f(empty))\n'
            'print(f([P(x=1, name="a", items=[]), '
            'P(x=7, name="b", items=[])]))\n',
            "0\n7\n")

    def test_field_list_and_other_list(self):
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[]), '
            'P(x=2, name="b", items=[])]\n'
            'totals = [0, 0]\n'
            'j = 0\n'
            'while j < len(pts):\n'
            '    pts[j].items.append(pts[j].x)\n'
            '    totals[j] = pts[j].x * 3\n'
            '    j += 1\n'
            'print(pts[1].items[0])\n'
            'print(totals[1])\n',
            "2\n6\n")

    def test_continue_append_replace_stay_index_loop(self):
        # continue skips the increment in the index form;
        # appending changes the length the test reads;
        # whole-element replacement is not a field place.
        # All three keep the ordinary loop, values intact.
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[]), '
            'P(x=2, name="b", items=[])]\n'
            'j = 0\n'
            'while j < len(pts):\n'
            '    if pts[j].x == 1:\n'
            '        j += 1\n'
            '        continue\n'
            '    pts[j].x = pts[j].x + 10\n'
            '    j += 1\n'
            'print(pts[1].x)\n',
            "12\n", iter_mut=False)
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[])]\n'
            'j = 0\n'
            'while j < len(pts):\n'
            '    pts[j].x = pts[j].x + 1\n'
            '    if j == 0:\n'
            '        pts.append(P(x=9, name="z", items=[]))\n'
            '    j += 1\n'
            'print(len(pts))\n'
            'print(pts[1].x)\n',
            "2\n10\n", iter_mut=False)
        self.check(
            P_STRUCT +
            'pts = [P(x=1, name="a", items=[]), '
            'P(x=2, name="b", items=[])]\n'
            'j = 0\n'
            'while j < len(pts):\n'
            '    pts[j] = P(x=pts[j].x + 5, name="z", '
            'items=[])\n'
            '    j += 1\n'
            'print(pts[1].x)\n',
            "7\n", iter_mut=False)


class OverflowHelperTest(unittest.TestCase):
    def test_overflow_fails_with_line(self):
        for source, needle in (
                ('x = 9223372036854775807\nprint(x + 1)\n',
                 "integer overflow in + (line 2)"),
                ('x = -9223372036854775808\nprint(x - 1)\n',
                 "integer overflow in - (line 2)"),
                ('x = 9223372036854775807\nprint(x * 2)\n',
                 "integer overflow in * (line 2)"),
                ('x = -9223372036854775808\nprint(-x)\n',
                 "integer overflow in unary - (line 2)"),
                ('x = -9223372036854775808\nprint(abs(x))\n',
                 "integer overflow in abs(...) (line 2)")):
            rc, _out, err, _report, _rust = run_checked(source)
            self.assertEqual(rc, 1, source)
            self.assertIn(needle, err)

    def test_unchecked_overflow_wraps(self):
        rc, out, err, _report, _rust = run_checked(
            'x = 9223372036854775807\nprint(x + 1)\n',
            overflow_checks=False)
        self.assertEqual(
            (rc, out), (0, "-9223372036854775808\n"), err)
        # SPEC: unchecked wraps silently for every operator,
        # including // at MIN // -1 (review 2027-01-02: the
        # helper failed in both modes); safe mode still fails
        # with the ONYX line, and % stays 0 in both.
        src = ('x = -9223372036854775808\n'
               'y = 0 - 1\n'
               'print(x // y)\n'
               'print(x % y)\n')
        rc, out, err, _report, _rust = run_checked(
            src, overflow_checks=False)
        self.assertEqual(
            (rc, out),
            (0, "-9223372036854775808\n0\n"), err)
        rc, _out, err, _report, _rust = run_checked(src)
        self.assertEqual(rc, 1)
        self.assertIn("integer overflow in // (line 3)", err)

    def test_index_bounds_and_negative(self):
        rc, out, err, _report, _rust = run_checked(
            'xs = [10, 20, 30]\n'
            'print(xs[-1])\n'
            'print(xs[0])\n')
        self.assertEqual((rc, out), (0, "30\n10\n"), err)
        rc, _out, err, _report, _rust = run_checked(
            'xs = [10, 20]\nprint(xs[5])\n')
        self.assertEqual(rc, 1)
        self.assertIn("list index out of range (line 2)", err)
        rc, _out, err, _report, _rust = run_checked(
            'xs = [10, 20]\nprint(xs[-3])\n')
        self.assertEqual(rc, 1)
        self.assertIn("list index out of range (line 2)", err)


if __name__ == "__main__":
    unittest.main()
