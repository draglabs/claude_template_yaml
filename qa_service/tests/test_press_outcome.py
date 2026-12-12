"""W-J2: the press record carries a code for how the press ended (`outcome`, one declared list, presses.OUTCOMES), written with its answer and
nowhere else. The answer stays the sentence it was; nothing decides by its words. A store written before the column is carried over once,
by the sentences it holds: a row whose sentence matches none is `unknown` and behaves as it did; no settled press is judged again.

The store written by main is `fixtures/store_main.sql`, made by main's own code at 8e78206 (fixtures/make_store_main.py says how): every
row in it was written by that commit's store and settling rule, none by hand. Everything here is the fake board on a fixed clock."""
import ast
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import unittest

import helpers  # noqa: F401  (puts the service on the path)
import test_unsent_notes as u
from qa import presses, settle, view
from qa.fakes.board import FakeBoard
from qa.store import Store

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "store_main.sql")
QA = os.path.join(os.path.dirname(HERE), "qa")

# The four endings behaviour keyed on before W-J2, as main wrote them: what the carried-over codes must agree with, row by row.
APPLIED_WORDS = "the ticket stood as the press sets it"
NOT_IN_HAND_WORDS = "the ticket itself was not in hand to see how it stood"
NOTE_KEPT_WORDS = "a note that went with it is not in its comment, and is kept as a draft"
BLIND_WORDS = ("the ticket no longer carried the label, and the press's comment could not be looked for, so its notes are kept as may have "
               "been sent")

# Each row of the store main wrote, and the code it is carried over to.
CARRIED = {
    "id-landed": presses.ENDED_LANDED, "id-start": presses.ENDED_LANDED, "id-start-waits": presses.ENDED_LANDED,
    "id-inflight": presses.ENDED_PENDING, "id-held": presses.ENDED_HELD, "id-given-back": presses.ENDED_GIVEN_BACK,
    "id-comment": presses.ENDED_COMMENT_SEEN, "id-note-kept": presses.ENDED_COMMENT_SEEN_NOTE_KEPT,
    "id-label-gone": presses.ENDED_LABEL_GONE, "id-blind": presses.ENDED_LABEL_GONE_NOTES_HELD,
    "id-not-reached": presses.ENDED_DID_NOT_REACH, "id-landed-itself": presses.ENDED_LANDED_WITHOUT_COMMENT,
    "id-lists-only": presses.ENDED_DID_NOT_REACH_UNSEEN, "id-start-itself": presses.ENDED_LANDED_WITHOUT_COMMENT,
    "id-upgraded": presses.ENDED_LANDED_WITHOUT_COMMENT, "id-late": presses.ENDED_LANDED_LATE,
    "id-late-kept": presses.ENDED_LANDED_LATE_NOTE_KEPT, "id-reached-after": presses.ENDED_DID_NOT_REACH,
    "id-crash": presses.ENDED_COMMENT_SEEN, "id-came-back": presses.ENDED_LANDED,
    "id-unmatched": presses.ENDED_UNKNOWN,
    # W-J2 fix 1: the board's answer cut at the 2000 characters kept (a ticket answered whole is longer), standing or come back since;
    # and the sentence of 3 December for an update with no answer whose re-read found the label gone.
    "id-cut": presses.ENDED_LANDED, "id-whole": presses.ENDED_LANDED, "id-whole-came-back": presses.ENDED_LANDED,
    "id-lost-qa-1": presses.ENDED_LABEL_GONE, "id-lost-qa-2": presses.ENDED_LABEL_GONE, "id-lost-question": presses.ENDED_LABEL_GONE,
}
# The rows the live store's first carry-over called unknown, which the fix carries again (all but id-unmatched, which no rule wrote).
WERE_UNKNOWN = ("id-cut", "id-whole", "id-whole-came-back", "id-lost-qa-1", "id-lost-qa-2", "id-lost-question", "id-unmatched")

NOW = 1_800_000_000.0
LEAD = "agent-lead"
AGENTS = {"FW_Paperclip_Lead": LEAD, "FW_Refactor_Developer": "agent-refactor"}
CLOSING = "By: alice\nDeployed commit: abc123"


def main_wrote(path):
    """A store file as main left it: its schema and its press rows (fixtures/store_main.sql)."""
    with closing_conn(path) as conn, open(FIXTURE, encoding="utf-8") as dump:
        conn.executescript(dump.read())
    return path


