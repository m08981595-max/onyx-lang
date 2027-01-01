#!/usr/bin/env python3
"""ONYX frontend: lexer, parser and IR (milestone 1).

The compiler reads ONYX itself here — no Python `ast` module anywhere in
the compiler. The grammar reference is GRAMMAR.md. The IR node shapes are
the ones the type checker / Rust and JavaScript code generators consume;
unsupported Python-like constructs still parse into named IR nodes so the
checker can reject them explicitly with an ONYX line instead of the
parser crashing or silently accepting them.

Syntax errors carry line, column and a suggested fix (English/Arabic).
"""
import re
import sys
import unicodedata

import diagnostics

MAX_DEPTH = 220
MAX_INT_DIGITS = 4300
# The recursive-descent parser uses ~16 Python frames per expression
# nesting level, so the MAX_DEPTH guard needs a recursion limit well
# above the default 1000 or deep input would die with RecursionError
# (no line/column) before the guard can reject it explicitly.
if sys.getrecursionlimit() < 12000:
    sys.setrecursionlimit(12000)


class FrontendSyntaxError(Exception):
    def __init__(self, message, line, col, fix_en, fix_ar):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col
        self.fix_en = fix_en
        self.fix_ar = fix_ar
        # Milestone 5.0: every syntax rejection is one structured
        # Diagnostic with a stable registry code.
        self.diagnostic = diagnostics.make_diagnostic(
            message, line=line, col=col, fix_en=fix_en,
            fix_ar=fix_ar, hint="syntax")

    def __str__(self):
        return (f"syntax error: {self.message} (column {self.col}); "
                f"fix: {self.fix_en} / إصلاح: {self.fix_ar}")


def _syntax(message, line, col, fix_en="check the syntax near here",
            fix_ar="راجع الصياغة قرب الموضع ده"):
    return FrontendSyntaxError(message, line, col, fix_en, fix_ar)


# ---------------------------------------------------------------------------
# IR nodes
# ---------------------------------------------------------------------------
class Node:
    _fields = ()

    def __init__(self, **kw):
        values = self.__dict__
        values["lineno"] = kw.pop("lineno", 1)
        values["col_offset"] = kw.pop("col_offset", 0)
        for field in self._fields:
            values[field] = kw.pop(field, None)
        if kw:
            raise TypeError(f"{type(self).__name__} got unexpected {sorted(kw)}")

    def __repr__(self):
        inner = ", ".join(f"{f}={getattr(self, f)!r}" for f in self._fields)
        return f"{type(self).__name__}({inner})"


def _node(name, fields):
    return type(name, (Node,), {"_fields": tuple(fields)})


Module = _node("Module", ["body"])
FunctionDef = _node("FunctionDef",
                    ["name", "args", "body", "decorator_list", "returns"])
AsyncFunctionDef = _node("AsyncFunctionDef",
                         ["name", "args", "body", "decorator_list", "returns"])
ClassDef = _node("ClassDef",
                 ["name", "bases", "keywords", "body", "decorator_list"])
arguments = _node("arguments", ["posonlyargs", "args", "vararg", "kwonlyargs",
                                "kw_defaults", "kwarg", "defaults"])
arg = _node("arg", ["arg", "annotation"])
Return = _node("Return", ["value"])
Delete = _node("Delete", ["targets"])
Assign = _node("Assign", ["targets", "value"])
AugAssign = _node("AugAssign", ["target", "op", "value"])
AnnAssign = _node("AnnAssign", ["target", "annotation", "value", "simple"])
For = _node("For", ["target", "iter", "body", "orelse"])
AsyncFor = _node("AsyncFor", ["target", "iter", "body", "orelse"])
While = _node("While", ["test", "body", "orelse"])
If = _node("If", ["test", "body", "orelse"])
With = _node("With", ["items", "body"])
AsyncWith = _node("AsyncWith", ["items", "body"])
Match = _node("Match", ["subject", "body"])
MatchCase = _node("MatchCase", ["pattern", "body"])
StructDef = _node("StructDef", ["name", "body"])
EnumDef = _node("EnumDef", ["name", "body"])
alias = _node("alias", ["name", "asname"])
Raise = _node("Raise", ["exc", "cause"])
Try = _node("Try", ["body", "handlers", "orelse", "finalbody"])
ExceptHandler = _node("ExceptHandler", ["type", "name", "body"])
withitem = _node("withitem", ["context_expr", "optional_vars"])
Assert = _node("Assert", ["test", "msg"])
Import = _node("Import", ["names"])
ImportFrom = _node("ImportFrom", ["module", "names", "level"])
Global = _node("Global", ["names"])
Nonlocal = _node("Nonlocal", ["names"])
Expr = _node("Expr", ["value"])
Pass = _node("Pass", [])
Break = _node("Break", [])
Continue = _node("Continue", [])

BoolOp = _node("BoolOp", ["op", "values"])
NamedExpr = _node("NamedExpr", ["target", "value"])
BinOp = _node("BinOp", ["left", "op", "right"])
UnaryOp = _node("UnaryOp", ["op", "operand"])
Lambda = _node("Lambda", ["args", "body"])
IfExp = _node("IfExp", ["test", "body", "orelse"])
Dict = _node("Dict", ["keys", "values"])
Set = _node("Set", ["elts"])
ListComp = _node("ListComp", ["elt", "generators"])
SetComp = _node("SetComp", ["elt", "generators"])
DictComp = _node("DictComp", ["key", "value", "generators"])
GeneratorExp = _node("GeneratorExp", ["elt", "generators"])
comprehension = _node("comprehension", ["target", "iter", "ifs", "is_async"])
Await = _node("Await", ["value"])
Yield = _node("Yield", ["value"])
YieldFrom = _node("YieldFrom", ["value"])
Compare = _node("Compare", ["left", "ops", "comparators"])
Call = _node("Call", ["func", "args", "keywords"])
keyword = _node("keyword", ["arg", "value"])
FormattedValue = _node("FormattedValue", ["value", "conversion", "format_spec"])
JoinedStr = _node("JoinedStr", ["values"])
Constant = _node("Constant", ["value"])
Attribute = _node("Attribute", ["value", "attr", "ctx"])
Subscript = _node("Subscript", ["value", "slice", "ctx"])
Starred = _node("Starred", ["value", "ctx"])
# ONYX error propagation: expr? unwraps ok(v) to v and returns
# err(e) from the current function (decision 5; see SPEC.md).
Propagate = _node("Propagate", ["value"])
Name = _node("Name", ["id", "ctx"])
List = _node("List", ["elts", "ctx"])
Tuple = _node("Tuple", ["elts", "ctx"])
Slice = _node("Slice", ["lower", "upper", "step"])


class _Op(Node):
    _fields = ()


def _op(name):
    return type(name, (_Op,), {})


Load, Store, Del = _op("Load"), _op("Store"), _op("Del")
And, Or = _op("And"), _op("Or")
Add, Sub, Mult, MatMult, Div, Mod, Pow = (
    _op("Add"), _op("Sub"), _op("Mult"), _op("MatMult"), _op("Div"),
    _op("Mod"), _op("Pow"))
LShift, RShift, BitOr, BitXor, BitAnd, FloorDiv = (
    _op("LShift"), _op("RShift"), _op("BitOr"), _op("BitXor"),
    _op("BitAnd"), _op("FloorDiv"))
Invert, Not, UAdd, USub = _op("Invert"), _op("Not"), _op("UAdd"), _op("USub")
Eq, NotEq, Lt, LtE, Gt, GtE, Is, IsNot, In, NotIn = (
    _op("Eq"), _op("NotEq"), _op("Lt"), _op("LtE"), _op("Gt"), _op("GtE"),
    _op("Is"), _op("IsNot"), _op("In"), _op("NotIn"))

# Binary-operator tables per precedence level, built
# once instead of per expression (run 94 margin).
_BITOR_OPS = {"|": BitOr}
_BITXOR_OPS = {"^": BitXor}
_BITAND_OPS = {"&": BitAnd}
_SHIFT_OPS = {"<<": LShift, ">>": RShift}
_ARITH_OPS = {"+": Add, "-": Sub}
_TERM_OPS = {"*": Mult, "@": MatMult, "/": Div,
             "//": FloorDiv, "%": Mod}


def iter_child_nodes(node):
    """Child nodes in field/list order, as a list.

    Every caller iterates the whole sequence (often
    list()ing it first); returning the list directly
    drops the generator round-trip from the compiler's
    hottest traversals (run 94 check_timing margin)."""
    children = []
    for field in node._fields:
        value = getattr(node, field, None)
        if isinstance(value, Node):
            children.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, Node):
                    children.append(item)
    return children


