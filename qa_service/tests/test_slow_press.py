"""W-H4: a press the board applies slowly. Every board here is the fake board on the fake clock: a slow update is applied
later (its comment first, then the labels and the hand-over), nothing sleeps, and nothing opens a connection."""
import json
import logging
import re

import helpers
import test_notes_presses as n
from qa import presses
from qa.answer import Answer

KEY = helpers.SECRET_VALUES["board_key"]
KEYS = "t-ACM-1"
NEVER = 10 ** 9


def count_pressed(board, ticket="id-1", first="QA complete"):
    return len([one for one in board.comments_by_issue.get(ticket, []) if one["body"].split("\n")[0] == first])


class Slow(n.Case):
    def slow(self, comment_after, rest_after):
        self.board.clock = self.clock
        self.board.slow = (comment_after, rest_after)

    def section_now(self, key=KEYS, held=True):
        response = self.client.get("/section?key=%s%s" % (key, "&held=1" if held else ""), n.HOST)
        self.assertEqual(response.status, 200)
        return response.text

    def row(self, ticket="id-1", round_="1"):
        return self.registry_store().latest_press(ticket, round_)

    def press(self, ticket="id-1", kind="complete", **fields):
        return self.post("/press", ticket=ticket, kind=kind, inplace=True, **fields)

    def poll_until(self, seconds, every=10, held=True, key=KEYS):
        """Polls the section every `every` seconds, as the page's script does, for `seconds` seconds; the last text."""
        text, spent = "", 0                               # every answer joined: the sentence of how it ended is said once, in one of them
        while spent < seconds:
            step = min(every, seconds - spent)
            self.clock.forward(step)
            spent += step
            text += self.section_now(key=key, held=held)
        return text


class AppliedAfterADelayTest(Slow):
    def check_one_press_and_one_hand_over(self):
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(count_pressed(self.board), 1)
        issue = self.board.issues["id-1"]
        self.assertEqual((issue["assigneeAgentId"], issue["status"]), ("a-ref", "in_progress"))
        self.assertNotIn("fdr_qa_1", [one["name"] for one in issue["labels"]])
        self.assertEqual(self.row().state, "done")

    def test_a_board_that_applies_it_after_13_seconds_has_it_answered_inside_the_press_s_time(self):
        self.page()
        self.slow(1, 13)
        started = self.clock.now
        response = self.press()
        self.assertIn("posted on ACM-1", response.text)
        self.assertEqual(self.clock.now - started, 13)
        self.check_one_press_and_one_hand_over()
        self.assertEqual(self.board.update_timeouts, [30])              # the update was given the press's whole time, not 5 s

    def test_a_board_that_applies_it_after_25_seconds_has_it_answered_inside_the_press_s_time(self):
        self.page()
        self.slow(1, 25)
        self.assertIn("posted on ACM-1", self.press().text)
        self.check_one_press_and_one_hand_over()

    def test_a_board_that_applies_it_after_60_seconds_is_held_then_settles_by_itself_with_nothing_done_by_the_person(self):
        self.page()
        self.save(note="carried")
        self.slow(55, 60)
        held = self.press()
        self.assertIn("Do not press again", held.text)
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertEqual(self.row().gave_up_at, self.row().pressed_at + 30)
        text = self.poll_until(60)                         # the page's own asks, nothing else
        self.assertEqual(self.row().state, "done")
        self.assertIn("posted on ACM-1", text)
        self.assertIn("Sent, with your note.", text)
        self.check_one_press_and_one_hand_over()
        self.assertEqual(self.drafts(), [])

    def test_the_comment_there_with_the_rest_still_applying_is_landed_and_never_pressed_again(self):
        self.page()
        self.slow(55, 60)
        self.press()                                       # gave up at 30 seconds
        self.clock.forward(26)                             # 56: the comment is written, the label is still on
        self.assertIn("fdr_qa_1", [one["name"] for one in self.board.issues["id-1"]["labels"]])
        text = self.section_now()
        self.assertEqual(self.row().state, "done")
        self.assertIn("QA complete is on ACM-1", text)
        self.assertIn("has not yet applied the label change and the hand-over", text)      # said by the where-it-is line
        self.assertNotIn("is cleared", text)                # it does not say the rest is done
        self.assertNotIn('name="kind"', text)              # no button: the round cannot be pressed again
        self.assertIn("This round cannot be pressed again", text)
        again = self.press()
        self.assertIn("already", again.text)
        self.clock.forward(10)                             # and when the rest has been applied
        self.board._tick()
        self.assertEqual(self.board.issues["id-1"]["status"], "in_progress")
        self.check_one_press_and_one_hand_over()

    def test_a_board_that_never_applies_it_gives_the_button_back_two_minutes_after_the_give_up_and_not_before(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        self.press()
        gave_up = self.row().gave_up_at
        self.assertEqual(gave_up, self.row().pressed_at + 30)
        self.clock.now = gave_up + 108
        self.section_now()
        self.clock.now = gave_up + 114                        # a read is made at most every 5 seconds for a held press
        text = self.section_now()
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertNotIn('name="kind"', text)
        self.assertIn('data-qa-pending="held"', text)
        self.clock.now = gave_up + 120
        text = self.section_now()
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.assertIn('name="kind" value="complete"', text)
        self.assertNotIn("data-qa-pending", text)
        self.assertIn("showed no sign of QA complete", text)                  # said once, to the page that was showing the hold
        self.assertEqual([d.body for d in self.drafts()], ["carried"])         # the notes are still his, for the next press
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_the_two_minutes_are_not_counted_from_the_start_of_the_request(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        row = self.row()
        self.clock.now = row.pressed_at + 125               # more than 120 s from the request began, 95 from the give up
        self.section_now()
        self.assertEqual(self.row().state, "unconfirmed")

    def test_without_script_any_open_of_the_view_settles_it_in_the_board_step(self):
        self.page()
        self.slow(55, 60)
        self.press()
        self.clock.forward(30)                              # 60 s after the request: applied
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row().state, "done")
        self.check_one_press_and_one_hand_over()

    def test_the_board_step_reads_the_comment_before_it_gives_the_button_back_and_gives_it_back_only_after_the_two_minutes(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        gave_up = self.row().gave_up_at
        self.clock.now = gave_up + 119
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row().state, "unconfirmed")
        self.board.comments_by_issue["id-1"] = [{"id": "c-late", "body": self.writes()[0]["body"], "createdAt": "2027-01-15T08:00:00Z", "authorType": "user"}]
        self.clock.now = gave_up + 125
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row().state, "done")           # the comment was there, the label still on: landed, not given back


