"""The Archive's part of the view (W-H11), assembled from what is kept. Decides only: no request, no file, no clock; the store is read by
the caller (qa/handlers/archive.py) and handed in as values.

What a page draws of the Archive: the sub-tab row under the tab row, and, only when the Archive sub-tab is open, that tab's archived
tickets, ten at a time (`shown` more without script), each with its head, its pull requests, its rundown (when it was opened) and its
block of notes, whose button is Send to team.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import archive, lanes, pulls as pull_rules, tabs as tab_rules, view
from .board import issue_url
from .times import parse_time
from .waiting import Snapshot, how_long

if TYPE_CHECKING:
    from .registry import Registration
    from .store import ArchiveList, ArchiveRundown


@dataclass(frozen=True)
class Held:
    """What the store keeps for the Archive, as values."""
    kept: Optional["ArchiveList"]
    rundowns: Mapping[str, "ArchiveRundown"] = field(default_factory=dict)     # ticket id -> its kept rundown
    sent: Mapping[Tuple[str, str], Tuple[str, float]] = field(default_factory=dict)

    @property
    def listed(self) -> Optional[archive.Kept]:
        return archive.Kept.from_json(self.kept.body if self.kept else None)


def names_of(snapshot: Optional[Snapshot], listed: Optional[archive.Kept]) -> Tuple[Dict[str, str], str]:
    """The board project names (the waiting list's over the Archive's own) and the Planning project's id."""
    names = dict(listed.projects if listed else ())
    if snapshot is not None:
        names.update(snapshot.projects)
    return names, snapshot.planning_project_id if snapshot is not None else ""


def extra_tabs(snapshot: Optional[Snapshot], held: Held) -> Dict[str, str]:
    """The tabs the kept Archive has a ticket in, with their labels: a project with nothing waiting still has its Archive."""
    listed = held.listed
    names, planning = names_of(snapshot, listed)
    return archive.tabs_of(listed, names, planning)


def subtabs(tab: str, sub: str, framed: bool, phase: str = "") -> Dict[str, Any]:
    """The sub-tab row for the tab on view: the waiting tickets first, then the Archive. Built only from the service's own ids. W-J6:
    the board's filter (`phase`, a kept goal's id) is kept in both: the Archive shows every closed ticket, and its way back to the
    board lands on the board narrowed as it was."""
    return {"sub": sub, "tab": tab, "waiting": tab_rules.address(tab, framed, phase=phase),
            "archive": tab_rules.address(tab, framed, sub=archive.SUB_ARCHIVE, phase=phase)}


def _accepted_words(entry: archive.Entry, now: float) -> str:
    at = entry.accepted
    if at is None:
        return "When it was accepted is not known: the board gave no time for it."
    words = "Accepted" if parse_time(entry.completed_at) is not None else "Last changed (the board gave no time it was accepted)"
    return "%s %s, %s before this was drawn." % (words, view.when_words(at), how_long(max(0.0, now - at)))


def rundown_state(entry: archive.Entry, kept: Optional["ArchiveRundown"]) -> Dict[str, Any]:
    """What the opener of an archived ticket shows: its rundown read for the ticket as it is listed now; being read; why the read failed;
    or nothing yet (it is read when opened)."""
    if kept is not None and kept.read_at is not None and kept.updated_at == entry.updated_at and kept.text is not None:
        return {"state": "read", "text": kept.text, "problem": ""}
    if kept is not None and kept.asked_at is not None and (kept.tried_at is None or kept.asked_at > kept.tried_at):
        return {"state": "reading", "text": "", "problem": ""}
    if kept is not None and kept.problem and kept.tried_at is not None:
        return {"state": "failed", "text": "", "problem": kept.problem}
    return {"state": "unread", "text": "", "problem": ""}


def rundown_wanted(state: Mapping[str, Any], kept: Optional["ArchiveRundown"], now: float) -> bool:
    """Whether opening the ticket asks the board for its rundown: nothing is kept for it as listed now, or the last read failed and
    that was RUNDOWN_RETRY_S ago (a board that is failing is not asked once per open)."""
    if state["state"] == "failed":
        return kept is None or kept.tried_at is None or now - kept.tried_at >= archive.RUNDOWN_RETRY_S
    return state["state"] == "unread"


