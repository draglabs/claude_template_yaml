"""W-H4, second round: the comment sign by ids, wiring no test guarded, and what the reviewer and QA found when they lived through
the timelines. Fake board, fake clock."""
import json
import re

import helpers
import test_notes_presses as n
from test_slow_press import KEYS, NEVER, Slow, count_pressed
from qa import presses, settle
from qa.answer import Answer


class IdRuleTest(Slow):
    def test_an_older_comment_of_the_same_kind_is_never_the_new_press_s_even_forty_seconds_later(self):
        self.page()
        self.save(note="second press's note")
        self.press()                                                       # press 1 lands at once (the plain fake)
        first = self.writes()[0]["body"]
        self.board.comments_by_issue["id-1"].append({"id": "old-1", "body": first, "createdAt": "2027-01-15T07:59:30Z", "authorType": "user"})
        later = "2027-01-15T08:00:10Z"                                      # the ticket is blocked in the round again
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        self.board.rows_by_label["label-1"] = [dict(n.tv.row(1, (n.L1,)), blockedTransitionAt=later, updatedAt=later)]
        self.clock.forward(40)
        self.page()
        self.fake.run_behind()
        self.slow(NEVER, NEVER)
        self.save(note="kept for press 2")
        self.press()                                                       # press 2 never lands
        self.assertEqual(self.row().state, "unconfirmed")
        self.clock.now = self.row().gave_up_at + 125
        self.section_now()
        self.assertEqual(self.row().state, "superseded")                   # given back: press 1's comment did not count for it
        self.assertEqual([d.body for d in self.drafts()], ["kept for press 2"])

    def test_with_the_comments_unreadable_when_the_press_began_only_the_label_can_settle_it(self):
        self.page()
        real = self.board.comments
        self.board.comments = lambda *a, **k: Answer(problem="reading the comments on a ticket could not be done", cause="no answer after 5 s")
        self.slow(5, NEVER)
        self.press()
        self.board.comments = real
        self.assertEqual(self.row().seen_ids, "")
        self.assertEqual(self.row().state, "unconfirmed")                  # the comment is there, but there is no way to tell it from an old one
        self.clock.now = self.row().gave_up_at + 125
        self.section_now()
        self.assertEqual(self.row().state, "superseded")


