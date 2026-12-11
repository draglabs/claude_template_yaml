import os
import sqlite3
import stat
import unittest

import helpers
from qa import presses, signin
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

    def test_a_press_keeps_the_board_project_id_and_a_file_made_before_it_was_kept_gets_the_column_with_an_empty_value(self):
        self.store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=2.0, commit="",
                                identifier="ACM-1", title="T", project="App", summary="S", project_id="p1")
        self.assertEqual(self.store.live_press("id-1", "1").project_id, "p1")
        old = os.path.join(self.data, "old.sqlite3")
        conn = sqlite3.connect(old)
        conn.execute("create table presses (id integer primary key autoincrement, ticket text not null, round text not null, since real not null, "
                     "kind text not null, username text not null, pressed_at real not null, commit_sha text not null, answer text not null default '', "
                     "state text not null default 'inflight', draft_ids text not null default '[]')")
        conn.execute("insert into presses (ticket, round, since, kind, username, pressed_at, commit_sha, state) values ('id-9', '1', 1, 'complete', 'a', 2, '', 'done')")
        conn.commit()
        conn.close()
        self.assertEqual(Store(old).live_press("id-9", "1").project_id, "")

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

class DraftsTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "alpha.sqlite3"))

    def test_a_draft_belongs_to_the_user_ticket_and_round_it_was_written_for(self):
        mine = self.store.save_draft("alice", "t1", "1", "my note", 10.0)
        self.store.save_draft("bob", "t1", "1", "his note", 11.0)
        self.store.save_draft("alice", "t1", "2", "other round", 12.0)
        self.store.save_draft("alice", "t2", "1", "other ticket", 13.0)
        self.assertEqual([d.body for d in self.store.drafts_for("alice", "t1", "1")], ["my note"])
        self.assertEqual([d.body for d in self.store.drafts_for("bob", "t1", "1")], ["his note"])
        self.assertEqual(len(self.store.drafts_of("alice")), 3)
        self.assertEqual(self.store.drafts_of("alice")[0].id, mine)

    def test_drafts_come_oldest_first(self):
        self.store.save_draft("alice", "t1", "1", "second", 20.0)
        self.store.save_draft("alice", "t1", "1", "first", 10.0)
        self.assertEqual([d.body for d in self.store.drafts_for("alice", "t1", "1")], ["first", "second"])

    def test_only_the_owner_edits_or_deletes_a_draft(self):
        draft = self.store.save_draft("alice", "t1", "1", "mine", 10.0)
        self.assertFalse(self.store.update_draft("bob", draft, "changed"))
        self.assertFalse(self.store.delete_draft("bob", draft))
        self.assertEqual(self.store.drafts_for("alice", "t1", "1")[0].body, "mine")
        self.assertTrue(self.store.update_draft("alice", draft, "changed"))
        self.assertEqual(self.store.drafts_for("alice", "t1", "1")[0].body, "changed")
        self.assertTrue(self.store.delete_draft("alice", draft))
        self.assertEqual(self.store.drafts_for("alice", "t1", "1"), [])

    def test_exactly_the_drafts_named_are_removed_and_only_the_users(self):
        a = self.store.save_draft("alice", "t1", "1", "a", 10.0)
        b = self.store.save_draft("alice", "t1", "1", "b", 11.0)
        c = self.store.save_draft("bob", "t1", "1", "c", 12.0)
        self.assertEqual(self.store.delete_drafts("alice", [a, c]), 1)
        self.assertEqual([d.id for d in self.store.drafts_for("alice", "t1", "1")], [b])
        self.assertEqual(len(self.store.drafts_for("bob", "t1", "1")), 1)


class ClaimsTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "alpha.sqlite3"))
        for body in ("one", "two"):
            self.store.save_draft("alice", "t1", "1", body, 10.0)
        self.store.save_draft("alice", "t2", "1", "other ticket", 11.0)
        self.store.save_draft("bob", "t1", "1", "his", 12.0)

    def test_a_second_claim_finds_nothing_so_nothing_is_sent_twice(self):
        first = self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.assertEqual([d.body for d in first], ["one", "two"])
        self.assertEqual(self.store.claim_drafts("alice", "t1", "1", "token-b"), [])

    def test_only_the_users_own_drafts_of_that_section_are_claimed(self):
        self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.assertEqual([d.body for d in self.store.drafts_for("bob", "t1", "1")], ["his"])
        self.assertEqual([d.body for d in self.store.drafts_for("alice", "t2", "1")], ["other ticket"])

    def test_a_claimed_draft_is_not_shown_and_comes_back_when_released(self):
        self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.assertEqual(self.store.drafts_for("alice", "t1", "1"), [])
        self.store.release_claim("token-a")
        self.assertEqual([d.body for d in self.store.drafts_for("alice", "t1", "1")], ["one", "two"])
        self.assertEqual(len(self.store.claim_drafts("alice", "t1", "1", "token-c")), 2)

    def test_what_was_sent_is_deleted_by_its_claim_and_nothing_else(self):
        self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.assertEqual(self.store.delete_claimed("token-a"), 2)
        self.assertEqual(self.store.drafts_for("alice", "t1", "1"), [])
        self.assertEqual(len(self.store.drafts_for("alice", "t2", "1")), 1)
        self.assertEqual(len(self.store.drafts_for("bob", "t1", "1")), 1)

    def test_a_draft_that_may_have_been_sent_is_held_back_until_he_chooses(self):
        self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.store.hold_claim("token-a")
        held = self.store.drafts_for("alice", "t1", "1")
        self.assertEqual([(d.body, d.held) for d in held], [("one", True), ("two", True)])
        self.assertEqual(self.store.claim_drafts("alice", "t1", "1", "token-b"), [])          # never resent blindly
        again = self.store.claim_drafts("alice", "t1", "1", "token-c", include_held=True)       # his explicit choice
        self.assertEqual(len(again), 2)
        self.assertEqual(self.store.discard_held("alice", "t2", "1"), 0)
        self.store.release_claim("token-c")
        self.assertEqual(self.store.discard_held("alice", "t1", "1"), 0)         # released drafts are no longer held

    def test_he_can_discard_the_drafts_that_may_have_been_sent_and_only_those(self):
        self.store.claim_drafts("alice", "t1", "1", "token-a")
        self.store.hold_claim("token-a")
        self.store.save_draft("alice", "t1", "1", "fresh", 20.0)
        self.assertEqual(self.store.discard_held("alice", "t1", "1"), 2)
        self.assertEqual([d.body for d in self.store.drafts_for("alice", "t1", "1")], ["fresh"])


