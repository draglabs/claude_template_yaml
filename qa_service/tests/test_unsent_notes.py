"""W-H15: a held press whose ticket no longer carries the round's label and does not show the press's own comment. Its note did not
reach the board, whichever hand took the label (another's, or the press's own update whose comment the board never wrote): the notes it
carried come back as unsent drafts, and the page says only what is known. The label gone counts as landed only with that comment.
Every board here is the fake board on the fake clock; nothing opens a connection."""
import sqlite3

import helpers
import test_notes_presses as n
import test_slow_press as s
from qa.store import Store

KEY2 = "t-ACM-2"
NOT_SENT = ("The comment of Accept did not reach ACM-2, which has left the round (by this press or by another hand: the board shows where "
            "it stands)")
LANDED_ITSELF = ("Accept itself landed on ACM-2 (it was handed on and in progress when it was read, as the press sets it), but its comment "
                 "did not reach the ticket")
NOTES_BACK = "the notes that went with it are your unsent drafts again; nothing was posted for them."
REACHED_EARLIER = "The comment of an earlier press of ACM-2 (Accept) reached the ticket after all, with the notes that went with it as they were then."


def take_the_label_off(board, ticket="id-2", label="label-2"):
    """Another hand closes the ticket: its round's label goes, and it leaves the label's list. Nothing of the press is on it."""
    row = dict(board.issues[ticket])
    row["labels"] = [one for one in row.get("labels") or [] if one.get("id") != label]
    row["labelIds"] = [one for one in row.get("labelIds") or [] if one != label]
    row["status"] = "done"
    board.issues[ticket] = row
    board.rows_by_label[label] = [one for one in board.rows_by_label.get(label, []) if one.get("id") != ticket]


class Held(s.Slow):
    def hold(self, ticket="id-2", kind="accept", note="rode with the accept", extra=None, sent=False):
        """A press with a note, held (the re-read finds the label on and no comment): its update never reached the board (`write_lost`),
        or, `sent`, it reached a slow board that has applied none of it yet (so it can land later, `lands_late`)."""
        round_ = n.ROUNDS[kind]
        if kind == "cut":
            self.board.comments_by_issue["id-20"].append(n.user_comment("Write the ticket", "2026-12-01T12:00:00Z"))
        self.page()
        if note:
            self.save(ticket=ticket, round_=round_, note=note)
        if sent:
            self.slow(s.NEVER, s.NEVER)
        else:
            self.board.write_lost = {"update_issue"}
        self.press(ticket=ticket, kind="accept" if kind == "accept_keep" else kind, **(extra or {}))
        row = self.row(ticket, round_)
        self.assertEqual(row.state, "unconfirmed")
        self.assertEqual(row.kind, kind)
        return row

    def hold_an_accept(self, note="rode with the accept"):
        return self.hold(note=note)

    def not_sent(self, ticket="id-2", round_="2"):
        row = self.row(ticket, round_)
        self.assertEqual(row.state, "superseded")
        self.assertIsNotNone(row.unsent_at)
        self.assertIn("the ticket no longer carried the label and the press's own comment was not on it", row.answer)
        self.assertIsNone(self.registry_store().live_press(ticket, round_))
        return row