class WiringTest(Slow):
    def test_the_comment_the_press_s_own_re_read_finds_settles_it_there_and_then(self):
        self.page()
        self.slow(5, NEVER)                                                # the comment is written at 5 s, the rest never
        response = self.press()
        self.assertEqual(self.row().state, "done")
        self.assertIn("its comment is on the ticket", response.text)
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_press_in_flight_now_is_left_alone_and_one_a_crash_left_is_settled(self):
        self.page()
        store = self.registry_store()
        pid = store.record_press(ticket="id-1", round="1", since=self.stay_of(1), kind="complete", username="alice", now=self.clock.now - 40, commit="")
        self.board.calls.clear()
        self.section_now()
        self.assertEqual([c for c in self.board.calls if c[0] in ("issue", "comments")], [])
        self.assertEqual(self.row().state, "inflight")
        self.clock.forward(10)                                             # 50 s old: more than the press and its reads can take
        self.section_now()
        self.assertGreaterEqual(self.board.count("issue"), 1)

    def test_the_sentence_of_how_it_ended_is_given_once_to_the_page_that_was_showing_the_hold_and_never_to_one_that_was_not(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)                    # the label is gone
        helpers.comment_lands(self.board)                                  # and the press's comment is on the ticket (W-H15)
        self.clock.forward(10)
        self.assertNotIn("posted on", self.section_now(held=False))
        self.assertEqual(self.row().state, "done")
        first = self.section_now(held=True)
        self.assertIn("Sent, with your note.", first)
        self.assertNotIn("posted on", self.section_now(held=True))        # not on every ask

    def test_the_sentence_is_not_given_to_another_presser(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)
        helpers.comment_lands(self.board)
        self.clock.forward(10)
        carol = self.sign_in("carol")
        text = carol.get("/section?key=%s&held=1" % KEYS, n.HOST).text
        self.assertNotIn("Sent, with your note", text)
        self.assertIn("Sent, with your note.", self.section_now(held=True))     # still there for the presser

    def test_the_polls_of_one_held_press_make_one_board_read_in_five_seconds_whoever_asks(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(6)
        self.board.calls.clear()
        for _ in range(50):
            self.section_now()
        self.assertEqual(self.board.count("issue"), 1)
        self.clock.forward(6)
        self.section_now()
        self.assertEqual(self.board.count("issue"), 2)


def posted_to(test, path, **fields):
    return test.post(path, inplace=True, **fields)


class CarriedNotesTest(Slow):
    def held(self):
        self.page()
        self.save(note="carried")
        self.slow(60, 70)
        return self.press()

    def draft_id(self):
        return self.drafts()[0].id

    def test_a_note_that_rode_in_the_update_is_shown_as_sent_with_the_press_and_cannot_be_changed_or_deleted(self):
        self.held()
        text = n.section(self.page(), KEYS)
        self.assertIn("Sent with this press", text)
        self.assertIn("carried", text)
        self.assertNotIn("Your draft, not sent", text)
        self.assertNotIn("Change this draft", text)
        self.assertNotIn("Delete this draft", text)

    def test_a_forged_change_or_delete_of_it_is_refused_in_words_and_the_text_is_kept(self):
        self.held()
        said = self.post("/note", ticket="id-1", round="1", do="update", note_id=str(self.draft_id()), note="carried AND MORE", inplace=True).text
        self.assertIn("went with a press the board has not answered", said)
        self.assertNotIn("has still gone nowhere", said)
        gone = self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(self.draft_id()), inplace=True).text
        self.assertIn("went with a press the board has not answered", gone)
        self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_a_note_typed_during_the_hold_is_a_new_draft_the_settle_never_deletes(self):
        self.held()
        self.save(note="written during the hold")
        self.assertEqual(len(self.drafts()), 2)
        self.clock.forward(65)
        text = self.section_now()
        self.assertEqual(self.row().state, "done")
        self.assertEqual([d.body for d in self.drafts()], ["written during the hold"])
        self.assertIn("Your draft, not sent", n.section(self.page(), KEYS))
        self.assertEqual(self.writes()[0]["body"].count("carried"), 1)

    def test_when_the_button_is_given_back_the_notes_are_ordinary_drafts_again(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(200)
        self.section_now()
        text = n.section(self.page(), KEYS)
        self.assertIn("Change this draft", text)
        self.assertIn("Delete this draft", text)
        self.assertNotIn("Sent with this press", text)

    def test_notify_during_the_hold_keeps_a_new_note_as_a_draft_and_says_when_it_can_be_sent(self):
        self.held()
        other = self.post("/notify", ticket="id-1", round="1", inplace=True).text
        self.assertIn("went with the press: they will be on the ticket, in its comment, if it lands", other)
        said = self.post("/notify", ticket="id-1", round="1", note="a new thought", inplace=True).text
        self.assertIn("will be there to send once the press settles", said)
        self.assertNotIn("could send them twice", said)
        self.assertEqual(sorted(d.body for d in self.drafts()), ["a new thought", "carried"])
        self.assertEqual(self.board.count("add_comment"), 0)


class GivenBackThenLandedTest(Slow):
    def given_back(self, comment_at, rest_at):
        self.page()
        self.save(note="carried")
        self.slow(comment_at, rest_at)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")

    def test_notify_after_the_button_came_back_and_the_press_landed_late_sends_nothing_and_records_it_done(self):
        self.given_back(160, 300)
        self.clock.forward(19)                                   # the comment is on the ticket, the labels are not yet
        self.board._tick()
        self.assertEqual(count_pressed(self.board), 1)
        said = self.post("/notify", ticket="id-1", round="1", inplace=True).text
        self.assertIn("did land after all: your notes are on the ticket already", said)
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.drafts(), [])

    def test_the_board_step_settles_a_given_back_press_whose_comment_is_found_label_on_or_gone(self):
        self.given_back(160, 300)
        self.clock.forward(150)                                  # labels applied too: the ticket has left the list
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.drafts(), [])
        self.assertNotIn("have not been sent", self.page())

    def test_the_section_poll_settles_it_too_when_the_comment_is_there_with_the_label_on(self):
        self.given_back(160, 300)
        self.clock.forward(19)
        self.section_now(held=False)
        self.assertEqual(self.row().state, "done")

    def test_the_first_press_landing_wholly_after_the_give_back_is_recorded_when_the_second_is_made(self):
        self.given_back(200, 250)
        self.clock.forward(120)
        self.board._tick()
        said = self.press().text
        self.assertIn("did land after all", said)
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_the_sentence_for_a_press_given_back_is_not_false_later(self):
        self.given_back(NEVER, NEVER)
        self.assertIn("showed no sign", self.page())
        self.assertNotIn("did not land", n.section(self.page(), KEYS))

    def test_giving_back_is_logged(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        with self.assertLogs("qa", level="WARNING") as logged:
            self.section_now()
        self.assertIn("press given back: kind=complete ticket=ACM-1 no sign after 121 s", "\n".join(logged.output))


class WordsAndReloadTest(Slow):
    def test_one_reload_of_the_page_settles_a_held_press_before_drawing_it(self):
        self.page()
        self.slow(55, 60)
        self.press()
        self.clock.forward(35)
        text = n.section(self.page(), KEYS)                   # no board step has run: the page's own read did it
        self.assertEqual(self.row().state, "done")
        self.assertNotIn("Do not press again", text)

    def test_one_reload_gives_the_button_back_with_the_reason_in_the_section(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        text = n.section(self.page(), KEYS)
        self.assertIn('name="kind" value="complete"', text)
        self.assertIn("showed no sign on the board two minutes after the service stopped waiting for it", text)

    def test_the_held_section_says_nothing_of_notes_when_there_were_none_nor_to_another_viewer(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.assertNotIn("went with it", n.section(self.page(), KEYS))
        self.page()
        self.board.label_ids["x"] = "x"
        self.save(note="n")
        carol = self.sign_in("carol")
        self.assertNotIn("went with it", n.section(carol.get("/", n.HOST).text, KEYS))

    def test_an_error_of_the_boards_own_is_not_said_to_be_no_answer(self):
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="x: the board answered HTTP 502", status=502, unknown=True)
        text = self.press().text
        self.assertIn("The board answered with an error of its own (HTTP 502).", text)
        self.assertNotIn("did not answer (HTTP 502)", text)
        self.assertEqual(self.row().answer.split(";")[0], "the update: HTTP 502")


class FinishThisPressTest(Slow):
    """The comment is on the ticket, the label never goes: after ten minutes one button finishes it, without the comment."""
    KINDS = (("complete", "id-1", {}), ("accept", "id-2", {}), ("accept_keep", "id-2", {"keep_flag": "yes"}),
             ("write", "id-20", {}), ("cut", "id-20", {}))

    def stuck(self, kind="complete", ticket="id-1", extra=None):
        if kind == "cut":
            self.board.comments_by_issue["id-20"].append(n.user_comment("Write the ticket", "2026-12-01T12:00:00Z"))
        self.page()
        self.slow(5, NEVER)                                       # the comment is written, the labels are never applied
        self.post("/press", ticket=ticket, kind="accept" if kind == "accept_keep" else kind, inplace=True, **(extra or {}))
        self.round = n.ROUNDS[kind]
        self.ticket = ticket
        return {"id-1": "t-ACM-1", "id-2": "t-ACM-2", "id-20": "t-ACM-20"}[ticket]

    def section_text(self, key):
        return n.section(self.page(), key)

    def finish(self, **fields):
        return self.post("/finish", ticket=self.ticket, round=self.round, inplace=True, **fields)

    def test_not_offered_at_nine_minutes_fifty_nine_and_offered_at_ten(self):
        key = self.stuck()
        seen = self.registry_store().live_press("id-1", "1").comment_seen_at
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")
        self.clock.now = seen + 599
        self.assertNotIn("Finish this press</button>", self.section_text(key))
        self.clock.now = seen + 600
        text = self.section_text(key)
        self.assertIn("Finish this press", text)
        self.assertIn("recorded the comment of this press but did not finish the rest", text)
        self.assertIn("https://board.example.test/ACM/issues/ACM-1", text)

    def test_never_offered_when_the_label_is_already_gone(self):
        key = self.stuck()
        seen = self.registry_store().live_press("id-1", "1").comment_seen_at
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)
        self.board.rows_by_label["label-1"] = []
        self.clock.now = seen + 700
        self.page()
        self.fake.run_behind()                                     # the list is read again: the ticket has left it
        self.assertNotIn("Finish this press", self.page())

    def test_it_sends_the_same_update_without_the_comment_and_records_a_finish_of_the_original_row(self):
        key = self.stuck()
        original = dict(self.writes()[0])
        self.clock.now = self.registry_store().live_press("id-1", "1").comment_seen_at + 600
        self.page()
        self.board.slow = (0, 1)
        said = self.finish().text
        sent = self.writes()[-1]
        self.assertEqual(sent["body"], "")
        self.assertEqual((sent["labels"], sent["assignee"], sent["status"]), (original["labels"], original["assignee"], original["status"]))
        row = self.registry_store().live_press("id-1", "1")
        finishes = json.loads(row.finishes)
        self.assertEqual((len(finishes), finishes[0]["by"], finishes[0]["at"]), (1, "alice", self.clock.now))
        self.assertEqual(count_pressed(self.board), 1)
        self.assertIn("Finished", said)

    def test_two_finishes_in_a_row_leave_one_comment_and_the_labels_right(self):
        key = self.stuck()
        self.clock.now = self.registry_store().live_press("id-1", "1").comment_seen_at + 600
        self.page()
        self.board.slow = (0, NEVER)                               # the first finish is not answered either
        self.finish()
        self.assertEqual(len(json.loads(self.registry_store().live_press("id-1", "1").finishes)), 1)
        self.clock.forward(130)
        self.page()
        self.board.slow = (0, 1)
        self.finish()
        self.assertEqual(count_pressed(self.board), 1)             # the comment was not added again
        self.assertNotIn("fdr_qa_1", [one["name"] for one in self.board.issues["id-1"]["labels"]])
        again = self.finish().text                                 # the label is gone now: nothing is sent
        self.assertIn("nothing was sent", again.lower())
        self.assertEqual(self.board.count("update_issue"), 3)

    def test_a_refused_finish_says_so_and_the_button_is_still_offered(self):
        key = self.stuck()
        self.clock.now = self.registry_store().live_press("id-1", "1").comment_seen_at + 600
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="x: the board answered HTTP 422: words", status=422)
        said = self.finish().text
        self.assertIn("The board refused the finish", said)
        self.assertIn("Finish this press</button>", self.section_text(key))
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")

    def test_a_forged_finish_before_the_time_by_a_non_presser_or_for_a_row_with_no_comment_seen_is_refused(self):
        key = self.stuck()
        count = self.board.count("update_issue")
        self.assertIn("not time", self.finish().text)
        bob = self.sign_in("bob")
        self.clock.now = self.registry_store().live_press("id-1", "1").comment_seen_at + 600
        forged = self.post("/finish", client=bob, ticket="id-1", round="1")
        self.assertEqual(forged.status, 403)
        self.page()
        row = self.registry_store().live_press("id-1", "1")
        import sqlite3
        conn = sqlite3.connect(self.registry_store().path)
        conn.execute("update presses set comment_seen_at = null where id = ?", (row.id,))
        conn.commit()
        conn.close()
        self.assertIn("no sign", self.finish().text)
        self.assertEqual(self.board.count("update_issue"), count)

    def test_every_kind_of_press_offers_and_sends_its_own_finish(self):
        for kind, ticket, extra in self.KINDS:
            with self.subTest(kind=kind):
                self.setUp()
                key = self.stuck(kind, ticket, extra)
                original = dict(self.writes()[0])
                row = self.registry_store().live_press(ticket, n.ROUNDS[kind])
                self.clock.now = row.comment_seen_at + 600
                self.assertIn("Finish this press", self.section_text(key))
                self.board.slow = (0, 1)
                self.finish()
                sent = self.writes()[-1]
                self.assertEqual((sent["body"], sent["labels"], sent["assignee"], sent["status"]),
                                 ("", original["labels"], original["assignee"], original["status"]))


