"""Users, the password hash, the lockout rule and what a session lasts.

Decides only: it opens no file and reads no clock. The caller passes the time and the salt.
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import threading
import hmac
import os
import re
import secrets
from typing import NamedTuple, Optional, Tuple

from .wellformed import MAX_ID, whole_number

# The specification's rule: five wrong passwords for a username lock it for fifteen minutes.
LOCK_AFTER_FAILURES = 5
LOCK_SECONDS = 15 * 60
# Failures older than the lock window are forgotten, so a typo a month never adds up to a lock.
FAILURE_WINDOW_SECONDS = LOCK_SECONDS
# A session lasts 30 days from sign-in (specification, "Sign-in"); the sign-in form's token lasts a short while.
SESSION_SECONDS = 30 * 24 * 60 * 60
SIGNIN_FORM_SECONDS = 30 * 60

# scrypt as the OWASP guidance gives it: n=2**17, r=8, p=1 (128 MiB a try). The parameters are
# stored with each hash, so raising these later does not break an existing hash.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 17, 8, 1
# The weakest cost a stored hash may have. Below it the service does not start, so a hand-written
# cheap hash cannot be planted. The ceilings keep a corrupt file from asking for gigabytes.
MIN_SCRYPT_N = 2 ** 14
MAX_SCRYPT_N, MAX_SCRYPT_R, MAX_SCRYPT_P = 2 ** 20, 32, 16
# Verifying a stored hash checks its shape only: the floor was enforced when the secrets file was read,
# and is read again on every request that needs a user.
SHAPE_ONLY_N = 2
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


# At most this many password hashes run at once (each holds about 128 MiB), whatever the number of server threads. A sign-in that
# cannot get a slot in HASH_WAIT_S seconds is told to try again, and it is not counted as a try. Adding a user is not bounded by it.
HASH_AT_ONCE = 2
HASH_WAIT_S = 5
HASH_SLOTS = threading.BoundedSemaphore(HASH_AT_ONCE)


class HashBusy(Exception):
    pass


@contextlib.contextmanager
def hash_slot():
    """A turn at hashing a password, or HashBusy after HASH_WAIT_S."""
    if not HASH_SLOTS.acquire(timeout=HASH_WAIT_S):
        raise HashBusy()
    try:
        yield
    finally:
        HASH_SLOTS.release()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=256 * n * r + 2 ** 20, dklen=32)


def hash_password(password: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    digest = _scrypt(password, salt, n, r, p)
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return "scrypt$%d$%d$%d$%s$%s" % (n, r, p, b64(salt), b64(digest))


def parse_hash(stored: str, min_n: int) -> Hash:
    """Reads a stored hash; raises ValueError without quoting it (it is a secret).

    `from None` everywhere: a chained error would print the original message, which can hold a piece of the hash.
    """
    parts = stored.split("$") if isinstance(stored, str) else []
    if len(parts) != 6 or parts[0] != "scrypt":
        raise ValueError("not a scrypt hash")
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, digest = base64.b64decode(parts[4], validate=True), base64.b64decode(parts[5], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("not a scrypt hash") from None
    if n < 2 or n & (n - 1) or r < 1 or p < 1 or not salt or not digest:
        raise ValueError("not a scrypt hash")
    if n > MAX_SCRYPT_N or r > MAX_SCRYPT_R or p > MAX_SCRYPT_P:
        raise ValueError("scrypt cost above the maximum")
    if n < min_n:
        raise ValueError("scrypt cost below the minimum")
    return Hash(n, r, p, salt, digest)


def verify_password(stored: str, password: str) -> bool:
    parsed = parse_hash(stored, SHAPE_ONLY_N)
    candidate = _scrypt(password, parsed.salt, parsed.n, parsed.r, parsed.p)
    return hmac.compare_digest(candidate, parsed.digest)


def costliest(stored_hashes) -> Optional[str]:
    """The stored hash that costs most to check, so a made-up name spends what the dearest real one does."""
    best, best_cost = None, -1
    for stored in stored_hashes:
        parsed = parse_hash(stored, SHAPE_ONLY_N)
        cost = parsed.n * parsed.r * parsed.p
        if cost > best_cost:
            best, best_cost = stored, cost
    return best


def verify_nothing(password: str, like: Optional[str] = None) -> None:
    """Spends the time a real check spends, so an unknown username answers no faster than a known one.
    `like` is a stored hash whose cost to match; without one, the default cost."""
    n, r, p = SCRYPT_N, SCRYPT_R, SCRYPT_P
    if like is not None:
        parsed = parse_hash(like, SHAPE_ONLY_N)
        n, r, p = parsed.n, parsed.r, parsed.p
    _scrypt(password, b"\0" * SALT_BYTES, n, r, p)


def fingerprint(stored: str) -> str:
    """Names the password a session was issued under without keeping the hash on the session."""
    return hashlib.sha256(stored.encode("utf-8")).hexdigest()[:32]


def _form_mac(key: bytes, host: str, expires: int, nonce: str) -> str:
    return hmac.new(key, ("signin|%s|%d|%s" % (host, expires, nonce)).encode("utf-8"), hashlib.sha256).hexdigest()


def issue_form_token(key: bytes, host: str, now: float, nonce: str) -> Tuple[str, str]:
    """(cookie value, form token) for a sign-in form. Nothing is stored: the token is a MAC of the cookie."""
    expires = int(now) + SIGNIN_FORM_SECONDS
    return "%d.%s" % (expires, nonce), _form_mac(key, host, expires, nonce)


def form_token_for(key: bytes, host: str, cookie: Optional[str], now: float) -> Optional[str]:
    """The token a sign-in form must carry, for this cookie; None when there is no good cookie."""
    expires_text, sep, nonce = (cookie or "").partition(".")
    expires = whole_number(expires_text, 0, MAX_ID)       # the browser sends it back: read as any number from outside is
    if not sep or not nonce or expires is None:
        return None
    if now >= expires or expires - now > SIGNIN_FORM_SECONDS:
        return None
    return _form_mac(key, host, expires, nonce)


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
