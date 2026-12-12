import html
import re
from datetime import date

import helpers
from qa import view
from qa.fresh import LISTS_FLOOR_S
from qa.answer import Answer
from qa.appsite import Flag
from qa.board import Identity
from qa.fakes.services import FakeServices
from qa.wsgi import App

HOST = "qa.alpha.example.test"
PW = "alpha password one"
SHA = "0123456789abcdef0123456789abcdef01234567"
SHA2 = "fedcba9876543210fedcba9876543210fedcba98"
L1, L2 = {"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-2", "name": "fdr_qa_2"}
MARKUP = '<script>alert("x")</script>'


def row(n, labels=(L1,), **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "labels": list(labels),
            "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}
    helpers.in_review(data, extra)
    data.update(extra)
    return data


def comment(body, at="2026-12-01T09:00:00Z"):
    return {"body": body, "createdAt": at}


class PageCase(helpers.Workspace):
    repos = None
    framework_commit = None

    def setUp(self):
        super().setUp()
        changes = {"repos": self.repos} if self.repos else {}
        self.add_project("alpha", users={"alice": helpers.hash_for(PW)}, **changes)
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.board, self.site = self.fake.board("alpha"), self.fake.appsite("alpha")
        self.board.project_names = {"p1": "App"}
        self.site.set("app", SHA)
        self.client = helpers.Client(App(self.load_registry(), self.clock, self.fake.services,
                                         framework_commit=self.framework_commit))
        page = self.client.get("/signin", HOST)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.client.post("/signin", HOST, {"username": "alice", "password": PW, "csrf_token": token})

    def registry_project(self):
        return self.client.app.registry._projects["alpha"]

    def page(self):
        response = self.client.get("/", HOST)
        self.assertEqual(response.status, 200)
        return response.text


class WaitingTest(PageCase):
    def test_tickets_longest_waiting_first_each_with_its_round_and_its_latest_what_to_try(self):
        self.board.rows_by_label = {
            "label-1": [row(1, blockedTransitionAt="2026-12-01T10:00:00Z"), row(2, blockedTransitionAt="2026-11-01T10:00:00Z")],
            "label-2": [row(3, (L2,), blockedTransitionAt="2026-11-20T10:00:00Z")]}
        self.board.comments_by_issue = {
            "id-1": [comment("## What to try\nold", "2026-12-01T08:00:00Z"), comment("## What to try\nNEWEST ONE", "2026-12-01T09:00:00Z")],
            "id-3": [comment("## What to try\nthird"), comment("## Review — ACM-3\nthe review text")]}
        text = self.page()                                  # no list kept: read in this request
        order = [helpers.stack(text).index(i) for i in ("ACM-2", "ACM-3", "ACM-1")]        # the stacked list's order
        self.assertEqual(order, sorted(order))
        self.assertIn("NEWEST ONE", text)
        self.assertNotIn(">old<", text)
        self.assertIn("First look", text)
        self.assertIn("Final accept", text)
        self.assertIn("the review text", text)
        self.assertEqual(text.count("the review text"), 1)             # only the round-two ticket carries it
        self.assertLess(text.index("third"), text.index("the review text"))   # the review is under what to try
        self.assertIn("Waiting 44 days", text)     # the clock reads 2027-01-15

    def test_the_view_opens_from_the_kept_list_says_its_age_and_reads_again_behind_it(self):
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.page()
        self.fake.run_behind()                              # the first open's read behind it (the lanes' step)
        self.board.rows_by_label = {"label-1": [row(1), row(2)]}
        self.board.calls.clear()
        self.clock.forward(5 * 60)
        text = self.page()
        self.assertEqual(self.board.calls, [])                          # nothing was read in the request
        self.assertIn("ACM-1", text)
        self.assertNotIn("ACM-2", text)
        self.assertIn("Read 5 minutes ago.", text)
        self.assertEqual(self.fake.run_behind(), 2)        # the view's read, and (W-J19) the closed list's, due again after 5 minutes
        self.assertIn("ACM-2", self.page())

    def test_the_board_down_with_no_list_kept_shows_the_guides_sentence(self):
        self.board.problems["who_am_i"] = "asking the board could not be done: the board could not be reached (OSError)"
        text = self.page()
        self.assertIn("The board cannot be reached, so the tickets waiting for you cannot be shown. "
                      "A comment written on the ticket itself still works.", text)
        self.assertIn("Still behind a flag", text)               # the rest of the view stays

    def test_the_board_down_with_a_list_kept_shows_the_list_and_says_why_it_is_old(self):
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.page()
        self.board.problems["issues_with_label"] = "reading the tickets waiting for you could not be done: HTTP 502"
        self.clock.forward(120)
        self.page()
        self.fake.run_behind()
        self.clock.forward(60)
        text = self.page()
        self.assertIn("ACM-1", text)
        self.assertIn("HTTP 502", text)
        self.assertIn("Read 3 minutes ago.", text)
        self.assertIn("could not be read 1 minute ago", text)

    def test_nothing_waiting_is_said_in_words(self):
        self.assertIn("Nothing is waiting for you.", self.page())

    def test_a_ticket_outside_the_registered_prefix_is_not_shown(self):
        self.board.rows_by_label = {"label-1": [row(1), row(2, identifier="OTH-2", title="Elsewhere")]}
        text = self.page()
        self.assertIn("ACM-1", text)
        self.assertNotIn("Elsewhere", text)

    def test_a_key_that_is_not_one_company_is_not_served_and_nothing_else_is_read(self):
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.page()
        self.fake.run_behind()                              # the first open's read behind it (the lanes' step)
        self.board.identity = Answer(value=Identity(("acme", "other"), False))
        self.board.calls.clear()
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under an open's read (W-J8)
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertEqual([name for name, _ in self.board.calls], ["who_am_i"])
        self.assertIn("reaches more than one company", text)
        self.assertNotIn("ACM-1", text)

    def test_the_view_request_never_reaches_the_git_host_and_the_read_behind_it_asks_only_for_pull_requests(self):
        self.site.set("app", SHA)
        self.site.set("app", SHA2, environment="production")
        git = self.fake.githost("alpha")

        def asked():
            return (git.calls, git.read_calls, git.release_calls, git.pull_calls)
        self.page()
        self.assertEqual(asked(), ([], [], [], []))
        self.fake.run_behind()
        self.page()
        self.assertEqual(asked(), ([], [], [], []))          # the open that schedules the read makes no call itself
        self.assertEqual(self.fake.run_behind(), 1)          # the read behind the page did run
        self.assertEqual(asked(), ([], [], [], ["app"]))     # the pull requests: no commit count, no tag, no pipeline

    def test_a_kept_list_in_a_format_this_code_does_not_know_is_read_again_not_a_500(self):
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.page()
        self.fake.run_behind()                              # the first open's read behind it (the lanes' step)
        self.registry_project().store.save_list(self.clock(), '{"labels": {}, "projects": {}, "tickets": [{"nope": 1}]}')
        self.assertIn("ACM-1", self.page())


class EscapingTest(PageCase):
    def test_every_piece_of_board_text_is_escaped(self):
        self.board.project_names = {"p1": "App " + MARKUP}
        self.board.rows_by_label = {"label-1": [row(1, title="Title " + MARKUP, description="**What:** summary " + MARKUP + ".")]}
        self.board.comments_by_issue = {"id-1": [comment("## What to try\n" + MARKUP + " [bad](javascript:alert(1)) [ok](/ACM/issues/ACM-1)")]}
        self.site.set("app", SHA, flags=[Flag("flag " + MARKUP, "ACM-1 " + MARKUP, date(2026, 11, 1))])
        text = self.page()
        self.assertNotIn("<script>", text)
        self.assertGreaterEqual(text.count("&lt;script&gt;"), 6)
        self.assertNotIn('href="javascript', text)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-1"', text)

    def test_a_failure_sentence_with_markup_is_escaped_too(self):
        self.board.problems["who_am_i"] = "failed " + MARKUP
        self.assertNotIn("<script>", self.page())


class AppsTest(PageCase):
    def test_the_deployed_commit_and_flags_come_from_the_app_status_with_ages_in_words(self):
        self.site.set("app", SHA, flags=[Flag("newer", "ACM-5", date(2026, 11, 30)), Flag("older", "ACM-2", date(2026, 11, 1))])
        text = self.page()
        self.assertIn(SHA, text)
        self.assertLess(text.index("<code>older</code>"), text.index("<code>newer</code>"))        # oldest first
        self.assertIn("ACM-2 &middot; added 75 days ago", text)
        self.assertEqual(sorted(self.site.calls), [("app", "dev"), ("app", "production")])     # one read per address, in the refresh

    def test_an_app_that_fails_is_said_in_words_and_its_commit_is_not_guessed(self):
        self.site.fail("app", "the dev status of app refused the app token (HTTP 401)")
        text = self.page()
        self.assertIn("refused the app token (HTTP 401)", text)
        self.assertIn("not known", text)
        self.assertNotIn(SHA, text)

    def test_with_no_flags_that_is_said(self):
        self.assertIn("Nothing is behind a flag at this commit.", self.page())

    def test_what_was_tested_says_there_is_no_result_for_the_commit(self):
        self.assertIn("There is no harness result for this commit.", self.page())


class SameStatusTest(PageCase):
    def test_the_header_and_the_flags_read_the_status_the_status_page_reads(self):
        self.site.set("app", SHA, flags=[Flag("shared", "ACM-5", date(2026, 11, 30))])
        view_text = self.page()
        status_text = self.client.get("/status", HOST).text
        for text in (view_text, status_text):
            self.assertIn(SHA, text)
        self.assertIn("shared", view_text)
        self.site.set("app", SHA2)
        self.fake.run_behind()
        self.assertIn(SHA2, self.page())
        self.assertIn(SHA2, self.client.get("/status", HOST).text)


class SeveralReposTest(PageCase):
    repos = [{"name": "web", "git_project": "acme/web", "board_project": "Web", "dev_status_url": "https://dev.example.test/s"},
             {"name": "api", "git_project": "acme/api", "board_project": "Api", "dev_status_url": "https://api.example.test/s"}]

    def test_sections_four_and_five_repeat_under_each_repos_name(self):
        self.site.set("web", SHA, flags=[Flag("webflag", "ACM-1", date(2026, 11, 1))])
        self.site.set("api", SHA2)
        text = self.page()
        tested, flags = text.index("What was tested"), text.index("Still behind a flag")
        for name in ("web", "api"):
            self.assertIn("<h3>%s</h3>" % name, text[tested:flags])
            self.assertIn("<h3>%s</h3>" % name, text[flags:])
        self.assertIn(SHA2, text)
        self.assertEqual(sorted(self.site.calls), [("api", "dev"), ("web", "dev")])


class FooterTest(PageCase):
    framework_commit = "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    def test_the_boards_commit_is_shown_beside_the_services_when_they_differ(self):
        self.board.agent_rows = [{"name": "a", "metadata": {"framework_commit": "2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "stamped_at": "2026-12-01T10:00Z"}},
                                 {"name": "b", "metadata": {"framework_commit": "3333333cccccccccccccccccccccccccccccccc", "stamped_at": "2026-12-02T10:00Z"}}]
        text = html.unescape(self.page())
        self.assertIn("The board's framework commit is 3333333 and this view's is 1111111: the board's agents may be behind this view.", text)
        self.assertIn("Not in the last sync, and not counted: a.", text)

    def test_an_earlier_agent_is_named_even_when_the_commits_agree(self):
        self.board.agent_rows = [{"name": "a", "metadata": {"framework_commit": self.framework_commit, "stamped_at": "2026-12-02T10:00Z"}},
                                 {"name": "retired", "metadata": {"framework_commit": "9999999", "stamped_at": "2026-10-02T10:00Z"}}]
        text = html.unescape(self.page())
        self.assertNotIn("may be behind", text)
        self.assertIn("Not in the last sync, and not counted: retired.", text)

    def test_nothing_is_said_when_they_agree(self):
        self.board.agent_rows = [{"name": "a", "metadata": {"framework_commit": self.framework_commit}}]
        self.assertNotIn("framework commit", html.unescape(self.page()))

    def test_agents_that_are_not_framework_managed_do_not_make_the_footer_say_anything(self):
        self.board.agent_rows = [{"name": "a", "metadata": {}}, {"name": "b", "metadata": {"framework_commit": self.framework_commit}}, {"name": "c"}]
        self.assertNotIn("framework commit", html.unescape(self.page()))
        self.board.agent_rows = [{"name": "a", "metadata": {}}]
        self.assertNotIn("framework commit", html.unescape(self.page()))

    def test_the_footer_refuses_nothing(self):
        self.board.agent_rows = [{"name": "a", "metadata": {"framework_commit": "2222222bbbb"}}]
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.assertIn("ACM-1", self.page())


class FooterWordsTest(helpers.unittest.TestCase):
    def test_every_case(self):
        words = view.framework_words
        self.assertEqual(words("abcdef1234", "", "abcdef1234"), "")
        self.assertIn("is abcdef1", words("abcdef1234", "", None))
        self.assertEqual(words("", "", "abc"), "")                  # no agent carries one: nothing is said
        self.assertIn("could not be read: boom", words("", "boom", "abc"))
        self.assertEqual(words("", "", "abc", ("x",)), "")
        self.assertIn("Not in the last sync, and not counted: x, y.", words("abcdef1234", "", "abcdef1234", ("x", "y")))


class SecretsTest(PageCase):
    def test_no_key_or_token_is_on_the_page_even_when_every_read_fails(self):
        for method in ("who_am_i",):
            self.board.problems[method] = "failed"
        self.site.fail("app", "failed")
        text = self.page()
        for value in helpers.SECRET_VALUES.values():
            self.assertNotIn(value, text)


class SignedOutTest(PageCase):
    def test_the_page_is_not_shown_without_a_sign_in(self):
        other = helpers.Client(self.client.app)
        self.assertEqual(other.get("/", HOST).status, 303)
        self.assertEqual(self.board.calls, [])


if __name__ == "__main__":
    helpers.unittest.main()
