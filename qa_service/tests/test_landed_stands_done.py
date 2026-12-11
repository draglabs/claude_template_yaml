import helpers
"""W-H16: a held press the service knows landed stands as done. The board applied its update (in progress, handed to the press's agent,
the label it adds) and never wrote its comment: a read with the ticket in hand that finds it so records the press `done`, with that remark
kept. It has its pressed section and its "where it is" line, the remark is said there for as long as the section stands, and the notes
that rode with it are his unsent drafts again, as W-H15 rules. Every board here is the fake board on the fake clock; nothing opens a
connection."""
import sqlite3

import test_notes_presses as n
import test_unsent_notes as u
from qa import archive as archive_rules, presses, settle
from qa.store import Store
from qa.waiting import snapshot_of

KEY2 = u.KEY2
LANDED_ITSELF = u.LANDED_ITSELF
NOTES_BACK = u.NOTES_BACK
PRESSED = "<strong>Accept</strong> &mdash; pressed by alice"
DID_NOT_GO = "so the notes above did not go with a press"
REACHED = "The comment of Accept reached ACM-2 after all, with the notes that went with it as they were then."
# Said of a press of an earlier stay where the ticket waits again, only to the person who still keeps a note that went with it.
EARLIER_LANDED = ("An earlier press of ACM-2 (Accept) itself landed (it was handed on and in progress when it was read, as the press sets it), "
                  "but its comment did not reach the ticket, so " + NOTES_BACK)


class Applied(u.Held):
    def applied(self, note="rode with the accept", ticket="id-2", kind="accept"):
        """A press whose update the board applied and whose comment it never wrote (the request died between its two writes), held."""
        round_ = n.ROUNDS[kind]
        self.page()
        if note:
            self.save(ticket=ticket, round_=round_, note=note)
        self.board.answer_lost["update_issue"] = "update without its comment"
        self.press(ticket=ticket, kind=kind)
        self.board.answer_lost.discard("update_issue")
        row = self.row(ticket, round_)
        self.assertEqual(row.state, "unconfirmed")
        return row

    def settled_by_the_open(self, note="rode with the accept"):
        held = self.applied(note=note)
        self.clock.now = held.gave_up_at + 130
        return self.page()

    def stands(self, ticket="id-2", round_="2"):
        row = self.row(ticket, round_)
        self.assertEqual(row.state, "done")
        self.assertIsNotNone(row.unsent_at)
        self.assertTrue(row.answer.endswith(presses.APPLIED), row.answer)
        self.assertIsNone(row.comment_seen_at)
        return row

    def run_steps(self, *steps):
        self.app.refresher.read_behind(self.app.registry._projects["alpha"], steps)
        self.fake.run_behind()

    def back_in_the_round(self):
        """The ticket carries the round's label again (another hand put it back), and the board has been read: a new stay."""
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()


