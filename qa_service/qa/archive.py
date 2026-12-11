"""The Archive (W-H11): each tab's accepted tickets, newest accepted first, ten at a time, each reopenable
by a note. Decides only: no request, no file, no clock.

- **The list** is ONE read of the board, `issues?status=done&limit=LIST_BOUND`, for the whole company: the board is not known to sort
  or page a list call, so which LIST_BOUND closed tickets it answers is the board's choice. The service sorts what came back by
  `completedAt` (else `updatedAt`), newest first, keeps at most LIST_BOUND of it in the project's store and pages from that, PAGE at a
  time. It is read again behind a page that shows an Archive or a board (W-J19) when it is LIST_EVERY_S old, and after a note is sent from it.
- **Every row is checked on its own word:** closed (`done`), this board's (its identifier has the registration's prefix), and, when it
  names a company, the registration's. A row is placed in the tab of its board project, as a waiting ticket is (qa/tabs.py).
- **A rundown** (the ticket's newest live comment written by an agent) is read only when the ticket is opened, from its newest
  RUNDOWN_COMMENTS comments, redacted and cut at TEXT_MAX, and kept with the `updatedAt` it was read at: it is read again only when
  opened after that moved. A read that failed is tried again when opened RUNDOWN_RETRY_S after it, not before.
- **A note** from the Archive is a draft of the round ROUND, sent by the ordinary Notify path as one `QA notes` comment.
- **The Complete lane** (W-J19) ends each tab's board with that tab's COMPLETE newest closed tickets, from this same kept list: showing a
  board makes the list's read due as showing an Archive does (`due`: one floor, one kept list, one step). The list keeps each ticket's
  goal beside the entries (`Kept.goals`), never in an Entry, so the Archive's own prints are as they were and a reader of an earlier
  version, which takes only the keys it knows, reads the list as before.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, fields
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from . import comments, fresh, redact, tabs as tab_rules, waiting as waiting_rules
from .times import parse_time
from .wellformed import as_kept, is_ticket_name, usable_id, whole_number

# The sub-tab in the address, beside `tab`: absent (or anything else) is the waiting tickets.
SUB = "sub"
SUB_ARCHIVE = "archive"
# The round of a note written in the Archive: its drafts follow the ticket like any other round's.
ROUND = "archive"
ROUND_WORDS = "Archive"
KEY_PREFIX = "a-"                   # an archived ticket's key: never the "t-" key of the same ticket's other sections
CLOSED = "done"
# The one list call asks for this many closed tickets, for the whole company.
LIST_BOUND = 200
# How many archived tickets are shown at first, and added at each reach of the end of the list.
PAGE = 10
# The kept list is read again behind a page that shows an Archive or a board (an open, or the open view's poll) when it is this old.
LIST_EVERY_S = 300
# A list read that failed is not tried again for at least this long, then as long as it has been failing, to five minutes (W-J20).
LIST_RETRY_S = 60
# A rundown read that failed is not tried again for this long, however often the ticket is opened.
RUNDOWN_RETRY_S = 60
# A rundown is the newest comment by an agent among this many of the ticket's newest comments.
RUNDOWN_COMMENTS = 20
# The longest rundown kept and drawn, after redaction; a longer one is cut, with a mark.
TEXT_MAX = 20000
CUT_MARK = "\n\n…"
# While the service is still reading a tab's Archive or a rundown, the page asks again after each of these waits, then stops.
RETRY_MS = (1500, 3000, 6000, 12000, 24000)
# The most rundowns one step reads (each is a ticket a person opened).
RUNDOWNS_AT_ONCE = 10

BEING_READ = "The Archive is being read from the board. It is shown here when that read is done."
RUNDOWN_BEING_READ = "The rundown is being read from the board."
RUNDOWN_RELOAD = " Reload this page to see it."
NO_RUNDOWN = "No comment by an agent was found among this ticket's newest comments, so there is no rundown to show here. Open the ticket."
END = "That is the end of the Archive: %d closed tickets."
EMPTY = "No closed ticket of this board project is in the Archive."
CUT = ("The board was asked for its newest %d closed tickets, for all of its projects, and gave that many: older ones may be missing "
       "here. Which ones the board gives is the board's choice.")
# The one place the page speaks of what a note on a closed ticket does on the board (a board fact, unproven on this version).
SENDING_SAYS = ("Send to team posts your note as one comment on this closed ticket and changes nothing else on it. By the board's rule a "
                "comment on a closed ticket reopens it for the team; if this board does not, the ticket stays here, marked as sent.")
# Paperclip v2026.1207.0: a person's comment reopens a closed ticket only when it has an assigned agent. One nobody holds stays closed.
UNHELD_SAYS = ("Send to team posts your note as one comment on this closed ticket and changes nothing else on it. Nobody holds this "
               "ticket, so nobody is woken and it will not come back to the waiting list by itself.")
NOBODY_WOKEN = "Nobody holds %s, so nobody was woken"          # W-J17: the team round's answer says it too (team.NOBODY_WOKEN)
UNHELD_SENT = NOBODY_WOKEN + " and it stays closed: it will not come back to the waiting list by itself."
HOLDER_MAX = 100                    # what is kept of an assigneeAgentId, at most
# W-J19: the Complete lane. How many of a tab's closed tickets it shows, and its words.
COMPLETE = 10
COMPLETE_FILL = "The ten most recently closed, newest first. Not counted."
COMPLETE_FILL_PHASE = "The ten of this phase most recently closed, newest first. Not counted."
EMPTY_PHASE = "No closed ticket of this board project in this phase is in the Archive."
EVERY_PHASE = "This lane shows every phase: the closed tickets were read before this service kept their phases."
GOAL_MAX = 100                      # a goal id longer than this is not kept
NO_LONGER_CLOSED = "%s was no longer closed when this page read it before sending: someone had reopened it, so this note is on an open ticket."


def _text(raw: Any) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def holder_of(row: Mapping[str, Any]) -> Optional[str]:
    """Who holds a ticket, as its board row says it: its assigneeAgentId (an id, cut at HOLDER_MAX: kept, never drawn); "" only when the
    row SAYS nobody does (null, or blank text); None when it does not say (no such key, or not text): not known, never "nobody"."""
    if "assigneeAgentId" not in row:
        return None
    raw = row["assigneeAgentId"]
    if raw is None:
        return ""
    return raw.strip()[:HOLDER_MAX] if isinstance(raw, str) else None


def unheld_row(row: Mapping[str, Any]) -> bool:
    """A board row that says nobody holds the ticket: a person's comment does not reopen it. A row that does not say is not one."""
    return holder_of(row) == ""


