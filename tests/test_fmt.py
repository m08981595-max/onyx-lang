#!/usr/bin/env python3
"""Milestone 5 slice 5.2 preparation: `onx fmt` formatter.

Run: python3 tests/test_fmt.py

Acceptance (MILESTONE5-DESIGN.md section 2, slice 5.2), local
preparation only -- the slice closes officially only after 5.0
and 5.1 reach VERIFIED_SUCCESS:

1. Idempotent on the corpus + 100 generated mangled programs.
2. No semantics change: token/comment signature identical,
   `onx run --quiet` output (exit code, stdout, stderr)
   identical before/after formatting on every runnable corpus
   file (explicit definition and the one declared exclusion at
   RUNNABLE_EXCLUSIONS below), the differential comparison on
   formatted copies of all its cases stays silent_diff=0, and
   comments are preserved in count and text.
3. >=40 golden cases covering every section-5 rule, Arabic/RTL
   names, strings and comments included.
4. A syntactically broken file is refused with its 5.0
   diagnostic and --write leaves its bytes untouched.
5. --check exits 0 on the formatted corpus; one changed space
   makes it exit 1 with a diff naming the line.
"""
from concurrent.futures import ThreadPoolExecutor
import glob
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import differential as differential_tool  # noqa: E402
import formatter  # noqa: E402
import onyx  # noqa: E402

CORPUS = sorted(
    glob.glob(os.path.join(ROOT, "examples", "**", "*.onx"),
              recursive=True)
    + glob.glob(os.path.join(ROOT, "stdlib", "*.onx")))

# "Runnable" for acceptance item 2, explicitly: a corpus file
# `onx run` accepts as a program and that runs deterministically
# with the fixed argv/stdin/cwd the test gives it.  That includes
# module-only files (stdlib, the study_tasks siblings): running
# one executes its embedded tests and any top-level code, so its
# exit code/output must survive formatting too.  The single
# declared exclusion is the ui example: `onx run` refuses ui
# files by design (ONX-E6005, build-only), which the test
# re-proves instead of trusting this table.  Runnable plus
# exclusions must partition the corpus exactly: a new corpus
# file is runnable until declared here, never silently skipped.
RUNNABLE_EXCLUSIONS = {
    "examples/counter.onx": "ui block: build-only, onx run "
                            "refuses it (ONX-E6005)",
}


def _corpus_rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


RUNNABLE = [path for path in CORPUS
            if _corpus_rel(path) not in RUNNABLE_EXCLUSIONS]


def fmt(source):
    return formatter.format_source(source)


def validate(source):
    blanked, _ui = onyx.extract_ui(
        source.replace("\r\n", "\n").replace("\r", "\n"))
    onyx.ir.parse_module(blanked)


def _parallel_map(fn, items):
    # The corpus/differential sweeps are subprocess-bound (one
    # rustc build per run); four workers keep the literal
    # all-files/all-cases proof rerunnable in minutes.  Order
    # and classification are unchanged: pool.map preserves both.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fn, items))


def _run_corpus_file(job):
    """Run one corpus variant in a fresh copy of the corpus tree
    (sibling and stdlib imports resolve exactly as in the repo),
    with an empty cwd, empty stdin and fixed argv.  Returns
    (rel, exit code, stdout, stderr, data-file bytes or None).
    --quiet makes stdout exactly the program's output; the tool
    lines it suppresses carry temp paths/binary sizes and source
    line numbers, which no two runs share literally."""
    rel, text, originals = job
    with tempfile.TemporaryDirectory() as tmp:
        for other_rel, source in originals.items():
            path = os.path.join(tmp, *other_rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text if other_rel == rel else source)
        work = os.path.join(tmp, "work")
        os.makedirs(work)
        args = [sys.executable, os.path.join(ROOT, "onyx.py"),
                "run", "--quiet",
                os.path.join(tmp, *rel.split("/"))]
        data_path = os.path.join(work, "data.txt")
        if rel == "examples/study_tasks/main.onx":
            # Fixed real scenario: add one task to a fresh data
            # file; the file's bytes are compared too, so the
            # proof is not just the one printed line.
            args += ["--", "--file", data_path, "add", "Arabic",
                     "5", "90", "2026-12-30", "Arabic", "mission",
                     "3"]
        proc = subprocess.run(args, capture_output=True, text=True,
                              encoding="utf-8", input="",
                              timeout=180, cwd=work)
        data = None
        if os.path.exists(data_path):
            with open(data_path, "rb") as f:
                data = f.read()
        return rel, proc.returncode, proc.stdout, proc.stderr, data


