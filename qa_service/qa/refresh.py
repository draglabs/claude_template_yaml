"""Reads a project's board, its apps and its git host, and keeps what it found.

This is the only place reads go out side by side: the tickets' comments, with the project names and
the agents, in one wave; the apps' status addresses; the git host's compare reads and pull-request lists. One read at a time per
project. An open page is drawn from what is kept and the read happens behind it; with no list kept, the first
open reads in the request, under a deadline. No page's request reaches the git host: the status page's compare reads and the view's pull-request lists are read behind it.
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor
import json
from dataclasses import asdict, replace
from typing import Any, Callable, Collection, ContextManager, Dict, Iterator, List, Mapping, Optional, Set, Tuple

from . import accepted, archive, comment_reads, fresh, lanes, planning, presses, pressed, pulls, redact, release_follow, release_read, releases, settle, stays, waiting
from .appsite import DEV, PRODUCTION
from .answer import Answer, Deadline
from .board import Board, Identity
from . import switches
from .registry import Project, releases_of
from . import statuses
from .services import Services
from .waiting import Accepted, Snapshot

log = logging.getLogger("qa")

# A read of the board behind a page may take this long altogether; the first open, which a person waits on, less.
BEHIND_BUDGET_S = 30
FIRST_OPEN_BUDGET_S = 12
# The most reads of one wave.
AT_ONCE = 6
# A board failure is not tried again for this long: opens in the meantime would each hold a thread up to the first-open budget.
RETRY_AFTER_FAILURE_S = 10
# A label's id is asked of the board again after this long when nothing was found with the kept one, or a wanted label is missing.
LABELS_RECHECK_S = 3600
# The labels the service wants the ids of: those it asks the board for, and those whose absence from the kept map is a reason to ask again.
WANTED_LABELS = tuple(waiting.LABELS) + (accepted.LABEL, planning.LABEL, waiting.START_LABEL)
# A commit count is kept this long (the specification: ten minutes), and a failed read is not repeated sooner than the retry.
AHEAD_KEPT_S = 600
AHEAD_RETRY_S = 60
# A repo's pull requests, and the branch the board holds for a ticket, are kept as long as a commit count is, and a failure is retried as soon.
PULLS_KEPT_S = AHEAD_KEPT_S
PULLS_RETRY_S = AHEAD_RETRY_S
BRANCH_KEPT_S = AHEAD_KEPT_S
BRANCH_RETRY_S = AHEAD_RETRY_S
BRANCH_MAX = 200
# What a page's read does. The "runs" step reads the board's runs only while a pressed ticket has a section; with none
# it makes no call. The status page adds the accepted tickets and the git host's commit counts; the view adds the pull requests, behind
# its page. No page's request reaches the git host. A first
# open, which a person waits on, reads only the board and the apps in the request: the runs are read behind it.
FIRST_OPEN_STEPS = ("board", "apps")
PAGE_STEPS = ("board", "runs", "apps")
# The view alone adds "pulls": the pull requests of each ticket, read behind its page and never in its request.
VIEW_STEPS = PAGE_STEPS + ("pulls",)
STATUS_PAGE_STEPS = PAGE_STEPS + ("accepted", "git")
# The Release Manager's steps: what the git host says about each tab ("release") and where a release in flight has got to ("follow").
# Neither is in a step list of the view or the status page, which never reach them.
RELEASE_PAGE_STEPS = ("board", "apps", "accepted", "release", "follow")
FOLLOW_STEPS = ("apps", "follow")
# The Archive (W-H11) is its own step, asked for only by a page that shows an Archive, by a note sent from it, or by a rundown opened in it:
# never part of a step list above, so a view with the Archive closed (or its switch off) reads nothing of it.
ARCHIVE_STEPS = ("archive",)
# W-J4, behind the `lanes` switch: the company's open tickets and its goals, a step of the view's read (view_steps) and the poll's, last, so
# a slow or dead board for it takes nothing from the steps before it. Never in a first open's request, never on the status page.
LANES_STEPS = ("lanes",)
ALL_STEPS = ("board", "runs", "apps", "accepted", "git", "pulls", "release", "follow", "archive", "lanes")
# A release in flight is followed this often, off any page, until it is live, failed or no longer followed.
FOLLOW_EVERY_S = 30

NOT_ONE_COMPANY = ("The board key for this project reaches more than one company, so the view does not use it "
                   "and shows nothing from the board.")
INSTANCE_ADMIN = "The board key for this project is an instance admin's, so the view does not use it and shows nothing from the board."
OTHER_COMPANY = ("The board key for this project does not reach this project's company, so the view does not use it "
                 "and shows nothing from the board.")


def view_steps(project: Project) -> Tuple[str, ...]:
    """The view's steps: VIEW_STEPS, and the lanes' read while the `lanes` switch is on (off: exactly VIEW_STEPS)."""
    return VIEW_STEPS + (LANES_STEPS if switches.is_on(project, lanes.SWITCH) else ())


def key_refusal(identity: Identity, company: str) -> str:
    """The one-company rule: why a key that says it is `identity` is not used for `company`, or "" when it may be."""
    return (INSTANCE_ADMIN if identity.instance_admin else NOT_ONE_COMPANY if len(identity.company_ids) != 1
            else OTHER_COMPANY if identity.company_ids[0] != company else "")


def read_board(board: Board, company: str, prefix: str, previous: Optional[Snapshot], now: float,
               planning_project: str = "", reads: Optional[comment_reads.Reads] = None,
               seen: Optional[List[stays.Seen]] = None, ask_labels: bool = False) -> Answer[Snapshot]:
    """One read: who the key is, then the labels' tickets side by side, then everything about them in one wave.
    `planning_project` is the name of the board's Planning project. With `reads`, a ticket's comments are read only when
    comment_reads says so; the kept ones are used otherwise, and what was read or used is left in `reads.fresh`. What the label lists
    showed is appended to `seen`, for the stays (qa/stays.py): the tickets it returns carry none until they are stamped on. W-J1: fdr_start
    is one more wanted label, its list is read beside the others, and its tickets are drawn Not started. `ask_labels`: the labels are asked
    now whatever their age (W-J14: a list kept without fdr_start by a service started on it, or a label of that name the open list showed)."""
    who = board.who_am_i()
    if not who.ok:
        return Answer(problem=who.problem, status=who.status)
    refusal = key_refusal(who.value, company)
    if refusal:
        return Answer(value=Snapshot(labels={}, projects={}, refusal=refusal))

    kept = previous if previous and not previous.refusal else None
    labels = dict(kept.labels) if kept else {}
    labels_at = kept.labels_at if kept else 0.0
    stale = now - labels_at >= LABELS_RECHECK_S
    asked = False
    confirmed: Set[str] = set()       # the labels whose ids this read had from the board itself
    usable = kept is not None and all(n in labels for n in waiting.LABELS)     # the kept ids still find the waiting tickets
    if kept is None or labels_at == 0.0 or ask_labels or (stale and not all(n in labels for n in WANTED_LABELS)):
        found = _labels(board)
        if usable:
            # Never drop ids the kept map holds: the answer is merged into it, and one that fails, or lacks a waiting label, is
            # not an ask that counts for more than the next recheck period (`labels_at` is kept with the list, across requests
            # and restarts). No sentence is shown: the list is not stale for want of it.
            if found.ok:
                labels, confirmed = _merged(labels, found.value), set(found.value)
            if not found.ok or not all(n in found.value for n in waiting.LABELS):
                log.warning("the board's labels could not be used in full; the kept ids are used")
            labels_at, asked = now, True
        elif found.ok:
            labels, labels_at, asked, confirmed = found.value, now, True, set(found.value)
        else:
            return found
    rows = _rows(board, labels)
    if not asked and stale and rows.ok and not all(rows.value.get(name) for name in stays.LABELS + (stays.START_LABEL,)):
        # A list that came back empty: a label recreated on the board has a new id and the kept one finds nothing, and an empty list ends
        # a stay only when its label's id is the board's own (qa/stays.py). Ask the board again, but not on every such read: once an hour.
        fresh = _labels(board)
        labels_at = now
        confirmed = set(fresh.value) if fresh.ok else confirmed
        merged = _merged(labels, fresh.value) if fresh.ok else labels
        if merged != labels:
            labels, rows = merged, _rows(board, merged)
    if not rows.ok:
        return Answer(problem=rows.problem, status=rows.status)
    qa_rows = [row for name, listed in rows.value.items() if name not in (planning.LABEL, waiting.START_LABEL) for row in listed]
    start_rows = list(rows.value.get(waiting.START_LABEL, []))
    planning_rows = list(rows.value.get(planning.LABEL, []))
    if seen is not None:
        # An empty list is trusted to mean "nothing carries it" only for a label whose id this read had from the board: a kept id of a
        # label made again on the board finds nothing until it is asked again.
        seen.append(stays.seen_in(rows.value, prefix, confirmed))

    wanted = waiting.wanted_rows(qa_rows, prefix)
    names = dict(kept.projects) if kept else {}
    agents_kept = dict(kept.agents) if kept else {}
    wants_planning = planning.LABEL in labels
    unknown = {row.get("projectId") for row in wanted + start_rows if isinstance(row.get("projectId"), str) and row.get("projectId") not in names}
    need_projects = bool(unknown) or (wants_planning and _project_id(names, planning_project) == "")

    def planned(project_names, agent_ids):
        """The planning rows that go by the project id and the Strategist's id these names give."""
        if not wants_planning:
            return []
        return planning.select(planning_rows, _project_id(project_names, planning_project), agent_ids.get(planning.STRATEGIST, ""), prefix)

    early = planned(names, agents_kept)

    def ask(pool, row, newest):
        """A ticket's comments: the kept ones when they need not be read, else a read (a future)."""
        kept = reads.reuse(row, newest) if reads is not None else None
        return kept if kept is not None else pool.submit(board.comments, row["id"], newest)

    def got(row, newest, asked):
        if isinstance(asked, Answer):
            return asked
        answer = asked.result()
        return reads.read(row, newest, answer) if reads is not None else answer

    with ThreadPoolExecutor(max_workers=max(1, min(AT_ONCE, len(wanted) + len(early) + 2))) as pool:
        comments = {row["id"]: (row, ask(pool, row, waiting.COMMENTS_READ)) for row in wanted}
        early_comments = {row["id"]: (row, ask(pool, row, planning.COMMENTS_READ)) for row in early}
        later_projects = pool.submit(board.projects) if need_projects else None
        later_agents = pool.submit(board.agents)
        comments = {key: got(row, waiting.COMMENTS_READ, asked) for key, (row, asked) in comments.items()}
        planning_comments = {key: got(row, planning.COMMENTS_READ, asked) for key, (row, asked) in early_comments.items()}
        projects_answer = later_projects.result() if later_projects else None
        agents = later_agents.result()
    if projects_answer is not None and projects_answer.ok:
        names = dict(projects_answer.value)
    agent_ids = _agent_ids(agents.value) if agents.ok else agents_kept
    final = planned(names, agent_ids)
    for row in final:        # the names were not known beforehand: the comments of the tickets they select, now
        if row["id"] not in planning_comments:
            kept = reads.reuse(row, planning.COMMENTS_READ) if reads is not None else None
            if kept is None:
                kept = board.comments(row["id"], planning.COMMENTS_READ)
                kept = reads.read(row, planning.COMMENTS_READ, kept) if reads is not None else kept
            planning_comments[row["id"]] = kept
    planning_problem = ""
    if wants_planning and _project_id(names, planning_project) == "":
        planning_problem = ("The board has no project named %s, so the planning tickets cannot be shown." % planning_project
                            if projects_answer is None or projects_answer.ok else
                            "The board's projects could not be read, so the planning tickets cannot be shown: %s" % projects_answer.problem)
    tickets, unreadable = waiting.tickets_from(qa_rows, comments, names, prefix)
    if start_rows:
        starting, unread = waiting.start_tickets_from(start_rows, names, prefix, {one.id for one in tickets})
        tickets, unreadable = tickets + starting, unreadable + unread
    commit, late = waiting.framework_of(agents.value) if agents.ok else ("", ())
    return Answer(value=Snapshot(
        labels=labels, projects=names, tickets=tuple(tickets), unreadable=unreadable + waiting.dropped_count(rows.dropped, prefix),
        framework_commit=commit, framework_late=late,
        framework_problem="" if agents.ok else agents.problem, labels_at=labels_at,
        agents=agent_ids,
        planning=tuple(planning.tickets_from(final, planning_comments, agent_ids.get(planning.STRATEGIST, ""))),
        planning_project_id=_project_id(names, planning_project), planning_problem=planning_problem))