@dataclass(frozen=True)
class Entry:
    id: str
    identifier: str
    title: str
    project_id: str = ""
    completed_at: str = ""          # the board's completedAt, as written
    updated_at: str = ""            # the board's updatedAt, as written: a kept rundown is good while this is the same
    assignee: Optional[str] = None  # holder_of its row: "" when the row said nobody holds it; None when it did not say, or in a list kept before

    @property
    def unheld(self) -> bool:
        """Nobody holds it, so a note does not reopen it (the board's rule). Not known of a list kept before: as held."""
        return self.assignee == ""

    @property
    def accepted(self) -> Optional[float]:
        """When it was accepted: completedAt, else updatedAt (on this board anything but a label change reopens a closed ticket)."""
        return parse_time(self.completed_at) or parse_time(self.updated_at)

    @property
    def key(self) -> str:
        return key_of(self.identifier)


def key_of(identifier: str) -> str:
    return KEY_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "-", identifier)


@dataclass(frozen=True)
class Kept:
    """The list as read: newest accepted first, the project names it was read with, and whether it was cut at the bound."""
    entries: Tuple[Entry, ...]
    projects: Tuple[Tuple[str, str], ...] = ()
    cut: bool = False
    unreadable: int = 0          # closed tickets the board sent that could not be used (board_http: Answer.dropped), said on the Archive
    # W-J19: (ticket id, goal id) of each entry with a goal; None for a list kept before goals were kept (not known, never "no goal").
    goals: Optional[Tuple[Tuple[str, str], ...]] = None

    def to_json(self) -> str:
        data = {"entries": [asdict(one) for one in self.entries], "projects": [list(one) for one in self.projects], "cut": self.cut,
                "unreadable": self.unreadable}
        if self.goals is not None:
            data["goals"] = dict(self.goals)
        return json.dumps(data)

    @classmethod
    def from_json(cls, body: Optional[str]) -> Optional["Kept"]:
        """None when there is none or it cannot be read (the next read replaces it)."""
        try:
            data = as_kept(body or "")
            names = {one.name for one in fields(Entry)}
            entries = tuple(Entry(**{key: value for key, value in one.items() if key in names}) for one in data["entries"])
            projects = tuple((str(a), str(b)) for a, b in data.get("projects", []))
            goals = data.get("goals")
            kept_goals = None if goals is None else tuple((str(a), str(b)) for a, b in goals.items())
            return cls(entries, projects, bool(data.get("cut")), int(data.get("unreadable") or 0), kept_goals)
        except (ValueError, RecursionError, TypeError, AttributeError, KeyError):
            return None

    def find(self, ticket_id: str) -> Optional[Entry]:
        return next((one for one in self.entries if one.id == ticket_id), None)


