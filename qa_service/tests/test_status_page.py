import html
import json
import re
import unittest

import helpers
import test_view_page as tv
from qa import statuspage
from qa.answer import Answer
from qa.fakes.services import FakeServices
from qa.githost import Ahead
from qa.wsgi import App

HOST, SHA, SHA2 = tv.HOST, tv.SHA, tv.SHA2
SHA3 = "1111111111111111111111111111111111111111"
REPOS = [{"name": "web", "git_project": "acme/web", "board_project": "Web",
          "dev_status_url": "https://dev.example.test/s", "prod_status_url": "https://web.example.test/s"},
         {"name": "api", "git_project": "acme/api", "board_project": "Api", "dev_status_url": "https://api-dev.example.test/s"},
         {"name": "plugin", "git_project": "acme/plugin", "board_project": "Plugin"}]


def post(case, body, token=helpers.SECRET_VALUES["harness_token"]):
    return case.client.request("POST", "/api/status", HOST, headers={"Authorization": "Bearer " + token}, origin=None,
                               raw=json.dumps(body).encode())


def posted(app, environment, commit, **changes):
    data = {"app": app, "environment": environment, "commit": commit, "committed_at": "2026-12-01T10:00:00Z",
            "deployed_at": "2026-12-02T11:00:00Z", "version": None if environment == "dev" else "v2.0.0",
            "flags": [] if environment == "dev" else None}
    data.update(changes)
    return data


class StatusCase(tv.PageCase):
    repos = REPOS

    def status(self):
        response = self.client.get("/status", HOST)
        self.assertEqual(response.status, 200)
        return html.unescape(response.text)

    def open_and_refresh(self):
        self.status()
        self.fake.run_behind()
        return self.status()


