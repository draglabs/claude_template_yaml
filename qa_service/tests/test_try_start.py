"""W-J1 in the try harness: the w_j1 layer (tickets carrying fdr_start, with and without an open blocker, on north only), the stand-in
board saying a ticket's blockers as the live board does, the control's way to open and close a blocker, and the Start press answered as
the real board answers it. The first part runs in-process; the last starts one real local run, as test_try_more.py does."""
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
    found = trydata.World(boards, {}, {}, NOW)
    trydata.w_j1(found)
    return found


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.world = world()
        self.north, self.south = self.world.boards["north"], self.world.boards["south"]

    def listed(self, board):
        return {row["identifier"]: row for row in board.issues_with_label("label-5").value}

    def test_north_carries_fdr_start_and_south_has_no_such_label(self):
        self.assertEqual(self.north.labels().value["fdr_start"], "label-5")
        self.assertNotIn("fdr_start", self.south.labels().value)
        self.assertEqual(sorted(self.listed(self.north)), ["NTH-60", "NTH-61", "NTH-63"])
        self.assertEqual(self.listed(self.south), {})

    def test_the_list_row_counts_the_open_blocker_and_the_single_read_names_it(self):
        rows = self.listed(self.north)
        self.assertEqual(rows["NTH-60"]["blockerAttention"]["unresolvedBlockerCount"], 0)
        self.assertEqual((rows["NTH-61"]["blockerAttention"]["unresolvedBlockerCount"],
                          rows["NTH-61"]["blockerAttention"]["sampleBlockerIdentifier"]), (1, "NTH-62"))
        self.assertEqual(self.north.issue("id-NTH-60").value["blockedBy"], [])
        entry = self.north.issue("id-NTH-61").value["blockedBy"]           # the live board's entry (W-J3), these three among its fields
        self.assertEqual([{key: one[key] for key in ("id", "identifier", "status")} for one in entry],
                         [{"id": "id-NTH-62", "identifier": "NTH-62", "status": "in_progress"}])
        self.assertEqual((rows["NTH-61"]["status"], rows["NTH-61"]["assigneeAgentId"]), ("blocked", "a-builder"))

    def test_closing_the_blocker_is_seen_on_the_next_read_of_both(self):
        trydata.put_ticket(self.north, NOW, "NTH-62", fields={"status": "done"})
        self.assertEqual(self.listed(self.north)["NTH-61"]["blockerAttention"]["unresolvedBlockerCount"], 0)
        self.assertEqual(self.north.issue("id-NTH-61").value["blockedBy"][0]["status"], "done")

    def test_a_start_with_a_blocker_open_clears_the_label_and_leaves_the_status_then_writes_its_comment(self):
        answer = self.north.update_issue("id-NTH-61", comment="Start\n\nBy: presser\n", label_ids=[])
        self.assertTrue(answer.ok)
        issue = self.north.issue("id-NTH-61").value
        self.assertEqual((issue["status"], issue["assigneeAgentId"], issue["labels"]), ("blocked", "a-builder", []))
        self.assertNotIn("NTH-61", self.listed(self.north))
        self.assertEqual(self.north.comments("id-NTH-61").value[0]["body"].split("\n")[0], "Start")

    def test_a_ticket_put_in_no_list_no_longer_carries_its_label(self):
        # W-J1 fix-1: how QA takes fdr_start off a ticket by another hand (`ticket {..., "round": "none"}`).
        trydata.put_ticket(self.north, NOW, "NTH-60", "none")
        self.assertEqual(self.north.issue("id-NTH-60").value["labels"], [])
        self.assertNotIn("NTH-60", self.listed(self.north))

    def test_a_start_with_no_blocker_sets_in_progress(self):
        self.north.update_issue("id-NTH-60", comment="Start\n", label_ids=[], assignee_agent_id="a-builder", status="in_progress")
        self.assertEqual(self.north.issue("id-NTH-60").value["status"], "in_progress")


class StartChildOnThePageTest(unittest.TestCase):
    """W-J1 fix-1, point 5, against the w_j3 layer: NTH-418 waits only on its open child NTH-419 (counted 1, reason active_child), so the
    page says nothing of waiting for it, while NTH-61 still waits on NTH-62."""

    def test_its_section_says_nothing_of_waiting(self):
        from qa import waiting
        import test_try_lanes
        north = test_try_lanes.world("w_j1", "w_j3").boards["north"]
        rows = north.issues_with_label(north.label_ids["fdr_start"]).value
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

    def test_north_draws_the_tickets_not_started_and_the_control_gives_one_a_blocker(self):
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
        self.assertIn("'start-press' is not a declared switch", answer.get("error", ""))


if __name__ == "__main__":
    unittest.main()
