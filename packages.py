#!/usr/bin/env python3
"""Local locked packages for ONYX (milestone 5 slice 5.4 preparation).

Preparation only, built locally before 5.0-5.3 close
VERIFIED_SUCCESS (see PLAN.md); the official 5.4 state stays
NOT_STARTED and the owner decisions in MILESTONE5-DESIGN.md
section 7 are NOT settled by this module.  The safe defaults
implemented here, each declared rather than silent:

- Local path sources only.  No network code exists in this
  module at all: a dependency naming a url/git/registry source
  is rejected explicitly (ONX-E7404), never fetched.
- Exact version pins only (strict X.Y.Z) in the manifest; no
  ranges, so resolution never chooses a version silently.  A
  conflict (two requesters, two versions or two sources) is an
  explicit error naming both requesters and both pins.
- ``onx.lock`` records one resolved version per dependency, its
  local source relative to the project root, the SHA-256 of
  every file and a package digest over them.  Build/check read
  the lock only: a manifest changed without ``onx pkg lock``
  is a stale-lock error, and any byte changed in a source, the
  lock, or the installed copy is a hash error before any build.
  Nothing is re-fetched or repaired silently.
- No install/build scripts: a package is ``onx.toml`` plus
  ``.onx`` files only.  Any other file (a script included) is
  rejected by name before anything is copied, and nothing in a
  package is ever executed at lock/install time.  Symlinks
  inside a package are rejected, so a package cannot smuggle
  in a file from outside itself.
- Every package passes the language check (the caller's
  check_fn) at lock and at install, from the staged copy that
  will actually be used; a package that fails is not installed
  and a previous installed tree is left untouched.  Each file
  is checked as an imported module, never as an entry: a
  top-level print, a ui block, a ``def main`` or a ``main.onx``
  inside a package is refused at lock/install.  Declared
  limit: embedded tests are type-checked but NOT run at
  lock/install (nothing in a package is ever executed there);
  a failing embedded test is caught mandatorily at the first
  build/run/test of a program importing the package, before
  any artifact is produced.
- No ghost dependencies: the root may import only packages
  declared in the root manifest, and a package may import
  only packages declared in its own manifest (plus its own
  internal modules and the stdlib).  Importing a transitive
  or sibling package that the importer's manifest does not
  declare is an explicit error, even when that package is
  locked and installed for someone else.  A package file
  named after a stdlib module (``text.onx`` and friends) is
  refused, so a package cannot shadow the stdlib.
- Declared limits, all checked from file sizes before the
  bytes are read: at most 256 packages, 1000 files and
  16 MiB per package, 4 MiB per package file, a 256 KiB
  manifest and a 32 MiB lock.  The lock must be byte-for-byte
  the canonical form ``onx pkg lock`` writes: a formatting-
  only edit of the lock is tampering (ONX-E7402), exactly like
  a changed hash, and semantic edits (a bool where an int
  belongs included) are refused, never coerced.
- Install never silently deletes earlier content: unknown
  content in ``.onx`` or in the previous installed tree (a
  stray file, a symlink, a non-package entry) refuses the
  install by name and is left exactly as found; replacing a
  previous package-shaped tree is reported by name.  Verify
  detects extras even with zero locked packages, including
  extra empty directories in the installed tree.

Manifest format (a strict, documented subset of TOML; unknown
sections/keys, duplicates and other value shapes are explicit
errors, never ignored):

    [package]
    name = "app"
    version = "1.0.0"
    edition = 1

    [dependencies]
    greeter = { version = "1.0.0", path = "../greeter" }

A package's entry module is ``<name>.onx`` at its root, so
``import greeter`` resolves to the locked, verified copy under
``.onx/packages/greeter/greeter.onx``.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import unicodedata

MANIFEST_NAME = "onx.toml"
LOCK_NAME = "onx.lock"
INSTALL_DIR = os.path.join(".onx", "packages")
LOCK_VERSION = 1
SUPPORTED_EDITION = 1
MAX_PACKAGE_FILES = 1000
MAX_PACKAGE_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_PACKAGES = 256
MAX_MANIFEST_BYTES = 256 * 1024
MAX_LOCK_BYTES = 32 * 1024 * 1024
# Windows device names: a file or directory with one of these
# stems cannot be created or opened reliably on Windows, so a
# package carrying one is refused on every platform (the same
# package must install identically everywhere).
_WINDOWS_DEVICE_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
# Directories never part of a package (not copied, not hashed):
# version-control and tool state, declared here and in --help.
IGNORED_DIRS = {".git", "__pycache__", ".onx", ".venv"}

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\."
                         r"(0|[1-9][0-9]*)$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# Names an import can never mean a package: language keywords
# and the stdlib modules (a package shadowing stdlib would make
# `import text` ambiguous, so it is refused at the manifest).
_RESERVED_NAMES = {
    "and", "as", "assert", "break", "case", "class", "continue",
    "def", "del", "elif", "else", "enum", "except", "finally",
    "for", "from", "global", "if", "import", "in", "is",
    "lambda", "match", "mut", "not", "or", "pass", "raise",
    "return", "struct", "test", "try", "ui", "while", "with",
    "yield", "True", "False", "None",
}


def escape_controls(text):
    """``text`` with terminal-hostile characters escaped visibly.

    Package error messages quote user-controlled names, paths
    and manifest tokens.  A raw ESC/OSC sequence, a newline
    forging a second log line, a C1 control or a bidi override
    in such a slot must never reach the terminal (or a JSON
    consumer's terminal) as-is: each is spelled ``\\x1b`` /
    ``\\u202e`` so the message shows exactly what was there.
    Ordinary text, Arabic included, is unchanged.  Very long
    slots are truncated with a declared marker so a megabyte
    name cannot flood the diagnostic.
    """
    if not isinstance(text, str):
        text = str(text)
    out = []
    for ch in text:
        code = ord(ch)
        if ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code < 0x20 or 0x7f <= code <= 0x9f:
            out.append("\\x%02x" % code)
        elif 0xd800 <= code <= 0xdfff or code in (
                0x200e, 0x200f, 0x202a, 0x202b, 0x202c,
                0x202d, 0x202e, 0x2066, 0x2067, 0x2068,
                0x2069, 0xfeff):
            out.append("\\u%04x" % code)
        else:
            out.append(ch)
    result = "".join(out)
    if len(result) > 4000:
        result = result[:4000] + "...[truncated]"
    return result


def _escape_data(value):
    if isinstance(value, str):
        return escape_controls(value)
    if isinstance(value, dict):
        return {key: _escape_data(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_escape_data(item) for item in value]
    return value


class PackageError(Exception):
    """One explicit package rejection with a registry code."""

    def __init__(self, code, message_en, message_ar, fix_en, fix_ar,
                 file=None, data=None):
        # Messages and data quote user-controlled slots; escape
        # controls centrally so no call site can forget.  The
        # file field keeps the real path (its identity), while
        # every human/JSON message spelling of it is escaped.
        self.message_en = escape_controls(message_en)
        self.message_ar = escape_controls(message_ar)
        self.fix_en = escape_controls(fix_en)
        self.fix_ar = escape_controls(fix_ar)
        super().__init__(self.message_en)
        self.code = code
        self.file = file
        self.data = _escape_data(data or {})


def _err(code, en, ar, fix_en, fix_ar, file=None, data=None):
    merged = dict(data or {})
    if file is not None:
        merged.setdefault("file", file)
    raise PackageError(code, en, ar, fix_en, fix_ar,
                       file=file, data=merged)


def _manifest_err(en, ar, file, data=None):
    _err("ONX-E7401", en, ar,
         "fix onx.toml to the documented manifest form "
         "(see onx --help)",
         "صلّح onx.toml لصيغة البيان الموثقة (شوف onx --help)",
         file=file, data=data)


def _stdlib_names():
    stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")
    try:
        return {name[:-4] for name in os.listdir(stdlib)
                if name.endswith(".onx")}
    except OSError:
        return set()


def _check_name(name, file, what="package"):
    if not isinstance(name, str) or len(name) > 64 or \
            not _NAME_RE.match(name):
        _manifest_err(
            f'invalid {what} name "{name}": a package name is a '
            f"module name (lowercase letters, digits and "
            f"underscores, starting with a letter)",
            f'اسم {what} غير صالح "{name}": اسم الحزمة اسم وحدة '
            f"(حروف صغيرة وأرقام وشرطة سفلية، يبدأ بحرف)",
            file, {"package": name})
    if name in _RESERVED_NAMES or name in _stdlib_names():
        _manifest_err(
            f'package name "{name}" is reserved (a language '
            f"keyword or a stdlib module); rename the package so "
            f"import {name} is unambiguous",
            f'اسم الحزمة "{name}" محجوز (كلمة لغة أو وحدة مكتبة '
            f"قياسية)؛ غيّر اسم الحزمة عشان import {name} يبقى "
            f"بلا التباس",
            file, {"package": name})


def _check_version(version, file, package):
    if not isinstance(version, str) or len(version) > 64 or \
            not _VERSION_RE.match(version):
        _manifest_err(
            f'package "{package}" version "{version}" is not an '
            f"exact X.Y.Z pin; ranges are not supported and no "
            f"version is ever chosen silently",
            f'إصدار الحزمة "{package}" ‏"{version}" مش تثبيت دقيق '
            f"X.Y.Z؛ النطاقات غير مدعومة ومفيش إصدار بيُختار بصمت",
            file, {"package": package})


# ------------------------------------------------------------------
# Manifest parsing (strict subset; nothing unknown is ignored)
# ------------------------------------------------------------------

def _strip_comment(line):
    out, in_string, i = [], False, 0
    while i < len(line):
        ch = line[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out).strip()


def _parse_string(token, file, what):
    try:
        value = json.loads(token)
    except (ValueError, TypeError):
        value = None
    if not isinstance(value, str):
        _manifest_err(
            f"{what} must be a quoted string, got {token!r}",
            f"{what} لازم يكون نصًا مقتبسًا، جاء {token!r}", file)
    return value


def _split_table(body, file, dep_name):
    parts, current, in_string, i = [], [], False, 0
    while i < len(body):
        ch = body[i]
        if in_string:
            current.append(ch)
            if ch == "\\" and i + 1 < len(body):
                current.append(body[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            current.append(ch)
        elif ch == ",":
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    if in_string:
        _manifest_err(
            f'dependency "{dep_name}" has an unterminated string',
            f'الاعتماد "{dep_name}" فيه نص غير مقفول', file,
            {"package": dep_name})
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _is_portable_relative_path(path):
    """A relative local path spelled the same on every platform.

    Refused: empty, absolute (``/x``, ``\\x``, ``//host/x``),
    drive-relative or drive-absolute (``C:x``, ``C:/x`` -- on
    Windows ``C:x`` silently means "relative to the current
    directory on drive C:", a different directory per shell),
    any backslash (a separator on Windows, a literal character
    on Linux, so the same manifest would name two different
    directories), a URL scheme, and any control character
    (a NUL in particular must be an explicit rejection here,
    never a ValueError traceback from a path call downstream).
    """
    if not isinstance(path, str) or not path:
        return False
    if "\\" in path or path.startswith("/") or \
            re.match(r"^[A-Za-z]:", path) or \
            re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", path):
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f or
           0xd800 <= ord(ch) <= 0xdfff for ch in path):
        return False
    return not os.path.isabs(path)


def _parse_dependency(name, token, file):
    _check_name(name, file, "dependency")
    if not (token.startswith("{") and token.endswith("}")):
        # A bare version string would mean a registry lookup:
        # there is none, and pretending otherwise would fetch
        # code the user never saw.
        _err("ONX-E7404",
             f'dependency "{name}" has no local path source; '
             f"packages are local-only (no registry, no network) "
             f'-- write {name} = {{ version = "X.Y.Z", '
             f'path = "../{name}" }}',
             f'الاعتماد "{name}" بلا مصدر محلي؛ الحزم محلية فقط '
             f"(لا سجل ولا شبكة) — اكتب "
             f'{name} = {{ version = "X.Y.Z", '
             f'path = "../{name}" }}',
             "give the dependency a local path source",
             "ادّي الاعتماد مصدرًا محليًا بمسار",
             file=file, data={"package": name})
    fields = {}
    for part in _split_table(token[1:-1], file, name):
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", part)
        if not m:
            _manifest_err(
                f'dependency "{name}" entry {part!r} is not '
                f"key = value",
                f'بند الاعتماد "{name}" ‏{part!r} مش مفتاح = قيمة',
                file, {"package": name})
        key, value = m.group(1), m.group(2).strip()
        if key in fields:
            _manifest_err(
                f'dependency "{name}" repeats key "{key}"',
                f'الاعتماد "{name}" بيكرر المفتاح "{key}"',
                file, {"package": name})
        fields[key] = value
    for key in fields:
        if key in ("url", "git", "registry", "index"):
            _err("ONX-E7404",
                 f'dependency "{name}" names a network source '
                 f'("{key}"); packages are local-only and '
                 f"nothing is ever fetched -- use a local path",
                 f'الاعتماد "{name}" بيسمّي مصدر شبكة ("{key}")؛ '
                 f"الحزم محلية فقط ومفيش حاجة بتتجاب أبدًا — "
                 f"استعمل مسارًا محليًا",
                 "replace the network source with a local path",
                 "استبدل مصدر الشبكة بمسار محلي",
                 file=file, data={"package": name})
        if key not in ("version", "path"):
            _manifest_err(
                f'dependency "{name}" has unknown key "{key}" '
                f"(only version and path are read; nothing is "
                f"ignored silently)",
                f'الاعتماد "{name}" فيه مفتاح غير معروف "{key}" '
                f"(version وpath بس اللي بيتقروا؛ مفيش حاجة "
                f"بتتجاهل بصمت)",
                file, {"package": name})
    if set(fields) != {"version", "path"}:
        _manifest_err(
            f'dependency "{name}" needs both version and path',
            f'الاعتماد "{name}" محتاج version وpath معًا',
            file, {"package": name})
    version = _parse_string(fields["version"], file,
                            f'dependency "{name}" version')
    _check_version(version, file, name)
    path = _parse_string(fields["path"], file,
                         f'dependency "{name}" path')
    if not _is_portable_relative_path(path):
        _err("ONX-E7404",
             f'dependency "{name}" path "{path}" is not a '
             f"portable relative local path; absolute, "
             f"drive-relative (C:foo), backslash, control-"
             f"character and network sources are refused so a "
             f"lock stays portable and nothing is fetched -- "
             f'use forward slashes, e.g. "../{name}"',
             f'مسار الاعتماد "{name}" ‏"{path}" مش مسارًا محليًا '
             f"نسبيًا محمولًا؛ المصادر المطلقة وdrive-relative "
             f"(C:foo) والباك سلاش وأحرف التحكم والشبكية مرفوضة "
             f"عشان القفل يفضل قابلًا للنقل ومفيش حاجة تتجاب — "
             f'استعمل شرطات أمامية زي "../{name}"',
             "use a relative path with forward slashes to a "
             "local package directory",
             "استعمل مسارًا نسبيًا بشرطات أمامية لمجلد حزمة محلي",
             file=file, data={"package": name})
    return {"name": name, "version": version, "path": path}


def parse_manifest(text, file):
    """Parse manifest text strictly; return the manifest dict."""
    sections = {}
    current = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw)
        if not line:
            continue
        if line.startswith("["):
            m = re.match(r"^\[([A-Za-z_][A-Za-z0-9_]*)\]$", line)
            if not m or m.group(1) not in ("package",
                                           "dependencies"):
                _manifest_err(
                    f"line {lineno}: unknown manifest section "
                    f"{line!r} (only [package] and "
                    f"[dependencies] are read)",
                    f"سطر {lineno}: قسم بيان غير معروف {line!r} "
                    f"([package] و[dependencies] بس)",
                    file)
            current = m.group(1)
            if current in sections:
                _manifest_err(
                    f"line {lineno}: duplicate [{current}] section",
                    f"سطر {lineno}: قسم [{current}] مكرر", file)
            sections[current] = {}
            continue
        if current is None:
            _manifest_err(
                f"line {lineno}: manifest entry outside any "
                f"section: {line!r}",
                f"سطر {lineno}: بند بيان برّه أي قسم: {line!r}",
                file)
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", line)
        if not m:
            _manifest_err(
                f"line {lineno}: not a key = value entry: {line!r}",
                f"سطر {lineno}: مش بند مفتاح = قيمة: {line!r}", file)
        key, token = m.group(1), m.group(2).strip()
        if key in sections[current]:
            _manifest_err(
                f'line {lineno}: duplicate key "{key}" in '
                f"[{current}]",
                f'سطر {lineno}: مفتاح مكرر "{key}" في [{current}]',
                file)
        sections[current][key] = token
    if "package" not in sections:
        _manifest_err(
            "manifest has no [package] section",
            "البيان بلا قسم [package]", file)
    pkg = sections["package"]
    for key in pkg:
        if key not in ("name", "version", "edition"):
            _manifest_err(
                f'unknown [package] key "{key}" (only name, '
                f"version and edition are read; nothing is "
                f"ignored silently)",
                f'مفتاح [package] غير معروف "{key}" (name وversion '
                f"وedition بس؛ مفيش حاجة بتتجاهل بصمت)", file)
    for key in ("name", "version", "edition"):
        if key not in pkg:
            _manifest_err(
                f'[package] is missing "{key}"',
                f'[package] ناقصه "{key}"', file)
    name = _parse_string(pkg["name"], file, "package name")
    _check_name(name, file)
    version = _parse_string(pkg["version"], file, "package version")
    _check_version(version, file, name)
    if not re.match(r"^[0-9]+$", pkg["edition"]):
        _manifest_err(
            f'package "{name}" edition {pkg["edition"]!r} is '
            f"not an integer",
            f'إصدار لغة الحزمة "{name}" ‏{pkg["edition"]!r} مش عددًا '
            f"صحيحًا", file, {"package": name})
    # Compare as text first: int() on an edition token with
    # thousands of digits raises ValueError (the int digit
    # limit), which must be this explicit rejection, never a
    # traceback.  Leading zeros keep their old meaning.
    edition_text = pkg["edition"].lstrip("0") or "0"
    if len(edition_text) > 6 or \
            int(edition_text) != SUPPORTED_EDITION:
        shown = edition_text if len(edition_text) <= 20 else \
            edition_text[:20] + "..."
        _manifest_err(
            f'package "{name}" declares edition {shown}; this '
            f"tool supports edition {SUPPORTED_EDITION} only "
            f"and will not guess at another edition's rules",
            f'الحزمة "{name}" معلنة edition {shown}؛ الأداة دي '
            f"بتدعم edition {SUPPORTED_EDITION} بس ومش هتخمّن "
            f"قواعد إصدار تاني", file, {"package": name})
    edition = SUPPORTED_EDITION
    dependencies = [
        _parse_dependency(dep_name, token, file)
        for dep_name, token in
        sorted(sections.get("dependencies", {}).items())]
    for dep in dependencies:
        if dep["name"] == name:
            _manifest_err(
                f'package "{name}" depends on itself',
                f'الحزمة "{name}" بتعتمد على نفسها', file,
                {"package": name})
    return {"name": name, "version": version, "edition": edition,
            "dependencies": dependencies}


def _read_regular(path, file_for_error, max_bytes=None,
                  code="ONX-E7401"):
    """Bytes of a regular file; anything else is explicit.

    The size limit is enforced from ``lstat`` before a single
    byte is read, and the read itself is capped at
    ``max_bytes + 1`` so a file growing under us cannot make
    us read it whole either.
    """
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(st.st_mode):
        _err(code,
             f'"{file_for_error}" is not a regular file (a '
             f"symlink, directory, FIFO or device cannot be a "
             f"manifest, lock or package file)",
             f'"{file_for_error}" مش ملفًا عاديًا (رابط رمزي أو '
             f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو قفلًا أو "
             f"ملف حزمة)",
             "replace it with a regular file",
             "استبدله بملف عادي", file=file_for_error)
    if max_bytes is not None and st.st_size > max_bytes:
        _err(code,
             f'"{file_for_error}" is {st.st_size} bytes, over '
             f"the declared {max_bytes}-byte limit; it was "
             f"refused from its size, without being read",
             f'"{file_for_error}" حجمه {st.st_size} بايت، فوق '
             f"الحد المعلن {max_bytes} بايت؛ اترفض من حجمه من "
             f"غير ما يتقرأ",
             "shrink the file below the declared limit",
             "صغّر الملف تحت الحد المعلن", file=file_for_error)
    with open(path, "rb") as f:
        raw = f.read() if max_bytes is None else \
            f.read(max_bytes + 1)
    if max_bytes is not None and len(raw) > max_bytes:
        _err(code,
             f'"{file_for_error}" grew past the declared '
             f"{max_bytes}-byte limit while being read",
             f'"{file_for_error}" كبر فوق الحد المعلن '
             f"{max_bytes} بايت أثناء قراءته",
             "shrink the file below the declared limit",
             "صغّر الملف تحت الحد المعلن", file=file_for_error)
    return raw


def load_manifest(root, display_root=None):
    """(manifest, manifest_bytes) for the project/package at root."""
    display = os.path.join(display_root or root, MANIFEST_NAME)
    raw = _read_regular(os.path.join(root, MANIFEST_NAME), display,
                        max_bytes=MAX_MANIFEST_BYTES)
    if raw is None:
        _err("ONX-E7401",
             f'no {MANIFEST_NAME} in "{display_root or root}": '
             f"a package project declares itself in "
             f"{MANIFEST_NAME} (see onx --help)",
             f'مفيش {MANIFEST_NAME} في "{display_root or root}": '
             f"مشروع الحزم بيعلن نفسه في {MANIFEST_NAME} "
             f"(شوف onx --help)",
             f"write {MANIFEST_NAME} or point onx pkg at a "
             f"project directory",
             f"اكتب {MANIFEST_NAME} أو وجّه onx pkg لمجلد مشروع",
             file=display)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _manifest_err(
            f'"{display}" is not valid UTF-8',
            f'"{display}" مش UTF-8 صالحًا', display)
    if text.startswith("\ufeff"):
        text = text[1:]
    return parse_manifest(text, display), raw


# ------------------------------------------------------------------
# Package contents and hashes
# ------------------------------------------------------------------

def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _check_package_component(name, rel, component, is_dir):
    """One path component inside a package must be portable.

    A backslash in a file or directory name is a separator on
    Windows and a literal character on Linux, so the same
    package would unpack as two different trees; trailing
    dots/spaces are stripped by Windows; device names cannot
    be opened there at all.  All are refused on every
    platform, by name, before anything is copied.
    """
    stem = component.rsplit(".", 1)[0] if "." in component \
        else component
    if "\\" in component or component != component.strip() or \
            component.endswith(".") or \
            stem.casefold() in _WINDOWS_DEVICE_NAMES or \
            any(ord(ch) < 0x20 or ord(ch) == 0x7f
                for ch in component):
        _err("ONX-E7404",
             f'package "{name}" contains '
             f'{"directory" if is_dir else "file"} "{rel}", '
             f"whose name is not portable (a backslash, a "
             f"trailing dot or space, a control character or a "
             f"Windows device name would name a different file "
             f"on another platform); refusing the whole package",
             f'الحزمة "{name}" فيها '
             f'{"مجلد" if is_dir else "ملف"} "{rel}" اسمه غير '
             f"محمول (باك سلاش أو نقطة/مسافة أخيرة أو حرف تحكم "
             f"أو اسم جهاز ويندوز هيسمّي ملفًا تاني على منصة "
             f"تانية)؛ الحزمة كلها مرفوضة",
             "rename it to a portable name",
             "غيّر اسمه لاسم محمول", data={"package": name})


def package_files(root, name):
    """{relative posix path: bytes} for a package directory.

    Only onx.toml and .onx files; anything else (install
    scripts included) and any symlink is refused by name.
    Every .onx stem must be a module name that is neither
    reserved, nor a stdlib module (a package cannot shadow
    the stdlib), nor ``main`` (a package has no entry point
    of its own).  Names differing only in letter case are
    refused: they are two files on Linux and one file on
    Windows/macOS, so the package would not install as the
    same tree everywhere.  Empty directories are refused
    rather than silently dropped.  The inventory (names,
    counts, sizes) is validated before any file bytes are
    read, so the declared limits bind before a full read;
    bytes are then read once and carried through hashing,
    checking and copying, so what was hashed is what installs.
    """
    stdlib = _stdlib_names()
    inventory = []          # (rel, full, size)
    seen_casefold = {}      # casefolded rel -> rel as written
    directories = []        # rel of every non-ignored directory
    nonempty = set()        # directory rels holding something

    def claim(rel):
        # Case-folded and NFC-normalized: names differing
        # only in case or Unicode normalization are one path
        # on case/normalization-insensitive filesystems.
        folded = unicodedata.normalize("NFC", rel).casefold()
        other = seen_casefold.get(folded)
        if other is not None and other != rel:
            _err("ONX-E7404",
                 f'package "{name}" contains both "{other}" '
                 f'and "{rel}", which differ only in letter '
                 f"case; on a case-insensitive filesystem they "
                 f"are the same path, so the package would not "
                 f"install as the same tree everywhere",
                 f'الحزمة "{name}" فيها "{other}" و"{rel}" '
                 f"معًا وبيختلفوا في حالة الأحرف بس؛ على نظام "
                 f"ملفات لا يفرّق الحالة هما نفس المسار، فالحزمة "
                 f"مش هتتثبت نفس الشجرة في كل مكان",
                 "rename one so the names differ by more than "
                 "letter case",
                 "غيّر اسم واحد عشان يختلفوا بأكتر من حالة "
                 "الأحرف", data={"package": name})
        seen_casefold[folded] = rel

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        kept = []
        for dirname in dirnames:
            full = os.path.join(dirpath, dirname)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if dirname in IGNORED_DIRS and dirpath == root:
                continue
            if os.path.islink(full) or dirname.startswith("."):
                _err("ONX-E7404",
                     f'package "{name}" contains directory '
                     f'"{rel}", which is not allowed (no hidden '
                     f"or symlinked directories in a package)",
                     f'الحزمة "{name}" فيها مجلد "{rel}" غير مسموح '
                     f"(لا مجلدات مخفية ولا روابط رمزية في حزمة)",
                     "remove it from the package",
                     "شيله من الحزمة", data={"package": name})
            _check_package_component(name, rel, dirname, True)
            claim(rel)
            directories.append(rel)
            parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
            if parent:
                nonempty.add(parent)
            kept.append(dirname)
        dirnames[:] = kept
        for filename in sorted(filenames):
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            _check_package_component(name, rel, filename, False)
            claim(rel)
            parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
            if parent:
                nonempty.add(parent)
            if rel != MANIFEST_NAME and not rel.endswith(".onx"):
                script = os.path.splitext(filename)[1] in (
                    ".py", ".sh", ".bat", ".cmd", ".ps1", ".js",
                    ".rb", ".pl") or filename in (
                    "Makefile", "makefile", "build.rs",
                    "setup.py", "install.sh")
                detail_en = ("install/build scripts are never "
                             "run and never allowed" if script
                             else "a package is onx.toml plus "
                                  ".onx files only")
                detail_ar = ("سكربتات التثبيت/البناء لا تُشغَّل "
                             "أبدًا وغير مسموحة" if script
                             else "الحزمة onx.toml وملفات .onx بس")
                _err("ONX-E7404",
                     f'package "{name}" contains file "{rel}": '
                     f"{detail_en}; refusing the whole package, "
                     f"nothing was copied or executed",
                     f'الحزمة "{name}" فيها ملف "{rel}": '
                     f"{detail_ar}؛ الحزمة كلها مرفوضة ومفيش حاجة "
                     f"اتنسخت ولا اتنفذت",
                     "remove the file from the package",
                     "شيل الملف من الحزمة",
                     data={"package": name})
            if rel.endswith(".onx"):
                stem = filename[:-4]
                if stem == "main":
                    _err("ONX-E7404",
                         f'package "{name}" contains "{rel}": a '
                         f"package is a library of imported "
                         f"modules and has no main entry of its "
                         f"own; rename the module",
                         f'الحزمة "{name}" فيها "{rel}": الحزمة '
                         f"مكتبة وحدات مستوردة وملهاش مدخل main "
                         f"خاص بيها؛ غيّر اسم الوحدة",
                         "rename main.onx to the module's real "
                         "name",
                         "غيّر main.onx لاسم الوحدة الحقيقي",
                         data={"package": name})
                if stem in stdlib:
                    _err("ONX-E7404",
                         f'package "{name}" contains "{rel}", '
                         f"which shadows the stdlib module "
                         f'"{stem}"; import {stem} inside the '
                         f"package would silently mean the "
                         f"package file instead of the stdlib, "
                         f"so the whole package is refused",
                         f'الحزمة "{name}" فيها "{rel}" وده بيظلّل '
                         f'وحدة المكتبة القياسية "{stem}"؛ '
                         f"import {stem} جوه الحزمة كان هيعني ملف "
                         f"الحزمة بصمت بدل المكتبة القياسية، "
                         f"فالحزمة كلها مرفوضة",
                         "rename the file so it does not shadow "
                         "a stdlib module",
                         "غيّر اسم الملف عشان ما يظلّلش وحدة "
                         "مكتبة قياسية", data={"package": name})
                if len(stem) > 64 or not _NAME_RE.match(stem) \
                        or stem in _RESERVED_NAMES:
                    _err("ONX-E7404",
                         f'package "{name}" contains "{rel}", '
                         f"whose stem is not an importable "
                         f"module name (lowercase letters, "
                         f"digits and underscores, starting with "
                         f"a letter, not a language keyword); a "
                         f"file no import can name cannot hide "
                         f"in a package",
                         f'الحزمة "{name}" فيها "{rel}" وجذعه مش '
                         f"اسم وحدة قابل للاستيراد (حروف صغيرة "
                         f"وأرقام وشرطة سفلية، يبدأ بحرف، ومش كلمة "
                         f"لغة)؛ ملف مفيش import يقدر يسمّيه ما "
                         f"يستخباش في حزمة",
                         "rename the file to a module name",
                         "غيّر اسم الملف لاسم وحدة",
                         data={"package": name})
            try:
                st = os.lstat(full)
            except OSError:
                st = None
            if st is None or not stat.S_ISREG(st.st_mode):
                _err("ONX-E7401",
                     f'"{rel}" is not a regular file (a '
                     f"symlink, directory, FIFO or device "
                     f"cannot be a manifest, lock or package "
                     f"file)",
                     f'"{rel}" مش ملفًا عاديًا (رابط رمزي أو '
                     f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو "
                     f"قفلًا أو ملف حزمة)",
                     "replace it with a regular file",
                     "استبدله بملف عادي", file=rel,
                     data={"package": name})
            limit = MAX_MANIFEST_BYTES if rel == MANIFEST_NAME \
                else MAX_FILE_BYTES
            if st.st_size > limit:
                _err("ONX-E7401",
                     f'package "{name}" file "{rel}" is '
                     f"{st.st_size} bytes, over the declared "
                     f"{limit}-byte limit; it was refused from "
                     f"its size, without being read",
                     f'ملف الحزمة "{name}" ‏"{rel}" حجمه '
                     f"{st.st_size} بايت، فوق الحد المعلن "
                     f"{limit} بايت؛ اترفض من حجمه من غير ما "
                     f"يتقرأ",
                     "split or shrink the file",
                     "قسّم الملف أو صغّره",
                     data={"package": name})
            inventory.append((rel, full, st.st_size))
            if len(inventory) > MAX_PACKAGE_FILES or \
                    sum(size for _r, _f, size in inventory) \
                    > MAX_PACKAGE_BYTES:
                _err("ONX-E7401",
                     f'package "{name}" exceeds the declared '
                     f"limits ({MAX_PACKAGE_FILES} files, "
                     f"{MAX_PACKAGE_BYTES} bytes total); the "
                     f"limits bind from the inventory, before "
                     f"the bytes are read",
                     f'الحزمة "{name}" عدّت الحدود المعلنة '
                     f"({MAX_PACKAGE_FILES} ملف، "
                     f"{MAX_PACKAGE_BYTES} بايت إجمالًا)؛ الحدود "
                     f"بتتطبق من الجرد قبل قراءة البايتات",
                     "split the package",
                     "قسّم الحزمة", data={"package": name})
    for rel in directories:
        if rel not in nonempty:
            _err("ONX-E7404",
                 f'package "{name}" contains empty directory '
                 f'"{rel}"; an empty directory is not part of '
                 f"a package and would be silently dropped "
                 f"from the installed tree, so it is refused "
                 f"by name instead",
                 f'الحزمة "{name}" فيها مجلد فارغ "{rel}"؛ '
                 f"المجلد الفارغ مش جزء من حزمة وكان هيقع بصمت "
                 f"من الشجرة المثبتة، فبيترفض بالاسم بدل كده",
                 "remove the empty directory from the package",
                 "شيل المجلد الفارغ من الحزمة",
                 data={"package": name})
    files = {}
    for rel, full, _size in inventory:
        limit = MAX_MANIFEST_BYTES if rel == MANIFEST_NAME \
            else MAX_FILE_BYTES
        raw = _read_regular(full, rel, max_bytes=limit)
        if raw is None:
            _err("ONX-E7401",
                 f'package "{name}" file "{rel}" vanished '
                 f"while reading it",
                 f'ملف الحزمة "{name}" ‏"{rel}" اختفى أثناء '
                 f"قراءته", "restore the file and retry",
                 "رجّع الملف وحاول تاني",
                 data={"package": name})
        files[rel] = raw
    if MANIFEST_NAME not in files:
        _err("ONX-E7401",
             f'package "{name}" has no {MANIFEST_NAME}',
             f'الحزمة "{name}" بلا {MANIFEST_NAME}',
             f"add {MANIFEST_NAME} to the package",
             f"ضيف {MANIFEST_NAME} للحزمة", data={"package": name})
    entry = name + ".onx"
    if entry not in files:
        _err("ONX-E7401",
             f'package "{name}" has no entry module "{entry}" '
             f"at its root (import {name} needs it)",
             f'الحزمة "{name}" بلا وحدة دخول "{entry}" في جذرها '
             f"(import {name} محتاجها)",
             f"add {entry} at the package root",
             f"ضيف {entry} في جذر الحزمة", data={"package": name})
    return files


def _package_digest(file_hashes):
    digest = hashlib.sha256()
    for rel in sorted(file_hashes):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hashes[rel].encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


# ------------------------------------------------------------------
# Resolution
# ------------------------------------------------------------------

def resolve(root, display_root=None):
    """Resolve local dependencies of the project at root.

    Returns (root_manifest, root_manifest_bytes, packages) where
    packages is a list of dicts with name, version, source
    (relative to root, posix), root (real directory), files
    ({rel: bytes}), file_hashes and digest.  Transitive local
    dependencies are resolved the same way; a version conflict
    names both requesters and both pins and never picks one.
    """
    display_root = display_root or root
    root_manifest, root_raw = load_manifest(root, display_root)
    root_real = os.path.realpath(root)
    resolved = {}   # name -> package dict
    requesters = {}  # name -> (requester, version, source_real)
    queue = [(root_manifest["name"], root_real, dep)
             for dep in root_manifest["dependencies"]]
    while queue:
        requester, requester_root, dep = queue.pop(0)
        name, version = dep["name"], dep["version"]
        dep_root = os.path.realpath(
            os.path.join(requester_root, dep["path"]))
        if name in requesters:
            first_requester, first_version, first_root = \
                requesters[name]
            if first_version != version or first_root != dep_root:
                _err("ONX-E7403",
                     f'version conflict for package "{name}": '
                     f'"{first_requester}" pins {first_version} '
                     f'from "{os.path.relpath(first_root, root_real)}" '
                     f'but "{requester}" pins {version} from '
                     f'"{os.path.relpath(dep_root, root_real)}"; '
                     f"no version is chosen silently -- align "
                     f"the pins in the manifests",
                     f'تعارض إصدارات للحزمة "{name}": '
                     f'"{first_requester}" مثبّت {first_version} '
                     f'من "{os.path.relpath(first_root, root_real)}" '
                     f'و"{requester}" مثبّت {version} من '
                     f'"{os.path.relpath(dep_root, root_real)}"؛ '
                     f"مفيش إصدار بيُختار بصمت — وحّد التثبيتات "
                     f"في البيانات",
                     "align both pins to one version and source, "
                     "then run onx pkg lock",
                     "وحّد التثبيتين لإصدار ومصدر واحدين وبعدين "
                     "شغّل onx pkg lock",
                     data={"package": name})
            continue
        if len(requesters) >= MAX_PACKAGES:
            _err("ONX-E7403",
                 f"more than {MAX_PACKAGES} packages would be "
                 f'resolved (package "{name}" requested by '
                 f'"{requester}" crosses the declared limit); '
                 f"the limit is declared so a deep or wide "
                 f"dependency graph fails explicitly instead of "
                 f"exhausting the tool",
                 f"أكتر من {MAX_PACKAGES} حزمة كانت هتتحل "
                 f'(الحزمة "{name}" طلبها "{requester}" وعدّت '
                 f"الحد المعلن)؛ الحد معلن عشان رسم اعتماديات "
                 f"عميق أو واسع يفشل صراحة بدل ما يستنزف الأداة",
                 "reduce the dependency graph below the "
                 "declared package limit",
                 "قلّل رسم الاعتماديات تحت حد الحزم المعلن",
                 data={"package": name})
        requesters[name] = (requester, version, dep_root)
        if name == root_manifest["name"]:
            _err("ONX-E7403",
                 f'"{requester}" depends on "{name}", which is '
                 f"the root project itself",
                 f'"{requester}" بيعتمد على "{name}" وهو المشروع '
                 f"الجذر نفسه",
                 "remove the self-dependency",
                 "شيل الاعتماد على النفس", data={"package": name})
        if dep_root == root_real or dep_root.startswith(
                os.path.join(root_real, ".onx") + os.sep):
            _err("ONX-E7404",
                 f'dependency "{name}" path "{dep["path"]}" '
                 f"points at the project itself or its "
                 f"installed packages; a source must be a "
                 f"separate local package directory",
                 f'مسار الاعتماد "{name}" ‏"{dep["path"]}" بيشاور '
                 f"على المشروع نفسه أو حزمه المثبتة؛ المصدر لازم "
                 f"مجلد حزمة محلي منفصل",
                 "point the path at the package's own directory",
                 "وجّه المسار لمجلد الحزمة نفسه",
                 data={"package": name})
        if not os.path.isdir(dep_root):
            _err("ONX-E7403",
                 f'locked package "{name}" {version} not found: '
                 f'"{requester}" asked for path "{dep["path"]}" '
                 f'and no directory exists there (searched '
                 f'"{os.path.relpath(dep_root, root_real)}"); '
                 f"no other version or source is substituted",
                 f'الحزمة المقفولة "{name}" {version} مش موجودة: '
                 f'"{requester}" طلب مسار "{dep["path"]}" ومفيش '
                 f'مجلد هناك (اتبحث في '
                 f'"{os.path.relpath(dep_root, root_real)}")؛ '
                 f"مفيش إصدار أو مصدر بديل بيتحط مكانها",
                 "restore the package directory at that path, "
                 "or fix the path and run onx pkg lock",
                 "رجّع مجلد الحزمة في المسار ده أو صلّح المسار "
                 "وشغّل onx pkg lock",
                 data={"package": name})
        manifest, _raw = load_manifest(
            dep_root,
            os.path.relpath(dep_root, root_real).replace(os.sep, "/"))
        if manifest["name"] != name:
            _err("ONX-E7403",
                 f'dependency "{name}" at "{dep["path"]}" is '
                 f'actually package "{manifest["name"]}"; the '
                 f"name in the manifest must match the "
                 f"dependency name",
                 f'الاعتماد "{name}" في "{dep["path"]}" هو فعليًا '
                 f'الحزمة "{manifest["name"]}"؛ الاسم في البيان '
                 f"لازم يطابق اسم الاعتماد",
                 "fix the package name or the dependency name",
                 "صلّح اسم الحزمة أو اسم الاعتماد",
                 data={"package": name})
        if manifest["version"] != version:
            _err("ONX-E7403",
                 f'locked version of "{name}" is {version} '
                 f'(pinned by "{requester}") but the package '
                 f'at "{dep["path"]}" is version '
                 f'{manifest["version"]}; no other version is '
                 f"substituted -- update the pin deliberately "
                 f"and run onx pkg lock",
                 f'الإصدار المقفول من "{name}" هو {version} '
                 f'(مثبّته "{requester}") لكن الحزمة في '
                 f'"{dep["path"]}" إصدارها '
                 f'{manifest["version"]}؛ مفيش إصدار بديل '
                 f"بيتحط — حدّث التثبيت بقصد وشغّل onx pkg lock",
                 "align the pin with the package version, then "
                 "run onx pkg lock",
                 "وحّد التثبيت مع إصدار الحزمة وبعدين شغّل "
                 "onx pkg lock",
                 data={"package": name})
        files = package_files(dep_root, name)
        file_hashes = {rel: _sha256(raw)
                       for rel, raw in sorted(files.items())}
        source = os.path.relpath(dep_root, root_real).replace(
            os.sep, "/")
        resolved[name] = {
            "name": name, "version": version, "source": source,
            "root": dep_root, "manifest": manifest,
            "files": files, "file_hashes": file_hashes,
            "digest": _package_digest(file_hashes),
        }
        for sub in manifest["dependencies"]:
            queue.append((name, dep_root, sub))
    # Dependency cycles: resolution above terminates (each name
    # once), but a cycle would import in a circle; refuse it
    # naming the chain instead of letting it reach the compiler
    # as a confusing import cycle.
    graph = {name: [d["name"] for d in pkg["manifest"]
                    ["dependencies"]]
             for name, pkg in resolved.items()}
    # Iterative DFS: a deep chain must meet the declared
    # package limit above, never a RecursionError here.
    state = {}
    for start_node in sorted(graph):
        if state.get(start_node, 0) != 0:
            continue
        stack = [(start_node, iter(graph.get(start_node, [])))]
        state[start_node] = 1
        path = [start_node]
        while stack:
            node, edges = stack[-1]
            advanced = False
            for nxt in edges:
                if nxt not in graph:
                    continue
                if state.get(nxt) == 1:
                    cycle = path[path.index(nxt):] + [nxt]
                    _err("ONX-E7403",
                         "package dependency cycle: "
                         + " -> ".join(cycle)
                         + "; packages must form a DAG",
                         "دورة اعتماديات حزم: "
                         + " -> ".join(cycle)
                         + "؛ الحزم لازم تبقى بلا دورات",
                         "break the cycle by moving the shared "
                         "code into its own package",
                         "اكسر الدورة بنقل الكود المشترك لحزمة "
                         "لوحده",
                         data={"package": nxt})
                if state.get(nxt, 0) == 0:
                    state[nxt] = 1
                    path.append(nxt)
                    stack.append(
                        (nxt, iter(graph.get(nxt, []))))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                path.pop()
                state[node] = 2
    packages = [resolved[name] for name in sorted(resolved)]
    return root_manifest, root_raw, packages


# ------------------------------------------------------------------
# Lock file
# ------------------------------------------------------------------

def lock_document(root_manifest, root_raw, packages):
    return {
        "lock_version": LOCK_VERSION,
        "root": {
            "name": root_manifest["name"],
            "version": root_manifest["version"],
            "edition": root_manifest["edition"],
            "manifest_sha256": _sha256(root_raw),
        },
        "packages": [
            {
                "name": pkg["name"],
                "version": pkg["version"],
                "source": pkg["source"],
                "sha256": pkg["digest"],
                "files": dict(sorted(pkg["file_hashes"].items())),
            }
            for pkg in packages
        ],
    }


def _lock_bytes(document):
    return (json.dumps(document, ensure_ascii=False, indent=2,
                       sort_keys=False) + "\n").encode("utf-8")


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def read_lock(root, display_root=None):
    """(document, raw_bytes) for onx.lock, strictly validated."""
    display = os.path.join(display_root or root, LOCK_NAME)
    raw = _read_regular(os.path.join(root, LOCK_NAME), display,
                        max_bytes=MAX_LOCK_BYTES, code="ONX-E7402")
    if raw is None:
        _err("ONX-E7401",
             f'no {LOCK_NAME} next to {MANIFEST_NAME}: run '
             f"onx pkg lock first (builds read the lock only "
             f"and never resolve silently)",
             f'مفيش {LOCK_NAME} جنب {MANIFEST_NAME}: شغّل '
             f"onx pkg lock الأول (البناء بيقرأ القفل بس ومش "
             f"بيحلّ بصمت)",
             "run onx pkg lock",
             "شغّل onx pkg lock", file=display)
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys)
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        # RecursionError: a lock nested thousands of levels
        # deep is tampering/malformation, reported as such --
        # never a traceback.  The detail is the exception type
        # only where the message itself could be enormous.
        detail = "nested too deeply" \
            if isinstance(e, RecursionError) else str(e)
        _err("ONX-E7402",
             f'"{display}" is not a valid lock file ({detail}); '
             f"it may have been tampered with -- nothing is "
             f"repaired silently, run onx pkg lock to rewrite "
             f"it deliberately",
             f'"{display}" مش ملف قفل صالحًا ({detail})؛ ممكن '
             f"يكون اتعبث فيه — مفيش إصلاح صامت، شغّل "
             f"onx pkg lock لإعادة كتابته بقصد",
             "run onx pkg lock to rewrite the lock deliberately",
             "شغّل onx pkg lock لإعادة كتابة القفل بقصد",
             file=display)
    _validate_lock(document, display)
    return document, raw


def _validate_lock(document, display):
    """Semantic validation: exact types, no coercion.

    ``True == 1`` in Python, so a bool lock_version or edition
    would pass an equality check; types are checked with
    ``type(...) is int`` so semantic tampering is refused
    rather than coerced.  File entries must be exactly the
    shapes package_files accepts (onx.toml plus importable
    .onx module names, no backslash, no case collision, the
    entry module present), and sources must be portable
    relative paths -- the lock is never trusted to name a
    path the manifest rules would refuse.
    """
    def bad(detail_en, detail_ar):
        _err("ONX-E7402",
             f'"{display}" is not a valid lock file: '
             f"{detail_en}; it may have been tampered with and "
             f"nothing is repaired silently, run "
             f"onx pkg lock to rewrite it deliberately",
             f'"{display}" مش ملف قفل صالحًا: {detail_ar}؛ '
             f"مفيش إصلاح صامت، شغّل onx pkg lock لإعادة "
             f"كتابته بقصد",
             "run onx pkg lock to rewrite the lock deliberately",
             "شغّل onx pkg lock لإعادة كتابة القفل بقصد",
             file=display)

    if not isinstance(document, dict) or \
            set(document) != {"lock_version", "root", "packages"}:
        bad("top level must be lock_version, root and packages",
            "المستوى العلوي لازم lock_version وroot وpackages")
    if type(document["lock_version"]) is not int or \
            document["lock_version"] != LOCK_VERSION:
        bad(f'lock_version {document["lock_version"]!r} is not '
            f"supported (this tool writes {LOCK_VERSION})",
            f'lock_version {document["lock_version"]!r} غير مدعوم '
            f"(الأداة دي بتكتب {LOCK_VERSION})")
    root = document["root"]
    if not isinstance(root, dict) or set(root) != {
            "name", "version", "edition", "manifest_sha256"} or \
            not isinstance(root["name"], str) or \
            len(root["name"]) > 64 or \
            not _NAME_RE.match(root["name"]) or \
            root["name"] in _RESERVED_NAMES or \
            root["name"] in _stdlib_names() or \
            not isinstance(root["version"], str) or \
            len(root["version"]) > 64 or \
            not _VERSION_RE.match(root["version"]) or \
            type(root["edition"]) is not int or \
            root["edition"] != SUPPORTED_EDITION or \
            not isinstance(root["manifest_sha256"], str) or \
            not _SHA_RE.match(root["manifest_sha256"]):
        bad("root entry is malformed", "بند root مشوّه")
    if not isinstance(document["packages"], list):
        bad("packages is not a list", "packages مش قائمة")
    if len(document["packages"]) > MAX_PACKAGES:
        bad(f"packages lists more than the declared "
            f"{MAX_PACKAGES}-package limit",
            f"packages فيها أكتر من حد الحزم المعلن "
            f"{MAX_PACKAGES}")
    seen = set()
    stdlib = _stdlib_names()
    for pkg in document["packages"]:
        if not isinstance(pkg, dict) or set(pkg) != {
                "name", "version", "source", "sha256", "files"}:
            bad("a package entry is malformed", "بند حزمة مشوّه")
        name = pkg["name"]
        if not isinstance(name, str) or len(name) > 64 or \
                not _NAME_RE.match(name) or name in seen or \
                name in _RESERVED_NAMES or name in stdlib:
            bad(f'package name {name!r} is invalid or repeated',
                f'اسم الحزمة {name!r} غير صالح أو مكرر')
        seen.add(name)
        if not isinstance(pkg["version"], str) or \
                len(pkg["version"]) > 64 or \
                not _VERSION_RE.match(pkg["version"]) or \
                not _is_portable_relative_path(pkg["source"]) or \
                not isinstance(pkg["sha256"], str) or \
                not _SHA_RE.match(pkg["sha256"]) or \
                not isinstance(pkg["files"], dict) or \
                not pkg["files"] or \
                len(pkg["files"]) > MAX_PACKAGE_FILES:
            bad(f'package "{name}" entry is malformed',
                f'بند الحزمة "{name}" مشوّه')
        folded = {}
        for rel, digest in pkg["files"].items():
            parts = rel.split("/") if isinstance(rel, str) \
                else []
            stem = parts[-1][:-4] if parts and \
                parts[-1].endswith(".onx") else None
            if not isinstance(rel, str) or not rel or \
                    "\\" in rel or rel.startswith("/") or \
                    ".." in parts or "" in parts or \
                    "." in parts or \
                    any(part.startswith(".") for part in parts) \
                    or not isinstance(digest, str) or \
                    not _SHA_RE.match(digest) or \
                    (rel != MANIFEST_NAME and (
                        stem is None or len(stem) > 64 or
                        not _NAME_RE.match(stem) or
                        stem in _RESERVED_NAMES or
                        stem in stdlib or stem == "main")) or \
                    (rel == MANIFEST_NAME and len(parts) != 1):
                bad(f'package "{name}" file entry {rel!r} is '
                    f"malformed",
                    f'بند ملف الحزمة "{name}" ‏{rel!r} مشوّه')
            key = unicodedata.normalize("NFC", rel).casefold()
            other = folded.get(key)
            if other is not None and other != rel:
                bad(f'package "{name}" file entries {other!r} '
                    f"and {rel!r} differ only in letter case",
                    f'بندا ملفات الحزمة "{name}" ‏{other!r} '
                    f"و{rel!r} بيختلفوا في حالة الأحرف بس")
            folded[key] = rel
        if MANIFEST_NAME not in pkg["files"] or \
                name + ".onx" not in pkg["files"]:
            bad(f'package "{name}" files lack its manifest or '
                f"entry module",
                f'ملفات الحزمة "{name}" ناقصها بيانها أو وحدة '
                f"دخولها")
        if _package_digest(pkg["files"]) != pkg["sha256"]:
            bad(f'package "{name}" digest does not match its '
                f"file hashes (the lock was tampered with)",
                f'بصمة الحزمة "{name}" مش مطابقة لبصمات ملفاتها '
                f"(القفل اتعبث فيه)")


def verify_lock(root, display_root=None):
    """Resolve and compare against the lock; return packages.

    A changed manifest is a stale lock (E7401, run pkg lock);
    anything else differing -- a source byte, a lock byte --
    is tampering (E7402) and is never repaired silently.
    """
    display_root = display_root or root
    root_manifest, root_raw, packages = resolve(root, display_root)
    document, raw = read_lock(root, display_root)
    expected = lock_document(root_manifest, root_raw, packages)
    display = os.path.join(display_root, LOCK_NAME)
    if document == expected:
        if raw == _lock_bytes(expected):
            return root_manifest, packages
        # Semantic equality is not enough: the lock must be
        # byte-for-byte the canonical form pkg lock writes, so
        # "one tampered byte in the lock fails" is literally
        # true, formatting-only edits included.
        _err("ONX-E7402",
             f"{LOCK_NAME} bytes differ from the canonical "
             f"form onx pkg lock writes (a formatting-only "
             f"edit is still a changed lock byte); nothing is "
             f"repaired silently -- run onx pkg lock "
             f"deliberately to rewrite it",
             f"بايتات {LOCK_NAME} مختلفة عن الصيغة القياسية "
             f"اللي onx pkg lock بيكتبها (تعديل التنسيق بس "
             f"برضو بايت قفل اتغيّر)؛ مفيش إصلاح صامت — شغّل "
             f"onx pkg lock بقصد لإعادة كتابته",
             "run onx pkg lock deliberately",
             "شغّل onx pkg lock بقصد", file=display)
    if document["root"].get("manifest_sha256") != \
            expected["root"]["manifest_sha256"] or \
            document["root"].get("name") != \
            expected["root"]["name"] or \
            document["root"].get("version") != \
            expected["root"]["version"]:
        _err("ONX-E7401",
             f"{MANIFEST_NAME} changed since {LOCK_NAME} was "
             f"written (stale lock); run onx pkg lock to "
             f"update it deliberately -- builds never re-resolve "
             f"silently",
             f"{MANIFEST_NAME} اتغيّر من ساعة ما {LOCK_NAME} "
             f"اتكتب (قفل قديم)؛ شغّل onx pkg lock لتحديثه "
             f"بقصد — البناء مش بيحلّ من جديد بصمت",
             "run onx pkg lock",
             "شغّل onx pkg lock", file=display)
    locked = {p["name"]: p for p in document["packages"]}
    current = {p["name"]: p for p in expected["packages"]}
    for name in sorted(set(locked) | set(current)):
        if locked.get(name) != current.get(name):
            _err("ONX-E7402",
                 f'package "{name}" does not match {LOCK_NAME}: '
                 f"a source file or the lock itself changed "
                 f"after locking (hash mismatch); nothing is "
                 f"re-fetched or repaired silently -- restore "
                 f"the bytes or run onx pkg lock deliberately",
                 f'الحزمة "{name}" مش مطابقة لـ{LOCK_NAME}: ملف '
                 f"مصدر أو القفل نفسه اتغيّر بعد القفل (بصمة "
                 f"مش مطابقة)؛ مفيش إعادة جلب ولا إصلاح صامت — "
                 f"رجّع البايتات أو شغّل onx pkg lock بقصد",
                 "restore the original bytes, or run onx pkg "
                 "lock deliberately",
                 "رجّع البايتات الأصلية أو شغّل onx pkg lock بقصد",
                 file=display, data={"package": name})
    _err("ONX-E7402",
         f"{LOCK_NAME} does not match the resolved packages "
         f"(hash mismatch); nothing is repaired silently",
         f"{LOCK_NAME} مش مطابق للحزم المحلولة (بصمة مش "
         f"مطابقة)؛ مفيش إصلاح صامت",
         "run onx pkg lock deliberately",
         "شغّل onx pkg lock بقصد", file=display)


# ------------------------------------------------------------------
# Install / verify installed
# ------------------------------------------------------------------

def _write_tree(base, packages):
    for pkg in packages:
        for rel, raw in sorted(pkg["files"].items()):
            target = os.path.join(base, pkg["name"],
                                  *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(raw)


def _installed_files(root, packages):
    """Compare .onx against the lock exactly, extras included.

    Zero locked packages is not a free pass: anything inside
    ``.onx`` other than the (possibly empty) ``packages``
    directory our install writes -- a stray package, a file,
    an empty directory, a leftover staging link -- is
    unexpected content verify names and refuses.  Inside a
    package, extra empty directories count as changed just
    like extra files.  Installed files are read under the
    declared per-file limit, enforced from size first.
    """
    onx_dir = os.path.join(root, ".onx")
    base = os.path.join(root, INSTALL_DIR)
    if os.path.lexists(onx_dir):
        if os.path.islink(onx_dir) or not os.path.isdir(onx_dir):
            _err("ONX-E7402",
                 '".onx" in the project is a symlink or not a '
                 "directory; refusing to trust an installed "
                 "tree reached through it",
                 '".onx" في المشروع رابط رمزي أو مش مجلد؛ رفض '
                 "الثقة في شجرة مثبتة بتوصل من خلاله",
                 "replace .onx with a real directory, then run "
                 "onx pkg install",
                 "استبدل .onx بمجلد حقيقي وبعدين شغّل "
                 "onx pkg install")
        try:
            onx_entries = sorted(os.listdir(onx_dir))
        except OSError as e:
            _err("ONX-E7402",
                 f"cannot read installed packages ({e})",
                 f"مش قادر يقرأ الحزم المثبتة ({e})",
                 "run onx pkg install",
                 "شغّل onx pkg install")
        for entry in onx_entries:
            if entry != "packages":
                _err("ONX-E7402",
                     f'".onx" contains unexpected "{entry}" '
                     f"which is not part of the locked install "
                     f"tree; refusing to build beside "
                     f"unverified content (it was left exactly "
                     f"as found)",
                     f'".onx" فيه "{entry}" غير متوقع ومش جزء '
                     f"من شجرة التثبيت المقفولة؛ رفض البناء جنب "
                     f"محتوى غير متحقق منه (اتساب زي ما اتلقى "
                     f"بالضبط)",
                     "remove it deliberately, or run onx pkg "
                     "install after removing it",
                     "شيله بقصد، أو شغّل onx pkg install بعد "
                     "ما تشيله", data={"package": entry})
    if not packages:
        if os.path.lexists(base):
            if os.path.islink(base) or not os.path.isdir(base):
                _err("ONX-E7402",
                     f"{INSTALL_DIR} exists but is a symlink "
                     f"or not a directory, while {LOCK_NAME} "
                     f"locks zero packages; refusing unverified "
                     f"content",
                     f"{INSTALL_DIR} موجود بس رابط رمزي أو مش "
                     f"مجلد، و{LOCK_NAME} قافل صفر حزم؛ رفض "
                     f"محتوى غير متحقق منه",
                     "remove it deliberately, then run "
                     "onx pkg install",
                     "شيله بقصد وبعدين شغّل onx pkg install")
            entries = sorted(os.listdir(base))
            if entries:
                _err("ONX-E7402",
                     f'installed packages contain unexpected '
                     f'"{entries[0]}" while {LOCK_NAME} locks '
                     f"zero packages; refusing to build "
                     f"against unverified code",
                     f'الحزم المثبتة فيها "{entries[0]}" غير '
                     f"متوقع و{LOCK_NAME} قافل صفر حزم؛ رفض "
                     f"البناء ضد كود غير متحقق منه",
                     "remove it deliberately, then run "
                     "onx pkg install",
                     "شيله بقصد وبعدين شغّل onx pkg install",
                     data={"package": entries[0]})
        return
    if not os.path.isdir(base) or os.path.islink(base):
        _err("ONX-E7401",
             f"packages are locked but not installed "
             f"({INSTALL_DIR} is missing); run onx pkg install "
             f"(builds never install silently)",
             f"الحزم مقفولة بس مش مثبتة ({INSTALL_DIR} مفقود)؛ "
             f"شغّل onx pkg install (البناء مش بيثبّت بصمت)",
             "run onx pkg install",
             "شغّل onx pkg install")
    expected = {pkg["name"]: pkg for pkg in packages}
    try:
        entries = sorted(os.listdir(base))
    except OSError as e:
        _err("ONX-E7402",
             f"cannot read installed packages ({e})",
             f"مش قادر يقرأ الحزم المثبتة ({e})",
             "run onx pkg install",
             "شغّل onx pkg install")
    for entry in entries:
        if entry not in expected:
            _err("ONX-E7402",
                 f'installed packages contain unexpected '
                 f'"{entry}" which is not in {LOCK_NAME}; '
                 f"refusing to build against unverified code",
                 f'الحزم المثبتة فيها "{entry}" غير متوقع ومش في '
                 f"{LOCK_NAME}؛ رفض البناء ضد كود غير متحقق منه",
                 "remove it deliberately, then run "
                 "onx pkg install",
                 "شيله بقصد وبعدين شغّل onx pkg install",
                 data={"package": entry})
    for name, pkg in sorted(expected.items()):
        pkg_root = os.path.join(base, name)
        if os.path.islink(pkg_root) or not os.path.isdir(pkg_root):
            _err("ONX-E7402",
                 f'installed package "{name}" is missing or a '
                 f"symlink; run onx pkg install",
                 f'الحزمة المثبتة "{name}" مفقودة أو رابط رمزي؛ '
                 f"شغّل onx pkg install",
                 "run onx pkg install",
                 "شغّل onx pkg install", data={"package": name})
        expected_dirs = set()
        for rel in pkg["file_hashes"]:
            parts = rel.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                expected_dirs.add("/".join(parts[:i]))
        found = {}
        found_dirs = set()
        for dirpath, dirnames, filenames in os.walk(pkg_root):
            dirnames.sort()
            for dirname in dirnames:
                full = os.path.join(dirpath, dirname)
                rel = os.path.relpath(
                    full, pkg_root).replace(os.sep, "/")
                if os.path.islink(full):
                    _err("ONX-E7402",
                         f'installed package "{name}" contains '
                         f'symlinked directory "{rel}"; refusing '
                         f"unverified code",
                         f'الحزمة المثبتة "{name}" فيها مجلد رابط '
                         f'رمزي "{rel}"؛ رفض كود غير متحقق منه',
                         "run onx pkg install",
                         "شغّل onx pkg install",
                         data={"package": name})
                found_dirs.add(rel)
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(
                    full, pkg_root).replace(os.sep, "/")
                limit = MAX_MANIFEST_BYTES \
                    if rel == MANIFEST_NAME else MAX_FILE_BYTES
                try:
                    raw = _read_regular(
                        full, rel, max_bytes=limit,
                        code="ONX-E7402")
                except PackageError:
                    # Oversize or non-regular installed content
                    # is a changed entry, named below with the
                    # rest, not a separate silent path.
                    raw = None
                    found[rel] = None
                    continue
                found[rel] = _sha256(raw) if raw is not None \
                    else None
        changed = sorted(
            rel for rel in set(found) | set(pkg["file_hashes"])
            if found.get(rel) != pkg["file_hashes"].get(rel))
        changed += sorted(
            rel + "/" for rel in found_dirs - expected_dirs)
        changed += sorted(
            rel + "/" for rel in expected_dirs - found_dirs)
        if changed:
            _err("ONX-E7402",
                 f'installed package "{name}" does not match '
                 f'{LOCK_NAME} (changed: '
                 f'{", ".join(changed)}); content was tampered '
                 f"with after install and nothing is repaired "
                 f"silently -- run onx pkg install deliberately",
                 f'الحزمة المثبتة "{name}" مش مطابقة لـ'
                 f'{LOCK_NAME} (اتغيّر: {", ".join(changed)})؛ '
                 f"محتوى اتعبث فيه بعد التثبيت ومفيش إصلاح صامت "
                 f"— شغّل onx pkg install بقصد",
                 "run onx pkg install deliberately",
                 "شغّل onx pkg install بقصد",
                 data={"package": name})


def module_map(root, packages, base=None):
    """{package name: entry module path} under an install base."""
    base = base or os.path.join(root, INSTALL_DIR)
    return {pkg["name"]: os.path.join(base, pkg["name"],
                                      pkg["name"] + ".onx")
            for pkg in packages}


def import_context(root_manifest, packages, root_dir=None,
                   base=None, entry_of=None):
    """Who may import what, for the compiler's ghost check.

    ``entries`` maps each locked package to its entry module.
    ``importers`` lists, per importing tree, the manifest name
    and the exact set of packages that tree's manifest
    declares: the root project (when ``root_dir`` is given)
    and every package at its source/staged/installed root.
    The compiler refuses an import of a locked package the
    importer's own manifest does not declare, so a transitive
    dependency cannot be used by a tree that never declared
    it.  Internal modules of the same package and stdlib
    modules stay importable (stdlib shadowing is refused in
    package_files and again in the compiler).
    """
    if entry_of is not None:
        entries = {pkg["name"]: entry_of(pkg)
                   for pkg in packages}
        pkg_root = {pkg["name"]: os.path.dirname(entry_of(pkg))
                    for pkg in packages}
    else:
        entries = module_map(root_dir, packages, base=base)
        install_base = base or os.path.join(root_dir, INSTALL_DIR)
        pkg_root = {pkg["name"]: os.path.join(install_base,
                                              pkg["name"])
                    for pkg in packages}
    importers = []
    if root_dir is not None:
        importers.append({
            "name": root_manifest["name"],
            "root": os.path.realpath(root_dir),
            "allowed": {dep["name"] for dep in
                        root_manifest["dependencies"]},
            "is_package": False,
        })
    for pkg in packages:
        importers.append({
            "name": pkg["name"],
            "root": os.path.realpath(pkg_root[pkg["name"]]),
            "allowed": {dep["name"] for dep in
                        pkg["manifest"]["dependencies"]},
            "is_package": True,
        })
    return {"entries": entries, "importers": importers}


def verify_installed(root, display_root=None):
    """Lock + installed tree verified; return (manifest, ctx).

    This is the gate build/check/run pass before compiling a
    project that declares packages: tampering anywhere fails
    here, before any build, with a package diagnostic.  The
    context carries the per-importer declared-dependency
    sets, so ghost imports fail in the compiler too.
    """
    root_manifest, packages = verify_lock(root, display_root)
    _installed_files(root, packages)
    context = import_context(root_manifest, packages,
                             root_dir=root)
    return root_manifest, context, packages


def _check_packages(packages, entry_of, check_fn,
                    root_manifest=None):
    """Run the language check over every package file.

    check_fn(path, context, package_name) checks the file as
    an imported module (never as an entry) and raises on
    failure; it may return a contract-count dict.  Every .onx
    file is checked, not only the entry, so a broken or
    entry-shaped helper cannot hide.  The context's importer
    roots are the very trees being checked (source at lock,
    staged copy at install), so ghost and stdlib-shadow
    imports are judged where the code actually sits.
    """
    totals = {"proven": 0, "unproven": 0, "broken": 0}
    if check_fn is None:
        return totals
    context = import_context(root_manifest or {"name": "",
                                               "dependencies": []},
                             packages, entry_of=entry_of)
    for pkg in packages:
        pkg_root = os.path.dirname(entry_of(pkg))
        for rel in sorted(pkg["files"]):
            if not rel.endswith(".onx"):
                continue
            counts = check_fn(
                os.path.join(pkg_root, *rel.split("/")),
                context, pkg["name"])
            if counts:
                for key in totals:
                    totals[key] += counts.get(key, 0)
    return totals


def cmd_lock(root, display_root=None, check_fn=None):
    """Resolve, check every package, write onx.lock atomically."""
    display_root = display_root or root
    root_manifest, root_raw, packages = resolve(root, display_root)
    totals = _check_packages(
        packages,
        lambda pkg: os.path.join(pkg["root"],
                                 pkg["name"] + ".onx"),
        check_fn, root_manifest=root_manifest)
    document = lock_document(root_manifest, root_raw, packages)
    payload = _lock_bytes(document)
    if len(payload) > MAX_LOCK_BYTES:
        _err("ONX-E7401",
             f"the lock for these packages would be "
             f"{len(payload)} bytes, over the declared "
             f"{MAX_LOCK_BYTES}-byte lock limit; refusing to "
             f"write a lock this tool would then refuse to read",
             f"قفل الحزم دي كان هيبقى {len(payload)} بايت، فوق "
             f"حد القفل المعلن {MAX_LOCK_BYTES} بايت؛ رفض كتابة "
             f"قفل الأداة نفسها هترفض قراءته بعدين",
             "reduce the number of packages or files",
             "قلّل عدد الحزم أو الملفات")
    lock_path = os.path.join(root, LOCK_NAME)
    fd, tmp = tempfile.mkstemp(prefix=".onx-lock-", dir=root)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
        os.replace(tmp, lock_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            if os.path.lexists(tmp):
                raise PackageError(
                    "ONX-E7401",
                    f'lock failed and its temporary file '
                    f'"{os.path.basename(tmp)}" could not be '
                    f"removed; it was left in place rather "
                    f"than hidden -- remove it deliberately",
                    f"القفل فشل وملفه المؤقت "
                    f'"{os.path.basename(tmp)}" ما اتشالش؛ اتساب '
                    f"في مكانه بدل ما يستخبى — شيله بقصد",
                    "remove the temporary file deliberately",
                    "شيل الملف المؤقت بقصد")
        raise
    return root_manifest, packages, totals, []


def _previous_tree_inventory(onx_dir):
    """Names of the previous installed packages, or refuse.

    Install replaces the previous tree, so what is there must
    be exactly a package-shaped tree an earlier install could
    have written: real directories named as packages, holding
    only onx.toml and .onx regular files, no symlinks, no
    hidden or empty directories, and nothing else anywhere in
    ``.onx``.  Anything else is somebody's content, not ours
    to delete: the install refuses by name and leaves every
    byte exactly as found.  A symlink or plain file where the
    packages directory belongs is refused the same way, never
    moved aside and orphaned.
    """
    def refuse(what_en, what_ar):
        _err("ONX-E7404",
             f"refusing to install over {what_en}; install "
             f"never silently deletes earlier content, so it "
             f"was left exactly as found -- remove it "
             f"deliberately and run onx pkg install again",
             f"رفض التثبيت فوق {what_ar}؛ التثبيت مش بيحذف "
             f"محتوى سابق بصمت أبدًا، فاتساب زي ما اتلقى "
             f"بالضبط — شيله بقصد وشغّل onx pkg install تاني",
             "remove the named content deliberately, then "
             "run onx pkg install",
             "شيل المحتوى المسمى بقصد وبعدين شغّل "
             "onx pkg install")

    if not os.path.lexists(onx_dir):
        return []
    for entry in sorted(os.listdir(onx_dir)):
        if entry != "packages":
            refuse(f'unexpected ".onx/{entry}"',
                   f'".onx/{entry}" غير المتوقع')
    base = os.path.join(onx_dir, "packages")
    if not os.path.lexists(base):
        return []
    if os.path.islink(base) or not os.path.isdir(base):
        refuse('".onx/packages", which is a symlink or not a '
               "directory",
               '".onx/packages" وهو رابط رمزي أو مش مجلد')
    names = []
    for entry in sorted(os.listdir(base)):
        pkg_root = os.path.join(base, entry)
        if os.path.islink(pkg_root) or \
                not os.path.isdir(pkg_root) or \
                not _NAME_RE.match(entry):
            refuse(f'unexpected ".onx/packages/{entry}"',
                   f'".onx/packages/{entry}" غير المتوقع')
        names.append(entry)
        for dirpath, dirnames, filenames in os.walk(pkg_root):
            dirnames.sort()
            if not dirnames and not filenames:
                rel = os.path.relpath(dirpath, base).replace(
                    os.sep, "/")
                refuse(f'empty directory ".onx/packages/{rel}"',
                       f'المجلد الفارغ ".onx/packages/{rel}"')
            for dirname in dirnames:
                full = os.path.join(dirpath, dirname)
                rel = os.path.relpath(full, base).replace(
                    os.sep, "/")
                if os.path.islink(full) or \
                        dirname.startswith("."):
                    refuse(f'".onx/packages/{rel}"',
                           f'".onx/packages/{rel}"')
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, base).replace(
                    os.sep, "/")
                if os.path.islink(full) or \
                        not os.path.isfile(full) or \
                        (filename != MANIFEST_NAME and
                         not filename.endswith(".onx")):
                    refuse(f'".onx/packages/{rel}"',
                           f'".onx/packages/{rel}"')
    return names


def cmd_install(root, display_root=None, check_fn=None):
    """Install the locked packages into .onx/packages.

    The staged copy is hash-verified and language-checked
    before it replaces the previous tree; on any failure the
    previous tree is untouched and staging is removed (a
    staging tree that cannot be removed is named in an
    error, never orphaned silently).  Unknown earlier
    content refuses the install by name (see
    _previous_tree_inventory); replacing a previous
    package-shaped tree is reported by package name in the
    returned list, never silent.
    """
    display_root = display_root or root
    root_manifest, packages = verify_lock(root, display_root)
    onx_dir = os.path.join(root, ".onx")
    if os.path.islink(onx_dir) or (os.path.lexists(onx_dir)
                                   and not os.path.isdir(onx_dir)):
        _err("ONX-E7404",
             '".onx" in the project is a symlink or not a '
             "directory; refusing to install through it "
             "(packages install inside the project only); it "
             "was left exactly as found",
             '".onx" في المشروع رابط رمزي أو مش مجلد؛ رفض '
             "التثبيت من خلاله (الحزم بتتثبت جوه المشروع بس)؛ "
             "اتساب زي ما اتلقى بالضبط",
             "replace .onx with a real directory",
             "استبدل .onx بمجلد حقيقي")
    replaced = _previous_tree_inventory(onx_dir)
    os.makedirs(onx_dir, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".staging-", dir=onx_dir)
    failure = None
    try:
        staged_base = os.path.join(staging, "packages")
        os.makedirs(staged_base)
        _write_tree(staged_base, packages)
        # Verify the staged bytes are exactly the locked bytes.
        for pkg in packages:
            for rel, raw in sorted(pkg["files"].items()):
                target = os.path.join(staged_base, pkg["name"],
                                      *rel.split("/"))
                with open(target, "rb") as f:
                    if _sha256(f.read()) != \
                            pkg["file_hashes"][rel]:
                        _err("ONX-E7402",
                             f'staged package "{pkg["name"]}" '
                             f'file "{rel}" does not match '
                             f"{LOCK_NAME}; install aborted, "
                             f"previous tree untouched",
                             f'ملف الحزمة المرحلية "{pkg["name"]}" '
                             f'"{rel}" مش مطابق لـ{LOCK_NAME}؛ '
                             f"التثبيت اتوقف والشجرة السابقة زي ما هي",
                             "retry onx pkg install",
                             "حاول onx pkg install تاني",
                             data={"package": pkg["name"]})
        totals = _check_packages(
            packages,
            lambda pkg: os.path.join(staged_base, pkg["name"],
                                     pkg["name"] + ".onx"),
            check_fn, root_manifest=root_manifest)
        target_base = os.path.join(root, INSTALL_DIR)
        previous = None
        if os.path.lexists(target_base):
            previous = tempfile.mkdtemp(prefix=".previous-",
                                         dir=onx_dir)
            os.rmdir(previous)
            os.replace(target_base, previous)
        try:
            os.replace(staged_base, target_base)
        except BaseException:
            if previous is not None and \
                    not os.path.lexists(target_base):
                os.replace(previous, target_base)
                previous = None
            raise
        if previous is not None:
            shutil.rmtree(previous, ignore_errors=True)
            if os.path.lexists(previous):
                _err("ONX-E7401",
                     f"packages are installed, but the "
                     f"previous tree at "
                     f'".onx/{os.path.basename(previous)}" '
                     f"could not be removed; it was left in "
                     f"place and named here rather than "
                     f"orphaned silently -- remove it "
                     f"deliberately",
                     f"الحزم اتثبتت، بس الشجرة السابقة في "
                     f'".onx/{os.path.basename(previous)}" ما '
                     f"اتشالتش؛ اتسابت في مكانها واتسمّت هنا بدل "
                     f"ما تبقى يتيمة بصمت — شيلها بقصد",
                     "remove the named previous tree "
                     "deliberately",
                     "شيل الشجرة السابقة المسماة بقصد")
        return root_manifest, packages, totals, replaced
    except BaseException as e:
        failure = e
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        if os.path.lexists(staging) and failure is None:
            _err("ONX-E7401",
                 f"packages are installed, but the staging "
                 f'tree ".onx/{os.path.basename(staging)}" '
                 f"could not be removed; it was left in place "
                 f"and named here rather than orphaned "
                 f"silently -- remove it deliberately",
                 f"الحزم اتثبتت، بس شجرة المرحلة "
                 f'".onx/{os.path.basename(staging)}" ما '
                 f"اتشالتش؛ اتسابت في مكانها واتسمّت هنا بدل ما "
                 f"تبقى يتيمة بصمت — شيلها بقصد",
                 "remove the named staging tree deliberately",
                 "شيل شجرة المرحلة المسماة بقصد")


def cmd_verify(root, display_root=None):
    root_manifest, _context, packages = verify_installed(
        root, display_root)
    return root_manifest, packages, None, []
