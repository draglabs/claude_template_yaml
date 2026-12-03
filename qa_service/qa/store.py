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
    username   text not null,
    fingerprint text not null,    -- of the password hash it was issued under; a new password ends it
    csrf       text not null,
    created    real not null,
    expires    real not null
);
create table if not exists board_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read; null while none has been
    body      text,               -- the last list as JSON (waiting.Snapshot)
    problem   text not null default '',   -- why the latest try failed; empty after a good read
    tried_at  real
);
create table if not exists failures (
    username     text primary key,
    count        integer not null,
    last_failure real,
    locked_until real
);
"""


# Rows a project's failure table may hold. Past it, the oldest unlocked names are dropped. A flood of
# made-up names is the front door's rate limit to stop; this only keeps the table from growing for ever.
MAX_FAILURE_ROWS = 10_000


class KeptList(NamedTuple):
    read_at: Optional[float]
    body: Optional[str]
    problem: str
    tried_at: Optional[float]


class Session(NamedTuple):
    username: str
    csrf: str
    host: str
    fingerprint: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str):
        self.path = path
        self.max_failure_rows = MAX_FAILURE_ROWS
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

    def create_session(self, host: str, username: str, now: float, lifetime: float, fingerprint: str) -> Tuple[str, str]:
        token, csrf = signin.new_token(), signin.new_token()
        with closing(self._connect()) as conn:
            conn.execute("delete from sessions where expires <= ?", (now,))
            conn.execute("insert into sessions values (?, ?, ?, ?, ?, ?, ?)",
                         (_hash(token), host, username, fingerprint, csrf, now, now + lifetime))
        return token, csrf

    def find_session(self, token: str, host: str, now: float) -> Optional[Session]:
        with closing(self._connect()) as conn:
            row = conn.execute("select username, csrf, host, fingerprint from sessions where token_hash = ? and host = ? and expires > ?",
                               (_hash(token), host, now)).fetchone()
        return Session(*row) if row else None

    def delete_session(self, token: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from sessions where token_hash = ?", (_hash(token),))

    # --- the last list read from the board ---

    def load_list(self) -> Optional[KeptList]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at from board_list where id = 1").fetchone()
        return KeptList(*row) if row else None

    def save_list(self, read_at: float, body: str) -> None:
        """A good read: replaces the list and forgets any earlier failure."""
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into board_list values (1, ?, ?, '', ?)", (read_at, body, read_at))

    def save_problem(self, tried_at: float, problem: str) -> None:
        """A failed read: the list kept stays as it was, and the failure is kept beside it."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into board_list (id) values (1)")
            conn.execute("update board_list set problem = ?, tried_at = ? where id = 1", (problem, tried_at))
            conn.execute("commit")

    # --- the lockout ---

    def charge_attempt(self, username: str, now: float,
                       rule: Callable[[LockState, float], LockState]) -> Tuple[LockState, bool]:
        """One transaction: refuse if the username is locked, else count this try as a failure now.

        The try is charged before the password is checked and cleared if it was right, so parallel
        tries cannot each pass the lock check and all get a go. Returns (state, allowed).
        """
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            # Forget names whose failures are old, so made-up names do not pile up.
            conn.execute("delete from failures where (locked_until is null or locked_until <= ?) and last_failure <= ?",
                         (now, now - signin.FAILURE_WINDOW_SECONDS))
            row = conn.execute("select count, last_failure, locked_until from failures where username = ?",
                               (username,)).fetchone()
            state = LockState(*row) if row else LockState(0, None, None)
            if signin.is_locked(state, now):
                conn.execute("commit")
                return state, False
            state = rule(state, now)
            conn.execute("insert or replace into failures values (?, ?, ?, ?)", (username, *state))
            conn.execute(
                "delete from failures where username in (select username from failures "
                "where locked_until is null or locked_until <= ? order by last_failure asc limit "
                "max(0, (select count(*) from failures) - ?))", (now, self.max_failure_rows))
            conn.execute("commit")
        return state, True

    def clear_failures(self, username: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from failures where username = ?", (username,))
