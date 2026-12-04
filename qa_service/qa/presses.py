"""What each press sends and changes, and what makes it refusable.

Decides only: no request, no file, no clock. Given the ticket as the board has it now, the label and agent ids the
board has, his drafts, who is pressing and the deployed commits, it answers the exact comment and the exact update, or
one sentence saying why nothing is sent.
"""
from __future__ import annotations

import json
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
# A press the board did not answer may still land, long after the service stopped waiting (13, 25 and 60 seconds were all
# seen or tried). Its button comes back only when a read begun this long after the service STOPPED WAITING for the update
# finds neither sign of it (the label gone, the press's own comment on the ticket).
GIVE_BACK_AFTER_S = 120
# An in-flight record this much older than its press is one a crash left: no request holds it any more. The press's time, and
# the one re-read after it (which has its own 5 seconds), and the wait for the ticket's lock.
# The press's own comment on the ticket, and the round's label still there this long after it was first seen: the board wrote the
# comment and did not finish the rest. The section then offers one button, "Finish this press".
FINISH_AFTER_S = 600
STALE_INFLIGHT_S = PRESS_BUDGET_S + 15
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
    # False: the press is the label change alone (Rundown read, W-H9). It writes no comment, sets no status and names no assignee, so its
    # one sign of landing is the label gone: it carries no notes and has no comment sign, and Finish this press never applies to it.
    comment: bool = True


KINDS: Dict[str, Kind] = {
    "complete": Kind("complete", "1", comments.COMPLETE, "fdr_qa_1", None, "FW_Refactor_Developer"),
    "accept": Kind("accept", "2", comments.ACCEPT, "fdr_qa_2", "lead_review", "FW_Paperclip_Lead"),
    "accept_keep": Kind("accept_keep", "2", comments.ACCEPT_KEEP, "fdr_qa_2", "lead_review", "FW_Paperclip_Lead"),
    "write": Kind("write", PLANNING_ROUND, comments.WRITE, "fdr_question", None, None),
    "cut": Kind("cut", PLANNING_ROUND, comments.CUT, "fdr_question", None, None),
    # Behind the `rundowns` switch: the press handler does not take it while the switch is off.
    "rundown": Kind("rundown", "rundown", "Rundown read", "fdr_review_pending", None, None, comment=False),
}
# A ticket whose rundown is read is closed: the one status Rundown read is for.
CLOSED_STATUS = "done"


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


def name_of(kind_name: str) -> str:
    """A press's name on the page: its first line, or, for one that writes no comment (Rundown read), its name all the same."""
    kind = KINDS.get(kind_name)
    return kind.first_line if kind is not None else comments.FIRST_LINES.get(kind_name, kind_name)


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
    if not kind.comment:
        return _label_only(kind, row, on_it, ticket)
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


def _label_only(kind: Kind, row: Mapping[str, Any], on_it: Mapping[str, str], ticket: str) -> Answer[Planned]:
    """Rundown read: the ticket's labels as the fresh read shows them, less the one removed, and nothing else. Only a closed ticket: one
    reopened since (a comment on a closed ticket does that) is not waiting for its rundown to be read."""
    if row.get("status") != CLOSED_STATUS:
        return Answer(problem="%s is no longer closed: it was reopened (a comment on a closed ticket does that), so its rundown is not "
                              "waiting to be read now. Nothing was sent; it leaves this list at the next read of the board." % ticket)
    remove_id = on_it[kind.remove]
    return Answer(value=Planned(kind=kind.name, round=kind.round, first_line=kind.first_line, comment="",
                                label_ids=tuple(one for one in _ids(row, on_it) if one != remove_id), assignee="", status="",
                                since=0.0))


def gave_up_of(pressed_at: float, gave_up_at: Optional[float]) -> float:
    """When the service stopped waiting for the update. A row with no such time (one a crash left in flight, or one made
    before it was kept) is taken to have given up when its press's time ran out, the latest it could have."""
    return gave_up_at if gave_up_at else pressed_at + PRESS_BUDGET_S


