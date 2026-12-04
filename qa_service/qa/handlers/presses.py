"""QA complete, Accept, Write the ticket and Cut the ticket.

One press at a time per ticket, from the fresh read to the record. It is: refuse early what the record already says,
read the ticket fresh, settle an earlier press of that round, decide (presses.decide), claim the drafts, record the press
in flight, send ONE update that carries the comment with the labels, the assignee and the status, then keep what the board
answered and remove the drafts it carried. A refused update takes the record back. An update that got no answer is not
known: the ticket is read again, and the label, or the press's own comment, says whether it landed. Otherwise the press is
held: the record keeps when the service stopped waiting and what is known, the page settles it by reading that ticket
(qa/settle.py), and the update is never sent a second time for it.
"""
from __future__ import annotations

import json
import logging
import secrets

from .. import comments, presses, settle, tabs
from ..answer import Answer, Deadline
from ..web import Request, Response
from . import section

log = logging.getLogger("qa")

ANSWER_KEPT_MAX = 2000
ALREADY = "%s has already been pressed for this round (%s, by %s), so nothing was sent again. One press per ticket per round."
OUT_OF_DATE = ("This page is out of date for %s: it was drawn before that round was pressed. Nothing was sent. "
               "Reload to see where it is now.")
HOLD = ("The earlier press of this ticket got no answer from the board, and the ticket still carries %s and does not show its comment, "
        "so it may still land. Nothing was sent. Do not press again: the page settles it by itself.")
UNREAD = ("Nothing was sent: the earlier press of this ticket got no answer from the board, and the ticket could not be read to see whether it landed (%s). "
          "Try again in a moment; nothing is lost.")
LATE_UNREAD = ("Nothing was sent: the earlier press of this ticket was given back, and its comments could not be read to see that it "
               "did not land late (%s). Try again in a moment.")
LATE = "settled by a read at the next press: the earlier press's own comment was on the ticket, so it landed late"
# A refusal with one of these statuses may be about a label or an agent the board no longer has.
ID_REFUSALS = (400, 404, 422)
IDS_DROPPED = " The label and agent ids kept from the board were dropped, so they are looked up again at the next press."
PRESSED_ALREADY_LATE = "%s has already been pressed for this round, so nothing was sent."
WRONG_STAGE = "This planning ticket is not at that stage: it is waiting for %s. Nothing was sent. Reload to see it."


def _done(kind: presses.Kind) -> str:
    if kind.name == "complete":
        return "fdr_qa_1 is cleared and the ticket is handed to %s, in progress." % kind.agent
    if kind.add:
        return "fdr_qa_2 is replaced by %s and the ticket is handed to %s, in progress." % (kind.add, kind.agent)
    return "fdr_question is cleared and the ticket stays with its holder, in progress."


def _with_notes(sent: int) -> str:
    """What a press that landed says of the notes it carried: the count of drafts the board write took, which is what was sent."""
    return "" if not sent else " Sent, with your note." if sent == 1 else " Sent, with your %d notes." % sent


def _first(kind_name: str) -> str:
    return comments.FIRST_LINES.get(kind_name, kind_name)


def _carries(row, label: str) -> bool:
    return settle.carries_label(row, label)


def result(press, kind: presses.Kind, still_applying: bool = False) -> str:
    """What a press that landed says, from its record: the ordinary sentence, with the notes it carried counted once."""
    sentence = "%s posted on %s.%s %s" % (kind.first_line, press.identifier, _with_notes(len(press.draft_ids)), _done(kind))
    return sentence + (" The board is still applying the label and the hand-over." if still_applying else "")


def given_back_words(first_line: str) -> str:
    return ("The board did not apply %s, and two minutes after this page stopped waiting for it neither the label change nor the comment "
            "was on the ticket, so it did not land. It can be pressed again now. Your notes are safe here." % first_line)


