"""Host routing, the routes, the origin and token check, the frame policy.

The project is picked from the Host header and from nothing else. SERVER_NAME, the
forwarding headers, the path, a cookie and the query are never consulted for it.
"""
from __future__ import annotations

import hmac
import logging
import os
from typing import Callable, Dict, Optional, Tuple

from . import pages, signin, switches
from .handlers import api, healthz, notes, release, settings, static, status, view
from .handlers import chat as chat_handler, chat_settings
from .handlers import archive as archive_handlers
from .handlers import fresh as fresh_handlers
from .archive import SWITCH as ARCHIVE_SWITCH
from .fresh import SWITCH as REFRESH_SWITCH
from .chat_flow import ChatState
from .handlers import harness as harness_page
from .handlers import presses as press_handlers
from .handlers import signin as signin_page
from .handlers import switches as switch_handlers
from .errors import ConfigError
from .refresh import Refresher
from .refusals import Refusals
from .registry import Registry, normalise_host
from .services import Services
from .web import BodyTooLarge, Request, Response, SIGNIN_FORM_COOKIE, STATUS

log = logging.getLogger("qa")

ROUTES: Dict[str, Dict[str, Callable[[Request], Response]]] = {
    "/healthz": {"GET": healthz.get},
    "/signin": {"GET": signin_page.get, "POST": signin_page.post},
    "/signout": {"POST": signin_page.signout},
    "/": {"GET": view.get},
    "/section": {"GET": view.one_section},
    "/note": {"POST": notes.note},
    "/notify": {"POST": notes.notify},
    "/press": {"POST": press_handlers.press},
    "/finish": {"POST": press_handlers.finish},
    "/status": {"GET": status.get},
    "/harness/": {"GET": harness_page.get},
    "/harness": {"GET": harness_page.get},
    "/harness/again": {"POST": harness_page.again},
    "/bubble.js": {"GET": static.bubble_js},
    "/view.js": {"GET": static.view_js},
    # The board chat (W-H5): one message, answered as a stream; and its script.
    "/chat": {"POST": chat_handler.post},
    "/chat.js": {"GET": static.chat_js},
}

# The Release Manager: a page of the project's one host, with the QA host's own session. Everything it serves is under /release.
RELEASE_PATH = "/release"


def content_security_policy(framing: str) -> str:
    """The policy of every response: the page may load and send only what this service serves, and nothing else, whatever its text says.
    Script, images, connections (view.js's fetches) and form posts: this origin. Style: the pages' own `<style>` elements and nothing
    else (no style attribute, no stylesheet file: none is served). No frame, object or base address. `framing` is the origins that may frame
    the page (`'none'` for the Release Manager and the settings page). Why each is there is in the README."""
    return ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; style-src-attr 'none'; img-src 'self'; connect-src 'self'; "
            "form-action 'self'; frame-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors %s" % framing)
ROUTES[RELEASE_PATH] = {"GET": release.get}
ROUTES[RELEASE_PATH + "/"] = {"GET": release.get}
ROUTES[RELEASE_PATH + "/press"] = {"POST": release.press}
ROUTES[RELEASE_PATH + "/recheck"] = {"POST": release.recheck}

# The settings page: its one page and a post for each change.
ROUTES["/settings"] = {"GET": settings.get}
ROUTES.update({path: {"POST": settings.post} for path in settings.ACTIONS})
# A feature switch is in the project's store, not its files: its own handler, behind the same gates.
ROUTES["/settings/switch"] = {"POST": switch_handlers.post}
# The board chat's daily ceiling is in the project's store too (W-H5).
ROUTES["/settings/chat-ceiling"] = {"POST": chat_settings.post}

