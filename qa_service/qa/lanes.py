"""The lanes' tickets (W-J4; on every project since W-J16): what the service keeps of a project's open tickets, labelled or not, and of its
company's goals, read in one list call and one goals call a refresh. Nothing here is drawn: W-J5 draws the lanes from it.

Decides only (but `kept_of`, which reads the project's store): no request, no clock. Times are epoch seconds and are passed in.

- **One list for the company.** `GET companies/<id>/issues?status=<OPEN_STATUSES>&limit=<OPEN_LIMIT>`: every open ticket, labelled or
  not. A list that comes back as long as its limit is kept as `full`, with how many came (`came`). The per-label lists are read as
  before: this list adds to them (README "What an open page costs the board").
- **What is kept per ticket** (`OpenTicket`), from the list row and nothing else: its id, identifier and title; its board project
  (`projectId`); `status`; its assignee (`assigneeAgentId`) and that agent's name from the agents the board step reads (`Snapshot.agents`);
  its labels' names; the open blockers and the one named (`blockerAttention`, waiting.blockers_of: a count whose reason is a blocked-by
  link, `active_dependency`, and `sampleBlockerIdentifier` only in a ticket name's shape); its goal (`goalId`); whether a run is active
  (`activeRun` not null: its fields are unseen on a live board, so nothing else of it is read); the latest read of this service that saw a
  run active on it (`run_seen_at`: the row cannot say when a run last touched a ticket, nor whether one ever did); its lane (`lane_of`, the
  spec's table) and how long it has been there.
- **How long in its lane** is the service's own first sighting of the ticket in that lane (`lane_since`, the read's start, like a W-H10
  stay), kept while each read shows it in the same lane, begun again when a read shows it in another or after it left the list (a list
  that came back full says of no ticket that it left: one kept before and not in it is remembered, undrawn, in `Kept.absent`, and its
  stay goes on if it comes back in the same lane). A sighting later than the read that carries it on (the clock was set back) is that
  read's start. Shown
  as "at least" from the row's `updatedAt` as it stood at that sighting, never later than the sighting (W-H12: a ticket first seen now has
  not waited "less than a minute"; entering a lane changes the ticket, so `updatedAt` is no earlier than the entry). A ticket that changed
  lane and back between two reads is one stay to the service. A ticket that today's page shows waiting in a round (a W-H10 stay: fdr_qa_1,
  fdr_qa_2, fdr_question, fdr_start), in the lane of that round, shows the wait today's page shows.
- **Whose.** The list is the company's; the store is the project's: a row is kept when its identifier has the registration's ticket
  prefix and its `companyId` (when it says one) is the registration's company. Every such open ticket is kept, in the tab today's view
  gives a labelled ticket (`tabs.tab_of`): the Planning tab, its board project's own, or the unknown tab for one with no project or a
  project the board gives no name. Two registrations of one company (one prefix) keep the same tickets: each shows in both.
- **Malformed rows** (W-H12): a row the board reader left out (`Answer.dropped`: an id or identifier that cannot be used, or a row that
  is no object), or with no identifier, or a status that is not text or is no status the board has (neither open nor closed), is dropped
  and counted in `unreadable`. Text is made well-formed
  where it enters (board_http, W-H14).
- **Bounded.** The board's words are kept as data and never trusted for their size: at most `limit` rows of an answer are read (a board
  that sends more than was asked is kept as full), a title or a name is cut at TITLE_MAX, an id longer than ID_MAX is not used (the
  ticket's own: the row is malformed), a ticket keeps its lane labels and LABELS_MAX others, GOALS_MAX goals are kept, and of the
  board's project names only those a kept ticket is in. So what one project keeps is one body of a size set here, not by the board.
"""
from __future__ import annotations

import functools
import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any, Collection, Dict, Mapping, Optional, Sequence, Tuple

from . import tabs as tab_rules
from .archive import holder_of
from .ticket_links import is_identifier
from .times import parse_time
from .agent_names import BUILDERS, LEAD, REFACTOR          # whose a ticket is: its assignee's name on the board (the spec)
from .presses import RESOLVED as CLOSED_STATUSES            # a closed ticket's statuses: not kept, and not a row that could not be read
from .waiting import MORE, blockers_of, label_names
from .wellformed import as_kept, is_ticket_name, ticket_name, usable_id

if TYPE_CHECKING:
    from .registry import Project

