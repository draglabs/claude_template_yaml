import copy
import json

import helpers
from qa import harness
from qa.fakes.services import FakeServices
from qa.wsgi import App
from test_api_status import ALPHA, ALPHA_RELEASE, BETA, PLUGIN_REPOS, TOKEN_A, TOKEN_B
from test_appsite import SHA

SHA2 = "fedcba9876543210fedcba9876543210fedcba98"


def run(**changes):
    data = {"commit": SHA, "run_url": "https://ci.example.test/runs/41", "started": "2026-12-03T07:00:00Z", "seconds": 212,
            "suites": [{"title": "Sign in", "cases": [
                {"title": "A wrong password is refused", "result": "passed"},
                {"title": "A locked account says so", "result": "skipped", "reason": "no mail server on dev"},
                {"title": "A right password signs in", "result": "failed", "reason": "the page stayed blank"}]}]}
    data.update(changes)
    return data


class HarnessCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", repos=PLUGIN_REPOS, secret_changes={"harness_token": TOKEN_A})
        self.add_project("beta", secret_changes={"harness_token": TOKEN_B})
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.client = helpers.Client(App(self.registry, self.clock, self.fake.services))

    def post(self, body, token=TOKEN_B, host=BETA, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.client.request("POST", "/api/harness", host, headers=headers, origin=None, raw=raw, **kw)

    def store(self, project="beta"):
        return self.registry._projects[project].store

    def kept(self, project="beta", **filters):
        return self.store(project).load_runs(**filters)[0]


class PostRunTest(HarnessCase):
    def test_a_good_run_is_kept_with_its_suites_and_cases_and_needs_no_origin_or_form_token(self):
        response = self.post(run())
        self.assertEqual(response.status, 200)
        answer = json.loads(response.body)
        self.assertEqual((answer["ok"], answer["app"], answer["commit"]), (True, "app", SHA))
        self.assertEqual(response.all_headers("Set-Cookie"), [])
        [row] = self.kept()
        self.assertEqual((row.app, row.commit, row.run_url, row.seconds, row.arrived), ("app", SHA, "https://ci.example.test/runs/41", 212, self.clock.now))
        self.assertEqual((row.passed, row.failed, row.skipped), (1, 1, 1))
        detail = self.store().load_run(row.id)
        [suite] = detail.suites
        self.assertEqual(suite.title, "Sign in")
        self.assertEqual([(c.title, c.result, c.reason) for c in suite.cases],
                         [("A wrong password is refused", "passed", ""), ("A locked account says so", "skipped", "no mail server on dev"),
                          ("A right password signs in", "failed", "the page stayed blank")])

    def test_two_posts_for_one_commit_are_two_runs_and_nothing_is_overwritten(self):
        self.post(run())
        self.clock.forward(60)
        self.post(run(seconds=5))
        rows = self.kept()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(row.seconds for row in rows), [5, 212])

    def test_the_bound_drops_the_oldest_run_of_that_app_and_its_suites_and_cases(self):
        self.store().max_runs_per_app = 3
        for n in range(5):
            self.clock.forward(1)
            self.post(run(seconds=n))
        rows = self.kept()
        self.assertEqual(sorted(row.seconds for row in rows), [2, 3, 4])
        self.assertEqual(self.store().count_run_children(), (3, 9))      # suites, cases: none left for a dropped run

    def test_the_run_for_the_deployed_commit_is_never_dropped_by_the_bound(self):
        from qa.appsite import Status
        self.store().keep_asked("app", "dev", self.clock.now, Status("app", "dev", SHA, "2026-12-02T10:00:00Z", "2026-12-03T06:00:00Z").to_json(), "")
        self.store().max_runs_per_app = 2
        self.post(run(commit=SHA, seconds=1))
        for n in range(4):
            self.clock.forward(1)
            self.post(run(commit=SHA2, seconds=10 + n))
        seconds = sorted(row.seconds for row in self.kept())
        self.assertEqual(seconds, [1, 12, 13])        # the newest two overall, and the newest run of the deployed commit

    def test_the_bound_is_per_app(self):
        self.store("alpha").max_runs_per_app = 2
        for n in range(3):
            self.post(run(app="app", seconds=n), token=TOKEN_A, host=ALPHA)
        self.post(run(app="plugin"), token=TOKEN_A, host=ALPHA)
        rows = self.kept("alpha")
        self.assertEqual(sorted((row.app, row.seconds) for row in rows), [("app", 1), ("app", 2), ("plugin", 212)])

    def test_the_default_bound_is_a_named_number_in_the_hundreds(self):
        from qa import store
        self.assertTrue(100 <= store.MAX_RUNS_PER_APP < 1000)
        self.assertEqual(self.store().max_runs_per_app, store.MAX_RUNS_PER_APP)

    def test_fields_beyond_the_format_are_ignored(self):
        self.assertEqual(self.post(run(extra="x", suites=[{"title": "S", "other": 1, "cases": [{"title": "C", "result": "passed", "x": 1}]}])).status, 200)

    def test_a_failed_case_may_carry_a_reason_or_not(self):
        body = run(suites=[{"title": "S", "cases": [{"title": "C", "result": "failed"}]}])
        self.assertEqual(self.post(body).status, 200)

    def test_a_time_with_an_offset_and_seconds_that_are_a_fraction_are_read(self):
        from qa.times import parse_time
        self.assertEqual(self.post(run(started="2026-12-03T09:00:00+02:00", seconds=1.5)).status, 200)
        [row] = self.kept()
        self.assertEqual((row.started, row.seconds), (parse_time("2026-12-03T07:00:00Z"), 1.5))


