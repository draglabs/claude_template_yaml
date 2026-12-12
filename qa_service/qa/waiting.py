"""Section 3: the tickets waiting for the stakeholder, read from rows the board sent.

Decides only: no request, no file, no clock. Times are epoch seconds and `now` is passed in.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from .answer import Answer
from .presses import BACKLOG, IN_REVIEW          # the board's statuses, named once (presses.py)
from . import comments as comments_module
from .wellformed import as_kept, is_ticket_name, ticket_name
from .times import parse_time  # noqa: F401  (kept here: callers read it as waiting.parse_time)

FIRST, SECOND = "1", "2"
LABELS = {"fdr_qa_1": FIRST, "fdr_qa_2": SECOND}
# W-J1, W-J22: a ticket in the Backlog waits for Start, in a stage of its own before the QA stage. Its list is the Backlog's (a status, not
# a label): BACKLOG names it where the stays and the lists go by a label's name (stays.START_STOP).
START = "start"
# W-J22: a ticket waits for him in round 1 or 2 only while it is In Review (its tag says the round); one tagged so in another status is
# the team's, drawn in that status's lane and not counted.
ROUND_WORDS = {FIRST: "First look", SECOND: "Final accept", START: "Backlog"}
WHAT_TO_TRY = comments_module.WHAT_TO_TRY
_REVIEW = re.compile(r"## Review(\s+[—–-].*)?")
# How many of a ticket's newest comments are asked for. A waiting ticket's "what to try" is within the newest few.
COMMENTS_READ = 20
NO_PROJECT, PROJECT_UNKNOWN = "no project", "project unknown"
SUMMARY_MARKER = "**What:**"
_MARKER = re.compile(r"^" + re.escape(SUMMARY_MARKER), re.MULTILINE)
_FOR_THE_BUILDER = re.compile(r"\s*Confidence\s+\d+\s*%\s*,\s*difficulty\s+\d+\s*\.?\s*\Z", re.IGNORECASE)
# Markdown emphasis and code marks, shown as the words inside them: **x**, __x__, ~~x~~, *x*, `x`, and runs of them (***x***). A lone `_` stays (fdr_qa_1).
_EMPHASIS = re.compile(r"(\*\*|__|~~)(?=\S)(.+?)(?<=\S)\1|(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])|`([^`]+)`")
_SENTENCE_ENDS = (". ", "! ", "? ")
_AFTER_THE_END = "\"')]`*"
MORE = "…"
# The most characters of the board's words a kept list keeps of a title or a name (lanes' "Bounded", W-J4; the closed, waiting and planning
# lists' titles too, W-J20): a longer one is cut, with MORE.
TITLE_MAX = 300

def _text(raw: Any) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def words(raw: Any, longest: int = TITLE_MAX) -> str:
    """Words of the board as a kept list keeps them: text, without outer whitespace, cut at `longest` characters with MORE; "" for no
    text. Cut where it is read, so no kept body holds more of a title than this, whatever the board sends (W-J20)."""
    found = _text(raw)
    return found if len(found) <= longest else found[:longest].rstrip() + MORE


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
    plain = " ".join(paragraph.split())
    for _ in range(3):      # `***x***` is a run inside a run: each pass takes off one layer
        stripped = _EMPHASIS.sub(lambda one: one.group(2) or one.group(3) or one.group(4), plain)
        if stripped == plain:
            break
        plain = stripped
    whole = _FOR_THE_BUILDER.sub("", plain).strip()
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
    waiting_since: Optional[float] = None          # shown as how long it has waited (qa/stays.py); never which stay it is
    what_to_try: str = ""
    review: str = ""
    comments_problem: str = ""
    older_unread: bool = False
    both_labels: bool = False
    sent_notes: Tuple[Dict[str, Any], ...] = ()      # the QA notes comments already sent on it in this round, oldest first
    stay_began: Optional[float] = None               # which stay of the ticket in this round the list shows (qa/stays.py)
    waited_at_least: bool = False                    # waiting_since is a lower bound: shown as "at least" (qa/stays.py)
    # W-J1, a Start ticket only: the open blockers the list row counts (blockerAttention), and the one it names. Kept only when set, so a
    # list with no Start ticket is kept as it was before them.
    blockers: int = 0
    blocker: str = ""

    def __repr__(self) -> str:
        """As the dataclass writes it, with the Start fields only when set: the open view's prints (fresh.print_of) of a list with
        no Start ticket are then the prints they were before them."""
        shown = [(one.name, getattr(self, one.name)) for one in fields(self)
                 if one.name not in _KEPT_ONLY_WHEN_SET or getattr(self, one.name) != one.default]
        return "%s(%s)" % (type(self).__qualname__, ", ".join("%s=%r" % pair for pair in shown))

    @property
    def is_start(self) -> bool:
        return self.round == START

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
        found = asdict(self)
        for name in _KEPT_ONLY_WHEN_SET:
            if found[name] == _DEFAULTS[name]:
                del found[name]
        return found

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Ticket":
        found = dict(data)
        found["sent_notes"] = tuple(found.get("sent_notes") or ())
        return cls(**found)


_KEPT_ONLY_WHEN_SET = ("blockers", "blocker")
_DEFAULTS = {one.name: one.default for one in fields(Ticket)}


def label_names(row: Mapping[str, Any]) -> List[str]:
    found = row.get("labels")
    if not isinstance(found, list):
        return []
    return [one["name"].strip() for one in found if isinstance(one, Mapping) and isinstance(one.get("name"), str)]


def _latest(comments: Sequence[Mapping[str, Any]], wanted) -> str:
    """The newest live comment whose first line is the wanted heading, whole; "" when none."""
    found = comments_module.newest([one for one in comments if isinstance(one, Mapping) and not one.get("deletedAt")
                                    and isinstance(one.get("body"), str) and wanted(comments_module.first_line(one["body"]))])
    return found["body"].strip() if found else ""


def what_to_try(comments: Sequence[Mapping[str, Any]]) -> str:
    return _latest(comments, lambda line: line == WHAT_TO_TRY)


def review(comments: Sequence[Mapping[str, Any]]) -> str:
    return _latest(comments, lambda line: _REVIEW.fullmatch(line) is not None)


def wanted_rows(rows: Sequence[Mapping[str, Any]], prefix: str) -> List[Mapping[str, Any]]:
    """The rows tickets_from would make a section of, once each: what to read comments and projects for."""
    found, seen = [], set()
    for row in rows:
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        carried = any(name in LABELS for name in label_names(row)) and row.get("status") == IN_REVIEW
        if carried and identifier.startswith(prefix + "-") and issue_id and issue_id not in seen and is_ticket_name(row.get("identifier"), prefix):
            seen.add(issue_id)
            found.append(row)
    return found


def tickets_from(rows: Sequence[Mapping[str, Any]], comments: Mapping[str, Answer],
                 project_names: Mapping[str, str], prefix: str) -> Tuple[List[Ticket], int]:
    """(tickets, rows that could not be one), longest-waiting first once their stays are stamped on (stays.stamped).

    A row not carrying one of the two labels, not In Review (W-J22), or outside the registered ticket prefix, is not
    shown and not counted. A row with no id or identifier, or one whose identifier is not a ticket name (wellformed.is_ticket_name), is
    counted: it is not guessed at."""
    found: List[Ticket] = []
    unreadable = 0
    seen = set()
    for row in rows:
        carried = [LABELS[name] for name in label_names(row) if name in LABELS]
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        if not carried or row.get("status") != IN_REVIEW or (identifier and not identifier.startswith(prefix + "-")):
            continue
        if not identifier or not issue_id or not is_ticket_name(row.get("identifier"), prefix):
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
            id=issue_id, identifier=identifier, title=words(row.get("title")) or identifier, round=round_,
            project_id=project_id, project=project_names.get(project_id, "") if project_id else "",
            summary=summary_of(row.get("description")),
            what_to_try=what_to_try(listed), review=review(listed) if round_ == SECOND else "",
            comments_problem=answer.problem if answer is not None and not answer.ok else
            ("" if answer is not None else "its comments were not read"),
            older_unread=len(listed) >= COMMENTS_READ and not what_to_try(listed),
            both_labels=len(set(carried)) > 1, sent_notes=tuple(comments_module.sent_notes(listed, round_))))
    found.sort(key=lambda one: (one.waiting_since is None, one.waiting_since or 0.0, one.identifier))
    return found, unreadable


def blockers_of(row: Mapping[str, Any]) -> Tuple[int, str]:
    """(open blockers, the one named) as the list row's `blockerAttention` says them; (0, "") for what is not a count of them."""
    attention = row.get("blockerAttention")
    if not isinstance(attention, Mapping):
        return 0, ""
    count = attention.get("unresolvedBlockerCount")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return 0, ""
    # Only a blocked-by link is a ticket it waits on: an open child counts too ("active_child"), and the press starts such a ticket. A row
    # that gives no reason at all is taken as a dependency.
    if "reason" in attention and attention.get("reason") != "active_dependency":
        return 0, ""
    return count, ticket_name(attention.get("sampleBlockerIdentifier"))


