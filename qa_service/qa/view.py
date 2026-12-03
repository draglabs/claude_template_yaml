"""The sections of the signed-in page, assembled from what was read. A page is a value.

Decides only: no request, no file, no clock. The time is passed in.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .answer import Answer
from .appsite import Status
from .board import api_base, issue_url
from .registry import Registration
from .store import KeptList
from .waiting import Snapshot, how_long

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
        return "The board's agents carry no framework commit."
    if service_commit is None:
        return "The board's framework commit is %s." % board_commit[:SHORT]
    if board_commit == service_commit:
        return ""
    return ("The board's framework commit is %s and this view's is %s: the board's agents may be behind this view."
            % (board_commit[:SHORT], service_commit[:SHORT]))


def _app(name: str, answer: Answer, today) -> Dict[str, Any]:
    if not answer.ok:
        return {"name": name, "commit": "", "problem": answer.problem, "flags": []}
    status: Status = answer.value
    flags = sorted(status.flags, key=lambda flag: (flag.added, flag.name))
    return {"name": name, "commit": status.commit, "problem": "",
            "flags": [{"name": f.name, "ticket": f.ticket, "age": flag_age((today - f.added).days)} for f in flags]}


def _waiting(registration: Registration, kept: Optional[KeptList], now: float) -> Dict[str, Any]:
    board = registration.board
    problem = kept.problem if kept else ""
    problem_ago = how_long(now - kept.tried_at) if kept and kept.tried_at is not None else ""
    if kept is None or kept.body is None:
        return {"state": "down", "sentence": BOARD_DOWN, "problem": problem, "problem_ago": problem_ago}
    snapshot = Snapshot.from_json(kept.body)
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


def build(registration: Registration, kept: Optional[KeptList], statuses: Sequence[Tuple[str, Answer]],
          now: float, framework_commit: Optional[str]) -> Dict[str, Any]:
    today = datetime.fromtimestamp(now, timezone.utc).date()
    waiting = _waiting(registration, kept, now)
    footer = ""
    if waiting["state"] == "list":
        snapshot = Snapshot.from_json(kept.body)
        footer = framework_words(snapshot.framework_commit, snapshot.framework_problem, framework_commit)
    return {"apps": [_app(name, answer, today) for name, answer in statuses], "waiting": waiting, "footer": footer,
            "site_url": registration.dev_origins[0] if registration.dev_origins else "",
            "no_result": NO_RESULT}
