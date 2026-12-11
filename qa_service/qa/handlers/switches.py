"""POST /settings/switch: a presser switches one feature switch on or off for the project, with no restart.

It has passed the gate every post passes (wsgi: origin, the session's form token, a signed-in user); here it passes the
settings page's own (the QA host, a presser) and is answered with the settings page. A switch is not in the project's
files: it is in the project's store, set and recorded in one transaction. A name not on the list, or a state other
than on or off, is refused with one sentence and changes nothing.
"""
import logging
import sqlite3

from .. import switches
from ..web import Request, Response
from . import settings

log = logging.getLogger("qa")

NOT_A_SWITCH = "That is not a feature switch of this service. Nothing was changed."
NOT_A_STATE = "A switch is set on or off. Nothing was changed."
NOT_WRITTEN = "The project's record cannot be written, so the switch was not changed. Nothing was changed."


def post(request: Request) -> Response:
    denied = settings._gate(request)
    if denied:
        return denied
    form = request.form
    name, state = form.get("name", ""), form.get("state", "")
    if switches.find(name) is None:
        return settings._page(request, NOT_A_SWITCH, ok=False, status=400)
    if state not in (switches.ON, switches.OFF):
        return settings._page(request, NOT_A_STATE, ok=False, status=400)
    on = state == switches.ON
    store = request.registry.by_host(request.host).store
    try:
        changed = store.set_switch(name, on, (request.now, request.user, switches.record_text(name, on)))
    except sqlite3.Error as error:
        log.error("settings: the switch %s was not set: %s", name, type(error).__name__)
        return settings._page(request, NOT_WRITTEN, ok=False, status=500)
    if not changed:
        return settings._page(request, "The switch %s is already %s. Nothing was changed." % (name, state))
    # W-J8: what is read may change with it (fdr_start, W-J1). Turned on and off over and over, it lifts the floor once a floor.
    request.app.refresher.changed(request.registry.by_host(request.host), free=True)
    return settings._page(request, "The switch %s is %s." % (name, state))
