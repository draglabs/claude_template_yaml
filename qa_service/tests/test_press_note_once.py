"""W-J20: a press's note and Notify the team are compared under W-J17's once-a-minute rule. A press's claim records its typed note as
Notify's does (store.claim_notes), and each outcome of the press settles that record: landed, sent; refused, released; held, held (riding
the press) until the press settles: landed, sent; not landed, released. A press is never refused by the rule: it goes, without a typed note
that was already sent, on its way or held for that ticket within the minute, and its one answer says both facts. Through the WSGI app against
the fake board, on a fake clock; every value is made up."""
import test_note_once as no
from qa import comments, fresh, presses, settle
from qa.fakes.board import BOTH
from qa.handlers import notes, section

TEXT = no.TEXT


def press_comments(board):
    return [one["body"] for one in board.writes if one["call"] == "update_issue"]


class Case(no.Case):
    def press(self, note=TEXT, token=None, **kw):
        return self.post("/press", token=token, ticket="id-1", kind="complete", note=note, inplace=True, **kw).text


class NotifyThenPressTest(Case):
    def test_a_note_sent_by_notify_and_typed_with_a_press_goes_once_and_the_press_goes(self):
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.clock.forward(12)
        answer = self.press()
        self.assertIn("QA complete posted on ACM-1.", answer)                    # the press went
        self.assertNotIn("Sent, with your note", answer)
        self.assertIn("What you typed in the box did not go with it. This note was already sent to ACM-1 12 seconds ago, so it was not "
                      "sent again and nothing new was saved.", answer)
        self.assertEqual(len(press_comments(self.board)), 1)
        self.assertNotIn(TEXT, press_comments(self.board)[0])
        self.assertEqual(len(no.comments_made(self.board)), 1)
        self.assertEqual(self.drafts(), [])

    def test_his_other_saved_draft_goes_with_the_press_and_the_answer_says_both(self):
        self.notify()
        self.save(note="another thought")
        answer = self.press()
        self.assertIn("Sent, with your note.", answer)
        self.assertIn("What you typed in the box did not go with it. This note was already sent to ACM-1", answer)
        self.assertIn("another thought", press_comments(self.board)[0])
        self.assertNotIn(TEXT, press_comments(self.board)[0])

    def test_after_the_minute_it_goes_with_the_press_as_any_note(self):
        self.notify()
        self.clock.forward(fresh.NOTE_ONCE_S)
        answer = self.press()
        self.assertIn("Sent, with your note.", answer)
        self.assertNotIn("did not go with it", answer)
        self.assertIn(TEXT, press_comments(self.board)[0])

    def test_a_different_note_goes_with_the_press(self):
        self.notify()
        self.assertIn("Sent, with your note.", self.press(note="something else"))


class PressThenNotifyTest(Case):
    def test_a_note_sent_with_a_press_and_typed_into_notify_is_refused(self):
        self.assertIn("Sent, with your note.", self.press())
        self.clock.forward(7)
        again = self.notify()
        self.assertIn("This note was already sent to ACM-1 7 seconds ago, so it was not sent again and nothing new was saved.", again)
        self.assertEqual(no.comments_made(self.board), [])
        self.assertEqual(self.drafts(), [])

    def test_a_press_the_board_refused_frees_its_note(self):
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 422: locked"
        self.assertIn("Nothing was sent", self.press())
        del self.board.problems["update_issue"]
        self.assertIn("Sent 1 note on ACM-1", self.notify())

    def test_a_held_press_holds_its_note_and_notify_says_it_rode_the_press(self):
        self.board.write_lost.add("update_issue")
        self.assertIn("has not landed yet", self.press())
        self.board.write_lost.clear()
        self.clock.forward(5)
        # The same ticket in another section (here: a team ticket would be the same): the record is what refuses it.
        found = self.registry_store().note_send("id-1", TEXT, self.clock(), fresh.NOTE_ONCE_S, "alice")
        self.assertIsNotNone(found)
        self.assertEqual(found.state, "held")
        self.assertTrue(found.riding)
        said = notes.once_words(found, section.PressedHead("id-1", "ACM-1"), self.clock())
        self.assertEqual(said, "This note went to ACM-1 5 seconds ago with a press the board has not answered yet, so it was not sent again "
                               "and nothing new was saved: it is on the ticket if that press lands.")

    def test_a_held_press_found_landed_by_its_comment_is_sent(self):
        self.board.answer_lost["update_issue"] = BOTH          # the board wrote it and its comment; the answer was lost
        self.assertIn("its comment is on the ticket", self.press())
        self.clock.forward(3)
        found = self.registry_store().note_send("id-1", TEXT, self.clock(), fresh.NOTE_ONCE_S, "alice")
        self.assertEqual(found.state, "sent")

    def test_a_held_press_settled_landed_inside_the_minute_is_sent(self):
        store = self.registry_store()
        self.board.write_lost.add("update_issue")
        self.press()
        self.board.write_lost.clear()
        held = store.live_press("id-1", "1")
        self.assertEqual(held.state, "unconfirmed")
        self.assertEqual(store.note_send("id-1", TEXT, self.clock(), fresh.NOTE_ONCE_S, "alice").state, "held")
        signs = settle.Signs(carries=False, commented=True, blind=False, body="QA complete\n\n" + comments.quoted(TEXT))
        self.clock.forward(10)
        self.assertEqual(settle.apply(store, held, signs, self.clock(), self.clock()), presses.LANDED)
        self.assertEqual(store.note_send("id-1", TEXT, self.clock(), fresh.NOTE_ONCE_S, "alice").state, "sent")

    def test_a_held_press_found_landed_with_its_comment_not_to_be_told_keeps_its_note_held(self):
        # The label went and whether its comment is on the ticket cannot be told: his note is kept as may have been sent (Send again,
        # Discard), and the same words typed again inside the minute are not sent on top of it.
        store = self.registry_store()
        self.board.write_lost.add("update_issue")
        self.press()
        self.board.write_lost.clear()
        held = store.live_press("id-1", "1")
        self.clock.forward(10)
        signs = settle.Signs(carries=False, commented=False, blind=True)
        self.assertEqual(settle.apply(store, held, signs, self.clock(), self.clock()), presses.LANDED)
        found = store.note_send("id-1", TEXT, self.clock(), fresh.NOTE_ONCE_S, "alice")
        self.assertEqual((found.state, found.riding), ("held", False))
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])

    def test_a_held_press_given_back_releases_its_note(self):
        store = self.registry_store()
        self.board.write_lost.add("update_issue")
        self.press()
        self.board.write_lost.clear()
        held = store.live_press("id-1", "1")
        self.clock.forward(presses.GIVE_BACK_AFTER_S + 1)
        signs = settle.Signs(carries=True, commented=False, blind=False, body="")
        self.assertEqual(settle.apply(store, held, signs, self.clock(), self.clock()), presses.NOT_LANDED)
        self.assertIsNone(store.note_send("id-1", TEXT, self.clock(), 10 ** 6, "alice"))


class TenPressesTest(Case):
    def test_ten_presses_at_once_with_one_note_make_one_update_carrying_it_once(self):
        token = self.token()
        answers = no.Burst(self.board, write="update_issue").run(lambda: self.press(token=token), 10)
        self.assertEqual(len(answers), 10)
        self.assertEqual(len(press_comments(self.board)), 1)
        self.assertEqual(press_comments(self.board)[0].count(TEXT), 1)
        self.assertEqual(sum("QA complete posted on ACM-1" in one for one in answers), 1, answers)
        self.assertEqual(no.comments_made(self.board), [])
