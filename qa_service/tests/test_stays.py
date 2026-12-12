"""W-H10: a ticket's stay under a waiting label is the service's own first sighting of it, kept in the project's store, and nothing on
the ticket moves it. The store's rules, then the press path through the WSGI app on both kinds of waiting row (with and without a
blockedTransitionAt), a restart, and a store written before the change. Every value is made up; nothing opens a connection."""
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest

import helpers
import test_notes_presses as n
from test_slow_press import NEVER, Slow
from qa import comments, presses, stays
from qa.answer import Answer
from qa.store import Store
from qa.times import parse_time
from qa.wsgi import App

L1, L2, PL = "fdr_qa_1", "fdr_qa_2", "fdr_question"


def seen(*sightings, complete=(L1, L2, PL), confirmed=(L1, L2, PL)):
    """What a read saw: (ticket, label) or (ticket, label, blocked) for each ticket it listed."""
    found = [stays.Sighting(one[0], one[1], one[2] if len(one) > 2 else None, 0.0) for one in sightings]
    return stays.Seen(found, set(complete), set(confirmed))


class StoreRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "alpha.sqlite3")
        self.store = Store(self.path)

    def began(self, ticket="t1", label=L1):
        found = self.store.latest_stay(ticket, label)
        return found.began_at if found else None

    def test_a_first_sighting_opens_a_stay_and_later_reads_keep_its_time(self):
        self.store.see_stays(seen(("t1", L1)), 100.0)
        got = self.store.see_stays(seen(("t1", L1)), 200.0)
        self.assertEqual(got[("t1", L1)], stays.Stay(100.0, None, None))
        self.assertEqual(self.began(), 100.0)

    def test_a_complete_read_without_the_ticket_ends_it_and_a_later_sighting_is_a_new_stay(self):
        self.store.see_stays(seen(("t1", L1)), 100.0)
        self.store.see_stays(seen(("t2", L1)), 200.0)                  # listed t2, not t1: t1 seen without the label
        self.assertEqual(self.store.latest_stay("t1", L1).ended_at, 200.0)
        self.store.see_stays(seen(("t1", L1), ("t2", L1)), 300.0)
        self.assertEqual(self.began(), 300.0)
        self.assertIsNone(self.store.latest_stay("t1", L1).ended_at)

    def test_each_label_is_a_stay_of_its_own(self):
        self.store.see_stays(seen(("t1", L1)), 100.0)
        self.store.see_stays(seen(("t1", L1), ("t1", L2)), 200.0)
        self.assertEqual((self.began("t1", L1), self.began("t1", L2)), (100.0, 200.0))

    def test_a_list_not_read_ends_nothing_and_an_empty_list_ends_only_with_ids_had_from_the_board(self):
        self.store.see_stays(seen(("t1", L1), ("t2", PL)), 100.0)
        self.store.see_stays(seen(complete=(L2,)), 200.0)                       # the fdr_qa_1 and fdr_question lists were not read
        self.store.see_stays(seen(complete=(L1, L2, PL), confirmed=()), 300.0)   # empty lists, read with kept ids: a recreated label?
        self.assertIsNone(self.store.latest_stay("t1", L1).ended_at)
        self.assertIsNone(self.store.latest_stay("t2", PL).ended_at)
        self.store.see_stays(seen(complete=(L1, L2, PL), confirmed=(L1,)), 400.0)
        self.assertEqual(self.store.latest_stay("t1", L1).ended_at, 400.0)
        self.assertIsNone(self.store.latest_stay("t2", PL).ended_at)

    def test_a_read_begun_before_the_stay_ended_does_not_open_one(self):
        self.store.see_stays(seen(("t1", L1)), 100.0)
        self.store.end_stay("t1", L1, 250.0)                      # a press's update took the label off at 250
        got = self.store.see_stays(seen(("t1", L1)), 200.0)       # a read begun at 200 still listed it
        self.assertEqual(got[("t1", L1)].began_at, 100.0)        # it is shown in the stay it was in
        self.assertEqual(self.store.latest_stay("t1", L1).ended_at, 250.0)
        self.store.see_stays(seen(("t1", L1)), 300.0)              # a read begun after: it is back
        self.assertEqual(self.began(), 300.0)

    def test_an_end_older_than_the_sighting_ends_nothing(self):
        self.store.see_stays(seen(("t1", L1)), 300.0)
        self.store.end_stay("t1", L1, 200.0)
        self.assertIsNone(self.store.latest_stay("t1", L1).ended_at)

    def test_a_new_blocked_time_is_a_new_stay_and_a_null_one_says_nothing(self):
        self.store.see_stays(seen(("t1", L1, 50.0)), 100.0)
        self.store.see_stays(seen(("t1", L1, None)), 200.0)        # the board nulls it when a note wakes the holder
        self.store.see_stays(seen(("t1", L1, 50.0)), 300.0)
        self.assertEqual(self.began(), 100.0)
        got = self.store.see_stays(seen(("t1", L1, 250.0)), 400.0)  # blocked again: it came back with no read seeing it go
        self.assertEqual(got[("t1", L1)], stays.Stay(400.0, 250.0, None))
        self.store.see_stays(seen(("t2", L1)), 100.0)               # a stay first seen with no blocked time ends at the first one set
        self.store.see_stays(seen(("t2", L1, 150.0)), 200.0)
        self.assertEqual(self.began("t2"), 200.0)

    def test_a_slower_read_changes_nothing_of_a_stay_opened_after_it_began(self):
        self.store.see_stays(seen(("t1", L1, 105.0), ("t2", L1)), 110.0)        # the quicker read: t1 blocked anew at 105, t2 just arrived
        self.store.see_stays(seen(("t1", L1, 50.0)), 100.0)                     # one begun before it, applied after: t1 as it was, no t2 yet
        self.assertEqual(self.store.latest_stay("t1", L1), stays.Stay(110.0, 105.0, None))
        self.assertEqual(self.store.latest_stay("t2", L1), stays.Stay(110.0, None, None))

    def test_eight_reads_at_once_open_one_stay_and_no_read_moves_it(self):
        start = threading.Barrier(8)

        def read(at):
            start.wait(5)
            Store(self.path).see_stays(seen(("t1", L1)), at)
        threads = [threading.Thread(target=read, args=(100.0 + one,)) for one in range(8)]
        for one in threads:
            one.start()
        for one in threads:
            one.join(10)
        with sqlite3.connect(self.path) as conn:
            rows = conn.execute("select began_at, ended_at from stays where ticket = 't1'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0][1])
        first = rows[0][0]
        Store(self.path).see_stays(seen(("t1", L1)), 99.0)          # a slower read that began earlier
        self.assertEqual(self.began(), first)


class StayTest(Slow):
    """The press path on a QA ticket (id-1) and on a planning ticket in review (id-20), with no blockedTransitionAt; its twin runs every
    test on blocked rows."""
    CASES = (("complete", "id-1", "t-ACM-1", L1), ("write", "id-20", "t-ACM-20", PL))

    def setUp(self):
        super().setUp()
        self.board.rows_by_label["label-4"] = [n.prow(20, status="in_review")]
        self.board.issues["id-20"] = n.prow(20, status="in_review")

    def stay_now(self, ticket, label):
        return self.registry_store().latest_stay(ticket, label).began_at

    def read(self, seconds=60):
        self.clock.forward(seconds)
        self.page()
        self.fake.run_behind()

    def offered(self, key, kind):
        return 'name="kind" value="%s"' % kind in n.section(self.page(), key)

    def test_the_kinds_differ_as_the_board_s_rows_do(self):
        self.page()
        row = self.board.issues_with_label("label-1").value[0]
        self.assertEqual("blockedTransitionAt" in row, self.blocked_at is not None)

    def test_a_press_its_own_comment_an_agent_s_comment_and_a_note_leave_the_stay_and_finish_is_accepted(self):
        for kind, ticket, key, label in self.CASES:
            with self.subTest(kind=kind):
                listed = "label-1" if label == L1 else "label-4"
                row, held = dict(self.board.rows_by_label[listed][0]), dict(self.board.issues[ticket])
                self.page()
                began = self.stay_now(ticket, label)
                self.slow(5, NEVER)                                    # the comment lands, the labels never do
                answer = self.post("/press", ticket=ticket, kind=kind, note="carried with the press", inplace=True)
                self.assertIn("is on ACM-", answer.text)
                press = self.registry_store().latest_press(ticket, n.ROUNDS[kind])
                self.assertEqual((press.state, press.since), ("done", began))
                self.read()                                            # its own comment has moved the row's updatedAt
                self.board.comments_by_issue[ticket].append(n.agent_comment("## What to try\nstill looking", "2027-01-15T09:00:00Z"))
                self.read()
                self.post("/note", ticket=ticket, round=n.ROUNDS[kind], note="a note after the press", do="save")
                self.read()
                self.assertEqual(self.stay_now(ticket, label), began)
                self.assertFalse(self.offered(key, kind))
                self.assertIn("The comment of this press is on", n.section(self.page(), key))
                second = "cut" if kind == "write" else kind               # a planning ticket's comment says it is written: Cut is its button
                again = self.post("/press", ticket=ticket, kind=second, inplace=True)
                self.assertIn("already been pressed", again.text)
                self.clock.now = press.pressed_at + 5 + 600 + 60       # ten minutes after the comment was seen
                self.assertIn("Finish this press</button>", n.section(self.page(), key))
                self.board.slow = None
                finished = self.post("/finish", ticket=ticket, round=n.ROUNDS[kind], inplace=True)
                self.assertIn("Finished:", finished.text)
                last = self.board.writes[-1]
                self.assertEqual((last["call"], last["body"]), ("update_issue", ""))
                self.assertEqual(len([one for one in self.board.writes if one["ticket"] == ticket]), 2)
                self.board.rows_by_label[listed].append(row)           # the board took the finish: back before any read saw it go
                self.board.issues[ticket] = held
                self.read()
                self.assertGreater(self.stay_now(ticket, label), began)
                self.assertTrue(self.offered(key, second))

    def test_a_slow_board_holds_the_press_and_the_first_read_after_it_landed_settles_it_in_the_same_stay(self):
        self.board.comments_by_issue["id-1"] += [n.user_comment("QA notes\n\n> earlier\n\nBy: alice", "2027-01-15T07:00:00Z"),
                                                 n.agent_comment("an answer", "2027-01-15T07:30:00Z")]
        self.page()
        began = self.stay_now("id-1", L1)
        self.slow(40, 50)                                              # the comment at 40 s, the rest at 50 s: past the 30 s
        self.assertIn("has not landed yet", self.post("/press", ticket="id-1", kind="complete", inplace=True).text)
        self.assertFalse(self.offered("t-ACM-1", "complete"))
        self.clock.forward(30)                                         # both have landed
        self.board._tick()
        self.page()
        self.fake.run_behind()
        press = self.registry_store().latest_press("id-1", "1")
        self.assertEqual((press.state, press.since), ("done", began))
        self.assertIsNotNone(self.registry_store().latest_stay("id-1", L1).ended_at)
        self.assertFalse(self.offered("t-ACM-1", "complete"))
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_ticket_that_loses_the_label_and_gains_it_again_is_a_new_stay(self):
        for kind, ticket, key, label in self.CASES:
            with self.subTest(kind=kind):
                listed = "label-1" if label == L1 else "label-4"
                again = dict(self.board.rows_by_label[listed][0])
                self.page()
                first = self.stay_now(ticket, label)
                self.post("/press", ticket=ticket, kind=kind)
                self.read(3600)                                         # the list no longer holds it
                self.assertFalse(any(one["id"] == ticket for one in self.board.rows_by_label[listed]))
                self.board.rows_by_label[listed].append(again)          # back in the round
                self.board.issues[ticket] = dict(self.board.issues[ticket], labels=again["labels"], labelIds=[one["id"] for one in again["labels"]],
                                                 **{key_: again.get(key_) for key_ in ("status", "assigneeUserId", "assigneeAgentId")})
                self.read(3600)
                self.assertGreater(self.stay_now(ticket, label), first)
                self.assertTrue(self.offered(key, kind))
                self.assertIn("posted on", self.post("/press", ticket=ticket, kind=kind, inplace=True).text)
                self.assertEqual(self.registry_store().latest_press(ticket, n.ROUNDS[kind]).since, self.stay_now(ticket, label))

    def test_a_ticket_pressed_and_back_before_any_read_saw_it_go_is_a_new_stay(self):
        for kind, ticket, key, label in self.CASES:
            with self.subTest(kind=kind):
                listed = "label-1" if label == L1 else "label-4"
                again = dict(self.board.rows_by_label[listed][0])
                self.page()
                first = self.stay_now(ticket, label)
                self.post("/press", ticket=ticket, kind=kind)                 # the board took it: the label is off
                self.clock.forward(3600)
                self.board.rows_by_label[listed].append(again)               # back, the same blocked time: no read saw it go
                self.board.issues[ticket] = dict(self.board.issues[ticket], labels=again["labels"], labelIds=[one["id"] for one in again["labels"]])
                self.read()
                self.assertGreater(self.stay_now(ticket, label), first)
                self.assertTrue(self.offered(key, kind))

    def test_a_lost_answer_settled_by_the_label_being_gone_ends_the_stay(self):
        self.page()
        first = self.stay_now("id-1", L1)
        self.board.answer_lost["update_issue"] = "comment and label"   # the board did it, and its answer was lost (W-H15: named)
        self.assertIn("no longer waits where it was pressed", self.post("/press", ticket="id-1", kind="complete", inplace=True).text)
        self.board.answer_lost.clear()
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER)             # and the ticket came back into the round by another hand
        self.board.rows_by_label["label-1"] = [n.tv.row(1, (n.L1,))]
        self.read()                                                    # back before any read saw it go
        self.assertGreater(self.stay_now("id-1", L1), first)
        self.assertTrue(self.offered("t-ACM-1", "complete"))

    def test_a_finish_that_finds_the_label_already_gone_ends_the_stay(self):
        held = dict(self.board.issues["id-1"])
        self.page()
        first = self.stay_now("id-1", L1)
        self.slow(5, NEVER)
        self.post("/press", ticket="id-1", kind="complete")
        self.clock.now = self.registry_store().latest_press("id-1", "1").pressed_at + 5 + 600 + 60
        self.board.slow = None
        self.board.issues["id-1"] = dict(held, labels=[n.OTHER], labelIds=["label-9"])      # the board took the label off at last
        self.assertIn("already applied", self.post("/finish", ticket="id-1", round="1", inplace=True).text)
        self.board.issues["id-1"] = held                               # back in the round before any read saw it go
        self.read()
        self.assertGreater(self.stay_now("id-1", L1), first)
        self.assertTrue(self.offered("t-ACM-1", "complete"))

    def test_a_press_that_lands_while_a_read_that_listed_the_ticket_is_in_flight_is_not_offered_again(self):
        self.page()
        began = self.stay_now("id-1", L1)
        real, listed, go = self.board.issues_with_label, threading.Event(), threading.Event()

        def held_back(label_id):
            answer = real(label_id)                                    # the list as it is before the press
            if label_id == "label-1":
                listed.set()
                go.wait(10)
            return answer
        self.board.issues_with_label = held_back
        self.clock.forward(120)
        self.page()                                                    # a read is due, and is made on another thread
        read = threading.Thread(target=self.fake.run_behind)
        read.start()
        self.assertTrue(listed.wait(10))
        self.board.issues_with_label = real
        self.clock.forward(1)
        self.assertIn("posted on", self.post("/press", ticket="id-1", kind="complete", inplace=True).text)
        go.set()                                                       # the read is applied after the press: what it listed is older
        read.join(10)
        stay = self.registry_store().latest_stay("id-1", L1)
        self.assertEqual((stay.began_at, stay.ended_at is not None), (began, True))
        self.assertFalse(self.offered("t-ACM-1", "complete"))
        self.read()
        self.assertEqual(self.stay_now("id-1", L1), began)
        self.assertIn("already been pressed", self.post("/press", ticket="id-1", kind="complete", inplace=True).text)
        self.assertEqual(len(self.writes()), 1)

    def test_a_page_drawn_in_an_earlier_stay_cannot_press_the_ticket_s_next_one(self):
        """No press of this service came between the two stays, so the number of presses the form carries is still right: the stay it
        was drawn for is not. He would be pressing a round whose what-to-try his page does not show."""
        others = {"label-1": n.tv.row(7, (n.L1,)), "label-4": n.prow(21)}          # each list keeps a ticket: a list read whole ends a stay
        for kind, ticket, key, label in self.CASES:
            with self.subTest(kind=kind):
                listed = "label-1" if label == L1 else "label-4"
                again, held, writes = dict(self.board.rows_by_label[listed][0]), dict(self.board.issues[ticket]), len(self.writes())
                self.board.rows_by_label[listed].append(others[listed])
                self.page()
                drawn = helpers.drawn_stay(self.registry_store(), ticket, n.ROUNDS[kind])
                self.board.rows_by_label[listed] = [others[listed]]             # another hand took the label off
                self.board.issues[ticket] = dict(held, labels=[n.OTHER], labelIds=["label-9"])
                self.read(3600)
                self.board.rows_by_label[listed] = [again, others[listed]]      # and it is back, for another round
                self.board.issues[ticket] = held
                self.read(3600)
                answer = self.post("/press", ticket=ticket, kind=kind, drawn=drawn, inplace=True)
                self.assertIn("came back into this round after the page was drawn", answer.text)
                self.assertEqual(len(self.writes()), writes)
                self.assertIsNone(self.registry_store().latest_press(ticket, n.ROUNDS[kind]))
                self.assertIn("posted on", self.post("/press", ticket=ticket, kind=kind, inplace=True).text)     # the page as it is now

    def test_a_press_whose_label_goes_after_its_comment_ends_its_stay_though_its_list_is_then_empty(self):
        """The board answers nothing in time: the press's comment is seen with the label still on, and the board takes the label off
        later. id-2 was the only ticket under fdr_qa_2, so the list that no longer holds it is empty and ends nothing by itself: the
        read of the pressed ticket alone does. Back for another round twenty minutes later, it is pressed again, not shown as pressed."""
        again, held = dict(self.board.rows_by_label["label-2"][0]), dict(self.board.issues["id-2"])
        self.page()
        first = self.stay_now("id-2", L2)
        self.slow(5, 45)                                               # the comment at 5 s, the rest at 45 s: past the press's 30 s
        self.assertIn("its comment is on the ticket", self.post("/press", ticket="id-2", kind="accept", inplace=True).text)
        self.clock.forward(60)
        self.board._tick()                                             # the board has taken the label off
        self.board.slow = None
        self.read()
        self.read()
        self.assertIsNotNone(self.registry_store().latest_stay("id-2", L2).ended_at)
        self.clock.forward(1200)
        self.board.rows_by_label["label-2"] = [again]
        self.board.issues["id-2"] = held
        self.read()
        self.assertGreater(self.stay_now("id-2", L2), first)
        self.assertTrue(self.offered("t-ACM-2", "accept"))
        self.assertIn("posted on", self.post("/press", ticket="id-2", kind="accept", inplace=True).text)

    def test_a_pressed_ticket_an_empty_list_misses_keeps_its_stay_while_it_still_carries_the_label(self):
        again = dict(self.board.rows_by_label["label-2"][0])
        self.page()
        first = self.stay_now("id-2", L2)
        self.slow(5, NEVER)                                            # the comment lands, the label stays
        self.post("/press", ticket="id-2", kind="accept")
        self.board.rows_by_label["label-2"] = []                        # the list misses it; read alone, the ticket still carries fdr_qa_2
        self.read()
        self.read()
        self.board.rows_by_label["label-2"] = [again]
        self.read()
        self.assertEqual(self.stay_now("id-2", L2), first)
        self.assertFalse(self.offered("t-ACM-2", "accept"))

    def test_a_ticket_that_left_by_another_hand_ends_its_stay_within_the_hour_though_its_list_is_then_empty(self):
        self.page()
        first = self.stay_now("id-2", L2)
        self.board.rows_by_label["label-2"] = []                        # an agent took fdr_qa_2 off; fdr_qa_1 still holds id-1
        self.read()
        self.assertIsNone(self.registry_store().latest_stay("id-2", L2).ended_at)      # an empty list read with a kept id says nothing
        self.read(3600)                                                 # the hourly ask: the label's id is the board's own
        self.assertIsNotNone(self.registry_store().latest_stay("id-2", L2).ended_at)
        self.assertEqual(self.stay_now("id-1", L1), first)

    def test_a_restart_between_the_first_sighting_and_the_press_keeps_the_stay(self):
        self.page()
        began = self.stay_now("id-1", L1)
        self.clock.forward(600)
        self.app = App(self.load_registry(), self.clock, self.fake.services)    # the service is started again on the same store
        self.client = self.sign_in("alice")
        self.read()
        self.assertEqual(self.stay_now("id-1", L1), began)
        self.slow(5, NEVER)
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(self.registry_store().latest_press("id-1", "1").since, began)
        self.read()
        self.assertFalse(self.offered("t-ACM-1", "complete"))


