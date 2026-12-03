"""SQLite, one file per project: every read and write, and the rules about them.

A Store knows one file. It is given the time on every call and reads no clock.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing
from typing import Callable, NamedTuple, Optional, Tuple

from . import signin
from .signin import LockState

SCHEMA = """
create table if not exists sessions (
    token_hash text primary key,
    host       text not null,
    username   text,              -- null: the page that holds a sign-in form's token
    csrf       text not null,
    created    real not null,
    expires    real not null
);
create table if not exists failures (
    username     text primary key,
    count        integer not null,
    last_failure real,
    locked_until real
);
"""


class Session(NamedTuple):
    username: Optional[str]
    csrf: str
    host: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str):
        self.path = path
        if not os.path.exists(path):
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        # One connection per call: the server is threaded and a connection is not shared.
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.execute("pragma journal_mode=wal")
        return conn

    # --- sessions ---

    def create_session(self, host: str, username: Optional[str], now: float, lifetime: float) -> Tuple[str, str]:
        token, csrf = signin.new_token(), signin.new_token()
        with closing(self._connect()) as conn:
            conn.execute("delete from sessions where expires <= ?", (now,))
            conn.execute("insert into sessions values (?, ?, ?, ?, ?, ?)",
                         (_hash(token), host, username, csrf, now, now + lifetime))
        return token, csrf

    def find_session(self, token: str, host: str, now: float) -> Optional[Session]:
        with closing(self._connect()) as conn:
            row = conn.execute("select username, csrf, host from sessions where token_hash = ? and host = ? and expires > ?",
                               (_hash(token), host, now)).fetchone()
        return Session(*row) if row else None

    def delete_session(self, token: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from sessions where token_hash = ?", (_hash(token),))

    # --- the lockout ---

    def lock_state(self, username: str) -> LockState:
        with closing(self._connect()) as conn:
            row = conn.execute("select count, last_failure, locked_until from failures where username = ?",
                               (username,)).fetchone()
        return LockState(*row) if row else LockState(0, None, None)

    def record_failure(self, username: str, now: float,
                       rule: Callable[[LockState, float], LockState]) -> LockState:
        """Applies the rule to the stored state in one transaction, so threads cannot lose a failure."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            # Forget names whose failures are old, so a flood of made-up names cannot grow the table for ever.
            conn.execute("delete from failures where (locked_until is null or locked_until <= ?) and last_failure <= ?",
                         (now, now - signin.FAILURE_WINDOW_SECONDS))
            row = conn.execute("select count, last_failure, locked_until from failures where username = ?",
                               (username,)).fetchone()
            state = rule(LockState(*row) if row else LockState(0, None, None), now)
            conn.execute("insert or replace into failures values (?, ?, ?, ?)", (username, *state))
            conn.execute("commit")
        return state

    def clear_failures(self, username: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from failures where username = ?", (username,))