def _not_done(kind: presses.Kind, ticket, known: str, outcome: str) -> None:
    """The one log line for a press that does not end done: what is known of the board's answer (a status, or no answer after N s,
    and which call) and what the service did of it. Nothing the board wrote, no key, no note, no comment text."""
    log.warning("press not done: kind=%s ticket=%s %s outcome=%s", kind.name, ascii(ticket.identifier)[1:-1], known, outcome)


def _known(call: str, answer: Answer) -> str:
    return "%s: %s" % (call, answer.what_is_known)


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
    ticket_id = form.get("ticket", "").strip()
    found = section.locate(section.snapshot(request), ticket_id, kind.round, request.store, request.user)
    if found is None or found[0] in ("new", "orphan"):
        return section.answer(request, "", section.left_the_list(request, ticket_id, kind.round))
    where, ticket = found
    key = section.key_for(where, ticket)
    too_long = section.typed_note(request, ticket.id, kind.round, ticket.identifier)       # what is typed is kept first, whatever follows
    if too_long:
        return section.answer(request, key, too_long)
    if where == "pressed":
        live = request.store.live_press(ticket.id, kind.round)
        said = ALREADY % (ticket.identifier, _first(live.kind) if live else kind.first_line, live.username if live else "someone")
        return section.answer(request, key, said + (section.SAVED_AS_DRAFT if form.get("note", "").strip() else ""))
    if where == "planning" and (kind.name == "cut") != ticket.written:
        return section.answer(request, key, WRONG_STAGE % ("Cut the ticket" if ticket.written else "Write the ticket"))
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
            # label, or the press's own comment, says which it was, and the button is not given back before two minutes
            # after the service stopped waiting. Nothing is sent here for it.
            signs, said = settle.read(board, live, carried)
            if signs is None:
                return UNREAD % said
            outcome = settle.apply(store, live, signs, request.now, request.app.clock())
            if outcome == presses.LANDED:
                return ALREADY % (ticket.identifier, _first(live.kind), live.username)
            if outcome == presses.WAIT:
                return HOLD % kind.remove
        elif not carried:
            return ALREADY % (ticket.identifier, _first(live.kind), live.username)
        elif _returned(board, ticket.id, row, live):
            store.supersede_press(live.id)           # the ticket entered the round again after that press: another stay
        else:
            return ALREADY % (ticket.identifier, _first(live.kind), live.username)
    else:
        late = _landed_late(request, board, ticket, kind, row)
        if late:
            return late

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
                                      draft_ids=[one.id for one in drafts], identifier=ticket.identifier, title=ticket.title,
                                      project=getattr(ticket, "project_words", ""), summary=getattr(ticket, "summary", ""),
                                      project_id=tabs.writable_id(getattr(ticket, "project_id", "")),
                                      comment_end="\n".join(comments.closing_lines(user, commits)))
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
            carried_note = _with_notes(sent)
            return "%s posted on %s.%s %s" % (plan.first_line, ticket.identifier, carried_note, _done(kind))
        gave_up = request.app.clock()                      # when the service stopped waiting: the two minutes are counted from here
        if not answered.unknown and answered.status != 500:
            store.take_back_press(recorded)
            store.release_claim(token)
            settled = True
            dropped = ""
            if answered.status in ID_REFUSALS:
                section.forget_ids(request)
                dropped = IDS_DROPPED
            _not_done(kind, ticket, _known("the update", answered), "refused, record taken back")
            return ("Nothing was sent: %s The press was not recorded either, so it can be pressed again. Your notes are safe here.%s"
                    % (answered.problem, dropped))
        # No answer, or a 500, which can follow a write that was part done: either way it is not known. Read the ticket again,
        # with a read's own short time (the press's time went to the update). The label gone, or the press's own comment on
        # the ticket, means it landed; neither means it is held and the page settles it.
        known = _known("the update", answered)
        gave = "The board did not answer" if answered.unknown else "The board answered with an error"
        reread = section.board_for_reread(request)             # one short time for both reads after the update
        again = reread.issue(ticket.id)
        if not again.ok:
            known += "; " + _known("the re-read", again)
            store.mark_unconfirmed(recorded, gave_up, known)
            store.release_claim(token)
            settled = True
            _not_done(kind, ticket, known, "held, to be settled by a read")
            return ("%s (%s), and the ticket could not be read again, so it is not known whether %s landed. Do not press again. "
                    "This page asks the board again by itself and settles on its own; your notes were sent with it and are kept here until it does. "
                    "You can look at the ticket (%s)." % (gave, answered.what_is_known, plan.first_line, section.ticket_url(request, ticket.identifier)))
        carried = _carries(again.value, kind.remove)
        found, why = False, ""
        if carried:
            held_row = store.live_press(ticket.id, kind.round)
            found, why = settle.comment_sign(reread, held_row)
        if not carried or found:
            sign = settle.LABEL_GONE if not carried else settle.COMMENT_THERE
            store.finish_press(recorded, "%s; settled by a read: %s" % (known, sign))
            settled = True
            sent = store.delete_claimed(token)
            carried_note = _with_notes(sent)
            applying = " The board is still applying the label and the hand-over." if carried else ""
            return ("%s was recorded: the board's answer was lost, but %s, so it landed.%s %s%s"
                    % (plan.first_line, "the ticket no longer carries %s" % kind.remove if not carried else "its comment is on the ticket",
                       carried_note, _done(kind), applying))
        # Still there and no comment: not landed yet, but a slow board may land it. Held; the page settles it by reading the ticket.
        known += "; the re-read: the ticket still carried %s" % kind.remove + ("; " + why if found is None else "")
        store.mark_unconfirmed(recorded, gave_up, known)
        store.release_claim(token)
        settled = True
        _not_done(kind, ticket, known, "held, to be settled by a read")
        return ("%s (%s), and when the ticket was read again it still carried %s and did not show the comment, so %s has not landed yet. "
                "Do not press again: the board may still apply it. This page asks the board again by itself and settles on its own; "
                "your notes were sent with it and are kept here until it does." % (gave, answered.what_is_known, kind.remove, plan.first_line))
    except BaseException:
        if not settled:                      # something failed on our side before the board's answer was dealt with
            if recorded is not None:
                store.take_back_press(recorded)
            store.release_claim(token)
        raise


