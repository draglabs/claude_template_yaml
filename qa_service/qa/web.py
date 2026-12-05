"""The request and the response the handlers work with. Plain values; no framework."""
from __future__ import annotations

import hmac
import json
from http.cookies import SimpleCookie
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import signin
from .registry import Project, Registry
from .store import Session

SESSION_COOKIE = "__Host-qa_session"   # the prefix makes a browser keep it Secure, Path=/ and host-only
SIGNIN_FORM_COOKIE = "__Host-qa_signin"   # holds the nonce of a sign-in form; nothing is stored for it
MAX_BODY_BYTES = 64 * 1024
FRAME_MARKER = "?frame=1"
NDJSON_TYPE = "application/x-ndjson; charset=utf-8"

STATUS = {200: "OK", 303: "See Other", 304: "Not Modified", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
          413: "Payload Too Large", 401: "Unauthorized", 429: "Too Many Requests", 503: "Service Unavailable", 500: "Internal Server Error"}


class BodyTooLarge(Exception):
    pass


class Response:
    def __init__(self, status: int, body: bytes = b"", headers: Optional[List[Tuple[str, str]]] = None):
        self.status = status
        self.body = body
        self.headers = list(headers or [])
        self.stream: Optional[Iterable[bytes]] = None     # a body sent as it is made (the board chat's answer); then `body` is unused

    @classmethod
    def html(cls, text: str, status: int = 200) -> "Response":
        return cls(status, text.encode("utf-8"), [("Content-Type", "text/html; charset=utf-8")])

    @classmethod
    def json(cls, value, status: int = 200) -> "Response":
        return cls(status, json.dumps(value).encode("utf-8"), [("Content-Type", "application/json")])

    @classmethod
    def ndjson_stream(cls, lines: Iterable[bytes], status: int = 200) -> "Response":
        """A body of JSON lines, sent as each is made: no Content-Length, so the server sends it in chunks. The iterable's
        `close()` is called by the server when it is done or the browser went away."""
        response = cls(status, b"", [("Content-Type", NDJSON_TYPE)])
        response.stream = lines
        return response

    @classmethod
    def redirect(cls, location: str) -> "Response":
        return cls(303, b"", [("Location", location)])

    def set_cookie(self, name: str, value: str, max_age: int) -> None:
        self.headers.append(("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; Secure; HttpOnly; SameSite=Lax"
                             % (name, value, max_age)))

    def set_session_cookie(self, token: str, max_age: int) -> None:
        self.set_cookie(SESSION_COOKIE, token, max_age)

    def clear_cookie(self, name: str) -> None:
        self.set_cookie(name, "", 0)

    def clear_session_cookie(self) -> None:
        self.clear_cookie(SESSION_COOKIE)


class Request:
    def __init__(self, environ: dict, registry: Registry, project: Project, host: str, now: float,
                 signing_key: bytes, app):
        self.environ = environ
        self.registry = registry
        self.project = project
        self.host = host                      # the normalised name: lower case, no port, no trailing dot
        self.now = now
        self.signing_key = signing_key
        self.app = app                        # the App: services, the refresher, the framework commit
        self.method = environ.get("REQUEST_METHOD", "GET").upper()
        self.path = environ.get("PATH_INFO", "")
        self._form: Optional[Dict[str, str]] = None
        self._session: Optional[Session] = None
        self._session_loaded = False
        self._user: Optional[str] = None
        self._user_loaded = False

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
        """The signed-in user: the session's user, if the project still has that user and the
        session was issued under the password the user has now. Else None."""
        if not self._user_loaded:
            self._user_loaded = True
            session = self.session
            if session:
                stored = self.registry.users(self.project.registration.project).get(session.username)
                if stored is not None and hmac.compare_digest(signin.fingerprint(stored).encode(),
                                                              session.fingerprint.encode()):
                    self._user = session.username
        return self._user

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

    def body_bytes(self, limit: int = MAX_BODY_BYTES) -> bytes:
        """The request body as it was sent, whatever its type, up to `limit` bytes; BodyTooLarge past it. A caller that keeps any of
        it decodes it strictly (wellformed.undecodable_at), never with a replacement character."""
        try:
            length = int(self.environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            raise BodyTooLarge() from None
        if length < 0 or length > limit:
            raise BodyTooLarge()
        return self.environ["wsgi.input"].read(length)

    def bearer(self) -> str:
        """The token of an `Authorization: Bearer <token>` header; "" when there is none."""
        scheme, _, token = self.environ.get("HTTP_AUTHORIZATION", "").strip().partition(" ")
        return token.strip() if scheme.lower() == "bearer" else ""

    @property
    def query(self) -> Dict[str, str]:
        """The query string's fields, the first of each."""
        return {key: values[0] for key, values in parse_qs(self.environ.get("QUERY_STRING", ""), keep_blank_values=True).items()}

    @property
    def frame_suffix(self) -> str:
        """The marker that the page is shown in the bubble's panel; it is kept through every redirect and form."""
        return FRAME_MARKER if parse_qs(self.environ.get("QUERY_STRING", "")).get("frame") == ["1"] else ""

    def same_origin(self) -> bool:
        """A form post must come from this very host over https: its Origin, else its Referer.
        A browser leaves the port out for 443, so the name without a port is right; the Host header's
        own port, if it sent one, is right too."""
        raw = self.environ.get("HTTP_HOST", "").strip().lower()
        expected = {"https://" + self.host, "https://" + raw}
        origin = self.environ.get("HTTP_ORIGIN")
        if origin is not None:
            return origin.strip().lower() in expected
        referer = self.environ.get("HTTP_REFERER")
        if referer:
            parts = urlsplit(referer)
            return "%s://%s" % (parts.scheme, parts.netloc.lower()) in expected
        return False