# The statuses of an open ticket, as the board's list is asked for them (read on the live board, 2026-12-10).
OPEN_STATUSES = ("todo", "in_progress", "blocked", "backlog", "in_review")
# The most rows the one list is asked for. A live row is about 5.3 KB (29 rows, 153 KB, read 2026-12-10): 500 rows are about 2.6 MB,
# under the 4 MB a board answer may be (transport.MAX_BODY_BYTES). A list that comes back this long is kept as full.
OPEN_LIMIT = 500

NOT_STARTED, BLOCKED, IN_PROGRESS, QA, IN_REVIEW, ACCEPTANCE = "not_started", "blocked", "in_progress", "qa", "in_review", "acceptance"
LANES = (NOT_STARTED, BLOCKED, IN_PROGRESS, QA, IN_REVIEW, ACCEPTANCE)
# What is kept of the board's words, at most (the module's "Bounded"): characters of a title, of a holder's, goal's or project's name;
# characters of an id that is used; labels of one ticket besides its lane labels, and characters of one; goals.
TITLE_MAX, ID_MAX, LABELS_MAX, LABEL_MAX, GOALS_MAX = 300, 100, 12, 60, 200
LANE_OF_LABEL = {"fdr_start": NOT_STARTED, "fdr_blocked": BLOCKED, "fdr_question": BLOCKED, "fdr_qa_1": QA, "fdr_qa_2": ACCEPTANCE,
                 "lead_review": ACCEPTANCE}
# Two lane labels on one ticket (a fault: the framework puts one on): what stops the work wins, first in this order (the spec's owner,
# 2026-12-10). It agrees with today's page where that has an order: round 2 over round 1 (waiting.tickets_from), a QA round over fdr_start
# (waiting.start_tickets_from), any of them over lead_review (today's page draws the ticket by the other).
LABEL_ORDER = ("fdr_blocked", "fdr_question", "fdr_qa_2", "fdr_qa_1", "fdr_start", "lead_review")
BLOCKED_STATUS = "blocked"


def lane_of(labels: Collection[str], status: str, blockers: int, holder: str) -> str:
    """The lane of a ticket, by the spec's table: a lane label wins over a blocked-by link; with none, `blocked` with an open link is
    Blocked; else the refactor developer's is In review, the Lead's Acceptance, anyone else's or nobody's In progress (a `blocked` one
    with no link among them, stopped). The status decides nothing but `blocked`. Two lane labels: the first in LABEL_ORDER."""
    carried = lane_labels(labels)
    if carried:
        return LANE_OF_LABEL[carried[0]]
    if status == BLOCKED_STATUS and blockers > 0:
        return BLOCKED
    if holder == REFACTOR:
        return IN_REVIEW
    if holder == LEAD:
        return ACCEPTANCE
    return IN_PROGRESS


def lane_labels(labels: Collection[str]) -> Tuple[str, ...]:
    """The lane labels among `labels`, in LABEL_ORDER: more than one is a fault the card says in words (W-J5)."""
    return tuple(name for name in LABEL_ORDER if name in labels)


def stopped(labels: Collection[str], status: str, blockers: int) -> bool:
    """A `blocked` ticket with no lane label and no open blocked-by link: drawn in its assignee's lane, marked stopped."""
    return status == BLOCKED_STATUS and blockers == 0 and not any(name in LANE_OF_LABEL for name in labels)


