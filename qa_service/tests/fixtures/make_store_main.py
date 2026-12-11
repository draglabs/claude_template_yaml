"""Writes `store_main.sql`, the press records a store written by main at 8e78206 (before W-J2) holds, one for each way a press could end
there. Every row is made by that commit's own code (its store, its settling rule, its fake board), never written by hand, so the sentences
are exactly the ones main wrote. Not a test, and not run by the suite: the dump it wrote is kept beside it, and the carry-over is tested on
that (tests/test_press_outcome.py).

    git archive 8e78206 qa_service | tar -x -C <scratch>/main
    <the service's python> qa_service/tests/fixtures/make_store_main.py <scratch>/main/qa_service qa_service/tests/fixtures/store_main.sql
"""
import json
import os
import sqlite3
import sys
import tempfile

main_code, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, main_code)

from qa import presses, settle  # noqa: E402
from qa.fakes.board import FakeBoard  # noqa: E402
from qa.store import Store  # noqa: E402

NOW = 1_800_000_000.0
LEAD = "agent-lead"
AGENTS = {"FW_Paperclip_Lead": LEAD, "FW_Refactor_Developer": "agent-refactor"}
CLOSING = "By: alice\nDeployed commit: abc123"


def comment_of(press, notes=(), at=NOW + 50):
    """The press's own comment as the board would hold it."""
    kind = presses.KINDS[press.kind]
    lines = [kind.first_line, ""]
    for note in notes:
        lines += ["> " + note, ""]
    return {"id": "c-%d" % press.id, "body": "\n".join(lines + CLOSING.split("\n")) + "\n",
            "createdAt": "2027-01-15T08:01:00Z", "authorType": "user"}


def standing(ticket, kind="accept"):
    """The ticket as a read with it in hand finds it standing as the press sets it."""
    if kind == "start":
        return {"id": ticket, "identifier": ticket.upper(), "labels": [], "status": "in_progress"}
    return {"id": ticket, "identifier": ticket.upper(), "labels": [{"id": "label-3", "name": "lead_review"}], "labelIds": ["label-3"],
            "status": "in_progress", "assigneeAgentId": LEAD}


def whole_ticket(ticket):
    """A ticket as the board answers an update with it: every field, the description long (made up)."""
    return {"id": ticket, "companyId": "company-1", "projectId": "p1", "goalId": None, "parentId": None, "identifier": ticket.upper(),
            "title": "T " + ticket, "description": "## What\n\n" + "A made-up line of the ticket's description.\n" * 60,
            "status": "in_progress", "priority": "medium", "assigneeAgentId": LEAD, "assigneeUserId": None,
            "labelIds": ["label-3"], "labels": [{"id": "label-3", "name": "lead_review"}],
            "createdAt": "2027-01-15T08:00:00.000Z", "updatedAt": "2027-01-15T08:01:00.000Z"}


