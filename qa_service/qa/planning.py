"""Section 6: the planning tickets waiting for the stakeholder.

Decides only: no request, no file, no clock. A planning ticket is an open ticket of the board's Planning project that
carries `fdr_question` and is assigned to `FW_Strategist`. The view shows the Strategist's last comment and nothing
else of it, and one button: Write the ticket, then Cut the ticket.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence

from . import comments
from .answer import Answer
from .agent_names import STRATEGIST
from .waiting import _text, label_names, words
from .wellformed import is_ticket_name

LABEL = "fdr_question"
STAGE_PLANNING, STAGE_WRITTEN = "Planning", "Written, ready to cut"
# A ticket in one of these is finished: it is not waiting for him.
CLOSED = ("done", "cancelled")
# How many of a ticket's newest comments are read; his "Write the ticket" is among the newest few.
COMMENTS_READ = 20


@dataclass(frozen=True)
class PlanningTicket:
    id: str
    identifier: str
    title: str
    written: bool = False
    strategist_last: str = ""
    since: float = 0.0                   # shown as how long it has waited (qa/stays.py); never which stay it is
    comments_problem: str = ""
    stay_began: Optional[float] = None   # which stay of the ticket under fdr_question the list shows (qa/stays.py)
    waited_at_least: bool = False        # since is a lower bound: shown as "at least" (qa/stays.py)

    @property
    def stage_words(self) -> str:
        return STAGE_WRITTEN if self.written else STAGE_PLANNING

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PlanningTicket":
        return cls(**data)


def is_planning(labels: Collection[str], holder: str) -> bool:
    """Whether a ticket of the Planning project carrying these labels, held by the agent of this name, is a planning ticket (W-J12: the
    one kind of ticket asking him that has Planning's own section, and so no team round)."""
    return LABEL in labels and holder == STRATEGIST


def select(rows: Sequence[Mapping[str, Any]], project_id: str, strategist_id: str, prefix: str) -> List[Mapping[str, Any]]:
    """The rows that are planning tickets, once each."""
    found, seen = [], set()
    for row in rows:
        issue_id, identifier = _text(row.get("id")), _text(row.get("identifier"))
        if (LABEL in label_names(row) and issue_id and issue_id not in seen and identifier.startswith(prefix + "-")
                and is_ticket_name(row.get("identifier"), prefix)
                and _text(row.get("projectId")) == project_id and _text(row.get("assigneeAgentId")) == strategist_id
                and _text(row.get("status")) not in CLOSED):
            seen.add(issue_id)
            found.append(row)
    return found


def refused(rows: Sequence[Mapping[str, Any]], prefix: str) -> int:
    """W-J7: the rows of the planning list of this board whose identifier is not a ticket name (wellformed.is_ticket_name): not drawn, and
    counted with the tickets that could not be read. Each once."""
    return len({_text(row.get("id")) or repr(row.get("identifier")) for row in rows
                if LABEL in label_names(row) and _text(row.get("identifier")).startswith(prefix + "-") and not is_ticket_name(row.get("identifier"), prefix)})


def tickets_from(rows: Sequence[Mapping[str, Any]], read: Mapping[str, Answer], strategist_id: str) -> List[PlanningTicket]:
    """The selected rows as tickets, longest-waiting first once their stays are stamped on (stays.stamped). `read` holds each ticket's comments (or why not);
    `strategist_id` is the id of the agent named FW_Strategist."""
    found = []
    for row in rows:
        issue_id = _text(row["id"])
        answer = read.get(issue_id)
        listed = answer.value if answer is not None and answer.ok else []
        problem = answer.problem if answer is not None and not answer.ok else ("" if answer is not None else "its comments were not read")
        found.append(PlanningTicket(
            id=issue_id, identifier=_text(row["identifier"]), title=words(row.get("title")) or _text(row["identifier"]),
            written=comments.stakeholder_said(listed, comments.WRITE), strategist_last=comments.strategists_last(listed, strategist_id),
            comments_problem=problem))
    found.sort(key=lambda one: (one.since == 0.0, one.since, one.identifier))
    return found
