"""The real git host, for GitLab: the compare read, with the repo's read-only token in a PRIVATE-TOKEN header.

`GET <api root>/projects/<project path, quoted>/repository/compare?from=<base>&to=<head>`; the commits listed
are counted. GitLab lists every commit for an authenticated read and sets `compare_timeout` when the diff part
timed out; this side calls that count capped, to be safe. The answer carries the diffs too, so a wide compare
can be larger than a page reads: that is said, not parsed.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

from . import redact
from .answer import Answer, Deadline
from .hostlink import DIFF_SUFFIX, own_link, plain_link
from .githost import Ahead, CLOSED, GitHost, MERGED, OPEN, Pipeline, PullRequest, Tag, TagRead
from .registry import Repo
from .transport import Transport, TransportError, over_cap
from .wellformed import usable_id, well_formed

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# A transport failure of these kinds happened before any byte of the request was written: the host never saw it.
NOT_SENT = ("gaierror", "ConnectionRefusedError")
PER_PAGE = 100
# Tags are read page by page to the end. A list still going after this many full pages is not known, never taken as the whole.
TAG_PAGES_MAX = 20
PIPELINES_READ = 20
# Pull requests are read newest first, PER_PAGE at a time, and never more than this many pages: the newest 500 at most. The
# ones beyond are not read and are not drawn; a ticket whose pull request is older than that shows none.
PULL_PAGES_MAX = 5
# A title or a branch name is cut at this many characters after it is redacted.
PULL_TEXT_MAX = 200
# GitLab's states; `locked` is a merge request being merged and reads as open.
_PULL_STATES = {"opened": OPEN, "locked": OPEN, "merged": MERGED, "closed": CLOSED}
WORDS_MAX = 300


def _pull_usable(entry: Any) -> bool:
    """Whether a merge request row's number and branch may be used as sent: the number (GitLab's `iid`, a JSON number) a whole number
    from 0, not a boolean and not text ("7" is not 7); the branch passes wellformed.usable_id. A row that is not an object is _pull_of's
    to refuse."""
    if not isinstance(entry, dict):
        return True
    number = entry.get("iid")
    return isinstance(number, int) and not isinstance(number, bool) and number >= 0 and usable_id(entry.get("source_branch"))


class HttpGitHost(GitHost):
    def __init__(self, api_url: str, repos: Sequence[Repo], tokens: Mapping[str, str], transport: Transport,
                 deadline: Deadline, timeout_s: float, secrets: Sequence[str]):
        """`secrets` is every secret of the project: none of them is left in what the host said."""
        self._secrets = tuple(secrets)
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
            data = well_formed(json.loads(reply.text))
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
            data = well_formed(json.loads(reply.text))
        except (ValueError, RecursionError):
            return Answer(problem="%s: the git host's answer was not JSON" % what)
        if not isinstance(data, dict):
            return Answer(problem="%s: the git host's answer was not a project" % what)
        named, number = data.get("path_with_namespace"), data.get("id")
        if not ((isinstance(named, str) and named.lower() == found.git_project.lower())
                or (isinstance(number, int) and not isinstance(number, bool) and str(number) == found.git_project)):
            return Answer(problem="%s: the git host answered with another project than the one registered" % what, status=200)
        return Answer(value=True)

    def _json(self, repo: str, what: str, path: str, query: str = "", usable: Optional[Callable[[Any], bool]] = None) -> Answer[Any]:
        """One GET of `<project>/<path>` with the repo's read-only token; the parsed JSON made well-formed, or the one sentence.

        `usable`: the answer is rows, and a row it refuses, as the host sent it, is left out; `dropped` holds one entry per row left
        out, so a caller that pages still counts the whole page."""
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
            data = json.loads(reply.text)
            dropped: Tuple[Tuple[str, str], ...] = ()
            if usable is not None and isinstance(data, list):
                dropped = tuple(("", "") for one in data if not usable(one))
                data = [one for one in data if usable(one)]
            return Answer(value=well_formed(data), dropped=dropped)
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
            found.append(Pipeline(one["id"], one["sha"], one["status"], own_link(one.get("web_url"), self._api)))
        return Answer(value=tuple(found))

    def _pull_of(self, repo: str, entry: Any, secrets: Sequence[str]) -> Optional[PullRequest]:
        """One merge request row as a PullRequest, with the host's words redacted first and then cut, and a branch they changed marked;
        None when the row is not whole. Never raises on what a host sent."""
        if not isinstance(entry, dict):
            return None
        number, raw_state = entry.get("iid"), entry.get("state")
        branch, title, web = entry.get("source_branch"), entry.get("title", ""), entry.get("web_url")
        if (not isinstance(number, int) or isinstance(number, bool) or not isinstance(raw_state, str) or raw_state not in _PULL_STATES
                or not isinstance(branch, str) or not isinstance(title, str) or not isinstance(web, str)):
            return None
        short = redact.shorten(branch, secrets, PULL_TEXT_MAX)
        # The diff is the page's address plus /diffs. An address a secret was in (redaction changes it) is not kept.
        page = plain_link(web, self._api) if redact.redact(web, secrets) == web else ""
        diff = page + DIFF_SUFFIX if page and not page.endswith("/") else ""
        return PullRequest(repo, number, _PULL_STATES[raw_state], short, redact.shorten(title, secrets, PULL_TEXT_MAX), diff, short != branch)

    def pull_requests(self, repo: str) -> Answer[Tuple[PullRequest, ...]]:
        what = "reading the pull requests of %s" % repo
        secrets = list(self._tokens.values()) + list(self._secrets)
        found = []
        for page in range(1, PULL_PAGES_MAX + 1):
            got = self._json(repo, what, "merge_requests", "state=all&order_by=updated_at&sort=desc&per_page=%d&page=%d" % (PER_PAGE, page),
                             usable=_pull_usable)
            if got.problem:
                return Answer(problem=got.problem, status=got.status)
            if not isinstance(got.value, list):
                return Answer(problem="%s: the git host's answer was not a list" % what)
            for entry in got.value:
                one = self._pull_of(repo, entry, secrets)
                if one is None:
                    return Answer(problem="%s: a pull request in the git host's answer was not whole" % what)
                found.append(one)
            if len(got.value) + len(got.dropped) < PER_PAGE:
                break
        return Answer(value=tuple(found))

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
        secrets = [token] + list(self._tokens.values()) + list(self._secrets)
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
                data = well_formed(json.loads(reply.text))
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
            data = well_formed(json.loads(text))
            said = data.get("message") or data.get("error") if isinstance(data, dict) else None
            said = said if isinstance(said, str) else json.dumps(said) if said else ""
        except (ValueError, RecursionError):
            said = ""
        return redact.shorten(said, secrets, WORDS_MAX) or "it gave no reason"
