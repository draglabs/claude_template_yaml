"""A template's seed/ directory: checked at load, copied at start.

The copy is the authority: it looks at every entry as it copies it, never
follows a link, writes plain files (mode 0644) and directories (0755) whatever
the source's modes were, and stops at fixed bounds. A project's upload (W-A2)
relies on the same bounds.
"""
from __future__ import annotations

import os
import shutil
import stat
from typing import Optional

from .errors import ConfigError

MAX_ENTRIES = 2000                 # files and directories together
MAX_BYTES = 256 * 1024 * 1024      # all file content together
MAX_DEPTH = 8
FILE_MODE = 0o644
DIR_MODE = 0o755
CHUNK = 1024 * 1024


class _State:
    def __init__(self, max_entries: int, max_bytes: int, max_depth: int):
        self.entries = 0
        self.bytes = 0
        self.max_entries, self.max_bytes, self.max_depth = max_entries, max_bytes, max_depth


def _short(path: str) -> str:
    return path if len(path) <= 80 else path[:77] + "..."


def _visit(src: str, dst: Optional[str], rel: str, depth: int, state: _State) -> None:
    """Walk (and, with `dst`, copy) one directory. Raises ConfigError with the reason."""
    if depth > state.max_depth:
        raise ConfigError("seed/ is nested deeper than %d levels at %s" % (state.max_depth, _short(rel)))
    for name in sorted(os.listdir(src)):
        path, shown = os.path.join(src, name), _short(os.path.join(rel, name))
        state.entries += 1
        if state.entries > state.max_entries:
            raise ConfigError("seed/ holds more than %d files and directories" % state.max_entries)
        mode = os.lstat(path).st_mode
        target = os.path.join(dst, name) if dst is not None else None
        if stat.S_ISDIR(mode):
            if target is not None:
                os.mkdir(target, DIR_MODE)
                os.chmod(target, DIR_MODE)
            _visit(path, target, os.path.join(rel, name), depth + 1, state)
        elif stat.S_ISREG(mode):
            _file(path, target, shown, state)
        else:
            raise ConfigError("seed/%s is not a plain file or directory (a link or a special file); "
                              "seed/ may hold only plain files and directories" % shown)


def _file(path: str, target: Optional[str], shown: str, state: _State) -> None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise ConfigError("seed/%s cannot be opened as a plain file" % shown)
    try:
        opened = os.fstat(fd)  # what was opened, not what was listed
        if not stat.S_ISREG(opened.st_mode):
            raise ConfigError("seed/%s is not a plain file" % shown)
        if opened.st_nlink > 1:
            raise ConfigError("seed/%s has more than one link (a hard link, which would copy a file from "
                              "elsewhere); seed/ may hold only plain files and directories" % shown)
        out = None
        if target is not None:
            try:
                out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)
            except OSError as exc:
                raise ConfigError("seed/%s cannot be copied: %s" % (shown, exc.strerror))
        try:
            while True:
                chunk = os.read(fd, CHUNK)
                if not chunk:
                    break
                state.bytes += len(chunk)
                if state.bytes > state.max_bytes:
                    raise ConfigError("seed/ holds more than %d bytes" % state.max_bytes)
                if out is not None:
                    os.write(out, chunk)
            if out is not None:
                os.fchmod(out, FILE_MODE)
        finally:
            if out is not None:
                os.close(out)
    finally:
        os.close(fd)


def check_seed(src: str, max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_BYTES,
               max_depth: int = MAX_DEPTH) -> Optional[str]:
    """Why `src` cannot be a seed/ directory, or None. Reads every file (to count its bytes)."""
    try:
        if not stat.S_ISDIR(os.lstat(src).st_mode):
            return "seed is not a directory (a link is refused)"
        _visit(src, None, "", 1, _State(max_entries, max_bytes, max_depth))
    except ConfigError as exc:
        return str(exc)
    except OSError as exc:
        return "seed/ cannot be read (%s)" % exc.strerror
    return None


def copy_seed(src: str, dst: str, max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_BYTES,
              max_depth: int = MAX_DEPTH) -> None:
    """Copy src to the new directory dst: plain files and directories only, fixed modes, bounded."""
    if not stat.S_ISDIR(os.lstat(src).st_mode):
        raise ConfigError("seed is not a directory (a link is refused)")
    os.mkdir(dst, DIR_MODE)
    try:
        os.chmod(dst, DIR_MODE)
        _visit(src, dst, "", 1, _State(max_entries, max_bytes, max_depth))
    except BaseException:
        shutil.rmtree(dst, ignore_errors=True)   # a copy refused part-way is not left behind
        raise
