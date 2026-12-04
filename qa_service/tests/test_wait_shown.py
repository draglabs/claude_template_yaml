"""W-H12: how long a ticket has waited is not understated. A stay first seen with no blockedTransitionAt is shown as waiting at least since
the row's `updatedAt` as it stood at that first sighting, kept with the stay; a later comment does not move it; a blocked row reads as
before; a store from before keeps working. Every value is made up; nothing opens a connection."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

import test_notes_presses as n
from qa import stays
from qa.store import Store

L1, L2, PL = "fdr_qa_1", "fdr_qa_2", "fdr_question"
DAY = 86400


def iso(moment):
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seen(*sightings):
    """(ticket, label, blocked, updated) for each ticket a read listed."""
    return stays.Seen([stays.Sighting(t, label, blocked, 0.0, updated) for t, label, blocked, updated in sightings], {L1, L2, PL}, {L1, L2, PL})


class StayKeepsUpdatedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "alpha.sqlite3")
        self.store = Store(self.path)

    def test_the_updated_time_of_the_first_sighting_is_kept_and_a_later_one_does_not_move_it(self):
        first = self.store.see_stays(seen(("t1", L1, None, 50.0)), 100.0)
        self.assertEqual(first[("t1", L1)].waited_from, 50.0)            # the very first read already shows it
        later = self.store.see_stays(seen(("t1", L1, None, 150.0)), 200.0)   # a comment moved updatedAt
        self.assertEqual(later[("t1", L1)].waited_from, 50.0)
        self.assertEqual(Store(self.path).latest_stay("t1", L1).updated, 50.0)
        self.assertEqual(later[("t1", L1)].began_at, 100.0)               # the identity is the first sighting, as before

    def test_what_is_shown(self):
        self.assertEqual((stays.Stay(100.0, None, None, 50.0).waited_from, stays.Stay(100.0, None, None, 50.0).at_least), (50.0, True))
        self.assertEqual(stays.Stay(100.0, None, None, 150.0).waited_from, 100.0)     # never later than the first sighting
        self.assertEqual((stays.Stay(100.0, 70.0, None, 50.0).waited_from, stays.Stay(100.0, 70.0, None, 50.0).at_least), (70.0, False))
        self.assertEqual((stays.Stay(100.0, None, None).waited_from, stays.Stay(100.0, None, None).at_least), (100.0, True))

    def test_a_store_from_before_gets_the_column_and_its_open_stay_shows_at_least_since_its_first_sighting(self):
        with sqlite3.connect(self.path) as conn:
            conn.executescript("drop table stays; create table stays (id integer primary key autoincrement, ticket text not null, "
                               "label text not null, began_at real not null, blocked real, ended_at real);"
                               "insert into stays (ticket, label, began_at, blocked) values ('t1', 'fdr_qa_1', 100.0, null);")
        store = Store(self.path)
        old = store.latest_stay("t1", L1)
        self.assertEqual((old.began_at, old.updated, old.waited_from, old.at_least), (100.0, None, 100.0, True))
        got = store.see_stays(seen(("t1", L1, None, 50.0), ("t2", L1, None, 60.0)), 200.0)
        self.assertEqual((got[("t1", L1)].waited_from, got[("t2", L1)].waited_from), (100.0, 60.0))


class PageTest(n.Case):
    """Through the WSGI app against the fake board: two tickets with no blocked time, first seen in the opposite order of their updatedAt."""

    def setUp(self):
        super().setUp()
        now = self.clock.now
        self.board.rows_by_label = {"label-1": [n.tv.row(1, (n.L1,), updatedAt=iso(now - 2 * DAY))], "label-2": [], "label-4": []}
        self.page()
        self.fake.run_behind()
        self.clock.forward(60)
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,), updatedAt=iso(now - 3 * DAY))]
        self.board.issues["id-2"] = n.fresh(2, n.L2, updatedAt=iso(now - 3 * DAY))
        self.read()

    def read(self):
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()

    def test_waiting_at_least_since_the_row_s_updated_time_and_sorted_by_it(self):
        text = self.page()
        self.assertIn("First look. Waiting at least 2 days.", text)
        self.assertIn("Final accept. Waiting at least 3 days.", text)
        self.assertLess(text.index("ACM-2"), text.index("ACM-1"))        # first seen later, waited longer: first

    def test_a_comment_later_does_not_move_it(self):
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,), updatedAt=iso(self.clock.now))]
        self.board.comments_by_issue["id-2"].append(n.tv.comment("a later comment", iso(self.clock.now)))
        self.read()
        self.assertIn("Final accept. Waiting at least 3 days.", self.page())
        # As first seen (the fake moves updatedAt by a millisecond per change to the comments it has seen).
        self.assertAlmostEqual(self.registry_store().latest_stay("id-2", L2).updated, self.clock.now - 3 * DAY - 180, delta=0.01)

    def test_a_row_with_a_blocked_time_reads_as_before(self):
        self.board.rows_by_label["label-1"] = [n.tv.row(3, (n.L1,), blockedTransitionAt=iso(self.clock.now - 2 * DAY),
                                                         updatedAt=iso(self.clock.now - 9 * DAY))]
        self.board.comments_by_issue["id-3"] = []
        self.read()
        self.assertIn("First look. Waiting 2 days.", self.page())


class UnderAMinuteTest(n.Case):
    """A lower bound under a minute is no bound worth saying: a future, missing or unreadable updatedAt reads as it did before."""

    def test_a_bound_under_a_minute_reads_less_than_a_minute_and_one_over_reads_at_least(self):
        now = self.clock.now
        no_time = n.tv.row(3, (n.L1,))
        del no_time["updatedAt"]
        self.board.rows_by_label = {"label-1": [n.tv.row(1, (n.L1,), updatedAt=iso(now + DAY)), n.tv.row(2, (n.L1,), updatedAt="not a time"),
                                                no_time, n.tv.row(4, (n.L1,), updatedAt=iso(now - 60)), n.tv.row(5, (n.L1,), updatedAt=iso(now - 45))],
                                    "label-2": [], "label-4": []}
        self.board.comments_by_issue.update({"id-3": [], "id-4": [], "id-5": []})
        text = self.page()
        self.assertEqual(text.count("First look. Waiting less than a minute."), 4)
        self.assertNotIn("at least less than", text)
        self.assertIn("First look. Waiting at least 1 minute.", text)


if __name__ == "__main__":
    unittest.main()
