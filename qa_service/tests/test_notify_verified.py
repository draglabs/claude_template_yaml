"""The service never writes to a ticket it has not itself read from this project's board and found to be this project's."""
import html
import re

import test_view_page as tv
from qa import presses
from test_notes_presses import section
from test_pressed_page import PressedCase


def plain(text):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))


class UnlistedNotifyTest(PressedCase):
    def keep(self, ticket, note="a note for a ticket nobody shows", identifier="ACM-999"):
        self.page()
        return self.post("/press", ticket=ticket, kind="complete", stay="0", note=note, identifier=identifier, inplace=True)

    def calls(self):
        return [name for name, _ in self.board.calls]

    def test_a_made_up_id_is_not_written_to_and_the_draft_is_kept(self):
        self.keep("id-77")
        self.board.calls.clear()
        response = self.post("/notify", ticket="id-77", round="1", inplace=True)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.calls(), ["issue"])
        self.assertIn("Nothing was sent", response.text)
        self.assertEqual([d.ticket for d in self.drafts()], ["id-77"])

    def test_a_row_with_another_prefix_is_refused_with_no_write(self):
        self.board.issues["id-66"] = {"id": "id-66", "identifier": "OTH-5", "title": "Not ours"}
        self.keep("id-66", identifier="ACM-5")
        self.post("/notify", ticket="id-66", round="1", inplace=True)
        self.assertEqual(self.writes(), [])
        self.assertEqual(len(self.drafts()), 1)

    def test_a_row_of_another_company_is_refused_with_no_write(self):
        self.board.issues["id-65"] = {"id": "id-65", "identifier": "ACM-65", "companyId": "someone-else"}
        self.keep("id-65", identifier="ACM-65")
        self.post("/notify", ticket="id-65", round="1", inplace=True)
        self.assertEqual(self.writes(), [])

    def test_a_real_ticket_of_this_project_that_left_the_lists_gets_one_qa_notes_comment_named_by_the_boards_identifier(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30", "companyId": "acme", "title": "Gone from the lists"}
        self.keep("id-30", identifier="ACM-111")                      # the form's identifier is for display only
        self.board.calls.clear()
        response = self.post("/notify", ticket="id-30", round="1", inplace=True)
        self.assertEqual(self.calls()[:2], ["issue", "add_comment"])      # the fresh read first, the comment second
        self.assertEqual([w["call"] for w in self.writes()], ["add_comment"])
        self.assertTrue(self.writes()[0]["body"].startswith("QA notes\n"))
        self.assertEqual(self.writes()[0]["ticket"], "id-30")
        text = plain(response.text)
        self.assertIn("on ACM-30 as one comment", text)
        self.assertNotIn("ACM-111", text)
        self.assertEqual(self.drafts(), [])

    def test_the_boards_identifier_is_what_a_draft_that_is_not_sent_is_shown_under(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30"}
        self.keep("id-30", identifier="ACM-111")
        self.board.answer_lost["add_comment"] = "comment"
        self.post("/notify", ticket="id-30", round="1", inplace=True)
        self.assertEqual(self.drafts()[0].identifier, "ACM-30")

    def test_an_unconfirmed_ticket_is_listed_as_one_this_page_could_not_confirm_with_no_link_and_delete_and_notify(self):
        self.keep("id-77")
        block = section(self.page(), "orphans")
        words = plain(block)
        self.assertIn("a ticket this page could not confirm", words.lower())
        self.assertIn("Notify the team (1)", words)
        self.assertIn("Delete this note", words)
        self.assertNotIn("ACM-999", words)
        self.assertNotIn("issues/ACM-999", block)

    def test_an_unconfirmed_ticket_shows_no_internal_id(self):
        # QA (W-H7 fix 1): "A ticket this page could not confirm (id-2)" showed the board's internal id.
        self.keep("id-77")
        words = plain(section(self.page(), "orphans"))
        self.assertIn("A ticket this page could not confirm", words)
        self.assertNotIn("id-77", words)

    def test_an_unconfirmed_draft_of_a_ticket_this_service_pressed_is_shown_by_the_identifier_the_press_kept(self):
        # The page has the identifier from its own press record (read from the board when it was pressed): that, with its link.
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        self.applied()
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="done")
        self.refresh()
        self.registry_store().save_draft("alice", "id-1", "1", "written after it left", self.clock.now, "ACM-999", False)
        block = section(self.refresh(), "orphans")
        words = plain(block)
        self.assertIn("written after it left", words)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', block)
        self.assertNotIn("ACM-999", words)
        self.assertNotIn("id-1", words)

    def test_a_ticket_that_was_in_a_list_is_shown_by_its_identifier_and_link(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        self.post("/press", ticket="id-1", kind="complete", stay="0", note="late")
        self.applied()
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="done")
        block = section(self.refresh(), "orphans")
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', block)

    def test_a_non_presser_is_refused_and_nothing_is_called(self):
        self.keep("id-77")
        bob = self.sign_in("bob")
        self.board.calls.clear()
        self.assertEqual(self.post("/notify", client=bob, ticket="id-77", round="1").status, 403)
        self.assertEqual(self.board.calls, [])

    def test_the_number_of_unconfirmed_drafts_is_bounded_and_the_refusal_says_so_without_dropping_anything(self):
        from qa.handlers import section as sec
        self.page()
        for n in range(sec.MAX_UNVERIFIED_DRAFTS):
            self.post("/press", ticket="id-x%d" % n, kind="complete", stay="0", note="n%d" % n)
        self.assertEqual(len(self.drafts()), sec.MAX_UNVERIFIED_DRAFTS)
        response = self.post("/press", ticket="id-over", kind="complete", stay="0", note="one too many", inplace=True)
        self.assertIn("could not confirm", response.text)
        self.assertIn("not saved", response.text)
        self.assertEqual(len(self.drafts()), sec.MAX_UNVERIFIED_DRAFTS)
        self.assertIn("still in the box", response.text)


class HiddenIdentifierTest(PressedCase):
    def test_the_note_form_carries_the_identifier_for_display_and_the_sentence_never_reads_on_nothing(self):
        text = section(self.page(), "t-ACM-1")
        self.assertIn('name="identifier" value="ACM-1"', text)

    def test_with_no_identifier_the_sentence_says_that_ticket(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30"}
        self.page()
        self.post("/press", ticket="id-30", kind="complete", stay="0", note="x")
        self.post("/notify", ticket="id-30", round="1", inplace=True)
        self.assertNotIn("note on  as", self.page())


class HeldOfAnotherRoundTest(PressedCase):
    def test_a_hand_made_resend_of_held_drafts_of_another_round_is_refused_and_delete_still_works(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        self.post("/press", ticket="id-1", kind="complete", stay="0", note="held round one")
        self.applied()
        store = self.registry_store()
        store.claim_drafts("alice", "id-1", "1", "tok")
        store.hold_claim("tok")
        self.board.rows_by_label["label-2"].append(tv.row(1, (tv.L2,), updatedAt="2026-12-05T10:00:00Z"))
        self.refresh()
        before = len(self.writes())
        response = self.post("/notify", ticket="id-1", round="2", draft_round="1", resend="yes", inplace=True)
        self.assertEqual(len(self.writes()), before)
        self.assertIn("can only be deleted", response.text)
        self.assertEqual(len(self.drafts()), 1)
        self.post("/note", ticket="id-1", round="2", note_id=str(self.drafts()[0].id), do="delete")
        self.assertEqual(self.drafts(), [])
