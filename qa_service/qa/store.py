"""SQLite, one file per project: every read and write, and the rules about them.

A Store knows one file. It is given the time on every call and reads no clock.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from contextlib import closing
from typing import TYPE_CHECKING, Callable, Collection, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from . import presses as press_rules
from . import signin, switches
from . import stays as stay_rules
from .runs import Case, RunDetail, RunRow, Suite
from .signin import LockState
from .wellformed import ticket_name, usable_id

if TYPE_CHECKING:
    from .runs import Run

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
-- W-J4 (qa/lanes.py): the company's open tickets and goals as last read for this project (one row).
create table if not exists open_tickets (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the read of the list in `body` began; null while none has been
    body      text,               -- lanes.Kept as JSON
    problem   text not null default '',   -- why the latest try failed; empty after a good read
    tried_at  real
);
-- W-J22: the same read in the shape of the lanes by status (lanes.Kept: a ticket's lane is its status, with the person assigned). A table
-- of its own: the version before reads `open_tickets` and would draw a lane it does not know; this one never reads `open_tickets`, and
-- empties it at its first save, so a rollback reads the open list afresh (its lane waits start again) instead of drawing one of before.
create table if not exists open_lanes (
    id        integer primary key check (id = 1),
    read_at   real,
    body      text,
    problem   text not null default '',
    tried_at  real
);
-- W-J17: the ids of the open tickets whose row said nobody holds them, in the read `open_tickets` keeps from `read_at`. Beside that body
-- and not in it: the version before reads the body, and refuses one with a field it does not know (every lane stay would start afresh).
create table if not exists open_unheld (
    id        integer primary key check (id = 1),
    read_at   real not null,
    ids       text not null       -- a JSON list
);
-- W-J7: ticket id -> the identifier of the planning ticket its description says it was cut from (`Cut from <identifier>`), in the read
-- `open_tickets` keeps from `read_at`. Beside that body and not in it, as `open_unheld` is.
create table if not exists open_cut_from (
    id        integer primary key check (id = 1),
    read_at   real not null,
    pairs     text not null       -- a JSON object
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
create table if not exists repo_pulls (
    repo      text primary key,
    body      text,               -- the last good list as JSON (pulls.to_json); null while none has been read
    read_at   real,
    problem   text not null default '',   -- why the latest try failed; empty after a good read
    tried_at  real
);
create table if not exists ticket_branches (
    ticket    text primary key,   -- the board's id of the ticket
    branch    text,               -- the branch the board holds for it ('' when it holds none); null while never read
    branch_cut integer not null default 0,   -- 1: redaction or the cut changed it, so it is never compared for equality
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
create table if not exists drafts (
    id        integer primary key autoincrement,
    username  text not null,      -- a draft is its writer's alone
    ticket    text not null,      -- the board's id of the ticket; empty for the New Ticket box
    round     text not null,      -- 1, 2, planning, or new
    body      text not null,
    created   real not null,
    claim     text not null default '',   -- the request that is sending it now; empty when none is
    held      integer not null default 0, -- 1: it may already have been sent, so it is not sent again unless he says so
    identifier text not null default '',  -- the ticket's identifier when it was written, to name the ticket once no list holds it
    verified  integer not null default 1  -- 0: written for a ticket no list held, so the identifier is the form's and unconfirmed
);
create index if not exists drafts_by_writer on drafts (username, ticket, round);
create table if not exists presses (
    id        integer primary key autoincrement,
    ticket    text not null,
    round     text not null,
    since     real not null,      -- when the ticket began waiting, as read when it was pressed (the section shows its press by it)
    kind      text not null,
    username  text not null,
    pressed_at real not null,
    commit_sha text not null,     -- the deployed commit; empty when it was not known
    answer    text not null default '',   -- what the board answered
    state     text not null default 'inflight' check (state in ('inflight', 'done', 'unconfirmed', 'superseded')),
    draft_ids text not null default '[]', -- the drafts the press carried
    identifier text not null default '',  -- the ticket's head as it was pressed: what its section is drawn from once the
    title     text not null default '',   -- ticket has left the labelled lists
    project   text not null default '',
    summary   text not null default '',
    project_id text not null default '',  -- the board project's id, which says which tab its section stays in
    gave_up_at real,                      -- when the service stopped waiting for the update (a held press); null otherwise
    given_back_at real,                   -- when a held press was given back (the button came back); a row so kept is history
    closing   text not null default '',   -- the "By" and commit lines the press's comment ends with, which is how it is known on the board
    seen_ids  text not null default '',   -- JSON list of the ids of the ticket's comments when the press began; '' when they could not be read
    comment_seen_at real,                 -- when the press's own comment was first seen on the ticket; null until then
    told      integer not null default 0, -- 1: the page that was showing the hold has been told how it ended
    read_at   real,                       -- when a read of the ticket for this held press was last made (bounds the asking)
    finishes  text not null default '[]', -- JSON list of the finishes of this press: {at, by, answer}
    rest_at   real,                       -- when the rest of it (the label change, the hand-over) was known applied: a finish the
                                          -- board answered, or a read that found the label gone; null until then
    unsent_at real,                       -- W-H15: when a held press's comment was found not to have reached the ticket (the label gone
                                          -- and its own comment not on it: the notes it carried were given back); null otherwise
    waits_on  text,                       -- W-J1, a Start only: JSON list of the open blockers its fresh read named ([]: it wrote in_progress,
                                          -- else it wrote no status); null for every other press (presses.start_waits)
    outcome   text                        -- W-J2: how the press ended, a code of presses.OUTCOMES written in the statement that records it
                                          -- (with `answer`); null only in a row an earlier version wrote, until the store is next opened
                                          -- (_carry_over), and read meanwhile as the code its sentence carries (_press)
    , agent   text not null default ''    -- W-J22: the agent's id the press handed the ticket to ('' for none, and in a row of before):
                                          -- what a settle reads the hand-over by when the press names no fixed agent (Send back)
);
-- One press per ticket and round that is in flight or stands; a superseded one is history.
create unique index if not exists presses_live on presses (ticket, round) where state != 'superseded';
-- Each listed ticket's comments as last read (W-H7 fix 2): read again only when its row's updatedAt moved (qa/comment_reads.py).
create table if not exists ticket_comments (
    ticket     text primary key,  -- the board's id of the ticket
    updated_at text not null default '',  -- the row's updatedAt when they were read
    read_at    real not null,
    newest     integer not null,  -- how many were asked for
    body       text,              -- the comments as JSON; null when the read failed
    problem    text not null default ''
);
create table if not exists board_runs (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the read of the runs began; null while none has been
    body      text,               -- pressed.RunsRead as JSON
    problem   text not null default '',
    tried_at  real
);
-- The Archive (W-H11, qa/archive.py): the closed tickets as last read (one row), each archived ticket's rundown as
-- read when it was opened, and who sent a note from the Archive on which closing of a ticket.
create table if not exists archive_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read; null while none has been
    body      text,               -- archive.Kept as JSON
    problem   text not null default '',
    tried_at  real,
    asked_at  real                -- when a read was asked for whatever the list's age (a note was sent from it); null: never
);
create table if not exists archive_rundowns (
    ticket     text primary key,  -- the board's id of the ticket
    asked_at   real,              -- when it was last opened with nothing good kept: a read is wanted when this is after tried_at
    updated_at text not null default '',  -- the row's updatedAt the text was read for
    read_at    real,              -- when the text was read; null while none has been
    text       text,              -- the rundown, redacted and cut; '' when the ticket had none
    problem    text not null default '',
    tried_at   real
);
create table if not exists archive_sent (
    ticket     text not null,
    closed     text not null,     -- the completedAt (else updatedAt) of the closing the note was sent on, as the list had it
    username   text not null,
    at         real not null,
    primary key (ticket, closed)
);
-- W-J12 (qa/team.py): what an Open to answer ticket asks him, the last comment an agent wrote on it, read when its panel is opened.
create table if not exists team_reads (
    ticket     text primary key,  -- the board's id of the ticket
    claimed_at real,              -- when the latest read was begun: a read is begun at most once in the one-ticket floor
    tried_at   real,              -- when the latest read ended; null while none has
    text       text,              -- the comment, redacted and cut; '' when no agent's comment was among those read
    author     text not null default '',  -- the agent's id that wrote it
    written_at real,              -- when it was written, as the board said
    problem    text not null default ''   -- why the latest read failed; '' after a good one
);
create table if not exists posted_notes (
    ticket    text not null,
    round     text not null,
    text      text not null,      -- what Notify the team posted, so it can be shown before the board is read again
    at        real not null
);
-- W-J17: each note Notify the team is sending, sent or holds as may have been sent, by ticket, for the minute a typed note equal to it is
-- refused (claim_notes). A digest of the text, never the text. Pruned at the next claim once past the minute.
create table if not exists note_sends (
    ticket    text not null,      -- the ticket's id; for the New Ticket box, the box of one person (once_ticket)
    digest    text not null,      -- sha256 of the note's text as it is posted
    username  text not null,
    token     text not null,      -- the claim of the request that sends it
    state     text not null check (state in ('sending', 'sent', 'held')),
    at        real not null       -- when it was claimed; when the board answered, once it has (or did not)
);
create index if not exists note_sends_by_ticket on note_sends (ticket, digest);
-- W-J20: when each claim on drafts was made and which drafts it took. A claim no request is sending any more (its outcome could not be
-- written) is held at the next draw, by the rule the open applies to every claim (hold_stale_claims); an outcome written after that
-- still counts, by the ids kept here. Deleted with the outcome.
create table if not exists draft_claims (
    token     text primary key,   -- the claim, as drafts.claim and note_sends.token carry it
    at        real not null,      -- when it was made
    ids       text not null,      -- the drafts it took, a JSON list
    held_at   real                -- when it was held as no longer sent by anyone; null while a request may be sending it
);
create table if not exists results (
    session_hash text not null,   -- the session the sentence is for
    key       text not null,      -- the section it is shown in
    sentence  text not null,
    at        real not null,
    primary key (session_hash, key)
);
create table if not exists harness_runs (
    id        integer primary key autoincrement,   -- arrival order: a later post has a larger id
    app       text not null,
    commit_sha text not null,
    run_url   text not null,       -- kept as text, shown as a link, never fetched
    started   real not null,
    seconds   real not null,
    arrived   real not null,
    passed    integer not null,
    failed    integer not null,
    skipped   integer not null
);
create index if not exists harness_runs_by_commit on harness_runs (app, commit_sha);
create table if not exists harness_suites (
    id        integer primary key autoincrement,
    run       integer not null,
    position  integer not null,
    title     text not null
);
create index if not exists harness_suites_by_run on harness_suites (run);
create table if not exists harness_cases (
    id        integer primary key autoincrement,
    run       integer not null,
    suite     integer not null,
    position  integer not null,
    title     text not null,
    result    text not null check (result in ('passed', 'failed', 'skipped')),
    reason    text not null default ''
);
create index if not exists harness_cases_by_run on harness_cases (run);
create table if not exists harness_asks (
    app       text primary key,
    at        real not null       -- when "Run it again" last called the webhook for this app
);
create table if not exists release_approvals (
    id        integer primary key autoincrement,
    tab       text not null,
    username  text not null,
    approved_at real not null,
    commit_sha text not null,
    version   text not null,
    tag_name  text not null,
    comment   text not null,
    unsettled text not null default '[]',    -- the names unsettled when it was pressed
    overridden text not null default '[]',   -- and which of those he pressed through
    state     text not null check (state in ('approved', 'sending', 'tagged', 'deploying', 'live', 'failed', 'unconfirmed', 'refused', 'not_known', 'asked')),
    reason    text not null default '',
    pipeline_url text not null default '',
    tagged_at real,
    updated_at real not null,
    given_up_at real                         -- when a presser's check gave this release up; null for every other row, and for rows made before this column
);
-- At most one approval of a tab is in flight; a finished or refused one is history and is never deleted.
create unique index if not exists release_in_flight on release_approvals (tab)
    where state in ('approved', 'sending', 'tagged', 'deploying', 'unconfirmed');
create table if not exists release_facts (
    tab       text primary key,
    read_at   real,
    body      text,               -- what the git host said about the tab, as JSON (release_read.Facts)
    problem   text not null default '',
    tried_at  real
);
create table if not exists feature_switches (
    name      text primary key,   -- a name on qa/switches.py's list; one no longer on it is deleted at open
    state     integer not null check (state in (0, 1))
);
create table if not exists failures (
    username     text primary key,
    count        integer not null,
    last_failure real,
    locked_until real
);
"""

