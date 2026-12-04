"""What the service keeps of the chat, per project: who, when and the tokens reported; the daily ceiling. Never any text."""
import os
import threading

import helpers
from qa.store import Store

DAY = "2027-01-15"
T = 1_800_000_000.0


class ChatLedgerTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "one.sqlite3"))

    def begin(self, user="sam", at=T, day=DAY, ceiling=5):
        return self.store.chat_begin(at, day, user, rate_since=at - 60, rate_max=3, ceiling=ceiling)

    def test_the_rate_is_per_person_over_the_window(self):
        for _ in range(3):
            self.assertIsNone(self.begin()[1])
        self.assertEqual(self.begin()[1], "rate")
        self.assertEqual(len(self.store.chat_rows(10)), 3)          # a refused message is not counted
        self.assertIsNone(self.begin(user="lena")[1])
        self.assertIsNone(self.begin(at=T + 61)[1])

    def test_the_ceiling_is_per_day_for_the_project(self):
        for n in range(5):
            self.assertIsNone(self.begin(user="u%d" % n)[1])
        self.assertEqual(self.begin(user="other")[1], "ceiling")
        self.assertIsNone(self.begin(user="other", day="2027-01-16", at=T + 86400)[1])

    def test_concurrent_messages_never_pass_the_ceiling(self):
        passed = []

        def one(n):
            row, refused = self.store.chat_begin(T, DAY, "u%d" % n, rate_since=T - 60, rate_max=3, ceiling=5)
            if refused is None:
                passed.append(row)
        threads = [threading.Thread(target=one, args=(n,)) for n in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(passed), 5)
