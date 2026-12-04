"""Drafts and Notify the team. A note is a draft under the signed-in person until Notify the team (or a press) sends it:
saving writes nothing to the board. Nothing a person typed is ever logged.

Notify claims the drafts it sends in one transaction before anything goes out, so a second request at once finds none.
The board takes them (they are deleted), refuses them (they are released), or does not answer (they are held back: they may
have been sent, and are not sent again unless he says so)."""
from __future__ import annotations

import secrets

from .. import comments, planning, presses, settle, view
from ..web import Request, Response
from . import section

NOTHING_TO_SEND = "There is no draft here to send, so nothing was posted."
ONLY_DELETE = ("Notes that may already have been sent can only be deleted from here: they are sent again only from the "
               "ticket's own round, by you. Nothing was sent.")
NOT_A_NOTE = "That is not something this page does to a note. Nothing was changed."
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
    found = section.locate(section.snapshot(request), ticket_form, round_form, store, user, section.rundown_list(request)[0])
    do, body = form.get("do", "").strip(), _clean(form.get("note", ""))
    if found is None:
        if do == "delete":       # his own draft can always be deleted, whatever has become of the ticket
            if form.get("note_id", "").isdigit() and int(form["note_id"]) in store.riding_draft_ids(user):
                return section.answer(request, "", RIDING)
            gone = form.get("note_id", "").isdigit() and store.delete_draft(user, int(form["note_id"]))
            return section.answer(request, "", "Draft deleted. Nothing had gone to the team." if gone else "That draft is not there.")
        return section.answer(request, "", section.left_the_list(request, ticket_form, round_form) if do == "save" else section.LEFT_THE_LIST)
    kind, ticket = found
    key = section.key_for(kind, ticket)
    ticket_id, round_ = (ticket.id if ticket else ""), form.get("round", "").strip()
    if do in ("delete", "update") and form.get("note_id", "").isdigit() and int(form["note_id"]) in store.riding_draft_ids(user):
        return section.answer(request, key, RIDING)
    if do == "delete":
        gone = form.get("note_id", "").isdigit() and store.delete_draft(user, int(form["note_id"]))
        return section.answer(request, key, "Draft deleted. Nothing had gone to the team." if gone else "That draft is not there.")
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
        changed = form.get("note_id", "").isdigit() and store.update_draft(user, int(form["note_id"]), body)
        return section.answer(request, key, "Draft changed. It has still gone nowhere." if changed else "That draft is not there.")
    if any(one.body == body and not one.held for one in store.drafts_for(user, ticket_id, round_)):
        return section.answer(request, key, ALREADY_SAVED)        # the same words are one draft (store.save_draft holds to it too)
    store.save_draft(user, ticket_id, round_, body, request.now, ticket.identifier if ticket else "",
                     kind != "orphan")
    return section.answer(request, key, "Note saved. It is a draft: nothing has gone to the team. Notify the team sends it, and so does a press.")


ALREADY_SAVED = "That note is already saved as a draft, so nothing new was saved. Nothing has gone to the team."


HELD_PRESS = ("Nothing was sent: the press of this ticket is held, and the notes you wrote before it went with the press: they "
              "will be on the ticket, in its comment, if it lands. Sending them a second way could put them on the ticket twice.")
HELD_NEW = ("Nothing was sent. Your new note is saved as a draft, and it will be there to send once the press settles; "
            "the press of this ticket is held, and the notes that went with it will be on the ticket, in its comment, if it lands.")
# W-H9: a note from a rundown to read is a comment on a closed ticket; the service leaves the label to the Lead.
REOPENS = (" A comment on a closed ticket reopens it for the Lead, so it leaves Rundowns to read at the next read of the board. Its "
           "fdr_review_pending label was not touched.")
HELD_LABEL_ONLY = ("Nothing was sent: the Rundown read of this ticket has not been answered by the board yet. Your notes are kept here as "
                   "drafts, to send once it settles.")
RIDING = ("That note went with a press the board has not answered yet, so it cannot be changed or deleted until the press settles. "
          "Nothing was changed.")