class BusyTicketAndAgentCommentsTest(Slow):
    def test_a_busy_ticket_with_thirty_newer_comments_still_shows_the_press_s_comment(self):
        self.page()
        self.slow(40, NEVER)
        self.press()
        self.clock.forward(11)
        self.board._tick()                                          # the press's comment is written at 40 s
        for number in range(30):
            self.board.comments_by_issue["id-1"].append({"id": "busy-%d" % number, "body": "an agent's note %d" % number,
                                                        "createdAt": "2027-01-15T09:00:%02dZ" % number, "authorType": "agent"})
        self.assertGreater(len(self.board.comments_by_issue["id-1"]), settle.COMMENTS_READ - 80)
        self.section_now()
        self.assertEqual(self.row().state, "done")                  # the newest 20 would have missed it
        self.assertEqual(settle.COMMENTS_READ, 100)

    def test_an_agent_s_comment_after_the_press_is_not_a_return_to_the_round_for_a_press_given_back(self):
        self.page()
        self.save(note="carried")
        self.slow(200, 250)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()                                         # given back
        self.clock.forward(100)                                    # it landed late, and an agent wrote after it
        self.board._tick()
        self.board.comments_by_issue["id-1"].append({"id": "agent-1", "body": "## Review\nlooks fine", "createdAt": "2027-01-15T08:09:00Z",
                                                    "authorType": "agent"})
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER)      # the label is on, no blocked time to say it was put back
        said = self.press().text
        self.assertIn("did land after all", said)
        self.assertEqual(self.board.count("update_issue"), 1)


# Every stay test again on blocked rows (W-H10).
globals().update(n.on_a_blocked_row(IdRuleTest, WiringTest, CarriedNotesTest, GivenBackThenLandedTest, WordsAndReloadTest, FinishThisPressTest, BusyTicketAndAgentCommentsTest))
