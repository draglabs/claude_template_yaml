"""A model that answers as a test tells it and records every request. Opens nothing and imports no SDK.

It streams its `chunks` one piece at a time, then ends with `ending` and `usage`: so it can answer, be cut, refuse after some text,
fail in any of the ways model.ENDINGS names, and report token counts. `before_each` is called before each piece (a test moves its
clock there, to be slow, or raises). `closed` counts the streams that were closed before their end.
"""
from __future__ import annotations

import threading
from typing import Callable, List, Optional

from .. import model as m
from ..answer import Answer


class FakeModel(m.Model):
    def __init__(self):
        self.chunks: List[str] = ["An answer, ", "in **two** pieces."]
        self.ending: str = m.ENDED
        self.usage = m.Usage(input_tokens=120, output_tokens=30, cache_read=0, cache_write=100)
        self.before_each: Optional[Callable[[int], None]] = None
        self.requests: List[m.Request] = []
        self.limits: List[float] = []
        self.key_answer: Answer = Answer(value=True)
        self.key_tries = 0
        self.closed = 0
        self.finished = 0
        self._lock = threading.Lock()

    def stream(self, request, limit_s):
        with self._lock:
            self.requests.append(request)
            self.limits.append(limit_s)
        done = False
        try:
            for index, words in enumerate(self.chunks):
                if self.before_each:
                    self.before_each(index)
                yield m.text(words)
            if self.before_each:
                self.before_each(len(self.chunks))
            done = True
            yield m.end(self.ending, self.usage)
            with self._lock:
                self.finished += 1
        finally:
            if not done:
                with self._lock:
                    self.closed += 1

    def try_key(self):
        with self._lock:
            self.key_tries += 1
        return self.key_answer
