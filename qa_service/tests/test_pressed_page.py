"""A pressed ticket keeps its section and says where it is; the carried concerns of the press states. Through the WSGI
app against the fake board. Every value is made up; nothing opens a connection."""
import datetime
import re

import helpers
import test_view_page as tv
from qa import pressed
from qa.fresh import LISTS_FLOOR_S
from qa.answer import Answer
from test_notes_presses import on_a_blocked_row, Case, OTHER, fresh, prow, section, user_comment


def iso(at):
    return datetime.datetime.utcfromtimestamp(at).strftime("%Y-%m-%dT%H:%M:%SZ")


class PressedCase(Case):
    def run_row(self, n, issue="id-1", status="queued", agent="a-ref", created=None, started=None):
        now = self.clock.now
        return {"id": "run-%d" % n, "issueId": issue, "agentId": agent, "status": status,
                "createdAt": iso(created if created is not None else now - 60), "startedAt": iso(started) if started else None,
                "finishedAt": None}

    def press(self, ticket="id-1", kind="complete", **fields):
        self.page()
        return self.post("/press", ticket=ticket, kind=kind, inplace=True, **fields)

    def applied(self):
        """The board has done the press: the ticket no longer carries fdr_qa_1."""
        self.board.rows_by_label["label-1"] = []

    def refresh(self, seconds=30):
        self.clock.forward(seconds)
        self.page()
        self.fake.run_behind()
        return self.page()

    def place(self, text, key="t-ACM-1"):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", section(text, key)))


