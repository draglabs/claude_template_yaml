"""POST /settings/chat-ceiling: a presser sets the board chat's daily ceiling for the project (W-H5).

It exists only while the project's `board-chat` switch is on (wsgi answers it as an unknown path otherwise). It passes the gate
every post passes and the settings page's own (the QA host, a presser), and is answered with the settings page. The ceiling is in
the project's store, set and recorded in one transaction, like a feature switch.
"""
import logging
import sqlite3

from .. import chat
from ..web import Request, Response
from . import settings

log = logging.getLogger("qa")

NOT_A_CEILING = "The daily ceiling is a whole number of messages from 1 to %d. Nothing was changed." % chat.DAILY_CEILING_MAX
NOT_WRITTEN = "The project's record cannot be written, so the ceiling was not changed. Nothing was changed."


def post(request: Request) -> Response:
    denied = settings._gate(request)
    if denied:
        return denied
    ceiling = chat.check_ceiling_text(request.form.get("ceiling", ""))
    if ceiling is None:
        return settings._page(request, NOT_A_CEILING, ok=False, status=400)
    store = request.registry.by_host(request.host).store
    try:
        store.set_chat_ceiling(ceiling, (request.now, request.user, "chat daily ceiling: %d messages" % ceiling))
    except sqlite3.Error as error:
        log.error("settings: the chat ceiling was not set: %s", type(error).__name__)
        return settings._page(request, NOT_WRITTEN, ok=False, status=500)
    return settings._page(request, "The daily ceiling of the chat is now %d messages." % ceiling)
