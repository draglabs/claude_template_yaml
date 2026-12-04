"""Settling a press the board did not say it landed.

Reads ONE ticket (the ticket, and its comments only when it still carries the round's label) and acts on the press record. It
never sends the update: the only writes here are to the press record and to the drafts the press carried. The same rule serves the
page's poll of one section, the read of the board behind a page, and the next press.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Tuple

from . import comments, presses, stays
from .board import Board
from .store import PressRow, Store

log = logging.getLogger("qa")

# The ticket's newest comments read to find the press's own, and to note what was there when a press began. A ticket that got
# more than this many comments after a press began could hide its comment; the label is then the only sign.
COMMENTS_READ = 100
# A held press is read for at most once in this long, whoever asks (a page's poll, another page, the board step).
READ_EVERY_S = 5
# A press given back is looked for again (its comment, landing late) this long after it was given back.
GIVEN_BACK_WATCH_S = 3600
LABEL_GONE = "the ticket no longer carried the label"
COMMENT_THERE = "the press's own comment was on the ticket"
LATE_WORDS = "That press did land after all: your notes are on the ticket already. Nothing was sent."
LATE_UNREAD = ("Nothing was sent: the earlier press of this ticket was given back, and its comments could not be read to see that it "
               "did not land after all (%s). Try again in a moment.")
LATE_ANSWER = "settled by a read: the press's own comment was on the ticket after the button had come back, so it landed late"


@dataclass(frozen=True)
class Signs:
    carries: bool          # the ticket still carries the round's label
    commented: bool        # the press's own comment is on the ticket


def carries_label(row: Mapping[str, Any], label: str) -> bool:
    return any(isinstance(one, Mapping) and one.get("name") == label for one in row.get("labels") or [])


def held_by(press: PressRow, now: float) -> bool:
    """Whether a press record is one a read may settle: held, or left in flight by a crash (no request holds it any more)."""
    return press.state == "unconfirmed" or (press.state == "inflight" and now - press.pressed_at > presses.STALE_INFLIGHT_S)


def ids_now(board: Board, ticket_id: str) -> Tuple[str, str]:
    """The ids of the ticket's comments as JSON, to be kept on a press as what was there when it began; ("", what is known) when
    they could not be read (the press is then settled by the label alone)."""
    listed = board.comments(ticket_id, COMMENTS_READ)
    if not listed.ok:
        return "", "the comments read: " + listed.what_is_known
    return json.dumps([one["id"] for one in listed.value if isinstance(one.get("id"), str)]), ""


def read_comments(board: Board, press: PressRow):
    """The ticket's newest comments, for a press's sign: (the list, ""), or (None, what is known) when they could not be read."""
    listed = board.comments(press.ticket, COMMENTS_READ)
    return (listed.value, "") if listed.ok else (None, "the comments read: " + listed.what_is_known)


def sign_in(listed, press: PressRow) -> bool:
    """Whether those comments hold the press's own. A row with no stored closing lines, or with no note of what was there
    when it began, has no comment sign."""
    kind = presses.KINDS.get(press.kind)
    try:
        seen = json.loads(press.seen_ids) if press.seen_ids else None
    except ValueError:
        seen = None
    return bool(press.closing) and comments.press_comment_found(listed, kind.first_line if kind else "", press.closing.split("\n"), seen)


def comment_sign(board: Board, press: PressRow) -> Tuple[Optional[bool], str]:
    """Whether the press's comment is on the ticket: (True or False, ""), or (None, what is known) when the comments could not be
    read. A row with no comment sign possible has False, and nothing is read."""
    if not press.closing or not press.seen_ids:
        return False, ""
    listed, said = read_comments(board, press)
    return (None, said) if listed is None else (sign_in(listed, press), "")


def read(board: Board, press: PressRow, carries: Optional[bool] = None) -> Tuple[Optional[Signs], str]:
    """The two signs for a press, from the board, for this ticket alone. `carries` is given by a caller that has just read the
    ticket (the label is not asked again). (None, what is known) when a read failed: that settles nothing, and gives nothing back."""
    kind = presses.KINDS.get(press.kind)
    if kind is None:
        return None, "a press this page does not know"
    if carries is None:
        got = board.issue(press.ticket)
        if not got.ok:
            return None, "the re-read: " + got.what_is_known
        carries = carries_label(got.value, kind.remove)
    if not carries:
        return Signs(False, False), ""
    commented, said = comment_sign(board, press)
    if commented is None:
        return None, said
    return Signs(True, commented), ""


def apply(store: Store, press: PressRow, signs: Signs, began: float, now: float) -> str:
    """Acts on the record from what a read that began at `began` found. LANDED: the press stands and exactly the drafts it carried
    go. NOT_LANDED: the record is given back (the button returns, and the drafts stay for the next press). WAIT: nothing changes."""
    gave_up = presses.gave_up_of(press.pressed_at, press.gave_up_at)
    outcome = presses.settle(gave_up, began, signs.carries, signs.commented)
    if not signs.carries:
        end_stay(store, press, began)
    if outcome == presses.LANDED:
        how = COMMENT_THERE if signs.commented and signs.carries else LABEL_GONE
        store.finish_held(press.id, "%s; settled by a read: %s" % (press.answer, how) if press.answer else "settled by a read: " + how)
        if signs.carries and signs.commented:
            store.mark_comment_seen(press.id, now)
        store.delete_drafts(press.username, press.draft_ids)
    elif outcome == presses.NOT_LANDED:
        if store.give_back_press(press.id, now):
            log.warning("press given back: kind=%s ticket=%s no sign after %d s", press.kind, ascii(press.identifier)[1:-1], int(began - gave_up))
    return outcome


def end_stay(store: Store, press: PressRow, at: float) -> None:
    """The press's ticket was seen without the label its round waits on, at `at`: its stay under that label ends (qa/stays.py)."""
    kind = presses.KINDS.get(press.kind)
    if kind is not None and kind.remove in stays.LABELS:          # a rundown keeps its own stay (qa/rundowns.py)
        store.end_stay(press.ticket, kind.remove, at)


