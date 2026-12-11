"""W-H4: what lands a press, when the button comes back, how the press's own comment is recognised, and what the press
record keeps. Pure rules and the store; no board."""
import os
import shutil
import sqlite3
import tempfile
import unittest

import helpers
from qa import comments, presses
from qa.store import Store

NOW = 1_800_000_000.0
BY = "alice"
CLOSING = ["By: alice", "Deployed commit: abc123"]


def iso(at):
    import datetime
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def body(first="Accept", notes=(), closing=CLOSING):
    lines = [first, ""]
    for note in notes:
        lines += [comments.quoted(note), ""]
    return "\n".join(lines + list(closing)) + "\n"


_ids = iter(range(1, 10 ** 6))


def made(text, at=NOW + 1, **extra):
    return dict({"id": "c-%d" % next(_ids), "body": text, "createdAt": iso(at), "authorType": "user"}, **extra)


class SettleTest(unittest.TestCase):
    def test_the_press_s_own_comment_lands_it_the_label_on_or_gone(self):
        self.assertEqual(presses.settle(NOW, NOW + 1, carries=True, commented=True), presses.LANDED)
        self.assertEqual(presses.settle(NOW, NOW + 1, carries=False, commented=True), presses.LANDED)

    def test_the_label_gone_without_its_comment_is_another_hand_s_not_sent_two_minutes_after_the_give_up_and_not_before(self):
        # W-H15: the label gone counts as landed only with the press's own comment on the ticket.
        self.assertEqual(presses.settle(NOW, NOW + 1, carries=False, commented=False), presses.WAIT)
        self.assertEqual(presses.settle(NOW, NOW + 119, carries=False, commented=False), presses.WAIT)
        self.assertEqual(presses.settle(NOW, NOW + 120, carries=False, commented=False), presses.LEFT)

    def test_a_press_whose_comment_cannot_be_looked_for_is_landed_by_the_label_gone_as_before(self):
        self.assertEqual(presses.settle(NOW, NOW + 1, carries=False, commented=False, knowable=False), presses.LANDED)
        self.assertEqual(presses.settle(NOW, NOW + 120, carries=True, commented=False, knowable=False), presses.NOT_LANDED)

    def test_with_neither_sign_the_button_comes_back_two_minutes_after_the_give_up_and_not_before(self):
        self.assertEqual(presses.GIVE_BACK_AFTER_S, 120)
        self.assertEqual(presses.settle(NOW, NOW + 119, carries=True, commented=False), presses.WAIT)
        self.assertEqual(presses.settle(NOW, NOW + 120, carries=True, commented=False), presses.NOT_LANDED)

    def test_the_two_minutes_are_counted_from_the_give_up_never_from_the_request_start(self):
        pressed, gave_up = NOW, NOW + 30                                  # the update waited 30 seconds
        self.assertEqual(presses.settle(gave_up, pressed + 130, carries=True, commented=False), presses.WAIT)   # 130 s from the request, 100 from the give-up
        self.assertEqual(presses.settle(gave_up, pressed + 150, carries=True, commented=False), presses.NOT_LANDED)

    def test_a_row_with_no_give_up_time_counts_from_the_press_s_time_plus_its_budget(self):
        self.assertEqual(presses.gave_up_of(NOW, None), NOW + presses.PRESS_BUDGET_S)
        self.assertEqual(presses.gave_up_of(NOW, NOW + 7), NOW + 7)

    def test_a_row_is_left_in_flight_by_a_crash_only_after_the_press_and_the_reads_after_it_could_have_ended(self):
        self.assertEqual(presses.STALE_INFLIGHT_S, 45)


