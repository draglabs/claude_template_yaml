"""A press that went with a note says so in its result sentence, decided from what was sent in that press (the drafts the board
write carried), never from the form field alone. Through the WSGI app against the fake board; every value is made up."""
import html
import re

import helpers

from test_notes_presses import Case, user_comment

NOTE = "zz-typed-and-never-saved"


def said(response):
    found = re.search(r'<p class="qa-result"[^>]*>(.*?)</p>', response.text, re.S)
    assert found, response.text[:300]
    return html.unescape(re.sub(r"\s+", " ", found.group(1)))


class PressNoteWordsTest(Case):
    KINDS = [("QA complete", "id-1", "complete", "1"), ("Accept", "id-2", "accept", "2"),
             ("Write the ticket", "id-20", "write", "planning")]

    def go(self, ticket, kind, round_, note="", **kw):
        fields = {"ticket": ticket, "kind": kind, "inplace": True}
        if note:
            fields["note"] = note
        return self.post("/press", **fields, **kw)

    def test_every_press_that_carried_the_typed_note_says_it_went_with_the_note_and_the_board_got_it(self):
        for label, ticket, kind, round_ in self.KINDS:
            with self.subTest(label):
                self.setUp()
                self.page()
                sentence = said(self.go(ticket, kind, round_, NOTE))
                self.assertIn("Sent, with your note.", sentence)
                self.assertIn(NOTE, self.writes()[-1]["body"])                    # what was said is what rode in the write

    def test_cut_the_ticket_says_it_too(self):
        self.board.comments_by_issue["id-20"].append(user_comment("Write the ticket", "2026-12-01T13:00:00Z"))
        self.page()
        self.fake.run_behind()
        sentence = said(self.go("id-20", "cut", "planning", NOTE))
        self.assertIn("Sent, with your note.", sentence)
        self.assertIn(NOTE, self.writes()[-1]["body"])

    def test_with_the_box_empty_the_sentence_reads_as_it_did_and_says_nothing_of_a_note(self):
        for label, ticket, kind, round_ in self.KINDS:
            with self.subTest(label):
                self.setUp()
                self.page()
                sentence = said(self.go(ticket, kind, round_))
                self.assertNotIn("note", sentence.lower())
                self.assertIn("posted on", sentence)

    def test_a_saved_draft_and_a_typed_note_are_counted_together(self):
        self.page()
        self.save(ticket="id-1", note="saved first")
        sentence = said(self.go("id-1", "complete", "1", NOTE))
        self.assertIn("Sent, with your 2 notes.", sentence)

    def test_notify_the_team_says_how_many_notes_it_sent(self):
        self.page()
        sentence = said(self.post("/notify", ticket="id-1", round="1", note=NOTE, inplace=True))
        self.assertIn("Sent 1 note on ACM-1 as one comment.", sentence)
        self.assertIn(NOTE, self.writes()[-1]["body"])

    def test_a_press_the_board_refused_does_not_say_a_note_was_sent(self):
        self.page()
        self.board.problems["update_issue"] = "the board refused it"
        sentence = said(self.go("id-1", "complete", "1", NOTE))
        self.assertNotIn("Sent, with your note", sentence)
        self.assertIn("Your notes are safe here", sentence)

    def test_a_press_with_no_answer_that_is_not_known_to_have_landed_does_not_claim_the_note_was_sent(self):
        self.page()
        self.board.write_lost.add("update_issue")
        sentence = said(self.go("id-1", "complete", "1", NOTE))
        self.assertNotIn("Sent, with your note", sentence)
        self.assertIn("has not landed yet", sentence)

    def test_a_press_whose_answer_was_lost_but_which_landed_says_the_note_went_with_it(self):
        self.page()
        self.board.answer_lost.add("update_issue")
        landed = lambda call: self.board.issues.update({"id-1": dict(self.board.issues["id-1"], labels=[])}) if call == "update_issue" else None   # noqa: E731
        self.board.on_write = landed
        helpers.comment_lands(self.board)                  # the board did it: its comment is on the ticket (W-H15)
        sentence = said(self.go("id-1", "complete", "1", NOTE))
        self.assertIn("it landed", sentence)
        self.assertIn("Sent, with your note.", sentence)
