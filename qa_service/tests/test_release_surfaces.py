import json
import re

import helpers  # noqa: F401
from qa.fresh import LISTS_FLOOR_S
from release_case import QA, RELEASE, RELEASE_TOKEN, READ_TOKEN, TAB, DEV, ReleaseCase


class BubbleAndViewTest(ReleaseCase):
    def preamble(self):
        text = self.client.get("/bubble.js", QA).text
        return json.loads(re.search(r"\)\((\{.*\})\);$", text).group(1))

    def test_the_bubbles_second_button_has_the_release_address_only_when_a_release_is_registered(self):
        self.assertEqual(self.preamble()["release_url"], "https://qa.alpha.example.test/release")
        registration, _ = self.registry.read_files("alpha")
        registration["releases"] = []
        self.registry.commit("alpha", registration, None)
        self.client.jars.pop(QA, None)
        self.assertIsNone(self.preamble()["release_url"])

    def test_the_second_button_is_a_plain_link_to_the_top_window_and_the_script_stays_under_its_ceiling(self):
        from qa.handlers.static import _read
        body = _read("bubble.js")
        self.assertIn("second.target = release.target", body)
        self.assertLess(len(body.encode("utf-8")), 12 * 1024)

    def test_the_view_has_a_release_row_that_is_a_link_when_a_release_is_registered(self):
        self.sign_in(host=QA)
        text = self.client.get("/", QA).text
        self.assertIn('href="https://qa.alpha.example.test/release"', text)
        self.assertIn("Open the Release Manager", text)

    def test_the_release_link_opens_in_the_top_window(self):
        self.sign_in(host=QA)
        text = self.client.get("/", QA).text
        self.assertIn('<a href="https://qa.alpha.example.test/release" target="_top">Open the Release Manager</a>', text)

    def test_no_release_row_without_a_release(self):
        registration, _ = self.registry.read_files("alpha")
        registration["releases"] = []
        self.registry.commit("alpha", registration, None)
        self.sign_in(host=QA)
        self.assertNotIn("Release Manager", self.client.get("/", QA).text)