class StandsAsDoneTest(Applied):
    def test_with_no_note_it_is_done_with_its_pressed_section_its_where_it_is_line_and_the_remark(self):
        text = self.settled_by_the_open(note="")
        self.stands()
        block = n.section(text, KEY2)
        self.assertIn(PRESSED, block)
        self.assertIn("This round cannot be pressed again.", block)
        self.assertIn('class="qa-place"', block)
        self.assertIn(LANDED_ITSELF + ".", block)
        self.assertNotIn("did not reach ACM-2, which has left the round", block)
        self.assertNotIn('name="kind" value="accept"', block)
        self.fake.run_behind()                                              # the board step and the runs: the section stands, said again
        self.assertIn("Handed on, and waiting to be picked up", n.section(self.page(), KEY2))
        for _ in range(3):
            self.clock.forward(600)
            block = n.section(self.page(), KEY2)
            self.assertIn(PRESSED, block)
            self.assertIn(LANDED_ITSELF + ".", block)
        self.assertIn(LANDED_ITSELF + ".", n.section(self.page(self.sign_in("carol")), KEY2))       # to another presser too
        self.clock.now = self.row("id-2", "2").pressed_at + 86400 + 1       # the section ends by the existing rule, a day after the press
        self.assertNotIn('id="acts-%s"' % KEY2, self.page())

    def test_with_a_note_the_note_is_his_unsent_draft_again_and_never_said_sent(self):
        text = self.settled_by_the_open()
        self.stands()
        block = n.section(text, KEY2)
        self.assertIn(PRESSED, block)
        self.assertEqual(helpers.no_card_copy(block).count(LANDED_ITSELF + ", so " + NOTES_BACK), 1)        # told by the open and said by the section: once
        self.assertNotIn("Sent, with your note", text)
        self.assertNotIn("reached ACM-2 after all", text)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])
        self.assertIn("rode with the accept", block)
        self.assertIn("Notify the team (1)", block)                                   # still his to send
        self.assertNotIn(DID_NOT_GO, block)                                           # it went with the press: not said not to have
        self.fake.run_behind()
        self.clock.forward(60)
        text = self.page()
        self.assertNotIn("Sent, with your note", text)
        self.assertEqual(n.section(text, KEY2).count(LANDED_ITSELF), 1)               # and the section keeps saying it
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])
        answer = self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)
        posted = [one["body"] for one in self.writes() if one["call"] == "add_comment"]
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0].startswith("QA notes\n"))
        self.assertIn("> rode with the accept", posted[0])
        self.assertIn("Sent 1 note on ACM-2", answer.text)
        self.assertEqual(self.drafts(), [])

    def test_the_page_that_was_showing_the_hold_is_told_the_remark_not_that_it_was_sent_or_reached(self):
        held = self.applied()
        self.clock.now = held.gave_up_at + 130
        text = self.section_now(key=KEY2)
        self.stands()
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, text)
        self.assertNotIn("Sent, with your note", text)
        self.assertNotIn("reached ACM-2 after all", text)
        self.assertEqual(helpers.no_card_copy(text).count(LANDED_ITSELF), 1)

    def test_finish_this_press_is_never_offered_and_a_forged_finish_sends_nothing(self):
        self.settled_by_the_open()
        self.fake.run_behind()
        self.clock.forward(3600)
        text = self.page()
        self.assertNotIn("Finish this press", text)
        before = self.board.count("update_issue")
        answer = self.post("/finish", ticket="id-2", round="2", inplace=True)
        self.assertIn("Nothing was sent", answer.text)
        self.assertEqual(self.board.count("update_issue"), before)

    def test_a_second_press_of_the_round_by_him_or_another_presser_sends_nothing(self):
        self.settled_by_the_open()
        self.board.calls.clear()
        for client in (self.client, self.sign_in("carol")):
            answer = self.post("/press", client=client, ticket="id-2", kind="accept", inplace=True, drawn="0")
            self.assertIn("has already been pressed for this round", answer.text)
        self.assertEqual(self.board.count("update_issue"), 0)

    def test_a_press_of_the_round_that_settles_it_says_the_remark_as_it_was_recorded(self):
        held = self.applied()
        token = self.token(self.client)                                    # the page was drawn while the press was held
        self.clock.now = held.gave_up_at + 130                              # no read since: the kept list still shows the ticket waiting
        answer = self.post("/press", ticket="id-2", kind="accept", inplace=True, token=token)
        self.stands()
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK + " Nothing was sent now either.", answer.text)
        self.assertNotIn("which has left the round", answer.text)
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_round_1_press_stands_the_same(self):
        held = self.applied(note="the complete note", ticket="id-1", kind="complete")
        self.clock.now = held.gave_up_at + 130
        text = self.page()
        self.stands("id-1", "1")
        self.assertIn("QA complete itself landed on ACM-1", n.section(text, "t-ACM-1"))
        self.assertEqual([d.body for d in self.drafts()], ["the complete note"])

    def test_a_planning_press_names_no_agent_so_it_stays_as_w_h15_made_it(self):
        self.board.comments_by_issue["id-20"].append(n.user_comment("Write the ticket", "2026-12-01T12:00:00Z"))
        held = self.applied(note="the cut note", ticket="id-20", kind="cut")
        self.assertEqual(self.board.issues["id-20"]["status"], presses.IN_PROGRESS)        # it stands as the press sets it
        self.clock.now = held.gave_up_at + 130
        text = self.page()
        self.not_sent("id-20", "planning")
        self.assertNotIn("itself landed", text)