GOLDEN = [
    # assignment / operators / unary
    ("x=1+2*3\n", "x = 1 + 2 * 3\n"),
    ("x = -1\ny=~x\nz = not True\n",
     "x = -1\ny = ~x\nz = not True\n"),
    ("ok = a>=1 and b!=2 or c is not None and d not in e\n",
     "ok = a >= 1 and b != 2 or c is not None and d not in e\n"),
    ("x += 1\ny**=2\nz //= 3\n", "x += 1\ny **= 2\nz //= 3\n"),
    ("x = 2**10\ny = a<<2|b&c^d\n",
     "x = 2 ** 10\ny = a << 2 | b & c ^ d\n"),
    ("ok = 1 < x <= 10\n", "ok = 1 < x <= 10\n"),
    # calls, kwargs, defaults, star
    ("print( f( 1,2 ,k = 3 ) )\n", "print(f(1, 2, k=3))\n"),
    ("def f(x: int=5, mut items: list[int]=[]) -> int:\n"
     "    return x\n",
     "def f(x: int = 5, mut items: list[int] = []) -> int:\n"
     "    return x\n"),
    ("def f(*args: int, **kw: int) -> int:\n    return g(*args, **kw)\n",
     "def f(*args: int, **kw: int) -> int:\n"
     "    return g(*args, **kw)\n"),
    ("x = obj.method(1).attr[0]\n", "x = obj.method(1).attr[0]\n"),
    ("x = f(-1, -y)\n", "x = f(-1, -y)\n"),
    # annotations, generics, slices
    ("x:int=5\ny: list[int]=[]\nz: dict[str,int]={}\n",
     "x: int = 5\ny: list[int] = []\nz: dict[str, int] = {}\n"),
    ("a = xs[1:10:2]\nb = xs[:]\nc = xs[-1]\nd = xs[1:]\n",
     "a = xs[1:10:2]\nb = xs[:]\nc = xs[-1]\nd = xs[1:]\n"),
    ("def f() -> result[list[int]]:\n    return ok([])\n",
     "def f() -> result[list[int]]:\n    return ok([])\n"),
    # literals preserved exactly
    ("x = 1_000\ny = 0x2A\nz = 3.14e6\nw = 'single'\n",
     "x = 1_000\ny = 0x2A\nz = 3.14e6\nw = 'single'\n"),
    ("d = {'a':1,'b':2}\ns = {1,2}\nt = (1,)\n",
     "d = {'a': 1, 'b': 2}\ns = {1, 2}\nt = (1,)\n"),
    ("x = \"a\" \"b\"\n", "x = \"a\" \"b\"\n"),
    ('x = """line1\n  content\nline3"""\ny=1\n',
     'x = """line1\n  content\nline3"""\ny = 1\n'),
    # Arabic / RTL: names, strings, comments, f-strings
    ("العدد=5 # تعليق عربي\nprint(f\"العدد الآن: {العدد}\")\n",
     "العدد = 5  # تعليق عربي\nprint(f\"العدد الآن: {العدد}\")\n"),
    ("# عنوان\ndef تحية(اسم: str) -> str:\n"
     "    return f\"أهلًا {اسم}!\"\n",
     "# عنوان\ndef تحية(اسم: str) -> str:\n"
     "    return f\"أهلًا {اسم}!\"\n"),
    ("x = \"نص عربي فيه (أقواس) وفواصل، و # ليست تعليقًا\"\n",
     "x = \"نص عربي فيه (أقواس) وفواصل، و # ليست تعليقًا\"\n"),
    # comments: trailing, block, inside, above else, in brackets
    ("x = 1#hi\ny = 2   # there\n",
     "x = 1  #hi\ny = 2  # there\n"),
    ("x = 1\n# about f\ndef f() -> int:\n    return x\n",
     "x = 1\n\n# about f\ndef f() -> int:\n    return x\n"),
    ("def f() -> int:\n    x = 1\n    # trailing in f\ny = 2\n",
     "def f() -> int:\n    x = 1\n    # trailing in f\n\ny = 2\n"),
    ("if x:\n    a()\n# about else\nelse:\n    b()\n",
     "if x:\n    a()\n# about else\nelse:\n    b()\n"),
    ("xs = [\n    1,  # one\n    2,\n]\n",
     "xs = [\n    1,  # one\n    2,\n]\n"),
    ("# only a comment\n# second\n", "# only a comment\n# second\n"),
    # blank lines, final newline, trailing space, CRLF, BOM
    ("x = 1   \n\n\n\ny = 2", "x = 1\n\ny = 2\n"),
    ("x = 1\r\ny = 2\r\n", "x = 1\ny = 2\n"),
    ("\ufeffx = 1\n", "x = 1\n"),
    ("", ""),
    ("def f() -> int:\n\n    return 1\n\n\nx = f()\n",
     "def f() -> int:\n    return 1\n\nx = f()\n"),
    ("x = 1\ndef f() -> int:\n    return x\ny = f()\n",
     "x = 1\n\ndef f() -> int:\n    return x\n\ny = f()\n"),
    # indentation: tabs and 2-space become 4-space
    ("def f() -> int:\n\tif True:\n\t\treturn 1\n\treturn 0\n",
     "def f() -> int:\n    if True:\n        return 1\n"
     "    return 0\n"),
    ("def f() -> int:\n  if True:\n    return 1\n  return 0\n",
     "def f() -> int:\n    if True:\n        return 1\n"
     "    return 0\n"),
    # semicolons and inline suites
    ("x = 1; y = 2; print(x)\n", "x = 1\ny = 2\nprint(x)\n"),
    ("if x: return 1\n", "if x: return 1\n"),
    # contracts, tests, struct/enum, match
    ("def f(n:int)->int:\n    requires n>0\n"
     "    ensures result>=n\n    return n\n",
     "def f(n: int) -> int:\n    requires n > 0\n"
     "    ensures result >= n\n    return n\n"),
    ("test \"t\":\n    assert f(1)==1\n",
     "test \"t\":\n    assert f(1) == 1\n"),
    ("enum Level:\n    low\n    high\nstruct P:\n    x:int\n",
     "enum Level:\n    low\n    high\n\nstruct P:\n    x: int\n"),
    ("match r:\n    case ok(v):\n        print(v)\n"
     "    case err(e):\n        print(e)\n",
     "match r:\n    case ok(v):\n        print(v)\n"
     "    case err(e):\n        print(e)\n"),
    # ui block: props glued, state assignment spaced, action body
    ("ui App:\n    window title=\"عداد\"\n    state count = 0\n"
     "    column padding=28 gap=16:\n"
     "        text f\"العداد: {count}\" size=40\n"
     "        button \"زوّد\" on_click=inc\n"
     "    action inc:\n        count=count+1\n",
     "ui App:\n    window title=\"عداد\"\n    state count = 0\n"
     "    column padding=28 gap=16:\n"
     "        text f\"العداد: {count}\" size=40\n"
     "        button \"زوّد\" on_click=inc\n"
     "    action inc:\n        count = count + 1\n"),
    # imports: order never changes
    ("import text\nimport nums\nfrom store import load as ld\n",
     "import text\nimport nums\nfrom store import load as ld\n"),
    # control flow shapes
    ("while x<10:\n    x+=1\nfor i in range(3):\n    print(i)\n",
     "while x < 10:\n    x += 1\nfor i in range(3):\n"
     "    print(i)\n"),
    ("if a:\n    f()\nelif b:\n    g()\nelse:\n    h()\n",
     "if a:\n    f()\nelif b:\n    g()\nelse:\n    h()\n"),
    ("x = a if cond else b\n", "x = a if cond else b\n"),
    ("f = lambda x=1: x+1\n", "f = lambda x=1: x + 1\n"),
    ("if (x := 5) > 0:\n    print(x)\n",
     "if (x := 5) > 0:\n    print(x)\n"),
    ("assert x > 0, \"positive\"\nreturn (1, 2)\n",
     "assert x > 0, \"positive\"\nreturn (1, 2)\n"),
    # bracket groups: join when it fits, keep lines when long
    ("x = f(\n    1,\n    2,\n)\n", "x = f(1, 2,)\n"),
    ("def f(a: int,\n        b: int) -> int:\n    return a + b\n",
     "def f(a: int, b: int) -> int:\n    return a + b\n"),
    # long lines: comma explosion, operator break, string intact
    ("x = some_function(first_argument, second_argument, "
     "third_argument, fourth_argument, fifth_argument, "
     "sixth_argument)\n",
     "x = some_function(\n"
     "    first_argument,\n"
     "    second_argument,\n"
     "    third_argument,\n"
     "    fourth_argument,\n"
     "    fifth_argument,\n"
     "    sixth_argument\n"
     ")\n"),
    ("total = first_value + second_value + third_value + "
     "fourth_value + fifth_value + sixth_value + seventh\n",
     "total = first_value + second_value + third_value + "
     "fourth_value + fifth_value + sixth_value \\\n"
     "    + seventh\n"),
    ("x = \"" + "a" * 120 + "\"\n",
     "x = \"" + "a" * 120 + "\"\n"),
    ("x = \"" + "ع" * 120 + "\"\n",
     "x = \"" + "ع" * 120 + "\"\n"),
    # nested def keeps author blank; global
    ("def outer() -> int:\n    def inner() -> int:\n"
     "        return 1\n\n    return inner()\n",
     "def outer() -> int:\n    def inner() -> int:\n"
     "        return 1\n\n    return inner()\n"),
    ("def f() -> int:\n    global counter\n    counter += 1\n"
     "    return counter\n",
     "def f() -> int:\n    global counter\n    counter += 1\n"
     "    return counter\n"),
]