def _ours(rows: Iterable[Any], prefix: str, company: str) -> Iterator[Mapping[str, Any]]:
    """The rows the list keeps: closed, this board's (a ticket name of the prefix), the registration's company when one is named, each
    ticket once (its first such row). What `select` makes its entries from and `goals_of` its goals: one test, so no row writes to one
    that the other refuses."""
    seen = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        issue_id, identifier = _text(row.get("id")), _text(row.get("identifier"))
        named = row.get("companyId")
        if (not issue_id or issue_id in seen or not identifier.startswith(prefix + "-") or _text(row.get("status")) != CLOSED
                or (isinstance(named, str) and named != company) or not is_ticket_name(row.get("identifier"), prefix)):
            continue
        seen.add(issue_id)
        yield row


def select(rows: Iterable[Any], prefix: str, company: str) -> List[Entry]:
    """The closed tickets of this board, once each, newest accepted first (one whose time does not read, last), and at most LIST_BOUND
    of them: a board that sends more than it was asked for is cut here, after the sorting, so the newest are the ones kept."""
    found: List[Entry] = []
    for row in _ours(rows, prefix, company):
        issue_id, identifier = _text(row.get("id")), _text(row.get("identifier"))
        project = _text(row.get("projectId"))
        found.append(Entry(issue_id, identifier, waiting_rules.words(row.get("title")) or identifier, tab_rules.writable_id(project),
                           _text(row.get("completedAt")), _text(row.get("updatedAt")), holder_of(row)))
    return sorted(found, key=lambda one: (one.accepted is None, -(one.accepted or 0.0), one.identifier))[:LIST_BOUND]


def goal_of(row: Mapping[str, Any]) -> str:
    """A closed row's goal id as it is kept: as the board sent it when it may be used so and is no longer than GOAL_MAX; else ""."""
    raw = row.get("goalId")
    return raw if isinstance(raw, str) and len(raw) <= GOAL_MAX and usable_id(raw) else ""


def goals_of(rows: Iterable[Any], entries: Sequence[Entry], prefix: str, company: str) -> Tuple[Tuple[str, str], ...]:
    """(ticket id, goal id) of each kept entry whose row carries a goal: what the Complete lane is narrowed by (W-J19). Only from the
    row its entry was made from (`_ours`): a row the list refuses writes no goal, whatever id it carries."""
    wanted = {one.id for one in entries}
    found = {_text(row.get("id")): goal_of(row) for row in _ours(rows, prefix, company)}
    return tuple(sorted((ticket, goal) for ticket, goal in found.items() if goal and ticket in wanted))


def refused(rows: Iterable[Any], prefix: str, company: str) -> int:
    """W-J7: the closed rows of this board (and company, when one is named) whose identifier is not a ticket name (wellformed.is_ticket_name):
    `select` leaves them out; they are counted with the tickets that could not be read. Each once."""
    found = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        named = row.get("companyId")
        if (_text(row.get("identifier")).startswith(prefix + "-") and not is_ticket_name(row.get("identifier"), prefix)
                and not (isinstance(named, str) and named != company)):
            found.add(_text(row.get("id")) or repr(row.get("identifier")))
    return len(found)


def unknown_projects(entries: Iterable[Entry], known: Mapping[str, str]) -> bool:
    """Whether a row names a board project whose name is not known: the one case the list read asks the board for the names."""
    return any(one.project_id and one.project_id not in known for one in entries)


def tab_of(entry: Entry, names: Mapping[str, str], planning_project_id: str) -> str:
    return tab_rules.tab_of(entry.project_id, names.get(entry.project_id, ""), planning_project_id)


def of_tab(kept: Kept, tab: str, names: Mapping[str, str], planning_project_id: str) -> List[Entry]:
    return [one for one in kept.entries if tab_of(one, names, planning_project_id) == tab]


def tabs_of(kept: Optional[Kept], names: Mapping[str, str], planning_project_id: str) -> Dict[str, str]:
    """Each tab the kept list has a closed ticket in, with its label: a board project with nothing waiting still has its Archive."""
    found: Dict[str, str] = {}
    for one in kept.entries if kept else ():
        tab = tab_of(one, names, planning_project_id)
        found.setdefault(tab, tab_rules.UNKNOWN_WORDS if tab == tab_rules.UNKNOWN_TAB else names.get(one.project_id, ""))
    return found


