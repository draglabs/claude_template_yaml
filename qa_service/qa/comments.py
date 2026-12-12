"""The first lines of the ticket contract, the bodies the view posts, and how the comments on a ticket are read.

Decides only: no request, no file, no clock. A body is a first line alone, then his words, then who pressed and
the deployed commit.
"""
from __future__ import annotations

from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from .times import parse_time

NOTES, COMPLETE, ACCEPT, ACCEPT_KEEP = "QA notes", "QA complete", "Accept", "Accept, keep the flag"
WRITE, CUT, NEW_TICKET = "Write the ticket", "Cut the ticket", "New ticket"
START = "Start"                                     # W-J1
# The heading of the comment the builder writes for a QA round (the ticket contract): what the page shows as what to try, and whose
# author a Send back on round 1 returns the ticket to (presses.tried_by).
WHAT_TO_TRY = "## What to try"
BACK = "Back to the team"                           # W-J22: Send back to the team, on a ticket In Review
FIRST_LINES = {"complete": COMPLETE, "accept": ACCEPT, "accept_keep": ACCEPT_KEEP, "write": WRITE, "cut": CUT, "start": START,
               "back_1": BACK, "back_2": BACK}
# The lines the service writes. A comment that starts with one is the service's, whoever its account is.
SERVICE_LINES = (NOTES, COMPLETE, ACCEPT, ACCEPT_KEEP, WRITE, CUT, NEW_TICKET, BACK)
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


def unquote(text: str) -> str:
    """His words as he wrote them: the `> ` the service put on each line taken off."""
    return "\n".join(line[2:] if line.startswith("> ") else "" if line == ">" else line for line in text.split("\n"))


def author_kind(comment: Mapping[str, Any]) -> Optional[str]:
    """Who wrote a comment, as the row says: "agent", "user", another kind as it is written, or None when the row says
    nothing of its author."""
    agent_id, kind, user_id = comment.get("authorAgentId"), comment.get("authorType"), comment.get("authorUserId")
    if isinstance(agent_id, str) and agent_id.strip():
        return "agent"
    if isinstance(kind, str) and kind.strip():
        return kind.strip().lower()
    return "user" if isinstance(user_id, str) and user_id.strip() else None


def stakeholder_said(listed: Sequence[Mapping[str, Any]], first: str) -> bool:
    """A comment of the stakeholder starts with `first`: that first line, alone, and an author who is a user. A row that
    does not say who wrote it counts by its first line alone."""
    return any(first_line(one["body"]) == first and author_kind(one) in (None, "user") for one in _live(listed))


def press_comment_found(listed: Sequence[Mapping[str, Any]], first: str, closing: Sequence[str], seen: Optional[Collection[str]]) -> bool:
    return press_comment_body(listed, first, closing, seen) is not None


def carries_note(body: str, note: str) -> bool:
    """Whether a comment's body holds a note as the service quotes it: every line of it, in order and together (the ends of lines are
    not compared: a board may trim them)."""
    lines = [line.rstrip() for line in body.replace("\r\n", "\n").split("\n")]
    wanted = [line.rstrip() for line in quoted(note).split("\n")]
    return any(lines[at:at + len(wanted)] == wanted for at in range(len(lines) - len(wanted) + 1))


def press_comment_body(listed: Sequence[Mapping[str, Any]], first: str, closing: Sequence[str], seen: Optional[Collection[str]]) -> Optional[str]:
    """The body of the comment of a press among the ticket's comments, or None when it is not there: a live one by a board user (not an agent; a row that does
    not say who wrote it counts, as for `stakeholder_said`), whose first line is `first`, whose LAST lines are `closing` (the
    "By" line and the commit line(s) the press wrote, which his quoted words cannot forge: they all start with "> "), and
    which was NOT there when the press began, and which has an id (a row with none, or one that is not a string, could be any
    comment, so it is never the press's). `seen` is the ids of the comments the press's own fresh read found: one of
    those is never the press's, however alike. One rule, no times (the board's clock and ours are never compared). None:
    what was there is not known (the read failed), so there is no comment sign."""
    if seen is None or not closing:
        return None
    wanted = list(closing)
    for one in _live(listed):
        found_id = one.get("id")
        if not isinstance(found_id, str) or not found_id or found_id in seen:      # a row with no usable id is never the press's
            continue
        if author_kind(one) not in (None, "user") or first_line(one["body"]) != first:
            continue
        lines = one["body"].replace("\r\n", "\n").rstrip().split("\n")
        if len(lines) > len(wanted) and [line.rstrip() for line in lines[-len(wanted):]] == wanted:
            return one["body"]
    return None


def newest(rows: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The newest row by `createdAt`. A row whose time cannot be read is the oldest; among equals the first listed wins,
    which is the board's own newest-first order."""
    best, best_at = None, None
    for one in rows:
        at = parse_time(one.get("createdAt"))
        if best is None or (at is not None and (best_at is None or at > best_at)):
            best, best_at = one, at
    return best


def strategists_last(listed: Sequence[Mapping[str, Any]], agent_id: str) -> str:
    """The newest comment the Strategist wrote: by its agent id. Where no row carries an agent id, the newest by any
    agent; where no row says who wrote it, the newest that is not one of the service's lines."""
    live = _live(listed)
    if any(isinstance(one.get("authorAgentId"), str) for one in live):
        found = newest([one for one in live if agent_id and one.get("authorAgentId") == agent_id])
    elif any(author_kind(one) is not None for one in live):
        found = newest([one for one in live if author_kind(one) == "agent" and first_line(one["body"]) not in SERVICE_LINES])
    else:
        found = newest([one for one in live if first_line(one["body"]) not in SERVICE_LINES])
    return found["body"].strip() if found else ""


def sent_notes(listed: Sequence[Mapping[str, Any]], round_: str) -> List[Dict[str, Any]]:
    """The `QA notes` comments on a ticket, oldest first, each as {"text", "at"}: his words as he wrote them, without
    the closing lines. In round "2" only those after the newest `QA complete`, which ended round one."""
    live = _live(listed)
    ended = newest([one for one in live if first_line(one["body"]) == COMPLETE])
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
        found.append({"text": unquote((text[:cut] if cut >= 0 else text).strip()), "at": at})
    found.sort(key=lambda one: (one["at"] is None, one["at"] or 0.0))
    return found
