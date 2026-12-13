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
from .agent_names import LEAD, REFACTOR
from .answer import Answer
from .comments import Commits
from .wellformed import ticket_name

IN_PROGRESS = "in_progress"
# A press is sent at once, in the request: its board calls share this much time, and its update is given all that is left of it.
PRESS_BUDGET_S = 30
# A press the board did not answer may still land, long after the service stopped waiting (13, 25 and 60 seconds were all
# seen or tried), and the board does a press as two writes, the update and then its comment, so a slow one may be between them. Its
# button comes back (the label still on), or its comment is found not to have reached the ticket (the label gone, W-H15), only when a
# read begun this long after the service STOPPED WAITING for the update finds no comment of it on the ticket.
GIVE_BACK_AFTER_S = 120
# An in-flight record this much older than its press is one a crash left: no request holds it any more. The press's time, and
# the one re-read after it (which has its own 5 seconds), and the wait for the ticket's lock.
# The press's own comment on the ticket, and the round's label still there this long after it was first seen: the board wrote the
# comment and did not finish the rest. The section then offers one button, "Finish this press".
FINISH_AFTER_S = 600
STALE_INFLIGHT_S = PRESS_BUDGET_S + 15
LANDED, NOT_LANDED, WAIT = "landed", "not landed", "wait"
# W-H15: the round's label is gone and the press's own comment is not on the ticket. Another hand took the ticket out of the round, or the
# board applied the press's update and never wrote its comment (it does them as two writes): the comment alone cannot say which. Either
# way the notes that rode in it did not reach the board, and are the person's unsent drafts again.
LEFT = "left the round"
# Kept at the end of such a press's answer when the read that settled it had the ticket in hand and it stood as the press sets it. W-H16:
# such a press landed, and is recorded `done` with this remark kept (ENDED_LANDED_WITHOUT_COMMENT); its notes are given back all the same.
# The endings here are words for the log and the record; what is decided is decided by the record's code (W-J2, OUTCOMES below).
APPLIED = "the ticket stood as the press sets it"
# W-H16: kept at the end of a LEFT press's answer when the read that settled it had only the lists (the board step), so how the ticket
# stood was not seen (ENDED_DID_NOT_REACH_UNSEEN). Only such a record is upgraded by a later read that has the ticket in hand
# (settle.upgrade); one recorded before W-H16 carries no such end, and is not judged again.
NOT_IN_HAND = "the ticket itself was not in hand to see how it stood"
# Kept at the end of a landed press's answer when a note that went with it is not in its comment (settle.take_sent_drafts): it did not go
# with the press, and stays his draft.
NOTE_KEPT = "a note that went with it is not in its comment, and is kept as a draft"

# W-J2: how a press ended, kept on its record (`outcome`), written by the same statement of the store that records it (with its answer,
# where there is one). The answer stays what it was, for the log and the record; every rule that tells presses apart by how they ended
# reads this code, never the answer.
ENDED_PENDING = "pending"                    # recorded, in flight: no answer yet (or a crash left it so)
ENDED_LANDED = "landed"                      # the board answered the update; the answer is what it said
ENDED_HELD = "held"                          # no answer: the answer is what is known (person_words)
ENDED_GIVEN_BACK = "given_back"              # held, and no sign of it two minutes after the give-up: the button came back
ENDED_COMMENT_SEEN = "comment_seen"          # settled by a read: its own comment on the ticket
ENDED_COMMENT_SEEN_NOTE_KEPT = "comment_seen_note_kept"      # so, with a note that went with it not in that comment (NOTE_KEPT)
ENDED_LABEL_GONE = "label_gone"              # settled by a read: the label gone, its comment not to be looked for, and no notes with it
ENDED_LABEL_GONE_NOTES_HELD = "label_gone_notes_held"        # so, with notes, kept as may have been sent (settle.BLIND)
ENDED_DID_NOT_REACH = "did_not_reach"        # W-H15: the label gone, its comment not on the ticket, the ticket in hand and not as it sets it
ENDED_DID_NOT_REACH_UNSEEN = "did_not_reach_unseen"          # so, read from the lists alone (NOT_IN_HAND): a later read may upgrade it
ENDED_LANDED_WITHOUT_COMMENT = "landed_without_comment"      # W-H16: the ticket stood as the press sets it, its comment not there (APPLIED)
ENDED_LANDED_LATE = "landed_late"            # given back, or said not to have reached the ticket, and its comment found after all
ENDED_LANDED_LATE_NOTE_KEPT = "landed_late_note_kept"        # so, with a note that went with it not in that comment (NOTE_KEPT)
ENDED_UNKNOWN = "unknown"                    # carried over from a store written before the code, by an answer no rule wrote
OUTCOMES = (ENDED_PENDING, ENDED_LANDED, ENDED_HELD, ENDED_GIVEN_BACK, ENDED_COMMENT_SEEN, ENDED_COMMENT_SEEN_NOTE_KEPT, ENDED_LABEL_GONE,
            ENDED_LABEL_GONE_NOTES_HELD, ENDED_DID_NOT_REACH, ENDED_DID_NOT_REACH_UNSEEN, ENDED_LANDED_WITHOUT_COMMENT, ENDED_LANDED_LATE,
            ENDED_LANDED_LATE_NOTE_KEPT, ENDED_UNKNOWN)
