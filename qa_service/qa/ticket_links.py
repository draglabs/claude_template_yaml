"""W-J7: what a ticket identifier in the board's text links to. One function decides (`target`), from what the service already keeps, and
the Markdown renderer (markdown.py) is the one place that draws the link. Decides only: no request, no file, no clock; the kept lists are
handed in (`index_of`), and `Lazy` builds the index only when a text holds an identifier.

- **An identifier** is the project's own ticket prefix, a dash and a number as the board writes one: 1 to 9 digits, no leading zero
  (`<PREFIX>-12`; not `<PREFIX>-012`, `<PREFIX>-0`, the prefix in another case, `<PREFIX>-1.2`). Case-exact. Where it stands alone in a
  text is the renderer's rule.
- **Its target**, by what is kept: an OPEN ticket the service keeps (the kept open list, and the waiting and planning lists for one the open
  list does not hold yet) is its card, on the tab it is in (`card=<identifier>`); a CLOSED ticket the kept Archive holds is the Archive of
  its tab, opened at it, with as many shown as reach it; any other ticket of the prefix is the ticket on the registered board, in a new tab.
  Never a board call per identifier: the index is built once per page from the kept lists, each lookup is a dict's.
- **Every address is the service's own:** a card's and the Archive's are built by `tabs.address` from the kept ticket's identifier and
  the kept tab, with the page's phase only when it is a kept goal's id (`phases.chosen`); the board's is `board.issue_url` under the
  registration's board address, passed by `text.link_target`. In the bubble's window a link into the view goes to the full page
  (`top`: drawn with `target="_top"`, as the window's other links to the full page are).
"""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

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
    """What the kept lists say of each identifier: open -> (its tab, the kept identifier); closed -> (tab, the Archive key, how many to show,
    the kept identifier). `phase` is a kept goal's id or ""; `framed` is the bubble's window."""
    open: Mapping[str, Tuple[str, str]] = field(default_factory=dict)
    closed: Mapping[str, Tuple[str, str, int, str]] = field(default_factory=dict)
    framed: bool = False
    phase: str = ""


def index_of(open_kept: Any, snapshot: Any, archive_kept: Optional[archive.Kept], framed: bool = False, phase: Any = "") -> Index:
    """The index of one page, from the kept open list (`lanes.Kept`, or None), the kept waiting and planning lists (`waiting.Snapshot`, or
    None) and the kept Archive (`archive.Kept`, or None)."""
    from . import phases            # here: phases reads lanes, which reads this module
    opened: Dict[str, Tuple[str, str]] = {}
    planning_project = snapshot.planning_project_id if snapshot is not None else ""
    for one in open_kept.tickets if open_kept is not None else ():
        opened.setdefault(one.identifier, (one.tab, one.identifier))
    if snapshot is not None:
        for one in snapshot.tickets:
            tab = tab_rules.tab_of(one.project_id, one.project or snapshot.projects.get(one.project_id, ""), planning_project)
            opened.setdefault(one.identifier, (tab, one.identifier))
        for one in snapshot.planning:
            opened.setdefault(one.identifier, (tab_rules.PLANNING_TAB, one.identifier))
    closed: Dict[str, Tuple[str, str, int, str]] = {}
    if archive_kept is not None:
        names = dict(archive_kept.projects)
        if snapshot is not None:
            names.update(snapshot.projects)
        place: Dict[str, int] = {}
        for entry in archive_kept.entries:              # newest accepted first, as the Archive shows them
            tab = archive.tab_of(entry, names, planning_project)
            at = place.get(tab, 0)
            place[tab] = at + 1
            shown = min(archive.LIST_BOUND, (at // archive.PAGE + 1) * archive.PAGE)
            closed.setdefault(entry.identifier, (tab, entry.key, shown, entry.identifier))
    return Index(open=opened, closed=closed, framed=bool(framed), phase=phases.chosen(phase, open_kept))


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
            tab, kept = found
            return Link(tab_rules.address(tab, False, extra=(("card", kept),), phase=index.phase), True, index.framed)
        shut = index.closed.get(identifier)
        if shut is not None:
            tab, key, shown, kept = shut
            return Link(tab_rules.address(tab, False, key, sub=archive.SUB_ARCHIVE, extra=(("shown", str(shown)), ("open", kept)),
                                          phase=index.phase), True, index.framed)
    return _board_link(identifier, board, prefix)
