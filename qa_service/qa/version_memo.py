"""The poll remembers its version (W-J20). Decides only: no request, no file, no clock.

`/view/version` answered by building the whole view to digest it: 13 ms a poll at 30 open tickets, 46 to 53 ms at 500; a signed-in
viewer polling 50 times a second took a core. Now the version is remembered, per project, under a key made of everything the poll's build
reads that is not in the store (the person, so his role and his drafts; the sub-tab, the tab an open Archive names, the phase, framed or
not; the deployed framework commit), and is used again only while:

- the store's revision is the one it was built at (store.revision: one number every write of a drawn table moves, by trigger, in the
  write's own transaction), so nothing it was drawn from was written since;
- the project's registration is the very one it was built under (a settings change makes a new one);
- the clock has crossed no turn (view.clock_turns: every time at which the clock alone can change the version) between its build and
  now, each turn widened by TURN_EPS either side, so a rounding of `now - t < C` against `now < t + C` decides nothing.

Built when it is not so, and kept only when the store's revision was the same before and after the build. So a remembered answer is
the answer the build would give at that request, always; where that cannot be told (`window` is None) nothing is kept. With CHECK_ENV set
(the tests set it, never production) every remembered answer is built again and compared, and a difference is an error.
"""
from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Hashable, Optional, Sequence, Tuple

# How many versions are kept for one project (one for each person, sub-tab, phase and frame asked lately): the least lately asked goes.
PER_PROJECT = 32
# How close to a turn of the clock a version is not used (seconds): far more than a rounding of the clock's float, far less than any wait.
TURN_EPS = 0.001
# Set to "1" by the test suite only: each remembered answer is built again and compared.
CHECK_ENV = "QA_VERSION_MEMO_CHECK"


def checking() -> bool:
    return os.environ.get(CHECK_ENV) == "1"


@dataclass(frozen=True)
class Answer:
    """What the poll needs of the view it would build: the version, whether the waiting list is drawn (its head's "Read N ago."), and
    whether boards are drawn (the Complete lane's read, archive handlers.board_shown)."""
    version: str
    listed: bool
    boards: bool


@dataclass(frozen=True)
class _Kept:
    registration: Any
    revision: Tuple[str, int]
    after: float
    before: float
    answer: Answer


def window(turns: Sequence[float], now: float) -> Optional[Tuple[float, float]]:
    """(after, before): the version built at `now` holds for a request at a time strictly between them, the turns either side of `now`
    widened by TURN_EPS; None when `now` is within TURN_EPS of a turn (it is not to be kept)."""
    if any(abs(turn - now) <= TURN_EPS for turn in turns):
        return None
    after = max((turn + TURN_EPS for turn in turns if turn < now), default=-math.inf)
    before = min((turn - TURN_EPS for turn in turns if turn > now), default=math.inf)
    return after, before


class Memo:
    """The versions remembered, for every project of the service: a small LRU per project. Thread-safe."""

    def __init__(self, size: int = PER_PROJECT):
        self._size = size
        self._lock = threading.Lock()
        self._projects: Dict[str, "OrderedDict[Hashable, _Kept]"] = {}
        self.used = 0              # how many polls it answered (measured, and the tests' proof that it is used)

    def find(self, project: str, key: Hashable, registration: Any, revision: Tuple[str, int], now: float) -> Optional[Answer]:
        with self._lock:
            kept = self._projects.get(project, {}).get(key)
            if kept is None or kept.registration is not registration or kept.revision != revision or not kept.after < now < kept.before:
                return None
            self._projects[project].move_to_end(key)
            self.used += 1
            return kept.answer

    def keep(self, project: str, key: Hashable, registration: Any, revision: Tuple[str, int], between: Tuple[float, float],
             answer: Answer) -> None:
        with self._lock:
            found = self._projects.setdefault(project, OrderedDict())
            found[key] = _Kept(registration, revision, between[0], between[1], answer)
            found.move_to_end(key)
            while len(found) > self._size:
                found.popitem(last=False)

    def size(self, project: str) -> int:
        with self._lock:
            return len(self._projects.get(project, {}))
