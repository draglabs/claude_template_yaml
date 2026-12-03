"""The git host: one repo, read with its read-only token. It reads and writes nothing else.

Named for what it asks, not for a host, so another host can sit behind it. The real side is githost_http.py.
"""
from __future__ import annotations

from dataclasses import dataclass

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
