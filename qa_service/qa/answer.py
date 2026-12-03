"""What every call to the outside answers: a value, or one sentence saying what did not happen.

Nothing here reads a clock: a Deadline is given the clock it counts with.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, Optional, TypeVar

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

    @property
    def ok(self) -> bool:
        return self.problem == "" and self.value is not None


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