def seen_alone(store: Store, press: PressRow, row: Mapping[str, Any], at: float) -> None:
    """The press's ticket as a read of it alone, begun at `at`, found it: without the label its round waits on, its stay ends."""
    kind = presses.KINDS.get(press.kind)
    if kind is not None and not carries_label(row, kind.remove):
        end_stay(store, press, at)


def of_another_stay(store: Store, press: PressRow, row: Mapping[str, Any]) -> bool:
    """Whether the press belongs to an earlier stay of its ticket than the latest one (qa/stays.py), by the stays the store keeps and the
    ticket as just read."""
    kind = presses.KINDS.get(press.kind)
    return kind is not None and kind.remove in stays.LABELS and stays.of_another_stay(press.since, store.latest_stay(press.ticket, kind.remove), row)


def given_back_press(store: Store, ticket_id: str, round_: str, now: float) -> Optional[PressRow]:
    """The newest record of the round, when it is a press that was given back, lately enough to be looked at, with a comment sign."""
    latest = store.latest_press(ticket_id, round_)
    if (latest is None or latest.state != "superseded" or latest.given_back_at is None or not latest.closing or not latest.seen_ids
            or now - latest.given_back_at > GIVEN_BACK_WATCH_S):
        return None
    return latest


def settle_late(store: Store, board: Board, ticket_id: str, round_: str, now: float) -> str:
    """A press that was given back may have landed after all. When the newest record of the round is such a press and its comment
    is on the ticket (the label on or gone), it stands again as done, its drafts go, and "" is not returned: LATE_WORDS is, so a
    caller that was about to send says so and sends nothing. LATE_UNREAD when the comments could not be read; "" when there is
    nothing of the kind. The ticket having come back into the round since (a later stay, qa/stays.py) is no landing."""
    latest = given_back_press(store, ticket_id, round_, now)
    if latest is None:
        return ""
    listed, said = read_comments(board, latest)
    if listed is None:
        return LATE_UNREAD % said
    if not sign_in(listed, latest):
        return ""
    got = board.issue(ticket_id)
    if not got.ok:
        return LATE_UNREAD % ("the re-read: " + got.what_is_known)
    kind = presses.KINDS.get(latest.kind)
    carries = kind is not None and carries_label(got.value, kind.remove)
    if not carries:
        end_stay(store, latest, now)
    if of_another_stay(store, latest, got.value) or not store.restore_done(latest.id, LATE_ANSWER):
        return ""
    if carries:
        store.mark_comment_seen(latest.id, now)          # the comment with the label still on: Finish is offered ten minutes from here
    store.delete_drafts(latest.username, latest.draft_ids)
    return LATE_WORDS
