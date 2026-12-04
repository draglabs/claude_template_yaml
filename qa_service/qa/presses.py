"""What each press sends and changes, and what makes it refusable.

Decides only: no request, no file, no clock. Given the ticket as the board has it now, the label and agent ids the
board has, his drafts, who is pressing and the deployed commits, it answers the exact comment and the exact update, or
one sentence saying why nothing is sent.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import comments
from .answer import Answer
from .comments import Commits
from .times import parse_time
from .waiting import since_of

IN_PROGRESS = "in_progress"
# A press is sent at once, in the request: its board calls share this much time, and its update is given all that is left of it.
PRESS_BUDGET_S = 30
# A press the board did not answer may still land. While the ticket still shows the label, it is not taken as "did not
# land" until this long after the press, and the ticket is not pressed again before then.
LANDING_HOLD_S = 30
LANDED, NOT_LANDED, WAIT = "landed", "not landed", "wait"
PLANNING_ROUND = "planning"


@dataclass(frozen=True)
class Kind:
    name: str
    round: str
    first_line: str
    remove: str                 # the label the ticket waits on, which the press clears
    add: Optional[str]          # the label it gains
    agent: Optional[str]        # the agent it is handed to; None: the same holder is named again


KINDS: Dict[str, Kind] = {
    "complete": Kind("complete", "1", comments.COMPLETE, "fdr_qa_1", None, "FW_Refactor_Developer"),
    "accept": Kind("accept", "2", comments.ACCEPT, "fdr_qa_2", "lead_review", "FW_Paperclip_Lead"),
    "accept_keep": Kind("accept_keep", "2", comments.ACCEPT_KEEP, "fdr_qa_2", "lead_review", "FW_Paperclip_Lead"),
    "write": Kind("write", PLANNING_ROUND, comments.WRITE, "fdr_question", None, None),
    "cut": Kind("cut", PLANNING_ROUND, comments.CUT, "fdr_question", None, None),
}


@dataclass(frozen=True)
class Planned:
    kind: str
    round: str
    first_line: str
    comment: str
    label_ids: Tuple[str, ...]        # the whole set the ticket carries after the press
    assignee: str
    status: str
    since: float                      # when the ticket began waiting: which stay in the round this press is for


def behind(what: Sequence[str]) -> str:
    return ("The board is behind the framework: it has no %s. Nothing was posted. The board needs a sync "
            "(paperclip_company.py sync), and then this can be pressed." % " and no ".join(what))


def _labels(row: Mapping[str, Any]) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for one in row.get("labels") or []:
        if isinstance(one, Mapping) and isinstance(one.get("name"), str) and isinstance(one.get("id"), str):
            found.setdefault(one["name"].strip(), one["id"].strip())
    return found


def _ids(row: Mapping[str, Any], by_name: Mapping[str, str]) -> List[str]:
    listed = row.get("labelIds")
    if isinstance(listed, list):
        return [one for one in listed if isinstance(one, str) and one]
    return list(by_name.values())


def decide(kind_name: str, row: Mapping[str, Any], board_labels: Mapping[str, str], board_agents: Mapping[str, str],
           drafts: Sequence[str], by: str, commits: Commits) -> Answer[Planned]:
    kind = KINDS.get(kind_name)
    ticket = str(row.get("identifier") or "that ticket")
    if kind is None:
        return Answer(problem="That is not a press this page makes. Nothing was sent.")
    on_it = _labels(row)
    if kind.remove not in on_it or (kind.name == "complete" and "fdr_qa_2" in on_it):
        return Answer(problem="%s does not carry %s any more, so this press is not for it now. Nothing was sent. "
                              "Reload to see where it got to." % (ticket, kind.remove))
    missing = []
    add_id = None
    if kind.add:
        add_id = on_it.get(kind.add) or board_labels.get(kind.add)
        if not add_id:
            missing.append("label named %s" % kind.add)
    agent_id = ""
    if kind.agent:
        agent_id = board_agents.get(kind.agent, "")
        if not agent_id:
            missing.append("agent named %s" % kind.agent)
    if missing:
        return Answer(problem=behind(missing))
    if not kind.agent:
        # The board refuses in_progress with no assignee in the same update, so the holder it has is named again.
        holder = row.get("assigneeAgentId")
        if not isinstance(holder, str) or not holder.strip():
            return Answer(problem="%s has no agent assigned, and the board refuses in_progress without one. "
                                  "Nothing was sent." % ticket)
        agent_id = holder.strip()
    remove_id = on_it[kind.remove]
    ids = [one for one in _ids(row, on_it) if one != remove_id]
    if add_id and add_id not in ids:
        ids.append(add_id)
    return Answer(value=Planned(
        kind=kind.name, round=kind.round, first_line=kind.first_line,
        comment=comments.press_comment(kind.first_line, drafts, by, commits),
        label_ids=tuple(ids), assignee=agent_id, status=IN_PROGRESS, since=since_of(row)))


def settle(pressed_at: float, carries: bool, now: float) -> str:
    """What a press that got no answer came to, from whether the ticket still carries the round's label now.
    No longer carrying it: it landed. Carrying it: it did not land, once the hold has passed; before that, wait."""
    if not carries:
        return LANDED
    return WAIT if now - pressed_at < LANDING_HOLD_S else NOT_LANDED


def hold_left(pressed_at: float, now: float) -> int:
    """Whole seconds of the hold that remain; 0 when it has passed."""
    return max(0, int(LANDING_HOLD_S - (now - pressed_at) + 0.999))


def returned(row: Mapping[str, Any], pressed_at: float, comments_after: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a ticket that carries the round's label again entered the round after a press that stands.
    With a blocked time (`blockedTransitionAt`) it is that time being later than the press. Without one nothing is
    inferred from `updatedAt`: a comment an agent wrote after the press (an agent author, or a `## What to try` or
    `## Review` comment) is the evidence that the label was set again; with none, it did not return."""
    blocked = parse_time(row.get("blockedTransitionAt"))
    if blocked:
        return blocked > pressed_at
    for one in comments_after:
        if not isinstance(one, Mapping) or one.get("deletedAt"):
            continue
        at = parse_time(one.get("createdAt"))
        first = comments.first_line(one.get("body"))
        if at is not None and at > pressed_at and (comments.author_kind(one) == "agent" or first.startswith(("## What to try", "## Review"))):
            return True
    return False