class OneThingSaidOfHisNotesTest(Applied):
    """The pressed section never says both that his notes went with the press and that they did not go with a press."""

    def test_a_note_written_after_the_press_is_still_said_not_to_have_gone_with_it(self):
        self.settled_by_the_open(note="")
        self.post("/note", ticket="id-2", round="2", do="save", note="written after the press", inplace=True)
        block = n.section(self.page(), KEY2)
        self.assertIn(DID_NOT_GO, block)
        self.assertIn("Notify the team (1)", block)



class TheGenericCaseTest(Applied):
    def test_the_board_step_has_no_ticket_in_hand_and_keeps_the_w_h15_record(self):
        held = self.applied()
        self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"     # the open cannot read it
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.fake.run_behind()                                             # the board step: from its lists alone
        self.not_sent()
        del self.board.problems["issue"]
        self.assertNotIn(PRESSED, self.page())


class UpgradeTest(Applied):
    """A record the board step left in the W-H15 form is upgraded by a later read the service already makes with the ticket in hand, when
    it stands as the press sets it; never the other way."""

    def generic(self):
        held = self.applied()
        self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.fake.run_behind()
        del self.board.problems["issue"]
        self.not_sent()
        self.board.calls.clear()

    def test_notify_reads_the_ticket_to_confirm_it_and_that_read_upgrades_the_press(self):
        self.generic()
        self.assertIn("Notify the team (1)", n.section(self.page(), "orphans"))
        self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)
        self.assertEqual([one[0] for one in self.board.calls if one[1][:1] == ("id-2",)].count("issue"), 1)     # the read it made anyway
        self.stands()
        self.assertEqual(len([one for one in self.writes() if one["call"] == "add_comment"]), 1)      # the note was sent, as he asked
        self.assertIn(PRESSED, n.section(self.page(), KEY2))

    def test_the_accepted_tickets_read_upgrades_the_press_with_no_call_of_its_own(self):
        self.generic()
        self.board.rows_by_label["label-3"] = [dict(self.board.issues["id-2"])]          # lead_review's list holds it, as the press set it
        self.run_steps("accepted")
        self.assertFalse([one for one in self.board.calls if one[0] in ("issue", "comments")])
        self.stands()
        block = n.section(self.page(), KEY2)
        self.assertIn(PRESSED, block)
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, block)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("rode with the accept", False)])

    def test_only_a_ticket_standing_wholly_as_the_press_sets_it_upgrades_the_press(self):
        """In progress, handed to the press's agent, carrying the label the press adds and not the round's: each alone is not enough."""
        self.generic()
        store, stands = self.registry_store(), dict(self.board.issues["id-2"])
        agents = snapshot_of(store.load_list().body).agents
        for moved in (dict(stands, assigneeAgentId="a-ref"), dict(stands, status="in_review"),
                      dict(stands, labels=[n.OTHER]), dict(stands, labels=stands["labels"] + [n.L2])):
            self.assertEqual(settle.upgrade(store, [moved], agents), 0, moved)
            self.not_sent()
        self.assertEqual(settle.upgrade(store, [stands], {}), 0)          # the agent's id is not kept: nothing is claimed
        self.not_sent()
        self.assertEqual(settle.upgrade(store, [stands], agents), 1)
        row = self.stands()
        self.assertFalse(store.upgrade_landed(row.id, "again"))            # a press that stands is not written over
        self.assertEqual(self.row("id-2", "2").answer, row.answer)

    def test_a_press_settled_with_the_ticket_in_hand_and_not_standing_so_is_never_upgraded(self):
        held = self.applied()
        self.board.issues["id-2"] = dict(self.board.issues["id-2"], status="in_review")      # another hand moved it before it was read
        self.clock.now = held.gave_up_at + 130
        self.page()
        row = self.not_sent()
        self.assertFalse(row.answer.endswith(presses.NOT_IN_HAND), row.answer)
        self.board.issues["id-2"] = dict(self.board.issues["id-2"], status=presses.IN_PROGRESS)   # and later it stands as the press sets it
        self.board.rows_by_label["label-3"] = [dict(self.board.issues["id-2"])]
        self.run_steps("accepted")
        self.not_sent()

    def test_a_ticket_that_came_back_into_the_round_since_does_not_upgrade_the_earlier_stay_s_press(self):
        self.generic()
        stands = dict(self.board.issues["id-2"])
        self.back_in_the_round()                                            # a new stay, seen by the board step
        self.board.issues["id-2"] = stands                                  # then another hand sets it as an Accept would
        self.board.rows_by_label["label-2"] = []
        self.board.rows_by_label["label-3"] = [stands]
        self.run_steps("accepted")
        self.not_sent()

    def test_an_upgraded_press_is_never_put_back_when_a_later_read_finds_the_ticket_moved_on(self):
        self.generic()
        self.board.rows_by_label["label-3"] = [dict(self.board.issues["id-2"])]
        self.run_steps("accepted")
        self.stands()
        moved = dict(self.board.issues["id-2"], assigneeAgentId="a-ref", status="done", labels=[], labelIds=[])
        self.board.issues["id-2"] = moved
        self.board.rows_by_label["label-3"] = []
        self.board.rows_by_status = {"done": [dict(moved, completedAt="2026-12-02T10:00:00Z", updatedAt="2026-12-02T10:00:00Z")]}
        self.clock.forward(60)
        self.page()
        self.run_steps("board", "runs", "accepted")
        self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)
        self.assertTrue(presses.landed_unsent(self.stands()))