globals().update(n.on_a_blocked_row(StayTest))

B1 = "2026-11-20T10:00:00Z"      # id-1's blocked time, unchanged since its press
B_OLD, B2 = "2026-12-20T10:00:00Z", "2027-01-10T10:00:00Z"      # id-4 was pressed in a stay blocked at B_OLD, and is back, blocked at B2
U_OLD = "2026-12-01T10:00:00Z"   # id-5's updatedAt when it was pressed: the old `since` of a row with no blocked time
SHA = n.SHA
CLOSING = comments.closing_lines("alice", [("app", SHA)])


def press_comment(cid, first):
    return {"id": cid, "body": "%s\n\n%s" % (first, "\n".join(CLOSING)), "createdAt": "2027-01-15T07:59:00Z", "authorType": "user"}


class OldStoreTest(n.Case):
    """A store written by the code before W-H10 (its schema is this one's without the stays tables, checked against a `git archive` of
    origin/main; its kept list has no stay on any ticket; its presses carry the old `since`: blockedTransitionAt, else updatedAt) is
    carried over at the first read: nothing is offered twice, and nothing settles wrongly."""

    def setUp(self):
        super().setUp()
        self.board.rows_by_label = {
            "label-1": [n.tv.row(1, (n.L1,), blockedTransitionAt=B1), n.tv.row(3, (n.L1,)), n.tv.row(4, (n.L1,), blockedTransitionAt=B2),
                        n.tv.row(5, (n.L1,))],
            "label-2": [n.tv.row(2, (n.L2,))], "label-4": [n.prow(20)]}
        self.board.issues.update({"id-1": n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=B1), "id-3": n.fresh(3, n.L1, n.OTHER),
                                  "id-4": n.fresh(4, n.L1, n.OTHER, blockedTransitionAt=B2), "id-5": n.fresh(5, n.L1, n.OTHER)})
        self.board.comments_by_issue.update({"id-3": [], "id-4": [], "id-5": []})
        self.page()                                                    # the list as it was kept, made below into the old shape
        self.old_store()
        self.app = App(self.load_registry(), self.clock, self.fake.services)    # the new version starts on it
        self.client = self.sign_in("alice")

    def old_store(self):
        store, now = self.registry_store(), self.clock.now
        with sqlite3.connect(store.path) as conn:
            conn.executescript("drop table stays; drop table stays_to_adopt;")
            body = json.loads(conn.execute("select body from board_list").fetchone()[0])
            for one in body["tickets"] + body["planning"]:
                del one["stay_began"]
            conn.execute("update board_list set body = ?", (json.dumps(body),))

        def pressed(ticket, round_, kind, since, **at):
            return store.record_press(ticket=ticket, round=round_, since=since, kind=kind, username="alice", now=at.get("now", now - 120),
                                      commit=SHA, identifier="ACM-" + ticket[3:], title="T", comment_end="\n".join(CLOSING), seen_ids="[]")
        # A done press on a blocked row: its comment is on the ticket, the label is still there (Finish this press is due).
        one = pressed("id-1", "1", "complete", parse_time(B1))
        store.finish_press(one, "{}", presses.ENDED_LANDED)
        store.mark_comment_seen(one, now - 60)
        self.board.comments_by_issue["id-1"].append(press_comment("c-1", "QA complete"))
        # A held press on a row with no blocked time, recorded under its updatedAt: its comment has landed since, moving updatedAt.
        two = pressed("id-2", "2", "accept", parse_time("2026-12-01T10:00:00Z"))
        store.mark_unconfirmed(two, now - 90, "the update: no answer after 30 s")
        self.board.comments_by_issue["id-2"].append(press_comment("c-2", "Accept"))
        # A press given back, whose comment turned up after.
        three = pressed("id-3", "1", "complete", parse_time("2026-12-01T10:00:00Z"))
        store.mark_unconfirmed(three, now - 300, "the update: no answer after 30 s")
        store.give_back_press(three, now - 150)
        self.board.comments_by_issue["id-3"].append(press_comment("c-3", "QA complete"))
        # A press of an earlier stay of a ticket that has come back since (blocked again, at B2).
        four = pressed("id-4", "1", "complete", parse_time(B_OLD), now=now - 86400 * 5)
        store.finish_press(four, "{}", presses.ENDED_LANDED)
        # A press the board answered, on a row with no blocked time: the label went, so the one there now came back.
        five = pressed("id-5", "1", "complete", parse_time(U_OLD), now=now - 86400 * 5)
        store.finish_press(five, "{}", presses.ENDED_LANDED)

    def press(self, ticket, kind):
        return self.post("/press", ticket=ticket, kind=kind, inplace=True).text

    def test_the_old_list_is_no_list_and_the_first_open_reads_the_board(self):
        before = self.board.count("who_am_i")
        self.page()
        self.assertEqual(self.board.count("who_am_i"), before + 1)
        with sqlite3.connect(self.registry_store().path) as conn:
            self.assertEqual(conn.execute("select count(*) from stays_to_adopt").fetchone()[0], 0)

    def test_nothing_is_offered_twice_and_nothing_settles_wrongly(self):
        self.page()
        self.fake.run_behind()
        text = self.page()
        store = self.registry_store()
        self.assertEqual(store.latest_press("id-2", "2").state, "done")          # the held press settled: its comment is there
        self.assertEqual(store.latest_press("id-3", "1").state, "done")          # the given-back press landed late
        for key in ("t-ACM-1", "t-ACM-2", "t-ACM-3"):
            self.assertNotIn('name="kind" value=', n.section(text, key), key)
        for key in ("t-ACM-4", "t-ACM-5"):
            self.assertIn('name="kind" value="complete"', n.section(text, key), key)
        for ticket, kind in (("id-1", "complete"), ("id-2", "accept"), ("id-3", "complete")):
            self.assertIn("already been pressed", self.press(ticket, kind), ticket)
        self.assertEqual(self.board.writes, [])
        self.assertIn("posted on ACM-4", self.press("id-4", "complete"))
        self.assertIn("posted on ACM-5", self.press("id-5", "complete"))
        self.assertEqual([one["ticket"] for one in self.board.writes], ["id-4", "id-5"])
        self.assertEqual(store.latest_press("id-4", "1").since, store.latest_stay("id-4", L1).began_at)

    def test_finish_this_press_is_still_accepted_for_the_done_press_on_the_blocked_row(self):
        self.page()
        self.fake.run_behind()
        self.clock.forward(600)
        self.assertIn("Finish this press</button>", n.section(self.page(), "t-ACM-1"))
        self.assertIn("Finished:", self.post("/finish", ticket="id-1", round="1", inplace=True).text)
        self.assertEqual([(one["ticket"], one["body"]) for one in self.board.writes], [("id-1", "")])


if __name__ == "__main__":
    unittest.main()
