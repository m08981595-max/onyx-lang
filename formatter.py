#!/usr/bin/env python3
"""ONYX formatter (milestone 5, slice 5.2 preparation).

Conservative source rewriting (design section 5, option b): the IR
drops comments and trivia, so this formatter never reprints the IR.
It lexes with the real frontend lexer, keeps every token's raw text
byte-for-byte (names keep their spelling, numbers keep ``1_000``,
strings keep their quotes and contents, f-string fields keep their
inner spacing), keeps every comment attached to the line or block it
was attached to, and changes whitespace only:

- 4-space indent per block level, no tabs in the output;
- one space around binary operators and after commas, none before
  ``:``/``,``/closing brackets, none inside brackets, none around a
  slice colon, none around ``=`` in keyword arguments, parameter
  defaults and ui properties, spaces around assignment ``=``;
- at most one blank line anywhere, exactly one blank line before a
  top-level ``def`` (``async def`` included)/``struct``/``enum``/
  ``ui``/``test`` (or the comment block attached to it) and after
  such a block ends, no blank line after a block opener or before
  a dedent;
- line limit 100 Unicode characters: a longer line breaks at the
  commas of a bracket group (one element per line, fixed +4
  continuation indent, a single long element included) or before
  binary/word operators (``and``/``or``/``in``/``is``), ternary and
  comprehension keywords, before an attribute dot or ``?.``,
  before/after a keyword-argument/default
  ``=``, a walrus ``:=``, an augmented assignment (``+=`` and
  kin, ``**=`` included) or a linking ``as``/``from`` wherever
  it sits (``async with``, a suite before ``raise ... from``
  included), or after top-level commas/semicolons,
  with an explicit ``\\`` continuation where brackets do not
  already continue the line; the comma/backslash a break adds
  counts against the limit; a dict/slice/annotation colon and
  the ``import`` keyword are natural breaks too.  When breaking
  before an operator/keyword cannot fit (the operator plus a
  near-limit operand exceeds the limit on the continuation
  line) but breaking after it can, the break goes after the
  operator (a unary ``-``/``~``/``+`` and a call ``*``/``**``
  included) or after a header keyword (``while``/``elif``/
  ``if``/``for``/``async``/``del``/``mut``/``match``/
  ``class``/``struct``/``enum``/``requires``/``ensures``/
  ``from``/``else``/``and``/``or``/``except``/``case``/
  ``with``/``as``/``global``/``nonlocal``/``lambda``/
  ``test``/``def``) instead, a suite/lambda/annotation colon
  may break before the colon (``while <94>: pass``), a comma
  or semicolon may break before the punctuation
  (``[b<96>, c]``, an inline suite's ``; z = 1``), an empty
  bracket pair may break before its closer so the closer
  starts the tail line at the outer depth
  (``f(`` / ``)?.<97>``), and a packed run of
  closers may break before a closer; the before-break stays
  the preferred shape whenever it fits.  When no candidate
  fits, a suite header may instead split at its colon
  keeping the atom and colon together (``while <96>: pass``
  at 101, not split before the colon at 102; ``except``/
  ``as`` and a suite inside a block included), never as a
  restyle of a fitting line; a comment in the suite body
  (or head) does not block that split -- head and body
  render as their own logical lines, comment in place.
  An author segment
  that itself starts with an operator or linking word
  (``+ <95>``, ``else <94>``) breaks after that operator,
  there being no break-before cut inside the segment, and a
  segment starting with a comma, semicolon, colon or ``?.``
  (a ``, <95>`` element, an inline-suite ``; <94>()``, a
  slice/dict ``: <96>``, a ``?.<95>`` chain) breaks after
  that punctuation,
  with the continuation slash where brackets do not
  already continue the line.  A long
  string/name is never cut, a segment holding a multi-line
  string wraps the code around it (its interior content
  lines are content, not counted against the limit, and a
  trailing comment after it stays on its last line), a ui
  structural line (window/state/
  element/action header -- the ui parser reads physical lines,
  so a ``\\`` continuation there is not ui syntax) is never
  wrapped, and a line with no natural break (or only an
  over-long trailing comment) stays long;
- a bracket group written across lines joins onto one line when it
  fits the limit and holds no comment; otherwise the author's
  segments stay, reindented by exploded-group level (a lone
  element by its bracket depth, grouped/mid-element segments at
  their grouping level), and each segment wraps canonically --
  the two agree, which is what makes formatting idempotent;
- ``;``-separated statements each get their own line, except
  inside an inline suite (``if x: a(); b()`` and the whole
  ``while``/``for``/``else``/``elif``/``def``/``test``/``struct``/
  ``enum``/``with``/``try``/``except``/``finally``/``case``
  family): there every ``;`` belongs to the suite, so the suite
  stays inline exactly as written in structure -- splitting it
  would move statements out of the suite and change semantics;
- CRLF/CR become LF and one leading BOM is dropped (declared in
  ``onx --help``; both show up in ``--diff``/``--check``);
- exactly one final newline (an empty file stays empty);
- import order, names, dead code and expressions are never touched:
  anything beyond whitespace belongs to ``onx fix``, not here.

The caller validates syntax first (``onx fmt`` parses the file,
ui block included, and refuses a broken file with the 5.0
diagnostic, writing nothing); this module only lexes, so a file
that lexes but does not parse must never reach it unvalidated.
Formatting is idempotent and semantics-preserving by construction:
the token stream and the comment texts are unchanged, which the
test suite proves on the corpus plus generated mangled files.
Two guards run on every format and refuse rather than hand back a
changed program: the token/comment signature must match on every
pass, and the result must be a verified fixed point -- the wrap
rules are aligned so one pass normally lands there (continuation
depth, recursive chunk wrapping and segment levels all agree
between the canonical wrap and the author-segment path), and
formatting iterates to that fixed point rather than refusing a
valid file when a pass still moves; only a cycle or
non-convergence refuses.  ``onx fmt``
adds a third, stronger guard before anything is written: the
formatted file must parse (ui block included) to the same IR and
ui spec as the original, line/column aside.
"""
import bisect
import heapq
import os
import re

import frontend as ir

LINE_LIMIT = 100
INDENT = "    "

_BINARY = {
    "+", "-", "*", "/", "//", "%", "**", "@", "<<", ">>", "&", "|",
    "^", "==", "!=", "<", "<=", ">", ">=", "->", ":=",
    "+=", "-=", "*=", "/=", "//=", "%=", "@=", "&=", "|=", "^=",
    "<<=", ">>=", "**=",
}
_AUGASSIGN = {op for op in _BINARY if op.endswith("=") and op not in
              ("==", "!=", "<=", ">=", ":=")}
_OPENERS = {"(": ")", "[": "]", "{": "}"}
_CLOSERS = {v: k for k, v in _OPENERS.items()}
# Keywords after which a +/-/~/* is unary/star, not binary.
_UNARY_PREV_NAMES = {
    "return", "if", "elif", "while", "for", "and", "or", "not",
    "in", "is", "assert", "yield", "await", "lambda", "case",
    "requires", "ensures", "else", "import", "from", "as",
}
_TOP_BLOCK_STARTERS = {"def", "struct", "enum", "ui", "test"}
# Logical lines starting with one of these own an inline suite
# after their first top-level colon: every ``;`` after that colon
# separates statements *inside* the suite, so none of them may
# become a newline at the suite's own depth.
_SUITE_STARTERS = {
    "if", "elif", "else", "while", "for", "def", "class",
    "struct", "enum", "test", "with", "try", "except",
    "finally", "match", "case", "async", "ui", "action",
}
# Word operators / keywords a long line may break before.
_WORD_BREAKS = {"and", "or", "in", "is", "if", "else", "for"}
# Links that, after a completed operand, continue that
# operand's expression instead of starting the element a
# preceding separator announced (see _level_after_segment):
# binary/comparison operators and infix word links.  The
# assignment-like links (``=``, ``:=``, augmented assignment)
# are absent on purpose: the name before them is a target
# or keyword, not a completed element, so ``k=h(`` and
# ``x := h(`` still seat as the separator's element.
_CANCEL_OPS = {
    "+", "-", "*", "/", "//", "%", "**", "@", "<<", ">>",
    "&", "|", "^", "==", "!=", "<", "<=", ">", ">=", "->",
}
_WORD_LINKS = {
    "and", "or", "if", "else", "in", "is", "for", "as",
    "from", "not",
}
# Prefix keywords: the operand (and any separator before
# the keyword) is still to come, so they neither complete
# an operand nor cancel a separator.
_PREFIX_WORDS = {
    "await", "yield", "return", "assert", "raise", "del",
    "global", "nonlocal", "pass", "break", "continue",
    "def", "class", "async", "with", "try", "except",
    "finally", "while", "elif", "import",
}
# Header keywords a long line may break *after* as a fallback
# (see _break_cuts): ``while <95-char name>:`` has no
# break-before that fits, but ``while \`` plus the name on the
# continuation line does.  ``def``/``with`` also count after
# ``async`` (``async def <90-char name>() -> int:``), and
# ``mut`` counts as a parameter modifier after ``(``/``,``
# (``def f(mut <92-char name>: list[int])`` breaks after
# ``mut``: the annotation colon cut alone leaves 101).
_HEADER_AFTER_BREAKS = {
    "while", "elif", "if", "for", "async", "del", "mut",
    "match", "class", "struct", "enum",
    "requires", "ensures", "from", "except", "case", "with",
    "global", "nonlocal", "test", "def",
}
# ``as``/``from`` carry break cuts wherever they link an
# operand to what follows (see _break_cuts_iter): keying
# them to the line starter hid the cut in ``async with
# a as <name>:`` and in a suite before ``raise e from
# <name>``, although the linking word is the same.
# Name tokens that can carry a break cut in _break_cuts_iter;
# any other name (the overwhelming majority in deep nesting)
# returns from the scan at once.
_NAME_CUT_WORDS = _HEADER_AFTER_BREAKS | _WORD_BREAKS | {
    "lambda", "as", "from", "import", "return", "assert",
    "raise", "yield", "await", "not",
}
# Previous tokens after which a cut may start a chunk at the
# atom itself (after a comma/operator/keyword/dot): used by
# the generalized lower bound in _WrapContext.
_CONT_PREV = _BINARY | _WORD_BREAKS | {
    ",", ":", ";", ".", "=", "not", "lambda", "import",
    "from", "as", "with", "except", "case", "while", "elif",
    "match", "class", "struct", "enum", "requires", "ensures",
    "global", "nonlocal", "test", "def", "return", "yield",
    "assert", "raise", "await", "if", "else", "for",
    "async", "del", "mut",
}


class _Tok:
    __slots__ = ("kind", "raw", "line")

    def __init__(self, kind, raw, line):
        self.kind = kind
        self.raw = raw
        self.line = line

    def __repr__(self):
        return f"_Tok({self.kind}, {self.raw!r})"


class _Item:
    """One logical line: code tokens, or one own-line comment."""

    __slots__ = ("depth", "tokens", "comment", "trailing",
                 "first_line", "last_line", "orig_indent",
                 "depth_at_pos", "no_wrap")

    def __init__(self, depth, first_line):
        self.depth = depth
        self.tokens = []
        self.comment = None       # own-line comment text
        self.trailing = None      # trailing comment text
        self.first_line = first_line
        self.last_line = first_line
        self.orig_indent = 0
        self.depth_at_pos = depth
        self.no_wrap = False

    @property
    def is_comment(self):
        return self.comment is not None

    def first_raw(self):
        return self.tokens[0].raw if self.tokens else None

    def block_starter(self):
        """The block keyword this line starts, or None:
        ``async def`` is a ``def`` block (blank-line policy
        included), not an ``async`` line.  ``test``/``struct``/
        ``enum`` are contextual names too (``test = 2``,
        ``struct.foo()``, ``enum[0] = 2`` are ordinary
        statements), so they count only in block shape --
        ``test "name":``, ``struct P:``, ``enum E:`` --
        never by first word alone."""
        if not self.tokens:
            return None
        toks = [t for t in self.tokens
                if not isinstance(t, _Item)]
        if not toks:
            return None
        first = toks[0].raw
        if first == "async" and len(toks) > 2 \
                and toks[1].raw == "def" \
                and toks[2].kind == "NAME":
            return "def"
        if first == "def":
            return "def" if len(toks) > 1 \
                and toks[1].kind == "NAME" else None
        if first == "test":
            return "test" if len(toks) > 1 \
                and toks[1].kind == "STRING" else None
        if first in ("struct", "enum", "ui"):
            if len(toks) > 2 and toks[1].kind == "NAME" \
                    and toks[2].raw in (":", "(", "["):
                return first
            return None
        return first


def _comments_in_gaps(source, tokens):
    """[(offset, line, text, orig_indent, own_line)] from the gaps.

    Gaps between lexer tokens are outside strings by construction,
    so a ``#`` there is a comment start.  ``own_line`` means only
    whitespace precedes it on its physical line.
    """
    comments = []
    bounds = [(0, tokens[0].start if tokens else len(source))]
    for prev, nxt in zip(tokens, tokens[1:]):
        bounds.append((prev.end, nxt.start))
    if tokens:
        bounds.append((tokens[-1].end, len(source)))
    line_starts = [0]
    for i, ch in enumerate(source):
        if ch == "\n":
            line_starts.append(i + 1)

    def line_of(offset):
        lo, hi = 0, len(line_starts)
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid
        return lo + 1, line_starts[lo]

    for start, end in bounds:
        i = start
        while i < end:
            hash_at = source.find("#", i, end)
            if hash_at < 0:
                break
            nl = source.find("\n", hash_at, end)
            stop = end if nl < 0 else nl
            text = source[hash_at:stop].rstrip(" \t\r\f") \
                .replace("\t", "    ")
            line, line_start = line_of(hash_at)
            before = source[line_start:hash_at]
            own = before.strip(" \t\f") == ""
            indent = len(before.expandtabs(8)) if own else 0
            comments.append((hash_at, line, text, indent, own))
            i = stop + 1
    return comments


def _build_items(source):
    """Lex and group into logical-line items with comments attached."""
    lexer = ir.Lexer(source)
    raw_tokens = lexer.tokenize()
    comments = _comments_in_gaps(source, raw_tokens)
    # Merge events by offset: tokens (INDENT/DEDENT/NEWLINE carry
    # the offset where the lexer emitted them) and comments.
    events = []
    for tok in raw_tokens:
        if tok.kind == "END":
            continue
        events.append((tok.start, 1, tok))
    for offset, line, text, indent, own in comments:
        events.append((offset, 0, (line, text, indent, own)))
    events.sort(key=lambda e: (e[0], e[1]))

    items = []
    depth = 0
    bracket = 0
    current = None
    # Inline-suite state of the current item, tracked as tokens
    # arrive (rescanning the item at every ``;`` made a long
    # inline suite quadratic): None = no code token yet, False =
    # first token is no suite starter, True = suite starter seen
    # but its top-level colon has not, "in" = colon seen, so a
    # ``;`` now separates suite statements.  The first top-level
    # colon of a line starting with a suite starter opens the
    # inline suite (parameter/annotation/dict/slice colons sit
    # inside brackets).
    suite_state = None
    suite_pos = 0  # code tokens seen in the current item
    suite_first = None

    def ensure(line):
        nonlocal current
        if current is None:
            current = _Item(depth, line)
            current.depth_at_pos = depth
        return current

    def flush():
        nonlocal current, suite_state, suite_pos
        if current is not None and (current.tokens or current.comment):
            items.append(current)
        current = None
        suite_state = None
        suite_pos = 0

    for _offset, is_token, payload in events:
        if not is_token:
            line, text, indent, own = payload
            # A trailing comment attaches to the physical line
            # the last token *ends* on: after a multi-line
            # string that is the string's last line, not the
            # line its opening quotes sit on -- comparing the
            # start line dropped the comment to its own line.
            last = current.tokens[-1] \
                if current is not None and current.tokens else None
            last_end = None
            if last is not None:
                last_end = last.last_line \
                    if isinstance(last, _Item) \
                    else last.line + last.raw.count("\n")
            if (not own and bracket == 0 and current is not None
                    and current.tokens
                    and last_end == line
                    and current.trailing is None):
                current.trailing = text
                current.last_line = line
            else:
                # Own-line comment (also a comment inside brackets
                # or after a semicolon): its own item, so it can
                # never be moved across code.  Inside a bracketed
                # logical line it rides as a segment of that line.
                if current is not None and current.tokens \
                        and bracket > 0:
                    seg = _Item(depth, line)
                    seg.comment = text
                    seg.orig_indent = indent
                    seg.depth_at_pos = depth
                    current.tokens.append(seg)
                    current.last_line = line
                else:
                    flush()
                    item = _Item(depth, line)
                    item.comment = text
                    item.orig_indent = indent
                    item.depth_at_pos = depth
                    items.append(item)
            continue
        tok = payload
        if tok.kind == "INDENT":
            depth += 1
        elif tok.kind == "DEDENT":
            depth -= 1
        elif tok.kind == "NEWLINE":
            flush()
        else:
            item = ensure(tok.line)
            raw = source[tok.start:tok.end]
            if tok.kind == "OP" and raw == ";" and bracket == 0 \
                    and suite_state != "in":
                # One statement per line; the semicolon itself is
                # whitespace-level punctuation and is dropped.
                # Inside an inline suite the semicolon is kept:
                # dropping it for a newline at this depth would
                # move the next statement out of the suite.
                flush()
                continue
            if suite_state is None:
                suite_state = raw in _SUITE_STARTERS
                suite_first = raw
            elif suite_state is True:
                # Contextual names are not suites by first
                # word alone: ``test: int = 2; y = 3`` is an
                # annotated assignment plus a second
                # statement (the ``;`` splits), while
                # ``test "t": a(); b()`` is a suite (it does
                # not).  Downgrade before the colon check, or
                # the annotation colon opens a phantom suite.
                if suite_pos == 1:
                    if suite_first == "test" \
                            and tok.kind != "STRING":
                        suite_state = False
                    elif suite_first in ("struct", "enum",
                                         "action") \
                            and tok.kind != "NAME":
                        suite_state = False
                    elif suite_first == "case" and raw in (
                            ":", "=", "(", "[", "."):
                        suite_state = False
                elif suite_pos == 2 and suite_first in (
                        "struct", "enum", "action") \
                        and raw not in (":", "(", "["):
                    suite_state = False
                if suite_state is True and tok.kind == "OP" \
                        and raw == ":" and bracket == 0:
                    suite_state = "in"
            suite_pos += 1
            if tok.kind == "OP":
                if raw in _OPENERS:
                    bracket += 1
                elif raw in _CLOSERS:
                    bracket -= 1
            item.tokens.append(_Tok(tok.kind, raw, tok.line))
            item.last_line = tok.line + raw.count("\n")
    flush()
    return items


def _is_unary(tokens, i):
    """True when tokens[i] (+/-/~/star) is unary/star position."""
    if i == 0:
        return True
    prev = tokens[i - 1]
    if isinstance(prev, _Item):
        return True
    if prev.kind == "OP":
        return prev.raw not in (")", "]", "}", "...", "?")
    if prev.kind == "NAME":
        return prev.raw in _UNARY_PREV_NAMES
    return False


def _lambda_param_eqs(tokens):
    """Indices of ``=`` that are lambda parameter defaults.

    A lambda head sits in no brackets of its own, so the
    bracket rule in _eq_nospace glued only the first default
    (``lambda a=1, b = 2: ...`` -- the comma before ``b``
    read as an ordinary separator).  Same frame walk as
    _lambda_colons: an ``=`` after a name while a lambda at
    this bracket depth still awaits its colon, with the name
    right after ``lambda``/``,``/``*``/``**``/``/``, is a
    parameter default however many parameters precede it.
    Linear in the token count."""
    eqs = set()
    frames = [[[], 0]]
    for i, tok in enumerate(tokens):
        if isinstance(tok, _Item):
            continue
        if tok.kind == "OP" and tok.raw in _OPENERS:
            frames.append([[], 0])
            continue
        if tok.kind == "OP" and tok.raw in _CLOSERS:
            if len(frames) > 1:
                frames.pop()
            continue
        stack, awaiting = frames[-1]
        if tok.kind == "NAME" and tok.raw == "lambda":
            stack.append(True)
            frames[-1][1] = awaiting + 1
        elif tok.kind == "OP" and tok.raw in (",", ":"):
            if awaiting:
                while stack and not stack[-1]:
                    stack.pop()
                if tok.raw == ":" and stack:
                    stack[-1] = False
                    frames[-1][1] = awaiting - 1
            else:
                stack.clear()
        elif tok.kind == "OP" and tok.raw == ";":
            stack.clear()
            frames[-1][1] = 0
        elif tok.kind == "OP" and tok.raw == "=" and awaiting \
                and i >= 2 \
                and not isinstance(tokens[i - 1], _Item) \
                and tokens[i - 1].kind == "NAME" \
                and not isinstance(tokens[i - 2], _Item) \
                and tokens[i - 2].raw in (
                    "lambda", ",", "*", "**", "/"):
            eqs.add(i)
    return eqs


