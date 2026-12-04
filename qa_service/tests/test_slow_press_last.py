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