class ThreeAppsTest(StatusCase):
    """One registration, three apps: web asked on dev and live, api asked on dev only, plugin with no address."""

    def setUp(self):
        super().setUp()
        self.site.set("web", SHA, flags=[])
        self.site.set("web", SHA2, environment="production", deployed_at="2026-12-01T12:00:00Z")
        self.site.set("api", SHA3, flags=[])

    def test_each_app_shows_dev_and_live_from_its_own_source(self):
        post(self, posted("plugin", "dev", "a" * 40))
        post(self, posted("plugin", "production", "b" * 40))
        post(self, posted("api", "production", "c" * 40))      # api's live has no address: its build posts
        text = self.status()
        for heading in ("<h2>web</h2>", "<h2>api</h2>", "<h2>plugin</h2>"):
            self.assertIn(heading, text)
        self.assertEqual(sorted(self.site.calls), [("api", "dev"), ("web", "dev"), ("web", "production")])   # no address, no ask
        for commit in (SHA, SHA2, SHA3, "a" * 40, "b" * 40, "c" * 40):
            self.assertIn(commit, text, commit)
        self.assertIn("Posted less than a minute ago.", text)
        self.assertIn("Answered less than a minute ago.", text)
        self.assertIn("v2.0.0", text)

    def test_an_app_with_no_status_address_and_nothing_posted_says_so_in_words(self):
        text = self.status()
        self.assertIn("No dev status of plugin has been posted yet.", text)
        self.assertIn("No production status of plugin has been posted yet.", text)
        self.assertIn("No production status of api has been posted yet.", text)

    def test_what_the_app_answers_wins_over_what_its_build_posted(self):
        post(self, posted("web", "dev", "d" * 40))
        text = self.status()
        self.assertIn(SHA, text)
        self.assertNotIn("d" * 40, text)

    def test_an_app_that_stops_answering_shows_when_it_last_did_and_what_it_said_then(self):
        self.status()
        self.fake.run_behind()
        self.clock.forward(3 * 3600)
        self.site.fail("web", "the dev status of web did not answer in time")
        self.status()
        self.fake.run_behind()
        self.clock.forward(120)
        text = self.status()
        self.assertIn("not answering", text)
        self.assertIn("the dev status of web did not answer in time", text)
        self.assertIn("It last answered 3 hours ago, and then said this.", text)
        self.assertIn(SHA, text)                                   # what it said then, labelled as such
        self.assertIn("The latest ask was 2 minutes ago.", text)

    def test_a_post_is_not_shown_as_current_for_an_app_that_is_asked_and_does_not_answer(self):
        self.status()
        self.fake.run_behind()
        post(self, posted("web", "dev", "d" * 40))
        self.site.fail("web", "the dev status of web could not be reached (OSError)")
        self.status()
        self.fake.run_behind()
        text = self.status()
        self.assertNotIn("d" * 40, text)
        self.assertIn("could not be reached (OSError)", text)

    def test_an_app_that_never_answered_is_not_answering_and_nothing_is_guessed(self):
        self.site.fail("web", "the dev status of web answered HTTP 500")
        text = self.open_and_refresh()
        self.assertIn("answered HTTP 500", text)
        self.assertIn("It has not answered since this service began asking.", text)

    def test_the_fault_of_an_answer_for_another_app_is_shown_in_words(self):
        self.site.fail("web", "the dev status of web: its answer is for another app: it said api, not web")
        self.assertIn("another app", self.open_and_refresh())

    def test_the_latest_harness_result_for_the_dev_commit_is_the_one_handed_in_and_no_result_is_said_in_words(self):
        self.assertIn("There is no harness result for this commit.", self.status())
        project = self.registry_project()
        page = statuspage.build(project.registration, project.store.load_list(), project.store.load_accepted(), project.store.load_statuses(),
                                project.store.load_aheads(), self.clock(), {"web": {"words": "passed 12, failed 0", "url": "https://ci.example.test/1", "label": "The run"}})
        by_name = {app["name"]: app for app in page["apps"]}
        self.assertEqual(by_name["web"]["harness"]["words"], "passed 12, failed 0")
        self.assertIn("no harness result", by_name["api"]["harness"]["words"].lower())
        self.assertEqual(by_name["api"]["harness"]["url"], "")

    def test_framed_the_page_keeps_the_frame_marker_in_its_links_and_the_view_lists_the_status_page(self):
        text = html.unescape(self.client.get("/status?frame=1", HOST).text)
        self.assertIn('data-qa-framed="1"', text)
        self.assertIn('<a href="/status?frame=1">What is running where</a>', text)
        self.assertIn('action="/signout?frame=1"', text)
        self.assertIn('target="_top" rel="noopener">Back to the site', text)
        self.assertIn('<a href="/status">What is running where</a>', html.unescape(self.client.get("/", HOST).text))
        self.assertEqual(helpers.Client(self.client.app).get("/status?frame=1", HOST).header("Location"), "/signin?frame=1")

    def test_the_page_needs_a_sign_in_and_belongs_to_the_qa_host(self):
        self.assertEqual(helpers.Client(self.client.app).get("/status", HOST).status, 303)
        retired = "release.alpha.example.test"       # a name an earlier registration held; it is not registered now
        self.assertEqual(self.client.get("/status", retired).status, 404)
        self.assertEqual(self.client.get("/signin", retired).status, 404)

    def test_no_key_or_token_is_on_the_page_and_markup_in_a_failure_is_escaped(self):
        self.site.fail("web", "failed " + tv.MARKUP)
        raw = self.client.get("/status", HOST).text
        self.fake.run_behind()
        raw += self.client.get("/status", HOST).text
        self.assertNotIn("<script>", raw)
        self.assertIn("&lt;script&gt;", raw)
        for value in helpers.SECRET_VALUES.values():
            self.assertNotIn(value, raw)


class OneAskRaisesTest(StatusCase):
    def test_one_apps_ask_that_raises_is_that_apps_problem_and_no_other_apps_status_is_dropped(self):
        self.site.set("web", SHA, flags=[])
        self.site.set("web", SHA2, environment="production")
        self.site.set("api", SHA3, flags=[])
        self.status()
        self.fake.run_behind()
        self.assertIn(SHA3, self.status())
        newer = "2" * 40
        self.site.set("web", newer, flags=[])
        real = self.site.status

        def status(app, environment):
            if app == "api":
                raise RuntimeError("SECRET text")
            return real(app, environment)

        self.site.status = status
        self.clock.forward(60)
        with self.assertLogs("qa", "ERROR") as logged:
            self.status()
            self.fake.run_behind()
        self.assertNotIn("SECRET", "".join(logged.output))
        text = self.status()
        self.assertIn(newer, text)                                 # web's new answer was kept
        api = text[text.index("<h2>api</h2>"):text.index("<h2>plugin</h2>")]
        self.assertIn("not answering", api)
        self.assertIn("failed unexpectedly (RuntimeError)", api)
        self.assertIn(SHA3, api)                                   # api's last answer, labelled as old