def _eq_nospace(tokens, i, stack, param_eqs=()):
    """True for keyword-argument/default/ui-property ``=`` (no
    spaces): inside brackets after a name, or a ui property
    ``name=value`` following the element name / a previous
    property.  Assignment, annotated assignment (``x: int = 5``),
    subscript/attribute assignment and ``state name = value``
    keep spaces."""
    if i in param_eqs:
        return True
    if i == 0 or tokens[i - 1].kind != "NAME":
        return False
    if stack:
        before = tokens[i - 2] if i >= 2 else None
        return not (before is not None
                    and not isinstance(before, _Item)
                    and before.raw == ":")
    if tokens[0].raw == "state" and i == 2:
        return False
    before = tokens[i - 2] if i >= 2 else None
    return before is not None and not isinstance(before, _Item) and (
        before.kind in ("NAME", "STRING", "NUMBER")
        or before.raw in (")", "]"))


def _lambda_colons(tokens):
    """Indices of the colons that end a lambda head.

    A colon directly inside ``[`` is a slice colon (no space
    after it) unless it is a lambda's: ``[lambda x: a]`` and
    a lambda slice bound ``a[lambda x: x:2]`` take the space
    every other lambda colon takes, while ``a[lo:hi]`` keeps
    none, so spacing cannot decide from the bracket stack
    alone.  One frame per bracket
    depth holds that depth's lambda stack (True awaiting its
    colon, False in its body) and how many still await one,
    mirroring _level_after_segment: a comma or colon first ends
    any lambda bodies above the innermost awaiting lambda (a
    default's body, at a parameter comma or the outer colon),
    a comma/colon/semicolon with none awaiting ends every body
    at that depth, and closing a bracket discards its frame so
    a lambda inside never leaks out.  Linear in the token
    count, however many lambdas or brackets the line packs."""
    colons = set()
    frames = [[[], 0]]  # per depth: [lambda stack, awaiting]
    for i, tok in enumerate(tokens):
        if isinstance(tok, _Item):
            continue
        if tok.kind == "OP" and tok.raw in _OPENERS:
            frames.append([[], 0])
            continue
        if tok.kind == "OP" and tok.raw in _CLOSERS:
            if len(frames) > 1:
                frames.pop()
            continue
        stack, awaiting = frames[-1]
        if tok.kind == "NAME" and tok.raw == "lambda":
            stack.append(True)
            frames[-1][1] = awaiting + 1
        elif tok.kind == "OP" and tok.raw in (",", ":"):
            if awaiting:
                while stack and not stack[-1]:
                    stack.pop()
                if tok.raw == ":":
                    stack[-1] = False
                    frames[-1][1] = awaiting - 1
                    colons.add(i)
            else:
                stack.clear()
        elif tok.kind == "OP" and tok.raw == ";":
            stack.clear()
            frames[-1][1] = 0
    return colons


def _space_before(tokens, i, stack, lambda_colons=(),
                  param_eqs=()):
    """One space between tokens[i-1] and tokens[i]?  ``stack`` is
    the bracket stack ('(', '[', '{') open before tokens[i] and
    ``lambda_colons`` the _lambda_colons indices for the list."""
    prev, cur = tokens[i - 1], tokens[i]
    if isinstance(prev, _Item) or isinstance(cur, _Item):
        return False
    p, c = prev.raw, cur.raw
    if c in (",", ")", "]", "}", ";", "?"):
        return False
    if p in ("(", "[", "{"):
        return False
    if p == ";":
        return True
    if c == ".":
        # ``1 .bit_length()``: gluing the dot to the number
        # re-lexes as an invalid number, so the space stays.
        # A relative import's leading dot is not an attribute
        # dot either: ``from . import x``, never
        # ``from.import x``.
        return prev.kind == "NUMBER" or (p == "from"
                                         and i == 1)
    if p == ".":
        # ``from . import x`` / ``from .. import x``: the
        # import keyword after the leading dots (at most two;
        # a third is refused by the parser) takes its space,
        # unless a later ``import`` makes this one a module
        # name (``from .import import x`` stays glued, or the
        # meaning would change).  The lookahead stops at the
        # first later ``import``, so it stays short.
        if c == "import" and i in (2, 3) \
                and tokens[0].raw == "from" \
                and all(not isinstance(t, _Item)
                        and t.raw == "."
                        for t in tokens[1:i]):
            return not any(
                not isinstance(t, _Item) and t.raw == "import"
                for t in tokens[i + 1:])
        return False
    if c == ":":
        return False
    if p == ":":
        # Slice colon: no spaces either side.  Any other colon
        # (annotation, dict, case, lambda) takes one space
        # after, a lambda colon directly inside ``[`` included
        # (``[lambda x: a]``, not the slice ``a[lo:hi]``).
        if stack and stack[-1] == "[" \
                and i - 1 not in lambda_colons:
            return False
        return True
    if c == "=":
        return not _eq_nospace(tokens, i, stack, param_eqs)
    if p == "=":
        return not _eq_nospace(tokens, i - 1, stack,
                               param_eqs)
    if c in ("(", "["):
        # Call/subscript/generic: glued to a name, ), ] or a
        # literal; a space after a keyword or operator word.
        # ``def``/``class``/``struct``/``enum``/``test``/``ui``
        # never stand directly before a bracket in block
        # shape (a name or string intervenes), so a bracket
        # right after one is a call/subscript on the
        # contextual name and glues (``test(2)``,
        # ``enum[0]``); an attribute name glues likewise
        # (``a.test(1)``, ``a.match(1)``).
        if i >= 2 and not isinstance(tokens[i - 2], _Item) \
                and tokens[i - 2].raw == ".":
            return False
        if prev.kind == "NAME":
            return p in _UNARY_PREV_NAMES or p in (
                "match", "case", "return", "assert", "yield",
                "except", "with", "raise", "del")
        if prev.kind in ("STRING", "NUMBER"):
            return c == "["
        return p not in (")", "]", "}")
    if c == "{":
        # Dict/set display after a comma or binary operator
        # takes a space (``f(a, {b: c})``, ``a + {b: c}``),
        # as does a dict/set subject after ``match``/``case``
        # (``match {x: 1}:``, like ``match [x]:`` above);
        # after an opener it glues (handled above).
        return p == "," or p in _BINARY or (
            prev.kind == "NAME" and p in _UNARY_PREV_NAMES | {
                "return", "assert", "match", "case", "except",
                "with", "raise", "del"})
    if p == "@" and i == 1:
        return False  # decorator
    if c in ("+", "-", "~", "*", "**") and _is_unary(tokens, i):
        # Unary sign/star glues to its operand; a space separates
        # it from a preceding word (return -1, not ~x is glued
        # after not? no: `not -x` keeps the space via prev NAME).
        if p == ":" and stack and stack[-1] == "[" \
                and i - 1 not in lambda_colons:
            return False
        return prev.kind == "NAME" or p in _BINARY or p in (",", ":")
    if p in ("+", "-", "~", "*", "**") and _is_unary(tokens, i - 1):
        return False
    if c in _BINARY or p in _BINARY:
        return True
    # Word-like neighbours: name/name, name/string, string/name,
    # number/name (1 if ...), } else, ) -> handled above, etc.
    return True


def _render_tokens(tokens, stack=(), lo=0, hi=None,
                   lambda_colons=None, param_eqs=None):
    """Join tokens[lo:hi] with the spacing rules; ``stack`` is
    the bracket stack open before tokens[lo].  Lookback for
    spacing (ui properties, unary signs) sees the full list,
    as does ``lambda_colons`` (computed for the full list when
    not passed, so a segment starting at a lambda colon whose
    ``lambda`` sits in an earlier segment still spaces its
    body; _WrapContext passes its own set instead of paying
    a fresh scan per rendered range)."""
    if hi is None:
        hi = len(tokens)
    if lambda_colons is None:
        lambda_colons = _lambda_colons(tokens)
    if param_eqs is None:
        param_eqs = _lambda_param_eqs(tokens)
    out = []
    open_stack = list(stack)
    for i in range(lo, hi):
        tok = tokens[i]
        if isinstance(tok, _Item):
            continue
        if out and _space_before(tokens, i, open_stack,
                                 lambda_colons, param_eqs):
            out.append(" ")
        out.append(tok.raw)
        if tok.kind == "OP":
            if tok.raw in _OPENERS:
                open_stack.append(tok.raw)
            elif tok.raw in _CLOSERS and open_stack:
                open_stack.pop()
    return "".join(out)


