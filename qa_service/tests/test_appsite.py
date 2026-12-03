import json
import unittest
from datetime import date

import helpers
from qa import appsite
from qa.answer import Deadline
from qa.appsite_http import HttpAppSite
from qa.fakes.transport import FakeTransport
from qa.registry import Repo
from qa.transport import Reply, TransportError

SHA = "0123456789abcdef0123456789abcdef01234567"
TOKEN = helpers.SECRET_VALUES["app_token"]
REPOS = [Repo("app", "acme/app", "https://dev.example.test/qa/version", "https://dev.example.test/qa/flags"),
         Repo("api", "acme/api", "https://api.example.test/qa/version", "https://api.example.test/qa/flags")]


class ParseTest(unittest.TestCase):
    def test_a_commit_must_be_a_full_sha(self):
        self.assertEqual(appsite.parse_version(json.dumps({"commit": SHA})).value, SHA)
        for bad in ("nope", json.dumps({"commit": "abc1234"}), json.dumps({"commit": 5}), json.dumps([SHA])):
            self.assertFalse(appsite.parse_version(bad).ok, bad)

    def test_flags_with_a_date(self):
        flags = appsite.parse_flags(json.dumps({"flags": [{"name": "x", "ticket": "ACM-1", "added": "2026-11-20"}]})).value
        self.assertEqual(flags[0].added, date(2026, 11, 20))
        self.assertEqual(appsite.parse_flags('{"flags": []}').value, ())

    def test_one_entry_that_is_not_whole_fails_the_list(self):
        good = {"name": "x", "ticket": "ACM-1", "added": "2026-11-20"}
        for bad in ({"name": "y"}, {"name": "y", "ticket": "A", "added": "soon"}, {"name": "", "ticket": "A", "added": "2026-11-20"}, 5):
            self.assertFalse(appsite.parse_flags(json.dumps({"flags": [good, bad]})).ok, bad)
        self.assertFalse(appsite.parse_flags("{").ok)
        self.assertFalse(appsite.parse_flags('{"flags": 3}').ok)


class StandInTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.site = HttpAppSite(REPOS, TOKEN, self.transport, Deadline(10, self.clock), 5)
        for repo in REPOS:
            self.transport.replies[repo.version_url] = Reply(200, json.dumps({"commit": SHA}))
            self.transport.replies[repo.flags_url] = Reply(200, json.dumps({"flags": []}))

    def test_the_status_is_composed_from_the_two_addresses_with_the_bearer_token(self):
        status = self.site.status("app", "dev").value
        self.assertEqual((status.app, status.environment, status.commit, status.version, status.flags),
                         ("app", "dev", SHA, None, ()))
        self.assertEqual([url for url, _, _ in self.transport.calls], [REPOS[0].version_url, REPOS[0].flags_url])
        for url, headers, _ in self.transport.calls:
            self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)

    def test_an_endpoint_that_fails_is_said_in_words_naming_the_app_and_not_the_token(self):
        cases = {"refused the app token (HTTP 401)": Reply(401, TOKEN), "HTTP 500": Reply(500, ""),
                 "did not answer in time": TransportError(True, "timeout"), "could not be reached (OSError)": TransportError(False, "OSError"),
                 "not JSON": Reply(200, "<html>")}
        for expected, canned in cases.items():
            self.transport.replies[REPOS[1].flags_url] = canned
            answer = self.site.status("api", "dev")
            self.assertFalse(answer.ok)
            self.assertIn(expected, answer.problem)
            self.assertIn("api", answer.problem)
            self.assertNotIn(TOKEN, answer.problem)

    def test_an_app_or_environment_that_is_not_registered_is_not_asked_for(self):
        for app, env in (("other", "dev"), ("app", "production")):
            self.assertFalse(self.site.status(app, env).ok)
        self.assertEqual(self.transport.calls, [])


if __name__ == "__main__":
    unittest.main()