class GoldenTest(unittest.TestCase):
    def test_golden_cases(self):
        self.assertGreaterEqual(len(GOLDEN), 40)
        for source, expected in GOLDEN:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assertEqual(fmt(source), expected)
                # Every golden output is a fixed point.
                self.assertEqual(fmt(expected), expected)
                self.assertEqual(formatter._signature(source),
                                 formatter._signature(expected))


class CorpusTest(unittest.TestCase):
    def test_corpus_idempotent_and_preserving(self):
        self.assertEqual(len(CORPUS), 13)
        for path in CORPUS:
            with self.subTest(path=os.path.basename(path)):
                with open(path, encoding="utf-8") as f:
                    source = f.read()
                out = fmt(source)
                self.assertEqual(fmt(out), out)
                self.assertEqual(formatter._signature(source),
                                 formatter._signature(out))
                validate(out)
                # The corpus itself is formatted (dogfood):
                # `onx fmt --check` on it exits 0.
                self.assertEqual(out, source)

    def test_corpus_run_output_identical(self):
        originals = {}
        for path in CORPUS:
            with open(path, encoding="utf-8") as f:
                originals[_corpus_rel(path)] = f.read()
        runnable_rels = [_corpus_rel(path) for path in RUNNABLE]
        # Runnable + declared exclusions partition the corpus:
        # nothing is skipped without a declaration above.
        self.assertEqual(set(runnable_rels)
                         | set(RUNNABLE_EXCLUSIONS),
                         set(originals))
        self.assertFalse(set(runnable_rels)
                         & set(RUNNABLE_EXCLUSIONS))
        self.assertIn("examples/study_tasks/main.onx",
                      runnable_rels)
        # 13 corpus files - the 1 declared ui exclusion.
        self.assertEqual(len(runnable_rels), 12)
        jobs = []
        for rel in runnable_rels:
            source = originals[rel]
            # Layout-only mangle so before/after really differ
            # (trailing spaces, CRLF; blank lines kept, since
            # removing one is an author-layout choice the
            # formatter does not undo).  The signature assertion
            # proves the mangle changed no token or comment.
            mangled = "\r\n".join(
                line + "   " if line.strip() else line
                for line in source.splitlines()) + "\r\n"
            self.assertNotEqual(mangled, source, rel)
            self.assertEqual(formatter._signature(mangled),
                             formatter._signature(source), rel)
            formatted = fmt(mangled)
            # The corpus is formatted, so formatting the mangled
            # copy lands back on the corpus bytes exactly.
            self.assertEqual(formatted, source, rel)
            jobs.append((rel, mangled, originals))
            jobs.append((rel, formatted, originals))
        # The declared exclusion really is refused by `onx run`,
        # so the table cannot hide a runnable file.
        jobs.append(("examples/counter.onx",
                     originals["examples/counter.onx"], originals))
        by_rel = {}
        for rel, rc, out, err, data in _parallel_map(
                _run_corpus_file, jobs):
            by_rel.setdefault(rel, []).append((rc, out, err, data))
        for rel in runnable_rels:
            with self.subTest(path=rel):
                before, after = by_rel[rel]
                self.assertEqual(before[0], 0, before)
                # Exit code, stdout, stderr (and, for
                # study_tasks/main.onx, the data file it wrote)
                # are identical before and after formatting.
                self.assertEqual(before, after)
        # The main.onx scenario really wrote its data file.
        self.assertIsNotNone(
            by_rel["examples/study_tasks/main.onx"][0][3])
        counter = by_rel["examples/counter.onx"][0]
        self.assertEqual(counter[0], 1, counter)
        self.assertIn("ui block", counter[2])


class FormattedDifferentialTest(unittest.TestCase):
    """Acceptance item 2, second half: the milestone-0
    differential comparison (tools/differential.py, used as-is:
    same cases, same CPython transform, same classification) on
    formatted copies of every case stays at silent_diff=0, with
    compiler_bug=0 as in the tool's own gate."""

    def test_formatted_cases_silent_diff_zero(self):
        cases = differential_tool.CASES
        self.assertGreaterEqual(len(cases), 100)

        def run(case):
            name, source = case
            try:
                formatted = fmt(source.strip("\n") + "\n")
            except Exception as exc:
                raise AssertionError(
                    f"formatter refused differential case "
                    f"{name}: {exc}") from exc
            return differential_tool.run_case(name, formatted)

        results = _parallel_map(run, cases)
        self.assertEqual(len(results), len(cases))
        counts = {}
        for result in results:
            counts[result["kind"]] = \
                counts.get(result["kind"], 0) + 1
        bad = [result for result in results
               if result["kind"] in ("silent_diff",
                                     "compiler_bug")]
        self.assertEqual(counts.get("silent_diff", 0), 0, bad)
        self.assertEqual(counts.get("compiler_bug", 0), 0, bad)


