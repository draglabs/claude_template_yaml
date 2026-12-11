"""W-J5: each tab drawn as a board of six lanes (the only full page since W-J16; the bubble's window and a narrow window lay the same page
out as the stacked list). The cards, their lanes and the head's counts, decided from the
lanes' kept read (W-J4, `lanes.kept_of`) and today's sections (view.build's entries). Decides only: no request, no file, no clock.

- **A card for every open ticket the service knows on a tab.** A ticket of the kept open list is in the lane `lanes.lane_of` gave it. A
  ticket today's page has a section for (waiting in a round, a planning ticket, a pressed one keeping its section) is a card too, in its
  section's tab: one still waiting in a round is in that round's lane, by `lanes.lane_of` with the round's label, whatever the open list
  says (the label lists are what its presses go by); one the open list does not hold (not read yet, cut at its limit) is in its round's
  lane. A pressed one that left the lists is in the lane the open list gives it, else in its round's.
- **What waits for him** (`counted`): a card in one of his lanes by a label that asks him to act (`fdr_start`, `fdr_blocked`,
  `fdr_question`, `fdr_qa_1`, `fdr_qa_2`), not a pressed one, and not one whose press the board has not answered (said apart:
  `settling`). `lead_review` and the Lead's unlabelled tickets are shown as accepted and not counted. The head and the tab count it alike.
- **What a card cannot know is not said.** The list row carries no run's history: "not picked up" is said only where the row's
  `startedAt` is null AND this service saw no run on it (no run active at a read, none in the runs it read); "slow" only for an In
  progress card, in that lane SLOW_AFTER_S, with no run now, whose last run known (the runs read, else this service's own sightings)
  is as old. Where neither knows, nothing is said.
- **Cost.** Nothing here reads anything: the board is drawn from what is kept.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import agent_names, lanes, tabs as tab_rules
from .lanes import ACCEPTANCE, BLOCKED, IN_PROGRESS, IN_REVIEW, LANES, NOT_STARTED, QA
from .times import parse_time
from .waiting import how_long

# The width below which the page is the stacked list, in CSS pixels, and the media query the stylesheet and view.js share. Six equal
# columns need about 160 px each to keep an identifier, a two-line title and a button readable: 6 x 160 + 5 gaps + the page's margins.
WIDE_PX = 1100
WIDE_QUERY = "(min-width: %dpx)" % WIDE_PX
# W-J19: seven lanes share the row (Complete ends it). Below this width a lane is under about 160 px, and the stylesheet tightens the row
# (gaps, a lane head's padding and type) so a lane's name breaks between words, never inside one ("Acceptance" at exactly 1100).
ROOMY_PX = 1280
TIGHT_QUERY = "(max-width: %dpx)" % (ROOMY_PX - 1)
# A ticket In progress whose last run known ended this long ago, with none now, is slow (the spec: "six hours with no run").
SLOW_AFTER_S = 6 * 3600

LANE_NAMES = {NOT_STARTED: "Not started", BLOCKED: "Blocked", IN_PROGRESS: "In progress", QA: "QA", IN_REVIEW: "In review",
              ACCEPTANCE: "Acceptance"}
WHOSE = {NOT_STARTED: "Yours", BLOCKED: "Yours, or another ticket", IN_PROGRESS: "The team builds", QA: "Yours",
         IN_REVIEW: "The team reviews", ACCEPTANCE: "Yours"}
# What fills each lane, said under its name: plain words and label names (drawn as code), in order.
FILLS = {
    NOT_STARTED: (("label", "fdr_start"), ("text", "until you press Start")),
    BLOCKED: (("label", "fdr_blocked"), ("label", "fdr_question"), ("text", "wait for you. No label: a blocker link to another ticket")),
    IN_PROGRESS: (("text", "No label: a builder is working on it"),),
    QA: (("label", "fdr_qa_1"),),
    IN_REVIEW: (("text", "No label: the Refactor Developer is working on it"),),
    ACCEPTANCE: (("label", "fdr_qa_2"), ("text", "then"), ("label", "lead_review"), ("text", "once accepted")),
}
# A lane's closing line, said only when it is true of the cards in it (the drawing's three; the Blocked lane's from its counts, closing_of).
CLOSING = {NOT_STARTED: "Nothing here is built until you press Start.",
           IN_REVIEW: "Code review and clean-up after your QA. Each comes to Acceptance next."}
# The ticket's section, which carries its Start button, has not been read yet (a fresh ticket: the lists are read at the next refresh).
START_NOT_READ = "It waits to be started. Its Start button will be here when this page has next read the board."
# How the head says each of his lanes' counts.
DOING = {NOT_STARTED: "to start", BLOCKED: "to answer", QA: "to try", ACCEPTANCE: "to accept"}
# The label a section's round carries, for lanes.lane_of.
ROUND_LABEL = {"start": "fdr_start", "1": "fdr_qa_1", "2": "fdr_qa_2", "planning": "fdr_question"}
HIS_LABELS = ("fdr_start", "fdr_blocked", "fdr_question", "fdr_qa_1", "fdr_qa_2")
ANSWERED_BY_HIM = ("fdr_blocked", "fdr_question")

NOT_READ = "The team's open tickets have not been read yet, so only the tickets waiting for you are in the lanes."
FULL = "The board's list of open tickets came back full (%d tickets): it may hold more than the lanes show."
UNDER = ("A lane shows a ticket of this tab's board project by its label; a label names who must act, so the two lanes where the team is "
         "working have none.")
STOPPED = "Blocked, with no label and no ticket it waits on: nothing will start it by itself."
# Ruled 2026-12-11: a stopped ticket whose row says an open child holds it (lanes.child_of).
STOPPED_CHILD, STOPPED_CHILD_UNNAMED = ("It has an open child ticket, %s. Nothing will start it by itself.",
                                        "It has an open child ticket. Nothing will start it by itself.")
NOT_PICKED_UP = "No run has picked it up yet."
SLOW = "No run seen on it for %s."
TWO_LABELS = "It carries two lane labels, %s, which it should not; it is shown in %s."
STARTS = "It starts by itself when that one closes."
STARTS_ONCE_STARTED = "Once started, it begins by itself when that one closes."
NOT_IN_LIST = "Where it stands is not in the open tickets read."
ACCEPTED = "Accepted: the Lead closes it, and it goes to the Archive."
NOT_COUNTED = "Not counted"
ANSWER_ON_BOARD, OPEN_ON_BOARD = "Answer on the board", "Open on the board"


NUMBERS = ("One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


def in_words(n: int) -> str:
    """A count at the start of a sentence: in words up to twelve, else in figures."""
    return NUMBERS[n - 1] if 1 <= n <= len(NUMBERS) else str(n)


def display_name(name: str) -> str:
    """An agent's name as a card says it: the framework's `FW_` and underscores taken off ("FW_Parallel_Developer": "Parallel Developer")."""
    plain = name[3:] if name.startswith("FW_") else name
    return plain.replace("_", " ").strip() or name


def monogram(name: str) -> str:
    """The first letter or digit of the name's first two words; "" for a name with none (marks and controls are no monogram)."""
    words = ["".join(one for one in word if one.isalnum()) for word in re.split(r"[\s_]+", display_name(name))]
    return "".join(word[0] for word in [one for one in words if one][:2]).upper()


