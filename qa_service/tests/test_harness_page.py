"""The harness page: every run, newest first, filtered by commit, suite and case."""
import html
import re
from unittest import mock

import helpers
from qa.handlers import harness as harness_page
from test_api_harness import SHA2, run
from test_appsite import SHA
from test_harness_view import HOST, RunCase

SHA3 = "1111111111111111111111111111111111111111"


def suite(title, *cases):
    return {"title": title, "cases": [{"title": case, "result": "passed"} for case in cases]}


class HarnessPageCase(RunCase):
    def listing(self, query=""):
        response = self.client.get("/harness/" + query, HOST)
        self.assertEqual(response.status, 200)
        return html.unescape(response.text)

    def seed(self):
        self.post_run(commit=SHA, started="2026-12-03T07:00:00Z", suites=[suite("Sign in", "A wrong password is refused")])
        self.post_run(commit=SHA2, started="2026-12-03T08:00:00Z", suites=[suite("Checkout", "A coupon applies")])
        self.post_run(commit=SHA3, started="2026-12-03T09:00:00Z", suites=[suite("Sign in", "A locked account says so"), suite("Search", "A typo still finds it")])

    def commits_listed(self, text):
        return re.findall(r'<td class="qa-commit"><code title="([0-9a-f]{40})">', text)


class ListTest(HarnessPageCase):
    def test_signed_out_is_sent_to_sign_in(self):
        self.client.jars.clear()
        response = self.client.get("/harness/", HOST)
        self.assertEqual((response.status, response.header("Location")), (303, "/signin"))

    def test_runs_are_listed_newest_first_each_with_its_commit_totals_link_and_what_it_is(self):
        self.seed()
        text = self.listing()
        self.assertEqual(self.commits_listed(text), [SHA3, SHA2, SHA])
        self.assertIn("<code title=\"%s\">%s</code>" % (SHA3, SHA3[:7]), text)
        self.assertIn("Passed 2, failed 0, skipped 0", text)
        self.assertIn('href="https://ci.example.test/runs/41" target="_blank" rel="noopener noreferrer"', text)

    def test_a_run_for_the_deployed_commit_says_so_and_another_commits_run_says_it_is_not(self):
        self.seed()
        text = self.listing()
        rows = text.split("<tr")
        deployed = next(row for row in rows if SHA in row)
        other = next(row for row in rows if SHA2 in row)
        self.assertIn("The run shown on the view", deployed)
        self.assertIn("Not the deployed commit", other)
        self.assertNotIn("shown on the view", other)

    def test_an_earlier_run_of_the_deployed_commit_is_not_the_one_shown(self):
        self.post_run(started="2026-12-03T07:00:00Z")
        self.post_run(started="2026-12-03T08:00:00Z")
        text = self.listing()
        self.assertEqual(text.count("The run shown on the view"), 1)
        self.assertIn("An earlier run of the deployed commit", text)

    def test_when_the_deployed_commit_is_not_known_no_run_is_called_current(self):
        self.seed()
        self.site.fail("app", "the dev status of app answered HTTP 500")
        self.client.get("/", HOST)
        self.fake.run_behind()
        self.assertNotIn("shown on the view", self.listing())

    def test_no_run_says_so(self):
        self.assertIn("No harness run has been posted yet.", self.listing())

    def test_markup_posted_by_a_build_is_shown_escaped(self):
        bad = '<img src=x onerror=alert(1)>'
        self.post_run(suites=[{"title": bad, "cases": [{"title": bad, "result": "failed", "reason": bad}]}])
        raw = self.client.get("/harness/?run=1", HOST).text
        self.assertNotIn(bad, raw)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", raw)
        self.assertNotIn(bad, self.client.get("/harness/?suite=img", HOST).text)

    def test_more_runs_than_are_shown_are_capped_with_a_sentence(self):
        for n in range(3):
            self.post_run(started="2026-12-03T0%d:00:00Z" % n)
        with mock.patch.object(harness_page, "RUNS_SHOWN", 2):
            text = self.listing()
        self.assertEqual(len(self.commits_listed(text)), 2)
        self.assertIn("3 runs match; the newest 2 are shown. Narrow the filter to see the others.", text)

    def test_the_release_host_has_no_harness_page(self):
        self.assertEqual(self.client.get("/harness/", "release.alpha.example.test").status, 404)

    def test_only_get_is_allowed(self):
        self.assertEqual(self.client.request("DELETE", "/harness/", HOST).status, 405)