def generated_programs(count=100, seed=52):
    """Deterministic mangled-but-valid programs: random spacing,
    indent unit, blank lines, comments, Arabic names/strings."""
    rng = random.Random(seed)
    programs = []
    for index in range(count):
        unit = rng.choice(["  ", "   ", "    ", "\t", "        "])
        sp = lambda: rng.choice(["", " ", "  ", "   "])  # noqa: E731
        lines = []
        if rng.random() < 0.5:
            lines.append(f"# برنامج مولّد {index}")
        lines.append(
            f"def حساب{index}(n{sp()}:{sp()}int){sp()}->{sp()}int:")
        lines.append(f"{unit}requires n >= 0")
        lines.append(f"{unit}total{sp()}={sp()}0")
        lines.append(f"{unit}for i in range(n):")
        lines.append(f"{unit * 2}total{sp()}+={sp()}i{sp()}*"
                     f"{sp()}2")
        lines.append(f"{unit}if total{sp()}>{sp()}10:")
        lines.append(f"{unit * 2}total{sp()}={sp()}total"
                     f"{sp()}-{sp()}1  # تصحيح")
        lines.append(f"{unit}return total")
        if rng.random() < 0.7:
            lines.append("")
            lines.append(f"test \"حساب {index}\":")
            lines.append(f"{unit}assert حساب{index}(3)"
                         f"{sp()}=={sp()}5")
        lines.append("")
        lines.append(f"قيم{sp()}={sp()}[1,{sp()}2,{sp()}3]")
        lines.append(f"print(f\"النتيجة: {{حساب{index}(4)}}\","
                     f"{sp()}قيم[0:2])")
        text = "\n".join(lines) + "\n"
        if rng.random() < 0.3:
            text = text.replace("\n", "\r\n")
        if rng.random() < 0.2:
            text = text.replace("\n\n", "\n\n\n\n")
        programs.append(text)
    return programs


class GeneratedTest(unittest.TestCase):
    def test_100_mangled_idempotent_preserving(self):
        programs = generated_programs()
        self.assertEqual(len(programs), 100)
        for source in programs:
            validate(source)
            out = fmt(source)
            self.assertEqual(fmt(out), out)
            self.assertEqual(formatter._signature(source),
                             formatter._signature(out))
            validate(out)
            for line in out.splitlines():
                self.assertNotIn("\t", line)
                self.assertEqual(line, line.rstrip())


