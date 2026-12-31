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
4. A file the frontend parser cannot parse is refused
   with its 5.0 diagnostic and --write leaves its bytes
   untouched; fmt does not run check (lambda and deep
   nesting format, check rejects them -- declared).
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


def _mangle_layout(source):
    """Layout-only mangle: trailing spaces + CRLF.  A line
    ending in a continuation backslash gets no trailing
    spaces -- the grammar requires the backslash at end of
    line, so spaces after it would change a valid program
    into a syntax error instead of mangling its layout
    (examples/study_tasks/report.onx has such a line)."""
    return "\r\n".join(
        line + "   " if line.strip()
        and not line.rstrip().endswith("\\") else line
        for line in source.splitlines()) + "\r\n"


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
            mangled = _mangle_layout(source)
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

    def test_mangle_layout_keeps_backslash_continuation_valid(self):
        # Permanent case (full-discovery error 2026-12-31):
        # the layout mangle used to append trailing spaces
        # after a continuation backslash, turning the valid
        # corpus file examples/study_tasks/report.onx into a
        # syntax error before formatting was even compared.
        source = ("def f(a: int, b: int) -> int:\n"
                  "    requires a > 0 or \\\n"
                  "        b > 0\n"
                  "    return a\n")
        mangled = _mangle_layout(source)
        self.assertNotEqual(mangled, source)
        self.assertIn("or \\\r\n", mangled)
        self.assertEqual(formatter._signature(mangled),
                         formatter._signature(source))
        self.assertEqual(fmt(mangled), fmt(source))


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


class Review52FourthBreaksTest(unittest.TestCase):
    """Permanent cases for the fourth adversarial 5.2 review."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_break_after_operator_and_header_keywords(self):
        # Break-before cannot fit (operator/keyword plus a
        # near-limit operand exceeds 100 on the continuation
        # line) but break-after can: every line fits, the
        # result is a fixed point with the same IR.
        cases = [
            "x = a + " + "b" * 95 + "\n",
            "x = a * " + "b" * 94 + " - c\n",
            "ok = a and " + "b" * 95 + "\n",
            "ok = a or " + "b" * 95 + "\n",
            "ok = a in " + "b" * 95 + "\n",
            "ok = a is " + "b" * 95 + "\n",
            "ok = a not in " + "b" * 95 + "\n",
            "ok = a is not " + "b" * 95 + "\n",
            "x = a if c else " + "b" * 95 + "\n",
            "while " + "a" * 95 + ":\n    pass\n",
            "if x:\n    pass\nelif " + "a" * 95 + ":\n"
            "    pass\nelse:\n    pass\n",
            "match " + "a" * 95 + ":\n    case _:\n"
            "        pass\n",
            "class " + "A" * 95 + ":\n    x = 1\n",
            "struct " + "A" * 95 + ":\n    x: int\n",
            "enum " + "A" * 95 + ":\n    low\n",
            "def f() -> int:\n    requires " + "a" * 90
            + "\n    return 1\n",
            "def f() -> int:\n    ensures " + "a" * 90
            + "\n    return 1\n",
            "from " + "a" * 94 + " import b\n",
            # Inside brackets the continuation is implicit.
            "x = f(a + " + "b" * 95 + ", c)\n",
            "x = f(a and " + "b" * 95 + ")\n",
        ]
        # Boundary sweep: at every length where the
        # after-break fits, the output fits.
        for size in range(88, 96):
            cases.append("while " + "a" * size + ":\n"
                         "    pass\n")
        for size in range(88, 97):
            cases.append("x = a + " + "b" * size + "\n")
            cases.append("ok = a and " + "b" * size + "\n")
            cases.append("x = a if c else " + "b" * size
                         + "\n")
        for size in range(88, 95):
            cases.append("from " + "a" * size + " import b\n")
        for size in range(86, 93):
            cases.append("def f() -> int:\n    requires "
                         + "a" * size + "\n    return 1\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        # The exact after-break shapes.
        self.assertEqual(
            fmt("while " + "a" * 95 + ":\n    pass\n"),
            "while \\\n    " + "a" * 95 + ":\n    pass\n")
        self.assertEqual(
            fmt("x = a + " + "b" * 95 + "\n"),
            "x = a + \\\n    " + "b" * 95 + "\n")
        self.assertEqual(
            fmt("from " + "a" * 94 + " import b\n"),
            "from \\\n    " + "a" * 94 + " \\\n"
            "    import b\n")

    def test_break_before_still_preferred_when_it_fits(self):
        # The after-break is a fallback only: a line whose
        # break-before fits keeps that shape exactly.
        self.assertEqual(
            fmt("total = first_value + second_value + "
                "third_value + fourth_value + fifth_value + "
                "sixth_value + seventh\n"),
            "total = first_value + second_value + "
            "third_value + fourth_value + fifth_value + "
            "sixth_value \\\n    + seventh\n")
        self.assertEqual(
            fmt("while " + "a" * 60 + " or " + "b" * 60
                + ":\n    pass\n"),
            "while " + "a" * 60 + " \\\n    or " + "b" * 60
            + ":\n    pass\n")
        self.assertEqual(
            fmt("ok = " + "a" * 40 + " and " + "b" * 40
                + " and " + "c" * 40 + "\n"),
            "ok = " + "a" * 40 + " and " + "b" * 40
            + " \\\n    and " + "c" * 40 + "\n")

    def test_break_after_with_comments(self):
        # A trailing comment counts against the limit on the
        # after-break line; an inner comment never moves
        # across code and the segment still fits.
        cases = [
            "x = a + " + "b" * 88 + "  # note\n",
            "x = f(a +  # plus\n      " + "b" * 95 + ")\n",
            "x = f(\n    a +\n    # plus\n    "
            + "b" * 95 + ")\n",
            "x = f(\n    a + " + "b" * 60
            + ",  # first\n    c)\n",
            "while " + "a" * 80 + ":  # loop\n    pass\n",
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
                self.assertEqual(
                    formatter._signature(source),
                    formatter._signature(out))
        self.assertEqual(
            fmt(cases[0]),
            "x = a + \\\n    " + "b" * 88 + "  # note\n")

    def test_left_chain_10000_terms_not_refused(self):
        # The IR key was recursive (and nested-tuple equality
        # recurses too): a 10000-term left chain was refused
        # ONX-E9001 although formatting it is fine.
        source = "x = " + " + ".join(["a"] * 10000) + "\n"
        validate(source)
        out = self.assert_same_ir(source)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out[:200])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            for mode in ("--write", "--check"):
                proc = subprocess.run(
                    [sys.executable,
                     os.path.join(ROOT, "onyx.py"),
                     "fmt", mode, path],
                    capture_output=True, text=True, timeout=60,
                    cwd=ROOT)
                self.assertEqual(
                    proc.returncode, 0, (mode, proc.stderr))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), out)

    def test_ir_key_distinguishes_deep_and_contract(self):
        # The flat iterative key keeps the old distinctions:
        # a changed term 10000 deep, contract content (but
        # not contract spacing).
        source = "x = " + " + ".join(["a"] * 10000) + "\n"
        changed = source[:-3] + "b\n"
        self.assertNotEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(source, "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(changed, "a.onx")))
        tight = ("def f(x: int) -> int:\n    requires x>0\n"
                 "    return x\n")
        spaced = ("def f(x: int) -> int:\n"
                  "    requires x > 0\n    return x\n")
        other = ("def f(x: int) -> int:\n"
                 "    requires x > 1\n    return x\n")
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(tight, "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(spaced, "a.onx")))
        self.assertNotEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(tight, "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(other, "a.onx")))

    def test_sibling_paren_groups_not_quadratic(self):
        import time
        # Exploding one sibling group re-wrapped the whole
        # tail (rendering it, scanning its pairs and its
        # output lines) at every level: 4000 siblings took
        # >30s.  Prefix lengths, a segment tree for the
        # widest groups and carried line stats make it
        # linear in the tail.
        source = "x = " + " + ".join(["f(a, b)"] * 4000) \
            + "\n"
        start = time.monotonic()
        out = fmt(source)
        elapsed = time.monotonic() - start
        self.assertEqual(fmt(out), out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out[:200])
        self.assertLess(
            elapsed, 10,
            f"4000 sibling groups took {elapsed:.1f}s")


class Review52FifthBreaksTest(unittest.TestCase):
    """Permanent cases for the fifth adversarial 5.2 review."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_break_after_keywords_unary_and_star(self):
        # Break-after was missing for except/case/with/as
        # (import-as included)/global/nonlocal/lambda/test/
        # def-after-async and for unary -/~/+ and call */**:
        # at every size where the operand alone fits the
        # continuation line, the output fits, is a fixed
        # point and keeps the same IR.
        cases = []
        for size in range(93, 96):
            cases.append("try:\n    pass\nexcept " + "a" * size
                         + ":\n    pass\n")
            cases.append("try:\n    pass\nexcept ValueError as "
                         + "a" * size + ":\n    pass\n")
        cases.append("match x:\n    case " + "a" * 91
                     + ":\n        pass\n")
        cases.append("with " + "a" * 95 + ":\n    pass\n")
        cases.append("with open(p) as " + "a" * 95
                     + ":\n    pass\n")
        cases.append("async def f() -> int:\n    async with "
                     + "a" * 91 + ":\n        pass\n"
                     "    return 1\n")
        for size in range(94, 97):
            cases.append("import mod as " + "a" * size + "\n")
            cases.append("from mod import thing as "
                         + "a" * size + "\n")
        for size in range(90, 93):
            cases.append("def f() -> int:\n    global "
                         + "a" * size + "\n    return 1\n")
        for size in range(84, 89):
            cases.append(
                "def f() -> int:\n    x = 1\n"
                "    def g() -> int:\n        nonlocal "
                + "a" * size + "\n        return x\n"
                "    return g()\n")
        for size in range(87, 94):
            cases.append("f = lambda " + "a" * size + ": 1\n")
        cases.append('test "' + "a" * 93
                     + '":\n    assert True\n')
        for size in range(88, 96):
            cases.append("async def " + "a" * size
                         + "() -> int:\n    return 1\n")
        for sign in ("-", "~", "+"):
            cases.append("x = " + sign + "a" * 96 + "\n")
        cases.append("def f() -> int:\n    return -"
                     + "a" * 92 + "\n")
        cases.append("x = f(*" + "a" * 96 + ")\n")
        cases.append("x = f(a, *" + "a" * 96 + ")\n")
        for size in (95, 96):
            cases.append("x = f(**" + "a" * size + ")\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        # The exact after-break shapes.
        self.assertEqual(
            fmt("try:\n    pass\nexcept " + "a" * 95
                + ":\n    pass\n"),
            "try:\n    pass\nexcept \\\n    " + "a" * 95
            + ":\n    pass\n")
        self.assertEqual(
            fmt("match x:\n    case " + "a" * 91
                + ":\n        pass\n"),
            "match x:\n    case \\\n        " + "a" * 91
            + ":\n        pass\n")
        self.assertEqual(
            fmt("with open(p) as " + "a" * 95 + ":\n    pass\n"),
            "with open(p) as \\\n    " + "a" * 95
            + ":\n    pass\n")
        self.assertEqual(
            fmt("import mod as " + "a" * 96 + "\n"),
            "import mod as \\\n    " + "a" * 96 + "\n")
        self.assertEqual(
            fmt("f = lambda " + "a" * 93 + ": 1\n"),
            "f = lambda \\\n    " + "a" * 93 + ": 1\n")
        self.assertEqual(
            fmt('test "' + "a" * 93 + '":\n    assert True\n'),
            'test \\\n    "' + "a" * 93 + '":\n'
            "    assert True\n")
        self.assertEqual(
            fmt("x = -" + "a" * 96 + "\n"),
            "x = - \\\n    " + "a" * 96 + "\n")
        self.assertEqual(
            fmt("x = f(*" + "a" * 96 + ")\n"),
            "x = f(\n    *\n    " + "a" * 96 + "\n)\n")
        # A fitting line is never restyled by the new cuts.
        self.assertEqual(fmt("f = lambda x: x + 1\n"),
                         "f = lambda x: x + 1\n")
        self.assertEqual(fmt("x = -a + b\n"), "x = -a + b\n")
        self.assertEqual(
            fmt("try:\n    pass\nexcept ValueError:\n"
                "    pass\n"),
            "try:\n    pass\nexcept ValueError:\n    pass\n")

    def test_sibling_chain_7000_not_recursion_error(self):
        # Exploding one sibling group re-wraps the tail:
        # the recursive wrap spent two stack frames per
        # sibling and 7000 siblings died with
        # RecursionError.  The wrap search is iterative
        # (explicit heap stack, rope results) now.
        source = "x = " + " + ".join(["f(a, b)"] * 7000) \
            + "\n"
        validate(source)
        out = self.assert_same_ir(source)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out[:200])

    def test_no_candidate_fits_tail_scan_not_quadratic(self):
        import time
        # No candidate fits (every exploded element is
        # 101): rescanning the whole tail for a chunk
        # candidate at every sibling level was quadratic
        # (1000 siblings took >25s).  A lower bound on any
        # candidate's longest line ends the search once
        # the best candidate meets it, and the chunk scan
        # abandons a tail it cannot beat.
        shapes = [
            ("x = " + " + ".join(
                ["f(" + "a" * 97 + ")"] * 2000) + "\n", 101),
            # 101, not 102, since the ninth review: the
            # fallback break before the comma seats the
            # 97-char element alone at indent 4.
            ("x = " + " + ".join(
                ["f(a, b)"] * 1000
                + ["f(" + "a" * 97 + ", b)"]
                + ["f(a, b)"] * 1000) + "\n", 101),
        ]
        for source, expected_max in shapes:
            with self.subTest(expected_max=expected_max):
                validate(source)
                start = time.monotonic()
                out = fmt(source)
                elapsed = time.monotonic() - start
                self.assertEqual(fmt(out), out)
                self.assertEqual(
                    max(len(line) for line in out.splitlines()),
                    expected_max, out[:200])
                self.assertLess(
                    elapsed, 10,
                    f"no-fit chain took {elapsed:.1f}s")

    def test_deep_nesting_packed_closers_fit(self):
        # f(f(...)) at depth 188+ stayed over the limit:
        # nested-group explosion indents one level per
        # packed group run and the closer run had no cut
        # to split across lines, although a packed shape
        # fits.  Break-before-closer packing (seated where
        # the segment path seats closer segments) fits.
        for depth in (188, 200, 210):
            source = "x = " + "f(" * depth + "a" \
                + ")" * depth + "\n"
            with self.subTest(depth=depth):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out[:200])

    def test_ir_key_position_keys_path_aware_only(self):
        # Position keys were dropped from every dict by name,
        # so the IR guard was blind to a ui state/action
        # *named* line/col: states/actions are user-keyed
        # dicts, their keys are names, not positions.  The
        # drop is path-aware now -- known ui-spec shapes
        # (root/element/action record) only.
        source = (
            'ui App:\n    window title="t"\n'
            "    state line = 1\n    state col = 2\n"
            "    column padding=28:\n"
            '        text "hi"\n'
            '        button "go" on_click=line\n'
            "    action line:\n        line=line+1\n"
            "    action col:\n        col=col+1\n")
        validate(source)
        self.assert_same_ir(source)

        def key(text):
            return onyx._fmt_ir_key(
                onyx._fmt_parse(text, "a.onx"))

        for changed in (
                source.replace("state line = 1",
                               "state line = 99"),
                source.replace("state col = 2",
                               "state col = 99"),
                source.replace("line=line+1", "line=line+99"),
                source.replace("col=col+1", "col=col+99")):
            self.assertNotEqual(key(source), key(changed),
                                changed)
        # A dict off the known paths keeps every key.
        self.assertNotEqual(onyx._fmt_ir_key({"line": 1}),
                            onyx._fmt_ir_key({"line": 2}))
        self.assertNotEqual(
            onyx._fmt_ir_key({"props": {"col": 1}}),
            onyx._fmt_ir_key({"props": {"col": 2}}))
        # Real positions still do not count: the whole ui
        # shifted down, and a prop column shifted right.
        self.assertEqual(key(source), key("\n\n" + source))
        self.assertEqual(
            key(source),
            key(source.replace("column padding",
                               "column  padding")))
        # state_surrogate_pos is a position too: formatting
        # inserts the blank line before ui, shifting it, and
        # the valid file must not be refused for that.
        surrogate = (
            "x = 1\nui App:\n"
            '    window title="t"\n'
            '    state s = "\\ud800"\n'
            "    column:\n"
            '        text "hi"\n')
        validate(surrogate)
        self.assert_same_ir(surrogate)

    def test_ir_key_contract_text_only_generated(self):
        # Contract text was whitespace-normalized for any
        # call named __onyx_requires__/__onyx_ensures__, so a
        # user-written call's string argument compared equal
        # across a spacing change inside the string.  Only
        # the parser-generated contract (Expr statement, all
        # three nodes at the keyword's position) normalizes.
        def key(text):
            return onyx._fmt_ir_key(
                onyx._fmt_parse(text, "a.onx"))

        generated = (
            "def f(x: int) -> int:\n    requires x>0\n"
            "    ensures result>x\n    return x\n")
        spaced = (
            "def f(x: int) -> int:\n    requires x > 0\n"
            "    ensures result > x\n    return x\n")
        validate(generated)
        self.assert_same_ir(generated)
        self.assertEqual(key(generated), key(spaced))
        user_calls = [
            ('def f(x: int) -> int:\n'
             '    __onyx_requires__(x>0, "x  >  0")\n'
             "    return x\n",
             'def f(x: int) -> int:\n'
             '    __onyx_requires__(x>0, "x > 0")\n'
             "    return x\n"),
            ('x = __onyx_ensures__(y, "a  b")\n',
             'x = __onyx_ensures__(y, "a b")\n'),
            ('__onyx_requires__(\n    x,\n    "a  b")\n',
             '__onyx_requires__(\n    x,\n    "a b")\n'),
        ]
        for tight, other in user_calls:
            with self.subTest(source=tight[:40]):
                validate(tight)
                self.assert_same_ir(tight)
                self.assertNotEqual(key(tight), key(other))

    def test_diff_header_sanitizes_filename(self):
        # A newline in the file name forged extra diff
        # header lines and an ANSI sequence reached the
        # terminal raw.  The header name is escaped
        # visibly; ordinary (Arabic included) names and
        # the diff body are unchanged.
        evil = "evil\n--- fake.onx\x1b[31mRED\x1b[0m.onx"
        diff = formatter.diff_source("x=1\n", "x = 1\n", evil)
        lines = diff.splitlines()
        self.assertEqual(
            lines[0],
            "--- evil\\n--- fake.onx\\x1b[31mRED\\x1b[0m.onx")
        self.assertEqual(
            lines[1],
            "+++ evil\\n--- fake.onx\\x1b[31mRED\\x1b[0m.onx"
            " (formatted)")
        self.assertNotIn("\x1b", diff)
        for name, header in (
                ("a\rb\x07c\x7fd\x9be.onx",
                 "--- a\\rb\\x07c\\x7fd\\x9be.onx"),
                ("a\tb.onx", "--- a\\tb.onx"),
                # A literal backslash-n is not an escaped
                # newline: the two names stay distinct.
                # On Windows the backslash is a separator,
                # so the basename is nb.onx (run 89).
                ("a\\nb.onx",
                 "--- nb.onx" if os.name == "nt"
                 else "--- a\\\\nb.onx"),
                ("ملف.onx", "--- ملف.onx"),
                ("./a.onx", "--- a.onx")):
            with self.subTest(name=name):
                diff = formatter.diff_source(
                    "x=1\n", "x = 1\n", name)
                self.assertEqual(diff.splitlines()[0], header)
                self.assertTrue(all(
                    ord(ch) >= 0x20 or ch == "\n"
                    for ch in diff), repr(diff))
        # End to end: a real file with a newline/ANSI name.
        if os.name != "nt":
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, evil)
                with open(path, "w", encoding="utf-8") as f:
                    f.write("x=1\n")
                proc = subprocess.run(
                    [sys.executable,
                     os.path.join(ROOT, "onyx.py"),
                     "fmt", "--diff", path],
                    capture_output=True, text=True, timeout=60,
                    cwd=ROOT)
                self.assertEqual(proc.returncode, 0,
                                 proc.stderr)
                self.assertNotIn("\x1b", proc.stdout)
                self.assertEqual(
                    proc.stdout.splitlines()[0],
                    "--- evil\\n--- fake.onx"
                    "\\x1b[31mRED\\x1b[0m.onx")


