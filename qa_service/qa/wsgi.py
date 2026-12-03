"""Host routing, the routes, the origin and token check, the frame policy.

The project is picked from the Host header and from nothing else. SERVER_NAME, the
forwarding headers, the path, a cookie and the query are never consulted for it.
"""
from __future__ import annotations

import hmac
import logging
from typing import Callable, Dict, Tuple

from . import pages
from .handlers import healthz, signin, view
from .registry import Registry
from .web import BodyTooLarge, Request, Response, STATUS

log = logging.getLogger("qa")

ROUTES: Dict[str, Dict[str, Callable[[Request], Response]]] = {
    "/healthz": {"GET": healthz.get},
    "/signin": {"GET": signin.get, "POST": signin.post},
    "/signout": {"POST": signin.signout},
    "/": {"GET": view.get},
}


class App:
    def __init__(self, registry: Registry, clock: Callable[[], float]):
        self.registry = registry
        self.clock = clock

    def __call__(self, environ, start_response):
        response = self._respond(environ)
        start_response("%d %s" % (response.status, STATUS[response.status]),
                       response.headers + [("Content-Length", str(len(response.body)))])
        return [response.body]

    def _respond(self, environ) -> Response:
        path = environ.get("PATH_INFO", "")
        host = environ.get("HTTP_HOST")
        project = self.registry.by_host(host) if path.startswith("/") else None
        if project is None:
            return Response(404)          # no body, no cookie, nothing that says what is registered
        request = Request(environ, self.registry, project, host.strip().lower(), self.clock())
        try:
            response = self._dispatch(request)
        except BodyTooLarge:
            response = self._error(413, "That request is too large.")
        except Exception as exc:
            log.error("request failed: %s", type(exc).__name__, exc_info=True)
            response = self._error(500, "Something went wrong. Nothing was changed by this request.")
        self._add_policy(response, request)
        log.info("%s %s %s %d", request.host, request.method, ascii(request.path), response.status)
        return response

    def _dispatch(self, request: Request) -> Response:
        methods = ROUTES.get(request.path)
        if methods is None:
            return self._error(404, "There is nothing at this address.")
        handler = methods.get(request.method)
        if handler is None:
            return self._error(405, "That method is not allowed here.")
        if request.method == "POST":
            refused = self._refuse_post(request)
            if refused:
                return refused
        return handler(request)

    def _refuse_post(self, request: Request):
        """Every form post: from this origin, with the token of the session it was sent from."""
        if not request.same_origin():
            return self._error(403, "That request did not come from this site.")
        session = request.session
        sent = request.form.get("csrf_token", "")
        if session is None or not hmac.compare_digest(session.csrf.encode(), sent.encode()):
            return self._error(403, "That form is out of date. Go back, reload it and try again.")
        return None

    def _error(self, status: int, detail: str) -> Response:
        return Response.html(pages.render("error.html", project="QA", heading=STATUS[status], detail=detail), status)

    @staticmethod
    def _add_policy(response: Response, request: Request) -> None:
        origins = " ".join(request.project.registration.dev_origins) or "'none'"
        response.headers += [
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "same-origin"),
            ("Content-Security-Policy", "frame-ancestors " + origins),   # the dev origins may frame; no one else
        ]
