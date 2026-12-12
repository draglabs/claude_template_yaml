"""W-J1, W-J22 in the try harness: the w_j1 layer (tickets in the Backlog, with and without an open blocker, on north), the stand-in board
saying a ticket's blockers as the live board does, the runs a board starts as seen on a live one (W-J22), the control's way to open and
close a blocker, and the Start press answered as the real board answers it. The first part runs in-process; the last starts one real
local run, as test_try_more.py does."""
import sys
import unittest

from test_try_harness import Run, TRY

sys.path.insert(0, TRY)

import trydata  # noqa: E402
from tryboard import TryBoard  # noqa: E402

NOW = 1_800_000_000.0


def world():
    boards = {name: TryBoard(spec["company"], spec["prefix"]) for name, spec in trydata.PROJECTS.items()}
    for board in boards.values():
        board.label_ids = dict(trydata.LABELS)
        board.agent_rows = [dict(one) for one in trydata.AGENTS]
    found = trydata.World(boards, {}, {}, NOW)
    trydata.w_j1(found)
    return found


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.world = world()
        self.north = self.world.boards["north"]

    def listed(self):
        return {row["identifier"]: row for row in self.north.issues_with_status("backlog").value}

    def test_the_backlog_list_holds_the_layers_tickets_untagged_and_their_builders(self):
        rows = self.listed()
        self.assertEqual(sorted(rows), ["NTH-60", "NTH-61", "NTH-63"])
        self.assertEqual({(one["labels"], one["assigneeAgentId"], one["status"]) == ([], "a-builder", "backlog") for one in rows.values()},
                         {True})

    def test_the_list_row_counts_the_open_blocker_and_the_single_read_names_it(self):
        rows = self.listed()
        self.assertEqual(rows["NTH-60"]["blockerAttention"]["unresolvedBlockerCount"], 0)
        self.assertEqual((rows["NTH-61"]["blockerAttention"]["unresolvedBlockerCount"],
                          rows["NTH-61"]["blockerAttention"]["sampleBlockerIdentifier"]), (1, "NTH-62"))
        self.assertEqual(self.north.issue("id-NTH-60").value["blockedBy"], [])
        entry = self.north.issue("id-NTH-61").value["blockedBy"]
        self.assertEqual([{key: one[key] for key in ("id", "identifier", "status")} for one in entry],
                         [{"id": "id-NTH-62", "identifier": "NTH-62", "status": "in_progress"}])

    def test_closing_the_blocker_is_seen_on_the_next_read_of_both(self):
        trydata.put_ticket(self.north, NOW, "NTH-62", fields={"status": "done"})
        self.assertEqual(self.listed()["NTH-61"]["blockerAttention"]["unresolvedBlockerCount"], 0)
        self.assertEqual(self.north.issue("id-NTH-61").value["blockedBy"][0]["status"], "done")

    def test_backlog_wakes_nobody_and_todo_starts_a_run_which_the_board_moves_in_progress(self):
        self.assertEqual([one for one in self.north.run_rows if one["issueId"] == "id-NTH-60"], [])
        self.assertTrue(self.north.update_issue("id-NTH-60", comment="Start\n", status="todo").ok)
        issue = self.north.issue("id-NTH-60").value
        self.assertEqual((issue["status"], issue["assigneeAgentId"]), ("in_progress", "a-builder"))
        self.assertEqual([one["status"] for one in self.north.run_rows if one["issueId"] == "id-NTH-60"], ["running"])
        self.assertNotIn("NTH-60", self.listed())

    def test_start_with_a_blocker_open_sets_blocked_and_starts_no_run(self):
        self.assertTrue(self.north.update_issue("id-NTH-61", comment="Start\n", status="blocked").ok)
        self.assertEqual(self.north.issue("id-NTH-61").value["status"], "blocked")
        self.assertEqual([one for one in self.north.run_rows if one["issueId"] == "id-NTH-61"], [])