class ReproducedTest(Held):
    def test_the_poll_says_so_once_to_the_page_that_was_showing_the_hold(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        text = self.section_now(key=KEY2)                            # the page's poll of the held section: the settle-by-a-read path
        self.not_sent()
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual(self.writes(), [])                          # the board did nothing: no comment carries the note
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        self.assertIn(NOT_SENT + ", so " + NOTES_BACK, text)
        self.assertNotIn("Sent, with your note", text)
        self.assertNotIn("showed no sign", text)                     # not the given-back words: it was not given back for another press
        # The kept list still holds the ticket, in the press's own stay: there the press is this section's, never "an earlier press".
        self.assertNotIn("earlier press", text)
        mine, others = n.section(self.page(), KEY2), n.section(self.page(self.sign_in("carol")), KEY2)
        self.assertIn(NOT_SENT + ", so " + NOTES_BACK, mine)
        self.assertIn(NOT_SENT + ".", others)                        # and is said to the others too, without the notes
        self.assertNotIn("rode with the accept", others)

    def test_the_poll_still_says_so_when_the_board_step_takes_the_ticket_out_of_the_list_while_it_settles(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        read, once = self.board.comments, []

        def comments(*args):
            if not once:
                once.append(1)
                self.fake.run_behind()                               # the board step, between this request's two looks at the sections
            return read(*args)
        self.board.comments = comments
        text = self.section_now(key=KEY2)                            # no section is left for the ticket: the answer is still the sentence
        self.not_sent()
        self.assertIn(NOT_SENT + ", so " + NOTES_BACK, text)
        self.assertIn('id="acts-%s"' % KEY2, text)


class EveryPathTest(Held):
    """Every path that settles a held press on the label being gone asks whether the press's own comment is on the ticket."""

    def test_the_board_step_reading_the_lists(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"     # the open's own read fails
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.assertEqual(self.row("id-2", "2").state, "unconfirmed")      # the open could not read it: nothing judged without the evidence
        self.board.calls.clear()
        self.fake.run_behind()                                              # the board step: the list no longer holds it
        self.not_sent()
        self.assertEqual([one for one in self.board.calls if one[0] == "comments" and one[1][0] == "id-2"][:1], [("comments", ("id-2", 100))])
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        self.assertEqual(self.writes(), [])

    def test_the_open_of_the_view(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.not_sent()
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])

    def test_the_next_press_from_a_page_drawn_before_it_left(self):
        held = self.hold_an_accept()
        token = self.token()
        stay = helpers.drawn_stay(self.registry_store(), "id-2", "2")
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        answer = self.post("/press", ticket="id-2", kind="accept", inplace=True, token=token, drawn=stay)
        self.not_sent()
        self.assertIn(NOT_SENT, answer.text)
        self.assertIn("Nothing was sent now either.", answer.text)
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])

    def test_the_press_s_own_re_read_never_calls_it_landed_on_the_label_alone(self):
        self.page()
        self.save(ticket="id-2", round_="2", note="rode with the accept")
        self.board.write_lost = {"update_issue"}
        self.board.on_write = lambda call: take_the_label_off(self.board)       # another hand, while the update was out
        answer = self.press(ticket="id-2", kind="accept")
        row = self.row("id-2", "2")
        self.assertEqual(row.state, "unconfirmed")                              # held: a slow board may still write it
        self.assertIn("has not landed yet", answer.text)
        self.assertIn("no longer had the fdr_qa_2 label", answer.text)
        self.assertNotIn("so it landed", answer.text)
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        self.clock.now = row.gave_up_at + 120
        self.section_now(key=KEY2)
        self.not_sent()

    def test_a_round_1_press_and_a_planning_press(self):
        kinds = (("complete", "id-1", "label-1", {}), ("cut", "id-20", "label-4", {}))           # round 2 is every other test here
        for kind, ticket, label, extra in kinds:
            with self.subTest(kind=kind):
                self.setUp()
                held = self.hold(ticket, kind, note="the %s note" % kind, extra=extra)
                take_the_label_off(self.board, ticket, label)
                self.clock.now = held.gave_up_at + 130
                self.section_now(key="t-ACM-%s" % ticket.split("-")[1])
                self.not_sent(ticket, n.ROUNDS[kind])
                self.assertEqual([d.body for d in self.drafts()], ["the %s note" % kind])
                self.assertEqual(self.board.count("update_issue"), 1)
                self.assertEqual(self.writes(), [])

    def test_a_press_with_no_note_is_judged_the_same(self):
        held = self.hold(note="")
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        text = self.section_now(key=KEY2)
        self.not_sent()
        self.assertIn(NOT_SENT + ".", text)
        self.assertNotIn(NOTES_BACK, text)


