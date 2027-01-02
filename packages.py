#!/usr/bin/env python3
"""Local locked packages for ONYX (milestone 5 slice 5.4).

Owner-approved 2027-01-02: Abdullah approved the ten
recommendations and his three conditions, and 5.4 is
officially IN_PROGRESS (see PLAN.md and
MILESTONE5-DESIGN.md section 7).  The settled decisions
implemented here, each declared rather than silent:
local sources only; exact X.Y.Z pins; a SHA-256
fingerprint of every file verified before install and
again at verify; version conflicts and dependency
cycles refused; an allowlist of package content with
dangerous paths refused; declared size/count limits;
the ``onx pkg`` commands over ``onx.toml``/``onx.lock``;
and scripts or foreign files refused, with nothing in
a package ever executed.  In detail:

- Local path sources only.  No network code exists in this
  module at all: a dependency naming a url/git/registry source
  is rejected explicitly (ONX-E7404), never fetched.  Every
  component of a dependency path other than ``.``/``..``
  must be a portable component itself (no Windows device
  name, trailing dot/space or empty component), refused at
  manifest parse even if it would resolve away.
- Exact version pins only (strict X.Y.Z) in the manifest; no
  ranges, so resolution never chooses a version silently.  A
  conflict (two requesters, two versions or two sources) is an
  explicit error naming both requesters and both pins, and a
  dependency cycle is refused by name the same way.
- ``onx.lock`` records one resolved version per dependency, its
  local source relative to the project root, the SHA-256 of
  every file and a package digest over them.  Build/check read
  the lock only: a manifest changed without ``onx pkg lock``
  is a stale-lock error, and any byte changed in a source, the
  lock, or the installed copy is a hash error before any build.
  Nothing is re-fetched or repaired silently.  Writing a
  lock replaces an existing ``onx.lock`` symlink/junction
  itself with a regular lock file, announced in the
  output naming the link target, and never writes
  through the link; any other non-regular sole-link
  occupant (a FIFO, directory, device or hard link) is
  refused and left exactly as found, and the previous
  lock entry is renamed aside and verified there
  (identity, exact bytes or link target) before the
  new lock is linked into the freed name without
  overwriting, so one swapped in during the write is
  preserved and described as found instead of silently
  deleted, and the warning names the captured target
  only when that exact link was replaced.  Restoring
  an aside entry is likewise no-replace (``os.link``/
  ``os.symlink``; a directory or junction is left at
  its named aside location), never a rename back over
  an entry planted in the restore window, and neither
  the temp nor the previous entry is deleted before
  the post-write verification passes: the installed
  lock's inode and exact bytes are compared, a
  preserved entry at cleanup is carried through that
  verification and its recovery (the exact previous
  entry restored from its backup name), so tampering
  during the link never leaves a polluted lock
  installed with the previous lock silently gone.
  Declared limit, the one window no spelling here
  closes: verified deletion re-verifies identity
  (and exact bytes or link target) immediately
  before its unlink/rmdir, but neither Linux nor
  Windows offers an atomic compare-and-delete by
  name, so an entry swapped in during that final
  verify-to-unlink window cannot be distinguished
  by the unlink itself; every wider window is
  closed by the no-replace operations above, and
  that last window is declared, never claimed
  closed.  The verified
  packages' held bytes travel with the import context as
  source overrides, so build/check compile exactly the
  bytes the gate verified, never a re-read of the installed
  tree by path after verification.  The project root's own
  directory identity is snapshotted around the lock check
  (and the whole installed-tree gate), so a root swapped
  for an identical copy during the check, and swapped back,
  aborts instead of blessing one tree while the build reads
  another.  An empty root is the current directory at every
  entry point, exactly as the omitted [dir] default spells
  it.
- No install/build scripts: a package is ``onx.toml`` plus
  ``.onx`` files only.  Any other file (a script included) is
  rejected by name before anything is copied, and nothing in a
  package is ever executed at lock/install time.  Symlinks,
  Windows junctions (a link wherever a symlink is, in
  every check in this module) and hard links
  (``st_nlink > 1``) inside a package are
  rejected, so a package cannot smuggle in a file from
  outside itself under another name; a hard-linked
  manifest, lock, staged or installed file is refused the
  same way, so no trusted file is another name for a file
  someone outside the tree can rewrite.  Declared
  decision: the gate refuses every ``st_nlink > 1``
  trusted file, even one whose other name might also be
  inside the tree -- the names of an inode cannot be
  enumerated, so identity alone cannot prove no name
  lives outside the project, and the gate does not guess.  Package files
  are read through directory file descriptors with
  O_NOFOLLOW on the package root and every component
  where the platform
  offers it (a real-path and identity check before/after
  the read elsewhere), closing each parent descriptor as
  soon as its child is open, so an intermediate directory
  swapped for a symlink between inventory and read is
  refused, never followed outside, and a deep tree holds
  at most two descriptors at a time.
- Every package passes the language check (the caller's
  check_fn) at lock and at install.  The check is not
  optional by omission: cmd_lock/cmd_install called
  with no check_fn refuse
  explicitly before anything is written, unless the
  caller passes the declared allow_unchecked=True flag
  (the CLI always passes its checker).  What install
  writes is mode-capped -- directories at most 0o755,
  files at most 0o644, the umask only ever stricter --
  so a umask of 0 never leaves a world-writable tree.
  The check runs on the held bytes that
  were hashed -- handed to check_fn directly and as
  context source overrides for every package file, never
  re-read by path.  The check resolves only to those held
  bytes: a local import candidate whose real path is not
  a held override (the checked entry file and the stdlib
  excepted) is refused, so a module planted beside a
  package file during the check, or reached through a
  directory swapped for a symlink to outside, is never
  read and blessed.  Every checked file's and every
  package directory's on-disk identity is snapshotted
  around the check, so a swap-and-restore of either
  during it aborts instead of blessing unchecked bytes.
  Enumeration is bound the same way: every directory a
  verify/inventory walk lists has its link/device/inode/
  ctime identity (the root's from its pinned descriptor
  where the caller holds one) re-checked before and
  after its scan and after the whole walk, so a directory
  swapped for a symlink to an identical tree while it is
  listed cannot hide the real tree's extra entries behind
  the outside listing.  The parsed manifest of each package
  must match the manifest bytes inside its hashed file
  set, and the root manifest is re-read after resolution.
  A package that fails the check is not installed
  and a previous installed tree is left untouched.  Each file
  is checked as an imported module, never as an entry: a
  top-level print, a ui block, a ``def main`` or a ``main.onx``
  inside a package is refused at lock/install.  Declared
  limit: embedded tests are type-checked but NOT run at
  lock/install (nothing in a package is ever executed there);
  a failing embedded test is caught mandatorily at the first
  build/run/test of a program importing the package, before
  any artifact is produced.
- Owner closure decisions (2027-01-02), each announced
  rather than silent: a package source whose path passes
  through a ``.git`` or ``.venv`` directory is accepted
  with an explicit warning naming the source path at
  lock/install/verify; a deleted package source does not
  stop verify/check/build when the installed copy still
  matches the lock byte for byte (announced by name --
  the source is required again at lock/install/update;
  a broken link left where the source was counts as
  deleted, its occupant name judged as the locked
  location component by component against the declared
  path -- existing ancestors still resolve for real, so
  a retargeted ancestor or a tampered locked source
  still refuses -- and an inaccessible source is an
  explicit refusal, never treated as deleted);
  every ``.onx`` stem is unique inside its package, a
  repeated stem in another directory refused by name;
  ``pkg lock``/``pkg install`` hold an exclusive
  inter-process lock for the project (waiting is
  announced, a bounded wait that expires is an explicit
  failure, never two writers at once); and a staging
  tree orphaned by a killed install is recovered --
  removed and announced -- by the next install, only
  when it is exactly staging-shaped (mode caps
  included: no execute or special bit on a staged
  file, and no extended attribute on any entry, a
  capability included), anything else in it preserved
  and refused by name, and the announcement rides on
  the error when that install then fails for any other
  reason, early failures included -- tracked by an
  internal flag, so a failure message merely
  containing the announcement phrase cannot suppress
  the real announcement.  Tool directories at
  a package root (``.git``/``__pycache__``/``.onx``/
  ``.venv``, plus the root's own ``onx.lock`` and a
  ``.git`` file) are formally ignored: not copied, not
  hashed into the lock, never executed; the same names
  nested inside the package are not ignored.
- No ghost dependencies: the root may import only packages
  declared in the root manifest, and a package may import
  only packages declared in its own manifest (plus its own
  internal modules and the stdlib).  Importing a transitive
  or sibling package that the importer's manifest does not
  declare is an explicit error, even when that package is
  locked and installed for someone else.  A package file
  named after a stdlib module (``text.onx`` and friends) is
  refused, so a package cannot shadow the stdlib.  Reserved
  package/module names are the compiler's own set
  (onyx.py RESERVED_NAMES including every builtin, union
  frontend.py KEYWORDS, plus the declared extra ``ui``),
  so a package named ``len``/``int``/``type``/``self`` is
  refused exactly as the compiler refuses it as a module.
- Declared limits, all checked from file sizes before the
  bytes are read: at most 256 packages, 1000 files and
  16 MiB per package, 4 MiB per package file, a 256 KiB
  manifest and a 32 MiB lock, and across all packages
  together at most 10000 files and 64 MiB total, so the
  package content retained in memory is bounded by a
  declared total and refused from the inventory, before
  the bytes that would cross it are read.  Enumeration is
  bounded too: at most 10000 entries in one directory and
  32768 entries in one tree walk, counted while scanning
  and refused before any full sort of a hostile directory.
  Path shape is bounded too, declared and checked from the
  inventory (and, for a lock, before any path-claim trie is
  built): one package file path is at most 1024 components
  deep and 4096 characters, and all package file paths
  together carry at most 262144 components, so a hostile
  lock of deep distinct prefixes cannot amplify a bounded
  lock file into an unbounded claim trie.  The previous
  installed tree install is about to replace obeys the same
  declared shape and path budget (package/file/byte counts,
  per-file sizes, no case/normalization collision, file
  paths within the
  component budget and every fingerprinted path within a
  declared multiple of it), charged before its relative
  paths are built: a tree no install could have written is
  somebody's content, refused and preserved.  Directory
  paths in every package/verify/previous-tree walk also
  charge a declared character budget (8 Mi characters of
  relative paths in total, expected locked prefixes
  included), charged arithmetically before each path is
  built or retained: a shallow binary tree of
  200-character names is refused by characters early,
  where a depth-only budget never saw it.  Locked file
  paths in the verify walks charge one character budget
  shared across the whole verification (32 Mi characters,
  the lock's own size bound), never reset per package,
  and unexpected extra file paths charge the directory
  character budget the same shared way.  Parsing the
  lock is bounded the same way: at most 32768 JSON
  keys/elements/containers in total, counted before
  ``json.loads`` builds anything, so a 32 MiB lock of
  millions of tiny elements is refused from its token
  count, never materialized.  A manifest declares at most
  256 dependencies.  The lock
  must be byte-for-byte
  the canonical form ``onx pkg lock`` writes: a formatting-
  only edit of the lock is tampering (ONX-E7402), exactly like
  a changed hash, and semantic edits (a bool where an int
  belongs included) are refused, never coerced.
- Install never silently deletes earlier content: unknown
  content in ``.onx`` or in the previous installed tree (a
  stray file, a symlink or junction, a non-package entry)
  refuses the
  install by name and is left exactly as found; replacing a
  previous package-shaped tree is reported by name.  Verify
  detects extras even with zero locked packages, including
  extra empty directories in the installed tree.  The
  An existing empty ``.onx/packages`` tree is reported
  as replaced by name, and one planted during the check
  aborts the install preserved (the base directory's
  inode is part of the previous-tree fingerprint).
  ``.onx`` itself is pinned by descriptor for the whole
  install where the platform offers dir_fd: staging is
  created relative to the pinned directory, the swap
  renames relative to it, staged/installed hashing is
  relative to pinned package roots, and cleanup removes
  relative to it.  The
  staging tree is written component by component through
  directory descriptors with O_NOFOLLOW|O_CREAT|O_EXCL
  (exclusive mkdir for directories), refusing anything
  pre-existing in it instead of following, truncating or
  reusing it; and the previous and staging trees are
  deleted bare, item by item, exactly the inventoried
  entries with identity re-verified before each unlink --
  never a blind recursive delete of whatever the tree
  holds at cleanup time, so content added or swapped in
  after the inventory is preserved and named, and nothing
  outside the tree is deleted through a swapped link.
- Install is race-checked around the language check, which
  is the long window a concurrent writer could use: after
  check_fn returns, the lock and its sources are re-verified,
  the previous tree is re-inventoried (names, sizes and
  mtimes, inodes and ctimes) and the staged tree is
  re-fingerprinted against
  the lock, all immediately before replacement, so content
  changed, added or deleted during the check aborts the
  install with the previous tree untouched instead of being
  installed or silently deleted.  After the swap the new
  installed tree is verified against the lock once more
  before the moved-aside previous tree is deleted, so a
  tree changed in the swap window is caught while the
  previous tree can still be restored (the changed tree
  is preserved under a named ``.failed-`` directory, never
  silently deleted); the previous tree is also inventoried
  again before deletion, and a staging
  or previous tree that cannot be removed is named in the
  error even when the install also failed for another
  reason -- never orphaned silently.  After the previous
  tree is deleted and staging cleaned up, .onx is
  inventoried one final time and the installed tree
  verified against the lock before success is returned.
  A write failure anywhere in lock/install (permissions,
  a full disk) is a package diagnostic, never a raw
  OSError, and every lock/install/verify error path --
  check_fn failures included -- clears its traceback
  frames, so holding a diagnostic never retains the
  resolved package bytes.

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
import collections
import contextlib
import errno
import hashlib
# No top-level ``import inspect``: inspect imports ``ast``, and
# onyx.py imports this module at startup, so that would make
# the compiler import Python's ast (test_frontend.py
# NoPythonAstTest).  _check_packages imports it lazily.
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
import unicodedata

# Path fingerprints live in fingerprint.py (shared with
# the compiler's plain source snapshots, which must not
# load this whole module at startup); re-exported here
# so every packages._path_fingerprint caller and test
# keeps the one implementation.
from fingerprint import (  # noqa: E402
    _fingerprint_from_stat, _open_nofollow,
    _path_fingerprint, _xattrs_of)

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
# Declared totals across every resolved package together:
# per-package limits alone would retain 256 x 16 MiB.  The
# cumulative inventory is refused before the bytes crossing
# the total are read, so retained package content in memory
# stays under MAX_TOTAL_PACKAGE_BYTES (plus one file being
# read).  Documented in --help with the per-package limits.
MAX_TOTAL_PACKAGE_FILES = 10000
MAX_TOTAL_PACKAGE_BYTES = 64 * 1024 * 1024
# Enumeration bounds, counted while scanning a directory or
# walking a tree and refused before a full sort: a hostile
# directory with millions of entries must fail explicitly
# instead of being materialized and sorted whole.
MAX_DIRECTORY_ENTRIES = 10000
MAX_TREE_ENTRIES = 32768
# More dependencies than packages can ever resolve is a
# malformed manifest, refused at parse time so the resolver
# queue stays bounded too.
MAX_DEPENDENCIES_PER_MANIFEST = MAX_PACKAGES
# One portable path component: at most 255 UTF-8 bytes (the
# Linux NAME_MAX and the Windows component limit agree
# there), and a portable relative path (a manifest
# dependency path, a lock source, a lock file entry) at
# most 4096 characters, so a hostile lock cannot make
# validation or a diagnostic materialize a 30M-character
# name: oversize slots are refused from their length and
# quoted truncated, never repr'd whole.
MAX_COMPONENT_BYTES = 255
MAX_PORTABLE_PATH_CHARS = 4096
# Declared path-shape budget: one package file path at
# most this many components deep, and every package file
# path in one resolution / one lock together at most this
# many components.  The lock side is counted before the
# path-claim trie is built (one trie node per component
# would otherwise let a 32 MiB lock of deep distinct
# prefixes allocate millions of nodes); the source side
# binds from the inventory, before bytes are read, so
# pkg lock never writes a lock its own validation would
# refuse for shape.
MAX_PACKAGE_PATH_DEPTH = 1024
MAX_TOTAL_PACKAGE_COMPONENTS = 262144
# Directory-path component budget: spelling every
# directory's relative path costs its depth, so a comb
# tree (a deep chain with many empty side directories at
# every level, all inside the entry/depth limits) makes
# the total quadratic in depth if each path is built and
# retained before any refusal.  Every directory path in a
# package source walk, an installed-tree verify walk and
# the previous-tree fingerprint therefore charges its
# depth arithmetically BEFORE its relative path is built,
# against this declared multiple of the file-path budget
# above (a legitimately deep tree -- one file at the
# depth limit -- carries ~512k directory-prefix
# components and must still lock, verify and be
# replaceable by the next install; the comb crosses this
# budget at a shallow depth and is refused there).
MAX_PACKAGE_DIR_COMPONENTS = 4 * MAX_TOTAL_PACKAGE_COMPONENTS
# The same budget in characters, not depth alone: a binary
# tree only 13 deep with 200-character names carries
# ~39M characters of directory relative paths (each one
# retained in found_dirs / pending rels / the changed
# sort), which the component budget (depth sum ~100k)
# never sees -- verify took ~11s and ~157MB on it.  Every
# directory path therefore also charges its relative-path
# length, arithmetically, before the path is built,
# against this declared total.  One legitimately maximal
# chain (1024 deep, 4096 characters, names front-loaded)
# carries ~3.2M prefix characters, so the budget admits
# it with margin; the long-name comb crosses it after a
# fraction of its directories and is refused there.
MAX_PACKAGE_DIR_CHARS = 8 * 1024 * 1024
# Locked file relative paths, charged across the WHOLE
# verification (installed verify and the staged/installed
# base walks alike), never reset per package: a per-package
# counter let 256 packages each spend the directory budget
# again on file paths alone.  The total is the lock's own
# declared size bound -- every locked relative path is
# spelled in the lock beside its hash, so a lockable set's
# paths together fit inside it -- and crossing it refuses
# explicitly, naming this limit, before more paths are
# materialized.
MAX_LOCKED_FILE_CHARS = MAX_LOCK_BYTES
MAX_PREVIOUS_TREE_COMPONENTS = MAX_PACKAGE_DIR_COMPONENTS
MAX_PREVIOUS_TREE_CHARS = MAX_PACKAGE_DIR_CHARS
# Declared lock-parse budget: JSON keys, list elements and
# containers together.  A canonical lock needs at most
# ~23k (10000 file entries, 256 packages); past this the
# lock is refused from a pre-parse token count, before
# json.loads can amplify 32 MiB of tiny elements into a
# far larger object graph.
MAX_LOCK_ELEMENTS = 32768
# Characters Windows forbids in a file or directory name:
# a component carrying one cannot be created there at all,
# so it is refused on every platform.
_WINDOWS_FORBIDDEN_CHARS = set(':?*<>|"')
# Sentinel for a found-but-unexpected/unreadable tree entry:
# distinct from both a hash and a missing entry's None, so
# an extra file always counts as changed.
_CHANGED = object()
# Windows device names: a file or directory with one of these
# stems (the part before the first dot) cannot be created or
# opened reliably on Windows, so a package carrying one is
# refused on every platform (the same package must install
# identically everywhere).  COM0/LPT0 and the superscript
# spellings COM¹/COM²/COM³ and LPT¹/LPT²/LPT³ are devices
# there too, as are the console streams CONIN$/CONOUT$.
_WINDOWS_DEVICE_NAMES = {
    "con", "prn", "aux", "nul", "conin$", "conout$",
    *(f"com{i}" for i in range(0, 10)),
    *(f"lpt{i}" for i in range(0, 10)),
    *(f"com{ch}" for ch in "¹²³"),
    *(f"lpt{ch}" for ch in "¹²³"),
}
# Directories never part of a package (not copied, not hashed):
# version-control and tool state, declared here and in --help.
IGNORED_DIRS = {".git", "__pycache__", ".onx", ".venv"}
# Files at a package ROOT likewise never part of the
# package: the package's own onx.lock (locking a package
# as a project in its own right must not break its
# consumers -- the lock is that project's, not package
# content, exactly like its .onx/ tree) and a .git FILE
# (a git worktree/submodule pointer, the file spelling of
# the ignored .git directory).  Nested onx.lock/.git
# entries are not ignored: only the root carries them.
IGNORED_ROOT_FILES = {LOCK_NAME, ".git"}

# \Z, never $: $ also matches just before a trailing
# newline, so "app\n" / "1.0.0\n" would pass as a name /
# version and name a different module / pin downstream.
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*\Z")
_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\."
                         r"(0|[1-9][0-9]*)\Z")
_SHA_RE = re.compile(r"^[0-9a-f]{64}\Z")
# Names an import can never mean a package.  This set is
# unified with the compiler, not hand-kept beside it: it is
# exactly onyx.py RESERVED_NAMES (BUILTINS included, so
# len/int/type/self/ok/result and friends are refused the
# same way the compiler's _is_reserved refuses them as a
# module name) union frontend.py KEYWORDS (async/await/
# nonlocal and the rest of the lexer keywords), plus the
# one declared extra "ui" (a package named ui would make
# `import ui` ambiguous with the ui block).  JS_RESERVED_NAMES
# in onyx.py is deliberately NOT included: the compiler
# reserves those in UI context only, and an ordinary module
# name like top/state stays importable exactly as the
# compiler allows it.  onyx.py imports this module, so the
# set cannot be imported from there without a cycle; a
# permanent test parses both compiler files and fails if
# this copy drifts from them.  Stdlib module names are
# refused on top of this set (a package shadowing stdlib
# would make `import text` ambiguous).
_RESERVED_NAMES = {
    "Err", "False", "None", "Ok", "Option", "Result", "Self", "Some",
    "String_", "True", "Vec", "_", "abs", "abstract", "and",
    "append_file", "args", "as", "assert", "async", "await", "become",
    "bool", "box", "break", "case", "catch", "checked_add",
    "checked_div", "checked_mul", "checked_sub", "class", "const",
    "continue", "crate", "def", "del", "do", "dyn", "elif", "else",
    "ensures", "enum", "err", "except", "exit", "extern", "false",
    "file_exists", "final", "finally", "float", "fn", "for", "from",
    "gen", "global", "if", "impl", "import", "in", "input", "int",
    "is", "is_err", "is_ok", "lambda", "len", "let", "loop", "macro",
    "match", "max", "min", "mod", "move", "mut", "nonlocal", "not",
    "ok", "ok_or", "or", "override", "parse_float", "parse_int",
    "pass", "print", "priv", "pub", "raise", "range", "read_file",
    "ref", "requires", "result", "return", "self", "static", "str",
    "struct", "super", "test", "trait", "true", "try", "type",
    "typeof", "ui", "unsafe", "unsized", "use", "virtual", "where",
    "while", "with", "write_file", "yield",
}


def _normalize_root(root):
    """An empty root is the current directory, everywhere.

    ``os.path.join("", name)`` and ``os.path.realpath("")``
    already mean the current directory, but ``os.open("")``,
    ``os.scandir("")`` and ``tempfile.mkstemp(dir="")`` fail:
    without one spelling, ``onx pkg lock ""`` resolved the
    current project and then failed writing its lock, and
    verify of the same project failed as tampering.  Every
    public entry point normalizes ``""`` to ``"."`` first,
    so the empty root is exactly the default root.
    """
    return "." if root == "" else root


def _normalize_roots(root, display_root=None):
    """(root, display_root) with the empty root unified."""
    root = _normalize_root(root)
    return root, display_root or root


def _stat_is_link(st):
    """True when an lstat result is a symlink or junction.

    A junction is a directory reparse point os.path.islink
    does not report; its lstat carries the Windows
    FILE_ATTRIBUTE_REPARSE_POINT bit (0x400) in
    st_file_attributes, exactly as a symlink's does, so one
    lstat answers the link question -- the old
    islink+isjunction spelling paid two stats per entry,
    and on Windows each stat re-resolves every component
    of a deep comb path (run 98: the packages suite timed
    out at 1200s there while the same suite took ~116s
    on Linux).  POSIX lstat results have no
    st_file_attributes; S_ISLNK alone decides.
    """
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & 0x400)


def _is_link(path):
    """A symlink OR a Windows junction: both are links here.

    A junction is a directory reparse point that
    os.path.islink does not report, yet following one leaves
    the tree exactly like following a symlinked
    directory
    (and a recursive delete that descends into one deletes
    the target's contents).  Every link check in this module
    goes through here, so a junction is refused wherever a
    symlink is: package, installed, previous and staging
    trees, .onx itself, and every component read or walked.
    """
    try:
        return _stat_is_link(os.lstat(path))
    except (OSError, ValueError):
        return False


def _normalize_link_target(target):
    r"""A link target with Windows' extended prefix removed.

    ``os.readlink`` on Windows spells an absolute target
    with the extended-length prefix -- ``\\?\C:\...``
    for a drive path, ``\\?\UNC\server\share\...``
    for a UNC path -- even when the link was planted with
    the plain spelling.  Comparing that raw spelling
    against the captured/planted plain target, naming it
    in a diagnostic, or recreating a restored link from
    it therefore mismatches the very target it denotes
    (Windows CI run 146: every lock-link restore case
    failed on the prefix alone, and a restore recreated
    the link under the prefixed spelling, so the occupant
    a diagnostic had to name was never even planted).
    Only those two exact spellings are canonicalized, to
    the plain drive/UNC spelling of the same target;
    every other target -- relative, POSIX, a device path
    (``\\.\...``), a volume GUID -- is returned
    byte-identical.  This canonicalizes spelling only:
    entry identity is still bound by the stat identity
    (dev/ino/mode/size/times) every caller checks beside
    the target, never by this string alone.  It is not
    gated on ``os.name`` so the Windows spelling is
    handled identically wherever it is read.
    """
    if not isinstance(target, str):
        return target
    if target.startswith("\\\\?\\"):
        rest = target[4:]
        if rest[:4].casefold() == "unc\\" and \
                len(rest) > 4 and not rest[4:].startswith("\\"):
            return "\\\\" + rest[4:]
        if len(rest) >= 3 and rest[0].isascii() and \
                rest[0].isalpha() and rest[1] == ":" and \
                rest[2] == "\\":
            return rest
    return target


# Format characters: in a path or file name these spoof the
# displayed order or shape of the name (a dependency path or
# lock entry that reads as one directory and names another),
# so they are refused in every path component, not merely
# escaped when quoted.  The rule is the whole Unicode Cf
# category, checked by category rather than a hand-kept list
# that a new or overlooked code point (soft hyphen U+00AD,
# Arabic number sign U+0600, invisible operators
# U+2061-U+2064, tag characters, ...) slips past.  The one
# explicit allowlist is ZWNJ (U+200C) and ZWJ (U+200D):
# Arabic-script names genuinely need them to shape words
# correctly, so an Arabic directory name carrying one is a
# real name, not a spoof.  The line/paragraph separators
# (U+2028/U+2029, Zl/Zp rather than Cf) are refused with
# them: invisible or line-breaking in a name, they make two
# different paths display as one (or one path as two log
# lines).  So are the invisible characters that are not Cf
# at all, which a category-only rule slips past: the
# default-ignorable code points outside Cf (combining
# grapheme joiner U+034F, Hangul fillers U+115F/U+1160,
# U+3164 and U+FFA0, Khmer inherent vowels U+17B4/U+17B5,
# Mongolian free variation selectors U+180B-U+180F,
# variation selectors U+FE00-U+FE0F and U+E0100-U+E01EF,
# the unassigned invisible operator U+2065 (Cn, so neither
# Cf nor any assigned invisible range catches it),
# the reserved default-ignorable ranges U+FFF0-U+FFF8 and
# U+E0000-U+E0FFF), every space separator but the plain
# space (NBSP U+00A0, U+1680, U+2000-U+200A, U+202F,
# U+205F, U+3000 -- each displays as a space and names a
# different file), the braille blank U+2800 and the object
# replacement character U+FFFC.  So are the Unicode
# noncharacters (U+FDD0-U+FDEF and U+xFFFE/U+xFFFF in
# every plane, U+FFFE/U+FFFF included): guaranteed never
# to be assigned for interchange, category Cn, they render
# invisibly or as a replacement glyph depending on the
# tool, so a name carrying one displays as a different
# name than it is.  All are refused in a name
# and escaped when quoted, exactly like a Cf character.
_ALLOWED_FORMAT = {0x200c, 0x200d}   # ZWNJ, ZWJ only
_HOSTILE_SEPARATORS = {0x2028, 0x2029}
_INVISIBLE_SINGLES = {0x034f, 0x2065, 0x2800, 0x3164,
                      0xffa0, 0xfffc}
_INVISIBLE_RANGES = (
    (0x115f, 0x1160), (0x17b4, 0x17b5), (0x180b, 0x180f),
    (0xfe00, 0xfe0f), (0xfff0, 0xfff8),
    (0x1bca0, 0x1bca3), (0x1d173, 0x1d17a),
    (0xe0000, 0xe0fff),
)
# Space separators (Zs) other than U+0020 itself.
_HOSTILE_SPACES = {0x00a0, 0x1680, 0x202f, 0x205f, 0x3000,
                   *range(0x2000, 0x200b)}


def _is_invisible(ch):
    code = ord(ch)
    if code in _HOSTILE_SPACES or code in _INVISIBLE_SINGLES:
        return True
    if code < 0x115f:
        return False
    return any(low <= code <= high
               for low, high in _INVISIBLE_RANGES)


def _is_noncharacter(ch):
    """A Unicode noncharacter: U+FDD0-U+FDEF, or a code
    point ending in FFFE/FFFF in any plane."""
    code = ord(ch)
    return 0xfdd0 <= code <= 0xfdef or \
        code & 0xfffe == 0xfffe


def _is_hostile_format(ch):
    # Fast path, verdict-identical: every hostile set
    # above starts at or above U+00A0 (hostile spaces;
    # invisibles at U+034F, separators at U+2028,
    # noncharacters at U+FDD0) and no Cf character is
    # below U+00AD, so a code point under U+00A0 -- all
    # of ASCII, which is nearly every manifest/name
    # character this judges per lock/install round --
    # is never hostile format.  Without it each such
    # character paid a unicodedata.category call (run
    # 118: the install-write rounds stack these scans).
    if ord(ch) < 0xa0:
        return False
    return ord(ch) in _HOSTILE_SEPARATORS or \
        _is_invisible(ch) or _is_noncharacter(ch) or (
            ord(ch) not in _ALLOWED_FORMAT and
            unicodedata.category(ch) == "Cf")


def _has_hostile_chars(text):
    """Controls, C1, surrogates (incl. surrogateescape names
    from non-UTF-8 filesystem entries), format chars or
    invisible non-Cf chars (fillers, variation selectors,
    non-plain spaces)."""
    return any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f or
               0xd800 <= ord(ch) <= 0xdfff or
               _is_hostile_format(ch) for ch in text)


def _is_portable_component(component):
    """One path component spelled the same on every platform.

    Refused: empty, ``.``/``..``, a slash or backslash, a
    Windows-forbidden character (``:?*<>|"``), more than
    255 UTF-8 bytes, leading/trailing whitespace, a
    trailing dot (Windows strips both, naming a different
    file), a Windows device stem -- the part before the
    *first* dot, so ``CON``, ``con.txt``, ``con.foo.onx``,
    ``aux .txt``, ``COM0``, ``com¹.onx`` and ``conin$.txt``
    are all devices there -- and any control, surrogate,
    format or invisible character (the whole Cf category
    except the allowlisted ZWNJ/ZWJ Arabic-script names
    need, plus the non-Cf invisibles: fillers, variation
    selectors and non-plain spaces).  The
    length is refused first, before any scan or encoding
    of a hostile component.
    """
    if not isinstance(component, str) or not component or \
            component in (".", ".."):
        return False
    if len(component) > MAX_COMPONENT_BYTES:
        return False
    if "/" in component or "\\" in component or \
            _WINDOWS_FORBIDDEN_CHARS.intersection(component):
        return False
    if component != component.strip() or \
            component.endswith("."):
        return False
    stem = component.split(".", 1)[0]
    if stem.strip().casefold() in _WINDOWS_DEVICE_NAMES:
        return False
    if _has_hostile_chars(component):
        return False
    return len(component.encode(
        "utf-8", "surrogatepass")) <= MAX_COMPONENT_BYTES


def _escaped_char(ch):
    """One character's escape_controls spelling."""
    code = ord(ch)
    if ch == "\n":
        return "\\n"
    if ch == "\r":
        return "\\r"
    if ch == "\t":
        return "\\t"
    if code < 0x20 or 0x7f <= code <= 0x9f:
        return "\\x%02x" % code
    if 0xd800 <= code <= 0xdfff or \
            _is_hostile_format(ch):
        return "\\u%04x" % code
    return ch


def escape_controls(text):
    """``text`` with terminal-hostile characters escaped visibly.

    Package error messages quote user-controlled names, paths
    and manifest tokens.  A raw ESC/OSC sequence, a newline
    forging a second log line, a C1 control, a bidi override
    or an invisible character (a filler, a variation
    selector, an NBSP posing as a space)
    in such a slot must never reach the terminal (or a JSON
    consumer's terminal) as-is: each is spelled ``\\x1b`` /
    ``\\u202e`` so the message shows exactly what was there.
    Ordinary text, Arabic included, is unchanged.  Very long
    slots are truncated with a declared marker so a megabyte
    name cannot flood the diagnostic -- truncated *before*
    escaping, so a 30M-character hostile lock name costs a
    4000-character slice here, never a 30M-entry escape list
    that is only cut down afterwards.
    """
    if not isinstance(text, str):
        text = str(text)
    truncated = len(text) > 4000
    if truncated:
        text = text[:4000]
    result = "".join(_escaped_char(ch) for ch in text)
    if len(result) > 4000:
        result = result[:4000]
        truncated = True
    if truncated:
        result += "...[truncated]"
    return result


def _short_repr(value, limit=120):
    """A bounded repr for a user-controlled diagnostic slot.

    ``{value!r}`` on a hostile lock slot (a 30M-character
    name, a million-entry list, a thousand-digit int) would
    materialize the whole slot in both languages before
    escape_controls ever truncates it.  Strings are sliced
    before repr, containers are named by type only, and a
    huge int by its bit length.
    """
    if isinstance(value, str):
        if len(value) <= limit:
            return repr(value)
        return (repr(value[:limit]) +
                f"...[truncated, {len(value)} chars]")
    if isinstance(value, bool) or value is None:
        return repr(value)
    if isinstance(value, int):
        if value.bit_length() <= 128:
            return repr(value)
        return f"<int with {value.bit_length()} bits>"
    if isinstance(value, float):
        return repr(value)
    return f"<{type(value).__name__}>"


def _short_slot(text, limit=120):
    """A bounded spelling of a slot quoted inside quotes."""
    if isinstance(text, str) and len(text) > limit:
        return text[:limit] + \
            f"...[truncated, {len(text)} chars]"
    return text


def _escape_data(value):
    if isinstance(value, str):
        return escape_controls(value)
    if isinstance(value, dict):
        return {escape_controls(key) if isinstance(key, str)
                else key: _escape_data(item)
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


def _free_error_frames(error):
    """Drop every traceback frame's locals from ``error``.

    A diagnostic the caller holds must not retain the
    resolved package bytes (up to the declared total)
    through the traceback frames that happened to hold
    them when the error was raised -- resolve, check_fn
    and install frames included, and chained context/cause
    errors with them.  The traceback's file/line shape is
    kept; only the frames' local variables are cleared.
    Called by the cmd_lock/cmd_install/verify wrappers on
    every error path, whatever raised it.
    """
    seen = set()
    stack = [error]
    while stack:
        current = stack.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        tb = current.__traceback__
        while tb is not None:
            try:
                tb.tb_frame.clear()
            except RuntimeError:
                pass    # an executing frame clears itself
            tb = tb.tb_next
        stack.append(current.__cause__)
        stack.append(current.__context__)


def _write_err(what_en, what_ar, detail, file=None, data=None):
    """A write failure as a package diagnostic, never raw.

    ``detail`` is the extracted strerror/type name, raised
    outside the except block by the callers, so no OSError
    traceback (or the frame locals in it) rides along.
    """
    _err("ONX-E7401",
         f"cannot write {what_en} ({detail})",
         f"مش قادر يكتب {what_ar} ({detail})",
         "fix the directory's permissions or free disk "
         "space, then retry",
         "صلّح صلاحيات المجلد أو فضّي مساحة قرص وبعدين "
         "حاول تاني", file=file, data=data)


def _manifest_err(en, ar, file, data=None):
    _err("ONX-E7401", en, ar,
         "fix onx.toml to the documented manifest form "
         "(see onx --help)",
         "صلّح onx.toml لصيغة البيان الموثقة (شوف onx --help)",
         file=file, data=data)


_STDLIB_NAMES_CACHE = None


def _stdlib_names():
    """Stdlib module names, listed once per process.

    The stdlib directory is part of the installed tool and
    does not change while it runs; listing it again for
    every manifest name, dependency and package file made
    a dense dependency graph pay a directory scan per edge.
    The cached frozenset is shared, never mutated.
    """
    global _STDLIB_NAMES_CACHE
    if _STDLIB_NAMES_CACHE is None:
        stdlib = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "stdlib")
        try:
            _STDLIB_NAMES_CACHE = frozenset(
                name[:-4] for name in os.listdir(stdlib)
                if name.endswith(".onx"))
        except OSError:
            _STDLIB_NAMES_CACHE = frozenset()
    return _STDLIB_NAMES_CACHE


# Source-path components that earn an explicit warning
# (owner decision 5.4-11): a package source inside a
# version-control or virtual-environment tree is accepted
# -- the lock hashes still bind every byte -- but never
# silently, because .venv in particular is usually a
# wrong path.  Only the source path itself is judged,
# component by component, in any letter case (a
# case-insensitive filesystem spells the same tree .GIT).
_WARNED_SOURCE_DIRS = {".git", ".venv"}


def _source_path_warnings(packages):
    """Warning lines for sources inside .git/.venv trees.

    One line per such package, naming the package and its
    locked source path, in the bilingual shape every
    package diagnostic carries.  The lines ride in the
    operation result's bound state (``warnings``) for the
    CLI to print; nothing here prints, so API callers see
    exactly what the CLI announces.
    """
    warnings = []
    for pkg in packages:
        # The locked source spelling first (what the user
        # wrote, relative to the project), then the real
        # directory: a source reached through a link into
        # a .venv, or a project itself inside one, passes
        # through the warned name either way.
        spellings = [pkg.get("source") or ""]
        root = pkg.get("root") or ""
        if root and not pkg.get("source_missing"):
            spellings.append(root.replace(os.sep, "/"))
        hit = None
        for spelling in spellings:
            for part in spelling.split("/"):
                if part.casefold() in _WARNED_SOURCE_DIRS:
                    hit = part
                    break
            if hit is not None:
                break
        if hit is None:
            continue
        shown = escape_controls(
            _short_slot(pkg.get("source") or root, 300))
        warnings.append(
            f'warning: package "{pkg["name"]}" source '
            f'"{shown}" passes through a "{hit}" directory; '
            f"it is accepted and hash-locked as written -- "
            f"if that path is a mistake, fix it in onx.toml "
            f"and run onx pkg lock again / تحذير: مصدر "
            f'الحزمة "{pkg["name"]}" ‏"{shown}" بيمر بمجلد '
            f'"{hit}"؛ مقبول ومقفول بالبصمة زي ما هو مكتوب '
            f"— لو المسار ده غلطة صلّحه في onx.toml وشغّل "
            f"onx pkg lock تاني")
    return warnings


def _missing_source_warnings(packages):
    """Warning lines for deleted sources verified installed.

    Owner decision 5.4-12: the hash-verified installed
    copy is enough for verify/check/build, announced by
    package name and locked source -- never a silent
    substitution, and lock/install still require the
    source itself.
    """
    warnings = []
    for pkg in packages:
        if not pkg.get("source_missing"):
            continue
        shown = escape_controls(
            _short_slot(pkg.get("source") or "", 300))
        warnings.append(
            f'warning: package "{pkg["name"]}" source '
            f'"{shown}" is deleted; the installed copy '
            f"matches {LOCK_NAME} byte for byte and is "
            f"what verify/check/build use -- restore the "
            f"source before onx pkg lock or install / "
            f'تحذير: مصدر الحزمة "{pkg["name"]}" ‏"{shown}" '
            f"محذوف؛ النسخة المثبتة مطابقة لـ{LOCK_NAME} "
            f"بالبايت وهي اللي verify/check/build بيستعملوها "
            f"— رجّع المصدر قبل onx pkg lock أو install")
    return warnings


def _check_name(name, file, what="package"):
    if not isinstance(name, str) or len(name) > 64 or \
            not _NAME_RE.match(name):
        _manifest_err(
            f'invalid {what} name "{_short_slot(name)}": a '
            f"package name is a module name (lowercase "
            f"letters, digits and underscores, starting with "
            f"a letter)",
            f'اسم {what} غير صالح "{_short_slot(name)}": اسم '
            f"الحزمة اسم وحدة (حروف صغيرة وأرقام وشرطة سفلية، "
            f"يبدأ بحرف)",
            file, {"package": _short_slot(name)})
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
            f'package "{package}" version '
            f'"{_short_slot(version)}" is not an exact X.Y.Z '
            f"pin; ranges are not supported and no version is "
            f"ever chosen silently",
            f'إصدار الحزمة "{package}" '
            f'‏"{_short_slot(version)}" مش تثبيت دقيق X.Y.Z؛ '
            f"النطاقات غير مدعومة ومفيش إصدار بيُختار بصمت",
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
    # Space/tab only, never str.strip(): that also strips
    # NBSP, form feed, vertical tab and U+2028/U+2029, so a
    # manifest spelled with those as separators -- invisible
    # or line-breaking in other tools, and not TOML
    # whitespace -- parsed as if they were plain spaces.
    return "".join(out).strip(" \t")


def _parse_string(token, file, what):
    # json.loads below is only the decoder; JSON is not
    # TOML.  The \/ escape and surrogate \u escapes (lone
    # or paired, spelling a character outside the BMP) are
    # JSON spellings no TOML reader takes for the same
    # manifest, so they are refused here instead of
    # silently meaning a path/name other tools refuse.
    if isinstance(token, str) and token.startswith('"'):
        i = 1
        while i < len(token):
            if token[i] != "\\":
                i += 1
                continue
            nxt = token[i + 1:i + 2]
            surrogate = False
            if nxt == "u":
                try:
                    surrogate = 0xd800 <= int(
                        token[i + 2:i + 6], 16) <= 0xdfff
                except ValueError:
                    surrogate = False
            if nxt == "/" or surrogate:
                _manifest_err(
                    f"{what} uses a string escape TOML does "
                    f"not allow (\\/ or a surrogate \\u "
                    f"escape); write the character itself "
                    f"or a \\u escape for a Unicode scalar "
                    f"value",
                    f"{what} بيستعمل هروب نص TOML ما "
                    f"بيسمحش بيه (\\/ أو هروب \\u "
                    f"لـsurrogate)؛ اكتب الحرف نفسه أو "
                    f"هروب \\u لقيمة يونيكود حقيقية", file)
            i += 2
    try:
        value = json.loads(token)
    except (ValueError, TypeError):
        value = None
    if not isinstance(value, str):
        _manifest_err(
            f"{what} must be a quoted string, got "
            f"{_short_repr(token)}",
            f"{what} لازم يكون نصًا مقتبسًا، جاء "
            f"{_short_repr(token)}", file)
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
    if not body.strip(" \t"):
        return []
    parts = [p.strip(" \t") for p in parts]
    if not all(parts):
        # A trailing, leading or doubled comma leaves an
        # empty entry: TOML refuses it, and silently
        # dropping it accepted a spelling no other TOML
        # reader would take for the same manifest.
        _manifest_err(
            f'dependency "{dep_name}" has an empty entry '
            f"(a trailing, leading or doubled comma)",
            f'الاعتماد "{dep_name}" فيه بند فارغ (فاصلة '
            f"أخيرة أو أولى أو مزدوجة)", file,
            {"package": dep_name})
    return parts


def _is_portable_relative_path(path):
    """A relative local path spelled the same on every platform.

    Refused: empty, absolute (``/x``, ``\\x``, ``//host/x``),
    drive-relative or drive-absolute (``C:x``, ``C:/x`` -- on
    Windows ``C:x`` silently means "relative to the current
    directory on drive C:", a different directory per shell),
    any backslash (a separator on Windows, a literal character
    on Linux, so the same manifest would name two different
    directories), a URL scheme, and any control, surrogate
    or bidi/format character (a NUL in particular must be an
    explicit rejection here, never a ValueError traceback
    from a path call downstream; a bidi override would
    display as a different directory than it names).
    Every component other than ``.``/``..`` must itself be
    a portable component (_is_portable_component, the same
    rule package files obey): a Windows device stem
    (``../CON/greeter``, ``../aux.txt/greeter``), a trailing
    dot or space (``../greeter./x``, ``../greeter /x``),
    leading whitespace, a forbidden character, an overlong
    component and the empty component of a doubled or
    trailing slash (``a//b``, ``../greeter/``) are all
    refused here, at manifest parse, even when the
    directory does not exist yet or the component would
    resolve away (``../CON/../greeter``) before resolution's
    canonical-source check could see it.  ``.`` and ``..``
    keep their relative-path meaning.
    """
    if not isinstance(path, str) or not path or \
            len(path) > MAX_PORTABLE_PATH_CHARS:
        return False
    if "\\" in path or path.startswith("/") or \
            re.match(r"^[A-Za-z]:", path) or \
            re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", path):
        return False
    if _has_hostile_chars(path):
        return False
    for part in path.split("/"):
        if part in (".", ".."):
            continue
        if not _is_portable_component(part):
            return False
    return not os.path.isabs(path)


def _is_canonical_lock_source(source):
    """A lock ``source`` in exactly the shape resolution writes.

    ``os.path.relpath`` of a real package directory: portable
    components, no empty or ``.`` component, no trailing
    slash, and no ``.onx`` component anywhere in any letter
    case (``.ONX`` is the same tool tree on a
    case-insensitive filesystem) -- an installed tree
    (``.onx/packages/...``) or other tool state is never a
    package source, so a lock naming one is tampering even
    before it is compared with resolution.  ``..`` may only
    lead: ``a/../b`` (or a trailing ``a/..``) is refused
    semantically, because relpath never writes it -- the
    canonical spelling of that directory is ``b`` -- so a
    lock carrying it was not written by ``onx pkg lock``.
    A ``CON`` or trailing-dot directory component is refused
    the same way: the same lock must name the same directory
    on Windows too.
    """
    if not _is_portable_relative_path(source):
        return False
    parts = source.split("/")
    if any(part in ("", ".") for part in parts):
        return False
    if any(part.casefold() == ".onx" for part in parts):
        return False
    seen_normal = False
    for part in parts:
        if part == "..":
            if seen_normal:
                return False
        else:
            seen_normal = True
    return all(part == ".." or _is_portable_component(part)
               for part in parts)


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
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*(.+)$", part)
        if not m:
            _manifest_err(
                f'dependency "{name}" entry {_short_repr(part)} is not '
                f"key = value",
                f'بند الاعتماد "{name}" ‏{_short_repr(part)} مش مفتاح = قيمة',
                file, {"package": name})
        key, value = m.group(1), m.group(2).strip(" \t")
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
             f'dependency "{name}" path "{_short_slot(path)}" is not a '
             f"portable relative local path; absolute, "
             f"drive-relative (C:foo), backslash, control/"
             f"bidi-character and network sources are refused, "
             f"and every component other than . or .. must be "
             f"portable itself (no Windows device name like "
             f"CON, no trailing dot or space, no empty "
             f"component from a doubled or trailing slash), "
             f"so a lock stays portable and nothing is fetched "
             f'-- use forward slashes, e.g. "../{name}"',
             f'مسار الاعتماد "{name}" ‏"{_short_slot(path)}" مش مسارًا محليًا '
             f"نسبيًا محمولًا؛ المصادر المطلقة وdrive-relative "
             f"(C:foo) والباك سلاش وأحرف التحكم والشبكية مرفوضة، "
             f"وكل مكوّن غير . أو .. لازم يبقى محمولًا بنفسه "
             f"(لا اسم جهاز ويندوز زي CON ولا نقطة أو مسافة "
             f"أخيرة ولا مكوّن فارغ من شرطة مزدوجة أو أخيرة) "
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
    # LF/CRLF lines only, never str.splitlines(): that also
    # splits on CR alone, form feed, vertical tab and
    # U+2028/U+2029, so a manifest other TOML readers see
    # as one line (or refuse) parsed here as several.
    for lineno, raw in enumerate(text.split("\n"), 1):
        if raw.endswith("\r"):
            raw = raw[:-1]
        # A raw control character (tab excepted) or DEL
        # anywhere on the line -- inside a string, a
        # comment, or between tokens -- is not TOML: other
        # readers refuse the manifest, so accepting it
        # here (a control in a comment used to parse)
        # meant the same file was two manifests.  A CR
        # left after the CRLF strip above is an interior
        # or doubled CR and is refused the same way.
        if any((ord(ch) < 0x20 and ch != "\t") or
               ord(ch) == 0x7f for ch in raw):
            _manifest_err(
                f"line {lineno}: control character in the "
                f"manifest (only tab is allowed raw; escape "
                f"it inside a string or remove it)",
                f"سطر {lineno}: حرف تحكم في البيان "
                f"(التاب بس المسموح خام؛ اهربه جوه نص أو "
                f"شيله)", file)
        line = _strip_comment(raw)
        if not line:
            continue
        if line.startswith("["):
            m = re.match(r"^\[([A-Za-z_][A-Za-z0-9_]*)\]$", line)
            if not m or m.group(1) not in ("package",
                                           "dependencies"):
                _manifest_err(
                    f"line {lineno}: unknown manifest section "
                    f"{_short_repr(line)} (only [package] and "
                    f"[dependencies] are read)",
                    f"سطر {lineno}: قسم بيان غير معروف "f"{_short_repr(line)} "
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
                f"section: {_short_repr(line)}",
                f"سطر {lineno}: بند بيان برّه أي قسم: "f"{_short_repr(line)}",
                file)
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*(.+)$", line)
        if not m:
            _manifest_err(
                f"line {lineno}: not a key = value entry: "f"{_short_repr(line)}",
                f"سطر {lineno}: مش بند مفتاح = قيمة: "f"{_short_repr(line)}", file)
        key, token = m.group(1), m.group(2).strip(" \t")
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
    if not re.match(r"^(0|[1-9][0-9]*)\Z", pkg["edition"]):
        # Digits only, and no leading zeros: edition = 01
        # is not a TOML integer, so no other TOML reader
        # takes this manifest for the same one.  A sign or
        # digit separators are outside the documented
        # subset and refused the same explicit way.
        _manifest_err(
            f'package "{name}" edition {_short_repr(pkg["edition"])} is '
            f"not an integer in the documented manifest "
            f"form (digits only, no leading zeros, sign "
            f"or separators)",
            f'إصدار لغة الحزمة "{name}" ‏{_short_repr(pkg["edition"])} مش عددًا '
            f"صحيحًا بصيغة البيان الموثقة (أرقام بس، بلا "
            f"أصفار بادئة ولا إشارة ولا فواصل)",
            file, {"package": name})
    # Compare as text first: int() on an edition token with
    # thousands of digits raises ValueError (the int digit
    # limit), which must be this explicit rejection, never a
    # traceback.
    edition_text = pkg["edition"]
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
    if len(sections.get("dependencies", {})) > \
            MAX_DEPENDENCIES_PER_MANIFEST:
        _manifest_err(
            f'package "{name}" declares '
            f'{len(sections["dependencies"])} dependencies, '
            f"over the declared "
            f"{MAX_DEPENDENCIES_PER_MANIFEST}-dependency limit "
            f"per manifest (at most {MAX_PACKAGES} packages "
            f"can ever resolve)",
            f'الحزمة "{name}" معلنة '
            f'{len(sections["dependencies"])} اعتماد، فوق حد '
            f"الاعتماديات المعلن "
            f"{MAX_DEPENDENCIES_PER_MANIFEST} لكل بيان (أقصى "
            f"{MAX_PACKAGES} حزمة ممكن تتحل أصلًا)",
            file, {"package": name})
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


def _refuse_hardlink(display, code, file=None, data=None):
    """A trusted file with st_nlink > 1 is refused.

    A hard link is a symlink's quieter twin: the name inside
    the package (or the manifest, lock, staged or installed
    tree) is another name for a file outside it, so bytes
    can be smuggled in -- or rewritten afterwards from
    outside -- without any link for the symlink checks to
    see.  The file must be its own file.
    """
    merged = dict(data or {})
    merged.setdefault("kind", "hardlink")
    _err(code,
         f'"{display}" is a hard link (more than one name '
         f"for the same file); refusing it, because a "
         f"manifest, lock or package file must be its own "
         f"file, not another name for a file outside the "
         f"tree that could be rewritten from there",
         f'"{display}" رابط صلب (أكتر من اسم لنفس الملف)؛ '
         f"مرفوض، لأن البيان أو القفل أو ملف الحزمة لازم "
         f"يبقى ملفه هو، مش اسمًا تاني لملف برّه الشجرة "
         f"ممكن يتعاد كتابته من هناك",
         "replace the hard link with a copy of the file",
         "استبدل الرابط الصلب بنسخة من الملف",
         file=file if file is not None else display,
         data=merged)


def _read_regular(path, file_for_error, max_bytes=None,
                  code="ONX-E7401"):
    """Bytes of a regular file; anything else is explicit.

    The size limit is enforced from ``lstat`` before a single
    byte is read, and the read itself is capped at
    ``max_bytes + 1`` so a file growing under us cannot make
    us read it whole either.  The open is O_NOFOLLOW and the
    opened descriptor is fstat-checked, so a file swapped
    for a symlink (or a FIFO, or an oversize file) between
    lstat and open is refused, never followed.  Only a
    genuinely missing file returns None; a permission or
    other OS error is an explicit diagnostic naming the
    file, never a bare OSError traceback and never
    misreported as "missing".
    """
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as e:
        _err(code,
             f'cannot read "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f'مش قادر يقرأ "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the file's permissions, then retry",
             "صلّح صلاحيات الملف وبعدين حاول تاني",
             file=file_for_error, data={"kind": "unreadable"})
    if _is_link(path) or not stat.S_ISREG(st.st_mode):
        _err(code,
             f'"{file_for_error}" is not a regular file (a '
             f"symlink, junction, directory, FIFO or device "
             f"cannot be a "
             f"manifest, lock or package file)",
             f'"{file_for_error}" مش ملفًا عاديًا (رابط رمزي أو '
             f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو قفلًا أو "
             f"ملف حزمة)",
             "replace it with a regular file",
             "استبدله بملف عادي", file=file_for_error,
             data={"kind": "not_regular"})
    if st.st_nlink > 1:
        _refuse_hardlink(file_for_error, code)
    if max_bytes is not None and st.st_size > max_bytes:
        _err(code,
             f'"{file_for_error}" is {st.st_size} bytes, over '
             f"the declared {max_bytes}-byte limit; it was "
             f"refused from its size, without being read",
             f'"{file_for_error}" حجمه {st.st_size} بايت، فوق '
             f"الحد المعلن {max_bytes} بايت؛ اترفض من حجمه من "
             f"غير ما يتقرأ",
             "shrink the file below the declared limit",
             "صغّر الملف تحت الحد المعلن", file=file_for_error,
             data={"kind": "oversize"})
    def not_regular():
        _err(code,
             f'"{file_for_error}" is not a regular file (a '
             f"symlink, junction, directory, FIFO or device "
             f"cannot be a "
             f"manifest, lock or package file)",
             f'"{file_for_error}" مش ملفًا عاديًا (رابط رمزي أو '
             f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو قفلًا أو "
             f"ملف حزمة)",
             "replace it with a regular file",
             "استبدله بملف عادي", file=file_for_error,
             data={"kind": "not_regular"})

    try:
        fd = _open_nofollow(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as e:
        if getattr(e, "errno", None) == errno.ELOOP:
            not_regular()
        _err(code,
             f'cannot read "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f'مش قادر يقرأ "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the file's permissions, then retry",
             "صلّح صلاحيات الملف وبعدين حاول تاني",
             file=file_for_error, data={"kind": "unreadable"})
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            not_regular()
        if opened.st_nlink > 1:
            _refuse_hardlink(file_for_error, code)
        if max_bytes is not None and \
                opened.st_size > max_bytes:
            _err(code,
                 f'"{file_for_error}" is {opened.st_size} '
                 f"bytes, over the declared {max_bytes}-byte "
                 f"limit; it was refused from its size, "
                 f"without being read",
                 f'"{file_for_error}" حجمه {opened.st_size} '
                 f"بايت، فوق الحد المعلن {max_bytes} بايت؛ "
                 f"اترفض من حجمه من غير ما يتقرأ",
                 "shrink the file below the declared limit",
                 "صغّر الملف تحت الحد المعلن",
                 file=file_for_error, data={"kind": "oversize"})
        with os.fdopen(fd, "rb") as f:
            fd = None
            raw = f.read() if max_bytes is None else \
                f.read(max_bytes + 1)
    except PackageError:
        raise
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as e:
        _err(code,
             f'cannot read "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f'مش قادر يقرأ "{file_for_error}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the file's permissions, then retry",
             "صلّح صلاحيات الملف وبعدين حاول تاني",
             file=file_for_error, data={"kind": "unreadable"})
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if max_bytes is not None and len(raw) > max_bytes:
        _err(code,
             f'"{file_for_error}" grew past the declared '
             f"{max_bytes}-byte limit while being read",
             f'"{file_for_error}" كبر فوق الحد المعلن '
             f"{max_bytes} بايت أثناء قراءته",
             "shrink the file below the declared limit",
             "صغّر الملف تحت الحد المعلن", file=file_for_error)
    return raw


def _open_chain(root, components, root_fd=None):
    """Descriptor for ``components`` under a pinned root.

    The root itself is opened once (a caller-supplied
    ``root_fd`` is duplicated, never consumed) and every
    component below it is opened relative to its parent's
    descriptor with O_NOFOLLOW -- directories also
    O_DIRECTORY -- closing each parent as soon as its
    child is open, so the descriptor reached is provably
    inside the pinned root inode: an intermediate
    directory swapped for a symlink to an identical tree
    outside is refused (ELOOP/ENOTDIR), never followed,
    however the path spelling would resolve by then.
    The last component is opened as a plain file (no
    O_DIRECTORY); callers fstat it.  POSIX only; callers
    check _supports_dir_fd first.
    """
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | \
        getattr(os, "O_NONBLOCK", 0)
    if root_fd is not None:
        fd = os.dup(root_fd)
    else:
        fd = os.open(root, flags |
                     getattr(os, "O_DIRECTORY", 0))
    try:
        for component in components[:-1]:
            child = os.open(
                component,
                flags | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0),
                dir_fd=fd)
            os.close(fd)
            fd = child
        if components:
            child = os.open(
                components[-1],
                flags | os.O_NOFOLLOW |
                getattr(os, "O_BINARY", 0),
                dir_fd=fd)
            os.close(fd)
            fd = child
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    return fd


def _open_dir_chain(root, components, root_fd=None):
    """Descriptor for a directory under a pinned root.

    Like _open_chain, but every component including the
    last must be a directory reached without following a
    link; used to pin a packages base or one package root
    once and hash everything below it relative to that
    descriptor.
    """
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | \
        getattr(os, "O_NONBLOCK", 0)
    if root_fd is not None:
        fd = os.dup(root_fd)
    else:
        fd = os.open(root, flags |
                     getattr(os, "O_DIRECTORY", 0))
    try:
        for component in components:
            child = os.open(
                component,
                flags | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0),
                dir_fd=fd)
            os.close(fd)
            fd = child
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    return fd


@contextlib.contextmanager
def _pinned_dir(root, components, root_fd=None,
                on_error=None):
    """Pinned directory descriptor, or None on Windows.

    Yields the descriptor _open_dir_chain reached (closed
    on exit), so a whole package tree is hashed relative
    to one pinned root instead of re-walking its path --
    and re-trusting every intermediate component -- per
    file.  OSError from the chain propagates for the
    caller to name.
    """
    if not _supports_dir_fd():
        yield None
        return
    try:
        fd = _open_dir_chain(root, components,
                             root_fd=root_fd)
    except OSError as e:
        if on_error is not None:
            on_error(e)
        raise
    try:
        yield fd
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _hash_regular_file(root, rel, display, max_bytes, code,
                       root_fd=None):
    """(sha256 hex, size) of ``rel`` under a pinned root.

    The file is reached by descriptor chain, never by
    path: the root is pinned (``root_fd`` when the caller
    already holds it, else opened once) and every
    component of ``rel`` is opened O_NOFOLLOW relative
    to its parent, so an intermediate directory swapped
    for a symlink -- to an identical copy outside, whose
    hash would pass -- is refused instead of hashed.
    Size, hard-link and regular-file checks run on the
    opened descriptor before a byte is read, and the
    stream is counted, so hashing never retains the file
    whole.  Permission and other OS errors are explicit
    diagnostics (data kind ``unreadable``), never bare
    tracebacks.  Where dir_fd/O_NOFOLLOW do not exist
    (Windows), every component must be link-free, the
    real path must stay inside the root, and identity
    and real path are re-checked after the read.
    """
    def fail(kind, en, ar, fix_en, fix_ar):
        _err(code, en, ar, fix_en, fix_ar, file=display,
             data={"kind": kind})

    def not_regular():
        fail("not_regular",
             f'"{display}" is not a regular file',
             f'"{display}" مش ملفًا عاديًا',
             "replace it with a regular file",
             "استبدله بملف عادي")

    def unreadable(e):
        fail("unreadable",
             f'cannot read "{display}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f'مش قادر يقرأ "{display}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the file's permissions, then retry",
             "صلّح صلاحيات الملف وبعدين حاول تاني")

    def check_opened(st):
        if not stat.S_ISREG(st.st_mode):
            not_regular()
        if st.st_nlink > 1:
            _refuse_hardlink(display, code)
        if st.st_size > max_bytes:
            fail("oversize",
                 f'"{display}" is {st.st_size} bytes, over '
                 f"the declared {max_bytes}-byte limit; it "
                 f"was refused from its size, without being "
                 f"read",
                 f'"{display}" حجمه {st.st_size} بايت، فوق '
                 f"الحد المعلن {max_bytes} بايت؛ اترفض من "
                 f"حجمه من غير ما يتقرأ",
                 "shrink the file below the declared limit",
                 "صغّر الملف تحت الحد المعلن")

    parts = rel.split("/")
    digest = hashlib.sha256()
    total = 0
    fd = None
    before = None
    before_real = None
    full = None
    if _supports_dir_fd():
        try:
            fd = _open_chain(root, parts, root_fd=root_fd)
        except (OSError, ValueError) as e:
            if getattr(e, "errno", None) in \
                    (errno.ELOOP, errno.ENOTDIR):
                not_regular()
            unreadable(e)
    else:
        full = os.path.join(root, *parts) if root else \
            os.path.join(*parts)
        probe = root
        if root and _is_link(root):
            not_regular()
        for part in parts:
            probe = os.path.join(probe, part) if probe \
                else part
            if _is_link(probe):
                not_regular()
        if root:
            root_real = os.path.realpath(root)
            before_real = os.path.realpath(full)
            try:
                inside = os.path.commonpath(
                    [root_real, before_real]) == root_real
            except ValueError:
                inside = False
            if not inside:
                not_regular()
        try:
            before = os.lstat(full)
        except (OSError, ValueError) as e:
            unreadable(e)
        check_opened(before)
        try:
            fd = _open_nofollow(full)
        except (OSError, ValueError) as e:
            if getattr(e, "errno", None) == errno.ELOOP:
                not_regular()
            unreadable(e)
    try:
        check_opened(os.fstat(fd))
        with os.fdopen(fd, "rb") as f:
            fd = None
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    fail("oversize",
                         f'"{display}" grew past the '
                         f"declared {max_bytes}-byte limit "
                         f"while being read",
                         f'"{display}" كبر فوق الحد المعلن '
                         f"{max_bytes} بايت أثناء قراءته",
                         "shrink the file below the "
                         "declared limit",
                         "صغّر الملف تحت الحد المعلن")
                digest.update(chunk)
    except PackageError:
        raise
    except (OSError, ValueError) as e:
        unreadable(e)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if before is not None:
        try:
            after = os.lstat(full)
        except (OSError, ValueError):
            not_regular()
        if _is_link(full) or after.st_nlink > 1 or \
                (before_real is not None and
                 os.path.realpath(full) != before_real) or \
                (after.st_ino, after.st_ctime_ns,
                 after.st_size, after.st_mtime_ns,
                 after.st_nlink) != \
                (before.st_ino, before.st_ctime_ns,
                 before.st_size, before.st_mtime_ns,
                 before.st_nlink):
            not_regular()
    return digest.hexdigest(), total


def _escaped_slot(item, limit=200):
    """One display item, escaped, capped after escaping.

    Capping the raw item at ``limit`` and leaving the
    escaping to PackageError let control characters
    expand fourfold past the cap -- and the error's own
    4000-character truncation then cut the list's
    "(N total)" suffix off entirely.  The escaped
    spelling is capped here, walking only until the
    budget is spent, with the full length declared.
    Returns (spelling, was_capped).
    """
    text = item if isinstance(item, str) else str(item)
    out = []
    spent = 0
    for ch in text:
        spelling = _escaped_char(ch)
        if spent + len(spelling) > limit:
            marker = f"...[truncated, {len(text)} chars]"
            keep = max(limit - len(marker), 0)
            kept = []
            spent = 0
            for spelling in out:
                if spent + len(spelling) > keep:
                    break
                kept.append(spelling)
                spent += len(spelling)
            return "".join(kept) + marker, True
        out.append(spelling)
        spent += len(spelling)
    return "".join(out), False


# Whole-list budget: a list rides inside a PackageError
# message, itself capped at 4000 characters by
# escape_controls, with template text around the list.
# 50 items at the 200-character item cap would pass
# that message cap and lose the total suffix to its
# truncation, so the list as a whole stays under this
# budget -- fewer items shown, every unshown item
# counted in the suffix, the total always named.
_DISPLAY_LIST_CHARS = 3000


def _display_list(items, cap=50, total=None):
    """A bounded spelling of a name list for a diagnostic.

    At most ``cap`` items, each escaped and capped at
    200 escaped characters with its full length
    declared, the whole list under
    _DISPLAY_LIST_CHARS, and the total always named
    whenever anything was cut by count, by length or
    by the whole-list budget -- a count cap alone let
    50 10000-character labels print half a million
    characters, and raw control characters expanded
    past every cap when PackageError escaped them.
    ``total`` counts unlisted items beside ``items``
    (the extras sample), so the suffix names every
    item not shown.
    """
    if total is None:
        total = len(items)
    shown_items = []
    capped = False
    for item in items[:cap]:
        spelling, was_capped = _escaped_slot(item, 200)
        capped = capped or was_capped
        shown_items.append(spelling)

    def render(count):
        shown = ", ".join(shown_items[:count])
        if total > count:
            shown += (f", ... and {total - count} more "
                      f"({total} total)")
        elif capped:
            shown += f" ({total} total)"
        return shown

    count = len(shown_items)
    while count > 1 and \
            len(render(count)) > _DISPLAY_LIST_CHARS:
        count -= 1
    return render(count)


def _display_changed_keys(changed_keys):
    """Bounded labels for changed protected-fingerprint keys.

    Each key part is capped before joining, the label
    list itself goes through _display_list (50 labels,
    200 characters each, total named): joining the raw
    keys first let long package/file labels flood the
    verification message past every cap.
    """
    labels = {
        ("project_root",): "project root",
        ("root_manifest",): "project manifest",
        ("root_lock",): "project lock",
        ("onx_dir",): ".onx",
        ("packages_dir",): ".onx/packages"}
    return _display_list([
        _short_slot(labels.get(key, "/".join(
            _short_slot(str(part), 200) for part in key)),
            200)
        for key in changed_keys])


def _display_changed(items, hidden=0, cap=50):
    """_display_list with ``hidden`` unlisted items counted.

    The extras sample is capped while the extras themselves
    are only counted: folding a "... and N more unexpected
    file(s)" summary INTO the list made the display cap
    hide that summary item itself, so 60 extras read as
    50 shown plus "and 1 more" -- a total of 51 that never
    happened.  The hidden count rides beside the list, so
    the suffix always names every item not shown.
    """
    return _display_list(items, cap=cap,
                         total=len(items) + hidden)


def _protected_fingerprints(root, packages):
    """Gate fingerprints for every protected path.

    Keyed exactly as onyx.py's protected list spells them:
    the project root/manifest/lock, ``.onx`` and
    ``.onx/packages`` (protected even with zero locked
    packages), and per package its source and installed
    roots, subdirectories, files and own onx.lock (with
    its gate bytes when it legitimately exists).  Taken
    inside the verification gate, before and after the
    installed-tree hash, and handed to the build snapshot
    so a path planted, corrupted, deleted or
    metadata-tampered between the gate and the snapshot
    is stale -- never recorded as the new truth by the
    snapshot's later re-read.  Optional-ness is decided
    here, from this fingerprint's existence, never by a
    lexists after the gate returns.
    """
    fingerprints = {}

    def add(key, path, **kwargs):
        fingerprints[key] = _path_fingerprint(path, **kwargs)

    add(("project_root",), root)
    add(("root_manifest",),
        os.path.join(root, MANIFEST_NAME))
    add(("root_lock",), os.path.join(root, LOCK_NAME))
    add(("onx_dir",), os.path.join(root, ".onx"),
        listing=True)
    add(("packages_dir",),
        os.path.join(root, ".onx", "packages"),
        listing=True)
    for pkg in packages:
        for tree, tree_root in (
                ("source", pkg["root"]),
                ("installed", os.path.join(
                    root, ".onx", "packages",
                    pkg["name"]))):
            add((pkg["name"], tree, ""), tree_root,
                listing=True)
            add((pkg["name"], tree, LOCK_NAME),
                os.path.join(tree_root, LOCK_NAME),
                raw_limit=MAX_LOCK_BYTES)
            subdirs = set()
            for rel in pkg["files"]:
                parts = rel.split("/")
                for depth in range(1, len(parts)):
                    subdirs.add("/".join(parts[:depth]))
                add((pkg["name"], tree, rel),
                    os.path.join(tree_root, *parts))
            for rel in sorted(subdirs):
                add((pkg["name"], tree, rel + "/"),
                    os.path.join(tree_root,
                                 *rel.split("/")),
                    listing=True)
    return fingerprints


def _xattr_names(path=None, fd=None):
    """Extended-attribute names on an entry, or None.

    None means the platform offers no listxattr at all
    (Windows; alternate data streams are then outside
    this identity, as _xattrs_of declares) or the
    filesystem does not support attributes.  Any other
    failure answers a one-name sentinel list: an entry
    whose attributes cannot be observed is not proven
    attribute-free, and callers refusing attributes
    must refuse it rather than delete it on a guess.
    Names alone decide -- values are never read here,
    so a capability (``security.capability``) or any
    ``user.*`` attribute counts exactly like any other.
    """
    listxattr = getattr(os, "listxattr", None)
    if listxattr is None:
        return None
    try:
        if fd is not None:
            return listxattr(fd)
        return listxattr(path, follow_symlinks=False)
    except OSError as e:
        if e.errno in (getattr(errno, "ENOTSUP", None),
                       getattr(errno, "EOPNOTSUPP", None)):
            return None
        return ["<unobservable>"]
    except (ValueError, TypeError):
        return ["<unobservable>"]


def _has_refused_xattrs(path=None, fd=None, name=None,
                        dir_fd=None):
    """True when an entry carries any extended attribute.

    Judged on the pinned descriptor where one is held,
    else on a no-follow descriptor opened for the
    entry itself, so the attributes checked are the
    entry about to be deleted, never a swapped link's
    target.  An entry that cannot be opened for the
    check is not proven attribute-free and refuses.
    """
    if fd is not None:
        return bool(_xattr_names(fd=fd))
    if name is not None:
        try:
            entry_fd = os.open(
                name,
                os.O_RDONLY
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_CLOEXEC", 0),
                dir_fd=dir_fd)
        except OSError:
            return True
        try:
            return bool(_xattr_names(fd=entry_fd))
        finally:
            os.close(entry_fd)
    return bool(_xattr_names(path))


def _xattrs_match(early, current):
    """Captured xattrs still match; unobservable early skips.

    A None early capture means not observable here (no
    listxattr, unreadable, or past the capture bound --
    see _xattrs_of), so nothing is claimed for it.  A
    captured early dict beside a None current is a
    change: attributes were added past the capture
    bound or became unreadable in the window.
    """
    if early is None:
        return True
    return current == early


def _project_root_state(root):
    """Root link + followed-directory state, times aside.

    Lock and install legitimately move the root
    directory's ctime/mtime (the lock temp/replace, a
    created ``.onx``), so the exact early fingerprint
    cannot be compared against the bound capture for
    the root -- and excluding the root from that
    comparison let a chmod, a setxattr or a stranger
    planted in the root during the write window ride
    into the bound state as truth.  This state binds
    everything else: both spellings (the root may be a
    symlink, and a chmod/setxattr/plant acts on the
    followed directory while the link's own fingerprint
    stands still), identity, mode, ownership, link
    count, size, link target, captured xattrs and a
    bounded listing (None past MAX_DIRECTORY_ENTRIES
    or unreadable, the declared enumeration bound).
    The listing lives here, not in
    _protected_fingerprints: build outputs legitimately
    land beside main.onx, so the build snapshot must
    not record the root listing -- lock/install compare
    it only across their own write window.
    """
    try:
        link_st = os.lstat(root)
    except (OSError, ValueError):
        return {"exists": False}
    state = {
        "exists": True,
        "link_dev": link_st.st_dev,
        "link_ino": link_st.st_ino,
        "link_mode": link_st.st_mode,
        "link_uid": link_st.st_uid,
        "link_gid": link_st.st_gid,
        "link_nlink": link_st.st_nlink,
        "link_size": link_st.st_size,
        "link_target": None,
        "link_xattrs": _xattrs_of(root),
        "dir_exists": False,
        "listing": None,
    }
    if stat.S_ISLNK(link_st.st_mode):
        try:
            state["link_target"] = \
                _normalize_link_target(
                    os.readlink(root))
        except (OSError, ValueError):
            state["link_target"] = ""
    try:
        dir_st = os.stat(root)
    except (OSError, ValueError):
        return state
    state.update({
        "dir_exists": True,
        "dir_dev": dir_st.st_dev,
        "dir_ino": dir_st.st_ino,
        "dir_mode": dir_st.st_mode,
        "dir_uid": dir_st.st_uid,
        "dir_gid": dir_st.st_gid,
        "dir_nlink": dir_st.st_nlink,
        "dir_size": dir_st.st_size,
        "dir_xattrs": _xattrs_of(root, follow_symlinks=True)
        if stat.S_ISLNK(link_st.st_mode)
        else state["link_xattrs"],
    })
    if stat.S_ISDIR(dir_st.st_mode):
        names = []
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    names.append(entry.name)
                    if len(names) > MAX_DIRECTORY_ENTRIES:
                        names = None
                        break
        except (OSError, ValueError):
            names = None
        state["listing"] = tuple(sorted(names)) \
            if names is not None else None
    return state


def _project_root_state_matches(early, current, added=(),
                                nlink_delta=0,
                                size_may_grow=False):
    """Current root state is early plus legitimate growth.

    ``added`` names the entries the operation itself may
    create in the root (``onx.lock`` for lock, ``.onx``
    for a first install), ``nlink_delta`` the directory
    link-count growth a created ``.onx`` causes, and
    ``size_may_grow`` admits a directory size that grew
    for the transient temp / added entry and did not
    shrink back.  Times are not in the state at all:
    the write legitimately moves them.  Everything
    else -- mode, ownership, xattrs, identity, and the
    listing beyond ``added`` -- must still be early's.
    """
    if not early.get("exists") or \
            not current.get("exists"):
        return False
    for field in ("link_dev", "link_ino", "link_mode",
                  "link_uid", "link_gid", "link_target",
                  "dir_exists", "dir_dev", "dir_ino",
                  "dir_mode", "dir_uid", "dir_gid"):
        if current.get(field) != early.get(field):
            return False
    # For a symlink root the link's own size/link count
    # are its target spelling and never move; for a
    # real directory they are the directory's size and
    # link count, governed by the allowances below.
    if early.get("link_target") is not None and (
            current.get("link_nlink") !=
            early.get("link_nlink") or
            current.get("link_size") !=
            early.get("link_size")):
        return False
    if not _xattrs_match(early.get("link_xattrs"),
                         current.get("link_xattrs")) or \
            not _xattrs_match(early.get("dir_xattrs"),
                              current.get("dir_xattrs")):
        return False
    if early.get("dir_exists"):
        # Some filesystems (Windows, FUSE) do not count
        # subdirectories in a directory's link count at
        # all, so a created ``.onx`` may leave it
        # unmoved; the listing still binds the entry
        # itself where it is observable.
        if current.get("dir_nlink") not in (
                early["dir_nlink"],
                early["dir_nlink"] + nlink_delta):
            return False
        if size_may_grow:
            if current.get("dir_size", -1) < \
                    early["dir_size"]:
                return False
        elif current.get("dir_size") != early["dir_size"]:
            return False
    if early.get("listing") is not None:
        expected = tuple(sorted(
            set(early["listing"]) | set(added)))
        if current.get("listing") != expected:
            return False
    return True


def _new_lock_xattrs_match(created, current):
    """A fresh lock temp's xattrs, still only its own.

    ``user.*`` attributes are never inherited by a newly
    created temp file, so any on the written lock were
    planted in the write window -- including inside
    mkstemp itself, before the creation baseline could
    be captured.  Non-user attributes (a SELinux label,
    an ACL) may legitimately be assigned at creation;
    those must still equal the creation baseline.
    """
    if created is None:
        return True
    if current is None:
        return False
    if any(name.startswith("user.") for name in current):
        return False
    return {name: value for name, value in current.items()
            if not name.startswith("user.")} == \
        {name: value for name, value in created.items()
         if not name.startswith("user.")}


def _source_fingerprints_unchanged(root, packages):
    """True when every package source fingerprint the
    resolve captured still matches the disk.

    The post-write/post-print recheck for lock: a
    source corrupted inside the write or print window
    moves its ctime even when bytes, size, mode, and
    mtime are restored, so the fingerprint comparison
    catches it without retaining a second resolved
    copy of every package file.
    """
    current = _protected_fingerprints(root, packages)
    for pkg in packages:
        for rel, fingerprint in pkg.get(
                "source_fingerprints", {}).items():
            if current.get(
                    (pkg["name"], "source", rel)) != \
                    fingerprint:
                return False
    return True


def _bound_raw_intact(root, manifest_raw, lock_raw):
    """Manifest/lock on disk still the bound bytes.

    The final confirmation every package operation
    ends with: the bytes a resolve/lock/verify proved
    (or wrote) are compared against the disk again
    after the last other check, so corruption during
    that last check -- root identity, source
    fingerprints, installed-tree hash -- is refused
    in the API itself instead of returning success
    beside junk for a CLI guard to catch later.
    Either bound value may be None (not bound by this
    operation), and is then not compared.
    """
    if manifest_raw is not None and _path_fingerprint(
            os.path.join(root, MANIFEST_NAME),
            raw_limit=MAX_MANIFEST_BYTES).get(
                "raw") != manifest_raw:
        return False
    if lock_raw is not None and _path_fingerprint(
            os.path.join(root, LOCK_NAME),
            raw_limit=MAX_LOCK_BYTES).get(
                "raw") != lock_raw:
        return False
    return True


_WINDOWS_CHANGE_TIME_API = None


def _windows_change_time_api():
    """(ctypes, msvcrt, kernel32, BasicInfo, HandleInfo),
    built once.

    Every directory identity in a walk asks for the
    ChangeTime, and rebuilding the WinDLL handle, the
    structure class and the argtypes per call taxed each
    of the tens of thousands of identities a comb walk
    takes on Windows (run 98).  The API surface is fixed;
    only the handle opened per path is per-call.
    """
    global _WINDOWS_CHANGE_TIME_API
    if _WINDOWS_CHANGE_TIME_API is None:
        import ctypes
        import msvcrt
        kernel32 = ctypes.WinDLL(
            "kernel32", use_last_error=True)

        class BasicInfo(ctypes.Structure):
            _fields_ = [
                ("creation", ctypes.c_int64),
                ("access", ctypes.c_int64),
                ("write", ctypes.c_int64),
                ("change", ctypes.c_int64),
                ("attributes", ctypes.c_uint32)]

        kernel32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32,
            ctypes.c_uint32, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_uint32,
            ctypes.c_void_p]
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.GetFileInformationByHandleEx.argtypes = [
            ctypes.c_void_p, ctypes.c_int,
            ctypes.c_void_p, ctypes.c_uint32]
        kernel32.GetFileInformationByHandleEx.restype = \
            ctypes.c_int

        class HandleInfo(ctypes.Structure):
            # BY_HANDLE_FILE_INFORMATION as thirteen
            # DWORDs: attributes, creation/access/write
            # FILETIMEs (low, high each), volume serial,
            # size high/low, link count, file index
            # high/low.  One handle then answers dev,
            # ino, creation time and the link/dir
            # attributes beside the ChangeTime, so a
            # directory identity is one open, not an
            # lstat open plus a ChangeTime open (run
            # 102: the suite still timed out at 1200s
            # on Windows after run 98; every identity
            # in a comb walk re-resolves the deep path
            # per open there).
            _fields_ = [
                ("attributes", ctypes.c_uint32),
                ("creation_low", ctypes.c_uint32),
                ("creation_high", ctypes.c_uint32),
                ("access_low", ctypes.c_uint32),
                ("access_high", ctypes.c_uint32),
                ("write_low", ctypes.c_uint32),
                ("write_high", ctypes.c_uint32),
                ("volume", ctypes.c_uint32),
                ("size_high", ctypes.c_uint32),
                ("size_low", ctypes.c_uint32),
                ("links", ctypes.c_uint32),
                ("index_high", ctypes.c_uint32),
                ("index_low", ctypes.c_uint32)]

        kernel32.GetFileInformationByHandle.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p]
        kernel32.GetFileInformationByHandle.restype = \
            ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        _WINDOWS_CHANGE_TIME_API = (
            ctypes, msvcrt, kernel32, BasicInfo,
            HandleInfo)
    return _WINDOWS_CHANGE_TIME_API


def _windows_extended_spelling(path):
    """Extended-length spelling of an absolute path.

    Walk paths are already absolute; abspath's normpath
    scan of a deep comb path per identity is pure tax
    there (run 98).
    """
    spelling = path if os.path.isabs(path) else \
        os.path.abspath(path)
    if "/" in spelling:
        spelling = spelling.replace("/", "\\")
    if spelling.startswith("\\\\?\\") or \
            spelling.startswith("\\\\.\\"):
        return spelling
    if spelling.startswith("\\\\"):
        return "\\\\?\\UNC\\" + spelling[2:]
    return "\\\\?\\" + spelling


def _windows_change_time(path=None, fd=None, follow=False):
    """NTFS ChangeTime of a directory, or None off Windows.

    Python's st_ctime on Windows is creation time: a
    directory renamed away and back keeps dev/ino and
    ctime, so the swap-and-restore the identities below
    exist to refuse was invisible there (run 90).
    ChangeTime (FILE_BASIC_INFO, GetFileInformation-
    ByHandleEx) moves on rename and metadata change, the
    Windows counterpart of POSIX ctime.  The handle is
    opened on the entry itself (backup semantics for a
    directory, open-reparse-point for a link), read-only
    attributes only; any failure degrades to None, the
    pre-existing identity, never a false refusal from
    this field alone at snapshot time.
    """
    if sys.platform != "win32":
        return None
    try:
        ctypes, msvcrt, kernel32, BasicInfo, _Handle = \
            _windows_change_time_api()
        if fd is not None:
            handle = msvcrt.get_osfhandle(fd)
            owned = False
        else:
            spelling = _windows_extended_spelling(path)
            # FILE_READ_ATTRIBUTES, share read/write/delete,
            # OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS |
            # FILE_FLAG_OPEN_REPARSE_POINT.
            handle = kernel32.CreateFileW(
                spelling, 0x0080,
                0x0001 | 0x0002 | 0x0004, None, 3,
                0x02000000
                | (0 if follow else 0x00200000), None)
            owned = True
        if handle in (None, 0, -1):
            return None
        try:
            info = BasicInfo()
            # FileBasicInfo = 0.
            if not kernel32.GetFileInformationByHandleEx(
                    handle, 0, ctypes.byref(info),
                    ctypes.sizeof(info)):
                return None
            return info.change
        finally:
            if owned:
                kernel32.CloseHandle(handle)
    except (OSError, ValueError, AttributeError):
        return None


def _windows_dir_identity(path=None, fd=None):
    """_dir_identity tuple from one Windows handle, or None.

    The lstat spelling opened the path twice per
    identity: os.lstat (its own CreateFile plus handle
    queries) and the ChangeTime CreateFile beside it,
    each re-resolving every component of a deep comb
    path (run 102).  One CreateFileW on the entry
    itself (backup semantics, open-reparse-point) plus
    two handle queries -- BY_HANDLE_FILE_INFORMATION
    for volume/file-index/creation/attributes and
    FileBasicInfo for ChangeTime -- answers the same
    tuple: dev is the volume serial and ino the file
    index, exactly what Python's Windows stat reports,
    ctime_ns is the creation FILETIME in Unix
    nanoseconds, and the directory/reparse attribute
    bits are the is_dir/is_link the lstat spelling
    derived from mode and st_file_attributes.  The fd
    spelling derives from the pinned descriptor's own
    handle the same way, so path and fd identities of
    one directory still match exactly.  Any failure
    returns None and the caller falls back to the
    lstat spelling, never a weaker identity.
    """
    if sys.platform != "win32":
        return None
    try:
        ctypes, msvcrt, kernel32, BasicInfo, \
            HandleInfo = _windows_change_time_api()
        if fd is not None:
            handle = msvcrt.get_osfhandle(fd)
            owned = False
        else:
            handle = kernel32.CreateFileW(
                _windows_extended_spelling(path), 0x0080,
                0x0001 | 0x0002 | 0x0004, None, 3,
                0x02000000 | 0x00200000, None)
            owned = True
        if handle in (None, 0, -1):
            return None
        try:
            basic = BasicInfo()
            if not kernel32.GetFileInformationByHandleEx(
                    handle, 0, ctypes.byref(basic),
                    ctypes.sizeof(basic)):
                return None
            info = HandleInfo()
            if not kernel32.GetFileInformationByHandle(
                    handle, ctypes.byref(info)):
                return None
            creation = (info.creation_high << 32) | \
                info.creation_low
            return (
                info.volume,
                (info.index_high << 32) | info.index_low,
                (creation - 116444736000000000) * 100,
                bool(info.attributes & 0x10),
                bool(info.attributes & 0x400)
                if fd is None else False,
                basic.change)
        finally:
            if owned:
                kernel32.CloseHandle(handle)
    except (OSError, ValueError, AttributeError):
        return None


def _dir_identity(path=None, fd=None):
    """(dev, ino, ctime, is_dir, is_link, change) of a dir.

    The identity an enumeration is bound to: device and
    inode name the directory itself, ctime moves when it
    is renamed away and back (a swap-and-restore leaves
    dev/ino restored but not ctime; on Windows ctime is
    creation time, so the NTFS ChangeTime rides along),
    and the link flag refuses a symlink/junction spelling
    of it.  ``fd`` identities come from a pinned
    descriptor reached without following a link, so
    their link flag is False and a path identity must
    match them exactly -- the path still names the
    pinned directory, not a swapped identical tree
    outside it.  None when it cannot be stat'ed at all.
    """
    if sys.platform == "win32":
        identity = _windows_dir_identity(path=path, fd=fd)
        if identity is not None:
            return identity
    try:
        st = os.fstat(fd) if fd is not None else \
            os.lstat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino, st.st_ctime_ns,
            stat.S_ISDIR(st.st_mode),
            _stat_is_link(st) if fd is None else False,
            _windows_change_time(path=path, fd=fd))


def _project_root_identity(root):
    """Identity of the project root directory itself.

    Both spellings are bound: the ``lstat`` identity (so a
    root symlink/junction swapped for another is seen) and
    the followed ``stat`` identity (so the directory a root
    symlink names being swapped for an identical copy --
    and swapped back -- is seen through its inode/ctime,
    which the link's own identity would not move for).
    None when the root cannot be stat'ed at all; the
    caller's own manifest/lock read then reports why.
    """
    root = _normalize_root(root)
    try:
        link_st = os.lstat(root)
        st = os.stat(root)
    except (OSError, ValueError):
        return None
    return (link_st.st_dev, link_st.st_ino,
            link_st.st_ctime_ns,
            stat.S_ISDIR(link_st.st_mode),
            _stat_is_link(link_st),
            st.st_dev, st.st_ino, st.st_ctime_ns,
            stat.S_ISDIR(st.st_mode),
            # Windows ctime is creation time, so a root
            # renamed away and back kept this whole tuple
            # (run 90); NTFS ChangeTime moves on rename,
            # for the link itself and the followed dir.
            _windows_change_time(path=root),
            _windows_change_time(path=root, follow=True))


def _check_project_root_identity(root, snapshot, display_root,
                                 operation="lock check"):
    """Refuse a project root swapped around a check.

    Resolution, the lock read and the installed-tree hash
    all name the root by path: a root renamed away, an
    identical copy renamed in for the check and the real
    root renamed back would otherwise let the check bless
    one tree while the caller goes on to read another.
    The identity snapshot around the whole check (ctime
    included, so swap-and-restore moves it) refuses that
    instead of trusting a check taken beside a moved root.
    ``operation`` names the caller's own operation in the
    diagnostic: a root (or its ``.onx``, whose swap moves
    the root's ctime) swapped and restored during the
    install check used to be reported as a lock-check /
    build refusal while the user was installing.
    """
    if snapshot is not None and \
            _project_root_identity(root) != snapshot:
        during_en, during_ar, refusing_en, refusing_ar = {
            "install": (
                "during install (its directory identity "
                "moved while the packages were being "
                "checked and staged)",
                "أثناء التثبيت (هوية مجلده اتحرّكت أثناء "
                "فحص الحزم وتجهيزها)",
                "refusing to install beside a swapped "
                "root; the previous tree is untouched",
                "رفض التثبيت جنب جذر متبدّل؛ الشجرة "
                "السابقة زي ما هي"),
            "lock": (
                "during the package check (its directory "
                "identity moved while the packages were "
                "being checked)",
                "أثناء فحص الحزم (هوية مجلده اتحرّكت أثناء "
                "فحص الحزم)",
                f"refusing to write {LOCK_NAME} into a "
                f"swapped root; nothing was written",
                f"رفض كتابة {LOCK_NAME} في جذر متبدّل؛ "
                f"مفيش حاجة اتكتبت"),
        }.get(operation, (
            "during the package lock check (its directory "
            "identity moved while the lock and installed "
            "tree were being verified)",
            "أثناء فحص قفل الحزم (هوية مجلده اتحرّكت "
            "أثناء التحقق من القفل والشجرة المثبتة)",
            "refusing to build against a check taken "
            "beside a swapped root",
            "رفض البناء ضد فحص اتاخد جنب جذر متبدّل"))
        _err("ONX-E7402",
             f'the project root "{display_root}" changed '
             f"{during_en}; {refusing_en} "
             f"-- retry deliberately",
             f'جذر المشروع "{display_root}" اتغيّر '
             f"{during_ar}؛ {refusing_ar} — حاول تاني بقصد",
             "retry deliberately",
             "حاول تاني بقصد",
             file=os.path.join(display_root, LOCK_NAME))


def _enumeration_changed(code, what_en, what_ar):
    _err(code,
         f"{what_en} changed during enumeration (its "
         f"directory identity moved, or it is a "
         f"symlink/junction, while it was being listed); "
         f"refusing to trust a listing taken through a "
         f"swapped directory -- retry deliberately",
         f"{what_ar} اتغيّر أثناء التعداد (هوية مجلده "
         f"اتحرّكت أو هو رابط رمزي أثناء إدراجه)؛ "
         f"رفض الثقة في إدراج اتاخد من خلال مجلد "
         f"متبدّل — حاول تاني بقصد",
         "retry deliberately",
         "حاول تاني بقصد")


def _listdir_bounded(path, code, what_en, what_ar,
                     root_fd=None):
    """Sorted entry names of one directory, enumeration-bound.

    Entries are counted while scanning and the declared
    per-directory limit refuses before the whole directory
    is materialized or sorted.  An unreadable directory is
    an explicit diagnostic, never a bare OSError.  The
    directory's identity (link, device, inode, ctime --
    from the pinned ``root_fd`` when the caller holds one)
    is snapshotted before the scan and re-checked after
    it: a directory swapped for a symlink to an identical
    tree during the listing, and swapped back before the
    caller stats the names, is refused instead of hiding
    the real tree's extra entries behind the outside
    listing.
    """
    snapshot = _dir_identity(fd=root_fd) \
        if root_fd is not None else _dir_identity(path)
    # The path re-check binds the spelling to the pinned
    # descriptor; without one the snapshot came from
    # this same path a moment ago, and the after-scan
    # comparison against it already refuses a swap
    # during the listing -- re-identifying here paid a
    # second deep-path open per listing for no verdict
    # the after-check does not already give (run 102).
    if snapshot is not None and \
            (snapshot[4] or not snapshot[3] or
             (root_fd is not None and
              _dir_identity(path) != snapshot)):
        _enumeration_changed(code, what_en, what_ar)
    names = []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                names.append(entry.name)
                if len(names) > MAX_DIRECTORY_ENTRIES:
                    _err(code,
                         f"{what_en} contains more than the "
                         f"declared {MAX_DIRECTORY_ENTRIES} "
                         f"entries in one directory; "
                         f"enumeration stopped before sorting "
                         f"or reading the whole directory",
                         f"{what_ar} فيه أكتر من حد المداخل "
                         f"المعلن {MAX_DIRECTORY_ENTRIES} في "
                         f"مجلد واحد؛ التعداد وقف قبل فرز أو "
                         f"قراءة المجلد كله",
                         "remove entries below the declared "
                         "directory limit",
                         "قلّل المداخل تحت حد المجلد المعلن")
    except PackageError:
        raise
    except (OSError, ValueError) as e:
        _err(code,
             f"cannot read {what_en} "
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f"مش قادر يقرأ {what_ar} "
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the directory's permissions, then retry",
             "صلّح صلاحيات المجلد وبعدين حاول تاني")
    if _dir_identity(path) != snapshot:
        _enumeration_changed(code, what_en, what_ar)
    return sorted(names)


def _walk_dir_rel(pending, node, root_rel):
    """Relative path of a walked directory, tracked by node.

    The caller stores each child directory's rel under
    (id(parent node), name) when it first sees the name;
    the walk then yields that node and the rel is popped
    in O(1).  Recomputing os.path.relpath per entry of a
    deep tree re-walks every prefix string per entry.
    """
    if node[0] is None:
        return root_rel
    return pending.pop((id(node[0]), node[1]))


def _child_rel(dir_rel, name):
    return dir_rel + "/" + name if dir_rel else name


def _child_rel_len(dir_rel, name):
    """len(_child_rel(dir_rel, name)) without building it."""
    return len(dir_rel) + 1 + len(name) if dir_rel \
        else len(name)


def _charge_dir_components(budget, depth, rel_len=0):
    """Charge one directory path; True if over budget.

    Charged from the depth count and the relative-path
    length alone, before the caller builds the directory's
    relative path, so a comb tree -- deep, or shallow with
    long names -- is refused at the level where the
    cumulative depth or characters cross
    MAX_PACKAGE_DIR_COMPONENTS / MAX_PACKAGE_DIR_CHARS
    instead of after materializing and retaining every
    path (see the constants).  ``budget`` is shared across
    every package in one resolution/verification, like
    the entry budget.
    """
    total = budget.get("dir_components", 0) + depth
    budget["dir_components"] = total
    chars = budget.get("dir_chars", 0) + rel_len
    budget["dir_chars"] = chars
    return total > MAX_PACKAGE_DIR_COMPONENTS or \
        chars > MAX_PACKAGE_DIR_CHARS


def _charge_file_chars(budget, rel_len, extra=False):
    """Charge one file path; True if over budget.

    The directory budget above never saw file paths: a
    planted comb of unexpected extra files (30000 files
    with ~3700-character relative paths, inside the tree
    entry limit) had every relative path built, retained
    in the found dict and sorted into the changed list --
    ~111M characters, seconds and well over 100 MiB --
    although no locked file was involved.  Every file
    path in the installed/staged verify walks therefore
    charges its relative-path length arithmetically
    (computed from the parent length and the name,
    before the path is retained; the transient string
    built for the locked-set membership check is
    discarded).  Locked files charge ONE counter shared
    across the whole verification against the declared
    MAX_LOCKED_FILE_CHARS total (the lock's own size
    bound, inside which every locked path is spelled):
    the counter used to reset per package, so each of
    256 packages could spend the budget again.  Callers
    therefore pass the same budget dict for every
    package.  Unexpected extras charge a counter shared
    across the whole verification against
    MAX_PACKAGE_DIR_CHARS (a legitimate tree has none),
    and only a bounded sample of extra paths is retained
    for the diagnostic -- the rest are counted, never
    materialized into a retained list.
    """
    key = "extra_file_chars" if extra else "file_chars"
    limit = MAX_PACKAGE_DIR_CHARS if extra \
        else MAX_LOCKED_FILE_CHARS
    total = budget.get(key, 0) + rel_len
    budget[key] = total
    return total > limit


def _walk_bounded(root, code, what_en, what_ar, budget=None,
                  root_fd=None, entry_kinds_out=None):
    """os.walk shape with bounded enumeration, iterative.

    Yields (dirpath, dirnames, filenames, node) with both lists
    sorted; the caller may prune ``dirnames`` in place.
    Symlinked or junction directories are listed in
    ``dirnames`` (so the caller can refuse them by name)
    but never descended: a Windows junction is a link
    here, exactly like a symlink (see _is_link).
    Entries are counted while scanning: more than
    MAX_DIRECTORY_ENTRIES in one directory or
    MAX_TREE_ENTRIES in the whole walk refuses explicitly
    before any full sort, and an unreadable directory is a
    diagnostic instead of os.walk's silent skip.  ``budget``
    (a dict with an ``entries`` count) shares the tree
    limit across several walks, so verifying many packages
    cannot enumerate an unbounded total one package at a
    time.  Iterative, so a deeply nested tree meets the
    declared limits, not a RecursionError.  Depth is one
    of those limits: a directory nested more than
    MAX_PACKAGE_PATH_DEPTH components, or spelled in more
    than MAX_PORTABLE_PATH_CHARS characters, below the
    walk root refuses here, before any caller materializes
    relative paths whose total length is quadratic in the
    depth.  Every directory's identity (link, device,
    inode, ctime -- the root's from the pinned ``root_fd``
    when the caller holds one, each child's snapshotted
    when its parent listing names it) is re-checked after
    its scan and again after the whole walk (and, for a
    pinned root, the path spelling is bound to the
    descriptor before the scan too):
    enumeration is by path, so a directory swapped for a
    symlink to an identical tree while it is listed, then
    swapped back before the caller hashes or inventories
    the names, would otherwise hide the real tree's extra
    entries behind the outside listing (hashing itself is
    fd-relative and would still match).  The re-checks
    refuse that instead of trusting the listing.  The
    after-scan comparison against the snapshot taken
    when the parent listing named the directory already
    refuses a listing taken through a swapped directory
    (the swap, or the swap back, moves the identity the
    after-check reads), so a second identity taken
    immediately before the scan added a deep-path open
    per directory for no verdict of its own (run 102).
    ``entry_kinds_out``, when given, is cleared and
    filled per yield with {name: (is_link, is_dir,
    is_reg)} from the scan's own entry stat -- on
    Windows that stat is the directory enumeration's
    cached data, not a fresh deep-path open -- so
    callers refusing link directories/files by name do
    not re-stat every entry the walk just classified.
    A name absent from it could not be stat'ed during
    the scan; callers fall back to _is_link for it.
    """
    if budget is None:
        budget = {"entries": 0}
    # Each stack item carries its node identity
    # (parent node, name): a caller claiming paths
    # component by component (package_files) keys its
    # claim trie by node identity in O(1), instead of
    # re-folding or re-hashing the whole relative path
    # string for every entry of a deep tree.  It also
    # carries the directory identity snapshot the scan is
    # bound to (see above).
    root_snapshot = _dir_identity(fd=root_fd) \
        if root_fd is not None else _dir_identity(root)
    # The last field binds the root path spelling to a
    # pinned root_fd before its scan; children carry
    # their snapshot from the parent listing instead.
    stack = [(root, 0, 0, (None, ""), root_snapshot,
              root_fd is not None)]
    # (node, snapshot) for the final pass: the node chain
    # shares each name once, where retaining every full
    # dirpath retained the sum of all prefix lengths
    # (quadratic in depth, and ~39M characters for a
    # shallow long-name comb).  The final pass rebuilds
    # one path at a time from its chain.
    visited = []
    while stack:
        dirpath, depth, rel_len, node, snapshot, \
            bind_path = stack.pop()
        if depth > MAX_PACKAGE_PATH_DEPTH or \
                rel_len > MAX_PORTABLE_PATH_CHARS:
            _err(code,
                 f"{what_en} is nested more than the "
                 f"declared path-shape limits "
                 f"({MAX_PACKAGE_PATH_DEPTH} components, "
                 f"{MAX_PORTABLE_PATH_CHARS} characters); "
                 f"enumeration stopped before materializing "
                 f"its relative paths",
                 f"{what_ar} متداخل أكتر من حدود شكل المسار "
                 f"المعلنة ({MAX_PACKAGE_PATH_DEPTH} مكوّن، "
                 f"{MAX_PORTABLE_PATH_CHARS} حرف)؛ التعداد "
                 f"وقف قبل تجسيد مساراته النسبية",
                 "flatten the tree below the declared "
                 "path-shape limits",
                 "سطّح الشجرة تحت حدود شكل المسار المعلنة")
        if snapshot is not None and \
                (snapshot[4] or not snapshot[3] or
                 (bind_path and
                  _dir_identity(dirpath) != snapshot)):
            _enumeration_changed(code, what_en, what_ar)
        dirnames = []
        filenames = []
        kinds = {}
        try:
            with os.scandir(dirpath) as entries:
                for entry in entries:
                    budget["entries"] += 1
                    if budget["entries"] > MAX_TREE_ENTRIES or \
                            len(dirnames) + len(filenames) + 1 \
                            > MAX_DIRECTORY_ENTRIES:
                        _err(code,
                             f"{what_en} contains more than "
                             f"the declared enumeration "
                             f"limits ({MAX_DIRECTORY_ENTRIES} "
                             f"entries in one directory, "
                             f"{MAX_TREE_ENTRIES} entries in "
                             f"one tree); enumeration stopped "
                             f"before sorting or reading the "
                             f"whole tree",
                             f"{what_ar} فيه أكتر من حدود "
                             f"التعداد المعلنة "
                             f"({MAX_DIRECTORY_ENTRIES} مدخل في "
                             f"مجلد واحد، {MAX_TREE_ENTRIES} "
                             f"مدخل في شجرة واحدة)؛ التعداد وقف "
                             f"قبل فرز أو قراءة الشجرة كلها",
                             "remove entries below the "
                             "declared enumeration limits",
                             "قلّل المداخل تحت حدود التعداد "
                             "المعلنة")
                    try:
                        # One entry stat classifies the
                        # entry: a junction's stat carries
                        # the reparse bit (see
                        # _stat_is_link), keeping it a
                        # link directory -- listed for the
                        # caller to refuse, never
                        # descended below.  On Windows
                        # the stat is the enumeration's
                        # cached data; the old spelling
                        # paid a fresh _is_link lstat (a
                        # deep-path open) per entry, then
                        # paid it again when pushing and
                        # again in the caller (run 102).
                        entry_st = entry.stat(
                            follow_symlinks=False)
                        is_link = _stat_is_link(entry_st)
                        is_dir = stat.S_ISDIR(
                            entry_st.st_mode)
                        if is_link and not is_dir:
                            # A symlink to a directory:
                            # only the followed stat says
                            # so (links are the rare case).
                            is_dir = entry.is_dir()
                        kinds[entry.name] = (
                            is_link, is_dir,
                            stat.S_ISREG(entry_st.st_mode))
                    except OSError:
                        is_link = is_dir = False
                    if is_dir:
                        dirnames.append(entry.name)
                    else:
                        filenames.append(entry.name)
        except PackageError:
            raise
        except (OSError, ValueError) as e:
            _err(code,
                 f'cannot read directory "{dirpath}" in '
                 f"{what_en} "
                 f"({getattr(e, 'strerror', None) or type(e).__name__})",
                 f'مش قادر يقرأ المجلد "{dirpath}" في '
                 f"{what_ar} "
                 f"({getattr(e, 'strerror', None) or type(e).__name__})",
                 "fix the directory's permissions, then retry",
                 "صلّح صلاحيات المجلد وبعدين حاول تاني")
        if _dir_identity(dirpath) != snapshot:
            _enumeration_changed(code, what_en, what_ar)
        visited.append((node, snapshot))
        dirnames.sort()
        filenames.sort()
        if entry_kinds_out is not None:
            entry_kinds_out.clear()
            entry_kinds_out.update(kinds)
        yield dirpath, dirnames, filenames, node
        for dirname in reversed(dirnames):
            kind = kinds.get(dirname)
            if kind is not None and kind[0]:
                continue
            full = os.path.join(dirpath, dirname)
            if kind is None and _is_link(full):
                continue
            stack.append((full, depth + 1,
                          rel_len + len(dirname) +
                          (1 if rel_len else 0),
                          (node, dirname),
                          _dir_identity(full), False))
    # After the whole walk: a directory swapped while a
    # sibling subtree was being listed (and swapped back
    # before its own scan, or after it) still moved its
    # ctime, so the listing the caller assembled from the
    # yields is refused rather than trusted piecemeal.
    for node, snapshot in visited:
        parts = []
        cursor = node
        while cursor[0] is not None:
            parts.append(cursor[1])
            cursor = cursor[0]
        dirpath = os.path.join(root, *reversed(parts)) \
            if parts else root
        if _dir_identity(dirpath) != snapshot:
            _enumeration_changed(code, what_en, what_ar)


def load_manifest(root, display_root=None):
    """(manifest, manifest_bytes) for the project/package at root."""
    root, display_root = _normalize_roots(root, display_root)
    display = os.path.join(display_root, MANIFEST_NAME)
    raw = _read_regular(os.path.join(root, MANIFEST_NAME), display,
                        max_bytes=MAX_MANIFEST_BYTES)
    if raw is None:
        _err("ONX-E7401",
             f'no {MANIFEST_NAME} in "{display_root}": '
             f"a package project declares itself in "
             f"{MANIFEST_NAME} (see onx --help)",
             f'مفيش {MANIFEST_NAME} في "{display_root}": '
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
    be opened there at all; a non-UTF-8 name arrives as
    surrogates and a bidi character spoofs the displayed
    name.  All are refused on every platform, by name,
    before anything is copied.
    """
    if not _is_portable_component(component):
        _err("ONX-E7404",
             f'package "{name}" contains '
             f'{"directory" if is_dir else "file"} "{rel}", '
             f"whose name is not portable (a backslash, a "
             f"trailing dot or space, a control, surrogate or "
             f"bidi character or a Windows device name would "
             f"name a different file on another platform); "
             f"refusing the whole package",
             f'الحزمة "{name}" فيها '
             f'{"مجلد" if is_dir else "ملف"} "{rel}" اسمه غير '
             f"محمول (باك سلاش أو نقطة/مسافة أخيرة أو حرف تحكم "
             f"أو بديل أو ثنائي الاتجاه أو اسم جهاز ويندوز "
             f"هيسمّي ملفًا تاني على منصة تانية)؛ الحزمة كلها "
             f"مرفوضة",
             "rename it to a portable name",
             "غيّر اسمه لاسم محمول", data={"package": name})


def _read_package_file(root, rel, name, limit,
                       root_real=None):
    """Bytes of one inventoried package file, or None vanished.

    The inventory walk refuses symlinks it sees, but that is
    not the read: an intermediate directory swapped for a
    symlink to outside the package between inventory and
    read (or the file itself swapped for a link) must be
    refused, never followed, or a package could smuggle in
    bytes from outside itself after passing inventory.
    Where the platform offers it, the package root itself
    and every component below it are opened with O_NOFOLLOW
    (directories with O_DIRECTORY), each relative to its
    parent's descriptor, so the path that is read is the
    path that was checked, component by component; each
    parent descriptor is closed as soon as its child is
    open, so a tree thousands of components deep holds at
    most two descriptors at a time instead of exhausting
    the process limit.  A hard-linked file (st_nlink > 1)
    is refused the same way.  Elsewhere, the real path
    must stay inside
    the package root with no symlinked component, and the
    file's identity (inode, ctime, size, mtime) and real
    path are re-checked after the read: a swap during the
    read is refused instead of returning outside bytes.
    """
    def changed():
        _err("ONX-E7404",
             f'package "{name}" file "{rel}" changed while '
             f"reading it (a path component is now a symlink "
             f"or no longer a directory inside the package); "
             f"refusing to follow it outside the package",
             f'ملف الحزمة "{name}" ‏"{rel}" اتغيّر أثناء '
             f"قراءته (مكوّن مسار بقى رابطًا رمزيًا أو ما "
             f"عادش مجلدًا جوه الحزمة)؛ رفض اتباعه برّه "
             f"الحزمة",
             "restore the package tree and retry",
             "رجّع شجرة الحزمة وحاول تاني",
             file=rel, data={"package": name,
                             "kind": "changed"})

    def unreadable(e):
        _err("ONX-E7401",
             f'cannot read package "{name}" file "{rel}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             f'مش قادر يقرأ ملف الحزمة "{name}" "{rel}" '
             f"({getattr(e, 'strerror', None) or type(e).__name__})",
             "fix the file's permissions, then retry",
             "صلّح صلاحيات الملف وبعدين حاول تاني",
             file=rel, data={"package": name,
                             "kind": "unreadable"})

    def check_opened(st):
        if not stat.S_ISREG(st.st_mode):
            _err("ONX-E7401",
                 f'"{rel}" is not a regular file (a '
                 f"symlink, junction, directory, FIFO or "
                 f"device "
                 f"cannot be a manifest, lock or package "
                 f"file)",
                 f'"{rel}" مش ملفًا عاديًا (رابط رمزي أو '
                 f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو "
                 f"قفلًا أو ملف حزمة)",
                 "replace it with a regular file",
                 "استبدله بملف عادي", file=rel,
                 data={"package": name,
                       "kind": "not_regular"})
        if st.st_nlink > 1:
            _refuse_hardlink(
                rel, "ONX-E7404", file=rel,
                data={"package": name})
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
                 data={"package": name, "kind": "oversize"})

    parts = rel.split("/")
    if hasattr(os, "O_NOFOLLOW") and \
            os.open in os.supports_dir_fd:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | \
            getattr(os, "O_NONBLOCK", 0)
        fd = None
        try:
            # The root itself is O_NOFOLLOW too: a package
            # root swapped for a symlink after resolution is
            # refused (ELOOP), never followed outside.  Each
            # parent is closed the moment its child is open,
            # so depth costs no descriptors.
            fd = os.open(
                root, flags | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0))
            for part in parts[:-1]:
                child = os.open(
                    part,
                    flags | os.O_NOFOLLOW |
                    getattr(os, "O_DIRECTORY", 0),
                    dir_fd=fd)
                try:
                    os.close(fd)
                except OSError:
                    pass
                fd = child
            child = os.open(
                parts[-1],
                flags | os.O_NOFOLLOW |
                getattr(os, "O_BINARY", 0),
                dir_fd=fd)
            try:
                os.close(fd)
            except OSError:
                pass
            fd = child
            check_opened(os.fstat(fd))
            chunks = []
            remaining = limit + 1
            while remaining > 0:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
        except FileNotFoundError:
            return None
        except PackageError:
            raise
        except (OSError, ValueError) as e:
            if getattr(e, "errno", None) in \
                    (errno.ELOOP, errno.ENOTDIR):
                changed()
            unreadable(e)
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if len(raw) > limit:
            _err("ONX-E7401",
                 f'package "{name}" file "{rel}" grew past '
                 f"the declared {limit}-byte limit while "
                 f"being read",
                 f'ملف الحزمة "{name}" ‏"{rel}" كبر فوق الحد '
                 f"المعلن {limit} بايت أثناء قراءته",
                 "split or shrink the file",
                 "قسّم الملف أو صغّره",
                 data={"package": name, "kind": "oversize"})
        return raw
    # No O_NOFOLLOW/dir_fd (Windows): refuse any symlinked
    # component, require the real path inside the root, and
    # re-check real path and identity after the read.
    # ``root_real`` is the caller's already-resolved root
    # (resolution paid that realpath once per package);
    # with clean inventoried components, all link-checked
    # below, the file's real path is that root plus the
    # components -- re-deriving it by realpath per file
    # made a dense graph pay three realpaths per file
    # (run 90: 85 where the bound is one per package).
    full = os.path.join(root, *parts)
    if _is_link(root):
        changed()
    derived = root_real is not None and all(
        part not in ("", ".", "..")
        and "/" not in part and "\\" not in part
        for part in parts)
    if not derived:
        root_real = os.path.realpath(root)
    probe = root
    for part in parts:
        probe = os.path.join(probe, part)
        if _is_link(probe):
            changed()
    before_real = os.path.join(root_real, *parts) \
        if derived else os.path.realpath(full)
    try:
        inside = os.path.commonpath(
            [root_real, before_real]) == root_real
    except ValueError:
        inside = False
    if not inside:
        changed()
    try:
        before = os.lstat(full)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as e:
        unreadable(e)
    check_opened(before)
    raw = _read_regular(full, rel, max_bytes=limit)
    if raw is None:
        return None
    try:
        after = os.lstat(full)
    except (OSError, ValueError):
        changed()
    if derived:
        # The after-read binding without a fresh realpath:
        # every component is still link-free (a junction
        # swapped in during the read is refused here) and
        # the file identity below is unchanged (a plain
        # copy swapped in has a different identity).
        probe = root
        for part in parts:
            probe = os.path.join(probe, part)
            if _is_link(probe):
                changed()
    if _is_link(full) or after.st_nlink > 1 or \
            (not derived
             and os.path.realpath(full) != before_real) or \
            (after.st_ino, after.st_ctime_ns, after.st_size,
             after.st_mtime_ns, after.st_nlink) != \
            (before.st_ino, before.st_ctime_ns,
             before.st_size, before.st_mtime_ns,
             before.st_nlink):
        changed()
    return raw


def package_files(root, name, budget=None,
                  fingerprints=None, root_real=None):
    """{relative posix path: bytes} for a package directory.

    Only onx.toml and .onx files; anything else (install
    scripts included), any symlink and any hard link
    (st_nlink > 1, another name for a file outside the
    package) is refused by name.
    Every .onx stem must be a module name that is neither
    reserved, nor a stdlib module (a package cannot shadow
    the stdlib), nor ``main`` (a package has no entry point
    of its own).  Names differing only in letter case are
    refused: they are two files on Linux and one file on
    Windows/macOS, so the package would not install as the
    same tree everywhere.  Empty directories are refused
    rather than silently dropped -- at the visit, when the
    walk yields the empty directory, not after the whole
    tree is inventoried: a comb of deep empty side
    directories is refused where it is found, and every
    directory path charges the declared
    MAX_PACKAGE_DIR_COMPONENTS budget from its depth
    before its relative path is built, so the refusal
    never waits for quadratic path materialization.  The
    package root's own onx.lock and .git file are ignored
    (IGNORED_ROOT_FILES), like its .onx/ tree.  The
    inventory (names,
    counts, sizes) is validated before any file bytes are
    read, so the declared limits bind before a full read:
    the per-package limits and, through ``budget`` (a dict
    of cumulative ``files``/``bytes``/``components`` shared
    across every package in one resolution), the declared
    totals across all packages -- file paths together at
    most MAX_TOTAL_PACKAGE_COMPONENTS components, one path
    at most MAX_PACKAGE_PATH_DEPTH deep and
    MAX_PORTABLE_PATH_CHARS long -- refused from the
    inventory before the bytes crossing a total are read
    or retained.  Bytes
    are then read once -- through _read_package_file, so a
    component swapped for a symlink after the inventory is
    refused instead of followed outside -- and carried
    through hashing, checking and copying, so what was
    hashed is what installs.  Each file's gate fingerprint
    (identity, mode, ownership, times, xattrs) is taken
    at the inventory and re-checked after every byte is
    read: a chmod/utime/setxattr of an already-read file
    while a later file is being read is refused here, and
    the fingerprints ride out in ``fingerprints`` (when
    given) so resolution and the gate can bind the same
    metadata instead of a later re-read blessing it.
    """
    root = _normalize_root(root)
    if budget is None:
        budget = {"files": 0, "bytes": 0, "components": 0}
    budget.setdefault("entries", 0)
    budget.setdefault("components", 0)
    budget_files = budget["files"]
    budget_bytes = budget["bytes"]
    budget_components = budget["components"]
    stdlib = _stdlib_names()
    inventory = []          # (rel, full, size)
    file_fingerprints = {}
    inventory_bytes = 0
    inventory_components = 0
    # Path claims live in a component trie, keyed by the
    # walk's node identity: claiming an entry folds only
    # its own component under its parent's claim node.
    # Folding the whole relative path per entry (the old
    # seen_casefold dict) is quadratic in depth for a deep
    # tree -- every level re-normalizes every prefix.
    # Names differing only in case or Unicode
    # normalization are one path on case/normalization-
    # insensitive filesystems, directories included:
    # "Sub/helper.onx" beside "sub/other.onx" collides in
    # the directory component, claimed here once.
    claim_root = {}     # folded component -> [spelling, is_dir, children]
    pending_claims = {}  # (id(parent walk node), name) -> children
    pending_rels = {}    # (id(parent walk node), name) -> (rel, depth)
    # Owner decision 5.4-13: a subdirectory module is
    # named by its stem, so the stem is unique inside the
    # package -- entry module included.  A repeated stem
    # in another directory would make `import <stem>`
    # ambiguous, so it is refused by name, never resolved
    # to whichever directory happened to be searched.
    seen_stems = {}     # .onx stem -> first relative path

    def claim(parent_children, component, rel, is_dir):
        folded = unicodedata.normalize(
            "NFC", component).casefold()
        node = parent_children.get(folded)
        if node is None:
            node = [component, is_dir, {}]
            parent_children[folded] = node
            return node[2]
        if node[0] != component or node[1] != is_dir:
            parent_rel = rel.rsplit("/", 1)[0] \
                if "/" in rel else ""
            other = parent_rel + "/" + node[0] \
                if parent_rel else node[0]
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
        return node[2]

    entry_kinds = {}
    for dirpath, dirnames, filenames, walk_node in _walk_bounded(
            root, "ONX-E7401", f'package "{name}"',
            f'الحزمة "{name}"', budget=budget,
            entry_kinds_out=entry_kinds):
        if walk_node[0] is None:
            claim_children = claim_root
            dir_rel, dir_depth = "", 0
        else:
            claim_children = pending_claims.pop(
                (id(walk_node[0]), walk_node[1]))
            dir_rel, dir_depth = _walk_dir_rel(
                pending_rels, walk_node, ("", 0))
            # The directory fingerprint is captured at
            # this visit, with this walk scan as its
            # listing -- not when the parent named the
            # directory, which paid an lstat plus a
            # listing scandir for every frontier
            # directory of a comb before the budget
            # refused it (run 102).  An entry planted or
            # removed between the parent listing and
            # this scan moves the directory identity the
            # walk's after/final checks bind, and a
            # planted entry that stays is inventoried
            # or refused below, never hidden.
            dir_fingerprint = _path_fingerprint(dirpath)
            dir_fingerprint["listing_recorded"] = True
            names = dirnames + filenames
            if len(names) <= 4096 and sum(
                    len(entry_name)
                    for entry_name in names) <= 262144:
                dir_fingerprint["listing"] = \
                    tuple(sorted(names))
            file_fingerprints[dir_rel + "/"] = \
                dir_fingerprint
            if not dirnames and not filenames:
                # Refused at the visit: deferring this to
                # after the walk made a comb tree pay for
                # every deep path before the refusal.
                _err("ONX-E7404",
                     f'package "{name}" contains empty '
                     f'directory "{dir_rel}"; an empty '
                     f"directory is not part of a package "
                     f"and would be silently dropped from "
                     f"the installed tree, so it is refused "
                     f"by name instead",
                     f'الحزمة "{name}" فيها مجلد فارغ '
                     f'"{dir_rel}"؛ المجلد الفارغ مش جزء من '
                     f"حزمة وكان هيقع بصمت من الشجرة المثبتة، "
                     f"فبيترفض بالاسم بدل كده",
                     "remove the empty directory from the "
                     "package",
                     "شيل المجلد الفارغ من الحزمة",
                     data={"package": name})
        kept = []
        for dirname in dirnames:
            if dirname in IGNORED_DIRS and dir_depth == 0:
                continue
            # Charged from depth and rel length alone,
            # before rel/full are built: the comb (deep,
            # or shallow with long names) crosses the
            # budget early (see the constants).
            if _charge_dir_components(
                    budget, dir_depth + 1,
                    _child_rel_len(dir_rel, dirname)):
                _err("ONX-E7401",
                     f'package "{name}" directory paths '
                     f"carry more than the declared "
                     f"{MAX_PACKAGE_DIR_COMPONENTS} path "
                     f"components or "
                     f"{MAX_PACKAGE_DIR_CHARS} path "
                     f"characters in total across all "
                     f"packages; enumeration stopped before "
                     f"materializing their relative paths",
                     f'مسارات مجلدات الحزمة "{name}" شايلة '
                     f"أكتر من حد مكونات/حروف المسار المعلن "
                     f"{MAX_PACKAGE_DIR_COMPONENTS} مكوّن / "
                     f"{MAX_PACKAGE_DIR_CHARS} حرف إجمالًا "
                     f"عبر كل الحزم؛ التعداد وقف قبل تجسيد "
                     f"مساراتها النسبية",
                     "flatten the package below the "
                     "declared path-component/character "
                     "limit",
                     "سطّح الحزمة تحت حد مكونات/حروف "
                     "المسار المعلن", data={"package": name})
            full = os.path.join(dirpath, dirname)
            rel = _child_rel(dir_rel, dirname)
            # The walk scan already classified this entry
            # (cached enumeration data on Windows); the
            # fingerprint itself is captured when the
            # directory is visited, so a comb frontier
            # the budget refuses never pays for it.
            kind = entry_kinds.get(dirname)
            if dirname.startswith(".") or \
                    (kind[0] if kind is not None else
                     _is_link(full)):
                _err("ONX-E7404",
                     f'package "{name}" contains directory '
                     f'"{rel}", which is not allowed (no hidden '
                     f"or symlinked directories in a package)",
                     f'الحزمة "{name}" فيها مجلد "{rel}" غير مسموح '
                     f"(لا مجلدات مخفية ولا روابط رمزية في حزمة)",
                     "remove it from the package",
                     "شيله من الحزمة", data={"package": name})
            _check_package_component(name, rel, dirname, True)
            pending_claims[(id(walk_node), dirname)] = claim(
                claim_children, dirname, rel, True)
            pending_rels[(id(walk_node), dirname)] = \
                (rel, dir_depth + 1)
            kept.append(dirname)
        dirnames[:] = kept
        for filename in filenames:
            if dir_depth == 0 and \
                    filename in IGNORED_ROOT_FILES:
                # The package's own lock / worktree pointer:
                # not hashed, not copied, never read.
                continue
            full = os.path.join(dirpath, filename)
            rel = _child_rel(dir_rel, filename)
            if len(rel) > MAX_PORTABLE_PATH_CHARS or \
                    rel.count("/") + 1 > MAX_PACKAGE_PATH_DEPTH:
                _err("ONX-E7401",
                     f'package "{name}" file "{rel}" exceeds '
                     f"the declared path-shape limits "
                     f"({MAX_PACKAGE_PATH_DEPTH} components, "
                     f"{MAX_PORTABLE_PATH_CHARS} characters); "
                     f"the lock could not spell it portably",
                     f'ملف الحزمة "{name}" ‏"{rel}" عدّى حدود '
                     f"شكل المسار المعلنة "
                     f"({MAX_PACKAGE_PATH_DEPTH} مكوّن، "
                     f"{MAX_PORTABLE_PATH_CHARS} حرف)؛ القفل "
                     f"ما يقدرش يسمّيه بصيغة محمولة",
                     "flatten or shorten the path below the "
                     "declared path-shape limits",
                     "سطّح أو قصّر المسار تحت حدود شكل "
                     "المسار المعلنة",
                     data={"package": name})
            _check_package_component(name, rel, filename, False)
            claim(claim_children, filename, rel, False)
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
                if stem in seen_stems:
                    _err("ONX-E7404",
                         f'package "{name}" contains both '
                         f'"{seen_stems[stem]}" and "{rel}": '
                         f'the module stem "{stem}" is '
                         f"repeated inside one package, so "
                         f"import {stem} would be ambiguous; "
                         f"a stem is unique inside its "
                         f"package, entry module included",
                         f'الحزمة "{name}" فيها '
                         f'"{seen_stems[stem]}" و"{rel}" معًا: '
                         f'جذع الوحدة "{stem}" متكرر جوه حزمة '
                         f"واحدة، فـimport {stem} كان هيبقى "
                         f"غامضًا؛ الجذع فريد جوه حزمته، وحدة "
                         f"الدخول داخلة في القاعدة",
                         "rename one module so every stem in "
                         "the package is unique",
                         "غيّر اسم وحدة عشان كل جذع في الحزمة "
                         "يبقى فريدًا",
                         data={"package": name})
                seen_stems[stem] = rel
            try:
                st = os.lstat(full)
            except (FileNotFoundError, NotADirectoryError):
                st = None
            except (OSError, ValueError) as e:
                _err("ONX-E7401",
                     f'cannot read package "{name}" file '
                     f'"{rel}" '
                     f"({getattr(e, 'strerror', None) or type(e).__name__})",
                     f'مش قادر يقرأ ملف الحزمة "{name}" '
                     f'"{rel}" '
                     f"({getattr(e, 'strerror', None) or type(e).__name__})",
                     "fix the file's permissions, then retry",
                     "صلّح صلاحيات الملف وبعدين حاول تاني",
                     file=rel, data={"package": name,
                                     "kind": "unreadable"})
            if st is None or _stat_is_link(st) or \
                    not stat.S_ISREG(st.st_mode):
                _err("ONX-E7401",
                     f'"{rel}" is not a regular file (a '
                     f"symlink, junction, directory, FIFO or "
                 f"device "
                     f"cannot be a manifest, lock or package "
                     f"file)",
                     f'"{rel}" مش ملفًا عاديًا (رابط رمزي أو '
                     f"مجلد أو FIFO أو جهاز ما ينفعش بيانًا أو "
                     f"قفلًا أو ملف حزمة)",
                     "replace it with a regular file",
                     "استبدله بملف عادي", file=rel,
                     data={"package": name})
            if st.st_nlink > 1:
                _refuse_hardlink(
                    rel, "ONX-E7404", file=rel,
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
            file_fingerprints[rel] = \
                _fingerprint_from_stat(full, st)
            inventory_bytes += st.st_size
            inventory_components += rel.count("/") + 1
            if len(inventory) > MAX_PACKAGE_FILES or \
                    inventory_bytes > MAX_PACKAGE_BYTES or \
                    budget_files + len(inventory) \
                    > MAX_TOTAL_PACKAGE_FILES or \
                    budget_bytes + inventory_bytes \
                    > MAX_TOTAL_PACKAGE_BYTES or \
                    budget_components + inventory_components \
                    > MAX_TOTAL_PACKAGE_COMPONENTS:
                _err("ONX-E7401",
                     f'package "{name}" exceeds the declared '
                     f"limits ({MAX_PACKAGE_FILES} files and "
                     f"{MAX_PACKAGE_BYTES} bytes per package; "
                     f"{MAX_TOTAL_PACKAGE_FILES} files, "
                     f"{MAX_TOTAL_PACKAGE_BYTES} bytes and "
                     f"{MAX_TOTAL_PACKAGE_COMPONENTS} path "
                     f"components total across all packages); "
                     f"the limits bind from the inventory, "
                     f"before the bytes crossing them are read "
                     f"or retained",
                     f'الحزمة "{name}" عدّت الحدود المعلنة '
                     f"({MAX_PACKAGE_FILES} ملف و"
                     f"{MAX_PACKAGE_BYTES} بايت لكل حزمة؛ "
                     f"{MAX_TOTAL_PACKAGE_FILES} ملف و"
                     f"{MAX_TOTAL_PACKAGE_BYTES} بايت و"
                     f"{MAX_TOTAL_PACKAGE_COMPONENTS} مكوّن "
                     f"مسار إجمالًا عبر كل الحزم)؛ الحدود "
                     f"بتتطبق من الجرد قبل قراءة أو احتجاز "
                     f"البايتات اللي بتعدّيها",
                     "split the package or reduce the "
                     "dependency graph",
                     "قسّم الحزمة أو قلّل رسم الاعتماديات",
                     data={"package": name})
    # Reserve this package against the declared totals
    # before its bytes are read or retained.
    budget["files"] = budget_files + len(inventory)
    budget["bytes"] = budget_bytes + inventory_bytes
    budget["components"] = budget_components + \
        inventory_components
    files = {}
    actual_bytes = 0
    for rel, full, _size in inventory:
        limit = MAX_MANIFEST_BYTES if rel == MANIFEST_NAME \
            else MAX_FILE_BYTES
        raw = _read_package_file(
            root, rel, name, limit, root_real=root_real)
        if raw is None:
            _err("ONX-E7401",
                 f'package "{name}" file "{rel}" vanished '
                 f"while reading it",
                 f'ملف الحزمة "{name}" ‏"{rel}" اختفى أثناء '
                 f"قراءته", "restore the file and retry",
                 "رجّع الملف وحاول تاني",
                 data={"package": name})
        actual_bytes += len(raw)
        if actual_bytes > MAX_PACKAGE_BYTES or \
                budget_bytes + actual_bytes \
                > MAX_TOTAL_PACKAGE_BYTES:
            _err("ONX-E7401",
                 f'package "{name}" grew past the declared '
                 f"limits while being read "
                 f"({MAX_PACKAGE_BYTES} bytes per package, "
                 f"{MAX_TOTAL_PACKAGE_BYTES} bytes total "
                 f"across all packages)",
                 f'الحزمة "{name}" كبرت فوق الحدود المعلنة '
                 f"أثناء قراءتها ({MAX_PACKAGE_BYTES} بايت "
                 f"لكل حزمة، {MAX_TOTAL_PACKAGE_BYTES} بايت "
                 f"إجمالًا عبر كل الحزم)",
                 "split the package or reduce the "
                 "dependency graph",
                 "قسّم الحزمة أو قلّل رسم الاعتماديات",
                 data={"package": name})
        files[rel] = raw
    for rel, fingerprint in file_fingerprints.items():
        full = os.path.join(
            root, *rel.rstrip("/").split("/"))
        if _path_fingerprint(
                full, listing=rel.endswith("/")) != \
                fingerprint:
            _err("ONX-E7402",
                 f'package "{name}" file "{rel}" changed '
                 f"while the package was being read (its "
                 f"identity or metadata moved after the "
                 f"inventory); refusing to lock, install "
                 f"or build against a tree that moved "
                 f"during resolution -- retry deliberately",
                 f'ملف الحزمة "{name}" ‏"{rel}" اتغيّر أثناء '
                 f"قراءة الحزمة (هويته أو ميتاداتاه اتحرّكت "
                 f"بعد الجرد)؛ رفض القفل أو التثبيت أو "
                 f"البناء ضد شجرة اتحرّكت أثناء الحلّ — "
                 f"حاول تاني بقصد",
                 "retry deliberately",
                 "حاول تاني بقصد", file=rel,
                 data={"package": name})
    if fingerprints is not None:
        fingerprints.update(file_fingerprints)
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
    root, display_root = _normalize_roots(root, display_root)
    # Gate fingerprints taken before anything is read:
    # metadata tamper of the root manifest (or, per
    # package below, its manifest/root/own lock) during
    # resolution is compared against these at the end,
    # never blessed by a fingerprint taken afterwards.
    root_manifest_fingerprint = _path_fingerprint(
        os.path.join(root, MANIFEST_NAME))
    root_manifest, root_raw = load_manifest(root, display_root)
    root_real = os.path.realpath(root)
    resolved = {}   # name -> package dict
    requesters = {}  # name -> (requester, version, source_real)
    # Cumulative files/bytes across every package, checked
    # from each inventory before its bytes are read, so the
    # retained total stays under the declared limits.
    budget = {"files": 0, "bytes": 0, "components": 0}
    # A deque, never list.pop(0): a dense graph queues one
    # entry per dependency edge, and shifting the list on
    # every pop is quadratic in the edge count.
    # Real paths cached per dependency edge target: a
    # dense graph reaches the same package directory
    # through many requesters (``pi/../pj`` for every i),
    # and realpath is a syscall walk per edge without
    # this.  Only leading ``.``/``..`` components are
    # collapsed lexically, against the requester's real
    # root where that is exact; the rest of the spelling
    # is kept verbatim in the key, because collapsing a
    # ``..`` after a symlinked component would name a
    # different directory than realpath resolves.
    realpath_cache = {}

    def cached_realpath(requester_root, dep_path):
        base = requester_root
        rest = dep_path.split("/")
        while rest and rest[0] in (".", ".."):
            if rest[0] == "..":
                base = os.path.dirname(base) or base
            rest = rest[1:]
        key = (base, tuple(rest))
        real = realpath_cache.get(key)
        if real is None:
            real = os.path.realpath(
                os.path.join(requester_root, dep_path))
            realpath_cache[key] = real
        return real

    queue = collections.deque(
        (root_manifest["name"], root_real, dep)
        for dep in root_manifest["dependencies"])
    while queue:
        requester, requester_root, dep = queue.popleft()
        name, version = dep["name"], dep["version"]
        dep_root = cached_realpath(requester_root,
                                   dep["path"])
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
        source = os.path.relpath(dep_root, root_real).replace(
            os.sep, "/")
        if not _is_canonical_lock_source(source):
            # The real directory (through any symlink) sits
            # under a name the lock could not spell portably:
            # a CON/trailing-dot/bidi/non-UTF-8 component, or
            # inside a .onx tool tree.  Refuse here so pkg
            # lock never writes a lock its own validation
            # would reject, and check never meets a surrogate
            # path component downstream.
            _err("ONX-E7404",
                 f'dependency "{name}" path "{dep["path"]}" '
                 f'resolves to source "{source}", which is '
                 f"not a portable package source (a directory "
                 f"component is a Windows device name, ends "
                 f"in a dot or space, carries a control, "
                 f"bidi or non-UTF-8 character, or the "
                 f"source sits inside a .onx tree); the lock "
                 f"must name the same directory on every "
                 f"platform",
                 f'مسار الاعتماد "{name}" ‏"{dep["path"]}" '
                 f'بيتحل لمصدر "{source}" وهو مش مصدر حزمة '
                 f"محمول (مكوّن مجلد اسم جهاز ويندوز أو بينتهي "
                 f"بنقطة أو مسافة أو فيه حرف تحكم أو ثنائي "
                 f"الاتجاه أو غير UTF-8، أو المصدر جوه شجرة "
                 f".onx)؛ القفل لازم يسمّي نفس المجلد على كل "
                 f"منصة",
                 "move or rename the package directory to a "
                 "portable name outside any .onx tree",
                 "انقل أو غيّر اسم مجلد الحزمة لاسم محمول "
                 "برّه أي شجرة .onx",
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
        source_fingerprints = {
            "": _path_fingerprint(dep_root, listing=True),
            LOCK_NAME: _path_fingerprint(
                os.path.join(dep_root, LOCK_NAME),
                raw_limit=MAX_LOCK_BYTES),
            MANIFEST_NAME: _path_fingerprint(
                os.path.join(dep_root, MANIFEST_NAME)),
        }
        manifest, manifest_raw = load_manifest(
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
        inventory_fingerprints = {}
        files = package_files(
            dep_root, name, budget=budget,
            fingerprints=inventory_fingerprints,
            # dep_root is resolution's realpath of the
            # package directory: reuse it instead of
            # re-deriving it per file on Windows.
            root_real=dep_root)
        if inventory_fingerprints.get(MANIFEST_NAME) != \
                source_fingerprints[MANIFEST_NAME]:
            _err("ONX-E7402",
                 f'package "{name}" {MANIFEST_NAME} changed '
                 f"while it was being read (its identity "
                 f"or metadata moved during resolution); "
                 f"refusing to lock or install against a "
                 f"tree that moved -- retry deliberately",
                 f'{MANIFEST_NAME} الحزمة "{name}" اتغيّر '
                 f"أثناء قراءته (هويته أو ميتاداتاه "
                 f"اتحرّكت أثناء الحلّ)؛ رفض القفل أو "
                 f"التثبيت ضد شجرة اتحرّكت — حاول تاني بقصد",
                 "retry deliberately", "حاول تاني بقصد",
                 data={"package": name})
        source_fingerprints.update(inventory_fingerprints)
        if files.get(MANIFEST_NAME) != manifest_raw:
            # The manifest that was parsed (name, version
            # and the dependencies queued below) must be
            # byte-for-byte the manifest inside the hashed
            # file set: two reads of onx.toml that disagree
            # mean it was swapped between them, and locking
            # would hash one manifest while resolving the
            # dependencies of another.
            _err("ONX-E7402",
                 f'package "{name}" {MANIFEST_NAME} changed '
                 f"while it was being read (the parsed "
                 f"manifest does not match the manifest "
                 f"bytes in the package file set); refusing "
                 f"to lock or install a package whose "
                 f"declared dependencies are not the hashed "
                 f"ones -- run onx pkg lock again",
                 f'{MANIFEST_NAME} الحزمة "{name}" اتغيّر '
                 f"أثناء قراءته (البيان المحلَّل مش مطابق "
                 f"لبايتات البيان في مجموعة ملفات الحزمة)؛ "
                 f"رفض قفل أو تثبيت حزمة اعتمادياتها المعلنة "
                 f"مش هي المحسوبة بصمتها — شغّل onx pkg lock "
                 f"تاني",
                 "run onx pkg lock again",
                 "شغّل onx pkg lock تاني",
                 data={"package": name})
        file_hashes = {rel: _sha256(raw)
                       for rel, raw in sorted(files.items())}
        resolved[name] = {
            "name": name, "version": version, "source": source,
            "root": dep_root, "manifest": manifest,
            "files": files, "file_hashes": file_hashes,
            "digest": _package_digest(file_hashes),
            "source_fingerprints": source_fingerprints,
        }
        for sub in manifest["dependencies"]:
            queue.append((name, dep_root, sub))
    # The root manifest is re-read after resolution: the
    # root_raw hashed into the lock must still be the
    # manifest on disk, and the dependencies just resolved
    # must still be the ones it declares.  A root manifest
    # swapped during resolution (and swapped back before
    # the lock write) is refused here instead of locking a
    # graph the current manifest never declared.
    root_manifest_now, root_raw_now = load_manifest(
        root, display_root)
    if root_raw_now != root_raw or \
            root_manifest_now != root_manifest:
        _err("ONX-E7402",
             f"{MANIFEST_NAME} changed while packages were "
             f"being resolved; refusing to lock or install "
             f"against a manifest that moved during "
             f"resolution -- run onx pkg lock again",
             f"{MANIFEST_NAME} اتغيّر أثناء حلّ الحزم؛ رفض "
             f"القفل أو التثبيت ضد بيان اتحرّك أثناء الحلّ — "
             f"شغّل onx pkg lock تاني",
             "run onx pkg lock again",
             "شغّل onx pkg lock تاني",
             file=os.path.join(display_root, MANIFEST_NAME))
    # Every source fingerprint captured before/during
    # resolution still matches: a package file, root or
    # own lock planted, corrupted or metadata-tampered
    # while a later package was resolving is refused
    # here, not blessed by the gate snapshot taken after
    # resolution returns.
    if _path_fingerprint(
            os.path.join(root, MANIFEST_NAME)) != \
            root_manifest_fingerprint:
        _err("ONX-E7402",
             f"{MANIFEST_NAME} changed while packages "
             f"were being resolved (its identity or "
             f"metadata moved); refusing to lock or "
             f"install against a manifest that moved "
             f"during resolution -- retry deliberately",
             f"{MANIFEST_NAME} اتغيّر أثناء حلّ الحزم "
             f"(هويته أو ميتاداتاه اتحرّكت)؛ رفض القفل "
             f"أو التثبيت ضد بيان اتحرّك أثناء الحلّ — "
             f"حاول تاني بقصد",
             "retry deliberately", "حاول تاني بقصد",
             file=os.path.join(display_root, MANIFEST_NAME))
    for pkg in resolved.values():
        for rel, fingerprint in \
                pkg["source_fingerprints"].items():
            path = pkg["root"] if rel == "" else \
                os.path.join(pkg["root"],
                             *rel.rstrip("/").split("/"))
            current = _path_fingerprint(
                path,
                raw_limit=MAX_LOCK_BYTES
                if rel == LOCK_NAME else None,
                listing=(rel == "" or rel.endswith("/")))
            if current != fingerprint:
                _err("ONX-E7402",
                     f'package "{pkg["name"]}" source '
                     f'"{rel or "."}" changed while '
                     f"packages were being resolved (its "
                     f"identity, metadata or existence "
                     f"moved); refusing to lock, install "
                     f"or build against a tree that moved "
                     f"during resolution -- retry "
                     f"deliberately",
                     f'مصدر الحزمة "{pkg["name"]}" '
                     f'"{rel or "."}" اتغيّر أثناء حلّ '
                     f"الحزم (هويته أو ميتاداتاه أو وجوده "
                     f"اتحرّك)؛ رفض القفل أو التثبيت أو "
                     f"البناء ضد شجرة اتحرّكت أثناء الحلّ "
                     f"— حاول تاني بقصد",
                     "retry deliberately",
                     "حاول تاني بقصد",
                     data={"package": pkg["name"]})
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
            raise ValueError(
                f"duplicate key {_short_repr(key)}")
        obj[key] = value
    return obj


def _lock_over_element_limit(raw):
    """True past the declared lock element budget.

    Keys, list elements and containers are bounded by the
    structural tokens outside strings (a colon per key, a
    comma per extra element, a bracket per container) and
    by the strings themselves (two quote characters each;
    a canonical lock carries at most ~22k strings), so
    counting both -- and stopping the moment a budget is
    crossed -- bounds the object graph json.loads can
    build before it builds anything: a 32 MiB lock of
    millions of tiny elements, keys or strings is refused
    from its token count, never materialized and then
    measured.  The count is linear C-speed work
    (``bytes.count``/``split``), never a regex scan: an
    unterminated string full of escaped quotes would make
    a string-matching regex rescan its suffix at every
    quote, quadratic in the lock size.  Commas inside a
    string (a path component may carry them) are not
    elements; an escaped quote does not end the string.
    """
    if raw.count(b'"') > 2 * MAX_LOCK_ELEMENTS:
        return True
    count = 0
    in_string = False
    for segment in raw.split(b'"'):
        if not in_string:
            count += segment.count(b",") + \
                segment.count(b":") + \
                segment.count(b"[") + segment.count(b"{")
            if count > MAX_LOCK_ELEMENTS:
                return True
            in_string = True
        elif (len(segment) - len(segment.rstrip(b"\\"))) \
                % 2 == 1:
            # An odd run of backslashes escapes the quote
            # that ended this segment: still in the string.
            continue
        else:
            in_string = False
    return False


def read_lock(root, display_root=None):
    """(document, raw_bytes) for onx.lock, strictly validated."""
    root, display_root = _normalize_roots(root, display_root)
    display = os.path.join(display_root, LOCK_NAME)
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
    if _lock_over_element_limit(raw):
        del raw
        _err("ONX-E7402",
             f'"{display}" lists more than the declared '
             f"{MAX_LOCK_ELEMENTS} JSON keys/elements a lock "
             f"may carry; it was refused from its token "
             f"count, before parsing could amplify it -- "
             f"nothing is repaired silently, run "
             f"onx pkg lock to rewrite it deliberately",
             f'"{display}" فيه أكتر من حد مفاتيح/عناصر JSON '
             f"المعلن {MAX_LOCK_ELEMENTS} لقفل؛ اترفض من عدد "
             f"رموزه قبل ما التحليل يضخّمه — مفيش إصلاح "
             f"صامت، شغّل onx pkg lock لإعادة كتابته بقصد",
             "run onx pkg lock to rewrite the lock deliberately",
             "شغّل onx pkg lock لإعادة كتابة القفل بقصد",
             file=display)
    detail = None
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys)
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        # RecursionError: a lock nested thousands of levels
        # deep is tampering/malformation, reported as such --
        # never a traceback.  The detail is the exception type
        # only where the message itself could be enormous.
        # Raised outside the except block: a JSONDecodeError
        # carries the whole lock text in e.doc, and chaining
        # (even implicit __context__) would retain it.
        detail = "nested too deeply" \
            if isinstance(e, RecursionError) else \
            _short_slot(str(e), 500)
    if detail is not None:
        del raw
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
    .onx module names, every directory and file component
    portable -- no CON, trailing dot, Windows-forbidden
    character, over-255-byte, surrogate or bidi/format
    component anywhere in the path -- no case or
    normalization collision between files *or their
    directories*, no path naming both a file and a
    directory (``helper.onx`` beside ``helper.onx/x.onx``,
    ``onx.toml/`` included), the entry module present), a
    package may not carry the root
    project's own name, the declared total file limit and
    the declared component/depth budget (counted before
    any path-claim trie is built) bind across all
    packages, and sources must be canonical lock
    sources (portable components, never inside a .onx tree)
    -- the lock is never trusted to name a path the manifest
    and resolution rules would refuse.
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
        bad(f"lock_version "
            f"{_short_repr(document['lock_version'])} is not "
            f"supported (this tool writes {LOCK_VERSION})",
            f"lock_version "
            f"{_short_repr(document['lock_version'])} غير مدعوم "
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
            len(root["manifest_sha256"]) != 64 or \
            not _SHA_RE.match(root["manifest_sha256"]):
        bad("root entry is malformed", "بند root مشوّه")
    if not isinstance(document["packages"], list):
        bad("packages is not a list", "packages مش قائمة")
    if len(document["packages"]) > MAX_PACKAGES:
        bad(f"packages lists more than the declared "
            f"{MAX_PACKAGES}-package limit",
            f"packages فيها أكتر من حد الحزم المعلن "
            f"{MAX_PACKAGES}")
    # Declared component/depth budget, counted over every
    # package before any path-claim trie below is built:
    # the trie holds one node per claimed component, so a
    # lock of deep distinct prefixes must meet this total
    # from a slash count, never by allocating the trie and
    # measuring it afterwards.  Malformed entries are
    # skipped here and refused by the main pass below.
    total_components = 0
    for pkg in document["packages"]:
        if not isinstance(pkg, dict) or \
                not isinstance(pkg.get("files"), dict):
            continue
        for rel in pkg["files"]:
            if not isinstance(rel, str):
                continue
            depth = rel.count("/") + 1
            if depth > MAX_PACKAGE_PATH_DEPTH:
                bad(f"a file entry is nested more than the "
                    f"declared {MAX_PACKAGE_PATH_DEPTH}"
                    f"-component path-depth limit",
                    f"بند ملف متداخل أكتر من حد عمق المسار "
                    f"المعلن {MAX_PACKAGE_PATH_DEPTH} مكوّن")
            total_components += depth
            if total_components > \
                    MAX_TOTAL_PACKAGE_COMPONENTS:
                bad(f"file entries carry more than the "
                    f"declared "
                    f"{MAX_TOTAL_PACKAGE_COMPONENTS} path "
                    f"components in total across all "
                    f"packages",
                    f"بنود الملفات شايلة أكتر من حد مكونات "
                    f"المسار المعلن "
                    f"{MAX_TOTAL_PACKAGE_COMPONENTS} إجمالًا "
                    f"عبر كل الحزم")
    seen = set()
    stdlib = _stdlib_names()
    total_files = 0
    for pkg in document["packages"]:
        if not isinstance(pkg, dict) or set(pkg) != {
                "name", "version", "source", "sha256", "files"}:
            bad("a package entry is malformed", "بند حزمة مشوّه")
        name = pkg["name"]
        if not isinstance(name, str) or len(name) > 64 or \
                not _NAME_RE.match(name) or name in seen or \
                name in _RESERVED_NAMES or name in stdlib:
            bad(f"package name {_short_repr(name)} is invalid "
                f"or repeated",
                f"اسم الحزمة {_short_repr(name)} غير صالح أو "
                f"مكرر")
        seen.add(name)
        if name == root["name"]:
            bad(f'package "{name}" carries the root '
                f"project's own name; a project cannot lock "
                f"itself as its own dependency",
                f'الحزمة "{name}" شايلة اسم المشروع الجذر نفسه؛ '
                f"المشروع ما يقفلش نفسه اعتمادًا لنفسه")
        if not isinstance(pkg["version"], str) or \
                len(pkg["version"]) > 64 or \
                not _VERSION_RE.match(pkg["version"]) or \
                not _is_canonical_lock_source(pkg["source"]) or \
                not isinstance(pkg["sha256"], str) or \
                len(pkg["sha256"]) != 64 or \
                not _SHA_RE.match(pkg["sha256"]) or \
                not isinstance(pkg["files"], dict) or \
                not pkg["files"] or \
                len(pkg["files"]) > MAX_PACKAGE_FILES:
            bad(f'package "{name}" entry is malformed '
                f"(its source must be a canonical portable "
                f"path outside any .onx tree)",
                f'بند الحزمة "{name}" مشوّه (مصدره لازم مسارًا '
                f"قياسيًا محمولًا برّه أي شجرة .onx)")
        total_files += len(pkg["files"])
        if total_files > MAX_TOTAL_PACKAGE_FILES:
            bad(f"packages list more than the declared "
                f"{MAX_TOTAL_PACKAGE_FILES}-file total limit "
                f"across all packages",
                f"الحزم فيها أكتر من حد الملفات الإجمالي "
                f"المعلن {MAX_TOTAL_PACKAGE_FILES} عبر كل "
                f"الحزم")
        # Every claimed path prefix, files and directories
        # alike, folded the way case/normalization-insensitive
        # filesystems fold: "Sub/helper.onx" beside
        # "sub/other.onx" collides in the directory even
        # though the full entries differ by more than case,
        # and "helper.onx" beside "helper.onx/other.onx"
        # (or "onx.toml/helper.onx" beside the mandatory
        # root onx.toml) names one path as both a file and
        # a directory, which no filesystem can install.
        # The claims live in a component-by-component trie
        # (folded component -> [spelling, is_dir, children]),
        # never in joined prefix strings: joining, normalizing
        # and casefolding every prefix of every entry is
        # quadratic in path depth, so a hostile lock of deep
        # shared prefixes would make validation copy the same
        # prefixes thousands of times.  The trie costs one
        # folded-component lookup per component, linear in
        # the entries as written; a full prefix is spelled
        # out only once, in the diagnostic that refuses it.
        claimed = {}    # folded component -> trie node
        seen_stems = {}  # .onx stem -> first entry (5.4-13)
        for rel, digest in pkg["files"].items():
            # Length first: a hostile entry is refused from
            # its length, before splitting, slicing a stem
            # or quoting it copies megabytes into validation
            # or the diagnostic.
            if not isinstance(rel, str) or not rel or \
                    len(rel) > MAX_PORTABLE_PATH_CHARS:
                bad(f'package "{name}" file entry '
                    f"{_short_repr(rel)} is malformed",
                    f'بند ملف الحزمة "{name}" '
                    f"{_short_repr(rel)} مشوّه")
            parts = rel.split("/")
            stem = parts[-1][:-4] if \
                parts[-1].endswith(".onx") else None
            if "\\" in rel or rel.startswith("/") or \
                    ".." in parts or "" in parts or \
                    "." in parts or \
                    any(part.startswith(".") for part in parts) \
                    or any(not _is_portable_component(part)
                           for part in parts) \
                    or not isinstance(digest, str) or \
                    len(digest) != 64 or \
                    not _SHA_RE.match(digest) or \
                    (rel != MANIFEST_NAME and (
                        stem is None or len(stem) > 64 or
                        not _NAME_RE.match(stem) or
                        stem in _RESERVED_NAMES or
                        stem in stdlib or stem == "main")) or \
                    (rel == MANIFEST_NAME and len(parts) != 1):
                bad(f'package "{name}" file entry '
                    f"{_short_repr(rel)} is malformed",
                    f'بند ملف الحزمة "{name}" '
                    f"{_short_repr(rel)} مشوّه")
            if stem is not None:
                # The same unique-stem rule package_files
                # enforces at lock time, judged from the
                # lock alone: a hand-written lock repeating
                # a stem in another directory is malformed,
                # never a tree verify blesses.
                if stem in seen_stems:
                    bad(f'package "{name}" file entries '
                        f"{_short_repr(seen_stems[stem])} and "
                        f"{_short_repr(rel)} repeat the "
                        f'module stem "{stem}"; a stem is '
                        f"unique inside its package",
                        f'بندا ملفات الحزمة "{name}" '
                        f"{_short_repr(seen_stems[stem])} و"
                        f"{_short_repr(rel)} بيكرروا جذع "
                        f'الوحدة "{stem}"؛ الجذع فريد جوه '
                        f"حزمته")
                seen_stems[stem] = rel
            children = claimed
            for depth, part in enumerate(parts, 1):
                is_dir = depth < len(parts)
                key = unicodedata.normalize(
                    "NFC", part).casefold()
                node = children.get(key)
                if node is None:
                    node = [part, is_dir, {}]
                    children[key] = node
                elif node[1] != is_dir:
                    prefix = "/".join(parts[:depth])
                    bad(
                        f'package "{name}" file entries '
                        f"name {_short_repr(prefix)} as "
                        f"both a file and a directory; no "
                        f"filesystem can install that tree",
                        f'بندا ملفات الحزمة "{name}" '
                        f"بيسمّوا {_short_repr(prefix)} "
                        f"ملفًا ومجلدًا معًا؛ مفيش نظام "
                        f"ملفات يقدر يثبّت الشجرة دي")
                elif node[0] != part:
                    prefix = "/".join(parts[:depth])
                    other_prefix = "/".join(
                        parts[:depth - 1] + [node[0]])
                    bad(f'package "{name}" file entries '
                        f"{_short_repr(other_prefix)} and "
                        f"{_short_repr(prefix)} differ only "
                        f"in letter case or Unicode "
                        f"normalization; on a case- or "
                        f"normalization-insensitive "
                        f"filesystem they are the same path",
                        f'بندا ملفات الحزمة "{name}" '
                        f"{_short_repr(other_prefix)} و"
                        f"{_short_repr(prefix)} بيختلفوا في "
                        f"حالة الأحرف أو تطبيع يونيكود بس؛ "
                        f"على نظام ملفات لا يفرّق الحالة أو "
                        f"التطبيع هما نفس المسار")
                children = node[2]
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


def _verify_lock_full(root, display_root=None,
                      allow_missing_source=False):
    """verify_lock, plus the gate's own expected bytes.

    Returns (root_manifest, root_raw, packages, lock_raw):
    the exact project-manifest and lock bytes this gate
    proved canonical, from inside the comparison itself.
    The build snapshot binds its protected entries to
    these bytes (and to each package's held file bytes),
    so a manifest/lock/package file corrupted after the
    gate -- during compile, generation, the test runner's
    rustc, the tests, or the final rustc -- is detected
    against gate truth and restored or refused, never
    snapshotted as the new truth by a later re-read.
    ``allow_missing_source`` is the verify/check/build
    gate only (owner decision 5.4-12): install passes
    False, so installing still requires every source.
    """
    root_manifest, root_raw, packages, lock_raw = \
        _verify_lock_document(
            root, display_root,
            allow_missing_source=allow_missing_source)
    return root_manifest, root_raw, packages, lock_raw


def verify_lock(root, display_root=None):
    """Compare against the lock; return packages.

    A deleted package source whose installed copy still
    matches the lock byte for byte verifies from the
    installed copy, marked ``source_missing`` on the
    package for the caller to announce (5.4-12); a
    present-but-changed source is tampering exactly as
    before.
    """
    root_manifest, _root_raw, packages, _lock_raw = \
        _verify_lock_document(
            root, display_root, allow_missing_source=True)
    return root_manifest, packages


def _locked_source_state(root_real, source):
    """(missing, absolute spelling) for a locked source.

    Deleted means the directory is gone: no entry at the
    locked path, or a broken link left where it was.  A
    present entry of any other shape -- a file, a FIFO,
    a directory whose manifest vanished -- is not
    "deleted"; the ordinary resolution path judges it
    and refuses it by name.  Inaccessible is not deleted
    either: ``os.path.lexists``/``exists`` answer False
    for a permission error exactly as for absence, so a
    present-but-changed source behind a chmod 000 parent
    used to verify from the installed copy as if deleted.
    Only ENOENT is absence; every other failure to stat
    the locked path (or to follow a link left there) is
    an explicit refusal naming the source, never the
    deleted-source path.
    """
    path = os.path.normpath(os.path.join(
        root_real, *source.split("/")))

    def inaccessible(detail):
        _err("ONX-E7402",
             f'locked package source "{source}" is not '
             f"accessible ({detail}); inaccessible is not "
             f"deleted, so it is not verified from the "
             f"installed copy -- restore access to the "
             f"source, or delete it deliberately, then "
             f"run onx pkg verify again",
             f'مصدر الحزمة المقفول "{source}" مش قابل '
             f"للوصول ({detail})؛ غير القابل للوصول مش "
             f"محذوف، فمش بيتحقق منه من النسخة المثبتة — "
             f"رجّع الوصول للمصدر أو احذفه بقصد وبعدين "
             f"شغّل onx pkg verify تاني",
             "restore access to the package source, or "
             "delete it deliberately, then verify again",
             "رجّع الوصول لمصدر الحزمة أو احذفه بقصد "
             "وبعدين تحقق تاني",
             data={"kind": "source_inaccessible",
                   "source": source})

    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True, path
    except (OSError, ValueError) as e:
        inaccessible(getattr(e, "strerror", None) or
                     type(e).__name__)
    if _stat_is_link(st):
        try:
            os.stat(path)
        except FileNotFoundError:
            return True, path
        except (OSError, ValueError) as e:
            inaccessible(getattr(e, "strerror", None) or
                         type(e).__name__)
    return False, path


def _located_deleted_source(requester_root, dep_path,
                            root_real, target_source):
    """Location a declared path names, source deleted.

    ``realpath`` alone always refused the declared
    broken-link case: a broken link left where the
    source was resolves to its (gone) target, so the
    located path never equalled the locked source and
    the installed copy was never reached, although a
    broken link there is documented as deleted.  This
    walks the declared path component by component
    from the requester's root (the locked lexical
    location itself when the requester is the deleted
    one): an existing link component is followed to
    its real target, exactly as resolution followed
    it at lock time, so a retargeted ancestor still
    locates elsewhere and refuses; a missing
    component, and a broken link occupying the final
    component or a component on the lexical way to
    the locked location, is a placeholder for the
    deleted directory that was there -- its occupant
    name is the location, never its gone target.
    The result is judged against the locked source
    exactly as a present source's realpath is, so a
    tampered locked ``source`` still refuses: the
    declared path, bound by the manifest hash, must
    name that location component by component.
    """
    target_abs = os.path.normpath(os.path.join(
        root_real, *target_source.split("/")))
    components = dep_path.split("/")
    current = requester_root
    index = 0
    hops = 0
    while index < len(components):
        component = components[index]
        if component in ("", "."):
            index += 1
            continue
        if component == "..":
            current = os.path.dirname(current)
            index += 1
            continue
        candidate = os.path.join(current, component)
        try:
            st = os.lstat(candidate)
        except FileNotFoundError:
            # Deleted tail: spelled lexically from here,
            # ``..`` popping placeholder components the
            # same way it popped the real directories.
            current = candidate
            index += 1
            continue
        except (OSError, ValueError):
            break
        if _stat_is_link(st):
            try:
                os.stat(candidate)
            except FileNotFoundError:
                lexical_final = os.path.normpath(
                    os.path.join(
                        candidate,
                        *components[index + 1:]))
                if index == len(components) - 1 or \
                        lexical_final == target_abs:
                    current = candidate
                    index += 1
                    continue
                break
            except (OSError, ValueError):
                break
            hops += 1
            if hops > 40:
                break
            current = os.path.realpath(candidate)
            index += 1
            continue
        current = candidate
        index += 1
    else:
        return os.path.relpath(
            current, root_real).replace(os.sep, "/")
    # A component that could not be judged as a
    # deleted occupant locates by plain realpath,
    # which refuses against the locked source below.
    return os.path.relpath(
        os.path.realpath(os.path.join(
            requester_root, dep_path)),
        root_real).replace(os.sep, "/")


def _verify_lock_missing_sources(root, display_root,
                                 root_snapshot, document,
                                 raw, missing):
    """Lock verification when some sources are deleted.

    Owner decision 5.4-12: the installed copy, hash-
    verified against the lock byte for byte, is enough
    for verify/check/build.  Present sources are still
    resolved and compared exactly as the ordinary path
    compares them -- a present-but-changed source is
    tampering, never papered over by the installed copy.
    The dependency graph is judged from the manifests
    the lock itself binds (the root manifest by its
    locked hash, each package manifest inside its locked
    file hashes, read from the source when present and
    from the verified installed copy when deleted), so a
    declared dependency missing from the lock, a locked
    package nothing declares, a version disagreement and
    a cycle are all explicit, exactly as resolution
    refuses them.  A deleted package's held bytes are
    its verified installed bytes and its ``root`` is the
    installed root, so every downstream fingerprint and
    snapshot binds the tree actually being compiled;
    ``source_missing`` marks it for announcement.
    """
    display = os.path.join(display_root, LOCK_NAME)
    root_manifest, root_raw = load_manifest(
        root, display_root)
    locked_root = document["root"]
    if locked_root.get("manifest_sha256") != \
            _sha256(root_raw) or \
            locked_root.get("name") != \
            root_manifest["name"] or \
            locked_root.get("version") != \
            root_manifest["version"]:
        _err("ONX-E7401",
             f"{MANIFEST_NAME} changed since {LOCK_NAME} was "
             f"written (stale lock); run onx pkg lock to "
             f"update it deliberately -- builds never "
             f"re-resolve silently",
             f"{MANIFEST_NAME} اتغيّر من ساعة ما {LOCK_NAME} "
             f"اتكتب (قفل قديم)؛ شغّل onx pkg lock لتحديثه "
             f"بقصد — البناء مش بيحلّ من جديد بصمت",
             "run onx pkg lock",
             "شغّل onx pkg lock", file=display)
    if locked_root.get("edition") != \
            root_manifest["edition"] or \
            [pkg["name"] for pkg in document["packages"]] != \
            sorted(pkg["name"]
                   for pkg in document["packages"]) or \
            raw != _lock_bytes(document):
        _err("ONX-E7402",
             f"{LOCK_NAME} is not the canonical form onx "
             f"pkg lock writes (its root entry, package "
             f"order or formatting differs); nothing is "
             f"repaired silently -- restore the deleted "
             f"source and run onx pkg lock deliberately",
             f"{LOCK_NAME} مش بالصيغة القياسية اللي onx pkg "
             f"lock بيكتبها (بند الجذر أو ترتيب الحزم أو "
             f"التنسيق مختلف)؛ مفيش إصلاح صامت — رجّع "
             f"المصدر المحذوف وشغّل onx pkg lock بقصد",
             "restore the source, then run onx pkg lock "
             "deliberately",
             "رجّع المصدر وبعدين شغّل onx pkg lock بقصد",
             file=display)
    root_real = os.path.realpath(root)
    budget = {"files": 0, "bytes": 0, "components": 0}
    packages = []
    bound_trees = []  # (path, fingerprint, listing, raw_limit)
    for entry in document["packages"]:
        name = entry["name"]
        if name not in missing:
            _gone, source_abs = _locked_source_state(
                root_real, entry["source"])
            source_root = os.path.realpath(source_abs)
            if os.path.relpath(
                    source_root, root_real).replace(
                        os.sep, "/") != entry["source"]:
                _err("ONX-E7402",
                     f'package "{name}" source location '
                     f'changed since {LOCK_NAME} was '
                     f'written: locked source '
                     f'"{entry["source"]}" now resolves '
                     f"elsewhere; nothing is repaired "
                     f"silently, run onx pkg lock "
                     f"deliberately if the move was "
                     f"intended",
                     f'مكان مصدر الحزمة "{name}" اتغيّر من '
                     f'ساعة ما {LOCK_NAME} اتكتب: المصدر '
                     f'المقفول "{entry["source"]}" بقى بيتحل '
                     f"لمكان تاني؛ مفيش إصلاح صامت، شغّل "
                     f"onx pkg lock بقصد لو النقل كان "
                     f"مقصودًا",
                     "run onx pkg lock deliberately if "
                     "the move was intended",
                     "شغّل onx pkg lock بقصد لو النقل كان "
                     "مقصودًا",
                     file=display, data={"package": name})
            source_fingerprints = {
                "": _path_fingerprint(
                    source_root, listing=True),
                LOCK_NAME: _path_fingerprint(
                    os.path.join(source_root, LOCK_NAME),
                    raw_limit=MAX_LOCK_BYTES),
                MANIFEST_NAME: _path_fingerprint(
                    os.path.join(source_root,
                                 MANIFEST_NAME)),
            }
            manifest, manifest_raw = load_manifest(
                source_root, entry["source"])
            inventory_fingerprints = {}
            files = package_files(
                source_root, name, budget=budget,
                fingerprints=inventory_fingerprints,
                root_real=source_root)
            source_fingerprints.update(
                inventory_fingerprints)
            file_hashes = {rel: _sha256(data)
                           for rel, data in
                           sorted(files.items())}
            if manifest["name"] != name or \
                    manifest["version"] != \
                    entry["version"] or \
                    files.get(MANIFEST_NAME) != \
                    manifest_raw or \
                    file_hashes != entry["files"]:
                _err("ONX-E7402",
                     f'package "{name}" does not match '
                     f"{LOCK_NAME}: a source file or the "
                     f"lock itself changed after locking "
                     f"(hash mismatch); nothing is "
                     f"re-fetched or repaired silently -- "
                     f"restore the bytes or run onx pkg "
                     f"lock deliberately",
                     f'الحزمة "{name}" مش مطابقة لـ'
                     f"{LOCK_NAME}: ملف مصدر أو القفل نفسه "
                     f"اتغيّر بعد القفل (بصمة مش مطابقة)؛ "
                     f"مفيش إعادة جلب ولا إصلاح صامت — "
                     f"رجّع البايتات أو شغّل onx pkg lock "
                     f"بقصد",
                     "restore the original bytes, or run "
                     "onx pkg lock deliberately",
                     "رجّع البايتات الأصلية أو شغّل onx pkg "
                     "lock بقصد",
                     file=display, data={"package": name})
            for rel, fingerprint in \
                    source_fingerprints.items():
                bound_trees.append((
                    source_root if rel == "" else
                    os.path.join(
                        source_root,
                        *rel.rstrip("/").split("/")),
                    fingerprint,
                    rel == "" or rel.endswith("/"),
                    MAX_LOCK_BYTES
                    if rel == LOCK_NAME else None))
            packages.append({
                "name": name,
                "version": entry["version"],
                "source": entry["source"],
                "root": source_root,
                "manifest": manifest,
                "files": files,
                "file_hashes": file_hashes,
                "digest": entry["sha256"],
                "source_fingerprints":
                    source_fingerprints,
            })
            continue
        installed_root = os.path.join(
            root, INSTALL_DIR, name)
        if _is_link(installed_root) or \
                not os.path.isdir(installed_root):
            _err("ONX-E7402",
                 f'package "{name}" source '
                 f'"{entry["source"]}" is deleted and '
                 f"its installed copy is missing or not "
                 f"a real directory, so nothing verified "
                 f"remains to build against; restore the "
                 f"source, then run onx pkg lock and "
                 f"onx pkg install",
                 f'مصدر الحزمة "{name}" ‏'
                 f'"{entry["source"]}" محذوف ونسختها '
                 f"المثبتة مفقودة أو مش مجلد حقيقي، فمفيش "
                 f"حاجة متحقق منها للبناء ضدها؛ رجّع "
                 f"المصدر وبعدين شغّل onx pkg lock و"
                 f"onx pkg install",
                 "restore the package source, then run "
                 "onx pkg lock and onx pkg install",
                 "رجّع مصدر الحزمة وبعدين شغّل onx pkg "
                 "lock وonx pkg install",
                 file=display, data={"package": name})
        installed_real = os.path.realpath(installed_root)
        bound_trees.append((
            installed_real,
            _path_fingerprint(installed_real,
                              listing=True),
            True, None))
        bound_trees.append((
            os.path.join(installed_real, LOCK_NAME),
            _path_fingerprint(
                os.path.join(installed_real, LOCK_NAME),
                raw_limit=MAX_LOCK_BYTES),
            False, MAX_LOCK_BYTES))
        files = {}
        package_bytes = 0
        for rel in sorted(entry["files"]):
            limit = MAX_MANIFEST_BYTES \
                if rel == MANIFEST_NAME else MAX_FILE_BYTES
            bound_trees.append((
                os.path.join(installed_real,
                             *rel.split("/")),
                _path_fingerprint(os.path.join(
                    installed_real, *rel.split("/"))),
                False, None))
            data = _read_package_file(
                installed_root, rel, name, limit,
                root_real=installed_real)
            if data is None or \
                    _sha256(data) != entry["files"][rel]:
                _err("ONX-E7402",
                     f'package "{name}" source '
                     f'"{entry["source"]}" is deleted '
                     f"and its installed file \"{rel}\" "
                     f"is missing or does not match "
                     f"{LOCK_NAME} (hash mismatch); "
                     f"nothing verified remains to build "
                     f"against -- restore the source, "
                     f"then run onx pkg lock and onx pkg "
                     f"install",
                     f'مصدر الحزمة "{name}" ‏'
                     f'"{entry["source"]}" محذوف وملفها '
                     f'المثبت "{rel}" مفقود أو مش مطابق '
                     f"لـ{LOCK_NAME} (بصمة مش مطابقة)؛ "
                     f"مفيش حاجة متحقق منها للبناء ضدها — "
                     f"رجّع المصدر وبعدين شغّل onx pkg "
                     f"lock وonx pkg install",
                     "restore the package source, then "
                     "run onx pkg lock and onx pkg "
                     "install",
                     "رجّع مصدر الحزمة وبعدين شغّل onx "
                     "pkg lock وonx pkg install",
                     file=display, data={"package": name})
            package_bytes += len(data)
            budget["bytes"] += len(data)
            budget["files"] += 1
            if package_bytes > MAX_PACKAGE_BYTES or \
                    budget["bytes"] > \
                    MAX_TOTAL_PACKAGE_BYTES or \
                    budget["files"] > \
                    MAX_TOTAL_PACKAGE_FILES:
                _err("ONX-E7401",
                     f'installed package "{name}" '
                     f"exceeds the declared package "
                     f"limits ({MAX_PACKAGE_BYTES} bytes "
                     f"per package, "
                     f"{MAX_TOTAL_PACKAGE_BYTES} bytes "
                     f"and {MAX_TOTAL_PACKAGE_FILES} "
                     f"files total across all packages)",
                     f'الحزمة المثبتة "{name}" عدّت حدود '
                     f"الحزم المعلنة "
                     f"({MAX_PACKAGE_BYTES} بايت لكل "
                     f"حزمة، {MAX_TOTAL_PACKAGE_BYTES} "
                     f"بايت و{MAX_TOTAL_PACKAGE_FILES} "
                     f"ملف إجمالًا عبر كل الحزم)",
                     "restore the source and split the "
                     "package",
                     "رجّع المصدر وقسّم الحزمة",
                     data={"package": name})
            files[rel] = data
        try:
            manifest_text = files[MANIFEST_NAME].decode(
                "utf-8")
        except UnicodeDecodeError:
            _manifest_err(
                f'installed package "{name}" '
                f"{MANIFEST_NAME} is not valid UTF-8",
                f"{MANIFEST_NAME} الحزمة المثبتة "
                f'"{name}" مش UTF-8 صالحًا',
                os.path.join(installed_root,
                             MANIFEST_NAME))
        if manifest_text.startswith("\ufeff"):
            manifest_text = manifest_text[1:]
        manifest = parse_manifest(
            manifest_text,
            os.path.join(display_root, INSTALL_DIR,
                         name, MANIFEST_NAME))
        if manifest["name"] != name or \
                manifest["version"] != entry["version"]:
            _err("ONX-E7402",
                 f'installed package "{name}" manifest '
                 f"does not match {LOCK_NAME}; nothing "
                 f"is repaired silently -- restore the "
                 f"source and run onx pkg lock",
                 f'بيان الحزمة المثبتة "{name}" مش مطابق '
                 f"لـ{LOCK_NAME}؛ مفيش إصلاح صامت — رجّع "
                 f"المصدر وشغّل onx pkg lock",
                 "restore the source, then run onx pkg "
                 "lock",
                 "رجّع المصدر وبعدين شغّل onx pkg lock",
                 file=display, data={"package": name})
        packages.append({
            "name": name,
            "version": entry["version"],
            "source": entry["source"],
            "root": installed_real,
            "manifest": manifest,
            "files": files,
            "file_hashes": dict(entry["files"]),
            "digest": entry["sha256"],
            "source_fingerprints": {},
            "source_missing": True,
        })
    # The graph the locked manifests declare must be
    # exactly the locked set: every declared dependency
    # locked at the declared version, every locked
    # package reachable from the root, no cycle.  Every
    # target's location is judged against its locked
    # source, deleted ones included: the declaring
    # manifest's locked hash binds the declared path, so
    # the location that path names -- resolved through
    # the ancestors that still exist, the deleted tail
    # spelled lexically -- must be exactly the locked
    # ``source``.  Skipping deleted targets let a
    # tampered canonical ``source`` (``../../etc``)
    # verify from the installed copy once the real
    # source was gone.
    by_name = {pkg["name"]: pkg for pkg in packages}
    requesters = [(root_manifest["name"], root_real,
                   root_manifest["dependencies"])]
    for pkg in packages:
        if pkg.get("source_missing"):
            _gone, requester_root = _locked_source_state(
                root_real, pkg["source"])
        else:
            requester_root = pkg["root"]
        requesters.append(
            (pkg["name"], requester_root,
             pkg["manifest"]["dependencies"]))
    graph = {}
    for requester, requester_root, deps in requesters:
        graph.setdefault(requester, [])
        for dep in deps:
            target = by_name.get(dep["name"])
            if target is None or \
                    target["version"] != dep["version"]:
                _err("ONX-E7402",
                     f'"{requester}" declares dependency '
                     f'"{dep["name"]}" {dep["version"]} '
                     f"which {LOCK_NAME} does not lock "
                     f"at that version; the lock is stale "
                     f"or tampered and nothing is "
                     f"re-resolved silently -- restore "
                     f"any deleted source and run onx "
                     f"pkg lock deliberately",
                     f'"{requester}" معلن اعتماد '
                     f'"{dep["name"]}" {dep["version"]} '
                     f"و{LOCK_NAME} مش قافله بالإصدار ده؛ "
                     f"القفل قديم أو متعبث فيه ومفيش حلّ "
                     f"صامت — رجّع أي مصدر محذوف وشغّل "
                     f"onx pkg lock بقصد",
                     "restore any deleted source, then "
                     "run onx pkg lock deliberately",
                     "رجّع أي مصدر محذوف وبعدين شغّل onx "
                     "pkg lock بقصد",
                     file=display,
                     data={"package": dep["name"]})
            graph[requester].append(dep["name"])
            # Present or deleted, the declared path must
            # name the locked source.  A present target
            # locates by realpath; a deleted one by the
            # component walk in _located_deleted_source,
            # where existing ancestors keep their real
            # meaning and a broken link left where the
            # source was occupies its locked location
            # instead of resolving to its gone target.
            if target.get("source_missing"):
                located = _located_deleted_source(
                    requester_root, dep["path"],
                    root_real, target["source"])
            else:
                located = os.path.relpath(
                    os.path.realpath(os.path.join(
                        requester_root, dep["path"])),
                    root_real).replace(os.sep, "/")
            if located != target["source"] and not (
                    os.name == "nt" and
                    located.casefold() ==
                    target["source"].casefold()):
                _err("ONX-E7402",
                     f'package "{dep["name"]}" '
                     f"source location changed since "
                     f"{LOCK_NAME} was written: "
                     f'locked source '
                     f'"{target["source"]}" but '
                     f'"{requester}" declares path '
                     f'"{dep["path"]}", which '
                     f'resolves to "{located}"'
                     + (" (the source is deleted, so "
                        "its location is judged "
                        "lexically against the "
                        "declared path)"
                        if target.get("source_missing")
                        else "")
                     + "; nothing is repaired silently",
                     f'مكان مصدر الحزمة '
                     f'"{dep["name"]}" اتغيّر من ساعة '
                     f"ما {LOCK_NAME} اتكتب: المصدر "
                     f'المقفول "{target["source"]}" بس '
                     f'"{requester}" معلن مسار '
                     f'"{dep["path"]}" وبيتحل '
                     f'لـ"{located}"'
                     + (" (المصدر محذوف، فمكانه بيتحكم "
                        "معجميًا ضد المسار المعلن)"
                        if target.get("source_missing")
                        else "")
                     + "؛ مفيش إصلاح صامت",
                     "restore the source, then run "
                     "onx pkg lock deliberately if "
                     "the move was intended",
                     "رجّع المصدر وبعدين شغّل onx pkg "
                     "lock بقصد لو النقل كان مقصودًا",
                     file=display,
                     data={"package": dep["name"]})
    reachable = set()
    queue = collections.deque(
        dep["name"]
        for dep in root_manifest["dependencies"])
    while queue:
        name = queue.popleft()
        if name in reachable:
            continue
        reachable.add(name)
        queue.extend(graph.get(name, []))
    if reachable != set(by_name):
        extra = sorted(set(by_name) - reachable)
        _err("ONX-E7402",
             f"{LOCK_NAME} locks package(s) "
             f"{_display_list(extra)} that no manifest "
             f"declares; the lock is stale or tampered "
             f"and nothing is repaired silently -- "
             f"restore any deleted source and run onx "
             f"pkg lock deliberately",
             f"{LOCK_NAME} قافل حزم "
             f"{_display_list(extra)} مفيش بيان معلنها؛ "
             f"القفل قديم أو متعبث فيه ومفيش إصلاح صامت "
             f"— رجّع أي مصدر محذوف وشغّل onx pkg lock "
             f"بقصد",
             "restore any deleted source, then run "
             "onx pkg lock deliberately",
             "رجّع أي مصدر محذوف وبعدين شغّل onx pkg "
             "lock بقصد", file=display)
    state = {}
    for start_node in sorted(graph):
        if state.get(start_node, 0) != 0:
            continue
        stack = [(start_node,
                  iter(graph.get(start_node, [])))]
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
                         "break the cycle by moving the "
                         "shared code into its own package",
                         "اكسر الدورة بنقل الكود المشترك "
                         "لحزمة لوحده",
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
    # Final confirmation, twice, bound bytes last in
    # each cycle like the ordinary path: a source
    # reappearing, a present source or installed file
    # moving, or the root/manifest/lock changing during
    # the check refuses instead of blessing a tree that
    # moved while it was verified.
    for _cycle in range(2):
        _check_project_root_identity(
            root, root_snapshot, display_root)
        for pkg in packages:
            if pkg.get("source_missing"):
                gone, _path = _locked_source_state(
                    root_real, pkg["source"])
                if not gone:
                    _err("ONX-E7402",
                         f'package "{pkg["name"]}" source '
                         f"reappeared during package "
                         f"verification; refusing to "
                         f"bless a tree that moved while "
                         f"it was being verified -- run "
                         f"onx pkg verify again",
                         f'مصدر الحزمة "{pkg["name"]}" ظهر '
                         f"تاني أثناء التحقق من الحزم؛ رفض "
                         f"اعتماد شجرة اتحرّكت أثناء التحقق "
                         f"منها — شغّل onx pkg verify تاني",
                         "run onx pkg verify again",
                         "شغّل onx pkg verify تاني",
                         file=display,
                         data={"package": pkg["name"]})
        for path, fingerprint, listing, raw_limit in \
                bound_trees:
            if _path_fingerprint(
                    path, listing=listing,
                    raw_limit=raw_limit) != fingerprint:
                _err("ONX-E7402",
                     "protected package content changed "
                     "during package verification; "
                     "refusing to bless a tree that "
                     "moved while it was being verified "
                     "-- run onx pkg verify again",
                     "محتوى حزم محمي اتغيّر أثناء التحقق "
                     "من الحزم؛ رفض اعتماد شجرة اتحرّكت "
                     "أثناء التحقق منها — شغّل onx pkg "
                     "verify تاني",
                     "run onx pkg verify again",
                     "شغّل onx pkg verify تاني",
                     file=display)
        if not _bound_raw_intact(root, root_raw, raw):
            _err("ONX-E7402",
                 f"{MANIFEST_NAME}/{LOCK_NAME} changed "
                 f"during package verification; "
                 f"refusing to bless a tree that moved "
                 f"while it was being verified -- run "
                 f"onx pkg verify again",
                 f"{MANIFEST_NAME}/{LOCK_NAME} اتغيّر "
                 f"أثناء التحقق من الحزم؛ رفض اعتماد "
                 f"شجرة اتحرّكت أثناء التحقق منها — "
                 f"شغّل onx pkg verify تاني",
                 "run onx pkg verify again",
                 "شغّل onx pkg verify تاني",
                 file=display)
    return root_manifest, root_raw, packages, raw


def _verify_lock_document(root, display_root=None,
                          allow_missing_source=False):
    """Resolve and compare against the lock; return packages.

    A changed manifest is a stale lock (E7401, run pkg lock);
    anything else differing -- a source byte, a lock byte --
    is tampering (E7402) and is never repaired silently.
    The project root's own directory identity is snapshotted
    around the whole check, so a root swapped for an
    identical copy during resolution / the lock read (and
    swapped back) is refused instead of blessing one tree
    while the caller goes on to read another.  With
    ``allow_missing_source`` (verify/check/build only), a
    deleted source whose installed copy matches the lock
    verifies from that copy instead (5.4-12); the peek
    that detects deletion swallows its own failures and
    falls through to the ordinary path, so every other
    diagnostic keeps its existing shape and precedence.
    """
    root, display_root = _normalize_roots(root, display_root)
    root_snapshot = _project_root_identity(root)
    if allow_missing_source:
        peek = None
        try:
            document, raw = read_lock(root, display_root)
            root_real = os.path.realpath(root)
            missing = {
                entry["name"]
                for entry in document["packages"]
                if _locked_source_state(
                    root_real, entry["source"])[0]}
            if missing:
                peek = (document, raw, missing)
        except PackageError as e:
            # An inaccessible locked source is an explicit
            # refusal, not a peek failure to fall through
            # from: the ordinary path would misname it
            # (or, behind permissions, never see the
            # change it hides).
            if (e.data or {}).get("kind") == \
                    "source_inaccessible":
                raise
            peek = None
        if peek is not None:
            document, raw, missing = peek
            return _verify_lock_missing_sources(
                root, display_root, root_snapshot,
                document, raw, missing)
    root_manifest, root_raw, packages = resolve(root, display_root)
    document, raw = read_lock(root, display_root)
    expected = lock_document(root_manifest, root_raw, packages)
    display = os.path.join(display_root, LOCK_NAME)
    if document == expected:
        if raw == _lock_bytes(expected):
            # Final confirmation, twice: root identity
            # was the last step, so a lock corrupted
            # during it returned success beside junk.
            # Each cycle ends by comparing the bound
            # manifest/lock bytes against the disk, so
            # corruption during any earlier step of a
            # cycle is refused here, in the API itself.
            for _cycle in range(2):
                _check_project_root_identity(
                    root, root_snapshot, display_root)
                if not _bound_raw_intact(
                        root, root_raw, raw):
                    _err("ONX-E7402",
                         f"{MANIFEST_NAME}/{LOCK_NAME} "
                         f"changed during package "
                         f"verification; refusing to "
                         f"bless a tree that moved while "
                         f"it was being verified -- run "
                         f"onx pkg verify again",
                         f"{MANIFEST_NAME}/{LOCK_NAME} "
                         f"اتغيّر أثناء التحقق من الحزم؛ "
                         f"رفض اعتماد شجرة اتحرّكت أثناء "
                         f"التحقق منها — شغّل onx pkg "
                         f"verify تاني",
                         "run onx pkg verify again",
                         "شغّل onx pkg verify تاني",
                         file=display)
            return root_manifest, root_raw, packages, raw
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
            old, new = locked.get(name), current.get(name)
            if old is not None and new is not None and \
                    old["source"] != new["source"] and \
                    {k: v for k, v in old.items()
                     if k != "source"} == \
                    {k: v for k, v in new.items()
                     if k != "source"}:
                # Same version, same file hashes, only the
                # resolved source directory moved -- the
                # package was relocated and a symlink left
                # pointing at it, or a link in its path was
                # retargeted at an identical copy.  Calling
                # that a hash mismatch sends the user hunting
                # changed bytes that never changed.
                _err("ONX-E7402",
                     f'package "{name}" source location '
                     f'changed since {LOCK_NAME} was written: '
                     f'locked source "{old["source"]}" now '
                     f'resolves to "{new["source"]}" (the '
                     f"package was moved, or a symlink in "
                     f"its path was retargeted); its version "
                     f"and file hashes are unchanged, so this "
                     f"is not a hash mismatch -- nothing is "
                     f"repaired silently, run onx pkg lock "
                     f"deliberately if the move was intended",
                     f'مكان مصدر الحزمة "{name}" اتغيّر من '
                     f'ساعة ما {LOCK_NAME} اتكتب: المصدر '
                     f'المقفول "{old["source"]}" بقى بيتحل '
                     f'لـ"{new["source"]}" (الحزمة اتنقلت، أو '
                     f"رابط رمزي في مسارها اتوجّه لمكان تاني)؛ "
                     f"إصدارها وبصمات ملفاتها زي ما هي، فدي مش "
                     f"بصمة مش مطابقة — مفيش إصلاح صامت، شغّل "
                     f"onx pkg lock بقصد لو النقل كان مقصودًا",
                     "run onx pkg lock deliberately if the "
                     "move was intended",
                     "شغّل onx pkg lock بقصد لو النقل كان "
                     "مقصودًا",
                     file=display, data={"package": name})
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
    if locked == current:
        # Every package entry matches by name -- same
        # versions, sources and file hashes -- so only
        # the lock's own content shape moved: the
        # packages list order (or another top-level lock
        # field) is not the canonical form pkg lock
        # writes.  Calling that a hash mismatch sends
        # the user hunting changed bytes that never
        # changed.
        _err("ONX-E7402",
             f"{LOCK_NAME} content is not in the canonical "
             f"form onx pkg lock writes (the packages are "
             f"listed in a different order, or another lock "
             f"field differs); every package version, "
             f"source and file hash still matches, so this "
             f"is not a hash mismatch -- nothing is "
             f"repaired silently, run onx pkg lock "
             f"deliberately to rewrite it",
             f"محتوى {LOCK_NAME} مش بالصيغة القياسية اللي "
             f"onx pkg lock بيكتبها (الحزم مترتبة بترتيب "
             f"مختلف، أو حقل قفل تاني مختلف)؛ إصدار ومصدر "
             f"وبصمات ملفات كل حزمة لسه مطابقة، فدي مش "
             f"بصمة مش مطابقة — مفيش إصلاح صامت، شغّل "
             f"onx pkg lock بقصد لإعادة كتابته",
             "run onx pkg lock deliberately",
             "شغّل onx pkg lock بقصد", file=display)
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

def _supports_dir_fd():
    """dir_fd + O_NOFOLLOW traversal is available here.

    A platform property, spelled without comparing the
    identity of os.open/os.mkdir/... against
    os.supports_dir_fd: those functions may legitimately
    be wrapped (a test simulating a race), and wrapping
    one must not silently demote the traversal to the
    path-based fallback.  POSIX platforms with O_NOFOLLOW
    offer dir_fd for open/mkdir/unlink/rmdir/stat;
    Windows offers neither O_NOFOLLOW nor dir_fd.
    """
    return hasattr(os, "O_NOFOLLOW") and \
        bool(os.supports_dir_fd)


def _entry_identity(rel, kind, st):
    """One inventoried tree entry, fingerprint-tuple shape.

    Permission bits, mtime and ctime ride along: the
    previous packages base's fingerprint entry
    normalizes times away (the post-move inventory must
    still match), so install separately records the
    base's full identity/xattrs, and the staged entries
    are re-baselined after writing (see
    _refresh_created), so a chmod round-trip, utime or
    setxattr of ``.onx/packages`` itself is named.
    """
    return (rel, kind, st.st_size, st.st_mtime_ns, st.st_ino,
            st.st_ctime_ns, stat.S_IMODE(st.st_mode),
            st.st_nlink)


def _write_tree(staging, packages, created=None,
                staging_fd=None):
    """Write the staged tree under ``staging``; explicit failures.

    Every component is created exclusively and refused if
    it already exists: directories with mkdir relative to
    their parent (a directory this call already created is
    re-opened and its inode re-verified, never re-created
    or trusted by name), files with
    O_NOFOLLOW|O_CREAT|O_EXCL relative to their parent
    directory descriptor, so a component swapped for a
    symlink or junction between staging creation and the
    write -- or a pre-existing file, hard link included,
    planted in the fresh staging tree -- is refused by
    name instead of followed, truncated or overwritten
    outside the staging tree.  The staging root itself is
    opened O_NOFOLLOW and its inode pinned across files,
    each parent descriptor closed as soon as its child is
    open, so a deep tree holds at most two descriptors.
    Where dir_fd/O_NOFOLLOW do not exist (Windows), the
    same exclusive creation is done by path with a link
    (symlink or junction) and inode check on every
    component before descending; O_CREAT|O_EXCL still
    refuses every pre-existing file there.  Creation
    modes are capped (directories 0o755, files 0o644,
    the umask only ever stricter): requesting the
    usual 0o777/0o666 left a world-writable installed
    tree under a umask of 0.  The mode argument is
    ignored on Windows, so the cap costs nothing there.

    ``created`` collects (rel, kind, size, mtime, inode,
    ctime, mode, nlink) for exactly the directories and
    files this call created, in creation order and including a
    file whose write then failed, so cleanup can delete
    precisely those entries item by item
    (_remove_bare_tree) instead of recursively deleting
    whatever the staging tree happens to hold by then.
    Permissions or a full disk mid-staging is a package
    diagnostic naming the package file, never a raw
    OSError traceback; the caller removes staging and the
    previous tree stays untouched.
    """
    if created is None:
        created = []
    use_fd = _supports_dir_fd()
    created_dirs = {}       # rel -> inode of the dir we made
    root_ino = [None]

    def close_handle(handle):
        if use_fd and handle is not None:
            try:
                os.close(handle)
            except OSError:
                pass

    def open_root():
        if use_fd:
            # The pinned staging descriptor when install
            # holds one: writing never re-resolves the
            # staging path spelling, so a .onx component
            # swapped after staging creation cannot
            # redirect the staged tree outside.
            fd = os.dup(staging_fd) \
                if staging_fd is not None else os.open(
                    staging,
                    os.O_RDONLY | os.O_NOFOLLOW |
                    getattr(os, "O_DIRECTORY", 0) |
                    getattr(os, "O_CLOEXEC", 0))
            try:
                st = os.fstat(fd)
            except BaseException:
                close_handle(fd)
                raise
            if not stat.S_ISDIR(st.st_mode):
                close_handle(fd)
                raise OSError(
                    errno.ENOTDIR,
                    "the staging tree is not a directory")
            if root_ino[0] is None:
                root_ino[0] = st.st_ino
            elif st.st_ino != root_ino[0]:
                close_handle(fd)
                raise OSError(
                    errno.ELOOP,
                    "the staging tree changed while writing it")
            return fd
        if _is_link(staging) or not os.path.isdir(staging):
            raise OSError(
                errno.ELOOP,
                "the staging tree is a symlink/junction or "
                "not a directory")
        st = os.lstat(staging)
        if root_ino[0] is None:
            root_ino[0] = st.st_ino
        elif st.st_ino != root_ino[0]:
            raise OSError(
                errno.ELOOP,
                "the staging tree changed while writing it")
        return staging

    def descend(parent, component, rel):
        """Child directory handle, created exclusively.

        A component this call already created is re-opened
        O_NOFOLLOW and must still be that same directory
        (same inode); a component it did not create must
        not exist at all -- mkdir refuses a pre-existing
        directory, file, symlink or junction alike.
        """
        if rel in created_dirs:
            if use_fd:
                child = os.open(
                    component,
                    os.O_RDONLY | os.O_NOFOLLOW |
                    getattr(os, "O_DIRECTORY", 0) |
                    getattr(os, "O_CLOEXEC", 0),
                    dir_fd=parent)
                try:
                    st = os.fstat(child)
                except BaseException:
                    close_handle(child)
                    raise
            else:
                child = os.path.join(parent, component)
                if _is_link(child):
                    raise OSError(
                        errno.ELOOP,
                        "a staging directory became a "
                        "symlink/junction while writing")
                st = os.lstat(child)
            if not stat.S_ISDIR(st.st_mode) or \
                    st.st_ino != created_dirs[rel]:
                close_handle(child)
                raise OSError(
                    errno.ELOOP,
                    "a staging directory changed while "
                    "writing it")
            return child
        if use_fd:
            os.mkdir(component, 0o755, dir_fd=parent)
            child = os.open(
                component,
                os.O_RDONLY | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_CLOEXEC", 0),
                dir_fd=parent)
            try:
                st = os.fstat(child)
            except BaseException:
                close_handle(child)
                raise
        else:
            child = os.path.join(parent, component)
            os.mkdir(child, 0o755)
            if _is_link(child):
                raise OSError(
                    errno.ELOOP,
                    "a staging directory became a "
                    "symlink/junction while writing")
            st = os.lstat(child)
        if not stat.S_ISDIR(st.st_mode):
            close_handle(child)
            raise OSError(
                errno.ENOTDIR,
                "a staging component is not a directory")
        created_dirs[rel] = st.st_ino
        created.append(_entry_identity(rel, "dir", st))
        return child

    def create_file(parent, component, rel, raw):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | \
            getattr(os, "O_BINARY", 0) | \
            getattr(os, "O_CLOEXEC", 0) | \
            getattr(os, "O_NOFOLLOW", 0)
        if use_fd:
            fd = os.open(component, flags, 0o644,
                         dir_fd=parent)
        else:
            fd = os.open(os.path.join(parent, component),
                         flags, 0o644)
        try:
            # Recorded before the bytes are written, so a
            # write that fails halfway still leaves cleanup
            # an exact inventory of what to remove.
            created.append(_entry_identity(
                rel, "file", os.fstat(fd)))
            with open(fd, "wb") as f:
                fd = None
                f.write(raw)
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def detail_of(e):
        if getattr(e, "errno", None) == errno.EEXIST:
            return ("already exists in the staging tree; "
                    "refusing to overwrite, truncate or "
                    "follow a pre-existing entry")
        return getattr(e, "strerror", None) or \
            type(e).__name__

    # One current-directory handle is carried across
    # files (sorted, so consecutive files share their
    # prefix): descending only the components that
    # differ and ascending through ".." from the pinned
    # child, verifying each ancestor inode.  Re-walking
    # from the staging root per file is quadratic in
    # depth for a deep tree; this pays one open per
    # trie edge and holds one descriptor.
    current = {"handle": None, "components": []}

    def ascend(handle, components):
        """Parent handle of components, inode-verified."""
        if use_fd:
            parent = os.open(
                "..",
                os.O_RDONLY | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_CLOEXEC", 0),
                dir_fd=handle)
            try:
                st = os.fstat(parent)
            except BaseException:
                close_handle(parent)
                raise
            close_handle(handle)
            rel = "/".join(components[:-1])
            expected = created_dirs[rel] if rel \
                else root_ino[0]
            if not stat.S_ISDIR(st.st_mode) or \
                    st.st_ino != expected:
                close_handle(parent)
                raise OSError(
                    errno.ELOOP,
                    "a staging directory changed while "
                    "writing it")
            return parent
        parent = os.path.dirname(handle)
        if _is_link(parent):
            raise OSError(
                errno.ELOOP,
                "a staging directory became a "
                "symlink/junction while writing")
        return parent

    def write_components(components, raw):
        """Create dirs components[:-1], then file or None."""
        dirs = components[:-1]
        try:
            if current["handle"] is None:
                current["handle"] = open_root()
                current["components"] = []
            shared = 0
            while shared < len(dirs) and \
                    shared < len(current["components"]) and \
                    dirs[shared] == \
                    current["components"][shared]:
                shared += 1
            while len(current["components"]) > shared:
                current["handle"] = ascend(
                    current["handle"],
                    current["components"])
                current["components"].pop()
            for component in dirs[shared:]:
                rel = "/".join(
                    current["components"] + [component])
                child = descend(current["handle"],
                                component, rel)
                close_handle(current["handle"])
                current["handle"] = child
                current["components"].append(component)
            if raw is not None:
                rel = "/".join(dirs + [components[-1]])
                create_file(current["handle"],
                            components[-1], rel, raw)
        except BaseException:
            close_handle(current["handle"])
            current["handle"] = None
            current["components"] = []
            raise

    try:
        # The packages directory exists even with zero
        # locked packages, created exclusively like every
        # component.
        detail = None
        try:
            write_components(["packages", None], None)
        except OSError as e:
            detail = detail_of(e)
        if detail is not None:
            _write_err('the staging tree in ".onx"',
                       'شجرة المرحلة في ".onx"', detail)
        for pkg in packages:
            for rel, raw in sorted(pkg["files"].items()):
                detail = None
                try:
                    write_components(
                        ["packages", pkg["name"]] +
                        rel.split("/"), raw)
                except OSError as e:
                    detail = detail_of(e)
                if detail is not None:
                    _write_err(
                        f'staged package "{pkg["name"]}" file '
                        f'"{rel}"',
                        f'ملف الحزمة المرحلية "{pkg["name"]}" '
                        f'"{rel}"', detail,
                        data={"package": pkg["name"]})
    finally:
        close_handle(current["handle"])
        current["handle"] = None


def _remove_bare_tree_by_path(tree, entries,
                             exact_files=False,
                             refuse_xattrs=False):
    """Delete exactly ``entries`` under ``tree``, item by item.

    No recursive delete and no enumeration-driven delete:
    the only names ever unlinked are the inventoried
    ``entries`` ((rel, kind, size, mtime, inode, ctime,
    nlink) tuples, as _write_tree records for staging and
    _inventory_packages_base fingerprints for the previous
    tree), deepest first, each reached by dir_fd traversal
    with O_NOFOLLOW on the tree root and every parent
    component, its identity re-verified immediately before
    its own unlink/rmdir.  A symlink or junction swapped
    in for a component is refused, never followed, so
    nothing outside the tree can be deleted through it;
    content added after the inventory is never enumerated
    and never deleted -- it keeps its parent directory
    non-empty, the removal stops, and the tree is left in
    place for the caller to name.  All entries are
    verified before anything is deleted, so one changed
    entry preserves the whole tree instead of half of it.

    With ``exact_files`` (the previous tree: somebody's
    installed packages) a file must match its fingerprint
    exactly -- size, mtime, inode, ctime, mode and
    nlink -- and a missing entry is a change, not a pass.  Without it
    (our own staging tree) a file must still be the inode
    we created, but its bytes may have been mutated by
    the language check that then failed, and an entry
    already gone (the packages directory after a
    successful swap) is simply absent.  Directory identity
    is the inode (plus its mode in exact mode): deleting
    children changes a directory's own mtime/ctime, never
    its inode or mode.

    Returns True only when the tree root itself is gone.
    Any refusal or OS error returns False with whatever
    remains left exactly as found; the caller names the
    leftover tree, never orphans it silently.  Where
    dir_fd/O_NOFOLLOW do not exist (Windows), each item
    is still deleted bare, by path, only after a link
    (symlink or junction) and identity check on it and
    every parent component.
    """
    if not os.path.lexists(tree):
        return True
    if _is_link(tree) or not os.path.isdir(tree):
        return False
    # One entry per rel, bounded like every enumeration.
    unique = {}
    for entry in entries:
        unique.setdefault(entry[0], entry)
    if len(unique) > MAX_TREE_ENTRIES + \
            MAX_TOTAL_PACKAGE_FILES:
        return False
    ordered = sorted(
        unique.values(),
        key=lambda entry: (-entry[0].count("/"), entry[0]))
    use_fd = _supports_dir_fd()
    try:
        root_ino = os.lstat(tree).st_ino
    except (OSError, ValueError):
        return False
    if refuse_xattrs and _has_refused_xattrs(tree):
        return False

    def open_root():
        if use_fd:
            fd = os.open(
                tree,
                os.O_RDONLY | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_CLOEXEC", 0))
            try:
                st = os.fstat(fd)
            except BaseException:
                os.close(fd)
                raise
            if not stat.S_ISDIR(st.st_mode) or \
                    st.st_ino != root_ino:
                os.close(fd)
                raise OSError(errno.ELOOP, "tree changed")
            return fd
        if _is_link(tree) or \
                os.lstat(tree).st_ino != root_ino:
            raise OSError(errno.ELOOP, "tree changed")
        return tree

    def close_handle(handle):
        if use_fd and handle is not None:
            try:
                os.close(handle)
            except OSError:
                pass

    def parent_handle(components):
        """Handle of components' parent dir, root-pinned."""
        handle = open_root()
        try:
            for component in components[:-1]:
                if use_fd:
                    child = os.open(
                        component,
                        os.O_RDONLY | os.O_NOFOLLOW |
                        getattr(os, "O_DIRECTORY", 0) |
                        getattr(os, "O_CLOEXEC", 0),
                        dir_fd=handle)
                else:
                    child = os.path.join(handle, component)
                    if not os.path.lexists(child):
                        # A missing intermediate component is
                        # absence, not a swap: after the swap
                        # the staged packages tree has moved
                        # out of staging, so every entry under
                        # it is already gone (CI run 88: this
                        # raised ELOOP, verify refused the
                        # whole cleanup, and every Windows
                        # install left its staging tree named
                        # as an orphan).  verify/delete decide
                        # by mode -- absent in staging mode, a
                        # change in exact mode -- exactly as
                        # the dir_fd traversal's FileNotFound
                        # from os.open does.
                        raise FileNotFoundError(
                            errno.ENOENT, "tree entry gone",
                            child)
                    if _is_link(child) or \
                            not os.path.isdir(child):
                        raise OSError(
                            errno.ELOOP, "tree changed")
                close_handle(handle)
                handle = child
        except BaseException:
            close_handle(handle)
            raise
        return handle

    def entry_stat(handle, component):
        if use_fd:
            return os.stat(component, dir_fd=handle,
                           follow_symlinks=False)
        path = os.path.join(handle, component)
        if _is_link(path):
            raise OSError(errno.ELOOP, "tree changed")
        return os.lstat(path)

    def matches(entry, st):
        _rel, kind, size, mtime, ino, ctime, mode, \
            nlink = entry
        if st.st_ino != ino:
            return False
        if kind == "dir":
            # Exact mode binds a directory's mode too: a
            # chmod between inventory and deletion is a
            # changed tree, preserved and named.  Staging
            # cleanup keeps inode-only directory identity
            # (our own tree, deleted either way).
            return stat.S_ISDIR(st.st_mode) and (
                not exact_files
                or stat.S_IMODE(st.st_mode) == mode)
        if not stat.S_ISREG(st.st_mode):
            return False
        if not exact_files:
            return True
        return (st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                stat.S_IMODE(st.st_mode),
                st.st_nlink) == (size, mtime, ctime, mode,
                                 nlink)

    def verify(entry):
        """True: present and identical; False: refuse all.

        A missing entry is identical-enough only in
        staging mode (see the docstring); in exact mode
        it is a changed tree.
        """
        components = entry[0].split("/")
        handle = None
        try:
            handle = parent_handle(components)
            st = entry_stat(handle, components[-1])
        except (FileNotFoundError, NotADirectoryError):
            return not exact_files
        except (OSError, ValueError):
            return False
        try:
            if not matches(entry, st):
                return False
            if refuse_xattrs:
                if use_fd:
                    return not _has_refused_xattrs(
                        name=components[-1],
                        dir_fd=handle)
                return not _has_refused_xattrs(
                    os.path.join(handle, components[-1]))
            return True
        finally:
            close_handle(handle)

    # Verify everything before deleting anything: one
    # changed or added-under entry preserves the tree.
    for entry in ordered:
        if not verify(entry):
            return False

    for entry in ordered:
        components = entry[0].split("/")
        handle = None
        try:
            handle = parent_handle(components)
            st = entry_stat(handle, components[-1])
            if not matches(entry, st):
                return False
            if refuse_xattrs and (
                    _has_refused_xattrs(
                        name=components[-1],
                        dir_fd=handle)
                    if use_fd else _has_refused_xattrs(
                        os.path.join(
                            handle, components[-1]))):
                return False
            if use_fd:
                if entry[1] == "dir":
                    os.rmdir(components[-1], dir_fd=handle)
                else:
                    os.unlink(components[-1], dir_fd=handle)
            else:
                path = os.path.join(handle, components[-1])
                if entry[1] == "dir":
                    os.rmdir(path)
                else:
                    os.unlink(path)
        except (FileNotFoundError, NotADirectoryError):
            # The entry (or a parent component of it, as
            # with the packages directory after a
            # successful swap) is already gone: a change
            # in exact mode, simply absent in staging mode.
            if exact_files:
                return False
            continue
        except (OSError, ValueError):
            return False
        finally:
            close_handle(handle)

    # The root itself, bare: only if it is still the same
    # directory and now empty.  Unknown content added at
    # any point keeps it non-empty and named by the caller.
    parent = os.path.dirname(tree) or "."
    name = os.path.basename(tree)
    if not name:
        return False
    try:
        if use_fd:
            fd = os.open(
                parent,
                os.O_RDONLY | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_CLOEXEC", 0))
            try:
                st = os.stat(name, dir_fd=fd,
                             follow_symlinks=False)
                if not stat.S_ISDIR(st.st_mode) or \
                        st.st_ino != root_ino:
                    return False
                if refuse_xattrs and \
                        _has_refused_xattrs(
                            name=name, dir_fd=fd):
                    return False
                os.rmdir(name, dir_fd=fd)
            finally:
                os.close(fd)
        else:
            if _is_link(tree) or \
                    os.lstat(tree).st_ino != root_ino:
                return False
            if refuse_xattrs and \
                    _has_refused_xattrs(tree):
                return False
            os.rmdir(tree)
    except (OSError, ValueError):
        return False
    return not os.path.lexists(tree)


def _remove_bare_tree(tree, entries, exact_files=False,
                      parent_fd=None, refuse_xattrs=False):
    """Delete exactly ``entries`` under ``tree``, item by item.

    The descriptor traversal visits each trie node once
    per pass -- verify everything, then delete deepest
    first -- descending with O_NOFOLLOW relative to the
    current directory descriptor and ascending through
    ``..`` from the pinned child, verifying the parent
    inode it lands on.  Reaching every entry by walking
    its components from the root (the path fallback
    below, kept for Windows) is quadratic in depth for a
    deep tree: a 1024-deep chain paid ~500k opens.  Here
    a deep chain pays a constant number of opens per
    entry and holds one descriptor at a time.  Semantics
    are _remove_bare_tree_by_path's exactly: only the
    inventoried entries are ever unlinked, identity is
    re-verified immediately before each unlink, unknown
    content is never enumerated or deleted and keeps the
    tree in place to be named, and ``exact_files``
    distinguishes the previous tree from our staging.
    ``parent_fd``, when the caller holds the pinned .onx
    descriptor, roots the traversal and the final rmdir
    in it, so the tree is removed from the directory
    install pinned, not from wherever its path spelling
    resolves by cleanup time.  An entry with rel ``.``
    fingerprints the tree root itself (the possibly
    empty packages base) and is verified, never unlinked
    as a child.  With ``refuse_xattrs`` (orphan staging
    recovery) any extended attribute on the root or an
    entry -- checked at inventory, again in the verify
    pass, and again immediately before each unlink --
    preserves the tree instead of deleting an entry
    this tool never wrote.
    """
    if not _supports_dir_fd():
        return _remove_bare_tree_by_path(
            tree,
            [entry for entry in entries
             if entry[0] not in ("", ".")],
            exact_files, refuse_xattrs=refuse_xattrs)
    unique = {}
    for entry in entries:
        unique.setdefault(entry[0], entry)
    if len(unique) > MAX_TREE_ENTRIES + \
            MAX_TOTAL_PACKAGE_FILES:
        return False
    root_entry = unique.pop(".", None)
    unique.pop("", None)
    # Component trie of the inventoried entries.
    root_node = {"name": "", "entry": root_entry,
                 "children": {}, "ino": None}
    for entry in unique.values():
        node = root_node
        for component in entry[0].split("/"):
            node = node["children"].setdefault(
                component,
                {"name": component, "entry": None,
                 "children": {}, "ino": None})
        node["entry"] = entry

    name = os.path.basename(tree)
    if not name:
        return False
    try:
        if parent_fd is not None:
            root_ino = os.stat(
                name, dir_fd=parent_fd,
                follow_symlinks=False).st_ino
        elif os.path.lexists(tree):
            if _is_link(tree) or not os.path.isdir(tree):
                return False
            root_ino = os.lstat(tree).st_ino
        else:
            return True
    except (FileNotFoundError, NotADirectoryError):
        return not exact_files
    except (OSError, ValueError):
        return False
    root_node["ino"] = root_ino

    def matches(entry, st):
        _rel, kind, size, mtime, ino, ctime, mode, \
            nlink = entry
        if st.st_ino != ino:
            return False
        if kind == "dir":
            # Exact mode binds a directory's mode too: a
            # chmod between inventory and deletion is a
            # changed tree, preserved and named.  Staging
            # cleanup keeps inode-only directory identity
            # (our own tree, deleted either way).
            return stat.S_ISDIR(st.st_mode) and (
                not exact_files
                or stat.S_IMODE(st.st_mode) == mode)
        if not stat.S_ISREG(st.st_mode):
            return False
        if not exact_files:
            return True
        return (st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                stat.S_IMODE(st.st_mode),
                st.st_nlink) == (size, mtime, ctime, mode,
                                 nlink)

    def open_root():
        flags = os.O_RDONLY | os.O_NOFOLLOW | \
            getattr(os, "O_DIRECTORY", 0) | \
            getattr(os, "O_CLOEXEC", 0)
        if parent_fd is not None:
            return os.open(name, flags, dir_fd=parent_fd)
        return os.open(tree, flags)

    def traverse(delete):
        """One pass over the trie; False preserves the rest."""
        try:
            fd = open_root()
        except (FileNotFoundError, NotADirectoryError):
            return not exact_files
        except (OSError, ValueError):
            return False
        try:
            root_st = os.fstat(fd)
            if not stat.S_ISDIR(root_st.st_mode) or \
                    root_st.st_ino != root_ino:
                return False
            if root_entry is not None and \
                    not matches(root_entry, root_st):
                return False
            if refuse_xattrs and \
                    _has_refused_xattrs(fd=fd):
                return False
            stack = [(root_node, iter(sorted(
                root_node["children"].values(),
                key=lambda node: node["name"])))]
            while stack:
                node, children = stack[-1]
                child = next(children, None)
                if child is None:
                    stack.pop()
                    if not stack:
                        break
                    parent = stack[-1][0]
                    # Ascend from the pinned child; the
                    # directory landed on must be the
                    # parent inode recorded on the way
                    # down, never wherever a swapped tree
                    # now sits.
                    try:
                        parent_fd_now = os.open(
                            "..",
                            os.O_RDONLY | os.O_NOFOLLOW |
                            getattr(os, "O_DIRECTORY", 0) |
                            getattr(os, "O_CLOEXEC", 0),
                            dir_fd=fd)
                    except (OSError, ValueError):
                        return False
                    os.close(fd)
                    fd = parent_fd_now
                    if os.fstat(fd).st_ino != parent["ino"]:
                        return False
                    if delete and node["entry"] is not None:
                        try:
                            st = os.stat(
                                node["name"], dir_fd=fd,
                                follow_symlinks=False)
                        except (FileNotFoundError,
                                NotADirectoryError):
                            if exact_files:
                                return False
                            continue
                        except (OSError, ValueError):
                            return False
                        if not matches(node["entry"], st):
                            return False
                        if refuse_xattrs and \
                                _has_refused_xattrs(
                                    name=node["name"],
                                    dir_fd=fd):
                            return False
                        try:
                            os.rmdir(node["name"],
                                     dir_fd=fd)
                        except (OSError, ValueError):
                            return False
                    continue
                try:
                    st = os.stat(child["name"], dir_fd=fd,
                                 follow_symlinks=False)
                except (FileNotFoundError,
                        NotADirectoryError):
                    # Missing: a change in exact mode,
                    # simply absent (subtree included) in
                    # staging mode.
                    if exact_files:
                        return False
                    continue
                except (OSError, ValueError):
                    return False
                if child["entry"] is not None and \
                        not matches(child["entry"], st):
                    return False
                if refuse_xattrs and \
                        _has_refused_xattrs(
                            name=child["name"], dir_fd=fd):
                    return False
                child["ino"] = st.st_ino
                if child["children"]:
                    if not stat.S_ISDIR(st.st_mode):
                        return False
                    try:
                        child_fd = os.open(
                            child["name"],
                            os.O_RDONLY | os.O_NOFOLLOW |
                            getattr(os, "O_DIRECTORY", 0) |
                            getattr(os, "O_CLOEXEC", 0),
                            dir_fd=fd)
                    except (OSError, ValueError):
                        return False
                    os.close(fd)
                    fd = child_fd
                    if os.fstat(fd).st_ino != child["ino"]:
                        return False
                    stack.append((child, iter(sorted(
                        child["children"].values(),
                        key=lambda node: node["name"]))))
                elif delete and child["entry"] is not None:
                    try:
                        if child["entry"][1] == "dir":
                            os.rmdir(child["name"],
                                     dir_fd=fd)
                        else:
                            os.unlink(child["name"],
                                      dir_fd=fd)
                    except (FileNotFoundError,
                            NotADirectoryError):
                        if exact_files:
                            return False
                    except (OSError, ValueError):
                        return False
            return True
        except (OSError, ValueError):
            return False
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    # Verify everything before deleting anything: one
    # changed entry preserves the whole tree.
    if not traverse(delete=False):
        return False
    if not traverse(delete=True):
        return False
    # The root itself, bare: still the same directory,
    # now empty, removed from its pinned parent when the
    # caller holds one.
    try:
        if parent_fd is not None:
            st = os.stat(name, dir_fd=parent_fd,
                         follow_symlinks=False)
            if not stat.S_ISDIR(st.st_mode) or \
                    st.st_ino != root_ino:
                return False
            if refuse_xattrs and _has_refused_xattrs(
                    name=name, dir_fd=parent_fd):
                return False
            os.rmdir(name, dir_fd=parent_fd)
            try:
                os.stat(name, dir_fd=parent_fd,
                        follow_symlinks=False)
            except (FileNotFoundError, NotADirectoryError):
                return True
            return False
        parent = os.path.dirname(tree) or "."
        fd = os.open(
            parent,
            os.O_RDONLY | os.O_NOFOLLOW |
            getattr(os, "O_DIRECTORY", 0) |
            getattr(os, "O_CLOEXEC", 0))
        try:
            st = os.stat(name, dir_fd=fd,
                         follow_symlinks=False)
            if not stat.S_ISDIR(st.st_mode) or \
                    st.st_ino != root_ino:
                return False
            if refuse_xattrs and _has_refused_xattrs(
                    name=name, dir_fd=fd):
                return False
            os.rmdir(name, dir_fd=fd)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return False
    return not os.path.lexists(tree)


def _expected_dirs(file_hashes, refuse=None):
    """Directory prefixes of the locked files, linear-ish.

    Sorted entries share their prefixes: each distinct
    directory string is built once by extending the shared
    prefix of the previous entry, never by joining every
    prefix of every entry (quadratic in depth for a lock
    of deep shared paths, the _validate_lock trap again).
    The retained prefixes charge the declared
    MAX_PACKAGE_DIR_CHARS character budget as they are
    built (``refuse`` raises the caller's diagnostic past
    it): a lock of long-name paths amplifies a bounded
    lock into tens of millions of prefix characters, and
    that refusal must land while building, not after the
    whole set is retained beside found_dirs.
    """
    dirs = set()
    total_chars = 0
    previous_parts = []
    prefixes = []       # prefixes[i] for previous_parts[:i+1]
    for rel in sorted(file_hashes):
        parts = rel.split("/")[:-1]
        shared = 0
        while shared < len(parts) and \
                shared < len(previous_parts) and \
                parts[shared] == previous_parts[shared]:
            shared += 1
        del prefixes[shared:]
        for part in parts[shared:]:
            prefixes.append(
                part if not prefixes
                else prefixes[-1] + "/" + part)
            if prefixes[-1] not in dirs:
                total_chars += len(prefixes[-1])
                if total_chars > MAX_PACKAGE_DIR_CHARS \
                        and refuse is not None:
                    refuse()
            dirs.add(prefixes[-1])
        previous_parts = parts
    return dirs


def _installed_files(root, packages):
    """Compare .onx against the lock exactly, extras included.

    Zero locked packages is not a free pass: anything inside
    ``.onx`` other than the (possibly empty) ``packages``
    directory our install writes -- a stray package, a file,
    an empty directory, a leftover staging link -- is
    unexpected content verify names and refuses.  The
    accepted zero-package shapes are declared equivalent:
    no ``.onx`` at all, an empty ``.onx``, and
    ``.onx/packages`` present but empty (the shape install
    writes) all verify; install from any of them succeeds
    and leaves the last shape.  Inside a
    package, extra empty directories count as changed just
    like extra files.  Installed files are hash-streamed
    under the declared per-file limit, enforced from size
    first, and under the declared total across all
    packages; unexpected extra files are named without
    being read at all.  Enumeration is bounded, bound to
    each directory's pinned identity (see _walk_bounded),
    and an unreadable directory or file is an explicit
    diagnostic, never a bare permission traceback in
    check/build.
    """
    root = _normalize_root(root)
    onx_dir = os.path.join(root, ".onx")
    base = os.path.join(root, INSTALL_DIR)

    def pinned_listdir(components, path, what_en, what_ar):
        # Enumeration bound to the pinned directory: the
        # listing is taken by path, so its identity is
        # checked against the descriptor chain from the
        # project root (see _listdir_bounded) -- a .onx or
        # packages component swapped for a link to an
        # identical tree outside cannot hide the real
        # tree's extra entries behind its listing.
        def pin_failed(e):
            _err("ONX-E7402",
                 f"{what_en} is missing or a "
                 f"symlink/junction; run onx pkg install",
                 f"{what_ar} مفقود أو رابط رمزي؛ شغّل "
                 f"onx pkg install",
                 "run onx pkg install",
                 "شغّل onx pkg install")
        with _pinned_dir(root, components,
                         on_error=pin_failed) as fd:
            return _listdir_bounded(
                path, "ONX-E7402", what_en, what_ar,
                root_fd=fd)

    if os.path.lexists(onx_dir):
        if _is_link(onx_dir) or not os.path.isdir(onx_dir):
            _err("ONX-E7402",
                 '".onx" in the project is a symlink/junction or not a '
                 "directory; refusing to trust an installed "
                 "tree reached through it",
                 '".onx" في المشروع رابط رمزي أو junction أو مش مجلد؛ رفض '
                 "الثقة في شجرة مثبتة بتوصل من خلاله",
                 "replace .onx with a real directory, then run "
                 "onx pkg install",
                 "استبدل .onx بمجلد حقيقي وبعدين شغّل "
                 "onx pkg install")
        onx_entries = pinned_listdir(
            [".onx"], onx_dir, '".onx"', '".onx"')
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
            if _is_link(base) or not os.path.isdir(base):
                _err("ONX-E7402",
                     f"{INSTALL_DIR} exists but is a symlink/junction "
                     f"or not a directory, while {LOCK_NAME} "
                     f"locks zero packages; refusing unverified "
                     f"content",
                     f"{INSTALL_DIR} موجود بس رابط رمزي أو مش "
                     f"مجلد، و{LOCK_NAME} قافل صفر حزم؛ رفض "
                     f"محتوى غير متحقق منه",
                     "remove it deliberately, then run "
                     "onx pkg install",
                     "شيله بقصد وبعدين شغّل onx pkg install")
            entries = pinned_listdir(
                [".onx", "packages"], base,
                "installed packages", "الحزم المثبتة")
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
    if _is_link(base):
        # A link to an identical copy is still a link:
        # naming it "missing" sent the user to install
        # over a tree that is present but reached through
        # a symlink/junction verify must not trust.
        _err("ONX-E7402",
             f"{INSTALL_DIR} is a symlink/junction, not a "
             f"real installed tree; refusing to trust an "
             f"installed tree reached through a link -- "
             f"replace it with a real directory, then run "
             f"onx pkg install deliberately",
             f"{INSTALL_DIR} رابط رمزي أو junction، مش شجرة "
             f"مثبتة حقيقية؛ رفض الثقة في شجرة مثبتة بتوصل "
             f"من خلال رابط — استبدله بمجلد حقيقي وبعدين "
             f"شغّل onx pkg install بقصد",
             "replace .onx/packages with a real directory, "
             "then run onx pkg install",
             "استبدل .onx/packages بمجلد حقيقي وبعدين شغّل "
             "onx pkg install")
    if not os.path.isdir(base):
        if os.path.lexists(base):
            # Present but not a directory (a FIFO, device
            # or regular file): naming it "missing" sent
            # the user to an install that refuses to
            # delete it, in a loop.
            _err("ONX-E7402",
                 f"{INSTALL_DIR} exists but is not a "
                 f"directory; refusing to trust it as an "
                 f"installed tree -- remove it deliberately, "
                 f"then run onx pkg install",
                 f"{INSTALL_DIR} موجود بس مش مجلد؛ رفض الثقة "
                 f"فيه كشجرة مثبتة — شيله بقصد وبعدين شغّل "
                 f"onx pkg install",
                 "remove it deliberately, then run "
                 "onx pkg install",
                 "شيله بقصد وبعدين شغّل onx pkg install")
        _err("ONX-E7401",
             f"packages are locked but not installed "
             f"({INSTALL_DIR} is missing); run onx pkg install "
             f"(builds never install silently)",
             f"الحزم مقفولة بس مش مثبتة ({INSTALL_DIR} مفقود)؛ "
             f"شغّل onx pkg install (البناء مش بيثبّت بصمت)",
             "run onx pkg install",
             "شغّل onx pkg install")
    expected = {pkg["name"]: pkg for pkg in packages}
    entries = pinned_listdir(
        [".onx", "packages"], base,
        "installed packages", "الحزم المثبتة")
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
    installed_bytes = 0
    walk_budget = {"entries": 0}
    # One locked-file character budget for the whole
    # verification, shared by every package (see
    # _charge_file_chars): resetting it per package let
    # each package spend the declared total again.
    file_budget = {"file_chars": 0}
    for name, pkg in sorted(expected.items()):
        pkg_root = os.path.join(base, name)
        if _is_link(pkg_root) or not os.path.isdir(pkg_root):
            if os.path.lexists(pkg_root):
                # Present but a link or not a directory
                # (FIFO/device/file): install preserves
                # it, so "missing; run install" loops.
                _err("ONX-E7402",
                     f'installed package "{name}" exists '
                     f"but is a symlink/junction or not a "
                     f"directory; refusing to trust it -- "
                     f"remove it deliberately, then run "
                     f"onx pkg install",
                     f'الحزمة المثبتة "{name}" موجودة بس رابط '
                     f"رمزي أو مش مجلد؛ رفض الثقة فيها — شيلها "
                     f"بقصد وبعدين شغّل onx pkg install",
                     "remove it deliberately, then run "
                     "onx pkg install",
                     "شيلها بقصد وبعدين شغّل onx pkg install",
                     data={"package": name})
            _err("ONX-E7402",
                 f'installed package "{name}" is missing; '
                 f"run onx pkg install",
                 f'الحزمة المثبتة "{name}" مفقودة؛ '
                 f"شغّل onx pkg install",
                 "run onx pkg install",
                 "شغّل onx pkg install", data={"package": name})
        # Hash relative to the package root pinned by
        # descriptor chain from the project root: a
        # .onx/packages/<name> component swapped for a
        # link to an identical tree outside is refused,
        # never hashed as the installed package.
        def pin_failed(e, name=name):
            _err("ONX-E7402",
                 f'installed package "{name}" is missing or a '
                 f"symlink/junction; run onx pkg install",
                 f'الحزمة المثبتة "{name}" مفقودة أو رابط رمزي؛ '
                 f"شغّل onx pkg install",
                 "run onx pkg install",
                 "شغّل onx pkg install", data={"package": name})
        with _pinned_dir(root, [".onx", "packages", name],
                         on_error=pin_failed) as pkg_fd:
            def expected_too_large(name=name):
                _err("ONX-E7402",
                     f'installed package "{name}" locked '
                     f"directory paths carry more than "
                     f"the declared "
                     f"{MAX_PACKAGE_DIR_CHARS} path "
                     f"characters in total; refusing "
                     f"before materializing them all -- "
                     f"run onx pkg install deliberately",
                     f'مسارات مجلدات الحزمة المثبتة '
                     f'"{name}" المقفولة شايلة أكتر من '
                     f"حد حروف المسار المعلن "
                     f"{MAX_PACKAGE_DIR_CHARS} حرف "
                     f"إجمالًا؛ رفض قبل تجسيدها كلها — "
                     f"شغّل onx pkg install بقصد",
                     "run onx pkg install deliberately",
                     "شغّل onx pkg install بقصد",
                     data={"package": name})
            expected_dirs = _expected_dirs(
                pkg["file_hashes"],
                refuse=expected_too_large)
            found = {}
            found_dirs = set()
            pending_rels = {}
            extras_sample = []
            extras_count = 0
            entry_kinds = {}
            for dirpath, dirnames, filenames, walk_node in _walk_bounded(
                    pkg_root, "ONX-E7402",
                    f'installed package "{name}"',
                    f'الحزمة المثبتة "{name}"',
                    budget=walk_budget, root_fd=pkg_fd,
                    entry_kinds_out=entry_kinds):
                dir_rel, dir_depth = _walk_dir_rel(
                    pending_rels, walk_node, ("", 0))
                for dirname in dirnames:
                    # Depth/character budget before rel is
                    # built or retained in found_dirs: a
                    # planted comb (deep, or shallow with
                    # long names) is refused early, not
                    # after quadratic path materialization.
                    if _charge_dir_components(
                            walk_budget, dir_depth + 1,
                            _child_rel_len(dir_rel, dirname)):
                        _err("ONX-E7402",
                             f'installed package "{name}" '
                             f"directory paths carry more "
                             f"than the declared "
                             f"{MAX_PACKAGE_DIR_COMPONENTS} "
                             f"path components or "
                             f"{MAX_PACKAGE_DIR_CHARS} path "
                             f"characters in total; "
                             f"refusing unverified content "
                             f"before materializing their "
                             f"relative paths -- run onx pkg "
                             f"install deliberately",
                             f'مسارات مجلدات الحزمة المثبتة '
                             f'"{name}" شايلة أكتر من حد '
                             f"مكونات/حروف المسار المعلن "
                             f"{MAX_PACKAGE_DIR_COMPONENTS} "
                             f"مكوّن / "
                             f"{MAX_PACKAGE_DIR_CHARS} حرف "
                             f"إجمالًا؛ رفض محتوى غير متحقق "
                             f"قبل تجسيد مساراته النسبية — "
                             f"شغّل onx pkg install بقصد",
                             "run onx pkg install "
                             "deliberately",
                             "شغّل onx pkg install بقصد",
                             data={"package": name})
                    full = os.path.join(dirpath, dirname)
                    rel = _child_rel(dir_rel, dirname)
                    pending_rels[(id(walk_node),
                                  dirname)] = \
                        (rel, dir_depth + 1)
                    kind = entry_kinds.get(dirname)
                    if kind[0] if kind is not None else \
                            _is_link(full):
                        _err("ONX-E7402",
                             f'installed package "{name}" contains '
                             f'symlinked/junction directory "{rel}"; refusing '
                             f"unverified code",
                             f'الحزمة المثبتة "{name}" فيها مجلد رابط '
                             f'رمزي "{rel}"؛ رفض كود غير متحقق منه',
                             "run onx pkg install",
                             "شغّل onx pkg install",
                             data={"package": name})
                    found_dirs.add(rel)
                for filename in filenames:
                    full = os.path.join(dirpath, filename)
                    rel_len = _child_rel_len(
                        dir_rel, filename)
                    rel = _child_rel(dir_rel, filename)
                    if rel not in pkg["file_hashes"]:
                        # Unexpected extra: named as changed
                        # below without its bytes being
                        # read.  Its path length charges
                        # the shared extra-file budget
                        # before the path is retained, and
                        # only a bounded sample (the
                        # diagnostic's own display cap) is
                        # kept -- the rest are counted, so
                        # a comb of extras is refused at
                        # the declared limit instead of
                        # being retained and sorted whole.
                        extras_count += 1
                        if _charge_file_chars(
                                walk_budget, rel_len,
                                extra=True):
                            _err("ONX-E7402",
                                 f'installed package '
                                 f'"{name}" contains '
                                 f"unexpected extra files "
                                 f"whose paths carry more "
                                 f"than the declared "
                                 f"{MAX_PACKAGE_DIR_CHARS} "
                                 f"path characters in "
                                 f"total (first extras: "
                                 f"{_display_list(extras_sample)}); "
                                 f"refusing unverified "
                                 f"content before "
                                 f"materializing every "
                                 f"extra path -- run onx "
                                 f"pkg install deliberately",
                                 f'الحزمة المثبتة "{name}" '
                                 f"فيها ملفات زائدة غير "
                                 f"متوقعة مساراتها شايلة "
                                 f"أكتر من حد حروف المسار "
                                 f"المعلن "
                                 f"{MAX_PACKAGE_DIR_CHARS} "
                                 f"حرف إجمالًا؛ رفض محتوى "
                                 f"غير متحقق منه قبل تجسيد "
                                 f"كل مسار زائد — شغّل onx "
                                 f"pkg install بقصد",
                                 "run onx pkg install "
                                 "deliberately",
                                 "شغّل onx pkg install بقصد",
                                 data={"package": name})
                        if len(extras_sample) < 50:
                            extras_sample.append(rel)
                        continue
                    if _charge_file_chars(
                            file_budget, rel_len):
                        _err("ONX-E7402",
                             f'installed package "{name}" '
                             f"locked file paths carry "
                             f"more than the declared "
                             f"{MAX_LOCKED_FILE_CHARS} path "
                             f"characters in total across "
                             f"all packages; refusing "
                             f"unverified content before "
                             f"materializing them all -- "
                             f"run onx pkg install "
                             f"deliberately",
                             f'مسارات ملفات الحزمة المثبتة '
                             f'"{name}" المقفولة شايلة أكتر '
                             f"من حد حروف المسار المعلن "
                             f"{MAX_LOCKED_FILE_CHARS} حرف "
                             f"إجمالًا عبر كل الحزم؛ رفض "
                             f"محتوى غير متحقق منه قبل "
                             f"تجسيدها كلها — شغّل "
                             f"onx pkg install بقصد",
                             "run onx pkg install "
                             "deliberately",
                             "شغّل onx pkg install بقصد",
                             data={"package": name})
                    limit = MAX_MANIFEST_BYTES \
                        if rel == MANIFEST_NAME else MAX_FILE_BYTES
                    try:
                        st = os.lstat(full)
                    except (OSError, ValueError) as e:
                        _err("ONX-E7402",
                             f'cannot read installed package '
                             f'"{name}" file "{rel}" '
                             f"({getattr(e, 'strerror', None) or type(e).__name__})",
                             f'مش قادر يقرأ ملف الحزمة المثبتة '
                             f'"{name}" ‏"{rel}" '
                             f"({getattr(e, 'strerror', None) or type(e).__name__})",
                             "fix the file's permissions, then "
                             "run onx pkg verify",
                             "صلّح صلاحيات الملف وبعدين شغّل "
                             "onx pkg verify",
                             data={"package": name,
                                   "kind": "unreadable"})
                    if stat.S_ISREG(st.st_mode) and \
                            st.st_size <= limit and \
                            installed_bytes + st.st_size \
                            > MAX_TOTAL_PACKAGE_BYTES:
                        _err("ONX-E7402",
                             f'installed packages exceed the '
                             f"declared {MAX_TOTAL_PACKAGE_BYTES}"
                             f"-byte total limit across all "
                             f"packages; content was tampered with "
                             f"after install and the excess was "
                             f"refused from its size, without "
                             f"being read",
                             f"الحزم المثبتة عدّت حد الإجمالي المعلن "
                             f"{MAX_TOTAL_PACKAGE_BYTES} بايت عبر "
                             f"كل الحزم؛ محتوى اتعبث فيه بعد "
                             f"التثبيت والزيادة اترفضت من حجمها من "
                             f"غير ما تتقرأ",
                             "run onx pkg install deliberately",
                             "شغّل onx pkg install بقصد",
                             data={"package": name})
                    try:
                        digest, size = _hash_regular_file(
                            pkg_root, rel, rel, limit,
                            code="ONX-E7402", root_fd=pkg_fd)
                    except PackageError as e:
                        if e.data.get("kind") == "unreadable":
                            # A permission error is named as
                            # itself, never a bare traceback and
                            # never disguised as a hash change.
                            raise
                        # Oversize or non-regular installed
                        # content is a changed entry, named below
                        # with the rest, not a separate path.
                        found[rel] = _CHANGED
                        continue
                    installed_bytes += size
                    found[rel] = digest
            changed = sorted(
                rel for rel in set(found) | set(pkg["file_hashes"])
                if found.get(rel) != pkg["file_hashes"].get(rel))
            changed += sorted(extras_sample)
            # Extras past the sample are counted, not
            # listed; the count rides beside the display
            # list so its cap cannot hide it (60 extras
            # used to read as 50 plus "and 1 more").
            hidden_extras = extras_count - len(extras_sample)
            changed += sorted(
                rel + "/" for rel in found_dirs - expected_dirs)
            changed += sorted(
                rel + "/" for rel in expected_dirs - found_dirs)
            if changed:
                _err("ONX-E7402",
                     f'installed package "{name}" does not match '
                     f'{LOCK_NAME} (changed: '
                     f'{_display_changed(changed, hidden_extras)}); '
                     f"content was tampered with after install "
                     f"and nothing is "
                     f"repaired silently -- run onx pkg install "
                     f"deliberately",
                     f'الحزمة المثبتة "{name}" مش مطابقة لـ'
                     f'{LOCK_NAME} (اتغيّر: '
                     f'{_display_changed(changed, hidden_extras)})؛ '
                     f'محتوى اتعبث فيه '
                     f"بعد التثبيت ومفيش إصلاح صامت — شغّل "
                     f"onx pkg install بقصد",
                     "run onx pkg install deliberately",
                     "شغّل onx pkg install بقصد",
                     data={"package": name})
    # The base and .onx listings are taken again after
    # every package walk: an extra entry planted (or a
    # component swapped and restored) while hashing was
    # under way is named here, not left beside a verified
    # tree because the first listing predated it.
    if pinned_listdir([".onx", "packages"], base,
                      "installed packages",
                      "الحزم المثبتة") != entries or \
            pinned_listdir([".onx"], onx_dir,
                           '".onx"', '".onx"') != \
            ["packages"]:
        _err("ONX-E7402",
             f"{INSTALL_DIR} changed during verification "
             f"(its entries moved while the installed tree "
             f"was being hashed); refusing to build against "
             f"a tree that moved during verification -- "
             f"run onx pkg verify again",
             f"{INSTALL_DIR} اتغيّر أثناء التحقق (مداخله "
             f"اتحرّكت أثناء بصم الشجرة المثبتة)؛ رفض "
             f"البناء ضد شجرة اتحرّكت أثناء التحقق — "
             f"شغّل onx pkg verify تاني",
             "run onx pkg verify again",
             "شغّل onx pkg verify تاني")


def module_map(root, packages, base=None):
    """{package name: entry module path} under an install base."""
    root = _normalize_root(root)
    base = base or os.path.join(root, INSTALL_DIR)
    return {pkg["name"]: os.path.join(base, pkg["name"],
                                      pkg["name"] + ".onx")
            for pkg in packages}


def _decode_held_source(pkg, rel, raw, path):
    """Held package bytes as compiler source text.

    Exactly the normalization reading the file would apply:
    CRLF/CR to LF, and a leading BOM kept -- read_source
    keeps it too (the lexer drops one BOM and refuses a
    doubled one), so stripping it here made the override
    text differ from the on-disk source the build snapshot
    hashes: a package file saved with a BOM locked and
    installed, then check/run failed it as tampered, and a
    doubled BOM slipped past the lock check the same way.
    Non-UTF-8 held bytes are refused from the held bytes
    themselves, before any language check or build could
    read a different file by path instead.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _err("ONX-E7401",
             f'package "{pkg["name"]}" file "{rel}" '
             f"is not valid UTF-8; it was refused "
             f"from its held bytes, before any "
             f"language check could read a different "
             f"file by path",
             f'ملف الحزمة "{pkg["name"]}" ‏"{rel}" مش '
             f"UTF-8 صالحًا؛ اترفض من بايتاته المحتجزة "
             f"قبل ما أي فحص لغة يقرأ ملفًا تاني "
             f"بالمسار",
             "save the file as UTF-8",
             "احفظ الملف بصيغة UTF-8",
             file=path, data={"package": pkg["name"]})
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _held_sources(packages, pkg_root):
    """(source_overrides, held_sources) for held packages.

    Keyed the way the compiler keys source overrides (by
    realpath of the module file under each package's
    source/staged/installed root), carrying every .onx
    file's retained bytes -- the very bytes that were
    hashed into / verified against the lock -- so a check
    or build importing a package compiles those bytes,
    never whatever the installed path resolves to when
    the compiler happens to open it.  A file swapped on
    disk after verification (and swapped back before any
    later re-verification) therefore cannot change what
    was built or checked.  Each package root's realpath
    is computed once and cached across packages sharing
    a root spelling.
    """
    overrides = {}
    held = {}
    realpath_cache = {}
    for pkg in packages:
        root = pkg_root[pkg["name"]]
        root_real = realpath_cache.get(root)
        if root_real is None:
            root_real = os.path.realpath(root)
            realpath_cache[root] = root_real
        for rel in sorted(pkg["files"]):
            if not rel.endswith(".onx"):
                continue
            raw = pkg["files"][rel]
            path = os.path.join(root, *rel.split("/"))
            key = os.path.join(root_real, *rel.split("/"))
            overrides[key] = _decode_held_source(
                pkg, rel, raw, path)
            held[key] = raw
    return overrides, held


def _module_scope(pairs):
    """(modules, ambiguous) from (stem, path) pairs.

    Owner decision 5.4-13: a module inside a package is
    named by its unique stem, wherever in the package tree
    it sits, so the import context carries that scope per
    importing tree -- one package's ``helper`` is never
    another package's, and a stem no tree owns is not
    importable from outside it.  A repeated stem (refused
    whole by package_files and lock validation before a
    real context is built; reachable here only from a
    hand-built package dict or a library root inventoried
    below) is carried as ambiguous, never resolved to
    whichever path happened to be seen first.
    """
    modules = {}
    ambiguous = {}
    for stem, path in pairs:
        if stem in ambiguous:
            ambiguous[stem].append(path)
        elif stem in modules:
            ambiguous[stem] = [modules.pop(stem), path]
        else:
            modules[stem] = path
    return modules, ambiguous


def _root_library_modules(root_dir, root_manifest):
    """Module scope of a library-shaped root project.

    The root project is normally an application (main.onx
    beside onx.toml): its local modules resolve next to
    the importer exactly as before, and no tree walk is
    paid for it.  A root that is itself a package being
    authored -- ``<name>.onx`` at the root and no main
    entry -- gets the same unique-stem scope its files
    will have as a locked dependency, so checking the
    package source judges the same imports the lock check
    and a consuming build judge, instead of the entry
    module failing to find its own ``sub/helper.onx``
    only when checked directly.  The inventory is a
    bounded name walk (no bytes read, no link followed,
    hidden/tool directories and nested projects skipped,
    only importable .onx stems collected); past the
    declared tree-entry bound the scope is empty and a
    cross-directory import fails loudly as not found,
    while sibling, stdlib and declared-dependency
    resolution is unchanged.  Depth is judged by the
    same declared package path limit lock/install use
    (MAX_PACKAGE_PATH_DEPTH components): a silent
    64-directory cap here used to make a stem nested
    65 directories deep lock and install cleanly, then
    fail only when the package source was checked
    directly.
    """
    name = root_manifest.get("name") or ""
    if len(name) > 64 or not _NAME_RE.match(name):
        return {}, {}
    root_real = os.path.realpath(root_dir)
    entry = os.path.join(root_real, name + ".onx")
    if not os.path.isfile(entry) or _is_link(entry):
        return {}, {}
    for main_name in ("main.onx", "main.onyx"):
        if os.path.lexists(os.path.join(root_real, main_name)):
            return {}, {}
    pairs = []
    seen_entries = 0
    stack = [(root_real, "")]
    while stack:
        dirpath, dir_rel = stack.pop()
        try:
            with os.scandir(dirpath) as scan:
                entries = sorted(scan, key=lambda e: e.name)
        except OSError:
            continue
        seen_entries += len(entries)
        if seen_entries > MAX_TREE_ENTRIES:
            return {}, {}
        if dir_rel and any(e.name == MANIFEST_NAME
                           for e in entries):
            # A nested project: its modules are its own,
            # never the root package's scope.
            continue
        dir_depth = dir_rel.count("/") + 1 if dir_rel \
            else 0
        for entry_item in entries:
            rel = (dir_rel + "/" + entry_item.name
                   if dir_rel else entry_item.name)
            if len(rel) > MAX_PORTABLE_PATH_CHARS:
                continue
            try:
                if _is_link(entry_item.path):
                    # Symlink or Windows junction: following
                    # either would import modules from
                    # outside the package tree.
                    continue
                if entry_item.is_dir(follow_symlinks=False):
                    if entry_item.name.startswith(".") or \
                            entry_item.name in IGNORED_DIRS or \
                            dir_depth + 1 >= \
                            MAX_PACKAGE_PATH_DEPTH:
                        # A file below this directory
                        # would sit past the declared
                        # package path-depth limit, the
                        # same refusal lock/install give
                        # it; nothing at a legal depth is
                        # skipped.
                        continue
                    stack.append((entry_item.path, rel))
                elif entry_item.name.endswith(".onx") and \
                        entry_item.is_file(
                            follow_symlinks=False):
                    stem = entry_item.name[:-4]
                    if stem == "main" or len(stem) > 64 or \
                            not _NAME_RE.match(stem) or \
                            stem in _RESERVED_NAMES:
                        continue
                    pairs.append((stem, os.path.join(
                        root_real, *rel.split("/"))))
            except OSError:
                continue
    pairs.sort(key=lambda pair: pair[1])
    return _module_scope(pairs)


def import_context(root_manifest, packages, root_dir=None,
                   base=None, entry_of=None):
    """Who may import what, for the compiler's ghost check.

    ``entries`` maps each locked package to its entry module.
    ``importers`` lists, per importing tree, the manifest name,
    the exact set of packages that tree's manifest declares,
    and the tree's own module scope (``modules`` /
    ``ambiguous_modules``: stem -> path, 5.4-13): the root
    project (when ``root_dir`` is given; a scope only for a
    library-shaped root, see _root_library_modules) and
    every package at its source/staged/installed root.  The
    compiler refuses an import of a locked package the
    importer's own manifest does not declare, so a transitive
    dependency cannot be used by a tree that never declared
    it; a module of the importer's own package resolves by
    its unique stem across that package's directories and
    from nowhere else.  Stdlib modules stay importable
    (stdlib shadowing is refused in package_files and again
    in the compiler).  The context also carries
    ``source_overrides`` / ``held_sources`` for every
    package file (see _held_sources): build and check
    compile the verified held bytes, not a re-read of the
    installed tree by path.
    """
    if root_dir is not None:
        root_dir = _normalize_root(root_dir)
    if entry_of is not None:
        # entry_of once per package: it is a path join the
        # caller supplies, and a dense graph must not pay
        # it (or a realpath of the same root) twice.
        entries = {}
        pkg_root = {}
        for pkg in packages:
            entry = entry_of(pkg)
            entries[pkg["name"]] = entry
            pkg_root[pkg["name"]] = os.path.dirname(entry)
    else:
        entries = module_map(root_dir, packages, base=base)
        install_base = base or os.path.join(root_dir, INSTALL_DIR)
        pkg_root = {pkg["name"]: os.path.join(install_base,
                                              pkg["name"])
                    for pkg in packages}
    realpath_cache = {}

    def cached_realpath(path):
        real = realpath_cache.get(path)
        if real is None:
            real = os.path.realpath(path)
            realpath_cache[path] = real
        return real

    importers = []
    if root_dir is not None:
        root_modules, root_ambiguous = \
            _root_library_modules(root_dir, root_manifest)
        importers.append({
            "name": root_manifest["name"],
            "root": cached_realpath(root_dir),
            "allowed": {dep["name"] for dep in
                        root_manifest["dependencies"]},
            "is_package": False,
            "modules": root_modules,
            "ambiguous_modules": root_ambiguous,
        })
    for pkg in packages:
        root = pkg_root[pkg["name"]]
        modules, ambiguous = _module_scope(
            (rel.rsplit("/", 1)[-1][:-4],
             os.path.join(root, *rel.split("/")))
            for rel in sorted(pkg["files"])
            if rel.endswith(".onx"))
        importers.append({
            "name": pkg["name"],
            "root": cached_realpath(root),
            "allowed": {dep["name"] for dep in
                        pkg["manifest"]["dependencies"]},
            "is_package": True,
            "modules": modules,
            "ambiguous_modules": ambiguous,
        })
    overrides, held = _held_sources(packages, pkg_root)
    return {"entries": entries, "importers": importers,
            "source_overrides": overrides,
            "held_sources": held}


def _refuse_path_too_long(root, packages, staging=False):
    """Refuse a tree this OS cannot name by path, up front.

    A package file path may carry up to the declared
    MAX_PORTABLE_PATH_CHARS characters, so a package near
    that limit locks from a shallow source directory yet
    its installed spelling -- project root plus
    ``.onx/packages/<name>/`` (plus the longer staging
    prefix during install) -- crosses the OS path limit
    (PC_PATH_MAX) at a deeper project location.  The
    path-based metadata checks then failed with
    ENAMETOOLONG and reported the staged tree as
    "changed during install", a tamper claim about a
    tree nothing touched, with a useless retry fix.
    Refuse before staging (install) or before the
    installed-tree walk (verify) with the real cause and
    the real fix.  Where the platform reports no
    PC_PATH_MAX, its own errors stay the diagnostic.
    """
    try:
        limit = os.pathconf(root, "PC_PATH_MAX")
    except (AttributeError, OSError, ValueError):
        return
    if not limit or limit <= 0:
        return
    base = os.path.join(
        os.path.abspath(root), ".onx",
        ".staging-" + "0" * 16 if staging else "packages")
    if staging:
        base = os.path.join(base, "packages")
    for pkg in packages:
        for rel in pkg["files"]:
            path = os.path.join(base, pkg["name"],
                                *rel.split("/"))
            length = len(os.fsencode(path))
            if length >= limit:
                _err("ONX-E7401",
                     f'package "{pkg["name"]}" file '
                     f'"{_escaped_slot(rel)[0]}" cannot be '
                     f"installed or verified here: its "
                     f"{'staged ' if staging else ''}"
                     f"installed path would be {length} "
                     f"bytes, at or over this system's "
                     f"{limit}-byte path limit; nothing was "
                     f"changed or tampered with -- the "
                     f"package path is too deep for this "
                     f"project location",
                     f'ملف الحزمة "{pkg["name"]}" '
                     f'"{_escaped_slot(rel)[0]}" ما يقدرش '
                     f"يتثبّت أو يتحقق منه هنا: مساره "
                     f"المثبّت هيبقى {length} بايت، عند أو "
                     f"فوق حد مسار النظام {limit} بايت؛ "
                     f"مفيش حاجة اتغيّرت أو اتعبث فيها — "
                     f"مسار الحزمة عميق زيادة لمكان "
                     f"المشروع ده",
                     "flatten the package's directory "
                     "nesting, or move the project closer "
                     "to the filesystem root, then retry",
                     "سطّح تداخل مجلدات الحزمة، أو انقل "
                     "المشروع أقرب لجذر نظام الملفات، "
                     "وبعدين حاول تاني",
                     data={"package": pkg["name"]})


def _verify_installed(root, display_root=None):
    """Lock + installed tree verified; return (manifest, ctx).

    This is the gate build/check/run pass before compiling a
    project that declares packages: tampering anywhere fails
    here, before any build, with a package diagnostic.  The
    context carries the per-importer declared-dependency
    sets, so ghost imports fail in the compiler too, and
    the held verified bytes as source overrides, so the
    compile that follows is bound to the bytes this gate
    verified rather than re-reading the installed tree.
    It also carries ``protected_expected`` -- the exact
    project-manifest and lock bytes proven canonical
    inside the lock comparison (see _verify_lock_full) --
    and ``protected_fingerprints`` for every protected
    path (see _protected_fingerprints), captured before
    and after the installed-tree hash and compared: a
    source, lock or installed file corrupted or
    metadata-tampered while the installed tree was being
    hashed, or a package lock planted in that window,
    refuses here instead of verify succeeding beside the
    junk, and the build snapshot taken at this gate binds
    every protected path to gate truth, not to a later
    re-read.
    The project root's directory identity is snapshotted
    around the whole gate (lock check and installed tree
    alike), so a root swapped between the two -- or
    swapped and restored during either -- aborts instead
    of returning a context for a tree that moved.  The
    belt behind the explicit validations: a malformed
    manifest/lock/path that still surfaces as a ValueError
    or UnicodeError (a surrogate lock component, a
    non-UTF-8 name) leaves here as a package diagnostic,
    never as a traceback in check/build.  The detail is the
    exception type only, so a hostile value cannot inject
    terminal controls through str(e).
    """
    root, display_root = _normalize_roots(root, display_root)
    root_snapshot = _project_root_identity(root)
    # Root manifest/lock and .onx fingerprints before
    # the lock check itself: metadata tamper in that
    # window is compared below, never blessed by the
    # fingerprint taken after it.
    root_fingerprints_before = {
        key: fingerprint for key, fingerprint in
        _protected_fingerprints(root, []).items()}
    malformed = None
    try:
        # The check/build gate: a deleted source with a
        # hash-verified installed copy proceeds from that
        # copy, announced through the context warnings
        # (5.4-12).  Install never takes this path.
        root_manifest, root_raw, packages, lock_raw = \
            _verify_lock_full(
                root, display_root,
                allow_missing_source=True)
        _refuse_path_too_long(root, packages)
        fingerprints_before = _protected_fingerprints(
            root, packages)
        # Source fingerprints captured during resolution
        # bind the lock-check window too: the fingerprint
        # taken now must equal the one resolution took
        # before/during its reads, for every source path.
        for pkg in packages:
            for rel, fingerprint in pkg.get(
                    "source_fingerprints", {}).items():
                key = (pkg["name"], "source", rel)
                if fingerprints_before.get(key) != \
                        fingerprint:
                    _err("ONX-E7402",
                         f'package "{pkg["name"]}" source '
                         f'"{rel or "."}" changed during '
                         f"package verification (its "
                         f"identity, metadata or existence "
                         f"moved after resolution); "
                         f"refusing to build against a "
                         f"tree that moved during "
                         f"verification -- run onx pkg "
                         f"verify again",
                         f'مصدر الحزمة "{pkg["name"]}" '
                         f'"{rel or "."}" اتغيّر أثناء '
                         f"التحقق من الحزم (هويته أو "
                         f"ميتاداتاه أو وجوده اتحرّك بعد "
                         f"الحلّ)؛ رفض البناء ضد شجرة "
                         f"اتحرّكت أثناء التحقق — شغّل "
                         f"onx pkg verify تاني",
                         "run onx pkg verify again",
                         "شغّل onx pkg verify تاني",
                         data={"package": pkg["name"]})
        def refuse_changed(fingerprints_now):
            # Every protected fingerprint must still
            # equal the one taken before the installed
            # hash (and the root ones the ones taken
            # before the lock check).  A source/lock
            # corrupted in any window after those
            # captures -- hashing, or building the
            # import context below -- is named here,
            # with the junk left exactly as found,
            # never blessed.
            changed_keys = [
                key for key in fingerprints_before
                if fingerprints_now.get(key) !=
                fingerprints_before[key]]
            changed_keys += [
                key for key in root_fingerprints_before
                if fingerprints_now.get(key) !=
                root_fingerprints_before[key]
                and key not in changed_keys]
            if changed_keys:
                shown = _display_changed_keys(changed_keys)
                _err("ONX-E7402",
                     f"protected package content changed "
                     f"during verification ({shown}); "
                     f"refusing to build against a tree "
                     f"that moved while it was being "
                     f"verified -- run onx pkg verify again",
                     f"محتوى حزم محمي اتغيّر أثناء التحقق "
                     f"({shown})؛ رفض البناء ضد شجرة "
                     f"اتحرّكت أثناء التحقق منها — شغّل "
                     f"onx pkg verify تاني",
                     "run onx pkg verify again",
                     "شغّل onx pkg verify تاني")

        _installed_files(root, packages)
        fingerprints_after = _protected_fingerprints(
            root, packages)
        refuse_changed(fingerprints_after)
        context = import_context(root_manifest, packages,
                                 root_dir=root)
        # import_context is a window too: corrupting
        # onx.lock inside it, after fingerprints_after,
        # used to return verify success beside junk.
        # The final confirmation runs twice, each cycle
        # root identity -> fingerprints -> bound
        # manifest/lock bytes, so corruption during
        # any step of a cycle (the root-identity check
        # used to be last, and a lock corrupted during
        # it returned API success beside junk) is
        # refused by a later step of the same or the
        # next cycle, in the API itself.  The context
        # carries the final fingerprints, so the build
        # snapshot binds exactly what was last proven.
        fingerprints_final = None
        for _cycle in range(2):
            _check_project_root_identity(
                root, root_snapshot, display_root)
            fingerprints_final = _protected_fingerprints(
                root, packages)
            refuse_changed(fingerprints_final)
            if not _bound_raw_intact(
                    root, root_raw, lock_raw):
                _err("ONX-E7402",
                     f"protected package content changed "
                     f"during verification "
                     f"({MANIFEST_NAME}/{LOCK_NAME}); "
                     f"refusing to build against a tree "
                     f"that moved while it was being "
                     f"verified -- run onx pkg verify "
                     f"again",
                     f"محتوى حزم محمي اتغيّر أثناء التحقق "
                     f"({MANIFEST_NAME}/{LOCK_NAME})؛ رفض "
                     f"البناء ضد شجرة اتحرّكت أثناء التحقق "
                     f"منها — شغّل onx pkg verify تاني",
                     "run onx pkg verify again",
                     "شغّل onx pkg verify تاني")
        context["protected_expected"] = {
            "root_manifest_raw": root_raw,
            "lock_raw": lock_raw}
        context["protected_fingerprints"] = \
            fingerprints_final
        # Deleted sources verified from the installed
        # copy are announced, never silent (5.4-12);
        # the CLI prints these beside check/build.
        context["warnings"] = \
            _missing_source_warnings(packages)
    except PackageError:
        raise
    except (ValueError, UnicodeError) as e:
        # Extracted and raised outside the except block:
        # the original traceback's frames hold the resolved
        # package bytes, which chaining would retain.
        malformed = type(e).__name__
    if malformed is not None:
        _err("ONX-E7402",
             f"package verification failed: malformed "
             f"package input ({malformed}); fix "
             f"{MANIFEST_NAME}/{LOCK_NAME} or run onx pkg "
             f"lock deliberately -- nothing was built "
             f"against unverified packages",
             f"التحقق من الحزم فشل: مدخل حزم مشوّه "
             f"({malformed})؛ صلّح "
             f"{MANIFEST_NAME}/{LOCK_NAME} أو شغّل onx pkg "
             f"lock بقصد — مفيش بناء ضد حزم غير متحقق منها",
             "fix onx.toml/onx.lock or run onx pkg lock "
             "deliberately",
             "صلّح onx.toml/onx.lock أو شغّل onx pkg lock "
             "بقصد")
    return root_manifest, context, packages


def verify_installed(root, display_root=None):
    """_verify_installed, freeing package bytes on error.

    Every error path -- a PackageError, a malformed-input
    belt error, anything else -- leaves with its traceback
    frames cleared, so holding the diagnostic never
    retains the resolved package bytes.
    """
    try:
        return _verify_installed(root, display_root)
    except BaseException as e:
        _free_error_frames(e)
        raise


def _check_packages(packages, entry_of, check_fn,
                    root_manifest=None):
    """Run the language check over every package file.

    The check runs on the held bytes, not on whatever a
    path resolves to when the checker opens it: every
    .onx file's retained bytes are handed to check_fn as
    its fourth argument (check_fn(path, context,
    package_name, raw_bytes); a legacy three-argument
    check_fn is still called with three), and the context
    carries ``source_overrides`` -- {realpath: source
    text} for every package file, in the compiler's own
    override shape -- plus ``held_sources`` --
    {realpath: raw bytes} -- so imports of internal
    modules and declared dependencies are judged from
    the same retained bytes that were hashed, even if a
    file is swapped on disk during the check and swapped
    back before the post-check re-verification.  The path
    argument remains only as the file's name and import
    base.  The context also carries ``resolve_only_held``:
    in that mode the compiler refuses any local import
    candidate whose real path is not one of the held
    overrides (the checked entry file and the stdlib
    excepted; a locked package entry is held like every
    other package file), so a module planted
    beside a package file during the check -- or reached
    through a directory swapped for a symlink to outside
    -- is never read from disk and blessed, however
    briefly it existed.  As a belt for a checker that
    still reads by path, every checked file's identity
    (device, inode, ctime, mtime, size, nlink) and every
    package directory's identity (link, device, inode,
    ctime -- the root and each subdirectory holding a
    checked file) is snapshotted before the check and
    re-verified after it: a swap-and-restore of a file
    or a whole directory during the check changes ctime
    even when the bytes end identical, and aborts instead
    of blessing bytes that were never checked together.  Every .onx file
    is checked as an imported module (never as an
    entry), not only the entry, so a broken or
    entry-shaped helper cannot hide; check_fn may return
    a contract-count dict.  The context's importer roots
    are the very trees being checked (source at lock,
    staged copy at install), so ghost and stdlib-shadow
    imports are judged where the code actually sits.
    """
    totals = {"proven": 0, "unproven": 0, "broken": 0}
    if check_fn is None:
        return totals
    context = import_context(root_manifest or {"name": "",
                                               "dependencies": []},
                             packages, entry_of=entry_of)
    # The context already carries the held bytes for
    # every package file (import_context / _held_sources,
    # keyed by realpath); here only the checked-file and
    # checked-directory inventories for the identity
    # snapshot below are built.
    checked_files = []  # (pkg, rel, path, raw)
    checked_dirs = {}   # path -> (pkg, rel)
    for pkg in packages:
        entry = context["entries"][pkg["name"]]
        pkg_root = os.path.dirname(entry)
        checked_dirs.setdefault(pkg_root, (pkg, "."))
        seen_dir_rels = set()
        for rel in sorted(pkg["files"]):
            if not rel.endswith(".onx"):
                continue
            # Ancestor directories, each recorded once per
            # package: a seen directory's ancestors were
            # recorded with it, so only missing prefixes
            # are joined -- never every prefix of every
            # file (quadratic in depth for a deep tree).
            parts = rel.split("/")
            for depth in range(len(parts) - 1, 0, -1):
                dir_rel = "/".join(parts[:depth])
                if dir_rel in seen_dir_rels:
                    break
                seen_dir_rels.add(dir_rel)
                checked_dirs.setdefault(
                    os.path.join(pkg_root, *parts[:depth]),
                    (pkg, dir_rel))
            raw = pkg["files"][rel]
            path = os.path.join(pkg_root, *rel.split("/"))
            checked_files.append((pkg, rel, path, raw))
    context["resolve_only_held"] = True

    def identity(path):
        try:
            st = os.lstat(path)
        except (OSError, ValueError):
            return None
        return (st.st_dev, st.st_ino, st.st_ctime_ns,
                st.st_mtime_ns, st.st_size, st.st_nlink)

    before = [(pkg, rel, path, identity(path))
              for pkg, rel, path, _raw in checked_files]
    dirs_before = [(pkg, rel, path, _dir_identity(path))
                   for path, (pkg, rel) in
                   checked_dirs.items()]
    # A check_fn that accepts the held bytes gets them; a
    # legacy three-argument checker keeps its contract
    # (and the identity snapshot below still binds it).
    accepts_bytes = False
    import inspect  # lazy: see the import block note (ast)
    try:
        parameters = list(
            inspect.signature(check_fn).parameters.values())
        positional = [
            parameter for parameter in parameters
            if parameter.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        accepts_bytes = len(positional) >= 4 or any(
            parameter.kind ==
            inspect.Parameter.VAR_POSITIONAL
            for parameter in parameters)
    except (TypeError, ValueError):
        accepts_bytes = False
    for pkg, rel, path, raw in checked_files:
        if accepts_bytes:
            counts = check_fn(path, context, pkg["name"], raw)
        else:
            counts = check_fn(path, context, pkg["name"])
        if counts:
            for key in totals:
                totals[key] += counts.get(key, 0)
    for pkg, rel, path, identity_before in before:
        if identity(path) != identity_before:
            _err("ONX-E7402",
                 f'package "{pkg["name"]}" file "{rel}" '
                 f"changed during the package check (its "
                 f"identity on disk moved while the held "
                 f"bytes were being checked); refusing to "
                 f"lock or install bytes that were not "
                 f"checked together -- run onx pkg lock "
                 f"or install again",
                 f'ملف الحزمة "{pkg["name"]}" ‏"{rel}" اتغيّر '
                 f"أثناء فحص الحزم (هويته على القرص اتحرّكت "
                 f"أثناء فحص البايتات المحتجزة)؛ رفض قفل أو "
                 f"تثبيت بايتات ما اتفحصتش معًا — شغّل "
                 f"onx pkg lock أو install تاني",
                 "run onx pkg lock or install again",
                 "شغّل onx pkg lock أو install تاني",
                 file=path, data={"package": pkg["name"]})
    for pkg, rel, path, identity_before in dirs_before:
        if _dir_identity(path) != identity_before:
            _err("ONX-E7402",
                 f'package "{pkg["name"]}" directory '
                 f'"{rel}" changed during the package '
                 f"check (its identity on disk moved while "
                 f"the held bytes were being checked); "
                 f"refusing to lock or install bytes that "
                 f"were not checked together -- run onx "
                 f"pkg lock or install again",
                 f'مجلد الحزمة "{pkg["name"]}" ‏"{rel}" '
                 f"اتغيّر أثناء فحص الحزم (هويته على القرص "
                 f"اتحرّكت أثناء فحص البايتات المحتجزة)؛ "
                 f"رفض قفل أو تثبيت بايتات ما اتفحصتش "
                 f"معًا — شغّل onx pkg lock أو install تاني",
                 "run onx pkg lock or install again",
                 "شغّل onx pkg lock أو install تاني",
                 file=path, data={"package": pkg["name"]})
    return totals


def _require_check_fn(check_fn, allow_unchecked,
                      what_en, what_ar):
    """Refuse lock/install with no language checker.

    check_fn=None used to mean "skip the language check"
    silently, so an API caller who simply omitted the
    checker locked and installed a broken package with
    no check at all (the CLI always passes its checker).
    Omitting it is now an explicit refusal, raised
    before anything is resolved or written; skipping
    the check takes the declared allow_unchecked=True
    flag, so an unchecked lock/install is always a
    stated choice, never an omission.
    """
    if check_fn is None and not allow_unchecked:
        _err("ONX-E7404",
             f"refusing to {what_en} packages with no "
             f"language check: check_fn is None and "
             f"allow_unchecked was not passed, so no "
             f"package would be checked; nothing was "
             f"written",
             f"رفض {what_ar} الحزم بلا فحص لغة: check_fn "
             f"بـNone وallow_unchecked ما اتمررتش، فمفيش "
             f"حزمة هتتفحص؛ ما اتكتبش حاجة",
             "pass a check_fn, or pass "
             "allow_unchecked=True to skip the language "
             "check deliberately",
             "مرّر check_fn، أو مرّر "
             "allow_unchecked=True لتخطي فحص اللغة بقصد")


# Declared bound on waiting for another pkg lock/install
# on the same project (owner closure decision on
# concurrency): waiting is announced through on_wait and
# a wait past this bound is an explicit failure naming
# the concurrent operation -- never two writers at once
# and never a silent corruption.  A test may patch this
# constant to exercise the timeout without waiting it.
_PKG_LOCK_TIMEOUT_SECONDS = 300.0
_pkg_lock_local = threading.local()


@contextlib.contextmanager
def _project_operation_lock(root, display_root,
                            operation_en, operation_ar,
                            on_wait=None):
    """Exclusive inter-process lock for one project.

    ``pkg lock`` and ``pkg install`` are the two mutating
    package operations; both hold this lock for their
    whole run, so two of them on one project -- in any
    combination -- never write at once.  POSIX locks the
    project directory itself with flock (released by the
    kernel when a holder is killed, so a dead holder
    never wedges the project); Windows takes a named
    mutex keyed by the project's canonical path (an
    abandoned mutex -- holder killed -- is acquired and
    announced as recovered).  No lock file is created in
    the project, so the lock leaves no trace in the tree
    it protects.  A root that is not a directory cannot
    be mutated by either operation (both fail on the
    missing manifest/lock before writing), so it is
    passed through unlocked to earn that diagnostic; a
    directory that cannot be locked fails closed,
    explicitly, before anything is written.  Re-entering
    for the same project in one thread is refused by
    name instead of deadlocking against itself.
    """
    root, display_root = _normalize_roots(
        root, display_root)
    key = os.path.normcase(os.path.realpath(root))
    held = getattr(_pkg_lock_local, "held", None)
    if held is None:
        held = _pkg_lock_local.held = set()
    if key in held:
        _err("ONX-E7401",
             f"refusing to {operation_en} packages in "
             f'"{display_root}" from inside another pkg '
             f"lock/install on the same project; the "
             f"outer operation already holds the project "
             f"lock and nothing was written by the inner "
             f"one",
             f"رفض {operation_ar} الحزم في "
             f'"{display_root}" من جوه pkg lock/install '
             f"تاني على نفس المشروع؛ العملية الخارجية "
             f"ماسكة قفل المشروع أصلًا والداخلية ما كتبتش "
             f"حاجة",
             "let the outer pkg operation finish first",
             "سيب عملية pkg الخارجية تخلص الأول",
             data={"kind": "concurrent"})
    deadline = time.monotonic() + \
        _PKG_LOCK_TIMEOUT_SECONDS
    announced = []

    def announce(detail_en, detail_ar):
        if announced or on_wait is None:
            return
        announced.append(True)
        on_wait(
            f"waiting: another pkg lock/install is "
            f"running on \"{display_root}\"; this "
            f"{operation_en} waits for it (up to "
            f"{_PKG_LOCK_TIMEOUT_SECONDS:g} seconds) "
            f"rather than writing at the same time"
            f"{detail_en} / انتظار: فيه pkg lock/install "
            f'تاني شغال على "{display_root}"؛ عملية '
            f"{operation_ar} دي مستنياه (لحد "
            f"{_PKG_LOCK_TIMEOUT_SECONDS:g} ثانية) بدل "
            f"الكتابة في نفس الوقت{detail_ar}")

    def timed_out():
        _err("ONX-E7401",
             f"another pkg lock/install on "
             f'"{display_root}" is still running after '
             f"{_PKG_LOCK_TIMEOUT_SECONDS:g} seconds; "
             f"this {operation_en} wrote nothing -- "
             f"wait for it to finish, then retry",
             f"فيه pkg lock/install تاني على "
             f'"{display_root}" لسه شغال بعد '
             f"{_PKG_LOCK_TIMEOUT_SECONDS:g} ثانية؛ عملية "
             f"{operation_ar} دي ما كتبتش حاجة — استناه "
             f"يخلص وبعدين حاول تاني",
             "wait for the other pkg operation, then "
             "retry",
             "استنى عملية pkg التانية وبعدين حاول تاني",
             data={"kind": "concurrent"})

    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p, ctypes.c_int,
            ctypes.c_wchar_p]
        kernel32.WaitForSingleObject.restype = \
            ctypes.c_uint32
        kernel32.WaitForSingleObject.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32]
        kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        name = "Local\\onx-pkg-" + hashlib.sha256(
            key.encode("utf-8", "surrogateescape")
        ).hexdigest()
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            _err("ONX-E7401",
                 f"cannot take the project lock for "
                 f'"{display_root}"; refusing to '
                 f"{operation_en} packages without it, "
                 f"so nothing was written",
                 f"مش قادر ياخد قفل المشروع لـ"
                 f'"{display_root}"؛ رفض {operation_ar} '
                 f"الحزم من غيره، فما اتكتبش حاجة",
                 "retry deliberately",
                 "حاول تاني بقصد",
                 data={"kind": "concurrent"})
        try:
            while True:
                result = kernel32.WaitForSingleObject(
                    handle, 0)
                if result == 0:  # WAIT_OBJECT_0
                    break
                if result == 0x80:  # WAIT_ABANDONED
                    if on_wait is not None:
                        on_wait(
                            f"recovered: the previous pkg "
                            f"operation on "
                            f'"{display_root}" was killed '
                            f"while holding the project "
                            f"lock; this {operation_en} "
                            f"takes it over / استرداد: "
                            f"عملية pkg السابقة على "
                            f'"{display_root}" اتقتلت وهي '
                            f"ماسكة قفل المشروع؛ عملية "
                            f"{operation_ar} دي بتاخده "
                            f"مكانها")
                    break
                if result != 0x102:  # not WAIT_TIMEOUT
                    _err("ONX-E7401",
                         f"cannot take the project lock "
                         f'for "{display_root}"; refusing '
                         f"to {operation_en} packages "
                         f"without it, so nothing was "
                         f"written",
                         f"مش قادر ياخد قفل المشروع لـ"
                         f'"{display_root}"؛ رفض '
                         f"{operation_ar} الحزم من غيره، "
                         f"فما اتكتبش حاجة",
                         "retry deliberately",
                         "حاول تاني بقصد",
                         data={"kind": "concurrent"})
                announce("", "")
                if time.monotonic() >= deadline:
                    timed_out()
                time.sleep(0.05)
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
                kernel32.ReleaseMutex(handle)
        finally:
            kernel32.CloseHandle(handle)
        return
    try:
        import fcntl
    except ImportError:
        _err("ONX-E7401",
             f"this platform offers no inter-process "
             f"file lock; refusing to {operation_en} "
             f'packages in "{display_root}" without one, '
             f"so nothing was written",
             f"المنصة دي مفيهاش قفل ملفات بين العمليات؛ "
             f"رفض {operation_ar} الحزم في "
             f'"{display_root}" من غيره، فما اتكتبش حاجة',
             "run pkg lock/install on a platform with "
             "flock",
             "شغّل pkg lock/install على منصة فيها flock",
             data={"kind": "concurrent"})
    while True:
        try:
            fd = os.open(
                root, os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_CLOEXEC", 0))
        except (OSError, ValueError):
            if not os.path.isdir(root):
                # Not a project directory: the operation
                # itself fails on the missing manifest or
                # lock before writing anything.
                yield
                return
            _err("ONX-E7401",
                 f"cannot open \"{display_root}\" to "
                 f"take the project lock; refusing to "
                 f"{operation_en} packages without it, "
                 f"so nothing was written",
                 f'مش قادر يفتح "{display_root}" عشان '
                 f"ياخد قفل المشروع؛ رفض {operation_ar} "
                 f"الحزم من غيره، فما اتكتبش حاجة",
                 "fix the directory's permissions, then "
                 "retry",
                 "صلّح صلاحيات المجلد وبعدين حاول تاني",
                 data={"kind": "concurrent"})
        try:
            while True:
                try:
                    fcntl.flock(
                        fd, fcntl.LOCK_EX
                        | fcntl.LOCK_NB)
                    break
                except (BlockingIOError,
                        InterruptedError):
                    announce("", "")
                    if time.monotonic() >= deadline:
                        timed_out()
                    time.sleep(0.05)
                except OSError:
                    _err("ONX-E7401",
                         f"cannot take the project lock "
                         f'for "{display_root}"; '
                         f"refusing to {operation_en} "
                         f"packages without it, so "
                         f"nothing was written",
                         f"مش قادر ياخد قفل المشروع لـ"
                         f'"{display_root}"؛ رفض '
                         f"{operation_ar} الحزم من غيره، "
                         f"فما اتكتبش حاجة",
                         "retry deliberately",
                         "حاول تاني بقصد",
                         data={"kind": "concurrent"})
            # The directory locked must still be the
            # directory the path names: a root replaced
            # while waiting would otherwise leave this
            # operation writing into the new tree under
            # the old tree's lock, beside a concurrent
            # operation holding the new tree's.
            try:
                path_st = os.stat(root)
            except (OSError, ValueError):
                path_st = None
            fd_st = os.fstat(fd)
            if path_st is None or \
                    (path_st.st_dev, path_st.st_ino) != \
                    (fd_st.st_dev, fd_st.st_ino):
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
                fd = None
                if time.monotonic() >= deadline:
                    timed_out()
                continue
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
            return
        finally:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(fd)


def _lock_entry_identity(st):
    """Identity tuple for a lock entry, ctime aside.

    Renaming an entry aside legitimately moves its
    ctime, so the moved-aside entry is bound by every
    other identity field plus, where known, its exact
    bytes or link target (see _install_lock_entry).
    """
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid,
            st.st_gid, st.st_nlink, st.st_size,
            st.st_mtime_ns)


def _install_lock_entry(root, root_fd, lock_display,
                        tmp_name=None, tmp_path=None,
                        tmp_identity=None, tmp_raw=None,
                        expected_exists=False,
                        expected_identity=None,
                        expected_raw=None,
                        expected_link_target=None,
                        install_link_target=None,
                        remove_only=False,
                        defer_cleanup=False,
                        restore_backup_name=None,
                        restore_identity=None,
                        restore_raw=None,
                        restore_link_target=None):
    """Install/remove onx.lock without overwriting anyone.

    The old spelling re-checked the previous lock entry
    and then ``os.replace``d the temp over it: an entry
    swapped into that window -- a symlink to somewhere
    else planted where the captured link (or regular
    lock, or nothing) was -- was deleted silently by
    the replace, and the warning still named the
    captured target.  This closes the window instead:
    the previous entry is renamed aside to an
    unguessable name and verified there (identity, and
    its exact bytes or link target where known); a
    mismatch is a swapped entry, preserved -- restored
    to the lock name with a no-replace operation
    (``os.link`` for a regular entry, ``os.symlink``
    for a symlink; a directory, junction or other
    non-regular entry is left at the named aside
    location rather than renamed back over whatever
    was planted in the restore window) -- and refused
    with the swapped entry described as found.  The
    new lock is likewise created with a no-replace
    operation (``os.link`` of the verified temp, or
    ``os.symlink`` when restoring a link), so an entry
    planted after the move-aside is preserved in place
    and named, never overwritten, and the installed
    entry's inode and exact bytes/link target are
    compared against what this operation meant to
    install, so tampering with the temp or the
    installed lock during the link itself is detected
    here, not blessed.  The temp and the moved-aside
    previous entry are deleted only after identity
    re-verification at their names; a swapped or
    undeletable entry there is preserved and named in
    the error, never silently unlinked.

    With ``defer_cleanup`` nothing is deleted here:
    the returned state carries the installed identity,
    any installed-entry mismatch, and a cleanup
    callable deleting exactly the named owned entries
    (``"tmp"``/``"backup"``) with the same verified
    deletion, returning preserved entries instead of
    raising.  The caller runs its post-write
    verification and recovery with the previous entry
    still preserved at its backup name -- deleting it
    here, before that verification, let a preserved
    temp error bypass recovery entirely, leaving a
    polluted lock installed and the previous lock
    deleted under a misleading message.  With
    ``restore_backup_name`` the entry at that backup
    name (verified against ``restore_identity`` and
    its exact bytes/link target) is the one installed,
    so recovery restores the exact previous entry.
    Otherwise returns the installed (dev, ino), or
    None when remove_only.
    """
    lock_path = os.path.join(root, LOCK_NAME)
    # Captured targets may carry Windows' extended
    # prefix (see _normalize_link_target); canonicalize
    # once here so recreation, comparison and verified
    # deletion all use the plain spelling of the same
    # target.  Stat identity checks are untouched.
    expected_link_target = _normalize_link_target(
        expected_link_target)
    install_link_target = _normalize_link_target(
        install_link_target)
    restore_link_target = _normalize_link_target(
        restore_link_target)

    def stat_name(name):
        try:
            if root_fd is not None:
                return os.stat(name, dir_fd=root_fd,
                               follow_symlinks=False)
            return os.lstat(os.path.join(root, name))
        except (FileNotFoundError, NotADirectoryError):
            return None

    def describe(name, st):
        if st is None:
            return "nothing", "لا شيء"
        if _stat_is_link(st):
            try:
                if root_fd is not None:
                    target = os.readlink(name,
                                         dir_fd=root_fd)
                else:
                    target = os.readlink(
                        os.path.join(root, name))
            except (OSError, ValueError):
                # Never invent an empty target: the
                # entry may have been swapped or
                # removed after the stat that judged
                # it a link, or its target may simply
                # be unreadable.
                return ("a symlink/junction whose "
                        "target could not be read",
                        "رابط رمزي هدفه ما اتقراش")
            shown = escape_controls(_short_slot(
                _normalize_link_target(target), 300))
            return (f'a symlink/junction to "{shown}"',
                    f'رابط رمزي لـ"{shown}"')
        if stat.S_ISREG(st.st_mode):
            return "a regular file", "ملف عادي"
        if stat.S_ISDIR(st.st_mode):
            return "a directory", "مجلد"
        return "a non-regular entry", "بند غير عادي"

    def matches(name, st, identity, raw, link_target,
                deletion=False):
        if st is None or identity is None:
            return False
        if deletion:
            # Deleting an entry this operation owns or
            # captured: inode plus exact bytes/link
            # target prove it is that entry.  Metadata
            # moved on the same inode (a chmod/utime of
            # the new lock, which is the temp's inode,
            # inside the install window) is tampering
            # for the post-write verification to refuse
            # and restore from, not a reason to preserve
            # the temp and skip that verification.
            if (st.st_dev, st.st_ino) != identity[:2]:
                return False
        elif len(identity) == 2:
            # Inode-only expectation (restoring over the
            # lock this operation installed): the same
            # inode corrupted or chmodded in the window
            # is still ours to replace, while a swapped
            # entry -- a different inode -- is preserved.
            if (st.st_dev, st.st_ino) != identity:
                return False
        elif _lock_entry_identity(st) != identity:
            return False
        if link_target is not None:
            if not _stat_is_link(st):
                return False
            try:
                if root_fd is not None:
                    found = os.readlink(name,
                                        dir_fd=root_fd)
                else:
                    found = os.readlink(
                        os.path.join(root, name))
            except (OSError, ValueError):
                return False
            if _normalize_link_target(found) != \
                    _normalize_link_target(link_target):
                return False
        if raw is not None:
            if not stat.S_ISREG(st.st_mode) or \
                    st.st_size != len(raw):
                return False
            try:
                if root_fd is not None:
                    fd = os.open(
                        name,
                        os.O_RDONLY
                        | getattr(os, "O_NOFOLLOW", 0)
                        | getattr(os, "O_NONBLOCK", 0)
                        | getattr(os, "O_CLOEXEC", 0),
                        dir_fd=root_fd)
                else:
                    fd = os.open(
                        os.path.join(root, name),
                        os.O_RDONLY
                        | getattr(os, "O_NOFOLLOW", 0)
                        | getattr(os, "O_NONBLOCK", 0)
                        | getattr(os, "O_CLOEXEC", 0))
            except OSError:
                return False
            try:
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) != \
                        (st.st_dev, st.st_ino):
                    return False
                chunks = []
                remaining = len(raw) + 1
                while remaining > 0:
                    chunk = os.read(fd, remaining)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                return b"".join(chunks) == raw
            except OSError:
                return False
            finally:
                os.close(fd)
        return True

    def rename_name(src, dst):
        if root_fd is not None:
            os.rename(src, dst, src_dir_fd=root_fd,
                      dst_dir_fd=root_fd)
        else:
            os.rename(os.path.join(root, src),
                      os.path.join(root, dst))

    def changed(detail_en, detail_ar, data=None):
        _err("ONX-E7402",
             f"{LOCK_NAME} changed during the lock "
             f"write ({detail_en}); refusing to "
             f"overwrite it -- run onx pkg lock again "
             f"deliberately",
             f"{LOCK_NAME} اتغيّر أثناء كتابة القفل "
             f"({detail_ar})؛ رفض الكتابة فوقه — شغّل "
             f"onx pkg lock تاني بقصد",
             "run onx pkg lock again deliberately",
             "شغّل onx pkg lock تاني بقصد",
             file=lock_display,
             data=data or {"kind": "changed"})

    def read_raw(name, st):
        """Exact bytes of a bounded regular entry, or None."""
        if st is None or not stat.S_ISREG(st.st_mode) or \
                st.st_size > MAX_LOCK_BYTES:
            return None
        try:
            if root_fd is not None:
                fd = os.open(
                    name,
                    os.O_RDONLY
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_CLOEXEC", 0),
                    dir_fd=root_fd)
            else:
                fd = os.open(
                    os.path.join(root, name),
                    os.O_RDONLY
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            return None
        try:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != \
                    (st.st_dev, st.st_ino) or \
                    info.st_size != st.st_size:
                return None
            chunks = []
            remaining = st.st_size + 1
            while remaining > 0:
                chunk = os.read(fd, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            return raw if len(raw) == st.st_size else None
        except OSError:
            return None
        finally:
            os.close(fd)

    def delete_verified(name, identity, raw, link_target,
                        what):
        """Delete exactly one owned entry; preserved tuple.

        Identity (and exact bytes/link target where
        known) is re-verified at the name immediately
        before the unlink/rmdir; anything swapped
        there by that check, vanished, or undeletable
        is preserved and returned as (name, detail_en,
        detail_ar) for the caller to name.  Declared
        limit: neither Linux nor Windows offers an
        atomic compare-and-delete by name, so the
        final verify-to-unlink window itself cannot
        be closed by this spelling -- an entry
        swapped in inside it cannot be distinguished
        by the unlink.  None means the entry is gone.
        """
        st = stat_name(name)
        if st is None:
            return (name,
                    f"the {what} \"{name}\" vanished "
                    f"during the lock write",
                    f'"{name}" اختفى أثناء كتابة القفل')
        if identity is not None and not matches(
                name, st, identity, raw, link_target,
                deletion=True):
            found_en, found_ar = describe(name, st)
            return (name,
                    f"the {what} \"{name}\" is now "
                    f"{found_en}, not the entry this "
                    f"operation wrote or captured; it was "
                    f"left exactly as found",
                    f'"{name}" بقى {found_ar}، مش البند '
                    f"اللي العملية كتبته أو لقطته؛ اتساب "
                    f"زي ما اتلقى بالضبط")
        try:
            if (_stat_is_link(st)
                    and not stat.S_ISLNK(st.st_mode)) or \
                    stat.S_ISDIR(st.st_mode):
                if root_fd is not None:
                    os.rmdir(name, dir_fd=root_fd)
                else:
                    os.rmdir(os.path.join(root, name))
            elif root_fd is not None:
                os.unlink(name, dir_fd=root_fd)
            else:
                os.unlink(os.path.join(root, name))
        except OSError as e:
            detail = getattr(e, "strerror", None) or \
                type(e).__name__
            return (name,
                    f"the {what} \"{name}\" could not be "
                    f"removed ({detail}); it was left in "
                    f"place",
                    f'"{name}" ما اتشالش ({detail})؛ '
                    f"اتساب في مكانه")
        return None

    def rename_noreplace(src, dst):
        """Rename src to dst refusing an occupied dst.

        Fallback for restore when linking/recreating
        fails (a permission error on os.link must not
        strand the previous lock at its backup name
        when an atomic no-replace rename can put the
        exact entry back): renameat2 with
        RENAME_NOREPLACE where the kernel offers it,
        MoveFileEx without REPLACE_EXISTING on
        Windows.  Raises OSError where neither exists
        or the destination is occupied -- the caller
        then leaves the entry at its named backup,
        never renaming over a planted entry.
        """
        if os.name == "nt":
            import ctypes
            kernel32 = ctypes.WinDLL(
                "kernel32", use_last_error=True)
            kernel32.MoveFileExW.argtypes = [
                ctypes.c_wchar_p, ctypes.c_wchar_p,
                ctypes.c_uint32]
            kernel32.MoveFileExW.restype = ctypes.c_int
            if not kernel32.MoveFileExW(
                    os.path.join(root, src),
                    os.path.join(root, dst), 0):
                raise OSError(
                    ctypes.get_last_error(),
                    "MoveFileExW failed")
            return
        import ctypes
        numbers = {"x86_64": 316, "amd64": 316,
                   "aarch64": 276, "arm64": 276,
                   "armv7l": 382, "i386": 353, "i686": 353}
        number = numbers.get(os.uname().machine)
        if number is None:
            raise OSError(errno.ENOSYS,
                          "renameat2 unavailable")
        libc = ctypes.CDLL(None, use_errno=True)
        dir_fd = root_fd if root_fd is not None else -100
        src_arg = src if root_fd is not None else \
            os.path.join(root, src)
        dst_arg = dst if root_fd is not None else \
            os.path.join(root, dst)
        result = libc.syscall(
            number, dir_fd, os.fsencode(src_arg),
            dir_fd, os.fsencode(dst_arg), 1)
        if result != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))

    def restore_no_overwrite(name, identity=None, raw=None,
                             link_target=None):
        """Put the aside entry back at LOCK_NAME, safely.

        Returns (restored, preserved, detail_en,
        detail_ar).  The old spelling checked the lock
        name was absent and then renamed the aside
        entry back: a third entry planted between the
        check and the rename was overwritten and
        silently deleted by that rename.  A regular
        entry is restored with ``os.link`` and a
        symlink with ``os.symlink`` -- both refuse an
        occupied name, so a planted entry and the
        aside entry are both preserved -- and the
        aside duplicate is then deleted only after
        identity/bytes/target re-verification.  A
        directory, junction or other non-regular entry
        has no no-replace recreation spelling, so it
        is left at its named aside location instead of
        renamed over whatever occupies the lock name
        by then.
        """
        st = stat_name(name)
        if st is None:
            detail_en = (
                f"the entry that should have been "
                f"restored from \"{name}\" vanished "
                f"during the lock write")
            detail_ar = (
                f'البند اللي كان لازم يترجّع من "{name}" '
                f"اختفى أثناء كتابة القفل")
            return False, (name, detail_en, detail_ar), \
                detail_en, detail_ar

        def left(reason_en, reason_ar):
            # Every left() path names and describes
            # whatever occupies the lock
            # name, not only the FileExistsError
            # branches: a third entry swapped in
            # after a successful restore link/symlink
            # but before its verification, planted
            # before the no-replace rename fallback
            # after a permission failure, or present
            # while a moved-aside directory is judged
            # was preserved but went unnamed, so the
            # diagnostic described the aside entry
            # while the entry actually sitting at
            # onx.lock stayed invisible.  The
            # description is a bounded snapshot, not
            # a single stat -> describe under "now"
            # wording: stat, describe, then re-stat
            # and compare identity, re-describing
            # when the occupant changed inside that
            # window (a link swapped for a directory
            # or removed was invented as a symlink
            # to "", a third link swapped for a
            # fourth or an entry planted after an
            # absent stat was described stale).
            # Three attempts bound the loop; an
            # occupant that keeps changing, or one
            # whose inspection stat fails, gets no
            # claimed description -- the lock path
            # here and the backup name below still
            # name both entries instead of a raw
            # OSError escaping into a generic write
            # error hiding them.  A stable
            # description is declared as the last
            # stable inspection snapshot: it may
            # have changed since, and the wording
            # says so.
            def identity(st):
                return None if st is None else \
                    _lock_entry_identity(st)

            clause_en = None
            clause_ar = None
            for _attempt in range(3):
                try:
                    occupant_st = stat_name(LOCK_NAME)
                    occupant_en, occupant_ar = describe(
                        LOCK_NAME, occupant_st)
                    recheck_st = stat_name(LOCK_NAME)
                except OSError as e:
                    detail = getattr(
                        e, "strerror", None) or \
                        type(e).__name__
                    clause_en = (
                        f"the entry at "
                        f"\"{lock_display}\" could not "
                        f"be inspected ({detail}), so "
                        f"no occupant description is "
                        f"claimed and this operation "
                        f"left the lock name untouched")
                    clause_ar = (
                        f'البند اللي في '
                        f'"{lock_display}" ما اتفحصش '
                        f"({detail})، فمش بندّعي وصف "
                        f"للشاغل والعملية دي ما لمستش "
                        f"اسم القفل")
                    break
                if identity(occupant_st) != \
                        identity(recheck_st):
                    continue
                if occupant_st is not None:
                    clause_en = (
                        f"the entry at "
                        f"\"{lock_display}\" when "
                        f"inspected was {occupant_en} "
                        f"and was left exactly as "
                        f"found (the last stable "
                        f"inspection snapshot; it may "
                        f"have changed since)")
                    clause_ar = (
                        f'البند اللي في '
                        f'"{lock_display}" عند الفحص '
                        f"كان {occupant_ar} واتساب زي "
                        f"ما اتلقى بالضبط (دي آخر لقطة "
                        f"فحص ثابتة، وممكن يكون اتغيّر "
                        f"بعدها)")
                else:
                    clause_en = (
                        f"no entry was at "
                        f"\"{lock_display}\" when "
                        f"inspected (the last stable "
                        f"inspection snapshot; one may "
                        f"have been planted since)")
                    clause_ar = (
                        f'مكنش فيه بند في '
                        f'"{lock_display}" عند الفحص '
                        f"(دي آخر لقطة فحص ثابتة، "
                        f"وممكن يكون اتزرع بند بعدها)")
                break
            if clause_en is None:
                clause_en = (
                    f"the entry at \"{lock_display}\" "
                    f"kept changing while it was "
                    f"being inspected and could not "
                    f"be described stably, so no "
                    f"occupant description is claimed "
                    f"and this operation left the "
                    f"lock name untouched")
                clause_ar = (
                    f'البند اللي في "{lock_display}" '
                    f"اتغيّر أثناء الفحص وما اتوصفش "
                    f"بثبات، فمش بندّعي وصف للشاغل "
                    f"والعملية دي ما لمستش اسم القفل")
            reason_en = f"{reason_en}; {clause_en}"
            reason_ar = f"{reason_ar}؛ {clause_ar}"
            detail_en = (
                f"it was left at \"{name}\" in the "
                f"project root, named here rather than "
                f"deleted ({reason_en})")
            detail_ar = (
                f'اتساب في "{name}" في جذر المشروع، '
                f"واتسمّى هنا بدل ما يتحذف ({reason_ar})")
            return False, (name, detail_en, detail_ar), \
                detail_en, detail_ar

        if stat.S_ISLNK(st.st_mode):
            try:
                if root_fd is not None:
                    target = os.readlink(
                        name, dir_fd=root_fd)
                else:
                    target = os.readlink(
                        os.path.join(root, name))
            except (OSError, ValueError):
                return left(
                    "its link target could not be read",
                    "هدف رابطه ما اتقراش")
            target = _normalize_link_target(target)
            if link_target is not None and \
                    target != _normalize_link_target(
                        link_target):
                return left(
                    "its link target changed during "
                    "the lock write",
                    "هدف رابطه اتغيّر أثناء كتابة القفل")
            renamed = False
            try:
                if root_fd is not None:
                    os.symlink(target, LOCK_NAME,
                               dir_fd=root_fd)
                else:
                    os.symlink(target, lock_path)
            except FileExistsError:
                # left() describes the occupant.
                return left(
                    f"an entry was planted at "
                    f"\"{lock_display}\" in the restore "
                    f"window",
                    f'بند اتزرع في "{lock_display}" في '
                    f"نافذة الاسترداد")
            except OSError as e:
                try:
                    rename_noreplace(name, LOCK_NAME)
                    renamed = True
                except OSError:
                    detail = getattr(e, "strerror", None) \
                        or type(e).__name__
                    return left(
                        f"restoring it failed ({detail})",
                        f"استرداده فشل ({detail})")
            lock_st = stat_name(LOCK_NAME)
            expected = identity or _lock_entry_identity(st)
            # A recreated symlink is a new inode by
            # construction; its target is the binding.
            if lock_st is None or \
                    not stat.S_ISLNK(lock_st.st_mode) or \
                    not matches(LOCK_NAME, lock_st,
                                (lock_st.st_dev,
                                 lock_st.st_ino),
                                None, target):
                return left(
                    f"the entry at \"{lock_display}\" "
                    f"when verified was not the link "
                    f"that was restored, so it must "
                    f"not be trusted",
                    f'البند اللي في "{lock_display}" '
                    f"عند التحقق كان "
                    f"مش الرابط اللي اترجّع، فمينفعش "
                    f"الاعتماد عليه")
            preserved = None if renamed else \
                delete_verified(
                    name, expected, None, target,
                    "previous lock entry")
            detail_en = (
                f"it was restored to \"{lock_display}\" "
                f"exactly as found")
            detail_ar = (
                f'اترجّع لـ"{lock_display}" زي ما اتلقى '
                f"بالضبط")
            if preserved is not None:
                detail_en += f"; {preserved[1]}"
                detail_ar += f"؛ {preserved[2]}"
            return True, preserved, detail_en, detail_ar
        if stat.S_ISREG(st.st_mode):
            if raw is None:
                raw = read_raw(name, st)
                if raw is None:
                    return left(
                        "its exact bytes could not be "
                        "verified within the declared "
                        "lock size bound",
                        "بايتاته بالضبط ما اتحققش منها "
                        "جوه حد حجم القفل المعلن")
            elif identity is not None and not matches(
                    name, st, identity, raw, None):
                return left(
                    "its bytes changed during the lock "
                    "write",
                    "بايتاته اتغيّرت أثناء كتابة القفل")
            renamed = False
            try:
                if root_fd is not None:
                    os.link(name, LOCK_NAME,
                            src_dir_fd=root_fd,
                            dst_dir_fd=root_fd)
                else:
                    os.link(os.path.join(root, name),
                            lock_path)
            except FileExistsError:
                # left() describes the occupant.
                return left(
                    f"an entry was planted at "
                    f"\"{lock_display}\" in the restore "
                    f"window",
                    f'بند اتزرع في "{lock_display}" في '
                    f"نافذة الاسترداد")
            except OSError as e:
                try:
                    rename_noreplace(name, LOCK_NAME)
                    renamed = True
                except OSError:
                    detail = getattr(e, "strerror", None) \
                        or type(e).__name__
                    return left(
                        f"restoring it failed ({detail})",
                        f"استرداده فشل ({detail})")
            expected = identity or _lock_entry_identity(st)
            linked = expected if renamed else \
                expected[:5] + (expected[5] + 1,) + \
                expected[6:]
            if not matches(LOCK_NAME,
                           stat_name(LOCK_NAME), linked,
                           raw, None):
                return left(
                    f"the entry at \"{lock_display}\" "
                    f"when verified was not the exact "
                    f"entry that was restored, so it "
                    f"must not be trusted",
                    f'البند اللي في "{lock_display}" '
                    f"عند التحقق كان "
                    f"مش البند بالضبط اللي اترجّع، فمينفعش "
                    f"الاعتماد عليه")
            preserved = None if renamed else \
                delete_verified(
                    name, linked, raw, None,
                    "previous lock entry")
            detail_en = (
                f"it was restored to \"{lock_display}\" "
                f"exactly as found")
            detail_ar = (
                f'اترجّع لـ"{lock_display}" زي ما اتلقى '
                f"بالضبط")
            if preserved is not None:
                detail_en += f"; {preserved[1]}"
                detail_ar += f"؛ {preserved[2]}"
            return True, preserved, detail_en, detail_ar
        what_en, what_ar = describe(name, st)
        return left(
            f"it is {what_en}, which has no "
            f"no-replace restore spelling, so it was "
            f"not renamed back over the lock name",
            f"هو {what_ar}، وملوش صيغة استرداد بلا "
            f"كتابة فوق، فما اتنقلش تاني فوق اسم القفل")

    # The temp this install links into place is verified
    # before anything moves: a temp swapped during the
    # write is preserved at its name and refused, with
    # the previous lock untouched.
    if tmp_name is not None and tmp_identity is not None:
        tmp_st = stat_name(tmp_name)
        if not matches(tmp_name, tmp_st, tmp_identity,
                       tmp_raw, None):
            what_en, what_ar = describe(tmp_name, tmp_st)
            changed(
                f"the temporary lock file \"{tmp_name}\" "
                f"is now {what_en}, not the file this "
                f"operation wrote; it was left exactly "
                f"as found and the previous {LOCK_NAME} "
                f"was not touched",
                f'ملف القفل المؤقت "{tmp_name}" بقى '
                f"{what_ar}، مش الملف اللي العملية "
                f"كتبته؛ اتساب زي ما اتلقى بالضبط "
                f"و{LOCK_NAME} السابق ما اتلمسش")
    # An exact previous entry held at a backup name for
    # recovery is verified before anything moves: a
    # swapped backup is preserved and refused with the
    # current lock untouched, never installed.
    if restore_backup_name is not None:
        restore_st = stat_name(restore_backup_name)
        if restore_st is None or not (
                stat.S_ISREG(restore_st.st_mode)
                or stat.S_ISLNK(restore_st.st_mode)) or \
                not matches(restore_backup_name,
                            restore_st, restore_identity,
                            restore_raw,
                            restore_link_target):
            what_en, what_ar = describe(
                restore_backup_name, restore_st)
            changed(
                f"the previous {LOCK_NAME} entry held "
                f"at \"{restore_backup_name}\" is now "
                f"{what_en}, not the entry captured "
                f"before the write; it was left exactly "
                f"as found and the current {LOCK_NAME} "
                f"was not touched",
                f'بند {LOCK_NAME} السابق المحفوظ في '
                f'"{restore_backup_name}" بقى {what_ar}، '
                f"مش البند اللي اتلقط قبل الكتابة؛ اتساب "
                f"زي ما اتلقى بالضبط و{LOCK_NAME} الحالي "
                f"ما اتلمسش",
                data={"kind": "changed",
                      "preserved": restore_backup_name})
    backup_name = None
    if expected_exists:
        backup_name = ".onx-lock-prev-" + \
            os.urandom(8).hex()
        try:
            rename_name(LOCK_NAME, backup_name)
        except FileNotFoundError:
            changed(
                f"the previous {LOCK_NAME} entry "
                f"vanished before it could be replaced; "
                f"nothing was overwritten",
                f"بند {LOCK_NAME} السابق اختفى قبل ما "
                f"يتبدّل؛ مفيش حاجة اتكتب فوقها")
        backup_st = stat_name(backup_name)
        if not matches(backup_name, backup_st,
                       expected_identity, expected_raw,
                       expected_link_target):
            what_en, what_ar = describe(backup_name,
                                        backup_st)
            # No-replace restore only: checking the
            # lock name absent and renaming back used
            # to overwrite a third entry planted in
            # that window, deleting it silently.
            restored, preserved, where_en, where_ar = \
                restore_no_overwrite(backup_name)
            changed(
                f"the previous {LOCK_NAME} entry was "
                f"replaced while the new lock was being "
                f"written: the entry moved aside is "
                f"{what_en}, not the entry captured "
                f"before the write; {where_en}",
                f"بند {LOCK_NAME} السابق اتبدّل أثناء "
                f"كتابة القفل الجديد: البند اللي اتنقل "
                f"على جنب هو {what_ar}، مش البند اللي "
                f"اتلقط قبل الكتابة؛ {where_ar}",
                data={"kind": "changed",
                      "preserved": preserved[0]
                      if preserved else LOCK_NAME})
    installed_identity = None
    try:
        if remove_only:
            pass
        elif restore_backup_name is not None:
            restore_st = stat_name(restore_backup_name)
            if restore_st is not None and \
                    stat.S_ISLNK(restore_st.st_mode):
                if root_fd is not None:
                    os.symlink(restore_link_target,
                               LOCK_NAME, dir_fd=root_fd)
                else:
                    os.symlink(restore_link_target,
                               lock_path)
            elif root_fd is not None:
                os.link(restore_backup_name, LOCK_NAME,
                        src_dir_fd=root_fd,
                        dst_dir_fd=root_fd)
            else:
                os.link(os.path.join(
                    root, restore_backup_name), lock_path)
        elif install_link_target is not None:
            if root_fd is not None:
                os.symlink(install_link_target, LOCK_NAME,
                           dir_fd=root_fd)
            else:
                os.symlink(install_link_target, lock_path)
        elif root_fd is not None:
            os.link(tmp_name, LOCK_NAME,
                    src_dir_fd=root_fd,
                    dst_dir_fd=root_fd)
        else:
            os.link(tmp_path, lock_path)
    except FileExistsError:
        planted_st = stat_name(LOCK_NAME)
        what_en, what_ar = describe(LOCK_NAME, planted_st)
        preserved_names = [
            name for name in (backup_name,
                              restore_backup_name)
            if name]
        previous_en = (
            "; the entry moved aside was preserved at "
            + ", ".join(f'"{name}"'
                        for name in preserved_names)
            + " in the project root and named here "
              "rather than deleted"
            if preserved_names else
            f"; no previous {LOCK_NAME} existed")
        previous_ar = (
            "؛ والبند اللي اتنقل على جنب اتحفظ في "
            + "، ".join(f'"{name}"'
                        for name in preserved_names)
            + " في جذر المشروع واتسمّى هنا بدل ما يتحذف"
            if preserved_names else
            f"؛ ومكنش فيه {LOCK_NAME} سابق")
        changed(
            f"an entry was planted at \"{lock_display}\" "
            f"while the new lock was being written: it "
            f"is {what_en} and was left exactly as "
            f"found{previous_en}",
            f'بند اتزرع في "{lock_display}" أثناء '
            f"كتابة القفل الجديد: هو {what_ar} واتساب "
            f"زي ما اتلقى بالضبط{previous_ar}",
            data={"kind": "changed",
                  "preserved": preserved_names[0]
                  if preserved_names else LOCK_NAME})
    except OSError:
        if backup_name is not None and \
                stat_name(LOCK_NAME) is None:
            # No-replace restore of the moved-aside
            # entry, exactly as in the mismatch path:
            # renaming it back overwrote a third entry
            # planted in the restore window.
            restored, preserved, where_en, where_ar = \
                restore_no_overwrite(
                    backup_name, expected_identity,
                    expected_raw, expected_link_target)
            if not restored or preserved:
                _err("ONX-E7401",
                     f"cannot write \"{lock_display}\" "
                     f"and the previous {LOCK_NAME} "
                     f"could not be restored cleanly; "
                     f"{where_en} -- restore it "
                     f"deliberately",
                     f'مش قادر يكتب "{lock_display}" '
                     f"و{LOCK_NAME} السابق ما اترجعش "
                     f"بنضافة؛ {where_ar} — رجّعه بقصد",
                     "restore the named previous lock "
                     "deliberately",
                     "رجّع القفل السابق المسمى بقصد",
                     file=lock_display,
                     data={"kind": "changed",
                           "preserved": preserved[0]
                           if preserved else backup_name})
        raise
    # Compare the installed entry against what this
    # operation meant to install -- inode and exact
    # bytes/link target, not merely whatever now sits
    # at the lock name.  Tampering with the temp or
    # the installed lock during the link itself (the
    # same inode, so either spelling pollutes both),
    # or swapping the lock name for a stranger in
    # that window, used to surface only as a
    # preserved-temp error after the previous entry
    # was already deleted, leaving the polluted lock
    # installed under a misleading message.  Now the
    # mismatch is recorded here and, with deferred
    # cleanup, handed to the caller's post-write
    # verification and recovery with the previous
    # entry still preserved at its backup name.
    installed_detail = None
    info = stat_name(LOCK_NAME)
    if remove_only:
        if info is not None:
            what_en, what_ar = describe(LOCK_NAME, info)
            installed_detail = (
                LOCK_NAME,
                f"an entry was planted at "
                f'"{lock_display}" while the previous '
                f"{LOCK_NAME} was being removed: it is "
                f"{what_en} and was left exactly as "
                f"found",
                f'بند اتزرع في "{lock_display}" أثناء '
                f"إزالة {LOCK_NAME} السابق: هو {what_ar} "
                f"واتساب زي ما اتلقى بالضبط")
    elif restore_backup_name is not None:
        installed_identity = restore_identity[:2] \
            if restore_identity else None
        restore_st = stat_name(restore_backup_name)
        if restore_st is not None and \
                stat.S_ISLNK(restore_st.st_mode):
            ok = info is not None and \
                stat.S_ISLNK(info.st_mode) and \
                matches(LOCK_NAME, info,
                        (info.st_dev, info.st_ino), None,
                        restore_link_target)
            if ok:
                installed_identity = (info.st_dev,
                                      info.st_ino)
        else:
            linked = restore_identity[:5] + \
                (restore_identity[5] + 1,) + \
                restore_identity[6:] \
                if restore_identity else None
            ok = matches(LOCK_NAME, info, linked,
                         restore_raw, None)
        if not ok:
            what_en, what_ar = describe(LOCK_NAME, info)
            installed_detail = (
                LOCK_NAME,
                f"the entry installed at "
                f'"{lock_display}" from the preserved '
                f"previous {LOCK_NAME} is now "
                f"{what_en}, not the exact previous "
                f"entry; it must not be trusted",
                f'البند اللي اتثبّت في "{lock_display}" '
                f"من {LOCK_NAME} السابق المحفوظ بقى "
                f"{what_ar}، مش البند السابق بالضبط؛ "
                f"مينفعش الاعتماد عليه")
    elif install_link_target is not None:
        ok = info is not None and \
            stat.S_ISLNK(info.st_mode) and \
            matches(LOCK_NAME, info,
                    (info.st_dev, info.st_ino), None,
                    install_link_target)
        if ok:
            installed_identity = (info.st_dev, info.st_ino)
        else:
            what_en, what_ar = describe(LOCK_NAME, info)
            installed_detail = (
                LOCK_NAME,
                f"the link installed at "
                f'"{lock_display}" is now {what_en}, '
                f"not the captured previous link; it "
                f"must not be trusted",
                f'الرابط اللي اتثبّت في "{lock_display}" '
                f"بقى {what_ar}، مش الرابط السابق "
                f"الملتقط؛ مينفعش الاعتماد عليه")
    elif tmp_identity is not None:
        # Linking the temp into place raised its link
        # count by one; that is the only identity
        # field the install itself moves.
        linked = tmp_identity[:5] + \
            (tmp_identity[5] + 1,) + tmp_identity[6:]
        installed_identity = tmp_identity[:2]
        if not matches(LOCK_NAME, info, linked,
                       tmp_raw, None):
            what_en, what_ar = describe(LOCK_NAME, info)
            installed_detail = (
                LOCK_NAME,
                f"the lock installed at "
                f'"{lock_display}" is now {what_en} '
                f"and does not match the temporary "
                f"file this operation wrote (inode and "
                f"exact bytes compared); it was "
                f"tampered with during the link and "
                f"must not be trusted",
                f'القفل اللي اتثبّت في "{lock_display}" '
                f"بقى {what_ar} ومش مطابق للملف المؤقت "
                f"اللي العملية كتبته (اتقارن الـinode "
                f"والبايتات بالضبط)؛ اتعبث فيه أثناء "
                f"الربط ومينفعش الاعتماد عليه")
    elif info is not None:
        installed_identity = (info.st_dev, info.st_ino)

    # Delete exactly the entries this operation owns:
    # its temp, the verified previous entry, and the
    # restore duplicate, each identity-checked at its
    # name first (see delete_verified).  Anything
    # swapped there, or undeletable, is preserved and
    # named.  With defer_cleanup the caller decides
    # when each entry is deleted -- the backup only
    # after its post-write verification passes -- and
    # preserved entries come back as data for its
    # recovery logic instead of raising past it.
    tmp_delete_identity = tmp_identity
    if tmp_identity is not None and not remove_only and \
            install_link_target is None and \
            restore_backup_name is None:
        tmp_delete_identity = (
            tmp_identity[:5] + (tmp_identity[5] + 1,)
            + tmp_identity[6:])
    restore_delete_identity = restore_identity
    if restore_identity is not None and \
            restore_link_target is None:
        restore_delete_identity = (
            restore_identity[:5]
            + (restore_identity[5] + 1,)
            + restore_identity[6:])
    owned = {
        "tmp": (tmp_name, tmp_delete_identity, tmp_raw,
                None, "temporary lock file"),
        "backup": (backup_name, expected_identity,
                   expected_raw, expected_link_target,
                   "previous lock entry"),
        "restore": (restore_backup_name,
                    restore_delete_identity, restore_raw,
                    restore_link_target,
                    "previous lock entry"),
    }
    cleaned = set()

    def cleanup_owned(names):
        preserved = []
        for key in names:
            if key in cleaned:
                continue
            cleaned.add(key)
            name, identity, raw, link_target, what = \
                owned[key]
            if name is None:
                continue
            item = delete_verified(
                name, identity, raw, link_target, what)
            if item is not None:
                preserved.append(item)
        return preserved

    if defer_cleanup:
        return {
            "installed_identity": installed_identity,
            "installed_detail": installed_detail,
            "tmp_name": tmp_name,
            "backup_name": backup_name,
            "cleanup": cleanup_owned,
            "tmp_cleaned": lambda: "tmp" in cleaned,
            "backup_cleaned": lambda: "backup" in cleaned,
            "backup_st": lambda: stat_name(backup_name)
                if backup_name else None,
            "verify_backup": lambda: bool(
                backup_name) and matches(
                    backup_name, stat_name(backup_name),
                    expected_identity, expected_raw,
                    expected_link_target),
        }
    if installed_detail is not None:
        # Nothing owned is deleted past a tampered
        # install: the temp, the moved-aside entry and
        # any restore duplicate stay preserved and
        # named for deliberate recovery.
        left = [name for name in
                (tmp_name, backup_name,
                 restore_backup_name)
                if name and stat_name(name) is not None]
        left_en = (
            "; the entries this operation owned were "
            "preserved at "
            + ", ".join(f'"{name}"' for name in left)
            + " in the project root and named here "
              "rather than deleted" if left else "")
        left_ar = (
            "؛ والبنود اللي العملية تملكها اتحفظت في "
            + "، ".join(f'"{name}"' for name in left)
            + " في جذر المشروع واتسمّت هنا بدل ما تتحذف"
            if left else "")
        changed(
            installed_detail[1] + left_en,
            installed_detail[2] + left_ar,
            data={"kind": "changed",
                  "preserved": left[0] if left
                  else LOCK_NAME})
    preserved = cleanup_owned(("tmp", "backup", "restore"))
    if preserved:
        if remove_only:
            state_en = f"the previous {LOCK_NAME} was removed"
            state_ar = f"{LOCK_NAME} السابق اتشال"
        elif restore_backup_name is not None or \
                install_link_target is not None:
            state_en = f"the previous {LOCK_NAME} was restored"
            state_ar = f"{LOCK_NAME} السابق اترجّع"
        else:
            state_en = f"the new {LOCK_NAME} is installed"
            state_ar = f"{LOCK_NAME} الجديد اتثبّت"
        _err("ONX-E7401",
             f"{state_en}, but "
             + "; ".join(item[1] for item in preserved)
             + " -- remove the named entry deliberately "
               "and run onx pkg lock again",
             f"{state_ar}، بس "
             + "؛ ".join(item[2] for item in preserved)
             + " — شيل البند المسمى بقصد وشغّل onx pkg "
               "lock تاني",
             "remove the named entry deliberately, then "
             "run onx pkg lock again",
             "شيل البند المسمى بقصد وبعدين شغّل onx "
             "pkg lock تاني",
             file=lock_display,
             data={"kind": "changed",
                   "preserved": preserved[0][0]})
    return installed_identity


def _cmd_lock(root, display_root=None, check_fn=None,
              allow_unchecked=False):
    """Resolve, check every package, write onx.lock atomically.

    The check is a long window: sources are re-resolved and
    compared after it, immediately before writing, so a
    source or manifest changed during the check aborts the
    lock instead of writing hashes for bytes that were
    never checked together.  The project root's directory
    identity is snapshotted around the whole check and
    re-checked immediately before the lock is written, so
    a root swapped during the check (and swapped back)
    aborts instead of writing the lock into a moved tree.
    """
    _require_check_fn(check_fn, allow_unchecked,
                      "lock", "قفل")
    root, display_root = _normalize_roots(root, display_root)
    root_snapshot = _project_root_identity(root)
    root_manifest, root_raw, packages = resolve(root, display_root)
    # Full protected fingerprints before the check: the
    # bound state the caller's post-print guard compares
    # against.  Lock writes only onx.lock in the root, so
    # every other protected entry -- manifest, sources,
    # .onx and the installed tree as found -- must still
    # match these after the write; a chmod or a planted
    # stranger in .onx/packages during the check, the
    # write, the success printing or the JSON envelope is
    # then a change from bound truth, never blessed by
    # re-verifying whatever coherent state replaced it.
    early_fingerprints = _protected_fingerprints(
        root, packages)
    # The root itself is excluded from that exact
    # comparison (the write legitimately moves its
    # times), so its state -- mode, xattrs, listing,
    # both spellings, times aside -- is captured here
    # too and compared after the write: a chmod, a
    # setxattr or a stranger planted in the root in
    # the write window is then refused (previous lock
    # restored) instead of riding into the bound
    # capture, taken after the replace, as truth.
    early_root_state = _project_root_state(root)
    totals = _check_packages(
        packages,
        lambda pkg: os.path.join(pkg["root"],
                                 pkg["name"] + ".onx"),
        check_fn, root_manifest=root_manifest)
    document = lock_document(root_manifest, root_raw, packages)
    # Source fingerprints (own lock included) from before
    # the check: planting or corrupting a package's own
    # onx.lock during the check changes no locked hash --
    # it is ignored content -- so the document comparison
    # alone would bless it here while install refused it
    # (or the reverse).  Both compare these.
    fingerprints_before = {
        pkg["name"]: pkg.get("source_fingerprints")
        for pkg in packages}
    # Free the first resolved copy (up to the declared total
    # of retained package bytes) before resolving again: the
    # document above carries only hashes, so re-resolution
    # peaks at one copy in memory, never two.
    del packages
    # The wrapped error is raised outside the except block
    # from extracted fields only: chaining it (from e, or
    # even the implicit __context__) would retain e's
    # traceback, whose resolve frames hold a whole resolved
    # copy of the package bytes for as long as the caller
    # holds the diagnostic.
    changed_error = None
    try:
        root_manifest, root_raw, packages = resolve(
            root, display_root)
    except PackageError as e:
        changed_error = (e.code, e.message_en, e.message_ar,
                         e.file, e.data)
    if changed_error is not None:
        code, detail_en, detail_ar, file, data = changed_error
        raise PackageError(
            code,
            f"package sources changed during the package "
            f"check ({detail_en}); {LOCK_NAME} was not "
            f"written -- run onx pkg lock again so the "
            f"checked bytes are the locked bytes",
            f"مصادر الحزم اتغيّرت أثناء فحص الحزم "
            f"({detail_ar})؛ {LOCK_NAME} ما اتكتبش — "
            f"شغّل onx pkg lock تاني عشان البايتات "
            f"المفحوصة تبقى المقفولة",
            "run onx pkg lock again",
            "شغّل onx pkg lock تاني",
            file=file, data=data) from None
    if lock_document(root_manifest, root_raw, packages) \
            != document or {
                pkg["name"]: pkg.get(
                    "source_fingerprints")
                for pkg in packages} != \
            fingerprints_before:
        _err("ONX-E7402",
             f"package sources changed during the package "
             f"check; {LOCK_NAME} was not written -- run "
             f"onx pkg lock again so the checked bytes are "
             f"the locked bytes",
             f"مصادر الحزم اتغيّرت أثناء فحص الحزم؛ "
             f"{LOCK_NAME} ما اتكتبش — شغّل onx pkg lock "
             f"تاني عشان البايتات المفحوصة تبقى المقفولة",
             "run onx pkg lock again",
             "شغّل onx pkg lock تاني",
             file=os.path.join(display_root, LOCK_NAME))
    _check_project_root_identity(root, root_snapshot,
                                 display_root,
                                 operation="lock")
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
    lock_display = os.path.join(display_root, LOCK_NAME)
    # Previous lock state, captured before the write so
    # a post-write re-verification failure (below) can
    # put it back instead of leaving a new lock beside
    # junk sources it no longer describes.
    previous_fp = _path_fingerprint(
        lock_path, raw_limit=MAX_LOCK_BYTES)
    root_manifest_before = _path_fingerprint(
        os.path.join(root, MANIFEST_NAME))
    previous_raw = previous_fp.get("raw")
    previous_exists = bool(previous_fp.get("exists"))
    # Owner decision 5.4-14: an existing onx.lock symlink
    # or junction is replaced itself -- the link, never
    # its target -- by the regular lock file below, and
    # the replacement is announced in the result warnings
    # naming the target.  The install never writes
    # through a link and never overwrites an entry:
    # the previous entry is renamed aside, verified
    # there, and only then deleted (a junction as a
    # junction -- rmdir removes the reparse point, not
    # the target tree), while the new lock is linked
    # into the freed name (see _install_lock_entry).
    # Every other non-regular occupant -- FIFO, directory,
    # device, socket or hard link -- is still unknown
    # content, refused and left exactly as found, and a
    # link swapped in during the write is preserved and
    # described as found, never silently deleted.
    previous_is_link = False
    previous_is_junction = False
    previous_link_target = _normalize_link_target(
        previous_fp.get("link"))
    if previous_exists:
        try:
            previous_st = os.lstat(lock_path)
        except (OSError, ValueError):
            previous_st = None
        if previous_st is not None and \
                _stat_is_link(previous_st):
            previous_is_link = True
            previous_is_junction = not stat.S_ISLNK(
                previous_st.st_mode)
            if previous_link_target is None:
                try:
                    previous_link_target = \
                        _normalize_link_target(
                            os.readlink(lock_path))
                except (OSError, ValueError):
                    previous_link_target = ""
    if previous_exists and not previous_is_link and \
            not stat.S_ISREG(previous_fp["mode"]):
        _err("ONX-E7402",
             f'"{lock_display}" is not a regular file (a '
             f"directory, FIFO or device cannot be a "
             f"manifest, lock or package file); refusing "
             f"to write {LOCK_NAME} over it, so it was "
             f"left exactly as found",
             f'"{lock_display}" مش ملفًا عاديًا (مجلد أو '
             f"FIFO أو جهاز ما ينفعش بيانًا أو قفلًا أو "
             f"ملف حزمة)؛ رفض كتابة {LOCK_NAME} فوقه، فاتساب "
             f"زي ما اتلقى بالضبط",
             "replace it with a regular file deliberately, "
             "then run onx pkg lock again",
             "استبدله بملف عادي بقصد وبعدين شغّل onx pkg lock "
             "تاني", file=lock_display,
             data={"kind": "not_regular"})
    if previous_exists and not previous_is_link and \
            previous_fp["nlink"] > 1:
        _refuse_hardlink(lock_display, "ONX-E7402")
    # Pin the project root by descriptor and bind the
    # temp creation and the replace to it: writing by
    # path let a root swapped in the mkstemp/replace
    # window receive the lock in a victim tree.  The
    # pinned directory must be the root identity
    # snapshotted around the whole check.
    root_fd = None
    if _supports_dir_fd():
        try:
            root_fd = os.open(
                root, os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            root_fd = None
        if root_fd is not None and root_snapshot is not None:
            info = os.fstat(root_fd)
            if (info.st_dev, info.st_ino) != \
                    (root_snapshot[5], root_snapshot[6]):
                os.close(root_fd)
                root_fd = None
                _check_project_root_identity(
                    root, root_snapshot, display_root,
                    operation="lock")
                _err("ONX-E7402",
                     f'the project root "{display_root}" '
                     f"changed during the package check; "
                     f"refusing to write {LOCK_NAME} into "
                     f"a swapped root; nothing was written",
                     f'جذر المشروع "{display_root}" اتغيّر '
                     f"أثناء فحص الحزم؛ رفض كتابة "
                     f"{LOCK_NAME} في جذر متبدّل؛ مفيش حاجة "
                     f"اتكتبت",
                     "retry deliberately",
                     "حاول تاني بقصد",
                     file=lock_display)
    # A write failure (permissions, a full disk, a vanished
    # root) is a package diagnostic, never a raw OSError:
    # extracted to its detail string and raised outside
    # the except block, unchained.
    write_detail = None
    fd = tmp = None
    try:
        tmp_dir = root
        if root_fd is not None and os.path.isdir(
                "/proc/self/fd"):
            # mkstemp has no dir_fd form; creating the
            # temp through the pinned descriptor's proc
            # path keeps it inside the verified root
            # even if the root spelling is swapped
            # during the call.
            tmp_dir = f"/proc/self/fd/{root_fd}"
        fd, tmp = tempfile.mkstemp(prefix=".onx-lock-",
                                    dir=tmp_dir)
    except OSError as e:
        write_detail = getattr(e, "strerror", None) or \
            type(e).__name__
    if write_detail is not None:
        if root_fd is not None:
            os.close(root_fd)
        _write_err(f'"{lock_display}"', f'"{lock_display}"',
                   write_detail, file=lock_display)
    tmp_name = os.path.basename(tmp)
    # The temp's own identity from its descriptor, so
    # cleanup deletes exactly that inode and preserves
    # (naming) anything swapped onto the temp name.
    tmp_created = os.fstat(fd)
    tmp_created_identity = (tmp_created.st_dev,
                            tmp_created.st_ino)
    pending = None
    orphan_tmp = False
    installed_identity = None
    # Deferred lock-install state (see
    # _install_lock_entry): the temp and the previous
    # entry stay preserved at their names until the
    # post-write verification below passes, and any
    # preserved entry rides through that verification
    # and recovery as data instead of raising past it.
    lock_state = None
    lock_preserved = []
    # Independent expectation for the lock this write
    # installs, fixed before the replace: the bound
    # capture is taken after the replace, so metadata
    # planted on the new lock in that window (a chmod
    # 777, a setxattr, a utime inside os.replace) used
    # to become bound truth and verify happily after.
    # The mode is the formula below, the xattrs are the
    # temp's at creation, and mtime/owner/link count
    # are the temp's after the write -- a rename moves
    # none of them.
    expected_lock_mode = None
    created_lock_xattrs = None
    expected_lock_stat = None
    try:
        created_lock_xattrs = _xattrs_of(tmp)
        # mkstemp creates 0600 whatever the umask; the lock
        # is a project file other tools and teammates read,
        # so its mode is 0644 masked by the umask (0600
        # under umask 077, 0644 under 022 or 000), set on
        # the descriptor before the rename so the lock
        # never appears with the temp file's mode and a
        # swapped temp path is never chmodded instead.
        if hasattr(os, "fchmod"):
            current_umask = os.umask(0)
            os.umask(current_umask)
            expected_lock_mode = 0o644 & ~current_umask
            os.fchmod(fd, expected_lock_mode)
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(payload)
        expected_lock_stat = os.stat(tmp)
        if expected_lock_stat.st_size != len(payload) or \
                (expected_lock_mode is not None and
                 stat.S_IMODE(
                     expected_lock_stat.st_mode) !=
                 expected_lock_mode) or \
                not _new_lock_xattrs_match(
                    created_lock_xattrs, _xattrs_of(tmp)):
            _err("ONX-E7402",
                 f"{LOCK_NAME} changed during the lock "
                 f"write (its temporary file's mode, "
                 f"size or extended attributes moved "
                 f"before it was installed); nothing was "
                 f"written -- run onx pkg lock again",
                 f"{LOCK_NAME} اتغيّر أثناء كتابة القفل "
                 f"(صلاحيات ملفه المؤقت أو حجمه أو سماته "
                 f"اتحرّكت قبل تثبيته)؛ مفيش حاجة اتكتبت "
                 f"— شغّل onx pkg lock تاني",
                 "run onx pkg lock again",
                 "شغّل onx pkg lock تاني",
                 file=lock_display)
        # The previous lock is still exactly the entry
        # captured above, immediately before the replace:
        # one swapped in during mkstemp/the temp write
        # (a FIFO or symlink planted where a regular lock
        # was, or where none was) must be preserved and
        # named, never silently unlinked by the replace.
        try:
            if root_fd is not None:
                current_lock = os.stat(
                    LOCK_NAME, dir_fd=root_fd,
                    follow_symlinks=False)
            else:
                current_lock = os.lstat(lock_path)
        except (FileNotFoundError, NotADirectoryError):
            current_lock = None
        if (current_lock is None) == previous_exists or (
                current_lock is not None and (
                    current_lock.st_dev,
                    current_lock.st_ino,
                    current_lock.st_mode,
                    current_lock.st_uid,
                    current_lock.st_gid,
                    current_lock.st_nlink,
                    current_lock.st_size,
                    current_lock.st_mtime_ns,
                    current_lock.st_ctime_ns) != (
                    previous_fp["dev"], previous_fp["ino"],
                    previous_fp["mode"], previous_fp["uid"],
                    previous_fp["gid"],
                    previous_fp["nlink"],
                    previous_fp["size"],
                    previous_fp["mtime_ns"],
                    previous_fp["ctime_ns"])):
            _err("ONX-E7402",
                 f"{LOCK_NAME} changed during the lock "
                 f"write (the previous lock entry was "
                 f"replaced while the new lock was being "
                 f"written); refusing to overwrite it, so "
                 f"it was left exactly as found -- run "
                 f"onx pkg lock again deliberately",
                 f"{LOCK_NAME} اتغيّر أثناء كتابة القفل "
                 f"(بند القفل السابق اتبدّل أثناء كتابة "
                 f"القفل الجديد)؛ رفض الكتابة فوقه، فاتساب "
                 f"زي ما اتلقى بالضبط — شغّل onx pkg lock "
                 f"تاني بقصد",
                 "run onx pkg lock again deliberately",
                 "شغّل onx pkg lock تاني بقصد",
                 file=lock_display,
                 data={"kind": "changed"})
        # Install without overwriting anyone: the
        # previous entry (regular file, symlink or
        # junction alike) is renamed aside and verified
        # there, and the new lock is linked into the
        # freed name.  Cleanup is deferred: neither the
        # temp nor the previous entry is deleted until
        # the post-write verification below passes, so
        # tampering with the temp or the installed lock
        # during the link, or a preserved entry at
        # cleanup, goes through that verification and
        # its recovery instead of bypassing both --
        # the polluted lock is never left installed
        # with the previous lock already deleted.  An
        # entry swapped in after the re-check above is
        # preserved and described as found, never
        # silently deleted by a replace, and the
        # replaced-link warning below names the
        # captured target only when that exact link is
        # the one verified aside and removed.
        lock_state = _install_lock_entry(
            root, root_fd, lock_display,
            tmp_name=tmp_name, tmp_path=tmp,
            tmp_identity=_lock_entry_identity(
                expected_lock_stat),
            tmp_raw=payload,
            expected_exists=previous_exists,
            expected_identity=(
                previous_fp["dev"], previous_fp["ino"],
                previous_fp["mode"], previous_fp["uid"],
                previous_fp["gid"], previous_fp["nlink"],
                previous_fp["size"],
                previous_fp["mtime_ns"])
            if previous_exists else None,
            expected_raw=previous_raw
            if previous_exists and not previous_is_link
            else None,
            expected_link_target=previous_link_target
            if previous_is_link else None,
            defer_cleanup=True)
        installed_identity = \
            lock_state["installed_identity"]
        if lock_state["installed_detail"] is not None:
            lock_preserved.append(
                lock_state["installed_detail"])
    except BaseException as e:
        pending = e
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        # Delete the temp only while it is still the
        # inode mkstemp created: an entry swapped onto
        # the temp name is preserved and named below,
        # never silently unlinked by cleanup.
        try:
            if root_fd is not None:
                tmp_now = os.stat(
                    tmp_name, dir_fd=root_fd,
                    follow_symlinks=False)
            else:
                tmp_now = os.lstat(tmp)
        except (FileNotFoundError, NotADirectoryError):
            tmp_now = None
        except OSError:
            tmp_now = None
            orphan_tmp = os.path.lexists(tmp)
        if tmp_now is not None:
            if (tmp_now.st_dev, tmp_now.st_ino) == \
                    tmp_created_identity:
                try:
                    if root_fd is not None:
                        os.unlink(tmp_name,
                                  dir_fd=root_fd)
                    else:
                        os.unlink(tmp)
                except OSError:
                    orphan_tmp = os.path.lexists(tmp)
            else:
                orphan_tmp = True
    if orphan_tmp and not (
            isinstance(pending, PackageError) and
            tmp_name in pending.message_en):
        if root_fd is not None:
            os.close(root_fd)
        # The preserved temp is named without swallowing
        # the original failure: that failure may itself
        # name a preserved previous lock at its backup
        # name, and losing it here would orphan that
        # entry silently.  Raised outside the except
        # block, unchained, from extracted fields only.
        if isinstance(pending, PackageError):
            fields = (pending.code, pending.message_en,
                      pending.message_ar, pending.fix_en,
                      pending.fix_ar, pending.file,
                      dict(pending.data))
            del pending
            code, detail_en, detail_ar, fix_en, fix_ar, \
                file, data = fields
            raise PackageError(
                code,
                f"{detail_en}; also its temporary file "
                f'"{tmp_name}" could not be removed and '
                f"was left in place rather than hidden "
                f"-- remove the named entries "
                f"deliberately",
                f"{detail_ar}؛ وكمان ملفه المؤقت "
                f'"{tmp_name}" ما اتشالش واتساب في مكانه '
                f"بدل ما يستخبى — شيل البنود المسماة بقصد",
                fix_en, fix_ar, file=file,
                data=data) from None
        del pending
        raise PackageError(
            "ONX-E7401",
            f'lock failed and its temporary file '
            f'"{tmp_name}" could not be '
            f"removed; it was left in place rather "
            f"than hidden -- remove it deliberately",
            f"القفل فشل وملفه المؤقت "
            f'"{tmp_name}" ما اتشالش؛ اتساب '
            f"في مكانه بدل ما يستخبى — شيله بقصد",
            "remove the temporary file deliberately",
            "شيل الملف المؤقت بقصد") from None
    if pending is not None:
        if root_fd is not None:
            os.close(root_fd)
        if isinstance(pending, OSError):
            detail = getattr(pending, "strerror", None) or \
                type(pending).__name__
            del pending
            _write_err(f'"{lock_display}"',
                       f'"{lock_display}"', detail,
                       file=lock_display)
        raise pending
    # Post-write re-verification: the mkstemp/write/
    # replace window is after the re-resolve comparison
    # above, so corrupting a package source inside
    # mkstemp used to succeed with source junk beside
    # the new lock.  Compare the root manifest and
    # every source fingerprint again (a corrupted
    # source moves its ctime even with bytes/mode/mtime
    # restored, and no second resolved copy of every
    # package file is retained), bind the
    # lock bytes on disk to the payload and the root
    # identity to its snapshot; on any move, put the
    # previous lock back (or remove the new one when
    # none existed, only while it is still the inode
    # this write installed) and fail explicitly.
    def root_identity_intact():
        # Writing the lock legitimately moves the root
        # directory's ctime/mtime, so after the write
        # only identity (dev/ino, link shape) binds --
        # a swapped root still mismatches.  The NTFS
        # ChangeTime pair (indices 9, 10) is the Windows
        # counterpart of the ctime pair (2, 7): creating
        # the lock temp and replacing onx.lock inside
        # the root moves the root's own ChangeTime, so
        # binding it here refused every pkg lock on
        # Windows (run 94) for this operation's own
        # write.  Excluding it is parity with the POSIX
        # ctime allowance, not a weaker check: dev/ino
        # and link shape still bind here, and the root
        # state comparison below (mode, ownership,
        # xattrs, listing with onx.lock the only added
        # entry) plus the manifest/source/lock
        # fingerprints still refuse a planted stranger,
        # a chmod/setxattr or corrupted content in the
        # write window.  ChangeTime still binds in
        # _check_project_root_identity, where no write
        # of ours precedes the check, so a root renamed
        # away and back during the package check is
        # still refused before anything is written.
        if root_snapshot is None:
            return True
        now = _project_root_identity(root)
        if now is None:
            return False
        return all(now[index] == root_snapshot[index]
                   for index in range(len(now))
                   if index not in (2, 7, 9, 10))

    # Bound fingerprints of the state this lock leaves:
    # captured after the write (the root and lock entries
    # legitimately moved) and compared in every pass
    # below, against both the disk now and the pre-check
    # capture for every entry the write itself does not
    # move.  They ride in the result so the caller's
    # post-print guard compares the disk against this
    # bound state -- bytes, identity and metadata --
    # instead of re-verifying a coherent replacement.
    bound_fingerprints = _protected_fingerprints(
        root, packages)
    # Cleanup phase for the passes below: while the
    # temp and the previous entry are still preserved
    # at their deferred names, exactly those names may
    # be added to the root listing, and the installed
    # lock legitimately carries one extra link (the
    # temp name) while that name still points at its
    # inode.  Each cleanup stage below narrows the
    # allowance and re-captures the bound state, so
    # the final passes judge the exact state success
    # would leave.
    lock_phase = {
        "added": tuple(
            name for name in
            (tmp_name,
             lock_state["backup_name"] if lock_state
             else None)
            if name),
        "deferred": True,
    }

    # Passes, lock last in each: the sequential
    # root -> lock -> manifest/source order used to
    # bless a lock corrupted during the final source
    # check, success beside junk with no restore of
    # the previous lock.  Corruption during any step
    # of a pass is caught by a later step of the same
    # pass, a later cleanup phase, or the next pass,
    # and any failure below puts the previous lock
    # back.
    def lock_bytes_intact():
        """Installed lock bytes are exactly the payload.

        Read through a no-follow descriptor bound to
        the installed inode: while cleanup is deferred
        the lock legitimately has two names (its own
        and the temp's), so the fingerprint raw capture
        -- sole-link only, by design -- cannot supply
        the bytes for this comparison.
        """
        try:
            if root_fd is not None:
                fd = os.open(
                    LOCK_NAME,
                    os.O_RDONLY
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_CLOEXEC", 0),
                    dir_fd=root_fd)
            else:
                fd = os.open(
                    lock_path,
                    os.O_RDONLY
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            return False
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or \
                    info.st_size != len(payload) or \
                    (installed_identity is not None and
                     (info.st_dev, info.st_ino) !=
                     installed_identity):
                return False
            chunks = []
            remaining = len(payload) + 1
            while remaining > 0:
                chunk = os.read(fd, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks) == payload
        except OSError:
            return False
        finally:
            os.close(fd)

    def post_check_pass():
        if not root_identity_intact():
            return ("the project root changed during "
                    "the lock write")
        if _path_fingerprint(
                os.path.join(root, MANIFEST_NAME)) != \
                root_manifest_before or not \
                _source_fingerprints_unchanged(
                    root, packages):
            return ("package sources changed during "
                    "the lock write")
        # Every protected entry the lock write does not
        # itself move must still equal its pre-check
        # fingerprint, and the whole bound state must
        # still be the disk: a chmodded installed file
        # or a stranger planted in .onx/packages during
        # the check or write refuses here (previous lock
        # restored below), never rides into the bound
        # state the post-print guard will trust.
        if any(bound_fingerprints.get(key) != fingerprint
               for key, fingerprint in
               early_fingerprints.items()
               if key not in (("project_root",),
                              ("root_lock",))) or \
                _protected_fingerprints(
                    root, packages) != bound_fingerprints:
            return ("protected package content changed "
                    "during the lock write")
        # The two entries excluded above bind against
        # independent expectation instead, in every
        # pass: the root against its pre-check state
        # (times aside, the lock itself and the
        # deferred temp/backup names the only entries
        # the write may add -- a chmod, setxattr or
        # planted stranger in the root during the write
        # refuses here), and the new lock against the
        # mode/xattrs/mtime/owner/link count fixed
        # before the replace, never against the bound
        # capture taken after it.
        if not _project_root_state_matches(
                early_root_state,
                _project_root_state(root),
                added=(LOCK_NAME,) + lock_phase["added"],
                size_may_grow=True):
            return ("the project root changed during "
                    "the lock write")
        expected_nlink = expected_lock_stat.st_nlink \
            if expected_lock_stat is not None else None
        if lock_phase["deferred"] and \
                expected_nlink is not None:
            try:
                if root_fd is not None:
                    tmp_now = os.stat(
                        tmp_name, dir_fd=root_fd,
                        follow_symlinks=False)
                else:
                    tmp_now = os.lstat(tmp)
            except OSError:
                tmp_now = None
            if tmp_now is not None and \
                    installed_identity is not None and \
                    (tmp_now.st_dev, tmp_now.st_ino) == \
                    installed_identity:
                expected_nlink += 1
        lock_now = _path_fingerprint(
            lock_path, raw_limit=MAX_LOCK_BYTES)
        if not lock_bytes_intact() or (
                installed_identity is not None and
                (lock_now.get("dev"), lock_now.get("ino"))
                != installed_identity) or \
                expected_lock_stat is None or \
                not lock_now.get("exists") or \
                not stat.S_ISREG(lock_now["mode"]) or \
                (expected_lock_mode is not None and
                 stat.S_IMODE(lock_now["mode"]) !=
                 expected_lock_mode) or \
                lock_now.get("uid") != \
                expected_lock_stat.st_uid or \
                lock_now.get("gid") != \
                expected_lock_stat.st_gid or \
                lock_now.get("nlink") != \
                expected_nlink or \
                lock_now.get("size") != len(payload) or \
                lock_now.get("mtime_ns") != \
                expected_lock_stat.st_mtime_ns or \
                lock_now.get("link") is not None or \
                not _new_lock_xattrs_match(
                    created_lock_xattrs,
                    lock_now.get("xattrs")):
            return (f"{LOCK_NAME} on disk is not the "
                    f"lock this operation wrote")
        # Bound manifest bytes too: the fingerprint
        # above was captured after the re-resolve, so
        # a manifest corrupted between resolve and
        # that capture would match its own junk
        # fingerprint; the resolved bytes are truth.
        if not _bound_raw_intact(root, root_raw, None) \
                or not lock_bytes_intact():
            return ("package sources changed during "
                    "the lock write")
        return None

    def run_post_passes(count):
        try:
            for _pass in range(count):
                detail = post_check_pass()
                if detail is not None:
                    return detail
        except PackageError as e:
            return e.message_en
        return None

    # Verify with the temp and previous entry still
    # preserved, then delete the temp, verify again,
    # delete the previous entry, and verify the exact
    # final state twice.  The backup is never deleted
    # before a verification pass has judged the
    # installed lock, and a preserved entry at any
    # cleanup stage becomes a verification failure
    # carried into the recovery below -- with the
    # preserved detail named there -- instead of an
    # error raised past recovery with a polluted lock
    # installed and the previous lock gone.
    post_detail = run_post_passes(1)
    if post_detail is None and lock_preserved:
        post_detail = (
            f"{LOCK_NAME} changed during the lock write")
    if post_detail is None:
        preserved = lock_state["cleanup"](("tmp",))
        if preserved:
            lock_preserved.extend(preserved)
            post_detail = (
                "a lock entry this operation owned "
                "could not be removed exactly as "
                "verified during the lock write")
    if post_detail is None:
        bound_fingerprints = _protected_fingerprints(
            root, packages)
        lock_phase["added"] = tuple(
            name for name in
            (lock_state["backup_name"],) if name)
        lock_phase["deferred"] = False
        post_detail = run_post_passes(1)
    if post_detail is None:
        preserved = lock_state["cleanup"](("backup",))
        if preserved:
            lock_preserved.extend(preserved)
            post_detail = (
                "a lock entry this operation owned "
                "could not be removed exactly as "
                "verified during the lock write")
    if post_detail is None:
        bound_fingerprints = _protected_fingerprints(
            root, packages)
        lock_phase["added"] = ()
        post_detail = run_post_passes(2)
    if post_detail is not None:
        restored = False
        restore_detail = None
        recovery_note_en = None
        recovery_note_ar = None
        backup_consumed = False
        try:
            if not root_identity_intact():
                raise PackageError(
                    "ONX-E7402",
                    "project root changed during the "
                    "lock write",
                    "جذر المشروع اتغيّر أثناء كتابة القفل",
                    "retry deliberately",
                    "حاول تاني بقصد")
            # Restoring goes through the same
            # no-overwrite install as the write itself:
            # the current lock entry is moved aside and
            # verified as the inode this operation
            # installed before anything replaces or
            # removes it, so an entry swapped in during
            # the post-write window is preserved and
            # named instead of silently overwritten by
            # the restore.  While the exact previous
            # entry is still preserved at its deferred
            # backup name and verifies there, it is the
            # entry restored -- inode, bytes and
            # metadata -- not a recreation; a junction
            # has no no-replace recreation spelling, so
            # the installed lock is removed and the
            # junction stays preserved at its named
            # backup for deliberate restoration.  Only
            # when the backup is already cleaned up,
            # swapped or vanished does recovery fall
            # back to recreating the previous bytes/link
            # from the captured state, with the backup
            # entry itself named below either way.
            backup_name = lock_state["backup_name"] \
                if lock_state else None
            backup_st = lock_state["backup_st"]() \
                if lock_state else None
            backup_verified = bool(
                lock_state and backup_name
                and not lock_state["backup_cleaned"]()
                and lock_state["verify_backup"]())
            if backup_verified and backup_st is not None \
                    and (stat.S_ISREG(backup_st.st_mode)
                         or stat.S_ISLNK(
                             backup_st.st_mode)):
                # The installed lock may itself have
                # been deleted in the tamper window;
                # then the exact previous entry installs
                # into the absent name directly, still
                # no-replace against a fresh plant.
                lock_present = os.path.lexists(lock_path)
                _install_lock_entry(
                    root, root_fd, lock_display,
                    expected_exists=lock_present,
                    expected_identity=installed_identity
                    if lock_present else None,
                    restore_backup_name=backup_name,
                    restore_identity=(
                        previous_fp["dev"],
                        previous_fp["ino"],
                        previous_fp["mode"],
                        previous_fp["uid"],
                        previous_fp["gid"],
                        previous_fp["nlink"],
                        previous_fp["size"],
                        previous_fp["mtime_ns"]),
                    restore_raw=previous_raw
                    if not previous_is_link else None,
                    restore_link_target=
                    previous_link_target
                    if previous_is_link else None)
                # The exact restore deleted its backup
                # duplicate itself; its absence below is
                # consumption, not a vanished previous.
                backup_consumed = True
                restored = (
                    _is_link(lock_path) and
                    _normalize_link_target(
                        os.readlink(lock_path)) ==
                    previous_link_target
                    if previous_is_link else
                    _path_fingerprint(
                        lock_path,
                        raw_limit=MAX_LOCK_BYTES).get(
                            "raw") == previous_raw)
            elif backup_verified and previous_is_link:
                if os.path.lexists(lock_path):
                    _install_lock_entry(
                        root, root_fd, lock_display,
                        expected_exists=True,
                        expected_identity=installed_identity,
                        remove_only=True)
                recovery_note_en = (
                    f"the new {LOCK_NAME} was removed "
                    f"and the previous {LOCK_NAME} link "
                    f"was preserved at \"{backup_name}\" "
                    f"in the project root, named here "
                    f"for deliberate restoration rather "
                    f"than deleted")
                recovery_note_ar = (
                    f"{LOCK_NAME} الجديد اتشال ورابط "
                    f"{LOCK_NAME} السابق اتحفظ في "
                    f'"{backup_name}" في جذر المشروع، '
                    f"واتسمّى هنا للاسترداد بقصد بدل ما "
                    f"يتحذف")
            elif previous_exists and \
                    previous_raw is not None:
                tmp_dir = root
                if root_fd is not None and os.path.isdir(
                        "/proc/self/fd"):
                    tmp_dir = f"/proc/self/fd/{root_fd}"
                rfd, rtmp = tempfile.mkstemp(
                    prefix=".onx-lock-", dir=tmp_dir)
                rtmp_created = os.fstat(rfd)
                rtmp_identity = (rtmp_created.st_dev,
                                 rtmp_created.st_ino)
                try:
                    if hasattr(os, "fchmod"):
                        os.fchmod(
                            rfd, stat.S_IMODE(
                                previous_fp["mode"]))
                    with os.fdopen(rfd, "wb") as f:
                        rfd = None
                        f.write(previous_raw)
                    rtmp_stat = os.stat(rtmp)
                    lock_present = os.path.lexists(
                        lock_path)
                    _install_lock_entry(
                        root, root_fd, lock_display,
                        tmp_name=os.path.basename(rtmp),
                        tmp_path=rtmp,
                        tmp_identity=_lock_entry_identity(
                            rtmp_stat),
                        tmp_raw=previous_raw,
                        expected_exists=lock_present,
                        expected_identity=installed_identity
                        if lock_present else None)
                except BaseException:
                    if rfd is not None:
                        try:
                            os.close(rfd)
                        except OSError:
                            pass
                    try:
                        rtmp_now = os.lstat(rtmp)
                    except OSError:
                        rtmp_now = None
                    if rtmp_now is not None and \
                            (rtmp_now.st_dev,
                             rtmp_now.st_ino) == \
                            rtmp_identity:
                        try:
                            if root_fd is not None:
                                os.unlink(
                                    os.path.basename(
                                        rtmp),
                                    dir_fd=root_fd)
                            else:
                                os.unlink(rtmp)
                        except OSError:
                            pass
                    raise
                restored = _path_fingerprint(
                    lock_path,
                    raw_limit=MAX_LOCK_BYTES).get(
                        "raw") == previous_raw
            elif previous_is_link and \
                    not previous_is_junction and \
                    previous_link_target and \
                    installed_identity is not None:
                # Put the replaced symlink itself back:
                # move only the lock inode this write
                # installed aside (verified), then
                # recreate the link with its captured
                # target (the target was never written
                # either way).  A junction has no
                # portable recreation spelling, so it
                # falls through unrestored and is named
                # as such below.
                lock_present = os.path.lexists(lock_path)
                _install_lock_entry(
                    root, root_fd, lock_display,
                    expected_exists=lock_present,
                    expected_identity=installed_identity
                    if lock_present else None,
                    install_link_target=previous_link_target)
                restored = _is_link(lock_path) and \
                    _normalize_link_target(
                        os.readlink(lock_path)) == \
                    previous_link_target
            elif not previous_exists and \
                    installed_identity is not None:
                if os.path.lexists(lock_path):
                    _install_lock_entry(
                        root, root_fd, lock_display,
                        expected_exists=True,
                        expected_identity=installed_identity,
                        remove_only=True)
                restored = not os.path.lexists(
                    lock_path)
        except PackageError as e:
            restored = False
            restore_detail = e.message_en
        except OSError as e:
            restored = False
            restore_detail = getattr(
                e, "strerror", None) or type(e).__name__
        # Preserved entries ride into the final error
        # by name: a temp not yet cleaned up is deleted
        # only while it still verifies, anything else
        # preserved; a backup entry still sitting at
        # its name (or vanished from it) is named, so
        # no previous lock is ever lost silently behind
        # a restored/removed claim.
        if lock_state is not None and \
                not lock_state["tmp_cleaned"]():
            lock_preserved.extend(
                lock_state["cleanup"](("tmp",)))
        backup_name = lock_state["backup_name"] \
            if lock_state else None
        if backup_name and lock_state is not None and \
                not lock_state["backup_cleaned"]():
            preserved_names = [item[0]
                               for item in lock_preserved]
            if lock_state["backup_st"]() is not None:
                if backup_name not in preserved_names \
                        and backup_name not in \
                        (restore_detail or "") \
                        and backup_name not in \
                        (recovery_note_en or ""):
                    lock_preserved.append((
                        backup_name,
                        f"the previous {LOCK_NAME} entry "
                        f"was preserved at "
                        f'"{backup_name}" in the project '
                        f"root and named here rather "
                        f"than deleted",
                        f'بند {LOCK_NAME} السابق اتحفظ في '
                        f'"{backup_name}" في جذر المشروع '
                        f"واتسمّى هنا بدل ما يتحذف"))
            elif previous_exists and \
                    not backup_consumed and \
                    backup_name not in preserved_names \
                    and backup_name not in \
                    (restore_detail or ""):
                lock_preserved.append((
                    backup_name,
                    f"the previous {LOCK_NAME} entry "
                    f'preserved at "{backup_name}" '
                    f"vanished during the lock write",
                    f'بند {LOCK_NAME} السابق المحفوظ في '
                    f'"{backup_name}" اختفى أثناء كتابة '
                    f"القفل"))
        if not restored:
            # A recovery that preserved a duplicate at
            # its backup name still restored the lock
            # name itself; judge that by the disk, not
            # by whether every cleanup step was clean.
            if previous_exists and \
                    previous_raw is not None and \
                    _path_fingerprint(
                        lock_path,
                        raw_limit=MAX_LOCK_BYTES).get(
                            "raw") == previous_raw:
                restored = True
            elif previous_is_link and \
                    not previous_is_junction and \
                    previous_link_target and \
                    _is_link(lock_path) and \
                    _normalize_link_target(
                        os.readlink(lock_path)) == \
                    previous_link_target:
                restored = True
            elif not previous_exists and \
                    not os.path.lexists(lock_path):
                restored = True
        if recovery_note_en is not None and \
                os.path.lexists(lock_path):
            recovery_note_en = None
            recovery_note_ar = None
        if root_fd is not None:
            os.close(root_fd)
        restored_en = (
            recovery_note_en
            if recovery_note_en is not None else
            f"the previous {LOCK_NAME} was restored"
            if restored and previous_exists else
            f"the new {LOCK_NAME} was removed"
            if restored else
            f"the previous {LOCK_NAME} link was replaced "
            f"and could not be restored, and the new "
            f"{LOCK_NAME} was left in place and must not "
            f"be trusted"
            if previous_is_link else
            f"the new {LOCK_NAME} was left in place and "
            f"must not be trusted")
        if restore_detail:
            restored_en += f" ({restore_detail})"
        restored_ar = (
            recovery_note_ar
            if recovery_note_ar is not None else
            f"{LOCK_NAME} السابق اترجّع"
            if restored and previous_exists else
            f"{LOCK_NAME} الجديد اتشال"
            if restored else
            f"رابط {LOCK_NAME} السابق اتستبدل وما اترجعش، "
            f"و{LOCK_NAME} الجديد اتساب في مكانه ومينفعش "
            f"الاعتماد عليه"
            if previous_is_link else
            f"{LOCK_NAME} الجديد اتساب في مكانه ومينفعش "
            f"الاعتماد عليه")
        preserved_en = "; ".join(
            item[1] for item in lock_preserved)
        preserved_ar = "؛ ".join(
            item[2] for item in lock_preserved)
        lock_state = None
        _err("ONX-E7402",
             f"package sources or {LOCK_NAME} changed "
             f"during the lock write ({post_detail}"
             + (f"; {preserved_en}" if preserved_en
                else "")
             + f"); {restored_en} -- run onx pkg lock "
               f"again so the checked bytes are the "
               f"locked bytes",
             f"مصادر الحزم أو {LOCK_NAME} اتغيّرت أثناء "
             f"كتابة القفل"
             + (f" ({preserved_ar})" if preserved_ar
                else "")
             + f"؛ {restored_ar} — شغّل onx pkg lock "
               f"تاني عشان البايتات المفحوصة تبقى "
               f"المقفولة",
             "run onx pkg lock again",
             "شغّل onx pkg lock تاني",
             file=lock_display,
             data={"kind": "changed",
                   "preserved": lock_preserved[0][0]}
             if lock_preserved else None)
    if root_fd is not None:
        os.close(root_fd)
    # Bound bytes and fingerprints ride in the result:
    # the caller's post-print guard compares the disk
    # against the payload this operation wrote, the
    # manifest bytes it resolved and the protected
    # fingerprints it proved, never against a state
    # captured after this return (corruption in that
    # capture window used to become the guard's truth).
    warnings = _source_path_warnings(packages)
    if previous_is_link:
        shown_target = escape_controls(_short_slot(
            _normalize_link_target(
                previous_link_target or ""), 300))
        warnings.append(
            f'warning: "{lock_display}" was a '
            f"symlink/junction to \"{shown_target}\"; "
            f"pkg lock replaced the link itself with a "
            f"regular {LOCK_NAME} file and did not write "
            f"through it -- the target was not touched / "
            f'تحذير: "{lock_display}" كان رابطًا رمزيًا '
            f'لـ"{shown_target}"؛ pkg lock استبدل الرابط '
            f"نفسه بملف {LOCK_NAME} عادي وما كتبش من "
            f"خلاله — الهدف ما اتلمسش")
    return root_manifest, packages, totals, [], {
        "manifest_raw": root_raw, "lock_raw": payload,
        "protected_fingerprints": bound_fingerprints,
        "warnings": warnings}

def cmd_lock(root, display_root=None, check_fn=None, *,
             allow_unchecked=False, on_wait=None):
    """_cmd_lock under the project lock, freeing bytes.

    A resolve failure, a check_fn failure, a changed-source
    wrap and a lock-write failure alike leave with their
    traceback frames cleared (see _free_error_frames), so
    the diagnostic the caller holds retains no package
    bytes.  Success returns the packages deliberately.
    With no check_fn this refuses before writing anything
    (see _require_check_fn) unless allow_unchecked=True
    declares the skip.  The whole operation holds the
    exclusive inter-process project lock (see
    _project_operation_lock); ``on_wait`` announces a
    wait for a concurrent pkg lock/install.
    """
    _require_check_fn(check_fn, allow_unchecked,
                      "lock", "قفل")
    try:
        with _project_operation_lock(
                root, display_root, "lock", "قفل",
                on_wait=on_wait):
            return _cmd_lock(
                root, display_root, check_fn,
                allow_unchecked=allow_unchecked)
    except BaseException as e:
        _free_error_frames(e)
        raise


def _inventory_packages_base(base, display_prefix):
    """(names, fingerprint) of a package-shaped tree, or refuse.

    What is there must be exactly a tree an earlier install
    could have written: real directories named as packages
    (at most MAX_PACKAGES of them), each holding only a
    root onx.toml and importable .onx regular files with
    portable components, no symlinks or
    hard links, no hidden or empty directories, and no
    case/normalization collision between files or their
    directories.  The declared shape limits bind here too,
    counted as the inventory walks: per package and across
    all packages together the file-count and byte limits,
    the per-file size limits, one path at most
    MAX_PACKAGE_PATH_DEPTH components / MAX_PORTABLE_PATH_CHARS
    characters, and every fingerprinted path together at
    most MAX_TOTAL_PACKAGE_COMPONENTS components -- charged
    arithmetically from depth/length before the relative
    path string is built, so a previous tree of deep paths
    cannot amplify a bounded enumeration into unbounded
    fingerprint strings.  Anything else is somebody's
    content, not ours to delete: refuse by name and leave
    every byte exactly as found.  The fingerprint (relative
    path, kind, size, mtime, inode, ctime, mode, nlink)
    lets install prove the tree it is about to replace or delete
    is the tree it inventoried, so content changed or added
    during the language check is detected instead of
    silently deleted -- inode and ctime included because a
    file replaced during the check can carry the same size
    and a restored mtime, but not the same inode or ctime.
    Enumeration is bounded; an unreadable entry is named,
    not skipped.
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

    def fingerprint_entry(full, rel, kind):
        try:
            st = os.lstat(full)
        except (OSError, ValueError) as e:
            refuse(
                f'"{display_prefix}/{rel}", which cannot be '
                f"read "
                f"({getattr(e, 'strerror', None) or type(e).__name__})",
                f'"{display_prefix}/{rel}" ومش قادر يتقرأ '
                f"({getattr(e, 'strerror', None) or type(e).__name__})")
        return (rel, kind, st.st_size, st.st_mtime_ns,
                st.st_ino, st.st_ctime_ns,
                stat.S_IMODE(st.st_mode), st.st_nlink)

    stdlib = _stdlib_names()
    names = []
    fingerprint = []
    total_files = 0
    total_bytes = 0
    total_file_components = 0
    total_components = 0
    total_chars = 0

    def charge_path(entry, depth, internal_len, is_file=False):
        """Path-shape budget, charged before rel is built.

        ``depth`` / ``internal_len`` describe the path
        inside its package (the shape package_files and
        the lock declare).  File paths charge the lock's
        own component budget; every fingerprinted path
        (directory prefixes and package name included)
        charges the previous-tree fingerprint budget, in
        components and in characters -- a shallow tree of
        long names retains as many fingerprint characters
        as a deep comb, and depth alone never sees it.
        """
        nonlocal total_components, total_file_components
        nonlocal total_chars
        if depth > MAX_PACKAGE_PATH_DEPTH or \
                internal_len > MAX_PORTABLE_PATH_CHARS:
            refuse(
                f'previous installed package "{entry}", '
                f"whose paths exceed the declared "
                f"path-shape limits "
                f"({MAX_PACKAGE_PATH_DEPTH} components, "
                f"{MAX_PORTABLE_PATH_CHARS} characters); "
                f"no install writes such a tree",
                f'الحزمة المثبتة السابقة "{entry}" ومساراتها '
                f"فوق حدود شكل المسار المعلنة "
                f"({MAX_PACKAGE_PATH_DEPTH} مكوّن، "
                f"{MAX_PORTABLE_PATH_CHARS} حرف)؛ مفيش تثبيت "
                f"بيكتب شجرة كده")
        total_components += depth + 1
        total_chars += len(entry) + 1 + internal_len \
            if internal_len else len(entry)
        if total_components > MAX_PREVIOUS_TREE_COMPONENTS \
                or total_chars > MAX_PREVIOUS_TREE_CHARS:
            refuse(
                f'the previous installed tree, whose paths '
                f"carry more than the declared "
                f"{MAX_PREVIOUS_TREE_COMPONENTS} path "
                f"components or "
                f"{MAX_PREVIOUS_TREE_CHARS} path "
                f"characters in total across all packages; "
                f"no install writes such a tree",
                f"الشجرة المثبتة السابقة ومساراتها شايلة أكتر "
                f"من حد مكونات/حروف المسار المعلن "
                f"{MAX_PREVIOUS_TREE_COMPONENTS} مكوّن / "
                f"{MAX_PREVIOUS_TREE_CHARS} حرف إجمالًا عبر "
                f"كل الحزم؛ مفيش تثبيت بيكتب شجرة كده")
        if is_file:
            total_file_components += depth
            if total_file_components > \
                    MAX_TOTAL_PACKAGE_COMPONENTS:
                refuse(
                    f'the previous installed tree, whose '
                    f"file paths carry more than the "
                    f"declared "
                    f"{MAX_TOTAL_PACKAGE_COMPONENTS} path "
                    f"components in total across all "
                    f"packages; no install writes such a "
                    f"tree",
                    f"الشجرة المثبتة السابقة ومسارات ملفاتها "
                    f"شايلة أكتر من حد مكونات المسار المعلن "
                    f"{MAX_TOTAL_PACKAGE_COMPONENTS} إجمالًا "
                    f"عبر كل الحزم؛ مفيش تثبيت بيكتب شجرة كده")

    def claim(claims, parts, is_dir, rel):
        """One claimed path prefix, folded like the lock's.

        "Sub/helper.onx" beside "sub/other.onx" is one
        directory on a case/normalization-insensitive
        filesystem: no install writes both, so the tree
        holding both is not ours to delete.  The trie is
        bounded by the component budget charged above.
        """
        children = claims
        for depth, part in enumerate(parts, 1):
            dir_here = depth < len(parts) or is_dir
            key = unicodedata.normalize(
                "NFC", part).casefold()
            node = children.get(key)
            if node is None:
                node = [part, dir_here, {}]
                children[key] = node
            elif node[1] != dir_here or node[0] != part:
                refuse(
                    f'"{display_prefix}/{rel}", which '
                    f"collides with another previous-tree "
                    f"path in letter case or Unicode "
                    f"normalization; no install writes "
                    f"such a tree",
                    f'"{display_prefix}/{rel}" وبيتصادم مع '
                    f"مسار تاني في الشجرة السابقة في حالة "
                    f"الأحرف أو تطبيع يونيكود؛ مفيش تثبيت "
                    f"بيكتب شجرة كده")
            children = node[2]

    # The base directory itself is fingerprinted by inode
    # and mode (rel "."): an empty packages tree planted,
    # removed, swapped or chmodded during the language
    # check changes the fingerprint even though it holds
    # no package names, so it is never silently deleted
    # by the swap.  Size, times and nlink are normalized
    # away: moving the tree aside and deleting its
    # children change them, and the post-move inventory
    # must still match -- its mode none of those moves.
    try:
        base_st = os.lstat(base)
    except (OSError, ValueError) as e:
        refuse(
            f'"{display_prefix}", which cannot be read '
            f"({getattr(e, 'strerror', None) or type(e).__name__})",
            f'"{display_prefix}" ومش قادر يتقرأ '
            f"({getattr(e, 'strerror', None) or type(e).__name__})")
    fingerprint.append(
        (".", "dir", 0, 0, base_st.st_ino, 0,
         stat.S_IMODE(base_st.st_mode), 0))
    walk_budget = {"entries": 0}
    for entry in _listdir_bounded(
            base, "ONX-E7404", f'"{display_prefix}"',
            f'"{display_prefix}"'):
        if len(names) >= MAX_PACKAGES:
            refuse(
                f'the previous installed tree, which holds '
                f"more than the declared {MAX_PACKAGES}"
                f"-package limit; no install writes such "
                f"a tree",
                f"الشجرة المثبتة السابقة وفيها أكتر من حد "
                f"الحزم المعلن {MAX_PACKAGES}؛ مفيش تثبيت "
                f"بيكتب شجرة كده")
        pkg_root = os.path.join(base, entry)
        if _is_link(pkg_root) or \
                not os.path.isdir(pkg_root) or \
                len(entry) > 64 or \
                not _NAME_RE.match(entry) or \
                entry in _RESERVED_NAMES or entry in stdlib:
            refuse(f'unexpected "{display_prefix}/{entry}"',
                   f'"{display_prefix}/{entry}" غير المتوقع')
        names.append(entry)
        charge_path(entry, 0, 0)
        fingerprint.append(
            fingerprint_entry(pkg_root, entry, "dir"))
        pending_rels = {}
        claims = {}
        seen_stems = {}
        pkg_files = 0
        pkg_bytes = 0
        entry_kinds = {}
        for dirpath, dirnames, filenames, walk_node in _walk_bounded(
                pkg_root, "ONX-E7404",
                f'previous installed package "{entry}"',
                f'الحزمة المثبتة السابقة "{entry}"',
                budget=walk_budget,
                entry_kinds_out=entry_kinds):
            if walk_node[0] is None:
                dir_rel, dir_depth, dir_len = \
                    entry, 0, len(entry)
            else:
                dir_rel, dir_depth, dir_len = \
                    pending_rels.pop(
                        (id(walk_node[0]), walk_node[1]))
                # Fingerprint at the visit, not when the
                # parent named it: a comb frontier the
                # path budget refuses never pays the
                # lstat (run 102).  The walk identity
                # checks bind the directory between the
                # parent listing and this visit.
                fingerprint.append(fingerprint_entry(
                    dirpath, dir_rel, "dir"))
            if not dirnames and not filenames:
                refuse(
                    f'empty directory '
                    f'"{display_prefix}/{dir_rel}"',
                    f'المجلد الفارغ '
                    f'"{display_prefix}/{dir_rel}"')
            for dirname in dirnames:
                child_depth = dir_depth + 1
                child_len = dir_len + 1 + len(dirname)
                charge_path(entry, child_depth,
                            child_len - len(entry) - 1)
                full = os.path.join(dirpath, dirname)
                rel = _child_rel(dir_rel, dirname)
                pending_rels[(id(walk_node), dirname)] = \
                    (rel, child_depth, child_len)
                kind = entry_kinds.get(dirname)
                if (kind[0] if kind is not None else
                        _is_link(full)) or \
                        dirname.startswith(".") or \
                        not _is_portable_component(dirname):
                    refuse(f'"{display_prefix}/{rel}"',
                           f'"{display_prefix}/{rel}"')
                claim(claims, rel.split("/")[1:], True, rel)
            for filename in filenames:
                file_depth = dir_depth + 1
                file_len = dir_len + 1 + len(filename)
                charge_path(entry, file_depth,
                            file_len - len(entry) - 1,
                            is_file=True)
                full = os.path.join(dirpath, filename)
                rel = _child_rel(dir_rel, filename)
                stem = filename[:-4] \
                    if filename.endswith(".onx") else None
                kind = entry_kinds.get(filename)
                if (kind[0] or not kind[2]
                        if kind is not None else
                        _is_link(full) or
                        not os.path.isfile(full)) or \
                        not _is_portable_component(filename) or \
                        (filename == MANIFEST_NAME and
                         dirpath != pkg_root) or \
                        (filename != MANIFEST_NAME and (
                            stem is None or len(stem) > 64 or
                            not _NAME_RE.match(stem) or
                            stem in _RESERVED_NAMES or
                            stem in stdlib or stem == "main")):
                    refuse(f'"{display_prefix}/{rel}"',
                           f'"{display_prefix}/{rel}"')
                if stem is not None:
                    # Unique stem inside the package
                    # (5.4-13): no install writes a tree
                    # repeating one, so it is not ours to
                    # delete either.
                    if stem in seen_stems:
                        refuse(
                            f'"{display_prefix}/{rel}", which '
                            f'repeats the module stem '
                            f'"{stem}" of '
                            f'"{display_prefix}/'
                            f'{seen_stems[stem]}"',
                            f'"{display_prefix}/{rel}" وبيكرر '
                            f'جذع الوحدة "{stem}" بتاع '
                            f'"{display_prefix}/'
                            f'{seen_stems[stem]}"')
                    seen_stems[stem] = rel
                pkg_files += 1
                total_files += 1
                if pkg_files > MAX_PACKAGE_FILES or \
                        total_files > MAX_TOTAL_PACKAGE_FILES:
                    refuse(
                        f'previous installed package '
                        f'"{entry}", which holds more than '
                        f"the declared file limits "
                        f"({MAX_PACKAGE_FILES} files per "
                        f"package, "
                        f"{MAX_TOTAL_PACKAGE_FILES} total); "
                        f"no install writes such a tree",
                        f'الحزمة المثبتة السابقة "{entry}" '
                        f"وفيها أكتر من حدود الملفات المعلنة "
                        f"({MAX_PACKAGE_FILES} ملف لكل حزمة، "
                        f"{MAX_TOTAL_PACKAGE_FILES} إجمالًا)؛ "
                        f"مفيش تثبيت بيكتب شجرة كده")
                claim(claims, rel.split("/")[1:], False, rel)
                entry_fingerprint = fingerprint_entry(
                    full, rel, "file")
                if entry_fingerprint[-1] > 1:
                    # A hard link is another name for a file
                    # outside the tree: not ours to delete.
                    refuse(
                        f'"{display_prefix}/{rel}", which '
                        f"is a hard link",
                        f'"{display_prefix}/{rel}" وهو رابط '
                        f"صلب")
                size = entry_fingerprint[2]
                size_limit = MAX_MANIFEST_BYTES \
                    if filename == MANIFEST_NAME \
                    else MAX_FILE_BYTES
                pkg_bytes += size
                total_bytes += size
                if size > size_limit or \
                        pkg_bytes > MAX_PACKAGE_BYTES or \
                        total_bytes > MAX_TOTAL_PACKAGE_BYTES:
                    refuse(
                        f'previous installed package '
                        f'"{entry}", which holds more than '
                        f"the declared size limits "
                        f"({MAX_FILE_BYTES} bytes per file, "
                        f"{MAX_PACKAGE_BYTES} per package, "
                        f"{MAX_TOTAL_PACKAGE_BYTES} total); "
                        f"no install writes such a tree",
                        f'الحزمة المثبتة السابقة "{entry}" '
                        f"وفيها أكتر من حدود الحجم المعلنة "
                        f"({MAX_FILE_BYTES} بايت لكل ملف، "
                        f"{MAX_PACKAGE_BYTES} لكل حزمة، "
                        f"{MAX_TOTAL_PACKAGE_BYTES} إجمالًا)؛ "
                        f"مفيش تثبيت بيكتب شجرة كده")
                fingerprint.append(entry_fingerprint)
        # A previous package missing its manifest or entry
        # module is still package-shaped here: install is
        # the deliberate repair for a tampered installed
        # tree, so that shape is replaced (and reported),
        # never a reason to refuse the repair.
    return names, tuple(sorted(fingerprint))

def _previous_tree_state(onx_dir, allow=()):
    """(names, fingerprint) of the previous tree, or refuse.

    ``allow`` names entries install itself owns right now
    (its staging tree), so the previous tree can be
    re-inventoried immediately before replacement, after
    the language check, with staging already present.
    Nothing else anywhere in ``.onx`` is accepted.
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
        return [], ()
    if _is_link(onx_dir) or not os.path.isdir(onx_dir):
        refuse('".onx", which is a symlink/junction or not a '
               "directory",
               '".onx" وهو رابط رمزي أو junction أو مش مجلد')
    for entry in _listdir_bounded(
            onx_dir, "ONX-E7404", '".onx"', '".onx"'):
        if entry in allow:
            continue
        if entry != "packages":
            refuse(f'unexpected ".onx/{entry}"',
                   f'".onx/{entry}" غير المتوقع')
    base = os.path.join(onx_dir, "packages")
    if not os.path.lexists(base):
        return [], ()
    if _is_link(base) or not os.path.isdir(base):
        refuse('".onx/packages", which is a symlink/junction or not a '
               "directory",
               '".onx/packages" وهو رابط رمزي أو junction أو مش مجلد')
    return _inventory_packages_base(base, ".onx/packages")


def _previous_tree_inventory(onx_dir, allow=()):
    """Names of the previous installed packages, or refuse."""
    names, _fingerprint = _previous_tree_state(onx_dir, allow)
    return names


def _verify_locked_base(base, packages, abort, label_en,
                        label_ar_pkg, label_ar_pkgs,
                        base_fd=None):
    """A packages base is exactly the locked tree, or abort.

    Every byte is re-fingerprinted against the lock, with
    bounded enumeration and no reading of unexpected
    extras.  Run on the staged tree before replacement and
    on the installed tree after the swap, before the
    previous tree is deleted: a file changed, added or
    deleted in either window is detected instead of being
    installed (or left installed) as if it were the
    checked, locked code.  Hashing is relative to each
    package root pinned by descriptor chain from
    ``base_fd`` (the pinned staging/.onx descriptor the
    caller holds), never by re-walking the base path.
    """
    if _is_link(base) or not os.path.isdir(base):
        abort(f"the {label_en} packages tree changed "
              f"during install",
              f"شجرة {label_ar_pkgs} اتغيّرت أثناء التثبيت")
    entries = _listdir_bounded(
        base, "ONX-E7402", f"the {label_en} packages",
        label_ar_pkgs, root_fd=base_fd)
    if entries != sorted(pkg["name"] for pkg in packages):
        abort(
            f"the {label_en} packages "
            f"{_display_list(entries)} do not match "
            f"{LOCK_NAME}",
            f"{label_ar_pkgs} {_display_list(entries)} مش "
            f"مطابقة لـ{LOCK_NAME}")
    total_bytes = 0
    walk_budget = {"entries": 0}
    # Shared across every package, as in _installed_files.
    file_budget = {"file_chars": 0}
    for pkg in packages:
        name = pkg["name"]
        pkg_root = os.path.join(base, name)
        if _is_link(pkg_root) or \
                not os.path.isdir(pkg_root):
            abort(f'{label_en} package "{name}" is missing '
                  f"or a symlink/junction",
                  f'{label_ar_pkg} "{name}" مفقودة أو رابط '
                  f"رمزي", package=name)
        def pin_failed(e, name=name):
            abort(f'{label_en} package "{name}" is missing '
                  f"or a symlink/junction",
                  f'{label_ar_pkg} "{name}" مفقودة أو رابط '
                  f"رمزي", package=name)
        with _pinned_dir(base, [name], root_fd=base_fd,
                         on_error=pin_failed) as pkg_fd:
            def expected_too_large(name=name):
                abort(
                    f'{label_en} package "{name}" locked '
                    f"directory paths carry more than "
                    f"the declared "
                    f"{MAX_PACKAGE_DIR_CHARS} path "
                    f"characters in total; refusing "
                    f"before materializing them all",
                    f'مسارات مجلدات {label_ar_pkg} '
                    f'"{name}" المقفولة شايلة أكتر من '
                    f"حد حروف المسار المعلن "
                    f"{MAX_PACKAGE_DIR_CHARS} حرف "
                    f"إجمالًا؛ رفض قبل تجسيدها كلها",
                    package=name)
            expected_dirs = _expected_dirs(
                pkg["file_hashes"],
                refuse=expected_too_large)
            found = {}
            found_dirs = set()
            pending_rels = {}
            extras_sample = []
            extras_count = 0
            entry_kinds = {}
            for dirpath, dirnames, filenames, walk_node in _walk_bounded(
                    pkg_root, "ONX-E7402",
                    f'{label_en} package "{name}"',
                    f'{label_ar_pkg} "{name}"',
                    budget=walk_budget, root_fd=pkg_fd,
                    entry_kinds_out=entry_kinds):
                dir_rel, dir_depth = _walk_dir_rel(
                    pending_rels, walk_node, ("", 0))
                for dirname in dirnames:
                    # Same depth/character budget as the
                    # installed verify walk, before
                    # rel/found_dirs.
                    if _charge_dir_components(
                            walk_budget, dir_depth + 1,
                            _child_rel_len(dir_rel, dirname)):
                        abort(
                            f'{label_en} package "{name}" '
                            f"directory paths carry more "
                            f"than the declared "
                            f"{MAX_PACKAGE_DIR_COMPONENTS} "
                            f"path components or "
                            f"{MAX_PACKAGE_DIR_CHARS} path "
                            f"characters in total; "
                            f"refusing before materializing "
                            f"their relative paths",
                            f'مسارات مجلدات {label_ar_pkg} '
                            f'"{name}" شايلة أكتر من حد '
                            f"مكونات/حروف المسار المعلن "
                            f"{MAX_PACKAGE_DIR_COMPONENTS} "
                            f"مكوّن / "
                            f"{MAX_PACKAGE_DIR_CHARS} حرف "
                            f"إجمالًا؛ رفض قبل تجسيد "
                            f"مساراتها النسبية", package=name)
                    full = os.path.join(dirpath, dirname)
                    rel = _child_rel(dir_rel, dirname)
                    pending_rels[(id(walk_node),
                                  dirname)] = \
                        (rel, dir_depth + 1)
                    kind = entry_kinds.get(dirname)
                    if kind[0] if kind is not None else \
                            _is_link(full):
                        abort(
                            f'{label_en} package "{name}" '
                            f'contains symlinked/junction directory '
                            f'"{rel}"',
                            f'{label_ar_pkg} "{name}" فيها مجلد '
                            f'رابط رمزي "{rel}"', package=name)
                    found_dirs.add(rel)
                for filename in filenames:
                    full = os.path.join(dirpath, filename)
                    rel_len = _child_rel_len(
                        dir_rel, filename)
                    rel = _child_rel(dir_rel, filename)
                    if rel not in pkg["file_hashes"]:
                        # Same extra-file budget and
                        # bounded sample as the installed
                        # verify walk (see
                        # _charge_file_chars): extras are
                        # counted and charged before any
                        # retention, never sorted whole.
                        extras_count += 1
                        if _charge_file_chars(
                                walk_budget, rel_len,
                                extra=True):
                            abort(
                                f'{label_en} package '
                                f'"{name}" contains '
                                f"unexpected extra files "
                                f"whose paths carry more "
                                f"than the declared "
                                f"{MAX_PACKAGE_DIR_CHARS} "
                                f"path characters in "
                                f"total (first extras: "
                                f"{_display_list(extras_sample)}); "
                                f"refusing before "
                                f"materializing every "
                                f"extra path",
                                f'{label_ar_pkg} "{name}" '
                                f"فيها ملفات زائدة غير "
                                f"متوقعة مساراتها شايلة "
                                f"أكتر من حد حروف المسار "
                                f"المعلن "
                                f"{MAX_PACKAGE_DIR_CHARS} "
                                f"حرف إجمالًا؛ رفض قبل "
                                f"تجسيد كل مسار زائد",
                                package=name)
                        if len(extras_sample) < 50:
                            extras_sample.append(rel)
                        continue
                    if _charge_file_chars(
                            file_budget, rel_len):
                        abort(
                            f'{label_en} package "{name}" '
                            f"locked file paths carry "
                            f"more than the declared "
                            f"{MAX_LOCKED_FILE_CHARS} path "
                            f"characters in total across "
                            f"all packages; refusing "
                            f"before materializing them "
                            f"all",
                            f'مسارات ملفات {label_ar_pkg} '
                            f'"{name}" المقفولة شايلة أكتر '
                            f"من حد حروف المسار المعلن "
                            f"{MAX_LOCKED_FILE_CHARS} حرف "
                            f"إجمالًا عبر كل الحزم؛ رفض "
                            f"قبل تجسيدها كلها",
                            package=name)
                    limit = MAX_MANIFEST_BYTES \
                        if rel == MANIFEST_NAME else MAX_FILE_BYTES
                    try:
                        digest, size = _hash_regular_file(
                            pkg_root, rel, rel, limit,
                            code="ONX-E7402", root_fd=pkg_fd)
                    except PackageError:
                        found[rel] = _CHANGED
                        continue
                    total_bytes += size
                    if total_bytes > MAX_TOTAL_PACKAGE_BYTES:
                        abort(
                            f"the {label_en} packages exceed "
                            f"the declared "
                            f"{MAX_TOTAL_PACKAGE_BYTES}-byte "
                            f"total limit across all packages",
                            f"{label_ar_pkgs} عدّت حد الإجمالي "
                            f"المعلن {MAX_TOTAL_PACKAGE_BYTES} "
                            f"بايت عبر كل الحزم", package=name)
                    found[rel] = digest
            changed = sorted(
                rel for rel in set(found) | set(pkg["file_hashes"])
                if found.get(rel) != pkg["file_hashes"].get(rel))
            changed += sorted(extras_sample)
            # Extras past the sample are counted, not
            # listed; the count rides beside the display
            # list so its cap cannot hide it (60 extras
            # used to read as 50 plus "and 1 more").
            hidden_extras = extras_count - len(extras_sample)
            changed += sorted(
                rel + "/" for rel in found_dirs - expected_dirs)
            changed += sorted(
                rel + "/" for rel in expected_dirs - found_dirs)
            if changed:
                abort(
                    f'{label_en} package "{name}" does not '
                    f"match {LOCK_NAME} (changed: "
                    f"{_display_changed(changed, hidden_extras)})",
                    f'{label_ar_pkg} "{name}" مش مطابقة '
                    f"لـ{LOCK_NAME} (اتغيّر: "
                    f"{_display_changed(changed, hidden_extras)})",
                    package=name)
    # The base listing is taken again after every package
    # walk, bound to the same pinned descriptor: an entry
    # planted or swapped while hashing was under way is
    # caught here, not left beside a verified tree.
    if _listdir_bounded(
            base, "ONX-E7402",
            f"the {label_en} packages", label_ar_pkgs,
            root_fd=base_fd) != entries:
        abort(f"the {label_en} packages tree changed "
              f"during install",
              f"شجرة {label_ar_pkgs} اتغيّرت أثناء التثبيت")


def _dir_mode_identity(path):
    """(dev, ino, mode, ctime, mtime) of a real directory.

    The ``.onx`` directory itself is in no tree fingerprint
    (the previous-tree inventory starts at ``.onx/packages``),
    so a chmod of ``.onx`` during the language check used
    to pass install and stay.  Install records this when it
    pins/creates ``.onx`` (re-baselined after the staging
    directory is created inside it, which legitimately
    moves its times) and re-checks it before the swap.
    ctime/mtime ride along: a chmod round-trip that
    restores the mode, a utime, or a setxattr during the
    check moves ctime on POSIX and used to pass beside a
    successful install with the planted metadata left
    behind.  At final verification only (dev, ino, mode)
    and the captured xattrs compare against this record,
    because the swap and cleanup legitimately move
    ``.onx`` times; a fresh full identity taken after
    cleanup binds the final verification window itself.
    """
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return None
    if _is_link(path) or not stat.S_ISDIR(st.st_mode):
        return None
    return (st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode),
            st.st_ctime_ns, st.st_mtime_ns)


def _created_path(base, rel):
    """(path, display) of a created rel under ``base``."""
    if rel == "packages":
        return base, ".onx/packages"
    if rel.startswith("packages/"):
        inner = rel[len("packages/"):]
        return (os.path.join(base, *inner.split("/")),
                ".onx/packages/" + inner)
    return None


def _refresh_created(base, created):
    """Re-baseline created identities; return xattrs by rel.

    _write_tree records each entry at creation, before
    its children exist and before a file's bytes are
    written, so creation-time mtime/ctime cannot bind
    the check window.  Once the staged tree is complete
    (and again immediately after the swap rename, which
    legitimately moves the base directory's ctime), the
    inventory is refreshed from the tree as it stands:
    inode, mode, mtime, ctime and captured xattrs from
    that moment are what _created_entry_changed then
    compares, so a chmod round-trip, utime or setxattr
    during the language check is named instead of
    passing beside a successful install.  The refresh
    window itself is the declared limit: metadata moved
    between the swap rename and this re-baseline (the
    first step after it) is not distinguishable from
    the rename's own ctime move.
    """
    xattrs = {}
    for index, entry in enumerate(created or ()):
        located = _created_path(base, entry[0])
        if located is None:
            continue
        path, _display = located
        try:
            st = os.lstat(path)
        except (OSError, ValueError):
            continue
        created[index] = _entry_identity(
            entry[0], entry[1], st)
        xattrs[entry[0]] = _xattrs_of(path)
    return xattrs


def _created_entry_changed(base, created, xattrs=None):
    """Display rel of a created entry whose identity moved.

    ``created`` is _write_tree's inventory of the staged
    tree (rels under ``packages/``), re-baselined by
    _refresh_created once staged (and after the swap);
    ``base`` is where that tree sits now -- the staged
    base, or ``.onx/packages`` after the swap.  Hash
    verification cannot see a chmod of the packages base
    or a staged directory/file, and the language check's
    identity snapshot covers only package roots and
    checked files, not the base: inode, mode, mtime,
    ctime and captured xattrs are compared here, so a
    chmodded (even chmodded back), utime'd, setxattr'd
    or replaced entry is named instead of being
    installed (or left installed) as if untouched.
    """
    for entry in created or ():
        rel, kind = entry[0], entry[1]
        mtime, ino = entry[3], entry[4]
        ctime, mode = entry[5], entry[6]
        located = _created_path(base, rel)
        if located is None:
            continue
        path, display = located
        try:
            st = os.lstat(path)
        except (OSError, ValueError):
            return display
        if _is_link(path) or st.st_ino != ino or \
                stat.S_IMODE(st.st_mode) != mode or \
                st.st_mtime_ns != mtime or \
                st.st_ctime_ns != ctime or \
                (kind == "dir") != stat.S_ISDIR(st.st_mode):
            return display
        if xattrs is not None:
            recorded = xattrs.get(rel)
            if recorded is not None and \
                    _xattrs_of(path) != recorded:
                return display
    return None


def _verify_staged_tree(staging, staged_base, packages,
                        staging_fd=None, created=None,
                        created_xattrs=None):
    """The staged tree is exactly the locked tree, or abort.

    Run after writing staging and again after the language
    check, immediately before replacement.
    """
    def abort(detail_en, detail_ar, package=None):
        _err("ONX-E7402",
             f"{detail_en}; install aborted, previous tree "
             f"untouched",
             f"{detail_ar}؛ التثبيت اتوقف والشجرة السابقة "
             f"زي ما هي",
             "retry onx pkg install",
             "حاول onx pkg install تاني",
             data={"package": package} if package else None)

    if _is_link(staging) or not os.path.isdir(staging):
        abort("the staging tree changed during install",
              "شجرة المرحلة اتغيّرت أثناء التثبيت")
    entries = _listdir_bounded(
        staging, "ONX-E7402", "the staging tree",
        "شجرة المرحلة", root_fd=staging_fd)
    if entries != ["packages"]:
        abort(
            f"the staging tree contains unexpected "
            f"{_display_list(entries)}",
            f"شجرة المرحلة فيها غير المتوقع "
            f"{_display_list(entries)}")
    # Hash from the pinned staging descriptor: the base
    # is its "packages" child, reached without following
    # any component of the staging path spelling.
    with _pinned_dir(staging, ["packages"],
                     root_fd=staging_fd) as base_fd:
        _verify_locked_base(staged_base, packages, abort,
                            "staged", "الحزمة المرحلية",
                            "الحزم المرحلية",
                            base_fd=base_fd)
    # Metadata after hashes: a deleted/added file moves
    # its parent directory's times, and the hash verdict
    # names that file itself; the metadata check then
    # names what hashes cannot see (chmod round-trip,
    # utime, setxattr on the base or an entry).
    changed_entry = _created_entry_changed(
        staged_base, created, created_xattrs)
    if changed_entry is not None:
        abort(f"the staging tree changed during install "
              f"(\"{_escaped_slot(changed_entry)[0]}\" was chmodded or "
              f"replaced after it was staged)",
              f"شجرة المرحلة اتغيّرت أثناء التثبيت "
              f"(\"{_escaped_slot(changed_entry)[0]}\" صلاحياته اتغيّرت أو "
              f"اتستبدل بعد ما اتجهّز)")
    if _listdir_bounded(
            staging, "ONX-E7402", "the staging tree",
            "شجرة المرحلة",
            root_fd=staging_fd) != ["packages"]:
        abort("the staging tree changed during install",
              "شجرة المرحلة اتغيّرت أثناء التثبيت")


def _verify_installed_base(target_base, packages,
                           onx_fd=None, created=None,
                           created_xattrs=None):
    """The just-swapped installed tree matches the lock.

    Run after the swap and before the previous tree is
    deleted, while it can still be restored: a tree changed
    in the swap window must not be left installed with the
    rollback copy already gone.
    """
    def abort(detail_en, detail_ar, package=None):
        _err("ONX-E7402", detail_en, detail_ar,
             "retry onx pkg install",
             "حاول onx pkg install تاني",
             data={"package": package} if package else None)

    with _pinned_dir(os.path.dirname(target_base),
                     ["packages"],
                     root_fd=onx_fd) as base_fd:
        _verify_locked_base(target_base, packages, abort,
                            "installed", "الحزمة المثبتة",
                            "الحزم المثبتة",
                            base_fd=base_fd)
    # Metadata after hashes, as in _verify_staged_tree.
    changed_entry = _created_entry_changed(
        target_base, created, created_xattrs)
    if changed_entry is not None:
        abort(f"the installed tree changed during install "
              f"(\"{_escaped_slot(changed_entry)[0]}\" was chmodded or "
              f"replaced after it was staged)",
              f"الشجرة المثبتة اتغيّرت أثناء التثبيت "
              f"(\"{_escaped_slot(changed_entry)[0]}\" صلاحياته اتغيّرت أو "
              f"اتستبدل بعد ما اتجهّز)")


def _final_install_verify(root, packages, created=None,
                          created_xattrs=None):
    """Final .onx inventory + installed verify, or abort.

    Run after the previous tree is deleted and staging is
    cleaned up, immediately before install returns
    success: .onx must hold exactly the packages tree
    (even with zero locked packages, where the empty
    packages directory install wrote must still be there),
    and that tree must still match the lock byte for
    byte.  Content changed, added or deleted during the
    cleanup deletions is named here instead of install
    reporting success beside unverified content; it is
    left exactly as found.
    """
    def abort(detail_en, detail_ar, data=None):
        _err("ONX-E7402",
             f"final verification after install cleanup "
             f"failed: {detail_en}; the content was left "
             f"exactly as found -- remove the named "
             f"content deliberately, then run "
             f"onx pkg install again",
             f"التحقق الأخير بعد تنضيف التثبيت فشل: "
             f"{detail_ar}؛ المحتوى اتساب زي ما اتلقى "
             f"بالضبط — شيل المحتوى المسمى بقصد وبعدين "
             f"شغّل onx pkg install تاني",
             "remove the named content deliberately, then "
             "run onx pkg install again",
             "شيل المحتوى المسمى بقصد وبعدين شغّل "
             "onx pkg install تاني", data=data)

    onx_dir = os.path.join(root, ".onx")
    if _is_link(onx_dir) or not os.path.isdir(onx_dir):
        abort('".onx" is missing, a symlink/junction or not a '
              "directory after install cleanup",
              '".onx" مفقود أو رابط رمزي أو junction أو مش مجلد بعد '
              "تنضيف التثبيت")
    entries = _listdir_bounded(
        onx_dir, "ONX-E7402", '".onx"', '".onx"')
    if entries != ["packages"]:
        abort(f'".onx" contains '
              f'{_display_list(entries) or "nothing"} '
              f"after install cleanup, not exactly the "
              f"installed packages tree",
              f'".onx" فيه '
              f'{_display_list(entries) or "لا شيء"} بعد '
              f"تنضيف التثبيت، مش شجرة الحزم المثبتة بس")
    base = os.path.join(root, INSTALL_DIR)
    if _is_link(base) or not os.path.isdir(base):
        abort(f'"{INSTALL_DIR}" is missing, a '
              f"symlink/junction or not a directory after "
              f"install cleanup",
              f'"{INSTALL_DIR}" مفقود أو رابط رمزي أو junction أو مش '
              f"مجلد بعد تنضيف التثبيت")
    # Hash-verify the installed tree itself (extras,
    # empty directories and tampered bytes included),
    # wrapped from extracted fields so the diagnostic
    # retains no verification traceback.
    detail = None
    try:
        _installed_files(root, packages)
    except PackageError as e:
        detail = (e.message_en, e.message_ar, e.data)
    if detail is not None:
        abort(detail[0], detail[1], data=detail[2])
    # Metadata after hashes, as in _verify_staged_tree:
    # a file deleted during cleanup moves its parent
    # directory's times, and the hash verdict above
    # names that file; this names metadata-only tamper.
    changed_entry = _created_entry_changed(
        base, created, created_xattrs)
    if changed_entry is not None:
        abort(f'"{_escaped_slot(changed_entry)[0]}" was chmodded or replaced '
              f"during install cleanup",
              f'"{_escaped_slot(changed_entry)[0]}" صلاحياته اتغيّرت أو اتستبدل '
              f"أثناء تنضيف التثبيت")


def _pin_onx_dir(root, onx_dir):
    """(root_fd, onx_fd) with .onx pinned, or (None, None).

    The project root is opened once (its own spelling is
    the caller's choice and may be a link), then ".onx"
    is opened relative to that descriptor with
    O_NOFOLLOW, created exclusively relative to it when
    absent, and held for the whole install: staging is
    created inside the pinned directory, the swap renames
    relative to it, and cleanup removes relative to it,
    so a .onx swapped for a symlink after the previous
    tree was inventoried is refused at the pin instead
    of redirecting staging, the swap or the deletion
    outside the project.  Write failures are raised as
    OSError for the caller to name; a .onx that is a link
    or not a directory is refused by name here too, in
    case it changed after the caller's own check.
    Windows has no dir_fd/O_NOFOLLOW: (None, None) and
    the caller keeps the path-based flow with its link
    checks.
    """
    if not _supports_dir_fd():
        return None, None
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | \
        getattr(os, "O_CLOEXEC", 0)
    root_fd = os.open(root, flags)
    try:
        try:
            onx_fd = os.open(
                ".onx", flags | os.O_NOFOLLOW,
                dir_fd=root_fd)
        except FileNotFoundError:
            os.mkdir(".onx", 0o755, dir_fd=root_fd)
            onx_fd = os.open(
                ".onx", flags | os.O_NOFOLLOW,
                dir_fd=root_fd)
    except (OSError, ValueError) as e:
        try:
            os.close(root_fd)
        except OSError:
            pass
        if getattr(e, "errno", None) in \
                (errno.ELOOP, errno.ENOTDIR, errno.EEXIST):
            _err("ONX-E7404",
                 '".onx" in the project is a symlink/junction '
                 "or not a directory; refusing to install "
                 "through it (packages install inside the "
                 "project only); it was left exactly as "
                 "found",
                 '".onx" في المشروع رابط رمزي أو junction أو '
                 "مش مجلد؛ رفض التثبيت من خلاله (الحزم "
                 "بتتثبت جوه المشروع بس)؛ اتساب زي ما اتلقى "
                 "بالضبط",
                 "replace .onx with a real directory",
                 "استبدل .onx بمجلد حقيقي")
        raise
    return root_fd, onx_fd


def _create_unique_dir(parent, prefix):
    """Exclusively create parent/prefix<unguessable>, bounded.

    tempfile.mkdtemp is deliberately not used: on Windows
    it retries ANY PermissionError while the parent looks
    writable (its comment: a name collision with an
    existing directory reports PermissionError there),
    up to TMP_MAX candidate names, each retry re-checking
    isdir/access on the parent.  A genuine write denial
    therefore spins through thousands of names instead of
    failing -- run 122's staging_create test, which
    injects exactly that denial, was still inside mkdtemp
    when the 1050s watchdog named it, and a real unwritable
    .onx would hang install the same way before failing
    with a misleading "no usable name".  Here a collision
    (FileExistsError, or PermissionError with this
    candidate actually present, the Windows collision
    shape) retries a fresh 64-bit name, at most 100
    attempts like the pinned-descriptor path; a denial
    with no candidate present is a real write failure and
    propagates at once for the caller to name.
    """
    for _attempt in range(100):
        path = os.path.join(
            parent, prefix + os.urandom(8).hex())
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            continue
        except PermissionError:
            if os.path.lexists(path):
                continue
            raise
        return path
    raise OSError(errno.EEXIST,
                  "cannot create a unique directory")


def _create_staging_dir(onx_dir, onx_fd):
    """(staging_path, staging_fd) created inside pinned .onx.

    The staging directory is created exclusively by
    relative mkdir under the pinned .onx descriptor with
    an unguessable name and 0700 mode (mkdtemp's
    contract, which has no dir_fd form), then pinned by
    descriptor itself; the path spelling is kept only
    for naming and for the Windows fallback, where the
    same bounded exclusive creation runs by path under
    the checked .onx (see _create_unique_dir for why
    mkdtemp itself is not used there).
    """
    if onx_fd is None:
        return _create_unique_dir(onx_dir, ".staging-"), None
    for _attempt in range(100):
        name = ".staging-" + os.urandom(8).hex()
        try:
            os.mkdir(name, 0o700, dir_fd=onx_fd)
        except FileExistsError:
            continue
        try:
            staging_fd = os.open(
                name,
                os.O_RDONLY | os.O_NOFOLLOW |
                getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_CLOEXEC", 0),
                dir_fd=onx_fd)
        except BaseException:
            try:
                os.rmdir(name, dir_fd=onx_fd)
            except OSError:
                pass
            raise
        return os.path.join(onx_dir, name), staging_fd
    raise OSError(errno.EEXIST,
                  "cannot create a staging directory")


def _rename_in_onx(src_name, dst_name, onx_fd,
                   src_fd=None, src_path=None, dst_path=None):
    """Rename inside the pinned .onx, or by path on Windows.

    With descriptors, both names are resolved relative
    to pinned directories (the staging descriptor for
    the staged packages tree, the .onx descriptor for
    everything else), so no component of a path spelling
    is followed at swap time.
    """
    if onx_fd is not None:
        os.replace(src_name, dst_name,
                   src_dir_fd=src_fd if src_fd is not None
                   else onx_fd,
                   dst_dir_fd=onx_fd)
    else:
        os.replace(src_path, dst_path)


# A staging tree's own name shape, and the declared cap
# on orphans one install recovers: a killed install
# leaves at most one, so a crowd of them is somebody's
# content to remove deliberately, not a cleanup job.
_STAGING_ORPHAN_RE = re.compile(
    r"^\.staging-[0-9a-f]{16}\Z")
_MAX_STAGING_ORPHANS = 64


def _orphan_staging_entries(staging, display):
    """Bare-deletion entries for an orphan staging tree.

    Exactly the shape a killed install can leave: a
    private real directory holding nothing, or a
    ``packages`` tree of package-shaped directories --
    possibly partial (empty directories, a missing
    manifest or entry, a half-written file), because the
    kill can land anywhere in the staging write, but
    never a script or foreign file, a hidden or linked
    directory, a symlink/junction, a hard link, a
    repeated stem, a case collision, an extended
    attribute on any entry (a capability included), or
    content past the declared package limits.
    Anything else is not
    provably ours: refused by name and left exactly as
    found.  The entries carry full fingerprints for
    _remove_bare_tree's exact, item-by-item deletion, so
    content swapped or added after this inventory is
    preserved and named, never deleted through a link.
    """
    def refuse(what_en, what_ar):
        _err("ONX-E7404",
             f"refusing to install over {what_en}; it "
             f"is not a staging tree this tool can prove "
             f"is its own, so it was left exactly as "
             f"found -- remove it deliberately and run "
             f"onx pkg install again",
             f"رفض التثبيت فوق {what_ar}؛ دي مش شجرة "
             f"مرحلة الأداة تقدر تثبت إنها بتاعتها، "
             f"فاتسابت زي ما اتلقت بالضبط — شيلها بقصد "
             f"وشغّل onx pkg install تاني",
             "remove the named content deliberately, "
             "then run onx pkg install",
             "شيل المحتوى المسمى بقصد وبعدين شغّل "
             "onx pkg install")

    def fingerprint(full, rel, kind):
        try:
            st = os.lstat(full)
        except (OSError, ValueError) as e:
            refuse(
                f'"{display}/{rel}", which cannot be '
                f"read "
                f"({getattr(e, 'strerror', None) or type(e).__name__})",
                f'"{display}/{rel}" ومش قادر يتقرأ '
                f"({getattr(e, 'strerror', None) or type(e).__name__})")
        if _stat_is_link(st):
            refuse(f'"{display}/{rel}", which is a '
                   f"symlink/junction",
                   f'"{display}/{rel}" وهو رابط رمزي')
        if os.name != "nt" and \
                stat.S_IMODE(st.st_mode) & 0o022:
            # Staging is written mode-capped (dirs at
            # most 0755, files at most 0644, the staging
            # root private): a group/world-writable entry
            # is not a tree this tool wrote.
            refuse(f'"{display}/{rel}", which is '
                   f"group/world-writable",
                   f'"{display}/{rel}" وهو قابل للكتابة '
                   f"للمجموعة/الكل")
        if os.name != "nt":
            # The whole mode cap, not writability alone:
            # a staged file is at most 0644, so any
            # execute or special (setuid/setgid/sticky)
            # bit -- 4755, 755, 711 -- is content this
            # tool never wrote, preserved and refused
            # rather than deleted as a proven orphan; a
            # staged directory is at most 0755 the same
            # way.
            mode = stat.S_IMODE(st.st_mode)
            cap = 0o644 if kind == "file" else 0o755
            if mode & ~cap:
                refuse(
                    f'"{display}/{rel}", whose mode '
                    f"{mode:04o} is past the staging "
                    f"cap {cap:04o} (an execute or "
                    f"special bit this tool never "
                    f"writes)",
                    f'"{display}/{rel}" وصلاحياته '
                    f"{mode:04o} فوق سقف المرحلة "
                    f"{cap:04o} (بت تنفيذ أو خاص "
                    f"الأداة ما بتكتبهوش أبدًا)")
        # Staging this tool writes carries no extended
        # attributes: any xattr on an orphan entry --
        # a user.* attribute, a security.capability,
        # anything -- is content this tool never
        # wrote, preserved and refused by name rather
        # than deleted as a proven orphan.
        xattr_names = _xattr_names(full)
        if xattr_names:
            shown = escape_controls(_short_slot(
                ", ".join(sorted(xattr_names)), 300))
            refuse(
                f'"{display}/{rel}", which carries '
                f"extended attribute(s) {shown} this "
                f"tool never writes",
                f'"{display}/{rel}" وشايل سمة/سمات '
                f"ممتدة {shown} الأداة ما بتكتبهاش أبدًا")
        return (rel, kind, st.st_size, st.st_mtime_ns,
                st.st_ino, st.st_ctime_ns,
                stat.S_IMODE(st.st_mode), st.st_nlink)

    try:
        root_st = os.lstat(staging)
    except (OSError, ValueError):
        refuse(f'"{display}", which cannot be read',
               f'"{display}" ومش قادر يتقرأ')
    if _stat_is_link(root_st) or \
            not stat.S_ISDIR(root_st.st_mode):
        refuse(f'"{display}", which is a '
               f"symlink/junction or not a directory",
               f'"{display}" وهو رابط رمزي أو مش مجلد')
    if os.name != "nt" and \
            stat.S_IMODE(root_st.st_mode) & ~0o700:
        refuse(f'"{display}", which is not a private '
               f"staging directory",
               f'"{display}" وهو مش مجلد مرحلة خاص')
    root_xattrs = _xattr_names(staging)
    if root_xattrs:
        shown = escape_controls(_short_slot(
            ", ".join(sorted(root_xattrs)), 300))
        refuse(f'"{display}", which carries extended '
               f"attribute(s) {shown} this tool never "
               f"writes",
               f'"{display}" وشايل سمة/سمات ممتدة '
               f"{shown} الأداة ما بتكتبهاش أبدًا")
    entries = [(".", "dir", root_st.st_size,
                root_st.st_mtime_ns, root_st.st_ino,
                root_st.st_ctime_ns,
                stat.S_IMODE(root_st.st_mode),
                root_st.st_nlink)]
    names = _listdir_bounded(
        staging, "ONX-E7404", f'"{display}"',
        f'"{display}"')
    if not names:
        return entries
    if names != ["packages"]:
        refuse(f'"{display}", which contains '
               f"{_display_list(names)} instead of "
               f"exactly a staged packages tree",
               f'"{display}" وفيه '
               f"{_display_list(names)} بدل شجرة حزم "
               f"مرحلية بس")
    base = os.path.join(staging, "packages")
    base_entry = fingerprint(base, "packages", "dir")
    if not stat.S_ISDIR(os.lstat(base).st_mode):
        refuse(f'"{display}/packages", which is not a '
               f"directory",
               f'"{display}/packages" وهو مش مجلد')
    entries.append(base_entry)
    stdlib = _stdlib_names()
    pkg_names = _listdir_bounded(
        base, "ONX-E7404", f'"{display}/packages"',
        f'"{display}/packages"')
    if len(pkg_names) > MAX_PACKAGES:
        refuse(f'"{display}/packages", which holds '
               f"more than the declared {MAX_PACKAGES}-"
               f"package limit",
               f'"{display}/packages" وفيه أكتر من حد '
               f"الحزم المعلن {MAX_PACKAGES}")
    walk_budget = {"entries": 0}
    total_files = 0
    total_bytes = 0
    for entry in pkg_names:
        pkg_root = os.path.join(base, entry)
        if len(entry) > 64 or \
                not _NAME_RE.match(entry) or \
                entry in _RESERVED_NAMES or \
                entry in stdlib or \
                _is_link(pkg_root) or \
                not os.path.isdir(pkg_root):
            refuse(f'unexpected '
                   f'"{display}/packages/{entry}"',
                   f'"{display}/packages/{entry}" غير '
                   f"المتوقع")
        entries.append(fingerprint(
            pkg_root, f"packages/{entry}", "dir"))
        pending_rels = {}
        claims = {}
        seen_stems = {}
        pkg_files = 0
        pkg_bytes = 0

        def claim(parts, is_dir, rel):
            children = claims
            for depth, part in enumerate(parts, 1):
                dir_here = depth < len(parts) or is_dir
                key = unicodedata.normalize(
                    "NFC", part).casefold()
                node = children.get(key)
                if node is None:
                    node = [part, dir_here, {}]
                    children[key] = node
                elif node[1] != dir_here or \
                        node[0] != part:
                    refuse(
                        f'"{display}/packages/{rel}", '
                        f"which collides with another "
                        f"staged path in letter case or "
                        f"Unicode normalization",
                        f'"{display}/packages/{rel}" '
                        f"وبيتصادم مع مسار مرحلي تاني في "
                        f"حالة الأحرف أو تطبيع يونيكود")
                children = node[2]

        for dirpath, dirnames, filenames, walk_node in \
                _walk_bounded(
                    pkg_root, "ONX-E7404",
                    f'orphan staged package "{entry}"',
                    f'الحزمة المرحلية اليتيمة "{entry}"',
                    budget=walk_budget):
            if walk_node[0] is None:
                dir_rel, dir_depth = entry, 0
            else:
                dir_rel, dir_depth = _walk_dir_rel(
                    pending_rels, walk_node, (entry, 0))
                entries.append(fingerprint(
                    dirpath, f"packages/{dir_rel}",
                    "dir"))
            for dirname in dirnames:
                if _charge_dir_components(
                        walk_budget, dir_depth + 3,
                        _child_rel_len(
                            f"packages/{dir_rel}",
                            dirname)):
                    refuse(
                        f'"{display}", whose directory '
                        f"paths exceed the declared "
                        f"path budgets",
                        f'"{display}" ومسارات مجلداته '
                        f"عدّت حدود المسار المعلنة")
                full = os.path.join(dirpath, dirname)
                rel = _child_rel(dir_rel, dirname)
                if _is_link(full) or \
                        dirname.startswith(".") or \
                        not _is_portable_component(
                            dirname):
                    refuse(
                        f'"{display}/packages/{rel}"',
                        f'"{display}/packages/{rel}"')
                claim(rel.split("/")[1:], True, rel)
                pending_rels[(id(walk_node), dirname)] = \
                    (rel, dir_depth + 1)
            for filename in filenames:
                full = os.path.join(dirpath, filename)
                rel = _child_rel(dir_rel, filename)
                if len(rel) > MAX_PORTABLE_PATH_CHARS or \
                        rel.count("/") > \
                        MAX_PACKAGE_PATH_DEPTH:
                    refuse(
                        f'"{display}/packages/{rel}", '
                        f"whose path exceeds the "
                        f"declared path-shape limits",
                        f'"{display}/packages/{rel}" '
                        f"ومساره عدّى حدود شكل المسار "
                        f"المعلنة")
                stem = filename[:-4] \
                    if filename.endswith(".onx") else None
                if _is_link(full) or \
                        not os.path.isfile(full) or \
                        not _is_portable_component(
                            filename) or \
                        (filename == MANIFEST_NAME and
                         dirpath != pkg_root) or \
                        (filename != MANIFEST_NAME and (
                            stem is None
                            or len(stem) > 64
                            or not _NAME_RE.match(stem)
                            or stem in _RESERVED_NAMES
                            or stem in stdlib
                            or stem == "main")):
                    refuse(
                        f'"{display}/packages/{rel}"',
                        f'"{display}/packages/{rel}"')
                if stem is not None:
                    if stem in seen_stems:
                        refuse(
                            f'"{display}/packages/'
                            f'{rel}", which repeats the '
                            f'module stem "{stem}"',
                            f'"{display}/packages/{rel}" '
                            f"وبيكرر جذع الوحدة "
                            f'"{stem}"')
                    seen_stems[stem] = rel
                claim(rel.split("/")[1:], False, rel)
                entry_fp = fingerprint(
                    full, f"packages/{rel}", "file")
                if entry_fp[-1] > 1:
                    refuse(
                        f'"{display}/packages/{rel}", '
                        f"which is a hard link",
                        f'"{display}/packages/{rel}" '
                        f"وهو رابط صلب")
                size_limit = MAX_MANIFEST_BYTES \
                    if filename == MANIFEST_NAME \
                    else MAX_FILE_BYTES
                pkg_files += 1
                total_files += 1
                pkg_bytes += entry_fp[2]
                total_bytes += entry_fp[2]
                if entry_fp[2] > size_limit or \
                        pkg_files > MAX_PACKAGE_FILES or \
                        pkg_bytes > MAX_PACKAGE_BYTES or \
                        total_files > \
                        MAX_TOTAL_PACKAGE_FILES or \
                        total_bytes > \
                        MAX_TOTAL_PACKAGE_BYTES:
                    refuse(
                        f'"{display}", which exceeds '
                        f"the declared package limits",
                        f'"{display}" وعدّى حدود الحزم '
                        f"المعلنة")
                entries.append(entry_fp)
    return entries


def _recover_orphan_staging(onx_dir, recovered=None):
    """Remove killed installs' staging trees; warnings.

    Runs under the inter-process project lock, so a
    staging tree found here cannot belong to a live
    concurrent install of this tool: it is an orphan of
    a killed one, or planted content.  Only an exactly
    staging-shaped tree (see _orphan_staging_entries) is
    removed, item by item with identity re-verified,
    and every removal is announced by name in the
    returned warnings; anything else refuses the install
    preserved, exactly as unknown .onx content always
    has.  ``.previous-``/``.failed-`` trees are not
    staging and are never touched here.  Each completed
    removal is also appended to ``recovered`` (when
    given) the moment it happens, so a later failure --
    a second, malicious orphan refusing here, or any
    early install failure after recovery -- can still
    announce the removals already done instead of the
    announcement dying with this call's local warnings.
    """
    if not os.path.lexists(onx_dir) or \
            _is_link(onx_dir) or \
            not os.path.isdir(onx_dir):
        return []
    names = _listdir_bounded(
        onx_dir, "ONX-E7404", '".onx"', '".onx"')
    orphans = [name for name in names
               if _STAGING_ORPHAN_RE.match(name)]
    if len(orphans) > _MAX_STAGING_ORPHANS:
        _err("ONX-E7404",
             f'".onx" contains {len(orphans)} staging '
             f"trees, more than the declared "
             f"{_MAX_STAGING_ORPHANS} one install "
             f"recovers; they were left exactly as "
             f"found -- remove them deliberately and "
             f"run onx pkg install again",
             f'".onx" فيه {len(orphans)} شجرة مرحلة، '
             f"أكتر من الحد المعلن "
             f"{_MAX_STAGING_ORPHANS} اللي تثبيت واحد "
             f"بيستردها؛ اتسابوا زي ما اتلقوا بالضبط — "
             f"شيلهم بقصد وشغّل onx pkg install تاني",
             "remove the staging trees deliberately, "
             "then run onx pkg install",
             "شيل شجر المرحلة بقصد وبعدين شغّل onx pkg "
             "install")
    warnings = []
    for name in orphans:
        staging = os.path.join(onx_dir, name)
        display = f".onx/{name}"
        entries = _orphan_staging_entries(
            staging, display)
        if not _remove_bare_tree(
                staging, entries, exact_files=True,
                refuse_xattrs=True):
            _err("ONX-E7404",
                 f'orphan staging tree "{display}" '
                 f"changed while it was being "
                 f"recovered or could not be removed; "
                 f"what remains was left in place and "
                 f"named here -- remove it "
                 f"deliberately and run onx pkg "
                 f"install again",
                 f'شجرة المرحلة اليتيمة "{display}" '
                 f"اتغيّرت أثناء استردادها أو ما اتشالتش؛ "
                 f"اللي فاضل اتساب في مكانه واتسمّى هنا "
                 f"— شيله بقصد وشغّل onx pkg install "
                 f"تاني",
                 "remove the named staging tree "
                 "deliberately, then run onx pkg "
                 "install",
                 "شيل شجرة المرحلة المسماة بقصد وبعدين "
                 "شغّل onx pkg install")
        warnings.append(
            f'recovered: removed orphan staging tree '
            f'"{display}" left by a killed install; '
            f"nothing outside it was touched / "
            f'استرداد: شال شجرة المرحلة اليتيمة '
            f'"{display}" اللي سابها تثبيت اتقتل؛ مفيش '
            f"حاجة برّاها اتلمست")
        if recovered is not None:
            recovered.append(display)
    return warnings


def _cmd_install(root, display_root=None, check_fn=None,
                 allow_unchecked=False):
    """Install the locked packages into .onx/packages.

    The staged copy is hash-verified and language-checked
    before it replaces the previous tree.  The check is the
    long window a concurrent writer could use, so after it
    the lock and its sources are re-verified, the previous
    tree is re-inventoried and the staged tree is
    re-fingerprinted, all immediately before replacement:
    anything changed, added or deleted during the check
    aborts the install with the previous tree untouched
    instead of being installed or silently deleted -- the
    ``.onx`` directory's own identity/mode and the staged
    entries' recorded modes included, so a chmod of
    ``.onx`` or of the staged packages base during the
    check is named, not left behind a successful install.
    After
    the swap the installed tree is verified against the
    lock once more before the previous tree is deleted, so
    a change in the swap window restores the previous tree
    (the changed tree preserved under a named .failed-
    directory) instead of deleting the rollback copy under
    it; the moved-aside previous tree is also inventoried
    once more before deletion.  After the previous tree is
    deleted and staging is cleaned up, .onx is inventoried
    one final time and the installed tree verified against
    the lock once more before success is returned, so
    content changed or added during that cleanup is named
    instead of install reporting success beside it.  A
    write failure anywhere (permissions, a full disk) is a
    package diagnostic, never a raw OSError.  On any
    failure the previous tree is untouched and staging is
    removed; a staging or previous tree that cannot be
    removed is named in the error even when the install
    also failed for another reason, never orphaned
    silently.  Unknown earlier content refuses
    the install by name (see _previous_tree_state);
    replacing a previous package-shaped tree is reported
    by package name in the returned list, never silent.
    """
    _require_check_fn(check_fn, allow_unchecked,
                      "install", "تثبيت")
    root, display_root = _normalize_roots(root, display_root)
    root_manifest, root_raw, packages, lock_raw = \
        _verify_lock_full(root, display_root)
    _refuse_path_too_long(root, packages, staging=True)
    # Protected fingerprints as verified, before staging:
    # the manifest, lock and source entries install never
    # legitimately moves, so the bound state captured
    # after cleanup must still match these for those keys
    # -- a chmod of onx.lock during the check or cleanup
    # is then refused, not captured as bound truth for
    # the caller's post-print guard.
    early_fingerprints = _protected_fingerprints(
        root, packages)
    # The root's own state as verified, times aside:
    # install may legitimately create ``.onx`` in it
    # (moving its times, size and link count), so the
    # root cannot join the exact early comparison --
    # but excluding it let a chmod, setxattr or planted
    # stranger in the root at the swap renames, after
    # the root identity check and before the
    # pre-cleanup capture, ride into the bound state.
    # The bound capture is compared against this state
    # below, ``.onx`` creation the only allowance.
    early_root_state = _project_root_state(root)
    onx_dir = os.path.join(root, ".onx")
    if _is_link(onx_dir) or (os.path.lexists(onx_dir)
                                   and not os.path.isdir(onx_dir)):
        _err("ONX-E7404",
             '".onx" in the project is a symlink/junction or not a '
             "directory; refusing to install through it "
             "(packages install inside the project only); it "
             "was left exactly as found",
             '".onx" في المشروع رابط رمزي أو junction أو مش مجلد؛ رفض '
             "التثبيت من خلاله (الحزم بتتثبت جوه المشروع بس)؛ "
             "اتساب زي ما اتلقى بالضبط",
             "replace .onx with a real directory",
             "استبدل .onx بمجلد حقيقي")
    root_fd = onx_fd = staging_fd = None
    onx_identity = None
    onx_xattrs = None
    staging_xattrs = None
    recovered_warnings = []
    # Orphan staging trees actually removed, recorded as
    # each removal completes (see _recover_orphan_staging):
    # any failure after that point announces them in the
    # error itself, text and JSON alike.  Whether that
    # announcement has been made is tracked by this
    # internal flag, never by matching the announcement
    # phrase inside an error's text -- a failure whose
    # own message merely contains the phrase (a check
    # error quoting it, planted content naming it) used
    # to suppress the real announcement entirely.
    recovered_names = []
    recovery_announced = False
    # The previous packages base itself: its fingerprint
    # entry normalizes times away (the post-move inventory
    # must still match), so a chmod round-trip, utime or
    # setxattr of the base during the check used to pass
    # install and stay.  Its full identity and captured
    # xattrs are recorded before the inventory and
    # re-checked before the swap; nothing install itself
    # does before the swap touches the previous base.
    previous_base = os.path.join(root, INSTALL_DIR)
    previous_base_identity = _dir_mode_identity(
        previous_base)
    previous_base_xattrs = _xattrs_of(previous_base) \
        if previous_base_identity is not None else None
    try:
        # Orphan staging recovery, before the previous
        # tree is inventoried: under the inter-process
        # project lock a staging tree found now is a
        # killed install's orphan (or planted content,
        # refused preserved), never a live concurrent
        # install's.  Removals are announced in the
        # result warnings, and in the error if this
        # install then fails for another reason.
        recovered_warnings = _recover_orphan_staging(
            onx_dir, recovered_names)
        replaced, replaced_fingerprint = _previous_tree_state(
            onx_dir)
        # An existing but empty packages tree is reported as
        # replaced, never deleted silently: it may be our own
        # zero-package install or a planted directory, and
        # either way its removal is named in the result.
        replaced_report = replaced if replaced or \
            not replaced_fingerprint else \
            ["(empty .onx/packages tree)"]
        # Creating .onx and the staging tree are writes: a
        # failure is a package diagnostic, never a raw OSError.
        write_detail = None
        staging = None
        # Exactly what _write_tree creates in staging, for
        # bare item-by-item cleanup (never a recursive delete
        # of whatever staging holds by cleanup time).
        staging_created = []
        try:
            # Pin .onx by descriptor and create staging
            # relative to it: a .onx swapped after the
            # inventory above is refused at the pin, and
            # staging is born inside the pinned directory,
            # never wherever the .onx path spelling would
            # resolve by creation time.
            root_fd, onx_fd = _pin_onx_dir(root, onx_dir)
            if onx_fd is None:
                os.makedirs(onx_dir, mode=0o755,
                            exist_ok=True)
            staging, staging_fd = _create_staging_dir(
                onx_dir, onx_fd)
            # .onx itself (dev, ino, mode, ctime, mtime,
            # xattrs), baselined after staging is created
            # inside it -- that creation legitimately moves
            # .onx times, so recording before it would
            # refuse every install.  A chmod (even back),
            # utime, setxattr or swap of .onx during the
            # check is re-checked before the swap and at
            # final verification, instead of passing beside
            # the fingerprinted tree with the planted
            # metadata left behind.
            onx_identity = _dir_mode_identity(onx_dir)
            onx_xattrs = _xattrs_of(onx_dir)
        except OSError as e:
            write_detail = getattr(e, "strerror", None) or \
                type(e).__name__
        if write_detail is not None:
            _write_err('the staging tree in ".onx"',
                       'شجرة المرحلة في ".onx"', write_detail)
        # Root identity around the language check: taken
        # after .onx/staging creation (which may legitimately
        # move the root's ctime) and re-checked immediately
        # before the swap, so a project root swapped during
        # the check and swapped back aborts with the
        # previous tree untouched.
        root_snapshot = _project_root_identity(root)
        failure = None
        result = None

        def onx_entry_exists(entry_name):
            """Existence inside the pinned .onx, not by path."""
            if onx_fd is None:
                return os.path.lexists(
                    os.path.join(onx_dir, entry_name))
            try:
                os.stat(entry_name, dir_fd=onx_fd,
                        follow_symlinks=False)
            except OSError:
                return False
            return True

        try:
            staged_base = os.path.join(staging, "packages")
            # _write_tree creates staged_base itself, every
            # component exclusively through dir_fd/O_NOFOLLOW
            # (see there): nothing pre-existing in the fresh
            # staging tree is followed, truncated or reused.
            _write_tree(staging, packages, staging_created,
                        staging_fd=staging_fd)
            # Baseline the staged entries' metadata now
            # that the tree is complete (see
            # _refresh_created): the check window that
            # follows must not move any of it.
            staging_xattrs = _refresh_created(
                staged_base, staging_created)
            # Verify the staged bytes are exactly the locked
            # bytes, before and after the language check.
            _verify_staged_tree(staging, staged_base, packages,
                                staging_fd=staging_fd,
                                created=staging_created,
                                created_xattrs=staging_xattrs)
            totals = _check_packages(
                packages,
                lambda pkg: os.path.join(staged_base, pkg["name"],
                                         pkg["name"] + ".onx"),
                check_fn, root_manifest=root_manifest)
            # Re-verify the lock and its sources after the
            # check: a source or lock changed during the check
            # aborts instead of installing against a stale lock.
            # The first resolved copy is freed before that
            # re-verification (only its summary is kept for the
            # comparison), so the retained package bytes peak at
            # one copy, never two; the re-verified copy is the
            # one installed and returned.
            # Source fingerprints ride in the summary:
            # planting/corrupting a package's own
            # onx.lock during the check changes no digest
            # (ignored content) and used to pass install
            # silently while lock refused it -- both
            # compare these now, consistently.
            summary = [(pkg["name"], pkg["version"],
                        pkg["source"], pkg["digest"],
                        pkg.get("source_fingerprints"))
                       for pkg in packages]
            del packages
            # Extracted fields, raised outside the except
            # block: chaining would retain the verification
            # traceback and the resolved package bytes in its
            # frames (see cmd_lock).
            changed_error = None
            try:
                root_manifest_now, root_raw_now, \
                    packages_now, lock_raw_now = \
                    _verify_lock_full(root, display_root)
            except PackageError as e:
                changed_error = (e.code, e.message_en,
                                 e.message_ar, e.file, e.data)
            if changed_error is not None:
                code, detail_en, detail_ar, file, data = \
                    changed_error
                raise PackageError(
                    code,
                    f"package sources or {LOCK_NAME} changed "
                    f"during the package check "
                    f"({detail_en}); install aborted, "
                    f"previous tree untouched -- run onx pkg "
                    f"install again so the checked bytes are "
                    f"the installed bytes",
                    f"مصادر الحزم أو {LOCK_NAME} اتغيّرت أثناء "
                    f"فحص الحزم ({detail_ar})؛ التثبيت اتوقف "
                    f"والشجرة السابقة زي ما هي — شغّل onx pkg "
                    f"install تاني عشان البايتات المفحوصة تبقى "
                    f"المثبتة",
                    "run onx pkg install again",
                    "شغّل onx pkg install تاني",
                    file=file, data=data) from None
            if root_manifest_now != root_manifest or \
                    [(pkg["name"], pkg["version"], pkg["source"],
                      pkg["digest"],
                      pkg.get("source_fingerprints"))
                     for pkg in packages_now] != \
                    summary:
                _err("ONX-E7402",
                     f"package sources or {LOCK_NAME} changed "
                     f"during the package check; install "
                     f"aborted, previous tree untouched -- run "
                     f"onx pkg install again so the checked "
                     f"bytes are the installed bytes",
                     f"مصادر الحزم أو {LOCK_NAME} اتغيّرت أثناء "
                     f"فحص الحزم؛ التثبيت اتوقف والشجرة السابقة "
                     f"زي ما هي — شغّل onx pkg install تاني عشان "
                     f"البايتات المفحوصة تبقى المثبتة",
                     "run onx pkg install again",
                     "شغّل onx pkg install تاني")
            root_manifest = root_manifest_now
            root_raw = root_raw_now
            lock_raw = lock_raw_now
            packages = packages_now
            del root_manifest_now, root_raw_now, \
                packages_now, lock_raw_now, summary
            # Re-inventory the previous tree immediately before
            # replacement: unknown content added during the
            # check refuses by name, and a package-shaped change
            # is detected by fingerprint instead of deleted.
            replaced_now, fingerprint_now = _previous_tree_state(
                onx_dir, allow={os.path.basename(staging)})
            if replaced_now != replaced or \
                    fingerprint_now != replaced_fingerprint or \
                    (previous_base_identity is not None and
                     (_dir_mode_identity(previous_base) !=
                      previous_base_identity or
                      (previous_base_xattrs is not None and
                       _xattrs_of(previous_base) !=
                       previous_base_xattrs))):
                _err("ONX-E7404",
                     f"the previous installed tree changed "
                     f"during the package check (now: "
                     f"{_display_list(replaced_now) or 'empty'}); "
                     f"refusing to replace a tree that changed "
                     f"after it was inventoried -- run onx pkg "
                     f"install again",
                     f"الشجرة المثبتة السابقة اتغيّرت أثناء فحص "
                     f"الحزم (دلوقتي: "
                     f"{_display_list(replaced_now) or 'فاضية'})؛ "
                     f"رفض استبدال شجرة اتغيّرت بعد جردها — شغّل "
                     f"onx pkg install تاني",
                     "run onx pkg install again",
                     "شغّل onx pkg install تاني")
            # Re-fingerprint staging last, closest to the swap.
            _verify_staged_tree(staging, staged_base, packages,
                                staging_fd=staging_fd,
                                created=staging_created,
                                created_xattrs=staging_xattrs)
            if _dir_mode_identity(onx_dir) != onx_identity or \
                    (onx_xattrs is not None and
                     _xattrs_of(onx_dir) != onx_xattrs):
                _err("ONX-E7404",
                     "\".onx\" changed during the package "
                     "check (its directory identity or "
                     "permissions moved after install pinned "
                     "it); refusing to install beside a "
                     "changed .onx -- previous tree "
                     "untouched, run onx pkg install again",
                     "\".onx\" اتغيّر أثناء فحص الحزم (هوية "
                     "مجلده أو صلاحياته اتحرّكت بعد ما "
                     "التثبيت ثبّته)؛ رفض التثبيت جنب .onx "
                     "متغيّر — الشجرة السابقة زي ما هي، شغّل "
                     "onx pkg install تاني",
                     "restore .onx permissions deliberately, "
                     "then run onx pkg install again",
                     "رجّع صلاحيات .onx بقصد وبعدين شغّل "
                     "onx pkg install تاني")
            _check_project_root_identity(
                root, root_snapshot, display_root,
                operation="install")
            target_base = os.path.join(root, INSTALL_DIR)
            previous = None
            if onx_entry_exists("packages"):
                # Moving the previous tree aside is a write: a
                # failure is a package diagnostic, never a raw
                # OSError.  The rename target is an unguessable
                # name that is never pre-created, on Windows
                # exactly as under a pinned .onx, so no empty
                # directory window exists at all and nothing
                # created here can be orphaned (the Windows
                # path used to mkdtemp+rmdir the name first,
                # which also inherited mkdtemp's PermissionError
                # retry spin -- see _create_unique_dir).
                move_detail = None
                try:
                    previous = os.path.join(
                        onx_dir, ".previous-" +
                        os.urandom(8).hex())
                    _rename_in_onx(
                        "packages",
                        os.path.basename(previous), onx_fd,
                        src_path=target_base,
                        dst_path=previous)
                except OSError as e:
                    move_detail = getattr(e, "strerror", None) \
                        or type(e).__name__
                if move_detail is not None:
                    _err("ONX-E7401",
                         f"cannot move the previous installed "
                         f"tree aside ({move_detail}); install "
                         f"aborted, previous tree untouched",
                         f"مش قادر ينقل الشجرة المثبتة السابقة "
                         f"على جنب ({move_detail})؛ التثبيت اتوقف "
                         f"والشجرة السابقة زي ما هي",
                         "fix the directory's permissions or "
                         "free disk space, then retry",
                         "صلّح صلاحيات المجلد أو فضّي مساحة قرص "
                         "وبعدين حاول تاني")
            # Wrapped swap errors are raised outside the except
            # block from extracted fields, unchained, so the
            # diagnostic retains no traceback but its own (the
            # replace/rollback tracebacks hold this frame, with
            # the resolved package bytes in it).
            pending = None
            swap_error = None   # (kind, error type name)
            try:
                _rename_in_onx(
                    "packages", "packages", onx_fd,
                    src_fd=staging_fd,
                    src_path=staged_base,
                    dst_path=target_base)
            except BaseException as e:
                if previous is not None and \
                        onx_entry_exists("packages"):
                    swap_error = ("left", type(e).__name__)
                elif previous is not None:
                    try:
                        _rename_in_onx(
                            os.path.basename(previous),
                            "packages", onx_fd,
                            src_path=previous,
                            dst_path=target_base)
                    except BaseException:
                        swap_error = ("unrestored",
                                      type(e).__name__)
                    else:
                        previous = None
                        pending = e
                else:
                    pending = e
            if swap_error is not None:
                kind, error_name = swap_error
                if kind == "unrestored":
                    detail_en = (
                        f"install failed ({error_name}) and the "
                        f"previous tree could not be restored; "
                        f"it was left at "
                        f'".onx/{os.path.basename(previous)}" '
                        f"and named here rather than orphaned "
                        f"silently -- restore it deliberately")
                    detail_ar = (
                        f"التثبيت فشل ({error_name}) والشجرة "
                        f"السابقة ما اترجعتش؛ اتسابت في "
                        f'".onx/{os.path.basename(previous)}" '
                        f"واتسمّت هنا بدل ما تبقى يتيمة بصمت — "
                        f"رجّعها بقصد")
                else:
                    detail_en = (
                        f"install failed ({error_name}) and the "
                        f"previous tree was left at "
                        f'".onx/{os.path.basename(previous)}" '
                        f"rather than overwritten or orphaned "
                        f"silently -- restore it deliberately")
                    detail_ar = (
                        f"التثبيت فشل ({error_name}) والشجرة "
                        f"السابقة اتسابت في "
                        f'".onx/{os.path.basename(previous)}" '
                        f"بدل ما تتكتب فوقها أو تبقى يتيمة بصمت "
                        f"— رجّعها بقصد")
                raise PackageError(
                    "ONX-E7401", detail_en, detail_ar,
                    "restore the named previous tree "
                    "deliberately",
                    "رجّع الشجرة السابقة المسماة بقصد") from None
            if pending is not None:
                if isinstance(pending, OSError):
                    # The swap write failed and the previous
                    # tree was restored (or never existed): a
                    # package diagnostic, never a raw OSError.
                    detail = getattr(pending, "strerror", None) \
                        or type(pending).__name__
                    del pending
                    _write_err(
                        'the installed tree ".onx/packages"',
                        'الشجرة المثبتة ".onx/packages"', detail)
                raise pending
            # Verify the installed tree after the swap, before
            # the previous tree is deleted: a tree changed in
            # the swap window is caught while the previous tree
            # can still be restored, instead of the rollback
            # copy being deleted under a changed install.  The
            # changed tree is moved aside under a named
            # .failed- directory, never silently deleted.
            # The swap rename legitimately moved the base
            # directory's ctime: re-baseline the created
            # metadata at its installed location as the
            # first step after the swap, so the verify
            # below and final verification bind every
            # later metadata move (see _refresh_created
            # for the declared refresh-window limit).
            staging_xattrs = _refresh_created(
                target_base, staging_created)
            verify_error = None
            try:
                _verify_installed_base(
                    target_base, packages, onx_fd=onx_fd,
                    created=staging_created,
                    created_xattrs=staging_xattrs)
            except PackageError as e:
                verify_error = (e.message_en, e.message_ar,
                                e.data)
            if verify_error is not None:
                detail_en, detail_ar, data = verify_error
                had_previous = previous is not None
                failed = None
                rollback_failed = False
                try:
                    if onx_entry_exists("packages"):
                        # Unguessable name, never pre-created,
                        # Windows exactly as pinned (mkdtemp
                        # here inherited its PermissionError
                        # retry spin -- see _create_unique_dir).
                        failed = os.path.join(
                            onx_dir, ".failed-" +
                            os.urandom(8).hex())
                        _rename_in_onx(
                            "packages",
                            os.path.basename(failed), onx_fd,
                            src_path=target_base,
                            dst_path=failed)
                    if previous is not None:
                        _rename_in_onx(
                            os.path.basename(previous),
                            "packages", onx_fd,
                            src_path=previous,
                            dst_path=target_base)
                        previous = None
                except BaseException:
                    rollback_failed = True
                if rollback_failed:
                    locations = []
                    if previous is not None and \
                            onx_entry_exists(
                                os.path.basename(previous)):
                        locations.append(
                            f'".onx/'
                            f'{os.path.basename(previous)}" '
                            f"(previous tree)")
                    if failed is not None and \
                            onx_entry_exists(
                                os.path.basename(failed)):
                        locations.append(
                            f'".onx/{os.path.basename(failed)}" '
                            f"(changed tree)")
                    if onx_entry_exists("packages"):
                        locations.append(
                            '".onx/packages" (changed tree)')
                    _err("ONX-E7401",
                         f"installed tree changed during "
                         f"replacement ({detail_en}) and the "
                         f"previous tree could not be restored; "
                         f"nothing was deleted -- restore "
                         f"deliberately from "
                         f"{', '.join(locations) or 'the trees in .onx'}",
                         f"الشجرة المثبتة اتغيّرت أثناء الاستبدال "
                         f"({detail_ar}) والشجرة السابقة ما "
                         f"اترجعتش؛ مفيش حاجة اتحذفت — رجّع بقصد "
                         f"من {', '.join(locations) or 'الشجر في .onx'}",
                         "restore the named tree deliberately, "
                         "then run onx pkg install again",
                         "رجّع الشجرة المسماة بقصد وبعدين شغّل "
                         "onx pkg install تاني", data=data)
                restored_en = "the previous tree was restored" \
                    if had_previous else \
                    "no previous tree existed, so nothing is " \
                    "installed"
                restored_ar = "الشجرة السابقة اترجعت" \
                    if had_previous else \
                    "مكنش فيه شجرة سابقة، فمفيش حاجة مثبتة"
                failed_en = (
                    f'; the changed tree was left at '
                    f'".onx/{os.path.basename(failed)}" rather '
                    f"than deleted or orphaned silently -- "
                    f"remove it deliberately") \
                    if failed is not None else \
                    "; the changed tree is gone"
                failed_ar = (
                    f'؛ الشجرة المتغيّرة اتسابت في '
                    f'".onx/{os.path.basename(failed)}" بدل ما '
                    f"تتحذف أو تبقى يتيمة بصمت — شيلها بقصد") \
                    if failed is not None else \
                    "؛ الشجرة المتغيّرة مش موجودة"
                _err("ONX-E7402",
                     f"installed tree changed during "
                     f"replacement ({detail_en}); {restored_en}"
                     f"{failed_en} -- run onx pkg install again",
                     f"الشجرة المثبتة اتغيّرت أثناء الاستبدال "
                     f"({detail_ar})؛ {restored_ar}{failed_ar} — "
                     f"شغّل onx pkg install تاني",
                     "remove the named changed tree "
                     "deliberately, then run onx pkg install "
                     "again",
                     "شيل الشجرة المتغيّرة المسماة بقصد وبعدين "
                     "شغّل onx pkg install تاني", data=data)
            if previous is not None:
                # Inventory the moved-aside tree once more
                # before deleting it: content that appeared in
                # the swap window is preserved and named, never
                # silently deleted.
                inventory_error = None
                try:
                    _names, fingerprint = \
                        _inventory_packages_base(
                            previous,
                            f".onx/{os.path.basename(previous)}")
                except PackageError as e:
                    inventory_error = (e.message_en,
                                       e.message_ar, e.data)
                if inventory_error is not None:
                    detail_en, detail_ar, data = inventory_error
                    raise PackageError(
                        "ONX-E7401",
                        f"packages are installed, but the "
                        f"previous tree at "
                        f'".onx/{os.path.basename(previous)}" '
                        f"contains content install does not "
                        f"delete ({detail_en}); it was left "
                        f"in place and named here rather than "
                        f"orphaned silently -- remove it "
                        f"deliberately",
                        f"الحزم اتثبتت، بس الشجرة السابقة في "
                        f'".onx/{os.path.basename(previous)}" '
                        f"فيها محتوى التثبيت مش بيحذفه "
                        f"({detail_ar})؛ اتسابت في مكانها "
                        f"واتسمّت هنا بدل ما تبقى يتيمة بصمت — "
                        f"شيلها بقصد",
                        "remove the named previous tree "
                        "deliberately",
                        "شيل الشجرة السابقة المسماة بقصد",
                        data=data) from None
                if fingerprint != replaced_fingerprint:
                    _err("ONX-E7401",
                         f"packages are installed, but the "
                         f"previous tree at "
                         f'".onx/{os.path.basename(previous)}" '
                         f"changed during replacement; it was "
                         f"left in place and named here rather "
                         f"than deleted or orphaned silently -- "
                         f"remove it deliberately",
                         f"الحزم اتثبتت، بس الشجرة السابقة في "
                         f'".onx/{os.path.basename(previous)}" '
                         f"اتغيّرت أثناء الاستبدال؛ اتسابت في "
                         f"مكانها واتسمّت هنا بدل ما تتحذف أو "
                         f"تبقى يتيمة بصمت — شيلها بقصد",
                         "remove the named previous tree "
                         "deliberately",
                         "شيل الشجرة السابقة المسماة بقصد")
                # Bare deletion of exactly the fingerprinted
                # entries, item by item (see _remove_bare_tree):
                # content added or swapped in since the
                # inventory above is preserved and named below,
                # never recursively deleted sight unseen.
                _remove_bare_tree(previous, fingerprint,
                                  exact_files=True,
                                  parent_fd=onx_fd)
                if onx_entry_exists(
                        os.path.basename(previous)):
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
                         f"اتشالتش؛ اتسابت في مكانها واتسمّت هنا "
                         f"بدل ما تبقى يتيمة بصمت — شيلها بقصد",
                         "remove the named previous tree "
                         "deliberately",
                         "شيل الشجرة السابقة المسماة بقصد")
            result = (root_manifest, packages, totals,
                      replaced_report,
                      {"manifest_raw": root_raw,
                       "lock_raw": lock_raw,
                       "warnings":
                           _source_path_warnings(packages)
                           + recovered_warnings})
        except BaseException as e:
            failure = e
            # Drop the resolved copy before re-raising: the
            # failure's traceback holds this frame, and its
            # locals must not retain the package bytes for as
            # long as the caller holds the diagnostic.
            packages = root_manifest = result = None
        # Protected state before staging cleanup: cleanup
        # legitimately moves only .onx itself (its listing
        # and times), so the bound capture after cleanup
        # must match this everywhere else -- content
        # chmodded or planted during the cleanup deletions
        # is refused below instead of becoming bound truth.
        pre_cleanup_fingerprints = \
            _protected_fingerprints(root, result[1]) \
            if result is not None else None
        # Staging cleanup always runs, and an orphan staging
        # tree is named even when the install also failed for
        # another reason (double failure): the combined error
        # preserves the original failure and names the orphan.
        # Cleanup deletes exactly the entries _write_tree
        # created, item by item (see _remove_bare_tree):
        # anything added to staging since -- by the check or
        # anyone else -- is preserved and named, never
        # recursively deleted sight unseen.
        _remove_bare_tree(staging, staging_created,
                          parent_fd=onx_fd)
        if onx_entry_exists(os.path.basename(staging)):
            orphan = os.path.basename(staging)
            if failure is None:
                _err("ONX-E7401",
                     f"packages are installed, but the staging "
                     f'tree ".onx/{orphan}" could not be removed; '
                     f"it was left in place and named here "
                     f"rather than orphaned silently -- remove "
                     f"it deliberately",
                     f"الحزم اتثبتت، بس شجرة المرحلة "
                     f'".onx/{orphan}" ما اتشالتش؛ اتسابت في '
                     f"مكانها واتسمّت هنا بدل ما تبقى يتيمة بصمت "
                     f"— شيلها بقصد",
                     "remove the named staging tree deliberately",
                     "شيل شجرة المرحلة المسماة بقصد")
            # The combined error is built from extracted fields
            # and raised unchained after dropping the original
            # failure: chaining it would retain its traceback
            # (check_fn and resolve frames, package bytes
            # included) for as long as the caller holds the
            # diagnostic.  Its message is preserved in full.
            if isinstance(failure, PackageError):
                fields = (failure.code, failure.message_en,
                          failure.message_ar, failure.fix_en,
                          failure.fix_ar, failure.file,
                          failure.data)
                failure = None
                packages = root_manifest = result = None
                code, detail_en, detail_ar, fix_en, fix_ar, \
                    file, data = fields
                raise PackageError(
                    code,
                    f'{detail_en}; also the staging '
                    f'tree ".onx/{orphan}" could not be removed '
                    f"and was left in place, named here rather "
                    f"than orphaned silently -- remove it "
                    f"deliberately",
                    f'{detail_ar}؛ وكمان شجرة المرحلة '
                    f'".onx/{orphan}" ما اتشالتش واتسابت في '
                    f"مكانها واتسمّت هنا بدل ما تبقى يتيمة بصمت "
                    f"— شيلها بقصد",
                    fix_en + "; remove the named staging "
                    "tree deliberately",
                    fix_ar + "؛ شيل شجرة المرحلة "
                    "المسماة بقصد",
                    file=file, data=data) from None
            if isinstance(failure, Exception):
                fields = (type(failure).__name__,
                          _short_slot(str(failure), 500))
                failure = None
                packages = root_manifest = result = None
                error_name, detail = fields
                raise PackageError(
                    "ONX-E7401",
                    f"install failed ({error_name}: "
                    f"{detail}); also the "
                    f"staging tree "
                    f'".onx/{orphan}" could not be removed and '
                    f"was left in place, named here rather than "
                    f"orphaned silently -- remove it "
                    f"deliberately",
                    f"التثبيت فشل ({error_name}: "
                    f"{detail})؛ وكمان "
                    f"شجرة المرحلة "
                    f'".onx/{orphan}" ما اتشالتش واتسابت في '
                    f"مكانها واتسمّت هنا بدل ما تبقى يتيمة بصمت "
                    f"— شيلها بقصد",
                    "fix the install failure, then remove the "
                    "named staging tree deliberately",
                    "صلّح فشل التثبيت وبعدين شيل شجرة المرحلة "
                    "المسماة بقصد") from None
            failure.add_note(
                f'staging tree ".onx/{orphan}" could not be '
                f"removed and was left in place")
        if failure is not None:
            # The orphan-recovery announcement rides on
            # this error through the outer handler below,
            # which covers every failure after recovery,
            # early ones included.
            raise failure
        # The .onx at the project root must still be the
        # directory pinned for the whole install, with the
        # mode and xattrs it had then: swapped for another
        # (even identical) tree, chmodded or setxattr'd
        # during cleanup, it is named here instead of
        # success being reported beside a tree install
        # never wrote.  Only (dev, ino, mode) compare
        # against the pre-check record here -- the swap
        # and cleanup legitimately moved .onx ctime/mtime
        # -- and a fresh full identity taken now binds
        # the final verification window below.  The path
        # identity covers the no-descriptor platform too.
        onx_final_identity = _dir_mode_identity(onx_dir)
        onx_same = onx_final_identity is not None and \
            onx_identity is not None and \
            onx_final_identity[:3] == onx_identity[:3] and \
            (onx_xattrs is None or
             _xattrs_of(onx_dir) == onx_xattrs)
        if onx_same and root_fd is not None \
                and onx_fd is not None:
            try:
                onx_now = os.stat(
                    ".onx", dir_fd=root_fd,
                    follow_symlinks=False)
                onx_same = onx_now.st_ino == \
                    os.fstat(onx_fd).st_ino and \
                    stat.S_ISDIR(onx_now.st_mode)
            except OSError:
                onx_same = False
        if not onx_same:
            _err("ONX-E7402",
                 "final verification after install "
                 "cleanup failed: \".onx\" changed "
                 "during install cleanup; the content "
                 "was left exactly as found -- remove "
                 "the named content deliberately, then "
                 "run onx pkg install again",
                 "التحقق الأخير بعد تنضيف التثبيت فشل: "
                 "\".onx\" اتغيّر أثناء تنضيف التثبيت؛ "
                 "المحتوى اتساب زي ما اتلقى بالضبط — "
                 "شيل المحتوى المسمى بقصد وبعدين شغّل "
                 "onx pkg install تاني",
                 "remove the named content "
                 "deliberately, then run onx pkg "
                 "install again",
                 "شيل المحتوى المسمى بقصد وبعدين شغّل "
                 "onx pkg install تاني")
        # Bound fingerprints of the installed state,
        # captured before the final cycles and compared
        # in each of them: they ride in the result so the
        # caller's post-print guard compares the disk
        # against this bound state -- bytes, identity and
        # metadata -- instead of re-verifying a coherent
        # replacement swapped in while success printed.
        # The capture must agree with the pre-cleanup
        # state everywhere cleanup does not legitimately
        # move (.onx itself) and with the as-verified
        # state for the entries install never moves
        # (manifest, lock, sources).  The root joins the
        # as-verified comparison through its state,
        # times aside: the pre-cleanup capture is taken
        # after the swap renames, so a root chmod,
        # setxattr or planted stranger at a rename --
        # after the root identity check -- matched both
        # captures and became bound truth; against the
        # early state only a created ``.onx`` (its
        # listing entry, link count and size growth) is
        # legitimate.
        bound_fingerprints = _protected_fingerprints(
            root, result[1])
        bound_moved = [
            key for key, fingerprint in
            bound_fingerprints.items()
            if (key != ("onx_dir",)
                and pre_cleanup_fingerprints is not None
                and pre_cleanup_fingerprints.get(key)
                != fingerprint)
            or ((key in (("root_manifest",),
                         ("root_lock",))
                 or (len(key) == 3
                     and key[1] == "source"))
                and early_fingerprints.get(key)
                != fingerprint)]
        onx_created = not early_fingerprints.get(
            ("onx_dir",), {}).get("exists")
        if not _project_root_state_matches(
                early_root_state,
                _project_root_state(root),
                added=(".onx",) if onx_created else (),
                nlink_delta=1 if onx_created else 0,
                size_may_grow=onx_created) and \
                ("project_root",) not in bound_moved:
            bound_moved.insert(0, ("project_root",))
        if bound_moved or (
                pre_cleanup_fingerprints is not None
                and set(pre_cleanup_fingerprints)
                != set(bound_fingerprints)):
            _err("ONX-E7402",
                 "final verification after install "
                 "cleanup failed: protected package "
                 "content changed during install ("
                 + _display_changed_keys(bound_moved)
                 + "); the content was left exactly as "
                 "found -- run onx pkg install again",
                 "التحقق الأخير بعد تنضيف التثبيت فشل: "
                 "محتوى حزم محمي اتغيّر أثناء التثبيت؛ "
                 "المحتوى اتساب زي ما اتلقى بالضبط — "
                 "شغّل onx pkg install تاني",
                 "run onx pkg install again",
                 "شغّل onx pkg install تاني")
        result[4]["protected_fingerprints"] = \
            bound_fingerprints
        # Final inventory + verify, after the previous tree
        # was deleted and staging cleaned up, before success
        # is returned: content changed or added during those
        # deletions fails here by name instead of install
        # reporting success beside it.  Two cycles, each
        # ending with the bound manifest/lock bytes: the
        # .onx identity check used to be last and never
        # judged the lock at all, so a lock corrupted
        # during the final verification returned API
        # success beside junk.  Corruption during any
        # step of a cycle is refused by a later step of
        # the same or the next cycle, in the API itself.
        for _cycle in range(2):
            _final_install_verify(root, result[1],
                                  created=staging_created,
                                  created_xattrs=staging_xattrs)
            if _dir_mode_identity(onx_dir) != \
                    onx_final_identity or \
                    (onx_xattrs is not None and
                     _xattrs_of(onx_dir) != onx_xattrs):
                _err("ONX-E7402",
                     "final verification after install "
                     "cleanup failed: \".onx\" changed "
                     "during install cleanup; the content "
                     "was left exactly as found -- remove "
                     "the named content deliberately, then "
                     "run onx pkg install again",
                     "التحقق الأخير بعد تنضيف التثبيت فشل: "
                     "\".onx\" اتغيّر أثناء تنضيف التثبيت؛ "
                     "المحتوى اتساب زي ما اتلقى بالضبط — "
                     "شيل المحتوى المسمى بقصد وبعدين شغّل "
                     "onx pkg install تاني",
                     "remove the named content "
                     "deliberately, then run onx pkg "
                     "install again",
                     "شيل المحتوى المسمى بقصد وبعدين شغّل "
                     "onx pkg install تاني")
            if not _source_fingerprints_unchanged(
                    root, result[1]):
                _err("ONX-E7402",
                     "final verification after install "
                     "cleanup failed: package sources "
                     "changed during install; the content "
                     "was left exactly as found -- run onx "
                     "pkg install again",
                     "التحقق الأخير بعد تنضيف التثبيت فشل: "
                     "مصادر الحزم اتغيّرت أثناء التثبيت؛ "
                     "المحتوى اتساب زي ما اتلقى بالضبط — "
                     "شغّل onx pkg install تاني",
                     "run onx pkg install again",
                     "شغّل onx pkg install تاني")
            if not _bound_raw_intact(
                    root, result[4]["manifest_raw"],
                    result[4]["lock_raw"]):
                _err("ONX-E7402",
                     "final verification after install "
                     "cleanup failed: "
                     f"{MANIFEST_NAME}/{LOCK_NAME} changed "
                     "during install; the content was "
                     "left exactly as found -- run onx "
                     "pkg install again",
                     "التحقق الأخير بعد تنضيف التثبيت فشل: "
                     f"{MANIFEST_NAME}/{LOCK_NAME} اتغيّر "
                     "أثناء التثبيت؛ المحتوى اتساب زي ما "
                     "اتلقى بالضبط — شغّل onx pkg install "
                     "تاني",
                     "run onx pkg install again",
                     "شغّل onx pkg install تاني")
            if _protected_fingerprints(
                    root, result[1]) != bound_fingerprints:
                _err("ONX-E7402",
                     "final verification after install "
                     "cleanup failed: protected package "
                     "content changed during install; the "
                     "content was left exactly as found "
                     "-- run onx pkg install again",
                     "التحقق الأخير بعد تنضيف التثبيت فشل: "
                     "محتوى حزم محمي اتغيّر أثناء التثبيت؛ "
                     "المحتوى اتساب زي ما اتلقى بالضبط — "
                     "شغّل onx pkg install تاني",
                     "run onx pkg install again",
                     "شغّل onx pkg install تاني")
        return result
    except BaseException as e:
        # Orphan recovery already happened: its removals
        # are announced in this error, always -- an early
        # failure right after recovery (a .previous- tree
        # refusing the inventory, a second malicious
        # orphan refusing inside recovery itself, staging
        # creation failing) used to delete the sound
        # orphan with the announcement lost, in text and
        # JSON alike.  The note is prepended, compactly
        # naming every removed tree, so the diagnostic
        # length cap cannot truncate it away, and the
        # names ride in the API error data as well.
        # The internal flag decides, not the error
        # text: a message containing the announcement
        # phrase does not count as this announcement.
        if recovered_names and not recovery_announced:
            recovery_announced = True
            names = ", ".join(
                f'"{name}"' for name in recovered_names)
            note_en = (
                f"recovered: removed orphan staging "
                f"tree(s) {names} left by a killed "
                f"install; nothing outside them was "
                f"touched; also: ")
            note_ar = (
                f"استرداد: شال شجرة/شجر المرحلة "
                f"اليتيمة {names} اللي سابها تثبيت "
                f"اتقتل؛ مفيش حاجة برّاها اتلمست؛ "
                f"وكمان: ")
            if isinstance(e, PackageError):
                fields = (e.code, e.message_en,
                          e.message_ar, e.fix_en,
                          e.fix_ar, e.file, dict(e.data))
                code, detail_en, detail_ar, fix_en, \
                    fix_ar, file, data = fields
                already = data.get(
                    "recovered_orphan_staging")
                data["recovered_orphan_staging"] = \
                    list(recovered_names) + [
                        name for name in already
                        if name not in recovered_names] \
                    if isinstance(already, list) else \
                    list(recovered_names)
                raise PackageError(
                    code, note_en + detail_en,
                    note_ar + detail_ar,
                    fix_en, fix_ar,
                    file=file, data=data) from None
            if isinstance(e, Exception):
                e.args = (note_en + str(e),)
            else:
                e.add_note(note_en[:-len("; also: ")])
        raise
    finally:
        for fd in (staging_fd, onx_fd, root_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass


def cmd_install(root, display_root=None, check_fn=None, *,
                allow_unchecked=False, on_wait=None):
    """_cmd_install under the project lock, freeing bytes.

    A verify failure, a check_fn failure, a staging/swap/
    cleanup failure and the final-verification failure
    alike leave with their traceback frames cleared (see
    _free_error_frames), so the diagnostic the caller
    holds retains no package bytes.  Success returns the
    packages deliberately.  With no check_fn this refuses
    before writing anything (see _require_check_fn)
    unless allow_unchecked=True declares the skip.  The
    whole operation holds the exclusive inter-process
    project lock (see _project_operation_lock), which is
    also what makes a staging tree found at install time
    provably orphaned rather than a concurrent install's
    live tree; ``on_wait`` announces a wait.
    """
    _require_check_fn(check_fn, allow_unchecked,
                      "install", "تثبيت")
    try:
        with _project_operation_lock(
                root, display_root, "install", "تثبيت",
                on_wait=on_wait):
            return _cmd_install(
                root, display_root, check_fn,
                allow_unchecked=allow_unchecked)
    except BaseException as e:
        _free_error_frames(e)
        raise


def cmd_verify(root, display_root=None):
    root_manifest, context, packages = verify_installed(
        root, display_root)
    expected = context.get("protected_expected") or {}
    # The gate's final protected fingerprints ride in
    # the bound state: the caller's post-print guard
    # compares the disk against the exact bytes,
    # identities and metadata this verification proved,
    # never against a coherent state swapped in while
    # success printed (a new root version with its own
    # matching lock, a chmod, a planted stranger).
    return root_manifest, packages, None, [], {
        "manifest_raw": expected.get("root_manifest_raw"),
        "lock_raw": expected.get("lock_raw"),
        "protected_fingerprints":
            context.get("protected_fingerprints"),
        # Source-path (.git/.venv) and deleted-source
        # warnings, announced by the CLI (5.4-11/12).
        "warnings": _source_path_warnings(packages)
        + _missing_source_warnings(packages)}
