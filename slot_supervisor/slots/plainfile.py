"""Reading a file a project can influence: never a link, never a wait, never unbounded."""
from __future__ import annotations

import os
import stat


class NotAPlainFile(Exception):
    """The sentence says why: it is meant to be shown."""


def read_plain_file(path: str, limit: int) -> bytes:
    """Up to `limit` + 1 bytes of `path` (one more than `limit` tells the caller it is too big).

    Opened without following a link and without blocking (a pipe would otherwise wait for a
    writer while the supervisor holds its lock), judged by the open descriptor, and always closed.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise NotAPlainFile("cannot be opened as a plain file (%s)" % exc.strerror)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotAPlainFile("must be a regular file, not a directory, a pipe or a link")
        return os.read(fd, limit + 1)
    finally:
        os.close(fd)
