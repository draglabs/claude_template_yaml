"""Section 3: the tickets waiting for the stakeholder, read from rows the board sent.

Decides only: no request, no file, no clock. Times are epoch seconds and `now` is passed in.
"""
from __future__ import annotations

import calendar
import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .answer import Answer

FIRST, SECOND = "1", "2"
LABELS = {"fdr_qa_1": FIRST, "fdr_qa_2": SECOND}
ROUND_WORDS = {FIRST: "First look", SECOND: "Final accept"}
WHAT_TO_TRY = "## What to try"
_REVIEW = re.compile(r"## Review(\s+[—–-].*)?")
# How many of a ticket's newest comments are asked for. A waiting ticket's "what to try" is within the newest few.
COMMENTS_READ = 20
NO_PROJECT, PROJECT_UNKNOWN = "no project", "project unknown"
SUMMARY_MARKER = "**What:**"
_MARKER = re.compile(r"^" + re.escape(SUMMARY_MARKER), re.MULTILINE)
_FOR_THE_BUILDER = re.compile(r"\s*Confidence\s+\d+\s*%\s*,\s*difficulty\s+\d+\s*\.?\s*\Z", re.IGNORECASE)
_SENTENCE_ENDS = (". ", "! ", "? ")
_AFTER_THE_END = "\"')]`*"
MORE = "…"

