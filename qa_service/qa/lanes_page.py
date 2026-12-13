"""W-J5, W-J22: each tab drawn as a board of lanes, and the lanes are the board's own statuses (the only full page since W-J16; the
bubble's window and a narrow window lay the same page out as the stacked list). The cards, their lanes and the head's counts, decided
from the lanes' kept read (W-J4, `lanes.kept_of`) and today's sections (view.build's entries). Decides only: no request, no file, no
clock.

- **A card for every open ticket the service knows on a tab, in the lane of its status** (Backlog, Todo, In Progress, In Review, Blocked;
  Done, the closed tickets, ends the row: archive_page.complete). No rule but the status places a card. A ticket today's page has a
  section for (waiting in a round, a planning ticket, a pressed one keeping its section) is a card too, in its section's tab: one still
  waiting in a round is in that round's status (round 1 and 2 In Review, Start the Backlog, a planning ticket Blocked: what the round's
  list holds it by), whatever an older open list says; a pressed one that left the lists is in the lane the open list gives it.
- **Tags** (a ticket's labels, as the board names them) are on every card, and the board's head lists every tag on the tab, with how
  many cards carry it. A card with no tag where its status has tags (In Progress, In Review; Blocked when it waits on no ticket) says so.
- **What waits for him** (`counted`, the one count of the tab, the head, the stack and the window): every Backlog card; an In Review
  card tagged `fdr_qa_1` or `fdr_qa_2`; a Blocked card tagged `fdr_blocked` or `fdr_question`. Not a pressed one, and not one whose press
  the board has not answered (said apart: `settling`).
- **What a card cannot know is not said.** The list row carries no run's history: "not picked up" is said only where the row's
  `startedAt` is null AND this service saw no run on it (no run active at a read, none in the runs it read); "slow" only for an In
  Progress card, in that lane SLOW_AFTER_S, with no run now, whose last run known (the runs read, else this service's own sightings)
  is as old. Where neither knows, nothing is said.
- **Cost.** Nothing here reads anything: the board is drawn from what is kept.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import lanes, tabs as tab_rules
from .lanes import BACKLOG, BLOCKED, IN_PROGRESS, IN_REVIEW, LANES, TODO
from .presses import DONE          # the board's statuses, named once (presses.py); `presses` itself is a parameter's name here
from .times import parse_time
from .waiting import how_long

# The width below which the page is the stacked list, in CSS pixels, and the media query the stylesheet and view.js share. Six equal
# columns need about 160 px each to keep an identifier, a two-line title and a button readable: 6 x 160 + 5 gaps + the page's margins.
WIDE_PX = 1100
WIDE_QUERY = "(min-width: %dpx)" % WIDE_PX
# A ticket In Progress whose last run known ended this long ago, with none now, is slow (the spec: "six hours with no run").
SLOW_AFTER_S = 6 * 3600

# DONE: the closed tickets' lane, which ends the row (archive_page.complete): in the spec's table, and so in its policy, but no open status.
# The spec's table (W-J22): each lane named as Paperclip names its status, the tags there, who acts.
LANE_NAMES = {BACKLOG: "Backlog", TODO: "Todo", IN_PROGRESS: "In Progress", IN_REVIEW: "In Review", BLOCKED: "Blocked"}
WHOSE = {BACKLOG: "Nobody, until you start it", TODO: "Its builder picks it up", IN_PROGRESS: "The builder, refactor developer or Lead",
         IN_REVIEW: "You", BLOCKED: "You, the Strategist, or another ticket", DONE: "Nobody"}
LANE_TAGS = lanes.LANE_TAGS
# W-J24: a lane's head shows fact (the tags its cards carry, W-J23's buttons); the policy, the spec's table row of its status (the tags it
# is meant to hold, and who acts), is the tooltip on its name. Each line is drawn as words and tags (code), in order.
POLICY_TAGS, POLICY_NONE, POLICY_WHO = "Tags meant for this lane:", "none", "Who acts:"
TAGS_ALSO = {BLOCKED: ", or none when it waits on another ticket"}
POLICY = {lane: {"tags": tuple(("label", one) for one in LANE_TAGS.get(lane, ())) or (("text", POLICY_NONE),),
                 "also": TAGS_ALSO.get(lane, ""), "whose": WHOSE[lane]} for lane in LANES + (DONE,)}
# A lane's closing line, said only when it is true of the cards in it (the Blocked lane's from its counts, closing_of).
CLOSING = {BACKLOG: "Nothing here is built until you press Start."}
# The ticket's section, which carries its Start button, has not been read yet (a fresh ticket: the lists are read at the next refresh).
START_NOT_READ = "It waits to be started. Its Start button will be here when this page has next read the board."
# What a counted card asks of him, and how the head says each count.
FIRST_TAG, SECOND_TAG = "fdr_qa_1", "fdr_qa_2"
ANSWERED_BY_HIM = ("fdr_blocked", "fdr_question")
DOING = (("start", "to start"), ("try", "to try"), ("accept", "to accept"), ("answer", "to answer"))
# The tag a section's round carries (a section of a round whose ticket the open list does not hold yet).
ROUND_LABEL = {"1": FIRST_TAG, "2": SECOND_TAG, "planning": "fdr_question"}
ROUND_LANE = {"1": IN_REVIEW, "2": IN_REVIEW, "start": BACKLOG, "planning": BLOCKED}

NOT_READ = "The team's open tickets have not been read yet, so only the tickets waiting for you are in the lanes."
FULL = "The board's list of open tickets came back full (%d tickets): it may hold more than the lanes show."
UNDER = "A ticket is in the lane of its status on the board. Its tags say which stop it is at there, and who acts."
STRANGE = "%s in a status this page does not know (%s), so in no lane."
NO_TAG = "It has no tag."
# Ruled 2026-12-11: a Blocked ticket whose row says an open child holds it (lanes.child_of). A child is not a blocker.
CHILD, CHILD_UNNAMED = ("It has an open child ticket, %s. Nothing will start it by itself.",
                       "It has an open child ticket. Nothing will start it by itself.")
NO_PERSON = "No person is assigned to it, so it has no button here: a ticket In Review is handed on by the person it is assigned to."
NO_ROUND_TAG = "It carries neither fdr_qa_1 nor fdr_qa_2, so it has no button here."
NOT_PICKED_UP = "No run has picked it up yet."
SLOW = "No run seen on it for %s."
STARTS = "It starts by itself when that one closes."
STARTS_ONCE_STARTED = "Once started, it begins by itself when that one closes."
NOT_IN_LIST = "Where it stands is not in the open tickets read."
NOT_COUNTED = "Not counted"
ANSWER_ON_BOARD, OPEN_ON_BOARD = "Answer on the board", "Open on the board"
A_PERSON, NOBODY = "A person", "Nobody"


NUMBERS = ("One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


def in_words(n: int) -> str:
    """A count at the start of a sentence: in words up to twelve, else in figures."""
    return NUMBERS[n - 1] if 1 <= n <= len(NUMBERS) else str(n)


def display_name(name: str) -> str:
    """An agent's name as a monogram reads it: the framework's `FW_` and underscores taken off ("FW_Parallel_Developer": "Parallel
    Developer"). A card names the holder as the board names it (holder_name)."""
    plain = name[3:] if name.startswith("FW_") else name
    return plain.replace("_", " ").strip() or name


def monogram(name: str) -> str:
    """The first letter or digit of the name's first two words; "" for a name with none (marks and controls are no monogram)."""
    words = ["".join(one for one in word if one.isalnum()) for word in re.split(r"[\s_]+", display_name(name))]
    return "".join(word[0] for word in [one for one in words if one][:2]).upper()


def holder_name(ticket: lanes.OpenTicket) -> str:
    """Who holds the ticket, as the board names them (W-J22): the agent's name; a person (the service reads no names of people, so a
    person is said as one); nobody."""
    return ticket.holder or (A_PERSON if ticket.person else "An agent this page does not know" if ticket.assignee_id else NOBODY)


def _ticket_words(ticket: lanes.OpenTicket) -> str:
    return "%s, held by %s." % (LANE_NAMES.get(ticket.lane, ticket.lane), holder_name(ticket))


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
    """(slow, since when no run is known): a ticket In Progress for SLOW_AFTER_S (the time its card says it has been in the lane,
    `waited_from`) with no run now, its last run known as long before the read. One that has just come to the lane (sent back from
    QA, its last run days old) is not slow until it has been there that long: the spec's "In Progress six hours with no run"."""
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


def doing_of(lane: str, tags: Sequence[str]) -> str:
    """What a card in this lane with these tags asks of him (DOING's key), "" for nothing: the one rule of the count (W-J22)."""
    if lane == BACKLOG:
        return "start"
    if lane == IN_REVIEW and SECOND_TAG in tags:
        return "accept"
    if lane == IN_REVIEW and FIRST_TAG in tags:
        return "try"
    if lane == BLOCKED and any(one in tags for one in ANSWERED_BY_HIM):
        return "answer"
    return ""


def _card(ticket: Optional[lanes.OpenTicket], entry: Optional[Mapping[str, Any]], lane: str, by_identifier: Mapping[str, lanes.OpenTicket],
          runs: Any, read_at: float, presses: Mapping[str, Mapping[str, Any]], phase: str = "", cut_from: str = "") -> Dict[str, Any]:
    section = entry is not None
    acts = entry["acts"] if section else None
    shown = entry["ticket"] if section else None
    identifier = shown.identifier if shown is not None else ticket.identifier
    tags = set(ticket.labels if ticket is not None else ())
    team = bool(section and entry.get("team"))          # W-J12: a team round's tags and lane are the open list's alone
    pressed_only = bool(section and entry.get("pressed_only"))
    if section and not pressed_only and not team and getattr(shown, "round", "planning") in ROUND_LABEL:
        tags.add(ROUND_LABEL[getattr(shown, "round", "planning")])
    tags_drawn = sorted(tags)
    press = _press_said(acts)
    held = bool(press and press.get("unconfirmed"))
    doing = doing_of(lane, tags_drawn)
    counted = bool(doing) and not held and not pressed_only
    chips, lines, timed = [], [], None
    if doing == "answer":
        chips.append("Needs your answer")
    if held:
        chips.append(NOT_COUNTED)          # marked on the card (_card.html): view.js takes it off when the press settles
    mine = runs_of(runs, ticket.id) if ticket is not None else []
    slow, last = is_slow(ticket, mine, read_at) if ticket is not None else (False, None)
    if slow:
        chips.append("Slow")
        timed = SLOW % how_long(read_at - last)
        lines.append(timed)
    if ticket is not None and not section and lane in (TODO, IN_PROGRESS) and not_picked_up(ticket, mine):
        chips.append("Not picked up")
        lines.append(NOT_PICKED_UP)
    count, named = (ticket.blockers, ticket.blocker) if ticket is not None else (getattr(shown, "blockers", 0), getattr(shown, "blocker", ""))
    waiting_on = bool(count) and lane in (BLOCKED, BACKLOG) and doing != "answer"
    his_tags = [one for one in tags_drawn if one in lanes.TAGS]
    if lane in (IN_PROGRESS, IN_REVIEW) and not his_tags or lane == BLOCKED and not his_tags and not waiting_on:
        lines.append(NO_TAG)
    if lane == BLOCKED and ticket is not None and ticket.child is not None and not waiting_on:
        lines.append(CHILD % ticket.child if ticket.child else CHILD_UNNAMED)
    if lane == IN_REVIEW and ticket is not None and not pressed_only and not ticket.person:
        lines.append(NO_PERSON)
    elif lane == IN_REVIEW and his_tags and not (FIRST_TAG in tags or SECOND_TAG in tags):
        lines.append(NO_ROUND_TAG)
    if lane == BACKLOG and not section:
        lines.append(START_NOT_READ)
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
    # A card waiting on another ticket (no tag asking him): the ticket it waits for, where that one stands, that it starts by itself.
    waits = None
    if waiting_on:
        other = by_identifier.get(named) if named else None
        waits = {"on": named or "another ticket", "more": count - 1,
                 "stands": _ticket_words(other) if other is not None else NOT_IN_LIST if named else "",
                 # The Backlog: "once started" until a Start of it stands (pressed with this blocker open, the lists not read again yet).
                 "starts": starts_words(lane != BACKLOG or (press is not None and not held))}
    holder = None
    if ticket is not None:
        name = holder_name(ticket)
        holder = {"name": name, "mono": monogram(ticket.holder) if ticket.holder else "",
                  "doing": "a run is on it now" if _run_now(ticket, mine) else "",
                  "since": "in this lane " + _waited_words(ticket.waited_from, ticket.at_least, read_at)}
    if section and not pressed_only and entry.get("waited"):
        waited = "waiting " + entry["waited"]
    elif ticket is not None and doing:
        waited = "waiting " + _waited_words(ticket.waited_from, ticket.at_least, read_at)
    else:
        waited = ""
    since = (entry.get("since") if "since" in entry else getattr(shown, "since", None)) if section else None
    order = since if since else (ticket.waited_from if ticket is not None else None)
    # A card with no section leads to the ticket on the board, and says so (the spec's owner, 2026-12-10; W-J12 builds what would open).
    board_link = "" if section else ANSWER_ON_BOARD if doing == "answer" else OPEN_ON_BOARD if slow else ""
    # What the Blocked lane's closing line counts: a card waiting for his answer, or one waiting on another ticket.
    waits_for = "answer" if doing == "answer" else "link" if waits is not None else ""
    title = ticket.title if ticket is not None else shown.title
    # The card's own content, for the page to tell a card that changed from one that did not (view.js: "1 ticket changed."): what it
    # says of the ticket, and never a time that moves by itself (how long, the slow line's hours)
    # or "Longest wait" (another ticket's doing, added by `boards`).
    said = (identifier, title, tuple(chips), tuple(one for one in lines if one is not timed),
            tuple(sorted(waits.items())) if waits else None, (holder["name"], holder["doing"]) if holder else None, board_link,
            tuple(tags_drawn))
    if phase:           # W-J6: only a card with a phase has it in what it says (a card with none is as it was before)
        said += (phase,)
    if cut_from:        # W-J7: the planning ticket it was cut from, only on a card that names one
        said += ("cut_from", cut_from)
    mark = hashlib.sha256(repr(said).encode("utf-8")).hexdigest()[:12]
    card = {"mark": mark, "key": "t-" + re.sub(r"[^A-Za-z0-9_-]", "-", identifier), "identifier": identifier, "board_link": board_link,
            "waits_for": waits_for, "tags": tags_drawn, "doing": doing,
            "title": title, "lane": lane, "tab": entry["tab"] if section else ticket.tab,
            "section": section, "acts": acts, "chips": chips, "lines": lines, "waits": waits, "holder": holder, "waited": waited,
            "counted": counted, "held": held, "order": order}
    if phase:
        card["phase"] = phase
    if cut_from:
        card["cut_from"] = cut_from
    return card


def _lane_of_entry(entry: Mapping[str, Any], ticket: Optional[lanes.OpenTicket]) -> str:
    """A section's lane: its round's status while it waits in the round (the round's list holds it so); a pressed or team one by the open
    list, else its round's."""
    shown = entry["ticket"]
    if (entry.get("pressed_only") or entry.get("team")) and ticket is not None:
        return ticket.lane
    return ROUND_LANE.get(getattr(shown, "round", "planning"), BLOCKED)


def boards(entries: Sequence[Mapping[str, Any]], kept: Optional[lanes.Kept], *, read_at: Optional[float], runs: Any, now: float,
           presses: Mapping[str, Mapping[str, Any]], phases: Optional[Mapping[str, str]] = None,
           standing: Optional[lanes.Kept] = None, cut_from: Optional[Mapping[str, str]] = None) -> Dict[str, Dict[str, Any]]:
    """Each tab's board, by tab id: its lanes in order, each with its cards (the longest-waiting first), the head's count and its parts,
    the tags on the tab with their counts, how many presses are settling, and what is said of the open list. `entries`: today's sections
    (view.build's waiting and planning entries); `presses`: ticket id -> the newest press of it that stands (first line, by, when), for a
    card with no section; `read_at`: when the kept read was made; `phases`: ticket id -> its phase's title (W-J6, phases.titles_of), for
    those with one; `standing`: the whole kept read when `kept` is narrowed to a phase (W-J6): where a ticket waited on stands is looked up
    in it; `cut_from`: ticket id -> the planning ticket it was cut from (W-J7), for those with one."""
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
        parts = ["%d %s" % (sum(1 for one in counted if one["doing"] == key), words) for key, words in DOING
                 if any(one["doing"] == key for one in counted)]
        tags: Dict[str, int] = {}
        for one in mine:
            for tag in one["tags"]:
                tags[tag] = tags.get(tag, 0) + 1
        result[tab] = {"lanes": lanes_drawn, "count": len(counted), "parts": parts, "settling": sum(1 for one in mine if one["held"]),
                       "notes": list(notes), "tags": sorted(tags.items())}
    return result


def notes_of(kept: Optional[lanes.Kept]) -> List[str]:
    """What is said of the open list on every board: not read yet, came back full, rows that could not be read, statuses not known."""
    if kept is None:
        return [NOT_READ]
    notes = [FULL % kept.came] if kept.full else []
    if kept.unreadable:
        notes.append("%d ticket%s from the board could not be read." % (kept.unreadable, "" if kept.unreadable == 1 else "s"))
    if kept.strange:
        total = sum(count for _, count in kept.strange)
        notes.append(STRANGE % ("One ticket is" if total == 1 else "%d tickets are" % total,
                                ", ".join("%s: %d" % (status, count) for status, count in kept.strange)))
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
    """The lanes in order, each with its cards, the longest-waiting first (a card whose time is not known last)."""
    drawn = []
    for lane in LANES:
        here = sorted((one for one in cards if one["lane"] == lane),
                      key=lambda one: (one["order"] is None, one["order"] or 0.0, one["identifier"]))
        drawn.append({"lane": lane, "name": LANE_NAMES[lane], "whose": WHOSE[lane], "closing": closing_of(lane, here),
                      "cards": [{key: value for key, value in one.items() if key not in ("order", "waits_for", "doing")} for one in here],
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
    return {"lanes": lanes_of(()), "count": 0, "parts": [], "settling": 0, "notes": notes_of(kept), "tags": []}
