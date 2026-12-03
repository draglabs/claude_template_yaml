"""The real app site: a STAND-IN that W-B4 replaces with one status address per app and environment.

It reads the two addresses a registration names, with the app token, and composes the status from them.
"""
from __future__ import annotations

from typing import Sequence

from .answer import Answer, Deadline
from .appsite import AppSite, Status, parse_flags, parse_version
from .registry import Repo
from .transport import MAX_BODY_BYTES, Transport, TransportError


class HttpAppSite(AppSite):
    def __init__(self, repos: Sequence[Repo], app_token: str, transport: Transport, deadline: Deadline, timeout_s: float):
        self._repos = {repo.name: repo for repo in repos}
        self._token, self._transport, self._deadline, self._timeout_s = app_token, transport, deadline, timeout_s

    def _read(self, app: str, url: str, what: str, parse) -> Answer:
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s of %s was not asked: the page's budget of %s was spent" % (what, app, self._deadline.spent_text))
        try:
            reply = self._transport.get(url, {"Authorization": "Bearer " + self._token, "Accept": "application/json"},
                                        min(self._timeout_s, left))
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="%s of %s did not answer in time" % (what, app))
            return Answer(problem="%s of %s could not be reached (%s)" % (what, app, error.kind))
        if reply.status in (401, 403):
            return Answer(problem="%s of %s refused the app token (HTTP %d)" % (what, app, reply.status), status=reply.status)
        if reply.status >= 300:
            return Answer(problem="%s of %s answered HTTP %d" % (what, app, reply.status), status=reply.status)
        if len(reply.text.encode("utf-8", "ignore")) > MAX_BODY_BYTES:
            return Answer(problem="%s of %s is larger than this page reads" % (what, app))
        parsed = parse(reply.text)
        if not parsed.ok:
            return Answer(problem="%s of %s: %s" % (what, app, parsed.problem))
        return parsed

    def status(self, app: str, environment: str) -> Answer[Status]:
        repo = self._repos.get(app)
        if repo is None or environment != "dev":
            return Answer(problem="there is no %s status of %s" % (environment, app))
        commit = self._read(app, repo.version_url, "the deployed commit", parse_version)
        if not commit.ok:
            return Answer(problem=commit.problem, status=commit.status)
        flags = self._read(app, repo.flags_url, "the flags", parse_flags)
        if not flags.ok:
            return Answer(problem=flags.problem, status=flags.status)
        return Answer(value=Status(app=app, environment=environment, commit=commit.value, flags=flags.value))
