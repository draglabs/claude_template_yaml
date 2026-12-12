"""A ticket's stay under a waiting label: which stay of a ticket a press belongs to (W-H10).

Decides only: no request, no file, no clock. The store keeps the stays (`stays` table) and applies these rules in its transactions.

A stay is the service's own first sighting of a ticket carrying a waiting label (fdr_qa_1, fdr_qa_2, fdr_question), kept in the
project's store, and it lasts until the ticket is seen without that label. Its identity is the time of that first sighting
(`began_at`, the service's clock), which nothing on the ticket moves: not a comment, not a note, not the press's own comment.

- Seen with the label: a complete read of the label's list (a board read) that lists it. A first sighting opens a stay.
- Seen without it: a complete read of the label's list that does not list it; the board accepting a press's update, which takes the
  label off; a read of the ticket alone (a press's re-read, a settle, a finish, the read of a pressed ticket that has left the lists)
  that finds the label gone. That ends the stay.
- A stay also ends when the board says the ticket entered the round again: the row's `blockedTransitionAt` is set and is not the one
  the stay was first seen with (board time compared with board time; a stay first seen with none ends at the first one set). A null
  `blockedTransitionAt` (the board nulls it when a comment wakes the holder) says nothing. This catches a ticket that left and came
  back between two reads, which no read saw without the label.
- A read that began before a stay ended never opens one from what it saw: what it listed is older than the end.

What a person is shown as the time a ticket has waited is the board's `blockedTransitionAt` the stay was first seen with; else, as "at
least", the row's `updatedAt` as it stood at the first sighting (kept with the stay, never later than the sighting; a stay kept before
W-H12 has none and counts from the sighting). That is a duration, never an identity.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from .presses import BACKLOG, IN_REVIEW          # the board's statuses, named once (presses.py)
from .times import parse_time

QA_LABELS = ("fdr_qa_1", "fdr_qa_2")
PLANNING_LABEL = "fdr_question"
LABELS = QA_LABELS + (PLANNING_LABEL,)
# W-J1, W-J22: a ticket in the Backlog has stays as one carrying a waiting label does, under this name (no label: its status), from a read
# that read the Backlog's list; a row of that list counts only while its status is still `backlog`.
START_STOP = BACKLOG
# What a round's ticket waits at: the label its press takes off (presses.KINDS[...].remove), or the Backlog for Start.
LABEL_OF_ROUND = {"1": "fdr_qa_1", "2": "fdr_qa_2", "planning": PLANNING_LABEL, "start": START_STOP}
ROUND_OF_LABEL = {label: round_ for round_, label in LABEL_OF_ROUND.items()}


class Stay(NamedTuple):
    began_at: float                  # the service's first sighting: the stay's identity
    blocked: Optional[float]         # the row's blockedTransitionAt when the stay was first seen; None when it had none
    ended_at: Optional[float]        # when it was seen without the label; None while it lasts
    updated: Optional[float] = None  # the row's updatedAt at the first sighting; None when it had none or the stay is from before W-H12

    @property
    def waited_from(self) -> float:
        """What a person is shown the waiting time from: the board's blocked time where the stay has one, else the row's updatedAt at the
        first sighting, never later than the sighting itself (a comment between the read's start and its answer moves updatedAt)."""
        if self.blocked:
            return self.blocked
        return min(self.updated, self.began_at) if self.updated is not None else self.began_at

    @property
    def at_least(self) -> bool:
        """Whether the waiting time shown is a lower bound: with no blocked time the board does not say when the ticket began waiting."""
        return not self.blocked


@dataclass(frozen=True)
class Sighting:
    """One ticket listed with one label by a read: its blocked time, and the stay the code before W-H10 would have recorded a press under
    (`blockedTransitionAt`, else `updatedAt`), which is read only to carry an existing store over; and its `updatedAt`, kept with a stay it
    opens for the waiting time shown."""
    ticket: str
    label: str
    blocked: Optional[float]
    old_since: float
    updated: Optional[float] = None


@dataclass
class Seen:
    """What one board read saw of the waiting labels: every ticket it listed with one, and the labels whose list it read in full.
    `confirmed`: the labels whose ids the read had from the board itself; only their lists may end stays when empty (a kept id of a
    label made again on the board finds nothing, and that is not "nothing carries it")."""
    sightings: List[Sighting]
    complete: Set[str]
    confirmed: Set[str] = field(default_factory=set)

    def listed(self, label: str) -> Set[str]:
        return {one.ticket for one in self.sightings if one.label == label}

    def labels(self) -> Tuple[str, ...]:
        """The labels this read can speak for: the waiting ones, and the Backlog when its list was read."""
        return LABELS + ((START_STOP,) if START_STOP in self.complete else ())

    def may_end(self, label: str) -> bool:
        """Whether this read can say a ticket missing from the label's list does not carry it."""
        return label in self.complete and (label in self.confirmed or bool(self.listed(label)))


def blocked_of(row: Mapping[str, Any]) -> Optional[float]:
    return parse_time(row.get("blockedTransitionAt")) if isinstance(row, Mapping) else None


def _old_since(row: Mapping[str, Any]) -> float:
    """The removed rule (W-H10): kept only so a store written before it can be carried over."""
    return parse_time(row.get("blockedTransitionAt")) or parse_time(row.get("updatedAt")) or 0.0


def _names(row: Mapping[str, Any]) -> List[str]:
    found = row.get("labels")
    if not isinstance(found, list):
        return []
    return [one["name"].strip() for one in found if isinstance(one, Mapping) and isinstance(one.get("name"), str)]


def seen_in(rows_by_label: Mapping[str, Sequence[Mapping[str, Any]]], prefix: str, confirmed: Set[str]) -> Seen:
    """What a read saw, from the lists it read (label name -> the rows the board answered, each list complete: a list too large to
    read fails the read). A row counts for each waiting label it carries itself, whatever list it came in (fdr_qa_1 and fdr_qa_2 only
    In Review, W-J22), and a row of the Backlog's list (START_STOP) while it is in the Backlog. Rows of another ticket prefix are not this
    project's."""
    sightings: Dict[Tuple[str, str], Sighting] = {}
    wanted = LABELS
    for rows in rows_by_label.values():
        for row in rows:
            ticket, identifier = row.get("id"), row.get("identifier")
            if not isinstance(ticket, str) or not ticket.strip():
                continue
            if isinstance(identifier, str) and identifier.strip() and not identifier.strip().startswith(prefix + "-"):
                continue
            stops = _names(row) + ([START_STOP] if START_STOP in rows_by_label and row.get("status") == START_STOP else [])
            for label in stops:
                if label == START_STOP and (ticket.strip(), label) not in sightings:
                    sightings[(ticket.strip(), label)] = Sighting(ticket.strip(), label, None, _old_since(row), parse_time(row.get("updatedAt")))
                    continue
                if label in QA_LABELS and row.get("status") != IN_REVIEW:
                    continue            # W-J22: a QA round's ticket waits for him only In Review (waiting.tickets_from): its stay too
                if label in wanted and (ticket.strip(), label) not in sightings:
                    sightings[(ticket.strip(), label)] = Sighting(ticket.strip(), label, blocked_of(row), _old_since(row),
                                                                    parse_time(row.get("updatedAt")))
    return Seen(list(sightings.values()), set(rows_by_label), set(confirmed))


def renewed(kept: Optional[float], blocked: Optional[float]) -> bool:
    """Whether the board says the ticket entered the round again since the stay began: a blocked time that is set and is not the one
    the stay was first seen with (none, for a stay first seen without one). A null blocked time says nothing."""
    return blocked is not None and blocked != kept


def of_another_stay(press_since: float, latest: Optional[Stay], row: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether a press belongs to a stay before the ticket's latest one: a stay began after it, or the fresh row says the ticket entered
    the round again (renewed). With no stay known for the ticket there is no evidence that it came back."""
    if latest is None:
        return False
    if latest.began_at != press_since:
        return latest.began_at > press_since
    return latest.ended_at is None and row is not None and renewed(latest.blocked, blocked_of(row))


def bound_on_adoption(sighting: Sighting, presses: Sequence[Any]) -> List[int]:
    """The ids of the press rows (of the sighting's ticket and the label's round, recorded before W-H10) that belong to the stay adopted
    at the first read after the upgrade. A blocked row: those recorded under its blocked time, as the old rule computed it. A row
    with none: the newest one, unless it fully landed (the label went, so the label there now came back): done with no comment-only
    state, or with the rest applied."""
    mine = sorted((one for one in presses if one.ticket == sighting.ticket and one.round == ROUND_OF_LABEL[sighting.label]),
                  key=lambda one: one.id)
    if sighting.blocked is not None:
        return [one.id for one in mine if one.since == sighting.old_since]
    if not mine:
        return []
    newest = mine[-1]
    landed = newest.state == "done" and (newest.comment_seen_at is None or newest.rest_at is not None)
    return [] if landed else [newest.id]


def stay_waited(stays: Mapping[Tuple[str, str], Stay], ticket: str, label: str) -> Tuple[Optional[float], Optional[float], bool]:
    """(the stay's identity, the time shown as when it began waiting, whether that is "at least") for a ticket listed with a label;
    (None, None, False) when none is known."""
    found = stays.get((ticket, label))
    return (found.began_at, found.waited_from, found.at_least) if found is not None else (None, None, False)


def stamped(snapshot: Any, stays: Mapping[Tuple[str, str], Stay]) -> Any:
    """The list a read made, with each ticket's stay on it (which stay it is, and the time shown as when it began waiting), longest-waiting
    first. A waiting ticket's stay is the one of its round's label; a planning ticket's, the one of fdr_question."""
    tickets = []
    for one in snapshot.tickets:
        began, waited, at_least = stay_waited(stays, one.id, LABEL_OF_ROUND[one.round])
        tickets.append(replace(one, stay_began=began, waiting_since=waited, waited_at_least=at_least))
    tickets.sort(key=lambda one: (one.waiting_since is None, one.waiting_since or 0.0, one.identifier))
    planning = []
    for one in snapshot.planning:
        began, waited, at_least = stay_waited(stays, one.id, PLANNING_LABEL)
        planning.append(replace(one, stay_began=began, since=waited or 0.0, waited_at_least=at_least))
    planning.sort(key=lambda one: (one.since == 0.0, one.since, one.identifier))
    return replace(snapshot, tickets=tuple(tickets), planning=tuple(planning))
