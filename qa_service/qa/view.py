"""The sections of the signed-in page, assembled from what was read. A page is a value.

Decides only: no request, no file, no clock. The time is passed in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import comments, presses as press_rules, statuses
from .appsite import DEV
from .board import api_base, issue_url
from .waiting import Snapshot, how_long, snapshot_of

if TYPE_CHECKING:       # only for the types of what is handed in: this module reaches for neither
    from .registry import Registration
    from .store import Draft, KeptList, Posted, PressRow, StatusRow

BOARD_DOWN = ("The board cannot be reached, so the tickets waiting for you cannot be shown. "
              "A comment written on the ticket itself still works.")
NO_RESULT = "There is no harness result for this commit. Nothing was tested on it, as far as this service knows: this is not a pass."
NOTHING_WAITING = "Nothing is waiting for you. No ticket carries fdr_qa_1 or fdr_qa_2."
SHORT = 7
NOTHING_PLANNING = "No planning ticket is waiting for you."
NEW_KEY, TOP_KEY = "new", "top"
NEW_ROUND = "new"
PLANNING_ROUND = "planning"
NEW_TICKET_NOTE = "A note for a new ticket (saved here; nothing is sent)"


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


@dataclass(frozen=True)
class Viewer:
    """Who is looking, and what is theirs: only a presser has drafts and buttons."""
    user: str = ""
    may_press: bool = False
    drafts: Sequence["Draft"] = ()
    # (ticket id, round) -> (how many presses of that round have stood, the one that is in flight or stands)
    presses: Mapping[Tuple[str, str], Tuple[int, Optional["PressRow"]]] = field(default_factory=dict)
    posted: Sequence["Posted"] = ()                                                        # what Notify the team posted lately
    now: float = 0.0
    said: Mapping[str, str] = field(default_factory=dict)                                  # section key -> a sentence to show in it


def key_of(identifier: str) -> str:
    """A section's key, safe in an address and a markup id."""
    return "t-" + re.sub(r"[^A-Za-z0-9_-]", "-", identifier)


