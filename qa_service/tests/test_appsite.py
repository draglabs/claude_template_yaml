import json
import unittest
from datetime import date

import helpers
from qa import appsite
from qa.answer import Deadline
from qa.appsite import Status
from qa.appsite_http import HttpAppSite
from qa.fakes.transport import FakeTransport
from qa.registry import Repo
from qa.transport import Reply, TransportError

SHA = "0123456789abcdef0123456789abcdef01234567"
TOKEN = helpers.SECRET_VALUES["app_token"]
REPOS = [Repo("app", "acme/app", "App", "https://dev.example.test/qa/status", "https://app.example.test/qa/status"),
         Repo("api", "acme/api", "Api", "https://api-dev.example.test/qa/status", None),
         Repo("plugin", "acme/plugin", "Plugin")]


def dev(**changes):
    data = {"app": "app", "environment": "dev", "commit": SHA, "committed_at": "2026-12-02T21:14:00Z",
            "deployed_at": "2026-12-03T06:40:00Z", "version": None,
            "flags": [{"name": "new-checkout", "ticket": "ACM-12", "added": "2026-11-20"}]}
    data.update(changes)
    return data


def live(**changes):
    data = {"app": "app", "environment": "production", "commit": SHA, "committed_at": "2026-12-01T10:00:00Z",
            "deployed_at": "2026-12-01T11:00:00Z", "version": "v1.4.2", "flags": None}
    data.update(changes)
    return data


class ParseStatusTest(unittest.TestCase):
    def parse(self, data, app="app", environment="dev"):
        return appsite.parse_status(json.dumps(data), app, environment, secrets=())

    def test_the_fixed_shape_on_dev_and_on_production(self):
        status = self.parse(dev()).value
        self.assertEqual((status.app, status.environment, status.commit, status.version), ("app", "dev", SHA, None))
        self.assertEqual((status.committed_at, status.deployed_at), ("2026-12-02T21:14:00Z", "2026-12-03T06:40:00Z"))
        self.assertEqual(status.flags[0].added, date(2026, 11, 20))
        released = self.parse(live(), environment="production").value
        self.assertEqual((released.version, released.flags), ("v1.4.2", ()))

    def test_an_app_or_environment_that_is_not_what_was_asked_is_a_fault_in_words(self):
        wrong_app = self.parse(dev(app="other"))
        self.assertFalse(wrong_app.ok)
        self.assertIn("app", wrong_app.problem)
        self.assertIn("other", wrong_app.problem)
        wrong_environment = self.parse(live(), environment="dev")
        self.assertIn("environment", wrong_environment.problem)
        self.assertFalse(wrong_environment.ok)

    def test_a_commit_must_be_a_full_sha(self):
        for bad in ("nope", "abc1234", 5, None):
            self.assertFalse(self.parse(dev(commit=bad)).ok, bad)
        self.assertTrue(self.parse(dev(commit="a" * 64)).ok)

    def test_the_two_times_must_be_times(self):
        for field in ("committed_at", "deployed_at"):
            for bad in ("soon", None, 5, ""):
                answer = self.parse(dev(**{field: bad}))
                self.assertFalse(answer.ok, (field, bad))
                self.assertIn(field, answer.problem)

    def test_version_is_null_on_dev_and_a_tag_on_production(self):
        self.assertFalse(self.parse(dev(version="v1")).ok)
        self.assertTrue(self.parse(dev(version=None)).ok)
        self.assertFalse(self.parse(live(version=None), environment="production").ok)
        self.assertFalse(self.parse(live(version=3), environment="production").ok)

    def test_flags_are_on_dev_only(self):
        self.assertFalse(self.parse(dev(flags=None)).ok)
        self.assertFalse(self.parse(live(flags=[]), environment="production").ok)
        self.assertEqual(self.parse(dev(flags=[])).value.flags, ())

    def test_one_flag_that_is_not_whole_fails_the_list(self):
        good = {"name": "x", "ticket": "ACM-1", "added": "2026-11-20"}
        for bad in ({"name": "y"}, {"name": "y", "ticket": "A", "added": "soon"}, {"name": "", "ticket": "A", "added": "2026-11-20"}, 5):
            self.assertFalse(self.parse(dev(flags=[good, bad])).ok, bad)

    def test_text_that_is_not_an_object_is_a_fault(self):
        for text in ("{", "[1]", "null", ""):
            self.assertFalse(appsite.parse_status(text, "app", "dev", secrets=()).ok, text)

    def test_a_posted_status_is_checked_without_naming_what_was_asked(self):
        self.assertEqual(appsite.parse_status(json.dumps(dev()), None, None, secrets=()).value.app, "app")
        self.assertFalse(appsite.parse_status(json.dumps(dev(environment="staging")), None, None, secrets=()).ok)
        self.assertFalse(appsite.parse_status(json.dumps(dev(app="")), None, None, secrets=()).ok)

    def test_a_deeply_nested_answer_is_the_same_fault_as_one_that_is_not_json(self):
        nested = "[" * 100000
        answer = appsite.parse_status(nested, "app", "dev", secrets=())
        self.assertFalse(answer.ok)
        self.assertEqual(answer.problem, appsite.parse_status("{", "app", "dev", secrets=()).problem)
        self.assertIsNone(Status.from_json(nested))

    def test_fields_beyond_the_fixed_shape_are_ignored(self):
        self.assertTrue(self.parse(dev(extra={"a": 1}, build="x")).ok)

    def test_a_status_survives_being_kept(self):
        status = self.parse(dev()).value
        self.assertEqual(Status.from_json(status.to_json()), status)
        self.assertIsNone(Status.from_json("{not json"))
        self.assertIsNone(Status.from_json('{"app": "x"}'))


class HttpAppSiteTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.site = HttpAppSite(REPOS, TOKEN, self.transport, Deadline(10, self.clock), 5, [TOKEN])
        self.transport.replies[REPOS[0].dev_status_url] = Reply(200, json.dumps(dev()))
        self.transport.replies[REPOS[0].prod_status_url] = Reply(200, json.dumps(live()))
        self.transport.replies[REPOS[1].dev_status_url] = Reply(200, json.dumps(dev(app="api")))

    def test_one_get_of_the_status_address_with_the_app_token_in_a_header(self):
        self.assertEqual(self.site.status("app", "dev").value.commit, SHA)
        self.assertEqual(self.site.status("app", "production").value.version, "v1.4.2")
        self.assertEqual([url for url, _, _ in self.transport.calls], [REPOS[0].dev_status_url, REPOS[0].prod_status_url])
        for url, headers, _ in self.transport.calls:
            self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
            self.assertNotIn(TOKEN, url)

    def test_an_answer_for_another_app_is_a_fault_shown_in_words(self):
        self.transport.replies[REPOS[1].dev_status_url] = Reply(200, json.dumps(dev(app="app")))
        answer = self.site.status("api", "dev")
        self.assertFalse(answer.ok)
        self.assertIn("api", answer.problem)
        self.assertIn("another app", answer.problem)

    def test_an_answer_for_another_environment_is_a_fault_shown_in_words(self):
        self.transport.replies[REPOS[0].prod_status_url] = Reply(200, json.dumps(dev()))
        answer = self.site.status("app", "production")
        self.assertFalse(answer.ok)
        self.assertIn("another environment", answer.problem)

    def test_a_way_to_fail_is_said_in_words_naming_the_app_and_not_the_token(self):
        cases = {"refused the app token (HTTP 401)": Reply(401, TOKEN), "HTTP 500": Reply(500, ""),
                 "did not answer in time": TransportError(True, "timeout"), "could not be reached (OSError)": TransportError(False, "OSError"),
                 "not JSON": Reply(200, "<html>"), "larger than": Reply(200, "x", too_large=True)}
        for expected, canned in cases.items():
            self.transport.replies[REPOS[1].dev_status_url] = canned
            answer = self.site.status("api", "dev")
            self.assertFalse(answer.ok)
            self.assertIn(expected, answer.problem)
            self.assertIn("api", answer.problem)
            self.assertNotIn(TOKEN, answer.problem)

    def test_a_deeply_nested_reply_is_a_sentence_and_not_an_exception(self):
        self.transport.replies[REPOS[1].dev_status_url] = Reply(200, "[" * 100000)
        answer = self.site.status("api", "dev")
        self.assertFalse(answer.ok)
        self.assertIn("not JSON", answer.problem)

    def test_an_app_with_no_address_for_the_environment_is_not_asked(self):
        for app, env in (("other", "dev"), ("api", "production"), ("plugin", "dev"), ("app", "staging")):
            self.assertFalse(self.site.status(app, env).ok)
        self.assertEqual(self.transport.calls, [])

    def test_a_spent_budget_sends_nothing(self):
        self.clock.forward(11)
        self.assertFalse(self.site.status("app", "dev").ok)
        self.assertEqual(self.transport.calls, [])


if __name__ == "__main__":
    unittest.main()