class FilterTest(HarnessPageCase):
    def setUp(self):
        super().setUp()
        self.seed()

    def test_by_commit_full_or_a_prefix_and_in_either_case(self):
        self.assertEqual(self.commits_listed(self.listing("?commit=" + SHA2)), [SHA2])
        self.assertEqual(self.commits_listed(self.listing("?commit=" + SHA2[:6])), [SHA2])
        self.assertEqual(self.commits_listed(self.listing("?commit=" + SHA2[:6].upper())), [SHA2])

    def test_by_suite_title(self):
        self.assertEqual(self.commits_listed(self.listing("?suite=sign+in")), [SHA3, SHA])
        self.assertEqual(self.commits_listed(self.listing("?suite=Search")), [SHA3])

    def test_by_case_title(self):
        self.assertEqual(self.commits_listed(self.listing("?case=coupon")), [SHA2])
        self.assertEqual(self.commits_listed(self.listing("?case=a")), [SHA3, SHA2, SHA])

    def test_a_filter_with_letters_beyond_ascii_finds_the_title(self):
        self.post_run(commit=SHA, suites=[suite("Café ÉCOLE", "Un élève entre")])
        self.assertEqual(self.commits_listed(self.listing("?suite=%C3%89COLE")), [SHA])
        self.assertEqual(self.commits_listed(self.listing("?case=%C3%89L%C3%88VE")), [])       # only ASCII letters ignore case
        self.assertEqual(self.commits_listed(self.listing("?suite=CAF%C3%89")), [SHA])

    def test_filters_combine(self):
        self.assertEqual(self.commits_listed(self.listing("?suite=sign+in&case=locked")), [SHA3])
        self.assertEqual(self.commits_listed(self.listing("?suite=sign+in&commit=" + SHA[:5])), [SHA])
        self.assertEqual(self.commits_listed(self.listing("?suite=Search&case=locked")), [])      # a case in that suite

    def test_a_filter_that_matches_nothing_says_so_and_keeps_what_was_typed(self):
        text = self.listing("?suite=nothing+like+this&commit=abc")
        self.assertIn("No run matches these filters.", text)
        self.assertIn('value="nothing like this"', text)
        self.assertEqual(self.commits_listed(text), [])

    def test_a_commit_that_is_not_hex_matches_nothing_and_is_not_an_error(self):
        self.assertIn("No run matches these filters.", self.listing("?commit=%25%27+or+1%3D1"))

    def test_the_filters_are_a_get_form_that_needs_no_script(self):
        text = self.listing()
        form = text[text.index('<form method="get"'):]
        form = form[:form.index("</form>")]
        for name in ("commit", "suite", "case"):
            self.assertIn('name="%s"' % name, form)
        self.assertNotRegex(text, r"<script(?![^>]*\bsrc=)")      # a script is only ever a file of this origin


class DetailTest(HarnessPageCase):
    def test_a_run_opens_to_its_suites_and_cases_with_reasons(self):
        self.post_run()
        text = self.listing("?run=1")
        for words in ("Sign in", "A wrong password is refused", "A locked account says so", "no mail server on dev",
                      "A right password signs in", "the page stayed blank"):
            self.assertIn(words, text)

    def test_a_list_without_a_run_open_does_not_show_cases(self):
        self.post_run()
        self.assertNotIn("A locked account says so", self.listing())

    def test_a_run_that_is_not_there_is_said(self):
        self.assertIn("There is no run with that number.", self.listing("?run=99"))
        self.assertIn("There is no run with that number.", self.listing("?run=abc"))

    def test_a_run_the_filters_do_not_list_is_still_opened(self):
        self.post_run()
        text = self.listing("?run=1&suite=nothing")
        self.assertIn("A locked account says so", text)
        self.assertIn("No run matches these filters.", text)

    def test_the_open_link_keeps_the_filters(self):
        self.post_run()
        self.assertIn("run=1&suite=sign+in", self.listing("?suite=sign+in").replace("&amp;", "&"))


