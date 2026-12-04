"""What the service keeps of the chat, per project: who, when and the tokens reported; the daily ceiling. Never any text."""
import os
import sqlite3
import threading

import helpers
from qa import model as m
from qa.store import Store

DAY = "2027-01-15"
T = 1_800_000_000.0


class ChatLedgerTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "one.sqlite3"))

    def begin(self, user="sam", at=T, day=DAY, ceiling=5):
        return self.store.chat_begin(at, day, user, rate_since=at - 60, rate_max=3, ceiling=ceiling)

    def test_a_message_is_a_row_of_who_and_when_then_its_tokens_and_how_it_ended(self):
        row, refused = self.begin()
        self.assertIsNone(refused)
        self.store.chat_end(row, m.ENDED, m.Usage(10, 20, 3, 4))
        rows = self.store.chat_rows(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].username, rows[0].at, rows[0].ending, rows[0].input_tokens, rows[0].output_tokens,
                          rows[0].cache_read, rows[0].cache_write), ("sam", T, m.ENDED, 10, 20, 3, 4))

    def test_the_rate_is_per_person_over_the_window(self):
        for _ in range(3):
            self.assertIsNone(self.begin()[1])
        self.assertEqual(self.begin()[1], "rate")
        self.assertIsNone(self.begin(user="lena")[1])
        self.assertIsNone(self.begin(at=T + 61)[1])

    def test_the_ceiling_is_per_day_for_the_project(self):
        for n in range(5):
            self.assertIsNone(self.begin(user="u%d" % n)[1])
        self.assertEqual(self.begin(user="other")[1], "ceiling")
        self.assertIsNone(self.begin(user="other", day="2027-01-16", at=T + 86400)[1])

    def test_a_refused_message_is_not_counted(self):
        for _ in range(3):
            self.begin()
        self.begin()
        self.assertEqual(len(self.store.chat_rows(10)), 3)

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

    def test_the_ceiling_is_kept_and_its_change_recorded(self):
        self.assertIsNone(self.store.chat_ceiling())
        self.store.set_chat_ceiling(50, (T, "sam", "chat daily ceiling: 50 messages"))
        self.assertEqual(self.store.chat_ceiling(), 50)
        self.assertEqual(self.store.load_changes(1)[0].what, "chat daily ceiling: 50 messages")

    def test_no_table_has_a_column_for_text(self):
        with sqlite3.connect(self.store.path) as conn:
            columns = {row[1] for row in conn.execute("pragma table_info(chat_usage)")}
        self.assertEqual(columns, {"id", "at", "day", "username", "ending", "input_tokens", "output_tokens", "cache_read", "cache_write"})
