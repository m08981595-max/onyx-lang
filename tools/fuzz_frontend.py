#!/usr/bin/env python3
"""Fuzz the ONYX frontend/compiler with mangled inputs (milestone 1).

Gate: 100,000 mangled inputs, zero compiler crashes. A crash is any
exception that is not an OnyxError (explicit rejection) — a traceback,
RecursionError, hang-by-construction, or a rustc rejection would all be
compiler bugs. Inputs are deterministic mutations (seeded) of the
examples and the differential cases: character/token deletion,
insertion, replacement, truncation, line duplication/shuffling and
indentation damage. Each input goes through the full compiler front
(lex, parse, type check, Rust codegen, UI HTML generation when a ui
block survives); rustc itself is not invoked per input.

Usage: python3 tools/fuzz_frontend.py [count] [seed]
Exit 1 if any crash is found; the first crashing inputs are printed.
"""
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import onyx  # noqa: E402
import differential  # noqa: E402

# The trailing characters/tokens are the milestone-1 review breaks
# (Unicode digits, non-XID names, NFKC lookalikes, empty f-strings,
# triple-quoted test names, unquoted window titles, bad underscores,
# surrogate escapes, triple-quoted strings in actions, BOM, raw NUL,
# Arabic ui names, a comment after the ui header, tab/space mixing,
# doubled BOM, combining-mark ui names, multiline triple-quoted
# state values):
# mutated inputs containing them must be accepted or explicitly
# rejected, never crash.
_CHARS = (list("abcxyz01_ \t\n()[]{}:;,.=+-*/%<>!&|^~?'\"#@$\\")
          + list("²①١٢٣·℘ｘﬁµª") + ["\ufeff", "\x00", "\u064e", "\u0651"])
_TOKENS = ["def ", "if ", "else:", "return ", "requires ", "ensures ",
           "test \"t\":", "mut ", "ui App:", "column:", "print(", "for ",
           "while ", "lambda ", "import ", "class ", "try:", "f\"{x}\"",
           "list[int]", "-> int:", " and ", " or ", " not ", " in ",
           "**", "//", "==", ":=", "...", "'''", '"""', "\\n", "مرحبا",
           'f""', "f''", 'test """t""":', 'test "\\ud800":',
           "window title=Hello", 'window title="A"', "0x__1", "0_1",
           "x²", "ｘ", "١٢٣", 'msg = """\nhello\n"""',
           "\ufeffui App:", "ui تطبيق:", "ui App: # تعليق",
           "state عدد = 0", "on_click=زود", "\t        ", "        \t",
           "\ufeff\ufeffprint(1)", "\ufeff\ufeffui App:",
           "ui ت\u064eطبيق:", "state ع\u064eدد = 0",
           "on_click=ز\u064eو\u0651د", "action ز\u064eو\u0651د:",
           'state msg = """hello\n\nworld"""',
           "state msg = '''hello\nworld'''",
           'state msg = """</script>\n"""',
           # Claude fixes: error propagation, checked arithmetic,
           # container printing, JS names in ordinary code.
           "parse_int('1')?", "checked_mul(2, 3)", "print([1, 'a'])",
           "def top(location: int) -> int:"]


def _seeds():
    seeds = [src for _name, src in differential.CASES]
    examples = os.path.join(ROOT, "examples")
    for name in sorted(os.listdir(examples)):
        if name.endswith(".onx"):
            with open(os.path.join(examples, name), encoding="utf-8") as f:
                seeds.append(f.read())
    return seeds


def _mutate(rng, text):
    text = list(text)
    for _ in range(rng.randint(1, 6)):
        if not text:
            break
        op = rng.randrange(8)
        pos = rng.randrange(len(text) + 1)
        if op == 0 and pos < len(text):            # delete a span
            del text[pos:pos + rng.randint(1, 12)]
        elif op == 1:                              # insert chars
            text[pos:pos] = [rng.choice(_CHARS)
                             for _ in range(rng.randint(1, 8))]
        elif op == 2:                              # insert a token
            text[pos:pos] = list(rng.choice(_TOKENS))
        elif op == 3 and pos < len(text):          # replace a char
            text[pos] = rng.choice(_CHARS)
        elif op == 4:                              # truncate
            text = text[:pos]
        elif op == 5:                              # duplicate a span
            if pos < len(text):
                span = text[pos:pos + rng.randint(1, 40)]
                text[pos:pos] = span
        elif op == 6:                              # damage indentation
            text[pos:pos] = list(rng.choice([" ", "    ", "\t", "\n",
                                              "\n    ", "\n        "]))
        elif op == 7 and pos < len(text):          # swap two chars
            other = rng.randrange(len(text))
            text[pos], text[other] = text[other], text[pos]
    return "".join(text)


def run(count=100000, seed=20261229):
    rng = random.Random(seed)
    seeds = _seeds()
    accepted = rejected = 0
    crashes = []
    for i in range(count):
        source = _mutate(rng, rng.choice(seeds))
        if len(source) > 20000:
            source = source[:20000]
        try:
            compiler = onyx.Compiler(source)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
            accepted += 1
        except onyx.OnyxError as e:
            # Milestone 5.0: every rejection carries a registered
            # diagnostic code; an uncoded rejection is a crash.
            if e.diagnostic.code not in onyx.diagnostics.REGISTRY:
                crashes.append((i, "UncodedDiagnostic",
                                e.diagnostic.code, source))
                if len(crashes) >= 5:
                    break
            rejected += 1
        except Exception as e:  # noqa: BLE001 - a crash is the finding
            crashes.append((i, type(e).__name__, str(e), source))
            if len(crashes) >= 5:
                break
    return {"count": accepted + rejected + len(crashes),
            "accepted": accepted, "rejected": rejected,
            "crashes": crashes}


def main(argv):
    count = int(argv[1]) if len(argv) > 1 else 100000
    seed = int(argv[2]) if len(argv) > 2 else 20261229
    result = run(count, seed)
    print(f"fuzz: {result['count']} inputs, accepted={result['accepted']}, "
          f"explicitly rejected={result['rejected']}, "
          f"crashes={len(result['crashes'])}")
    for i, kind, message, source in result["crashes"]:
        print(f"\nCRASH input #{i}: {kind}: {message}\n---\n{source}\n---")
    return 1 if result["crashes"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