class LateCommentTest(Applied):
    def test_a_comment_that_turns_up_late_is_handled_by_w_h15_s_rules(self):
        self.settled_by_the_open()
        self.stands()
        self.board.lands_late("id-2", "comment and label")                 # the board writes its comment after all
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()                                             # the late watch of the board step
        row = self.row("id-2", "2")
        self.assertEqual(row.state, "done")
        self.assertTrue(row.answer.startswith(settle.LATE_ANSWER), row.answer)
        self.assertEqual(self.drafts(), [])                                # its words are in the comment: on the board, once
        text = self.page()
        self.assertIn(REACHED, text)
        self.assertNotIn("itself landed", text)
        self.assertEqual(self.board.count("add_comment"), 0)

    def test_notify_from_a_page_drawn_before_it_landed_sends_nothing_for_the_note(self):
        self.settled_by_the_open()
        self.board.lands_late("id-2", "comment and label")
        self.clock.forward(30)
        answer = self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertIn("your notes are on the ticket already", answer.text)
        self.assertEqual(self.drafts(), [])

    def test_a_changed_note_stays_his_draft(self):
        self.settled_by_the_open()
        mine = self.drafts()[0]
        self.post("/note", ticket="id-2", round="2", do="update", note_id=str(mine.id), note="changed since", inplace=True)
        self.board.lands_late("id-2", "comment and label")
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("changed since", False)])
        block = n.section(self.page(), KEY2)
        self.assertIn("a note that went with it is not in its comment", block)
        self.assertNotIn(DID_NOT_GO, block)                                 # it went with the press: not said not to have