def start_tickets_from(rows: Sequence[Mapping[str, Any]], project_names: Mapping[str, str], prefix: str,
                       taken: Collection[str]) -> Tuple[List[Ticket], int]:
    """(the tickets waiting for Start, rows that could not be one): the rows of the Backlog's list (W-J22) still in the Backlog, once each,
    in the registered ticket prefix. A ticket in `taken` (already waiting in a QA round) is not drawn a second time. Their comments are not
    read: the section shows what the row says (title, summary, its open blocker)."""
    found: List[Ticket] = []
    unreadable, seen = 0, set(taken)
    for row in rows:
        identifier, issue_id = _text(row.get("identifier")), _text(row.get("id"))
        if row.get("status") != BACKLOG or (identifier and not identifier.startswith(prefix + "-")):
            continue
        if not identifier or not issue_id or not is_ticket_name(row.get("identifier"), prefix):
            unreadable += 1
            continue
        if issue_id in seen:
            continue
        seen.add(issue_id)
        project_id = _text(row.get("projectId"))
        count, named = blockers_of(row)
        found.append(Ticket(id=issue_id, identifier=identifier, title=words(row.get("title")) or identifier, round=START,
                            project_id=project_id, project=project_names.get(project_id, "") if project_id else "",
                            summary=summary_of(row.get("description")), blockers=count, blocker=named))
    return found, unreadable