@dataclass(frozen=True)
class OpenTicket:
    id: str
    identifier: str
    title: str
    project_id: str
    status: str
    assignee_id: str                 # "" for nobody
    holder: str                      # the assignee's name among the agents read; "" for nobody or one not among them
    labels: Tuple[str, ...]
    blockers: int                    # open blocked-by links (blockerAttention, reason active_dependency)
    blocker: str                     # the one the row names, in a ticket name's shape; "" otherwise
    goal: str                        # the goal's id; "" for none
    run_active: bool                 # activeRun is not null
    run_seen_at: Optional[float]     # the latest read of this service that saw a run active on it; None: none seen
    lane: str
    lane_since: float                # this service's first sighting of it in this lane (a read's start): the stay's identity
    lane_updated: Optional[float]    # the row's updatedAt at that sighting
    waited_from: float               # what its time in the lane is shown from
    at_least: bool                   # waited_from is a lower bound
    # Added later, each with a default: a body kept before it is read with that default (Kept.from_json), so no lane stay is lost.
    tab: str = ""                    # the view's tab for it, as today's view places a labelled ticket (tabs.tab_of)
    # W-J5: the row's `startedAt` is set (True) or null (False); None when the row does not carry the key. Its meaning was not read on a
    # live ticket: the card says "not picked up" only where this service's own sightings agree (lanes_page.not_picked_up).
    started: Optional[bool] = None
    # Ruled 2026-12-11: the open child ticket the row names when its `blockerAttention.reason` is `active_child` (counted 1 or more):
    # its identifier in a ticket name's shape, "" for one not in that shape; None when the row names no open child.
    child: Optional[str] = None

    @property
    def is_stopped(self) -> bool:
        return stopped(self.labels, self.status, self.blockers)

    @property
    def lane_labels(self) -> Tuple[str, ...]:
        return lane_labels(self.labels)

    @property
    def several_lane_labels(self) -> bool:
        return len(self.lane_labels) > 1

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "OpenTicket":
        found = dict(data)
        found["labels"] = tuple(found["labels"])
        return cls(**found)


@dataclass(frozen=True)
class Kept:
    """What one read of the open list and the goals found, for one project, as the store keeps it (`open_tickets`)."""
    company: str
    tickets: Tuple[OpenTicket, ...]
    came: int = 0                    # how many rows the board answered, kept or not
    full: bool = False               # as many as the limit: the board may hold more open tickets than came
    unreadable: int = 0              # rows dropped as malformed (W-H12)
    goals: Tuple[Tuple[str, str], ...] = ()       # (id, title) of the company's goals
    goals_problem: str = ""          # why the latest goals read failed (no error: the goals kept are the last read)
    projects: Tuple[Tuple[str, str], ...] = field(default_factory=tuple)      # the board's project names it was read with
    projects_asked_at: Optional[float] = None     # when the names were last asked of the board for a project not known
    unplaced: Tuple[str, ...] = ()   # the project ids rows named that the board's names did not hold then: not asked again within the hour
    # Tickets kept before that a list which came back full did not hold: never drawn (the board may have closed them), kept only so
    # that the stay of one that comes back in the same lane goes on. Empty after a list that was not full: what it lacks has left.
    absent: Tuple[OpenTicket, ...] = ()

    def to_json(self) -> str:
        data = asdict(self)
        return json.dumps(data)

    @classmethod
    def from_json(cls, body: Optional[str]) -> Optional["Kept"]:
        """The kept read, or None when there is none or it is not in the shape this code writes (it is then read again)."""
        if body is None:
            return None
        try:
            data = as_kept(body)
            # Every field without a default must be there, and none this code does not know (the constructor refuses both); one with a
            # default may be missing.
            data["tickets"] = tuple(OpenTicket.from_dict(one) for one in data["tickets"])
            data["absent"] = tuple(OpenTicket.from_dict(one) for one in data.get("absent", ()))
            data["goals"] = tuple((one[0], one[1]) for one in data.get("goals", ()))
            data["projects"] = tuple((one[0], one[1]) for one in data.get("projects", ()))
            data["unplaced"] = tuple(data.get("unplaced", ()))
            return cls(**data)
        except (ValueError, RecursionError, TypeError, KeyError, AttributeError, IndexError):
            return None

    def goal_title(self, goal_id: str) -> str:
        return dict(self.goals).get(goal_id, "")


def _ours(row: Mapping[str, Any], company: str, prefix: str) -> bool:
    """A row of this board (its prefix) and this company (when the row says which)."""
    identifier, named = row.get("identifier"), row.get("companyId")
    return not (isinstance(identifier, str) and not identifier.strip().startswith(prefix + "-")) and not (
        isinstance(named, str) and named != company)


def _words(raw: Any, longest: int = TITLE_MAX) -> str:
    """Words of the board as they are kept: text, without outer whitespace, cut at `longest` characters with a mark; "" for no text."""
    found = raw.strip() if isinstance(raw, str) else ""
    return found if len(found) <= longest else found[:longest].rstrip() + MORE


def _id(raw: Any) -> str:
    """An id of the board as it is kept: as it was sent when it may be used so (wellformed.usable_id) and is no longer than ID_MAX, else ""."""
    return raw if isinstance(raw, str) and len(raw) <= ID_MAX and usable_id(raw) else ""


