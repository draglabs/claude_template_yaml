"""The open view keeps itself current (W-H7). Decides only: no request, no file, no clock.

- The page asks for the view's version every POLL_EVERY_S while it is visible (`/view/version`). The version is a digest of what the
  board part of the view would draw for this person now (`version`), with every age taken out: it moves when a ticket arrives or leaves,
  a stage, a count, a press, a note or a draft changes, or the clock makes a change of its own (Finish this press offered, a pressed
  ticket's section ending), and never for a read that found nothing new or an age that grew.
- Ages are kept true on their own, slower period: `ages` is the number of AGES_EVERY_S periods since the epoch, and the page draws
  again when it moves; only what is not busy is re-drawn for an age, and nothing is marked for one.
- A poll that finds the board last tried BOARD_EVERY_S ago or more has the refresher read it behind the request (`Refresher.on_poll`):
  the service reads the board only while a page asks, at most once a period per project, however many pages ask.
- The page backs off when this service does not answer it: each ask waits twice as long as the one before, up to BACKOFF_CEILING_S,
  and the first good answer brings it back to POLL_EVERY_S. These numbers reach the page from here (`config`). When the board does not
  answer, the page keeps asking (an ask costs the board nothing) and says so; it is the service's reads of the board that back off
  (`board_due`), so the page hears of the board's return at its next ask after the read that found it.

A unit of the page (a ticket's article, the New Ticket box, the notes on tickets no longer waiting) and the block of notes and buttons in
it carry a print (`print_of`): "<without ages>.<whole>". The page compares the first half to know a unit changed, and the second to know
only an age did.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Mapping, Optional, Tuple

from .waiting import how_long

# How often a visible page asks for the version.
POLL_EVERY_S = 20
# How often the service reads the board while some page of the project asks: a poll queues a read when the board was last tried this long ago.
BOARD_EVERY_S = 60
# The longest a page waits between asks when this service does not answer it.
BACKOFF_CEILING_S = 120
# While the board does not answer, the service waits before trying it again as long as it has been failing (at least BOARD_EVERY_S),
# and never longer than this: 60, 120, 240, then 300 seconds. A good read brings it back to BOARD_EVERY_S at once.
BOARD_BACKOFF_CEILING_S = 300
# How often the ages on the page ("waiting 3 hours", "as of 5 minutes ago") are drawn again when nothing else changed.
AGES_EVERY_S = 300
# How long the page's live line keeps a sentence it said before clearing it, silently: an event, said once, is not left as a present claim.
SAID_KEPT_S = 60
# W-J8: the floors under the reads a signed-in request can cause, per project and per kind. A request inside a floor is answered from what
# is kept, with its age. The lists (the refresher's steps in FLOORED_STEPS): no more than the shortest wait between two asks of view.js's
# section watches (10 s, the held watch's), so the watch, one reader, reads at every ask. One ticket (a held or given-back press's ticket,
# per press, kept on its row): the held watch's first wait (5 s). A press, a note sent, a switch changed or a settle lifts the lists' floor once.
LISTS_FLOOR_S = 10
TICKET_FLOOR_S = 5
# W-J11: a press that left no record (the board refused its update, or its read of the ticket failed), repeated on the same ticket and of
# the same kind within this long, is answered from that refusal with its age (qa/refusals.py). Any other press is sent at once.
REFUSED_FLOOR_S = 5
# W-J17: a note typed in Notify the team's box whose text equals one this service posted, is posting, or holds as may have been sent on
# that ticket within this long is refused (store.claim_notes): nothing is posted. After it, the same text is sent as any.
NOTE_ONCE_S = 60
# The apps' status addresses are not the board, and a release followed from an open needs them as they are: they are not floored.
FLOORED_STEPS = ("board", "runs", "accepted", "lanes")

# The words waiting.how_long writes: an age, taken out of the first half of a print, with the "as of ... ago" a kept read is drawn with.
_AS_OF = re.compile(r" as of (?:less than a minute|\d+ (?:minute|hour|day)s?) ago")
_AGE = re.compile(r"less than a minute|\b\d+ (?:minute|hour|day)s?\b")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def print_of(value: Any) -> str:
    """The print of what a part of the page is drawn from: the digest without its ages, a dot, the digest of the whole."""
    whole = repr(value)
    return "%s.%s" % (_digest(_AGE.sub("~", _AS_OF.sub("", whole))), _digest(whole))


def head_print(entry: Mapping[str, Any]) -> str:
    """A ticket's head (everything of its entry but its block of notes and buttons)."""
    return print_of(tuple(sorted((key, value) for key, value in entry.items() if key != "acts")))


def acts_print(acts: Mapping[str, Any]) -> str:
    """A block of notes and buttons, less the sentence a press or a note came back with: that is said once, and a block drawn with it
    is the same block as one drawn without it."""
    return print_of(tuple(sorted((key, value) for key, value in acts.items() if key != "said")))


def board_print(board: Mapping[str, Any]) -> str:
    """A tab's board of six lanes (W-J5), less each card's block of notes and buttons: that block is a unit's own, printed with it, and
    a card's press is drawn again from it on the page (view.js) when it is drawn again."""
    lanes = tuple((lane["lane"], tuple(tuple(sorted((key, value) for key, value in card.items() if key != "acts"))
                                       for card in lane["cards"])) for lane in board["lanes"])
    return print_of((tuple(sorted((key, value) for key, value in board.items() if key != "lanes")), lanes))


def _stable(value: Any) -> str:
    return print_of(value).split(".")[0]


