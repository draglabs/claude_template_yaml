import json
import unittest

import helpers
from qa.answer import Answer, Deadline
from qa.fakes.githost import FakeGitHost
from qa.fakes.transport import FakeTransport
from qa.githost_http import HttpGitHost
from qa.registry import Repo
from qa.transport import Reply, TransportError

TOKEN = helpers.SECRET_VALUES["repo_token"]
REPOS = [Repo("app", "acme/web app", "App"), Repo("plugin", "123", "Plugin")]
URL = "https://git.example.test/api/v4/projects/acme%2Fweb%20app"


class ReadsRepoTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.host = HttpGitHost("https://git.example.test/api/v4/", REPOS, {"app": TOKEN, "plugin": "fake-plugin-token-1"},
                                self.transport, Deadline(10, helpers.Clock()), 5, [TOKEN, "fake-plugin-token-1"])

    def reply(self, body, status=200, url=URL):
        self.transport.replies[url] = Reply(status, json.dumps(body) if not isinstance(body, str) else body)

    def test_a_token_that_reads_the_project_is_one_get_with_the_private_token_header(self):
        self.reply({"path_with_namespace": "acme/web app", "id": 7})
        self.assertTrue(self.host.reads_repo("app").ok)
        (url, headers, _), = self.transport.calls
        self.assertEqual((url, headers["PRIVATE-TOKEN"]), (URL, TOKEN))

    def test_a_project_given_by_number_is_matched_by_its_id(self):
        self.reply({"path_with_namespace": "acme/plugin", "id": 123}, url="https://git.example.test/api/v4/projects/123")
        self.assertTrue(self.host.reads_repo("plugin").ok)

    def test_an_answer_for_another_project_is_not_a_read(self):
        self.reply({"path_with_namespace": "acme/other", "id": 8})
        answer = self.host.reads_repo("app")
        self.assertFalse(answer.ok)
        self.assertIn("another project", answer.problem)

    def test_a_refused_token_a_missing_project_and_a_failure_say_which(self):
        for status, word in ((401, "refused"), (403, "refused"), (404, "no such project")):
            self.reply({}, status)
            self.assertIn(word, self.host.reads_repo("app").problem)
        self.transport.replies[URL] = TransportError(True, "timeout")
        self.assertIn("in time", self.host.reads_repo("app").problem)
        self.transport.replies[URL] = TransportError(False, "URLError")
        self.assertIn("could not be reached", self.host.reads_repo("app").problem)
        self.reply("not json")
        self.assertIn("not JSON", self.host.reads_repo("app").problem)

    def test_no_sentence_quotes_the_token_and_an_unregistered_repo_is_not_asked(self):
        self.reply({}, 401)
        self.assertNotIn(TOKEN, self.host.reads_repo("app").problem)
        before = len(self.transport.calls)
        self.assertFalse(self.host.reads_repo("nope").ok)
        self.assertEqual(len(self.transport.calls), before)

    def test_the_fake_answers_from_a_table_and_records_the_asks(self):
        fake = FakeGitHost()
        fake.reads["app"] = Answer(value=True)
        self.assertTrue(fake.reads_repo("app").ok)
        self.assertFalse(fake.reads_repo("other").ok)
        self.assertEqual(fake.read_calls, ["app", "other"])
