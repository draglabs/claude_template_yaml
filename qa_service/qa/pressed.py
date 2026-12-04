"""Where a pressed ticket is, and which pressed tickets keep their section.

Decides only: no request, no file, no clock. A ticket the service pressed keeps its section until its next check is
ready; the section says where the ticket is, from one read of the board's runs.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .times import parse_time
from .waiting import Snapshot, how_long

if TYPE_CHECKING:
    from .store import PressRow

# A pressed ticket keeps its section this long at most. After it, or when the ticket is closed or cancelled, or when
# it carries a waiting label again (and is an ordinary section), it is no longer drawn as a pressed one.
PRESSED_KEPT_S = 86400
# No run for the ticket for this long after the press (or after its last run ended) is "nobody on it".
NOBODY_AFTER_S = 300
# How many of the board's newest runs one read asks for. The board answers newest first and a row is about 4.4 kB, so
# 200 stay well under the 4 MB a read takes. "N ahead" is counted within them. A ticket whose latest run is older than
# the window has no run in it: when the window does not reach back to the press, where the ticket is is not known.
RUNS_LIMIT = 200
# Runs kept longer ago than this are not a present: where a ticket is is then said as last known, in the past tense, as of when it was read.
RUNS_STALE_S = 120
# The ticket statuses that end a pressed section.
CLOSED_STATUSES = ("done", "cancelled")
STANDING = ("done", "unconfirmed")
# The round of a press that keeps no pressed section: Rundown read's (qa/rundowns.py ROUND).
ROUNDLESS = "rundown"

QUEUED, RUNNING, NOBODY, HANDED_ON, NOT_KNOWN = "queued", "running", "nobody", "handed on", "not known"
UNKNOWN_AGENT = "an agent"
NOBODY_WORDS = "Nobody is working on this ticket, and no run is waiting for it. That means something has gone wrong."
HANDED_ON_WORDS = "Handed on, and waiting to be picked up."
NOT_KNOWN_WORDS = "The board's recent runs do not reach back to when this was pressed, so where it is cannot be told."


@dataclass(frozen=True)
class Place:
    state: str
    sentence: str


@dataclass(frozen=True)
class Window:
    """How far back one read of the runs reached. `count` is how many runs the board sent (None: not kept), `oldest` the time of
    the oldest of them that has a readable time. Fewer than RUNS_LIMIT is the whole history; a full list reaches back as far as
    its oldest run, and no further."""
    count: Optional[int] = None
    oldest: Optional[float] = None

    def reaches(self, pressed_at: float) -> bool:
        if self.count is None:
            return False
        if self.count < RUNS_LIMIT:
            return True
        return self.oldest is not None and self.oldest <= pressed_at


@dataclass(frozen=True)
class RunsRead:
    """What one read of the runs kept: the runs that matter (as the board sent them, the few fields used), the
    pressed tickets found closed or cancelled, and how far back the read reached."""
    runs: Tuple[Dict[str, Any], ...] = ()
    closed: Tuple[Tuple[str, float], ...] = ()      # (ticket id, when it was found closed)
    window: Window = Window()

    @property
    def closed_at(self) -> Dict[str, float]:
        return dict(self.closed)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, body: Optional[str]) -> Optional["RunsRead"]:
        try:
            data = json.loads(body or "")
            kept = data.get("window") or {}          # a body kept before the window was: it says nothing of how far back it reached
            count, oldest = kept.get("count"), kept.get("oldest")
            window = Window(count if isinstance(count, int) and not isinstance(count, bool) else None,
                            float(oldest) if isinstance(oldest, (int, float)) and not isinstance(oldest, bool) else None)
            return cls(tuple(dict(one) for one in data["runs"]), tuple((str(one[0]), float(one[1])) for one in data["closed"]), window)
        except (ValueError, RecursionError, TypeError, KeyError, AttributeError):
            return None


RUN_FIELDS = ("id", "agentId", "issueId", "status", "createdAt", "startedAt", "finishedAt")


def _str(value: Any) -> str:
    """A field only when it is a string: an id or a status of any other kind is not one, and is never a key."""
    return value if isinstance(value, str) else ""


def slim(run: Mapping[str, Any]) -> Dict[str, Any]:
    """The fields used, strings only; anything else is kept as None."""
    return {name: (run.get(name) if isinstance(run.get(name), str) else None) for name in RUN_FIELDS}


def _runs(runs: Iterable[Any]) -> List[Mapping[str, Any]]:
    return [one for one in runs if isinstance(one, Mapping)]


def window_of(rows: Iterable[Any]) -> Window:
    """How far back a read of the board's runs reached: how many came back, and the oldest time among them."""
    rows = list(rows)
    times = [at for at in (parse_time(one.get("createdAt")) for one in rows if isinstance(one, Mapping)) if at is not None]
    return Window(len(rows), min(times) if times else None)


