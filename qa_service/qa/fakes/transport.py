"""A transport that answers from a table and records what was asked. Opens nothing."""
from __future__ import annotations

import threading
from typing import Dict, List, Mapping, Tuple, Union

from ..transport import Reply, Transport, TransportError

Canned = Union[Reply, TransportError]


class FakeTransport(Transport):
    def __init__(self):
        self.replies: Dict[str, Canned] = {}
        self.calls: List[Tuple[str, Dict[str, str], float]] = []
        self.write_replies: Dict[Tuple[str, str], Canned] = {}        # (method, url) -> its reply
        self.writes: List[Tuple[str, str, Dict[str, str], str, float]] = []     # method, url, headers, body, timeout
        self._lock = threading.Lock()

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        with self._lock:
            self.calls.append((url, dict(headers), timeout))
        canned = self.replies.get(url)
        if canned is None:
            return Reply(404, "")
        if isinstance(canned, TransportError):
            raise canned
        return canned

    def _write(self, method: str, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        with self._lock:
            self.writes.append((method, url, dict(headers), body, timeout))
        canned = self.write_replies.get((method, url))
        if canned is None:
            return Reply(404, "")
        if isinstance(canned, TransportError):
            raise canned
        return canned

    def post(self, url, headers, body, timeout):
        return self._write("POST", url, headers, body, timeout)

    def patch(self, url, headers, body, timeout):
        return self._write("PATCH", url, headers, body, timeout)
