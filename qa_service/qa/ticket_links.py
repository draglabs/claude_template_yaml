"""W-J7: what a ticket identifier in the board's text links to. One function decides (`target`), from what the service already keeps, and
the Markdown renderer (markdown.py) is the one place that draws the link. Decides only: no request, no file, no clock; the kept lists are
handed in (`index_of`), and `Lazy` builds the index only when a text holds an identifier.

- **An identifier** is the project's own ticket prefix, a dash and a number as the board writes one: 1 to 9 digits, no leading zero
  (`<PREFIX>-12`; not `<PREFIX>-012`, `<PREFIX>-0`, the prefix in another case, `<PREFIX>-1.2`). Case-exact. Where it stands alone in a
  text is the renderer's rule.
- **Its target**, by what is kept: an open ticket the page draws a SECTION for (a waiting round, a planning section, a team round, a
  pressed ticket's: `view.link_sections`, the page's own rule, handed in; an Ask the team round's is drawn only as the wide page's
  panel, so it is none for a link, ruled 2026-12-11) is its card, on the tab the section is in (`card=<identifier>`);
  an open ticket with no section (an ordinary card of the team's) is the ticket on the registered board, in a new tab, as one that is
  not kept is; a CLOSED ticket the kept Archive holds is the Archive of its tab, opened at it, with as many shown as reach it; any other
  ticket of the prefix is the ticket on the board. Never a board call per identifier: the index is built once per page from the kept
  lists, each lookup is a dict's.
- **The page's phase** (W-J6) is kept in a link to a card only when that ticket is IN the phase: a link to any other leaves the
  narrowing, so the page it leads to shows the ticket. The Archive shows every closed ticket whatever the phase: its link keeps it.
- **Every address is the service's own:** a card's and the Archive's are built by `tabs.address` from the kept ticket's identifier and
  its section's tab, with the page's phase only when it is a kept goal's id (`phases.chosen`); the board's is `board.issue_url` under the
  registration's board address, passed by `text.link_target`. In the bubble's window a link into the view goes to the full page
  (`top`: drawn with `target="_top"`, as the window's other links to the full page are).
"""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, Mapping, Optional, Tuple

from . import archive, tabs as tab_rules
from . import text as address_rule
from .board import issue_url

# The number as the board writes it: no leading zero, at most 9 digits.
NUMBER = r"[1-9][0-9]{0,8}"
# The most identifiers one text draws as links; past it they are text. A planning ticket's closing comment names a few dozen at most.
MAX_LINKS = 100


@functools.lru_cache(maxsize=16)
def pattern(prefix: str) -> "re.Pattern[str]":
    """An identifier of this prefix, wherever it is in a text (the renderer decides whether it stands alone)."""
    return re.compile(re.escape(prefix) + "-" + NUMBER)


def is_identifier(value: Any, prefix: Any) -> bool:
    """Whether `value` is exactly an identifier of this board's prefix."""
    return isinstance(value, str) and isinstance(prefix, str) and bool(prefix) and pattern(prefix).fullmatch(value) is not None


@dataclass(frozen=True)
class Link:
    href: str
    view: bool          # a place in this view (a card, the Archive): drawn with no new tab; else the ticket on the board, in a new tab
    top: bool = False   # in the bubble's window: the full page, `target="_top"`


@dataclass(frozen=True)
class Index:
    """What the kept lists say of each identifier: `open` -> (its section's tab, whether it is in the page's phase), for an open ticket
    with a section; `team`: the open tickets with none; `closed` -> (tab, the Archive key, how many to show). `phase` is a kept goal's
    id or ""; `framed` is the bubble's window."""
    open: Mapping[str, Tuple[str, bool]] = field(default_factory=dict)
    closed: Mapping[str, Tuple[str, str, int]] = field(default_factory=dict)
    team: FrozenSet[str] = frozenset()
    framed: bool = False
    phase: str = ""


def index_of(open_kept: Any, archive_kept: Optional[archive.Kept], sections: Mapping[str, Tuple[str, str]],
             projects: Optional[Mapping[str, str]] = None, planning_project: str = "", framed: bool = False, phase: Any = "") -> Index:
    """The index of one page, from the kept open list (`lanes.Kept`, or None), the kept Archive (`archive.Kept`, or None) and the
    sections the page draws (`view.link_sections`: ticket id -> (identifier, tab)). `projects` (the board's project names as the kept
    waiting list has them) and `planning_project` place a closed ticket in its tab, as the Archive does."""
    from . import phases            # here: phases reads lanes, which reads this module
    chosen = phases.chosen(phase, open_kept)
    goals = phases.goal_of(open_kept) if chosen else {}
    opened = {identifier: (tab, bool(chosen) and goals.get(ticket) == chosen) for ticket, (identifier, tab) in sections.items()}
    team = frozenset(one.identifier for one in open_kept.tickets if one.identifier not in opened) if open_kept is not None else frozenset()
    closed: Dict[str, Tuple[str, str, int]] = {}
    if archive_kept is not None:
        names = dict(archive_kept.projects)
        names.update(projects or {})
        place: Dict[str, int] = {}
        for entry in archive_kept.entries:              # newest accepted first, as the Archive shows them
            tab = archive.tab_of(entry, names, planning_project)
            at = place.get(tab, 0)
            place[tab] = at + 1
            shown = min(archive.LIST_BOUND, (at // archive.PAGE + 1) * archive.PAGE)
            closed.setdefault(entry.identifier, (tab, entry.key, shown))
    return Index(open=opened, closed=closed, team=team, framed=bool(framed), phase=chosen)


class Lazy:
    """An index built on first use, once: a page whose texts hold no identifier reads nothing for it."""

    def __init__(self, build: Callable[[], Optional[Index]]):
        self._build, self._built, self._index = build, False, None

    def get(self) -> Optional[Index]:
        if not self._built:
            self._index, self._built = self._build(), True
        return self._index


def _board_link(identifier: str, board: str, prefix: str) -> Optional[Link]:
    url = issue_url(board, prefix, identifier)
    found = address_rule.link_target(url[len(board):], board) if board and url.startswith(board + "/") else ""
    return Link(found, False) if found else None


def target(identifier: Any, index: Any, board: str, prefix: str) -> Optional[Link]:
    """THE rule: where an identifier of this board leads, or None when it is not one (then it is text). `index` is an Index, a Lazy or
    None (no kept lists: the board). `board` is the board's address without `/api`."""
    if not is_identifier(identifier, prefix):
        return None
    if isinstance(index, Lazy):
        index = index.get()
    if isinstance(index, Index):
        found = index.open.get(identifier)
        if found is not None:
            tab, in_phase = found
            return Link(tab_rules.address(tab, False, extra=(("card", identifier),), phase=index.phase if in_phase else ""), True,
                        index.framed)
        shut = index.closed.get(identifier) if identifier not in index.team else None
        if shut is not None:
            tab, key, shown = shut
            return Link(tab_rules.address(tab, False, key, sub=archive.SUB_ARCHIVE, extra=(("shown", str(shown)), ("open", identifier)),
                                          phase=index.phase), True, index.framed)
    return _board_link(identifier, board, prefix)
