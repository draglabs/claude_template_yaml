"""The real app site: one GET of an app's status address, with the app token in a header.

A status address is registered per app and environment (`dev_status_url`, `prod_status_url`). The answer is
checked against the fixed shape; an answer for another app or environment is a fault, not a status.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional, Sequence

from . import redact
from .answer import Answer, Deadline
from .appsite import DEV, PRODUCTION, AppSite, Status, parse_status
from .registry import Repo
from .transport import Transport, TransportError, over_cap


class HttpAppSite(AppSite):
    def __init__(self, repos: Sequence[Repo], app_token: str, transport: Transport, deadline: Deadline, timeout_s: float,
                 secrets: Sequence[str]):
        """`secrets` is every secret of the project: an app's answer is checked and quoted, and none of them is left in what is said."""
        self._secrets = tuple(secrets)
        self._repos = {repo.name: repo for repo in repos}
        self._token, self._transport, self._deadline, self._timeout_s = app_token, transport, deadline, timeout_s

    def _address(self, app: str, environment: str) -> Optional[str]:
        repo = self._repos.get(app)
        if repo is None:
            return None
        return {DEV: repo.dev_status_url, PRODUCTION: repo.prod_status_url}.get(environment)

    def status(self, app: str, environment: str) -> Answer[Status]:
        answer = self._status(app, environment)
        return replace(answer, problem=redact.redact(answer.problem, self._secrets)) if answer.problem else answer

    def _status(self, app: str, environment: str) -> Answer[Status]:
        url = self._address(app, environment)
        what = "the %s status of %s" % (environment, app)
        if url is None:
            return Answer(problem="%s was not asked: no status address is registered for it" % what)
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s was not asked: the budget of %s was spent" % (what, self._deadline.spent_text))
        try:
            reply = self._transport.get(url, {"Authorization": "Bearer " + self._token, "Accept": "application/json"},
                                        min(self._timeout_s, left))
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="%s did not answer in time" % what)
            return Answer(problem="%s could not be reached (%s)" % (what, error.kind))
        if reply.status in (401, 403):
            return Answer(problem="%s refused the app token (HTTP %d)" % (what, reply.status), status=reply.status)
        if reply.status >= 300:
            return Answer(problem="%s answered HTTP %d" % (what, reply.status), status=reply.status)
        if over_cap(reply):
            return Answer(problem="%s is larger than this service reads" % what)
        parsed = parse_status(reply.text, app, environment, secrets=self._secrets)
        if not parsed.ok:
            return Answer(problem="%s: %s" % (what, parsed.problem), status=reply.status)    # it answered; the shape was wrong
        return parsed