def main():
    work = tempfile.mkdtemp()
    path = os.path.join(work, "store.sqlite3")
    store = Store(path)
    board = FakeBoard()

    def record(ticket, kind="accept", notes=(), closing=CLOSING, seen="[]", waits_on=None):
        round_ = presses.KINDS[kind].round
        drafts = [store.save_draft("alice", ticket, round_, note, NOW) for note in notes]
        return store.record_press(ticket=ticket, round=round_, since=NOW - 3600, kind=kind, username="alice", now=NOW, commit="abc123",
                                  draft_ids=drafts, identifier=ticket.upper(), title="T " + ticket, project="App", summary="S",
                                  project_id="p1", comment_end=closing, seen_ids=seen, waits_on=waits_on)

    def held(ticket, kind="accept", notes=(), closing=CLOSING, known="the update: no answer after 30 s"):
        pid = record(ticket, kind, notes, closing)
        store.mark_unconfirmed(pid, NOW + 30, known)
        return store.latest_press(ticket, presses.KINDS[kind].round)

    def settled(press, carries, commented, body="", applied=False, in_hand=True, began=NOW + 200):
        signs = settle.Signs(carries, commented, settle.blind(press), body, applied, in_hand)
        return settle.apply(store, press, signs, began, began)

    # The board answered the update: its answer kept (an Accept, and both Starts: no blocker, and one open).
    for ticket, kind, waits in (("id-landed", "accept", None), ("id-start", "start", ()), ("id-start-waits", "start", ("ACM-62",))):
        pid = record(ticket, kind, waits_on=waits)
        store.finish_press(pid, json.dumps({"id": ticket, "status": "in_progress"}))
    # Recorded, in flight (a crash between the record and the answer), and held: no answer yet.
    record("id-inflight")
    held("id-held", known="the update: no answer after 30 s; the re-read: the ticket still carried fdr_qa_2")
    # Given back: no sign of it two minutes after the give-up (the answer is still what was known).
    settled(held("id-given-back"), carries=True, commented=False)
    # Settled by a read: its own comment on the ticket; with a note not in it; the label gone where its comment cannot be looked for.
    one = held("id-comment")
    settled(one, carries=False, commented=True, body=comment_of(one)["body"])
    one = held("id-note-kept", notes=("went with it",))
    settled(one, carries=False, commented=True, body=comment_of(one)["body"])
    settled(held("id-label-gone", closing=""), carries=False, commented=False)
    settled(held("id-blind", notes=("may have gone",), closing=""), carries=False, commented=False)
    # W-H15 and W-H16: the label gone and no comment of the press, read with the ticket in hand (as it sets it, or not), or from the lists.
    settled(held("id-not-reached", notes=("rode with it",)), carries=False, commented=False)
    settled(held("id-landed-itself", notes=("rode with it",)), carries=False, commented=False, applied=True)
    settled(held("id-lists-only"), carries=False, commented=False, in_hand=False)
    settled(held("id-start-itself", kind="start"), carries=False, commented=False, applied=True)
    # From the lists alone, then upgraded by a later read with the ticket in hand standing as the press sets it (settle.upgrade).
    settled(held("id-upgraded"), carries=False, commented=False, in_hand=False)
    assert settle.upgrade(store, [standing("id-upgraded")], AGENTS) == 1
    # Given back, then its comment found after all (settle.settle_late): landed late, with and without a note kept as a draft.
    for ticket, notes, said in (("id-late", (), "went"), ("id-late-kept", ("not in its comment",), "kept")):
        one = held(ticket, notes=notes)
        settled(one, carries=True, commented=False)
        board.comments_by_issue[ticket] = [comment_of(one)]
        board.issues[ticket] = standing(ticket)
        assert settle.settle_late(store, board, ticket, "2", NOW + 300) == (settle.LATE_KEPT if notes else settle.LATE_WORDS), said
    # W-H15, then its comment seen after all on a ticket that waits again (an earlier stay's press: the record left as it was).
    settled(held("id-reached-after"), carries=False, commented=False)
    store.mark_comment_seen(store.latest_press("id-reached-after", "2").id, NOW + 400)
    # One a crash left in flight, settled by a read that found its comment (no "what is known" before it).
    pid = record("id-crash")
    one = store.latest_press("id-crash", "2")
    settled(one, carries=False, commented=True, body=comment_of(one)["body"])
    # A press that stood, its ticket back in the round since: history.
    pid = record("id-came-back")
    store.finish_press(pid, json.dumps({"id": "id-came-back"}))
    store.supersede_press(pid)
    # Answers no rule of main's wrote: a done row an earlier test wrote so, and the board's answer cut at its 2000 characters.
    store.finish_held(held("id-unmatched").id, "settled by a read")
    pid = record("id-cut")
    store.finish_press(pid, json.dumps({"id": "id-cut", "description": "x" * 3000})[:2000])
    # W-J2 fix 1. The board's answer to an update is the whole ticket, longer than the 2000 characters kept: cut mid-JSON, on a press
    # that stands and on one whose ticket came back into the round since (made-up ticket, the board's field names).
    for ticket in ("id-whole", "id-whole-came-back"):
        pid = record(ticket)
        store.finish_press(pid, json.dumps(whole_ticket(ticket))[:2000])
        if ticket == "id-whole-came-back":
            store.supersede_press(pid)
    # The sentence bccd9f2 to efeb705 (3 December) wrote for an update with no answer whose re-read found the label gone, one for each
    # label (kind.remove): written here as that version's handler wrote it (main's handler words it otherwise).
    for ticket, kind in (("id-lost-qa-1", "complete"), ("id-lost-qa-2", "accept"), ("id-lost-question", "write")):
        pid = record(ticket, kind)
        store.finish_press(pid, "the board's answer was lost; the ticket no longer carried %s" % presses.KINDS[kind].remove)

    with sqlite3.connect(path) as conn, open(out, "w", encoding="utf-8") as dump:
        for line in conn.iterdump():
            if line.startswith("INSERT INTO \"presses\"") or line.startswith("CREATE TABLE presses") or not line.startswith("INSERT"):
                dump.write(line + "\n")


main()
