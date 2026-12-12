"""QA complete, Accept, Write the ticket and Cut the ticket.

One press at a time per ticket, from the fresh read to the record. It is: refuse early what the record already says,
read the ticket fresh, settle an earlier press of that round, decide (presses.decide), claim the drafts, record the press
in flight, send ONE update that carries the comment with the labels, the assignee and the status, then keep what the board
answered and remove the drafts it carried. A refused update takes the record back. An update that got no answer is not
known: the ticket is read again, and its comments: the press's own comment says it landed (the label gone without it is another
hand's, or the board's own update whose comment it has not written, W-H15). Otherwise the press is held: the record keeps when the service stopped waiting and what is known, the page settles it by reading that ticket
(qa/settle.py), and the update is never sent a second time for it.
"""
from __future__ import annotations

import json
import logging
import math
import secrets

from .. import comments, fresh, presses, refusals, settle, tabs, view
from ..answer import Answer, Deadline
from ..web import Request, Response
from . import notes, section

log = logging.getLogger("qa")

ANSWER_KEPT_MAX = 2000
ALREADY = "%s has already been pressed for this round (%s, by %s), so nothing was sent again. One press per ticket per round."
OUT_OF_DATE = ("This page is out of date for %s: it was drawn before that round was pressed. Nothing was sent. "
               "Reload to see where it is now.")
OUT_OF_DATE_STAY = ("This page is out of date for %s: the ticket came back into this round after the page was drawn, so what there is "
                    "to try may have changed. Nothing was sent. Reload to see it as it is now.")
HOLD = ("The earlier press of this ticket got no answer from the board, and the ticket still carries %s and does not show its comment, "
        "so it may still land. Nothing was sent.")
HOLD_LEFT = ("The earlier press of this ticket got no answer from the board, and the ticket no longer carries its label but does not show "
             "its comment, which may still arrive. Nothing was sent.")
UNREAD = ("Nothing was sent: the earlier press of this ticket got no answer from the board, and the ticket could not be read to see whether it landed (%s). "
          "Try again in a moment; nothing is lost.")
# A refusal with one of these statuses may be about a label or an agent the board no longer has.
ID_REFUSALS = (400, 404, 422)
IDS_DROPPED = " The label and agent ids kept from the board were dropped, so they are looked up again at the next press."
KEPT_AS_MAYBE = " Your notes are kept here as may already have been sent: look at the ticket before sending them again."
PRESSED_ALREADY_LATE = "%s has already been pressed for this round, so nothing was sent."
WRONG_STAGE = "This planning ticket is not at that stage: it is waiting for %s. Nothing was sent. Reload to see it."


# W-J11: a press that left no record, repeated on the same ticket and of the same kind inside fresh.REFUSED_FLOOR_S, is answered with
# what the last one answered, how long ago that was (whoever pressed it), and from when a press asks the board again. No board call is
# made for it.
FLOORED = "%s The board %s %s on %s %s ago, so this press did not ask it again; pressing again in %s or more asks it."
FLOORED_WHAT = {refusals.REFUSED: "refused", refusals.UNREAD: "could not be read for"}


def _seconds(count: int) -> str:
    return "%d second%s" % (count, "" if count == 1 else "s")


def floored_words(last: refusals.Refusal, now: float, floor_s: float, first_line: str, identifier: str) -> str:
    age = max(0.0, now - last.at)
    ago = "less than a second" if age < 1 else _seconds(int(age))
    return FLOORED % (last.sentence, FLOORED_WHAT[last.what], first_line, identifier, ago, _seconds(max(1, math.ceil(floor_s - age))))


def _refusal_key(request: Request, kind: presses.Kind, ticket) -> refusals.Key:
    return (request.project.registration.project, ticket.id, kind.name)


def _remember(request: Request, kind: presses.Kind, ticket, what: str, sentence: str) -> None:
    request.app.refusals.remember(_refusal_key(request, kind, ticket), what, sentence, request.app.services.monotonic())