class closing_conn:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        self.conn.commit()
        self.conn.close()


def rows_of(path):
    """Every column of every press row, by ticket, straight from the file."""
    with closing_conn(path) as conn:
        conn.row_factory = sqlite3.Row
        return {row["ticket"]: dict(row) for row in conn.execute("select * from presses")}


def without(rows, column):
    return {ticket: {k: v for k, v in row.items() if k != column} for ticket, row in rows.items()}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "store.sqlite3")


class CarryOverTest(Tmp):
    def test_each_row_main_wrote_gets_the_code_of_how_it_ended_by_the_sentence_it_holds(self):
        main_wrote(self.path)
        store = Store(self.path)
        got = {one.ticket: one.outcome for one in store.all_presses()}
        self.assertEqual(got, CARRIED)
        self.assertEqual({ticket: row["outcome"] for ticket, row in rows_of(self.path).items()}, CARRIED)          # kept in the file

    def test_nothing_else_of_any_row_changes_no_settled_press_is_judged_again(self):
        main_wrote(self.path)
        before = rows_of(self.path)
        self.assertNotIn("outcome", next(iter(before.values())))
        Store(self.path)
        self.assertEqual(without(without(rows_of(self.path), "outcome"), "agent"), before)    # W-J22: the new column, empty

    def test_the_codes_say_what_the_four_endings_said_on_every_row_main_wrote(self):
        main_wrote(self.path)
        for row in Store(self.path).all_presses():
            with self.subTest(row.ticket):
                self.assertEqual(presses.landed_without_comment(row), row.answer.endswith(APPLIED_WORDS))
                self.assertEqual(presses.not_seen_in_hand(row), row.answer.endswith(NOT_IN_HAND_WORDS))
                self.assertEqual(presses.note_kept(row), row.answer.endswith(NOTE_KEPT_WORDS))
                self.assertEqual(presses.kept_as_maybe_sent(row), row.answer.endswith(BLIND_WORDS))
                # The rules built on them, as main had them.
                self.assertEqual(presses.landed_unsent(row), row.state == "done" and row.unsent_at is not None
                                 and row.answer.endswith(APPLIED_WORDS) and row.comment_seen_at is None)
                self.assertEqual("itself landed" in view.unsent_words(row, True), row.answer.endswith(APPLIED_WORDS))

    def test_a_row_whose_sentence_matches_none_is_unknown_and_none_of_the_rules_takes_it(self):
        main_wrote(self.path)
        store = Store(self.path)
        row = store.latest_press("id-unmatched", "2")
        self.assertEqual(row.outcome, presses.ENDED_UNKNOWN)
        self.assertEqual((row.state, presses.landed_unsent(row), presses.note_kept(row), presses.kept_as_maybe_sent(row),
                          presses.not_seen_in_hand(row), presses.landed_without_comment(row)), ("done", False, False, False, False, False))

    def test_the_fixture_s_cut_answers_are_cut_where_the_handler_cut_them(self):
        main_wrote(self.path)
        rows = rows_of(self.path)
        for ticket, state in (("id-cut", "done"), ("id-whole", "done"), ("id-whole-came-back", "superseded")):
            self.assertEqual((len(rows[ticket]["answer"]), rows[ticket]["answer"][0], rows[ticket]["state"]), (2000, "{", state), ticket)
        self.assertEqual([len(rows[one]["answer"]) for one in ("id-lost-qa-1", "id-lost-qa-2", "id-lost-question")], [66, 66, 70])


    def test_words_of_an_ending_anywhere_but_the_end_of_an_answer_choose_no_code(self):
        """The board's answer is kept as it came (a ticket's title and description are in it): an ending's words inside it, or inside
        any answer, are not how the press ended. Only an answer cut off just after them reads as main read it (it searched the end)."""
        for ending, code in ((APPLIED_WORDS, presses.ENDED_LANDED_WITHOUT_COMMENT), (NOT_IN_HAND_WORDS, presses.ENDED_DID_NOT_REACH_UNSEEN),
                             (NOTE_KEPT_WORDS, presses.ENDED_COMMENT_SEEN_NOTE_KEPT), (BLIND_WORDS, presses.ENDED_LABEL_GONE_NOTES_HELD)):
            said = json.dumps({"id": "t", "description": "x %s y" % ending})
            with self.subTest(ending):
                self.assertEqual(presses.carried_over(said, "done", False, False), presses.ENDED_LANDED)
                self.assertEqual(presses.carried_over(ending + "; and what a later rule added", "done", False, False), presses.ENDED_UNKNOWN)
                self.assertEqual(presses.carried_over(ending + ".", "superseded", False, False), presses.ENDED_UNKNOWN)
                self.assertEqual(presses.carried_over(said[:said.index(ending) + len(ending)], "done", False, False), code)

    def test_it_runs_once_a_store_already_carried_over_is_left_as_it_is(self):
        main_wrote(self.path)
        Store(self.path)
        first = rows_of(self.path)
        with closing_conn(self.path) as conn:        # a code a later rule wrote is never carried over again from the sentence
            conn.execute("update presses set outcome = ? where ticket = 'id-held'", (presses.ENDED_GIVEN_BACK,))
        Store(self.path)
        Store(self.path)
        again = rows_of(self.path)
        self.assertEqual(again["id-held"]["outcome"], presses.ENDED_GIVEN_BACK)
        again["id-held"]["outcome"] = first["id-held"]["outcome"]
        self.assertEqual(again, first)

    def test_a_row_with_no_code_yet_is_read_by_its_sentence_as_before_and_never_as_no_ending(self):
        """A row an earlier version writes while this one has the store open (a restart that overlaps a slow shutdown, a rollback)
        has no code until the next open: every read of it gives the code its sentence carries, so the rules take it as they did."""
        main_wrote(self.path)
        store = Store(self.path)
        want = {one.ticket: one for one in store.all_presses()}
        with closing_conn(self.path) as conn:        # as that earlier version leaves its rows: the column there, and empty
            conn.execute("update presses set outcome = null")
        self.assertEqual({one.ticket: one for one in store.all_presses()}, want)
        for ticket, row in want.items():
            self.assertEqual(store.latest_press(ticket, row.round), row)
        self.assertEqual(store.live_press("id-landed-itself", "2").outcome, presses.ENDED_LANDED_WITHOUT_COMMENT)
        self.assertEqual({row["outcome"] for row in rows_of(self.path).values()}, {None})          # a read writes nothing

    def test_a_store_being_written_by_another_thread_is_carried_over_and_the_writes_keep_their_codes(self):
        main_wrote(self.path)
        writer_store = Store(self.path)
        with closing_conn(self.path) as conn:        # as main left it again: the column is there now, and empty
            conn.execute("update presses set outcome = null")
        failures, written = [], []

        def write():
            try:
                for one in range(40):
                    pid = writer_store.record_press(ticket="w-%d" % one, round="1", since=NOW, kind="complete", username="bob", now=NOW,
                                                    commit="abc123", comment_end=CLOSING, seen_ids="[]")
                    writer_store.mark_unconfirmed(pid, NOW + 30, "the update: no answer after 30 s")
                    if one % 2:
                        writer_store.finish_held(pid, "settled by a read: " + settle.COMMENT_THERE, presses.ENDED_COMMENT_SEEN)
                    written.append(pid)
            except BaseException as error:        # noqa: BLE001  (said by the test below)
                failures.append(error)

        def reopen():
            try:
                for _ in range(5):
                    Store(self.path)
            except BaseException as error:        # noqa: BLE001
                failures.append(error)

        threads = [threading.Thread(target=write)] + [threading.Thread(target=reopen) for _ in range(4)]
        for one in threads:
            one.start()
        for one in threads:
            one.join(60)
        self.assertEqual(failures, [])
        self.assertEqual(len(written), 40)
        got = {one.ticket: one.outcome for one in Store(self.path).all_presses()}
        self.assertEqual({ticket: got[ticket] for ticket in CARRIED}, CARRIED)
        self.assertEqual({got["w-%d" % one] for one in range(0, 40, 2)}, {presses.ENDED_HELD})
        self.assertEqual({got["w-%d" % one] for one in range(1, 40, 2)}, {presses.ENDED_COMMENT_SEEN})


