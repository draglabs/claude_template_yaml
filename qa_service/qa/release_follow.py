"""Where a release has got to: from the tag's pipeline and what production answers now. Decides only.

`tagged` is the tag made; `deploying` a pipeline for it is going or done and production does not yet say so; `live` is production's
own present word with that commit; `failed` is the tag's pipeline failing or being cancelled. Following stops after FOLLOW_MAX_S.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

from . import statuses
from .answer import Answer
from .githost import Pipeline, TagRead

APPROVED, SENDING, TAGGED, DEPLOYING, LIVE, FAILED, UNCONFIRMED, REFUSED, NOT_KNOWN, ASKED = (
    "approved", "sending", "tagged", "deploying", "live", "failed", "unconfirmed", "refused", "not_known", "asked")
STATES = (APPROVED, SENDING, TAGGED, DEPLOYING, LIVE, FAILED, UNCONFIRMED, REFUSED, NOT_KNOWN, ASKED)
# In flight: no other release of the tab may start, and the git host is read for it.
IN_FLIGHT = (APPROVED, SENDING, TAGGED, DEPLOYING, UNCONFIRMED)
FOLLOW_MAX_S = 2 * 3600
# A held release may be checked, or given up, by a presser this long after the press.
RECHECK_AFTER_S = 10 * 60
# What a release given up by a presser's check begins with in its reason. The mark that the row was given up is its own column
# (`given_up_at`); this is only words.
GIVEN_UP = "Given up by "
REVIVED = "The tag appeared on the git host at the approved commit after this release was given up, so it is followed from here."


def held_ends() -> str:
    """The two ways a held (`unconfirmed`) release ends, said from the start."""
    return ("It ends one of two ways: the tag shows on the git host, or a presser checks this release again after %d minutes and gives it up."
            % (RECHECK_AFTER_S // 60))
RUNNING = ("created", "waiting_for_resource", "preparing", "pending", "running", "scheduled")
FAILED_STATUSES = ("failed", "canceled", "cancelled", "skipped")


@dataclass(frozen=True)
class Approval:
    state: str
    commit: str
    tag_name: str
    version: str
    tagged_at: Optional[float]


@dataclass(frozen=True)
class Move:
    state: str
    reason: str = ""
    url: str = ""


def revived(given_up: Sequence[Any], flying: Optional[Any], latest_tagged_id: int, tags: Iterable[Any]) -> Optional[Any]:
    """The approval a tag that has shown since moves back to `tagged`, or None. `given_up` are the tab's releases a presser's check
    marked as given up, newest first; `flying` the tab's release in flight, if any; `latest_tagged_id` the id of the tab's newest
    approval that reached `tagged` or beyond (0 for none); `tags` the repo's tags (name, commit). Revived only: a marked row, with a
    tag name, whose tag is at the commit it approved, while nothing of the tab is in flight and no later approval of the tab was
    tagged. A row made before the mark existed has none and is never revived."""
    if flying is not None:
        return None
    at = {tag.name: tag.commit for tag in tags}
    for row in given_up:
        if row.given_up_at is not None and row.tag_name and at.get(row.tag_name) == row.commit and latest_tagged_id < row.id:
            return row
    return None


def _newest(approval: Approval, pipelines: Answer) -> Optional[Pipeline]:
    mine = [one for one in pipelines.value if one.sha == approval.commit] if pipelines.ok else []
    return max(mine, key=lambda one: one.id) if mine else None


def next_move(approval: Approval, tag: Optional[Answer[TagRead]], pipelines: Answer, prod: statuses.Seen, now: float) -> Move:
    """The state the release is in now. `tag` is the read of the tag by name, used for a creation whose answer was lost;
    `pipelines` the pipelines of the tag; `prod` what production answers (statuses.for_repo)."""
    state = approval.state
    if state == APPROVED:
        return Move(REFUSED, "The press was interrupted before anything was sent, so no tag was made.")
    if state in (SENDING, UNCONFIRMED):
        if tag is None or not tag.ok:
            return Move(UNCONFIRMED, "It is not known whether the tag was made, and the tag could not be read just now. " + held_ends())
        found = tag.value.tag
        if found is None:
            return Move(UNCONFIRMED, "It is not known whether the tag was made: the git host has no tag of that name now. "
                                     "This tab stays held. " + held_ends())
        if found.commit == approval.commit:
            return Move(TAGGED, "The tag was made; the answer to the request was lost.")
        return Move(REFUSED, "A tag named %s exists on another commit, not the one approved. Nothing was made by this press; look at the git host." % approval.tag_name)
    if state not in (TAGGED, DEPLOYING):
        return Move(state)
    status = prod.status
    if prod.current and status is not None and status.commit == approval.commit and status.version in (approval.tag_name, approval.version):
        return Move(LIVE, "Production answers with this commit.")
    newest = _newest(approval, pipelines)
    url = newest.url if newest else ""
    if approval.tagged_at is not None and now - approval.tagged_at > FOLLOW_MAX_S:
        return Move(NOT_KNOWN, "It is no longer followed and it is not known where it got to: look at the pipeline.", url)
    if not pipelines.ok:
        return Move(state, "The tag's pipelines could not be read just now.")
    if newest is None:
        return Move(TAGGED, "No pipeline has run for the tag yet.")
    if newest.status in FAILED_STATUSES:
        return Move(FAILED, "The tag's pipeline ended %s." % newest.status, url)
    if newest.status in RUNNING:
        return Move(DEPLOYING, "The tag's pipeline is %s." % newest.status, url)
    if newest.status == "success":
        return Move(DEPLOYING, "The tag's pipeline succeeded; production has not answered with this commit yet.", url)
    return Move(DEPLOYING, "The tag's pipeline is %s." % newest.status, url)