class TheRuleTest(Held):
    def test_with_its_own_comment_on_the_ticket_it_landed_and_the_note_went(self):
        held = self.hold(sent=True)
        self.board.lands_late("id-2", "comment and label")                # the board did it after all, and the ticket closed after
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 10
        text = self.section_now(key=KEY2)
        self.assertEqual(self.row("id-2", "2").state, "done")
        self.assertIn("Sent, with your note.", text)
        self.assertEqual(self.drafts(), [])

    def test_the_update_applied_and_its_comment_never_written_says_the_press_itself_landed_and_gives_the_note_back(self):
        self.page()
        self.save(ticket="id-2", round_="2", note="rode with the accept")
        self.board.answer_lost["update_issue"] = "update without its comment"       # the board's two writes: the request died between them
        answer = self.press(ticket="id-2", kind="accept")
        row = self.row("id-2", "2")
        self.assertEqual(row.state, "unconfirmed")                                  # a slow board may still write the comment
        self.assertIn("has not landed yet", answer.text)
        self.clock.now = row.gave_up_at + 130
        text = self.section_now(key=KEY2)
        row = self.row("id-2", "2")
        self.assertEqual((row.state, row.unsent_at is not None), ("done", True))          # W-H16: it landed, and stands as done
        self.assertTrue(row.answer.endswith("the ticket stood as the press sets it"))
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, text)
        self.assertNotIn("another hand", text)
        self.assertNotIn("can be pressed again", text)                              # nothing suggests pressing a press that landed
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_before_two_minutes_after_the_give_up_it_is_held_and_at_two_minutes_it_is_not_sent(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 119
        text = self.section_now(key=KEY2)
        self.assertEqual(self.row("id-2", "2").state, "unconfirmed")
        self.assertNotIn("did not reach", text)
        self.clock.now = held.gave_up_at + 125
        self.section_now(key=KEY2)
        self.not_sent()

    def test_comments_that_cannot_be_read_keep_it_held(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 502"
        self.clock.now = held.gave_up_at + 300
        self.section_now(key=KEY2)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row("id-2", "2").state, "unconfirmed")
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        del self.board.problems["comments"]
        self.clock.forward(10)
        self.page()                                         # the ticket is closed and has no section now: the open settles it
        self.not_sent()

    def test_a_press_whose_comment_cannot_be_looked_for_keeps_its_note_as_may_have_been_sent(self):
        self.page()
        self.save(ticket="id-2", round_="2", note="rode with the accept")
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 502"   # what was there is not known
        self.board.write_lost = {"update_issue"}
        self.press(ticket="id-2", kind="accept")
        del self.board.problems["comments"]
        row = self.row("id-2", "2")
        self.assertEqual((row.state, row.seen_ids), ("unconfirmed", ""))
        take_the_label_off(self.board)
        self.clock.now = row.gave_up_at + 10
        text = self.section_now(key=KEY2)
        self.assertEqual(self.row("id-2", "2").state, "done")                    # the label went: as before W-H15
        self.assertNotIn("Sent, with your note", text)
        self.assertIn("may already have been sent", text)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", True)])     # never lost, never said sent

    def test_nothing_is_posted_to_make_up_for_it(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        self.section_now(key=KEY2)
        for _ in range(3):
            self.clock.forward(60)
            self.page()
            self.fake.run_behind()
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertEqual(self.writes(), [])

    def test_a_comment_that_turns_up_late_settles_it_as_done_and_the_note_goes(self):
        held = self.hold(sent=True)
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        self.section_now(key=KEY2)
        self.not_sent()
        self.board.lands_late("id-2", "comment and label")                 # the slow board writes it after all
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        row = self.row("id-2", "2")
        self.assertEqual(row.state, "done")
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("did not reach", self.page())


class OnlyTheWordsOnTheBoardGoTest(Held):
    """A draft goes as sent only when its words are in the press's comment: never by its id alone."""

    def signed_as_the_press(self, row, notes=()):
        """A comment by another board user with the press's first line and closing lines, and none of its notes unless given."""
        quoted = "".join("> %s\n\n" % one for one in notes)
        self.board.comments_by_issue.setdefault(row.ticket, []).append(
            {"id": "by-another-1", "authorType": "user", "authorUserId": "u-other", "createdAt": "2026-12-02T10:00:00Z",
             "body": "Accept\n\n" + quoted + row.closing + "\n"})

    def test_a_returned_draft_changed_before_the_press_s_comment_lands_late_is_kept(self):
        held = self.hold(sent=True)
        take_the_label_off(self.board)
        self.clock.now = held.gave_up_at + 130
        self.section_now(key=KEY2)
        self.not_sent()
        self.page()
        self.fake.run_behind()
        mine = self.drafts()[0]
        self.assertIn("Draft changed", self.post("/note", ticket="id-2", round="2", do="update", note_id=str(mine.id), note="changed since", inplace=True).text)
        self.board.lands_late("id-2", "comment and label")                # the old words are on the board now
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row("id-2", "2").state, "done")
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("changed since", False)])     # his later words are not that note

    def test_a_comment_signed_as_the_press_that_does_not_carry_its_note_takes_no_note(self):
        held = self.hold_an_accept()                                       # nothing of it reached the board
        self.signed_as_the_press(held)
        self.clock.now = held.gave_up_at + 10
        text = self.section_now(key=KEY2)
        self.assertEqual(self.row("id-2", "2").state, "done")              # the id rule stands: the press counts as landed
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])
        self.assertNotIn("Sent, with your note", text)
        self.assertIn("a note that went with it is not in its comment", text)
        self.assertIn("rode with the accept", n.section(self.page(), KEY2))

    def test_such_a_comment_found_by_the_press_s_own_re_read_takes_no_note_either(self):
        self.page()
        self.save(ticket="id-2", round_="2", note="rode with the accept")
        self.board.write_lost = {"update_issue"}
        store = self.registry_store()

        def while_the_update_is_out(call):
            self.signed_as_the_press(store.live_press("id-2", "2"))
        self.board.on_write = while_the_update_is_out
        answer = self.press(ticket="id-2", kind="accept")
        self.assertNotIn("Sent, with your note", answer.text)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])

    def test_the_same_comment_carrying_the_note_s_words_is_the_note_on_the_board(self):
        held = self.hold_an_accept()
        self.signed_as_the_press(held, notes=["rode with the accept"])
        self.clock.now = held.gave_up_at + 10
        self.assertIn("Sent, with your note.", self.section_now(key=KEY2))
        self.assertEqual(self.drafts(), [])


