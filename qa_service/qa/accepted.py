"""Tickets accepted and waiting for a release: what the status page lists per app.

Decides only: no request, no file, no clock. The rule, confirmed against a real board: a ticket is accepted and
waiting for a release when it is in the app's board project, carries the label `lead_review` or has the status
`done`, and was last changed after the live build's `deployed_at`. With no live status, every such ticket counts.
It goes by the board's dates: a ticket changed after the deploy for another reason still counts.
"""
from __future__ import annotations

from typing import Any, Collection, List, Mapping, Optional, Sequence, Tuple

from .waiting import Accepted, _text, parse_time

LABEL = "lead_review"
STATUS = "done"


def _is_accepted(row: Mapping[str, Any]) -> bool:
    """The row's own word, whatever filter it was asked for: the board may ignore one."""
    labels = row.get("labels")
    names = [_text(one.get("name")) for one in labels if isinstance(one, Mapping)] if isinstance(labels, list) else []
    return _text(row.get("status")) == STATUS or LABEL in names


def candidates(label_rows: Sequence[Mapping[str, Any]], status_rows: Sequence[Mapping[str, Any]], prefix: str,
               project_names: Mapping[str, str], wanted_projects: Optional[Collection[str]] = None) -> Tuple[Accepted, ...]:
    """Every ticket of the registered prefix that is done or carries the label, once, with its project's name.
    A row that is neither is dropped however it arrived. With `wanted_projects`, only tickets of those board
    projects are kept: what is stored is only what the page can list."""
    found, seen = [], set()
    for row in list(label_rows) + list(status_rows):
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        if not issue_id or not identifier.startswith(prefix + "-") or issue_id in seen or not _is_accepted(row):
            continue
        seen.add(issue_id)
        project_id = _text(row.get("projectId"))
        project = project_names.get(project_id, "") if project_id else ""
        if wanted_projects is not None and project not in wanted_projects:
            continue
        found.append(Accepted(identifier=identifier, title=_text(row.get("title")) or identifier, project=project,
                              updated_at=parse_time(row.get("updatedAt"))))
    return tuple(found)


def project_ids(label_rows: Sequence[Mapping[str, Any]], status_rows: Sequence[Mapping[str, Any]], prefix: str) -> set:
    """The board projects the accepted rows name: what the names are to be asked for."""
    return {_text(row.get("projectId")) for row in list(label_rows) + list(status_rows)
            if _text(row.get("id")) and _text(row.get("identifier")).startswith(prefix + "-") and _is_accepted(row)
            and _text(row.get("projectId"))}


def waiting_for_release(found: Sequence[Accepted], board_project: str, live_deployed_at: Optional[float]
                        ) -> Tuple[List[Accepted], List[Accepted]]:
    """(waiting, undated): the tickets the rule counts, longest-waiting first, and the ones of the board project
    whose change time could not be read, which cannot be put before or after the deploy and are said instead."""
    waiting, undated = [], []
    for one in found:
        if one.project != board_project or not board_project:
            continue
        if live_deployed_at is None:
            waiting.append(one)
        elif one.updated_at is None:
            undated.append(one)
        elif one.updated_at > live_deployed_at:
            waiting.append(one)
    waiting.sort(key=lambda one: (one.updated_at is None, one.updated_at or 0.0, one.identifier))
    return waiting, undated
