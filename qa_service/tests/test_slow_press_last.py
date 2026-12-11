"""W-H4, retry 2: what the reviewer and QA found after the second round. Fake board, fake clock; nothing sleeps."""
import json

import helpers
import test_notes_presses as n
from test_slow_press import KEYS, NEVER, Slow, count_pressed
from qa import comments, fresh, presses, settle
from qa.answer import Answer


class CommentWithNoIdTest(Slow):
    """R7: a comment row with no usable id is never the press's own, however alike."""

    def test_an_identical_comment_with_no_id_or_an_id_that_is_not_a_string_does_not_settle_the_press(self):
        for bad in ({}, {"id": 7}, {"id": None}, {"id": ""}):
            with self.subTest(bad=bad):
                self.setUp()
                self.page()
                self.save(note="carried")
                self.slow(NEVER, NEVER)
                self.press()
                body = self.writes()[0]["body"]
                self.board.comments_by_issue["id-1"].append(dict({"body": body, "createdAt": "2027-01-15T07:59:30Z", "authorType": "user"}, **bad))
                self.clock.forward(10)
                self.section_now()
                self.assertEqual(self.row().state, "unconfirmed")
                self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_the_rule_itself(self):
        body = "QA complete\n\nBy: alice\nDeployed commit: abc\n"
        closing = ["By: alice", "Deployed commit: abc"]
        self.assertTrue(comments.press_comment_found([{"id": "c1", "body": body}], "QA complete", closing, []))
        for row in ({"body": body}, {"id": 3, "body": body}, {"id": "", "body": body}):
            self.assertFalse(comments.press_comment_found([row], "QA complete", closing, []), row)


