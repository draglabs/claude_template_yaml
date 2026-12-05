"""When a board refresh reads a ticket's comments again (W-H7 fix 2). Decides only: no request, no file, no clock.

A refresh lists the waiting and planning tickets (one call per label) and then reads each one's comments, which made a refresh cost one
call per ticket. Now a ticket's comments are kept with the `updatedAt` of the row they were read with, and read again only when:

- `may_have_changed`: the row's `updatedAt` is not the one they were read at (or the row has none). THE ONE ASSUMPTION: a new comment
  moves its ticket's `updatedAt` on the board. It rests on a read of a real board (2026-12-04): of 251 tickets with comments, none had an
  `updatedAt` older than its newest comment, and 90 had it within 2 seconds of it. Whether an EDITED or a DELETED comment moves it is not
  known (the board held none ever edited): that is covered by the safety net alone;
- the ticket has a press the board did not answer (a held press): W-H4 needs its own comment seen, so it is read at every refresh;
- it was never read, or its last read failed, or it was read for another number of comments;
- the safety net: it was last read SAFETY_S ago, less a share of that fixed for each ticket (`spread`), so that the tickets do not all
  fall due on one refresh. Each ticket's comments are so read at least once every SAFETY_S, at most once in half of it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from .answer import Answer
from .wellformed import as_kept

# The safety net: every ticket's comments are read again at least once in this long, whatever its `updatedAt` says.
SAFETY_S = 1800


@dataclass(frozen=True)
class Kept:
    """A ticket's comments as last read: the row's `updatedAt` then, when, how many were asked for, and what came (or why not)."""
    updated_at: str
    read_at: float
    newest: int
    body: Optional[str]           # the comments as JSON; None when the read failed
    problem: str = ""

    def answer(self) -> Answer:
        return Answer(value=json.loads(self.body)) if self.body is not None and not self.problem else Answer(problem=self.problem)

    def as_written(self) -> bool:
        """Whether the kept comments are what this code keeps: comments kept before the cleaning (wellformed.py) may hold half of a
        character, and are read again."""
        try:
            as_kept(self.body)
            return True
        except (ValueError, RecursionError, TypeError):
            return False


def may_have_changed(row_updated_at: Any, kept_updated_at: str) -> bool:
    """THE rule: a ticket's comments may have changed since they were read when its row's `updatedAt` is not the one they were read at.
    A row with no `updatedAt` string may always have."""
    return not isinstance(row_updated_at, str) or not row_updated_at or row_updated_at != kept_updated_at


def spread(ticket_id: str) -> float:
    """A share of SAFETY_S, fixed for a ticket (from its id), up to half of it: how much sooner its safety read falls due."""
    return int(hashlib.sha256(ticket_id.encode("utf-8")).hexdigest(), 16) % (SAFETY_S // 2)


def must_read(row: Mapping[str, Any], kept: Optional[Kept], newest: int, held: bool, now: float) -> bool:
    """Whether this refresh reads the ticket's comments, or uses the ones kept."""
    if held or kept is None or kept.problem or kept.body is None or kept.newest != newest or not kept.as_written():
        return True
    if may_have_changed(row.get("updatedAt"), kept.updated_at):
        return True
    return now - kept.read_at >= SAFETY_S - spread(str(row.get("id")))


def after_read(row: Mapping[str, Any], newest: int, answer: Answer, now: float) -> Kept:
    """What is kept of a read just made."""
    updated = row.get("updatedAt") if isinstance(row.get("updatedAt"), str) else ""
    if answer.ok:
        return Kept(updated, now, newest, json.dumps(list(answer.value)), "")
    return Kept(updated, now, newest, None, answer.problem or "the comments could not be read")


class Reads:
    """One refresh's use of the kept reads: `kept` as the store held them, `held` the tickets with a held press; `fresh` what this
    refresh read or reused, by ticket, to keep afterwards (a ticket no longer listed is not in it, so it is dropped)."""

    def __init__(self, kept: Mapping[str, Kept], held: set, now: float):
        self.kept, self.held, self.now = dict(kept), set(held), now
        self.fresh: Dict[str, Kept] = {}

    def reuse(self, row: Mapping[str, Any], newest: int) -> Optional[Answer]:
        """The kept comments when this refresh need not read them; None when it must."""
        ticket = str(row.get("id"))
        kept = self.kept.get(ticket)
        if must_read(row, kept, newest, ticket in self.held, self.now):
            return None
        self.fresh[ticket] = kept
        return kept.answer()

    def read(self, row: Mapping[str, Any], newest: int, answer: Answer) -> Answer:
        self.fresh[str(row.get("id"))] = after_read(row, newest, answer, self.now)
        return answer

