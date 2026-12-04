"""Services for tests: a fake board and app site for every project, and a `behind` that waits to be told."""
from __future__ import annotations

from typing import Callable, Dict, List, Tuple

from ..registry import Project
from ..services import Services
from .appsite import FakeAppSite
from .board import FakeBoard
from .githost import FakeGitHost
from .model import FakeModel
from .webhook import FakeWebhook


class FakeServices:
    def __init__(self, monotonic: Callable[[], float]):
        self.boards: Dict[str, FakeBoard] = {}
        self.appsites: Dict[str, FakeAppSite] = {}
        self.githosts: Dict[str, FakeGitHost] = {}
        self.webhooks: Dict[str, FakeWebhook] = {}
        self.models: Dict[str, FakeModel] = {}
        self.tasks: List[Callable[[], None]] = []
        self.delayed: List[Tuple[float, Callable[[], None]]] = []      # tasks asked for after a wait: run only when a test says
        # The Project each interface was built for, in order: a test reads the key, token or address it was built with.
        self.built: List[Tuple[str, Project]] = []
        self.services = Services(
            board_for=self._board_for,
            appsite_for=lambda project, deadline: self.appsite(self._note("appsite", project)),
            githost_for=lambda project, deadline: self.githost(self._note("githost", project)),
            monotonic=monotonic, behind=self.tasks.append,
            webhook_for=lambda project: self.webhook(self._note("webhook", project)),
            later=lambda seconds, task: self.delayed.append((seconds, task)),
            model_for=lambda project: self.model(self._note("model", project)))

    def _board_for(self, project: Project, deadline) -> FakeBoard:
        board = self.board(self._note("board", project))
        board.deadline = deadline          # what the real board built for this call would be bounded by
        return board

    def _note(self, kind: str, project: Project) -> str:
        self.built.append((kind, project))
        return project.registration.project

    def board(self, project: str) -> FakeBoard:
        return self.boards.setdefault(project, FakeBoard())

    def appsite(self, project: str) -> FakeAppSite:
        return self.appsites.setdefault(project, FakeAppSite())

    def githost(self, project: str) -> FakeGitHost:
        return self.githosts.setdefault(project, FakeGitHost())

    def webhook(self, project: str) -> FakeWebhook:
        return self.webhooks.setdefault(project, FakeWebhook())

    def model(self, project: str) -> FakeModel:
        return self.models.setdefault(project, FakeModel())

    def run_later(self) -> int:
        """Runs, once each, the tasks that were asked for after a wait (they may ask for more: those wait for the next call)."""
        waiting, self.delayed = self.delayed, []
        for _, task in waiting:
            task()
        return len(waiting) + self.run_behind()

    def run_behind(self) -> int:
        """Runs what was scheduled behind pages, one after another; how many ran."""
        ran = 0
        while self.tasks:
            self.tasks.pop(0)()
            ran += 1
        return ran