class CarriedOverRuleTest(unittest.TestCase):
    """W-J2 fix 1: the nine shapes the live store's carry-over gave (state, answer length, first character), and their neighbours."""

    CUT = json.dumps({"id": "t", "description": "a line of it\n" * 400})[:2000]

    def test_a_board_answer_cut_at_the_2000_characters_kept_landed_standing_or_come_back_since(self):
        self.assertEqual(len(self.CUT), 2000)
        with self.assertRaises(ValueError):
            json.loads(self.CUT)
        self.assertEqual(presses.carried_over(self.CUT, "done", False, False), presses.ENDED_LANDED)
        self.assertEqual(presses.carried_over(self.CUT, "superseded", False, False), presses.ENDED_LANDED)

    def test_only_at_the_kept_maximum_and_only_from_a_brace(self):
        whole = json.dumps({"id": "t", "d": "x" * 1980})
        self.assertEqual(len(whole), 2000)
        self.assertEqual(presses.carried_over(whole, "done", False, False), presses.ENDED_LANDED)          # whole: it parses
        for odd in (self.CUT[:1999], self.CUT[:1000], '{"id": "x", "desc', "[" + self.CUT[1:], "x" + self.CUT[1:], self.CUT + "}"):
            with self.subTest(len(odd)):
                self.assertEqual(presses.carried_over(odd, "done", False, False), presses.ENDED_UNKNOWN)

    def test_a_given_back_row_stays_given_back_and_one_held_stays_held(self):
        self.assertEqual(presses.carried_over(self.CUT, "superseded", True, False), presses.ENDED_GIVEN_BACK)
        self.assertEqual(presses.carried_over(self.CUT, "unconfirmed", False, False), presses.ENDED_HELD)

    def test_the_sentence_of_3_december_for_the_label_gone_after_a_lost_answer(self):
        for label, length in (("fdr_qa_1", 66), ("fdr_qa_2", 66), ("fdr_question", 70)):
            said = "the board's answer was lost; the ticket no longer carried %s" % label
            self.assertEqual(len(said), length)
            self.assertEqual(presses.carried_over(said, "done", False, False), presses.ENDED_LABEL_GONE, label)
        self.assertEqual(presses.carried_over("the board's answer was lost; the ticket no longer carried fdr_start", "done", False, False),
                         presses.ENDED_UNKNOWN)          # no such press then: Start came later, and is never guessed
        for said in ("settled by a read: the ticket no longer carried the label",
                     "settled by a read of the board: the ticket no longer carried the label"):          # the two `s` rows, 57 and 70
            self.assertEqual(presses.carried_over(said, "done", False, False), presses.ENDED_LABEL_GONE, len(said))


