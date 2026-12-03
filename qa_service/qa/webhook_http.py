"""The real webhook: one POST of the signed body to the project's `harness_webhook`, with a short timeout.

It never follows a redirect (the transport does not) and says what went wrong in one sentence that carries
no response body, no address and no secret.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Sequence

from . import redact
from .answer import Answer
from .transport import Transport, TransportError
from .webhook import SIGNATURE_HEADER, TIMESTAMP_HEADER, Ask, Webhook, body_of, signature


class HttpWebhook(Webhook):
    def __init__(self, url: str, secret: str, transport: Transport, timeout_s: float, secrets: Sequence[str]):
        """`secrets` is every secret of the project: none of them is left in a sentence this side makes."""
        self._url, self._secret, self._transport, self._timeout_s = url, secret, transport, timeout_s
        self._secrets = tuple(secrets)

    def ask(self, ask: Ask, now: float) -> Answer[bool]:
        answer = self._ask(ask, now)
        return replace(answer, problem=redact.redact(answer.problem, self._secrets)) if answer.problem else answer

    def _ask(self, ask: Ask, now: float) -> Answer[bool]:
        body, stamp = body_of(ask), "%d" % now
        headers = {"Content-Type": "application/json", TIMESTAMP_HEADER: stamp, SIGNATURE_HEADER: signature(self._secret, stamp, body)}
        try:
            reply = self._transport.post(self._url, headers, body, self._timeout_s)
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="The harness webhook did not answer in time.")
            return Answer(problem="The harness webhook could not be reached (%s)." % error.kind)
        if 300 <= reply.status < 400:
            return Answer(problem="The harness webhook answered with a redirect (HTTP %d), which is not followed." % reply.status, status=reply.status)
        if reply.status in (401, 403):
            return Answer(problem="The harness webhook refused the call (HTTP %d)." % reply.status, status=reply.status)
        if reply.status >= 400 or reply.status < 200:
            return Answer(problem="The harness webhook answered HTTP %d." % reply.status, status=reply.status)
        return Answer(value=True, status=reply.status)