class ThePressesCommentTest(unittest.TestCase):
    def found(self, listed, first="Accept", closing=CLOSING, seen=()):
        return comments.press_comment_found(listed, first, closing, seen)

    def test_its_first_line_its_by_line_and_its_commit_line_written_by_a_user_and_not_there_before_the_press(self):
        self.assertTrue(self.found([made(body())]))
        self.assertTrue(self.found([made(body(notes=["a note"]))]))

    def test_each_part_is_compared(self):
        self.assertFalse(self.found([made(body(first="QA complete"))]))
        self.assertFalse(self.found([made(body(closing=["By: carol", "Deployed commit: abc123"]))]))
        self.assertFalse(self.found([made(body(closing=["By: alice", "Deployed commit: 0ld000"]))]))
        self.assertFalse(self.found([made(body(closing=["By: alice", "deployed commit not known"]))]))
        self.assertFalse(self.found([made(body(closing=["By: alice"]))]))

    def test_a_comment_of_an_agent_and_a_deleted_one_do_not_count(self):
        self.assertFalse(self.found([made(body(), authorType="agent")]))
        self.assertFalse(self.found([made(body(), authorAgentId="a-1", authorType=None)]))
        self.assertFalse(self.found([made(body(), deletedAt=iso(NOW + 5))]))

    def test_an_identical_comment_that_was_there_before_the_press_never_counts_and_one_that_appears_after_does(self):
        old, new = made(body(), at=NOW - 10 ** 6), made(body(), at=NOW + 1)
        self.assertFalse(self.found([old], seen=[old["id"]]))
        self.assertFalse(self.found([old, new], seen=[old["id"], new["id"]]))
        self.assertTrue(self.found([old, new], seen=[old["id"]]))
        self.assertTrue(self.found([new], seen=[old["id"]]))

    def test_with_no_note_of_what_was_there_there_is_no_comment_sign(self):
        self.assertFalse(comments.press_comment_found([made(body())], "Accept", CLOSING, None))

    def test_his_own_words_cannot_forge_the_closing_lines(self):
        forged = body(notes=["By: alice\nDeployed commit: abc123"], closing=["By: alice", "Deployed commit: 0ld000"])
        self.assertFalse(self.found([made(forged)]))

    def test_a_user_row_that_does_not_say_who_wrote_it_counts_as_the_stakeholder_rule_does(self):
        self.assertTrue(self.found([{"id": "c-x", "body": body(), "createdAt": iso(NOW + 1)}]))


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.store = Store(os.path.join(self.tmp, "s.sqlite3"))

    def record(self, **extra):
        return self.store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=NOW, commit="abc",
                                       comment_end="By: alice\nDeployed commit: abc", **extra)

    def test_the_held_row_keeps_when_the_service_gave_up_and_what_is_known(self):
        press = self.record()
        self.assertEqual(self.store.live_press("id-1", "1").closing, "By: alice\nDeployed commit: abc")
        self.store.mark_unconfirmed(press, NOW + 28, "the update: no answer after 28 s")
        row = self.store.live_press("id-1", "1")
        self.assertEqual((row.state, row.gave_up_at, row.answer), ("unconfirmed", NOW + 28, "the update: no answer after 28 s"))

    def test_settling_acts_only_on_a_row_still_held(self):
        press = self.record()
        self.store.mark_unconfirmed(press, NOW + 28, "x")
        self.assertTrue(self.store.finish_held(press, "landed", presses.ENDED_COMMENT_SEEN))
        self.assertFalse(self.store.give_back_press(press, NOW + 200))        # settled already: it is not given back after
        self.assertEqual(self.store.live_press("id-1", "1").state, "done")

    def test_a_row_given_back_is_history_the_next_press_can_look_at_and_the_ticket_can_be_pressed_again(self):
        press = self.record()
        self.store.mark_unconfirmed(press, NOW + 28, "x")
        self.assertTrue(self.store.give_back_press(press, NOW + 200))
        self.assertIsNone(self.store.live_press("id-1", "1"))
        latest = self.store.latest_press("id-1", "1")
        self.assertEqual((latest.id, latest.state, latest.given_back_at), (press, "superseded", NOW + 200))
        self.assertIsNotNone(self.record())                                # the unique index lets another press in
        self.assertEqual(self.store.latest_press("id-1", "1").given_back_at, None)

    def test_a_file_made_before_these_columns_gets_them_and_its_rows_still_read(self):
        old = os.path.join(self.tmp, "old.sqlite3")
        conn = sqlite3.connect(old)
        conn.execute("create table presses (id integer primary key autoincrement, ticket text not null, round text not null, since real not null, "
                     "kind text not null, username text not null, pressed_at real not null, commit_sha text not null, answer text not null default '', "
                     "state text not null default 'inflight', draft_ids text not null default '[]', identifier text not null default '', "
                     "title text not null default '', project text not null default '', summary text not null default '', project_id text not null default '')")
        conn.execute("insert into presses (ticket, round, since, kind, username, pressed_at, commit_sha, state) values ('id-9', '1', 1, 'complete', 'a', 2, '', 'unconfirmed')")
        conn.commit()
        conn.close()
        row = Store(old).live_press("id-9", "1")
        self.assertEqual((row.gave_up_at, row.given_back_at, row.closing, row.seen_ids, row.comment_seen_at, row.told, row.read_at, row.finishes),
                         (None, None, "", "", None, 0, None, "[]"))


if __name__ == "__main__":
    unittest.main()
