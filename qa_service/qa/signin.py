"""Users, the password hash, the lockout rule and what a session lasts.

Decides only: it opens no file and reads no clock. The caller passes the time and the salt.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
import secrets
from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

# The specification's rule: five wrong passwords for a username lock it for fifteen minutes.
LOCK_AFTER_FAILURES = 5
LOCK_SECONDS = 15 * 60
# Failures older than the lock window are forgotten, so a typo a month never adds up to a lock.
FAILURE_WINDOW_SECONDS = LOCK_SECONDS
# The specification fixes no session lifetime. A working day for a signed-in session;
# the page that holds a sign-in form's token lasts a short while.
SESSION_SECONDS = 12 * 60 * 60
ANONYMOUS_SESSION_SECONDS = 30 * 60

# scrypt: 2**14 * 8 * 1 uses 16 MiB and about 50 ms per try, the usual interactive setting.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 12

_USERNAME = re.compile(r"[a-z0-9][a-z0-9._@+-]{0,63}")


class LockState(NamedTuple):
    count: int
    last_failure: Optional[float]
    locked_until: Optional[float]


class Hash(NamedTuple):
    n: int
    r: int
    p: int
    salt: bytes
    digest: bytes


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def new_token() -> str:
    """A session id or a form token: 256 random bits. The one place randomness is drawn for them."""
    return secrets.token_urlsafe(32)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=256 * n * r + 2 ** 20, dklen=32)


def hash_password(password: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    digest = _scrypt(password, salt, n, r, p)
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return "scrypt$%d$%d$%d$%s$%s" % (n, r, p, b64(salt), b64(digest))


def parse_hash(stored: str) -> Hash:
    """Reads a stored hash; raises ValueError without quoting it (it is a secret)."""
    parts = stored.split("$") if isinstance(stored, str) else []
    if len(parts) != 6 or parts[0] != "scrypt":
        raise ValueError("not a scrypt hash")
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, digest = base64.b64decode(parts[4], validate=True), base64.b64decode(parts[5], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("not a scrypt hash")
    if n < 2 or n & (n - 1) or r < 1 or p < 1 or not salt or not digest:
        raise ValueError("not a scrypt hash")
    return Hash(n, r, p, salt, digest)


def verify_password(stored: str, password: str) -> bool:
    parsed = parse_hash(stored)
    candidate = _scrypt(password, parsed.salt, parsed.n, parsed.r, parsed.p)
    return hmac.compare_digest(candidate, parsed.digest)


_dummy: Optional[str] = None


def verify_nothing(password: str) -> None:
    """Spends the time a real check spends, so an unknown username answers no faster than a known one."""
    global _dummy
    if _dummy is None:
        _dummy = hash_password("no such user", b"\0" * SALT_BYTES)
    verify_password(_dummy, password)


def normalise_username(raw: str) -> Optional[str]:
    name = raw.strip().lower() if isinstance(raw, str) else ""
    return name if _USERNAME.fullmatch(name) else None


def is_locked(state: LockState, now: float) -> bool:
    return state.locked_until is not None and now < state.locked_until


def after_failure(state: LockState, now: float) -> LockState:
    count = state.count
    if state.last_failure is None or now - state.last_failure >= FAILURE_WINDOW_SECONDS:
        count = 0
    if state.locked_until is not None and now >= state.locked_until:
        count = 0
    count += 1
    if count >= LOCK_AFTER_FAILURES:
        return LockState(0, now, now + LOCK_SECONDS)
    return LockState(count, now, None)


@dataclass(frozen=True)
class Attempt:
    ok: bool
    locked: bool = False
