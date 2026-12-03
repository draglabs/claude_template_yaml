"""An app site that answers from a table and records what was asked."""
from __future__ import annotations

import threading
from typing import Dict, List, Tuple

from ..answer import Answer
from ..appsite import DEV, PRODUCTION, AppSite, Status


class FakeAppSite(AppSite):
    def __init__(self):
        self.statuses: Dict[Tuple[str, str], Answer] = {}      # (app name, environment) -> its answer
        self.calls: List[Tuple[str, str]] = []
        self._lock = threading.Lock()

    def status(self, app, environment):
        with self._lock:
            self.calls.append((app, environment))
        return self.statuses.get((app, environment)) or Answer(problem="the fake has no %s status for %s" % (environment, app))

    def set(self, app: str, commit: str, flags=(), environment: str = DEV, **fields) -> None:
        fields.setdefault("committed_at", "2026-12-02T21:14:00Z")
        fields.setdefault("deployed_at", "2026-12-03T06:40:00Z")
        if environment == PRODUCTION:
            fields.setdefault("version", "v1.0.0")
        self.statuses[(app, environment)] = Answer(value=Status(app=app, environment=environment, commit=commit,
                                                                flags=tuple(flags), **fields))

    def fail(self, app: str, problem: str, environment: str = DEV) -> None:
        self.statuses[(app, environment)] = Answer(problem=problem)