# A press refused by the board leaves no record (it is taken back), and one whose ticket came back into the round keeps the code of how it
# ended: its state says it is history.


def outcome(code: str) -> str:
    """A code from the one list, or ValueError: a code is always said, and never one the rules do not know."""
    if code not in OUTCOMES:
        raise ValueError("not a press outcome: %r" % (code,))
    return code


def landed_without_comment(press: Any) -> bool:
    """W-H16: the read that settled it (or a later one) found the ticket standing as the press sets it, and its comment not there."""
    return getattr(press, "outcome", None) == ENDED_LANDED_WITHOUT_COMMENT


def not_seen_in_hand(press: Any) -> bool:
    """W-H16: its comment did not reach the ticket, and the read that found so had only the lists: a later read may upgrade it."""
    return getattr(press, "outcome", None) == ENDED_DID_NOT_REACH_UNSEEN


def note_kept(press: Any) -> bool:
    """It landed with its comment, and a note that went with it is not in that comment: the note stays his draft."""
    return getattr(press, "outcome", None) in (ENDED_COMMENT_SEEN_NOTE_KEPT, ENDED_LANDED_LATE_NOTE_KEPT)


def kept_as_maybe_sent(press: Any) -> bool:
    """The label went, and whether its comment is there could not be told: its notes are kept as may have been sent."""
    return getattr(press, "outcome", None) == ENDED_LABEL_GONE_NOTES_HELD


# The carry-over (W-J2): the endings each rule of an earlier version wrote, as it wrote them, and the code each one means. Literals on
# purpose: they are what is in a store written before the code, whatever the constants above say later.
_CARRIED_ENDINGS = (
    ("settled by a read: the press's own comment was on the ticket after the button had come back, so it landed late; a note that went "
     "with it is not in its comment, and is kept as a draft", ENDED_LANDED_LATE_NOTE_KEPT),
    ("a note that went with it is not in its comment, and is kept as a draft", ENDED_COMMENT_SEEN_NOTE_KEPT),
    ("the ticket stood as the press sets it", ENDED_LANDED_WITHOUT_COMMENT),
    ("the ticket itself was not in hand to see how it stood", ENDED_DID_NOT_REACH_UNSEEN),
    ("the ticket no longer carried the label, and the press's comment could not be looked for, so its notes are kept as may have been "
     "sent", ENDED_LABEL_GONE_NOTES_HELD),
    ("the ticket no longer carried the label and the press's own comment was not on it", ENDED_DID_NOT_REACH),
    ("the press's own comment was on the ticket after the button had come back, so it landed late", ENDED_LANDED_LATE),
    ("the press's own comment was on the ticket", ENDED_COMMENT_SEEN),
    ("the ticket no longer carried the label", ENDED_LABEL_GONE),
    # bccd9f2 to efeb705 (3 December): an update with no answer whose re-read found the label gone, said landed and its drafts deleted
    # as sent; its comment was not looked for. One sentence for each label a press then cleared.
    ("the board's answer was lost; the ticket no longer carried fdr_qa_1", ENDED_LABEL_GONE),
    ("the board's answer was lost; the ticket no longer carried fdr_qa_2", ENDED_LABEL_GONE),
    ("the board's answer was lost; the ticket no longer carried fdr_question", ENDED_LABEL_GONE),
)
# What every version before the code kept of the board's answer to an update (handlers/presses.py ANSWER_KEPT_MAX, 2000 since f49a436):
# the board answers with the whole ticket, so an answer this long that does not parse is one cut there. A literal on purpose, as above.
_CARRIED_ANSWER_MAX = 2000