class CarriedAgainTest(Tmp):
    """A store carried over by W-J2 before the fix holds `unknown` on such rows: the next open carries those again, once."""

    def carried_before_the_fix(self):
        main_wrote(self.path)
        Store(self.path)
        with closing_conn(self.path) as conn:
            conn.execute("update presses set outcome = 'unknown' where ticket in (%s)" % ", ".join("?" * len(WERE_UNKNOWN)), WERE_UNKNOWN)
        return rows_of(self.path)

    def test_an_unknown_row_is_carried_again_on_open_and_nothing_else_of_any_row_changes(self):
        before = self.carried_before_the_fix()
        Store(self.path)
        after = rows_of(self.path)
        self.assertEqual({ticket: row["outcome"] for ticket, row in after.items()}, CARRIED)
        self.assertEqual(without(after, "outcome"), without(before, "outcome"))
        self.assertEqual({t: row["outcome"] for t, row in after.items() if t not in WERE_UNKNOWN},
                         {t: row["outcome"] for t, row in before.items() if t not in WERE_UNKNOWN})

    def test_the_next_open_writes_nothing_and_a_row_still_unknown_is_not_written_again(self):
        self.carried_before_the_fix()
        with closing_conn(self.path) as conn:
            conn.execute("create table writes (id integer)")
            conn.execute("create trigger counted after update on presses begin insert into writes values (new.id); end")
        Store(self.path)
        with closing_conn(self.path) as conn:
            written = {ticket for (ticket,) in conn.execute("select ticket from presses where id in (select id from writes)")}
            conn.execute("delete from writes")
        self.assertEqual(written, set(WERE_UNKNOWN) - {"id-unmatched"})
        first = rows_of(self.path)
        Store(self.path)
        Store(self.path)
        with closing_conn(self.path) as conn:
            self.assertEqual(conn.execute("select count(*) from writes").fetchone()[0], 0)
        self.assertEqual(rows_of(self.path), first)
        self.assertEqual(first["id-unmatched"]["outcome"], presses.ENDED_UNKNOWN)

    def test_a_code_a_rule_wrote_is_never_carried_again(self):
        self.carried_before_the_fix()
        with closing_conn(self.path) as conn:          # a code no sentence of the row says: only `unknown` and none are carried
            conn.execute("update presses set outcome = ? where ticket = 'id-whole'", (presses.ENDED_COMMENT_SEEN,))
        Store(self.path)
        self.assertEqual(rows_of(self.path)["id-whole"]["outcome"], presses.ENDED_COMMENT_SEEN)