class FormatterSegmentBreaksTest(unittest.TestCase):
    """Permanent cases for the segment/wrap review breaks:
    a segment starting with an operator or linking word, a
    segment holding a multi-line string, the no-fit chain
    inside brackets, and ternary ``else [`` level raising."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_segment_starting_with_operator_or_word(self):
        # The segment itself starts with the operator/word,
        # so there is no break-before cut inside it: the
        # after-break cut goes right after the operator at
        # the segment start, and the near-limit operand
        # alone fits the continuation line.
        cases = [
            "x = [a\n    + " + "b" * 95 + "]\n",
            "x = a \\\n    + " + "b" * 95 + "\n",
            "x = [a\n    * " + "b" * 95 + "]\n",
            "ok = [a\n    == " + "b" * 94 + "]\n",
            "x = [a\n    ." + "b" * 96 + "]\n",
            "ok = [a\n    and " + "b" * 93 + "]\n",
            "ok = [a\n    or " + "b" * 94 + "]\n",
            "ok = [a\n    in " + "b" * 94 + "]\n",
            "ok = [a\n    is " + "b" * 94 + "]\n",
            "x = [a if c\n    else " + "b" * 94 + "]\n",
            "xs = [a\n    for " + "b" * 94 + " in c]\n",
            "x = f(a\n    =" + "b" * 95 + ")\n",
            "with open(p) \\\n    as " + "a" * 95
            + ":\n    pass\n",
            "raise x \\\n    from " + "a" * 95 + "\n",
        ]
        for size in range(90, 97):
            cases.append("x = [a\n    + " + "b" * size
                         + "]\n")
            cases.append("x = [a if c\n    else "
                         + "b" * size + "]\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        self.assertEqual(
            fmt(cases[0]),
            "x = [a \\\n    +\n    " + "b" * 95 + "]\n")
        self.assertEqual(
            fmt(cases[1]),
            "x = a \\\n    + \\\n    " + "b" * 95 + "\n")
        # A canonical one-line chunk starting with the same
        # operator keeps the preferred break-after shape:
        # the segment-start cut does not split it into
        # ``x = a \\`` / ``+ \\`` / operand.
        self.assertEqual(
            fmt("x = a + " + "b" * 95 + "\n"),
            "x = a + \\\n    " + "b" * 95 + "\n")

    def test_segment_with_multiline_string_wraps_around(self):
        # A segment holding a multi-line string used to
        # render flat with no wrap at all, leaving a long
        # prefix before the string over the limit.  The
        # code around the string wraps at natural cuts;
        # the string content is byte-for-byte untouched,
        # and its interior content lines do not count
        # against the limit.
        cases = [
            "x = " + "a" * 90 + ' + """line1\nline2"""\n',
            "x = " + "a" * 90 + ' + """start\n'
            + "c" * 120 + '\nend"""\n',
            'x = """s\nt""" + ' + "b" * 90 + "\n",
            "x = [\n    " + "a" * 85 + ' + """s\nt""",\n'
            "    d]\n",
            "x = " + "a" * 90 + ' + f"""s {a}\nt"""\n',
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                code_lines = [
                    line for line in out.splitlines()
                    if line != "c" * 120]
                self.assertLessEqual(
                    max(len(line) for line in code_lines),
                    100, out)
        self.assertEqual(
            fmt(cases[0]),
            "x = " + "a" * 90 + ' \\\n    + """line1\n'
            'line2"""\n')
        # Content over the limit alone stays flat: wrapping
        # around it cannot help and must not restyle it.
        content_only = 'x = """start\n' + "c" * 120 \
            + '\nend"""\n'
        validate(content_only)
        self.assertEqual(fmt(content_only), content_only)
        # The content lines survive byte-for-byte.
        out = fmt(cases[1])
        self.assertIn("\n" + "c" * 120 + "\n", out)

    def test_no_fit_chain_inside_brackets_not_quadratic(self):
        import time
        # The same no-fit sibling chain that the lower
        # bound prunes at top level, written as an author
        # segment inside brackets (wrap depth 1 >
        # item_depth 0): the bound did not apply there and
        # rescanning the tail at every level was quadratic.
        source = "x = [\n    " + " + ".join(
            ["f(" + "a" * 97 + ")"] * 2000) + "\n]\n"
        validate(source)
        start = time.monotonic()
        out = fmt(source)
        elapsed = time.monotonic() - start
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 105,
            out[:200])
        self.assertLess(
            elapsed, 10,
            f"no-fit segment chain took {elapsed:.1f}s")
        # The fitting sibling shape must not be pruned
        # into the exploded-element 101: the before-closer
        # chunk line fits, so the bound stays below it.
        fitting = "x = [\n    " + " + ".join(
            ["f(" + "a" * 93 + ")"] * 50) + "\n]\n"
        validate(fitting)
        out = self.assert_same_ir(fitting)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out[:200])

    def test_ternary_else_bracket_level_not_raised(self):
        # Greedy merging ``else [`` into the continuation
        # chunk seated its elements one level deeper than
        # the bracket depth (depth 2 for a top-level list),
        # pushing a fitting element past the limit.  The
        # element level is capped at item_depth + bracket
        # depth in both the chunk wrap and the segment
        # level tracking.
        cases = [
            "x = a if " + "c" * 85 + " else ["
            + "b" * 93 + ", d]\n",
            "x = " + "a" * 85 + " if " + "c" * 85
            + " else [" + "b" * 93 + ", d]\n",
            "x = a if " + "c" * 85 + " \\\n    else [\n"
            "        " + "b" * 93 + ",\n        d]\n",
            "def f() -> int:\n    return a if "
            + "c" * 80 + " else [" + "b" * 89 + ", d]\n",
            "x = a if " + "c" * 85 + " else f("
            + "b" * 93 + ", d)\n",
            "x = a if " + "c" * 85 + " else ("
            + "b" * 93 + ", d)\n",
        ]
        for size in range(80, 91):
            cases.append("x = a if " + "c" * size
                         + " else [" + "b" * 93 + ", d]\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        self.assertEqual(
            fmt(cases[0]),
            "x = a if " + "c" * 85 + " \\\n    else [\n"
            "    " + "b" * 93 + ",\n    d]\n")


