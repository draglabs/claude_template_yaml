"""Which pull requests belong to a ticket, and what its section shows of them. Decides only: no request, no file, no clock.

A pull request belongs to a ticket when it is in a registered repo and its source branch is the branch the board holds for the
ticket (equal, exactly) or begins with the ticket's identifier and a hyphen (`MOS-66-refactor`), both as written: case-sensitive,
with no folding of case. The hyphen is what keeps `MOS-6` from `MOS-66-x`. A branch that redaction or the cut changed (the host's
side marks it) is never equal to anything: only the prefix rule may take it, and that reads its beginning, which neither changes
unless a secret stood there, and then it does not match.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .githost import CLOSED, MERGED, OPEN, PullRequest
from .hostlink import diff_link
from .waiting import how_long
from .wellformed import changed_at

STATES = (OPEN, MERGED, CLOSED)


def belongs(identifier: str, board_branch: str, source_branch: str, source_cut: bool = False) -> bool:
    """`board_branch` is the board's branch for the ticket, given only when it is exactly what the board said; `source_cut` says the
    pull request's branch is not (redaction or the cut changed it), so it never equals anything."""
    if not source_branch or not identifier:
        return False
    if board_branch and not source_cut and source_branch == board_branch:
        return True
    return source_branch.startswith(identifier + "-")


def to_json(pulls: Sequence[PullRequest]) -> str:
    return json.dumps([asdict(one) for one in pulls])


_STRINGS = ("repo", "state", "branch", "title", "diff_url")


def _one_from(data: Any) -> Optional[PullRequest]:
    if not isinstance(data, dict) or not set(_STRINGS + ("number",)) <= set(data) <= set(_STRINGS + ("number", "branch_cut")):
        return None
    number, cut = data["number"], data.get("branch_cut", False)
    if not isinstance(number, int) or isinstance(number, bool) or not isinstance(cut, bool) or not all(isinstance(data[k], str) for k in _STRINGS):
        return None
    return PullRequest(data["repo"], number, data["state"], data["branch"], data["title"], data["diff_url"], cut)


def from_json(body: Optional[str]) -> Optional[Tuple[PullRequest, ...]]:
    """What was kept; None when there is none or any of it is not what this code writes (every field's type is checked, and a text
    holding half of a character, which a version before W-H14 could keep, is not what it writes). It is then read again at the next
    open and never shown."""
    if not body:
        return None
    try:
        data = json.loads(body)
        if not isinstance(data, list) or changed_at(data) is not None:
            return None
    except (ValueError, RecursionError):
        return None
    found = tuple(_one_from(one) for one in data)
    return None if any(one is None for one in found) else found  # type: ignore[return-value]


@dataclass(frozen=True)
class Held:
    """What the store holds: each registered repo's last list as (pull requests, when read), and each ticket's board branch by its id."""
    lists: Mapping[str, Tuple[Tuple[PullRequest, ...], float]] = field(default_factory=dict)
    branches: Mapping[str, str] = field(default_factory=dict)


def for_ticket(ticket_id: str, identifier: str, held: Held, repos: Sequence[str], git_api_url: str, now: float) -> Dict[str, Any]:
    """The block under a ticket: {"links": [...], "age": "..."}. Nothing to draw is no links and no age. Only registered `repos` count, and a
    pull request is drawn only when its diff address is https on the origin of `git_api_url`."""
    branch = held.branches.get(ticket_id, "")
    links, oldest, seen = [], None, set()
    for repo in repos:
        if repo not in held.lists:
            continue
        pulls, read_at = held.lists[repo]
        for one in pulls:
            address = diff_link(one.diff_url, git_api_url)
            if (one.repo == repo and one.state in STATES and address and (repo, one.number) not in seen
                    and belongs(identifier, branch, one.branch, one.branch_cut)):
                seen.add((repo, one.number))
                links.append({"repo": repo, "number": one.number, "state": one.state, "title": one.title, "branch": one.branch,
                              "url": address})
                oldest = read_at if oldest is None else min(oldest, read_at)
    links.sort(key=lambda link: (repos.index(link["repo"]), -link["number"]))
    return {"links": links, "age": "Read %s ago." % how_long(max(0.0, now - oldest)) if links else "",
            "several": len(repos) > 1}