class WindowTest(HarnessPageCase):
    def test_the_harness_page_is_one_of_the_windows_own_entries_and_keeps_the_frame_marker(self):
        for path, expected in (("/", '<a href="/harness/">Harness runs</a>'), ("/status", '<a href="/harness/">Harness runs</a>'),
                               ("/?frame=1", '<a href="/harness/?frame=1">Harness runs</a>')):
            self.assertIn(expected, html.unescape(self.client.get(path, HOST).text), path)
        text = html.unescape(self.client.get("/harness/?frame=1", HOST).text)
        self.assertIn('data-qa-framed="1"', text)
        self.assertIn('action="/signout?frame=1"', text)
        self.assertIn('<a href="/harness/?frame=1">Harness runs</a>', text)


class StatusPageTest(HarnessPageCase):
    def status(self):
        self.client.get("/status", HOST)
        self.fake.run_behind()
        return html.unescape(self.client.get("/status", HOST).text)

    def test_the_status_page_shows_the_same_latest_run_as_counts_and_a_link(self):
        self.post_run()
        text = self.status()
        self.assertIn("Latest harness result for this commit: Passed 1, failed 1, skipped 1.", text)
        self.assertIn('href="https://ci.example.test/runs/41" target="_blank" rel="noopener noreferrer"', text)
        self.assertNotIn("There is no harness result for this commit.", text)

    def test_a_run_for_another_commit_leaves_the_old_sentence(self):
        self.post_run(commit=SHA2)
        text = self.status()
        self.assertIn("There is no harness result for this commit.", text)
        self.assertNotIn("Passed 1", text)


class FramedLinksTest(HarnessPageCase):
    def test_every_link_to_the_harness_page_keeps_the_frame_marker(self):
        self.post_run()
        for path in ("/?frame=1", "/status?frame=1"):
            text = html.unescape(self.client.get(path, HOST).text)
            self.assertNotIn('href="/harness/"', text, path)
            self.assertIn('href="/harness/?frame=1"', text, path)
        self.site.fail("app", "the dev status of app answered HTTP 500")
        self.client.get("/status?frame=1", HOST)
        self.fake.run_behind()
        self.clock.forward(60)
        text = html.unescape(self.client.get("/status?frame=1", HOST).text)
        self.assertIn('<a href="/harness/?frame=1">Every harness run</a>', text)


class StatusCommitRuleTest(HarnessPageCase):
    """The status page asks the same question as the view: the commit that is the app's present word."""
    repos = [{"name": "app", "git_project": "acme/app", "board_project": "App", "dev_status_url": "https://dev.example.test/s"},
             {"name": "plugin", "git_project": "acme/plugin", "board_project": "Plugin"}]

    def status(self):
        self.client.get("/status", HOST)
        self.fake.run_behind()
        self.clock.forward(60)
        return html.unescape(self.client.get("/status", HOST).text)

    def test_an_app_that_stopped_answering_is_not_shown_with_a_result_for_the_commit_it_once_said(self):
        self.post_run(app="app")
        self.assertIn("Passed 1, failed 1, skipped 1.", self.status())
        self.fake.appsite("alpha").fail("app", "the dev status of app answered HTTP 500")
        text = self.status()
        self.assertNotIn("Passed 1, failed 1, skipped 1.", text)
        self.assertIn("The deployed commit is not known, so no harness result can be matched to it.", text)
        self.assertIn('<a href="/harness/">Every harness run</a>', text)

    def test_an_app_with_no_status_at_all_says_the_commit_is_not_known(self):
        text = self.status()
        plugin = text[text.index("<h2>plugin</h2>"):]
        self.assertIn("The deployed commit is not known, so no harness result can be matched to it.", plugin)
        self.assertNotIn("There is no harness result for this commit.", plugin)
