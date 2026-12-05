"""The try harness's stand-in model: the fake model of the tests (qa/fakes/model.py), which also fails as the real side does on text it
cannot encode. The Anthropic SDK raises UnicodeEncodeError while it builds the request, before anything is sent, when the conversation
holds a lone surrogate (half of a pair); the real side (qa/model_http.py) then ends the answer as FAILED. So does this one, with
`sdk_encoding` on (the default); off, the half is "sent" and the fake answers as it is told. No call is made to anyone."""
from __future__ import annotations

import dataclasses
import logging

from qa import model as m
from qa.fakes.model import FakeModel

log = logging.getLogger("qa")


def _texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, one in value.items():
            yield from _texts(key)
            yield from _texts(one)
    elif isinstance(value, (list, tuple)):
        for one in value:
            yield from _texts(one)


class TryModel(FakeModel):
    def __init__(self):
        super().__init__()
        self.sdk_encoding = True
        self.refused_encoding = 0          # how many answers ended before sending, as the SDK would

    def stream(self, request, limit_s):
        if self.sdk_encoding:
            try:
                for one in _texts(dataclasses.astuple(request)):
                    one.encode("utf-8")
            except UnicodeEncodeError as error:
                self.refused_encoding += 1
                log.warning("chat: the model's call ended as %s (%s)", m.FAILED, type(error).__name__)
                yield m.end(m.FAILED)
                return
        yield from super().stream(request, limit_s)
