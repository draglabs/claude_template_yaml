import os

import helpers
from qa.store import Store


class SettingsRecordTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "alpha.sqlite3"))

    def test_the_record_is_newest_first_and_bounded(self):
        for n in range(5):
            self.store.record_change(100.0 + n, "alice", "change %d" % n)
        rows = self.store.load_changes(3)
        self.assertEqual([r.what for r in rows], ["change 4", "change 3", "change 2"])
        self.assertEqual((rows[0].at, rows[0].username), (104.0, "alice"))

    def test_the_last_change_of_each_secret_is_who_and_when(self):
        self.store.record_change(100.0, "alice", "board key", secret="board key")
        self.store.record_change(200.0, "bob", "board key", secret="board key")
        self.store.record_change(150.0, "alice", "git token of app", secret="git token of app")
        self.store.record_change(300.0, "alice", "presser added: dana")
        last = self.store.last_secret_changes()
        self.assertEqual(last, {"board key": (200.0, "bob"), "git token of app": (150.0, "alice")})

    def test_deleting_the_sessions_of_one_user_leaves_the_others(self):
        a, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        b, _ = self.store.create_session("h", "bob", 1000.0, 600, "fp")
        a2, _ = self.store.create_session("h", "alice", 1000.0, 600, "fp")
        self.assertEqual(self.store.delete_sessions_for("alice"), 2)
        self.assertIsNone(self.store.find_session(a, "h", 1001.0))
        self.assertIsNone(self.store.find_session(a2, "h", 1001.0))
        self.assertIsNotNone(self.store.find_session(b, "h", 1001.0))