class AfterwardsTest(Applied):
    def test_a_ticket_that_comes_back_into_the_round_is_a_new_stay_and_can_be_pressed(self):
        self.settled_by_the_open(note="")
        self.fake.run_behind()
        self.back_in_the_round()
        block = n.section(self.page(), KEY2)
        self.assertIn('name="kind" value="accept"', block)
        self.assertNotIn(PRESSED, block)
        self.assertNotIn("itself landed", block)          # the earlier stay's press is not said as how the ticket stands now
        self.press(ticket="id-2", kind="accept")
        self.assertEqual(self.board.count("update_issue"), 2)
        self.assertEqual(self.row("id-2", "2").state, "done")

    def test_back_in_the_round_a_kept_note_keeps_its_explanation_said_of_an_earlier_press(self):
        self.settled_by_the_open()
        self.fake.run_behind()
        self.back_in_the_round()
        block = n.section(self.page(), KEY2)
        self.assertIn('name="kind" value="accept"', block)
        self.assertIn("rode with the accept", block)
        self.assertIn(EARLIER_LANDED, block)
        self.assertNotIn("Accept itself landed on ACM-2", block)
        self.assertNotIn("earlier press", n.section(self.page(self.sign_in("carol")), KEY2))

    def test_back_in_the_round_the_earlier_press_s_comment_turning_up_is_said_and_no_longer_that_it_did_not_reach(self):
        self.settled_by_the_open()
        self.fake.run_behind()
        self.back_in_the_round()
        self.assertIn(EARLIER_LANDED, n.section(self.page(), KEY2))
        self.board.lands_late("id-2", "comment and label")                 # the board's second write: the comment alone
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        text = self.page()
        block = n.section(text, KEY2)
        self.assertIn(u.REACHED_EARLIER, block)                            # the section is the new stay's: of an earlier press
        self.assertNotIn("did not reach", text)
        self.assertIn('name="kind" value="accept"', block)
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("after all", self.page(self.sign_in("carol")))
        u.take_the_label_off(self.board)                                   # another hand closes it: no section of a ticket that waits
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertEqual((text.count("after all"), text.count(REACHED)), (1, 1))       # the press stands for its round still: said as any press's
        self.assertNotIn("did not reach", text)

    def test_a_presser_who_was_away_throughout_is_not_told_on_his_return_that_the_comment_did_not_reach(self):
        held = self.applied()
        carol = self.sign_in("carol")
        self.clock.now = held.gave_up_at + 130
        self.page(carol)                                                    # another person's open settles it: landed, without its comment
        self.stands()
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)             # back in the round, and then the earlier press's comment lands
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        for _ in range(2):
            self.clock.forward(60)
            self.page(carol)
            self.fake.run_behind()
            self.board.lands_late("id-2", "comment and label")
        text = self.page()                                                  # his first page since the press
        self.assertNotIn("did not reach", text)
        self.assertNotIn("unsent drafts again", text)
        self.assertEqual(self.drafts(), [])

    def test_a_new_stay_s_press_does_not_carry_a_note_the_old_comment_holds(self):
        self.settled_by_the_open()
        self.board.lands_late("id-2", "comment and label")                 # landed late, and no read has seen it
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.board.rows_by_label["label-2"] = [n.tv.row(2, (n.L2,))]
        self.board.problems["comments"] = "x"                              # the reads behind the page do not see the comment
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.page()
        del self.board.problems["comments"]
        self.assertEqual([d.body for d in self.drafts()], ["rode with the accept"])
        self.press(ticket="id-2", kind="accept")
        sent = [one["body"] for one in self.writes() if one["call"] == "update_issue"]
        self.assertEqual(len([one for one in sent if "rode with the accept" in one]), 1)
        self.assertEqual(self.drafts(), [])

    def test_closed_later_the_remark_is_said_with_the_note_where_the_note_is_and_never_that_it_did_not_go_with_a_press(self):
        self.settled_by_the_open()
        self.fake.run_behind()
        closed = dict(self.board.issues["id-2"], status="done", completedAt="2026-12-02T10:00:00Z", updatedAt="2026-12-02T10:00:00Z")
        self.board.issues["id-2"] = closed
        self.board.rows_by_status = {"done": [closed]}
        self.clock.forward(60)
        for archive in (False, True):          # under the notes on tickets that are no longer waiting until the Archive is read; then in it
            path = "/?tab=p-p1&sub=archive" if archive else "/"
            # W-J19: a board shown reads the closed list too: "until the Archive is read" is a list not read again since the ticket closed
            if archive:
                self.board.problems.pop("closed_tickets", None)
                self.clock.forward(archive_rules.LIST_EVERY_S)          # the list due again
            else:
                self.board.problems["closed_tickets"] = "the closed list is not read in this test"
            self.page(path=path)
            self.fake.run_behind()
            text = self.page(path=path)
            self.assertNotIn('id="acts-%s"' % KEY2, text)                   # the pressed section ended: the ticket is closed
            block = n.section(text, "a-ACM-2" if archive else "orphans")
            self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, block)
            self.assertIn("rode with the accept", block)
            self.assertNotIn(DID_NOT_GO, block)


