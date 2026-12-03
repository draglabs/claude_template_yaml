"""Drafts and Notify the team. A note is a draft under the signed-in person until Notify the team (or a press) sends it:
saving writes nothing to the board. Nothing a person typed is ever logged."""
from __future__ import annotations

from .. import comments, planning, presses
from ..web import Request, Response
from . import section

NOTHING_TO_SEND = "There is no draft here to send, so nothing was posted."
NOT_A_NOTE = "That is not something this page does to a note. Nothing was changed."


def _clean(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()


def note(request: Request) -> Response:
    """Save, change or delete one of the signed-in person's own drafts."""
    refused = section.gate(request)
    if refused:
        return refused
    form, user, store = request.form, request.user, request.store
    found = section.locate(section.snapshot(request), form.get("ticket", "").strip(), form.get("round", "").strip())
    if found is None:
        return section.answer(request, "", section.LEFT_THE_LIST)
    kind, ticket = found
    key = section.key_for(kind, ticket)
    action, body = form.get("action", "").strip(), _clean(form.get("note", ""))
    ticket_id, round_ = (ticket.id if ticket else ""), form.get("round", "").strip()
    if action == "delete":
        gone = form.get("note_id", "").isdigit() and store.delete_draft(user, int(form["note_id"]))
        return section.answer(request, key, "Draft deleted. Nothing had gone to the team." if gone else "That draft is not there.")
    if action not in ("save", "update"):
        return section.answer(request, key, NOT_A_NOTE)
    if not body:
        return section.answer(request, key, "An empty note is not a note. Nothing was saved.")
    if len(body) > comments.MAX_NOTE:
        return section.answer(request, key, "That note is %d characters and the most is %d. Nothing was saved." % (len(body), comments.MAX_NOTE))
    if action == "update":
        changed = form.get("note_id", "").isdigit() and store.update_draft(user, int(form["note_id"]), body)
        return section.answer(request, key, "Draft changed. It has still gone nowhere." if changed else "That draft is not there.")
    store.save_draft(user, ticket_id, round_, body, request.now)
    return section.answer(request, key, "Note saved. It is a draft: nothing has gone to the team. Notify the team sends it, and so does a press.")


def notify(request: Request) -> Response:
    """Notify the team: the person's drafts of one section as ONE comment on its ticket, or, for the New Ticket box,
    as one new ticket. The drafts go only when the board accepted it; refused, they stay."""
    refused = section.gate(request)
    if refused:
        return refused
    user, store = request.user, request.store
    found = section.locate(section.snapshot(request), request.form.get("ticket", "").strip(), request.form.get("round", "").strip())
    if found is None:
        return section.answer(request, "", section.LEFT_THE_LIST)
    kind, ticket = found
    key = section.key_for(kind, ticket)
    round_ = request.form.get("round", "").strip()
    drafts = store.drafts_for(user, ticket.id if ticket else "", round_)
    if not drafts:
        return section.answer(request, key, NOTHING_TO_SEND)
    bodies, ids, shown = [one.body for one in drafts], [one.id for one in drafts], section.commits(request)
    board = section.board_for_press(request)
    if kind == "new":
        sent, sentence = _open_ticket(request, board, bodies, shown)
    else:
        posted = board.add_comment(ticket.id, comments.notes_comment(bodies, user, shown))
        sent = posted.ok
        sentence = ("Sent %d note%s on %s as one comment. Neither a press nor a decision was made."
                    % (len(drafts), "" if len(drafts) == 1 else "s", ticket.identifier)
                    if sent else "Nothing was sent: %s Your notes are safe here." % posted.problem)
    if sent:
        store.delete_drafts(user, ids)          # exactly the drafts that went, and only because the board accepted them
    return section.answer(request, key, sentence)


def _open_ticket(request: Request, board, bodies, shown):
    """(whether the board took it, the sentence to show)."""
    registration = request.project.registration
    found = section.snapshot(request)
    found = section.with_names(request, board, found, (), (planning.STRATEGIST,), registration.board.planning_project)
    missing = []
    if not found.planning_project_id:
        missing.append("project named %s" % registration.board.planning_project)
    if planning.STRATEGIST not in found.agents:
        missing.append("agent named %s" % planning.STRATEGIST)
    if missing:
        return False, presses.behind(missing)
    title, description = comments.new_ticket(bodies, request.user, shown)
    made = board.create_issue(title=title, description=description, assignee_agent_id=found.agents[planning.STRATEGIST],
                              project_id=found.planning_project_id)
    if not made.ok:
        return False, "Nothing was sent: %s Your notes are safe here." % made.problem
    name = made.value.get("identifier")
    return True, "Opened %s in the %s project for %s." % (name if isinstance(name, str) and name else "a new ticket",
                                                          registration.board.planning_project, planning.STRATEGIST)
