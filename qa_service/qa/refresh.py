"""Reads a project's board and keeps the result as its last list.

This is the only place reads go out side by side: the tickets' comments, with the project names and
the agents, in one wave. One read at a time per project. An open page is drawn from the kept list and
the read happens behind it; with no list kept, the first open reads in the request, under a deadline.
"""
from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, Optional

from . import waiting
from .answer import Answer, Deadline
from .board import Board
from .registry import Project
from .services import Services
from .waiting import Snapshot

log = logging.getLogger("qa")

# A read of the board behind a page may take this long altogether; the first open, which a person waits on, less.
BEHIND_BUDGET_S = 30
FIRST_OPEN_BUDGET_S = 12
# The most reads of one wave.
AT_ONCE = 6

NOT_ONE_COMPANY = ("The board key for this project reaches more than one company, so the view does not use it "
                   "and shows nothing from the board.")
INSTANCE_ADMIN = "The board key for this project is an instance admin's, so the view does not use it and shows nothing from the board."
OTHER_COMPANY = ("The board key for this project does not reach this project's company, so the view does not use it "
                 "and shows nothing from the board.")


def read_board(board: Board, company: str, prefix: str, previous: Optional[Snapshot]) -> Answer[Snapshot]:
    """One read: who the key is, then the two labels' tickets, then everything about them in one wave."""
    who = board.who_am_i()
    if not who.ok:
        return Answer(problem=who.problem, status=who.status)
    refusal = (INSTANCE_ADMIN if who.value.instance_admin else NOT_ONE_COMPANY if len(who.value.company_ids) != 1
               else OTHER_COMPANY if who.value.company_ids[0] != company else "")
    if refusal:
        return Answer(value=Snapshot(labels={}, projects={}, refusal=refusal))

    kept_labels = dict(previous.labels) if previous and not previous.refusal else {}
    from_the_store = all(name in kept_labels for name in waiting.LABELS)
    labels = kept_labels
    if not from_the_store:
        found = _labels(board)
        if not found.ok:
            return found
        labels = found.value
    rows = _rows(board, labels)
    if from_the_store and (not rows.ok or not rows.value):
        # A label recreated on the board has a new id and the kept one finds nothing: ask the board again.
        fresh = _labels(board)
        if fresh.ok and fresh.value != labels:
            labels, rows = fresh.value, _rows(board, fresh.value)
    if not rows.ok:
        return Answer(problem=rows.problem, status=rows.status)

    wanted = waiting.wanted_rows(rows.value, prefix)
    names = dict(previous.projects) if previous and not previous.refusal else {}
    unknown = {row.get("projectId") for row in wanted if isinstance(row.get("projectId"), str) and row.get("projectId") not in names}
    with ThreadPoolExecutor(max_workers=max(1, min(AT_ONCE, len(wanted) + 2))) as pool:
        comments = {row["id"]: pool.submit(board.comments, row["id"], waiting.COMMENTS_READ) for row in wanted}
        later_projects = pool.submit(board.projects) if unknown else None
        later_agents = pool.submit(board.agents)
        comments = {key: later.result() for key, later in comments.items()}
        projects_answer = later_projects.result() if later_projects else None
        agents = later_agents.result()
    if projects_answer is not None and projects_answer.ok:
        names = dict(projects_answer.value)
    tickets, unreadable = waiting.tickets_from(rows.value, comments, names, prefix)
    return Answer(value=Snapshot(
        labels=labels, projects=names, tickets=tuple(tickets), unreadable=unreadable,
        framework_commit=waiting.oldest_framework_commit(agents.value) if agents.ok else "",
        framework_problem="" if agents.ok else agents.problem))


def _labels(board: Board) -> Answer:
    answered = board.labels()
    if not answered.ok:
        return Answer(problem=answered.problem, status=answered.status)
    return Answer(value={name: answered.value[name] for name in waiting.LABELS if name in answered.value})


def _rows(board: Board, labels: Dict[str, str]) -> Answer:
    ids = list(labels.values())
    if not ids:
        return Answer(value=[])           # a board with neither label made yet has nothing waiting
    with ThreadPoolExecutor(max_workers=len(ids)) as pool:
        answers = list(pool.map(board.issues_with_label, ids))
    for one in answers:
        if not one.ok:
            return Answer(problem=one.problem, status=one.status)
    return Answer(value=[row for one in answers for row in one.value])


class Refresher:
    def __init__(self, services: Services, clock: Callable[[], float]):
        self._services, self._clock = services, clock
        self._locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, project: Project) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(project.registration.project, threading.Lock())

    def _read_and_keep(self, project: Project, budget_s: float) -> None:
        deadline = Deadline(budget_s, self._services.monotonic)
        board = self._services.board_for(project, deadline)
        kept = project.store.load_list()
        previous = Snapshot.from_json(kept.body) if kept and kept.body else None
        registered = project.registration.board
        answer = read_board(board, registered.company, registered.ticket_prefix, previous)
        if answer.ok:
            project.store.save_list(self._clock(), answer.value.to_json())
        else:
            project.store.save_problem(self._clock(), answer.problem)

    def read_first(self, project: Project) -> None:
        """No list is kept: read in the request, once even when opens overlap, within the first-open budget."""
        lock = self._lock(project)
        if not lock.acquire(timeout=FIRST_OPEN_BUDGET_S):
            return
        try:
            kept = project.store.load_list()
            if kept is None or kept.body is None:
                self._read_and_keep(project, FIRST_OPEN_BUDGET_S)
        finally:
            lock.release()

    def read_behind(self, project: Project) -> bool:
        """Schedules a read off the request, unless one is already going. True when one was scheduled."""
        lock = self._lock(project)
        if not lock.acquire(blocking=False):
            return False

        def task() -> None:
            try:
                self._read_and_keep(project, BEHIND_BUDGET_S)
            except Exception as exc:       # the class and where, never the text: it can hold a secret
                frame = exc.__traceback__
                while frame.tb_next:
                    frame = frame.tb_next
                log.error("refresh failed: %s at %s:%d", type(exc).__name__,
                          os.path.basename(frame.tb_frame.f_code.co_filename), frame.tb_lineno)
            finally:
                lock.release()

        self._services.behind(task)
        return True