class LatestByArrivalTest(HarnessCase):
    def test_runs_are_ordered_by_arrival_and_started_is_kept_as_reported(self):
        self.post(run(started="2026-12-03T09:00:00Z", seconds=1))
        self.post(run(started="2001-01-01T00:00:00Z", seconds=2))          # an ancient clock arrives later
        newest = self.store().latest_run("app", SHA)
        self.assertEqual(newest.row.seconds, 2)
        self.assertEqual(self.kept()[0].seconds, 2)
        from qa.times import parse_time
        self.assertEqual(newest.row.started, parse_time("2001-01-01T00:00:00Z"))

    def test_a_future_started_cannot_hide_a_later_run(self):
        self.post(run(started="2027-01-15T08:03:00Z", seconds=1))
        self.clock.forward(60)
        self.post(run(started="2026-12-03T07:00:00Z", seconds=2))
        self.assertEqual(self.store().latest_run("app", SHA).row.seconds, 2)


class ApiStatusTimesTest(HarnessCase):
    def test_a_status_with_an_impossible_time_is_a_400_not_a_500(self):
        from test_appsite import dev
        for field, value in (("committed_at", "2026-02-31T10:00:00Z"), ("deployed_at", "2026-12-03T07:00:00+99:99"),
                             ("committed_at", "2026-12-03T07:00:00+24:00")):
            raw = json.dumps(dev(app="app", **{field: value})).encode()
            response = self.client.request("POST", "/api/status", BETA, headers={"Authorization": "Bearer " + TOKEN_B}, origin=None, raw=raw)
            self.assertEqual(response.status, 400, (field, value))
            self.assertIn(field, json.loads(response.body)["error"])


class ApplicationNameTest(HarnessCase):
    def test_with_several_apps_a_missing_app_is_refused_in_words_and_nothing_is_kept(self):
        response = self.post(run(), token=TOKEN_A, host=ALPHA)
        self.assertEqual(response.status, 400)
        self.assertIn("app", json.loads(response.body)["error"])
        self.assertIn("app, plugin", json.loads(response.body)["error"])
        self.assertEqual(self.kept("alpha"), [])

    def test_an_unknown_app_is_refused_with_one_app_or_several(self):
        for token, host, project in ((TOKEN_A, ALPHA, "alpha"), (TOKEN_B, BETA, "beta")):
            response = self.post(run(app="elsewhere"), token=token, host=host)
            self.assertEqual(response.status, 404, project)
            self.assertIn("no app registered", json.loads(response.body)["error"])
            self.assertEqual(self.kept(project), [])

    def test_an_app_that_is_not_text_is_refused(self):
        self.assertEqual(self.post(run(app=3)).status, 400)

    def test_with_several_apps_the_named_app_is_the_one_the_run_is_kept_for(self):
        self.assertEqual(self.post(run(app="plugin"), token=TOKEN_A, host=ALPHA).status, 200)
        self.assertEqual([row.app for row in self.kept("alpha")], ["plugin"])


