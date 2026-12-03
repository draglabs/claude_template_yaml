"""The request and the response the handlers work with. Plain values; no framework."""
from __future__ import annotations

import json
from http.cookies import SimpleCookie
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from .registry import Project, Registry
from .store import Session

SESSION_COOKIE = "__Host-qa_session"   # the prefix makes a browser keep it Secure, Path=/ and host-only
MAX_BODY_BYTES = 64 * 1024

STATUS = {200: "OK", 303: "See Other", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
          413: "Payload Too Large", 401: "Unauthorized", 429: "Too Many Requests", 500: "Internal Server Error"}


class BodyTooLarge(Exception):
    pass


class Response:
    def __init__(self, status: int, body: bytes = b"", headers: Optional[List[Tuple[str, str]]] = None):
        self.status = status
        self.body = body
        self.headers = list(headers or [])

    @classmethod
    def html(cls, text: str, status: int = 200) -> "Response":
        return cls(status, text.encode("utf-8"), [("Content-Type", "text/html; charset=utf-8")])

    @classmethod
    def json(cls, value, status: int = 200) -> "Response":
        return cls(status, json.dumps(value).encode("utf-8"), [("Content-Type", "application/json")])

    @classmethod
    def redirect(cls, location: str) -> "Response":
        return cls(303, b"", [("Location", location)])

    def set_session_cookie(self, token: str, max_age: int) -> None:
        self.headers.append(("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; Secure; HttpOnly; SameSite=Lax"
                             % (SESSION_COOKIE, token, max_age)))

    def clear_session_cookie(self) -> None:
        self.set_session_cookie("", 0)


class Request:
    def __init__(self, environ: dict, registry: Registry, project: Project, host: str, now: float):
        self.environ = environ
        self.registry = registry
        self.project = project
        self.host = host                      # as sent, lower-cased; the session is kept for it
        self.now = now
        self.method = environ.get("REQUEST_METHOD", "GET").upper()
        self.path = environ.get("PATH_INFO", "")
        self._form: Optional[Dict[str, str]] = None
        self._session: Optional[Session] = None
        self._session_loaded = False

    @property
    def store(self):
        return self.project.store

    @property
    def cookies(self) -> Dict[str, str]:
        jar = SimpleCookie()
        try:
            jar.load(self.environ.get("HTTP_COOKIE", ""))
        except Exception:
            return {}
        return {name: morsel.value for name, morsel in jar.items()}

    @property
    def session_token(self) -> Optional[str]:
        return self.cookies.get(SESSION_COOKIE)

    @property
    def session(self) -> Optional[Session]:
        """The session this cookie names on this host, signed in or not; None without one."""
        if not self._session_loaded:
            token = self.session_token
            self._session = self.store.find_session(token, self.host, self.now) if token else None
            self._session_loaded = True
        return self._session

    @property
    def user(self) -> Optional[str]:
        return self.session.username if self.session else None

    @property
    def form(self) -> Dict[str, str]:
        if self._form is None:
            self._form = {}
            if self.environ.get("CONTENT_TYPE", "").split(";")[0].strip() == "application/x-www-form-urlencoded":
                try:
                    length = int(self.environ.get("CONTENT_LENGTH") or 0)
                except ValueError:
                    length = MAX_BODY_BYTES + 1
                if length > MAX_BODY_BYTES:
                    raise BodyTooLarge()
                raw = self.environ["wsgi.input"].read(length).decode("utf-8", "replace")
                self._form = {key: values[0] for key, values in parse_qs(raw, keep_blank_values=True).items()}
        return self._form

    def same_origin(self) -> bool:
        """A form post must come from this very host over https: its Origin, else its Referer."""
        expected = "https://" + self.host
        origin = self.environ.get("HTTP_ORIGIN")
        if origin is not None:
            return origin.strip().lower() == expected
        referer = self.environ.get("HTTP_REFERER")
        if referer:
            parts = urlsplit(referer)
            return "%s://%s" % (parts.scheme, parts.netloc.lower()) == expected
        return False