# Paths that exist only while a feature switch is on for the project: with it off, each answers exactly as an unknown path does,
# before any gate.
SWITCHED_ROUTES: Dict[str, Tuple[str, Dict[str, Callable[[Request], Response]]]] = {
    # W-H7, the open view keeps itself current: the page's poll and the part of the view it draws again.
    "/view/version": (REFRESH_SWITCH, {"GET": fresh_handlers.version}),
    "/view/board": (REFRESH_SWITCH, {"GET": fresh_handlers.board}),
    # W-H11, the Archive: the next ten (or a tab's first ten), and an archived ticket's rundown when it is opened.
    "/archive/items": (ARCHIVE_SWITCH, {"GET": archive_handlers.items}),
    "/archive/rundown": (ARCHIVE_SWITCH, {"GET": archive_handlers.rundown}),
}

# What a project's own build or job calls, with the project's token as a bearer header and not a browser's
# session. These paths are the only ones exempt from the origin and form-token check, and each is refused
# without that token. Later items add their paths here (/api/harness, the release calls).
API_ROUTES: Dict[str, Dict[str, Callable[[Request], Response]]] = {
    "/api/status": {"POST": api.post_status},
    "/api/harness": {"POST": api.post_harness},
}


class App:
    def __init__(self, registry: Registry, clock: Callable[[], float], services: Services,
                 signing_key: Optional[bytes] = None, framework_commit: Optional[str] = None):
        self.registry = registry
        self.clock = clock
        self.services = services
        self.refresher = Refresher(services, clock, current=lambda one: registry.current(one.registration.project),
                                    hold=lambda one: registry.lock(one.registration.project))
        self.framework_commit = framework_commit      # QA_FRAMEWORK_COMMIT; None when it is not set
        self.chat = ChatState(services.monotonic)       # the board chat's open answers and tickets read lately, per project
        self.refusals = Refusals()                      # W-J11: the last refusal of a press that left no record, per project, ticket, kind
        # Signs the sign-in forms. Random for each start: a form open across a restart is asked for again.
        self.signing_key = signing_key if signing_key is not None else os.urandom(32)

    def __call__(self, environ, start_response):
        response = self._respond(environ)
        if response.stream is not None:
            # Sent as it is made (the board chat's answer): no Content-Length, so the server sends chunks; it calls close() at the end.
            start_response("%d %s" % (response.status, STATUS[response.status]), response.headers)
            return response.stream
        start_response("%d %s" % (response.status, STATUS[response.status]),
                       response.headers + [("Content-Length", str(len(response.body)))])
        return [response.body]

    def _respond(self, environ) -> Response:
        path = environ.get("PATH_INFO", "")
        host = environ.get("HTTP_HOST")
        project = self.registry.by_host(host) if path.startswith("/") else None
        if project is None:
            return Response(404)          # no body, no cookie, nothing that says what is registered
        request = Request(environ, self.registry, project, normalise_host(host), self.clock(), self.signing_key, self)
        try:
            response = self._dispatch(request)
        except BodyTooLarge:
            response = self._failure(request, 413, "That request is too large.")
        except ConfigError as exc:
            # A ConfigError's text quotes no value, so an operator can be told which file to fix.
            log.error("request failed: configuration: %s", exc)
            response = self._failure(request, 500, "Something went wrong. Nothing was changed by this request.")
        except Exception as exc:
            # The type and where it was raised, not the message and not a chained traceback: an
            # error's text can hold a piece of a secrets file.
            frame = exc.__traceback__
            while frame.tb_next:
                frame = frame.tb_next
            log.error("request failed: %s at %s:%d", type(exc).__name__,
                      os.path.basename(frame.tb_frame.f_code.co_filename), frame.tb_lineno)
            response = self._failure(request, 500, "Something went wrong. Nothing was changed by this request.")
        self._add_policy(response, request)
        log.info("%s %s %s %d", request.host, request.method, ascii(request.path), response.status)
        return response

    def _dispatch_api(self, request: Request) -> Response:
        """A call by a project's build or job. The project is the host's; the token must be that project's."""
        methods = API_ROUTES[request.path]
        if request.host != request.project.registration.qa_host:
            return self._failure(request, 404, "There is nothing at this address.")
        handler = methods.get(request.method)
        if handler is None:
            return self._failure(request, 405, "That method is not allowed here.")
        sent, expected = request.bearer(), request.project.secrets.harness_token
        if not sent or not hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8")):
            response = self._failure(request, 401, "A project's token is needed: send it as a bearer token.")
            response.headers.append(("WWW-Authenticate", "Bearer"))
            return response
        return handler(request)

    def _failure(self, request: Request, status: int, detail: str) -> Response:
        """An error answer in the form the caller reads: JSON for an API path, a page for the rest."""
        if request.path in API_ROUTES:
            return Response.json({"error": detail}, status)
        return self._error(status, detail, request)

    def _dispatch(self, request: Request) -> Response:
        if request.path in API_ROUTES:
            return self._dispatch_api(request)
        methods = ROUTES.get(request.path)
        if methods is None and request.path in SWITCHED_ROUTES:
            switch, switched = SWITCHED_ROUTES[request.path]
            methods = switched if switches.is_on(request.project, switch) else None
        if methods is None:
            return self._error(404, "There is nothing at this address.", request)
        handler = methods.get(request.method)
        if handler is None:
            return self._error(405, "That method is not allowed here.", request)
        if request.method == "POST":
            refused = self._refuse_post(request)
            if refused:
                return refused
        return handler(request)

    def _refuse_post(self, request: Request):
        """Every form post: from this origin, with the token of the session it was sent from."""
        if not request.same_origin():
            self._log_refusal(request, "the request did not come from this site (wrong origin)")
            return self._error(403, "That request did not come from this site.", request)
        sent = request.form.get("csrf_token", "")
        if request.path == "/signin":
            # No session yet: the token is the form's own, bound to this browser by its cookie.
            expected = signin.form_token_for(request.signing_key, request.host,
                                             request.cookies.get(SIGNIN_FORM_COOKIE), request.now)
        elif request.path == "/signout":
            expected = request.session.csrf if request.session else None
        else:
            # Every other post is a signed-in user's: a session whose user is gone or whose password changed is not one.
            expected = request.session.csrf if request.user else None
        if expected is None or not hmac.compare_digest(expected.encode(), sent.encode()):
            self._log_refusal(request, "there is no session to check the form's token against (signed out or session ended)" if expected is None
                              else "the form's token does not match the session's (a form that is out of date)")
            return self._error(403, "That form is out of date, or you have been signed out. Nothing was done. Copy any text you typed before you reload or sign in again.", request)
        return None

    @staticmethod
    def _log_refusal(request: Request, why: str) -> None:
        """Which of the gate's refusals it was. Only the host, the path and the reason: never a token, a cookie or a session value."""
        log.warning("%s POST %s refused (403): %s", request.host, ascii(request.path), why)

    def _error(self, status: int, detail: str, request: Optional[Request] = None) -> Response:
        """With the request, a framed page keeps the frame shell, so view.js loads and Escape works."""
        if request is None:
            return Response.html(pages.render("error.html", project="QA", heading=STATUS[status], detail=detail), status)
        return Response.html(pages.render_for(request, "error.html", project="QA", heading=STATUS[status],
                                              detail=detail), status)

    @staticmethod
    def _add_policy(response: Response, request: Request) -> None:
        origins = " ".join(request.project.registration.dev_origins) or "'none'"
        if request.path == RELEASE_PATH or request.path.startswith(RELEASE_PATH + "/"):
            origins = "'none'"      # the Release Manager is never framed, not by a dev origin either: the bubble's second button is a link
        if request.path.startswith("/settings"):
            origins = "'none'"      # the settings page and everything under it is never framed, with or without `?frame=1`: the window links to it, in the whole tab
        if not any(name.lower() == "cache-control" for name, _ in response.headers):
            response.headers.append(("Cache-Control", "no-store"))      # a script sets its own short lifetime
        response.headers += [
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "same-origin"),
            # The dev origins may frame; no one else. Everything else the page loads is the service's own: see content_security_policy.
            ("Content-Security-Policy", content_security_policy(origins)),
        ]
