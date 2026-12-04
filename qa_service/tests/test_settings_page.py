import json
import os
import re
import sqlite3
import stat
import unittest

import helpers
from qa import signin
from qa.answer import Answer
from qa.board import Identity
from qa.registry import Registry
from settings_case import (ACTIONS, ALPHA, COOKIE, GOOD, PW_ALICE, PW_BOB, RELEASE, SHA, SettingsCase)
from test_appsite import dev


class AccessTest(SettingsCase):
    def test_a_signed_out_request_goes_to_the_sign_in_and_nothing_is_read(self):
        response = self.client.get("/settings", ALPHA)
        self.assertEqual((response.status, response.header("Location")), (303, "/signin"))
        self.assertEqual(self.calls(), ([], [], [], []))

    def test_a_signed_in_user_who_is_not_a_presser_gets_one_sentence_and_nothing_is_read_or_written(self):
        self.sign_in("bob", PW_BOB)
        before = self.files()
        page = self.client.get("/settings", ALPHA)
        self.assertEqual(page.status, 403)
        self.assertIn("You may not use this page.", page.text)
        self.assertNotIn("Board key", page.text)
        for action in ACTIONS:
            response = self.act(action, {"kind": "board_key", "value": GOOD, "username": "bob", "password": "x" * 20, "confirm": "x" * 20})
            self.assertEqual(response.status, 403, action)
            self.assertNotIn(GOOD, response.text)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.calls(), ([], [], [], []))
        self.assertEqual(self.store().load_changes(10), [])

    def test_the_release_host_has_no_settings(self):
        self.sign_in()
        self.assertEqual(self.client.get("/settings", RELEASE).status, 404)

    def test_every_change_needs_the_form_token_and_this_origin(self):
        self.sign_in()
        before = self.files()
        form = {"kind": "board_key", "value": GOOD}
        for action in ACTIONS:
            no_token = self.client.post("/settings/" + action, ALPHA, form)
            self.assertEqual(no_token.status, 403, action)
            wrong = self.client.post("/settings/" + action, ALPHA, dict(form, csrf_token="nope"))
            self.assertEqual(wrong.status, 403, action)
            elsewhere = self.client.post("/settings/" + action, ALPHA, dict(form, csrf_token=self.csrf()),
                                         origin="https://evil.example.test")
            self.assertEqual(elsewhere.status, 403, action)
            none = self.client.post("/settings/" + action, ALPHA, dict(form, csrf_token=self.csrf()), origin=None)
            self.assertEqual(none.status, 403, action)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.calls(), ([], [], [], []))

    def test_a_signed_out_post_is_refused(self):
        self.sign_in()
        token = self.csrf()
        self.client.jars[ALPHA].pop(COOKIE)
        self.assertEqual(self.client.post("/settings/secret", ALPHA, {"kind": "app_token", "value": GOOD, "csrf_token": token}).status, 403)
        self.assertEqual(self.files()[1]["app_token"], helpers.SECRET_VALUES["app_token"])

    def test_settings_is_in_the_navigation_of_pressers_only(self):
        self.sign_in()
        self.assertIn('href="/settings"', self.client.get("/", ALPHA).text)
        # In the framed view the entry opens in the whole tab: the settings are never framed, so a link that loaded them in the frame would show nothing.
        self.assertIn('<a href="/settings" target="_top" rel="noopener">Settings</a>', self.client.get("/?frame=1", ALPHA).text)
        self.sign_in("bob", PW_BOB)
        self.assertNotIn("/settings", self.client.get("/", ALPHA).text)


class FramingTest(SettingsCase):
    def test_the_page_and_every_change_are_not_framable_but_the_framed_form_only_links_to_it(self):
        self.sign_in()
        page = self.client.get("/settings", ALPHA)
        self.assertIn("frame-ancestors 'none'", page.header("Content-Security-Policy"))
        self.assertNotIn("dev.alpha.example.test", page.header("Content-Security-Policy"))
        posted = self.act("secret", {"kind": "app_token", "value": GOOD})
        self.assertIn("frame-ancestors 'none'", posted.header("Content-Security-Policy"))
        refused = self.client.post("/settings/secret", ALPHA, {"kind": "app_token", "value": GOOD})
        self.assertIn("frame-ancestors 'none'", refused.header("Content-Security-Policy"))
        framed = self.client.get("/settings?frame=1", ALPHA)
        self.assertEqual(framed.status, 200)
        self.assertIn("frame-ancestors 'none'", framed.header("Content-Security-Policy"))
        self.assertNotIn("dev.alpha.example.test", framed.header("Content-Security-Policy"))
        self.assertIn('href="https://qa.alpha.example.test/settings"', framed.text)
        self.assertIn('target="_top"', framed.text)
        for absent in ("<form", "Board key", "Set or not", "password", "csrf_token"):
            self.assertNotIn(absent, framed.text)
        self.assertNotIn("<input", framed.text)