START_STARTED = "It is in Todo now, and its builder picks it up."
START_WAITS = "It is Blocked now: %s still open, and it begins by itself when %s closes."
START_LEFT = "That ticket no longer waits for Start: it has already been started or moved by another hand. Nothing was sent."
HANDED = "%s is replaced by %s and the ticket is handed to %s, In Progress."
SENT_BACK = "It goes back to the team: %s is replaced by %s and the ticket is handed to %s, In Progress."


def _done(kind: presses.Kind, waits=None, agent: str = "") -> str:
    """What a press that landed did, in words. Start's two outcomes are told apart by what the press itself did: `waits`, the open blockers
    its fresh read named (presses.start_waits of its record, or the plan it sent); None when that is not kept (presses.start_outcome).
    `agent`: the name of the agent a Send back handed it to (W-J22: round 1's is the one that made the round)."""
    if kind.name == "start":
        if waits is None:
            return presses.start_outcome(None)
        if not waits:
            return START_STARTED
        return START_WAITS % ("%s %s" % (presses.joined(waits), "is" if len(waits) == 1 else "are"),
                              "that one" if len(waits) == 1 else "the last of them")
    if kind.name.startswith("back_"):
        return SENT_BACK % (kind.remove, kind.add, kind.agent or agent or "the agent that made the round")
    if kind.add:
        return HANDED % (kind.remove, kind.add, kind.agent)
    return "fdr_question is cleared and the ticket stays with its holder, in progress."


def _agent_name(request: Request, agent_id: str) -> str:
    """An agent's name as the kept list has it, for the words of a Send back; "" when it is not known."""
    kept = section.snapshot(request)
    return next((name for name, one in (kept.agents if kept else {}).items() if one == agent_id), "") if agent_id else ""


# W-J20: before the once rule's sentence (notes.once_words), when the press went without what was typed with it.
TYPED_APART = "What you typed in the box did not go with it."


def _with_notes(sent: int) -> str:
    """What a press that landed says of the notes it carried: the count of drafts the board write took, which is what was sent."""
    return "" if not sent else " Sent, with your note." if sent == 1 else " Sent, with your %d notes." % sent


def _first(kind_name: str) -> str:
    return comments.FIRST_LINES.get(kind_name, kind_name)


def result(press, kind: presses.Kind, still_applying: bool = False) -> str:
    """What a press that landed says, from its record: the ordinary sentence, with the notes it carried counted once. While only
    its comment is on the ticket it says only that, and not that the rest is done: the section's "where it is" line says the rest."""
    if presses.note_kept(press):                      # its comment is there without the words of a note that went with it
        return view.note_kept_words(press)
    if presses.landed_unsent(press):                  # W-H16: it landed, its comment did not reach the ticket, and its notes are back
        return view.unsent_words(press, bool(press.draft_ids))
    if press.unsent_at is not None:                   # its comment was said not to have reached the ticket: that is taken back
        return view.reached_words(press)
    if still_applying:
        return "%s is on %s.%s" % (kind.first_line, press.identifier, _with_notes(len(press.draft_ids)))
    if presses.kept_as_maybe_sent(press):            # the label went, and whether its comment is there could not be told (W-H15)
        return ("%s: %s no longer waits where it was pressed, but whether the press's comment is on it could not be told.%s"
                % (kind.first_line, press.identifier, KEPT_AS_MAYBE))
    return "%s posted on %s.%s %s" % (kind.first_line, press.identifier, _with_notes(len(press.draft_ids)), _done(kind, presses.start_waits(press)))


def given_back_words(first_line: str) -> str:
    return view.GIVEN_BACK_SAID % first_line


def _not_done(kind: presses.Kind, ticket, known: str, outcome: str) -> None:
    """The one log line for a press that does not end done: what is known of the board's answer (a status, or no answer after N s,
    and which call) and what the service did of it. Nothing the board wrote, no key, no note, no comment text."""
    log.warning("press not done: kind=%s ticket=%s %s outcome=%s", kind.name, ascii(ticket.identifier)[1:-1], known, outcome)


def _known(call: str, answer: Answer) -> str:
    return "%s: %s" % (call, answer.what_is_known)


