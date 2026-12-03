"""A harness run as the service keeps it: plain values, no behaviour. The parser (harness.py) makes a `Run`;
the store (store.py) keeps one and hands back rows and details."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, NamedTuple, Tuple

PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"
RESULTS = (PASSED, FAILED, SKIPPED)


@dataclass(frozen=True)
class Case:
    title: str
    result: str
    reason: str = ""


@dataclass(frozen=True)
class Suite:
    title: str
    cases: Tuple[Case, ...]


@dataclass(frozen=True)
class Run:
    """What a build posted, checked. `started` is epoch seconds."""
    app: str
    commit: str
    run_url: str
    started: float
    seconds: float
    suites: Tuple[Suite, ...]

    def count(self, result: str) -> int:
        return sum(1 for suite in self.suites for case in suite.cases if case.result == result)


class RunRow(NamedTuple):
    id: int
    app: str
    commit: str
    run_url: str
    started: float
    seconds: float
    arrived: float
    passed: int
    failed: int
    skipped: int


class RunDetail(NamedTuple):
    row: RunRow
    suites: List[Suite]
