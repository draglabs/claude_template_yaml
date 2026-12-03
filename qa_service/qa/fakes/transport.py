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
