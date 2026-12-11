"""W-J4: the two reads the lanes add (the company's open tickets in one list, its goals), on the real board reader; where
the store keeps what they found; and the switch they are behind. Every value is made up; nothing opens a connection."""
import json
import os
import unittest

import helpers
from qa import lanes, switches
from qa.answer import Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.store import Store
from qa.transport import Reply, TransportError

KEY = helpers.SECRET_VALUES["board_key"]
BASE = "https://board.example.test"
# As the live board was read on 2026-12-10: the statuses with plain commas, and the limit.
OPEN_PATH = "companies/acme/issues?status=todo,in_progress,blocked,backlog,in_review&limit=500"


def ok(value):
    return Reply(200, json.dumps(value))


class HttpReadsTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.board = HttpBoard(BASE + "/api/", "acme", KEY, self.transport, Deadline(10, helpers.Clock()), 5, [KEY])

    def url(self, path):
        return BASE + "/api/" + path

    def test_the_open_list_is_one_read_of_the_company_with_the_open_statuses_and_a_limit(self):
        rows = [{"id": "id-1", "identifier": "ACM-1", "status": "todo"}, "junk"]
        self.transport.replies[self.url(OPEN_PATH)] = ok(rows)
        answer = self.board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT)
        self.assertEqual(answer.value, [rows[0]])
        self.assertEqual(answer.dropped, (("", ""),))          # a row that is no object: left out, and counted
        self.assertEqual([url for url, _, _ in self.transport.calls], [self.url(OPEN_PATH)])
        self.assertEqual(self.transport.calls[0][1]["Authorization"], "Bearer " + KEY)

    def test_every_row_left_out_is_named_so_what_came_can_be_counted(self):
        body = '[{"id": "id-1", "identifier": "ACM-1", "status": "todo"}, 7, {"id": " id-3", "identifier": "ACM-3"}, null, {"id": 5}]'
        self.transport.replies[self.url(OPEN_PATH)] = Reply(200, body)
        answer = self.board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT)
        kept = lanes.read(answer.value, answer.dropped, company="acme", prefix="ACM", planning_project_id="", agents={}, previous=None,
                          began=1.0, waiting={}, goals=(), goals_problem="", projects={})
        self.assertEqual((len(kept.tickets), kept.came, kept.unreadable), (1, 5, 4))

    def test_the_other_lists_leave_a_row_that_is_no_object_out_uncounted_as_they_did(self):
        self.transport.replies[self.url("companies/acme/issues?labelId=l1")] = ok([{"id": "id-1", "identifier": "ACM-1"}, "junk"])
        self.assertEqual(self.board.issues_with_label("l1").dropped, ())

    def test_a_row_whose_id_or_identifier_cannot_be_used_is_left_out_and_named(self):
        body = '[{"id": "id-1", "identifier": "ACM-1"}, {"id": "id-\\ud800", "identifier": "ACM-2"}, {"id": " id-3", "identifier": "ACM-3"}]'
        self.transport.replies[self.url(OPEN_PATH)] = Reply(200, body)
        answer = self.board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT)
        self.assertEqual([one["id"] for one in answer.value], ["id-1"])
        self.assertEqual(len(answer.dropped), 2)

    def test_text_is_made_well_formed_where_it_enters(self):
        self.transport.replies[self.url(OPEN_PATH)] = Reply(200, '[{"id": "id-1", "identifier": "ACM-1", "title": "a\\ud800b"}]')
        self.assertEqual(self.board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT).value[0]["title"], "a�b")

    def test_the_goals_are_one_read_of_the_company(self):
        self.transport.replies[self.url("companies/acme/goals")] = ok([{"id": "goal-1", "title": "exec-first"}])
        self.assertEqual(self.board.goals().value, [{"id": "goal-1", "title": "exec-first"}])

    def test_a_refusal_and_a_silent_board_are_one_sentence_each_with_no_key(self):
        self.transport.replies[self.url("companies/acme/goals")] = Reply(403, "")
        self.transport.replies[self.url(OPEN_PATH)] = TransportError(True, "timeout")
        for answer in (self.board.goals(), self.board.open_tickets(lanes.OPEN_STATUSES, lanes.OPEN_LIMIT)):
            self.assertFalse(answer.ok)
            self.assertNotIn(KEY, answer.problem)


class StoreTest(helpers.Workspace):
    def test_a_read_is_kept_and_a_failure_beside_it_leaves_it(self):
        store = Store(os.path.join(self.data, "alpha.sqlite3"))
        self.assertIsNone(store.load_open())
        store.save_open(100.0, '{"x": 1}')
        self.assertEqual(store.load_open(), (100.0, '{"x": 1}', "", 100.0))
        store.save_open_problem(160.0, "the board did not answer")
        self.assertEqual(store.load_open(), (100.0, '{"x": 1}', "the board did not answer", 160.0))
        store.save_open(220.0, '{"x": 2}')
        self.assertEqual(store.load_open(), (220.0, '{"x": 2}', "", 220.0))
        again = Store(store.path)          # kept through a restart
        self.assertEqual(again.load_open(), (220.0, '{"x": 2}', "", 220.0))

    def test_a_failure_can_keep_the_parts_that_were_read_all_the_same_and_the_lists_time_stays(self):
        store = Store(os.path.join(self.data, "gamma.sqlite3"))
        store.save_open(100.0, '{"x": 1}')
        store.save_open_problem(160.0, "the board did not answer", '{"x": 1, "goals": 2}')
        self.assertEqual(store.load_open(), (100.0, '{"x": 1, "goals": 2}', "the board did not answer", 160.0))

    def test_a_failure_with_nothing_kept_is_kept_alone(self):
        store = Store(os.path.join(self.data, "beta.sqlite3"))
        store.save_open_problem(10.0, "refused")
        self.assertEqual(store.load_open(), (None, None, "refused", 10.0))


class SwitchTest(unittest.TestCase):
    def test_the_lanes_switch_is_declared_for_w_j4_and_says_it_is_the_six_lane_board(self):
        found = switches.find(lanes.SWITCH)
        self.assertIsNotNone(found)
        self.assertEqual((found.name, found.item, found.added), ("lanes", "W-J4", "2026-12-10"))
        self.assertIn("six lanes", found.sentence)


if __name__ == "__main__":
    unittest.main()