# A ticket's stays under each waiting label (W-H10, qa/stays.py): the service's own first sighting of it carrying the label, until it is
# seen without it. A row is kept when its stay ends: history, never pruned (a press records the stay it was for by its `began_at`).
STAYS_SCHEMA = """
create table if not exists stays (
    id        integer primary key autoincrement,
    ticket    text not null,      -- the board's id of the ticket
    label     text not null,      -- fdr_qa_1, fdr_qa_2 or fdr_question
    began_at  real not null,      -- the first sighting (the service's clock): the stay's identity, a press's `since`
    blocked   real,               -- the row's blockedTransitionAt when the stay was first seen; null when it had none
    ended_at  real,               -- when it was seen without the label; null while it lasts
    updated   real                -- the row's updatedAt at the first sighting, for the waiting time shown; null when it had none or
                                  -- the stay was opened before W-H12 (it is then shown from the first sighting)
);
create unique index if not exists stays_open on stays (ticket, label) where ended_at is null;
create index if not exists stays_by_ticket on stays (ticket, label, began_at);
-- The labels whose stays are still to be adopted from a store made before W-H10: the first read of each binds the presses recorded
-- under the old rule to the stays it opens, then the label is taken off this list.
create table if not exists stays_to_adopt (
    label     text primary key
);
"""


# Rows a project's failure table may hold. Past it, the oldest unlocked names are dropped. A flood of
# made-up names is the front door's rate limit to stop; this only keeps the table from growing for ever.
MAX_FAILURE_ROWS = 10_000

# Harness runs kept for each app. Past it, the oldest posts (by arrival) go with their suites and cases, except the
# newest run of the commit the app has deployed.
MAX_RUNS_PER_APP = 200


class KeptList(NamedTuple):
    read_at: Optional[float]
    body: Optional[str]
    problem: str
    tried_at: Optional[float]


class ArchiveList(NamedTuple):
    read_at: Optional[float]
    body: Optional[str]
    problem: str
    tried_at: Optional[float]
    asked_at: Optional[float]


class ArchiveRundown(NamedTuple):
    ticket: str
    asked_at: Optional[float]
    updated_at: str
    read_at: Optional[float]
    text: Optional[str]
    problem: str
    tried_at: Optional[float]


class TeamRead(NamedTuple):
    ticket: str
    claimed_at: Optional[float]
    tried_at: Optional[float]
    text: Optional[str]
    author: str
    written_at: Optional[float]
    problem: str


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


class PullsRow(NamedTuple):
    body: Optional[str]
    read_at: Optional[float]
    problem: str
    tried_at: Optional[float]


class BranchRow(NamedTuple):
    branch: Optional[str]
    branch_cut: bool
    read_at: Optional[float]
    problem: str
    tried_at: Optional[float]


class ChangeRow(NamedTuple):
    at: float
    username: str
    what: str


class Draft(NamedTuple):
    id: int
    username: str
    ticket: str
    round: str
    body: str
    created: float
    held: bool = False
    identifier: str = ""
    verified: bool = True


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
    state: str
    draft_ids: List[int]
    identifier: str = ""      # the ticket's head as pressed (see the presses table)
    title: str = ""
    project: str = ""
    summary: str = ""
    project_id: str = ""      # the board project's id as pressed; "" in a row made before it was kept
    gave_up_at: Optional[float] = None       # see the presses table
    given_back_at: Optional[float] = None
    closing: str = ""         # "" in a row made before it was kept: only the label can settle such a row
    seen_ids: str = ""
    comment_seen_at: Optional[float] = None
    told: int = 0
    read_at: Optional[float] = None
    finishes: str = "[]"
    rest_at: Optional[float] = None
    unsent_at: Optional[float] = None        # see the presses table
    waits_on: Optional[str] = None           # W-J1: see the presses table
    outcome: Optional[str] = None            # W-J2: see the presses table
    agent: str = ""                          # W-J22: see the presses table


class ReleaseRow(NamedTuple):
    id: int
    tab: str
    username: str
    approved_at: float
    commit: str
    version: str
    tag_name: str
    comment: str
    unsettled: List[str]
    overridden: List[str]
    state: str
    reason: str
    pipeline_url: str
    tagged_at: Optional[float]
    updated_at: float
    given_up_at: Optional[float] = None      # set only by a presser's check that gave the release up


class Recorded(NamedTuple):
    id: int
    stands: bool         # False: a release of the tab was in flight, so this approval was kept as refused


RELEASE_COLUMNS = ("id, tab, username, approved_at, commit_sha, version, tag_name, comment, unsettled, overridden, state, reason, "
                   "pipeline_url, tagged_at, updated_at, given_up_at")
RELEASE_IN_FLIGHT = ("approved", "sending", "tagged", "deploying", "unconfirmed")
REACHED_TAGGED = ("tagged", "deploying", "live", "failed", "not_known")
IN_FLIGHT_REASON = "A release of this tab was still on its way, so this approval was refused."


def _release(row) -> ReleaseRow:
    return ReleaseRow(*row[:8], json.loads(row[8]), json.loads(row[9]), *row[10:])


class Posted(NamedTuple):
    ticket: str
    round: str
    text: str
    at: float


class NoteSend(NamedTuple):
    """W-J17: a note of the same text on the ticket, as note_sends keeps it: its state (sending, sent, held), when, and whether it is the
    asking person's own. W-J20: `riding`, held because it went with a press the board has not answered (press_token): its press settles
    it, never Send again or Discard."""
    state: str
    at: float
    mine: bool
    riding: bool = False


def note_digest(text: str) -> str:
    """What note_sends keeps of a note's text: its sha256, never the text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def once_ticket(ticket: str, username: str) -> str:
    """What note_sends keeps a note under: its ticket's id, or, for the New Ticket box (no ticket yet), that person's box. No id of the
    board is that name (wellformed.usable_id refuses the control character)."""
    return ticket or "\x00new ticket of " + username


# The newest record of a text on a ticket that refuses it: on its way, sent or held inside the minute. A send on its way lasts as long as
# one call of the board (services.BOARD_TIMEOUT_S): one still recorded so after the minute lost its request (this service failed after the
# board answered and could not record it), and refuses nothing more.
NOTE_SEND_FOUND = ("select state, at, username, token from note_sends where ticket = ? and digest = ? and at > ? "
                   "order by at desc, rowid desc limit 1")


def press_token(press_id: int) -> str:
    """W-J20: what note_sends keeps the notes of a held press under, once its request has let them go (they ride the press): its press
    settles them by it. No claim token is this (secrets.token_hex writes no colon)."""
    return "press:%d" % press_id


def _note_send(found, username: str) -> Optional["NoteSend"]:
    if found is None:
        return None
    return NoteSend(found[0], found[1], found[2] == username, found[0] == "held" and found[3].startswith("press:"))


# What Notify the team posted is shown from here until the board has been read again, and kept no longer than this.
POSTED_KEPT_S = 86400
PRESS_COLUMNS = ("id, ticket, round, since, kind, username, pressed_at, commit_sha, answer, state, draft_ids, "
                 "identifier, title, project, summary, project_id, gave_up_at, given_back_at, closing, seen_ids, comment_seen_at, told, read_at, finishes, rest_at, unsent_at, waits_on, outcome, agent")
# Columns the presses table gained after it was first made; a file made before has to get them.
PRESS_HEAD_COLUMNS = ("identifier", "title", "project", "summary", "project_id")
PRESS_SETTLE_COLUMNS = (("gave_up_at", "real"), ("given_back_at", "real"), ("closing", "text not null default ''"),
                         ("seen_ids", "text not null default ''"), ("comment_seen_at", "real"), ("told", "integer not null default 0"),
                         ("read_at", "real"), ("finishes", "text not null default '[]'"), ("rest_at", "real"), ("unsent_at", "real"),
                         ("waits_on", "text"), ("outcome", "text"), ("agent", "text not null default ''"))


def _press(row) -> PressRow:
    """A press row as read (PRESS_COLUMNS). One with no code yet (an earlier version wrote it while this one had the store open: a
    restart that overlaps a shutdown, a rollback) is given the code its sentence carries, here and not in the file: the next open
    writes it (_carry_over). So a row with none is taken by every rule as it was before the code was kept, never as no ending at all."""
    press = PressRow(*row[:10], json.loads(row[10]), *row[11:])
    if press.outcome is None:
        return press._replace(outcome=press_rules.carried_over(press.answer, press.state, press.given_back_at is not None, press.unsent_at is not None))
    return press


# A sentence kept for the page a no-script press goes back to is dropped after this long, read or not.
RESULT_KEPT_S = 600


class Session(NamedTuple):
    username: str
    csrf: str
    host: str
    fingerprint: str


def _ascii_lower(text: str) -> str:
    """Lower case for ASCII letters only, as SQLite's lower() does, so a title and a filter fold the same way."""
    return "".join(char.lower() if char.isascii() else char for char in text)

# The board chat (W-H5): per message who and when, then how it ended and the tokens the API reported; and the project's daily
# ceiling. Never the text of a message, a ticket or an answer: there is no column for it.
CHAT_SCHEMA = """
create table if not exists chat_usage (
    id            integer primary key,
    at            real not null,
    day           text not null,              -- the UTC day it counts against the ceiling, YYYY-MM-DD
    username      text not null,
    ending        text not null default 'open',   -- model.ENDINGS, or 'open' while the answer is coming
    input_tokens  integer not null default 0,
    output_tokens integer not null default 0,
    cache_read    integer not null default 0,
    cache_write   integer not null default 0
);
create index if not exists chat_usage_day on chat_usage (day);
create table if not exists chat_settings (
    id            integer primary key check (id = 1),
    daily_ceiling integer not null
);
"""


