"""Reads a project's board, its apps and its git host, and keeps what it found.

This is the only place reads go out side by side: the tickets' comments, with the project names and
the agents, in one wave; the apps' status addresses; the git host's compare reads. One read at a time per
project. An open page is drawn from what is kept and the read happens behind it; with no list kept, the first
open reads in the request, under a deadline. The view's read never reaches the git host; the status page's does.
"""
from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import accepted, waiting
from .appsite import DEV, PRODUCTION
from .answer import Answer, Deadline
from .board import Board
from .registry import Project
from . import statuses
from .services import Services
from .waiting import Snapshot

log = logging.getLogger("qa")

# A read of the board behind a page may take this long altogether; the first open, which a person waits on, less.
BEHIND_BUDGET_S = 30
FIRST_OPEN_BUDGET_S = 12
# The most reads of one wave.
AT_ONCE = 6
# A board failure is not tried again for this long: opens in the meantime would each hold a thread up to the first-open budget.
RETRY_AFTER_FAILURE_S = 10
# A label's id is asked of the board again after this long when nothing was found with the kept one, or a label is missing.
LABELS_RECHECK_S = 3600
# A commit count is kept this long (the specification: ten minutes), and a failed read is not repeated sooner than the retry.
AHEAD_KEPT_S = 600
AHEAD_RETRY_S = 60
# What a page's read does; the status page adds the git host.
PAGE_STEPS = ("board", "apps")

NOT_ONE_COMPANY = ("The board key for this project reaches more than one company, so the view does not use it "
                   "and shows nothing from the board.")
INSTANCE_ADMIN = "The board key for this project is an instance admin's, so the view does not use it and shows nothing from the board."
OTHER_COMPANY = ("The board key for this project does not reach this project's company, so the view does not use it "
                 "and shows nothing from the board.")


def read_board(board: Board, company: str, prefix: str, previous: Optional[Snapshot], now: float) -> Answer[Snapshot]:
    """One read: who the key is, then the tickets of each label and status side by side, then everything about
    them in one wave."""
    who = board.who_am_i()
    if not who.ok:
        return Answer(problem=who.problem, status=who.status)
    refusal = (INSTANCE_ADMIN if who.value.instance_admin else NOT_ONE_COMPANY if len(who.value.company_ids) != 1
               else OTHER_COMPANY if who.value.company_ids[0] != company else "")
    if refusal:
        return Answer(value=Snapshot(labels={}, projects={}, refusal=refusal))

    kept = previous if previous and not previous.refusal else None
    labels = dict(kept.labels) if kept else {}
    labels_at = kept.labels_at if kept else 0.0
    stale = now - labels_at >= LABELS_RECHECK_S
    asked = False
    if kept is None or labels_at == 0.0 or (stale and (not all(n in labels for n in waiting.LABELS) or accepted.LABEL not in labels)):
        found = _labels(board)
        if not found.ok:
            return found
        labels, labels_at, asked = found.value, now, True
    rows = _rows(board, labels)
    if not asked and stale and rows.qa.ok and not rows.qa.value:
        # A label recreated on the board has a new id and the kept one finds nothing: ask the board again, but
        # not on every read of a board with nothing waiting.
        fresh = _labels(board)
        labels_at = now
        if fresh.ok and fresh.value != labels:
            labels, rows = fresh.value, _rows(board, fresh.value)
    if not rows.qa.ok:
        return Answer(problem=rows.qa.problem, status=rows.qa.status)

    wanted = waiting.wanted_rows(rows.qa.value, prefix)
    names = dict(kept.projects) if kept else {}
    early = accepted.candidates(rows.label_rows, rows.status_rows, prefix, {})
    ids = {row.get("projectId") for row in wanted} | {one.project_id for one in early}
    unknown = {one for one in ids if isinstance(one, str) and one and one not in names}
    with ThreadPoolExecutor(max_workers=max(1, min(AT_ONCE, len(wanted) + 2))) as pool:
        comments = {row["id"]: pool.submit(board.comments, row["id"], waiting.COMMENTS_READ) for row in wanted}
        later_projects = pool.submit(board.projects) if unknown else None
        later_agents = pool.submit(board.agents)
        comments = {key: later.result() for key, later in comments.items()}
        projects_answer = later_projects.result() if later_projects else None
        agents = later_agents.result()
    if projects_answer is not None and projects_answer.ok:
        names = dict(projects_answer.value)
    tickets, unreadable = waiting.tickets_from(rows.qa.value, comments, names, prefix)
    return Answer(value=Snapshot(
        labels=labels, projects=names, tickets=tuple(tickets), unreadable=unreadable,
        framework_commit=waiting.oldest_framework_commit(agents.value) if agents.ok else "",
        framework_problem="" if agents.ok else agents.problem,
        accepted=accepted.candidates(rows.label_rows, rows.status_rows, prefix, names) if not rows.accepted_problem else (),
        accepted_problem=rows.accepted_problem, labels_at=labels_at))


