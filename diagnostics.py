#!/usr/bin/env python3
"""Structured diagnostics for ONYX (milestone 5, slice 5.0).

One ``Diagnostic`` type is the single shape every error path in the
compiler converts to: frontend syntax errors, type/name/contract/
result/import/ui rejections, verifier broken contracts, file and
CLI errors, embedded-test failures and the two declared warnings
(no embedded tests, unproven contract).  The stable code registry
lives in ``diagnostics_registry.json`` next to this file (data, not
scattered code): a code, once registered, is never reused for a
different meaning, and every registered code has a golden test.

The JSON envelope (``--format json``) follows MILESTONE5-DESIGN.md
section 3: schema_version, tool, command, ok, diagnostics, summary,
checks_skipped, and contracts when the verifier ran.  Spans carry
1-based line/column (Unicode scalars), UTF-8 byte offsets and
UTF-16 columns; a positionless error has ``span: null`` and names
its file in ``data`` instead of inventing 1:1.

A fix is ``machine_applicable`` only where applying its edits is
verified by recompiling the fixed program (see onyx.py) to remove
that diagnostic without producing a new error diagnostic;
everything else stays ``manual`` with a concrete English/Arabic
instruction.  Machine fixes carry the SHA-256 of the source they
were computed against.  Verification is compile-level: it does not
run embedded tests or the program, so a failing test in the fixed
program is the program's own result, not a fix defect.
Verification itself is bounded per envelope (declared in
``--help``; see MACHINE_FIX_VERIFY_LIMIT/_SECONDS in onyx.py):
a candidate whose entry still has other errors is not
recompiled -- it would downgrade to manual anyway -- and
identical fixed programs verify once; any candidate skipped
by that budget downgrades to ``manual`` and the envelope
declares ``machine_fix_verification`` in ``checks_skipped``.

Warnings (ONX-W8001 no embedded tests, ONX-W8002 unproven
contract) are decided as follows, in writing: a warning is never
``machine_applicable`` in 5.0 -- it stays ``manual``, because
adding a test or proving a contract is the programmer's decision,
not a mechanical edit.  Conversely, warnings do not invalidate a
machine fix for an error: a warning that already coexists with
the error, or that only appears once the error is fixed (the
fixed program builds and now reports no embedded tests), is not
a new error and does not downgrade the fix.  The guarantee is
exactly: that error diagnostic gone, no new error diagnostic;
warnings may remain or appear, and ``ok``/exit code follow the
command's own rules for warnings.
"""
import bisect
import functools
import hashlib
import json
import math
import os
import re
import unicodedata

SCHEMA_VERSION = "1.0"
_REGISTRY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "diagnostics_registry.json")


