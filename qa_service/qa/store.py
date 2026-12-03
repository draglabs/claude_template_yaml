"""SQLite, one file per project: every read and write, and the rules about them.

A Store knows one file. It is given the time on every call and reads no clock.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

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
create table if not exists accepted_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read
    body      text,               -- the accepted tickets as JSON (a list of waiting.Accepted)
    problem   text not null default '',
    tried_at  real
);
create table if not exists app_status (
    app       text not null,
    environment text not null,
    source    text not null check (source in ('asked', 'posted')),
    body      text,               -- the last good status as JSON (appsite.Status); null while none has been
    at        real,               -- when it was answered or posted
    problem   text not null default '',   -- asked only: why the latest ask failed; empty after a good one
    tried_at  real,               -- asked only: when the latest ask was made
    primary key (app, environment, source)
);
create table if not exists git_ahead (
    app       text primary key,
    live      text not null,      -- the commits the count was read for
    dev       text not null,
    count     integer,            -- commits dev is ahead of live; null while none has been read for these commits
    capped    integer not null default 0,
    read_at   real,
    problem   text not null default '',
    tried_at  real
);
create table if not exists settings_changes (
    id        integer primary key autoincrement,
    at        real not null,
    username  text not null,
    what      text not null,      -- the value's name ("board key", "presser added: dana"), never the value
    secret    text                -- the secret's name when the change set one: its last row says when and who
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


class StatusRow(NamedTuple):
    body: Optional[str]
    at: Optional[float]
    problem: str
    tried_at: Optional[float]


class AheadRow(NamedTuple):
    live: str
    dev: str
    count: Optional[int]
    capped: bool
    read_at: Optional[float]
    problem: str
    tried_at: Optional[float]


class ChangeRow(NamedTuple):
    at: float
    username: str
    what: str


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

    def delete_sessions_for(self, username: str) -> int:
        """Ends every session of one user at once; how many were ended."""
        with closing(self._connect()) as conn:
            return conn.execute("delete from sessions where username = ?", (username,)).rowcount

    def check_writable(self) -> None:
        """Raises sqlite3.Error when the file cannot be written: asked before a change replaces any file."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("rollback")

    def forget_app(self, app: str) -> None:
        """Drops what is kept for an app that was removed, so one added later under the name starts clean."""
        with closing(self._connect()) as conn:
            conn.execute("delete from app_status where app = ?", (app,))
            conn.execute("delete from git_ahead where app = ?", (app,))

    # --- the settings record ---

    def record_change(self, at: float, username: str, what: str, secret: Optional[str] = None) -> None:
        """One change, by name. Never given a value; `secret` names the secret it set, if it did."""
        with closing(self._connect()) as conn:
            conn.execute("insert into settings_changes (at, username, what, secret) values (?, ?, ?, ?)",
                         (at, username, what, secret))

    def load_changes(self, limit: int) -> List[ChangeRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select at, username, what from settings_changes order by id desc limit ?", (limit,)).fetchall()
        return [ChangeRow(*row) for row in rows]

    def last_secret_changes(self) -> Dict[str, Tuple[float, str]]:
        """Secret name -> (when, who) of the latest change that set it."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select secret, at, username from settings_changes where id in "
                                "(select max(id) from settings_changes where secret is not null group by secret)").fetchall()
        return {name: (at, who) for name, at, who in rows}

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

    # --- the accepted tickets (the status page only) ---

    def load_accepted(self) -> Optional[KeptList]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at from accepted_list where id = 1").fetchone()
        return KeptList(*row) if row else None

    def save_accepted(self, read_at: float, body: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into accepted_list values (1, ?, ?, '', ?)", (read_at, body, read_at))

    def save_accepted_problem(self, tried_at: float, problem: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into accepted_list (id) values (1)")
            conn.execute("update accepted_list set problem = ?, tried_at = ? where id = 1", (problem, tried_at))
            conn.execute("commit")

    # --- what is running where ---

    def keep_asked(self, app: str, environment: str, now: float, body: Optional[str], problem: str) -> None:
        """An ask of the app's status address. A good answer replaces the last one; a failure leaves the last
        good one as it was and is kept beside it, so "not answering" can say what it last said."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into app_status (app, environment, source) values (?, ?, 'asked')", (app, environment))
            if body is not None:
                conn.execute("update app_status set body = ?, at = ?, problem = '', tried_at = ? "
                             "where app = ? and environment = ? and source = 'asked'", (body, now, now, app, environment))
            else:
                conn.execute("update app_status set problem = ?, tried_at = ? where app = ? and environment = ? and source = 'asked'",
                             (problem, now, app, environment))
            conn.execute("commit")

    def keep_posted(self, app: str, environment: str, now: float, body: str) -> None:
        """What an app's build posted: the latest per app and environment."""
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into app_status (app, environment, source, body, at, problem) values (?, ?, 'posted', ?, ?, '')",
                         (app, environment, body, now))

    def load_statuses(self) -> Dict[Tuple[str, str, str], StatusRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select app, environment, source, body, at, problem, tried_at from app_status").fetchall()
        return {(app, env, source): StatusRow(body, at, problem, tried) for app, env, source, body, at, problem, tried in rows}

    def keep_ahead(self, app: str, live: str, dev: str, now: float, count: Optional[int], capped: bool, problem: str) -> None:
        """A read of the git host for this pair of commits. A failure keeps the count already read for the same pair;
        for another pair nothing is kept: a count belongs to the commits it was read for."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            row = conn.execute("select live, dev, count, capped, read_at from git_ahead where app = ?", (app,)).fetchone()
            if count is not None:
                conn.execute("insert or replace into git_ahead values (?, ?, ?, ?, ?, ?, '', ?)",
                             (app, live, dev, count, int(capped), now, now))
            else:
                same = row is not None and row[0] == live and row[1] == dev
                conn.execute("insert or replace into git_ahead values (?, ?, ?, ?, ?, ?, ?, ?)",
                             (app, live, dev, row[2] if same else None, row[3] if same else 0, row[4] if same else None, problem, now))
            conn.execute("commit")

    def load_aheads(self) -> Dict[str, AheadRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select app, live, dev, count, capped, read_at, problem, tried_at from git_ahead").fetchall()
        return {app: AheadRow(live, dev, count, bool(capped), read_at, problem, tried) for app, live, dev, count, capped, read_at, problem, tried in rows}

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
