#!/usr/bin/env python3
"""Path fingerprints shared by the compiler and packages.

The gate fingerprint of a protected path (identity,
mode, ownership, times, link target, captured xattrs,
optional listing and bounded raw bytes) is needed by
plain `onx check`/`build` source snapshots as much as
by the package gate, so it lives in this small module
instead of packages.py: importing the compiler must
not load the whole package manager (run 94
check_timing margin, where the prover budget is
exhausted and startup is the margin).  packages.py
re-exports these names; there is one implementation.
"""
import os
import stat


def _open_nofollow(path):
    """os.open that never follows a final symlink.

    The lstat checks in the readers below are not enough on
    their own: a regular file swapped for a symlink between
    lstat and open would be followed outside.  O_NOFOLLOW
    makes the open itself refuse the link (ELOOP) where the
    platform offers it; O_NONBLOCK keeps a swapped-in FIFO
    from blocking the open before fstat can refuse it.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | \
        getattr(os, "O_CLOEXEC", 0) | \
        getattr(os, "O_NONBLOCK", 0) | \
        getattr(os, "O_NOFOLLOW", 0)
    return os.open(path, flags)


def _xattrs_of(path, follow_symlinks=False):
    """{name: value} extended attributes, or None.

    None means "not observable here" -- the platform has
    no listxattr (Windows), reading them failed, or they
    exceed the declared capture bound (64 names, 64 KiB
    of values) -- and callers compare only a captured
    dict, never claim an unobservable attribute set was
    verified.  Where they are observable, a setxattr
    planted during a check is compared by name and
    value, not merely inferred from ctime.  Declared
    limit: on a platform without listxattr, extended
    attributes (alternate data streams included) are
    outside this identity, and a chmod round-trip that
    restores the mode may also leave ctime unmoved
    there (Windows ctime is creation time, compared
    exactly as recorded); the mode/inode/bytes checks
    still bind.
    """
    listxattr = getattr(os, "listxattr", None)
    getxattr = getattr(os, "getxattr", None)
    if listxattr is None or getxattr is None:
        return None
    try:
        names = listxattr(
            path, follow_symlinks=follow_symlinks)
        if len(names) > 64:
            return None
        attrs = {}
        total = 0
        for name in names:
            value = getxattr(
                path, name,
                follow_symlinks=follow_symlinks)
            total += len(name) + len(value)
            if total > 64 * 1024:
                return None
            attrs[name] = value
        return attrs
    except (OSError, ValueError, TypeError):
        return None


def _fingerprint_from_stat(path, st, raw_limit=None,
                           listing=False):
    """Gate fingerprint of one protected path, from lstat.

    Existence, identity, type/mode, ownership, link count,
    ctime/mtime, size, link target and captured xattrs --
    everything a later snapshot must match before it may
    record the path as gate truth.  atime is deliberately
    absent: verification itself reads these files, and a
    read moving atime is not tamper.  ``listing`` adds a
    bounded sorted directory listing (None past the cap,
    where the installed-tree verification's own budgets
    refuse the content anyway); ``raw_limit`` adds the
    bytes of a regular sole-link file up to that limit
    (a package's own onx.lock, whose expected bytes the
    gate -- not a later re-read -- must supply), read
    through a no-follow descriptor whose identity is
    re-checked against the lstat, so a swap during the
    read yields no bytes rather than a victim's.
    """
    fingerprint = {
        "exists": True,
        "dev": st.st_dev, "ino": st.st_ino,
        "mode": st.st_mode, "uid": st.st_uid,
        "gid": st.st_gid, "nlink": st.st_nlink,
        "ctime_ns": st.st_ctime_ns,
        "mtime_ns": st.st_mtime_ns,
        "size": st.st_size,
        "link": None, "xattrs": _xattrs_of(path),
        "listing": None, "listing_recorded": listing,
        "raw": None,
    }
    if stat.S_ISLNK(st.st_mode):
        try:
            fingerprint["link"] = os.readlink(path)
        except (OSError, ValueError):
            fingerprint["link"] = ""
    if listing and stat.S_ISDIR(st.st_mode):
        names = []
        chars = 0
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    names.append(entry.name)
                    chars += len(entry.name)
                    if len(names) > 4096 or chars > 262144:
                        names = None
                        break
        except (OSError, ValueError):
            names = None
        fingerprint["listing"] = \
            tuple(sorted(names)) if names is not None \
            else None
    if raw_limit is not None and \
            stat.S_ISREG(st.st_mode) and \
            st.st_nlink <= 1 and st.st_size <= raw_limit:
        try:
            fd = _open_nofollow(path)
        except (OSError, ValueError):
            fd = None
        if fd is not None:
            try:
                opened = os.fstat(fd)
                if (opened.st_dev, opened.st_ino) == \
                        (st.st_dev, st.st_ino) and \
                        stat.S_ISREG(opened.st_mode):
                    chunks = []
                    remaining = raw_limit + 1
                    while remaining > 0:
                        chunk = os.read(
                            fd, min(65536, remaining))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        remaining -= len(chunk)
                    raw = b"".join(chunks)
                    if len(raw) <= raw_limit:
                        fingerprint["raw"] = raw
            except (OSError, ValueError):
                fingerprint["raw"] = None
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
    return fingerprint


def _path_fingerprint(path, raw_limit=None, listing=False):
    """_fingerprint_from_stat by path; missing is explicit."""
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return {"exists": False}
    return _fingerprint_from_stat(
        path, st, raw_limit=raw_limit, listing=listing)
