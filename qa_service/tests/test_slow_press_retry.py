"""W-H4, second round: the comment sign by ids, wiring no test guarded, and what the reviewer and QA found when they lived through
the timelines. Fake board, fake clock."""
import json
import re

import helpers
import test_notes_presses as n
from test_slow_press import KEYS, NEVER, Slow, count_pressed
from qa import presses, settle
from qa.answer import Answer


class IdRuleTest(Slow):
    def test_an_older_comment_of_the_same_kind_is_never_the_new_press_s_even_forty_seconds_later(self):
        self.page()
        self.save(note="second press's note")
        self.press()                                                       # press 1 lands at once (the plain fake)
        first = self.writes()[0]["body"]
        self.board.comments_by_issue["id-1"].append({"id": "old-1", "body": first, "createdAt": "2027-01-15T07:59:30Z", "authorType": "user"})
        later = "2027-01-15T08:00:10Z"                                      # the ticket is blocked in the round again
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        self.board.rows_by_label["label-1"] = [dict(n.tv.row(1, (n.L1,)), blockedTransitionAt=later, updatedAt=later)]
        self.clock.forward(40)
        self.page()
        self.fake.run_behind()
        self.slow(NEVER, NEVER)
        self.save(note="kept for press 2")
        self.press()                                                       # press 2 never lands
        self.assertEqual(self.row().state, "unconfirmed")
        self.clock.now = self.row().gave_up_at + 125
        self.section_now()
        self.assertEqual(self.row().state, "superseded")                   # given back: press 1's comment did not count for it
        self.assertEqual([d.body for d in self.drafts()], ["kept for press 2"])

    def test_with_the_comments_unreadable_when_the_press_began_only_the_label_can_settle_it(self):
        self.page()
        real = self.board.comments
        self.board.comments = lambda *a, **k: Answer(problem="reading the comments on a ticket could not be done", cause="no answer after 5 s")
        self.slow(5, NEVER)
        self.press()
        self.board.comments = real
        self.assertEqual(self.row().seen_ids, "")
        self.assertEqual(self.row().state, "unconfirmed")                  # the comment is there, but there is no way to tell it from an old one
        self.clock.now = self.row().gave_up_at + 125
        self.section_now()
        self.assertEqual(self.row().state, "superseded")


class WiringTest(Slow):
    def test_the_comment_the_press_s_own_re_read_finds_settles_it_there_and_then(self):
        self.page()
        self.slow(5, NEVER)                                                # the comment is written at 5 s, the rest never
        response = self.press()
        self.assertEqual(self.row().state, "done")
        self.assertIn("its comment is on the ticket", response.text)
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_press_in_flight_now_is_left_alone_and_one_a_crash_left_is_settled(self):
        self.page()
        store = self.registry_store()
        pid = store.record_press(ticket="id-1", round="1", since=n.tv_since(1), kind="complete", username="alice", now=self.clock.now - 40, commit="")
        self.board.calls.clear()
        self.section_now()
        self.assertEqual([c for c in self.board.calls if c[0] in ("issue", "comments")], [])
        self.assertEqual(self.row().state, "inflight")
        self.clock.forward(10)                                             # 50 s old: more than the press and its reads can take
        self.section_now()
        self.assertGreaterEqual(self.board.count("issue"), 1)

    def test_the_sentence_of_how_it_ended_is_given_once_to_the_page_that_was_showing_the_hold_and_never_to_one_that_was_not(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)                    # the label is gone
        self.clock.forward(10)
        self.assertNotIn("posted on", self.section_now(held=False))
        self.assertEqual(self.row().state, "done")
        first = self.section_now(held=True)
        self.assertIn("Sent, with your note.", first)
        self.assertNotIn("posted on", self.section_now(held=True))        # not on every ask

    def test_the_sentence_is_not_given_to_another_presser(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)
        self.clock.forward(10)
        carol = self.sign_in("carol")
        text = carol.get("/section?key=%s&held=1" % KEYS, n.HOST).text
        self.assertNotIn("Sent, with your note", text)
        self.assertIn("Sent, with your note.", self.section_now(held=True))     # still there for the presser

    def test_the_polls_of_one_held_press_make_one_board_read_in_five_seconds_whoever_asks(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(6)
        self.board.calls.clear()
        for _ in range(50):
            self.section_now()
        self.assertEqual(self.board.count("issue"), 1)
        self.clock.forward(6)
        self.section_now()
        self.assertEqual(self.board.count("issue"), 2)