def carried_over(answer: str, state: str, given_back: bool, unsent: bool) -> str:
    """The code of a press recorded before the code was kept, from the sentence its answer ends with (an ending a rule wrote, tried in
    the order above: a whole late answer with its kept note before the note alone), then from what else its record says: the board's
    answer (JSON, whole or cut at the length kept) landed it, whether it still stands or its ticket came back into the round since
    (superseded: history); in flight it is pending, held it is held, and a held one the service gave back is given back. Any other is
    unknown, which no rule takes. The one place a stored answer's words are read to decide anything, once for each such row."""
    for ending, code in _CARRIED_ENDINGS:
        if answer.endswith(ending):
            return code
    if state == "inflight" and not answer:
        return ENDED_PENDING
    if state == "unconfirmed":
        return ENDED_HELD
    if state == "superseded" and given_back and not unsent:
        return ENDED_GIVEN_BACK
    try:
        if isinstance(json.loads(answer), dict):
            return ENDED_LANDED
    except ValueError:
        if answer.startswith("{") and len(answer) == _CARRIED_ANSWER_MAX:
            return ENDED_LANDED
    return ENDED_UNKNOWN
PLANNING_ROUND = "planning"
START_ROUND = "start"                        # W-J1, W-J22: a ticket in the Backlog, before it is built
ROUNDS = ("1", "2", PLANNING_ROUND, START_ROUND)          # the rounds a press is made in (KINDS)
# A blocker the board has resolved. One in any other status, or whose status the single read does not say, is open: a wrong "open" only
# leaves the ticket to begin by itself when the board resolves it, a wrong "resolved" would start work under a live blocker.
DONE, CANCELLED = "done", "cancelled"
RESOLVED = (DONE, CANCELLED)
# W-J22: the statuses the presses go by. A ticket waits for Start in the Backlog; for QA complete, Accept and Send back In Review.
BACKLOG, TODO, IN_REVIEW, BLOCKED = "backlog", "todo", "in_review", "blocked"
# Start sets `todo`, which the board moves to in_progress by itself within seconds: either is Start landed (as `blocked` is for a Start that
# found an open blocker, which the board moves on when that one closes).
STARTED = (TODO, IN_PROGRESS)
WAITED = (BLOCKED, TODO, IN_PROGRESS)


@dataclass(frozen=True)
class Kind:
    name: str
    round: str
    first_line: str
    remove: str                 # the tag the ticket waits on, which the press takes off; "" for Start (it waits in the Backlog)
    add: Optional[str]          # the tag it gains
    agent: Optional[str]        # the agent it is handed to; None: Start (its builder stays) or the planning presses (the holder is
                                # named again); "" for Send back on round 1 (the agent that wrote the latest `## What to try`)
    hand_over: bool = False     # W-J22: it takes an In Review ticket from the person it is assigned to: assigneeUserId null


KINDS: Dict[str, Kind] = {
    "complete": Kind("complete", "1", comments.COMPLETE, "fdr_qa_1", "dev_refactor", REFACTOR, True),
    "accept": Kind("accept", "2", comments.ACCEPT, "fdr_qa_2", "lead_review", LEAD, True),
    "accept_keep": Kind("accept_keep", "2", comments.ACCEPT_KEEP, "fdr_qa_2", "lead_review", LEAD, True),
    # W-J22: Notify the team on a ticket In Review sends it back, with his note: round 1 to the agent that made the round, round 2 to the
    # refactor developer.
    "back_1": Kind("back_1", "1", comments.BACK, "fdr_qa_1", "dev_build", "", True),
    "back_2": Kind("back_2", "2", comments.BACK, "fdr_qa_2", "dev_refactor", REFACTOR, True),
    "write": Kind("write", PLANNING_ROUND, comments.WRITE, "fdr_question", None, None),
    "cut": Kind("cut", PLANNING_ROUND, comments.CUT, "fdr_question", None, None),
    "start": Kind("start", START_ROUND, comments.START, "", None, None),
}
# The press of a round that sends the ticket back to the team (Notify the team's button on a section In Review).
BACK_OF_ROUND = {"1": "back_1", "2": "back_2"}