def notify(request: Request) -> Response:
    """Notify the team: the person's drafts of one section as ONE comment on its ticket, or, for the New Ticket box,
    as one new ticket."""
    refused = section.gate(request)
    if refused:
        return refused
    user, store = request.user, request.store
    round_ = request.form.get("round", "").strip()
    ticket_form = request.form.get("ticket", "").strip()
    found = section.locate(section.snapshot(request), ticket_form, round_, store, user, section.rundown_list(request)[0])
    if found is None:
        return section.answer(request, "", section.left_the_list(request, ticket_form, round_))
    kind, ticket = found
    key = section.key_for(kind, ticket)
    ticket_id = ticket.id if ticket else ""
    too_long = section.typed_note(request, ticket_id, round_, ticket.identifier if ticket else "",
                                  verified=kind != "orphan")          # what is typed goes with it, kept first
    draft_round = request.form.get("draft_round", "").strip() or round_      # drafts written in another round travel with the ticket
    if draft_round != round_ and draft_round not in section.rounds_for(request):
        return section.answer(request, key, NOT_A_NOTE)
    if request.form.get("resend") == "yes" and (draft_round != round_ or kind == "orphan"):
        return section.answer(request, key, ONLY_DELETE)
    if kind == "orphan":
        # No list holds this ticket: it is read fresh from the board first, and written to only if it is this project's.
        confirmed, said = section.confirm_ticket(request, section.board_for_press(request), ticket.id)
        if confirmed is None:
            return section.answer(request, key, said)
        ticket = section.PressedHead(ticket.id, confirmed)
        store.confirm_ticket(user, ticket.id, confirmed)
    if too_long:
        return section.answer(request, key, too_long)
    held = store.live_press(ticket_id, round_) if ticket_id else None
    if held is not None and held.state == "unconfirmed" and not presses.KINDS[held.kind].comment:
        return section.answer(request, key, HELD_LABEL_ONLY)
    if held is not None and held.state == "unconfirmed":
        riding = store.riding_draft_ids(user)
        fresh = [one for one in store.drafts_for(user, ticket_id, round_) if one.id not in riding]
        return section.answer(request, key, HELD_NEW if fresh else HELD_PRESS)
    if ticket_id and kind != "new":
        for each in dict.fromkeys([round_, draft_round]):          # a press given back may have landed after all: nothing is sent twice
            late = settle.settle_late(store, section.board_for_press(request), ticket_id, each, request.now)
            if late:
                return section.answer(request, key, late)
    token = secrets.token_hex(8)
    returned = False          # the board has answered: a failure after that may be of a comment that went
    try:
        drafts = store.claim_drafts(user, ticket_id, draft_round, token, include_held=request.form.get("resend") == "yes")
        if not drafts:
            return section.answer(request, key, NOTHING_TO_SEND)
        bodies, shown = [one.body for one in drafts], section.commits(request)
        board = section.board_for_press(request)
        if kind == "new":
            result, sentence = _open_ticket(request, board, bodies, shown)
        else:
            posted = board.add_comment(ticket.id, comments.notes_comment(bodies, user, shown))
            result = "sent" if posted.ok else "unknown" if posted.unknown else "refused"
            sentence = ("Sent %d note%s on %s as one comment. Neither a press nor a decision was made.%s"
                        % (len(drafts), "" if len(drafts) == 1 else "s", ticket.identifier or "that ticket",
                           REOPENS if kind == view.RUNDOWN_KIND else "") if result == "sent"
                        else MAY_HAVE_BEEN_SENT if result == "unknown"
                        else "Nothing was sent: %s Your notes are safe here." % posted.problem)
        returned = True
        if result == "sent":
            store.delete_claimed(token)          # exactly the drafts that went, and only because the board accepted them
            if kind != "new":
                store.add_posted(ticket.id, round_, "\n\n".join(bodies), request.now)
        elif result == "unknown":
            store.hold_claim(token)
        else:
            store.release_claim(token)
    except BaseException:
        # Something failed on our side. Before the board answered nothing went: the drafts are his again. After, they may
        # have gone: they are held, never released to be sent twice and never hidden.
        (store.hold_claim if returned else store.release_claim)(token)
        raise
    return section.answer(request, key, sentence)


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