# The lane of each round of today's page: a ticket shown waiting in it, and in that lane, shows the wait today's page shows (W-J4).
_LANE_OF_ROUND = {waiting.FIRST: lanes.QA, waiting.SECOND: lanes.ACCEPTANCE, waiting.START: lanes.NOT_STARTED}


def _waiting_lanes(snapshot: Snapshot) -> Dict[str, Tuple[str, Optional[float], bool]]:
    """Ticket id -> (the lane of the round today's page has it waiting in, the time its wait is shown from, whether that is "at least")."""
    found = {one.id: (_LANE_OF_ROUND[one.round], one.waiting_since, one.waited_at_least) for one in snapshot.tickets}
    for one in snapshot.planning:
        found.setdefault(one.id, (lanes.BLOCKED, one.since or None, one.waited_at_least))
    return found


def _project_id(names: Dict[str, str], wanted: str) -> str:
    """The id of the board project with this name; "" when none is known."""
    return next((project_id for project_id, name in names.items() if name == wanted), "") if wanted else ""


def _agent_ids(agents) -> Dict[str, str]:
    """Agent name to id, from the rows that carry both."""
    found: Dict[str, str] = {}
    for row in agents:
        name, agent_id = row.get("name"), row.get("id")
        if isinstance(name, str) and isinstance(agent_id, str) and name.strip() and agent_id.strip():
            found.setdefault(name.strip(), agent_id.strip())
    return found


