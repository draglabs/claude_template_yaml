"""Each ticket's section links its pull requests, each straight to its diff; read behind the page, never in its request."""
import re

import helpers
from qa.answer import Answer
from qa.githost import CLOSED, MERGED, OPEN, PullRequest
from test_view_page import HOST, PageCase, row

DIFF = "https://git.example.test/acme/app/-/merge_requests/%d/diffs"
TOKEN = helpers.SECRET_VALUES["repo_token"]


def pr(number, branch, state=OPEN, repo="app", title="A change", url=None):
    return PullRequest(repo, number, state, branch, title, DIFF % number if url is None else url)


class PullsCase(PageCase):
    def setUp(self):
        super().setUp()
        self.git = self.fake.githost("alpha")
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.board.issues = {"id-1": {"id": "id-1", "currentExecutionWorkspace": {"branchName": "w-1/the-work"}}}

    def settle(self, *pulls, repo="app"):
        """Opens (no list kept yet: the board is read in the request), gives the git host its pull requests, opens again
        and lets the read behind that open run; the next open is drawn from what it kept."""
        self.page()
        self.git.set_pulls(repo, *pulls)
        self.page()
        self.fake.run_behind()

    def links(self, text):
        return re.findall(r'<a href="([^"]+)" target="_blank" rel="noopener noreferrer">([^<]*diff)</a>', text)


class LinksTest(PullsCase):
    def test_a_ticket_shows_one_link_per_pull_request_with_number_and_state_opening_the_diff_in_a_new_tab(self):
        self.settle(pr(7, "ACM-1-first"), pr(8, "w-1/the-work", MERGED), pr(9, "ACM-1-old", CLOSED))
        found = self.links(self.page())
        self.assertEqual(found, [(DIFF % 9, "Pull request 9, closed: the diff"), (DIFF % 8, "Pull request 8, merged: the diff"),
                                 (DIFF % 7, "Pull request 7, open: the diff")])

    def test_the_link_carries_the_titles_and_the_age_of_the_list(self):
        self.settle(pr(7, "ACM-1-first", title="Make it better"))
        self.clock.forward(5 * 60)
        text = self.page()
        self.assertIn("Make it better", text)
        self.assertIn("Read 5 minutes ago.", text)

    def test_a_branch_the_board_holds_for_the_ticket_belongs_though_it_has_no_identifier(self):
        self.settle(pr(1, "w-1/the-work"), pr(2, "w-2/other"))
        self.assertEqual([one[0] for one in self.links(self.page())], [DIFF % 1])

    def test_ACM_1_never_gets_the_pull_requests_of_ACM_10(self):
        self.settle(pr(1, "ACM-10-x"), pr(2, "ACM-1-x"))
        self.assertEqual([one[0] for one in self.links(self.page())], [DIFF % 2])

    def test_a_ticket_with_no_pull_request_draws_nothing(self):
        self.settle(pr(1, "ACM-5-elsewhere"))
        text = self.page()
        self.assertNotIn("qa-pulls", text)
        self.assertNotIn("merge_requests", text)
        self.assertNotIn("Pull request", text)

    def test_a_repo_with_none_at_all_draws_nothing(self):
        self.settle()
        self.assertNotIn("qa-pulls", self.page())

    def test_each_ticket_gets_only_its_own(self):
        self.board.rows_by_label = {"label-1": [row(1), row(2)]}
        self.board.issues["id-2"] = {"id": "id-2"}
        self.settle(pr(1, "ACM-1-a"), pr(2, "ACM-2-b"))
        text = helpers.stack(self.page())                       # the stacked list (the board's cards come first)
        first, second = text.index("ACM-1</a>"), text.index("ACM-2</a>")
        self.assertEqual(sorted((first, second)), [first, second])
        one, two = text.index(DIFF % 1), text.index(DIFF % 2)
        self.assertTrue(first < one < second < two or second < two < first < one)
        self.assertEqual(self.links(text), [(DIFF % 1, "Pull request 1, open: the diff"), (DIFF % 2, "Pull request 2, open: the diff")]
                         if first < second else [(DIFF % 2, "Pull request 2, open: the diff"), (DIFF % 1, "Pull request 1, open: the diff")])