class HandOverTest(unittest.TestCase):
    """W-J22, as seen on a live board: one assignee per ticket; In Review with a person is quiet; a hand-over to an agent in progress
    starts its run; reassigning away cancels a run under way."""

    def setUp(self):
        self.board = world().boards["north"]
        trydata.waiting(self.board, NOW, "NTH-1", "1")

    def test_a_ticket_in_review_is_the_persons_and_a_hand_over_must_clear_the_person(self):
        issue = self.board.issue("id-NTH-1").value
        self.assertEqual((issue["status"], issue["assigneeUserId"], issue.get("assigneeAgentId")), ("in_review", trydata.FOUNDER, None))
        refused = self.board.update_issue("id-NTH-1", label_ids=["label-8"], assignee_agent_id="a-ref", status="in_progress")
        self.assertEqual(refused.status, 422)
        answer = self.board.update_issue("id-NTH-1", comment="QA complete\n", label_ids=["label-8"], assignee_agent_id="a-ref",
                                         status="in_progress", clear_user=True)
        self.assertTrue(answer.ok)
        issue = self.board.issue("id-NTH-1").value
        self.assertEqual((issue["status"], issue["assigneeUserId"], issue["assigneeAgentId"], [one["name"] for one in issue["labels"]]),
                         ("in_progress", None, "a-ref", ["dev_refactor"]))
        self.assertEqual([one["status"] for one in self.board.run_rows if one["issueId"] == "id-NTH-1"], ["running"])

    def test_reassigning_away_cancels_the_run_under_way(self):
        self.board.update_issue("id-NTH-1", label_ids=["label-8"], assignee_agent_id="a-ref", status="in_progress", clear_user=True)
        self.board.update_issue("id-NTH-1", label_ids=["label-3"], assignee_agent_id="a-lead", status="in_progress")
        runs = [(one["agentId"], one["status"]) for one in self.board.run_rows if one["issueId"] == "id-NTH-1"]
        self.assertEqual(runs, [("a-ref", "cancelled"), ("a-lead", "running")])


class StartChildOnThePageTest(unittest.TestCase):
    """W-J1 fix-1, point 5, against the w_j3 layer: NTH-418 waits only on its open child NTH-419 (counted 1, reason active_child), so the
    page says nothing of waiting for it, while NTH-61 still waits on NTH-62."""

    def test_its_section_says_nothing_of_waiting(self):
        from qa import waiting
        import test_try_lanes
        north = test_try_lanes.world("w_j1", "w_j3").boards["north"]
        rows = north.issues_with_status("backlog").value
        found = {one.identifier: (one.blockers, one.blocker) for one in waiting.start_tickets_from(rows, {}, "NTH", set())[0]}
        self.assertEqual(found["NTH-418"], (0, ""))
        self.assertEqual(found["NTH-61"], (1, "NTH-62"))


class RunTest(unittest.TestCase):
    """One real run with the layer: the page draws the stage (no switch to turn on), and the control opens a blocker."""

    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls, "--with", "w_j1")

    def page(self):
        browser = self.try_run.browser("north")
        self.assertEqual(browser.sign_in("presser", self.try_run.users["north"]["presser"]), 303)
        return browser.request("/")[1]

    def test_north_draws_the_backlog_and_the_control_gives_one_a_blocker(self):
        self.try_run.ctl("read", {"project": "north"})
        text = self.page()
        self.assertIn("NTH-60", text)
        self.assertIn("It waits on NTH-62, which is still open.", text)
        status, answer = self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-60", "blocked_by": ["NTH-62"]})
        self.assertEqual(status, 200)
        self.assertEqual(self.page().count("It waits on NTH-62, which is still open."), 2)
        status, _ = self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-60", "blocked_by": "NTH-62"})
        self.assertEqual(status, 400)

    def test_start_press_is_no_switch_the_control_knows(self):
        status, answer = self.try_run.ctl("switch", {"project": "north", "name": "start-press", "on": True})
        self.assertEqual(status, 400)
        self.assertIn("'start-press' is not a declared switch: this version of the service declares none", answer.get("error", ""))



if __name__ == "__main__":
    unittest.main()