def _labels(board: Board) -> Answer:
    answered = board.labels()
    if not answered.ok:
        return Answer(problem=answered.problem, status=answered.status)
    return Answer(value={name: answered.value[name] for name in WANTED_LABELS if name in answered.value})


def _merged(kept: Dict[str, str], found: Dict[str, str]) -> Dict[str, str]:
    """A complete answer (it carries every waiting label) replaces the kept ids, so a label deleted on the board is forgotten.
    An incomplete one is merged over them: a label it carries is updated or added, one it lacks keeps its kept id (a press
    refused for a bad id forgets ids by its own path)."""
    return dict(found) if all(n in found for n in waiting.LABELS) else {**kept, **found}


def _rows(board: Board, labels: Dict[str, str]) -> Answer:
    """The tickets carrying each waiting label, and those carrying the planning label and fdr_start, side by side: label
    name -> its whole list (a list too large to read fails, so one that is read is whole). A label with no id kept is not read and is not in
    the answer."""
    names = [name for name in tuple(waiting.LABELS) + (planning.LABEL, waiting.START_LABEL) if name in labels]
    if not names:
        return Answer(value={})           # a board with none of the labels made yet has nothing waiting
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        answers = list(pool.map(lambda name: board.issues_with_label(labels[name]), names))
    for one in answers:
        if not one.ok:
            return Answer(problem=one.problem, status=one.status)
    return Answer(value={name: list(one.value) for name, one in zip(names, answers)}, dropped=tuple(d for one in answers for d in one.dropped))


def read_accepted(board: Board, prefix: str, snapshot: Snapshot, board_projects: Collection[str],
                  rows: Optional[List[Mapping[str, Any]]] = None) -> Answer[Tuple[Accepted, ...]]:
    """The tickets that are done or carry lead_review, for the status page: the two reads side by side, then the
    names of any board project not yet known. Only tickets of the registered board projects are kept. A board that
    has no lead_review label (as far as the kept list knows) has only the done tickets to read. `rows`, when given, gets the rows of
    lead_review's list as read (W-H16: tickets in hand, which can show a press landed)."""
    lead = snapshot.labels.get(accepted.LABEL)
    with ThreadPoolExecutor(max_workers=2) as pool:
        label_job = pool.submit(board.issues_with_label, lead) if lead else None
        done_job = pool.submit(board.issues_with_status, accepted.STATUS)
        label_answer, done_answer = (label_job.result() if label_job else None), done_job.result()
    for answer in (label_answer, done_answer):
        if answer is not None and not answer.ok:
            return Answer(problem="the tickets accepted for a release could not be read: %s" % answer.problem, status=answer.status)
    label_rows = list(label_answer.value) if label_answer else []
    if rows is not None:
        rows.extend(one for one in label_rows if isinstance(one, Mapping))
    names = dict(snapshot.projects)
    if accepted.project_ids(label_rows, done_answer.value, prefix) - set(names):
        projects = board.projects()
        if not projects.ok:
            # Without the names, a ticket of a project not yet known could not be placed under an app: say so.
            return Answer(problem="the names of the board's projects could not be read, so some accepted tickets cannot be placed: %s"
                          % projects.problem, status=projects.status)
        names = dict(projects.value)
    return Answer(value=accepted.candidates(label_rows, done_answer.value, prefix, names, set(board_projects)))


def _carries(snapshot: Snapshot, ticket_id: str, round_: str) -> Optional[bool]:
    """Whether the list shows the ticket in that round; None when this read cannot say (the labels, or the planning
    tickets, were not read)."""
    if round_ == presses.START_ROUND:
        if waiting.START_LABEL not in snapshot.labels:
            return None
        return any(one.id == ticket_id and one.round == round_ for one in snapshot.tickets)
    if round_ == presses.PLANNING_ROUND:
        if planning.LABEL not in snapshot.labels or snapshot.planning_problem or not snapshot.planning_project_id:
            return None
        return any(one.id == ticket_id for one in snapshot.planning)
    if not all(name in snapshot.labels for name in waiting.LABELS):
        return None
    return any(one.id == ticket_id and (one.round == round_ or (round_ == waiting.FIRST and one.both_labels)) for one in snapshot.tickets)


def _branch_of(issue: Mapping, secrets) -> Tuple[str, bool]:
    """The branch the board holds for a ticket (`currentExecutionWorkspace.branchName`), redacted then cut, and whether that changed
    it (it is then never compared for equality); ("", False) when it holds none."""
    workspace = issue.get("currentExecutionWorkspace") if isinstance(issue, Mapping) else None
    branch = workspace.get("branchName") if isinstance(workspace, Mapping) else None
    if not isinstance(branch, str):
        return "", False
    short = redact.shorten(branch, secrets, BRANCH_MAX)
    return short, short != branch


def _backed_off(tried_at, problem: str, read_at, now: float, retry_s: float) -> bool:
    """A failed try is not repeated before `retry_s`. Failed means the last try left a sentence, or nothing was ever read; it rests on
    when it was tried, and a failure is always kept with a sentence (NO_WORDS when the host gave none)."""
    return tried_at is not None and now - tried_at < retry_s and (bool(problem) or read_at is None)


NO_WORDS = "the host gave no usable answer"


def _logged(failure: Exception) -> None:
    """The class and where, never the text: it can hold a secret."""
    frame = failure.__traceback__
    while frame.tb_next:
        frame = frame.tb_next
    log.error("refresh failed: %s at %s:%d", type(failure).__name__,
              os.path.basename(frame.tb_frame.f_code.co_filename), frame.tb_lineno)


def _one_ask(ask: Callable[[], Answer], what: str) -> Answer:
    """One outside ask. Whatever it raises becomes that ask's problem and no other ask's: one app's failure never
    leaves another app's answer unkept."""
    try:
        return ask()
    except Exception as failure:
        _logged(failure)
        return Answer(problem="%s failed unexpectedly (%s)" % (what, type(failure).__name__))