def _labels(row: Mapping[str, Any]) -> Tuple[str, ...]:
    """The names of the row's labels as they are kept, each once, by name: every lane label, and the first LABELS_MAX of the others."""
    names = set(label_names(row))
    others = sorted({_words(name, LABEL_MAX) for name in names if name and name not in LANE_OF_LABEL})
    return tuple(sorted(lane_labels(names) + tuple(others[:LABELS_MAX])))


def label_id(rows: Sequence[Any], company: str, prefix: str, name: str, limit: int) -> str:
    """The board's id of the label of this name, as a row of this board in the open list carries it; "" when none does (W-J14: a label
    made on the board since the labels were last asked)."""
    for row in rows[:limit]:
        if not isinstance(row, Mapping) or not _ours(row, company, prefix):
            continue
        carried = row.get("labels")
        for one in carried if isinstance(carried, list) else ():
            if isinstance(one, Mapping) and isinstance(one.get("name"), str) and one["name"].strip() == name and _id(one.get("id")):
                return one["id"]
    return ""


def _left_out(dropped: Sequence[Tuple[str, str]], prefix: str) -> int:
    """How many of the rows the board reader left out (Answer.dropped: (id, identifier)) may be this board's: every one but those whose
    identifier says another ticket prefix. Each row counts: the one list holds a ticket once (the label lists overlap, and are counted
    by waiting.dropped_count), and a row that is no object has no name to be told from another by."""
    return sum(1 for _, identifier in dropped if not (identifier.strip() and not identifier.strip().startswith(prefix + "-")))


def unknown_projects(rows: Sequence[Any], company: str, prefix: str, names: Mapping[str, str], limit: int = OPEN_LIMIT) -> set:
    """The board projects rows of this board name whose names are not known: the one case a read asks the board for the names. Of the
    rows `read` reads (the first `limit`)."""
    return {row["projectId"] for row in rows[:limit] if isinstance(row, Mapping) and _ours(row, company, prefix) and _id(row.get("projectId"))
            and row["projectId"] not in names}


def ask_projects(unknown: Collection[str], previous: Optional[Kept], now: float, recheck_s: float) -> bool:
    """Whether the board's project names are asked now: a row names a project not known that was not already unknown at the last ask, or
    that ask is `recheck_s` old (a project the board never names, such as one archived, costs one call an hour, not one a read)."""
    if not unknown:
        return False
    if previous is None or previous.projects_asked_at is None or now - previous.projects_asked_at >= recheck_s:
        return True
    return bool(set(unknown) - set(previous.unplaced))


def goals_from(rows: Sequence[Any], company: str) -> Tuple[Tuple[str, str], ...]:
    """(id, title) of each goal of this company, once each: a goal whose id cannot be used, or that names another company, is not kept.
    A goal with no title is named by its id. The first GOALS_MAX of them."""
    found, seen = [], set()
    for row in rows:
        if len(found) >= GOALS_MAX:
            break
        if not isinstance(row, Mapping) or not _id(row.get("id")) or row["id"] in seen:
            continue
        named = row.get("companyId")
        if isinstance(named, str) and named != company:
            continue
        seen.add(row["id"])
        found.append((row["id"], _words(row.get("title")) or row["id"]))
    return tuple(found)


def _waited(lane_since: float, updated: Optional[float]) -> float:
    return min(updated, lane_since) if updated is not None else lane_since


