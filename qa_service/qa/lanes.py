"""The lanes' tickets (W-J4, behind the `lanes` switch): what the service keeps of a project's open tickets, labelled or not, and of its
company's goals, read in one list call and one goals call a refresh. Nothing here is drawn: W-J5 draws the lanes from it.

Decides only (but `kept_of`, which reads the project's store): no request, no clock. Times are epoch seconds and are passed in.

- **One list for the company.** `GET companies/<id>/issues?status=<OPEN_STATUSES>&limit=<OPEN_LIMIT>`: every open ticket, labelled or
  not. A list that comes back as long as its limit is kept as `full`, with how many came (`came`). The per-label lists are read as
  before: this list adds to them (README "What an open page costs the board").
- **What is kept per ticket** (`OpenTicket`), from the list row and nothing else: its id, identifier and title; its board project
  (`projectId`); `status`; its assignee (`assigneeAgentId`) and that agent's name from the agents the board step reads (`Snapshot.agents`);
  its labels' names; the open blockers and the one named (`blockerAttention`, waiting._blockers: a count whose reason is a blocked-by
  link, `active_dependency`, and `sampleBlockerIdentifier` only in a ticket name's shape); its goal (`goalId`); whether a run is active
  (`activeRun` not null: its fields are unseen on a live board, so nothing else of it is read); the latest read of this service that saw a
  run active on it (`run_seen_at`: the row cannot say when a run last touched a ticket, nor whether one ever did); its lane (`lane_of`, the
  spec's table) and how long it has been there.
- **How long in its lane** is the service's own first sighting of the ticket in that lane (`lane_since`, the read's start, like a W-H10
  stay), kept while each read shows it in the same lane, begun again when a read shows it in another or after it left the list. Shown
  as "at least" from the row's `updatedAt` as it stood at that sighting, never later than the sighting (W-H12: a ticket first seen now has
  not waited "less than a minute"; entering a lane changes the ticket, so `updatedAt` is no earlier than the entry). A ticket that changed
  lane and back between two reads is one stay to the service. A ticket that today's page shows waiting in a round (a W-H10 stay: fdr_qa_1,
  fdr_qa_2, fdr_question, fdr_start), in the lane of that round, shows the wait today's page shows.
- **Whose.** The list is the company's; the store is the project's: a row is kept when its identifier has the registration's ticket
  prefix and its `companyId` (when it says one) is the registration's company. Every such open ticket is kept, in the tab today's view
  gives a labelled ticket (`tabs.tab_of`): the Planning tab, its board project's own, or the unknown tab for one with no project or a
  project the board gives no name. Two registrations of one company (one prefix) keep the same tickets: each shows in both.
- **Malformed rows** (W-H12): a row the board reader left out (`Answer.dropped`), or with no identifier, or a status that is not text, is
  dropped and counted in `unreadable`. Text is made well-formed where it enters (board_http, W-H14).
"""
from __future__ import annotations

import json
from dataclasses import MISSING, asdict, dataclass, field, fields
from typing import TYPE_CHECKING, Any, Collection, Dict, Mapping, Optional, Sequence, Tuple

from . import tabs as tab_rules
from .times import parse_time
from .waiting import _blockers, _label_names, _text, dropped_count
from .wellformed import as_kept, usable_id

if TYPE_CHECKING:
    from .registry import Project

SWITCH = "lanes"
# The statuses of an open ticket, as the board's list is asked for them (read on the live board, 2026-12-10).
OPEN_STATUSES = ("todo", "in_progress", "blocked", "backlog", "in_review")
# The most rows the one list is asked for. A live row is about 5.3 KB (29 rows, 153 KB, read 2026-12-10): 500 rows are about 2.6 MB,
# under the 4 MB a board answer may be (transport.MAX_BODY_BYTES). A list that comes back this long is kept as full.
OPEN_LIMIT = 500

NOT_STARTED, BLOCKED, IN_PROGRESS, QA, IN_REVIEW, ACCEPTANCE = "not_started", "blocked", "in_progress", "qa", "in_review", "acceptance"
LANES = (NOT_STARTED, BLOCKED, IN_PROGRESS, QA, IN_REVIEW, ACCEPTANCE)
# Whose a ticket is: its assignee's name on the board (the spec, "Whose a ticket is").
REFACTOR, LEAD = "FW_Refactor_Developer", "FW_Paperclip_Lead"
BUILDERS = ("FW_Parallel_Developer", "FW_Orchestrator")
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

    @property
    def is_stopped(self) -> bool:
        return stopped(self.labels, self.status, self.blockers)

    @property
    def lane_labels(self) -> Tuple[str, ...]:
        return lane_labels(self.labels)

    @property
    def several_lane_labels(self) -> bool:
        return len(self.lane_labels) > 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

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

    def to_json(self) -> str:
        data = asdict(self)
        data["tickets"] = [one.to_dict() for one in self.tickets]
        return json.dumps(data)

    @classmethod
    def from_json(cls, body: Optional[str]) -> Optional["Kept"]:
        """The kept read, or None when there is none or it is not in the shape this code writes (it is then read again)."""
        if body is None:
            return None
        try:
            data = as_kept(body)
            # Every field without a default must be there, and none this code does not know; one with a default may be missing.
            if not isinstance(data, dict) or not _required(cls) <= set(data) <= {one.name for one in fields(cls)}:
                return None
            data["tickets"] = tuple(OpenTicket.from_dict(one) for one in data["tickets"])
            data["goals"] = tuple((one[0], one[1]) for one in data.get("goals", ()))
            data["projects"] = tuple((one[0], one[1]) for one in data.get("projects", ()))
            data["unplaced"] = tuple(data.get("unplaced", ()))
            return cls(**data)
        except (ValueError, RecursionError, TypeError, KeyError, AttributeError, IndexError):
            return None

    def goal_title(self, goal_id: str) -> str:
        return dict(self.goals).get(goal_id, "")