def _load_registry():
    with open(_REGISTRY_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return {entry["code"]: entry for entry in data["codes"]}


REGISTRY = _load_registry()

# Ordered message-family classification.  The compiler's messages are
# the human text; this table is the one place that maps each family
# to its stable code, so no error path invents its own code.  The
# first matching rule wins; hints (syntax/ui/import/...) only break
# ties for messages whose family depends on where they were raised.
_RULES = [
    ("ONX-E9001", r"rustc rejected|rustc reported success|rustc produced more"),
    ("ONX-E7002", r"rustc not found"),
    # Specific families before the generic duplicate/shadows rule
    # below: a duplicate dict key is a type error, a missing enum
    # variant / struct field is a name error, and a duplicate BOM
    # is a syntax error -- none of them is a redeclaration.
    ("ONX-E1008", r"duplicate dict key"),
    ("ONX-E2001", r"has no variant|has no field"),
    ("ONX-E0004", r"duplicate byte-order mark"),
    ("ONX-E3001", r"contract broken: ensures"),
    ("ONX-E3002", r"contract broken: requires"),
    ("ONX-W8002", r"contract is unproven|unproven \(.*runtime check kept"),
    ("ONX-W8001", r"no embedded tests in this file"),
    ("ONX-W8003", r"diagnostic list (?:may be )?truncated"),
    ("ONX-E7201", r"embedded tests failed|embedded tests FAILED|no embedded tests"),
    ("ONX-E7301", r"program exited with"),
    ("ONX-E1002", r"no silent int-to-float"),
    ("ONX-E2004", r"would alias or silently copy|loop copy, so changing|"
                  r"assigning a .* value here would alias"),
    # E4004 is only for an actual result value.  Printing / an
    # f-string / str() of a list, dict, struct or void is a type
    # error (E1006 below), never dressed as a result error; the
    # bracket in result[...] keeps a user struct named Result
    # (printed as plain "Result") out of this family too.
    ("ONX-E4004", r"error propagation with \?|"
                  r"result inside a container|cannot be stored|"
                  r"puts a result inside|result cannot be compared|"
                  r"print cannot print a result\[|"
                  r"cannot put a result\[.*\] in an f-string|"
                  r"main\(\) cannot return a result|"
                  r"cannot convert result\[|result\[.*\] cannot"),
    # "discarded"/"exhaustive"/"arithmetic" are constrained to
    # their template context: a user type with one of those
    # names in a type slot ("\"p\" is discarded" for a mut enum
    # parameter, "not exhaustive" for a dict key type,
    # "expected arithmetic, got int") must not hijack the code.
    # _classify_text also strips the type slots themselves.
    ("ONX-E4001", r"never handled|before it was handled|"
                  r"only passed on|must handle both|discarded; an error value|"
                  r"needs a declared result|pass-only"),
    ("ONX-E4002", r"is not exhaustive|missing case|needs a wildcard|"
                  r"must handle both ok and err"),
    ("ONX-E4003", r"dead case|duplicate case|duplicate wildcard|"
                  r"case pattern|pattern must|binding pattern|"
                  r"unqualified binding|or-pattern|catch-all|"
                  r"case _ on a result|case _ cannot|a case binds|"
                  r"pattern needs|pattern like|"
                  r"enum\.variant pattern|needs an enum subject|"
                  r"needs a result subject|needs a bool subject|"
                  r"needs an int subject|needs a str subject|"
                  r"only ok\(v\) and err\(e\) patterns|"
                  r"write case .*\(value\)|match variable .* would shadow"),
    ("ONX-E5001", r"cannot find module"),
    ("ONX-E5002", r"import cycle|import chain is too deep"),
    ("ONX-E5003", r"is imported twice|imported name .* clashes|"
                  r"module .* has no \"|has no \".*\"; it defines"),
    # The resolve-only-held refusal (a local candidate outside
    # the held, hashed package bytes) is an import refusal like
    # the ambiguous/undeclared ones beside it in _resolve_module,
    # never an internal error; its concrete bilingual fix rides
    # on the err(...) call itself.
    ("ONX-E5004", r"ambiguous import|dotted imports|only plain local imports|"
                  r"from module import \*|import goes at the top level|"
                  r"may only contain def/struct/enum|has a ui block; imported|"
                  r"cannot be a module name|is not a regular file.*import|"
                  r"cannot be used as a value; use .* for its definitions|"
                  r"undeclared package import|shadows the stdlib|"
                  r'"" resolves to a local file that is not in the '
                  r"held package bytes|"
                  r"cannot define main|is a main module inside package|"
                  # Declared import-resource caps are import
                  # refusals, never internal compiler errors.
                  r"too many imported modules|"
                  r"imported modules total over|"
                  r"is not an enum, so"),
    ("ONX-E3003", r"requires/ensures|a contract takes|contract-only|"
                  r"only for contracts|mut but the function has ensures|"
                  r"cannot change inside a function with ensures|"
                  r"requires condition must be bool|ensures condition must be bool|"
                  r"ensures needs a return value|takes .* argument\(s\) in a contract|"
                  r"needs a result value, got"),
    ("ONX-E6005", r"in a file with a ui block|ui code does not support|"
                  r"returns a list, which ui|uses lists, which ui|"
                  r"cannot have top-level code|cannot also define main|"
                  r"not valid for ui files|has a ui block; build it"),
    ("ONX-E6004", r"only one ui block|only one primary|only one window|"
                  r"duplicate window|duplicate state|duplicate action|"
                  r"duplicate .* property|ui block is empty|"
                  r"no elements to show|every button needs on_click|"
                  r"has no children|has no body"),
    ("ONX-E6002", r"unknown ui element|unknown .* property|"
                  r"refers to unknown action|unknown state|"
                  r"is not a state|no ui block"),
    ("ONX-E6003", r"must be an int between|align must|weight must|"
                  r"button style must|color must|state initial value|"
                  r"window title must|button label must|"
                  r"content must be a single-line|text needs a string|"
                  r"button needs a label"),
    ("ONX-E6001", r"ui syntax|ui block|ui element|window needs|"
                  r"state syntax|action syntax|cannot parse .* propert|"
                  r"cannot parse .* content|needs a colon and indented|"
                  r"multiline string or unclosed bracket is only supported"),
    ("ONX-E2003", r"is a reserved name|reserved name in onyx"),
    ("ONX-E2005", r"unknown type|unsupported type annotation|"
                  r"needs its element type|dict needs two types|"
                  r"qualified type like"),
    ("ONX-E2006", r"may be used before it is assigned|"
                  r"called before it is defined|created inside a block"),
    # "clashes with" is constrained to its import context
    # (quoted name emptied by _classify_text): a bare
    # "clashes with" also fires on a user type named clashes
    # in a compare slot ("cannot compare clashes with int",
    # a type error E1006), which must not become a
    # redeclaration.  The genuine imported-name clash is
    # E5003 above; this alternative keeps the phrase from
    # ever classifying outside that context.
    ("ONX-E2002", r"duplicate (?:function|struct|enum|variant|field|"
                  r"type|parameter|test name|definition|name)\b|"
                  r'duplicate \w+ ""|'
                  r"already a function name|already a struct|"
                  r"already .* cannot redeclare|would shadow|"
                  r"shadows (?:the|a|an|its|this)\b|"
                  r"shadows [^;]+; the name would silently|"
                  r"same name as a function|given twice|"
                  r'imported name "" clashes with'),
    ("ONX-E2001", r"undefined variable|unknown function|unknown built-in|"
                  r"has no field|unknown ui|refers to unknown|"
                  r"is a variable, not a function|is an enum; use a variant|"
                  r"has no variant"),
    ("ONX-E1003", r"needs a type: write|cannot infer|needs a declared type|"
                  r"empty list needs|empty dict needs|annotate it"),
    ("ONX-E1009", r"outside the i64 range|constant integer overflow|"
                  r"outside the declared range|beyond the exact js integer"),
    ("ONX-E1007", r"read-only parameter|mut is only for|"
                  r"is mut, so pass a variable|is mut and cannot be reassigned|"
                  r"cannot be passed to two mut|mutated by this call|"
                  r"declare it mut|pass it on for mutation|loop copy"),
    ("ONX-E1005", r"must return|returns nothing|inconsistent types|"
                  r"cannot return a value; use assert|return is not allowed|"
                  r"a test cannot return"),
    ("ONX-E1004", r"takes exactly|takes no argument|takes one|takes two|"
                  r"argument\(s\), got|keyword arguments are only|"
                  r"missing field|field value\(s\)|either by position or by field|"
                  r"does not support \*\* unpacking|takes .* argument"),
    ("ONX-E1008", r"list must hold one type|dict holds one|dict key must|"
                  r"duplicate dict key|dict value needs|list element needs|"
                  r"field .* needs a real type|struct contains itself|"
                  r"needs at least one field|needs at least one variant|"
                  r"a struct body is|an enum body is"),
    ("ONX-E1006", r"arithmetic (?:needs numbers|on bool)|"
                  r"needs numbers|cannot compare|comparing a|"
                  r"condition must be bool|needs a bool|not needs a bool|"
                  r"unary|bitwise|needs int operands|needs int arguments|"
                  r"index must be int|"
                  r"cannot index|indexing a string|in works on|"
                  r"in on a .* is not supported|chained comparisons|"
                  r"is/is not are not supported|range arguments must be int|"
                  r"range step|conditional expression needs a bool|"
                  r"and/or need bool|int \*\* int needs|assert needs a bool|"
                  r"can only append a string|can only add a string|"
                  r"needs a string(, got| separator| /|$)|"
                  r"branches have different types|"
                  r"cannot convert|needs a list, dict or string|"
                  r"abs needs a number|len needs|sort\(\) is only|"
                  r"needs a list, got|needs a dict, got|join\(parts\) needs|"
                  r"replace\(old, new\)|takes two strings|takes one string|"
                  r"must be str, got|copy\(\) is for|iteration view only|"
                  r"for can iterate|match needs a value|match on a .* is not supported|"
                  r"a .* has no field|cannot assign an index|"
                  r"cannot assign a field|augmented assignment is not supported on|"
                  r"method .* is not supported|only calling a named function|"
                  r"range\(\.\.\.\) is only allowed|print\(\.\.\.\) returns nothing|"
                  r"print cannot print|cannot put a .* in an f-string|"
                  r"exit\(code\)|input\(\) takes|args\(\) takes|"
                  r"ok\(\.\.\.\) needs|err\(\.\.\.\) takes|"
                  r"needs a variable, field or index target|"
                  r"insert index must be int|remove_at index must be int|"
                  r"needs an int operand|assert message must be|"
                  r"range takes range"),
    # A source-overrides map breaking its protocol, or
    # carrying identity texts that are not a dict, is the
    # same API type error as the "type mismatch: ... source
    # overrides failed ..." refusals, never an internal error.
    ("ONX-E1001", r"type mismatch|must be int|must be str|must be bool|"
                  r"expected .*, got|is already .*, cannot|"
                  r'source overrides for module "" '
                  r"(?:failed their protocol|carry identity "
                  r"texts that are not a dict)"),
    ("ONX-E2007", r"assignment target|only assignment to one target|"
                  r"cannot be reassigned|loop/match variable|"
                  r"bare expression statement|cannot assign the result|"
                  r"only simple annotated assignment|need a variable, struct field|"
                  r"must start from a variable|for loop variable must|"
                  r"while iterating over it|assigning through a dict|"
                  r"augmented assignment on a dict|definitions go at the top level|"
                  r"nested functions are not supported|main\(\) takes no parameters|"
                  r"use either top-level code|exit\(\) is not allowed|exit\(\) in function|"
                  r"return is not allowed inside embedded test"),
    ("ONX-E0006", r"nested too deeply"),
    ("ONX-E0002", r"unclosed|unterminated|unmatched"),
    ("ONX-E0003", r"indentation|tabs and spaces|unindent|"
                  r"expected an indented block|use spaces, not tabs"),
    ("ONX-E0004", r"unexpected character|invalid name|invalid number|"
                  r"byte-order mark|null bytes|lone surrogate|"
                  r"bytes literal can only contain|not valid utf-8|"
                  r"invalid literal|invalid integer value|"
                  r"cannot mix bytes"),
    ("ONX-E0005", r"unsupported|not supported|decorators are|"
                  r"\*args|default argument values|async functions|"
                  r"for/else|while/else|dict unpacking|slicing is not supported|"
                  r"del is not supported|f-string format specs|"
                  r"cannot mix (set|dict)"),
    ("ONX-E0001", r"^syntax error|expected|unexpected|f-string:|"
                  r"without a matching block|needs else|"
                  r"decorator must come|match cases go|"
                  r"match needs at least|not a plain literal|"
                  r"test syntax is|try needs|outside a loop"),
    ("ONX-E7001", r"file not found|not a regular file|could not write|"
                  r"output path|output directory|is a directory|"
                  r"permission|no such file"),
    ("ONX-E7101", r"usage|only valid with|needs an output path|"
                  r"is not valid here|unknown command|invalid --format"),
]
# Compiled on first classification, not at import: a
# successful check (the timing-critical path) never
# classifies, and compiling ~200 patterns at startup
# taxed every invocation (run 90 check_timing).
_COMPILED = None


def _compiled_rules():
    global _COMPILED
    if _COMPILED is None:
        _COMPILED = [(code, re.compile(pat, re.IGNORECASE))
                     for code, pat in _RULES]
    return _COMPILED

_HINT_FALLBACK = {
    "syntax": "ONX-E0001",
    "ui": "ONX-E6001",
    "import": "ONX-E5004",
    "contract": "ONX-E3003",
    "result": "ONX-E4001",
    "type": "ONX-E1001",
    "name": "ONX-E2001",
    "internal": "ONX-E9001",
    "io": "ONX-E7001",
    "cli": "ONX-E7101",
    "test": "ONX-E7201",
}


def _ident_class(text, extra=""):
    """Regex character class for identifier characters in ``text``.

    ``\\w`` alone is not the identifier class: combining marks
    (categories Mn/Mc), connector punctuation (Pc, e.g. U+203F
    UNDERTIE) and the two Other_ID_Start characters U+2118 /
    U+212E are XID_Continue in a name's interior, so they are
    part of a valid name, but ``\\w`` does not match them.  One
    that cannot compose with / normalize away from the letter
    before it (``q`` + U+0301, ``x`` + U+093E, ``x`` + U+203F)
    also survives NFKC, so the name reaches the message whole
    -- and a ``[\\w.]+`` slot then matched only the ``q``/``x``,
    leaving the rest of the name (``dict`` in ``q\\u0301dict``
    or ``x\\u203fdict``) standing as a separate word that
    selected that word's code/fix family.  The class therefore
    adds the Mn/Mc/Pc (and U+2118/U+212E) characters present
    in this text (the only ones that can split a name in it,
    decided by the host's Unicode data, so no table is pinned
    here) plus any ``extra`` class fragment the slot needs
    (``.`` for a dotted name, ``-`` for a file name, ...).
    Shared by the slot stripping in
    ``_classify_text``/``onyx._fix_family_text`` and by the
    ``_family_has`` boundaries, so all three agree on where a
    name ends.
    """
    # Mn/Mc/Pc and U+2118/U+212E are all non-ASCII, so an
    # ASCII text (the common diagnostic message) has no marks
    # to add: isascii() decides that in C instead of a
    # per-character category() scan.  That scan ran ~100 times
    # per collected error (every _family_has boundary), which
    # made a file with thousands of errors take seconds in
    # check/LSP before the 50-diagnostic cap could apply.
    # Non-ASCII text only pays category() for its non-ASCII
    # characters, found by a C regex scan.
    if text.isascii():
        return r"[\w" + extra + "]"
    marks = "".join(sorted({
        ch for ch in re.findall(r"[^\x00-\x7f]", text)
        if unicodedata.category(ch) in ("Mn", "Mc", "Pc")
        or ch in "\u2118\u212e"}))
    return r"[\w" + re.escape(marks) + extra + "]"


# Declared long-name/text display bound: a name (any
# identifier run), a quoted literal's content, or a plain
# data value (data.name / data.contract / ...) up to
# LONG_NAME_EXACT_LIMIT chars is shown whole in messages
# and data, exactly as before; past it, only the first
# LONG_NAME_SHOWN_CHARS chars are shown, with the full
# length and a hash of the whole text, so two distinct
# long texts sharing a prefix stay distinct in practice
# and the span still points at the full text in the
# source.  The hash is LONG_NAME_HASH_HEX hex digits
# (64 bits of SHA-256): practical distinction, not a
# mathematical guarantee -- a collision is possible in
# principle, just not findable by the ~10^5-try birthday
# search that produced a colliding pair at the old
# 8-hex (32-bit) width.  A generated name list in a
# message (missing cases/fields, a module's definitions,
# an import cycle, ...) is likewise shown only up to
# LONG_LIST_SHOWN_ITEMS items / LONG_LIST_SHOWN_CHARS
# chars, with the total and the omitted count declared,
# and a structured data list (data.missing) up to the
# same item count / LONG_DATA_LIST_SHOWN_CHARS chars
# plus a declared-total marker element.  As a backstop,
# any one unprotected display segment (a message half, a
# fix title, a contract expression with no quoted or
# list part to cap) past DISPLAY_TEXT_LIMIT chars keeps
# its head and tail with the full length and hash
# declared between them.  Without these bounds, one
# struct named with 50000 chars repeated ~3 copies per
# diagnostic (en/ar/detail) and 49 such errors emitted a
# 7.4MB JSON envelope; a duplicate test name spelled
# "word word ..." (spaces defeat an identifier-run cap)
# emitted 76328 bytes for one diagnostic at 24999 chars
# and 751332 at 249999; an enum with 20000 variants
# missing one case emitted 808314 bytes.  The caps are
# applied in make_diagnostic after classification and
# data extraction, so the code and the extracted fields
# are decided on the full text, never on the capped form.
LONG_NAME_EXACT_LIMIT = 256
LONG_NAME_SHOWN_CHARS = 80
LONG_NAME_HASH_HEX = 16
LONG_LIST_SHOWN_ITEMS = 20
LONG_LIST_SHOWN_CHARS = 256
LONG_DATA_LIST_SHOWN_CHARS = 512
DISPLAY_TEXT_LIMIT = 1024


def _text_digest(text):
    return hashlib.sha256(
        text.encode("utf-8", "surrogatepass")
    ).hexdigest()[:LONG_NAME_HASH_HEX]


def _capped_name_run(run):
    return (f"{run[:LONG_NAME_SHOWN_CHARS]}"
            f"…({len(run)} chars #{_text_digest(run)})")


def _cap_quoted_spans(text):
    """Cap quoted-literal contents past the exact limit.

    A quoted name/text with spaces or commas (a test name,
    a match-case or dict-key string, a contract compared
    against a long string) is not one identifier run, so
    the run cap alone left it whole in the message and
    in data.detail.  The declared length/hash are over
    the unescaped content -- the same text data.name
    carries -- so the message marker and the data marker
    name the same value."""
    spans = _quoted_spans(text)
    if not spans:
        return text
    out, pos = [], 0
    for start, end in spans:
        span = text[start:end]
        quote = span[0]
        width = 3 if span[:3] == quote * 3 else 1
        closed = len(span) >= 2 * width \
            and span[-width:] == quote * width
        inner = span[width:-width if closed else len(span)]
        if len(inner) <= LONG_NAME_EXACT_LIMIT:
            continue
        content = _unquote_literal_content(inner)
        shown = inner[:LONG_NAME_SHOWN_CHARS]
        # Never leave a dangling escape backslash at the cut.
        while shown.endswith("\\") and not shown.endswith("\\\\"):
            shown = shown[:-1]
        out.append(text[pos:start])
        out.append(quote * width + shown
                   + f"…({len(content)} chars "
                     f"#{_text_digest(content)})"
                   + (quote * width if closed else ""))
        pos = end
    out.append(text[pos:])
    return "".join(out)


# Generated name lists embedded in a message, by their
# template anchor: (anchor, item separator, terminators
# that end the list).  The list segment -- never the
# prose around it -- is capped past LONG_LIST_SHOWN_CHARS
# with the item total declared, so an enum/struct/module
# with tens of thousands of members cannot flood the
# message, data.detail and stderr linearly per diagnostic.
_LIST_ANCHORS = [
    (re.compile(r"missing case\(s\): "), ", ", (" / ",)),
    (re.compile(r"missing field\(s\): "), ", ",
     (" (every field", " / ")),
    (re.compile(r"it defines: "), ", ", (" / ",)),
    (re.compile(r"its (?:fields|variants) are: "), ", ",
     (" / ",)),
    (re.compile(r"field value\(s\) \("), ", ", ("), got",)),
    (re.compile(r"counterexample: "), ", ",
     (" (verified", "; fix", " / ")),
    (re.compile(r"import cycle detected: "), " -> ",
     ("; break the cycle",)),
    (re.compile(r"allowed: \["), ", ", ("]",)),
]


def _split_list_items(segment, sep):
    """Items of a generated list segment, split on ``sep``
    outside quoted literals and brackets (a counterexample
    string or a dict[str, int] type carries its own
    commas, which are not item boundaries)."""
    spans = _quoted_spans(segment)
    items, pos, depth, i = [], 0, 0, 0
    span_index = 0
    while i < len(segment):
        while span_index < len(spans) \
                and spans[span_index][1] <= i:
            span_index += 1
        if span_index < len(spans) \
                and spans[span_index][0] <= i < spans[span_index][1]:
            i = spans[span_index][1]
            continue
        ch = segment[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(depth - 1, 0)
        elif depth == 0 and segment.startswith(sep, i):
            items.append(segment[pos:i])
            i += len(sep)
            pos = i
            continue
        i += 1
    items.append(segment[pos:])
    return items


def _cap_list_segment(segment, sep):
    if len(segment) <= LONG_LIST_SHOWN_CHARS:
        return segment
    items = _split_list_items(segment, sep)
    if len(items) <= 1:
        return segment
    shown, chars = [], 0
    for item in items:
        if len(shown) >= LONG_LIST_SHOWN_ITEMS:
            break
        if shown and chars + len(sep) + len(item) \
                > LONG_LIST_SHOWN_CHARS:
            break
        shown.append(item)
        chars += len(item) + (len(sep) if len(shown) > 1 else 0)
    if not shown:
        shown = [_capped_name_run(items[0])]
    return (sep.join(shown)
            + f"{sep}… ({len(items)} items total, "
              f"{len(items) - len(shown)} more)")


def _cap_list_segments(text):
    spans = _quoted_spans(text)
    starts = [start for start, _end in spans]

    def inside_quotes(idx):
        at = bisect.bisect_right(starts, idx) - 1
        return at >= 0 and spans[at][0] <= idx < spans[at][1]

    for pattern, sep, terminators in _LIST_ANCHORS:
        pos = 0
        while True:
            match = pattern.search(text, pos)
            if match is None:
                break
            if inside_quotes(match.start()):
                pos = match.end()
                continue
            start = match.end()
            end = len(text)
            for terminator in terminators:
                at = text.find(terminator, start)
                while at >= 0 and inside_quotes(at):
                    at = text.find(terminator, at + 1)
                if at >= 0:
                    end = min(end, at)
            segment = text[start:end]
            capped = _cap_list_segment(segment, sep)
            text = text[:start] + capped + text[end:]
            if len(capped) != len(segment):
                spans = _quoted_spans(text)
                starts = [start for start, _end in spans]
            pos = start + len(capped)
    return text


def _cap_display_segment(segment):
    segment = _cap_quoted_spans(segment)
    segment = _cap_list_segments(segment)
    idc = _ident_class(segment)
    segment = re.sub(
        idc + "{%d,}" % (LONG_NAME_EXACT_LIMIT + 1),
        lambda m: _capped_name_run(m.group(0)), segment)
    if len(segment) > DISPLAY_TEXT_LIMIT:
        # Backstop for a long segment with no quoted, list
        # or identifier part to cap (a contract expression
        # of thousands of terms, a nested type spelling):
        # head and tail stay -- the tail carries the Arabic
        # half / the template suffix -- with the full
        # length and hash declared between them.
        segment = (segment[:768]
                   + f"…({len(segment)} chars "
                     f"#{_text_digest(segment)}; "
                     f"middle omitted)…"
                   + segment[-192:])
    return segment


def cap_long_names(text, protected=()):
    """``text`` with long names/texts/lists capped at the
    declared display bounds (see LONG_NAME_EXACT_LIMIT).
    ``protected`` substrings -- compiler path slots,
    quoted and raw -- are kept whole: capping a path
    component would break the envelope scrubber's exact
    replacement of that slot and leak the capped prefix
    of an absolute path."""
    if not text or len(text) <= LONG_NAME_EXACT_LIMIT:
        return text
    segments = [(text, False)]
    for item in protected or ():
        if not item:
            continue
        for form in (quote_literal(str(item)), str(item)):
            split_segments = []
            for segment, keep in segments:
                if keep or form not in segment:
                    split_segments.append((segment, keep))
                    continue
                parts = segment.split(form)
                for index, part in enumerate(parts):
                    if index:
                        split_segments.append((form, True))
                    if part:
                        split_segments.append((part, False))
            segments = split_segments
    out = []
    for segment, keep in segments:
        if keep or len(segment) <= LONG_NAME_EXACT_LIMIT:
            out.append(segment)
        else:
            out.append(_cap_display_segment(segment))
    return "".join(out)


def _cap_data_value(value, protected=(), key=None):
    """Display-capped diagnostic data value.

    The ``file`` key is a path, kept exact like a path
    slot.  ``detail`` is the message text, capped as a
    message (quoted/list/identifier parts, path slots
    protected for the scrubber).  Every other string --
    data.name, data.contract, data.counterexample, a
    type spelling -- is one value: past the exact limit
    it is capped whole with its length and hash declared,
    whatever spaces or commas it contains, unless it
    carries a protected path slot the scrubber must
    still replace exactly.  A list (data.missing) keeps
    at most LONG_LIST_SHOWN_ITEMS items /
    LONG_DATA_LIST_SHOWN_CHARS chars plus a marker
    element declaring the total, never a silent linear
    copy of a 20000-variant enum."""
    if isinstance(value, str):
        if key == "file":
            return value
        capped = cap_long_names(value, protected)
        if key == "detail" or len(capped) <= LONG_NAME_EXACT_LIMIT:
            return capped
        if any(item and (str(item) in value
                         or quote_literal(str(item)) in value)
               for item in protected or ()):
            return capped
        return _capped_name_run(value)
    if isinstance(value, (list, tuple)):
        items = [_cap_data_value(item, protected)
                 for item in value]
        if len(items) <= LONG_LIST_SHOWN_ITEMS and sum(
                len(str(item)) for item in items) \
                <= LONG_DATA_LIST_SHOWN_CHARS:
            return items
        shown, chars = [], 0
        for item in items:
            if len(shown) >= LONG_LIST_SHOWN_ITEMS:
                break
            if shown and chars + len(str(item)) \
                    > LONG_DATA_LIST_SHOWN_CHARS:
                break
            shown.append(item)
            chars += len(str(item))
        shown.append(f"… ({len(items)} items total, "
                     f"{len(items) - len(shown)} more)")
        return shown
    if isinstance(value, dict):
        return {(_capped_name_run(k)
                 if isinstance(k, str)
                 and len(k) > LONG_NAME_EXACT_LIMIT else k):
                _cap_data_value(item, protected, key=k)
                for k, item in value.items()}
    return value


def _quoted_emptied(message):
    """Message with quoted spans emptied: the template key.

    Classification and fix-family selection both start by
    emptying quoted user names (see _classify_text), so two
    messages differing only inside quotes -- undefined_1,
    undefined_2, ... in a file with thousands of errors --
    are the same template and share one classification/fix.
    The key is exactly those first two substitutions, so a
    shared key provably shares the classified text.
    """
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', message or "")
    return re.sub(r"'(?:\\.|[^'\\])*'", "''", text)


@functools.lru_cache(maxsize=512)
def _classify_text(message):
    """Message text with user names removed, for classification.

    A user name must never change the code: ``undefined variable
    "shadows"`` is a name error, not a shadowing error, and a
    struct whose field list contains ``shadows`` does not shadow
    anything.  Quoted spans (where the compiler puts user names)
    are emptied, and trailing name lists (``; its fields are:
    ...``) are cut, before any family pattern runs.

    Unquoted type slots are stripped by their template anchor
    too: a type named ``discarded``/``exhaustive``/``arithmetic``
    in ``"p" is discarded`` (mut parameter), ``not exhaustive``
    (dict key type) or ``expected arithmetic, got int`` used to
    hijack E4001/E4002/E1006.  Compound spellings keep their
    head (``result[X]``, ``dict[X]``) so the result/container
    families still see a real ``result[...]``; only the inner
    user name goes.  The template's own prose stays, so the
    genuine families (``this result[X] is discarded; an error
    value``, ``match on a X is not exhaustive``, ``arithmetic
    needs numbers, got X``) still classify as themselves.
    Every name slot uses ``_ident_class`` (Mn/Mc/Pc included),
    so a name like ``q\\u0301discarded`` is stripped whole
    instead of leaving ``discarded`` behind as prose.
    """
    text = _quoted_emptied(message)
    text = re.split(r"; its (?:fields|variants) are:|; it defines:|"
                    r"counterexample:", text)[0]
    # Compound type spellings, innermost first, to head[X]: the
    # placeholder has no brackets, so an outer spelling whose
    # inner type was just stripped still matches next round.
    while True:
        stripped = re.sub(r"\b(dict|list|result)\[[^\[\]]*\]",
                          lambda m: m.group(1) + "\u00a7",
                          text, flags=re.IGNORECASE)
        if stripped == text:
            break
        text = stripped
    text = text.replace("\u00a7", "[X]")
    # A type token: a plain (possibly dotted) name or a
    # normalized compound head[X].  Plain-only slots below use
    # a guard so a real result[X] is never stripped to X[X],
    # which would lose the E4004 result[...] context.
    idc = _ident_class(text)
    idd = _ident_class(text, ".")
    t = idd + r"+(?:\[X\])?"
    plain = idd + r"+(?!" + idd + r"|\[)"
    slots = [
        (rf"\bexpected\s+{t}\s*,\s+got\s+{t}",
         "expected X, got X"),
        (rf",\s+got\s+{t}(?:\s+and\s+{t})?", ", got X"),
        (rf",\s+not\s+{t}(?=[;.]|$)", ", not X"),
        # mut parameter slot: "p" is discarded -> "" is X
        (rf'""\s+is\s+{t}(?=[;.]|$)', '"" is X'),
        (rf"\balready\s+{t},\s+cannot redeclare as\s+{t}",
         "already X, cannot redeclare as X"),
        (rf"\bassigning an?\s+{t}\s+value here would alias",
         "assigning a X value here would alias"),
        (rf"\bmatch on\s+(?:an?\s+)?{t}\s+"
         r"(?=is not|needs a wildcard|must handle)",
         "match on a X "),
        (rf"\bmissing case\(s\):\s*"
         rf"{_ident_class(text, r'.,\s')}+(?=\s*/|$)",
         "missing case(s): X"),
        (rf"\bcase\s+{idc}+(?:\.{idc}+)+:", "case X:"),
        (rf"\bvariant of\s+{idd}+,", "variant of X,"),
        (rf"\bon an?\s+{t}\s+would catch\b", "on a X would catch"),
        (rf"\bdead case\s+{idd}+:", "dead case X:"),
        (rf"\bduplicate case for\s+{idd}+;",
         "duplicate case for X;"),
        (rf"\ban?\s+{t}\s+has no field\s+\.{idc}+",
         "a X has no field .X"),
        (rf"\bcannot assign a field on an?\s+{t}",
         "cannot assign a field on a X"),
        (rf"\bcannot assign an index on an?\s+{t}",
         "cannot assign an index on a X"),
        (rf"\bcomparing an?\s+{t}\s+with an?\s+{t}",
         "comparing a X with a X"),
        (rf"\bcannot compare\s+{t}\s+with\s+{t}",
         "cannot compare X with X"),
        (rf"\bdifferent types:\s+{t}\s+and\s+{t}",
         "different types: X and X"),
        (rf"\bfound\s+{t}\s+and\s+{t}", "found X and X"),
        (rf"\bin on an?\s+{t}", "in on a X"),
        (rf"\bcannot index an?\s+{t}", "cannot index a X"),
        (rf"\bmust return an?\s+{t}", "must return a X"),
        (rf"\bconstruct\s+{t}\s+either\b", "construct X either"),
        (rf"^{t}\(\.\.\.\)\s+is missing field\(s\):[^()]*",
         "X(...) is missing field(s): X "),
        (rf"^{t}\(\.\.\.\)\s+takes\s+(\d+)\s+field value\(s\)"
         r"\s*\([^)]*\)",
         r"X(...) takes \1 field value(s) (X)"),
        (rf"^{t}\s+puts a result inside a container",
         "X puts a result inside a container"),
        # Plain type slots in conversion/print/store advice.
        (rf"\bcannot convert\s+{plain}\s+to\s+"
         r"(int|float|str|bool)\b",
         r"cannot convert X to \1"),
        (rf"\bprint cannot print an?\s+{plain}",
         "print cannot print a X"),
        (rf"\bcannot put an?\s+{plain}\s+in an f-string",
         "cannot put a X in an f-string"),
        (rf"\ban?\s+{plain}\s+cannot be stored\b",
         "a X cannot be stored"),
        (rf"\bthis\s+{plain}\s+is discarded\b",
         "this X is discarded"),
        (rf'\bfield\s+""\s+cannot be an?\s+{plain}',
         'field "" cannot be a X'),
    ]
    for pattern, replacement in slots:
        text = re.sub(pattern, replacement, text,
                      flags=re.IGNORECASE)
    # The name after struct/enum, lowercase included, with the
    # verb lookahead keeping legit prose (in struct field "")
    # whole -- same slot _fix_family_text strips.  "body" is
    # prose, not a name slot ("a struct body is one field per
    # line" is E1008 by that phrase); a struct actually named
    # body still classifies by its has-no-field prose.  The
    # "body" guard is an identifier boundary, not \b: a struct
    # named body<mark>dict is a name, not the prose word.
    text = re.sub(
        rf"\b(struct|enum)\s+(?!body(?!{idc})){idd}+"
        r"(?=\s+(?:has|is|contains|needs|must|cannot)\b)",
        r"\1", text, flags=re.IGNORECASE)
    return text


def classify(message, hint=None):
    """The stable registry code for one compiler message.

    Cached by template (quoted names emptied): a file with
    thousands of same-template errors classifies once, not
    once per error.  _classify_text starts from exactly that
    emptied text, so the shared key shares the result.
    """
    return _classify_template(_quoted_emptied(message), hint)


@functools.lru_cache(maxsize=512)
def _classify_template(template, hint):
    text = _classify_text(template)
    for code, pattern in _compiled_rules():
        if pattern.search(text):
            # A ui-raised message that only matched a generic
            # syntax family still belongs to the ui range.
            if hint == "ui" and code.startswith("ONX-E0"):
                return "ONX-E6001"
            return code
    if hint in _HINT_FALLBACK:
        return _HINT_FALLBACK[hint]
    # No family matched: an unclassified compiler rejection is
    # reported as what it is -- our bug to classify -- never as a
    # made-up user error.  The golden/registry tests keep this
    # from silently covering a real family.
    return "ONX-E9001"


_ARABIC = re.compile(r"[\u0600-\u06ff]")


def _quoted_spans(text):
    """[(start, end)] of quoted literals in a compiler message.

    Double, single and triple quotes are recognised; an
    apostrophe between letters (``caller's``) is not a quote, and
    a single quote inside a single-quoted literal followed by a
    letter (``'caller's / ...'``) does not close it.  A user
    literal such as ``"a / عربي"`` (a dict key, a test name, a
    contract comparison) is one span, so the `` / `` inside it
    can never be mistaken for the bilingual separator.  The
    template's quote pair defines the literal whatever its
    content: a literal that itself starts with a space
    (``' / عربي'``, as ``repr`` spells a dict key) is still one
    span -- treating its opening quote as a lone quote mark
    because a space follows it split the message inside the
    user's literal and truncated ``data.detail``/``data.name``.
    """
    spans = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch not in "\"'":
            i += 1
            continue
        prev = text[i - 1] if i else ""
        if ch == "'" and (prev.isalnum() or prev == "_"):
            i += 1            # apostrophe, not an opening quote
            continue
        triple = text[i:i + 3] == ch * 3
        j = i + (3 if triple else 1)
        closed = None
        while j < n:
            if text[j] == "\\":
                j += 2
                continue
            if triple and text[j:j + 3] == ch * 3:
                closed = j + 3
                break
            if not triple and text[j] == ch:
                # A single quote followed by a letter is an
                # apostrophe inside the literal, not its end.
                if ch == "'" and j + 1 < n and (
                        text[j + 1].isalnum() or text[j + 1] == "_"):
                    j += 1
                    continue
                closed = j + 1
                break
            j += 1
        if closed is None:
            # Unterminated quote in the message (the literal it
            # names is itself unterminated): the rest of the
            # message is inside it, so no separator follows.
            spans.append((i, n))
            break
        spans.append((i, closed))
        i = closed
    return spans


def _mask_quoted(text, spans, base=0):
    """Text with quoted literals replaced by one placeholder token.

    The placeholder counts as a word for run-length purposes (a
    quoted name inside English or Arabic prose does not break the
    prose run), but its contents -- which may be Arabic, a path,
    or contain `` / `` -- never influence the split.
    """
    out, pos = [], 0
    for start, end in spans:
        start, end = start - base, end - base
        if end <= 0 or start >= len(text):
            continue
        out.append(text[pos:max(start, pos)])
        out.append(" \u00a7 ")
        pos = max(pos, min(end, len(text)))
    out.append(text[pos:])
    return "".join(out)


def _token_kinds(text):
    """['ar'|'lat'|'other'] per whitespace token of masked text.

    A token containing Arabic is 'ar' even when it also carries
    code (``الmatch``, ``list[محمد]``,
    ``وerr``); a token with Latin letters and no Arabic is
    'lat'; numbers and punctuation are 'other'.  The quoted-name
    placeholder is 'lat': a word, but never Arabic evidence.
    """
    kinds = []
    for token in text.split():
        if _ARABIC.search(token):
            kinds.append("ar")
        elif re.search(r"[A-Za-z\u00a7]", token):
            kinds.append("lat")
        else:
            kinds.append("other")
    return kinds


def _longest_run(kinds, kind):
    best = run = 0
    for item in kinds:
        run = run + 1 if item == kind else 0
        best = max(best, run)
    return best


def _split_bilingual(message):
    """(english, arabic-or-None) for 'english / arabic' messages.

    The English half may itself contain `` / `` (``case ok(v) /
    case err(e)``), unquoted Arabic names (``dead case محمد:
    ...``, ``match on حالة ... missing: حالة.ب``,
    a counterexample ``محمد=0``), and quoted literals
    containing `` / `` plus Arabic; the Arabic half may start
    with a Latin/code token (``exit() ممنوعة``) or contain
    its own `` / ``.  Requiring the English side to have no
    Arabic at all (the old rule) dumped the whole bilingual text
    into ``message.en`` whenever a name was unquoted, and left
    ``message.ar`` as the registry generic -- counterexample and
    all.  Candidates outside quoted literals are now scored by
    prose shape: the true separator has Arabic prose soon after
    it (no long Latin run in the Arabic half, little Latin
    before its first Arabic token) and only isolated Arabic
    names before it (no Arabic prose run in the English half).
    A division between Arabic names in an English-only message
    (``result == محمد / علي + حسن``) is not a
    separator: its tail is a few name tokens, not Arabic prose.
    """
    spans = _quoted_spans(message)

    def inside_quotes(idx):
        return any(start <= idx < end for start, end in spans)

    candidates = []
    start = 0
    while True:
        idx = message.find(" / ", start)
        if idx < 0:
            break
        if not inside_quotes(idx):
            en, rest = message[:idx], message[idx + 3:]
            en_kinds = _token_kinds(_mask_quoted(en, spans))
            rest_kinds = _token_kinds(
                _mask_quoted(rest, spans, idx + 3))
            ar_count = rest_kinds.count("ar")
            if ar_count:
                first_ar = rest_kinds.index("ar")
                lat_before = rest_kinds[:first_ar].count("lat")
                rest_lat_run = _longest_run(rest_kinds, "lat")
                en_ar_run = _longest_run(en_kinds, "ar")
                en_meaningful = [k for k in en_kinds
                                 if k != "other"]
                # A short Arabic-name tail after an Arabic name
                # is a division operand, not an Arabic half.
                division_tail = (
                    en_meaningful and en_meaningful[-1] == "ar"
                    and rest_kinds[first_ar] == "ar"
                    and first_ar == 0 and ar_count <= 3)
                if not division_tail:
                    score = (rest_lat_run > 2, lat_before > 2,
                             en_ar_run > 2, rest_lat_run,
                             lat_before, en_ar_run, first_ar, idx)
                    candidates.append((score, en, rest))
        start = idx + 3
    if candidates:
        candidates.sort(key=lambda c: c[0])
        _score, en, rest = candidates[0]
        return en.strip(), rest.strip()
    return message.strip(), None


def _is_type_spelling(text):
    """True for one display type: a (possibly dotted) name, with
    bracketed type arguments (``list[int]``, ``dict[str, int]``,
    ``helper.Item``, ``x__y``).

    Name characters are identifier characters in the frontend's
    sense, combining marks included: a type named with Arabic
    diacritics (``نيّات`` -- the shadda is a combining mark, not
    ``\\w`` and not alphanumeric) is one name, copied exactly.
    Validating with ``[\\w.]+`` dropped ``data.expected``/
    ``actual`` for such a type altogether, and scanning the
    actual type with ``isalnum`` truncated it at the first mark.
    """
    pos, n = 0, len(text)

    def parse_name():
        nonlocal pos
        start = pos
        while pos < n and _is_ident_char(text[pos]):
            pos += 1
        # A name may even start with a mark: U+1885/U+1886 are
        # XID_Start (category Mn), so \u1885dict is a valid type
        # name and its data copy must not be dropped for that.
        return pos > start

    def parse_type():
        nonlocal pos
        if not parse_name():
            return False
        while pos < n and text[pos] == ".":
            pos += 1
            if not parse_name():
                return False
        if pos < n and text[pos] == "[":
            pos += 1
            if not parse_type():
                return False
            while pos < n and text[pos] == ",":
                pos += 1
                while pos < n and text[pos] == " ":
                    pos += 1
                if not parse_type():
                    return False
            if pos >= n or text[pos] != "]":
                return False
            pos += 1
        return True

    return bool(text) and parse_type() and pos == n


def _expected_actual(message_en):
    """(expected, actual) types from 'expected X, got Y', or None.

    X and Y may be compound types containing commas inside
    brackets (``dict[str, list[int]]``, ``list[dict[str, int]]``,
    ``result[dict[str, int]]``): the separating ``, got `` is the
    one at bracket depth zero, and the actual type ends at the
    first depth-zero delimiter, so neither side is truncated at
    an inner comma or dropped altogether.  A name with Arabic
    diacritics (``expected نيّات, got int``) is copied whole:
    combining marks are identifier characters here, as in the
    frontend, not delimiters.
    """
    start = 0
    while True:
        idx = message_en.find("expected ", start)
        if idx < 0:
            return None
        pos = idx + len("expected ")
        depth, i = 0, pos
        while i < len(message_en):
            ch = message_en[i]
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth < 0:
                    break
            elif depth == 0 and message_en.startswith(", got ", i):
                expected = message_en[pos:i].strip()
                j = i + len(", got ")
                depth2, k = 0, j
                while k < len(message_en):
                    c = message_en[k]
                    if c == "[":
                        depth2 += 1
                    elif c == "]":
                        if depth2 == 0:
                            break
                        depth2 -= 1
                    elif depth2 == 0 and not (
                            _is_ident_char(c) or c == "."):
                        break
                    elif depth2 > 0 and not (
                            _is_ident_char(c) or c in "_.[], "):
                        break
                    k += 1
                actual = message_en[j:k].strip()
                if _is_type_spelling(expected) \
                        and _is_type_spelling(actual):
                    return expected, actual
                break
            i += 1
        start = idx + 1


def _mask_literals(message_en):
    """(masked_text, contents) with quoted literals hidden.

    Every quoted span's content becomes a ``\\x01N\\x02``
    placeholder inside its own quotes; ``contents[N]`` is the
    original content.  Extractors run on the masked text, so a
    phrase inside a user literal (a dict key spelled
    ``expected int, got str``, ``module "evil" has no "nope"``
    or ``call at line 9``) can never inject
    ``data.expected``/``actual``/``module``/``name``/... --
    while a genuine quoted name in the template (``module
    "helper"``, ``has no "nope"``) is still captured, as its
    placeholder, and resolved back through ``contents``.
    """
    spans = _quoted_spans(message_en)
    if not spans:
        return message_en, []
    out, contents, pos = [], [], 0
    for start, end in spans:
        quote = message_en[start]
        triple = message_en[start:start + 3] == quote * 3
        width = 3 if triple else 1
        closed = end - start >= 2 * width and \
            message_en[end - width:end] == quote * width
        inner = message_en[start + width:
                           end - width if closed else end]
        out.append(message_en[pos:start])
        out.append(quote * width + "\x01%d\x02" % len(contents)
                   + quote * width)
        contents.append(inner)
        pos = end
    out.append(message_en[pos:])
    return "".join(out), contents


def quote_literal(text):
    """``text`` as one double-quoted literal, for a message slot.

    A test name is arbitrary user text: inserted raw into
    ``test "{name}"``, a name containing ``"`` then `` / `` plus
    Arabic ended the quoted span early, so the `` / `` inside
    the name was read as the bilingual separator -- the English
    message (hence ``data.detail``) was truncated at the inner
    quote and ``data.name`` kept only the part before it.  A
    trailing backslash likewise escaped the template's closing
    quote.  Escaping ``"``, ``\\`` and control characters (the
    ``\\x01``/``\\x02`` masking placeholders included) makes the
    name one literal whatever it contains; ordinary names,
    Arabic included, are spelled exactly as before.
    ``_unquote_literal_content`` is the exact inverse, used
    where the captured name lands in ``data``.
    """
    out = []
    for ch in text:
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
        elif ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f:
            # C0, DEL and C1 controls (ESC/OSC included): a
            # name or path slot must never inject terminal
            # sequences into the message that quotes it.
            out.append("\\x%02x" % ord(ch))
        elif ord(ch) in (0x200e, 0x200f, 0x202a, 0x202b,
                         0x202c, 0x202d, 0x202e, 0x2066,
                         0x2067, 0x2068, 0x2069, 0xfeff):
            # Bidi controls and BOM: spelled out, so the
            # quoted slot cannot reorder the message around it.
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _unquote_literal_content(content):
    """Inverse of quote_literal for the captured inner content."""
    if "\\" not in content:
        return content
    out, i, n = [], 0, len(content)
    simple = {"n": "\n", "r": "\r", "t": "\t"}
    while i < n:
        ch = content[i]
        if ch == "\\" and i + 1 < n:
            nxt = content[i + 1]
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
            elif nxt == "x" and i + 3 < n and all(
                    c in "0123456789abcdef" for c in content[i + 2:i + 4]):
                out.append(chr(int(content[i + 2:i + 4], 16)))
                i += 4
            elif nxt == "u" and i + 5 < n and all(
                    c in "0123456789abcdef" for c in content[i + 2:i + 6]):
                out.append(chr(int(content[i + 2:i + 6], 16)))
                i += 6
            else:
                # \" and \\ (and anything else quote_literal
                # never emits) stand for the character itself.
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _extract_data(code, message_en, extra):
    data = {"detail": message_en}
    # All extractors see literals masked (see _mask_literals);
    # captured placeholders resolve back to the quoted content.
    masked, contents = _mask_literals(message_en)

    def resolve(value):
        return re.sub(r"\x01(\d+)\x02",
                      lambda m: contents[int(m.group(1))], value)

    pair = _expected_actual(masked)
    if pair:
        data["expected"], data["actual"] = pair
    m = re.search(r'cannot find module "([^"]+)"|module "([^"]+)"|'
                  r'import "([^"]+)"', masked)
    if m:
        data["module"] = resolve(next(g for g in m.groups() if g))
    m = re.search(r'in function "([^"]+)"|function "([^"]+)"', masked)
    if m:
        data["function"] = resolve(next(g for g in m.groups() if g))
    m = re.search(r"(?:requires|ensures) (.+?) in function", masked)
    if m:
        data["contract"] = resolve(m.group(1).strip())
    m = re.search(r"counterexample: (.+?)(?: \(verified|; fix|$)",
                  masked)
    if m:
        data["counterexample"] = resolve(m.group(1).strip())
    m = re.search(r"call at line (\d+)", masked)
    if m:
        data["call_line"] = int(m.group(1))
    m = re.search(r"missing(?: case\(s\))?: (.+?)(?: /|$)", masked)
    if m and code == "ONX-E4002":
        data["missing"] = [resolve(s.strip())
                           for s in m.group(1).split(",")]
    # The subject name: specific message shapes first, because
    # the first quoted token is not always the missing/subject
    # name (``module "helper" has no "nope"`` -- the name is
    # "nope", the module is "helper").
    name = None
    # Test names are inserted escaped (quote_literal), so the
    # captured content is unescaped back to the exact name,
    # whatever quotes, backslashes or " / " + Arabic it
    # contains (past LONG_NAME_EXACT_LIMIT the stored form
    # is capped in make_diagnostic, never dropped here).
    for pattern in (r'duplicate test name "([^"]+)"',
                    r'embedded test "([^"]+)"'):
        m = re.search(pattern, masked)
        if m:
            name = _unquote_literal_content(resolve(m.group(1)))
            break
    if name is None:
        # A duplicate match case names its subject in one
        # spelling whatever the literal: a string case is the
        # quote_literal form (always double-quoted, escaped),
        # so data.name is the exact string -- it used to depend
        # on repr's quote choice (present for "a'b", absent for
        # 'abc' or 'a"b'); an int/bool/enum/ok/err case is the
        # plain spelling before the semicolon.  The masked
        # placeholder is non-empty even for case "", so the
        # empty string lands as name "" like any other value.
        m = re.search(r'duplicate case for "([^"]*)"', masked)
        if m:
            name = _unquote_literal_content(resolve(m.group(1)))
        else:
            m = re.search(r'duplicate case for ([^;]+);', masked)
            if m:
                name = resolve(m.group(1)).strip()
    if name is None:
        for pattern in (
                r'module "[^"]+" has no "([^"]+)"',
                r'imported name "([^"]+)" clashes',
                r'"([^"]+)" is imported twice',
                r'has no field "([^"]+)"',
                r'has no variant "([^"]+)"',
                r'duplicate \w+ "([^"]+)"',
                r'undefined variable "([^"]+)"',
                r'unknown (?:function|type|ui element) "([^"]+)"',
                # mut families: the parameter is the subject
                # name in these templates (exact up to
                # LONG_NAME_EXACT_LIMIT; see cap_long_names).
                r'parameter "([^"]+)" is mut',
                r'"([^"]+)" is a read-only parameter',
                r'"([^"]+)" is mutated by this call',
                r'"([^"]+)" cannot be passed to two mut',
                r'"([^"]+)" is a loop copy'):
            m = re.search(pattern, masked)
            if m:
                name = resolve(m.group(1))
                break
    if name is None:
        # Guidance examples are not subjects: a quoted token
        # after "e.g." (ui text "hello" / button "Save") or a
        # placeholder value (window title="...") used to be
        # fabricated into data.name when the template named no
        # subject at all.  The search therefore stops at the
        # first "e.g." in the masked text (an "e.g." inside a
        # user literal is masked away and cannot cut a genuine
        # subject short) and skips a "..." that stands as an
        # assigned placeholder; the same spellings in subject
        # position, before any guidance, still land whole.
        guidance = re.search(r"\be\.g\.(?=\s|$)", masked)
        subject = masked[:guidance.start()] if guidance else masked
        quoted = []
        for m in re.finditer(r'"([^"]+)"', subject):
            value = resolve(m.group(1))
            if value == "..." and re.search(
                    r"=\s*$", subject[:m.start()]):
                continue
            quoted.append(value)
        # No silent drop here: a name over 80 chars (a long
        # test or identifier name) used to fall out of
        # data.name at this fallback; it is captured whole
        # and only capped, past LONG_NAME_EXACT_LIMIT, when
        # make_diagnostic stores it.  The first quoted token is the
        # subject by the compiler's message conventions (see
        # below); specific shapes above already claimed the
        # templates where it is not.
        quoted = [q for q in quoted if q]
        if quoted and code not in ("ONX-E5001", "ONX-E5002"):
            # The first quoted token is the subject name in the
            # compiler's remaining message conventions
            # (read-only parameter "xs", ...).
            name = quoted[0]
    if name is not None and "name" in REGISTRY[code]["data_keys"]:
        data.setdefault("name", name)
    if extra:
        data.update(extra)
    allowed = set(REGISTRY[code]["data_keys"])
    return {k: v for k, v in data.items() if k in allowed}


class Diagnostic:
    """One structured diagnostic; the only error shape in ONYX."""

    def __init__(self, code, message_en, message_ar, line=None, col=None,
                 file=None, data=None, fix_kind="manual",
                 fix_en=None, fix_ar=None, related=None,
                 scrub_paths=None, machine_name=None):
        entry = REGISTRY[code]
        self.code = code
        self.severity = entry["severity"]
        self.category = entry["category"]
        self.message_en = message_en
        self.message_ar = message_ar
        self.line = line
        self.col = col
        self.file = file
        # Structured data is a dict by contract; a
        # structurally corrupt value (manufactured sink /
        # caller bug) degrades to no data, never a raw
        # exception from a later .get()/dict() read.
        self.data = data if isinstance(data, dict) else {}
        self.fix_kind = fix_kind
        self.fix_en = fix_en or entry["fix"]["en"]
        self.fix_ar = fix_ar or entry["fix"]["ar"]
        # [(line, col, label_en, label_ar, file-or-None)]: a
        # related position carries its own file (a requires call
        # site may be in the entry file while the contract is in
        # an imported module); None means the entry file, resolved
        # by the envelope emitter, never silently the primary
        # span's file when the two differ.
        self.related = related or []
        # Compiler path slots quoted into the message (a path
        # containing " / " plus Arabic must not pose as the
        # bilingual separator, so the slot is one quoted literal).
        # The envelope scrubber replaces exactly these quoted
        # paths with their deterministic display form; a quoted
        # user literal that merely contains a path is never
        # rewritten, because only the template that embedded a
        # path can mark it here.
        self.scrub_paths = list(scrub_paths or [])
        # The subject name exactly as extracted, before the
        # display cap shortened data.name: an internal
        # channel for _machine_edits only, never serialized
        # (to_dict emits data, not this).  Comparing source
        # tokens against the capped data.name silently lost
        # the read-only-parameter machine fix for every
        # parameter name past LONG_NAME_EXACT_LIMIT.
        self._machine_name = machine_name
        self.edits = []                # filled by enrich() when proven
        self.source_sha256 = None

    def sort_key(self):
        # The truncation diagnostic (ONX-W8003) has no span; it
        # is always last, never first: the acceptance rule is
        # "50 diagnostics, with a final diagnostic saying the
        # list was truncated", in text and JSON alike.
        return (1 if self.code == "ONX-W8003" else 0,
                self.file or "", self.line or 0, self.col or 0,
                self.code)

    def enrich(self, display_file, source_text, source_bytes=None):
        """Attach the display file and, where proven, a machine fix.

        ``source_text`` is the file's text as on disk (CRLF kept);
        compiler line/column count normalized lines, which agree.
        """
        if self.file is None and self.line is not None:
            self.file = display_file
        if source_text is None:
            return self
        if source_bytes is None:
            source_bytes = _encode_source(source_text)
        self.source_sha256 = _source_sha256(source_bytes)
        edits = _machine_edits(self, source_text)
        if edits:
            self.fix_kind = "machine_applicable"
            self.edits = edits
        return self

    def to_dict(self, source_text=None, sources=None):
        # ``sources`` maps display file -> source text, for
        # related spans in a different file than the primary.
        entry = REGISTRY[self.code]
        span = None
        if self.line is not None and self.file is not None:
            span = _span_dict(self.file, source_text, self.line,
                              self.col or 1)
        elif self.line is not None:
            span = _span_dict("", source_text, self.line, self.col or 1)
            span["file"] = None
        data = dict(self.data) \
            if isinstance(self.data, dict) else {}
        if span is None and self.file is not None \
                and "file" in entry["data_keys"]:
            data.setdefault("file", self.file)
        data = {k: v for k, v in data.items()
                if k in entry["data_keys"]}
        fix = {"kind": self.fix_kind,
               "title": {"en": self.fix_en, "ar": self.fix_ar},
               "edits": []}
        if self.fix_kind == "machine_applicable" and self.edits:
            fix["edits"] = [
                {"span": _span_dict(self.file or "", source_text,
                                    e_line, e_col, e_end_line, e_end_col),
                 "replacement": replacement}
                for (e_line, e_col, e_end_line, e_end_col, replacement)
                in self.edits]
            if self.source_sha256:
                fix["precondition"] = {
                    "source_sha256": self.source_sha256}
        related = []
        for entry_r in self.related:
            r_line, r_col, label_en, label_ar = entry_r[:4]
            r_file = entry_r[4] if len(entry_r) > 4 else self.file
            if r_file is None:
                r_span = _span_dict("", None, r_line, r_col)
                r_span["file"] = None
            else:
                r_source = (sources or {}).get(
                    r_file, source_text if r_file == self.file
                    else None)
                r_span = _span_dict(r_file, r_source, r_line, r_col)
            related.append({
                "span": r_span,
                "label": {"en": label_en, "ar": label_ar}})
        return {
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "message": {"en": self.message_en, "ar": self.message_ar},
            "span": span,
            "data": data,
            "fix": fix,
            "related": related,
            "docs_anchor": entry["docs_anchor"],
        }


def make_diagnostic(message, line=None, col=None, fix_en=None, fix_ar=None,
                    code=None, hint=None, file=None, data=None,
                    related=None, message_en=None, message_ar=None,
                    scrub_paths=None):
    """Build the Diagnostic for one compiler message.

    ``message_en``/``message_ar`` may be given explicitly by a
    caller that constructed both halves itself (a broken
    contract, whose counterexample must survive in both, and
    the unproven-contract warning, whose contract text may
    contain a division between Arabic names that no text split
    should guess at); otherwise the bilingual message text is
    split by _split_bilingual.
    """
    code = code or classify(message, hint=hint)
    entry = REGISTRY[code]
    if message_en is None:
        message_en, split_ar = _split_bilingual(message)
        if message_ar is None:
            message_ar = split_ar
    if code == "ONX-E9001" and "compiler bug" not in message_en \
            and "internal compiler error" not in message_en:
        # E9001 is only for a compiler defect, and its message
        # must say so honestly instead of dressing an unclassified
        # rejection up as a user error.
        message_en = ("internal compiler error (this is a compiler "
                      "bug; please report it with the source file): "
                      + message_en)
    if message_ar is None:
        message_ar = entry["message"]["ar"]
    if fix_en is not None and fix_ar is None:
        fix_ar = entry["fix"]["ar"]
    # Classification, the bilingual split and data
    # extraction above ran on the full text; only the
    # stored/displayed forms are capped at the declared
    # display bounds (see cap_long_names), path slots
    # protected, so a 50000-char type name -- or a quoted
    # "word word ..." text, or a 20000-item name list --
    # cannot repeat whole in en/ar/detail/name per
    # diagnostic.  The exact subject name rides along
    # internally for the machine fix (see Diagnostic).
    extracted = _extract_data(
        code, message_en,
        data if isinstance(data, dict) else None)
    machine_name = extracted.get("name")
    if not isinstance(machine_name, str):
        machine_name = None
    data = _cap_data_value(extracted, scrub_paths)
    message_en = cap_long_names(message_en, scrub_paths)
    message_ar = cap_long_names(message_ar, scrub_paths)
    if fix_en is not None:
        fix_en = cap_long_names(fix_en, scrub_paths)
    if fix_ar is not None:
        fix_ar = cap_long_names(fix_ar, scrub_paths)
    if related:
        related = [
            (item[0], item[1],
             cap_long_names(item[2], scrub_paths),
             cap_long_names(item[3], scrub_paths))
            + tuple(item[4:])
            for item in related]
    return Diagnostic(
        code, message_en, message_ar, line=line, col=col, file=file,
        data=data,
        fix_en=fix_en, fix_ar=fix_ar, related=related,
        scrub_paths=scrub_paths, machine_name=machine_name)


# Per-source index cache: one JSON envelope (or LSP batch)
# converts every diagnostic on a file through _split_lines
# and _position, so splitting the file and re-summing byte
# lengths of every preceding line per diagnostic was
# O(diagnostics x file size) -- 49 diagnostics at the end
# of a 10000-line file re-split it 196 times.  The split
# lines and their byte/character prefix offsets are now
# computed once per source text and reused.  The cache is
# bounded (entries and total characters, oldest evicted)
# so a long-lived LSP server cannot retain every document
# it ever saw; callers must not mutate the returned lines.
_SOURCE_INDEX_CACHE = {}
_SOURCE_INDEX_CACHE_CHARS = 0
_SOURCE_INDEX_CACHE_LIMIT_ENTRIES = 4
_SOURCE_INDEX_CACHE_LIMIT_CHARS = 20_000_000
_DIGEST_CACHE = {}
_DIGEST_CACHE_BYTES = 0


def _split_lines_uncached(source_text):
    lines = []
    start = 0
    for match in re.finditer(r"\r\n|\r|\n", source_text):
        lines.append((source_text[start:match.start()],
                      match.group()))
        start = match.end()
    lines.append((source_text[start:], ""))
    return lines


def _source_index(source_text):
    """(lines, byte_prefix, char_prefix) for one source text.

    ``lines`` is _split_lines' [(line_text, terminator)];
    ``byte_prefix[i]`` / ``char_prefix[i]`` is the offset
    of line ``i + 1``'s first character.  Cached by source
    identity (the text itself is held, so its id cannot be
    recycled while cached); a source past the declared
    cache budget is indexed fresh and not retained.
    """
    global _SOURCE_INDEX_CACHE_CHARS
    key = id(source_text)
    hit = _SOURCE_INDEX_CACHE.get(key)
    if hit is not None and hit[0] is source_text:
        return hit[1], hit[2], hit[3]
    lines = _split_lines_uncached(source_text)
    byte_prefix = [0]
    char_prefix = [0]
    for text, term in lines:
        byte_prefix.append(byte_prefix[-1] + _byte_len(text)
                           + _byte_len(term))
        char_prefix.append(char_prefix[-1] + len(text)
                           + len(term))
    if len(source_text) <= _SOURCE_INDEX_CACHE_LIMIT_CHARS:
        while _SOURCE_INDEX_CACHE and (
                len(_SOURCE_INDEX_CACHE)
                >= _SOURCE_INDEX_CACHE_LIMIT_ENTRIES
                or _SOURCE_INDEX_CACHE_CHARS + len(source_text)
                > _SOURCE_INDEX_CACHE_LIMIT_CHARS):
            _old_key, old = next(
                iter(_SOURCE_INDEX_CACHE.items()))
            _SOURCE_INDEX_CACHE_CHARS -= len(old[0])
            del _SOURCE_INDEX_CACHE[_old_key]
        _SOURCE_INDEX_CACHE[key] = (
            source_text, lines, byte_prefix, char_prefix)
        _SOURCE_INDEX_CACHE_CHARS += len(source_text)
    return lines, byte_prefix, char_prefix


def _source_sha256(source_bytes):
    """SHA-256 of one source, cached by identity like
    _source_index: enrich() runs per diagnostic on the
    same bytes, and re-hashing the whole file for each of
    49 diagnostics is the same quadratic shape."""
    global _DIGEST_CACHE_BYTES
    if type(source_bytes) is not bytes:
        return hashlib.sha256(source_bytes).hexdigest()
    key = id(source_bytes)
    hit = _DIGEST_CACHE.get(key)
    if hit is not None and hit[0] is source_bytes:
        return hit[1]
    digest = hashlib.sha256(source_bytes).hexdigest()
    if len(source_bytes) <= _SOURCE_INDEX_CACHE_LIMIT_CHARS:
        while _DIGEST_CACHE and (
                len(_DIGEST_CACHE)
                >= _SOURCE_INDEX_CACHE_LIMIT_ENTRIES
                or _DIGEST_CACHE_BYTES + len(source_bytes)
                > _SOURCE_INDEX_CACHE_LIMIT_CHARS):
            _old_key, old = next(iter(_DIGEST_CACHE.items()))
            _DIGEST_CACHE_BYTES -= len(old[0])
            del _DIGEST_CACHE[_old_key]
        _DIGEST_CACHE[key] = (source_bytes, digest)
        _DIGEST_CACHE_BYTES += len(source_bytes)
    return digest


def _split_lines(source_text):
    """[(line_text, terminator)] splitting on LF, CRLF, or CR.

    The compiler normalizes all three to LF, so line/column agree
    across them; byte offsets must still count the terminator
    actually on disk (a CR-only file's line 2 does not start after
    a phantom LF).  A trailing terminator yields a final empty
    line, matching split("\\n") behaviour for LF files.
    Cached per source text (see _source_index); do not
    mutate the returned list.
    """
    # Regex scan (C speed), same result as the old character
    # loop: splitting a multi-megabyte file once per diagnostic
    # was the LSP server's quadratic blowup, and even once per
    # batch the character loop cost real time on large files.
    return _source_index(source_text)[0]

def _encode_source(text):
    """Source text as bytes; lone surrogates never raise.

    Source text for a file that is not valid UTF-8 is decoded
    with surrogateescape, so each undecodable byte is one
    character here (U+DC80..U+DCFF) and encodes back to that
    one byte: byte offsets and the source hash stay exact
    instead of inflating by the replacement character's three
    bytes.  Any other lone surrogate (U+D800..U+DC7F, e.g. a
    \\ud800 pasted into an open document over LSP JSON) has
    no UTF-8 form and no byte on disk; it encodes as its
    three-byte CESU-8/WTF-8 form -- the same count lsp.py
    gives it -- so positions after it stay deterministic
    instead of raising UnicodeEncodeError into the session.
    """
    try:
        return text.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return b"".join(
            ch.encode("utf-8", "surrogatepass")
            if 0xD800 <= ord(ch) <= 0xDC7F
            else ch.encode("utf-8", "surrogateescape")
            for ch in text)


def _byte_len(text):
    """UTF-8 byte length of _encode_source(text).

    Surrogateescape chars count one byte; other lone
    surrogates count three (see _encode_source).
    """
    return len(_encode_source(text))


def _position(source_text, line, col):
    """(byte_offset, utf16_column) for a 1-based line/column.

    Columns count Unicode scalars from the first real character
    (a leading BOM does not count, matching compiler columns).
    """
    if source_text is None:
        return 0, col
    lines, byte_prefix, _char_prefix = _source_index(source_text)
    if line < 1 or line > len(lines):
        # Past the end: offset of EOF, column as given.
        return byte_prefix[-1], col
    text_line = lines[line - 1][0]
    start = 0
    if line == 1 and text_line.startswith("\ufeff"):
        start = 1
    index = start + max(col - 1, 0)
    index = min(index, len(text_line))
    byte_offset = byte_prefix[line - 1] \
        + _byte_len(text_line[:index])
    utf16_col = sum(2 if ord(c) > 0xFFFF else 1
                    for c in text_line[start:index]) + 1
    return byte_offset, utf16_col


def _is_ident_char(ch):
    # Combining marks (Arabic diacritics/tashkeel are Mn),
    # Pc connectors (x\u203fdict is one name), U+2118/U+212E
    # and joiners are part of the name token: مُتغيّر ends
    # after its last letter, not after its first, and a Pc
    # name's span/data copy is not truncated at the connector.
    return (ch.isalnum() or ch == "_"
            or unicodedata.category(ch) in ("Mn", "Mc", "Me", "Pc")
            or ch in "\u200c\u200d\u2118\u212e")


def _string_end(text_line, index):
    """Exclusive end index of the string starting at index."""
    quote = text_line[index]
    triple = text_line[index:index + 3] == quote * 3
    end = index + (3 if triple else 1)
    while end < len(text_line):
        if text_line[end] == "\\":
            end += 2
            continue
        if triple and text_line[end:end + 3] == quote * 3:
            return end + 3
        if not triple and text_line[end] == quote:
            return end + 1
        end += 1
    return len(text_line)


_NUMBER_RE = re.compile(
    r"0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|"
    r"(?:[0-9][0-9_]*)?\.[0-9][0-9_]*"
    r"(?:[eE][+-]?[0-9][0-9_]*)?[jJ]?|"
    r"[0-9][0-9_]*(?:\.(?:[0-9][0-9_]*)?)?"
    r"(?:[eE][+-]?[0-9][0-9_]*)?[jJ]?")


def _multiline_string_end(source_text, line, col, quote_index,
                          lines=None):
    """(end_line, end_col) of a triple-quoted string, or None.

    ``quote_index`` is the index of the opening quote within its
    line.  A terminated triple string ends after its closing
    quotes on whatever line they are -- clipping the span to the
    opening line understated a multiline literal.  An
    unterminated one returns None: its span stays on the opening
    line (the position the diagnostic names), as before.
    ``lines`` may carry a precomputed _split_lines(source_text)
    so a caller converting many diagnostics on one file (the
    LSP server) splits it once, not once per diagnostic.
    """
    _cached_lines, _byte_prefix, char_prefix = \
        _source_index(source_text)
    if lines is None:
        lines = _cached_lines
    text_line = lines[line - 1][0]
    quote = text_line[quote_index]
    # Absolute index of the opening quote in the whole
    # source, from the cached prefix offsets (re-summing
    # every preceding line per diagnostic was quadratic).
    absolute = char_prefix[line - 1] + quote_index
    i = absolute + 3
    while i < len(source_text):
        if source_text[i] == "\\":
            i += 2
            continue
        if source_text.startswith(quote * 3, i):
            end_abs = i + 3
            n = bisect.bisect_right(char_prefix, end_abs - 1)
            if 1 <= n <= len(lines):
                pos = char_prefix[n - 1]
                text = lines[n - 1][0]
                if end_abs <= pos + len(text):
                    bom = 1 if n == 1 \
                        and text.startswith("\ufeff") else 0
                    return n, end_abs - pos - bom + 1
            return len(lines), len(lines[-1][0]) + 1
        i += 1
    return None


def _token_end(source_text, line, col, lines=None):
    """Exclusive (line, col) end of the token at the position.

    ``lines`` may carry a precomputed _split_lines(source_text)
    (see _multiline_string_end).
    """
    if source_text is None:
        return line, col + 1
    if lines is None:
        lines = _split_lines(source_text)
    if line < 1 or line > len(lines):
        return line, col
    text_line = lines[line - 1][0]
    start = 1 if line == 1 and text_line.startswith("\ufeff") else 0
    index = start + max(col - 1, 0)
    if index >= len(text_line):
        return line, col
    ch = text_line[index]
    # A number token is the whole literal: 1.5e-3 ends after the
    # exponent sign and digits, not at the '-' (which the old
    # alnum/dot/underscore scan stopped at, giving '1.5e').
    if ch.isdigit() or (ch == "." and index + 1 < len(text_line)
                        and text_line[index + 1].isdigit()):
        m = _NUMBER_RE.match(text_line, index)
        if m:
            return line, col + (m.end() - index)
    end = index + 1
    if _is_ident_char(ch):
        while end < len(text_line) and _is_ident_char(text_line[end]):
            end += 1
        # A string prefix is one token with its literal: every
        # prefix the frontend accepts (f/r/b/u/fr/rf/br/rb), so
        # rb"..." and br'...' span the whole literal, not just
        # the two prefix letters.
        if text_line[index:end].lower() in ("f", "r", "b", "u",
                                            "fr", "rf", "br", "rb") \
                and end < len(text_line) \
                and text_line[end] in "\"'":
            if text_line[end:end + 3] == text_line[end] * 3:
                multi = _multiline_string_end(
                    source_text, line, col, end, lines=lines)
                if multi is not None:
                    return multi
            end = _string_end(text_line, end)
    elif ch in "\"'":
        if text_line[index:index + 3] == ch * 3:
            multi = _multiline_string_end(source_text, line, col, index,
                                          lines=lines)
            if multi is not None:
                return multi
        end = _string_end(text_line, index)
    elif ch in "=<>!+-*/%@&|^~":
        while end < len(text_line) \
                and text_line[end] in "=<>!+-*/%@&|^~":
            end += 1
    return line, col + (end - index)


def _span_dict(file, source_text, line, col, end_line=None, end_col=None):
    if end_line is None:
        end_line, end_col = _token_end(source_text, line, col)
    start_byte, start_utf16 = _position(source_text, line, col)
    end_byte, end_utf16 = _position(source_text, end_line, end_col)
    return {
        "file": file,
        "start": {"line": line, "column": col,
                  "byte_offset": start_byte, "utf16_column": start_utf16},
        "end": {"line": end_line, "column": end_col,
                "byte_offset": end_byte, "utf16_column": end_utf16},
    }


def _bracket_stack(source_text):
    """Unclosed bracket stack, ignoring strings and comments."""
    stack = []
    i, n = 0, len(source_text)
    state = None  # None, "#", quote, or triple quote
    while i < n:
        ch = source_text[i]
        if state == "#":
            if ch in "\r\n":
                state = None
            i += 1
            continue
        if state in ("'", '"'):
            if ch == "\\":
                i += 2
                continue
            if ch == state or ch in "\r\n":
                state = None
            i += 1
            continue
        if state in ("'''" , '"""'):
            if ch == "\\":
                i += 2
                continue
            if source_text.startswith(state, i):
                state = None
                i += 3
                continue
            i += 1
            continue
        if ch == "#":
            state = "#"
            i += 1
        elif source_text.startswith("'''", i) \
                or source_text.startswith('"""', i):
            state = source_text[i:i + 3]
            i += 3
        elif ch in "\"'":
            state = ch
            i += 1
        elif ch in "([{":
            stack.append(ch)
            i += 1
        elif ch in ")]}":
            if stack and "([{".index(stack[-1]) == ")]}".index(ch):
                stack.pop()
            else:
                return None  # mismatched closer: not our fix
            i += 1
        else:
            i += 1
    return stack


def _comment_start(text_line):
    """Index of a # comment outside strings on one line, or None."""
    i = 0
    while i < len(text_line):
        ch = text_line[i]
        if ch in "\"'":
            i = _string_end(text_line, i)
            continue
        if ch == "#":
            return i
        i += 1
    return None


def _machine_edits(diag, source_text):
    """Candidate machine-applicable edits, or [] (stay manual).

    Candidates only: onyx.py recompiles the fixed program before
    the fix is labelled ``machine_applicable`` and downgrades it
    to ``manual`` if the fix fails or produces a new error, so a
    family here can never silently ship a broken fix.
    """
    split = _split_lines(source_text)
    lines = [text for text, _term in split]
    line = diag.line
    text_line = ""
    if line is not None and 1 <= line <= len(lines):
        text_line = lines[line - 1]
        if line == 1 and text_line.startswith("\ufeff"):
            # Compiler columns exclude the BOM; edit columns must too.
            text_line = text_line[1:]
    msg = diag.message_en
    if diag.code == "ONX-E0002" and "unterminated string" in msg:
        # The frontend's fix title names the actual quote (single,
        # double, or triple); counting quote parity on the line
        # chose the wrong one when the other quote appeared inside
        # the string, and one quote never closes a triple string.
        m = re.search(r"close the string with ('''|\"\"\"|\"|')",
                      diag.fix_en)
        if not m:
            return []
        quote = m.group(1)
        if len(quote) == 3:
            eof_line = len(lines)
            eof_col = len(lines[-1]) + 1
            if eof_line == 1 and lines[0].startswith("\ufeff"):
                eof_col -= 1
            return [(eof_line, eof_col, eof_line, eof_col, quote)]
        if not line:
            return []
        return [(line, len(text_line) + 1, line,
                 len(text_line) + 1, quote)]
    if diag.code == "ONX-E0002" and "unclosed" in msg:
        m = re.search(r"unclosed '([\(\[\{])'", msg)
        if not m:
            return []
        stack = _bracket_stack(source_text)
        if not stack or m.group(1) not in stack:
            return []
        closers = "".join({"(": ")", "[": "]", "{": "}"}[c]
                          for c in reversed(stack))
        eof_line = len(lines)
        eof_col = len(lines[-1]) + 1
        if eof_line == 1 and lines[0].startswith("\ufeff"):
            eof_col -= 1
        # A closer appended inside a trailing comment (no final
        # newline) closes nothing; put it on its own line.
        if lines[-1] and _comment_start(lines[-1]) is not None:
            closers = "\n" + closers
        return [(eof_line, eof_col, eof_line, eof_col, closers)]
    if diag.code == "ONX-E0001" and "expected ':'" in msg and line:
        col = diag.col or len(text_line) + 1
        comment = _comment_start(text_line)
        if comment is not None and col > comment:
            # Insert before the comment, not inside it.
            col = len(text_line[:comment].rstrip()) + 1
        return [(line, col, line, col, ":")]
    if diag.code == "ONX-E1002" and line:
        m = re.search(r"=\s*(\d+)\s*(?:#.*)?$", text_line)
        if m:
            start = m.start(1) + 1
            return [(line, start, line, start + len(m.group(1)),
                     m.group(1) + ".0")]
        return []
    if diag.code == "ONX-E2004" and line:
        # Identifier class, not [\w...]: a Pc/mark name
        # (b = x\u203fv) gets the same .copy() machine fix a
        # plain name gets, instead of a silent manual downgrade.
        idc = _ident_class(text_line, "\u0600-\u06ff")
        m = re.match(rf"^(\s*(?:return\s+)?{idc}+\s*=\s*|"
                     rf"\s*return\s+)({idc}+)(\s*(?:#.*)?)$",
                     text_line)
        if m:
            end = m.end(2) + 1
            return [(line, end, line, end, ".copy()")]
        return []
    if diag.code == "ONX-E1007" and "read-only parameter" in msg:
        # The exact name, not the display-capped data.name:
        # past LONG_NAME_EXACT_LIMIT the capped form matches
        # no source token and the fix silently downgraded
        # to manual (257-char parameter: manual, 256:
        # machine_applicable).
        name = getattr(diag, "_machine_name", None) \
            or (diag.data.get("name")
                if isinstance(diag.data, dict) else None)
        if name:
            hits = []
            for i, src_line in enumerate(lines, 1):
                if re.match(r"\s*def\s", src_line):
                    # Match the parameter token by its NFKC
                    # form: data.name is normalized, but the
                    # source may spell it fullwidth / with a
                    # long s (def f(\uff44\uff49\uff43\uff54: ...)
                    # for the parameter named dict), and that
                    # spelling gets the same machine fix, not a
                    # silent manual downgrade.
                    idc = _ident_class(src_line, "\u0600-\u06ff")
                    for m in re.finditer(idc + "+", src_line):
                        if unicodedata.normalize(
                                "NFKC", m.group(0)) != name:
                            continue
                        if not re.match(r"\s*:",
                                        src_line[m.end():]):
                            continue
                        before = src_line[:m.start()].rstrip()
                        if not before.endswith("mut"):
                            hits.append((i, m.start() + 1))
            if len(hits) == 1:
                i, col = hits[0]
                return [(i, col, i, col, "mut ")]
        return []
    if diag.code == "ONX-E5003" and "imported twice" in msg and line:
        # Only a line that is solely this import statement may be
        # deleted: ``import helper; import helper`` or an import
        # sharing its line with code would lose the other
        # statement.  A trailing comment is kept, on its own line.
        m = re.match(r"^(\s*(?:from\s+\S+\s+)?import\s+[^;#]+?)"
                     r"\s*(#.*)?$", text_line)
        if m and ";" not in m.group(1):
            comment = m.group(2)
            replacement = (comment + "\n") if comment else ""
            if line == len(lines) and not split[line - 1][1]:
                # Last line with no trailing newline: the edit
                # ends at EOF on that same line, not at a
                # phantom line+1 column 1 that no consumer can
                # locate in the file.
                if comment:
                    replacement = comment
                return [(line, 1, line, len(text_line) + 1,
                         replacement)]
            return [(line, 1, line + 1, 1, replacement)]
        return []
    return []


def truncation_messages(shown, total, at_least):
    """(en, ar) for the ONX-W8003 truncation diagnostic.

    ``shown`` counts real diagnostics displayed, the
    truncation diagnostic itself excluded; ``total`` is
    every diagnostic there is (a lower bound when
    ``at_least``), so dropped is total - shown.  A bound
    hit with nothing yet dropped from the display (the
    unique total fits the cap, but collection stopped
    early -- dedup can shrink a bounded enumeration far
    below the cap) says the list *may* be truncated and
    more may exist, exactly as LSP declares it, instead
    of the empty claim "at least 0 dropped".
    """
    dropped = total - shown
    if at_least and dropped == 0:
        return (
            f"diagnostic list may be truncated: showing "
            f"{shown} diagnostics; diagnostic collection "
            f"may be incomplete, more may exist",
            f"قائمة التشخيصات ممكن تكون اتقصّت: معروض "
            f"{shown} تشخيص؛ جمع التشخيصات ممكن يكون غير مكتمل، "
            f"وممكن يكون فيه أكتر")
    if at_least:
        return (
            f"diagnostic list truncated: showing "
            f"{shown} of at least {total} diagnostics; "
            f"at least {dropped} dropped (diagnostic "
            f"collection may be incomplete)",
            f"قائمة التشخيصات اتقصّت: معروض {shown} من "
            f"{total} تشخيص على الأقل؛ {dropped} على "
            f"الأقل اتحذف من العرض (جمع التشخيصات ممكن "
            f"يكون غير مكتمل)")
    return (
        f"diagnostic list truncated: showing {shown} "
        f"of {total} diagnostics; {dropped} dropped",
        f"قائمة التشخيصات اتقصّت: معروض {shown} من "
        f"{total} تشخيص؛ {dropped} اتحذف من العرض")


def _valid_count(value):
    # Bounded below 2**63: a manufactured count with
    # thousands of digits is corruption, and json.dumps
    # raises on it past Python's int-string limit.
    return isinstance(value, int) \
        and not isinstance(value, bool) \
        and 0 <= value < 2 ** 63


def reconcile_truncation(truncations, real_shown):
    """(dropped, at_least, unknown) for ONX-W8003 notices.

    ``truncations`` are the ONX-W8003 diagnostics beside
    ``real_shown`` real diagnostics.  One valid notice
    reconciles to its own declaration exactly.  A
    structurally corrupt ``data``, a missing/non-integer/
    negative shown or dropped, a shown that contradicts
    the real list, a non-boolean at_least, or several
    notices that disagree make the declaration unknown:
    dropped is then only the largest lower bound the
    declarations' own dropped fields still state and
    at_least is set, so no exact count is invented from
    a corrupt declaration and no two contradictory
    declarations survive (the caller keeps one notice
    carrying this reconciled declaration).  A shown that
    contradicts the real list is discarded as evidence,
    never arithmetic: shown=10**9 beside 49 real
    diagnostics used to imply "at least 999999962
    dropped", a false lower bound manufactured from the
    one field reality already refuted.  Identical
    duplicate notices reconcile to that one declaration,
    still exact.
    """
    dropped = 0
    at_least = False
    unknown = False
    declarations = set()
    for diag in truncations:
        raw_data = getattr(diag, "data", None)
        data = raw_data if isinstance(raw_data, dict) \
            else None
        if data is None:
            unknown = True
            declarations.add(None)
            continue
        shown = data.get("shown")
        dropped_value = data.get("dropped")
        flag = data.get("at_least", False)
        declarations.add(
            (shown if _valid_count(shown) else None,
             dropped_value if _valid_count(dropped_value)
             else None,
             flag if isinstance(flag, bool) else None))
        if not _valid_count(shown) \
                or not _valid_count(dropped_value) \
                or shown != real_shown \
                or not isinstance(flag, bool):
            unknown = True
        if flag:
            at_least = True
        if _valid_count(dropped_value):
            # The dropped field alone is the lower bound.
            # When shown agrees with the real list this is
            # the pair's own total minus shown, unchanged;
            # when shown contradicts the real list, shown
            # is the refuted field and must not raise (or
            # erase) the bound -- see the docstring.
            dropped = max(dropped, dropped_value)
    if len(declarations) > 1:
        unknown = True
    return dropped, bool(at_least or unknown), unknown


def normalize_summary_total(summary_total, shown_counts):
    """A summary_total dict that never claims the impossible.

    ``shown_counts`` are the real diagnostics shown, by
    severity (the truncation notice excluded).  A valid
    supplied total is returned as a copy, untouched in
    value.  A structurally corrupt total (not a dict, a
    missing/non-integer/negative per-severity value, a
    missing or non-boolean ``at_least`` -- the declared
    shape carries the flag always, so ``at_least=0`` or
    ``""`` is corruption, not an exact declaration that
    happens to be falsy) or one contradicting a shown
    severity (a total below what is already shown) is
    repaired to the shown counts as lower bounds and
    declared at_least: the shown diagnostics certainly
    exist, so that much is honest, and no exact total is
    invented.  A corrupt ``shown_counts`` likewise
    degrades to zero lower bounds declared at_least,
    never a raw KeyError.  ``None`` (no truncation claim
    at all) stays ``None``.
    """
    shown = {}
    shown_unknown = not isinstance(shown_counts, dict)
    for key in ("errors", "warnings", "notes"):
        value = shown_counts.get(key) \
            if isinstance(shown_counts, dict) else None
        if _valid_count(value):
            shown[key] = value
        else:
            shown[key] = 0
            shown_unknown = True
    if summary_total is None:
        return None
    if not isinstance(summary_total, dict):
        return dict(shown, at_least=True)
    total = {}
    unknown = shown_unknown
    for key in ("errors", "warnings", "notes"):
        value = summary_total.get(key)
        if _valid_count(value) and value >= shown[key]:
            total[key] = value
        else:
            total[key] = shown[key]
            unknown = True
    flag = summary_total.get("at_least")
    if not isinstance(flag, bool):
        unknown = True
    total["at_least"] = bool(flag or unknown)
    return total


def _valid_position(value):
    return isinstance(value, int) \
        and not isinstance(value, bool) and value >= 1


def _safe_text(text):
    """A string the envelope can always encode as UTF-8:
    lone surrogates (an invalid-UTF-8 filename arrives
    as surrogateescape) become U+FFFD, the same form
    the CLI emitter's _json_safe produces."""
    return re.sub(r"[\ud800-\udfff]", "\ufffd", text)


def _safe_data_value(value, depth=0):
    """(True, cleaned) for a JSON-safe data value, else
    (False, None).  Manufactured corruption only: a set,
    bytes, a non-finite float (json.dumps would emit the
    non-JSON NaN/Infinity tokens), an int past the i64
    range (a several-thousand-digit int raises in dumps),
    a non-string dict key, or nesting past a declared
    depth is not a value the envelope can serialize, so
    the entry carrying it drops instead of crashing the
    emitter or leaving invalid JSON on stdout."""
    if isinstance(value, str):
        return True, _safe_text(value)
    if value is None or isinstance(value, bool):
        return True, value
    if isinstance(value, int):
        return (True, value) \
            if -(2 ** 63) <= value < 2 ** 63 else (False, None)
    if isinstance(value, float):
        return (True, value) if math.isfinite(value) \
            else (False, None)
    if depth >= 20:
        return False, None
    if isinstance(value, (list, tuple)):
        cleaned = []
        for item in value:
            ok, item = _safe_data_value(item, depth + 1)
            if not ok:
                return False, None
            cleaned.append(item)
        return True, cleaned
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if not isinstance(key, str):
                return False, None
            ok, item = _safe_data_value(item, depth + 1)
            if not ok:
                return False, None
            cleaned[_safe_text(key)] = item
        return True, cleaned
    return False, None


def _valid_edits(edits):
    """The cleaned edit list, or None: every edit a
    (line, col, end_line, end_col, replacement) tuple
    with start <= end, the list sorted and
    non-overlapping (design section 3.3 forbids
    overlapping or conflicting edits in one fix; two
    inserts at one point, or an insert on a replaced
    range's boundary, conflict in application order)."""
    if not isinstance(edits, (list, tuple)) or not edits:
        return None
    cleaned = []
    for item in edits:
        if not isinstance(item, (list, tuple)) \
                or len(item) != 5 \
                or not all(_valid_position(v)
                           for v in item[:4]) \
                or not isinstance(item[4], str) \
                or (item[2], item[3]) < (item[0], item[1]):
            return None
        cleaned.append(tuple(item[:4])
                       + (_safe_text(item[4]),))
    for prev, cur in zip(cleaned, cleaned[1:]):
        prev_end = (prev[2], prev[3])
        cur_start = (cur[0], cur[1])
        if prev_end > cur_start or (
                prev_end == cur_start
                and (prev_end == (prev[0], prev[1])
                     or cur_start == (cur[2], cur[3]))):
            return None
    return cleaned


def _safe_diagnostic(diag):
    """A copy of ``diag`` whose fields the envelope can
    always serialize, or ``None`` for a non-Diagnostic.

    Manufactured corruption only (every real diagnostic
    is built by make_diagnostic): an unregistered code
    becomes ONX-E9001 and a retired code its registered
    replacement, severity and category always come from
    the registry (design section 3.2 fixes them there;
    a tampered severity must not reclassify an error as
    a warning in the summary), a non-string or empty
    message/fix falls back to the registry entry, a
    non-position line/column or non-string file becomes
    positionless, corrupt related entries drop, data
    entries the envelope cannot serialize as strict
    JSON drop (see _safe_data_value), and a machine fix
    whose edits do not parse as sorted non-overlapping
    (line, col, end_line, end_col, replacement) tuples
    carrying the declared source_sha256 precondition
    downgrades to manual -- the same downgrade a failed
    verification gets, never a raw exception from
    to_dict and never a machine edit nobody can apply.
    A valid diagnostic copies through unchanged in every
    serialized field; the caller's object is not edited.
    """
    if not isinstance(diag, Diagnostic):
        return None
    code = diag.code if isinstance(diag.code, str) \
        and diag.code in REGISTRY else "ONX-E9001"
    if REGISTRY[code].get("status") == "retired":
        replacement = REGISTRY[code].get("replacement")
        code = replacement if replacement in REGISTRY \
            and REGISTRY[replacement].get("status") \
            != "retired" else "ONX-E9001"
    entry = REGISTRY[code]
    message_en = _safe_text(diag.message_en) \
        if isinstance(diag.message_en, str) \
        and diag.message_en else entry["message"]["en"]
    message_ar = _safe_text(diag.message_ar) \
        if isinstance(diag.message_ar, str) \
        and diag.message_ar else entry["message"]["ar"]
    line = diag.line if _valid_position(diag.line) else None
    col = diag.col if _valid_position(diag.col) else None
    file = _safe_text(diag.file) \
        if isinstance(diag.file, str) else None
    related = []
    if isinstance(diag.related, (list, tuple)):
        for item in diag.related:
            if not isinstance(item, (list, tuple)) \
                    or len(item) not in (4, 5):
                continue
            r_line, r_col, label_en, label_ar = item[:4]
            r_file = item[4] if len(item) == 5 else None
            if _valid_position(r_line) \
                    and _valid_position(r_col) \
                    and isinstance(label_en, str) \
                    and isinstance(label_ar, str) \
                    and (r_file is None
                         or isinstance(r_file, str)):
                # A 4-tuple stays a 4-tuple: to_dict reads
                # its missing file as the primary span's
                # file, which a padded None would erase.
                related.append(
                    (r_line, r_col, _safe_text(label_en),
                     _safe_text(label_ar))
                    if len(item) == 4 else
                    (r_line, r_col, _safe_text(label_en),
                     _safe_text(label_ar),
                     _safe_text(r_file)
                     if isinstance(r_file, str) else None))
    data = {}
    if isinstance(diag.data, dict):
        for key, value in diag.data.items():
            if not isinstance(key, str):
                continue
            ok, value = _safe_data_value(value)
            if ok:
                data[_safe_text(key)] = value
    safe = Diagnostic(
        code, message_en, message_ar, line=line, col=col,
        file=file, data=data,
        fix_en=_safe_text(diag.fix_en)
        if isinstance(diag.fix_en, str) and diag.fix_en
        else None,
        fix_ar=_safe_text(diag.fix_ar)
        if isinstance(diag.fix_ar, str) and diag.fix_ar
        else None,
        related=related)
    edits = _valid_edits(diag.edits) \
        if diag.fix_kind == "machine_applicable" else None
    sha = diag.source_sha256
    if edits is not None and isinstance(sha, str) \
            and re.fullmatch(r"[0-9a-f]{64}", sha):
        safe.fix_kind = "machine_applicable"
        safe.edits = edits
        safe.source_sha256 = sha
    return safe


def envelope(command, tool_version, diagnostics, ok, contracts=None,
             checks_skipped=None, output=None, sources=None,
             skipped_nested=None, summary_total=None):
    """The section-3.1 JSON envelope as a dict.

    ``sources`` maps display file -> source text for span offsets.
    Ordering is deterministic: file, start position, code.
    One invariant: ``contracts`` absent always names the
    reason in ``checks_skipped`` (``["contracts"]`` at
    least), for every command including --help/--version
    and usage errors; ``onx check`` also names
    ``embedded_tests`` there always, and ``nested_projects``
    whenever a directory check skipped nested projects.
    ``machine_fix_verification`` is named there whenever a
    candidate machine fix was downgraded to manual without
    verification (other errors remain in its entry, or the
    declared per-envelope verification budget ran out).
    ``skipped_nested`` is always present in a check
    envelope (``{"total", "shown", "truncated",
    "incomplete"}``, total 0 when none were skipped): the
    shown paths under the declared announcement caps and
    the total always named, exactly as the text summary
    declares the same skip.  ``incomplete`` (with
    ``truncated`` set and ``nested_projects`` in
    ``checks_skipped``) means the walk never enumerated
    the whole tree -- a declared cap, an unreadable
    directory, or the root package gate failing first --
    so ``total`` is a lower bound, not an exact count.
    ``summary.errors``/``warnings``/``notes`` count the
    diagnostics shown in this envelope (the ONX-W8003
    truncation warning included in ``warnings``), exactly
    as the text summary counts them.  When the list was
    truncated the caller passes ``summary_total``
    (``{"errors", "warnings", "notes", "at_least"}``) and
    the summary gains ``truncated: true``, ``at_least``
    and ``total``: the real diagnostics before the cap,
    by severity, the truncation notice itself excluded,
    so ``sum(total.values())`` is ONX-W8003's
    shown + dropped.  ``at_least`` true means every
    total is a lower bound, never an exact count (a
    collection bound was hit, or the fallback below
    could not know the dropped severities).  No
    ``truncated`` field means nothing was truncated and
    the shown counts are the totals -- a consumer
    reading ``summary`` alone
    never mistakes the shown count for a smaller total.
    Defensive fallback: an envelope carrying ONX-W8003
    never leaves without ``truncated``/``total``, even
    if a caller forgot ``summary_total``.  The dropped
    diagnostics' severities are then unknowable, so no
    allocation is invented: ``total`` carries the shown
    real diagnostics by severity as lower bounds with
    ``at_least`` true (its sum may trail W8003's
    shown + dropped, which stays the count of record).
    A caller-supplied total beside a W8003 that already
    declares a lower bound, or whose sum contradicts
    W8003's shown + dropped, likewise never reads as
    exact in the summary; a structurally corrupt total
    or one contradicting a shown severity is repaired
    to shown lower bounds (see normalize_summary_total),
    never a raw exception and never exact.  Several
    W8003 notices collapse to the one declared notice
    carrying the reconciled declaration (see
    reconcile_truncation), so two contradictory
    truncation declarations never leave together; the
    one kept notice always leaves reconciled whole --
    message, data and warning severity rewritten from
    its declaration -- so a single notice with valid
    data but a tampered message or severity cannot
    declare "nothing dropped" beside dropped counts.
    The envelope has no cap of its own, by design: it
    emits every diagnostic it is handed (the one W8003
    collapse above aside), so the bound is the caller's
    -- ``onx check`` caps at 50 including the notice
    before calling, and a caller handing over 500
    diagnostics gets 500, counted exactly.  Capping
    here would silently truncate commands whose
    declared output is not the check cap.  Structurally
    corrupt internal inputs (a non-list diagnostics, a
    non-Diagnostic item, corrupt fields, sources,
    checks_skipped or skipped_nested) degrade declared,
    never a raw exception: corrupt items drop and the
    summary declares at_least lower bounds instead of
    an exact-looking clean list (see _safe_diagnostic).
    The same holds for the envelope's own fields: a
    non-string command/tool_version degrades to "",
    a non-boolean ok to False (fail closed, never a
    truthy string claiming success), a non-string
    output drops, checks_skipped deduplicates, and a
    contracts value that is not exactly the declared
    {proven, unproven, broken} counts omits contracts
    and declares "contracts" in checks_skipped instead
    of emitting a corrupt shape or a NaN token.
    """
    command = _safe_text(command) \
        if isinstance(command, str) else ""
    tool_version = _safe_text(tool_version) \
        if isinstance(tool_version, str) else ""
    if not isinstance(ok, bool):
        ok = False
    output = _safe_text(output) \
        if isinstance(output, str) else None
    if isinstance(checks_skipped, str):
        checks_skipped = [_safe_text(checks_skipped)]
    elif isinstance(checks_skipped, (list, tuple)):
        checks_skipped = list(dict.fromkeys(
            _safe_text(item) for item in checks_skipped
            if isinstance(item, str)))
    else:
        checks_skipped = []
    contracts_corrupt = False
    if contracts is not None:
        if isinstance(contracts, dict) and all(
                _valid_count(contracts.get(key))
                for key in ("proven", "unproven", "broken")):
            contracts = {key: contracts[key] for key in
                         ("proven", "unproven", "broken")}
        else:
            contracts = None
            contracts_corrupt = True
    if contracts is None and "contracts" not in checks_skipped \
            and (contracts_corrupt or not checks_skipped):
        # A corrupt contracts value omits and declares
        # its reason even beside a caller's own list
        # (check's embedded_tests); a merely absent one
        # beside a caller's declared list stays as
        # declared, and a valid contracts beside a
        # "contracts" entry stays too (check's
        # partial-verification form).
        checks_skipped = ["contracts"] + checks_skipped
    if not isinstance(sources, dict):
        sources = {}
    else:
        sources = {name: text
                   for name, text in sources.items()
                   if isinstance(name, str)
                   and isinstance(text, str)}
    corrupt_items = not isinstance(diagnostics, (list, tuple))
    safe_diagnostics = []
    if not corrupt_items:
        for diag in diagnostics:
            safe = _safe_diagnostic(diag)
            if safe is None:
                corrupt_items = True
            else:
                safe_diagnostics.append(safe)
    ordered = sorted(safe_diagnostics,
                     key=lambda d: d.sort_key())
    truncations = [diag for diag in ordered
                   if diag.code == "ONX-W8003"]
    real = [diag for diag in ordered
            if diag.code != "ONX-W8003"]
    shown_counts = {"errors": 0, "warnings": 0, "notes": 0}
    for diag in real:
        shown_counts[{"error": "errors",
                      "warning": "warnings"}.get(
                          diag.severity, "notes")] += 1
    # The summary counts what this envelope shows: the
    # real diagnostics plus the one truncation notice
    # (several manufactured notices collapse to one
    # below, so they count once here too).
    summary = dict(shown_counts)
    if truncations:
        summary["warnings"] += 1
    dropped = 0
    w8003_at_least = False
    if truncations:
        # An unknown declaration already folds into
        # w8003_at_least (see reconcile_truncation).
        dropped, w8003_at_least, _unknown = \
            reconcile_truncation(truncations, len(real))
        if summary_total is None:
            # Shown real diagnostics by severity, the
            # truncation notice excluded: honest lower
            # bounds when anything was dropped (see the
            # docstring); exact only when W8003 itself
            # declares nothing dropped and no bound.
            summary_total = dict(
                shown_counts,
                at_least=bool(w8003_at_least or dropped > 0))
    if corrupt_items and summary_total is None:
        # A corrupt item dropped above: the shown counts
        # are lower bounds, declared -- never an exact
        # clean summary over a list that lost a member.
        summary_total = dict(shown_counts, at_least=True)
    if summary_total is not None:
        summary_total = normalize_summary_total(
            summary_total, shown_counts)
        if corrupt_items:
            summary_total = dict(
                summary_total, at_least=True)
        if truncations and (
                w8003_at_least
                or sum(summary_total[key] for key in
                       ("errors", "warnings", "notes"))
                != len(real) + dropped):
            # Never let the summary claim exact totals
            # beside a W8003 that declared a lower bound,
            # or totals whose sum contradicts its
            # shown + dropped either way.  (A sum trailing
            # shown + dropped is the documented fallback:
            # the per-severity totals stay lower bounds
            # while W8003 keeps its own count.)
            summary_total = dict(
                summary_total, at_least=True)
    if summary_total is not None:
        summary["truncated"] = True
        summary["at_least"] = bool(
            summary_total.get("at_least", False))
        summary["total"] = {
            "errors": summary_total["errors"],
            "warnings": summary_total["warnings"],
            "notes": summary_total["notes"],
        }
    shown_diagnostics = []
    truncation_shown = False
    for diag in ordered:
        if diag.code == "ONX-W8003":
            if truncation_shown:
                # One truncation notice, never two
                # declarations (see reconcile_truncation).
                continue
            truncation_shown = True
        item = diag.to_dict(sources.get(diag.file), sources)
        if diag.code == "ONX-W8003":
            # The kept notice carries the reconciled
            # declaration whole -- message, data, severity
            # and category rewritten from it -- not a
            # corrupt, contradicted or merely tampered
            # one; a valid notice rewrites to itself, and
            # the caller's diagnostic is not edited.
            en, ar = truncation_messages(
                len(real), len(real) + dropped,
                w8003_at_least)
            item["severity"] = "warning"
            item["category"] = REGISTRY["ONX-W8003"][
                "category"]
            # The notice has no span by declaration, and
            # its fix is the registry's: a tampered span
            # or fix title does not survive either.
            item["span"] = None
            item["fix"] = {
                "kind": "manual",
                "title": dict(
                    REGISTRY["ONX-W8003"]["fix"]),
                "edits": []}
            item["message"] = {"en": en, "ar": ar}
            # detail is reconciled when present, never
            # added where the declaration carried none
            # (the guard-rewritten sink notice carries
            # shown/dropped alone until the CLI emitter
            # stamps detail from the message).
            item["data"] = {}
            if isinstance(diag.data, dict) \
                    and "detail" in diag.data:
                item["data"]["detail"] = en
            item["data"]["shown"] = len(real)
            item["data"]["dropped"] = dropped
            if w8003_at_least:
                item["data"]["at_least"] = True
        shown_diagnostics.append(item)
    doc = {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "onx", "version": tool_version},
        "command": command,
        "ok": ok,
        "diagnostics": shown_diagnostics,
        "summary": summary,
        "checks_skipped": list(checks_skipped),
    }
    if contracts is not None:
        doc["contracts"] = contracts
    if skipped_nested is not None:
        # A corrupt skipped_nested degrades to a declared
        # incomplete lower bound, never a raw KeyError or
        # a shown string exploded into characters.
        if isinstance(skipped_nested, dict):
            shown_nested = skipped_nested.get("shown")
            shown_valid = isinstance(
                shown_nested, (list, tuple)) and all(
                    isinstance(item, str)
                    for item in shown_nested)
            shown_nested = [_safe_text(item)
                            for item in shown_nested] \
                if shown_valid else []
            total_nested = skipped_nested.get("total")
            total_valid = _valid_count(total_nested) \
                and total_nested >= len(shown_nested)
            if not total_valid:
                total_nested = len(shown_nested)
            truncated_nested = skipped_nested.get(
                "truncated")
            incomplete_nested = skipped_nested.get(
                "incomplete", False)
            corrupt_nested = not (
                shown_valid and total_valid
                and isinstance(truncated_nested, bool)
                and isinstance(incomplete_nested, bool))
            doc["skipped_nested"] = {
                "total": total_nested,
                "shown": shown_nested,
                "truncated": bool(truncated_nested)
                or corrupt_nested,
                "incomplete": bool(incomplete_nested)
                or corrupt_nested,
            }
        else:
            doc["skipped_nested"] = {
                "total": 0, "shown": [],
                "truncated": True, "incomplete": True,
            }
    if output is not None:
        doc["output"] = output
    return doc