@dataclass(frozen=True)
class Planned:
    kind: str
    round: str
    first_line: str
    comment: str
    label_ids: Optional[Tuple[str, ...]]  # the whole set the ticket carries after the press; None: its tags are left as they are (Start)
    assignee: str
    status: str                       # in_progress, todo or blocked (Start)
    waits_on: Tuple[str, ...] = ()    # Start: the open blockers the fresh read named, which make it `blocked`
    clear_user: bool = False          # W-J22: assigneeUserId null in the same update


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


def waits_here(row: Mapping[str, Any], kind: Kind) -> bool:
    """W-J22: whether the ticket, as a read has it, still waits where the press is made: Start in the Backlog; any other press carrying the
    tag it takes off. The one sign every rule reads where it read "the label is still on" before (settle, the stays, a finish)."""
    if kind.name == "start":
        return row.get("status") == BACKLOG
    return any(isinstance(one, Mapping) and one.get("name") == kind.remove for one in row.get("labels") or [])


def carries(row: Mapping[str, Any], tag: str) -> bool:
    """Whether the ticket, as a read has it, carries the tag of this name with an id of its own."""
    return bool(tag) and tag in _labels(row)


def stop_of(kind: Kind) -> str:
    """What the press's round waits at, for the stays (stays.LABEL_OF_ROUND): its tag, or the Backlog for Start."""
    return kind.remove or BACKLOG


def person_of(row: Mapping[str, Any]) -> str:
    """The person a ticket is assigned to (`assigneeUserId`), "" for none."""
    person = row.get("assigneeUserId")
    return person.strip() if isinstance(person, str) else ""


def tried_by(listed: Optional[Sequence[Any]], agent_ids: Sequence[str]) -> str:
    """W-J22: the agent that wrote the latest live `## What to try` comment among those read, when it is one of the board's agents
    (`agent_ids`); "" when there is none such, or that agent is not on the board. Only a comment the board says an agent wrote
    (`authorAgentId`) and whose first line is the heading counts: a person's comment under the heading, one that does not say who wrote
    it, or the heading quoted or lower down in another comment, neither names an agent nor hides the one that made the round."""
    found = comments.newest([one for one in listed or () if isinstance(one, Mapping) and not one.get("deletedAt")
                             and isinstance(one.get("authorAgentId"), str) and one["authorAgentId"].strip()
                             and isinstance(one.get("body"), str) and comments.first_line(one["body"]) == comments.WHAT_TO_TRY])
    author = found["authorAgentId"].strip() if found else ""
    return author if author in set(agent_ids) else ""


# W-J1, W-J22: a Start whose fresh read finds the ticket no longer in the Backlog sends nothing: another hand started it or moved it on.
START_GONE = ("%s is no longer in the Backlog: it has already been started or moved by another hand. Nothing was sent; a note typed "
              "here is kept as your draft.")
NO_BLOCKERS_SAID = ("The board's read of %s did not say which tickets it waits on, so whether it may begin now cannot be told. Nothing "
                    "was sent.")
NOT_IN_REVIEW = "%s is not In Review any more, so this press is not for it now. Nothing was sent. Reload to see where it got to."
NO_PERSON = ("%s is not assigned to a person on the board, so this press is not for it: a ticket In Review is handed on by the person it "
             "is assigned to. Nothing was sent.")
NO_MAKER = "Nothing was sent: the agent to send %s back to cannot be found (%s). Your note is kept here as your draft."
NO_MAKER_COMMENT = "no ## What to try comment among its newest comments was written by an agent this board lists"
NO_MAKER_UNREAD = "its comments could not be read: %s"
NO_NOTE = ("Nothing was sent: a ticket goes back to the team with your note saying why. Write it in the box, then press Send back to the "
           "team again.")


def open_blockers(row: Mapping[str, Any]) -> Optional[Tuple[str, ...]]:
    """The open blockers of a ticket as its single read gives them (`blockedBy`: the list rows do not carry it), each by its identifier
    ("a ticket" for one whose identifier does not read as one, wellformed.ticket_name); None when the read does not carry the list, or
    an entry of it is not a ticket's row (then what it waits on is not known, and nothing is sent). Open: any status but the resolved
    ones, a status not said included. The one place Start's outcome is decided from (decide)."""
    listed = row.get("blockedBy")
    if not isinstance(listed, list) or not all(isinstance(one, Mapping) for one in listed):
        return None
    return tuple(ticket_name(one.get("identifier")) or "a ticket" for one in listed
                 if not (isinstance(one.get("status"), str) and one["status"].strip() in RESOLVED))