class EachOutcomeTest(Tmp):
    """Each way a press ends, made by this code's own rules: the code it is given, and the sentence word for word as main wrote it for the
    same press (the fixture's answer)."""

    def setUp(self):
        super().setUp()
        self.store = Store(self.path)
        self.board = FakeBoard()
        main_path = os.path.join(self.tmp, "main.sqlite3")
        self.main = rows_of(main_wrote(main_path))

    def record(self, ticket, kind="accept", notes=(), closing=CLOSING, waits_on=None):
        round_ = presses.KINDS[kind].round
        drafts = [self.store.save_draft("alice", ticket, round_, note, NOW) for note in notes]
        return self.store.record_press(ticket=ticket, round=round_, since=NOW - 3600, kind=kind, username="alice", now=NOW,
                                       commit="abc123", draft_ids=drafts, identifier=ticket.upper(), title="T " + ticket, project="App",
                                       summary="S", project_id="p1", comment_end=closing, seen_ids="[]", waits_on=waits_on)

    def held(self, ticket, kind="accept", notes=(), closing=CLOSING, known="the update: no answer after 30 s"):
        pid = self.record(ticket, kind, notes, closing)
        self.store.mark_unconfirmed(pid, NOW + 30, known)
        return self.store.latest_press(ticket, presses.KINDS[kind].round)

    def comment_of(self, press, notes=()):
        lines = [presses.KINDS[press.kind].first_line, ""]
        for note in notes:
            lines += ["> " + note, ""]
        return {"id": "c-%d" % press.id, "body": "\n".join(lines + CLOSING.split("\n")) + "\n", "createdAt": "2027-01-15T08:01:00Z",
                "authorType": "user"}

    def settled(self, press, carries, commented, body="", applied=False, in_hand=True, began=NOW + 200):
        signs = settle.Signs(carries, commented, settle.blind(press), body, applied, in_hand)
        return settle.apply(self.store, press, signs, began, began)

    def check(self, ticket, code, round_="2"):
        row = self.store.latest_press(ticket, round_)
        self.assertEqual((row.answer, row.state, row.outcome), (self.main[ticket]["answer"], self.main[ticket]["state"], code))
        self.assertIn(code, presses.OUTCOMES)
        return row

    def test_answered_in_flight_and_held(self):
        for ticket, kind, waits in (("id-landed", "accept", None), ("id-start", "start", ()), ("id-start-waits", "start", ("ACM-62",))):
            pid = self.record(ticket, kind, waits_on=waits)
            self.store.finish_press(pid, json.dumps({"id": ticket, "status": "in_progress"}), presses.ENDED_LANDED)
            self.assertEqual(self.check(ticket, presses.ENDED_LANDED, presses.KINDS[kind].round).waits_on, self.main[ticket]["waits_on"])
        self.record("id-inflight")
        self.check("id-inflight", presses.ENDED_PENDING)
        self.held("id-held", known="the update: no answer after 30 s; the re-read: the ticket still carried fdr_qa_2")
        self.check("id-held", presses.ENDED_HELD)
        self.settled(self.held("id-given-back"), carries=True, commented=False)
        self.check("id-given-back", presses.ENDED_GIVEN_BACK)

    def test_settled_by_a_read(self):
        one = self.held("id-comment")
        self.settled(one, carries=False, commented=True, body=self.comment_of(one)["body"])
        self.check("id-comment", presses.ENDED_COMMENT_SEEN)
        one = self.held("id-note-kept", notes=("went with it",))
        self.settled(one, carries=False, commented=True, body=self.comment_of(one)["body"])
        self.check("id-note-kept", presses.ENDED_COMMENT_SEEN_NOTE_KEPT)
        self.settled(self.held("id-label-gone", closing=""), carries=False, commented=False)
        self.check("id-label-gone", presses.ENDED_LABEL_GONE)
        self.settled(self.held("id-blind", notes=("may have gone",), closing=""), carries=False, commented=False)
        self.check("id-blind", presses.ENDED_LABEL_GONE_NOTES_HELD)
        self.record("id-crash")
        one = self.store.latest_press("id-crash", "2")
        self.settled(one, carries=False, commented=True, body=self.comment_of(one)["body"])
        self.check("id-crash", presses.ENDED_COMMENT_SEEN)

    def test_its_comment_did_not_reach_the_ticket(self):
        self.settled(self.held("id-not-reached", notes=("rode with it",)), carries=False, commented=False)
        self.check("id-not-reached", presses.ENDED_DID_NOT_REACH)
        self.settled(self.held("id-landed-itself", notes=("rode with it",)), carries=False, commented=False, applied=True)
        self.check("id-landed-itself", presses.ENDED_LANDED_WITHOUT_COMMENT)
        self.settled(self.held("id-lists-only"), carries=False, commented=False, in_hand=False)
        self.check("id-lists-only", presses.ENDED_DID_NOT_REACH_UNSEEN)
        self.settled(self.held("id-start-itself", kind="start"), carries=False, commented=False, applied=True)
        self.check("id-start-itself", presses.ENDED_LANDED_WITHOUT_COMMENT, presses.START_ROUND)
        self.settled(self.held("id-upgraded"), carries=False, commented=False, in_hand=False)
        standing = {"id": "id-upgraded", "identifier": "ID-UPGRADED", "labels": [{"id": "label-3", "name": "lead_review"}],
                    "labelIds": ["label-3"], "status": "in_progress", "assigneeAgentId": LEAD}
        self.assertEqual(settle.upgrade(self.store, [standing], AGENTS), 1)
        self.check("id-upgraded", presses.ENDED_LANDED_WITHOUT_COMMENT)

    def test_landed_after_all(self):
        for ticket, notes, said in (("id-late", (), settle.LATE_WORDS), ("id-late-kept", ("not in its comment",), settle.LATE_KEPT)):
            one = self.held(ticket, notes=notes)
            self.settled(one, carries=True, commented=False)
            self.board.comments_by_issue[ticket] = [self.comment_of(one)]
            self.board.issues[ticket] = {"id": ticket, "labels": [], "status": "in_progress"}
            self.assertEqual(settle.settle_late(self.store, self.board, ticket, "2", NOW + 300), said)
        self.check("id-late", presses.ENDED_LANDED_LATE)
        self.check("id-late-kept", presses.ENDED_LANDED_LATE_NOTE_KEPT)

    def test_history_keeps_how_it_ended(self):
        pid = self.record("id-came-back")
        self.store.finish_press(pid, json.dumps({"id": "id-came-back"}), presses.ENDED_LANDED)
        self.store.supersede_press(pid)
        self.check("id-came-back", presses.ENDED_LANDED)
        self.settled(self.held("id-reached-after"), carries=False, commented=False)
        self.store.mark_comment_seen(self.store.latest_press("id-reached-after", "2").id, NOW + 400)
        self.check("id-reached-after", presses.ENDED_DID_NOT_REACH)

    def test_a_code_not_on_the_list_is_refused_and_none_is_never_assumed(self):
        pid = self.record("id-x")
        with self.assertRaises(ValueError):
            self.store.finish_press(pid, "{}", "landed, probably")
        for ends in (self.store.finish_held, self.store.restore_done, lambda press, said, code: self.store.unsent_press(press, NOW, said, code)):
            with self.assertRaises(ValueError):
                ends(pid, "x", "landed, probably")
        with self.assertRaises(TypeError):
            self.store.finish_press(pid, "{}")          # noqa  (a code is always said)
        self.assertEqual(self.store.latest_press("id-x", "2").outcome, presses.ENDED_PENDING)


