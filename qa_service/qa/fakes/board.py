"""A board that answers from what a test sets and records every call. Opens nothing."""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Tuple

from ..answer import Answer
from ..board import Board, Identity


class FakeBoard(Board):
    def __init__(self, company: str = "acme"):
        self.identity = Answer(value=Identity((company,), False))
        self.label_ids: Dict[str, str] = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3"}
        self.project_names: Dict[str, str] = {}
        self.agent_rows: List[Dict[str, Any]] = []
        self.rows_by_label: Dict[str, List[Dict[str, Any]]] = {}      # label id -> ticket rows
        self.rows_by_status: Dict[str, List[Dict[str, Any]]] = {}     # status -> ticket rows
        self.comments_by_issue: Dict[str, List[Dict[str, Any]]] = {}  # ticket id -> comments
        self.problems: Dict[str, str] = {}                            # method name -> sentence: that read fails
        self.calls: List[Tuple[str, Tuple]] = []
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

    def comments(self, issue_id, newest=None):
        failed = self._note("comments", issue_id, newest)
        if self.together:
            with self._lock:
                if self._barrier is None:
                    self._barrier = threading.Barrier(self.together, timeout=5)
            self._barrier.wait()      # a read that is not side by side with the others never gets past this
        return failed or Answer(value=list(self.comments_by_issue.get(issue_id, [])))
