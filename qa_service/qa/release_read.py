"""What the git host says about one tab, read when the Release Manager is opened and while a release is in flight.

`read` asks the git host (read-only token) for the head of main, the tags, whether the commit dev runs is on main, how far dev is behind main
and how many commits it has beyond the last release. A read that fails is a sentence and a None: the page says it is not known.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from . import releases
from .githost import GitHost, Tag
from .releases import MAIN, Release
from .wellformed import as_kept


@dataclass(frozen=True)
class Facts:
    dev: str                              # the commit dev ran when these were read: what they are about
    head: Optional[str]
    on_main: Optional[bool]
    tags: Optional[Tuple[Tag, ...]]
    behind: Optional[int]                 # commits main has that dev lacks
    since: Optional[int]                  # commits dev has beyond the last release
    problems: Tuple[str, ...] = ()
    capped: bool = False                  # a count may be short: the host cut a comparison short

    def last(self, form: str) -> Optional[Tag]:
        """The tag of the highest release of this form."""
        best, found = None, None
        for tag in self.tags or ():
            version = releases.version_of(form, tag.name)
            if version is not None and (best is None or version > best):
                best, found = version, tag
        return found

    def to_json(self) -> str:
        data = dict(self.__dict__)
        data["tags"] = None if self.tags is None else [[t.name, t.commit, t.protected] for t in self.tags]
        data["problems"] = list(self.problems)
        return json.dumps(data)

    @classmethod
    def from_json(cls, text: Any) -> Optional["Facts"]:
        try:
            data = as_kept(text)
            tags = None if data["tags"] is None else tuple(Tag(n, c, p) for n, c, p in data["tags"])
            made = cls(dev=data["dev"], head=data["head"], on_main=data["on_main"], tags=tags, behind=data["behind"],
                       since=data["since"], problems=tuple(data["problems"]), capped=data["capped"])
            if not isinstance(made.dev, str) or not all(isinstance(p, str) for p in made.problems):
                return None
            return made
        except (ValueError, RecursionError, TypeError, KeyError):
            return None


def read(host: GitHost, release: Release, dev_commit: Optional[str]) -> Facts:
    repo, problems = release.repo, []

    def take(answer, what):
        if not answer.ok:
            problems.append(answer.problem)
        return answer.value if answer.ok else None

    head = take(host.branch_head(repo, MAIN), "head")
    tags = take(host.tags(repo), "tags")
    on_main = take(host.on_branch(repo, dev_commit, MAIN), "on main") if dev_commit else None
    behind = since = None
    capped = False
    if dev_commit and head is not None:
        if head == dev_commit:
            behind = 0
        else:
            counted = host.commits_ahead(repo, dev_commit, head)
            behind = counted.value.count if counted.ok else None
            capped = capped or (counted.ok and counted.value.capped)
            if not counted.ok:
                problems.append(counted.problem)
    facts = Facts(dev_commit or "", head, on_main, tuple(tags) if tags is not None else None, behind, None, (), False)
    last = facts.last(release.tag_form)
    if dev_commit and last is not None:
        if last.commit == dev_commit:
            since = 0
        else:
            counted = host.commits_ahead(repo, last.commit, dev_commit)
            since = counted.value.count if counted.ok else None
            capped = capped or (counted.ok and counted.value.capped)
            if not counted.ok:
                problems.append(counted.problem)
    return Facts(facts.dev, head, on_main, facts.tags, behind, since, tuple(problems), capped)
