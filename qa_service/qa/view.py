"""The sections of the signed-in page, assembled from what was read. A page is a value.

Decides only: no request, no file, no clock. The time is passed in.
"""
from __future__ import annotations

import json

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from . import archive as archive_rules, comments, lane_filter, lanes_page, phases, team as team_rules, presses as press_rules, pressed as pressed_rules, pulls as pull_rules, statuses, tabs as tab_rules
from .appsite import DEV
from .board import api_base, issue_url
from .planning import PlanningTicket
from .waiting import ROUND_WORDS as ROUND_WORDS_WAITING, Snapshot, Ticket, how_long, snapshot_of

if TYPE_CHECKING:       # only for the types of what is handed in: this module reaches for neither
    from .registry import Registration
    from .store import Draft, KeptList, Posted, PressRow, StatusRow

BOARD_DOWN = ("The board cannot be reached, so the tickets waiting for you cannot be shown. "
              "A comment written on the ticket itself still works.")
NO_RESULT = "There is no harness result for this commit. Nothing was tested on it, as far as this service knows: this is not a pass."
# W-J18: with only tickets he must answer waiting, the head says the labels' sentence alone (the count says what waits).
NO_ROUND_LABELS = "No ticket carries fdr_qa_1 or fdr_qa_2."
NOTHING_WAITING = "Nothing is waiting for you. " + NO_ROUND_LABELS
SHORT = 7
NO_QA_TICKETS = NO_ROUND_LABELS + " A planning ticket is waiting for you: see the Planning tab."
NOTHING_PLANNING = "No planning ticket is waiting for you."
# W-J6: the same sentences of a board narrowed to a phase, where the plain ones would say of the whole board what is true of the phase.
NO_ROUND_LABELS_PHASE = "No ticket in this phase carries fdr_qa_1 or fdr_qa_2."
NOTHING_WAITING_PHASE = "Nothing in this phase is waiting for you. No ticket in it carries fdr_qa_1 or fdr_qa_2."
NO_QA_TICKETS_PHASE = NO_ROUND_LABELS_PHASE + " A planning ticket in it is waiting for you: see the Planning tab."
NOTHING_PLANNING_PHASE = "No planning ticket in this phase is waiting for you."
NEW_KEY, TOP_KEY, ORPHANS_KEY = "new", "top", "orphans"
NEW_ROUND = "new"
PLANNING_ROUND = "planning"
NEW_TICKET_NOTE = "A note for a new ticket (saved here; nothing is sent)"


def flag_age(days: int) -> str:
    if days <= 0:
        return "added today"
    return "added %d day%s ago" % (days, "" if days == 1 else "s")


def framework_words(board_commit: str, board_problem: str, service_commit: Optional[str], late: Sequence[str] = ()) -> str:
    """The footer's sentence about the board's framework commit; "" when there is nothing to say.
    Agents that were not in the board's last sync are named and not counted. It is information and refuses nothing."""
    if board_problem:
        return "The board's framework commit could not be read: %s" % board_problem
    if not board_commit:
        return ""        # agents that are not framework-managed carry none; that is not a fault
    if service_commit is None:
        words = "The board's framework commit is %s." % board_commit[:SHORT]
    elif board_commit == service_commit:
        words = ""
    else:
        words = ("The board's framework commit is %s and this view's is %s: the board's agents may be behind this view."
                 % (board_commit[:SHORT], service_commit[:SHORT]))
    if late:
        words = (words + " " if words else "") + "Not in the last sync, and not counted: %s." % ", ".join(late)
    return words


def not_current_words(app: str, environment: str, seen: statuses.Seen) -> str:
    """One sentence for a status that is not the app's present word. Never a guessed value."""
    if seen.state == statuses.NOT_ANSWERING:
        return "%s (not answering)" % seen.problem
    if seen.state == statuses.NOT_ASKED:
        return "The %s status of %s has not been asked for yet." % (environment, app)
    return "No %s status of %s has been posted yet." % (environment, app)


def _app(name: str, seen: statuses.Seen, today) -> Dict[str, Any]:
    if not seen.current:
        return {"name": name, "commit": "", "problem": not_current_words(name, DEV, seen), "flags": []}
    status = seen.status
    flags = sorted(status.flags, key=lambda flag: (flag.added, flag.name))
    return {"name": name, "commit": status.commit, "problem": "",
            "flags": [{"name": f.name, "ticket": f.ticket, "age": flag_age((today - f.added).days)} for f in flags]}


def press_tab(one: "PressRow", snapshot: Snapshot) -> str:
    """The tab a pressed ticket that has left the lists keeps its section in."""
    return tab_rules.tab_of_press(one.project_id, one.project, one.round == PLANNING_ROUND, snapshot.projects, snapshot.planning_project_id)


def unreadable_words(count: int) -> str:
    """The one sentence for the tickets the board sent that could not be shown (no identifier, or an id or identifier that cannot be
    used: board_http); "" for none."""
    return "%d ticket%s from the board could not be read." % (count, "" if count == 1 else "s") if count else ""


def _waiting(registration: "Registration", kept: Optional["KeptList"], snapshot: Optional[Snapshot], now: float,
             left: Sequence["PressRow"] = ()) -> Dict[str, Any]:
    board = registration.board
    problem = kept.problem if kept else ""
    problem_ago = how_long(now - kept.tried_at) if kept and kept.tried_at is not None else ""
    if snapshot is None:
        return {"state": "down", "sentence": BOARD_DOWN, "problem": problem, "problem_ago": problem_ago}
    if snapshot.refusal:
        return {"state": "refused", "sentence": snapshot.refusal, "problem": "", "problem_ago": ""}
    tickets: List[Dict[str, Any]] = []
    for ticket in snapshot.tickets:
        tickets.append({
            "ticket": ticket, "url": issue_url(board.base_url, board.ticket_prefix, ticket.identifier),
            "waited": _waited(ticket.waiting_since, kept, now, ticket.waited_at_least), "since": ticket.waiting_since,
            "pressed_only": False,
            "tab": tab_rules.tab_of(ticket.project_id, ticket.project or snapshot.projects.get(ticket.project_id, ""),
                                    snapshot.planning_project_id)})
    for one in left:       # pressed, and gone from the labelled lists: still here, in its place, until its next check is ready
        if one.round != PLANNING_ROUND:
            tickets.append({
                "ticket": Ticket(id=one.ticket, identifier=one.identifier, title=one.title or one.identifier, round=one.round,
                                 project_id=one.project_id, project=one.project, summary=one.summary),
                "url": issue_url(board.base_url, board.ticket_prefix, one.identifier), "waited": "", "since": one.since or None,
                "pressed_only": True, "tab": press_tab(one, snapshot)})
    # W-J1: the tickets in the Backlog come first in a tab, the stage before the QA stage.
    tickets.sort(key=lambda entry: (not entry["ticket"].is_start, not entry["since"], entry["since"] or 0.0, entry["ticket"].identifier))
    unreadable = unreadable_words(snapshot.unreadable)
    return {"state": "list", "tickets": tickets, "empty": NOTHING_WAITING, "unreadable": unreadable,
            "age": read_words(kept.read_at, now), "problem": problem, "problem_ago": problem_ago,
            "board_base": api_base(board.base_url), "ticket_prefix": board.ticket_prefix}