class FormatterReviewBreaksTest(unittest.TestCase):
    """Permanent cases for the next adversarial formatter
    review: a style slash inside brackets breaking the line
    limit, deep mixed nesting, the quadratic diff, async
    def blank lines, and keyword/bracket spacing."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_slash_inside_brackets_dropped_at_limit(self):
        # The slash before an operator chunk inside brackets
        # is a style marker, not a continuation: at 99/100
        # chars it broke the limit although the line without
        # it fits.  It is dropped exactly then; where it
        # fits it stays (the segment shape pinned in
        # FormatterSegmentBreaksTest), because its reserve
        # in wrap decisions is what stops greedy merging
        # from swallowing a closer into a full line and
        # seating the next packed chunk too deep to fit
        # (the fitting sibling chain in that same class).
        for size in range(90, 97):
            for source in (
                    "x = [" + "a" * size + "\n    + "
                    + "b" * 95 + "]\n",
                    "x = f(" + "a" * size + " + "
                    + "b" * 95 + ")\n"):
                with self.subTest(source=source[:40]):
                    validate(source)
                    out = self.assert_same_ir(source)
                    self.assertLessEqual(
                        max(len(line) for line in
                            out.splitlines()), 100, out)
        self.assertEqual(
            fmt("x = [" + "a" * 95 + "\n    + "
                + "b" * 95 + "]\n"),
            "x = [\n    " + "a" * 95 + "\n    +\n    "
            + "b" * 95 + "]\n")
        self.assertEqual(
            fmt("x = f(" + "a" * 95 + " + " + "b" * 95
                + ")\n"),
            "x = f(\n    " + "a" * 95 + "\n    +\n    "
            + "b" * 95 + "\n)\n")
        # One char shorter and the slash fits exactly: kept.
        self.assertEqual(
            fmt("x = [" + "a" * 94 + "\n    + "
                + "b" * 95 + "]\n"),
            "x = [\n    " + "a" * 94 + " \\\n    +\n    "
            + "b" * 95 + "]\n")
        # At bracket depth 0 the slash is the continuation
        # itself and is never dropped.
        self.assertEqual(
            fmt("x = a \\\n    + " + "b" * 95 + "\n"),
            "x = a \\\n    + \\\n    " + "b" * 95 + "\n")

    def test_deep_mixed_nesting_opener_packing(self):
        # f({k: [f({k: [...])}) deep: exploding one bracket
        # per level indents past the limit, and the packed
        # opener lines the wrap produced at that deep indent
        # were not a fixed point -- the segment level only
        # ratchets up, so successive passes drifted
        # 100 -> 114 -> 133.  Chunk depths now follow the
        # segment level model exactly, so packed openers
        # stay packed, fit, and are a fixed point.
        cases = []
        for depth in (17, 20, 30, 40):
            cases.append("x = " + "f({k: [" * depth + "a"
                         + "]})" * depth + "\n")
        cases.append("x = " + "[{k: " * 40 + "a"
                     + "}]" * 40 + "\n")
        cases.append("x = " + "{k: [" * 40 + "a"
                     + "]}" * 40 + "\n")
        # An author-packed shallow shape stays packed.
        cases.append("x = " + "f({k: [" * 12 + "\n    "
                     + "f({k: [" * 8 + "a" + "]})" * 20
                     + "\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out[:400])
        out = fmt(cases[1])
        self.assertTrue(any("f({k: [f({k:" in line
                            for line in out.splitlines()),
                        out)

    def test_diff_linear_on_repeated_lines(self):
        import time
        # SequenceMatcher(autojunk=False) took ~14s here;
        # the bounded-resync diff is linear and keeps the
        # exact hunk, header and ending markers.
        before = "# c\n" * 8000 + "x=1\n"
        after = "# c\n" * 8000 + "x = 1\n"
        start = time.monotonic()
        diff = formatter.diff_source(before, after, "a.onx")
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 10,
                        f"repeated-line diff took "
                        f"{elapsed:.1f}s")
        self.assertEqual(
            diff,
            "--- a.onx\n+++ a.onx (formatted)\n"
            "@@ -7998,4 +7998,4 @@\n"
            " # c\n # c\n # c\n-x=1\n+x = 1\n")
        self.assertEqual(
            formatter.diff_source("x = 1\n", "x = 1\n",
                                  "a.onx"), "")
        self.assertIn(
            "\\ line ends with CRLF",
            formatter.diff_source("x=1\r\n", "x = 1\n",
                                  "./a.onx"))
        self.assertIn(
            "-x = 1\n\\ No newline at end of file\n+x = 1\n",
            formatter.diff_source("x = 1", "x = 1\n", "a.onx"))
        # Scattered changes stay separate hunks; a wrapped
        # line is one hunk anchored by the following lines.
        before = "".join(f"line{i}\n" for i in range(20))
        after = "".join(
            f"changed{i}\n" if i in (2, 17) else f"line{i}\n"
            for i in range(20))
        diff = formatter.diff_source(before, after, "a.onx")
        self.assertEqual(diff.count("@@ -"), 2, diff)
        wrapped = formatter.diff_source(
            "x = " + "a + " * 50 + "b\nnext = 1\n"
            "more = 2\nlast = 3\n",
            "x = a +\n" + "    + a\n" * 50
            + "    + b\nnext = 1\nmore = 2\nlast = 3\n",
            "a.onx")
        self.assertEqual(wrapped.count("@@ -"), 1, wrapped)
        self.assertIn(" next = 1\n", wrapped)

    def test_async_def_blank_lines(self):
        # async def is a def block for the blank-line
        # policy: exactly one blank before it (or its
        # attached comment/decorator) and after it ends.
        cases = [
            ("x = 1\nasync def f() -> int:\n"
             "    return 1\ny = 2\n",
             "x = 1\n\nasync def f() -> int:\n"
             "    return 1\n\ny = 2\n"),
            ("x = 1\n# about f\nasync def f() -> int:\n"
             "    return 1\n# about y\ny = 2\n",
             "x = 1\n\n# about f\nasync def f() -> int:\n"
             "    return 1\n\n# about y\ny = 2\n"),
            ("x = 1\n@dec\nasync def f() -> int:\n"
             "    return 1\ny = 2\n",
             "x = 1\n\n@dec\nasync def f() -> int:\n"
             "    return 1\n\ny = 2\n"),
            ("async def f() -> int:\n    return 1\n"
             "async def g() -> int:\n    return 2\n",
             "async def f() -> int:\n    return 1\n\n"
             "async def g() -> int:\n    return 2\n"),
            # Nested async def: no forced blank, like def.
            ("def outer() -> int:\n"
             "    async def inner() -> int:\n"
             "        return 1\n    return 2\n",
             "def outer() -> int:\n"
             "    async def inner() -> int:\n"
             "        return 1\n    return 2\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assertEqual(self.assert_same_ir(source),
                                 expected)

    def test_keyword_bracket_spacing(self):
        # A bracket after except/with/raise/del is not a
        # call/subscript on the keyword: one space before
        # it.  Ordinary calls/subscripts stay glued.
        cases = [
            ("try:\n    pass\n"
             "except(ValueError, TypeError):\n    pass\n",
             "try:\n    pass\n"
             "except (ValueError, TypeError):\n    pass\n"),
            ("with(open(p)) as f:\n    pass\n",
             "with (open(p)) as f:\n    pass\n"),
            ("async def f() -> int:\n"
             "    async with(open(p)) as g:\n"
             "        pass\n    return 1\n",
             "async def f() -> int:\n"
             "    async with (open(p)) as g:\n"
             "        pass\n    return 1\n"),
            ("with{k: v} as x:\n    pass\n",
             "with {k: v} as x:\n    pass\n"),
            ("def f() -> int:\n"
             "    raise(ValueError())\n",
             "def f() -> int:\n"
             "    raise (ValueError())\n"),
            ("def f() -> int:\n    del(x)\n    del[y]\n"
             "    return 1\n",
             "def f() -> int:\n    del (x)\n    del [y]\n"
             "    return 1\n"),
            ("x = f(1) + xs[0]\n", "x = f(1) + xs[0]\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assertEqual(self.assert_same_ir(source),
                                 expected)


class Review52SixthBreaksTest(unittest.TestCase):
    """Permanent cases for the sixth adversarial 5.2 review:
    break before augmented assignment, a segment starting
    with a colon, a trailing comment after a multi-line
    string, and ``match {`` spacing."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_break_before_augassign(self):
        # Only a break after ``+=`` existed, so a 97-char
        # target stayed at 102 (target + operator + slash)
        # although breaking before the operator fits; ``**=``
        # had no break at all (it was missing from the
        # operator table) and stayed at 112.  Every augmented
        # assignment breaks on either side now, greedy
        # merging preferring the after shape whenever target
        # + operator fits with its slash, as for ``=``.
        ops = ["+=", "-=", "*=", "/=", "//=", "%=", "@=",
               "&=", "|=", "^=", "<<=", ">>=", "**="]
        cases = []
        for op in ops:
            cases.append("a" * 97 + f" {op} " + "b" * 10
                         + "\n")
            for size in range(88, 99):
                cases.append("a" * size + f" {op} "
                             + "b" * 10 + "\n")
        cases += [
            # Near-limit value: the after shape is kept.
            "x += " + "b" * 96 + "\n",
            "x **= " + "b" * 95 + "\n",
            # Both sides near the limit: three lines fit.
            "a" * 97 + " += " + "b" * 95 + "\n",
            # Indented, inline-suite, attribute/subscript
            # targets, a trailing comment, an author segment
            # starting with the operator.
            "def f() -> int:\n    " + "a" * 93 + " += "
            + "b" * 10 + "\n    return 1\n",
            "if x: " + "a" * 90 + " += " + "b" * 10 + "\n",
            "a" * 48 + "." + "b" * 48 + " += " + "c" * 10
            + "\n",
            "a" * 90 + "[bb] += " + "c" * 10 + "\n",
            "a" * 97 + " += " + "b" * 10 + "  # note\n",
            "a \\\n    += " + "b" * 95 + "\n",
        ]
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        # The exact before-break shape, ``**=`` included.
        for op in ("+=", "**=", "//="):
            self.assertEqual(
                fmt("a" * 97 + f" {op} " + "b" * 10 + "\n"),
                "a" * 97 + " \\\n    " + op + " " + "b" * 10
                + "\n")
        # Fitting shapes are not restyled.
        self.assertEqual(
            fmt("a" * 90 + " += " + "b" * 20 + "\n"),
            "a" * 90 + " += \\\n    " + "b" * 20 + "\n")
        self.assertEqual(fmt("x+=1\ny**=2\n"),
                         "x += 1\ny **= 2\n")

    def test_segment_starting_with_colon_wraps_after_it(self):
        # A segment starting with a colon (``: <96>`` inside
        # brackets) had no cut after the colon -- the scan
        # returned at the range start -- so it stayed at 101
        # although the operand alone fits the continuation
        # line.  The one-line slice keeps its ``xs[:`` shape:
        # a canonical chunk starting at the colon is not an
        # author segment start.
        cases = [
            "x = xs[\n    : " + "b" * 96 + "\n]\n",
            "x = xs[a\n    : " + "b" * 96 + "\n]\n",
            "x = {a\n    : " + "b" * 96 + "\n}\n",
            "def f(a\n    : " + "b" * 96
            + ") -> int:\n    return 1\n",
            "x = f(xs[\n    : " + "b" * 96 + "\n])\n",
            "def f() -> int:\n    x = xs[\n        : "
            + "b" * 92 + "\n    ]\n    return 1\n",
            "x = xs[\n    :: " + "b" * 96 + "\n]\n",
            "x = xs[\n    : -" + "b" * 95 + "\n]\n",
            "x = xs[\n    : " + "b" * 50 + " : " + "c" * 50
            + "\n]\n",
        ]
        for size in range(90, 97):
            cases.append("x = xs[\n    : " + "b" * size
                         + "\n]\n")
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)
        self.assertEqual(
            fmt(cases[0]),
            "x = xs[\n    :\n    " + "b" * 96 + "\n]\n")
        self.assertEqual(
            fmt("x = xs[:" + "b" * 96 + "]\n"),
            "x = xs[:\n    " + "b" * 96 + "\n]\n")
        # A fitting colon segment is not restyled.
        self.assertEqual(
            fmt("x = xs[\n    : " + "b" * 94 + "\n]\n"),
            "x = xs[\n    :" + "b" * 94 + "\n]\n")

    def test_trailing_comment_after_multiline_string(self):
        # The comment attached by the last token's *start*
        # line, so after a triple-quoted string it dropped
        # to its own line below the string (with a blank
        # line before it inside a function).  It stays on
        # the string's last line, inside brackets too: the
        # comma/comment on that line belong to the string's
        # segment, not a segment of their own.
        cases = [
            ('x = """a\nb"""  # note\ny = 1\n',
             'x = """a\nb"""  # note\ny = 1\n'),
            ('x = f"""a {y}\nb"""  # note\ny = 1\n',
             'x = f"""a {y}\nb"""  # note\ny = 1\n'),
            ('def f() -> str:\n    return """a\n'
             'b"""  # note\n',
             'def f() -> str:\n    return """a\n'
             'b"""  # note\n'),
            ('x = [\n    """a\nb""",  # note\n    c]\n',
             'x = [\n    """a\nb""",  # note\n    c]\n'),
            ('x = ["""a\nb"""  # note\n    , c]\n',
             'x = ["""a\nb"""  # note\n    , c]\n'),
            ("x = " + "a" * 90 + ' + """s\nt"""  # note\n',
             "x = " + "a" * 90 + ' \\\n    + """s\n'
             't"""  # note\n'),
            ('match """a\nb""":  # note\n    case _:\n'
             '        pass\n',
             'match """a\nb""":  # note\n    case _:\n'
             '        pass\n'),
            ('ui App:\n    window title="t"\n'
             '    state s = """a\nb"""  # note\n'
             '    column:\n        text "hi"\n',
             'ui App:\n    window title="t"\n'
             '    state s = """a\nb"""  # note\n'
             '    column:\n        text "hi"\n'),
        ]
        for source, expected in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assertEqual(self.assert_same_ir(source),
                                 expected)
                self.assertEqual(
                    formatter._signature(source),
                    formatter._signature(expected))
        # An over-long last line keeps its comment there
        # (the declared trailing-comment exception) instead
        # of moving the comment to fit.
        long_last = ('x = """a\n' + "c" * 90
                     + '"""  # ' + "n" * 20 + "\n")
        validate(long_last)
        out = self.assert_same_ir(long_last)
        self.assertTrue(out.splitlines()[-1].endswith(
            '"""  # ' + "n" * 20), out)

    def test_match_brace_spacing(self):
        # ``match{`` glued the dict/set subject to the
        # keyword, unlike ``match [``/``match (``.
        cases = [
            ("match{x: 1}:\n    case _:\n        pass\n",
             "match {x: 1}:\n    case _:\n        pass\n"),
            ("match{a}:\n    case _:\n        pass\n",
             "match {a}:\n    case _:\n        pass\n"),
            ("match{x: 1}:  # note\n    case _:\n"
             "        pass\n",
             "match {x: 1}:  # note\n    case _:\n"
             "        pass\n"),
            ("match[x]:\n    case _:\n        pass\n",
             "match [x]:\n    case _:\n        pass\n"),
            ("match(x):\n    case _:\n        pass\n",
             "match (x):\n    case _:\n        pass\n"),
            # A dict display glued to a call/subscript or
            # opener stays glued.
            ("x = f({a: 1}) + xs[0]\n",
             "x = f({a: 1}) + xs[0]\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                self.assertEqual(self.assert_same_ir(source),
                                 expected)
        # A long dict subject wraps after the spaced brace.
        source = ("match {a: " + "b" * 95 + "}:\n"
                  "    case _:\n        pass\n")
        validate(source)
        out = self.assert_same_ir(source)
        self.assertTrue(out.startswith("match {\n"), out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out)


class Review52SeventhBreaksTest(unittest.TestCase):
    """Permanent cases for the seventh adversarial 5.2
    review: a segment starting with a comma or semicolon,
    ``mut`` (and header words generally) with no break
    after it, and super-quadratic deep call nesting."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def assert_fits(self, cases):
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def test_segment_starting_with_comma_wraps_after_it(self):
        # Only a segment starting with a colon broke after
        # its punctuation; a segment starting with a comma
        # (``x = [a`` / ``, <95>]``) stayed at 101 although
        # the comma alone plus the operand on the next line
        # fits.  The whole family: every bracket group, a
        # top-level tuple/import/for/with segment (slash
        # after the comma chunk), nesting, an inner comment
        # and an Arabic name.
        b = "b" * 95
        cases = [
            "x = [a\n    , " + b + "]\n",
            "x = f(a\n    , " + b + ")\n",
            "x = {a: 1\n    , " + "b" * 94 + ": 2}\n",
            "x = {a\n    , " + b + "}\n",
            "x = (a\n    , " + b + ")\n",
            "x = a \\\n    , " + b + "\n",
            "x = xs[a\n    , " + b + "]\n",
            "def f(a: int\n    , " + "b" * 94
            + ": int) -> int:\n    return 1\n",
            "from m import a \\\n    , " + b + "\n",
            "import a \\\n    , " + b + "\n",
            "for a \\\n    , " + "b" * 94 + " in xs:\n"
            "    pass\n",
            "for x in [a\n    , " + b + "]:\n    pass\n",
            "with f(a\n    , " + b + ") as x:\n    pass\n",
            "with open(a) as x \\\n    , open("
            + "b" * 90 + ") as y:\n    pass\n",
            "try:\n    pass\nexcept (A\n    , "
            + "B" * 95 + "):\n    pass\n",
            "x = [[a\n    , " + b + "]]\n",
            "x = [[[[a\n    , " + b + "]]]]\n",
            "x = [a  # note\n    , " + b + "]\n",
            "x = [a\n    # note\n    , " + b + "]\n",
            "x = [a\n    , " + "ب" * 95 + "]\n",
        ]
        for size in range(90, 97):
            cases.append("x = [a\n    , " + "b" * size
                         + "]\n")
        self.assert_fits(cases)
        # The exact shape: the comma alone, then the operand.
        self.assertEqual(
            fmt("x = [a\n    , " + b + "\n]\n"),
            "x = [a\n    ,\n    " + b + "\n]\n")
        self.assertEqual(
            fmt(cases[0]).splitlines()[1], "    ,")
        # Outside brackets the comma chunk keeps the slash.
        self.assertEqual(
            fmt("x = a \\\n    , " + b + "\n"),
            "x = a \\\n    , \\\n    " + b + "\n")
        # A fitting comma segment is not restyled.
        self.assertEqual(
            fmt("x = [a\n    , " + "b" * 93 + "]\n"),
            "x = [a\n    , " + "b" * 93 + "]\n")

    def test_segment_starting_with_semicolon_wraps_after_it(
            self):
        # The inline-suite twin: ``if x: a() \`` / ``; <94>()``
        # stayed at 101 (the call parens exploded instead)
        # although breaking after the semicolon, slash
        # included, fits exactly.  Every inline-suite family
        # member, indented, repeated and Arabic included.
        b = "b" * 94
        cases = [
            "if x: a() \\\n    ; " + b + "()\n",
            "while x: a() \\\n    ; " + b + "()\n",
            "if x:\n    pass\nelse: a() \\\n    ; " + b
            + "()\n",
            "try: a() \\\n    ; " + b
            + "()\nexcept E:\n    pass\n",
            "with x: a() \\\n    ; " + b + "()\n",
            "def f() -> int: a() \\\n    ; return "
            + "b" * 88 + "\n",
            "def f() -> int:\n    if x: a() \\\n"
            "        ; " + "b" * 90 + "()\n"
            "    return 1\n",
            "if x: a() \\\n    ; c() \\\n    ; " + b
            + "()\n",
            "if x: a() \\\n    ; " + "ب" * 94 + "()\n",
        ]
        for size in range(88, 96):
            cases.append("if x: a() \\\n    ; "
                         + "b" * size + "()\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "if x: a() \\\n    ; \\\n    " + b + "()\n")
        # A fitting semicolon segment is not restyled.
        self.assertEqual(
            fmt("if x: a() \\\n    ; " + "b" * 92 + "()\n"),
            "if x: a() \\\n    ; " + "b" * 92 + "()\n")

    def test_break_after_mut_and_header_words(self):
        # ``mut`` was in no after-break set and no cut
        # branch, so ``def f(mut <92>: list[int])`` stayed
        # at 101 on the annotation colon cut although
        # breaking after ``mut`` fits.  It counts after a
        # parameter ``(``/``,`` and at a segment/element
        # start, like every header word at a range start
        # (``if``/``for``/``async``/``del`` included now).
        b = "b" * 92
        cases = [
            "def f(mut " + b + ": list[int]) -> int:\n"
            "    return 1\n",
            "def f(a: int, mut " + b + ": list[int])"
            " -> int:\n    return 1\n",
            "def f(\n    mut " + b + ": list[int])"
            " -> int:\n    return 1\n",
            "def f(a: int\n    , mut " + b + ": list[int])"
            " -> int:\n    return 1\n",
            "def f(mut " + "ب" * 92 + ": list[int])"
            " -> int:\n    return 1\n",
            "def outer() -> int:\n    def f(mut "
            + "b" * 88 + ": list[int]) -> int:\n"
            "        return 1\n    return 1\n",
            "def f(mut " + b + ": list[int]) -> int:"
            " return 1\n",
            "if " + "b" * 94 + " and c:\n    pass\n",
            "for " + "b" * 94 + " in xs:\n    pass\n",
            "async def " + "b" * 95 + "() -> int:\n"
            "    return 1\n",
            "del " + "b" * 94 + "[0]\n",
            "while " + "b" * 95 + ":\n    pass\n",
        ]
        for size in range(88, 96):
            cases.append(
                "def f(mut " + "b" * size
                + ": list[int]) -> int:\n    return 1\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "def f(\n    mut\n    " + b + ":\n"
            "    list[int]\n) -> int:\n    return 1\n")
        # A fitting mut parameter is not restyled.
        self.assertEqual(
            fmt("def f(mut xs: list[int]) -> int:\n"
                "    return 1\n"),
            "def f(mut xs: list[int]) -> int:\n"
            "    return 1\n")

    def test_deep_call_nesting_not_superquadratic(self):
        import time
        # f(f(...)) at depth 200 took ~4.9s for a 606-char
        # file (exponent ~2.7): exploding one group explored
        # the element at every deeper indent, a wrap state
        # per range x depth to depth 200, although every
        # explosion past indent 25 is over the limit by its
        # indent alone.  The capped fit search (see
        # formatter._wrap) prunes those candidates, shares
        # the cut scan of a range across depths, and the
        # exact uncapped search runs only when nothing
        # fits.  Best of three, so a loaded machine does
        # not flake the bound; the regression it guards
        # against is several seconds on every run.
        source = "x = " + "f(" * 210 + "a" + ")" * 210 \
            + "\n"
        validate(source)
        elapsed = None
        out = None
        for _ in range(3):
            start = time.monotonic()
            out = fmt(source)
            took = time.monotonic() - start
            elapsed = took if elapsed is None \
                else min(elapsed, took)
        self.assertEqual(fmt(out), out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()),
            100, out[:200])
        self.assertLess(
            elapsed, 1,
            f"depth-210 nesting took {elapsed:.2f}s")


class Review52EighthBreaksTest(unittest.TestCase):
    """Permanent cases for the eighth adversarial 5.2
    review: ``?.`` with no cut on either side, embedded
    ``as``/``from`` hidden by the line-starter condition,
    no cut before a colon, and deep non-fitting nesting
    exploring both the capped and uncapped searches."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def assert_fits(self, cases):
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def test_optional_chain_breaks_before_and_after(self):
        # ``x = a?.<94>`` stayed at 101: the attribute dot
        # carried cuts, the ``?.`` pair carried none, and
        # a segment starting with ``?.`` could not break
        # after it either.
        b = "b" * 94
        cases = [
            "x = a?." + b + "\n",
            "x = a?." + "b" * 95 + "\n",
            "x = a \\\n    ?." + "b" * 95 + "\n",
            "x = [a\n    ?." + "b" * 95 + "]\n",
            "x = make()?." + "b" * 90 + "()\n",
            "x = a?.b?." + "b" * 90 + "\n",
            "x = [a?." + "b" * 93 + "]\n",
            "x = a?." + "ب" * 94 + "\n",
            "return a?." + "b" * 93 + "\n",
        ]
        for size in range(90, 97):
            cases.append("x = a?." + "b" * size + "\n")
            cases.append(
                "x = a \\\n    ?." + "b" * size + "\n")
        self.assert_fits(cases)
        # Break before ``?.`` when that fits, after it
        # when only the operand alone fits, and after the
        # pair in a segment starting with it.
        self.assertEqual(
            fmt(cases[0]), "x = a \\\n    ?." + b + "\n")
        self.assertEqual(
            fmt(cases[1]),
            "x = a?. \\\n    " + "b" * 95 + "\n")
        self.assertEqual(
            fmt(cases[2]),
            "x = a \\\n    ?. \\\n    " + "b" * 95 + "\n")
        self.assertEqual(
            fmt(cases[3]),
            "x = [a\n    ?.\n    " + "b" * 95 + "]\n")
        # A fitting chain / segment is not restyled.
        self.assertEqual(
            fmt("x = a?." + "b" * 93 + "\n"),
            "x = a?." + "b" * 93 + "\n")
        self.assertEqual(
            fmt("x = a \\\n    ?." + b + "\n"),
            "x = a \\\n    ?." + b + "\n")

    def test_embedded_as_from_breaks(self):
        # The ``as``/``from`` cut was keyed to the line
        # starter, so ``async with a as <name>:`` and a
        # suite before ``raise e from <name>`` had no cut
        # on either side although the linking word is the
        # same.  The cut now follows the operand before
        # the word, wherever it sits.
        cases = [
            "async with a as " + "b" * 84 + ":\n    pass\n",
            "async with a as " + "b" * 93 + ":\n    pass\n",
            "async with open(p) as " + "b" * 90
            + ":\n    pass\n",
            "if x: raise e from " + "b" * 82 + "\n",
            "if x: raise e from " + "b" * 93 + "\n",
            "while x: raise e from " + "b" * 93 + "\n",
            "if x:\n    pass\nelse: raise e from "
            + "b" * 91 + "\n",
            "if x: import m as " + "b" * 88 + "\n",
            "try: import m as " + "b" * 88
            + "\nexcept E:\n    pass\n",
            "from m import (a as " + "b" * 95 + ")\n",
            "def f():\n    if x: yield from "
            + "b" * 85 + "\n",
            "import m as " + "b" * 96 + "\n",
            "try:\n    pass\nexcept E as " + "b" * 93
            + ":\n    pass\n",
            "with open(p) as " + "b" * 95 + ":\n    pass\n",
            "raise x from " + "b" * 95 + "\n",
        ]
        for size in range(84, 94):
            cases.append(
                "async with a as " + "b" * size
                + ":\n    pass\n")
            cases.append(
                "if x: raise e from " + "b" * size + "\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "async with a \\\n    as " + "b" * 84 + ":\n"
            "    pass\n")
        self.assertEqual(
            fmt(cases[1]),
            "async with a as \\\n    " + "b" * 93 + ":\n"
            "    pass\n")
        self.assertEqual(
            fmt(cases[4]),
            "if x: raise e from \\\n    " + "b" * 93
            + "\n")
        # A fitting embedded ``as`` is not restyled.
        self.assertEqual(
            fmt("async with a as " + "b" * 83 + ":\n"
                "    pass\n"),
            "async with a as " + "b" * 83 + ":\n"
            "    pass\n")

    def test_break_before_colon_fallback(self):
        # No cut before a colon: ``while <94>: pass``
        # wrapped to a 101 continuation although breaking
        # before the colon fits exactly.  The same shape
        # is the only fit for a long lambda parameter, a
        # nested ``mut`` annotation at indent 8, a
        # ``with ... as <94>:`` and a ``while <94>:``
        # carrying a trailing comment.
        b = "b" * 94
        cases = [
            "while " + b + ": pass\n",
            "while " + b + ":  # note\n    pass\n",
            "while " + b + ": pass  # note\n",
            "f = lambda " + b + ": c\n",
            "with a as " + b + ": pass\n",
            "def a():\n    def b():\n"
            "        def f(mut " + "b" * 88
            + ": list[int]) -> int:\n"
            "            return 1\n        return 1\n"
            "    return 1\n",
            "if " + b + ": pass\n",
            "for x in " + b + ": pass\n",
            "x = {" + "b" * 96 + ": 1}\n",
            "x = xs[" + "b" * 96 + ":1]\n",
            "x = xs[" + "b" * 96 + ":]\n",
            "b" * 98 + ": int = 1\n",
            "def f() -> " + b + ": pass\n",
            "def f():\n    while " + "b" * 90 + ": pass\n",
            "while " + b + ": \\\n    pass\n",
        ]
        for size in range(88, 95):
            cases.append("while " + "b" * size + ": pass\n")
            cases.append(
                "f = lambda " + "b" * size + ": c\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "while \\\n    " + b + " \\\n    : pass\n")
        self.assertEqual(
            fmt(cases[1]),
            "while \\\n    " + b + " \\\n    :  # note\n"
            "    pass\n")
        self.assertEqual(
            fmt(cases[3]),
            "f = lambda \\\n    " + b + " \\\n    : c\n")
        self.assertEqual(
            fmt(cases[4]),
            "with a as \\\n    " + b + " \\\n    : pass\n")
        self.assertIn(
            "            : list[int]\n", fmt(cases[5]))
        # A line the after-colon cut already fits keeps
        # its shape: the before-colon cut is fallback only.
        self.assertEqual(
            fmt("while " + "b" * 89 + ": pass\n"),
            "while " + "b" * 89 + ": \\\n    pass\n")

    def test_deep_nonfitting_nesting_not_slow(self):
        import time
        # f(f(...<85>)) at depth 210 took 14-35s: the
        # lower bound (atom 85 at a shallow indent) did
        # not prove the line non-fitting, so the capped
        # fit search explored its whole space and the
        # uncapped search repeated it.  The opener-run
        # capacity bound (atom plus the shallowest indent
        # packing 420 chars of ``f(`` allows) is the exact
        # optimum 105, and the bound-seeking capped search
        # finds that shape with doomed candidates pruned.
        # Best of three, so a loaded machine does not
        # flake the bound; the regression it guards
        # against is tens of seconds on every run.
        source = "x = " + "f(" * 210 + "a" * 85 \
            + ")" * 210 + "\n"
        validate(source)
        elapsed = None
        out = None
        for _ in range(3):
            start = time.monotonic()
            out = fmt(source)
            took = time.monotonic() - start
            elapsed = took if elapsed is None \
                else min(elapsed, took)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()),
            105, out[:200])
        # The optimal shape itself, not just its maximum:
        # opener lines packed at rising levels, the atom
        # at level 5, closers packed back down.
        expected = "x = " + "f(" * 48 + "\n" + "".join(
            " " * indent + "f(" * count + "\n"
            for indent, count in (
                (4, 48), (8, 46), (12, 44), (16, 24)))
        expected += " " * 20 + "a" * 85 + "\n"
        expected += "".join(
            " " * indent + ")" * count + "\n"
            for indent, count in (
                (16, 84), (12, 88), (8, 38)))
        self.assertEqual(out, expected)
        self.assertLess(
            elapsed, 2,
            f"depth-210 non-fitting nesting took "
            f"{elapsed:.2f}s")