class RefusalsTest(HarnessCase):
    def refused(self, body, words, status=400):
        response = self.post(body)
        self.assertEqual(response.status, status, body)
        error = json.loads(response.body)["error"]
        self.assertIn(words, error, body)
        self.assertEqual(self.kept(), [], body)
        return error

    def with_suite(self, **changes):
        suite = {"title": "S", "cases": [{"title": "C", "result": "passed"}]}
        suite.update(changes)
        return run(suites=[suite])

    def with_case(self, **changes):
        case = {"title": "C", "result": "passed"}
        case.update(changes)
        return run(suites=[{"title": "S", "cases": [case]}])

    def test_each_malformed_field_is_refused_with_its_own_reason(self):
        for body, words in ((b"{", "not JSON"), (b"[]", "not a JSON object"),
                            (run(commit="abc"), "commit"), (run(commit=5), "commit"), (run(commit=SHA.upper()), "commit"),
                            (run(run_url="javascript:alert(1)"), "run_url"), (run(run_url="http://ci.example.test/1"), "run_url"),
                            (run(run_url="https://127.0.0.1/1"), "run_url"), (run(run_url=None), "run_url"),
                            (run(started="yesterday"), "started"), (run(started=5), "started"),
                            (run(seconds=-1), "seconds"), (run(seconds="212"), "seconds"), (run(seconds=True), "seconds"),
                            (run(suites=[]), "at least one suite"), (run(suites="x"), "suites"), (run(suites=["x"]), "suite"),
                            (self.with_suite(title=" "), "title"), (self.with_suite(title=7), "title"), (self.with_suite(cases="x"), "cases"),
                            (self.with_suite(cases=[]), "cases"), (self.with_suite(cases=["x"]), "case"),
                            (self.with_case(title=""), "title"), (self.with_case(result="ok"), "result"),
                            (self.with_case(result="PASSED"), "result"), (self.with_case(result=None), "result"),
                            (self.with_case(reason=4), "reason")):
            self.refused(body, words)

    def test_a_non_finite_number_is_refused(self):
        self.refused(b'{"commit": "%s", "run_url": "https://ci.example.test/1", "started": "2026-12-03T07:00:00Z", "seconds": NaN, '
                     b'"suites": [{"title": "S", "cases": [{"title": "C", "result": "passed"}]}]}' % SHA.encode(), "seconds")

    def test_a_number_too_large_for_a_float_is_refused_with_a_reason_not_a_500(self):
        body = (b'{"commit": "%s", "run_url": "https://ci.example.test/1", "started": "2026-12-03T07:00:00Z", "seconds": 1%s, '
                b'"suites": [{"title": "S", "cases": [{"title": "C", "result": "passed"}]}]}' % (SHA.encode(), b"0" * 400))
        self.refused(body, "seconds")
        self.refused(b'{"seconds": -1%s}' % (b"0" * 400), "commit")

    def test_a_started_that_is_not_a_real_time_is_refused_with_its_reason(self):
        for started in ("2026-02-31T07:00:00Z", "2026-13-01T07:00:00Z", "2026-12-03T25:00:00Z", "2026-12-03T07:00:00+99:99",
                        "2026-12-03T07:00:00+24:00", "2026-12-03T07:00:00+01:60", "0000-01-01T00:00:00Z"):
            self.refused(run(started=started), "started")

    def test_a_started_more_than_a_few_minutes_ahead_of_the_service_clock_is_refused(self):
        self.refused(run(started="2027-01-15T08:10:00Z"), "ahead")      # the clock reads 2027-01-15T08:00:00Z
        self.assertEqual(self.post(run(started="2027-01-15T08:03:00Z")).status, 200)
        self.assertTrue(0 < harness.START_SLACK_S <= 600)

    def test_a_skipped_case_without_a_reason_is_refused_and_says_which_case(self):
        for case in ({"title": "Needs mail", "result": "skipped"}, {"title": "Needs mail", "result": "skipped", "reason": "  "},
                     {"title": "Needs mail", "result": "skipped", "reason": None}):
            error = self.refused(run(suites=[{"title": "S", "cases": [case]}]), "reason")
            self.assertIn("Needs mail", error)

    def test_a_javascript_run_url_is_refused_at_the_post_so_it_is_never_stored_or_linked(self):
        self.refused(run(run_url="javascript:alert(1)"), "https")

    def test_a_control_character_in_a_title_or_reason_is_refused(self):
        self.refused(self.with_case(title="two\nlines"), "control")
        self.refused(self.with_case(result="failed", reason="a\tb"), "control")

    def test_the_caps_are_named_and_a_refusal_says_which_was_exceeded(self):
        suites = [{"title": "S%d" % n, "cases": [{"title": "C", "result": "passed"}]} for n in range(harness.MAX_SUITES + 1)]
        self.refused(run(suites=suites), "%d suites" % harness.MAX_SUITES)
        cases = [{"title": "C%d" % n, "result": "passed"} for n in range(harness.MAX_CASES + 1)]
        self.refused(run(suites=[{"title": "S", "cases": cases}]), "%d cases" % harness.MAX_CASES)
        self.refused(self.with_suite(title="x" * (harness.MAX_TITLE + 1)), "%d characters" % harness.MAX_TITLE)
        self.refused(self.with_case(title="x" * (harness.MAX_TITLE + 1)), "%d characters" % harness.MAX_TITLE)
        self.refused(self.with_case(result="failed", reason="x" * (harness.MAX_REASON + 1)), "%d characters" % harness.MAX_REASON)
        self.refused(run(run_url="https://ci.example.test/" + "x" * harness.MAX_URL), "%d characters" % harness.MAX_URL)

    def test_a_body_that_is_too_large_is_refused_with_413_and_json(self):
        response = self.post(b"{" + b" " * (harness.BODY_MAX_BYTES + 10) + b"}")
        self.assertEqual(response.status, 413)
        self.assertIn("error", json.loads(response.body))

    def test_a_deeply_nested_body_is_refused_with_400_and_no_trace(self):
        for body in (b"[" * 30000, b'{"a":' * 30000):
            response = self.post(body)
            self.assertEqual(response.status, 400)
            self.assertIn("error", json.loads(response.body))
            self.assertNotIn(b"Traceback", response.body)
        self.assertEqual(self.kept(), [])


