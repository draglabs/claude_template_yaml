"""W-H4, retry 2: what the reviewer and QA found after the second round. Fake board, fake clock; nothing sleeps."""
import json

import helpers
import test_notes_presses as n
from test_slow_press import KEYS, NEVER, Slow, count_pressed
from qa import comments, presses, settle
from qa.answer import Answer


class CommentWithNoIdTest(Slow):
    """R7: a comment row with no usable id is never the press's own, however alike."""

    def test_an_identical_comment_with_no_id_or_an_id_that_is_not_a_string_does_not_settle_the_press(self):
        for bad in ({}, {"id": 7}, {"id": None}, {"id": ""}):
            with self.subTest(bad=bad):
                self.setUp()
                self.page()
                self.save(note="carried")
                self.slow(NEVER, NEVER)
                self.press()
                body = self.writes()[0]["body"]
                self.board.comments_by_issue["id-1"].append(dict({"body": body, "createdAt": "2027-01-15T07:59:30Z", "authorType": "user"}, **bad))
                self.clock.forward(10)
                self.section_now()
                self.assertEqual(self.row().state, "unconfirmed")
                self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_the_rule_itself(self):
        body = "QA complete\n\nBy: alice\nDeployed commit: abc\n"
        closing = ["By: alice", "Deployed commit: abc"]
        self.assertTrue(comments.press_comment_found([{"id": "c1", "body": body}], "QA complete", closing, []))
        for row in ({"body": body}, {"id": 3, "body": body}, {"id": "", "body": body}):
            self.assertFalse(comments.press_comment_found([row], "QA complete", closing, []), row)


class LateCommentIsNotedTest(Slow):
    """R2: a press given back whose comment lands late, with the rest never following, is noted as seen on every path that finds
    it while the label is on, so Finish is offered ten minutes on."""

    def given_back_then_comment(self):
        self.page()
        self.save(note="carried")
        self.slow(160, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.clock.forward(19)                                       # 170 s after the update was sent: the comment is there

    def check_finish_offered(self):
        row = self.row()
        self.assertEqual(row.state, "done")
        self.assertIsNotNone(row.comment_seen_at)
        self.assertEqual(row.comment_seen_at, self.clock.now)
        self.clock.forward(1800)
        self.assertIn("Finish this press", n.section(self.page(), KEYS))

    def test_the_board_step(self):
        self.given_back_then_comment()
        self.page()
        self.fake.run_behind()
        self.check_finish_offered()

    def test_the_poll(self):
        self.given_back_then_comment()
        self.section_now(held=False)
        self.check_finish_offered()

    def test_notify_s_check(self):
        self.given_back_then_comment()
        self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.check_finish_offered()

    def test_the_next_press(self):
        self.given_back_then_comment()
        self.assertIn("did land after all", self.press().text)
        self.check_finish_offered()