class _WrapContext:
    """Per-item wrap state: prefix bracket stacks and a memo.

    ``nodes[i]`` is the bracket stack open before tokens[i] as a
    linked (bracket, parent) chain, so building it is linear
    however deep the nesting (materializing a tuple per token
    would be depth x tokens); ``stack_at`` materializes and
    caches one stack per index actually asked for.  The memo
    key is (lo, hi, depth, reserve, cap): the stack is
    determined by lo, so overlapping candidate explosions of
    nested groups -- trying the widest eight groups at every
    level of ``f(f(f(...)))`` used to branch exponentially --
    collapse to one computation per distinct range/depth,
    and the cap (see _wrap) keeps the depth dimension from
    running to the nesting depth itself.  Asking for
    the stack before every element/segment by rescanning from
    token 0 made a 5000-element list quadratic; here it is a
    lookup.

    Prefix sums of raw token lengths, spacing and multi-line
    tokens make the flat length of any range O(1): exploding
    one of many sibling groups (``f(a, b) + f(a, b) + ...``)
    re-wraps the whole tail at every level, and rendering that
    tail just to learn it exceeds the limit -- like scanning
    every bracket pair for the widest eight, or every output
    line for the candidate maximum -- made 4000 siblings
    quadratic.  A segment tree over the bracket pairs answers
    the widest-eight query in O(log n) per candidate instead.
    """

    __slots__ = ("tokens", "nodes", "depths", "cache",
                 "stack_cache", "pairs", "pair_opens", "commas",
                 "render_cache", "item_depth", "cuts_cache",
                 "slash_cache", "raw_prefix", "space_prefix",
                 "multiline_prefix", "pair_tree", "pair_tree_size",
                 "atom_tree", "lb_tree", "atom_tree_size",
                 "multiline_indices",
                 "bound_next_tree", "bound_base_tree",
                 "bound_prefix_tree", "depth_min_tree",
                 "depth_min_size", "atom_lens", "run_starts",
                 "run_lens", "atom_run_lens",
                 "atom_argmax_tree",
                 "run_argmax_tree", "atom_run_argmax_tree",
                 "empty_pairs", "empty_opens",
                 "run_max_units", "estimate_cache",
                 "multiline_first", "multiline_last",
                 "multiline_last_tree", "suite_cache",
                 "lambda_colons", "param_eqs")

    def __init__(self, tokens, item_depth=0):
        self.tokens = tokens
        # Block depth of the logical line being wrapped: a
        # continuation chunk sits at max(depth, item_depth + 1),
        # which is exactly the depth the author-segment path
        # assigns that continuation segment on the next format.
        self.item_depth = item_depth
        # Lambda colon indices for the spacing prefix sums
        # below and every render of a range of this list, so
        # the length model and the rendered text agree on the
        # space after a lambda colon inside ``[``.
        self.lambda_colons = _lambda_colons(tokens)
        self.param_eqs = _lambda_param_eqs(tokens)
        self.nodes = []
        self.depths = []
        self.raw_prefix = [0]
        self.space_prefix = [0]
        self.multiline_prefix = [0]
        self.multiline_indices = []
        # First/last physical fragment lengths of a
        # multi-line token (0 for any other token): the
        # code lines a wrap can move are the line the
        # token starts on (prefix + first fragment) and
        # the line it ends on (last fragment + suffix);
        # its interior content lines are never counted
        # or touched, so every length model below works
        # from these two numbers, never the content.
        self.multiline_first = []
        self.multiline_last = []
        node = None
        depth = 0
        open_at = []
        open_stack = []
        pairs = []
        commas = []
        for index, tok in enumerate(tokens):
            self.nodes.append(node)
            self.depths.append(depth)
            # Spacing before this token, exactly as
            # _render_tokens decides it (the stack open before
            # the token, full-list lookback); prefix-summed so
            # a range's flat length needs no rendering.
            space = 1 if index and _space_before(
                tokens, index, open_stack,
                self.lambda_colons, self.param_eqs) else 0
            self.space_prefix.append(
                self.space_prefix[-1] + space)
            if isinstance(tok, _Item):
                self.raw_prefix.append(self.raw_prefix[-1])
                self.multiline_prefix.append(
                    self.multiline_prefix[-1])
                self.multiline_first.append(0)
                self.multiline_last.append(0)
                continue
            self.raw_prefix.append(
                self.raw_prefix[-1] + len(tok.raw))
            newlines = tok.raw.count("\n")
            if newlines:
                self.multiline_first.append(
                    tok.raw.find("\n"))
                self.multiline_last.append(
                    len(tok.raw) - tok.raw.rfind("\n") - 1)
            else:
                self.multiline_first.append(0)
                self.multiline_last.append(0)
            self.multiline_prefix.append(
                self.multiline_prefix[-1]
                + (1 if newlines else 0))
            if newlines:
                self.multiline_indices.append(index)
            if tok.kind != "OP":
                continue
            if tok.raw in _OPENERS:
                node = (tok.raw, node)
                depth += 1
                open_at.append(index)
                open_stack.append(tok.raw)
            elif tok.raw in _CLOSERS and node is not None:
                node = node[1]
                depth -= 1
                if open_at:
                    pairs.append((open_at.pop(), index))
                if open_stack:
                    open_stack.pop()
            elif tok.raw == ",":
                commas.append(index)
        self.nodes.append(node)
        self.depths.append(depth)
        pairs.sort()
        self.pairs = pairs
        self.pair_opens = [open_i for open_i, _close in pairs]
        # Empty pairs for the fallback explosion in
        # _wrap_compute_gen (``f()`` / ``[]`` before a
        # postfix chain): they have no element to explode,
        # so the group loop skips them, but breaking before
        # the closer seats the tail at the outer depth.
        self.empty_pairs = [(open_i, close_i)
                            for open_i, close_i in pairs
                            if close_i == open_i + 1]
        self.empty_opens = [open_i for open_i, _close
                            in self.empty_pairs]
        self.commas = commas
        # Segment tree over pairs (by opening index) storing
        # the widest pair index per segment, ties to the
        # earliest opener: the same order the old nlargest
        # over every pair in the range produced.
        size = 1
        while size < len(pairs):
            size *= 2
        self.pair_tree_size = size
        tree = [-1] * (2 * size)
        for index in range(len(pairs)):
            tree[size + index] = index
        for index in range(size - 1, 0, -1):
            tree[index] = self._wider_pair(
                tree[2 * index], tree[2 * index + 1])
        self.pair_tree = tree
        # Atom lengths for the lower bound in lower_bound():
        # a token alone (the fallback before-comma /
        # before-semicolon cuts separate even those, like
        # the before-colon and before-``?.`` cuts), and
        # per token the best line-length bound when it cannot
        # sit on the first line (see lower_bound).  Segment
        # trees answer the range maximum in O(log n); scanning
        # the tail for it at every sibling level was the
        # quadratic no-candidate-fits cost.
        count = len(tokens)
        atom_lens = []
        lb_values = []
        # Generalized bound (depth > item_depth, an author
        # segment inside brackets): per token, the routes a
        # line containing its atom can take, as
        # (next, base, prefix) for _deep_bound.  ``next`` is
        # relative to the wrap depth (element/after-opener
        # line at depth+1, continuation chunk at depth, flat
        # chunk holding the opener), ``base`` is absolute (a
        # closer-descended line at item_depth holding the
        # nearest preceding closer), and ``prefix`` is the
        # before-closer line ``f(<atom`` at depth, which
        # greedy merging only produces when it fits the
        # limit -- above the limit that route does not
        # exist, which is exactly what lets the bound meet
        # the exploded-element candidate in a no-fit chain
        # inside brackets (``f(a*97) + f(a*97) + ...`` as an
        # author segment at depth 1: bound 105, not 103),
        # while a fitting chain (``f(a*93) + ...``, prefix
        # line 99) keeps a bound below the fitting chunk
        # candidate and is never pruned into 101.
        bound_next = []
        bound_base = []
        bound_prefix = []
        inf = 10 ** 9
        prev_closer = None
        for index, tok in enumerate(tokens):
            if isinstance(tok, _Item):
                atom_lens.append(0)
                lb_values.append(0)
                bound_next.append(0)
                bound_base.append(0)
                bound_prefix.append(inf)
                continue
            multiline = self.multiline_prefix[index + 1] \
                > self.multiline_prefix[index]
            atom_len = self.multiline_first[index] \
                if multiline else len(tok.raw)
            atom_end = index + 1
            atom_lens.append(atom_len)
            # Flat length from the nearest preceding closer
            # to this atom's end on the physical line the
            # atom starts on: for a multi-line atom that
            # line ends at its first fragment, so the
            # closer route measures prefix + first
            # fragment, never the content or last fragment
            # (which sit on later lines).  A multi-line
            # token between the closer and this atom puts
            # the closer on an earlier line entirely, so
            # that route does not exist.
            flat_prev = None
            if prev_closer is not None \
                    and not self.has_multiline(
                        prev_closer, index):
                if multiline:
                    flat_prev = self.flat_len(
                        prev_closer, index) \
                        + (self.space_prefix[index + 1]
                           - self.space_prefix[index]) \
                        + atom_len
                else:
                    flat_prev = self.flat_len(
                        prev_closer, atom_end)
            if tok.raw in _CLOSERS:
                # A closer may start a tail line at the
                # range's own depth.
                bound = atom_len
            else:
                bound = 4 + atom_len
                if flat_prev is not None:
                    bound = min(bound, flat_prev)
            lb_values.append(bound)
            prev = tokens[index - 1] if index else None
            if isinstance(prev, _Item):
                prev = None
            # Chars a flat chunk line holding this atom must
            # also carry after it: its closer (a comma or
            # semicolon after the closer breaks before the
            # punctuation, so it is not carried), or the
            # continuation slash before an operator chunk.
            # A multi-line atom carries none of it on the
            # line it starts on: the closer/slash attach
            # to its last fragment, a later line.
            extra = 0
            if not multiline and atom_end < count \
                    and not isinstance(
                    tokens[atom_end], _Item):
                nxt = tokens[atom_end]
                if nxt.raw in _CLOSERS:
                    extra = 1
                    if atom_end + 1 < count and not isinstance(
                            tokens[atom_end + 1], _Item):
                        after = tokens[atom_end + 1]
                        if after.raw in _BINARY \
                                or after.raw in (".", "=") \
                                or (after.kind == "NAME"
                                    and after.raw
                                    in _WORD_BREAKS | {"not"}):
                            extra += 2
                elif nxt.raw in _BINARY \
                        or nxt.raw in (".", "=") \
                        or (nxt.kind == "NAME"
                            and nxt.raw in _WORD_BREAKS | {"not"}):
                    extra = 2
            base = 4 * item_depth + flat_prev \
                if flat_prev is not None else inf
            if tok.raw in _CLOSERS:
                bound_next.append(4 + atom_len)
                bound_base.append(min(
                    base, 4 * item_depth + atom_len))
                bound_prefix.append(inf)
            elif prev is not None and prev.raw in _OPENERS:
                nxt_bound = min(4 + atom_len,
                                1 + atom_len + extra)
                if flat_prev is not None:
                    nxt_bound = min(nxt_bound, flat_prev)
                bound_next.append(nxt_bound)
                bound_base.append(base)
                bound_prefix.append(1 + atom_len)
            else:
                cont = prev is not None and (
                    prev.raw in _CONT_PREV
                    or (prev.kind == "STRING"
                        and tok.kind == "STRING"))
                nxt_bound = atom_len if cont \
                    else 4 + atom_len
                if flat_prev is not None:
                    nxt_bound = min(nxt_bound, flat_prev)
                bound_next.append(nxt_bound)
                bound_base.append(base)
                bound_prefix.append(inf)
            if tok.raw in _CLOSERS:
                prev_closer = index
        # Opener runs for the capacity bound in
        # lower_bound: a run token is an opener or a name
        # glued to the opener after it (``f(``), so every
        # line boundary inside a run falls after an opener
        # and raises the level by one.  ``run_starts[p]`` /
        # ``run_lens[p]`` describe the maximal run ending
        # just before tokens[p]; the argmax trees pick the
        # atom candidates worth evaluating the bound for
        # (largest atom, longest run, largest sum -- the
        # bound is valid for any atom, so a candidate the
        # trees miss only weakens it, never breaks it).
        # ``run_max_units[p]`` is the longest single unit
        # (``longname(``, ``[``) in that run: a run line
        # past the limit holds one such unit alone (see
        # _opener_run_bound), so its content capacity is
        # that unit, not the limit minus its indent.
        self.atom_lens = atom_lens
        self.run_starts = []
        self.run_lens = []
        self.run_max_units = []
        run_before = 0
        run_max_unit = 0
        for index, tok in enumerate(tokens):
            self.run_starts.append(index - run_before)
            self.run_lens.append(
                self.flat_len(index - run_before, index)
                if run_before else 0)
            self.run_max_units.append(
                run_max_unit if run_before else 0)
            nxt = tokens[index + 1] \
                if index + 1 < count else None
            if not isinstance(tok, _Item) \
                    and tok.raw in _OPENERS:
                prev = tokens[index - 1] if index else None
                if run_before and prev is not None \
                        and not isinstance(prev, _Item) \
                        and prev.kind == "NAME":
                    unit = self.flat_len(index - 1, index + 1)
                else:
                    unit = 1
                run_max_unit = max(run_max_unit, unit)
                run_before += 1
            elif not isinstance(tok, _Item) \
                    and tok.kind == "NAME" \
                    and nxt is not None \
                    and not isinstance(nxt, _Item) \
                    and nxt.raw in _OPENERS:
                run_before += 1
            else:
                run_before = 0
                run_max_unit = 0
        size = 1
        while size < count:
            size *= 2
        self.atom_tree_size = size
        self.atom_tree = self._max_tree(atom_lens, size)
        self.atom_argmax_tree = self._argmax_tree(
            atom_lens, size)
        self.run_argmax_tree = self._argmax_tree(
            self.run_lens, size)
        self.atom_run_lens = [atom + run for atom, run in zip(
            atom_lens, self.run_lens)]
        self.atom_run_argmax_tree = self._argmax_tree(
            self.atom_run_lens, size)
        self.multiline_last_tree = self._max_tree(
            self.multiline_last, size)
        self.lb_tree = self._max_tree(lb_values, size)
        self.bound_next_tree = self._max_tree(bound_next, size)
        self.bound_base_tree = self._max_tree(bound_base, size)
        self.bound_prefix_tree = self._max_tree(
            bound_prefix, size)
        # Minimum bracket depth in a range, for the
        # descent guard in lower_bound.
        size = 1
        while size < len(self.depths):
            size *= 2
        self.depth_min_size = size
        tree = [inf] * (2 * size)
        tree[size:size + len(self.depths)] = self.depths
        for index in range(size - 1, 0, -1):
            tree[index] = min(tree[2 * index],
                              tree[2 * index + 1])
        self.depth_min_tree = tree
        self.cache = {}
        self.estimate_cache = {}
        self.suite_cache = {}
        self.stack_cache = {}
        self.render_cache = {}
        self.cuts_cache = {}
        self.slash_cache = {}

    def _wider_pair(self, left, right):
        if left < 0:
            return right
        if right < 0:
            return left
        left_open, left_close = self.pairs[left]
        right_open, right_close = self.pairs[right]
        if (left_close - left_open, -left_open) >= \
                (right_close - right_open, -right_open):
            return left
        return right

    def flat_len(self, lo, hi):
        """len(_render_tokens(tokens, stack_at(lo), lo, hi))
        without rendering it."""
        if hi <= lo:
            return 0
        length = self.raw_prefix[hi] - self.raw_prefix[lo]
        if hi > lo + 1:
            length += self.space_prefix[hi] \
                - self.space_prefix[lo + 1]
        return length

    def has_multiline(self, lo, hi):
        return self.multiline_prefix[hi] \
            > self.multiline_prefix[lo]

    def flat_stats(self, lo, hi):
        """(first, other, last, multiline) physical code
        line lengths of a flat render of tokens[lo:hi],
        without indent and without rendering it: ``first``
        is the line the range starts on, ``last`` the
        line it ends on, ``other`` the longest junction
        line between two multi-line tokens (a last
        fragment, the code between, the next first
        fragment).  Interior content lines of a
        multi-line string are excluded -- they are the
        string's content, never touched and never counted
        against the limit -- so a multi-line atom is
        modelled by its first fragment on its starting
        line and its last fragment on its ending line,
        exactly the two lines a wrap can move.  With no
        multi-line token first == last == flat_len."""
        start = bisect.bisect_left(
            self.multiline_indices, lo)
        stop = bisect.bisect_left(
            self.multiline_indices, hi)
        if start == stop:
            length = self.flat_len(lo, hi)
            return length, 0, length, False
        first_i = self.multiline_indices[start]
        last_i = self.multiline_indices[stop - 1]
        first = self.flat_len(lo, first_i) \
            + (self.space_prefix[first_i + 1]
               - self.space_prefix[first_i]
               if first_i > lo else 0) \
            + self.multiline_first[first_i]
        last = self.multiline_last[last_i] \
            + (self.space_prefix[last_i + 2]
               - self.space_prefix[last_i + 1]
               if last_i + 1 < hi else 0) \
            + self.flat_len(last_i + 1, hi)
        other = 0
        for pos in range(start, stop - 1):
            left = self.multiline_indices[pos]
            right = self.multiline_indices[pos + 1]
            junction = self.multiline_last[left] \
                + (self.space_prefix[left + 2]
                   - self.space_prefix[left + 1]
                   if left + 1 < hi else 0) \
                + self.flat_len(left + 1, right) \
                + (self.space_prefix[right + 1]
                   - self.space_prefix[right]
                   if left + 1 < right else 0) \
                + self.multiline_first[right]
            other = max(other, junction)
        return first, other, last, True

    def range_stats(self, depth, lo, hi):
        """(longest line, last line length) of a flat
        render of tokens[lo:hi] seated at ``depth``,
        excluding multi-line string interior content
        (see flat_stats): the indent counts on the first
        physical line only, a last-fragment line carries
        no indent of its own."""
        first, other, last, multiline = self.flat_stats(
            lo, hi)
        longest = max(4 * depth + first, other,
                      last if multiline else 0)
        return longest, last if multiline \
            else 4 * depth + last

    def render(self, lo, hi):
        """_render_tokens for tokens[lo:hi], memoized: the
        flat/head/chunk renders of overlapping candidate
        ranges repeat the same ranges many times."""
        key = (lo, hi)
        cached = self.render_cache.get(key)
        if cached is None:
            cached = _render_tokens(
                self.tokens, self.stack_at(lo), lo, hi,
                self.lambda_colons, self.param_eqs)
            self.render_cache[key] = cached
        return cached

    def stack_at(self, index):
        cached = self.stack_cache.get(index)
        if cached is None:
            parts = []
            node = self.nodes[index]
            while node is not None:
                parts.append(node[0])
                node = node[1]
            cached = tuple(reversed(parts))
            self.stack_cache[index] = cached
        return cached

    @staticmethod
    def _max_tree(values, size):
        tree = [0] * (2 * size)
        tree[size:size + len(values)] = values
        for index in range(size - 1, 0, -1):
            tree[index] = max(tree[2 * index],
                              tree[2 * index + 1])
        return tree

    def _range_max(self, tree, lo, hi):
        size = self.atom_tree_size
        lo += size
        hi += size
        best = 0
        while lo < hi:
            if lo % 2:
                best = max(best, tree[lo])
                lo += 1
            if hi % 2:
                hi -= 1
                best = max(best, tree[hi])
            lo //= 2
            hi //= 2
        return best

    def atom_max(self, lo, hi):
        """Longest atom (single token) in range; a
        multi-line token's atom is its first fragment."""
        return self._range_max(self.atom_tree, lo, hi)

    def atom_bound(self, depth, lo, hi):
        """Lower bound on the longest line of any wrap
        of tokens[lo:hi] at ``depth`` from atoms alone:
        a token up to and including the first multi-line
        token sits on a line indented at least ``depth``
        (its first fragment, for that token), while a
        token after it may share the string's
        last-fragment line, which carries no indent, so
        only its own length (and the last fragments
        themselves) bound it there."""
        start = bisect.bisect_left(
            self.multiline_indices, lo)
        stop = bisect.bisect_left(
            self.multiline_indices, hi)
        prefix_hi = self.multiline_indices[start] + 1 \
            if start < stop else hi
        bound = 4 * depth + self.atom_max(lo, prefix_hi) \
            if lo < prefix_hi else 0
        if prefix_hi < hi:
            bound = max(bound, self.atom_max(prefix_hi, hi))
        if start < stop:
            bound = max(bound, self._range_max(
                self.multiline_last_tree, lo, hi))
        return bound

    @staticmethod
    def _argmax_tree(values, size):
        """Segment tree of argmax indices (ties earliest)."""
        tree = [-1] * (2 * size)
        for index in range(len(values)):
            tree[size + index] = index
        for index in range(size - 1, 0, -1):
            left, right = tree[2 * index], tree[2 * index + 1]
            if right < 0 or (left >= 0
                             and values[left] >= values[right]):
                tree[index] = left
            else:
                tree[index] = right
        return tree

    def _range_argmax(self, tree, values, lo, hi):
        size = self.atom_tree_size
        lo += size
        hi += size
        best = -1

        def consider(node):
            nonlocal best
            cand = tree[node]
            if cand >= 0 and (best < 0
                              or values[cand] > values[best]
                              or (values[cand] == values[best]
                                  and cand < best)):
                best = cand

        while lo < hi:
            if lo % 2:
                consider(lo)
                lo += 1
            if hi % 2:
                hi -= 1
                consider(hi)
            lo //= 2
            hi //= 2
        return best

    @staticmethod
    def _opener_run_bound(depth, preceding, atom_len,
                          max_unit=1):
        """Least longest-line M that can hold ``preceding``
        flat chars of opener run before an atom of
        ``atom_len``, the first line at ``depth``;
        ``max_unit`` is the run's longest single unit
        (``longname(`` is 9, ``f(`` is 2, ``[`` is 1).

        Every line before the atom's line ends with an
        opener, so it sits one level deeper than the line
        before: with k lines before the atom, they sit at
        levels depth..depth+k-1 and the atom at depth+k.
        A line holding only run chars is packed to the
        line limit (chunk merging stops there and a group
        head over the limit is not a candidate) -- unless
        its indent alone pushes a single unit past the
        limit, when that unit sits on the line anyway:
        exploding ``longname(`` 155 deep seats the atom
        at level 46 on a 269 line, with run lines of
        indent+9 reaching 189, so assuming every run line
        stays under 100 gave a ``bound`` of 280 above the
        269 optimum and could prune the optimal shape.
        The content capacity of line i under M is hence
        min(M-4(depth+i),
            max(min(100, M)-4(depth+i), max_unit)),
        plus M-4(depth+k)-atom_len of run chars on the
        atom's own line, which may itself pass the limit.
        Capacity grows with k while the next line's
        capacity exceeds the 4 chars of indent it costs
        the atom line, and the atom fits while
        4(depth+k)+atom_len <= M, which fixes the best k
        in O(1); feasibility is monotone in M, so binary
        search gives the bound.  This is what the plain
        atom bound missed in ``f(f(...<85>))`` at depth
        210: the atom alone suggests 89, but 420 chars of
        ``f(`` cannot be packed on lines at levels 0..3
        under 100, so the atom's line sits at level 5 at
        the shallowest and the bound is the exact optimum
        105 -- the fit search is pruned outright instead
        of exploring the capped space and then the
        uncapped one (14-35s)."""
        def feasible(limit):
            room = limit - 4 * depth
            if room < atom_len:
                return False
            packed = min(LINE_LIMIT, limit) - 4 * depth
            k_atom = (room - atom_len) // 4
            if max_unit > 4:
                k_cap = max(0, (room - 1) // 4)
            else:
                k_cap = max(0, (packed - 1) // 4)
            k = min(k_atom, k_cap)
            # Sum of the line capacities, in the three
            # regimes of the capacity formula: packed to
            # the limit, one whole unit, then the room
            # left under M itself.
            if packed >= max_unit:
                packed_lines = min(
                    k, (packed - max_unit) // 4 + 1)
            else:
                packed_lines = 0
            capacity = packed_lines * packed \
                - 2 * packed_lines * (packed_lines - 1)
            if room >= max_unit:
                unit_lines = min(
                    k, (room - max_unit) // 4 + 1)
            else:
                unit_lines = 0
            full = max(0, unit_lines - packed_lines)
            capacity += full * max_unit
            first = packed_lines + full
            rest = k - first
            if rest > 0:
                capacity += rest * room \
                    - 2 * rest * (first + k - 1)
            capacity += room - 4 * k - atom_len
            return capacity >= preceding

        low = 4 * depth + atom_len
        high = low + preceding
        while low < high:
            mid = (low + high) // 2
            if feasible(mid):
                high = mid
            else:
                low = mid + 1
        return low

    def _min_depth(self, lo, hi):
        """Minimum bracket depth at token positions lo..hi."""
        size = self.depth_min_size
        lo += size
        hi += size + 1
        best = 10 ** 9
        while lo < hi:
            if lo % 2:
                best = min(best, self.depth_min_tree[lo])
                lo += 1
            if hi % 2:
                hi -= 1
                best = min(best, self.depth_min_tree[hi])
            lo //= 2
            hi //= 2
        return best

    def _deep_bound(self, depth, lo, hi):
        """Max over tokens[lo:hi] of the generalized
        per-token bound (see __init__): the shortest line
        that can hold the token's atom in any wrap at
        ``depth > item_depth``.  Segment-tree traversal
        pruning nodes whose route maxima cannot beat the
        best leaf found, so a no-fit chain query is
        logarithmic, not a tail scan."""
        best = 0
        stack = [(1, 0, self.atom_tree_size)]
        while stack:
            node, node_lo, node_hi = stack.pop()
            if node_hi <= lo or hi <= node_lo:
                continue
            upper = min(
                4 * depth + self.bound_next_tree[node],
                self.bound_base_tree[node])
            prefix = self.bound_prefix_tree[node]
            if 4 * depth + prefix <= LINE_LIMIT:
                upper = min(upper, 4 * depth + prefix)
            if upper <= best:
                continue
            if node_hi - node_lo == 1:
                value = min(
                    4 * depth + self.bound_next_tree[node],
                    self.bound_base_tree[node])
                if 4 * depth + prefix <= LINE_LIMIT:
                    value = min(value, 4 * depth + prefix)
                best = max(best, value)
                continue
            mid = (node_lo + node_hi) // 2
            stack.append((2 * node + 1, mid, node_hi))
            stack.append((2 * node, node_lo, mid))
        return best

    def lower_bound(self, depth, lo, hi):
        """A lower bound on the longest line of any wrap of
        tokens[lo:hi] at ``depth``, or 0 when it does not
        apply.  Every line
        sits at depth or deeper; a token too far into the
        range for the first line sits either at depth+1 or
        deeper (element/continuation) or on a tail line at
        depth starting with a closer, whose length is at
        least the flat length from the nearest preceding
        closer to the token's atom end.  When the best
        candidate already meets this bound no other
        candidate can beat it, so the remaining group
        candidates and the whole tail cut/chunk scan are
        skipped: with an exploded element of 101 in every
        sibling, rescanning the tail at every level for a
        chunk candidate that could never beat 101 was
        quadratic.

        At ``depth > item_depth`` (an author segment inside
        brackets, an exploded element) the continuation
        depth is ``depth`` itself, not depth+1, so the
        bound generalizes per token route (see __init__ and
        _deep_bound): the same no-fit chain written as a
        segment inside ``[`` was quadratic while the
        top-level chain was pruned.  A range that closes
        brackets opened before it can descend to
        item_depth lines the routes do not model, so there
        only the first-line part of the bound applies.
        An atom behind a long opener run also carries the
        capacity bound of _opener_run_bound (atom plus the
        shallowest indent the run packing allows), which
        is what proves deep non-fitting nesting over the
        limit instead of leaving both searches to explore
        it.

        A multi-line token in range used to zero the
        whole bound, so mixed nesting around a
        multi-line string (``f([{k: [`` x37 around
        ``\"\"\"<85>\\n\"\"\"``) explored both searches
        unpruned (14-23s against 0.2-0.4s for the plain
        atom).  The bound now runs in full on the prefix
        up to and including the first multi-line token,
        whose atom is its first fragment and whose
        closer route measures that fragment's line (see
        __init__); tokens after it may share its
        last-fragment line, which carries no indent, so
        they contribute only their own atom length (and
        the last fragments theirs), never an indent they
        may not sit at.  The opener-run candidates are
        likewise restricted to the prefix: a run after
        the string can start on its last-fragment line
        at column ``len(last)``, not at ``depth``."""
        if lo >= hi:
            return 0
        start = bisect.bisect_left(
            self.multiline_indices, lo)
        stop = bisect.bisect_left(
            self.multiline_indices, hi)
        multi_i = self.multiline_indices[start] \
            if start < stop else None
        prefix_hi = multi_i + 1 if multi_i is not None \
            else hi
        # First index that cannot sit on the first line:
        # the first physical line's length (flat_stats'
        # ``first``) grows monotonically with i over the
        # prefix, ending at the multi-line token's first
        # fragment when there is one.
        first, last = lo, prefix_hi
        while first < last:
            mid = (first + last) // 2
            if mid == multi_i:
                line = self.flat_len(lo, mid) \
                    + (self.space_prefix[mid + 1]
                       - self.space_prefix[mid]
                       if mid > lo else 0) \
                    + self.multiline_first[mid]
            else:
                line = self.flat_len(lo, mid + 1)
            if 4 * depth + line > LINE_LIMIT:
                last = mid
            else:
                first = mid + 1
        bound = 0
        if lo < first:
            bound = max(bound, 4 * depth
                        + self.atom_max(lo, first))
        elif first == lo and lo < prefix_hi:
            # The first token sits on the first line however
            # long its atom is; only the rest is bound by the
            # not-first-line rule.
            bound = max(bound, 4 * depth
                        + self.atom_max(lo, lo + 1))
            first = lo + 1
        if first < prefix_hi:
            if depth <= self.item_depth:
                bound = max(bound, 4 * depth + self._range_max(
                    self.lb_tree, first, prefix_hi))
            elif self._min_depth(lo, prefix_hi) \
                    >= self.depths[lo]:
                bound = max(bound, self._deep_bound(
                    depth, first, prefix_hi))
        if prefix_hi < hi:
            bound = max(bound,
                        self.atom_max(prefix_hi, hi))
        if multi_i is not None:
            bound = max(bound, self._range_max(
                self.multiline_last_tree, lo, hi))
        # Opener-run capacity bound (see _opener_run_bound):
        # an atom behind a long ``f(f(f(...`` run cannot
        # sit at the shallow indent the atom bound assumes,
        # because packing the run raises the level line by
        # line.  The run counted is the part inside this
        # range -- a run starting before ``lo`` contributes
        # only from ``lo``, and a prefix before the run
        # inside the range can only share the first line
        # or push the run deeper, so counting the run from
        # ``depth`` with a full first line stays a bound.
        candidates = {
            self._range_argmax(
                self.atom_argmax_tree, self.atom_lens,
                lo, prefix_hi),
            self._range_argmax(
                self.run_argmax_tree, self.run_lens,
                lo, prefix_hi),
            self._range_argmax(
                self.atom_run_argmax_tree,
                self.atom_run_lens, lo, prefix_hi),
        }
        for index in candidates:
            if index < 0:
                continue
            run_start = max(lo, self.run_starts[index])
            if run_start >= index:
                continue
            bound = max(bound, self._opener_run_bound(
                depth, self.flat_len(run_start, index),
                self.atom_lens[index],
                self.run_max_units[index]))
        return bound


def _needs_slash(tokens, ctx, index):
    """True when a chunk/segment starting at tokens[index]
    needs an explicit ``\\`` on the previous line: brackets do
    not already continue it, or it starts with an operator
    (the canonical wrap puts the slash there and the segment
    path must restore exactly that).  A value chunk after a
    dict/slice colon inside brackets continues implicitly, as
    do adjacent string literals inside brackets.  The slash
    inside brackets is a style marker, not a syntactic need,
    so the append sites drop it when it would break the line
    limit (a 99/100-char line inside brackets stays within
    100 without it); the two chars stay reserved in wrap
    decisions either way, because that reserve is what stops
    greedy chunk merging from swallowing a closer into a
    full line and seating the following packed chunk one
    level too deep to fit."""
    cached = ctx.slash_cache.get(index)
    if cached is not None:
        return cached
    if ctx.depths[index] == 0:
        result = True
    else:
        tok = tokens[index]
        if isinstance(tok, _Item):
            result = False
        else:
            string_concat = tok.kind == "STRING" and index > 0 \
                and not isinstance(tokens[index - 1], _Item) \
                and tokens[index - 1].kind == "STRING"
            result = _is_continuation_start(tokens, index) \
                and not string_concat
    ctx.slash_cache[index] = result
    return result


def _bracket_groups(ctx, lo, hi):
    """Yield the widest eight (open_i, close_i) bracket pairs
    inside tokens[lo:hi] (ties to the earliest opener), from
    the context's segment tree; a closer matching a bracket
    opened before lo, or closing at/after hi, is not a group
    of this range.  Scanning every pair in the range for
    these eight made a long sibling chain quadratic, because
    exploding one group re-wraps (and rescans) the tail.
    Lazy: the caller usually returns on the first candidate
    that fits, so the other seven are never enumerated."""
    start = bisect.bisect_left(ctx.pair_opens, lo)
    stop = bisect.bisect_left(ctx.pair_opens, hi)
    if start >= stop:
        return
    pairs = ctx.pairs
    tree = ctx.pair_tree
    size = ctx.pair_tree_size

    def heap_entry(node, node_lo, node_hi):
        pair_index = tree[node]
        if pair_index < 0:
            return None
        open_i, close_i = pairs[pair_index]
        return (open_i - close_i, open_i, node, node_lo, node_hi)

    # Decompose pairs[start:stop] into segment-tree nodes;
    # the heap holds disjoint nodes keyed by their widest
    # pair, so popping a node and pushing its children
    # enumerates pairs widest-first.  A pair closing at/after
    # hi is popped and discarded the same way (those are the
    # brackets still open at hi, a nesting chain).
    heap = []
    stack = [(1, 0, size)]
    while stack:
        node, node_lo, node_hi = stack.pop()
        if node_hi <= start or stop <= node_lo:
            continue
        if start <= node_lo and node_hi <= stop:
            entry = heap_entry(node, node_lo, node_hi)
            if entry is not None:
                heap.append(entry)
            continue
        mid = (node_lo + node_hi) // 2
        stack.append((2 * node, node_lo, mid))
        stack.append((2 * node + 1, mid, node_hi))
    heapq.heapify(heap)
    yielded = 0
    while heap and yielded < 8:
        _neg_span, _open, node, node_lo, node_hi = \
            heapq.heappop(heap)
        if node_hi - node_lo > 1:
            mid = (node_lo + node_hi) // 2
            for child, child_lo, child_hi in (
                    (2 * node, node_lo, mid),
                    (2 * node + 1, mid, node_hi)):
                entry = heap_entry(child, child_lo, child_hi)
                if entry is not None:
                    heapq.heappush(heap, entry)
            continue
        open_i, close_i = pairs[tree[node]]
        if close_i < hi:
            yielded += 1
            yield open_i, close_i


def _split_top_commas(ctx, lo, hi):
    """Element ranges inside tokens[lo+1:hi] split at commas
    directly inside the group (precomputed comma indices at
    the group's depth, so a single-element nested group does
    not rescan its whole interior); trailing comma yields no
    empty element."""
    depth = ctx.depths[lo] + 1
    start = bisect.bisect_right(ctx.commas, lo)
    stop = bisect.bisect_left(ctx.commas, hi)
    parts = []
    part_start = lo + 1
    for comma in ctx.commas[start:stop]:
        if ctx.depths[comma] == depth:
            parts.append((part_start, comma))
            part_start = comma + 1
    if part_start < hi:
        parts.append((part_start, hi))
    return [(a, b) for a, b in parts if a < b]


def _break_cuts_iter(tokens, lo, hi, base, node, after=False):
    """Cut indices for a long line with no bracket explosion:
    the next chunk starts at the cut.  Breaks before binary and
    word operators, ternary/comprehension keywords, attribute
    dots and ``?.``, before/after ``=``/``:=``/augmented
    assignment and a linking ``as``/``from`` (wherever it
    sits, not only after a line starter), and
    after top-level commas, semicolons, assignments,
    suite/lambda/dict/slice/annotation colons (a segment
    starting with a comma, semicolon, colon or ``?.``
    included, breaking after the punctuation),
    unary signs,
    and (fallback only, below) before a comma or an
    inline-suite semicolon, so a near-limit element /
    statement need not carry the punctuation on its line
    (``[b<96>, c]`` at 101, ``a?.b<94>; z = 1`` at 101),
    call stars and operand keywords (``import``/``return``/
    ``lambda``/``not``/...) -- whitespace only, every cut is
    a place a continuation may join (an explicit ``\\``
    where brackets do not already continue).

    With ``after``, also break *after* binary/word operators,
    attribute dots and header keywords (``while``/``elif``/
    ``if``/``for``/``async``/``del``/``mut``/``match``/
    ``class``/``struct``/``enum``/``requires``/``ensures``/
    ``from``/``else``/``and``/``or``/``except``/``case``/
    ``with``/``global``/``nonlocal``/``test``/``def`` --
    ``def``/``with`` also after ``async``, ``mut`` also
    after a parameter ``(``/``,``, and any of them at the
    start of a range/segment), after ``?.``, *before* a
    suite/lambda/dict/slice/annotation colon, and *before*
    a closer so a
    packed run of closers can split across lines: the
    fallback for when the operator/keyword plus a near-limit
    operand cannot fit on the continuation line but the
    operand alone can (``x = a + <95>``, ``while <95>:``,
    ``x = -<96>``, ``f(*<96>)``).
    The caller tries the plain cuts first and only falls back
    to these when no plain candidate fits, so the preferred
    break-before shape is unchanged wherever it fits; the
    after-break output re-segments into chunks that each fit
    flat, so it is a fixed point, and the inner-comment cut
    filter below applies to these cuts exactly as to the
    plain ones.

    Yields cuts in increasing order as the scan reaches
    them: a chunk candidate that abandons early (its first
    chunk already reaches the limit) must not pay a scan
    of the whole tail for cuts it never uses -- that scan,
    repeated at every sibling level, was quadratic even
    where the chunk candidate itself abandoned in O(1).
    ``_break_cuts`` materializes the same cuts as a list
    for the cache."""
    # Pending cuts in a heap: rescanning/sorting the pending
    # set at every token was a per-token tax on every cut
    # scan, and deep nesting scans cuts for thousands of
    # overlapping ranges.
    pending = []
    seen = set()

    def add(cut):
        if lo < cut < hi and cut not in seen \
                and not isinstance(tokens[cut], _Item) \
                and not isinstance(tokens[cut - 1], _Item):
            seen.add(cut)
            heapq.heappush(pending, cut)
    # ``base``/``node`` are the bracket depth and linked
    # bracket stack open before tokens[lo] (ctx.depths/nodes):
    # materializing/copying that stack as a tuple/list per
    # cut scan was O(nesting depth) before the scan even
    # started, thousands of times over in deep nesting.
    bracket = base
    open_node = node
    suite_colon = None
    if lo < hi and not isinstance(tokens[lo], _Item) \
            and tokens[lo].raw in _SUITE_STARTERS:
        depth = base
        for i in range(lo, hi):
            tok = tokens[i]
            if isinstance(tok, _Item) or tok.kind != "OP":
                continue
            if tok.raw in _OPENERS:
                depth += 1
            elif tok.raw in _CLOSERS:
                depth -= 1
            elif tok.raw == ":" and depth == base:
                suite_colon = i
                break
    lambda_at = None

    def scan(i):
        nonlocal bracket, lambda_at, open_node
        tok = tokens[i]
        if isinstance(tok, _Item):
            return
        if tok.kind == "NAME" \
                and tok.raw not in _NAME_CUT_WORDS:
            return
        if tok.kind == "NUMBER":
            return
        prev = tokens[i - 1] if i > lo else None
        if tok.kind == "STRING" and not (
                prev is not None
                and not isinstance(prev, _Item)
                and prev.kind == "STRING"):
            # Only implicit concatenation cuts at a string.
            return
        prev_code = prev is not None \
            and not isinstance(prev, _Item)
        # An after-break cut needs an operand to continue
        # with: never before a comma/closer/colon/semicolon
        # or an inner comment (the filter below would drop
        # the comment case anyway).
        nxt = tokens[i + 1] if i + 1 < hi else None
        next_ok = nxt is not None \
            and not isinstance(nxt, _Item) \
            and nxt.raw not in (",", ")", "]", "}", ":", ";")
        # A canonical chunk starting with a linking
        # ``from`` (the break-before cut in ``raise e
        # from <93>``): the header after-break below must
        # not split it into ``from \`` / operand, exactly
        # as the segment-start cut below refuses a chunk
        # on the author's one line -- the whole-line
        # after-break keeps ``raise e from \`` together.
        # An author segment starting with ``from`` (new
        # physical line) keeps its after-break.
        from_chunk = tok.raw == "from" and i == lo and i > 0 \
            and not isinstance(tokens[i - 1], _Item) \
            and tokens[i - 1].line == tok.line \
            and (tokens[i - 1].kind in (
                "NAME", "STRING", "NUMBER")
                 or tokens[i - 1].raw in (")", "]", "}"))
        if after and i == lo and next_ok:
            # A segment/range starting with an operator or a
            # linking word (an author continuation segment
            # ``+ <95>`` / ``else <94>`` inside brackets, or
            # with an explicit slash): there is no
            # break-before cut inside the range, so the
            # after-break cut goes right after the operator
            # at lo.  In the after set only, so a canonical
            # chunk ``+ <95>`` keeps the preferred
            # ``x = a + \\`` shape from the whole-line
            # after-break instead of splitting into
            # ``x = a \\`` / ``+ \\`` / operand.  An author
            # segment start is exactly a token on a new
            # physical line from its predecessor; a chunk
            # subrange starting at the same operator on the
            # author's one line is not.
            before = tokens[i - 1] if i else None
            before_line = None
            if before is not None:
                before_line = before.first_line \
                    if isinstance(before, _Item) else before.line
            if before_line is None or before_line == tok.line:
                pass
            elif tok.kind == "OP" and (
                    tok.raw in _BINARY
                    or tok.raw in (".", "=")) \
                    and not _is_unary(tokens, i):
                add(i + 1)
            elif tok.kind == "NAME" and (
                    tok.raw in _WORD_BREAKS
                    or tok.raw == "as"
                    or (tok.raw == "from"
                        and before is not None
                        and not isinstance(before, _Item)
                        and (before.kind in (
                            "NAME", "STRING", "NUMBER")
                            or before.raw in (")", "]", "}")))):
                add(i + 1)
        if tok.kind == "OP":
            if tok.raw in _OPENERS:
                bracket += 1
                open_node = (tok.raw, open_node)
                if lo < i + 1 < hi:
                    # Break after an opener (the contents
                    # continue implicitly): a chunk holding
                    # ``.attr(<48>`` whose closer sits in a
                    # later chunk has no bracket pair of its
                    # own to explode, so without this cut it
                    # stayed over the limit.  Greedy merging
                    # crosses the cut whenever the merged chunk
                    # fits, so it only bites when needed.
                    add(i + 1)
                return
            if tok.raw in _CLOSERS:
                if after and i > lo and prev_code \
                        and prev.raw not in _OPENERS:
                    # Break before a closer: deep nesting
                    # packs its closers across continuation
                    # lines instead of one over-limit run
                    # (``f(f(...))`` at depth 188+).
                    add(i)
                bracket -= 1
                if open_node is not None:
                    open_node = open_node[1]
                return
            if tok.raw in ("+", "-", "~", "*", "**") \
                    and next_ok and _is_unary(tokens, i):
                # Break after a unary sign / call star:
                # ``x = -<96>`` and the exploded element
                # ``*<96>`` fit only with the operand alone
                # on the continuation line.  At i == lo the
                # element range itself starts with the star.
                # Plain, like ``import``/``return``: there is
                # no break-before shape to prefer, and greedy
                # merging crosses the cut whenever it fits.
                add(i + 1)
            if i == lo:
                if tok.raw in (",", ";", ":") and next_ok and i:
                    # An author segment starting with a
                    # comma, semicolon or colon (a ``, <95>``
                    # element in a list/call/dict/set/tuple/
                    # subscript/parameter/import/for/with/
                    # except group, an inline-suite
                    # ``; <94>()``, a slice/dict/annotation
                    # ``: <96>``, each on its own physical
                    # line): no break-before cut exists
                    # inside the segment -- the scan used to
                    # return here with only the colon case
                    # handled, so the comma/semicolon
                    # segments stayed at 101 -- so break
                    # after the punctuation, the operand
                    # alone on the continuation line (with
                    # the slash _needs_slash adds outside
                    # brackets).  A canonical chunk starting
                    # at the same punctuation on the author's
                    # one line (``xs[:<96>]``) is not a
                    # segment start and keeps the existing
                    # ``xs[:`` shape from the colon cut below.
                    before = tokens[i - 1]
                    before_end = before.last_line \
                        if isinstance(before, _Item) \
                        else before.line \
                        + before.raw.count("\n")
                    if before_end != tok.line:
                        add(i + 1)
                elif tok.raw == "?" and i and i + 2 < hi \
                        and not isinstance(tokens[i + 1], _Item) \
                        and tokens[i + 1].raw == "." \
                        and not isinstance(tokens[i + 2], _Item) \
                        and tokens[i + 2].raw not in (
                            ",", ")", "]", "}", ":", ";"):
                    # An author segment starting with ``?.``
                    # (``x = a \`` / ``?.<95>``): the same
                    # segment-start rule, breaking after the
                    # ``?.`` pair -- a cut after the ``?``
                    # alone would strand it on its own line.
                    # A canonical chunk starting at ``?.`` on
                    # the author's one line is not a segment
                    # start; the whole-line after-break below
                    # carries that cut instead.
                    before = tokens[i - 1]
                    before_end = before.last_line \
                        if isinstance(before, _Item) \
                        else before.line \
                        + before.raw.count("\n")
                    if before_end != tok.line:
                        add(i + 2)
                return
            if (tok.raw in ("=", ":=")
                    or tok.raw in _AUGASSIGN) and i + 1 < hi:
                # Keyword-argument/default ``=``, walrus
                # ``:=`` and augmented assignment break on
                # either side: after it the value continues
                # (implicitly inside brackets, with ``\\``
                # outside), before it the operator starts
                # the continuation chunk.  Without these
                # cuts a 48-char name = 48-char value
                # element stayed at 102, and a 97-char
                # augassign target stayed at 102 too (the
                # break after ``+=`` leaves target + operator
                # + slash over the limit; breaking before
                # ``+=`` fits).  Greedy merging still prefers
                # the after shape whenever target + operator
                # fits with its slash, exactly as for ``=``.
                add(i)
                add(i + 1)
            elif tok.raw in _BINARY and tok.raw not in _AUGASSIGN \
                    and tok.raw not in ("->", ":=", "=") \
                    and not _is_unary(tokens, i):
                add(i)
                if after and next_ok:
                    add(i + 1)
            elif tok.raw == "?" and prev_code \
                    and (prev.kind in (
                        "NAME", "STRING", "NUMBER")
                         or prev.raw in (")", "]", "}")) \
                    and i + 1 < hi \
                    and not isinstance(tokens[i + 1], _Item) \
                    and tokens[i + 1].raw == ".":
                # Optional chain: break before ``?.`` exactly
                # as before an attribute dot -- ``x = a?.<94>``
                # had no cut on either side and stayed at
                # 101 although ``x = a \`` / ``?.<94>`` fits.
                add(i)
            elif tok.raw == "." and prev_code \
                    and prev.raw == "?":
                # Break after ``?.`` as the fallback, like
                # after a dot: the operand alone on the
                # continuation line when ``?.`` plus the
                # operand cannot fit there.  Not when the
                # range itself starts with ``?.``: that is
                # either an author segment (the plain
                # segment-start cut above already breaks
                # after the pair) or a canonical chunk from
                # the break-before cut, whose whole-line
                # after-break keeps ``x = a?. \`` together
                # instead of splitting ``?.`` onto its own
                # line.
                if after and next_ok and i - 1 > lo:
                    add(i + 1)
            elif tok.raw == "." and prev_code \
                    and prev.kind != "NUMBER" \
                    and (prev.kind in ("NAME", "STRING")
                         or prev.raw in (")", "]", "}")):
                add(i)
                if after and next_ok:
                    add(i + 1)
            elif tok.raw == ",":
                # After any comma: top-level tuple/import, or
                # inside brackets where the continuation is
                # implicit.  An author segment holding grouped
                # elements (``aaaa, bbbb, cccc))``) has no
                # bracket pair of its own to explode, so without
                # this cut it stayed over the limit; the group
                # explosion candidate still wins whenever it
                # fits, this only competes when it does not.
                # Fallback also breaks *before* the comma:
                # ``[b<96>, c]`` exploded to a 101 element line
                # and ``import m as b<94>, n`` to a 101
                # continuation, although the element alone
                # (100) plus a ``, c`` / ``, n`` chunk fits.
                # The chunk starting at the comma re-segments
                # as an author segment starting with it, which
                # the segment-start cut above wraps after the
                # punctuation when it must, so it is a fixed
                # point.  After-mode only, so a line the
                # after-comma cut already fits keeps its shape.
                if i + 1 < hi:
                    add(i + 1)
                if after and prev_code and prev.raw not in (
                        ",", ";", ":", "(", "[", "{"):
                    add(i)
            elif bracket == base and base == 0 \
                    and tok.raw == ";":
                # After an inline-suite semicolon, and in the
                # fallback before it: ``if x: y = a?.b<94>;
                # z = 1`` wrapped to a 101 continuation
                # carrying the semicolon and its slash,
                # although the statement alone plus a
                # ``; z = 1`` chunk fits exactly.
                if i + 1 < hi:
                    add(i + 1)
                if after and prev_code and prev.raw not in (
                        ",", ";", ":", "(", "[", "{"):
                    add(i)
            elif bracket == base and base == 0 \
                    and tok.raw == "->" and i + 1 < hi:
                add(i + 1)
            elif tok.raw == ":" and (
                    (open_node is not None
                     and open_node[0] in "[{(")
                    or (bracket == base and base == 0 and (
                        i == suite_colon
                        or lambda_at is not None
                        or (prev_code and prev.kind == "NAME")))):
                # Dict/slice/annotation/lambda colon inside
                # brackets (the value continues implicitly),
                # suite/lambda/annotation colon at top level
                # (explicit continuation).  A top-level colon
                # after a name that is none of those does not
                # occur in a validated file.  The fallback
                # also breaks *before* the colon: ``while
                # <94>: pass`` wrapped to a 101 continuation
                # (``<94>: \``) although ``while \`` /
                # ``<94> \`` / ``: pass`` fits, and the same
                # shape is the only fit for a long lambda
                # parameter, a nested ``mut`` annotation, a
                # ``with ... as <94>:`` and a ``while <94>:``
                # carrying a trailing comment.  After-mode
                # only, so a line the after-colon cut already
                # fits keeps its shape.
                if i + 1 < hi:
                    add(i + 1)
                if after and i > lo and prev_code and (
                        i == suite_colon
                        or lambda_at is not None
                        or prev.kind in (
                            "NAME", "STRING", "NUMBER")
                        or prev.raw in (")", "]", "}")) and not (
                        i + 1 == hi and i + 1 < len(tokens)
                        and not isinstance(
                            tokens[i + 1], _Item)
                        and tokens[i + 1].line == tok.line):
                    # Not in a canonical chunk ending at the
                    # colon (the after-colon cut's chunk, the
                    # value still on the author's line after
                    # it): splitting there strands the colon
                    # on its own line, where the whole-line
                    # after-break keeps ``: pass`` / ``: 1``
                    # together.  An author segment ending at
                    # the colon (value on the next line) and
                    # a colon ending the logical line (the
                    # trailing-comment case) keep the cut.
                    add(i)
                lambda_at = None
        elif after and tok.kind == "NAME" \
                and tok.raw in _HEADER_AFTER_BREAKS \
                and next_ok and not from_chunk \
                and (i == lo
                     or (tok.raw == "mut" and prev_code
                         and prev.raw in ("(", ","))
                     or (base == 0 and bracket == base
                         and prev_code and (
                             prev.raw in (";", ":")
                             or (prev.raw == "async"
                                 and tok.raw in (
                                     "def", "with"))))):
            # Header keyword at the start of the line, range
            # or segment (or of an inline suite, or
            # ``def``/``with`` after ``async``, or ``mut``
            # as a parameter modifier after ``(``/``,`` --
            # ``mut`` was in neither this set nor any cut
            # branch, so ``def f(mut <92>: list[int])``
            # stayed at 101 on the annotation colon cut):
            # ``while <95>:`` breaks after the keyword, the
            # operand continuing indented.  A range starting
            # with a header word is a line/element/segment
            # start in a validated file, so the start case
            # needs no bracket condition.  ``else``/``and``/
            # ``or`` are word breaks below.
            add(i + 1)
        elif tok.kind == "NAME" \
                and tok.raw == "lambda" and next_ok and (
                    i == lo or (prev_code and (
                        prev.raw in _BINARY or prev.raw in (
                            "=", "(", "[", "{", ",", ":", ";",
                            "return", "yield", "assert", "case",
                            "and", "or", "not", "if", "else",
                            "await", "in", "is")))):
            # ``f = lambda <93-char param>: 1`` breaks after
            # the keyword; the parameter list continues
            # indented.  Keep lambda_at for the colon cut.
            add(i + 1)
            if bracket == base:
                lambda_at = i
        elif tok.kind == "NAME" \
                and tok.raw in ("as", "from") \
                and i > lo and prev_code \
                and bracket >= base \
                and (prev.kind in ("NAME", "STRING", "NUMBER")
                     or prev.raw in (")", "]", "}")):
            # ``as``/``from`` linking an operand to what
            # follows breaks on either side, wherever it
            # sits: ``with open(p) as <95>:``, ``import m
            # as <96>`` and ``raise x from <95>`` break
            # after it when breaking before it cannot fit,
            # and the embedded forms keying the cut to the
            # line starter hid -- ``async with a as
            # <name>:``, a suite before ``raise e from
            # <name>`` or ``import m as <name>``, an
            # exploded import element ``a as <name>`` --
            # break the same way.  The previous-token
            # condition is what keeps an attribute or
            # keyword argument named ``as``/``from`` (after
            # a dot, ``(`` or ``,``) from carrying a cut,
            # and ``bracket >= base`` keeps a tail range
            # starting at a closer (``) as <95>:``) from
            # making the group explosion fit where the
            # whole-line chunk shape ``with open(p) as \``
            # is the preferred one.
            add(i)
            if after and next_ok:
                add(i + 1)
        elif tok.kind == "NAME" and tok.raw in (
                "import", "return", "assert", "raise", "yield",
                "await", "not") and i + 1 < hi and (
                tok.raw == "not" or bracket == base) and (
                tok.raw != "import" or i == lo
                or (not isinstance(tokens[lo], _Item)
                    and tokens[lo].raw == "from")):
            # ``from <48> import <48>, ...`` breaks after the
            # import keyword (or before it, when the module
            # name alone nearly fills the line); ``return
            # <long name>`` likewise.  ``not`` keeps its
            # break-before cut below too.
            add(i + 1)
            if tok.raw == "import" and i > lo:
                add(i)
            if tok.raw == "not" and i > lo and prev_code \
                    and (prev.kind in ("NAME", "STRING",
                                       "NUMBER")
                         or prev.raw in (")", "]", "}")) \
                    and prev.raw not in _UNARY_PREV_NAMES:
                add(i)
        elif tok.kind == "STRING" and i > lo and prev_code \
                and prev.kind == "STRING":
            # Implicit concatenation: break between literals.
            add(i)
        elif tok.kind == "NAME" and i > lo and prev_code:
            if tok.raw == "lambda" and bracket == base:
                lambda_at = i
            elif tok.raw in _WORD_BREAKS \
                    and prev.raw not in (":", ";", ",", "(",
                                         "[", "{") \
                    and prev.raw not in _BINARY \
                    and prev.raw not in _UNARY_PREV_NAMES:
                # and/or/in/is, ternary if/else, comprehension
                # for/if: the previous token is an operand end.
                if tok.raw == "for" and tokens[lo].raw == "for" \
                        and i == lo + 1:
                    pass
                else:
                    add(i)
                    if after and next_ok:
                        # ``ok = a and <95>`` / ``x = a if c
                        # else <95>``: after the word operator
                        # when before it cannot fit.
                        add(i + 1)
            elif tok.raw == "not" and prev_code \
                    and (prev.kind in ("NAME", "STRING",
                                       "NUMBER")
                         or prev.raw in (")", "]", "}")) \
                    and prev.raw not in _UNARY_PREV_NAMES:
                # ``a not in b``: break before the ``not``.
                add(i)
            elif after and tok.raw == "in" and next_ok \
                    and prev.raw == "not" and i - 2 >= lo \
                    and not isinstance(tokens[i - 2], _Item) \
                    and tokens[i - 2].raw not in _BINARY \
                    and tokens[i - 2].raw not in _UNARY_PREV_NAMES \
                    and tokens[i - 2].raw not in (
                        "(", "[", "{", ",", ":", ";"):
                # ``a not in <95>``: the ``in`` gets no word
                # break above (its previous token is ``not``),
                # so the after-break is added here.
                add(i + 1)
    for i in range(lo, hi):
        scan(i)
        # Cuts at or before i are final: later scan steps
        # only add cuts after i.
        while pending and pending[0] <= i:
            yield heapq.heappop(pending)
    while pending:
        yield heapq.heappop(pending)


def _break_cuts(tokens, lo, hi, base, node, after=False):
    return list(_break_cuts_iter(
        tokens, lo, hi, base, node, after=after))


def _cuts_stream(tokens, lo, hi, base, node, after, entry):
    """Yield the cuts of tokens[lo:hi] through the shared
    cache ``entry`` ([collected cuts, exhausted]).

    Cuts depend on the range alone, and the same range is
    wrapped at many depths in nested candidates; caching
    only a fully consumed scan (the old rule) rescanned
    the range at every depth whenever a chunk candidate
    abandoned early, which in deep nesting was most of
    them.  Here the collected prefix is shared: a consumer
    replays it by index and only scans past it when it
    actually needs a later cut, appending what it finds
    for the next consumer.  The scan stays lazy -- a
    candidate abandoning on its first chunk still never
    scans the tail, so a no-fit sibling tail stays linear
    -- and interleaved consumers of one range (a chunk
    candidate whose sub-wrap asks for the same range)
    cannot duplicate or skip a cut: each tracks its own
    index and scan position, and only the consumer at the
    collected frontier appends."""
    collected = entry[0]
    index = 0
    iterator = None
    scanned = 0
    while True:
        if index < len(collected):
            yield collected[index]
            index += 1
            continue
        if entry[1]:
            return
        if iterator is None:
            iterator = _break_cuts_iter(
                tokens, lo, hi, base, node, after=after)
            scanned = 0
        while scanned < index:
            # Another consumer collected past this scan;
            # discard the cuts it already recorded.
            try:
                next(iterator)
            except StopIteration:
                entry[1] = True
                return
            scanned += 1
        try:
            cut = next(iterator)
        except StopIteration:
            entry[1] = True
            return
        scanned += 1
        if index == len(collected):
            collected.append(cut)
        yield collected[index]
        index += 1


class _Rope:
    """Immutable lines rope: a tuple of lines (str) and
    sub-ropes, plus a suffix appended to its last line.

    Wrap results are ropes, materialized once by the _wrap
    driver: concatenating the tail's line list at every
    sibling level (and memoizing a tuple copy per tail
    range) made a long sibling chain quadratic in copying
    and memory even where the candidate search itself was
    linear.  A suffix node is how a caller appends its
    comma/slash to a shared memoized sub-result without
    mutating it."""

    __slots__ = ("parts", "suffix")

    def __init__(self, parts, suffix=""):
        self.parts = parts
        self.suffix = suffix

    def with_suffix(self, suffix):
        if not suffix:
            return self
        return _Rope((self,), suffix)

    def materialize(self):
        lines = []
        # Iterative: the concat nesting is as deep as the
        # sibling chain.  A suffix marker is pushed under
        # its child, so it lands on the child's last line
        # wherever that line ends up in the whole.
        stack = [self]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                lines.append(node)
                continue
            if isinstance(node, tuple):
                lines[-1] += node[1]
                continue
            if node.suffix:
                stack.append(("suffix", node.suffix))
            stack.extend(reversed(node.parts))
        return lines


def _wrap(ctx, depth, lo, hi, reserve=0):
    """Memoized wrap of tokens[lo:hi]; see _WrapContext for
    why the memo is what keeps nested-group candidates
    polynomial.  Returns (fresh list, longest line, last
    line length, last chunk depth): callers append
    commas/slashes to the last
    line of a sub-result and adjust the stats by what they
    appended, so no candidate ever rescans its tail's lines.

    The search itself is iterative: _wrap_compute_gen and
    _chunk_wrap_gen yield sub-wrap requests to this driver,
    whose explicit stack lives on the heap.  Exploding one
    sibling group re-wraps the tail, so the recursive form
    spent two stack frames per sibling and a 7000-sibling
    chain died with RecursionError; here depth is bounded
    by memory, not by the interpreter stack, and sub-results
    are ropes (see _Rope), so combining them is O(1) per
    level instead of a tail-list copy.

    A sub-wrap request also carries a cap: the parent only
    cares about a candidate whose longest line (reserve
    included) stays below the cap -- 101 while searching
    for a fitting wrap, or the best candidate so far -- so
    a sub-wrap that cannot stay below it returns the
    sentinel ``(None, cap, cap, depth)`` without exploring
    its candidates.  Without the cap, exploding one group
    of ``f(f(f(...)))`` at depth 200 explored the element
    at every deeper indent (a state per range x depth,
    depth to 200, ~5s for 606 chars) although every
    explosion past indent 25 is over the limit by its
    indent alone and the packed chunk candidate fits.
    A capped result with a rope is the exact optimum (a
    candidate beating it would also stay below the cap,
    so it was not pruned), so it is memoized under the
    exact key too; the exact search itself first asks the
    capped-at-101 question (capped at bound+1 when the
    lower bound already proves nothing fits, so a
    candidate meeting the bound is found with every
    doomed candidate pruned) and only explores uncapped
    when that finds nothing, keeping the best
    non-fitting shape exactly as before.  A request
    carries its context: the suite-split candidate
    (see _suite_candidate_gen) wraps its head and body
    as the separate logical lines they become, each in
    its own context at its own item depth, through
    this same iterative driver."""
    key = (lo, hi, depth, reserve, None)
    cached = ctx.cache.get(key)
    if cached is not None:
        return (cached[0].materialize(), cached[1],
                cached[2], cached[3])

    def lookup(sub_ctx, a, b, sub_depth, sub_reserve, cap):
        cached = sub_ctx.cache.get(
            (a, b, sub_depth, sub_reserve, cap))
        if cached is not None:
            return cached
        if cap is not None:
            exact = sub_ctx.cache.get(
                (a, b, sub_depth, sub_reserve, None))
            if exact is not None:
                if max(exact[1], exact[2] + sub_reserve) < cap:
                    return exact
                return (None, cap, cap, sub_depth)
        return None

    # Frames are [generator, memo key or None, context];
    # a chunk generator's result is not memoized under a
    # wrap key.
    stack = [[_wrap_compute_gen(ctx, depth, lo, hi, reserve),
              key, ctx]]
    result = None
    while stack:
        gen, gen_key, gen_ctx = stack[-1]
        try:
            request = gen.send(result)
        except StopIteration as stop:
            stack.pop()
            result = stop.value
            if gen_key is not None:
                gen_ctx.cache[gen_key] = result
                if gen_key[4] is not None \
                        and result[0] is not None:
                    gen_ctx.cache[
                        gen_key[:4] + (None,)] = result
            continue
        result = None
        if request[0] == "wrap":
            _kind, sub_ctx, sub_depth, a, b, sub_reserve, \
                cap = request
            cached = lookup(
                sub_ctx, a, b, sub_depth, sub_reserve, cap)
            if cached is not None:
                result = cached
            else:
                stack.append([
                    _wrap_compute_gen(
                        sub_ctx, sub_depth, a, b,
                        sub_reserve, cap),
                    (a, b, sub_depth, sub_reserve, cap),
                    sub_ctx])
        else:
            _kind, sub_ctx, sub_depth, a, b, sub_reserve, \
                cuts, limit = request
            stack.append([
                _chunk_wrap_gen(sub_ctx, sub_depth, a, b,
                                sub_reserve, cuts, limit),
                None, sub_ctx])
    return (result[0].materialize(), result[1], result[2],
            result[3])


def _opener_after_word(tokens, opener_index):
    """True when the opener at ``opener_index`` follows a
    linking word (``else [``, ``else f(``, ``and [``): the
    group is a continuation of the ternary/word expression,
    so its elements sit at the continuation level, not one
    deeper.  An opener after an operator (``a] + {``) is a
    grouped segment whose elements keep the grouping
    level."""
    if opener_index <= 0:
        return False
    prev = tokens[opener_index - 1]
    if isinstance(prev, _Item):
        return False
    if prev.raw in _WORD_BREAKS:
        return True
    if prev.kind == "NAME" and opener_index >= 2:
        before = tokens[opener_index - 2]
        return not isinstance(before, _Item) \
            and before.raw in _WORD_BREAKS
    return False


def _level_after(tokens, ctx, a, b, last_depth):
    """Indent level the segment path leaves after a segment
    (or chunk) covering tokens[a:b] whose last line sits at
    ``last_depth``: an opener-ending line raises it one level
    (however many brackets that line opened -- packing
    ``f({k: [f({k: [`` on one line is one level, not six;
    capped at the bracket depth when the opener follows a
    linking word, ``else [``), inside brackets it is that
    line's depth floored at item_depth+1, and with brackets
    closed it is that line's depth.  The canonical chunk
    wrap and the author-segment path share this one rule:
    a chunk line becomes an author segment on the next
    format, so seating it by any other rule (the old fixed
    continuation depth) made packed opener lines oscillate
    in depth canonically while the segment level only
    ratcheted up, drifting deep mixed nesting
    ``f({k: [f({k: [...])})`` from a fitting 100 to 133
    over successive passes."""
    last_index = next(
        (j for j in range(b - 1, a - 1, -1)
         if not isinstance(tokens[j], _Item)), None)
    if last_index is None:
        return last_depth
    if tokens[last_index].raw in _OPENERS:
        level = last_depth + 1
        if _opener_after_word(tokens, last_index):
            level = min(level, ctx.item_depth + ctx.depths[b])
        return level
    if ctx.depths[b]:
        return max(last_depth, ctx.item_depth + 1)
    return last_depth


def _level_after_segment(tokens, ctx, a, b, last_depth,
                         bracket_levels, seg_depth, frames):
    """Level after one author segment, tracking the
    contents level of every bracket still open.

    ``bracket_levels`` is mutated from the brackets open
    before tokens[a] to those open after tokens[b-1]:
    each entry is the level a segment inside that bracket
    sits at, as assigned by the segment that opened it
    (a packed opener line ``{k: [f([{k: [`` at depth 2
    assigns 3 to every bracket it opened -- one explosion
    level, not one per bracket).  ``frames`` is the
    matching per-depth expression state (see below),
    mutated across the item's segments so a link split
    onto its own segment by a wrap keeps the seating
    the merged segment had.  A segment that does not
    end in an opener then leaves the level of the
    innermost bracket still open.  The scalar
    _level_after cannot express that: closers stacked on
    a multi-line string's last-fragment line
    (``\"\"\"]}])]}])]}``, or the same with a comma or
    operator after them) never become closer segments of
    their own to step the level back down, so it stayed
    at the atom's depth and every following sibling
    centre drifted one level deeper per centre
    (100 -> 104 -> 108 ...), although the plain-atom
    shape, whose closers do get their own segments, was
    already a fixed point.  With the stack, the stacked
    closers restore the outer group's contents level and
    the following ``]`` / ``) + f(`` / next-element
    segments seat exactly where the canonical wrap put
    them.  A segment closing every bracket and opening
    nothing new keeps the scalar level (operator
    continuation depth), and so does a segment
    *starting* with a closer that only closes
    (partially or stacked): a packed closer line
    in deep nesting (``f(f(...`` at depth 210) closes
    brackets from several packed opener lines at once,
    and the canonical chunk model steps the level down
    one level per closer line, not straight to the
    remaining bracket's contents level.  That exception
    does not extend to a closer-starting segment that
    descends out of its group and then opens a new
    bracket after a link (the merged closing line
    ``    ]) + f(``): the scalar rule seats the new
    bracket's contents one level below the merged line,
    although the split shape (``    ]`` then ``) + f(``)
    seats them at the outer level, so every following
    centre drifted one level deeper (100 -> 102, then
    +4 per centre).  Such a segment restores the outer
    level for the new contents instead: after an
    operator/word/postfix link, the level of the
    expression being continued (the merged line's own
    level for a descent, one deeper for an element
    segment inside an exploded bracket); after a
    comma, colon or semicolon, one level inside the
    bracket still open (the new element's contents).
    The link that governs is the direct one before
    the opener, not any separator earlier at the same
    depth: in ``    ]), f(a) + h(`` the comma
    announced an element, but that element completed
    and the ``+`` continues it, so ``h`` seats at the
    outer level (the split shape's level), not one
    inside the bracket still open -- a stale
    separator seated every following centre one level
    deeper again (98 -> 102, compounding per centre).
    Likewise a lambda's parameter commas and its
    colon are not separators: ``]) if c else lambda
    x, y: h(`` seats like ``lambda x: h(``, while a
    comma after the lambda body is the enclosing
    separator again.  The same restoration applies
    when a wrap splits the link onto a continuation
    segment of its own (``+ h(``, a lambda parameter
    line ending ``y: h(``, ``) + c + h(`` after an
    exploded ``f(``): the expression state survives
    the segment boundary, so a long merged line wraps
    to the separated shape's 100 instead of drifting
    to 102 on the next pass.  A new element segment
    (``f(a) + h(`` inside an exploded bracket) is
    not a continuation and keeps the scalar level.
    Only a shallower restoration applies, and only
    when the opener sits on the segment's own line
    (``last_depth == seg_depth``): a segment whose wrap
    moved the opener to a deeper chunk keeps the scalar
    level its output lines leave behind."""
    level = _level_after(tokens, ctx, a, b, last_depth)
    last_index = next(
        (j for j in range(b - 1, a - 1, -1)
         if not isinstance(tokens[j], _Item)), None)
    if last_index is None:
        return level
    # Contents level for brackets this segment opens and
    # leaves open.  Ending in closers, the scalar level is
    # about to drop to an outer bracket (below), so a
    # bracket opened earlier in this segment keeps the
    # level of the line it sits on instead.
    if tokens[last_index].raw in _CLOSERS:
        opened = max(last_depth, ctx.item_depth + 1)
    else:
        opened = level
    first_index = next(
        (j for j in range(a, b)
         if not isinstance(tokens[j], _Item)), None)
    # A descent or continuation segment ending in a new
    # opener restores the outer level (see the
    # docstring).  Track, while updating the stack, the
    # outermost bracket this segment opened and still
    # leaves open, with the outer level its direct link
    # implies: a separator (comma, colon, semicolon)
    # still pending at the depth the bracket opens
    # makes it a new element, whose contents sit one
    # level inside the bracket still open; any other
    # link continues the current expression at that
    # depth, whose contents sit at the expression's
    # level.  A separator stops pending once the
    # element it announced completes and an
    # operator/word link (``f(a) +``, ``a if c else``)
    # or a postfix link on a completed bracketed
    # operand (``f(a).h(``, ``f(a)[h(``) continues it;
    # prefix links (unary, ``not``/``await``/``yield``,
    # star, lambda) and target/keyword links
    # (``x := h(``, ``k=h(``, ``a.h(``) are part of
    # the element itself and keep it pending.
    #
    # One frame per stack depth, frames[d] for tokens
    # at depth d, kept across the item's segments:
    # [separator pending, operand complete, operand
    # complex (ended in a closer, so a postfix link
    # continues a completed element rather than
    # forming its head), lambda stack (True awaiting
    # its colon, False in its body), lambdas awaiting
    # a colon, expression level (where a continuation
    # opener's contents seat), expression started,
    # statement separator pending (suite colon or
    # semicolon: the next segment is a statement, not
    # an element of this expression), suite colon
    # due].  Opening appends a fresh frame and closing
    # discards the inner one, so a separator or lambda
    # inside a bracket never leaks to a shallower
    # depth (or back into a later bracket reusing the
    # depth), and the scan stays linear in the segment
    # length however many separators, lambda
    # parameters or closers it packs.
    first = tokens[first_index]
    descent = first.kind == "OP" and first.raw in _CLOSERS
    frame_start = frames[len(bracket_levels)]
    link_start = first.raw in _CANCEL_OPS \
        or first.raw in (",", ":", ";", ".", "?", "=",
                         ":=", "~") \
        or first.raw in _AUGASSIGN \
        or (first.kind == "OP" and first.raw in _OPENERS
            and frame_start[1]) \
        or (first.kind == "NAME"
            and first.raw in _WORD_LINKS)
    continuation = descent or frame_start[4] > 0 or (
        frame_start[6]
        and (not frame_start[1] or link_start
             or first.kind == "STRING"))
    restore = continuation \
        and tokens[last_index].raw in _OPENERS \
        and last_depth == seg_depth
    if not continuation:
        parent_start = bracket_levels[-1] \
            if bracket_levels else ctx.item_depth
        if not frame_start[6] and not frame_start[0]:
            # A fresh element/statement segment: its
            # expression seats one level inside the
            # segment (or at the bracket contents level
            # when packed shallower than it).
            frame_start[5] = max(seg_depth + 1,
                                 parent_start)
        elif frame_start[0] and frame_start[7]:
            # The statement after a suite colon or
            # semicolon, on its own segment.
            frame_start[5] = seg_depth + 1
            frame_start[7] = False
    candidates = []  # (outer level, bracket_levels index)

    def separator_level(frame, depth):
        # Expression level a separator announces: a
        # descent segment's own level, an element
        # segment's contents level, and unchanged for
        # a continuation segment (the expression it
        # continues already has its level).
        if continuation and not descent:
            return
        parent = bracket_levels[depth - 1] \
            if depth else ctx.item_depth
        if descent:
            frame[5] = max(seg_depth, parent)
        else:
            frame[5] = max(seg_depth + 1, parent)
    for j in range(a, b):
        tok = tokens[j]
        if isinstance(tok, _Item):
            continue
        raw = tok.raw
        if tok.kind == "OP" and raw in _OPENERS:
            depth = len(bracket_levels)
            frame = frames[depth]
            if raw in ("(", "[") and frame[1] \
                    and frame[2]:
                # Call/index postfix on a completed
                # bracketed operand: a continuation,
                # not the separator's new element.
                frame[0] = False
            if frame[0]:
                outer = (bracket_levels[-1]
                         if bracket_levels
                         else ctx.item_depth) + 1
            else:
                outer = frame[5]
            candidates.append((outer, depth))
            contents = outer if restore \
                and outer < opened else opened
            bracket_levels.append(contents)
            frames.append(
                [False, False, False, [], 0, contents,
                 False, False, False])
            frame[6] = True
            continue
        if tok.kind == "OP" and raw in _CLOSERS:
            if bracket_levels:
                index = len(bracket_levels) - 1
                bracket_levels.pop()
                if candidates \
                        and candidates[-1][1] == index:
                    # A bracket this segment opened and
                    # closed again: not part of the
                    # descent, and no longer a candidate.
                    candidates.pop()
                frames.pop()
                parent = frames[-1]
                parent[1] = True
                parent[2] = True
                parent[6] = True
            continue
        depth = len(bracket_levels)
        frame = frames[depth]
        if tok.kind == "NAME" and raw == "lambda":
            frame[3].append(True)
            frame[4] += 1
            frame[1] = frame[2] = False
            frame[6] = True
        elif tok.kind == "OP" and raw == ",":
            if frame[4]:
                # A parameter comma of the innermost
                # lambda still awaiting its colon (any
                # lambda bodies above it, from a default,
                # end here): not an element separator,
                # and a separator pending before that
                # lambda stays pending for its body.
                while frame[3] and not frame[3][-1]:
                    frame[3].pop()
                frame[6] = True
            else:
                frame[3].clear()
                frame[0] = True
                frame[6] = False
                frame[7] = False
                separator_level(frame, depth)
            frame[1] = frame[2] = False
        elif tok.kind == "OP" and raw == ":":
            if frame[4]:
                # The innermost awaiting lambda's colon
                # (bodies above it end here): not a
                # separator, and it creates none.
                while frame[3] and not frame[3][-1]:
                    frame[3].pop()
                frame[3][-1] = False
                frame[4] -= 1
                frame[6] = True
            else:
                frame[3].clear()
                frame[0] = True
                frame[6] = False
                frame[7] = depth == 0 and frame[8]
                frame[8] = False
                separator_level(frame, depth)
            frame[1] = frame[2] = False
        elif tok.kind == "OP" and raw == ";":
            frame[3].clear()
            frame[4] = 0
            frame[0] = True
            frame[6] = False
            frame[7] = True
            frame[8] = False
            separator_level(frame, depth)
            frame[1] = frame[2] = False
        elif tok.kind == "OP" and raw == ".":
            if frame[1] and frame[2]:
                # Attribute postfix on a completed
                # bracketed operand continues it; on a
                # plain head (``a.h(``) it forms the
                # separator's element.
                frame[0] = False
            frame[1] = frame[2] = False
            frame[6] = True
        elif tok.kind == "OP" and raw == "?":
            # Propagate postfix: the operand is now a
            # completed element for a following link.
            if frame[1]:
                frame[2] = True
            frame[6] = True
        elif tok.kind == "NAME" and depth == 0 \
                and raw in _SUITE_STARTERS \
                and not frame[6]:
            # A suite header (or a contextual name used
            # as one): its colon separates statements,
            # not elements of an expression.
            frame[8] = True
            frame[1] = frame[2] = False
            frame[6] = True
        elif raw in _CANCEL_OPS or (
                tok.kind == "NAME" and raw in _WORD_LINKS):
            # Operator/word link: after a completed
            # operand it cancels a stale separator; in
            # prefix position (unary sign, star unpack,
            # ``not``) there is no completed operand and
            # the separator stays pending.
            if frame[1]:
                frame[0] = False
            frame[1] = frame[2] = False
            frame[6] = True
        elif raw in ("=", ":=", "~") \
                or raw in _AUGASSIGN or (
                    tok.kind == "NAME"
                    and raw in _PREFIX_WORDS):
            # Target/keyword/default link or prefix
            # keyword: part of the element the separator
            # announced, so it stays pending.
            if depth == 0 and raw in _SUITE_STARTERS \
                    and not frame[6]:
                frame[8] = True
            frame[1] = frame[2] = False
            frame[6] = True
        elif tok.kind in ("NAME", "STRING", "NUMBER") \
                or raw == "...":
            frame[1] = True
            frame[2] = False
            frame[6] = True
        else:
            frame[1] = frame[2] = False
            frame[6] = True
    if restore and candidates:
        outer = candidates[0][0]
        if outer < level:
            level = outer
            for _outer, index in candidates:
                bracket_levels[index] = outer
                frames[index + 1][5] = outer
    if bracket_levels \
            and tokens[last_index].raw not in _OPENERS \
            and tokens[first_index].raw not in _CLOSERS:
        return bracket_levels[-1]
    return level


def _chunk_wrap_gen(ctx, depth, lo, hi, reserve, cuts, limit):
    """Greedy chunk candidate for the given cuts, or None
    when the cuts make a single chunk or the candidate
    cannot beat ``limit`` (the best candidate's longest
    line so far: a chunk whose atom lower bound, or whose
    wrapped longest line, already reaches it can only tie,
    and ties keep the earlier candidate -- abandoning the
    tail scan there is what keeps a no-candidate-fits chain
    from rescanning the whole tail at every level).
    Each chunk is wrapped as soon as it is final (the next
    segment did not merge into it), not after the whole
    tail is chunked: a first chunk that already reaches
    the limit abandons the candidate in O(1) instead of
    scanning every remaining cut at every sibling level.
    Yields sub-wrap requests; returns the same (rope,
    longest, last, last_depth) quadruple as a wrap, where
    last_depth is the indent level of the last chunk's
    first line (the segment path's level after this range,
    which a multi-line string's content lines cannot show).
    Longest excludes multi-line string content lines (see
    _WrapContext.range_stats)."""
    tokens = ctx.tokens
    # Chunk depths follow the author-segment level model
    # exactly (see _level_after): the first chunk sits at
    # ``depth``, each later chunk at the level the previous
    # chunk left (floored at item_depth+1, a closer chunk
    # one level below it).  A fixed continuation depth
    # disagreed whenever a packed opener line had raised
    # the level: canonically the next packed line dropped
    # back to the continuation depth, but as an author
    # segment it kept the raised level, so deep mixed
    # nesting drifted deeper on every pass until it broke
    # the limit.  With one shared model the packed shape
    # is a fixed point, and the search can see that packing
    # openers at a shallow level fits where exploding one
    # bracket per level does not.
    chunks = []
    chunk_depths = []
    parts = []
    longest = 0
    last = 0
    last_depth = depth
    level = depth
    finalized = 0
    # Prefix sums / slash cache read directly in the cut
    # loop below: it runs once per cut per candidate state
    # (tens of thousands of times in deep nesting), where
    # the method-call versions were a measurable tax.
    multiline_prefix = ctx.multiline_prefix
    raw_prefix = ctx.raw_prefix
    space_prefix = ctx.space_prefix
    slash_cache = ctx.slash_cache

    def slash_at(index):
        cached = slash_cache.get(index)
        if cached is None:
            cached = _needs_slash(tokens, ctx, index)
        return cached

    def finalize(index, next_start):
        """Wrap chunk ``index`` (final now); False when the
        candidate cannot beat the limit.  Wrap each chunk,
        never flat: a chunk that still exceeds the limit
        may hold a bracket group that explodes to fit, and
        leaving it flat here only meant the segment path
        exploded it on the next format instead (a different
        result, refused as not idempotent).  The
        slash/reserve the caller appends to the chunk's
        last line is the sub-wrap's reserve, matching the
        segment path's reserve for that segment."""
        nonlocal longest, last, last_depth, level
        a, b = chunks[index]
        chunk_depth = chunk_depths[index]
        if limit is not None \
                and ctx.atom_bound(chunk_depth, a, b) \
                >= limit:
            return False
        slash = next_start is not None and slash_at(next_start)
        if slash:
            chunk_reserve = 2
        elif next_start is None:
            chunk_reserve = reserve
        else:
            chunk_reserve = 0
        # Cap the sub-wrap at the limit (see _wrap): a chunk
        # that cannot stay below it abandons the candidate
        # without exploring.  The slash-drop below can take
        # the two reserved chars back, so that case caps
        # two higher -- a sentinel then still proves the
        # dropped-slash line reaches the limit.
        cap = None
        if limit is not None:
            cap = limit + (2 if slash and next_start is not None
                           and ctx.depths[next_start] > 0
                           else 0)
        sub, sub_longest, sub_last, sub_last_depth = yield (
            "wrap", ctx, chunk_depth, a, b, chunk_reserve,
            cap)
        if sub is None:
            return False
        if slash and ctx.depths[next_start] > 0 \
                and sub_last + 2 > LINE_LIMIT:
            # Inside brackets the slash is only a style
            # marker (see _needs_slash): drop it rather
            # than break the limit with it.  At depth 0 it
            # is the continuation itself and always stays.
            slash = False
        appended = 2 if slash else 0
        if limit is not None and max(
                sub_longest,
                sub_last + appended
                + (reserve if next_start is None else 0)) \
                >= limit:
            return False
        parts.append(sub.with_suffix(" \\" if slash else ""))
        longest = max(longest, sub_longest,
                      sub_last + appended)
        last = sub_last + appended
        last_depth = sub_last_depth
        level = _level_after(tokens, ctx, a, b, sub_last_depth)
        return True

    start = lo
    # ``cuts`` may be a lazy iterator (see _break_cuts_iter):
    # abandoning the candidate stops the cut scan too.
    cut_iter = iter(cuts)
    exhausted = False
    while not exhausted:
        try:
            cut = next(cut_iter)
        except StopIteration:
            cut = hi
            exhausted = True
        if chunks:
            pad_len = 4 * chunk_depths[-1]
            extra = reserve if cut == hi else (
                2 if slash_at(cut) else 0)
            chunk_lo = chunks[-1][0]
            if multiline_prefix[cut] \
                    > multiline_prefix[chunk_lo]:
                # First/last fragment lines only (see
                # flat_stats): rendering the merged chunk
                # to measure it copied the string content
                # at every merge attempt.
                merged_longest, merged_last = \
                    ctx.range_stats(
                        chunk_depths[-1], chunk_lo, cut)
                merged_fits = max(
                    merged_longest,
                    merged_last + extra) <= LINE_LIMIT
            else:
                # ctx.flat_len(chunk_lo, cut), inlined.
                flat = raw_prefix[cut] - raw_prefix[chunk_lo]
                if cut > chunk_lo + 1:
                    flat += space_prefix[cut] \
                        - space_prefix[chunk_lo + 1]
                merged_fits = pad_len + flat + extra \
                    <= LINE_LIMIT
            if merged_fits:
                chunks[-1] = (chunk_lo, cut)
                start = cut
                continue
        if start < cut:
            if chunks and finalized < len(chunks):
                # The previous chunk is final now (this
                # segment did not merge into it): wrap it
                # before seating the next chunk, because
                # the level it leaves -- from its wrapped
                # last line, not its first -- seats the
                # next chunk exactly as the segment path
                # will seat that segment.
                if not (yield from finalize(
                        len(chunks) - 1, start)):
                    return None
                finalized += 1
            first_code = tokens[start]
            if isinstance(first_code, _Item):
                first_code = next(
                    (tokens[j] for j in range(start, cut)
                     if not isinstance(tokens[j], _Item)),
                    None)
            if not chunks:
                chunk_depth = depth
            elif first_code is not None \
                    and first_code.raw in _CLOSERS:
                # A closer chunk sits one level below the
                # level the previous chunk left (packed
                # opener lines raise it one per line, packed
                # closer lines lower it one per line).
                chunk_depth = max(ctx.item_depth, level - 1)
            else:
                chunk_depth = max(level, ctx.item_depth + 1)
            chunks.append((start, cut))
            chunk_depths.append(chunk_depth)
        start = cut
    if len(chunks) <= 1:
        return None
    if not (yield from finalize(len(chunks) - 1, None)):
        return None
    return _Rope(tuple(parts)), longest, last, last_depth


def _chunk_estimate(ctx, depth, lo, hi, reserve,
                    after=False, _nest=0):
    """Longest line of the greedy plain-chunk packing of
    tokens[lo:hi] with each chunk left flat, or None when
    that packing is a single chunk or holds a comment.
    A multi-line string is modelled by its first/last
    fragment lines (see flat_stats), content excluded:
    returning None for it left mixed nesting around a
    multi-line atom with no estimate to choose the
    bound-seeking cap, and both searches explored the
    whole space (14-23s where the plain atom took
    0.2-0.4s).

    This is the mixed-shape counterpart of the opener-run
    bound: in ``f([{k: [`` repeated, the ``{k:`` breaks
    the opener run, so the capacity bound collapses to
    the plain atom bound although the packed shape's
    optimum is 105 -- the capped-at-101 search then
    explores its whole space proving nothing fits, and
    the uncapped search repeats it (10s).  Simulating
    the packing is linear in the cuts (shared through
    the cuts cache) and lands on the packed optimum:
    asking the bound-seeking search capped at estimate+1
    finds that candidate with every doomed candidate
    pruned, exactly as a tight bound would.  The
    estimate need not be a true upper bound -- a chunk
    sub-wrap can seat the next chunk deeper than the
    flat simulation does, and then the capped search
    finds nothing and the caller falls back to the
    bound cap and the uncapped search, so exactness
    never depends on it; it only chooses which capped
    question to ask first.  A chunk whose flat line
    passes the limit is estimated by the same packing
    with the fallback cuts -- the atom-plus-closers tail
    chunk packs its closers back down, it does not sit
    flat at 313 -- recursing only into strictly smaller
    chunk ranges."""
    key = (depth, lo, hi, reserve, after)
    if key in ctx.estimate_cache:
        return ctx.estimate_cache[key]
    result = _chunk_estimate_compute(
        ctx, depth, lo, hi, reserve, after, _nest)
    ctx.estimate_cache[key] = result
    return result


def _chunk_estimate_compute(ctx, depth, lo, hi, reserve,
                            after, _nest):
    if _nest > 50:
        return None
    tokens = ctx.tokens
    if any(isinstance(tokens[i], _Item)
           for i in range(lo, hi)):
        return None
    entry = ctx.cuts_cache.get((lo, hi, after))
    if entry is None:
        entry = [[], False]
        ctx.cuts_cache[(lo, hi, after)] = entry
    cuts = _cuts_stream(
        tokens, lo, hi, ctx.depths[lo], ctx.nodes[lo],
        after, entry)
    chunks = []
    chunk_depths = []
    longest = 0
    level = depth
    finalized = 0

    def finalize(index, next_start):
        nonlocal longest, level
        a, b = chunks[index]
        chunk_depth = chunk_depths[index]
        # Flat chunk lines, first/last fragment aware:
        # the slash/reserve appends to the chunk's last
        # physical line, which for a multi-line atom is
        # its last-fragment line, not its first.
        chunk_longest, chunk_last = ctx.range_stats(
            chunk_depth, a, b)
        slash = next_start is not None and _needs_slash(
            tokens, ctx, next_start)
        if slash and ctx.depths[next_start] > 0 \
                and chunk_last + 2 > LINE_LIMIT:
            slash = False
        extra = 2 if slash else (
            reserve if next_start is None else 0)
        line = max(chunk_longest, chunk_last + extra)
        if line > LINE_LIMIT and b - a > 1:
            sub = _chunk_estimate(
                ctx, chunk_depth, a, b, extra,
                after=True, _nest=_nest + 1)
            if sub is not None:
                line = sub
        longest = max(longest, line)
        level = _level_after(tokens, ctx, a, b, chunk_depth)

    start = lo
    cut_iter = iter(cuts)
    exhausted = False
    while not exhausted:
        try:
            cut = next(cut_iter)
        except StopIteration:
            cut = hi
            exhausted = True
        if chunks:
            extra = reserve if cut == hi else (
                2 if _needs_slash(tokens, ctx, cut) else 0)
            chunk_lo = chunks[-1][0]
            merged_longest, merged_last = ctx.range_stats(
                chunk_depths[-1], chunk_lo, cut)
            if max(merged_longest,
                   merged_last + extra) <= LINE_LIMIT:
                chunks[-1] = (chunk_lo, cut)
                start = cut
                continue
        if start < cut:
            if chunks and finalized < len(chunks):
                finalize(len(chunks) - 1, start)
                finalized += 1
            if not chunks:
                chunk_depth = depth
            elif tokens[start].raw in _CLOSERS:
                chunk_depth = max(ctx.item_depth, level - 1)
            else:
                chunk_depth = max(level, ctx.item_depth + 1)
            chunks.append((start, cut))
            chunk_depths.append(chunk_depth)
        start = cut
    if len(chunks) <= 1:
        return None
    finalize(len(chunks) - 1, None)
    return longest


def _group_candidate_gen(ctx, depth, lo, hi, reserve,
                         open_i, close_i, effective,
                         best_max):
    """Explode the bracket group tokens[open_i:close_i+1]
    inside tokens[lo:hi]: head line through the opener,
    one element per line at depth+1, tail from the closer
    at depth.  Yields sub-wrap requests; returns
    (candidate, lines_max) or None when the head passes
    the limit or a sub-wrap cannot stay below
    ``effective`` / beat ``best_max``.  An empty group
    has no elements: the candidate is the head plus the
    closer tail alone, which is the fallback break
    before an empty pair's closer."""
    indent = INDENT * depth
    parts = _split_top_commas(ctx, open_i, close_i)
    longest, last = ctx.range_stats(depth, lo, open_i + 1)
    if longest > LINE_LIMIT:
        return None
    if effective is not None and longest >= effective:
        return None
    head_line = indent + ctx.render(lo, open_i + 1)
    ropes = [head_line]
    for index, (a, b) in enumerate(parts):
        had_comma = b < close_i
        comma = 1 if (index + 1 < len(parts)
                      or had_comma) else 0
        sub, sub_longest, sub_last, _sub_depth = yield (
            "wrap", ctx, depth + 1, a, b, comma, effective)
        if sub is None:
            return None
        ropes.append(sub.with_suffix(
            "," if comma else ""))
        longest = max(longest, sub_longest,
                      sub_last + comma)
        last = sub_last + comma
        if best_max is not None \
                and max(longest, last + reserve) \
                >= best_max:
            # This candidate can only tie the best;
            # do not scan its tail.
            return None
    tail, tail_longest, tail_last, tail_depth = yield (
        "wrap", ctx, depth, close_i, hi, reserve, effective)
    if tail is None:
        return None
    ropes.append(tail)
    longest = max(longest, tail_longest)
    last = tail_last
    lines_max = max(longest, last + reserve)
    return (_Rope(tuple(ropes)), longest, last,
            tail_depth), lines_max


def _suite_colon(ctx, lo, hi, head_comment_ok=False):
    """Index of the suite colon of tokens[lo:hi] -- the
    first colon at the range's own bracket depth in a
    range starting with a suite starter -- or None.
    A lambda at that depth before it makes the first
    colon the lambda's, not the suite's (``while lambda
    x: x: pass``), so that refuses.  A comment item
    *after* the colon (in the body) never refuses: the
    scan stops at the colon, and splitting there does
    not move a body comment.  A comment before the colon
    refuses the wrap-level candidates, whose render
    would drop it; the item-level split in _render_item
    renders the head as its own item, comment segment
    preserved, so it passes ``head_comment_ok``.
    Dict/slice/annotation colons sit inside brackets,
    deeper than the range, and never match."""
    tokens = ctx.tokens
    if lo >= hi or isinstance(tokens[lo], _Item) \
            or tokens[lo].raw not in _SUITE_STARTERS:
        return None
    base = ctx.depths[lo]
    for i in range(lo, hi):
        tok = tokens[i]
        if isinstance(tok, _Item):
            if head_comment_ok:
                continue
            return None
        if ctx.depths[i] != base:
            continue
        if tok.raw == "lambda":
            return None
        if tok.kind == "OP" and tok.raw == ":" and i > lo:
            return i
    return None


def _suite_candidate_gen(ctx, depth, lo, hi, reserve,
                         effective, colon):
    """Split a whole suite item at its colon: head
    through the colon at ``depth``, body as its own
    logical line at ``depth + 1``, no continuation
    slash.  ``while <96>: pass`` wrapped to 102 --
    greedy chunk merging rejects the 101 ``<96>:``
    chunk (over the limit), so it splits before the
    colon and the atom carries the slash instead --
    although the block shape ``while \\`` / ``<96>:`` /
    ``pass`` is a fixed point at 101, and at ``<95>``
    it even fits (100) where the split shape is 101.
    The same holds for ``except E as <96>:``,
    ``with a as <96>:`` and a suite inside a block.
    Head and body wrap in their own contexts at their
    own item depths, exactly as the next format
    re-segments them (continuation floor included), so
    the shape is a fixed point; only a whole item
    (``lo``/``hi``/``depth`` the item's own) decomposes
    that way, so anything else refuses.  Yields
    sub-wrap requests; returns (candidate, lines_max)
    or None when either part cannot stay below
    ``effective``."""
    if lo != 0 or hi != len(ctx.tokens) \
            or depth != ctx.item_depth \
            or colon + 1 >= hi:
        return None
    if any(isinstance(tok, _Item)
           for tok in ctx.tokens[lo:hi]):
        # A wrap render skips comment items, so this
        # candidate would drop the comment; the
        # item-level split in _render_item renders head
        # and body as items and keeps it in place.
        return None
    pair = ctx.suite_cache.get(colon)
    if pair is None:
        pair = (
            _WrapContext(ctx.tokens[lo:colon + 1], depth),
            _WrapContext(ctx.tokens[colon + 1:hi],
                         depth + 1))
        ctx.suite_cache[colon] = pair
    head_ctx, body_ctx = pair
    head, head_longest, _head_last, _head_depth = yield (
        "wrap", head_ctx, depth, 0, colon + 1 - lo, 0,
        effective)
    if head is None:
        return None
    body, body_longest, body_last, body_depth = yield (
        "wrap", body_ctx, depth + 1, 0, hi - colon - 1,
        reserve, effective)
    if body is None:
        return None
    longest = max(head_longest, body_longest)
    lines_max = max(longest, body_last + reserve)
    return (_Rope((head, body)), longest, body_last,
            body_depth), lines_max


def _wrap_compute_gen(ctx, depth, lo, hi, reserve, cap=None):
    """Render tokens[lo:hi] as physical lines (no trailing
    comment; the caller appends it to the last line, counted in
    ``reserve``).  The bracket stack open before tokens[lo] is
    ctx.nodes[lo] at depth ctx.depths[lo].  The result
    depends on the tokens alone, never on the author's line
    breaks, so it is a fixed point.
    Yields sub-wrap/chunk requests to the _wrap driver;
    returns (rope, longest line, last line length, last
    chunk depth).  Longest excludes multi-line string
    content lines (see _WrapContext.range_stats), so
    wrapping the code around a long-content string is
    judged by its code lines alone.

    ``cap`` (see _wrap): only a result whose longest line,
    reserve included, stays below the cap is wanted; when
    none does, the sentinel ``(None, cap, cap, depth)``
    returns without exploring candidates that cannot stay
    below it.  With no cap the search first asks the
    capped-at-101 question (a fitting wrap, explored with
    every doomed candidate pruned by its indent/lower
    bound); when the bound already proves nothing fits
    it asks capped at bound+1 instead, so a candidate
    meeting the bound -- the exact optimum, in the same
    candidate order the uncapped search would pick it --
    is found without exploring candidates over the
    bound.  Only when that finds nothing does it explore
    uncapped for the best non-fitting shape."""
    tokens = ctx.tokens
    indent = INDENT * depth
    if cap is not None and lo < hi \
            and not isinstance(tokens[lo], _Item) \
            and 4 * depth + 1 >= cap:
        # The indent alone reaches the cap: no candidate
        # here can stay below it, whatever it contains.
        return None, cap, cap, depth
    # Flat fit by prefix lengths (first/last fragment
    # aware, see flat_stats), rendering only a flat that
    # fits or is returned: rendering the whole remaining
    # tail at every sibling group just to learn it is
    # over the limit was quadratic, and rendering a
    # multi-line string to measure it copied its content.
    flat_longest, flat_last = ctx.range_stats(depth, lo, hi)
    flat_max = max(flat_longest, flat_last + reserve)
    if flat_max <= LINE_LIMIT:
        text = indent + ctx.render(lo, hi)
        return _Rope((text,)), flat_longest, flat_last, depth
    # Lower bound on any candidate's longest line: meeting
    # it ends the search (see _WrapContext.lower_bound).
    bound = ctx.lower_bound(depth, lo, hi)
    if cap is not None and bound >= cap:
        return None, cap, cap, depth
    if bound >= flat_max:
        text = indent + ctx.render(lo, hi)
        return _Rope((text,)), flat_longest, flat_last, depth
    if cap is None:
        # Bound-seeking first (see the docstring): a
        # candidate found under the cap is the exact result
        # the uncapped search would return, found without
        # exploring candidates over the cap -- exploding
        # deep nesting level by level was the quadratic/
        # worse cost there, and in deep non-fitting nesting
        # the uncapped search repeated the capped one's
        # whole exploration.  Finding nothing falls
        # through to the exact search below.  Where the
        # bound is not tight -- mixed nesting whose
        # ``{k:`` breaks the opener run, or a long-name
        # run whose bound now sits below the optimum --
        # the greedy chunk packing estimate (see
        # _chunk_estimate) chooses the cap instead, so
        # the search asks for the packed candidate it can
        # find rather than proving the bound cap empty.
        # The estimate is only trusted near the bound: a
        # packing far over it (a single huge segment the
        # group explosion would have split) keeps the
        # bound cap, whose pruning is the stronger one.
        bound_cap = max(LINE_LIMIT, bound) + 1
        if hi - lo >= 40:
            estimate = _chunk_estimate(
                ctx, depth, lo, hi, reserve)
            if estimate is not None \
                    and bound_cap <= estimate + 1 \
                    <= bound_cap + 80:
                capped = yield ("wrap", ctx, depth, lo, hi,
                                reserve, estimate + 1)
                if capped[0] is not None:
                    return capped
        capped = yield ("wrap", ctx, depth, lo, hi, reserve,
                        bound_cap)
        if capped[0] is not None:
            return capped
    # Break at the commas of a bracket group (a single long
    # element explodes too).  Try the widest groups first; keep
    # the candidate whose longest line is shortest, so a small
    # early group never hides the group that actually fits.
    best = None
    best_max = None
    pruned = False
    for open_i, close_i in _bracket_groups(ctx, lo, hi):
        # A candidate only matters below the cap and below
        # the best so far; its elements sit at depth+1, so
        # that indent alone can doom every remaining group
        # candidate (deep nesting exploding past indent 25
        # under the fit cap) without exploring any of them.
        effective = cap
        if best_max is not None:
            effective = best_max if effective is None \
                else min(effective, best_max)
        if effective is not None \
                and 4 * (depth + 1) + 1 >= effective:
            break
        if close_i == open_i + 1:
            # An empty pair has no element to explode;
            # its closer break is the fallback below,
            # after the chunk candidates, so a fitting
            # chunk shape is never restyled into it.
            continue
        candidate = yield from _group_candidate_gen(
            ctx, depth, lo, hi, reserve, open_i, close_i,
            effective, best_max)
        if candidate is None:
            continue
        cand, lines_max = candidate
        if lines_max <= LINE_LIMIT:
            return cand
        if best is None or lines_max < best_max:
            best, best_max = cand, lines_max
            if best_max <= bound:
                pruned = True
                break
    # No bracket group fits: break before operators / after
    # top-level commas and semicolons, greedy chunks under the
    # limit, the continuation backslash (where one is added)
    # counted in the limit.
    # Cuts depend on the range alone (the bracket stack is
    # determined by lo) and are shared through _cuts_stream:
    # the same range is wrapped at many depths/reserves in
    # nested candidates, and rescanning it for cuts at each
    # depth -- the old cache kept only a fully consumed
    # scan, and a chunk candidate abandoning early left
    # nothing cached -- was the deep-nesting cost.  The scan
    # itself stays lazy: a chunk candidate that abandons on
    # its first chunk never scans the tail for cuts, so a
    # no-fit sibling tail stays linear even where the lower
    # bound does not prune the chunk candidate.
    for after in (False, True):
        if pruned:
            break
        if after and best is not None and best_max <= LINE_LIMIT:
            # Break-before (or a group) already fits: the
            # after-break is only the fallback for when it
            # cannot, never a restyle of a fitting line.
            break
        entry = ctx.cuts_cache.get((lo, hi, after))
        if entry is None:
            entry = [[], False]
            ctx.cuts_cache[(lo, hi, after)] = entry
        elif entry[1] and not entry[0]:
            continue
        elif after and entry[1]:
            plain = ctx.cuts_cache.get((lo, hi, False))
            if plain is not None and plain[1] \
                    and entry[0] == plain[0]:
                continue
        limit = best_max
        if cap is not None:
            limit = cap if limit is None \
                else min(limit, cap)
        cuts = _cuts_stream(
            tokens, lo, hi, ctx.depths[lo], ctx.nodes[lo],
            after, entry)
        candidate = yield ("chunk", ctx, depth, lo, hi,
                           reserve, cuts, limit)
        if candidate is None:
            continue
        _rope, longest, last, _last_depth = candidate
        lines_max = max(longest, last + reserve)
        if best is None or lines_max < best_max:
            best, best_max = candidate, lines_max
            if best_max <= bound:
                break
    if not pruned and (best is None or (
            best_max > LINE_LIMIT and best_max > bound)):
        # Empty-pair closer fallback: ``x = f()?.b<97>``
        # (and ``[]?.``, ``f().``) stayed at 101 -- the
        # group loop skips an empty pair and greedy chunk
        # merging swallows its closer back into the head
        # chunk -- although breaking before the closer
        # seats ``)?.b<97>`` on the tail line at depth
        # itself and fits.  Only a postfix tail (``.`` /
        # ``?.`` / a call or subscript glued to the
        # closer) or a reserve-carrying tail can gain
        # from the shallower seat, and only when no
        # group/chunk candidate already fits, so fitting
        # shapes keep their form.  The output re-segments
        # as a head segment plus a closer segment seated
        # one level below the level the head left, which
        # is this depth, so it is a fixed point.
        effective = cap
        if best_max is not None:
            effective = best_max if effective is None \
                else min(effective, best_max)
        tried = 0
        start = bisect.bisect_left(ctx.empty_opens, lo)
        stop = bisect.bisect_left(ctx.empty_opens, hi)
        for open_i, close_i in \
                ctx.empty_pairs[start:stop]:
            if tried >= 8:
                break
            nxt = tokens[close_i + 1] \
                if close_i + 1 < hi else None
            postfix = nxt is not None \
                and not isinstance(nxt, _Item) \
                and nxt.raw in (".", "?", "(", "[")
            if not postfix and not (
                    reserve and close_i + 1 == hi):
                continue
            if effective is not None and ctx.lower_bound(
                    depth, close_i, hi) >= effective:
                continue
            tried += 1
            candidate = yield from _group_candidate_gen(
                ctx, depth, lo, hi, reserve, open_i,
                close_i, effective, best_max)
            if candidate is None:
                continue
            cand, lines_max = candidate
            if lines_max <= LINE_LIMIT:
                return cand
            if best is None or lines_max < best_max:
                best, best_max = cand, lines_max
                if best_max <= bound:
                    break
                effective = best_max if cap is None \
                    else min(cap, best_max)
    if not pruned and (best is None or (
            best_max > LINE_LIMIT and best_max > bound)):
        # Colon candidates, only when no candidate fits
        # (a fitting shape is never restyled into them):
        # greedy merging rejects a chunk over the limit
        # even when that chunk is the optimum, so
        # ``while <96>: pass`` split before the colon at
        # 102 although keeping atom+colon together is
        # 101.  With a body in the item the suite split
        # (see _suite_candidate_gen) is that shape; with
        # the colon ending the range (``while <96>:`` /
        # ``match <96>:`` with the body on the next
        # lines, an author segment likewise) a chunk
        # candidate over a subset of the after-cuts --
        # the before-colon cut dropped, every other cut
        # kept -- merges the atom+colon chunk the greedy
        # pass refused.  Either must strictly beat the
        # best candidate (and the flat line, and stay
        # below the cap) to be taken.
        effective = flat_max
        if best_max is not None:
            effective = min(effective, best_max)
        if cap is not None:
            effective = min(effective, cap)
        colon = _suite_colon(ctx, lo, hi)
        if colon is not None and colon + 1 < hi:
            candidate = yield from _suite_candidate_gen(
                ctx, depth, lo, hi, reserve, effective,
                colon)
            if candidate is not None:
                cand, lines_max = candidate
                if lines_max < effective:
                    best, best_max = cand, lines_max
        elif colon is not None and colon == hi - 1:
            cuts = _break_cuts(
                tokens, lo, hi, ctx.depths[lo],
                ctx.nodes[lo], after=True)
            if colon in cuts:
                subset = [cut for cut in cuts
                          if cut != colon]
                candidate = yield (
                    "chunk", ctx, depth, lo, hi, reserve,
                    subset, effective)
                if candidate is not None:
                    _rope, longest, last, _last_depth = \
                        candidate
                    lines_max = max(longest,
                                    last + reserve)
                    if lines_max < effective:
                        best, best_max = candidate, lines_max
    if best is not None and best_max < flat_max:
        return best
    if cap is not None and flat_max >= cap:
        # No candidate stayed below the cap and neither
        # does the flat line: the sentinel, not a shape.
        return None, cap, cap, depth
    text = indent + ctx.render(lo, hi)
    return _Rope((text,)), flat_longest, flat_last, depth


def _is_continuation_start(tokens, i):
    """True when tokens[i] starts an operator-continuation chunk
    (binary/word operator, augmented assignment or attribute
    dot after an operand)."""
    tok = tokens[i]
    if isinstance(tok, _Item) or i == 0:
        return False
    prev = tokens[i - 1]
    if isinstance(prev, _Item):
        return False
    if tok.kind == "STRING" and prev.kind == "STRING":
        return True
    if prev.raw in (",", "(", "[", "{", ":", ";") \
            or prev.raw in _BINARY:
        return False
    if tok.kind == "OP":
        return tok.raw == "." or (
            tok.raw in _BINARY
            and tok.raw not in ("->", ":=", "=")
            and not _is_unary(tokens, i))
    return tok.kind == "NAME" and tok.raw in _WORD_BREAKS | {"not"}


def _render_item_lines(item):
    """Physical lines for one logical-line item, without
    the suite-split candidate in _render_item."""
    if item.is_comment:
        return [INDENT * item.depth + item.comment]
    tokens = item.tokens
    trailing = "  " + item.trailing if item.trailing else ""
    has_inner_comment = any(isinstance(t, _Item) for t in tokens)
    has_multiline = any(
        not isinstance(t, _Item) and "\n" in t.raw for t in tokens)

    def line_of(tok):
        return tok.first_line if isinstance(tok, _Item) else tok.line

    spanned = tokens and line_of(tokens[-1]) > line_of(tokens[0])
    if item.no_wrap and not has_inner_comment and not spanned:
        # A ui structural line: the ui parser reads physical
        # lines, so wrapping it (the old break after ``=``)
        # produced ui syntax it rejects.  It stays on one
        # line however long, spacing normalized only; a
        # multi-line string value keeps its content lines.
        return [INDENT * item.depth + _render_tokens(tokens)
                + trailing]
    ctx = _WrapContext(tokens, item.depth)
    if not has_inner_comment and not has_multiline and (
            not spanned
            or 4 * item.depth + ctx.flat_len(0, len(tokens))
            + len(trailing) <= LINE_LIMIT):
        # One line (joining a bracket group that fits), or a
        # canonical wrap of a single physical line.  A spanned
        # over-limit line keeps the author's segments below,
        # reindented by bracket depth: the wrap of each segment
        # and the segment indents agree, so the result is a
        # fixed point without destroying author grouping.
        lines, _longest, _last, _last_depth = _wrap(
            ctx, item.depth, 0, len(tokens),
            reserve=len(trailing))
    else:
        # A comment inside the brackets or a multi-line string:
        # keep the author's physical segments (a comment must
        # never move across code), reindented by bracket depth
        # so nested groups and operator continuations land at
        # the same indent the canonical wrap would give them.
        # A segment is a run of tokens on one physical line,
        # where a multi-line token occupies every line from
        # its start to its end: tokens (or an inner comment)
        # on the string's last line belong to its segment,
        # so ``b""",  # note`` stays trailing the string
        # instead of the comma/comment splitting onto a
        # segment of their own below it.  For single-line
        # tokens end == start, so this is the old grouping.
        def end_line(tok):
            return tok.last_line if isinstance(tok, _Item) \
                else tok.line + tok.raw.count("\n")

        segments = []
        start = 0
        for i in range(1, len(tokens)):
            if line_of(tokens[i]) != end_line(tokens[i - 1]):
                segments.append((start, i))
                start = i
        segments.append((start, len(tokens)))
        # Which segments need a continuation backslash on the
        # previous segment's last line, so its wrap can reserve
        # the two chars against the limit.
        needs_slash = []
        for index, (a, b) in enumerate(segments):
            code = [i for i in range(a, b)
                    if not isinstance(tokens[i], _Item)]
            if index == 0 or not code:
                needs_slash.append(False)
                continue
            needs_slash.append(_needs_slash(tokens, ctx, code[0]))
        lines = []
        # Indent level of the contents of the currently open
        # exploded group, tracked segment by segment: a segment
        # ending in an opener raises it by one level (however
        # many brackets that segment opened -- exploding an
        # inner group alone is one level, not two), capped at
        # the bracket depth it sits at when the opener
        # follows a linking word (a ternary ``else [``
        # segment already sits one level in, so its elements
        # sit at that level, not one deeper), a segment
        # starting with a closer sits one level below it, and
        # grouped/mid-element segments keep the level the
        # author grouped at.  This is the same level the
        # canonical wrap assigns, so its output is a fixed
        # point under this segment path.
        level = item.depth
        # Contents level of each bracket still open, and
        # the per-depth expression frames, for
        # _level_after_segment: stacked closers on a
        # multi-line string's last-fragment line restore
        # the outer group's level instead of leaving the
        # atom's depth behind for the next sibling, and
        # a separator/lambda/operator link split onto a
        # continuation segment keeps its seating.
        bracket_levels = []
        frames = [[False, False, False, [], 0,
                   item.depth + 1, False, False, False]]
        for index, (a, b) in enumerate(segments):
            comments = [(i, tokens[i]) for i in range(a, b)
                        if isinstance(tokens[i], _Item)]
            code = [i for i in range(a, b)
                    if not isinstance(tokens[i], _Item)]
            if not code:
                for _at, comment in comments:
                    lines.append(
                        INDENT * max(level, item.depth + 1)
                        + comment.comment)
                continue
            stack = ctx.stack_at(a)
            if index == 0:
                seg_depth = item.depth
            elif tokens[code[0]].raw in _CLOSERS:
                seg_depth = max(item.depth, level - 1)
            else:
                seg_depth = max(level, item.depth + 1)
            if needs_slash[index] and lines \
                    and not lines[-1].endswith("\\") \
                    and (ctx.depths[code[0]] == 0
                         or len(lines[-1]) + 2 <= LINE_LIMIT):
                # Explicit continuation (or the backslash the
                # canonical wrap puts before an operator chunk
                # inside brackets): put it back or the next
                # segment would read as a new statement / a
                # different grouping on the next format.
                # Inside brackets it is only a style marker,
                # so it is dropped when it would break the
                # line limit (see _needs_slash); at depth 0
                # it is the continuation itself and stays.
                lines[-1] += " \\"
            reserve = 0
            if index + 1 < len(segments) \
                    and needs_slash[index + 1]:
                reserve += 2
            if comments:
                reserve += 2 + len(comments[-1][1].comment)
            if index == len(segments) - 1:
                reserve += len(trailing)
            if item.no_wrap:
                # A spanned ui structural line (a state value
                # across lines, a comment inside it) keeps the
                # author's segments unwrapped, like the
                # single-line case above.
                seg = [INDENT * seg_depth + _render_tokens(
                    tokens, stack, a, b, ctx.lambda_colons,
                    ctx.param_eqs)]
                last_depth = seg_depth
            else:
                # A segment holding a multi-line string wraps
                # like any other: the code around the string
                # breaks at natural cuts, the string's raw
                # content is never touched, and its interior
                # content lines do not count against the
                # limit (range_stats).  Rendering it flat
                # left a long prefix before the string over
                # the limit with no wrap at all.
                seg, _longest, _last, last_depth = _wrap(
                    ctx, seg_depth, a, b, reserve=reserve)
            lines.extend(seg)
            # The level after this segment is the level its
            # *output lines* leave behind, not a function of
            # the author segment as a whole: the next format
            # re-segments those lines and tracks the level
            # line by line, so deriving it from the segment
            # (seg_depth+1 for an opener-ending segment whose
            # wrap put the opener on a deeper continuation
            # chunk, item.depth for a closer segment whose
            # tail continued deeper) made the next segment's
            # indent drift between formats.  From the last
            # output line: an opener raises one level from
            # that line, inside brackets the level is that
            # line's depth (floored at item_depth+1), and
            # with brackets closed it is that line's depth --
            # the continuation context the next segment sits
            # in.  The wrap carries that last chunk depth
            # up itself: a multi-line string's last physical
            # line is content, not indent, so it cannot be
            # read back off the output line.  The bracket
            # stack in _level_after_segment additionally
            # restores the outer contents level when this
            # segment ends in stacked closers (a multi-line
            # string's last-fragment line), which have no
            # closer segment of their own to step down, and
            # when a merged closing line descends out of
            # its group and opens a new bracket after a
            # link (``    ]) + f(``).
            if item.no_wrap:
                level = _level_after(
                    tokens, ctx, a, b, last_depth)
            else:
                level = _level_after_segment(
                    tokens, ctx, a, b, last_depth,
                    bracket_levels, seg_depth, frames)
            for _at, comment in comments:
                # A comment that trailed code on its physical
                # line stays trailing that segment; it never
                # moves across the tokens after it.
                lines[-1] += "  " + comment.comment
    if trailing:
        lines[-1] += trailing
    return lines


def _rendered_max(lines, tokens):
    """Longest code line in rendered ``lines``: multi-line
    string interior content lines are excluded (they are
    content, never counted against the limit), matched by
    multiplicity so a code line that happens to equal an
    interior line still leaves that length counted."""
    interior = {}
    for tok in tokens:
        if isinstance(tok, _Item) or "\n" not in tok.raw:
            continue
        for line in tok.raw.split("\n")[1:-1]:
            interior[line] = interior.get(line, 0) + 1
    longest = 0
    for line in lines:
        if interior.get(line):
            interior[line] -= 1
            continue
        longest = max(longest, len(line))
    return longest


def _render_item(item):
    """Physical lines for one logical-line item.

    A suite item whose rendering passes the limit also
    tries splitting at its colon here, head and body
    rendered as the separate logical lines they become:
    ``while <95>: f(a,  # note`` / ``c)`` stayed at 101
    (split before the colon, atom carrying the slash)
    although the block shape ``while \\`` / ``<95>:`` /
    ``    f(a,  # note`` / ``        c)`` fits at 100.
    The wrap-level suite candidate cannot generate that
    shape: the inner comment sends the item down the
    author-segment path, which wraps segment by segment
    and never sees the whole item, and a whole-item wrap
    would drop the comment (its render skips _Items).
    Rendering head and body as items keeps every comment
    in its segment, in place, and the result re-segments
    as exactly those two items, so it is a fixed point.
    Only a strictly shorter longest line is taken, so a
    fitting (or equally long) inline suite keeps its
    shape -- never a restyle."""
    lines = _render_item_lines(item)
    if item.is_comment or item.no_wrap or not item.tokens \
            or isinstance(item.tokens[0], _Item) \
            or item.tokens[0].raw not in _SUITE_STARTERS:
        return lines
    normal_max = _rendered_max(lines, item.tokens)
    if normal_max <= LINE_LIMIT:
        return lines
    ctx = _WrapContext(item.tokens, item.depth)
    colon = _suite_colon(
        ctx, 0, len(item.tokens), head_comment_ok=True)
    if colon is None or colon + 1 >= len(item.tokens):
        return lines
    head = _Item(item.depth, item.first_line)
    head.tokens = item.tokens[:colon + 1]
    head.last_line = item.tokens[colon].line
    body_first = item.tokens[colon + 1]
    body = _Item(
        item.depth + 1,
        body_first.first_line
        if isinstance(body_first, _Item) else body_first.line)
    body.tokens = item.tokens[colon + 1:]
    body.trailing = item.trailing
    body.last_line = item.last_line
    split = _render_item(head) + _render_item(body)
    if _rendered_max(split, item.tokens) < normal_max:
        return split
    return lines


def _fix_comment_depths(items):
    """Own-line comments take the depth of the code they precede,
    unless their original indent puts them inside the block above
    (a trailing comment at the end of a function body stays in
    the function).  One reverse pass: a file of nothing but
    comments must not turn quadratic."""
    nxt = None
    for item in reversed(items):
        if not item.is_comment:
            nxt = item
            continue
        if nxt is None:
            item.depth = item.depth_at_pos if item.orig_indent \
                else 0
        elif item.orig_indent > 0 and item.depth_at_pos > nxt.depth \
                and item.orig_indent >= 4 * nxt.depth + 1:
            item.depth = item.depth_at_pos
        else:
            item.depth = nxt.depth


def _attached_flags(items, predicate, ignore_blanks=False):
    """attached[i]: item i is a comment in a comment chain
    ending at a code item matching predicate.  With
    ignore_blanks the chain runs through blank lines too:
    before a dedent keyword the blank after the comment is
    removed, so a comment separated from ``else`` by a blank
    becomes attached on the next format -- deciding attachment
    by the author's blank made blank-before-and-after a
    comment before ``else`` non-idempotent.  One reverse
    pass, linear in comment count."""
    flags = [False] * len(items)
    chain = False
    for index in range(len(items) - 1, -1, -1):
        item = items[index]
        if not item.is_comment:
            chain = predicate(item)
            continue
        nxt = items[index + 1] if index + 1 < len(items) else None
        flags[index] = bool(
            chain and nxt is not None
            and (ignore_blanks
                 or nxt.first_line - item.last_line <= 1))
        chain = flags[index]
    return flags



def _mark_ui_items(items):
    """Flag ui structural lines no_wrap (see _render_item).

    The ui block is the top-level ``ui Name:`` item and every
    deeper item until the next top-level code item; inside it,
    window/state/element/action-header lines are structural,
    while an action body (deeper than its header) is ordinary
    code and wraps normally.  Comments neither start nor end
    an action body."""
    in_ui = False
    action_depth = None
    for item in items:
        if item.is_comment:
            continue
        first = item.first_raw()
        if item.depth == 0:
            in_ui = first == "ui"
            action_depth = None
            if in_ui:
                item.no_wrap = True
            continue
        if not in_ui:
            continue
        if action_depth is not None \
                and item.depth > action_depth:
            continue
        item.no_wrap = True
        action_depth = item.depth if first == "action" else None


def format_source(source):
    """Format ONYX source text; return the formatted text.

    The caller must have validated syntax (parse, ui included)
    first.  CRLF/CR normalize to LF and one leading BOM drops.
    """
    return _format_source(source, check=True)


def _format_source(source, check):
    if not check:
        return _format_once(source)
    # Iterate to a verified fixed point.  The wrap rules are
    # aligned so the first pass normally lands there (the
    # second pass is then just the old idempotence guard), but
    # a valid file must never be refused because one pass
    # still moved -- author-segment grouping is information
    # the first pass consumes, and consuming it can change
    # what the next pass sees.  Each pass preserves the
    # token/comment signature (checked in _format_once), so
    # the fixed point preserves it too.  Only a cycle or
    # non-convergence -- a formatter bug -- refuses.
    formatted = _format_once(source)
    seen = {formatted}
    for _pass in range(20):
        again = _format_once(formatted)
        if again == formatted:
            return formatted
        if again in seen:
            raise ValueError(
                "internal formatter error: formatting cycles "
                "instead of reaching a fixed point; refusing")
        seen.add(again)
        formatted = again
    raise ValueError(
        "internal formatter error: formatting is not "
        "idempotent; refusing")


def _format_once(source):
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    source = ir.strip_bom(source)
    items = _build_items(source)
    if not items:
        return ""
    _fix_comment_depths(items)
    attached_starter = _attached_flags(
        items,
        lambda item: item.depth == 0
        and item.block_starter() in _TOP_BLOCK_STARTERS | {"@"})
    attached_dedent = _attached_flags(
        items,
        lambda item: item.first_raw() in (
            "else", "elif", "except", "finally"),
        ignore_blanks=True)
    _mark_ui_items(items)

    # Blank-line policy.  ``blanks`` is the author's blank count
    # before each item, capped at one, then the enforced rules.
    out_lines = []
    block_stack = []  # (depth, starter) of enclosing blocks
    prev_code = None
    for index, item in enumerate(items):
        prev = items[index - 1] if index else None
        blanks = 0
        if prev is not None:
            blanks = min(1, max(0, item.first_line
                                - prev.last_line - 1))
            # No blank after a block opener (a comment between
            # the opener and the body does not resurrect it) or
            # before a dedent keyword or its attached comments.
            if prev_code is not None and prev_code.tokens and \
                    prev_code.tokens[-1].raw == ":" and \
                    item.depth > prev_code.depth:
                blanks = 0
            if not item.is_comment and item.first_raw() in (
                    "else", "elif", "except", "finally"):
                blanks = 0
            if item.is_comment and attached_dedent[index] \
                    and prev_code is not None:
                blanks = 0
            # Exactly one blank before a top-level block starter
            # (or its attached comment block / decorator), and
            # after a top-level block ends.
            starter_at = None
            if item.depth == 0 and not item.is_comment and \
                    item.block_starter() in _TOP_BLOCK_STARTERS:
                starter_at = index
            elif item.depth == 0 and not item.is_comment and \
                    item.first_raw() == "@":
                starter_at = index
            elif item.is_comment and item.depth == 0 \
                    and attached_starter[index] \
                    and (prev is None or not prev.is_comment
                         or item.first_line - prev.last_line > 1):
                starter_at = index
            if starter_at is not None and prev is not None and \
                    not (not prev.is_comment
                         and prev.first_raw() == "@") and \
                    not (prev.is_comment and item.first_line
                         - prev.last_line <= 1):
                blanks = 1
            if item.depth == 0 and prev is not None and \
                    prev.depth > 0 and any(
                        d == 0 and starter in _TOP_BLOCK_STARTERS
                        for d, starter in block_stack):
                blanks = 1
            # An inline top-level block ends on its own line
            # (``def f() -> int: return 1``): the blank after
            # a top-level block is owed there too, not only
            # after an indented body.  A header-only line
            # (ends with the colon) is not an ending -- its
            # body follows.
            if item.depth == 0 and prev is not None \
                    and not prev.is_comment \
                    and prev.depth == 0 \
                    and prev.block_starter() \
                    in _TOP_BLOCK_STARTERS \
                    and prev.tokens \
                    and prev.tokens[-1].raw != ":":
                blanks = 1
        out_lines.extend([""] * blanks)
        out_lines.extend(_render_item(item))
        # Track enclosing block starters for the after-block rule.
        while block_stack and block_stack[-1][0] >= item.depth \
                and not item.is_comment:
            block_stack.pop()
        if not item.is_comment and item.tokens and \
                item.tokens[-1].raw == ":":
            block_stack.append((item.depth,
                                item.block_starter()))
        if not item.is_comment:
            prev_code = item
    formatted = "\n".join(out_lines) + "\n"
    # Safety net, proven on every pass: whitespace only (the
    # token/comment signature).  Failing means a formatter
    # bug; refuse instead of handing back a changed program.
    # A formatted text that no longer even lexes is the same
    # refusal, never a raw traceback.  (The fixed-point guard
    # is the iteration in _format_source.)
    source_signature = _signature(source)
    try:
        formatted_signature = _signature(formatted)
    except ir.FrontendSyntaxError as e:
        raise ValueError(
            "internal formatter error: formatted output does "
            f"not lex ({e.message}); refusing") from e
    if source_signature != formatted_signature:
        raise ValueError(
            "internal formatter error: formatting would change "
            "the token stream; refusing")
    return formatted


def _diff_header_name(path):
    """The diff header's file name: the basename, however the
    path was spelled, with terminal-hostile characters
    escaped visibly.  A file name is arbitrary user text: a
    newline in it forged extra diff header lines, and an
    ESC/OSC sequence in it reached the terminal (or a JSON
    consumer's terminal) raw.  Backslash is escaped too, so
    a literal ``\\n`` in a name cannot pose as an escaped
    newline; ordinary names, Arabic included, are spelled
    exactly as before.  Only the header is escaped -- the
    diff body stays byte-for-byte the source lines."""
    name = os.path.basename(path.rstrip("/\\")) or path
    out = []
    for ch in name:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code < 0x20 or 0x7f <= code <= 0x9f:
            out.append("\\x%02x" % code)
        elif 0xd800 <= code <= 0xdfff \
                or code in (0x2028, 0x2029) \
                or 0x202a <= code <= 0x202e \
                or 0x2066 <= code <= 0x2069:
            out.append("\\u%04x" % code)
        else:
            out.append(ch)
    return "".join(out)


def diff_source(original, formatted, path):
    """Unified diff of ``original`` against ``formatted`` with
    a deterministic header (the file's basename, however the
    path was spelled, escaped by _diff_header_name so a
    newline/ANSI sequence in the name cannot forge header
    lines or reach the terminal raw) and explicit markers
    where a line's ending itself is the difference: CRLF/CR
    endings and a missing final newline never merge into
    the next diff line or vanish.

    Linear-time bounded-resync alignment, not difflib:
    ``SequenceMatcher(autojunk=False)`` is quadratic on a
    file of many repeated lines (8000 identical comment
    lines with one changed line at the end took ~14s), and
    ``autojunk=True`` only hides that behind a popularity
    heuristic.  Formatting changes are local -- a line
    respaced, a blank inserted, one logical line wrapped
    into many or joined from many -- so the alignment walks
    both record lists once, extends equal runs, and at a
    difference searches a bounded window (32 records on
    either side, plus the first occurrence of a near line
    however far the other side has moved, which is the
    wrap/join explosion case) for the next resync anchor.
    Each change region costs O(window) hash lookups, so the
    whole diff is O(records).  The result is always a valid
    unified diff (applying it to ``original`` yields
    ``formatted``); it is not promised minimal, and a long
    run with no resync anchor falls back to bounded replace
    chunks rather than an unbounded search."""
    def records(text):
        return [(m.group(1), m.group(2)) for m in re.finditer(
            r"([^\r\n]*)(\r\n|\r|\n|$)", text) if m.group(0)]

    before, after = records(original), records(formatted)
    if before == after:
        return ""
    name = _diff_header_name(path)
    out = [f"--- {name}\n", f"+++ {name} (formatted)\n"]

    # Position lists for first-occurrence resync lookups.
    positions = []
    for side in (before, after):
        index = {}
        for pos, record in enumerate(side):
            index.setdefault(record, []).append(pos)
        positions.append(index)
    before_at, after_at = positions
    window = 32
    n, m = len(before), len(after)
    opcodes = []

    def emit(tag, i1, i2, j1, j2):
        if i1 == i2 and j1 == j2:
            return
        if opcodes and opcodes[-1][0] == tag \
                and opcodes[-1][2] == i1 \
                and opcodes[-1][4] == j1:
            opcodes[-1] = (tag, opcodes[-1][1], i2,
                           opcodes[-1][3], j2)
        else:
            opcodes.append((tag, i1, i2, j1, j2))

    def run_at(i, j):
        """Equal records from (i, j), capped at 8: enough to
        tell a genuine resync anchor from a repeated line."""
        run = 0
        while run < 8 and i + run < n and j + run < m \
                and before[i + run] == after[j + run]:
            run += 1
        return run

    def resync(i, j):
        """(di, dj) to skip to the next anchor, or None to
        fall back to a bounded replace chunk."""
        candidates = set()
        for di in range(min(window, n - i) + 1):
            if i + di >= n:
                break
            spots = after_at.get(before[i + di])
            if spots:
                at = bisect.bisect_left(spots, j)
                if at < len(spots) and (di or spots[at] > j):
                    candidates.add((di, spots[at] - j))
        for dj in range(min(window, m - j) + 1):
            if j + dj >= m:
                break
            spots = before_at.get(after[j + dj])
            if spots:
                at = bisect.bisect_left(spots, i)
                if at < len(spots) and (dj or spots[at] > i):
                    candidates.add((spots[at] - i, dj))
        candidates.add((n - i, m - j))
        scored = []
        for di, dj in candidates:
            if not di and not dj:
                continue
            run = run_at(i + di, j + dj)
            strong = run >= 3 or (
                run and (i + di + run >= n
                         or j + dj + run >= m)) or (
                i + di >= n and j + dj >= m)
            scored.append((di, dj, run, strong))
        # A local change first (replace/insert/delete a
        # line or two), then a wrap/join explosion (few
        # records on one side, however many on the other,
        # anchored by a real equal run), then any anchor
        # inside the window.  The terminal candidate is
        # only the last resort, never a reason to replace
        # the whole rest of the file over a local resync.
        local = [c for c in scored if c[0] + c[1] <= 4]
        if local:
            di, dj, _run, _strong = min(
                local,
                key=lambda c: (c[0] + c[1],
                               abs(c[0] - c[1]), -c[2]))
            return di, dj
        explosion = [c for c in scored
                     if min(c[0], c[1]) <= 2 and c[3]
                     and not (i + c[0] >= n and j + c[1] >= m)]
        if explosion:
            di, dj, _run, _strong = min(
                explosion, key=lambda c: c[0] + c[1])
            return di, dj
        near = [c for c in scored
                if c[0] + c[1] <= 2 * window
                and not (i + c[0] >= n and j + c[1] >= m)]
        if near:
            di, dj, _run, _strong = min(
                near,
                key=lambda c: (c[0] + c[1],
                               abs(c[0] - c[1]), -c[2]))
            return di, dj
        if n - i <= window and m - j <= window:
            return n - i, m - j
        return None

    i = j = 0
    while i < n or j < m:
        if i < n and j < m and before[i] == after[j]:
            start_i, start_j = i, j
            while i < n and j < m and before[i] == after[j]:
                i += 1
                j += 1
            emit("equal", start_i, i, start_j, j)
            continue
        if i >= n:
            emit("insert", i, i, j, m)
            break
        if j >= m:
            emit("delete", i, n, j, j)
            break
        skip = resync(i, j)
        if skip is None:
            di = min(window, n - i)
            dj = min(window, m - j)
        else:
            di, dj = skip
        tag = "replace" if di and dj else \
            "delete" if di else "insert"
        emit(tag, i, i + di, j, j + dj)
        i += di
        j += dj

    # Group opcodes into hunks with 3 lines of context, the
    # difflib get_grouped_opcodes(3) shape.
    context = 3
    codes = list(opcodes)
    if codes and codes[0][0] == "equal":
        tag, i1, i2, j1, j2 = codes[0]
        codes[0] = (tag, max(i1, i2 - context), i2,
                    max(j1, j2 - context), j2)
    if codes and codes[-1][0] == "equal":
        tag, i1, i2, j1, j2 = codes[-1]
        codes[-1] = (tag, i1, min(i2, i1 + context),
                     j1, min(j2, j1 + context))
    groups = []
    group = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal" and i2 - i1 > 2 * context:
            group.append((tag, i1, min(i2, i1 + context),
                          j1, min(j2, j1 + context)))
            groups.append(group)
            group = [(tag, max(i1, i2 - context), i2,
                      max(j1, j2 - context), j2)]
            continue
        group.append((tag, i1, i2, j1, j2))
    if group and not (len(group) == 1
                      and group[0][0] == "equal"):
        groups.append(group)

    for group in groups:
        first, last = group[0], group[-1]

        def span(start, stop):
            count = stop - start
            if count == 1:
                return str(start + 1)
            return f"{start + 1 if count else start},{count}"

        out.append(
            f"@@ -{span(first[1], last[2])} "
            f"+{span(first[3], last[4])} @@\n")
        for tag, i1, i2, j1, j2 in group:
            rows = []
            if tag in ("replace", "delete"):
                rows += [("-", record)
                         for record in before[i1:i2]]
            if tag in ("replace", "insert"):
                rows += [("+", record)
                         for record in after[j1:j2]]
            if tag == "equal":
                rows = [(" ", record)
                        for record in before[i1:i2]]
            for sign, (content, ending) in rows:
                out.append(f"{sign}{content}\n")
                if ending == "":
                    out.append("\\ No newline at end of file\n")
                elif ending == "\r\n":
                    out.append("\\ line ends with CRLF\n")
                elif ending == "\r":
                    out.append("\\ line ends with CR\n")
    return "".join(out)


def _signature(source):
    """Token raws + comment texts, in order: the semantics the
    formatter promises to preserve.  ``;`` statement separators
    are excluded (they become newlines)."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    source = ir.strip_bom(source)
    tokens = ir.Lexer(source).tokenize()
    events = []
    for tok in tokens:
        if tok.kind in ("NEWLINE", "INDENT", "DEDENT", "END"):
            continue
        raw = source[tok.start:tok.end]
        if raw == ";":
            continue
        events.append((tok.start, raw))
    for offset, _line, text, _indent, _own in _comments_in_gaps(
            source, tokens):
        events.append((offset, text))
    events.sort()
    return [text for _offset, text in events]