_TIME = re.compile(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?(Z|[+-]\d\d:?\d\d)?")


def _text(raw: Any) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def parse_time(raw: Any) -> Optional[float]:
    """A board timestamp as epoch seconds, or None. Written for Python 3.9, whose fromisoformat
    refuses a trailing Z and a fraction that is not 3 or 6 digits. No zone means UTC."""
    found = _TIME.fullmatch(_text(raw))
    if not found:
        return None
    year, month, day, hour, minute, second, fraction, zone = found.groups()
    try:
        moment = calendar.timegm((int(year), int(month), int(day), int(hour), int(minute), int(second or 0), 0, 0, 0))
        if not (1 <= int(month) <= 12 and 1 <= int(day) <= 31 and int(hour) < 24 and int(minute) < 60 and int(second or 0) < 61):
            return None
    except (ValueError, OverflowError):
        return None
    offset = 0
    if zone and zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        digits = zone[1:].replace(":", "")
        offset = sign * (int(digits[:2]) * 3600 + int(digits[2:]) * 60)
    return float(moment - offset) + (int((fraction or "0")[:6].ljust(6, "0")) / 1e6)


def how_long(seconds: float) -> str:
    """A span in words: "3 days", "4 hours", "20 minutes"."""
    if seconds < 60:
        return "less than a minute"
    if seconds < 90 * 60:
        minutes = int(seconds // 60)
        return "%d minute%s" % (minutes, "" if minutes == 1 else "s")
    if seconds < 48 * 3600:
        hours = int(seconds // 3600)
        return "%d hour%s" % (hours, "" if hours == 1 else "s")
    days = int(seconds // 86400)
    return "%d day%s" % (days, "" if days == 1 else "s")


def summary_of(description: Any) -> str:
    """The `**What:**` paragraph of a ticket's description as one line, or "" when it has none.
    A paragraph the board cut mid-sentence ends at its last whole sentence, with a mark."""
    text = _text(description).replace("\r\n", "\n")
    found = _MARKER.search(text)
    if found is None:
        return ""
    paragraph = text[found.end():].split("\n\n", 1)[0]
    whole = _FOR_THE_BUILDER.sub("", " ".join(paragraph.split())).strip()
    if not whole or whole.rstrip(_AFTER_THE_END)[-1:] in (".", "!", "?", ":"):
        return whole
    last = max(whole.rfind(end) for end in _SENTENCE_ENDS)
    if last > 0:
        return "%s %s" % (whole[:last + 1], MORE)
    return whole + MORE


@dataclass(frozen=True)
class Ticket:
    id: str
    identifier: str
    title: str
    round: str
    project_id: str = ""
    project: str = ""
    summary: str = ""
    waiting_since: Optional[float] = None
    what_to_try: str = ""
    review: str = ""
    comments_problem: str = ""
    older_unread: bool = False
    both_labels: bool = False

    @property
    def round_words(self) -> str:
        return ROUND_WORDS[self.round]

    @property
    def is_second(self) -> bool:
        return self.round == SECOND

    @property
    def project_words(self) -> str:
        if self.project:
            return self.project
        return PROJECT_UNKNOWN if self.project_id else NO_PROJECT

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Ticket":
        return cls(**data)


def _label_names(row: Mapping[str, Any]) -> List[str]:
    found = row.get("labels")
    if not isinstance(found, list):
        return []
    return [one["name"].strip() for one in found if isinstance(one, Mapping) and isinstance(one.get("name"), str)]


def _latest(comments: Sequence[Mapping[str, Any]], wanted) -> str:
    """The newest live comment whose first line is the wanted heading, whole; "" when none."""
    found, newest = "", None
    for comment in comments:
        if comment.get("deletedAt"):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        first_line = body.replace("\r\n", "\n").split("\n", 1)[0].strip()
        if not wanted(first_line):
            continue
        when = parse_time(comment.get("createdAt"))
        if newest is None or (when is not None and when >= newest):
            found, newest = body, when if when is not None else newest
    return found.strip()


def what_to_try(comments: Sequence[Mapping[str, Any]]) -> str:
    return _latest(comments, lambda line: line == WHAT_TO_TRY)


def review(comments: Sequence[Mapping[str, Any]]) -> str:
    return _latest(comments, lambda line: _REVIEW.fullmatch(line) is not None)


def wanted_rows(rows: Sequence[Mapping[str, Any]], prefix: str) -> List[Mapping[str, Any]]:
    """The rows tickets_from would make a section of, once each: what to read comments and projects for."""
    found, seen = [], set()
    for row in rows:
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        carried = any(name in LABELS for name in _label_names(row))
        if carried and identifier.startswith(prefix + "-") and issue_id and issue_id not in seen:
            seen.add(issue_id)
            found.append(row)
    return found


def tickets_from(rows: Sequence[Mapping[str, Any]], comments: Mapping[str, Answer],
                 project_names: Mapping[str, str], prefix: str) -> Tuple[List[Ticket], int]:
    """(tickets, rows that could not be one), longest-waiting first.

    A row not carrying one of the two labels, or outside the registered ticket prefix, is not
    shown and not counted. A row with no id or identifier is counted: it is not guessed at."""
    found: List[Ticket] = []
    unreadable = 0
    seen = set()
    for row in rows:
        carried = [LABELS[name] for name in _label_names(row) if name in LABELS]
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        if not carried or (identifier and not identifier.startswith(prefix + "-")):
            continue
        if not identifier or not issue_id:
            unreadable += 1
            continue
        if issue_id in seen:
            continue
        seen.add(issue_id)
        round_ = SECOND if SECOND in carried else FIRST
        answer = comments.get(issue_id)
        listed = answer.value if answer is not None and answer.ok else []
        project_id = _text(row.get("projectId"))
        found.append(Ticket(
            id=issue_id, identifier=identifier, title=_text(row.get("title")) or identifier, round=round_,
            project_id=project_id, project=project_names.get(project_id, "") if project_id else "",
            summary=summary_of(row.get("description")),
            waiting_since=parse_time(row.get("blockedTransitionAt")) or parse_time(row.get("updatedAt")),
            what_to_try=what_to_try(listed), review=review(listed) if round_ == SECOND else "",
            comments_problem=answer.problem if answer is not None and not answer.ok else
            ("" if answer is not None else "its comments were not read"),
            older_unread=len(listed) >= COMMENTS_READ and not what_to_try(listed),
            both_labels=len(set(carried)) > 1))
    found.sort(key=lambda one: (one.waiting_since is None, one.waiting_since or 0.0, one.identifier))
    return found, unreadable


def oldest_framework_commit(agents: Sequence[Any]) -> str:
    """The framework commit on the board's agents; the oldest when they differ, by the time each was
    stamped (`metadata.stamped_at`). An agent with no stamp counts as the oldest. "" when none has one."""
    carrying = []
    for agent in agents:
        meta = agent.get("metadata") if isinstance(agent, Mapping) else None
        commit = _text(meta.get("framework_commit")) if isinstance(meta, Mapping) else ""
        if commit:
            stamped = parse_time(meta.get("stamped_at"))
            carrying.append((stamped is not None, stamped or 0.0, commit))
    if not carrying:
        return ""
    return min(carrying)[2]


@dataclass(frozen=True)
class Accepted:
    """A ticket the board shows as accepted (see accepted.py), as the store keeps it."""
    id: str
    identifier: str
    title: str
    project_id: str
    project: str                          # the board project's name; "" when it is not known
    updated_at: Optional[float]           # the board's last-change time; None when it could not be read


@dataclass(frozen=True)
class Snapshot:
    """What one read of the board found, as the store keeps it: the last list, with the label ids and
    project names it was read with."""
    labels: Mapping[str, str]                 # fdr_qa_1 / fdr_qa_2 -> label id
    projects: Mapping[str, str]               # project id -> name
    tickets: Tuple[Ticket, ...] = ()
    unreadable: int = 0
    framework_commit: str = ""
    framework_problem: str = ""
    refusal: str = ""                         # why the key is not used; then nothing else was read
    accepted: Tuple[Accepted, ...] = ()       # tickets with `lead_review` or status `done`, for the status page
    accepted_problem: str = ""                # why they could not be read; the list above is still good
    labels_at: float = 0.0                    # when `labels` was last asked of the board

    def to_json(self) -> str:
        data = asdict(self)
        data["tickets"] = [ticket.to_dict() for ticket in self.tickets]
        data["accepted"] = [asdict(one) for one in self.accepted]
        return json.dumps(data)

    @classmethod
    def from_json(cls, text: str) -> "Snapshot":
        data = json.loads(text)
        data["tickets"] = tuple(Ticket.from_dict(one) for one in data["tickets"])
        data["accepted"] = tuple(Accepted(**one) for one in data.get("accepted", ()))
        return cls(**data)


def snapshot_of(body: Optional[str]) -> Optional[Snapshot]:
    """The kept list, or None when there is none or what is kept is in a format this code does not know.
    An unreadable list is no list: the page says the board has not been read, and the next read replaces it."""
    if body is None:
        return None
    try:
        return Snapshot.from_json(body)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