class AheadTest(StatusCase):
    def setUp(self):
        super().setUp()
        self.site.set("web", SHA, flags=[])
        self.site.set("web", SHA2, environment="production")
        self.git = self.fake.githost("alpha")
        self.git.ahead["web"] = Answer(value=Ahead(3, False))

    def test_the_page_opens_without_the_git_host_and_the_count_arrives_behind_it(self):
        text = self.status()
        self.assertEqual(self.git.calls, [])
        self.assertIn("Not read yet", text)
        self.assertEqual(self.fake.run_behind(), 1)
        self.assertEqual(self.git.calls, [("web", SHA2, SHA)])      # one read, live as the base and dev as the head
        text = self.status()
        self.assertIn("Dev is 3 commits ahead of live.", text)
        self.assertIn("Read less than a minute ago.", text)

    def test_the_count_is_kept_ten_minutes_with_its_age_shown_and_asked_again_after(self):
        self.open_and_refresh()
        self.clock.forward(9 * 60)
        text = self.open_and_refresh()
        self.assertEqual(len(self.git.calls), 1)
        self.assertIn("Read 9 minutes ago.", text)
        self.clock.forward(2 * 60)
        self.git.ahead["web"] = Answer(value=Ahead(5, False))
        self.open_and_refresh()
        self.assertEqual(len(self.git.calls), 2)
        self.assertIn("Dev is 5 commits ahead of live.", self.status())

    def test_a_new_commit_on_dev_is_counted_at_once_not_after_ten_minutes(self):
        self.open_and_refresh()
        self.site.set("web", SHA3, flags=[])
        self.clock.forward(30)
        self.open_and_refresh()
        self.assertEqual(self.git.calls[-1], ("web", SHA2, SHA3))

    def test_the_same_commit_on_both_is_said_and_asks_the_git_host_nothing(self):
        self.site.set("web", SHA, environment="production")
        self.assertIn("Dev and live are on the same commit.", self.open_and_refresh())
        self.assertEqual(self.git.calls, [])

    def test_a_count_of_zero_for_different_commits_says_dev_may_be_behind(self):
        self.git.ahead["web"] = Answer(value=Ahead(0, False))
        text = self.open_and_refresh()
        self.assertIn("Dev has no commit that live lacks, so dev may be behind live.", text)
        self.assertNotIn("0 commits ahead", text)

    def test_a_status_page_opened_while_the_views_read_runs_still_gets_its_count_behind_it(self):
        self.status()                      # the first open: the board and apps in the request, the rest queued
        self.fake.run_behind()
        self.client.get("/", HOST)         # the view's read is scheduled and holds the lock until it is run
        self.git.calls.clear()
        self.git.ahead["web"] = Answer(value=Ahead(2, False))
        self.clock.forward(11 * 60)
        self.assertIn("Read 11 minutes ago.", self.status())     # the count is asked again behind the page, queued behind the other read
        self.assertEqual(self.git.calls, [])
        self.fake.run_behind()                             # the view's read ends and runs the queued step
        self.assertEqual(len(self.git.calls), 1)
        self.assertIn("Dev is 2 commits ahead of live.", self.status())

    def test_a_count_the_git_host_capped_says_so(self):
        self.git.ahead["web"] = Answer(value=Ahead(100, True))
        text = self.open_and_refresh()
        self.assertIn("Dev is at least 100 commits ahead of live.", text)
        self.assertIn("cut its comparison short", text)

    def test_a_git_host_that_fails_is_said_and_no_count_is_guessed(self):
        self.git.ahead["web"] = Answer(problem="counting the commits of web between two commits: the git host refused the read-only token (HTTP 401)")
        text = self.open_and_refresh()
        self.assertIn("refused the read-only token (HTTP 401)", text)
        self.assertNotIn("commits ahead of live", text)
        self.open_and_refresh()
        self.assertEqual(len(self.git.calls), 1)                   # not again within the retry wait

    def test_without_a_known_live_commit_it_says_why_there_is_no_count(self):
        self.site.fail("web", "the production status of web answered HTTP 500", "production")
        text = self.open_and_refresh()
        self.assertIn("Not known: it needs a commit on both dev and live", text)
        self.assertEqual(self.git.calls, [])


