"""What every call to the outside answers: a value, or one sentence saying what did not happen.

Nothing here reads a clock: a Deadline is given the clock it counts with.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, Optional, Tuple, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Answer(Generic[T]):
    value: Optional[T] = None
    problem: str = ""
    # The host's own status where there was one, so a caller can tell "no such thing" from "a bad minute"
    # without reading the sentence.
    status: int = 0
    # A write that got no usable answer (a timeout, a connection lost, an answer that was empty or not JSON): the board
    # may or may not have done it. Not the same as a refusal, which says it did not.
    unknown: bool = False
    # What went wrong where no status says it, in this service's own words and never the board's: "no answer after 28 s",
    # "connection lost", "answer empty". A call with a status carries the status; one that got no usable 2xx answer carries both.
    cause: str = ""
    # The status of a 2xx answer that could not be used (empty, not JSON, too large, the wrong shape). Not `status`: that stays what
    # it always meant, an answer the board made with a refusal or an error, so no caller reads an unusable 2xx as one.
    http: int = 0
    # The ticket rows a list read left out because their id or identifier cannot be used (board_http): (id, identifier) as text, each
    # "" when it was not text, so a caller can count them once and tell another ticket prefix's from its own. A git host read
    # (githost_http) leaves rows out by wellformed.usable_id too, each as ("", ""): counted, so a page of rows is still a full page.
    dropped: Tuple[Tuple[str, str], ...] = ()

    @property
    def ok(self) -> bool:
        return self.problem == "" and self.value is not None

    @property
    def what_is_known(self) -> str:
        """The status and the cause, and nothing the board said: what a held press keeps and a log line may carry."""
        shown = self.status or self.http
        parts = (["HTTP %d" % shown] if shown else []) + ([self.cause] if self.cause else [])
        return ", ".join(parts) or "no answer"


class Deadline:
    """One budget, in seconds, shared by the reads of one page or one refresh."""

    def __init__(self, total_s: float, now: Callable[[], float]):
        self.total_s = total_s
        self._now = now
        self._started = now()

    def remaining(self) -> float:
        return self.total_s - (self._now() - self._started)

    @property
    def spent_text(self) -> str:
        return "%g seconds" % self.total_s