class SectionStaysTest(PressedCase):
    def test_the_answer_to_a_press_says_where_it_is_is_being_read(self):
        response = self.press()
        self.assertIn("is being read", response.text)
        self.assertIn('data-qa-pending="1"', response.text)

    def test_the_page_never_reads_the_runs_in_the_request(self):
        self.press()
        self.fake.run_behind()           # what the earlier page loads scheduled
        self.board.calls.clear()
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under an open's read (W-J8)
        self.page()
        self.assertEqual(self.board.count("runs"), 0)
        self.fake.run_behind()
        self.assertEqual(self.board.count("runs"), 1)

    def test_after_the_label_is_gone_the_section_stays_with_its_head_and_no_note_box_and_no_button(self):
        self.press()
        self.applied()
        self.board.run_rows = [self.run_row(1)]
        text = self.refresh()
        article = re.search(r'<article[^>]*>(?:(?!</article>).)*id="acts-t-ACM-1".*?</article>', text, re.S).group(0)
        self.assertIn("ACM-1", article)
        self.assertIn(">App<", article)
        self.assertIn("Ticket 1", article)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', article)
        self.assertNotIn('name="note"', article)
        self.assertNotIn('name="kind"', article)
        self.assertIn("pressed by alice", article)
        self.assertLess(text.index("acts-t-ACM-1"), text.index("What was tested"))

    def test_queued_says_for_whom_and_how_many_runs_are_ahead_and_how_old_the_read_is(self):
        self.press()
        self.applied()
        self.board.run_rows = [self.run_row(1, "id-9", status="running", started=self.clock.now - 500, created=self.clock.now - 500),
                               self.run_row(2, "id-1")]
        words = self.place(self.refresh(), "t-ACM-1")
        self.assertIn("Waiting for FW_Refactor_Developer, 1 run ahead, as of", words)
        self.assertIn("as of less than a minute ago", words)
        self.clock.forward(5 * 60)
        self.assertIn("as of 5 minutes ago", self.place(self.page()))

    def test_running_says_for_how_many_minutes(self):
        self.press()
        self.applied()
        self.board.run_rows = [self.run_row(1, status="running", started=self.clock.now + 30 - 12 * 60, created=self.clock.now - 700)]
        self.assertIn("Being worked on by FW_Refactor_Developer for 12 minutes, as of", self.place(self.refresh()))

    def test_nobody_on_it_is_said_in_plain_words_with_the_link_but_only_after_the_few_minutes(self):
        self.press()
        self.applied()
        self.board.run_rows = []
        self.assertIn("waiting to be picked up", self.place(self.refresh(30)))
        words = self.place(self.refresh(pressed.NOBODY_AFTER_S))
        self.assertIn("Nobody is working on this ticket", words)
        self.assertIn("something has gone wrong", words)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', section(self.page(), "t-ACM-1"))

    def test_a_busy_board_whose_recent_runs_do_not_reach_the_press_says_not_known_with_the_link_never_nobody(self):
        self.press()
        self.applied()
        stamp = lambda n: self.clock.now + 30 + n      # noqa: E731  (all newer than the press)
        self.board.run_rows = [self.run_row(n, "id-other", status="succeeded", created=stamp(n)) for n in range(pressed.RUNS_LIMIT + 20)]
        words = self.place(self.refresh(pressed.NOBODY_AFTER_S))
        self.assertIn("do not reach back to when this was pressed", words)
        self.assertIn("cannot be told", words)
        self.assertNotIn("Nobody is working", words)
        self.assertNotIn("something has gone wrong", words)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', section(self.page(), "t-ACM-1"))
        # the same press with the whole history in the read is nobody
        self.board.run_rows = self.board.run_rows[:5]
        self.assertIn("Nobody is working on this ticket", self.place(self.refresh(30)))

    def test_a_read_that_failed_is_one_sentence_in_the_section_and_the_rest_of_the_page_is_there(self):
        self.press()
        self.applied()
        self.board.problems["runs"] = "reading the board's runs could not be done: the board did not answer"
        text = self.refresh()
        self.assertIn("could not be read", self.place(text))
        self.assertIn("did not answer", self.place(text))
        self.assertIn("ACM-2", text)

    def test_it_ends_when_the_ticket_carries_a_label_again_and_is_an_ordinary_section_for_the_new_round(self):
        self.press()
        self.applied()
        self.refresh()
        self.assertEqual(self.page().count('id="acts-t-ACM-1"'), 1)
        self.board.rows_by_label["label-2"].append(tv.row(1, (tv.L2,), updatedAt="2026-12-05T10:00:00Z"))
        text = self.refresh()
        self.assertEqual(text.count('id="acts-t-ACM-1"'), 1)
        self.assertIn('name="note"', section(text, "t-ACM-1"))
        self.assertIn("Final accept", text)

    def test_it_ends_after_the_bound_and_when_the_ticket_is_found_closed(self):
        self.press()
        self.applied()
        self.assertIn('id="acts-t-ACM-1"', self.refresh())
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="done")
        self.assertNotIn('id="acts-t-ACM-1"', self.refresh())

    def test_it_ends_after_the_bound(self):
        self.press()
        self.applied()
        self.assertIn('id="acts-t-ACM-1"', self.refresh())
        self.assertNotIn('id="acts-t-ACM-1"', self.refresh(pressed.PRESSED_KEPT_S))

    def test_a_planning_press_keeps_its_section_too(self):
        self.press(ticket="id-20", kind="write")
        self.board.rows_by_label["label-4"] = []
        text = self.refresh()
        self.assertIn('id="acts-t-ACM-20"', text)
        self.assertIn("Write the ticket", section(text, "t-ACM-20"))
        self.assertNotIn('name="kind"', section(text, "t-ACM-20"))

    def test_a_signed_in_user_who_is_not_a_presser_sees_the_place_but_no_form(self):
        self.press()
        self.applied()
        bob = self.sign_in("bob")
        self.refresh()
        text = self.page(bob)
        self.assertIn('id="acts-t-ACM-1"', text)
        self.assertNotIn('name="note"', section(text, "t-ACM-1"))


