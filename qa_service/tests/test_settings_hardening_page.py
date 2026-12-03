import json
import os
import re
import sqlite3
from unittest import mock

import helpers
from qa import signin
from qa.answer import Answer
from qa.handlers import settings as handler
from qa.store import Store
from settings_case import ALPHA, GOOD, SHA, SettingsCase
from test_registry_hardening import nested

STORED_APP = helpers.SECRET_VALUES["app_token"]
STORED_BOARD = helpers.SECRET_VALUES["board_key"]
STORED_GIT = helpers.SECRET_VALUES["repo_token"]
BOARD = {"base_url": "https://board.example.test", "ticket_prefix": "ACM", "planning_project": "Planning"}
APP = {"name": "app", "git_project": "acme/app", "board_project": "App",
       "dev_status_url": "https://dev.alpha.example.test/qa/status", "prod_status_url": "https://alpha.example.test/qa/status"}


class Case(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def status_of(self, **changes):
        from qa.appsite import Status
        fields = dict(app="app", environment="dev", commit=SHA, committed_at="2026-12-02T21:14:00Z", deployed_at="2026-12-03T06:40:00Z")
        fields.update(changes)
        return Answer(value=Status(**fields))

    def nothing_sent(self, before):
        self.assertEqual(self.fake.built, [])
        self.assertEqual(self.calls(), ([], [], [], []))
        self.assertEqual(self.files(), before)


class SecretsFollowTheirAddressesTest(Case):
    def test_a_new_board_host_without_the_key_sends_nothing_and_with_it_tries_the_typed_key_at_the_new_address(self):
        before = self.files()
        response = self.act("board", dict(BOARD, base_url="https://board2.example.test"))
        self.assertEqual(response.status, 400)
        self.assertIn("typed again", response.text)
        self.nothing_sent(before)
        self.assertEqual(self.act("board", dict(BOARD, base_url="https://board2.example.test", board_key=GOOD)).status, 200)
        kinds = [(k, p.registration.board.base_url, p.secrets.board_key) for k, p in self.fake.built]
        self.assertEqual(kinds, [("board", "https://board2.example.test", GOOD)])
        self.assertEqual(self.files()[1]["board_key"], GOOD)
        self.assertEqual(self.files()[0]["board"]["base_url"], "https://board2.example.test")

    def test_a_board_key_refused_at_the_new_address_leaves_the_old_address_and_key(self):
        from qa.board import Identity
        self.fake.board("alpha").identity = Answer(value=Identity(("other",), False))
        before = self.files()
        self.assertEqual(self.act("board", dict(BOARD, base_url="https://board2.example.test", board_key=GOOD)).status, 400)
        self.assertEqual(self.files(), before)

    def test_a_new_git_host_needs_a_token_for_every_repo_each_tried_at_the_new_address(self):
        before = self.files()
        new = {"git_api_url": "https://git2.example.test/api/v4"}
        response = self.act("git-api", new)
        self.assertEqual(response.status, 400)
        self.assertIn("typed again", response.text)
        self.nothing_sent(before)
        self.assertEqual(self.act("git-api", dict(new, token_app=GOOD)).status, 200)
        (kind, project), = self.fake.built
        self.assertEqual((kind, project.registration.git_api_url, project.secrets.repo_tokens), ("githost", new["git_api_url"], {"app": GOOD}))
        self.assertEqual(self.files()[1]["repo_tokens"], {"app": GOOD})

    def test_a_status_address_on_a_new_host_needs_the_app_token_typed_and_the_stored_one_is_never_sent_there(self):
        before = self.files()
        form = dict(APP, dev_status_url="https://elsewhere.example.test/status")
        response = self.act("app/edit", form)
        self.assertEqual(response.status, 400)
        self.assertIn("typed again", response.text)
        self.nothing_sent(before)
        self.assertEqual(self.act("app/edit", dict(form, app_token=GOOD)).status, 200)
        sent = [(p.registration.repos[0].dev_status_url, p.secrets.app_token) for k, p in self.fake.built if k == "appsite"]
        self.assertEqual(sent, [("https://elsewhere.example.test/status", GOOD)])
        self.assertTrue(all(p.secrets.app_token != STORED_APP for _, p in self.fake.built))
        self.assertEqual(self.files()[1]["app_token"], GOOD)

    def test_a_refused_address_does_not_replace_the_app_token_with_the_typed_one(self):
        self.site.statuses[("app", "dev")] = Answer(problem="nope", status=503)
        self.assertEqual(self.act("app/edit", dict(APP, dev_status_url="https://elsewhere.example.test/status", app_token=GOOD)).status, 400)
        self.assertEqual(self.files()[1]["app_token"], STORED_APP)

    def test_a_new_app_on_a_new_host_needs_the_app_token_too(self):
        self.git.reads["site"] = Answer(value=True)
        form = self.good_app(dev_status_url="https://site.example.test/status")
        before = self.files()
        self.assertEqual(self.act("app", form).status, 400)
        self.nothing_sent(before)

    def test_the_page_says_beside_the_fields_that_a_new_host_needs_the_secret_typed_again(self):
        text = self.client.get("/settings", ALPHA).text
        self.assertGreaterEqual(text.count("typed again"), 4)


class InternalAddressesTest(Case):
    def test_an_internal_address_is_refused_with_one_sentence_and_nothing_is_asked(self):
        before = self.files()
        for action, form in (("app/edit", dict(APP, dev_status_url="https://127.0.0.1:9200/status", app_token=GOOD)),
                             ("board", dict(BOARD, base_url="https://localhost/", board_key=GOOD)),
                             ("git-api", {"git_api_url": "https://[::1]/api", "token_app": GOOD}),
                             ("harness-webhook", {"harness_webhook": "https://hook/run"})):
            response = self.act(action, form)
            self.assertEqual(response.status, 400, action)
            self.assertIn("not an IP address, localhost or a single-word name", response.text, action)
        self.nothing_sent(before)


class HiddenHostTest(Case):
    def test_a_host_with_an_escape_is_refused_on_every_address_the_page_keeps_and_nothing_is_sent(self):
        before = self.files()
        for host in ("127.0.0%2e1", "169.254.169%2e254", "10.0.0%2e5", "127.0.0%2E1", "127.0.0%252e1", "a\\.example.test"):
            for action, form in (("app/edit", dict(APP, dev_status_url="https://%s/status" % host, app_token=GOOD)),
                                 ("board", dict(BOARD, base_url="https://%s" % host, board_key=GOOD)),
                                 ("git-api", {"git_api_url": "https://%s/api" % host, "token_app": GOOD}),
                                 ("harness-webhook", {"harness_webhook": "https://%s/run" % host})):
                response = self.act(action, form)
                self.assertEqual(response.status, 400, (host, action))
                self.assertIn("not an IP address, localhost or a single-word name", response.text)
        self.assertEqual(self.act("board", dict(BOARD, base_url="https://board.example.test:0", board_key=GOOD)).status, 400)
        self.nothing_sent(before)


class StatusSentencesTest(Case):
    def test_a_status_address_is_refused_in_two_sentences_with_no_code_or_timing(self):
        form = dict(APP, dev_status_url="https://dev.alpha.example.test/other")
        for answer, expected in ((Answer(problem="the dev status of app answered HTTP 503", status=503), "it did not answer"),
                                 (Answer(problem="the dev status of app did not answer in time"), "it did not answer"),
                                 (Answer(problem="the dev status of app: its answer was not JSON", status=200), "it answered, but not in the status shape"),
                                 (self.status_of(app="other"), "it answered, but not in the status shape")):
            self.site.statuses[("app", "dev")] = answer
            text = self.act("app/edit", form).text
            self.assertIn("The dev status address of app was not kept: %s." % expected, text)
            said = re.search(r'role="alert">([^<]*)<', text).group(1)
            for leak in ("503", "in time", "JSON", "HTTP"):
                self.assertNotIn(leak, said)


class DepthTest(Case):
    def test_a_look_at_the_deepest_depth_is_accepted_and_the_next_change_still_works(self):
        self.assertEqual(self.act("look", {"look": json.dumps({"a": nested(6)})}).status, 200)
        self.assertEqual(self.act("token", {}).status, 200)
        self.assertEqual(self.act("presser", {"username": "carol"}).status, 200)
        self.assertEqual(self.act("look", {"look": ""}).status, 200)

    def test_too_deep_or_not_plain_json_is_a_sentence(self):
        before = self.files()
        for action, form in (("look", {"look": json.dumps({"a": nested(8)})}), ("releases", {"releases": json.dumps([{"a": nested(30)}])}),
                             ("look", {"look": "[" * 3000}), ("look", {"look": '{"a": NaN}'})):
            self.assertEqual(self.act(action, form).status, 400)
        self.assertEqual(self.files(), before)

    def test_a_file_edited_to_hold_a_value_too_deep_is_a_sentence_and_not_a_server_error(self):
        path = os.path.join(self.projects, "alpha.json")
        reg = self.files()[0]
        with open(path, "w") as handle:
            handle.write(json.dumps(reg)[:-1] + ', "look": {"a": ' + "[" * 700 + "]" * 700 + "}}")
        for action, form in (("token", {}), ("look", {"look": ""}), ("secret", {"kind": "app_token", "value": GOOD})):
            response = self.act(action, form)
            self.assertEqual(response.status, 400, action)
            self.assertIn("8 levels", response.text)


class RetryTest(Case):
    def interleave(self, mutate_before):
        """Another change lands between this change's first and second decision (and again, as asked)."""
        real, calls = handler._base, []

        def base(request):
            calls.append(1)
            if len(calls) in mutate_before:
                reg, _ = self.registry.read_files("alpha")
                reg["repos"][0]["dev_status_url"] = mutate_before[len(calls)]
                self.registry.commit("alpha", reg, None)
            return real(request)

        return mock.patch.object(handler, "_base", base), calls

    def test_an_edit_whose_tries_changed_under_it_is_started_again_and_the_new_address_is_asked(self):
        patch, calls = self.interleave({2: "https://dev.alpha.example.test/moved"})
        with patch:
            response = self.act("app/edit", dict(APP, board_project="Renamed"))   # its address is the one stored when it began
        self.assertEqual(response.status, 200)
        self.assertEqual(self.site.calls, [("app", "dev")])
        self.assertEqual(self.files()[0]["repos"][0]["dev_status_url"], APP["dev_status_url"])
        self.assertEqual(len(calls), 4)

    def test_a_second_difference_is_refused_with_a_sentence_and_changes_nothing_more(self):
        patch, calls = self.interleave({2: "https://dev.alpha.example.test/moved", 4: APP["dev_status_url"]})
        with patch:
            response = self.act("app/edit", dict(APP, board_project="Renamed"))
        self.assertEqual(response.status, 400)
        self.assertIn("Send it again", response.text)
        self.assertEqual(self.files()[0]["repos"][0]["board_project"], "App")


class AppRemovalTest(Case):
    def test_removing_an_app_forgets_its_kept_status_and_commit_count(self):
        self.git.reads["site"] = Answer(value=True)
        self.act("app", self.good_app())
        self.store().keep_posted("site", "dev", 1.0, "{}")
        self.store().keep_ahead("site", "a" * 40, "b" * 40, 1.0, 3, False, "")
        self.store().keep_posted("app", "dev", 1.0, "{}")
        self.assertEqual(self.act("app/remove", {"name": "site"}).status, 200)
        self.assertEqual({k[0] for k in self.store().load_statuses()}, {"app"})
        self.assertEqual(self.store().load_aheads(), {})


class OutcomeTest(Case):
    def test_a_store_that_cannot_be_written_stops_the_change_before_any_file_is_replaced(self):
        before = self.files()
        with mock.patch.object(Store, "check_writable", side_effect=sqlite3.OperationalError("disk I/O error")):
            response = self.act("secret", {"kind": "app_token", "value": GOOD})
        self.assertEqual(response.status, 500)
        self.assertIn("Nothing was changed", response.text)
        self.assertEqual(self.files(), before)

    def test_a_record_that_fails_after_the_files_were_replaced_says_the_change_was_made(self):
        with mock.patch.object(Store, "record_change", side_effect=sqlite3.OperationalError("disk I/O error")):
            response = self.act("secret", {"kind": "app_token", "value": GOOD})
        self.assertEqual(self.files()[1]["app_token"], GOOD)
        self.assertEqual(response.status, 200)
        self.assertIn("The change was made", response.text)
        self.assertIn("record", response.text)
        self.assertNotIn("Nothing was changed", response.text)
        self.assertNotIn(GOOD, response.text)

    def test_a_session_deletion_that_fails_says_so_and_the_user_still_cannot_use_the_old_password(self):
        with mock.patch.object(Store, "delete_sessions_for", side_effect=sqlite3.OperationalError("disk I/O error")):
            response = self.act("user/remove", {"username": "bob"})
        self.assertNotIn("bob", self.files()[1]["users"])
        self.assertIn("The change was made", response.text)
        self.assertIn("sessions", response.text)

    def test_a_second_file_that_could_not_be_replaced_says_which_state_the_files_are_in(self):
        real, calls = os.replace, []

        def replace(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(a, b)

        self.git.reads["site"] = Answer(value=True)
        with mock.patch("os.replace", replace):
            response = self.act("app", self.good_app())
        self.assertEqual(response.status, 500)
        self.assertIn("was replaced but", response.text)
        self.assertNotIn("Nothing was changed", response.text)


class FormTest(Case):
    def test_a_refused_form_is_drawn_again_with_what_was_typed_except_secrets_and_passwords(self):
        response = self.act("links", {"label_0": "Typed label", "url_0": "https://evil.example.test/"})
        self.assertIn('value="Typed label"', response.text)
        self.assertIn('value="https://evil.example.test/"', response.text)
        response = self.act("user", {"username": "dana", "password": "dana long password!", "confirm": "another long one!!"})
        self.assertEqual(response.status, 400)
        self.assertIn('value="dana"', response.text)
        self.assertNotIn("dana long password!", response.text)
        self.assertNotIn("another long one!!", response.text)
        response = self.act("app", self.good_app(git_project="", git_token=GOOD))
        self.assertIn('value="site"', response.text)
        self.assertNotIn(GOOD, response.text)

    def test_the_password_length_in_the_forms_is_the_signin_constant_and_every_password_is_typed_twice(self):
        text = self.client.get("/settings", ALPHA).text
        self.assertEqual(text.count('minlength="%d"' % signin.MIN_PASSWORD_LENGTH), text.count('autocomplete="new-password" minlength'))
        self.assertGreaterEqual(text.count('name="confirm"'), 3)

    def test_no_item_id_is_in_a_heading_of_the_readme(self):
        readme = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")
        with open(readme) as handle:
            headings = [line for line in handle if line.startswith("###") and "settings" in line.lower()]
        self.assertTrue(headings)
        self.assertFalse(any(re.search(r"\(W-[A-Z]\d\)", h) for h in headings))