def _ticket_words(ticket: lanes.OpenTicket) -> str:
    holder = ("held by " + display_name(ticket.holder)) if ticket.holder else "held by nobody"
    return "%s, %s." % (LANE_NAMES[ticket.lane], holder)


def _first_line(text: str) -> str:
    """The first line of words of a comment, as plain text: its heading line (`## What to try`) and Markdown's marks left out."""
    for line in (text or "").splitlines():
        words = line.strip()
        if not words or words.startswith("#"):
            continue
        words = re.sub(r"^([-*+>]|\d+\.)\s+", "", words)
        words = re.sub(r"(\*\*|__|`|~~)", "", words)
        return words[:200] + ("…" if len(words) > 200 else "")
    return ""


def runs_of(runs: Any, ticket_id: str) -> List[Mapping[str, Any]]:
    """The runs the runs read kept (pressed.RunsRead: every queued or running run, and the pressed tickets' own) that name this ticket."""
    found = getattr(runs, "runs", ()) if runs is not None else ()
    return [one for one in found if isinstance(one, Mapping) and one.get("issueId") == ticket_id]


def _run_now(ticket: lanes.OpenTicket, mine: Sequence[Mapping[str, Any]]) -> bool:
    return ticket.run_active or any(one.get("status") in ("queued", "running") for one in mine)


