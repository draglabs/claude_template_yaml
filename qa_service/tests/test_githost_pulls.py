"""The real git host's pull-request read: GitLab's merge requests, paged to a bound, redacted, never for a repo that is not registered."""
import json
import unittest

import helpers
from qa.answer import Deadline
from qa.fakes.transport import FakeTransport
from qa.githost import CLOSED, MERGED, OPEN
from qa.githost_http import PER_PAGE, PULL_PAGES_MAX, HttpGitHost
from qa.registry import Repo
from qa.transport import Reply, TransportError

TOKEN = helpers.SECRET_VALUES["repo_token"]
OTHER = "another-secret-of-the-project-77"
REPOS = [Repo("app", "acme/app", "App")]
BASE = "https://git.example.test/api/v4/projects/acme%2Fapp/merge_requests?state=all&order_by=updated_at&sort=desc&per_page=100&page="


def mr(n, **extra):
    data = {"iid": n, "state": "opened", "source_branch": "MOS-6-x", "title": "Title %d" % n,
            "web_url": "https://git.example.test/acme/app/-/merge_requests/%d" % n}
    data.update(extra)
    return data


class PullRequestsTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.host = HttpGitHost("https://git.example.test/api/v4/", REPOS, {"app": TOKEN}, self.transport,
                                Deadline(30, helpers.Clock()), 5, [TOKEN, OTHER])

    def page(self, n, rows, status=200):
        self.transport.replies[BASE + str(n)] = Reply(status, rows if isinstance(rows, str) else json.dumps(rows))

    def test_one_page_is_one_get_with_the_private_token_and_every_state_asked_for(self):
        self.page(1, [mr(1), mr(2, state="merged"), mr(3, state="closed"), mr(4, state="locked")])
        answer = self.host.pull_requests("app")
        self.assertTrue(answer.ok, answer.problem)
        self.assertEqual([(one.number, one.state) for one in answer.value], [(1, OPEN), (2, MERGED), (3, CLOSED), (4, OPEN)])
        (url, headers, _), = self.transport.calls
        self.assertEqual((url, headers["PRIVATE-TOKEN"]), (BASE + "1", TOKEN))

    def test_the_diff_is_the_web_address_and_diffs_with_the_branch_and_title_kept(self):
        self.page(1, [mr(5, source_branch="MOS-6-a/b", title="Fix it")])
        one = self.host.pull_requests("app").value[0]
        self.assertEqual((one.repo, one.branch, one.title, one.diff_url),
                         ("app", "MOS-6-a/b", "Fix it", "https://git.example.test/acme/app/-/merge_requests/5/diffs"))

    def test_an_address_off_the_hosts_own_origin_is_kept_without_a_diff_address(self):
        for address in ("https://evil.test/x/-/merge_requests/1", "http://git.example.test/x", "javascript:alert(1)",
                        "https://git.example.test@evil.test/x"):
            self.page(1, [mr(1, web_url=address)])
            self.assertEqual(self.host.pull_requests("app").value[0].diff_url, "", address)

    def test_a_list_is_read_page_by_page_until_a_short_page(self):
        self.page(1, [mr(n) for n in range(PER_PAGE)])
        self.page(2, [mr(1000 + n) for n in range(3)])
        answer = self.host.pull_requests("app")
        self.assertEqual(len(answer.value), PER_PAGE + 3)
        self.assertEqual([call[0] for call in self.transport.calls], [BASE + "1", BASE + "2"])

    def test_the_read_stops_at_the_page_cap_and_keeps_the_newest_it_read(self):
        for n in range(1, PULL_PAGES_MAX + 3):
            self.page(n, [mr(n * 1000 + i) for i in range(PER_PAGE)])
        answer = self.host.pull_requests("app")
        self.assertTrue(answer.ok)
        self.assertEqual(PULL_PAGES_MAX, 5)
        self.assertEqual(len(answer.value), PER_PAGE * PULL_PAGES_MAX)
        self.assertEqual(len(self.transport.calls), PULL_PAGES_MAX)

    def test_no_pull_requests_is_a_good_empty_answer(self):
        self.page(1, [])
        answer = self.host.pull_requests("app")
        self.assertTrue(answer.ok)
        self.assertEqual(answer.value, ())

    def test_a_repo_that_is_not_registered_is_not_asked(self):
        answer = self.host.pull_requests("planning")
        self.assertFalse(answer.ok)
        self.assertEqual(self.transport.calls, [])

    def test_a_refusal_a_missing_project_a_failure_and_nonsense_are_each_one_sentence(self):
        self.page(1, [], 401)
        self.assertIn("refused", self.host.pull_requests("app").problem)
        self.page(1, [], 404)
        self.assertFalse(self.host.pull_requests("app").ok)
        self.page(1, [], 502)
        self.assertIn("HTTP 502", self.host.pull_requests("app").problem)
        self.transport.replies[BASE + "1"] = TransportError(True, "timeout")
        self.assertIn("in time", self.host.pull_requests("app").problem)
        self.page(1, "not json")
        self.assertIn("not JSON", self.host.pull_requests("app").problem)
        self.page(1, {"a": 1})
        self.assertIn("not a list", self.host.pull_requests("app").problem)
        for bad in ([mr(1, state="weird")], [mr(1, web_url=5)], ["x"]):
            self.page(1, bad)
            self.assertIn("not whole", self.host.pull_requests("app").problem, bad)
        for dropped in ([mr(1, iid="1")], [mr(1, iid=True)], [mr(1, source_branch=None)]):      # a number or branch that cannot be used (W-H14)
            self.page(1, dropped + [mr(2)])
            self.assertEqual([one.number for one in self.host.pull_requests("app").value], [2], dropped)

    def test_a_later_page_failing_makes_the_whole_read_a_problem_not_a_short_list(self):
        self.page(1, [mr(n) for n in range(PER_PAGE)])
        self.page(2, [], 500)
        self.assertFalse(self.host.pull_requests("app").ok)

    def test_a_secret_in_a_title_or_a_branch_is_taken_out_before_it_is_returned(self):
        self.page(1, [mr(1, title="leak %s here" % TOKEN, source_branch="MOS-6-%s" % OTHER)])
        one = self.host.pull_requests("app").value[0]
        self.assertNotIn(TOKEN, one.title)
        self.assertNotIn(OTHER, one.branch)
        self.assertIn("[removed]", one.title)

    def test_an_address_holding_a_secret_gets_no_diff_address(self):
        self.page(1, [mr(1, web_url="https://git.example.test/acme/app/-/merge_requests/1?t=%s" % TOKEN)])
        self.assertEqual(self.host.pull_requests("app").value[0].diff_url, "")

    def test_no_sentence_quotes_the_token(self):
        self.page(1, "boom %s" % TOKEN, 500)
        self.assertNotIn(TOKEN, self.host.pull_requests("app").problem)

    def test_text_is_cut_after_it_is_redacted(self):
        self.page(1, [mr(1, title="x" * 500)])
        self.assertLess(len(self.host.pull_requests("app").value[0].title), 210)

    def test_the_fake_answers_from_a_table_and_records_the_asks(self):
        from qa.fakes.githost import FakeGitHost
        fake = FakeGitHost()
        self.assertFalse(fake.pull_requests("app").ok)
        fake.set_pulls("app")
        self.assertTrue(fake.pull_requests("app").ok)
        self.assertEqual(fake.pull_calls, ["app", "app"])


if __name__ == "__main__":
    unittest.main()
