"""Settling a press the board did not say it landed.

Reads ONE ticket (the ticket, and its comments) and acts on the press record. It
never sends the update: the only writes here are to the press record and to the drafts the press carried. The same rule serves the
page's poll of one section, the read of the board behind a page, and the next press.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from . import comments, presses, stays
from .board import Board
from .store import PressRow, Store

log = logging.getLogger("qa")

# The ticket's newest comments read to find the press's own, and to note what was there when a press began. A ticket that got
# more than this many comments after a press began could hide its comment; the label is then the only sign.
COMMENTS_READ = 100
# A press given back is looked for again (its comment, landing late) this long after it was given back.
GIVEN_BACK_WATCH_S = 3600
LABEL_GONE = "the ticket no longer carried the label"
COMMENT_THERE = "the press's own comment was on the ticket"
# W-H15: what a press whose comment did not reach the ticket is recorded as (only what the read found), and what a press whose comment
# cannot be looked for keeps its notes as.
NO_COMMENT = "the ticket no longer carried the label and the press's own comment was not on it"
BLIND = "the ticket no longer carried the label, and the press's comment could not be looked for, so its notes are kept as may have been sent"
# A note whose words are not in the press's comment did not go with it, whatever the press came to: it stays his draft (a draft he changed
# after it was given back; a comment that is the press's by the id rule and carries none of it).
NOTE_KEPT = presses.NOTE_KEPT
LATE_WORDS = "That press did land after all: your notes are on the ticket already. Nothing was sent."
LATE_KEPT = ("That press did land after all, but a note that went with it is not in its comment: it is still here as your draft. "
             "Nothing was sent.")
LATE_UNREAD = ("Nothing was sent: the earlier press of this ticket was given back, and its comments could not be read to see that it "
               "did not land after all (%s). Try again in a moment.")
LATE_ANSWER = "settled by a read: the press's own comment was on the ticket after the button had come back, so it landed late"


@dataclass(frozen=True)
class Signs:
    carries: bool          # the ticket still waits where the press was made (presses.waits_here: the round's tag, or the Backlog)
    commented: bool        # the press's own comment is on the ticket
    blind: bool = False    # the press's comment cannot be looked for (no closing lines, or no note of what was there when it began)
    body: str = ""         # the press's own comment, as it is on the ticket
    applied: bool = False  # the read had the ticket in hand, and it stood as the press sets it (applied_by)
    in_hand: bool = True   # the read had the ticket itself in hand (False: the board step, from its lists alone)


def blind(press: PressRow) -> bool:
    """Whether a press's own comment cannot be looked for: a row with no closing lines kept, or no note of the comments that were on the
    ticket when it began (that read failed, or the row is older than the columns)."""
    return not press.closing or not press.seen_ids


def applied_by(row: Optional[Mapping[str, Any]], press: PressRow, agents: Optional[Mapping[str, str]]) -> bool:
    """Whether the ticket, as a read that had it in hand found it, stands as this press sets it (W-J22: the status, the assignee and the
    tag the press set): in progress, handed to the press's agent with no person left on it, carrying the tag the press adds and not the
    one it took off. False when it does not, and when it cannot be told (no row in hand, a press that names no agent of its own, or the
    agent's id is not kept): nothing is claimed then."""
    kind = presses.KINDS.get(press.kind)
    if kind is not None and kind.name == "start":
        return presses.start_applied(row, press)          # out of the Backlog, as the press set it
    wanted = (press.agent or None) if kind is not None and kind.agent == "" else \
        (agents or {}).get(kind.agent) if kind is not None and kind.agent else None
    if row is None or not wanted:
        return False
    return (row.get("assigneeAgentId") == wanted and row.get("status") == presses.IN_PROGRESS
            and (not kind.hand_over or not presses.person_of(row)) and not carries_label(row, kind.remove)
            and (not kind.add or carries_label(row, kind.add)))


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


def ids_and_comments(board: Board, ticket_id: str) -> Tuple[str, str, Optional[List[Any]]]:
    """As ids_now, and the comments read with it (None when they could not be read): a press reads them once (W-J22: Send back finds in
    them who wrote the latest `## What to try`)."""
    listed = board.comments(ticket_id, COMMENTS_READ)
    if not listed.ok:
        return "", "the comments read: " + listed.what_is_known, None
    return json.dumps([one["id"] for one in listed.value if isinstance(one.get("id"), str)]), "", list(listed.value)


def read_comments(board: Board, press: PressRow):
    """The ticket's newest comments, for a press's sign: (the list, ""), or (None, what is known) when they could not be read."""
    listed = board.comments(press.ticket, COMMENTS_READ)
    return (listed.value, "") if listed.ok else (None, "the comments read: " + listed.what_is_known)


def own_comment_in(listed, press: PressRow) -> str:
    """The press's own comment among those comments, or "". A row with no stored closing lines, or with no note of what was there
    when it began, has no comment sign."""
    kind = presses.KINDS.get(press.kind)
    try:
        seen = json.loads(press.seen_ids) if press.seen_ids else None
    except ValueError:
        seen = None
    if not press.closing:
        return ""
    return comments.press_comment_body(listed, kind.first_line if kind else "", press.closing.split("\n"), seen) or ""


def own_comment(board: Board, press: PressRow) -> Tuple[Optional[str], str]:
    """The press's own comment on the ticket: (its body, ""), ("", "") when it is not there, or (None, what is known) when the comments
    could not be read. A row with no comment sign possible has "", and nothing is read."""
    if blind(press):
        return "", ""
    listed, said = read_comments(board, press)
    return (None, said) if listed is None else (own_comment_in(listed, press), "")


def take_sent_drafts(store: Store, press: PressRow, body: str) -> int:
    """The press's comment is on the ticket: the presser's drafts for that ticket whose words are in that comment are on the board
    and go (the ones it carried, and one typed since with the same words, in whatever round: it is never posted a second time). One
    the press carried whose words are not there stays his draft, as it is. How many of those stayed."""
    mine = [one for one in store.drafts_of(press.username) if one.ticket == press.ticket]
    there = [one.id for one in mine if comments.carries_note(body, one.body)]
    store.delete_drafts(press.username, there)
    return len([one for one in mine if one.id in set(press.draft_ids) and one.id not in there])


def read(board: Board, press: PressRow, carries: Optional[bool] = None, row: Optional[Mapping[str, Any]] = None,
         agents: Optional[Mapping[str, str]] = None) -> Tuple[Optional[Signs], str]:
    """The two signs for a press, from the board, for this ticket alone: the label (one read of the ticket), and the press's own comment
    (one read of its comments), whether the label is on or gone: the label gone is landed only with the comment there (W-H15). `carries`
    is given by a caller that has just read the ticket or the list (the label is not asked again), with the ticket's `row` when it
    has it; `agents` is the board's agent ids by name, as kept: with both, the signs say whether the ticket stands as the press sets it
    (no board call is made for that). (None, what is known) when a read failed: that settles nothing, and gives nothing back."""
    kind = presses.KINDS.get(press.kind)
    if kind is None:
        return None, "a press this page does not know"
    if carries is None:
        got = board.issue(press.ticket)
        if not got.ok:
            return None, "the re-read: " + got.what_is_known
        carries, row = presses.waits_here(got.value, kind), got.value
    body, said = own_comment(board, press)
    if body is None:
        return None, said
    return Signs(carries, bool(body), blind(press), body, not carries and applied_by(row, press, agents), row is not None), ""


def apply(store: Store, press: PressRow, signs: Signs, began: float, now: float) -> str:
    """Acts on the record from what a read that began at `began` found. LANDED: the press stands and exactly the drafts it carried
    go (a press whose comment could not be looked for keeps them, as may have been sent). NOT_LANDED: the record is given back (the
    button returns, and the drafts stay for the next press). LEFT: the record is kept as one whose comment did not reach the ticket,
    with whether the ticket stood as the press sets it, and the drafts it carried are the person's unsent drafts again; nothing is
    posted for them. WAIT: nothing changes."""
    gave_up = presses.gave_up_of(press.pressed_at, press.gave_up_at)
    outcome = presses.settle(gave_up, began, signs.carries, signs.commented, not signs.blind)
    if not signs.carries:
        end_stay(store, press, began)
    if outcome != presses.WAIT and press.draft_ids:
        # W-J20: the notes that rode it, as the once rule (store.note_sends) keeps them: settled by what this read found, before any
        # draft goes. Sent: those whose words its comment carries; held, when whether it is there cannot be told; else freed.
        carried = [one.body for one in store.drafts_of(press.username) if one.id in set(press.draft_ids)]
        if outcome == presses.LANDED and signs.commented:
            store.settle_press_notes(press.id, now, sent=[one for one in carried if comments.carries_note(signs.body, one)])
        elif outcome == presses.LANDED:
            store.settle_press_notes(press.id, now, held=carried)
        else:
            store.settle_press_notes(press.id, now)
    if outcome == presses.LANDED:
        how, ended = ((COMMENT_THERE, presses.ENDED_COMMENT_SEEN) if signs.commented
                      else (BLIND, presses.ENDED_LABEL_GONE_NOTES_HELD) if signs.blind and press.draft_ids
                      else (LABEL_GONE, presses.ENDED_LABEL_GONE))
        if signs.commented and take_sent_drafts(store, press, signs.body):
            how, ended = how + "; " + NOTE_KEPT, presses.ENDED_COMMENT_SEEN_NOTE_KEPT
        store.finish_held(press.id, "%s; settled by a read: %s" % (press.answer, how) if press.answer else "settled by a read: " + how, ended)
        if signs.carries and signs.commented:
            store.mark_comment_seen(press.id, now)
        if not signs.commented:
            store.hold_drafts(press.username, press.draft_ids)          # never said sent, never lost: he decides (Send again, Discard)
    elif outcome == presses.LEFT:
        found = NO_COMMENT + ("; " + presses.APPLIED if signs.applied else "" if signs.in_hand else "; " + presses.NOT_IN_HAND)
        said = "%s; settled by a read: %s" % (press.answer, found) if press.answer else "settled by a read: " + found
        # W-H16: the ticket stands as the press sets it, so the press landed: it stands as done, the remark kept. Its notes are given
        # back all the same (their words are on no comment). Otherwise the record is W-H15's: its comment did not reach the ticket.
        landed = (store.landed_unsent(press.id, now, said) if signs.applied else
                  store.unsent_press(press.id, now, said, presses.ENDED_DID_NOT_REACH if signs.in_hand else presses.ENDED_DID_NOT_REACH_UNSEEN))
        if landed:
            log.warning("press comment not on the ticket: kind=%s ticket=%s the label is gone%s", press.kind,
                        ascii(press.identifier)[1:-1], ", and " + presses.APPLIED if signs.applied else "")
    elif outcome == presses.NOT_LANDED:
        if store.give_back_press(press.id, now):
            log.warning("press given back: kind=%s ticket=%s no sign after %d s", press.kind, ascii(press.identifier)[1:-1], int(began - gave_up))
    return outcome


def end_stay(store: Store, press: PressRow, at: float) -> None:
    """The press's ticket was seen without the label its round waits on, at `at`: its stay under that label ends (qa/stays.py)."""
    kind = presses.KINDS.get(press.kind)
    if kind is not None:
        store.end_stay(press.ticket, presses.stop_of(kind), at)


def seen_alone(store: Store, press: PressRow, row: Mapping[str, Any], at: float) -> None:
    """The press's ticket as a read of it alone, begun at `at`, found it: without the label its round waits on, its stay ends."""
    kind = presses.KINDS.get(press.kind)
    if kind is not None and not presses.waits_here(row, kind):
        end_stay(store, press, at)


def of_another_stay(store: Store, press: PressRow, row: Mapping[str, Any]) -> bool:
    """Whether the press belongs to an earlier stay of its ticket than the latest one (qa/stays.py), by the stays the store keeps and the
    ticket as just read."""
    kind = presses.KINDS.get(press.kind)
    return kind is not None and stays.of_another_stay(press.since, store.latest_stay(press.ticket, presses.stop_of(kind)), row)


def given_back_press(store: Store, ticket_id: str, round_: str, now: float) -> Optional[PressRow]:
    """The newest record of the round, when it is a press that was given back (or one that landed without its comment, W-H16), lately
    enough to be looked at, with a comment sign: its comment may still turn up."""
    latest = store.latest_press(ticket_id, round_)
    if (latest is None or not (latest.state == "superseded" or presses.landed_unsent(latest)) or latest.given_back_at is None
            or not latest.closing or not latest.seen_ids or now - latest.given_back_at > GIVEN_BACK_WATCH_S):
        return None
    return latest


def upgrade(store: Store, rows: Sequence[Mapping[str, Any]], agents: Optional[Mapping[str, str]]) -> int:
    """W-H16: a read the service makes anyway had these tickets in hand. A press recorded by the board step as one whose comment did not
    reach the ticket (it had only its lists: NOT_IN_HAND), still the newest of its round and of the ticket's latest stay, whose ticket now
    stands as it sets it, landed: it stands as done, the remark kept. No board call is made, and nothing is ever put back the other way.
    How many were upgraded."""
    by_id = {row.get("id"): row for row in rows if isinstance(row, Mapping) and isinstance(row.get("id"), str)}
    upgraded = 0
    for press in store.all_presses() if by_id else ():
        row, kind = by_id.get(press.ticket), presses.KINDS.get(press.kind)
        if (row is None or kind is None or press.state != "superseded" or press.unsent_at is None
                or not presses.not_seen_in_hand(press) or presses.waits_here(row, kind) or not applied_by(row, press, agents)):
            continue
        latest = store.latest_press(press.ticket, press.round)
        if latest is None or latest.id != press.id or of_another_stay(store, press, row):
            continue
        if store.upgrade_landed(press.id, "%s; a later read: %s" % (press.answer, presses.APPLIED)):
            upgraded += 1
            log.warning("press comment not on the ticket: kind=%s ticket=%s a later read found it landed, and %s", press.kind,
                        ascii(press.identifier)[1:-1], presses.APPLIED)
    return upgraded


def settle_late(store: Store, board: Board, ticket_id: str, round_: str, now: float) -> str:
    """A press that was given back may have landed after all. When the newest record of the round is such a press and its comment
    is on the ticket (the label on or gone), it stands again as done, the drafts whose words are in that comment go, and "" is not
    returned: LATE_WORDS is (LATE_KEPT when a draft stayed), so a caller that was about to send says so and sends nothing. LATE_UNREAD when the comments could not be read; "" when there is
    nothing of the kind. The ticket having come back into the round since (a later stay, qa/stays.py) is no landing."""
    latest = given_back_press(store, ticket_id, round_, now)
    if latest is None:
        return ""
    listed, said = read_comments(board, latest)
    if listed is None:
        return LATE_UNREAD % said
    body = own_comment_in(listed, latest)
    if not body:
        return ""
    got = board.issue(ticket_id)
    if not got.ok:
        return LATE_UNREAD % ("the re-read: " + got.what_is_known)
    kind = presses.KINDS.get(latest.kind)
    carries = kind is not None and presses.waits_here(got.value, kind)
    if not carries:
        end_stay(store, latest, now)
    if of_another_stay(store, latest, got.value):
        take_sent_drafts(store, latest, body)          # the press is not restored, but a note its comment holds is on the board: it rides no other press
        if latest.unsent_at is not None:
            store.mark_comment_seen(latest.id, now)    # it was said not to have reached the ticket: that is taken back (presses.reached_after_all)
        return ""
    kept = take_sent_drafts(store, latest, body)
    if not store.restore_done(latest.id, LATE_ANSWER + "; " + NOTE_KEPT if kept else LATE_ANSWER,
                              presses.ENDED_LANDED_LATE_NOTE_KEPT if kept else presses.ENDED_LANDED_LATE):
        return ""
    if carries:
        store.mark_comment_seen(latest.id, now)          # the comment with the label still on: Finish is offered ten minutes from here
    return LATE_KEPT if kept else LATE_WORDS