class ThePressPathTest(u.Held):
    """The press's own request writes the code with the answer: answered, held, and settled by its own re-read."""

    def test_answered(self):
        self.page()
        self.press(ticket="id-2", kind="accept")
        self.assertEqual(self.row("id-2", "2").outcome, presses.ENDED_LANDED)

    def test_held(self):
        self.assertEqual(self.hold().outcome, presses.ENDED_HELD)

    def test_its_comment_found_by_its_own_re_read(self):
        self.page()
        self.board.answer_lost["update_issue"] = "comment and label"
        self.press(ticket="id-2", kind="accept")
        row = self.row("id-2", "2")
        self.assertEqual((row.state, row.outcome), ("done", presses.ENDED_COMMENT_SEEN))
        self.assertTrue(row.answer.endswith("settled by a read: " + settle.COMMENT_THERE))

    def test_the_label_gone_where_its_comment_cannot_be_looked_for(self):
        self.page()
        self.save(ticket="id-2", round_="2", note="rode with the accept")
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 502"
        self.board.answer_lost["update_issue"] = "update without its comment"
        self.press(ticket="id-2", kind="accept")
        row = self.row("id-2", "2")
        self.assertEqual((row.state, row.outcome), ("done", presses.ENDED_LABEL_GONE_NOTES_HELD))
        self.assertTrue(presses.kept_as_maybe_sent(row))

    def test_the_same_with_no_note_keeps_nothing_as_may_have_been_sent(self):
        self.page()
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 502"
        self.board.answer_lost["update_issue"] = "update without its comment"
        self.press(ticket="id-2", kind="accept")
        row = self.row("id-2", "2")
        self.assertEqual((row.state, row.outcome), ("done", presses.ENDED_LABEL_GONE))
        self.assertFalse(presses.kept_as_maybe_sent(row))


