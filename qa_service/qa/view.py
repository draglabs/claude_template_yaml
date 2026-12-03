"""The sections of the signed-in page, assembled from what was read. A page is a value.

Decides only: no request, no file, no clock. The time is passed in.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Tuple

from . import statuses
from .appsite import DEV
from .board import api_base, issue_url
from .waiting import Snapshot, how_long, snapshot_of

if TYPE_CHECKING:       # only for the types of what is handed in: this module reaches for neither
    from .registry import Registration
    from .store import KeptList, StatusRow

BOARD_DOWN = ("The board cannot be reached, so the tickets waiting for you cannot be shown. "
              "A comment written on the ticket itself still works.")
NO_RESULT = "There is no harness result for this commit. Nothing was tested on it, as far as this service knows: this is not a pass."
NOTHING_WAITING = "Nothing is waiting for you. No ticket carries fdr_qa_1 or fdr_qa_2."
SHORT = 7


def flag_age(days: int) -> str:
    if days <= 0:
        return "added today"
    return "added %d day%s ago" % (days, "" if days == 1 else "s")


def framework_words(board_commit: str, board_problem: str, service_commit: Optional[str]) -> str:
    """The footer's sentence about the board's framework commit; "" when there is nothing to say.
    It is information and refuses nothing."""
    if board_problem:
        return "The board's framework commit could not be read: %s" % board_problem
    if not board_commit:
        return ""        # agents that are not framework-managed carry none; that is not a fault
    if service_commit is None:
        return "The board's framework commit is %s." % board_commit[:SHORT]
    if board_commit == service_commit:
        return ""
    return ("The board's framework commit is %s and this view's is %s: the board's agents may be behind this view."
            % (board_commit[:SHORT], service_commit[:SHORT]))


def not_current_words(app: str, environment: str, seen: statuses.Seen) -> str:
    """One sentence for a status that is not the app's present word. Never a guessed value."""
    if seen.state == statuses.NOT_ANSWERING:
        return "%s (not answering)" % seen.problem
    if seen.state == statuses.NOT_ASKED:
        return "The %s status of %s has not been asked for yet." % (environment, app)
    return "No %s status of %s has been posted yet." % (environment, app)


def _app(name: str, seen: statuses.Seen, today) -> Dict[str, Any]:
    if not seen.current:
        return {"name": name, "commit": "", "problem": not_current_words(name, DEV, seen), "flags": []}
    status = seen.status
    flags = sorted(status.flags, key=lambda flag: (flag.added, flag.name))
    return {"name": name, "commit": status.commit, "problem": "",
            "flags": [{"name": f.name, "ticket": f.ticket, "age": flag_age((today - f.added).days)} for f in flags]}


def _waiting(registration: "Registration", kept: Optional["KeptList"], snapshot: Optional[Snapshot], now: float) -> Dict[str, Any]:
    board = registration.board
    problem = kept.problem if kept else ""
    problem_ago = how_long(now - kept.tried_at) if kept and kept.tried_at is not None else ""
    if snapshot is None:
        return {"state": "down", "sentence": BOARD_DOWN, "problem": problem, "problem_ago": problem_ago}
    if snapshot.refusal:
        return {"state": "refused", "sentence": snapshot.refusal, "problem": "", "problem_ago": ""}
    tickets: List[Dict[str, Any]] = []
    for ticket in snapshot.tickets:
        tickets.append({
            "ticket": ticket, "url": issue_url(board.base_url, board.ticket_prefix, ticket.identifier),
            "waited": how_long(now - ticket.waiting_since) if ticket.waiting_since is not None else ""})
    unreadable = ""
    if snapshot.unreadable:
        unreadable = ("%d ticket%s carrying one of the two labels could not be shown: the board's answer for %s carried no "
                      "identifier. Look on the board." % (snapshot.unreadable, "" if snapshot.unreadable == 1 else "s",
                                                           "it" if snapshot.unreadable == 1 else "them"))
    return {"state": "list", "tickets": tickets, "empty": NOTHING_WAITING, "unreadable": unreadable,
            "age": "Read %s ago." % how_long(now - kept.read_at), "problem": problem, "problem_ago": problem_ago,
            "board_base": api_base(board.base_url)}


def build(registration: "Registration", kept: Optional["KeptList"], rows: Mapping[Tuple[str, str, str], "StatusRow"],
          now: float, framework_commit: Optional[str]) -> Dict[str, Any]:
    """The page. Each app's header and flags come from the status the service keeps (statuses.py), the same
    one the status page reads."""
    today = datetime.fromtimestamp(now, timezone.utc).date()
    snapshot = snapshot_of(kept.body if kept else None)
    waiting = _waiting(registration, kept, snapshot, now)
    footer = ""
    if waiting["state"] == "list":
        footer = framework_words(snapshot.framework_commit, snapshot.framework_problem, framework_commit)
    apps = [_app(repo.name, statuses.for_repo(repo, DEV, rows), today) for repo in registration.repos]
    return {"apps": apps, "waiting": waiting, "footer": footer,
            "site_url": registration.dev_origins[0] if registration.dev_origins else "",
            "no_result": NO_RESULT}
