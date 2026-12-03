"""Which pull requests belong to a ticket, and what its section shows of them. Decides only: no request, no file, no clock.

A pull request belongs to a ticket when it is in a registered repo and its source branch is the branch the board holds for the
ticket (equal, exactly: a git host's branch names are case-sensitive) or begins with the ticket's identifier and a hyphen
(`MOS-66-refactor`). The identifier is matched without regard to case: a branch is as often typed `mos-66-x` as `MOS-66-x`, and
no two tickets of a board differ only in the case of an identifier. The hyphen is what keeps `MOS-6` from `MOS-66-x`.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .githost import CLOSED, MERGED, OPEN, PullRequest
from .hostlink import own_link
from .waiting import how_long

STATES = (OPEN, MERGED, CLOSED)


def belongs(identifier: str, board_branch: str, source_branch: str) -> bool:
    if not source_branch or not identifier:
        return False
    if board_branch and source_branch == board_branch:
        return True
    return source_branch.lower().startswith(identifier.lower() + "-")


def to_json(pulls: Sequence[PullRequest]) -> str:
    return json.dumps([asdict(one) for one in pulls])


def from_json(body: Optional[str]) -> Optional[Tuple[PullRequest, ...]]:
    """What was kept; None when there is none or it is not a list this code reads (it is then read again, never shown)."""
    if not body:
        return None
    try:
        data = json.loads(body)
        return tuple(PullRequest(**one) for one in data) if isinstance(data, list) else None
    except (ValueError, TypeError, RecursionError):
        return None


@dataclass(frozen=True)
class Held:
    """What the store holds: each registered repo's last list as (pull requests, when read), and each ticket's board branch by its id."""
    lists: Mapping[str, Tuple[Tuple[PullRequest, ...], float]] = field(default_factory=dict)
    branches: Mapping[str, str] = field(default_factory=dict)


def for_ticket(ticket_id: str, identifier: str, held: Held, repos: Sequence[str], git_api_url: str, now: float) -> Dict[str, Any]:
    """The block under a ticket: {"links": [...], "age": "..."}. Nothing to draw is no links and no age. Only registered `repos` count, and a
    pull request is drawn only when its diff address is https on the origin of `git_api_url`."""
    branch = held.branches.get(ticket_id, "")
    links, oldest = [], None
    for repo in repos:
        if repo not in held.lists:
            continue
        pulls, read_at = held.lists[repo]
        for one in pulls:
            address = own_link(one.diff_url, git_api_url)
            if one.repo == repo and one.state in STATES and address and belongs(identifier, branch, one.branch):
                links.append({"repo": repo, "number": one.number, "state": one.state, "title": one.title, "branch": one.branch,
                              "url": address})
                oldest = read_at if oldest is None else min(oldest, read_at)
    links.sort(key=lambda link: (repos.index(link["repo"]), -link["number"]))
    return {"links": links, "age": "Read %s ago." % how_long(max(0.0, now - oldest)) if links else "",
            "several": len(repos) > 1}