# The one place that reads a stored answer's words to decide, by name: the carry-over of a store written before the code (the code's only
# source for a row with none: store._carry_over writes it at an open, store._press reads by it until then).
CARRY_OVER = {"carried_over"}
# Read, never decided by: what is known of a held press (the terse form kept on the row, never how a press ended) is put in a person's
# words for the page, and nothing branches on those words. Named here so it is a choice, not a gap: W-J2's code is how a press ended, and
# a held press has not ended.
WORDS_OF_WHAT_IS_KNOWN = {"person_words"}
# The sentence endings a press's answer is written with: used only to write an answer (or a log line), never to test one.
ENDINGS = {"APPLIED", "NOT_IN_HAND", "NOTE_KEPT", "BLIND", "NO_COMMENT", "LABEL_GONE", "COMMENT_THERE", "LATE_ANSWER"}
LOG_CALLS = {"debug", "info", "warning", "error"}


def _is_answer(node):
    """A press's stored answer: `x.answer` (not called), or `x["answer"]`. Not `self.answer`: a press row is a plain record with no
    methods, so an object's own field of that name is something else (the fake webhook's fixed answer)."""
    if isinstance(node, ast.Attribute) and node.attr == "answer" and isinstance(node.ctx, ast.Load):
        return _name_of(node.value) != "self" or not isinstance(node.value, ast.Name)
    return (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "answer")


def _name_of(func):
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def _written_into(node, parents):
    """Whether `node` is only put into a new sentence with `%`: the right side of it, or an item of the tuple there."""
    parent = parents.get(node)
    if isinstance(parent, ast.Tuple):
        node, parent = parent, parents.get(parent)
    return isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Mod) and parent.right is node


def stored_sentence_tests(source, where):
    """Every use of a press's stored answer in `source` but the three that decide nothing by its words (it is put into a new sentence
    with `%`; it is asked only whether there is one; it is handed to the carry-over or to the wording of what is known), and every
    ending that is compared, handed to a call that is not a log line, or given another name."""
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    exempt = {id(node) for func in ast.walk(tree) if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) and func.name in CARRY_OVER
              for node in ast.walk(func)}
    found = []
    for node in ast.walk(tree):
        if id(node) in exempt:
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.keyword):
            parent = parents.get(parent)
        if _is_answer(node) and not (isinstance(parent, ast.Call) and parent.func is node):
            asked_whether = (isinstance(parent, (ast.IfExp, ast.If, ast.While)) and parent.test is node) or isinstance(parent, ast.BoolOp) \
                or (isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not))
            handed_on = isinstance(parent, ast.Call) and _name_of(parent.func) in CARRY_OVER | WORDS_OF_WHAT_IS_KNOWN
            if not (asked_whether or handed_on or _written_into(node, parents)):
                found.append("%s:%d a stored answer used" % (where, node.lineno))
        if isinstance(node, ast.Call) and _name_of(node.func) == "getattr" and any(
                isinstance(one, ast.Constant) and one.value == "answer" for one in node.args):
            found.append("%s:%d a stored answer taken by name" % (where, node.lineno))
        if _name_of(node) in ENDINGS and isinstance(getattr(node, "ctx", None), ast.Load):
            if isinstance(parent, ast.Compare):
                found.append("%s:%d compared with an ending" % (where, node.lineno))
            elif isinstance(parent, ast.Call) and parent.func is not node and _name_of(parent.func) not in LOG_CALLS:
                found.append("%s:%d an ending given to %s" % (where, node.lineno, _name_of(parent.func)))
            elif isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and not all(
                    _name_of(one) in ENDINGS for one in (parent.targets if isinstance(parent, ast.Assign) else [parent.target])):
                found.append("%s:%d an ending given another name" % (where, node.lineno))
    return sorted(set(found))


