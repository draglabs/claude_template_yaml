"""Nothing he typed in a note box is dropped by any refusal, and a draft of his always has a place on the page."""
import html
import re

import test_view_page as tv
from qa.answer import Answer
from test_notes_presses import Case, OTHER, fresh, section
from test_pressed_page import PressedCase


def plain(text):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))


class EveryRefusalKeepsTheNoteTest(PressedCase):
    def test_a_press_on_a_pressed_ticket_that_has_left_the_list_keeps_the_note_and_shows_it_with_notify(self):
        carol = self.sign_in("carol")
        token = self.token(carol)                      # her tab is drawn before alice presses
        self.press()
        self.applied()
        self.refresh()                                  # and the ticket has left the list by the time she presses
        response = self.post("/press", client=carol, token=token, ticket="id-1", kind="complete", stay="0", note="carol's late word", inplace=True)
        self.assertIn("already been pressed", response.text)
        self.assertIn("carol&#39;s late word", response.text)
        self.assertEqual([d.body for d in self.drafts("carol")], ["carol's late word"])
        self.assertEqual([w["call"] for w in self.writes()], ["update_issue"])
        text = plain(section(self.page(carol), "t-ACM-1"))
        self.assertIn("carol's late word", text)
        self.assertIn("already pressed", text)
        self.assertIn("Notify the team (1)", text)

    def test_a_too_long_note_on_a_pressed_ticket_is_refused_in_its_sentence(self):
        self.press()
        self.applied()
        self.refresh()
        response = self.post("/press", ticket="id-1", kind="complete", stay="1", note="x" * 20000, inplace=True)
        self.assertIn("characters and the most is", response.text)

    def test_a_press_on_a_ticket_that_is_in_no_list_and_has_no_record_keeps_the_note(self):
        self.page()
        response = self.post("/press", ticket="id-77", kind="complete", stay="0", note="for a ticket I cannot see", inplace=True)
        self.assertIn("saved", response.text)
        self.assertEqual([(d.ticket, d.body) for d in self.drafts()], [("id-77", "for a ticket I cannot see")])
        self.assertEqual(self.writes(), [])

    def test_a_press_at_the_wrong_planning_stage_keeps_the_note(self):
        self.page()
        self.post("/press", ticket="id-20", kind="cut", stay="0", note="too early", inplace=True)
        self.assertEqual([d.body for d in self.drafts()], ["too early"])

    def test_a_notify_for_a_ticket_not_in_the_list_keeps_what_is_typed(self):
        self.page()
        self.post("/notify", ticket="id-77", round="1", note="typed for nowhere")
        self.assertEqual([(d.ticket, d.body) for d in self.drafts()], [("id-77", "typed for nowhere")])
        self.assertEqual(self.writes(), [])

    def test_a_press_with_a_label_or_agent_missing_keeps_the_note(self):
        self.page()
        self.board.agent_rows = []
        self.refresh()                      # the board no longer has the agent, and the kept ids are replaced
        self.post("/press", ticket="id-1", kind="complete", note="the board is behind", inplace=True)
        self.assertEqual([d.body for d in self.drafts()], ["the board is behind"])
        self.assertEqual(self.writes(), [])

    def test_a_press_that_cannot_get_the_lock_keeps_the_note(self):
        from qa.handlers import section as sec
        self.page()
        lock = sec._LOCKS.setdefault(("alpha", "id-1"), sec.threading.Lock())
        real, sec.LOCK_WAIT_S = sec.LOCK_WAIT_S, 0.01
        lock.acquire()
        try:
            self.post("/press", ticket="id-1", kind="complete", note="waiting for the lock", inplace=True)
        finally:
            lock.release()
            sec.LOCK_WAIT_S = real
        self.assertEqual([d.body for d in self.drafts()], ["waiting for the lock"])

    def test_a_press_from_a_stale_page_keeps_the_note(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        self.post("/press", ticket="id-1", kind="complete", stay="5", note="stale tab", inplace=True)
        self.assertEqual([d.body for d in self.drafts()], ["stale tab"])


class DraftsFollowTheTicketTest(PressedCase):
    def left_over(self):
        """A round-one draft with no press to go with: written after the round was pressed."""
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        self.post("/press", ticket="id-1", kind="complete", stay="0", note="a round one thought")
        self.applied()

    def test_when_the_ticket_is_waiting_again_in_a_later_round_the_draft_is_in_its_section_with_the_round_it_was_written_in(self):
        self.left_over()
        self.refresh()
        self.board.rows_by_label["label-2"].append(tv.row(1, (tv.L2,), updatedAt="2026-12-05T10:00:00Z"))
        text = self.refresh()
        words = plain(section(text, "t-ACM-1"))
        self.assertIn("Final accept", text)
        self.assertIn("a round one thought", words)
        self.assertIn("written in the First look", words)
        self.assertIn("Notify the team (1)", words)

    def test_it_is_sent_from_there_as_one_qa_notes_comment_on_that_ticket(self):
        self.left_over()
        self.board.rows_by_label["label-2"].append(tv.row(1, (tv.L2,), updatedAt="2026-12-05T10:00:00Z"))
        self.refresh()
        before = len(self.writes())
        self.post("/notify", ticket="id-1", round="2", draft_round="1")
        sent = self.writes()[before:]
        self.assertEqual([w["call"] for w in sent], ["add_comment"])
        self.assertTrue(sent[0]["body"].startswith("QA notes\n"))
        self.assertIn("a round one thought", sent[0]["body"])
        self.assertEqual(self.drafts(), [])

    def test_it_is_deleted_from_there(self):
        self.left_over()
        self.board.rows_by_label["label-2"].append(tv.row(1, (tv.L2,), updatedAt="2026-12-05T10:00:00Z"))
        self.refresh()
        draft = self.drafts()[0]
        self.post("/note", ticket="id-1", round="2", note_id=str(draft.id), do="delete")
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("a round one thought", self.page())

    def test_a_ticket_shown_nowhere_lists_its_drafts_near_the_new_ticket_box_with_its_link_notify_and_delete(self):
        self.left_over()
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="done")
        text = self.refresh()
        self.assertNotIn('id="acts-t-ACM-1"', text)
        block = plain(section(text, "orphans"))
        self.assertIn("Notes on tickets that are no longer waiting", block)
        self.assertIn("ACM-1", block)
        self.assertIn("a round one thought", block)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', section(text, "orphans"))
        self.assertLess(text.index("acts-new"), text.index("acts-orphans"))
        before = len(self.writes())
        self.post("/notify", ticket="id-1", round="1", draft_round="1")
        self.assertEqual([w["call"] for w in self.writes()[before:]], ["add_comment"])
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("Notes on tickets that are no longer waiting", self.page())

    def test_such_a_draft_can_be_deleted_from_the_block(self):
        self.left_over()
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="done")
        self.refresh()
        draft = self.drafts()[0]
        self.post("/note", ticket="id-1", round="1", note_id=str(draft.id), do="delete")
        self.assertEqual(self.drafts(), [])

    def test_a_draft_saved_for_a_ticket_not_in_any_list_has_the_block_too(self):
        self.page()
        self.post("/press", ticket="id-77", kind="complete", stay="0", note="orphan from the start", identifier="ACM-77")
        text = self.page()
        self.assertIn("orphan from the start", plain(section(text, "orphans")))
        self.assertIn("could not confirm", plain(section(text, "orphans")))         # the form's identifier is for display only, and not shown

    def test_nothing_is_drawn_when_he_has_no_such_drafts(self):
        self.assertNotIn("Notes on tickets that are no longer waiting", self.page())
