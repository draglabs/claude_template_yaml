"""W-J9 (W-J8's security review): Notify the team and Send to team check that there is something to send before the read that
confirms the ticket. With nothing to send no board call is made, and the same sentence as before is said."""
import html
import re

import test_archive as ta
import test_slow_press as sp
from qa import archive
from qa.handlers import notes
from test_pressed_page import PressedCase


def plain(text):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))


class ArchiveNothingTest(ta.Case):
    def setUp(self):
        super().setUp()
        self.opened()
        self.board.calls.clear()

    def test_send_to_team_with_nothing_typed_and_no_draft_reads_nothing_and_says_nothing_was_posted(self):
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, note="", tab="p-p1", sub="archive", inplace=True)
        self.assertIn(notes.NOTHING_TO_SEND, plain(answer.text))
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.board.writes, [])

    def test_send_to_team_with_a_note_typed_still_reads_the_ticket_first_and_sends_it(self):
        self.post("/notify", ticket="id-125", round=archive.ROUND, note="please look", tab="p-p1", sub="archive", inplace=True)
        self.assertEqual([name for name, _ in self.board.calls][:2], ["issue", "add_comment"])

    def test_a_resend_with_no_held_note_reads_nothing(self):
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, resend="yes", tab="p-p1", sub="archive", inplace=True)
        self.assertIn(notes.NOTHING_TO_SEND, plain(answer.text))
        self.assertEqual(self.board.calls, [])

    def test_a_note_too_long_is_still_said_as_before(self):
        long = "x" * 9000
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, note=long, tab="p-p1", sub="archive", inplace=True)
        self.assertIn("the most is", plain(answer.text))


class OrphanNothingTest(PressedCase):
    def test_notify_on_a_ticket_that_left_with_only_held_notes_reads_nothing_and_says_nothing_was_posted(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30", "companyId": "acme", "title": "Gone from the lists"}
        self.page()
        self.post("/press", ticket="id-30", round="1", kind="complete", stay="0", note="one note", identifier="ACM-30", inplace=True)
        self.board.answer_lost["add_comment"] = "comment"
        self.post("/notify", ticket="id-30", round="1", inplace=True)            # not known whether it went: held, not sent again
        self.board.answer_lost.clear()
        self.assertTrue(self.drafts() and all(one.held for one in self.drafts()))
        self.board.calls.clear()
        again = self.post("/notify", ticket="id-30", round="1", inplace=True)    # a post made by hand: nothing it may send
        self.assertIn(notes.NOTHING_TO_SEND, plain(again.text))
        self.assertEqual(self.board.calls, [])

    def test_with_a_draft_to_send_the_ticket_is_still_read_first(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30", "companyId": "acme", "title": "Gone from the lists"}
        self.page()
        self.post("/press", ticket="id-30", round="1", kind="complete", stay="0", note="one note", identifier="ACM-30", inplace=True)
        self.board.calls.clear()
        self.post("/notify", ticket="id-30", round="1", inplace=True)
        self.assertEqual([name for name, _ in self.board.calls][:2], ["issue", "add_comment"])


class HeldNothingTest(sp.Slow):
    def test_notify_with_no_draft_on_a_ticket_whose_press_is_held_says_the_press_holds_it_and_reads_nothing(self):
        self.page()
        self.fake.run_behind()
        self.slow(sp.NEVER, sp.NEVER)
        self.press()
        self.assertEqual(self.row().state, "unconfirmed")
        self.fake.run_behind()
        self.board.calls.clear()
        answer = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertIn(notes.HELD_PRESS, plain(answer.text))
        self.assertEqual(self.board.calls, [])
