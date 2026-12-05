"""The pages and fragments `tests/js/archive.test.js` runs view.js against are the service's own output (W-H11): each is drawn here again,
from the fake board, and must equal the file the JavaScript tests read. `QA_WRITE_FIXTURES=1` writes them instead (after a change to a
template, then look at the diff)."""
import os

import test_archive as ta
from qa import fresh
from test_self_refresh_fixtures import FIXTURES, normal

HOST = ta.HOST


class ArchiveFixturesTest(ta.Case):
    def setUp(self):
        super().setUp()
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.store().set_switch(fresh.SWITCH, True)
        self.board.comments_by_issue["id-125"] = [ta.rundown("## Rundown\n**All met.**")]
        self.opened()
        self.found = {}

    def keep(self, name, response):
        self.assertEqual(response.status, 200, name)
        self.found[name] = normal(response.text)

    def test_the_fixtures_are_what_the_service_draws(self):
        self.keep("archive_waiting_page.html", self.client.get("/?tab=p-p1", HOST))
        self.keep("archive_page.html", self.client.get("/?tab=p-p1&sub=archive", HOST))
        self.keep("archive_section.html", self.client.get("/archive/items?tab=p-p1", HOST))
        self.keep("archive_more_1.html", self.client.get("/archive/items?tab=p-p1&after=a-ACM-116&count=10", HOST))
        self.keep("archive_more_2.html", self.client.get("/archive/items?tab=p-p1&after=a-ACM-106&count=20", HOST))
        self.keep("archive_rundown_reading.html", self.client.get("/archive/rundown?ticket=id-125", HOST))
        self.fake.run_behind()
        self.keep("archive_rundown_read.html", self.client.get("/archive/rundown?ticket=id-125", HOST))
        # ACM-126 was accepted, and ACM-124 reopened: the first ten moved.
        self.board.rows_by_status["done"] = [one for one in self.rows if one["id"] != "id-124"] + [ta.closed(126)]
        self.clock.forward(ta.archive.LIST_EVERY_S)
        self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.fake.run_behind()
        self.keep("archive_section_moved.html", self.client.get("/archive/items?tab=p-p1", HOST))
        # A held note on ACM-117 (the board kept the comment's answer), then Send again once the board answers, on a board that reopens
        # a closed ticket on a comment, the list read again at once (W-H11 fix-1 F1).
        self.board.answer_lost["add_comment"] = "comment"
        self.post("/notify", ticket="id-117", round=ta.archive.ROUND, note="held one", tab="p-p1", sub="archive")
        self.board.answer_lost.clear()
        self.keep("archive_held_page.html", self.client.get("/?tab=p-p1&sub=archive", HOST))
        ta.SendTest.reopening_board_read_at_once(self)
        self.keep("archive_resend_answer.html", self.post("/notify", ticket="id-117", round=ta.archive.ROUND, resend="yes", tab="p-p1",
                                                          sub="archive", inplace=True))
        writing = os.environ.get("QA_WRITE_FIXTURES") == "1"
        for name, text in self.found.items():
            path = os.path.join(FIXTURES, name)
            if writing:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, name + " is not what the service draws now: run with QA_WRITE_FIXTURES=1 and look at the diff")