def _record(store, ticket_id: str, round_: str):
    """The newest press record of a round of a ticket, less when it was last read for: what a press may have changed."""
    latest = store.latest_press(ticket_id, round_)
    return latest._replace(read_at=None) if latest is not None else None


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
        said = section.left_the_list(request, ticket_id, kind.round)
        if kind.name == "start" and said.startswith(section.LEFT_THE_LIST.split(".")[0]):
            # W-J1 fix-1: it is no longer in the Backlog (another hand); a note typed is kept as a draft all the same, and said so.
            said = START_LEFT + (section.SAVED_AS_DRAFT if said.endswith(section.SAVED_AS_DRAFT) else "")
        return section.answer(request, "", said)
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
    if kind.name.startswith("back_") and not form.get("note", "").strip() and not view.goes_back(
            request.store.drafts_of(request.user), ticket.id, request.store.riding_draft_ids(request.user)):
        return section.answer(request, key, presses.NO_NOTE)          # W-J22: nothing to say why: no board call
    lock = section.ticket_lock(request, ticket.id)
    if not lock.acquire(timeout=section.LOCK_WAIT_S):
        return section.answer(request, key, section.BUSY)
    before = _record(request.store, ticket.id, kind.round)
    try:
        sentence = _press_locked(request, kind, where, ticket)
        typed_said = getattr(request, "typed_said", "")
        if typed_said:
            sentence += " %s %s" % (TYPED_APART, typed_said)       # W-J20: one answer, both facts
    finally:
        asked = getattr(request, "board_asked", False)
        same = asked and _record(request.store, ticket.id, kind.round) == before
        if asked and not same:
            # W-J11: the round's record changed (a press recorded, or a held one settled): it answers the next press of any kind of the
            # round (Accept and Accept, keep the flag are one round), and no refusal remembered before it does.
            for one in presses.KINDS.values():
                if one.round == kind.round:
                    request.app.refusals.forget(_refusal_key(request, one, ticket))
        lock.release()
        if asked:
            # W-J8: what the press did is waited on: the next read of the lists is not floored. One that left the record as it was
            # (refused, not read, still held) can be posted again at once: it lifts the floor at most once a floor.
            request.app.refresher.changed(request.project, free=same)
    return section.answer(request, key, sentence)