@dataclass(frozen=True)
class Viewer:
    """Who is looking, and what is theirs: only a presser has drafts and buttons."""
    user: str = ""
    may_press: bool = False
    drafts: Sequence["Draft"] = ()
    # (ticket id, round) -> (how many presses of that round have stood, the one that is in flight or stands)
    presses: Mapping[Tuple[str, str], Tuple[int, Optional["PressRow"]]] = field(default_factory=dict)
    posted: Sequence["Posted"] = ()                                                        # what Notify the team posted lately
    now: float = 0.0
    said: Mapping[str, str] = field(default_factory=dict)                                  # section key -> a sentence to show in it
    runs: Optional["KeptList"] = None                                                      # the board's runs as last kept, for where a pressed ticket is
    # (ticket id, round) -> the newest press record, when it is one whose button was given back: the section says why it is back
    given_back: Mapping[Tuple[str, str], "PressRow"] = field(default_factory=dict)
    # W-H11: the tickets the kept Archive holds. His drafts on them are in the Archive, not with the notes on
    # tickets that are no longer waiting.
    archived: frozenset = frozenset()
    # W-H15: ticket id -> the newest press record of it whose comment did not reach the ticket (the label gone without it), or which landed
    # without a note that went with it, when it is the newest record of its round: wherever the ticket is shown, one sentence says so.
    unsent: Mapping[str, "PressRow"] = field(default_factory=dict)
    # W-J12: the tickets of the kept open list that would have a team round (team.candidates); team_rounds decides which do.
    team: Sequence[team_rules.TeamTicket] = ()
    # W-J22: the tickets the kept open list shows In Review with no person assigned: their round's section has no button, and says why.
    no_person: frozenset = frozenset()


def key_of(identifier: str) -> str:
    """A section's key, safe in an address and a markup id."""
    return "t-" + re.sub(r"[^A-Za-z0-9_-]", "-", identifier)