def after(listed: Sequence[Entry], key: str, count: int) -> Tuple[List[Entry], bool]:
    """The `count` entries after the one with this key (from the start when the key is "" or not listed), and whether more follow."""
    keys = [one.key for one in listed]
    start = keys.index(key) + 1 if key in keys else 0
    return list(listed[start:start + count]), start + count < len(listed)


def shown_count(raw: Any) -> Optional[int]:
    """How many a page without script shows: `shown` from the address (None when there is none: PAGE), a whole number from 1 to
    LIST_BOUND read by wellformed.whole_number, rounded up to a whole PAGE. None for anything else: the page refuses it (SHOWN_REFUSED)."""
    if raw is None:
        return PAGE
    asked = whole_number(raw, 1, LIST_BOUND)
    return None if asked is None else min(LIST_BOUND, -(-asked // PAGE) * PAGE)


def held_count(raw: Any) -> Optional[int]:
    """How many of a tab's Archive the page holds when it asks for more (`count`): none when it is left out, else a whole number from
    0 to LIST_BOUND read by wellformed.whole_number; None for anything else: refused (COUNT_REFUSED)."""
    return 0 if raw is None else whole_number(raw, 0, LIST_BOUND)


SHOWN_REFUSED = "The address asks for how many of the Archive to show with something that is not a whole number from 1 to %d." % LIST_BOUND
COUNT_REFUSED = "The address gives the count the page holds with something that is not a whole number from 0 to %d." % LIST_BOUND


def first_print(listed: Sequence[Entry], extra: Any = ()) -> str:
    """What the open view's poll compares to know the first ten of an open Archive moved (with what else is drawn of them)."""
    return hashlib.sha256(repr(([asdict(one) for one in listed[:PAGE]], extra)).encode("utf-8")).hexdigest()[:16]


def rundown_text(listed: Sequence[Mapping[str, Any]]) -> str:
    """The newest live comment an agent wrote, whole; "" when none of these is an agent's."""
    live = [one for one in listed if isinstance(one, Mapping) and not one.get("deletedAt") and isinstance(one.get("body"), str)
            and comments.author_kind(one) == "agent"]
    found = comments.newest(live)
    return found["body"].strip() if found else ""


def kept_text(text: str, secrets: Iterable[Optional[str]]) -> str:
    """What is kept and drawn of a rundown: every secret of the project taken out FIRST, then cut."""
    clean = redact.redact(text, secrets)
    return clean if len(clean) <= TEXT_MAX else clean[:TEXT_MAX] + CUT_MARK


def list_due(read_at: Optional[float], tried_at: Optional[float], problem: str, asked_at: Optional[float], now: float) -> bool:
    """Whether the list should be read now: never read; a failed try (the latest) only after the board's own back-off
    (fresh.backed_off_wait from LIST_RETRY_S: as long as it has been failing, to five minutes, W-J20), whatever asked; asked for since
    the last good read (a note was sent from it; a good read clears the ask); else when it is LIST_EVERY_S old."""
    if read_at is None and tried_at is None:
        return True
    if problem and tried_at is not None and (read_at is None or tried_at >= read_at):
        return now - tried_at >= fresh.backed_off_wait(read_at, tried_at, LIST_RETRY_S)
    if asked_at is not None and (read_at is None or asked_at >= read_at):
        return True
    return read_at is None or now - read_at >= LIST_EVERY_S


def due(kept: Any, now: float) -> bool:
    """Whether the kept list (store.ArchiveList, or None) should be read now (list_due). A kept list that cannot be used (Kept.from_json:
    one kept before the cleaning of outside text may hold half of a character) was never read, as far as when to read goes: a failed
    try still waits its time. The one test the refresher's step and a board or an Archive shown (W-J19) share."""
    if kept is None:
        return True
    usable = kept.body is None or Kept.from_json(kept.body) is not None
    return list_due(kept.read_at if usable else None, kept.tried_at, kept.problem, kept.asked_at, now)


def config(shorter=None) -> str:
    """What the page's script needs of the numbers above, so the two cannot drift: it reads them from the page. `shorter`: a try run's
    PagePeriods (services.PagePeriods, set only by the try harness), or None."""
    return json.dumps({"retry_ms": list(shorter.archive_retry_ms if shorter is not None else RETRY_MS)}, sort_keys=True)


def sub_of(raw: Any) -> str:
    """The sub-tab asked for: the Archive only when the address says exactly that; anything else is the waiting tickets ("")."""
    return SUB_ARCHIVE if raw == SUB_ARCHIVE else ""
