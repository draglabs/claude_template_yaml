"""The last refusal of a press that left no record (W-J11), per project, ticket and kind, kept in this process's memory only (lost at a
restart, which costs nothing but a board call).

A press the board refused (its update refused with no press recorded) or whose own read of the ticket failed is remembered with what it
answered and when. The same kind on the same ticket inside the refused-press floor (fresh.refused_floor_s) is answered from it, with its
age, and makes no board call. A press of that kind on that ticket that leaves a record drops it. Only a ticket the press path reached
the board for is ever kept (a forged ticket is refused before, by the page's own list), and the map is capped: an entry past its floor
goes first, then the oldest. Losing one only means the next press asks the board, as it would have without this.
"""
from __future__ import annotations

import threading
from typing import Dict, NamedTuple, Optional, Tuple

Key = Tuple[str, str, str]          # (project, ticket id, kind name)
# What the refused press met: its update refused, or its read of the ticket failed.
REFUSED, UNREAD = "refused", "unread"
# The most entries kept, whatever is posted: more refused (ticket, kind) pairs at once than any project has.
CAP = 1000


class Refusal(NamedTuple):
    what: str          # REFUSED or UNREAD
    sentence: str      # what that press answered
    at: float          # when the board's answer (or its silence) came back, on the app's clock


class Refusals:
    def __init__(self, cap: int = CAP):
        self._cap = cap
        self._kept: Dict[Key, Refusal] = {}
        self._guard = threading.Lock()

    def remember(self, key: Key, what: str, sentence: str, at: float, floor_s: Optional[float] = None) -> None:
        with self._guard:
            self._kept.pop(key, None)
            if len(self._kept) >= self._cap and floor_s is not None:
                for old in [one for one, kept in self._kept.items() if not 0 <= at - kept.at < floor_s]:
                    del self._kept[old]
            while len(self._kept) >= self._cap:
                del self._kept[next(iter(self._kept))]          # the oldest: kept in the order remembered
            self._kept[key] = Refusal(what, sentence, at)

    def answer(self, key: Key, now: float, floor_s: float) -> Optional[Refusal]:
        """The refusal to answer from, when one was remembered for this key less than `floor_s` ago (a clock gone back is not inside)."""
        with self._guard:
            kept = self._kept.get(key)
            if kept is None:
                return None
            if 0 <= now - kept.at < floor_s:
                return kept
            del self._kept[key]
            return None

    def forget(self, key: Key) -> None:
        with self._guard:
            self._kept.pop(key, None)

    def size(self) -> int:
        with self._guard:
            return len(self._kept)