def walk(node):
    """Iterative preorder walk (deep trees must not crash the compiler).

    Children are collected inline (same field/list order
    as iter_child_nodes, pushed reversed so they pop in
    order): walk is the compiler's hottest traversal --
    collect-mode snapshots and sign analysis walk every
    statement subtree -- and the generator + list +
    reversed round-trip taxed every check (run 94
    check_timing margin)."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        children = []
        for field in current._fields:
            value = getattr(current, field, None)
            if isinstance(value, Node):
                children.append(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, Node):
                        children.append(item)
        stack.extend(reversed(children))


# ---------------------------------------------------------------------------
# Unparse (contract condition text when written as a call, diagnostics)
# ---------------------------------------------------------------------------
_BIN_SYM = {Add: "+", Sub: "-", Mult: "*", MatMult: "@", Div: "/",
            FloorDiv: "//", Mod: "%", Pow: "**", LShift: "<<", RShift: ">>",
            BitOr: "|", BitXor: "^", BitAnd: "&"}
_CMP_SYM = {Eq: "==", NotEq: "!=", Lt: "<", LtE: "<=", Gt: ">", GtE: ">=",
            Is: "is", IsNot: "is not", In: "in", NotIn: "not in"}


def unparse(node):
    if isinstance(node, Constant):
        return repr(node.value)
    if isinstance(node, Name):
        return node.id
    if isinstance(node, BinOp):
        return (f"({unparse(node.left)} {_BIN_SYM.get(type(node.op), '?')} "
                f"{unparse(node.right)})")
    if isinstance(node, UnaryOp):
        sym = {USub: "-", UAdd: "+", Invert: "~", Not: "not "}.get(
            type(node.op), "?")
        return f"({sym}{unparse(node.operand)})"
    if isinstance(node, BoolOp):
        joiner = " and " if isinstance(node.op, And) else " or "
        return "(" + joiner.join(unparse(v) for v in node.values) + ")"
    if isinstance(node, Compare):
        parts = [unparse(node.left)]
        for op, comp in zip(node.ops, node.comparators):
            parts.append(_CMP_SYM.get(type(op), "?"))
            parts.append(unparse(comp))
        return "(" + " ".join(parts) + ")"
    if isinstance(node, Call):
        args = [unparse(a) for a in node.args]
        args += [f"{k.arg}={unparse(k.value)}" if k.arg
                 else f"**{unparse(k.value)}" for k in node.keywords]
        return f"{unparse(node.func)}({', '.join(args)})"
    if isinstance(node, Attribute):
        return f"{unparse(node.value)}.{node.attr}"
    if isinstance(node, Subscript):
        return f"{unparse(node.value)}[{unparse(node.slice)}]"
    if isinstance(node, Dict):
        parts = []
        for k, v in zip(node.keys, node.values):
            parts.append(("**" + unparse(v)) if k is None
                         else f"{unparse(k)}: {unparse(v)}")
        return "{" + ", ".join(parts) + "}"
    if isinstance(node, List):
        return "[" + ", ".join(unparse(e) for e in node.elts) + "]"
    if isinstance(node, Tuple):
        return "(" + ", ".join(unparse(e) for e in node.elts) + ")"
    if isinstance(node, IfExp):
        return (f"({unparse(node.body)} if {unparse(node.test)} "
                f"else {unparse(node.orelse)})")
    if isinstance(node, JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, Constant):
                parts.append(str(v.value).replace("{", "{{").replace("}", "}}"))
            else:
                parts.append("{" + unparse(v.value) + "}")
        return 'f"' + "".join(parts) + '"'
    if isinstance(node, Starred):
        return "*" + unparse(node.value)
    if isinstance(node, Propagate):
        return f"({unparse(node.value)})?"
    if isinstance(node, Slice):
        lo = unparse(node.lower) if node.lower else ""
        hi = unparse(node.upper) if node.upper else ""
        return f"{lo}:{hi}"
    return type(node).__name__


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------
KEYWORDS = {
    "False", "None", "True", "and", "as", "assert", "async", "await",
    "break", "class", "continue", "def", "del", "elif", "else", "except",
    "finally", "for", "from", "global", "if", "import", "in", "is",
    "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try",
    "while", "with", "yield",
}
_OPERATORS = [
    "**=", "//=", "<<=", ">>=", "...", "->", ":=", "==", "!=", "<=", ">=",
    "+=", "-=", "*=", "/=", "%=", "@=", "&=", "|=", "^=", "**", "//",
    "<<", ">>", "+", "-", "*", "/", "%", "@", "&", "|", "^", "~", "<",
    ">", "=", "(", ")", "[", "]", "{", "}", ",", ":", ";", ".", "?",
]
_STRING_PREFIXES = {"", "f", "r", "b", "u", "fr", "rf", "br", "rb"}
# Operators grouped by first character, order preserved
# within each group: the lexer only ever tries the
# candidates that can match at this position instead of
# startswith-ing the whole table per operator token
# (run 94 check_timing margin).  Matching is unchanged:
# a startswith hit must share the first character, and
# longest-first order inside the group is the table's.
_OPERATORS_BY_FIRST = {}
for _op_text in _OPERATORS:
    _OPERATORS_BY_FIRST.setdefault(
        _op_text[0], []).append(_op_text)
del _op_text
# A plain ASCII name is already XID and NFKC-stable, so
# scan/normalize can take it in one C-level match; any
# other spelling falls through to the exact checks.
_ASCII_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Token:
    __slots__ = ("kind", "value", "line", "col", "start", "end")

    def __init__(self, kind, value, line, col, start, end):
        self.kind = kind      # NAME NUMBER STRING OP NEWLINE INDENT DEDENT END
        self.value = value
        self.line = line
        self.col = col        # 1-based column
        self.start = start    # offset in source
        self.end = end

    def __repr__(self):
        return f"Token({self.kind}, {self.value!r}, {self.line}:{self.col})"


# Other_ID_Start / Other_ID_Continue (Unicode Annex #31): CPython accepts
# these in identifiers on top of XID, but they are not XID_Start /
# XID_Continue, so ONYX rejects them explicitly instead of emitting a
# name the Rust/JS backends were never promised to accept. ZWNJ/ZWJ are
# likewise not XID_Continue (CPython rejects them in source too).
_OTHER_ID_START = {"\u2118", "\u212e"}
_OTHER_ID_CONTINUE = (
    {"\u00b7", "\u0387", "\u19da", "\u200c", "\u200d"}
    | {chr(c) for c in range(0x1369, 0x1372)})


def _is_xid_start(ch):
    # CPython's str.isidentifier() is XID plus the Other_ID exceptions
    # above; removing those exceptions leaves XID_Start (plus "_").
    if ch.isascii():
        return ch == "_" or ch.isalpha()
    return ch not in _OTHER_ID_START and ch.isidentifier()


def _is_xid_continue(ch):
    if ch.isascii():
        return ch == "_" or ch.isalnum()
    return ch not in _OTHER_ID_CONTINUE \
        and ("x" + ch).isidentifier()


def _is_name_start(ch):
    # Candidate name starts are deliberately a little wider than XID
    # (e.g. Other_ID_Start) so the lexer can reject the whole name with
    # a clear XID message instead of a bare "unexpected character".
    if ch.isascii():
        return ch == "_" or ch.isalpha()
    return ch.isalpha() or ch.isidentifier()


def _is_name_char(ch):
    if ch.isascii():
        return ch == "_" or ch.isalnum()
    return (ch.isalnum() or ch in _OTHER_ID_CONTINUE
            or ch in _OTHER_ID_START
            or unicodedata.category(ch) in ("Mn", "Mc", "Me", "Pc"))


def _is_ascii_digit(ch):
    return "0" <= ch <= "9"


def _line_col_at(text, index, line, col):
    """(line, col) of text[index], given (line, col) of text[0]."""
    before = text[:index]
    newlines = before.count("\n")
    if not newlines:
        return line, col + index
    return line + newlines, index - before.rfind("\n")


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
            "v": "\v", "a": "\a", "\\": "\\", "'": "'", '"': '"'}


def _decode_escapes(raw, line, col, bytes_mode=False):
    """Python string escape semantics for the content between quotes.

    (line, col) is the position of raw[0] (just inside the quotes), so
    escape errors point at the backslash in the original source even
    inside a triple-quoted string spanning lines."""
    def err_at(index, message, fix_en, fix_ar):
        err_line, err_col = _line_col_at(raw, index, line, col)
        return _syntax(message, err_line, err_col, fix_en, fix_ar)
    out = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            out.append("\\")
            break
        nxt = raw[i + 1]
        if nxt == "\n":
            i += 2
            continue
        if nxt == "\r":
            i += 3 if raw[i + 2:i + 3] == "\n" else 2
            continue
        if nxt in _ESCAPES:
            out.append(_ESCAPES[nxt])
            i += 2
            continue
        if nxt == "x":
            digits = raw[i + 2:i + 4]
            if len(digits) != 2 or any(c not in "0123456789abcdefABCDEF"
                                       for c in digits):
                raise err_at(i, "invalid \\x escape in string",
                              "write \\x followed by two hex digits, "
                              "e.g. \\x41",
                              "اكتب \\x وبعدها رقمين hex زي \\x41")
            out.append(chr(int(digits, 16)))
            i += 4
            continue
        if nxt in "uU" and not bytes_mode:
            width = 4 if nxt == "u" else 8
            digits = raw[i + 2:i + 2 + width]
            if len(digits) != width or any(
                    c not in "0123456789abcdefABCDEF" for c in digits):
                raise err_at(i, f"invalid \\{nxt} escape in string",
                              f"write \\{nxt} followed by {width} hex digits",
                              f"اكتب \\{nxt} وبعدها {width} أرقام hex")
            code = int(digits, 16)
            if code > 0x10FFFF:
                raise err_at(i, "unicode escape out of range",
                              "use a code point up to \\U0010ffff",
                              "استعمل نقطة ترميز لحد \\U0010ffff")
            out.append(chr(code))
            i += 2 + width
            continue
        if nxt == "N" and not bytes_mode:
            if raw[i + 2:i + 3] != "{" or "}" not in raw[i + 3:]:
                raise err_at(i, "invalid \\N escape in string",
                              "write \\N{NAME}", "اكتب \\N{NAME}")
            end = raw.index("}", i + 3)
            try:
                out.append(unicodedata.lookup(raw[i + 3:end]))
            except (KeyError, ValueError):
                raise err_at(i, f"unknown unicode name {raw[i+3:end]!r}",
                             "check the character name",
                              "راجع اسم الحرف")
            i = end + 1
            continue
        if nxt in "01234567":
            j = i + 1
            while j < n and j < i + 4 and raw[j] in "01234567":
                j += 1
            out.append(chr(int(raw[i + 1:j], 8) & 0xFF if bytes_mode
                           else int(raw[i + 1:j], 8)))
            i = j
            continue
        # Unknown escape: Python keeps both characters.
        out.append("\\")
        out.append(nxt)
        i += 2
    text = "".join(out)
    if bytes_mode:
        try:
            return text.encode("latin-1")
        except UnicodeEncodeError:
            raise _syntax("bytes literal can only contain ASCII", line, col,
                          "use a plain string for non-ASCII text",
                          "استعمل نص عادي للنص غير الإنجليزي")
    return text


def strip_bom(source):
    """Remove the one leading UTF-8 BOM a file may carry.

    Exactly one BOM is stripped in total, like CPython reading a
    UTF-8 file: a second BOM (U+FEFF U+FEFF ...) is an explicit
    error at line 1, column 1 with a fix, never silently stripped
    by the next component in the pipeline. Every component that
    reads a whole file (lexer, parser, extract_ui) calls this at
    entry on the same original text, so token offsets, columns and
    source slices (test names, contract condition text) all refer
    to the same stripped text, and a doubled BOM is caught by
    whichever component sees the file first. Columns therefore
    count from the first real character, never from the BOM.
    Sub-sources (an f-string field, a ui action body, a ui
    literal) are not files: Parser rejects a BOM there instead of
    stripping a second one mid-file."""
    if source.startswith("\ufeff\ufeff"):
        raise _syntax(
            "duplicate byte-order mark (BOM): only one BOM "
            "(U+FEFF) at the very start of the file is allowed",
            1, 1,
            "remove the extra BOM character(s) at the start of "
            "the file, keeping at most one",
            "شيل حروف الـBOM الزيادة من أول الملف، وسيب واحد بس "
            "بالكتير")
    return source[1:] if source.startswith("\ufeff") else source


def scan_name(text, start=0):
    """End index of the candidate name at text[start], or start.

    This is the lexer's own name scan, shared with the ui block
    parser so a ui/state/action/on_click name is captured exactly
    like a name in normal code -- combining marks included
    (an Arabic name with a fatha is one name, as in CPython).
    The candidate is deliberately a little wider than XID;
    normalize_name then validates it and rejects non-XID spellings
    (x², x·y) explicitly at the offending character."""
    if start >= len(text) or not _is_name_start(text[start]):
        return start
    match = _ASCII_NAME_RE.match(text, start)
    if match is not None:
        end = match.end()
        # The ASCII run is the whole candidate only when
        # no wider name character follows it (an Arabic
        # name or combining mark continues the name).
        if end >= len(text) or not _is_name_char(text[end]):
            return end
    end = start + 1
    while end < len(text) and _is_name_char(text[end]):
        end += 1
    return end


def check_no_nul(source):
    """Reject a raw NUL byte anywhere in the source, like CPython
    ("source code string cannot contain null bytes") -- in code, in a
    string literal and in a comment alike. An escaped \\x00 inside a
    string is fine; only the raw character is rejected."""
    index = source.find("\x00")
    if index >= 0:
        line, col = _line_col_at(source, index, 1, 1)
        raise _syntax(
            "source code cannot contain null bytes (NUL)", line, col,
            "remove the NUL character; write \\x00 inside a string "
            "if you need a null character in text",
            "شيل حرف الـNUL؛ واكتب \\x00 جوه نص لو محتاج حرف null "
            "في النص")


def normalize_name(word, line, col):
    """Validate a raw name as XID and return its NFKC normal form.

    CPython normalizes identifiers with NFKC, so ｘ and x (or ﬁ and
    fi) are the same name; without normalizing here they would be
    two different variables in the generated Rust/JS -- a silent
    collision. The raw spelling must still be XID_Start followed by
    XID_Continue: x² is rejected even though NFKC would turn it
    into x2, exactly as CPython rejects it. Shared by the lexer and
    the ui block parser so a ui state/action name and a reference to
    it in code always agree."""
    if _ASCII_NAME_RE.fullmatch(word):
        # ASCII letters/digits/underscore: XID start and
        # continue hold, NFKC is the identity, and the
        # keyword-normalization rejection below (which
        # needs normalized != word) cannot fire.
        return word
    for index, ch in enumerate(word):
        ok = _is_xid_start(ch) if index == 0 else _is_xid_continue(ch)
        if not ok:
            kind = "XID_Start" if index == 0 else "XID_Continue"
            raise _syntax(
                f"invalid name {word!r}: {ch!r} is not {kind}",
                line, col + index,
                "rename it using letters, digits and _ "
                "(e.g. x2 instead of x²)",
                "غيّر الاسم لحروف وأرقام و_ (زي x2 بدل x²)")
    normalized = unicodedata.normalize("NFKC", word)
    if normalized != word and normalized in (
            KEYWORDS | {"test", "requires", "ensures", "mut"}):
        raise _syntax(
            f"invalid name {word!r}: it normalizes to the keyword "
            f"{normalized!r}", line, col,
            "rename it so it does not look like a keyword",
            "غيّر الاسم عشان ما يبقاش شبه كلمة محجوزة")
    if not normalized or not _is_xid_start(normalized[0]) or any(
            not _is_xid_continue(c) for c in normalized[1:]):
        raise _syntax(f"invalid name {word!r}", line, col,
                      "rename it using letters, digits and _",
                      "غيّر الاسم لحروف وأرقام و_")
    return normalized


class Lexer:
    def __init__(self, source):
        source = strip_bom(source)
        check_no_nul(source)
        self.src = source
        self.n = len(source)
        self.i = 0
        self.line = 1
        self.line_start = 0
        self.tokens = []
        # (col, altcol) pairs, CPython's tokenizer model: col expands
        # a tab to the next multiple of 8, altcol counts every
        # indentation character as one. Comparing both is what makes
        # mixing tabs and spaces a TabError instead of a silent
        # alignment guess.
        self.indent_stack = [(0, 0)]
        self.bracket_depth = 0
        self.at_line_start = True
        self.pending_newline = False

    def col_of(self, pos):
        return pos - self.line_start + 1

    def error(self, message, pos=None, fix_en="check the syntax near here",
              fix_ar="راجع الصياغة قرب الموضع ده"):
        pos = self.i if pos is None else pos
        raise _syntax(message, self.line, self.col_of(pos), fix_en, fix_ar)

    def emit(self, kind, value, start, line=None, col=None):
        self.tokens.append(Token(
            kind, value, line or self.line,
            col or start - self.line_start + 1, start, self.i))

    def tokenize(self):
        while self.i < self.n:
            if self.at_line_start and self.bracket_depth == 0:
                if not self._handle_indentation():
                    continue
            ch = self.src[self.i]
            if ch in " \t\f":
                self.i += 1
                continue
            if ch == "#":
                while self.i < self.n and self.src[self.i] not in "\r\n":
                    self.i += 1
                continue
            if ch in "\r\n":
                self._newline()
                continue
            if ch == "\\":
                # Explicit line joining.
                j = self.i + 1
                if j < self.n and self.src[j] == "\r":
                    j += 1
                if j < self.n and self.src[j] == "\n":
                    self.i = j + 1
                    self.line += 1
                    self.line_start = self.i
                    continue
                self.error("unexpected backslash",
                           fix_en="remove the backslash or finish the line",
                           fix_ar="شيل الشرطة المائلة أو كمّل السطر")
            self.at_line_start = False
            self._token()
        # End of file: close the last logical line and all indents.
        if self.pending_newline and self.bracket_depth == 0:
            self.emit("NEWLINE", None, self.i)
            self.pending_newline = False
        while len(self.indent_stack) > 1:
            self.indent_stack.pop()
            self.emit("DEDENT", None, self.i)
        self.emit("END", None, self.i)
        return self.tokens

    def _newline(self):
        start = self.i
        if self.src[self.i] == "\r" and self.src[self.i + 1:self.i + 2] == "\n":
            self.i += 1
        self.i += 1
        if self.bracket_depth == 0 and not self.at_line_start:
            self.emit("NEWLINE", None, start)
            self.pending_newline = False
        self.line += 1
        self.line_start = self.i
        self.at_line_start = True

    def _handle_indentation(self):
        """Process leading whitespace of a logical line.

        Returns False when the line is blank/comment-only (already
        consumed), True when a real token follows on this line."""
        start = self.i
        col = altcol = 0
        while self.i < self.n and self.src[self.i] in " \t\f":
            if self.src[self.i] == "\t":
                col = (col // 8 + 1) * 8
                altcol += 1
            elif self.src[self.i] == " ":
                col += 1
                altcol += 1
            else:  # form feed resets the column, as in CPython
                col = altcol = 0
            self.i += 1
        if self.i >= self.n:
            return False
        ch = self.src[self.i]
        if ch in "\r\n":
            self._newline()
            return False
        if ch == "#":
            while self.i < self.n and self.src[self.i] not in "\r\n":
                self.i += 1
            return False
        # CPython's TabError rule: the expanded column and the raw
        # character count must agree about whether this line indents,
        # dedents or stays level. A tab and eight spaces reach the
        # same column with different altcols, so swapping one for the
        # other inside a block is rejected instead of guessed.
        def tab_error():
            self.error(
                "inconsistent use of tabs and spaces in indentation "
                "(TabError)", start,
                "indent this block with spaces only (or tabs only), "
                "the same way on every line",
                "اعمل مسافة بادئة للبلوك بمسافات بس (أو تابات بس)، "
                "بنفس الطريقة في كل سطر")
        indent, altindent = self.indent_stack[-1]
        if col == indent:
            if altcol != altindent:
                tab_error()
        elif col > indent:
            if altcol <= altindent:
                tab_error()
            self.indent_stack.append((col, altcol))
            self.emit("INDENT", None, start)
        else:
            while len(self.indent_stack) > 1 \
                    and self.indent_stack[-1][0] > col:
                self.indent_stack.pop()
                self.emit("DEDENT", None, start)
            indent, altindent = self.indent_stack[-1]
            if indent != col:
                self.error("unindent does not match any outer indentation",
                           start,
                           "align this line with the block it belongs to",
                           "ظبط محاذاة السطر مع البلوك اللي هو فيه")
            if altcol != altindent:
                tab_error()
        self.at_line_start = False
        return True

    def _checked_name(self, word, start):
        return normalize_name(word, self.line, self.col_of(start))

    def _token(self):
        ch = self.src[self.i]
        start = self.i
        if _is_name_start(ch):
            j = scan_name(self.src, self.i)
            word = self.src[self.i:j]
            nxt = self.src[j:j + 1]
            if word.lower() in _STRING_PREFIXES and nxt in ("'", '"'):
                self.i = j
                self._string(word.lower(), start)
                return
            self.i = j
            self.emit("NAME", self._checked_name(word, start), start)
            self.pending_newline = True
            return
        if _is_ascii_digit(ch) or (ch == "." and _is_ascii_digit(
                self.src[self.i + 1:self.i + 2] or " ")):
            self._number(start)
            self.pending_newline = True
            return
        if (not ch.isascii()
                and unicodedata.category(ch).startswith("N")) or (
                ch == "." and unicodedata.category(
                    self.src[self.i + 1:self.i + 2] or " ").startswith("N")):
            # ², ①, Arabic-Indic digits (١٢٣) and friends: CPython
            # rejects them in numeric literals, so ONYX does too --
            # explicitly, never by crashing in int()/float().
            bad_pos = start + 1 if ch == "." else start
            self.error(
                f"invalid number character {self.src[bad_pos]!r}: "
                "numeric literals use ASCII digits only", bad_pos,
                "write the number with ASCII digits 0-9, e.g. 123",
                "اكتب الرقم بأرقام إنجليزية 0-9 زي 123")
        if ch in ("'", '"'):
            self._string("", start)
            self.pending_newline = True
            return
        for op in _OPERATORS_BY_FIRST.get(ch, ()):
            if self.src.startswith(op, self.i):
                self.i += len(op)
                if op in "([{":
                    self.bracket_depth += 1
                elif op in ")]}":
                    self.bracket_depth -= 1
                    if self.bracket_depth < 0:
                        self.error(f"unmatched {op!r}", start,
                                   f"remove this {op} or add its opening "
                                   "partner before it",
                                   f"شيل {op} ده أو ضيف اللي بيفتحه قبله")
                self.emit("OP", op, start)
                self.pending_newline = True
                return
        self.error(f"unexpected character {ch!r}", start,
                   "remove this character", "شيل الحرف ده")

    def _number(self, start):
        src, n = self.src, self.n
        i = self.i
        def bad(msg="invalid number"):
            self.error(msg, start,
                       "write the number like 42, 3.14, 1e6 or 0x2A; "
                       "underscores go between digits, e.g. 1_000",
                       "اكتب الرقم زي 42 أو 3.14 أو 1e6؛ والشرطة السفلية "
                       "بين الأرقام زي 1_000")
        if src[i:i + 1] == "0" and src[i + 1:i + 2] in ("x","X","o","O","b","B"):
            kind = src[i + 1].lower()
            digits = {"x": "0123456789abcdefABCDEF", "o": "01234567",
                      "b": "01"}[kind]
            j = i + 2
            if src[j:j + 1] == "_":
                j += 1
            body_start = j
            while j < n and (src[j] in digits or src[j] == "_"):
                j += 1
            body = src[body_start:j]
            # One "_" may follow the 0x/0o/0b prefix (0x_1), never two
            # (0x__1): after consuming the optional single underscore
            # the body must start with a digit.
            if not body or body.startswith("_") or body.endswith("_") \
                    or "__" in body:
                bad()
            if j < n and (_is_name_char(src[j]) or src[j] == "."
                          or unicodedata.category(src[j]).startswith("N")):
                bad()
            self.i = j
            if len(body.replace("_", "")) > MAX_INT_DIGITS:
                bad("integer literal is too long")
            value = int(body.replace("_", ""),
                        {"x": 16, "o": 8, "b": 2}[kind])
            self.emit("NUMBER", value, start)
            return
        j = i
        is_float = False
        while j < n and (_is_ascii_digit(src[j]) or src[j] == "_"):
            j += 1
        int_part = src[i:j]
        if src[j:j + 1] == "." and src[j + 1:j + 2] != ".":
            # A dot right after digits is part of the float (1. / 1.5),
            # but `1.method` is not valid Python either way; float wins,
            # matching CPython tokenizing.
            is_float = True
            j += 1
            while j < n and (_is_ascii_digit(src[j]) or src[j] == "_"):
                j += 1
        if src[j:j + 1] in ("e","E") and j > i:
            k = j + 1
            if src[k:k + 1] in ("+","-"):
                k += 1
            if _is_ascii_digit(src[k:k + 1] or " "):
                is_float = True
                j = k
                while j < n and (_is_ascii_digit(src[j]) or src[j] == "_"):
                    j += 1
            elif is_float:
                bad()
        text = src[i:j]
        if "__" in text or text.endswith("_") or "._" in text or \
                "_." in text or "_e" in text.lower() or "e_" in text.lower():
            bad()
        if j < n and src[j] in "jJ":
            # Complex literal: parse it so the checker rejects it by name.
            if j + 1 < n and (_is_name_char(src[j + 1])
                              or unicodedata.category(
                                  src[j + 1]).startswith("N")):
                bad()
            self.i = j + 1
            try:
                value = complex(text.replace("_", "") + "j")
            except ValueError:
                bad()
            self.emit("NUMBER", value, start)
            return
        if j < n and (_is_name_char(src[j])
                      or unicodedata.category(src[j]).startswith("N")):
            bad()
        if not is_float:
            # Integer literals: a leading zero may only be followed by
            # more zeros (0, 00, 0_0 are fine; 01 and 0_1 are not),
            # matching CPython. Floats/complex allow 01.0 / 01j.
            digits_only = int_part.replace("_", "")
            if len(digits_only) > 1 and digits_only.startswith("0") and \
                    any(c != "0" for c in digits_only):
                bad("leading zeros are not allowed in integer literals")
        self.i = j
        clean = text.replace("_", "")
        if is_float:
            self.emit("NUMBER", float(clean), start)
        else:
            if len(clean) > MAX_INT_DIGITS:
                bad("integer literal is too long")
            self.emit("NUMBER", int(clean), start)

    def _string(self, prefix, start):
        src, n = self.src, self.n
        quote = src[self.i]
        triple = src.startswith(quote * 3, self.i)
        start_line, start_col = self.line, self.col_of(start)
        self.i += 3 if triple else 1
        content_start = self.i
        raw_mode = "r" in prefix
        i = self.i
        while True:
            if i >= n:
                raise _syntax("unterminated string literal", start_line,
                              start_col,
                              f"close the string with {quote} on the same "
                              "line" if not triple else
                              f"close the string with {quote * 3}",
                              "اقفل النص بنفس علامة الاقتباس")
            ch = src[i]
            if ch == "\\":
                i += 2
                continue
            if triple:
                if src.startswith(quote * 3, i):
                    break
            else:
                if ch == quote:
                    break
                if ch in "\r\n":
                    raise _syntax("unterminated string literal", start_line,
                                  start_col,
                                  f"close the string with {quote} before "
                                  "the end of the line, or use "
                                  f"{quote * 3} for many lines",
                                  "اقفل النص قبل آخر السطر")
            i += 1
        raw_content = src[content_start:i]
        self.i = i + (3 if triple else 1)
        # Track line movement inside triple-quoted strings.
        newlines = src[start:self.i].count("\n")
        if newlines:
            self.line += newlines
            self.line_start = src.rindex("\n", start, self.i) + 1
        # Column of raw_content[0] in the source: after prefix + quotes.
        content_col = start_col + len(prefix) + (3 if triple else 1)
        if "f" in prefix:
            node = _parse_fstring(raw_content, raw_mode, start_line,
                                  content_col, node_col=start_col)
            self.emit("STRING", node, start, line=start_line, col=start_col)
            return
        if raw_mode:
            value = raw_content
            if "b" in prefix:
                value = _bytes_value(value, start_line, start_col)
        else:
            value = _decode_escapes(raw_content, start_line, content_col,
                                    bytes_mode="b" in prefix)
        self.emit("STRING", value, start, line=start_line, col=start_col)


def _bytes_value(text, line, col):
    try:
        return text.encode("ascii")
    except UnicodeEncodeError:
        raise _syntax("bytes literal can only contain ASCII", line, col,
                      "use a plain string for non-ASCII text",
                      "استعمل نص عادي للنص غير الإنجليزي")


def _fstring_field_end(text, i, line, col):
    """Index of the } closing the field opened just before i.

    (line, col) is the position of text[0] in the original source, so
    errors point at the real line/column even in a triple-quoted
    f-string spanning lines."""
    depth = 1
    n = len(text)
    open_index = i - 1
    while i < n:
        ch = text[i]
        if ch in ("'", '"'):
            triple = text.startswith(ch * 3, i)
            i += 3 if triple else 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if triple and text.startswith(ch * 3, i):
                    i += 3
                    break
                if not triple and text[i] == ch:
                    i += 1
                    break
                if not triple and text[i] in "\r\n":
                    break
                i += 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                if ch != "}":
                    err_line, err_col = _line_col_at(text, i, line, col)
                    raise _syntax("f-string: expecting '}'", err_line,
                                  err_col, "close the {expr} field with }",
                                  "اقفل حقل {expr} بـ}")
                return i
        i += 1
    err_line, err_col = _line_col_at(text, open_index, line, col)
    raise _syntax("f-string: expecting '}'", err_line, err_col,
                  "close the {expr} field with }", "اقفل حقل {expr} بـ}")


def _split_fstring_field(inner):
    """Split {expr!conv:spec} -> (expr, conversion, spec, spec_index)."""
    depth = 0
    i, n = 0, len(inner)
    while i < n:
        ch = inner[i]
        if ch in ("'", '"'):
            triple = inner.startswith(ch * 3, i)
            i += 3 if triple else 1
            while i < n:
                if inner[i] == "\\":
                    i += 2
                    continue
                if triple and inner.startswith(ch * 3, i):
                    i += 3
                    break
                if not triple and inner[i] == ch:
                    i += 1
                    break
                i += 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and ch == ":":
            return inner[:i], -1, inner[i + 1:], i + 1
        elif depth == 0 and ch == "!" and inner[i + 1:i + 2] in ("r","s","a") and \
                inner[i + 2:i + 3] in (":", ""):
            if inner[i + 2:i + 3] == ":":
                return inner[:i], ord(inner[i + 1]), inner[i + 3:], i + 3
            return inner[:i], ord(inner[i + 1]), None, None
        elif depth == 0 and ch == "=" and \
                inner[i + 1:i + 2] not in ("=", "<", ">", "!") and \
                inner[i - 1:i] not in ("=", "<", ">", "!"):
            # Debug spec f"{x=}": mark as a format spec so it is rejected
            # explicitly downstream like other format specs.
            return inner[:i], -1, "=" + inner[i + 1:], i
        i += 1
    return inner, -1, None, None


_FSTRING_DEPTH = [0]


def _parse_fstring(content, raw_mode, line, col, is_spec=False,
                   node_col=None):
    _FSTRING_DEPTH[0] += 1
    try:
        if _FSTRING_DEPTH[0] > 100:
            raise _syntax("f-string is nested too deeply", line, col,
                          "split it into smaller steps with variables",
                          "قسّمها لخطوات أصغر بمتغيرات")
        return _parse_fstring_inner(content, raw_mode, line, col,
                                    is_spec, node_col)
    finally:
        _FSTRING_DEPTH[0] -= 1


def _parse_fstring_inner(content, raw_mode, line, col, is_spec=False,
                         node_col=None):
    """Parse f-string content; (line, col) is content[0] in the source.

    node_col is the column of the whole literal (prefix/quote), used for
    the JoinedStr node's own position."""
    if node_col is None:
        node_col = col
    parts = []
    literal = []       # literal characters ({{ and }} already folded)
    literal_pos = []   # content index each literal character came from
    i, n = 0, len(content)

    def flush():
        if literal:
            text = "".join(literal)
            if raw_mode:
                value = text
            else:
                try:
                    # col=0 makes a decode error's column the index into
                    # text, which literal_pos maps back to the source.
                    value = _decode_escapes(text, line, 0)
                except FrontendSyntaxError as e:
                    index = literal_pos[min(e.col, len(literal_pos) - 1)]
                    err_line, err_col = _line_col_at(content, index,
                                                     line, col)
                    raise _syntax(e.message, err_line, err_col,
                                  e.fix_en, e.fix_ar)
            if value:
                first_line, first_col = _line_col_at(
                    content, literal_pos[0], line, col)
                parts.append(Constant(value=value, lineno=first_line,
                                      col_offset=first_col - 1))
            literal.clear()
            literal_pos.clear()

    while i < n:
        ch = content[i]
        if ch == "{":
            if content[i + 1:i + 2] == "{":
                literal.append("{")
                literal_pos.append(i)
                i += 2
                continue
            end = _fstring_field_end(content, i + 1, line, col)
            inner = content[i + 1:end]
            flush()
            expr_src, conversion, spec, spec_index = \
                _split_fstring_field(inner)
            if not expr_src.strip():
                err_line, err_col = _line_col_at(content, i, line, col)
                raise _syntax("f-string: empty expression", err_line,
                              err_col, "put an expression inside { }",
                              "حط تعبير جوه { }")
            leading = len(expr_src) - len(expr_src.lstrip())
            expr_line, expr_col = _line_col_at(
                content, i + 1 + leading, line, col)
            expr = parse_expression(expr_src.strip(),
                                    line_offset=expr_line - 1,
                                    col_offset=expr_col - 1)
            format_spec = None
            if spec is not None:
                spec_line, spec_col = _line_col_at(
                    content, i + 1 + spec_index, line, col)
                format_spec = _parse_fstring(spec, raw_mode, spec_line,
                                             spec_col, is_spec=True)
            field_line, field_col = _line_col_at(content, i, line, col)
            parts.append(FormattedValue(value=expr, conversion=conversion,
                                        format_spec=format_spec,
                                        lineno=field_line,
                                        col_offset=field_col - 1))
            i = end + 1
            continue
        if ch == "}":
            if content[i + 1:i + 2] == "}":
                literal.append("}")
                literal_pos.append(i)
                i += 2
                continue
            err_line, err_col = _line_col_at(content, i, line, col)
            raise _syntax("f-string: single '}' is not allowed", err_line,
                          err_col, "write }} for a literal }",
                          "اكتب }} لو عايز } حرفية")
        literal.append(ch)
        literal_pos.append(i)
        i += 1
    flush()
    if is_spec and parts and isinstance(parts[-1], FormattedValue):
        parts.append(Constant(value="", lineno=line,
                              col_offset=node_col - 1))
    if not parts:
        # f"" is the empty string, not a broken literal.
        parts.append(Constant(value="", lineno=line,
                              col_offset=node_col - 1))
    return JoinedStr(values=parts, lineno=line, col_offset=node_col - 1)


