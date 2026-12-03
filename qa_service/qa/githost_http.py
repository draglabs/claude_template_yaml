"""The real git host, for GitLab: the compare read, with the repo's read-only token in a PRIVATE-TOKEN header.

`GET <api root>/projects/<project path, quoted>/repository/compare?from=<base>&to=<head>`; the commits listed
are counted. GitLab lists every commit for an authenticated read and sets `compare_timeout` when the diff part
timed out; this side calls that count capped, to be safe. The answer carries the diffs too, so a wide compare
can be larger than a page reads: that is said, not parsed.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote, urlsplit

from .answer import Answer, Deadline
from .githost import Ahead, GitHost, Pipeline, Tag, TagRead
from .registry import Repo
from .transport import Transport, TransportError, over_cap

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# A transport failure of these kinds happened before any byte of the request was written: the host never saw it.
NOT_SENT = ("gaierror", "ConnectionRefusedError")
PER_PAGE = 100
# Tags are read page by page to the end. A list still going after this many full pages is not known, never taken as the whole.
TAG_PAGES_MAX = 20
PIPELINES_READ = 20
WORDS_MAX = 300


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

    def _json(self, repo: str, what: str, path: str, query: str = "") -> Answer[Any]:
        """One GET of `<project>/<path>` with the repo's read-only token; the parsed JSON, or the one sentence."""
        found = self._repos.get(repo)
        if found is None or repo not in self._tokens:
            return Answer(problem="%s was not asked: it needs a registered repo with a token" % what)
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s was not asked: the budget of %s was spent" % (what, self._deadline.spent_text))
        url = "%s/projects/%s/%s%s" % (self._api, quote(found.git_project, safe=""), path, "?" + query if query else "")
        try:
            reply = self._transport.get(url, {"PRIVATE-TOKEN": self._tokens[repo], "Accept": "application/json"}, min(self._timeout_s, left))
        except TransportError as error:
            if error.timed_out:
                return Answer(problem="%s: the git host did not answer in time" % what)
            return Answer(problem="%s: the git host could not be reached (%s)" % (what, error.kind))
        if reply.status in (401, 403):
            return Answer(problem="%s: the git host refused the read-only token (HTTP %d)" % (what, reply.status), status=reply.status)
        if reply.status == 404:
            return Answer(problem="%s: the git host has no such thing (HTTP 404)" % what, status=404)
        if reply.status >= 300:
            return Answer(problem="%s: the git host answered HTTP %d" % (what, reply.status), status=reply.status)
        if over_cap(reply):
            return Answer(problem="%s: the answer is larger than this service reads" % what)
        try:
            return Answer(value=json.loads(reply.text))
        except (ValueError, RecursionError):
            return Answer(problem="%s: the git host's answer was not JSON" % what)

    def branch_head(self, repo: str, branch: str) -> Answer[str]:
        what = "reading the head of %s in %s" % (branch, repo)
        got = self._json(repo, what, "repository/branches/" + quote(branch, safe=""))
        if not got.ok:
            return Answer(problem=got.problem, status=got.status)
        commit = got.value.get("commit") if isinstance(got.value, dict) else None
        sha = commit.get("id") if isinstance(commit, dict) else None
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            return Answer(problem="%s: the git host's answer did not carry a full commit" % what)
        return Answer(value=sha)

    def on_branch(self, repo: str, commit: str, branch: str) -> Answer[bool]:
        """Asks the host which branches contain the commit (`type=branch`, so tags do not crowd the page). `branch` is
        among them or it is not; a full page without it is not known, because the branch may be on the next page."""
        what = "reading which branches of %s hold a commit" % repo
        if not _SHA.fullmatch(commit):
            return Answer(problem="%s was not asked: it needs a full commit" % what)
        got = self._json(repo, what, "repository/commits/%s/refs" % commit, "type=branch&per_page=%d" % PER_PAGE)
        if not got.ok:
            return Answer(problem=got.problem, status=got.status)
        if not isinstance(got.value, list):
            return Answer(problem="%s: the git host's answer was not a list" % what)
        names = [one.get("name") for one in got.value if isinstance(one, dict)]
        if branch in names:
            return Answer(value=True)
        if len(got.value) >= PER_PAGE:
            return Answer(problem="%s: %d branches hold it and %s is not among the first page, so it is not known" % (what, PER_PAGE, branch))
        return Answer(value=False)

    @staticmethod
    def _tag_of(entry: Any) -> Optional[Tag]:
        commit = entry.get("commit") if isinstance(entry, dict) else None
        sha = commit.get("id") if isinstance(commit, dict) else None
        if not isinstance(entry.get("name") if isinstance(entry, dict) else None, str) or not isinstance(sha, str) or not _SHA.fullmatch(sha):
            return None
        protected = entry.get("protected")
        return Tag(entry["name"], sha, protected if isinstance(protected, bool) else None)

    def tags(self, repo: str) -> Answer[Tuple[Tag, ...]]:
        what = "reading the tags of %s" % repo
        found = []
        for page in range(1, TAG_PAGES_MAX + 1):
            got = self._json(repo, what, "repository/tags", "per_page=%d&page=%d" % (PER_PAGE, page))
            if not got.ok:
                return Answer(problem=got.problem, status=got.status)
            if not isinstance(got.value, list):
                return Answer(problem="%s: the git host's answer was not a list" % what)
            for entry in got.value:
                tag = self._tag_of(entry)
                if tag is None:
                    return Answer(problem="%s: a tag in the git host's answer had no name or no full commit" % what)
                found.append(tag)
            if len(got.value) < PER_PAGE:
                return Answer(value=tuple(found))
        return Answer(problem="%s: the list was still going after %d pages, so the tags are not known" % (what, TAG_PAGES_MAX))

    def tag(self, repo: str, name: str) -> Answer[TagRead]:
        what = "reading the tag %s of %s" % (name, repo)
        got = self._json(repo, what, "repository/tags/" + quote(name, safe=""))
        if got.status == 404:
            return Answer(value=TagRead(None))
        if not got.ok:
            return Answer(problem=got.problem, status=got.status)
        tag = self._tag_of(got.value)
        if tag is None or tag.name != name:
            return Answer(problem="%s: the git host's answer was not that tag" % what)
        return Answer(value=TagRead(tag))

    def pipelines(self, repo: str, ref: str) -> Answer[Tuple[Pipeline, ...]]:
        what = "reading the pipelines of %s in %s" % (ref, repo)
        got = self._json(repo, what, "pipelines", "ref=%s&order_by=id&sort=desc&per_page=%d" % (quote(ref, safe=""), PIPELINES_READ))
        if not got.ok:
            return Answer(problem=got.problem, status=got.status)
        if not isinstance(got.value, list):
            return Answer(problem="%s: the git host's answer was not a list" % what)
        found = []
        for one in got.value:
            if not (isinstance(one, dict) and isinstance(one.get("id"), int) and isinstance(one.get("sha"), str)
                    and isinstance(one.get("status"), str)):
                return Answer(problem="%s: a pipeline in the git host's answer was not whole" % what)
            found.append(Pipeline(one["id"], one["sha"], one["status"], self._own_link(one.get("web_url"))))
        return Answer(value=tuple(found))

    def _own_link(self, url: Any) -> str:
        """A link the host supplied, kept only when it is https on the origin of the API address: anything else is not shown."""
        try:
            mine, theirs = urlsplit(self._api), urlsplit(url) if isinstance(url, str) else None
            if theirs is not None and theirs.scheme == "https" and (theirs.scheme, theirs.netloc.lower()) == (mine.scheme, mine.netloc.lower()) \
                    and not any(c.isspace() or ord(c) < 32 for c in url):
                return url
        except ValueError:
            pass
        return ""

    def create_tag(self, repo: str, name: str, commit: str, message: str, token: str) -> Answer[Tag]:
        """The one write. POST <project>/repository/tags with tag_name, ref and message (a message makes the tag annotated),
        with `token`, the release token its caller gives. Nothing here reads, and no read reaches this token."""
        what = "creating the tag %s in %s" % (name, repo)
        found = self._repos.get(repo)
        if found is None or not token or not name or not message or not _SHA.fullmatch(commit):
            return Answer(problem="%s was not asked: it needs a registered repo, a token, a name, a message and a full commit" % what)
        if token in self._tokens.values():
            return Answer(problem="%s was not asked: it was handed a read-only token, and a read-only token never makes a tag" % what)
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem="%s was not asked: the budget of %s was spent" % (what, self._deadline.spent_text))
        url = "%s/projects/%s/repository/tags" % (self._api, quote(found.git_project, safe=""))
        headers = {"PRIVATE-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
        secrets = [token] + list(self._tokens.values())
        try:
            reply = self._transport.post(url, headers, json.dumps({"tag_name": name, "ref": commit, "message": message}),
                                         min(self._timeout_s, left))
        except TransportError as error:
            if not error.timed_out and error.kind in NOT_SENT:
                return Answer(problem="%s: the git host could not be reached (%s); nothing was sent" % (what, error.kind))
            how = "did not answer in time" if error.timed_out else "could not be reached (%s)" % error.kind
            return Answer(problem="%s: the git host %s, so it is not known whether the tag was made" % (what, how), unknown=True)
        status = reply.status
        if 200 <= status < 300:
            try:
                data = json.loads(reply.text)
            except (ValueError, RecursionError):
                data = None
            made = self._tag_of(data)
            if made is not None and made.name == name and made.commit == commit:
                return Answer(value=made, status=status)
            return Answer(problem="%s: the git host answered HTTP %d with something that is not that tag, so it is not known whether it was made"
                          % (what, status), status=status, unknown=True)
        if status == 408 or status >= 300 and status < 400 or status >= 500:
            return Answer(problem="%s: the git host answered HTTP %d, so it is not known whether the tag was made" % (what, status),
                          status=status, unknown=True)
        return Answer(problem="%s was refused by the git host (HTTP %d): %s" % (what, status, self._words(reply.text, secrets)), status=status)

    @staticmethod
    def _words(text: str, secrets: Sequence[str]) -> str:
        """What the host said, in a short sentence with every token taken out."""
        try:
            data = json.loads(text)
            said = data.get("message") or data.get("error") if isinstance(data, dict) else None
            said = said if isinstance(said, str) else json.dumps(said) if said else ""
        except (ValueError, RecursionError):
            said = ""
        for secret in secrets:
            if secret:
                said = said.replace(secret, "[token]")      # before the cut, so a token is never left half there
        return " ".join(said.split())[:WORDS_MAX] or "it gave no reason"