def when_words(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def commits_of(registration: "Registration", rows: Mapping[Tuple[str, str, str], "StatusRow"]) -> List[Tuple[str, Optional[str]]]:
    """Each app's deployed commit in registration order; None when its status is not the app's present word.
    An old commit is never written as if it were deployed."""
    found = []
    for repo in registration.repos:
        seen = statuses.for_repo(repo, DEV, rows)
        found.append((repo.name, seen.status.commit if seen.current and seen.status else None))
    return found


def acts(key: str, kind: str, ticket_id: str, identifier: str, round_: str, since: float, viewer: Viewer, url: str = "",
         sent: Sequence[Mapping[str, Any]] = (), button: Optional[Mapping[str, str]] = None,
         said: str = "") -> Dict[str, Any]:
    """One section's block of notes and buttons. It is drawn the same whether it is part of the page or the answer to a press."""
    mine = [one for one in viewer.drafts if (one.ticket, one.round) == (ticket_id, round_)] if viewer.may_press else []
    stay, live = viewer.presses.get((ticket_id, round_), (0, None)) if ticket_id else (0, None)
    pressed = live if live is not None and live.state in ("done", "unconfirmed") and live.since == since else None
    # What the service posted stays shown from what it sent until the ticket's comments, as read, hold that text.
    shown = [{"text": one["text"], "when": when_words(one["at"]) if one.get("at") else ""} for one in sent]
    known = {one["text"] for one in sent}
    shown += [{"text": one.text, "when": when_words(one.at)} for one in viewer.posted
              if (one.ticket, one.round) == (ticket_id, round_) and one.text not in known]
    return {
        "key": key, "kind": kind, "ticket_id": ticket_id, "identifier": identifier, "round": round_, "url": url, "stay": stay,
        "may_press": viewer.may_press, "said": said or viewer.said.get(key, ""), "sent": shown,
        "drafts": [{"id": one.id, "body": one.body} for one in mine if not one.held],
        "held": [{"id": one.id, "body": one.body} for one in mine if one.held],
        "press": {"first_line": comments.FIRST_LINES.get(pressed.kind, pressed.kind), "by": pressed.username,
                  "when": when_words(pressed.pressed_at), "unconfirmed": pressed.state == "unconfirmed",
                  "hold": press_rules.hold_left(pressed.pressed_at, viewer.now) if pressed.state == "unconfirmed" else 0} if pressed else None,
        "button": button, "keep_flag": bool(button and button["kind"] == "accept"),
    }


def all_acts(snapshot: Optional[Snapshot], viewer: Viewer, registration: "Registration") -> Dict[str, Dict[str, Any]]:
    """Every section's block, by key, for a list that was read; {} when none was. The top of the page is always there."""
    found: Dict[str, Dict[str, Any]] = {TOP_KEY: {"key": TOP_KEY, "kind": TOP_KEY, "said": viewer.said.get(TOP_KEY, "")}}
    if snapshot is None or snapshot.refusal:
        return found
    board = registration.board
    for ticket in snapshot.tickets:
        button = ({"kind": "accept", "label": "Accept"} if ticket.is_second else {"kind": "complete", "label": "QA complete"})
        found[key_of(ticket.identifier)] = acts(
            key_of(ticket.identifier), "waiting", ticket.id, ticket.identifier, ticket.round, ticket.waiting_since or 0.0, viewer,
            issue_url(board.base_url, board.ticket_prefix, ticket.identifier), ticket.sent_notes, button)
    for one in snapshot.planning:
        button = {"kind": "cut", "label": "Cut the ticket"} if one.written else {"kind": "write", "label": "Write the ticket"}
        found[key_of(one.identifier)] = acts(
            key_of(one.identifier), "planning", one.id, one.identifier, PLANNING_ROUND, one.since, viewer,
            issue_url(board.base_url, board.ticket_prefix, one.identifier), (), button)
    found[NEW_KEY] = acts(NEW_KEY, "new", "", "", NEW_ROUND, 0.0, viewer)
    return found


def _planning(registration: "Registration", snapshot: Optional[Snapshot], sections: Mapping[str, Dict[str, Any]], now: float) -> Dict[str, Any]:
    """Section 6. With no list, or a refused key, section 3's sentence stands for both."""
    if snapshot is None or snapshot.refusal:
        return {"state": "down"}
    board = registration.board
    tickets = [{"ticket": one, "url": issue_url(board.base_url, board.ticket_prefix, one.identifier),
                "acts": sections[key_of(one.identifier)], "waited": how_long(now - one.since) if one.since else ""}
               for one in snapshot.planning]
    return {"state": "list", "tickets": tickets, "new": sections[NEW_KEY], "problem": snapshot.planning_problem,
            "empty": NOTHING_PLANNING, "board_base": api_base(board.base_url)}


def build(registration: "Registration", kept: Optional["KeptList"], rows: Mapping[Tuple[str, str, str], "StatusRow"],
          now: float, framework_commit: Optional[str], viewer: Optional[Viewer] = None,
          tested: Optional[Mapping[str, Dict[str, Any]]] = None, rerun: Optional[Dict[str, str]] = None,
          harness_said: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """The page. Each app's header and flags come from the status the service keeps (statuses.py), the same
    one the status page reads. `tested` is each app's harness words by name (harness.tested), `rerun` whether
    "Run it again" is drawn, `harness_said` the sentence a press of it came back with, by app."""
    today = datetime.fromtimestamp(now, timezone.utc).date()
    snapshot = snapshot_of(kept.body if kept else None)
    viewer = viewer or Viewer()
    sections = all_acts(snapshot, viewer, registration)
    waiting = _waiting(registration, kept, snapshot, now)
    for entry in waiting.get("tickets", ()):
        entry["acts"] = sections[key_of(entry["ticket"].identifier)]
    planning = _planning(registration, snapshot, sections, now)
    footer = ""
    if waiting["state"] == "list":
        footer = framework_words(snapshot.framework_commit, snapshot.framework_problem, framework_commit)
    apps = [_app(repo.name, statuses.for_repo(repo, DEV, rows), today) for repo in registration.repos]
    for app in apps:
        app["tested"] = (tested or {}).get(app["name"]) or {"state": "none", "sentence": NO_RESULT}
    return {"apps": apps, "waiting": waiting, "footer": footer, "planning": planning, "top": sections[TOP_KEY],
            "site_url": registration.dev_origins[0] if registration.dev_origins else "",
            "no_result": NO_RESULT, "rerun": rerun or {"state": "absent"}, "harness_said": harness_said or {}}