def read(rows: Sequence[Any], dropped: Sequence[Tuple[str, str]], *, company: str, prefix: str, planning_project_id: str,
         agents: Mapping[str, str], previous: Optional[Kept], began: float, waiting: Mapping[str, Tuple[str, Optional[float], bool]],
         goals: Tuple[Tuple[str, str], ...], goals_problem: str, projects: Mapping[str, str], limit: int = OPEN_LIMIT,
         projects_asked_at: Optional[float] = None, unplaced: Collection[str] = ()) -> Kept:
    """What one read keeps. `rows` and `dropped`: the board's answer to the open list (Answer.value, Answer.dropped); `planning_project_id`:
    the Planning project's id as the kept list has it (its tab); `agents`: agent id -> name; `previous`: the read kept before (its stays and runs carry
    over); `began`: when this read began; `waiting`: ticket id -> (the lane today's page has it waiting in, the time it shows the wait
    from, whether that is "at least"), for the tickets in a W-H10 stay; `limit`: how many rows were asked for, and the most that are read."""
    remembered = previous.tickets + previous.absent if previous is not None else ()
    before: Dict[str, OpenTicket] = {}
    for one in remembered:                                          # the list's own first: the latest seen
        before.setdefault(one.id, one)
    found, seen = [], set()
    unreadable = _left_out(dropped, prefix)
    for row in rows[:limit]:
        if not isinstance(row, Mapping):
            unreadable += 1
            continue
        if not _ours(row, company, prefix):
            continue
        identifier, issue_id, status = _id(row.get("identifier")), _id(row.get("id")), row.get("status")
        if not identifier or not issue_id or not isinstance(status, str) or not is_ticket_name(identifier, prefix):
            unreadable += 1                     # W-J7: an identifier that is not a ticket name could share a section key with another
            continue
        project_id = _id(row.get("projectId"))
        if status not in OPEN_STATUSES and status not in CLOSED_STATUSES:
            unreadable += 1                     # W-J5 fix-1: a status the board has not is a row that could not be read, and is said
            continue
        if status not in OPEN_STATUSES or issue_id in seen:
            continue
        seen.add(issue_id)
        labels = _labels(row)
        blockers, blocker = blockers_of(row)
        assignee = _id(row.get("assigneeAgentId"))
        holder = _words(agents.get(assignee, "")) if assignee else ""
        lane = lane_of(labels, status, blockers, holder)
        run_active = row.get("activeRun") is not None
        earlier = before.get(issue_id)
        if earlier is not None and earlier.lane == lane:
            # Never later than this read: a sighting made by a clock since set back would show a wait of less than nothing.
            since, updated = min(earlier.lane_since, began), earlier.lane_updated
        else:
            since, updated = began, parse_time(row.get("updatedAt"))
        run_seen = min(earlier.run_seen_at, began) if earlier is not None and earlier.run_seen_at is not None else None
        waited, at_least = _waited(since, updated), True
        shown = waiting.get(issue_id)
        if shown is not None and shown[0] == lane and shown[1] is not None:
            waited, at_least = shown[1], shown[2]
        found.append(OpenTicket(
            id=issue_id, identifier=identifier, title=_words(row.get("title")) or identifier, project_id=project_id, status=status,
            assignee_id=assignee, holder=holder, labels=labels, blockers=blockers, blocker=blocker,
            goal=_id(row.get("goalId")), run_active=run_active, run_seen_at=began if run_active else run_seen,
            lane=lane, lane_since=since, lane_updated=updated, waited_from=waited, at_least=at_least,
            tab=tab_rules.tab_of(project_id, projects.get(project_id, ""), planning_project_id),
            started=(row.get("startedAt") is not None) if "startedAt" in row else None, child=child_of(row)))
    came = len(rows) + len(dropped)
    full = came >= limit
    # A full list says of no ticket that it left: those kept before and not in it are remembered (the latest seen first, as many as a list).
    absent = tuple(one for one in before.values() if one.id not in seen)[:limit] if full else ()
    placed = {one.project_id for one in found}
    return Kept(company=company, tickets=tuple(found), came=came, full=full, unreadable=unreadable,
                goals=tuple(goals), goals_problem=goals_problem,
                projects=tuple(sorted((project_id, _words(name)) for project_id, name in projects.items() if project_id in placed)),
                projects_asked_at=projects_asked_at, unplaced=tuple(sorted(unplaced)), absent=absent)


def nobody_holds(row: Mapping[str, Any]) -> Optional[bool]:
    """W-J17: whether a board row says nobody holds the ticket, by the Archive's rule for its agent (archive.holder_of: null or blank text
    is nobody; no key, or not text, does not say) and with no person assigned (`assigneeUserId` text that is not blank is somebody;
    anything else is no person). True: nobody; False: somebody; None: the row does not say, taken as held."""
    agent = holder_of(row)
    if agent is None:
        return None
    person = row.get("assigneeUserId")
    return not agent and not (isinstance(person, str) and person.strip())


def unheld(rows: Sequence[Any], limit: int) -> Tuple[str, ...]:
    """W-J17: the ids of the rows of an open list that SAY nobody holds them (nobody_holds), for the store to keep beside the read
    (store.save_open). Not a field of the kept ticket: the version before refuses a kept ticket with a field it does not know, and a
    rollback would start every lane stay afresh."""
    return tuple(sorted({_id(row.get("id")) for row in rows[:limit] if isinstance(row, Mapping) and nobody_holds(row) is True} - {""}))