def _required(cls) -> set:
    return {one.name for one in fields(cls) if one.default is MISSING and one.default_factory is MISSING}


def _ours(row: Mapping[str, Any], company: str, prefix: str) -> bool:
    """A row of this board (its prefix) and this company (when the row says which)."""
    identifier, named = row.get("identifier"), row.get("companyId")
    return not (isinstance(identifier, str) and not identifier.strip().startswith(prefix + "-")) and not (
        isinstance(named, str) and named != company)


def unknown_projects(rows: Sequence[Any], company: str, prefix: str, names: Mapping[str, str]) -> set:
    """The board projects rows of this board name whose names are not known: the one case a read asks the board for the names."""
    return {row["projectId"] for row in rows if isinstance(row, Mapping) and _ours(row, company, prefix) and usable_id(row.get("projectId"))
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
    A goal with no title is named by its id."""
    found, seen = [], set()
    for row in rows:
        if not isinstance(row, Mapping) or not usable_id(row.get("id")) or row["id"] in seen:
            continue
        named = row.get("companyId")
        if isinstance(named, str) and named != company:
            continue
        seen.add(row["id"])
        found.append((row["id"], _text(row.get("title")) or row["id"]))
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
    from, whether that is "at least"), for the tickets in a W-H10 stay."""
    before = {one.id: one for one in previous.tickets} if previous is not None else {}
    found, seen = [], set()
    unreadable = dropped_count(dropped, prefix)
    for row in rows:
        if not isinstance(row, Mapping) or not _ours(row, company, prefix):
            continue
        identifier, issue_id, status = row.get("identifier"), row.get("id"), row.get("status")
        if not usable_id(identifier) or not usable_id(issue_id) or not isinstance(status, str):
            unreadable += 1
            continue
        project_id = row.get("projectId") if usable_id(row.get("projectId")) else ""
        if status not in OPEN_STATUSES or issue_id in seen:
            continue
        seen.add(issue_id)
        labels = tuple(sorted(set(_label_names(row))))
        blockers, blocker = _blockers(row)
        assignee = row.get("assigneeAgentId") if usable_id(row.get("assigneeAgentId")) else ""
        holder = agents.get(assignee, "") if assignee else ""
        lane = lane_of(labels, status, blockers, holder)
        run_active = row.get("activeRun") is not None
        earlier = before.get(issue_id)
        if earlier is not None and earlier.lane == lane:
            since, updated = earlier.lane_since, earlier.lane_updated
        else:
            since, updated = began, parse_time(row.get("updatedAt"))
        waited, at_least = _waited(since, updated), True
        shown = waiting.get(issue_id)
        if shown is not None and shown[0] == lane and shown[1] is not None:
            waited, at_least = shown[1], shown[2]
        found.append(OpenTicket(
            id=issue_id, identifier=identifier, title=_text(row.get("title")) or identifier, project_id=project_id, status=status,
            assignee_id=assignee, holder=holder, labels=labels, blockers=blockers, blocker=blocker,
            goal=row["goalId"] if usable_id(row.get("goalId")) else "", run_active=run_active,
            run_seen_at=began if run_active else (earlier.run_seen_at if earlier is not None else None),
            lane=lane, lane_since=since, lane_updated=updated, waited_from=waited, at_least=at_least,
            tab=tab_rules.tab_of(project_id, projects.get(project_id, ""), planning_project_id),
            started=(row.get("startedAt") is not None) if "startedAt" in row else None))
    came = len(rows) + len(dropped)
    return Kept(company=company, tickets=tuple(found), came=came, full=came >= limit, unreadable=unreadable,
                goals=tuple(goals), goals_problem=goals_problem, projects=tuple(sorted(projects.items())),
                projects_asked_at=projects_asked_at, unplaced=tuple(sorted(unplaced)))


def version_part(kept: Optional[Kept]) -> Any:
    """What of a kept read moves the view's version (W-H7's /view/version): every ticket's lane and what its card would say, the list's
    fullness and counts, the goals. Never a time that a read moves by itself (when a run was last seen, the read's own time)."""
    if kept is None:
        return None
    return (tuple((one.id, one.identifier, one.title, one.project_id, one.status, one.assignee_id, one.holder, one.labels, one.blockers,
                   one.blocker, one.goal, one.run_active, one.lane, one.lane_since, one.waited_from, one.at_least, one.tab)
                  for one in kept.tickets),
            kept.came, kept.full, kept.unreadable, kept.goals)


def kept_of(project: "Project") -> Optional[Kept]:
    """What W-J5 draws the lanes from: the project's kept read, or None while the switch is off, nothing usable is kept, the kept list is a
    key's refusal, or what is kept is of another company than the registration's (a changed registration: read again)."""
    from . import switches, waiting as waiting_rules
    if not switches.is_on(project, SWITCH):
        return None
    listed = project.store.load_list()
    snapshot = waiting_rules.snapshot_of(listed.body if listed else None)
    if snapshot is None or snapshot.refusal:
        return None
    row = project.store.load_open()
    found = Kept.from_json(row.body if row else None)
    return found if found is not None and found.company == project.registration.board.company else None
