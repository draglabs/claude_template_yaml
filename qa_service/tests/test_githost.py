import json
import unittest

import helpers
from qa.answer import Answer, Deadline
from qa.fakes.githost import FakeGitHost
from qa.fakes.transport import FakeTransport
from qa.githost import Ahead
from qa.githost_http import HttpGitHost
from qa.registry import Repo
from qa.transport import Reply, TransportError

API = "https://git.example.test/api/v4/"
TOKEN = helpers.SECRET_VALUES["repo_token"]
LIVE, DEV = "a" * 40, "b" * 40
REPOS = [Repo("app", "acme/web app", "App", "https://d.example.test/s", "https://p.example.test/s"), Repo("plugin", "acme/plugin", "Plugin")]
URL = "https://git.example.test/api/v4/projects/acme%%2Fweb%%20app/repository/compare?from=%s&to=%s" % (LIVE, DEV)


class HttpGitHostTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.host = HttpGitHost(API, REPOS, {"app": TOKEN, "plugin": "other-token-1"}, self.transport, Deadline(10, self.clock), 5, [TOKEN, "other-token-1"])

    def reply(self, body, status=200):
        self.transport.replies[URL] = Reply(status, json.dumps(body) if not isinstance(body, str) else body)

    def test_the_compare_read_is_quoted_and_carries_the_repos_own_token_in_the_private_token_header(self):
        self.reply({"commits": [{"id": "x"}, {"id": "y"}, {"id": "z"}], "diffs": [], "compare_timeout": False})
        answer = self.host.commits_ahead("app", LIVE, DEV)
        self.assertEqual(answer.value, Ahead(3, False))
        (url, headers, _), = self.transport.calls
        self.assertEqual(url, URL)
        self.assertEqual(headers["PRIVATE-TOKEN"], TOKEN)
        self.assertNotIn(TOKEN, url)
        self.assertNotIn("Authorization", headers)

    def test_a_compare_that_timed_out_is_counted_and_said_to_be_capped(self):
        self.reply({"commits": [{"id": "x"}], "compare_timeout": True})
        self.assertEqual(self.host.commits_ahead("app", LIVE, DEV).value, Ahead(1, True))

    def test_the_same_commit_is_not_asked_about(self):
        self.assertEqual(self.host.commits_ahead("app", LIVE, LIVE).value, Ahead(0, False))
        self.assertEqual(self.transport.calls, [])

    def test_an_answer_too_large_to_read_is_said_and_not_parsed(self):
        self.transport.replies[URL] = Reply(200, "{", too_large=True)
        answer = self.host.commits_ahead("app", LIVE, DEV)
        self.assertFalse(answer.ok)
        self.assertIn("larger than", answer.problem)
        self.assertNotIn("JSON", answer.problem)

    def test_a_deeply_nested_answer_is_not_json_and_not_an_exception(self):
        self.transport.replies[URL] = Reply(200, "[" * 100000)
        self.assertIn("not JSON", self.host.commits_ahead("app", LIVE, DEV).problem)

    def test_every_way_to_fail_is_one_sentence_with_no_token_in_it(self):
        cases = {"refused the read-only token (HTTP 401)": Reply(401, TOKEN), "no such commit": Reply(404, ""), "HTTP 503": Reply(503, ""),
                 "not JSON": Reply(200, "<html>"), "did not carry a list of commits": Reply(200, "{}"),
                 "did not answer in time": TransportError(True, "timeout"), "could not be reached (OSError)": TransportError(False, "OSError")}
        for expected, canned in cases.items():
            self.transport.replies[URL] = canned
            answer = self.host.commits_ahead("app", LIVE, DEV)
            self.assertFalse(answer.ok, expected)
            self.assertIn(expected, answer.problem)
            self.assertNotIn(TOKEN, answer.problem)
            self.assertNotIn("git.example.test", answer.problem)

    def test_a_repo_that_is_not_registered_or_a_commit_that_is_not_a_sha_is_not_asked(self):
        for repo, live, dev in (("nope", LIVE, DEV), ("app", "main", DEV), ("app", LIVE, "x&to=y")):
            self.assertFalse(self.host.commits_ahead(repo, live, dev).ok)
        self.assertEqual(self.transport.calls, [])

    def test_a_spent_budget_sends_nothing(self):
        self.clock.forward(11)
        self.assertFalse(self.host.commits_ahead("app", LIVE, DEV).ok)
        self.assertEqual(self.transport.calls, [])

    def test_the_interface_reads_and_has_one_write(self):
        from qa.githost import GitHost
        self.assertEqual([n for n in dir(GitHost) if not n.startswith("_")],
                         ["branch_head", "commits_ahead", "create_tag", "on_branch", "pipelines", "pull_requests", "reads_repo", "tag", "tags"])


class FakeGitHostTest(unittest.TestCase):
    def test_it_answers_from_a_table_and_records_every_call(self):
        fake = FakeGitHost()
        fake.ahead["app"] = Answer(value=Ahead(2, False))
        self.assertEqual(fake.commits_ahead("app", LIVE, DEV).value.count, 2)
        self.assertFalse(fake.commits_ahead("other", LIVE, DEV).ok)
        self.assertEqual(len(fake.calls), 2)


if __name__ == "__main__":
    unittest.main()
