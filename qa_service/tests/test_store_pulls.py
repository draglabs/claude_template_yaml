import os
import tempfile
import unittest

from qa.store import Store


class StorePullsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(os.path.join(folder.name, "s.sqlite3"))

    def test_a_good_read_replaces_the_list_and_a_failure_leaves_it_with_the_problem(self):
        self.store.keep_pulls("app", 10.0, "[]", "")
        self.store.keep_pulls("app", 20.0, None, "down")
        row = self.store.load_pulls()["app"]
        self.assertEqual((row.body, row.read_at, row.problem, row.tried_at), ("[]", 10.0, "down", 20.0))
        self.store.keep_pulls("app", 30.0, "[]", "")
        self.assertEqual(self.store.load_pulls()["app"].problem, "")

    def test_a_failure_with_nothing_read_keeps_no_list(self):
        self.store.keep_pulls("app", 20.0, None, "down")
        self.assertIsNone(self.store.load_pulls()["app"].body)

    def test_a_branch_read_that_fails_keeps_the_last_branch(self):
        self.store.keep_branch("t1", 10.0, "w-1/x", "")
        self.store.keep_branch("t1", 20.0, None, "down")
        row = self.store.load_branches()["t1"]
        self.assertEqual((row.branch, row.read_at, row.problem), ("w-1/x", 10.0, "down"))

    def test_branches_of_tickets_that_left_are_dropped(self):
        for ticket in ("t1", "t2", "t3"):
            self.store.keep_branch(ticket, 1.0, "b", "")
        self.store.drop_branches_except(["t2"])
        self.assertEqual(list(self.store.load_branches()), ["t2"])

    def test_a_removed_repo_takes_its_list_with_it(self):
        self.store.keep_pulls("app", 1.0, "[]", "")
        self.store.keep_pulls("other", 1.0, "[]", "")
        self.store.forget_app("app")
        self.assertEqual(list(self.store.load_pulls()), ["other"])


if __name__ == "__main__":
    unittest.main()