def acts_for(entry: archive.Entry, tab: str, viewer: view.Viewer, registration: "Registration", held: Held) -> Dict[str, Any]:
    """An archived ticket's block of notes: the ordinary block of a section (drafts, notes already sent, his drafts of other rounds), with
    Send to team as its button, and who sent a note from here on this closing of the ticket."""
    board = registration.board
    url = issue_url(board.base_url, board.ticket_prefix, entry.identifier)
    acts = view.acts(entry.key, "archive", entry.id, entry.identifier, archive.ROUND, None, viewer, url, (), None, tab=tab)
    sent = held.sent.get((entry.id, entry.completed_at or entry.updated_at))
    acts.update(sub=archive.SUB_ARCHIVE, says=archive.UNHELD_SAYS if entry.unheld else archive.SENDING_SAYS,
                sent_to_team={"by": sent[0], "when": view.when_words(sent[1])} if sent else None)
    return acts


def item(entry: archive.Entry, tab: str, viewer: view.Viewer, registration: "Registration", held: Held, pulls: pull_rules.Held,
         now: float, framed: bool, shown: int, opened: str, phase: str = "") -> Dict[str, Any]:
    board = registration.board
    rundown = rundown_state(entry, held.rundowns.get(entry.id))
    return {"entry": entry, "key": entry.key, "url": issue_url(board.base_url, board.ticket_prefix, entry.identifier),
            "accepted": _accepted_words(entry, now), "rundown": rundown, "open": opened == entry.identifier,
            "open_href": tab_rules.address(tab, framed, entry.key, sub=archive.SUB_ARCHIVE, extra=(("shown", str(shown)), ("open", entry.identifier)),
                                           phase=phase),
            "pulls": pull_rules.for_ticket(entry.id, entry.identifier, pulls, [repo.name for repo in registration.repos],
                                           registration.git_api_url, now),
            "acts": acts_for(entry, tab, viewer, registration, held)}


def problem_of(kept: Optional["ArchiveList"]) -> str:
    """Why the latest read of the list failed, when that is the latest try; "" otherwise."""
    return kept.problem if kept and kept.problem and (kept.read_at is None or (kept.tried_at or 0) >= kept.read_at) else ""


