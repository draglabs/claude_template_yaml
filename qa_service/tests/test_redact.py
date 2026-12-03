"""One redaction, used by every real side: a host's words are shown, logged or stored with every secret of the project taken out."""
import json
import unittest

import helpers
from qa import redact, services, webhook
from qa.answer import Answer, Deadline
from qa.fakes.transport import FakeTransport
from qa.registry import Secrets
from qa.transport import Reply
from release_case import ReleaseCase

SECRETS = {"board": "fake-board-key-4f9a1c", "read": "fake-repo-token-91d4f6", "app": "fake-app-token-77b2d0",
           "harness": "fake-harness-token-0c3e8a", "hook": "fake-webhook-secret-5a6b7c", "release": "fake-release-token-zzz999"}


def secrets_object():
    return Secrets(board_key=SECRETS["board"], repo_tokens={"app": SECRETS["read"]}, app_token=SECRETS["app"], harness_token=SECRETS["harness"],
                   webhook_secrets={"harness": SECRETS["hook"], "release": "another-hook-secret-1234"}, users={"u": "scrypt$16$8$1$aaaa$bbbb"},
                   release_tokens={"app": SECRETS["release"]})


class RedactTest(unittest.TestCase):
    def test_every_secret_is_taken_out_wherever_it_is(self):
        text = "said %s and %s, then %s%s and %s" % (SECRETS["board"], SECRETS["app"], SECRETS["read"], SECRETS["harness"], SECRETS["board"])
        said = redact.redact(text, list(SECRETS.values()))
        for value in SECRETS.values():
            self.assertNotIn(value, said)
        self.assertIn("said", said)

    def test_a_secret_that_is_the_start_of_another_leaves_no_piece_of_it(self):
        said = redact.redact("x abcdef-long-secret y", ["abcdef", "abcdef-long-secret"])
        self.assertNotIn("abcdef", said)
        self.assertNotIn("long-secret", said)

    def test_any_bearer_or_private_token_value_goes_even_when_it_is_not_a_known_secret(self):
        for text in ("Bearer abc.def-123", "bearer   xyz", "PRIVATE-TOKEN: glpat-zzz", "private-token=glpat-zzz", 'PRIVATE-TOKEN "glpat-zzz"'):
            said = redact.redact("before " + text + " after", [])
            for piece in ("abc.def-123", "xyz", "glpat-zzz"):
                self.assertNotIn(piece, said, text)
            self.assertIn("before", said)
            self.assertIn("after", said)

    def test_an_empty_secret_is_ignored_and_plain_words_are_kept(self):
        self.assertEqual(redact.redact("nothing to hide here", ["", None]), "nothing to hide here")

    def test_the_project_secrets_are_every_token_and_key_and_no_password_hash(self):
        found = secrets_object().all_values()
        for value in list(SECRETS.values()) + ["another-hook-secret-1234"]:
            self.assertIn(value, found)
        self.assertNotIn("scrypt$16$8$1$aaaa$bbbb", found)


class EveryRealSideTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.deadline = Deadline(30, helpers.Clock())
        self.all = secrets_object().all_values()
        self.words = "words: " + " ".join(SECRETS.values()) + " Bearer leaked-bearer-1 PRIVATE-TOKEN: leaked-private-1"

    def assert_clean(self, text):
        self.assertTrue(text)
        for value in list(SECRETS.values()) + ["leaked-bearer-1", "leaked-private-1"]:
            self.assertNotIn(value, text)

    def test_the_boards_words_on_a_refused_write(self):
        from qa.board_http import HttpBoard
        board = HttpBoard("https://board.example.test", "acme", SECRETS["board"], self.transport, self.deadline, 5, self.all)
        self.transport.write_replies[("POST", "https://board.example.test/api/issues/i1/comments")] = Reply(422, json.dumps({"error": self.words}))
        answer = board.add_comment("i1", "b")
        self.assertIn("words:", answer.problem)
        self.assert_clean(answer.problem)

    def test_the_git_hosts_words_on_a_refused_tag(self):
        from qa.githost_http import HttpGitHost
        from qa.registry import Repo
        host = HttpGitHost("https://git.example.test/api/v4", [Repo("app", "acme/app", "App")], {"app": SECRETS["read"]}, self.transport, self.deadline, 5, self.all)
        self.transport.write_replies[("POST", "https://git.example.test/api/v4/projects/acme%2Fapp/repository/tags")] = Reply(400, json.dumps({"message": self.words}))
        answer = host.create_tag("app", "v1.0.0", "c" * 40, "m", SECRETS["release"])
        self.assertIn("words:", answer.problem)
        self.assert_clean(answer.problem)

    def test_what_an_app_site_echoes_in_a_status_that_is_not_one(self):
        from qa.appsite_http import HttpAppSite
        from qa.registry import Repo
        site = HttpAppSite([Repo("app", "acme/app", "App", "https://dev.example.test/qa/status")], SECRETS["app"], self.transport, self.deadline, 5, self.all)
        self.transport.replies["https://dev.example.test/qa/status"] = Reply(200, json.dumps({"app": self.words, "environment": "dev"}))
        answer = site.status("app", "dev")
        self.assertFalse(answer.ok)
        self.assertIn("another app", answer.problem)
        self.assert_clean(answer.problem)
        self.transport.replies["https://dev.example.test/qa/status"] = Reply(200, json.dumps({"app": "app", "environment": self.words}))
        self.assert_clean(site.status("app", "dev").problem)

    def test_the_webhooks_sentences(self):
        from qa.webhook_http import HttpWebhook
        hook = HttpWebhook("https://hook.example.test/run", SECRETS["hook"], self.transport, 5, self.all)
        self.transport.write_replies[("POST", "https://hook.example.test/run")] = Reply(500, self.words)
        answer = hook.ask(webhook.Ask("p", "app", None, "u", "2026-12-03T07:00:00Z"), 1.0)
        self.assertFalse(answer.ok)
        self.assert_clean(answer.problem)


class ThroughTheServicesTest(helpers.Workspace):
    """services.real hands each side every secret of the project it is for."""

    def test_the_real_sides_are_built_with_the_whole_secrets_file(self):
        self.add_project("alpha", secret_changes={"release_tokens": {"app": "fake-release-token-zzz999"}})
        project = self.load_registry().current("alpha")
        transport = FakeTransport()
        real = services.real(transport)
        everything = project.secrets.all_values()
        for value in (project.secrets.board_key, project.secrets.app_token, project.secrets.harness_token, "fake-release-token-zzz999",
                      helpers.SECRET_VALUES["repo_token"], helpers.SECRET_VALUES["webhook_secret"]):
            self.assertIn(value, everything)
        deadline = Deadline(30, helpers.Clock())
        url = "https://git.example.test/api/v4/projects/acme%2Fapp/repository/tags"
        transport.write_replies[("POST", url)] = Reply(400, json.dumps({"message": "no: %s %s" % (project.secrets.board_key, project.secrets.harness_token)}))
        answer = real.githost_for(project, deadline).create_tag("app", "v1.0.0", "c" * 40, "m", "fake-release-token-zzz999")
        self.assertNotIn(project.secrets.board_key, answer.problem)
        self.assertNotIn(project.secrets.harness_token, answer.problem)
        self.assertIn("no:", answer.problem)


class ReleaseRefusalWordsTest(ReleaseCase):
    def test_a_refusal_shown_and_stored_carries_no_secret_of_the_project(self):
        secrets = self.registry.current("alpha").secrets
        self.git.create_answer = Answer(problem="Validation failed: %s %s %s Bearer leaked-1" % (secrets.board_key, secrets.app_token, secrets.harness_token), status=422)
        self.git.create_makes_tag = False
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        page = self.say()
        for value in (secrets.board_key, secrets.app_token, secrets.harness_token, "leaked-1"):
            self.assertNotIn(value, row.reason)
            self.assertNotIn(value, page)
        self.assertIn("Validation failed", row.reason)


if __name__ == "__main__":
    unittest.main()