def version(page: Mapping[str, Any], lanes: Any) -> str:
    """The version of the board part of a page (view.build's value): its head, its tabs and their counts, and each unit's head and block,
    every one without its ages. The tab on view is not part of it. `lanes`: what of the lanes' kept read would be drawn (lanes.version_part;
    None while nothing usable is kept)."""
    waiting, planning = page["waiting"], page["planning"]
    parts = [
        _stable(tuple(sorted((key, value) for key, value in waiting.items() if key != "tickets"))),
        _stable(tuple(sorted((key, value) for key, value in planning.items() if key not in ("tickets", "new", "orphans")))),
        tuple((tab["id"], tab["label"], tab["count"]) for tab in page["tabs"]),
    ]
    # W-J12: a team round's section is a unit of the page too (its drafts, the notes sent from it); never what he is asked, which is
    # read when its panel is opened and is no part of a print.
    for entry in list(waiting.get("tickets", ())) + list(planning.get("tickets", ())) + list(page.get("team", ())):
        parts.append((entry["acts"]["key"], head_print(entry).split(".")[0], acts_print(entry["acts"]).split(".")[0]))
    for key in ("new", "orphans"):
        if key in planning:
            parts.append((key, acts_print(planning[key]).split(".")[0]))
    parts.append(("lanes", _digest(repr(lanes))))
    if "boards" in page:          # W-J5: the boards drawn, by tab; never the open card (the address's, not what is drawn for him)
        parts.append(("boards", tuple((tab, board_print(board).split(".")[0]) for tab, board in sorted(page["boards"].items()))))
    return _digest(repr(parts))


def ages(now: float) -> int:
    """Which period of AGES_EVERY_S `now` is in: when it moves, the page draws its ages again."""
    return int(now // AGES_EVERY_S)


NEVER_READ = "The board has not been read yet."
HEARD = "Heard from the board %s ago."
NOT_ANSWERING = "The board has not answered: it was last heard from %s ago."
NEVER_ANSWERED = "The board has not answered: it has not been heard from yet."


def heard(read_at: Optional[float], problem: str, tried_at: Optional[float], now: float) -> Tuple[str, bool]:
    """When the board was last heard from, in words, and whether its latest read went well. A failure is the latest try when it left a
    sentence and was made at or after the last good read."""
    failed = bool(problem) and (read_at is None or (tried_at is not None and tried_at >= read_at))
    if failed:
        return (NOT_ANSWERING % how_long(max(0.0, now - read_at)) if read_at is not None else NEVER_ANSWERED), False
    if read_at is None:
        return NEVER_READ, True
    return HEARD % how_long(max(0.0, now - read_at)), True


def board_due(read_at: Optional[float], problem: str, tried_at: Optional[float], now: float) -> bool:
    """Whether a poll should have the board read now: BOARD_EVERY_S after its latest try when that went well, and while it is failing,
    as long after the latest try as it has been failing since the last good read (at least BOARD_EVERY_S, at most
    BOARD_BACKOFF_CEILING_S). Never tried: due."""
    tried = [one for one in (read_at, tried_at) if one is not None]
    if not tried:
        return True
    latest = max(tried)
    _, ok = heard(read_at, problem, tried_at, now)
    wait = backed_off_wait(read_at, tried_at, BOARD_EVERY_S) if not ok else BOARD_EVERY_S
    return now - latest >= wait


def backed_off_wait(read_at: Optional[float], tried_at: Optional[float], least_s: float) -> float:
    """How long a failing read waits after its latest try (`tried_at`) before it is tried again: as long as it has been failing since
    the last good read (`read_at`), at least `least_s`, at most BOARD_BACKOFF_CEILING_S; `least_s` when either is not known (never read).
    The one back-off of the service's reads of the board: the board's own (board_due) and the closed list's (archive.list_due, W-J20)."""
    if read_at is None or tried_at is None:
        return least_s
    return min(max(least_s, tried_at - read_at), BOARD_BACKOFF_CEILING_S)


def lists_floor_s(shorter=None) -> float:
    """The lists' floor in seconds: LISTS_FLOOR_S, or a try run's shorter one (services.PagePeriods, set only by the try harness)."""
    return shorter.lists_floor_ms / 1000 if shorter is not None and shorter.lists_floor_ms is not None else LISTS_FLOOR_S


def ticket_floor_s(shorter=None) -> float:
    """One ticket's floor in seconds: TICKET_FLOOR_S, or a try run's shorter one."""
    return shorter.ticket_floor_ms / 1000 if shorter is not None and shorter.ticket_floor_ms is not None else TICKET_FLOOR_S


def refused_floor_s(shorter=None) -> float:
    """The refused-press floor in seconds: REFUSED_FLOOR_S, or a try run's shorter one. Never longer: no setting holds a press back more."""
    if shorter is None or shorter.refused_floor_ms is None:
        return REFUSED_FLOOR_S
    return min(REFUSED_FLOOR_S, shorter.refused_floor_ms / 1000)


def config(shorter=None) -> Dict[str, int]:
    """What the page's script needs of the numbers above, so the two cannot drift: it reads them from the page. `shorter`: a try run's
    PagePeriods (services.PagePeriods, set only by the try harness), or None."""
    if shorter is not None:
        return {"poll_ms": shorter.poll_ms, "ceiling_ms": shorter.ceiling_ms, "said_ms": shorter.said_ms}
    return {"poll_ms": POLL_EVERY_S * 1000, "ceiling_ms": BACKOFF_CEILING_S * 1000, "said_ms": SAID_KEPT_S * 1000}