def _labels(board: Board) -> Answer:
    answered = board.labels()
    if not answered.ok:
        return Answer(problem=answered.problem, status=answered.status)
    wanted = tuple(waiting.LABELS) + (accepted.LABEL,)
    return Answer(value={name: answered.value[name] for name in wanted if name in answered.value})


@dataclass(frozen=True)
class Rows:
    qa: Answer                    # the tickets carrying fdr_qa_1 or fdr_qa_2; a failure here fails the read
    label_rows: List[Dict[str, Any]]      # carrying lead_review
    status_rows: List[Dict[str, Any]]     # in status done
    accepted_problem: str = ""            # why those two could not be read; the page is still good without them


def _rows(board: Board, labels: Dict[str, str]) -> Rows:
    qa_ids = [labels[name] for name in waiting.LABELS if name in labels]
    lead = labels.get(accepted.LABEL)
    jobs = [(board.issues_with_label, one) for one in qa_ids]
    jobs += [(board.issues_with_label, lead)] if lead else []
    jobs.append((board.issues_with_status, accepted.STATUS))
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        answers = list(pool.map(lambda job: job[0](job[1]), jobs))
    qa, rest = answers[:len(qa_ids)], answers[len(qa_ids):]
    for one in qa:
        if not one.ok:
            return Rows(Answer(problem=one.problem, status=one.status), [], [])
    qa_rows = Answer(value=[row for one in qa for row in one.value])
    bad = [one for one in rest if not one.ok]
    if bad:
        return Rows(qa_rows, [], [], "the tickets accepted for a release could not be read: %s" % bad[0].problem)
    return Rows(qa_rows, list(rest[0].value) if lead else [], list(rest[-1].value))


def _logged(failure: Exception) -> None:
    """The class and where, never the text: it can hold a secret."""
    frame = failure.__traceback__
    while frame.tb_next:
        frame = frame.tb_next
    log.error("refresh failed: %s at %s:%d", type(failure).__name__,
              os.path.basename(frame.tb_frame.f_code.co_filename), frame.tb_lineno)


class Refresher:
    def __init__(self, services: Services, clock: Callable[[], float]):
        self._services, self._clock = services, clock
        self._locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, project: Project) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(project.registration.project, threading.Lock())

    def _keep_board(self, project: Project, deadline: Deadline) -> None:
        board = self._services.board_for(project, deadline)
        kept = project.store.load_list()
        previous = waiting.snapshot_of(kept.body if kept else None)
        registered = project.registration.board
        answer = read_board(board, registered.company, registered.ticket_prefix, previous, self._clock())
        if answer.ok:
            project.store.save_list(self._clock(), answer.value.to_json())
        else:
            project.store.save_problem(self._clock(), answer.problem)

    def _keep_statuses(self, project: Project, deadline: Deadline) -> None:
        """Asks every status address the registration names, side by side, and keeps each answer or failure."""
        sites = self._services.appsite_for(project, deadline)
        jobs = [(repo.name, env) for repo in project.registration.repos
                for env, address in ((DEV, repo.dev_status_url), (PRODUCTION, repo.prod_status_url)) if address]
        if not jobs:
            return
        with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(jobs))) as pool:
            answers = list(pool.map(lambda job: sites.status(*job), jobs))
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
            answers = list(pool.map(lambda job: host.commits_ahead(*job), todo))
        for (app, live, dev), answer in zip(todo, answers):
            project.store.keep_ahead(app, live, dev, self._clock(), answer.value.count if answer.ok else None,
                                     answer.ok and answer.value.capped, answer.problem)

    def _read_and_keep(self, project: Project, budget_s: float, steps: Tuple[str, ...]) -> None:
        """The steps asked for, in the order board, apps, git: each kept as it arrives, one failing alone."""
        deadline = Deadline(budget_s, self._services.monotonic)
        for name, step in (("board", self._keep_board), ("apps", self._keep_statuses), ("git", self._keep_aheads)):
            if name in steps:
                try:
                    step(project, deadline)
                except Exception as failure:
                    _logged(failure)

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

    def read_behind(self, project: Project, steps: Tuple[str, ...] = PAGE_STEPS) -> bool:
        """Schedules a read off the request, unless one is already going. True when one was scheduled."""
        lock = self._lock(project)
        if not lock.acquire(blocking=False):
            return False

        def task() -> None:
            try:
                self._read_and_keep(project, BEHIND_BUDGET_S, steps)
            except Exception as failure:
                _logged(failure)
            finally:
                lock.release()

        try:
            self._services.behind(task)
        except Exception as failure:      # the task never started, so it will not let the lock go
            lock.release()
            _logged(failure)
            return False
        return True

    def on_open(self, project: Project, with_git: bool) -> None:
        """What opening a page does. With no usable list kept, read the board and the apps now; the git host is
        never read in the request. Otherwise read everything behind the page."""
        kept = project.store.load_list()
        steps = PAGE_STEPS + (("git",) if with_git else ())
        if waiting.snapshot_of(kept.body if kept else None) is None:
            self.read_first(project, PAGE_STEPS)
            if with_git:
                self.read_behind(project, ("git",))
        else:
            self.read_behind(project, steps)
