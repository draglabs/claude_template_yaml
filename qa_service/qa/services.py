"""What the service touches, handed to the app whole: the board, the app site, the git host, the harness webhook, the chat's model, a
clock for budgets and a way to run a read behind a page. The real ones are made here; tests make them from the fakes."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from .answer import Deadline
from .appsite import AppSite
from .appsite_http import HttpAppSite
from .board import Board
from .githost import GitHost
from .githost_http import HttpGitHost
from .board_http import HttpBoard
from .registry import Project
from .transport import Transport, UrllibTransport
from .webhook import HARNESS_WEBHOOK_SECRET, Webhook
from .webhook_http import HttpWebhook
from .model import Model
from .model_http import AnthropicModel

# One read of the board or an app is given this long, whatever is left of the budget.
BOARD_TIMEOUT_S = 5
APP_TIMEOUT_S = 5
GIT_TIMEOUT_S = 10
WEBHOOK_TIMEOUT_S = 5


# The shortest period a try run may give the page: below it an open page would ask the service many times a second.
MIN_PAGE_PERIOD_MS = 100


@dataclass(frozen=True)
class PagePeriods:
    """Shorter timer periods for the page, in milliseconds: the poll, its longest backoff, how long a said sentence stays, and the
    Archive's retries. Only the try harness (qa_service/tools/try) sets them, through the services it builds; `real()` never does,
    and no setting, registration key or environment variable reaches them. Unset, the page has fresh.config() and archive.config()."""
    poll_ms: int
    ceiling_ms: int
    said_ms: int
    archive_retry_ms: Tuple[int, ...]
    # The section watches of view.js (a pressed section asked again; a held press's section asked again): None keeps the script's own.
    pending_ms: Optional[Tuple[int, ...]] = None
    held_ms: Optional[Tuple[int, ...]] = None
    # The floors under the reads a request can cause (W-J8, fresh.LISTS_FLOOR_S and TICKET_FLOOR_S): None keeps the service's own.
    lists_floor_ms: Optional[int] = None
    ticket_floor_ms: Optional[int] = None
    # W-J11's refused-press floor (fresh.REFUSED_FLOOR_S): None keeps the service's own.
    refused_floor_ms: Optional[int] = None

    def __post_init__(self):
        lists = [self.archive_retry_ms] + [one for one in (self.pending_ms, self.held_ms) if one is not None]
        floors = (self.lists_floor_ms, self.ticket_floor_ms, self.refused_floor_ms)
        numbers = [self.poll_ms, self.ceiling_ms, self.said_ms] + [one for one in floors if one is not None]
        for one in lists:
            numbers += list(one) if isinstance(one, tuple) and one else ["not a tuple of at least one"]
        if not all(type(one) is int and one >= MIN_PAGE_PERIOD_MS for one in numbers):
            raise ValueError("a page period is a whole number of milliseconds, %d or more, and each list of them has at least one"
                             % MIN_PAGE_PERIOD_MS)

    def watch(self) -> str:
        """The section watches as the page's body carries them (`data-qa-watch`), or "" when this try run keeps the script's own."""
        if self.pending_ms is None and self.held_ms is None:
            return ""
        import json
        return json.dumps({key: list(value) for key, value in (("pending_ms", self.pending_ms), ("held_ms", self.held_ms)) if value},
                          sort_keys=True)


@dataclass(frozen=True)
class Services:
    board_for: Callable[[Project, Deadline], Board]
    appsite_for: Callable[[Project, Deadline], AppSite]
    githost_for: Callable[[Project, Deadline], GitHost]
    monotonic: Callable[[], float]
    behind: Callable[[Callable[[], None]], None]      # runs a read off the request
    webhook_for: Callable[[Project], Webhook]
    later: Callable[[float, Callable[[], None]], None]     # runs a task off the request after this many seconds
    # The board chat's model (W-H5): built with the project's chat key; the caller checks that the project has one.
    model_for: Callable[[Project], Model]
    # The page's timer periods made shorter, for a try run only (PagePeriods); None, always, in the real services.
    page_periods: Optional[PagePeriods] = None


def _in_a_thread(task: Callable[[], None]) -> None:
    threading.Thread(target=task, daemon=True, name="qa-refresh").start()


def _after_a_while(seconds: float, task: Callable[[], None]) -> None:
    timer = threading.Timer(seconds, task)
    timer.daemon = True
    timer.name = "qa-follow"
    timer.start()


def real(transport: Transport = None) -> Services:
    shared = transport or UrllibTransport()

    def board_for(project: Project, deadline: Deadline) -> Board:
        board = project.registration.board
        return HttpBoard(board.base_url, board.company, project.secrets.board_key, shared, deadline, BOARD_TIMEOUT_S, project.secrets.all_values())

    def appsite_for(project: Project, deadline: Deadline) -> AppSite:
        return HttpAppSite(project.registration.repos, project.secrets.app_token, shared, deadline, APP_TIMEOUT_S, project.secrets.all_values())

    def githost_for(project: Project, deadline: Deadline) -> GitHost:
        return HttpGitHost(project.registration.git_api_url, project.registration.repos, project.secrets.repo_tokens,
                           shared, deadline, GIT_TIMEOUT_S, project.secrets.all_values())

    def webhook_for(project: Project) -> Webhook:
        # The caller checks that an address and a secret are set; a missing one is an error here, never an unsigned call.
        return HttpWebhook(project.registration.harness_webhook, project.secrets.webhook_secrets[HARNESS_WEBHOOK_SECRET],
                           shared, WEBHOOK_TIMEOUT_S, project.secrets.all_values())

    def model_for(project: Project) -> Model:
        # The caller checks that the project has a chat key; a missing one is an error here, never a call without it.
        return AnthropicModel(project.secrets.chat_key, project.secrets.all_values())

    return Services(board_for, appsite_for, githost_for, time.monotonic, _in_a_thread, webhook_for, _after_a_while, model_for=model_for)
