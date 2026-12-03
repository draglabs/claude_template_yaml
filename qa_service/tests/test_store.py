import os
import sqlite3
import stat
import unittest

import helpers
from qa import signin
from qa.store import Store


class StoreTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.data, "alpha.sqlite3")
        self.store = Store(self.path)

    def test_the_file_is_private_to_its_owner(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode) & 0o077, 0)

    def test_a_session_is_found_by_its_token_and_host_only(self):
        token, csrf = self.store.create_session("qa.alpha.example.test", "alice", 1000.0, 600, "fp1")
        found = self.store.find_session(token, "qa.alpha.example.test", 1001.0)
        self.assertEqual((found.username, found.csrf, found.fingerprint), ("alice", csrf, "fp1"))
        self.assertIsNone(self.store.find_session(token, "release.alpha.example.test", 1001.0))
        self.assertIsNone(self.store.find_session("another", "qa.alpha.example.test", 1001.0))

    def test_the_token_itself_is_not_stored(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        with open(self.path, "rb") as handle:
            self.assertNotIn(token.encode(), handle.read())

    def test_a_session_expires(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        self.assertIsNotNone(self.store.find_session(token, "h", 1599.0))
        self.assertIsNone(self.store.find_session(token, "h", 1600.0))

    def test_an_asked_status_keeps_the_last_good_answer_beside_the_latest_failure(self):
        self.store.keep_asked("app", "dev", 100.0, "BODY1", "")
        self.store.keep_asked("app", "dev", 200.0, None, "it did not answer")
        row = self.store.load_statuses()[("app", "dev", "asked")]
        self.assertEqual((row.body, row.at, row.problem, row.tried_at), ("BODY1", 100.0, "it did not answer", 200.0))
        self.store.keep_asked("app", "dev", 300.0, "BODY2", "")
        row = self.store.load_statuses()[("app", "dev", "asked")]
        self.assertEqual((row.body, row.at, row.problem, row.tried_at), ("BODY2", 300.0, "", 300.0))

    def test_a_failure_with_nothing_answered_before_keeps_no_body(self):
        self.store.keep_asked("app", "dev", 200.0, None, "it did not answer")
        row = self.store.load_statuses()[("app", "dev", "asked")]
        self.assertEqual((row.body, row.at), (None, None))

    def test_a_posted_status_is_kept_apart_and_the_latest_replaces_the_one_before(self):
        self.store.keep_posted("plugin", "production", 100.0, "ONE")
        self.store.keep_posted("plugin", "production", 150.0, "TWO")
        self.store.keep_asked("plugin", "production", 160.0, "ASKED", "")
        rows = self.store.load_statuses()
        self.assertEqual((rows[("plugin", "production", "posted")].body, rows[("plugin", "production", "posted")].at), ("TWO", 150.0))
        self.assertEqual(rows[("plugin", "production", "asked")].body, "ASKED")

    def test_the_commit_count_is_kept_for_the_pair_of_commits_it_was_read_for(self):
        self.store.keep_ahead("app", "live1", "dev1", 100.0, 4, False, "")
        row = self.store.load_aheads()["app"]
        self.assertEqual((row.live, row.dev, row.count, row.capped, row.read_at), ("live1", "dev1", 4, False, 100.0))
        self.store.keep_ahead("app", "live1", "dev1", 200.0, None, False, "the git host refused the token")
        row = self.store.load_aheads()["app"]
        self.assertEqual((row.count, row.read_at, row.problem, row.tried_at), (4, 100.0, "the git host refused the token", 200.0))
        self.store.keep_ahead("app", "live1", "dev2", 300.0, None, False, "failed again")      # other commits: the old count is not kept
        self.assertIsNone(self.store.load_aheads()["app"].count)

    def test_the_accepted_tickets_are_kept_apart_from_the_waiting_list_and_a_failure_keeps_the_last_good_one(self):
        self.assertIsNone(self.store.load_accepted())
        self.store.save_accepted(100.0, "BODY")
        self.store.save_accepted_problem(200.0, "the board said no")
        kept = self.store.load_accepted()
        self.assertEqual((kept.body, kept.read_at, kept.problem, kept.tried_at), ("BODY", 100.0, "the board said no", 200.0))
        self.store.save_accepted(300.0, "NEW")
        self.assertEqual(self.store.load_accepted().problem, "")
        self.assertIsNone(self.store.load_list())

    def test_deleting_a_session_ends_it(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        self.store.delete_session(token)
        self.assertIsNone(self.store.find_session(token, "h", 1001.0))

    def test_creating_a_session_clears_the_expired_ones(self):
        old, _ = self.store.create_session("h", "alice", 1000.0, 10, "fp")
        self.store.create_session("h", "alice", 2000.0, 10, "fp")
        conn = sqlite3.connect(self.path)
        self.assertEqual(conn.execute("select count(*) from sessions").fetchone()[0], 1)
        conn.close()

    def test_attempts_are_charged_per_username_and_five_lock(self):
        results = [self.store.charge_attempt("alice", 1000.0, signin.after_failure) for _ in range(6)]
        self.assertEqual([allowed for _, allowed in results], [True] * 5 + [False])
        self.assertTrue(self.store.charge_attempt("bob", 1001.0, signin.after_failure)[1])
        self.store.clear_failures("alice")
        self.assertTrue(self.store.charge_attempt("alice", 1002.0, signin.after_failure)[1])

    def test_parallel_attempts_never_get_more_than_five(self):
        import threading
        allowed = []
        threads = [threading.Thread(target=lambda: allowed.append(
            self.store.charge_attempt("alice", 1000.0, signin.after_failure)[1])) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(allowed.count(True), 5)

    def test_the_failure_table_is_capped_and_never_drops_a_lock(self):
        self.store.max_failure_rows = 3
        for _ in range(5):
            self.store.charge_attempt("locked-one", 1000.0, signin.after_failure)
        for i in range(6):
            self.store.charge_attempt("name%d" % i, 1001.0 + i, signin.after_failure)
        conn = sqlite3.connect(self.path)
        names = {row[0] for row in conn.execute("select username from failures")}
        conn.close()
        self.assertIn("locked-one", names)
        self.assertLessEqual(len(names), 3)
        self.assertIn("name5", names)

    def test_old_failures_are_dropped_when_a_new_one_is_recorded(self):
        self.store.charge_attempt("old-name", 1000.0, signin.after_failure)
        self.store.charge_attempt("new-name", 1000.0 + signin.FAILURE_WINDOW_SECONDS + 1, signin.after_failure)
        conn = sqlite3.connect(self.path)
        names = [row[0] for row in conn.execute("select username from failures")]
        conn.close()
        self.assertEqual(names, ["new-name"])

    def test_another_store_is_another_file(self):
        other = Store(os.path.join(self.data, "beta.sqlite3"))
        token, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        self.assertIsNone(other.find_session(token, "h", 1001.0))


if __name__ == "__main__":
    unittest.main()


class KeptListTest(unittest.TestCase):
    def setUp(self):
        import tempfile, shutil
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "p.sqlite3")
        self.store = Store(self.path)

    def test_nothing_is_kept_until_something_is_read(self):
        self.assertIsNone(self.store.load_list())

    def test_a_list_is_kept_with_when_it_was_read_and_outlives_a_restart(self):
        self.store.save_list(1000.0, '{"a": 1}')
        self.assertEqual(Store(self.path).load_list(), (1000.0, '{"a": 1}', "", 1000.0))

    def test_a_failed_read_is_kept_beside_the_list_and_does_not_replace_it(self):
        self.store.save_list(1000.0, "body")
        self.store.save_problem(1500.0, "the board did not answer")
        self.assertEqual(self.store.load_list(), (1000.0, "body", "the board did not answer", 1500.0))
        self.store.save_list(2000.0, "newer")
        self.assertEqual(self.store.load_list(), (2000.0, "newer", "", 2000.0))

    def test_a_failure_before_any_list_leaves_no_list_but_says_why(self):
        self.store.save_problem(1500.0, "down")
        kept = self.store.load_list()
        self.assertEqual((kept.body, kept.read_at, kept.problem), (None, None, "down"))