def _press_locked(request: Request, kind: presses.Kind, where: str, ticket) -> str:
    user, store = request.user, request.store
    kept_since = ticket.stay_began          # which stay of the ticket the list shows (qa/stays.py): the press is recorded under it
    live = store.live_press(ticket.id, kind.round)
    if live and live.state == "done" and live.since == kept_since:
        return ALREADY % (ticket.identifier, _first(live.kind), live.username)            # no board call for this
    # The page the press came from must have been drawn for this stay of the ticket, with no press of the round having stood since:
    # what its form carries is compared as text with what a page drawn now would carry, and is never parsed (view.stay_token).
    drawn, count = request.form.get("stay", ""), store.stay_count(ticket.id, kind.round)
    if kept_since is None or drawn != view.stay_token(count, kept_since):
        earlier_stay = kept_since is not None and drawn.startswith("%d:" % count)
        return (OUT_OF_DATE_STAY if earlier_stay else OUT_OF_DATE) % ticket.identifier
    # W-J11: the same press refused a moment ago, with no record left, is answered from that refusal: no board call, no record. Under
    # the ticket's lock, so pressers at once share it. Everything above (pressed already, out of date) is still said first.
    # Timed on the monotonic clock: the machine's clock set back or forward makes no floor longer or shorter.
    now, floor_s = request.app.services.monotonic(), fresh.refused_floor_s(request.app.services.page_periods)
    last = request.app.refusals.answer(_refusal_key(request, kind, ticket), now, floor_s)
    if last is not None:
        return floored_words(last, now, floor_s, kind.first_line, ticket.identifier)

    board = section.board_for_press(request)
    request.board_asked = True                  # W-J8: from here the press may change the board, whatever it comes to
    read = board.issue(ticket.id)
    if not read.ok:
        said = "Nothing was sent: %s" % read.problem
        _remember(request, kind, ticket, refusals.UNREAD, said)
        return said
    row = read.value
    carried = presses.waits_here(row, kind)
    if not carried:
        store.end_stay(ticket.id, presses.stop_of(kind), request.now)          # seen no longer waiting there: its stay is over
    if live:
        if live.state in ("inflight", "unconfirmed"):
            # No request holds the lock, so an in-flight record is a crash's, and an unconfirmed one got no answer: the
            # press's own comment says it landed (the label gone without it: its notes did not reach the board, W-H15), and nothing is judged before two minutes
            # after the service stopped waiting. Nothing is sent here for it.
            signs, said = settle.read(board, live, carried, row, getattr(section.snapshot(request), "agents", None))
            store.note_read(live.id, request.app.clock())          # W-J8: this read counts for the ticket's floor
            if signs is None:
                return UNREAD % said
            outcome = settle.apply(store, live, signs, request.now, request.app.clock())
            if outcome == presses.LANDED:
                return ALREADY % (ticket.identifier, _first(live.kind), live.username)
            if outcome == presses.WAIT:
                return HOLD % (kind.remove or "the Backlog") if carried else HOLD_LEFT
            if outcome == presses.LEFT:
                now = store.latest_press(ticket.id, kind.round) or live          # as it was recorded: W-H15's, or landed (W-H16)
                return view.unsent_words(now, live.username == request.user and bool(live.draft_ids)) + " Nothing was sent now either."
        elif not carried or live.since == kept_since:
            return ALREADY % (ticket.identifier, _first(live.kind), live.username)
        else:
            store.supersede_press(live.id)           # a press of an earlier stay: the list shows the ticket in another one
            # One that landed without its comment (W-H16) is watched for it as W-H15's are: a note that comment holds rides no new press.
            late = settle.settle_late(store, board, ticket.id, kind.round, request.now)
            if late:
                return late
    else:
        late = settle.settle_late(store, board, ticket.id, kind.round, request.now)     # a press given back may have landed after all
        if late:
            return late

    kept = section.snapshot(request)
    # Whether every id this press names was looked up by it now: a refusal over an id drops the kept ids so the next press looks them up,
    # and is that same press again (W-J11) only when this one sent ids it had just looked up.
    looked_up = all(name not in ids for name, ids in ((kind.add, kept.labels), (kind.agent, kept.agents)) if name)
    snapshot = section.with_names(request, board, kept, (kind.add,) if kind.add else (), (kind.agent,) if kind.agent else ())
    # The tag it adds is the board's own as of now: a kept id of a tag removed since never goes in an update (one call, before any write).
    # Not when it was looked up just above (no id of it was kept).
    snapshot, unconfirmed = section.with_tag_confirmed(request, board, snapshot, kind.add or "",
                                                       presses.carries(row, kind.add or "") or kind.add not in kept.labels)
    if unconfirmed:
        return unconfirmed
    token = secrets.token_hex(8)
    recorded, settled = None, False
    try:
        # W-J20: the claim records the notes it takes as Notify's does (W-J17's once rule, one transaction): a typed note already sent,
        # on its way or held for this ticket within the minute does not go with the press, and the press goes all the same.
        drafts, found = store.claim_notes(user, ticket.id, kind.round, token, typed=notes.typed_of(request),
                                          typed_draft=getattr(request, "typed_draft", None), now=request.app.clock(),
                                          within=fresh.NOTE_ONCE_S,
                                          # Ruled 2026-12-11: Send back to the team takes his unsent notes of every round of the ticket.
                                          also=tuple(view.ROUND_WORDS) if kind.name.startswith("back_") else ())
        if found is not None:
            request.typed_said = notes.once_words(found, ticket, request.app.clock())
        commits = section.commits(request)
        # What was on the ticket when this press began (never its own comment); and, for a Send back on round 1, who made the round: an
        # agent of this board's own list, by the board's own word of who wrote the comment. Nothing of the request names it.
        seen, unread, listed = settle.ids_and_comments(board, ticket.id)
        maker = presses.tried_by(listed, list(snapshot.agents.values())) if kind.agent == "" else ""
        planned = presses.decide(kind.name, row, snapshot.labels, snapshot.agents, [one.body for one in drafts], user, commits, maker,
                                 presses.NO_MAKER_COMMENT if listed is not None else presses.NO_MAKER_UNREAD % unread)
        if not planned.ok:
            settled = True
            store.release_claim(token)
            return planned.problem
        plan = planned.value
        recorded = store.record_press(ticket=ticket.id, round=kind.round, since=kept_since, kind=kind.name, username=user,
                                      now=request.now, commit=" ".join(sha for _, sha in commits if sha),
                                      draft_ids=[one.id for one in drafts], identifier=ticket.identifier, title=ticket.title,
                                      project=getattr(ticket, "project_words", ""), summary=getattr(ticket, "summary", ""),
                                      project_id=tabs.writable_id(getattr(ticket, "project_id", "")),
                                      comment_end="\n".join(comments.closing_lines(user, commits)), seen_ids=seen,
                                      waits_on=plan.waits_on if kind.name == "start" else None, agent=plan.assignee)
        if recorded is None:
            settled = True
            store.release_claim(token)
            later = store.live_press(ticket.id, kind.round)
            return ALREADY % (ticket.identifier, _first(later.kind) if later else kind.first_line, later.username if later else "someone")
        answered = board.update_issue(ticket.id, comment=plan.comment, label_ids=None if plan.label_ids is None else list(plan.label_ids),
                                      assignee_agent_id=plan.assignee, status=plan.status, clear_user=plan.clear_user)
        if answered.ok:
            store.finish_press(recorded, json.dumps(answered.value)[:ANSWER_KEPT_MAX], presses.ENDED_LANDED)
            store.end_stay(ticket.id, presses.stop_of(kind), request.app.clock())        # the board took the update that moves it on
            settled = True
            sent = store.delete_claimed(token, request.app.clock())
            carried_note = _with_notes(sent)
            return "%s posted on %s.%s %s" % (plan.first_line, ticket.identifier, carried_note,
                                              _done(kind, plan.waits_on, _agent_name(request, plan.assignee)))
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
            said = ("Nothing was sent: %s The press was not recorded either, so it can be pressed again. Your notes are safe here."
                    % answered.problem)
            if not dropped or looked_up:
                # W-J11. Kept without the promise of a lookup: a press answered from it looks nothing up. A refusal that dropped ids this
                # press did not look up itself is not kept: the next press looks them up, and may be another request.
                _remember(request, kind, ticket, refusals.REFUSED, said)
            return said + dropped
        # No answer, or a 500, which can follow a write that was part done: either way it is not known. Read the ticket again,
        # with a read's own short time (the press's time went to the update), and its comments. The press's own comment on the
        # ticket means it landed; without it, the label on or gone, it is held and the page settles it.
        known = _known("the update", answered)
        reread = section.board_for_reread(request)             # one short time for both reads after the update
        again = reread.issue(ticket.id)
        if not again.ok:
            known += "; " + _known("the re-read", again)
            store.mark_unconfirmed(recorded, gave_up, known)
            store.note_read(recorded, request.app.clock())          # W-J8: the press's own read counts for the ticket's floor
            store.ride_claim(token, recorded, gave_up)              # W-J20: its notes ride it, held, until it settles
            settled = True
            _not_done(kind, ticket, known, "held, to be settled by a read")
            return "It is not known whether %s landed." % plan.first_line         # what is known is said once, in the section
        carried = presses.waits_here(again.value, kind)
        if not carried:
            store.end_stay(ticket.id, presses.stop_of(kind), request.app.clock())
        # The press's own comment is looked for whether the label is on or gone: the label gone without it is another hand's (W-H15).
        held_row = store.live_press(ticket.id, kind.round)
        body, why = settle.own_comment(reread, held_row)
        # Landed here only with every note it carried in that comment; one that is not there is left to the settling read (settle.apply).
        found = None if body is None else bool(body) and all(comments.carries_note(body, one.body) for one in drafts)
        blind = settle.blind(held_row)
        if found or (not carried and blind and found is not None):
            sign, ended = ((settle.COMMENT_THERE, presses.ENDED_COMMENT_SEEN) if found
                           else (settle.BLIND, presses.ENDED_LABEL_GONE_NOTES_HELD) if drafts else (settle.LABEL_GONE, presses.ENDED_LABEL_GONE))
            store.finish_press(recorded, "%s; settled by a read: %s" % (known, sign), ended)
            if carried:
                store.mark_comment_seen(recorded, request.app.clock())
            settled = True
            if not found:
                # The label went, and whether its comment is there cannot be told: never said sent, never lost (Send again, Discard).
                store.hold_claim(token, request.app.clock())
                return ("%s was recorded: the board's answer was lost and the ticket no longer waits where it was pressed, but whether its "
                        "comment is on the ticket could not be told.%s" % (plan.first_line, KEPT_AS_MAYBE if drafts else ""))
            carried_note = _with_notes(store.delete_claimed(token, request.app.clock()))
            if carried:
                return ("%s was recorded: the board's answer was lost, but its comment is on the ticket, so it landed.%s"
                        % (plan.first_line, carried_note))
            return ("%s was recorded: the board's answer was lost, but its comment is on the ticket and it no longer waits where it was "
                    "pressed, so it landed.%s %s" % (plan.first_line, carried_note, _done(kind, plan.waits_on, _agent_name(request, plan.assignee))))
        # No comment of it (the label on or gone): not landed yet, but a slow board may land it. Held; the page settles it by reading the
        # ticket, and a ticket without the label and with no comment of the press has its notes given back two minutes after the give-up.
        known += "; the re-read: the ticket %s %s" % ("still carried" if carried else "no longer carried", kind.remove or "the Backlog") + ("; " + why if found is None else "")
        store.mark_unconfirmed(recorded, gave_up, known)
        store.note_read(recorded, request.app.clock())              # W-J8: the press's own read counts for the ticket's floor
        store.ride_claim(token, recorded, gave_up)                  # W-J20: its notes ride it, held, until it settles
        settled = True
        _not_done(kind, ticket, known, "held, to be settled by a read")
        return "%s has not landed yet." % plan.first_line                       # what is known is said once, in the section
    except BaseException:
        if not settled:                      # something failed on our side before the board's answer was dealt with
            if recorded is not None:
                store.take_back_press(recorded)
            store.release_claim(token)
        raise


