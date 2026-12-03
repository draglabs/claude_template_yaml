"""QA complete, Accept, Write the ticket and Cut the ticket.

One press at a time per ticket, from the fresh read to the record. It is: refuse early what the record already says,
read the ticket fresh, settle an earlier press of that round, decide (presses.decide), claim the drafts, record the press
in flight, send ONE update that carries the comment with the labels, the assignee and the status, then keep what the board
answered and remove the drafts it carried. A refused update takes the record back. An update that got no answer is not
known: the ticket is read again, and the label says whether it landed.
"""
from __future__ import annotations

import json
import secrets

from .. import comments, presses
from ..web import Request, Response
from . import section

ANSWER_KEPT_MAX = 2000
ALREADY = "%s has already been pressed for this round (%s, by %s), so nothing was sent again. One press per ticket per round."
OUT_OF_DATE = ("This page is out of date for %s: it was drawn before that round was pressed. Nothing was sent. "
               "Reload to see where it is now.")
SETTLED = "settled by a read: the ticket no longer carried the label"
HOLD = ("The earlier press of this ticket got no answer and the ticket still carries %s, so it may still land. It cannot be pressed "
        "again for %d more seconds. Nothing was sent. Pressing then settles it first.")
WRONG_STAGE = "This planning ticket is not at that stage: it is waiting for %s. Nothing was sent. Reload to see it."


def _done(kind: presses.Kind) -> str:
    if kind.name == "complete":
        return "fdr_qa_1 is cleared and the ticket is handed to %s, in progress." % kind.agent
    if kind.add:
        return "fdr_qa_2 is replaced by %s and the ticket is handed to %s, in progress." % (kind.add, kind.agent)
    return "fdr_question is cleared and the ticket stays with its holder, in progress."


def _first(kind_name: str) -> str:
    return comments.FIRST_LINES.get(kind_name, kind_name)


def _carries(row, label: str) -> bool:
    return any(isinstance(one, dict) and one.get("name") == label for one in row.get("labels") or [])


def press(request: Request) -> Response:
    refused = section.gate(request)
    if refused:
        return refused
    form = request.form
    name = form.get("kind", "").strip()
    if name == "accept" and form.get("keep_flag", "").strip() == "yes":
        name = "accept_keep"
    kind = presses.KINDS.get(name)
    if kind is None:
        return section.answer(request, "", "That is not a press this page makes. Nothing was sent.")
    found = section.locate(section.snapshot(request), form.get("ticket", "").strip(), kind.round)
    if found is None or found[0] == "new":
        return section.answer(request, "", section.LEFT_THE_LIST)
    where, ticket = found
    key = section.key_for(where, ticket)
    if where == "planning" and (kind.name == "cut") != ticket.written:
        return section.answer(request, key, WRONG_STAGE % ("Cut the ticket" if ticket.written else "Write the ticket"))
    too_long = section.typed_note(request, ticket.id, kind.round)       # what is typed goes with the press, kept first
    if too_long:
        return section.answer(request, key, too_long)
    lock = section.ticket_lock(request, ticket.id)
    if not lock.acquire(timeout=section.LOCK_WAIT_S):
        return section.answer(request, key, section.BUSY)
    try:
        sentence = _press_locked(request, kind, where, ticket)
    finally:
        lock.release()
    return section.answer(request, key, sentence)