class PageTest(ReleaseCase):
    def test_the_page_is_never_framed_and_has_no_inline_script(self):
        response = self.client.get("/release", RELEASE)
        self.assertEqual(response.status, 200)
        self.assertIn("frame-ancestors 'none'", response.header("Content-Security-Policy"))
        self.assertNotIn("<script", response.text)

    def test_no_origin_may_frame_any_release_path_the_dev_origin_included(self):
        origin = "https://dev.alpha.example.test"
        self.assertIn(origin, self.client.get("/", QA).header("Content-Security-Policy"))       # the view may be framed by it
        token = self.csrf()
        answers = [self.client.get("/release", QA), self.client.get("/release/", QA), self.client.get("/release?frame=1", QA),
                   self.client.get("/release/press", QA),
                   self.client.post("/release/press", QA, {"tab": "App", "version": "0.1.1", "comment": "x", "commit": DEV, "csrf_token": token}),
                   self.client.post("/release/recheck", QA, {"tab": "App", "csrf_token": token}),
                   self.client.post("/release/press", QA, {"tab": "App", "csrf_token": "wrong"}),
                   self.client.get("/release/nothing", QA)]
        for answer in answers:
            policy = answer.header("Content-Security-Policy")
            self.assertIn("frame-ancestors 'none'", policy, answer.status)
            self.assertNotIn(origin, policy)
            self.assertIn("script-src 'self'", policy)

    def test_the_tab_shows_what_is_live_what_a_press_would_ship_and_the_name_and_comment_filled_in(self):
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        text = self.client.get("/release", RELEASE).text
        self.assertIn("v0.1.0", text)                      # what is live
        self.assertIn(DEV, text)                           # what a press would ship
        self.assertIn('name="version" value="0.1.1"', text)
        self.assertIn("v0.1.1", text)
        self.assertIn("Create the release tag", text)
        self.assertIn("Dev is at main's head", text)

    def test_unprotected_release_tags_are_said_and_refuse_nothing(self):
        from qa.githost import Tag
        self.git.tag_table["app"] = {"v0.1.0": Tag("v0.1.0", "a" * 40, False)}
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        text = self.client.get("/release", RELEASE).text
        self.assertIn("not restricting who can create a release tag", text)
        self.assertIn("Create the release tag", text)

    def test_titles_and_comments_are_escaped(self):
        from qa.waiting import Ticket
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        self.assertNotIn("<img src=x", self.client.get("/release", RELEASE).text)
        self.board.rows_by_label = {"label-1": [{"id": "id-1", "identifier": "ACM-1", "title": "<img src=x onerror=1>", "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "status": "in_review",
                                                 "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}]}
        self.board.project_names = {"p1": "App"}
        self.board.comments_by_issue = {"id-1": [{"body": "## What to try\nx", "createdAt": "2026-12-01T09:00:00Z"}]}
        self.board.agent_rows = []
        self.fake.run_behind()
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under an open's read (W-J8)
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        text = self.client.get("/release", RELEASE).text
        self.assertIn("ACM-1", text)
        self.assertNotIn("<img src=x", text)
        self.assertIn("&lt;img src=x", text)

    def test_waiting_tickets_are_listed_with_what_they_mean_and_never_block(self):
        self.board.rows_by_label = {"label-1": [
            {"id": "id-1", "identifier": "ACM-1", "title": "Flagged", "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "status": "in_review",
             "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"},
            {"id": "id-2", "identifier": "ACM-2", "title": "Unflagged", "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "status": "in_review",
             "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}]}
        self.board.project_names = {"p1": "App"}
        for n in (1, 2):
            self.board.comments_by_issue["id-%d" % n] = [{"body": "## What to try\nx", "createdAt": "2026-12-01T09:00:00Z"}]
        from qa.appsite import Flag
        import datetime
        self.site.set("app", DEV, environment="dev", flags=[Flag("new", "ACM-1", datetime.date(2026, 11, 20))])
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        self.fake.run_behind()
        text = self.client.get("/release", RELEASE).text
        flagged = re.search(r"ACM-1</a> Flagged <strong>([^<]+)</strong>", text).group(1)
        unflagged = re.search(r"ACM-2</a> Unflagged <strong>([^<]+)</strong>", text).group(1)
        self.assertEqual((flagged, unflagged), ("ships switched off", "ships live"))
        self.assertIn("Create the release tag", text)
        self.assertIn("ACM-1: Flagged (ships switched off)", text)
        self.assertNotIn("ACM-2: Unflagged", text.split("<textarea")[1].split("</textarea>")[0])


class NoFlagsTest(ReleaseCase):
    releases = [dict(TAB, flags=False)]

    def test_without_flags_everything_waiting_ships_live_and_the_tab_says_so_before_the_press(self):
        self.board.rows_by_label = {"label-1": [{"id": "id-1", "identifier": "ACM-1", "title": "T", "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "status": "in_review",
                                                 "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}]}
        self.board.project_names = {"p1": "App"}
        self.board.comments_by_issue["id-1"] = [{"body": "## What to try\nx", "createdAt": "2026-12-01T09:00:00Z"}]
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        self.fake.run_behind()
        text = self.client.get("/release", RELEASE).text
        self.assertIn("This target has no feature flags", text)
        self.assertLess(text.index("This target has no feature flags"), text.index("Create the release tag"))
        self.assertIn("<strong>ships live</strong>", text)


class SecretsNeverShownTest(ReleaseCase):
    def test_no_token_is_in_any_response_row_or_log_a_press_path_produces(self):
        import logging
        records = []

        class Catch(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())
        handler = Catch()
        logging.getLogger("qa").addHandler(handler)
        self.addCleanup(logging.getLogger("qa").removeHandler, handler)
        self.git.create_answer = __import__("qa.answer", fromlist=["Answer"]).Answer(problem="refused %s %s" % (RELEASE_TOKEN, READ_TOKEN), status=403)
        self.git.create_makes_tag = False
        everything = [self.press().text, self.say(), self.client.get("/release", RELEASE).text]
        for row in self.rows():
            everything.append(json.dumps(row._asdict()))
        everything += records
        self.fake.run_behind()
        everything.append(json.dumps([r._asdict() for r in self.rows()]))
        for token in (RELEASE_TOKEN, READ_TOKEN):
            for text in everything:
                self.assertNotIn(token, text)