class LateCommentIsNotedTest(Slow):
    """R2: a press given back whose comment lands late, with the rest never following, is noted as seen on every path that finds
    it while the label is on, so Finish is offered ten minutes on."""

    def given_back_then_comment(self):
        self.page()
        self.save(note="carried")
        self.slow(160, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.clock.forward(19)                                       # 170 s after the update was sent: the comment is there

    def check_finish_offered(self):
        row = self.row()
        self.assertEqual(row.state, "done")
        self.assertIsNotNone(row.comment_seen_at)
        self.assertEqual(row.comment_seen_at, self.clock.now)
        self.clock.forward(1800)
        self.assertIn("Finish this press", n.section(self.page(), KEYS))

    def test_the_board_step(self):
        self.given_back_then_comment()
        self.page()
        self.fake.run_behind()
        self.check_finish_offered()

    def test_the_poll(self):
        self.given_back_then_comment()
        self.section_now(held=False)
        self.check_finish_offered()

    def test_notify_s_check(self):
        self.given_back_then_comment()
        self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.check_finish_offered()

    def test_the_next_press(self):
        self.given_back_then_comment()
        self.assertIn("did land after all", self.press().text)
        self.check_finish_offered()


import test_slow_press_retry as retry

FINISH_PARAGRAPH = "recorded the comment of this press but did not finish the rest"


class FinishCase(Slow):
    stuck, finish, section_text = retry.FinishThisPressTest.stuck, retry.FinishThisPressTest.finish, retry.FinishThisPressTest.section_text

    def seen(self):
        return self.registry_store().live_press("id-1", "1").comment_seen_at


class FinishOnAnotherStayTest(FinishCase):
    """R1: a finish for a row whose stay is not the ticket's current one is refused in words, and nothing is sent."""

    def test_a_stale_tab_s_finish_after_the_ticket_came_back_into_the_round_sends_nothing(self):
        self.page()
        self.slow(10, 40)                                          # the comment at 10 s, the rest at 40 s
        self.press()
        row = self.row()
        self.assertEqual((row.state, row.comment_seen_at is not None), ("done", True))
        self.clock.now = row.pressed_at + 41
        self.board._tick()                                         # the rest is applied at 40 s
        self.assertNotIn("fdr_qa_1", [one["name"] for one in self.board.issues["id-1"]["labels"]])
        self.clock.now = row.pressed_at + 1800                     # blocked in round one again: a new stay
        later = "2027-01-15T08:29:00Z"
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        self.board.rows_by_label["label-1"] = [dict(n.tv.row(1, (n.L1,)), blockedTransitionAt=later, updatedAt=later)]
        self.page()
        self.fake.run_behind()
        text = n.section(self.page(), KEYS)
        self.assertIn('name="kind" value="complete"', text)        # the ordinary press, not Finish
        self.assertNotIn("Finish this press", text)
        updates = self.board.count("update_issue")
        said = self.post("/finish", ticket="id-1", round="1", inplace=True).text
        self.assertIn("came back into this round", said)
        self.assertIn("Nothing was sent.", said)
        self.assertEqual(self.board.count("update_issue"), updates)
        self.assertEqual(json.loads(self.registry_store().latest_press("id-1", "1").finishes), [])

    def test_the_fresh_read_showing_a_new_stay_refuses_it_too_when_the_kept_list_is_older(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        later = "2027-01-15T08:09:00Z"                             # blocked again after the press, the list not yet read again
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        updates = self.board.count("update_issue")
        said = self.finish().text
        self.assertIn("came back into this round", said)
        self.assertEqual(self.board.count("update_issue"), updates)


class AfterAFinishTest(FinishCase):
    """Q1: once a finish is answered usable, or a read finds the label gone, the section is the ordinary settled one at once."""

    def check_clean(self, text):
        self.assertNotIn("Finish this press", text)
        self.assertNotIn(FINISH_PARAGRAPH, text)
        self.assertNotIn("has not yet applied the label change", text)
        self.assertIn("This round cannot be pressed again", text)

    def test_a_finish_the_board_answered(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.slow = (0, 1)
        said = self.finish().text
        self.assertIn("Finished", said)
        self.check_clean(said)
        self.check_clean(self.section_text(KEYS))

    def test_the_board_finished_it_by_itself(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)            # the label went by itself; the kept list still has the ticket
        said = self.finish().text
        self.assertIn("no longer carries fdr_qa_1", said)
        self.check_clean(said)
        self.check_clean(self.section_text(KEYS))

    def test_where_it_is_after_a_finish_is_never_from_a_read_made_before_the_hand_over(self):
        self.stuck()
        self.clock.now = self.seen() + 300
        self.page()
        self.fake.run_behind()                                      # the runs are read while only the comment is on the ticket
        self.clock.now = self.seen() + 600
        self.page()
        self.board.slow = (0, 1)
        for text in (self.finish().text, self.section_text(KEYS)):
            self.check_clean(text)
            self.assertNotIn("nobody was working", text)
            self.assertNotIn("Handed on", text)
            self.assertIn("Where it is now is being read.", text)

    def test_a_finish_with_no_answer_but_the_label_gone_afterwards(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        def lost(issue_id, **fields):                               # applied, and the answer lost
            self.board.issues[issue_id] = n.fresh(1, n.OTHER)
            return Answer(problem="updating the ticket could not be done: the board did not answer within 30 seconds", unknown=True,
                          cause="no answer after 30 s")
        self.board.update_issue = lost
        said = self.finish().text
        self.check_clean(said)
        self.check_clean(self.section_text(KEYS))
        self.clock.forward(200)                                     # and not offered again once the two minutes are over
        self.check_clean(self.section_text(KEYS))


class CommentOnlyLineTest(FinishCase):
    """Q2: while only the comment is on the ticket, the "where it is" line says so, never that it was handed on."""

    def test_at_one_and_five_minutes_and_then_with_finish_offered(self):
        self.stuck()
        seen = self.seen()
        for minutes in (1, 5):
            self.clock.now = seen + 60 * minutes
            self.page()
            self.fake.run_behind()
            text = n.section(self.page(), KEYS)
            self.assertNotIn("Handed on", text)
            self.assertIn("The comment of this press is on ACM-1, but the board has not yet applied the label change and the hand-over", text)
            self.assertIn("If that is still so ten minutes after the comment appeared, Finish this press will be offered here", text)
            self.assertNotIn("Finish this press</button>", text)
        self.clock.now = seen + 600
        text = n.section(self.page(), KEYS)
        self.assertIn("has not yet applied the label change", text)
        self.assertNotIn("will be offered here", text)
        self.assertIn("Finish this press</button>", text)


class FinishWordsTest(FinishCase):
    """Q3, the finish: a refusal says the board refused it, in plain words, the status after them; one with no answer says why the
    button is gone for two minutes."""

    def test_a_refused_finish(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 422: labels are wrong", status=422)
        said = self.finish().text
        self.assertIn('The board refused the finish: it said &#34;labels are wrong&#34; (HTTP 422). The press stays as it was', said.replace("&quot;", "&#34;"))
        self.assertNotIn("Nothing was sent", said)

    def test_a_refusal_with_no_words_of_the_board(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 409", status=409)
        self.assertIn("The board refused the finish: it gave no reason (HTTP 409). The press stays as it was", self.finish().text)

    def test_a_finish_with_no_answer_says_why_the_button_is_gone_for_two_minutes(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.slow = (0, NEVER)
        said = self.finish().text
        self.assertNotIn("Finish this press</button>", said)
        why = "A finish of this press was sent"
        self.assertIn(why, said)
        self.assertEqual(said.lower().count("the board did not answer"), 1)
        self.assertEqual(said.count("may still be applied"), 1)
        self.clock.forward(60)
        text = self.section_text(KEYS)
        self.assertIn(why, text)
        self.assertIn("offered here again two minutes after it was sent", text)
        self.assertNotIn("Finish this press</button>", text)
        self.clock.forward(61)
        self.assertIn("Finish this press</button>", self.section_text(KEYS))


class DeadBoardOnOpenTest(Slow):
    """R3: opening the page settles held presses inside ONE 2-second budget; a read that failed counts as an attempt, so a dead board
    is asked at most once per fresh.TICKET_FLOOR_S per held press, whoever opens the page."""

    def three_held(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press("id-1", "complete")
        self.press("id-2", "accept")
        self.press("id-20", "write")
        self.assertEqual([self.row(t, r).state for t, r in (("id-1", "1"), ("id-2", "2"), ("id-20", "planning"))], ["unconfirmed"] * 3)
        self.clock.forward(10)
        self.board.dead = True
        self.board.calls.clear()
        self.board.dead_reads.clear()

    def reads(self):
        return [one for one in self.board.calls if one[0] in ("issue", "comments")]

    def test_one_open_takes_the_two_second_budget_and_makes_one_read(self):
        self.three_held()
        began = self.clock.now
        self.page()
        self.assertEqual(self.clock.now - began, 2)
        self.assertEqual(len(self.reads()), 1)

    def test_a_non_presser_s_open_is_bounded_the_same(self):
        self.three_held()
        bob = self.sign_in("bob")
        self.board.calls.clear()
        began = self.clock.now
        self.page(bob)
        self.assertEqual(self.clock.now - began, 2)
        self.assertEqual(len(self.reads()), 1)

    def test_opens_one_after_another_ask_each_held_press_at_most_once_in_five_seconds(self):
        self.three_held()
        bob = self.sign_in("bob")
        for number in range(12):                               # an open every second or so, by two people
            self.page(bob if number % 2 else None)
            self.clock.forward(1)
        by_ticket = {}
        for at, ticket in self.board.dead_reads:
            by_ticket.setdefault(ticket, []).append(at)
        self.assertEqual(sorted(by_ticket), ["id-1", "id-2", "id-20"])        # each held press gets its turn
        for ticket, times in by_ticket.items():
            gaps = [later - earlier for earlier, later in zip(times, times[1:])]
            self.assertTrue(all(gap >= fresh.TICKET_FLOOR_S for gap in gaps), (ticket, times))

    def test_a_poll_whose_read_failed_counts_as_the_attempt(self):
        self.three_held()
        self.section_now()                                     # the read takes the whole 5 s and fails
        self.assertEqual(len(self.reads()), 1)
        self.clock.forward(1)                                  # 6 s after the poll began, 1 s after its read ended
        self.section_now()
        self.assertEqual(len(self.reads()), 1)
        self.clock.forward(5)
        self.section_now()
        self.assertEqual(len(self.reads()), 2)


class WordsTest(Slow):
    """Q3 and Q4: each sentence once, and true while the press is held."""

    def test_a_reload_without_script_that_settles_a_held_press_says_the_ordinary_result_once_with_the_note(self):
        self.page()
        self.save(note="carried")
        self.slow(55, 60)
        self.press()
        self.clock.forward(35)                                     # landed; no board step has run
        text = n.section(self.page(), KEYS)
        self.assertEqual(self.row().state, "done")
        self.assertEqual(helpers.no_card_copy(text).count("Sent, with your note."), 1)
        self.assertIn("QA complete posted on ACM-1", text)
        self.assertNotIn("Sent, with your note.", n.section(self.page(), KEYS))       # once
        carol = self.sign_in("carol")
        self.assertNotIn("Sent, with your note.", n.section(carol.get("/", n.HOST).text, KEYS))

    def test_another_presser_s_reload_does_not_take_the_presser_s_sentence(self):
        self.page()
        self.save(note="carried")
        self.slow(55, 60)
        self.press()
        self.clock.forward(35)
        carol = self.sign_in("carol")
        self.assertNotIn("Sent, with your note.", n.section(carol.get("/", n.HOST).text, KEYS))
        self.assertEqual(self.row().state, "done")
        self.assertIn("Sent, with your note.", n.section(self.page(), KEYS))

    def test_the_held_press_s_own_answer_says_the_board_s_sentence_once(self):
        self.page()
        self.slow(NEVER, NEVER)
        text = self.press().text
        self.assertEqual(text.count("The board did not answer in 30 seconds."), 1)
        self.assertEqual(text.count("still had the fdr_qa_1 label"), 1)

    def test_with_script_the_given_back_sentence_is_said_once(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        text = self.section_now()
        self.assertEqual(helpers.no_card_copy(text).count("showed no sign"), 1)
        self.assertIn('name="kind" value="complete"', text)
        self.assertEqual(n.section(self.page(), KEYS).count("showed no sign"), 1)          # and a reload still says why

    def test_notify_during_a_hold_does_not_say_the_notes_are_in_its_comment(self):
        self.page()
        self.save(note="carried")
        self.slow(60, 70)
        self.press()
        said = self.post("/notify", ticket="id-1", round="1", inplace=True).text
        self.assertNotIn("are in its comment", said)
        self.assertNotIn("went with it, in its comment", said)
        self.assertIn("will be on the ticket, in its comment, if it lands", said)
        new = self.post("/notify", ticket="id-1", round="1", note="a new thought", inplace=True).text
        self.assertNotIn("are in its comment", new)
        self.assertIn("will be on the ticket, in its comment, if it lands", new)


class GuardedRulesTest(FinishCase):
    """R6: rules the suite did not guard; each test fails against the named mutation."""

    def test_the_real_board_sends_a_finish_with_no_comment_key_and_a_press_with_one(self):
        from qa.answer import Deadline
        from qa.board_http import HttpBoard
        from qa.fakes.transport import FakeTransport
        from qa.transport import Reply
        transport = FakeTransport()
        transport.write_replies[("PATCH", "https://board.example.test/api/issues/i1")] = Reply(200, json.dumps({"id": "i1"}))
        board = HttpBoard("https://board.example.test/api/", "acme", "k" * 20, transport, Deadline(30, helpers.Clock()), 5, [])
        board.update_issue("i1", label_ids=["a"], assignee_agent_id="ag", status="in_progress")              # as _finish_locked sends it
        board.update_issue("i1", comment="QA complete\n", label_ids=["a"], assignee_agent_id="ag", status="in_progress")
        finish, press = (json.loads(one[3]) for one in transport.writes)
        self.assertEqual(sorted(finish), ["assigneeAgentId", "labelIds", "status"])
        self.assertEqual(sorted(press), ["assigneeAgentId", "comment", "labelIds", "status"])

    def held_with_the_comment_after_the_re_read(self):
        self.page()
        self.slow(55, NEVER)                                       # the press's own re-read, at 30 s, does not find it
        self.press()
        self.assertEqual(self.row().state, "unconfirmed")

    def test_the_poll_notes_the_comment_s_first_sighting(self):
        self.held_with_the_comment_after_the_re_read()
        self.clock.forward(26)
        self.section_now()
        self.assertEqual((self.row().state, self.row().comment_seen_at), ("done", self.clock.now))

    def test_the_board_step_notes_the_comment_s_first_sighting(self):
        self.held_with_the_comment_after_the_re_read()
        self.clock.forward(24)
        self.section_now()                                         # a read before the comment: the page's own read is now throttled
        self.clock.forward(2)
        self.page()
        self.assertEqual(self.row().state, "unconfirmed")
        self.fake.run_behind()
        self.assertEqual(self.row().state, "done")
        self.assertIsNotNone(self.row().comment_seen_at)

    def test_the_first_sighting_is_never_moved_later(self):
        store = self.registry_store()
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=1.0, commit="")
        store.mark_comment_seen(pid, 10.0)
        store.mark_comment_seen(pid, 20.0)
        self.assertEqual(store.latest_press("id-1", "1").comment_seen_at, 10.0)

    def test_a_second_finish_within_two_minutes_of_one_with_no_answer_sends_nothing(self):
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        self.board.slow = (0, NEVER)
        self.finish()
        updates = self.board.count("update_issue")
        self.clock.forward(60)
        said = self.finish().text
        self.assertIn("sent a moment ago", said)
        self.assertEqual(self.board.count("update_issue"), updates)

    def test_finish_takes_its_own_ticket_s_lock(self):
        import types
        from qa.handlers import section as handler_section
        self.stuck()
        self.clock.now = self.seen() + 600
        self.page()
        project = self.app.registry._projects["alpha"]
        lock = handler_section.ticket_lock(types.SimpleNamespace(project=project), "id-1")
        lock.acquire()
        handler_section.LOCK_WAIT_S = 0.05
        updates = self.board.count("update_issue")
        try:
            said = self.finish().text
        finally:
            handler_section.LOCK_WAIT_S = 5
            lock.release()
        self.assertIn("in progress", said)
        self.assertEqual(self.board.count("update_issue"), updates)

    def test_a_note_that_rode_in_a_held_press_cannot_be_deleted_through_a_ticket_no_list_holds(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        note_id = self.drafts()[0].id
        said = self.post("/note", ticket="id-nowhere", round="1", do="delete", note_id=str(note_id), inplace=True).text
        self.assertIn("went with a press the board has not answered", said)
        self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_a_late_comment_after_the_ticket_came_back_into_the_round_is_no_landing(self):
        self.page()
        self.save(note="carried")
        self.slow(160, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.clock.forward(19)                                     # the comment is there now
        later = "2027-01-15T08:03:00Z"                             # and the ticket was blocked in the round again after the press
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        said = self.post("/notify", ticket="id-1", round="1", inplace=True).text
        self.assertNotIn("did land after all", said)
        self.assertEqual(self.row().state, "superseded")

    def test_a_late_comment_after_the_ticket_left_and_came_back_is_no_landing_with_no_blocked_time_to_say_so(self):
        """The stays the store keeps say it (a later stay than the press's, qa/stays.py): the row need not."""
        again, held = dict(self.board.rows_by_label["label-1"][0]), dict(self.board.issues["id-1"])
        self.page()
        self.slow(600, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.board.rows_by_label["label-1"] = [n.tv.row(7, (n.L1,))]   # it left the round by another hand
        self.board.issues["id-1"] = dict(held, labels=[n.OTHER], labelIds=["label-9"])
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.board.rows_by_label["label-1"] = [again]                  # and came back: another stay
        self.board.issues["id-1"] = held
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.clock.now = self.row().pressed_at + 601                   # the comment of the press that was given back is there now
        self.page()
        self.fake.run_behind()
        said = self.post("/notify", ticket="id-1", round="1", inplace=True).text
        self.assertNotIn("did land after all", said)
        self.assertEqual(self.row().state, "superseded")

    def test_while_only_the_comment_is_there_the_section_says_so_once(self):
        self.page()
        self.slow(5, NEVER)
        text = self.press().text                                   # the press's own re-read finds the comment
        self.assertEqual(text.count("the label change and the hand-over"), 1)
        self.setUp()
        self.page()
        self.slow(55, NEVER)
        self.press()
        self.clock.forward(26)
        text = self.section_now()                                  # the poll finds it
        self.assertIn("QA complete is on ACM-1", text)
        self.assertEqual(text.count("the label change and the hand-over"), 1)


# Every stay test again on blocked rows (W-H10).
globals().update(n.on_a_blocked_row(CommentWithNoIdTest, LateCommentIsNotedTest, FinishOnAnotherStayTest, AfterAFinishTest, CommentOnlyLineTest, FinishWordsTest, DeadBoardOnOpenTest, WordsTest, GuardedRulesTest))