# W-J7: the line the board cycle writes in a ticket cut from a planning ticket (the framework's commit): `Cut from <identifier>`, alone on
# its line, with whitespace around it and a full stop after it tolerated. Only the first CUT_FROM_SCAN characters of a description are
# looked at (the live board cuts a list row's description at 1,200).
_CUT_FROM = re.compile(r"^[ \t]*Cut from[ \t]+(\S+?)[ \t]*\.?[ \t]*\r?$", re.MULTILINE)
CUT_FROM_SCAN = 20000


def cut_from(rows: Sequence[Any], limit: int, company: str, prefix: str) -> Tuple[Tuple[str, str], ...]:
    """W-J7: (ticket id, the planning ticket it was cut from) for each row of this board, of the first `limit`, whose description holds a
    `Cut from <identifier>` line naming an identifier of this board (ticket_links.is_identifier); the first such line. For the store to keep
    beside the read (store.save_open), as `unheld`: not a field of the kept ticket."""
    found: Dict[str, str] = {}
    for row in rows[:limit]:
        if not isinstance(row, Mapping) or not _ours(row, company, prefix) or not _id(row.get("id")):
            continue
        description = row.get("description")
        if not isinstance(description, str) or "Cut from" not in description:
            continue
        for line in _CUT_FROM.finditer(description[:CUT_FROM_SCAN]):
            if is_identifier(line.group(1), prefix):
                found.setdefault(row["id"], line.group(1))
                break
    return tuple(sorted(found.items()))


def child_of(row: Mapping[str, Any]) -> Optional[str]:
    """The open child the row's `blockerAttention` names (reason `active_child`, counted): its identifier when it reads as a ticket's
    (wellformed.ticket_name), else ""; None when the row says no open child is what holds it."""
    attention = row.get("blockerAttention")
    if not isinstance(attention, Mapping) or attention.get("reason") != "active_child":
        return None
    count = attention.get("unresolvedBlockerCount")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return None
    return ticket_name(attention.get("sampleBlockerIdentifier"))


def version_part(kept: Optional[Kept], phase: str = "") -> Any:
    """What of a kept read moves the view's version (W-H7's /view/version): every ticket's lane and what its card would say, the list's
    fullness and counts, the goals. Never a time that a read moves by itself (when a run was last seen, the read's own time). W-J6:
    narrowed to a phase (a kept goal's id), only the tickets in it, and how many rows came only when that is drawn (a full list): a
    ticket outside the phase that arrives, leaves or changes does not move a narrowed page's version."""
    if kept is None:
        return None
    tickets = kept.tickets if not phase else tuple(one for one in kept.tickets if one.goal == phase)
    return (tuple((one.id, one.identifier, one.title, one.project_id, one.status, one.assignee_id, one.holder, one.labels, one.blockers,
                   one.blocker, one.goal, one.run_active, one.lane, one.lane_since, one.waited_from, one.at_least, one.tab, one.child)
                  for one in tickets),
            kept.came if not phase or kept.full else None, kept.full, kept.unreadable, kept.goals)


@functools.lru_cache(maxsize=8)
def _parsed(body: str) -> Optional[Kept]:
    """W-J12: a kept body parsed once (a request reads it for the board, the poll's version and the team rounds alike). Kept is frozen:
    the one value is shared. Keyed by the body itself, so a new read is parsed anew."""
    return Kept.from_json(body)


def kept_of(project: "Project") -> Optional[Kept]:
    """What W-J5 draws the lanes from: the project's kept read, or None while nothing usable is kept, the kept list is a key's refusal, or what is kept is of another company than the registration's (a changed registration: read again). Of what is kept,
    only the tickets of the registration's ticket prefix as it is now (changed since the read: the others are another board's)."""
    from . import waiting as waiting_rules
    listed = project.store.load_list()
    snapshot = waiting_rules.snapshot_of(listed.body if listed else None)
    if snapshot is None or snapshot.refusal:
        return None
    row = project.store.load_open()
    found = _parsed(row.body) if row is not None and row.body is not None else None
    registered = project.registration.board
    if found is None or found.company != registered.company:
        return None
    ours = tuple(one for one in found.tickets if one.identifier.startswith(registered.ticket_prefix + "-"))
    return found if len(ours) == len(found.tickets) else replace(found, tickets=ours)
