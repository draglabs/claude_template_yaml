"""A board that answers from what a test sets and records every call. Opens nothing."""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Tuple

from ..answer import Answer
from ..board import Board, Identity
from ..times import parse_time


class FakeBoard(Board):
    def __init__(self, company: str = "acme", prefix: str = "ACM"):
        self.prefix = prefix                                          # the ticket prefix of the identifiers a created ticket gets
        self.identity = Answer(value=Identity((company,), False))
        self.label_ids: Dict[str, str] = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3"}
        self.project_names: Dict[str, str] = {}
        self.agent_rows: List[Dict[str, Any]] = []
        self.rows_by_label: Dict[str, List[Dict[str, Any]]] = {}      # label id -> ticket rows
        self.rows_by_status: Dict[str, List[Dict[str, Any]]] = {}     # status -> ticket rows
        self.comments_by_issue: Dict[str, List[Dict[str, Any]]] = {}  # ticket id -> comments
        self.problems: Dict[str, str] = {}                            # method name -> sentence: that read fails
        self.run_rows: List[Dict[str, Any]] = []                      # the heartbeat runs `runs` answers with
        self.issues: Dict[str, Dict[str, Any]] = {}                   # ticket id -> the row `issue` answers with
        self.writes: List[Dict[str, Any]] = []                        # every write, as it would be sent
        self.calls: List[Tuple[str, Tuple]] = []
        # Ways a write can go wrong, by call name (add_comment, update_issue, create_issue):
        self.answer_lost: set = set()        # the board does it and the answer never arrives
        self.write_lost: set = set()         # the answer never arrives and the board did nothing
        self.raises: Dict[str, Exception] = {}      # the call raises before anything is done
        self.on_write = None                 # called with the call name just before a write is recorded
        self.together: Optional[int] = None    # when set, `comments` waits until this many are asked at once
        self._barrier: Optional[threading.Barrier] = None
        self._lock = threading.Lock()

    def count(self, method: str) -> int:
        return sum(1 for name, _ in self.calls if name == method)

    def _note(self, method: str, *args) -> Optional[Answer]:
        with self._lock:
            self.calls.append((method, args))
        if method in self.problems:
            return Answer(problem=self.problems[method])
        return None

    def who_am_i(self):
        return self._note("who_am_i") or self.identity

    def labels(self):
        return self._note("labels") or Answer(value=dict(self.label_ids))

    def projects(self):
        return self._note("projects") or Answer(value=dict(self.project_names))

    def agents(self):
        return self._note("agents") or Answer(value=list(self.agent_rows))

    def issues_with_label(self, label_id):
        return self._note("issues_with_label", label_id) or Answer(value=list(self.rows_by_label.get(label_id, [])))

    def issues_with_status(self, status):
        return self._note("issues_with_status", status) or Answer(value=list(self.rows_by_status.get(status, [])))

    def runs(self, limit):
        # The board answers the newest runs first, cut at the limit; so does the fake, whatever order a test wrote them in.
        newest = sorted((dict(one) for one in self.run_rows), key=lambda one: -(parse_time(one.get("createdAt")) or float("-inf")))
        return self._note("runs", limit) or Answer(value=newest[:limit])

    def comments(self, issue_id, newest=None):
        failed = self._note("comments", issue_id, newest)
        if self.together:
            with self._lock:
                if self._barrier is None:
                    self._barrier = threading.Barrier(self.together, timeout=5)
            self._barrier.wait()      # a read that is not side by side with the others never gets past this
        listed = self.comments_by_issue.get(issue_id, [])
        # The board sends a ticket's comments newest first; so does the fake, whatever order a test wrote them in.
        newest_first = sorted(listed, key=lambda one: -(parse_time(one.get("createdAt")) or float("-inf")))
        return failed or Answer(value=newest_first)

    def issue(self, issue_id):
        failed = self._note("issue", issue_id)
        if failed:
            return failed
        row = self.issues.get(issue_id)
        return Answer(value=dict(row)) if row is not None else Answer(problem="reading the ticket could not be done: the board has no such thing (HTTP 404)", status=404)

    def _write(self, call: str, **fields) -> Answer:
        failed = self._note(call, fields.get("ticket"))
        if failed:
            return failed
        if call in self.raises:
            raise self.raises[call]
        if self.on_write:
            self.on_write(call)
        lost = "the board did not answer within 5 seconds"
        if call in self.write_lost:
            return Answer(problem="the call could not be done: " + lost, unknown=True)
        with self._lock:
            self.writes.append(dict(call=call, **fields))
            number = len(self.writes)
        if call in self.answer_lost:
            return Answer(problem="the call could not be done: " + lost, unknown=True)
        return Answer(value={"id": "new-%d" % number, "identifier": "%s-%d" % (self.prefix, 900 + number)})

    def add_comment(self, issue_id, body):
        return self._write("add_comment", ticket=issue_id, body=body)

    def update_issue(self, issue_id, *, comment, label_ids=None, assignee_agent_id="", status=""):
        if status and status != "in_progress":
            return Answer(problem="updating the ticket could not be done: %r is not a status this service sets" % status)
        if status == "in_progress" and not assignee_agent_id:
            # The real board answers 422 to an in_progress update that names no assignee; so does the fake.
            self._note("update_issue", issue_id)
            return Answer(problem="updating the ticket could not be done: the board answered HTTP 422: in_progress needs an assignee", status=422)
        return self._write("update_issue", ticket=issue_id, body=comment,
                           labels=list(label_ids) if label_ids is not None else None, assignee=assignee_agent_id, status=status)

    def create_issue(self, *, title, description, assignee_agent_id, project_id):
        return self._write("create_issue", ticket=None, title=title, body=description, assignee=assignee_agent_id, project=project_id)