def _landed_late(request: Request, board, ticket, kind: presses.Kind, row) -> str:
    """A press the service gave up on (the button came back) may have landed afterwards. When the newest record of this round of
    this ticket is such a press and the ticket carries the label still, the press's own comment on the ticket means it landed
    late and is still being applied: it stands again, and nothing is sent. The sentence, or "" when there is nothing of the kind."""
    store = request.store
    latest = store.latest_press(ticket.id, kind.round)
    if latest is None or latest.state != "superseded" or latest.given_back_at is None or not latest.closing:
        return ""
    if not _carries(row, kind.remove):
        return ""
    listed, said = settle.read_comments(board, latest)
    if listed is None:
        return LATE_UNREAD % said
    # The ticket may have come back into the round since (blocked again after that press): that press's comment is then of an
    # earlier stay, and this is a press of the next one.
    if presses.returned(row, latest.pressed_at, listed) or not settle.sign_in(listed, latest) or not store.restore_done(latest.id, LATE):
        return ""
    store.delete_drafts(latest.username, latest.draft_ids)
    return ALREADY % (ticket.identifier, _first(latest.kind), latest.username)


def _returned(board, ticket_id: str, row, live) -> bool:
    """Whether the fresh row shows the ticket entering the round again after the press (presses.returned). The comments
    are read only when the row has no blocked time to say."""
    listed = []
    if not row.get("blockedTransitionAt"):
        read = board.comments(ticket_id, 20)
        listed = read.value if read.ok else []
    return presses.returned(row, live.pressed_at, listed)