class EveryKindSettlesByThePollTest(Slow):
    KINDS = (("complete", "id-1", {}), ("accept", "id-2", {}), ("accept_keep", "id-2", {"keep_flag": "yes"}),
             ("write", "id-20", {}), ("cut", "id-20", {}))

    def test_every_kind_of_press_settles_by_the_poll_with_one_update_whatever_it_is(self):
        for kind, ticket, extra in self.KINDS:
            with self.subTest(kind=kind):
                self.setUp()
                key = {"id-1": "t-ACM-1", "id-2": "t-ACM-2", "id-20": "t-ACM-20"}[ticket]
                if kind == "cut":
                    self.board.comments_by_issue["id-20"].append(n.user_comment("Write the ticket", "2026-12-01T12:00:00Z"))
                self.page()
                self.slow(40, 60)
                send = "accept" if kind == "accept_keep" else kind
                self.post("/press", ticket=ticket, kind=send, inplace=True, **extra)
                round_ = n.ROUNDS[kind]
                self.assertEqual(self.row(ticket, round_).state, "unconfirmed", kind)
                text = self.poll_until(40, key=key)
                self.assertEqual(self.row(ticket, round_).state, "done", kind)
                self.assertRegex(text, r"posted on|is on ACM")                  # the comment first, then the rest
                self.assertEqual(self.board.count("update_issue"), 1, kind)
                self.assertEqual(len(self.writes()), 1, kind)
                self.assertEqual(self.row(ticket, round_).kind, kind)