class Review52BreaksTest(unittest.TestCase):
    """Permanent cases for the adversarial 5.2 review breaks."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_inline_suite_semicolons_keep_semantics(self):
        family = [
            "x = 1\nif x == 1: print(1); print(2)\nprint(3)\n",
            "if x: a()\nelif y: b(); c()\nelse: d(); e()\n",
            "while x: a(); b()\nelse: c(); d()\n",
            "for i in xs: a(); b()\nelse: c(); d()\n",
            "async for i in xs: a(); b()\n",
            "def f() -> int: x = 1; return x\n",
            "async def f() -> int: x = 1; return x\n",
            'test "t": assert True; print(1)\n',
            "struct P: x: int; y: int\n",
            "enum E: low; high\n",
            "class C: x = 1; y = 2\n",
            "with open_it() as f: a(); b()\n",
            "async with open_it() as f: a(); b()\n",
            "try: a(); b()\nexcept ValueError: c(); d()\n"
            "else: e(); f()\nfinally: g(); h()\n",
            "match r:\n    case ok(v): print(v); print(2)\n"
            "    case err(e): print(e); print(3)\n",
            "match r:\n    case _: print(0); print(3)\n",
            # ui action body: the suite lives inside the action.
            'ui App:\n    window title="x"\n    state n = 0\n'
            "    column:\n        text \"hi\"\n"
            "    action inc:\n"
            "        if n > 0: n = n + 1; print(n)\n",
            # A lambda colon is not a suite: the semicolon after
            # it still separates top-level statements.
            "f = lambda x: x; y = 2\n",
            "x = 1; y = 2\n",
        ]
        for source in family:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assert_same_ir(source)
        # The exact review reproduction, written back by --write.
        self.assertEqual(
            fmt(family[0]),
            "x = 1\nif x == 1: print(1); print(2)\nprint(3)\n")
        # A long inline suite wraps without leaving the suite.
        long_suite = ("def f() -> int: x = " + "a" * 50
                      + "; return x + " + "b" * 40 + "\n")
        out = self.assert_same_ir(long_suite)
        self.assertLessEqual(max(len(line) for line in
                                 out.splitlines()), 100)

    def test_ir_guard_refuses_changed_program_before_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            source = "if x: print(1); print(2)\n"
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            real = onyx.formatter.format_source
            try:
                # A formatter that moves print(2) out of the
                # suite, and one that emits broken syntax: both
                # are internal errors, never a write/traceback.
                for broken in ("if x: print(1)\nprint(2)\n",
                               "def f(:\n"):
                    onyx.formatter.format_source = \
                        lambda _s, broken=broken: broken
                    with self.assertRaises(onyx.OnyxError) as ctx:
                        onyx.cmd_fmt(path, "write")
                    self.assertEqual(ctx.exception.diagnostic.code,
                                     "ONX-E9001")
                    with open(path, encoding="utf-8") as f:
                        self.assertEqual(f.read(), source)
            finally:
                onyx.formatter.format_source = real

    def test_bracket_wrap_idempotent(self):
        cases = [
            "x = f(" + "a" * 75 + " + " + "b" * 20 + ", c, d)\n",
            "x = outer(inner(" + ", ".join(
                "arg%02d" % i + "x" * 20 for i in range(6))
            + "), other)\n",
            "x = f(" + "a" * 95 + ")\n",
            'return (f"' + "a" * 50 + '" f"' + "b" * 50
            + '" f"' + "c" * 50 + '")\n',
        ]
        # Generated long bracket expressions across lengths.
        for n in range(30, 130, 7):
            cases.append(
                "x = f(" + "a" * n + " + " + "b" * 20
                + ", c, d)\n")
            cases.append(
                "x = g(h(" + "a" * n + ", " + "b" * 30
                + "), " + "c" * 30 + ")\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                out = fmt(source)
                self.assertEqual(fmt(out), out)

    def test_number_dot_no_traceback(self):
        self.assertEqual(fmt("x = 1 .bit_length()\n"),
                         "x = 1 .bit_length()\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x = 1 .bit_length()\n")
            for args in (("fmt", path), ("fmt", "--write", path),
                         ("fmt", "--format", "json", path)):
                proc = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "onyx.py"),
                     *args], capture_output=True, text=True,
                    timeout=60, cwd=ROOT)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_line_limit_natural_breaks(self):
        cases = [
            "ok = " + "a" * 30 + " and " + "b" * 30 + " and "
            + "c" * 30 + " and " + "d" * 30 + "\n",
            "ok = " + "a" * 40 + " or " + "b" * 40 + " or "
            + "c" * 40 + "\n",
            "ok = not " + "a" * 40 + " and " + "b" * 40
            + " is not " + "c" * 30 + "\n",
            "ok = " + "a" * 45 + " not in " + "b" * 45 + "\n",
            "x = " + "a" * 40 + " if " + "c" * 30 + " else "
            + "b" * 30 + "\n",
            "a, b = " + "x" * 50 + ", " + "y" * 50 + "\n",
            "from m import " + "a" * 40 + ", " + "b" * 40
            + ", " + "c" * 40 + "\n",
            "x = f(" + "a" * 95 + ")\n",
            "xs = [" + "a" * 40 + " for " + "a" * 20 + " in "
            + "b" * 40 + " if " + "c" * 30 + "]\n",
            "x = " + "a" * 60
            + ".method_one().method_two().method_three()\n",
            # The continuation backslash counts against the
            # limit: without reserving it the first line is 101.
            "total = " + "a" * 91 + " + " + "b" * 10 + " + c\n",
            # The element comma counts too.
            "x = f(" + "a" * 70 + " + " + "b" * 24 + ", c)\n",
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def run_fmt(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"), *args],
            capture_output=True, timeout=60, cwd=cwd or ROOT)

    def test_json_diff_deterministic_and_endings(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "wb") as f:
                f.write(b"x=1\r\n")
            outputs = []
            for spelling in ("a.onx", "./a.onx", path,
                             os.path.join(tmp, ".", "a.onx")):
                proc = self.run_fmt("fmt", "--check", "--format",
                                    "json", spelling, cwd=tmp)
                self.assertEqual(proc.returncode, 1)
                outputs.append(proc.stdout)
            self.assertEqual(len(set(outputs)), 1, outputs)
            envelope = json.loads(outputs[0])
            diag = envelope["diagnostics"][0]
            self.assertEqual(diag["code"], "ONX-E7501")
            self.assertEqual(diag["span"]["start"]["line"], 1)
            self.assertIn("\\ line ends with CRLF",
                          envelope["output"])
            self.assertIn("--- a.onx\n", envelope["output"])
            # CRLF alone, content already formatted: line 1.
            with open(path, "wb") as f:
                f.write(b"x = 1\r\n")
            proc = self.run_fmt("fmt", "--check", "--format",
                                "json", "a.onx", cwd=tmp)
            envelope = json.loads(proc.stdout)
            self.assertEqual(
                envelope["diagnostics"][0]["span"]["start"]
                ["line"], 1)
            # No final newline: marked, never merged.
            with open(path, "wb") as f:
                f.write(b"x = 1")
            proc = self.run_fmt("fmt", "--diff", path)
            text = proc.stdout.decode()
            self.assertIn("-x = 1\n\\ No newline at end of file\n"
                          "+x = 1\n", text)
            proc = self.run_fmt("fmt", "--check", "--format",
                                "json", "a.onx", cwd=tmp)
            envelope = json.loads(proc.stdout)
            self.assertEqual(
                envelope["diagnostics"][0]["span"]["start"]
                ["line"], 1)
            # CR alone is marked too.
            with open(path, "wb") as f:
                f.write(b"x = 1\ry = 2\r")
            proc = self.run_fmt("fmt", "--diff", path)
            self.assertIn("\\ line ends with CR",
                          proc.stdout.decode())

    def test_write_hardlink_readonly_xattrs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            link = os.path.join(tmp, "b.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x=1\n")
            os.link(path, link)
            inode = os.stat(path).st_ino
            proc = self.run_fmt("fmt", "--write", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(os.stat(path).st_ino, inode)
            with open(link, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x = 1\n")
            # Read-only: refused, bytes untouched.
            with open(path, "w", encoding="utf-8") as f:
                f.write("y=2\n")
            os.chmod(path, 0o444)
            try:
                proc = self.run_fmt("fmt", "--write", path)
                self.assertEqual(proc.returncode, 1)
                self.assertIn(b"read-only", proc.stderr)
                with open(path, encoding="utf-8") as f:
                    self.assertEqual(f.read(), "y=2\n")
            finally:
                os.chmod(path, 0o644)
            # xattrs survive the atomic replace where supported.
            if hasattr(os, "setxattr"):
                os.unlink(link)
                with open(path, "w", encoding="utf-8") as f:
                    f.write("z=3\n")
                try:
                    os.setxattr(path, "user.onyx_fmt", b"keep")
                except OSError:
                    self.skipTest("xattrs unsupported here")
                proc = self.run_fmt("fmt", "--write", path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    os.getxattr(path, "user.onyx_fmt"), b"keep")

    def test_bogus_flag_alone_is_usage_error(self):
        for args in (("fmt", "--bogus"), ("fmt", "-x"),
                     ("fmt", "--bogus", "--write")):
            proc = self.run_fmt(*args)
            self.assertEqual(proc.returncode, 2, args)

    def test_many_comments_not_quadratic(self):
        import time
        source = "# c\n" * 12000 + "x=1\n"
        start = time.monotonic()
        out = fmt(source)
        elapsed = time.monotonic() - start
        self.assertTrue(out.endswith("x = 1\n"))
        self.assertLess(elapsed, 10,
                        f"12000 comments took {elapsed:.1f}s")

    def test_comment_tab_and_blank_around_dedent(self):
        self.assertEqual(fmt("x = 1 # a\tb\n"),
                         "x = 1  # a    b\n")
        self.assertEqual(
            fmt("if x:\n    a()\n\n# about else\nelse:\n    b()\n"),
            "if x:\n    a()\n# about else\nelse:\n    b()\n")
        self.assertEqual(
            fmt("if x:\n\n    # hi\n    a()\n"),
            "if x:\n    # hi\n    a()\n")




class Review52SecondBreaksTest(unittest.TestCase):
    """Permanent cases for the second adversarial 5.2 review."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def run_fmt(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"), *args],
            capture_output=True, text=True, timeout=60,
            cwd=cwd or ROOT)

    def test_contract_spacing_normalization_not_refused(self):
        cases = [
            "def f(x: int) -> int:\n    requires x>0\n"
            "    ensures result==x+1\n    return x+1\n",
            "def f(x: int) -> int:\n    requires   x   >   0\n"
            "    return x\n",
            # A long contract wraps; a multi-line one joins.
            "def f(x: int) -> int:\n    requires "
            + " and ".join(f"x != {i}" for i in range(20))
            + "\n    return x\n",
            "def f(x: int) -> int:\n    requires (x > 0 and\n"
            "              x < 100)\n    return x\n",
            # Whitespace inside a contract string is content,
            # not spacing: it survives byte-for-byte.
            'def f(s: str) -> int:\n    requires s=="a  b"\n'
            "    return 1\n",
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        self.assertIn('"a  b"', fmt(cases[-1]))
        # Every mode accepts the basic reproduction.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(cases[0])
            proc = self.run_fmt("fmt", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("requires x > 0", proc.stdout)
            proc = self.run_fmt("fmt", "--write", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = self.run_fmt("fmt", "--check", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_long_ui_lines_stay_one_line(self):
        # The ui parser reads physical lines: wrapping after
        # ``=`` produced ui syntax it rejects, so a structural
        # ui line stays long (the declared exception) instead
        # of being refused.  Action bodies are ordinary code
        # and still wrap to the limit.
        source = (
            'ui App:\n    window title="' + "t" * 90 + '"\n'
            '    state message = "' + "m" * 90 + '"\n'
            "    column padding=28 gap=16:\n"
            '        text "' + "x" * 90
            + '" size=16 weight=bold\n'
            '        button "' + "y" * 80
            + '" on_click=inc\n'
            "    action inc:\n"
            '        message = message + "' + "z" * 80 + '"\n')
        validate(source)
        out = self.assert_same_ir(source)
        lines = out.splitlines()
        self.assertIn('window title="' + "t" * 90 + '"', lines[1])
        self.assertIn('state message = "' + "m" * 90 + '"',
                      lines[2])
        self.assertIn('text "' + "x" * 90
                      + '" size=16 weight=bold', lines[4])
        self.assertIn('button "' + "y" * 80 + '" on_click=inc',
                      lines[5])
        # The action body wrapped instead of staying long.
        self.assertTrue(all(
            len(line) <= 100 for line in lines[7:]), out)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            proc = self.run_fmt("fmt", "--write", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = self.run_fmt("fmt", "--check", path)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_blank_comment_blank_before_dedent(self):
        family = [
            ("if x:\n    a()\n\n# c\n\nelse:\n    b()\n",
             "if x:\n    a()\n# c\nelse:\n    b()\n"),
            ("if x:\n    a()\n\n# c\n\nelif y:\n    b()\n",
             "if x:\n    a()\n# c\nelif y:\n    b()\n"),
            ("try:\n    a()\n\n# c1\n\n# c2\n\n"
             "except ValueError:\n    b()\n\n# c\n\n"
             "finally:\n    c()\n",
             "try:\n    a()\n# c1\n# c2\n"
             "except ValueError:\n    b()\n# c\n"
             "finally:\n    c()\n"),
            ("def f() -> int:\n    if x:\n        a()\n\n"
             "    # c\n\n    else:\n        b()\n"
             "    return 1\n",
             None),
        ]
        for source, expected in family:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                if expected is not None:
                    self.assertEqual(out, expected)

    def test_nested_bracket_element_continuation(self):
        source = ("x = [e[ccc] if a else " + "b" * 39
                  + " < " + "c" * 39 + ".ccc]\n")
        validate(source)
        out = self.assert_same_ir(source)
        self.assertEqual(
            out,
            "x = [\n    e[\n        ccc\n    ] if a else "
            + "b" * 39 + " < " + "c" * 39 + " \\\n"
            "    .ccc\n]\n")

    def test_line_limit_dict_slice_from_import(self):
        cases = [
            "x = {" + "a" * 48 + ": " + "b" * 48 + ", c: d}\n",
            "a" * 48 + "[" + "b" * 48 + ":" + "c" * 48 + "]\n",
            "from " + "a" * 48 + " import " + "b" * 48
            + ", " + "c" * 48 + "\n",
            # The same natural-break family: annotation colon,
            # import alias, keyword operand.
            "x: " + "a" * 48 + " = " + "b" * 48 + "\n",
            "from m import " + "a" * 48 + " as " + "b" * 48
            + "\n",
            "def f() -> int:\n    return " + "a" * 90 + "\n",
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def test_nested_and_large_list_performance(self):
        import time
        # Exponential before the wrap memo (depth 55 took
        # ~45s), quadratic before prefix bracket stacks
        # (5000 elements took >20s either way written).
        cases = [
            "x = " + "f(" * 60 + "1" + ")" * 60 + "\n",
            "x = [" + ", ".join(str(i) for i in range(5000))
            + "]\n",
            "x = [\n" + "\n".join(
                f"    {i}," for i in range(5000)) + "\n]\n",
        ]
        for source in cases:
            start = time.monotonic()
            out = fmt(source)
            elapsed = time.monotonic() - start
            self.assertEqual(fmt(out), out)
            self.assertLess(
                elapsed, 10,
                f"{len(source)} chars took {elapsed:.1f}s")

    def test_write_fsyncs_before_atomic_replace(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x=1\n")
            order = []
            real_fsync, real_replace = os.fsync, os.replace

            def fsync(fd):
                order.append("fsync")
                return real_fsync(fd)

            def replace(src, dst):
                order.append("replace")
                return real_replace(src, dst)

            with mock.patch.object(os, "fsync", fsync), \
                    mock.patch.object(os, "replace", replace):
                onyx._fmt_write(path, "x = 1\n")
            self.assertEqual(order, ["fsync", "replace"])
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x = 1\n")

    def test_dash_filename_after_double_dash(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("-odd.onx", "--write"):
                with open(os.path.join(tmp, name), "w",
                          encoding="utf-8") as f:
                    f.write("x=1\n")
            proc = self.run_fmt("fmt", "--", "-odd.onx", cwd=tmp)
            self.assertEqual((proc.returncode, proc.stdout),
                             (0, "x = 1\n"))
            proc = self.run_fmt("fmt", "--write", "--",
                                "-odd.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = self.run_fmt("fmt", "--check", "--",
                                "-odd.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # A file named like a flag is a file after --.
            proc = self.run_fmt("fmt", "--write", "--",
                                "--write", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(os.path.join(tmp, "--write"),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), "x = 1\n")
            for args in (("fmt", "--"), ("fmt", "--", "a", "b"),
                         ("fmt", "a.onx", "--", "-odd.onx"),
                         ("fmt", "--bogus", "--", "-odd.onx")):
                proc = self.run_fmt(*args, cwd=tmp)
                self.assertEqual(proc.returncode, 2, args)


class Review52ThirdBreaksTest(unittest.TestCase):
    """Permanent cases for the third adversarial 5.2 review."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_nested_long_expression_is_fixed_point(self):
        # The review's minimized case: an author segment inside
        # ``[`` whose tail closes the last bracket and continues
        # with a ternary.  The continuation indent disagreed
        # between the canonical wrap and the segment path, so
        # every mode refused the valid file ONX-E9001
        # "not idempotent".  The same file on one line always
        # formatted fine.
        source = (
            "x = [e,\n"
            "    a] + {a: e} if ffffffffffffffffff else "
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaa.fffffff."
            "ggggggggggggggggggggggggggggggg\n")
        validate(source)
        out = self.assert_same_ir(source)
        self.assertEqual(
            out,
            "x = [e,\n"
            "    a] + {\n"
            "        a: e\n"
            "    } if ffffffffffffffffff else "
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaa.fffffff \\\n"
            "    .ggggggggggggggggggggggggggggggg\n")
        one_line = (
            "x = [e, a] + {a: e} if ffffffffffffffffff else "
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaa.fffffff."
            "ggggggggggggggggggggggggggggggg\n")
        validate(one_line)
        out = self.assert_same_ir(one_line)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()), 100, out)

    def test_generated_nested_expressions_fixed_point(self):
        # ~1.8% of the review's generated nested expressions
        # were refused as not idempotent.  Deterministic
        # generator in the same family (brackets/ternary/
        # and/or/comprehension/dict, author breaks inside
        # brackets): every valid case formats, the result is
        # a fixed point with the same IR, and no line exceeds
        # the limit.
        rng = random.Random(20261230)

        def name():
            return rng.choice("abcdefg") * rng.choice(
                [1, 3, 7, 12, 18, 25, 32, 39, 48])

        def expr(depth=0):
            if depth > 3 or rng.random() < 0.3:
                base = name()
                if rng.random() < 0.3:
                    base += "." + name()
                if rng.random() < 0.2:
                    base += "[" + name() + "]"
                return base
            kind = rng.randrange(8)
            if kind == 0:
                return (f"{expr(depth + 1)} "
                        f"{rng.choice(['+', '-', '*', '==', '<', 'and', 'or'])} "
                        f"{expr(depth + 1)}")
            if kind == 1:
                return (f"{expr(depth + 1)} if {expr(depth + 1)} "
                        f"else {expr(depth + 1)}")
            if kind == 2:
                return "f(" + ", ".join(
                    expr(depth + 1)
                    for _ in range(rng.randint(1, 3))) + ")"
            if kind == 3:
                return "[" + ", ".join(
                    expr(depth + 1)
                    for _ in range(rng.randint(1, 3))) + "]"
            if kind == 4:
                return "{" + name() + ": " + expr(depth + 1) + "}"
            if kind == 5:
                return "(" + expr(depth + 1) + ")"
            if kind == 6:
                return (f"[{expr(depth + 1)} for {name()} "
                        f"in {expr(depth + 1)}]")
            return f"{expr(depth + 1)}.{name()}({expr(depth + 1)})"

        checked = 0
        for _ in range(300):
            source = "x = " + expr() + "\n"
            if rng.random() < 0.6:
                positions = [i + 1 for i, ch in enumerate(source)
                             if ch in ",([{"]
                rng.shuffle(positions)
                chosen = sorted(positions[:rng.randint(0, 3)])
                parts, last = [], 0
                for pos in chosen:
                    parts.append(source[last:pos])
                    parts.append("\n    ")
                    last = pos
                    while last < len(source) \
                            and source[last] == " ":
                        last += 1
                parts.append(source[last:])
                source = "".join(parts)
            try:
                validate(source)
            except Exception:
                continue
            checked += 1
            out = self.assert_same_ir(source)
            self.assertLessEqual(
                max(len(line) for line in out.splitlines()),
                100, out)
        self.assertGreater(checked, 250)

    def test_line_limit_kwarg_default_and_walrus(self):
        # Break 2: a 48-char name = 48-char value element
        # stayed at 102 (kwarg/default) and a walrus at 104,
        # though breaking after (or before) ``=``/``:=`` is a
        # whitespace-only natural break.
        cases = [
            "x = f(" + "a" * 48 + "=" + "b" * 48
            + ", " + "c" * 48 + "=d)\n",
            "def f(" + "a" * 48 + ": int = " + "b" * 48
            + ", " + "c" * 48 + ": int = 1) -> int:\n"
            "    return 1\n",
            "def f(" + "a" * 48 + "=" + "b" * 48
            + ", " + "c" * 48 + "=1) -> int:\n    return 1\n",
            "f = lambda " + "a" * 48 + "=" + "b" * 48
            + ": " + "a" * 48 + "\n",
            # Before-``=`` break at the exact boundary: the
            # name alone fills the line, ``=value`` continues.
            "x = f(" + "a" * 96 + "=" + "b" * 48 + ", c=d)\n",
            "x = (" + "a" * 48 + " := " + "b" * 48
            + ") + " + "c" * 48 + "\n",
            "if (" + "a" * 48 + " := " + "b" * 48
            + ") and " + "c" * 48 + ":\n    print(1)\n",
            "x = [" + "a" * 48 + " := " + "b" * 48
            + ", " + "c" * 48 + "]\n",
            "x = [y for y in z if (" + "a" * 48
            + " := " + "b" * 48 + ")]\n",
        ]
        # Length sweep around the limit for both families.
        for size in (44, 45, 46, 47, 48, 49, 50, 60):
            cases.append(
                "x = f(" + "a" * size + "=" + "b" * size
                + ", c=d)\n")
            cases.append(
                "x = (" + "a" * size + " := " + "b" * size
                + ") + c\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def test_inner_comment_long_segment_not_refused(self):
        # A long author segment ending in an inner comment:
        # the comma cut must not land on the comment item
        # (it crashed the wrap when comma cuts inside
        # brackets were added).
        source = ("x = f(\n    " + "a" * 60 + " + " + "b" * 60
                  + ",  # first\n    c)\n")
        validate(source)
        out = self.assert_same_ir(source)
        self.assertIn("# first", out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()), 100, out)

    def test_cli_write_then_check_on_review_cases(self):
        source = (
            "x = [e,\n"
            "    a] + {a: e} if ffffffffffffffffff else "
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaa.fffffff."
            "ggggggggggggggggggggggggggggggg\n"
            "y = f(" + "a" * 48 + "=" + "b" * 48
            + ", " + "c" * 48 + "=d)\n"
            "z = (" + "a" * 48 + " := " + "b" * 48
            + ") + " + "c" * 48 + "\n")
        validate(source)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            for mode in ("--write", "--check", "--diff"):
                proc = subprocess.run(
                    [sys.executable,
                     os.path.join(ROOT, "onyx.py"),
                     "fmt", mode, path],
                    capture_output=True, text=True, timeout=60,
                    cwd=ROOT)
                self.assertEqual(
                    proc.returncode, 0, (mode, proc.stderr))
            with open(path, encoding="utf-8") as f:
                written = f.read()
            self.assertEqual(fmt(written), written)
            self.assertLessEqual(
                max(len(line) for line in written.splitlines()),
                100, written)


class CliTest(unittest.TestCase):
    def run_onx(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "onyx.py"), *args],
            capture_output=True, text=True, timeout=60,
            cwd=cwd or ROOT)

    def write(self, tmp, name, text):
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path

    def test_print_write_check_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "a.onx", "x=1 # hi\n")
            proc = self.run_onx("fmt", path)
            self.assertEqual((proc.returncode, proc.stdout),
                             (0, "x = 1  # hi\n"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x=1 # hi\n")
            proc = self.run_onx("fmt", "--diff", path)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("-x=1 # hi", proc.stdout)
            self.assertIn("+x = 1  # hi", proc.stdout)
            proc = self.run_onx("fmt", "--check", path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("@@", proc.stdout)
            self.assertIn("not formatted", proc.stderr)
            proc = self.run_onx("fmt", "--write", path)
            self.assertEqual(proc.returncode, 0)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x = 1  # hi\n")
            proc = self.run_onx("fmt", "--check", path)
            self.assertEqual((proc.returncode, proc.stdout), (0, ""))
            # One changed space makes --check fail, diff names it.
            self.write(tmp, "a.onx", "x = 1  # hi\n\ny=2\n")
            proc = self.run_onx("fmt", "--check", path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("-y=2", proc.stdout)
            self.assertIn("line 3", proc.stderr)

    def test_broken_file_refused_nothing_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            for source in ("def f(:\n", "x = \n",
                           "ui App:\n    window title=1\n"
                           "    bogus thing here\n"):
                path = self.write(tmp, "bad.onx", source)
                before = open(path, "rb").read()
                for mode in ("--write", "--check", "--diff"):
                    proc = self.run_onx("fmt", mode, path)
                    self.assertEqual(proc.returncode, 1,
                                     (source, mode, proc.stdout))
                proc = self.run_onx("fmt", path)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(open(path, "rb").read(), before)

    def test_broken_file_json_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "bad.onx", "def f(:\n")
            proc = self.run_onx("fmt", "--write", "--format",
                                "json", path)
            self.assertEqual(proc.returncode, 1)
            import json
            envelope = json.loads(proc.stdout)
            self.assertEqual(envelope["command"], "fmt")
            self.assertFalse(envelope["ok"])
            self.assertRegex(
                envelope["diagnostics"][0]["code"], r"^ONX-E0")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "def f(:\n")

    def test_usage_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "a.onx", "x = 1\n")
            for args in (("fmt",), ("fmt", path, path),
                         ("fmt", "--write", "--check", path),
                         ("fmt", "--write", "--write", path),
                         ("fmt", "--bogus", path),
                         ("fmt", "--bogus"),
                         ("build", "--write", path),
                         ("fmt", "--help", path)):
                proc = self.run_onx(*args)
                self.assertEqual(proc.returncode, 2, args)
            proc = self.run_onx("fmt", "--help")
            self.assertEqual(proc.returncode, 0)
            self.assertIn("onx fmt", proc.stdout)
            proc = self.run_onx("fmt", "missing.onx", cwd=tmp)
            self.assertEqual(proc.returncode, 1)

    def test_json_print_and_check(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "a.onx", "x=1\n")
            proc = self.run_onx("fmt", "--format", "json", path)
            self.assertEqual(proc.returncode, 0)
            envelope = json.loads(proc.stdout)
            self.assertEqual(envelope["output"], "x = 1\n")
            self.assertTrue(envelope["ok"])
            proc = self.run_onx("fmt", "--check", "--format",
                                "json", path)
            self.assertEqual(proc.returncode, 1)
            envelope = json.loads(proc.stdout)
            self.assertEqual(envelope["diagnostics"][0]["code"],
                             "ONX-E7501")
            self.assertIn("-x=1", envelope["output"])


if __name__ == "__main__":
    unittest.main()