class Refresher:
    def __init__(self, services: Services, clock: Callable[[], float],
                 current: Optional[Callable[[Project], Project]] = None,
                 hold: Optional[Callable[[Project], ContextManager]] = None):
        """`current` gives the project as the registry holds it now: a read that began with an earlier object (a key or
        an address was changed since) writes nothing and queues a fresh read. `hold` gives the lock a swap is made under:
        the check and the write are made under it, so a swap cannot come between them. None: nothing is ever swapped."""
        self._services, self._clock, self._current, self._hold = services, clock, current, hold
        self._locks: Dict[str, threading.Lock] = {}
        self._queued: Dict[str, Set[str]] = {}       # steps asked for while a read held the lock
        self._following: Set[str] = set()            # projects with a follow already waiting its turn
        self._polled: Dict[str, float] = {}          # per project, when a page's poll last had a read queued (W-H7)
        # W-J1: the projects whose labels were asked with fdr_start wanted since this process began; until then a list kept without
        # fdr_start (by a service before W-J14) says nothing of it, so the labels are asked at once rather than within the hour.
        self._start_asked: Set[str] = set()
        # W-J14: per project, the id of a label named fdr_start that the open list last showed while no id of it was kept (the label was
        # made on the board since the labels were asked): the labels are asked at the lists' next read, once for that id.
        self._start_seen: Dict[str, str] = {}
        # W-J8: per project and floored step, (when a read of it last began or was claimed, the project's change count then); and per
        # project, how many changes a person waits on (a press, a note sent, a switch, a settle) were marked: a step last begun before the
        # latest change is not under its floor.
        self._begun: Dict[Tuple[str, str], Tuple[float, int]] = {}
        self._changes: Dict[str, int] = {}
        self._freed: Dict[str, float] = {}           # per project, when a change that costs nothing to repeat last lifted the floor
        self._holding: Dict[str, Tuple[str, ...]] = {}     # the steps of the read behind a page that holds a project's lock now
        self._guard = threading.Lock()

    def _lock(self, project: Project) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(project.registration.project, threading.Lock())

    def _swapped(self, project: Project) -> bool:
        """Whether the project was replaced after this read took it up: its results are of the old key and address."""
        return self._current is not None and self._current(project) is not project

    @contextmanager
    def _held(self, project: Project) -> Iterator[bool]:
        """Yields whether the project is still the registry's, with the lock a swap is made under held: what is written
        inside is written for the project as it is, and a swap waits for it."""
        with (self._hold(project) if self._hold is not None else nullcontext()):
            yield not self._swapped(project)

    def _keep_board(self, project: Project, deadline: Deadline) -> None:
        board = self._services.board_for(project, deadline)
        began = self._clock()
        kept = project.store.load_list()
        previous = waiting.snapshot_of(kept.body if kept else None)
        registered = project.registration.board
        now = self._clock()
        # A ticket with a held press has its comments read at every refresh: W-H4 looks for the press's own comment there.
        held = {one.ticket for one in project.store.all_presses() if settle.held_by(one, now)}
        reads = comment_reads.Reads(project.store.load_comment_reads(), held, now)
        seen: List[stays.Seen] = []
        name = project.registration.project
        with self._guard:
            ask = name not in self._start_asked and previous is not None and waiting.START_LABEL not in previous.labels
        answer = read_board(board, registered.company, registered.ticket_prefix, previous, now, registered.planning_project, reads, seen,
                            ask_labels=ask)
        if answer.ok:
            with self._guard:
                self._start_asked.add(name)
        signs = self._read_signs(project, board, answer.value, began) if answer.ok else {}          # reads, so not under the swap lock
        settled = False
        with self._held(project) as current:
            if not current:
                return
            if answer.ok:
                if not answer.value.refusal:
                    # The stays first, then the list stamped with them: a list kept says which stay each ticket is in.
                    answer = Answer(value=stays.stamped(answer.value, project.store.see_stays(seen[0], began)))
                project.store.save_list(self._clock(), answer.value.to_json())
                if not answer.value.refusal:
                    project.store.keep_comment_reads(reads.fresh, set(reads.fresh))
                settled = self._settle_presses(project, answer.value, began, signs)
            else:
                project.store.save_problem(self._clock(), answer.problem)
        if current and answer.ok:
            settled = self._settle_late(project, board) or settled
        if current and answer.ok and settled:
            self.changed(project)       # W-J9: a settle this read made is waited on, as one a request makes: the lists' floor lifts once

    def _held_presses(self, project: Project, snapshot: Snapshot, began: float):
        """The presses this read may speak for: held, or left in flight by a crash, whose round the kept list can speak for, and
        that began before this read did."""
        if snapshot.refusal:
            return []
        now, found = self._clock(), []
        for one in project.store.all_presses():
            if not settle.held_by(one, now):
                continue
            carries = _carries(snapshot, one.ticket, one.round)
            if carries is not None and began >= one.pressed_at:
                found.append((one, carries))
        return found

    def _read_signs(self, project: Project, board: Board, snapshot: Snapshot, began: float) -> Dict[int, settle.Signs]:
        """For each press the read may settle, the signs of its landing: the label from the list just read, and that ticket's comments,
        the label on or gone (one read each, and none when nothing is held; W-H15). A read that failed gives none."""
        signs: Dict[int, settle.Signs] = {}
        for one, carries in self._held_presses(project, snapshot, began):
            # W-J1 fix-1: a held Start that wrote in_progress, its label gone from the list, is judged with the ticket itself in hand (one
            # more read): whether it stands as the press sets it (W-H16) is seen only there, and no later read has a Start ticket in hand.
            in_hand = None if not carries and presses.start_waits(one) == () else carries
            found = _one_ask(lambda: Answer(value=settle.read(board, one, in_hand)), "reading a held press's ticket")
            if found.ok and found.value[0] is not None:
                signs[one.id] = found.value[0]
        return signs

    def _settle_presses(self, project: Project, snapshot: Snapshot, began: float, signs: Mapping[int, settle.Signs]) -> bool:
        """A press the board did not answer, or one a crash left in flight, is settled by this read, by the rule settle.apply
        holds: the press's own comment on the ticket means it landed (the record stands, its drafts go); no comment, and the read begun
        two minutes or more after the service stopped waiting, means it did not: the button comes back (the label on), or its
        comment is recorded as not having reached the ticket and its drafts are his again (the label gone, W-H15). The list is as of when the read began, so a press is settled only by a read that began after it. A round this
        read cannot speak for is left, and so is a press whose ticket or comments could not be read. Whether any record changed."""
        now, store, settled = self._clock(), project.store, False
        for one, _ in self._held_presses(project, snapshot, began):
            if one.id in signs and settle.apply(store, one, signs[one.id], began, now) != presses.WAIT:
                settled = True
        return settled

    def _settle_late(self, project: Project, board: Board) -> bool:
        """A press whose button was given back may have landed after all: its comment on the ticket, the label on or gone, settles
        it as done and takes the drafts it carried out of the page's unsent notes. One ticket read, then its comments, for each
        such press, for an hour after it was given back. Whether any stands as done again."""
        now, settled = self._clock(), False
        for one in project.store.all_presses():
            back = settle.given_back_press(project.store, one.ticket, one.round, now)
            if back is not None and back.id == one.id:
                late = _one_ask(lambda: Answer(value=settle.settle_late(project.store, board, one.ticket, one.round, now)),
                                "reading a given-back press's ticket")
                settled = settled or (late.ok and late.value in (settle.LATE_WORDS, settle.LATE_KEPT))
        return settled

    def _keep_runs(self, project: Project, deadline: Deadline) -> None:
        """Where the pressed tickets are: one read of the board's runs, and one read of each pressed ticket that has left
        the lists (to learn that it was closed). Only while a pressed ticket has a section; with none, no call is made.
        What is kept is as of when the read began."""
        store = project.store
        kept = store.load_list()
        snapshot = waiting.snapshot_of(kept.body if kept else None)
        if snapshot is None or snapshot.refusal:
            return
        before = store.load_board_runs()
        earlier = pressed.RunsRead.from_json(before.body) if before and before.body else None
        now = self._clock()
        # A closed entry is dropped when the ticket is in a list again, or when it is older than a press is kept: a ticket
        # reopened and pressed again then gets its section.
        closed = {ticket: at for ticket, at in (earlier.closed_at if earlier else {}).items()
                  if now - at < pressed.PRESSED_KEPT_S and not pressed.listed(snapshot, ticket)}
        standing = pressed.standing(store.all_presses(), snapshot, now, closed)
        if not standing:
            return
        board, began = self._services.board_for(project, deadline), self._clock()
        answer = _one_ask(lambda: board.runs(pressed.RUNS_LIMIT), "reading the board's runs")
        absent = [one.ticket for one in standing if not pressed.listed(snapshot, one.ticket)]
        reads = {}
        if answer.ok and absent:
            with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(absent))) as pool:
                reads = dict(zip(absent, pool.map(lambda ticket: _one_ask(lambda: board.issue(ticket), "reading a pressed ticket"), absent)))
        if not answer.ok:
            with self._held(project) as current:
                if current:
                    store.save_board_runs_problem(began, answer.problem)
            return
        ids = {one.ticket for one in standing}
        window = pressed.window_of(answer.value)          # of the whole read, before the runs that do not matter are dropped
        found = tuple(pressed.slim(one) for one in answer.value if isinstance(one, Mapping)
                      and (one.get("status") in ("queued", "running")
                           or (isinstance(one.get("issueId"), str) and one.get("issueId") in ids)))
        for ticket, read in reads.items():
            if read.ok and read.value.get("status") in pressed.CLOSED_STATUSES:
                closed[ticket] = began
        with self._held(project) as current:
            if current:
                # A pressed ticket that has left the lists, read alone and found without its label: its stay is over (qa/stays.py). The
                # list that no longer holds it could not always say so (an empty list read with a kept label id ends nothing).
                for one in standing:
                    if one.ticket in reads and reads[one.ticket].ok:
                        settle.seen_alone(store, one, reads[one.ticket].value, began)
                store.save_board_runs(began, pressed.RunsRead(found, tuple(closed.items()), window).to_json())

    def _keep_accepted(self, project: Project, deadline: Deadline) -> None:
        """The accepted tickets, from the kept list's label ids and project names. With no usable list there is
        nothing to read them by: the page says the board has not been read."""
        kept = project.store.load_list()
        snapshot = waiting.snapshot_of(kept.body if kept else None)
        if snapshot is None or snapshot.refusal:
            return
        board = self._services.board_for(project, deadline)
        rows: List[Mapping[str, Any]] = []
        answer = read_accepted(board, project.registration.board.ticket_prefix, snapshot,
                               {repo.board_project for repo in project.registration.repos}, rows)
        with self._held(project) as current:
            if not current:
                return
            upgraded = 0
            if answer.ok:
                upgraded = settle.upgrade(project.store, rows, snapshot.agents)      # W-H16: a press these rows show landed stands as done
                project.store.save_accepted(self._clock(), json.dumps([asdict(one) for one in answer.value]))
            else:
                project.store.save_accepted_problem(self._clock(), answer.problem)
        if upgraded:
            self.changed(project)       # W-J9: as any settle

    def _keep_archive(self, project: Project, deadline: Deadline) -> None:
        """The Archive (W-H11): the list of closed tickets, one call, when it is due (archive.list_due), with the project names when a row
        names a project not known; then the rundown of each ticket a person opened since its last read, side by side, one read each."""
        if not switches.is_on(project, archive.SWITCH):
            return
        store, now = project.store, self._clock()
        kept = store.load_archive()
        board = None
        # A kept list that cannot be used (archive.Kept.from_json: one kept before the cleaning of outside text may hold half of a
        # character) was never read, as far as when to read goes: a failed try still waits its time.
        usable = kept is not None and (kept.body is None or archive.Kept.from_json(kept.body) is not None)
        if kept is None or archive.list_due(kept.read_at if usable else None, kept.tried_at, kept.problem, kept.asked_at, now):
            board = self._services.board_for(project, deadline)
            began = self._clock()
            answer = _one_ask(lambda: board.closed_tickets(archive.LIST_BOUND), "reading the closed tickets")
            registered = project.registration.board
            if answer.ok:
                entries = archive.select(answer.value, registered.ticket_prefix, registered.company)
                before = archive.Kept.from_json(kept.body if kept else None)
                waiting_list = store.load_list()
                listed = waiting.snapshot_of(waiting_list.body if waiting_list else None)
                names = dict(before.projects if before else ())
                names.update(listed.projects if listed else {})
                if archive.unknown_projects(entries, names):
                    asked = _one_ask(board.projects, "reading the board's projects")
                    if asked.ok:
                        names.update(asked.value)
                found = archive.Kept(tuple(entries), tuple(sorted(names.items())), len(answer.value) >= archive.LIST_BOUND,
                                     waiting.dropped_count(answer.dropped, registered.ticket_prefix))
            with self._held(project) as current:
                if not current:
                    return
                if answer.ok:
                    store.save_archive(began, found.to_json())
                else:
                    store.save_archive_problem(began, answer.problem)
        self._keep_rundowns(project, deadline, board)

    def _keep_rundowns(self, project: Project, deadline: Deadline, board: Optional[Board]) -> None:
        store = project.store
        kept = store.load_archive()
        listed = archive.Kept.from_json(kept.body if kept else None)
        wanted = [(one, listed.find(one.ticket)) for one in store.wanted_rundowns()] if listed else []
        wanted = [(one, entry) for one, entry in wanted if entry is not None][:archive.RUNDOWNS_AT_ONCE]
        if not wanted:
            return
        board = board or self._services.board_for(project, deadline)
        secrets = project.secrets.all_values()
        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(wanted))) as pool:
            answers = list(pool.map(lambda pair: _one_ask(lambda: board.comments(pair[1].id, archive.RUNDOWN_COMMENTS),
                                                          "reading a closed ticket's comments"), wanted))
        tried = self._clock()
        with self._held(project) as current:
            if not current:
                return
            for (one, entry), answer in zip(wanted, answers):
                if answer.ok:
                    store.keep_rundown(one.ticket, tried, entry.updated_at, archive.kept_text(archive.rundown_text(answer.value), secrets), "")
                else:
                    store.keep_rundown(one.ticket, tried, entry.updated_at, None, answer.problem)

    def _keep_lanes(self, project: Project, deadline: Deadline) -> None:
        """The lanes' tickets (W-J4): the company's open list and its goals, side by side, then the project names only when a row names
        one not known. Nothing at all with the `lanes` switch off (asked again here: a step queued while it was on may run after), with no
        usable list kept, or with the key refused. Each of the two keeps its own last good value and its own reason: a list that fails
        leaves the tickets kept and keeps the failure beside them (the goals of that read are kept all the same); goals that fail leave
        the goals last read, and say why only in what is kept: a board with no goals, or refusing them, is no error."""
        if not switches.is_on(project, lanes.SWITCH):
            return
        store, registration = project.store, project.registration
        listed = store.load_list()
        snapshot = waiting.snapshot_of(listed.body if listed else None)
        if snapshot is None or snapshot.refusal:
            return
        company, prefix = registration.board.company, registration.board.ticket_prefix
        kept_row = store.load_open()
        previous = lanes.Kept.from_json(kept_row.body if kept_row else None)
        previous = previous if previous is not None and previous.company == company else None
        board, began = self._services.board_for(project, deadline), self._clock()
        with ThreadPoolExecutor(max_workers=2) as pool:
            listing = pool.submit(_one_ask, lambda: board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT), "reading the open tickets")
            goals = pool.submit(_one_ask, board.goals, "reading the goals")
            answer, goals_answer = listing.result(), goals.result()
        if answer.ok and waiting.START_LABEL not in snapshot.labels:
            made = lanes.label_id(answer.value, company, prefix, waiting.START_LABEL, lanes.OPEN_LIMIT)
            with self._guard:
                if made and self._start_seen.get(registration.project) != made:
                    self._start_seen[registration.project] = made
                    self._start_asked.discard(registration.project)
        names = dict(previous.projects) if previous else {}
        names.update(snapshot.projects)
        unknown = lanes.unknown_projects(answer.value, company, prefix, names, lanes.OPEN_LIMIT) if answer.ok else set()
        asked_at, unplaced = (previous.projects_asked_at, set(previous.unplaced) & unknown) if previous else (None, set())
        if lanes.ask_projects(unknown, previous, began, LABELS_RECHECK_S):
            asked = _one_ask(board.projects, "reading the board's projects")
            if asked.ok:
                names.update(asked.value)
                asked_at, unplaced = began, {one for one in unknown if one not in names}
            # Not read: a ticket of a project not known is placed in the unknown tab, as today's view places one, and asked again next read.
        if goals_answer.ok:
            goals_kept = lanes.goals_from(goals_answer.value, company)
        else:          # refused: none for this key; silent or failing: the goals last read stand
            goals_kept = () if goals_answer.status in (401, 403, 404) else (previous.goals if previous else ())
        goals_problem = "" if goals_answer.ok else goals_answer.problem or NO_WORDS
        if answer.ok:
            found = lanes.read(answer.value, answer.dropped, company=company, prefix=prefix, planning_project_id=snapshot.planning_project_id,
                               agents={agent_id: name for name, agent_id in snapshot.agents.items()}, previous=previous, began=began,
                               waiting=_waiting_lanes(snapshot),
                               goals=goals_kept, goals_problem=goals_problem, projects=names,
                               limit=lanes.OPEN_LIMIT, projects_asked_at=asked_at, unplaced=unplaced)
        else:          # the tickets as last read; with nothing kept there is no read to keep the goals in, and the next one asks them again
            found = replace(previous, goals=goals_kept, goals_problem=goals_problem) if previous is not None else None
        with self._held(project) as current:
            if not current:
                return
            if answer.ok:
                store.save_open(began, found.to_json())
            else:
                store.save_open_problem(began, answer.problem or NO_WORDS, found.to_json() if found is not None else None)

    def _keep_statuses(self, project: Project, deadline: Deadline) -> None:
        """Asks every status address the registration names, side by side, and keeps each answer or failure."""
        sites = self._services.appsite_for(project, deadline)
        jobs = [(repo.name, env) for repo in project.registration.repos
                for env, address in ((DEV, repo.dev_status_url), (PRODUCTION, repo.prod_status_url)) if address]
        if not jobs:
            return
        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(jobs))) as pool:
            answers = list(pool.map(lambda job: _one_ask(lambda: sites.status(*job),
                                                          "the %s status of %s" % (job[1], job[0])), jobs))
        with self._held(project) as current:
            if not current:
                return
            for (app, environment), answer in zip(jobs, answers):
                project.store.keep_asked(app, environment, self._clock(), answer.value.to_json() if answer.ok else None, answer.problem)

    def _keep_aheads(self, project: Project, deadline: Deadline) -> None:
        """One git host read per app whose dev and live commits are both known and differ, unless the count kept
        for those commits is under ten minutes old (or its last try failed under a minute ago)."""
        rows, kept, now = project.store.load_statuses(), project.store.load_aheads(), self._clock()
        todo = []
        for repo in project.registration.repos:
            dev, live = statuses.for_repo(repo, DEV, rows), statuses.for_repo(repo, PRODUCTION, rows)
            if not (dev.current and live.current) or dev.status.commit == live.status.commit:
                continue
            row = kept.get(repo.name)
            if row and (row.live, row.dev) == (live.status.commit, dev.status.commit):
                if row.read_at is not None and now - row.read_at < AHEAD_KEPT_S:
                    continue
                if row.problem and row.tried_at is not None and now - row.tried_at < AHEAD_RETRY_S:
                    continue
            todo.append((repo.name, live.status.commit, dev.status.commit))
        if not todo:
            return
        host = self._services.githost_for(project, deadline)
        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(todo))) as pool:
            answers = list(pool.map(lambda job: _one_ask(lambda: host.commits_ahead(*job),
                                                          "counting the commits of %s" % job[0]), todo))
        with self._held(project) as current:
            if not current:
                return
            for (app, live, dev), answer in zip(todo, answers):
                project.store.keep_ahead(app, live, dev, self._clock(), answer.value.count if answer.ok else None,
                                         answer.ok and answer.value.capped, answer.problem)

    def _keep_pulls(self, project: Project, deadline: Deadline) -> None:
        """The pull requests of the view's tickets: each registered repo's list (read in pages by the git host side), and the branch the
        board holds for each ticket (the ticket's own read; the list does not carry it). What is kept is not read again for ten minutes
        (a failure for one), so opening the view over and over asks nothing. With no usable list of tickets, nothing is asked."""
        store = project.store
        kept = store.load_list()
        snapshot = waiting.snapshot_of(kept.body if kept else None)
        if snapshot is None or snapshot.refusal or not project.registration.repos:
            return
        now, secrets = self._clock(), project.secrets.all_values()
        held = store.load_pulls()
        todo = []
        for repo in project.registration.repos:
            row = held.get(repo.name)
            # A list that cannot be read back is not fresh, whatever the clock says: it is read again at this open.
            if row and row.read_at is not None and now - row.read_at < PULLS_KEPT_S and pulls.from_json(row.body) is not None:
                continue
            if row and _backed_off(row.tried_at, row.problem, row.read_at, now, PULLS_RETRY_S):
                continue
            todo.append(repo.name)
        if todo:
            host = self._services.githost_for(project, deadline)
            with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(todo))) as pool:
                answers = list(pool.map(lambda name: _one_ask(lambda: host.pull_requests(name), "reading the pull requests of %s" % name), todo))
            with self._held(project) as current:
                if not current:
                    return
                for name, answer in zip(todo, answers):
                    store.keep_pulls(name, self._clock(), pulls.to_json(answer.value) if answer.ok else None,
                                     "" if answer.ok else answer.problem or NO_WORDS)
        # A branch is asked for only when some repo has a pull request to match it with.
        registered = {repo.name for repo in project.registration.repos}
        lists = [pulls.from_json(row.body) for name, row in store.load_pulls().items() if name in registered]
        # A ticket not started has no branch yet: its single read is not made for one (W-J1).
        tickets = [one.id for one in snapshot.tickets if not one.is_start] + [one.id for one in snapshot.planning]
        with self._held(project) as current:
            if current:
                store.drop_branches_except(tickets)
        if not any(lists):
            return
        branches = store.load_branches()
        wanted = []
        for ticket in tickets:
            row = branches.get(ticket)
            if row and row.read_at is not None and now - row.read_at < BRANCH_KEPT_S:
                continue
            if row and _backed_off(row.tried_at, row.problem, row.read_at, now, BRANCH_RETRY_S):
                continue
            wanted.append(ticket)
        if not wanted:
            return
        board = self._services.board_for(project, deadline)
        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(wanted))) as pool:
            reads = list(pool.map(lambda ticket: _one_ask(lambda: board.issue(ticket), "reading a ticket for its branch"), wanted))
        with self._held(project) as current:
            if not current:
                return
            for ticket, answer in zip(wanted, reads):
                if answer.ok:
                    branch, cut = _branch_of(answer.value, secrets)
                    store.keep_branch(ticket, self._clock(), branch, "", cut)
                else:
                    store.keep_branch(ticket, self._clock(), None, answer.problem or NO_WORDS)

    def _keep_release(self, project: Project, deadline: Deadline) -> None:
        """What the git host says about each registered tab, side by side, kept per tab. With no release registered, no call."""
        found = releases_of(project.registration)
        if not found:
            return
        rows, host = project.store.load_statuses(), self._services.githost_for(project, deadline)
        repos = {repo.name: repo for repo in project.registration.repos}

        def one(release):
            seen = statuses.for_repo(repos[release.repo], DEV, rows)
            commit = seen.status.commit if seen.current and seen.status else None
            return _one_ask(lambda: Answer(value=release_read.read(host, release, commit)), "reading the git host for %s" % release.name)

        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(found))) as pool:
            answers = list(pool.map(one, found))
        with self._held(project) as current:
            if not current:
                return
            for release, answer in zip(found, answers):
                if answer.ok:
                    project.store.keep_release_facts(release.name, self._clock(), answer.value.to_json())
                else:
                    project.store.keep_release_problem(release.name, self._clock(), answer.problem)
        for release, answer in zip(found, answers):
            if answer.ok and answer.value.tags is not None:
                self._revive(project, release, answer.value.tags)

    def _revive(self, project: Project, release, tags) -> None:
        """A tag that shows at the commit of a release a presser gave up: that release moves to `tagged` and is followed. Under the tab's
        lock, taken without waiting (a press or a follow of the tab has it), so it never meets a release started meanwhile."""
        lock = release_lock(project.registration.project, release.name)
        if not lock.acquire(blocking=False):
            return
        try:
            store = project.store
            row = release_follow.revived(store.given_up_releases(release.name), store.release_in_flight(release.name),
                                         store.latest_tagged_release_id(release.name), tags)
            if row is not None:
                now = self._clock()
                with self._held(project) as current:
                    if current:
                        project.store.set_release_state(row.id, release_follow.TAGGED, release_follow.REVIVED, now, None, now)
        finally:
            lock.release()

    def _keep_follow(self, project: Project, deadline: Deadline) -> None:
        """Where each release in flight has got to. A tab a press holds the lock of is left to that press."""
        store = project.store
        flying = store.releases_in_flight()
        if not flying:
            return
        found = {one.name: one for one in releases_of(project.registration)}
        host = self._services.githost_for(project, deadline)
        repos = {repo.name: repo for repo in project.registration.repos}
        for row in flying:
            release = found.get(row.tab)
            if release is None:
                continue
            lock = release_lock(project.registration.project, row.tab)
            if not lock.acquire(blocking=False):
                continue
            try:
                row = store.release_approval(row.id)
                if row is None or row.state not in release_follow.IN_FLIGHT:
                    continue
                lost = row.state in (release_follow.SENDING, release_follow.UNCONFIRMED)
                tag = _one_ask(lambda: host.tag(release.repo, row.tag_name), "reading the tag") if lost else None
                pipes = _one_ask(lambda: host.pipelines(release.repo, row.tag_name), "reading the pipelines") \
                    if row.state in (release_follow.TAGGED, release_follow.DEPLOYING) else Answer(value=())
                prod = statuses.for_repo(repos[release.repo], PRODUCTION, store.load_statuses())
                now = self._clock()
                move = release_follow.next_move(
                    release_follow.Approval(row.state, row.commit, row.tag_name, row.version, row.tagged_at), tag, pipes, prod, now)
                if (move.state, move.reason, move.url or row.pipeline_url) != (row.state, row.reason, row.pipeline_url):
                    with self._held(project) as current:
                        if current:
                            store.set_release_state(row.id, move.state, move.reason, now, move.url or None,
                                                    now if move.state == release_follow.TAGGED and row.tagged_at is None else None)
            finally:
                lock.release()

    def _schedule_follow(self, project: Project) -> None:
        """While a release of the project is in flight, one follow waits its turn: when it runs it asks for the follow again."""
        name = project.registration.project
        young = [row for row in project.store.releases_in_flight() if self._clock() - row.approved_at <= release_follow.FOLLOW_MAX_S]
        if not young:
            return      # one held as unconfirmed for longer is no longer asked about off any page; the next open of the page still settles it
        with self._guard:
            if name in self._following:
                return
            self._following.add(name)

        def task() -> None:
            with self._guard:
                self._following.discard(name)
            self.read_behind(self._current(project) if self._current is not None else project, FOLLOW_STEPS)

        try:
            self._services.later(FOLLOW_EVERY_S, task)
        except Exception as failure:
            with self._guard:
                self._following.discard(name)
            _logged(failure)

    def _read_and_keep(self, project: Project, budget_s: float, steps: Tuple[str, ...]) -> None:
        """The steps asked for, in the order board, apps, accepted, git: each kept as it arrives, one failing alone."""
        deadline = Deadline(budget_s, self._services.monotonic)
        for name, step in (("board", self._keep_board), ("runs", self._keep_runs), ("apps", self._keep_statuses),
                           ("accepted", self._keep_accepted), ("git", self._keep_aheads), ("pulls", self._keep_pulls),
                           ("release", self._keep_release), ("follow", self._keep_follow), ("archive", self._keep_archive),
                           ("lanes", self._keep_lanes)):
            if name in steps:
                self._stamp(project, name)
                try:
                    step(project, deadline)
                except Exception as failure:
                    _logged(failure)
        if "follow" in steps:
            self._schedule_follow(project)
        if self._swapped(project):
            # What was read was read with the old key and address and was not kept: read again with the new ones.
            with self._guard:
                self._queued.setdefault(project.registration.project, set()).update(steps)

    def read_first(self, project: Project, steps: Tuple[str, ...] = PAGE_STEPS) -> None:
        """No list is kept: read in the request, once even when opens overlap, within the first-open budget.
        A read that has just failed is not tried again for a few seconds, so a board that is down does not
        hold a thread up for every open."""
        lock = self._lock(project)
        if not lock.acquire(timeout=FIRST_OPEN_BUDGET_S):
            return
        try:
            kept = project.store.load_list()
            if waiting.snapshot_of(kept.body if kept else None) is not None:
                return
            if kept is not None and kept.problem and kept.tried_at is not None and self._clock() - kept.tried_at < RETRY_AFTER_FAILURE_S:
                return
            self._read_and_keep(project, FIRST_OPEN_BUDGET_S, steps)
        finally:
            lock.release()
            self._after(project)      # steps asked for while this read held the lock

    def read_behind(self, project: Project, steps: Tuple[str, ...] = PAGE_STEPS) -> bool:
        """Schedules a read off the request, unless one is already going. True when one was scheduled.
        When one is going, the steps asked for are queued and the read that holds the lock runs them when it ends."""
        name = project.registration.project
        lock = self._lock(project)
        if not lock.acquire(blocking=False):
            with self._guard:
                self._queued.setdefault(name, set()).update(steps)
            if lock.acquire(blocking=False):      # it ended between the two: do not leave the steps queued with no one to run them
                lock.release()
                return self._after(project)
            return False
        with self._guard:
            self._holding[name] = steps

        def task() -> None:
            try:
                self._read_and_keep(project, BEHIND_BUDGET_S, steps)
            except Exception as failure:
                _logged(failure)
            finally:
                with self._guard:
                    self._holding.pop(name, None)
                lock.release()
                self._after(project)

        try:
            self._services.behind(task)
        except Exception as failure:      # the task never started, so it will not let the lock go
            with self._guard:
                self._holding.pop(name, None)
            lock.release()
            _logged(failure)
            return False
        return True

    def _after(self, project: Project) -> bool:
        """Runs, behind, the steps that were asked for while a read held the lock."""
        with self._guard:
            queued = self._queued.pop(project.registration.project, None)
        if not queued:
            return False
        latest = self._current(project) if self._current is not None else project
        return self.read_behind(latest, tuple(step for step in ALL_STEPS if step in queued))

    def changed(self, project: Project, free: bool = False) -> None:
        """Something a person waits on changed the board or what the service reads of it (a press, a note sent, a switch changed, a
        settle): the next request that would read a floored step reads it, inside its floor or not, once per step (W-J8). `free`: it
        can be made again at once at no cost to who makes it (a press that left no record, a switch or a setting changed), so it
        lifts the floor at most once a floor: posted over and over it adds one read a floor, and never turns the floor off."""
        name, now = project.registration.project, self._clock()
        with self._guard:
            if free:
                last = self._freed.get(name)
                if last is not None and 0 <= now - last < fresh.lists_floor_s(self._services.page_periods):
                    return
                self._freed[name] = now
            self._changes[name] = self._changes.get(name, 0) + 1

    def _stamp(self, project: Project, step: str) -> None:
        """A read of a floored step begins now, whoever asked it: it counts for the floor of the requests after it."""
        if step in fresh.FLOORED_STEPS:
            name = project.registration.project
            with self._guard:
                self._begun[(name, step)] = (self._clock(), self._changes.get(name, 0))

    def floored(self, project: Project, steps: Tuple[str, ...]) -> Tuple[str, ...]:
        """The steps a signed-in request may have read (W-J8): a floored step is left out while a read of it began or was claimed
        within the floor (fresh.lists_floor_s) and no change was marked since. Checked and claimed under the refresher's lock, so
        requests at the same instant claim one read, however many threads; the others are answered from what is kept."""
        name, now = project.registration.project, self._clock()
        floor = fresh.lists_floor_s(self._services.page_periods)
        kept = []
        with self._guard:
            changes = self._changes.get(name, 0)
            for step in steps:
                if step in fresh.FLOORED_STEPS:
                    began = self._begun.get((name, step))
                    if began is not None and 0 <= now - began[0] < floor and began[1] >= changes:
                        continue
                    self._begun[(name, step)] = (now, changes)
                kept.append(step)
        return tuple(kept)

    def read_asked(self, project: Project, steps: Tuple[str, ...]) -> bool:
        """A read behind a signed-in request, under the floor: the steps it may have read, if any. True when one was scheduled."""
        allowed = self.floored(project, steps)
        return self.read_behind(project, allowed) if allowed else False

    def on_open(self, project: Project, with_git: bool, with_pulls: bool = False) -> None:
        """What opening a page does. With no usable list kept, read the board and the apps now; the accepted
        tickets and the git host are never read in the request. Otherwise read everything behind the page."""
        kept = project.store.load_list()
        if waiting.snapshot_of(kept.body if kept else None) is None:
            self.read_first(project, FIRST_OPEN_STEPS)
            behind = (("runs",) if any(one.state in pressed.STANDING for one in project.store.all_presses()) else ()) \
                + (("accepted", "git") if with_git else ()) + (view_steps(project)[len(VIEW_STEPS):] if with_pulls else ())
            if behind:
                self.read_asked(project, behind)
        else:
            self.read_asked(project, STATUS_PAGE_STEPS if with_git else view_steps(project) if with_pulls else PAGE_STEPS)

    def on_poll(self, project: Project) -> bool:
        """A page of this project asked for the view's version (W-H7). The board is read behind the request, by the view's steps, when it
        is due (fresh.board_due: a period after its latest try, longer while it fails) and no poll had a read queued within the period:
        so it is read only while some page asks, and at most once a period however many pages ask, on any thread. With a read of the
        board running nothing is queued (its list is the one the next poll sees); behind one without it (a request's under the floor,
        W-J8) the view's steps are queued. True when a read was scheduled."""
        name, now = project.registration.project, self._clock()
        kept = project.store.load_list()
        if kept is not None and not fresh.board_due(kept.read_at, kept.problem, kept.tried_at, now):
            return False
        with self._guard:
            claimed = self._polled.get(name)
            running = self._locks.get(name)
            # A read of the board in hand is the one the next poll sees. One without the board step (a request's, under the floor, W-J8)
            # is not: the poll's steps are queued behind it. A lock held by a read whose steps are not known counts as one of the board.
            reading = running is not None and running.locked() and "board" in self._holding.get(name, ("board",))
            if (claimed is not None and now - claimed < fresh.BOARD_EVERY_S) or reading:
                return False
            self._polled[name] = now
        return self.read_behind(project, view_steps(project))

    def on_open_release(self, project: Project) -> None:
        """What opening the Release Manager does. With no release registered nothing is read at all. Otherwise the board and the
        apps are read now when no list is kept, and everything else, the git host included, behind the page."""
        if not releases_of(project.registration):
            return
        kept = project.store.load_list()
        if waiting.snapshot_of(kept.body if kept else None) is None:
            self.read_first(project, FIRST_OPEN_STEPS)
            self.read_asked(project, ("accepted", "release", "follow"))
        else:
            self.read_asked(project, RELEASE_PAGE_STEPS)


# One press, or one follow, at a time per tab of a project: the service is one process.
_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def release_lock(project: str, tab: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault((project, tab), threading.Lock())
