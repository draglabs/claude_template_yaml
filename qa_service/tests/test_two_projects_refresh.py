"""The open view keeping itself current (W-H7) in two projects at once: a poll, the version, "a page asked" and the board reads the polls
drive are each one project's. One project's pages never cause or see the other's reads, and its fragment never shows the other's."""
import json

import helpers  # noqa: F401  (puts the service on the path)

from qa import fresh
from test_two_projects_flows import Flows
from twin_case import ALPHA, BETA, other_of


class TwinRefreshTest(Flows):
    def setUp(self):
        super().setUp()
        for spec in (ALPHA, BETA):
            self.store(spec).set_switch(fresh.SWITCH, True)
            self.client.get("/", spec.qa)
        self.drain()
        for spec in (ALPHA, BETA):
            self.fake.board(spec.name).calls.clear()

    def reads(self, spec):
        return self.fake.board(spec.name).count("who_am_i")

    def test_one_projects_pages_asking_read_only_its_own_board(self):
        for spec in (ALPHA, BETA):
            other = other_of(spec)
            before = self.reads(other)
            for _ in range(5):
                self.clock.forward(fresh.BOARD_EVERY_S)
                self.assertEqual(self.client.get("/view/version", spec.qa).status, 200)
                self.drain()
            self.assertEqual(self.reads(other), before, spec.name)
        self.assertEqual(self.reads(ALPHA), 5)
        self.assertEqual(self.reads(BETA), 5)

    def test_each_project_has_its_own_period_so_one_projects_read_does_not_hold_back_the_others(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.client.get("/view/version", ALPHA.qa)
        self.client.get("/view/version", BETA.qa)
        self.drain()
        self.assertEqual((self.reads(ALPHA), self.reads(BETA)), (1, 1))

    def test_the_switch_is_each_projects_own(self):
        self.store(BETA).set_switch(fresh.SWITCH, False)
        self.assertEqual(self.client.get("/view/version", ALPHA.qa).status, 200)
        self.assertEqual(self.client.get("/view/version", BETA.qa).status, 404)
        self.assertEqual(self.client.get("/view/board", BETA.qa).status, 404)

    def test_the_versions_are_apart_and_a_change_on_one_board_moves_only_its_own(self):
        before = {spec.name: json.loads(self.client.get("/view/version", spec.qa).text)["version"] for spec in (ALPHA, BETA)}
        board = self.fake.board(ALPHA.name)
        board.rows_by_label[ALPHA.key + "-l1"] = []
        self.clock.forward(fresh.BOARD_EVERY_S)
        for spec in (ALPHA, BETA):
            self.client.get("/view/version", spec.qa)
        self.drain()
        after = {spec.name: json.loads(self.client.get("/view/version", spec.qa).text)["version"] for spec in (ALPHA, BETA)}
        self.assertNotEqual(after[ALPHA.name], before[ALPHA.name])
        self.assertEqual(after[BETA.name], before[BETA.name])

    def test_a_fragment_shows_only_its_own_project(self):
        for spec in (ALPHA, BETA):
            other = other_of(spec)
            text = self.client.get("/view/board", spec.qa).text
            self.assertIn(spec.prefix + "-", text)
            for marker in (other.prefix + "-", other.key + "-", other.planning, other.name + ".example"):
                self.assertNotIn(marker, text, (spec.name, marker))

    def test_a_session_of_one_project_is_signed_out_on_the_other(self):
        self.client.jars[BETA.qa] = dict(self.client.jars[ALPHA.qa])        # alpha's cookie sent to beta's host
        response = self.client.get("/view/version", BETA.qa)
        self.assertEqual(response.status, 401)
        self.assertEqual(json.loads(response.text), {"signed_in": False})


class TwinCommentReadsTest(Flows):
    """W-H7 fix 2: the comments kept, and when they are read again, are each project's own."""

    def setUp(self):
        super().setUp()
        for spec in (ALPHA, BETA):
            self.client.get("/", spec.qa)
        self.drain()

    def test_a_comment_on_one_projects_ticket_reads_that_ticket_there_and_nothing_on_the_other(self):
        board = self.fake.board(ALPHA.name)
        ticket = next(iter(board.comments_by_issue))
        board.comments_by_issue[ticket].append({"body": "## What to try\nanother way", "createdAt": "2026-12-02T09:00:00Z"})
        for spec in (ALPHA, BETA):
            self.fake.board(spec.name).calls.clear()
        self.clock.forward(60)
        for spec in (ALPHA, BETA):
            self.client.get("/", spec.qa)
        self.drain()
        self.assertEqual([args[0] for name, args in self.fake.board(ALPHA.name).calls if name == "comments"], [ticket])
        self.assertEqual([args[0] for name, args in self.fake.board(BETA.name).calls if name == "comments"], [])
        self.assertEqual(set(self.store(ALPHA).load_comment_reads()) & set(self.store(BETA).load_comment_reads()), set())
