"""W-J6: a card names its phase, and the board can be narrowed to one. Decides only: no request, no file, no clock.

- **The phase** of a ticket is its Paperclip goal, whose title is the planning folder's name (the spec, §"A card names its phase"). It is
  read from what W-J4 already keeps (`lanes.Kept`: each kept open ticket's `goal`, and the company's goals, at most `lanes.GOALS_MAX`):
  no read is added. A ticket with no goal, a goal that is not among the kept goals, or no row in the kept open list, has no phase, and
  nothing is drawn for it: no placeholder. With no ticket carrying a kept goal the page is as it was before this item.
- **The filter** is a kept goal's id in the address (`phase=<id>`). What a request asks for is only compared with the kept goals' ids
  (`chosen`): an id that is none of them (forged, stale, another company's: those are never kept) is no filter, the whole board is
  shown with one sentence saying so, and the asked value is put nowhere: not in the page, an address it builds, a form or a header.
- **Narrowed,** the board is drawn as if the phase's open tickets were the only ones: the sections of the stacked list, the cards, the
  lanes' and the head's counts, the tabs and their numbers (every tab's number counts the phase), the default tab and the open card.
  What belongs to no ticket stays: the Planning tab and its New Ticket box, the notes on tickets that are no longer waiting, the
  Archive (which shows every closed ticket: the filter is the board's), what was tested, the flags.
- **The control** (plain links, so it works with script off and each choice is an address) is drawn where the board's head is, on
  every tab and in both layouts, only when an open ticket carries a kept goal, the board is narrowed, or the kept goals were cut at
  their bound while a ticket carries a goal that was not kept. It lists the phases open tickets carry, each with how many, and the
  chosen one even when none does now. Narrowed, the page says how many tickets the phase has and no other number: its version is
  the phase's, so nothing it says may depend on a ticket outside it.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from . import lanes, tabs as tab_rules

PARAM = "phase"
NOT_KNOWN = "The phase this address asks for is not one this board knows, so the whole board is shown."
# Said where the phases are chosen when the kept goals are at their bound: the board may hold more (as a full open list is said).
CUT = "The board has %d goals or more, and only %d are kept: a ticket whose phase is not among them shows none. %s listed here."


def chosen(asked: Any, kept: Optional[lanes.Kept]) -> str:
    """The goal id asked for when it is one of the kept goals (the registration's company's); "" otherwise. Only ever compared."""
    if not isinstance(asked, str) or not asked or kept is None:
        return ""
    return asked if any(goal_id == asked for goal_id, _ in kept.goals) else ""


def asked_unknown(asked: Any, phase: str) -> bool:
    """A filter was asked for (any non-empty value) and is no kept goal."""
    return bool(asked) and not phase


def goal_of(kept: Optional[lanes.Kept]) -> Dict[str, str]:
    """Ticket id -> the id of its goal, for the kept open tickets whose goal is a kept goal."""
    if kept is None:
        return {}
    titles = dict(kept.goals)
    return {one.id: one.goal for one in kept.tickets if one.goal and one.goal in titles}


def titles_of(kept: Optional[lanes.Kept]) -> Dict[str, str]:
    """Ticket id -> its phase's title (the goal's kept title), for the tickets that have a phase: what a card and a section draw."""
    if kept is None:
        return {}
    titles = dict(kept.goals)
    return {ticket_id: titles[goal_id] for ticket_id, goal_id in goal_of(kept).items()}


def in_phase(ticket_ids: Iterable[str], kept: Optional[lanes.Kept], phase: str) -> set:
    goals = goal_of(kept)
    return {one for one in ticket_ids if goals.get(one) == phase}


def part(ticket_ids: Iterable[str], kept: Optional[lanes.Kept], phase: str, asked: Any, tab: str, framed: bool,
         sub: str, tags: str = "") -> Optional[Dict[str, Any]]:
    """What the board's head draws of the phases, or None when nothing is (no ticket with a kept goal, no filter asked). `ticket_ids`:
    every open ticket the board draws a card for (its sections' and the kept open list's), un-narrowed; `tab` and `sub`: where the
    page is, which the control's links keep, as they keep the lanes' filter (`tags`, W-J23)."""
    ids = set(ticket_ids)
    goals = goal_of(kept)
    titles = dict(kept.goals) if kept is not None else {}
    carried = Counter(goals[one] for one in ids if one in goals)
    cut = kept is not None and len(kept.goals) >= lanes.GOALS_MAX
    beyond = cut and any(one.goal and one.goal not in titles for one in kept.tickets if one.id in ids)
    unknown = asked_unknown(asked, phase)
    if not carried and not phase and not beyond and not unknown:
        return None
    control = None
    if carried or phase or beyond:
        listed = sorted(set(carried) | ({phase} if phase else set()), key=lambda one: (titles[one].casefold(), one))
        control = {
            "all": {"href": tab_rules.address(tab, framed, sub=sub, tags=tags), "current": not phase, "count": len(ids)},
            "choices": [{"title": titles[one], "count": carried.get(one, 0), "current": one == phase,
                         "href": tab_rules.address(tab, framed, sub=sub, phase=one, tags=tags)} for one in listed],
            "cut": CUT % (lanes.GOALS_MAX, lanes.GOALS_MAX, "1 phase is" if len(listed) == 1 else "%d phases are" % len(listed))
            if cut else ""}
    narrowed = None
    if phase:
        narrowed = {"title": titles[phase], "shown": carried.get(phase, 0), "widen": tab_rules.address(tab, framed, sub=sub, tags=tags)}
    return {"id": phase, "unknown": NOT_KNOWN if unknown else "", "control": control, "narrowed": narrowed}


def narrow_entries(entries: Sequence[Mapping[str, Any]], keep: set) -> List[Mapping[str, Any]]:
    return [one for one in entries if one["ticket"].id in keep]