class PageTest(SettingsCase):
    def test_each_secret_shows_set_or_not_set_when_it_last_changed_and_who_changed_it(self):
        self.sign_in()
        text = self.client.get("/settings", ALPHA).text
        for label in ("Board key", "Git token (read only)", "App token", "Project token", "Webhook secret"):
            self.assertIn(label, text)
        self.assertIn("Set. Not changed on this page yet.", text)
        self.clock.forward(3600)
        self.act("secret", {"kind": "app_token", "value": GOOD})
        text = self.client.get("/settings", ALPHA).text
        self.assertIn("Changed 2027-01-15 09:00 UTC by alice", text)
        self.assertEqual(text.count("Not set."), 2)         # the release token and the chat key: this project has neither
        self.assertIn("Release token", text)

    def test_a_secret_that_is_not_set_says_so(self):
        reg, sec = self.registry.read_files("alpha")
        sec["webhook_secrets"] = {}
        self.registry.commit("alpha", None, sec)
        self.sign_in()
        self.assertIn("No webhook secret is set.", self.client.get("/settings", ALPHA).text)

    def test_the_host_name_the_company_and_the_dev_origins_are_shown_and_have_no_field(self):
        self.sign_in()
        text = self.client.get("/settings", ALPHA).text
        for shown in (ALPHA, ALPHA + "/release", "acme", "https://dev.alpha.example.test"):
            self.assertIn(shown, text)
        for name in ("qa_host", "release_host", "company", "dev_origins"):
            self.assertNotIn('name="%s"' % name, text)
        self.assertNotIn("release_host", text)
        self.assertNotIn("release.alpha", text)

    def test_a_user_who_is_a_presser_with_no_password_is_noted(self):
        self.sign_in()
        self.act("presser", {"username": "dana"})
        self.assertIn("dana can press but has no password, so cannot sign in.", self.client.get("/settings", ALPHA).text)


class SecretTriesTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_a_board_key_that_reports_the_company_is_kept_after_being_tried_and_used_at_once(self):
        response = self.act("secret", {"kind": "board_key", "value": GOOD})
        self.assertEqual(response.status, 200)
        self.assertEqual(self.files()[1]["board_key"], GOOD)
        kind, tried = self.fake.built[-1]
        self.assertEqual((kind, tried.secrets.board_key), ("board", GOOD))
        self.assertEqual(self.registry.by_host(ALPHA).secrets.board_key, GOOD)
        self.client.get("/", ALPHA)
        self.assertEqual(self.fake.built[-1][1].secrets.board_key, GOOD, "the next request builds the board with it")

    def test_a_board_key_for_another_company_two_companies_or_an_instance_admin_is_refused_and_the_old_key_stays(self):
        for identity, word in ((Identity(("other",), False), "does not reach"), (Identity(("acme", "other"), False), "more than one"),
                               (Identity(("acme",), True), "instance admin")):
            self.fake.board("alpha").identity = Answer(value=identity)
            before = self.files()
            response = self.act("secret", {"kind": "board_key", "value": GOOD})
            self.assertEqual(response.status, 400)
            self.assertIn(word, response.text)
            self.assertIn("Nothing was changed.", response.text)
            self.assertNotIn(GOOD, response.text)
            self.assertEqual(self.files(), before)
            self.assertEqual(self.registry.by_host(ALPHA).secrets.board_key, helpers.SECRET_VALUES["board_key"])

    def test_a_board_that_does_not_answer_refuses_the_key_with_its_sentence(self):
        self.fake.board("alpha").identity = Answer(problem="refused (HTTP 401)", status=401)
        response = self.act("secret", {"kind": "board_key", "value": GOOD})
        self.assertEqual(response.status, 400)
        self.assertIn("answered, but refused the key", response.text)
        self.assertEqual(self.files()[1]["board_key"], helpers.SECRET_VALUES["board_key"])

    def test_a_git_token_is_kept_only_if_it_reads_its_repo(self):
        self.git.reads["app"] = Answer(problem="reading the project of app: the git host refused the token (HTTP 401)", status=401)
        response = self.act("secret", {"kind": "repo_token", "subject": "app", "value": GOOD})
        self.assertEqual(response.status, 400)
        self.assertIn("answered, but the token cannot read", response.text)
        self.assertEqual(self.files()[1]["repo_tokens"], {"app": helpers.SECRET_VALUES["repo_token"]})
        self.git.reads["app"] = Answer(value=True)
        self.assertEqual(self.act("secret", {"kind": "repo_token", "subject": "app", "value": GOOD}).status, 200)
        self.assertEqual(self.files()[1]["repo_tokens"], {"app": GOOD})
        self.assertEqual(self.fake.built[-1][1].secrets.repo_tokens["app"], GOOD)

    def test_a_status_address_is_kept_only_if_it_answers_in_the_status_shape_for_that_app_and_environment(self):
        new = "https://dev.alpha.example.test/other/status"
        form = {"name": "app", "git_project": "acme/app", "board_project": "App", "dev_status_url": new,
                "prod_status_url": "https://alpha.example.test/qa/status"}
        for answer in (Answer(problem="the dev status of app did not answer in time"),
                       self.status_of(app="other"), self.status_of(environment="production")):
            self.site.statuses[("app", "dev")] = answer
            before = self.files()
            response = self.act("app/edit", form)
            self.assertEqual(response.status, 400)
            self.assertIn("Nothing was changed.", response.text)
            self.assertEqual(self.files(), before)
        self.site.statuses[("app", "dev")] = self.status_of()
        self.assertEqual(self.act("app/edit", form).status, 200)
        self.assertEqual(self.files()[0]["repos"][0]["dev_status_url"], new)
        kind, tried = self.fake.built[-1]
        self.assertEqual((kind, tried.registration.repos[0].dev_status_url, tried.secrets.app_token),
                         ("appsite", new, helpers.SECRET_VALUES["app_token"]))

    def status_of(self, **changes):
        from qa.appsite import Status
        fields = dict(app="app", environment="dev", commit=SHA, committed_at="2026-12-02T21:14:00Z", deployed_at="2026-12-03T06:40:00Z")
        fields.update(changes)
        return Answer(value=Status(**fields))

    def test_an_address_that_is_not_changed_is_not_asked_and_an_empty_one_is_allowed(self):
        form = {"name": "app", "git_project": "acme/app", "board_project": "Renamed",
                "dev_status_url": "https://dev.alpha.example.test/qa/status", "prod_status_url": ""}
        self.assertEqual(self.act("app/edit", form).status, 200)
        self.assertEqual(self.site.calls, [])
        self.assertNotIn("prod_status_url", self.files()[0]["repos"][0])

    def test_an_app_and_its_token_are_added_in_one_step_and_the_token_is_tried_for_that_repo(self):
        self.git.reads["site"] = Answer(value=True)
        response = self.act("app", self.good_app())
        self.assertEqual(response.status, 200)
        reg, sec = self.files()
        self.assertEqual([r["name"] for r in reg["repos"]], ["app", "site"])
        self.assertEqual(sec["repo_tokens"]["site"], GOOD)
        self.assertEqual(self.git.read_calls, ["site"])
        refused = self.act("app", self.good_app(name="other", git_token=""))
        self.assertEqual(refused.status, 400)
        self.assertEqual([r["name"] for r in self.files()[0]["repos"]], ["app", "site"])
        self.assertEqual(self.act("app/remove", {"name": "site"}).status, 200)
        reg, sec = self.files()
        self.assertEqual(([r["name"] for r in reg["repos"]], list(sec["repo_tokens"])), (["app"], ["app"]))

    def test_an_app_whose_token_cannot_read_it_is_not_added(self):
        before = self.files()
        self.assertEqual(self.act("app", self.good_app()).status, 400)       # the fake has no read for "site"
        self.assertEqual(self.files(), before)

    def test_app_tokens_and_webhook_secrets_are_kept_when_well_formed(self):
        self.assertEqual(self.act("secret", {"kind": "app_token", "value": GOOD}).status, 200)
        self.assertEqual(self.act("secret", {"kind": "webhook_secret", "subject": "deploy", "value": GOOD + "2"}).status, 200)
        self.assertEqual(self.files()[1]["webhook_secrets"]["deploy"], GOOD + "2")
        self.assertEqual(self.act("secret", {"kind": "app_token", "value": "has a space"}).status, 400)
        self.assertEqual(self.act("webhook-secret/remove", {"subject": "deploy"}).status, 200)
        self.assertNotIn("deploy", self.files()[1]["webhook_secrets"])
        self.assertEqual(self.calls()[1:3], ([], []))


