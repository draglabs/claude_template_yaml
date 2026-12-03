import os
import tempfile
import threading
import unittest

import helpers  # noqa: F401
from qa.store import Store


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir)
        self.store = Store(os.path.join(self.dir, "p.sqlite3"))

    def approve(self, tab="App", version="1.0.1", at=10.0):
        return self.store.record_approval(tab=tab, username="alice", now=at, commit="a" * 40, version=version, tag_name="v" + version,
                                         comment="c", unsettled=["dev_behind_main"], overridden=[])


class ApprovalTest(StoreCase):
    def test_an_approval_is_recorded_in_state_approved_with_everything_asked(self):
        got = self.approve()
        self.assertTrue(got.stands)
        row = self.store.release_approval(got.id)
        self.assertEqual((row.state, row.username, row.commit, row.version, row.tag_name, row.comment, row.unsettled, row.overridden),
                         ("approved", "alice", "a" * 40, "1.0.1", "v1.0.1", "c", ["dev_behind_main"], []))

    def test_at_most_one_approval_of_a_tab_is_in_flight_and_the_second_is_kept_as_refused(self):
        first, second = self.approve(), self.approve(version="1.0.2")
        self.assertTrue(first.stands)
        self.assertFalse(second.stands)
        row = self.store.release_approval(second.id)
        self.assertEqual(row.state, "refused")
        self.assertIn("on its way", row.reason)
        self.assertEqual(len(self.store.release_approvals("App", 10)), 2)

    def test_another_tab_is_not_held_by_it(self):
        self.approve()
        self.assertTrue(self.approve(tab="Plugin").stands)

    def test_a_finished_one_frees_the_tab_and_is_never_deleted(self):
        first = self.approve()
        self.store.set_release_state(first.id, "refused", "no", 11.0)
        second = self.approve(version="1.0.2")
        self.assertTrue(second.stands)
        self.assertEqual([r.id for r in self.store.release_approvals("App", 10)], [second.id, first.id])

    def test_sending_is_claimed_once(self):
        got = self.approve()
        self.assertTrue(self.store.claim_sending(got.id, 11.0))
        self.assertFalse(self.store.claim_sending(got.id, 12.0))
        self.assertEqual(self.store.release_approval(got.id).state, "sending")

    def test_the_in_flight_one_of_a_tab_and_of_the_project(self):
        got = self.approve()
        self.assertEqual(self.store.release_in_flight("App").id, got.id)
        self.assertIsNone(self.store.release_in_flight("Plugin"))
        self.assertEqual([r.id for r in self.store.releases_in_flight()], [got.id])

    def test_two_threads_record_one_standing_approval(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.approve().stands)) for _ in range(8)]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        self.assertEqual(sorted(results), [False] * 7 + [True])

    def test_the_facts_read_for_a_tab_are_kept_with_a_failure_beside_them(self):
        self.store.keep_release_facts("App", 5.0, '{"a": 1}')
        self.store.keep_release_problem("App", 9.0, "down")
        kept = self.store.load_release_facts()["App"]
        self.assertEqual((kept.body, kept.read_at, kept.problem, kept.tried_at), ('{"a": 1}', 5.0, "down", 9.0))


if __name__ == "__main__":
    unittest.main()
