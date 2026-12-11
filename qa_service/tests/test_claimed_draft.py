"""W-J11 (W-J9's security pass): Delete this draft and Save the change on a draft another request has claimed and is sending (Notify the
team, or a press, from a second tab). The claim is held open by the board: while its write is on its way, the second request is made,
in-process, and its answer kept. Every value is made up; nothing opens a connection and nothing sleeps."""
import test_notes_presses as n
from qa.answer import Answer
from qa.handlers import notes


class ClaimedCase(n.Case):
    def setUp(self):
        super().setUp()
        self.page()
        self.save(note="the words being sent")
        self.draft = self.drafts()[0]
        self.said = []

    def during(self, method, do, answer=None, **fields):
        """While the board's `method` is on its way, the same person's second tab posts `do` on the draft; then the board answers as it
        would have, or `answer`."""
        real = getattr(self.board, method)

        def slow(*args, **kwargs):
            second = self.post("/note", ticket="id-1", round="1", do=do, note_id=str(self.draft.id), inplace=True, **fields)
            self.said.append(second.text)
            if answer is not None:
                self.board.calls.append((method, args[:1]))
                return answer
            return real(*args, **kwargs)
        setattr(self.board, method, slow)

    def notify(self):
        return self.post("/notify", ticket="id-1", round="1", inplace=True).text


class DeleteTest(ClaimedCase):
    def test_delete_while_notify_sends_it_is_refused_with_a_true_sentence_and_the_note_goes(self):
        self.during("add_comment", "delete")
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertIn(notes.SENDING_NOT_DELETED, self.said[0])
        self.assertNotIn("Draft deleted", self.said[0])
        self.assertEqual(self.drafts(), [])                       # sent: gone, as today
        self.assertIn("the words being sent", self.board.writes[-1]["body"])

    def test_refused_the_draft_is_back_and_can_be_deleted(self):
        self.during("add_comment", "delete", answer=Answer(problem="adding the comment could not be done: the board answered HTTP 422: locked",
                                                         status=422))
        self.assertIn("Nothing was sent", self.notify())
        self.assertIn(notes.SENDING_NOT_DELETED, self.said[0])
        self.assertEqual([one.id for one in self.drafts()], [self.draft.id])
        self.assertIn("Draft deleted. Nothing had gone to the team.",
                      self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(self.draft.id), inplace=True).text)
        self.assertEqual(self.drafts(), [])

    def test_may_have_been_sent_it_is_kept_as_such(self):
        self.board.answer_lost["add_comment"] = "comment"
        self.during("add_comment", "delete")
        self.assertIn("may have been sent", self.notify())
        self.assertIn(notes.SENDING_NOT_DELETED, self.said[0])
        self.assertEqual([(one.id, one.held) for one in self.drafts()], [(self.draft.id, True)])

    def test_delete_while_a_press_carries_it(self):
        self.during("update_issue", "delete")
        self.assertIn("Sent, with your note.", self.post("/press", ticket="id-1", kind="complete", inplace=True).text)
        self.assertIn(notes.RIDING, self.said[0])               # a press in flight has its record: said before the store is asked, as before
        self.assertEqual(self.drafts(), [])

    def test_a_draft_that_is_gone_is_still_not_there(self):
        self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(self.draft.id))
        self.assertIn("That draft is not there.",
                      self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(self.draft.id), inplace=True).text)

    def test_the_store_never_deletes_a_claimed_draft(self):
        store = self.registry_store()
        store.claim_drafts("alice", "id-1", "1", "tok")
        self.assertEqual(store.delete_drafts("alice", [self.draft.id]), 0)
        self.assertEqual(store.drop_draft("alice", self.draft.id), store.DRAFT_SENDING)
        store.release_claim("tok")
        self.assertEqual(store.drop_draft("alice", self.draft.id), store.DRAFT_DONE)
        self.assertEqual(store.drop_draft("alice", self.draft.id), store.DRAFT_ABSENT)


class ChangeTest(ClaimedCase):
    def test_save_the_change_while_notify_sends_it_says_so_and_what_went_is_what_was_claimed(self):
        self.during("add_comment", "update", note="changed mid-send")
        self.assertIn("Sent 1 note", self.notify())
        self.assertIn(notes.SENDING_NOT_CHANGED, self.said[0])
        self.assertNotIn("That draft is not there", self.said[0])
        self.assertIn("the words being sent", self.board.writes[-1]["body"])
        self.assertNotIn("changed mid-send", self.board.writes[-1]["body"])

    def test_refused_the_draft_is_back_with_its_words_as_they_were(self):
        self.during("add_comment", "update", answer=Answer(problem="adding the comment could not be done: the board answered HTTP 422: locked",
                                                         status=422), note="changed mid-send")
        self.notify()
        self.assertIn(notes.SENDING_NOT_CHANGED, self.said[0])
        self.assertEqual([one.body for one in self.drafts()], ["the words being sent"])

    def test_the_store_tells_a_claimed_draft_from_one_that_is_not_there(self):
        store = self.registry_store()
        store.claim_drafts("alice", "id-1", "1", "tok")
        self.assertEqual(store.change_draft("alice", self.draft.id, "x"), store.DRAFT_SENDING)
        store.release_claim("tok")
        self.assertEqual(store.change_draft("alice", self.draft.id, "x"), store.DRAFT_DONE)
        self.assertEqual(store.change_draft("bob", self.draft.id, "x"), store.DRAFT_ABSENT)

