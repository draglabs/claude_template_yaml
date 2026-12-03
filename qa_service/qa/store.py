"""SQLite, one file per project: every read and write, and the rules about them.

A Store knows one file. It is given the time on every call and reads no clock.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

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
create table if not exists drafts (
    id        integer primary key autoincrement,
    username  text not null,      -- a draft is its writer's alone
    ticket    text not null,      -- the board's id of the ticket; empty for the New Ticket box
    round     text not null,      -- 1, 2, planning, or new
    body      text not null,
    created   real not null
);
create index if not exists drafts_by_writer on drafts (username, ticket, round);
create table if not exists presses (
    id        integer primary key autoincrement,
    ticket    text not null,
    round     text not null,
    since     real not null,      -- when the ticket began waiting: which stay in the round this is
    kind      text not null,
    username  text not null,
    pressed_at real not null,
    commit_sha text not null,     -- the deployed commit; empty when it was not known
    answer    text not null default '',   -- what the board answered
    unique (ticket, round, since)
);
create table if not exists results (
    session_hash text not null,   -- the session the sentence is for
    key       text not null,      -- the section it is shown in
    sentence  text not null,
    at        real not null,
    primary key (session_hash, key)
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


class Draft(NamedTuple):
    id: int
    username: str
    ticket: str
    round: str
    body: str
    created: float


class PressRow(NamedTuple):
    id: int
    ticket: str
    round: str
    since: float
    kind: str
    username: str
    pressed_at: float
    commit: str
    answer: str


# A sentence kept for the page a no-script press goes back to is dropped after this long, read or not.
RESULT_KEPT_S = 600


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

    # --- drafts: each belongs to the signed-in user who wrote it ---

    def save_draft(self, username: str, ticket: str, round_: str, body: str, now: float) -> int:
        with closing(self._connect()) as conn:
            return conn.execute("insert into drafts (username, ticket, round, body, created) values (?, ?, ?, ?, ?)",
                                (username, ticket, round_, body, now)).lastrowid

    def drafts_of(self, username: str) -> List[Draft]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select id, username, ticket, round, body, created from drafts where username = ? "
                                "order by created, id", (username,)).fetchall()
        return [Draft(*row) for row in rows]

    def drafts_for(self, username: str, ticket: str, round_: str) -> List[Draft]:
        return [one for one in self.drafts_of(username) if (one.ticket, one.round) == (ticket, round_)]

    def update_draft(self, username: str, draft_id: int, body: str) -> bool:
        with closing(self._connect()) as conn:
            return conn.execute("update drafts set body = ? where id = ? and username = ?", (body, draft_id, username)).rowcount > 0

    def delete_draft(self, username: str, draft_id: int) -> bool:
        return self.delete_drafts(username, [draft_id]) > 0

    def delete_drafts(self, username: str, ids: Sequence[int]) -> int:
        """Exactly these drafts, and only the user's own. How many went."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            gone = sum(conn.execute("delete from drafts where id = ? and username = ?", (one, username)).rowcount for one in ids)
            conn.execute("commit")
        return gone

    # --- the press record ---

    def record_press(self, *, ticket: str, round: str, since: float, kind: str, username: str, now: float, commit: str) -> Optional[int]:
        """Records a press before it is sent, which is what stops a second one. None when this ticket's stay in this
        round has been pressed already: the unique constraint decides, not a check before it."""
        with closing(self._connect()) as conn:
            try:
                return conn.execute("insert into presses (ticket, round, since, kind, username, pressed_at, commit_sha) "
                                    "values (?, ?, ?, ?, ?, ?, ?)", (ticket, round, since, kind, username, now, commit)).lastrowid
            except sqlite3.IntegrityError:
                return None

    def take_back_press(self, press_id: int) -> None:
        """A press the board refused did not happen: the record goes, so it can be pressed again."""
        with closing(self._connect()) as conn:
            conn.execute("delete from presses where id = ?", (press_id,))

    def keep_answer(self, press_id: int, answer: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("update presses set answer = ? where id = ?", (answer, press_id))

    def all_presses(self) -> List[PressRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select id, ticket, round, since, kind, username, pressed_at, commit_sha, answer from presses").fetchall()
        return [PressRow(*row) for row in rows]

    def press_for(self, ticket: str, round: str, since: float) -> Optional[PressRow]:
        with closing(self._connect()) as conn:
            row = conn.execute("select id, ticket, round, since, kind, username, pressed_at, commit_sha, answer from presses "
                               "where ticket = ? and round = ? and since = ?", (ticket, round, since)).fetchone()
        return PressRow(*row) if row else None

    # --- a sentence for the page a press without script goes back to ---

    def put_result(self, session_token: str, key: str, sentence: str, now: float) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from results where at <= ?", (now - RESULT_KEPT_S,))
            conn.execute("insert or replace into results values (?, ?, ?, ?)", (_hash(session_token), key, sentence, now))

    def take_results(self, session_token: str, now: float) -> Dict[str, str]:
        """The sentences waiting for this session, once: they are gone after this."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            rows = conn.execute("select key, sentence from results where session_hash = ? and at > ?",
                                (_hash(session_token), now - RESULT_KEPT_S)).fetchall()
            conn.execute("delete from results where session_hash = ?", (_hash(session_token),))
            conn.execute("commit")
        return dict(rows)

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
