"""W-H4: what the real side of the board tells a press about a call that did not give a usable answer, and how long the
update is given. Nothing opens a connection."""
import json
import unittest

import helpers
from qa import presses
from qa.answer import Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.transport import Reply, TransportError

KEY = helpers.SECRET_VALUES["board_key"]
BASE = "https://board.example.test"
PATCH = ("PATCH", BASE + "/api/issues/i1")


class TimeTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.deadline = Deadline(presses.PRESS_BUDGET_S, self.clock)
        self.board = HttpBoard(BASE + "/api/", "acme", KEY, self.transport, self.deadline, 5, [KEY])
        self.transport.write_replies[PATCH] = Reply(200, json.dumps({"id": "i1"}))
        self.transport.replies[BASE + "/api/issues/i1"] = Reply(200, json.dumps({"id": "i1"}))

    def update(self):
        return self.board.update_issue("i1", comment="c", label_ids=["a"], assignee_agent_id="ag", status="in_progress")

    def test_the_press_is_given_thirty_seconds(self):
        self.assertEqual(presses.PRESS_BUDGET_S, 30)

    def test_the_update_is_given_all_that_is_left_of_the_press_s_time_and_a_read_keeps_its_own_five(self):
        self.board.issue("i1")
        self.clock.forward(4)
        self.update()
        self.assertEqual(self.transport.calls[0][2], 5)
        self.assertEqual(self.transport.writes[0][4], 26)

    def test_a_read_is_still_bounded_by_what_is_left(self):
        self.clock.forward(28)
        self.board.issue("i1")
        self.assertEqual(self.transport.calls[0][2], 2)

    def test_the_update_with_nothing_left_is_not_sent(self):
        self.clock.forward(31)
        answer = self.update()
        self.assertFalse(answer.ok)
        self.assertEqual(self.transport.writes, [])


class WhatIsKnownTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.board = HttpBoard(BASE + "/api/", "acme", KEY, self.transport, Deadline(30, self.clock), 5, [KEY])

    def update(self, canned):
        self.transport.write_replies[PATCH] = canned
        return self.board.update_issue("i1", comment="c", label_ids=["a"], assignee_agent_id="ag", status="in_progress")

    def test_a_timeout_says_how_long_it_waited_and_a_lost_connection_has_its_own_words(self):
        timed = self.update(TransportError(True, "timeout"))
        self.assertEqual(timed.what_is_known, "no answer after 30 s")
        self.assertEqual(timed.cause, "no answer after 30 s")
        lost = self.update(TransportError(False, "ConnectionResetError"))
        self.assertEqual(lost.what_is_known, "connection lost")
        self.assertNotIn("ConnectionResetError", lost.what_is_known)

    def test_a_2xx_that_cannot_be_used_carries_its_status(self):
        for canned, words in ((Reply(200, " "), "answer empty"), (Reply(201, "<html>"), "answer not JSON"),
                              (Reply(200, json.dumps([1])), "answer of the wrong kind"),
                              (Reply(200, "x", too_large=True), "answer too large")):
            answer = self.update(canned)
            self.assertEqual(answer.status, 0, words)               # `status` still means a refusal or an error the board itself made
            self.assertEqual(answer.http, canned.status, words)
            self.assertEqual(answer.what_is_known, "HTTP %d, %s" % (canned.status, words))
            self.assertTrue(answer.unknown)

    def test_a_gateway_answer_and_a_refusal_say_their_status(self):
        for status in (502, 504, 524, 500, 422):
            self.assertEqual(self.update(Reply(status, "<html>body words</html>")).what_is_known, "HTTP %d" % status)

    def test_a_read_that_cannot_be_used_carries_its_status_too(self):
        self.transport.replies[BASE + "/api/issues/i1"] = Reply(200, "not json at all")
        answer = self.board.issue("i1")
        self.assertEqual(answer.http, 200)
        self.assertEqual(answer.what_is_known, "HTTP 200, answer not JSON")
        self.transport.replies[BASE + "/api/issues/i1"] = TransportError(True, "timeout")
        self.assertEqual(self.board.issue("i1").what_is_known, "no answer after 5 s")

    def test_what_is_known_holds_no_body_and_no_key(self):
        answer = self.update(Reply(502, "secret body " + KEY))
        self.assertNotIn("secret body", answer.what_is_known)
        self.assertNotIn(KEY, answer.what_is_known)


if __name__ == "__main__":
    unittest.main()


class CallersKeepTheirSentencesTest(unittest.TestCase):
    def test_a_read_that_cannot_be_used_is_not_taken_by_a_caller_as_the_board_answering_with_a_status(self):
        transport = FakeTransport()
        board = HttpBoard(BASE + "/api/", "acme", KEY, transport, Deadline(30, helpers.Clock()), 5, [KEY])
        for canned in (Reply(200, ""), Reply(200, "<html>"), Reply(200, "[1]"), Reply(200, "x", too_large=True)):
            transport.replies[BASE + "/api/cli-auth/me"] = canned
            self.assertEqual(board.who_am_i().status, 0)
            self.assertEqual(board.who_am_i().http, 200)

    def test_a_list_read_keeps_the_seconds_of_a_timeout(self):
        transport = FakeTransport()
        board = HttpBoard(BASE + "/api/", "acme", KEY, transport, Deadline(30, helpers.Clock()), 5, [KEY])
        transport.replies[BASE + "/api/issues/i1/comments?limit=20"] = TransportError(True, "timeout")
        self.assertEqual(board.comments("i1", 20).what_is_known, "no answer after 5 s")