def last_run(ticket: lanes.OpenTicket, mine: Sequence[Mapping[str, Any]]) -> Optional[float]:
    """When a run was last known on the ticket: the latest time a run the runs read names began or ended, or this service last saw one
    active; None when neither knows."""
    times = [ticket.run_seen_at] if ticket.run_seen_at is not None else []
    for one in mine:
        times += [at for at in (parse_time(one.get(name)) for name in ("finishedAt", "startedAt", "createdAt")) if at is not None]
    return max(times) if times else None


def not_picked_up(ticket: lanes.OpenTicket, mine: Sequence[Mapping[str, Any]]) -> bool:
    """The board's fact (the row's startedAt null) and this service's own (no run seen active, none in the runs read) agree."""
    return ticket.started is False and ticket.run_seen_at is None and not ticket.run_active and not mine


def is_slow(ticket: lanes.OpenTicket, mine: Sequence[Mapping[str, Any]], read_at: float) -> Tuple[bool, Optional[float]]:
    """(slow, since when no run is known): a ticket In progress for SLOW_AFTER_S (the time its card says it has been in the lane,
    `waited_from`) with no run now, its last run known as long before the read. One that has just come to the lane (sent back from
    QA, its last run days old) is not slow until it has been there that long: the spec's "In progress six hours with no run"."""
    if ticket.lane != IN_PROGRESS or _run_now(ticket, mine):
        return False, None
    last = last_run(ticket, mine)
    return (last is not None and read_at - max(last, ticket.waited_from) >= SLOW_AFTER_S), last


def _waited_words(waited_from: Optional[float], at_least: bool, read_at: float) -> str:
    if waited_from is None:
        return ""
    span = max(0.0, read_at - waited_from)
    return ("at least " if at_least and span >= 60 else "") + how_long(span)