def when_words(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def commits_of(registration: "Registration", rows: Mapping[Tuple[str, str, str], "StatusRow"]) -> List[Tuple[str, Optional[str]]]:
    """Each app's deployed commit in registration order; None when its status is not the app's present word.
    An old commit is never written as if it were deployed."""
    found = []
    for repo in registration.repos:
        seen = statuses.for_repo(repo, DEV, rows)
        found.append((repo.name, seen.status.commit if seen.current and seen.status else None))
    return found


BEING_READ = "Where it is now is being read."
# A Start that wrote no status (a blocker open when it was pressed): no run on it is as it should be. Said as of the press (W-J1 fix-1).
START_WAITING = "No run is working on this ticket or waiting for it, as it should be: %s."
READ_FAILED = "Where it is could not be read just now: %s"


def read_words(read_at: float, now: float) -> str:
    """The board head's "Read N ago." (its `age`), which the poll answers with too (W-H7 fix 3)."""
    return "Read %s ago." % how_long(now - read_at)


def clock_turns(presses: Sequence["PressRow"], runs: Optional["KeptList"]) -> Optional[List[float]]:
    """W-J20: every time at which the clock alone can change what `build` draws into the page's version (fresh.version), from what is
    kept: a press's windows (pressed_rules.PRESSED_KEPT_S from when it was pressed and from when its comment was said not to have reached
    the ticket, unsent_at or 0 as _acts reads it; press_rules.FINISH_AFTER_S from when its comment was seen; GIVE_BACK_AFTER_S from each
    finish of it), and the runs read growing stale (pressed_rules.RUNS_STALE_S, place_of). Every other use of the clock in `build` is
    words the version leaves out (how_long, "as of ... ago": fresh.print_of) or the apps' day (not part of it), or is read from a kept
    read's own time. A new comparison of the clock in `build` that can change the version adds its turns here: the poll's memo
    (qa/version_memo.py) holds a version only between two turns. None when a press's finishes cannot be read: not to be told."""
    turns = []
    for one in presses:
        turns += [one.pressed_at + pressed_rules.PRESSED_KEPT_S, (one.unsent_at or 0.0) + pressed_rules.PRESSED_KEPT_S]
        if one.comment_seen_at is not None:
            turns.append(one.comment_seen_at + press_rules.FINISH_AFTER_S)
        try:
            finishes = json.loads(one.finishes or "[]")
        except ValueError:
            return None
        ats = [each.get("at") for each in finishes if isinstance(each, dict)] if isinstance(finishes, list) else None
        if ats is None or not all(isinstance(at, (int, float)) and not isinstance(at, bool) for at in ats):
            return None
        turns += [at + press_rules.GIVE_BACK_AFTER_S for at in ats]
    if runs is not None and runs.read_at is not None:
        turns.append(runs.read_at + pressed_rules.RUNS_STALE_S)
    return turns


def _waited(since: Optional[float], kept: Optional["KeptList"], now: float, at_least: bool = False) -> str:
    """How long a ticket has waited, as of when the list was READ (a kept list is not a present: the time does not run on past it), with
    when that was when the list is not fresh. "at least" when the board did not say when it began waiting (qa/stays.py), unless that bound is
    itself under a minute: "at least less than a minute" says nothing."""
    if since is None:
        return ""
    read = kept.read_at if kept is not None and kept.read_at is not None else now
    waited = max(0.0, read - since)
    words = ("at least " if at_least and waited >= 60 else "") + how_long(waited)
    return words if now - read <= pressed_rules.RUNS_STALE_S else "%s as of %s ago" % (words, how_long(now - read))


def place_of(press: "PressRow", viewer: Viewer, agents: Mapping[str, str]) -> Dict[str, Any]:
    """Where a pressed ticket is, shown late: from the runs as last kept, with how old that read is. Before a read made
    after the press has arrived it says it is being read; a read that failed is one sentence."""
    kept = viewer.runs
    # Where it went is looked for from when it was handed on: the press, or, for one finished later, when the rest was applied.
    began = max(press.pressed_at, press.rest_at or 0.0)
    read = pressed_rules.RunsRead.from_json(kept.body) if kept and kept.body else None
    failed = READ_FAILED % kept.problem if kept and kept.problem and (kept.tried_at or 0) >= began else ""
    if read is None or kept.read_at is None or kept.read_at < began:
        return {"state": "pending", "sentence": failed or BEING_READ, "age": "", "pending": not failed, "problem": ""}
    stale = viewer.now - kept.read_at > pressed_rules.RUNS_STALE_S
    place = pressed_rules.where_is(read.runs, press.ticket, began, agents, kept.read_at, read.window, stale)
    waits = press_rules.start_waits(press)
    if waits and place.state in (pressed_rules.NOBODY, pressed_rules.HANDED_ON):
        # A Start that left its ticket waiting on an open blocker leaves no run on it, and that is not a fault (W-J1): said from what the
        # press did.
        words = START_WAITING % press_rules.waited(waits)
        place = pressed_rules.Place(place.state, words if not stale else "Last known: " + words[0].lower() + words[1:])
    return {"state": place.state, "sentence": place.sentence.rstrip(".") + ", as of %s ago." % how_long(viewer.now - kept.read_at), "age": "",
            "pending": False, "problem": failed if kept.problem and (kept.tried_at or 0) > kept.read_at else ""}


# The Archive's round (W-H11): a note written there follows its ticket like any other round's.
ROUND_WORDS = dict(ROUND_WORDS_WAITING, planning="Planning", start="Backlog stage", **{archive_rules.ROUND: archive_rules.ROUND_WORDS},
                   **{team_rules.ROUND: team_rules.ROUND_WORDS})


def _round_groups(drafts: Sequence["Draft"]) -> List[Dict[str, Any]]:
    """His drafts grouped by the round they were written in, oldest group first."""
    groups: Dict[str, Dict[str, Any]] = {}
    for one in drafts:
        group = groups.setdefault(one.round, {"round": one.round, "round_words": ROUND_WORDS.get(one.round, "round " + one.round),
                                              "drafts": [], "held": []})
        group["held" if one.held else "drafts"].append({"id": one.id, "body": one.body})
    return list(groups.values())


START_NOT_CONFIRMED = "Start on %s could not be confirmed: the ticket is out of the Backlog but its comment did not reach it."
# W-J22: Notify the team on a ticket In Review sends it back to the team, with his note (presses.KINDS back_1, back_2).
SEND_BACK = "Send back to the team"
NO_PERSON_WHY = ("No person is assigned to this ticket on the board, so it has no button here: a ticket In Review is handed on by the "
                 "person it is assigned to.")


def goes_back(drafts: Sequence["Draft"], ticket_id: str, riding: Collection[int]) -> List["Draft"]:
    """Ruled 2026-12-11: his notes that go with Send back to the team: every unsent one of the ticket, whichever round it was written in
    (a comment of its own on a ticket In Review wakes nobody: a person holds it). Not one held as may have been sent, and not one riding a
    press the board has not answered (`riding`: store.riding_draft_ids). The one rule of the button's count, of the press's early
    refusal, and (store.claim_notes, `also`) of what the press takes."""
    return [one for one in drafts if ticket_id and one.ticket == ticket_id and one.round in ROUND_WORDS and not one.held
            and one.id not in riding]


def _unconfirmed_starts(viewer: Viewer, shown: set) -> List["PressRow"]:
    """His Start presses recorded as not having reached the ticket (W-H15: the label gone, no comment of the press), for a day from then,
    while the ticket is shown nowhere on the page."""
    return [one for one in viewer.unsent.values()
            if one.kind == "start" and one.state == "superseded" and one.unsent_at is not None and not _comment_there(one)
            and viewer.user == one.username and viewer.now - one.unsent_at < pressed_rules.PRESSED_KEPT_S
            and one.ticket not in shown and one.ticket not in viewer.archived]


def lost_starts(viewer: Viewer, shown: set, notes_href: str) -> List[Dict[str, str]]:
    """What the head of the board says of such a Start, on whichever tab he is: the ticket's section has just left the tab he pressed in,
    and what became of it is said only in the Planning tab's block of notes on tickets no longer waiting (orphans). One line each: the
    sentence, and, when a note of his for that ticket is kept there, the address of that block."""
    found = []
    for one in _unconfirmed_starts(viewer, shown):
        kept = viewer.may_press and any(draft.ticket == one.ticket and draft.round in ROUND_WORDS for draft in viewer.drafts)
        if kept or (not one.draft_ids and press_rules.start_waits(one)):          # as orphans says it: with his note, or by the one sentence
            found.append({"said": START_NOT_CONFIRMED % (one.identifier or "the ticket"), "href": notes_href if kept else ""})
    return found


def orphans(snapshot: Snapshot, viewer: Viewer, registration: "Registration", shown: set) -> Dict[str, Any]:
    """His unsent drafts on tickets that are shown nowhere (closed, cancelled, gone): never left with no place."""
    board = registration.board
    by_ticket: Dict[str, List["Draft"]] = {}
    for one in viewer.drafts if viewer.may_press else ():
        if one.ticket and one.ticket not in shown and one.ticket not in viewer.archived and one.round in ROUND_WORDS:
            by_ticket.setdefault(one.ticket, []).append(one)
    # The identifier and the link are shown only for a ticket the board confirmed: a draft kept for it while a list held it, or this
    # service's own press record of it (the press read it from the board). A form's identifier is not shown, and nor is the board's
    # internal id: with neither, the ticket is "a ticket this page could not confirm".
    pressed_as = {one.ticket: one.identifier for _, one in viewer.presses.values() if one is not None and one.identifier}
    pressed_as.update({one.ticket: one.identifier for one in list(viewer.given_back.values()) + list(viewer.unsent.values()) if one.identifier})

    def confirmed(ticket_id: str, mine: Sequence["Draft"]) -> str:
        return next((one.identifier for one in mine if one.verified and one.identifier), "") or pressed_as.get(ticket_id, "")

    groups = [{"ticket_id": ticket_id, "verified": bool(confirmed(ticket_id, mine)), "identifier": confirmed(ticket_id, mine),
               "url": issue_url(board.base_url, board.ticket_prefix, confirmed(ticket_id, mine)) if confirmed(ticket_id, mine) else "",
               "rounds": _round_groups(mine), **_unsent_part(ticket_id, viewer)} for ticket_id, mine in by_ticket.items()]
    # A "did not reach" that is taken back for a ticket shown nowhere now (closed, and no note of his left on it) is said here.
    elsewhere = " ".join(said for said in (unsent_for(one.ticket, viewer) for one in viewer.unsent.values()
                                           if _comment_there(one) and one.ticket not in shown and one.ticket not in viewer.archived
                                           and one.ticket not in by_ticket) if said)
    # W-J1 fix-1, ruling 6: a Start with a blocker open and no note, recorded as not having reached the ticket (W-H15), has no note to carry
    # the sentence: it is said here, as the taken-back one is (to the presser, for a day, while the ticket is shown nowhere else).
    elsewhere = " ".join(said for said in [elsewhere] + [
        START_NOT_CONFIRMED % (one.identifier or "the ticket") for one in _unconfirmed_starts(viewer, shown)
        if not one.draft_ids and press_rules.start_waits(one) and one.ticket not in by_ticket] if said)
    return {"key": ORPHANS_KEY, "kind": ORPHANS_KEY, "tab": tab_rules.PLANNING_TAB, "said": viewer.said.get(ORPHANS_KEY, ""), "place": None, "groups": groups,
            "may_press": viewer.may_press, **({"unsent": elsewhere} if elsewhere else {})}


# W-H15: a held press whose ticket no longer carries the round's label and does not show the press's comment. Only what is known is said:
# the comment did not reach the ticket; whether the press's own update took the label or another hand did is said only when the read
# that settled it found the ticket standing as the press sets it. Said wherever the ticket is next shown, for as long as a pressed ticket
# keeps its section, or for as long as the person keeps a note that went with it. How the ticket stood is said as of that read ("was ...
# when it was read"), never as the present: the sentence is shown for a day, and another hand may move the ticket in it.
UNSENT_SAID = "The comment of %s did not reach %s, which has left the round (by this press or by another hand: the board shows where it stands)%s"
UNSENT_APPLIED = ("%s itself landed on %s (%s when it was read, as the press sets it), but its comment did not reach the ticket%s")
# The second, where the ticket waits again (another stay of it, or its other round) and the press is not that section's: it is said as an
# earlier press, never as how the ticket stands, and only to the person who still keeps a note that went with it (unsent_for). The first
# is said there as W-H15 made it.
UNSENT_APPLIED_EARLIER = ("An earlier press of %s (%s) itself landed (%s when it was read, as the press sets it), but its comment did not "
                          "reach the ticket%s")
# How the ticket stood when the read found it standing as the press sets it: a hand-over, or a Start (W-J1 fix-1), which hands nothing on.
HOW_HANDED_ON, HOW_STARTED = "it was handed on and in progress", "it was out of the Backlog"
# W-H15 fix-1: the first, where the ticket waits again: an earlier press, said in the past, and only to the person who still keeps a note
# that went with it ("has left the round" is not so there any more).
UNSENT_EARLIER = "The comment of an earlier press of %s (%s) did not reach the ticket, which had left the round then%s"
UNSENT_NOTES = ", so the notes that went with it are your unsent drafts again; nothing was posted for them."


def unsent_words(press: "PressRow", notes: bool, earlier: bool = False) -> str:
    """The one sentence for a press whose comment did not reach the ticket; `notes`: it speaks of the notes that went with it, which the
    reader still keeps; `earlier`: said where the ticket waits again, in a section that is not its own, as an earlier press."""
    first, ticket, end = comments.FIRST_LINES.get(press.kind, press.kind), press.identifier or "the ticket", UNSENT_NOTES if notes else "."
    if not press_rules.landed_without_comment(press):
        return UNSENT_EARLIER % (ticket, first, end) if earlier else UNSENT_SAID % (first, ticket, end)
    how = HOW_STARTED if press.kind == "start" else HOW_HANDED_ON
    return UNSENT_APPLIED_EARLIER % (ticket, first, how, end) if earlier else UNSENT_APPLIED % (first, ticket, how, end)


# A press that landed without the words of a note that went with it (press_rules.NOTE_KEPT): said to the person who pressed, wherever the
# ticket is shown, for as long as he keeps that note.
NOTE_KEPT_SAID = ("%s is on %s, but a note that went with it is not in its comment: it is still here as your draft. "
                  "Look at the ticket before sending it again.")


# A press whose comment was said not to have reached the ticket, and was then found on it: taken back in words, to the person who
# pressed, wherever the ticket is shown, for as long as a pressed ticket keeps its section, whatever became of the notes since.
REACHED_SAID = "The comment of %s reached %s after all, with the notes that went with it as they were then."
# The same of an earlier press: said in a section that is not that press's (the ticket waits again, or a newer press stands), so that it
# is not read as being about the press that can be made, or was made, there.
REACHED_EARLIER = "The comment of an earlier press of %s (%s) reached the ticket after all, with the notes that went with it as they were then."


def reached_words(press: "PressRow", earlier: bool = False) -> str:
    first, ticket = comments.FIRST_LINES.get(press.kind, press.kind), press.identifier or "the ticket"
    return REACHED_EARLIER % (ticket, first) if earlier else REACHED_SAID % (first, ticket)


def note_kept_words(press: "PressRow") -> str:
    return NOTE_KEPT_SAID % (comments.FIRST_LINES.get(press.kind, press.kind), press.identifier or "the ticket")


def _comment_there(press: "PressRow") -> bool:
    """The press's comment is on the ticket: it stands as done and is not one that landed without it; or, a press of an earlier stay whose
    record was left as it was, its comment was seen after it was said not to have reached the ticket (a ticket that waits again does
    not leave "did not reach" standing)."""
    return (press.state == "done" and not press_rules.landed_unsent(press)) or press_rules.reached_after_all(press)


def unsent_for(ticket_id: str, viewer: Viewer, waiting: Optional[Tuple[str, Optional[float]]] = None) -> str:
    """The sentence a section of this ticket shows for a press of it whose comment did not reach the ticket, or which landed without a
    note that went with it, or whose comment reached the ticket after it was said not to have; or "". `waiting`: the section is of a
    ticket in a waiting list, in this round and stay (qa/stays.py). A press of another round or stay is then an earlier press, whether it
    itself landed or not: the ticket has moved since and can be pressed here, so it is said only to the person who still keeps a note that
    went with it, and as past (W-H15 fix-1). Its comment found after that is said to the person who pressed whether he keeps a note or
    not, of "an earlier press" there and wherever the press no longer stands for its round."""
    press = viewer.unsent.get(ticket_id) if ticket_id else None
    if press is None:
        return ""
    mine = [one for one in viewer.drafts if one.id in set(press.draft_ids)] if viewer.may_press and viewer.user == press.username else []
    earlier = waiting is not None and (press.round, press.since) != waiting
    if _comment_there(press):                      # W-H16's press is said as W-H15's, below
        if mine and press_rules.note_kept(press):
            return note_kept_words(press)          # that sentence says the press is on the ticket: the other is not said beside it
        taken_back = press.unsent_at is not None and viewer.user == press.username and viewer.now - press.unsent_at < pressed_rules.PRESSED_KEPT_S
        return reached_words(press, earlier or press.state == "superseded") if taken_back else ""
    if not mine and (earlier or viewer.now - (press.unsent_at or 0.0) >= pressed_rules.PRESSED_KEPT_S):
        return ""
    return unsent_words(press, bool(mine), earlier)


def _unsent_part(ticket_id: str, viewer: Viewer, waiting: Optional[Tuple[str, Optional[float]]] = None) -> Dict[str, str]:
    """The block's `unsent` sentence, only when there is one: a block without it is the block it was before W-H15 (its print unchanged)."""
    said = unsent_for(ticket_id, viewer, waiting)
    return {"unsent": said} if said else {}


# Said once to the page that was showing the hold when the button came back; the section's own line is then not said beside it.
GIVEN_BACK_SAID = ("The board showed no sign of %s two minutes after this page stopped waiting for it, so the button is back: it can be "
                   "pressed again. Your notes are safe here.")
COMMENT_ONLY = ("The comment of this press is on %s, but the board has not yet applied the label change and the hand-over, so it "
                "has not been handed on.")
FINISH_LATER = " If that is still so ten minutes after the comment appeared, Finish this press will be offered here."
FINISH_WORDS = ("The board recorded the comment of this press but did not finish the rest of it (the label change and the hand-over) "
                "%s after writing it. Finish this press sends the same update again, without the comment.")
FINISH_SENT_WORDS = ("A finish of this press was sent %s ago. %s It may still be applied, so Finish this press is offered here again two "
                     "minutes after it was sent, if the label is still there then.")


def _riding(ticket_id: str, viewer: Viewer) -> set:
    """The drafts riding a press of this ticket that the board has not answered, in any round (as store.riding_draft_ids has his)."""
    return {one for (ticket, _), (_, live) in viewer.presses.items()
            if ticket == ticket_id and live is not None and live.state in ("unconfirmed", "inflight") for one in live.draft_ids}


def stay_token(count: int, since: Optional[float] = None) -> str:
    """What a press form carries of the section it was drawn in (its `stay` field): how many presses of the round have stood and,
    for a ticket in a waiting list, which stay of the ticket the section shows (qa/stays.py). The press makes it again from its own
    record and kept list and compares the two as text: what the form sent is never parsed, and never used for anything else."""
    return str(count) if since is None else "%d:%r" % (count, float(since))


def acts(key: str, kind: str, ticket_id: str, identifier: str, round_: str, since: Optional[float], viewer: Viewer, url: str = "",
         sent: Sequence[Mapping[str, Any]] = (), button: Optional[Mapping[str, str]] = None,
         said: str = "", agents: Optional[Mapping[str, str]] = None, tab: str = "", listed: bool = False,
         back_button: Optional[Mapping[str, str]] = None, why: str = "") -> Dict[str, Any]:
    """One section's block of notes and buttons. It is drawn the same whether it is part of the page or the answer to a press. `since` is
    which stay of the ticket the section shows (qa/stays.py): only a press of that stay is shown as its press."""
    mine = [one for one in viewer.drafts if (one.ticket, one.round) == (ticket_id, round_)] if viewer.may_press else []
    held_row = viewer.presses.get((ticket_id, round_), (0, None))[1] if ticket_id else None
    riding_ids = set(held_row.draft_ids) if held_row is not None and held_row.state == "unconfirmed" else set()
    # A held Send back carried his notes of every round (goes_back): each rides it, whichever round it was written in.
    riding = [one for one in viewer.drafts if ticket_id and one.ticket == ticket_id and one.id in riding_ids] if viewer.may_press else []
    mine = [one for one in mine if one.id not in riding_ids]
    # His drafts for this ticket from another round follow the ticket: shown here, under the round they were written in.
    carried = _round_groups([one for one in viewer.drafts if ticket_id and one.ticket == ticket_id and one.round != round_
                             and one.round in ROUND_WORDS and one.id not in riding_ids]) if viewer.may_press else []
    stay, live = viewer.presses.get((ticket_id, round_), (0, None)) if ticket_id else (0, None)
    pressed = live if live is not None and live.state in ("done", "unconfirmed") and live.since == since else None
    finish, comment_only = None, None
    state = press_rules.finish_state(pressed, since, listed, viewer.now) if pressed is not None else press_rules.FINISH_NO_SIGN
    if state in (press_rules.FINISH_TOO_EARLY, press_rules.FINISH_OFFERED, press_rules.FINISH_IN_FLIGHT):
        # Only the press's comment is on the ticket: the "where it is" line says that, never that it was handed on.
        comment_only = COMMENT_ONLY % identifier + (FINISH_LATER if state == press_rules.FINISH_TOO_EARLY else "")
    if state == press_rules.FINISH_OFFERED and viewer.may_press:
        finish = {"button": True, "words": FINISH_WORDS % how_long(viewer.now - pressed.comment_seen_at)}
    elif state == press_rules.FINISH_IN_FLIGHT and viewer.may_press:
        last = json.loads(pressed.finishes)[-1]
        finish = {"button": False, "words": FINISH_SENT_WORDS % (how_long(viewer.now - last["at"]),
                                                                 press_rules.person_words(last["answer"]) or "The board gave no usable answer.")}
    # What the service posted stays shown from what it sent until the ticket's comments, as read, hold that text.
    shown = [{"text": one["text"], "when": when_words(one["at"]) if one.get("at") else ""} for one in sent]
    known = {one["text"] for one in sent}
    shown += [{"text": one.text, "when": when_words(one.at)} for one in viewer.posted
              if (one.ticket, one.round) == (ticket_id, round_) and one.text not in known]
    # W-H11: a note sent from the Archive is on the ticket; where the ticket waits again it is shown, said as sent from there, until
    # the ticket's comments as read hold it (then it is among them, once).
    if round_ != archive_rules.ROUND:
        shown += [{"text": one.text, "when": when_words(one.at), "where": "from the Archive"} for one in viewer.posted
                  if (one.ticket, one.round) == (ticket_id, archive_rules.ROUND) and one.text not in known]
    return {
        "key": key, "kind": kind, "tab": tab, "ticket_id": ticket_id, "identifier": identifier, "round": round_, "url": url,
        "stay": stay_token(stay, since if listed else None),
        "may_press": viewer.may_press, "said": said or viewer.said.get(key, ""), "sent": shown,
        "finish": finish,
        "riding": [{"id": one.id, "body": one.body} for one in riding],
        "drafts": [{"id": one.id, "body": one.body} for one in mine if not one.held],
        # A draft the section's press carried and that is still his (its comment did not reach the ticket, or holds other words) went
        # with that press: the line saying the notes above did not go with a press is then not said beside the sentence about them.
        **({"rode": True} if pressed is not None and set(pressed.draft_ids) & {one.id for one in mine if not one.held} else {}),
        "held": [{"id": one.id, "body": one.body} for one in mine if one.held],
        "press": {"first_line": comments.FIRST_LINES.get(pressed.kind, pressed.kind), "by": pressed.username,
                  "when": when_words(pressed.pressed_at), "unconfirmed": pressed.state == "unconfirmed",
                  # What is known of the board's answer to a held press, in this service's own words (a status, or no answer after N s).
                  "known": press_rules.person_words(pressed.answer) if pressed.state == "unconfirmed" else "",
                  "mine": viewer.user == pressed.username, "notes": len(pressed.draft_ids),
                  # W-J1 fix-1: what a Start did, from its record, on every draw; only on a Start's, so other blocks print as before.
                  **({"outcome": press_rules.start_outcome(press_rules.start_waits(pressed))}
                     if pressed.kind == "start" and pressed.state == "done" else {})} if pressed else None,
        "given_back": ("The earlier press (%s) showed no sign on the board two minutes after the service stopped waiting for it, so it "
                       "can be pressed again." % comments.FIRST_LINES.get(back.kind, back.kind))
                      if (back := viewer.given_back.get((ticket_id, round_))) and pressed is None
                      and (said or viewer.said.get(key, "")) != GIVEN_BACK_SAID % comments.FIRST_LINES.get(back.kind, back.kind) else "",
        **_unsent_part(ticket_id, viewer, (round_, since) if listed else None),
        "button": button, "keep_flag": bool(button and button["kind"] == "accept"),
        # W-J22: an In Review section's second press, Send back to the team (Notify the team there returns the ticket); and, for one with
        # no button, why. Each only when there is one: a block without them is the block it was.
        # `count`: the notes that go with it, of every round (goes_back): on such a section no note has a Notify the team of its own.
        **({"back": dict(back_button, count=len(goes_back(viewer.drafts, ticket_id, _riding(ticket_id, viewer))) if viewer.may_press else 0)}
           if back_button else {}), **({"why": why} if why else {}),
        "carried": carried,
        "place": ({"state": "applying", "sentence": comment_only, "age": "", "pending": False, "problem": ""} if comment_only
                  else place_of(pressed, viewer, agents or {}) if pressed is not None and pressed.state == "done" else None),
    }


def standing_presses(snapshot: Optional[Snapshot], viewer: Viewer) -> List["PressRow"]:
    """The pressed tickets that have left the lists and keep their section, one for each ticket (the latest press), in
    the order they began waiting. W-J12: not one whose team round (Open to answer) has its section instead (team_rounds)."""
    answered = {one.id for one in team_rounds(snapshot, viewer) if one.kind == team_rules.ANSWER}
    return [one for one in _standing(snapshot, viewer) if one.ticket not in answered]


def team_rounds(snapshot: Optional[Snapshot], viewer: Viewer) -> List[team_rules.TeamTicket]:
    """W-J12: the tickets with a team round's section. Open to answer: every candidate but one whose press is held (it keeps its pressed
    section, settling); a pressed section that stands is replaced, as a pressed ticket that waits again in a round is (ruled 2026-12-10:
    it counts and has its Open to answer whatever he pressed on it before). Ask the team: a candidate with no pressed section."""
    if snapshot is None or snapshot.refusal or not viewer.team:
        return []
    pressed = {one.ticket: one for one in _standing(snapshot, viewer)}
    return [one for one in viewer.team
            if one.id not in pressed or (one.kind == team_rules.ANSWER and pressed[one.id].state != "unconfirmed")]


def _standing(snapshot: Optional[Snapshot], viewer: Viewer) -> List["PressRow"]:
    if snapshot is None or snapshot.refusal:
        return []
    read = pressed_rules.RunsRead.from_json(viewer.runs.body) if viewer.runs and viewer.runs.body else None
    live = [one for _, one in viewer.presses.values() if one is not None]
    latest: Dict[str, "PressRow"] = {}
    for one in sorted(pressed_rules.standing(live, snapshot, viewer.now, read.closed_at if read else {}), key=lambda p: p.pressed_at):
        latest[one.ticket] = one
    return sorted((one for one in latest.values() if not pressed_rules.listed(snapshot, one.ticket)),
                  key=lambda p: (p.since == 0.0, p.since, p.identifier))


START_ROUND = press_rules.START_ROUND


def start_stage(block: Mapping[str, Any], ticket: Any, viewer: Viewer) -> Dict[str, Any]:
    """W-J1 fix-1: where a Start ticket stands, said at the top of its block, so a press's answer (the block alone) says it at once: "In
    the Backlog." with the open blocker its list row names, or, once a Start of it stands, what that press did (presses.start_head, from the
    record). A held press is not known to have landed: the ticket is said to be in the Backlog until it settles."""
    press = block.get("press")
    if press and not press["unconfirmed"]:
        ticket_id = getattr(ticket, "ticket", None) or ticket.id
        live = viewer.presses.get((ticket_id, START_ROUND), (0, None))[1]
        return {"line": press_rules.start_head(press_rules.start_waits(live) if live is not None else None), "blocker": "", "pressed": True}
    blockers, named = getattr(ticket, "blockers", 0), getattr(ticket, "blocker", "")
    if blockers == 1:
        said = "It waits on %s, which is still open. Once started, it begins by itself when that one closes." % (named or "another ticket")
    elif blockers:
        said = ("It waits on %d tickets that are still open%s. Once started, it begins by itself when the last of them closes."
                % (blockers, ", %s among them" % named if named else ""))
    else:
        said = ""
    return {"line": "In the Backlog.", "blocker": said, "pressed": False}


def all_acts(snapshot: Optional[Snapshot], viewer: Viewer, registration: "Registration") -> Dict[str, Dict[str, Any]]:
    """Every section's block, by key, for a list that was read; {} when none was. The top of the page is always there."""
    found: Dict[str, Dict[str, Any]] = {TOP_KEY: {"key": TOP_KEY, "kind": TOP_KEY, "tab": "", "said": viewer.said.get(TOP_KEY, ""), "place": None, "carried": []}}
    if snapshot is None or snapshot.refusal:
        return found
    board = registration.board
    agents = {agent_id: name for name, agent_id in snapshot.agents.items()}
    for ticket in snapshot.tickets:
        button = ({"kind": "accept", "label": "Accept"} if ticket.is_second else
                  {"kind": "start", "label": comments.START} if ticket.is_start else {"kind": "complete", "label": "QA complete"})
        back = {"kind": press_rules.BACK_OF_ROUND[ticket.round], "label": SEND_BACK} if ticket.round in press_rules.BACK_OF_ROUND else None
        why = ""
        if ticket.id in viewer.no_person and back is not None:
            button, back, why = None, None, NO_PERSON_WHY        # W-J22: a ticket In Review is handed on by its person
        found[key_of(ticket.identifier)] = acts(
            key_of(ticket.identifier), "waiting", ticket.id, ticket.identifier, ticket.round, ticket.stay_began, viewer,
            issue_url(board.base_url, board.ticket_prefix, ticket.identifier), ticket.sent_notes, button, agents=agents, listed=True,
            tab=tab_rules.tab_of(ticket.project_id, ticket.project or snapshot.projects.get(ticket.project_id, ""), snapshot.planning_project_id),
            back_button=back, why=why)
    for one in snapshot.planning:
        button = {"kind": "cut", "label": "Cut the ticket"} if one.written else {"kind": "write", "label": "Write the ticket"}
        found[key_of(one.identifier)] = acts(
            key_of(one.identifier), "planning", one.id, one.identifier, PLANNING_ROUND, one.stay_began, viewer,
            issue_url(board.base_url, board.ticket_prefix, one.identifier), (), button, agents=agents, tab=tab_rules.PLANNING_TAB, listed=True)
    for one in standing_presses(snapshot, viewer):
        found[key_of(one.identifier)] = acts(
            key_of(one.identifier), "planning" if one.round == PLANNING_ROUND else "waiting", one.ticket, one.identifier, one.round,
            one.since, viewer, issue_url(board.base_url, board.ticket_prefix, one.identifier), (), None, agents=agents,
            tab=press_tab(one, snapshot))
    for one in list(snapshot.tickets) + [one for one in standing_presses(snapshot, viewer) if one.round == START_ROUND]:
        if getattr(one, "is_start", False) or getattr(one, "kind", "") == "start":
            found[key_of(one.identifier)]["stage"] = start_stage(found[key_of(one.identifier)], one, viewer)
    for one in team_rounds(snapshot, viewer):
        found[key_of(one.identifier)] = dict(acts(
            key_of(one.identifier), "team", one.id, one.identifier, team_rules.ROUND, None, viewer,
            issue_url(board.base_url, board.ticket_prefix, one.identifier), (), None, agents=agents, tab=one.tab), team=one.kind)
    found[NEW_KEY] = acts(NEW_KEY, "new", "", "", NEW_ROUND, 0.0, viewer, tab=tab_rules.PLANNING_TAB)
    found[ORPHANS_KEY] = orphans(snapshot, viewer, registration, _shown(snapshot, viewer))
    return found


def sections_of(snapshot: Optional[Snapshot], viewer: Viewer) -> Dict[str, Tuple[str, str]]:
    """The tickets that have a section of their own on the page: ticket id -> (identifier, the tab the section is in). The one rule
    (the sections `all_acts` makes): a waiting round's, a planning ticket's, a pressed ticket's that has left the lists, a team
    round's. Whether the page is narrowed to a phase is not part of it. W-J7: a link to a ticket leads to its card exactly when it
    has one (ticket_links.index_of)."""
    if snapshot is None or snapshot.refusal:
        return {}
    found = {one.id: (one.identifier, tab_rules.tab_of(one.project_id, one.project or snapshot.projects.get(one.project_id, ""),
                                                      snapshot.planning_project_id)) for one in snapshot.tickets}
    found.update((one.id, (one.identifier, tab_rules.PLANNING_TAB)) for one in snapshot.planning)
    found.update((one.ticket, (one.identifier, press_tab(one, snapshot))) for one in standing_presses(snapshot, viewer))
    found.update((one.id, (one.identifier, one.tab)) for one in team_rounds(snapshot, viewer))
    return found


def link_sections(snapshot: Optional[Snapshot], viewer: Viewer) -> Dict[str, Tuple[str, str]]:
    """The sections a link to a ticket can land on (ticket_links.index_of): every one of `sections_of` but an Ask the team round's,
    which is drawn only as the wide page's panel, never in the stacked list or the window: a slow In Progress ticket links to the board,
    at every width, as an ordinary team card does (ruled 2026-12-11). Its card's Ask the team and panel are as they are."""
    found = sections_of(snapshot, viewer)
    for one in team_rounds(snapshot, viewer):
        if one.kind == team_rules.ASK:
            found.pop(one.id, None)
    return found


def _shown(snapshot: Snapshot, viewer: Viewer) -> set:
    """The tickets that have a section of their own on the page."""
    return set(sections_of(snapshot, viewer))


def _planning(registration: "Registration", snapshot: Optional[Snapshot], sections: Mapping[str, Dict[str, Any]], now: float,
              left: Sequence["PressRow"] = (), kept_list: Optional["KeptList"] = None) -> Dict[str, Any]:
    """Section 6. With no list, or a refused key, section 3's sentence stands for both."""
    if snapshot is None or snapshot.refusal:
        return {"state": "down"}
    board = registration.board
    tickets = [{"ticket": one, "url": issue_url(board.base_url, board.ticket_prefix, one.identifier),
                "acts": sections[key_of(one.identifier)], "waited": _waited(one.since, kept_list, now, one.waited_at_least) if one.since else "", "pressed_only": False,
                "tab": tab_rules.PLANNING_TAB}
               for one in snapshot.planning]
    for one in left:
        if one.round == PLANNING_ROUND:
            tickets.append({"ticket": PlanningTicket(id=one.ticket, identifier=one.identifier, title=one.title or one.identifier,
                                                     since=one.since),
                            "url": issue_url(board.base_url, board.ticket_prefix, one.identifier), "waited": "",
                            "acts": sections[key_of(one.identifier)], "pressed_only": True, "tab": tab_rules.PLANNING_TAB})
    tickets.sort(key=lambda entry: (not entry["ticket"].since, entry["ticket"].since, entry["ticket"].identifier))
    return {"state": "list", "tickets": tickets, "new": sections[NEW_KEY], "orphans": sections[ORPHANS_KEY], "problem": snapshot.planning_problem,
            "empty": NOTHING_PLANNING, "board_base": api_base(board.base_url), "ticket_prefix": board.ticket_prefix}


def tab_ids(sections: Mapping[str, Dict[str, Any]]) -> List[str]:
    """The tab ids this page has, from its sections: what a posted tab may select among. Planning is always one."""
    return sorted({one["tab"] for one in sections.values() if one.get("tab")} | {tab_rules.PLANNING_TAB})


def _longest_waiting(entries: Sequence[Dict[str, Any]]) -> str:
    """The tab of the ticket that has waited longest; a ticket whose time is not known comes after those that are known.
    A pressed one that has left the lists is not waiting, so it never decides. "" when nothing waits."""
    waiting = [(not since, since or 0.0, entry["ticket"].identifier, entry["tab"])
               for entry in entries for since in [entry["since"] if "since" in entry else entry["ticket"].since]
               if not entry["pressed_only"]]
    return min(waiting)[3] if waiting else ""


def _longest_counted(boards: Optional[Mapping[str, Dict[str, Any]]], kept: Any) -> str:
    """W-J18: the tab of the card counted as waiting for him that has waited longest in its lane, by the open list's kept time there (what
    such a card is ordered by, and its "Longest wait"; a card whose ticket is not kept comes last); "" when no board counts one. Asked
    only when no round or planning ticket waits in a tab whose number is not 0."""
    since = {one.identifier: one.waited_from for one in kept.tickets} if kept is not None else {}
    counted = [(card["identifier"] not in since, since.get(card["identifier"], 0.0), card["identifier"], tab)
               for tab, board in (boards or {}).items() for lane in board["lanes"] for card in lane["cards"] if card["counted"]]
    return min(counted)[3] if counted else ""


def _tabs(registration: "Registration", snapshot: Optional[Snapshot], waiting: Dict[str, Any], planning: Dict[str, Any],
          asked: str, framed: bool, extra: Optional[Mapping[str, str]] = None, sub: str = "",
          boards: Optional[Mapping[str, Dict[str, Any]]] = None, board_tabs: Optional[Mapping[str, str]] = None,
          phase: str = "", kept: Any = None, tags: str = "") -> Dict[str, Any]:
    """The row of tabs: each project that has a ticket on the page, and Planning last. A tab counts the tickets waiting in it
    (a pressed ticket that has left the lists keeps its section and its tab, and is not counted). W-J5, with the lanes drawn (`boards`):
    a tab for every board project with an open ticket (`board_tabs`, id -> the board's name), each counting what its board's head
    counts."""
    entries = list(waiting.get("tickets", [])) + list(planning.get("tickets", []))
    names = dict(snapshot.projects) if snapshot is not None else {}
    found: Dict[str, Dict[str, Any]] = {tab_rules.PLANNING_TAB: {"id": tab_rules.PLANNING_TAB, "count": 0,
                                         "label": registration.board.planning_project or tab_rules.PLANNING_WORDS}}
    for entry in entries:
        ident = entry["tab"]
        if ident == tab_rules.UNKNOWN_TAB:
            label = tab_rules.UNKNOWN_WORDS
        elif ident == tab_rules.PLANNING_TAB:
            label = found[ident]["label"]
        else:
            label = names.get(ident[len(tab_rules.PROJECT_PREFIX):], "") or entry["ticket"].project
        tab = found.setdefault(ident, {"id": ident, "count": 0, "label": label})
        tab["count"] += 0 if entry["pressed_only"] else 1
    for ident, label in (extra or {}).items():          # W-H11: a project whose only tickets are in the Archive has its tab, counting none
        found.setdefault(ident, {"id": ident, "count": 0, "label": label})
    if boards is not None:
        for ident, label in (board_tabs or {}).items():
            found.setdefault(ident, {"id": ident, "count": 0, "label": label or names.get(ident[len(tab_rules.PROJECT_PREFIX):], "")})
        for ident in boards:
            found.setdefault(ident, {"id": ident, "count": 0, "label": tab_rules.UNKNOWN_WORDS if ident == tab_rules.UNKNOWN_TAB else ""})
        for tab in found.values():
            tab["count"] = boards[tab["id"]]["count"] if tab["id"] in boards else 0
    ordered = tab_rules.order(found.values())
    ids = [tab["id"] for tab in ordered]
    # W-J18: chosen by the count the tabs show: among the tabs whose number is not 0, the round or planning ticket that has waited
    # longest decides, as before; with none in them, the counted card that has waited longest in its lane (a ticket he must answer).
    # With every number 0, as before (Planning when nothing waits).
    showing = {tab["id"] for tab in ordered if tab["count"]}
    default = (_longest_waiting([entry for entry in entries if entry["tab"] in showing] if showing else entries)
               or _longest_counted(boards, kept) or tab_rules.PLANNING_TAB)
    current = tab_rules.chosen(asked, ids, default)
    for index, tab in enumerate(ordered):
        tab.update(href=tab_rules.address(tab["id"], framed, sub=sub, phase=phase, tags=tags), current=tab["id"] == current, index=index)
    return {"tabs": ordered, "tab": current}


def build(registration: "Registration", kept: Optional["KeptList"], rows: Mapping[Tuple[str, str, str], "StatusRow"],
          now: float, framework_commit: Optional[str], viewer: Optional[Viewer] = None,
          tested: Optional[Mapping[str, Dict[str, Any]]] = None, rerun: Optional[Dict[str, str]] = None,
          harness_said: Optional[Mapping[str, str]] = None, held: Optional[pull_rules.Held] = None,
          tab: str = "", framed: bool = False, archive_tabs: Optional[Mapping[str, str]] = None, sub: str = "",
          *, lanes_in: "LanesIn") -> Dict[str, Any]:
    """The page. Each app's header and flags come from the status the service keeps (statuses.py), the same
    one the status page reads. `tested` is each app's harness words by name (harness.tested), `rerun` whether
    "Run it again" is drawn, `harness_said` the sentence a press of it came back with, by app. `lanes_in` (W-J5): what the six-lane board
    is drawn from. The bubble's window (`framed`) is drawn by the same code: only its addresses carry the frame (W-J16)."""
    today = datetime.fromtimestamp(now, timezone.utc).date()
    viewer = viewer or Viewer()
    phase = phases.chosen(lanes_in.phase, lanes_in.kept)          # W-J6: a kept goal's id, or "" (no filter)
    asked = tab                   # as the address names it: an open card moves `tab` to its own
    snapshot = snapshot_of(kept.body if kept else None)
    sections = all_acts(snapshot, viewer, registration)
    left = standing_presses(snapshot, viewer)
    waiting = _waiting(registration, kept, snapshot, now, left)
    for entry in waiting.get("tickets", ()):
        entry["acts"] = sections[key_of(entry["ticket"].identifier)]
        if entry["ticket"].is_start and entry["acts"].get("stage", {}).get("pressed"):
            entry["start_pressed"] = True        # W-J1 fix-1: how long it waited is not said once its Start stands (in the head's print)
    planning = _planning(registration, snapshot, sections, now, left, kept)
    team = _team_entries(registration, snapshot, viewer, sections, phase) if waiting["state"] == "list" else []
    lanes_kept, everyone = lanes_in.kept, set()
    if waiting["state"] == "list":
        # W-J6: each section names its phase; narrowed, the board is drawn as if the phase's tickets were the only open ones.
        titles = phases.titles_of(lanes_kept)
        for entry in list(waiting["tickets"]) + list(planning.get("tickets", [])) + team:
            if entry["ticket"].id in titles:
                entry["phase"] = titles[entry["ticket"].id]       # only when it has one: a section with none is as it was
            everyone.add(entry["ticket"].id)
        everyone |= {one.id for one in lanes_kept.tickets} if lanes_kept is not None else set()
        if phase:
            # Never narrowed away, whatever its phase: a section with a sentence that is said once (a press's answer without script, how
            # a held press ended) and one whose press the board has not answered yet.
            keep = phases.in_phase(everyone, lanes_kept, phase) | {
                entry["ticket"].id for entry in list(waiting["tickets"]) + list(planning.get("tickets", [])) + team
                if entry["acts"].get("said") or (entry["acts"].get("press") or {}).get("unconfirmed")}
            waiting["tickets"] = phases.narrow_entries(waiting["tickets"], keep)
            planning["tickets"] = phases.narrow_entries(planning["tickets"], keep)
            team = phases.narrow_entries(team, keep)
            lanes_kept = replace(lanes_kept, tickets=tuple(one for one in lanes_kept.tickets if one.id in keep))
            waiting["empty"], planning["empty"] = NOTHING_WAITING_PHASE, NOTHING_PLANNING_PHASE
    if waiting["state"] == "list":
        lost = lost_starts(viewer, _shown(snapshot, viewer), tab_rules.address(tab_rules.PLANNING_TAB, framed, "acts-" + ORPHANS_KEY,
                                                                               phase=phase))
        if lost:
            waiting["lost"] = lost         # only when there is one: the head, and its print, are otherwise as they were
    if waiting["state"] == "list" and any(not entry["pressed_only"] for entry in planning.get("tickets", ())):
        waiting["empty"] = NO_QA_TICKETS_PHASE if phase else NO_QA_TICKETS     # a planning ticket waits: "nothing is waiting" is not true
    # Each ticket's pull requests, from what the store holds: never a call to the git host.
    for entry in waiting.get("tickets", []) + planning.get("tickets", []):
        entry["pulls"] = pull_rules.for_ticket(entry["ticket"].id, entry["ticket"].identifier, held or pull_rules.Held(),
                                               [repo.name for repo in registration.repos], registration.git_api_url, now)
    footer = ""
    if waiting["state"] == "list":
        footer = framework_words(snapshot.framework_commit, snapshot.framework_problem, framework_commit,
                                 snapshot.framework_late)
    apps = [_app(repo.name, statuses.for_repo(repo, DEV, rows), today) for repo in registration.repos]
    for app in apps:
        app["tested"] = (tested or {}).get(app["name"]) or {"state": "none", "sentence": NO_RESULT}
    boards, board_tabs, opened, choice = None, None, None, None
    if waiting["state"] == "list":
        entries = list(waiting["tickets"]) + list(planning.get("tickets", [])) + team
        cut = cut_from_of(lanes_in.cut_from, registration.board.ticket_prefix)
        for entry in entries:
            if entry["ticket"].id in cut:
                entry["cut_from"] = cut[entry["ticket"].id]       # W-J7: only when it has one: a section with none is as it was
        boards = lanes_page.boards(entries, lanes_kept, read_at=lanes_in.read_at, runs=lanes_in.runs, now=now,
                                   presses=_pressed_words(viewer), phases=phases.titles_of(lanes_kept),
                                   standing=lanes_in.kept, cut_from=cut)
        board_tabs = lanes_page.tab_of_ticket(lanes_kept)
        if lanes_in.tags is not None:
            # W-J23: the lanes' filter, the page's by lane: of what the address asks, the tags the lanes carry now on any tab.
            choice = lane_filter.chosen(lane_filter.parse(lanes_in.tags), lane_filter.carried(boards.values()))
        if not waiting["tickets"] and waiting["empty"] in (NOTHING_WAITING, NOTHING_WAITING_PHASE) and any(
                one["count"] for one in boards.values()):
            # W-J18: a ticket he must answer is counted: the head does not say nothing is waiting above a count that says one is.
            waiting["empty"] = NO_ROUND_LABELS_PHASE if phase else NO_ROUND_LABELS
        opened = _opened(entries, lanes_in.card, viewer)
        if opened is not None:
            tab = opened["tab"]           # the open card's own tab: a link to a card lands on it
    if phase:
        # W-J21: narrowed, a project's closed tickets bring no tab into the row (W-J6's rule is of the open tickets; W-J19 had every
        # board read the Archive's list, whose tabs then came back drawn with 0). What an open Archive's address adds by the open list's
        # own names stays, as on a board with no closed ticket.
        archive_tabs = tab_rules.asked_project(asked if sub == archive_rules.SUB_ARCHIVE else "", snapshot.projects if snapshot else {},
                                               snapshot.planning_project_id if snapshot else "")
    page = {"apps": apps, "waiting": waiting, "footer": footer, "planning": planning, "top": sections[TOP_KEY],
            "site_url": registration.dev_origins[0] if registration.dev_origins else "",
            "release_url": "https://%s/release" % registration.qa_host if registration.releases else "",
            "no_result": NO_RESULT, "rerun": rerun or {"state": "absent"}, "harness_said": harness_said or {},
            **_tabs(registration, snapshot, waiting, planning, tab, framed, archive_tabs, sub, boards, board_tabs, phase, lanes_kept,
                    lane_filter.encode(choice) if choice else "")}
    # W-J7: which tickets have a section, for where a link to one leads (pages._index); no part of any print
    page["sections"] = link_sections(snapshot, viewer) if waiting["state"] == "list" else {}
    if boards is not None:
        # W-J5: every tab's board, a tab with no card drawn with its six lanes empty; the open card is not part of any print (open_key).
        # W-J19: each board ends with its Complete lane, from the Archive's kept closed list: in the board's print, never in a count.
        from . import archive_page          # it draws on this module (acts, when_words): imported here, where it is used
        closed = archive_page.complete(snapshot, lanes_in.closed, now, [one["id"] for one in page["tabs"]], phase, lanes_in.kept,
                                       page["sections"], api_base(registration.board.base_url), registration.board.ticket_prefix)
        page["boards"] = {one["id"]: dict(boards.get(one["id"]) or lanes_page.empty_board(lanes_in.kept), label=one["label"],
                                          complete=closed[one["id"]]) for one in page["tabs"]}
        if choice is not None:
            # W-J23: each board's lanes narrowed by the choice, after every count was made (the head's, the tabs', the default tab's)
            page["boards"] = {tab_id: lane_filter.narrow(drawn, choice) for tab_id, drawn in page["boards"].items()}
            page["tag_filter"] = lane_filter.encode(choice)
        page["open_key"] = opened["acts"]["key"] if opened is not None else ""
        page["new_ticket_href"] = tab_rules.address(tab_rules.PLANNING_TAB, framed, "acts-" + NEW_KEY, phase=phase)
        shown = phases.part(everyone, lanes_in.kept, phase, lanes_in.phase, page["tab"], framed, sub, page.get("tag_filter", ""))
        if shown is not None:
            page["phase"] = shown          # W-J6: the head's phases; no part of any print (a narrowed page's version is the phase's)
        page["team"] = team
        # What an Open to answer ticket asks him, from what is kept: no part of any print (read when a panel is opened, W-J12). Only the
        # open card's is drawn: a kept comment is up to 20,000 characters, and a page with every panel's would grow by each ticket whose
        # panel was ever opened. Every other panel says it is being read, and is answered by its own fetch when it is opened.
        agents_by_id = {agent_id: name for name, agent_id in snapshot.agents.items()}
        page["asked"] = {one["ticket"].id: team_rules.asked_of(
            lanes_in.asked.get(one["ticket"].id) if one["acts"]["key"] == page["open_key"] else None, agents_by_id)
            for one in team if one["team"] == team_rules.ANSWER}
    return page


def _team_entries(registration: "Registration", snapshot: Snapshot, viewer: Viewer, sections: Mapping[str, Dict[str, Any]],
                  phase: str = "") -> List[Dict[str, Any]]:
    """W-J12: each team round's section as the page draws it: the panel's content at wide width; in the stacked list (narrow, the bubble's
    window) an Open to answer one is a single line linking to the full page's panel, and an Ask the team one is not shown."""
    board = registration.board
    return [{"ticket": one, "acts": sections[key_of(one.identifier)], "tab": one.tab, "pressed_only": False, "waited": "", "since": None,
             "team": one.kind, "says": one.says, "url": issue_url(board.base_url, board.ticket_prefix, one.identifier),
             "full": tab_rules.address(one.tab, False, extra=(("card", one.identifier),), phase=phase)}
            for one in team_rounds(snapshot, viewer)]


def cut_from_of(kept: Mapping[str, str], prefix: str) -> Dict[str, str]:
    """W-J7: of what is kept beside the open list, the planning tickets of THIS board (its prefix as registered now)."""
    from .ticket_links import is_identifier
    return {ticket: identifier for ticket, identifier in kept.items() if is_identifier(identifier, prefix)}


@dataclass(frozen=True)
class LanesIn:
    """What the six-lane board is drawn from (W-J5): the lanes' kept read and when it was made, the runs as last read, the card the
    address asks to open (as the request gave it: only ever looked up among the page's own sections)."""
    kept: Any
    read_at: Optional[float]
    runs: Any
    card: str = ""
    asked: Mapping[str, Any] = field(default_factory=dict)        # W-J12: ticket id -> what is kept of what it asks him (store.TeamRead)
    phase: str = ""            # W-J6: the filter the address asks for, as the request gave it: only ever compared (phases.chosen)
    # W-J23: the lanes' filter the address asks for (`tags=`), as the request gave it: only ever compared (lane_filter.chosen). None: no
    # filter is drawn (the switch `lane-tag-filter` is off, or the page is the bubble's window).
    tags: Optional[str] = None
    cut_from: Mapping[str, str] = field(default_factory=dict)     # W-J7: ticket id -> the planning ticket it was cut from (store.load_cut_from)
    closed: Any = None         # W-J19: the Archive's kept closed list (store.ArchiveList, or None): the Complete lane is drawn from it


def _opened(entries: Sequence[Dict[str, Any]], asked: str, viewer: Viewer) -> Optional[Dict[str, Any]]:
    """The section drawn open: the one whose identifier the address names, else the one a press without script came back to (its
    sentence is in it). Only a section of this page; what was asked is compared, never drawn."""
    if isinstance(asked, str) and asked:
        found = [entry for entry in entries if entry["ticket"].identifier == asked]
        if found:
            return found[0]
    said = [entry for entry in entries if viewer.said.get(entry["acts"]["key"])]
    return said[0] if said else None


def _pressed_words(viewer: Viewer) -> Dict[str, Dict[str, str]]:
    """Ticket id -> the newest press of it that stands done (its first line, who, when), for the card of a ticket with no section."""
    found: Dict[str, Any] = {}
    for _, one in viewer.presses.values():
        if one is not None and one.state == "done" and viewer.now - one.pressed_at < pressed_rules.PRESSED_KEPT_S:
            if one.ticket not in found or found[one.ticket].pressed_at < one.pressed_at:
                found[one.ticket] = one
    return {ticket: {"first_line": comments.FIRST_LINES.get(one.kind, one.kind), "by": one.username, "when": when_words(one.pressed_at)}
            for ticket, one in found.items()}
