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
  top-level ``def``/``struct``/``enum``/``ui``/``test`` (or the
  comment block attached to it) and after such a block ends, no
  blank line after a block opener or before a dedent;
- line limit 100 Unicode characters: a longer line breaks at the
  commas of a bracket group (one element per line, fixed +4
  continuation indent, a single long element included) or before
  binary/word operators (``and``/``or``/``in``/``is``), ternary and
  comprehension keywords, before/after a keyword-argument/default
  ``=`` or a walrus ``:=``, or after top-level commas/semicolons,
  with an explicit ``\\`` continuation where brackets do not
  already continue the line; the comma/backslash a break adds
  counts against the limit; a dict/slice/annotation colon and
  the ``import`` keyword are natural breaks too.  A long
  string/name is never cut, a ui structural line (window/state/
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

import frontend as ir

LINE_LIMIT = 100
INDENT = "    "

_BINARY = {
    "+", "-", "*", "/", "//", "%", "**", "@", "<<", ">>", "&", "|",
    "^", "==", "!=", "<", "<=", ">", ">=", "->", ":=",
    "+=", "-=", "*=", "/=", "//=", "%=", "@=", "&=", "|=", "^=",
    "<<=", ">>=",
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

    def ensure(line):
        nonlocal current
        if current is None:
            current = _Item(depth, line)
            current.depth_at_pos = depth
        return current

    def flush():
        nonlocal current, suite_state
        if current is not None and (current.tokens or current.comment):
            items.append(current)
        current = None
        suite_state = None

    for _offset, is_token, payload in events:
        if not is_token:
            line, text, indent, own = payload
            if (not own and bracket == 0 and current is not None
                    and current.tokens
                    and current.tokens[-1].line == line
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
            elif suite_state is True and tok.kind == "OP" \
                    and raw == ":" and bracket == 0:
                suite_state = "in"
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


def _eq_nospace(tokens, i, stack):
    """True for keyword-argument/default/ui-property ``=`` (no
    spaces): inside brackets after a name, or a ui property
    ``name=value`` following the element name / a previous
    property.  Assignment, annotated assignment (``x: int = 5``),
    subscript/attribute assignment and ``state name = value``
    keep spaces."""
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


def _space_before(tokens, i, stack):
    """One space between tokens[i-1] and tokens[i]?  ``stack`` is
    the bracket stack ('(', '[', '{') open before tokens[i]."""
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
        return prev.kind == "NUMBER"
    if p == ".":
        return False
    if c == ":":
        return False
    if p == ":":
        # Slice colon: no spaces either side.  Any other colon
        # (annotation, dict, case, lambda) takes one space after.
        if stack and stack[-1] == "[":
            return False
        return True
    if c == "=":
        return not _eq_nospace(tokens, i, stack)
    if p == "=":
        return not _eq_nospace(tokens, i - 1, stack)
    if c in ("(", "["):
        # Call/subscript/generic: glued to a name, ), ] or a
        # literal; a space after a keyword or operator word.
        if prev.kind == "NAME":
            return p in _UNARY_PREV_NAMES or p in (
                "def", "class", "struct", "enum", "test", "ui",
                "match", "case", "return", "assert", "yield")
        if prev.kind in ("STRING", "NUMBER"):
            return c == "["
        return p not in (")", "]", "}")
    if c == "{":
        # Dict/set display after a comma or binary operator
        # takes a space (``f(a, {b: c})``, ``a + {b: c}``);
        # after an opener it glues (handled above).
        return p == "," or p in _BINARY or (
            prev.kind == "NAME" and p in _UNARY_PREV_NAMES | {
                "return", "assert", "case"})
    if p == "@" and i == 1:
        return False  # decorator
    if c in ("+", "-", "~", "*", "**") and _is_unary(tokens, i):
        # Unary sign/star glues to its operand; a space separates
        # it from a preceding word (return -1, not ~x is glued
        # after not? no: `not -x` keeps the space via prev NAME).
        if p == ":" and stack and stack[-1] == "[":
            return False
        return prev.kind == "NAME" or p in _BINARY or p in (",", ":")
    if p in ("+", "-", "~", "*", "**") and _is_unary(tokens, i - 1):
        return False
    if c in _BINARY or p in _BINARY:
        return True
    # Word-like neighbours: name/name, name/string, string/name,
    # number/name (1 if ...), } else, ) -> handled above, etc.
    return True


def _render_tokens(tokens, stack=(), lo=0, hi=None):
    """Join tokens[lo:hi] with the spacing rules; ``stack`` is
    the bracket stack open before tokens[lo].  Lookback for
    spacing (ui properties, unary signs) sees the full list."""
    if hi is None:
        hi = len(tokens)
    out = []
    open_stack = list(stack)
    for i in range(lo, hi):
        tok = tokens[i]
        if isinstance(tok, _Item):
            continue
        if out and _space_before(tokens, i, open_stack):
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
    key is (lo, hi, depth, reserve): the stack is determined
    by lo, so overlapping candidate explosions of nested
    groups -- trying the widest eight groups at every level of
    ``f(f(f(...)))`` used to branch exponentially -- collapse
    to one computation per distinct range/depth.  Asking for
    the stack before every element/segment by rescanning from
    token 0 made a 5000-element list quadratic; here it is a
    lookup.
    """

    __slots__ = ("tokens", "nodes", "depths", "cache",
                 "stack_cache", "pairs", "pair_opens", "commas",
                 "render_cache", "item_depth", "cuts_cache",
                 "slash_cache")

    def __init__(self, tokens, item_depth=0):
        self.tokens = tokens
        # Block depth of the logical line being wrapped: a
        # continuation chunk sits at max(depth, item_depth + 1),
        # which is exactly the depth the author-segment path
        # assigns that continuation segment on the next format.
        self.item_depth = item_depth
        self.nodes = []
        self.depths = []
        node = None
        depth = 0
        open_at = []
        pairs = []
        commas = []
        for index, tok in enumerate(tokens):
            self.nodes.append(node)
            self.depths.append(depth)
            if isinstance(tok, _Item) or tok.kind != "OP":
                continue
            if tok.raw in _OPENERS:
                node = (tok.raw, node)
                depth += 1
                open_at.append(index)
            elif tok.raw in _CLOSERS and node is not None:
                node = node[1]
                depth -= 1
                if open_at:
                    pairs.append((open_at.pop(), index))
            elif tok.raw == ",":
                commas.append(index)
        self.nodes.append(node)
        self.depths.append(depth)
        pairs.sort()
        self.pairs = pairs
        self.pair_opens = [open_i for open_i, _close in pairs]
        self.commas = commas
        self.cache = {}
        self.stack_cache = {}
        self.render_cache = {}
        self.cuts_cache = {}
        self.slash_cache = {}

    def render(self, lo, hi):
        """_render_tokens for tokens[lo:hi], memoized: the
        flat/head/chunk renders of overlapping candidate
        ranges repeat the same ranges many times."""
        key = (lo, hi)
        cached = self.render_cache.get(key)
        if cached is None:
            cached = _render_tokens(
                self.tokens, self.stack_at(lo), lo, hi)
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


def _needs_slash(tokens, ctx, index):
    """True when a chunk/segment starting at tokens[index]
    needs an explicit ``\\`` on the previous line: brackets do
    not already continue it, or it starts with an operator
    (the canonical wrap puts the slash there and the segment
    path must restore exactly that).  A value chunk after a
    dict/slice colon inside brackets continues implicitly, as
    do adjacent string literals inside brackets."""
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
    """[(open_i, close_i)] for bracket pairs inside
    tokens[lo:hi], from the context's precomputed pairs; a
    closer matching a bracket opened before lo is not a
    group of this range."""
    start = bisect.bisect_left(ctx.pair_opens, lo)
    stop = bisect.bisect_left(ctx.pair_opens, hi)
    return [pair for pair in ctx.pairs[start:stop]
            if pair[1] < hi]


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


def _fits(indent_len, flat, reserve=0):
    """True when flat (which may hold a multi-line string) fits
    the limit on every physical line; ``reserve`` counts chars
    the caller appends to the last line (comma, comment)."""
    lines = flat.split("\n")
    if indent_len + len(lines[0]) > LINE_LIMIT:
        return False
    if any(len(line) > LINE_LIMIT for line in lines[1:-1]):
        return False
    last = len(lines[-1]) + reserve
    if len(lines) == 1:
        last += indent_len
    return last <= LINE_LIMIT


def _max_line(lines):
    return max((len(part) for line in lines
                for part in line.split("\n")), default=0)


def _max_line_reserve(lines, reserve):
    """Longest physical line, counting ``reserve`` chars the
    caller appends to the last line (comma, slash, trailing
    comment): candidate selection must see them, or a candidate
    whose last line is exactly at the limit wins over one that
    actually fits once the comma lands -- and the segment path,
    where the comma is a token in the range, then chooses
    differently on the next format."""
    if not lines:
        return reserve
    last = len(lines[-1].split("\n")[-1]) + reserve
    return max(_max_line(lines[:-1]), last)


def _break_cuts(tokens, lo, hi, stack):
    """Cut indices for a long line with no bracket explosion:
    the next chunk starts at the cut.  Breaks before binary and
    word operators, ternary/comprehension keywords and attribute
    dots, and after top-level commas, semicolons, assignments,
    suite/lambda/dict/slice/annotation colons and operand
    keywords (``import``/``return``/``not``/...) -- whitespace
    only, every cut is a place a continuation may join (an
    explicit ``\\`` where brackets do not already continue)."""
    cuts = []
    base = len(stack)
    bracket = base
    open_stack = list(stack)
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
    for i in range(lo, hi):
        tok = tokens[i]
        if isinstance(tok, _Item):
            continue
        prev = tokens[i - 1] if i > lo else None
        prev_code = prev is not None \
            and not isinstance(prev, _Item)
        if tok.kind == "OP":
            if tok.raw in _OPENERS:
                bracket += 1
                open_stack.append(tok.raw)
                if lo < i + 1 < hi:
                    # Break after an opener (the contents
                    # continue implicitly): a chunk holding
                    # ``.attr(<48>`` whose closer sits in a
                    # later chunk has no bracket pair of its
                    # own to explode, so without this cut it
                    # stayed over the limit.  Greedy merging
                    # crosses the cut whenever the merged chunk
                    # fits, so it only bites when needed.
                    cuts.append(i + 1)
                continue
            if tok.raw in _CLOSERS:
                bracket -= 1
                if open_stack:
                    open_stack.pop()
                continue
            if i == lo:
                continue
            if tok.raw in ("=", ":=") and i + 1 < hi:
                # Keyword-argument/default ``=`` and walrus
                # ``:=`` break on either side: after it the
                # value continues (implicitly inside brackets,
                # with ``\\`` outside), before it the ``=``/
                # ``:=`` starts the continuation chunk.  Without
                # these cuts a 48-char name = 48-char value
                # element stayed at 102 with no natural break.
                cuts.append(i)
                cuts.append(i + 1)
            elif tok.raw in _BINARY and tok.raw not in _AUGASSIGN \
                    and tok.raw not in ("->", ":=", "=") \
                    and not _is_unary(tokens, i):
                cuts.append(i)
            elif tok.raw == "." and prev_code \
                    and prev.kind != "NUMBER" \
                    and (prev.kind in ("NAME", "STRING")
                         or prev.raw in (")", "]", "}")):
                cuts.append(i)
            elif tok.raw == "," and i + 1 < hi:
                # After any comma: top-level tuple/import, or
                # inside brackets where the continuation is
                # implicit.  An author segment holding grouped
                # elements (``aaaa, bbbb, cccc))``) has no
                # bracket pair of its own to explode, so without
                # this cut it stayed over the limit; the group
                # explosion candidate still wins whenever it
                # fits, this only competes when it does not.
                cuts.append(i + 1)
            elif bracket == base and not stack \
                    and tok.raw == ";" and i + 1 < hi:
                cuts.append(i + 1)
            elif bracket == base and not stack \
                    and (tok.raw == "=" or tok.raw in _AUGASSIGN
                         or tok.raw == "->") and i + 1 < hi:
                cuts.append(i + 1)
            elif tok.raw == ":" and i + 1 < hi and (
                    (open_stack and open_stack[-1] in "[{(")
                    or (bracket == base and not stack and (
                        i == suite_colon
                        or lambda_at is not None
                        or (prev_code and prev.kind == "NAME")))):
                # Dict/slice/annotation/lambda colon inside
                # brackets (the value continues implicitly),
                # suite/lambda/annotation colon at top level
                # (explicit continuation).  A top-level colon
                # after a name that is none of those does not
                # occur in a validated file.
                cuts.append(i + 1)
                lambda_at = None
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
            cuts.append(i + 1)
            if tok.raw == "import" and i > lo:
                cuts.append(i)
            if tok.raw == "not" and i > lo and prev_code \
                    and (prev.kind in ("NAME", "STRING",
                                       "NUMBER")
                         or prev.raw in (")", "]", "}")) \
                    and prev.raw not in _UNARY_PREV_NAMES:
                cuts.append(i)
        elif tok.kind == "NAME" and tok.raw in ("as", "from") \
                and i > lo and prev_code \
                and bracket == base and not stack \
                and not isinstance(tokens[lo], _Item) \
                and tokens[lo].raw in (
                    "import", "from", "with", "except", "raise",
                    "yield"):
            cuts.append(i)
        elif tok.kind == "STRING" and i > lo and prev_code \
                and prev.kind == "STRING":
            # Implicit concatenation: break between literals.
            cuts.append(i)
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
                    cuts.append(i)
            elif tok.raw == "not" and prev_code \
                    and (prev.kind in ("NAME", "STRING",
                                       "NUMBER")
                         or prev.raw in (")", "]", "}")) \
                    and prev.raw not in _UNARY_PREV_NAMES:
                # ``a not in b``: break before the ``not``.
                cuts.append(i)
    # A cut never lands on or right after an inner-comment
    # item: the comment trails its segment's last line, and a
    # chunk starting at (or just past) it would move it across
    # code or render an empty chunk.
    return sorted(set(
        c for c in cuts if lo < c < hi
        and not isinstance(tokens[c], _Item)
        and not isinstance(tokens[c - 1], _Item)))


def _wrap(ctx, depth, lo, hi, reserve=0):
    """Memoized _wrap_compute; see _WrapContext for why the
    memo is what keeps nested-group candidates polynomial.
    Returns a fresh list: callers append commas to the last
    line of a sub-result."""
    key = (lo, hi, depth, reserve)
    cached = ctx.cache.get(key)
    if cached is None:
        cached = tuple(_wrap_compute(ctx, depth, lo, hi, reserve))
        ctx.cache[key] = cached
    return list(cached)


def _wrap_compute(ctx, depth, lo, hi, reserve):
    """Render tokens[lo:hi] as physical lines (no trailing
    comment; the caller appends it to the last line, counted in
    ``reserve``).  The bracket stack open before tokens[lo] is
    ctx.stack_at(lo).  The result depends on the tokens alone,
    never on the author's line breaks, so it is a fixed point."""
    tokens = ctx.tokens
    stack = ctx.stack_at(lo)
    indent = INDENT * depth
    flat = ctx.render(lo, hi)
    if _fits(len(indent), flat, reserve):
        return [indent + flat]
    # Break at the commas of a bracket group (a single long
    # element explodes too).  Try the widest groups first; keep
    # the candidate whose longest line is shortest, so a small
    # early group never hides the group that actually fits.
    groups = heapq.nlargest(
        8, _bracket_groups(ctx, lo, hi),
        key=lambda g: (g[1] - g[0], -g[0]))
    best = None
    best_max = None
    for open_i, close_i in groups:
        parts = _split_top_commas(ctx, open_i, close_i)
        if not parts:
            continue
        head = ctx.render(lo, open_i + 1)
        if not _fits(len(indent), head):
            continue
        lines = [indent + head]
        for index, (a, b) in enumerate(parts):
            had_comma = b < close_i
            comma = 1 if (index + 1 < len(parts)
                          or had_comma) else 0
            sub = _wrap(ctx, depth + 1, a, b, reserve=comma)
            if comma:
                sub[-1] += ","
            lines.extend(sub)
        tail = _wrap(ctx, depth, close_i, hi, reserve=reserve)
        lines.extend(tail)
        lines_max = _max_line_reserve(lines, reserve)
        if lines_max <= LINE_LIMIT:
            return lines
        if best is None or lines_max < best_max:
            best, best_max = lines, lines_max
    # No bracket group fits: break before operators / after
    # top-level commas and semicolons, greedy chunks under the
    # limit, the continuation backslash (where one is added)
    # counted in the limit.
    # Cuts depend on the range alone (the stack is determined
    # by lo), so memoize them: the same range is wrapped at
    # several depths/reserves in nested candidates, and
    # rescanning it for cuts each time was the deep-nesting
    # cost.
    cuts = ctx.cuts_cache.get((lo, hi))
    if cuts is None:
        cuts = _break_cuts(tokens, lo, hi, stack)
        ctx.cuts_cache[(lo, hi)] = cuts
    if cuts:
        # Continuation chunks sit at max(depth, item_depth + 1):
        # one level in from the statement, or at the element/
        # segment depth when that is already deeper.  That is
        # exactly the depth the author-segment path assigns the
        # continuation segment on the next format (its level
        # after the previous segment, floored at item_depth+1).
        # The old rule (depth+1 for a closer tail of the only
        # open group, depth inside brackets) disagreed whenever
        # the range itself sat deeper than the statement -- an
        # author segment inside ``[`` whose tail closed the
        # last bracket continued at depth+1 here but at
        # item_depth+1 there, so the file was refused as not
        # idempotent.
        cont_depth = max(depth, ctx.item_depth + 1)
        chunks = []
        chunk_depths = []
        start = lo
        for cut in cuts + [hi]:
            if chunks:
                merged = ctx.render(chunks[-1][0], cut)
                pad = INDENT * chunk_depths[-1]
                extra = reserve if cut == hi else (
                    2 if _needs_slash(tokens, ctx, cut) else 0)
                if _fits(len(pad), merged, extra):
                    chunks[-1] = (chunks[-1][0], cut)
                    start = cut
                    continue
            if start < cut:
                # A chunk after an opener-ending chunk sits
                # one level in from that chunk -- the level
                # the segment path leaves after an opener
                # line -- unless it starts with the closer.
                first_code = next(
                    (tokens[j] for j in range(start, cut)
                     if not isinstance(tokens[j], _Item)), None)
                prev_code = next(
                    (tokens[j] for j in range(start - 1, lo - 1, -1)
                     if not isinstance(tokens[j], _Item)), None) \
                    if chunks else None
                if not chunks:
                    chunk_depth = depth
                elif first_code is not None \
                        and first_code.raw in _CLOSERS:
                    chunk_depth = cont_depth
                elif prev_code is not None \
                        and prev_code.raw in _OPENERS:
                    chunk_depth = chunk_depths[-1] + 1
                else:
                    chunk_depth = cont_depth
                chunks.append((start, cut))
                chunk_depths.append(chunk_depth)
            start = cut
        if len(chunks) > 1:
            lines = []
            for index, (a, b) in enumerate(chunks):
                # Wrap each chunk recursively, never flat: a
                # chunk that still exceeds the limit may hold
                # a bracket group that explodes to fit, and
                # leaving it flat here only meant the segment
                # path exploded it on the next format instead
                # (a different result, refused as not
                # idempotent).  The slash/reserve the caller
                # appends to the chunk's last line is the
                # sub-wrap's reserve, matching the segment
                # path's reserve for that segment.
                chunk_depth = chunk_depths[index]
                slash = index + 1 < len(chunks) and _needs_slash(
                    tokens, ctx, b)
                if slash:
                    chunk_reserve = 2
                elif index + 1 == len(chunks):
                    chunk_reserve = reserve
                else:
                    chunk_reserve = 0
                sub = _wrap(ctx, chunk_depth, a, b,
                            reserve=chunk_reserve)
                if slash:
                    sub[-1] += " \\"
                lines.extend(sub)
            lines_max = _max_line_reserve(lines, reserve)
            if best is None or lines_max < best_max:
                best, best_max = lines, lines_max
    if best is not None and best_max < _max_line_reserve(
            [indent + flat], reserve):
        return best
    return [indent + flat]


def _is_continuation_start(tokens, i):
    """True when tokens[i] starts an operator-continuation chunk
    (binary/word operator or attribute dot after an operand)."""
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
            tok.raw in _BINARY and tok.raw not in _AUGASSIGN
            and tok.raw not in ("->", ":=", "=")
            and not _is_unary(tokens, i))
    return tok.kind == "NAME" and tok.raw in _WORD_BREAKS | {"not"}


def _render_item(item):
    """Physical lines for one logical-line item."""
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
            not spanned or _fits(
                len(INDENT * item.depth), _render_tokens(tokens),
                len(trailing))):
        # One line (joining a bracket group that fits), or a
        # canonical wrap of a single physical line.  A spanned
        # over-limit line keeps the author's segments below,
        # reindented by bracket depth: the wrap of each segment
        # and the segment indents agree, so the result is a
        # fixed point without destroying author grouping.
        lines = _wrap(ctx, item.depth, 0, len(tokens),
                      reserve=len(trailing))
    else:
        # A comment inside the brackets or a multi-line string:
        # keep the author's physical segments (a comment must
        # never move across code), reindented by bracket depth
        # so nested groups and operator continuations land at
        # the same indent the canonical wrap would give them.
        segments = []
        start = 0
        for i in range(1, len(tokens)):
            if line_of(tokens[i]) != line_of(tokens[start]):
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
        # inner group alone is one level, not two), a segment
        # starting with a closer sits one level below it, and
        # grouped/mid-element segments keep the level the
        # author grouped at.  This is the same level the
        # canonical wrap assigns, so its output is a fixed
        # point under this segment path.
        level = item.depth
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
                    and not lines[-1].endswith("\\"):
                # Explicit continuation (or the backslash the
                # canonical wrap puts before an operator chunk
                # inside brackets): put it back or the next
                # segment would read as a new statement / a
                # different grouping on the next format.
                lines[-1] += " \\"
            reserve = 0
            if index + 1 < len(segments) \
                    and needs_slash[index + 1]:
                reserve += 2
            if comments:
                reserve += 2 + len(comments[-1][1].comment)
            if index == len(segments) - 1:
                reserve += len(trailing)
            if item.no_wrap or any(
                    "\n" in tokens[i].raw for i in code):
                # A spanned ui structural line (a state value
                # across lines, a comment inside it) keeps the
                # author's segments unwrapped, like the
                # single-line case above.
                seg = [INDENT * seg_depth + _render_tokens(
                    tokens, stack, a, b)]
            else:
                seg = _wrap(ctx, seg_depth, a, b,
                            reserve=reserve)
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
            # in.  A flat/no-wrap/multi-line segment's last
            # line is at seg_depth by construction (a
            # multi-line string's last physical line is
            # content, not indent).
            if item.no_wrap or any(
                    "\n" in tokens[i].raw for i in code):
                last_depth = seg_depth
            else:
                last = seg[-1]
                last_depth = (len(last)
                              - len(last.lstrip(" "))) // 4
            if tokens[code[-1]].raw in _OPENERS:
                level = last_depth + 1
            elif ctx.depths[b]:
                level = max(last_depth, item.depth + 1)
            else:
                level = last_depth
            for _at, comment in comments:
                # A comment that trailed code on its physical
                # line stays trailing that segment; it never
                # moves across the tokens after it.
                lines[-1] += "  " + comment.comment
    if trailing:
        lines[-1] += trailing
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
        and item.first_raw() in _TOP_BLOCK_STARTERS | {"@"})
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
                    item.first_raw() in _TOP_BLOCK_STARTERS:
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
        out_lines.extend([""] * blanks)
        out_lines.extend(_render_item(item))
        # Track enclosing block starters for the after-block rule.
        while block_stack and block_stack[-1][0] >= item.depth \
                and not item.is_comment:
            block_stack.pop()
        if not item.is_comment and item.tokens and \
                item.tokens[-1].raw == ":":
            block_stack.append((item.depth, item.first_raw()))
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
