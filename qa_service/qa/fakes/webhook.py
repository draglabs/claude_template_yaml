"""A webhook that answers as told and records every call. Opens nothing."""
from __future__ import annotations

import threading
from typing import List, Tuple

from ..answer import Answer
from ..webhook import Ask, Webhook


class FakeWebhook(Webhook):
    def __init__(self):
        self.answer: Answer = Answer(value=True)
        self.asks: List[Tuple[Ask, float]] = []
        self._lock = threading.Lock()

    def ask(self, ask, now):
        with self._lock:
            self.asks.append((ask, now))
        return self.answer