class DraftWayOutTest(PressedCase):
    def late_note(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete", stay="0")
        late = self.post("/press", ticket="id-1", kind="complete", stay="0", note="a late thought", inplace=True)
        self.applied()
        return late

    def test_a_note_typed_with_a_press_refused_as_stale_is_shown_under_the_pressed_section_with_the_reason(self):
        self.assertIn("already been pressed", self.late_note().text)
        words = self.place(self.refresh())
        self.assertIn("a late thought", words)
        self.assertIn("already pressed", words)
        self.assertIn("Notify the team (1)", words)
        self.assertNotIn("A note on ACM-1", section(self.page(), "t-ACM-1"))         # no new note box: only what was left over
        self.assertNotIn("Save note", section(self.page(), "t-ACM-1"))

    def test_it_can_be_sent_as_a_qa_notes_comment_on_that_ticket(self):
        self.late_note()
        self.refresh()
        before = len(self.writes())
        self.post("/notify", ticket="id-1", round="1")
        sent = self.writes()[before:]
        self.assertEqual([w["call"] for w in sent], ["add_comment"])
        self.assertTrue(sent[0]["body"].startswith("QA notes\n"))
        self.assertIn("a late thought", sent[0]["body"])
        self.assertEqual(self.drafts(), [])

    def test_it_can_be_deleted(self):
        self.late_note()
        self.refresh()
        draft = self.drafts()[0]
        self.post("/note", ticket="id-1", round="1", note_id=str(draft.id), do="delete")
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("a late thought", self.page())


class HeldPressTest(PressedCase):
    def lost(self):
        self.page()
        self.board.write_lost.add("update_issue")             # nothing reached the board: held
        return self.post("/press", ticket="id-1", kind="complete", inplace=True)

    def test_during_the_hold_the_section_keeps_its_note_box_and_save_note_but_not_the_press_button(self):
        self.lost()
        text = section(self.page(), "t-ACM-1")
        self.assertIn('name="note"', text)
        self.assertIn("Save note", text)
        self.assertNotIn('name="kind"', text)

    def test_the_hold_is_said_once_and_there_is_no_stray_space_before_a_full_stop(self):
        response = self.lost()
        self.assertEqual(helpers.no_card_copy(response.text).count("Do not press again"), 1)         # once: in the held section, not also in the sentence above it
        again = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(helpers.no_card_copy(again.text).count("Do not press again"), 1)
        self.assertNotRegex(re.sub(r"<[^>]+>", "", again.text), r"\w \.")
        self.assertNotRegex(re.sub(r"<[^>]+>", "", self.page()), r"ACM-1 \.")


class FiveHundredTest(PressedCase):
    def five_hundred(self, landed):
        self.page()
        self.save(note="carried")
        def update(ticket, **fields):
            self.board.writes.append(dict(call="update_issue", ticket=ticket, body=fields.get("comment", ""), labels=fields.get("label_ids"),
                                          assignee=fields.get("assignee_agent_id"), status=fields.get("status")))
            if landed:                     # the board did all of it before it failed (W-H15: named)
                self.board.lands_late(ticket, "comment and label")
            return Answer(problem="updating the ticket could not be done: the board answered HTTP 500", status=500)
        self.board.update_issue = update
        real, reads = self.board.issue, []

        def issue(issue_id):
            reads.append(1)
            return real(issue_id)
        self.board.issue = issue
        return self.post("/press", ticket="id-1", kind="complete", inplace=True), reads

    def test_a_500_to_a_press_is_read_again_and_when_the_label_is_gone_it_landed(self):
        response, reads = self.five_hundred(landed=True)
        self.assertEqual(len(reads), 2)
        self.assertNotIn("Nothing was sent", response.text)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")
        self.assertEqual(self.drafts(), [])

    def test_a_500_with_the_label_still_there_is_held_like_a_lost_answer_so_a_second_update_is_not_sent_blind(self):
        response, reads = self.five_hundred(landed=False)
        self.assertEqual(len(reads), 2)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "unconfirmed")
        self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_another_refusal_is_still_a_refusal(self):
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 409", status=409)
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("Nothing was sent", response.text)
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))


class UnknownIdTest(PressedCase):
    def test_a_refusal_over_an_id_the_board_does_not_know_drops_the_kept_ids_and_says_so(self):
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 422: unknown label", status=422)
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("looked up again", response.text)
        kept = self.registry_store().load_list()
        from qa.waiting import Snapshot
        snapshot = Snapshot.from_json(kept.body)
        self.assertEqual((snapshot.labels, snapshot.agents, snapshot.labels_at), ({}, {}, 0.0))
        self.board.calls.clear()
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 1)              # the next refresh asks for the labels again
        self.assertEqual(Snapshot.from_json(self.registry_store().load_list().body).labels["fdr_qa_1"], "label-1")

    def test_a_refusal_that_is_not_about_an_id_keeps_them(self):
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 409", status=409)
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertNotIn("looked up again", response.text)


