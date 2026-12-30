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
import functools
import hashlib
import json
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
    ("ONX-W8003", r"diagnostic list truncated"),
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
    ("ONX-E5004", r"ambiguous import|dotted imports|only plain local imports|"
                  r"from module import \*|import goes at the top level|"
                  r"may only contain def/struct/enum|has a ui block; imported|"
                  r"cannot be a module name|is not a regular file.*import|"
                  r"cannot be used as a value; use .* for its definitions|"
                  r"undeclared package import|shadows the stdlib|"
                  r"cannot define main|is a main module inside package|"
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
    ("ONX-E1001", r"type mismatch|must be int|must be str|must be bool|"
                  r"expected .*, got|is already .*, cannot"),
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
_COMPILED = [(code, re.compile(pat, re.IGNORECASE)) for code, pat in _RULES]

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
    for code, pattern in _COMPILED:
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
    # captured content is unescaped back to the exact name --
    # however long it is, and whatever quotes, backslashes or
    # " / " + Arabic it contains.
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
                # name in these templates, however long it is.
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
        # No length cap: a name over 80 chars (a long test or
        # identifier name) used to fall out of data.name
        # silently here.  The first quoted token is the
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
                 scrub_paths=None):
        entry = REGISTRY[code]
        self.code = code
        self.severity = entry["severity"]
        self.category = entry["category"]
        self.message_en = message_en
        self.message_ar = message_ar
        self.line = line
        self.col = col
        self.file = file
        self.data = data or {}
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
            source_bytes = source_text.encode("utf-8")
        self.source_sha256 = hashlib.sha256(source_bytes).hexdigest()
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
        data = dict(self.data)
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
    return Diagnostic(
        code, message_en, message_ar, line=line, col=col, file=file,
        data=_extract_data(code, message_en, data),
        fix_en=fix_en, fix_ar=fix_ar, related=related,
        scrub_paths=scrub_paths)


def _split_lines(source_text):
    """[(line_text, terminator)] splitting on LF, CRLF, or CR.

    The compiler normalizes all three to LF, so line/column agree
    across them; byte offsets must still count the terminator
    actually on disk (a CR-only file's line 2 does not start after
    a phantom LF).  A trailing terminator yields a final empty
    line, matching split("\n") behaviour for LF files.
    """
    # Regex scan (C speed), same result as the old character
    # loop: splitting a multi-megabyte file once per diagnostic
    # was the LSP server's quadratic blowup, and even once per
    # batch the character loop cost real time on large files.
    lines = []
    start = 0
    for match in re.finditer(r"\r\n|\r|\n", source_text):
        lines.append((source_text[start:match.start()],
                      match.group()))
        start = match.end()
    lines.append((source_text[start:], ""))
    return lines


def _byte_len(text):
    """UTF-8 byte length; surrogateescape chars count one byte.

    Source text for a file that is not valid UTF-8 is decoded
    with surrogateescape, so each undecodable byte is one
    character here and byte offsets stay exact instead of
    inflating by the replacement character's three bytes.
    """
    return len(text.encode("utf-8", "surrogateescape"))


def _position(source_text, line, col):
    """(byte_offset, utf16_column) for a 1-based line/column.

    Columns count Unicode scalars from the first real character
    (a leading BOM does not count, matching compiler columns).
    """
    if source_text is None:
        return 0, col
    lines = _split_lines(source_text)
    if line < 1 or line > len(lines):
        # Past the end: offset of EOF, column as given.
        return _byte_len(source_text), col
    text_line = lines[line - 1][0]
    start = 0
    if line == 1 and text_line.startswith("\ufeff"):
        start = 1
    index = start + max(col - 1, 0)
    index = min(index, len(text_line))
    byte_offset = sum(_byte_len(t) + _byte_len(term)
                      for t, term in lines[:line - 1])
    byte_offset += _byte_len(text_line[:index])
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
    if lines is None:
        lines = _split_lines(source_text)
    text_line = lines[line - 1][0]
    quote = text_line[quote_index]
    # Absolute index of the opening quote in the whole source.
    absolute = sum(len(t) + len(term) for t, term in lines[:line - 1]) \
        + quote_index
    i = absolute + 3
    while i < len(source_text):
        if source_text[i] == "\\":
            i += 2
            continue
        if source_text.startswith(quote * 3, i):
            end_abs = i + 3
            pos = 0
            for n, (text, term) in enumerate(lines, 1):
                line_end = pos + len(text)
                if end_abs <= line_end:
                    bom = 1 if n == 1 and text.startswith("\ufeff") \
                        else 0
                    return n, end_abs - pos - bom + 1
                pos = line_end + len(term)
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
        name = diag.data.get("name")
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


def envelope(command, tool_version, diagnostics, ok, contracts=None,
             checks_skipped=None, output=None, sources=None):
    """The section-3.1 JSON envelope as a dict.

    ``sources`` maps display file -> source text for span offsets.
    Ordering is deterministic: file, start position, code.
    One invariant: ``contracts`` present means the verifier ran
    and ``checks_skipped`` is empty; ``contracts`` absent always
    names the reason there (``["contracts"]``), for every
    command including --help/--version and usage errors.
    """
    if contracts is None and not checks_skipped:
        checks_skipped = ["contracts"]
    sources = sources or {}
    ordered = sorted(diagnostics, key=lambda d: d.sort_key())
    summary = {"errors": 0, "warnings": 0, "notes": 0}
    for diag in ordered:
        if diag.severity == "error":
            summary["errors"] += 1
        elif diag.severity == "warning":
            summary["warnings"] += 1
        else:
            summary["notes"] += 1
    doc = {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "onx", "version": tool_version},
        "command": command,
        "ok": ok,
        "diagnostics": [d.to_dict(sources.get(d.file), sources)
                        for d in ordered],
        "summary": summary,
        "checks_skipped": list(checks_skipped or []),
    }
    if contracts is not None:
        doc["contracts"] = contracts
    if output is not None:
        doc["output"] = output
    return doc
