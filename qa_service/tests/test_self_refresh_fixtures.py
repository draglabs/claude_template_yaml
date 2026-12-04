"""The pages and fragments `tests/js/refresh.test.js` runs view.js against are the service's own output: each is drawn here again, from
the fake board, and must equal the file the JavaScript tests read, so the templates and the script's tests cannot drift apart.
`QA_WRITE_FIXTURES=1` writes them instead (after a change to a template, then look at the diff)."""
import os
import re

import test_notes_presses as n
import test_view_page as tv
from qa import fresh

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js", "fixtures")


def normal(text):
    """A form token is made per session: it is the one thing that differs from one run to the next."""
    return re.sub(r'name="csrf_token" value="[^"]+"', 'name="csrf_token" value="CSRF"', text)


class FixturesTest(n.Case):
    def setUp(self):
        super().setUp()
        # Blocked rows (W-H10): how long a ticket has waited is the board's blocked time, so the ages drawn do not run with the clock.
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.board.project_names.update({"p2": "Website"})
        self.page()
        self.fake.run_behind()
        self.app.registry._projects["alpha"].store.set_switch(fresh.SWITCH, True)
        self.found = {}

    def read(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.client.get("/view/version", n.HOST)
        self.fake.run_behind()

    def keep(self, name, response):
        self.assertEqual(response.status, 200, name)
        self.found[name] = normal(response.text)

    def test_the_fixtures_are_what_the_service_draws(self):
        self.keep("page.html", self.client.get("/?tab=p-p1", n.HOST))
        self.keep("fragment_same.html", self.client.get("/view/board?tab=p-p1", n.HOST))
        # ACM-1 finished its round; ACM-3 arrived in App; ACM-2 has a new what to try; ACM-4 arrived in a new tab, Website.
        self.board.rows_by_label["label-1"] = [tv.row(3, (n.L1,), blockedTransitionAt="2026-12-01T11:00:00Z"),
                                               tv.row(4, (n.L1,), projectId="p2", blockedTransitionAt="2026-12-01T12:00:00Z")]
        self.board.comments_by_issue.update({"id-3": [tv.comment("## What to try\ntry three")], "id-4": [tv.comment("## What to try\ntry four")]})
        self.board.comments_by_issue["id-2"].append(tv.comment("## What to try\ntry two, again", "2026-12-01T11:00:00Z"))
        self.read()
        self.keep("fragment_changed.html", self.client.get("/view/board?tab=p-p1", n.HOST))
        # ACM-1 is back, for its final accept: the same section, a new stage.
        self.board.rows_by_label["label-2"].append(tv.row(1, (n.L2,), blockedTransitionAt="2026-12-01T13:00:00Z"))
        self.read()
        self.keep("fragment_back.html", self.client.get("/view/board?tab=p-p1", n.HOST))
        # Every App ticket has left: the App tab goes, and the page asked for it lands on the longest-waiting tab left.
        self.board.rows_by_label = {"label-1": [tv.row(4, (n.L1,), projectId="p2", blockedTransitionAt="2026-12-01T12:00:00Z")], "label-2": [],
                                    "label-4": [n.prow(20)]}
        self.read()
        self.keep("fragment_no_app.html", self.client.get("/view/board?tab=p-p1", n.HOST))
        # A note saved from the section of ACM-1, which has left (W-H7 fix 3): the in-place answer the page gets.
        self.keep("answer_saved_gone.html", self.post("/note", ticket="id-1", round="1", note="typed as it left", do="save",
                                                      identifier="ACM-1", inplace=True))
        writing = os.environ.get("QA_WRITE_FIXTURES") == "1"
        for name, text in self.found.items():
            path = os.path.join(FIXTURES, name)
            if writing:
                os.makedirs(FIXTURES, exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, name + " is not what the service draws now: run with QA_WRITE_FIXTURES=1 and look at the diff")