# ---------------------------------------------------------------------------
# Parser (recursive descent; grammar in GRAMMAR.md)
# ---------------------------------------------------------------------------
_AUG_OPS = {"+=": Add, "-=": Sub, "*=": Mult, "/=": Div, "//=": FloorDiv,
            "%=": Mod, "**=": Pow, "<<=": LShift, ">>=": RShift,
            "&=": BitAnd, "|=": BitOr, "^=": BitXor, "@=": MatMult}
_CMP_OPS = {"==": Eq, "!=": NotEq, "<": Lt, "<=": LtE, ">": Gt, ">=": GtE}


def _set_store(node, ctx=None):
    if isinstance(node, (Name, Attribute, Subscript, Starred, List,
                         Tuple)):
        node.ctx = ctx() if ctx else Store()
    if isinstance(node, (List, Tuple)):
        for elt in node.elts:
            _set_store(elt, ctx)
    elif isinstance(node, Starred):
        _set_store(node.value, ctx)


class Parser:
    def __init__(self, source, onyx_syntax=True, line_offset=0,
                 col_offset=0, allow_bom=True):
        # Strip the BOM here too, not only in the lexer: token
        # start/end offsets index into the stripped text, and the
        # parser slices self.source with them (test names, contract
        # condition text). One stripped text for both, or every
        # slice after a BOM shifts by one character. A doubled BOM
        # raises in strip_bom. Sub-sources (allow_bom=False: an
        # f-string field, a ui action body or literal) reject a BOM
        # outright: the file's one BOM was already stripped at the
        # top level, so one here is a stray mid-file character,
        # reported at its mapped line/column, never stripped again.
        if allow_bom:
            try:
                source = strip_bom(source)
            except FrontendSyntaxError as e:
                raise _syntax(e.message, e.line + line_offset,
                              e.col + (col_offset if e.line == 1 else 0),
                              e.fix_en, e.fix_ar)
        elif source.startswith("\ufeff"):
            raise _syntax(
                "unexpected byte-order mark (BOM, U+FEFF): a BOM is "
                "only allowed once, at the very start of the file",
                line_offset + 1, col_offset + 1,
                "remove this BOM character",
                "شيل حرف الـBOM ده")
        self.source = source
        self.onyx_syntax = onyx_syntax
        self.line_offset = line_offset
        # col_offset shifts columns on the first line only: it maps a
        # sub-source (an f-string field, a ui text expression) back to
        # its column in the original file.
        self.col_offset = col_offset
        try:
            self.tokens = Lexer(source).tokenize()
        except FrontendSyntaxError as e:
            raise _syntax(e.message, e.line + line_offset,
                          e.col + (col_offset if e.line == 1 else 0),
                          e.fix_en, e.fix_ar)
        self.pos = 0
        self.depth = 0
        self.block_depth = 0
        self.test_names = []   # [(name, line)] in order

    # -- token helpers ------------------------------------------------------
    # peek/at_op/at_name are the parser's hottest calls
    # (tens of thousands per file); pos never passes the
    # final END token (advance caps it), so the common
    # ahead=0 read is a direct index, no min/len.
    def peek(self, ahead=0):
        if ahead:
            idx = min(self.pos + ahead,
                      len(self.tokens) - 1)
            return self.tokens[idx]
        return self.tokens[self.pos]

    def advance(self):
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def at_op(self, *ops):
        tok = self.tokens[self.pos]
        return tok.kind == "OP" and tok.value in ops

    def at_name(self, *names):
        tok = self.tokens[self.pos]
        return tok.kind == "NAME" and tok.value in names

    def error(self, message, tok=None, fix_en="check the syntax near here",
              fix_ar="راجع الصياغة قرب الموضع ده"):
        tok = tok or self.peek()
        raise _syntax(message, tok.line + self.line_offset,
                      tok.col + (self.col_offset if tok.line == 1 else 0),
                      fix_en, fix_ar)

    def expect_op(self, op, fix_en=None, fix_ar=None):
        if not self.at_op(op):
            found = self._describe(self.peek())
            self.error(f"expected {op!r}, found {found}",
                       fix_en=fix_en or f"add {op} here",
                       fix_ar=fix_ar or f"ضيف {op} هنا")
        return self.advance()

    def expect_close(self, op, open_tok, fix_en, fix_ar):
        if not self.at_op(op):
            if self.peek().kind == "END":
                self.error(f"unclosed {open_tok.value!r}", open_tok,
                           fix_en, fix_ar)
            self.expect_op(op, fix_en, fix_ar)
            return
        self.advance()

    def expect_name(self, what="a name"):
        tok = self.peek()
        if tok.kind != "NAME" or tok.value in KEYWORDS:
            self.error(f"expected {what}, found {self._describe(tok)}",
                       fix_en=f"write {what} here",
                       fix_ar="اكتب اسم هنا")
        return self.advance()

    def _describe(self, tok):
        if tok.kind == "END":
            return "end of file"
        if tok.kind == "NEWLINE":
            return "end of line"
        if tok.kind == "INDENT":
            return "an indented block"
        if tok.kind == "DEDENT":
            return "end of block"
        if tok.kind == "STRING":
            return "a string"
        return repr(tok.value)

    def _node(self, cls, tok, **kw):
        return cls(lineno=tok.line + self.line_offset,
                   col_offset=tok.col - 1 + (
                       self.col_offset if tok.line == 1 else 0), **kw)

    def _enter(self, tok):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.error("expression is nested too deeply", tok,
                       "split it into smaller steps with variables",
                       "قسّمها لخطوات أصغر بمتغيرات")

    def _leave(self):
        self.depth -= 1

    # -- module / statements --------------------------------------------------
    def parse_module(self):
        body = []
        while self.peek().kind != "END":
            if self.peek().kind == "NEWLINE":
                self.advance()
                continue
            body.extend(self.parse_statement(top_level=True))
        return Module(body=body, lineno=1, col_offset=0)

    def parse_suite(self, header_tok):
        """After ':' — either a simple statement list or an indented block."""
        if self.peek().kind == "NEWLINE":
            self.advance()
            if self.peek().kind != "INDENT":
                self.error("expected an indented block", header_tok,
                           "indent the block under this line, e.g. "
                           "four spaces",
                           "اعمل مسافة بادئة للبلوك تحت السطر ده")
            self.advance()
            self.block_depth += 1
            if self.block_depth > MAX_DEPTH:
                self.error("blocks are nested too deeply", header_tok,
                           "split it into functions",
                           "قسّمها لدوال")
            try:
                body = []
                while self.peek().kind not in ("DEDENT", "END"):
                    if self.peek().kind == "NEWLINE":
                        self.advance()
                        continue
                    body.extend(self.parse_statement())
            finally:
                self.block_depth -= 1
            if self.peek().kind == "DEDENT":
                self.advance()
            if not body:
                self.error("expected a statement in the block", header_tok,
                           "write pass if the block is empty for now",
                           "اكتب pass لو البلوك فاضي دلوقتي")
            return body
        body = self.parse_simple_statement()
        self._end_of_line()
        return body

    def _end_of_line(self):
        if self.peek().kind == "NEWLINE":
            self.advance()
        elif self.peek().kind not in ("END", "DEDENT"):
            tok = self.peek()
            self.error(f"unexpected {self._describe(tok)} after the "
                       "statement", tok,
                       "put each statement on its own line, or separate "
                       "them with ;",
                       "حط كل جملة في سطر لوحدها أو افصل بـ;")

    def parse_statement(self, top_level=False):
        tok = self.peek()
        decorators = []
        while self.at_op("@"):
            self.advance()
            decorators.append(self.parse_expression())
            self._end_of_line()
            tok = self.peek()
        if self.at_name("async") and self.peek(1).kind == "NAME" and \
                self.peek(1).value in ("def", "for", "with"):
            self.advance()
            return [self._parse_async(tok, decorators)]
        if self.at_name("def"):
            return [self._parse_function(tok, decorators, AsyncFunctionDef
                                        if False else FunctionDef)]
        if decorators:
            self.error("a decorator must come before def or class", tok,
                       "put the @ line directly above a def",
                       "حط سطر @ فوق def على طول")
        if self.at_name("class"):
            return [self._parse_class(tok)]
        if self.onyx_syntax and self.at_name("struct", "enum") and \
                self.peek(1).kind == "NAME" and \
                self.peek(1).value not in KEYWORDS and \
                self.peek(2).kind == "OP" and self.peek(2).value == ":":
            return [self._parse_struct_enum(tok)]
        if self.at_name("if"):
            return [self._parse_if(tok)]
        if self.at_name("while"):
            return [self._parse_while(tok)]
        if self.at_name("for"):
            return [self._parse_for(tok)]
        if self.at_name("try"):
            return [self._parse_try(tok)]
        if self.at_name("with"):
            return [self._parse_with(tok, With)]
        if self.at_name("match") and self._looks_like_match():
            return [self._parse_match(tok)]
        if self.onyx_syntax and self.at_name("test") and \
                self._looks_like_test():
            return [self._parse_test(tok, top_level)]
        stmts = self.parse_simple_statement()
        self._end_of_line()
        return stmts

    def _looks_like_test(self):
        nxt = self.peek(1)
        if nxt.kind == "STRING":
            return True
        # `test foo:` is a malformed test header, not an assignment.
        return nxt.kind == "NAME" and self.peek(2).kind == "OP" and \
            self.peek(2).value == ":"

    def _parse_test(self, tok, top_level):
        if not top_level:
            raise _syntax("test blocks must be at the top level "
                          "(no indentation)", tok.line + self.line_offset,
                          tok.col, "move the test to the top level",
                          "انقل الاختبار لأعلى مستوى من غير مسافة بادئة")
        self.advance()  # test
        name_tok = self.peek()
        raw_name = self.source[name_tok.start:name_tok.end] \
            if name_tok.kind == "STRING" else ""
        if name_tok.kind != "STRING" or not isinstance(name_tok.value, str) \
                or not raw_name.startswith('"') \
                or raw_name.startswith('"""'):
            # Plain double quotes only: test 'name':, test f"name": and
            # test """name""": are all rejected explicitly.
            self.error('test syntax is:  test "name":   '
                       "(name in double quotes)", name_tok,
                       'write test "name": with the name in double quotes',
                       'اكتب test "الاسم": والاسم بين علامتي تنصيص')
        self.advance()
        name = name_tok.value
        if any(0xD800 <= ord(c) <= 0xDFFF for c in name):
            raise _syntax("lone surrogate in test name is not supported",
                          name_tok.line + self.line_offset, name_tok.col,
                          "remove the surrogate escape (\\ud800-\\udfff) "
                          "from the test name",
                          "شيل هروب الـsurrogate من اسم الاختبار")
        if any(n == name for n, _ in self.test_names):
            raise _syntax('duplicate test name '
                          + diagnostics.quote_literal(name),
                          name_tok.line + self.line_offset, name_tok.col,
                          "give each test a different name",
                          "ادّي كل اختبار اسم مختلف")
        self.expect_op(":", 'add : after the test name',
                       "ضيف : بعد اسم الاختبار")
        body = self.parse_suite(tok)
        index = len(self.test_names)
        self.test_names.append((name, tok.line + self.line_offset))
        empty_args = arguments(posonlyargs=[], args=[], vararg=None,
                               kwonlyargs=[], kw_defaults=[], kwarg=None,
                               defaults=[])
        return self._node(FunctionDef, tok, name=f"__onyx_test_{index}",
                          args=empty_args, body=body, decorator_list=[],
                          returns=None)

    def _looks_like_match(self):
        # `match` is a soft keyword: only a statement when a suite follows
        # the subject on the same logical line and it is not an assignment
        # or call. Scan to the line end for a top-level ':'.
        depth = 0
        idx = self.pos + 1
        while idx < len(self.tokens):
            tok = self.tokens[idx]
            if tok.kind in ("NEWLINE", "END"):
                return False
            if tok.kind == "OP":
                if tok.value in "([{":
                    depth += 1
                elif tok.value in ")]}":
                    depth -= 1
                elif depth == 0 and tok.value == ":":
                    return True
                elif depth == 0 and tok.value in ("=", "+=", "-="):
                    return False
            idx += 1
        return False

    def _parse_struct_enum(self, tok):
        kind = self.advance().value  # struct / enum
        name_tok = self.expect_name(f"a {kind} name")
        self.expect_op(":", f"add : after the {kind} name",
                       f"ضيف : بعد اسم الـ{kind}")
        body = self.parse_suite(tok)
        cls = StructDef if kind == "struct" else EnumDef
        return self._node(cls, tok, name=name_tok.value, body=body)

    def _parse_match(self, tok):
        # ONYX match (milestone 3): exhaustive patterns over enum
        # variants, result ok(v)/err(e), literals, a binding name, or
        # the wildcard _.  Or-patterns with | are allowed (no binding
        # inside an or-pattern).  Guards (case ... if ...) are
        # rejected explicitly: use an if inside the case body.
        self.advance()  # match
        subject = self.parse_expression()
        self.expect_op(":", "add : after the match subject",
                       "ضيف : بعد قيمة الـmatch")
        if self.peek().kind != "NEWLINE":
            self.error("match cases go on indented lines below",
                       tok,
                       "write each case on its own indented line: "
                       "case Status.todo:",
                       "اكتب كل case في سطر لوحده بمسافة بادئة")
        self.advance()
        if self.peek().kind != "INDENT":
            self.error("expected indented case lines under match", tok,
                       "indent the case lines under match",
                       "اعمل مسافة بادئة لأسطر الـcase تحت match")
        self.advance()
        cases = []
        while self.peek().kind not in ("DEDENT", "END"):
            if self.peek().kind == "NEWLINE":
                self.advance()
                continue
            case_tok = self.peek()
            if not self.at_name("case"):
                self.error("expected a case line inside match", case_tok,
                           "write: case <pattern>:",
                           "اكتب: case <pattern>:")
            self.advance()
            pattern = self._parse_pattern()
            if self.at_name("if"):
                self.error("match guards (case ... if ...) are not "
                           "supported; put an if inside the case body",
                           self.peek(),
                           "move the condition into the case body "
                           "as an if statement",
                           "انقل الشرط جوّه جسم الـcase كجملة if")
            self.expect_op(":", "add : after the case pattern",
                           "ضيف : بعد نمط الـcase")
            body = self.parse_suite(case_tok)
            cases.append(self._node(MatchCase, case_tok,
                                    pattern=pattern, body=body))
        if self.peek().kind == "DEDENT":
            self.advance()
        if not cases:
            self.error("match needs at least one case", tok,
                       "add a case line, e.g. case _:",
                       "ضيف سطر case")
        return self._node(Match, tok, subject=subject, body=cases)

    def _parse_pattern(self):
        first = self._parse_single_pattern()
        if not self.at_op("|"):
            return first
        parts = [first]
        while self.at_op("|"):
            self.advance()
            parts.append(self._parse_single_pattern())
        tok = self.peek()
        return self._node(Tuple, tok, elts=parts, ctx=Load())

    def _parse_single_pattern(self):
        tok = self.peek()
        if tok.kind == "STRING" or tok.kind == "NUMBER":
            self.advance()
            if isinstance(tok.value, JoinedStr):
                self.error("a case pattern cannot be an f-string", tok,
                           "match on a plain literal, an enum variant, "
                           "ok(v), err(e) or _",
                           "طابِق على قيمة ثابتة أو variant أو ok(v) "
                           "أو err(e) أو _")
            return self._node(Constant, tok, value=tok.value)
        if self.at_op("-", "+"):
            sign = self.advance()
            num = self.peek()
            if num.kind != "NUMBER":
                self.error("expected a number after the sign in a "
                           "case pattern", num,
                           "write a plain number pattern, e.g. case -1:",
                           "اكتب رقم ثابت")
            self.advance()
            value = -num.value if sign.value == "-" else num.value
            return self._node(Constant, sign, value=value)
        if tok.kind == "NAME" and tok.value in ("True", "False", "None"):
            self.advance()
            value = {"True": True, "False": False, "None": None}[tok.value]
            return self._node(Constant, tok, value=value)
        if tok.kind == "NAME" and tok.value not in KEYWORDS:
            self.advance()
            node = self._node(Name, tok, id=tok.value, ctx=Load())
            while self.at_op("."):
                dot = self.advance()
                attr = self.peek()
                if attr.kind != "NAME":
                    self.error("expected a variant name after .", attr,
                               "write Enum.variant",
                               "اكتب Enum.variant")
                self.advance()
                node = self._node(Attribute, dot, value=node,
                                  attr=attr.value, ctx=Load())
            if self.at_op("("):
                # ok(v) / err(e) binding pattern.
                self.advance()
                inner_tok = self.peek()
                if inner_tok.kind == "NAME" and \
                        inner_tok.value not in KEYWORDS:
                    self.advance()
                    inner = self._node(Name, inner_tok,
                                       id=inner_tok.value, ctx=Load())
                    args = [inner]
                elif self.at_op(")"):
                    args = []
                else:
                    self.error("a pattern like ok(v) binds one name",
                               inner_tok,
                               "write ok(value) or err(message)",
                               "اكتب ok(value) أو err(message)")
                self.expect_op(")", "close the pattern with )",
                               "اقفل النمط بـ)")
                return self._node(Call, tok, func=node, args=args,
                                  keywords=[])
            return node
        self.error("unsupported case pattern", tok,
                   "match on a literal, Enum.variant, ok(v), err(e), "
                   "a name, or _",
                   "طابِق على قيمة ثابتة أو Enum.variant أو ok(v) "
                   "أو err(e) أو اسم أو _")

    def _parse_async(self, tok, decorators):
        if self.at_name("def"):
            return self._parse_function(tok, decorators, AsyncFunctionDef)
        if self.at_name("for"):
            node = self._parse_for(tok)
            return self._node(AsyncFor, tok, target=node.target,
                              iter=node.iter, body=node.body,
                              orelse=node.orelse)
        return self._parse_with(tok, AsyncWith)

    def _parse_function(self, tok, decorators, cls):
        self.advance()  # def
        name_tok = self.expect_name("a function name")
        self.expect_op("(", "add ( after the function name",
                       "ضيف ( بعد اسم الدالة")
        args = self._parse_params()
        self.expect_op(")", "close the parameter list with )",
                       "اقفل قائمة الوسائط بـ)")
        returns = None
        if self.at_op("->"):
            self.advance()
            returns = self.parse_expression()
        self.expect_op(":", "add : at the end of the def line",
                       "ضيف : في آخر سطر def")
        body = self.parse_suite(tok)
        return self._node(cls, tok, name=name_tok.value, args=args,
                          body=body, decorator_list=decorators,
                          returns=returns)

    def _parse_params(self, end_op=")"):
        posonly, args, kwonly = [], [], []
        defaults, kw_defaults = [], []
        vararg = kwarg = None
        seen_star = False
        current = args
        while not self.at_op(end_op):
            if self.at_op("/"):
                self.advance()
                posonly, args = args, []
                current = args
            elif self.at_op("**"):
                self.advance()
                name_tok = self.expect_name("a **kwargs name")
                annotation = self._maybe_annotation() \
                    if end_op == ")" else None
                kwarg = self._node(arg, name_tok, arg=name_tok.value,
                                   annotation=annotation)
            elif self.at_op("*"):
                self.advance()
                seen_star = True
                current = kwonly
                if self.peek().kind == "NAME" and \
                        self.peek().value not in KEYWORDS:
                    name_tok = self.advance()
                    annotation = self._maybe_annotation() \
                        if end_op == ")" else None
                    vararg = self._node(arg, name_tok, arg=name_tok.value,
                                        annotation=annotation)
            else:
                is_mut = False
                if self.onyx_syntax and self.at_name("mut") and \
                        self.peek(1).kind == "NAME" and \
                        self.peek(2).kind == "OP" and \
                        self.peek(2).value == ":":
                    self.advance()
                    is_mut = True
                name_tok = self.expect_name("a parameter name")
                annotation = self._maybe_annotation() \
                    if end_op == ")" else None
                pname = ("__onyx_mut_" + name_tok.value) if is_mut \
                    else name_tok.value
                param = self._node(arg, name_tok, arg=pname,
                                   annotation=annotation)
                current.append(param)
                if self.at_op("="):
                    self.advance()
                    default = self.parse_expression()
                    if current is kwonly:
                        kw_defaults.append(default)
                    else:
                        defaults.append(default)
                elif current is kwonly:
                    kw_defaults.append(None)
            if self.at_op(","):
                self.advance()
                continue
            break
        return arguments(posonlyargs=posonly, args=args, vararg=vararg,
                         kwonlyargs=kwonly, kw_defaults=kw_defaults,
                         kwarg=kwarg, defaults=defaults)

    def _maybe_annotation(self):
        if self.at_op(":"):
            self.advance()
            return self.parse_expression()
        return None

    def _parse_class(self, tok):
        self.advance()
        name_tok = self.expect_name("a class name")
        bases, keywords = [], []
        if self.at_op("("):
            self.advance()
            while not self.at_op(")"):
                if self.peek().kind == "NAME" and self.peek(1).kind == "OP" \
                        and self.peek(1).value == "=":
                    key = self.advance()
                    self.advance()
                    keywords.append(self._node(
                        keyword, key, arg=key.value,
                        value=self.parse_expression()))
                else:
                    bases.append(self.parse_expression())
                if self.at_op(","):
                    self.advance()
                    continue
                break
            self.expect_op(")")
        self.expect_op(":", "add : at the end of the class line",
                       "ضيف : في آخر سطر class")
        body = self.parse_suite(tok)
        return self._node(ClassDef, tok, name=name_tok.value, bases=bases,
                          keywords=keywords, body=body, decorator_list=[])

    def _parse_if(self, tok):
        self.advance()
        test = self.parse_expression()
        self.expect_op(":", "add : after the if condition",
                       "ضيف : بعد شرط if")
        body = self.parse_suite(tok)
        orelse = []
        if self.at_name("elif"):
            orelse = [self._parse_if(self.peek())]
        elif self.at_name("else"):
            else_tok = self.advance()
            self.expect_op(":", "add : after else", "ضيف : بعد else")
            orelse = self.parse_suite(else_tok)
        return self._node(If, tok, test=test, body=body, orelse=orelse)

    def _parse_while(self, tok):
        self.advance()
        test = self.parse_expression()
        self.expect_op(":", "add : after the while condition",
                       "ضيف : بعد شرط while")
        body = self.parse_suite(tok)
        orelse = []
        if self.at_name("else"):
            else_tok = self.advance()
            self.expect_op(":")
            orelse = self.parse_suite(else_tok)
        return self._node(While, tok, test=test, body=body, orelse=orelse)

    def _parse_for(self, tok):
        self.advance()  # for
        target = self._parse_target_list()
        _set_store(target)
        if not self.at_name("in"):
            self.error("expected 'in' after the for variable",
                       fix_en="write: for x in ...",
                       fix_ar="اكتب: for x in ...")
        self.advance()
        iterable = self.parse_expression()
        self.expect_op(":", "add : at the end of the for line",
                       "ضيف : في آخر سطر for")
        body = self.parse_suite(tok)
        orelse = []
        if self.at_name("else"):
            else_tok = self.advance()
            self.expect_op(":")
            orelse = self.parse_suite(else_tok)
        return self._node(For, tok, target=target, iter=iterable, body=body,
                          orelse=orelse)

    def _parse_try(self, tok):
        self.advance()
        self.expect_op(":", "add : after try", "ضيف : بعد try")
        body = self.parse_suite(tok)
        handlers = []
        while self.at_name("except"):
            except_tok = self.advance()
            exc_type, exc_name = None, None
            if not self.at_op(":"):
                exc_type = self.parse_expression()
                if self.at_name("as"):
                    self.advance()
                    exc_name = self.expect_name("a name after as").value
            self.expect_op(":", "add : after except", "ضيف : بعد except")
            handlers.append(self._node(
                ExceptHandler, except_tok, type=exc_type, name=exc_name,
                body=self.parse_suite(except_tok)))
        orelse, finalbody = [], []
        if self.at_name("else"):
            else_tok = self.advance()
            self.expect_op(":")
            orelse = self.parse_suite(else_tok)
        if self.at_name("finally"):
            fin_tok = self.advance()
            self.expect_op(":", "add : after finally", "ضيف : بعد finally")
            finalbody = self.parse_suite(fin_tok)
        if not handlers and not finalbody:
            self.error("try needs except or finally", tok,
                       "add an except: block", "ضيف بلوك except:")
        return self._node(Try, tok, body=body, handlers=handlers,
                          orelse=orelse, finalbody=finalbody)

    def _parse_with(self, tok, cls):
        self.advance()  # with
        items = []
        while True:
            context_expr = self.parse_expression()
            optional_vars = None
            if self.at_name("as"):
                self.advance()
                optional_vars = self._parse_target()
                _set_store(optional_vars)
            items.append(self._node(withitem, tok,
                                    context_expr=context_expr,
                                    optional_vars=optional_vars))
            if self.at_op(","):
                self.advance()
                continue
            break
        self.expect_op(":", "add : at the end of the with line",
                       "ضيف : في آخر سطر with")
        body = self.parse_suite(tok)
        return self._node(cls, tok, items=items, body=body)

    def parse_simple_statement(self):
        stmts = [self._parse_small_statement()]
        while self.at_op(";"):
            self.advance()
            if self.peek().kind in ("NEWLINE", "END", "DEDENT"):
                break
            stmts.append(self._parse_small_statement())
        return stmts

    def _parse_small_statement(self):
        tok = self.peek()
        # contract := ("requires" | "ensures") expression -- so a
        # parenthesized start is a contract too: `ensures (a) < b`
        # and `requires (x > 0)` are contracts, not calls.  Only
        # assignment/annotation/attribute shapes (`requires = ...`,
        # `requires: int`, `requires.x`, `requires += ...`) fall
        # through, to be rejected as reserved-name misuse.
        if self.onyx_syntax and self.at_name("requires", "ensures") and \
                (self.peek(1).kind != "OP"
                 or (self.peek(1).value not in ("=", ".", ":")
                     and self.peek(1).value not in _AUG_OPS)):
            return self._parse_contract(tok)
        if self.at_name("return"):
            self.advance()
            value = None
            if self.peek().kind not in ("NEWLINE", "END", "DEDENT") and \
                    not self.at_op(";"):
                value = self._parse_value_list()
            return self._node(Return, tok, value=value)
        if self.at_name("pass"):
            self.advance()
            return self._node(Pass, tok)
        if self.at_name("break"):
            self.advance()
            return self._node(Break, tok)
        if self.at_name("continue"):
            self.advance()
            return self._node(Continue, tok)
        if self.at_name("assert"):
            self.advance()
            test = self.parse_expression()
            msg = None
            if self.at_op(","):
                self.advance()
                msg = self.parse_expression()
            return self._node(Assert, tok, test=test, msg=msg)
        if self.at_name("import"):
            self.advance()
            names = self._parse_import_names()
            return self._node(Import, tok, names=names)
        if self.at_name("from"):
            self.advance()
            level = 0
            while self.at_op("."):
                self.advance()
                level += 1
            module = None
            if self.peek().kind == "NAME" and \
                    self.peek().value != "import":
                module = self.advance().value
                while self.at_op("."):
                    self.advance()
                    module += "." + self.expect_name("a module name").value
            if not self.at_name("import"):
                self.error("expected 'import' in a from-import",
                           fix_en="write: from module import name",
                           fix_ar="اكتب: from module import name")
            self.advance()
            if self.at_op("*"):
                self.advance()
                names = [self._node(alias, tok, name="*", asname=None)]
            elif self.at_op("("):
                self.advance()
                names = self._parse_import_names()
                self.expect_op(")")
            else:
                names = self._parse_import_names()
            return self._node(ImportFrom, tok, module=module, names=names,
                              level=level)
        if self.at_name("global", "nonlocal"):
            kind = self.advance().value
            names = [self.expect_name("a variable name").value]
            while self.at_op(","):
                self.advance()
                names.append(self.expect_name("a variable name").value)
            cls = Global if kind == "global" else Nonlocal
            return self._node(cls, tok, names=names)
        if self.at_name("del"):
            self.advance()
            targets = [self._parse_target()]
            while self.at_op(","):
                self.advance()
                if self.peek().kind in ("NEWLINE", "END", "DEDENT"):
                    break
                targets.append(self._parse_target())
            for target in targets:
                _set_store(target, Del)
            return self._node(Delete, tok, targets=targets)
        if self.at_name("raise"):
            self.advance()
            exc = cause = None
            if self.peek().kind not in ("NEWLINE", "END", "DEDENT") and \
                    not self.at_op(";"):
                exc = self.parse_expression()
                if self.at_name("from"):
                    self.advance()
                    cause = self.parse_expression()
            return self._node(Raise, tok, exc=exc, cause=cause)
        if self.at_name("elif", "else", "except", "finally"):
            self.error(f"{tok.value!r} without a matching block start", tok,
                       f"remove this {tok.value} or add its if/try above",
                       f"شيل {tok.value} ده أو ضيف الـif/try بتاعه فوقه")
        # Expression / assignment family.
        first = self._parse_value_list(allow_tuple=True)
        if self.at_op(":") and isinstance(first, (Name, Attribute,
                                                  Subscript)):
            _set_store(first)
            self.advance()
            annotation = self.parse_expression()
            value = None
            if self.at_op("="):
                self.advance()
                value = self._parse_value_list()
            return self._node(AnnAssign, tok, target=first,
                              annotation=annotation, value=value,
                              simple=1 if isinstance(first, Name) else 0)
        if self.peek().kind == "OP" and self.peek().value in _AUG_OPS:
            op_tok = self.advance()
            _set_store(first)
            value = self._parse_value_list()
            return self._node(AugAssign, tok, target=first,
                              op=_AUG_OPS[op_tok.value](), value=value)
        if self.at_op("="):
            _set_store(first)
            targets = [first]
            while self.at_op("="):
                self.advance()
                value = self._parse_value_list()
                if self.at_op("="):
                    _set_store(value)
                    targets.append(value)
                else:
                    return self._node(Assign, tok, targets=targets,
                                      value=value)
        return self._node(Expr, tok, value=first)

    def _parse_contract(self, tok):
        kind = self.advance().value
        start = self.peek()
        cond = self.parse_expression()
        end = self.tokens[self.pos - 1]
        text = self.source[start.start:end.end].strip()
        call = self._node(
            Call, tok,
            func=self._node(Name, tok, id=f"__onyx_{kind}__", ctx=Load()),
            args=[cond, self._node(Constant, tok, value=text)],
            keywords=[])
        return self._node(Expr, tok, value=call)

    def _parse_import_names(self):
        names = []
        while True:
            tok = self.peek()
            name = self.expect_name("a module name").value
            while self.at_op("."):
                self.advance()
                name += "." + self.expect_name("a module name").value
            asname = None
            if self.at_name("as"):
                self.advance()
                asname = self.expect_name("an alias name").value
            names.append(self._node(alias, tok, name=name,
                                    asname=asname))
            if self.at_op(","):
                self.advance()
                if self.at_op(")"):
                    break
                continue
            break
        return names

    def _parse_target_list(self):
        first = self._parse_target()
        if self.at_op(","):
            elts = [first]
            while self.at_op(","):
                self.advance()
                if self.at_name("in") or self.at_op(")", "]", ":"):
                    break
                elts.append(self._parse_target())
            return self._node(Tuple, self.peek(), elts=elts, ctx=Store())
        return first

    def _parse_target(self):
        tok = self.peek()
        if self.at_op("*"):
            self.advance()
            return self._node(Starred, tok, value=self._parse_target(),
                              ctx=Store())
        if self.at_op("("):
            self.advance()
            if self.at_op(")"):
                self.advance()
                return self._node(Tuple, tok, elts=[], ctx=Store())
            inner = self._parse_target_list()
            self.expect_op(")")
            return inner
        if self.at_op("["):
            self.advance()
            elts = []
            while not self.at_op("]"):
                elts.append(self._parse_target())
                if self.at_op(","):
                    self.advance()
                    continue
                break
            self.expect_op("]")
            return self._node(List, tok, elts=elts, ctx=Store())
        expr = self._parse_postfix(self._parse_atom())
        if isinstance(expr, Propagate):
            self.error("cannot assign to expr? (error propagation "
                       "is a value, not a target)", tok,
                       "assign to a plain variable, field or index; "
                       "use expr? on the right-hand side",
                       "اسند لمتغير أو حقل أو فهرس بسيط؛ "
                       "واستعمل expr? في الطرف اليمين")
        return expr

    def _parse_value_list(self, allow_tuple=False):
        first = self.parse_expression()
        if self.at_op(","):
            elts = [first]
            while self.at_op(","):
                self.advance()
                if self.peek().kind in ("NEWLINE", "END", "DEDENT") or \
                        self.at_op(";", ")", "]", "}", "="):
                    break
                elts.append(self.parse_expression())
            tok = self.peek()
            return self._node(Tuple, tok, elts=elts, ctx=Load())
        return first

    # -- expressions ----------------------------------------------------------
    def parse_expression(self):
        tok = self.peek()
        self._enter(tok)
        try:
            if self.at_name("lambda"):
                return self._parse_lambda(tok)
            if self.at_name("yield"):
                self.advance()
                if self.at_name("from"):
                    self.advance()
                    return self._node(YieldFrom, tok,
                                      value=self.parse_expression())
                value = None
                if self.peek().kind not in ("NEWLINE", "END", "DEDENT") and \
                        not self.at_op(";", ")", "]", "}", ",", ":"):
                    value = self._parse_value_list()
                return self._node(Yield, tok, value=value)
            body = self._parse_or()
            if self.at_name("if"):
                self.advance()
                test = self._parse_or()
                if not self.at_name("else"):
                    self.error("a conditional expression needs else",
                               fix_en="write: a if condition else b",
                               fix_ar="اكتب: a if condition else b")
                self.advance()
                orelse = self.parse_expression()
                return self._node(IfExp, tok, test=test, body=body,
                                  orelse=orelse)
            return body
        finally:
            self._leave()

    def _parse_lambda(self, tok):
        self.advance()
        args = self._parse_params(end_op=":") \
            if not self.at_op(":") else arguments(
            posonlyargs=[], args=[], vararg=None, kwonlyargs=[],
            kw_defaults=[], kwarg=None, defaults=[])
        self.expect_op(":", "add : after the lambda parameters",
                       "ضيف : بعد وسائط lambda")
        body = self.parse_expression()
        return self._node(Lambda, tok, args=args, body=body)

    def _parse_or(self):
        tok = self.peek()
        first = self._parse_and()
        if not self.at_name("or"):
            return first
        values = [first]
        while self.at_name("or"):
            self.advance()
            values.append(self._parse_and())
        return self._node(BoolOp, tok, op=Or(), values=values)

    def _parse_and(self):
        tok = self.peek()
        first = self._parse_not()
        if not self.at_name("and"):
            return first
        values = [first]
        while self.at_name("and"):
            self.advance()
            values.append(self._parse_not())
        return self._node(BoolOp, tok, op=And(), values=values)

    def _parse_not(self):
        tok = self.peek()
        if self.at_name("not"):
            self.advance()
            operand = self._parse_not()
            return self._node(UnaryOp, tok, op=Not(), operand=operand)
        return self._parse_comparison()

    def _parse_comparison(self):
        start_tok = self.peek()
        left = self._parse_bitor()
        ops, comparators = [], []
        while True:
            tok = self.peek()
            if tok.kind == "OP" and tok.value in _CMP_OPS:
                self.advance()
                ops.append(_CMP_OPS[tok.value]())
            elif self.at_name("in"):
                self.advance()
                ops.append(In())
            elif self.at_name("is"):
                self.advance()
                if self.at_name("not"):
                    self.advance()
                    ops.append(IsNot())
                else:
                    ops.append(Is())
            elif self.at_name("not") and self.peek(1).kind == "NAME" and \
                    self.peek(1).value == "in":
                self.advance()
                self.advance()
                ops.append(NotIn())
            else:
                break
            comparators.append(self._parse_bitor())
        if not ops:
            return left
        return self._node(Compare, start_tok, left=left, ops=ops,
                          comparators=comparators)

    def _binary_level(self, sub, ops):
        left = sub()
        tok = self.tokens[self.pos]
        while tok.kind == "OP" and tok.value in ops:
            op_tok = self.advance()
            right = sub()
            left = self._node(BinOp, op_tok, left=left,
                              op=ops[op_tok.value](), right=right)
            tok = self.tokens[self.pos]
        return left

    def _parse_bitor(self):
        return self._binary_level(self._parse_bitxor, _BITOR_OPS)

    def _parse_bitxor(self):
        return self._binary_level(self._parse_bitand, _BITXOR_OPS)

    def _parse_bitand(self):
        return self._binary_level(self._parse_shift, _BITAND_OPS)

    def _parse_shift(self):
        return self._binary_level(self._parse_arith, _SHIFT_OPS)

    def _parse_arith(self):
        return self._binary_level(self._parse_term, _ARITH_OPS)

    def _parse_term(self):
        return self._binary_level(self._parse_factor, _TERM_OPS)

    def _parse_factor(self):
        tok = self.peek()
        if self.at_op("+", "-", "~"):
            self.advance()
            self._enter(tok)
            try:
                operand = self._parse_factor()
            finally:
                self._leave()
            op = {"+": UAdd, "-": USub, "~": Invert}[tok.value]()
            return self._node(UnaryOp, tok, op=op, operand=operand)
        if self.at_name("await"):
            self.advance()
            return self._node(Await, tok, value=self._parse_factor())
        return self._parse_power()

    def _parse_power(self):
        base = self._parse_postfix(self._parse_atom())
        if self.at_op("**"):
            op_tok = self.advance()
            self._enter(op_tok)
            try:
                exponent = self._parse_factor()
            finally:
                self._leave()
            return self._node(BinOp, op_tok, left=base, op=Pow(),
                              right=exponent)
        return base

    def _parse_postfix(self, node):
        while True:
            tok = self.peek()
            if self.at_op("."):
                self.advance()
                attr = self.peek()
                if attr.kind != "NAME":
                    self.error("expected an attribute name after .", attr,
                               "write .name after the dot",
                               "اكتب اسم بعد النقطة")
                self.advance()
                node = self._node(Attribute, tok, value=node,
                                  attr=attr.value, ctx=Load())
            elif self.at_op("("):
                node = self._parse_call(node, tok)
            elif self.at_op("["):
                node = self._parse_subscript(node, tok)
            elif self.at_op("?"):
                # Error propagation binds as tightly as a call or
                # index: a + f()? is a + (f()?), and d[k]? / r?
                # propagate the result those produce.  Whether the
                # current function may propagate is a type-checker
                # question (its return type must be a result).
                self.advance()
                node = self._node(Propagate, tok, value=node)
            else:
                return node

    def _parse_call(self, func, tok):
        self.advance()  # (
        args, keywords = [], []
        while not self.at_op(")"):
            if self.at_op("**"):
                star_tok = self.advance()
                keywords.append(self._node(
                    keyword, star_tok, arg=None,
                    value=self.parse_expression()))
            elif self.at_op("*"):
                star_tok = self.advance()
                args.append(self._node(Starred, star_tok,
                                       value=self.parse_expression(),
                                       ctx=Load()))
            elif self.peek().kind == "NAME" and \
                    self.peek().value not in KEYWORDS and \
                    self.peek(1).kind == "OP" and \
                    self.peek(1).value == "=":
                key = self.advance()
                self.advance()
                keywords.append(self._node(
                    keyword, key, arg=key.value,
                    value=self.parse_expression()))
            else:
                value = self.parse_expression()
                if self.at_name("for"):
                    generators = self._parse_generators()
                    value = self._node(GeneratorExp, tok, elt=value,
                                       generators=generators)
                args.append(value)
            if self.at_op(","):
                self.advance()
                continue
            break
        self.expect_close(")", tok, "close the call with )", "اقفل الاستدعاء بـ)")
        return self._node(Call, tok, func=func, args=args, keywords=keywords)

    def _parse_subscript(self, value, tok):
        self.advance()  # [
        parts = []
        while True:
            if self.at_op(":") or self._slice_ahead():
                parts.append(self._parse_slice())
            else:
                parts.append(self.parse_expression())
            if self.at_op(","):
                self.advance()
                if self.at_op("]"):
                    break
                continue
            break
        self.expect_close("]", tok, "close the index with ]", "اقفل الفهرس بـ]")
        if len(parts) == 1:
            index = parts[0]
        else:
            index = self._node(Tuple, tok, elts=parts, ctx=Load())
        return self._node(Subscript, tok, value=value, slice=index,
                          ctx=Load())

    def _slice_ahead(self):
        # expr ':' at bracket depth 0 before the closing ] means a slice.
        depth = 0
        idx = self.pos
        while idx < len(self.tokens):
            tok = self.tokens[idx]
            if tok.kind == "OP":
                if tok.value in "([{":
                    depth += 1
                elif tok.value in ")]}":
                    if depth == 0:
                        return False
                    depth -= 1
                elif tok.value == ":" and depth == 0:
                    return True
                elif tok.value == "," and depth == 0:
                    return False
            elif tok.kind in ("NEWLINE", "END"):
                return False
            idx += 1
        return False

    def _parse_slice(self):
        tok = self.peek()
        lower = None
        if not self.at_op(":"):
            lower = self.parse_expression()
        self.expect_op(":")
        upper = step = None
        if not self.at_op(":", "]", ","):
            upper = self.parse_expression()
        if self.at_op(":"):
            self.advance()
            if not self.at_op("]", ","):
                step = self.parse_expression()
        return self._node(Slice, tok, lower=lower, upper=upper, step=step)

    def _parse_generators(self):
        generators = []
        while self.at_name("for") or self.at_name("async"):
            is_async = 0
            if self.at_name("async"):
                self.advance()
                is_async = 1
            tok = self.peek()
            if not self.at_name("for"):
                self.error("expected 'for' in the comprehension",
                           fix_en="write: [x for x in xs]",
                           fix_ar="اكتب: [x for x in xs]")
            self.advance()
            target = self._parse_target_list()
            _set_store(target)
            if not self.at_name("in"):
                self.error("expected 'in' in the comprehension",
                           fix_en="write: [x for x in xs]",
                           fix_ar="اكتب: [x for x in xs]")
            self.advance()
            iterable = self._parse_or()
            ifs = []
            while self.at_name("if"):
                self.advance()
                ifs.append(self._parse_or())
            generators.append(self._node(
                comprehension, tok, target=target, iter=iterable, ifs=ifs,
                is_async=is_async))
        return generators

    def _parse_atom(self):
        tok = self.peek()
        if tok.kind == "NUMBER":
            self.advance()
            return self._node(Constant, tok, value=tok.value)
        if tok.kind == "STRING":
            return self._parse_string_atom()
        if tok.kind == "NAME":
            if tok.value in ("True", "False", "None"):
                self.advance()
                value = {"True": True, "False": False, "None": None}[tok.value]
                return self._node(Constant, tok, value=value)
            if tok.value in KEYWORDS:
                self.error(f"unexpected keyword {tok.value!r}", tok,
                           "a keyword cannot be used as a value here",
                           "الكلمة المحجوزة ما تنفعش قيمة هنا")
            self.advance()
            if self.at_op(":="):
                self.advance()
                target = self._node(Name, tok, id=tok.value, ctx=Store())
                return self._node(NamedExpr, tok, target=target,
                                  value=self.parse_expression())
            return self._node(Name, tok, id=tok.value, ctx=Load())
        if self.at_op("("):
            return self._parse_paren(tok)
        if self.at_op("["):
            return self._parse_list(tok)
        if self.at_op("{"):
            return self._parse_dict_set(tok)
        if self.at_op("..."):
            self.advance()
            return self._node(Constant, tok, value=Ellipsis)
        if self.at_op("*"):
            self.advance()
            return self._node(Starred, tok,
                              value=self._parse_postfix(self._parse_atom()),
                              ctx=Load())
        self.error(f"expected an expression, found {self._describe(tok)}",
                   tok, "write a value here (number, string, name, ...)",
                   "اكتب قيمة هنا (رقم، نص، اسم، ...)")

    def _parse_string_atom(self):
        # Implicit concatenation of adjacent string literals, f-strings
        # included, matching CPython.
        parts = []
        saw_fstring = False
        first_tok = self.peek()
        while self.peek().kind == "STRING":
            tok = self.advance()
            if isinstance(tok.value, JoinedStr):
                saw_fstring = True
                parts.extend(tok.value.values)
            else:
                parts.append(self._node(Constant, tok, value=tok.value))
        if len(parts) == 1 and isinstance(parts[0], Constant) and \
                not saw_fstring:
            return parts[0]
        if not saw_fstring and all(
                isinstance(p, Constant) and isinstance(p.value, str)
                for p in parts):
            return self._node(Constant, first_tok,
                              value="".join(p.value for p in parts))
        if parts and all(isinstance(p, Constant)
                         and isinstance(p.value, bytes) for p in parts):
            return self._node(Constant, first_tok,
                              value=b"".join(p.value for p in parts))
        if any(isinstance(p, Constant) and isinstance(p.value, bytes)
               for p in parts):
            self.error("cannot mix bytes and string literals", first_tok,
                       "use one kind of string", "استعمل نوع نص واحد")
        values = []
        for part in parts:
            if isinstance(part, Constant) and values and \
                    isinstance(values[-1], Constant):
                values[-1] = self._node(
                    Constant, first_tok,
                    value=values[-1].value + part.value)
            else:
                values.append(part)
        return self._node(JoinedStr, first_tok, values=values)

    def _parse_paren(self, tok):
        self.advance()  # (
        if self.at_op(")"):
            self.advance()
            return self._node(Tuple, tok, elts=[], ctx=Load())
        first = self.parse_expression()
        if self.at_name("for"):
            generators = self._parse_generators()
            self.expect_close(")", tok, "close the generator with )",
                              "اقفل المولّد بـ)")
            return self._node(GeneratorExp, tok, elt=first,
                              generators=generators)
        if self.at_op(","):
            elts = [first]
            while self.at_op(","):
                self.advance()
                if self.at_op(")"):
                    break
                if self.at_op("*"):
                    star = self.advance()
                    elts.append(self._node(
                        Starred, star, value=self.parse_expression(),
                        ctx=Load()))
                else:
                    elts.append(self.parse_expression())
            self.expect_close(")", tok, "close the tuple with )",
                              "اقفل الـtuple بـ)")
            return self._node(Tuple, tok, elts=elts, ctx=Load())
        self.expect_close(")", tok, "close the parenthesis with )",
                          "اقفل القوس بـ)")
        return first

    def _parse_list(self, tok):
        self.advance()  # [
        elts = []
        while not self.at_op("]"):
            if self.at_op("*"):
                star = self.advance()
                elts.append(self._node(Starred, star,
                                       value=self.parse_expression(),
                                       ctx=Load()))
            else:
                elts.append(self.parse_expression())
            if len(elts) == 1 and self.at_name("for"):
                generators = self._parse_generators()
                self.expect_op("]", "close the comprehension with ]",
                               "اقفل الـcomprehension بـ]")
                return self._node(ListComp, tok, elt=elts[0],
                                  generators=generators)
            if self.at_op(","):
                self.advance()
                continue
            break
        self.expect_close("]", tok, "close the list with ]", "اقفل القائمة بـ]")
        return self._node(List, tok, elts=elts, ctx=Load())

    def _parse_dict_set(self, tok):
        self.advance()  # {
        if self.at_op("}"):
            self.advance()
            return self._node(Dict, tok, keys=[], values=[])
        keys, values, elts = [], [], []
        is_dict = None
        while not self.at_op("}"):
            if self.at_op("**"):
                self.advance()
                keys.append(None)
                values.append(self.parse_expression())
                is_dict = True
            else:
                first = self.parse_expression()
                if self.at_op(":"):
                    self.advance()
                    value = self.parse_expression()
                    if is_dict is False:
                        self.error("cannot mix set and dict entries", tok)
                    is_dict = True
                    keys.append(first)
                    values.append(value)
                    if len(keys) == 1 and self.at_name("for"):
                        generators = self._parse_generators()
                        self.expect_op("}")
                        return self._node(DictComp, tok, key=first,
                                          value=value,
                                          generators=generators)
                else:
                    if is_dict:
                        self.error("cannot mix dict and set entries", tok)
                    is_dict = False
                    elts.append(first)
                    if len(elts) == 1 and self.at_name("for"):
                        generators = self._parse_generators()
                        self.expect_op("}")
                        return self._node(SetComp, tok, elt=first,
                                          generators=generators)
            if self.at_op(","):
                self.advance()
                continue
            break
        self.expect_op("}", "close with }", "اقفل بـ}")
        if is_dict:
            return self._node(Dict, tok, keys=keys, values=values)
        return self._node(Set, tok, elts=elts)


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------
def parse_module(source, onyx_syntax=True):
    """Parse a whole ONYX file -> (Module, [(test_name, line), ...])."""
    parser = Parser(source, onyx_syntax=onyx_syntax)
    return parser.parse_module(), parser.test_names