class Review52NinthBreaksTest(unittest.TestCase):
    """Permanent cases for the ninth adversarial 5.2
    review: no break before a comma or semicolon, no
    break before an empty pair's closer, mixed nesting
    defeating the opener-run bound, and that bound
    itself exceeding the optimum for a long-name run."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def assert_fits(self, cases):
        for source in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()),
                    100, out)

    def test_break_before_comma_fallback(self):
        # ``[b<96>, c]`` exploded to a 101 element line
        # and ``import m as b<94>, n`` to a 101
        # continuation: no cut before the comma, although
        # the element alone plus a comma chunk fits.
        b = "b" * 96
        cases = [
            "x = [" + b + ", c]\n",
            "import m as " + "b" * 94 + ", n\n",
            "x = f(" + b + ", c)\n",
            "x = (" + b + ", c)\n",
            "x = {" + "b" * 94 + ": 1, c: 2}\n",
            "x = [[" + "b" * 92 + ", c]]\n",
            "from m import a as " + "b" * 88 + ", c\n",
            "x = [" + "ب" * 96 + ", c]\n",
        ]
        for size in range(90, 97):
            cases.append("x = [" + "b" * size + ", c]\n")
            cases.append(
                "import m as " + "b" * (size - 2) + ", n\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "x = [\n    " + b + "\n    ,\n    c]\n")
        self.assertEqual(
            fmt(cases[1]),
            "import m as \\\n    " + "b" * 94
            + " \\\n    , n\n")
        # A line the after-comma cut already fits keeps
        # its shape: the before-comma cut is fallback only.
        self.assertEqual(
            fmt("x = [" + "b" * 95 + ", c]\n"),
            "x = [\n    " + "b" * 95 + ",\n    c\n]\n")

    def test_break_before_semicolon_fallback(self):
        # ``if x: y = a?.b<94>; z = 1`` wrapped to a 101
        # continuation carrying the semicolon and its
        # slash, although breaking before the semicolon
        # fits exactly.
        b = "b" * 94
        cases = [
            "if x: y = a?." + b + "; z = 1\n",
            "while x: y = a." + b + "; z = 1\n",
            "if x: y = " + "b" * 93 + "; z = 1\n",
            "if x: y = a?." + "ب" * 94 + "; z = 1\n",
        ]
        for size in range(88, 95):
            cases.append(
                "if x: y = a?." + "b" * size + "; z = 1\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]),
            "if x: y = a?. \\\n    " + b
            + " \\\n    ; z = 1\n")
        # A fitting inline suite is not restyled.
        self.assertEqual(
            fmt("if x: y = a?." + "b" * 80 + "; z = 1\n"),
            "if x: y = a?." + "b" * 80 + "; z = 1\n")

    def test_empty_pair_breaks_before_closer(self):
        # ``x = f()?.b<97>`` (and ``[]?.``, ``f().``)
        # stayed at 101: the group loop skips an empty
        # pair and greedy chunk merging swallows its
        # closer back into the head chunk, although the
        # closer starting the tail line at depth 0 fits.
        b = "b" * 97
        cases = [
            "x = f()?." + b + "\n",
            "x = []?." + b + "\n",
            "x = f()." + b + "\n",
            "x = {}?." + b + "\n",
            "x = ()?." + b + "\n",
            "x = f()[" + b + "]\n",
            "x = f()(" + b + ")\n",
            "x = [f()?." + "b" * 93 + "]\n",
        ]
        for size in range(90, 98):
            cases.append("x = f()?." + "b" * size + "\n")
            cases.append("x = f()." + "b" * size + "\n")
        self.assert_fits(cases)
        self.assertEqual(
            fmt(cases[0]), "x = f(\n)?." + b + "\n")
        self.assertEqual(
            fmt(cases[1]), "x = [\n]?." + b + "\n")
        self.assertEqual(
            fmt(cases[2]), "x = f(\n)." + b + "\n")
        # A chain the after-``?.`` break already fits
        # keeps its shape: the empty-pair explosion is
        # fallback only, never a restyle.
        self.assertEqual(
            fmt("x = f()?." + "b" * 96 + "\n"),
            "x = f()?. \\\n    " + "b" * 96 + "\n")

    def test_mixed_nesting_not_slow(self):
        import time
        # ``f([{k: [`` x52 around an 85-char atom took
        # 10.4s: the ``{k:`` breaks the opener run, so
        # the capacity bound collapsed to the atom bound
        # and both the capped fit search and the uncapped
        # search explored the whole space.  The greedy
        # chunk-packing estimate (105, the optimum)
        # chooses the bound-seeking cap instead.  Best of
        # three, so a loaded machine does not flake.
        source = "x = " + "f([{k: [" * 52 + "a" * 85 \
            + "] }])" * 52 + "\n"
        validate(source)
        elapsed = None
        out = None
        for _ in range(3):
            start = time.monotonic()
            out = fmt(source)
            took = time.monotonic() - start
            elapsed = took if elapsed is None \
                else min(elapsed, took)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()),
            105, out[:200])
        self.assertLess(
            elapsed, 2,
            f"mixed nesting took {elapsed:.2f}s")
        # The same shape deeper, where a naive
        # every-line-raises-the-level bound would exceed
        # the optimum: the estimate still lands on it.
        deeper = "x = " + "f([{k: [" * 80 + "a" * 85 \
            + "] }])" * 80 + "\n"
        # Past the parser's nesting limit, so no IR
        # check here; idempotence and the maximum only.
        out = fmt(deeper)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()),
            113, out[:200])

    def test_opener_run_bound_never_exceeds_optimum(self):
        # ``longname(`` x155 around an 85-char atom: the
        # run bound assumed every run line stays under
        # 100 and returned 280, above the 269 optimum --
        # not a lower bound at all, and able to prune the
        # optimal shape.  A run line past the limit holds
        # one whole unit (indent+9, reaching 189), so its
        # capacity is the unit, not 100 minus its indent.
        self.assertEqual(
            formatter._WrapContext._opener_run_bound(
                0, 155 * 9, 85, 9),
            225)
        self.assertEqual(
            formatter._WrapContext._opener_run_bound(
                0, 420, 85, 2),
            105)
        source = "x = " + "longname(" * 155 + "a" * 85 \
            + ")" * 155 + "\n"
        validate(source)
        out = self.assert_same_ir(source)
        self.assertEqual(
            max(len(line) for line in out.splitlines()),
            269, out[:200])


class Review52TenthBreaksTest(unittest.TestCase):
    """Permanent cases for the tenth adversarial 5.2
    review: a multi-line string disabling the chunk
    estimate and the lower bound in non-fitting mixed
    nesting, and the before-colon cut's greedy merge
    rejecting the optimal atom+colon chunk."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_multiline_string_mixed_nesting_not_slow(self):
        import time
        # ``f([{k: [`` x37 around a multi-line atom took
        # 14-23s where the plain 85-char atom took
        # 0.2-0.4s: _chunk_estimate returned None and
        # lower_bound returned 0 for any range holding a
        # multi-line token, so both searches explored
        # the whole space unpruned.  The estimate/bound
        # now model the atom by its first fragment on
        # its starting line and its last fragment on its
        # ending line, content excluded and untouched:
        # estimate 104 (the optimum), bound 92, and the
        # same max 104 as the fixed shape.  Best of
        # three, so a loaded machine does not flake.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        source = "x = " + "f([{k: [" * 37 + atom \
            + "] }])" * 37 + "\n"
        validate(source)
        item = formatter._build_items(source)[0]
        ctx = formatter._WrapContext(item.tokens, item.depth)
        self.assertEqual(
            formatter._chunk_estimate(
                ctx, 0, 0, len(item.tokens), 0),
            104)
        bound = ctx.lower_bound(0, 0, len(item.tokens))
        self.assertGreater(bound, 0)
        self.assertLessEqual(bound, 104)
        elapsed = None
        out = None
        for _ in range(3):
            start = time.monotonic()
            out = fmt(source)
            took = time.monotonic() - start
            elapsed = took if elapsed is None \
                else min(elapsed, took)
        self.assertEqual(fmt(out), out)
        self.assertIn(atom, out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()),
            104, out[:200])
        self.assertLess(
            elapsed, 2,
            f"multi-line mixed nesting took "
            f"{elapsed:.2f}s")
        # A long interior content line is content, not
        # code: it neither counts against the limit nor
        # is touched, and the code lines keep max 104.
        interior = '"""' + "a" * 85 + "\n" + "c" * 200 \
            + "\n" + '"""'
        source = "x = " + "f([{k: [" * 37 + interior \
            + "] }])" * 37 + "\n"
        validate(source)
        out = self.assert_same_ir(source)
        self.assertIn(interior, out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()
                if line != "c" * 200),
            104, out[:200])

    def test_suite_colon_atom_glued_when_optimal(self):
        # ``while <96>: pass`` wrapped to 102: greedy
        # chunk merging rejects the 101 ``<96>:`` chunk
        # (over the limit), so it split before the colon
        # and the atom carried the slash, although the
        # block shape keeping atom+colon together is a
        # fixed point at 101 -- and at ``<95>`` it fits
        # (100) where the split shape is 101.  The suite
        # split (body in the item) and the subset-of-cuts
        # chunk (colon ending the range) generate that
        # shape only when it strictly beats the best
        # non-fitting candidate, so fitting shapes keep
        # their form.  Except/as and inside a block
        # included.
        b = "b" * 96
        cases = [
            ("while " + b + ": pass\n", 101),
            ("while " + "b" * 95 + ": pass\n", 100),
            ("while " + "b" * 97 + ": pass\n", 102),
            ("try:\n    pass\nexcept " + b + ": pass\n",
             101),
            ("try:\n    pass\nexcept E as " + b
             + ": pass\n", 101),
            ("with a as " + b + ": pass\n", 101),
            ("async with a as " + b + ": pass\n", 101),
            ("def f():\n    while " + "b" * 92
             + ": pass\n", 101),
            ("def f():\n    try:\n        pass\n"
             "    except E as " + "b" * 92 + ": pass\n",
             101),
            ("while " + b + ":\n    pass\n", 101),
            ("try:\n    pass\nexcept E as " + b
             + ":\n    pass\n", 101),
            ("match " + b + ":\n    case 1: pass\n", 101),
            ("if x:\n    pass\nelif " + b + ":\n    pass\n",
             101),
            ("class " + b + ":\n    pass\n", 101),
            ("for x in " + b + ":\n    pass\n", 101),
            ("while " + b + ": pass; x = 1\n", 101),
            ("while " + b + ": y = a + " + "c" * 90
             + "\n", 101),
        ]
        for source, expected_max in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertEqual(
                    max(len(line)
                        for line in out.splitlines()),
                    expected_max, out)
        self.assertEqual(
            fmt(cases[0][0]),
            "while \\\n    " + b + ":\n    pass\n")
        self.assertEqual(
            fmt(cases[1][0]),
            "while \\\n    " + "b" * 95 + ":\n    pass\n")
        self.assertEqual(
            fmt(cases[4][0]),
            "try:\n    pass\nexcept E as \\\n    " + b
            + ":\n    pass\n")
        self.assertEqual(
            fmt(cases[7][0]),
            "def f():\n    while \\\n        "
            + "b" * 92 + ":\n        pass\n")
        # A line the before-colon cut already fits keeps
        # its shape, as does the after-colon shape: the
        # glued candidate is never a restyle.
        self.assertEqual(
            fmt("while " + "b" * 94 + ": pass\n"),
            "while \\\n    " + "b" * 94
            + " \\\n    : pass\n")
        self.assertEqual(
            fmt("while " + "b" * 89 + ": pass\n"),
            "while " + "b" * 89 + ": \\\n    pass\n")
        # A lambda/dict colon is not a suite colon: the
        # split shape stays where it is optimal/fitting.
        self.assertEqual(
            fmt("f = lambda " + b + ": c\n"),
            "f = lambda \\\n    " + b + " \\\n    : c\n")
        self.assertEqual(
            max(len(line) for line in fmt(
                "x = {" + b + ": 1}\n").splitlines()),
            100)