class ChatRow(NamedTuple):
    at: float
    username: str
    ending: str
    input_tokens: int
    output_tokens: int
    cache_read: int
    cache_write: int


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class _Connection(sqlite3.Connection):
    """A call's connection (Store._connect). W-J20: its close leaves the `.sqlite3` file whole, as it was when each call's close was
    the file's last connection and SQLite then checkpointed the write-ahead log and removed it. The connection the store now keeps
    open for its revision would leave up to 1,000 pages of finished writes in the `-wal` file alone (a copy of the `.sqlite3` file
    would miss them, and an older file put back beside that `-wal` would have them replayed over it). So a close that finds the log
    not empty checkpoints and empties it, without waiting: when another connection is reading or writing, as much as can be, and the
    next close finishes it (as the last of several to close did before). A stat when the log is empty, which it is after every read."""
    wal = ""

    def close(self) -> None:
        try:
            if self.wal and not self.in_transaction and os.path.getsize(self.wal):
                self.execute("pragma busy_timeout = 0")
                self.execute("pragma wal_checkpoint(truncate)").fetchall()
        except (OSError, sqlite3.Error):
            pass            # no log, or it is in use: nothing is lost (the log is read with the file), and a later close empties it
        super().close()


class Store:
    def __init__(self, path: str):
        self.path = path
        self._nonce, self._watch, self._watched, self._watch_lock = "", None, None, threading.Lock()     # W-J20: revision()
        self.max_failure_rows = MAX_FAILURE_ROWS
        self.max_runs_per_app = MAX_RUNS_PER_APP
        if not os.path.exists(path):
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)
            had_stays = conn.execute("select 1 from sqlite_master where type = 'table' and name = 'stays'").fetchone() is not None
            conn.executescript(STAYS_SCHEMA)
            if "updated" not in {one[1] for one in conn.execute("pragma table_info(stays)")}:
                conn.execute("alter table stays add column updated real")
            if not had_stays:
                conn.executemany("insert or ignore into stays_to_adopt values (?)", [(label,) for label in stay_rules.LABELS])
            have_drafts = {one[1] for one in conn.execute("pragma table_info(drafts)")}
            if "identifier" not in have_drafts:
                conn.execute("alter table drafts add column identifier text not null default ''")
            if "verified" not in have_drafts:
                conn.execute("alter table drafts add column verified integer not null default 1")
            if "given_up_at" not in {one[1] for one in conn.execute("pragma table_info(release_approvals)")}:
                conn.execute("alter table release_approvals add column given_up_at real")
            if "branch_cut" not in {one[1] for one in conn.execute("pragma table_info(ticket_branches)")}:
                conn.execute("alter table ticket_branches add column branch_cut integer not null default 0")
            have = {one[1] for one in conn.execute("pragma table_info(presses)")}
            for name in PRESS_HEAD_COLUMNS:
                if name not in have:
                    conn.execute("alter table presses add column %s text not null default ''" % name)
            for name, kind in PRESS_SETTLE_COLUMNS:
                if name not in have:
                    conn.execute("alter table presses add column %s %s" % (name, kind))
            # A claim belongs to a request. One left by an earlier process may have been sent, and no one is sending it
            # now: it is held for its owner to choose, never released as if it had not gone and never hidden.
            conn.execute("update drafts set claim = '', held = 1 where claim != ''")
            conn.execute("update note_sends set state = 'held' where state = 'sending'")      # W-J17: the same, for the refusal's minute
            conn.execute("delete from draft_claims")          # W-J20: every claim is held now, and no request of before writes an outcome
        self._carry_over()
        self._clean_switches()
        with closing(self._connect()) as conn, conn:
            conn.executescript(CHAT_SCHEMA)

    def _carry_over(self) -> None:
        """W-J2: each press row written before its code was kept gets one, once, from the sentence its answer holds
        (presses.carried_over); nothing else of the row changes, so no settled press is judged again. Run at every open: only rows with no
        code are read, under the write lock, and each is written only while it still has none, so a store already carried over, or one
        another thread is writing (whose rows always carry their code), is left as it is. W-J2 fix 1: a row carried over as `unknown` (by
        a version whose rule knew fewer answers) is carried again by the same rule, and written only when it now has a code; one still
        unknown is read again at each open and never written. No rule writes `unknown`, so no code a rule wrote is touched."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            try:
                rows = conn.execute("select id, answer, state, given_back_at is not null, unsent_at is not null, outcome from presses "
                                    "where outcome is null or outcome = ?", (press_rules.ENDED_UNKNOWN,)).fetchall()
                carried = [(press_rules.carried_over(answer, state, bool(back), bool(unsent)), press_id, had)
                           for press_id, answer, state, back, unsent, had in rows]
                conn.executemany("update presses set outcome = ? where id = ? and outcome is ?",
                                 [one for one in carried if one[0] != one[2]])
                conn.execute("commit")
            except BaseException:
                conn.execute("rollback")
                raise

    def revision(self) -> Tuple[str, int]:
        """W-J20: (a nonce, SQLite's data_version on a connection kept for it): the second moves whenever any other connection, of
        this process or another (an earlier version after a rollback, a person at the file), commits a write to the file, whatever it
        wrote (and when one checkpoints it: a build for nothing, never a miss); the first is new with every Store and with every file
        found at the store's path (a file put in its place under the running service is not the one the kept connection has open: it
        is opened anew, and nothing kept by the old one's number is used), so two files never share a number. Equal twice, nothing was
        written between. A stat and a query on a connection already open: no schema read, no file opened (the poll's memo,
        qa/version_memo.py). The kept connection never writes; what it does to the write-ahead log is undone by _Connection.close."""
        with self._watch_lock:
            found = os.stat(self.path)
            if self._watch is None or self._watched != (found.st_dev, found.st_ino):
                if self._watch is not None:
                    self._watch.close()
                self._watch = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
                self._watched, self._nonce = (found.st_dev, found.st_ino), os.urandom(8).hex()
            return self._nonce, self._watch.execute("pragma data_version").fetchone()[0]

    def memo_inputs(self) -> Tuple[List["PressRow"], Optional[KeptList], bool]:
        """W-J20: what the poll's memo keeps a version by, besides the revision (read before this: a write after it moves the revision, so
        a version kept with these is never used once they could differ): every press row and the runs read (the clock's turns,
        view.clock_turns), and whether a kept list or open read has a body with no time of its own (drawn as of the clock: not kept)."""
        with closing(self._connect()) as conn:
            presses = [_press(row) for row in conn.execute("select %s from presses" % PRESS_COLUMNS).fetchall()]
            runs = conn.execute("select read_at, body, problem, tried_at from board_runs where id = 1").fetchone()
            timeless = any(conn.execute("select 1 from %s where id = 1 and body is not null and read_at is null" % table).fetchone()
                           for table in ("board_list", "open_lanes"))
        return presses, KeptList(*runs) if runs else None, timeless

    def _connect(self) -> sqlite3.Connection:
        # One connection per call: the server is threaded and a connection is not shared.
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None, factory=_Connection)
        conn.execute("pragma journal_mode=wal")
        conn.wal = self.path + "-wal"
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

    def delete_sessions_not_on(self, host: str) -> int:
        """Ends every session made on any other host name than this one; how many were ended."""
        with closing(self._connect()) as conn:
            return conn.execute("delete from sessions where host != ?", (host,)).rowcount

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
            conn.execute("delete from repo_pulls where repo = ?", (app,))
            conn.execute("begin immediate")
            self._drop_runs(conn, "app = ?", (app,))
            conn.execute("delete from harness_asks where app = ?", (app,))
            conn.execute("commit")

    # --- harness runs ---

    @staticmethod
    def _drop_runs(conn: sqlite3.Connection, where: str, args: Tuple) -> None:
        """Deletes the runs the condition picks, and their suites and cases, in the caller's transaction."""
        picked = "(select id from harness_runs where %s)" % where
        conn.execute("delete from harness_cases where run in " + picked, args)
        conn.execute("delete from harness_suites where run in " + picked, args)
        conn.execute("delete from harness_runs where " + where, args)

    def keep_run(self, run: "Run", now: float, deployed: Optional[str] = None) -> int:
        """Keeps a run whole, as one more run: nothing is overwritten. Then the app's oldest runs past the bound go, but never
        the newest run for `deployed`, the commit the app has deployed (None when it is not known): the view shows that one."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            run_id = conn.execute("insert into harness_runs (app, commit_sha, run_url, started, seconds, arrived, passed, failed, skipped) "
                                  "values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                  (run.app, run.commit, run.run_url, run.started, run.seconds, now,
                                   run.count("passed"), run.count("failed"), run.count("skipped"))).lastrowid
            for position, suite in enumerate(run.suites):
                suite_id = conn.execute("insert into harness_suites (run, position, title) values (?, ?, ?)",
                                        (run_id, position, suite.title)).lastrowid
                conn.executemany("insert into harness_cases (run, suite, position, title, result, reason) values (?, ?, ?, ?, ?, ?)",
                                 [(run_id, suite_id, at, case.title, case.result, case.reason) for at, case in enumerate(suite.cases)])
            self._drop_runs(conn, "app = ? and id not in (select id from harness_runs where app = ? order by id desc limit ?) "
                                  "and id is not (select max(id) from harness_runs where app = ? and commit_sha = ?)",
                            (run.app, run.app, self.max_runs_per_app, run.app, deployed))
            conn.execute("commit")
        return run_id

    _RUN_COLUMNS = "id, app, commit_sha, run_url, started, seconds, arrived, passed, failed, skipped"

    def load_runs(self, commit: str = "", suite: str = "", case: str = "", limit: int = 100) -> Tuple[List[RunRow], int]:
        """Runs newest first (by arrival), at most `limit`, and how many match in all.

        `commit` is a full id or the start of one; `suite` and `case` are parts of a title, matched without regard to
        the case of ASCII letters. Together they all hold; a suite and a case given together are one case in one suite."""
        where, args = ["1"], []
        if commit:
            where.append("substr(commit_sha, 1, ?) = ?")
            args += [len(commit), commit.lower()]
        if suite and case:
            where.append("exists (select 1 from harness_cases c join harness_suites s on s.id = c.suite where c.run = r.id "
                         "and instr(lower(s.title), ?) > 0 and instr(lower(c.title), ?) > 0)")
            args += [_ascii_lower(suite), _ascii_lower(case)]
        elif suite:
            where.append("exists (select 1 from harness_suites s where s.run = r.id and instr(lower(s.title), ?) > 0)")
            args.append(_ascii_lower(suite))
        elif case:
            where.append("exists (select 1 from harness_cases c where c.run = r.id and instr(lower(c.title), ?) > 0)")
            args.append(_ascii_lower(case))
        condition = " and ".join(where)
        with closing(self._connect()) as conn:
            total = conn.execute("select count(*) from harness_runs r where " + condition, args).fetchone()[0]
            rows = conn.execute("select %s from harness_runs r where %s order by id desc limit ?" % (self._RUN_COLUMNS, condition),
                                args + [limit]).fetchall()
        return [RunRow(*row) for row in rows], total

    def load_run(self, run_id: int) -> Optional[RunDetail]:
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from harness_runs where id = ?" % self._RUN_COLUMNS, (run_id,)).fetchone()
            return self._detail(conn, row) if row else None

    def latest_run(self, app: str, commit: str) -> Optional[RunDetail]:
        """The run for this app and exactly this commit that arrived last; None when there is none."""
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from harness_runs where app = ? and commit_sha = ? order by id desc limit 1"
                               % self._RUN_COLUMNS, (app, commit)).fetchone()
            return self._detail(conn, row) if row else None

    @staticmethod
    def _detail(conn: sqlite3.Connection, row) -> RunDetail:
        run = RunRow(*row)
        suites = conn.execute("select id, title from harness_suites where run = ? order by position", (run.id,)).fetchall()
        cases = conn.execute("select suite, title, result, reason from harness_cases where run = ? order by position, id", (run.id,)).fetchall()
        by_suite: Dict[int, List[Case]] = {}
        for suite_id, title, result, reason in cases:
            by_suite.setdefault(suite_id, []).append(Case(title, result, reason))
        return RunDetail(run, [Suite(title, tuple(by_suite.get(suite_id, ()))) for suite_id, title in suites])

    def count_run_children(self) -> Tuple[int, int]:
        """(suites, cases) held in all: a check that a dropped run leaves none behind."""
        with closing(self._connect()) as conn:
            return (conn.execute("select count(*) from harness_suites").fetchone()[0],
                    conn.execute("select count(*) from harness_cases").fetchone()[0])

    def claim_ask(self, app: str, now: float, within: float) -> Optional[float]:
        """Takes the right to call the webhook for this app now. None when it is taken; else when it was last called, within
        `within` seconds, so the caller says so and sends nothing."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            row = conn.execute("select at from harness_asks where app = ?", (app,)).fetchone()
            if row is not None and now - row[0] < within:
                conn.execute("commit")
                return row[0]
            conn.execute("insert or replace into harness_asks (app, at) values (?, ?)", (app, now))
            conn.execute("commit")
        return None

    def release_ask(self, app: str, at: float) -> None:
        """The call did not go: the claim made at `at` is given back, so it can be tried again at once."""
        with closing(self._connect()) as conn:
            conn.execute("delete from harness_asks where app = ? and at = ?", (app, at))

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

    # --- feature switches (qa/switches.py is the list; a feature asks switches.is_on) ---

    def _clean_switches(self) -> None:
        """At open: a stored switch whose name is no longer on the list is deleted, and its name said once in the log."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            declared = set(switches.names())
            gone = sorted(name for (name,) in conn.execute("select name from feature_switches") if name not in declared)
            conn.executemany("delete from feature_switches where name = ?", [(name,) for name in gone])
            conn.execute("commit")
        if gone:
            logging.getLogger("qa").info("%s: feature switches no longer on the list were removed: %s",
                                         os.path.basename(self.path), ", ".join(ascii(name) for name in gone))

    def switch_on(self, name: str) -> bool:
        """The stored state of one switch, read now; off when none is stored. switches.is_on is the call a feature makes."""
        with closing(self._connect()) as conn:
            row = conn.execute("select state from feature_switches where name = ?", (name,)).fetchone()
        return bool(row and row[0])

    def switch_states(self) -> Dict[str, bool]:
        with closing(self._connect()) as conn:
            return {name: bool(state) for name, state in conn.execute("select name, state from feature_switches")}

    def set_switch(self, name: str, on: bool, change: Optional[Tuple[float, str, str]] = None) -> bool:
        """Sets one switch; with `change` (when, who, what), records it in the same transaction. False, and nothing
        written, when it already had that state."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            row = conn.execute("select state from feature_switches where name = ?", (name,)).fetchone()
            if bool(row and row[0]) == on:
                conn.execute("commit")
                return False
            conn.execute("insert or replace into feature_switches (name, state) values (?, ?)", (name, int(on)))
            if change is not None:
                conn.execute("insert into settings_changes (at, username, what, secret) values (?, ?, ?, null)", change)
            conn.execute("commit")
        return True

    # --- the last list read from the board ---

    def load_list(self) -> Optional[KeptList]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at from board_list where id = 1").fetchone()
        return KeptList(*row) if row else None

    def save_list(self, read_at: float, body: str) -> None:
        """A good read: replaces the list and forgets any earlier failure."""
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into board_list values (1, ?, ?, '', ?)", (read_at, body, read_at))

    def load_comment_reads(self) -> Dict[str, "Kept"]:
        """Each listed ticket's comments as last read (qa/comment_reads.py)."""
        from .comment_reads import Kept
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, updated_at, read_at, newest, body, problem from ticket_comments").fetchall()
        return {row[0]: Kept(*row[1:]) for row in rows}

    def keep_comment_reads(self, reads: Mapping[str, "Kept"], listed) -> None:
        """Keeps these reads and drops every ticket that is not `listed` (it left the lists: it is read again when it returns)."""
        with closing(self._connect()) as conn, conn:
            conn.execute("delete from ticket_comments where ticket not in (%s)" % ",".join("?" * len(listed)), tuple(listed))
            conn.executemany("insert or replace into ticket_comments values (?, ?, ?, ?, ?, ?)",
                             [(ticket, one.updated_at, one.read_at, one.newest, one.body, one.problem) for ticket, one in reads.items()])

    def save_problem(self, tried_at: float, problem: str) -> None:
        """A failed read: the list kept stays as it was, and the failure is kept beside it."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into board_list (id) values (1)")
            conn.execute("update board_list set problem = ?, tried_at = ? where id = 1", (problem, tried_at))
            conn.execute("commit")

    # --- the open tickets and the goals, for the lanes (W-J4) ---

    def load_open(self) -> Optional[KeptList]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at from open_lanes where id = 1").fetchone()
        return KeptList(*row) if row else None

    def save_open(self, read_at: float, body: str, unheld: Sequence[str] = (), cut_from: Optional[Mapping[str, Any]] = None) -> None:
        """A good read: replaces what was kept and forgets any earlier failure. `unheld` (W-J17): the ids of its tickets whose row said
        nobody holds them, kept beside the body; `cut_from` (W-J7): ticket id -> the planning ticket its description names (lanes.cut_from),
        beside it too."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or replace into open_lanes values (1, ?, ?, '', ?)", (read_at, body, read_at))
            conn.execute("delete from open_tickets")          # W-J22: never left for the version before to draw (see open_lanes)
            conn.execute("insert or replace into open_unheld values (1, ?, ?)", (read_at, json.dumps(sorted(unheld))))
            conn.execute("insert or replace into open_cut_from values (1, ?, ?)", (read_at, json.dumps(dict(cut_from or {}), sort_keys=True)))
            conn.execute("commit")

    def load_cut_from(self) -> Dict[str, str]:
        """W-J7: ticket id -> the identifier of the planning ticket it was cut from, for the kept open tickets, as kept with the list now kept
        (none for a list kept by another version). Refused at the read: an id that may not be used, an identifier not in a ticket name's
        shape (wellformed.ticket_name); at most lanes.OPEN_LIMIT, as many as a read keeps tickets."""
        from . import lanes                 # what a kept ticket's id may be, and how many a read keeps
        with closing(self._connect()) as conn:
            row = conn.execute("select pairs from open_cut_from where id = 1 and read_at = (select read_at from open_lanes where id = 1)").fetchone()
        try:
            pairs = json.loads(row[0]) if row else {}
        except ValueError:
            return {}
        if not isinstance(pairs, dict):
            return {}
        good = sorted((key, value) for key, value in pairs.items()
                      if isinstance(key, str) and len(key) <= lanes.ID_MAX and usable_id(key) and isinstance(value, str) and ticket_name(value) == value)
        return dict(good[:lanes.OPEN_LIMIT])

    def load_unheld(self) -> FrozenSet[str]:
        """W-J17: the ids of the kept open tickets whose row said nobody holds them. None for a list kept by another version of the
        service (it keeps the list alone, so the two are not of one read): every ticket of it is then taken as held."""
        with closing(self._connect()) as conn:
            row = conn.execute("select ids from open_unheld where id = 1 and read_at = (select read_at from open_lanes where id = 1)").fetchone()
        return frozenset(json.loads(row[0])) if row else frozenset()

    def save_open_problem(self, tried_at: float, problem: str, body: Optional[str] = None) -> None:
        """A failed read of the list: the failure is kept beside what was kept, which stays as it was. `body`: what was kept with the
        parts of it that were read all the same (the goals), in its place; when it was read (`read_at`) stays the list's."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into open_lanes (id) values (1)")
            conn.execute("update open_lanes set problem = ?, tried_at = ?, body = coalesce(?, body) where id = 1", (problem, tried_at, body))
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

    # --- the board's runs (read only while a pressed ticket has a section) ---

    def load_board_runs(self) -> Optional[KeptList]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at from board_runs where id = 1").fetchone()
        return KeptList(*row) if row else None

    def save_board_runs(self, read_at: float, body: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into board_runs values (1, ?, ?, '', ?)", (read_at, body, read_at))

    def save_board_runs_problem(self, tried_at: float, problem: str) -> None:
        """A failed read: the runs kept stay as they were, and the failure is kept beside them."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into board_runs (id) values (1)")
            conn.execute("update board_runs set problem = ?, tried_at = ? where id = 1", (problem, tried_at))
            conn.execute("commit")

    # --- the Archive (W-H11) ---

    def load_archive(self) -> Optional["ArchiveList"]:
        with closing(self._connect()) as conn:
            row = conn.execute("select read_at, body, problem, tried_at, asked_at from archive_list where id = 1").fetchone()
        return ArchiveList(*row) if row else None

    def save_archive(self, read_at: float, body: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into archive_list (id) values (1)")
            # A read begun at or after an ask answers it: the ask is cleared, so it is not read again for it.
            conn.execute("update archive_list set read_at = ?, body = ?, problem = '', tried_at = ?, "
                         "asked_at = case when asked_at <= ? then null else asked_at end where id = 1", (read_at, body, read_at, read_at))
            conn.execute("commit")

    def save_archive_problem(self, tried_at: float, problem: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into archive_list (id) values (1)")
            conn.execute("update archive_list set problem = ?, tried_at = ? where id = 1", (problem, tried_at))
            conn.execute("commit")

    def ask_archive(self, at: float) -> None:
        """A read of the list is wanted whatever its age (a note was sent from it)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into archive_list (id) values (1)")
            conn.execute("update archive_list set asked_at = ? where id = 1", (at,))
            conn.execute("commit")

    def archive_rundowns(self) -> Dict[str, "ArchiveRundown"]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, asked_at, updated_at, read_at, text, problem, tried_at from archive_rundowns").fetchall()
        return {row[0]: ArchiveRundown(*row) for row in rows}

    def ask_rundown(self, ticket: str, at: float) -> None:
        with closing(self._connect()) as conn:
            conn.execute("insert or ignore into archive_rundowns (ticket) values (?)", (ticket,))
            conn.execute("update archive_rundowns set asked_at = ? where ticket = ?", (at, ticket))

    def wanted_rundowns(self) -> List["ArchiveRundown"]:
        """The rundowns asked for since their last try, oldest ask first."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, asked_at, updated_at, read_at, text, problem, tried_at from archive_rundowns "
                                "where asked_at is not null and (tried_at is null or asked_at > tried_at) order by asked_at").fetchall()
        return [ArchiveRundown(*row) for row in rows]

    def keep_rundown(self, ticket: str, tried_at: float, updated_at: str, text: Optional[str], problem: str) -> None:
        """A read of a rundown: its text and the updatedAt it was read for, or why it failed (the text read before is kept)."""
        with closing(self._connect()) as conn:
            if text is None:
                conn.execute("update archive_rundowns set problem = ?, tried_at = ? where ticket = ?", (problem, tried_at, ticket))
            else:
                conn.execute("update archive_rundowns set updated_at = ?, read_at = ?, text = ?, problem = '', tried_at = ? where ticket = ?",
                             (updated_at, tried_at, text, tried_at, ticket))

    # --- W-J12: what an Open to answer ticket asks him ---

    def claim_team_read(self, ticket: str, at: float, within: float) -> bool:
        """Claims the right to read this ticket's comments: True when no read of them was begun in the last `within` seconds (and notes
        this one), False when one was, so that however many ask, the board is read once in that time."""
        with closing(self._connect()) as conn:
            conn.execute("insert or ignore into team_reads (ticket) values (?)", (ticket,))
            return conn.execute("update team_reads set claimed_at = ? where ticket = ? and (claimed_at is null or claimed_at <= ? "
                                "or claimed_at > ?)", (at, ticket, at - within, at + within)).rowcount > 0

    def keep_team_read(self, ticket: str, tried_at: float, text: Optional[str], author: str, written_at: Optional[float], problem: str) -> None:
        """A read just ended: what it found (text '' for no agent's comment), or why it failed (what was read before is kept)."""
        with closing(self._connect()) as conn:
            if text is None:
                conn.execute("update team_reads set tried_at = ?, problem = ? where ticket = ?", (tried_at, problem or "it failed", ticket))
            else:
                conn.execute("update team_reads set tried_at = ?, text = ?, author = ?, written_at = ?, problem = '' where ticket = ?",
                             (tried_at, text, author, written_at, ticket))

    def keep_team_reads_of(self, tickets: Collection[str]) -> None:
        """Drops what is kept of every ticket but these (the tickets asking him now): the table holds no more than ask at one time."""
        with closing(self._connect()) as conn:
            gone = [(row[0],) for row in conn.execute("select ticket from team_reads").fetchall() if row[0] not in tickets]
            conn.executemany("delete from team_reads where ticket = ?", gone)

    def team_reads(self) -> Dict[str, TeamRead]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, claimed_at, tried_at, text, author, written_at, problem from team_reads").fetchall()
        return {row[0]: TeamRead(*row) for row in rows}

    def record_archive_sent(self, ticket: str, closed: str, username: str, at: float) -> None:
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into archive_sent values (?, ?, ?, ?)", (ticket, closed, username, at))

    def archive_sent(self) -> Dict[Tuple[str, str], Tuple[str, float]]:
        """(ticket, closing) -> (who, when) of the latest note sent from the Archive on that closing of the ticket."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, closed, username, at from archive_sent").fetchall()
        return {(ticket, closed): (username, at) for ticket, closed, username, at in rows}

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

    def keep_pulls(self, repo: str, now: float, body: Optional[str], problem: str) -> None:
        """A read of a repo's pull requests. A good one replaces the list; a failure leaves the last good list as it was."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into repo_pulls (repo) values (?)", (repo,))
            if body is not None:
                conn.execute("update repo_pulls set body = ?, read_at = ?, problem = '', tried_at = ? where repo = ?", (body, now, now, repo))
            else:
                conn.execute("update repo_pulls set problem = ?, tried_at = ? where repo = ?", (problem, now, repo))
            conn.execute("commit")

    def load_pulls(self) -> Dict[str, PullsRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select repo, body, read_at, problem, tried_at from repo_pulls").fetchall()
        return {repo: PullsRow(body, read_at, problem, tried) for repo, body, read_at, problem, tried in rows}

    def forget_pulls(self, repos: Sequence[str]) -> None:
        """Drops the kept pull requests of these repos: what was read from one git project is not another's."""
        with closing(self._connect()) as conn:
            for repo in repos:
                conn.execute("delete from repo_pulls where repo = ?", (repo,))

    def keep_branch(self, ticket: str, now: float, branch: Optional[str], problem: str, cut: bool = False) -> None:
        """A read of the branch the board holds for a ticket (None: it did not answer; the last one stays)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into ticket_branches (ticket) values (?)", (ticket,))
            if branch is not None:
                conn.execute("update ticket_branches set branch = ?, branch_cut = ?, read_at = ?, problem = '', tried_at = ? where ticket = ?",
                             (branch, int(cut), now, now, ticket))
            else:
                conn.execute("update ticket_branches set problem = ?, tried_at = ? where ticket = ?", (problem, now, ticket))
            conn.execute("commit")

    def load_branches(self) -> Dict[str, BranchRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, branch, branch_cut, read_at, problem, tried_at from ticket_branches").fetchall()
        return {ticket: BranchRow(branch, bool(cut), read_at, problem, tried) for ticket, branch, cut, read_at, problem, tried in rows}

    def drop_branches_except(self, tickets: Sequence[str]) -> None:
        """Forgets the branch of every ticket that is not one of these: a ticket that left the lists keeps nothing."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            keep = set(tickets)
            for (ticket,) in conn.execute("select ticket from ticket_branches").fetchall():
                if ticket not in keep:
                    conn.execute("delete from ticket_branches where ticket = ?", (ticket,))
            conn.execute("commit")

    # --- drafts: each belongs to the signed-in user who wrote it ---

    def save_draft(self, username: str, ticket: str, round_: str, body: str, now: float, identifier: str = "",
                   verified: bool = True) -> int:
        """Keeps a draft, and returns its id. The same words already kept for this person, ticket and round (unsent, not held back, not
        being sent) are that draft: a second Save, a repeated post or a forged one never makes a second (W-H7 fix 3)."""
        return self.keep_draft(username, ticket, round_, body, now, identifier, verified)[0]

    def keep_draft(self, username: str, ticket: str, round_: str, body: str, now: float, identifier: str = "",
                   verified: bool = True) -> Tuple[int, bool]:
        """save_draft, and whether this call made the draft (False: the same words were kept already)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            same = conn.execute("select id from drafts where username = ? and ticket = ? and round = ? and body = ? and held = 0 and claim = ''",
                                (username, ticket, round_, body)).fetchone()
            found = same[0] if same else conn.execute(
                "insert into drafts (username, ticket, round, body, created, identifier, verified) values (?, ?, ?, ?, ?, ?, ?)",
                (username, ticket, round_, body, now, identifier, int(verified))).lastrowid
            conn.execute("commit")
            return found, same is None

    def count_unverified(self, username: str) -> int:
        """How many of the user's drafts are for tickets no list held and the board has not confirmed."""
        with closing(self._connect()) as conn:
            return conn.execute("select count(*) from drafts where username = ? and verified = 0", (username,)).fetchone()[0]

    def confirm_ticket(self, username: str, ticket: str, identifier: str) -> None:
        """The board returned this ticket and it is this project's: the user's drafts for it carry the board's identifier."""
        with closing(self._connect()) as conn:
            conn.execute("update drafts set identifier = ?, verified = 1 where username = ? and ticket = ?", (identifier, username, ticket))

    def drafts_of(self, username: str) -> List[Draft]:
        """The user's drafts that no request is sending, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select id, username, ticket, round, body, created, held, identifier, verified from drafts where username = ? and claim = '' "
                                "order by created, id", (username,)).fetchall()
        return [Draft(*row[:6], bool(row[6]), row[7], bool(row[8])) for row in rows]

    def drafts_for(self, username: str, ticket: str, round_: str) -> List[Draft]:
        return [one for one in self.drafts_of(username) if (one.ticket, one.round) == (ticket, round_)]

    def update_draft(self, username: str, draft_id: int, body: str) -> bool:
        return self.change_draft(username, draft_id, body) == self.DRAFT_DONE

    def delete_draft(self, username: str, draft_id: int) -> bool:
        return self.delete_drafts(username, [draft_id]) > 0

    def delete_drafts(self, username: str, ids: Sequence[int]) -> int:
        """Exactly these drafts, only the user's own, and none a request is sending (W-J11: its claim stands until the board answers). How
        many went."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            gone = sum(conn.execute("delete from drafts where id = ? and username = ? and claim = ''", (one, username)).rowcount for one in ids)
            conn.execute("commit")
        return gone

    # What a change or a delete of one draft came to (W-J11): done; not done because a request is sending it now (Notify the team or a
    # press, from another tab); or no draft of the user's has that number.
    DRAFT_DONE, DRAFT_SENDING, DRAFT_ABSENT = "done", "sending", "absent"

    def _one_draft(self, username: str, draft_id: int, statement: str, values: Tuple) -> str:
        """`statement` on the user's draft when no request is sending it, and which of the three it came to, told in the same transaction."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            done = conn.execute(statement + " where id = ? and username = ? and claim = ''", values + (draft_id, username)).rowcount
            claimed = None if done else conn.execute("select claim from drafts where id = ? and username = ?", (draft_id, username)).fetchone()
            conn.execute("commit")
        return self.DRAFT_DONE if done else self.DRAFT_SENDING if claimed is not None else self.DRAFT_ABSENT

    def drop_draft(self, username: str, draft_id: int) -> str:
        return self._one_draft(username, draft_id, "delete from drafts", ())

    def change_draft(self, username: str, draft_id: int, body: str) -> str:
        return self._one_draft(username, draft_id, "update drafts set body = ?", (body,))

    def claim_drafts(self, username: str, ticket: str, round_: str, token: str, include_held: bool = False) -> List[Draft]:
        """The user's drafts of one section, marked as being sent by `token`, in one transaction: a second request finds
        none to send. Drafts that may already have been sent are left alone unless `include_held`. (A send claims by claim_notes, which
        also records the claim's time, W-J20.)"""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            rows = conn.execute("select id, username, ticket, round, body, created from drafts where username = ? and ticket = ? and round = ? "
                                "and claim = '' and (held = 0 or ?) order by created, id", (username, ticket, round_, int(include_held))).fetchall()
            for row in rows:
                conn.execute("update drafts set claim = ?, held = 0 where id = ?", (token, row[0]))
            conn.execute("commit")
        return [Draft(*row) for row in rows]

    @staticmethod
    def _late_ids(conn: sqlite3.Connection, token: str) -> List[int]:
        """W-J20: the drafts a claim took when it was held as no longer sent (hold_stale_claims) before its outcome came; [] otherwise.
        Its outcome, written late, is theirs still: only while they are held and no other request has claimed them."""
        row = conn.execute("select ids from draft_claims where token = ? and held_at is not null", (token,)).fetchone()
        return [int(one) for one in json.loads(row[0])] if row else []

    def _late(self, conn: sqlite3.Connection, token: str, statement: str) -> int:
        """`statement` (on drafts, ending in a where clause) on the drafts of a claim held before its outcome came, then the claim's time
        is forgotten: its outcome is written. How many drafts it touched."""
        count = sum(conn.execute(statement + " and id = ? and held = 1 and claim = ''", (one,)).rowcount for one in self._late_ids(conn, token))
        conn.execute("delete from draft_claims where token = ?", (token,))
        return count

    def hold_stale_claims(self, now: float, older_than: float) -> int:
        """W-J20: the claims made `older_than` or more before `now` whose outcome was never written (the store write failed after the board
        answered, or did not): no request is sending them any more, so their drafts are held, may have been sent, as the open holds every
        claim (Send again, Discard), and their texts held for the once rule. A read when there is none: called at each draw. How many."""
        with closing(self._connect()) as conn:
            if conn.execute("select 1 from draft_claims where held_at is null and at <= ? limit 1", (now - older_than,)).fetchone() is None:
                return 0
            conn.execute("begin immediate")
            try:
                tokens = [row[0] for row in conn.execute("select token from draft_claims where held_at is null and at <= ?",
                                                         (now - older_than,)).fetchall()]
                for token in tokens:
                    conn.execute("update drafts set claim = '', held = 1 where claim = ?", (token,))
                    conn.execute("update note_sends set state = 'held' where token = ? and state = 'sending'", (token,))
                    conn.execute("update draft_claims set held_at = ? where token = ?", (now, token))
                conn.execute("delete from draft_claims where held_at is not null and held_at <= ?", (now - POSTED_KEPT_S,))
                conn.execute("commit")
            except BaseException:
                conn.execute("rollback")
                raise
        return len(tokens)

    def claim_notes(self, username: str, ticket: str, round_: str, token: str, *, typed: str, typed_draft: Optional[int], now: float,
                    within: float, include_held: bool = False, also: Sequence[str] = ()) -> Tuple[List[Draft], Optional[NoteSend]]:
        """W-J17: Notify the team's claim (claim_drafts), deciding in the same transaction whether the note typed with it goes. `typed`:
        the text typed in the box as it is posted ("" for none). When a note of that text on this ticket is being sent now, or was sent
        or is held as may have been sent less than `within` ago, by anyone, that note is returned, the draft this request made of it
        (`typed_draft`) is deleted when nothing has claimed it since (the same words are on the ticket, on their way, or held), and no
        draft of those words is claimed: his other drafts of the section are, and go without it. Else the drafts are claimed and each text is recorded as being sent under `token` at `now`, so a second request
        finds it; a held draft claimed again replaces its own held record. Records past `within` are pruned here. With no ticket (the New
        Ticket box) the rule is per person (once_ticket). `also` (W-J22, Send back to the team): the other rounds whose unsent drafts of
        this ticket go too, but those riding a press the board has not answered (they are that press's until it settles)."""
        where = once_ticket(ticket, username)
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            try:
                conn.execute("delete from note_sends where at <= ?", (now - within,))
                found = conn.execute(NOTE_SEND_FOUND, (where, note_digest(typed), now - within)).fetchone() if typed else None
                if found is not None and typed_draft is not None:
                    conn.execute("delete from drafts where id = ? and username = ? and claim = '' and held = 0", (typed_draft, username))
                rows = conn.execute("select id, username, ticket, round, body, created, held from drafts where username = ? and ticket = ? "
                                    "and round = ? and claim = '' and (held = 0 or ?) order by created, id",
                                    (username, ticket, round_, int(include_held))).fetchall()
                if also:
                    riding = {int(one) for row in conn.execute("select draft_ids from presses where username = ? and state in "
                                                               "('unconfirmed', 'inflight')", (username,)) for one in json.loads(row[0])}
                    others = conn.execute("select id, username, ticket, round, body, created, held from drafts where username = ? and "
                                          "ticket = ? and round in (%s) and round != ? and claim = '' and held = 0 order by created, id"
                                          % ", ".join("?" * len(also)), (username, ticket, *also, round_)).fetchall()
                    rows = sorted(rows + [row for row in others if row[0] not in riding], key=lambda row: (row[5], row[0]))
                rows = [row for row in rows if found is None or row[4] != typed]
                for row in rows:
                    conn.execute("update drafts set claim = ?, held = 0 where id = ?", (token, row[0]))
                if rows:
                    conn.execute("insert into draft_claims (token, at, ids) values (?, ?, ?)", (token, now, json.dumps([row[0] for row in rows])))
                for digest in dict.fromkeys(note_digest(row[4]) for row in rows):
                    if any(row[6] for row in rows if note_digest(row[4]) == digest):
                        conn.execute("delete from note_sends where ticket = ? and digest = ? and username = ? and state = 'held'",
                                     (where, digest, username))
                    conn.execute("insert into note_sends values (?, ?, ?, ?, 'sending', ?)", (where, digest, username, token, now))
                conn.execute("commit")
            except BaseException:
                conn.execute("rollback")
                raise
        return [Draft(*row[:6]) for row in rows], _note_send(found, username)

    def note_send(self, ticket: str, text: str, now: float, within: float, username: str) -> Optional[NoteSend]:
        """The newest note of this text on the ticket being sent now, or sent or held less than `within` ago (claim_notes' rule, read
        only: what it says decides nothing that is sent); None when there is none."""
        with closing(self._connect()) as conn:
            found = conn.execute(NOTE_SEND_FOUND, (once_ticket(ticket, username), note_digest(text), now - within)).fetchone()
        return _note_send(found, username)

    def release_claim(self, token: str) -> None:
        """The board refused: the drafts are the user's again, as they were, and their texts are no longer being sent (W-J17)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("update drafts set claim = '' where claim = ?", (token,))
            self._late(conn, token, "update drafts set held = 0 where 1")
            conn.execute("delete from note_sends where token = ?", (token,))
            conn.execute("commit")

    def delete_claimed(self, token: str, at: Optional[float] = None) -> int:
        """The board took them: these drafts, and no others, are gone, and their texts are recorded as sent, at `at` when given (W-J17)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            gone = conn.execute("delete from drafts where claim = ?", (token,)).rowcount
            gone += self._late(conn, token, "delete from drafts where 1")
            conn.execute("update note_sends set state = 'sent', at = coalesce(?, at) where token = ?", (at, token))
            conn.execute("commit")
        return gone

    def ride_claim(self, token: str, press_id: int, at: float) -> None:
        """W-J20: a press the board has not answered (held): the drafts it carried are no longer claimed by the request, they ride the
        press (its draft_ids, riding_draft_ids), and their texts are recorded as held under the press (press_token), from `at`, until the
        press settles them (settle_press_notes)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("update drafts set claim = '' where claim = ?", (token,))
            self._late(conn, token, "update drafts set held = 0 where 1")
            conn.execute("update note_sends set state = 'held', token = ?, at = ? where token = ? and state in ('sending', 'held')",
                         (press_token(press_id), at, token))
            conn.execute("commit")

    def settle_press_notes(self, press_id: int, at: float, sent: Sequence[str] = (), held: Sequence[str] = ()) -> None:
        """W-J20: a held press settled. Of the texts that rode it: those `sent` (its comment is on the ticket with their words) are
        recorded as sent at `at`; those `held` (it landed and whether its comment is there could not be told: his to Send again or
        Discard) as held, no longer riding; every other is no longer recorded (it did not land: his drafts again)."""
        token = press_token(press_id)
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.executemany("update note_sends set state = 'sent', at = ?, token = ? where token = ? and digest = ?",
                             [(at, "sent-" + token, token, note_digest(text)) for text in dict.fromkeys(sent)])
            conn.executemany("update note_sends set token = ? where token = ? and digest = ?",
                             [("held-" + token, token, note_digest(text)) for text in dict.fromkeys(held)])
            conn.execute("delete from note_sends where token = ?", (token,))
            conn.execute("commit")

    def hold_drafts(self, username: str, ids: Sequence[int]) -> None:
        """Exactly these drafts of the user's may have been sent, and it cannot be told: they stay, held back from a blind resend."""
        with closing(self._connect()) as conn:
            conn.executemany("update drafts set held = 1 where id = ? and username = ? and claim = ''", [(one, username) for one in ids])

    def hold_claim(self, token: str, at: Optional[float] = None) -> None:
        """No answer came, so they may have been sent: they stay, held back from a blind resend, and their texts are recorded as held,
        at `at` when given (W-J17). A text already recorded as sent stays sent: its drafts are gone, and nothing is held to send again."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("update drafts set claim = '', held = 1 where claim = ?", (token,))
            self._late(conn, token, "update drafts set held = 1 where 1")
            conn.execute("update note_sends set state = 'held', at = coalesce(?, at) where token = ? and state = 'sending'", (at, token))
            conn.execute("commit")

    def delete_all_drafts_of(self, username: str) -> int:
        """Every draft of a user who was removed: unsent, held, and any a request was sending."""
        with closing(self._connect()) as conn:
            return conn.execute("delete from drafts where username = ?", (username,)).rowcount

    def discard_held(self, username: str, ticket: str, round_: str) -> int:
        """His held drafts of the section are gone, and so is the held record of each text (W-J17): typed again, it is not said to be
        held."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            where = "where username = ? and ticket = ? and round = ? and held = 1 and claim = ''"
            bodies = [row[0] for row in conn.execute("select body from drafts " + where, (username, ticket, round_)).fetchall()]
            gone = conn.execute("delete from drafts " + where, (username, ticket, round_)).rowcount
            conn.executemany("delete from note_sends where ticket = ? and digest = ? and username = ? and state = 'held'",
                             [(once_ticket(ticket, username), note_digest(body), username) for body in dict.fromkeys(bodies)])
            conn.execute("commit")
        return gone

    # --- what Notify the team posted ---

    def add_posted(self, ticket: str, round_: str, text: str, now: float) -> None:
        with closing(self._connect()) as conn:
            conn.execute("delete from posted_notes where at <= ?", (now - POSTED_KEPT_S,))
            conn.execute("insert into posted_notes values (?, ?, ?, ?)", (ticket, round_, text, now))

    def posted_all(self) -> List[Posted]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select ticket, round, text, at from posted_notes order by at").fetchall()
        return [Posted(*row) for row in rows]

    # --- the press record ---

    def record_press(self, *, ticket: str, round: str, since: float, kind: str, username: str, now: float, commit: str,
                     draft_ids: Sequence[int] = (), identifier: str = "", title: str = "", project: str = "",
                     summary: str = "", project_id: str = "", comment_end: str = "", seen_ids: str = "",
                     waits_on: Optional[Sequence[str]] = None, agent: str = "") -> Optional[int]:
        """Records a press before it is sent, in flight, which is what stops a second one. None when this ticket's round
        has a press in flight or standing: the unique index decides, whatever `since` says."""
        with closing(self._connect()) as conn:
            try:
                return conn.execute("insert into presses (ticket, round, since, kind, username, pressed_at, commit_sha, draft_ids, "
                                    "identifier, title, project, summary, project_id, closing, seen_ids, waits_on, outcome, agent) "
                                    "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (ticket, round, since, kind, username, now, commit, json.dumps(list(draft_ids)),
                                     identifier, title, project, summary, project_id, comment_end, seen_ids,
                                     None if waits_on is None else json.dumps(list(waits_on)), press_rules.ENDED_PENDING, agent)).lastrowid
            except sqlite3.IntegrityError:
                return None

    def take_back_press(self, press_id: int) -> None:
        """A press that did not happen: the record goes, so it can be pressed again."""
        with closing(self._connect()) as conn:
            conn.execute("delete from presses where id = ?", (press_id,))

    def finish_press(self, press_id: int, answer: str, outcome: str) -> None:
        """The board took it, and said this (or the press's own re-read found it landed): `outcome` says which (presses.OUTCOMES)."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set state = 'done', answer = ?, outcome = ? where id = ?",
                         (answer, press_rules.outcome(outcome), press_id))

    def mark_unconfirmed(self, press_id: int, gave_up_at: Optional[float] = None, answer: str = "") -> None:
        """The board did not say whether it landed: held. `gave_up_at` is when the service stopped waiting for the update,
        and `answer` what is known (a status or "no answer after N s", and which call), never anything the board wrote."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set state = 'unconfirmed', gave_up_at = ?, answer = ?, outcome = ? where id = ?",
                         (gave_up_at, answer, press_rules.ENDED_HELD, press_id))

    def finish_held(self, press_id: int, answer: str, outcome: str) -> bool:
        """A held (or crash-left) press that a read found landed: done, `outcome` saying by what sign. False when it was no longer held,
        so a read that was slower than another's changes nothing."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set state = 'done', answer = ?, outcome = ? where id = ? and state in ('inflight', 'unconfirmed')",
                                (answer, press_rules.outcome(outcome), press_id)).rowcount > 0

    def give_back_press(self, press_id: int, at: float) -> bool:
        """A held press that never landed: the button comes back. The row stays as history (it is not counted as pressed, and a
        new press can be recorded), so that a press that lands late is still known by the next press. False when it was no
        longer held."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set state = 'superseded', given_back_at = ?, outcome = ? where id = ? "
                                "and state in ('inflight', 'unconfirmed')", (at, press_rules.ENDED_GIVEN_BACK, press_id)).rowcount > 0

    def unsent_press(self, press_id: int, at: float, answer: str, outcome: str) -> bool:
        """A held press whose ticket lost the round's label without the press's comment (W-H15). The row is kept as history the way a given-back
        one is (`given_back_at`, so a comment that turns up late still settles it as done), marked `unsent_at`; the drafts it carried are
        the user's again. `outcome`: whether the read had the ticket in hand. False when it was no longer held."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set state = 'superseded', given_back_at = ?, unsent_at = ?, answer = ?, outcome = ? where id = ? "
                                "and state in ('inflight', 'unconfirmed')", (at, at, answer, press_rules.outcome(outcome), press_id)).rowcount > 0

    def landed_unsent(self, press_id: int, at: float, answer: str) -> bool:
        """W-H16: a held press whose update the board applied (a read with the ticket in hand found it standing as the press sets it) and
        whose comment did not reach the ticket. It landed: `done`, marked `unsent_at` (and `given_back_at`, so the watch for its comment
        runs from there as for any W-H15 record); the drafts it carried are the user's again. False when it was no longer held."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set state = 'done', given_back_at = ?, unsent_at = ?, answer = ?, outcome = ? where id = ? "
                                "and state in ('inflight', 'unconfirmed')",
                                (at, at, answer, press_rules.ENDED_LANDED_WITHOUT_COMMENT, press_id)).rowcount > 0

    def upgrade_landed(self, press_id: int, answer: str) -> bool:
        """W-H16: a press recorded as one whose comment did not reach the ticket, found by a later read standing as it sets it: it landed,
        and stands as done with the remark kept. Never the other way. False when it is no longer such a record, or another press now
        stands for its round."""
        with closing(self._connect()) as conn:
            try:
                return conn.execute("update presses set state = 'done', answer = ?, outcome = ? where id = ? and state = 'superseded' "
                                    "and unsent_at is not null", (answer, press_rules.ENDED_LANDED_WITHOUT_COMMENT, press_id)).rowcount > 0
            except sqlite3.IntegrityError:
                return False

    def restore_done(self, press_id: int, answer: str, outcome: str) -> bool:
        """A press that was given back landed after all: it stands again (or, landed already with its comment missing, W-H16, now with
        its comment). False when it was not a given-back row, or when
        another press now stands for its round. `unsent_at` is kept: a done row with it is one whose comment was said not to have
        reached the ticket, which is then taken back in words (view.unsent_for)."""
        with closing(self._connect()) as conn:
            try:
                return conn.execute("update presses set state = 'done', answer = ?, outcome = ? where id = ? and state in ('superseded', 'done') "
                                    "and given_back_at is not null",
                                    (answer, press_rules.outcome(outcome), press_id)).rowcount > 0
            except sqlite3.IntegrityError:
                return False

    def riding_draft_ids(self, username: str) -> set:
        """The ids of the user's drafts that rode in the update of a press the board has not answered: they are on their way to
        the board in its comment, so they are not changed or deleted until the press settles."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select draft_ids from presses where username = ? and state in ('unconfirmed', 'inflight')", (username,)).fetchall()
        return {int(one) for row in rows for one in json.loads(row[0])}

    def mark_comment_seen(self, press_id: int, at: float) -> None:
        """The press's own comment was seen on the ticket: the first time is kept (the label is given time to follow)."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set comment_seen_at = ? where id = ? and comment_seen_at is null", (at, press_id))

    def mark_rest_applied(self, press_id: int, at: float) -> None:
        """The rest of the press (the label change and the hand-over) is known applied: the first time is kept."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set rest_at = ? where id = ? and rest_at is null", (at, press_id))

    def touch_read(self, press_id: int, at: float, within: float) -> bool:
        """Claims the right to read the board for this held press: True when no read was made in the last `within` seconds
        (and notes this one), False when one was, so that however many ask, the board is read once in that time."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set read_at = ? where id = ? and (read_at is null or read_at <= ? or read_at > ?)",
                                (at, press_id, at - within, at + within)).rowcount > 0

    def note_read(self, press_id: int, at: float) -> None:
        """A read for this held press that failed ended at `at`: the asking is counted from there, so a board that does not answer
        is asked no more often than one that does."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set read_at = ? where id = ? and (read_at is null or read_at < ?)", (at, press_id, at))

    def tell_once(self, press_id: int) -> bool:
        """True for the first caller only: the page that was showing the hold is told how it ended once."""
        with closing(self._connect()) as conn:
            return conn.execute("update presses set told = 1 where id = ? and told = 0", (press_id,)).rowcount > 0

    def add_finish(self, press_id: int, at: float, by: str, answer: str, held: bool = False) -> None:
        """A finish of this press was sent: when, by whom and what the board answered (a status or words of ours, never its body)."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            kept = json.loads(conn.execute("select finishes from presses where id = ?", (press_id,)).fetchone()[0])
            kept.append({"at": at, "by": by, "answer": answer, "held": held})
            conn.execute("update presses set finishes = ? where id = ?", (json.dumps(kept), press_id))
            conn.execute("commit")

    def latest_press(self, ticket: str, round: str) -> Optional[PressRow]:
        """The newest press record of this round of this ticket, whatever state it is in."""
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from presses where ticket = ? and round = ? order by id desc limit 1" % PRESS_COLUMNS, (ticket, round)).fetchone()
        return _press(row) if row else None

    def supersede_press(self, press_id: int) -> None:
        """The ticket came back into the round after this press: it is history, and the ticket can be pressed again."""
        with closing(self._connect()) as conn:
            conn.execute("update presses set state = 'superseded' where id = ?", (press_id,))

    def live_press(self, ticket: str, round: str) -> Optional[PressRow]:
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from presses where ticket = ? and round = ? and state != 'superseded'" % PRESS_COLUMNS,
                               (ticket, round)).fetchone()
        return _press(row) if row else None

    def stay_count(self, ticket: str, round: str) -> int:
        """How many presses of this round of this ticket have stood: what a page is rendered against, so a page that
        was drawn before a press is told it is out of date."""
        with closing(self._connect()) as conn:
            return conn.execute("select count(*) from presses where ticket = ? and round = ? and state in ('done', 'unconfirmed', 'superseded')",
                                (ticket, round)).fetchone()[0]

    def all_presses(self) -> List[PressRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select %s from presses" % PRESS_COLUMNS).fetchall()
        return [_press(row) for row in rows]

    # --- a ticket's stays under a waiting label (qa/stays.py) ---

    @staticmethod
    def _latest_stay(conn: sqlite3.Connection, ticket: str, label: str) -> Optional[Tuple[int, "stay_rules.Stay"]]:
        row = conn.execute("select id, began_at, blocked, ended_at, updated from stays where ticket = ? and label = ? order by began_at desc, id desc "
                           "limit 1", (ticket, label)).fetchone()
        return (row[0], stay_rules.Stay(*row[1:])) if row else None

    def see_stays(self, seen: "stay_rules.Seen", began: float) -> Dict[Tuple[str, str], "stay_rules.Stay"]:
        """What a board read begun at `began` saw, applied in one transaction, by the rules of qa/stays.py: each ticket it listed with a label
        has a stay (a first sighting opens one; a blocked time not the stay's own renews it), and an open stay of a label whose list it
        read in full, for a ticket it did not list, ends. A stay that ended after the read began is not reopened by it. Returns the stay of
        each ticket and label it listed. The first read of a label after the upgrade binds the presses recorded under the old rule."""
        found: Dict[Tuple[str, str], stay_rules.Stay] = {}
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            try:
                adopting = {row[0] for row in conn.execute("select label from stays_to_adopt")} & seen.complete
                presses = [_press(row) for row in conn.execute("select %s from presses" % PRESS_COLUMNS)] if adopting else []
                for one in seen.sightings:
                    latest = self._latest_stay(conn, one.ticket, one.label)
                    opened = False
                    if latest is not None and latest[1].ended_at is None:
                        stay_id, stay = latest
                        if stay_rules.renewed(stay.blocked, one.blocked) and began > stay.began_at:
                            conn.execute("update stays set ended_at = ? where id = ?", (began, stay_id))
                            opened = True
                    elif latest is None or latest[1].ended_at <= began:
                        opened = True
                    else:
                        stay = latest[1]          # it ended after this read began: what the read listed is older than that
                    if opened:
                        conn.execute("insert into stays (ticket, label, began_at, blocked, updated) values (?, ?, ?, ?, ?)",
                                     (one.ticket, one.label, began, one.blocked, one.updated))
                        stay = stay_rules.Stay(began, one.blocked, None, one.updated)
                        if one.label in adopting:
                            ids = stay_rules.bound_on_adoption(one, presses)
                            conn.executemany("update presses set since = ? where id = ?", [(began, press_id) for press_id in ids])
                    found[(one.ticket, one.label)] = stay
                for label in seen.labels():
                    if seen.may_end(label):
                        listed = sorted(seen.listed(label))
                        conn.execute("update stays set ended_at = ? where label = ? and ended_at is null and began_at <= ? and ticket not in (%s)"
                                     % ",".join("?" * len(listed)), (began, label, began, *listed))
                conn.executemany("delete from stays_to_adopt where label = ?", [(label,) for label in adopting])
                conn.execute("commit")
            except BaseException:
                conn.execute("rollback")
                raise
        return found

    def end_stay(self, ticket: str, label: str, at: float) -> None:
        """The ticket was seen without the label at `at` (the board took a press's update, or a read of the ticket found it gone): its open
        stay under that label ends, unless that stay was first seen after `at`."""
        with closing(self._connect()) as conn:
            conn.execute("update stays set ended_at = ? where ticket = ? and label = ? and ended_at is null and began_at <= ?",
                         (at, ticket, label, at))

    def latest_stay(self, ticket: str, label: str) -> Optional["stay_rules.Stay"]:
        """The ticket's latest stay under the label, open or ended; None when it was never seen carrying it."""
        with closing(self._connect()) as conn:
            found = self._latest_stay(conn, ticket, label)
        return found[1] if found else None

    # --- release approvals and what the git host said about a tab ---

    def record_approval(self, *, tab: str, username: str, now: float, commit: str, version: str, tag_name: str, comment: str,
                        unsettled: Sequence[str], overridden: Sequence[str]) -> Recorded:
        """Records an approval before anything is sent. A tab with a release in flight cannot have a second standing: the unique
        index decides, and then the approval is kept as refused, so it is on the record and nothing is sent for it."""
        values = (tab, username, now, commit, version, tag_name, comment, json.dumps(list(unsettled)), json.dumps(list(overridden)))
        columns = "tab, username, approved_at, commit_sha, version, tag_name, comment, unsettled, overridden, state, reason, updated_at"
        with closing(self._connect()) as conn:
            try:
                made = conn.execute("insert into release_approvals (%s) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', '', ?)" % columns,
                                    values + (now,)).lastrowid
                return Recorded(made, True)
            except sqlite3.IntegrityError:
                made = conn.execute("insert into release_approvals (%s) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'refused', ?, ?)" % columns,
                                    values + (IN_FLIGHT_REASON, now)).lastrowid
                return Recorded(made, False)

    def claim_sending(self, approval_id: int, now: float) -> bool:
        """The durable mark that the tag is about to be sent: only an approval still `approved` takes it, once."""
        with closing(self._connect()) as conn:
            return conn.execute("update release_approvals set state = 'sending', updated_at = ? where id = ? and state = 'approved'",
                                (now, approval_id)).rowcount > 0

    def give_up_release(self, approval_id: int, reason: str, now: float) -> None:
        """A presser's check found the tag absent: the release is refused and marked as given up, in its own column."""
        with closing(self._connect()) as conn:
            conn.execute("update release_approvals set state = 'refused', reason = ?, updated_at = ?, given_up_at = ? where id = ?",
                         (reason, now, now, approval_id))

    def given_up_releases(self, tab: str) -> List[ReleaseRow]:
        """The tab's releases a presser gave up, newest first (a refused row with the mark; rows made before it have none)."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select %s from release_approvals where tab = ? and state = 'refused' and given_up_at is not null order by id desc"
                                % RELEASE_COLUMNS, (tab,)).fetchall()
        return [_release(row) for row in rows]

    def latest_tagged_release_id(self, tab: str) -> int:
        """The id of the tab's newest approval that reached `tagged` or beyond (the service made its tag); 0 for none."""
        marks = ", ".join("?" * len(REACHED_TAGGED))
        with closing(self._connect()) as conn:
            return conn.execute("select coalesce(max(id), 0) from release_approvals where tab = ? and state in (%s)" % marks,
                                (tab,) + REACHED_TAGGED).fetchone()[0]

    def refuse_if_approved(self, approval_id: int, reason: str, now: float) -> bool:
        """A press that failed before anything was sent: the approval, if it is still only `approved`, is refused. One that went on to
        `sending` is not touched: it may have been sent, and a read settles it."""
        with closing(self._connect()) as conn:
            return conn.execute("update release_approvals set state = 'refused', reason = ?, updated_at = ? where id = ? and state = 'approved'",
                                (reason, now, approval_id)).rowcount > 0

    def set_release_state(self, approval_id: int, state: str, reason: str, now: float, url: Optional[str] = None,
                          tagged_at: Optional[float] = None) -> None:
        with closing(self._connect()) as conn:
            conn.execute("update release_approvals set state = ?, reason = ?, updated_at = ?, "
                         "pipeline_url = coalesce(?, pipeline_url), tagged_at = coalesce(?, tagged_at) where id = ?",
                         (state, reason, now, url, tagged_at, approval_id))

    def release_approval(self, approval_id: int) -> Optional[ReleaseRow]:
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from release_approvals where id = ?" % RELEASE_COLUMNS, (approval_id,)).fetchone()
        return _release(row) if row else None

    def release_approvals(self, tab: str, limit: int) -> List[ReleaseRow]:
        """The tab's approvals, newest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select %s from release_approvals where tab = ? order by id desc limit ?" % RELEASE_COLUMNS, (tab, limit)).fetchall()
        return [_release(row) for row in rows]

    def release_in_flight(self, tab: str) -> Optional[ReleaseRow]:
        with closing(self._connect()) as conn:
            row = conn.execute("select %s from release_approvals where tab = ? and state in (%s)" % (RELEASE_COLUMNS, ", ".join("?" * len(RELEASE_IN_FLIGHT))),
                               (tab,) + RELEASE_IN_FLIGHT).fetchone()
        return _release(row) if row else None

    def releases_in_flight(self) -> List[ReleaseRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select %s from release_approvals where state in (%s) order by id" % (RELEASE_COLUMNS, ", ".join("?" * len(RELEASE_IN_FLIGHT))),
                                RELEASE_IN_FLIGHT).fetchall()
        return [_release(row) for row in rows]

    def set_release_facts(self, approval_id: int, unsettled: Sequence[str], overridden: Sequence[str]) -> None:
        """What was unsettled when the fresh reads were made, and which of it he confirmed."""
        with closing(self._connect()) as conn:
            conn.execute("update release_approvals set unsettled = ?, overridden = ? where id = ?",
                         (json.dumps(list(unsettled)), json.dumps(list(overridden)), approval_id))

    def find_ask(self, tab: str, username: str, commit: str, version: str, names: Sequence[str], since: float) -> Optional[ReleaseRow]:
        """The newest `asked` row of this user for this tab, commit and version, made at or after `since`, that listed exactly these names."""
        with closing(self._connect()) as conn:
            rows = conn.execute("select %s from release_approvals where tab = ? and username = ? and commit_sha = ? and version = ? "
                                "and state = 'asked' and approved_at >= ? order by id desc" % RELEASE_COLUMNS,
                                (tab, username, commit, version, since)).fetchall()
        return next((row for row in map(_release, rows) if sorted(row.unsettled) == sorted(names)), None)

    def keep_release_facts(self, tab: str, now: float, body: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute("insert or replace into release_facts values (?, ?, ?, '', ?)", (tab, now, body, now))

    def keep_release_problem(self, tab: str, tried_at: float, problem: str) -> None:
        """A failed read: the facts kept stay as they were, and the failure is kept beside them."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or ignore into release_facts (tab) values (?)", (tab,))
            conn.execute("update release_facts set problem = ?, tried_at = ? where tab = ?", (problem, tried_at, tab))
            conn.execute("commit")

    def load_release_facts(self) -> Dict[str, KeptList]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select tab, read_at, body, problem, tried_at from release_facts").fetchall()
        return {tab: KeptList(read_at, body, problem, tried) for tab, read_at, body, problem, tried in rows}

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

    # --- the board chat (W-H5): counts, never text ---

    def chat_begin(self, at: float, day: str, username: str, rate_since: float, rate_max: int, ceiling: int) -> Tuple[Optional[int], Optional[str]]:
        """Counts one message before it is sent, in one transaction with the checks, so messages at once never pass a limit:
        (its row, None), or (None, "rate") when the person sent `rate_max` since `rate_since`, or (None, "ceiling") when the
        project has sent `ceiling` on `day`. A refused message is not counted."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            mine = conn.execute("select count(*) from chat_usage where username = ? and at > ?", (username, rate_since)).fetchone()[0]
            if mine >= rate_max:
                conn.execute("commit")
                return None, "rate"
            today = conn.execute("select count(*) from chat_usage where day = ?", (day,)).fetchone()[0]
            if today >= ceiling:
                conn.execute("commit")
                return None, "ceiling"
            row = conn.execute("insert into chat_usage (at, day, username) values (?, ?, ?)", (at, day, username)).lastrowid
            conn.execute("commit")
        return row, None

    def chat_end(self, row: int, ending: str, usage) -> None:
        """How the message ended and the tokens the API reported (model.Usage)."""
        with closing(self._connect()) as conn:
            conn.execute("update chat_usage set ending = ?, input_tokens = ?, output_tokens = ?, cache_read = ?, cache_write = ? where id = ?",
                         (ending, usage.input_tokens, usage.output_tokens, usage.cache_read, usage.cache_write, row))

    def chat_rows(self, limit: int) -> List[ChatRow]:
        with closing(self._connect()) as conn:
            rows = conn.execute("select at, username, ending, input_tokens, output_tokens, cache_read, cache_write from chat_usage "
                                "order by id desc limit ?", (limit,)).fetchall()
        return [ChatRow(*row) for row in rows]

    def chat_used(self, day: str) -> int:
        with closing(self._connect()) as conn:
            return conn.execute("select count(*) from chat_usage where day = ?", (day,)).fetchone()[0]

    def chat_ceiling(self) -> Optional[int]:
        """The project's daily ceiling as a presser set it; None when none was set (the caller uses chat.DAILY_CEILING_DEFAULT)."""
        with closing(self._connect()) as conn:
            row = conn.execute("select daily_ceiling from chat_settings where id = 1").fetchone()
        return row[0] if row else None

    def set_chat_ceiling(self, ceiling: int, change: Tuple[float, str, str]) -> None:
        """Sets the daily ceiling and records the change (when, who, what) in the same transaction."""
        with closing(self._connect()) as conn:
            conn.execute("begin immediate")
            conn.execute("insert or replace into chat_settings (id, daily_ceiling) values (1, ?)", (ceiling,))
            conn.execute("insert into settings_changes (at, username, what, secret) values (?, ?, ?, null)", change)
            conn.execute("commit")
