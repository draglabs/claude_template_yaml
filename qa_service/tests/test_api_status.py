import json
import re

import helpers
from qa.fakes.services import FakeServices
from qa.wsgi import App
from test_appsite import SHA, dev, live

ALPHA, ALPHA_RELEASE, BETA = "qa.alpha.example.test", "release.alpha.example.test", "qa.beta.example.test"
TOKEN_A, TOKEN_B = "fake-harness-token-alpha-11", "fake-harness-token-beta-22"
PLUGIN_REPOS = [{"name": "app", "git_project": "acme/app", "board_project": "App", "dev_status_url": "https://dev.example.test/s"},
                {"name": "plugin", "git_project": "acme/plugin", "board_project": "Plugin"}]


class ApiCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", repos=PLUGIN_REPOS, secret_changes={"harness_token": TOKEN_A})
        self.add_project("beta", secret_changes={"harness_token": TOKEN_B})
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.client = helpers.Client(helpers_app(self))

    def post(self, body, token=TOKEN_A, host=ALPHA, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.client.request("POST", "/api/status", host, headers=headers, origin=None, raw=raw, **kw)

    def kept(self, project="alpha"):
        return self.registry._projects[project].store.load_statuses()


def helpers_app(case):
    return App(case.registry, case.clock, case.fake.services)


class PostStatusTest(ApiCase):
    def test_a_post_with_the_projects_token_is_kept_without_a_browser_origin_or_form_token(self):
        response = self.post(live(app="plugin"))
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.body)["ok"], True)
        row = self.kept()[("plugin", "production", "posted")]
        self.assertEqual((row.at, json.loads(row.body)["version"]), (self.clock.now, "v1.4.2"))
        self.assertEqual(response.all_headers("Set-Cookie"), [])

    def test_the_latest_post_per_app_and_environment_is_the_one_kept(self):
        self.post(dev(app="plugin", commit="a" * 40))
        self.clock.forward(60)
        self.post(dev(app="plugin", commit="b" * 40))
        self.post(live(app="plugin"))
        kept = self.kept()
        self.assertEqual(json.loads(kept[("plugin", "dev", "posted")].body)["commit"], "b" * 40)
        self.assertIn(("plugin", "production", "posted"), kept)

    def test_a_post_for_an_app_that_is_not_registered_is_refused_and_keeps_nothing(self):
        response = self.post(dev(app="elsewhere"))
        self.assertEqual(response.status, 404)
        self.assertIn("error", json.loads(response.body))
        self.assertEqual(self.kept(), {})

    def test_no_token_a_wrong_token_and_another_projects_token_are_refused(self):
        for token in (None, "wrong", TOKEN_B, ""):
            response = self.post(dev(app="plugin"), token=token)
            self.assertEqual(response.status, 401, token)
            self.assertIn("error", json.loads(response.body))
            self.assertEqual(response.header("WWW-Authenticate"), "Bearer")
        self.assertEqual(self.kept(), {})
        self.assertEqual(self.post(dev(app="plugin"), token=TOKEN_A).status, 200)
        # the same token on the project it belongs to works there only
        self.assertEqual(self.post(dev(app="app"), token=TOKEN_B, host=BETA).status, 200)

    def test_a_token_is_never_in_an_answer_and_a_non_bearer_header_is_refused(self):
        for token in ("wrong-token-xyz", TOKEN_B):
            response = self.post(dev(app="plugin"), token=token)
            self.assertNotIn(token.encode(), response.body)
        response = self.client.request("POST", "/api/status", ALPHA, headers={"Authorization": "Basic " + TOKEN_A}, origin=None,
                                       raw=json.dumps(dev(app="plugin")).encode())
        self.assertEqual(response.status, 401)

    def test_a_body_that_is_not_the_fixed_shape_is_refused_in_words(self):
        for body in (b"{", b"[]", dev(app="plugin", commit="abc"), dev(app="plugin", environment="staging"),
                     dev(app="plugin", flags=None), live(app="plugin", version=None)):
            response = self.post(body)
            self.assertEqual(response.status, 400, body)
            self.assertIn("error", json.loads(response.body))
        self.assertEqual(self.kept(), {})

    def test_a_deeply_nested_body_is_refused_with_400_like_any_body_that_is_not_json(self):
        response = self.post(b"[" * 30000)
        self.assertEqual(response.status, 400)
        self.assertIn("error", json.loads(response.body))
        self.assertEqual(self.kept(), {})

    def test_a_body_that_is_too_large_is_refused_with_json(self):
        response = self.post(b"{" + b" " * 70_000 + b"}")
        self.assertEqual(response.status, 413)
        self.assertIn("error", json.loads(response.body))

    def test_the_other_methods_and_the_release_host_do_not_reach_it(self):
        self.assertEqual(self.client.get("/api/status", ALPHA).status, 405)
        self.assertEqual(json.loads(self.client.get("/api/status", ALPHA).body).keys(), {"error"})
        self.assertEqual(self.post(dev(app="plugin"), host=ALPHA_RELEASE).status, 404)

    def test_a_form_post_to_another_path_still_needs_its_origin_and_token(self):
        response = self.client.post("/signout", ALPHA, {"csrf_token": "x"}, origin=None)
        self.assertEqual(response.status, 403)

    def test_a_post_for_an_app_with_a_status_address_is_kept_and_says_it_will_not_win(self):
        response = self.post(dev(app="app"))
        self.assertEqual(response.status, 200)
        self.assertIn("asked", json.loads(response.body)["note"])
        self.assertIn(("app", "dev", "posted"), self.kept())