class WhereItIsShownTest(Held):
    def closed_by_another_hand(self):
        held = self.hold_an_accept()
        take_the_label_off(self.board)
        self.board.rows_by_status = {"done": [dict(self.board.issues["id-2"], completedAt="2026-12-02T10:00:00Z", updatedAt="2026-12-02T10:00:00Z")]}
        self.clock.now = held.gave_up_at + 130
        self.section_now(key=KEY2)
        self.not_sent()

    def sent_once(self, answer):
        """Notify sent the returned note, as he decided: one QA notes comment carrying it, and the draft gone."""
        self.assertRegex(answer.text, r"Sent (to the team: )?1 note on ACM-2 as one comment")
        posted = [one for one in self.writes() if one["call"] == "add_comment"]
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0]["body"].startswith("QA notes\n"))
        self.assertIn("> rode with the accept", posted[0]["body"])
        self.assertEqual(self.drafts(), [])

    def test_under_notes_on_tickets_that_are_no_longer_waiting_and_notify_sends_the_returned_note_from_there(self):
        self.closed_by_another_hand()
        self.board.problems["closed_tickets"] = "the closed list is not read in this test"     # W-J19: the Archive not read since it closed
        self.page()
        self.fake.run_behind()
        orphans = n.section(self.page(), "orphans")
        self.assertIn(NOT_SENT + ", so " + NOTES_BACK, orphans)
        self.assertIn("rode with the accept", orphans)
        self.assertIn("Notify the team (1)", orphans)
        self.sent_once(self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True))

    def test_in_the_ticket_s_archive_block_and_notify_sends_the_returned_note_from_there(self):
        self.closed_by_another_hand()
        self.page(path="/?tab=p-p1&sub=archive")
        self.fake.run_behind()
        block = n.section(self.page(path="/?tab=p-p1&sub=archive"), "a-ACM-2")
        self.assertIn(NOT_SENT + ", so " + NOTES_BACK, block)
        self.assertIn("rode with the accept", block)
        self.assertIn("Send to team (1)", block)                     # W-J12 pass: in the Archive the button says what its press is
        self.sent_once(self.post("/notify", ticket="id-2", round="archive", draft_round="2", tab="p-p1", sub="archive", inplace=True))

    # --- W-H15 fix-1: the ticket back in the round. The generic press is an earlier press there: nothing of it is said as how the ticket
    # stands ("has left the round" is not so any more); only the presser who still keeps a note that went with it is told, in the past.

    EARLIER = ("The comment of an earlier press of ACM-2 (Accept) did not reach the ticket, which had left the round then, so the notes that "
               "went with it are your unsent drafts again; nothing was posted for them.")

    def back_in_the_round(self):
        self.closed_by_another_hand()
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.board.rows_by_status = {}
        self.page()
        self.fake.run_behind()

    def test_in_the_waiting_list_when_the_ticket_waits_again(self):
        self.back_in_the_round()
        block = n.section(self.page(), KEY2)
        self.assertIn(self.EARLIER, block)                                 # to the presser who keeps the note, in the past
        self.assertNotIn(NOT_SENT, block)
        self.assertNotIn("has left the round", block)
        self.assertIn("rode with the accept", block)
        self.assertIn('name="kind" value="accept"', block)                # it can be pressed: nothing of that press stands
        self.assertNotIn("showed no sign", block)                          # it is not said as a press given back for lack of a sign

    def test_to_another_presser_without_the_notes(self):
        self.back_in_the_round()
        block = n.section(self.page(self.sign_in("carol")), KEY2)
        self.assertNotIn("did not reach", block)                           # nothing of an earlier press is said to someone else
        self.assertNotIn("has left the round", block)
        self.assertNotIn("rode with the accept", block)

    def test_to_the_presser_who_no_longer_keeps_the_note(self):
        self.back_in_the_round()
        draft = self.drafts()[0]
        self.post("/note", ticket="id-2", round="2", note_id=str(draft.id), do="delete")
        block = n.section(self.page(), KEY2)
        self.assertNotIn("did not reach", block)
        self.assertNotIn("has left the round", block)

    def note_on_board(self):
        return sum(one["body"].count("rode with the accept") for one in self.board.comments_by_issue.get("id-2", []))

    def test_a_new_press_from_the_section_carries_the_kept_note_once(self):
        self.back_in_the_round()
        self.board.write_lost = set()
        self.board.slow = None
        answer = self.press(ticket="id-2", kind="accept")
        self.assertIn("posted on ACM-2", answer.text)
        updates = [one for one in self.writes() if one["call"] == "update_issue"]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["body"].count("> rode with the accept"), 1)
        self.assertEqual(self.drafts(), [])

    def test_the_earlier_press_s_comment_landing_late_then_a_new_press_puts_the_note_on_the_ticket_once(self):
        self.hold(sent=True)                                              # a slow board: the update reached it and can land late
        take_the_label_off(self.board)
        self.clock.now = self.row("id-2", "2").gave_up_at + 130
        self.section_now(key=KEY2)
        self.not_sent()
        self.board.lands_late("id-2", "comment and label")                # the earlier press reaches the board late, its note with it
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.page()
        self.fake.run_behind()                                            # then the ticket is back in the round, a new stay
        text = self.page()
        self.assertIn(REACHED_EARLIER, n.section(text, KEY2))             # "did not reach" was said to him: it is taken back, his draft gone
        self.assertNotIn("did not reach", text)
        self.assertEqual(self.drafts(), [])
        self.board.slow = None
        answer = self.press(ticket="id-2", kind="accept")
        self.assertNotIn("with your note", answer.text)                   # the new press carried none, and does not say it did
        self.assertEqual(self.note_on_board(), 1)

    # --- the press's comment lands late, and the page was drawn before any read saw it ---

    KEPT = "Accept is on ACM-2, but a note that went with it is not in its comment: it is still here as your draft."

    REACHED = "The comment of Accept reached ACM-2 after all, with the notes that went with it as they were then."

    def lands_late_unseen(self, change=None, archive=True, retype=None, delete=False):
        """The ticket closed by another hand and the note given back; then (the draft changed, if asked) the press's comment reaches the
        ticket, and no read of the board is made after it."""
        self.hold(sent=True)
        take_the_label_off(self.board)
        self.board.rows_by_status = {"done": [dict(self.board.issues["id-2"], completedAt="2026-12-02T10:00:00Z", updatedAt="2026-12-02T10:00:00Z")]}
        self.clock.now = self.row("id-2", "2").gave_up_at + 130
        self.section_now(key=KEY2)
        self.not_sent()
        path = "/?tab=p-p1&sub=archive" if archive else "/"          # the Archive read, or not yet
        if not archive:          # W-J19: a board shown reads the closed list too; "not yet" is a list not read again since the ticket closed
            self.board.problems["closed_tickets"] = "the closed list is not read in this test"
        self.page(path=path)
        self.fake.run_behind()
        self.page(path=path)
        if change:
            self.registry_store().update_draft("alice", self.drafts()[0].id, change)
        if delete or retype:                 # the Archive block has no box to change a note: it is deleted, and a new one typed there
            self.post("/note", ticket="id-2", round="2", do="delete", note_id=str(self.drafts()[0].id), inplace=True)
        if retype:
            self.post("/note", ticket="id-2", round="archive", do="save", note=retype, tab="p-p1", sub="archive", inplace=True)
            self.assertEqual([(d.round, d.body) for d in self.drafts()], [("archive", retype)])
        self.board.lands_late("id-2", "comment and label")
        self.board.issues["id-2"] = dict(self.board.issues["id-2"], status="done")           # still closed, as the other hand left it
        self.clock.forward(30)

    def notify(self, archive=True, draft_round="2"):
        if archive:
            return self.post("/notify", ticket="id-2", round="archive", draft_round=draft_round, tab="p-p1", sub="archive", inplace=True)
        return self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)

    def test_notify_from_a_page_drawn_before_the_comment_landed_sends_nothing_for_a_note_the_press_carried(self):
        for archive in (True, False):
            with self.subTest(archive=archive):
                self.setUp()
                self.lands_late_unseen(archive=archive)
                answer = self.notify(archive)
                self.assertEqual(self.board.count("add_comment"), 0)                 # the note is on the ticket once, in the press's comment
                self.assertIn("your notes are on the ticket already", answer.text)
                self.assertEqual(self.drafts(), [])
                self.assertEqual(self.row("id-2", "2").state, "done")

    def test_a_changed_note_is_sent_and_the_answer_says_the_press_s_comment_is_on_the_ticket_too(self):
        self.lands_late_unseen(change="changed since")
        answer = self.notify()
        posted = [one["body"] for one in self.writes() if one["call"] == "add_comment"]
        self.assertEqual(len(posted), 1)
        self.assertIn("> changed since", posted[0])
        self.assertNotIn("rode with the accept", posted[0])
        self.assertIn("Sent to the team: 1 note on ACM-2", answer.text)
        self.assertEqual(answer.text.count(self.REACHED), 1)
        self.assertNotIn("did not reach", answer.text)
        self.assertEqual(self.drafts(), [])

    def test_did_not_reach_is_taken_back_wherever_the_ticket_is_shown_whatever_became_of_the_note(self):
        for retype, archive in (("typed again in the Archive", True), (None, True), (None, False)):
            with self.subTest(retype=retype, archive=archive):
                self.setUp()
                self.lands_late_unseen(archive=archive, retype=retype, delete=True)
                self.page()                                                      # past the floor (W-J8): a read is queued behind it
                self.fake.run_behind()                                           # a read finds the press's comment
                self.assertEqual(self.row("id-2", "2").state, "done")
                text = self.page(path="/?tab=p-p1&sub=archive" if archive else "/")
                self.assertEqual(text.count(self.REACHED), 1)
                self.assertNotIn("did not reach", text)
                if retype:
                    self.assertIn(self.REACHED, n.section(text, "a-ACM-2"))
                    self.assertIn(retype, n.section(text, "a-ACM-2"))
                self.assertNotIn(self.REACHED, self.page(self.sign_in("carol"), path="/?tab=p-p1&sub=archive" if archive else "/"))

    def test_send_to_team_with_a_note_typed_in_the_archive_looks_for_the_press_s_comment_first(self):
        self.lands_late_unseen(retype="typed again in the Archive")
        answer = self.notify(draft_round="archive")                              # the block's button for such a note: Send to team
        posted = [one["body"] for one in self.writes() if one["call"] == "add_comment"]
        self.assertEqual(len(posted), 1)
        self.assertIn("> typed again in the Archive", posted[0])
        self.assertEqual(self.row("id-2", "2").state, "done")
        self.assertIn("Sent to the team: 1 note on ACM-2", answer.text)
        self.assertEqual(answer.text.count(self.REACHED), 1)
        self.assertNotIn("did not reach", answer.text)

    def test_a_note_typed_in_the_archive_with_the_words_the_press_s_comment_holds_is_not_posted(self):
        self.lands_late_unseen(retype="rode with the accept")
        answer = self.notify(draft_round="archive")
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertIn("your notes are on the ticket already", answer.text)
        self.assertEqual(self.drafts(), [])

    def test_when_the_comments_cannot_be_read_notify_sends_nothing(self):
        self.lands_late_unseen()
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 502"
        answer = self.notify()
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertIn("Nothing was sent", answer.text)
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])

    def test_the_kept_note_is_said_in_the_archive_block_and_under_notes_on_tickets_that_are_no_longer_waiting(self):
        for archive in (True, False):
            with self.subTest(archive=archive):
                self.setUp()
                self.lands_late_unseen(change="changed since", archive=archive)
                self.page()                                                          # past the floor (W-J8): a read is queued behind it
                self.fake.run_behind()                                               # the board step settles the press: it landed
                self.assertEqual(self.row("id-2", "2").state, "done")
                text = self.page(path="/?tab=p-p1&sub=archive" if archive else "/")
                block = n.section(text, "a-ACM-2" if archive else "orphans")
                self.assertIn("changed since", block)
                self.assertIn(self.KEPT + " Look at the ticket before sending it again.", block)
                self.assertNotIn("did not reach", block)

    def test_a_new_press_when_the_ticket_waits_again_does_not_carry_a_note_the_old_comment_holds(self):
        self.lands_late_unseen(archive=False)
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)                        # back in the round: a new stay
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.board.rows_by_status = {}
        comments = self.board.comments
        self.board.problems["comments"] = "x"                                        # the read behind the page does not see the comment
        self.page()
        self.fake.run_behind()
        self.page()
        del self.board.problems["comments"]
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        self.press(ticket="id-2", kind="accept")
        sent = [one["body"] for one in self.writes() if one["call"] == "update_issue"]
        self.assertEqual(len([one for one in sent if "rode with the accept" in one]), 1)     # only the first press ever carried it
        self.assertEqual(self.drafts(), [])
        text = self.page()                              # he was told it did not reach, and the draft went: he is told why,
        self.assertEqual(text.count(REACHED_EARLIER), 1)                              # still after the new press, and not as of that press
        self.assertNotIn("The comment of Accept reached", text)
        self.assertNotIn("did not reach", text)
        self.assertNotIn("after all", self.page(self.sign_in("carol")))