def decide(kind_name: str, row: Mapping[str, Any], board_labels: Mapping[str, str], board_agents: Mapping[str, str],
           drafts: Sequence[str], by: str, commits: Commits, maker: str = "", no_maker: str = NO_MAKER_COMMENT) -> Answer[Planned]:
    """The exact update a press sends, from the ticket as its fresh read has it, or why nothing is sent. Every check is made before any
    write. `maker` (Send back on round 1): the agent that wrote the latest `## What to try`, as presses.tried_by found it ("": none,
    and `no_maker` says why: none among the comments read, or they could not be read)."""
    kind = KINDS.get(kind_name)
    ticket = str(row.get("identifier") or "that ticket")
    if kind is None:
        return Answer(problem="That is not a press this page makes. Nothing was sent.")
    on_it = _labels(row)
    if kind.name == "start":
        if not waits_here(row, kind):
            return Answer(problem=START_GONE % ticket)
        found = open_blockers(row)
        if found is None:
            return Answer(problem=NO_BLOCKERS_SAID % ticket)
        return Answer(value=Planned(kind=kind.name, round=kind.round, first_line=kind.first_line,
                                    comment=comments.press_comment(kind.first_line, drafts, by, commits), label_ids=None, assignee="",
                                    status=BLOCKED if found else TODO, waits_on=found))
    if kind.remove not in on_it or (kind.round == "1" and "fdr_qa_2" in on_it):
        return Answer(problem="%s does not carry %s any more, so this press is not for it now. Nothing was sent. "
                              "Reload to see where it got to." % (ticket, kind.remove))
    if kind.hand_over and row.get("status") != IN_REVIEW:
        return Answer(problem=NOT_IN_REVIEW % ticket)
    if kind.hand_over and not person_of(row):
        return Answer(problem=NO_PERSON % ticket)
    if kind.name.startswith("back_") and not drafts:
        return Answer(problem=NO_NOTE)
    missing = []
    add_id = None
    if kind.add:
        add_id = on_it.get(kind.add) or board_labels.get(kind.add)
        if not add_id:
            missing.append("tag named %s" % kind.add)
    agent_id = ""
    if kind.agent:
        agent_id = board_agents.get(kind.agent, "")
        if not agent_id:
            missing.append("agent named %s" % kind.agent)
    if missing:
        return Answer(problem=behind(missing))
    if kind.agent == "":
        if not maker:
            return Answer(problem=NO_MAKER % (ticket, no_maker))
        agent_id = maker
    elif not kind.agent:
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
        label_ids=tuple(ids), assignee=agent_id, status=IN_PROGRESS, clear_user=kind.hand_over))


def start_waits(press: Any) -> Optional[Tuple[str, ...]]:
    """W-J1: what a Start press did, as its record keeps it (`waits_on`): () when it wrote in_progress (no open blocker), the open blockers
    its fresh read named when it wrote no status; None for any other press, and for a Start recorded before this was kept (then which of
    the two it was is not known, and nothing is claimed)."""
    kept = getattr(press, "waits_on", None)
    if getattr(press, "kind", "") != "start" or not isinstance(kept, str):
        return None
    try:
        found = json.loads(kept)
    except ValueError:
        return None
    if not isinstance(found, list) or not all(isinstance(one, str) for one in found):
        return None
    return tuple(found)