class AcceptedTest(StatusCase):
    def setUp(self):
        super().setUp()
        self.site.set("web", SHA, flags=[])
        self.site.set("web", SHA2, environment="production", deployed_at="2026-12-01T12:00:00Z")
        self.board.project_names = {"p1": "Web", "p2": "Api"}
        self.board.rows_by_label = {"label-3": [tv.row(1, labels=[{"id": "label-3", "name": "lead_review"}], updatedAt="2026-12-02T10:00:00Z", title="Newly accepted")]}
        self.board.rows_by_status = {"done": [tv.row(2, updatedAt="2026-11-20T10:00:00Z", title="Shipped long ago", status="done"),
                                              tv.row(3, projectId="p2", updatedAt="2026-12-02T10:00:00Z", title="Accepted for the api", status="done"),
                                              tv.row(4, updatedAt="2026-12-02T10:00:00Z", title="Not done at all", status="in_progress")]}

    def test_accepted_tickets_changed_after_the_live_deploy_are_listed_under_the_apps_board_project(self):
        text = self.open_and_refresh()
        web = text[text.index("<h2>web</h2>"):text.index("<h2>api</h2>")]
        api = text[text.index("<h2>api</h2>"):text.index("<h2>plugin</h2>")]
        self.assertIn("Newly accepted", web)
        self.assertNotIn("Shipped long ago", web)
        self.assertNotIn("Accepted for the api", web)
        self.assertIn("Accepted for the api", api)
        self.assertNotIn("Not done at all", text)         # a row the board sent that is not done is not accepted
        self.assertIn("goes by the board's dates", text)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', text)

    def test_how_long_an_accepted_ticket_has_waited_is_measured_to_when_the_list_was_read_not_to_now(self):
        first = self.open_and_refresh()
        self.clock.forward(5 * 3600)
        later = self.open_and_refresh() if False else self.client.get("/status", HOST).text
        words = re.findall(r"Newly accepted.{0,400}", later, re.S)[0]
        shown = lambda text: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))     # noqa: E731
        before = re.search(r"Newly accepted.*? (\d+ \w+)", shown(re.findall(r"Newly accepted.{0,400}", first, re.S)[0])).group(1)
        after = re.search(r"Newly accepted.*? (\d+ \w+)", shown(words)).group(1)
        self.assertEqual(before, after)                       # the same duration: it did not run on with the page's clock
        self.assertIn("as of 5 hours ago", shown(words))

    def test_with_no_live_status_every_accepted_ticket_of_the_board_project_counts_and_it_says_so(self):
        self.site.fail("web", "down", "production")
        text = self.open_and_refresh()
        web = text[text.index("<h2>web</h2>"):text.index("<h2>api</h2>")]
        self.assertIn("Shipped long ago", web)
        self.assertIn("No live status is known, so every accepted ticket", web)

    def test_nothing_waiting_is_said_in_words(self):
        self.board.rows_by_label, self.board.rows_by_status = {}, {}
        self.assertIn("No accepted ticket of Web is waiting for a release.", self.open_and_refresh())

    def test_a_board_that_cannot_be_read_says_the_tickets_are_not_known(self):
        self.board.problems["who_am_i"] = "asking the board could not be done: unreachable"
        self.assertIn("The board cannot be reached", self.status())

    def test_a_read_of_the_accepted_tickets_that_fails_is_said_and_the_page_stands(self):
        self.board.problems["issues_with_status"] = "reading the tickets in one status could not be done: HTTP 500"
        text = self.open_and_refresh()
        self.assertIn("the tickets accepted for a release could not be read", text)
        self.assertIn("<h2>web</h2>", text)

    def test_a_list_too_large_to_read_says_so_on_the_page_and_not_that_nothing_is_waiting(self):
        self.board.problems["issues_with_status"] = "reading the tickets in one status could not be done: its answer is larger than the 4000 kB this page reads"
        text = self.open_and_refresh()
        self.assertIn("larger than the 4000 kB", text)
        self.assertNotIn("is waiting for a release.", text)


if __name__ == "__main__":
    unittest.main()