class SectionOnlyTest(PressedCase):
    def test_one_section_is_answered_from_what_is_kept_and_nothing_is_read_from_the_board_beyond_the_runs(self):
        self.press()
        self.applied()
        self.refresh()
        self.fake.run_behind()
        self.board.calls.clear()
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under a section's read (W-J8)
        response = self.client.get("/section?key=t-ACM-1", tv.HOST)
        self.assertEqual(response.status, 200)
        self.assertTrue(response.text.lstrip().startswith('<div class="qa-acts" id="acts-t-ACM-1"'))
        self.assertNotIn("<html", response.text)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.fake.run_behind(), 1)                       # the runs step, queued behind it
        self.assertEqual(sorted({name for name, _ in self.board.calls}), ["issue", "runs"])

    def test_a_key_the_page_does_not_have_is_not_found_and_a_signed_out_request_is_sent_to_sign_in(self):
        self.page()
        self.assertEqual(self.client.get("/section?key=t-ACM-99", tv.HOST).status, 404)
        self.assertEqual(self.client.get("/section", tv.HOST).status, 404)
        import helpers
        other = helpers.Client(self.client.app)
        self.assertEqual(other.get("/section?key=t-ACM-1", tv.HOST).status, 303)

    def test_the_framed_form_keeps_the_marker_on_its_links(self):
        self.page()
        self.assertEqual(self.client.get("/section?key=t-ACM-1&frame=1", tv.HOST).status, 200)


class KeptDataIsNotRunForwardTest(PressedCase):
    """A duration or a present-tense state drawn from kept data is measured to when the data was READ, never to now."""

    def running(self):
        self.press()
        self.applied()
        self.board.run_rows = [self.run_row(1, status="running", started=self.clock.now + 30 - 4 * 60, created=self.clock.now - 700)]
        return self.place(self.refresh())                       # read now: the run is 4 minutes old

    def test_fresh_data_is_present_tense_and_does_not_grow_with_the_page_s_clock(self):
        words = self.running()
        self.assertIn("Being worked on by FW_Refactor_Developer for 4 minutes", words)
        self.clock.forward(100)
        self.assertIn("Being worked on by FW_Refactor_Developer for 4 minutes", self.place(self.page()))

    def test_the_exact_case_data_52_minutes_old_says_was_and_the_duration_to_when_it_was_read(self):
        self.running()
        self.clock.forward(52 * 60)
        words = self.place(self.page())                        # opened from data kept 52 minutes earlier
        self.assertIn("Was being worked on by FW_Refactor_Developer for 4 minutes, as of 52 minutes ago.", words)
        self.assertNotIn("Being worked on", words.replace("Was being worked on", ""))
        self.assertNotIn("56 minutes", words)

    def test_older_than_two_minutes_there_is_no_present_tense_claim_at_all(self):
        self.press()
        self.applied()
        self.board.run_rows = []
        self.refresh(30)
        self.clock.forward(pressed.RUNS_STALE_S + 1)
        words = self.place(self.page())
        self.assertIn("Last known", words)
        self.assertNotIn("Nobody is working", words)
        self.assertEqual(pressed.RUNS_STALE_S, 120)

    def test_a_ticket_waiting_is_measured_to_when_the_list_was_read(self):
        self.page()
        first = re.search(r"Waiting (?!for|tickets or)[^.<]*", self.page()).group(0)
        self.clock.forward(2 * 3600)
        later = re.search(r"Waiting (?!for|tickets or)[^.<]*", self.page()).group(0)
        self.assertTrue(later.startswith(first), (first, later))
        self.assertIn("as of 2 hours ago", later)


# Every stay test again on blocked rows (W-H10).
globals().update(on_a_blocked_row(SectionStaysTest, DraftWayOutTest, HeldPressTest, FiveHundredTest, UnknownIdTest, SectionOnlyTest, KeptDataIsNotRunForwardTest))
