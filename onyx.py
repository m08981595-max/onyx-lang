#!/usr/bin/env python3
"""ONYX v0.1 — bootstrap compiler.

The language is ONYX (symbol: a silver falcon with a ribbon and an orange
lightning bolt); source files use the `.onx` extension and the command is
`onx` (legacy `.onyx` files are still accepted as input).

Its own frontend (frontend.py) lexes/parses ONYX into an IR;
the type checker then transpiles a documented, Python-like subset to
safe Rust (no `unsafe`),
then invokes rustc. Contracts (`requires` / `ensures`) are verified at
compile time where the prover's declared scope allows (verifier.py):
proven contracts lose their runtime check, unproven contracts keep it
and are reported, and a contract proven broken fails the build with a
verified counterexample. Embedded `test "name":` blocks run mandatorily before every
build and are excluded from the final binary.

This is a proof-of-concept bootstrap, not a claim of being the fastest
or most stable language. See SPEC.md for scope, trade-offs and limits.
"""
import sys


def _argv_is_check(argv):
    """True when the command word is `check` (--format may lead).

    Decided before importing the compiler modules: `onx check`
    writes no file at all, bytecode cache included, from every
    entry point (`./onx check`, `python3 onyx.py check`, and
    `python3 -m onyx check` alike), so the no-bytecode flag
    must be set before frontend/verifier/diagnostics load.
    Importing onyx as a library never sets it.
    """
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--format":
            i += 2
            continue
        if token.startswith("--format="):
            i += 1
            continue
        return token == "check"
    return False


if __name__ == "__main__" and _argv_is_check(sys.argv[1:]):
    sys.dont_write_bytecode = True
    # `python3 -m onyx check` is the one entry whose loader
    # writes onyx's own bytecode cache before this code runs
    # (the flag above already covers every module imported
    # from here).  Remove exactly that file -- identified by
    # an mtime inside this process's start window, so a warm
    # cache from an earlier command (including one stamped
    # in the future by clock skew) is never touched -- and
    # repeat at exit in case anything imported onyx again.
    # The cache path comes from importlib, so a
    # PYTHONPYCACHEPREFIX / -X pycache_prefix location is
    # cleaned too, not just __pycache__ beside the source.
    # Declared residue: a *stale* cache from an earlier
    # command is overwritten by CPython's loader before any
    # ONYX code can run, so check removes the loader-written
    # file but cannot restore the stale bytes it replaced;
    # that one prior file is not preserved (see PLAN.md /
    # MILESTONE5-DESIGN.md section 4).  A valid warm cache
    # is not rewritten by the loader and stays untouched.
    import atexit as _atexit
    import importlib.util as _importlib_util
    import os as _os
    import time as _time

    def _process_start_epoch():
        try:
            if sys.platform.startswith("linux"):
                with open("/proc/self/stat", "rb") as _f:
                    _rest = _f.read().rsplit(b")", 1)[1].split()
                _start_ticks = int(_rest[19])  # field 22
                # Boot epoch from CLOCK_BOOTTIME (the clock
                # starttime counts), not /proc/stat btime,
                # whose whole-second floor would make a warm
                # cache look newly written.
                _boot = _time.time() - _time.clock_gettime(
                    _time.CLOCK_BOOTTIME)
                return _boot + _start_ticks / _os.sysconf(
                    "SC_CLK_TCK")
            if sys.platform == "win32":
                import ctypes

                class _FileTime(ctypes.Structure):
                    _fields_ = [("low", ctypes.c_uint32),
                                ("high", ctypes.c_uint32)]

                _creation = _FileTime()
                _exit = _FileTime()
                _kernel = _FileTime()
                _user = _FileTime()
                _k32 = ctypes.windll.kernel32
                if _k32.GetProcessTimes(
                        _k32.GetCurrentProcess(),
                        ctypes.byref(_creation),
                        ctypes.byref(_exit),
                        ctypes.byref(_kernel),
                        ctypes.byref(_user)):
                    _ft = (_creation.high << 32) | _creation.low
                    return _ft / 10_000_000 - 11644473600
        except Exception:
            pass
        return _time.time() - 1.0

    _check_start = _process_start_epoch()
    # Upper bound captured now: a cache the loader just wrote
    # cannot be stamped after this moment (2s of slack for
    # coarse filesystem timestamps), while a prior cache
    # stamped in the future by clock skew can -- and must
    # survive, at exit as well as now, so the bound does not
    # move with the clock while check runs.
    _cache_deadline = _time.time() + 2.0
    try:
        _own_cache = _importlib_util.cache_from_source(
            _os.path.abspath(__file__))
    except Exception:
        _own_cache = _os.path.join(
            _os.path.dirname(_os.path.abspath(__file__)),
            "__pycache__",
            f"onyx.{sys.implementation.cache_tag}.pyc")

    def _remove_own_cache():
        try:
            mtime = _os.stat(_own_cache).st_mtime
            if not (_check_start - 0.02 <= mtime
                    <= _cache_deadline):
                return
            _os.unlink(_own_cache)
        except OSError:
            return
        # Remove directories the loader created for the cache
        # while they are empty: __pycache__ beside the source,
        # or the whole mirrored tree up to and including a
        # PYTHONPYCACHEPREFIX root.  rmdir only succeeds on an
        # empty directory, so anything pre-existing with
        # content stops the climb untouched.
        prefix = getattr(sys, "pycache_prefix", None)
        current = _os.path.dirname(_os.path.abspath(_own_cache))
        while True:
            try:
                _os.rmdir(current)
            except OSError:
                break
            if not prefix:
                break
            if _os.path.abspath(current) == _os.path.abspath(
                    prefix):
                break
            parent = _os.path.dirname(current)
            if parent == current:
                break
            current = parent

    _remove_own_cache()
    _atexit.register(_remove_own_cache)

import diagnostics
import formatter
import packages as _packages
import frontend as ir
import verifier
import functools
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import threading
import time

VERSION = "0.1.0"
# Declared source-size cap (SECURITY-AUDIT.md F4): one .onx
# source/module file may be at most 16 MiB.  Reading an
# unbounded file into memory let a multi-gigabyte "source"
# exhaust the compiler before any diagnostic; past the cap the
# read refuses explicitly (read_source names the limit and the
# fix).  Package files keep their stricter 4 MiB cap in
# packages.py.  Declared in --help, README.md and SPEC.md.
SOURCE_FILE_LIMIT_BYTES = 16 * 1024 * 1024
BUILTINS = {"print", "len", "abs", "min", "max", "int", "float", "str",
            "bool", "range",
            # Milestone 3: error values, files, input, program args.
            "ok", "err", "input", "args", "read_file", "write_file",
            "append_file", "file_exists", "parse_int", "parse_float",
            "exit",
            # Checked arithmetic (Claude fix 5): overflow/div-zero
            # as a handled result value, never a wrap.
            "checked_add", "checked_sub", "checked_mul",
            "checked_div",
            # Contract-only result predicates (requires/ensures):
            # is_ok(r) / is_err(r) / ok_or(r, fallback).  Outside a
            # contract they are rejected -- match the result instead.
            "is_ok", "is_err", "ok_or"}
RESERVED_NAMES = BUILTINS | {"result", "requires", "ensures", "test",
    # Rust keywords / generated-code names: rejected explicitly instead of
    # letting rustc reject generated code.  Only names reserved for a
    # reason that applies to ordinary (Rust) code live here.
    "match", "case", "type", "ref", "move", "box", "loop", "fn", "let", "mut",
    "crate", "where", "impl", "trait", "struct", "enum", "const", "static",
    "dyn", "pub", "self", "super", "macro", "override", "priv", "typeof",
    "unsized", "virtual", "async", "await", "abstract", "become", "do",
    "final", "gen", "try", "unsafe", "use", "mod", "in", "for", "while",
    "if", "else", "return", "break", "continue", "as", "extern", "true",
    "false", "class", "yield", "catch", "finally", "import",
    "_", "Self",
    "Some", "Ok", "Err", "None", "Option", "Result", "Vec", "String_"}
# JavaScript-only reserved names (Claude fix 1, PLAN.md): JS keywords,
# strict-mode/future words, built-in globals the generated script uses,
# the script's own top-level bindings (state/render), and the browser
# window accessors that are LegacyUnforgeable or would silently read /
# assign the wrong thing as a generated global (top/location/parent/
# history/length/...).  These are reserved in UI context only -- a
# state/action name, a ui-reachable function or its parameters, and
# locals in ui actions/functions.  Ordinary code compiles to Rust,
# where every one of these is a plain identifier, so `def top(...)`
# and `location = 1` are accepted there.
JS_RESERVED_NAMES = {
    "render", "new", "delete", "function", "var",
    "extends", "instanceof", "void", "this", "default", "switch",
    "throw", "debugger", "export",
    "state", "console", "document", "window", "globalThis",
    "eval", "arguments", "implements", "interface", "package", "private",
    "protected", "public", "__proto__", "constructor", "prototype",
    "Math", "String", "Number", "BigInt", "Error", "Object", "parseInt",
    "parseFloat", "NaN", "Infinity", "undefined", "Array", "Boolean",
    "Symbol", "Promise", "JSON", "Reflect", "Proxy", "alert",
    "location", "top", "parent", "frames", "opener", "closed",
    "history", "navigator", "screen", "innerWidth", "innerHeight",
    "length"}
# Extra window properties that only break as a generated *global
# function* declaration (assigning window.name/status coerces to a
# string, the bars are LegacyUnforgeable, ...).  As a state property
# (state.name) or a ui local they are harmless and stay allowed,
# exactly as before this split.
JS_GLOBAL_FUNCTION_NAMES = {
    "name", "status", "customElements", "locationbar", "menubar",
    "personalbar", "scrollbars", "statusbar", "toolbar",
    "frameElement"}


def _is_reserved(name):
    import unicodedata
    norm = unicodedata.normalize("NFKC", name)
    low = norm.lower()
    return (name in RESERVED_NAMES or norm in RESERVED_NAMES
            or low.startswith("_onyx")
            or low.startswith("__onyx") or low.startswith("__action"))


def _is_reserved_ui(name):
    """Reserved in UI context: everything _is_reserved covers, plus
    the JavaScript-only names above (NFKC-normalized, like the
    ordinary check, so a fullwidth ｔｏｐ cannot slip into the
    generated script as top)."""
    import unicodedata
    if _is_reserved(name):
        return True
    norm = unicodedata.normalize("NFKC", name)
    return name in JS_RESERVED_NAMES or norm in JS_RESERVED_NAMES
RUST_TYPES = {
    "int": "i64", "float": "f64", "bool": "bool", "str": "String",
    "str_ref": "&str", "list_int": "Vec<i64>", "list_float": "Vec<f64>",
    "list_str": "Vec<String>", "list_bool": "Vec<bool>", "void": "()",
    # Internal only (split escape analysis, SPLIT-ESCAPE-DESIGN.md):
    # a split result proven never to escape its source text lowers
    # to borrowed parts.  Never an ONYX type, never in a message
    # (disp_type spells it list[str]).
    "list_str_ref": "Vec<&str>",
}
SCALARS = {"int", "float", "bool", "str", "str_ref"}

# --------------------------------------------------------------------------
# Milestone 3 type encoding.  A type is a string:
#   int | float | bool | str | str_ref | void
#   list_<T>            (legacy spelling; T may itself be composite)
#   dict<K,V>           insertion-ordered pairs, K in {int, str, bool}
#   result<T>           ok(T) or err(str); must be handled (decision 5)
#   struct:<Name>       value type; copy() is explicit, mut is explicit
#   enum:<Name>         unit variants; exhaustive match required
# <Name> is the internal (possibly module-mangled) name.  When
# the name as written in the source differs from the internal
# name -- an imported type, written module.Name but mangled
# module__Name -- the encoding carries both, display first:
# struct:<display>\x1f<internal>.  A name the programmer wrote
# containing "__" (struct x__y) is not import mangling and is
# copied into messages exactly as written; guessing the split
# from "__" alone turned x__y into x.y.  \x1f cannot appear in
# an identifier or a module name, so the two halves never blur.
# --------------------------------------------------------------------------
def _is_list(t):
    return isinstance(t, str) and t.startswith("list_")


def _list_elem(t):
    return t[5:]


def _is_dict(t):
    return isinstance(t, str) and t.startswith("dict<") and t.endswith(">")


def _dict_kv(t):
    inner = t[5:-1]
    depth = 0
    for i, ch in enumerate(inner):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "," and depth == 0:
            return inner[:i], inner[i + 1:]
    return inner, "unknown"


def _is_result(t):
    return isinstance(t, str) and t.startswith("result<") and t.endswith(">")


def _result_inner(t):
    return t[7:-1]


def _is_struct(t):
    return isinstance(t, str) and t.startswith("struct:")


def _is_enum(t):
    return isinstance(t, str) and t.startswith("enum:")


def _type_name(t):
    """Internal (lookup/Rust) name of a struct/enum type."""
    return t.split(":", 1)[1].rsplit("\x1f", 1)[-1]


def _type_display(t):
    """Name as written in the source, for messages: the display
    half of the encoding when present, else the name itself --
    never a "__" guessed into a dot."""
    return t.split(":", 1)[1].split("\x1f", 1)[0]


def _is_container(t):
    """Types with value-copy semantics: aliasing assignment is refused."""
    return _is_list(t) or _is_dict(t) or _is_struct(t) or _is_result(t)


def _result_in_container(t):
    """True if a result sits inside a list/dict anywhere in type t.

    Decision 5 in this stage: a result must be handled where it is
    produced (match / return / pass to a handler).  Storing it in a
    list, dict or struct field would drop that obligation silently
    when the container is later read -- or never read -- so such
    types are rejected explicitly instead of tracked.  A result
    directly (variable, parameter, return, result[result[T]]) is
    fine; result[list[result[T]]] is not, because the inner results
    would sit in a list.
    """
    if _is_list(t):
        elem = _list_elem(t)
        return _is_result(elem) or _result_in_container(elem)
    if _is_dict(t):
        _k, v = _dict_kv(t)
        return _is_result(v) or _result_in_container(v)
    if _is_result(t):
        return _result_in_container(_result_inner(t))
    return False


def _needs_clone(t):
    # Borrowed split parts are references: reading the variable
    # must not clone the Vec (that would hide exactly the copy
    # this lowering removes, and a clone of Vec<&str> would still
    # borrow the source).  Escaping contexts materialize through
    # coerce, listed in the report; the escape analysis cancels
    # the lowering for every such context anyway.
    if t == "list_str_ref":
        return False
    return t == "str" or _is_container(t)


def disp_type(t):
    """Human spelling of an encoded type, for error messages."""
    if t in ("str_ref", "list_str_ref"):
        # Internal borrowed spellings never leak into a message.
        return "str" if t == "str_ref" else "list[str]"
    if _is_list(t):
        return f"list[{disp_type(_list_elem(t))}]"
    if _is_dict(t):
        k, v = _dict_kv(t)
        return f"dict[{disp_type(k)}, {disp_type(v)}]"
    if _is_result(t):
        return f"result[{disp_type(_result_inner(t))}]"
    if _is_struct(t) or _is_enum(t):
        return _type_display(t)
    return t


def rust_type(t):
    if t in RUST_TYPES:
        return RUST_TYPES[t]
    if _is_list(t):
        return f"Vec<{rust_type(_list_elem(t))}>"
    if _is_dict(t):
        k, v = _dict_kv(t)
        return f"Vec<({rust_type(k)}, {rust_type(v)})>"
    if _is_result(t):
        return f"Result<{rust_type(_result_inner(t))}, String>"
    if _is_struct(t) or _is_enum(t):
        return _type_name(t)
    raise AssertionError(f"internal: no Rust type for {t!r}")


def _path_slot(path):
    """A path embedded in a diagnostic message, as one literal.

    Unquoted, a path containing " / " plus Arabic (a directory
    named ``out `` beside `` عربي ...``) posed as the bilingual
    separator: message.en was truncated inside the path and
    message.ar started mid-path.  Quoting/escaping the slot
    (quote_literal, so a quote or backslash in the name cannot
    end it early) makes the whole path one literal in both
    halves; the caller marks the same path in ``scrub_paths``
    so the envelope still replaces it with its deterministic
    display form instead of leaking the absolute spelling.
    """
    return diagnostics.quote_literal(str(path))


class OnyxError(Exception):
    def __init__(self, message, line=None, col=None, fix_en=None,
                 fix_ar=None, code=None, hint=None, file=None,
                 data=None, diagnostic=None, scrub_paths=None):
        self.line = line
        self.col = col
        self.fix_en = fix_en
        self.fix_ar = fix_ar
        # Milestone 5.0: every rejection is one structured
        # Diagnostic with a stable registry code, an Arabic and an
        # English message, and a manual or proven machine fix.
        # The human text below is unchanged from before 5.0.
        if diagnostic is not None:
            self.diagnostic = diagnostic
            if file is not None and self.diagnostic.file is None:
                self.diagnostic.file = file
        else:
            self.diagnostic = diagnostics.make_diagnostic(
                message, line=line, col=col, fix_en=fix_en,
                fix_ar=fix_ar, code=code, hint=hint, file=file,
                data=data, scrub_paths=scrub_paths)
        self.code = self.diagnostic.code
        text = f"line {line}: " if line else ""
        text += message
        if col:
            text += f" (column {col})"
        if fix_en:
            text += f"; fix: {fix_en} / إصلاح: {fix_ar}"
        super().__init__(text)


# Milestone 5.0 diagnostic sink: active only for --format json.
# Human output is printed exactly as before (to stderr in JSON
# mode); the sink additionally collects the structured form.
_diag_sink = None


def _record_diagnostic(diag):
    if _diag_sink is not None:
        _diag_sink["diagnostics"].append(diag)


def _report_error(text, message=None, code=None, hint=None, file=None,
                  data=None, scrub_paths=None):
    """Print an error exactly as before; record its Diagnostic."""
    print(text, file=sys.stderr)
    if _diag_sink is not None:
        msg = message if message is not None else text
        if msg.startswith("error: "):
            msg = msg[len("error: "):]
        _record_diagnostic(diagnostics.make_diagnostic(
            msg, code=code, hint=hint, file=file, data=data,
            scrub_paths=scrub_paths))


def _record_contracts(compiler):
    """Contracts summary + unproven warnings for the envelope."""
    if _diag_sink is None:
        return
    verifier_obj = getattr(compiler, "contract_verifier", None)
    if verifier_obj is None:
        return
    _record_contracts_from(verifier_obj, broken=0)


def _is_stdlib_path(path):
    """True for a file inside the tool's own stdlib directory."""
    if not path:
        return False
    stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")
    try:
        return os.path.commonpath(
            [os.path.realpath(path), os.path.realpath(stdlib)]) \
            == os.path.realpath(stdlib)
    except ValueError:
        return False


def _record_contracts_from(verifier_obj, broken=0):
    if _diag_sink is None or verifier_obj is None:
        return
    counts = {"proven": 0, "unproven": 0, "broken": 0}
    for name in verifier_obj.functions:
        for index, (kind, stmt, _cond, text) in enumerate(
                verifier_obj.contracts_of(name)):
            # Library contracts are not the user's: counting them
            # and warning about each unproven one leaked the
            # stdlib (paths, internal names) into every envelope
            # that imported it.  A stdlib file built directly as
            # the entry file has no _onyx_file_path on its own
            # statements, so its contracts still count.
            if _is_stdlib_path(getattr(stmt, "_onyx_file_path", None)):
                continue
            status, reason = verifier_obj.statuses.get(
                (name, index), ("unproven", "not analyzed"))
            if status in counts:
                counts[status] += 1
            if status == "unproven" and not _diag_sink.get(
                    "unproven_recorded"):
                # Imported definitions carry an internal
                # module__name; show the stamped module.name.
                display = getattr(
                    verifier_obj.functions[name].node,
                    "_onyx_display_name", name)
                en = (f"contract is unproven ({reason}) — "
                      f"runtime check kept: {display} {kind} "
                      f"{text}")
                _record_diagnostic(diagnostics.make_diagnostic(
                    en,
                    line=stmt.lineno,
                    col=getattr(stmt, "col_offset", 0) + 1,
                    code="ONX-W8002",
                    file=getattr(stmt, "_onyx_file_path", None),
                    data={"function": display, "contract": text,
                          "reason": reason},
                    # Explicit halves: the contract text may
                    # contain a division between Arabic names,
                    # which is not a bilingual separator.
                    message_en=en,
                    message_ar=diagnostics.REGISTRY["ONX-W8002"]
                    ["message"]["ar"]))
    # The broken contract that raised is already in statuses, so
    # seeding counts with it double-counted it (broken: 2 for one
    # broken contract in the goldens).  The seed is only a floor
    # for a break raised before its status was recorded.
    counts["broken"] = max(counts["broken"], broken)
    _diag_sink["unproven_recorded"] = True
    _diag_sink["contracts"] = counts


def _long_path(path):
    """Expand Windows 8.3 short components (RUNNER~1) to the
    long spelling (runneradmin), without resolving symlinks.

    tempfile and the caller's cwd spell the same directory
    short on Windows CI while realpath spells it long (run
    68): relpath/prefix comparisons between the spellings
    escaped the project tree and spans collapsed to the
    basename.  GetLongPathNameW expands only the short
    components of an existing path; a nonexistent tail is
    expanded through its nearest existing ancestor and
    rejoined unchanged.  Identity on POSIX.  Never raises:
    any failure returns the path as given."""
    if os.name != "nt" or not path:
        return path
    text = str(path)
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        ancestor, tail = text, []
        while ancestor and not os.path.lexists(ancestor):
            parent = os.path.dirname(ancestor)
            if parent == ancestor:
                return text
            tail.append(os.path.basename(ancestor))
            ancestor = parent
        if not ancestor:
            return text
        size = kernel32.GetLongPathNameW(ancestor, None, 0)
        if not size:
            return text
        buffer = ctypes.create_unicode_buffer(size)
        if not kernel32.GetLongPathNameW(ancestor, buffer,
                                         size):
            return text
        expanded = buffer.value
        for part in reversed(tail):
            expanded = os.path.join(expanded, part)
        return expanded
    except Exception:  # noqa: BLE001 - spelling only
        return text


def _canonical_path(path):
    """Comparison/display form of a path: no extended prefix.

    On Windows ``os.path.realpath`` (and ``os.readlink`` for an
    absolute target) may return the extended-length form
    ``\\\\?\\C:\\...`` (or ``\\\\?\\UNC\\server\\share\\...``)
    for exactly the file another call spells ``C:\\...``
    (``\\\\server\\share\\...``).  Comparing those spellings
    raw made snapshot/restore verdicts and clash checks see
    two different paths for one file on Windows CI (run
    52562073286).  Stripping only that prefix -- never any
    real component -- unifies the spelling without hiding a
    genuine difference: ``C:\\a`` and ``C:\\b`` still differ,
    and a ``\\\\?\\Volume{...}`` path (no drive letter) is
    left untouched because stripping it would change what
    it names.  The raw form is still used for actual file
    I/O where it was returned, so long paths keep working;
    this form is for keys, comparisons, and messages.
    """
    if path is None:
        return None
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[8:]
    if len(text) > 6 and text.startswith("\\\\?\\") \
            and text[5] == ":" and text[4].isalpha():
        return text[4:]
    return text


def _path_key(path):
    """Equality key for paths: canonical spelling, case-folded
    where the platform folds case (normcase is the identity
    on POSIX, where HELPER.ONX is genuinely another file)."""
    return os.path.normcase(_canonical_path(path))


def _is_regular_file(path):
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return False


def _read_regular_bytes(path, max_bytes=SOURCE_FILE_LIMIT_BYTES):
    """Bytes of a regular file, or None -- never a hang, never
    unbounded.

    A FIFO (named pipe), device, socket, or directory where a
    source/module/snapshot file is expected must fail
    explicitly, not block the compiler forever on open/read
    (a test or concurrent process replacing the source with a
    FIFO did exactly that).  The file type is checked before
    opening, and the open itself is non-blocking with an
    fstat re-check, so even a swap between the check and the
    open cannot turn the read into a blocking FIFO read:
    opening a FIFO O_RDONLY|O_NONBLOCK succeeds at once and
    the fstat then rejects it unread.  Symlinks to a regular
    file are followed (building through a link is supported);
    a symlink to a FIFO is rejected the same way.

    The read is also size-capped (``max_bytes``, default the
    declared SOURCE_FILE_LIMIT_BYTES): the fstat size is
    checked before any byte is read, and the running total is
    checked while reading, so a file that grows past the cap
    mid-read (or a test that overwrote the source with a huge
    file before the snapshot re-read) returns None instead of
    inflating the compiler's memory.  Callers that must name
    the cause (read_source) check the size themselves.
    """
    if not _is_regular_file(path):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) \
        | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        if max_bytes is not None and info.st_size > max_bytes:
            return None
        chunks = []
        total = 0
        while True:
            want = 65536
            if max_bytes is not None:
                want = min(want, max_bytes - total + 1)
            chunk = os.read(fd, want)
            if not chunk:
                break
            total += len(chunk)
            if max_bytes is not None and total > max_bytes:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def _write_restored_bytes(path, data):
    """Write snapshot bytes back; raise OSError, never hang.

    The caller unlinks a planted link/FIFO/directory first;
    this open is still non-blocking and fstat-checked (and
    no-follow where the platform has it), so a FIFO swapped
    in at the last moment fails explicitly -- ENXIO with no
    reader, or the fstat check with one -- instead of
    blocking the restore forever or writing into a pipe.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC \
        | getattr(os, "O_NONBLOCK", 0) \
        | getattr(os, "O_BINARY", 0) \
        | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o666)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path} is not a regular file")
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
    finally:
        os.close(fd)


@functools.lru_cache(maxsize=512)
def _fix_family_text(message):
    """Message text for fix-family matching, user names removed.

    A user type name must never select the fix family: ``struct
    Import has no field`` is a struct error, not an import error,
    ``enum Match has no variant`` is not a match-case error, and
    a type list mentioning ``dict[str, int]`` does not make a
    missing-annotation error a dict error.  Quoted names are
    emptied (via _classify_text), capitalized type names and the
    name after struct/enum are stripped, and compound type
    spellings (dict[...]/list[...]/result[...], nested) become
    one placeholder.

    Lowercase names are user names too, and several templates
    embed one unquoted: ``assigning a dict value here would
    alias`` (a struct named dict), ``def f(mut binding:
    list[int])`` in the read-only advice, ``x = field.copy()``
    in the loop-copy advice, ``match on a append``, ``struct
    field has no field``, ``def f(variant: int)`` in the
    missing-annotation advice, ``found dict and int`` in the
    list-element advice, ``def dict(...)`` in the cannot-infer
    advice, and ``use a variant like dict.a`` / ``like
    zebra.dict`` (enum or variant name).  Each such slot is
    stripped by its template anchor below, so the embedded
    name can never pick the dict/binding/field/variant/append
    family; the
    template's own prose words (a real ``dict key``, ``has no
    field``, ``append takes``) stay and still select theirs.
    A compound spelling never matches a plain-name slot (the
    bracket breaks it), so ``match on a dict[str, int]`` keeps
    its dictcontainer placeholder, not a stripped name.  A
    non-composable combining mark before the trap word
    (``q\\u0301dict``, ``x\\u093edict``, ``x\\u203fdict`` --
    valid names; Mn/Mc/Pc are XID_Continue but not ``\\w``)
    used to split the name at the mark/connector in every slot
    and in ``_family_has``'s boundary, leaving ``dict`` as a
    word; the identifier class now includes Mn/Mc/Pc (and
    U+2118/U+212E) in all three places.
    """
    text = diagnostics._classify_text(message)
    # Identifier class with Mn/Mc/Pc included (see
    # diagnostics._ident_class): q<mark>dict / x<connector>dict
    # is one name, so
    # every slot below strips it whole instead of leaving the
    # trap word after the mark standing as prose.
    idc = diagnostics._ident_class(text)
    idd = diagnostics._ident_class(text, ".")
    idlist = diagnostics._ident_class(text, r".,\s")
    idf = diagnostics._ident_class(text, "-")
    # Embedded lowercase user names, by template slot.  Order
    # matters only where slots nest (the mut advice first).
    slots = [
        # read-only advice: def f(mut <name>: <type>)
        (rf"\bdef\s+{idd}+\s*\(\s*mut\s+{idd}+\s*:[^)]*\)",
         "def f(mut X: X)"),
        # missing-annotation advice: def <fn>(<name>: int)
        (rf"\bdef\s+{idd}+\s*\(\s*{idd}+\s*:", "def X(X:"),
        # cannot-infer advice: def <fn>(...) -> int:
        (rf"\bdef\s+{idd}+\s*\(", "def X("),
        # list/dict element advice: found <type> and <type>
        (rf"\bfound\s+{idd}+(?:\[X\])?\s+and\s+"
         rf"{idd}+(?:\[X\])?", "found X and X"),
        # enum advice: use a variant like <enum>.<variant>
        # (either side may be the trapped name)
        (rf"\blike\s+{idc}+(?:\.{idc}+)+", "like X.X"),
        # alias: assigning a <type> value here would alias
        (rf"\bassigning an?\s+{idd}+\s+value here would alias",
         "assigning a X value here would alias"),
        # match subject: match on a <type> is/needs/must ...
        (rf"\bmatch on\s+(?:an?\s+)?{idd}+\s+"
         r"(?=is not|needs a wildcard|must handle)",
         "match on a X "),
        (rf"\bmissing case\(s\):\s*{idlist}+(?=\s*/|$)",
         "missing case(s): X"),
        (rf"\bcase\s+{idc}+(?:\.{idc}+)+:", "case X:"),
        (rf"\bvariant of\s+{idd}+,", "variant of X,"),
        (rf"\bon an?\s+{idd}+\s+would catch\b",
         "on a X would catch"),
        (rf"\bdead case\s+{idd}+:", "dead case X:"),
        (rf"\bduplicate case for\s+{idd}+;",
         "duplicate case for X;"),
        # field access on a plain type / attribute name
        (rf"\ban?\s+{idd}+\s+has no field\s+\.{idc}+",
         "a X has no field .X"),
        (rf"\bcannot assign a field on an?\s+{idd}+",
         "cannot assign a field on a X"),
        (rf"\bcannot assign an index on an?\s+{idd}+",
         "cannot assign an index on a X"),
        (rf"\bso\s+\.{idc}+\s+is not a variant\b",
         "so .X is not a variant"),
        # struct construction by display name
        (rf"\bconstruct\s+{idd}+\s+either\b", "construct X either"),
        (rf"^{idd}+\(\.\.\.\)\s+is missing field\(s\):[^()]*",
         "X(...) is missing field(s): X "),
        (rf"^{idd}+\(\.\.\.\)\s+takes\s+(\d+)\s+field value\(s\)"
         r"\s*\([^)]*\)",
         r"X(...) takes \1 field value(s) (X)"),
        # plain type slots in conversion/print/store advice
        (rf"\bcannot convert\s+{idd}+\s+to\s+"
         r"(int|float|str|bool)\b",
         r"cannot convert X to \1"),
        (rf"\bprint cannot print an?\s+{idd}+",
         "print cannot print a X"),
        (rf"\bcannot put an?\s+{idd}+\s+in an f-string",
         "cannot put a X in an f-string"),
        (rf"\ban?\s+{idd}+\s+cannot be stored\b",
         "a X cannot be stored"),
        (rf"\bthis\s+{idd}+\s+is discarded\b",
         "this X is discarded"),
        (rf"^{idd}+\s+puts a result inside a container",
         "X puts a result inside a container"),
        (rf"\bfield\s+\"\"\s+cannot be an?\s+{idd}+",
         "field \"\" cannot be a X"),
        # type slots after got/not/return/redeclare/compare
        (rf",\s+got\s+{idd}+(?:\s+and\s+{idd}+)?", ", got X"),
        (rf",\s+not\s+{idd}+(?=[;.]|$)", ", not X"),
        (rf"\bmust return an?\s+{idd}+", "must return a X"),
        (rf"\balready\s+{idd}+,\s+cannot redeclare as\s+{idd}+",
         "already X, cannot redeclare as X"),
        (rf"\bdifferent types:\s+{idd}+\s+and\s+{idd}+",
         "different types: X and X"),
        (rf"\bcomparing an?\s+{idd}+\s+with an?\s+{idd}+",
         "comparing a X with a X"),
        (rf"\bcannot compare\s+{idd}+\s+with\s+{idd}+",
         "cannot compare X with X"),
        (rf"\bin on an?\s+{idd}+", "in on a X"),
        (rf"\bcannot index an?\s+{idd}+", "cannot index a X"),
        (rf"\bis\s+{idd}+$", "is X"),
        # name slots in copy/annotation/module advice
        (rf"{idd}+\.copy\(\)", "X.copy()"),
        (rf"\be\.g\.\s+{idd}+:", "e.g. X:"),
        (rf"{idf}+\.(?:onx|onyx)(?!{idc})", "X.onx"),
        (rf"\buse\s+{idd}+\.<name>", "use X.<name>"),
        # the Arabic half repeats the name unquoted too
        (r"(إسناد|اكتب|حالة|حالات|تحويل|يطبع|تحط)\s+"
         rf"{idc}+(?:\.{idc}+)*",
         r"\1 X"),
    ]
    for pattern, replacement in slots:
        text = re.sub(pattern, replacement, text,
                      flags=re.IGNORECASE)
    # The name after struct/enum, lowercase included: struct
    # field has no field / enum field has no variant are struct
    # and enum errors, never container/field ones.  The verb
    # lookahead keeps legit prose (in struct field "...") whole,
    # and "body" is prose ("a struct body is one field per
    # line"), not a name slot -- judged by an identifier
    # boundary, so a struct named body<mark>dict still strips.
    text = re.sub(
        rf"\b(struct|enum)\s+(?!body(?!{idc})){idd}+"
        r"(?=\s+(?:has|is|contains|needs|must|cannot)\b)",
        r"\1", text, flags=re.IGNORECASE)
    # Capitalized type names, marks included: Q<mark>dict is
    # one name and strips whole, not Q alone leaving dict.
    text = re.sub(rf"\b[A-Z]{idc}*(?!{idc})", "X", text)
    # Strip compound type spellings, innermost first.
    while True:
        stripped = re.sub(
            r"\b(dict|list|result)\[[^\[\]]*\]",
            lambda m: "result" if m.group(1).lower() == "result"
            else m.group(1).lower() + "container",
            text, flags=re.IGNORECASE)
        if stripped == text:
            break
        text = stripped
    return text.lower()


def _family_has(text, needle, boundary=None):
    """Whole-phrase family match: ``match`` must not match the
    ``match`` inside ``mismatch``, nor ``import`` the head of a
    longer word; the needle's own punctuation still counts.
    The boundary is the identifier class (Mn/Mc/Pc
    included), so the ``dict`` in ``q<mark>dict`` /
    ``x<connector>dict`` -- or a name
    starting ``dict<mark>`` -- is inside a name, not a word."""
    if boundary is None:
        boundary = diagnostics._ident_class(text)
    return re.search(rf"(?<!{boundary})" + re.escape(needle) +
                     rf"(?!{boundary})", text) is not None


def _fix_for_ui_message(message):
    """A concrete suggested fix for a ui error, by message family.

    Cached by template (quoted names emptied, see
    diagnostics._quoted_emptied): thousands of same-template
    errors select their fix once, not once per error.
    """
    return _fix_for_ui_template(diagnostics._quoted_emptied(message))


@functools.lru_cache(maxsize=512)
def _fix_for_ui_template(template):
    # User names must not select the fix family.
    m = _fix_family_text(template)
    boundary = diagnostics._ident_class(m)

    def has(needle):
        return _family_has(m, needle, boundary)
    if has("duplicate"):
        return ("remove one of them or rename it",
                "شيل واحد منهم أو غيّر اسمه")
    if has("reserved") or has("shadows") \
            or has("same name"):
        return ("rename it to a name that is not reserved",
                "غيّر الاسم لاسم مش محجوز")
    if "nested too deeply" in m:
        return ("split it into smaller steps or reduce the nesting",
                "قسّمها لخطوات أصغر أو قلّل التداخل")
    if "surrogate" in m:
        return ("remove the surrogate escape (\\ud800-\\udfff)",
                "شيل هروب الـsurrogate")
    if has("undefined") or has("unknown action"):
        return ("declare it with state first, or fix the name",
                "عرّفه بـstate الأول أو صلّح الاسم")
    if has("no silent int-to-float"):
        return ("write a float literal like 2.0 or convert with float(...)",
                "اكتب رقم عشري زي 2.0 أو حوّل بـfloat(...)")
    if has("indentation") or has("tabs"):
        return ("align it with spaces under the block it belongs to",
                "ظبط محاذاته بمسافات تحت البلوك اللي هو فيه")
    if has("empty") or has("no elements") \
            or has("no children") or has("no body"):
        return ("add the missing element or statement",
                "ضيف العنصر أو الجملة الناقصة")
    if has("only one"):
        return ("keep one and remove or restyle the other",
                "سيب واحد وشيل التاني أو غيّر شكله")
    if has("on_click") or has("dead button"):
        return ("add on_click=<action> naming an action in the ui block",
                "ضيف on_click=<action> باسم أكشن في بلوك الواجهة")
    if has("literal"):
        return ("write a plain literal: a number, True/False or a "
                "quoted string",
                "اكتب قيمة ثابتة: رقم أو True/False أو نص بين علامات")
    if has("unknown"):
        return ("use one of the supported ui elements/properties",
                "استعمل عنصر أو خاصية من المدعومين في الواجهة")
    return ("check the ui block syntax here, e.g. window title=\"...\", "
            "state count = 0, text \"hi\", button \"Go\" on_click=go",
            "راجع صياغة بلوك الواجهة هنا")


def _ui_error(message, line, col=1, fix_en=None, fix_ar=None):
    """Every ui error carries line, column and a suggested fix."""
    if fix_en is None:
        fix_en, fix_ar = _fix_for_ui_message(message)
    return OnyxError(message, line, col=col or 1, fix_en=fix_en,
                     fix_ar=fix_ar, hint="ui")


# Fix titles shared by the result-handling family and by the
# print/f-string/str() rejection of a result value, and the
# generic printable-value fix for a non-result value there.
_RESULT_FIX = (
    "handle the result on every path: match it with "
    "case ok(v) / case err(e), return it, or pass it to a "
    "function whose result parameter is handled there",
    "عالِج الـresult على كل مسار: match بـcase ok(v) / "
    "case err(e)، أو ارجعه، أو مرّره لدالة تعالج وسيطها")
_PRINTABLE_FIX = (
    "use a printable value instead: int/float/bool/str/enum, "
    "or a list/dict/struct of printable values; a result must "
    "be matched first",
    "استعمل قيمة قابلة للطباعة: int/float/bool/str/enum أو "
    "list/dict/struct من قيم قابلة للطباعة؛ والـresult يتعاج "
    "بـmatch الأول")


def _fix_for_m3_message(message):
    """A concrete English/Arabic fix for a milestone-3 semantic
    error, by message family.  Every milestone-3 rejection (result
    handling, struct/enum/match, dict, import, files/input) must
    tell the programmer how to fix it in both languages."""
    # User names (quoted or type names) must not select the fix
    # family; a type mismatch keeps the registry fix for its
    # code instead of whichever family its expected/actual type
    # spelling happens to mention (dict[...], result[...], a
    # struct named Import/Match).
    return _fix_for_m3_template(diagnostics._quoted_emptied(message))


@functools.lru_cache(maxsize=512)
def _fix_for_m3_template(template):
    m = _fix_family_text(template)
    boundary = diagnostics._ident_class(m)

    def has(needle):
        return _family_has(m, needle, boundary)

    if has("type mismatch"):
        return None
    # A reserved name is its own family (ONX-E2003), whatever
    # slot it sits in: field "result" / variant "result" used
    # to fall through to the struct-field / enum-variant
    # families below, whose fixes talk about field types and
    # variant lines instead of the actual problem.  The quoted
    # name is emptied in _fix_family_text, so only the
    # template's own "reserved name" can match here -- a type
    # or variable merely named reserved is stripped/quoted
    # away and keeps its own family's fix.
    if has("reserved name"):
        return ("choose a different name", "اختار اسمًا تاني")
    # ONX-E5003 has its own titles: the generic import family
    # below talks about helper.onx/helper.onyx and import
    # cycles, which is the wrong fix for a duplicate, missing
    # or clashing imported name.
    if has("imported twice"):
        return ("remove the duplicate import (keep one), or "
                "alias one with as",
                "شيل الاستيراد المكرر وسيب واحد، أو سمِّ واحد "
                "بـas")
    if 'has no ""' in m and has("module"):
        return ("import a name the module defines (the message "
                "lists them), or fix the spelling",
                "استورد اسمًا تعرّفه الوحدة (الرسالة فيها "
                "القائمة)، أو صلّح الإملاء")
    if has("imported name") and has("clashes"):
        return ("alias the imported name with as, or rename "
                "the local definition",
                "سمِّ الاسم المستورد بـas، أو غيّر اسم "
                "التعريف المحلي")
    # print / f-string / str() of a non-printable value: the
    # advice in the message mentions a field, which used to
    # select the struct family below ("give every field a
    # type...") for a list, dict, struct and result alike.
    # Only an actual result[...] gets the result fix -- a user
    # struct named Result is stripped to X by _fix_family_text,
    # so it can never match the result needles here.
    if has("print cannot print") \
            or has("in an f-string") \
            or (has("cannot convert")
                and has("to str")):
        if has("cannot print a result") \
                or has("cannot put a result") \
                or has("cannot convert result"):
            return _RESULT_FIX
        return _PRINTABLE_FIX
    families = [
        (("never handled", "is discarded", "before it was handled",
          "must handle both", "cannot be compared",
          "cannot print a result", "cannot put a result",
          "cannot convert result", "needs a declared result",
          "pass-only", "only passed on", "main() cannot return a result"),
         _RESULT_FIX),
        (("inside a container", "in a list", "in a dict",
          "struct field", "cannot be stored"),
         ("match the result first and store the ok value (or the "
          "err message), not the result itself",
          "عالِج الـresult بـmatch الأول وخزّن قيمة ok (أو رسالة "
          "err)، مش الـresult نفسه")),
        (("dead case", "after case _", "unreachable case",
          "duplicate case", "duplicate wildcard"),
         ("remove the dead/duplicate case, or move case _: last",
          "شيل الحالة الميتة/المكررة، أو حط case _: آخر حالة")),
        # mut/for/copy templates name dict in their own prose
        # ("mut is only for list, dict or struct", "for can
        # iterate over ..., or dict keys", "copy() is for
        # list/dict/struct/result values"), so the dict family
        # below used to claim all three even with an innocent
        # zebra type.  Their whole template phrases come first,
        # with fixes for what each actually asks.
        (("mut is only for",),
         ("remove mut, or change the parameter type to a "
          "list, dict or struct",
          "شيل mut، أو غيّر نوع الوسيط لـlist أو dict أو "
          "struct")),
        (("for can iterate",),
         ("iterate over range(...), a list, or dict keys "
          "instead",
          "كرّر على range(...) أو list أو مفاتيح dict "
          "بدلًا من كده")),
        (("copy() is for",),
         ("copy only a list, dict, struct or result value; "
          "use other values as they are",
          "انسخ قيمة list أو dict أو struct أو result بس؛ "
          "واستعمل باقي القيم زي ما هي")),
        # Read-only/alias before binding/import/dict/field/
        # variant/append: its needles are whole template
        # phrases no other family message carries, while a
        # lowercase user name embedded in its advice (def
        # f(mut dict: ...), assigning a binding value, x =
        # field.copy()) used to select those families first.
        # _fix_family_text strips those slots; this order is
        # the belt to that braces.
        (("read-only parameter", "loop copy", "mutate", "mutated",
          "would alias or silently copy"),
         ("copy explicitly with .copy(), or declare the parameter "
          "mut so the change is visible to the caller",
          "انسخ صراحة بـ.copy()، أو اعلن الوسيط mut عشان "
          "التغيير يبان للمستدعي")),
        (("binding", "unqualified", "would catch every",
          "pattern must name", "enum.variant pattern",
          "not exhaustive", "missing case",
          "needs a wildcard", "or-pattern", "case pattern",
          "pattern needs", "literal pattern"),
         ("name each case explicitly, e.g. case Status.todo: for "
          "an enum, case ok(v) / case err(e) for a result, and "
          "case _: last for scalars",
          "سمِّ كل حالة صراحة: case Status.todo: للـenum، و"
          "case ok(v) / case err(e) للـresult، وcase _: آخر "
          "حالة للقيم البسيطة")),
        (("cannot find module", "import cycle", "imported twice",
          "imported name", "ambiguous import", "dotted imports",
          "only plain local imports", "from module import",
          "import goes at", "may only contain",
          "imported modules", "cannot be a module name",
          "import chain", "cannot be imported",
          "cannot be used as a value", 'has no ""'),
         ("import one local module by name (import tasks, then "
          "tasks.name), keep one of helper.onx/helper.onyx, and "
          "break any import cycle",
          "استورد وحدة محلية واحدة بالاسم (import tasks وبعدين "
          "tasks.name)، وسيب واحد بس من helper.onx/helper.onyx، "
          "واكسر أي دورة استيراد")),
        (("dict", "duplicate dict key"),
         ("declare the type, e.g. d: dict[str, int] = {}, keep "
          "keys int/str/bool and one value type, and match d[key] "
          "because a missing key is an err value",
          "اعلن النوع زي d: dict[str, int] = {}، وخلي المفاتيح "
          "int/str/bool ونوع قيمة واحد، وعالِج d[key] بـmatch "
          "لأن المفتاح الغائب قيمة err")),
        (("struct has", "struct contains", "struct body",
          "struct construction", "fields belong to structs",
          "field", "contains itself"),
         ("give every field a type and a value, copy explicitly "
          "with .copy(), and declare a parameter mut if the "
          "function must change the caller's struct",
          "ادّي كل حقل نوع وقيمة، وانسخ صراحة بـ.copy()، واعلن "
          "الوسيط mut لو الدالة لازم تغيّر struct المستدعي")),
        (("enum has", "enum body", "variant"),
         ("write one variant per line and use Enum.variant",
          "اكتب variant واحد في كل سطر واستعمل Enum.variant")),
        (("del is not supported", "remove_at", "remove(key)",
          "pop()", "append", "insert"),
         ("use xs.remove_at(i) / d.remove(key) and match the "
          "result they return",
          "استعمل xs.remove_at(i) / d.remove(key) وعالِج "
          "الـresult اللي بيرجع بـmatch")),
        (("read_file", "write_file", "append_file", "file_exists",
          "input(", "args()", "parse_int", "parse_float",
          "exit(code)", "is_ok", "is_err", "ok_or"),
         ("check the argument count/types; file/input/parse "
          "results are result values to match, and "
          "is_ok/is_err/ok_or belong in requires/ensures only",
          "راجع عدد/أنواع الوسائط؛ نتائج الملفات/input/parse "
          "قيم result تُعالج بـmatch، وis_ok/is_err/ok_or في "
          "requires/ensures بس")),
        (("ui block", "milestone 3"),
         ("move this logic to a non-ui program, or keep the ui "
          "function to int/float/bool/str/list signatures",
          "انقل المنطق ده لبرنامج من غير ui، أو خلي توقيع دالة "
          "الواجهة int/float/bool/str/list بس")),
        (("match needs a value", "match on a",
          "match on dictcontainer", "match on listcontainer",
          "match on result", 'match variable ""'),
         ("match an enum, a result or a scalar, covering every "
          "case explicitly",
          "طابِق enum أو result أو قيمة بسيطة وغطِّ كل الحالات "
          "صراحة")),
    ]
    for needles, fix in families:
        if any(has(n) for n in needles):
            return fix
    return None


def err(node, message, fix_en=None, fix_ar=None, hint=None,
        scrub_paths=None):
    # The ui/depth/surrogate families are selected by the
    # caller's explicit hint, never by scanning the message:
    # a user name or dict key spelled "surrogate", "nested too
    # deeply", "ui block" or "ui code" must not hijack the ui
    # fix family (undefined variable "surrogate" is a name
    # error, a duplicate "ui block" key is a dict error, and a
    # type named surrogate in an expected-type slot is a type
    # mismatch -- none of them is a ui/depth/surrogate error).
    if hint not in (None, "ui", "nested", "surrogate"):
        raise ValueError(f"unknown err hint {hint!r}")
    col = getattr(node, "col_offset", None)
    if hint == "ui":
        return _ui_error(message, getattr(node, "lineno", None),
                         col + 1 if col is not None else 1,
                         fix_en=fix_en, fix_ar=fix_ar)
    # Depth and surrogate errors always carry a column and a fix,
    # in normal code as well as in the ui block.
    if fix_en is None and hint in ("nested", "surrogate"):
        fix_en, fix_ar = _fix_for_ui_message(
            "nested too deeply" if hint == "nested" else "surrogate")
    if fix_en is None:
        # Milestone-3 semantic errors carry an English/Arabic fix.
        fix = _fix_for_m3_message(message)
        if fix is not None:
            fix_en, fix_ar = fix
    return OnyxError(message, getattr(node, "lineno", None),
                     col=col + 1 if col is not None else None,
                     fix_en=fix_en, fix_ar=fix_ar,
                     file=getattr(node, "_onyx_file_path", None),
                     scrub_paths=scrub_paths)


def _unprintable_advice(t):
    """(advice_en, advice_ar, fix_en, fix_ar) for print / an
    f-string / str() of a value of type ``t`` that is not a
    scalar or enum.  The advice and fix name what this type
    actually offers -- a field for a struct, elements/length
    for a list, a matched key value/length for a dict, match
    for a result -- never one generic "print a field, or match
    it" dressed on every type, and never the struct-copy fix
    the word "field" used to select."""
    if _is_result(t):
        return ("match it with case ok(v) / case err(e) first",
                "عالِجه بـmatch الأول: case ok(v) للنجاح "
                "وcase err(e) للخطأ",
                _RESULT_FIX[0], _RESULT_FIX[1])
    if _is_list(t):
        return ("use its length with len(...), or its elements "
                "one by one in a for loop",
                "استعمل طولها بـlen(...)، أو عناصرها واحد "
                "واحد في حلقة for",
                "use len(...) for the count, or loop over the "
                "list and use each element (each element must "
                "itself be printable)",
                "استعمل len(...) للعدد، أو كرّر على الـlist "
                "واستعمل كل عنصر (وكل عنصر لازم يكون قابلًا "
                "للطباعة هو كمان)")
    if _is_dict(t):
        return ("use its length with len(...), or match the "
                "value for a key first (d[key] is a result)",
                "استعمل طوله بـlen(...)، أو عالِج قيمة مفتاح "
                "بـmatch الأول لأن d[key] قيمة result",
                "use len(...) for the count, or match d[key] "
                "with case ok(v) / case err(e) and use the ok "
                "value or err message",
                "استعمل len(...) للعدد، أو عالِج d[key] "
                "بـmatch: case ok(v) للنجاح وcase err(e) "
                "للخطأ، واستعمل قيمة ok أو رسالة err")
    if _is_struct(t):
        return ("use one of its fields instead of the whole "
                "struct",
                "استعمل حقلًا من حقوله بدل الـstruct كله",
                "use one of its fields (a field that is itself "
                "printable), not the whole struct value",
                "استعمل حقلًا من حقوله يكون قابلًا للطباعة، "
                "مش قيمة الـstruct كلها")
    if t == "void":
        return ("the call gives back no value, so call it as "
                "a statement or return a value from it",
                "الدالة ما بترجعش قيمة؛ ناديها كجملة لوحدها، "
                "أو خلّيها ترجع قيمة",
                "call the void function as its own statement, "
                "or make it return an int/float/bool/str/enum "
                "value to use here",
                "نادي الدالة اللي ما بترجعش قيمة كجملة "
                "لوحدها، أو خلّيها ترجع قيمة "
                "int/float/bool/str/enum تستعملها هنا")
    return ("use an int, float, bool, str or enum value "
            "instead",
            "استعمل قيمة int أو float أو bool أو str أو "
            "enum بدلها",
            _PRINTABLE_FIX[0], _PRINTABLE_FIX[1])


def rust_str_literal(s):
    out = []
    for ch in s:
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
        elif ord(ch) < 0x20 or 0x202a <= ord(ch) <= 0x202e \
                or 0x2066 <= ord(ch) <= 0x2069:
            out.append("\\u{%x}" % ord(ch))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


# --------------------------------------------------------------------------
# The frontend (frontend.py: lexer, parser, IR; grammar in GRAMMAR.md)
# reads ONYX itself, including `test "name":`, `requires/ensures` and
# `mut` parameters natively. No Python `ast` anywhere in the compiler.
# _line_contexts only helps extract_ui find the ui block and keep raw
# action lines (triple-quoted strings, bracket continuations) intact.
# --------------------------------------------------------------------------
def _line_contexts(source):
    """{line: (starts_inside_multiline_string, bracket_depth_at_start)}.

    Brackets inside strings/comments do not count. A line that starts
    inside a triple-quoted string or with unclosed brackets is a
    continuation line: it belongs to the statement above it whatever
    its indentation, and its raw text is string content / code that
    must be preserved exactly."""
    contexts = {1: (False, 0)}
    i, line, n = 0, 1, len(source)
    state = None          # None, comment, quote, or triple quote
    depth = 0
    while i < n:
        ch = source[i]
        if state == "#":
            if ch == "\n":
                state = None
                line += 1
                contexts[line] = (False, depth)
            i += 1
            continue
        if state in ("'", '"'):
            if ch == "\\":
                # An escaped newline still advances the line counter.
                if source[i + 1:i + 2] == "\n":
                    line += 1
                    contexts[line] = (True, depth)
                i += 2
                continue
            if ch == state:
                state = None
            elif ch == "\n":
                state = None
                line += 1
                contexts[line] = (False, depth)
            i += 1
            continue
        if state in (chr(39) * 3, chr(34) * 3):
            if ch == "\\":
                if source[i + 1:i + 2] == "\n":
                    line += 1
                    contexts[line] = (True, depth)
                i += 2
                continue
            if source.startswith(state, i):
                state = None
                i += 3
                continue
            if ch == "\n":
                line += 1
                contexts[line] = (True, depth)
            i += 1
            continue
        if ch == "#":
            state = "#"
            i += 1
        elif source.startswith(chr(39) * 3, i) \
                or source.startswith(chr(34) * 3, i):
            state = source[i:i + 3]
            i += 3
        elif ch in ("'", '"'):
            state = ch
            i += 1
        elif ch in "([{":
            depth += 1
            i += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
            i += 1
        else:
            if ch == "\n":
                line += 1
                contexts[line] = (False, depth)
            i += 1
    return contexts


def _lines_inside_strings(source):
    """Line numbers (1-based) that start inside a multiline string."""
    return {line for line, (inside, _depth)
            in _line_contexts(source).items() if inside}


# --------------------------------------------------------------------------
# Compiler
# --------------------------------------------------------------------------
class FnSig:
    def __init__(self, node):
        self.node = node
        self.name = node.name
        self.params = []          # list of [name, type-or-None]
        self.ret = None           # type or None (unknown yet)
        self.ret_annotated = False
        self.rust_name = "__onyx_user_main" if node.name == "main" else node.name


# --------------------------------------------------------------------------
# Sign analysis: a conservative proof of the sign of int expressions, used
# to elide the Python-semantics correction in `%` / `//` when the signs of
# dividend and divisor prove Rust's truncating operators already match
# Python's floor semantics (dividend >= 0 and divisor > 0, etc.).
#
# A sign is a frozenset subset of {"neg", "zero", "pos"}: the set of signs
# the value may still have. Variable signs are the union over every
# assignment in the function (flow-insensitive, so conservative) plus any
# sign a `requires` contract proves for a parameter; a call's sign comes
# from the callee's `ensures` contracts, which are runtime-checked before
# the value is returned. Elision is only applied in the safe
# (overflow-checks ON) mode: the proof assumes arithmetic that would
# overflow fails instead of wrapping, which is exactly what safe mode
# guarantees. In --unchecked-overflow mode the general helper is used.
# --------------------------------------------------------------------------
SIGN_UNKNOWN = frozenset({"neg", "zero", "pos"})
SIGN_POS = frozenset({"pos"})
SIGN_NEG = frozenset({"neg"})
SIGN_ZERO = frozenset({"zero"})
SIGN_NONNEG = frozenset({"zero", "pos"})
SIGN_NONPOS = frozenset({"neg", "zero"})
SIGN_NONZERO = frozenset({"neg", "pos"})


def _sign_of_value(v):
    if v > 0:
        return SIGN_POS
    if v < 0:
        return SIGN_NEG
    return SIGN_ZERO


def _int_literal(node):
    """Value of an int literal node (including -5), else None."""
    if (isinstance(node, ir.Constant) and isinstance(node.value, int)
            and not isinstance(node.value, bool)):
        return node.value
    if isinstance(node, ir.UnaryOp) and isinstance(node.op, (ir.USub, ir.UAdd)):
        inner = _int_literal(node.operand)
        if inner is not None:
            return -inner if isinstance(node.op, ir.USub) else inner
    return None


def _const_int_expr(node):
    """Constant-fold an int expression, or None if not constant.

    Used to reject constant i64 overflow at compile time with an ONYX
    line instead of letting rustc reject generated code. Division by
    zero is left to the runtime helper (Python also errors at runtime).
    """
    lit = _int_literal(node)
    if lit is not None:
        return lit
    if isinstance(node, ir.UnaryOp) and isinstance(node.op, (ir.USub, ir.UAdd, ir.Invert)):
        v = _const_int_expr(node.operand)
        if v is None:
            return None
        if isinstance(node.op, ir.USub):
            return -v
        if isinstance(node.op, ir.UAdd):
            return v
        return ~v
    if isinstance(node, ir.BinOp):
        a = _const_int_expr(node.left)
        b = _const_int_expr(node.right)
        if a is None or b is None:
            return None
        op = node.op
        try:
            if isinstance(op, ir.Add):
                return a + b
            if isinstance(op, ir.Sub):
                return a - b
            if isinstance(op, ir.Mult):
                if a and b and a.bit_length() + b.bit_length() > 128:
                    return 2**65 if (a > 0) == (b > 0) else -(2**65)
                return a * b
            if isinstance(op, ir.FloorDiv):
                return None if b == 0 else a // b
            if isinstance(op, ir.Mod):
                return None if b == 0 else a % b
            if isinstance(op, ir.Pow):
                if b < 0 or b > 10000:
                    return None
                if abs(a) > 1 and b * max(1, a.bit_length()) > 128:
                    return 2**65  # certainly outside i64
                return a ** b
            if isinstance(op, ir.LShift):
                if b < 0 or b > 10000:
                    return None
                if a != 0 and b > 64:
                    return 2**65 if a > 0 else -(2**65)
                return a << b
            if isinstance(op, ir.RShift):
                return None if b < 0 else a >> b
            if isinstance(op, ir.BitAnd):
                return a & b
            if isinstance(op, ir.BitOr):
                return a | b
            if isinstance(op, ir.BitXor):
                return a ^ b
        except Exception:
            return None
    return None


def _check_const_int_overflow(node):
    v = _const_int_expr(node)
    if v is not None and not (-(2 ** 63) <= v <= 2 ** 63 - 1):
        raise err(node, "constant integer overflow: the value is outside the "
                        "i64 range (ONYX int is i64; use float for larger "
                        "approximate values)")


def _compare_sign(op, c):
    """Sign set of x given `x <op> c` for a literal c (real-valued logic)."""
    if isinstance(op, ir.Lt):
        return SIGN_NEG if c <= 0 else SIGN_UNKNOWN
    if isinstance(op, ir.LtE):
        if c < 0:
            return SIGN_NEG
        return SIGN_NONPOS if c == 0 else SIGN_UNKNOWN
    if isinstance(op, ir.Gt):
        return SIGN_POS if c >= 0 else SIGN_UNKNOWN
    if isinstance(op, ir.GtE):
        if c > 0:
            return SIGN_POS
        return SIGN_NONNEG if c == 0 else SIGN_UNKNOWN
    if isinstance(op, ir.Eq):
        return _sign_of_value(c)
    if isinstance(op, ir.NotEq):
        return SIGN_NONZERO if c == 0 else SIGN_UNKNOWN
    return SIGN_UNKNOWN


_FLIP_OP = {ir.Lt: ir.Gt, ir.LtE: ir.GtE, ir.Gt: ir.Lt,
            ir.GtE: ir.LtE, ir.Eq: ir.Eq, ir.NotEq: ir.NotEq}


def _contract_sign(cond, target):
    """Sign set a contract condition proves for `target`, else None.

    Handles `target >= 0`, `0 <= target`, and `and` combinations.
    """
    if isinstance(cond, ir.BoolOp) and isinstance(cond.op, ir.And):
        result = SIGN_UNKNOWN
        found = False
        for part in cond.values:
            s = _contract_sign(part, target)
            if s is not None:
                result = result & s
                found = True
        return result if found else None
    if isinstance(cond, ir.Compare) and len(cond.ops) == 1:
        op = cond.ops[0]
        left, right = cond.left, cond.comparators[0]
        if isinstance(left, ir.Name) and left.id == target:
            c = _int_literal(right)
            if c is not None:
                return _compare_sign(op, c)
        if isinstance(right, ir.Name) and right.id == target:
            c = _int_literal(left)
            if c is not None and type(op) in _FLIP_OP:
                return _compare_sign(_FLIP_OP[type(op)](), c)
    return None


def _sign_add(a, b):
    out = set()
    for x in a:
        for y in b:
            if x == "zero":
                out.add(y)
            elif y == "zero":
                out.add(x)
            elif x == y:
                out.add(x)
            else:
                out.update(SIGN_UNKNOWN)
    return frozenset(out)


def _sign_mul(a, b):
    out = set()
    for x in a:
        for y in b:
            if x == "zero" or y == "zero":
                out.add("zero")
            elif x == y:
                out.add("pos")
            else:
                out.add("neg")
    return frozenset(out)


def _sign_flip(a):
    return frozenset({"pos": "neg", "neg": "pos", "zero": "zero"}[s] for s in a)


def _elementary_cycles(nodes, adjacency, limit):
    """Elementary directed cycles, each once, bounded.

    ``nodes`` is the deterministic node order; every cycle is
    returned starting at its smallest node in that order, so
    rotations of one cycle are one result while two cycles
    sharing a node (a->b->a and a->c->a, a figure-8, a
    self-loop beside another cycle) are two.  Johnson's
    algorithm with blocking, restricted to nodes that can lie
    on a cycle at all, so a dense import graph cannot make
    check enumerate exponentially many cycles or wander
    exponentially many dead-end paths: enumeration stops
    after ``limit`` cycles and reports ``truncated`` (the
    caller declares the count a lower bound) instead of
    hanging or silently merging distinct cycles.
    Returns (cycles, truncated).
    """
    order = {node: i for i, node in enumerate(nodes)}
    adj = {node: [dst for dst in adjacency.get(node, ())
                  if dst in order] for node in nodes}

    def components(allowed):
        # Kosaraju, iterative: import graphs can be deep.
        visited, finish = set(), []
        for root in nodes:
            if root not in allowed or root in visited:
                continue
            stack = [(root, False)]
            while stack:
                node, expanded = stack.pop()
                if expanded:
                    finish.append(node)
                    continue
                if node in visited:
                    continue
                visited.add(node)
                stack.append((node, True))
                for dst in adj[node]:
                    if dst in allowed and dst not in visited:
                        stack.append((dst, False))
        reverse = {node: [] for node in allowed}
        for node in allowed:
            for dst in adj[node]:
                if dst in allowed:
                    reverse[dst].append(node)
        comps, seen = [], set()
        for root in reversed(finish):
            if root in seen:
                continue
            comp, stack = set(), [root]
            seen.add(root)
            while stack:
                node = stack.pop()
                comp.add(node)
                for src in reverse[node]:
                    if src not in seen:
                        seen.add(src)
                        stack.append(src)
            comps.append(comp)
        return comps

    cyclic = set()
    for comp in components(set(nodes)):
        if len(comp) > 1:
            cyclic.update(comp)
        else:
            only = next(iter(comp))
            if only in adj[only]:
                cyclic.add(only)
    cycles = []

    class _CycleLimit(Exception):
        pass

    try:
        for start in nodes:
            if start not in cyclic:
                continue
            allowed = {node for node in cyclic
                       if order[node] >= order[start]}
            comp = None
            for candidate in components(allowed):
                if start in candidate:
                    comp = candidate
                    break
            if comp is None or (len(comp) == 1
                                and start not in adj[start]):
                continue
            blocked, waiting, path = set(), {node: set()
                                             for node in comp}, []

            def unblock(node):
                stack = [node]
                while stack:
                    current = stack.pop()
                    if current not in blocked:
                        continue
                    blocked.discard(current)
                    stack.extend(waiting[current])
                    waiting[current] = set()

            def circuit(node):
                found = False
                path.append(node)
                blocked.add(node)
                for dst in adj[node]:
                    if dst not in comp:
                        continue
                    if dst == start:
                        cycles.append(list(path))
                        found = True
                        if len(cycles) > limit:
                            raise _CycleLimit
                    elif dst not in blocked:
                        if circuit(dst):
                            found = True
                if found:
                    unblock(node)
                else:
                    for dst in adj[node]:
                        if dst in comp:
                            waiting[dst].add(node)
                path.pop()
                return found

            circuit(start)
    except _CycleLimit:
        return cycles[:limit], True
    return cycles, False


# Collect-mode diagnostic bound (check/LSP): far above the
# 50-diagnostic display cap, so ordinary projects keep exact
# dropped counts, while a file with thousands of errors does
# not make check collect -- or the LSP session wait behind --
# every one of them.  Past the bound the truncation
# diagnostic declares its count a lower bound ("at least"),
# exactly as bounded import-cycle enumeration already does.
COLLECT_ERROR_LIMIT = 1000


class _CollectBoundReached(Exception):
    """Internal: the collect bound was reached; stop collecting.

    Raised at statement/function boundaries in generation and
    caught by Compiler.validate, never shown to the user: the
    collected diagnostics plus the at-least truncation
    diagnostic are the result.  Build never collects, so it
    never raises this.
    """


class Compiler:
    def __init__(self, source, overflow_checks=True, base_dir=None,
                 source_overrides=None, contract_budget=None,
                 skip_contracts=False, collect_errors=False,
                 check_mode=False, package_modules=None):
        self.source = source
        self.base_dir = base_dir or os.getcwd()
        self.overflow_checks = overflow_checks
        # Milestone 5.1 check preparation.  Defaults are the
        # build behaviour exactly: full contract verification
        # under the verifier's whole-build budget, first error
        # raises.  `onx check` passes a declared small prover
        # budget (or skip_contracts for --fast), collect_errors
        # so independent function/test/top-level errors are all
        # reported instead of the first one, and check_mode so
        # imported stdlib ensures are not re-proven (their
        # requires still bind call sites).
        self.contract_budget = contract_budget
        self.skip_contracts = skip_contracts
        self.collect_errors = collect_errors
        self.check_mode = check_mode
        # Milestone 5.4 preparation: locked, hash-verified
        # packages (see packages.py).  The context carries the
        # entry module per package plus, per importing tree
        # (root project and each package), the exact set of
        # packages that tree's manifest declares -- an import
        # of a locked package outside that set is a ghost
        # dependency and is refused in _resolve_module.  Empty
        # for a project without onx.toml, whose import
        # resolution is exactly as before.  A plain
        # {name: entry} dict is still accepted (entries only,
        # no importer restriction) for direct API callers.
        if isinstance(package_modules, dict) and \
                "entries" in package_modules:
            self.package_modules = \
                dict(package_modules.get("entries") or {})
            self.package_importers = list(
                package_modules.get("importers") or [])
            self.package_entry_allowed = \
                package_modules.get("entry_allowed")
            self.package_entry_name = \
                package_modules.get("entry_name")
        else:
            self.package_modules = package_modules or {}
            self.package_importers = []
            self.package_entry_allowed = None
            self.package_entry_name = None
        self.collected_errors = []
        self._collected_keys = set()
        self._collect_bound_reached = False
        # Import-cycle diagnostics by canonical cause (check
        # collect mode): every elementary cycle is its own
        # diagnostic, including cycles sharing a module,
        # collected before assembly stops on the cycle (a
        # structural failure, like syntax).  Build raises
        # the first cycle exactly as before.
        self._cycle_errors = {}
        self._cycle_detections = {}
        self._import_edges = {}
        # Functions whose Rust generation already collected an
        # error: JS generation skips them in collect mode, so a
        # ui-reachable function reports its error once (from the
        # Rust pass), never a second JS copy of the same cause.
        self._collect_failed_functions = set()
        # {realpath: source text} replacing module files on disk;
        # used only to verify a machine-applicable fix in an
        # imported module by recompiling, never to build.
        self.source_overrides = source_overrides or {}
        self._ret_sign_cache = {}
        # Milestone 4: every copy the generated Rust performs for
        # a source-level value (explicit .copy() and the implicit
        # clones value semantics inserts on reads) is recorded
        # here as (line, kind, type) so the build report can list
        # them: no hidden clone.  Runtime-helper-internal clones
        # (float formatting etc.) are not source copies and are
        # not listed; index/dict reads that clone the element are.
        self.copy_sites = []
        self._program_copy_sites = None
        # Borrowed split sites (file, line), deduplicated: a split
        # result the escape analysis proved local lowers to
        # Vec<&str> with no per-part allocation, and the build
        # report says so instead of silently dropping the copies
        # the owned lowering used to list.
        self.borrowed_sites = []
        self._program_borrowed_sites = None
        source, self.ui = extract_ui(
            source, collect_errors=self.collect_errors)
        if self.ui is not None:
            # Check-mode ui item errors (broken window/state
            # included): recorded once here, then element and
            # action checking still runs in validate(), so a
            # broken state/window cannot hide them.
            for _ui_error_item in self.ui.get("errors", []):
                self._collect_error(_ui_error_item)
        try:
            self.tree, self.test_names = ir.parse_module(source)
        except ir.FrontendSyntaxError as e:
            raise self._attach_collected(OnyxError(
                f"syntax error: {e.message}", e.line,
                col=e.col, fix_en=e.fix_en, fix_ar=e.fix_ar,
                code=e.diagnostic.code))
        except (RecursionError, MemoryError):
            fix_en, fix_ar = _fix_for_ui_message("nested too deeply")
            raise self._attach_collected(OnyxError(
                "expression is nested too deeply", 1, col=1,
                fix_en=fix_en, fix_ar=fix_ar))
        # Reject absurd expression depth with an ONYX error, not
        # RecursionError. The parser guards parenthesized nesting;
        # flat chains (1 + 1 + ..., not not not ..., a.b.b...) build a
        # deep tree without recursing, so they are caught here -- at
        # the deep node's own line/column, with a fix, like every
        # other depth error.
        stack = [(self.tree, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > 200 or (isinstance(node, ir.BoolOp)
                               and len(node.values) > 500):
                raise err(node, "expression is nested too deeply",
                          hint="nested")
            for child in ir.iter_child_nodes(node):
                # Operator/context leaves carry no source position and
                # are not nesting; counting them would report the
                # depth error at line 1 column 1.
                if not isinstance(child, ir._Op):
                    stack.append((child, depth + 1))
        for node in ir.walk(self.tree):
            if isinstance(node, ir.Constant) and isinstance(node.value, str):
                if any(0xD800 <= ord(c) <= 0xDFFF for c in node.value):
                    raise err(node, "lone surrogate in string literal is "
                                    "not supported", hint="surrogate")
        # Decision-5 pass graph, filled during generate(): which
        # (function, result-parameter) nodes genuinely handle their
        # parameter (match/return) and which only pass it on, so a
        # pass-only cycle (f passes to g, g passes to f, nobody
        # matches) is rejected instead of accepted as "handled".
        self._result_genuine = set()   # (fn_name, param_name)
        self._result_pass_edges = {}   # (fn, param) -> {(fn, param)}
        self._result_param_nodes = {}  # (fn, param) -> def node
        self.functions = {}       # name -> FnSig (user functions, incl. main)
        self.test_nodes = {}      # mangled name -> node
        self.top_stmts = []
        self.structs = {}         # internal name -> {fields, node}
        self.enums = {}           # internal name -> {variants, node}
        self.imported_names = set()
        # Internal (mangled) definition name -> name as written
        # in the source (module.Name for an imported definition,
        # the plain name otherwise, "__" and all).  Filled by
        # _load_modules, which is where mangling happens and
        # therefore the only place that can tell import mangling
        # from a "__" the programmer wrote.
        self.display_names = {}
        self.reserved_local_names = set()
        # Imported module files as read at compile time (path ->
        # sha256 of the normalized source).  run_embedded_tests
        # re-checks them after the tests run: a test that rewrites
        # a module it was built from must fail the build explicitly
        # instead of leaving an artifact that no longer matches
        # the source on disk.
        self._module_files = {}
        # Module files whose loading was attempted, recorded
        # before the read/parse that may fail: `onx check` on a
        # directory must count a helper reached through an
        # import as reached even when its syntax/structure/
        # read failure aborts assembly, or it rechecks the
        # same file as an orphan and reports the same cause
        # twice.  Attached to the escaping error below, since
        # a failed constructor returns no compiler object.
        self._attempted_module_files = set()
        # Real module path -> the named candidate path(s) it was
        # found through (before realpath).  The snapshot records
        # each named path's link state, so a module reached
        # through a file/dir symlink keeps that link intact and
        # a link planted or retargeted during the test run is
        # detected and undone, exactly like the main source.
        self._module_named_paths = {}
        try:
            self._load_modules()
            self._collect()
            self._check_ui_scope()
            self._check_exit_in_tests()
            self._check_param_function_names()
            self._check_transitive_calls()
            self._infer_signatures()
            self._check_propagate_in_contracts()
        except OnyxError as e:
            self._attach_collected(e)
            raise
        # Milestone 2: verify contracts. A contract proven broken
        # fails here, before any output is produced, with a concrete
        # counterexample at the contract's line.
        if self._collect_bound_reached:
            # Already past the collect bound: proving contracts
            # would only delay the diagnostics that will be
            # shown.  contract_verifier stays None, so check
            # declares contracts not checked for this entry
            # instead of claiming a verdict it did not reach.
            self.contract_report = []
            self.contract_verifier = None
            return
        if self.skip_contracts:
            # `onx check --fast`: the verifier does not run at
            # all, and the caller declares the skip in text and
            # in checks_skipped.  No contract is claimed proven
            # or broken here; generated code (discarded by
            # check) keeps every runtime contract check.
            self.contract_report = []
            self.contract_verifier = None
            return
        skip_ensures = None
        ensures_order = None
        per_function_budget = None
        if self.check_mode:
            skip_ensures = {
                name for name, sig in self.functions.items()
                if _is_stdlib_path(
                    getattr(sig.node, "_onyx_file_path", None))}
            # Functions using % or // are the prover's hard
            # cases (unbounded parity in stdlib is_even alone
            # eats seconds and still ends unproven): in check
            # they go last under a per-function soft cap, so
            # easy contracts still prove inside the small
            # declared budget instead of all degrading behind
            # one hard function.
            def _hard(sig):
                return any(
                    isinstance(node, ir.BinOp) and isinstance(
                        node.op, (ir.Mod, ir.FloorDiv))
                    for node in ir.walk(sig.node))
            ensures_order = sorted(
                self.functions,
                key=lambda name: _hard(self.functions[name]))
            if self.contract_budget:
                per_function_budget = self.contract_budget / 4
        try:
            self.contract_report, self.contract_verifier = \
                verifier.verify_contracts(
                    self, time_budget=self.contract_budget,
                    skip_ensures_names=skip_ensures,
                    budget_label="check" if self.check_mode
                    else "build",
                    per_function_budget=per_function_budget,
                    ensures_order=ensures_order,
                    collect_broken=self.collect_errors)
        except verifier.BrokenContract as e:
            broken = list(getattr(
                getattr(e, "verifier", None), "broken", None)
                or [e])
            _record_contracts_from(getattr(e, "verifier", None),
                                   broken=len(broken))
            errors = []
            for item in broken:
                diag = item.diagnostic
                diag.fix_en = (
                    "change the function/call so the contract "
                    "holds, or correct the contract")
                diag.fix_ar = ("غيّر الدالة أو الاستدعاء عشان العقد "
                               "يتحقق، أو صلّح العقد نفسه")
                errors.append(OnyxError(
                    item.message, item.line, col=item.col,
                    fix_en=diag.fix_en, fix_ar=diag.fix_ar,
                    diagnostic=diag))
            if not self.collect_errors:
                raise errors[0]
            # Check collects every broken contract the verifier
            # proved, then still type-checks the bodies so
            # independent errors are reported in the same run.
            for _broken in errors:
                self._collect_error(_broken)
            self.contract_verifier = getattr(e, "verifier", None)
            self.contract_report = []
            return
        _record_contracts(self)

    def _display_name(self, internal):
        """Name as written in the source for an internal
        (possibly module-mangled) definition name."""
        return self.display_names.get(internal, internal)

    def _attach_collected(self, error):
        """Carry already-collected diagnostics on an escaping
        structural error (check mode): a syntax/missing-module
        failure in one branch must not hide import cycles or
        ui item errors already collected from another, and a
        failed constructor returns no compiler to read them
        from.  Attempted module files ride along as before,
        so a directory check does not recheck a reached
        helper as an orphan."""
        attached = list(getattr(self, "collected_errors", []))
        seen = {id(item) for item in attached}
        cycle_errors = getattr(self, "_cycle_errors", {})
        for cause, (nodes, importer) in getattr(
                self, "_cycle_detections", {}).items():
            # Enumeration never ran (a structural error in
            # another branch aborted the load): the cycles
            # the DFS did reach are still reported with it.
            if cause not in cycle_errors:
                cycle_errors[cause] = self._cycle_error(
                    nodes, importer)
        for item in cycle_errors.values():
            if id(item) not in seen:
                attached.append(item)
        error._onyx_collected_errors = attached
        error._onyx_attempted_files = set(
            getattr(self, "_attempted_module_files", ()))
        return error

    def _collect_error(self, error):
        """Append one collected diagnostic, deduplicated.

        The same statement can be generated more than once in
        collect mode (loop-body fixpoint passes, Rust then JS);
        an identical code/file/line/column/message is one
        diagnostic, never a cascade repeated per pass.  Two
        distinct statements cannot share all five.
        """
        if self._collect_bound_reached:
            return
        diag = error.diagnostic
        key = (diag.code, diag.file or "", diag.line, diag.col,
               diag.message_en)
        if key not in self._collected_keys:
            self._collected_keys.add(key)
            self.collected_errors.append(error)
            if len(self.collected_errors) >= COLLECT_ERROR_LIMIT:
                self._collect_bound_reached = True

    def _check_collect_bound(self):
        if self._collect_bound_reached:
            raise _CollectBoundReached

    def _collect_or_raise(self, error):
        """Collect in check mode; raise first-error in build."""
        if self.collect_errors:
            self._collect_error(error)
        else:
            raise error

    def _contract_proven(self, name, index):
        """True only when the verifier ran and proved it.

        With `onx check --fast` there is no verifier, so nothing
        is proven and every runtime contract check stays in the
        (discarded) generated code -- a skip never removes a
        check silently."""
        verifier_obj = getattr(self, "contract_verifier", None)
        return verifier_obj is not None and \
            verifier_obj.is_proven(name, index)

    def _type_str(self, kind, internal):
        """Encoded struct/enum type carrying its display name.

        Every construction of a struct/enum type goes through
        here, so the same type always encodes to the same
        string (annotation, inference and construction agree)
        and disp_type can copy the source spelling -- x__y for
        a local type, helper.x__y for an imported one -- instead
        of guessing where import mangling split the name.
        """
        display = self._display_name(internal)
        if display == internal:
            return f"{kind}:{internal}"
        return f"{kind}:{display}\x1f{internal}"

    # -- modules (milestone 3: import) --------------------------------------
    def _check_tree_shape(self, tree):
        stack = [(tree, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > 200 or (isinstance(node, ir.BoolOp)
                               and len(node.values) > 500):
                raise err(node, "expression is nested too deeply",
                          hint="nested")
            for child in ir.iter_child_nodes(node):
                if not isinstance(child, ir._Op):
                    stack.append((child, depth + 1))
        for node in ir.walk(tree):
            if isinstance(node, ir.Constant) and isinstance(node.value, str):
                if any(0xD800 <= ord(c) <= 0xDFFF for c in node.value):
                    raise err(node, "lone surrogate in string literal is "
                                    "not supported", hint="surrogate")

    def _package_importer(self, importer_path, importer_dir):
        """The declared tree an importing file belongs to.

        Longest root prefix wins, so a file inside an installed
        package is judged by that package's manifest, not by
        the root project that contains the install tree.  The
        synthetic entry used to check a package file as an
        imported module carries its own one-name allowance.
        None means the importer is in no declared tree (a
        stdlib file, or a file outside the project).
        """
        if importer_path is None and \
                self.package_entry_allowed is not None:
            return {"name": self.package_entry_name or "package",
                    "root": importer_dir,
                    "allowed": set(self.package_entry_allowed),
                    "is_package": True}
        if not self.package_importers:
            return None
        target = os.path.realpath(importer_path or importer_dir
                                  or "")
        best = None
        for importer in self.package_importers:
            root = importer["root"]
            if target == root or target.startswith(
                    root + os.sep):
                if best is None or len(root) > len(best["root"]):
                    best = importer
        return best

    def _resolve_module(self, modname, importer_dir, node,
                        importer_path=None):
        """Local .onx next to the importer first, then the stdlib.

        With a package context, two refusals come first: a
        package file shadowing a stdlib module, and a ghost
        import -- a locked package the importer's own manifest
        does not declare (transitive and sibling packages
        included), however it was locked for someone else.
        """
        candidates = []
        if importer_dir:
            onx_path = os.path.join(importer_dir, modname + ".onx")
            onyx_path = os.path.join(importer_dir, modname + ".onyx")
            if os.path.isfile(onx_path) and os.path.isfile(onyx_path):
                # Both spellings side by side: silently picking one
                # would run a different module than the programmer
                # may be editing.  Reject explicitly.
                raise err(node, f'ambiguous import "{modname}": both '
                                f'{modname}.onx and {modname}.onyx '
                                f'exist next to this file; remove or '
                                f'rename one so the imported module '
                                f'is unambiguous / استيراد غامض '
                                f'"{modname}": الملفان {modname}.onx '
                                f'و{modname}.onyx موجودان معًا؛ شيل '
                                f'أو غيّر اسم واحد منهم')
            candidates.append(onx_path)
            candidates.append(onyx_path)
        stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "stdlib", modname + ".onx")
        candidates.append(stdlib)
        package_entry = self.package_modules.get(modname)
        if self.package_importers or \
                self.package_entry_allowed is not None:
            importer = self._package_importer(importer_path,
                                              importer_dir)
            local_regular = [p for p in candidates[:-1]
                             if _is_regular_file(p)]
            if importer is not None and \
                    importer.get("is_package") and \
                    _is_regular_file(stdlib) and local_regular:
                # Inside a package, a sibling file named after
                # a stdlib module would silently replace it
                # for every import in that directory.
                raise err(
                    node,
                    f'import "{modname}" inside package '
                    f'"{importer["name"]}" shadows the stdlib '
                    f'module "{modname}": a package file named '
                    f"{modname}.onx would silently mean the "
                    f"package file instead of the stdlib; "
                    f"rename the package file / استيراد "
                    f'"{modname}" جوه الحزمة '
                    f'"{importer["name"]}" بيظلّل وحدة المكتبة '
                    f'القياسية "{modname}"؛ ملف حزمة اسمه '
                    f"{modname}.onx كان هيعني ملف الحزمة بصمت "
                    f"بدل المكتبة القياسية؛ غيّر اسم ملف الحزمة",
                    fix_en=f"rename the package's {modname}.onx "
                           f"so import {modname} means the "
                           f"stdlib module",
                    fix_ar=f"غيّر اسم {modname}.onx في الحزمة "
                           f"عشان import {modname} يعني وحدة "
                           f"المكتبة القياسية")
            if package_entry is not None:
                allowed = importer is not None and \
                    modname in importer["allowed"]
                # A package importing its own entry module by
                # name from an internal file is internal, not
                # a ghost (cycles still apply).
                internal_self = importer is not None and \
                    importer.get("is_package") and \
                    importer["name"] == modname and \
                    any(os.path.realpath(p) ==
                        os.path.realpath(package_entry)
                        for p in local_regular)
                ambiguous_local = bool(local_regular) and \
                    os.path.realpath(package_entry) not in [
                        os.path.realpath(p)
                        for p in local_regular]
                if not allowed and not internal_self and \
                        not ambiguous_local:
                    who = f'"{importer["name"]}"' \
                        if importer is not None else "this file"
                    raise err(
                        node,
                        f'undeclared package import '
                        f'"{modname}": {who} does not declare '
                        f'"{modname}" in its onx.toml '
                        f"dependencies, so importing it would "
                        f"be a ghost dependency on a package "
                        f"locked for someone else; declare it "
                        f"explicitly or remove the import / "
                        f'استيراد حزمة غير معلنة "{modname}": '
                        f"{who} مش معلن \"{modname}\" في "
                        f"اعتماديات onx.toml بتاعه، فاستيراده "
                        f"كان هيبقى اعتمادًا شبحيًا على حزمة "
                        f"مقفولة لحد تاني؛ اعلنه صراحة أو شيل "
                        f"الاستيراد",
                        fix_en=f'declare "{modname}" in the '
                               f"importer's onx.toml "
                               f"[dependencies] with an exact "
                               f"version and local path, then "
                               f"run onx pkg lock and onx pkg "
                               f"install",
                        fix_ar=f'اعلن "{modname}" في '
                               f"[dependencies] في onx.toml "
                               f"بتاع المستورد بإصدار دقيق ومسار "
                               f"محلي، وبعدين شغّل onx pkg lock "
                               f"وonx pkg install")
        if package_entry is not None:
            local_exists = any(
                _is_regular_file(p) for p in candidates[:-1])
            if local_exists and os.path.realpath(
                    package_entry) not in [
                    os.path.realpath(p) for p in candidates[:-1]
                    if _is_regular_file(p)]:
                # A local module and a locked package with one
                # name: silently picking either would run code
                # the programmer may not mean.
                raise err(node, f'ambiguous import "{modname}": '
                                f'both a local {modname}.onx and '
                                f'the locked package "{modname}" '
                                f'exist; rename one so the '
                                f'imported module is unambiguous '
                                f'/ استيراد غامض "{modname}": فيه '
                                f'ملف محلي {modname}.onx وحزمة '
                                f'مقفولة "{modname}" معًا؛ غيّر اسم '
                                f'واحد منهم')
            candidates.insert(len(candidates) - 1, package_entry)
        # A candidate that exists but is not a regular file
        # (FIFO, directory, device, broken symlink) is an
        # explicit rejection, never a silent fall-through to
        # the other spelling or the stdlib module of the same
        # name -- and never a blocking open of a pipe.  Local
        # candidates are checked before any is chosen, so a
        # regular helper.onx beside a FIFO helper.onyx is not
        # silently picked either; the stdlib candidate only
        # matters when no local module exists.
        def not_regular(path):
            # Attempted (so a directory check does not recheck
            # the FIFO/broken link as an orphan) and one cause
            # with the walk/read error for the same file.
            self._attempted_module_files.add(path)
            error = err(node, f'module "{modname}" at '
                             f'{_path_slot(path)} '
                             f'is not a regular file (a FIFO, '
                             f'directory, device, or broken '
                             f'link cannot be imported) / '
                             f'الوحدة "{modname}" في '
                             f'{_path_slot(path)} '
                             f'ليست ملفًا عاديًا ولا يمكن '
                             f'استيرادها',
                       fix_en=f"replace it with a regular "
                              f"{modname}.onx file",
                       fix_ar=f"استبدلها بملف {modname}.onx عادي",
                       scrub_paths=[path])
            error._check_unreadable_cause = os.path.realpath(path)
            return error
        local = candidates[:-1]
        for path in local:
            if os.path.lexists(path) \
                    and not _is_regular_file(path):
                raise not_regular(path)
        for path in candidates:
            if _is_regular_file(path):
                real = os.path.realpath(path)
                named = self._module_named_paths.setdefault(real, [])
                if path not in named:
                    named.append(path)
                return real
            if os.path.lexists(path):
                raise not_regular(path)
        package_hint = (
            f' and no locked package named "{modname}" in '
            f'onx.toml' if self.package_modules else '')
        raise err(node, f'cannot find module "{modname}": no {modname}.onx '
                        f'next to this file and no stdlib module with '
                        f'that name{package_hint} / مش لاقي وحدة "{modname}"؛ اعمل ملف '
                        f'{modname}.onx جنب الملف ده أو صلّح الاسم')

    def _cycle_error(self, nodes, importer_node):
        """One import-cycle diagnostic for a directed cycle.

        Basenames only: absolute paths in a diagnostic would
        make JSON output vary by machine/directory (5.0
        determinism).  One cycle is one cause however many
        check entries reach it: entry a reports b -> a -> b
        and entry b reports a -> b -> a for the same directed
        cycle, so the identity is the canonical rotation of
        the cycle's file identities (direction/order kept, so
        a genuinely different cycle over the same files --
        sharing a module included -- still counts separately;
        hardlink/symlink aliases share an identity).  Without
        this a 60-file cycle filled the 50-diagnostic cap
        with rotations of itself and hid real errors.
        """
        cycle = " -> ".join(
            os.path.basename(k) if k != "<main>" else k
            for k in list(nodes) + [nodes[0]])
        # Code and fix explicit: check may construct hundreds
        # of cycle diagnostics (dense graph, many entries),
        # and message classification/fix-family scanning per
        # diagnostic dominated that path.  The fix text is
        # the import family's, exactly as err() selected.
        col = getattr(importer_node, "col_offset", None)
        error = OnyxError(
            f"import cycle detected: {cycle}; break the "
            f"cycle by moving the shared definitions "
            f"into a third module / دورة استيراد؛ انقل "
            f"التعريفات المشتركة لوحدة تالتة",
            getattr(importer_node, "lineno", None),
            col=col + 1 if col is not None else None,
            fix_en=("import one local module by name (import "
                    "tasks, then tasks.name), keep one of "
                    "helper.onx/helper.onyx, and break any "
                    "import cycle"),
            fix_ar=("استورد وحدة محلية واحدة بالاسم (import "
                    "tasks وبعدين tasks.name)، وسيب واحد بس "
                    "من helper.onx/helper.onyx، واكسر أي "
                    "دورة استيراد"),
            code="ONX-E5002",
            file=getattr(importer_node, "_onyx_file_path", None))
        error._check_cycle_cause = self._cycle_cause(nodes)
        # The cycle's member files and each member's own import
        # statement that continues the cycle, for the LSP
        # server: the diagnostic itself is attributed to the
        # canonical closing import, so opening another member
        # of the cycle used to show that member an empty
        # publishDiagnostics while the only copy sat on a
        # sibling the user may not have open.  The server
        # republishes the same diagnostic on the opened
        # member's own import; `onx check` output is unchanged.
        error._check_cycle_nodes = list(nodes)
        error._check_cycle_imports = {}
        for index, node in enumerate(nodes):
            stmt = self._import_edges.get(
                (node, nodes[(index + 1) % len(nodes)]))
            if stmt is not None:
                error._check_cycle_imports[node] = (
                    stmt.lineno,
                    getattr(stmt, "col_offset", 0) + 1)
        return error

    @staticmethod
    def _cycle_cause(nodes):
        identities = [_file_identity(k) for k in nodes]
        return min(tuple(identities[i:] + identities[:i])
                   for i in range(len(identities)))

    def _collect_import_cycles(self, records):
        """Every elementary import cycle, one diagnostic each.

        The DFS back edges recorded during loading name only
        the first cycle through a shared module: a imports b
        and c, both import a, and the a->c->a cycle is no
        back edge of that DFS tree, so it used to merge into
        the a->b->a diagnostic.  Enumerating the loaded
        import graph (Johnson, bounded -- see
        _elementary_cycles) names each elementary cycle
        once, in canonical rotation, at its closing import;
        a cycle already recorded during loading is replaced
        by that canonical form so the shown diagnostic does
        not depend on which entry reached it first.  When
        enumeration hits its bound the diagnostics carry a
        flag so the truncation count is declared a lower
        bound, never an exact total it is not.
        """
        nodes = sorted(records, key=lambda k: (
            os.path.basename(k) if k != "<main>" else k, k))
        adjacency = {node: [] for node in nodes}
        for (src, dst) in self._import_edges:
            if src in adjacency and dst in adjacency:
                adjacency[src].append(dst)
        for node in nodes:
            adjacency[node].sort(key=lambda k: (
                os.path.basename(k) if k != "<main>" else k, k))
        cycles, truncated = _elementary_cycles(
            nodes, adjacency, CHECK_CYCLE_ENUMERATION_LIMIT)
        for cycle_nodes in cycles:
            importer = self._import_edges[
                (cycle_nodes[-1], cycle_nodes[0])]
            error = self._cycle_error(cycle_nodes, importer)
            self._cycle_errors[error._check_cycle_cause] = error
        if truncated:
            for cause, (detected, importer) in \
                    self._cycle_detections.items():
                if cause not in self._cycle_errors:
                    self._cycle_errors[cause] = \
                        self._cycle_error(detected, importer)
        for error in self._cycle_errors.values():
            if truncated:
                error._check_cycle_enumeration_truncated = True
            self._collect_error(error)

    def _load_modules(self):
        """Resolve imports recursively and merge into one tree.

        Imported definitions are renamed ``module__name``; qualified
        use ``module.name`` and ``from module import name`` both map
        to that internal name.  Import cycles are rejected with the
        chain.  An imported module may only contain definitions
        (def/struct/enum/test/import) -- no top-level code runs on
        import, so importing never has a hidden side effect.
        """
        records = {}   # canonical path or "<main>" -> record
        order = []     # records in dependency order (imports first)

        def own_names(tree, modname, is_main):
            own, nodes = {}, {}
            for stmt in tree.body:
                if isinstance(stmt, ir.FunctionDef) and \
                        not stmt.name.startswith("__onyx_test_"):
                    kind = "function"
                elif isinstance(stmt, ir.StructDef):
                    kind = "struct"
                elif isinstance(stmt, ir.EnumDef):
                    kind = "enum"
                else:
                    continue
                if stmt.name in own:
                    raise err(stmt, f'duplicate {kind} "{stmt.name}"'
                                    + ("" if is_main else
                                       f' in module "{modname}"'))
                own[stmt.name] = kind
                nodes[stmt.name] = stmt
            return own, nodes

        def load(modname, path, importer_node, chain):
            key = path or "<main>"
            if key in chain:
                nodes = chain[chain.index(key):]
                if not self.collect_errors:
                    raise self._cycle_error(nodes, importer_node)
                # Check mode: record this cycle and keep
                # loading the other imports, so a second
                # cycle sharing a module with this one (and
                # independent errors behind it) is not hidden
                # by the first back edge the DFS happens to
                # hit.  The in-progress record is the target:
                # its own names are already known, and after
                # the load every elementary cycle in the
                # import graph is enumerated (see
                # _collect_import_cycles), so cycles no DFS
                # back edge names (a chord cycle) count too.
                # The diagnostic itself is materialized only
                # then (or on an escaping structural error):
                # constructing it per back edge doubled the
                # diagnostic cost of a cyclic project.
                self._cycle_detections.setdefault(
                    self._cycle_cause(nodes),
                    (list(nodes), importer_node))
                return records[key]
            if key in records:
                return records[key]
            if len(chain) > 500:
                # Explicit cap instead of a RecursionError crash
                # on an absurd import chain (module loading is
                # recursive; type checks below are iterative).
                raise err(importer_node,
                          f'import chain is too deep (over 500 '
                          f'modules) at "{modname}"; flatten the '
                          f'chain by importing shared definitions '
                          f'directly / سلسلة الاستيراد عميقة '
                          f'زيادة (أكتر من 500 وحدة) عند '
                          f'"{modname}"؛ قصّرها باستيراد '
                          f'التعريفات المشتركة مباشرة',
                          fix_en="import the shared module "
                                 "directly instead of through a "
                                 "long chain",
                          fix_ar="استورد الوحدة المشتركة مباشرة "
                                 "بدل سلسلة طويلة")
            if path is None:
                tree, test_names, mod_dir = self.tree, self.test_names, \
                    self.base_dir
                is_main = True
            else:
                # Recorded before the read: an unreadable or
                # unparseable helper was still reached through
                # this import (see _attempted_module_files).
                self._attempted_module_files.add(path)
                source = self.source_overrides.get(
                    os.path.realpath(path))
                if source is None:
                    source = read_source(path)
                # surrogatepass: an open-document override can
                # carry a lone surrogate (JSON \ud800 from an
                # editor paste) that strict UTF-8 cannot encode.
                # The hash is only an identity for the snapshot
                # check; the lex/parse below reports the
                # surrogate exactly as it does in the entry
                # document (ignored in a comment, ONX-E0004 in
                # a string or as a stray character) instead of
                # escaping as a UnicodeEncodeError that the LSP
                # layer had to report as internal ONX-E9001.
                self._module_files[path] = hashlib.sha256(
                    source.encode("utf-8", "surrogatepass")
                ).hexdigest()
                try:
                    _src, ui = extract_ui(source)
                except OnyxError as e:
                    # extract_ui rejects a raw NUL / doubled BOM
                    # (and reports ui-block syntax) before the
                    # lexer runs, with no file attached: a
                    # file-less diagnostic means "the entry
                    # file" downstream, so a helper's NUL used
                    # to publish on the importer at the helper's
                    # line/column.  Tag the module file here,
                    # before any lexing of its text.  The
                    # has-a-ui-block rejection below is not
                    # tagged: it is attributed to the import
                    # statement in the importer, as before.
                    if e.diagnostic.file is None:
                        e.diagnostic.file = path
                    raise
                if ui is not None:
                    raise err(importer_node,
                              f'module "{modname}" has a ui block; '
                              f'imported modules cannot contain ui',
                              hint="ui")
                try:
                    tree, test_names = ir.parse_module(source)
                except ir.FrontendSyntaxError as e:
                    raise OnyxError(
                        f'syntax error in module "{modname}" '
                        f'({os.path.basename(path)}): {e.message}',
                        e.line, col=e.col, fix_en=e.fix_en,
                        fix_ar=e.fix_ar, code=e.diagnostic.code,
                        file=path)
                except (RecursionError, MemoryError):
                    fix_en, fix_ar = _fix_for_ui_message(
                        "nested too deeply")
                    raise OnyxError(
                        f'expression is nested too deeply in '
                        f'module "{modname}"', 1, col=1,
                        fix_en=fix_en, fix_ar=fix_ar, file=path)
                # Stamp every imported node with its file before
                # _check_tree_shape, so its depth / lone-
                # surrogate errors name this module too (a bare
                # line number in an imported/stdlib module is
                # indistinguishable from the main file's line,
                # and a file-less diagnostic publishes on the
                # entry file).  Copy report sites read the same
                # stamp.
                for _node in ir.walk(tree):
                    _node._onyx_file_path = path
                self._check_tree_shape(tree)
                mod_dir = os.path.dirname(path)
                is_main = False
                for stmt in tree.body:
                    if not isinstance(stmt, (ir.FunctionDef, ir.StructDef,
                                             ir.EnumDef, ir.Import,
                                             ir.ImportFrom)):
                        raise err(stmt, f'module "{modname}" may only '
                                        f'contain def/struct/enum/test/'
                                        f'import at the top level; '
                                        f'importing must not run code '
                                        f'-- move this into a function')
                # A package is a library of imported modules:
                # a def main (or a main.onx) inside it is an
                # entry point that importing would silently
                # ignore or silently adopt, so it is refused
                # wherever the module is reached from -- at
                # lock/install through the imported-module
                # check, and again at build.
                owner = self._package_importer(path, mod_dir)
                if owner is not None and owner.get("is_package"):
                    if os.path.basename(path) == "main.onx":
                        raise err(
                            importer_node,
                            f'module "{modname}" is a main '
                            f'module inside package '
                            f'"{owner["name"]}"; '
                            f"a package has no main entry of "
                            f"its own -- rename the module / "
                            f'الوحدة "{modname}" هي main.onx جوه '
                            f'الحزمة "{owner["name"]}"؛ الحزمة '
                            f"ملهاش مدخل main خاص بيها — غيّر "
                            f"اسم الوحدة",
                            fix_en="rename main.onx to the "
                                   "module's real name",
                            fix_ar="غيّر main.onx لاسم الوحدة "
                                   "الحقيقي")
                    for stmt in tree.body:
                        if isinstance(stmt, ir.FunctionDef) and \
                                stmt.name == "main":
                            raise err(
                                stmt,
                                f'package module "{modname}" '
                                f"cannot define main: a package "
                                f"is imported, never run as an "
                                f"entry, so its main would be "
                                f"silently ignored or silently "
                                f"adopted as the program's / "
                                f'وحدة الحزمة "{modname}" ما '
                                f"تقدرش تعرّف main: الحزمة "
                                f"بتستورد ومش بتشتغل كمدخل أبدًا، "
                                f"فـmain بتاعها كان هيتجاهل بصمت "
                                f"أو يبقى main البرنامج بصمت",
                                fix_en="rename the function; "
                                       "the importing program "
                                       "owns main",
                                fix_ar="غيّر اسم الدالة؛ البرنامج "
                                       "المستورد هو صاحب main")
            own, own_nodes = own_names(tree, modname, is_main)
            record = {"key": key, "modname": modname, "tree": tree,
                      "test_names": test_names, "dir": mod_dir,
                      "is_main": is_main, "own": own,
                      "own_nodes": own_nodes,
                      "from_map": {}, "alias_map": {}, "prefix": ""}
            records[key] = record
            # Resolve this module's imports (recursively) before
            # renaming anything, so cycles surface with their chain.
            for stmt in tree.body:
                if isinstance(stmt, ir.Import):
                    for a in stmt.names:
                        if "." in a.name:
                            raise err(stmt, "dotted imports are not "
                                            "supported; import one "
                                            "local module: import tasks")
                        if _is_reserved(a.name):
                            raise err(stmt, f'"{a.name}" is a reserved '
                                            f'name in ONYX and cannot '
                                            f'be a module name')
                        target_path = self._resolve_module(
                            a.name, mod_dir, stmt,
                            importer_path=None if key == "<main>"
                            else key)
                        self._import_edges.setdefault(
                            (key, target_path), stmt)
                        target = load(a.name, target_path, stmt,
                                      chain + [key])
                        local = a.asname or a.name
                        self._claim_import_name(record, local, stmt)
                        record["alias_map"][local] = target
                elif isinstance(stmt, ir.ImportFrom):
                    if stmt.level or not stmt.module or \
                            "." in stmt.module:
                        raise err(stmt, "only plain local imports are "
                                        "supported: from tasks import "
                                        "add_task (no dots, no "
                                        "relative imports)")
                    if _is_reserved(stmt.module):
                        raise err(stmt, f'"{stmt.module}" is a reserved '
                                        f'name in ONYX and cannot be '
                                        f'a module name')
                    target_path = self._resolve_module(
                        stmt.module, mod_dir, stmt,
                        importer_path=None if key == "<main>"
                        else key)
                    self._import_edges.setdefault(
                        (key, target_path), stmt)
                    target = load(stmt.module, target_path, stmt,
                                  chain + [key])
                    for a in stmt.names:
                        if a.name == "*":
                            raise err(stmt, "from module import * is "
                                            "not supported; name what "
                                            "you import so every name "
                                            "has a visible origin")
                        if a.name not in target["own"]:
                            known = ", ".join(sorted(target["own"])) \
                                or "(nothing)"
                            raise err(stmt, f'module "{stmt.module}" '
                                            f'has no "{a.name}"; it '
                                            f'defines: {known}')
                        local = a.asname or a.name
                        self._claim_import_name(record, local, stmt)
                        record["from_map"][local] = (target, a.name)
            order.append(record)
            return record

        main_record = load("<main>", None, None, [])
        if self.collect_errors:
            self._collect_import_cycles(records)
            if self._cycle_errors:
                # Structural stop, after every elementary
                # cycle is collected: the collected list
                # rides on this error (see _attach_collected)
                # so no cycle hides behind another, while
                # body errors behind a cycle stay behind it
                # until it is fixed, as with syntax.
                raise next(iter(self._cycle_errors.values()))
        # Prefixes: main keeps plain names; imported definitions are
        # module__name (a counter disambiguates same-named modules
        # from different directories).
        used_prefixes = set()
        for record in order:
            if record["is_main"]:
                record["prefix"] = ""
            else:
                base = record["modname"]
                prefix = base + "__"
                n = 2
                while prefix in used_prefixes:
                    prefix = f"{base}{n}__"
                    n += 1
                used_prefixes.add(prefix)
                record["prefix"] = prefix
                for name in record["own"]:
                    self.imported_names.add(prefix + name)
                self.reserved_local_names.update(
                    record["alias_map"])
            # Record how each definition was written, before
            # renaming erases it: module.Name for an imported
            # definition, the plain name (with any "__" the
            # programmer wrote) for a local one.  Two different
            # source names can mangle to one internal name --
            # a local x__y and an imported x.y both become
            # x__y -- and that clash is an explicit error
            # naming both as written, never one silently
            # standing in for the other.
            for name in record["own"]:
                internal = record["prefix"] + name
                display = name if record["is_main"] else \
                    f'{record["modname"]}.{name}'
                existing = self.display_names.get(internal)
                if existing is not None and existing != display:
                    raise err(
                        record["own_nodes"][name],
                        f'duplicate definition: "{display}" and '
                        f'"{existing}" resolve to the same '
                        f'internal name; rename one of them')
                self.display_names[internal] = display
        self.reserved_local_names.update(main_record["alias_map"])
        self.has_imports = len(order) > 1
        for record in order:
            self._rename_module(record)
        # Merge: imported definitions first, then the main body with
        # its import statements removed.  Tests from every module run
        # mandatorily, reindexed into one sequence.
        merged = []
        new_test_names = []
        for record in order:
            test_index = {}
            for old_i, (tname, tline) in enumerate(record["test_names"]):
                display = tname if record["is_main"] else \
                    f'{record["modname"]}: {tname}'
                test_index[old_i] = len(new_test_names)
                new_test_names.append((display, tline))
            for stmt in record["tree"].body:
                if isinstance(stmt, (ir.Import, ir.ImportFrom)):
                    continue
                if isinstance(stmt, ir.FunctionDef) and \
                        stmt.name.startswith("__onyx_test_"):
                    old_i = int(stmt.name[len("__onyx_test_"):])
                    stmt.name = f"__onyx_test_{test_index[old_i]}"
                merged.append(stmt)
        self.tree.body = merged
        self.test_names = new_test_names

    def _claim_import_name(self, record, local, stmt):
        if _is_reserved(local):
            raise err(stmt, f'"{local}" is a reserved name in ONYX')
        if local in record["own"]:
            raise err(stmt, f'imported name "{local}" clashes with a '
                            f'definition in this file; rename one of '
                            f'them or use import ... as ...')
        if local in record["from_map"] or local in record["alias_map"]:
            raise err(stmt, f'"{local}" is imported twice; keep one '
                            f'import or alias one with as')

    def _reject_shadowing(self, record):
        """Reject a parameter/local that shadows an imported name,
        an imported module, or a definition in the same file.

        Renaming below rewrites every Name that matches an imported
        or own definition, without regard to local scope: a
        parameter called ``qty`` after ``from helper import qty``
        made ``qty()`` silently call the imported function instead
        of the parameter, and a parameter called ``helper`` after
        ``import helper`` made ``helper.qty()`` silently call the
        module function instead of touching the parameter (its
        type annotation ``helper.Item`` still meant the module).
        Shadowing is therefore an explicit error with a fix, never
        a silent resolution to the other meaning.  Struct field
        names, enum variants, keyword-argument names and attribute
        names are not variables and are not rejected.
        """
        shadowed = {}
        kind_ar = {"function": "دالة", "struct": "struct",
                   "enum": "enum"}
        for name, kind in record["own"].items():
            shadowed[name] = (
                f'the {kind} "{name}" defined in this file',
                f'الـ{kind_ar[kind]} "{name}" في الملف ده',
                None)
        for local, (target, orig) in record["from_map"].items():
            modname = target["modname"]
            origin = (f' (originally "{orig}")' if orig != local
                      else "")
            shadowed[local] = (
                f'the imported name "{local}" from module '
                f'"{modname}"{origin}',
                f'الاسم المستورد "{local}" من وحدة "{modname}"',
                (f"rename it, or alias the import: "
                 f"from {modname} import {orig} as {orig}_value",
                 f"غيّر اسمه، أو سمِّ الاستيراد باسم تاني: "
                 f"from {modname} import {orig} as {orig}_value"))
        for local, target in record["alias_map"].items():
            modname = target["modname"]
            origin = (f' (module "{modname}")' if modname != local
                      else "")
            shadowed[local] = (
                f'the imported module "{local}"{origin}',
                f'الوحدة المستوردة "{local}"',
                (f"rename it, or alias the import: "
                 f"import {modname} as {modname}_module",
                 f"غيّر اسمه، أو سمِّ الاستيراد باسم تاني: "
                 f"import {modname} as {modname}_module"))
        if not shadowed:
            return

        def target_names(target):
            out, stack = [], [target]
            while stack:
                node = stack.pop()
                if isinstance(node, ir.Name):
                    out.append((node.id, node))
                elif isinstance(node, (ir.Tuple, ir.List)):
                    stack.extend(reversed(node.elts))
                elif isinstance(node, ir.Starred):
                    stack.append(node.value)
            return out

        def pattern_names(pattern):
            if isinstance(pattern, ir.Tuple):
                out = []
                for part in pattern.elts:
                    out.extend(pattern_names(part))
                return out
            if isinstance(pattern, ir.Name) and pattern.id != "_":
                return [(pattern.id, pattern)]
            if isinstance(pattern, ir.Call) and pattern.args \
                    and isinstance(pattern.args[0], ir.Name) \
                    and pattern.args[0].id != "_":
                return [(pattern.args[0].id, pattern.args[0])]
            return []

        def check(bindings, kind_en, kind_ar):
            for name, node in bindings:
                if name not in shadowed:
                    continue
                desc_en, desc_ar, fix = shadowed[name]
                if fix is None:
                    fix = (f"rename the {kind_en} to a name that "
                           f"is not already defined or imported "
                           f"in this file",
                           "غيّر اسمه لاسم مش معرّف ولا مستورد "
                           "في الملف ده")
                raise err(
                    node,
                    f'{kind_en} "{name}" shadows {desc_en}; the '
                    f'name would silently resolve to the other '
                    f'meaning instead of the {kind_en} / '
                    f'{kind_ar} "{name}" يظلّل {desc_ar}؛ الاسم '
                    f'كان هيتحل بصمت للمعنى التاني بدل '
                    f'{kind_ar}',
                    fix_en=fix[0], fix_ar=fix[1])

        stack = list(reversed(record["tree"].body))
        while stack:
            node = stack.pop()
            if isinstance(node, (ir.StructDef, ir.EnumDef,
                                 ir.Import, ir.ImportFrom)):
                continue
            if isinstance(node, (ir.FunctionDef,
                                 ir.AsyncFunctionDef, ir.Lambda)):
                args = node.args
                params = list(args.posonlyargs or []) \
                    + list(args.args or []) \
                    + list(args.kwonlyargs or [])
                for extra in (args.vararg, args.kwarg):
                    if extra is not None:
                        params.append(extra)
                check([(a.arg[len("__onyx_mut_"):]
                         if a.arg.startswith("__onyx_mut_")
                         else a.arg, a) for a in params],
                      "parameter", "الوسيط")
            elif isinstance(node, ir.Assign):
                for target in node.targets:
                    check(target_names(target),
                          "local variable", "المتغير المحلي")
            elif isinstance(node, (ir.AnnAssign, ir.AugAssign,
                                   ir.NamedExpr)):
                check(target_names(node.target),
                      "local variable", "المتغير المحلي")
            elif isinstance(node, ir.For):
                check(target_names(node.target),
                      "loop variable", "متغير الحلقة")
            elif isinstance(node, ir.MatchCase):
                check(pattern_names(node.pattern),
                      "match variable", "متغير الـmatch")
            elif isinstance(node, ir.Delete):
                for target in node.targets:
                    check(target_names(target),
                          "local variable", "المتغير المحلي")
            elif isinstance(node, ir.comprehension):
                check(target_names(node.target),
                      "loop variable", "متغير الحلقة")
            elif isinstance(node, ir.withitem) \
                    and node.optional_vars is not None:
                check(target_names(node.optional_vars),
                      "local variable", "المتغير المحلي")
            elif isinstance(node, ir.ExceptHandler) and node.name:
                check([(node.name, node)],
                      "local variable", "المتغير المحلي")
            elif isinstance(node, (ir.Global, ir.Nonlocal)):
                check([(name, node) for name in node.names],
                      "local variable", "المتغير المحلي")
            children = [child for child in ir.iter_child_nodes(node)
                        if not isinstance(child, ir._Op)]
            stack.extend(reversed(children))

    def _rename_module(self, record):
        prefix = record["prefix"]
        rename = {name: prefix + name for name in record["own"]}
        for local, (target, orig) in record["from_map"].items():
            rename[local] = target["prefix"] + orig
        alias_map = record["alias_map"]
        self._reject_shadowing(record)

        def internal(target, orig):
            return target["prefix"] + orig

        def stamp(node):
            # Stamp the name the programmer wrote, for
            # diagnostics: an imported definition's internal
            # module__name must never leak into a message
            # (helper.Item, not helper__Item), and a name
            # containing "__" stays exactly as written, local
            # (x__y) or imported (helper.x__y).  The original
            # (unqualified) name is stamped too: reserved-name
            # checks judge it, not the mangled form, whose last
            # "__" segment is not the name (x__result is not
            # the reserved name result).
            node._onyx_original_name = node.name
            node._onyx_display_name = (
                node.name if record["is_main"] else
                f'{record["modname"]}.{node.name}')

        def visit(node):
            if isinstance(node, ir.StructDef):
                stamp(node)
                node.name = rename.get(node.name, node.name)
                for stmt in node.body:
                    if isinstance(stmt, ir.AnnAssign):
                        if stmt.annotation is not None:
                            stmt.annotation = visit(stmt.annotation)
                        if stmt.value is not None:
                            stmt.value = visit(stmt.value)
                    else:
                        visit(stmt)
                return node
            if isinstance(node, ir.EnumDef):
                stamp(node)
                node.name = rename.get(node.name, node.name)
                return node
            if isinstance(node, ir.FunctionDef):
                if not node.name.startswith("__onyx_test_"):
                    if record["is_main"] or \
                            node.name in record["own"]:
                        stamp(node)
                    node.name = rename.get(node.name, node.name)
                for a in node.args.args:
                    if a.annotation is not None:
                        a.annotation = visit(a.annotation)
                if node.returns is not None:
                    node.returns = visit(node.returns)
                node.body = [visit(s) for s in node.body]
                return node
            if isinstance(node, ir.Attribute):
                # module.name  /  module.Enum.variant
                if isinstance(node.value, ir.Name) and \
                        node.value.id in alias_map:
                    target = alias_map[node.value.id]
                    if node.attr not in target["own"]:
                        known = ", ".join(sorted(target["own"])) \
                            or "(nothing)"
                        raise err(node, f'module '
                                        f'"{target["modname"]}" has '
                                        f'no "{node.attr}"; it '
                                        f'defines: {known}')
                    # Position at the module name, where the
                    # qualified name starts (helper.f), not at
                    # the attribute name alone.
                    return ir.Name(id=internal(target, node.attr),
                                   ctx=ir.Load(),
                                   lineno=node.lineno,
                                   col_offset=node.value.col_offset)
                if isinstance(node.value, ir.Attribute) and \
                        isinstance(node.value.value, ir.Name) and \
                        node.value.value.id in alias_map:
                    target = alias_map[node.value.value.id]
                    enum_name = node.value.attr
                    if target["own"].get(enum_name) != "enum":
                        raise err(node, f'"{target["modname"]}.'
                                        f'{enum_name}" is not an enum, '
                                        f'so .{node.attr} is not a '
                                        f'variant access')
                    return ir.Attribute(
                        value=ir.Name(
                            id=internal(target, enum_name),
                            ctx=ir.Load(), lineno=node.lineno,
                            col_offset=node.value.value.col_offset),
                        attr=node.attr, ctx=ir.Load(),
                        lineno=node.lineno,
                        col_offset=node.col_offset)
                node.value = visit(node.value)
                return node
            if isinstance(node, ir.Name):
                if node.id in rename:
                    node.id = rename[node.id]
                elif node.id in alias_map:
                    raise err(node, f'module "{node.id}" cannot be '
                                    f'used as a value; use '
                                    f'{node.id}.<name> for its '
                                    f'definitions')
                return node
            for field in node._fields:
                value = getattr(node, field, None)
                if isinstance(value, ir.Node) and \
                        not isinstance(value, ir._Op):
                    setattr(node, field, visit(value))
                elif isinstance(value, list):
                    setattr(node, field, [
                        visit(item) if isinstance(item, ir.Node) and
                        not isinstance(item, ir._Op) else item
                        for item in value])
            return node

        record["tree"].body = [visit(stmt) for stmt in
                               record["tree"].body
                               if not isinstance(stmt, (ir.Import,
                                                        ir.ImportFrom))]

    def _check_ui_scope(self):
        if self.ui is None:
            return
        new_builtins = {"ok", "err", "input", "args", "read_file",
                        "write_file", "append_file", "file_exists",
                        "parse_int", "parse_float", "exit",
                        "checked_add", "checked_sub", "checked_mul",
                        "checked_div",
                        "is_ok", "is_err", "ok_or"}
        problem = None
        problem_node = self.tree.body[0] if self.tree.body else self.tree
        if self.has_imports:
            problem = "import"
        elif self.structs or self.enums:
            problem = "struct/enum"
        else:
            for node in ir.walk(self.tree):
                if isinstance(node, ir.Propagate):
                    problem = "expr?"
                    problem_node = node
                    break
                if isinstance(node, (ir.Match, ir.Dict)):
                    problem = type(node).__name__.lower()
                    problem_node = node
                    break
                if isinstance(node, ir.Call) and \
                        isinstance(node.func, ir.Name) and \
                        node.func.id in new_builtins:
                    problem = node.func.id
                    problem_node = node
                    break
                # A dict/result type in any signature or annotation
                # is milestone 3 even when the function is never
                # called: the generated JavaScript has no such
                # type, so an unused dict/result signature must be
                # rejected explicitly, not silently dropped.
                annotations = []
                if isinstance(node, ir.FunctionDef):
                    annotations = [a.annotation for a in node.args.args]
                    annotations.append(node.returns)
                elif isinstance(node, ir.AnnAssign):
                    annotations = [node.annotation]
                for annotation in annotations:
                    if annotation is None:
                        continue
                    for sub in ir.walk(annotation):
                        if isinstance(sub, ir.Name) and \
                                sub.id in ("dict", "result"):
                            problem = sub.id
                            problem_node = node
                            break
                    if problem:
                        break
                if problem:
                    break
        if problem:
            raise err(problem_node,
                      f'"{problem}" is not supported in a file with a '
                      f'ui block yet (the generated JavaScript does '
                      f'not implement milestone 3); put this logic in '
                      f'a non-ui program / "{problem}" مش مدعوم في '
                      f'ملف فيه ui لسه؛ انقل المنطق ده لبرنامج من '
                      f'غير واجهة', hint="ui")

    # -- collection ---------------------------------------------------------
    def _check_transitive_calls(self):
        # A top-level call must not reach a function defined later.
        calls_of = {}
        for name, sig in self.functions.items():
            calls_of[name] = {n.func.id for n in ir.walk(sig.node)
                              if isinstance(n, ir.Call)
                              and isinstance(n.func, ir.Name)
                              and n.func.id in self.functions}
        for stmt in self.tree.body:
            if isinstance(stmt, ir.FunctionDef):
                continue
            direct = {n.func.id for n in ir.walk(stmt)
                      if isinstance(n, ir.Call)
                      and isinstance(n.func, ir.Name)
                      and n.func.id in self.functions}
            seen, stack = set(), list(direct)
            while stack:
                name = stack.pop()
                if name in seen:
                    continue
                seen.add(name)
                if name not in self.imported_names and \
                        self.functions[name].node.lineno > stmt.lineno:
                    raise err(stmt, f'"{self._display_name(name)}" is called before it is defined; '
                                    f'move its def above this line')
                stack.extend(calls_of.get(name, ()))

    def _check_exit_in_tests(self):
        """exit() must never end the embedded-test runner early.

        Layer 1 of the exit-in-test fix (layer 2 is the counting
        runner in run_embedded_tests): an exit() written directly
        in a test block, or in a function reachable only from
        tests, is a compile error -- exit(0) in the first test
        used to kill the runner with success, so a failing test
        after it never ran and the program still built.  A
        function also reachable from the program itself (main,
        top-level code) may contain exit(): it is program code,
        and if a test actually takes that exit the counting
        runner fails the build because the test never completes.
        Dead functions (reachable from neither) are untouched.
        UI files reject exit() anywhere already (_check_ui_scope).
        A bare return inside a test is rejected for the same
        reason: it would silently skip the asserts after it in
        that test.  A test ends by falling off its end.
        """
        if not self.test_nodes:
            return

        def is_exit_call(node):
            return (isinstance(node, ir.Call)
                    and isinstance(node.func, ir.Name)
                    and node.func.id == "exit")

        def calls_in(node):
            return {n.func.id for n in ir.walk(node)
                    if isinstance(n, ir.Call)
                    and isinstance(n.func, ir.Name)
                    and n.func.id in self.functions}

        calls_of = {name: calls_in(sig.node)
                    for name, sig in self.functions.items()}

        def closure(roots):
            seen, stack = set(), list(roots)
            while stack:
                name = stack.pop()
                if name in seen or name not in self.functions:
                    continue
                seen.add(name)
                stack.extend(calls_of.get(name, ()))
            return seen

        program_roots = set()
        for stmt in self.top_stmts:
            program_roots |= calls_in(stmt)
        if "main" in self.functions:
            program_roots.add("main")
        program_reachable = closure(program_roots)
        test_roots = set()
        for node in self.test_nodes.values():
            test_roots |= calls_in(node)
        test_only = closure(test_roots) - program_reachable

        fix_en = ("remove the exit() from the test; assert the "
                  "condition instead, or move the exit() into "
                  "program code that main/top-level also calls")
        fix_ar = ("شيل exit() من الاختبار؛ استعمل assert على "
                  "الشرط بدلها، أو انقل exit() لكود برنامج "
                  "بيستدعيه main أو الكود الأعلى كمان")
        for i, (tname, _line) in enumerate(self.test_names):
            node = self.test_nodes[f"__onyx_test_{i}"]
            # Escaped: a test name is arbitrary text, and a raw
            # quote in it would end the quoted span early and
            # let a " / " + Arabic inside the name pose as the
            # bilingual separator (see diagnostics.quote_literal).
            quoted = diagnostics.quote_literal(tname)
            for sub in ir.walk(node):
                if isinstance(sub, ir.Return):
                    raise err(
                        sub,
                        f'return is not allowed inside embedded '
                        f'test {quoted}: returning early would '
                        f'silently skip the asserts after it; a '
                        f'test ends by falling off its end / '
                        f'return ممنوعة جوّه الاختبار المدمج '
                        f'{quoted}: الرجوع المبكر هيتخطى '
                        f'الـasserts اللي بعده بصمت؛ الاختبار '
                        f'بينتهي بوصوله لآخره',
                        fix_en="remove the return; guard the "
                               "remaining asserts with if instead",
                        fix_ar="شيل return؛ واحرس باقي الـasserts "
                               "بـif بدلها")
                if is_exit_call(sub):
                    raise err(
                        sub,
                        f'exit() is not allowed inside embedded '
                        f'test {quoted}: exiting the test runner '
                        f'early would skip the remaining '
                        f'mandatory tests silently, so no test '
                        f'may end the process / exit() ممنوعة '
                        f'جوّه الاختبار المدمج {quoted}: الخروج '
                        f'المبكر من مشغّل الاختبارات هيتخطى باقي '
                        f'الاختبارات الإجبارية بصمت، فمفيش اختبار '
                        f'ينهي العملية',
                        fix_en=fix_en, fix_ar=fix_ar)
        for name, sig in self.functions.items():
            if name not in test_only:
                continue
            for sub in ir.walk(sig.node):
                if is_exit_call(sub):
                    display = self._display_name(name)
                    raise err(
                        sub,
                        f'exit() in function "{display}" is not '
                        f'allowed here: "{display}" is only '
                        f'called from embedded tests, so this '
                        f'exit() would end the test runner early '
                        f'and skip the remaining mandatory tests '
                        f'silently / exit() في الدالة '
                        f'"{display}" ممنوعة هنا: الدالة دي '
                        f'بتتستدعى من الاختبارات المدمجة بس، '
                        f'فالخروج ده هينهي مشغّل الاختبارات بدري '
                        f'ويتخطى باقي الاختبارات الإجبارية بصمت',
                        fix_en=fix_en, fix_ar=fix_ar)

    def _check_propagate_in_contracts(self):
        # expr? in a contract must be rejected before the verifier
        # runs: a contract like `ensures True or r? == 1` could
        # otherwise be proven without the ? ever being generated,
        # and the rejection would vanish with the runtime check.
        # In check mode the diagnostic is collected and the bodies
        # still check; in build it raises here.
        for sig in self.functions.values():
            for stmt in sig.node.body:
                if self._is_docstring(stmt):
                    continue
                if not self._contract_kind(stmt):
                    break
                for sub in ir.walk(stmt):
                    if isinstance(sub, ir.Propagate):
                        self._collect_or_raise(err(
                            sub,
                            "error propagation with ? is not allowed "
                            "in a contract (requires/ensures); a "
                            "contract is a bool condition, so use "
                            "is_ok(r) / is_err(r) / "
                            "ok_or(r, fallback) there / علامة ? مش "
                            "مسموحة في العقد؛ استعمل "
                            "is_ok/is_err/ok_or هناك",
                            fix_en="use is_ok(r) / is_err(r) / "
                                   "ok_or(r, fallback) in the contract",
                            fix_ar="استعمل is_ok/is_err/ok_or "
                                   "في العقد"))
                        break

    def _check_param_function_names(self):
        for sig in self.functions.values():
            for pname, _t, _m in sig.params:
                if pname in self.functions or pname in self.structs or \
                        pname in self.enums:
                    raise err(sig.node, f'parameter "{pname}" has the same name '
                                        f'as a function, struct, enum or '
                                        f'imported module; rename it')

    def _collect(self):
        # Structs/enums first: annotations anywhere may name them,
        # whatever the definition order in the file.
        for stmt in self.tree.body:
            if isinstance(stmt, ir.StructDef):
                if _is_reserved(getattr(stmt, "_onyx_original_name",
                                        stmt.name)):
                    raise err(stmt, f'"{self._display_name(stmt.name)}" '
                                    f'is a reserved name in ONYX')
                if stmt.name in self.structs or stmt.name in self.enums:
                    raise err(stmt, f'duplicate type '
                                    f'"{self._display_name(stmt.name)}"')
                self.structs[stmt.name] = {"fields": None, "node": stmt}
            elif isinstance(stmt, ir.EnumDef):
                if _is_reserved(getattr(stmt, "_onyx_original_name",
                                        stmt.name)):
                    raise err(stmt, f'"{self._display_name(stmt.name)}" '
                                    f'is a reserved name in ONYX')
                if stmt.name in self.structs or stmt.name in self.enums:
                    raise err(stmt, f'duplicate type '
                                    f'"{self._display_name(stmt.name)}"')
                self.enums[stmt.name] = {"variants": None, "node": stmt}
        for name, info in self.structs.items():
            stmt = info["node"]
            fields, seen = [], set()
            for fstmt in stmt.body:
                if not (isinstance(fstmt, ir.AnnAssign)
                        and isinstance(fstmt.target, ir.Name)
                        and fstmt.value is None
                        and fstmt.annotation is not None):
                    raise err(fstmt, "a struct body is one field per "
                                     "line:  title: str  (no values, "
                                     "no methods in milestone 3) / "
                                     "جسم الـstruct حقل في كل سطر: "
                                     "title: str")
                fname = fstmt.target.id
                if _is_reserved(fname):
                    raise err(fstmt, f'field "{fname}" is a reserved '
                                     f'name in ONYX; rename it')
                if fname in seen:
                    raise err(fstmt, f'duplicate field "{fname}" in '
                                     f'struct "{self._display_name(name)}"')
                seen.add(fname)
                ftype = self._annotation(fstmt.annotation, fstmt)
                if ftype is None or ftype == "void":
                    raise err(fstmt, f'field "{fname}" needs a real type')
                if _is_result(ftype):
                    # A result in a struct field would drop the
                    # must-handle obligation (decision 5): nobody
                    # is forced to match a field.  Reject in this
                    # stage with the alternative.
                    raise err(fstmt, f'field "{fname}" cannot be a '
                                     f'{disp_type(ftype)}: a result '
                                     f'cannot be stored in a struct '
                                     f'field in this stage, because '
                                     f'the must-handle obligation '
                                     f'would be dropped; match it '
                                     f'first and store the ok value '
                                     f'or the err message / حقل '
                                     f'"{fname}" لا يكون result؛ '
                                     f'عالِجه بـmatch الأول وخزّن '
                                     f'قيمة ok أو رسالة err')
                fields.append((fname, ftype))
            if not fields:
                raise err(stmt, f'struct "{self._display_name(name)}" '
                                f'needs at least one field')
            info["fields"] = fields
        for name, info in self.enums.items():
            stmt = info["node"]
            variants, seen = [], set()
            for vstmt in stmt.body:
                if not (isinstance(vstmt, ir.Expr)
                        and isinstance(vstmt.value, ir.Name)):
                    raise err(vstmt, "an enum body is one variant per "
                                     "line:  todo  (no values or "
                                     "payloads in milestone 3) / "
                                     "جسم الـenum variant في كل سطر")
                vname = vstmt.value.id
                if _is_reserved(vname):
                    raise err(vstmt, f'variant "{vname}" is a reserved '
                                     f'name in ONYX; rename it')
                if vname in seen:
                    raise err(vstmt, f'duplicate variant "{vname}" in '
                                     f'enum "{self._display_name(name)}"')
                seen.add(vname)
                variants.append(vname)
            if not variants:
                raise err(stmt, f'enum "{self._display_name(name)}" '
                                f'needs at least one variant')
            info["variants"] = variants
        self._check_struct_recursion()
        for stmt in self.tree.body:
            if isinstance(stmt, (ir.StructDef, ir.EnumDef)):
                continue
            if isinstance(stmt, ir.FunctionDef):
                if stmt.name.startswith("__onyx_test_"):
                    self.test_nodes[stmt.name] = stmt
                    continue
                if _is_reserved(stmt.name):
                    raise err(stmt, f'"{stmt.name}" is a reserved name in ONYX')
                if stmt.name in self.functions:
                    raise err(stmt, f'duplicate function '
                                    f'"{self._display_name(stmt.name)}"')
                if stmt.name in self.structs or stmt.name in self.enums:
                    raise err(stmt, f'"{self._display_name(stmt.name)}" '
                                    f'is already a struct/'
                                    f'enum name; rename the function')
                if stmt.decorator_list:
                    raise err(stmt, "decorators are not supported in v0.1")
                sig = FnSig(stmt)
                args = stmt.args
                if args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs:
                    raise err(stmt, "*args/**kwargs are not supported in v0.1")
                if args.defaults:
                    raise err(stmt, "default argument values are not supported in v0.1")
                seen_params = set()
                for a in args.args:
                    is_mut = a.arg.startswith("__onyx_mut_")
                    pname = a.arg[len("__onyx_mut_"):] if is_mut else a.arg
                    if pname in seen_params:
                        raise err(stmt, f'duplicate parameter "{pname}" in '
                                        f'function "{stmt.name}"')
                    seen_params.add(pname)
                    if _is_reserved(pname):
                        raise err(stmt, f'"{pname}" is a reserved name in ONYX')
                    ptype = self._annotation(a.annotation, stmt)
                    if ptype is None:
                        raise err(stmt, f'parameter "{pname}" needs a type: write '
                                        f'def {stmt.name}({pname}: int) (or float, '
                                        f'bool, str, list[int], dict[str, int], '
                                        f'result[int], or a struct/enum) / نوع الوسيط '
                                        f'"{pname}" إجباري؛ اكتب {pname}: int')
                    if is_mut and not (_is_list(ptype) or _is_dict(ptype)
                                       or _is_struct(ptype)):
                        raise err(stmt, f'mut is only for list, dict or '
                                        f'struct parameters; "{pname}" '
                                        f'is {disp_type(ptype)}')
                    sig.params.append([pname, ptype, is_mut])
                if stmt.returns is not None:
                    sig.ret = self._annotation(stmt.returns, stmt, allow_void=True)
                    sig.ret_annotated = True
                self.functions[stmt.name] = sig
            elif isinstance(stmt, ir.AsyncFunctionDef):
                raise err(stmt, "async functions are not supported in v0.1")
            else:
                self.top_stmts.append(stmt)
        defined_at = {}
        for idx, stmt in enumerate(self.tree.body):
            if isinstance(stmt, ir.FunctionDef):
                defined_at.setdefault(stmt.name, idx)
        for idx, stmt in enumerate(self.tree.body):
            if isinstance(stmt, ir.FunctionDef):
                continue
            for sub in ir.walk(stmt):
                if (isinstance(sub, ir.Call) and isinstance(sub.func, ir.Name)
                        and sub.func.id in defined_at
                        and sub.func.id not in self.imported_names
                        and defined_at[sub.func.id] > idx):
                    raise err(sub, f'function "{self._display_name(sub.func.id)}" is called before '
                                   f'it is defined; move the def above this line')
        if "main" in self.functions and self.functions["main"].params:
            raise err(self.functions["main"].node,
                      "main() takes no parameters in ONYX")
        if "main" in self.functions and self.top_stmts:
            raise err(self.top_stmts[0],
                      "use either top-level code or def main(), not both")
        if self.ui is not None and self.top_stmts:
            raise err(self.top_stmts[0],
                      "a file with a ui block cannot have top-level code in "
                      "v0.1; put logic in functions, actions and tests",
                      hint="ui")
        if self.ui is not None and "main" in self.functions:
            raise err(self.functions["main"].node,
                      "a file with a ui block cannot also define main() in v0.1",
                      hint="ui")

    def _check_struct_recursion(self):
        # A struct containing itself directly (or through result)
        # would have infinite size in Rust; through list/dict it is
        # indirect (Vec) and fine.  The walk is iterative with an
        # explicit stack: a valid chain of 13000 structs defined
        # in reverse order (S13000 contains S12999 contains ...)
        # used to crash the compiler with RecursionError, and a
        # cycle at that depth must still be an ONYX error at the
        # struct's line, with a fix -- never a traceback.
        def direct_structs(t):
            while _is_result(t):
                t = _result_inner(t)
            if _is_struct(t):
                return {_type_name(t)}
            return set()
        graph = {name: set() for name in self.structs}
        for name, info in self.structs.items():
            for _fname, ftype in info["fields"]:
                graph[name] |= direct_structs(ftype)
        # state: absent = unvisited, 1 = on the current path,
        # 2 = fully checked.
        state = {}
        for root in list(graph):
            if state.get(root) == 2:
                continue
            path = [root]
            position = {root: 0}
            state[root] = 1
            stack = [(root, iter(sorted(graph[root])))]
            while stack:
                name, edges = stack[-1]
                descended = False
                for nxt in edges:
                    if nxt not in graph:
                        continue
                    if state.get(nxt) == 1:
                        cycle_nodes = [self._display_name(n) for n in
                                       path[position[nxt]:] + [nxt]]
                        if len(cycle_nodes) > 12:
                            cycle = " -> ".join(
                                cycle_nodes[:6] + ["..."]
                                + cycle_nodes[-3:]) \
                                + f" ({len(cycle_nodes) - 1} " \
                                  f"structs in the cycle)"
                        else:
                            cycle = " -> ".join(cycle_nodes)
                        raise err(
                            self.structs[nxt]["node"],
                            f"struct contains itself directly "
                            f"({cycle}); use list[...] for "
                            f"recursive data so the size is "
                            f"finite / الـstruct بيحتوي نفسه "
                            f"مباشرة ({cycle})؛ استعمل "
                            f"list[...] للبيانات المتكررة",
                            fix_en="wrap the recursive field in "
                                   "list[...] so the size is "
                                   "finite",
                            fix_ar="حط الحقل المتكرر جوّه "
                                   "list[...] عشان الحجم يبقى "
                                   "محدود")
                    if state.get(nxt) is None:
                        state[nxt] = 1
                        position[nxt] = len(path)
                        path.append(nxt)
                        stack.append(
                            (nxt, iter(sorted(graph[nxt]))))
                        descended = True
                        break
                if not descended:
                    stack.pop()
                    path.pop()
                    del position[name]
                    state[name] = 2

    def _annotation(self, node, ctx, allow_void=False, _depth=0):
        if node is None:
            return None
        if _depth > 8:
            raise err(ctx, "type annotation is nested too deeply; "
                           "split it with a struct", hint="nested")
        if isinstance(node, ir.Name):
            if node.id in ("int", "float", "bool", "str"):
                return node.id
            if node.id in self.structs:
                return self._type_str("struct", node.id)
            if node.id in self.enums:
                return self._type_str("enum", node.id)
            if node.id in ("list", "dict", "result"):
                raise err(ctx, f'"{node.id}" needs its element type: '
                               f'write {node.id}[int] / اكتب '
                               f'{node.id}[int] بنوع العنصر')
            raise err(ctx, f'unknown type '
                           f'"{self._display_name(node.id)}"; use int, '
                           f'float, bool, str, list[...], dict[K, V], '
                           f'result[T], or a struct/enum defined or '
                           f'imported in this program / نوع غير معروف '
                           f'"{self._display_name(node.id)}"')
        if allow_void and isinstance(node, ir.Constant) and node.value is None:
            return "void"
        if isinstance(node, ir.Subscript) and isinstance(node.value, ir.Name):
            head = node.value.id
            if head in ("list", "result", "dict"):
                if head == "list":
                    elem = self._annotation(node.slice, ctx,
                                            _depth=_depth + 1)
                    t = "list_" + elem
                elif head == "result":
                    inner = self._annotation(node.slice, ctx,
                                             _depth=_depth + 1)
                    t = f"result<{inner}>"
                else:
                    if not (isinstance(node.slice, ir.Tuple)
                            and len(node.slice.elts) == 2):
                        raise err(ctx, "dict needs two types: "
                                       "dict[str, int] "
                                       "/ اكتب dict[str, int]")
                    key = self._annotation(node.slice.elts[0], ctx,
                                           _depth=_depth + 1)
                    val = self._annotation(node.slice.elts[1], ctx,
                                           _depth=_depth + 1)
                    if key not in ("int", "str", "bool"):
                        raise err(ctx, f"a dict key must be int, str "
                                       f"or bool, not {disp_type(key)}")
                    t = f"dict<{key},{val}>"
                if _result_in_container(t):
                    raise err(ctx, f'{disp_type(t)} puts a result '
                                   f'inside a container: a result '
                                   f'cannot be stored in a list or '
                                   f'dict in this stage, because the '
                                   f'must-handle obligation would be '
                                   f'dropped; match each result '
                                   f'first and store the ok value '
                                   f'or the err message / '
                                   f'{disp_type(t)} بيحط result جوه '
                                   f'حاوية؛ عالِج كل result بـmatch '
                                   f'الأول وخزّن قيمة ok أو رسالة err')
                return t
        if isinstance(node, ir.Attribute):
            raise err(ctx, "a qualified type like module.Task needs "
                           "the module imported first: import module "
                           "(then module.Task works)")
        raise err(ctx, "unsupported type annotation; use int, float, "
                       "bool, str, list[...], dict[K, V], result[T], "
                       "or a struct/enum name")

    # -- type inference (pure, best-effort) ---------------------------------
    def infer(self, node, env):
        """env: name -> type. Returns a type string or 'unknown'."""
        if isinstance(node, ir.Constant):
            v = node.value
            if isinstance(v, bool):
                return "bool"
            if isinstance(v, int):
                return "int"
            if isinstance(v, float):
                return "float"
            if isinstance(v, str):
                return "str"
            return "unknown"
        if isinstance(node, ir.Name):
            t = env.get(node.id, "unknown")
            # The internal borrowed-split type is list[str] to
            # every inference consumer (return-type inference,
            # string-concat fusion): it must not leak.
            return "list_str" if t == "list_str_ref" else t
        if isinstance(node, ir.JoinedStr):
            return "str"
        if isinstance(node, ir.Propagate):
            t = self.infer(node.value, env)
            return _result_inner(t) if _is_result(t) else "unknown"
        if isinstance(node, ir.List):
            if not node.elts:
                return "unknown"
            elem = self.infer(node.elts[0], env)
            if elem == "str_ref":
                elem = "str"
            return "list_" + elem if elem != "unknown" else "unknown"
        if isinstance(node, ir.Dict):
            if not node.keys or node.keys[0] is None:
                return "unknown"
            k = self.infer(node.keys[0], env)
            v = self.infer(node.values[0], env)
            if k == "str_ref":
                k = "str"
            if v == "str_ref":
                v = "str"
            if k in ("int", "str", "bool") and v != "unknown":
                return f"dict<{k},{v}>"
            return "unknown"
        if isinstance(node, ir.Attribute):
            if isinstance(node.value, ir.Name) and \
                    node.value.id in self.enums:
                return self._type_str("enum", node.value.id)
            t = self.infer(node.value, env)
            if _is_struct(t):
                for fname, ftype in self.structs[_type_name(t)]["fields"]:
                    if fname == node.attr:
                        return ftype
            return "unknown"
        if isinstance(node, ir.BinOp):
            lt, rt = self.infer(node.left, env), self.infer(node.right, env)
            if isinstance(node.op, ir.Add) and lt in ("str", "str_ref") and rt in ("str", "str_ref"):
                return "str"
            if isinstance(node.op, ir.Div):
                return "float" if lt in ("int", "float") and rt in ("int", "float") else "unknown"
            if lt == "float" or rt == "float":
                return "float" if lt in ("int", "float") and rt in ("int", "float") else "unknown"
            if lt == "int" and rt == "int":
                return "int"
            return "unknown"
        if isinstance(node, ir.UnaryOp):
            if isinstance(node.op, ir.Not):
                return "bool"
            return self.infer(node.operand, env)
        if isinstance(node, (ir.Compare, ir.BoolOp)):
            return "bool"
        if isinstance(node, ir.IfExp):
            a, b = self.infer(node.body, env), self.infer(node.orelse, env)
            if a == b:
                return a
            if {a, b} == {"str", "str_ref"}:
                return "str"
            if {a, b} == {"list_str", "list_str_ref"}:
                return "list_str"
            return "unknown"
        if isinstance(node, ir.Subscript):
            t = self.infer(node.value, env)
            if _is_list(t):
                return _list_elem(t)
            if _is_dict(t):
                return f"result<{_dict_kv(t)[1]}>"
            return "unknown"
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Attribute):
            attr = node.func.attr
            if attr in ("upper", "lower", "strip", "replace", "join"):
                return "str"
            if attr in ("starts_with", "ends_with", "startswith",
                        "endswith"):
                return "bool"
            if attr == "split":
                return "list_str"
            t = self.infer(node.func.value, env)
            if attr == "copy":
                return t
            if attr in ("append", "insert", "sort", "reverse"):
                return "void"
            if attr == "keys" and _is_dict(t):
                return "list_" + _dict_kv(t)[0]
            if attr == "values" and _is_dict(t):
                return "list_" + _dict_kv(t)[1]
            if attr == "remove" and _is_dict(t):
                return f"result<{_dict_kv(t)[1]}>"
            if attr in ("pop", "remove_at") and _is_list(t):
                return f"result<{_list_elem(t)}>"
            return "unknown"
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
            name = node.func.id
            if name in self.functions:
                return self.functions[name].ret or "unknown"
            if name in ("len", "int"):
                return "int"
            if name == "float":
                return "float"
            if name == "str":
                return "str"
            if name == "bool":
                return "bool"
            if name in ("abs", "min", "max") and node.args:
                return self.infer(node.args[0], env)
            if name in self.structs:
                return self._type_str("struct", name)
            if name == "ok" and node.args:
                inner = self.infer(node.args[0], env)
                if inner == "str_ref":
                    inner = "str"
                return f"result<{inner}>" if inner != "unknown" \
                    else "unknown"
            if name == "err":
                return "unknown"  # inner type needs context/annotation
            if name in ("checked_add", "checked_sub",
                        "checked_mul", "checked_div"):
                return "result<int>"
            if name in ("read_file", "input"):
                return "result<str>"
            if name in ("write_file", "append_file", "parse_int"):
                return "result<int>"
            if name == "parse_float":
                return "result<float>"
            if name in ("is_ok", "is_err"):
                return "bool"
            if name == "ok_or" and node.args:
                t = self.infer(node.args[0], env)
                return _result_inner(t) if _is_result(t) else "unknown"
            if name == "file_exists":
                return "bool"
            if name == "args":
                return "result<list_str>"
            if name == "exit":
                return "void"
            return "unknown"
        return "unknown"

    def _infer_signatures(self):
        # Parameter types are mandatory (decision 3); only return types
        # are inferred, by fixpoint so recursion resolves from its base case.
        for _ in range(6):
            changed = False
            for sig in self.functions.values():
                if sig.ret_annotated:
                    continue
                env = {name: t for name, t, _m in sig.params}
                found = set()
                has_value_return = False
                for stmt in sig.node.body:
                    for sub in ir.walk(stmt):
                        if isinstance(sub, ir.Return) and sub.value is not None:
                            has_value_return = True
                            t = self.infer(sub.value, env)
                            if t not in ("unknown", "void"):
                                found.add("str" if t == "str_ref" else t)
                if not has_value_return:
                    new = "void"
                elif len(found) == 1:
                    new = next(iter(found))
                elif len(found) > 1:
                    raise err(sig.node,
                              f'function "{self._display_name(sig.name)}" returns inconsistent types '
                              f'{sorted(disp_type(t) for t in found)}; '
                              f'annotate one return type')
                else:
                    new = None
                if new != sig.ret:
                    sig.ret = new
                    changed = True
            if not changed:
                break
        for sig in self.functions.values():
            if sig.ret is None:
                raise err(sig.node,
                          f'cannot infer the return type of '
                          f'"{self._display_name(sig.name)}"; annotate '
                          f'it, e.g. def {self._display_name(sig.name)}'
                          f'(...) -> int:')
        main_sig = self.functions.get("main")
        if main_sig is not None and _is_result(main_sig.ret):
            # Nobody matches main's return value, so a result there
            # would be discarded silently -- exactly decision 5's
            # forbidden ignore.  Handle it inside main instead.
            raise err(main_sig.node,
                      'main() cannot return a result: nobody would '
                      'handle it, so the error would be silently '
                      'ignored; match it inside main and return '
                      'None (or exit with a code) / main لا ترجع '
                      'result؛ عالِجها جوّه main بـmatch')

    # -- sign analysis ---------------------------------------------------------
    def return_sign(self, name):
        """Sign a call to `name` is proven to have, from its ensures."""
        if name in self._ret_sign_cache:
            return self._ret_sign_cache[name]
        result = SIGN_UNKNOWN
        sig = self.functions.get(name)
        if sig is not None:
            try:
                contracts, _body = self._split_contracts(sig.node.body, sig.name)
            except OnyxError:
                contracts = []
            for kind, stmt in contracts:
                if kind == "ensures":
                    cond, _text = self._contract_parts(stmt)
                    s = _contract_sign(cond, "result")
                    if s is not None:
                        result = result & s
        self._ret_sign_cache[name] = result
        return result

    def sign_of(self, node, var_signs):
        """Conservative sign set of an int/float expression."""
        lit = _int_literal(node)
        if lit is not None:
            return _sign_of_value(lit)
        if isinstance(node, ir.Constant):
            if isinstance(node.value, float):
                return _sign_of_value(node.value)
            return SIGN_UNKNOWN
        if isinstance(node, ir.Name):
            return var_signs.get(node.id, SIGN_UNKNOWN)
        if isinstance(node, ir.UnaryOp):
            inner = self.sign_of(node.operand, var_signs)
            if isinstance(node.op, ir.USub):
                return _sign_flip(inner)
            if isinstance(node.op, ir.UAdd):
                return inner
            if isinstance(node.op, ir.Invert):  # ~x == -x - 1
                return frozenset(
                    {"pos": "neg", "zero": "neg"}.get(s, "pos") if s != "neg"
                    else "pos" for s in inner) | (
                    SIGN_ZERO if "neg" in inner else frozenset())
            return SIGN_UNKNOWN
        if isinstance(node, ir.BinOp):
            a = self.sign_of(node.left, var_signs)
            b = self.sign_of(node.right, var_signs)
            op = node.op
            if isinstance(op, ir.Add):
                return _sign_add(a, b)
            if isinstance(op, ir.Sub):
                return _sign_add(a, _sign_flip(b))
            if isinstance(op, ir.Mult):
                return _sign_mul(a, b)
            if isinstance(op, ir.Mod):
                if a == SIGN_ZERO and b != SIGN_ZERO:
                    return SIGN_ZERO
                if b and b <= SIGN_NONNEG:
                    return SIGN_NONNEG
                if b and b <= SIGN_NONPOS:
                    return SIGN_NONPOS
                return SIGN_UNKNOWN
            if isinstance(op, (ir.FloorDiv, ir.Div)):
                if a == SIGN_ZERO and b != SIGN_ZERO:
                    return SIGN_ZERO
                out = set()
                for x in a:
                    for y in b:
                        if x == "zero" or y == "zero":
                            out.add("zero")
                        elif x == y:
                            out.update({"zero", "pos"} if isinstance(op, ir.FloorDiv)
                                       else {"pos"})
                        else:
                            out.add("neg")
                return frozenset(out)
            if isinstance(op, ir.Pow):
                if a <= SIGN_NONNEG:
                    return SIGN_NONNEG
                exp = _int_literal(node.right)
                if exp is not None and exp >= 0:
                    if exp % 2 == 0:
                        return SIGN_NONNEG
                    return a
                return SIGN_UNKNOWN
            if isinstance(op, ir.BitAnd):
                for side in (node.left, node.right):
                    lit = _int_literal(side)
                    if lit is not None and lit >= 0:
                        return SIGN_NONNEG
                return SIGN_UNKNOWN
            return SIGN_UNKNOWN
        if isinstance(node, ir.IfExp):
            return (self.sign_of(node.body, var_signs)
                    | self.sign_of(node.orelse, var_signs))
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
            name = node.func.id
            if name in ("abs", "len"):
                return SIGN_NONNEG
            if name in ("min", "max") and len(node.args) == 2:
                a = self.sign_of(node.args[0], var_signs)
                b = self.sign_of(node.args[1], var_signs)
                if name == "min":
                    if a <= SIGN_NONNEG and b <= SIGN_NONNEG:
                        return SIGN_POS if a == SIGN_POS and b == SIGN_POS else SIGN_NONNEG
                    if a == SIGN_NEG or b == SIGN_NEG:
                        return SIGN_NEG
                    if a <= SIGN_NONPOS or b <= SIGN_NONPOS:
                        return SIGN_NONPOS
                else:
                    if a <= SIGN_NONPOS and b <= SIGN_NONPOS:
                        return SIGN_NEG if a == SIGN_NEG and b == SIGN_NEG else SIGN_NONPOS
                    if a == SIGN_POS or b == SIGN_POS:
                        return SIGN_POS
                    if a <= SIGN_NONNEG or b <= SIGN_NONNEG:
                        return SIGN_NONNEG
                return SIGN_UNKNOWN
            if name in ("int", "float") and node.args:
                inner = self.sign_of(node.args[0], var_signs)
                # truncation toward zero can only move pos->nonneg, neg->nonpos
                out = set(inner)
                if "pos" in inner:
                    out.add("zero")
                if "neg" in inner:
                    out.add("zero")
                return frozenset(out)
            if name in self.functions:
                return self.return_sign(name)
            return SIGN_UNKNOWN
        return SIGN_UNKNOWN

    def var_signs(self, body, initial):
        """Flow-insensitive variable signs: union over every assignment."""
        assignments = []  # (name, rhs node or None for unknown)
        for stmt in body:
            for sub in ir.walk(stmt):
                if (isinstance(sub, ir.Assign) and len(sub.targets) == 1
                        and isinstance(sub.targets[0], ir.Name)):
                    assignments.append((sub.targets[0].id, sub.value))
                elif (isinstance(sub, ir.AnnAssign)
                        and isinstance(sub.target, ir.Name)
                        and sub.value is not None):
                    assignments.append((sub.target.id, sub.value))
                elif (isinstance(sub, ir.AugAssign)
                        and isinstance(sub.target, ir.Name)):
                    fake = ir.BinOp(
                        left=ir.Name(id=sub.target.id, ctx=ir.Load()),
                        op=sub.op, right=sub.value)
                    assignments.append((sub.target.id, fake))
                elif (isinstance(sub, ir.For)
                        and isinstance(sub.target, ir.Name)):
                    start = None
                    if (isinstance(sub.iter, ir.Call)
                            and isinstance(sub.iter.func, ir.Name)
                            and sub.iter.func.id == "range" and sub.iter.args):
                        start = (sub.iter.args[0] if len(sub.iter.args) >= 2
                                 else ir.Constant(value=0))
                    assignments.append((sub.target.id, ("range_start", start)))
        signs = dict(initial)
        for name, _rhs in assignments:
            # Start from the empty set and grow to the least fixpoint;
            # starting from unknown would poison self-referential
            # assignments like `i += 1` forever.
            signs.setdefault(name, frozenset())
        for _ in range(len(assignments) + 2):
            new = dict(initial)
            for name, rhs in assignments:
                if rhs is None:
                    s = SIGN_UNKNOWN
                elif isinstance(rhs, tuple):  # range loop var: values >= start
                    s = self.sign_of(rhs[1], signs)
                    s = SIGN_NONNEG if s <= SIGN_NONNEG else SIGN_UNKNOWN
                else:
                    s = self.sign_of(rhs, signs)
                new[name] = new.get(name, frozenset()) | s
            if new == signs:
                break
            signs = new
        return signs

    # -- code generation ------------------------------------------------------
    def _copy_file_display(self, path):
        """Display name for an imported module in the copy report:
        ``stdlib/text.onx`` for the standard library, the plain
        file name for a local module, widened with the parent
        directory (then the full path) only when two loaded
        modules would otherwise display identically."""
        stdlib = os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "stdlib")

        def raw(p):
            if os.path.dirname(os.path.realpath(p)) == \
                    os.path.realpath(stdlib):
                return "stdlib/" + os.path.basename(p)
            return os.path.basename(p)

        display = raw(path)
        if sum(1 for p in self._module_files
               if raw(p) == display) <= 1:
            return display
        parent = os.path.basename(os.path.dirname(path))
        widened = f"{parent}/{os.path.basename(path)}"
        if sum(1 for p in self._module_files
               if os.path.basename(os.path.dirname(p)) == parent
               and os.path.basename(p) ==
               os.path.basename(path)) <= 1:
            return widened
        return path

    def note_copy(self, node, kind, t):
        # node is the source node whose generated code copies;
        # imported nodes carry their file (see _load_modules), so
        # their sites name it instead of a bare ambiguous line.
        line = getattr(node, "lineno", node)
        path = getattr(node, "_onyx_file_path", None)
        display = self._copy_file_display(path) if path else None
        self.copy_sites.append((display, line, kind, disp_type(t)))

    def note_borrowed(self, node, name=None):
        # One entry per split site (file, line, column, result
        # name): loop-body regeneration for the result-obligation
        # fixpoint may generate the same borrowed split more than
        # once, and that site is one site -- but two splits on the
        # same line (p1 = t.split(","); p2 = t.split(";")) are
        # two sites, and a (file, line) key undercounted them.
        line = getattr(node, "lineno", node)
        col = getattr(node, "col_offset", None)
        path = getattr(node, "_onyx_file_path", None)
        display = self._copy_file_display(path) if path else None
        site = (display, line, col, name)
        if site not in self.borrowed_sites:
            self.borrowed_sites.append(site)

    def copy_report(self):
        # The report describes the final program, never the test
        # runner: generate(include_tests=False) snapshots its sites
        # and later test generations cannot overwrite the report.
        sites = self._program_copy_sites
        if sites is None:
            sites = self.copy_sites
        borrowed = self._program_borrowed_sites
        if borrowed is None:
            borrowed = self.borrowed_sites
        if not sites:
            lines = ["copies: none (no .copy() and no implicit "
                     "clone in generated code)"]
        else:
            lines = [f"copies: {len(sites)} site(s) "
                     f"(every copy in generated code, none hidden):"]
            for display, line, kind, t in sorted(
                    sites, key=lambda s: (s[0] or "", s[1], s[2], s[3])):
                where = f"{display} line {line}" if display \
                    else f"line {line}"
                lines.append(f"  {where}: {kind} of {t}")
        if borrowed:
            # "No per-part allocation", not "no allocation": the
            # Vec buffer itself allocates once.  The report does
            # not overclaim, and this section explains why the
            # element-read copies the owned lowering listed are
            # gone for these splits.
            lines.append(
                f"borrowed split: {len(borrowed)} site(s) "
                f"(parts borrow the source text, no per-part "
                f"allocation):")
            for display, line, col, name in sorted(
                    borrowed,
                    key=lambda s: (s[0] or "", s[1],
                                   -1 if s[2] is None else s[2],
                                   s[3] or "")):
                where = f"{display} line {line}" if display \
                    else f"line {line}"
                for_name = f' for "{name}"' if name else ""
                lines.append(
                    f"  {where}: split lowered to borrowed parts"
                    f"{for_name} (no per-part allocation)")
        return lines

    def generate(self, include_tests=False, test_token=None):
        self._result_genuine = set()
        self._result_pass_edges = {}
        self._result_param_nodes = {}
        self.copy_sites = []  # per-generation, see note_copy
        self.borrowed_sites = []  # per-generation, see note_borrowed
        parts = [prelude(self.overflow_checks)]
        for name, info in self.structs.items():
            fields = ", ".join(f"{fname}: {rust_type(ftype)}"
                               for fname, ftype in info["fields"])
            parts.append("#[derive(Clone, PartialEq)]\n"
                         f"struct {name} {{ {fields} }}")
        for name, info in self.enums.items():
            variants = ", ".join(info["variants"])
            parts.append("#[derive(Clone, Copy, PartialEq, Eq)]\n"
                         f"enum {name} {{ {variants} }}")
        if self.collect_errors:
            self._collect_failed_functions = set()
        for sig in self.functions.values():
            if self.collect_errors:
                self._check_collect_bound()
                # Each function body is an independent unit
                # (and each statement inside it, see gen_block):
                # signatures were inferred before generation, so
                # one body's error does not cascade into the
                # next body.  The partial Rust is discarded by
                # check; build never takes this path.
                before = len(self.collected_errors)
                try:
                    parts.append(self._gen_function(sig))
                except OnyxError as e:
                    self._collect_error(e)
                if len(self.collected_errors) > before:
                    self._collect_failed_functions.add(sig.name)
            else:
                parts.append(self._gen_function(sig))
        if include_tests:
            for i, (name, _line) in enumerate(self.test_names):
                if self.collect_errors:
                    self._check_collect_bound()
                    try:
                        parts.append(self._gen_test(i, name))
                    except OnyxError as e:
                        self._collect_error(e)
                else:
                    parts.append(self._gen_test(i, name))
            # Completion markers (layer 2 of the exit-in-test
            # fix): after each test returns, the runner prints a
            # marker carrying a per-run random token that only
            # run_embedded_tests knows.  The parent counts the
            # markers and fails the build unless every declared
            # test completed, whatever ended the runner early
            # (exit() with any code through shared program code,
            # a crash, a signal).  Test code cannot forge a
            # marker: the token exists only in this generated
            # main, never in test code or the environment.
            token = test_token or secrets.token_hex(16)
            body = []
            for i, (name, _line) in enumerate(self.test_names):
                body.append(f'    println!("test {{}} ...", {rust_str_literal(name)});')
                body.append(f"    __onyx_test_{i}();")
                body.append(
                    f'    println!("__ONYX_TEST_DONE__ {token} {i}");')
                body.append(
                    "    { use std::io::Write; "
                    "let _ = std::io::stdout().flush(); }")
            # No "all passed" line here: that verdict belongs to
            # the parent after it has counted every marker and
            # checked the source is unchanged, never to the
            # runner (test code could print the same words).
            parts.append("fn main() {\n" + "\n".join(body) + "\n}")
        elif "main" in self.functions:
            sig = self.functions["main"]
            call = "__onyx_user_main();"
            if sig.ret != "void":
                call = "let _ = __onyx_user_main();"
            parts.append("fn main() {\n    " + call + "\n}")
        else:
            ctx = Ctx(self, "<main>", "void", [],
                      var_signs=self.var_signs(self.top_stmts, {}),
                      body_stmts=self.top_stmts)
            if self.collect_errors:
                lines = self._gen_top_collect(ctx)
            else:
                lines = ctx.gen_block(self.top_stmts, 0)
                ctx.finish()
            parts.append("fn main() {\n" + "\n".join(lines) + "\n}")
        if self.collect_errors:
            try:
                self._check_result_pass_cycles()
            except OnyxError as e:
                self._collect_error(e)
        else:
            self._check_result_pass_cycles()
        if not include_tests:
            self._program_copy_sites = list(self.copy_sites)
            self._program_borrowed_sites = list(self.borrowed_sites)
        return "\n\n".join(parts) + "\n"

    def _gen_top_collect(self, ctx):
        """Top-level generation collecting independent errors.

        A failed statement poisons the names it would have
        defined: a later statement that only fails because one
        of those names is now undefined is a cascade of the
        first error, not a new diagnostic, and is suppressed.
        Any other later error is independent and reported.
        """
        lines = []
        poisoned = set()
        # Nested bodies inherit this set (gen_block copies it
        # on entry), so a use inside if/while/for/match of a
        # name whose top-level definition failed is suppressed
        # as the same cascade, not reported undefined again.
        ctx._collect_poisoned = poisoned
        for stmt in self.top_stmts:
            self._check_collect_bound()
            snap = ctx._collect_snapshot(stmt)
            try:
                lines.extend(ctx.gen_stmt(stmt, 0))
            except OnyxError as e:
                ctx._collect_restore(snap)
                if not ctx._is_poisoned_undefined(e, poisoned):
                    self._collect_error(e)
                ctx._install_poison_placeholder(stmt, 0)
                poisoned.update(ctx._defined_names(stmt))
            if not ctx._dead and ctx._always_exits(stmt):
                ctx._dead += 1
        try:
            ctx.finish()
        except OnyxError as e:
            self._collect_error(e)
        return lines

    def validate(self):
        """Type-check everything `build` checks, writing nothing.

        This is the `onx check` core.  In this architecture the
        type checker is interleaved with Rust/JS generation, so
        validation runs the generation passes and discards
        their output: no file is written, rustc is never
        invoked, and embedded tests are type-checked but never
        run.  Errors accumulate in ``collected_errors`` when
        collect_errors is set; otherwise the first raises, as
        in build.
        """
        try:
            rust = self.generate(include_tests=False)
        except _CollectBoundReached:
            return self.collected_errors
        _assert_no_unsafe(rust)
        if self._collect_bound_reached:
            return self.collected_errors
        if self.test_names:
            # Test bodies are type-checked (build would fail on
            # a type error inside a test before running it) but
            # never executed here.
            if self.collect_errors:
                for i, (name, _line) in enumerate(self.test_names):
                    if self._collect_bound_reached:
                        break
                    try:
                        self._gen_test(i, name)
                    except OnyxError as e:
                        self._collect_error(e)
            else:
                for i, (name, _line) in enumerate(self.test_names):
                    self._gen_test(i, name)
        if self.ui is not None and not self._collect_bound_reached:
            try:
                generate_ui_html(self)
            except _CollectBoundReached:
                pass
        return self.collected_errors

    def _check_result_pass_cycles(self):
        """Reject result parameters that are only ever passed on.

        Passing a result to a function whose result parameter is
        handled there discharges the caller -- but only if the
        chain reaches a genuine handler (match or return).  A
        strongly-connected set of parameters that pass to each
        other with no genuine handling anywhere in the set would
        circulate the error forever without handling it.  A
        recursive handler with a genuine base case (match on one
        path, pass to itself on another) is accepted: termination
        is the programmer's, as with all recursion here.
        """
        nodes = set(self._result_param_nodes)
        # Tarjan SCC over the pass graph, iterative with an
        # explicit stack: a pass chain through thousands of
        # functions must not crash the compiler with
        # RecursionError (same class of bug as the deep struct
        # chain in _check_struct_recursion).
        index_of, low, on_stack, stack = {}, {}, set(), []
        sccs = []
        counter = 0
        for root in sorted(nodes):
            if root in index_of:
                continue
            index_of[root] = low[root] = counter
            counter += 1
            stack.append(root)
            on_stack.add(root)
            work = [(root, iter(sorted(
                self._result_pass_edges.get(root, ()))))]
            while work:
                v, edges = work[-1]
                descended = False
                for w in edges:
                    if w not in nodes:
                        continue
                    if w not in index_of:
                        index_of[w] = low[w] = counter
                        counter += 1
                        stack.append(w)
                        on_stack.add(w)
                        work.append((w, iter(sorted(
                            self._result_pass_edges.get(w, ())))))
                        descended = True
                        break
                    elif w in on_stack:
                        low[v] = min(low[v], index_of[w])
                if descended:
                    continue
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[v])
                if low[v] == index_of[v]:
                    scc = []
                    while True:
                        w = stack.pop()
                        on_stack.discard(w)
                        scc.append(w)
                        if w == v:
                            break
                    sccs.append(scc)
        for scc in sccs:
            cyclic = len(scc) > 1 or any(
                v in self._result_pass_edges.get(v, ()) for v in scc)
            if not cyclic:
                continue
            if any(v in self._result_genuine for v in scc):
                continue
            fn_name, param_name = sorted(scc)[0]
            members = sorted(scc)
            if len(members) > 12:
                cycle = ", ".join(
                    f'"{self._display_name(fn)}" parameter "{param}"'
                    for fn, param in members[:6]) \
                    + f", ... ({len(members)} parameters " \
                      f"in the cycle)"
            else:
                cycle = ", ".join(
                    f'"{self._display_name(fn)}" parameter "{param}"'
                    for fn, param in members)
            raise err(self._result_param_nodes[(fn_name, param_name)],
                      f'the result parameter "{param_name}" of '
                      f'"{self._display_name(fn_name)}" is only passed on in a cycle '
                      f'({cycle}) and never genuinely handled; '
                      f'match it with case ok(v) / case err(e) or '
                      f'return it somewhere in the cycle / وسيط '
                      f'result "{param_name}" بيتمرر في دورة بس '
                      f'ومش بيُعالج أبدًا؛ عالِجه بـmatch ok/err '
                      f'أو ارجعه في مكان من الدورة')

    def _split_contracts(self, body, fn_name):
        """Leading requires/ensures statements -> (contracts, rest)."""
        contracts, rest = [], []
        seen_code = False
        for stmt in body:
            kind = self._contract_kind(stmt)
            if kind and not seen_code:
                contracts.append((kind, stmt))
            elif kind:
                raise err(stmt, "requires/ensures must come first in the function, "
                                "before any other statement")
            else:
                if self._is_docstring(stmt):
                    continue
                seen_code = True
                rest.append(stmt)
        return contracts, rest

    @staticmethod
    def _is_docstring(stmt):
        return (isinstance(stmt, ir.Expr) and isinstance(stmt.value, ir.Constant)
                and isinstance(stmt.value.value, str))

    @staticmethod
    def _contract_kind(stmt):
        if (isinstance(stmt, ir.Expr) and isinstance(stmt.value, ir.Call)
                and isinstance(stmt.value.func, ir.Name)):
            name = stmt.value.func.id
            if name in ("__onyx_requires__", "requires"):
                return "requires"
            if name in ("__onyx_ensures__", "ensures"):
                return "ensures"
        return None

    def _contract_parts(self, stmt):
        call = stmt.value
        if len(call.args) == 2 and isinstance(call.args[1], ir.Constant):
            return call.args[0], str(call.args[1].value)
        if len(call.args) == 1 and not call.keywords:
            return call.args[0], ir.unparse(call.args[0])
        raise err(stmt, "a contract takes exactly one condition")

    def _gen_function(self, sig):
        contracts, body = self._split_contracts(sig.node.body, sig.name)
        initial_signs = {name: SIGN_UNKNOWN for name, _t, _m in sig.params}
        for kind, stmt in contracts:
            if kind == "requires":
                cond, _text = self._contract_parts(stmt)
                for pname, _ptype, _m in sig.params:
                    s = _contract_sign(cond, pname)
                    if s is not None:
                        initial_signs[pname] = (
                            initial_signs.get(pname, SIGN_UNKNOWN) & s)
        ctx = Ctx(self, sig.name, sig.ret, [],
                  var_signs=self.var_signs(body, initial_signs),
                  body_stmts=body)
        for pname, ptype, is_mut in sig.params:
            ctx.env[pname] = [ptype, 0, pname,
                              "param_mut" if is_mut else "param"]
            if _is_result(ptype):
                # Decision 5: a result parameter is this function's
                # responsibility.  It starts pending and must be
                # handled on every path (match / return / pass to a
                # handler) -- an unused or one-branch-handled result
                # parameter is rejected like any ignored result.
                ctx.result_pending[pname] = sig.node
                ctx.result_params.add(pname)
                self._result_param_nodes[(sig.name, pname)] = sig.node
        if any(kind == "ensures" for kind, _ in contracts):
            # Decision 4: ensures speaks about the values that entered;
            # parameters must not change inside such a function.
            param_names = {name for name, _t, _m in sig.params}
            for name, _t, is_mut in sig.params:
                if is_mut:
                    self._collect_or_raise(err(sig.node, f'parameter "{name}" is mut but the '
                                        f'function has ensures; ensures speaks '
                                        f'about the entered value, so a mut '
                                        f'parameter cannot change here — drop '
                                        f'ensures or drop mut'))
            for stmt in body:
                for sub in ir.walk(stmt):
                    target = None
                    if isinstance(sub, ir.Assign) and sub.targets and \
                            isinstance(sub.targets[0], ir.Name):
                        target = sub.targets[0].id
                    elif isinstance(sub, (ir.AnnAssign, ir.AugAssign, ir.For)) \
                            and isinstance(sub.target, ir.Name):
                        target = sub.target.id
                    elif isinstance(sub, (ir.Assign, ir.AugAssign)):
                        targets = sub.targets if isinstance(
                            sub, ir.Assign) else [sub.target]
                        for tgt in targets:
                            node_ = tgt
                            while isinstance(node_, (ir.Attribute,
                                                     ir.Subscript)):
                                node_ = node_.value
                            if isinstance(node_, ir.Name):
                                target = node_.id
                    elif isinstance(sub, ir.Call) and \
                            isinstance(sub.func, ir.Attribute) and \
                            sub.func.attr in ("append", "insert",
                                              "pop", "remove_at",
                                              "sort", "reverse",
                                              "remove"):
                        node_ = sub.func.value
                        while isinstance(node_, (ir.Attribute,
                                                 ir.Subscript)):
                            node_ = node_.value
                        if isinstance(node_, ir.Name):
                            target = node_.id
                    if target in param_names:
                        self._collect_or_raise(err(sub, f'parameter "{target}" cannot change '
                                       f'inside a function with ensures; '
                                       f'ensures speaks about the entered '
                                       f'value — use a new variable'))
        lines = []
        for contract_index, (kind, stmt) in enumerate(contracts):
            try:
                cond, text = self._contract_parts(stmt)
                if self.overflow_checks and self._contract_proven(
                        sig.name, contract_index):
                    # Proven at compile time under i64 semantics: the
                    # runtime check is removed. In --unchecked-overflow
                    # mode it stays, because the proof assumes overflow
                    # fails loudly instead of wrapping.
                    continue
                if kind == "requires":
                    ctx.in_contract = True
                    try:
                        code, t = ctx.gen_expr(cond, 0)
                    finally:
                        ctx.in_contract = False
                    if t != "bool":
                        raise err(stmt, "a requires condition must be bool (a comparison)")
                    msg = (f'contract violated: requires {text} '
                           f'in function "{self._display_name(sig.name)}" '
                           f'(line {stmt.lineno})')
                    lines.append(f'    if !({code}) {{ __onyx_fail({rust_str_literal(msg)}); }}')
                else:
                    if sig.ret == "void":
                        raise err(stmt, "ensures needs a return value; this function returns nothing")
                    ctx.env["result"] = [sig.ret, 0, "__onyx_result"]
                    ctx.in_contract = True
                    # The condition is generated once here but its
                    # code is injected at every return, so its copy
                    # sites must not be recorded once here: capture
                    # them, take them back out of the report, and let
                    # _gen_return record them again at each injection,
                    # so the report counts the clones actually in the
                    # generated Rust (two returns, two clones).  A
                    # requires condition needs no such capture: it is
                    # emitted once, at function entry, above.
                    copies_before = len(self.copy_sites)
                    try:
                        code, t = ctx.gen_expr(cond, 0)
                    finally:
                        ctx.in_contract = False
                        del ctx.env["result"]
                    if t != "bool":
                        raise err(stmt, "an ensures condition must be bool (a comparison)")
                    sites = self.copy_sites[copies_before:]
                    del self.copy_sites[copies_before:]
                    msg = (f'contract violated: ensures {text} '
                           f'in function "{self._display_name(sig.name)}" '
                           f'(line {stmt.lineno})')
                    ctx.ensures.append((code, msg, sites))
            except OnyxError as e:
                if not self.collect_errors:
                    raise
                # A broken contract condition does not hide
                # the other contracts or the body errors.
                self._collect_error(e)
        if sig.ret != "void" and not _ends_with_return(body):
            self._collect_or_raise(err(
                sig.node,
                f'function "{self._display_name(sig.name)}" must '
                f'return a {disp_type(sig.ret)} on every path'))
        lines.extend(ctx.gen_block(body, 0))
        ctx.finish()
        if sig.ret != "void":
            lines.append('    __onyx_fail("missing return");')
        lines.insert(0, f'    let _onyx_guard = __onyx_guard('
                        f'{rust_str_literal(sig.name)}, {sig.node.lineno});')
        params = ", ".join(
            f"{name}: &mut {rust_type(t)}" if is_mut else
            f"mut {name}: {rust_type(t)}"
            for name, t, is_mut in sig.params)
        ret = "" if sig.ret == "void" else f" -> {rust_type(sig.ret)}"
        return f"fn {sig.rust_name}({params}){ret} {{\n" + "\n".join(lines) + "\n}"

    def _gen_test(self, index, name):
        node = self.test_nodes[f"__onyx_test_{index}"]
        body = [s for s in node.body if not self._is_docstring(s)]
        ctx = Ctx(self, 'test ' + diagnostics.quote_literal(name),
                  "void", [], in_test=True,
                  var_signs=self.var_signs(node.body, {}),
                  body_stmts=body)
        lines = ctx.gen_block(body, 0)
        ctx.finish()
        return f"fn __onyx_test_{index}() {{\n" + "\n".join(lines) + "\n}"


def _ends_with_return(body):
    if not body:
        return False
    last = body[-1]
    if isinstance(last, ir.Return):
        return True
    if isinstance(last, ir.If) and last.orelse:
        return _ends_with_return(last.body) and _ends_with_return(last.orelse)
    if isinstance(last, ir.Match) and last.body:
        return all(_ends_with_return(case.body) for case in last.body)
    if (isinstance(last, ir.While) and isinstance(last.test, ir.Constant)
            and last.test.value is True):
        return any(isinstance(s, ir.Return) for s in ir.walk(last))
    return False


class Ctx:
    """Generation context for one function / main / test body."""

    def __init__(self, compiler, fn_name, ret_type, ensures, in_test=False,
                 var_signs=None, body_stmts=None):
        self.c = compiler
        self.fn_name = fn_name
        # Name as written for messages (helper.zebra, never the
        # internal helper__zebra an imported definition is
        # renamed to); fn_name itself stays the internal key.
        self.fn_display = compiler._display_name(fn_name)
        self.ret_type = ret_type
        self.ensures = ensures
        self.in_test = in_test
        self.var_signs = var_signs or {}
        # The whole body being generated (function body after
        # contracts, test body, or top level): the split escape
        # analysis scans it syntactically.  Contracts are outside
        # it and cannot name a local split result.
        self.body_stmts = body_stmts
        self.env = {}  # name -> [type, block_depth, rust_name, kind?]
        self.iterating = []  # root variables being iterated (borrowed)
        # id() of the one keys()/values() call allowed as a value:
        # the direct for-head expression being generated right now.
        # Everywhere else keys()/values() are rejected (they are
        # iteration views, not lists -- see _gen_method_call).
        self._dict_view_node = None
        self.loop_depth = 0
        # Decision 5, path analysis (not a single "used" flag):
        # result_pending maps a name to the node that produced its
        # result when the obligation is still unhandled on SOME
        # path reaching the current point.  Branch joins take the
        # union of branch-end states, a loop may run zero times so
        # its entry state flows past it, and return/break/continue/
        # exit states are recorded.  Handling in one branch only
        # (if False / while False / one elif / one match case)
        # therefore leaves the obligation pending on the other
        # paths and is rejected; handling in every branch, or
        # before branching, discharges it.  Only a genuine handling
        # discharges: match with ok+err, return, or passing to a
        # function whose result parameter is handled there.  A mere
        # read (copy, is_ok in a contract, storing) does not.
        self.result_pending = {}   # name -> producing node
        self.result_params = set()  # result parameters of this fn
        self._exit_states = []     # pending dicts at return/exit
        self._loop_exits = []      # [{break: [...], continue: [...]}]
        self._dead = 0             # >0 in unreachable code
        self.in_contract = False
        self._temp_counter = 0
        self._reads = set()
        # Names poisoned by a failed statement in an enclosing
        # block (collect mode): a nested if/while/for/match
        # body inherits them so its use of such a name is the
        # same cascade, not a new undefined-name diagnostic.
        # Each block copies on entry and restores on exit, so
        # poison created inside a branch never leaks past it.
        self._collect_poisoned = set()

    def _unhandled_error(self, name, node):
        if name in self.result_params:
            return err(node, f'the result parameter "{name}" is '
                             f'never handled on every path; match '
                             f'it with case ok(v) / case err(e), '
                             f'return it, or pass it to a function '
                             f'that handles it, so the error cannot '
                             f'be silently ignored / وسيط result '
                             f'"{name}" لم يُعالج على كل مسار؛ '
                             f'عالِجه بـmatch ok/err أو ارجعه أو '
                             f'مرّره لمن يعالجه')
        return err(node, f'the result assigned to "{name}" is '
                         f'never handled on every path; match it '
                         f'with case ok(v) / case err(e) so the '
                         f'error cannot be silently ignored / '
                         f'النتيجة في "{name}" لم تُعالج على كل '
                         f'مسار؛ استعمل match بـok/err')

    def finish(self):
        # Every recorded exit path (return / exit()) and the
        # fall-through end must have no pending obligation.
        for state in self._exit_states + [self.result_pending]:
            for name, node in state.items():
                raise self._unhandled_error(name, node)

    def _pending_snapshot(self):
        return dict(self.result_pending)

    @staticmethod
    def _pending_union(*states):
        merged = {}
        for state in states:
            for name, node in state.items():
                merged.setdefault(name, node)
        return merged

    def _discharge_result(self, name, how, target=None):
        """A genuine handling of the result in `name`.

        how: "match" / "return" (genuine) or "pass" with target
        (callee_fn, callee_param).  Dead code and contract
        expressions never discharge a live obligation.
        """
        if self._dead or self.in_contract or name is None:
            return
        self.result_pending.pop(name, None)
        if name in self.result_params:
            node_key = (self.fn_name, name)
            if how in ("match", "return", "propagate"):
                self.c._result_genuine.add(node_key)
            elif how == "pass" and target is not None:
                self.c._result_pass_edges.setdefault(
                    node_key, set()).add(target)

    @staticmethod
    def _transfer_name(node):
        """Name whose result a value expression transfers, if it is
        exactly `name` or `name.copy()`; else None."""
        if isinstance(node, ir.Name):
            return node.id
        if (isinstance(node, ir.Call)
                and isinstance(node.func, ir.Attribute)
                and node.func.attr == "copy" and not node.args
                and isinstance(node.func.value, ir.Name)):
            return node.func.value.id
        return None

    def _note_result_assign(self, stmt, name, t, depth):
        if not _is_result(t) or self._dead or self.in_contract:
            return
        if name in self.result_pending:
            if self.result_pending[name] is stmt:
                # Same assignment again on the next loop iteration:
                # the previous iteration's result was never handled.
                raise self._unhandled_error(name, stmt)
            # Pending on some path reaching here: this assignment
            # overwrites an unhandled result on that path, even if
            # it was merely read/copied before.
            raise err(stmt, f'this overwrites the result in "{name}" '
                            f'before it was handled on every path; '
                            f'match the previous result first '
                            f'(case ok(v) / case err(e)) / الكتابة '
                            f'فوق result في "{name}" قبل معالجته '
                            f'على كل مسار مرفوضة؛ عالِج السابق '
                            f'بـmatch ok/err الأول')
        self.result_pending[name] = stmt

    # -- blocks and dead code -------------------------------------------------
    @staticmethod
    def _defined_names(stmt):
        """Names a statement would define (for cascade poison)."""
        names = set()
        for node in ir.walk(stmt):
            if isinstance(node, ir.Name) and \
                    isinstance(node.ctx, ir.Store):
                names.add(node.id)
            elif isinstance(node, (ir.FunctionDef,
                                   ir.AsyncFunctionDef,
                                   ir.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ir.alias):
                names.add(node.asname or node.name.split(".")[0])
            elif isinstance(node, ir.MatchCase):
                for sub in ir.walk(node.pattern):
                    if isinstance(sub, ir.Name) and sub.id != "_":
                        names.add(sub.id)
            elif isinstance(node, ir.ExceptHandler) and node.name:
                names.add(node.name)
            elif isinstance(node, (ir.StructDef, ir.EnumDef)):
                names.add(node.name)
        return names

    @staticmethod
    def _is_poisoned_undefined(error, poisoned):
        """True for a name cascade of a failed statement.

        Undefined-name (E2001/E6001) is the plain form.  The
        E2006 form arises when the poisoned name is rebound
        inside a block after its outer definition failed
        (``y: int = "a"`` then ``if True: y = 5`` then a use):
        the block binding ends with the block, so the use
        reports "created inside a block" / "may be used
        before it is assigned" -- a misleading message whose
        only cause is the first failure (with a sound outer
        definition the same program is clean), so it is the
        same cascade and is suppressed for that name alone.
        A genuine block-local name (no failed outer
        definition, so not poisoned here) still reports.

        Calling the poisoned name is not a cascade when the
        name is a known variable: ``y: int = "a"`` then
        ``y()`` reports "is a variable, not a function",
        exactly as the sound ``y: int = 5`` does -- fixing
        the definition would not make ``y`` callable, so
        the misuse is independent and must not be swallowed
        with the undefined-name forms.  That message is
        only raised for a name present as a variable (env
        entry, ui local, or ui state, placeholder included),
        never for a truly undefined or uninferable poisoned
        name, whose call stays "unknown function" and is
        suppressed below as cascade.
        """
        if not poisoned:
            return False
        if error.code not in ("ONX-E2001", "ONX-E6001",
                              "ONX-E2006"):
            return False
        if "is a variable, not a function" in \
                error.diagnostic.message_en:
            return False
        name = error.diagnostic.data.get("name")
        if name in poisoned:
            return True
        message = error.diagnostic.message_en
        return any(f'undefined name "{item}"' in message
                   or f'undefined variable "{item}"' in message
                   or f'variable "{item}" was created inside '
                      f'a block' in message
                   or f'variable "{item}" may be used before '
                      f'it is assigned' in message
                   or f'"{item}" is called before it is '
                      f'defined' in message
                   or f'function "{item}" is called before '
                      f'it is defined' in message
                   for item in poisoned)

    def _install_poison_placeholder(self, stmt, depth):
        """Keep a failed definition's intended type (check).

        ``y: int = "a"`` fails, but the declared type is
        known: registering ``y`` as a poisoned int lets
        later statements be checked against the type the
        programmer declared, so a wrong-type rebind inside
        a block (``if True: y = "s"``), a wrong-type use, or
        an independent undefined name after ``y`` in the
        same statement (``print(y + missing)``) is reported
        as itself instead of being swallowed by cascade
        suppression -- while a right-type rebind/use stays
        clean and no phantom undefined/E2006 appears.  A
        plain assignment whose value type is inferable
        (``y = f()`` with a bad argument) gets the same
        recovery; an uninferable one stays poison-only, so
        its later uses are suppressed as cascade and the
        statement remains the collection unit.  Never
        replaces a visible sound entry, never registers a
        reserved/definition name, and build never installs
        one (collect mode only).
        """
        if not self.c.collect_errors:
            return
        if isinstance(stmt, ir.AnnAssign) and \
                isinstance(stmt.target, ir.Name):
            name = stmt.target.id
            try:
                intended = self.c._annotation(
                    stmt.annotation, stmt)
            except OnyxError:
                return
        elif isinstance(stmt, ir.Assign) and \
                len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ir.Name):
            name = stmt.targets[0].id
            env = {key: entry[0]
                   for key, entry in self.env.items()
                   if entry[1] <= depth}
            intended = self.c.infer(stmt.value, env)
        else:
            return
        if intended in (None, "void", "unknown"):
            return
        intended = {"str_ref": "str",
                    "list_str_ref": "list_str"}.get(
                        intended, intended)
        try:
            self._declare_check(stmt, name)
        except OnyxError:
            return
        existing = self.env.get(name)
        if existing is not None and existing[1] <= depth:
            return
        self.env[name] = [intended, depth, name, "poisoned",
                          True]

    def _check_poison_rebind(self, node, name, intended, got):
        """Report a for/match rebind against a poisoned type.

        A loop/match variable shadowing a sound variable is
        its own error; shadowing a poisoned placeholder is
        the cascade recovery above, so only a type that
        disagrees with the declared intended type is an
        independent error, collected without hiding the
        body behind it.
        """
        got = {"str_ref": "str",
               "list_str_ref": "list_str"}.get(got, got)
        if intended is None or got == intended:
            return
        self.c._collect_error(err(
            node, f'type mismatch for "{name}": expected '
                  f'{disp_type(intended)}, got '
                  f'{disp_type(got)}'))

    def _collect_snapshot(self, stmt=None):
        """Cheap per-statement snapshot for collect mode.

        Only entries the statement can define are copied:
        copying the whole environment per statement made a
        10,000-assignment top level quadratic (32s).  Other
        state is lengths/small dicts; result-obligation sets
        are copied only when result parameters exist.
        """
        if stmt is None:
            defined = set(self.env)
        else:
            defined = self._defined_names(stmt)
        has_results = bool(self.c._result_param_nodes)
        return {
            "env": {name: (list(self.env[name])
                           if name in self.env else None)
                    for name in defined},
            "result_pending": dict(self.result_pending),
            "exit_states": len(self._exit_states),
            "loop_exits": [(len(s.get("break", [])),
                            len(s.get("continue", [])))
                           for s in self._loop_exits],
            "iterating": list(self.iterating),
            "loop_depth": self.loop_depth,
            "dead": self._dead,
            "temp_counter": self._temp_counter,
            "in_contract": self.in_contract,
            "dict_view_node": self._dict_view_node,
            "copies": len(self.c.copy_sites),
            "borrowed": len(self.c.borrowed_sites),
            "genuine": set(self.c._result_genuine)
            if has_results else None,
            "pass_edges": {k: set(v) for k, v in
                           self.c._result_pass_edges.items()}
            if has_results else None,
        }

    def _collect_restore(self, snap):
        for name, entry in snap["env"].items():
            if entry is None:
                self.env.pop(name, None)
            else:
                self.env[name] = list(entry)
        self.result_pending = dict(snap["result_pending"])
        del self._exit_states[snap["exit_states"]:]
        del self._loop_exits[len(snap["loop_exits"]):]
        for collector, (breaks, continues) in zip(
                self._loop_exits, snap["loop_exits"]):
            del collector.get("break", [])[breaks:]
            del collector.get("continue", [])[continues:]
        self.iterating = list(snap["iterating"])
        self.loop_depth = snap["loop_depth"]
        self._dead = snap["dead"]
        self._temp_counter = snap["temp_counter"]
        self.in_contract = snap["in_contract"]
        self._dict_view_node = snap["dict_view_node"]
        del self.c.copy_sites[snap["copies"]:]
        del self.c.borrowed_sites[snap["borrowed"]:]
        if snap["genuine"] is not None:
            self.c._result_genuine = set(snap["genuine"])
            self.c._result_pass_edges = {
                k: set(v) for k, v in snap["pass_edges"].items()}

    def gen_block(self, stmts, depth):
        """Generate a statement block, tracking unreachable code.

        Statements after a return/break/continue/exit() (or after
        an if/match whose every branch exits) are dead: they are
        still type-checked, but handling a result there does not
        discharge the live obligation on the paths that exited.

        In collect mode (`onx check`) each statement is its own
        collection unit, inside function/test bodies too: a
        failed statement is recorded, the context is restored
        to before it, names it would have defined are poisoned
        (a later undefined-name error for one of them is a
        cascade and is suppressed), and independent later
        statements are still checked.  Three independent errors
        in one body therefore report three diagnostics.  Build
        never collects and raises the first error as before.

        Poison crosses into nested bodies: this block starts
        from a copy of the enclosing block's poisoned names,
        so a use inside if/while/for/match of a name whose
        definition failed outside is suppressed as the same
        cascade.  The copy is discarded on exit (the enclosing
        set is restored), so poison created inside a branch
        does not leak past it: a genuine use after the branch
        is still reported undefined.
        """
        lines = []
        outer_dead = self._dead
        outer_poisoned = self._collect_poisoned
        poisoned = set(outer_poisoned)
        self._collect_poisoned = poisoned
        try:
            for stmt in stmts:
                if self.c.collect_errors:
                    self.c._check_collect_bound()
                    snap = self._collect_snapshot(stmt)
                    try:
                        lines.extend(self.gen_stmt(stmt, depth))
                    except OnyxError as e:
                        self._collect_restore(snap)
                        if not self._is_poisoned_undefined(
                                e, poisoned):
                            self.c._collect_error(e)
                        self._install_poison_placeholder(
                            stmt, depth)
                        poisoned.update(
                            self._defined_names(stmt))
                else:
                    lines.extend(self.gen_stmt(stmt, depth))
                if not self._dead and self._always_exits(stmt):
                    self._dead += 1
        finally:
            self._collect_poisoned = outer_poisoned
        self._dead = outer_dead
        return lines

    def _always_exits(self, stmt):
        if isinstance(stmt, (ir.Return, ir.Break, ir.Continue)):
            return True
        if (isinstance(stmt, ir.Expr) and isinstance(stmt.value, ir.Call)
                and isinstance(stmt.value.func, ir.Name)
                and stmt.value.func.id == "exit"):
            return True
        if isinstance(stmt, ir.If) and stmt.orelse:
            return (self._block_exits(stmt.body)
                    and self._block_exits(stmt.orelse))
        if isinstance(stmt, ir.Match) and stmt.body:
            return all(self._block_exits(case.body)
                       for case in stmt.body)
        return False

    def _block_exits(self, stmts):
        return any(self._always_exits(s) for s in stmts)

    def _gen_loop_body(self, body, depth, loop_var=None,
                       loop_var_type=None, loop_node=None,
                       guaranteed_once=False, never_runs=False):
        """Generate a loop body with result-obligation fixpoint.

        The body may run zero times, so the entry state flows past
        the loop; it may also run again, so obligations pending at
        the body end or at a continue flow back to the body entry
        (where an assignment would overwrite them).  Re-generate
        the body until the entry state stabilizes; only the last
        pass's lines are kept.  Break states flow past the loop,
        where handling after the loop can still discharge them.
        """
        before_assigned = self._assigned_snapshot()
        scope_before = self._scope_snapshot()
        pending_before = self._pending_snapshot()
        if never_runs:
            # while False: type-check the body as dead code; it
            # neither discharges nor creates live obligations.
            self._dead += 1
            try:
                lines = self.gen_block(body, depth + 1)
            finally:
                self._dead -= 1
            self._scope_restore(scope_before)
            self._assigned_restore(before_assigned)
            self.result_pending = dict(pending_before)
            return lines
        entry = dict(pending_before)
        lines = []
        # Only the last pass's lines are kept, so only its
        # copy/borrowed sites may reach the build report: roll
        # both lists back before every pass, or a body generated
        # twice lists each copy twice although the generated Rust
        # clones once.  Rolling back (rather than deduplicating
        # by line) keeps two genuine copies on one line as two
        # sites, and a nested loop's snapshot preserves the
        # enclosing pass's sites before it.
        copies_before = len(self.c.copy_sites)
        borrowed_before = list(self.c.borrowed_sites)
        while True:
            del self.c.copy_sites[copies_before:]
            self.c.borrowed_sites[:] = borrowed_before
            self._scope_restore(scope_before)
            self._assigned_restore(before_assigned)
            self.result_pending = dict(entry)
            if loop_var is not None and _is_result(loop_var_type):
                # Fresh binding each iteration (result elements are
                # rejected in containers, so this is defence only).
                self.result_pending[loop_var] = loop_node
            collector = {"break": [], "continue": []}
            self._loop_exits.append(collector)
            self.loop_depth += 1
            try:
                lines = self.gen_block(body, depth + 1)
            finally:
                self.loop_depth -= 1
                self._loop_exits.pop()
            body_end = self._pending_snapshot()
            if loop_var is not None:
                for state in [body_end] + collector["continue"]:
                    if loop_var in state:
                        raise self._unhandled_error(
                            loop_var, state[loop_var])
            next_entry = self._pending_union(
                pending_before, body_end, *collector["continue"])
            if loop_var is not None:
                next_entry.pop(loop_var, None)
            if set(next_entry) == set(entry):
                entry = next_entry
                break
            entry = next_entry
        self._scope_restore(scope_before)
        self._assigned_restore(before_assigned)
        # Past the loop: every break state and the state at the
        # loop head after iterations; plus the zero-iteration
        # entry state unless the loop is guaranteed to run at
        # least once (while True, range(3), a non-empty literal).
        head_state = self._pending_union(
            body_end, *collector["continue"])
        if loop_var is not None:
            head_state.pop(loop_var, None)
        if guaranteed_once:
            self.result_pending = self._pending_union(
                head_state, *collector["break"])
        else:
            self.result_pending = self._pending_union(
                entry, *collector["break"])
        return lines

    # -- helpers --------------------------------------------------------------
    def lookup(self, node, name):
        if name not in self.env:
            # A definition used as a value (helper.zebra) reaches
            # here under its internal name; display it as written
            # so the message and data.name never leak helper__zebra.
            raise err(node, f'undefined variable '
                            f'"{self.c._display_name(name)}"')
        entry = self.env[name]
        return entry

    def check_visible(self, node, name, depth):
        entry = self.lookup(node, name)
        if entry[1] > depth:
            raise err(node, f'variable "{self.c._display_name(name)}" '
                            f'was created inside a block and is not '
                            f'visible here; declare it before the block, '
                            f'e.g. {self.c._display_name(name)}: int')
        return entry

    def _assigned_snapshot(self):
        return {name for name, e in self.env.items()
                if len(e) <= 4 or e[4]}

    def _assigned_restore(self, assigned):
        for name, e in self.env.items():
            while len(e) < 5:
                e.append("local" if len(e) == 3 else True)
            e[4] = name in assigned

    def _scope_snapshot(self):
        return dict(self.env)

    def _scope_restore(self, snapshot):
        # Variables declared inside a block end with the block: mark
        # them invisible at every later depth (a sibling branch at
        # the same depth must declare its own), and restore any
        # entry the block replaced.
        for name in list(self.env):
            if name not in snapshot:
                entry = list(self.env[name])
                entry[1] = 9999
                self.env[name] = entry
        for name, entry in snapshot.items():
            if self.env.get(name) is not entry:
                # Keep the assigned flag the block computed for a
                # pre-existing variable; only identity/depth revert.
                current = self.env.get(name)
                if current is not None and len(current) > 4 and \
                        len(entry) > 4:
                    entry = list(entry)
                    entry[4] = current[4]
                self.env[name] = entry

    def coerce(self, node, code, frm, to, allow_int_float=False):
        if frm == to:
            return code
        if frm == "str_ref" and to == "str":
            # Materializing a borrowed string (a list[str] loop
            # variable, a match binding) into an owned str copies
            # it: that copy belongs in the report like any clone,
            # never hidden behind the to_string().
            self.c.note_copy(node, "implicit read", "str")
            return f"({code}).to_string()"
        if frm == "list_str_ref" and to == "list_str":
            # Safety net only: the escape analysis cancels the
            # borrowed lowering for every context that would
            # materialize the whole list, so no accepted path is
            # expected to reach here.  If one ever does, it becomes
            # a listed copy with owned semantics -- never broken
            # Rust and never a silent difference.  A permanent
            # test seeing this site is an analysis defect.
            self.c.note_copy(node, "split parts materialized",
                             "list_str")
            return (f"(({code}).iter()"
                    f".map(|__p| __p.to_string())"
                    f".collect::<Vec<String>>())")
        if frm == "int" and to == "float":
            if allow_int_float:
                return f"({code} as f64)"
            raise err(node, "no silent int-to-float conversion: write a float "
                            "literal like 2.0 or convert explicitly with "
                            "float(...) / لا تحويل صامت من int إلى float؛ "
                            "اكتب 2.0 أو float(...)")
        raise err(node, f"type mismatch: expected {disp_type(to)}, "
                        f"got {disp_type(frm)}")

    def format_scalar(self, code, t):
        """Code producing the Python str() form of a scalar value."""
        if t == "bool":
            return f"__onyx_fmt_bool({code})"
        if t == "float":
            return f"__onyx_fmt_float({code})"
        if _is_enum(t):
            name = _type_name(t)
            arms = ", ".join(
                f'{name}::{v} => {rust_str_literal(v)}'
                for v in self.c.enums[name]["variants"])
            return f"(match {code} {{ {arms} }})"
        return code

    def format_value(self, code, t):
        """Code producing the declared display form of any printable
        value (Claude fix 4): scalars/enum as before; a list/dict
        in CPython repr form ([1, 'a'], {'a': 1}, insertion order,
        elements in repr form recursively); a struct as
        Name(field=value, ...) with values in repr form -- ONYX
        has no Python counterpart for a struct, so this form is
        declared in SPEC.md, not claimed as Python's.  A result
        is never printable (decision 5) and void has no value;
        callers reject those before calling here."""
        if t in SCALARS or _is_enum(t):
            return self.format_scalar(code, t)
        return self._format_repr(f"&({code})", t, 0)

    def _format_repr(self, ref, t, depth):
        """Rust String expression: repr form of the value behind
        the reference expression `ref`, of ONYX type t."""
        if t == "int":
            return f"({ref}).to_string()"
        if t == "bool":
            return f"__onyx_fmt_bool(*({ref})).to_string()"
        if t == "float":
            return f"__onyx_fmt_float(*({ref}))"
        if t in ("str", "str_ref"):
            return f"__onyx_repr_str(&({ref}))"
        if _is_enum(t):
            name = _type_name(t)
            arms = ", ".join(
                f'{name}::{v} => {rust_str_literal(v)}'
                for v in self.c.enums[name]["variants"])
            return f"(match *({ref}) {{ {arms} }}).to_string()"
        if _is_list(t):
            var = f"__onyx_e{depth}"
            elem = self._format_repr(var, _list_elem(t), depth + 1)
            return (f'format!("[{{}}]", ({ref}).iter()'
                    f'.map(|{var}| {elem})'
                    f'.collect::<Vec<String>>().join(", "))')
        if _is_dict(t):
            var = f"__onyx_e{depth}"
            ktype, vtype = _dict_kv(t)
            key = self._format_repr(f"&{var}.0", ktype, depth + 1)
            val = self._format_repr(f"&{var}.1", vtype, depth + 1)
            return ("format!(\"{{{}}}\", (" + ref + ").iter()"
                    f'.map(|{var}| format!("{{}}: {{}}", '
                    f'{key}, {val}))'
                    f'.collect::<Vec<String>>().join(", "))')
        if _is_struct(t):
            name = _type_name(t)
            display = _type_display(t)
            fields = self.c.structs[name]["fields"]
            if not fields:
                return f"{rust_str_literal(display + '()')}.to_string()"
            fmt = display + "(" + ", ".join(
                f"{fname}={{}}" for fname, _ft in fields) + ")"
            vals = ", ".join(
                self._format_repr(f"&({ref}).{fname}", ftype,
                                  depth + 1)
                for fname, ftype in fields)
            return f"format!({rust_str_literal(fmt)}, {vals})"
        raise AssertionError(f"internal: no display form for {t!r}")

    # -- statements -------------------------------------------------------------
    def gen_stmt(self, stmt, depth):
        pad = "    " * (depth + 1)
        if isinstance(stmt, ir.Expr):
            if self.c._is_docstring(stmt):
                return []
            if self.c._contract_kind(stmt):
                raise err(stmt, "requires/ensures are only allowed at the start "
                                "of a function")
            if isinstance(stmt.value, ir.Call):
                code, _t = self.gen_expr(stmt.value, depth)
                if _is_result(_t):
                    raise err(stmt, f"this {disp_type(_t)} is discarded; "
                                    f"an error value must be handled "
                                    f"-- assign it and match it with "
                                    f"case ok(v) / case err(e) / "
                                    f"قيمة الخطأ لا تُتجاهل؛ عالِجها "
                                    f"بـmatch ok/err")
                return [f"{pad}{code};"]
            raise err(stmt, "a bare expression statement does nothing; "
                            "assign it, print it, or assert it")
        if isinstance(stmt, ir.Assign):
            return self._gen_assign(stmt, depth)
        if isinstance(stmt, ir.AnnAssign):
            return self._gen_ann_assign(stmt, depth)
        if isinstance(stmt, ir.AugAssign):
            return self._gen_aug_assign(stmt, depth)
        if isinstance(stmt, ir.Return):
            return self._gen_return(stmt, depth)
        if isinstance(stmt, ir.If):
            return self._gen_if(stmt, depth)
        if isinstance(stmt, ir.While):
            cond, const = self._gen_condition(stmt, depth, "while")
            if stmt.orelse:
                raise err(stmt, "while/else is not supported in v0.1")
            lines = [f"{pad}while {cond} {{"]
            lines.extend(self._gen_loop_body(
                stmt.body, depth, guaranteed_once=const is True,
                never_runs=const is False))
            lines.append(f"{pad}}}")
            return lines
        if isinstance(stmt, ir.For):
            return self._gen_for(stmt, depth)
        if isinstance(stmt, ir.Match):
            return self._gen_match(stmt, depth)
        if isinstance(stmt, (ir.StructDef, ir.EnumDef)):
            kind = "struct" if isinstance(stmt, ir.StructDef) else "enum"
            raise err(stmt, f"{kind} definitions go at the top level "
                            f"of the file, not inside a function")
        if isinstance(stmt, (ir.Import, ir.ImportFrom)):
            raise err(stmt, "import goes at the top level of the file")
        if isinstance(stmt, ir.FunctionDef):
            raise err(stmt, "nested functions are not supported; "
                            "define the function at the top level")
        if isinstance(stmt, ir.Delete):
            raise err(stmt, "del is not supported; use xs.remove_at(i) "
                            "or d.remove(key), which return a result "
                            "you must handle")
        if isinstance(stmt, ir.Assert):
            cond, t = self.gen_expr(stmt.test, depth)
            if t != "bool":
                raise err(stmt, "assert needs a bool condition")
            detail = ""
            if stmt.msg is not None:
                if isinstance(stmt.msg, ir.Constant) and isinstance(stmt.msg.value, str):
                    detail = ": " + stmt.msg.value
                else:
                    raise err(stmt, "an assert message must be a plain string in v0.1")
            msg = f'assertion failed in {self.fn_display} (line {stmt.lineno}){detail}'
            return [f"{pad}if !({cond}) {{ __onyx_fail({rust_str_literal(msg)}); }}"]
        if isinstance(stmt, (ir.Break, ir.Continue)):
            if self.loop_depth == 0:
                kw = "break" if isinstance(stmt, ir.Break) else "continue"
                raise err(stmt, f'"{kw}" outside a loop')
            if not self._dead and self._loop_exits:
                kind = "break" if isinstance(stmt, ir.Break) \
                    else "continue"
                self._loop_exits[-1][kind].append(
                    self._pending_snapshot())
            return [pad + ("break;" if isinstance(stmt, ir.Break) else "continue;")]
        if isinstance(stmt, ir.Pass):
            return []
        raise err(stmt, f"unsupported: {_friendly(stmt)} "
                        f"(see SPEC.md for the supported subset)")

    def _declare_check(self, node, name):
        # Assigning to a definition (helper.zebra = ...) reaches
        # here under its internal name; every template displays
        # it as written (helper.zebra), data.name included.
        display = self.c._display_name(name)
        if _is_reserved(name):
            raise err(node, f'"{display}" is a reserved name in ONYX')
        if name in self.c.functions:
            raise err(node, f'"{display}" is already a function name')
        if name in self.c.structs or name in self.c.enums:
            raise err(node, f'"{display}" is already a struct/enum name')

    def _is_fresh_value(self, value_node, t):
        """A freshly produced container value (literal, call, copy,
        dict lookup result, or a conditional of fresh values), as
        opposed to a variable/field/index that would alias or
        silently copy."""
        if isinstance(value_node, (ir.List, ir.Dict, ir.Call)):
            return True
        if isinstance(value_node, ir.IfExp):
            return (self._is_fresh_value(value_node.body, t)
                    and self._is_fresh_value(value_node.orelse, t))
        if isinstance(value_node, ir.Subscript) and _is_result(t):
            return True  # d[key] produces a fresh result value
        return False

    def _check_list_value(self, stmt, value_node, t):
        """A container value must be fresh (literal/call/copy), never
        an alias: list/dict/struct/result assignment from a variable,
        field or index would alias in Python or silently copy here,
        so the copy must be written: xs.copy().  Returning a
        variable is the one transfer that needs no .copy() (see
        _gen_return); assignment keeps the explicit copy."""
        if _is_container(t) and not self._is_fresh_value(value_node, t):
            raise err(stmt, f"assigning a {disp_type(t)} value here "
                            f"would alias or silently copy it; write "
                            f".copy() for an explicit copy / إسناد "
                            f"{disp_type(t)} مرفوض؛ اكتب .copy() "
                            f"للنسخ الصريح")

    def _check_container_store(self, stmt, t, where):
        """Decision 5: no result inside a list/dict/struct field.

        Storing a result would drop the must-handle obligation, so
        it is rejected explicitly in this stage with the
        alternative (match first, store ok/err), never silently
        accepted and later ignored on extraction -- or never
        extracted at all."""
        if _is_result(t) or _result_in_container(t):
            raise err(stmt, f"a {disp_type(t)} cannot be stored "
                            f"{where}: a result inside a container "
                            f"would drop the must-handle obligation "
                            f"in this stage; match it first and "
                            f"store the ok value or the err message "
                            f"/ لا يُحفظ result داخل حاوية؛ عالِجه "
                            f"بـmatch الأول وخزّن قيمة ok أو رسالة "
                            f"err")

    def _check_not_iterating(self, node, name, verb_en, verb_ar):
        """Reject mutating or reassigning a variable whose value
        (or a place inside it: rows[0], b.items, b.d) a for loop
        is currently iterating.  The loop borrows the root in the
        generated Rust, so any write to the root -- place assign,
        mutating method, mut argument, plain/annotated/augmented
        reassignment, from a nested loop too -- would reach rustc
        as E0506/E0502 instead of an ONYX error with a line and a
        fix.  One guard for every write form."""
        if name in self.iterating:
            raise err(
                node,
                f'cannot {verb_en} "{name}" while iterating '
                f'over it / لا يمكن {verb_ar} "{name}" أثناء '
                f'التكرار عليه',
                fix_en="move the change after the loop, or "
                       "iterate over an explicit copy of the "
                       "iterated value if the loop must keep "
                       "seeing the old value",
                fix_ar="انقل التغيير لبعد الحلقة، أو كرّر على "
                       "نسخة صريحة من القيمة المكرَّر عليها لو "
                       "الحلقة لازم تفضل شايفة القيمة القديمة")

    # -- borrowed split (escape analysis) ------------------------------------
    def _split_borrow_ok(self, stmt, result_name, call, depth):
        """True only when `result_name = source.split(...)` may
        lower to borrowed parts (Vec<&str>) with identical values,
        errors and evaluation order.  Purely syntactic and
        conservative (SPLIT-ESCAPE-DESIGN.md): a closed whitelist
        of result uses, a single binding of the result in the
        whole body, and no write to the source after the
        definition anywhere in the body -- branches, loops, match
        cases and dead code included, because rustc checks dead
        code too.  Any doubt returns False and the owned lowering
        runs exactly as before: the analysis never rejects a
        program and never changes an error."""
        if not self.body_stmts:
            return False
        if not isinstance(call, ir.Call) or call.keywords \
                or len(call.args) > 1:
            return False
        func = call.func
        if not isinstance(func, ir.Attribute) or func.attr != "split" \
                or not isinstance(func.value, ir.Name):
            return False
        source = func.value.id
        if source == result_name:
            return False
        existing = self.env.get(result_name)
        if existing is not None and existing[1] <= depth:
            return False  # not a new variable: reassignment/param/loop
        entry = self.env.get(source)
        if entry is None or entry[0] != "str" or entry[1] > depth:
            return False
        if len(entry) > 4 and not entry[4]:
            return False  # may be unassigned: owned path errors
        kind = entry[3] if len(entry) > 3 else "local"
        if kind not in ("local", "param"):
            # param_mut (&mut String) and loop/match str_ref
            # sources stay owned in this version.
            return False
        if call.args:
            sep = call.args[0]
            if any(isinstance(n, ir.Name) and n.id == result_name
                   for n in ir.walk(sep)):
                return False
            if source in self._mutated_roots(sep):
                # The owned path snapshots the receiver before the
                # separator mutates it; borrowing the mutated text
                # would change the parts.
                return False
        # One preorder scan of the whole body, in source order
        # (field order: while test before body, for iter before
        # body, match subject before cases).
        parent = {}
        order = {}
        nodes = []
        stack = [(s, None) for s in reversed(self.body_stmts)]
        while stack:
            node, par = stack.pop()
            parent[id(node)] = par
            order[id(node)] = len(nodes)
            nodes.append(node)
            for child in reversed(list(ir.iter_child_nodes(node))):
                stack.append((child, node))
        if id(stmt) not in order:
            return False
        def_pos = order[id(stmt)]
        target_node = stmt.targets[0] if isinstance(stmt, ir.Assign) \
            else stmt.target

        def mentions(node):
            for sub in ir.walk(node):
                if isinstance(sub, ir.Name) and \
                        sub.id in (result_name, source):
                    return True
                if isinstance(sub, ir.arg) and \
                        sub.arg in (result_name, source):
                    return True
            return False

        # Nested functions/lambdas mentioning either name cancel
        # (they are rejected at generation today; cancelling keeps
        # that error byte-identical), as does any other construct
        # generation rejects when it mentions either name.
        for node in nodes:
            if isinstance(node, (ir.FunctionDef, ir.AsyncFunctionDef,
                                 ir.Lambda, ir.ClassDef, ir.StructDef,
                                 ir.EnumDef, ir.NamedExpr, ir.Yield,
                                 ir.YieldFrom, ir.Await, ir.Global,
                                 ir.Nonlocal, ir.Try, ir.With,
                                 ir.AsyncFor)):
                if getattr(node, "name", None) in (result_name, source) \
                        or mentions(node):
                    return False
            if isinstance(node, ir.ExceptHandler) and node.name:
                if node.name == result_name or (
                        node.name == source
                        and order[id(node)] > def_pos):
                    return False
            if isinstance(node, ir.alias):
                bound = node.asname or node.name.split(".")[0]
                if bound == result_name or (
                        bound == source and order[id(node)] > def_pos):
                    return False
        # Match-pattern bindings: a plain name or ok(v)/err(e).
        pattern_ids = set()
        for node in nodes:
            if not isinstance(node, ir.MatchCase):
                continue
            for sub in ir.walk(node.pattern):
                pattern_ids.add(id(sub))
            patterns = node.pattern.elts if isinstance(
                node.pattern, ir.Tuple) else [node.pattern]
            for pattern in patterns:
                bound = None
                if isinstance(pattern, ir.Name) and pattern.id != "_":
                    bound = pattern.id
                elif isinstance(pattern, ir.Call) and pattern.args \
                        and isinstance(pattern.args[0], ir.Name):
                    bound = pattern.args[0].id
                if bound == result_name:
                    return False
                if bound == source and order[id(pattern)] > def_pos:
                    return False
        # Every assignment-like target in the body: the result may
        # be bound only by the definition itself, and the source
        # may not be written after the definition.  Writes before
        # the definition are fine (including at the top of the
        # loop body the split sits in: the previous iteration's
        # parts died with its block).
        for node in nodes:
            if isinstance(node, ir.Assign):
                targets = node.targets
            elif isinstance(node, (ir.AugAssign, ir.AnnAssign,
                                   ir.For, ir.NamedExpr,
                                   ir.comprehension)):
                targets = [node.target]
            elif isinstance(node, ir.Delete):
                targets = node.targets
            elif isinstance(node, ir.withitem):
                targets = [node.optional_vars] \
                    if node.optional_vars is not None else []
            else:
                continue
            for target in targets:
                # Only the written root matters: an index/key in
                # the target chain is a read (d[text] = 1,
                # xs[parts[0]] = 1 stay allowed, and result reads
                # there still face the whitelist below).
                places = target.elts if isinstance(
                    target, (ir.Tuple, ir.List)) else [target]
                for place in places:
                    if place is target_node:
                        continue
                    root = self._root_name(place)
                    if root == result_name:
                        return False
                    if root == source and order[id(place)] > def_pos:
                        return False
        # Calls after the definition that may write the source: a
        # mut argument, or a mutating method on a place rooted at
        # the source.  A mut call in a loop test / for iter /
        # match subject that contains the definition in its body
        # runs before the split on every path that reaches it
        # (and after the previous iteration's parts died), so its
        # earlier position correctly allows it.
        mutating = ("append", "insert", "pop", "remove_at",
                    "sort", "reverse", "remove")
        for node in nodes:
            if not isinstance(node, ir.Call) \
                    or order[id(node)] <= def_pos:
                continue
            if isinstance(node.func, ir.Name) and \
                    node.func.id in self.c.functions:
                sig = self.c.functions[node.func.id]
                for (_pn, _pt, is_mut), arg in zip(sig.params,
                                                   node.args):
                    if is_mut and self._root_name(arg) == source:
                        return False
                mut_params = {pn for pn, _pt, is_mut in sig.params
                              if is_mut}
                for kw in node.keywords:
                    if kw.arg in mut_params and \
                            self._root_name(kw.value) == source:
                        return False
            elif isinstance(node.func, ir.Attribute) and \
                    node.func.attr in mutating and \
                    self._root_name(node.func.value) == source:
                return False
        # Every read of the result must be one of four shapes.
        for node in nodes:
            if not isinstance(node, ir.Name):
                continue
            if node.id == source:
                if id(node) not in pattern_ids and \
                        not isinstance(node.ctx, ir.Load) and \
                        order[id(node)] > def_pos:
                    return False
                continue
            if node.id != result_name or node is target_node:
                continue
            if id(node) in pattern_ids:
                return False
            if not isinstance(node.ctx, ir.Load):
                return False
            if order[id(node)] <= def_pos:
                return False  # use before the definition
            ancestor = parent[id(node)]
            while ancestor is not None:
                if ancestor is stmt:
                    return False  # mentioned in its own definition
                ancestor = parent[id(ancestor)]
            par = parent[id(node)]
            if isinstance(par, ir.Call) and not par.keywords \
                    and len(par.args) == 1 and par.args[0] is node:
                if isinstance(par.func, ir.Name) \
                        and par.func.id == "len":
                    continue
                if isinstance(par.func, ir.Attribute) \
                        and par.func.attr == "join":
                    continue
                return False
            if isinstance(par, ir.Subscript) and par.value is node \
                    and isinstance(par.ctx, ir.Load):
                continue
            if isinstance(par, ir.For) and par.iter is node:
                continue
            return False
        return True

    def _gen_borrowed_split(self, stmt, name, call, depth):
        """Borrowed-split declaration lines, or None to fall back
        to the owned lowering unchanged."""
        if not self._split_borrow_ok(stmt, name, call, depth):
            return None
        source = call.func.value.id
        pad = "    " * (depth + 1)
        if call.args:
            # The separator evaluates exactly as in the owned
            # path (same temps, same order, same type error); the
            # receiver is a plain name with no side effect, and
            # the analysis already cancelled a separator that
            # mutates the source, so no snapshot is needed.
            lets, refs = self._gen_str_operands(
                [call.args[0]], depth,
                ["split(sep) needs a string separator"])
            body = " ".join(lets + [
                f"__onyx_split_ref({source}.as_str(), {refs[0]}, "
                f"{call.lineno})"])
        else:
            body = f"__onyx_split_ws_ref({source}.as_str())"
        self.c.note_borrowed(stmt, name)
        self.env[name] = ["list_str_ref", depth, name, "local", True]
        # No `mut`: if the whitelist ever missed a mutating use,
        # rustc fails loudly instead of mutating borrowed slices.
        return [f"{pad}let {name}: Vec<&str> = ({{ {body} }});"]

    def _gen_assign(self, stmt, depth):
        if len(stmt.targets) != 1:
            raise err(stmt, "only assignment to one target is supported")
        if isinstance(stmt.targets[0], (ir.Attribute, ir.Subscript)):
            return self._gen_place_assign(stmt, stmt.targets[0],
                                          stmt.value, depth)
        if not isinstance(stmt.targets[0], ir.Name):
            raise err(stmt, "assignment target must be a variable, a "
                            "struct field (t.done = True), a list "
                            "index (xs[i] = v) or a dict key "
                            "(d[key] = v)")
        name = stmt.targets[0].id
        self._declare_check(stmt, name)
        existing = self.env.get(name)
        if existing is not None and len(existing) > 3 and existing[3] in ("loop", "match"):
            raise err(stmt, f'"{name}" is a loop/match variable and '
                            f'cannot be reassigned; use a new variable')
        if existing is not None and len(existing) > 3 and existing[3] == "param_mut":
            raise err(stmt, f'parameter "{name}" is mut and cannot be '
                            f'reassigned; append to it or use a new variable '
                            f'with {name}.copy()')
        self._check_not_iterating(stmt, name, "reassign",
                                  "إعادة إسناد")
        if isinstance(stmt.value, ir.Call):
            borrowed = self._gen_borrowed_split(
                stmt, name, stmt.value, depth)
            if borrowed is not None:
                return borrowed
        expected = existing[0] if existing is not None and existing[1] <= depth else None
        code, t = self.gen_typed_value(stmt.value, depth, expected)
        self._check_list_value(stmt, stmt.value, t)
        if t == "void":
            raise err(stmt, "cannot assign the result of a function that returns nothing")
        if t == "unknown":
            raise err(stmt, f'cannot infer the type of "{name}"; annotate it, '
                            f'e.g. {name}: int = ...')
        pad = "    " * (depth + 1)
        if existing is not None and existing[1] <= depth:
            code = self.coerce(stmt.value, code, t, existing[0])
            while len(existing) < 5:
                existing.append("local" if len(existing) == 3 else True)
            existing[4] = True
            if existing[3] == "poisoned":
                # A sound rebind of the declared type: the
                # name is an ordinary variable from here.
                existing[3] = "local"
            self._note_result_assign(stmt, name, existing[0], depth)
            return [f"{pad}{existing[2]} = {code};"]
        stored = "str" if t == "str_ref" else t
        code = self.coerce(stmt.value, code, t, stored)
        self.env[name] = [stored, depth, name]
        self._note_result_assign(stmt, name, stored, depth)
        return [f"{pad}let mut {name}: {rust_type(stored)} = {code};"]

    def _gen_ann_assign(self, stmt, depth):
        if not isinstance(stmt.target, ir.Name):
            raise err(stmt, "only simple annotated assignment is supported in v0.1")
        name = stmt.target.id
        self._declare_check(stmt, name)
        declared = self.c._annotation(stmt.annotation, stmt)
        pad = "    " * (depth + 1)
        existing = self.env.get(name)
        if existing is not None and len(existing) > 3 and existing[3] in ("param_mut", "loop", "match"):
            raise err(stmt, f'"{name}" cannot be reassigned here; '
                            f'use a new variable')
        if stmt.value is not None:
            self._check_not_iterating(stmt, name, "reassign",
                                      "إعادة إسناد")
        if existing is not None and existing[1] <= depth:
            if existing[0] != declared:
                raise err(stmt, f'"{name}" is already {disp_type(existing[0])}, cannot redeclare as {disp_type(declared)}')
            if stmt.value is None:
                return []
            code, t = self.gen_typed_value(stmt.value, depth, declared)
            self._check_list_value(stmt, stmt.value, t)
            coerced = self.coerce(stmt.value, code, t, declared)
            while len(existing) < 5:
                existing.append("local" if len(existing) == 3 else True)
            existing[4] = True
            if existing[3] == "poisoned":
                existing[3] = "local"
            self._note_result_assign(stmt, name, declared, depth)
            return [f"{pad}{name} = {coerced};"]
        if declared == "list_str" and isinstance(stmt.value, ir.Call):
            # Declared list[str] in ONYX, Vec<&str> in Rust: the
            # internal type never appears in the language.
            borrowed = self._gen_borrowed_split(
                stmt, name, stmt.value, depth)
            if borrowed is not None:
                return borrowed
        self.env[name] = [declared, depth, name, "local", stmt.value is not None]
        if stmt.value is None:
            return [f"{pad}let mut {name}: {rust_type(declared)};"]
        code, t = self.gen_typed_value(stmt.value, depth, declared)
        self._check_list_value(stmt, stmt.value, t)
        if t == "void":
            raise err(stmt, "cannot assign the result of a function that returns nothing")
        self._note_result_assign(stmt, name, declared, depth)
        return [f"{pad}let mut {name}: {rust_type(declared)} = "
                f"{self.coerce(stmt.value, code, t, declared)};"]

    def _gen_aug_assign(self, stmt, depth):
        if isinstance(stmt.target, (ir.Attribute, ir.Subscript)):
            return self._gen_place_aug_assign(stmt, depth)
        if not isinstance(stmt.target, ir.Name):
            raise err(stmt, "+=, -=, ... need a variable, struct field "
                            "or list index target")
        name = stmt.target.id
        entry = self.check_visible(stmt, name, depth)
        if len(entry) > 3 and entry[3] in ("param_mut", "loop", "match"):
            raise err(stmt, f'"{name}" cannot be reassigned here; '
                            f'use a new variable')
        if len(entry) > 4 and not entry[4]:
            raise err(stmt, f'variable "{name}" may be used before it is '
                            f'assigned; assign it on every path first')
        self._check_not_iterating(stmt, name, "mutate", "تعديل")
        pad = "    " * (depth + 1)
        if entry[0] == "str" and isinstance(stmt.op, ir.Add):
            code, t = self.gen_expr(stmt.value, depth)
            if t not in ("str", "str_ref"):
                raise err(stmt, "can only append a string to a string")
            rhs = self._fresh_temp()
            if len(entry) > 3 and entry[3] == "poisoned":
                entry[3] = "local"
            return [f"{pad}{{ let {rhs} = {code}; "
                    f"{entry[2]}.push_str(&*{rhs}); }}"]
        fake = ir.BinOp(left=ir.Name(id=name, ctx=ir.Load()), op=stmt.op,
                         right=stmt.value)
        fake.lineno = stmt.lineno
        fake.col_offset = getattr(stmt, "col_offset", 0)
        fake.left.lineno = stmt.lineno
        fake.left.col_offset = getattr(stmt, "col_offset", 0)
        if getattr(stmt, "_onyx_file_path", None):
            fake._onyx_file_path = stmt._onyx_file_path
        code, t = self.gen_expr(fake, depth)
        coerced = self.coerce(stmt, code, t, entry[0])
        if len(entry) > 3 and entry[3] == "poisoned":
            entry[3] = "local"
        return [f"{pad}{entry[2]} = {coerced};"]


    # -- place assignment (field / index / dict key) -------------------------
    def _root_name(self, node):
        while isinstance(node, (ir.Attribute, ir.Subscript)):
            node = node.value
        return node.id if isinstance(node, ir.Name) else None

    def _fresh_temp(self):
        self._temp_counter += 1
        return f"__onyx_t{self._temp_counter}"

    def _mutated_roots(self, node):
        """Variable roots an expression may mutate: a mut argument
        to a user function, or a mutating method on a place.
        Those are the only mutation channels inside an expression,
        so a borrowed place of any other root can safely be held
        across evaluating this expression, and a borrowed place
        of one of these roots cannot (rustc E0502, and the value
        could change under the borrow)."""
        roots = set()
        mutating = ("append", "insert", "pop", "remove_at",
                    "sort", "reverse", "remove")
        for sub in ir.walk(node):
            if not isinstance(sub, ir.Call):
                continue
            if isinstance(sub.func, ir.Name) and \
                    sub.func.id in self.c.functions:
                sig = self.c.functions[sub.func.id]
                for (_pn, _pt, is_mut), arg in zip(sig.params,
                                                   sub.args):
                    if is_mut and isinstance(arg, ir.Name):
                        roots.add(arg.id)
            elif isinstance(sub.func, ir.Attribute) and \
                    sub.func.attr in mutating:
                root = self._root_name(sub.func.value)
                if root is not None:
                    roots.add(root)
        return roots

    def _place_type(self, node, depth):
        """Type of a readable place chain (variable, struct field,
        list index) rooted at a visible assigned variable, else
        None.  A dict subscript is not a borrowable place (it
        produces a result), and an invalid chain returns None so
        the caller falls through to the usual error generation."""
        if isinstance(node, ir.Name):
            entry = self.env.get(node.id)
            if entry is None or entry[1] > depth:
                return None
            if len(entry) > 4 and not entry[4]:
                return None
            return entry[0]
        if isinstance(node, ir.Attribute):
            base_t = self._place_type(node.value, depth)
            if base_t is None or not _is_struct(base_t):
                return None
            for fname, ftype in \
                    self.c.structs[_type_name(base_t)]["fields"]:
                if fname == node.attr:
                    return ftype
            return None
        if isinstance(node, ir.Subscript):
            if isinstance(node.slice, ir.Slice):
                return None
            base_t = self._place_type(node.value, depth)
            if base_t is None or not _is_list(base_t):
                return None
            return _list_elem(base_t)
        return None

    def _is_place_chain(self, node):
        """Syntactic place chain rooted at a known variable
        (including a final dict subscript, whose production is
        the dict value read)."""
        root = self._root_name(node)
        return root is not None and root in self.env

    def _check_mutable_root(self, stmt, target, depth):
        root = self._root_name(target)
        if root is None:
            raise err(stmt, "this assignment target must start from a "
                            "variable, e.g. t.done = True or xs[i] = v")
        entry = self.check_visible(stmt, root, depth)
        kind = entry[3] if len(entry) > 3 else "local"
        if kind == "param":
            raise err(stmt, f'"{root}" is a read-only parameter here; '
                            f'declare it mut to let this function '
                            f'change the caller value: def f(mut '
                            f'{root}: {disp_type(entry[0])}) / '
                            f'"{root}" للقراءة فقط؛ اكتب mut قبلها')
        if kind == "loop":
            raise err(stmt, f'"{root}" is a loop copy, so changing '
                            f'it would not change the list; copy it '
                            f'to a variable first: x = {root}.copy()')
        # A match binding owns its copy: mutating the binding is
        # explicit and coherent (the matched subject is unchanged).
        self._check_not_iterating(stmt, root, "mutate", "تعديل")
        if len(entry) > 4 and not entry[4]:
            raise err(stmt, f'variable "{root}" may be used before it '
                            f'is assigned; assign it on every path first')
        return entry

    def _target_type(self, stmt, node, depth):
        if isinstance(node, ir.Name):
            return self.check_visible(stmt, node.id, depth)[0]
        if isinstance(node, ir.Attribute):
            t = self._target_type(stmt, node.value, depth)
            if not _is_struct(t):
                raise err(stmt, f"cannot assign a field on a "
                                f"{disp_type(t)}; fields belong to "
                                f"structs")
            for fname, ftype in self.c.structs[_type_name(t)]["fields"]:
                if fname == node.attr:
                    return ftype
            known = ", ".join(f for f, _ in
                              self.c.structs[_type_name(t)]["fields"])
            raise err(stmt, f'struct {disp_type(t)} has no field '
                            f'"{node.attr}"; its fields are: {known}')
        if isinstance(node, ir.Subscript):
            if isinstance(node.slice, ir.Slice):
                raise err(stmt, "slicing is not supported")
            t = self._target_type(stmt, node.value, depth)
            if _is_list(t):
                return _list_elem(t)
            if _is_dict(t):
                return _dict_kv(t)[1]
            raise err(stmt, f"cannot assign an index on a {disp_type(t)}")
        raise err(stmt, "unsupported assignment target")

    def _place_code(self, stmt, node, depth, temps):
        """Rust place expression for a field/index target chain.
        Index expressions are evaluated once into temps (bounds
        checked with the ONYX line); the chain itself is side-effect
        free, so repeating it in .len() is safe."""
        if isinstance(node, ir.Name):
            entry = self.check_visible(stmt, node.id, depth)
            if len(entry) > 3 and entry[3] == "param_mut":
                return f"(*{entry[2]})"
            return entry[2]
        if isinstance(node, ir.Attribute):
            return f"{self._place_code(stmt, node.value, depth, temps)}.{node.attr}"
        if isinstance(node, ir.Subscript):
            base_type = self._target_type(stmt, node.value, depth)
            if _is_dict(base_type):
                raise err(stmt, "assigning through a dict value is "
                                "not supported; read it with match, "
                                "change the copy, and insert it back: "
                                "d[key] = value")
            base = self._place_code(stmt, node.value, depth, temps)
            icode, itype = self.gen_expr(node.slice, depth)
            if itype != "int":
                raise err(stmt, "a list index must be int")
            # The index expression runs into its own temp before
            # the base is borrowed for the bounds check: an index
            # that mutates the root (pts[grow(pts)]) must finish
            # before .len() borrows it, and the bounds check then
            # sees the mutated length, like the Python lookup.
            raw = self._fresh_temp()
            tmp = self._fresh_temp()
            temps.append(f"let {raw} = {icode};")
            temps.append(f"let {tmp} = __onyx_index_usize("
                         f"{base}.len(), {raw}, {node.lineno});")
            return f"{base}[{tmp}]"
        raise err(stmt, "unsupported assignment target")

    def _gen_place_assign(self, stmt, target, value_node, depth):
        pad = "    " * (depth + 1)
        entry = self._check_mutable_root(stmt, target, depth)
        target_type = self._target_type(stmt, target, depth)
        # RHS first, like Python: d[k] = d[k] reads before inserting.
        code, t = self.gen_typed_value(value_node, depth, target_type)
        self._check_container_store(
            stmt, t, "in a list index, dict key or struct field")
        self._check_list_value(stmt, value_node, t)
        code = self.coerce(value_node, code, t, target_type)
        if isinstance(target, ir.Subscript):
            base_type = self._target_type(stmt, target.value, depth)
            if _is_dict(base_type):
                key_type, _v = _dict_kv(base_type)
                # Python order: RHS, then the target chain, then
                # the key, then the store.
                temps = []
                place = self._place_code(stmt, target.value, depth,
                                         temps)
                kcode, ktype = self.gen_expr(target.slice, depth)
                kcode = self.coerce(target.slice, kcode, ktype, key_type)
                val = self._fresh_temp()
                key = self._fresh_temp()
                body = " ".join([f"let {val} = {code};"] + temps + [
                    f"let {key} = {kcode};",
                    f"__onyx_dict_insert(&mut {place}, {key}, "
                    f"{val});"])
                return [f"{pad}{{ {body} }}"]
        temps = []
        place = self._place_code(stmt, target, depth, temps)
        body = " ".join([f"let __onyx_val = {code};"] + temps +
                        [f"{place} = __onyx_val;"])
        return [f"{pad}{{ {body} }}"]

    def _gen_place_aug_assign(self, stmt, depth):
        pad = "    " * (depth + 1)
        target = stmt.target
        self._check_mutable_root(stmt, target, depth)
        target_type = self._target_type(stmt, target, depth)
        if isinstance(target, ir.Subscript):
            base_type = self._target_type(stmt, target.value, depth)
            if _is_dict(base_type):
                raise err(stmt, "augmented assignment on a dict value "
                                "is not supported because the key "
                                "may be missing; read it with match "
                                "on d[key], then insert: d[key] = v")
        if _is_container(target_type) or _is_enum(target_type):
            raise err(stmt, f"augmented assignment is not supported "
                            f"on a {disp_type(target_type)}")
        # Python order, target exactly once: the target chain
        # (indices into temps, bounds checked), the old value,
        # then the RHS, then the store through the same temps.
        # Generating the target again for the store used to run
        # its index expressions a second time.
        temps = []
        place = self._place_code(stmt, target, depth, temps)
        root = self._root_name(target)
        if target_type == "str" and isinstance(stmt.op, ir.Add):
            rhs = self._fresh_temp()
            if root in self._mutated_roots(stmt.value):
                # The RHS may change this very string: Python
                # loaded the old value before the RHS, so snapshot
                # it (a listed copy) and store old + RHS after,
                # instead of push_str onto the changed value --
                # which also borrowed the place across a mut call.
                old = self._fresh_temp()
                kind = "field read" if isinstance(
                    target, ir.Attribute) else "list element read"
                self.c.note_copy(target, kind, "str")
                code, t = self.gen_expr(stmt.value, depth)
                if t not in ("str", "str_ref"):
                    raise err(stmt,
                              "can only append a string to a string")
                val = self._fresh_temp()
                body = " ".join(temps + [
                    f"let {old} = ({place}).clone();",
                    f"let {rhs} = {code};",
                    f"let mut {val} = String::with_capacity("
                    f"{old}.len() + (&*{rhs}).len());",
                    f"{val}.push_str(&{old});",
                    f"{val}.push_str(&*{rhs});",
                    f"{place} = {val};"])
                return [f"{pad}{{ {body} }}"]
            code, t = self.gen_expr(stmt.value, depth)
            if t not in ("str", "str_ref"):
                raise err(stmt, "can only append a string to a string")
            body = " ".join(temps + [
                f"let {rhs} = {code};",
                f"{place}.push_str(&*{rhs});"])
            return [f"{pad}{{ {body} }}"]
        old = self._fresh_temp()
        rhs = self._fresh_temp()
        code, t = self.gen_expr(stmt.value, depth)
        fake = ir.BinOp(left=target, op=stmt.op, right=stmt.value)
        fake.lineno = stmt.lineno
        fake.col_offset = stmt.col_offset
        if getattr(stmt, "_onyx_file_path", None):
            fake._onyx_file_path = stmt._onyx_file_path
        combined, combined_t = self._combine_binop(
            fake, old, target_type, rhs, t)
        combined = self.coerce(stmt, combined, combined_t,
                               target_type)
        val = self._fresh_temp()
        body = " ".join(temps + [
            f"let {old} = {place};",
            f"let {rhs} = {code};",
            f"let {val} = {combined};",
            f"{place} = {val};"])
        return [f"{pad}{{ {body} }}"]

    # -- match ---------------------------------------------------------------
    def _gen_match(self, stmt, depth):
        pad = "    " * (depth + 1)
        code, t = self.gen_expr(stmt.subject, depth)
        if t == "void" or t == "unknown":
            raise err(stmt, "match needs a value: an enum, a result, "
                            "or a scalar")
        if _is_list(t) or _is_dict(t) or _is_struct(t):
            raise err(stmt, f"match on a {disp_type(t)} is not "
                            f"supported; match an enum, a result, or "
                            f"a scalar, and use if for fields")
        # Matching a result variable genuinely handles it -- but
        # only a match that names ok and err (validated below);
        # case _ / a binding name on a result is rejected, so the
        # discharge here cannot swallow an error.
        if _is_result(t):
            self._discharge_result(self._transfer_name(stmt.subject),
                                   "match")
        covered = set()       # enum variants / ok / err / literals
        has_catchall = False
        # A constant subject (Status.done, 3, "a", True) makes the
        # non-matching cases dead: handling a result only there
        # does not discharge it, and those cases do not contribute
        # to the after-match obligation state.
        const_key = None
        if isinstance(stmt.subject, ir.Attribute) and _is_enum(t):
            const_key = f"{disp_type(t)}.{stmt.subject.attr}"
        elif isinstance(stmt.subject, ir.Constant) and isinstance(
                stmt.subject.value, (bool, int, str)):
            v = stmt.subject.value
            const_key = f"lit:{v!r}" if isinstance(v, str) \
                else f"lit:{v}"
        pre_match_env = dict(self.env)
        binding_names = set()
        arms = []
        before = self._assigned_snapshot()
        pending_before = self._pending_snapshot()
        after_sets = []
        case_end_states = []
        const_matched = False
        for case in stmt.body:
            if has_catchall:
                raise err(case, "dead case after a catch-all case "
                                "(case _ or a binding name): it "
                                "already catches every value, so "
                                "this case can never run; remove "
                                "it or move the catch-all last / "
                                "حالة ميتة بعد حالة شاملة: شيلها "
                                "أو حط الشاملة آخر حالة")
            patterns = case.pattern.elts if isinstance(
                case.pattern, ir.Tuple) else [case.pattern]
            rust_patterns = []
            binding = None    # (name, type)
            case_keys = []
            for pattern in patterns:
                rust_pat, key, bind = self._match_pattern(
                    stmt, pattern, t, len(patterns) > 1)
                if key == "wildcard":
                    if len(patterns) > 1:
                        raise err(case, "case _ cannot be inside an "
                                        "or-pattern; give the "
                                        "wildcard its own last case")
                    if _is_result(t):
                        raise err(case, "case _ on a result would "
                                        "silently ignore the error; "
                                        "name both cases: case "
                                        "ok(v) and case err(e) / "
                                        "case _ على result بيبتلع "
                                        "الخطأ بصمت؛ سمِّ ok وerr "
                                        "صراحة")
                    if self._match_already_exhaustive(t, covered):
                        raise err(case, "dead case _: every value "
                                        "is already covered by the "
                                        "cases above, so this "
                                        "wildcard can never run; "
                                        "remove it / حالة _ ميتة: "
                                        "كل القيم متغطية فوق؛ شيلها")
                    has_catchall = True
                elif key is not None:
                    if key in covered:
                        # One spelling for the duplicated case,
                        # whatever the literal: the coverage key
                        # (lit:'abc' / lit:"a'b") is internal,
                        # and repr's quote choice made data.name
                        # appear for one string and vanish for
                        # another.  A string case is the escaped
                        # double-quoted literal (data.name is the
                        # exact string); int/bool/enum/ok/err
                        # keep their plain spelling.
                        if isinstance(pattern, ir.Constant) and \
                                isinstance(pattern.value, str):
                            shown = diagnostics.quote_literal(
                                pattern.value)
                        elif isinstance(pattern, ir.Constant):
                            shown = str(pattern.value)
                        else:
                            shown = key
                        raise err(case, f"duplicate case for "
                                        f"{shown}; each case "
                                        f"must cover something new")
                    covered.add(key)
                if bind is not None:
                    if binding is not None:
                        raise err(case, "a case binds at most one name")
                    binding = bind
                case_keys.append(key)
                rust_patterns.append(rust_pat)
            case_matches_const = const_key is not None and any(
                k in (const_key, "wildcard", None)
                for k in case_keys)
            case_dead = const_key is not None and (
                const_matched or not case_matches_const)
            if case_matches_const:
                const_matched = True
            if binding is not None and not (
                    isinstance(patterns[0], ir.Call)):
                # A plain binding name on a scalar catches every
                # remaining value, like case _.  After complete
                # coverage (case True / case False, or
                # case True | False) it is just as dead as a
                # wildcard there, and is rejected the same way.
                if self._match_already_exhaustive(t, covered):
                    raise err(case, f"dead case {binding[0]}: "
                                    f"every value is already "
                                    f"covered by the cases above, "
                                    f"so this binding case can "
                                    f"never run; remove it / "
                                    f"حالة {binding[0]} ميتة: كل "
                                    f"القيم متغطية فوق؛ شيلها")
                has_catchall = True
            self._assigned_restore(before)
            self.result_pending = dict(pending_before)
            saved = None
            if binding is not None:
                binding_names.add(binding[0])
                bname, btype = binding
                self._declare_check(case, bname)
                saved = self.env.get(bname)
                if saved is not None and saved[1] <= depth:
                    if len(saved) > 3 and saved[3] == "poisoned":
                        self._check_poison_rebind(
                            case, bname, saved[0], btype)
                    else:
                        raise err(case, f'match variable '
                                        f'"{bname}" would shadow '
                                        f'the existing variable; '
                                        f'use a new name')
                self.env[bname] = [btype, depth + 1, bname, "match"]
                if _is_result(btype):
                    # ok(v) where v is itself a result: v starts
                    # pending in this case and must be handled on
                    # every path through the case.
                    self.result_pending[bname] = case
            case_scope = self._scope_snapshot()
            if case_dead:
                self._dead += 1
                try:
                    lines = self.gen_block(case.body, depth + 2)
                finally:
                    self._dead -= 1
            else:
                lines = self.gen_block(case.body, depth + 2)
                case_end_states.append(self._pending_snapshot())
            after_sets.append(self._assigned_snapshot())
            self._scope_restore(case_scope)
            if binding is not None:
                if saved is not None:
                    self.env[binding[0]] = saved
                else:
                    self.env[binding[0]] = [binding[1], depth + 1,
                                            binding[0], "match"]
            arm_pad = "    " * (depth + 2)
            arms.append(f"{arm_pad}{' | '.join(rust_patterns)} => {{")
            arms.extend(lines)
            arms.append(f"{arm_pad}}}")
        # After the match, an obligation is pending if it is
        # pending at the end of ANY case (exactly one case runs).
        if case_end_states:
            self.result_pending = self._pending_union(
                *case_end_states)
        # Bindings end with the match: restore any shadowed entry,
        # otherwise mark the name invisible at every later depth.
        for bname in binding_names:
            if bname in pre_match_env:
                self.env[bname] = pre_match_env[bname]
            elif bname in self.env:
                entry = list(self.env[bname])
                entry[1] = 9999
                self.env[bname] = entry
        # Exhaustiveness: the compiler refuses a missing case.
        if _is_enum(t) and not has_catchall:
            variants = self.c.enums[_type_name(t)]["variants"]
            missing = [v for v in variants
                       if f"{disp_type(t)}.{v}" not in covered]
            if missing:
                raise err(stmt, f"match on {disp_type(t)} is not "
                                f"exhaustive; missing case(s): "
                                + ", ".join(f"{disp_type(t)}.{v}"
                                            for v in missing)
                                + " / الـmatch ناقص حالات؛ ضيف "
                                  "الحالات الناقصة أو case _:")
        if _is_result(t):
            missing = [k for k in ("ok", "err") if k not in covered]
            if missing:
                raise err(stmt, f"match on {disp_type(t)} must handle "
                                f"both ok and err; missing: "
                                + ", ".join(missing)
                                + " / لازم تعالج ok وerr معًا")
        if not _is_enum(t) and not _is_result(t) and not has_catchall:
            raise err(stmt, f"match on a {disp_type(t)} needs a "
                            f"wildcard case _: as the last case, "
                            f"because literals cannot cover every "
                            f"value")
        if t == "str":
            code = f"({code}).as_str()"
        if after_sets:
            merged = after_sets[0]
            for other in after_sets[1:]:
                merged = merged & other
            self._assigned_restore(merged)
        return [f"{pad}match {code} {{"] + arms + [f"{pad}}}"]

    def _match_already_exhaustive(self, t, covered):
        if _is_enum(t):
            variants = self.c.enums[_type_name(t)]["variants"]
            return all(f"{disp_type(t)}.{v}" in covered
                       for v in variants)
        if _is_result(t):
            return {"ok", "err"} <= covered
        if t == "bool":
            return {"lit:True", "lit:False"} <= covered
        return False

    def _match_pattern(self, stmt, pattern, subject_type, in_or):
        """-> (rust_pattern, coverage_key_or_None, binding_or_None)"""
        if isinstance(pattern, ir.Name) and pattern.id == "_":
            return "_", "wildcard", None
        if isinstance(pattern, ir.Call):
            if in_or:
                raise err(pattern, "ok(v)/err(e) cannot be inside an "
                                   "or-pattern; give each its own case")
            func = pattern.func
            if not (isinstance(func, ir.Name)
                    and func.id in ("ok", "err")):
                raise err(pattern, "only ok(v) and err(e) patterns "
                                   "bind a value in a match")
            if not _is_result(subject_type):
                raise err(pattern, f"{func.id}(...) pattern needs a "
                                   f"result subject, not "
                                   f"{disp_type(subject_type)}")
            if len(pattern.args) != 1 or not isinstance(
                    pattern.args[0], ir.Name):
                raise err(pattern, f"write case {func.id}(value): "
                                   f"with one name, or "
                                   f"case {func.id}(_):")
            inner = pattern.args[0].id
            bind_type = (_result_inner(subject_type)
                         if func.id == "ok" else "str")
            rust_ctor = "Ok" if func.id == "ok" else "Err"
            if inner == "_":
                return f"{rust_ctor}(_)", func.id, None
            return f"{rust_ctor}(mut {inner})", func.id, (inner, bind_type)
        if isinstance(pattern, ir.Attribute):
            if not _is_enum(subject_type):
                raise err(pattern, "an Enum.variant pattern needs an "
                                   "enum subject")
            if not (isinstance(pattern.value, ir.Name)
                    and pattern.value.id == _type_name(subject_type)):
                raise err(pattern, f"pattern must name a variant of "
                                   f"{disp_type(subject_type)}, e.g. "
                                   f"case {disp_type(subject_type)}."
                                   f"{self.c.enums[_type_name(subject_type)]['variants'][0]}:")
            variant = pattern.attr
            if variant not in self.c.enums[_type_name(subject_type)]["variants"]:
                known = ", ".join(
                    self.c.enums[_type_name(subject_type)]["variants"])
                raise err(pattern, f'enum {disp_type(subject_type)} '
                                   f'has no variant "{variant}"; '
                                   f'its variants are: {known}')
            return (f"{_type_name(subject_type)}::{variant}",
                    f"{disp_type(subject_type)}.{variant}", None)
        if isinstance(pattern, ir.Constant):
            v = pattern.value
            if isinstance(v, bool):
                if subject_type != "bool":
                    raise err(pattern, "a True/False pattern needs a "
                                       "bool subject")
                return ("true" if v else "false"), f"lit:{v}", None
            if isinstance(v, int):
                if subject_type != "int":
                    raise err(pattern, "an int pattern needs an int "
                                       "subject")
                if not (-(2 ** 63) <= v <= 2 ** 63 - 1):
                    raise err(pattern, "int pattern is outside the "
                                       "i64 range")
                return (f"{v}i64" if v != -(2 ** 63) else "i64::MIN",
                        f"lit:{v}", None)
            if isinstance(v, str):
                if subject_type not in ("str", "str_ref"):
                    raise err(pattern, "a string pattern needs a str "
                                       "subject")
                # Subject code is a String; match on its &str view is
                # handled by the caller shape below.
                return (rust_str_literal(v), f"lit:{v!r}", None)
            raise err(pattern, "unsupported literal pattern; use an "
                               "int, string, True or False literal, "
                               "or _")
        if isinstance(pattern, ir.Name):
            if in_or:
                raise err(pattern, "a binding name cannot be inside "
                                   "an or-pattern")
            if _is_enum(subject_type):
                # An unqualified name here is a binding that
                # catches EVERY variant, disguised as one case --
                # `case todo:` does not mean Status.todo.  Reject
                # explicitly and point at the qualified form.
                variants = self.c.enums[_type_name(subject_type)][
                    "variants"]
                hint = (f"write case {disp_type(subject_type)}."
                        f"{pattern.id}: for that variant"
                        if pattern.id in variants else
                        f"write case {disp_type(subject_type)}."
                        f"{variants[0]}: (qualified) for a variant")
                raise err(pattern, f'unqualified binding pattern '
                                   f'"{pattern.id}" on a '
                                   f'{disp_type(subject_type)} '
                                   f'would catch every variant, '
                                   f'not just one case; {hint}, or '
                                   f'case _: to catch the rest '
                                   f'explicitly / نمط "{pattern.id}" '
                                   f'غير المؤهل يبتلع كل حالات '
                                   f'{disp_type(subject_type)}؛ '
                                   f'اكتب '
                                   f'{disp_type(subject_type)}.'
                                   f'{pattern.id if pattern.id in variants else variants[0]} '
                                   f'أو case _: صراحة')
            if _is_result(subject_type):
                raise err(pattern, f'binding pattern "{pattern.id}" '
                                   f'on a {disp_type(subject_type)} '
                                   f'would catch ok and err '
                                   f'together and silently ignore '
                                   f'the error; write case ok(v) '
                                   f'and case err(e) / نمط ربط على '
                                   f'result يبتلع ok وerr معًا؛ '
                                   f'اكتب case ok(v) وcase err(e)')
            bind_type = "str_ref" if subject_type in ("str", "str_ref") \
                else subject_type
            return f"mut {pattern.id}", None, (pattern.id, bind_type)
        raise err(pattern, "unsupported case pattern")

    def _gen_return(self, stmt, depth):
        pad = "    " * (depth + 1)
        if self.in_test:
            if stmt.value is not None:
                raise err(stmt, "a test cannot return a value; use assert")
            if not self._dead:
                self._exit_states.append(self._pending_snapshot())
            return [f"{pad}return;"]
        if self.fn_name == "<main>":
            raise err(stmt, "return is not allowed in top-level code")
        if self.ret_type == "void":
            if stmt.value is not None:
                raise err(stmt, f'function "{self.fn_display}" returns nothing, '
                                f'but this return has a value')
            if not self._dead:
                self._exit_states.append(self._pending_snapshot())
            return [f"{pad}return;"]
        if stmt.value is None:
            raise err(stmt, f'function "{self.fn_display}" must return a {disp_type(self.ret_type)}')
        # Move a local list/dict out (Claude fix 3): `return xs`
        # where xs is a local variable transfers ownership to the
        # caller with no .copy() and no generated clone.  This is
        # safe exactly because return is the last use on this path
        # and a local has no other live alias: assignment aliasing
        # (ys = xs) is rejected, storing xs in a container/field
        # is rejected, and a non-mut parameter receives a clone
        # while a mut parameter cannot retain it.  A parameter
        # itself is NOT moved: in Python `return xs` there aliases
        # the caller's list, so it still needs return xs.copy()
        # (the differential gate case), and so do match/loop
        # bindings and a list currently being iterated (the loop
        # borrows it; return xs.copy() there).
        move = None
        if isinstance(stmt.value, ir.Name) \
                and stmt.value.id in self.env \
                and stmt.value.id not in self.iterating:
            entry = self.env[stmt.value.id]
            kind = entry[3] if len(entry) > 3 else "local"
            if kind == "local" and (_is_list(entry[0])
                                    or _is_dict(entry[0])):
                move = self.check_visible(stmt.value,
                                          stmt.value.id, depth)
                if len(move) > 4 and not move[4]:
                    raise err(stmt.value,
                              f'variable "{stmt.value.id}" may be '
                              f'used before it is assigned; assign '
                              f'it on every path first')
        if move is not None:
            self._reads.add(stmt.value.id)
            code, t = move[2], move[0]
        else:
            code, t = self.gen_typed_value(stmt.value, depth,
                                           self.ret_type)
            # Returning a result/struct variable transfers it to
            # the caller (value semantics; generated Rust
            # clones), so no .copy() is needed here: return r /
            # return t.  Returning a list/dict parameter (or
            # binding) stays rejected -- in Python that aliases
            # the caller's list, so the copy must be written
            # (return xs.copy()), exactly as in assignment.
            if not (isinstance(stmt.value, ir.Name)
                    and (_is_result(t) or _is_struct(t))):
                self._check_list_value(stmt, stmt.value, t)
        code = self.coerce(stmt.value, code, t, self.ret_type)
        if _is_result(t):
            # Returning the result transfers the obligation to the
            # caller, who must handle the returned value.
            self._discharge_result(self._transfer_name(stmt.value),
                                   "return")
        if not self._dead:
            # Any other result still pending on a path reaching
            # this return is ignored by that path (checked in
            # finish()).
            self._exit_states.append(self._pending_snapshot())
        if not self.ensures:
            return [f"{pad}return {code};"]
        lines = [f"{pad}{{",
                 f"{pad}    let __onyx_result: {rust_type(self.ret_type)} = {code};"]
        for cond_code, msg, sites in self.ensures:
            # One injection of the condition code, so one more
            # set of its copy sites in the report (see
            # _gen_function).  Recording here, inside gen_block,
            # also means loop-body regeneration rolls a discarded
            # pass's injections back with the rest of its sites.
            self.c.copy_sites.extend(sites)
            lines.append(f"{pad}    if !({cond_code}) "
                         f"{{ __onyx_fail({rust_str_literal(msg)}); }}")
        lines.append(f"{pad}    return __onyx_result;")
        lines.append(f"{pad}}}")
        return lines

    def _gen_propagate(self, node, depth):
        """expr? -- error propagation (Claude fix 2, decision 5).

        Design (SPEC.md): `expr?` where expr is result[T] evaluates
        to the ok value T; on err(e) it returns err(e) from the
        current function immediately, exactly as if the programmer
        had written the ok/err match and `return err(e)` in the err
        case.  It is not an exception and not a silent ignore: the
        err stays a value in the current function's result return
        type, visible in its signature, and the caller must still
        handle it.  Therefore the current function must itself
        return a result[...] (any inner type: err is always str, so
        result[int] may propagate a result[str]'s err); anywhere
        else -- a non-result return, main/top-level, an embedded
        test, a contract -- it is rejected explicitly with the
        fix, never dropped.  The operand must be a result; a plain
        value has no err to propagate.  Ensures checks run on the
        propagated err return exactly as on a written return, and
        any other result still pending at this point is ignored by
        the err path, so it is recorded as an exit state and
        rejected by finish() like at a return."""
        fix_en = ("annotate the function -> result[...] so the err "
                  "can propagate to the caller, or match the result "
                  "here with case ok(v) / case err(e)")
        fix_ar = ("اعلن إرجاع الدالة -> result[...] عشان الـerr "
                  "يتنشر للمستدعي، أو عالِج الـresult هنا بـmatch "
                  "ok/err")
        if self.in_contract:
            raise err(node, "error propagation with ? is not allowed "
                            "in a contract (requires/ensures); a "
                            "contract is a bool condition, so use "
                            "is_ok(r) / is_err(r) / ok_or(r, fallback) "
                            "there / علامة ? مش مسموحة في العقد؛ "
                            "استعمل is_ok/is_err/ok_or هناك",
                      fix_en="use is_ok(r) / is_err(r) / "
                             "ok_or(r, fallback) in the contract",
                      fix_ar="استعمل is_ok/is_err/ok_or في العقد")
        if self.in_test:
            raise err(node, "error propagation with ? cannot leave "
                            "an embedded test (a test returns no "
                            "result); match the result and assert on "
                            "ok/err / علامة ? ما تقدرش تخرج من "
                            "اختبار مدمج؛ عالِج الـresult بـmatch "
                            "واعمل assert",
                      fix_en="match the result with case ok(v) / "
                             "case err(e) and assert on each case",
                      fix_ar="عالِج الـresult بـmatch واعمل assert "
                             "على كل حالة")
        if self.fn_name == "<main>" or not _is_result(self.ret_type):
            where = ("top-level code" if self.fn_name == "<main>"
                     else f'function "{self.fn_display}" returns '
                          f'{disp_type(self.ret_type)}')
            raise err(node, f"error propagation with ? needs the "
                            f"current function to return a result, "
                            f"but {where}, so there is nowhere for "
                            f"the err to propagate to / علامة ? "
                            f"محتاجة الدالة الحالية ترجع result "
                            f"عشان الـerr يتنشر للمستدعي",
                      fix_en=fix_en, fix_ar=fix_ar)
        code, t = self.gen_expr(node.value, depth)
        if not _is_result(t):
            raise err(node, f"error propagation with ? needs a "
                            f"result value, got {disp_type(t)}; "
                            f"there is no err to propagate / علامة "
                            f"? محتاجة قيمة result، مش "
                            f"{disp_type(t)}",
                      fix_en="remove the ?, or apply it to a "
                             "result value (a call returning "
                             "result[...], d[key], parse_int(...))",
                      fix_ar="شيل علامة ?، أو حطها على قيمة "
                             "result")
        # Propagating handles this result genuinely: ok continues
        # here, err returns to the caller who must handle it.
        self._discharge_result(self._transfer_name(node.value),
                               "propagate")
        if not self._dead:
            self._exit_states.append(self._pending_snapshot())
        if not self.ensures:
            return (f"(match {code} {{ Ok(__onyx_v) => __onyx_v, "
                    f"Err(__onyx_e) => return Err(__onyx_e) }})",
                    _result_inner(t))
        checks = []
        for cond_code, msg, sites in self.ensures:
            self.c.copy_sites.extend(sites)
            checks.append(
                f"if !({cond_code}) "
                f"{{ __onyx_fail({rust_str_literal(msg)}); }}")
        return (f"(match {code} {{ Ok(__onyx_v) => __onyx_v, "
                f"Err(__onyx_e) => {{ "
                f"let __onyx_result: {rust_type(self.ret_type)} = "
                f"Err(__onyx_e); {' '.join(checks)} "
                f"return __onyx_result; }} }})",
                _result_inner(t))

    def _gen_condition(self, stmt, depth, kind):
        """(cond_code, const_or_None) for an if/while header.

        In collect mode a broken header is recorded and the
        body is still checked as live code, so header errors
        do not hide independent body errors; build raises.
        """
        snap = self._collect_snapshot(stmt) \
            if self.c.collect_errors else None
        try:
            cond, t = self.gen_expr(stmt.test, depth)
            if t != "bool":
                raise err(stmt, f"a{'' if kind == 'while' else 'n'} "
                                f"{kind} condition must be bool "
                                f"(write an explicit comparison)")
        except OnyxError as e:
            if not self.c.collect_errors:
                raise
            self._collect_restore(snap)
            # A header that only fails on a poisoned name is
            # the earlier failure's cascade; the body is still
            # checked below for independent errors.
            if not self._is_poisoned_undefined(
                    e, self._collect_poisoned):
                self.c._collect_error(e)
            return "true", None
        const = stmt.test.value if isinstance(
            stmt.test, ir.Constant) and isinstance(
            stmt.test.value, bool) else None
        return cond, const

    def _gen_if(self, stmt, depth):
        pad = "    " * (depth + 1)
        cond, const = self._gen_condition(stmt, depth, "if")
        before = self._assigned_snapshot()
        scope_before = self._scope_snapshot()
        pending_before = self._pending_snapshot()
        lines = [f"{pad}if {cond} {{"]
        if const is False:
            self._dead += 1
            try:
                lines.extend(self.gen_block(stmt.body, depth + 1))
            finally:
                self._dead -= 1
        else:
            lines.extend(self.gen_block(stmt.body, depth + 1))
        after_body = self._assigned_snapshot()
        pending_body = self._pending_snapshot()
        self._scope_restore(scope_before)
        self._assigned_restore(before)
        self.result_pending = dict(pending_before)
        if stmt.orelse:
            if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ir.If):
                if const is True:
                    self._dead += 1
                    try:
                        inner = self._gen_if(stmt.orelse[0], depth)
                    finally:
                        self._dead -= 1
                else:
                    inner = self._gen_if(stmt.orelse[0], depth)
                inner[0] = f"{pad}}} else " + inner[0].strip()
                lines.extend(inner)
                after_else = self._assigned_snapshot()
                pending_else = self._pending_snapshot()
                # Assigned-ness stays conservative (rustc definite
                # assignment does not prune constant branches);
                # only the obligation state uses the constant.
                self._assigned_restore(after_body & after_else)
                if const is True:
                    self.result_pending = pending_body
                elif const is False:
                    self.result_pending = pending_else
                else:
                    # Pending if pending at the end of either
                    # branch: handling in one branch only leaves
                    # the other path ignoring the error.
                    self.result_pending = self._pending_union(
                        pending_body, pending_else)
                return lines
            lines.append(f"{pad}}} else {{")
            if const is True:
                self._dead += 1
                try:
                    lines.extend(self.gen_block(stmt.orelse, depth + 1))
                finally:
                    self._dead -= 1
            else:
                lines.extend(self.gen_block(stmt.orelse, depth + 1))
            after_else = self._assigned_snapshot()
            pending_else = self._pending_snapshot()
            self._scope_restore(scope_before)
            self._assigned_restore(after_body & after_else)
            if const is True:
                self.result_pending = pending_body
            elif const is False:
                self.result_pending = pending_else
            else:
                self.result_pending = self._pending_union(
                    pending_body, pending_else)
        else:
            if const is True:
                self._assigned_restore(before)
                self.result_pending = pending_body
            elif const is False:
                self._assigned_restore(before)
                self.result_pending = dict(pending_before)
            else:
                self._assigned_restore(before)
                # No else: the skip path keeps entry obligations.
                self.result_pending = self._pending_union(
                    pending_body, pending_before)
        lines.append(f"{pad}}}")
        return lines

    def _gen_for(self, stmt, depth):
        if not isinstance(stmt.target, ir.Name):
            raise err(stmt, "for loop variable must be a plain name in v0.1")
        if stmt.orelse:
            raise err(stmt, "for/else is not supported in v0.1")
        var = stmt.target.id
        self._declare_check(stmt, var)
        previous = self.env.get(var)
        poison_type = None
        if previous is not None and previous[1] <= depth:
            if len(previous) > 3 and previous[3] == "poisoned":
                poison_type = previous[0]
            else:
                raise err(stmt, f'loop variable "{var}" would '
                                f'shadow the existing variable; '
                                f'use a new name')
        pad = "    " * (depth + 1)
        header = None
        var_type = None
        if (isinstance(stmt.iter, ir.Call) and isinstance(stmt.iter.func, ir.Name)
                and stmt.iter.func.id == "range"):
            header, var_type = self._range_header(stmt, var, depth)
        else:
            # keys()/values() are iteration views, not list
            # values: only the direct for-head expression may
            # produce one.  Mark exactly that node while it is
            # generated; a keys()/values() nested inside it
            # (d.keys().copy(), rows[len(d.keys())]) or anywhere
            # else is rejected in _gen_method_call, because a
            # stored view would silently snapshot where CPython
            # keeps a live view (vs = d.values(); d["b"] = ...
            # then iterating vs, or len(ks) after inserting).
            previous_view = self._dict_view_node
            if (isinstance(stmt.iter, ir.Call)
                    and isinstance(stmt.iter.func, ir.Attribute)
                    and stmt.iter.func.attr in ("keys", "values")):
                self._dict_view_node = id(stmt.iter)
            try:
                code, t, is_ref = self.gen_borrow(stmt.iter, depth)
            finally:
                self._dict_view_node = previous_view
            if _is_dict(t):
                # Keys in insertion order; borrowed iteration
                # clones each key only when the key type needs it.
                var_type = _dict_kv(t)[0]
                if is_ref:
                    if _needs_clone(var_type):
                        self.c.note_copy(stmt,
                                         "dict key read", var_type)
                        header = (f"for {var} in ({code}).iter()"
                                  f".map(|__p| __p.0.clone()) {{")
                    else:
                        header = (f"for {var} in ({code}).iter()"
                                  f".map(|__p| __p.0) {{")
                else:
                    header = (f"for {var} in ({code}).into_iter()"
                              f".map(|__p| __p.0) {{")
                lines = [f"{pad}{header}"]
            elif _is_list(t):
                elem = _list_elem(t)
                if elem == "str":
                    header = f"for {var} in ({code}).iter() {{"
                    var_type = "str_ref"
                    lines = [f"{pad}{header}",
                             f"{pad}    let {var}: &str = {var}.as_str();"]
                elif elem == "str_ref":
                    # Borrowed split parts: the element already is
                    # a &str, so iteration copies only the
                    # reference -- no clone, no report site.
                    header = f"for {var} in ({code}).iter() {{"
                    var_type = "str_ref"
                    lines = [f"{pad}{header}",
                             f"{pad}    let {var}: &str = *{var};"]
                elif elem in ("int", "float", "bool") or _is_enum(elem):
                    header = f"for {var} in ({code}).iter() {{"
                    var_type = elem
                    lines = [f"{pad}{header}",
                             f"{pad}    let {var}: {rust_type(elem)} = *{var};"]
                else:
                    # Composite elements are owned copies; changing
                    # the loop variable cannot change the list.
                    # Borrowed iteration clones each element (listed
                    # in the copy report), never the whole list.
                    if is_ref:
                        self.c.note_copy(stmt,
                                         "list element read", elem)
                        header = (f"for {var} in ({code}).iter()"
                                  f".cloned() {{")
                    else:
                        header = f"for {var} in ({code}).into_iter() {{"
                    var_type = elem
                    lines = [f"{pad}{header}"]
            else:
                raise err(stmt, f"for can iterate over range(...), a "
                                f"list, or dict keys, not {disp_type(t)}")
            self._check_poison_rebind(
                stmt, var, poison_type, var_type)
            self.env[var] = [var_type, depth + 1, var, "loop"]
            root = self._root_name(stmt.iter)
            if root is None and isinstance(stmt.iter, ir.Call) \
                    and isinstance(stmt.iter.func, ir.Attribute) \
                    and stmt.iter.func.attr in ("keys", "values"):
                # d.keys() / d.values() (and b.d.values()) iterate
                # a collected snapshot in generated code, but in
                # Python they are live views: mutating the dict
                # during iteration raises RuntimeError there, so
                # the same explicit guard as direct dict iteration
                # applies to the dict's root variable.  A fresh
                # dict (make().values(), d.copy().values()) has
                # no root variable and needs no guard.
                root = self._root_name(stmt.iter.func.value)
            if root is not None:
                self.iterating.append(root)
            guaranteed = (
                (isinstance(stmt.iter, ir.List) and bool(stmt.iter.elts))
                or (isinstance(stmt.iter, ir.Dict)
                    and bool(stmt.iter.keys)))
            try:
                lines.extend(self._gen_loop_body(
                    stmt.body, depth, loop_var=var,
                    loop_var_type=var_type, loop_node=stmt,
                    guaranteed_once=guaranteed))
            finally:
                if root is not None:
                    self.iterating.pop()
            lines.append(f"{pad}}}")
            self._restore_loop_var(var, previous, var_type, depth)
            return lines
        self._check_poison_rebind(stmt, var, poison_type, var_type)
        lines = [f"{pad}{header}"]
        self.env[var] = [var_type, depth + 1, var, "loop"]
        range_args = [_int_literal(a) for a in stmt.iter.args]
        guaranteed = False
        if all(a is not None for a in range_args):
            if len(range_args) == 1:
                guaranteed = range_args[0] > 0
            elif len(range_args) >= 2:
                guaranteed = range_args[1] > range_args[0]
        lines.extend(self._gen_loop_body(
            stmt.body, depth, loop_var=var,
            loop_var_type=var_type, loop_node=stmt,
            guaranteed_once=guaranteed))
        lines.append(f"{pad}}}")
        self._restore_loop_var(var, previous, var_type, depth)
        return lines

    def _restore_loop_var(self, var, previous, var_type, depth):
        if previous is not None:
            self.env[var] = previous
        else:
            # Not visible after the loop at any later depth.
            self.env[var] = [var_type, 9999, var, "loop"]

    def _range_header(self, stmt, var, depth):
        call = stmt.iter
        if call.keywords or not (1 <= len(call.args) <= 3):
            raise err(stmt, "range takes range(end), range(start, end) or "
                            "range(start, end, step)")
        codes = []
        for a in call.args:
            code, t = self.gen_expr(a, depth)
            if t != "int":
                raise err(stmt, "range arguments must be int")
            codes.append(code)
        if len(codes) == 1:
            start, end, step = "0", codes[0], None
        elif len(codes) == 2:
            start, end, step = codes[0], codes[1], None
        else:
            start, end = codes[0], codes[1]
            step_node = call.args[2]
            if not (isinstance(step_node, ir.Constant)
                    and isinstance(step_node.value, int)
                    and not isinstance(step_node.value, bool)
                    and step_node.value > 0):
                raise err(stmt, "range step must be a positive int literal in v0.1")
            step = str(step_node.value)
        if step:
            return (f"for {var} in ({start}..{end}).step_by({step} as usize) {{", "int")
        return (f"for {var} in {start}..{end} {{", "int")

    # -- expressions ------------------------------------------------------------
    def gen_expr(self, node, depth, expected=None):
        if isinstance(node, ir.Constant):
            return self._gen_constant(node)
        if isinstance(node, ir.Name):
            entry = self.check_visible(node, node.id, depth)
            if len(entry) > 4 and not entry[4]:
                raise err(node, f'variable "{node.id}" may be used before it '
                                f'is assigned; assign it on every path first')
            self._reads.add(node.id)
            # A mere read does NOT handle a result (decision 5):
            # copying it, comparing it or storing it leaves the
            # obligation pending.  Only match / return / passing
            # to a handler discharges it (see _discharge_result).
            code = entry[2]
            if len(entry) > 3 and entry[3] == "param_mut":
                code = f"(*{code}).clone()"
                self.c.note_copy(node, "mut-parameter read",
                                 entry[0])
            elif _needs_clone(entry[0]):
                code = f"{code}.clone()"  # value semantics; see SPEC.md
                self.c.note_copy(node, "implicit read", entry[0])
            return code, entry[0]
        if isinstance(node, ir.BinOp):
            return self._gen_binop(node, depth)
        if isinstance(node, ir.UnaryOp):
            return self._gen_unary(node, depth)
        if isinstance(node, ir.BoolOp):
            parts = []
            after_first = None
            dead_rest = False
            for i, v in enumerate(node.values):
                if dead_rest:
                    self._dead += 1
                    try:
                        code, t = self.gen_expr(v, depth)
                    finally:
                        self._dead -= 1
                else:
                    code, t = self.gen_expr(v, depth)
                if t != "bool":
                    raise err(node, "and/or need bool operands in v0.1 "
                                    "(no Python-style truthiness)")
                parts.append(f"({code})")
                if i == 0:
                    after_first = self._pending_snapshot()
                if (isinstance(v, ir.Constant)
                        and isinstance(v.value, bool)
                        and ((isinstance(node.op, ir.And)
                              and v.value is False)
                             or (isinstance(node.op, ir.Or)
                                 and v.value is True))):
                    dead_rest = True
            if after_first is not None and len(node.values) > 1:
                # Short-circuit: later operands may not run, so a
                # result handled only there is still pending on
                # the path that skips them.
                self.result_pending = self._pending_union(
                    after_first, self.result_pending)
            joiner = " && " if isinstance(node.op, ir.And) else " || "
            return "(" + joiner.join(parts) + ")", "bool"
        if isinstance(node, ir.Compare):
            return self._gen_compare(node, depth)
        if isinstance(node, ir.IfExp):
            cond, t = self.gen_expr(node.test, depth)
            if t != "bool":
                raise err(node, "a conditional expression needs a bool condition")
            pending_before = self._pending_snapshot()
            const = node.test.value if isinstance(
                node.test, ir.Constant) and isinstance(
                node.test.value, bool) else None
            if const is False:
                self._dead += 1
                try:
                    a_code, a_t = self.gen_typed_value(
                        node.body, depth, expected)
                finally:
                    self._dead -= 1
            else:
                a_code, a_t = self.gen_typed_value(
                    node.body, depth, expected)
            pending_body = self._pending_snapshot()
            self.result_pending = dict(pending_before)
            if const is True:
                self._dead += 1
                try:
                    b_code, b_t = self.gen_typed_value(
                        node.orelse, depth, expected)
                finally:
                    self._dead -= 1
            else:
                b_code, b_t = self.gen_typed_value(
                    node.orelse, depth, expected)
            if const is True:
                self.result_pending = pending_body
            elif const is not False:
                # Exactly one branch runs: pending if in either.
                self.result_pending = self._pending_union(
                    pending_body, self.result_pending)
            if a_t == b_t:
                return f"(if {cond} {{ {a_code} }} else {{ {b_code} }})", a_t
            if {a_t, b_t} == {"str", "str_ref"}:
                # One branch borrows (a split part, a list[str]
                # loop variable, a match binding) and the other
                # owns: the ONYX type of both is str, so this is
                # not a type error.  Materialize only the borrowed
                # branch, inside that branch, listed in the copy
                # report by coerce -- the owned program and the
                # borrowed program then produce the same value.
                # (Both branches borrowed stays str_ref above; the
                # storing context materializes it once.)
                if a_t == "str_ref":
                    a_code = self.coerce(node.body, a_code, a_t, "str")
                else:
                    b_code = self.coerce(node.orelse, b_code, b_t,
                                         "str")
                return (f"(if {cond} {{ {a_code} }} "
                        f"else {{ {b_code} }})"), "str"
            if {a_t, b_t} == {"list_str", "list_str_ref"}:
                # Same unification for the borrowed split list
                # itself.  The escape whitelist normally cancels
                # the borrowing before a parts value can reach a
                # conditional branch, so this is a safety net: if
                # it ever does, the parts materialize as a listed
                # copy instead of a spurious "list[str] and
                # list[str]" rejection.
                if a_t == "list_str_ref":
                    a_code = self.coerce(node.body, a_code, a_t,
                                         "list_str")
                else:
                    b_code = self.coerce(node.orelse, b_code, b_t,
                                         "list_str")
                return (f"(if {cond} {{ {a_code} }} "
                        f"else {{ {b_code} }})"), "list_str"
            if {a_t, b_t} == {"int", "float"}:
                self.coerce(node, a_code, a_t, "float")  # raises fix-it error
                self.coerce(node, b_code, b_t, "float")
            raise err(node, f"conditional branches have different types: {disp_type(a_t)} and {disp_type(b_t)}")
        if isinstance(node, ir.JoinedStr):
            return self._gen_fstring(node, depth)
        if isinstance(node, ir.List):
            return self._gen_list(node, depth, expected)
        if isinstance(node, ir.Dict):
            return self._gen_dict(node, depth, expected)
        if isinstance(node, ir.Attribute):
            return self._gen_attribute(node, depth)
        if isinstance(node, ir.Subscript):
            return self._gen_index(node, depth)
        if isinstance(node, ir.Call):
            return self._gen_call(node, depth, expected)
        if isinstance(node, ir.Propagate):
            return self._gen_propagate(node, depth)
        raise err(node, f"unsupported: {_friendly(node)} "
                        f"(see SPEC.md for the supported subset)")

    def _gen_attribute(self, node, depth):
        # Enum.variant
        if isinstance(node.value, ir.Name) and \
                node.value.id in self.c.enums and \
                node.value.id not in self.env:
            variants = self.c.enums[node.value.id]["variants"]
            if node.attr not in variants:
                raise err(node, f'enum {self.c._display_name(node.value.id)} '
                                f'has no variant "{node.attr}"; its '
                                f'variants are: {", ".join(variants)}')
            return (f"{node.value.id}::{node.attr}",
                    self.c._type_str("enum", node.value.id))
        if self._place_type(node, depth) is not None:
            # A field place (bx.name, pts[j].x, rows[i].items):
            # borrow the place, sequencing its index expressions
            # into temps first, and clone only the field when the
            # value escapes.  pts[grow(pts)].x evaluates grow into
            # a temp before any borrow of pts is formed.
            fcode, ftype, fref = self.gen_borrow(node, depth)
            if _needs_clone(ftype) and fref:
                self.c.note_copy(node, "field read", ftype)
                return f"({fcode}).clone()", ftype
            return fcode, ftype
        code, t, is_ref = self.gen_borrow(node.value, depth)
        if _is_struct(t):
            for fname, ftype in self.c.structs[_type_name(t)]["fields"]:
                if fname == node.attr:
                    field_code = f"({code}).{fname}"
                    if _needs_clone(ftype):
                        # Borrowed struct: clone only the field.
                        # Owned temporary struct: move the field.
                        if is_ref:
                            field_code = f"({field_code}).clone()"
                            self.c.note_copy(node, "field read",
                                             ftype)
                    return field_code, ftype
            known = ", ".join(f for f, _ in
                              self.c.structs[_type_name(t)]["fields"])
            raise err(node, f'struct {disp_type(t)} has no field '
                            f'"{node.attr}"; its fields are: {known}')
        raise err(node, f"a {disp_type(t)} has no field .{node.attr}; "
                        f"fields belong to structs, variants to enums "
                        f"(Enum.variant)")

    def _gen_dict(self, node, depth, expected=None):
        if any(k is None for k in node.keys):
            raise err(node, "dict unpacking {**d} is not supported; "
                            "insert keys explicitly with d[key] = value")
        if not node.keys:
            if expected is not None and _is_dict(expected):
                k, v = _dict_kv(expected)
                return (f"Vec::<({rust_type(k)}, {rust_type(v)})>::new()",
                        expected)
            raise err(node, "an empty dict needs a declared type, "
                            "e.g. d: dict[str, int] = {}")
        expected_kv = _dict_kv(expected) if expected and _is_dict(expected) \
            else (None, None)
        pairs, key_type, val_type = [], None, None
        seen_const_keys = set()
        for key_node, val_node in zip(node.keys, node.values):
            if isinstance(key_node, ir.Constant) and isinstance(
                    key_node.value, (str, int, bool)):
                marker = (type(key_node.value).__name__, key_node.value)
                if marker in seen_const_keys:
                    raise err(key_node, f"duplicate dict key "
                                        f"{key_node.value!r} in one "
                                        f"literal; keep one entry")
                seen_const_keys.add(marker)
            kcode, ktype = self.gen_typed_value(key_node, depth,
                                                expected_kv[0])
            if ktype == "str_ref":
                kcode = self.coerce(key_node, kcode, ktype, "str")
                ktype = "str"
            if ktype not in ("int", "str", "bool"):
                raise err(key_node, f"a dict key must be int, str or "
                                    f"bool, not {disp_type(ktype)}")
            vcode, vtype = self.gen_typed_value(val_node, depth,
                                                expected_kv[1])
            if vtype == "str_ref":
                vcode = self.coerce(val_node, vcode, vtype, "str")
                vtype = "str"
            if vtype in ("void", "unknown"):
                raise err(val_node, "a dict value needs a real type")
            self._check_container_store(node, vtype, "in a dict")
            self._check_list_value(node, val_node, vtype)
            if key_type is None:
                key_type, val_type = ktype, vtype
            elif ktype != key_type or vtype != val_type:
                raise err(node, f"a dict holds one key type and one "
                                f"value type; found "
                                f"dict[{disp_type(key_type)}, "
                                f"{disp_type(val_type)}] and "
                                f"dict[{disp_type(ktype)}, "
                                f"{disp_type(vtype)}]")
            pairs.append((kcode, vcode))
        inserts = " ".join(
            f"__onyx_dict_insert(&mut __onyx_d, {k}, {v});"
            for k, v in pairs)
        code = (f"{{ let mut __onyx_d: Vec<({rust_type(key_type)}, "
                f"{rust_type(val_type)})> = Vec::new(); {inserts} "
                f"__onyx_d }}")
        return code, f"dict<{key_type},{val_type}>"

    def _gen_constant(self, node):
        v = node.value
        if isinstance(v, bool):
            return ("true" if v else "false"), "bool"
        if isinstance(v, int):
            if not (-(2 ** 63) <= v <= 2 ** 63 - 1):
                raise err(node, "int literal is outside the i64 range")
            return f"{v}i64", "int"
        if isinstance(v, float):
            if v != v:
                return "f64::NAN", "float"
            if v == float("inf"):
                return "f64::INFINITY", "float"
            if v == float("-inf"):
                return "f64::NEG_INFINITY", "float"
            return f"{v!r}f64", "float"
        if isinstance(v, str):
            if any(0xD800 <= ord(c) <= 0xDFFF for c in v):
                raise err(node, "lone surrogate in string literal is not "
                                "supported", hint="surrogate")
            return f"{rust_str_literal(v)}.to_string()", "str"
        raise err(node, f"unsupported literal: {v!r}")

    def _sign_proves_floor(self, node):
        """True when operand signs prove truncating == floor semantics.

        Cases: dividend >= 0 with divisor > 0; dividend == 0 with a
        proven-nonzero divisor; dividend <= 0 with a literal divisor
        <= -2 (a variable negative divisor could be -1, and
        i64::MIN // -1 / % -1 must keep the helper's clear handling
        instead of Rust's overflow panic).
        """
        a = self.c.sign_of(node.left, self.var_signs)
        b = self.c.sign_of(node.right, self.var_signs)
        if not a or not b:
            return False
        if a <= SIGN_NONNEG and b == SIGN_POS:
            return True
        if a == SIGN_ZERO and "zero" not in b:
            return True
        divisor = _int_literal(node.right)
        if a <= SIGN_NONPOS and b == SIGN_NEG and divisor is not None and divisor <= -2:
            return True
        return False

    def _str_int_arg(self, node):
        """The int argument node when `node` is str(<int>), else
        None.  Only a proven-int argument fuses into a string
        concatenation (see _gen_binop); anything else keeps the
        ordinary str() generation and its errors."""
        if not (isinstance(node, ir.Call)
                and isinstance(node.func, ir.Name)
                and node.func.id == "str"
                and len(node.args) == 1 and not node.keywords):
            return None
        env = {k: v[0] for k, v in self.env.items()}
        if self.c.infer(node.args[0], env) != "int":
            return None
        return node.args[0]

    def _gen_binop(self, node, depth):
        _check_const_int_overflow(node)
        if isinstance(node.op, ir.Add):
            lt = self.c.infer(node.left, {k: v[0] for k, v in self.env.items()})
            rt = self.c.infer(node.right, {k: v[0] for k, v in self.env.items()})
            if lt in ("str", "str_ref") or rt in ("str", "str_ref"):
                fused = [self._str_int_arg(node.left),
                         self._str_int_arg(node.right)]
                if any(arg is not None for arg in fused):
                    # "item-" + str(n): write the decimal digits
                    # directly into the one result allocation
                    # instead of allocating the str() string and
                    # then the concatenation.  Operands still
                    # evaluate into temps in source order; a
                    # string operand whose root the other side
                    # may mutate is snapshot-cloned first (listed),
                    # exactly as in the unfused path, and the int
                    # argument's own reads/copies are generated
                    # (and reported) unchanged.  Capacity reserves
                    # the i64 worst case (20 chars with sign) per
                    # fused operand, so the result never reallocates.
                    operands = [node.left, node.right]
                    lets, capacities, pushes = [], [], []
                    result = self._fresh_temp()
                    for i, operand in enumerate(operands):
                        if fused[i] is not None:
                            code, t = self.gen_expr(fused[i], depth)
                            if t != "int":
                                advice_en, advice_ar, \
                                    fix_en, fix_ar = \
                                    _unprintable_advice(t)
                                raise err(
                                    operand,
                                    f"cannot convert {disp_type(t)} "
                                    f"to str; {advice_en} / ما ينفعش "
                                    f"تحويل {disp_type(t)} لـstr؛ "
                                    f"{advice_ar}",
                                    fix_en=fix_en, fix_ar=fix_ar)
                            temp = self._fresh_temp()
                            lets.append(f"let {temp} = {code};")
                            capacities.append("20usize")
                            pushes.append(
                                f"__onyx_push_int(&mut {result}, "
                                f"{temp});")
                        else:
                            slets, refs = self._gen_str_operands(
                                [operand], depth,
                                ["can only add a string to a "
                                 "string"],
                                later_nodes=operands[i + 1:])
                            lets.extend(slets)
                            capacities.append(f"{refs[0]}.len()")
                            pushes.append(
                                f"{result}.push_str({refs[0]});")
                    body = " ".join(lets + [
                        f"let mut {result} = String::with_capacity("
                        f"{capacities[0]} + {capacities[1]});"]
                        + pushes + [result])
                    return f"({{ {body} }})", "str"
                # Operands into temps in source order, borrowed;
                # the left operand is snapshot-cloned (listed)
                # only when the right may mutate its root, so
                # bx.name + suffix(bx) keeps the original string
                # and never borrows across the mut call.
                lets, refs = self._gen_str_operands(
                    [node.left, node.right], depth,
                    ["can only add a string to a string"] * 2)
                result = self._fresh_temp()
                body = " ".join(lets + [
                    f"let mut {result} = String::with_capacity("
                    f"{refs[0]}.len() + {refs[1]}.len());",
                    f"{result}.push_str({refs[0]});",
                    f"{result}.push_str({refs[1]});",
                    result])
                return f"({{ {body} }})", "str"
        lc, lt = self.gen_expr(node.left, depth)
        rc, rt = self.gen_expr(node.right, depth)
        return self._combine_binop(node, lc, lt, rc, rt)

    def _combine_binop(self, node, lc, lt, rc, rt):
        """Combine already-evaluated operand codes.  Split from
        _gen_binop so augmented assignment can load the old
        place value once, evaluate the RHS, and combine the
        temps without re-generating (re-evaluating) the target."""
        op = node.op
        if lt == "bool" or rt == "bool":
            raise err(node, "arithmetic on bool is not allowed; convert with int(...)")
        if lt not in ("int", "float") or rt not in ("int", "float"):
            raise err(node, f"arithmetic needs numbers, got {disp_type(lt)} and {disp_type(rt)}")
        if isinstance(op, (ir.BitAnd, ir.BitOr, ir.BitXor, ir.LShift, ir.RShift)):
            if lt != "int" or rt != "int":
                raise err(node, "bitwise/shift operators need int operands")
            if isinstance(op, (ir.LShift, ir.RShift)):
                helper = "__onyx_shl" if isinstance(op, ir.LShift) else "__onyx_shr"
                return f"{helper}({lc}, {rc}, {node.lineno})", "int"
            sym = {ir.BitAnd: "&", ir.BitOr: "|", ir.BitXor: "^"}[type(op)]
            return f"({lc} {sym} {rc})", "int"
        if isinstance(op, ir.Div):
            if lt == "int" and rt == "int":
                return f"__onyx_int_div({lc}, {rc}, {node.lineno})", "float"
            return (f"__onyx_fdiv({self.coerce(node, lc, lt, 'float', allow_int_float=True)}, "
                    f"{self.coerce(node, rc, rt, 'float', allow_int_float=True)}, {node.lineno})"), "float"
        if lt == "float" or rt == "float":
            lc = self.coerce(node, lc, lt, "float", allow_int_float=True)
            rc = self.coerce(node, rc, rt, "float", allow_int_float=True)
            if isinstance(op, ir.FloorDiv):
                return f"__onyx_ffloordiv({lc}, {rc}, {node.lineno})", "float"
            if isinstance(op, ir.Mod):
                return f"__onyx_fmod({lc}, {rc}, {node.lineno})", "float"
            if isinstance(op, ir.Pow):
                return f"__onyx_fpow({lc}, {rc}, {node.lineno})", "float"
            sym = {ir.Add: "+", ir.Sub: "-", ir.Mult: "*"}[type(op)] \
                if isinstance(op, (ir.Add, ir.Sub, ir.Mult)) else None
            if sym is None:
                raise err(node, f"unsupported operator: {type(op).__name__}")
            return f"({lc} {sym} {rc})", "float"
        # int op int
        if isinstance(op, (ir.FloorDiv, ir.Mod)):
            if self.c.overflow_checks and self._sign_proves_floor(node):
                # Signs prove Rust's truncating / and % already match
                # Python's floor semantics here, so no correction is
                # needed. Safe mode only: the proof assumes overflow
                # fails instead of wrapping (see sign analysis above).
                sym = "/" if isinstance(op, ir.FloorDiv) else "%"
                return f"({lc} {sym} {rc})", "int"
            helper = "__onyx_floordiv" if isinstance(op, ir.FloorDiv) else "__onyx_mod"
            return f"{helper}({lc}, {rc}, {node.lineno})", "int"
        if isinstance(op, ir.Pow):
            if not (isinstance(node.right, ir.Constant)
                    and isinstance(node.right.value, int)
                    and node.right.value >= 0):
                raise err(node, "int ** int needs a non-negative constant "
                                "exponent in v0.1 (a negative exponent gives "
                                "a float in Python); use float(base) ** exp")
            return f"__onyx_pow({lc}, {rc}, {node.lineno})", "int"
        helper = {ir.Add: "__onyx_add", ir.Sub: "__onyx_sub",
                  ir.Mult: "__onyx_mul"}.get(type(op))
        if helper is None:
            raise err(node, f"unsupported operator: {type(op).__name__} "
                            f"(note: @ and string repetition are not in v0.1)")
        return f"{helper}({lc}, {rc}, {node.lineno})", "int"

    def _gen_unary(self, node, depth):
        _check_const_int_overflow(node)
        if (isinstance(node.op, ir.USub)
                and isinstance(node.operand, ir.Constant)
                and isinstance(node.operand.value, int)
                and not isinstance(node.operand.value, bool)
                and node.operand.value == 2 ** 63):
            return "i64::MIN", "int"
        code, t = self.gen_expr(node.operand, depth)
        if isinstance(node.op, ir.Not):
            if t != "bool":
                raise err(node, "not needs a bool operand in v0.1")
            return f"(!({code}))", "bool"
        if isinstance(node.op, (ir.USub, ir.UAdd)):
            if t not in ("int", "float"):
                raise err(node, "unary +/- needs a number")
            if isinstance(node.op, ir.USub) and t == "int":
                return f"__onyx_neg({code}, {node.lineno})", t
            return (f"(-({code}))" if isinstance(node.op, ir.USub) else f"({code})"), t
        if isinstance(node.op, ir.Invert):
            if t != "int":
                raise err(node, "~ needs an int operand")
            return f"(!({code}))", "int"
        raise err(node, f"unsupported unary operator: {type(node.op).__name__}")

    def _gen_compare(self, node, depth):
        if len(node.ops) != 1:
            raise err(node, "chained comparisons (a < b < c) are not supported in v0.1; "
                            "write a < b and b < c")
        op = node.ops[0]
        lc, lt = self.gen_expr(node.left, depth)
        rc, rt = self.gen_expr(node.comparators[0], depth)
        if isinstance(op, (ir.In, ir.NotIn)):
            neg = "!" if isinstance(op, ir.NotIn) else ""
            if _is_dict(rt):
                key_type, _v = _dict_kv(rt)
                lc = self.coerce(node.left, lc, lt, key_type)
                return (f"({{ let __onyx_l = {lc}; let __onyx_r = {rc}; "
                        f"{neg}__onyx_dict_contains(&__onyx_r, &__onyx_l) }})"), "bool"
            if _is_list(rt):
                elem = _list_elem(rt)
                if _is_dict(elem) or _is_result(elem):
                    raise err(node, f"in on a {disp_type(rt)} is not "
                                    f"supported; loop and compare "
                                    f"explicitly")
                if elem == "float":
                    raise err(node, "in on a list[float] is not supported "
                                    "(NaN identity semantics); loop and "
                                    "compare with == explicitly")
                lc = self.coerce(node.left, lc, lt, elem)
                return (f"({{ let __onyx_l = {lc}; let __onyx_r = {rc}; "
                        f"{neg}__onyx_r.contains(&__onyx_l) }})"), "bool"
            if rt in ("str", "str_ref") and lt in ("str", "str_ref"):
                return (f"({{ let __onyx_l = {lc}; let __onyx_r = {rc}; "
                        f"{neg}__onyx_r.contains(&*__onyx_l) }})"), "bool"
            raise err(node, "in works on a list, a dict (keys) or a string")
        if isinstance(op, (ir.Is, ir.IsNot)):
            raise err(node, "is/is not are not supported; use == / !=")
        sym = {ir.Eq: "==", ir.NotEq: "!=", ir.Lt: "<", ir.LtE: "<=",
               ir.Gt: ">", ir.GtE: ">="}[type(op)]
        if lt in ("int", "float") and rt in ("int", "float"):
            if lt != rt:
                # Exact int/float comparison (no lossy conversion).
                if lt == "int":
                    cmp_code = "__onyx_cmp_int_float(__onyx_l, __onyx_r)"
                else:
                    cmp_code = ("({ let __c = __onyx_cmp_int_float(__onyx_r, __onyx_l); "
                                "if __c == 2 { 2 } else { -__c } })")
                # cmp == 2 means NaN: == and ordering are False, != is True.
                if isinstance(op, ir.NotEq):
                    expr = f"__c == 2 || __c != 0"
                elif isinstance(op, ir.Eq):
                    expr = f"__c == 0"
                else:
                    expr = f"__c != 2 && __c {sym} 0"
                return (f"({{ let __onyx_l = {lc}; let __onyx_r = {rc}; "
                        f"let __c = {cmp_code}; "
                        f"{expr} }})"), "bool"
            return f"({lc} {sym} {rc})", "bool"
        if lt in ("str", "str_ref") and rt in ("str", "str_ref"):
            lref = lc if lt == "str_ref" else f"({lc}).as_str()"
            rref = rc if rt == "str_ref" else f"({rc}).as_str()"
            return f"({lref} {sym} {rref})", "bool"
        if lt == "bool" and rt == "bool" and isinstance(op, (ir.Eq, ir.NotEq)):
            return f"({lc} {sym} {rc})", "bool"
        if lt == rt and (_is_enum(lt) or _is_struct(lt)) and \
                isinstance(op, (ir.Eq, ir.NotEq)):
            return f"({lc} {sym} {rc})", "bool"
        if _is_result(lt) or _is_result(rt):
            raise err(node, "a result cannot be compared; match it "
                            "with case ok(v) / case err(e) first")
        if _is_list(lt) or _is_dict(lt) or _is_list(rt) or _is_dict(rt):
            raise err(node, f"comparing a {disp_type(lt)} with a "
                            f"{disp_type(rt)} is not supported; "
                            f"compare lengths or elements explicitly")
        raise err(node, f"cannot compare {disp_type(lt)} with {disp_type(rt)}")

    def _gen_fstring(self, node, depth):
        fmt_parts, args = [], []
        for part in node.values:
            if isinstance(part, ir.Constant) and isinstance(part.value, str):
                if any(0xD800 <= ord(c) <= 0xDFFF for c in part.value):
                    raise err(node, "lone surrogate in string literal is not supported",
                          hint="surrogate")
                fmt_parts.append(part.value.replace("{", "{{").replace("}", "}}"))
            elif isinstance(part, ir.FormattedValue):
                if part.format_spec is not None or part.conversion != -1:
                    raise err(node, "f-string format specs/conversions are not "
                                    "supported in v0.1; use a plain {expr}")
                code, t = self.gen_expr(part.value, depth)
                if _is_result(t) or t in ("void", "unknown"):
                    advice_en, advice_ar, fix_en, fix_ar = \
                        _unprintable_advice(t)
                    raise err(node, f"cannot put a {disp_type(t)} in an "
                                    f"f-string; {advice_en} / ما ينفعش "
                                    f"تحط {disp_type(t)} في f-string؛ "
                                    f"{advice_ar}",
                              fix_en=fix_en, fix_ar=fix_ar)
                fmt_parts.append("{}")
                args.append(self.format_value(code, t))
            else:
                raise err(node, "unsupported f-string part")
        if args:
            fmt = rust_str_literal("".join(fmt_parts))
            return f"format!({fmt}, {', '.join(args)})", "str"
        plain = "".join(part.value for part in node.values
                        if isinstance(part, ir.Constant))
        return f"{rust_str_literal(plain)}.to_string()", "str"

    def _gen_list(self, node, depth, expected=None):
        if not node.elts:
            if expected is not None and _is_list(expected):
                return (f"Vec::<{rust_type(_list_elem(expected))}>::new()",
                        expected)
            raise err(node, "an empty list needs a declared type, "
                            "e.g. xs: list[int] = []")
        expected_elem = _list_elem(expected) if expected and \
            _is_list(expected) else None
        codes, elem_type = [], None
        for elt in node.elts:
            code, t = self.gen_typed_value(elt, depth, expected_elem)
            if t == "str_ref":
                code = self.coerce(elt, code, t, "str")
                t = "str"
            if t in ("void", "unknown"):
                raise err(elt, "a list element needs a real type")
            self._check_container_store(node, t, "in a list")
            self._check_list_value(node, elt, t)
            if elem_type is None:
                elem_type = t
            elif t != elem_type:
                if {t, elem_type} == {"int", "float"}:
                    self.coerce(node, code, t, "float")  # raises fix-it error
                    self.coerce(node, code, elem_type, "float")
                else:
                    raise err(node, f"a list must hold one type; "
                                    f"found {disp_type(elem_type)} and "
                                    f"{disp_type(t)}")
            codes.append((code, t))
        final = [self.coerce(node, code, t, elem_type) for code, t in codes]
        return f"vec![{', '.join(final)}]", "list_" + elem_type

    def gen_typed_value(self, node, depth, expected):
        """gen_expr with an expected type: empty list/dict literals
        and err(...) take their type from the context."""
        return self.gen_expr(node, depth, expected)

    def gen_borrow(self, node, depth):
        """(ref_code, type) borrowing a place instead of cloning it.

        Milestone 4: read-only contexts (index base, len, iteration,
        string methods) must not clone the whole container/string --
        value semantics only requires a copy when the value escapes.
        Only Name / struct-field chains rooted at a Name are places;
        anything else is generated owned and bound by the caller.
        ref_code is a &T expression for clone-needing types and for
        str; for str_ref it is the &str itself; for scalar types it
        is the plain value code.  Returns (code, type, is_ref)."""
        if isinstance(node, ir.Name):
            entry = self.check_visible(node, node.id, depth)
            if len(entry) > 4 and not entry[4]:
                raise err(node, f'variable "{node.id}" may be used '
                                f'before it is assigned; assign it on '
                                f'every path first')
            self._reads.add(node.id)
            t = entry[0]
            if t == "str_ref":
                return entry[2], t, True
            if t == "list_str_ref":
                # Borrow the Vec itself: len/for/join/index read
                # through the reference and never move the parts
                # (a second join must still see them).
                return f"&({entry[2]})", t, True
            if len(entry) > 3 and entry[3] == "param_mut":
                if _needs_clone(t):
                    return f"&(*{entry[2]})", t, True
                return f"(*{entry[2]})", t, False
            if _needs_clone(t):
                return f"&({entry[2]})", t, True
            return entry[2], t, False
        place_t = self._place_type(node, depth)
        if place_t is not None:
            # A place chain (bx.name, pts[j].x, rows[i].items,
            # names[j]): evaluate its index expressions into
            # temps, bounds checked, in source order, and only
            # then form the borrow.  The returned block therefore
            # runs the chain's side effects when the caller binds
            # it -- callers with later operands bind it first --
            # and an index that mutates the root (pts[grow(pts)])
            # finishes before the borrow exists, so rustc never
            # sees a borrow held across a mut call.
            self._reads.add(self._root_name(node))
            temps = []
            place = self._place_code(node, node, depth, temps)
            if _needs_clone(place_t):
                code, is_ref = f"&({place})", True
            else:
                code, is_ref = place, False
            if temps:
                code = "{ " + " ".join(temps) + f" {code} }}"
            return code, place_t, is_ref
        if isinstance(node, ir.Attribute):
            # Struct field of a non-place (make().name): borrow
            # or move from the owned temporary.
            base_code, base_t, base_ref = self.gen_borrow(
                node.value, depth)
            if _is_struct(base_t):
                for fname, ftype in \
                        self.c.structs[_type_name(base_t)]["fields"]:
                    if fname == node.attr:
                        place = f"({base_code}).{fname}" \
                            if base_ref else f"({base_code}).{fname}"
                        if _needs_clone(ftype):
                            return f"&({place})", ftype, True
                        return place, ftype, False
            # Not a struct field: fall through to owned generation
            # (enum variant or an error with the usual message).
            code, t = self.gen_expr(node, depth)
            return code, t, False
        if isinstance(node, ir.Constant) and isinstance(node.value, str):
            if any(0xD800 <= ord(c) <= 0xDFFF for c in node.value):
                raise err(node, "lone surrogate in string literal is "
                                "not supported", hint="surrogate")
            # A literal borrows as &'static str: no allocation for
            # separators/prefixes in read-only contexts.
            return rust_str_literal(node.value), "str_ref", True
        code, t = self.gen_expr(node, depth)
        if _needs_clone(t):
            # Owned temporary: caller binds it, then borrows the
            # binding.  Signal with is_ref=False and let callers
            # that need a reference wrap it in a let-binding.
            return code, t, False
        return code, t, (t == "str_ref")

    def _gen_str_operands(self, operands, depth, messages,
                          later_nodes=()):
        """Evaluate string operands into temps in source order.

        Returns (lets, refs) with one &str ref per operand.  An
        operand is normally borrowed, but when a later operand
        (or a later non-string node, e.g. join's list) may mutate
        the operand's root, the operand is snapshot-cloned into
        an owned temp first -- a listed copy -- because Python
        obtained that string value before the later operand ran,
        and holding the borrow across a mut call is exactly what
        rustc rejects (E0502).  Binding every operand before the
        operation also fixes evaluation order: receiver chain
        indices run before argument side effects, never after.
        """
        lets, refs = [], []
        for i, operand in enumerate(operands):
            later = set()
            for other in list(operands[i + 1:]) + list(later_nodes):
                later |= self._mutated_roots(other)
            root = self._root_name(operand)
            temp = self._fresh_temp()
            if root is not None and root in self.env \
                    and root in later:
                code, t = self.gen_expr(operand, depth)
                if t == "str_ref":
                    code = self.coerce(operand, code, t, "str")
                    t = "str"
                if t != "str":
                    raise err(operand, messages[i].format(
                        t=disp_type(t)))
                lets.append(f"let {temp} = {code};")
            else:
                code, t, _is_ref = self.gen_borrow(operand, depth)
                if t not in ("str", "str_ref"):
                    raise err(operand, messages[i].format(
                        t=disp_type(t)))
                lets.append(f"let {temp} = {code};")
            refs.append(f"(&*{temp})")
        return lets, refs

    def _gen_index(self, node, depth):
        if isinstance(node.slice, ir.Slice):
            raise err(node, "slicing is not supported; use split, "
                            "a loop, or list methods")
        # Python order: the base chain (its indices, bounds
        # checked), then the index/key, then the lookup.  For a
        # place base the chain indices go into temps first and
        # the borrow is formed only at the lookup, after the
        # index expression -- so rows[trace(0)].items[trace(1)]
        # runs 0 before 1, and pts[grow(pts)] never borrows pts
        # across the mut call that grows it.  A fresh base is
        # bound owned before the index runs.
        base_t = self._place_type(node.value, depth)
        if base_t is not None:
            if base_t in ("str", "str_ref"):
                raise err(node, "indexing a string is not supported "
                                "(Unicode semantics need a deliberate "
                                "design); use split or len")
            if not (_is_list(base_t) or _is_dict(base_t)):
                raise err(node, f"cannot index a {disp_type(base_t)}")
            self._reads.add(self._root_name(node.value))
            temps = []
            place = self._place_code(node, node.value, depth, temps)
            prefix = temps
            base_ref = f"&({place})"
            t = base_t
        else:
            code, t = self.gen_expr(node.value, depth)
            if t in ("str", "str_ref"):
                raise err(node, "indexing a string is not supported "
                                "(Unicode semantics need a deliberate "
                                "design); use split or len")
            if not (_is_list(t) or _is_dict(t)):
                raise err(node, f"cannot index a {disp_type(t)}")
            base_temp = self._fresh_temp()
            prefix = [f"let {base_temp} = {code};"]
            base_ref = f"&{base_temp}"
        if _is_dict(t):
            key_type, val_type = _dict_kv(t)
            kcode, ktype = self.gen_expr(node.slice, depth)
            kcode = self.coerce(node.slice, kcode, ktype, key_type)
            if _needs_clone(val_type):
                self.c.note_copy(node, "dict value read",
                                 val_type)
            key = self._fresh_temp()
            body = " ".join(prefix + [
                f"let {key} = {kcode};",
                f"__onyx_dict_get({base_ref}, &{key})"])
            return f"{{ {body} }}", f"result<{val_type}>"
        icode, it = self.gen_expr(node.slice, depth)
        if it != "int":
            raise err(node, "a list index must be int")
        if _needs_clone(_list_elem(t)):
            self.c.note_copy(node, "list element read",
                             _list_elem(t))
        idx = self._fresh_temp()
        body = " ".join(prefix + [
            f"let {idx} = {icode};",
            f"__onyx_get({base_ref}, {idx}, {node.lineno})"])
        return f"{{ {body} }}", _list_elem(t)

    def _gen_call(self, node, depth, expected=None):
        func = node.func
        if isinstance(func, ir.Attribute):
            if node.keywords:
                raise err(node, "keyword arguments are only supported "
                                "for struct construction: "
                                "Task(title=..., done=False)")
            return self._gen_method_call(node, depth)
        if not isinstance(func, ir.Name):
            raise err(node, "only calling a named function is supported")
        name = func.id
        if name in self.c.structs:
            return self._gen_struct_construct(node, name, depth)
        if node.keywords:
            raise err(node, "keyword arguments are only supported "
                            "for struct construction: "
                            "Task(title=..., done=False)")
        if name in ("requires", "ensures", "__onyx_requires__", "__onyx_ensures__"):
            raise err(node, "requires/ensures are statements at the start of a "
                            "function, not expressions")
        if name == "range":
            raise err(node, "range(...) is only allowed in a for loop")
        if name in ("ok", "err"):
            return self._gen_result_construct(node, name, depth, expected)
        if name in ("is_ok", "is_err", "ok_or"):
            return self._gen_result_predicate(node, name, depth)
        if name in ("checked_add", "checked_sub", "checked_mul",
                    "checked_div"):
            return self._gen_checked_arith(node, name, depth)
        if name in ("read_file", "write_file", "append_file",
                    "file_exists", "input", "args", "parse_int",
                    "parse_float", "exit"):
            return self._gen_io_builtin(node, name, depth)
        if name == "print":
            codes = []
            for a in node.args:
                code, t = self.gen_expr(a, depth)
                if _is_result(t) or t in ("void", "unknown"):
                    advice_en, advice_ar, fix_en, fix_ar = \
                        _unprintable_advice(t)
                    raise err(node, f"print cannot print a "
                                    f"{disp_type(t)}; {advice_en} / "
                                    f"print ما يقدرش يطبع "
                                    f"{disp_type(t)}؛ {advice_ar}",
                              fix_en=fix_en, fix_ar=fix_ar)
                codes.append(self.format_value(code, t))
            fmt = " ".join(["{}"] * len(codes))
            if codes:
                return f'println!({rust_str_literal(fmt)}, {", ".join(codes)})', "void"
            return 'println!()', "void"
        if name in ("len", "abs", "int", "float", "str", "bool"):
            return self._gen_conversion(node, name, depth)
        if name in ("min", "max"):
            if len(node.args) != 2:
                raise err(node, f"{name} takes exactly two arguments in v0.1")
            ac, at = self.gen_expr(node.args[0], depth)
            bc, bt = self.gen_expr(node.args[1], depth)
            if at in ("int", "float") and bt in ("int", "float"):
                if at != bt:
                    self.coerce(node, ac, at, "float")  # raises fix-it error
                    self.coerce(node, bc, bt, "float")
                if at == "float":
                    return f"__onyx_f{name}({ac}, {bc})", "float"
                return f"std::cmp::{name}({ac}, {bc})", "int"
            raise err(node, f"{name} needs numbers in v0.1")
        if name in self.c.functions:
            sig = self.c.functions[name]
            if len(node.args) != len(sig.params):
                raise err(node, f'"{self.c._display_name(name)}" takes '
                                f'{len(sig.params)} argument(s), '
                                f'got {len(node.args)}')
            # No aliasing a mut variable anywhere else in this call
            # expression, in any argument order or nested call: the read
            # would silently see a snapshot instead of the mutation.
            mut_bound = {}
            for sub in ir.walk(node):
                if (isinstance(sub, ir.Call) and isinstance(sub.func, ir.Name)
                        and sub.func.id in self.c.functions):
                    sub_sig = self.c.functions[sub.func.id]
                    for (_pn, _pt, _pm), _arg in zip(sub_sig.params, sub.args):
                        if _pm and isinstance(_arg, ir.Name):
                            mut_bound[_arg.id] = mut_bound.get(_arg.id, 0) + 1
            for var, bound_count in mut_bound.items():
                total = sum(1 for sub in ir.walk(node)
                            if isinstance(sub, ir.Name) and sub.id == var)
                if total > bound_count or bound_count > 1:
                    raise err(node, f'"{var}" is mutated by this call and also '
                                    f'read by it; split the call so the order '
                                    f'is explicit')
            codes = []
            mut_vars = []
            pass_discharges = []
            for (pname, ptype, is_mut), arg in zip(sig.params, node.args):
                if is_mut:
                    if not isinstance(arg, ir.Name):
                        raise err(arg, f'parameter "{pname}" is mut, so pass a '
                                       f'variable (its changes must be '
                                       f'visible to you), not an expression')
                    entry = self.check_visible(arg, arg.id, depth)
                    if entry[0] != ptype:
                        raise err(arg, f'type mismatch: expected {disp_type(ptype)}, '
                                       f'got {disp_type(entry[0])}')
                    if len(entry) > 3 and entry[3] == "loop":
                        raise err(arg, f'"{arg.id}" is a loop copy; '
                                       f'copy it to a variable '
                                       f'before passing it as mut')
                    if arg.id in mut_vars:
                        raise err(arg, f'"{arg.id}" cannot be passed to two '
                                       f'mut parameters in one call')
                    self._check_not_iterating(arg, arg.id,
                                              "mutate", "تعديل")
                    mut_vars.append(arg.id)
                    if len(entry) > 3 and entry[3] == "param_mut":
                        codes.append(f"&mut *{entry[2]}")
                    elif len(entry) > 3 and entry[3] == "param":
                        raise err(arg, f'"{arg.id}" is a read-only parameter '
                                       f'here; declare it mut in this '
                                       f'function to pass it on for mutation')
                    else:
                        codes.append(f"&mut {entry[2]}")
                else:
                    if isinstance(arg, ir.Name) and arg.id in mut_vars:
                        raise err(arg, f'"{arg.id}" is mutated by this call '
                                       f'and also read by it; split the call')
                    code, t = self.gen_typed_value(arg, depth, ptype)
                    codes.append(self.coerce(arg, code, t, ptype))
                    if _is_result(ptype):
                        # Passing a result to a result parameter
                        # transfers the obligation: that parameter
                        # must be handled inside the callee on
                        # every path (checked there), and a
                        # pass-only cycle is rejected after
                        # generation.  Passing it anywhere else
                        # (a non-result parameter) is a type error
                        # above, never a silent ignore.
                        #
                        # The discharge is deferred until every
                        # argument of this call has been generated:
                        # the transfer only happens when the call
                        # actually runs, so a later argument's
                        # expr? -- which returns from the current
                        # function before this call is ever entered
                        # -- must still see the result as pending
                        # and be rejected (g(r, parse_int(s)?)
                        # would otherwise drop r's err silently).
                        # A nested call that completes earlier
                        # (h(g(r), parse_int(s)?)) discharges at
                        # its own completion, before the ?, and
                        # stays accepted.
                        pass_discharges.append(
                            (self._transfer_name(arg), pname))
            for transfer_name, pname in pass_discharges:
                self._discharge_result(transfer_name, "pass",
                                       target=(name, pname))
            return f"{sig.rust_name}({', '.join(codes)})", sig.ret
        if name in self.c.enums:
            display = self.c._display_name(name)
            raise err(node, f'"{display}" is an enum; '
                            f'use a variant like '
                            f'{display}.'
                            f'{self.c.enums[name]["variants"][0]}')
        if name in self.env:
            raise err(node, f'"{self.c._display_name(name)}" is a '
                            f'variable, not a function')
        raise err(node, f'unknown function '
                        f'"{self.c._display_name(name)}"')


    def _gen_checked_arith(self, node, name, depth):
        """checked_add/sub/mul/div(a, b) -> result[int] (fix 5).

        Overflow -- and division by zero in checked_div, which is
        floor division like // -- is an err value that must be
        handled (match, return, pass, or expr?), in safe and
        --unchecked-overflow mode alike.  The ordinary operators
        are unchanged: they still fail loudly with the ONYX line
        in safe mode.  No silent wrap anywhere."""
        if len(node.args) != 2:
            raise err(node, f"{name}(a, b) takes exactly two int "
                            f"arguments and returns result[int] / "
                            f"{name}(a, b) بياخد وسيطين int "
                            f"وبيرجع result[int]",
                      fix_en=f"write {name}(a, b) and handle the "
                             f"result with match ok/err or expr?",
                      fix_ar=f"اكتب {name}(a, b) وعالِج النتيجة "
                             f"بـmatch ok/err أو expr?")
        codes = []
        for arg in node.args:
            code, t = self.gen_expr(arg, depth)
            if t != "int":
                raise err(node, f"{name}(a, b) needs int "
                                f"arguments, got {disp_type(t)} / "
                                f"{name} محتاج وسائط int، مش "
                                f"{disp_type(t)}",
                          fix_en="pass int values (convert with "
                                 "int(...) only where that is the "
                                 "value you mean)",
                          fix_ar="مرّر قيم int")
            codes.append(code)
        return f"__onyx_{name}({codes[0]}, {codes[1]})", "result<int>"

    def _gen_result_predicate(self, node, name, depth):
        """is_ok(r) / is_err(r) / ok_or(r, fallback): contract-only
        vocabulary so ensures/requires can state real contracts
        about a result (e.g. ensures is_ok(result) == (len(xs) > 0)).
        Outside a contract they are rejected: checking is_ok and
        then ignoring the error would be exactly the silent ignore
        decision 5 forbids -- match the result instead."""
        if not self.in_contract:
            raise err(node, f"{name}(...) is only for contracts "
                            f"(requires/ensures); in code, match "
                            f"the result with case ok(v) / case "
                            f"err(e) / {name} للعقود بس "
                            f"(requires/ensures)؛ في الكود عالِج "
                            f"الـresult بـmatch ok/err")
        want = 2 if name == "ok_or" else 1
        if len(node.args) != want:
            raise err(node, f"{name}(...) takes {want} "
                            f"argument(s) in a contract")
        code, t = self.gen_expr(node.args[0], depth)
        if not _is_result(t):
            raise err(node, f"{name}(...) needs a result value, "
                            f"got {disp_type(t)}")
        if name in ("is_ok", "is_err"):
            return f"({code}).{name}()", "bool"
        inner = _result_inner(t)
        fcode, ft = self.gen_typed_value(node.args[1], depth, inner)
        fcode = self.coerce(node.args[1], fcode, ft, inner)
        return f"({code}).unwrap_or({fcode})", inner

    def _gen_result_construct(self, node, name, depth, expected):
        if len(node.args) != 1:
            raise err(node, f"{name}(...) takes exactly one "
                            f"argument: ok(value) or "
                            f"err(message) / {name}(...) بياخد "
                            f"وسيط واحد بس: ok(value) أو "
                            f"err(message)",
                      fix_en="write ok(value) for success or "
                             'err("what went wrong") for failure',
                      fix_ar="اكتب ok(value) للنجاح أو "
                             'err("what went wrong") للفشل')
        if name == "err":
            code, t = self.gen_expr(node.args[0], depth)
            if t not in ("str", "str_ref"):
                raise err(node, "err(...) takes a string message: "
                                'err("what went wrong") / '
                                "err(...) بياخد رسالة نصية: "
                                'err("what went wrong")',
                          fix_en="pass a string message, e.g. "
                                 'err("file not found")',
                          fix_ar="مرّر رسالة نصية، زي "
                                 'err("file not found")')
            code = self.coerce(node.args[0], code, t, "str")
            if expected is None or not _is_result(expected):
                raise err(node, "err(...) needs a declared result "
                                "type so the ok type is known; "
                                "annotate the function "
                                "-> result[int] or the variable "
                                "r: result[int] = err(...) / "
                                "err محتاج نوع result معلن",
                          fix_en="annotate the function "
                                 "-> result[int] or the variable "
                                 "r: result[int] = err(...)",
                          fix_ar="اعلن نوع الدالة "
                                 "-> result[int] أو المتغير "
                                 "r: result[int] = err(...)")
            return f"Err({code})", expected
        inner_expected = _result_inner(expected) if expected and \
            _is_result(expected) else None
        code, t = self.gen_typed_value(node.args[0], depth,
                                       inner_expected)
        if t in ("void", "unknown"):
            raise err(node, "ok(...) needs a value with a real "
                            "type / ok(...) محتاج قيمة بنوع حقيقي",
                      fix_en="write ok(value) with an int, float, "
                             "bool, str, list, dict, struct or "
                             "enum value",
                      fix_ar="اكتب ok(value) بقيمة int أو float "
                             "أو bool أو str أو list أو dict أو "
                             "struct أو enum")
        self._check_list_value(node, node.args[0], t)
        if inner_expected is not None:
            code = self.coerce(node.args[0], code, t, inner_expected)
            return f"Ok({code})", expected
        stored = "str" if t == "str_ref" else t
        code = self.coerce(node.args[0], code, t, stored)
        return f"Ok({code})", f"result<{stored}>"

    def _gen_struct_construct(self, node, name, depth):
        fields = self.c.structs[name]["fields"]
        display = self.c._display_name(name)
        field_types = dict(fields)
        # Written order is evaluation order, like Python keyword
        # arguments: P(b=trace(2), a=trace(1)) runs trace(2)
        # first, even though a is declared before b.  Values are
        # therefore evaluated into temps in written order and
        # only then assembled in declaration order; generating
        # the Rust struct literal directly in declaration order
        # silently reversed the side effects.
        written = []
        if node.args and node.keywords:
            raise err(node, f"construct {display} either by position "
                            f"or by field name, not both")
        if node.keywords:
            seen = set()
            for kw in node.keywords:
                if kw.arg is None:
                    raise err(node, "struct construction does not "
                                    "support ** unpacking; name each "
                                    "field")
                if kw.arg not in field_types:
                    raise err(node, f'struct {display} has no field '
                                    f'"{kw.arg}"; its fields are: '
                                    + ", ".join(f for f, _ in fields))
                if kw.arg in seen:
                    raise err(node, f'field "{kw.arg}" is given twice')
                seen.add(kw.arg)
                written.append((kw.arg, kw.value))
            missing = [f for f, _ in fields if f not in seen]
            if missing:
                raise err(node, f"{display}(...) is missing field(s): "
                                + ", ".join(missing)
                                + " (every field is required; there "
                                  "are no defaults)")
        else:
            if len(node.args) != len(fields):
                raise err(node, f"{display}(...) takes {len(fields)} "
                                f"field value(s) "
                                f"({', '.join(f for f, _ in fields)}), "
                                f"got {len(node.args)}")
            written = [(fname, arg)
                       for (fname, _ft), arg in zip(fields, node.args)]
        lets = []
        for fname, value_node in written:
            ftype = field_types[fname]
            code, t = self.gen_typed_value(value_node, depth, ftype)
            self._check_container_store(
                node, t, f'in struct field "{fname}"')
            self._check_list_value(node, value_node, t)
            lets.append(f"let __onyx_field_{fname} = "
                        f"{self.coerce(value_node, code, t, ftype)};")
        parts = [f"{fname}: __onyx_field_{fname}"
                 for fname, _ftype in fields]
        return (f"{{ {' '.join(lets)} "
                f"{name} {{ {', '.join(parts)} }} }}"), \
            self.c._type_str("struct", name)

    def _gen_io_builtin(self, node, name, depth):
        def arg_str(index):
            code, t = self.gen_expr(node.args[index], depth)
            if t not in ("str", "str_ref"):
                raise err(node, f"{name}(...) argument {index + 1} "
                                f"must be str, got {disp_type(t)}")
            return f"&({code})" if t == "str" else code
        if name == "args":
            if node.args:
                raise err(node, "args() takes no arguments; it "
                                "returns the program arguments "
                                "as result[list[str]] (without "
                                "the program name), because an "
                                "argument that is not valid "
                                "UTF-8 is an err value, never a "
                                "panic / args() بلا وسائط وبترجع "
                                "result[list[str]]؛ الوسيط غير "
                                "الصالح UTF-8 قيمة err مش انهيار")
            return "__onyx_args()", "result<list_str>"
        if name == "input":
            if len(node.args) > 1:
                raise err(node, "input() takes no argument or one "
                                "prompt string")
            prompt = arg_str(0) if node.args else '""'
            return f"__onyx_input({prompt})", "result<str>"
        if name == "exit":
            if len(node.args) != 1:
                raise err(node, "exit(code) takes one int exit "
                                "code in the range 0..=255 / "
                                "exit(code) بياخد كود خروج int "
                                "في المدى 0..=255")
            code, t = self.gen_expr(node.args[0], depth)
            if t != "int":
                raise err(node, "exit(code) needs an int code "
                                "in the range 0..=255 / "
                                "exit(code) محتاج كود int في "
                                "المدى 0..=255")
            const = _const_int_expr(node.args[0])
            if const is not None and not 0 <= const <= 255:
                # Declared range 0..=255 (the range every
                # platform reports back unchanged): a larger
                # code used to wrap silently through `as i32`
                # and the OS (4294967296 exited as 0).
                raise err(node, f"exit(code) code {const} is "
                                f"outside the declared range "
                                f"0..=255; exit codes never wrap "
                                f"/ كود exit(code) ‏{const} برّه "
                                f"المدى المعلن 0..=255؛ أكواد "
                                f"الخروج لا تلف أبدًا",
                          fix_en="use an exit code from 0 to 255 "
                                 "(0 for success, 1 for failure)",
                          fix_ar="استعمل كود خروج من 0 لـ255 "
                                 "(0 للنجاح و1 للفشل)")
            if not self._dead and not self.in_contract:
                # Exiting with a result still pending on this path
                # ignores its error (checked in finish()).
                self._exit_states.append(self._pending_snapshot())
            return (f"__onyx_exit({code}, {node.lineno})", "void")
        if name in ("read_file", "file_exists", "parse_int",
                    "parse_float"):
            if len(node.args) != 1:
                raise err(node, f"{name}(...) takes exactly one "
                                f"string argument")
            a = arg_str(0)
            if name == "read_file":
                return f"__onyx_read_file({a})", "result<str>"
            if name == "file_exists":
                return (f"std::path::Path::new({a}).exists()", "bool")
            if name == "parse_int":
                return f"__onyx_parse_int_result({a})", "result<int>"
            return f"__onyx_parse_float_result({a})", "result<float>"
        # write_file / append_file
        if len(node.args) != 2:
            raise err(node, f"{name}(path, content) takes two "
                            f"string arguments")
        path, content = arg_str(0), arg_str(1)
        append = "true" if name == "append_file" else "false"
        return (f"__onyx_write_file({path}, {content}, {append})",
                "result<int>")

    def _gen_conversion(self, node, name, depth):
        if len(node.args) != 1:
            raise err(node, f"{name} takes exactly one argument in v0.1")
        code, t = None, None
        if name == "len":
            code, t, _is_ref = self.gen_borrow(node.args[0], depth)
            if _is_list(t) or _is_dict(t):
                return f"(({code}).len() as i64)", "int"
            if t in ("str", "str_ref"):
                # &({code}) coerces &String/&&String/&str to &str;
                # the helper keeps the exact character count with
                # an ASCII fast path (see __onyx_char_count).
                return f"__onyx_char_count(&({code}))", "int"
            raise err(node, f"len needs a list, dict or string, got {disp_type(t)}")
        code, t = self.gen_expr(node.args[0], depth)
        if name == "abs":
            if t == "int":
                return f"__onyx_abs({code}, {node.lineno})", t
            if t == "float":
                return f"({code}).abs()", t
            raise err(node, f"abs needs a number, got {disp_type(t)}")
        if name == "int":
            if t == "int":
                return code, "int"
            if t == "float":
                return f"__onyx_float_to_int({code}, {node.lineno})", "int"
            if t == "bool":
                return f"(if {code} {{ 1i64 }} else {{ 0i64 }})", "int"
            if t in ("str", "str_ref"):
                return f"__onyx_parse_int(&({code}), {node.lineno})", "int"
            raise err(node, f"cannot convert {disp_type(t)} to int")
        if name == "float":
            if t == "float":
                return code, "float"
            if t == "int":
                return f"({code} as f64)", "float"
            if t in ("str", "str_ref"):
                return f"__onyx_parse_float(&({code}), {node.lineno})", "float"
            raise err(node, f"cannot convert {disp_type(t)} to float")
        if name == "str":
            if not _is_result(t) and t not in ("void", "unknown"):
                return f'format!("{{}}", {self.format_value(code, t)})', "str"
            advice_en, advice_ar, fix_en, fix_ar = \
                _unprintable_advice(t)
            raise err(node, f"cannot convert {disp_type(t)} to str; "
                            f"{advice_en} / ما ينفعش تحويل "
                            f"{disp_type(t)} لـstr؛ {advice_ar}",
                      fix_en=fix_en, fix_ar=fix_ar)
        if name == "bool":
            if t == "bool":
                return code, "bool"
            if t in ("int", "float"):
                return f"({code} != 0{'i64' if t == 'int' else 'f64'})", "bool"
            raise err(node, f"cannot convert {disp_type(t)} to bool in v0.1")
        raise err(node, f"unknown built-in {name}")

    def _gen_method_call(self, node, depth):
        method = node.func.attr
        target = node.func.value
        mutating = ("append", "insert", "pop", "remove_at", "sort",
                    "reverse", "remove")
        if method in mutating:
            return self._gen_mutating_method(node, method, target, depth)
        if method == "copy":
            if node.args:
                raise err(node, "copy() takes no arguments")
            # The report must count the clones actually generated,
            # once each.  Reading a place already clones it exactly
            # once (implicit/field/element/dict-value read): that
            # single clone IS the explicit copy, so its site is
            # relabelled, not duplicated.  A fresh value (make(),
            # [1, 2], xs.copy()) is already owned, so
            # .copy() generates no clone and adds no site -- the
            # inner sites (the first copy) stand.
            start = len(self.c.copy_sites)
            code, t = self.gen_expr(target, depth)
            if not _is_container(t):
                raise err(node, f"copy() is for list/dict/struct/"
                                f"result values, not {disp_type(t)}")
            if self._is_place_chain(target) \
                    and len(self.c.copy_sites) > start:
                display, line, kind, noted = self.c.copy_sites[-1]
                production = (
                    (isinstance(target, ir.Name)
                     and kind in ("implicit read",
                                  "mut-parameter read")
                     and noted == disp_type(t))
                    or (isinstance(target, ir.Attribute)
                        and kind == "field read"
                        and noted == disp_type(t))
                    or (isinstance(target, ir.Subscript)
                        and kind in ("list element read",
                                     "dict value read")))
                if production and line == target.lineno:
                    self.c.copy_sites[-1] = (
                        display, line, "explicit .copy()",
                        disp_type(t))
            return code, t
        if method in ("keys", "values"):
            if id(node) != self._dict_view_node:
                # Decision (review 3): keys()/values() are an
                # iteration view only, never a stored list.
                # CPython's view is live -- vs = d.values() then
                # d["b"] = ... raises on iteration there and
                # len(ks) grows after an insert -- while a
                # collected Vec would silently snapshot both.
                # Reject every value use (assignment, argument,
                # return, len, .copy() of the view, ...) with
                # the explicit alternatives instead.
                raise err(
                    node,
                    f'"{method}()" is an iteration view only '
                    f'and cannot be used as a value here / '
                    f'"{method}()" عرض تكرار فقط ولا يُستعمل '
                    f'كقيمة هنا',
                    fix_en=f"iterate it directly in a for head "
                           f"(for x in d.{method}():), collect "
                           f"it into a list with a loop if you "
                           f"need a list, or use len(d) for the "
                           f"count",
                    fix_ar=f"كرّر عليه مباشرة في رأس for "
                           f"(for x in d.{method}():)، أو اجمعه "
                           f"في قائمة بحلقة لو محتاج قائمة، أو "
                           f"استعمل len(d) للعدد")
            if node.args:
                raise err(node, f"{method}() takes no arguments")
            code, t, is_ref = self.gen_borrow(target, depth)
            if not _is_dict(t):
                raise err(node, f"{method}() needs a dict, got "
                                f"{disp_type(t)}")
            k, v = _dict_kv(t)
            part = "0" if method == "keys" else "1"
            elem = k if method == "keys" else v
            if is_ref:
                # The collect allocates a fresh Vec even when the
                # elements are scalars that need no clone (int
                # keys/values): that container copy belongs in
                # the report like any other, never hidden.
                self.c.note_copy(node,
                                 f"dict {method} read", elem)
                if _needs_clone(elem):
                    proj = f"__p.{part}.clone()"
                else:
                    proj = f"__p.{part}"
                return (f"({{ ({code}).iter().map(|__p| {proj})"
                        f".collect::<Vec<{rust_type(elem)}>>() }})"), \
                    "list_" + elem
            return (f"({{ let __onyx_d = {code}; "
                    f"__onyx_d.into_iter().map(|__p| __p.{part})"
                    f".collect::<Vec<{rust_type(elem)}>>() }})"), \
                "list_" + elem
        if method in ("startswith", "endswith"):
            method = {"startswith": "starts_with",
                      "endswith": "ends_with"}[method]
        if method in ("upper", "lower", "strip", "split", "join",
                      "starts_with", "ends_with", "replace"):
            # Receiver and arguments evaluate into temps in
            # source order (see _gen_str_operands): a borrowed
            # receiver/argument whose root a later argument may
            # mutate is snapshot-cloned first, so
            # bx.name.replace(old(bx), "b") replaces in the
            # original string and rustc never sees the borrow
            # held across the mut call.
            receiver_msg = f"{method}() needs a string, got {{t}}"
            if method in ("upper", "lower", "strip"):
                if node.args:
                    raise err(node, f"{method}() takes no arguments")
                lets, refs = self._gen_str_operands(
                    [target], depth, [receiver_msg])
                helper = {"upper": "__onyx_upper",
                          "lower": "__onyx_lower",
                          "strip": "__onyx_strip"}[method]
                body = " ".join(lets + [f"{helper}({refs[0]})"])
                return f"({{ {body} }})", "str"
            if method == "split":
                if len(node.args) > 1:
                    raise err(node, "split() takes no argument "
                                    "(whitespace) or one separator")
                if not node.args:
                    lets, refs = self._gen_str_operands(
                        [target], depth, [receiver_msg])
                    body = " ".join(
                        lets + [f"__onyx_split_ws({refs[0]})"])
                    return f"({{ {body} }})", "list_str"
                lets, refs = self._gen_str_operands(
                    [target, node.args[0]], depth,
                    [receiver_msg,
                     "split(sep) needs a string separator"])
                body = " ".join(lets + [
                    f"__onyx_split({refs[0]}, {refs[1]}, "
                    f"{node.lineno})"])
                return f"({{ {body} }})", "list_str"
            if method == "join":
                if len(node.args) != 1:
                    raise err(node, "join(parts) takes one list[str]")
                lets, refs = self._gen_str_operands(
                    [target], depth, [receiver_msg],
                    later_nodes=node.args)
                acode, at, _aref = self.gen_borrow(
                    node.args[0], depth)
                if at not in ("list_str", "list_str_ref"):
                    raise err(node, f"join(parts) needs list[str], "
                                    f"got {disp_type(at)}")
                parts = self._fresh_temp()
                body = " ".join(lets + [
                    f"let {parts} = {acode};",
                    f"{parts}.join({refs[0]})"])
                return f"({{ {body} }})", "str"
            if method in ("starts_with", "ends_with"):
                if len(node.args) != 1:
                    raise err(node, f"{method}(prefix) takes one string")
                lets, refs = self._gen_str_operands(
                    [target, node.args[0]], depth,
                    [receiver_msg, f"{method}(...) needs a string"])
                body = " ".join(lets + [
                    f"({refs[0]}).{method}({refs[1]})"])
                return f"({{ {body} }})", "bool"
            # replace
            if len(node.args) != 2:
                raise err(node, "replace(old, new) takes two strings")
            lets, refs = self._gen_str_operands(
                [target] + list(node.args), depth,
                [receiver_msg] + ["replace(old, new) needs strings"] * 2)
            body = " ".join(lets + [
                f"({refs[0]}).replace({refs[1]}, {refs[2]})"])
            return f"({{ {body} }})", "str"
        raise err(node, f'method ".{method}()" is not supported; '
                        f'supported: append/insert/pop/remove_at/'
                        f'sort/reverse/copy on lists, keys/values/'
                        f'remove/copy on dicts, upper/lower/strip/'
                        f'split/join/starts_with/ends_with/replace '
                        f'on strings')

    def _gen_mutating_method(self, node, method, target, depth):
        if not isinstance(target, (ir.Name, ir.Attribute, ir.Subscript)):
            raise err(node, f"{method}() needs a variable, field or "
                            f"index target so the change is visible, "
                            f"e.g. xs.{method}(...)")
        self._check_mutable_root(node, target, depth)
        target_type = self._target_type(node, target, depth)
        if method == "remove":
            if not _is_dict(target_type):
                raise err(node, f"remove(key) needs a dict, got "
                                f"{disp_type(target_type)}; for a "
                                f"list use remove_at(i)")
            if len(node.args) != 1:
                raise err(node, "remove(key) takes one key")
            key_type, val_type = _dict_kv(target_type)
            # Receiver chain first, then the key, then the
            # removal -- Python's order for a method call.
            temps = []
            place = self._place_code(node, target, depth, temps)
            kcode, ktype = self.gen_expr(node.args[0], depth)
            kcode = self.coerce(node.args[0], kcode, ktype,
                                key_type)
            key = self._fresh_temp()
            body = " ".join(temps + [
                f"let {key} = {kcode};",
                f"__onyx_dict_remove(&mut {place}, &{key})"])
            return f"{{ {body} }}", f"result<{val_type}>"
        if not _is_list(target_type):
            raise err(node, f"{method}() needs a list, got "
                            f"{disp_type(target_type)}")
        elem = _list_elem(target_type)
        if method == "append":
            if len(node.args) != 1:
                raise err(node, "append takes exactly one argument")
            # Receiver chain (indices into temps) before the
            # argument, then the push: rows[trace(0)].items
            # .append(trace(99)) runs 0 before 99.
            temps = []
            place = self._place_code(node, target, depth, temps)
            code, t = self.gen_typed_value(node.args[0], depth, elem)
            self._check_container_store(node, t, "in a list (append)")
            self._check_list_value(node, node.args[0], t)
            code = self.coerce(node.args[0], code, t, elem)
            val = self._fresh_temp()
            body = " ".join(temps + [f"let {val} = {code};",
                                     f"{place}.push({val});"])
            return f"{{ {body} }}", "void"
        if method == "insert":
            if len(node.args) != 2:
                raise err(node, "insert(index, value) takes two arguments")
            # Receiver chain, then index, then value, then the
            # insertion (clamped against the length at that
            # point, like Python).
            temps = []
            place = self._place_code(node, target, depth, temps)
            icode, itype = self.gen_expr(node.args[0], depth)
            if itype != "int":
                raise err(node, "insert index must be int")
            code, t = self.gen_typed_value(node.args[1], depth, elem)
            self._check_container_store(node, t, "in a list (insert)")
            self._check_list_value(node, node.args[1], t)
            code = self.coerce(node.args[1], code, t, elem)
            idx = self._fresh_temp()
            val = self._fresh_temp()
            n = self._fresh_temp()
            body = " ".join(temps + [
                f"let mut {idx} = {icode};",
                f"let {val} = {code};",
                f"let {n} = {place}.len() as i64;",
                f"if {idx} < 0 {{ {idx} += {n}; }}",
                f"if {idx} < 0 {{ {idx} = 0; }}",
                f"if {idx} > {n} {{ {idx} = {n}; }}",
                f"{place}.insert({idx} as usize, {val});"])
            return f"{{ {body} }}", "void"
        if method in ("pop", "remove_at"):
            if method == "pop" and node.args:
                raise err(node, "pop() takes no arguments and returns "
                                "a result you must handle")
            if method == "remove_at" and len(node.args) != 1:
                raise err(node, "remove_at(index) takes one int index")
            temps = []
            place = self._place_code(node, target, depth, temps)
            if method == "pop":
                body = " ".join(temps +
                                [f"__onyx_list_pop(&mut {place})"])
            else:
                icode, itype = self.gen_expr(node.args[0], depth)
                if itype != "int":
                    raise err(node, "remove_at index must be int")
                idx = self._fresh_temp()
                body = " ".join(temps + [
                    f"let {idx} = {icode};",
                    f"__onyx_list_remove_at(&mut {place}, {idx}, "
                    f"{node.lineno})"])
            return f"{{ {body} }}", f"result<{elem}>"
        # sort / reverse
        if node.args:
            raise err(node, f"{method}() takes no arguments")
        if method == "sort" and elem not in ("int", "str", "bool"):
            raise err(node, f"sort() is only for list[int], list[str] "
                            f"or list[bool], not {disp_type(target_type)}; "
                            f"sort by a field with your own loop")
        temps = []
        place = self._place_code(node, target, depth, temps)
        body = " ".join(temps + [f"{place}.{method}();"])
        return f"{{ {body} }}", "void"


def _friendly(node):
    names = {
        "Import": "import", "ImportFrom": "import", "ClassDef": "class",
        "Lambda": "lambda", "Dict": "dict literal", "Set": "set literal",
        "Tuple": "tuple", "ListComp": "list comprehension",
        "DictComp": "dict comprehension", "SetComp": "set comprehension",
        "GeneratorExp": "generator expression", "Try": "try/except",
        "With": "with", "Global": "global", "Nonlocal": "nonlocal",
        "Delete": "del", "Raise": "raise", "FunctionDef": "nested function",
        "AsyncFunctionDef": "async function", "Await": "await",
        "Yield": "yield", "YieldFrom": "yield from", "Starred": "starred value",
        "NamedExpr": "walrus operator :=", "Attribute": "attribute access",
        "Slice": "slice",
    }
    return names.get(type(node).__name__, type(node).__name__)


def prelude(overflow_checks=True):
    return """\
// Generated by ONYX v0.1 (bootstrap: Python-like source -> safe Rust).
// Only safe Rust is generated. Contracts and asserts are runtime checks
// in v0.1; see SPEC.md for the proof-carrying roadmap.
#![allow(dead_code, unused_mut, unused_variables, unused_parens,
         non_camel_case_types, non_snake_case, unreachable_code,
         unused_assignments)]

const __ONYX_OVERFLOW_CHECKS: bool = __OVERFLOW_CHECKS__;

#[cold]
fn __onyx_fail(msg: &str) -> ! {
    eprintln!("error: {}", msg);
    std::process::exit(1);
}

#[cold]
thread_local! {
    static __ONYX_DEPTH: std::cell::Cell<i64> = std::cell::Cell::new(0);
}
struct __OnyxGuard;
impl Drop for __OnyxGuard {
    fn drop(&mut self) {
        __ONYX_DEPTH.with(|d| d.set(d.get() - 1));
    }
}
fn __onyx_guard(name: &str, line: i64) -> __OnyxGuard {
    __ONYX_DEPTH.with(|d| {
        let next = d.get() + 1;
        if next > 1000 {
            __onyx_fail(&format!(
                "recursion too deep in function {} (line {})", name, line));
        }
        d.set(next);
    });
    __OnyxGuard
}
fn __onyx_fail_line(msg: &str, line: i64) -> ! {
    eprintln!("error: {} (line {})", msg, line);
    std::process::exit(1);
}

fn __onyx_fmt_bool(v: bool) -> &'static str {
    if v { "True" } else { "False" }
}

// Python repr(str): single quotes unless the string contains a
// single quote and no double quote, backslash/quote/newline/tab/
// carriage-return escapes, and \\xXX / \\uXXXX / \\UXXXXXXXX for
// characters CPython considers non-printable.  The range table is
// CPython 3.12 str.isprintable() negated (Unicode 15.0), derived
// from CPython itself like the case tables below, so print(xs)
// for a list[str] matches CPython byte for byte.
fn __onyx_repr_str(s: &str) -> String {
    const NONPRINTABLE: &[(u32, u32)] = &[
    (0,31), (127,160), (173,173), (888,889), (896,899), (907,907), (909,909), (930,930), (1328,1328),
    (1367,1368), (1419,1420), (1424,1424), (1480,1487), (1515,1518), (1525,1541), (1564,1564),
    (1757,1757), (1806,1807), (1867,1868), (1970,1983), (2043,2044), (2094,2095), (2111,2111),
    (2140,2141), (2143,2143), (2155,2159), (2191,2199), (2274,2274), (2436,2436), (2445,2446),
    (2449,2450), (2473,2473), (2481,2481), (2483,2485), (2490,2491), (2501,2502), (2505,2506),
    (2511,2518), (2520,2523), (2526,2526), (2532,2533), (2559,2560), (2564,2564), (2571,2574),
    (2577,2578), (2601,2601), (2609,2609), (2612,2612), (2615,2615), (2618,2619), (2621,2621),
    (2627,2630), (2633,2634), (2638,2640), (2642,2648), (2653,2653), (2655,2661), (2679,2688),
    (2692,2692), (2702,2702), (2706,2706), (2729,2729), (2737,2737), (2740,2740), (2746,2747),
    (2758,2758), (2762,2762), (2766,2767), (2769,2783), (2788,2789), (2802,2808), (2816,2816),
    (2820,2820), (2829,2830), (2833,2834), (2857,2857), (2865,2865), (2868,2868), (2874,2875),
    (2885,2886), (2889,2890), (2894,2900), (2904,2907), (2910,2910), (2916,2917), (2936,2945),
    (2948,2948), (2955,2957), (2961,2961), (2966,2968), (2971,2971), (2973,2973), (2976,2978),
    (2981,2983), (2987,2989), (3002,3005), (3011,3013), (3017,3017), (3022,3023), (3025,3030),
    (3032,3045), (3067,3071), (3085,3085), (3089,3089), (3113,3113), (3130,3131), (3141,3141),
    (3145,3145), (3150,3156), (3159,3159), (3163,3164), (3166,3167), (3172,3173), (3184,3190),
    (3213,3213), (3217,3217), (3241,3241), (3252,3252), (3258,3259), (3269,3269), (3273,3273),
    (3278,3284), (3287,3292), (3295,3295), (3300,3301), (3312,3312), (3316,3327), (3341,3341),
    (3345,3345), (3397,3397), (3401,3401), (3408,3411), (3428,3429), (3456,3456), (3460,3460),
    (3479,3481), (3506,3506), (3516,3516), (3518,3519), (3527,3529), (3531,3534), (3541,3541),
    (3543,3543), (3552,3557), (3568,3569), (3573,3584), (3643,3646), (3676,3712), (3715,3715),
    (3717,3717), (3723,3723), (3748,3748), (3750,3750), (3774,3775), (3781,3781), (3783,3783),
    (3791,3791), (3802,3803), (3808,3839), (3912,3912), (3949,3952), (3992,3992), (4029,4029),
    (4045,4045), (4059,4095), (4294,4294), (4296,4300), (4302,4303), (4681,4681), (4686,4687),
    (4695,4695), (4697,4697), (4702,4703), (4745,4745), (4750,4751), (4785,4785), (4790,4791),
    (4799,4799), (4801,4801), (4806,4807), (4823,4823), (4881,4881), (4886,4887), (4955,4956),
    (4989,4991), (5018,5023), (5110,5111), (5118,5119), (5760,5760), (5789,5791), (5881,5887),
    (5910,5918), (5943,5951), (5972,5983), (5997,5997), (6001,6001), (6004,6015), (6110,6111),
    (6122,6127), (6138,6143), (6158,6158), (6170,6175), (6265,6271), (6315,6319), (6390,6399),
    (6431,6431), (6444,6447), (6460,6463), (6465,6467), (6510,6511), (6517,6527), (6572,6575),
    (6602,6607), (6619,6621), (6684,6685), (6751,6751), (6781,6782), (6794,6799), (6810,6815),
    (6830,6831), (6863,6911), (6989,6991), (7039,7039), (7156,7163), (7224,7226), (7242,7244),
    (7305,7311), (7355,7356), (7368,7375), (7419,7423), (7958,7959), (7966,7967), (8006,8007),
    (8014,8015), (8024,8024), (8026,8026), (8028,8028), (8030,8030), (8062,8063), (8117,8117),
    (8133,8133), (8148,8149), (8156,8156), (8176,8177), (8181,8181), (8191,8207), (8232,8239),
    (8287,8303), (8306,8307), (8335,8335), (8349,8351), (8385,8399), (8433,8447), (8588,8591),
    (9255,9279), (9291,9311), (11124,11125), (11158,11158), (11508,11512), (11558,11558),
    (11560,11564), (11566,11567), (11624,11630), (11633,11646), (11671,11679), (11687,11687),
    (11695,11695), (11703,11703), (11711,11711), (11719,11719), (11727,11727), (11735,11735),
    (11743,11743), (11870,11903), (11930,11930), (12020,12031), (12246,12271), (12284,12288),
    (12352,12352), (12439,12440), (12544,12548), (12592,12592), (12687,12687), (12772,12783),
    (12831,12831), (42125,42127), (42183,42191), (42540,42559), (42744,42751), (42955,42959),
    (42962,42962), (42964,42964), (42970,42993), (43053,43055), (43066,43071), (43128,43135),
    (43206,43213), (43226,43231), (43348,43358), (43389,43391), (43470,43470), (43482,43485),
    (43519,43519), (43575,43583), (43598,43599), (43610,43611), (43715,43738), (43767,43776),
    (43783,43784), (43791,43792), (43799,43807), (43815,43815), (43823,43823), (43884,43887),
    (44014,44015), (44026,44031), (55204,55215), (55239,55242), (55292,63743), (64110,64111),
    (64218,64255), (64263,64274), (64280,64284), (64311,64311), (64317,64317), (64319,64319),
    (64322,64322), (64325,64325), (64451,64466), (64912,64913), (64968,64974), (64976,65007),
    (65050,65055), (65107,65107), (65127,65127), (65132,65135), (65141,65141), (65277,65280),
    (65471,65473), (65480,65481), (65488,65489), (65496,65497), (65501,65503), (65511,65511),
    (65519,65531), (65534,65535), (65548,65548), (65575,65575), (65595,65595), (65598,65598),
    (65614,65615), (65630,65663), (65787,65791), (65795,65798), (65844,65846), (65935,65935),
    (65949,65951), (65953,65999), (66046,66175), (66205,66207), (66257,66271), (66300,66303),
    (66340,66348), (66379,66383), (66427,66431), (66462,66462), (66500,66503), (66518,66559),
    (66718,66719), (66730,66735), (66772,66775), (66812,66815), (66856,66863), (66916,66926),
    (66939,66939), (66955,66955), (66963,66963), (66966,66966), (66978,66978), (66994,66994),
    (67002,67002), (67005,67071), (67383,67391), (67414,67423), (67432,67455), (67462,67462),
    (67505,67505), (67515,67583), (67590,67591), (67593,67593), (67638,67638), (67641,67643),
    (67645,67646), (67670,67670), (67743,67750), (67760,67807), (67827,67827), (67830,67834),
    (67868,67870), (67898,67902), (67904,67967), (68024,68027), (68048,68049), (68100,68100),
    (68103,68107), (68116,68116), (68120,68120), (68150,68151), (68155,68158), (68169,68175),
    (68185,68191), (68256,68287), (68327,68330), (68343,68351), (68406,68408), (68438,68439),
    (68467,68471), (68498,68504), (68509,68520), (68528,68607), (68681,68735), (68787,68799),
    (68851,68857), (68904,68911), (68922,69215), (69247,69247), (69290,69290), (69294,69295),
    (69298,69372), (69416,69423), (69466,69487), (69514,69551), (69580,69599), (69623,69631),
    (69710,69713), (69750,69758), (69821,69821), (69827,69839), (69865,69871), (69882,69887),
    (69941,69941), (69960,69967), (70007,70015), (70112,70112), (70133,70143), (70162,70162),
    (70210,70271), (70279,70279), (70281,70281), (70286,70286), (70302,70302), (70314,70319),
    (70379,70383), (70394,70399), (70404,70404), (70413,70414), (70417,70418), (70441,70441),
    (70449,70449), (70452,70452), (70458,70458), (70469,70470), (70473,70474), (70478,70479),
    (70481,70486), (70488,70492), (70500,70501), (70509,70511), (70517,70655), (70748,70748),
    (70754,70783), (70856,70863), (70874,71039), (71094,71095), (71134,71167), (71237,71247),
    (71258,71263), (71277,71295), (71354,71359), (71370,71423), (71451,71452), (71468,71471),
    (71495,71679), (71740,71839), (71923,71934), (71943,71944), (71946,71947), (71956,71956),
    (71959,71959), (71990,71990), (71993,71994), (72007,72015), (72026,72095), (72104,72105),
    (72152,72153), (72165,72191), (72264,72271), (72355,72367), (72441,72447), (72458,72703),
    (72713,72713), (72759,72759), (72774,72783), (72813,72815), (72848,72849), (72872,72872),
    (72887,72959), (72967,72967), (72970,72970), (73015,73017), (73019,73019), (73022,73022),
    (73032,73039), (73050,73055), (73062,73062), (73065,73065), (73103,73103), (73106,73106),
    (73113,73119), (73130,73439), (73465,73471), (73489,73489), (73531,73533), (73562,73647),
    (73649,73663), (73714,73726), (74650,74751), (74863,74863), (74869,74879), (75076,77711),
    (77811,77823), (78896,78911), (78934,82943), (83527,92159), (92729,92735), (92767,92767),
    (92778,92781), (92863,92863), (92874,92879), (92910,92911), (92918,92927), (92998,93007),
    (93018,93018), (93026,93026), (93048,93052), (93072,93759), (93851,93951), (94027,94030),
    (94088,94094), (94112,94175), (94181,94191), (94194,94207), (100344,100351), (101590,101631),
    (101641,110575), (110580,110580), (110588,110588), (110591,110591), (110883,110897),
    (110899,110927), (110931,110932), (110934,110947), (110952,110959), (111356,113663),
    (113771,113775), (113789,113791), (113801,113807), (113818,113819), (113824,118527),
    (118574,118575), (118599,118607), (118724,118783), (119030,119039), (119079,119080),
    (119155,119162), (119275,119295), (119366,119487), (119508,119519), (119540,119551),
    (119639,119647), (119673,119807), (119893,119893), (119965,119965), (119968,119969),
    (119971,119972), (119975,119976), (119981,119981), (119994,119994), (119996,119996),
    (120004,120004), (120070,120070), (120075,120076), (120085,120085), (120093,120093),
    (120122,120122), (120127,120127), (120133,120133), (120135,120137), (120145,120145),
    (120486,120487), (120780,120781), (121484,121498), (121504,121504), (121520,122623),
    (122655,122660), (122667,122879), (122887,122887), (122905,122906), (122914,122914),
    (122917,122917), (122923,122927), (122990,123022), (123024,123135), (123181,123183),
    (123198,123199), (123210,123213), (123216,123535), (123567,123583), (123642,123646),
    (123648,124111), (124154,124895), (124903,124903), (124908,124908), (124911,124911),
    (124927,124927), (125125,125126), (125143,125183), (125260,125263), (125274,125277),
    (125280,126064), (126133,126208), (126270,126463), (126468,126468), (126496,126496),
    (126499,126499), (126501,126502), (126504,126504), (126515,126515), (126520,126520),
    (126522,126522), (126524,126529), (126531,126534), (126536,126536), (126538,126538),
    (126540,126540), (126544,126544), (126547,126547), (126549,126550), (126552,126552),
    (126554,126554), (126556,126556), (126558,126558), (126560,126560), (126563,126563),
    (126565,126566), (126571,126571), (126579,126579), (126584,126584), (126589,126589),
    (126591,126591), (126602,126602), (126620,126624), (126628,126628), (126634,126634),
    (126652,126703), (126706,126975), (127020,127023), (127124,127135), (127151,127152),
    (127168,127168), (127184,127184), (127222,127231), (127406,127461), (127491,127503),
    (127548,127551), (127561,127567), (127570,127583), (127590,127743), (128728,128731),
    (128749,128751), (128765,128767), (128887,128890), (128986,128991), (129004,129007),
    (129009,129023), (129036,129039), (129096,129103), (129114,129119), (129160,129167),
    (129198,129199), (129202,129279), (129620,129631), (129646,129647), (129661,129663),
    (129673,129679), (129726,129726), (129734,129741), (129756,129759), (129769,129775),
    (129785,129791), (129939,129939), (129995,130031), (130042,131071), (173792,173823),
    (177978,177983), (178206,178207), (183970,183983), (191457,194559), (195102,196607),
    (201547,201551), (205744,917759), (918000,1114111)
    ];
    fn printable(c: char) -> bool {
        let cp = c as u32;
        NONPRINTABLE
            .binary_search_by(|&(lo, hi)| {
                if cp < lo {
                    std::cmp::Ordering::Greater
                } else if cp > hi {
                    std::cmp::Ordering::Less
                } else {
                    std::cmp::Ordering::Equal
                }
            })
            .is_err()
    }
    let quote = if s.contains('\\'') && !s.contains('"') {
        '"'
    } else {
        '\\''
    };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for c in s.chars() {
        match c {
            '\\\\' => out.push_str("\\\\\\\\"),
            '\\n' => out.push_str("\\\\n"),
            '\\r' => out.push_str("\\\\r"),
            '\\t' => out.push_str("\\\\t"),
            c if c == quote => {
                out.push('\\\\');
                out.push(c);
            }
            c if printable(c) => out.push(c),
            c => {
                let cp = c as u32;
                if cp < 0x100 {
                    out.push_str(&format!("\\\\x{:02x}", cp));
                } else if cp < 0x10000 {
                    out.push_str(&format!("\\\\u{:04x}", cp));
                } else {
                    out.push_str(&format!("\\\\U{:08x}", cp));
                }
            }
        }
    }
    out.push(quote);
    out
}

// Append the decimal form of v directly to out, with no
// intermediate String: "item-" + str(n) is one allocation for
// the result, digits written into it.  The caller reserves the
// i64 worst case (20 bytes including the sign) in the capacity,
// so this never reallocates.  unsigned_abs keeps i64::MIN exact.
fn __onyx_push_int(out: &mut String, v: i64) {
    let mut buf = [0u8; 20];
    let mut pos = buf.len();
    let mut mag = v.unsigned_abs();
    loop {
        pos -= 1;
        buf[pos] = b'0' + (mag % 10) as u8;
        mag /= 10;
        if mag == 0 {
            break;
        }
    }
    if v < 0 {
        pos -= 1;
        buf[pos] = b'-';
    }
    out.push_str(std::str::from_utf8(&buf[pos..]).unwrap());
}

// Python repr(float) formatting: shortest round-trip digits (Rust's
// lower-exp formatting supplies them), fixed notation for decimal
// exponents in [-4, 16), scientific outside it, always a decimal point
// in fixed notation.


fn __onyx_cased(c: char) -> bool {
    matches!(c,
                '\\u{41}'..='\\u{5a}' | '\\u{61}'..='\\u{7a}' | '\\u{aa}' | '\\u{b5}'
                | '\\u{ba}' | '\\u{c0}'..='\\u{d6}' | '\\u{d8}'..='\\u{f6}' | '\\u{f8}'..='\\u{1ba}'
                | '\\u{1bc}'..='\\u{1bf}' | '\\u{1c4}'..='\\u{293}' | '\\u{295}'..='\\u{2af}' | '\\u{370}'..='\\u{373}'
                | '\\u{376}'..='\\u{377}' | '\\u{37b}'..='\\u{37d}' | '\\u{37f}' | '\\u{386}'
                | '\\u{388}'..='\\u{38a}' | '\\u{38c}' | '\\u{38e}'..='\\u{3a1}' | '\\u{3a3}'..='\\u{3f5}'
                | '\\u{3f7}'..='\\u{481}' | '\\u{48a}'..='\\u{52f}' | '\\u{531}'..='\\u{556}' | '\\u{560}'..='\\u{588}'
                | '\\u{10a0}'..='\\u{10c5}' | '\\u{10c7}' | '\\u{10cd}' | '\\u{10d0}'..='\\u{10fa}'
                | '\\u{10fd}'..='\\u{10ff}' | '\\u{13a0}'..='\\u{13f5}' | '\\u{13f8}'..='\\u{13fd}' | '\\u{1c80}'..='\\u{1c88}'
                | '\\u{1c90}'..='\\u{1cba}' | '\\u{1cbd}'..='\\u{1cbf}' | '\\u{1d00}'..='\\u{1d2b}' | '\\u{1d6b}'..='\\u{1d77}'
                | '\\u{1d79}'..='\\u{1d9a}' | '\\u{1e00}'..='\\u{1f15}' | '\\u{1f18}'..='\\u{1f1d}' | '\\u{1f20}'..='\\u{1f45}'
                | '\\u{1f48}'..='\\u{1f4d}' | '\\u{1f50}'..='\\u{1f57}' | '\\u{1f59}' | '\\u{1f5b}'
                | '\\u{1f5d}' | '\\u{1f5f}'..='\\u{1f7d}' | '\\u{1f80}'..='\\u{1fb4}' | '\\u{1fb6}'..='\\u{1fbc}'
                | '\\u{1fbe}' | '\\u{1fc2}'..='\\u{1fc4}' | '\\u{1fc6}'..='\\u{1fcc}' | '\\u{1fd0}'..='\\u{1fd3}'
                | '\\u{1fd6}'..='\\u{1fdb}' | '\\u{1fe0}'..='\\u{1fec}' | '\\u{1ff2}'..='\\u{1ff4}' | '\\u{1ff6}'..='\\u{1ffc}'
                | '\\u{2102}' | '\\u{2107}' | '\\u{210a}'..='\\u{2113}' | '\\u{2115}'
                | '\\u{2119}'..='\\u{211d}' | '\\u{2124}' | '\\u{2126}' | '\\u{2128}'
                | '\\u{212a}'..='\\u{212d}' | '\\u{212f}'..='\\u{2134}' | '\\u{2139}' | '\\u{213c}'..='\\u{213f}'
                | '\\u{2145}'..='\\u{2149}' | '\\u{214e}' | '\\u{2160}'..='\\u{217f}' | '\\u{2183}'..='\\u{2184}'
                | '\\u{24b6}'..='\\u{24e9}' | '\\u{2c00}'..='\\u{2c7b}' | '\\u{2c7e}'..='\\u{2ce4}' | '\\u{2ceb}'..='\\u{2cee}'
                | '\\u{2cf2}'..='\\u{2cf3}' | '\\u{2d00}'..='\\u{2d25}' | '\\u{2d27}' | '\\u{2d2d}'
                | '\\u{a640}'..='\\u{a66d}' | '\\u{a680}'..='\\u{a69b}' | '\\u{a722}'..='\\u{a76f}' | '\\u{a771}'..='\\u{a787}'
                | '\\u{a78b}'..='\\u{a78e}' | '\\u{a790}'..='\\u{a7ca}' | '\\u{a7d0}'..='\\u{a7d1}' | '\\u{a7d3}'
                | '\\u{a7d5}'..='\\u{a7d9}' | '\\u{a7f5}'..='\\u{a7f6}' | '\\u{a7fa}' | '\\u{ab30}'..='\\u{ab5a}'
                | '\\u{ab60}'..='\\u{ab68}' | '\\u{ab70}'..='\\u{abbf}' | '\\u{fb00}'..='\\u{fb06}' | '\\u{fb13}'..='\\u{fb17}'
                | '\\u{ff21}'..='\\u{ff3a}' | '\\u{ff41}'..='\\u{ff5a}' | '\\u{10400}'..='\\u{1044f}' | '\\u{104b0}'..='\\u{104d3}'
                | '\\u{104d8}'..='\\u{104fb}' | '\\u{10570}'..='\\u{1057a}' | '\\u{1057c}'..='\\u{1058a}' | '\\u{1058c}'..='\\u{10592}'
                | '\\u{10594}'..='\\u{10595}' | '\\u{10597}'..='\\u{105a1}' | '\\u{105a3}'..='\\u{105b1}' | '\\u{105b3}'..='\\u{105b9}'
                | '\\u{105bb}'..='\\u{105bc}' | '\\u{10c80}'..='\\u{10cb2}' | '\\u{10cc0}'..='\\u{10cf2}' | '\\u{118a0}'..='\\u{118df}'
                | '\\u{16e40}'..='\\u{16e7f}' | '\\u{1d400}'..='\\u{1d454}' | '\\u{1d456}'..='\\u{1d49c}' | '\\u{1d49e}'..='\\u{1d49f}'
                | '\\u{1d4a2}' | '\\u{1d4a5}'..='\\u{1d4a6}' | '\\u{1d4a9}'..='\\u{1d4ac}' | '\\u{1d4ae}'..='\\u{1d4b9}'
                | '\\u{1d4bb}' | '\\u{1d4bd}'..='\\u{1d4c3}' | '\\u{1d4c5}'..='\\u{1d505}' | '\\u{1d507}'..='\\u{1d50a}'
                | '\\u{1d50d}'..='\\u{1d514}' | '\\u{1d516}'..='\\u{1d51c}' | '\\u{1d51e}'..='\\u{1d539}' | '\\u{1d53b}'..='\\u{1d53e}'
                | '\\u{1d540}'..='\\u{1d544}' | '\\u{1d546}' | '\\u{1d54a}'..='\\u{1d550}' | '\\u{1d552}'..='\\u{1d6a5}'
                | '\\u{1d6a8}'..='\\u{1d6c0}' | '\\u{1d6c2}'..='\\u{1d6da}' | '\\u{1d6dc}'..='\\u{1d6fa}' | '\\u{1d6fc}'..='\\u{1d714}'
                | '\\u{1d716}'..='\\u{1d734}' | '\\u{1d736}'..='\\u{1d74e}' | '\\u{1d750}'..='\\u{1d76e}' | '\\u{1d770}'..='\\u{1d788}'
                | '\\u{1d78a}'..='\\u{1d7a8}' | '\\u{1d7aa}'..='\\u{1d7c2}' | '\\u{1d7c4}'..='\\u{1d7cb}' | '\\u{1df00}'..='\\u{1df09}'
                | '\\u{1df0b}'..='\\u{1df1e}' | '\\u{1df25}'..='\\u{1df2a}' | '\\u{1e900}'..='\\u{1e943}' | '\\u{1f130}'..='\\u{1f149}'
                | '\\u{1f150}'..='\\u{1f169}' | '\\u{1f170}'..='\\u{1f189}')
}
fn __onyx_upper(s: &str) -> String {
    // CPython 3.12 Unicode case mapping; exceptions where Rust differs.
    if s.is_ascii() {
        return s.to_ascii_uppercase();
    }
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
        '\\u{19b}' => out.push(c),
        '\\u{264}' => out.push(c),
        '\\u{277}' => out.push(c),
        '\\u{27c}' => out.push(c),
        '\\u{1c8a}' => out.push(c),
        '\\u{a7cd}' => out.push(c),
        '\\u{a7cf}' => out.push(c),
        '\\u{a7d3}' => out.push(c),
        '\\u{a7d5}' => out.push(c),
        '\\u{a7db}' => out.push(c),
        '\\u{ab4b}' => out.push(c),
        '\\u{ab4c}' => out.push(c),
        '\\u{10d70}' => out.push(c),
        '\\u{10d71}' => out.push(c),
        '\\u{10d72}' => out.push(c),
        '\\u{10d73}' => out.push(c),
        '\\u{10d74}' => out.push(c),
        '\\u{10d75}' => out.push(c),
        '\\u{10d76}' => out.push(c),
        '\\u{10d77}' => out.push(c),
        '\\u{10d78}' => out.push(c),
        '\\u{10d79}' => out.push(c),
        '\\u{10d7a}' => out.push(c),
        '\\u{10d7b}' => out.push(c),
        '\\u{10d7c}' => out.push(c),
        '\\u{10d7d}' => out.push(c),
        '\\u{10d7e}' => out.push(c),
        '\\u{10d7f}' => out.push(c),
        '\\u{10d80}' => out.push(c),
        '\\u{10d81}' => out.push(c),
        '\\u{10d82}' => out.push(c),
        '\\u{10d83}' => out.push(c),
        '\\u{10d84}' => out.push(c),
        '\\u{10d85}' => out.push(c),
        '\\u{16ebb}' => out.push(c),
        '\\u{16ebc}' => out.push(c),
        '\\u{16ebd}' => out.push(c),
        '\\u{16ebe}' => out.push(c),
        '\\u{16ebf}' => out.push(c),
        '\\u{16ec0}' => out.push(c),
        '\\u{16ec1}' => out.push(c),
        '\\u{16ec2}' => out.push(c),
        '\\u{16ec3}' => out.push(c),
        '\\u{16ec4}' => out.push(c),
        '\\u{16ec5}' => out.push(c),
        '\\u{16ec6}' => out.push(c),
        '\\u{16ec7}' => out.push(c),
        '\\u{16ec8}' => out.push(c),
        '\\u{16ec9}' => out.push(c),
        '\\u{16eca}' => out.push(c),
        '\\u{16ecb}' => out.push(c),
        '\\u{16ecc}' => out.push(c),
        '\\u{16ecd}' => out.push(c),
        '\\u{16ece}' => out.push(c),
        '\\u{16ecf}' => out.push(c),
        '\\u{16ed0}' => out.push(c),
        '\\u{16ed1}' => out.push(c),
        '\\u{16ed2}' => out.push(c),
        '\\u{16ed3}' => out.push(c),
        '\\u{1df41}' => out.push(c),
        '\\u{1df49}' => out.push(c),
        '\\u{1df4b}' => out.push(c),
        '\\u{1df4e}' => out.push(c),
        '\\u{1df52}' => out.push(c),
        '\\u{1df69}' => out.push(c),
        '\\u{1df6b}' => out.push(c),
        '\\u{1df6d}' => out.push(c),
        '\\u{1df6f}' => out.push(c),
        '\\u{1df73}' => out.push(c),
        '\\u{1df75}' => out.push(c),
        '\\u{1df77}' => out.push(c),
        '\\u{1df79}' => out.push(c),
        '\\u{1df7b}' => out.push(c),
        '\\u{1df7d}' => out.push(c),
        '\\u{1df7f}' => out.push(c),
        '\\u{1df95}' => out.push(c),
        _ => out.extend(c.to_uppercase()),
        }
    }
    out
}
fn __onyx_lower(s: &str) -> String {
    if s.is_ascii() {
        return s.to_ascii_lowercase();
    }
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    for (i, &c) in chars.iter().enumerate() {
        if c == '\\u{3a3}' {
            let ignorable = |x: &char| matches!(*x,
                '\\u{27}' | '\\u{2e}' | '\\u{3a}' | '\\u{5e}'
                | '\\u{60}' | '\\u{a8}' | '\\u{ad}' | '\\u{af}'
                | '\\u{b4}' | '\\u{b7}'..='\\u{b8}' | '\\u{2b0}'..='\\u{36f}' | '\\u{374}'..='\\u{375}'
                | '\\u{37a}' | '\\u{384}'..='\\u{385}' | '\\u{387}' | '\\u{483}'..='\\u{489}'
                | '\\u{559}' | '\\u{55f}' | '\\u{591}'..='\\u{5bd}' | '\\u{5bf}'
                | '\\u{5c1}'..='\\u{5c2}' | '\\u{5c4}'..='\\u{5c5}' | '\\u{5c7}' | '\\u{5f4}'
                | '\\u{600}'..='\\u{605}' | '\\u{610}'..='\\u{61a}' | '\\u{61c}' | '\\u{640}'
                | '\\u{64b}'..='\\u{65f}' | '\\u{670}' | '\\u{6d6}'..='\\u{6dd}' | '\\u{6df}'..='\\u{6e8}'
                | '\\u{6ea}'..='\\u{6ed}' | '\\u{70f}' | '\\u{711}' | '\\u{730}'..='\\u{74a}'
                | '\\u{7a6}'..='\\u{7b0}' | '\\u{7eb}'..='\\u{7f5}' | '\\u{7fa}' | '\\u{7fd}'
                | '\\u{816}'..='\\u{82d}' | '\\u{859}'..='\\u{85b}' | '\\u{888}' | '\\u{890}'..='\\u{891}'
                | '\\u{898}'..='\\u{89f}' | '\\u{8c9}'..='\\u{902}' | '\\u{93a}' | '\\u{93c}'
                | '\\u{941}'..='\\u{948}' | '\\u{94d}' | '\\u{951}'..='\\u{957}' | '\\u{962}'..='\\u{963}'
                | '\\u{971}' | '\\u{981}' | '\\u{9bc}' | '\\u{9c1}'..='\\u{9c4}'
                | '\\u{9cd}' | '\\u{9e2}'..='\\u{9e3}' | '\\u{9fe}' | '\\u{a01}'..='\\u{a02}'
                | '\\u{a3c}' | '\\u{a41}'..='\\u{a42}' | '\\u{a47}'..='\\u{a48}' | '\\u{a4b}'..='\\u{a4d}'
                | '\\u{a51}' | '\\u{a70}'..='\\u{a71}' | '\\u{a75}' | '\\u{a81}'..='\\u{a82}'
                | '\\u{abc}' | '\\u{ac1}'..='\\u{ac5}' | '\\u{ac7}'..='\\u{ac8}' | '\\u{acd}'
                | '\\u{ae2}'..='\\u{ae3}' | '\\u{afa}'..='\\u{aff}' | '\\u{b01}' | '\\u{b3c}'
                | '\\u{b3f}' | '\\u{b41}'..='\\u{b44}' | '\\u{b4d}' | '\\u{b55}'..='\\u{b56}'
                | '\\u{b62}'..='\\u{b63}' | '\\u{b82}' | '\\u{bc0}' | '\\u{bcd}'
                | '\\u{c00}' | '\\u{c04}' | '\\u{c3c}' | '\\u{c3e}'..='\\u{c40}'
                | '\\u{c46}'..='\\u{c48}' | '\\u{c4a}'..='\\u{c4d}' | '\\u{c55}'..='\\u{c56}' | '\\u{c62}'..='\\u{c63}'
                | '\\u{c81}' | '\\u{cbc}' | '\\u{cbf}' | '\\u{cc6}'
                | '\\u{ccc}'..='\\u{ccd}' | '\\u{ce2}'..='\\u{ce3}' | '\\u{d00}'..='\\u{d01}' | '\\u{d3b}'..='\\u{d3c}'
                | '\\u{d41}'..='\\u{d44}' | '\\u{d4d}' | '\\u{d62}'..='\\u{d63}' | '\\u{d81}'
                | '\\u{dca}' | '\\u{dd2}'..='\\u{dd4}' | '\\u{dd6}' | '\\u{e31}'
                | '\\u{e34}'..='\\u{e3a}' | '\\u{e46}'..='\\u{e4e}' | '\\u{eb1}' | '\\u{eb4}'..='\\u{ebc}'
                | '\\u{ec6}' | '\\u{ec8}'..='\\u{ece}' | '\\u{f18}'..='\\u{f19}' | '\\u{f35}'
                | '\\u{f37}' | '\\u{f39}' | '\\u{f71}'..='\\u{f7e}' | '\\u{f80}'..='\\u{f84}'
                | '\\u{f86}'..='\\u{f87}' | '\\u{f8d}'..='\\u{f97}' | '\\u{f99}'..='\\u{fbc}' | '\\u{fc6}'
                | '\\u{102d}'..='\\u{1030}' | '\\u{1032}'..='\\u{1037}' | '\\u{1039}'..='\\u{103a}' | '\\u{103d}'..='\\u{103e}'
                | '\\u{1058}'..='\\u{1059}' | '\\u{105e}'..='\\u{1060}' | '\\u{1071}'..='\\u{1074}' | '\\u{1082}'
                | '\\u{1085}'..='\\u{1086}' | '\\u{108d}' | '\\u{109d}' | '\\u{10fc}'
                | '\\u{135d}'..='\\u{135f}' | '\\u{1712}'..='\\u{1714}' | '\\u{1732}'..='\\u{1733}' | '\\u{1752}'..='\\u{1753}'
                | '\\u{1772}'..='\\u{1773}' | '\\u{17b4}'..='\\u{17b5}' | '\\u{17b7}'..='\\u{17bd}' | '\\u{17c6}'
                | '\\u{17c9}'..='\\u{17d3}' | '\\u{17d7}' | '\\u{17dd}' | '\\u{180b}'..='\\u{180f}'
                | '\\u{1843}' | '\\u{1885}'..='\\u{1886}' | '\\u{18a9}' | '\\u{1920}'..='\\u{1922}'
                | '\\u{1927}'..='\\u{1928}' | '\\u{1932}' | '\\u{1939}'..='\\u{193b}' | '\\u{1a17}'..='\\u{1a18}'
                | '\\u{1a1b}' | '\\u{1a56}' | '\\u{1a58}'..='\\u{1a5e}' | '\\u{1a60}'
                | '\\u{1a62}' | '\\u{1a65}'..='\\u{1a6c}' | '\\u{1a73}'..='\\u{1a7c}' | '\\u{1a7f}'
                | '\\u{1aa7}' | '\\u{1ab0}'..='\\u{1ace}' | '\\u{1b00}'..='\\u{1b03}' | '\\u{1b34}'
                | '\\u{1b36}'..='\\u{1b3a}' | '\\u{1b3c}' | '\\u{1b42}' | '\\u{1b6b}'..='\\u{1b73}'
                | '\\u{1b80}'..='\\u{1b81}' | '\\u{1ba2}'..='\\u{1ba5}' | '\\u{1ba8}'..='\\u{1ba9}' | '\\u{1bab}'..='\\u{1bad}'
                | '\\u{1be6}' | '\\u{1be8}'..='\\u{1be9}' | '\\u{1bed}' | '\\u{1bef}'..='\\u{1bf1}'
                | '\\u{1c2c}'..='\\u{1c33}' | '\\u{1c36}'..='\\u{1c37}' | '\\u{1c78}'..='\\u{1c7d}' | '\\u{1cd0}'..='\\u{1cd2}'
                | '\\u{1cd4}'..='\\u{1ce0}' | '\\u{1ce2}'..='\\u{1ce8}' | '\\u{1ced}' | '\\u{1cf4}'
                | '\\u{1cf8}'..='\\u{1cf9}' | '\\u{1d2c}'..='\\u{1d6a}' | '\\u{1d78}' | '\\u{1d9b}'..='\\u{1dff}'
                | '\\u{1fbd}' | '\\u{1fbf}'..='\\u{1fc1}' | '\\u{1fcd}'..='\\u{1fcf}' | '\\u{1fdd}'..='\\u{1fdf}'
                | '\\u{1fed}'..='\\u{1fef}' | '\\u{1ffd}'..='\\u{1ffe}' | '\\u{200b}'..='\\u{200f}' | '\\u{2018}'..='\\u{2019}'
                | '\\u{2024}' | '\\u{2027}' | '\\u{202a}'..='\\u{202e}' | '\\u{2060}'..='\\u{2064}'
                | '\\u{2066}'..='\\u{206f}' | '\\u{2071}' | '\\u{207f}' | '\\u{2090}'..='\\u{209c}'
                | '\\u{20d0}'..='\\u{20f0}' | '\\u{2c7c}'..='\\u{2c7d}' | '\\u{2cef}'..='\\u{2cf1}' | '\\u{2d6f}'
                | '\\u{2d7f}' | '\\u{2de0}'..='\\u{2dff}' | '\\u{2e2f}' | '\\u{3005}'
                | '\\u{302a}'..='\\u{302d}' | '\\u{3031}'..='\\u{3035}' | '\\u{303b}' | '\\u{3099}'..='\\u{309e}'
                | '\\u{30fc}'..='\\u{30fe}' | '\\u{a015}' | '\\u{a4f8}'..='\\u{a4fd}' | '\\u{a60c}'
                | '\\u{a66f}'..='\\u{a672}' | '\\u{a674}'..='\\u{a67d}' | '\\u{a67f}' | '\\u{a69c}'..='\\u{a69f}'
                | '\\u{a6f0}'..='\\u{a6f1}' | '\\u{a700}'..='\\u{a721}' | '\\u{a770}' | '\\u{a788}'..='\\u{a78a}'
                | '\\u{a7f2}'..='\\u{a7f4}' | '\\u{a7f8}'..='\\u{a7f9}' | '\\u{a802}' | '\\u{a806}'
                | '\\u{a80b}' | '\\u{a825}'..='\\u{a826}' | '\\u{a82c}' | '\\u{a8c4}'..='\\u{a8c5}'
                | '\\u{a8e0}'..='\\u{a8f1}' | '\\u{a8ff}' | '\\u{a926}'..='\\u{a92d}' | '\\u{a947}'..='\\u{a951}'
                | '\\u{a980}'..='\\u{a982}' | '\\u{a9b3}' | '\\u{a9b6}'..='\\u{a9b9}' | '\\u{a9bc}'..='\\u{a9bd}'
                | '\\u{a9cf}' | '\\u{a9e5}'..='\\u{a9e6}' | '\\u{aa29}'..='\\u{aa2e}' | '\\u{aa31}'..='\\u{aa32}'
                | '\\u{aa35}'..='\\u{aa36}' | '\\u{aa43}' | '\\u{aa4c}' | '\\u{aa70}'
                | '\\u{aa7c}' | '\\u{aab0}' | '\\u{aab2}'..='\\u{aab4}' | '\\u{aab7}'..='\\u{aab8}'
                | '\\u{aabe}'..='\\u{aabf}' | '\\u{aac1}' | '\\u{aadd}' | '\\u{aaec}'..='\\u{aaed}'
                | '\\u{aaf3}'..='\\u{aaf4}' | '\\u{aaf6}' | '\\u{ab5b}'..='\\u{ab5f}' | '\\u{ab69}'..='\\u{ab6b}'
                | '\\u{abe5}' | '\\u{abe8}' | '\\u{abed}' | '\\u{fb1e}'
                | '\\u{fbb2}'..='\\u{fbc2}' | '\\u{fe00}'..='\\u{fe0f}' | '\\u{fe13}' | '\\u{fe20}'..='\\u{fe2f}'
                | '\\u{fe52}' | '\\u{fe55}' | '\\u{feff}' | '\\u{ff07}'
                | '\\u{ff0e}' | '\\u{ff1a}' | '\\u{ff3e}' | '\\u{ff40}'
                | '\\u{ff70}' | '\\u{ff9e}'..='\\u{ff9f}' | '\\u{ffe3}' | '\\u{fff9}'..='\\u{fffb}'
                | '\\u{101fd}' | '\\u{102e0}' | '\\u{10376}'..='\\u{1037a}' | '\\u{10780}'..='\\u{10785}'
                | '\\u{10787}'..='\\u{107b0}' | '\\u{107b2}'..='\\u{107ba}' | '\\u{10a01}'..='\\u{10a03}' | '\\u{10a05}'..='\\u{10a06}'
                | '\\u{10a0c}'..='\\u{10a0f}' | '\\u{10a38}'..='\\u{10a3a}' | '\\u{10a3f}' | '\\u{10ae5}'..='\\u{10ae6}'
                | '\\u{10d24}'..='\\u{10d27}' | '\\u{10eab}'..='\\u{10eac}' | '\\u{10efd}'..='\\u{10eff}' | '\\u{10f46}'..='\\u{10f50}'
                | '\\u{10f82}'..='\\u{10f85}' | '\\u{11001}' | '\\u{11038}'..='\\u{11046}' | '\\u{11070}'
                | '\\u{11073}'..='\\u{11074}' | '\\u{1107f}'..='\\u{11081}' | '\\u{110b3}'..='\\u{110b6}' | '\\u{110b9}'..='\\u{110ba}'
                | '\\u{110bd}' | '\\u{110c2}' | '\\u{110cd}' | '\\u{11100}'..='\\u{11102}'
                | '\\u{11127}'..='\\u{1112b}' | '\\u{1112d}'..='\\u{11134}' | '\\u{11173}' | '\\u{11180}'..='\\u{11181}'
                | '\\u{111b6}'..='\\u{111be}' | '\\u{111c9}'..='\\u{111cc}' | '\\u{111cf}' | '\\u{1122f}'..='\\u{11231}'
                | '\\u{11234}' | '\\u{11236}'..='\\u{11237}' | '\\u{1123e}' | '\\u{11241}'
                | '\\u{112df}' | '\\u{112e3}'..='\\u{112ea}' | '\\u{11300}'..='\\u{11301}' | '\\u{1133b}'..='\\u{1133c}'
                | '\\u{11340}' | '\\u{11366}'..='\\u{1136c}' | '\\u{11370}'..='\\u{11374}' | '\\u{11438}'..='\\u{1143f}'
                | '\\u{11442}'..='\\u{11444}' | '\\u{11446}' | '\\u{1145e}' | '\\u{114b3}'..='\\u{114b8}'
                | '\\u{114ba}' | '\\u{114bf}'..='\\u{114c0}' | '\\u{114c2}'..='\\u{114c3}' | '\\u{115b2}'..='\\u{115b5}'
                | '\\u{115bc}'..='\\u{115bd}' | '\\u{115bf}'..='\\u{115c0}' | '\\u{115dc}'..='\\u{115dd}' | '\\u{11633}'..='\\u{1163a}'
                | '\\u{1163d}' | '\\u{1163f}'..='\\u{11640}' | '\\u{116ab}' | '\\u{116ad}'
                | '\\u{116b0}'..='\\u{116b5}' | '\\u{116b7}' | '\\u{1171d}'..='\\u{1171f}' | '\\u{11722}'..='\\u{11725}'
                | '\\u{11727}'..='\\u{1172b}' | '\\u{1182f}'..='\\u{11837}' | '\\u{11839}'..='\\u{1183a}' | '\\u{1193b}'..='\\u{1193c}'
                | '\\u{1193e}' | '\\u{11943}' | '\\u{119d4}'..='\\u{119d7}' | '\\u{119da}'..='\\u{119db}'
                | '\\u{119e0}' | '\\u{11a01}'..='\\u{11a0a}' | '\\u{11a33}'..='\\u{11a38}' | '\\u{11a3b}'..='\\u{11a3e}'
                | '\\u{11a47}' | '\\u{11a51}'..='\\u{11a56}' | '\\u{11a59}'..='\\u{11a5b}' | '\\u{11a8a}'..='\\u{11a96}'
                | '\\u{11a98}'..='\\u{11a99}' | '\\u{11c30}'..='\\u{11c36}' | '\\u{11c38}'..='\\u{11c3d}' | '\\u{11c3f}'
                | '\\u{11c92}'..='\\u{11ca7}' | '\\u{11caa}'..='\\u{11cb0}' | '\\u{11cb2}'..='\\u{11cb3}' | '\\u{11cb5}'..='\\u{11cb6}'
                | '\\u{11d31}'..='\\u{11d36}' | '\\u{11d3a}' | '\\u{11d3c}'..='\\u{11d3d}' | '\\u{11d3f}'..='\\u{11d45}'
                | '\\u{11d47}' | '\\u{11d90}'..='\\u{11d91}' | '\\u{11d95}' | '\\u{11d97}'
                | '\\u{11ef3}'..='\\u{11ef4}' | '\\u{11f00}'..='\\u{11f01}' | '\\u{11f36}'..='\\u{11f3a}' | '\\u{11f40}'
                | '\\u{11f42}' | '\\u{13430}'..='\\u{13440}' | '\\u{13447}'..='\\u{13455}' | '\\u{16af0}'..='\\u{16af4}'
                | '\\u{16b30}'..='\\u{16b36}' | '\\u{16b40}'..='\\u{16b43}' | '\\u{16f4f}' | '\\u{16f8f}'..='\\u{16f9f}'
                | '\\u{16fe0}'..='\\u{16fe1}' | '\\u{16fe3}'..='\\u{16fe4}' | '\\u{1aff0}'..='\\u{1aff3}' | '\\u{1aff5}'..='\\u{1affb}'
                | '\\u{1affd}'..='\\u{1affe}' | '\\u{1bc9d}'..='\\u{1bc9e}' | '\\u{1bca0}'..='\\u{1bca3}' | '\\u{1cf00}'..='\\u{1cf2d}'
                | '\\u{1cf30}'..='\\u{1cf46}' | '\\u{1d167}'..='\\u{1d169}' | '\\u{1d173}'..='\\u{1d182}' | '\\u{1d185}'..='\\u{1d18b}'
                | '\\u{1d1aa}'..='\\u{1d1ad}' | '\\u{1d242}'..='\\u{1d244}' | '\\u{1da00}'..='\\u{1da36}' | '\\u{1da3b}'..='\\u{1da6c}'
                | '\\u{1da75}' | '\\u{1da84}' | '\\u{1da9b}'..='\\u{1da9f}' | '\\u{1daa1}'..='\\u{1daaf}'
                | '\\u{1e000}'..='\\u{1e006}' | '\\u{1e008}'..='\\u{1e018}' | '\\u{1e01b}'..='\\u{1e021}' | '\\u{1e023}'..='\\u{1e024}'
                | '\\u{1e026}'..='\\u{1e02a}' | '\\u{1e030}'..='\\u{1e06d}' | '\\u{1e08f}' | '\\u{1e130}'..='\\u{1e13d}'
                | '\\u{1e2ae}' | '\\u{1e2ec}'..='\\u{1e2ef}' | '\\u{1e4eb}'..='\\u{1e4ef}' | '\\u{1e8d0}'..='\\u{1e8d6}'
                | '\\u{1e944}'..='\\u{1e94b}' | '\\u{1f3fb}'..='\\u{1f3ff}' | '\\u{e0001}' | '\\u{e0020}'..='\\u{e007f}'
                | '\\u{e0100}'..='\\u{e01ef}');
            let prev_cased = chars[..i].iter().rev()
                .find(|x| !ignorable(x))
                .map(|x| __onyx_cased(*x))
                .unwrap_or(false);
            let next_cased = chars[i + 1..].iter()
                .find(|x| !ignorable(x))
                .map(|x| __onyx_cased(*x))
                .unwrap_or(false);
            out.push(if prev_cased && !next_cased {
                '\\u{3c2}'
            } else {
                '\\u{3c3}'
            });
            continue;;
        }
        match c {
        '\\u{1c89}' => out.push(c),
        '\\u{a7cb}' => out.push(c),
        '\\u{a7cc}' => out.push(c),
        '\\u{a7ce}' => out.push(c),
        '\\u{a7d2}' => out.push(c),
        '\\u{a7d4}' => out.push(c),
        '\\u{a7da}' => out.push(c),
        '\\u{a7dc}' => out.push(c),
        '\\u{a7dd}' => out.push(c),
        '\\u{a7e2}' => out.push(c),
        '\\u{ab6c}' => out.push(c),
        '\\u{ab6d}' => out.push(c),
        '\\u{10d50}' => out.push(c),
        '\\u{10d51}' => out.push(c),
        '\\u{10d52}' => out.push(c),
        '\\u{10d53}' => out.push(c),
        '\\u{10d54}' => out.push(c),
        '\\u{10d55}' => out.push(c),
        '\\u{10d56}' => out.push(c),
        '\\u{10d57}' => out.push(c),
        '\\u{10d58}' => out.push(c),
        '\\u{10d59}' => out.push(c),
        '\\u{10d5a}' => out.push(c),
        '\\u{10d5b}' => out.push(c),
        '\\u{10d5c}' => out.push(c),
        '\\u{10d5d}' => out.push(c),
        '\\u{10d5e}' => out.push(c),
        '\\u{10d5f}' => out.push(c),
        '\\u{10d60}' => out.push(c),
        '\\u{10d61}' => out.push(c),
        '\\u{10d62}' => out.push(c),
        '\\u{10d63}' => out.push(c),
        '\\u{10d64}' => out.push(c),
        '\\u{10d65}' => out.push(c),
        '\\u{16ea0}' => out.push(c),
        '\\u{16ea1}' => out.push(c),
        '\\u{16ea2}' => out.push(c),
        '\\u{16ea3}' => out.push(c),
        '\\u{16ea4}' => out.push(c),
        '\\u{16ea5}' => out.push(c),
        '\\u{16ea6}' => out.push(c),
        '\\u{16ea7}' => out.push(c),
        '\\u{16ea8}' => out.push(c),
        '\\u{16ea9}' => out.push(c),
        '\\u{16eaa}' => out.push(c),
        '\\u{16eab}' => out.push(c),
        '\\u{16eac}' => out.push(c),
        '\\u{16ead}' => out.push(c),
        '\\u{16eae}' => out.push(c),
        '\\u{16eaf}' => out.push(c),
        '\\u{16eb0}' => out.push(c),
        '\\u{16eb1}' => out.push(c),
        '\\u{16eb2}' => out.push(c),
        '\\u{16eb3}' => out.push(c),
        '\\u{16eb4}' => out.push(c),
        '\\u{16eb5}' => out.push(c),
        '\\u{16eb6}' => out.push(c),
        '\\u{16eb7}' => out.push(c),
        '\\u{16eb8}' => out.push(c),
        '\\u{1df40}' => out.push(c),
        '\\u{1df48}' => out.push(c),
        '\\u{1df4a}' => out.push(c),
        '\\u{1df4d}' => out.push(c),
        '\\u{1df51}' => out.push(c),
        '\\u{1df68}' => out.push(c),
        '\\u{1df6a}' => out.push(c),
        '\\u{1df6c}' => out.push(c),
        '\\u{1df6e}' => out.push(c),
        '\\u{1df72}' => out.push(c),
        '\\u{1df74}' => out.push(c),
        '\\u{1df76}' => out.push(c),
        '\\u{1df78}' => out.push(c),
        '\\u{1df7a}' => out.push(c),
        '\\u{1df7c}' => out.push(c),
        '\\u{1df7e}' => out.push(c),
        _ => out.extend(c.to_lowercase()),
        }
    }
    out
}
fn __onyx_fmt_float(v: f64) -> String {
    if v.is_nan() {
        return "nan".to_string();
    }
    if v.is_infinite() {
        return if v > 0.0 { "inf".to_string() } else { "-inf".to_string() };
    }
    if v == 0.0 {
        return if v.is_sign_negative() { "-0.0".to_string() } else { "0.0".to_string() };
    }
    let sign = if v < 0.0 { "-" } else { "" };
    // Shortest round-trip digits matching CPython repr: at each
    // precision try floor/ceil digit strings, closest first, ties even.
    let mut sci = format!("{:e}", v.abs());
    for prec in 0..=16usize {
        let hi = format!("{:.*e}", prec + 60, v.abs());
        let (hi_m, hi_e) = hi.split_once('e').unwrap();
        let hi_digits: String = hi_m.chars().filter(|c| *c != '.').collect();
        let floor_digs = hi_digits[..prec + 1].to_string();
        let rest = &hi_digits[prec + 1..];
        let mut ceil_bytes = floor_digs.clone().into_bytes();
        let mut i = ceil_bytes.len();
        loop {
            if i == 0 { ceil_bytes.insert(0, b'1'); break; }
            i -= 1;
            if ceil_bytes[i] == b'9' { ceil_bytes[i] = b'0'; }
            else { ceil_bytes[i] += 1; break; }
        }
        let ceil_digs = String::from_utf8(ceil_bytes).unwrap();
        let frac_cmp = if rest.starts_with('5')
            && rest[1..].chars().all(|c| c == '0') { 0 }
            else if rest > "5" { 1 } else { -1 };
        let order: Vec<String> = if frac_cmp < 0 {
            vec![floor_digs.clone(), ceil_digs.clone()]
        } else if frac_cmp > 0 {
            vec![ceil_digs.clone(), floor_digs.clone()]
        } else if (floor_digs.as_bytes()[prec] - b'0') % 2 == 0 {
            vec![floor_digs.clone(), ceil_digs.clone()]
        } else {
            vec![ceil_digs.clone(), floor_digs.clone()]
        };
        let mut found = false;
        for digs in order {
            let (d, e) = if digs.len() > prec + 1 {
                // 999.. -> 100.. with exponent +1, same precision digits
                (digs[..prec + 1].to_string(),
                 hi_e.parse::<i32>().unwrap() + 1)
            } else {
                (digs, hi_e.parse::<i32>().unwrap())
            };
            let mant = if prec == 0 { d.clone() }
                else { format!("{}.{}", &d[..1], &d[1..]) };
            let cand = format!("{}e{}", mant, e);
            if cand.parse::<f64>() == Ok(v.abs()) {
                sci = cand;
                found = true;
                break;
            }
        }
        if found { break; }
    }
    let (mantissa, exp_text) = sci.split_once('e').unwrap();
    let exp: i32 = exp_text.parse().unwrap();
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    let digits = digits.trim_end_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };
    if exp < -4 || exp >= 16 {
        let mant = if digits.len() == 1 {
            digits.to_string()
        } else {
            format!("{}.{}", &digits[..1], &digits[1..])
        };
        return format!("{}{}e{}{:02}", sign, mant,
                       if exp < 0 { "-" } else { "+" }, exp.abs());
    }
    if exp >= 0 {
        let int_len = (exp + 1) as usize;
        if digits.len() <= int_len {
            let mut out = digits.to_string();
            while out.len() < int_len {
                out.push('0');
            }
            return format!("{}{}.0", sign, out);
        }
        return format!("{}{}.{}", sign, &digits[..int_len], &digits[int_len..]);
    }
    let zeros = (-exp - 1) as usize;
    format!("{}0.{}{}", sign, "0".repeat(zeros), digits)
}

#[inline(always)]
fn __onyx_add(a: i64, b: i64, line: i64) -> i64 {
    if __ONYX_OVERFLOW_CHECKS {
        match a.checked_add(b) {
            Some(v) => v,
            None => __onyx_fail_line("integer overflow in +", line),
        }
    } else {
        a.wrapping_add(b)
    }
}

#[inline(always)]
fn __onyx_sub(a: i64, b: i64, line: i64) -> i64 {
    if __ONYX_OVERFLOW_CHECKS {
        match a.checked_sub(b) {
            Some(v) => v,
            None => __onyx_fail_line("integer overflow in -", line),
        }
    } else {
        a.wrapping_sub(b)
    }
}

#[inline(always)]
fn __onyx_mul(a: i64, b: i64, line: i64) -> i64 {
    if __ONYX_OVERFLOW_CHECKS {
        match a.checked_mul(b) {
            Some(v) => v,
            None => __onyx_fail_line("integer overflow in *", line),
        }
    } else {
        a.wrapping_mul(b)
    }
}

// Checked arithmetic as handled error values (Claude fix 5):
// checked_add/sub/mul/div return result[int]; overflow (and
// division by zero in checked_div, which is floor division like
// //) is an err value the caller must handle, in safe and
// --unchecked-overflow mode alike -- that is the point of asking
// for the checked form.  The ordinary operators keep failing
// loudly with the ONYX line, exactly as documented.
fn __onyx_checked_add(a: i64, b: i64) -> Result<i64, String> {
    match a.checked_add(b) {
        Some(v) => Ok(v),
        None => Err("integer overflow in checked_add".to_string()),
    }
}

fn __onyx_checked_sub(a: i64, b: i64) -> Result<i64, String> {
    match a.checked_sub(b) {
        Some(v) => Ok(v),
        None => Err("integer overflow in checked_sub".to_string()),
    }
}

fn __onyx_checked_mul(a: i64, b: i64) -> Result<i64, String> {
    match a.checked_mul(b) {
        Some(v) => Ok(v),
        None => Err("integer overflow in checked_mul".to_string()),
    }
}

fn __onyx_checked_div(a: i64, b: i64) -> Result<i64, String> {
    if b == 0 {
        return Err("division by zero in checked_div".to_string());
    }
    if a == i64::MIN && b == -1 {
        return Err("integer overflow in checked_div".to_string());
    }
    // Floor division, like // (not Rust's truncating /).
    if (a >= 0 && b > 0) || (a <= 0 && b < 0) {
        Ok(a / b)
    } else {
        let q = a / b;
        Ok(if a % b != 0 { q - 1 } else { q })
    }
}

#[inline(always)]
fn __onyx_neg(a: i64, line: i64) -> i64 {
    if __ONYX_OVERFLOW_CHECKS {
        match a.checked_neg() {
            Some(v) => v,
            None => __onyx_fail_line("integer overflow in unary -", line),
        }
    } else {
        a.wrapping_neg()
    }
}

#[inline(always)]
fn __onyx_abs(a: i64, line: i64) -> i64 {
    if __ONYX_OVERFLOW_CHECKS {
        match a.checked_abs() {
            Some(v) => v,
            None => __onyx_fail_line("integer overflow in abs(...)", line),
        }
    } else {
        a.wrapping_abs()
    }
}

#[inline(always)]
fn __onyx_shl(a: i64, b: i64, line: i64) -> i64 {
    if b < 0 {
        __onyx_fail_line("negative shift count", line);
    }
    if a == 0 {
        return 0;
    }
    if __ONYX_OVERFLOW_CHECKS {
        if b >= 64 {
            __onyx_fail_line("integer overflow in <<", line);
        }
        match a.checked_shl(b as u32) {
            Some(v) => {
                // checked_shl only checks the shift amount; Python
                // semantics need the mathematical result to fit i64.
                if v >> b != a {
                    __onyx_fail_line("integer overflow in <<", line);
                }
                v
            }
            None => __onyx_fail_line("integer overflow in <<", line),
        }
    } else if b >= 64 {
        0
    } else {
        a.wrapping_shl(b as u32)
    }
}

#[inline(always)]
fn __onyx_shr(a: i64, b: i64, line: i64) -> i64 {
    if b < 0 {
        __onyx_fail_line("negative shift count", line);
    }
    if b >= 64 {
        return if a < 0 { -1 } else { 0 };
    }
    a >> b
}

#[inline(always)]
fn __onyx_floordiv(a: i64, b: i64, line: i64) -> i64 {
    if b == 0 {
        __onyx_fail_line("division by zero", line);
    }
    if a == i64::MIN && b == -1 {
        __onyx_fail_line("integer overflow in //", line);
    }
    if (a >= 0 && b > 0) || (a <= 0 && b < 0) {
        a / b
    } else {
        let q = a / b;
        if a % b != 0 {
            q - 1
        } else {
            q
        }
    }
}

#[inline(always)]
fn __onyx_mod(a: i64, b: i64, line: i64) -> i64 {
    if b == 0 {
        __onyx_fail_line("modulo by zero", line);
    }
    if (a >= 0 && b > 0) || (a <= 0 && b < 0 && !(a == i64::MIN && b == -1)) {
        a % b
    } else if a == i64::MIN && b == -1 {
        0
    } else {
        let r = a % b;
        if r != 0 {
            r + b
        } else {
            r
        }
    }
}

fn __onyx_pow(base: i64, exp: i64, line: i64) -> i64 {
    if exp < 0 {
        __onyx_fail_line("negative exponent for int ** (use float)", line);
    }
    let mut result: i64 = 1;
    let mut b = base;
    let mut e = exp;
    while e > 0 {
        if e % 2 == 1 {
            result = if __ONYX_OVERFLOW_CHECKS {
                match result.checked_mul(b) {
                    Some(v) => v,
                    None => __onyx_fail_line("integer overflow in **", line),
                }
            } else {
                result.wrapping_mul(b)
            };
        }
        e /= 2;
        if e > 0 {
            b = if __ONYX_OVERFLOW_CHECKS {
                match b.checked_mul(b) {
                    Some(v) => v,
                    None => __onyx_fail_line("integer overflow in **", line),
                }
            } else {
                b.wrapping_mul(b)
            };
        }
    }
    result
}

fn __onyx_fpow(a: f64, b: f64, line: i64) -> f64 {
    if a < 0.0 && a.is_finite() && b.is_finite() && b.fract() != 0.0 {
        __onyx_fail_line("negative base with a fractional exponent gives a complex result, which ONYX does not support", line);
    }
    if a == 0.0 && b < 0.0 {
        if b.is_infinite() {
            return f64::INFINITY;
        }
        __onyx_fail_line("zero cannot be raised to a negative power", line);
    }
    let v = a.powf(b);
    if v.is_infinite() && a.is_finite() && b.is_finite() {
        __onyx_fail_line("float overflow in **", line);
    }
    v
}

fn __onyx_int_div(a: i64, b: i64, line: i64) -> f64 {
    // Correctly-rounded int/int like CPython: exact rational mantissa
    // via 256-bit long division, ties to even. No double rounding.
    if b == 0 {
        __onyx_fail_line("division by zero", line);
    }
    if a == 0 {
        return 0.0f64.copysign((a as f64) / (b as f64));
    }
    let sign = if (a < 0) != (b < 0) { -1.0 } else { 1.0 };
    let ma = (a as i128).unsigned_abs();
    let mb = (b as i128).unsigned_abs();
    let bitlen = |mut v: u128| -> i32 {
        let mut n = 0;
        while v > 0 { n += 1; v >>= 1; }
        n
    };
    let mut e = bitlen(ma) - bitlen(mb);
    // adjust so 2^e <= ma/mb < 2^(e+1)
    let cmp_shifted = if e >= 0 {
        ma.cmp(&(mb << e))
    } else {
        (ma << (-e)).cmp(&mb)
    };
    if cmp_shifted == std::cmp::Ordering::Less {
        e -= 1;
    }
    // mantissa q = round(ma/mb * 2^(52-e)), 53 bits
    let shift = 52 - e;
    // numerator/denominator as 256-bit (hi, lo)
    let (mut n_hi, mut n_lo, d_hi, d_lo): (u128, u128, u128, u128) =
        if shift >= 0 {
            if shift >= 128 {
                (ma << (shift - 128), 0, 0, mb)
            } else if shift == 0 {
                (0, ma, 0, mb)
            } else {
                (ma >> (128 - shift), ma << shift, 0, mb)
            }
        } else {
            (0, ma, mb >> (128 + shift), mb << (-shift))
        };
    // bitwise long division
    let mut q: u128 = 0;
    let mut r_hi: u128 = 0;
    let mut r_lo: u128 = 0;
    for i in (0..256).rev() {
        // r = (r << 1) | bit i of numerator
        let bit = if i >= 128 {
            (n_hi >> (i - 128)) & 1
        } else {
            (n_lo >> i) & 1
        };
        r_hi = (r_hi << 1) | (r_lo >> 127);
        r_lo = (r_lo << 1) | bit;
        if r_hi > d_hi || (r_hi == d_hi && r_lo >= d_lo) {
            // r -= d
            let borrow = if r_lo < d_lo { 1 } else { 0 };
            r_lo = r_lo.wrapping_sub(d_lo);
            r_hi = r_hi.wrapping_sub(d_hi + borrow);
            if i < 128 {
                q |= 1u128 << i;
            }
        }
    }
    let _ = (n_hi, n_lo);
    // round ties to even: compare 2*r with d
    let two_r_hi = (r_hi << 1) | (r_lo >> 127);
    let two_r_lo = r_lo << 1;
    let cmp = if two_r_hi != d_hi {
        two_r_hi.cmp(&d_hi)
    } else {
        two_r_lo.cmp(&d_lo)
    };
    let mut exp = e - 52;
    if cmp == std::cmp::Ordering::Greater
        || (cmp == std::cmp::Ordering::Equal && q % 2 == 1) {
        q += 1;
        if q >= (1u128 << 53) {
            q >>= 1;
            exp += 1;
        }
    }
    sign * (q as f64) * (2f64).powi(exp)
}
fn __onyx_fdiv(a: f64, b: f64, line: i64) -> f64 {
    if b == 0.0 {
        __onyx_fail_line("division by zero", line);
    }
    a / b
}

fn __onyx_fdivmod(a: f64, b: f64, line: i64) -> (f64, f64) {
    // CPython float divmod algorithm (fmod-based), so // and % match
    // Python exactly, including inf divisors and zero-remainder sign.
    if b == 0.0 {
        __onyx_fail_line("division by zero", line);
    }
    let mut modu = a % b;
    let mut div = (a - modu) / b;
    if modu != 0.0 {
        if (b < 0.0) != (modu < 0.0) {
            modu += b;
            div -= 1.0;
        }
    } else {
        modu = 0.0f64.copysign(b);
    }
    if div != 0.0 {
        let floored = div.floor();
        if div - floored > 0.5 {
            div = floored + 1.0;
        } else {
            div = floored;
        }
    } else {
        div = 0.0f64.copysign(a / b);
    }
    (div, modu)
}

fn __onyx_ffloordiv(a: f64, b: f64, line: i64) -> f64 {
    __onyx_fdivmod(a, b, line).0
}

fn __onyx_fmod(a: f64, b: f64, line: i64) -> f64 {
    __onyx_fdivmod(a, b, line).1
}

fn __onyx_cmp_int_float(i: i64, f: f64) -> i64 {
    // Exact comparison like CPython: converting i to f64 would lose
    // precision above 2^53 and silently flip ==/</>.
    if f.is_nan() {
        return 2;
    }
    if f == f64::INFINITY {
        return -1;
    }
    if f == f64::NEG_INFINITY {
        return 1;
    }
    if f >= 9223372036854775808.0 {
        return -1;
    }
    if f < -9223372036854775808.0 {
        return 1;
    }
    let fi = f.trunc() as i64;
    if i < fi {
        return -1;
    }
    if i > fi {
        return 1;
    }
    let frac = f - f.trunc();
    if frac > 0.0 {
        -1
    } else if frac < 0.0 {
        1
    } else {
        0
    }
}
fn __onyx_is_python_ws(c: char) -> bool {
    // The full CPython str.isspace() set, which is what
    // str.strip() and str.split() (no argument) use.  It differs
    // from Rust char::is_whitespace / split_whitespace by
    // including the file/group/record/unit separators
    // U+001C-U+001F; U+000B, U+000C and U+0085 are in both.
    matches!(c,
        '\\t' | '\\n' | '\\u{b}' | '\\u{c}' | '\\r' | ' '
        | '\\u{1c}' | '\\u{1d}' | '\\u{1e}' | '\\u{1f}'
        | '\\u{85}' | '\\u{a0}' | '\\u{1680}'
        | '\\u{2000}'..='\\u{200a}'
        | '\\u{2028}' | '\\u{2029}' | '\\u{202f}' | '\\u{205f}' | '\\u{3000}')
}
fn __onyx_strip(s: &str) -> String {
    s.trim_matches(__onyx_is_python_ws).to_string()
}
fn __onyx_trim_for_parse(s: &str) -> &str {
    // CPython int()/float() strip a narrower set than
    // str.strip(): the same whitespace WITHOUT U+001C-U+001F
    // (int with a leading U+001C is an error in CPython).
    // That set is exactly Rust's char::is_whitespace, spelled
    // out here so the two sets cannot drift into each other.
    s.trim_matches(|c: char| matches!(c,
        '\\t' | '\\n' | '\\u{b}' | '\\u{c}' | '\\r' | ' '
        | '\\u{85}' | '\\u{a0}' | '\\u{1680}'
        | '\\u{2000}'..='\\u{200a}'
        | '\\u{2028}' | '\\u{2029}' | '\\u{202f}' | '\\u{205f}' | '\\u{3000}'))
}
fn __onyx_fmin(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}
fn __onyx_fmax(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}
fn __onyx_normalize_digits(s: &str) -> String {
    s.chars().map(|c| {
        let cp = c as u32;
        for base in [0x660u32, 0x6f0, 0x7c0, 0x966, 0x9e6, 0xa66, 0xae6,
                     0xb66, 0xbe6, 0xc66, 0xce6, 0xd66, 0xe50, 0xed0,
                     0xf20, 0x1040, 0x1090, 0x17e0, 0x1810, 0x1946,
                     0x19d0, 0x1a80, 0x1a90, 0x1b50, 0x1bb0, 0x1c40,
                     0x1c50, 0xa620, 0xa8d0, 0xa900, 0xa9d0, 0xa9f0,
                     0xaa50, 0xabf0, 0xff10, 0x104a0, 0x10d30,
                     0xde6, 0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0,
                     0x11450, 0x114d0, 0x11650, 0x116c0, 0x11730,
                     0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0,
                     0x11f50, 0x16a60, 0x16ac0, 0x16b50, 0x1d7ce,
                     0x1d7d8, 0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140,
                     0x1e2f0, 0x1e4f0, 0x1e950, 0x1fbf0] {
            if (base..base + 10).contains(&cp) {
                return char::from_digit(cp - base, 10).unwrap();
            }
        }
        c
    }).collect()
}
fn __onyx_valid_underscores(s: &str) -> bool {
    // Python: underscores only between digits.
    let chars: Vec<char> = s.chars().collect();
    for (i, c) in chars.iter().enumerate() {
        if *c == '_' {
            let prev_ok = i > 0 && chars[i - 1].is_ascii_digit();
            let next_ok = i + 1 < chars.len() && chars[i + 1].is_ascii_digit();
            if !prev_ok || !next_ok {
                return false;
            }
        }
    }
    true
}
fn __onyx_parse_int(s: &str, line: i64) -> i64 {
    let cleaned = __onyx_normalize_digits(__onyx_trim_for_parse(s));
    if !__onyx_valid_underscores(&cleaned) {
        __onyx_fail_line("invalid integer literal in int(...) conversion", line);
    }
    let digits = cleaned.strip_prefix(['+', '-']).unwrap_or(&cleaned);
    let valid = !digits.is_empty()
        && digits.split('_').all(|part| !part.is_empty()
            && part.chars().all(|c| c.is_ascii_digit()));
    if !valid {
        __onyx_fail_line("invalid integer literal in int(...) conversion", line);
    }
    match cleaned.replace('_', "").parse::<i64>() {
        Ok(v) => v,
        Err(_) => __onyx_fail_line("invalid integer literal in int(...) conversion", line),
    }
}

fn __onyx_parse_float(s: &str, line: i64) -> f64 {
    let raw = __onyx_normalize_digits(__onyx_trim_for_parse(s));
    if !__onyx_valid_underscores(&raw) {
        __onyx_fail_line("invalid float literal in float(...) conversion", line);
    }
    let cleaned: String = raw.chars().filter(|c| *c != '_').collect();
    let lowered = cleaned.to_lowercase();
    let normalized = match lowered.as_str() {
        "inf" | "+inf" | "infinity" | "+infinity" => "inf",
        "-inf" | "-infinity" => "-inf",
        "nan" | "+nan" | "-nan" => "NaN",
        _ => cleaned.as_str(),
    };
    match normalized.parse::<f64>() {
        Ok(v) => v,
        Err(_) => __onyx_fail_line("invalid float literal in float(...) conversion", line),
    }
}

fn __onyx_float_to_int(v: f64, line: i64) -> i64 {
    if !v.is_finite() || v >= 9223372036854775808.0 || v < -9223372036854775808.0 {
        __onyx_fail_line("float value is outside the i64 range in int(...) conversion", line);
    }
    v as i64
}

fn __onyx_get_ref<'a, T>(xs: &'a Vec<T>, index: i64, line: i64) -> &'a T {
    let len = xs.len() as i64;
    let i = if index < 0 { index + len } else { index };
    if i < 0 || i >= len {
        __onyx_fail_line("list index out of range", line);
    }
    &xs[i as usize]
}

fn __onyx_get<T: Clone>(xs: &Vec<T>, index: i64, line: i64) -> T {
    let len = xs.len() as i64;
    let i = if index < 0 { index + len } else { index };
    if i < 0 || i >= len {
        __onyx_fail_line("list index out of range", line);
    }
    xs[i as usize].clone()
}

// ---- Milestone 3 runtime helpers (safe Rust only) ----
// Dicts are insertion-ordered Vec<(K, V)> pairs: iteration order is
// insertion order on every platform, re-inserting a key keeps its
// first position and replaces the value (like CPython dicts).
fn __onyx_dict_insert<K: PartialEq, V>(d: &mut Vec<(K, V)>, k: K, v: V) {
    for pair in d.iter_mut() {
        if pair.0 == k {
            pair.1 = v;
            return;
        }
    }
    d.push((k, v));
}
fn __onyx_dict_get<K: PartialEq, V: Clone>(
    d: &Vec<(K, V)>, k: &K) -> Result<V, String> {
    for pair in d.iter() {
        if &pair.0 == k {
            return Ok(pair.1.clone());
        }
    }
    Err("key not found in dict".to_string())
}
fn __onyx_dict_remove<K: PartialEq, V>(
    d: &mut Vec<(K, V)>, k: &K) -> Result<V, String> {
    let mut found: Option<usize> = None;
    for (i, pair) in d.iter().enumerate() {
        if &pair.0 == k {
            found = Some(i);
            break;
        }
    }
    match found {
        Some(i) => Ok(d.remove(i).1),
        None => Err("key not found in dict".to_string()),
    }
}
fn __onyx_dict_contains<K: PartialEq, V>(d: &Vec<(K, V)>, k: &K) -> bool {
    d.iter().any(|pair| &pair.0 == k)
}
fn __onyx_index_usize(len: usize, index: i64, line: i64) -> usize {
    let n = len as i64;
    let i = if index < 0 { index + n } else { index };
    if i < 0 || i >= n {
        __onyx_fail_line("list index out of range", line);
    }
    i as usize
}
fn __onyx_list_remove_at<T>(xs: &mut Vec<T>, index: i64,
                            line: i64) -> Result<T, String> {
    let n = xs.len() as i64;
    let i = if index < 0 { index + n } else { index };
    if i < 0 || i >= n {
        return Err(format!("list index out of range (line {})", line));
    }
    Ok(xs.remove(i as usize))
}
fn __onyx_list_pop<T>(xs: &mut Vec<T>) -> Result<T, String> {
    match xs.pop() {
        Some(v) => Ok(v),
        None => Err("pop from an empty list".to_string()),
    }
}
// Files are UTF-8 text on Windows and Linux alike.  Reading
// normalizes CRLF/CR line endings to \\n; writing writes exactly the
// bytes given (no newline translation), so a file written on one
// system reads back identically on the other.
fn __onyx_read_file(path: &str) -> Result<String, String> {
    match std::fs::read(path) {
        Ok(bytes) => match String::from_utf8(bytes) {
            Ok(text) => Ok(text.replace("\\r\\n", "\\n").replace('\\r', "\\n")),
            Err(_) => Err(format!(
                "file is not valid UTF-8 text: {}", path)),
        },
        Err(e) => Err(format!("cannot read file {}: {}", path, e)),
    }
}
fn __onyx_write_file(path: &str, content: &str,
                     append: bool) -> Result<i64, String> {
    use std::io::Write;
    let file = if append {
        std::fs::OpenOptions::new().create(true).append(true).open(path)
    } else {
        std::fs::File::create(path)
    };
    match file {
        Ok(mut f) => match f.write_all(content.as_bytes()) {
            Ok(()) => Ok(content.len() as i64),
            Err(e) => Err(format!("cannot write file {}: {}", path, e)),
        },
        Err(e) => Err(format!("cannot open file {}: {}", path, e)),
    }
}
fn __onyx_input(prompt: &str) -> Result<String, String> {
    use std::io::Write;
    if !prompt.is_empty() {
        print!("{}", prompt);
        let _ = std::io::stdout().flush();
    }
    let mut line = String::new();
    match std::io::stdin().read_line(&mut line) {
        Ok(0) => Err("end of input (EOF)".to_string()),
        Ok(_) => {
            while line.ends_with('\\n') || line.ends_with('\\r') {
                line.pop();
            }
            Ok(line)
        }
        Err(e) => Err(format!("cannot read input: {}", e)),
    }
}
fn __onyx_args() -> Result<Vec<String>, String> {
    // Decision 5: an argument that is not valid UTF-8 is an
    // error value the caller must handle, never a Rust panic
    // (std::env::args() panics on invalid Unicode).  The
    // program name (argv[0]) is skipped without conversion.
    let mut out: Vec<String> = Vec::new();
    for (i, arg) in std::env::args_os().skip(1).enumerate() {
        match arg.into_string() {
            Ok(text) => out.push(text),
            Err(_) => return Err(format!(
                "program argument {} is not valid UTF-8", i + 1)),
        }
    }
    Ok(out)
}
fn __onyx_exit(code: i64, line: i64) -> ! {
    // Declared exit-code range 0..=255: the range every
    // platform reports back unchanged.  Outside it the program
    // fails loudly with its ONYX line instead of wrapping
    // through `as i32` / the OS (4294967296 used to exit as 0).
    if !(0..=255).contains(&code) {
        __onyx_fail_line(&format!(
            "exit code {} is outside the declared range 0..=255",
            code), line);
    }
    std::process::exit(code as i32)
}
fn __onyx_parse_int_result(s: &str) -> Result<i64, String> {
    let cleaned = __onyx_normalize_digits(
        __onyx_trim_for_parse(s));
    if !__onyx_valid_underscores(&cleaned) {
        return Err(format!("cannot parse int from {:?}", s));
    }
    match cleaned.replace('_', "").parse::<i64>() {
        Ok(v) => Ok(v),
        Err(_) => Err(format!("cannot parse int from {:?}", s)),
    }
}
fn __onyx_parse_float_result(s: &str) -> Result<f64, String> {
    let cleaned = __onyx_normalize_digits(
        __onyx_trim_for_parse(s));
    if !__onyx_valid_underscores(&cleaned) {
        return Err(format!("cannot parse float from {:?}", s));
    }
    let t = cleaned.replace('_', "");
    let lowered = t.to_lowercase();
    let value = match lowered.as_str() {
        "inf" | "+inf" | "infinity" | "+infinity" => {
            Some(f64::INFINITY)
        }
        "-inf" | "-infinity" => Some(f64::NEG_INFINITY),
        "nan" | "+nan" | "-nan" => Some(f64::NAN),
        _ => t.parse::<f64>().ok(),
    };
    match value {
        Some(v) => Ok(v),
        None => Err(format!("cannot parse float from {:?}", s)),
    }
}
fn __onyx_split_capacity(s: &str) -> usize {
    // Bounded first allocation for split parts, instead of a
    // matches(sep).count() pre-scan: that scan walks the whole
    // text a second time with per-match iterator cost, which
    // measured slower than this estimate plus geometric growth
    // past it (strings workload split: ~75ms -> ~44ms per 20k
    // splits of the 200-part text, interleaved). The estimate
    // assumes an average part-plus-separator of at least 4
    // bytes and is capped at 256 entries, so the waste on a
    // text with few or no separators is bounded and small;
    // denser splits simply grow the Vec geometrically. Capacity
    // is not observable in ONYX, so parts are unchanged.
    (s.len() / 4 + 1).min(256)
}
fn __onyx_split(s: &str, sep: &str, line: i64) -> Vec<String> {
    if sep.is_empty() {
        __onyx_fail_line("split separator must not be empty", line);
    }
    let mut parts = Vec::with_capacity(__onyx_split_capacity(s));
    if sep.len() == 1 {
        // A one-byte separator in valid UTF-8 is an ASCII char;
        // the char pattern (memchr) measured faster than the
        // &str pattern for it, and splits on exactly the same
        // occurrences. A multi-byte separator (one Unicode
        // char or several) stays on the &str pattern, which
        // measured faster than the char pattern there.
        parts.extend(s.split(sep.as_bytes()[0] as char)
            .map(|part| part.to_string()));
    } else {
        parts.extend(s.split(sep).map(|part| part.to_string()));
    }
    parts
}
fn __onyx_split_ws(s: &str) -> Vec<String> {
    // CPython str.split() with no argument: split on runs of
    // the full Python whitespace set (see __onyx_is_python_ws,
    // including U+001C-U+001F where Rust split_whitespace
    // differs), dropping empty pieces at the edges.
    s.split(__onyx_is_python_ws)
        .filter(|part| !part.is_empty())
        .map(|part| part.to_string())
        .collect()
}
fn __onyx_split_ref<'a>(s: &'a str, sep: &str, line: i64)
    -> Vec<&'a str> {
    // Borrowed twin of __onyx_split (escape analysis proved the
    // parts never outlive or escape the source text): same empty
    // separator failure, same parts, no per-part allocation.
    if sep.is_empty() {
        __onyx_fail_line("split separator must not be empty", line);
    }
    // Same capacity estimate and one-byte char-pattern dispatch
    // as __onyx_split (see there); no matches() pre-scan.
    let mut parts = Vec::with_capacity(__onyx_split_capacity(s));
    if sep.len() == 1 {
        parts.extend(s.split(sep.as_bytes()[0] as char));
    } else {
        parts.extend(s.split(sep));
    }
    parts
}
fn __onyx_char_count(s: &str) -> i64 {
    // ONYX len(str) counts characters (CPython len). An ASCII
    // string has one character per byte, so the byte length is
    // exact there and the SIMD is_ascii scan measured ~3x
    // faster than chars().count() on ASCII text; non-ASCII
    // text takes the identical chars().count() path (the
    // is_ascii scan stops at the first non-ASCII byte, so the
    // only extra cost is on text whose first non-ASCII byte
    // is late, bounded by that one scan).
    if s.is_ascii() {
        s.len() as i64
    } else {
        s.chars().count() as i64
    }
}
fn __onyx_split_ws_ref<'a>(s: &'a str) -> Vec<&'a str> {
    // Borrowed twin of __onyx_split_ws: same CPython whitespace
    // set, same dropped empty pieces, no per-part allocation.
    s.split(__onyx_is_python_ws)
        .filter(|part| !part.is_empty())
        .collect()
}
""".replace("__OVERFLOW_CHECKS__", "true" if overflow_checks else "false")



# --------------------------------------------------------------------------
# UI pillar v0.1: one language for interface + logic.
#
#   ui App:
#       window title="..."
#       state count = 0
#       column padding=24 gap=16:
#           text "..." size=28
#           text f"count: {count}" size=40
#           button "..." on_click=increment
#           button "..." on_click=reset style=secondary
#       action increment:
#           count = next_count(count)
#
# The programmer writes only ONYX. v0.1 generates ONE self-contained
# HTML file (HTML/CSS/JS generated mechanically) as an explicitly
# transitional stage. The end goal is a native UI engine with our own
# layout/rendering and no browser or web stack at all; see SPEC.md.
# --------------------------------------------------------------------------
# A ui name is an ONYX name: Arabic (and any XID) names are accepted
# and NFKC-normalized exactly like names in normal code, so a state
# declared here and referenced in an action always agree. Candidates
# are captured with the lexer's own scan (ir.scan_name), combining
# marks included -- a regex word class stops at a combining mark and used
# to reject a name like the Arabic word for "count" written with a
# fatha, which normal code accepts. ir.normalize_name then
# validates the candidate as XID.
def _scan_ui_name(text, start):
    """(raw_name, end_index) for the candidate name at text[start]."""
    end = ir.scan_name(text, start)
    return text[start:end], end


def _match_ui_header(line):
    """(raw_name, name_start_index) if line is a ui header, else None.

    ui <name>: with an optional trailing comment, the name captured
    by the lexer scan so combining-mark names work here too."""
    m = re.match(r"^ui\s+", line)
    if not m:
        return None
    name, end = _scan_ui_name(line, m.end())
    if not name or not re.match(r"\s*:\s*(?:#.*)?$", line[end:]):
        return None
    return name, m.end()
UI_PROPS = {
    "window": {"title"},
    "column": {"padding", "gap", "align"},
    "row": {"padding", "gap", "align"},
    "text": {"size", "weight", "color"},
    "button": {"on_click", "style", "size"},
}


def _ui_name(raw, line, col):
    """Validate/normalize a ui name like a name in normal code."""
    try:
        return ir.normalize_name(raw, line, col)
    except ir.FrontendSyntaxError as e:
        raise _ui_error(e.message, e.line, e.col, e.fix_en, e.fix_ar)


class _UiEntry:
    """One raw physical line of the ui block.

    raw is preserved exactly (never stripped): a line inside a
    triple-quoted string in an action is string content, blank lines
    inside it are content too, and error lines/columns must map back
    to the original file. in_string / bracket_depth mark continuation
    lines, which belong to the statement above them at any indent."""
    __slots__ = ("indent", "text", "line", "raw", "in_string",
                 "bracket_depth")

    def __init__(self, indent, text, line, raw, in_string, bracket_depth):
        self.indent = indent
        self.text = text
        self.line = line
        self.raw = raw
        self.in_string = in_string
        self.bracket_depth = bracket_depth

    @property
    def col(self):
        return self.indent + 1

    @property
    def blank(self):
        return not self.text

    @property
    def comment(self):
        return not self.in_string and self.text.startswith("#")

    @property
    def continuation(self):
        return self.in_string or self.bracket_depth > 0

    @property
    def meaningful(self):
        return bool(self.text) and not self.comment


def extract_ui(source, collect_errors=False):
    """Remove a top-level `ui Name:` block; return (source, ui_spec|None).

    The BOM is stripped here, once, exactly as the lexer/parser
    strip it: a ui block after a BOM is still a ui block, and every
    line/column below counts from the same stripped text. A raw NUL
    anywhere in the file is rejected here too, so ui text cannot
    smuggle one past the lexer's check.  In check mode
    (collect_errors) each top-level ui item is a collection
    unit and its errors land in spec["errors"] instead of
    hiding the items behind it; build raises the first."""
    try:
        # A doubled BOM raises here, before the parser could strip
        # the second one: one BOM in total, like CPython.
        source = ir.strip_bom(source)
        ir.check_no_nul(source)
    except ir.FrontendSyntaxError as e:
        raise OnyxError(e.message, e.line, col=e.col,
                        fix_en=e.fix_en, fix_ar=e.fix_ar)
    lines = source.split("\n")
    contexts = _line_contexts(source)

    def structural(index):
        inside, depth = contexts.get(index + 1, (False, 0))
        return not inside and depth == 0

    starts = [i for i, ln in enumerate(lines)
              if _match_ui_header(ln) and structural(i)]
    for i, ln in enumerate(lines):
        if structural(i) and re.match(r"^ui\b", ln) \
                and not _match_ui_header(ln):
            raise _ui_error(
                'ui syntax is:  ui App:   (a name, then a colon)', i + 1, 1,
                "write ui App: with a plain name and a colon",
                "اكتب ui App: باسم بسيط ونقطتين")
    if not starts:
        return source, None
    if len(starts) > 1:
        raise _ui_error("only one ui block per file in v0.1",
                        starts[1] + 1, 1,
                        "remove the second ui block",
                        "شيل بلوك الواجهة التاني")
    start = starts[0]
    raw_name, name_start = _match_ui_header(lines[start])
    name = _ui_name(raw_name, start + 1, name_start + 1)
    end = start + 1
    while end < len(lines):
        ln = lines[end]
        if not ln.strip() or ln[:1] in (" ", "\t") \
                or ln.lstrip().startswith("#") or not structural(end):
            # Blank, indented, comment-only and continuation lines
            # (inside a triple-quoted string / unclosed brackets in an
            # action) never end the block, whatever their indent.
            end += 1
            continue
        break
    block = lines[start + 1:end]
    spec = _parse_ui_block(name, block, start + 2, contexts,
                           collect_errors=collect_errors)
    blanked = lines[:start] + [""] * (end - start) + lines[end:]
    return "\n".join(blanked), spec


def _ui_entries(block, first_line, contexts=None):
    """Every physical line of the block as a _UiEntry, raw preserved.

    Blank and comment lines are kept: dropping them used to shift
    every later error line and delete blank lines inside triple-quoted
    strings in actions."""
    entries = []
    for offset, raw in enumerate(block):
        line = first_line + offset
        in_string, bracket_depth = (contexts or {}).get(line, (False, 0))
        leading = raw[:len(raw) - len(raw.lstrip())]
        if "\t" in leading and raw.strip() and not in_string:
            raise _ui_error(
                "use spaces, not tabs, for ui indentation", line,
                leading.index("\t") + 1,
                "indent with spaces (four per level)",
                "اعمل المسافة البادئة بمسافات")
        indent = len(raw) - len(raw.lstrip(" "))
        entries.append(_UiEntry(indent, raw.strip(), line, raw,
                                in_string, bracket_depth))
    return entries


def _safe_literal(raw, line, col=1):
    try:
        return ir.literal_value(raw, line_offset=line - 1,
                                col_offset=col - 1)
    except (RecursionError, MemoryError):
        raise _ui_error("expression is nested too deeply", line, col)
    except ir.FrontendSyntaxError as e:
        raise _ui_error(f"invalid literal: {e.message}", e.line, e.col,
                        e.fix_en, e.fix_ar)


def _safe_int(value, line, col=1):
    try:
        return int(value)
    except (ValueError, MemoryError):
        raise _ui_error("invalid integer value", line, col,
                        "write the integer with ASCII digits 0-9",
                        "اكتب الرقم الصحيح بأرقام إنجليزية 0-9")


def _parse_props(text, kind, line, base_col=1):
    """Parse `key=value ...`; return (props, positions).

    positions[key] = (key_col, value_col, raw_value) in the original
    file, so prop errors point at the offending key/value. base_col is
    the column of text[0]."""
    props = {}
    positions = {}
    pos = 0
    while True:
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        if pos >= len(text):
            return props, positions
        # The key is an ONYX identifier, captured and normalized
        # exactly like a ui/state/action name (the lexer's own scan,
        # combining marks included, then XID validation + NFKC via
        # _ui_name). An ASCII-only key regex used to reject an
        # Arabic/Greek/fullwidth property name as unparseable ui
        # syntax (ONX-E6001) before the unknown-property check below
        # could name it (ONX-E6002); a fullwidth spelling of a real
        # property (ｓｉｚｅ) now normalizes to that property, and
        # duplicates are judged on the normalized key.
        raw_key, key_end = _scan_ui_name(text, pos)
        m = re.match(
            r'=("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^\s]+)',
            text[key_end:]) if raw_key else None
        if not m:
            raise _ui_error(
                f"cannot parse {kind} properties near: {text[pos:]!r}",
                line, base_col + pos,
                "write properties as key=value, e.g. padding=24",
                "اكتب الخصائص بصيغة key=value زي padding=24")
        raw_value = m.group(1)
        key_col = base_col + pos
        value_col = base_col + key_end + m.start(1)
        key = _ui_name(raw_key, line, key_col)
        if key not in UI_PROPS[kind]:
            raise _ui_error(
                f'unknown {kind} property "{key}"; allowed: '
                f'{sorted(UI_PROPS[kind])}', line, key_col,
                f"use one of {sorted(UI_PROPS[kind])}",
                "استعمل خاصية من المدعومين")
        if key in props:
            raise _ui_error(f'duplicate {kind} property "{key}"',
                            line, key_col)
        if raw_value[:1] in ("\"", "'"):
            value = _safe_literal(raw_value, line, value_col)
        elif re.fullmatch(r"-?[0-9]+", raw_value):
            value = _safe_int(raw_value, line, value_col)
        elif re.fullmatch(r"-?[0-9]+\.[0-9]+", raw_value):
            value = float(raw_value)
        else:
            value = raw_value
        props[key] = value
        positions[key] = (key_col, value_col, raw_value)
        pos = key_end + m.end()


def _check_ui_props(kind, props, line, positions=None):
    def value_col(key):
        return positions[key][1] if positions and key in positions else 1

    for key in ("padding", "gap"):
        if key in props and not (isinstance(props[key], int)
                                 and not isinstance(props[key], bool)
                                 and 0 <= props[key] <= 200):
            raise _ui_error(f"{key} must be an int between 0 and 200",
                            line, value_col(key),
                            f"write {key}=16 (an int from 0 to 200)",
                            f"اكتب {key}=16 (رقم من 0 لـ200)")
    if "size" in props and not (isinstance(props["size"], int)
                                and not isinstance(props["size"], bool)
                                and 8 <= props["size"] <= 96):
        raise _ui_error("size must be an int between 8 and 96",
                        line, value_col("size"),
                        "write size=20 (an int from 8 to 96)",
                        "اكتب size=20 (رقم من 8 لـ96)")
    if "align" in props and props["align"] not in ("start", "center",
                                                   "end"):
        raise _ui_error("align must be start, center or end",
                        line, value_col("align"),
                        "write align=center", "اكتب align=center")
    if "weight" in props and props["weight"] not in ("normal", "bold"):
        raise _ui_error("weight must be normal or bold",
                        line, value_col("weight"),
                        "write weight=bold", "اكتب weight=bold")
    if "style" in props and props["style"] not in ("primary",
                                                   "secondary"):
        raise _ui_error("button style must be primary or secondary",
                        line, value_col("style"),
                        "write style=secondary for a non-main button",
                        "اكتب style=secondary للزرار غير الأساسي")
    if "color" in props and not re.fullmatch(r"#[0-9a-fA-F]{6}",
                                             str(props["color"])):
        raise _ui_error("color must be a hex value like #7b1e2b",
                        line, value_col("color"),
                        "write color=#7b1e2b", "اكتب color=#7b1e2b")


def _surrogate_escape_pos(raw):
    """(line, col) of the first surrogate escape/char in raw, or None.

    Lines/cols are relative to raw's first line; an escaped backslash
    (\\\\ud800 in the source is literal text, not a surrogate) is
    skipped as a pair."""
    i, line, col = 0, 1, 1
    while i < len(raw):
        ch = raw[i]
        if ch == "\n":
            line, col, i = line + 1, 1, i + 1
            continue
        if 0xD800 <= ord(ch) <= 0xDFFF:
            return line, col
        if ch == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            if nxt == "u" and re.match(
                    r"[dD][89aAbB][0-9a-fA-F]{2}", raw[i + 2:i + 6]):
                return line, col
            if nxt == "U" and re.match(
                    r"0000[dD][89aAbB][0-9a-fA-F]{2}", raw[i + 2:i + 10]):
                return line, col
            # Skip the escape pair so \\u... is not mistaken for \u...
            if nxt == "\n":
                line, col = line + 1, 1
            else:
                col += 2
            i += 2
            continue
        col += 1
        i += 1
    return None


def _structural_error(entry):
    return _ui_error(
        "a multiline string or unclosed bracket is only supported "
        "as a state initial value or inside an action in v0.1",
        entry.line, entry.col,
        "close the string/bracket on the same line, or put the "
        "multiline text in a state value or an action",
        "اقفل النص أو القوس في نفس السطر، أو حط النص متعدد "
        "الأسطر في قيمة state أو جوه action")


def _ui_recovery_placeholder(spec, entry):
    """Placeholder for a failed state/action item (check only).

    The name was written, so element/action uses of it are
    not independent undefined/unknown errors; registering a
    neutral placeholder lets those independent checks run
    without cascade.  A duplicate keeps the first real
    definition; a reserved/invalid name registers nothing.
    """
    text = entry.text
    keyword = text.split(None, 1)[0].rstrip(":") if text else ""
    if keyword not in ("state", "action"):
        return
    head = re.match(rf"^{keyword}\s+", text)
    if not head:
        return
    raw_name, _end = _scan_ui_name(text, head.end())
    if not raw_name:
        return
    try:
        var = _ui_name(raw_name, entry.line,
                       entry.col + head.end())
    except OnyxError:
        return
    if _is_reserved_ui(var):
        return
    if keyword == "state":
        if var not in spec["states"]:
            spec["states"][var] = 0
            spec.setdefault("state_lines", {})[var] = entry.line
            spec.setdefault("state_cols", {})[var] = entry.col
    elif var not in spec["actions"]:
        spec["actions"][var] = {"stmts": [], "line_offset": 0,
                                "line": entry.line,
                                "col": entry.col}


def _parse_ui_block(name, block, first_line, contexts=None,
                    collect_errors=False):
    entries = _ui_entries(block, first_line, contexts)
    meaningful = [e for e in entries if e.meaningful]
    if not meaningful:
        raise _ui_error("the ui block is empty", first_line - 1, 1,
                        "add window/state/column/text/button/action "
                        "lines under ui",
                        "ضيف أسطر واجهة تحت ui")
    base_indent = meaningful[0].indent
    spec = {"name": name, "title": name, "states": {}, "actions": {},
            "elements": [], "line": first_line - 1, "col": 1,
            "errors": [], "extra_actions": [], "extra_states": [],
            "extra_titles": []}
    seen_window = False
    i = 0
    while i < len(entries):
        entry = entries[i]
        if not entry.meaningful:
            i += 1
            continue
        start_i = i
        try:
            if entry.continuation:
                raise _structural_error(entry)
            indent, text, line = entry.indent, entry.text, entry.line
            if indent != base_indent:
                raise _ui_error("unexpected indentation in ui block",
                                line, entry.col)
            keyword = text.split(None, 1)[0].rstrip(":")
            if keyword == "window":
                duplicate_window = seen_window
                if duplicate_window:
                    duplicate_error = _ui_error(
                        "duplicate window line: only one window per ui "
                        "block", line, entry.col,
                        "remove one window line and keep a single "
                        'window title="..."',
                        "شيل سطر window واحد وسيب عنوان واحد")
                    if not collect_errors:
                        raise duplicate_error
                    # The duplicate line is still its own
                    # collection unit: record the duplicate,
                    # then validate its props/title below
                    # without replacing the first window.
                    spec["errors"].append(duplicate_error)
                seen_window = True
                props, positions = _parse_props(
                    text[len("window"):], "window", line,
                    base_col=entry.col + len("window"))
                if "title" not in props:
                    raise _ui_error('window needs title="..."', line,
                                    entry.col,
                                    'write window title="My App"',
                                    'اكتب window title="تطبيقي"')
                _key_col, value_col, raw_title = positions["title"]
                if raw_title[:1] not in ("\"", "'") \
                        or not isinstance(props["title"], str):
                    raise _ui_error(
                        'window title must be a quoted string: '
                        'window title="..."', line, value_col,
                        'put the title in quotes, e.g. window title="My App"',
                        "حط العنوان بين علامات تنصيص")
                if duplicate_window:
                    spec["extra_titles"].append(
                        (props["title"], line, value_col))
                else:
                    spec["title"] = props["title"]
                    spec["title_line"] = line
                    spec["title_col"] = value_col
                i += 1
            elif keyword == "state":
                head = re.match(r"^state\s+", text)
                raw_var, var_end = _scan_ui_name(
                    text, head.end()) if head else ("", 0)
                m = re.match(r"\s*=\s*(.+)$", text[var_end:]) if raw_var \
                    else None
                if not m:
                    raise _ui_error("state syntax is:  state count = 0",
                                    line, entry.col,
                                    "write state count = 0",
                                    "اكتب state count = 0")
                # The raw line, not entry.text: trailing spaces on the
                # first line of a triple-quoted value are string content.
                raw_line = entry.raw[entry.indent:]
                if raw_line.endswith("\r"):
                    raw_line = raw_line[:-1]
                raw_value = raw_line[var_end + m.start(1):]
                var_col = entry.col + head.end()
                var = _ui_name(raw_var, line, var_col)
                value_col = entry.col + var_end + m.start(1)
                if _is_reserved_ui(var):
                    raise _ui_error(f'"{var}" is a reserved name', line,
                                    var_col)
                duplicate_state = var in spec["states"]
                if duplicate_state:
                    duplicate_error = _ui_error(
                        f'duplicate state "{var}"', line, var_col)
                    if not collect_errors:
                        raise duplicate_error
                    # Still parse/validate the duplicate's
                    # value below; the first state wins.
                    spec["errors"].append(duplicate_error)
                # A triple-quoted state value may span lines (the grammar
                # says state = literal, and triple-quoted strings are
                # string literals): consume exactly the continuation
                # lines that start inside the string / unclosed brackets,
                # raw and byte-for-byte (blank lines and leading spaces
                # are content), and resume at the first line after the
                # closing line, so following ui items keep their real
                # line/column and are never swallowed. An unclosed string
                # consumes to the end of the block and the literal parser
                # then reports it at the value's own line/column.
                parts = [raw_value]
                j = i + 1
                while j < len(entries) and entries[j].continuation:
                    raw_cont = entries[j].raw
                    if raw_cont.endswith("\r"):
                        raw_cont = raw_cont[:-1]
                    parts.append(raw_cont)
                    j += 1
                try:
                    value = _safe_literal("\n".join(parts), line, value_col)
                except OnyxError as e:
                    raise _ui_error(
                        "a state initial value must be a literal (int, "
                        "float, bool or string) in v0.1",
                        e.line or line, e.col or value_col,
                        e.fix_en, e.fix_ar)
                if not isinstance(value, (int, float, bool, str)):
                    raise _ui_error(
                        "a state initial value must be int, float, bool or "
                        "string in v0.1", line, value_col)
                surrogate_pos = None
                if isinstance(value, str) and any(
                        0xD800 <= ord(c) <= 0xDFFF for c in value):
                    # Point the later surrogate rejection at the escape
                    # itself, which may sit on a continuation line of a
                    # triple-quoted value, not at the state line.
                    joined = "\n".join(parts)
                    pos = _surrogate_escape_pos(joined)
                    if pos is not None:
                        rel_line, rel_col = pos
                        surrogate_pos = (
                            line + rel_line - 1,
                            rel_col + (value_col - 1 if rel_line == 1 else 0))
                if duplicate_state:
                    spec["extra_states"].append(
                        (var, value, line, value_col, surrogate_pos))
                else:
                    spec["states"][var] = value
                    spec.setdefault("state_lines", {})[var] = line
                    spec.setdefault("state_cols", {})[var] = value_col
                    if surrogate_pos is not None:
                        spec.setdefault(
                            "state_surrogate_pos", {})[var] = surrogate_pos
                i = j
            elif keyword == "action":
                head = re.match(r"^action\s+", text)
                raw_action, action_end = _scan_ui_name(
                    text, head.end()) if head else ("", 0)
                if not raw_action or not re.match(
                        r"\s*:\s*$", text[action_end:]):
                    raise _ui_error("action syntax is:  action increment:",
                                    line, entry.col,
                                    "write action increment: with a plain "
                                    "name and a colon",
                                    "اكتب action increment: باسم ونقطتين")
                name_col = entry.col + head.end()
                action_name = _ui_name(raw_action, line, name_col)
                if _is_reserved_ui(action_name):
                    raise _ui_error(f'"{action_name}" is a reserved name',
                                    line, name_col)
                duplicate_action = action_name in spec["actions"]
                if duplicate_action:
                    duplicate_error = _ui_error(
                        f'duplicate action "{action_name}"',
                        line, name_col)
                    if not collect_errors:
                        raise duplicate_error
                    # The duplicate body is still collected
                    # and checked as its own ui unit; the
                    # first action keeps the name.
                    spec["errors"].append(duplicate_error)
                body, i = _collect_ui_body(entries, i, base_indent)
                if not any(e.meaningful for e in body):
                    raise _ui_error(f'action "{action_name}" has no body',
                                    line, entry.col,
                                    "indent at least one statement under "
                                    "the action",
                                    "حط جملة واحدة على الأقل تحت الأكشن")
                parsed_action = _parse_action_body(
                    body, line, entry.col)
                if duplicate_action:
                    spec["extra_actions"].append(
                        (action_name, parsed_action))
                else:
                    spec["actions"][action_name] = parsed_action
            elif keyword in ("column", "row", "text", "button"):
                element, i = _parse_ui_element(entries, i, base_indent)
                spec["elements"].append(element)
            else:
                raise _ui_error(
                    f'unknown ui element "{keyword}"; v0.1 supports '
                    "window, state, column, row, text, button, action",
                    line, entry.col)
        except OnyxError as e:
            if not collect_errors:
                raise
            # One top-level ui item is one collection unit
            # in check mode: a broken window/state line
            # must not hide independent element/action
            # errors behind it.  Recovery skips to the next
            # top-level item (bodies/continuations belong
            # to the failed item) and registers a placeholder
            # state/action name where one was written, so
            # uses of it do not cascade as undefined/unknown.
            # Build keeps first-error exactly as before.
            spec["errors"].append(e)
            _ui_recovery_placeholder(spec, entry)
            i = start_i + 1
            while i < len(entries) and not (
                    entries[i].meaningful
                    and not entries[i].continuation
                    and entries[i].indent == base_indent):
                i += 1
    if not spec["elements"]:
        error = _ui_error("the ui block has no elements to show",
                          spec["line"], 1,
                          "add a column with text/button elements",
                          "ضيف column فيه عناصر text/button")
        if not collect_errors:
            raise error
        # With broken elements already reported, "no
        # elements" is their cascade, not a second cause.
        if not spec["errors"]:
            spec["errors"].append(error)
    primaries = []
    _walk_ui_elements(
        spec["elements"],
        lambda el: primaries.append(el) if el["kind"] == "button"
        and el["props"].get("style", "primary") == "primary" else None)
    if len(primaries) > 1:
        error = _ui_error(
            "only one primary button per screen in v0.1 (one clear "
            "main action); mark the others style=secondary",
            primaries[1]["line"], primaries[1].get("col", 1),
            "add style=secondary to the other buttons",
            "ضيف style=secondary لباقي الزراير")
        if not collect_errors:
            raise error
        spec["errors"].append(error)

    def validate_button(el):
        try:
            _validate_button(spec, el)
        except OnyxError as e:
            if not collect_errors:
                raise
            spec["errors"].append(e)

    _walk_ui_elements(spec["elements"], validate_button)
    return spec


def _validate_button(spec, el):
    if el["kind"] != "button":
        return
    action = el["props"].get("on_click")
    positions = el.get("prop_positions", {})
    if not action:
        raise _ui_error(
            "every button needs on_click=<action> in v0.1 "
            "(no dead buttons)", el["line"], el.get("col", 1))
    col = positions["on_click"][1] if "on_click" in positions \
        else el.get("col", 1)
    if isinstance(action, str):
        # Same validation/normalization as the action declaration,
        # so on_click=زود (or a fullwidth spelling) finds its action.
        action = _ui_name(action, el["line"], col)
        el["props"]["on_click"] = action
    if action not in spec["actions"]:
        raise _ui_error(f'button refers to unknown action "{action}"',
                        el["line"], col)


def _walk_ui_elements(elements, fn):
    for el in elements:
        fn(el)
        _walk_ui_elements(el.get("children", []), fn)


def _collect_ui_body(entries, i, parent_indent):
    """Entries belonging to the header at entries[i].

    Blank/comment lines and continuation lines (inside a triple-quoted
    string or unclosed brackets) belong to the body at any indent;
    the first other line at or below the parent indent ends it."""
    body = []
    j = i + 1
    while j < len(entries):
        entry = entries[j]
        if entry.meaningful and not entry.continuation \
                and entry.indent <= parent_indent:
            break
        body.append(entry)
        j += 1
    return body, j


def _parse_action_body(body, action_line, action_col=1):
    """Parse an action body from its raw lines, preserving them exactly.

    The reconstructed source contains every physical line from the
    first body line to the last meaningful one (blank lines and
    comment lines included), so reconstructed line k maps to original
    line first_line + k - 1 -- the line map. Lines inside a
    triple-quoted string are kept byte-for-byte (their leading spaces
    are string content); other lines are dedented by the body's base
    indent, recorded per line so error columns map back too. Parsed
    nodes are then shifted to original line/column."""
    meaningful = [e for e in body if e.meaningful]
    last_line = meaningful[-1].line
    kept = [e for e in body if e.line <= last_line]
    base_indent = min(e.indent for e in meaningful
                      if not e.continuation)
    lines = []
    dedents = []
    for entry in kept:
        if entry.in_string or entry.blank or entry.comment:
            lines.append(entry.raw)
            dedents.append(0)
        else:
            dedent = min(base_indent, entry.indent)
            lines.append(entry.raw[dedent:])
            dedents.append(dedent)
    first_line = kept[0].line
    src = "\n".join(lines)
    try:
        stmts = ir.parse_statements(src)
    except (RecursionError, MemoryError):
        raise _ui_error("expression is nested too deeply",
                        meaningful[0].line, meaningful[0].col)
    except ir.FrontendSyntaxError as e:
        if 1 <= e.line <= len(kept):
            original_line = kept[e.line - 1].line
            original_col = e.col + dedents[e.line - 1]
        else:
            original_line, original_col = action_line, action_col
        raise _ui_error(f"syntax error in action: {e.message}",
                        original_line, original_col,
                        e.fix_en, e.fix_ar)
    for stmt in stmts:
        for node in ir.walk(stmt):
            if 1 <= node.lineno <= len(dedents):
                node.col_offset += dedents[node.lineno - 1]
            node.lineno += first_line - 1
    return {"stmts": stmts, "line_offset": 0, "line": action_line,
            "col": action_col}


def _parse_ui_element(entries, i, indent, depth=0):
    entry = entries[i]
    if depth > 100:
        raise _ui_error("ui elements nested too deeply",
                        entry.line, entry.col)
    text, line = entry.text, entry.line
    keyword = text.split(None, 1)[0].rstrip(":")
    if keyword in ("column", "row"):
        if not text.rstrip().endswith(":"):
            raise _ui_error(
                f"{keyword} needs a colon and indented children",
                line, entry.indent + len(text) + 1,
                f"write {keyword}: and indent its children under it",
                f"اكتب {keyword}: واعمل مسافة بادئة لعناصره")
        props, positions = _parse_props(
            text[len(keyword):].rstrip()[:-1], keyword, line,
            base_col=entry.col + len(keyword))
        _check_ui_props(keyword, props, line, positions)
        body, j = _collect_ui_body(entries, i, indent)
        children_entries = [e for e in body if e.meaningful]
        if not children_entries:
            raise _ui_error(f"{keyword} has no children", line,
                            entry.col,
                            f"indent text/button elements under "
                            f"{keyword}:",
                            f"حط عناصر text/button تحت {keyword}:")
        children = []
        child_indent = children_entries[0].indent
        k = 0
        while k < len(body):
            child_entry = body[k]
            if not child_entry.meaningful:
                k += 1
                continue
            if child_entry.continuation:
                raise _structural_error(child_entry)
            if child_entry.indent != child_indent:
                raise _ui_error("unexpected indentation in ui block",
                                child_entry.line, child_entry.col)
            child_kw = child_entry.text.split(None, 1)[0].rstrip(":")
            if child_kw not in ("column", "row", "text", "button"):
                raise _ui_error(
                    f'unknown ui element "{child_kw}" inside '
                    f"{keyword}; only column/row/text/button nest, "
                    "and window/state/action belong directly under ui",
                    child_entry.line, child_entry.col)
            child, k = _parse_ui_element(body, k, child_indent,
                                         depth + 1)
            children.append(child)
        return ({"kind": keyword, "props": props, "children": children,
                 "line": line, "col": entry.col,
                 "prop_positions": positions}, j)
    if keyword in ("text", "button"):
        rest_full = text[len(keyword):]
        leading = len(rest_full) - len(rest_full.lstrip())
        rest = rest_full.strip()
        rest_col = entry.col + len(keyword) + leading
        if rest.startswith(('"""', "'''", 'f"""', "f'''")):
            raise _ui_error(
                f"{keyword} content must be a single-line string in "
                "v0.1 (no triple-quoted string here)", line, rest_col,
                f'write {keyword} "..." on one line',
                f'اكتب {keyword} "..." في سطر واحد')
        m = re.match(r'^(f?"(?:\\.|[^"\\])*"|f?\'(?:\\.|[^\'\\])*\')'
                     r'\s*(.*)$', rest, re.DOTALL)
        if m:
            expr_src, props_src = m.group(1), m.group(2)
            props_col = rest_col + m.start(2)
        elif keyword == "text":
            # A state name captured by the lexer scan (combining
            # marks included), or a plain number.
            raw_name, name_end = _scan_ui_name(rest, 0)
            m = None if raw_name else re.match(
                r"^-?[0-9]+(?:\.[0-9]+)?", rest)
            if raw_name:
                expr_end = name_end
            elif m:
                expr_end = m.end()
            else:
                raise _ui_error(
                    "text needs a string, a state name or an f-string, "
                    'e.g. text "hello" size=20', line, rest_col,
                    'write text "hello" or text f"count: {count}"',
                    'اكتب text "hello" أو text f"count: {count}"')
            expr_src = rest[:expr_end]
            props_start = expr_end
            while props_start < len(rest) and rest[props_start] in " \t":
                props_start += 1
            props_src = rest[props_start:]
            props_col = rest_col + props_start
        else:
            raise _ui_error(
                'button needs a label string, e.g. '
                'button "Save" on_click=save', line, rest_col,
                'write button "Save" on_click=save',
                'اكتب button "Save" on_click=save')
        props, positions = _parse_props(props_src, keyword, line,
                                        base_col=props_col)
        _check_ui_props(keyword, props, line, positions)
        try:
            expr = ir.parse_expression(expr_src)
        except (RecursionError, MemoryError):
            raise _ui_error("expression is nested too deeply",
                            line, rest_col)
        except ir.FrontendSyntaxError as e:
            raise _ui_error(
                f"cannot parse {keyword} content: {expr_src[:80]!r} "
                f"({e.message})", line + e.line - 1,
                rest_col + e.col - 1, e.fix_en, e.fix_ar)
        # Shift the expression to its original line/column so later
        # ui errors (type, depth, undefined name) point into the file,
        # never at line 1 of the snippet.
        for node in ir.walk(expr):
            node.lineno += line - 1
            node.col_offset += rest_col - 1
        if keyword == "button" and not (isinstance(expr, ir.Constant)
                                        and isinstance(expr.value, str)):
            raise _ui_error(
                "a button label must be a plain string in v0.1",
                line, rest_col,
                'write button "Save" on_click=save',
                'اكتب button "Save" on_click=save')
        return ({"kind": keyword, "props": props, "expr": expr,
                 "line": line, "col": entry.col,
                 "expr_col": rest_col,
                 "prop_positions": positions}, i + 1)
    raise _ui_error(f'unknown ui element "{keyword}"', line, entry.col)


# -- JavaScript generation for actions and the functions they call ----------
JS_HELPERS = r"""
function __onyxFail(msg) { throw new Error(msg); }
let __onyxDepth = 0;
function __onyxEnter(name, line) {
  __onyxDepth += 1;
  if (__onyxDepth > 1000) { __onyxDepth -= 1; __onyxFail("recursion too deep in function \"" + name + "\" (line " + line + ")"); }
}
function __onyxFmtBool(v) { return v ? "True" : "False"; }
function __onyxFmtFloat(v) {
  if (Number.isNaN(v)) return "nan";
  if (v === Infinity) return "inf";
  if (v === -Infinity) return "-inf";
  if (Object.is(v, -0)) return "-0.0";
  if (v === 0) return "0.0";
  const sign = v < 0 ? "-" : "";
  const exp = Math.abs(v).toExponential();
  const parts = exp.split("e");
  const digits = parts[0].replace(".", "").replace(/0+$/, "") || "0";
  const e = parseInt(parts[1], 10);
  if (e < -4 || e >= 16) {
    const mant = digits.length > 1 ? digits[0] + "." + digits.slice(1) : digits;
    return sign + mant + "e" + (e < 0 ? "-" : "+") + String(Math.abs(e)).padStart(2, "0");
  }
  let out;
  if (e >= digits.length - 1) out = digits + "0".repeat(e - digits.length + 1) + ".0";
  else if (e >= 0) out = digits.slice(0, e + 1) + "." + digits.slice(e + 1);
  else out = "0." + "0".repeat(-e - 1) + digits;
  return sign + out;
}
function __onyxCheckInt(v, line) {
  if (!Number.isSafeInteger(v)) __onyxFail("integer overflow beyond exact JS range (line " + line + ")");
  return v === 0 ? 0 : v;
}
function __onyxDiv(a, b, line) { if (b === 0) __onyxFail("division by zero (line " + line + ")"); return a / b; }
function __onyxFDivMod(a, b, line) {
  if (b === 0) __onyxFail("division by zero (line " + line + ")");
  let modu = a % b;
  let div = (a - modu) / b;
  if (modu !== 0) {
    if ((b < 0) !== (modu < 0)) { modu += b; div -= 1; }
  } else {
    modu = Math.abs(modu) * Math.sign(b) || (b < 0 ? -0 : 0);
  }
  if (div !== 0) {
    const floored = Math.floor(div);
    div = div - floored > 0.5 ? floored + 1 : floored;
  } else {
    div = (a / b < 0 || Object.is(a / b, -0)) ? -0 : 0;
  }
  return [div, modu];
}
function __onyxFloorDiv(a, b, line) { return __onyxFDivMod(a, b, line)[0]; }
function __onyxPow(a, b, line) {
  if (Number.isNaN(b)) return a === 1 ? 1 : NaN;
  if (a < 0 && Number.isFinite(a) && Number.isFinite(b) && !Number.isInteger(b)) __onyxFail("negative base with a fractional exponent gives a complex result, which ONYX does not support (line " + line + ")");
  if (a === 0 && b < 0) {
    if (!Number.isFinite(b)) return Infinity;
    __onyxFail("zero cannot be raised to a negative power (line " + line + ")");
  }
  if (a === 1 || b === 0) return 1;
  if (Math.abs(a) === 1 && !Number.isFinite(b)) return 1;
  const v = a ** b;
  if (!Number.isFinite(v) && Number.isFinite(a) && Number.isFinite(b) && !Number.isNaN(v)) {
    __onyxFail("float overflow in ** (line " + line + ")");
  }
  return v;
}
function __onyxBit(op, a, b, line) {
  const x = BigInt(a), y = BigInt(b);
  let v;
  if (op === "&") v = x & y;
  else if (op === "|") v = x | y;
  else if (op === "^") v = x ^ y;
  else if (op === "<<") { if (b < 0) __onyxFail("negative shift count (line " + line + ")"); if (a === 0) v = 0n; else if (b > 10000) __onyxFail("integer overflow beyond exact JS range (line " + line + ")"); else v = x << y; }
  else { if (b < 0) __onyxFail("negative shift count (line " + line + ")"); v = b > 10000 ? (x < 0n ? -1n : 0n) : x >> y; }
  return __onyxCheckInt(Number(v), line);
}
function __onyxStrCmp(a, b) {
  const x = [...a], y = [...b];
  const n = Math.min(x.length, y.length);
  for (let i = 0; i < n; i++) {
    const d = x[i].codePointAt(0) - y[i].codePointAt(0);
    if (d !== 0) return d < 0 ? -1 : 1;
  }
  return x.length === y.length ? 0 : (x.length < y.length ? -1 : 1);
}
function __onyxFMin(a, b) { return b < a ? b : a; }
function __onyxFMax(a, b) { return b > a ? b : a; }
function __onyxMod(a, b, line) { return __onyxFDivMod(a, b, line)[1]; }
function __onyxNormDigits(s) {
  const bases = [0x660,0x6f0,0x966,0x9e6,0xa66,0xae6,0xb66,0xbe6,0xc66,0xce6,0xd66,0xe50,0xed0,0xf20,0x1040,0x1090,0x17e0,0x1810,0xff10,0x104a0,0x7c0,0x1040,0x1090,0x17e0,0x1810,0x1946,0x19d0,0x1a80,0x1a90,0x1b50,0x1bb0,0x1c40,0x1c50,0xa620,0xa8d0,0xa900,0xa9d0,0xa9f0,0xaa50,0xabf0,0x104a0,0x10d30,0xde6, 0x11066,0x110f0,0x11136,0x111d0,0x112f0,0x11450,0x114d0,0x11650,0x116c0,0x11730,0x118e0,0x11950,0x11c50,0x11d50,0x11da0,0x11f50,0x16a60,0x16ac0,0x16b50,0x1e140,0x1e2f0,0x1e4f0,0x1e950,0x1fbf0,0x1d7ce,0x1d7d8,0x1d7e2,0x1d7ec,0x1d7f6];
  return String(s).replace(/./gu, function (c) {
    const cp = c.codePointAt(0);
    for (const base of bases) {
      if (cp >= base && cp < base + 10) return String(cp - base);
    }
    return c;
  });
}
function __onyxValidUnderscores(s) {
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "_") {
      const prev = i > 0 && /\d/.test(s[i - 1]);
      const next = i + 1 < s.length && /\d/.test(s[i + 1]);
      if (!prev || !next) return false;
    }
  }
  return true;
}
function __onyxParseInt(s, line) {
  if (String(s).includes("\ufeff")) __onyxFail("invalid literal (line " + line + ")");
  const raw = __onyxNormDigits(String(s).replace(/^[\s\u0085]+|[\s\u0085]+$/g, ""));
  if (!__onyxValidUnderscores(raw)) __onyxFail("invalid int literal (line " + line + ")");
  const t = raw.replace(/_/g, "");
  if (!/^[+-]?\d+$/.test(t)) __onyxFail("invalid int literal (line " + line + ")");
  const v = Number(t); return __onyxCheckInt(v, line);
}
function __onyxParseFloat(s, line) {
  if (String(s).includes("\ufeff")) __onyxFail("invalid literal (line " + line + ")");
  const raw = __onyxNormDigits(String(s).replace(/^[\s\u0085]+|[\s\u0085]+$/g, ""));
  if (!__onyxValidUnderscores(raw)) __onyxFail("invalid float literal (line " + line + ")");
  const t = raw.replace(/_/g, "");
  const low = t.toLowerCase();
  if (low === "inf" || low === "+inf" || low === "infinity" || low === "+infinity") return Infinity;
  if (low === "-inf" || low === "-infinity") return -Infinity;
  if (low === "nan" || low === "+nan" || low === "-nan") return NaN;
  if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(t)) __onyxFail("invalid float literal (line " + line + ")");
  return Number(t);
}
""".strip()


class JsGen:
    """Typed JS generation: no silent bool/float/len/divergence from Python."""

    def __init__(self, compiler):
        self.c = compiler
        self.ui = compiler.ui
        # Reachable functions JS cannot generate (lists,
        # reserved names): collected in check mode and skipped
        # in gen_program, so element/action errors still show.
        self._skip_functions = set()
        def _scan(obj, line=None, col=1):
            if isinstance(obj, str) and any(0xD800 <= ord(c) <= 0xDFFF for c in obj):
                raise _ui_error(
                    "lone surrogate in ui text is not supported",
                    line or compiler.ui.get("line", 1), col)
            if isinstance(obj, dict):
                for v in obj.values():
                    _scan(v, line, col)
            if isinstance(obj, (list, tuple)):
                for v in obj:
                    _scan(v, line, col)
        def _collect_scan(scan):
            # A broken window title / state value is one
            # diagnostic in check mode, never a wall hiding
            # independent element/action errors behind it.
            try:
                scan()
            except OnyxError as e:
                if not getattr(compiler, "collect_errors", False):
                    raise
                compiler._collect_error(e)

        _collect_scan(lambda: _scan(
            compiler.ui.get("title"),
            compiler.ui.get("title_line"),
            compiler.ui.get("title_col", 1)))
        for _title, _tline, _tcol in compiler.ui.get(
                "extra_titles", []):
            _collect_scan(
                lambda _v=_title, _l=_tline, _c=_tcol:
                _scan(_v, _l, _c))
        for _name, _val in compiler.ui.get("states", {}).items():
            _sline, _scol = compiler.ui.get(
                "state_surrogate_pos", {}).get(
                    _name,
                    (compiler.ui.get("state_lines", {}).get(_name),
                     compiler.ui.get("state_cols", {}).get(_name, 1)))
            _collect_scan(
                lambda _v=_val, _l=_sline, _c=_scol:
                _scan(_v, _l, _c))
        for _name, _val, _sline, _scol, _spos in compiler.ui.get(
                "extra_states", []):
            _l, _c = _spos or (_sline, _scol)
            _collect_scan(
                lambda _v=_val, _l=_l, _c=_c: _scan(_v, _l, _c))
        def _scan_elements(elements):
            for el in elements:
                _scan(el.get("props", {}), el.get("line"),
                      el.get("col", 1))
                if "expr" in el:
                    for node in ir.walk(el["expr"]):
                        if isinstance(node, ir.Constant) and isinstance(node.value, str):
                            _scan(node.value,
                                  getattr(node, "lineno", el.get("line")),
                                  getattr(node, "col_offset", 0) + 1)
                _scan_elements(el.get("children", []))
        def _depth_check(node):
            # The error points at the deepest node itself (its original
            # line/column), never at line 1 or the action header.
            stack = [(node, 0)]
            while stack:
                n, d = stack.pop()
                if d > 200:
                    raise _ui_error(
                        "expression is nested too deeply",
                        getattr(n, "lineno", 1),
                        getattr(n, "col_offset", 0) + 1)
                for ch in ir.iter_child_nodes(n):
                    if not isinstance(ch, ir._Op):
                        stack.append((ch, d + 1))
        def _el_depth(elements, d=0):
            for el in elements:
                if d > 101:
                    raise _ui_error("ui elements nested too deeply",
                                    el.get("line", 1), el.get("col", 1))
                if "expr" in el:
                    _depth_check(el["expr"])
                _el_depth(el.get("children", []), d + 1)
        _el_depth(compiler.ui.get("elements", []))
        for _act in compiler.ui.get("actions", {}).values():
            for _st in _act["stmts"]:
                _depth_check(_st)
        for _name, _act in compiler.ui.get("extra_actions", []):
            for _st in _act["stmts"]:
                _collect_scan(
                    lambda _st=_st: _depth_check(_st))
        _scan_elements(compiler.ui.get("elements", []))
        for action in compiler.ui.get("actions", {}).values():
            for node in ir.walk(ir.Module(body=action["stmts"],
                                            )):
                if isinstance(node, ir.Constant) and isinstance(node.value, str):
                    _scan(node.value,
                          action.get("line_offset", 0)
                          + getattr(node, "lineno", 1),
                          getattr(node, "col_offset", 0) + 1)
        for _name, action in compiler.ui.get("extra_actions", []):
            for node in ir.walk(ir.Module(body=action["stmts"])):
                if isinstance(node, ir.Constant) and \
                        isinstance(node.value, str):
                    _collect_scan(
                        lambda _v=node.value,
                        _l=action.get("line_offset", 0)
                        + getattr(node, "lineno", 1),
                        _c=getattr(node, "col_offset", 0) + 1:
                        _scan(_v, _l, _c))
        # Poisoned names from an enclosing block (collect
        # mode), mirroring Ctx: nested ui bodies inherit a
        # copy, branch-local poison does not leak out.
        self._collect_poisoned = set()
        self.states = set(self.ui["states"])
        self.state_types = {}
        for name, value in self.ui["states"].items():
            if isinstance(value, bool):
                t = "bool"
            elif isinstance(value, int):
                if abs(value) > 2**53 - 1:
                    error = _ui_error(
                        "ui state int is beyond the exact JS integer "
                        "range",
                        self.ui.get("state_lines", {}).get(
                            name, self.ui["line"]),
                        self.ui.get("state_cols", {}).get(name, 1),
                        "use a smaller int or a float state",
                        "استعمل رقم أصغر أو حالة float")
                    if not getattr(compiler, "collect_errors",
                                   False):
                        raise error
                    compiler._collect_error(error)
                t = "int"
            elif isinstance(value, float):
                t = "float"
            else:
                t = "str"
            self.state_types[name] = t
        for name, value, sline, scol, _spos in self.ui.get(
                "extra_states", []):
            if isinstance(value, int) and \
                    not isinstance(value, bool) and \
                    abs(value) > 2**53 - 1:
                error = _ui_error(
                    "ui state int is beyond the exact JS integer "
                    "range", sline, scol,
                    "use a smaller int or a float state",
                    "استعمل رقم أصغر أو حالة float")
                if not getattr(compiler, "collect_errors", False):
                    raise error
                compiler._collect_error(error)
        self.reachable = []
        self.loop_depth = 0
        seen = set()

        def visit_stmts(stmts):
            for node in ir.walk(ir.Module(body=stmts)):
                if (isinstance(node, ir.Call) and isinstance(node.func, ir.Name)
                        and node.func.id in compiler.functions
                        and node.func.id not in seen):
                    seen.add(node.func.id)
                    self.reachable.append(node.func.id)
                    visit_stmts(compiler.functions[node.func.id].node.body)

        for action in self.ui["actions"].values():
            visit_stmts(action["stmts"])
        for _name, action in self.ui.get("extra_actions", []):
            visit_stmts(action["stmts"])
        def visit_elements(elements):
            for el in elements:
                if "expr" in el:
                    visit_stmts([ir.Expr(value=el["expr"])])
                visit_elements(el.get("children", []))
        visit_elements(self.ui["elements"])
        for name in self.reachable:
            try:
                if (_is_reserved_ui(name)
                        or name in JS_GLOBAL_FUNCTION_NAMES):
                    _node = compiler.functions[name].node
                    raise _ui_error(f'"{name}" is a reserved name in ONYX',
                                    _node.lineno,
                                    getattr(_node, "col_offset", 0) + 1)
                sig = compiler.functions[name]
                for pname, ptype, is_mut in sig.params:
                    if _is_reserved_ui(pname):
                        # A parameter is emitted as a JS binding in
                        # this function; the ui-context reservation
                        # covers it exactly like a ui local, so the
                        # generated script never binds top/location.
                        raise _ui_error(
                            f'"{pname}" is a reserved name in ONYX',
                            sig.node.lineno,
                            getattr(sig.node, "col_offset", 0) + 1)
                    if is_mut or ptype.startswith("list_"):
                        raise _ui_error(
                            f'function "{name}" uses lists, which ui code '
                            "does not support in v0.1; keep list logic out "
                            "of actions", sig.node.lineno,
                            getattr(sig.node, "col_offset", 0) + 1,
                            "keep list logic out of ui actions/functions",
                            "خلي منطق القوائم بره أكشنات الواجهة")
                if sig.ret and sig.ret.startswith("list_"):
                    raise _ui_error(
                        f'function "{name}" returns a list, which ui code '
                        "does not support in v0.1", sig.node.lineno,
                        getattr(sig.node, "col_offset", 0) + 1,
                        "keep list logic out of ui actions/functions",
                        "خلي منطق القوائم بره أكشنات الواجهة")
            except OnyxError as e:
                if not getattr(compiler, "collect_errors", False):
                    raise
                compiler._collect_error(e)
                self._skip_functions.add(name)

    def _err(self, node, offset, message):
        # Node line/column are already original-file positions for ui
        # actions and element expressions; offset is the legacy line
        # shift for function bodies (0 there).
        return _ui_error(message, getattr(node, "lineno", 1) + offset,
                         getattr(node, "col_offset", 0) + 1)

    def _check_js_name(self, node, offset, name):
        if name in self.c.functions:
            raise self._err(node, offset, f'"{name}" is the name of a function; '
                                          f'use a different name')
        if (_is_reserved_ui(name)
                or name in ("Math", "String", "Number", "BigInt", "Error",
                            "console", "document", "state", "render")):
            raise self._err(node, offset, f'"{name}" is a reserved name in ONYX')

    def gen_program(self):
        parts = []
        collect = getattr(self.c, "collect_errors", False)
        for name in self.reachable:
            if collect:
                self.c._check_collect_bound()
                if name in self._skip_functions or name in \
                        self.c._collect_failed_functions:
                    # Already reported once (JS-unsupported at
                    # init, or the Rust pass collected its body
                    # error): generating it again in JS would
                    # duplicate the same cause at another column.
                    continue
                try:
                    parts.append(
                        self._gen_function(self.c.functions[name]))
                except OnyxError as e:
                    self.c._collect_error(e)
            else:
                parts.append(self._gen_function(self.c.functions[name]))
        for action_name, action in (
                list(self.ui["actions"].items())
                + list(self.ui.get("extra_actions", []))):
            if collect:
                self.c._check_collect_bound()
            self.in_function = False
            self._hoist = []
            try:
                lines = self._gen_stmts(action["stmts"], {}, [], action["line_offset"], "void")
            except OnyxError as e:
                if not collect:
                    raise
                self.c._collect_error(e)
                continue
            if self._hoist:
                lines = ["let " + ", ".join(self._hoist) + ";"] + lines
            body = "\n".join("  " + ln for ln in lines)
            parts.append(f"function __action_{action_name}() {{\n{body}\n}}")
        return "\n".join(parts)

    def _gen_function(self, sig):
        self.in_function = True
        contracts, body = self.c._split_contracts(sig.node.body, sig.name)
        for pname, _t, _m in sig.params:
            if pname in self.states:
                raise OnyxError(f'parameter "{pname}" shadows a ui state; '
                                f'use a different name', sig.node.lineno)
        locals_ = {name: [t, True] for name, t, _m in sig.params}
        lines, ensures = [], []
        for contract_index, (kind, stmt) in enumerate(contracts):
            cond, text = self.c._contract_parts(stmt)
            if self.c.overflow_checks and \
                    self.c._contract_proven(sig.name,
                                            contract_index):
                # Proven at compile time under i64 semantics: no
                # runtime check in JS either.  In
                # --unchecked-overflow mode it stays, exactly like
                # the Rust backend, because the proof assumes
                # overflow fails loudly instead of wrapping; the
                # contract report says "runtime check kept" there,
                # so the JS must really keep it.
                continue
            if kind == "requires":
                code, t = self._gen_expr_t(cond, locals_, 0)
                if t != "bool":
                    raise self._err(stmt, 0, "a requires condition must be bool")
                msg = (f'contract violated: requires {text} '
                       f'in function "{self.c._display_name(sig.name)}" '
                       f'(line {stmt.lineno})')
                lines.append(f"if (!({code})) {{ throw new Error({json.dumps(msg, ensure_ascii=False)}); }}")
            else:
                ensures.append((cond, text, stmt))
        ensures_js = []
        for cond, text, stmt in ensures:
            env = dict(locals_); env["result"] = [sig.ret, True]
            code, t = self._gen_expr_t(cond, env, 0)
            if t != "bool":
                raise self._err(stmt, 0, "an ensures condition must be bool")
            msg = (f'contract violated: ensures {text} '
                   f'in function "{self.c._display_name(sig.name)}" '
                   f'(line {stmt.lineno})')
            ensures_js.append((code, msg))
        self._hoist = []
        lines.extend(self._gen_stmts(body, locals_, ensures_js, 0, sig.ret))
        if self._hoist:
            lines = ["let " + ", ".join(self._hoist) + ";"] + lines
        params = ", ".join(name for name, _t, _m in sig.params)
        inner = "\n".join("    " + ln for ln in lines)
        return (f"function {sig.name}({params}) {{\n"
                f"  __onyxEnter({json.dumps(sig.name)}, {sig.node.lineno});\n"
                f"  try {{\n{inner}\n  }} finally {{ __onyxDepth -= 1; }}\n}}")

    def _install_poison_placeholder(self, stmt, locals_):
        """JS mirror of Ctx._install_poison_placeholder: a
        failed ``y: int = "a"`` in an action keeps ``y`` as
        a poisoned int local, so a wrong-type rebind inside
        a block is reported as itself instead of swallowed
        by cascade suppression, and a right-type rebind/use
        stays clean.  Scalar types only (ui locals are
        scalar); never replaces a local/state/function."""
        if isinstance(stmt, ir.AnnAssign) and \
                isinstance(stmt.target, ir.Name):
            name = stmt.target.id
            try:
                intended = self.c._annotation(
                    stmt.annotation, stmt)
            except OnyxError:
                return
        elif isinstance(stmt, ir.Assign) and \
                len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ir.Name):
            name = stmt.targets[0].id
            env = {key: entry[0]
                   for key, entry in locals_.items()}
            env.update(self.state_types)
            intended = self.c.infer(stmt.value, env)
        else:
            return
        if intended not in ("int", "float", "bool", "str"):
            return
        if name in locals_ or name in self.states or \
                name in self.c.functions or _is_reserved_ui(name):
            return
        locals_[name] = [intended, True, "poisoned"]
        if name not in self._hoist:
            self._hoist.append(name)

    def _gen_stmts(self, stmts, locals_, ensures, offset, ret_type):
        """Generate JS statements; in collect mode each
        statement is a unit (record, restore locals/hoist,
        poison defined names, continue), mirroring Rust
        gen_block so one action/function body reports its
        independent errors without cascade.  Poison crosses
        into nested if/while/for bodies (this block starts
        from a copy of the enclosing set) and does not leak
        back out of a branch."""
        lines = []
        collect = getattr(self.c, "collect_errors", False)
        outer_poisoned = self._collect_poisoned
        poisoned = set(outer_poisoned)
        self._collect_poisoned = poisoned
        try:
            for stmt in stmts:
                if not collect:
                    lines.extend(self._gen_stmt(
                        stmt, locals_, ensures, offset, ret_type))
                    continue
                self.c._check_collect_bound()
                snap_locals = {k: list(v)
                               for k, v in locals_.items()}
                snap_hoist = list(getattr(self, "_hoist", []))
                snap_loop = self.loop_depth
                snap_in_function = self.in_function
                try:
                    lines.extend(self._gen_stmt(
                        stmt, locals_, ensures, offset, ret_type))
                except OnyxError as e:
                    locals_.clear()
                    locals_.update(snap_locals)
                    self._hoist = snap_hoist
                    self.loop_depth = snap_loop
                    self.in_function = snap_in_function
                    if not Ctx._is_poisoned_undefined(
                            e, poisoned):
                        self.c._collect_error(e)
                    self._install_poison_placeholder(
                        stmt, locals_)
                    poisoned.update(Ctx._defined_names(stmt))
        finally:
            self._collect_poisoned = outer_poisoned
        return lines

    def _check_assign_type(self, stmt, offset, name, expected, got):
        if expected != got:
            if expected == "float" and got == "int":
                raise self._err(stmt, offset, "no silent int-to-float conversion: "
                                "write a float literal like 2.0 or float(...) / "
                                "لا تحويل صامت من int إلى float")
            raise self._err(stmt, offset, f'type mismatch for "{name}": '
                            f'expected {disp_type(expected)}, got {disp_type(got)}')

    def _gen_stmt(self, stmt, locals_, ensures, offset, ret_type):
        if isinstance(stmt, ir.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ir.Name):
                raise self._err(stmt, offset, "only simple assignment is supported in ui actions/functions")
            name = stmt.targets[0].id
            self._check_js_name(stmt, offset, name)
            if name in locals_ and len(locals_[name]) > 2 and locals_[name][2] == "loop":
                raise self._err(stmt, offset, f'loop variable "{name}" cannot '
                                f'be reassigned; use a new variable')
            code, t = self._gen_expr_t(stmt.value, locals_, offset)
            if t == "void" or t.startswith("list_"):
                raise self._err(stmt, offset, f"cannot assign a {disp_type(t)} in ui code")
            if name in self.states and name not in locals_:
                if getattr(self, "in_function", False):
                    raise self._err(stmt, offset, f'local "{name}" shadows a '
                                    f'ui state; use a different name')
                self._check_assign_type(stmt, offset, name, self.state_types[name], t)
                return [f"state.{name} = {code};"]
            if name in locals_:
                self._check_assign_type(stmt, offset, name, locals_[name][0], t)
                locals_[name] = [t, True]
                return [f"{name} = {code};"]
            if getattr(self, "in_function", False) and name in self.states:
                raise self._err(stmt, offset, f'local "{name}" shadows a ui '
                                f'state; use a different name')
            locals_[name] = [t, True]
            self._hoist.append(name)
            return [f"{name} = {code};"]
        if isinstance(stmt, ir.AnnAssign) and isinstance(stmt.target, ir.Name):
            name = stmt.target.id
            self._check_js_name(stmt, offset, name)
            declared = self.c._annotation(stmt.annotation, stmt)
            if name in locals_ and len(locals_[name]) > 2 and locals_[name][2] == "loop":
                raise self._err(stmt, offset, f'loop variable "{name}" cannot '
                                f'be reassigned; use a new variable')
            if name in locals_ and locals_[name][0] != declared:
                raise self._err(stmt, offset, f'variable "{name}" is already '
                                f'{disp_type(locals_[name][0])}, cannot redeclare as {disp_type(declared)}')
            if name in self.states and name not in locals_:
                if getattr(self, "in_function", False):
                    raise self._err(stmt, offset, f'local "{name}" shadows a '
                                    f'ui state; use a different name')
                if self.state_types[name] != declared:
                    raise self._err(stmt, offset, f'state "{name}" is '
                                    f'{disp_type(self.state_types[name])}, cannot '
                                    f'redeclare as {disp_type(declared)}')
            if stmt.value is None:
                if name in self.states and name not in locals_:
                    if getattr(self, "in_function", False):
                        raise self._err(stmt, offset, f'local "{name}" shadows '
                                        f'a ui state; use a different name')
                    return []
                if name in locals_:
                    raise self._err(stmt, offset, f'variable "{name}" is '
                                    f'already declared')
                locals_[name] = [declared, False]
                self._hoist.append(name)
                return []
            code, t = self._gen_expr_t(stmt.value, locals_, offset)
            self._check_assign_type(stmt, offset, name, declared, t)
            if name in self.states:
                return [f"state.{name} = {code};"]
            if name in locals_:
                locals_[name] = [declared, True]
                return [f"{name} = {code};"]
            locals_[name] = [declared, True]
            self._hoist.append(name)
            return [f"{name} = {code};"]
        if isinstance(stmt, ir.AugAssign) and isinstance(stmt.target, ir.Name):
            name = stmt.target.id
            if name in locals_ and len(locals_[name]) > 2 and locals_[name][2] == "loop":
                raise self._err(stmt, offset, f'loop variable "{name}" cannot '
                                f'be reassigned; use a new variable')
            if name in self.states and name not in locals_:
                expected = self.state_types[name]
            elif name in locals_:
                expected = locals_[name][0]
            else:
                raise self._err(stmt, offset, f'undefined variable '
                                              f'"{self.c._display_name(name)}" in ui code')
            fake = ir.BinOp(left=ir.Name(id=name, ctx=ir.Load()), op=stmt.op,
                             right=stmt.value)
            fake.lineno = stmt.lineno
            fake.col_offset = getattr(stmt, "col_offset", 0)
            fake.left.lineno = stmt.lineno
            fake.left.col_offset = getattr(stmt, "col_offset", 0)
            code, t = self._gen_expr_t(fake, locals_, offset)
            self._check_assign_type(stmt, offset, name, expected, t)
            if name in locals_:
                locals_[name] = [expected, True]
            target = f"state.{name}" if name in self.states else name
            return [f"{target} = {code};"]
        if isinstance(stmt, ir.Return):
            if stmt.value is None:
                if ret_type not in ("void", None):
                    raise self._err(stmt, offset, "return needs a value")
                return ["return;"]
            code, t = self._gen_expr_t(stmt.value, locals_, offset)
            if ret_type and ret_type != "void":
                self._check_assign_type(stmt, offset, "result", ret_type, t)
            if not ensures:
                return [f"return {code};"]
            lines = ["{", f"  const result = {code};"]
            for cond_code, msg in ensures:
                lines.append(f"  if (!({cond_code})) {{ throw new Error({json.dumps(msg, ensure_ascii=False)}); }}")
            lines += ["  return result;", "}"]
            return lines
        if isinstance(stmt, (ir.If, ir.While)):
            try:
                cond, t = self._gen_expr_t(
                    stmt.test, locals_, offset)
                if t != "bool":
                    raise self._err(
                        stmt, offset,
                        "a condition must be bool in ui code")
            except OnyxError as e:
                if not getattr(self.c, "collect_errors", False):
                    raise
                # Mirror Rust _gen_condition: a broken header
                # is recorded (unless it only fails on a
                # poisoned name -- that cascade is suppressed)
                # and the body is still checked for
                # independent errors.
                if not Ctx._is_poisoned_undefined(
                        e, self._collect_poisoned):
                    self.c._collect_error(e)
                cond = "true"
            kw = "if" if isinstance(stmt, ir.If) else "while"
            before = {n for n, v in locals_.items() if v[1]}
            before_keys = set(locals_)
            lines = [f"{kw} ({cond}) {{"]
            if isinstance(stmt, ir.While):
                self.loop_depth += 1
            lines += ["  " + ln for ln in self._gen_stmts(stmt.body, locals_, ensures, offset, ret_type)]
            if isinstance(stmt, ir.While):
                self.loop_depth -= 1
            after_body = {n for n, v in locals_.items() if v[1]}
            for n, v in locals_.items():
                v[1] = n in before
            if isinstance(stmt, ir.If) and stmt.orelse:
                lines.append("} else {")
                lines += ["  " + ln for ln in self._gen_stmts(stmt.orelse, locals_, ensures, offset, ret_type)]
                after_else = {n for n, v in locals_.items() if v[1]}
                for n, v in locals_.items():
                    v[1] = n in (after_body & after_else)
            if isinstance(stmt, ir.While) and stmt.orelse:
                raise self._err(stmt, offset, "while/else is not supported in ui code")
            lines.append("}")
            return lines
        if isinstance(stmt, ir.For):
            if not (isinstance(stmt.target, ir.Name)
                    and isinstance(stmt.iter, ir.Call)
                    and isinstance(stmt.iter.func, ir.Name)
                    and stmt.iter.func.id == "range"
                    and 1 <= len(stmt.iter.args) <= 3):
                raise self._err(stmt, offset, "ui code supports for over range(...)")
            var = stmt.target.id
            self._check_js_name(stmt, offset, var)
            poisoned_local = locals_.get(var)
            if var in self.states or (
                    poisoned_local is not None and not (
                        len(poisoned_local) > 2
                        and poisoned_local[2] == "poisoned")):
                raise self._err(stmt, offset, f'loop variable "{var}" would '
                                f'shadow the existing variable; use a new name')
            if poisoned_local is not None and \
                    poisoned_local[0] != "int":
                # Range binds int; against a poisoned declared
                # type that is an independent type error,
                # collected without hiding the body.
                self.c._collect_error(self._err(
                    stmt, offset,
                    f'type mismatch for "{var}": expected '
                    f'{disp_type(poisoned_local[0])}, got int'))
            args = []
            for a in stmt.iter.args:
                code, t = self._gen_expr_t(a, locals_, offset)
                if t != "int":
                    raise self._err(stmt, offset, "range arguments must be int")
                args.append(code)
            if len(args) == 1:
                start, end, step = "0", args[0], "1"
            elif len(args) == 2:
                start, end, step = args[0], args[1], "1"
            else:
                step_node = stmt.iter.args[2]
                if not (isinstance(step_node, ir.Constant)
                        and isinstance(step_node.value, int)
                        and step_node.value > 0):
                    raise self._err(stmt, offset, "range step must be a positive int literal")
                start, end, step = args[0], args[1], str(step_node.value)
            env = {n: list(v) for n, v in locals_.items()}
            env[var] = ["int", True, "loop"]
            before = {n for n, v in locals_.items() if v[1]}
            self.range_counter = getattr(self, "range_counter", 0) + 1
            end_name = f"__onyx_end_{self.range_counter}"
            lines = [f"{{ const __onyx_start_{self.range_counter} = {start};",
                     f"const {end_name} = {end};",
                     f"for (let {var} = __onyx_start_{self.range_counter}; {var} < {end_name}; {var} += {step}) {{"]
            self.loop_depth += 1
            lines += ["  " + ln for ln in self._gen_stmts(stmt.body, env, ensures, offset, ret_type)]
            self.loop_depth -= 1
            for n, v in locals_.items():
                v[1] = n in before
            lines.append("} }")
            return lines
        if isinstance(stmt, ir.Assert):
            cond, t = self._gen_expr_t(stmt.test, locals_, offset)
            if t != "bool":
                raise self._err(stmt, offset, "assert needs a bool condition")
            extra = ""
            if stmt.msg is not None:
                mc, mt = self._gen_expr_t(stmt.msg, locals_, offset)
                extra = f' + ": " + {self._format(mc, mt)}'
            msg = f"assertion failed (line {stmt.lineno + offset})"
            return [f"if (!({cond})) {{ throw new Error({json.dumps(msg)}{extra}); }}"]
        if isinstance(stmt, (ir.Break, ir.Continue)):
            if self.loop_depth == 0:
                kw = "break" if isinstance(stmt, ir.Break) else "continue"
                raise self._err(stmt, offset, f'"{kw}" outside a loop')
            return ["break;" if isinstance(stmt, ir.Break) else "continue;"]
        if isinstance(stmt, ir.Pass):
            return []
        if isinstance(stmt, ir.Expr) and isinstance(stmt.value, ir.Call):
            return [self._gen_expr_t(stmt.value, locals_, offset)[0] + ";"]
        raise self._err(stmt, offset,
                        f"unsupported in ui actions/functions in v0.1: {_friendly(stmt)}")

    def _format(self, code, t):
        if t == "bool":
            return f"__onyxFmtBool({code})"
        if t == "float":
            return f"__onyxFmtFloat({code})"
        return f"String({code})"

    def _gen_expr(self, node, locals_, offset):
        if isinstance(locals_, set):
            locals_ = {name: ["unknown", True] for name in locals_}
        code, t = self._gen_expr_t(node, locals_, offset)
        return self._format(code, t) if t in ("bool", "float") else code

    def _no_void(self, node, offset, t):
        if t == "void":
            raise self._err(node, offset, "print(...) returns nothing and "
                            "cannot be used as a value")
        return t

    def _gen_expr_t(self, node, locals_, offset):
        line = getattr(node, "lineno", 1) + offset
        if isinstance(node, ir.Constant):
            v = node.value
            if isinstance(v, bool):
                return ("true" if v else "false"), "bool"
            if isinstance(v, int):
                if abs(v) > 2**53 - 1:
                    raise self._err(node, offset, "int literal is beyond the exact JS integer range in ui code")
                return json.dumps(v), "int"
            if isinstance(v, float):
                return json.dumps(v), "float"
            if isinstance(v, str):
                return json.dumps(v, ensure_ascii=False), "str"
            raise self._err(node, offset, f"unsupported literal in ui code: {v!r}")
        if isinstance(node, ir.Name):
            if node.id in self.states:
                return f"state.{node.id}", self.state_types[node.id]
            if node.id in locals_:
                if not locals_[node.id][1]:
                    raise self._err(node, offset, f'variable "{node.id}" may be '
                                    f'used before it is assigned; assign it '
                                    f'on every path first')
                return node.id, locals_[node.id][0]
            raise self._err(node, offset, f'undefined name '
                                          f'"{self.c._display_name(node.id)}" in ui code '
                                          f'(declare it with state, or assign it first)')
        if isinstance(node, ir.BinOp):
            lc, lt = self._gen_expr_t(node.left, locals_, offset)
            rc, rt = self._gen_expr_t(node.right, locals_, offset)
            self._no_void(node, offset, lt); self._no_void(node, offset, rt)
            if isinstance(node.op, ir.Add) and lt == "str" and rt == "str":
                return f"({lc} + {rc})", "str"
            if lt == "bool" or rt == "bool" or lt not in ("int", "float") or rt not in ("int", "float"):
                raise self._err(node, offset, f"arithmetic needs numbers, got {disp_type(lt)} and {disp_type(rt)}")
            if isinstance(node.op, (ir.BitAnd, ir.BitOr, ir.BitXor, ir.LShift, ir.RShift)):
                if lt != "int" or rt != "int":
                    raise self._err(node, offset, "bitwise/shift operators need int")
                sym = {ir.BitAnd: "&", ir.BitOr: "|", ir.BitXor: "^",
                       ir.LShift: "<<", ir.RShift: ">>"}[type(node.op)]
                return f'__onyxBit("{sym}", {lc}, {rc}, {line})', "int"
            if isinstance(node.op, ir.Div):
                return f"__onyxDiv({lc}, {rc}, {line})", "float"
            result_t = "float" if "float" in (lt, rt) else "int"
            if isinstance(node.op, ir.FloorDiv):
                code = f"__onyxFloorDiv({lc}, {rc}, {line})"
            elif isinstance(node.op, ir.Mod):
                code = f"__onyxMod({lc}, {rc}, {line})"
            elif isinstance(node.op, ir.Pow):
                if lt == "int" and rt == "int" and not (
                        isinstance(node.right, ir.Constant)
                        and isinstance(node.right.value, int)
                        and node.right.value >= 0):
                    raise self._err(node, offset, "int ** int needs a "
                                    "non-negative constant exponent in v0.1; "
                                    "use float(base) ** exp")
                code = f"__onyxPow({lc}, {rc}, {line})"
            else:
                sym = {ir.Add: "+", ir.Sub: "-", ir.Mult: "*"}.get(type(node.op))
                if sym is None:
                    raise self._err(node, offset, "unsupported operator in ui code")
                code = f"({lc} {sym} {rc})"
            if result_t == "int":
                code = f"__onyxCheckInt({code}, {line})"
            return code, result_t
        if isinstance(node, ir.UnaryOp):
            code, t = self._gen_expr_t(node.operand, locals_, offset)
            if isinstance(node.op, ir.Not):
                if t != "bool":
                    raise self._err(node, offset, "not needs a bool operand")
                return f"(!({code}))", "bool"
            if t not in ("int", "float"):
                raise self._err(node, offset, "unary +/- needs a number")
            if isinstance(node.op, ir.USub):
                out = f"(-({code}))"
                return (f"__onyxCheckInt({out}, {line})" if t == "int" else out), t
            if isinstance(node.op, ir.UAdd):
                return f"({code})", t
            if isinstance(node.op, ir.Invert) and t == "int":
                return f"__onyxCheckInt(Number(~BigInt({code})), {line})", "int"
            raise self._err(node, offset, "unsupported unary operator in ui code")
        if isinstance(node, ir.BoolOp):
            parts = []
            for v in node.values:
                code, t = self._gen_expr_t(v, locals_, offset)
                if t != "bool":
                    raise self._err(node, offset, "and/or need bool operands")
                parts.append(f"({code})")
            joiner = " && " if isinstance(node.op, ir.And) else " || "
            return "(" + joiner.join(parts) + ")", "bool"
        if isinstance(node, ir.Compare):
            if len(node.ops) != 1:
                raise self._err(node, offset, "chained comparisons are not supported in ui code")
            lc, lt = self._gen_expr_t(node.left, locals_, offset)
            rc, rt = self._gen_expr_t(node.comparators[0], locals_, offset)
            self._no_void(node, offset, lt); self._no_void(node, offset, rt)
            numeric = lt in ("int", "float") and rt in ("int", "float")
            if not (numeric or lt == rt):
                raise self._err(node, offset, f"cannot compare {disp_type(lt)} with {disp_type(rt)}")
            sym = {ir.Eq: "===", ir.NotEq: "!==", ir.Lt: "<", ir.LtE: "<=",
                   ir.Gt: ">", ir.GtE: ">="}.get(type(node.ops[0]))
            if sym is None:
                raise self._err(node, offset, "unsupported comparison in ui code")
            if lt == "str" and rt == "str":
                return f"(__onyxStrCmp({lc}, {rc}) {sym} 0)", "bool"
            return f"({lc} {sym} {rc})", "bool"
        if isinstance(node, ir.IfExp):
            cond, ct = self._gen_expr_t(node.test, locals_, offset)
            if ct != "bool":
                raise self._err(node, offset, "a conditional expression needs a bool condition")
            ac, at = self._gen_expr_t(node.body, locals_, offset)
            bc, bt = self._gen_expr_t(node.orelse, locals_, offset)
            if at != bt:
                raise self._err(node, offset, f"conditional branches have different types: {disp_type(at)} and {disp_type(bt)}")
            return f"({cond} ? {ac} : {bc})", at
        if isinstance(node, ir.JoinedStr):
            parts = []
            for part in node.values:
                if isinstance(part, ir.Constant):
                    parts.append(json.dumps(str(part.value), ensure_ascii=False))
                elif isinstance(part, ir.FormattedValue):
                    if part.format_spec is not None or part.conversion != -1:
                        raise self._err(node, offset, "f-string format specs are not supported in v0.1")
                    code, t = self._gen_expr_t(part.value, locals_, offset)
                    self._no_void(node, offset, t)
                    parts.append(self._format(code, t))
                else:
                    raise self._err(node, offset, "unsupported f-string part in ui code")
            return "(" + " + ".join(parts or ['""']) + ")", "str"
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name) and not node.keywords:
            name = node.func.id
            if name in self.c.functions:
                sig = self.c.functions[name]
                if len(node.args) != len(sig.params):
                    raise self._err(node, offset, f'"{self.c._display_name(name)}" takes {len(sig.params)} argument(s)')
                codes = []
                for (pname, ptype, _m), arg in zip(sig.params, node.args):
                    code, t = self._gen_expr_t(arg, locals_, offset)
                    self._check_assign_type(arg, offset, pname, ptype, t)
                    codes.append(code)
                return f"{name}({', '.join(codes)})", sig.ret
            args = [self._gen_expr_t(a, locals_, offset) for a in node.args]
            for _c, _t in args:
                self._no_void(node, offset, _t)
            if name == "print":
                inner = " + \" \" + ".join(self._format(c, t) for c, t in args) or '""'
                return f"console.log({inner})", "void"
            if name == "len" and len(args) == 1:
                if args[0][1] != "str":
                    raise self._err(node, offset, "len in ui code needs a string (lists are not supported)")
                return f"[...({args[0][0]})].length", "int"
            if name == "int" and len(args) == 1:
                code, t = args[0]
                if t == "int":
                    return code, "int"
                if t == "float":
                    return f"__onyxCheckInt(Math.trunc({code}), {line})", "int"
                if t == "bool":
                    return f"({code} ? 1 : 0)", "int"
                if t == "str":
                    return f"__onyxParseInt({code}, {line})", "int"
            if name == "float" and len(args) == 1:
                code, t = args[0]
                if t in ("int", "float"):
                    return f"Number({code})", "float"
                if t == "str":
                    return f"__onyxParseFloat({code}, {line})", "float"
            if name == "str" and len(args) == 1:
                return self._format(args[0][0], args[0][1]), "str"
            if name == "bool" and len(args) == 1:
                code, t = args[0]
                if t == "bool":
                    return code, "bool"
                if t in ("int", "float"):
                    return f"({code} !== 0)", "bool"
            if name == "abs" and len(args) == 1 and args[0][1] in ("int", "float"):
                code = f"Math.abs({args[0][0]})"
                if args[0][1] == "int":
                    code = f"__onyxCheckInt({code}, {line})"
                return code, args[0][1]
            if name in ("min", "max") and len(args) == 2:
                if args[0][1] != args[1][1] or args[0][1] not in ("int", "float"):
                    raise self._err(node, offset, f"{name} needs two numbers of the same type")
                if args[0][1] == "float":
                    return f"__onyxF{name.capitalize()}({args[0][0]}, {args[1][0]})", "float"
                return f"Math.{name}({args[0][0]}, {args[1][0]})", args[0][1]
            if name in locals_ or name in self.states:
                # A known variable (a poisoned placeholder
                # included), not an unknown name: say so,
                # mirroring the Rust backend.  Cascade
                # suppression keys on this form, so calling
                # a poisoned known-type local reports as the
                # independent misuse it is, while a truly
                # undefined/uninferable name keeps the
                # "unknown function" cascade form below.
                raise self._err(
                    node, offset,
                    f'"{self.c._display_name(name)}" is a '
                    f'variable, not a function')
            raise self._err(node, offset, f'unknown function '
                                          f'"{self.c._display_name(name)}" in ui code')
        raise self._err(node, offset,
                        f"unsupported in ui code in v0.1: {_friendly(node)}")



def _html_escape(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def generate_ui_html(compiler):
    ui = compiler.ui
    js = JsGen(compiler)
    bound = []   # (element_id, js_expr)
    buttons = []  # (element_id, action)
    counters = {"text": 0, "button": 0}

    def is_dynamic(expr):
        return not (isinstance(expr, ir.Constant) and isinstance(expr.value, str))

    def render_element(el):
        kind, props = el["kind"], el["props"]
        if kind in ("column", "row"):
            style = [f"display:flex",
                     f"flex-direction:{'column' if kind == 'column' else 'row'}",
                     f"padding:{props.get('padding', 0)}px",
                     f"gap:{props.get('gap', 0)}px"]
            align = props.get("align", "start")
            style.append("align-items:" + {"start": "flex-start",
                                           "center": "center",
                                           "end": "flex-end"}[align])
            inner = "\n".join(render_collect(c) for c in el["children"])
            return f'<div style="{";".join(style)}">\n{inner}\n</div>'
        if kind == "text":
            style = [f"font-size:{props.get('size', 16)}px",
                     f"font-weight:{'700' if props.get('weight') == 'bold' else '400'}",
                     "margin:0", "line-height:1.5",
                     # A state string may contain real newlines (e.g. a
                     # triple-quoted initial value); show them as lines
                     # instead of collapsing them to spaces.
                     "white-space:pre-wrap"]
            if "color" in props:
                style.append(f"color:{props['color']}")
            expr = el["expr"]
            if is_dynamic(expr):
                counters["text"] += 1
                el_id = f"onyx-text-{counters['text']}"
                bound.append((el_id, js._gen_expr(expr, set(), 0)))
                return f'<p id="{el_id}" style="{";".join(style)}"></p>'
            return (f'<p style="{";".join(style)}">'
                    f'{_html_escape(str(expr.value))}</p>')
        if kind == "button":
            if not props.get("on_click"):
                # Collected already by button validation in
                # check mode (identical diagnostic, deduplicated
                # by _collect_error); raising the ui error --
                # never a KeyError crash -- keeps sibling
                # element/action checking alive.
                raise _ui_error(
                    "every button needs on_click=<action> in v0.1 "
                    "(no dead buttons)", el["line"],
                    el.get("col", 1))
            counters["button"] += 1
            el_id = f"onyx-button-{counters['button']}"
            buttons.append((el_id, props["on_click"]))
            style_class = props.get("style", "primary")
            font = f' style="font-size:{props["size"]}px"' if "size" in props else ""
            return (f'<button id="{el_id}" class="onx-btn onx-btn-{style_class}"'
                    f'{font}>{_html_escape(str(el["expr"].value))}</button>')
        raise _ui_error(f'unknown ui element "{kind}"', el["line"],
                        el.get("col", 1))

    def render_collect(el):
        """One element is a collection unit in check mode: its
        error is recorded and siblings, other elements, and
        the actions (gen_program below) are still checked,
        instead of the first element error hiding them all.
        Build raises the first error as before."""
        if not getattr(compiler, "collect_errors", False):
            return render_element(el)
        compiler._check_collect_bound()
        snap_bound = list(bound)
        snap_buttons = list(buttons)
        try:
            return render_element(el)
        except OnyxError as e:
            bound[:] = snap_bound
            buttons[:] = snap_buttons
            compiler._collect_error(e)
            return "<div></div>"

    if len(ui["elements"]) == 1 and ui["elements"][0]["kind"] in ("column", "row"):
        body_html = render_collect(ui["elements"][0])
    else:
        body_html = ('<div style="display:flex;flex-direction:column;gap:12px">\n'
                     + "\n".join(render_collect(e) for e in ui["elements"]) + "\n</div>")

    all_text = ui["title"]
    _walk_ui_elements(ui["elements"],
                      lambda el: None)
    arabic = bool(re.search(r"[\u0600-\u06FF]", all_text)) or \
        bool(re.search(r"[\u0600-\u06FF]", body_html))
    lang, direction = ("ar", "rtl") if arabic else ("en", "ltr")

    state_js = json.dumps(ui["states"], ensure_ascii=False)
    render_lines = [f'  document.getElementById({json.dumps(el_id)}).textContent = String({expr});'
                    for el_id, expr in bound]
    listener_lines = [
        f'document.getElementById({json.dumps(el_id)}).addEventListener("click", '
        f'function () {{ __action_{action}(); render(); }});'
        for el_id, action in buttons]
    script = "\n".join([
        '"use strict";',
        f"const state = {state_js};",
        JS_HELPERS,
        js.gen_program(),
        "function render() {",
        *render_lines,
        "}",
        *listener_lines,
        "render();",
    ]).replace("</", "<\\/").replace("<!--", "\\u003c!--").replace("<script", "\\u003cscript")

    return f"""<!DOCTYPE html>
<!-- Generated by ONYX v0.1 from a single .onx source file.
     The programmer wrote no HTML/CSS/JS. This generated web output is a
     documented transitional stage; the end goal is a native UI engine
     with our own layout/rendering and no browser. See SPEC.md. -->
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_html_escape(ui['title'])}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    font-family: system-ui, "Segoe UI", Tahoma, sans-serif;
    background: #f6f3f1; color: #21181a; padding: 20px;
  }}
  .onx-window {{
    background: #ffffff; border: 1px solid #e5d9dc; border-radius: 16px;
    box-shadow: 0 12px 32px rgba(60, 20, 28, 0.10);
    width: 100%; max-width: 440px;
  }}
  .onx-btn {{
    font: inherit; font-size: 17px; font-weight: 600; cursor: pointer;
    border-radius: 10px; padding: 12px 20px; border: 1px solid transparent;
  }}
  .onx-btn-primary {{ background: #7b1e2b; color: #ffffff; }}
  .onx-btn-primary:hover {{ background: #641824; }}
  .onx-btn-secondary {{
    background: transparent; color: #7b1e2b; border-color: #c9a7ad;
  }}
  .onx-btn-secondary:hover {{ background: #f7ecee; }}
  .onx-btn:focus-visible {{ outline: 3px solid #d98a97; outline-offset: 2px; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #171113; color: #f3e9eb; }}
    .onx-window {{ background: #241a1d; border-color: #453137; }}
    .onx-btn-secondary {{ color: #e8b7bf; border-color: #6e4a52; }}
    .onx-btn-secondary:hover {{ background: #2f2126; }}
  }}
</style>
</head>
<body>
<main class="onx-window">
{body_html}
</main>
<script>
{script}
</script>
</body>
</html>
"""



# --------------------------------------------------------------------------
# Build driver
# --------------------------------------------------------------------------
def _assert_no_unsafe(rust):
    rust_no_strings = re.sub(r'"(?:\\.|[^"\\])*"', '""', rust)
    assert not re.search(r"\bunsafe\s*(\{|fn\b|impl\b|trait\b|extern\b)",
                         rust_no_strings), \
        "internal error: generated Rust contains unsafe"


def compile_source(source, include_tests=False, overflow_checks=True,
                   base_dir=None, package_modules=None):
    compiler = Compiler(source, overflow_checks=overflow_checks,
                        base_dir=base_dir,
                        package_modules=package_modules)
    rust = compiler.generate(include_tests=include_tests)
    _assert_no_unsafe(rust)
    return rust, compiler


def find_rustc():
    for name in ("rustc.exe", "rustc") if sys.platform == "win32" else ("rustc",):
        candidate = os.path.expanduser(os.path.join("~/.cargo/bin", name))
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("rustc")
    if found:
        return found
    raise OnyxError("rustc not found (looked in ~/.cargo/bin and PATH)",
                    code="ONX-E7002")


# Declared per-stream output caps for child processes whose output
# the compiler captures.  Capturing without a cap lets a flooding
# child (an embedded test printing in a loop) inflate the compiler
# parent's memory without bound until the timeout -- measured
# 956 MB in 3.7 s before this cap existed.  Output is streamed and
# discarded past the cap, the child is killed as soon as either
# stream exceeds it, and the build fails explicitly.  The caps are
# declared in SPEC.md.
TEST_RUNNER_OUTPUT_LIMIT_BYTES = 1024 * 1024
RUSTC_OUTPUT_LIMIT_BYTES = 8 * 1024 * 1024
# Declared resource caps for the embedded-test runner
# (SECURITY-AUDIT.md F2), on top of the output cap and the
# 120-second wall timeout: at most 1 GiB of address space
# (POSIX RLIMIT_AS / Windows Job Object process+job memory),
# at most 64 MiB in any one file it writes (POSIX
# RLIMIT_FSIZE; Windows Job Objects have no per-file size
# limit, so that one cap is declared unapplied there), at
# most 256 MiB total inside its temporary working directory
# (monitored by the parent on every platform; absolute-path
# writes outside it are bounded per-file on POSIX and by the
# wall timeout everywhere -- this is a resource cap, not a
# sandbox, see F1), and CPU time capped at the wall timeout
# (POSIX RLIMIT_CPU / Job Object user-time).  The runner is
# also confined to one process on Windows (Job Object active
# process limit) and killed as a whole tree/group everywhere
# when a cap or the timeout fires.  Declared in --help,
# README.md and SPEC.md.
TEST_RUNNER_MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
TEST_RUNNER_FILE_SIZE_LIMIT_BYTES = 64 * 1024 * 1024
TEST_RUNNER_WORK_DIR_LIMIT_BYTES = 256 * 1024 * 1024
# Declared rustc wall-clock cap (SECURITY-AUDIT.md F3): a
# generated file that makes rustc spin must fail the build
# explicitly instead of hanging it forever.  Generous next to
# the 120-second test timeout because rustc -O on a large
# program on a slow machine is legitimate work; the whole
# rustc process tree (linker included) is killed at the cap.
RUSTC_TIMEOUT_SECONDS = 300


class _CappedResult:
    __slots__ = ("stdout", "stderr", "returncode", "timed_out",
                 "overflow", "completed", "totals",
                 "limit_exceeded", "limits_applied")

    def __init__(self, stdout, stderr, returncode, timed_out,
                 overflow, completed, totals,
                 limit_exceeded=None, limits_applied=()):
        self.stdout = stdout          # retained bytes, <= cap
        self.stderr = stderr          # retained bytes, <= cap
        self.returncode = returncode
        self.timed_out = timed_out
        self.overflow = overflow      # stream names that exceeded
        self.completed = completed    # test marker indexes, in order
        self.totals = totals          # true byte counts per stream
        # Resource cap that stopped the child, if the parent
        # can name it: "work_dir" (monitored quota) or
        # "file_size" (SIGXFSZ).  Memory exhaustion surfaces
        # as the child's own allocation failure/abort.
        self.limit_exceeded = limit_exceeded
        # Names of the requested resource limits the platform
        # actually applied ("memory", "file_size", "cpu",
        # "work_dir"); the caller declares any requested limit
        # missing here instead of claiming it silently.
        self.limits_applied = tuple(limits_applied)


# POSIX resource-limit wrapper: a tiny Python shim that sets
# rlimits on itself and then execs the real child, so the
# limits are inherited by the child image.  This avoids
# preexec_fn, which is unsafe in a threaded parent.  The shim
# reports which limits it applied ("m"/"f"/"c") on an
# inherited pipe fd before exec, so a platform that refuses a
# limit (some POSIX systems do not enforce RLIMIT_AS) is
# declared by the caller, never silently claimed.
_RLIMIT_WRAPPER = (
    "import os, resource, sys\n"
    "memory, fsize, cpu = (int(sys.argv[1]), int(sys.argv[2]),"
    " int(sys.argv[3]))\n"
    "report_fd = int(sys.argv[4])\n"
    "applied = ''\n"
    "def cap(what, value, hard_extra=None):\n"
    "    soft, hard = resource.getrlimit(what)\n"
    "    new_soft = value if soft == resource.RLIM_INFINITY"
    " else min(soft, value)\n"
    "    if hard != resource.RLIM_INFINITY"
    " and new_soft > hard:\n"
    "        new_soft = hard\n"
    "    new_hard = hard\n"
    "    if hard_extra is not None:\n"
    "        want = new_soft + hard_extra\n"
    "        new_hard = want if hard == resource.RLIM_INFINITY"
    " else min(hard, want)\n"
    "    resource.setrlimit(what, (new_soft, new_hard))\n"
    "for letter, what, value, extra in (\n"
    "        ('m', resource.RLIMIT_AS, memory, None),\n"
    "        ('f', resource.RLIMIT_FSIZE, fsize, None),\n"
    "        ('c', resource.RLIMIT_CPU, cpu, 5)):\n"
    "    if value:\n"
    "        try:\n"
    "            cap(what, value, extra)\n"
    "            applied += letter\n"
    "        except (ValueError, OSError):\n"
    "            pass\n"
    "try:\n"
    "    cap(resource.RLIMIT_CORE, 0)\n"
    "except (ValueError, OSError):\n"
    "    pass\n"
    "try:\n"
    "    os.write(report_fd, applied.encode())\n"
    "except OSError:\n"
    "    pass\n"
    "os.close(report_fd)\n"
    "os.execv(sys.argv[5], sys.argv[5:])\n")


def _windows_job(proc, resource_limits):
    """Assign proc to a Job Object; return (job, applied).

    The job always carries KILL_ON_JOB_CLOSE so terminating
    or closing it kills the whole tree (rustc's linker
    included).  With resource_limits it also caps process and
    job memory, per-process and per-job user time, and the
    active process count at 1.  There is no per-file size
    limit in Job Objects: "file_size" is never in applied on
    Windows and the caller declares that.  Any failure
    returns (None, ()) and the caller falls back to killing
    the process alone, declaring the limits unapplied.
    """
    try:
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount",
                "WriteTransferCount", "OtherTransferCount")]

        class BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]

        class ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimit),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [
            wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
            wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE, wintypes.HANDLE]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None, ()
        try:
            info = ExtendedLimit()
            # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            flags = 0x2000
            applied = []
            limits = resource_limits or {}
            memory = limits.get("memory_bytes") or 0
            cpu = limits.get("cpu_seconds") or 0
            if memory:
                # PROCESS_MEMORY | JOB_MEMORY
                flags |= 0x100 | 0x200
                info.ProcessMemoryLimit = memory
                info.JobMemoryLimit = memory
                applied.append("memory")
            if cpu:
                # PROCESS_TIME | JOB_TIME, in 100 ns units
                flags |= 0x2 | 0x4
                info.BasicLimitInformation \
                    .PerProcessUserTimeLimit = cpu * 10_000_000
                info.BasicLimitInformation \
                    .PerJobUserTimeLimit = cpu * 10_000_000
                applied.append("cpu")
            if limits:
                # ACTIVE_PROCESS: the test runner spawns
                # nothing (the language has no spawn), so one
                # process is the whole allowance.
                flags |= 0x8
                info.BasicLimitInformation.ActiveProcessLimit = 1
            info.BasicLimitInformation.LimitFlags = flags
            # JobObjectExtendedLimitInformation = 9
            if not kernel32.SetInformationJobObject(
                    job, 9, ctypes.byref(info),
                    ctypes.sizeof(info)):
                raise OSError("SetInformationJobObject failed")
            if not kernel32.AssignProcessToJobObject(
                    job, proc._handle):
                raise OSError("AssignProcessToJobObject failed")
            return job, tuple(applied)
        except Exception:
            kernel32.CloseHandle(job)
            return None, ()
    except Exception:
        return None, ()


def _dir_size_capped(root, cap):
    """Total regular-file bytes under root, stopping past cap.

    Symlinks are not followed: a link planted in the work
    directory pointing outside it names bytes the quota does
    not own (per-file and wall limits still apply).  Races
    with the child creating/deleting files are ignored --
    this is a quota monitor, not an audit."""
    total = 0
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(
                        follow_symlinks=False).st_size
                    if total > cap:
                        return total
            except OSError:
                continue
    return total


def _run_capped(argv, cwd=None, stdin=None, timeout=None,
                output_limit=TEST_RUNNER_OUTPUT_LIMIT_BYTES,
                marker_prefix=None, resource_limits=None):
    """Run a child, streaming both pipes with a hard output cap.

    Parent memory stays bounded by the cap per stream however much
    the child prints: reader threads retain only the first
    ``output_limit`` bytes of each stream and discard the rest,
    and the child is killed the moment either stream exceeds the
    cap (or the timeout expires).  Test completion markers are
    counted incrementally from the stdout stream as it flows --
    across chunk boundaries, and only when the full
    ``<prefix><index>\\n`` has arrived -- so the completed count
    stays exact even when the retained output is truncated.
    Threads (not selectors) keep this working on Windows pipes.

    The child runs in its own process group (POSIX) / Job
    Object (Windows) and is killed as a whole tree, so a
    grandchild (rustc's linker) cannot outlive a timeout.
    ``resource_limits`` optionally caps the child itself:
    ``memory_bytes``, ``file_size_bytes`` and ``cpu_seconds``
    via rlimits (POSIX, through an exec shim) or a Job Object
    (Windows; no per-file size limit exists there), plus
    ``work_dir_bytes``, a parent-monitored quota on the
    child's working directory.  Which limits the platform
    actually applied is reported in the result.
    """
    limits = resource_limits or {}
    applied = []
    report_read = None
    popen_argv = list(argv)
    popen_kwargs = {}
    if limits and os.name == "posix" and sys.executable:
        report_read, report_write = os.pipe()
        popen_argv = [
            sys.executable, "-c", _RLIMIT_WRAPPER,
            str(int(limits.get("memory_bytes") or 0)),
            str(int(limits.get("file_size_bytes") or 0)),
            str(int(limits.get("cpu_seconds") or 0)),
            str(report_write)] + popen_argv
        popen_kwargs["pass_fds"] = (report_write,)
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
    elif sys.platform == "win32":
        # CREATE_NEW_PROCESS_GROUP
        popen_kwargs["creationflags"] = 0x00000200
    try:
        proc = subprocess.Popen(popen_argv, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, stdin=stdin,
                                cwd=cwd, **popen_kwargs)
    except BaseException:
        if report_read is not None:
            os.close(report_read)
        raise
    finally:
        if report_read is not None:
            os.close(report_write)
    job = None
    if sys.platform == "win32":
        job, job_applied = _windows_job(proc, limits)
        applied.extend(job_applied)
    if report_read is not None:
        # The shim reports before exec and closes its end, so
        # this read ends as soon as the real child starts;
        # bound the wait anyway so a stuck shim cannot hang
        # the parent past the child's own timeout handling.
        import select
        letters = b""
        try:
            while True:
                ready, _, _ = select.select(
                    [report_read], [], [], 5)
                if not ready:
                    break
                chunk = os.read(report_read, 16)
                if not chunk:
                    break
                letters += chunk
        except OSError:
            pass
        finally:
            os.close(report_read)
        for letter, name in ((b"m", "memory"),
                             (b"f", "file_size"),
                             (b"c", "cpu")):
            if letter in letters:
                applied.append(name)
    work_dir_limit = limits.get("work_dir_bytes") or 0
    if work_dir_limit and cwd:
        applied.append("work_dir")

    def kill_tree():
        if job is not None:
            try:
                import ctypes
                ctypes.WinDLL(
                    "kernel32",
                    use_last_error=True).TerminateJobObject(job, 1)
                return
            except Exception:
                pass
        if os.name == "posix":
            try:
                os.killpg(proc.pid, 9)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            proc.kill()
        except OSError:
            pass

    retained = {"stdout": bytearray(), "stderr": bytearray()}
    totals = {"stdout": 0, "stderr": 0}
    overflow = []
    overflow_event = threading.Event()
    completed = []
    marker = marker_prefix.encode("utf-8") if marker_prefix else None
    pending = bytearray()   # un-scanned stdout tail (marker search)

    def feed_markers(chunk):
        pending.extend(chunk)
        while True:
            idx = pending.find(marker)
            if idx < 0:
                # Keep only a tail that could be a split prefix.
                keep = len(marker) - 1
                if len(pending) > keep:
                    del pending[:len(pending) - keep]
                return
            rest = pending[idx + len(marker):]
            i = 0
            while i < len(rest) and 48 <= rest[i] <= 57:
                i += 1
            if i == len(rest) and i <= 20:
                # Digits (or the newline) may continue in the
                # next chunk; wait for it before counting.
                del pending[:idx]
                return
            # The line may end "\r\n": a child writing the
            # marker in text mode on Windows has its "\n"
            # translated to "\r\n" by the CRT (the generated
            # Rust runner writes "\n" only, but the counter
            # must not depend on that -- Windows CI run
            # 52554925125 counted [] for a marker that arrived
            # as "...12\r\n").  A trailing "\r" at the chunk
            # end may be half of a split "\r\n"; wait for the
            # next chunk instead of dropping the marker.
            if 0 < i <= 20 and rest[i:] == b"\r":
                del pending[:idx]
                return
            if 0 < i <= 20 and rest[i:i + 1] == b"\n":
                completed.append(int(bytes(rest[:i])))
                del pending[:idx + len(marker) + i + 1]
                continue
            if 0 < i <= 20 and rest[i:i + 2] == b"\r\n":
                completed.append(int(bytes(rest[:i])))
                del pending[:idx + len(marker) + i + 2]
                continue
            # Not a complete marker; drop through the prefix.
            del pending[:idx + len(marker)]

    def reader(name, stream):
        try:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    break
                totals[name] += len(chunk)
                room = output_limit - len(retained[name])
                if room > 0:
                    retained[name].extend(chunk[:room])
                if totals[name] > output_limit \
                        and name not in overflow:
                    overflow.append(name)
                    overflow_event.set()
                if marker is not None and name == "stdout":
                    feed_markers(chunk)
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    threads = [threading.Thread(target=reader, args=(name, stream),
                                 daemon=True)
               for name, stream in (("stdout", proc.stdout),
                                    ("stderr", proc.stderr))]
    for thread in threads:
        thread.start()
    deadline = None if timeout is None \
        else time.monotonic() + timeout
    timed_out = False
    limit_exceeded = None
    next_scan = time.monotonic() + 0.2
    while proc.poll() is None:
        if overflow_event.is_set():
            kill_tree()
            break
        if deadline is not None and time.monotonic() >= deadline:
            timed_out = True
            kill_tree()
            break
        if work_dir_limit and cwd \
                and time.monotonic() >= next_scan:
            next_scan = time.monotonic() + 0.2
            if _dir_size_capped(cwd, work_dir_limit) \
                    > work_dir_limit:
                limit_exceeded = "work_dir"
                kill_tree()
                break
        overflow_event.wait(0.01)
    returncode = proc.wait()
    if job is not None:
        try:
            import ctypes
            ctypes.WinDLL("kernel32",
                          use_last_error=True).CloseHandle(job)
        except Exception:
            pass
    for thread in threads:
        thread.join(timeout=10)
    if limits and returncode is not None and returncode < 0:
        # Name the cap that killed the child where the signal
        # says so: SIGXFSZ is the per-file size cap, SIGXCPU
        # the CPU cap (reported as the timeout it enforces).
        import signal as _signal
        if returncode == -getattr(_signal, "SIGXFSZ", -25):
            limit_exceeded = limit_exceeded or "file_size"
        elif returncode == -getattr(_signal, "SIGXCPU", -24):
            timed_out = True
    return _CappedResult(bytes(retained["stdout"]),
                         bytes(retained["stderr"]), returncode,
                         timed_out, tuple(overflow),
                         list(completed), dict(totals),
                         limit_exceeded=limit_exceeded,
                         limits_applied=tuple(applied))


def _linker_companion_paths(rustc_output):
    """Files a linker may drop next to the binary it writes.

    rustc's own output is one file, but the linker behind it
    is not: on Windows the MSVC/LLD linker writes a .pdb
    beside the .exe even with debuginfo=0 (rustc passes
    /DEBUG; Windows CI run 52568373294 left
    .onx-out-<tmp>.pdb in the project after a refused
    build), and may add .exp/.lib/.ilk/.iobj/.ipdb; a
    manifest step may leave .manifest, macOS a .dSYM
    directory, split DWARF a .dwp.  Companions are named from
    the output stem (.exe stripped), except .manifest/.dSYM
    which append to the full output name; both spellings are
    listed.  The ONYX product is the single binary, so the
    linker never writes beside the destination at all:
    rustc_build links inside a private temporary directory
    and installs only the binary, so a companion already
    sitting beside the destination (a user's own .pdb, or a
    planted/corrupt one -- an invalid pre-existing .pdb is
    exactly what made the Windows linker fail LNK1201 in CI
    run 52572246687) can neither break the build nor be
    overwritten by it.  This list is for removing the
    companions from that private directory, and for
    cmd_build's sweep of anything planted beside its temp
    output while a build runs.
    """
    stem = rustc_output[:-4] \
        if rustc_output.lower().endswith(".exe") else rustc_output
    paths = [stem + ext for ext in
             (".pdb", ".exp", ".lib", ".ilk", ".iobj", ".ipdb",
              ".dwp", ".manifest")]
    paths += [rustc_output + ".manifest",
              rustc_output + ".dSYM", stem + ".dSYM"]
    seen = set()
    unique = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def _path_state(path):
    """lstat fingerprint of path, or None if it is absent.

    Identity plus size and mtime: enough to tell a file this
    build created or overwrote from one that was already
    there and untouched, without hashing a user's .pdb on
    every build."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
            stat.S_ISDIR(st.st_mode), stat.S_ISLNK(st.st_mode))


def _snapshot_paths(paths):
    return {path: _path_state(path) for path in paths}


def _remove_created_or_changed(snapshot):
    """Remove each snapshotted path the build created/changed.

    A path that existed before and is byte-for-byte the same
    file (same fingerprint) is the user's and stays; a path
    created during the build, or overwritten by it (its old
    content is already gone), is removed.  A pre-existing
    directory is never removed recursively -- only a
    directory the build itself created (a fresh .dSYM) is.
    Best effort per path: one stubborn leftover must not
    mask the build's real verdict or stop the rest of the
    cleanup."""
    for path, before in snapshot.items():
        now = _path_state(path)
        if now is None or now == before:
            continue
        is_dir, is_link = now[4], now[5]
        if is_dir and not is_link and before is not None \
                and before[4] and not before[5]:
            continue  # the user's directory; never rmtree it
        try:
            if is_dir and not is_link:
                shutil.rmtree(path)
            else:
                os.unlink(path)
        except OSError:
            pass


def _install_built_binary(built, output_path):
    """Install the linked binary at output_path, and only it.

    The copy goes through a staging temp in the destination
    directory, so the final os.replace is same-filesystem
    (atomic) even though the linker ran in a private temp
    directory that may be on another volume, and a failed
    copy leaves any previous output byte-for-byte intact.
    The staging temp is removed by identity on every failure
    path.  The destination is re-checked immediately before
    the replace: a directory/FIFO/device planted there while
    rustc ran is refused, never replaced or written through;
    a symlink to a regular file is replaced as a link, its
    target untouched (the same rule cmd_build documents for
    the final output).  The built file's permission bits
    (the executable bit above all) are carried over, since
    mkstemp creates the staging file 0600."""
    dest_dir = os.path.dirname(os.path.abspath(output_path))
    try:
        fd, staging = tempfile.mkstemp(prefix=".onx-install-",
                                       dir=dest_dir)
    except OSError as e:
        raise OnyxError(
            f"could not write the binary to "
            f"{_path_slot(output_path)}: "
            f"{e.strerror or 'I/O error'} "
            f"/ تعذّرت كتابة الملف التنفيذي في "
            f"{_path_slot(output_path)}",
            scrub_paths=[output_path])
    staging_stat = os.fstat(fd)
    staging_identity = (staging_stat.st_dev, staging_stat.st_ino)
    try:
        with os.fdopen(fd, "wb") as dst, \
                open(built, "rb") as src:
            shutil.copyfileobj(src, dst)
        os.chmod(staging,
                 stat.S_IMODE(os.stat(built).st_mode))
        if os.path.lexists(output_path) \
                and not _is_regular_file(output_path):
            raise OnyxError(
                f"output path {_path_slot(output_path)} is not "
                f"a regular file; refusing to write the binary "
                f"there / مسار المخرجات "
                f"{_path_slot(output_path)} ليس ملفًا "
                f"عاديًا؛ لن نكتب الملف التنفيذي هناك",
                scrub_paths=[output_path])
        os.replace(staging, output_path)
    except OnyxError:
        _unlink_if_identity(staging, staging_identity)
        raise
    except OSError as e:
        _unlink_if_identity(staging, staging_identity)
        raise OnyxError(
            f"could not write the binary to "
            f"{_path_slot(output_path)}: "
            f"{e.strerror or 'I/O error'} "
            f"/ تعذّرت كتابة الملف التنفيذي في "
            f"{_path_slot(output_path)}",
            scrub_paths=[output_path])


def rustc_build(rust_source, output_path, overflow_checks=True,
                timeout=None):
    if os.path.lexists(output_path) \
            and not _is_regular_file(output_path):
        raise OnyxError(
            f"output path {_path_slot(output_path)} is not a "
            f"regular file; refusing to write the binary there "
            f"/ مسار المخرجات {_path_slot(output_path)} ليس "
            f"ملفًا عاديًا؛ لن نكتب الملف التنفيذي هناك",
            scrub_paths=[output_path])
    rustc = find_rustc()
    with tempfile.TemporaryDirectory(prefix="onyx-build-") as tmp:
        src = os.path.join(tmp, "main.rs")
        with open(src, "w", encoding="utf-8") as f:
            f.write(rust_source)
        # Link inside the private build directory, never
        # beside the destination.  The linker writes its
        # companions (.pdb on Windows even with debuginfo=0,
        # .exp/.lib/.ilk/...; see _linker_companion_paths)
        # beside whatever -o names, and it also *reads* a
        # pre-existing .pdb there: an invalid one -- a user's
        # own file, a leftover, a planted file -- fails the
        # whole build (LNK1201, Windows CI run 52572246687)
        # or is overwritten by the linker.  With -o in here,
        # companions are created and removed in here on
        # success, refusal, and failure alike, the destination
        # directory gains only the installed binary, and
        # nothing already beside the destination is read,
        # overwritten, or deleted by the build.  The previous
        # output is likewise untouched until the new binary
        # is fully linked and staged (see
        # _install_built_binary).
        built = os.path.join(
            tmp, "onyx-build-output.exe"
            if sys.platform == "win32" else "onyx-build-output")
        cmd = [rustc, "--edition", "2021", "-O",
               "-C", f"overflow-checks={'on' if overflow_checks else 'off'}",
               "-C", "debuginfo=0", "-C", "strip=symbols", src, "-o", built]
        companions = _snapshot_paths(
            _linker_companion_paths(built))
        try:
            # Capped like the test runner: rustc diagnostics
            # for a huge generated file must not inflate the
            # parent either, and a rustc that spins on a
            # pathological generated file is stopped at the
            # declared timeout (whole tree, linker included)
            # instead of hanging the build forever (F3).
            limit = RUSTC_TIMEOUT_SECONDS if timeout is None \
                else timeout
            proc = _run_capped(cmd, timeout=limit,
                               output_limit=RUSTC_OUTPUT_LIMIT_BYTES)
            stderr = proc.stderr.decode("utf-8", errors="replace")
            if proc.timed_out:
                raise OnyxError(
                    f"rustc timed out after {limit} seconds and "
                    "was stopped (the declared rustc limit; "
                    "inspect the generated code with emit-rust "
                    "or split the program into modules); first "
                    "output:\n" + stderr.strip())
            if proc.overflow:
                raise OnyxError(
                    "rustc produced more than "
                    f"{RUSTC_OUTPUT_LIMIT_BYTES} bytes of output and "
                    "was stopped (this is a compiler bug; inspect "
                    "with emit-rust); first output:\n"
                    + stderr.strip())
            if proc.returncode != 0:
                raise OnyxError("rustc rejected the generated code (this is a compiler "
                                "bug or an unsupported pattern that slipped through; "
                                "inspect with emit-rust):\n" + stderr.strip())
            if not _is_regular_file(built):
                raise OnyxError(
                    "rustc reported success but produced no "
                    "binary (this is a compiler bug; inspect "
                    "with emit-rust)")
            _install_built_binary(built, output_path)
        finally:
            # Companions and the linked binary itself are
            # build junk in the private directory; remove
            # them explicitly (best effort) so the directory
            # cleanup that follows has nothing of the
            # linker's left to trip over.
            _remove_created_or_changed(companions)
            _remove_created_or_changed({built: None})


# Total wall-clock budget for one embedded-test run.  A hanging
# test (infinite loop, waiting on input) must fail the build
# explicitly instead of hanging it forever; stdin is /dev/null
# for the same reason.  Generous for unit tests on a slow CI
# machine; the limit is declared in SPEC.md.
TEST_RUNNER_TIMEOUT_SECONDS = 120


def run_embedded_tests(compiler, source, quiet=False, source_path=None,
                       timeout=None):
    """Mandatory: returns True on pass. Prints test output either way.

    The runner prints a completion marker (per-run random token)
    after each test returns; this parent counts them and passes
    only when every declared test completed AND the runner
    exited 0.  Any early end -- exit() with any code reached
    through shared program code, a crash, a signal, a hang --
    leaves markers missing and fails the build explicitly: no
    successful build with tests that did not all run.  Tests run
    in an empty temporary working directory (relative file
    writes land there and are discarded).  Output is streamed
    under a declared per-stream cap
    (TEST_RUNNER_OUTPUT_LIMIT_BYTES): a test printing without
    bound is killed at the cap and fails explicitly with the
    completed count, instead of inflating the compiler parent's
    memory until the timeout.  The source file plus every
    imported module are snapshotted before the run (bytes at
    the realpath plus the link state of every named path they
    were reached through) and restored afterwards if anything
    rewrote them (an absolute-path write_file from a test
    included) -- an original symlink stays a symlink, only a
    link planted or retargeted during the run is undone, and
    "restored" is claimed only after re-verification.  A
    FIFO/socket/device swapped in for a source/module (or
    its link/parent) is unlinked and restored as a regular
    file, never opened blocking; one already there at
    snapshot time is stale and left untouched.  The
    build fails explicitly either way: no artifact that no
    longer matches the disk, and no destroyed module.  This
    is build safety, not a sandbox -- the test is the user's
    code with the user's permissions (see SPEC.md): building
    a file executes its embedded tests, so an untrusted .onx
    file must be inspected with check/emit-rust (which never
    execute) before build/run/test/emit-ui.  The runner is
    resource-capped (memory, per-file size, work-directory
    total, CPU -- see TEST_RUNNER_*_LIMIT_BYTES; any cap the
    platform cannot apply is declared in a warning), but a
    cap is not isolation.
    """
    if not compiler.test_names:
        print("warning: no embedded tests in this file "
              '(add  test "name":  blocks; see SPEC.md)', file=sys.stderr)
        _record_diagnostic(diagnostics.make_diagnostic(
            "no embedded tests in this file", code="ONX-W8001",
            file=source_path,
            data={"file": source_path} if source_path else None))
        return True
    declared = len(compiler.test_names)
    token = secrets.token_hex(16)
    marker_prefix = f"__ONYX_TEST_DONE__ {token} "
    # Reuse this build's compiler: re-compiling the source would
    # re-run contract verification (and its total time budget)
    # a second time for the same build.  Tests always run safe,
    # so generate with overflow checks on whatever the build mode.
    saved = compiler.overflow_checks
    compiler.overflow_checks = True
    try:
        rust = compiler.generate(include_tests=True, test_token=token)
    finally:
        compiler.overflow_checks = saved
    _assert_no_unsafe(rust)
    limit = TEST_RUNNER_TIMEOUT_SECONDS if timeout is None else timeout
    result = None
    snapshot = []
    stale = []
    with tempfile.TemporaryDirectory(prefix="onyx-tests-") as tmp, \
            tempfile.TemporaryDirectory(prefix="onyx-test-work-") as work:
        exe = os.path.join(tmp, "onyx-tests.exe" if sys.platform == "win32" else "onyx-tests")
        rustc_build(rust, exe, overflow_checks=True)  # tests always run safe
        # Snapshot the exact bytes of the source and every
        # imported module immediately before the tests run.
        # If a file already differs from what was compiled
        # (edited since), fail before running anything and do
        # not touch it -- that newer content is the user's.
        snapshot, stale = _snapshot_sources(compiler, source,
                                            source_path)
        if not stale:
            result = _run_capped(
                [exe], cwd=work, stdin=subprocess.DEVNULL,
                timeout=limit,
                output_limit=TEST_RUNNER_OUTPUT_LIMIT_BYTES,
                marker_prefix=marker_prefix,
                resource_limits={
                    "memory_bytes":
                        TEST_RUNNER_MEMORY_LIMIT_BYTES,
                    "file_size_bytes":
                        TEST_RUNNER_FILE_SIZE_LIMIT_BYTES,
                    "cpu_seconds":
                        max(1, int(limit) + (1 if limit % 1
                                             else 0)),
                    "work_dir_bytes":
                        TEST_RUNNER_WORK_DIR_LIMIT_BYTES})
    if stale:
        _report_error(
            "error: embedded tests FAILED — the source changed "
            "after it was compiled ("
            + ", ".join(_path_slot(p) for p in stale)
            + "); build aborted, no binary produced. Build "
            "again from the source now on disk",
            code="ONX-E7201", file=source_path,
            data={"file": source_path} if source_path else None,
            scrub_paths=list(stale))
        return False
    # Restore before reporting anything: a test that rewrote
    # the source or a module by absolute path must not leave
    # it destroyed, whatever the test outcome was.
    changed, restored, restore_failed = \
        _restore_snapshot(snapshot)
    timed_out = result.timed_out
    returncode = result.returncode
    completed = result.completed
    stdout = result.stdout.decode("utf-8", errors="replace")
    stderr = result.stderr.decode("utf-8", errors="replace")
    visible = []
    for line in stdout.splitlines(keepends=True):
        # Substring, not whole-line: a test that printed a
        # partial line (no newline) must not merge with and
        # hide the marker.  The token is the secret, not the
        # line shape.  (Counting itself happened incrementally
        # in _run_capped; this only strips markers for display.
        # A marker truncated by the output cap has no complete
        # index line and stays visible as flood output.)
        idx = line.find(marker_prefix)
        rest = line[idx + len(marker_prefix):].strip() \
            if idx >= 0 else ""
        if idx >= 0 and rest.isdigit():
            if line[:idx].strip():
                visible.append(line[:idx])
        else:
            visible.append(line)
    limit_exceeded = getattr(result, "limit_exceeded", None)
    # Declare any requested resource cap this platform did
    # not apply (e.g. the per-file size cap on Windows, where
    # Job Objects have no such limit) instead of claiming it.
    unapplied = [name for name in
                 ("memory", "file_size", "cpu", "work_dir")
                 if name not in
                 getattr(result, "limits_applied", ())]
    if unapplied:
        print("warning: test-runner resource limit(s) not "
              "applied on this platform: "
              + ", ".join(unapplied)
              + " (the output cap and timeout still apply)",
              file=sys.stderr)
    passed = (not timed_out and not result.overflow
              and not limit_exceeded
              and returncode == 0
              and completed == list(range(declared))
              and not changed)
    if result.overflow:
        # Show the head of the flood, not the whole retained
        # cap, in the build log.
        shown = "".join(visible)
        if len(shown) > 65536:
            shown = shown[:65536] + \
                "\n[test output truncated at the declared cap]\n"
        visible = [shown]
        if len(stderr) > 65536:
            stderr = stderr[:65536] + \
                "\n[test stderr truncated at the declared cap]\n"
    if not quiet or not passed:
        # In --format json mode stdout carries only the envelope;
        # human/test output goes to stderr.
        _out = sys.stderr if _diag_sink is not None else sys.stdout
        _out.write("".join(visible))
        _out.flush()
    sys.stderr.write(stderr)
    if not passed:
        done = len([i for i in completed if 0 <= i < declared])
        missing = [compiler.test_names[i][0]
                   for i in range(declared) if i not in completed]
        if result.overflow:
            streams = " and ".join(result.overflow)
            reason = (f"the test runner exceeded the declared "
                      f"{TEST_RUNNER_OUTPUT_LIMIT_BYTES}-byte "
                      f"{streams} output limit and was stopped "
                      f"(a test is printing without bound)")
        elif limit_exceeded == "work_dir":
            reason = (f"the test runner exceeded the declared "
                      f"{TEST_RUNNER_WORK_DIR_LIMIT_BYTES}-byte "
                      f"limit on its temporary working directory "
                      f"and was stopped (a test is writing "
                      f"without bound)")
        elif limit_exceeded == "file_size":
            reason = (f"the test runner exceeded the declared "
                      f"{TEST_RUNNER_FILE_SIZE_LIMIT_BYTES}-byte "
                      f"per-file size limit and was stopped "
                      f"(a test is writing a file without bound)")
        elif timed_out:
            reason = (f"the test runner timed out after {limit} "
                      f"seconds (a test is hanging)")
        elif returncode is not None and returncode < 0:
            reason = (f"the test runner was killed by signal "
                      f"{-returncode}")
        elif returncode != 0:
            reason = f"the test runner exited with code {returncode}"
        else:
            reason = ("the test runner exited 0 before every test "
                      "completed (an exit() through shared program "
                      "code ends the runner early)")
        detail = (f"only {done} of {declared} declared test(s) "
                  f"completed")
        if missing:
            detail += ('; first test that did not complete: '
                       + diagnostics.quote_literal(missing[0]))
        if changed:
            # Source integrity: the artifact is written after
            # the tests from the already-generated code, so a
            # test overwriting the output path cannot corrupt
            # it -- but a test (or an editor) rewriting the
            # source or an imported module during the run would
            # leave an artifact that no longer matches the
            # source on disk, and a destroyed module.  The
            # snapshot was restored above; fail explicitly.
            detail += ("; the source changed while the tests "
                       "were running ("
                       + ", ".join(_path_slot(p)
                                   for p in changed) + ")")
            # "Restored" is claimed only for entries the
            # restore re-verified against the snapshot
            # (bytes + link states + identity); anything
            # else is named as not restored, never folded
            # into a blanket success claim.
            if restored and not restore_failed:
                detail += (" and was restored to its pre-test "
                           "content")
            elif restore_failed and not restored:
                detail += (" and could not be restored ("
                           + ", ".join(_path_slot(p) for p
                                       in restore_failed) + ")")
            else:
                detail += ("; restored to pre-test content: "
                           + ", ".join(_path_slot(p)
                                       for p in restored)
                           + "; could not be fully restored: "
                           + ", ".join(_path_slot(p) for p
                                       in restore_failed))
            detail += ("; tests must not rewrite their own "
                       "source")
            if completed == list(range(declared)) \
                    and returncode == 0 and not timed_out \
                    and not result.overflow:
                reason = "every test completed, but the source " \
                         "was rewritten during the run"
        _report_error(
            f"error: embedded tests FAILED — {reason}; {detail}. "
            f"Build aborted, no binary produced; every declared "
            f"test must run and pass",
            code="ONX-E7201", file=source_path,
            data={"file": source_path} if source_path else None,
            scrub_paths=(list(changed) + list(restored)
                         + list(restore_failed)))
        return False
    if not quiet:
        print(f"all {declared} embedded test(s) passed",
              file=sys.stderr if _diag_sink is not None else sys.stdout)
    return True


def _link_state(path):
    """('link', target) / ('plain',) / ('missing',) for one path.

    Junctions count as links where the platform reports them:
    realpath resolves them, so a junction retargeted during the
    test run is the same tamper as a retargeted symlink.
    """
    is_junction = getattr(os.path, "isjunction", None)
    if os.path.islink(path) or (is_junction is not None
                                and is_junction(path)):
        try:
            return ("link", os.readlink(path))
        except OSError:
            return ("link", None)
    if os.path.lexists(path):
        return ("plain",)
    return ("missing",)


def _link_states_equal(a, b):
    """Link states equal up to Windows extended-length spelling.

    The recorded target is kept raw (recreating a link uses
    exactly what was there), but ``\\\\?\\C:\\x`` and
    ``C:\\x`` as targets name the same file, so a state
    read back in the other spelling is not tampering.
    A genuinely retargeted link still differs.
    """
    if a[0] != b[0]:
        return False
    if a[0] != "link":
        return True
    if a[1] is None or b[1] is None:
        return a[1] is b[1]
    return _path_key(a[1]) == _path_key(b[1])


def _path_components(path):
    """[(prefix, link_state, is_dir)] for each component.

    The root/drive is skipped (it cannot be a planted link in
    any way a restore could undo).  is_dir follows links: it
    says what the component pointed at when recorded, which is
    what recreating a link needs on Windows
    (target_is_directory).
    """
    absolute = os.path.abspath(path)
    drive, rest = os.path.splitdrive(absolute)
    parts = [p for p in rest.split(os.sep) if p not in ("", ".")]
    components = []
    prefix = drive + os.sep
    for part in parts:
        prefix = os.path.join(prefix, part)
        components.append((prefix, _link_state(prefix),
                           os.path.isdir(prefix)))
    return components


def _snapshot_sources(compiler, source, source_path):
    """Snapshot the source + every imported module before tests.

    Returns (snapshot, stale).  Each entry is keyed by the
    file's realpath -- the source exactly like imported modules
    (which _resolve_module already realpaths) -- and records
    the exact bytes there plus, for every named path the file
    was reached through (the source path as given, each module
    candidate before realpath), the link state of every path
    component at snapshot time.  That distinction is the whole
    point: building through a symlink (file or parent dir) and
    a test rewriting the real file by absolute path used to
    "restore" by unlinking the user's original symlink and
    writing a regular file in its place, leaving the real
    source destroyed as junk behind a "restored" message.
    Now the real target is restored byte-for-byte, an original
    link stays a link, and only a link planted or retargeted
    during the run is unlinked/recreated.  A hardlinked file
    (nlink > 1) also records its inode: writing the bytes back
    into the same inode restores every alias, while a replaced
    inode cannot be relinked and is reported as not restored
    instead of silently diverging from its aliases.

    stale lists files whose current content no longer matches
    what was compiled (edited between compile and test run).
    A stale file is never restored over -- its newer content
    is the user's -- the build fails before the tests run.
    """
    # (display path, named path, expected check) per logical
    # file; entries merge when two named paths are one real
    # file (source also imported, module reached two ways).
    logical = []
    if source_path is not None:
        logical.append((source_path, source_path,
                        ("source", source)))
    for real, digest in compiler._module_files.items():
        named_paths = compiler._module_named_paths.get(real) \
            or [real]
        for named in named_paths:
            logical.append((real, named, ("module", digest)))
    entries = {}
    order = []
    for display, named, check in logical:
        real = os.path.realpath(named)
        key = _path_key(real)
        entry = entries.get(key)
        if entry is None:
            entry = {"display": _canonical_path(display),
                     "real": real,
                     "named": [], "checks": []}
            entries[key] = entry
            order.append(entry)
        if check[0] == "source":
            entry["display"] = _canonical_path(display)
        if check not in entry["checks"]:
            entry["checks"].append(check)
        absolute = os.path.abspath(named)
        if all(_path_key(n["path"]) != _path_key(absolute)
               for n in entry["named"]):
            entry["named"].append(
                {"path": absolute,
                 "components": _path_components(absolute)})
    stale = []
    for entry in order:
        real = entry["real"]
        entry["real_components"] = _path_components(real)
        # Non-blocking regular-file read: a source/module
        # swapped for a FIFO between compile and snapshot is
        # stale (explicit failure, untouched), never a hang
        # on opening the pipe.
        raw = _read_regular_bytes(real)
        entry["data"] = raw
        try:
            st = os.stat(real)
            entry["inode"] = (st.st_dev, st.st_ino)
            entry["nlink"] = st.st_nlink
            entry["mode"] = st.st_mode
        except OSError:
            entry["inode"] = (0, 0)
            entry["nlink"] = 1
            entry["mode"] = None
        try:
            normalized = raw.decode("utf-8") \
                .replace("\r\n", "\n").replace("\r", "\n")
        except (AttributeError, UnicodeDecodeError):
            normalized = None
        for kind, expected in entry["checks"]:
            if kind == "source":
                matches = normalized == expected
            else:
                matches = normalized is not None and \
                    hashlib.sha256(
                        normalized.encode("utf-8")).hexdigest() \
                    == expected
            if not matches:
                if entry["display"] not in stale:
                    stale.append(entry["display"])
                break
    return order, stale


def _components_match(components):
    return all(_link_states_equal(_link_state(prefix), state)
               for prefix, state, _is_dir in components)


def _snapshot_entry_intact(entry):
    """True when nothing about the entry changed since snapshot.

    Bytes at the real path, every recorded component link
    state (original links still links to the same target, no
    planted link where a plain file/dir was), every named path
    still resolving to the real file, and -- for a hardlinked
    file -- the same inode, so its aliases still share it.
    An identical rewrite (same bytes, same inode) is intact.
    """
    real = entry["real"]
    if _link_state(real)[0] != "plain" \
            or not _is_regular_file(real):
        return False
    if _read_regular_bytes(real) != entry["data"]:
        return False
    if entry["nlink"] > 1 and entry["inode"][1]:
        try:
            st = os.stat(real)
        except OSError:
            return False
        if (st.st_dev, st.st_ino) != entry["inode"]:
            return False
    if not _components_match(entry["real_components"]):
        return False
    for named in entry["named"]:
        if not _components_match(named["components"]):
            return False
        if _path_key(os.path.realpath(named["path"])) \
                != _path_key(real):
            return False
    return True


def _restore_component(prefix, recorded_state, recorded_is_dir,
                       is_final):
    """Undo one component's tamper; raise OSError if impossible.

    Only called when the current state differs from the
    recorded one, so an original link is never unlinked --
    only what was planted, retargeted, or replaced during the
    run.  A directory standing where a link/file was is
    removed only when empty (rmdir): restore never deletes
    contents it did not snapshot.
    """
    current = _link_state(prefix)
    if recorded_state[0] == "plain" and current[0] == "plain":
        # "Plain" alone does not say file vs directory vs
        # FIFO: a pipe planted where the file (or its parent
        # directory) was is tamper to undo by unlinking it --
        # never by opening it, which would block forever.
        if is_final:
            if os.path.isdir(prefix):
                os.rmdir(prefix)  # empty only; else OSError
            elif not _is_regular_file(prefix):
                os.unlink(prefix)
            # A regular file is left for the byte restore,
            # which preserves hardlink identity.
        elif not os.path.isdir(prefix):
            os.unlink(prefix)
            os.mkdir(prefix)
        return
    if _link_states_equal(current, recorded_state):
        return
    if recorded_state[0] == "link":
        if current[0] == "link":
            os.unlink(prefix)
        elif current[0] == "plain":
            if os.path.isdir(prefix):
                os.rmdir(prefix)
            else:
                os.unlink(prefix)
        os.symlink(recorded_state[1], prefix,
                   target_is_directory=recorded_is_dir)
    elif recorded_state[0] == "plain":
        if current[0] == "link":
            os.unlink(prefix)
            if not is_final:
                os.mkdir(prefix)
            # A final plain file is recreated by the byte
            # restore at the real path (same directory entry).
        elif current[0] == "missing":
            if not is_final:
                os.mkdir(prefix)
        elif not is_final and not os.path.isdir(prefix):
            # A regular file planted where a directory was.
            os.unlink(prefix)
            os.mkdir(prefix)
        elif is_final and os.path.isdir(prefix):
            # An (empty) directory planted where the file was;
            # a non-empty one raises and is left alone.
            os.rmdir(prefix)


def _restore_snapshot(snapshot):
    """Restore any snapshotted file that changed during tests.

    Returns (changed, restored, restore_failed) as display
    paths.  A file counts as restored only after re-verifying
    bytes, link states, resolution, and hardlink identity
    against the snapshot; anything else is restore_failed, so
    the caller never claims a restore that did not happen.
    Restore writes bytes only at the real path, only after
    its parent components match the snapshot (never through a
    planted directory link into someone else's directory),
    and unlinks a planted final link instead of writing
    through it into its target.
    """
    changed = []
    restored = []
    restore_failed = []
    for entry in snapshot:
        if entry["data"] is None:
            continue
        if _snapshot_entry_intact(entry):
            continue
        changed.append(entry["display"])

        def restore_parents(components):
            # Shallow to deep, stopping at the first component
            # that cannot be put back: descending further
            # would touch files under a directory that is not
            # the snapshot's.  A failure here does not stop
            # the independent byte restore below.
            for prefix, state, is_dir in components[:-1]:
                try:
                    _restore_component(prefix, state, is_dir,
                                       is_final=False)
                except OSError:
                    return False
                if not _link_states_equal(
                        _link_state(prefix), state):
                    return False
            return True

        try:
            # Named paths first: intermediate components, then
            # the final component only once its parents match
            # the snapshot again -- replacing a final component
            # under a still-retargeted directory would touch a
            # file in the wrong directory.
            for named in entry["named"]:
                components = named["components"]
                if restore_parents(components):
                    prefix, state, is_dir = components[-1]
                    try:
                        _restore_component(prefix, state, is_dir,
                                           is_final=True)
                    except OSError:
                        pass
            # The real path's own parents: undo a planted
            # directory link before writing anything there.
            # If they cannot be put back, write nothing --
            # writing through a planted directory link would
            # land in someone else's directory.
            if not restore_parents(entry["real_components"]):
                raise OSError(
                    "parent directory of " + entry["real"]
                    + " no longer matches the snapshot")
            real = entry["real"]
            if _link_state(real)[0] == "link":
                os.unlink(real)  # planted; never write through
            if os.path.isdir(real):
                os.rmdir(real)  # empty only; else OSError
            elif os.path.lexists(real) \
                    and not _is_regular_file(real):
                # FIFO/socket/device planted where the file
                # was: unlink it and recreate a regular file
                # below.  Opening it for writing would block
                # forever (or write into a pipe).
                os.unlink(real)
            current = _read_regular_bytes(real)
            if current != entry["data"]:
                try:
                    _write_restored_bytes(real, entry["data"])
                except OSError:
                    # A test may have made it read-only before
                    # junking it; put the recorded mode back
                    # and retry once.
                    if entry["mode"] is None:
                        raise
                    os.chmod(real, entry["mode"])
                    _write_restored_bytes(real, entry["data"])
            if entry["mode"] is not None:
                try:
                    os.chmod(real, entry["mode"])
                except OSError:
                    pass  # mode is not part of the verdict
        except OSError:
            pass  # verdict below is by re-verification
        if _snapshot_entry_intact(entry):
            restored.append(entry["display"])
        else:
            restore_failed.append(entry["display"])
    return changed, restored, restore_failed


def _same_path(a, b):
    """True when two paths name the same file.

    realpath resolves symlinks (the file itself and any parent
    directory), _path_key strips the Windows extended-length
    prefix realpath may return (an extended-length drive
    path is the plain drive path) and
    folds case where the platform does (HELPER.ONX is
    helper.onx on Windows, genuinely another file on POSIX),
    and samefile catches hardlinks, whose paths differ but
    whose inode is one.  A not-yet-existing output still
    compares by its resolved absolute path.
    """
    if _path_key(os.path.realpath(a)) == _path_key(os.path.realpath(b)):
        return True
    try:
        return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return False


def _source_identities(source_path, compiler):
    """{(st_dev, st_ino): (kind, display)} for source+modules.

    Captured before the tests and refreshed at write time:
    if a source/module file itself is moved onto the output
    path during the run, its path no longer resolves to it
    (the original path is missing), but its inode is still
    the file the build must not destroy."""
    identities = {}
    candidates = [("source", source_path)] + [
        ("module", path) for path in compiler._module_files]
    for kind, path in candidates:
        try:
            st = os.stat(path)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            identities[(st.st_dev, st.st_ino)] = (
                kind, _canonical_path(path))
    return identities


def _output_clash(output, source_path, compiler,
                  identities=None):
    """(kind, path) if writing output would destroy a source.

    The build output must never be the source file or any
    imported module -- local, transitive, or stdlib; all of
    them are in compiler._module_files.  Checked before any
    writing (before the embedded tests even run) and again
    at the actual write after the tests, for the native and
    the UI path alike, explicit -o and default output alike:
    an output directory redirected (symlink retargeted or
    planted) onto the source/module directory during the
    test run must be caught by the second check, with the
    realpath of that moment, not sail through on the first.
    Recorded source/module inodes are checked too, so a
    source/module moved onto the output path is caught even
    though its original path is then missing.
    """
    if _same_path(output, source_path):
        return ("source", _canonical_path(source_path))
    for module_path in compiler._module_files:
        if _same_path(output, module_path):
            return ("module", _canonical_path(module_path))
    if identities:
        try:
            st = os.stat(output)
        except OSError:
            st = None
        if st is not None:
            clash = identities.get((st.st_dev, st.st_ino))
            if clash is not None:
                return clash
    return None


def _output_write_error(output, source_path, compiler,
                        identities=None):
    """Explicit error if writing output now would destroy a
    source/module or write somewhere that is not a file, else
    None.  Evaluated before the tests and again immediately
    before the artifact is written (and before the final
    replace), so a directory symlink retargeted during the
    test run onto the project directory -- output basename
    matching the source/module -- is refused with nothing
    destroyed, in the native and UI paths alike.  An existing
    non-regular output (FIFO, device, directory) is refused
    rather than replaced or blocked on; a symlink output is
    replaced as a link (its target is never written through,
    and a link to the source/module is the clash above).
    Returns (text, scrub_paths): every path slot in the text
    is quoted (_path_slot) and marked, so a path containing
    " / " plus Arabic cannot truncate the bilingual message
    and the envelope still shows the display form."""
    clash = _output_clash(output, source_path, compiler,
                          identities)
    if clash is not None:
        kind, clash_path = clash
        what = "the source file" if kind == "source" \
            else "an imported module"
        return (f"error: output path {_path_slot(output)} is "
                f"{what} itself ({_path_slot(clash_path)}); "
                f"building would overwrite it — choose a "
                f"different -o path / مسار المخرجات هو "
                f"{'ملف المصدر' if kind == 'source' else 'وحدة مستوردة'} "
                f"نفسه والبناء هيمحوه؛ اختر مسار -o تاني",
                [output, clash_path])
    out_dir = os.path.dirname(os.path.abspath(output))
    if not os.path.isdir(out_dir):
        return (f"error: output directory does not exist "
                f"or is not a directory: "
                f"{_path_slot(out_dir)}; choose a different "
                f"-o path / مجلد المخرجات غير موجود: "
                f"{_path_slot(out_dir)}؛ اختر مسار -o تاني",
                [out_dir])
    if os.path.lexists(output) and not os.path.islink(output) \
            and not _is_regular_file(output):
        return (f"error: output path {_path_slot(output)} is "
                f"not a regular file; refusing to replace it — "
                f"choose a different -o path / مسار المخرجات "
                f"{_path_slot(output)} ليس ملفًا عاديًا؛ لن "
                f"نستبدله، اختر مسار -o تاني",
                [output])
    return None


def _unlink_if_identity(path, identity):
    """Unlink path only if it is still the file identity
    (st_dev, st_ino) recorded earlier: after a directory
    redirection the same path string may name an unrelated
    file in the new directory, which cleanup must not delete."""
    try:
        st = os.stat(path)
    except OSError:
        return
    if (st.st_dev, st.st_ino) == identity:
        try:
            os.unlink(path)
        except OSError:
            pass


def read_source(path):
    """Read a .onx source file as UTF-8, or reject it explicitly.

    Every command that reads source (build/run/test/emit-rust/
    emit-ui) goes through here, so a file saved in another encoding
    (e.g. latin-1) is one clear ONYX error with the line and column
    of the first undecodable byte and a fix -- never a raw Python
    UnicodeDecodeError with no position. The column counts
    characters, not bytes, from the start of the line (the one
    allowed BOM does not count, matching compiler columns), and
    CRLF/CR line endings are normalized exactly as text-mode
    reading did before.  Only a regular file is read: a FIFO,
    device, directory, or symlink to one is rejected
    explicitly before any open that could block forever
    waiting for a pipe writer (module files go through here
    too, and _resolve_module rejects a non-regular candidate
    before it can fall through to another module)."""
    def unreadable(error):
        # One cause per file: a directory check that reaches
        # this file through an import and as an entry (or a
        # walk error for the same broken link) reports it
        # once, whatever path spelling each route used.
        error._check_unreadable_cause = os.path.realpath(path)
        return error

    def cannot_read(detail):
        return unreadable(OnyxError(
            f"cannot read the source file "
            f"{_path_slot(path)}: {detail} / مش قادر يقرأ "
            f"ملف المصدر {_path_slot(path)}",
            fix_en="fix the file or containing-directory "
                   "permissions so onx can read it",
            fix_ar="صلّح صلاحيات الملف أو المجلد اللي فيه "
                   "عشان onx يقدر يقراه",
            code="ONX-E7001", file=path,
            data={"file": path}, scrub_paths=[path]))

    try:
        os.lstat(path)
    except PermissionError as e:
        # A parent directory without execute permission
        # (e.g. mode 444: listable, not traversable) makes
        # lexists/stat answer "not there"; the real cause is
        # permission, never "file not found".
        raise cannot_read(e.strerror or e)
    except OSError:
        pass
    if os.path.lexists(path) and not _is_regular_file(path):
        raise unreadable(OnyxError(
            f"the source file {_path_slot(path)} is not a "
            f"regular file (a FIFO, directory, device, or "
            f"broken link cannot be compiled)",
            fix_en="point onx at a regular .onx file",
            fix_ar="وجّه onx لملف .onx عادي", code="ONX-E7001",
            file=path, data={"file": path}, scrub_paths=[path]))

    def too_large():
        return unreadable(OnyxError(
            f"the source file {_path_slot(path)} is larger "
            f"than the declared {SOURCE_FILE_LIMIT_BYTES}-byte "
            f"(16 MiB) limit for one .onx source/module file; "
            f"refusing to read it into memory",
            fix_en="split the file into imported modules, each "
                   "under the 16 MiB limit",
            fix_ar="قسّم الملف لوحدات مستوردة، كل واحدة تحت "
                   "حد 16 MiB",
            code="ONX-E7001", file=path,
            data={"file": path}, scrub_paths=[path]))

    try:
        if os.path.getsize(path) > SOURCE_FILE_LIMIT_BYTES:
            raise too_large()
    except OSError:
        pass
    data = _read_regular_bytes(path)
    if data is None:
        # Missing (the common case) keeps the FileNotFound
        # the caller already reports.  A regular file that
        # exists but cannot be opened is an explicit read
        # error naming the real cause (permission denied),
        # never the false "not a regular file"; anything
        # else changed under us into a non-regular file.
        if not os.path.lexists(path):
            raise FileNotFoundError(2, "No such file or "
                                    "directory", path)
        try:
            if os.path.getsize(path) > SOURCE_FILE_LIMIT_BYTES:
                raise too_large()
        except OSError:
            pass
        if _is_regular_file(path):
            try:
                fd = os.open(path, os.O_RDONLY
                             | getattr(os, "O_NONBLOCK", 0)
                             | getattr(os, "O_BINARY", 0))
            except OSError as e:
                raise cannot_read(e.strerror or e)
            os.close(fd)
            # It opened: the first read raced a replacement.
            # Retry once; success falls through to decoding.
            data = _read_regular_bytes(path)
        if data is None:
            raise unreadable(OnyxError(
                f"the source file {_path_slot(path)} is not a "
                f"regular file (a FIFO, directory, device, or "
                f"broken link cannot be compiled)",
                fix_en="point onx at a regular .onx file",
                fix_ar="وجّه onx لملف .onx عادي",
                code="ONX-E7001", file=path,
                data={"file": path}, scrub_paths=[path]))
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError as e:
        # The bytes before the first bad byte decode cleanly; use
        # them to locate it. e.start is that byte's offset.
        prefix = data[:e.start].decode("utf-8", errors="replace")
        prefix = prefix.replace("\r\n", "\n").replace("\r", "\n")
        line = prefix.count("\n") + 1
        col = len(prefix.rsplit("\n", 1)[-1]) + 1
        if line == 1 and prefix.startswith("\ufeff"):
            col -= 1
        bad = data[e.start] if e.start < len(data) else 0
        raise OnyxError(
            f"the source file is not valid UTF-8: byte 0x{bad:02x} "
            "here cannot be decoded as UTF-8 (the file was probably "
            "saved in another encoding, e.g. latin-1)",
            line, col=col,
            fix_en="save the file as UTF-8 in your editor "
                   "(choose UTF-8 encoding) and build again",
            fix_ar="احفظ الملف بترميز UTF-8 من المحرر وابنِ تاني",
            code="ONX-E0004", file=path)
    return source.replace("\r\n", "\n").replace("\r", "\n")


def _print_contract_report(compiler, quiet=False, ui_product=False):
    if not quiet:
        _out = sys.stderr if _diag_sink is not None else sys.stdout
        for line in compiler.contract_report:
            print(line, file=_out)
        if ui_product:
            # The product is the HTML file, not generated Rust:
            # a Rust copy report would describe an artifact this
            # build did not produce.
            print("copies: not applicable to the HTML product "
                  "(no Rust copy report for a ui build)", file=_out)
        else:
            for line in compiler.copy_report():
                print(line, file=_out)


def _package_error_to_onyx(error):
    # The diagnostic is built with both message halves given
    # explicitly (packages.py constructs them bilingually), so
    # no text split guesses at the boundary.
    diag = diagnostics.make_diagnostic(
        error.message_en, code=error.code,
        fix_en=error.fix_en, fix_ar=error.fix_ar,
        file=error.file, data=error.data,
        message_en=error.message_en,
        message_ar=error.message_ar)
    return OnyxError(
        error.message_en + " / " + error.message_ar,
        fix_en=error.fix_en, fix_ar=error.fix_ar,
        diagnostic=diag)


def _installed_tree_project(entry_dir):
    """Project root if entry_dir is in its actual install tree.

    The shape is exactly ``<project>/.onx/packages/<pkg>/...``
    with an ``onx.toml`` at ``<project>`` -- judged on the
    real path, so a symlink into an install tree counts and a
    symlinked spelling out of one does not.  Any other
    ``.onx`` path component (a project that merely lives
    under a directory named ``.onx``, a ``.onx`` folder of
    some other tool) is not an install tree and must not
    bypass the verification gate.  The outermost match wins:
    a fake install tree nested inside a real one is judged by
    verifying the real project, which names the extra tree.
    """
    parts = os.path.realpath(entry_dir).split(os.sep)
    for i in range(len(parts) - 2):
        if parts[i] == ".onx" and parts[i + 1] == "packages" \
                and parts[i + 2]:
            project = os.sep.join(parts[:i]) or os.sep
            if os.path.lexists(os.path.join(project,
                                            "onx.toml")):
                return project
    return None


def _package_context(path):
    """Verified package context for the project beside path.

    No onx.toml beside the entry file means no packages and
    import resolution exactly as before.  With one, the lock
    and the installed tree are hash-verified here, before any
    compilation, so tampering fails with a package diagnostic
    instead of building against changed code.  A file inside
    an actual installed tree is judged by verifying that
    tree's project (and importing by its package's declared
    dependencies) -- never by skipping the gate; a file that
    merely sits under some ``.onx`` directory component gets
    the full gate for the project beside it.
    """
    entry_dir = os.path.dirname(os.path.abspath(path))
    project = _installed_tree_project(entry_dir)
    if project is not None:
        try:
            _manifest, context, _pkgs = \
                _packages.verify_installed(project, project)
        except _packages.PackageError as e:
            raise _package_error_to_onyx(e)
        return context
    if not os.path.lexists(os.path.join(entry_dir, "onx.toml")):
        return {}
    display_root = os.path.dirname(path) or "."
    try:
        _manifest, context, _pkgs = \
            _packages.verify_installed(entry_dir, display_root)
    except _packages.PackageError as e:
        raise _package_error_to_onyx(e)
    return context


def _pkg_check_fn(path, context, package_name):
    """Check one package file as an imported module.

    A synthetic importer imports the file by its module name,
    so the file is judged exactly as importing it judges it:
    top-level code (a print included), a ui block, a def main
    and a main.onx are refused, and its imports must be its
    own package's declared dependencies, its internal
    siblings, or the stdlib -- never a ghost package and
    never a stdlib shadow.  Checking the file as an entry
    instead would bless all of those.  Embedded tests are
    type-checked, not run: nothing in a package executes at
    lock/install, and a failing test is caught mandatorily at
    the first build/run/test importing the package (declared
    in --help).
    """
    stem = os.path.basename(path)[:-len(".onx")]
    checked = dict(context)
    checked["entry_allowed"] = {stem}
    checked["entry_name"] = package_name
    source = (f"import {stem}\n\n"
              "def main() -> None:\n"
              "    print(1)\n")
    compiler = Compiler(
        source, base_dir=os.path.dirname(os.path.abspath(path)),
        contract_budget=CHECK_CONTRACT_BUDGET_SECONDS,
        collect_errors=True, check_mode=True,
        package_modules=checked)
    try:
        compiler.validate()
    except OnyxError as e:
        compiler._collect_error(e)
    if compiler.collected_errors:
        raise compiler.collected_errors[0]
    counts = {"proven": 0, "unproven": 0, "broken": 0}
    for _key, status, _diag in \
            _check_contract_entries(compiler, path):
        if status in counts:
            counts[status] += 1
    return counts


def cmd_pkg(subcommand, root):
    """onx pkg lock|install|verify [dir] (5.4 preparation).

    Local path packages only, exact version pins, SHA-256
    lock; no network code runs and no package script is ever
    executed (see packages.py and --help).
    """
    replaced = []
    try:
        if subcommand == "lock":
            _manifest, pkgs, totals, replaced = \
                _packages.cmd_lock(root, root,
                                   check_fn=_pkg_check_fn)
            print(f"locked {len(pkgs)} package(s) in "
                  f"{_packages.escape_controls(os.path.join(root, 'onx.lock'))}")
        elif subcommand == "install":
            _manifest, pkgs, totals, replaced = \
                _packages.cmd_install(root, root,
                                      check_fn=_pkg_check_fn)
            print(f"installed {len(pkgs)} package(s) into "
                  f"{_packages.escape_controls(os.path.join(root, '.onx', 'packages'))}")
            if replaced:
                print("replaced previous installed package(s): "
                      + ", ".join(replaced))
        else:
            _manifest, pkgs, totals, replaced = \
                _packages.cmd_verify(root, root)
            print(f"packages ok: {len(pkgs)} locked and "
                  f"installed, hashes match onx.lock")
    except _packages.PackageError as e:
        error = _package_error_to_onyx(e)
        print(f"error: {error}", file=sys.stderr)
        _record_diagnostic(error.diagnostic)
        return 1
    except OnyxError as e:
        print(f"error: package check failed: {e}",
              file=sys.stderr)
        _record_diagnostic(e.diagnostic)
        return 1
    except (ValueError, RecursionError) as e:
        # Belt behind the explicit validations: a malformed
        # manifest/lock/path is a package diagnostic, never a
        # traceback.  The detail is the exception type only,
        # so a hostile value cannot inject terminal controls
        # or flood the message through str(e).
        _report_error(
            "error: package operation failed: malformed "
            f"package input ({type(e).__name__}); fix "
            "onx.toml/onx.lock or run onx pkg lock "
            "deliberately / عملية الحزم فشلت: مدخل حزم مشوّه؛ "
            "صلّح onx.toml/onx.lock أو شغّل onx pkg lock بقصد",
            code="ONX-E7401", file=root,
            data={"file": root}, scrub_paths=[root])
        return 1
    except OSError as e:
        _report_error(
            f"error: package operation failed: "
            f"{_packages.escape_controls(e.strerror or str(e))}: "
            f"{_path_slot(e.filename or root)}",
            code="ONX-E7401", file=e.filename or root,
            data={"file": e.filename or root},
            scrub_paths=[e.filename or root])
        return 1
    for pkg in pkgs:
        print(f"  {pkg['name']} {pkg['version']} "
              f"sha256:{pkg['digest'][:12]}")
    if totals is not None and _diag_sink is not None:
        _diag_sink["contracts"] = totals
    return 0


def cmd_build(path, output, overflow_checks=True, quiet=False,
              _source=None, _compiler=None):
    # The contract report is printed only after the build has
    # actually succeeded (generation, embedded tests, and the
    # binary/HTML write): a "proven" report must never precede a
    # later generation rejection or a failed build.
    source = _source if _source is not None else read_source(path)
    base_dir = os.path.dirname(os.path.abspath(path))
    if _compiler is not None:
        compiler = _compiler
        rust = compiler.generate(include_tests=False)
        _assert_no_unsafe(rust)
    else:
        rust, compiler = compile_source(
            source, include_tests=False,
            overflow_checks=overflow_checks, base_dir=base_dir,
            package_modules=_package_context(path))
    if compiler.ui is not None and not overflow_checks:
        # The generated JavaScript has no unchecked mode: its
        # integer arithmetic and contract checks always stay.
        # Accepting the flag would print a report claiming
        # checks are kept while silently changing nothing (or,
        # worse, removing a proven contract check the report
        # said was kept), so reject it explicitly for ui files.
        _report_error(
            "error: --unchecked-overflow is not valid for ui "
            "files: the generated JavaScript always keeps its "
            "overflow and contract checks; build without the flag",
            code="ONX-E6005", file=path)
        return 1
    if output is None:
        output = os.path.splitext(os.path.basename(path))[0]
        if compiler.ui is not None:
            output += ".html"
        elif sys.platform == "win32":
            output += ".exe"
    if _diag_sink is not None:
        _diag_sink["output"] = output
    # The output must never be the source or an imported module
    # (local, transitive, or stdlib -- symlink, hardlink, and
    # Windows case variants included): building used to succeed
    # and silently replace the module with the binary/HTML.
    # Checked here, after compiling (so every imported module
    # is known) and before any writing or test run, on the
    # native and UI paths alike -- and checked AGAIN at the
    # actual write after the tests (below), because the
    # output directory can be redirected onto the project
    # directory while the tests run, turning a safe output
    # basename into the source/module itself.  run's temp
    # executable goes through this same check; emit-rust/
    # emit-ui write only to stdout and take no -o.
    identities = _source_identities(path, compiler)
    write_error = _output_write_error(output, path, compiler,
                                      identities)
    if write_error is not None:
        _report_error(write_error[0], code="ONX-E7001",
                      scrub_paths=write_error[1])
        return 1
    if compiler.ui is not None:
        # Generate the UI before the report (and before writing):
        # a JS-generation rejection is a failed build, no report.
        html = generate_ui_html(compiler)
        if not run_embedded_tests(compiler, source, quiet=quiet,
                                   source_path=path):
            return 1
        # Re-check at write time: the output directory may
        # have been redirected onto the source directory
        # during the tests.
        identities.update(_source_identities(path, compiler))
        write_error = _output_write_error(output, path, compiler,
                                          identities)
        if write_error is not None:
            _report_error(write_error[0], code="ONX-E7001",
                      scrub_paths=write_error[1])
            return 1
        out_dir = os.path.dirname(os.path.abspath(output))
        fd, tmp_out = tempfile.mkstemp(prefix=".onx-ui-", dir=out_dir)
        tmp_stat = os.fstat(fd)
        tmp_identity = (tmp_stat.st_dev, tmp_stat.st_ino)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(html)
            write_error = _output_write_error(
                output, path, compiler, identities)
            if write_error is not None:
                _unlink_if_identity(tmp_out, tmp_identity)
                _report_error(write_error[0], code="ONX-E7001",
                      scrub_paths=write_error[1])
                return 1
            os.replace(tmp_out, output)
        except BaseException:
            _unlink_if_identity(tmp_out, tmp_identity)
            raise
        _print_contract_report(compiler, quiet, ui_product=True)
        if not quiet:
            print(f"built {output} ({os.path.getsize(output)} bytes, single-file UI; "
                f"HTML/CSS/JS generated mechanically — transitional stage, "
                f"native UI engine is the goal; see SPEC.md)")
        return 0
    if not run_embedded_tests(compiler, source, quiet=quiet,
                                   source_path=path):
        return 1
    # Re-check at write time: the output directory may have
    # been redirected onto the source/module directory during
    # the tests, making this output the source/module itself.
    identities.update(_source_identities(path, compiler))
    write_error = _output_write_error(output, path, compiler,
                                      identities)
    if write_error is not None:
        _report_error(write_error[0], code="ONX-E7001",
                      scrub_paths=write_error[1])
        return 1
    out_dir = os.path.dirname(os.path.abspath(output))
    fd, tmp_out = tempfile.mkstemp(prefix=".onx-out-", dir=out_dir)
    os.close(fd)
    # The temp output has a unique random stem in the output
    # directory.  The linker itself never writes beside it
    # (rustc_build links in a private directory and installs
    # only the binary), but this snapshot is the sweep, owned
    # by the temp's creator, for anything planted beside the
    # temp while the build runs (.exe/.pdb/.exp/.lib/...):
    # success, refusal, and failure all leave the output
    # (and, after a redirection, the project) directory with
    # no .onx-out-* leftover -- while a companion-named file
    # that pre-existed untouched is still never deleted.
    tmp_companions = _snapshot_paths(
        [tmp_out + ".exe"]
        + _linker_companion_paths(tmp_out)
        + _linker_companion_paths(tmp_out + ".exe"))

    def remove_tmp():
        try:
            os.unlink(tmp_out)
        except OSError:
            pass
        _remove_created_or_changed(tmp_companions)

    try:
        rustc_build(rust, tmp_out, overflow_checks=overflow_checks)
        write_error = _output_write_error(
            output, path, compiler, identities)
        if write_error is not None:
            remove_tmp()
            _report_error(write_error[0], code="ONX-E7001",
                      scrub_paths=write_error[1])
            return 1
        os.replace(tmp_out, output)
    except BaseException:
        remove_tmp()
        raise
    _remove_created_or_changed(tmp_companions)
    size = os.path.getsize(output)
    mode = "safe (overflow-checks on)" if overflow_checks else \
        "unchecked-overflow (overflow-checks OFF)"
    _print_contract_report(compiler, quiet)
    if not quiet:
        print(f"built {output} ({size} bytes, {mode})")
    return 0


def cmd_run(path, overflow_checks=True, quiet=False, program_args=()):
    source = read_source(path)
    # One compiler (one verifier run) for the ui check and the build.
    compiler = Compiler(source, overflow_checks=overflow_checks,
                        base_dir=os.path.dirname(os.path.abspath(path)),
                        package_modules=_package_context(path))
    if compiler.ui is not None:
        _report_error(
            "error: this file has a ui block; build it and open the "
            "generated HTML file:  onx build " + path,
            code="ONX-E6005", file=path)
        return 1
    with tempfile.TemporaryDirectory(prefix="onyx-run-") as tmp:
        exe = os.path.join(tmp, "program.exe" if sys.platform == "win32" else "program")
        rc = cmd_build(path, exe, overflow_checks=overflow_checks,
                       quiet=quiet, _source=source, _compiler=compiler)
        if rc != 0:
            return rc
        sys.stdout.flush()
        proc = subprocess.run([exe] + list(program_args))
        if proc.returncode != 0:
            _record_diagnostic(diagnostics.make_diagnostic(
                f"program exited with code {proc.returncode}",
                code="ONX-E7301", file=path,
                data={"exit_code": proc.returncode}))
        return proc.returncode


def cmd_test(path):
    source = read_source(path)
    _rust, compiler = compile_source(
        source, include_tests=False,
        base_dir=os.path.dirname(os.path.abspath(path)),
        package_modules=_package_context(path))
    if not compiler.test_names:
        _report_error("error: no embedded tests in this file",
                      code="ONX-E7201", file=path,
                      data={"file": path})
        return 1
    if not run_embedded_tests(compiler, source,
                              source_path=path):
        return 1
    _print_contract_report(compiler)
    return 0

def cmd_emit_ui(path):
    source = read_source(path)
    _rust, compiler = compile_source(
        source, include_tests=False,
        base_dir=os.path.dirname(os.path.abspath(path)),
        package_modules=_package_context(path))
    if compiler.ui is None:
        _report_error("error: no ui block in this file",
                      code="ONX-E6002", file=path)
        return 1
    if compiler.test_names and not run_embedded_tests(
            compiler, source, source_path=path):
        return 1
    sys.stdout.write(generate_ui_html(compiler))
    return 0


def cmd_emit_rust(path, include_tests=False, overflow_checks=True):
    source = read_source(path)
    rust, _compiler = compile_source(
        source, include_tests=include_tests,
        overflow_checks=overflow_checks,
        base_dir=os.path.dirname(os.path.abspath(path)),
        package_modules=_package_context(path))
    sys.stdout.write(rust)
    return 0


# Milestone 5.2 formatter preparation (local only until 5.0 and
# 5.1 close VERIFIED_SUCCESS; see PLAN.md).  Conservative source
# rewriting in formatter.py: whitespace only, comments preserved,
# a syntactically broken file refused with its 5.0 diagnostic and
# nothing written.  Before any mode returns formatted text, an
# IR guard proves the formatted file parses (ui block included)
# to the same IR and ui spec as the original, positions aside:
# a formatter bug that moved a statement out of an inline suite
# or broke the syntax is an internal error here, never a write.
_FMT_POSITION_KEYS = {
    "line", "col", "lineno", "col_offset", "line_offset",
    "expr_col", "prop_positions", "state_lines", "state_cols",
    "title_line", "title_col",
}


def _fmt_normalized_contract(text):
    """Contract condition text with whitespace normalized:
    its lexer tokens joined by one space.  The parser stores
    the raw source slice as the contract's message text, so
    comparing it verbatim made any spacing normalization
    inside a contract (``requires x>0`` -> ``requires x > 0``,
    a wrapped or joined long contract) look like a meaning
    change and refuse a valid unformatted file.  Token raws
    (string contents, name spellings, numbers) stay exact;
    only the whitespace between tokens is normalized, which
    is precisely what the formatter is allowed to change.
    The condition node itself is still compared structurally
    beside this text."""
    try:
        tokens = ir.Lexer(text).tokenize()
    except Exception:
        return text
    return " ".join(
        text[tok.start:tok.end] for tok in tokens
        if tok.kind not in ("NEWLINE", "INDENT", "DEDENT", "END"))


def _fmt_ir_key(value):
    """Position-free structural key for IR nodes / ui specs."""
    if isinstance(value, ir.Node):
        if type(value).__name__ == "Call" \
                and isinstance(value.args, list) \
                and len(value.args) == 2 \
                and type(value.func).__name__ == "Name" \
                and value.func.id in ("__onyx_requires__",
                                      "__onyx_ensures__") \
                and type(value.args[1]).__name__ == "Constant" \
                and isinstance(value.args[1].value, str):
            return ("Call", value.func.id,
                    _fmt_ir_key(value.args[0]),
                    ("contract_text", _fmt_normalized_contract(
                        value.args[1].value)),
                    _fmt_ir_key(value.keywords))
        return (type(value).__name__, tuple(
            (field, _fmt_ir_key(getattr(value, field)))
            for field in value._fields))
    if isinstance(value, (list, tuple)):
        return tuple(_fmt_ir_key(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted(
            ((key, _fmt_ir_key(item)) for key, item in value.items()
             if key not in _FMT_POSITION_KEYS),
            key=lambda pair: repr(pair[0])))
    if isinstance(value, float):
        return ("float", repr(value))
    return (type(value).__name__, value)


def _fmt_parse(source, path):
    """(module, test names, ui spec) exactly as build sees it."""
    blanked, ui = extract_ui(source)
    module, test_names = ir.parse_module(blanked)
    return module, [name for name, _line in test_names], ui


def _fmt_diff(original, formatted, path):
    """Unified diff with a deterministic header (the file's
    basename, however the path was spelled) and explicit
    markers where a line's ending itself is the difference:
    CRLF/CR endings and a missing final newline never merge
    into the next diff line or vanish."""
    import difflib
    import re as _re

    def records(text):
        return [(m.group(1), m.group(2)) for m in _re.finditer(
            r"([^\r\n]*)(\r\n|\r|\n|$)", text) if m.group(0)]

    before, after = records(original), records(formatted)
    if before == after:
        return ""
    name = os.path.basename(path.rstrip("/\\")) or path
    out = [f"--- {name}\n", f"+++ {name} (formatted)\n"]
    matcher = difflib.SequenceMatcher(
        a=before, b=after, autojunk=False)
    for group in matcher.get_grouped_opcodes(3):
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
                rows += [("-", record) for record in before[i1:i2]]
            if tag in ("replace", "insert"):
                rows += [("+", record) for record in after[j1:j2]]
            if tag == "equal":
                rows = [(" ", record) for record in before[i1:i2]]
            for sign, (content, ending) in rows:
                out.append(f"{sign}{content}\n")
                if ending == "":
                    out.append("\\ No newline at end of file\n")
                elif ending == "\r\n":
                    out.append("\\ line ends with CRLF\n")
                elif ending == "\r":
                    out.append("\\ line ends with CR\n")
    return "".join(out)


def _fmt_first_difference(original, formatted):
    """1-based first line whose content or ending differs."""
    import re as _re

    def records(text):
        return [(m.group(1), m.group(2)) for m in _re.finditer(
            r"([^\r\n]*)(\r\n|\r|\n|$)", text) if m.group(0)]

    before, after = records(original), records(formatted)
    for index, (a, b) in enumerate(zip(before, after)):
        if a != b:
            return index + 1
    return min(len(before), len(after)) + 1


def _fmt_write(path, formatted):
    """Write formatted text, preserving what a plain atomic
    replace would silently break: a hardlinked file is written
    in place (same inode, every name sees the new text, xattrs
    kept), a read-only file is refused instead of replaced
    behind its owner's back, and xattrs are copied onto the
    atomic replacement where the OS supports them.  Declared
    residue of the atomic path: the inode changes and ACLs /
    ownership / timestamps may not survive it."""
    target = os.path.realpath(path)
    info = os.stat(target)
    if not stat.S_IMODE(info.st_mode) & 0o222:
        raise OnyxError(
            f"cannot format {_path_slot(path)}: the file is "
            f"read-only; make it writable first",
            code="ONX-E7001", file=path, data={"file": path},
            scrub_paths=[path])
    data = formatted.encode("utf-8")
    if info.st_nlink > 1:
        with open(target, "r+b") as f:
            f.seek(0)
            f.write(data)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        return
    directory = os.path.dirname(target) or "."
    fd, tmp = tempfile.mkstemp(
        dir=directory, prefix=".onx-fmt-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            # Durability, not just atomic visibility: the new
            # bytes are on disk before the rename points the
            # name at them, so a system crash cannot leave the
            # formatted name over unwritten contents.
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, stat.S_IMODE(info.st_mode))
        except OSError:
            pass
        if hasattr(os, "listxattr"):
            try:
                for name in os.listxattr(target):
                    os.setxattr(tmp, name,
                                os.getxattr(target, name))
            except OSError:
                # xattrs exist but cannot be carried over:
                # write in place rather than drop them silently.
                os.unlink(tmp)
                with open(target, "r+b") as f:
                    f.seek(0)
                    f.write(data)
                    f.truncate()
                    f.flush()
                    os.fsync(f.fileno())
                return
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cmd_fmt(path, mode="print"):
    raw = _read_regular_bytes(path)
    if raw is None:
        # Missing / non-regular / unreadable: read_source raises
        # the same coded error every other command reports.
        read_source(path)
        raise OnyxError(
            f"cannot read the source file {_path_slot(path)}",
            code="ONX-E7001", file=path, data={"file": path},
            scrub_paths=[path])
    try:
        original = raw.decode("utf-8")
    except UnicodeDecodeError:
        read_source(path)  # raises the coded UTF-8 error
        raise
    normalized = original.replace("\r\n", "\n").replace("\r", "\n")
    # Syntax validation exactly as build sees the file: the ui
    # block extracted and checked, the rest parsed.  A broken
    # file is refused here, before anything is written; type
    # errors do not block formatting (that is onx check's job).
    try:
        before = _fmt_parse(normalized, path)
    except ir.FrontendSyntaxError as e:
        raise OnyxError(e.message, e.line, col=e.col,
                        fix_en=e.fix_en, fix_ar=e.fix_ar, file=path)
    try:
        formatted = formatter.format_source(original)
        after = _fmt_parse(formatted, path)
    except (ValueError, ir.FrontendSyntaxError, OnyxError,
            RecursionError) as e:
        # The formatter refused its own output, or the output no
        # longer parses as the same program: an internal error
        # with a code, never a traceback, and nothing written.
        detail = getattr(e, "message", None) or str(e)
        raise OnyxError(
            f"internal compiler error: formatting would change "
            f"the program ({detail}); this is a compiler bug, "
            f"please report it with the source file",
            code="ONX-E9001", file=path)
    try:
        same_ir = _fmt_ir_key(before) == _fmt_ir_key(after)
    except RecursionError:
        same_ir = False
    if not same_ir:
        raise OnyxError(
            "internal compiler error: formatting would change "
            "the program's meaning (IR differs); this is a "
            "compiler bug, please report it with the source file",
            code="ONX-E9001", file=path)
    if mode == "print":
        sys.stdout.write(formatted)
        return 0
    if mode == "write":
        if formatted != original:
            _fmt_write(path, formatted)
        return 0
    # check / diff: a unified diff naming the changed lines.
    diff = _fmt_diff(original, formatted, path)
    if diff:
        sys.stdout.write(diff)
    if mode == "check" and formatted != original:
        first = _fmt_first_difference(original, formatted)
        message = (
            f"{_path_slot(path)} is not formatted "
            f"(first difference at line {first}); "
            f"run onx fmt --write "
            f"{'-- ' if path.startswith('-') else ''}"
            f"{_path_slot(path)}")
        print(f"error: {message}", file=sys.stderr)
        _record_diagnostic(diagnostics.make_diagnostic(
            message, line=first, col=1, code="ONX-E7501",
            file=path, data={"file": path, "line": first},
            scrub_paths=[path]))
        return 1
    return 0

def cmd_lsp():
    """`onx lsp`: minimal language server on stdio (slice 5.3).

    JSON-RPC 2.0 with Content-Length framing; diagnostics from
    the check core, hover, definition -- nothing else is
    advertised.  stdout is the protocol channel, so nothing
    human is printed there; see lsp.py for the exact scope and
    the still-owed real-editor evidence.
    """
    import lsp as _lsp
    return _lsp.serve_stdio(sys.modules[__name__])


# Milestone 5.1 check preparation (local only until 5.0 closes
# VERIFIED_SUCCESS; see PLAN.md).  The declared prover budget
# for check is deliberately far below the build budget (10s):
# whatever it cannot decide degrades to declared unproven with
# the budget reason, never to a guess and never silently.
# A contract broken only beyond this budget therefore passes
# check as unproven-with-warning while build fails it; that
# limit is printed in --help and in every check summary with
# unproven contracts.
CHECK_CONTRACT_BUDGET_SECONDS = 0.2
CHECK_DIAGNOSTIC_LIMIT = 50
# Elementary import cycles enumerated per check entry before
# the count is declared a lower bound (see
# _elementary_cycles): far above the 50-diagnostic cap, so
# ordinary projects get exact dropped counts, while a dense
# cyclic graph cannot make check enumerate forever.
CHECK_CYCLE_ENUMERATION_LIMIT = 200


def _check_contract_entries(compiler, entry_path):
    """[(key, status, warning_diagnostic_or_None)] for check.

    Stdlib contracts are not counted (as in the 5.0 envelope):
    the library is verified when built or checked directly,
    and counting it here leaked library names into every user
    project that imports it.
    """
    verifier_obj = getattr(compiler, "contract_verifier", None)
    if verifier_obj is None:
        return None
    entries = []
    for name in verifier_obj.functions:
        display = getattr(
            verifier_obj.functions[name].node,
            "_onyx_display_name", name)
        for index, (kind, stmt, _cond, text) in enumerate(
                verifier_obj.contracts_of(name)):
            stmt_file = getattr(stmt, "_onyx_file_path", None)
            if _is_stdlib_path(stmt_file):
                continue
            status, reason = verifier_obj.statuses.get(
                (name, index), ("unproven", "not analyzed"))
            # Identity is the contract statement itself (file
            # identity + position + kind + text), never the
            # display name: the same contract reached as an
            # entry (f) and through an import (helper.f), or
            # through a hardlink, is one contract counted once.
            key = (_file_identity(stmt_file or entry_path),
                   kind, text, stmt.lineno,
                   getattr(stmt, "col_offset", 0) + 1)
            diag = None
            if status == "unproven":
                en = (f"contract is unproven ({reason}) — "
                      f"runtime check kept: {display} {kind} "
                      f"{text}")
                diag = diagnostics.make_diagnostic(
                    en, line=stmt.lineno,
                    col=getattr(stmt, "col_offset", 0) + 1,
                    code="ONX-W8002",
                    file=stmt_file or entry_path,
                    data={"function": display, "contract": text,
                          "reason": reason},
                    message_en=en,
                    message_ar=diagnostics.REGISTRY["ONX-W8002"]
                    ["message"]["ar"])
            entries.append((key, status, diag))
    return entries


def _check_one_entry(path, fast, package_modules=None):
    """Check one entry file; return a result dict.

    Never writes a file, never invokes rustc, never runs
    embedded tests or program code.  The diagnostic sink is
    muted while compiling so cmd_check owns the diagnostics
    (one warning per unproven contract, aggregated counts);
    build's sink recording is unchanged.
    """
    global _diag_sink
    result = {"path": path, "errors": [], "contracts": None,
              "reached": {_file_identity(path)},
              "verifier_ran": False, "collect_truncated": False}
    saved_sink, _diag_sink = _diag_sink, None
    try:
        try:
            source = read_source(path)
        except FileNotFoundError:
            result["errors"].append(OnyxError(
                f"file not found: {_path_slot(path)}",
                code="ONX-E7001", file=path,
                data={"file": path}, scrub_paths=[path]))
            return result
        if package_modules is None:
            package_modules = _package_context(path)
        compiler = Compiler(
            source,
            base_dir=os.path.dirname(os.path.abspath(path)),
            contract_budget=None if fast
            else CHECK_CONTRACT_BUDGET_SECONDS,
            skip_contracts=fast, collect_errors=True,
            check_mode=True, package_modules=package_modules)
        result["reached"].update(
            _file_identity(p) for p in
            list(compiler._module_files)
            + list(compiler._attempted_module_files))
        result["verifier_ran"] = \
            compiler.contract_verifier is not None
        result["contracts"] = _check_contract_entries(
            compiler, path)
        try:
            compiler.validate()
        except OnyxError as e:
            compiler._collect_error(e)
        result["errors"] = list(compiler.collected_errors)
        result["collect_truncated"] = \
            compiler._collect_bound_reached
        return result
    except OnyxError as e:
        # Structural rejection (syntax, import, duplicate
        # definition, signature): the program does not
        # assemble, so body errors behind it cannot be
        # collected -- but diagnostics already collected
        # before it (every elementary import cycle, ui
        # items) ride on the escaping error and are reported
        # with it, never hidden behind it.  Modules
        # attempted before the failure still count as
        # reached, so a directory check does not recheck the
        # broken helper as an orphan and repeat its cause.
        result["reached"].update(
            _file_identity(p) for p in
            getattr(e, "_onyx_attempted_files", ()))
        errors = list(getattr(e, "_onyx_collected_errors", []))
        if all(item is not e for item in errors):
            errors.append(e)
        result["errors"] = errors
        return result
    finally:
        _diag_sink = saved_sink


# Declared directory-walk policy for `onx check <dir>` (also in
# MILESTONE5-DESIGN.md section 4 and --help): symlinked
# directories are followed, each real directory (device+inode)
# is walked once so link cycles and aliases cannot loop or
# double-check; a directory that cannot be read and a broken
# symlink are explicit ONX-E7001 errors, never silent success;
# .git/, __pycache__/ and .venv/ below the given root are
# excluded by name (they are not project source), every other
# directory -- hidden ones included -- is walked.  Pointing
# check directly at an excluded directory walks it: the
# exclusion is for children, not for the named root.  Files
# are deduplicated by device+inode, so the same file through
# a symlink or a hardlink is checked once, under its first
# name (main.onx/main.onyx preferred).  Extension policy,
# declared and consistent: the walk recognizes .onx/.onyx
# case-insensitively (.ONX, .Onx, .ONYX are project source,
# never silently ignored, and a root MAIN.ONX is the entry
# point), and pointing check directly at such a file checks
# it; module import file names stay exact lowercase
# (helper.onx/helper.onyx), so an imported helper.ONX is
# checked as an orphan and the import itself reports the
# missing exact name instead of silently picking a spelling.
CHECK_EXCLUDED_DIRS = {".git", "__pycache__", ".venv"}
# Declared directory-check size caps (SECURITY-AUDIT.md F4):
# a symlinked directory pointing at a huge tree (a home
# directory, say) must fail explicitly at a declared bound,
# not read every .onx file under it.  At most 1000 unique
# .onx files, 10000 directories and 100000 directory entries
# per `onx check <dir>`; past any cap the check fails with
# that limit named and checks nothing partially.  Declared
# in --help, README.md and SPEC.md.
CHECK_DIR_FILE_LIMIT = 1000
CHECK_DIR_DIRECTORY_LIMIT = 10000
CHECK_DIR_ENTRY_LIMIT = 100000


def _file_identity(path):
    """(device, inode) identity, or a realpath fallback.

    Hardlinks share an inode under different names and
    realpaths, so path-based dedup double-counted them; a
    zero inode (some Windows filesystems) falls back to the
    canonical real path instead of merging unrelated files.
    """
    if not path:
        return ("path", "")
    try:
        st = os.stat(path)
    except OSError:
        return ("path", _path_key(os.path.realpath(path)))
    if not st.st_ino:
        return ("path", _path_key(os.path.realpath(path)))
    return ("inode", st.st_dev, st.st_ino)


def _check_walk_error(path, detail_en, detail_ar, fix_en, fix_ar):
    return OnyxError(
        f"{detail_en} {_path_slot(path)} / {detail_ar} "
        f"{_path_slot(path)}",
        fix_en=fix_en, fix_ar=fix_ar, code="ONX-E7001",
        file=path, data={"file": path}, scrub_paths=[path])


def _check_dir_files(path, exclude_installed=False):
    """(files, errors) for a directory check, per the policy
    above.  Errors are OnyxError diagnostics; walking
    continues past them so one unreadable corner does not
    hide the rest of the project, but the check fails.  The
    declared size caps (CHECK_DIR_*_LIMIT) are the exception:
    past one, walking stops and no files are returned, so a
    huge tree fails explicitly at the bound instead of being
    partially checked."""
    found, errors = [], []
    visited = {_file_identity(path)}
    unique_files = set()
    entries_seen = 0
    stack = [path]

    def limit_error(what_en, what_ar, limit):
        return _check_walk_error(
            path,
            f"directory check stopped: more than {limit} "
            f"{what_en} under the checked directory (declared "
            f"limit):",
            f"فحص المجلد وقف: أكتر من {limit} {what_ar} تحت "
            f"المجلد المفحوص (حد معلن):",
            "point onx check at a smaller project directory, "
            "or split the project so one check stays under "
            "the declared limit",
            "وجّه onx check لمجلد مشروع أصغر، أو قسّم المشروع "
            "عشان فحص واحد يفضل تحت الحد المعلن")

    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = []
                for entry in it:
                    entries_seen += 1
                    if entries_seen > CHECK_DIR_ENTRY_LIMIT:
                        errors.append(limit_error(
                            "directory entries",
                            "مدخل مجلد", CHECK_DIR_ENTRY_LIMIT))
                        return [], errors
                    entries.append(entry)
                entries.sort(key=lambda e: e.name)
        except OSError as e:
            errors.append(_check_walk_error(
                current,
                f"cannot read directory ({e.strerror or e}):",
                "مش قادر يقرأ المجلد:",
                "fix the directory permissions so onx check "
                "can read it, or point check at a readable "
                "project directory",
                "صلّح صلاحيات المجلد عشان onx check يقدر "
                "يقراه، أو وجّه check لمجلد مشروع مقروء"))
            continue
        subdirs = []
        for entry in entries:
            name = entry.name
            try:
                is_dir = entry.is_dir(follow_symlinks=True)
            except OSError:
                is_dir = False
            if is_dir:
                if name in CHECK_EXCLUDED_DIRS:
                    continue
                if exclude_installed and name == ".onx" and \
                        os.path.normpath(current) == \
                        os.path.normpath(path):
                    # The locked install tree of this project:
                    # verified against onx.lock, not walked as
                    # project source (its files are checked at
                    # lock/install and through imports).
                    continue
                identity = _file_identity(entry.path)
                if identity in visited:
                    # Link cycle or alias of a directory
                    # already walked: its files are covered.
                    continue
                visited.add(identity)
                if len(visited) > CHECK_DIR_DIRECTORY_LIMIT:
                    errors.append(limit_error(
                        "directories", "مجلد",
                        CHECK_DIR_DIRECTORY_LIMIT))
                    return [], errors
                subdirs.append(entry.path)
                continue
            if entry.is_symlink() and not os.path.exists(entry.path):
                walk_error = _check_walk_error(
                    entry.path,
                    "broken symlink in the checked directory:",
                    "رابط رمزي مكسور في المجلد المفحوص:",
                    "fix or remove the broken symlink so every "
                    "file in the directory can be checked",
                    "صلّح أو شيل الرابط الرمزي المكسور عشان "
                    "كل ملف في المجلد يتفحص")
                # Same cause as an import of this broken link
                # reporting it not-regular: one diagnostic.
                walk_error._check_unreadable_cause = \
                    os.path.realpath(entry.path)
                errors.append(walk_error)
                continue
            if name.lower().endswith((".onx", ".onyx")):
                unique_files.add(_file_identity(entry.path))
                if len(unique_files) > CHECK_DIR_FILE_LIMIT:
                    errors.append(limit_error(
                        "unique .onx files", "ملف .onx فريد",
                        CHECK_DIR_FILE_LIMIT))
                    return [], errors
                found.append(entry.path)
        stack.extend(reversed(subdirs))
    # Deduplicate by identity; main.* keeps its name so the
    # directory entry point survives a hardlink alias.
    found.sort(key=lambda p: (
        os.path.basename(p).lower()
        not in ("main.onx", "main.onyx"), p))
    seen, unique = set(), []
    for item in found:
        identity = _file_identity(item)
        if identity not in seen:
            seen.add(identity)
            unique.append(item)
    unique.sort()
    return unique, errors


def _check_dedup_key(error):
    """Identity of one diagnostic cause across check entries.

    The same helper reached through an import and as its own
    entry reports the same syntax/lex/structure/duplicate/
    read failure with context decoration differing: a
    ``syntax error in module "helper" (helper.onx):`` prefix,
    an ``in module "helper"`` suffix, display names
    ``helper.f`` / internal ``helper__f`` instead of ``f``,
    and absolute vs relative path spellings.  The key strips
    exactly that decoration (key only; the shown diagnostic
    is unchanged) so one cause counts once, while code, file
    identity, line, column and the remaining message still
    separate genuinely distinct diagnostics.  An unreadable
    file carries an explicit cause (real path) shared by the
    walk, import and entry routes, across their codes.
    Broken contracts key on the contract statement alone:
    f vs helper.f differs only in display name.  An import
    cycle carries its canonical-rotation identity (see
    _load_modules): the same directed cycle reached from
    different entries is reported with different rotations,
    files and lines, and is still one diagnostic.
    """
    diag = error.diagnostic
    cause = getattr(error, "_check_unreadable_cause", None)
    if cause is not None:
        return ("unreadable", _path_key(cause))
    cycle_cause = getattr(error, "_check_cycle_cause", None)
    if cycle_cause is not None:
        return ("import-cycle", cycle_cause)
    identity = _file_identity(diag.file) if diag.file else ""
    if diag.code in ("ONX-E3001", "ONX-E3002"):
        return (diag.code, identity, diag.line, diag.col)
    message = diag.message_en
    message = re.sub(
        r'^syntax error in module "[^"]*" \([^)]*\): ',
        "syntax error: ", message)
    message = re.sub(r' in module "[^"]*"', "", message)
    if diag.file:
        stem = os.path.splitext(
            os.path.basename(diag.file))[0]
        if stem:
            message = re.sub(
                r"(?<![\w.])" + re.escape(stem)
                + r"(?:\.|__)(?=[^\W\d_])", "", message)
    if diag.code == "ONX-E7001":
        # Path spelling (absolute import route vs relative
        # entry route) is decoration, not a second cause.
        message = re.sub(
            r'"[^"]*(?:/|\\)[^"]*"', '"<path>"', message)
    return (diag.code, identity, diag.line, diag.col, message)


def _check_dir_path(path):
    """Directory spelling check walks and displays spans under.

    ``proj``, ``./proj``, ``proj/``, ``proj//``, ``proj/.``
    and ``proj/sub/..`` are the same project and must produce
    the same JSON bytes (span ``proj/orphan.onx``); the last
    two used to fall into the nameless-path display and lose
    the ``proj/`` prefix.  Lexical normalization is only
    applied when no ``..`` cancels a symlink component:
    ``proj/link/..`` resolves to the link target's parent,
    not to ``proj``, so cancelling it lexically would check
    a different directory silently -- that spelling walks
    the resolved directory instead, which is the directory
    the operating system would have walked anyway.  A
    spelling that normalizes to ``.``/``..`` stays nameless
    exactly as written in effect (no cwd name leaks).
    """
    drive, rest = os.path.splitdrive(path)
    sep = os.sep
    normalized_rest = rest.replace(os.altsep, sep) \
        if os.altsep else rest
    absolute = normalized_rest.startswith(sep)
    components = normalized_rest.split(sep)
    stack = []  # (component, traversed prefix path)
    prefix = drive + (sep if absolute else "")
    for index, component in enumerate(components):
        if component in ("", "."):
            continue
        if component == "..":
            if stack and stack[-1][0] != "..":
                traversed = stack[-1][1]
                is_junction = getattr(
                    os.path, "isjunction", lambda _p: False)
                if os.path.islink(traversed) \
                        or is_junction(traversed):
                    # proj/link/.. is the target's parent.
                    # realpath of the whole spelling can
                    # lexically cancel .. before resolving
                    # the link on Windows (run 68 walked
                    # proj, not the target's parent), so
                    # resolve the link first, then apply ..
                    # and any remaining components.
                    resolved = os.path.dirname(
                        _canonical_path(
                            os.path.realpath(traversed)))
                    remaining = [c for c in
                                 components[index + 1:] if c]
                    if remaining:
                        resolved = os.path.join(
                            resolved, *remaining)
                    return _check_dir_path(resolved)
                stack.pop()
                prefix = stack[-1][1] if stack else \
                    drive + (sep if absolute else "")
                continue
            if absolute:
                continue
        traversed = os.path.join(prefix, component) \
            if prefix else component
        stack.append((component, traversed))
        prefix = traversed
    return os.path.normpath(path)

def cmd_check(path, fast=False, deny_warnings=False):
    """`onx check <file.onx|dir> [--fast] [--deny-warnings]`.

    Checks syntax, imports, types, mut/copy rules, result
    handling, match exhaustiveness, ui validity and contracts
    (unless --fast, which declares the skip).  It does not run
    embedded tests, does not invoke rustc, and writes no file.
    A directory checks its main.onx entry plus every .onx file
    not reached through its imports (or every file when there
    is no main), so unimported files are checked only when a
    directory is given explicitly.
    """
    errors = []          # [(OnyxError, entry_path)]
    contract_state = {}  # key -> (status, warning diag, entry)
    verifier_ran = False
    verifier_missing = False
    collect_truncated = False

    def absorb(result):
        nonlocal verifier_ran, verifier_missing, collect_truncated
        if result.get("collect_truncated"):
            collect_truncated = True
        for error in result["errors"]:
            if error.diagnostic.file is None:
                error.diagnostic.file = result["path"]
            errors.append((error, result["path"]))
        if result["verifier_ran"]:
            verifier_ran = True
        elif not fast:
            verifier_missing = True
        for key, status, diag in result["contracts"] or []:
            # Worst status wins across entries: a contract
            # proven in one entry's context (or vacuously, with
            # no call sites there) but unproven/broken in
            # another is not proven for the project.
            rank = {"proven": 0, "unproven": 1, "broken": 2}
            old = contract_state.get(key)
            # Prefer the contract's own file as entry (plain
            # display name f) over an importing entry
            # (helper.f) when both report the same contract.
            own = diag is not None and diag.file and \
                _file_identity(result["path"]) == \
                _file_identity(diag.file)
            old_own = old is not None and old[1] is not None \
                and old[1].file and \
                _file_identity(old[2]) == \
                _file_identity(old[1].file)
            if old is None or rank.get(status, 0) > \
                    rank.get(old[0], 0) or (
                        rank.get(status, 0)
                        == rank.get(old[0], 0)
                        and own and not old_own):
                contract_state[key] = (status, diag,
                                       result["path"])

    if os.path.isdir(path):
        # Same project, same spans, whatever the spelling
        # (proj/. and proj/sub/.. included; see
        # _check_dir_path).  The envelope entry follows the
        # normalized spelling so its display base agrees.
        path = _check_dir_path(path)
        if _diag_sink is not None:
            _diag_sink["path"] = path
        package_modules = None
        package_failed = False
        if os.path.lexists(os.path.join(path, "onx.toml")):
            try:
                package_modules = _package_context(
                    os.path.join(path, "main.onx"))
            except OnyxError as e:
                # Tampered/stale packages fail check here, with
                # the package diagnostic alone: checking the
                # files against unverified packages (or without
                # them) would cascade a misleading second cause.
                errors.append((e, path))
                verifier_missing = not fast
                package_modules = {}
                package_failed = True
        if package_failed:
            files, walk_errors = [], []
        else:
            files, walk_errors = _check_dir_files(
                path,
                exclude_installed=package_modules is not None)
        for walk_error in walk_errors:
            errors.append((walk_error, path))
        if walk_errors:
            # Part of the project could not be checked, so
            # contract verification did not complete for the
            # whole directory: declare it exactly as an
            # unreadable entry file does (counts cover the
            # entries that completed), instead of claiming
            # only embedded tests were skipped.
            verifier_missing = not fast
        if not files and not walk_errors and not package_failed:
            error = OnyxError(
                f"no .onx files found in directory "
                f"{_path_slot(path)}; point onx check at a "
                f".onx file or a project directory containing "
                f"one / لا ملفات .onx في المجلد "
                f"{_path_slot(path)}؛ وجّه onx check لملف "
                f".onx أو مجلد مشروع فيه ملف",
                code="ONX-E7001", file=path,
                data={"file": path}, scrub_paths=[path])
            errors.append((error, path))
            verifier_missing = not fast
        elif not files:
            # Walk errors already say why nothing could be
            # checked; a second "no .onx files" would cascade.
            verifier_missing = not fast
        else:
            # Root main entry, extension/name case-insensitive
            # per the declared policy (MAIN.ONX counts), exact
            # lowercase spelling preferred when several exist.
            root_mains = [
                item for item in files
                if os.path.normpath(os.path.dirname(item))
                == os.path.normpath(path)
                and os.path.basename(item).lower()
                in ("main.onx", "main.onyx")]
            root_mains.sort(key=lambda item: (
                {"main.onx": 0, "main.onyx": 1}.get(
                    os.path.basename(item), 2), item))
            main_entry = root_mains[0] if root_mains else None
            if main_entry is not None:
                result = _check_one_entry(
                    main_entry, fast,
                    package_modules=package_modules)
                absorb(result)
                for item in files:
                    if _file_identity(item) not in \
                            result["reached"]:
                        absorb(_check_one_entry(
                            item, fast,
                            package_modules=package_modules))
            else:
                for item in files:
                    absorb(_check_one_entry(
                        item, fast,
                        package_modules=package_modules))
    else:
        absorb(_check_one_entry(path, fast))

    # Deduplicate: the same diagnostic reached through two
    # entries (a shared imported module, a hardlink alias) is
    # one diagnostic, never a cascade repeated per entry.
    seen, unique_errors = set(), []
    for error, entry in errors:
        key = _check_dedup_key(error)
        if key not in seen:
            seen.add(key)
            unique_errors.append((error, entry))

    counts = {"proven": 0, "unproven": 0, "broken": 0}
    warnings = []
    for _key, (status, diag, entry) in sorted(
            contract_state.items(),
            key=lambda item: (str(item[0][0]), item[0][3],
                              item[0][4], item[0][1])):
        if status in counts:
            counts[status] += 1
        if status == "unproven" and diag is not None:
            warnings.append((diag, entry))
    # Broken contracts are errors already; the count must agree
    # with the unique broken diagnostics even when a broken
    # contract's status was not recorded.
    broken_errors = sum(
        1 for error, _entry in unique_errors
        if error.code in ("ONX-E3001", "ONX-E3002"))
    counts["broken"] = max(counts["broken"], broken_errors)

    # The cap is 50 diagnostics in total, warnings included,
    # and the truncation diagnostic is the final one of the
    # 50 (so a truncated list shows 49 real diagnostics plus
    # ONX-W8003 last).  Errors are kept before warnings so a
    # flood of unproven-contract warnings cannot push the
    # actual errors out of the list; within each severity the
    # order is file/line/column/code.  Text and JSON show the
    # same list in the same order with the same counts.
    def _diag_order(diag):
        return (diag.file or "", diag.line or 0, diag.col or 0,
                diag.code, diag.message_en)

    error_items = [(error.diagnostic, entry, error)
                   for error, entry in unique_errors]
    warning_items = [(diag, entry, None) for diag, entry in warnings]
    error_items.sort(key=lambda item: _diag_order(item[0]))
    warning_items.sort(key=lambda item: _diag_order(item[0]))
    priority = error_items + warning_items
    total = len(priority)
    truncation = None
    if total > CHECK_DIAGNOSTIC_LIMIT:
        shown_items = priority[:CHECK_DIAGNOSTIC_LIMIT - 1]
        dropped = total - len(shown_items)
        # Import-cycle enumeration is bounded (a dense cyclic
        # graph has exponentially many elementary cycles) and
        # diagnostic collection itself is bounded per entry
        # (COLLECT_ERROR_LIMIT): when either bound was hit the
        # total is a lower bound and the truncation diagnostic
        # says so, in text and JSON alike, instead of an exact
        # count it is not.
        at_least = collect_truncated or any(
            getattr(error, "_check_cycle_enumeration_truncated",
                    False)
            for error, _entry in unique_errors)
        if at_least:
            en = (f"diagnostic list truncated: showing "
                  f"{len(shown_items)} of at least {total} "
                  f"diagnostics; at least {dropped} dropped "
                  f"(diagnostic collection bound reached)")
            ar = (f"قائمة التشخيصات اتقصّت: معروض "
                  f"{len(shown_items)} من {total} تشخيص على "
                  f"الأقل؛ {dropped} على الأقل اتحذف من "
                  f"العرض (حد جمع التشخيصات اتوصل له)")
        else:
            en = (f"diagnostic list truncated: showing "
                  f"{len(shown_items)} of {total} diagnostics; "
                  f"{dropped} dropped")
            ar = (f"قائمة التشخيصات اتقصّت: معروض "
                  f"{len(shown_items)} من {total} تشخيص؛ "
                  f"{dropped} اتحذف من العرض")
        data = {"shown": len(shown_items), "dropped": dropped}
        if at_least:
            data["at_least"] = True
        truncation = diagnostics.make_diagnostic(
            en, code="ONX-W8003", data=data,
            message_en=en, message_ar=ar)
    else:
        shown_items = priority
    shown_items = sorted(shown_items,
                         key=lambda item: _diag_order(item[0]))
    shown_errors = sum(1 for diag, _e, _o in shown_items
                       if diag.severity == "error")
    shown_warnings = sum(1 for diag, _e, _o in shown_items
                         if diag.severity == "warning") + \
        (1 if truncation is not None else 0)

    rc = 1 if unique_errors or (deny_warnings and warnings) else 0

    if _diag_sink is not None:
        _diag_sink["diagnostics"].extend(
            diag for diag, _entry, _obj in shown_items)
        if truncation is not None:
            _diag_sink["diagnostics"].append(truncation)
        _diag_sink["diag_entries"] = {
            id(diag): entry for diag, entry, _obj in shown_items}
        _diag_sink["check_fast"] = fast
        if fast:
            _diag_sink["contracts"] = None
            _diag_sink["checks_skipped"] = [
                "contracts", "embedded_tests"]
        else:
            _diag_sink["contracts"] = counts if verifier_ran \
                else None
            _diag_sink["checks_skipped"] = (
                ["contracts", "embedded_tests"]
                if verifier_missing else ["embedded_tests"])

    for diag, _entry, error in shown_items:
        if error is not None:
            print(f"error: {error}", file=sys.stderr)
        else:
            print(f"warning: {diag.message_en}", file=sys.stderr)
    if truncation is not None:
        print(f"warning: {truncation.message_en} / "
              f"{truncation.message_ar}", file=sys.stderr)
    if fast:
        contracts_text = "contracts skipped (--fast)"
    elif verifier_ran:
        contracts_text = (
            f"contracts: {counts['proven']} proven, "
            f"{counts['unproven']} unproven, "
            f"{counts['broken']} broken")
        if counts["unproven"]:
            contracts_text += (
                f"; check prover budget "
                f"{CHECK_CONTRACT_BUDGET_SECONDS:g}s per entry "
                f"(build budget 10s may prove or break more)")
    else:
        contracts_text = "contracts not checked (see errors)"
    summary = f"{contracts_text}; embedded tests not run"
    if rc == 0:
        print(f"check ok: {path} ({shown_errors} error(s), "
              f"{shown_warnings} warning(s); {summary})")
    else:
        reason = ""
        if deny_warnings and warnings and not unique_errors:
            reason = " (warnings denied by --deny-warnings)"
        # Shown counts, identical to the JSON summary; the
        # truncation diagnostic above names the total/dropped.
        print(f"check failed: {shown_errors} error(s), "
              f"{shown_warnings} warning(s){reason} ({summary})",
              file=sys.stderr)
    return rc

USAGE = """ONYX v0.1 — symbol: silver falcon with a ribbon and orange lightning.
Source files use the .onx extension (legacy .onyx files still accepted).

WARNING — building is execution: build/run/test/emit-ui (and
building a ui file) run the file's embedded tests first,
mandatorily and with no skip flag, as ordinary code with
your permissions.  A test can read/write absolute paths like
any program you run; the resource caps below bound memory,
disk and time, they are not a sandbox.  Never build a .onx
file you do not trust: inspect it first with check or
emit-rust, which never execute anything.

usage:
  onx build <file.onx> [-o <output>] [--unchecked-overflow]
      Run embedded tests first (mandatory, no skip flag), then build.
      One .onx source/module file may be at most 16 MiB
      (16777216 bytes); larger is refused explicitly before
      it is read.  The test runner is resource-capped:
      1 GiB memory, 64 MiB per written file (not applied on
      Windows, where Job Objects have no per-file limit --
      declared in a warning when it happens), 256 MiB total
      in its temporary working directory, CPU time and wall
      time 120 seconds, output 1 MiB per stream; exceeding
      a cap stops the runner (whole process tree) and fails
      the build explicitly.  rustc itself is stopped after
      a declared 300 seconds.  rustc is taken from
      ~/.cargo/bin when present, else from PATH -- a rustc
      found on PATH is a trusted executable, like any tool
      on your PATH.
      The output path must not be the source file or any imported
      module (symlink/hardlink/Windows-case included); such a build
      is rejected before anything is written, and the check is
      repeated at the actual write after the tests, so redirecting
      the output directory onto the project during the tests is
      refused instead of destroying the source/module.  Only
      regular files are read as source/modules: a FIFO, device,
      directory, or broken link is rejected explicitly, never
      blocked on.  Embedded-test output
      is capped per stream (1 MiB); exceeding it stops the runner
      and fails the build explicitly.
      Default mode is safe: integer overflow checks are ON.
      --unchecked-overflow turns overflow checks off (faster, wraps silently).
      Proven contracts lose their runtime check in safe mode (the
      build prints a contract report); unproven contracts keep it,
      a broken contract fails the build with a counterexample, and
      asserts always stay. In --unchecked-overflow mode proven
      contracts keep their check, because the proof assumes overflow
      fails instead of wrapping. The flag is rejected for ui files:
      the generated JavaScript has no unchecked mode and always
      keeps its overflow and contract checks.
  onx run <file.onx> [--unchecked-overflow] [-- <program args...>]
      Build (with mandatory tests) into a temp dir and run.
      Everything after -- is passed to the program (args(),
      a result[list[str]] the program must match).
      stdin is inherited, so input() reads from the terminal/pipe.
  onx test <file.onx>
      Run only the embedded tests.
  onx check <file.onx|dir> [--fast] [--deny-warnings]
  onx check --help | onx check --version
      Fast check without building: syntax, imports, types,
      mut/copy rules, result handling, match exhaustiveness,
      ui validity and contracts.  It writes no file (bytecode
      cache included, from ./onx, python3 onyx.py, and
      python3 -m onyx alike; declared residue from any
      entry: CPython may write its own stdlib startup cache
      under PYTHONPYCACHEPREFIX before ONYX code runs; and
      with -m, CPython's loader also overwrites a stale
      onyx cache before ONYX code runs, so check removes
      the tool cache its loader wrote, valid prior caches
      stay untouched, but stale bytes are not restored),
      never invokes rustc, and does
      not run embedded tests (that is onx test/build);
      success means no error in what it checks, not that the
      program is logically correct beyond its contracts.  A
      directory checks main.onx plus every .onx file not
      reached through its imports (every file when there is
      no main.onx).  Directory policy: symlinked directories
      are followed once per real directory (cycles/aliases
      cannot loop or double-check), an unreadable directory
      or broken symlink is an explicit error, and .git/,
      __pycache__/ and .venv/ below the given root are
      excluded by name (point check at one directly to walk
      it); the same file through a symlink/hardlink is
      checked once under the first name the deterministic
      walk reaches (that name, alias included, is what spans
      show), a symlinked main.onx resolves its imports
      beside the link, not beside its target, and one
      imported helper failure is one diagnostic however many
      entries reach it.  Every elementary import cycle is
      its own diagnostic, even cycles sharing a node (one
      cycle in any rotation is still one diagnostic);
      enumeration is bounded at 200 cycles per entry, past
      which the truncation count says "at least".  Body
      errors behind an import cycle wait until it is fixed.
      An existing directory with no .onx files is an
      explicit "no .onx files found" error.  Declared size
      caps: one source/module file at most 16 MiB, and one
      directory check at most 1000 unique .onx files, 10000
      directories and 100000 directory entries; past a cap
      the check fails explicitly naming the limit and checks
      nothing partially (a symlinked directory into a huge
      tree stops at the bound).  Extension
      policy: the walk recognizes .onx/.onyx
      case-insensitively (.ONX is source, MAIN.ONX is the
      entry point, a .ONX file given directly is checked);
      import file names stay exact lowercase.  Independent
      errors are collected per
      statement/body/ui item/element/action without cascade
      (a broken window/state line does not hide element or
      action errors, and a duplicate window/state/action
      is itself checked -- title, value, and body -- while
      the first definition wins; a failed definition with a
      known intended type keeps that type, so a wrong-type
      rebind inside a block and an independent error after
      the name in the same statement still report) and
      reported up to 50 diagnostics in total, warnings
      included, with the truncation diagnostic last naming
      how many were dropped (collection itself is bounded
      at 1000 diagnostics per entry, past which the count
      says "at least"); syntax/structural errors and a
      broken for/match header still report first and can
      hide body errors behind them until fixed.  A broken
      contract fails (every broken contract the verifier
      proves is reported); an unproven contract passes with
      a warning and its count.  The check prover budget is
      0.2s per entry (build: 10s), so a contract check
      leaves unproven may still be proven or broken by
      build.  --fast skips contract verification entirely
      and says so in text and in JSON checks_skipped.
      --deny-warnings makes warnings fail the check.
      Repeating --fast/--deny-warnings, or combining
      check --help/--version with anything else, is a
      usage error (exit 2).
  onx fmt [--write | --check | --diff] [--] <file.onx>
  onx fmt --help | onx fmt --version
      Format one file with the one ONYX style (no settings):
      4-space indent, spaces around binary operators and after
      commas, none before : or inside brackets or around a
      slice colon or a keyword-argument/ui-property =, at most
      one blank line, exactly one before/after a top-level
      def/struct/enum/ui/test block, 100-character line limit
      (breaks at bracket commas, before binary/word operators
      and ternary keywords, before/after a keyword-argument/
      default = or a walrus :=, after top-level commas,
      dict/slice/annotation colons and the import keyword; a
      long string/name is never cut and a ui
      window/state/element line,
      which the ui parser reads as one physical line, stays
      long rather than wrapping into invalid ui), comments
      kept where they were attached, names/numbers/string
      text untouched, an inline
      suite (if x: a(); b()) stays inline, CRLF becomes LF and
      one leading BOM is dropped, one final newline.  Without
      a flag the formatted text prints; --write rewrites the
      file in place (only when changed; atomic replace, except
      a hardlinked file is written in place so every name sees
      it and xattrs are kept/carried over where supported --
      the atomic path may still change inode/ACLs/ownership/
      timestamps, and a read-only file is refused, never
      replaced); --check prints a diff (basename header,
      CRLF/no-final-newline marked) and exits 1 when the file
      is not formatted; --diff prints the diff and exits 0.
      A syntactically broken file is refused with its
      diagnostic and nothing is written; type errors do not
      block formatting; the formatted text must parse to the
      same IR/ui spec or nothing is written.  Repeating a
      flag, combining --write/--check/--diff, or an unknown
      fmt flag is a usage error (exit 2).  ``--`` before the
      file names a file starting with ``-`` (fmt --write --
      -odd.onx); everything after it is the one file name.
  onx lsp
  onx lsp --help | onx lsp --version
      Minimal language server on stdio (JSON-RPC 2.0,
      Content-Length framing, no network port): diagnostics
      while typing from the same core as onx check (stable
      ONX- codes, English/Arabic message and fix, unproven
      contracts as warnings, the same 0.2s prover budget and
      50-diagnostic cap; collection is bounded at 1000 per
      entry, past which the dropped count says "at least"),
      hover (signature, types, contracts, attached comment
      documentation) and go-to-definition (local and imported
      sibling modules, calls inside ui actions and on_click
      action references; builtins and unknown names answer
      null, never an invented location).  Full
      document sync; unsaved text of open documents is what is
      checked, including imported helpers.  Positions use the
      negotiated encoding (utf-16 by default; utf-8/utf-32 when
      the client offers only those), so Arabic and astral text
      map correctly.  No completion, rename, code actions,
      references or formatting over LSP in 1.0, and none is
      advertised.  --format is rejected for lsp: stdout is the
      protocol channel.  shutdown then exit ends the process
      with exit code 0; exit without shutdown is 1.
  onx pkg lock|install|verify [dir]
  onx pkg --help | onx pkg --version
      Local locked packages (milestone 5.4 preparation; the
      official slice is not started and owner decisions on
      registry/signing/names are still open).  A project
      declares itself in onx.toml beside its entry file:
        [package]
        name = "app"
        version = "1.0.0"
        edition = 1
        [dependencies]
        greeter = { version = "1.0.0", path = "../greeter" }
      Dependencies are local directories only, pinned to an
      exact X.Y.Z version (no ranges, no registry, no network
      code at all: a url/git source is refused, never
      fetched).  Transitive local dependencies resolve the
      same way; two pins for one package are an explicit
      conflict naming both requesters, never a silent choice.
      onx pkg lock checks every package file as an imported
      module (never as an entry: a top-level print, a ui
      block, a def main or a main.onx inside a package is
      refused) and writes onx.lock (one resolved version,
      local source, SHA-256 of every file and a package
      digest).  Embedded tests are type-checked but not run
      at lock/install -- nothing in a package is ever executed
      there; a failing embedded test is caught mandatorily at
      the first build/run/test importing the package, before
      any artifact.  onx pkg install verifies the lock
      against the sources, stages the copy under
      .onx/packages, hash-verifies and checks the staged
      copy, then swaps it in; a failed check leaves the
      previous tree untouched, unknown earlier content in
      .onx refuses the install by name and is left exactly as
      found (install never silently deletes it), and
      replacing a previous installed tree is reported by
      package name.  A package is onx.toml plus .onx files
      only (entry module <name>.onx at its root; every .onx
      stem an importable module name, never a stdlib name, so
      a package cannot shadow the stdlib): install/build
      scripts and any other file, hidden or symlinked
      directories, symlinked files, empty directories,
      backslash or case-only-differing names are refused by
      name.  Declared limits, enforced from file sizes before
      the bytes are read: 256 packages, 1000 files and 16 MiB
      per package, 4 MiB per file, a 256 KiB manifest and a
      32 MiB lock; .git/__pycache__/.venv/.onx at a package
      root are not part of the package.  Dependency paths are
      portable relative paths with forward slashes (no
      absolute, drive-relative C:foo, backslash or network
      sources).  build/run/test/check/emit-* beside an
      onx.toml read the lock only: a stale lock, a missing
      install, or one tampered byte in a source, the lock
      (formatting-only edits included; the lock must be the
      canonical bytes pkg lock writes) or the installed copy
      fails with a package diagnostic (ONX-E74xx) before any
      compilation, with no silent re-resolve, re-fetch or
      repair; verify also names extras even with zero locked
      packages, empty directories included.  import <name>
      then resolves to the verified
      .onx/packages/<name>/<name>.onx only when the importing
      tree's own onx.toml declares <name>: importing a
      transitive or sibling package the importer never
      declared is an explicit ghost-dependency error, and a
      local module with the same name is an explicit
      ambiguity.  onx pkg verify re-checks manifest, lock,
      sources and installed hashes and writes nothing.  LSP
      does not resolve packages yet: a package import there
      reports the missing module explicitly until that slice
      wires it.
  onx emit-rust <file.onx> [--tests] [--unchecked-overflow]
      Print the generated Rust (final program, or test runner with --tests).
  onx emit-ui <file.onx>
      Print the generated single-file UI (HTML/CSS/JS, transitional stage).
      Building a file with a ui block produces that HTML file instead of a
      native binary; embedded tests still run first, mandatorily.
  onx --version
  Any command above except lsp also accepts --format json
  (before or after the command): one structured
  diagnostic envelope (schema 1.0, stable ONX- codes, English/Arabic
  messages, spans, fixes) on stdout, human output on stderr, and
  the same exit code as the text form.  emit-rust/emit-ui put the
  generated text in the envelope's "output" field.
"""



def _as_written_path(path):
    """Display form for a path with no name of its own, or None.

    ``.``, ``./``, ``..``, ``../``, ``./../`` and the root
    ``/`` name no file: resolving them through abspath gave
    the basename of whatever directory the caller stood in
    (or its parent), so the same command from two directories
    produced different JSON bytes.  They display exactly as
    the user wrote them -- deterministic, and honest about
    what was named.  Any root-only spelling (``/``, ``//``,
    a Windows drive root) displays as ``/``.  The same holds
    for any path whose last component is ``.`` or ``..``
    (``a/..``, ``a/.``): its resolved basename is still a
    directory the caller happened to stand in or above.
    """
    if not path:
        return None
    normalized = path.replace("\\", "/")
    if not normalized.strip("/") \
            or re.fullmatch(r"[A-Za-z]:/+", normalized):
        return "/"
    parts = [part for part in normalized.split("/") if part]
    if parts and parts[-1] in (".", ".."):
        return path
    return None


def _display_path(path, entry_dir, entry_path=None):
    """Stable display form of a path for JSON diagnostics.

    Relative to the entry file's directory (``main.onx``,
    ``helper.onx``) regardless of the caller's cwd or of how the
    path was spelled on the command line, ``stdlib/<name>`` for
    the tool's library, and the plain basename for anything
    outside the entry tree -- never an absolute path, so the same
    project produces byte-identical JSON from any directory.
    A nameless path (``./``, ``../``, ``/``) displays as
    written; it has no basename that is not the caller's cwd.
    """
    if not path:
        return path
    written = _as_written_path(path)
    if written is not None:
        return written
    if _is_stdlib_path(path) and not (
            entry_path and os.path.realpath(path)
            == os.path.realpath(entry_path)):
        return "stdlib/" + os.path.basename(path)
    absolute = _long_path(os.path.abspath(path))
    base = _long_path(os.path.abspath(entry_dir)) \
        if entry_dir else entry_dir
    try:
        rel = os.path.relpath(absolute, base)
    except ValueError:
        rel = os.path.basename(absolute)
    if rel == ".." or rel.startswith(".." + os.sep):
        # Spelling mismatch (8.3 short vs long, a symlinked
        # entry dir) can make a file inside the tree look
        # outside it; the resolved spelling decides only
        # then, so an alias path that already relativizes
        # keeps its as-given name (alias-span policy).
        try:
            resolved = os.path.relpath(
                _canonical_path(os.path.realpath(absolute)),
                _canonical_path(os.path.realpath(base)))
        except ValueError:
            resolved = rel
        rel = resolved if not (
            resolved == ".."
            or resolved.startswith(".." + os.sep)) \
            else os.path.basename(absolute)
    return rel.replace(os.sep, "/") or "."


_PATH_START_RE = re.compile(
    # Not after ~ or . either: ``~/.cargo/bin`` and
    # ``../main.onx`` are already deterministic display forms.
    r"(?<![\w./\\~-])"
    r"(?:[A-Za-z]:\\|\\\\|/)"
    r"(?=[\w.+@%~\u0600-\u06ff\udc80-\udcff-])")
_PATH_DELIMITERS = ";,)]}\n\u061b\u060c\u061f"


def _path_display(candidate, roots):
    """Display form of one absolute path candidate.

    Under a known root (entry dir, stdlib) at a component
    boundary it becomes root-display + relative path -- the
    entry dir ``.../proj`` must not eat the head of a sibling
    ``.../proj out/no such``.  Anything else becomes its
    basename (last segment, spaces included), so the same
    project produces the same bytes from any directory, on
    any machine, whatever the caller's cwd or home is.
    """
    normalized = _long_path(candidate).replace(
        "\\", "/").rstrip("/")
    for root, display in sorted(
            roots, key=lambda r: len(r[0] or ""), reverse=True):
        if not root or root == os.sep:
            continue
        root_norm = _long_path(root).replace(
            "\\", "/").rstrip("/")
        if normalized == root_norm:
            return display.rstrip("/") or "."
        if normalized.startswith(root_norm + "/"):
            return display + normalized[len(root_norm) + 1:]
    base = normalized.rsplit("/", 1)[-1]
    return base or "."


def _scrub_unquoted(segment, roots, known):
    """Scrub paths in one unquoted segment of a message.

    Exact known paths (entry file, output path and its parent,
    the diagnostic's own file) are replaced whole, spaces and
    all, longest first.  Remaining absolute-path candidates are
    extended across spaces only while the next word still looks
    like path (it contains a separator, or the word after it
    does, or the candidate runs to the end of a ``: path``
    tail), so ``/var/my dir/no such`` at the end of an output
    message scrubs to ``no such`` while ``at /var/my
    dir/helper.onx is not a regular file`` stops before the
    prose and scrubs to ``helper.onx``.
    """
    for path, display in sorted(
            known, key=lambda k: len(k[0] or ""), reverse=True):
        if not path:
            continue
        long_form = _long_path(path)
        for variant in {path, path.replace(os.sep, "/"),
                        long_form,
                        long_form.replace(os.sep, "/")}:
            # The lookahead also refuses a following space-word
            # containing a separator: ``/tmp/x/proj`` inside
            # ``/tmp/x/proj out/no`` is a sibling directory with
            # a space in its name, not the known path itself.
            pattern = re.compile(
                r"(?<![\w./\\-])" + re.escape(variant) +
                r"(?![\w.\-])(?! [^\s/\\]*[/\\])")
            segment = pattern.sub(lambda _m, d=display: d, segment)
    out, pos = [], 0
    while True:
        match = _PATH_START_RE.search(segment, pos)
        if match is None:
            out.append(segment[pos:])
            break
        start = match.start()
        # Initial chunk: to whitespace or a delimiter.
        end = start
        while end < len(segment) and segment[end] not in " \t" \
                and segment[end] not in _PATH_DELIMITERS:
            end += 1
        candidate = segment[start:end]
        if candidate.startswith("//"):
            # A URL or protocol-relative reference, not a path.
            out.append(segment[pos:end])
            pos = end
            continue
        if candidate.count("/") + candidate.count("\\") < 2 \
                and not re.match(r"[A-Za-z]:\\", candidate):
            # A lone /segment is division or a fragment, not a
            # path worth scrubbing (``a / b``, ``/ int``).
            out.append(segment[pos:end])
            pos = end
            continue
        # Extend across spaces while the path continues.
        while end < len(segment) and segment[end] == " ":
            rest = segment[end + 1:]
            if not rest or rest.startswith("/ "):
                break
            word_end = 0
            while word_end < len(rest) \
                    and rest[word_end] not in " \t" \
                    and rest[word_end] not in _PATH_DELIMITERS:
                word_end += 1
            word = rest[:word_end]
            after = rest[word_end:]
            next_word = ""
            if after.startswith(" "):
                tail = after[1:]
                next_end = 0
                while next_end < len(tail) \
                        and tail[next_end] not in " \t" \
                        and tail[next_end] not in _PATH_DELIMITERS:
                    next_end += 1
                next_word = tail[:next_end]
            tail_to_end = (
                segment[:start].rstrip().endswith(":")
                and ";" not in rest and "\n" not in rest
                and " / " not in segment[start:])
            if "/" in word or "\\" in word \
                    or "/" in next_word or "\\" in next_word \
                    or candidate.endswith(("/", "\\")) \
                    or tail_to_end \
                    or (not after and " " in candidate) \
                    or (after[:1] in _PATH_DELIMITERS
                        and " " in candidate):
                end = end + 1 + word_end
                candidate = segment[start:end]
                if tail_to_end and not after:
                    break
                continue
            break
        # Trailing sentence punctuation is not part of the path.
        trimmed = candidate.rstrip(".,:!?")
        end -= len(candidate) - len(trimmed)
        candidate = trimmed
        out.append(segment[pos:start])
        out.append(_path_display(candidate, roots))
        pos = end
    return "".join(out)


def _scrub_paths(text, roots, known=(), quoted_known=()):
    """Replace absolute paths in a message with display form.

    No rewriting inside quoted literals, ever: a user literal
    (dict key, test name, contract comparison, counterexample
    string) that contains a path -- even this project's own
    entry-dir path -- survives verbatim, in both halves, so
    the envelope for a given source is byte-identical wherever
    the project lives.  The one exception is a compiler path
    slot: templates quote it (``_path_slot``, so a path with
    " / " plus Arabic cannot pose as the bilingual separator)
    and mark the exact path in the diagnostic's
    ``scrub_paths``; ``quoted_known`` carries those
    (path, display) pairs, and a double-quoted span whose
    unescaped content is exactly a marked path -- nothing
    more, nothing less -- becomes the quoted display form.
    A user literal is never marked, so it stays verbatim even
    when its text happens to equal a path.  Roots are only
    the entry directory and the stdlib: cwd, home and
    tool-dir roots made the bytes depend on where the caller
    happened to stand.
    """
    if not isinstance(text, str):
        return text
    marked = {}
    for path, display in quoted_known:
        if path and display is not None:
            marked[str(path)] = display
            marked[str(path).replace(os.sep, "/")] = display
    spans = diagnostics._quoted_spans(text)
    parts, pos = [], 0
    for start, end in spans:
        parts.append(_scrub_unquoted(text[pos:start], roots, known))
        span = text[start:end]
        if marked and len(span) >= 2 and span[0] == '"' \
                and span[-1] == '"':
            inner = diagnostics._unquote_literal_content(
                span[1:-1])
            if inner in marked:
                span = diagnostics.quote_literal(marked[inner])
        parts.append(span)
        pos = end
    parts.append(_scrub_unquoted(text[pos:], roots, known))
    return "".join(parts)


def _json_safe(value):
    """Replace lone surrogates so the envelope is valid JSON.

    A filename that is not valid UTF-8 arrives in argv as
    surrogateescape characters; dumping them raw produced
    invalid UTF-8 bytes on stdout, not JSON.  Each undecodable
    byte becomes U+FFFD in the envelope (the human stderr line
    keeps the original bytes).
    """
    if isinstance(value, str):
        return re.sub(r"[\ud800-\udfff]", "\ufffd", value)
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {_json_safe(k): _json_safe(v)
                for k, v in value.items()}
    return value


def _verify_machine_fix(diag, real_file, source_text, sink):
    """Recompile the fixed program; True only if it now compiles.

    This is the actual verification behind ``machine_applicable``:
    a candidate fix that fails, or that trades this diagnostic
    for a new error (mut with a literal caller, a closer inside a
    comment, deleting a shared import line), is downgraded to
    ``manual`` by the caller.  Compile-level only -- no embedded
    tests or program code run here.
    """
    global _diag_sink
    # `onx check <dir>` records the entry each diagnostic came
    # through; the sink path itself is the directory there.
    entry = sink.get("diag_entries", {}).get(id(diag)) \
        or sink.get("path")
    if not entry or not real_file or not _is_regular_file(entry):
        return False
    if _is_stdlib_path(real_file) and os.path.realpath(real_file) \
            != os.path.realpath(entry):
        return False  # never offer to edit the library
    data = source_text.encode("utf-8", "surrogateescape")
    edits = []
    for (e_line, e_col, e_end_line, e_end_col, replacement) \
            in diag.edits:
        start = diagnostics._position(source_text, e_line, e_col)[0]
        end = diagnostics._position(
            source_text, e_end_line, e_end_col)[0]
        edits.append((start, end, replacement))
    for start, end, replacement in sorted(edits, reverse=True):
        data = data[:start] + replacement.encode("utf-8") + data[end:]
    fixed = data.decode("utf-8", "surrogateescape") \
        .replace("\r\n", "\n").replace("\r", "\n")
    entry_dir = os.path.dirname(os.path.abspath(entry))
    if os.path.realpath(real_file) == os.path.realpath(entry):
        entry_source, overrides = fixed, {}
    else:
        raw = _read_regular_bytes(entry)
        if raw is None:
            return False
        entry_source = raw.decode("utf-8", "surrogateescape") \
            .replace("\r\n", "\n").replace("\r", "\n")
        overrides = {os.path.realpath(real_file): fixed}
    saved_sink, _diag_sink = _diag_sink, None
    try:
        # A check fix is verified under check semantics (same
        # declared prover budget / --fast skip), not by silently
        # spending the build budget inside a fast check.
        check_kwargs = {}
        if sink.get("command") == "check":
            check_kwargs = {
                "contract_budget": CHECK_CONTRACT_BUDGET_SECONDS,
                "skip_contracts": bool(sink.get("check_fast")),
                "check_mode": True}
        compiler = Compiler(
            entry_source,
            overflow_checks=sink.get("overflow_checks", True),
            base_dir=entry_dir, source_overrides=overrides,
            **check_kwargs)
        if compiler.ui is not None:
            generate_ui_html(compiler)
        else:
            _assert_no_unsafe(
                compiler.generate(include_tests=False))
    except Exception:  # noqa: BLE001 - any failure downgrades
        return False
    finally:
        _diag_sink = saved_sink
    return True


def _emit_json_envelope(command, rc, output=None):
    """Print the section-3 envelope for a --format json run.

    The envelope is written as UTF-8 bytes directly, never
    through the locale encoding: under ``LC_ALL=C`` with UTF-8
    mode off, ``print`` of the Arabic messages raised
    UnicodeEncodeError and no envelope was emitted at all.
    Lone surrogates (a filename that is not valid UTF-8) become
    U+FFFD via _json_safe, so stdout is always valid JSON.
    """
    sink = _diag_sink or {"diagnostics": [], "contracts": None}
    entry = sink.get("path")
    # A nameless entry (``./``, ``../``, ``/``) has no entry
    # directory of its own: dirname(abspath("./")) is the
    # caller's cwd (or its parent), and using it as a scrub
    # root or display base leaked that directory's name into
    # the envelope.  It displays as written, with no root.
    entry_dir = os.path.dirname(os.path.abspath(entry)) \
        if entry and _as_written_path(entry) is None else None
    tool_dir = os.path.dirname(os.path.abspath(__file__))
    # Determinism: roots are only the stdlib and the entry
    # file's directory.  cwd/home/tool-dir roots made the same
    # envelope's bytes depend on where the caller stood and
    # where the tool was installed; a path outside the entry
    # tree now always reduces to its basename.
    roots = [(os.path.join(tool_dir, "stdlib"), "stdlib/")]
    if entry_dir:
        roots.append((entry_dir, ""))

    def display_of(path):
        if not path:
            return None
        written = _as_written_path(path)
        if written is not None:
            return written
        if entry_dir is None and not _is_stdlib_path(path):
            return os.path.basename(path.rstrip("/\\")) or "."
        return _display_path(path, entry_dir or tool_dir, entry)

    # Exact known paths scrub whole, spaces included: the
    # entry file, the output path and its parent directory
    # (an output path with spaces must not scrub to a partial
    # prefix plus a leaked tail).
    known_base = []

    def add_known(lst, path, display):
        if not path or not display:
            return
        # An identity pair (``./`` displaying as ``./``) needs
        # no rewriting, and a nameless pattern like ``.`` or
        # ``/`` must never be a scrub key: it matches inside
        # unrelated text.  The absolute form still maps to
        # the display, so a message naming the resolved
        # directory scrubs to the as-written form.
        if path != display:
            lst.append((path, display))
        absolute = os.path.abspath(path)
        if absolute != path and absolute != display:
            lst.append((absolute, display))

    add_known(known_base, entry, display_of(entry))
    output_path = sink.get("output")
    if output_path:
        add_known(known_base, output_path, display_of(output_path))
        # A nameless output (``-o ./``, ``-o ../``, ``-o /``)
        # gets no parent knowns: its parent is the caller's
        # cwd or above it, and the old given-parent key
        # (``.`` -> the parent directory's basename) rewrote
        # the dot in ``./`` itself, leaking that name.  The
        # output as written, plus its absolute form above,
        # is the whole deterministic display.
        if _as_written_path(output_path) is None:
            parent = os.path.dirname(
                os.path.abspath(output_path))
            add_known(known_base, parent, display_of(parent))
            given_parent = os.path.dirname(output_path)
            if given_parent \
                    and _as_written_path(given_parent) is None:
                add_known(known_base, given_parent,
                          display_of(parent))
    # Only a real command names the envelope: an unknown word
    # (``--format build main.onx`` consumed the command as the
    # format value, leaving the filename first) is not a command
    # and must not be reported -- or leak a path -- as one.
    if command not in ("build", "run", "test", "check", "fmt",
                       "lsp", "pkg", "emit-rust", "emit-ui",
                       "--version",
                       "--help", "-h", "help", ""):
        command = ""
    sources = {}

    def load_source(real_file, display):
        if display not in sources:
            raw = _read_regular_bytes(real_file)
            if raw is not None:
                # surrogateescape keeps byte offsets exact for
                # a file that is not valid UTF-8.
                sources[display] = (
                    raw.decode("utf-8", "surrogateescape"), raw)
        return sources.get(display)

    for diag in sink["diagnostics"]:
        if diag.file is None and diag.line is not None:
            diag.file = entry
        real_file = diag.file
        display = display_of(real_file)
        diag.file = display
        # Related positions keep their own file: None means the
        # entry file (a requires call site in main while the
        # contract is in an imported module), resolved here to
        # the entry display form and its source, never to the
        # primary span's file.
        related = []
        for entry_r in diag.related:
            r_line, r_col, label_en, label_ar = entry_r[:4]
            r_real = entry_r[4] if len(entry_r) > 4 else real_file
            if r_real is None:
                r_real = entry
            r_display = display_of(r_real)
            if r_real and r_display:
                load_source(r_real, r_display)
            related.append((r_line, r_col, label_en, label_ar,
                            r_display))
        diag.related = related
        # The file as spelled on the command line / as recorded
        # (``../main.onx``) is scrubbed to its display form too,
        # so the envelope does not vary with the caller's cwd.
        # Quoted user literals are never rewritten (see
        # _scrub_paths); known compiler paths scrub whole.
        diag_known = list(known_base)
        add_known(diag_known, real_file, display)
        # Quoted compiler path slots the template marked (see
        # _path_slot): each becomes its quoted display form.
        quoted_known = [
            (marked, display_of(marked))
            for marked in getattr(diag, "scrub_paths", [])]
        diag.message_en = _scrub_paths(
            diag.message_en, roots, diag_known, quoted_known)
        diag.message_ar = _scrub_paths(
            diag.message_ar, roots, diag_known, quoted_known)
        diag.fix_en = _scrub_paths(
            diag.fix_en, roots, diag_known, quoted_known)
        diag.fix_ar = _scrub_paths(
            diag.fix_ar, roots, diag_known, quoted_known)
        for key, value in list(diag.data.items()):
            if isinstance(value, str):
                diag.data[key] = _scrub_paths(
                    value, roots, diag_known, quoted_known)
        if "detail" in diag.data:
            diag.data["detail"] = diag.message_en
        if "file" in diag.data and display:
            diag.data["file"] = display
        if real_file and diag.line is not None:
            loaded = load_source(real_file, display)
            if loaded is not None:
                text, raw = loaded
                diag.enrich(display, text, raw)
                if diag.fix_kind == "machine_applicable" and not \
                        _verify_machine_fix(diag, real_file, text,
                                            sink):
                    diag.fix_kind = "manual"
                    diag.edits = []
    contracts = sink.get("contracts")
    # Invariant (design section 3.1): contracts absent always
    # names "contracts" in checks_skipped -- for
    # --help/--version/usage errors too.  `onx check` declares
    # its own list because it always skips embedded tests, and
    # "contracts" there means verification was skipped
    # (--fast) or did not complete for every entry; counts then
    # cover the entries that completed.  Other commands keep
    # the 5.0 form: contracts present means [].
    checks_skipped = sink.get("checks_skipped")
    if checks_skipped is None:
        checks_skipped = [] if contracts is not None \
            else ["contracts"]
    doc = diagnostics.envelope(
        command, VERSION, sink["diagnostics"], ok=(rc == 0),
        contracts=contracts, checks_skipped=checks_skipped,
        output=output,
        sources={name: text for name, (text, _raw)
                 in sources.items()})
    payload = json.dumps(_json_safe(doc), ensure_ascii=False,
                         indent=2, sort_keys=False) + "\n"
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(payload.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(payload)
def _cli_token_display(token):
    """A CLI token for a diagnostic message, path-scrubbed.

    Usage messages used to embed the raw argv repr, whose
    quoted absolute paths (spaces included) the envelope
    scrubber must not rewrite inside quotes -- so they leaked
    and broke byte determinism.  A path-like token reduces to
    its basename at construction; a plain word stays as-is.
    """
    if "/" in token or "\\" in token:
        return re.split(r"[/\\]", token.rstrip("/\\"))[-1] \
            or token
    return token


def main(argv):
    global _diag_sink
    # Human output is UTF-8 whatever the locale says: under
    # LC_ALL=C with UTF-8 mode off, printing an Arabic fix to
    # stderr (or generated Rust with Arabic literals to stdout)
    # raised UnicodeEncodeError instead of the diagnostic.
    # surrogateescape keeps an undecodable filename's original
    # bytes on stderr; the JSON envelope sanitizes them itself.
    # newline="\n" keeps output LF-only on Windows too, where
    # text mode would otherwise translate to CRLF and change
    # the JSON/text bytes callers compare.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8",
                               errors="surrogateescape",
                               newline="\n")
        except (AttributeError, ValueError, OSError):
            pass
    # --format may appear anywhere before `--` (program args after
    # -- are the program's, never ours), including before the
    # command: ``onx --format json build main.onx``.
    head = argv[:argv.index("--")] if "--" in argv else list(argv)
    tail = argv[len(head):]
    fmt = None
    cleaned = []
    error = None
    i = 0
    while i < len(head):
        if head[i] == "--format" or head[i].startswith("--format="):
            if head[i] == "--format":
                if i + 1 >= len(head):
                    value = None
                    i += 1
                else:
                    value = head[i + 1]
                    i += 2
            else:
                value = head[i][len("--format="):]
                i += 1
            if fmt is not None:
                # A second --format is a usage error, never a
                # silent last-one-wins: ``--format json --format
                # text`` used to emit plain text to a caller that
                # asked for JSON first.
                if error is None:
                    error = ("duplicate --format (give it once, "
                             "text or json)")
                continue
            if value is None:
                error = "--format needs a value (text or json)"
                fmt = ""
            elif value not in ("text", "json"):
                error = (f"invalid --format "
                         f"{_cli_token_display(value)!r} "
                         f"(use text or json)")
                fmt = value
            else:
                fmt = value
        else:
            cleaned.append(head[i])
            i += 1
    if error is not None:
        # A bad --format still gets a coded diagnostic in a JSON
        # envelope (the caller asked for machine-readable output)
        # plus the human line on stderr, exit 2 like every usage
        # error.
        print(f"error: {error}", file=sys.stderr)
        _diag_sink = {"diagnostics": [diagnostics.make_diagnostic(
            error, code="ONX-E7101")], "contracts": None,
            "path": None}
        try:
            _emit_json_envelope(cleaned[0] if cleaned else "", 2)
        finally:
            _diag_sink = None
        return 2
    if fmt is not None and cleaned and cleaned[0] == "lsp" \
            and not (len(cleaned) > 1
                     and cleaned[1] in ("--help", "-h", "help",
                                        "--version")):
        # stdout is the LSP protocol channel; a diagnostic
        # envelope (or plain text) on it would corrupt framing.
        # lsp --help/--version with --format keep the envelope
        # behaviour of check/fmt.
        error = ("--format is not valid with lsp (stdout is the "
                 "language-server protocol channel)")
        print(f"error: {error}", file=sys.stderr)
        if fmt == "json":
            _diag_sink = {"diagnostics": [
                diagnostics.make_diagnostic(error, code="ONX-E7101")],
                "contracts": None, "path": None}
            try:
                _emit_json_envelope("lsp", 2)
            finally:
                _diag_sink = None
        return 2
    json_mode = fmt == "json"
    if fmt is not None and not cleaned:
        print("error: --format needs a command (see onx --help)",
              file=sys.stderr)
        if json_mode:
            _diag_sink = {"diagnostics": [
                diagnostics.make_diagnostic(
                    "command-line usage error: --format without a "
                    "command", code="ONX-E7101")],
                "contracts": None, "path": None}
            try:
                _emit_json_envelope("", 2)
            finally:
                _diag_sink = None
        return 2
    if json_mode:
        _diag_sink = {"diagnostics": [], "contracts": None,
                      "path": None}
    try:
        rc, output = _main_inner(cleaned + tail, json_mode)
    finally:
        sink, _diag_sink = _diag_sink, None
    if json_mode:
        _diag_sink = sink
        try:
            _emit_json_envelope(sink.get("command", ""), rc, output)
        finally:
            _diag_sink = None
    return rc


def _main_inner(argv, json_mode):
    if not argv or argv[0] in ("-h", "--help", "help"):
        if argv and len(argv) > 1:
            # --help takes no arguments, exactly like --version:
            # ``--help junk`` used to print usage and succeed
            # while ``--version junk`` was a usage error.
            if _diag_sink is not None:
                _diag_sink["command"] = argv[0]
            _report_error(
                USAGE,
                message="command-line usage error: "
                        f"{argv[0]} takes no arguments: "
                        f"{_cli_token_display(argv[1])!r}",
                code="ONX-E7101")
            return 2, None
        if json_mode and argv:
            if _diag_sink is not None:
                _diag_sink["command"] = argv[0]
            return 0, USAGE
        print(USAGE)
        return 0, None
    # --version takes no arguments: --format was already stripped
    # by main, so anything left beside it is junk, in JSON mode
    # too (``--version junk --format json`` used to succeed).
    if argv[0] == "--version" and len(argv) == 1:
        if json_mode:
            if _diag_sink is not None:
                _diag_sink["command"] = "--version"
            return 0, f"onx (ONYX) {VERSION}\n"
        print(f"onx (ONYX) {VERSION}")
        return 0, None
    cmd, rest = argv[0], list(argv[1:])
    if _diag_sink is not None:
        _diag_sink["command"] = cmd
    program_args = []
    fmt_dash_path = None
    if "--" in rest:
        i = rest.index("--")
        if cmd == "fmt":
            # ``fmt [--write|--check|--diff] -- <file>``: the
            # one token after ``--`` is the file name even when
            # it starts with ``-`` (or spells a flag); flags
            # before it are still fmt flags, and a second path
            # on either side is a usage error below.
            after = rest[i + 1:]
            if len(after) != 1:
                _report_error(
                    "error: fmt -- needs exactly one file name "
                    "after it",
                    code="ONX-E7101")
                return 2, None
            fmt_dash_path = after[0]
            rest = rest[:i]
        else:
            program_args = rest[i + 1:]
            rest = rest[:i]
    # Strip --format (already parsed in main).
    cleaned = []
    i = 0
    while i < len(rest):
        if rest[i] == "--format":
            i += 2
        elif rest[i].startswith("--format="):
            i += 1
        else:
            cleaned.append(rest[i])
            i += 1
    rest = cleaned
    if program_args and cmd != "run":
        _report_error("error: -- <program args> is only valid with run",
                      code="ONX-E7101")
        return 2, None
    if "--" in argv and cmd != "run" and not program_args \
            and fmt_dash_path is None:
        # A bare trailing -- with no program args was also an
        # error before 5.0 for non-run commands.
        _report_error("error: -- <program args> is only valid with run",
                      code="ONX-E7101")
        return 2, None
    if cmd == "check":
        # `onx check --help` / `--version` are help/version,
        # never a missing file named --help.  They take no
        # other arguments; combining them with a path or a
        # flag is a usage error (exit 2), as is repeating
        # --fast/--deny-warnings (documented in --help).
        if rest in (["--help"], ["-h"], ["help"]):
            if json_mode:
                return 0, USAGE
            print(USAGE)
            return 0, None
        if rest == ["--version"]:
            if json_mode:
                return 0, f"onx (ONYX) {VERSION}\n"
            print(f"onx (ONYX) {VERSION}")
            return 0, None
        for token in ("--help", "-h", "help", "--version"):
            if token in rest:
                _report_error(
                    "error: check --help/--version take no "
                    "other arguments",
                    code="ONX-E7101")
                return 2, None
        for flag in ("--fast", "--deny-warnings"):
            if rest.count(flag) > 1:
                _report_error(
                    f"error: duplicate {flag} (give it once)",
                    code="ONX-E7101")
                return 2, None
    if cmd == "fmt":
        if rest in (["--help"], ["-h"], ["help"]):
            if json_mode:
                return 0, USAGE
            print(USAGE)
            return 0, None
        if rest == ["--version"]:
            if json_mode:
                return 0, f"onx (ONYX) {VERSION}\n"
            print(f"onx (ONYX) {VERSION}")
            return 0, None
        for token in ("--help", "-h", "help", "--version"):
            if token in rest:
                _report_error(
                    "error: fmt --help/--version take no "
                    "other arguments",
                    code="ONX-E7101")
                return 2, None
        unknown = [t for t in rest if t.startswith("-")
                   and t not in ("--write", "--check", "--diff")]
        if unknown:
            _report_error(
                f"error: unknown fmt flag "
                f"{_cli_token_display(unknown[0])!r} (fmt takes "
                f"--write, --check or --diff)",
                code="ONX-E7101")
            return 2, None
        fmt_modes = [t for t in rest
                     if t in ("--write", "--check", "--diff")]
        if len(fmt_modes) > 1:
            _report_error(
                "error: fmt takes at most one of "
                "--write/--check/--diff, given once",
                code="ONX-E7101")
            return 2, None
    if cmd == "lsp":
        if rest in (["--help"], ["-h"], ["help"]):
            if json_mode:
                return 0, USAGE
            print(USAGE)
            return 0, None
        if rest == ["--version"]:
            if json_mode:
                return 0, f"onx (ONYX) {VERSION}\n"
            print(f"onx (ONYX) {VERSION}")
            return 0, None
        for token in ("--help", "-h", "help", "--version"):
            if token in rest:
                _report_error(
                    "error: lsp --help/--version take no "
                    "other arguments",
                    code="ONX-E7101")
                return 2, None
    if cmd == "pkg":
        if rest in (["--help"], ["-h"], ["help"]):
            if json_mode:
                return 0, USAGE
            print(USAGE)
            return 0, None
        if rest == ["--version"]:
            if json_mode:
                return 0, f"onx (ONYX) {VERSION}\n"
            print(f"onx (ONYX) {VERSION}")
            return 0, None
        if len(rest) not in (1, 2) or rest[0] not in (
                "lock", "install", "verify") or \
                (len(rest) == 2 and rest[1].startswith("-")):
            _report_error(
                "error: usage: onx pkg lock|install|verify [dir]",
                code="ONX-E7101")
            return 2, None
        root = rest[1] if len(rest) == 2 else "."
        if _diag_sink is not None:
            _diag_sink["path"] = root
        if json_mode:
            # Human summary goes in the envelope's output field,
            # never mixed into stdout beside the envelope.
            import io
            captured = io.StringIO()
            old_stdout, sys.stdout = sys.stdout, captured
            try:
                rc = cmd_pkg(rest[0], root)
            finally:
                sys.stdout = old_stdout
            text = captured.getvalue()
            return rc, text if rc == 0 else None
        return cmd_pkg(rest[0], root), None
    overflow_checks = True
    if "--unchecked-overflow" in rest:
        overflow_checks = False
        rest.remove("--unchecked-overflow")
    if _diag_sink is not None:
        _diag_sink["overflow_checks"] = overflow_checks
    quiet = False
    if "--quiet" in rest:
        quiet = True
        rest.remove("--quiet")
    include_tests = False
    if "--tests" in rest:
        include_tests = True
        rest.remove("--tests")
    check_fast = False
    if "--fast" in rest:
        check_fast = True
        rest.remove("--fast")
    fmt_mode = "print"
    for flag, mode in (("--write", "write"), ("--check", "check"),
                       ("--diff", "diff")):
        if flag in rest:
            fmt_mode = mode
            rest.remove(flag)
    deny_warnings = False
    if "--deny-warnings" in rest:
        deny_warnings = True
        rest.remove("--deny-warnings")
    output = None
    if "-o" in rest:
        i = rest.index("-o")
        if i + 1 >= len(rest):
            _report_error("error: -o needs an output path",
                          code="ONX-E7101")
            return 2, None
        output = rest[i + 1]
        del rest[i:i + 2]
    if cmd not in ("build", "run", "test", "check", "fmt", "lsp",
                   "emit-rust", "emit-ui") or len(rest) != (
            0 if fmt_dash_path is not None or cmd == "lsp" else 1):
        _report_error(USAGE, message="command-line usage error: "
                      f"unknown command or wrong arguments: "
                      f"{' '.join(_cli_token_display(t) for t in argv)!r}",
                      code="ONX-E7101")
        return 2, None
    if include_tests and cmd != "emit-rust":
        _report_error("error: --tests is only valid with emit-rust",
                      code="ONX-E7101")
        return 2, None
    if quiet and cmd not in ("build", "run"):
        _report_error("error: --quiet is only valid with build/run",
                      code="ONX-E7101")
        return 2, None
    if not overflow_checks and cmd not in ("build", "run", "emit-rust"):
        _report_error("error: --unchecked-overflow is not valid here",
                      code="ONX-E7101")
        return 2, None
    if output is not None and cmd != "build":
        _report_error("error: -o is only valid with build",
                      code="ONX-E7101")
        return 2, None
    if check_fast and cmd != "check":
        _report_error("error: --fast is only valid with check",
                      code="ONX-E7101")
        return 2, None
    if fmt_mode != "print" and cmd != "fmt":
        _report_error(
            f"error: --{fmt_mode} is only valid with fmt",
            code="ONX-E7101")
        return 2, None
    if deny_warnings and cmd != "check":
        _report_error(
            "error: --deny-warnings is only valid with check",
            code="ONX-E7101")
        return 2, None
    path = fmt_dash_path if fmt_dash_path is not None \
        else rest[0] if rest else None
    if _diag_sink is not None:
        # Recorded before output validation so the envelope's
        # display forms are relative to the entry file, never
        # to the caller's cwd.
        _diag_sink["path"] = path
        if output is not None:
            _diag_sink["output"] = output
    if output is not None:
        import stat as _stat
        if not output or os.path.isdir(output):
            _report_error(
                f"error: output path is not a file: "
                f"{_path_slot(output)}",
                code="ONX-E7001", file=output,
                data={"file": output}, scrub_paths=[output])
            return 1, None
        if os.path.exists(output) and not _stat.S_ISREG(
                os.stat(output).st_mode):
            _report_error(
                f"error: output path is not a regular file: "
                f"{_path_slot(output)}",
                code="ONX-E7001", file=output, data={"file": output},
                scrub_paths=[output])
            return 1, None
        if _same_path(output, rest[0]):
            _report_error("error: output path is the source file itself",
                          code="ONX-E7001", file=output,
                          data={"file": output})
            return 1, None
        parent = os.path.dirname(os.path.abspath(output))
        if not os.path.isdir(parent):
            _report_error(
                f"error: output directory does not exist: "
                f"{_path_slot(parent)}",
                code="ONX-E7001", file=output, data={"file": output},
                scrub_paths=[parent])
            return 1, None
    captured = None
    saved_fd = None
    old_stdout = sys.stdout
    try:
        if json_mode and cmd in ("emit-rust", "emit-ui", "fmt"):
            import io
            captured = io.StringIO()
            sys.stdout = captured
        elif json_mode:
            # Human and program output to stderr at the fd level,
            # so child processes inherit it too; stdout stays the
            # envelope alone.  Exit codes are unchanged.
            sys.stdout.flush()
            saved_fd = os.dup(1)
            os.dup2(2, 1)
        try:
            if cmd == "build":
                rc = cmd_build(path, output, overflow_checks,
                               quiet=quiet)
            elif cmd == "run":
                rc = cmd_run(path, overflow_checks, quiet=quiet,
                             program_args=program_args)
            elif cmd == "test":
                rc = cmd_test(path)
            elif cmd == "check":
                rc = cmd_check(path, fast=check_fast,
                               deny_warnings=deny_warnings)
            elif cmd == "fmt":
                rc = cmd_fmt(path, fmt_mode)
            elif cmd == "lsp":
                rc = cmd_lsp()
            elif cmd == "emit-rust":
                rc = cmd_emit_rust(path, include_tests, overflow_checks)
            else:
                rc = cmd_emit_ui(path)
        except OnyxError as e:
            print(f"error: {e}", file=sys.stderr)
            _record_diagnostic(e.diagnostic)
            rc = 1
        except FileNotFoundError as e:
            missing = e.filename or path
            print(f"error: file not found: {_path_slot(missing)}",
                  file=sys.stderr)
            _record_diagnostic(diagnostics.make_diagnostic(
                f"file not found: {_path_slot(missing)}",
                code="ONX-E7001", file=missing,
                data={"file": missing}, scrub_paths=[missing]))
            rc = 1
        except (UnicodeDecodeError, IsADirectoryError, PermissionError,
                NotADirectoryError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            _record_diagnostic(diagnostics.make_diagnostic(
                f"{e.strerror or 'I/O error'}: "
                f"{_path_slot(e.filename or path)}",
                code="ONX-E7001", file=path,
                scrub_paths=[e.filename or path],
                data={"file": path}))
            rc = 1
        except Exception as e:  # noqa: BLE001
            if not json_mode:
                raise
            # JSON mode must always emit a parseable envelope;
            # an unexpected compiler failure is our bug, named so.
            print(f"error: internal compiler error: {e}",
                  file=sys.stderr)
            _record_diagnostic(diagnostics.make_diagnostic(
                f"internal compiler error: {type(e).__name__}: {e} "
                f"(this is a compiler bug; please report it with "
                f"the source file)",
                code="ONX-E9001", file=path))
            rc = 1
    finally:
        if captured is not None:
            sys.stdout = old_stdout
        if saved_fd is not None:
            sys.stdout.flush()
            os.dup2(saved_fd, 1)
            os.close(saved_fd)
    if captured is not None:
        text = captured.getvalue()
        # fmt --check exits 1 with the diff as its output; the
        # envelope carries it like a successful print.
        if rc == 0 or cmd == "fmt":
            return rc, text
        if text:
            sys.stderr.write(text)
    return rc, None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