class PostedTest(helpers.Workspace):
    def test_what_was_posted_is_kept_so_it_can_be_shown_at_once_and_old_ones_go(self):
        store = Store(os.path.join(self.data, "alpha.sqlite3"))
        store.add_posted("t1", "1", "words", 100.0)
        self.assertEqual([(p.ticket, p.round, p.text, p.at) for p in store.posted_all()], [("t1", "1", "words", 100.0)])
        store.add_posted("t2", "1", "later", 100.0 + 2 * 86400)
        self.assertEqual([p.text for p in store.posted_all()], ["later"])


class PressRecordTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "alpha.sqlite3"))

    def record(self, since=5.0, **changes):
        fields = dict(ticket="t1", round="1", since=since, kind="complete", username="alice", now=100.0, commit="abc", draft_ids=[1, 2])
        fields.update(changes)
        return self.store.record_press(**fields)

    def test_one_live_press_per_ticket_and_round_whatever_the_stay_says(self):
        self.assertIsNotNone(self.record())
        self.assertIsNone(self.record(username="bob"))
        self.assertIsNone(self.record(since=9.0))                       # the time a ticket began waiting can move inside a round
        self.assertIsNotNone(self.record(round="2"))
        self.assertIsNotNone(self.record(ticket="t2"))

    def test_a_press_is_in_flight_until_the_board_answers_and_then_it_stands(self):
        first = self.record()
        self.assertEqual(self.store.live_press("t1", "1").state, "inflight")
        self.store.finish_press(first, '{"ok": 1}', presses.ENDED_LANDED)
        found = self.store.live_press("t1", "1")
        self.assertEqual((found.state, found.username, found.pressed_at, found.commit, found.kind, found.answer, found.since),
                         ("done", "alice", 100.0, "abc", "complete", '{"ok": 1}', 5.0))
        self.assertEqual(found.draft_ids, [1, 2])

    def test_a_press_taken_back_can_be_made_again(self):
        first = self.record()
        self.store.take_back_press(first)
        self.assertIsNone(self.store.live_press("t1", "1"))
        self.assertIsNotNone(self.record())

    def test_a_standing_press_that_is_superseded_lets_the_ticket_be_pressed_again_and_is_still_counted(self):
        first = self.record()
        self.store.finish_press(first, "a", presses.ENDED_LANDED)
        self.assertEqual(self.store.stay_count("t1", "1"), 1)
        self.store.supersede_press(first)
        self.assertIsNone(self.store.live_press("t1", "1"))
        second = self.record(since=9.0)
        self.assertIsNotNone(second)
        self.assertEqual(self.store.live_press("t1", "1").since, 9.0)
        self.assertEqual(self.store.stay_count("t1", "1"), 1)        # the new one is still in flight
        self.store.finish_press(second, "b", presses.ENDED_LANDED)
        self.assertEqual(self.store.stay_count("t1", "1"), 2)

    def test_a_press_whose_answer_was_lost_is_kept_unconfirmed_and_counts(self):
        first = self.record()
        self.store.mark_unconfirmed(first)
        self.assertEqual(self.store.live_press("t1", "1").state, "unconfirmed")
        self.assertEqual(self.store.stay_count("t1", "1"), 1)

    def test_a_press_with_no_known_commit_is_recorded_with_an_empty_one(self):
        self.record(commit="")
        self.assertEqual(self.store.live_press("t1", "1").commit, "")

    def test_two_presses_at_once_for_a_ticket_leave_one_record(self):
        import threading
        results = []
        gate = threading.Barrier(8)

        def go(n):
            gate.wait()
            results.append(self.record(since=float(n)))
        threads = [threading.Thread(target=go, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len([r for r in results if r is not None]), 1)


class ResultsTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.data, "alpha.sqlite3"))

    def test_a_result_is_shown_once_to_the_session_it_was_for(self):
        self.store.put_result("session-a", "acts-1", "Done.", 100.0)
        self.assertEqual(self.store.take_results("session-b", 101.0), {})
        self.assertEqual(self.store.take_results("session-a", 101.0), {"acts-1": "Done."})
        self.assertEqual(self.store.take_results("session-a", 102.0), {})

    def test_a_result_nobody_came_back_for_goes_away(self):
        self.store.put_result("session-a", "acts-1", "Done.", 100.0)
        self.assertEqual(self.store.take_results("session-a", 100.0 + 3600), {})


if __name__ == "__main__":
    unittest.main()
