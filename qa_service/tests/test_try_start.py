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
        self.assertIn("'start-press' is not a declared switch: this version of the service declares none", answer.get("error", ""))


class LabelMadeLaterRunTest(unittest.TestCase):
    """W-J14 refactor pass: a board that first gets fdr_start while the service runs (no layer puts it there: the control's
    `board {"label"}` adds it to the board's own labels). On a board whose open list does not hold it, its tickets show at the hourly
    labels ask, or after a restart; once the open list holds one, at the second read. Through both stand-in boards."""

    def labels_asked(self, run, project):
        return run.ctl("counts")[1]["counts"][project].get("labels", 0)

    def read(self, run, project):
        self.assertEqual(run.ctl("clock", {"forward": 70})[0], 200)            # past the lists' floor
        self.assertEqual(run.ctl("read", {"project": project})[0], 200)
        browser = run.browser(project)
        self.assertEqual(browser.sign_in("presser", run.users[project]["presser"]), 303)
        return browser.request("/")[1]

    def made(self, run, project, identifier, open_list=True):
        if not open_list:          # the open list not read (failing): only the labels' own ask finds the new label
            self.assertEqual(run.ctl("board", {"project": project, "fail": {"open_tickets": "the open list fails here"}})[0], 200)
        self.read(run, project)
        status, answer = run.ctl("board", {"project": project, "label": "fdr_start"})
        self.assertEqual((status, answer["labels"]["fdr_start"]), (200, trydata.START_LABEL_ID))
        self.assertEqual(run.ctl("ticket", {"project": project, "identifier": identifier, "round": "start", "read": False})[0], 200)
        run.ctl("counts", {"reset": True})

    def test_the_stage_shows_at_the_hourly_ask_or_after_a_restart_and_once_the_open_list_holds_it_at_the_second_read(self):
        for mode in ("fake", "http"):
            with self.subTest(board=mode):
                run = Run(self, "--board", mode)
                self.made(run, "north", "NTH-70", open_list=False)
                for _ in range(3):
                    self.assertNotIn("NTH-70", self.read(run, "north"))
                self.assertEqual(self.labels_asked(run, "north"), 0)
                run.ctl("clock", {"forward": 3700})
                self.assertIn('value="start">Start</button>', self.read(run, "north"))
                self.assertEqual(self.labels_asked(run, "north"), 1)

                self.made(run, "south", "STH-70")
                first = self.read(run, "south")                     # the open list holds it: a card with no button yet
                self.assertIn("Its Start button will be here when this page has next read the board.", first)
                self.assertNotIn('value="start"', first)
                self.assertEqual(self.labels_asked(run, "south"), 0)
                self.assertIn('value="start"', self.read(run, "south"))
                self.read(run, "south")
                self.assertEqual(self.labels_asked(run, "south"), 1)

    def test_after_a_restart_the_first_read_shows_it(self):
        run = Run(self)
        self.made(run, "north", "NTH-70", open_list=False)
        self.assertNotIn("NTH-70", self.read(run, "north"))
        self.assertEqual(run.ctl("restart", {})[0], 200)
        self.assertIn('value="start">Start</button>', self.read(run, "north"))

    def test_a_label_the_harness_does_not_know_is_refused(self):
        run = Run(self)
        status, answer = run.ctl("board", {"project": "north", "label": "fdr_nothing"})
        self.assertEqual(status, 400)
        self.assertIn("fdr_start", answer.get("error", ""))


if __name__ == "__main__":
    unittest.main()