FINISH_EARLY = ("It is not time yet to finish that press: the board's comment must have been on the ticket for ten minutes with the "
                "label still there. Nothing was sent.")
FINISH_NO_SIGN = "There is no sign of that press's comment on the ticket, so there is nothing to finish. Nothing was sent."
FINISH_SOON = "A finish of that press was sent a moment ago and the board has not said. Nothing was sent; try again in two minutes."
FINISH_OTHER_STAY = ("That press was for an earlier stay of %s in this round: the ticket came back into this round since, so there is "
                     "nothing of that press to finish. Nothing was sent. Reload to see it.")
FINISH_ALREADY = "The rest of that press is already applied: %s no longer carries %s. Nothing was sent."
FINISH_DONE = "Finished: the label change and the hand-over of %s were sent again, without a second comment. %s"
FINISH_REFUSED = "The board refused the finish: %s. The press stays as it was, and Finish this press is still offered."
FINISH_HELD = "The finish has not landed yet."              # what is known is said once, in the section
_REFUSED_BY_STATE = {presses.FINISH_NO_SIGN: FINISH_NO_SIGN, presses.FINISH_TOO_EARLY: FINISH_EARLY, presses.FINISH_IN_FLIGHT: FINISH_SOON}


def finish(request: Request) -> Response:
    """Finish this press: the board wrote the press's comment and, ten minutes on, has still not applied the label change and the
    hand-over. The same update again WITHOUT the comment (its labels, assignee and status, built from the original press's kind and
    the ticket as it is now, never from the form); nothing in it is added twice. Whether it may be sent is the rule the page uses to
    offer it (presses.finish_state), so a stale tab reaches nothing the page would not offer. It makes the same fresh read first,
    and with the label already gone, or the ticket in another stay since the press (qa/stays.py), sends nothing. It is recorded as a
    finish of the original row. Notes do not ride in it: they went in the comment."""
    refused = section.gate(request)
    if refused:
        return refused
    ticket_id, round_ = request.form.get("ticket", "").strip(), request.form.get("round", "").strip()
    found = section.located(request, ticket_id, round_)
    if found is None or found[0] in ("new", "orphan", "pressed"):
        return section.answer(request, "", section.LEFT_THE_LIST.replace("Nothing was done.", "Nothing was sent."))
    where, ticket = found
    key = section.key_for(where, ticket)
    live = request.store.live_press(ticket.id, round_)
    state = presses.finish_state(live, ticket.stay_began, True, request.now)
    if state == presses.FINISH_OTHER_STAY:
        return section.answer(request, key, FINISH_OTHER_STAY % ticket.identifier)
    if state == presses.FINISH_DONE:
        return section.answer(request, key, FINISH_ALREADY % (ticket.identifier, presses.KINDS[live.kind].remove or "the Backlog"))
    if state != presses.FINISH_OFFERED:
        return section.answer(request, key, _REFUSED_BY_STATE[state])
    kind = presses.KINDS[live.kind]
    lock = section.ticket_lock(request, ticket.id)
    if not lock.acquire(timeout=section.LOCK_WAIT_S):
        return section.answer(request, key, section.BUSY)
    try:
        sentence = _finish_locked(request, live, kind, ticket)
    finally:
        lock.release()
        # W-J8, as a press: a finish that leaves Finish this press offered (refused, not read) can be posted again at once.
        again = presses.finish_state(request.store.live_press(ticket.id, round_), ticket.stay_began, True, request.now) == presses.FINISH_OFFERED
        request.app.refresher.changed(request.project, free=again)
    return section.answer(request, key, sentence)


