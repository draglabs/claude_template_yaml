"""The one place a connection is opened. The real sides of the board and the app site use it;
a test gives them a fake and no test opens a connection.

A request never follows a redirect: a bearer key would travel to the host it was sent on to.
"""
from __future__ import annotations

import http.client
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Mapping

# The longest body read. A board answer larger than this is reported, not parsed.
MAX_BODY_BYTES = 4_000_000


@dataclass(frozen=True)
class Reply:
    status: int
    text: str
    headers: Mapping[str, str] = field(default_factory=dict)
    too_large: bool = False       # more than MAX_BODY_BYTES arrived; `text` holds the first MAX_BODY_BYTES + 1 of them


def over_cap(reply: "Reply") -> bool:
    """True when the body is larger than a page reads. Counts what was read, not what the text re-encodes to."""
    return reply.too_large or len(reply.text) > MAX_BODY_BYTES


class TransportError(Exception):
    """The request did not complete. `timed_out` says which way; `kind` is the exception's class and
    never its text, which can carry the address."""

    def __init__(self, timed_out: bool, kind: str):
        super().__init__(kind)
        self.timed_out = timed_out
        self.kind = kind


class Transport:
    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        """The reply to a GET, whatever its status. Raises TransportError when there was none."""
        raise NotImplementedError

    def post(self, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        """The reply to a POST of `body` (text, sent as UTF-8), whatever its status. Raises TransportError when there was none."""
        raise NotImplementedError

    def patch(self, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        """The same for a PATCH."""
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None     # the 3xx is raised as an HTTPError and returned as a reply


class UrllibTransport(Transport):
    def __init__(self, handlers=()):
        # `handlers` is for a test that stands in for the network; the real service gives none.
        self._opener = urllib.request.build_opener(_NoRedirect, *handlers)

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        return self._send("GET", url, headers, None, timeout)

    def post(self, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        return self._send("POST", url, headers, body, timeout)

    def patch(self, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        return self._send("PATCH", url, headers, body, timeout)

    def _send(self, method: str, url: str, headers: Mapping[str, str], body, timeout: float) -> Reply:
        if not url.lower().startswith(("http://", "https://")):
            raise TransportError(False, "UnsupportedScheme")     # urllib would open file: and ftp: too
        try:
            data = body.encode("utf-8") if body is not None else None
            request = urllib.request.Request(url, data=data, headers=dict(headers), method=method)
            try:
                with self._opener.open(request, timeout=timeout) as response:
                    return self._reply(response.status, response)
            except urllib.error.HTTPError as error:
                with error:
                    return self._reply(error.code, error)
        except TransportError:
            raise
        except socket.timeout:
            raise TransportError(True, "timeout") from None
        except urllib.error.URLError as error:
            timed_out = isinstance(error.reason, socket.timeout)
            raise TransportError(timed_out, type(error.reason).__name__) from None
        except (OSError, http.client.HTTPException, ValueError) as error:     # ValueError: a key or host that cannot be sent
            raise TransportError(False, type(error).__name__) from None

    @staticmethod
    def _reply(status: int, body) -> Reply:
        raw = body.read(MAX_BODY_BYTES + 1)
        return Reply(status, raw.decode("utf-8", "replace"), dict(body.headers.items()), too_large=len(raw) > MAX_BODY_BYTES)