class TokenTest(HarnessCase):
    def test_no_token_a_wrong_token_and_another_projects_token_are_401(self):
        for token in (None, "wrong", TOKEN_A, ""):
            response = self.post(run(), token=token)
            self.assertEqual(response.status, 401, token)
            self.assertEqual(response.header("WWW-Authenticate"), "Bearer")
            self.assertIn("error", json.loads(response.body))
        self.assertEqual(self.kept(), [])
        self.assertEqual(self.post(run(app="app"), token=TOKEN_B, host=ALPHA).status, 401)

    def test_the_token_is_in_no_answer_and_no_log_line(self):
        with self.assertLogs("qa", level="DEBUG") as logged:
            answers = [self.post(run(), token=token) for token in (TOKEN_B, "wrong-token-xyz", TOKEN_A)]
            answers.append(self.post(b"{", token=TOKEN_B))
        for token in (TOKEN_A, TOKEN_B, "wrong-token-xyz"):
            for answer in answers:
                self.assertNotIn(token.encode(), answer.body)
            self.assertNotIn(token, "\n".join(logged.output))

    def test_a_get_is_405_and_the_release_host_does_not_reach_it(self):
        response = self.client.get("/api/harness", BETA)
        self.assertEqual(response.status, 405)
        self.assertEqual(json.loads(response.body).keys(), {"error"})
        self.assertEqual(self.post(run(), host="release.beta.example.test").status, 404)

    def test_a_bearer_scheme_is_required(self):
        response = self.client.request("POST", "/api/harness", BETA, headers={"Authorization": "Basic " + TOKEN_B}, origin=None,
                                       raw=json.dumps(run()).encode())
        self.assertEqual(response.status, 401)