def dropped_count(dropped: Sequence[Tuple[str, str]], prefix: str) -> int:
    """How many of the ticket rows the board's answers left out (Answer.dropped: (id, identifier)) may be this project's: each once, and
    not one whose identifier says it is of another ticket prefix."""
    return len({one for one in dropped if not (one[1].strip() and not one[1].strip().startswith(prefix + "-"))})


# Agents whose stamps are this close are one sync: a sync stamps every agent of the package together, a few seconds apart.
SYNC_WINDOW_S = 60


def framework_of(agents: Sequence[Any]) -> Tuple[str, Tuple[str, ...]]:
    """(the board's framework commit, the agents not in the last sync).

    The commit is that of the agents stamped last (`metadata.stamped_at`); agents stamped within SYNC_WINDOW_S of the
    latest stamp are the sync. An agent with an earlier stamp, or with a commit and no stamp while another is stamped,
    was not in it: it is named and not counted. An agent with no framework commit is the project's own and is ignored.
    Within the sync the commit is the one of the agent stamped last, by name among equals. ("", ()) when none has one."""
    carrying = []
    for agent in agents:
        meta = agent.get("metadata") if isinstance(agent, Mapping) else None
        commit = _text(meta.get("framework_commit")) if isinstance(meta, Mapping) else ""
        if commit:
            carrying.append((parse_time(meta.get("stamped_at")), _text(agent.get("name")) or "an agent without a name", commit))
    if not carrying:
        return "", ()
    stamps = [stamp for stamp, _, _ in carrying if stamp is not None]
    latest = max(stamps) if stamps else None
    counted, late = [], []
    for stamp, name, commit in carrying:
        in_sync = latest is None or (stamp is not None and latest - stamp < SYNC_WINDOW_S)
        (counted if in_sync else late).append((stamp or 0.0, name, commit))
    return max(counted)[2], tuple(sorted(name for _, name, _ in late))


@dataclass(frozen=True)
class Accepted:
    """A ticket the board shows as accepted (see accepted.py), as the store keeps it: what the status page lists."""
    identifier: str
    title: str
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
    labels_at: float = 0.0                    # when `labels` was last asked of the board
    agents: Mapping[str, str] = field(default_factory=dict)       # agent name -> id
    planning: Tuple[Any, ...] = ()            # the planning tickets (planning.PlanningTicket)
    planning_project_id: str = ""             # the id of the board project named in the registration; "" while not known
    planning_problem: str = ""                # why the planning tickets could not be shown
    framework_late: Tuple[str, ...] = ()      # agents with a framework commit that were not in the board's last sync

    def to_json(self) -> str:
        data = asdict(self)
        data["tickets"] = [ticket.to_dict() for ticket in self.tickets]
        data["planning"] = [one.to_dict() for one in self.planning]
        return json.dumps(data)

    @classmethod
    def from_json(cls, text: str) -> "Snapshot":
        data = as_kept(text)                      # a list kept before the cleaning (wellformed.py) may hold half of a character: it is no list
        data.pop("lead_asked_at", None)           # a field an older version kept and this one does not
        if any("stay_began" not in one for one in list(data["tickets"]) + list(data.get("planning") or ())):
            raise KeyError("stay_began")          # a list kept before W-H10: no ticket in it says which stay it is, so it is no list
        if isinstance(data, dict) and {one.name for one in fields(cls)} - data.keys():
            data["labels_at"] = 0.0               # written by an older version: its label map is asked again on the first read
        from .planning import PlanningTicket     # planning reads this module, so it is not imported at the top
        data["tickets"] = tuple(Ticket.from_dict(one) for one in data["tickets"])
        data["framework_late"] = tuple(data.get("framework_late") or ())
        data["planning"] = tuple(PlanningTicket.from_dict(one) for one in data.get("planning") or ())
        return cls(**data)


def snapshot_of(body: Optional[str]) -> Optional[Snapshot]:
    """The kept list, or None when there is none or what is kept is in a format this code does not know.
    An unreadable list is no list: the page says the board has not been read, and the next read replaces it."""
    if body is None:
        return None
    try:
        return Snapshot.from_json(body)
    except (ValueError, RecursionError, TypeError, KeyError, AttributeError):
        return None
