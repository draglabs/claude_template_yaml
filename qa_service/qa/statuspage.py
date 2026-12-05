"""The status page: per app, what is on dev and what is live, how far apart they are, and the accepted tickets
waiting for a release. A page is a value.

Decides only: no request, no file, no clock. The time is passed in. It reads what the service keeps and never
waits for a read: the refresh behind the page keeps it up to date.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Tuple

from . import accepted, statuses
from .appsite import DEV, PRODUCTION
from .board import issue_url
from .view import BOARD_DOWN, NO_RESULT, not_current_words
from .waiting import Accepted, how_long, parse_time, snapshot_of
from .wellformed import as_kept

if TYPE_CHECKING:
    from .registry import Registration, Repo
    from .store import AheadRow, KeptList, StatusRow

BY_THE_BOARDS_DATES = ("This list goes by the board's dates: a ticket counts when it carries lead_review or is done "
                       "and was last changed after the live build was deployed.")
NO_LIVE = "No live status is known, so every accepted ticket of this board project is listed."


def _env(environment: str, seen: statuses.Seen, app: str, now: float) -> Dict[str, Any]:
    """One environment of one app: its status, how old that word is, and, while not answering, what it last said."""
    status = seen.status
    shown = None
    if status is not None:
        shown = {"commit": status.commit, "committed_at": status.committed_at, "deployed_at": status.deployed_at,
                 "version": status.version}
    age = ""
    if seen.at is not None:
        verb = "Posted" if seen.state == statuses.POSTED else "Answered"
        age = "%s %s ago." % (verb, how_long(now - seen.at))
    last = ""
    if seen.state == statuses.NOT_ANSWERING:
        last = ("It last answered %s ago, and then said this." % how_long(now - seen.at)
                if seen.at is not None and shown else "It has not answered since this service began asking.")
    tried = ""
    if seen.tried_at is not None and not seen.current:
        tried = "The latest ask was %s ago." % how_long(now - seen.tried_at)
    return {"state": seen.state, "current": seen.current, "status": shown, "age": age,
            "problem": "" if seen.current else not_current_words(app, environment, seen), "tried": tried, "last": last}


def _ahead(dev: statuses.Seen, live: statuses.Seen, row: Optional["AheadRow"], now: float) -> Dict[str, Any]:
    if not (dev.current and live.current):
        return {"sentence": "Not known: it needs a commit on both dev and live that each is the app's present word.", "age": "", "problem": ""}
    if dev.status.commit == live.status.commit:
        return {"sentence": "Dev and live are on the same commit.", "age": "", "problem": ""}
    if row is None or (row.live, row.dev) != (live.status.commit, dev.status.commit):
        return {"sentence": "Not read yet: the git host is asked behind this page.", "age": "", "problem": ""}
    problem = ("The latest read failed %s ago: %s" % (how_long(now - row.tried_at), row.problem)) if row.problem and row.tried_at is not None else ""
    if row.count is None:
        return {"sentence": "Not known.", "age": "", "problem": problem}
    if row.count == 0:
        return {"sentence": "Dev has no commit that live lacks, so dev may be behind live.", "age": "Read %s ago." % how_long(now - row.read_at),
                "problem": problem}
    words = "Dev is %s%d commit%s ahead of live." % ("at least " if row.capped else "", row.count, "" if row.count == 1 else "s")
    if row.capped:
        words += " The git host cut its comparison short, so the count may be short."
    return {"sentence": words, "age": "Read %s ago." % how_long(now - row.read_at), "problem": problem}


def _accepted(registration: "Registration", repo: "Repo", snapshot, kept_accepted: Optional["KeptList"],
              live: statuses.Seen, now: float) -> Dict[str, Any]:
    if snapshot is None:
        return {"state": "unknown", "sentence": BOARD_DOWN}
    if snapshot.refusal:
        return {"state": "unknown", "sentence": snapshot.refusal}
    found = _kept_accepted(kept_accepted)
    problem = ("The latest read failed %s ago: %s" % (how_long(now - kept_accepted.tried_at), kept_accepted.problem)
               if kept_accepted and kept_accepted.problem and kept_accepted.tried_at is not None else "")
    if found is None:
        return {"state": "unknown", "sentence": problem or "Not read yet: the board is asked for these tickets behind this page."}
    deployed = parse_time(live.status.deployed_at) if live.status is not None else None
    waiting, undated = accepted.waiting_for_release(found, repo.board_project, deployed)
    board = registration.board
    return {"state": "list", "note": BY_THE_BOARDS_DATES, "no_live": NO_LIVE if deployed is None else "", "problem": problem,
            "age": "Read %s ago." % how_long(now - kept_accepted.read_at),
            "empty": "No accepted ticket of %s is waiting for a release." % repo.board_project,
            "tickets": [{"identifier": one.identifier, "title": one.title, "url": issue_url(board.base_url, board.ticket_prefix, one.identifier),
                         "waited": (how_long(max(0.0, kept_accepted.read_at - one.updated_at))       # as of when the list was read, not the page's clock
                                   + ("" if now - kept_accepted.read_at <= 120 else " as of %s ago" % how_long(now - kept_accepted.read_at)))
                                  if one.updated_at is not None else ""} for one in waiting],
            "undated": ("%d ticket%s of this board project could not be put before or after the live deploy: the board gave no change time. Look on the board."
                        % (len(undated), "" if len(undated) == 1 else "s")) if undated else ""}


def _kept_accepted(kept: Optional["KeptList"]) -> Optional[List[Accepted]]:
    """The kept accepted tickets, or None when none are kept or what is kept is not a list this code reads."""
    if kept is None or kept.body is None:
        return None
    try:
        return [Accepted(**one) for one in as_kept(kept.body)]
    except (ValueError, RecursionError, TypeError):
        return None


def build(registration: "Registration", kept: Optional["KeptList"], kept_accepted: Optional["KeptList"],
          rows: Mapping[Tuple[str, str, str], "StatusRow"], aheads: Mapping[str, "AheadRow"], now: float, harness: Optional[Mapping[str, Dict[str, str]]] = None) -> Dict[str, Any]:
    """`harness` maps an app to the words and the link ({"words", "url", "label"}) of the latest harness result for the
    commit it has deployed (harness.status_line). An app not in it says what the view says: no result, which is not a pass."""
    snapshot = snapshot_of(kept.body if kept else None)
    apps: List[Dict[str, Any]] = []
    for repo in registration.repos:
        dev, live = statuses.for_repo(repo, DEV, rows), statuses.for_repo(repo, PRODUCTION, rows)
        result = (harness or {}).get(repo.name) or {"words": NO_RESULT, "url": "", "label": ""}
        apps.append({"name": repo.name, "board_project": repo.board_project,
                     "dev": _env(DEV, dev, repo.name, now), "live": _env(PRODUCTION, live, repo.name, now),
                     "harness": result, "ahead": _ahead(dev, live, aheads.get(repo.name), now),
                     "accepted": _accepted(registration, repo, snapshot, kept_accepted, live, now)})
    return {"apps": apps, "site_url": registration.dev_origins[0] if registration.dev_origins else ""}
