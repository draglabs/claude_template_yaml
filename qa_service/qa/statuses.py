"""What is running in one environment of one app, from what the service holds: the app's last answer and
what its build posted. Decides only: no request, no file, no clock.

The rule: an app that has a status address is asked, and only its answer counts. A post is never shown for
such an app, not even while it does not answer: a post is older than the app's own word and would read as
current. An app with no address shows what its build posted.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping, Optional, Tuple

from .appsite import DEV, Status

if TYPE_CHECKING:
    from .store import StatusRow

ANSWERING, NOT_ANSWERING, NOT_ASKED, POSTED, NOTHING_POSTED = "answering", "not answering", "not asked", "posted", "nothing posted"
UNREADABLE = "the status kept for it could not be read"


@dataclass(frozen=True)
class Seen:
    state: str
    status: Optional[Status] = None       # what to show; while not answering, what it last said
    at: Optional[float] = None            # when that status was answered or posted
    problem: str = ""                     # while not answering: what the latest ask came to
    tried_at: Optional[float] = None      # while not answering: when the latest ask was made

    @property
    def current(self) -> bool:
        """The status is the app's present word (answered at its last ask, or posted), not what it once said."""
        return self.state in (ANSWERING, POSTED)


def seen(has_address: bool, asked: Optional[StatusRow], posted: Optional[StatusRow]) -> Seen:
    if has_address:
        if asked is None:
            return Seen(NOT_ASKED)
        last = Status.from_json(asked.body) if asked.body is not None else None
        if asked.problem or (asked.body is not None and last is None):
            return Seen(NOT_ANSWERING, last, asked.at if last else None, asked.problem or UNREADABLE, asked.tried_at)
        return Seen(ANSWERING, last, asked.at)
    status = Status.from_json(posted.body) if posted is not None and posted.body is not None else None
    if status is None:
        return Seen(NOTHING_POSTED)
    return Seen(POSTED, status, posted.at)


def for_repo(repo: Any, environment: str, rows: Mapping[Tuple[str, str, str], StatusRow]) -> Seen:
    """One environment of one registered repo, from the store's rows (store.load_statuses)."""
    address = repo.dev_status_url if environment == DEV else repo.prod_status_url
    return seen(bool(address), rows.get((repo.name, environment, "asked")), rows.get((repo.name, environment, "posted")))
