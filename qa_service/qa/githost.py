"""The git host: one repo, read with its read-only token; and one write, creating a tag, with the token its caller gives.

Named for what it asks, not for a host, so another host can sit behind it. The real side is githost_http.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from .answer import Answer


@dataclass(frozen=True)
class Ahead:
    count: int
    capped: bool = False     # the host said its own comparison was cut short: the count may be short


class GitHost:
    def commits_ahead(self, repo: str, base: str, head: str) -> Answer[Ahead]:
        """How many commits `head` has that `base` does not. `repo` is the registration's name for it."""
        raise NotImplementedError

    def reads_repo(self, repo: str) -> Answer[bool]:
        """Whether the repo's token reads that repo: one cheap read of the project itself. Used to try a new token."""
        raise NotImplementedError

    # What the Release Manager asks. Every read uses the repo's read-only token; create_tag is the one write and is
    # given the release token by its caller, so no read can reach one.
    def branch_head(self, repo: str, branch: str) -> Answer[str]:
        """The full commit at the head of a branch."""
        raise NotImplementedError

    def on_branch(self, repo: str, commit: str, branch: str) -> Answer[bool]:
        """Whether the commit is reachable from the branch, as the host's own list of branches that contain it says."""
        raise NotImplementedError

    def tags(self, repo: str) -> Answer[Tuple[Tag, ...]]:
        """Every tag of the repo, or a problem: never part of the list."""
        raise NotImplementedError

    def tag(self, repo: str, name: str) -> Answer[TagRead]:
        """One tag by name; a tag the host does not have is a good answer with `tag` None."""
        raise NotImplementedError

    def pipelines(self, repo: str, ref: str) -> Answer[Tuple[Pipeline, ...]]:
        """The pipelines of a ref (a tag name), newest first."""
        raise NotImplementedError

    def pull_requests(self, repo: str) -> Answer[Tuple["PullRequest", ...]]:
        """The repo's newest pull requests, every state, read page by page up to a bound (the real side says it). Each one
        carries its diff address, shaped by the host and kept only when it is https on the host's own address. A repo that is not
        registered is not asked."""
        raise NotImplementedError

    def create_tag(self, repo: str, name: str, commit: str, message: str, token: str) -> Answer[Tag]:
        """Creates an annotated tag `name` at the full `commit` with `message`, using `token` (the release token).
        A refusal by the host is a problem with its status; no usable answer is `unknown`: the tag may exist."""
        raise NotImplementedError


@dataclass(frozen=True)
class Tag:
    name: str
    commit: str                          # the commit the tag points at (the commit, not the tag object)
    protected: Optional[bool] = None     # the host's own word, when it gives one


@dataclass(frozen=True)
class TagRead:
    tag: Optional[Tag]                   # None: the host says there is no such tag


@dataclass(frozen=True)
class Pipeline:
    id: int
    sha: str
    status: str
    url: str


OPEN, MERGED, CLOSED = "open", "merged", "closed"


@dataclass(frozen=True)
class PullRequest:
    repo: str            # the registration's name for the repo it is in
    number: int
    state: str           # open, merged or closed
    branch: str          # its source branch
    title: str
    diff_url: str        # where its diff is read; "" when the host gave no address on its own origin
    branch_cut: bool = False     # redaction or the cut changed `branch`: it is never equal to anything, only a prefix of it counts
