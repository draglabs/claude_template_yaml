"""What was tested on the view, and the harness line on the status page: the latest run for the deployed commit."""
import html
import json

import helpers
import test_view_page as tv
from test_api_harness import SHA2, run
from test_appsite import SHA

HOST = tv.HOST
TWO_APPS = [{"name": "app", "git_project": "acme/app", "board_project": "App", "dev_status_url": "https://dev.example.test/s"},
            {"name": "plugin", "git_project": "acme/plugin", "board_project": "Plugin"}]
NONE = "There is no harness result for this commit."


class RunCase(tv.PageCase):
    def post_run(self, **changes):
        token = helpers.SECRET_VALUES["harness_token"]
        response = self.client.request("POST", "/api/harness", HOST, headers={"Authorization": "Bearer " + token}, origin=None,
                                       raw=json.dumps(run(**changes)).encode())
        self.assertEqual(response.status, 200, response.text)
        return json.loads(response.body)["run"]

    def section4(self):
        text = html.unescape(self.page())
        start = text.index("<h2>What was tested</h2>")
        return text[start:text.index("<h2>Still behind a flag</h2>")]


class LatestRunTest(RunCase):
    def test_the_latest_run_for_the_deployed_commit_is_shown_by_title_with_a_skips_reason_and_a_failures(self):
        self.post_run()
        section = self.section4()
        for words in ("Sign in", "A wrong password is refused", "A locked account says so", "no mail server on dev",
                      "A right password signs in", "the page stayed blank"):
            self.assertIn(words, section)
        self.assertIn("Passed 1, failed 1, skipped 1.", section)
        self.assertIn("Ran ", section)
        self.assertNotIn(NONE, section)
        self.assertIn('href="https://ci.example.test/runs/41" target="_blank" rel="noopener noreferrer"', section)

    def test_the_latest_is_the_latest_to_arrive_whatever_start_the_build_reported(self):
        self.post_run(started="2026-12-03T08:00:00Z", suites=[{"title": "Arrived first", "cases": [{"title": "N", "result": "passed"}]}])
        self.clock.forward(60)
        self.post_run(started="2026-12-03T07:00:00Z", suites=[{"title": "Arrived later", "cases": [{"title": "O", "result": "failed"}]}])
        section = self.section4()
        self.assertIn("Arrived later", section)
        self.assertNotIn("Arrived first", section)

    def test_the_run_for_the_deployed_commit_survives_the_bound_while_newer_runs_for_other_commits_arrive(self):
        self.page()                                   # reads what is deployed
        self.registry_project().store.max_runs_per_app = 2
        self.post_run(suites=[{"title": "For the deployed one", "cases": [{"title": "D", "result": "passed"}]}])
        for _ in range(4):
            self.post_run(commit=SHA2)
        self.assertIn("For the deployed one", self.section4())

    def test_a_newer_run_for_another_commit_is_not_shown_as_current_but_is_kept(self):
        self.post_run(started="2026-12-03T07:00:00Z", suites=[{"title": "For the deployed one", "cases": [{"title": "D", "result": "passed"}]}])
        self.post_run(commit=SHA2, started="2026-12-03T09:00:00Z", suites=[{"title": "For another commit", "cases": [{"title": "A", "result": "failed"}]}])
        section = self.section4()
        self.assertIn("For the deployed one", section)
        self.assertNotIn("For another commit", section)
        self.assertEqual(self.registry_project().store.load_runs()[1], 2)

    def test_only_a_run_for_another_commit_says_no_result_for_this_commit_in_words(self):
        self.post_run(commit=SHA2)
        section = self.section4()
        self.assertIn(NONE, section)
        self.assertIn("no result", section)
        self.assertNotIn("Sign in", section)

    def test_with_no_run_at_all_the_old_sentence_stands(self):
        self.assertIn(NONE, self.section4())

    def test_a_commit_that_is_not_known_says_that_no_result_can_be_matched_and_links_the_harness_page(self):
        self.post_run()
        self.site.fail("app", "the dev status of app answered HTTP 500")
        section = self.section4()
        self.assertIn("The deployed commit is not known, so no harness result can be matched to it.", section)
        self.assertNotIn("Sign in", section)
        self.assertIn('href="/harness/"', section)

    def test_markup_in_a_title_a_reason_and_a_suite_is_escaped(self):
        bad = '<script>alert("x")</script>'
        self.post_run(suites=[{"title": bad, "cases": [{"title": "<b>bold</b>", "result": "skipped", "reason": bad}]}])
        text = self.page()
        self.assertNotIn(bad, text)
        self.assertNotIn("<b>bold</b>", text)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", text)

    def test_the_harness_page_is_linked_from_what_was_tested(self):
        self.assertIn('href="/harness/"', self.section4())

    def test_a_skipped_case_is_never_written_as_passed(self):
        self.post_run(suites=[{"title": "S", "cases": [{"title": "Only skipped", "result": "skipped", "reason": "no mail"}]}])
        section = self.section4()
        self.assertIn("Passed 0, failed 0, skipped 1.", section)


class SeveralAppsTest(RunCase):
    repos = TWO_APPS

    def test_each_app_shows_its_own_latest_run_for_its_own_deployed_commit(self):
        self.site.set("app", SHA)
        self.fake.appsite("alpha").set("app", SHA)
        self.post_run(app="app", suites=[{"title": "Run of app", "cases": [{"title": "A", "result": "passed"}]}])
        self.post_run(app="plugin", suites=[{"title": "Run of plugin", "cases": [{"title": "P", "result": "passed"}]}])
        section = self.section4()
        self.assertIn("Run of app", section)
        self.assertNotIn("Run of plugin", section)             # the plugin has no deployed commit known: its status was not posted
        self.assertIn("<h3>plugin</h3>", section)
        self.assertIn("The deployed commit is not known", section)