def joined(names: Sequence[str]) -> str:
    """Identifiers in a sentence: "A", "A and B", "A, B and C"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def waited(waits: Sequence[str]) -> str:
    """What a Start that wrote no status found, as of the press: the one clause every later line says it by."""
    return ("when Start was pressed it waited on %s, which %s still open, and it begins by itself when %s closes"
            % (joined(waits), "was" if len(waits) == 1 else "were", "that one" if len(waits) == 1 else "the last of them"))


def start_outcome(waits: Optional[Sequence[str]]) -> str:
    """What a Start press did, said in its pressed section for as long as the section is shown: as of the press, never as the present (the
    blocker may close and the board start the ticket meanwhile; the "where it is" line says that)."""
    if waits is None:
        return "It was taken out of the Backlog."
    if not waits:
        return "Started: it was set to Todo, for its builder."
    return "It was set to Blocked: %s." % waited(waits)


def start_head(waits: Optional[Sequence[str]]) -> str:
    """The stage line of a Start's pressed ticket, at the top of its block. As of the press, like start_outcome, and so in the past: the
    line is drawn for a day, and the blocker may close in it (what the ticket does now is the "where it is" line's to say)."""
    if waits is None:
        return "Start pressed."
    if not waits:
        return "Started."
    return "Start pressed while it waited on %s." % joined(waits)


def start_applied(row: Optional[Mapping[str, Any]], press: Any) -> bool:
    """W-H16 for Start (W-J22): a read with the ticket in hand found it standing as the press sets it: out of the Backlog, in Todo (or
    In Progress, where the board moves it within seconds); or, for a Start that found an open blocker, Blocked (or moved on from there).
    Not for a Start recorded before what it found was kept."""
    waits = start_waits(press)
    if row is None or waits is None:
        return False
    return row.get("status") in (WAITED if waits else STARTED)


def landed_unsent(press: Any) -> bool:
    """W-H16: a press the service knows landed (the ticket stood as it sets it) whose comment did not reach the ticket: done, its remark
    kept, its notes given back (their words are on no comment). A done row with `unsent_at` and any other answer is one whose comment
    was found after all (W-H15's "reached after all"), and so is one whose comment was seen since (reached_after_all)."""
    return press.state == "done" and press.unsent_at is not None and landed_without_comment(press) and press.comment_seen_at is None


def reached_after_all(press: Any) -> bool:
    """A press whose comment was said not to have reached the ticket (`unsent_at`) and was then seen on it (`comment_seen_at`). Such a
    press of an earlier stay of a ticket that came back into the round is not made the round's press again (settle.settle_late): its
    record is left as it was, and this is what says the comment was found. What was said is taken back in words (view.unsent_for)."""
    return press.unsent_at is not None and press.comment_seen_at is not None


def gave_up_of(pressed_at: float, gave_up_at: Optional[float]) -> float:
    """When the service stopped waiting for the update. A row with no such time (one a crash left in flight, or one made
    before it was kept) is taken to have given up when its press's time ran out, the latest it could have."""
    return gave_up_at if gave_up_at else pressed_at + PRESS_BUDGET_S


def settle(gave_up: float, began: float, carries: bool, commented: bool, knowable: bool = True) -> str:
    """What a press that got no answer came to. `began` is when the read that looked began, `gave_up` when the service stopped waiting.
    The press's own comment on the ticket: it landed (with the label still on, the board is still applying it, which is landed for the
    purpose of never pressing again). The label gone with no comment of the press: its comment, and the notes in it, did not reach
    the ticket, whether another hand took the label or the press's own update did (LEFT); the label still on and no comment: not landed. Either is judged only by a read begun GIVE_BACK_AFTER_S
    after the give-up (never after the request began): a slow board may still write the press. `knowable` is False for a press whose
    comment cannot be looked for (no closing lines kept, or no note of what was on the ticket when it began): for it the label gone is
    landed, as before W-H15, and the caller keeps its notes as may have been sent. A read that failed is not asked here."""
    if commented or (not carries and not knowable):
        return LANDED
    if began - gave_up < GIVE_BACK_AFTER_S:
        return WAIT
    return NOT_LANDED if carries else LEFT


# What the section's press is, for "Finish this press" (one rule, for the page that offers it and the request that sends it).
FINISH_OFFERED, FINISH_TOO_EARLY, FINISH_IN_FLIGHT = "offered", "too early", "in flight"
FINISH_DONE, FINISH_OTHER_STAY, FINISH_NO_SIGN = "finished", "another stay", "no sign"


def finish_state(press: Any, since: Optional[float], listed: bool, now: float) -> str:
    """Whether Finish this press is offered for a section showing the ticket's stay that began at `since` (qa/stays.py), and if not, why.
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
        elif call == "the re-read" and what.startswith("the ticket no longer carried "):
            said.append("When the ticket was read again it no longer had the %s label, and the press's own comment was not seen on it."
                        % what[len("the ticket no longer carried "):])
        elif call == "the re-read":
            said.append("The ticket could not be read again.")
        elif call == "the comments read":
            said.append("The ticket's comments could not be read.")
    return " ".join(said)
