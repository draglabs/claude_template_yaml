"""POST /chat: one message of the board chat (W-H5), answered as a stream of JSON lines.

It exists only while the project's `board-chat` switch is on (wsgi answers it as an unknown path otherwise), and it has passed
the gate every post passes (same origin, the session's form token, a signed-in user). Any signed-in user of the project may ask.
The page sends the whole conversation in the form field `conversation` (JSON); the service keeps none of it and logs none of it.
Over a limit, or without a key, the answer is one JSON line with one sentence, and nothing is called.
"""
import logging
import sqlite3

from .. import chat, chat_flow, model as m, pages
from ..waiting import snapshot_of
from ..web import Response

log = logging.getLogger("qa")


def _stop(sentence: str, status: int) -> Response:
    return Response(status, chat_flow.stop_line(sentence), [("Content-Type", "application/x-ndjson; charset=utf-8")])


def _render(words: str, note: str) -> str:
    """The answer drawn as the board's text is, with links and images off (templates/_chat_answer.html)."""
    return pages.render("_chat_answer.html", text=words, note=note)


def post(request) -> Response:
    project = request.project
    if not project.secrets.chat_key:
        return _stop(chat.NO_KEY, 400)
    turns, refusal = chat.read_conversation(request.form.get("conversation"))
    if refusal is not None:
        return _stop(refusal.sentence, refusal.status)
    state, name, store = request.app.chat, project.registration.project, project.store
    if not state.take(name):
        return _stop(chat.BUSY, 429)
    row, handed = None, False
    try:
        ceiling = store.chat_ceiling() or chat.DAILY_CEILING_DEFAULT
        try:
            row, over = store.chat_begin(request.now, chat_flow.day_of(request.now), request.user,
                                         request.now - chat.RATE_WINDOW_S, chat.RATE_MESSAGES, ceiling)
        except sqlite3.Error as error:
            log.error("chat: a message could not be counted: %s", type(error).__name__)
            return _stop(chat.NOT_RECORDED, 500)
        if over == "rate":
            return _stop(chat.RATE, 429)
        if over == "ceiling":
            return _stop(chat.CEILING % ceiling, 429)
        kept = store.load_list()
        snapshot = snapshot_of(kept.body if kept else None)
        own, other = chat.named(turns, project.registration.board.ticket_prefix)
        reads = chat_flow.read_tickets(project, own, other, snapshot, request.app.services, state)
        sent = chat.build_request(name, chat.listed_from(snapshot, project.registration.board.planning_project), reads, turns)
        pieces = request.app.services.model_for(project).stream(sent, chat.ANSWER_BUDGET_S)
        answer = chat_flow.Answering(pieces, request.app.services.monotonic, _render, chat_flow.finisher(store, state, name, row))
        handed = True
        return Response.ndjson_stream(answer)
    finally:
        if not handed:
            if row is not None:
                try:
                    store.chat_end(row, m.FAILED, m.Usage())
                except sqlite3.Error:
                    pass
            state.give_back(name)
