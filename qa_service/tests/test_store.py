import os
import sqlite3
import stat
import unittest

import helpers
from qa import signin
from qa.signin import LockState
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
        self.assertEqual(self.store.lock_state("alice"), LockState(0, None, None))
        results = [self.store.charge_attempt("alice", 1000.0, signin.after_failure) for _ in range(6)]
        self.assertEqual([allowed for _, allowed in results], [True] * 5 + [False])
        self.assertTrue(signin.is_locked(self.store.lock_state("alice"), 1001.0))
        self.assertTrue(self.store.charge_attempt("bob", 1001.0, signin.after_failure)[1])
        self.store.clear_failures("alice")
        self.assertEqual(self.store.lock_state("alice"), LockState(0, None, None))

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