class NeverSentAgainTest(Slow):
    def test_across_the_whole_life_of_a_held_press_the_update_is_sent_exactly_once(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        for _ in range(12):                                 # polls, page opens, a press forged by hand, the board step: all inside the hold
            self.clock.forward(8)
            self.section_now()
            self.client.get("/", n.HOST)
            self.fake.run_behind()
            self.press()
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.row().state, "unconfirmed")

    def test_a_poll_asks_the_board_about_one_ticket_only(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.fake.run_behind()
        self.board.calls.clear()
        self.clock.forward(10)
        self.section_now()
        self.assertEqual(sorted(name for name, _ in self.board.calls), ["comments", "issue"])
        self.assertEqual({args[0] for _, args in self.board.calls}, {"id-1"})
        self.assertEqual(self.fake.tasks, [])               # no board refresh is queued behind it

    def test_a_poll_that_finds_the_label_gone_reads_the_ticket_alone(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.board.issues["id-1"] = n.fresh(1, n.OTHER)
        helpers.comment_lands(self.board)                  # the board did it: its comment is on the ticket (W-H15)
        self.board.calls.clear()
        self.clock.forward(10)
        self.section_now()
        self.assertEqual([name for name, _ in self.board.calls], ["issue", "comments"])     # the ticket, and its comments (W-H15)
        self.assertEqual(self.row().state, "done")

    def test_no_poll_goes_to_the_board_once_it_is_settled_or_the_button_is_back(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(200)
        self.section_now()
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.board.calls.clear()
        self.section_now()
        self.assertEqual([name for name, _ in self.board.calls if name in ("issue", "comments")], [])

    def test_a_read_that_fails_never_gives_the_button_back_and_never_settles(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(500)
        self.board.problems["issue"] = "reading the ticket could not be done: the board did not answer"
        text = self.section_now()
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertNotIn('name="kind"', text)
        del self.board.problems["issue"]
        self.board.problems["comments"] = "reading the comments on a ticket could not be done: the board did not answer"
        self.clock.forward(6)
        self.section_now()
        self.assertEqual(self.row().state, "unconfirmed")                     # the label is on, and the comments could not be read
        del self.board.problems["comments"]
        self.clock.forward(6)
        self.section_now()
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))

    def test_a_press_made_after_the_button_came_back_and_the_first_landed_late_sends_nothing(self):
        self.page()
        self.slow(300, 400)
        self.press()
        self.clock.forward(200)
        self.section_now()                                  # given back
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.clock.forward(110)                             # the first press's comment is now there, its label is still on
        self.board._tick()
        self.assertEqual(count_pressed(self.board), 1)
        again = self.press()
        self.assertIn("already", again.text)
        self.assertEqual(self.board.count("update_issue"), 1)
        self.assertEqual(self.row().state, "done")
        self.assertEqual(count_pressed(self.board), 1)

    def test_a_press_after_the_button_came_back_and_nothing_landed_sends_its_own_update(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(200)
        self.section_now()
        self.board.slow = None                              # the board is quick again
        self.assertIn("posted on ACM-1", self.press().text)
        self.assertEqual(self.board.count("update_issue"), 2)


class WhatIsKeptTest(Slow):
    def test_the_held_row_keeps_the_call_and_what_is_known_for_a_press_with_no_answer_and_a_ticket_that_still_has_the_label(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.assertEqual(self.row().answer, "the update: no answer after 30 s; the re-read: the ticket still carried fdr_qa_1")

    def test_and_when_the_re_read_failed_too(self):
        self.page()
        self.slow(NEVER, NEVER)
        real = self.board.issue
        reads = []
        self.board.issue = lambda i: real(i) if not reads.append(1) and len(reads) == 1 else Answer(
            problem="reading the ticket could not be done: the board answered HTTP 503", status=503)
        self.press()
        self.assertEqual(self.row().answer, "the update: no answer after 30 s; the re-read: HTTP 503")

    def test_and_for_an_error_of_the_boards_own(self):
        self.page()
        self.board.answer_lost.add("update_issue")           # the fake's lost answer: no answer, nothing done
        real = self.board.update_issue
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 500: words", status=500)
        self.press()
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertTrue(self.row().answer.startswith("the update: HTTP 500; "), self.row().answer)
        self.assertNotIn("words", self.row().answer)

    def test_the_press_was_given_thirty_seconds(self):
        self.page()
        self.press()
        self.assertEqual(self.board.deadline.total_s, presses.PRESS_BUDGET_S)
        self.assertEqual(presses.PRESS_BUDGET_S, 30)


class TheReadsAfterTheUpdateShareOneShortTimeTest(Slow):
    def test_the_ticket_and_its_comments_are_read_after_the_update_on_one_five_second_budget_not_one_each(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.fake.built.clear()
        self.board.calls.clear()
        self.press()
        self.assertEqual(len([one for one in self.fake.built if one[0] == "board"]), 2)    # the press's own, and the one for the reads after it
        self.assertEqual(self.board.deadline.total_s, 5)
        self.assertEqual(self.board.count("comments"), 2)          # what was there before the press, and the one read after the update


class ALateLandingDoesNotBlockTheNextStayTest(Slow):
    def test_a_press_landed_late_and_the_ticket_back_in_the_round_since_can_be_pressed_again(self):
        self.page()
        self.slow(300, 400)
        self.press()
        self.clock.forward(200)
        self.section_now()                                         # given back at 230
        self.clock.forward(190)                                    # 420: the first press landed late, labels and all
        self.board._tick()
        self.assertEqual(count_pressed(self.board), 1)
        later = "2027-01-15T08:20:00Z"                             # after the press began (08:00:00): the ticket is blocked in the round again
        self.board.issues["id-1"] = n.fresh(1, n.L1, n.OTHER, blockedTransitionAt=later, updatedAt=later)
        self.board.rows_by_label["label-1"] = [dict(n.tv.row(1, (n.L1,)), blockedTransitionAt=later, updatedAt=later)]
        self.board.slow = None
        self.page()
        self.fake.run_behind()
        self.assertIn("posted on ACM-1", self.press().text)
        self.assertEqual(self.board.count("update_issue"), 2)


class WhatTheSectionSaysTest(Slow):
    def held(self):
        self.page()
        self.save(note="carried")
        self.slow(NEVER, NEVER)
        return self.press()

    def test_the_held_sentence_says_not_to_press_again_and_that_the_page_settles_itself(self):
        response = self.held()
        self.assertEqual(response.text.count("Do not press again"), 1)
        self.assertIn("Reload this page to ask the board again", response.text)
        self.assertIn("The board did not answer in 30 seconds. When the ticket was read again it still had the fdr_qa_1 label.", response.text)
        self.assertIn("two minutes", response.text)
        self.assertIn('data-qa-pending="held"', response.text)
        self.assertNotIn('name="kind"', response.text)
        self.assertNotIn("Notify the team", response.text)          # his notes went with the press: they are not sent a second way
        self.assertIn("your note went with it", response.text)

    def test_the_page_draws_the_same_held_section_and_the_notes_are_not_sent_a_second_way_by_a_post_either(self):
        self.held()
        text = n.section(self.page(), KEYS)
        self.assertIn('data-qa-pending="held"', text)
        self.assertNotIn("Notify the team", text)
        response = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertIn("Nothing was sent", response.text)
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_a_press_forged_while_held_says_so_and_sends_nothing(self):
        self.held()
        response = self.press()
        self.assertIn("Nothing was sent", response.text)
        self.assertIn("Do not press again", response.text)
        self.assertEqual(self.board.count("update_issue"), 1)


class TheLogLineTest(Slow):
    def test_a_press_that_is_not_done_logs_its_kind_ticket_status_call_and_outcome_and_nothing_of_the_board_s_words(self):
        self.page()
        self.save(note=n.SECRET)
        self.slow(NEVER, NEVER)
        with self.assertLogs("qa", level=logging.WARNING) as logged:
            self.press()
        line = "\n".join(logged.output)
        for word in ("kind=complete", "ticket=ACM-1", "the update: no answer after 30 s", "held"):
            self.assertIn(word, line)
        for word in (KEY, n.SECRET, "Deployed commit", "could not be done", "By: alice", "QA notes"):
            self.assertNotIn(word, line)

    def test_a_refused_press_logs_the_status_only(self):
        self.page()
        self.board.update_issue = lambda *a, **k: Answer(problem="updating the ticket could not be done: the board answered HTTP 422: secret board words %s" % KEY, status=422)
        with self.assertLogs("qa", level=logging.WARNING) as logged:
            self.press()
        line = "\n".join(logged.output)
        self.assertIn("HTTP 422", line)
        self.assertIn("refused", line)
        self.assertNotIn("secret board words", line)
        self.assertNotIn(KEY, line)


class AccountedForOnceTest(Slow):
    def test_the_notes_that_rode_with_a_held_press_are_counted_once_whoever_settles_it_first(self):
        self.page()
        self.save(note="first note")
        self.save(note="second note")
        self.slow(55, 60)
        self.press()
        self.clock.forward(35)                                  # the board has applied it: the board step settles it before the page asks
        another = self.sign_in("carol")
        self.page(another)                                      # another presser's open: the sentence is not hers
        self.fake.run_behind()
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.drafts(), [])
        self.clock.forward(5)
        said = self.section_now()
        self.assertIn("Sent, with your 2 notes.", said)         # the page that was showing the hold is told how it ended, once
        self.assertEqual(self.section_now(held=False).count("Sent, with your"), 0)
        self.assertEqual(n.section(self.page(), KEYS).count("Sent, with your"), 0)      # a reload after that: not again
        self.assertEqual(count_pressed(self.board), 1)
        self.assertEqual(self.board.count("add_comment"), 0)

    def test_a_note_written_while_it_was_held_stays_a_draft_when_the_press_lands_and_goes_with_the_next(self):
        self.page()
        self.save(note="rode along")
        self.slow(NEVER, NEVER)
        self.press()
        self.save(note="written later")
        self.clock.forward(200)
        self.section_now()                                       # given back
        self.assertEqual(sorted(d.body for d in self.drafts()), ["rode along", "written later"])
        self.board.slow = None
        self.assertIn("Sent, with your 2 notes.", self.press().text)


class ForgedPressWhileHeldTest(Slow):
    def test_a_press_sent_by_hand_when_the_comment_is_there_and_the_label_still_on_sends_nothing_and_settles_it(self):
        self.page()
        self.save(note="carried")
        self.slow(40, 70)
        self.press()
        self.clock.forward(12)                                   # t = 42: the comment is written, the label is still on
        again = self.press()
        self.assertIn("already", again.text)
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.drafts(), [])
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_press_sent_by_hand_when_the_ticket_cannot_be_read_says_so_and_sends_nothing(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.board.problems["issue"] = "reading the ticket could not be done: the board did not answer"
        text = self.press().text
        self.assertIn("Nothing was sent", text)
        self.assertEqual(self.row().state, "unconfirmed")
        del self.board.problems["issue"]
        self.board.problems["comments"] = "reading the comments on a ticket could not be done: the board did not answer"
        self.assertIn("Nothing was sent", self.press().text)
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_press_after_the_button_came_back_when_the_comments_cannot_be_read_sends_nothing(self):
        self.page()
        self.slow(NEVER, NEVER)
        self.press()
        self.clock.forward(200)
        self.section_now()
        self.board.problems["comments"] = "reading the comments on a ticket could not be done: the board did not answer"
        self.assertIn("Nothing was sent", self.press().text)
        self.assertEqual(self.board.count("update_issue"), 1)


class OldRowsTest(Slow):
    def test_a_held_row_made_before_the_closing_lines_were_kept_is_settled_by_the_label_alone(self):
        self.page()
        store = self.registry_store()
        pid = store.record_press(ticket="id-1", round="1", since=self.stay_of(1), kind="complete", username="alice", now=self.clock.now - 500, commit="")
        store.mark_unconfirmed(pid)
        self.board.comments_by_issue["id-1"] = [{"body": "QA complete\n\nBy: alice\nDeployed commit: x\n", "createdAt": "2027-01-15T08:00:00Z", "authorType": "user"}]
        self.board.calls.clear()
        self.section_now()
        self.assertEqual(self.board.count("comments"), 0)         # no stored lines: there is no comment sign to look for
        self.assertIsNone(store.live_press("id-1", "1"))          # long past the two minutes, the label still on: given back


# Every stay test again on blocked rows (W-H10).
globals().update(n.on_a_blocked_row(AppliedAfterADelayTest, EveryKindSettlesByThePollTest, NeverSentAgainTest, WhatIsKeptTest, TheReadsAfterTheUpdateShareOneShortTimeTest, ALateLandingDoesNotBlockTheNextStayTest, WhatTheSectionSaysTest, TheLogLineTest, AccountedForOnceTest, ForgedPressWhileHeldTest, OldRowsTest))
