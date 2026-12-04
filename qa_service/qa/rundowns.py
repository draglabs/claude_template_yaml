"""Rundowns to read (W-H9), behind the `rundowns` switch. Decides only: no request, no file, no clock.

A ticket the Lead closed with its rundown carries `fdr_review_pending` until the founder has read it (docs/dev_framework/paperclip-mode.md).
Each tab of the view ends with that board project's closed tickets that carry it, each with the Lead's rundown (the ticket's newest live
comment written by an agent), and one press, Rundown read, which removes that label and nothing else.

- **The list:** one board call per refresh, `issues?labelId=<the label>&status=done&limit=LIST_LIMIT`. Whether the board filters by the two
  together is not known, so every row is checked here on its own word (it carries the label, it is `done`, it is this board's): a board that
  ignores the label filter gives its newest LIST_LIMIT closed tickets, and those that carry the label are the list.
- **When it closed:** the row's `completedAt` when it reads, else its `updatedAt` (on this board anything but a label change reopens a
  closed ticket, so the last change of a closed ticket is its closing). Newest closed first.
- **The rundown's text** is read once per ticket (its newest COMMENTS_READ comments) and kept until the ticket leaves the list: a comment
  on a closed ticket reopens it, so it leaves; a ticket closed again with the label is read again. A read that failed is tried again at
  the next refresh. The text is redacted of every secret of the project, then cut at TEXT_MAX, before it is kept or drawn.
- **A stay** (what one press per ticket per round counts by) is the service's own first sighting of the ticket in this list, kept with it
  (`first_seen`); it goes when the ticket leaves the list, so a ticket reopened, closed again and labelled again is a new stay. Never the
  board's `updatedAt`, which a comment moves. `first_seen` and `new_stay` are the one place this is decided.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import comments, redact
from .times import parse_time

SWITCH = "rundowns"
LABEL = "fdr_review_pending"
ROUND = "rundown"                    # the press round of this section, in the press record and the drafts
KIND = "rundown"                     # the press kind, "Rundown read"
ROUND_WORDS = "rundown to read"
CLOSED = "done"
# The most rows the one list call asks for: the newest LIST_LIMIT, if the board does not filter by the label.
LIST_LIMIT = 100
# How many of a ticket's newest comments are read for its rundown: the Lead's rundown is written last, before it closes the ticket.
COMMENTS_READ = 20
# The longest rundown kept and drawn, after redaction; a longer one is cut, with a mark.
TEXT_MAX = 20000
CUT_MARK = "\n\n…"
KEY_PREFIX = "r-"                    # a rundown's section key: never the same as the "t-" section of the same ticket
NO_RUNDOWN = "No comment by an agent was found among this ticket's newest comments, so there is no rundown to show here. Open the ticket."


def _text(raw: Any) -> str:
    return raw.strip() if isinstance(raw, str) else ""


@dataclass(frozen=True)
class Rundown:
    id: str
    identifier: str
    title: str
    project_id: str = ""
    project: str = ""                # the board project's name; "" when not known
    closed_at: Optional[float] = None
    first_seen: float = 0.0          # when this service first saw it in the list: its stay
    text: str = ""                   # the rundown, redacted and cut; "" when there is none or it was not read
    problem: str = ""                # why its comments could not be read; "" after a good read
    read: bool = False               # its comments were read (well): the text is not read again while it stays in the list

    @property
    def since(self) -> float:
        return self.first_seen

    @property
    def project_words(self) -> str:
        return self.project

    @property
    def summary(self) -> str:
        return ""


def key_of(identifier: str) -> str:
    return KEY_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "-", identifier)


def _label_ids(row: Mapping[str, Any]) -> List[str]:
    listed = row.get("labelIds")
    ids = [one for one in listed if isinstance(one, str)] if isinstance(listed, list) else []
    ids += [one.get("id") for one in row.get("labels") or [] if isinstance(one, Mapping) and isinstance(one.get("id"), str)]
    return ids


def carries(row: Mapping[str, Any], label_id: str) -> bool:
    names = [_text(one.get("name")) for one in row.get("labels") or [] if isinstance(one, Mapping)]
    return LABEL in names or (bool(label_id) and label_id in _label_ids(row))


def select(rows: Iterable[Any], prefix: str, label_id: str) -> List[Mapping[str, Any]]:
    """The rows that are a rundown to read, once each: closed, carrying the label, this board's."""
    found, seen = [], set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        issue_id, identifier = _text(row.get("id")), _text(row.get("identifier"))
        if (issue_id and issue_id not in seen and identifier.startswith(prefix + "-") and _text(row.get("status")) == CLOSED
                and carries(row, label_id)):
            seen.add(issue_id)
            found.append(row)
    return found


def closed_at(row: Mapping[str, Any]) -> Optional[float]:
    return parse_time(row.get("completedAt")) or parse_time(row.get("updatedAt"))


def ordered(found: Iterable[Rundown]) -> List[Rundown]:
    """Newest closed first; one whose time does not read, last."""
    return sorted(found, key=lambda one: (one.closed_at is None, -(one.closed_at or 0.0), one.identifier))


def rundown_text(listed: Sequence[Mapping[str, Any]]) -> str:
    """The newest live comment an agent wrote, whole; "" when none of these is an agent's."""
    live = [one for one in listed if isinstance(one, Mapping) and not one.get("deletedAt") and isinstance(one.get("body"), str)
            and comments.author_kind(one) == "agent"]
    found = comments.newest(live)
    return found["body"].strip() if found else ""


def kept_text(text: str, secrets: Iterable[Optional[str]]) -> str:
    """What is kept and drawn of a rundown: every secret of the project taken out FIRST, then cut, its lines kept as written."""
    clean = redact.redact(text, secrets)
    return clean if len(clean) <= TEXT_MAX else clean[:TEXT_MAX] + CUT_MARK


def first_seen(kept: Optional[Rundown], now: float) -> float:
    """The stay: when this service first saw the ticket in the list (kept while it stays there), else now."""
    return kept.first_seen if kept is not None else now


def new_stay(press: Any, since: float) -> bool:
    """Whether a press recorded for this ticket's rundown was for an earlier stay than the one now listed."""
    return press.since != since


def to_json(found: Sequence[Rundown]) -> str:
    return json.dumps([asdict(one) for one in found])


def from_json(body: Optional[str]) -> Optional[Tuple[Rundown, ...]]:
    """The kept list; None when there is none or it cannot be read (the next read replaces it)."""
    try:
        data = json.loads(body or "")
        names = {one.name for one in fields(Rundown)}
        return tuple(Rundown(**{key: value for key, value in one.items() if key in names}) for one in data)
    except (ValueError, RecursionError, TypeError, AttributeError):
        return None


def wanted_labels(on: bool) -> Tuple[str, ...]:
    """The labels a board read wants beyond its own: this one only while the switch is on."""
    return (LABEL,) if on else ()