def where_is(runs: Iterable[Any], ticket_id: str, pressed_at: float, agents: Mapping[str, str], now: float, window: Window,
             stale: bool = False) -> Place:
    """Where a ticket pressed at `pressed_at` is, from the board's runs. `agents` is agent id to name; `window` is how far back
    the read of the runs reached: when no run is for the ticket and it does not reach back to the press, where it is is not known.
    `now` is when the runs were READ (never the page's clock), so no duration runs on past the data. `stale`: the data is old, so
    nothing is claimed in the present tense: it is said as it was."""
    rows = _runs(runs)
    mine = [one for one in rows if _str(one.get("issueId")) == ticket_id]

    def agent(one: Mapping[str, Any]) -> str:
        return agents.get(_str(one.get("agentId")), UNKNOWN_AGENT)

    running = [(parse_time(one.get("startedAt")) or parse_time(one.get("createdAt")), one) for one in mine if one.get("status") == "running"]
    running = [(at, one) for at, one in running if at is not None]
    if running:
        at, one = max(running, key=lambda pair: pair[0])
        return Place(RUNNING, ("Was being worked on by %s for %s." if stale else "Being worked on by %s for %s.") % (agent(one), how_long(now - at)))
    queued = [(parse_time(one.get("createdAt")), one) for one in mine if one.get("status") == "queued" and not one.get("startedAt")]
    queued = [(at, one) for at, one in queued if at is not None]
    if queued:
        at, one = min(queued, key=lambda pair: pair[0])
        ahead = sum(1 for other in rows if other is not one and _str(other.get("agentId")) == _str(one.get("agentId")) and (
            other.get("status") == "running" or (other.get("status") == "queued" and (parse_time(other.get("createdAt")) or at) < at)))
        words = "next in line" if ahead == 0 else "%d run%s ahead" % (ahead, "" if ahead == 1 else "s")
        return Place(QUEUED, ("Was waiting for %s, %s." if stale else "Waiting for %s, %s.") % (agent(one), words))
    ended = [parse_time(one.get("finishedAt")) for one in mine]
    since = max([pressed_at] + [at for at in ended if at is not None])
    if now - since < NOBODY_AFTER_S:
        return Place(HANDED_ON, "Last known: " + HANDED_ON_WORDS[0].lower() + HANDED_ON_WORDS[1:] if stale else HANDED_ON_WORDS)
    if not mine and not window.reaches(pressed_at):
        return Place(NOT_KNOWN, NOT_KNOWN_WORDS)
    if stale:
        return Place(NOBODY, "Last known: nobody was working on this ticket, and no run was waiting for it.")
    return Place(NOBODY, NOBODY_WORDS)


def listed(snapshot: Snapshot, ticket_id: str) -> bool:
    """Whether the kept list shows the ticket in any section, waiting or planning."""
    return any(one.id == ticket_id for one in snapshot.tickets) or any(one.id == ticket_id for one in snapshot.planning)


def _still_shown_as_pressed(snapshot: Snapshot, press: "PressRow") -> bool:
    """A ticket that is not in the list is pressed. One that is, is pressed only when the list was read before the
    press: same round and the same stay in it. Carrying a waiting label again (a new stay, or the other round) ends it."""
    if not listed(snapshot, press.ticket):
        return True
    if press.round == "planning":
        return any(one.id == press.ticket and one.since == press.since for one in snapshot.planning)
    return any(one.id == press.ticket and one.round == press.round and (one.waiting_since or 0.0) == press.since for one in snapshot.tickets)


def standing(presses: Sequence["PressRow"], snapshot: Snapshot, now: float, closed: Mapping[str, float]) -> List["PressRow"]:
    """The presses whose sections are kept: pressed by this service (done, or not known to have landed), not older than
    PRESSED_KEPT_S, not closed since the press (`closed` is ticket id to when it was found closed), not back in a waiting
    list, and with a kept head to draw. A Rundown read (W-H9) never keeps one: its ticket is closed, and it simply leaves its list."""
    return [one for one in presses if one.state in STANDING and one.round != ROUNDLESS and now - one.pressed_at < PRESSED_KEPT_S
            and one.identifier
            and closed.get(one.ticket, float("-inf")) < one.pressed_at and _still_shown_as_pressed(snapshot, one)]