class TakenBackOfAnEarlierPressTest(Held):
    """W-H15 fix-1 refactor: "did not reach" said of an earlier press, on a ticket that waits again, is taken back in words like any other
    when that press's comment turns up, to the person who pressed, wherever the ticket is next shown."""

    REACHED = REACHED_EARLIER          # said of an earlier press too: the section it is said in is not that press's
    EARLIER = WhereItIsShownTest.EARLIER

    def said_of_an_earlier_press(self, applied):
        """The press's comment recorded as not having reached the ticket, the ticket back in the round, and the presser told so of an
        earlier press. `applied`: the real board's partial state (its update applied, its comment not yet written), recorded by the
        board step from its lists; else a slow board that has applied none of it, the label taken by another hand."""
        if applied:
            self.page()
            self.save(ticket="id-2", round_="2", note="rode with the accept")
            self.board.answer_lost["update_issue"] = "update without its comment"
            self.press(ticket="id-2", kind="accept")
            self.board.answer_lost.discard("update_issue")
            self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"
            self.clock.now = self.row("id-2", "2").gave_up_at + 130
            self.page()
            self.fake.run_behind()
            del self.board.problems["issue"]
        else:
            self.hold(sent=True)
            take_the_label_off(self.board)
            self.clock.now = self.row("id-2", "2").gave_up_at + 130
            self.section_now(key=KEY2)
        self.not_sent()
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)                       # another hand puts it back: a new stay
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.board.rows_by_status = {}
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.assertIn(self.EARLIER, n.section(self.page(), KEY2))

    def read_again(self):
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        return self.page()

    def note_on_board(self):
        return sum(one["body"].count("rode with the accept") for one in self.board.comments_by_issue.get("id-2", []))

    def test_its_comment_written_late_is_said_in_the_section_of_the_ticket_that_waits_again(self):
        self.said_of_an_earlier_press(applied=True)
        self.board.lands_late("id-2", "comment and label")           # the board's second write: the comment alone
        text = self.read_again()
        block = n.section(text, KEY2)
        self.assertEqual(text.count(self.REACHED), 1)
        self.assertIn(self.REACHED, block)
        self.assertNotIn("did not reach", text)
        self.assertIn('name="kind" value="accept"', block)           # the ticket still waits, and can be pressed
        self.assertEqual((self.drafts(), self.note_on_board()), ([], 1))
        self.assertNotIn("after all", self.page(self.sign_in("carol")))
        self.clock.forward(24 * 3600)
        self.assertNotIn(self.REACHED, self.page())                  # for a day, as any pressed ticket's section

    def test_the_whole_press_landing_late_takes_the_ticket_out_again_and_it_is_said_where_no_section_is_left(self):
        self.said_of_an_earlier_press(applied=False)
        self.board.lands_late("id-2", "comment and label")           # the slow board does all of it now: the ticket leaves the round again
        text = self.read_again()
        self.assertNotIn('id="acts-%s"' % KEY2, text)
        self.assertEqual(text.count(self.REACHED), 1)
        self.assertIn(self.REACHED, n.section(text, "orphans"))
        self.assertNotIn("did not reach", text)
        self.assertEqual((self.drafts(), self.note_on_board()), ([], 1))
        self.assertNotIn("after all", self.page(self.sign_in("carol")))



class CarriedOverTest(Held):
    def test_a_store_made_before_keeps_its_settled_presses_as_they_were(self):
        """A press settled done by the label alone before W-H15 (no comment of it on the board) is not judged again, and its notes do not
        come back; the store gains the column."""
        self.page()
        self.save(ticket="id-2", round_="2", note="went with it")
        self.press(ticket="id-2", kind="accept")                              # answered: done, the note gone
        store = self.registry_store()
        path = store.path
        with sqlite3.connect(path) as conn:
            conn.execute("alter table presses drop column unsent_at")         # as a file made before W-H15
            conn.execute("update presses set answer = 'settled by a read: the ticket no longer carried the label'")
        self.board.comments_by_issue["id-2"] = []                            # nothing of it on the board
        reopened = Store(path)
        row = reopened.latest_press("id-2", "2")
        self.assertEqual((row.state, row.unsent_at), ("done", None))
        self.board.calls.clear()
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row("id-2", "2").state, "done")
        self.assertEqual(self.drafts(), [])
        self.assertNotIn(("comments", ("id-2", 100)), self.board.calls)