class NoCallInTheRequestTest(PullsCase):
    def test_opening_the_view_makes_no_call_to_the_git_host_and_the_read_behind_it_makes_one_per_repo(self):
        self.page()
        self.fake.run_behind()                              # the first open's read behind it (the lanes' step)
        self.git.set_pulls("app", pr(7, "ACM-1-a"))
        self.page()
        self.assertEqual(self.git.pull_calls, [])                  # the open that scheduled the read did not make it
        self.assertEqual(self.fake.run_behind(), 1)
        self.assertEqual(self.git.pull_calls, ["app"])
        self.assertEqual(self.git.calls, [])                       # nor was a commit count asked

    def test_the_first_open_with_no_list_kept_reads_nothing_of_the_git_host_in_the_request(self):
        self.git.set_pulls("app", pr(7, "ACM-1-a"))
        self.page()
        self.assertEqual(self.git.pull_calls, [])
        self.assertNotIn("merge_requests", self.page())

    def test_an_open_inside_ten_minutes_asks_nothing_again_and_one_after_it_asks_once(self):
        self.settle(pr(7, "ACM-1-a"))
        for _ in range(3):
            self.clock.forward(60)
            self.page()
            self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app"])
        self.clock.forward(10 * 60)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app", "app"])

    def test_the_status_page_does_not_read_the_pull_requests(self):
        self.page()
        self.git.set_pulls("app", pr(7, "ACM-1-a"))
        self.client.get("/status", HOST)
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, [])


    def test_the_harness_page_does_not_read_the_pull_requests(self):
        self.page()
        self.git.set_pulls("app", pr(7, "ACM-1-a"))
        self.client.get("/harness/", HOST)
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, [])
        self.assertEqual(self.board.count("issue"), 0)


class LeftoverTest(PullsCase):
    def test_a_list_kept_for_a_repo_no_longer_registered_does_not_bring_board_reads(self):
        self.page()
        self.git.set_pulls("app")                                   # the registered repo has none
        self.registry_project().store.keep_pulls("gone", self.clock(), pulls_body(), "")
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("issue"), 0)


def pulls_body():
    from qa import pulls
    return pulls.to_json([pr(1, "ACM-1-x", repo="gone")])


class BoardReadsTest(PullsCase):
    def test_the_board_is_asked_for_a_ticket_branch_once_per_ticket_behind_the_page_and_not_again_inside_ten_minutes(self):
        self.board.rows_by_label = {"label-1": [row(1), row(2)]}
        self.board.issues["id-2"] = {"id": "id-2", "currentExecutionWorkspace": {"branchName": "w-2/x"}}
        self.page()
        self.git.set_pulls("app", pr(7, "w-2/x"))
        self.board.calls.clear()
        self.page()
        self.assertEqual(self.board.count("issue"), 0)             # not in the request
        self.fake.run_behind()
        self.assertEqual(sorted(args[0] for name, args in self.board.calls if name == "issue"), ["id-1", "id-2"])
        self.board.calls.clear()
        self.clock.forward(120)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("issue"), 0)
        self.clock.forward(10 * 60)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("issue"), 2)

    def test_the_board_is_not_asked_for_a_branch_when_no_repo_has_a_pull_request(self):
        self.settle()
        self.assertEqual(self.board.count("issue"), 0)

    def test_a_ticket_read_that_fails_keeps_the_last_branch_and_is_tried_again_after_a_minute(self):
        self.settle(pr(1, "w-1/the-work"))
        self.assertEqual(len(self.links(self.page())), 1)
        self.clock.forward(10 * 60 + 1)
        self.board.problems["issue"] = "reading the ticket could not be done: HTTP 502"
        self.page()
        self.fake.run_behind()
        self.assertEqual(len(self.links(self.page())), 1)          # the branch of the last good read still matches
        self.board.calls.clear()
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("issue"), 0)             # inside the retry wait
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("issue"), 1)

    def test_a_ticket_with_no_workspace_has_no_branch_and_only_the_prefix_rule(self):
        self.board.issues["id-1"] = {"id": "id-1", "currentExecutionWorkspace": None}
        self.settle(pr(1, "w-1/the-work"), pr(2, "ACM-1-x"))
        self.assertEqual([one[0] for one in self.links(self.page())], [DIFF % 2])

    def test_a_branch_name_holding_a_secret_is_redacted_before_it_is_stored(self):
        self.board.issues["id-1"] = {"id": "id-1", "currentExecutionWorkspace": {"branchName": "w-1/%s" % TOKEN}}
        self.settle(pr(1, "w-1/x"))
        kept = self.registry_project().store.load_branches()["id-1"]
        self.assertNotIn(TOKEN, kept.branch)
        self.assertIn("[removed]", kept.branch)