# A page or its script never has a press's answer to read: the view hands on sentences made from the code (view.py).
ANSWER_IN_A_PAGE = re.compile(r"""\.answer\b(?!\w*\()|\[\s*["']answer["']\s*\]""")


class NoStoredSentenceDecidesTest(unittest.TestCase):
    def test_no_code_path_compares_searches_or_cuts_a_stored_answer(self):
        found = []
        for folder, _, files in os.walk(QA):
            for name in files:
                path = os.path.join(folder, name)
                if name.endswith(".py"):
                    with open(path, encoding="utf-8") as source:
                        found += stored_sentence_tests(source.read(), os.path.relpath(path, QA))
                elif name.endswith((".html", ".js")):
                    with open(path, encoding="utf-8") as source:
                        found += ["%s:%d a stored answer in a page" % (os.path.relpath(path, QA), number)
                                  for number, line in enumerate(source, 1) if ANSWER_IN_A_PAGE.search(line)]
        self.assertEqual(found, [])

    def test_the_check_finds_each_way_it_could_be_done(self):
        """The check itself, on code that does each: an ending tested, an answer searched, compared, cut, handed on or given another name."""
        for bad in ("def f(press):\n    return press.answer.endswith(APPLIED)\n",
                    "def f(press):\n    return APPLIED in press.answer\n",
                    "def f(press):\n    return press.answer == 'x'\n",
                    "def f(press):\n    return press.answer[-5:]\n",
                    "def f(press):\n    return press.answer.split(';')\n",
                    "def f(press):\n    return decide(press.answer)\n",
                    "def f(press):\n    return decide(text=press.answer)\n",
                    "def f(press):\n    return re.search('sets it$', press.answer)\n",
                    "def f(press):\n    said = press.answer\n    return said.endswith('x')\n",
                    "def f(press):\n    return [one for one in (press.answer,) if 'x' in one]\n",
                    "def f(press):\n    return f'{press.answer}'.endswith('x')\n",
                    "def f(press):\n    return getattr(press, 'answer').endswith('x')\n",
                    "def f(text):\n    return text.endswith(presses.NOT_IN_HAND)\n",
                    "def f(text):\n    return re.search(presses.APPLIED, text)\n",
                    "def f(text):\n    words = presses.APPLIED\n    return text.endswith(words)\n",
                    "def f(row):\n    return row['answer'].startswith('a')\n"):
            with self.subTest(bad):
                self.assertNotEqual(stored_sentence_tests(bad, "x.py"), [])
        for fine in ("def f(press):\n    return '%s; x' % press.answer if press.answer else 'x'\n",
                     "def f(press):\n    return '%s; %s' % (press.answer, presses.APPLIED)\n",
                     "def f(press):\n    log.warning('it landed, and %s', presses.APPLIED)\n    return section.answer(press)\n",
                     "NOTE_KEPT = presses.NOTE_KEPT\nfound = NO_COMMENT + '; ' + presses.APPLIED\n"):
            with self.subTest(fine):
                self.assertEqual(stored_sentence_tests(fine, "x.py"), [])
        for line, bad in (("{% if press.answer.endswith('x') %}", True), ("if (press['answer'] === x) {", True),
                          ("if (archive && found.archive) archive.answered(String(found.archive));", False), ("the board did not answer.", False)):
            self.assertEqual(bool(ANSWER_IN_A_PAGE.search(line)), bad, line)


if __name__ == "__main__":
    unittest.main()
