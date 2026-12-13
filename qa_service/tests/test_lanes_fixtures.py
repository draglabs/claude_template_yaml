"""W-J5: the pages, fragments and answers `tests/js/lanes.test.js` runs view.js against are the service's own output: each is drawn here
again, from the fake board, and must equal the file the JavaScript tests read. `QA_WRITE_FIXTURES=1` writes them instead."""
import os

import test_lanes_refresh as tl
import test_start_press as tsp
import test_refresh_fixtures as sf
import test_team_round_http as tt
import test_view_page as tv
from qa import lane_filter

FIXTURES = sf.FIXTURES


class LanesFixturesTest(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.refresh()
        self.refresh()
        self.found = {}

    def keep(self, name, response):
        self.assertEqual(response.status, 200, name)
        self.found[name] = sf.normal(response.text)

    def check(self):
        writing = os.environ.get("QA_WRITE_FIXTURES") == "1"
        for name, text in self.found.items():
            path = os.path.join(FIXTURES, name)
            if writing:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, name + " is not what the service draws now: run with QA_WRITE_FIXTURES=1 and look at the diff")

    def test_the_fixtures_are_what_the_service_draws(self):
        self.keep("lanes_page.html", self.client.get("/?tab=p-p1", tl.HOST))
        # ACM-41 moves to In review, ACM-45 arrives In progress, ACM-43 leaves.
        rows = self.board.open_rows
        rows[3] = tl.open_row(41, "in_review", "a-ref")
        rows[5] = tl.open_row(45, "in_progress", "a-par")
        self.refresh()
        self.keep("lanes_fragment_moved.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        # Accept pressed from ACM-2's card: the in-place answer (its block, with the card's part in it).
        self.keep("lanes_answer_accept.html", self.post("/press", ticket="id-2", round="2", kind="accept", identifier="ACM-2", inplace=True))
        self.check()

    def test_a_card_with_a_section_changes_lane(self):
        # Fix-1 (F2): ACM-2 goes back from the final accept to round 1: its section's block changes, and its card, still In Review
        # (both rounds are, W-J22), has "Open to try" in place of Accept.
        self.board.rows_by_label = {"label-1": [tv.row(1, (tv.L1,)), tv.row(2, (tv.L1,))], "label-2": [],
                                    "label-4": self.board.rows_by_label["label-4"]}
        self.board.issues["id-2"]["labels"] = [tv.L1]
        self.board.open_rows[1] = tl.open_row(2, "blocked", "a-builder", (tv.L1,))
        self.refresh()
        self.keep("lanes_fragment_lane.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.check()

    def test_a_ticket_with_a_section_leaves_the_board(self):
        # Fix-1 (F2, F3): ACM-2 is closed by another hand: its card and its section go; a press from the page drawn before says, at
        # the top of the page, that the ticket is not in the list (an answer drawn outside its section).
        self.board.rows_by_label = {"label-1": self.board.rows_by_label["label-1"], "label-2": [],
                                    "label-4": self.board.rows_by_label["label-4"]}
        del self.board.open_rows[1]
        self.refresh()
        self.keep("lanes_fragment_gone.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.keep("lanes_answer_gone.html", self.post("/press", ticket="id-2", round="2", kind="accept", identifier="ACM-2", inplace=True))
        self.check()

    def test_a_draft_is_kept_for_a_ticket_whose_card_presses(self):
        # A note saved as a draft on ACM-2 (in another window): its block changes and its card's Accept becomes "Open to accept",
        # so the draft is seen before it goes with a press. The board's own print does not move: only the block's.
        self.assertEqual(self.post("/note", ticket="id-2", round="2", note="kept as a draft", do="save").status, 303)
        self.keep("lanes_fragment_draft.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.assertIn('data-qa-card-open="t-ACM-2">Open to accept</a>', self.found["lanes_fragment_draft.html"])
        self.check()

    def test_a_ticket_closes_into_complete(self):
        # W-J19: ACM-301 is closed (on another board project's ticket list nothing moves): the closed list read again holds it, and the
        # board's Complete lane is all that changes.
        import test_archive as ta
        self.board.rows_by_status = {"done": [ta.closed(301, day=31)]}
        self.clock.forward(ta.archive.LIST_EVERY_S)
        self.client.get("/view/version", tl.HOST)
        self.fake.run_behind()
        self.keep("lanes_fragment_closed.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.assertIn('data-qa-closed="a-ACM-301"', self.found["lanes_fragment_closed.html"])
        self.check()

    def test_the_bubbles_window(self):
        # W-J16: the window is the page drawn by the same code, its frame's body class the one hook of its layout.
        self.keep("lanes_page_framed.html", self.client.get("/?tab=p-p1&frame=1", tl.HOST))
        self.check()


class PhaseFixturesTest(tl.LanesCase):
    """W-J6: the board narrowed to a phase (ACM-2 and ACM-43 carry goal-2), and its fragment after a ticket in the phase moved."""
    keep, check = LanesFixturesTest.keep, LanesFixturesTest.check

    def setUp(self):
        super().setUp()
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.found = {}

    def test_a_narrowed_board(self):
        self.board.open_rows[1]["goalId"] = "goal-2"
        self.board.open_rows[5]["goalId"] = "goal-2"
        self.refresh()
        self.keep("lanes_phase_page.html", self.client.get("/?tab=p-p1&phase=goal-2", tl.HOST))
        self.board.open_rows[5] = tl.open_row(43, "in_review", "a-ref", goalId="goal-2")
        self.refresh()
        self.keep("lanes_phase_fragment.html", self.client.get("/view/board?tab=p-p1&phase=goal-2", tl.HOST))
        # Both leave the phase: the App tab has no ticket in it, so the fragment asked for App is of the tab the service would open.
        self.board.open_rows[1]["goalId"] = None
        self.board.open_rows[5]["goalId"] = None
        self.refresh()
        self.keep("lanes_phase_fragment_no_app.html", self.client.get("/view/board?tab=p-p1&phase=goal-2", tl.HOST))
        self.assertNotIn('data-qa-tab="p-p1"', self.found["lanes_phase_fragment_no_app.html"])
        self.check()


class TagFilterFixturesTest(tl.LanesCase):
    """W-J23: the lanes' filter, switched on: the page and its fragment with no choice, the fragment with In Review narrowed to fdr_qa_1
    and the fragment with that choice and fdr_qa_2 (what a button's click draws)."""
    keep, check = LanesFixturesTest.keep, LanesFixturesTest.check

    def setUp(self):
        super().setUp()
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.refresh()
        self.refresh()
        self.found = {}
        self.store().set_switch(lane_filter.SWITCH, True)

    def test_the_lanes_filter(self):
        self.keep("lanes_tags_page.html", self.client.get("/?tab=p-p1", tl.HOST))
        self.keep("lanes_tags_fragment_none.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.keep("lanes_tags_fragment_one.html", self.client.get("/view/board?tab=p-p1&tags=in_review:fdr_qa_1", tl.HOST))
        self.keep("lanes_tags_fragment_two.html", self.client.get("/view/board?tab=p-p1&tags=in_review:fdr_qa_1,fdr_qa_2", tl.HOST))
        # fdr_qa_1 leaves In Review (ACM-1 carries fdr_qa_2 now): the choice drawn is none, though the address still asks for it.
        self.board.open_rows[0] = tl.open_row(1, "in_review", None, (tv.L2,), assigneeUserId="u-founder")
        self.board.issues["id-1"]["labels"] = [tv.L2]
        self.board.rows_by_label["label-1"], self.board.rows_by_label["label-2"] = [], [tv.row(1, (tv.L2,)), tv.row(2, (tv.L2,))]
        self.refresh()
        self.keep("lanes_tags_fragment_left.html", self.client.get("/view/board?tab=p-p1&tags=in_review:fdr_qa_1", tl.HOST))
        self.assertIn('data-qa-lanes data-qa-tags="">', self.found["lanes_tags_fragment_left.html"])
        self.assertIn('data-qa-tags=""', self.found["lanes_tags_page.html"])
        self.assertIn(">1 of 3<", self.found["lanes_tags_fragment_one.html"])
        self.check()


class StartFixturesTest(tsp.Case):
    """W-J16 (b): a Start ticket waiting on an open blocker (ACM-31), its page and the in-place answer to its Start."""
    keep, check = LanesFixturesTest.keep, LanesFixturesTest.check

    def test_a_start_pressed_while_its_blocker_is_open(self):
        self.found = {}
        self.page()
        self.keep("lanes_start_page.html", self.client.get("/?tab=p-p1", tl.HOST))
        self.keep("lanes_start_answer.html", self.press(31))
        self.check()




class TeamFixturesTest(tt.TeamCase):
    """W-J12: the team round. ACM-46 carries fdr_blocked (Open to answer), ACM-47 is slow In progress (Ask the team)."""
    keep, check = LanesFixturesTest.keep, LanesFixturesTest.check

    def test_the_team_round(self):
        self.found = {}
        self.keep("lanes_team_page.html", self.client.get("/?tab=p-p1", tl.HOST))
        self.keep("lanes_team_fragment.html", self.client.get("/view/board?tab=p-p1", tl.HOST))      # both team rounds there
        self.keep("lanes_team_page_framed.html", self.client.get("/?tab=p-p1&frame=1", tl.HOST))
        self.keep("lanes_team_asked.html", self.client.get("/view/asked?key=t-ACM-46", tl.HOST))
        # ACM-46 is answered on the board (its label off, a run on it) and a run picks ACM-47 up: both team rounds go.
        rows = self.board.open_rows
        rows[-2] = tl.open_row(46, "in_progress", "a-par", activeRun={"id": "run-46"})
        rows[-1]["activeRun"] = {"id": "run-47"}
        self.refresh()
        self.keep("lanes_team_fragment_gone.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        self.assertIsNone(tt.article(self.found["lanes_team_fragment_gone.html"], "ACM-46"))
        # Notify the team from ACM-47's panel, still on a page drawn before: the service's own answer, his note kept as a draft.
        self.keep("lanes_team_answer_left.html", self.notify(ticket="id-47", note="typed in the stale panel", identifier="ACM-47"))
        self.check()
