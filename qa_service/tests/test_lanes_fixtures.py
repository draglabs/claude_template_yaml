"""W-J5: the pages, fragments and answers `tests/js/lanes.test.js` runs view.js against are the service's own output: each is drawn here
again, from the fake board, and must equal the file the JavaScript tests read. `QA_WRITE_FIXTURES=1` writes them instead."""
import os

import test_lanes_refresh as tl
import test_self_refresh_fixtures as sf
from qa import fresh

FIXTURES = sf.FIXTURES


class LanesFixturesTest(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.store().set_switch(fresh.SWITCH, True)
        self.refresh()
        self.refresh()
        self.found = {}

    def keep(self, name, response):
        self.assertEqual(response.status, 200, name)
        self.found[name] = sf.normal(response.text)

    def test_the_fixtures_are_what_the_service_draws(self):
        self.keep("lanes_page.html", self.client.get("/?tab=p-p1", tl.HOST))
        self.keep("lanes_fragment_same.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        # ACM-41 moves to In review, ACM-45 arrives In progress, ACM-43 leaves.
        rows = self.board.open_rows
        rows[3] = tl.open_row(41, "in_review", "a-ref")
        rows[5] = tl.open_row(45, "in_progress", "a-par")
        self.refresh()
        self.keep("lanes_fragment_moved.html", self.client.get("/view/board?tab=p-p1", tl.HOST))
        # Accept pressed from ACM-2's card: the in-place answer (its block, with the card's part in it).
        self.keep("lanes_answer_accept.html", self.post("/press", ticket="id-2", round="2", kind="accept", identifier="ACM-2", inplace=True))
        writing = os.environ.get("QA_WRITE_FIXTURES") == "1"
        for name, text in self.found.items():
            path = os.path.join(FIXTURES, name)
            if writing:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, name + " is not what the service draws now: run with QA_WRITE_FIXTURES=1 and look at the diff")
