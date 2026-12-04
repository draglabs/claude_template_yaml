"""Settling a press the board did not say it landed.

Reads ONE ticket (the ticket, and its comments only when it still carries the round's label) and acts on the press record. It
never sends the update: the only writes here are to the press record and to the drafts the press carried. The same rule serves the
page's poll of one section, the read of the board behind a page, and the next press.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from . import comments, presses
from .board import Board
from .store import PressRow, Store

# The ticket's newest comments read to find the press's own: it is among the newest, written by the update itself.
COMMENTS_READ = 20
LABEL_GONE = "the ticket no longer carried the label"
COMMENT_THERE = "the press's own comment was on the ticket"


@dataclass(frozen=True)
class Signs:
    carries: bool          # the ticket still carries the round's label
    commented: bool        # the press's own comment is on the ticket


def carries_label(row: Mapping[str, Any], label: str) -> bool:
    return any(isinstance(one, Mapping) and one.get("name") == label for one in row.get("labels") or [])


def held_by(press: PressRow, now: float) -> bool:
    """Whether a press record is one a read may settle: held, or left in flight by a crash (no request holds it any more)."""
    return press.state == "unconfirmed" or (press.state == "inflight" and now - press.pressed_at > presses.STALE_INFLIGHT_S)


def read_comments(board: Board, press: PressRow):
    """The ticket's newest comments, for a press's sign: (the list, ""), or (None, what is known) when they could not be read."""
    listed = board.comments(press.ticket, COMMENTS_READ)
    return (listed.value, "") if listed.ok else (None, "the comments read: " + listed.what_is_known)


def sign_in(listed, press: PressRow) -> bool:
    """Whether those comments hold the press's own. A row with no stored closing lines (made before they were kept) has none."""
    kind = presses.KINDS.get(press.kind)
    return bool(press.closing) and comments.press_comment_found(listed, kind.first_line if kind else "", press.closing.split("\n"), press.pressed_at)


def comment_sign(board: Board, press: PressRow) -> Tuple[Optional[bool], str]:
    """Whether the press's comment is on the ticket: (True or False, ""), or (None, what is known) when the comments could not be
    read. A row with no stored closing lines has no comment sign: False, and nothing is read."""
    if not press.closing:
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
    outcome = presses.settle(presses.gave_up_of(press.pressed_at, press.gave_up_at), began, signs.carries, signs.commented)
    if outcome == presses.LANDED:
        how = COMMENT_THERE if signs.commented and signs.carries else LABEL_GONE
        store.finish_held(press.id, "%s; settled by a read: %s" % (press.answer, how) if press.answer else "settled by a read: " + how)
        store.delete_drafts(press.username, press.draft_ids)
    elif outcome == presses.NOT_LANDED:
        store.give_back_press(press.id, now)
    return outcome
