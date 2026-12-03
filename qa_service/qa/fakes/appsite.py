"""An app site that answers from a table and records what was asked."""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..answer import Answer
from ..appsite import AppSite, Status


class FakeAppSite(AppSite):
    def __init__(self):
        self.statuses: Dict[str, Answer] = {}      # app name -> its answer
        self.calls: List[Tuple[str, str]] = []

    def status(self, app, environment):
        self.calls.append((app, environment))
        return self.statuses.get(app) or Answer(problem="the fake has no status for %s" % app)

    def set(self, app: str, commit: str, flags=(), **fields) -> None:
        self.statuses[app] = Answer(value=Status(app=app, environment="dev", commit=commit, flags=tuple(flags), **fields))