def _finish_locked(request: Request, live, kind: presses.Kind, ticket) -> str:
    store, user = request.store, request.user
    board = section.board_for_press(request)
    read = board.issue(ticket.id)
    if not read.ok:
        return "Nothing was sent: %s" % read.problem
    row = read.value
    if not presses.waits_here(row, kind):
        store.end_stay(ticket.id, presses.stop_of(kind), request.now)
    if settle.of_another_stay(store, live, row):
        return FINISH_OTHER_STAY % ticket.identifier
    if not presses.waits_here(row, kind):
        store.mark_rest_applied(live.id, request.app.clock())
        return FINISH_ALREADY % (ticket.identifier, kind.remove or "the Backlog")
    snapshot = section.with_names(request, board, section.snapshot(request), (kind.add,) if kind.add else (), (kind.agent,) if kind.agent else ())
    snapshot, unconfirmed = section.with_tag_confirmed(request, board, snapshot, kind.add or "", presses.carries(row, kind.add or ""))
    if unconfirmed:
        return unconfirmed
    # The same update as the press's: a Send back's agent is the one it named (its record), and its note went in the comment.
    planned = presses.decide(kind.name, row, snapshot.labels, snapshot.agents, ["(sent)"] if kind.name.startswith("back_") else [], user,
                             section.commits(request), live.agent)
    if not planned.ok:
        return planned.problem
    plan = planned.value
    answered = board.update_issue(ticket.id, label_ids=None if plan.label_ids is None else list(plan.label_ids),
                                  assignee_agent_id=plan.assignee, status=plan.status, clear_user=plan.clear_user)
    at = request.app.clock()
    done = FINISH_DONE % (ticket.identifier, _done(kind, plan.waits_on, _agent_name(request, plan.assignee)))
    if answered.ok:
        store.add_finish(live.id, at, user, "answered")
        store.mark_rest_applied(live.id, at)
        store.end_stay(ticket.id, presses.stop_of(kind), at)
        return done
    if not answered.unknown and answered.status != 500:
        store.add_finish(live.id, at, user, answered.what_is_known)
        log.warning("press finish refused: kind=%s ticket=%s the update: %s", kind.name, ascii(ticket.identifier)[1:-1], answered.what_is_known)
        return FINISH_REFUSED % presses.refusal_words(answered)
    again = section.board_for_reread(request).issue(ticket.id)
    if again.ok and not presses.waits_here(again.value, kind):
        store.add_finish(live.id, at, user, "no usable answer, but the label was gone afterwards")
        store.mark_rest_applied(live.id, request.app.clock())
        store.end_stay(ticket.id, presses.stop_of(kind), at)
        return done
    store.add_finish(live.id, at, user, _known("the update", answered), held=True)
    log.warning("press finish not done: kind=%s ticket=%s %s outcome=held", kind.name, ascii(ticket.identifier)[1:-1], _known("the update", answered))
    return FINISH_HELD
