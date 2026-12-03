"""The first lines of the ticket contract, the bodies the view posts, and how the comments on a ticket are read.

Decides only: no request, no file, no clock. A body is a first line alone, then his words, then who pressed and
the deployed commit.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .times import parse_time

NOTES, COMPLETE, ACCEPT, ACCEPT_KEEP = "QA notes", "QA complete", "Accept", "Accept, keep the flag"
WRITE, CUT, NEW_TICKET = "Write the ticket", "Cut the ticket", "New ticket"
FIRST_LINES = {"complete": COMPLETE, "accept": ACCEPT, "accept_keep": ACCEPT_KEEP, "write": WRITE, "cut": CUT}
# The lines the service writes. A comment that starts with one is the service's, whoever its account is.
SERVICE_LINES = (NOTES, COMPLETE, ACCEPT, ACCEPT_KEEP, WRITE, CUT, NEW_TICKET)
NOT_KNOWN = "deployed commit not known"
TITLE_MAX = 80
# The longest note a draft may be.
MAX_NOTE = 8000
NO_TITLE = "New ticket from the QA view"
CLOSING = "By: "

Commits = Sequence[Tuple[str, Optional[str]]]      # each app's name and its deployed commit, None when not known


def first_line(body: Any) -> str:
    return body.replace("\r\n", "\n").split("\n", 1)[0].strip() if isinstance(body, str) else ""


def quoted(text: str) -> str:
    """His words as a block quote, every line and the blank ones, so nothing he types can start a heading of ours."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join("> " + line if line else ">" for line in lines)


def closing_lines(by: str, commits: Commits) -> List[str]:
    """Who pressed, then the deployed commit, or `deployed commit not known`; with several apps, one line each."""
    lines = [CLOSING + by]
    if len(commits) == 1:
        sha = commits[0][1]
        lines.append("Deployed commit: " + sha if sha else NOT_KNOWN)
    else:
        lines += ["%s: %s" % (name, sha or NOT_KNOWN) for name, sha in commits]
    return lines


def _body(first: str, drafts: Sequence[str], by: str, commits: Commits) -> str:
    lines = [first, ""]
    for draft in drafts:
        lines += [quoted(draft), ""]
    lines += closing_lines(by, commits)
    return "\n".join(lines) + "\n"


def notes_comment(drafts: Sequence[str], by: str, commits: Commits) -> str:
    return _body(NOTES, drafts, by, commits)


def press_comment(first: str, drafts: Sequence[str], by: str, commits: Commits) -> str:
    return _body(first, drafts, by, commits)


def new_ticket(drafts: Sequence[str], by: str, commits: Commits) -> Tuple[str, str]:
    """(title, description) of a ticket the New Ticket box opens."""
    title = ""
    for line in (drafts[0] if drafts else "").splitlines():
        if line.strip():
            title = " ".join(line.split())
            break
    if len(title) > TITLE_MAX:
        title = title[:TITLE_MAX - 3].rstrip() + "..."
    return title or NO_TITLE, _body(NEW_TICKET, drafts, by, commits)


# --- reading the comments on a ticket ---

def _live(listed: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    return [one for one in listed if isinstance(one, Mapping) and not one.get("deletedAt") and isinstance(one.get("body"), str)]


def is_agent(comment: Mapping[str, Any]) -> Optional[bool]:
    """True when the board marks the comment's author as an agent (`authorType`), False for another author,
    None when the row does not say."""
    kind = comment.get("authorType")
    return None if not isinstance(kind, str) else kind.strip().lower() == "agent"


def stakeholder_said(listed: Sequence[Mapping[str, Any]], first: str) -> bool:
    """A comment of the stakeholder starts with `first`: that first line, alone, and an author that is not an agent.
    A row that does not say who wrote it counts by its first line alone."""
    return any(first_line(one["body"]) == first and is_agent(one) is not True for one in _live(listed))


def _newest(rows: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    best, best_at = None, None
    for one in rows:
        at = parse_time(one.get("createdAt"))
        if best is None or (at is not None and (best_at is None or at > best_at)):
            best, best_at = one, at
    return best


def strategists_last(listed: Sequence[Mapping[str, Any]]) -> str:
    """The newest comment an agent wrote that is not one of the service's lines. Where no row says who wrote it, the
    newest comment that is not one of the service's lines."""
    live = [one for one in _live(listed) if first_line(one["body"]) not in SERVICE_LINES]
    if any(is_agent(one) is not None for one in _live(listed)):
        live = [one for one in live if is_agent(one) is True]
    found = _newest(live)
    return found["body"].strip() if found else ""


def sent_notes(listed: Sequence[Mapping[str, Any]], round_: str) -> List[Dict[str, Any]]:
    """The `QA notes` comments on a ticket, oldest first, each as {"text", "at"}: his words without the closing
    lines. In round "2" only those after the newest `QA complete`, which ended round one."""
    live = _live(listed)
    ended = _newest([one for one in live if first_line(one["body"]) == COMPLETE])
    after = parse_time(ended.get("createdAt")) if ended and round_ == "2" else None
    found = []
    for one in live:
        if first_line(one["body"]) != NOTES:
            continue
        at = parse_time(one.get("createdAt"))
        if after is not None and (at is None or at <= after):
            continue
        text = one["body"].replace("\r\n", "\n").split("\n", 1)[1] if "\n" in one["body"] else ""
        cut = text.rfind("\n" + CLOSING)
        found.append({"text": (text[:cut] if cut >= 0 else text).strip(), "at": at})
    found.sort(key=lambda one: (one["at"] is None, one["at"] or 0.0))
    return found
