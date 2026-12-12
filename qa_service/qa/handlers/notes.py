"""Drafts and Notify the team. A note is a draft under the signed-in person until Notify the team (or a press) sends it:
saving writes nothing to the board. Nothing a person typed is ever logged.

Notify claims the drafts it sends in one transaction before anything goes out, so a second request at once finds none.
The board takes them (they are deleted), refuses them (they are released), or does not answer (they are held back: they may
have been sent, and are not sent again unless he says so)."""
from __future__ import annotations

import secrets

from .. import comments, fresh, lanes, planning, presses, settle, team, view
from ..store import NoteSend
from ..web import Request, Response
from ..wellformed import MAX_ID, usable_id, whole_number
from . import archive as archive_handlers, section

NOTHING_TO_SEND = "There is no draft here to send, so nothing was posted."
ONLY_DELETE = ("Notes that may already have been sent can only be deleted from here: they are sent again only from the "
               "ticket's own round, by you. Nothing was sent.")
NOT_A_DRAFT_NUMBER = "That is not the number of a draft. Nothing was changed."
NOT_A_NOTE = "That is not something this page does to a note. Nothing was changed."
# W-J11: a draft another request is sending (Notify the team, or a press, from another tab) is neither deleted nor changed.
SENDING_ENDS = ("Look again in a moment: sent, it is gone from here; refused by the board, it is a draft again; and with no answer from "
                "the board, it is kept as may have been sent.")
SENDING_NOT_DELETED = "That note is being sent to the team just now, so it was not deleted. " + SENDING_ENDS
SENDING_NOT_CHANGED = "That note is being sent to the team just now, as it was, so your change was not made. " + SENDING_ENDS
DELETED = {"done": "Draft deleted. Nothing had gone to the team.", "sending": SENDING_NOT_DELETED, "absent": "That draft is not there."}
CHANGED = {"done": "Draft changed. It has still gone nowhere.", "sending": SENDING_NOT_CHANGED, "absent": "That draft is not there."}
MAY_HAVE_BEEN_SENT = ("The board did not answer, so this may have been sent: it is not known. Nothing was deleted: your notes are "
                      "kept below, held back. Look at the ticket, then send them again or discard them.")