def settle(gave_up: float, began: float, carries: bool, commented: bool) -> str:
    """What a press that got no answer came to. `began` is when the read that looked began, `gave_up` when the service stopped waiting.
    The label gone, or the press's own comment on the ticket: it landed (the comment with the label still on means the board is
    still applying it, which is landed for the purpose of never pressing again). Neither: it is waited for until a read begun
    GIVE_BACK_AFTER_S after the give-up (never after the request began) still finds neither. A read that failed is not asked here."""
    if not carries or commented:
        return LANDED
    return NOT_LANDED if began - gave_up >= GIVE_BACK_AFTER_S else WAIT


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


# What the section's press is, for "Finish this press" (one rule, for the page that offers it and the request that sends it).
FINISH_OFFERED, FINISH_TOO_EARLY, FINISH_IN_FLIGHT = "offered", "too early", "in flight"
FINISH_DONE, FINISH_OTHER_STAY, FINISH_NO_SIGN = "finished", "another stay", "no sign"


def finish_state(press: Any, since: float, listed: bool, now: float) -> str:
    """Whether Finish this press is offered for a section showing the ticket's stay that began at `since`, and if not, why.
    `listed`: the ticket is in a list it waits in. The rest known applied (a finish the board answered, a read that found the
    label gone), or the ticket in no list, is FINISH_DONE; a press of an earlier stay is never finished from a later one."""
    if press is None or press.state != "done":
        return FINISH_NO_SIGN
    if press.since != since:
        return FINISH_OTHER_STAY
    if press.rest_at is not None or not listed:
        return FINISH_DONE
    if press.comment_seen_at is None:
        return FINISH_NO_SIGN
    if now - press.comment_seen_at < FINISH_AFTER_S:
        return FINISH_TOO_EARLY
    tried = json.loads(press.finishes or "[]")
    if tried and tried[-1].get("held") and now - tried[-1]["at"] < GIVE_BACK_AFTER_S:
        return FINISH_IN_FLIGHT
    return FINISH_OFFERED


def refusal_words(answer: Answer) -> str:
    """A refusal said for a person: the board's refusal in plain words, then its status in brackets. Never the board's words beyond
    what it gave as its own reason (already redacted and cut short on the real side)."""
    if answer.status in (401, 403):
        plain = "it refused this project's key"
    elif answer.status == 404:
        plain = "it has no such ticket"
    else:
        marker = "HTTP %d: " % answer.status
        words = answer.problem.split(marker, 1)[1].strip() if marker in answer.problem else ""
        plain = 'it said "%s"' % words.rstrip(".") if words else "it gave no reason"
    return "%s (HTTP %d)" % (plain, answer.status) if answer.status else plain


def person_words(known: str) -> str:
    """What is known of a held press (the terse form kept on the row and in the log) said for a person, a sentence for each part."""
    said = []
    for part in [one.strip() for one in (known or "").split(";") if one.strip()]:
        call, _, what = part.partition(": ")
        if call == "the update":
            if what.startswith("no answer after "):
                said.append("The board did not answer in %s." % what[len("no answer after "):].replace(" s", " seconds"))
            elif what == "connection lost":
                said.append("The connection to the board was lost.")
            elif what.startswith("HTTP") and ", answer" in what:
                said.append("The board answered, but its answer could not be read (%s)." % what.split(",")[0])
            elif what.startswith("HTTP"):
                said.append("The board answered with an error of its own (%s)." % what)
            else:
                said.append("The board gave no usable answer.")
        elif call == "the re-read" and what.startswith("the ticket still carried "):
            said.append("When the ticket was read again it still had the %s label." % what[len("the ticket still carried "):])
        elif call == "the re-read":
            said.append("The ticket could not be read again.")
        elif call == "the comments read":
            said.append("The ticket's comments could not be read.")
    return " ".join(said)