def parse_expression(source, line_offset=0, col_offset=0):
    # A sub-source (f-string field, ui text/literal), never a whole
    # file: a BOM here is stray, not the file's one allowed BOM.
    parser = Parser(source, onyx_syntax=False, line_offset=line_offset,
                    col_offset=col_offset, allow_bom=False)
    expr = parser.parse_expression()
    if parser.peek().kind not in ("NEWLINE", "END"):
        parser.error(f"unexpected {parser._describe(parser.peek())} "
                     "after the expression")
    return expr


def parse_statements(source, line_offset=0):
    # A ui action body, never a whole file: same BOM rule as
    # parse_expression.
    parser = Parser(source, onyx_syntax=False, line_offset=line_offset,
                    allow_bom=False)
    return parser.parse_module().body


def literal_value(source, line_offset=0, col_offset=0):
    """Value of a plain literal (UI state/props), or raise syntax error.

    line_offset/col_offset map errors back to the literal's position in
    the original file (ui state/props)."""
    leading = len(source) - len(source.lstrip())
    expr = parse_expression(source.strip(), line_offset=line_offset,
                            col_offset=col_offset + leading)
    if isinstance(expr, Constant) and isinstance(
            expr.value, (int, float, bool, str)):
        return expr.value
    if isinstance(expr, UnaryOp) and isinstance(expr.op, (USub, UAdd)) and \
            isinstance(expr.operand, Constant) and isinstance(
                expr.operand.value, (int, float)) and not isinstance(
                expr.operand.value, bool):
        value = expr.operand.value
        return -value if isinstance(expr.op, USub) else value
    raise _syntax("not a plain literal", line_offset + 1,
                  col_offset + leading + 1,
                  "write a number, True/False or a quoted string",
                  "اكتب رقم أو True/False أو نص بين علامات تنصيص")