class Review52EleventhBreaksTest(unittest.TestCase):
    """Permanent cases for the eleventh adversarial 5.2
    review: stacked closers on a multi-line string's
    last-fragment line drifting sibling centres deeper
    on every pass, and a comment in a suite body killing
    the suite-colon split candidate."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    @staticmethod
    def centre(atom, depth=3):
        centre = atom
        for _ in range(depth):
            centre = "f([{k: [" + centre + "] }])"
        return centre

    def test_stacked_closers_do_not_drift_siblings(self):
        # Two multi-line atoms in nested sibling centres:
        # the first pass found the fitting shape (each
        # centre explodes ``f( [ {k: [f([{k: [f([{k: [``,
        # the atom at indent 12, closers stacked on its
        # last-fragment line), but that shape was not a
        # fixed point under the segment path -- the
        # stacked closers never became closer segments to
        # step the level back down, so the second centre
        # seated one level deeper and the result drifted
        # 100 -> 104 (three centres 108, four 112),
        # although the plain-atom counterpart was already
        # a fixed point at 100.  The segment path now
        # tracks each open bracket's contents level, so
        # stacked closers restore the outer group's level.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        centre = self.centre(atom)
        source = "x = " + centre + " + " + centre + "\n"
        validate(source)
        out = self.assert_same_ir(source)
        one = (
            "f(\n"
            "    [\n"
            "        {k: [f([{k: [f([{k: [\n"
            "            " + '"""' + "a" * 85 + "\n"
            '"""]}])]}])]}\n'
            "    ]\n")
        self.assertEqual(
            out, "x = " + one + ") + " + one + ")\n")
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 100)
        # Scaling: more centres, deeper centres, and the
        # plain-atom counterpart all stay at 100.
        for depth in (1, 2, 3, 4, 5):
            for count in (2, 3, 4):
                source = "x = " + " + ".join(
                    [self.centre(atom, depth)] * count) + "\n"
                with self.subTest(depth=depth, count=count):
                    validate(source)
                    out = self.assert_same_ir(source)
                    self.assertEqual(
                        max(len(line)
                            for line in out.splitlines()),
                        100, out)
        plain = self.centre("a" * 85)
        out = self.assert_same_ir(
            "x = " + plain + " + " + plain + "\n")
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 100)

    def test_stacked_closers_sibling_fuzz(self):
        # Deterministic mini-fuzz in the review's style:
        # sibling centres of varying depth/count joined
        # as an operator chain or a list, multi-line atom
        # (plain atom every fourth case).  Every case has
        # a fixed point at 100 and must land on it.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        case = 0
        for depth in (2, 3, 4):
            for count in (2, 3, 4):
                for joiner in (" + ", ", "):
                    case += 1
                    centre = self.centre(
                        "a" * 85 if case % 4 == 0 else atom,
                        depth)
                    parts = [centre] * count
                    if joiner == ", ":
                        source = "x = [" + ", ".join(parts) \
                            + "]\n"
                    else:
                        source = "x = " + " + ".join(parts) \
                            + "\n"
                    with self.subTest(
                            depth=depth, count=count,
                            joiner=joiner):
                        validate(source)
                        out = self.assert_same_ir(source)
                        self.assertLessEqual(
                            max(len(line)
                                for line in out.splitlines()),
                            100, out)
        # Centres nested inside other groups, and mixed
        # with a plain near-limit sibling.
        centre = self.centre(atom)
        for source in (
                "x = g(" + centre + ", " + centre + ")\n",
                "x = {k: " + centre + ", j: " + centre
                + "}\n",
                "x = " + self.centre(
                    centre + " + " + centre, 2) + "\n",
                "x = " + centre + " + " + "a" * 85 + "\n",
                "x = " + "a" * 85 + " + " + centre + "\n",
                # Stacked closers with a comma after them
                # on the last-fragment line: the next
                # element seats at the outer contents
                # level, not the atom's depth.
                "x = [{k: f([" + atom + "])}, " + centre
                + ", " + centre + "]\n",
                "x = g(f(" + atom + "), " + centre + ", "
                + centre + ")\n"):
            validate(source)
            out = self.assert_same_ir(source)
            self.assertLessEqual(
                max(len(line) for line in out.splitlines()),
                100, out)

    def test_suite_body_comment_keeps_colon_split(self):
        # ``while <95>: f(a,  # note`` / ``c)`` stayed at
        # 101 (split before the colon): the comment in
        # the body sent the item down the segment path,
        # which never generated the suite-colon split,
        # although the block shape fits at 100 with the
        # comment in place.  Own-line body comment, list
        # body, except/as, a multi-line atom plus comment
        # in the body, and ``<96>`` (101, not 102)
        # included; a head comment and a spanned body
        # without a comment split the same way.
        b = "b" * 95
        atom = '"""' + "a" * 85 + "\n" + '"""'
        cases = [
            ("while " + b + ": f(a,  # note\n    c)\n", 100),
            ("while " + b + ": f(a,\n    # note\n    c)\n",
             100),
            ("while " + b + ": x = [a,  # note\n    c]\n",
             100),
            ("try:\n    pass\nexcept E as " + b
             + ": f(a,  # note\n    c)\n", 100),
            ("while " + b + ": f(" + atom
             + ",  # note\n    c)\n", 100),
            ("while " + "b" * 96
             + ": f(a,  # note\n    c)\n", 101),
            ("while " + "b" * 97
             + ": f(a,  # note\n    c)\n", 102),
            ("while f(a,  # note\n    c) + " + b
             + ": pass\n", 100),
            ("while " + b + ": f(a,\n    c)\n", 100),
            ("while " + b + ": f(a,  # note\n    c); x = 1\n",
             100),
            ("def f():\n    while " + "b" * 91
             + ": f(a,  # note\n        c)\n", 100),
        ]
        for source, expected_max in cases:
            with self.subTest(source=source[:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertEqual(
                    max(len(line)
                        for line in out.splitlines()),
                    expected_max, out)
                if "# note" in source:
                    self.assertIn("# note", out)
        self.assertEqual(
            fmt(cases[0][0]),
            "while \\\n    " + b + ":\n"
            "    f(a,  # note\n        c)\n")
        self.assertEqual(
            fmt(cases[1][0]),
            "while \\\n    " + b + ":\n"
            "    f(a,\n        # note\n        c)\n")
        self.assertEqual(
            fmt(cases[3][0]),
            "try:\n    pass\nexcept E as \\\n    " + b
            + ":\n    f(a,  # note\n        c)\n")
        # A fitting inline suite with a body comment is
        # not restyled into the block shape.
        self.assertEqual(
            fmt("while " + "b" * 80
                + ": f(a,  # note\n    c)\n"),
            "while " + "b" * 80
            + ": f(a,  # note\n    c)\n")


class Review52TwelfthBreaksTest(unittest.TestCase):
    """Permanent cases for the twelfth adversarial 5.2
    review: a segment starting with closers that closes
    every bracket (or descends to an outer level) and
    then opens a new bracket after a link seated the new
    contents one level too deep, because the
    closer-starting exception in _level_after_segment
    (kept for stacked closer lines at depth 210) also
    covered the merged closing line ``    ]) + f(``."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    @staticmethod
    def block(atom):
        # One depth-2 centre, exploded, ending with the
        # stacked closers on the atom's last-fragment
        # line; the outer ``]`` and ``)`` are still open.
        return ("f(\n"
                "    [\n"
                "        {k: [f([{k: [\n"
                "            " + atom + "]}])]}\n")

    def test_merged_closing_line_smallest(self):
        # The review's smallest case: authored max 100
        # (atom line 12 + 88, tail 4 + 94), but the merged
        # closing line seated the tail at indent 8 and
        # its closer at 4, for max 102.  The split shape
        # (``    ]`` then ``) + f(``) was already a fixed
        # point at 100 with the same IR; the merged shape
        # is one too now.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        merged = ("x = " + self.block(atom)
                  + "    ]) + f(\n"
                  + "    " + "b" * 94 + "\n"
                  + ")\n")
        split = ("x = " + self.block(atom)
                 + "    ]\n"
                 + ") + f(\n"
                 + "    " + "b" * 94 + "\n"
                 + ")\n")
        for source in (merged, split):
            validate(source)
            self.assertEqual(
                max(len(line)
                    for line in source.splitlines()), 100)
            self.assertEqual(self.assert_same_ir(source),
                             source)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(merged, "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(split, "a.onx")))

    def test_merged_centres_do_not_drift(self):
        # Depth-3 centres chained by merged closing lines
        # drifted +4 per centre (2/3/4 centres at
        # 104/108/112, ten at 136); every count is a
        # fixed point at 100 now.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        body = ("    [\n"
                "        {k: [f([{k: [f([{k: [\n"
                "            " + atom + "]}])]}])]}\n")
        for count in (2, 3, 4, 10):
            source = ("x = f(\n" + body
                      + ("    ]) + f(\n" + body) * (count - 1)
                      + "    ]\n)\n")
            with self.subTest(count=count):
                validate(source)
                self.assertEqual(
                    max(len(line)
                        for line in source.splitlines()), 100)
                self.assertEqual(
                    self.assert_same_ir(source), source)

    def test_merged_closing_link_forms(self):
        # Every link between the descent and the new
        # opener drifted: binary operators, postfix
        # attribute/index and a parenthesized operand,
        # a top-level tuple comma, and augmented
        # assignment.  Word links (and/or/ternary), which
        # the scalar word cap already seated correctly,
        # stay fixed points too.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        tail = "    " + "b" * 94 + "\n)\n"
        sources = [
            "x = " + self.block(atom)
            + "    ]) " + link + " f(\n" + tail
            for link in ("+", "-", "*", "/", "==",
                         "and", "or")]
        sources += [
            "x = " + self.block(atom)
            + "    ]) if c else f(\n" + tail,
            "x = " + self.block(atom)
            + "    ]).attr + f(\n" + tail,
            "x = " + self.block(atom)
            + "    ])[0] + f(\n" + tail,
            "x = " + self.block(atom)
            + "    ]) + (a) + f(\n" + tail,
            "x = " + self.block(atom)
            + "    ]), f(\n" + tail,
            "x += " + self.block(atom)
            + "    ]) + f(\n" + tail,
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[-3]):
                validate(source)
                self.assertEqual(
                    max(len(line)
                        for line in source.splitlines()), 100)
                self.assertEqual(
                    self.assert_same_ir(source), source)

    def test_merged_closing_plain_mixed_comment(self):
        # A plain atom drifts the same way (its closers
        # get their own segment, then the merged line
        # still seated the tail a level deep), as do
        # mixed plain/multi-line centre chains and a
        # comment trailing the merged line or the stacked
        # closers before it.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        plain = ("f(\n"
                 "    [\n"
                 "        {k: [f([{k: [\n"
                 "            " + "a" * 85 + "\n"
                 "        ]}])]}\n")
        source = ("x = " + plain
                  + "    ]) + f(\n"
                  + "    " + "b" * 94 + "\n)\n")
        validate(source)
        self.assertEqual(self.assert_same_ir(source), source)
        self.assertEqual(
            max(len(line) for line in source.splitlines()),
            98)
        ml_body = ("    [\n"
                   "        {k: [f([{k: [\n"
                   "            " + atom + "]}])]}\n")
        plain_body = ("    [\n"
                      "        {k: [f([{k: [\n"
                      "            " + "a" * 85 + "\n"
                      "        ]}])]}\n")
        for first, second in ((ml_body, plain_body),
                              (plain_body, ml_body)):
            source = ("x = f(\n" + first
                      + "    ]) + f(\n" + second
                      + "    ]\n)\n")
            validate(source)
            self.assertEqual(
                self.assert_same_ir(source), source)
            self.assertEqual(
                max(len(line)
                    for line in source.splitlines()), 100)
        source = ("x = " + self.block(atom)
                  + "    ]) + f(  # note\n"
                  + "    " + "b" * 94 + "\n)\n")
        validate(source)
        self.assertEqual(self.assert_same_ir(source), source)
        source = ("x = " + self.block(atom).replace(
                      "]}])]}\n", "]}])]}  # note\n")
                  + "    ]) + f(\n"
                  + "    " + "b" * 94 + "\n)\n")
        validate(source)
        out = self.assert_same_ir(source)
        self.assertIn("# note", out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()), 100)

    def test_merged_closing_descends_to_outer_level(self):
        # Descending into a still-open outer bracket
        # restores that outer level too: packed and
        # exploded containers, operator and comma links
        # (a comma inside a packed container already
        # seated correctly and stays), and a merged line
        # inside a function body.
        atom = '"""' + "a" * 85 + "\n" + '"""'
        atom81 = '"""' + "a" * 81 + "\n" + '"""'

        def indented(text):
            return "\n".join(
                "    " + line if line else line
                for line in text.splitlines()) + "\n"

        sources = [
            "x = g(" + self.block(atom)
            + "    ]) + f(\n"
            + "    " + "b" * 94 + "\n))\n",
            "x = [" + self.block(atom)
            + "    ]) + f(\n"
            + "    " + "b" * 94 + "\n)]\n",
            "x = [" + self.block(atom)
            + "    ]), f(\n"
            + "        " + "b" * 90 + "\n    )]\n",
            "x = g(\n" + indented(self.block(atom81))
            + "        ]) + f(\n"
            + "        " + "b" * 90 + "\n    )\n)\n",
            "x = [\n" + indented(self.block(atom81))
            + "        ]) + f(\n"
            + "        " + "b" * 90 + "\n    )\n]\n",
            "x = [\n" + indented(self.block(atom81))
            + "        ]), f(\n"
            + "        " + "b" * 90 + "\n    )\n]\n",
            "def h():\n"
            "    x = f(\n"
            "        [\n"
            "            {k: [f([{k: [\n"
            "                " + atom81 + "]}])]}\n"
            "        ]) + f(\n"
            "        " + "b" * 90 + "\n"
            "    )\n",
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[0]):
                validate(source)
                self.assertEqual(
                    max(len(line)
                        for line in source.splitlines()), 100)
                self.assertEqual(
                    self.assert_same_ir(source), source)

    def test_stacked_closers_only_keep_scalar_level(self):
        # The exception's original cause stays: a
        # closer-only packed line at depth 210 steps the
        # level down one per closer line (indents
        # 16/12/8), it does not jump to the remaining
        # bracket's contents level.
        source = "x = " + "f(" * 210 + "a" * 85 \
            + ")" * 210 + "\n"
        validate(source)
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 105)
        self.assertEqual(
            [(len(line) - len(line.lstrip()),
              len(line.strip()))
             for line in out.splitlines()[-3:]],
            [(16, 84), (12, 88), (8, 38)])


class Review52ThirteenthBreaksTest(unittest.TestCase):
    """Permanent cases for the thirteenth adversarial
    5.2 review: a separator recorded by stack depth
    alone stayed pending after its element completed
    and an operator continued it, and a lambda's
    parameter comma cancelled the lambda so its colon
    became a separator.  Both seated the merged
    closing line's new contents one level too deep
    (98 -> 102, compounding per centre).  The direct
    link before the opener governs now, tracked per
    depth across segment boundaries so a wrap that
    splits the link onto a continuation segment keeps
    the merged seating."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    @staticmethod
    def block(atom_len=85):
        # One centre, exploded, ending with the stacked
        # closers; the outer ``]`` and ``)`` are still
        # open for the merged closing line.
        return ("f(\n"
                "    [\n"
                "        {k: [f([{k: [\n"
                "            " + "a" * atom_len + "\n"
                "        ]}])]}\n")

    @staticmethod
    def body():
        return ("    [\n"
                "        {k: [f([{k: [\n"
                "            " + "a" * 85 + "\n"
                "        ]}])]}\n")

    def merged(self, line, tail_indent=4, tail_len=94,
               close="))\n", prefix="x = g("):
        return (prefix + self.block()
                + "    " + line + "\n"
                + " " * tail_indent + "b" * tail_len + "\n"
                + close)

    def assert_fixed(self, source, expected_max):
        validate(source)
        self.assertEqual(
            max(len(line) for line in source.splitlines()),
            expected_max, source)
        self.assertEqual(self.assert_same_ir(source), source)

    def test_stale_separator_smallest(self):
        # Authored max 98 and the split shape a fixed
        # point at 98, but the merged line seated the
        # tail at indent 8 for max 102: the comma's
        # element ``f(a)`` completed and ``+`` continued
        # it, yet the stale comma still classified
        # ``h(`` as a new element.
        merged = self.merged("]), f(a) + h(")
        split = ("x = g(" + self.block()
                 + "    ]\n"
                 + "), f(a) + h(\n"
                 + "    " + "b" * 94 + "\n))\n")
        for source in (merged, split):
            self.assert_fixed(source, 98)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(merged, "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(split, "a.onx")))

    def test_stale_separator_link_forms(self):
        # Every link after the completed separator
        # element: binary/comparison operators, word
        # links, ternary, walrus/kwarg values completed
        # before the operator, postfix chains, multiple
        # openers and reopening after a closed bracket.
        lines = [
            "]), a " + op + " h("
            for op in ("+", "-", "*", "/", "//", "%",
                       "**", "@", "<<", ">>", "&", "|",
                       "^", "==", "!=", "<", "<=", ">",
                       ">=", "and", "or", "in", "is",
                       "is not", "not in")]
        lines += [
            "]), a if c else h(",
            "]), a if c else [h(",
            "]), x := f(a) + h(",
            "]), k=f(a) + h(",
            "]), f(a).attr + h(",
            "]), a[0] + h(",
            "]), f(a).h(",
            "]), f(a)[h(",
            "]), f(a)(",
            "]), f(a) + [h(",
            "]), f(a) + {k: h(",
            "]), [a] + h(",
            "]), f(a) + h([",
            "]), f(a) + h(  # note",
        ]
        for line in lines:
            close = "))\n"
            if "[h(" in line:
                close = ")])\n"
            elif line.endswith("h(["):
                close = "]))\n"
            elif line.endswith("{k: h("):
                close = ")})\n"
            source = self.merged(line, close=close)
            with self.subTest(line=line):
                self.assert_fixed(source, 98)
                if "# note" in line:
                    self.assertIn("# note", fmt(source))


    def test_stale_separator_contexts(self):
        # The separator sits in every bracket context:
        # call, dict (comma and key colon), set, tuple,
        # subscript, slice colon, annotation, def
        # default, decorator, comprehension, suites.
        tail = "    " + "b" * 94 + "\n"
        block = self.block()
        sources = [
            "x = g(" + block + "    ]), f(a) + h(\n"
            + tail + "))\n",
            "x = {k: " + block + "    ]), j: f(a) + h(\n"
            + tail + ")}\n",
            "x = {" + block + "    ]): f(a) + h(\n"
            + tail + ")}\n",
            "x = {" + block + "    ]), f(a) + h(\n"
            + tail + ")}\n",
            "x = (" + block + "    ]), f(a) + h(\n"
            + tail + "))\n",
            "x = " + block + "    ]), f(a) + h(\n"
            + tail + ")\n",
            "x = a[" + block + "    ]), f(a) + h(\n"
            + tail + ")]\n",
            "x = a[" + block + "    ]):f(a) + h(\n"
            + tail + ")]\n",
            "def fn(x: " + block
            + "    ]), y: f(a) + h(\n" + tail + ")): pass\n",
            "def fn(x=" + block
            + "    ]), y=f(a) + h(\n" + tail + ")): pass\n",
            "@dec(" + block + "    ]), f(a) + h(\n"
            + tail + "))\ndef fn(): pass\n",
            "x = [" + block
            + "    ]) for i in f(a) + h(\n" + tail + ")]\n",
            "x = [g(" + block + "    ]), f(a) + h(\n"
            + tail + ")) for i in c]\n",
            "while g(" + block + "    ]), f(a) + h(\n"
            + tail + ")): pass\n",
            "while " + block + "    ]): x = f(a) + h(\n"
            + tail + ")\n",
            "while c: x = g(" + block
            + "    ])); y = f(a) + h(\n" + tail + ")\n",
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[0]):
                self.assert_fixed(source, 98)
        # Inside a suite body, yield and return the
        # same merged line drifted 100 -> 104.
        block81 = self.block(81).splitlines(True)
        for prefix in ("    x = g(", "    yield g(",
                       "    return g("):
            source = ("def fn():\n" + prefix + block81[0]
                      + "".join("    " + line
                                for line in block81[1:])
                      + "        ]), f(a) + h(\n"
                      + "        " + "b" * 92 + "\n    ))\n")
            with self.subTest(prefix=prefix):
                self.assert_fixed(source, 100)

    def test_lambda_parameter_commas(self):
        # A parameter comma cancelled the lambda, so
        # its colon became a separator and the body
        # opener seated one level deep (98 -> 102),
        # while ``lambda x:`` was already fixed.
        lines = [
            "]) if c else lambda x: h(",
            "]) if c else lambda x, y: h(",
            "]) if c else lambda *, y: h(",
            "]) if c else lambda *args, y: h(",
            "]) if c else lambda **kw: h(",
            "]) if c else lambda x=f(a, b), y={k: v}: h(",
            "]) if c else lambda x=(a, b), y=[c, d]: h(",
            "]) if c else lambda x=a[lo], y: h(",
            "]) if c else lambda x=a if c else b, y: h(",
            "]) if c else lambda y=lambda z, w: a, "
            "q=1: h(",
            "]) if c else lambda x, y: lambda z, w: h(",
            "]) if c else lambda x: lambda y, z: h(",
            "]), f(a) + (lambda x, y: h(",
            "]), lambda x, y: f(a) + h(",
        ]
        for line in lines:
            close = ")))\n" if "(lambda" in line else "))\n"
            with self.subTest(line=line):
                self.assert_fixed(
                    self.merged(line, close=close), 98)
        # Lambda in dict-value, slice, walrus, while
        # and kwarg contexts.
        tail = "    " + "b" * 94 + "\n"
        block = self.block()
        sources = [
            "x = {k: " + block
            + "    ]) if c else lambda x, y: h(\n"
            + tail + ")}\n",
            # Slice context: the lambda colon still
            # takes its space (fourteenth review); the
            # slice colon this subscript implies is the
            # one after the lambda body, not this one.
            "x = a[" + block
            + "    ]) if c else lambda x, y: h(\n"
            + tail + ")]\n",
            "x = (y := " + block
            + "    ]) if c else lambda x, y: h(\n"
            + tail + "))\n",
            "while " + block
            + "    ]) if c else lambda x, y: h(\n"
            + tail + "): pass\n",
            "x = g(k=" + block
            + "    ]) if c else lambda x, y: h(\n"
            + tail + "))\n",
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[0]):
                self.assert_fixed(source, 98)


    def test_centres_accumulate_and_equal(self):
        # Chained centres compounded the drift per
        # centre; every count is a fixed point at 98
        # now, for both the operator and lambda links.
        tail = "    " + "b" * 94 + "\n"
        for count in (2, 3, 4, 10):
            source = ("x = g(f(\n" + self.body()
                      + ("    ]), f(a) + f(\n"
                         + self.body()) * (count - 1)
                      + "    ]), f(a) + h(\n"
                      + tail + "))\n")
            with self.subTest(count=count, link="operator"):
                self.assert_fixed(source, 98)
            source = ("x = g(f(\n" + self.body()
                      + ("    ]) if c else lambda x, y: f(\n"
                         + self.body()) * (count - 1)
                      + "    ]) if c else lambda x, y: h(\n"
                      + tail + "))\n")
            with self.subTest(count=count, link="lambda"):
                self.assert_fixed(source, 98)
        # Equal max is not reshaped: authored 100 with
        # the tail at indent 4 came back 100 with the
        # tail at indent 8.
        source = ("x = g(" + self.block(88)
                  + "    ]), f(a) + h(\n"
                  + "    " + "b" * 92 + "\n))\n")
        self.assert_fixed(source, 100)

    def test_long_merged_line_wrap(self):
        # A merged line too long to keep wraps by
        # splitting the link onto a continuation
        # segment; that segment kept the merged seating
        # only if the expression state survives the
        # boundary (102 before, the separated shape's
        # 100 or better now).
        tail = "    " + "b" * 94 + "\n"
        split = ("x = g(" + self.block() + "    ]\n"
                 + "), f(a) + " + "c" * 85 + " + h(\n"
                 + tail + "))\n")
        self.assert_fixed(split, 100)
        sources = [
            self.merged("]), f(a) + " + "c" * 85 + " + h("),
            self.merged("]), " + "c" * 89 + " + h("),
            self.merged("]), a" + " + a" * 30 + " + h("),
            self.merged(
                "]) if c else lambda "
                + ", ".join("x%d" % i for i in range(30))
                + ": h("),
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[-3][:40]):
                validate(source)
                out = self.assert_same_ir(source)
                self.assertLessEqual(
                    max(len(line)
                        for line in out.splitlines()),
                    100, out)
                tail_line = next(
                    line for line in out.splitlines()
                    if "bbb" in line)
                self.assertEqual(
                    len(tail_line) - len(tail_line.lstrip()),
                    4, out)

    def test_healthy_controls(self):
        # A direct separator element seats its contents
        # one level inside the bracket still open, and
        # prefix/target/keyword/head links are part of
        # that element: tail at indent 8, fixed at 100.
        for line in (" ]), h(", "]), -h(",
                     "]), lambda x, y: h(",
                     "]), x := h(", "]), k=h(",
                     "]), a.h(", "]), a[h(",
                     "]), *h(", "]), await h(",
                     "]), not h("):
            close = "    )])\n" if "[h(" in line \
                else "    ))\n"
            source = self.merged(
                line.strip(), tail_indent=8, tail_len=92,
                close=close)
            with self.subTest(line=line):
                self.assert_fixed(source, 100)
        # Partial close then open, operator and comma.
        for line in (" ] + h(", " ], h("):
            source = self.merged(
                line.strip(), tail_indent=8, tail_len=92,
                close="    )))\n")
            with self.subTest(line=line):
                self.assert_fixed(source, 100)
        # An element segment inside an exploded bracket
        # and its operator/lambda continuations keep
        # the deeper seating; only a continuation of a
        # packed/descent expression seats shallower.
        sources = [
            "x = g(\n    a,\n    f(a) + h(\n"
            + "        " + "b" * 92 + "\n    )\n)\n",
            "x = g(" + self.block() + "    ]),\n"
            "    f(a) + h(\n"
            + "        " + "b" * 92 + "\n    ))\n",
            "x = g(\n    f(a) \\\n    + h(\n"
            + "        " + "b" * 92 + "\n    )\n)\n",
            "x = g(\n    lambda x,\n    y: h(\n"
            + "        " + "b" * 92 + "\n    )\n)\n",
        ]
        for source in sources:
            with self.subTest(source=source.splitlines()[0]):
                self.assert_fixed(source, 100)
        # Depth-210 stacked closers keep the scalar
        # step-down (max 105), as in the twelfth review.
        source = "x = " + "f(" * 210 + "a" * 85 \
            + ")" * 210 + "\n"
        validate(source)
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 105)
        self.assertEqual(
            [(len(line) - len(line.lstrip()),
              len(line.strip()))
             for line in out.splitlines()[-3:]],
            [(16, 84), (12, 88), (8, 38)])


class Review52FourteenthBreaksTest(unittest.TestCase):
    """Permanent cases for the fourteenth adversarial
    5.2 review: the colon-spacing rule read any colon
    directly inside ``[`` as a slice colon, so a lambda
    there lost the space after its colon
    (``[lambda x:a]``, and an authored 100 reshaped to
    99) although ``f = lambda x=1: x + 1`` and
    ``(lambda x: a,)`` kept it.  Lambda colons are
    tracked per bracket depth now; slice colons keep
    no space on either side."""

    def assert_same_ir(self, source):
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def assert_fixed(self, source):
        validate(source)
        self.assertEqual(self.assert_same_ir(source), source)

    def test_lambda_colon_inside_list(self):
        for source in (
                "x = [lambda x: a]\n",
                "x = [[lambda x: a]]\n",
                "x = [lambda x: a for i in c]\n",
                "x = [lambda x: -a]\n",
                "x = [lambda y: not b]\n",
                "x = [lambda x: ~a]\n",
                "x = [lambda x: +a]\n",
                "x = [lambda: a]\n",
                "x = [lambda x=1: a]\n",
                "x = [lambda x, y: a]\n",
                # A default's lambda colon and the outer
                # colon both take the space; a slice in
                # the default or the body keeps none.
                "x = [lambda x=lambda y: y: x]\n",
                "x = [lambda x=a[lo:hi]: x]\n",
                "x = [lambda x: a[lo:hi]]\n",
                # A lambda as a slice bound: its colon
                # takes the space, the slice colon after
                # its body keeps none.  (A bare lambda
                # index is not ONYX syntax; the subscript
                # reads the colon as a slice's.)
                "x = a[lambda x: x:2]\n",
                "x = [lambda x: a, b[lo:hi],"
                " lambda y: -b]\n"):
            with self.subTest(source=source):
                self.assert_fixed(source)
        # Mangled spacing normalizes to the same shape.
        self.assertEqual(fmt("x=[lambda x:a]\n"),
                         "x = [lambda x: a]\n")
        self.assertEqual(fmt("x = [lambda x:-a]\n"),
                         "x = [lambda x: -a]\n")

    def test_lambda_colon_other_containers(self):
        # Controls that already kept the space, plus
        # lambda in every other container inside a list.
        for source in (
                "f = lambda x=1: x + 1\n",
                "x = (lambda x: a,)\n",
                "x = {k: lambda x: a}\n",
                "x = {lambda x: a: 1}\n",
                "x = {lambda x: a}\n",
                "x = f(lambda x: a)\n",
                "x = [(lambda x: a,)]\n",
                "x = [{k: lambda x: a}]\n",
                "x = [f(lambda x: a)]\n",
                "x = a[(lambda x: x)]\n"):
            with self.subTest(source=source):
                self.assert_fixed(source)

    def test_slice_colon_controls(self):
        for source in (
                "x = a[lo:hi]\n",
                "x = a[1:2]\n",
                "x = a[1:-2]\n",
                "x = a[-1:]\n",
                "x = a[:2]\n",
                "x = a[:]\n",
                "x = a[::2]\n",
                "x = a[lo:hi:step]\n",
                "x = a[lo + 1:hi - 1]\n",
                "x = a[f(x):g(y)]\n",
                "x = [a[lo:hi], a[1:2]]\n",
                "x = a[b[lo:hi]:c[1:2]]\n",
                "x = a[lo:hi][1:2]\n",
                "x = [lambda x: a, b[lo:hi]]\n"):
            with self.subTest(source=source):
                self.assert_fixed(source)
        self.assertEqual(fmt("x=a[lo : hi]\n"),
                         "x = a[lo:hi]\n")
        # Slice and lambda/slice mixes at the limit stay
        # exactly there: no space invented or dropped.
        for source in (
                "x = a[" + "b" * 46 + ":" + "c" * 46 + "]\n",
                "x = [lambda x: " + "a" * 74
                + ", b[lo:hi]]\n",
                "x = [lambda x=a[lo:hi]: " + "a" * 75
                + "]\n"):
            with self.subTest(source=source[:24]):
                self.assertEqual(
                    len(source.splitlines()[0]), 100)
                self.assert_fixed(source)

    def test_lambda_colon_at_the_limit(self):
        # Authored max 100 stays 100 (it reshaped to 99
        # when the lambda colon lost its space), the
        # unspaced 99 normalizes up to that same fixed
        # 100, and 101 wraps with the space kept.
        fixed = "x = [lambda x: " + "a" * 84 + "]\n"
        self.assertEqual(len(fixed.splitlines()[0]), 100)
        self.assert_fixed(fixed)
        self.assertEqual(
            fmt("x = [lambda x:" + "a" * 84 + "]\n"), fixed)
        over = "x = [lambda x: " + "a" * 85 + "]\n"
        self.assertEqual(len(over.splitlines()[0]), 101)
        validate(over)
        out = self.assert_same_ir(over)
        self.assertEqual(
            out, "x = [\n    lambda x: " + "a" * 85
            + "\n]\n")
        self.assertEqual(
            max(len(line) for line in out.splitlines()), 99)

    def test_lambda_colon_segments(self):
        # Exploded and author-segment shapes: a segment
        # starting at the lambda colon (its ``lambda``
        # in the previous segment) still spaces the
        # body, and a slice sibling keeps none.
        for source in (
                "x = [\n    lambda x: a,  # note\n"
                "    b[lo:hi],\n]\n",
                "x = [\n    lambda x: " + "a" * 85 + ",\n"
                "    b[lo:hi],\n]\n",
                "x = [lambda x\n    : " + "a" * 90 + "]\n"):
            with self.subTest(source=source[:24]):
                self.assert_fixed(source)
        # The same segment shape at a flat 100 joins
        # onto one line at exactly 100.
        joined = "x = [lambda x: " + "a" * 84 + "]\n"
        self.assertEqual(
            fmt("x = [lambda x\n    : " + "a" * 84 + "]\n"),
            joined)


class Review52FifteenthBreaksTest(unittest.TestCase):
    """Adversarial re-review (2026-12-31): --write must not
    clobber an edit (or a repointed symlink's new target)
    that landed while formatting was running, and a broken
    pipe / full stdout must end fmt with a plain error and
    exit 1, never a traceback or Python's exit 120."""

    def test_write_refuses_file_changed_during_format(self):
        real_format = onyx.formatter.format_source
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x=1\n")

            def sneaky(source):
                with open(path, "w", encoding="utf-8") as f:
                    f.write("y = 999  # newer edit\n")
                return real_format(source)

            onyx.formatter.format_source = sneaky
            try:
                with self.assertRaises(onyx.OnyxError) as caught:
                    onyx.cmd_fmt(path, "write")
            finally:
                onyx.formatter.format_source = real_format
            self.assertIn("changed", str(caught.exception))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(),
                                 "y = 999  # newer edit\n")

    def test_write_refuses_symlink_repointed_during_format(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlinks")
        real_format = onyx.formatter.format_source
        with tempfile.TemporaryDirectory() as tmp:
            old = os.path.join(tmp, "old.onx")
            victim = os.path.join(tmp, "victim.onx")
            link = os.path.join(tmp, "link.onx")
            for path, text in ((old, "x=1\n"),
                               (victim, "keep = 1\n")):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            try:
                os.symlink(old, link)
            except OSError:
                self.skipTest("symlink not permitted")

            def sneaky(source):
                os.unlink(link)
                os.symlink(victim, link)
                return real_format(source)

            onyx.formatter.format_source = sneaky
            try:
                with self.assertRaises(onyx.OnyxError):
                    onyx.cmd_fmt(link, "write")
            finally:
                onyx.formatter.format_source = real_format
            with open(victim, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep = 1\n")
            with open(old, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x=1\n")

    def test_broken_pipe_and_full_stdout_no_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x=1\n" * 2000)
            for args in (("fmt", "--help"),
                         ("fmt", "--version"),
                         ("fmt", path),
                         ("fmt", "--format", "json", path)):
                with self.subTest(args=args):
                    proc = subprocess.Popen(
                        [sys.executable,
                         os.path.join(ROOT, "onyx.py"), *args],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True)
                    proc.stdout.close()
                    err = proc.stderr.read()
                    proc.stderr.close()
                    self.assertEqual(proc.wait(timeout=60), 1)
                    self.assertNotIn("Traceback", err)
                    self.assertNotIn("Exception ignored", err)
            # A closed stderr on a usage error: no exit 120.
            proc = subprocess.Popen(
                [sys.executable, os.path.join(ROOT, "onyx.py"),
                 "fmt", "--bogus"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True)
            proc.stderr.close()
            self.assertEqual(proc.stdout.read(), "")
            proc.stdout.close()
            self.assertEqual(proc.wait(timeout=60), 1)
            if os.path.exists("/dev/full"):
                for args in (("fmt", "--help"),
                             ("fmt", "--format", "json", path)):
                    with self.subTest(full=args):
                        with open("/dev/full", "wb") as full:
                            proc = subprocess.run(
                                [sys.executable,
                                 os.path.join(ROOT, "onyx.py"),
                                 *args],
                                stdout=full,
                                stderr=subprocess.PIPE, text=True,
                                timeout=60)
                        self.assertEqual(proc.returncode, 1)
                        self.assertNotIn("Traceback", proc.stderr)


class Review52SixteenthBreaksTest(unittest.TestCase):
    """Adversarial re-review (2026-12-31, new families):
    contextual block names used as ordinary names, relative
    imports, lambda parameter defaults past the first, an
    inline top-level block's trailing blank, and a failed
    in-place (hardlink) write.  Every case formatted to a
    wrong canonical shape -- or left a hybrid file behind
    an honest error -- while staying idempotent and
    semantics-preserving, so no earlier family caught it."""

    def assert_same_ir(self, source):
        validate(source)
        out = fmt(source)
        self.assertEqual(fmt(out), out)
        self.assertEqual(
            onyx._fmt_ir_key(onyx._fmt_parse(
                source.replace("\r\n", "\n"), "a.onx")),
            onyx._fmt_ir_key(onyx._fmt_parse(out, "a.onx")),
            source)
        return out

    def test_contextual_block_names_are_ordinary_names(self):
        # test/struct/enum are contextual: as variables they
        # take no blank line before them (the blank is owed
        # to the block, not the word), a call/subscript on
        # them glues its bracket, and an annotated assignment
        # to one does not open a phantom inline suite that
        # swallows the next statement's semicolon split.
        cases = [
            ("x=1\ntest=2\ny=3\n",
             "x = 1\ntest = 2\ny = 3\n"),
            ("x=1\nstruct=2\nenum=3\ny=4\n",
             "x = 1\nstruct = 2\nenum = 3\ny = 4\n"),
            ("test=1\ntest+=2\nstruct=3\nstruct+=4\n",
             "test = 1\ntest += 2\nstruct = 3\n"
             "struct += 4\n"),
            ("x=1\ntest(2)\nenum[0]=3\nstruct.foo()\n",
             "x = 1\ntest(2)\nenum[0] = 3\n"
             "struct.foo()\n"),
            ("x=a.test(1)\ny=a.enum[0]\nz=a.match(1)\n",
             "x = a.test(1)\ny = a.enum[0]\n"
             "z = a.match(1)\n"),
            ("test:int=2;y=3\n", "test: int = 2\ny = 3\n"),
            ("struct:int=2;y=3\n",
             "struct: int = 2\ny = 3\n"),
            ("case:int=2;y=3\n", "case: int = 2\ny = 3\n"),
            ("action:int=2;y=3\n",
             "action: int = 2\ny = 3\n"),
            # Controls: the real blocks keep their blanks.
            ("x=1\ntest \"t\":\n    assert x==1\ny=2\n",
             "x = 1\n\ntest \"t\":\n    assert x == 1\n"
             "\ny = 2\n"),
            ("x=1\nstruct P:\n    a:int\ny=2\n",
             "x = 1\n\nstruct P:\n    a: int\n\ny = 2\n"),
            ("x=1\nenum E:\n    low\ny=2\n",
             "x = 1\n\nenum E:\n    low\n\ny = 2\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    self.assert_same_ir(source), expected)

    def test_relative_import_dots_are_not_attribute_dots(self):
        cases = [
            ("from . import x\n", "from . import x\n"),
            ("from .pkg import x\n",
             "from .pkg import x\n"),
            ("from .. import x\n", "from .. import x\n"),
            ("from ..pkg.sub import x as y\n",
             "from ..pkg.sub import x as y\n"),
            ("import a.b\nfrom a.b import c\n",
             "import a.b\nfrom a.b import c\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    self.assert_same_ir(source), expected)

    def test_lambda_parameter_defaults_all_glue(self):
        # Only the first default glued: a lambda head has no
        # brackets, so later defaults read as ordinary
        # assignments (``lambda a=1, b = 2``).
        cases = [
            ("f=lambda a=1,b=2,c=3: a+b+c\n",
             "f = lambda a=1, b=2, c=3: a + b + c\n"),
            ("f=lambda a=lambda b=1,c=2: b+c, d=3: a()+d\n",
             "f = lambda a=lambda b=1, c=2: b + c, d=3: "
             "a() + d\n"),
            ("f=lambda *a,b=1,**k: b\n",
             "f = lambda *a, b=1, **k: b\n"),
            ("def f() -> int:\n"
             "    return lambda a=1,b=2: a+b\n",
             "def f() -> int:\n"
             "    return lambda a=1, b=2: a + b\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    self.assert_same_ir(source), expected)
        long_source = (
            "f=lambda " + "a" * 30 + "=1, " + "b" * 30
            + "=2, " + "c" * 30 + "=3: a+b+c\n")
        out = self.assert_same_ir(long_source)
        self.assertNotIn(" = ", out.replace(
            "f = lambda", "", 1), out)
        self.assertLessEqual(
            max(len(line) for line in out.splitlines()), 100)

    def test_inline_top_block_keeps_blank_after_it(self):
        cases = [
            ("def f() -> int: return 1\ny=2\n",
             "def f() -> int: return 1\n\ny = 2\n"),
            ("x=1\ndef f() -> int: return 1\ny=2\n",
             "x = 1\n\ndef f() -> int: return 1\n\n"
             "y = 2\n"),
            ("test \"t\": assert x==1\ny=2\n",
             "test \"t\": assert x == 1\n\ny = 2\n"),
            ("struct P: x:int\ny=2\n",
             "struct P: x: int\n\ny = 2\n"),
            ("enum E: low\ny=2\n",
             "enum E: low\n\ny = 2\n"),
            ("def f() -> int: return 1\n# hi\ny=2\n",
             "def f() -> int: return 1\n\n# hi\ny = 2\n"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    self.assert_same_ir(source), expected)

    def test_hardlink_write_failure_restores_original(self):
        # In-place is the only way to keep every hard link
        # on one inode; a write/fsync failure there left
        # the formatted (or hybrid) bytes behind the error.
        # The verified original goes back on the same inode
        # and the original failure still raises.
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.onx")
            link = os.path.join(tmp, "b.onx")
            with open(path, "w", encoding="utf-8") as f:
                f.write("x=1\n")
            os.link(path, link)
            inode = os.stat(path).st_ino
            real_fsync = os.fsync
            calls = []

            def flaky_fsync(fd):
                calls.append(fd)
                if len(calls) == 1:
                    raise OSError(28, "No space left on device")
                return real_fsync(fd)

            with mock.patch.object(os, "fsync", flaky_fsync):
                with self.assertRaises(OSError):
                    onyx.cmd_fmt(path, "write")
            self.assertEqual(os.stat(path).st_ino, inode)
            with open(link, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x=1\n")
            # And a retry without the failure formats it.
            self.assertEqual(onyx.cmd_fmt(path, "write"), 0)
            with open(link, encoding="utf-8") as f:
                self.assertEqual(f.read(), "x = 1\n")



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
                with open(path, "rb") as f:
                    before = f.read()
                for mode in ("--write", "--check", "--diff"):
                    proc = self.run_onx("fmt", mode, path)
                    self.assertEqual(proc.returncode, 1,
                                     (source, mode, proc.stdout))
                proc = self.run_onx("fmt", path)
                self.assertEqual(proc.returncode, 1)
                with open(path, "rb") as f:
                    self.assertEqual(f.read(), before)

    def test_fmt_scope_declared_lambda_and_deep_nesting(self):
        # fmt validates at frontend level only and does not
        # run check (declared in --help): a lambda and
        # 200-deep if nesting format successfully, and
        # check still rejects both -- fmt success must
        # never read as check passing.
        with tempfile.TemporaryDirectory() as tmp:
            deep = "def main() -> None:\n" + "".join(
                "    " * (i + 1) + "if True:\n"
                for i in range(200)) + "    " * 201 + \
                "print(1)\n"
            for name, source in (
                    ("lam.onx",
                     "f = lambda x: x + 1\nprint(f(1))\n"),
                    ("deep.onx", deep)):
                path = self.write(tmp, name, source)
                proc = self.run_onx("fmt", path)
                self.assertEqual(proc.returncode, 0,
                                 (name, proc.stderr))
                self.assertTrue(proc.stdout.strip(), name)
                proc = self.run_onx("check", path)
                self.assertEqual(proc.returncode, 1,
                                 (name, proc.stdout,
                                  proc.stderr))
            proc = self.run_onx("fmt", "--help")
            self.assertEqual(proc.returncode, 0)
            self.assertIn("fmt does not run check",
                          proc.stdout)
            self.assertIn("lambda", proc.stdout)
            self.assertIn(
                "fmt success does not mean check",
                proc.stdout)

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
