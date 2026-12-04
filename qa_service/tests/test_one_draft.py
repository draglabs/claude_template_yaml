"""W-H7 fix 3 (QA 7b): the same text saved again for the same ticket and round by the same person is one draft, whatever sends it
(a second press of Save, a plain post without script, a forged or repeated post), for a waiting ticket and for one that has left.
Through the WSGI app against the fake board. Every value is made up; nothing opens a connection."""
import re

import test_notes_presses as n
from qa import fresh


class OneDraftTest(n.Case):
    def setUp(self):
        super().setUp()
        self.page()
        self.fake.run_behind()

    def bodies(self):
        return sorted(d.body for d in self.drafts())

    def test_save_twice_on_a_waiting_ticket_keeps_one_draft_and_says_the_second_saved_nothing_new(self):
        first = self.save(note="the same words", inplace=True)
        second = self.save(note="the same words", inplace=True)
        self.assertEqual(self.bodies(), ["the same words"])
        self.assertIn("Note saved", first.text)
        self.assertIn("already saved as a draft", second.text)
        self.assertIn("Notify the team (1)", second.text)

    def test_a_plain_post_twice_keeps_one_draft_and_lands_on_the_section(self):
        for _ in range(2):
            response = self.save(note="no script here")
            self.assertEqual(response.status, 303)
            self.assertTrue(response.header("Location").endswith("#acts-t-ACM-1"))
        self.assertEqual(self.bodies(), ["no script here"])

    def test_other_words_are_another_draft_and_another_person_has_their_own(self):
        self.save(note="one")
        self.save(note="two")
        carol = self.sign_in("carol")
        self.post("/note", client=carol, ticket="id-1", round="1", note="one", do="save")
        self.assertEqual(self.bodies(), ["one", "two"])
        self.assertEqual([d.body for d in self.drafts("carol")], ["one"])

    def test_save_twice_from_the_section_of_a_ticket_that_left_keeps_one_draft(self):
        self.board.rows_by_label["label-2"] = []          # ACM-2 left the board
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        for _ in range(2):
            self.post("/note", ticket="id-2", round="2", note="typed as it left", do="save", identifier="ACM-2", inplace=True)
        self.assertEqual(self.bodies(), ["typed as it left"])
        self.assertIn("Notify the team (1)", n.section(self.page(path="/?tab=planning"), "orphans"))

    def test_a_held_note_of_the_same_words_does_not_stop_a_new_one(self):
        store = self.registry_store()
        store.save_draft("alice", "id-1", "1", "sent maybe", self.clock.now)
        store.claim_drafts("alice", "id-1", "1", "tok")
        store.hold_claim("tok")
        self.save(note="sent maybe")
        self.assertEqual(sorted((d.body, d.held) for d in self.drafts()), [("sent maybe", False), ("sent maybe", True)])


class SavedElsewhereMarkTest(n.Case):
    """With the switch on, the answer to a save from a ticket that left marks its sentence as a draft saved, so the page can say it in
    the section it came from; a refusal is not so marked."""

    def test_the_mark_is_on_with_the_switch_and_only_for_a_saved_draft(self):
        self.page()
        self.fake.run_behind()
        self.registry_store().set_switch(fresh.SWITCH, True)
        self.board.rows_by_label["label-2"] = []
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        saved = self.post("/note", ticket="id-2", round="2", note="kept", do="save", identifier="ACM-2", inplace=True)
        self.assertRegex(saved.text, r'<p class="qa-result"[^>]* data-qa-draft-saved')
        nothing = self.post("/note", ticket="id-77", round="2", note="", do="save", inplace=True)
        self.assertNotIn("data-qa-draft-saved", nothing.text)
        self.registry_store().set_switch(fresh.SWITCH, False)
        off = self.post("/note", ticket="id-2", round="2", note="kept again", do="save", identifier="ACM-2", inplace=True)
        self.assertNotIn("data-qa-draft-saved", off.text)