class HostFailureTest(PullsCase):
    def test_a_host_that_stops_answering_leaves_the_last_list_with_its_age_and_no_error_on_the_page(self):
        self.settle(pr(7, "ACM-1-a"))
        self.clock.forward(10 * 60 + 5)
        self.git.pulls["app"] = Answer(problem="reading the pull requests of app: the git host answered HTTP 502")
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertEqual(self.links(text), [(DIFF % 7, "Pull request 7, open: the diff")])
        self.assertIn("Read 10 minutes ago.", text)
        self.assertNotIn("HTTP 502", text)          # (the bare digits can be in a card's mark)
        self.assertNotIn("git host", text)

    def test_nonsense_and_a_refusal_are_the_same(self):
        self.settle(pr(7, "ACM-1-a"))
        for problem in ("the git host refused the read-only token (HTTP 401)", "the git host's answer was not JSON", "a pull request was not whole"):
            self.clock.forward(10 * 60 + 5)
            self.git.pulls["app"] = Answer(problem=problem)
            self.page()
            self.fake.run_behind()
            text = self.page()
            self.assertEqual(len(self.links(text)), 1)
            self.assertNotIn(problem, text)

    def test_a_failed_read_is_not_repeated_inside_a_minute(self):
        self.page()
        self.git.pulls["app"] = Answer(problem="down")
        self.page()
        self.fake.run_behind()
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app"])
        self.clock.forward(31)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app", "app"])

    def test_never_read_and_the_host_down_draws_nothing_and_no_error(self):
        self.page()
        self.git.pulls["app"] = Answer(problem="the git host could not be reached (OSError)")
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertNotIn("qa-pulls", text)
        self.assertNotIn("could not be reached (OSError)", text)
        self.assertEqual(self.board.count("issue"), 0)

    def test_a_host_that_comes_back_is_drawn_from_again(self):
        self.settle(pr(7, "ACM-1-a"))
        self.clock.forward(10 * 60 + 5)
        self.git.pulls["app"] = Answer(problem="down")
        self.page()
        self.fake.run_behind()
        self.clock.forward(61)
        self.git.set_pulls("app", pr(7, "ACM-1-a", MERGED))
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.links(self.page()), [(DIFF % 7, "Pull request 7, merged: the diff")])


class EscapingTest(PullsCase):
    MARKUP = '<script>alert("x")</script>'

    def test_a_title_a_branch_and_an_address_with_markup_are_escaped(self):
        weird = "https://git.example.test/acme/app/%s/1/diffs" % self.MARKUP
        self.settle(pr(7, "ACM-1-" + self.MARKUP, title=self.MARKUP, url=weird))
        text = self.page()
        self.assertNotIn("<script>alert", text)
        self.assertGreaterEqual(text.count("&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;"), 3)
        self.assertEqual(len(self.links(text)), 1)

    def test_an_address_not_https_on_the_registered_git_host_draws_no_link(self):
        bad = ["javascript:alert(1)", "http://git.example.test/acme/app/-/merge_requests/1/diffs",
               "https://evil.test/a/1/diffs", "https://git.example.test@evil.test/a/1/diffs",
               "https://git.example.test.evil.test/a/1/diffs", "https://evil-git.example.test/a/1/diffs", ""]
        self.settle(*[pr(n, "ACM-1-x", url=address) for n, address in enumerate(bad, 1)])
        text = self.page()
        self.assertNotIn("evil", text)
        self.assertNotIn("javascript:", text)
        self.assertNotIn("qa-pulls", text)