def closed_href(tab: str, framed: bool, entry: archive.Entry, at: int, phase: str = "") -> str:
    """The address of a closed ticket's place in its tab's Archive: opened at it, with as many shown as reach it (`at`: its place in the
    tab's whole list, from 0). The Archive's own (`item`'s open_href) for a ticket on the first ten. W-J7 adds a shared builder of this
    address (ticket_links): this is where the Complete lane switches to it."""
    shown = -(-(at + 1) // archive.PAGE) * archive.PAGE
    return tab_rules.address(tab, framed, entry.key, sub=archive.SUB_ARCHIVE, extra=(("shown", str(shown)), ("open", entry.identifier)),
                             phase=phase)


def complete(snapshot: Optional[Snapshot], kept: Optional["ArchiveList"], now: float, tab_ids: Sequence[str], framed: bool, phase: str,
             goal_titles: Mapping[str, str]) -> Dict[str, Dict[str, Any]]:
    """W-J19: each tab's Complete lane, by tab id, from the kept closed list as the Archive draws it: the tab's archive.COMPLETE newest
    closed tickets (the Archive's own order and tab rule), each with its phase when its goal is a kept goal (`goal_titles`: the lanes'
    kept goals) and when it closed in the Archive's words, its link to its place in the Archive, and the link to the whole Archive.
    Narrowed (`phase`), the phase's closed tickets, when the list keeps their goals; one kept before it did is shown whole and says so.
    Nothing here is counted, pressed or opened on the board."""
    held = Held(kept)
    listed = held.listed
    names, planning = names_of(snapshot, listed)
    goals = dict(listed.goals) if listed is not None and listed.goals is not None else None
    narrowed = bool(phase) and goals is not None
    found = {}
    for tab in tab_ids:
        mine = archive.of_tab(listed, tab, names, planning) if listed is not None else []
        shown = [(at, one) for at, one in enumerate(mine) if not narrowed or goals.get(one.id) == phase][:archive.COMPLETE]
        found[tab] = {
            "state": "list" if listed is not None else "reading", "problem": problem_of(kept),
            "fill": archive.COMPLETE_FILL_PHASE if narrowed else archive.COMPLETE_FILL,
            "every_phase": archive.EVERY_PHASE if phase and listed is not None and not narrowed else "",
            "empty": archive.EMPTY_PHASE if narrowed else archive.EMPTY,
            "archive": tab_rules.address(tab, framed, sub=archive.SUB_ARCHIVE, phase=phase),
            "cards": [{"key": one.key, "identifier": one.identifier, "title": one.title[:lanes.TITLE_MAX],
                       "phase": goal_titles.get((goals or {}).get(one.id, ""), ""), "closed": _accepted_words(one, now),
                       "href": closed_href(tab, framed, one, at, phase)} for at, one in shown]}
    return found


def entries_of(snapshot: Optional[Snapshot], held: Held, tab: str) -> List[archive.Entry]:
    listed = held.listed
    if listed is None:
        return []
    names, planning = names_of(snapshot, listed)
    return archive.of_tab(listed, tab, names, planning)


def part(registration: "Registration", snapshot: Optional[Snapshot], held: Held, viewer: view.Viewer, pulls: pull_rules.Held, now: float,
         tab: str, label: str, framed: bool, shown: int, opened: str, phase: str = "") -> Dict[str, Any]:
    """The open Archive of one tab, its first `shown` tickets."""
    kept = held.kept
    listed = held.listed
    mine = entries_of(snapshot, held, tab)
    found, more = archive.after(mine, "", shown)
    problem = problem_of(kept)
    return {"tab": tab, "label": label, "state": "list" if listed is not None else "reading", "problem": problem, "framed": framed,
            "unreadable": view.unreadable_words(listed.unreadable) if listed is not None else "",
            "age": "Read %s ago." % how_long(max(0.0, now - kept.read_at)) if kept and kept.read_at is not None else "",
            "tickets": [item(one, tab, viewer, registration, held, pulls, now, framed, shown, opened, phase) for one in found],
            "foot": foot(tab, found, mine[len(found)].key if more else "", len(mine), bool(listed and listed.cut), framed, shown, phase),
            "version": archive.first_print(mine, sent_marks(mine, held)), "keys": " ".join(one.key for one in mine)}


def sent_marks(listed: Sequence[archive.Entry], held: Held) -> Tuple:
    return tuple(held.sent.get((one.id, one.completed_at or one.updated_at)) for one in listed[:archive.PAGE])


def foot(tab: str, found: Sequence[archive.Entry], next_key: str, total: int, cut: bool, framed: bool, shown: int,
         phase: str = "") -> Dict[str, Any]:
    """The end of the list: a link to ten more (the sentinel the script watches; without script a page that lands on the first of
    them), or the sentence that this is the end."""
    more = bool(next_key)
    return {"more": more, "after": found[-1].key if found else "",
            "href": tab_rules.address(tab, framed, next_key, sub=archive.SUB_ARCHIVE, extra=(("shown", str(shown + archive.PAGE)),),
                                      phase=phase) if more else "",
            "end": (archive.END % total if total else archive.EMPTY) if not more else "", "cut": archive.CUT % archive.LIST_BOUND if cut and not more else ""}


def more(registration: "Registration", snapshot: Optional[Snapshot], held: Held, viewer: view.Viewer, pulls: pull_rules.Held, now: float,
         tab: str, after_key: str, loaded: int, framed: bool, phase: str = "") -> Dict[str, Any]:
    """The ten after `after_key` (the last one the page holds), for the script's next ten: the foot with them."""
    mine = entries_of(snapshot, held, tab)
    keys = [one.key for one in mine]
    start_key = after_key if after_key in keys else (keys[loaded - 1] if 0 < loaded <= len(keys) else "")
    begin = keys.index(start_key) + 1 if start_key in keys else 0
    found, further = archive.after(mine, start_key, archive.PAGE)
    shown = begin + len(found)
    listed = held.listed
    return {"tab": tab, "tickets": [item(one, tab, viewer, registration, held, pulls, now, framed, shown, "", phase) for one in found],
            "foot": foot(tab, found, mine[shown].key if further else "", len(mine), bool(listed and listed.cut), framed, shown, phase)}