class ProjectTokenTest(SettingsCase):
    def post_status(self, token):
        return self.client.request("POST", "/api/status", ALPHA, headers={"Authorization": "Bearer " + token}, origin=None,
                                   raw=json.dumps(dev()).encode())

    def test_the_new_token_is_shown_once_works_at_once_and_the_old_one_stops(self):
        old = helpers.SECRET_VALUES["harness_token"]
        self.assertEqual(self.post_status(old).status, 200)
        self.sign_in()
        response = self.act("token", {})
        self.assertEqual((response.status, response.header("Location")), (200, None))
        new = re.search(r'<code id="new-token">([^<]+)</code>', response.text).group(1)
        self.assertNotEqual(new, old)
        self.assertEqual(self.files()[1]["harness_token"], new)
        self.assertEqual(self.post_status(old).status, 401)
        self.assertEqual(self.post_status(new).status, 200)
        for later in (self.client.get("/settings", ALPHA), self.client.get("/", ALPHA)):
            self.assertNotIn(new, later.text)
        record = " ".join(row.what for row in self.store().load_changes(10))
        self.assertNotIn(new, record)
        self.assertIn("project token", record)


class FactsTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_a_fact_the_loader_refuses_is_refused_with_its_sentence_and_the_file_is_unchanged(self):
        before = self.files()
        for action, form, field in (("board", {"base_url": "http://board.example.test", "ticket_prefix": "ACM", "planning_project": "P"}, "base_url"),
                                    ("git-api", {"git_api_url": "nope"}, "git_api_url"),
                                    ("links", {"label_0": "X", "url_0": "https://evil.example.test/"}, "dev_origins"),
                                    ("releases", {"name_0": "Web", "repo_0": "app", "tag_form_0": "v"}, "tag_form"),
                                    ("look", {"look": "[1]"}, "object"),
                                    ("harness-webhook", {"harness_webhook": "http://hook.example.test"}, "harness_webhook")):
            response = self.act(action, form)
            self.assertEqual(response.status, 400, action)
            self.assertIn(field, response.text, action)
        self.assertEqual(self.files(), before)

    def test_facts_are_edited_in_place_the_file_loads_and_the_next_request_sees_them(self):
        self.assertEqual(self.act("links", {"label_0": "Harness", "url_0": "https://dev.alpha.example.test/qa"}).status, 200)
        self.assertEqual(self.act("releases", {"name_0": "Web", "repo_0": "app", "tag_form_0": "v{version}", "recipe_0": "tag",
                                               "unsettled_0_dev_behind_main": "1", "flags_0": "1"}).status, 200)
        self.assertEqual(self.act("look", {"look": '{"accent": "#336699"}'}).status, 200)
        self.assertEqual(self.act("board", {"base_url": "https://board2.example.test", "ticket_prefix": "ACM",
                                            "planning_project": "Plan", "board_key": GOOD}).status, 200)
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": "https://hook.example.test/run"}).status, 200)
        self.assertEqual(self.act("git-api", {"git_api_url": "https://git2.example.test/api/v4", "token_app": GOOD}).status, 200)
        fresh = Registry.load(self.projects, self.secrets, self.data, min_n=helpers.TEST_MIN_N).by_host(ALPHA).registration
        self.assertEqual((fresh.links[0].label, fresh.releases, fresh.look, fresh.board.base_url, fresh.board.company),
                         ("Harness", [{"name": "Web", "repo": "app", "tag_form": "v{version}", "recipe": "tag", "unsettled": ["dev_behind_main"], "flags": True}], {"accent": "#336699"}, "https://board2.example.test", "acme"))
        self.assertEqual(fresh.harness_webhook, "https://hook.example.test/run")
        self.assertIn('href="https://dev.alpha.example.test/qa"', self.client.get("/", ALPHA).text)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.secrets, "alpha.json")).st_mode), 0o600)

    def test_the_forms_carry_what_is_kept_so_a_change_to_one_field_is_one_edit(self):
        text = self.client.get("/settings", ALPHA).text
        for kept in ("https://board.example.test", "acme/app", "https://git.example.test/api/v4", "App", "Planning"):
            self.assertIn(kept, text)


class UsersTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.other = helpers.Client(self.app)

    def bob_in(self):
        self.other.jars.clear()
        page = self.other.get("/signin", ALPHA)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.other.post("/signin", ALPHA, {"username": "bob", "password": PW_BOB, "csrf_token": token})

    def sessions_of(self, name):
        with sqlite3.connect(self.store().path) as conn:
            return conn.execute("select count(*) from sessions where username = ?", (name,)).fetchone()[0]

    def test_a_user_is_added_and_signs_in_with_the_password(self):
        self.assertEqual(self.act("user", {"username": "dana", "password": "dana long password!", "confirm": "dana long password!", "presser": "1"}).status, 200)
        self.assertEqual(self.files()[0]["pressers"], ["alice", "dana"])
        self.assertIn("dana", self.files()[1]["users"])
        self.sign_in("dana", "dana long password!")
        self.assertEqual(self.client.get("/settings", ALPHA).status, 200)
        self.assertEqual(self.act("user", {"username": "dana", "password": "short", "confirm": "short"}).status, 400)

    def test_removing_a_user_ends_that_users_sessions_at_once(self):
        self.bob_in()
        self.assertEqual(self.sessions_of("bob"), 1)
        self.assertEqual(self.other.get("/", ALPHA).status, 200)
        self.assertEqual(self.act("user/remove", {"username": "bob"}).status, 200)
        self.assertEqual(self.sessions_of("bob"), 0)
        self.assertEqual(self.other.get("/", ALPHA).status, 303)
        self.assertNotIn("bob", self.files()[1]["users"])

    def test_setting_a_password_ends_that_users_sessions_and_the_new_password_works(self):
        self.bob_in()
        self.assertEqual(self.act("password", {"username": "bob", "password": "bob has another password", "confirm": "bob has another password"}).status, 200)
        self.assertEqual(self.sessions_of("bob"), 0)
        self.assertEqual(self.other.get("/", ALPHA).status, 303)
        self.assertEqual(self.bob_in().status, 401)
        self.other.jars.clear()
        page = self.other.get("/signin", ALPHA)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        ok = self.other.post("/signin", ALPHA, {"username": "bob", "password": "bob has another password", "csrf_token": token})
        self.assertEqual(ok.status, 303)

    def test_changing_your_own_password_signs_you_out_and_clears_the_cookie(self):
        response = self.act("password", {"username": "alice", "password": "alice has another password", "confirm": "alice has another password"})
        self.assertEqual((response.status, response.header("Location")), (303, "/signin"))
        self.assertIn(COOKIE + "=;", response.header("Set-Cookie"))
        self.assertEqual(self.client.get("/settings", ALPHA).status, 303)
        self.assertEqual(self.sessions_of("alice"), 0)

    def test_the_last_presser_cannot_remove_themself_and_the_file_is_unchanged(self):
        before = self.files()
        for action, form in (("presser/remove", {"username": "alice"}), ("user/remove", {"username": "alice"})):
            response = self.act(action, form)
            self.assertEqual(response.status, 400, action)
            self.assertIn("last presser", response.text)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.client.get("/settings", ALPHA).status, 200)

    def test_no_change_leaves_the_project_without_a_presser_who_can_sign_in(self):
        self.act("presser", {"username": "carol"})                  # carol has no password
        self.assertEqual(self.act("presser/remove", {"username": "alice"}).status, 400)
        self.act("user", {"username": "dana", "password": "dana long password!", "confirm": "dana long password!", "presser": "1"})
        self.assertEqual(self.act("presser/remove", {"username": "alice"}).status, 200)     # dana can sign in
        self.assertEqual(self.client.get("/settings", ALPHA).status, 403)                   # and alice may not press now


class RecordTest(SettingsCase):
    def test_every_change_is_recorded_by_name_and_the_page_shows_the_record_newest_first(self):
        self.sign_in()
        self.act("secret", {"kind": "app_token", "value": GOOD})
        self.clock.forward(60)
        self.act("presser", {"username": "carol"})
        self.act("links", {"label_0": "Harness", "url_0": "https://dev.alpha.example.test/qa"})
        rows = self.store().load_changes(10)
        self.assertEqual([(r.username, r.what) for r in rows], [("alice", "links"), ("alice", "presser added: carol"), ("alice", "app token")])
        text = self.client.get("/settings", ALPHA).text
        record = text.split("The record")[1]
        self.assertLess(record.index("links"), record.index("presser added: carol"))
        self.assertLess(record.index("presser added: carol"), record.index("app token</td>"))
        self.assertNotIn(GOOD, text)
        self.assertNotIn("Harness", record)

    def test_a_refused_change_is_not_recorded(self):
        self.sign_in()
        self.act("links", {"label_0": "X", "url_0": "https://evil.example.test/"})
        self.assertEqual(self.store().load_changes(10), [])

    def test_the_record_shown_is_bounded(self):
        self.sign_in()
        for n in range(60):
            self.store().record_change(self.clock(), "alice", "note %d" % n)
        text = self.client.get("/settings", ALPHA).text
        self.assertIn("note 59", text)
        self.assertNotIn("note 5<", text)
        self.assertEqual(len(re.findall(r"<td>note ", text)), 50)


if __name__ == "__main__":
    unittest.main()
