"""Feature switches: work merged and not yet accepted ships behind one, off, per project (FWADR-049 decision 4a).

The service has no dev instance, so a switch is turned on and off on the running service, from the settings page, by
a presser, with no deploy and no restart. `SWITCHES` is the one list of every switch; `is_on` is the one call a
feature asks. A name that is not on the list is a programming error, raised at once: it is never "off".

A switch's state is the project's own, in its store (`feature_switches`), and is read on every call: nothing is kept
across requests here or in the app. A switch is removed from the list, with its branches and its off-state tests,
once its feature is accepted. How to add one and build behind it: the README, "Feature switches".
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Iterable, List, Optional

from .lanes_page import WIDE_PX     # W-J5: the width the lanes are drawn from, said in the switch's sentence

if TYPE_CHECKING:
    from .registry import Project

log = logging.getLogger("qa")

NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
ITEM = re.compile(r"W-[A-Z0-9]+")
ON, OFF = "on", "off"


@dataclass(frozen=True)
class Switch:
    name: str           # what the code asks for and the form sends: lower-case letters, digits and -
    sentence: str       # what a presser reads on the settings page: what the feature does when it is on
    item: str           # the W-item that added it
    added: str          # the date it was added, YYYY-MM-DD


# The one list. Empty while no feature is waiting for acceptance.
SWITCHES: tuple = (
    Switch("self-refresh", "Keeps the open view current by itself: while it is in front it asks this service for changes on a timer, "
           "the service reads the board again only while some page asks, and what changed is drawn in place without touching what "
           "anyone is typing.", "W-H7", "2026-12-04"),
    Switch("archive", "Gives each tab of the view an Archive beside its waiting tickets: that board project's closed tickets, the most "
           "recently accepted first, ten at a time as the list is scrolled, each with its rundown when opened and a note box whose Send "
           "to team posts the note on the closed ticket.", "W-H11", "2026-12-04"),
    Switch("start-press", "Shows each ticket that carries fdr_start in a stage Not started in its project's tab, with a Start button: the "
           "press posts his notes under the line Start, clears fdr_start, and sets the ticket in progress, or, while it waits on an open "
           "blocker, leaves it to begin by itself when that one closes.", "W-J1", "2026-12-10"),
    Switch("lanes", "The six-lane board: draws each tab's open tickets, labelled or not, as cards in six lanes (Not started, Blocked, "
           "In progress, QA, In review, Acceptance) on a window at least %d pixels wide; a card opens its ticket's section in a panel. "
           "Narrower, and in the bubble's window, the page is the stacked list as before. Each refresh of the view reads the company's "
           "open tickets in one list and its goals in one more." % WIDE_PX, "W-J4", "2026-12-10"),
)


class UndeclaredSwitch(LookupError):
    """A name that is not on the list was asked for: a fault in the code, never an answer of "off"."""


def check(listed: Iterable[Switch]) -> None:
    """Raises ValueError when an entry is not well formed or a name is declared twice."""
    seen = set()
    for one in listed:
        if not isinstance(one, Switch):
            raise ValueError("a feature switch must be a Switch: %r" % (one,))
        if not (isinstance(one.name, str) and NAME.fullmatch(one.name)):
            raise ValueError("feature switch %r: a name is lower-case letters, digits and -" % (one.name,))
        if one.name in seen:
            raise ValueError("feature switch %s is declared twice" % one.name)
        seen.add(one.name)
        if not (isinstance(one.sentence, str) and one.sentence.strip()):
            raise ValueError("feature switch %s needs a sentence for the settings page" % one.name)
        if not (isinstance(one.item, str) and ITEM.fullmatch(one.item)):
            raise ValueError("feature switch %s: the item that added it is a W-item id, such as W-H5" % one.name)
        try:
            date.fromisoformat(one.added)
        except (TypeError, ValueError):
            raise ValueError("feature switch %s: the date it was added is YYYY-MM-DD" % one.name) from None


check(SWITCHES)


def names() -> List[str]:
    """The declared names, read from the list as it is now (a test may declare one for its length)."""
    return [one.name for one in SWITCHES]


def find(name: str) -> Optional[Switch]:
    """The switch of this name, or None: for a form, whose name is input, not code."""
    return next((one for one in SWITCHES if one.name == name), None)


def is_on(project: "Project", name: str) -> bool:
    """Whether this switch is on for this project now, read from its store. Off until a presser switches it on.
    Raises UndeclaredSwitch, after logging the name, when the name is not on the list."""
    if find(name) is None:
        log.error("feature switch %s was asked for and is not on the list (qa/switches.py)", ascii(name))
        raise UndeclaredSwitch("feature switch %s is not on the list in qa/switches.py" % ascii(name))
    return project.store.switch_on(name)


def listing(project: "Project") -> List[dict]:
    """The settings page's rows: each declared switch, its sentence and its state. A stored name not on the list is not shown."""
    stored = project.store.switch_states()
    return [{"name": one.name, "sentence": one.sentence, "item": one.item, "added": one.added, "on": stored.get(one.name, False)}
            for one in SWITCHES]


def record_text(name: str, on: bool) -> str:
    """The record's line for a change: which switch and to what."""
    return "feature switch %s: %s" % (name, ON if on else OFF)