def _clean(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()


def note(request: Request) -> Response:
    """Save, change or delete one of the signed-in person's own drafts, or discard the ones that may have been sent."""
    refused = section.gate(request)
    if refused:
        return refused
    form, user, store = request.form, request.user, request.store
    ticket_form, round_form = form.get("ticket", "").strip(), form.get("round", "").strip()
    found = archive_handlers.locate(request, ticket_form, round_form) or section.located(request, ticket_form, round_form)
    do, body = form.get("do", "").strip(), _clean(form.get("note", ""))
    note_id = whole_number(form.get("note_id"), 1, MAX_ID)
    if found is None:
        if do == "delete":       # his own draft can always be deleted, whatever has become of the ticket
            if note_id is None:
                return section.answer(request, "", NOT_A_DRAFT_NUMBER)
            if note_id in store.riding_draft_ids(user):
                return section.answer(request, "", RIDING)
            return section.answer(request, "", DELETED[store.drop_draft(user, note_id)])
        return section.answer(request, "", section.left_the_list(request, ticket_form, round_form) if do == "save" else section.LEFT_THE_LIST)
    kind, ticket = found
    key = section.key_for(kind, ticket)
    ticket_id, round_ = (ticket.id if ticket else ""), form.get("round", "").strip()
    if do in ("delete", "update") and note_id is None:
        return section.answer(request, key, NOT_A_DRAFT_NUMBER)
    if do in ("delete", "update") and note_id in store.riding_draft_ids(user):
        return section.answer(request, key, RIDING)
    if do == "delete":
        return section.answer(request, key, DELETED[store.drop_draft(user, note_id)])
    if do == "discard_held":
        count = store.discard_held(user, ticket_id, round_)
        return section.answer(request, key, "Discarded %d note%s that may have been sent." % (count, "" if count == 1 else "s"))
    if do not in ("save", "update"):
        return section.answer(request, key, NOT_A_NOTE)
    if not body:
        return section.answer(request, key, "An empty note is not a note. Nothing was saved.")
    if len(body) > comments.MAX_NOTE:
        return section.answer(request, key, "That note is %d characters and the most is %d. Nothing was saved." % (len(body), comments.MAX_NOTE))
    if do == "update":
        return section.answer(request, key, CHANGED[store.change_draft(user, note_id, body)])
    if any(one.body == body and not one.held for one in store.drafts_for(user, ticket_id, round_)):
        return section.answer(request, key, ALREADY_SAVED)        # the same words are one draft (store.save_draft holds to it too)
    store.save_draft(user, ticket_id, round_, body, request.now, ticket.identifier if ticket else "",
                     kind != "orphan")
    return section.answer(request, key, "Note saved. It is a draft: nothing has gone to the team. Notify the team sends it, and so does a press.")


SENT_TO_TEAM = "Sent to the team: %d note%s on %s as one comment. Nothing else on the ticket was changed."
# W-J21: a held closed ticket the board reopened on the comment (its rule), as the read after the send shows it.
SENT_REOPENED = ("Sent to the team: %d note%s on %s as one comment. The board reopened it for the team: it leaves the Archive and comes "
                 "back to the board.")
ALREADY_SAVED = "That note is already saved as a draft, so nothing new was saved. Nothing has gone to the team."


HELD_PRESS = ("Nothing was sent: the press of this ticket is held, and the notes you wrote before it went with the press: they "
              "will be on the ticket, in its comment, if it lands. Sending them a second way could put them on the ticket twice.")
HELD_NEW = ("Nothing was sent. Your new note is saved as a draft, and it will be there to send once the press settles; "
            "the press of this ticket is held, and the notes that went with it will be on the ticket, in its comment, if it lands.")
RIDING = ("That note went with a press the board has not answered yet, so it cannot be changed or deleted until the press settles. "
          "Nothing was changed.")


# W-J17: a typed note whose text equals one this service posted, is posting, or holds on that ticket within fresh.NOTE_ONCE_S is not sent
# again. As ALREADY_SAVED, nothing new is kept: the same words are on the ticket, on their way to it, or held as his draft.
NOTE_SENT = "This note was already sent to %s %s ago, so it was not sent again and nothing new was saved."
NOTE_ON_ITS_WAY = ("This note is on its way to %s (sent %s ago, and the board has not answered yet), so it was not sent again and nothing "
                   "new was saved.")
NOTE_HELD = ("The same note is held: it was sent to %s %s ago and the board did not answer, so it was not sent again; look at the ticket, "
             "then use Send again or Discard these notes.")
# W-J20: held because it went with a press the board has not answered (store.ride_claim): that press settles it, nothing else sends it.
NOTE_RIDING = ("This note went to %s %s ago with a press the board has not answered yet, so it was not sent again and nothing new was "
               "saved: it is on the ticket if that press lands.")
NOTE_HELD_ELSEWHERE = ("This note was sent to %s %s ago by another presser and the board did not answer, so it may be there; it was not "
                       "sent again and nothing new was saved.")


def _ago(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    return "%d second%s" % (whole, "" if whole == 1 else "s")


# Before one of the four, when his other drafts of the section went (or were tried) in the same post: one answer says both.
TYPED_APART = "What you typed in the box was not one of them. "
NEW_TICKET = "the team as a new ticket"          # where a note of the New Ticket box went, in the four sentences above


def once_words(found: NoteSend, ticket, now: float) -> str:
    """The refusal of a typed note already sent, on its way, or held (store.claim_notes), with when. `ticket`: None for the New Ticket
    box."""
    words = ({"sent": NOTE_SENT, "sending": NOTE_ON_ITS_WAY}.get(found.state) or (NOTE_RIDING if found.riding else NOTE_HELD if found.mine
             else NOTE_HELD_ELSEWHERE))
    return words % (NEW_TICKET if ticket is None else ticket.identifier or "that ticket", _ago(now - found.at))


def typed_of(request: Request) -> str:
    """The note typed with this post as it is posted, for the once rule (Notify's, and a press's, W-J20)."""
    return _clean(request.form.get("note", ""))



def notify(request: Request) -> Response:
    """Notify the team: the person's drafts of one section as ONE comment on its ticket, or, for the New Ticket box,
    as one new ticket."""
    refused = section.gate(request)
    if refused:
        return refused
    user, store = request.user, request.store
    round_ = request.form.get("round", "").strip()
    ticket_form = request.form.get("ticket", "").strip()
    found = archive_handlers.locate(request, ticket_form, round_) or section.located(request, ticket_form, round_)
    if found is None:
        # W-J17: the send itself can move the ticket out of the section it was sent from (a held closed ticket reopens on the comment and
        # leaves the Archive; a team ticket leaves its round): a replay of it is refused here too, before any draft is kept. Read only:
        # nothing is sent on this path. Only for what could be a ticket's id: never the name another person's New Ticket box is kept under.
        typed = typed_of(request) if usable_id(ticket_form) else ""
        sent = store.note_send(ticket_form, typed, request.now, fresh.NOTE_ONCE_S, user) if typed else None
        if sent is not None:
            named = section.PressedHead(ticket_form, section.identifier_of(request, request.form.get("identifier", "")))
            return section.answer(request, "", once_words(sent, named, request.now))
        return section.answer(request, "", section.left_the_list(request, ticket_form, round_))
    kind, ticket = found
    key = section.key_for(kind, ticket)
    ticket_id = ticket.id if ticket else ""
    too_long = section.typed_note(request, ticket_id, round_, ticket.identifier if ticket else "",
                                  verified=kind != "orphan")          # what is typed goes with it, kept first
    draft_round = request.form.get("draft_round", "").strip() or round_      # drafts written in another round travel with the ticket
    if draft_round != round_ and draft_round not in section.rounds(request):
        return section.answer(request, key, NOT_A_NOTE)
    if request.form.get("resend") == "yes" and (draft_round != round_ or kind == "orphan"):
        return section.answer(request, key, ONLY_DELETE)
    resend = request.form.get("resend") == "yes"
    if not too_long and not any(resend or not one.held for one in store.drafts_for(user, ticket_id, draft_round)):
        # W-J9: nothing it could send (claim_drafts' own rule): said before any read, so a post with nothing to send costs the board nothing.
        # W-J17: what he typed was taken by another request sending the same words: that is said, as the claim would say it.
        typed = typed_of(request)
        found = store.note_send(ticket_id, typed, request.now, fresh.NOTE_ONCE_S, user) if typed else None
        return section.answer(request, key, once_words(found, ticket, request.now) if found is not None
                              else _held_words(store, user, ticket_id, round_, draft_round) or NOTHING_TO_SEND)
    reopened, held_closed = "", False
    if kind in ("orphan", "archive"):
        # No list holds this ticket, or only the Archive's (a closed ticket, W-H11): it is read fresh from the board first, and written to
        # only if it is this project's. An archived ticket found no longer closed still gets the note, and the answer says so.
        confirmed, said, row = section.confirm_ticket_row(request, section.board_for_press(request), ticket.id)
        if confirmed is None:
            return section.answer(request, key, said)
        ticket = section.PressedHead(ticket.id, confirmed)
        # W-H16: that read has the ticket in hand: a press of it recorded from the lists alone, which it shows landed, stands as done.
        if settle.upgrade(store, [row], getattr(section.snapshot(request), "agents", None)):
            request.app.refresher.changed(request.project)      # W-J9: a settle, as any other
        if kind == "orphan":
            store.confirm_ticket(user, ticket.id, confirmed)
        elif row.get("status") != archive_handlers.archive.CLOSED:
            reopened = " " + archive_handlers.archive.NO_LONGER_CLOSED % confirmed
        elif archive_handlers.read_holder(request, row):
            reopened = " " + archive_handlers.archive.UNHELD_SENT % confirmed       # nobody holds it: the note does not reopen it
        else:
            held_closed = True          # W-J21: an agent holds it (or the row does not say): the comment may reopen it
    if too_long:
        return section.answer(request, key, too_long)
    # A held press of the round the drafts were written in holds them too, whichever section asks to send them (the Archive's block shows
    # an accepted ticket's round 2 drafts): its notes rode with it, and are never sent a second way.
    held_words = _held_words(store, user, ticket_id, round_, draft_round)
    if held_words:
        return section.answer(request, key, held_words)
    if kind == "team":
        # W-J12: the one ticket is read before anything is written to it, and the note goes only while it still asks what the page asked:
        # anything that moved since is said, nothing is posted, and his note stays a draft (kept above, before this read).
        confirmed, said, row = section.confirm_ticket_row(request, section.board_for_press(request), ticket.id)
        if confirmed is None:
            return section.answer(request, key, said)
        found = section.snapshot(request)
        moved = team.moved_on_board(ticket.kind, row, confirmed, planning_project_id=found.planning_project_id if found else "",
                                    agents={agent_id: name for name, agent_id in (found.agents if found else {}).items()},
                                    was=ticket.status)
        if moved:
            request.app.refresher.changed(request.project, free=True)      # the lists are read again soon, at most once a floor
            return section.answer(request, key, moved)
    landed_too = ""
    if ticket_id and kind != "new":
        # A press given back may have landed after all (its comment is looked for: one read): a note that comment holds is on the ticket
        # and is never sent twice; one it does not hold (changed since, or written since) is still his to send, and the answer says the
        # press's comment is there too. When the comments cannot be read, nothing is sent.
        # Every round of the ticket is asked, whichever round the notes being sent were written in (a note typed in the Archive is the
        # Archive's): only a round with a press given back inside its watch costs a read.
        for each in dict.fromkeys([round_, draft_round, *(one for one in presses.ROUNDS if one in section.rounds(request))]):
            late = settle.settle_late(store, section.board_for_press(request), ticket_id, each, request.now)
            if late in (settle.LATE_WORDS, settle.LATE_KEPT):
                landed_too = " " + view.reached_words(store.latest_press(ticket_id, each))
                request.app.refresher.changed(request.project)      # W-J8: it stands again as done, as when a section's ask finds it
            elif late:
                return section.answer(request, key, late)
        if landed_too and not [one for one in store.drafts_for(user, ticket_id, draft_round) if not one.held]:
            return section.answer(request, key, settle.LATE_WORDS)
    token = secrets.token_hex(8)
    returned = False          # the board has answered: a failure after that may be of a comment that went
    try:
        # W-J17: the once rule is decided in the claim's own transaction: the second of two posts at once finds the first's claim.
        # Claimed at the clock's time, not the request's (the reads above took theirs): a send is on its way from here.
        drafts, found = store.claim_notes(user, ticket_id, draft_round, token, typed=typed_of(request),
                                          typed_draft=getattr(request, "typed_draft", None), now=request.app.clock(),
                                          within=fresh.NOTE_ONCE_S, include_held=resend)
        typed_said = once_words(found, ticket, request.app.clock()) if found is not None else ""
        if not drafts:
            return section.answer(request, key, typed_said or NOTHING_TO_SEND)
        # The same words twice among his drafts (two requests saved them while a send of the first was refused) are one note.
        bodies, shown = list(dict.fromkeys(one.body for one in drafts)), section.commits(request)
        board = section.board_for_press(request)
        if kind == "new":
            result, sentence = _open_ticket(request, board, bodies, shown)
        else:
            posted = board.add_comment(ticket.id, comments.notes_comment(bodies, user, shown))
            result = "sent" if posted.ok else "unknown" if posted.unknown else "refused"
            sentence = ("Sent %d note%s on %s as one comment. Neither a press nor a decision was made."
                        % (len(bodies), "" if len(bodies) == 1 else "s", ticket.identifier or "that ticket") if result == "sent"
                        else MAY_HAVE_BEEN_SENT if result == "unknown"
                        else "Nothing was sent: %s Your notes are safe here." % posted.problem)
        returned = True
        if result in ("sent", "unknown"):
            request.app.refresher.changed(request.project)    # W-J8: a note sent (or maybe sent) is waited on: the lists' floor lifts once
        if result == "sent":
            store.delete_claimed(token, request.app.clock())          # exactly the drafts that went, and only because the board accepted them
            if kind != "new":
                store.add_posted(ticket.id, round_, "\n\n".join(bodies), request.now)
            if kind == "archive":
                archive_handlers.sent(request, ticket.id)
                words = SENT_REOPENED if held_closed and archive_handlers.reopened(request, ticket.id, ticket.identifier) else SENT_TO_TEAM
                sentence = words % (len(bodies), "" if len(bodies) == 1 else "s", ticket.identifier) + reopened
            elif kind == "team" and lanes.nobody_holds(row):
                sentence += " " + team.NOBODY_WOKEN % ticket.identifier       # the send's own fresh read says nobody holds it
        elif result == "unknown":
            store.hold_claim(token, request.app.clock())
        else:
            store.release_claim(token)
        sentence += landed_too + (" " + TYPED_APART + typed_said if typed_said else "")
    except BaseException:
        # Something failed on our side. Before the board answered nothing went: the drafts are his again. After, they may
        # have gone: they are held, never released to be sent twice and never hidden.
        (store.hold_claim if returned else store.release_claim)(token)
        raise
    return section.answer(request, key, sentence)


def _held_words(store, user: str, ticket_id: str, round_: str, draft_round: str) -> str:
    """HELD_NEW or HELD_PRESS when a held press of the round (or of the round the drafts were written in) holds the notes; else ""."""
    for each in dict.fromkeys([round_, draft_round]) if ticket_id else ():
        held = store.live_press(ticket_id, each)
        if held is not None and held.state == "unconfirmed":
            riding = store.riding_draft_ids(user)
            fresh = [one for one in store.drafts_for(user, ticket_id, each) if one.id not in riding]
            return HELD_NEW if fresh else HELD_PRESS
    return ""


def _open_ticket(request: Request, board, bodies, shown):
    """("sent" | "refused" | "unknown", the sentence to show)."""
    registration = request.project.registration
    found = section.snapshot(request)
    found = section.with_names(request, board, found, (), (planning.STRATEGIST,), registration.board.planning_project)
    missing = []
    if not found.planning_project_id:
        missing.append("project named %s" % registration.board.planning_project)
    if planning.STRATEGIST not in found.agents:
        missing.append("agent named %s" % planning.STRATEGIST)
    if missing:
        return "refused", presses.behind(missing)
    title, description = comments.new_ticket(bodies, request.user, shown)
    made = board.create_issue(title=title, description=description, assignee_agent_id=found.agents[planning.STRATEGIST],
                              project_id=found.planning_project_id)
    if made.unknown:
        return "unknown", MAY_HAVE_BEEN_SENT
    if not made.ok:
        return "refused", "Nothing was sent: %s Your notes are safe here." % made.problem
    name = made.value.get("identifier")
    return "sent", "Opened %s in the %s project for %s." % (name if isinstance(name, str) and name else "a new ticket",
                                                          registration.board.planning_project, planning.STRATEGIST)
