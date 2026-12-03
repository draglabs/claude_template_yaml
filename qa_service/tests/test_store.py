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
        token, csrf = self.store.create_session("qa.alpha.example.test", "alice", 1000.0, 600)
        found = self.store.find_session(token, "qa.alpha.example.test", 1001.0)
        self.assertEqual((found.username, found.csrf), ("alice", csrf))
        self.assertIsNone(self.store.find_session(token, "release.alpha.example.test", 1001.0))
        self.assertIsNone(self.store.find_session("another", "qa.alpha.example.test", 1001.0))

    def test_the_token_itself_is_not_stored(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600)
        with open(self.path, "rb") as handle:
            self.assertNotIn(token.encode(), handle.read())

    def test_a_session_expires(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600)
        self.assertIsNotNone(self.store.find_session(token, "h", 1599.0))
        self.assertIsNone(self.store.find_session(token, "h", 1600.0))

    def test_deleting_a_session_ends_it(self):
        token, _ = self.store.create_session("h", "alice", 1000.0, 600)
        self.store.delete_session(token)
        self.assertIsNone(self.store.find_session(token, "h", 1001.0))

    def test_creating_a_session_clears_the_expired_ones(self):
        old, _ = self.store.create_session("h", None, 1000.0, 10)
        self.store.create_session("h", None, 2000.0, 10)
        conn = sqlite3.connect(self.path)
        self.assertEqual(conn.execute("select count(*) from sessions").fetchone()[0], 1)
        conn.close()

    def test_failures_are_counted_and_cleared_per_username(self):
        self.assertEqual(self.store.lock_state("alice"), LockState(0, None, None))
        for i in range(5):
            state = self.store.record_failure("alice", 1000.0, signin.after_failure)
        self.assertTrue(signin.is_locked(state, 1000.0))
        self.assertTrue(signin.is_locked(self.store.lock_state("alice"), 1001.0))
        self.assertFalse(signin.is_locked(self.store.lock_state("bob"), 1001.0))
        self.store.clear_failures("alice")
        self.assertEqual(self.store.lock_state("alice"), LockState(0, None, None))

    def test_old_failures_are_dropped_when_a_new_one_is_recorded(self):
        self.store.record_failure("old-name", 1000.0, signin.after_failure)
        self.store.record_failure("new-name", 1000.0 + signin.FAILURE_WINDOW_SECONDS + 1, signin.after_failure)
        conn = sqlite3.connect(self.path)
        names = [row[0] for row in conn.execute("select username from failures")]
        conn.close()
        self.assertEqual(names, ["new-name"])

    def test_another_store_is_another_file(self):
        other = Store(os.path.join(self.data, "beta.sqlite3"))
        token, _ = self.store.create_session("h", "alice", 1000.0, 600)
        self.assertIsNone(other.find_session(token, "h", 1001.0))


if __name__ == "__main__":
    unittest.main()