def _press_said(acts: Optional[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    return acts.get("press") if acts else None


def starts_words(started: bool) -> str:
    """The last line of a card's waits-for box: "once started" until a Start of it stands. The card draws it, and so does the block of
    notes and buttons of a Start ticket (its template, view.js), so that a press's answer redraws it at once (W-J16)."""
    return STARTS if started else STARTS_ONCE_STARTED


def _card(ticket: Optional[lanes.OpenTicket], entry: Optional[Mapping[str, Any]], lane: str, by_identifier: Mapping[str, lanes.OpenTicket],
          runs: Any, read_at: float, presses: Mapping[str, Mapping[str, Any]], phase: str = "", cut_from: str = "") -> Dict[str, Any]:
    section = entry is not None
    acts = entry["acts"] if section else None
    shown = entry["ticket"] if section else None
    identifier = shown.identifier if shown is not None else ticket.identifier
    labels = set(ticket.labels if ticket is not None else ())
    team = bool(section and entry.get("team"))          # W-J12: a team round's labels and lane are the open list's alone
    if section and not entry.get("pressed_only") and not team:
        labels.add(ROUND_LABEL.get(getattr(shown, "round", "planning"), "fdr_question"))
    carried = lanes.lane_labels(labels)
    press = _press_said(acts)
    held = bool(press and press.get("unconfirmed"))
    pressed_only = bool(section and entry.get("pressed_only"))
    asks_him = bool(carried) and carried[0] in HIS_LABELS and lane in DOING
    counted = asks_him and not held and not pressed_only
    chips, lines, timed = [], [], None
    if lane == BLOCKED and asks_him and carried[0] in ANSWERED_BY_HIM:
        chips.append("Needs your answer")
    accepted = lane == ACCEPTANCE and (carried[:1] == ("lead_review",) or (not carried and ticket is not None and ticket.holder == agent_names.LEAD))
    if accepted:
        chips += ["Accepted", NOT_COUNTED]
        lines.append(ACCEPTED)
    if held:
        chips.append(NOT_COUNTED)          # marked on the card (_card.html): view.js takes it off when the press settles
    mine = runs_of(runs, ticket.id) if ticket is not None else []
    slow, last = is_slow(ticket, mine, read_at) if ticket is not None else (False, None)
    if slow:
        chips.append("Slow")
        timed = SLOW % how_long(read_at - last)
        lines.append(timed)
    if ticket is not None and not section and lane == IN_PROGRESS and not_picked_up(ticket, mine):
        chips.append("Not picked up")
        lines.append(NOT_PICKED_UP)
    if ticket is not None and ticket.is_stopped:
        chips.append("Stopped")
        lines.append(STOPPED if ticket.child is None else STOPPED_CHILD % ticket.child if ticket.child else STOPPED_CHILD_UNNAMED)
    if lane == NOT_STARTED and not section:
        lines.append(START_NOT_READ)
    if len(carried) > 1:
        lines.append(TWO_LABELS % (" and ".join(carried), LANE_NAMES[lane]))
    elif section and getattr(shown, "both_labels", False):
        lines.append(TWO_LABELS % ("fdr_qa_2 and fdr_qa_1", LANE_NAMES[lane]))
    # What matters now, from what today's section already reads (no read of its own).
    if section and not pressed_only:
        if hasattr(shown, "strategist_last"):
            first = _first_line(shown.strategist_last)
            if first:
                lines.append("The Strategist asks: " + first)
        elif shown.round in ("1", "2"):
            first = _first_line(shown.what_to_try) or shown.summary
            if first:
                lines.append(first)
        elif shown.summary:
            lines.append(shown.summary)
    record = presses.get(ticket.id if ticket is not None else shown.id)
    if record and (not section or team):
        lines.append("%s was pressed by %s on %s." % (record["first_line"], record["by"], record["when"]))
    # A card waiting on a link (no label asking him first): the ticket it waits for and where that one stands.
    count, named = (ticket.blockers, ticket.blocker) if ticket is not None else (getattr(shown, "blockers", 0), getattr(shown, "blocker", ""))
    waits = None
    if count and lane in (BLOCKED, NOT_STARTED) and not (lane == BLOCKED and asks_him):
        other = by_identifier.get(named) if named else None
        waits = {"on": named or "another ticket", "more": count - 1,
                 "stands": _ticket_words(other) if other is not None else NOT_IN_LIST if named else "",
                 # Not started: "once started" until a Start of it stands (pressed with this blocker open, the lists not read again yet).
                 "starts": starts_words(lane != NOT_STARTED or (press is not None and not held))}
    holder = None
    if ticket is not None and (lane in (IN_PROGRESS, IN_REVIEW) or accepted or ticket.is_stopped):
        name = display_name(ticket.holder) if ticket.holder else ""
        holder = {"name": name or "Held by nobody", "mono": monogram(ticket.holder) if ticket.holder else "",
                  "doing": "a run is on it now" if _run_now(ticket, mine) else "",
                  "since": "in this lane " + _waited_words(ticket.waited_from, ticket.at_least, read_at)}
    if section and not pressed_only and entry.get("waited"):
        waited = "waiting " + entry["waited"]
    elif ticket is not None and holder is None:
        waited = "waiting " + _waited_words(ticket.waited_from, ticket.at_least, read_at)
    else:
        waited = ""
    since = (entry.get("since") if "since" in entry else getattr(shown, "since", None)) if section else None
    order = since if since else (ticket.waited_from if ticket is not None else None)
    # A card with no section leads to the ticket on the board, and says so (the spec's owner, 2026-12-10; W-J12 builds what would open).
    board_link = "" if section else ANSWER_ON_BOARD if (lane == BLOCKED and asks_him and carried[0] in ANSWERED_BY_HIM) else \
        OPEN_ON_BOARD if slow else ""
    # What the Blocked lane's closing line counts: a card waiting for his answer, or one waiting on another ticket.
    waits_for = "answer" if lane == BLOCKED and asks_him and carried[0] in ANSWERED_BY_HIM else "link" if waits is not None else ""
    title = ticket.title if ticket is not None else shown.title
    # The card's own content, for the page to tell a card that changed from one that did not (view.js: "1 ticket changed."): what it
    # says of the ticket, and never a time that moves by itself (how long, the slow line's hours)
    # or "Longest wait" (another ticket's doing, added by `boards`).
    said = (identifier, title, tuple(chips), tuple(one for one in lines if one is not timed),
            tuple(sorted(waits.items())) if waits else None, (holder["name"], holder["doing"]) if holder else None, board_link)
    if phase:           # W-J6: only a card with a phase has it in what it says (a card with none is as it was before)
        said += (phase,)
    if cut_from:        # W-J7: the planning ticket it was cut from, only on a card that names one
        said += ("cut_from", cut_from)
    mark = hashlib.sha256(repr(said).encode("utf-8")).hexdigest()[:12]
    card = {"mark": mark, "key": "t-" + re.sub(r"[^A-Za-z0-9_-]", "-", identifier), "identifier": identifier, "board_link": board_link,
            "waits_for": waits_for,
            "title": title, "lane": lane, "tab": entry["tab"] if section else ticket.tab,
            "section": section, "acts": acts, "chips": chips, "lines": lines, "waits": waits, "holder": holder, "waited": waited,
            "counted": counted, "held": held, "order": order}
    if phase:
        card["phase"] = phase
    if cut_from:
        card["cut_from"] = cut_from
    return card


def _lane_of_entry(entry: Mapping[str, Any], ticket: Optional[lanes.OpenTicket]) -> str:
    """A section's lane: by its round's label while it waits in the round; a pressed one by the open list, else its round's."""
    shown = entry["ticket"]
    if (entry.get("pressed_only") or entry.get("team")) and ticket is not None:
        return ticket.lane
    return lanes.lane_of((ROUND_LABEL.get(getattr(shown, "round", "planning"), "fdr_question"),), "", 0, "")


def boards(entries: Sequence[Mapping[str, Any]], kept: Optional[lanes.Kept], *, read_at: Optional[float], runs: Any, now: float,
           presses: Mapping[str, Mapping[str, Any]], phases: Optional[Mapping[str, str]] = None,
           standing: Optional[lanes.Kept] = None, cut_from: Optional[Mapping[str, str]] = None) -> Dict[str, Dict[str, Any]]:
    """Each tab's board, by tab id: its six lanes in order, each with its cards (the longest-waiting first), the head's count and its
    parts by lane, how many presses are settling, and what is said of the open list. `entries`: today's sections (view.build's waiting
    and planning entries); `presses`: ticket id -> the newest press of it that stands (first line, by, when), for a card with no section;
    `read_at`: when the kept read was made; `phases`: ticket id -> its phase's title (W-J6, phases.titles_of), for those with one;
    `standing`: the whole kept read when `kept` is narrowed to a phase (W-J6): where a ticket waited on stands is looked up in it;
    `cut_from`: ticket id -> the planning ticket it was cut from (W-J7), for those with one."""
    phases = phases or {}
    cut_from = cut_from or {}
    read_at = read_at if read_at is not None else now
    tickets = list(kept.tickets) if kept is not None else []
    by_id = {one.id: one for one in tickets}
    by_identifier = {one.identifier: one for one in (standing.tickets if standing is not None else tickets)}
    cards: List[Dict[str, Any]] = []
    sectioned = set()
    for entry in entries:
        shown = entry["ticket"]
        if shown.id in sectioned:
            continue
        sectioned.add(shown.id)
        ticket = by_id.get(shown.id)
        cards.append(_card(ticket, entry, _lane_of_entry(entry, ticket), by_identifier, runs, read_at, presses, phases.get(shown.id, ""),
                           cut_from.get(shown.id, "")))
    for ticket in tickets:
        if ticket.id not in sectioned:
            cards.append(_card(ticket, None, ticket.lane, by_identifier, runs, read_at, presses, phases.get(ticket.id, ""),
                               cut_from.get(ticket.id, "")))
    notes = notes_of(kept)
    found: Dict[str, Dict[str, Any]] = {}
    for one in cards:
        found.setdefault(one["tab"], []).append(one)
    result = {}
    for tab, mine in found.items():
        counted = [one for one in mine if one["counted"]]
        if len(counted) > 1:
            longest = min(counted, key=lambda one: (one["order"] is None, one["order"] or 0.0, one["identifier"]))
            longest["chips"].insert(0, "Longest wait")
        lanes_drawn = lanes_of(mine)
        parts = ["%d %s" % (sum(1 for one in counted if one["lane"] == lane), DOING[lane]) for lane in LANES
                 if lane in DOING and any(one["lane"] == lane for one in counted)]
        result[tab] = {"lanes": lanes_drawn, "count": len(counted), "parts": parts, "settling": sum(1 for one in mine if one["held"]),
                       "notes": list(notes)}
    return result


def notes_of(kept: Optional[lanes.Kept]) -> List[str]:
    """What is said of the open list on every board: not read yet, came back full, rows that could not be read."""
    if kept is None:
        return [NOT_READ]
    notes = [FULL % kept.came] if kept.full else []
    if kept.unreadable:
        notes.append("%d ticket%s from the board could not be read." % (kept.unreadable, "" if kept.unreadable == 1 else "s"))
    return notes


def closing_of(lane: str, cards: Sequence[Dict[str, Any]]) -> str:
    """The lane's closing line, only when it is true of its cards: none for an empty lane; the Blocked lane's from what its cards wait for, "the other(s)" only when every card not waiting for him waits on another ticket."""
    if not cards:
        return ""
    if lane != BLOCKED:
        return CLOSING.get(lane, "")
    answer = sum(1 for one in cards if one["waits_for"] == "answer")
    link = sum(1 for one in cards if one["waits_for"] == "link")
    said = []
    if answer:
        said.append("%s %s for your answer." % (in_words(answer), "waits" if answer == 1 else "wait"))
    if link:
        if answer and answer + link == len(cards):
            subject = "The other" if link == 1 else "The others"
        else:
            subject = in_words(link)
        said.append("%s %s" % (subject, "waits for another ticket and starts by itself." if link == 1 else
                               "wait for another ticket and start by themselves."))
    return " ".join(said)


def lanes_of(cards: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The six lanes in order, each with its cards, the longest-waiting first (a card whose time is not known last)."""
    drawn = []
    for lane in LANES:
        here = sorted((one for one in cards if one["lane"] == lane),
                      key=lambda one: (one["order"] is None, one["order"] or 0.0, one["identifier"]))
        drawn.append({"lane": lane, "name": LANE_NAMES[lane], "whose": WHOSE[lane], "fills": FILLS[lane], "closing": closing_of(lane, here),
                      "cards": [{key: value for key, value in one.items() if key not in ("order", "waits_for")} for one in here],
                      "count": len(here)})
    return drawn


def tab_of_ticket(kept: Optional[lanes.Kept]) -> Dict[str, str]:
    """The tabs the kept open tickets are in, with what the board names each project: a tab for every board project with an open ticket."""
    if kept is None:
        return {}
    names = dict(kept.projects)
    found = {}
    for one in kept.tickets:
        if one.tab.startswith(tab_rules.PROJECT_PREFIX):
            found[one.tab] = names.get(one.tab[len(tab_rules.PROJECT_PREFIX):], "")
        elif one.tab == tab_rules.UNKNOWN_TAB:
            found[one.tab] = tab_rules.UNKNOWN_WORDS
    return found


def empty_board(kept: Optional[lanes.Kept]) -> Dict[str, Any]:
    """The board of a tab with no card: every lane in its place, empty."""
    return {"lanes": lanes_of(()), "count": 0, "parts": [], "settling": 0, "notes": notes_of(kept)}
