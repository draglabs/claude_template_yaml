"""The real git host, for GitLab: the compare read, with the repo's read-only token in a PRIVATE-TOKEN header.

`GET <api root>/projects/<project path, quoted>/repository/compare?from=<base>&to=<head>`; the commits listed
are counted. GitLab lists every commit for an authenticated read and sets `compare_timeout` when the diff part
timed out; this side calls that count capped, to be safe. The answer carries the diffs too, so a wide compare
can be larger than a page reads: that is said, not parsed.
"""
from __future__ import annotations

import json
import re
from typing import Mapping, Sequence
from urllib.parse import quote

from .answer import Answer, Deadline
from .githost import Ahead, GitHost
from .registry import Repo
from .transport import Transport, TransportError, over_cap

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class HttpGitHost(GitHost):
    def __init__(self, api_url: str, repos: Sequence[Repo], tokens: Mapping[str, str], transport: Transport,
                 deadline: Deadline, timeout_s: float):
        self._api = api_url.rstrip("/")
        self._repos = {repo.name: repo for repo in repos}
        self._tokens, self._transport, self._deadline, self._timeout_s = tokens, transport, deadline, timeout_s

    def commits_ahead(self, repo: str, base: str, head: str) -> Answer[Ahead]:
        what = "counting the commits of %s between two commits" % repo
        found = self._repos.get(repo)
        if found is None or repo not in self._tokens or not _SHA.fullmatch(base) or not _SHA.fullmatch(head):
            return Answer(problem="%s was not asked: it needs a registered repo and two full commits" % what)
        if base == head:
            return Answer(value=Ahead(0))
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s was not asked: the budget of %s was spent" % (what, self._deadline.spent_text))
        url = "%s/projects/%s/repository/compare?from=%s&to=%s" % (self._api, quote(found.git_project, safe=""), base, head)
        try:
            reply = self._transport.get(url, {"PRIVATE-TOKEN": self._tokens[repo], "Accept": "application/json"},
                                        min(self._timeout_s, left))
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="%s: the git host did not answer in time" % what)
            return Answer(problem="%s: the git host could not be reached (%s)" % (what, error.kind))
        if reply.status in (401, 403):
            return Answer(problem="%s: the git host refused the read-only token (HTTP %d)" % (what, reply.status), status=reply.status)
        if reply.status == 404:
            return Answer(problem="%s: the git host has no such commit or project (HTTP 404)" % what, status=404)
        if reply.status >= 300:
            return Answer(problem="%s: the git host answered HTTP %d" % (what, reply.status), status=reply.status)
        if over_cap(reply):
            return Answer(problem="%s: the answer is larger than this service reads, so the commits were not counted" % what)
        try:
            data = json.loads(reply.text)
        except (ValueError, RecursionError):
            return Answer(problem="%s: the git host's answer was not JSON" % what)
        commits = data.get("commits") if isinstance(data, dict) else None
        if not isinstance(commits, list):
            return Answer(problem="%s: the git host's answer did not carry a list of commits" % what)
        return Answer(value=Ahead(len(commits), data.get("compare_timeout") is True))

    def reads_repo(self, repo: str) -> Answer[bool]:
        what = "reading the project of %s" % repo
        found = self._repos.get(repo)
        if found is None or repo not in self._tokens:
            return Answer(problem="%s was not asked: it needs a registered repo with a token" % what)
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s was not asked: the budget of %s was spent" % (what, self._deadline.spent_text))
        url = "%s/projects/%s" % (self._api, quote(found.git_project, safe=""))
        try:
            reply = self._transport.get(url, {"PRIVATE-TOKEN": self._tokens[repo], "Accept": "application/json"},
                                        min(self._timeout_s, left))
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="%s: the git host did not answer in time" % what)
            return Answer(problem="%s: the git host could not be reached (%s)" % (what, error.kind))
        if reply.status in (401, 403):
            return Answer(problem="%s: the git host refused the token (HTTP %d)" % (what, reply.status), status=reply.status)
        if reply.status == 404:
            return Answer(problem="%s: there is no such project, or this token cannot see it (HTTP 404)" % what, status=404)
        if reply.status >= 300:
            return Answer(problem="%s: the git host answered HTTP %d" % (what, reply.status), status=reply.status)
        try:
            data = json.loads(reply.text)
        except (ValueError, RecursionError):
            return Answer(problem="%s: the git host's answer was not JSON" % what)
        if not isinstance(data, dict):
            return Answer(problem="%s: the git host's answer was not a project" % what)
        named, number = data.get("path_with_namespace"), data.get("id")
        if not ((isinstance(named, str) and named.lower() == found.git_project.lower())
                or (isinstance(number, int) and not isinstance(number, bool) and str(number) == found.git_project)):
            return Answer(problem="%s: the git host answered with another project than the one registered" % what, status=200)
        return Answer(value=True)
