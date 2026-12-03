"""QA complete, Accept, Write the ticket and Cut the ticket.

One press is: refuse early what the kept list already says is done, read the ticket fresh, decide (presses.decide),
record the press, send ONE update that carries the comment with the labels, the assignee and the status, then keep
what the board answered and remove the drafts it carried. A refused update takes the record back.
"""
from __future__ import annotations

import json

from .. import presses, view
from ..web import Request, Response
from . import section

ANSWER_KEPT_MAX = 2000
ALREADY = "%s has already been pressed for this round (%s, by %s), so nothing was sent again. One press per ticket per round."
WRONG_STAGE = "This planning ticket is not at that stage: it is waiting for %s. Nothing was sent. Reload to see it."


def _done(kind: presses.Kind, planned_assignee: str) -> str:
    if kind.name == "complete":
        return "fdr_qa_1 is cleared and the ticket is handed to %s, in progress." % kind.agent
    if kind.add:
        return "fdr_qa_2 is replaced by %s and the ticket is handed to %s, in progress." % (kind.add, kind.agent)
    return "fdr_question is cleared and the ticket stays with its holder, in progress."


def press(request: Request) -> Response:
    refused = section.gate(request)
    if refused:
        return refused
    form, user, store = request.form, request.user, request.store
    name = form.get("kind", "").strip()
    if name == "accept" and form.get("keep_flag", "").strip() == "yes":
        name = "accept_keep"
    kind = presses.KINDS.get(name)
    if kind is None:
        return section.answer(request, "", "That is not a press this page makes. Nothing was sent.")
    ticket_id = form.get("ticket", "").strip()
    found = section.locate(section.snapshot(request), ticket_id, kind.round)
    if found is None or found[0] == "new":
        return section.answer(request, "", section.LEFT_THE_LIST)
    where, ticket = found
    key = section.key_for(where, ticket)
    if where == "planning" and (kind.name == "cut") != ticket.written:
        return section.answer(request, key, WRONG_STAGE % ("Cut the ticket" if ticket.written else "Write the ticket"))
    since = (ticket.waiting_since if where == "waiting" else ticket.since) or 0.0
    earlier = store.press_for(ticket.id, kind.round, since)
    if earlier:
        return section.answer(request, key, ALREADY % (ticket.identifier, comments_first(earlier.kind), earlier.username))

    board = section.board_for_press(request)
    read = board.issue(ticket.id)
    if not read.ok:
        return section.answer(request, key, "Nothing was sent: %s" % read.problem)
    snapshot = section.with_names(request, board, section.snapshot(request), (kind.add,) if kind.add else (),
                                  (kind.agent,) if kind.agent else ())
    drafts = store.drafts_for(user, ticket.id, kind.round)
    planned = presses.decide(kind.name, read.value, snapshot.labels, snapshot.agents, [one.body for one in drafts], user,
                             section.commits(request))
    if not planned.ok:
        return section.answer(request, key, planned.problem)
    plan = planned.value
    commit = " ".join(sha for _, sha in section.commits(request) if sha)
    recorded = store.record_press(ticket=ticket.id, round=kind.round, since=plan.since, kind=kind.name, username=user,
                                  now=request.now, commit=commit)
    if recorded is None:
        later = store.press_for(ticket.id, kind.round, plan.since)
        return section.answer(request, key, ALREADY % (ticket.identifier, comments_first(later.kind) if later else kind.first_line,
                                                      later.username if later else "someone"))
    answered = board.update_issue(ticket.id, comment=plan.comment, label_ids=list(plan.label_ids),
                                  assignee_agent_id=plan.assignee, status=plan.status)
    if not answered.ok:
        store.take_back_press(recorded)
        return section.answer(request, key, "Nothing was sent: %s The press was not recorded either, so it can be pressed again. "
                                            "Your notes are safe here." % answered.problem)
    store.keep_answer(recorded, json.dumps(answered.value)[:ANSWER_KEPT_MAX])
    sent = store.delete_drafts(user, [one.id for one in drafts])
    carried = " %d note%s of yours went with it." % (sent, "" if sent == 1 else "s") if sent else ""
    return section.answer(request, key, "%s posted on %s.%s %s" % (plan.first_line, ticket.identifier, carried, _done(kind, plan.assignee)))


def comments_first(kind_name: str) -> str:
    from .. import comments
    return comments.FIRST_LINES.get(kind_name, kind_name)