def _press_locked(request: Request, kind: presses.Kind, where: str, ticket) -> str:
    user, store = request.user, request.store
    kept_since = (ticket.waiting_since if where == "waiting" else ticket.since) or 0.0
    live = store.live_press(ticket.id, kind.round)
    if live and live.state == "done" and live.since == kept_since:
        return ALREADY % (ticket.identifier, _first(live.kind), live.username)            # no board call for this
    stay = request.form.get("stay", "")
    if not stay.isdigit() or int(stay) != store.stay_count(ticket.id, kind.round):
        return OUT_OF_DATE % ticket.identifier

    board = section.board_for_press(request)
    read = board.issue(ticket.id)
    if not read.ok:
        return "Nothing was sent: %s" % read.problem
    row = read.value
    if live:
        carried = _carries(row, kind.remove)
        if live.state in ("inflight", "unconfirmed"):
            # No request holds the lock, so an in-flight record is a crash's, and an unconfirmed one got no answer: the
            # label says which it was, once the hold for a slow board has passed.
            outcome = presses.settle(live.pressed_at, carried, request.now)
            if outcome == presses.LANDED:
                store.finish_press(live.id, live.answer or SETTLED)
                store.delete_drafts(live.username, live.draft_ids)
                return ALREADY % (ticket.identifier, _first(live.kind), live.username)
            if outcome == presses.WAIT:
                return HOLD % (kind.remove, presses.hold_left(live.pressed_at, request.now))
            store.take_back_press(live.id)           # it did not land
        elif not carried:
            return ALREADY % (ticket.identifier, _first(live.kind), live.username)
        elif _returned(board, ticket.id, row, live):
            store.supersede_press(live.id)           # the ticket entered the round again after that press: another stay
        else:
            return ALREADY % (ticket.identifier, _first(live.kind), live.username)

    snapshot = section.with_names(request, board, section.snapshot(request), (kind.add,) if kind.add else (),
                                  (kind.agent,) if kind.agent else ())
    token = secrets.token_hex(8)
    recorded, settled = None, False
    try:
        drafts = store.claim_drafts(user, ticket.id, kind.round, token)
        commits = section.commits(request)
        planned = presses.decide(kind.name, row, snapshot.labels, snapshot.agents, [one.body for one in drafts], user, commits)
        if not planned.ok:
            settled = True
            store.release_claim(token)
            return planned.problem
        plan = planned.value
        recorded = store.record_press(ticket=ticket.id, round=kind.round, since=plan.since, kind=kind.name, username=user,
                                      now=request.now, commit=" ".join(sha for _, sha in commits if sha),
                                      draft_ids=[one.id for one in drafts])
        if recorded is None:
            settled = True
            store.release_claim(token)
            later = store.live_press(ticket.id, kind.round)
            return ALREADY % (ticket.identifier, _first(later.kind) if later else kind.first_line, later.username if later else "someone")
        answered = board.update_issue(ticket.id, comment=plan.comment, label_ids=list(plan.label_ids),
                                      assignee_agent_id=plan.assignee, status=plan.status)
        if answered.ok:
            store.finish_press(recorded, json.dumps(answered.value)[:ANSWER_KEPT_MAX])
            settled = True
            sent = store.delete_claimed(token)
            carried_note = " %d note%s of yours went with it." % (sent, "" if sent == 1 else "s") if sent else ""
            return "%s posted on %s.%s %s" % (plan.first_line, ticket.identifier, carried_note, _done(kind))
        if not answered.unknown:
            store.take_back_press(recorded)
            store.release_claim(token)
            settled = True
            return "Nothing was sent: %s The press was not recorded either, so it can be pressed again. Your notes are safe here." % answered.problem
        # No answer: it may have landed. Read the ticket again.
        again = board.issue(ticket.id)
        if not again.ok:
            store.mark_unconfirmed(recorded)
            store.release_claim(token)
            settled = True
            return ("The board did not answer, and the ticket could not be read again, so it is not known whether %s landed. "
                    "Look at the ticket (%s) before pressing again; the page settles it at its next read of the board. Your notes are kept."
                    % (plan.first_line, section.ticket_url(request, ticket.identifier)))
        if _carries(again.value, kind.remove):
            # Still there: not landed yet, but a slow board may land it. Held for a short while before it can be pressed again.
            store.mark_unconfirmed(recorded)
            store.release_claim(token)
            settled = True
            return ("The board did not answer, and when the ticket was read again it still carried %s, so %s has not landed yet. "
                    "The board may still apply it, so this ticket cannot be pressed again for %d seconds; then pressing settles it first. "
                    "Your notes are safe here." % (kind.remove, plan.first_line, presses.LANDING_HOLD_S))
        store.finish_press(recorded, "the board's answer was lost; the ticket no longer carried %s" % kind.remove)
        settled = True
        sent = store.delete_claimed(token)
        carried_note = " %d note%s of yours went with it." % (sent, "" if sent == 1 else "s") if sent else ""
        return ("%s was recorded: the board's answer was lost, but the ticket no longer carries %s, so it landed.%s %s"
                % (plan.first_line, kind.remove, carried_note, _done(kind)))
    except BaseException:
        if not settled:                      # something failed on our side before the board's answer was dealt with
            if recorded is not None:
                store.take_back_press(recorded)
            store.release_claim(token)
        raise


def _returned(board, ticket_id: str, row, live) -> bool:
    """Whether the fresh row shows the ticket entering the round again after the press (presses.returned). The comments
    are read only when the row has no blocked time to say."""
    listed = []
    if not row.get("blockedTransitionAt"):
        read = board.comments(ticket_id, 20)
        listed = read.value if read.ok else []
    return presses.returned(row, live.pressed_at, listed)