# What a press's record ends with is kept in the store: a row written by an earlier version is read by these words, as they were written.
STOOD = "; the ticket stood as the press sets it"
NOT_SEEN = "; the ticket itself was not in hand to see how it stood"


class CarriedOverTest(Applied):
    def kept(self, state, answer_end):
        """A store an earlier version wrote: the press settled as one whose comment did not reach the ticket, its answer ending so. It has
        no `outcome` column (W-J2): reopened, the row is carried over by the words it was written with."""
        held = self.applied()
        store = self.registry_store()
        at = held.gave_up_at + 130
        with sqlite3.connect(store.path) as conn:
            conn.execute("update presses set state = ?, given_back_at = ?, unsent_at = ?, answer = ? where id = ?",
                         (state, at, at, held.answer + "; settled by a read: " + settle.NO_COMMENT + answer_end, held.id))
            conn.execute("alter table presses drop column outcome")              # as a file made before W-J2
        self.clock.now = held.gave_up_at + 200
        self.assertEqual(Store(store.path).latest_press("id-2", "2").state, state)
        self.board.rows_by_label["label-3"] = [dict(self.board.issues["id-2"])]          # a read with the ticket in hand, standing so
        self.page()
        self.run_steps("board", "runs", "accepted")
        return self.page()

    def carried(self, answer_end):
        """A store written before W-H16: the press recorded the W-H15 way (superseded, its notes given back)."""
        text = self.kept("superseded", answer_end)
        self.assertNotIn(PRESSED, text)
        self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True)      # its read has the ticket in hand too
        self.assertEqual(self.row("id-2", "2").state, "superseded")
        return text

    def test_a_press_the_earlier_version_said_itself_landed_is_not_judged_again(self):
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, n.section(self.carried(STOOD), "orphans"))

    def test_a_press_the_earlier_version_recorded_in_the_generic_form_is_not_upgraded(self):
        self.assertIn(u.NOT_SENT + ", so " + NOTES_BACK, n.section(self.carried(""), "orphans"))

    def test_a_row_this_item_wrote_as_landed_is_read_as_landed_by_the_words_it_was_written_with(self):
        block = n.section(self.kept("done", STOOD), KEY2)
        self.assertIn(PRESSED, block)
        self.assertIn(LANDED_ITSELF + ", so " + NOTES_BACK, block)
        self.assertNotIn("reached ACM-2 after all", block)

    def test_a_row_this_item_wrote_from_the_lists_alone_is_upgraded_by_the_words_it_was_written_with(self):
        self.assertIn(PRESSED, n.section(self.kept("superseded", NOT_SEEN), KEY2))
        self.stands()
