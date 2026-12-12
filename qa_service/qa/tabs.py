"""The view's tabs: one for each board project that has a ticket on the page, the Planning project's last.

Decides only: no request, no file, no clock. A tab goes by the board's project id, never by its name: two projects with
one name are two tabs, and a project named like Planning is not the Planning tab. A name is only what is drawn.

A tab id is the server's own word. What a request asks for is only ever looked up among the ids this page has: it is
never put into a page, an address or a header.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

PLANNING_TAB = "planning"
UNKNOWN_TAB = "unknown"
PROJECT_PREFIX = "p-"            # a board project's id, behind a prefix no reserved id starts with
UNKNOWN_WORDS = "Project not known"
PLANNING_WORDS = "Planning"


def writable_id(text: str) -> str:
    """The project id as it may be written to an address, a page or the store; "" when it cannot be (a lone surrogate).
    One rule for every place an id is kept or drawn: a ticket whose id is not writable is placed with the unknown."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return text


def tab_of(project_id: str, name: str, planning_project_id: str) -> str:
    """The tab of a ticket: the Planning tab when it is in the Planning project, the unknown tab when it has no project or
    its project has no name the board has given, else the project's own."""
    if planning_project_id and project_id == planning_project_id:
        return PLANNING_TAB
    if project_id and name and writable_id(project_id):
        return PROJECT_PREFIX + project_id
    return UNKNOWN_TAB


def asked_project(asked: str, names: Mapping[str, str], planning_project_id: str) -> Dict[str, str]:
    """The tab an address names, with its label, when it is the tab of a board project the kept list names; {} for anything else. What
    an open Archive's address adds to the row (handlers/archive.tabs_for), and all it adds on a page narrowed to a phase (view.build)."""
    project_id = asked[len(PROJECT_PREFIX):] if asked.startswith(PROJECT_PREFIX) else ""
    if project_id and names.get(project_id) and tab_of(project_id, names[project_id], planning_project_id) == asked:
        return {asked: names[project_id]}
    return {}


def tab_of_press(project_id: str, words: str, round_is_planning: bool, names: Mapping[str, str], planning_project_id: str) -> str:
    """The tab of a pressed ticket that has left the lists. A row made before the project id was kept has only the name's words:
    it is placed by the one project that name belongs to, and in the unknown tab when there is not exactly one."""
    if round_is_planning:
        return PLANNING_TAB
    if project_id:
        return tab_of(project_id, names.get(project_id, ""), planning_project_id)
    owners = [pid for pid, name in names.items() if name and name == words]
    return tab_of(owners[0], words, planning_project_id) if len(owners) == 1 else UNKNOWN_TAB


def address(tab: str, framed: bool = False, fragment: str = "", sub: str = "", extra: Sequence[Tuple[str, str]] = (), phase: str = "",
            tags: str = "") -> str:
    """The view's address for a tab, built only from an id this page has. The frame marker stays in it. `sub` is the sub-tab (W-H11: the
    Archive), the service's own word, after the tab; `phase` the board's filter (W-J6: a kept goal's id, only ever one phases.chosen
    gave); `tags` the lanes' filter (W-J23: only ever written by lane_filter.encode, its marks left readable); `extra` are further pairs
    of the service's own (the Archive's `shown` and `open`)."""
    # The frame marker comes first, as it does on every other address of the service (`?frame=1`).
    parts = ["frame=1" if framed else "", ("tab=" + quote(tab, safe="")) if tab else "", ("sub=" + quote(sub, safe="")) if sub else "",
             ("phase=" + quote(phase, safe="")) if phase else "", ("tags=" + quote(tags, safe=":;,~")) if tags else ""]
    parts += ["%s=%s" % (quote(name, safe=""), quote(value, safe="")) for name, value in extra]
    query = "&".join(part for part in parts if part)
    return "/" + ("?" + query if query else "") + ("#" + quote(fragment, safe="-_.~") if fragment else "")


def order(tabs: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The project tabs by their drawn name, then the unknown tab, then Planning last."""
    def rank(tab):
        if tab["id"] == PLANNING_TAB:
            return (2, "", "")
        if tab["id"] == UNKNOWN_TAB:
            return (1, "", "")
        return (0, tab["label"].casefold(), tab["id"])
    return sorted(tabs, key=rank)


def chosen(asked: Optional[str], ids: Sequence[str], default: str) -> str:
    """The tab to open: the asked one when this page has it, else the default. Any string is fine; none is an error."""
    return asked if isinstance(asked, str) and asked in ids else default
