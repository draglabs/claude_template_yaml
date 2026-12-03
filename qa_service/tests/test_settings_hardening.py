"""The retry cycle's rules, decided without a file or a request."""
import unittest

import helpers
from qa import settings_rules as rules
from test_registry_hardening import nested
from test_settings_rules import PW, base, refusal

STORED_APP = helpers.SECRET_VALUES["app_token"]
BOARD_FORM = {"base_url": "https://board.example.test", "ticket_prefix": "ACM", "planning_project": "Planning"}
APP_FORM = {"name": "app", "git_project": "acme/app", "board_project": "App",
            "dev_status_url": "https://dev.alpha.example.test/qa/status", "prod_status_url": "https://alpha.example.test/qa/status"}


class OriginTest(unittest.TestCase):
    def test_an_origin_is_scheme_host_and_port_with_the_default_port_made_plain(self):
        self.assertEqual(rules.origin_of("https://Board.Example.test/a/b"), rules.origin_of("https://board.example.test:443/c"))
        self.assertNotEqual(rules.origin_of("https://board.example.test"), rules.origin_of("https://board.example.test:8443"))
        self.assertNotEqual(rules.origin_of("https://board.example.test"), rules.origin_of("https://board2.example.test"))


class PortZeroTest(unittest.TestCase):
    def test_port_zero_is_not_the_default_port(self):
        self.assertNotEqual(rules.origin_of("https://board.example.test:0"), rules.origin_of("https://board.example.test"))


class BoardKeyFollowsItsAddressTest(unittest.TestCase):
    def test_a_new_host_needs_the_key_typed_again_and_nothing_is_changed_without_it(self):
        said = refusal(self, rules.set_board, base(), dict(BOARD_FORM, base_url="https://board2.example.test"))
        self.assertIn("typed again", said)
        self.assertIn("board key", said)
        self.assertIn("Nothing was sent", said)

    def test_a_new_port_or_scheme_host_counts_as_a_new_origin(self):
        refusal(self, rules.set_board, base(), dict(BOARD_FORM, base_url="https://board.example.test:8443"))

    def test_with_the_key_the_key_and_the_address_are_kept_together_and_the_key_is_tried(self):
        change = rules.set_board(base(), dict(BOARD_FORM, base_url="https://board2.example.test", board_key=" fake-entered-board-key "))
        self.assertEqual(change.registration["board"]["base_url"], "https://board2.example.test")
        self.assertEqual(change.secrets["board_key"], "fake-entered-board-key")
        self.assertEqual(change.tries, (rules.Try("board"),))
        self.assertEqual(change.records, (("board: base address", None), ("board key", "board key")))

    def test_a_change_of_path_on_the_same_origin_needs_no_key(self):
        change = rules.set_board(base(), dict(BOARD_FORM, base_url="https://board.example.test/api"))
        self.assertEqual((change.secrets, change.tries), (None, ()))


class GitTokensFollowTheirAddressTest(unittest.TestCase):
    def two(self):
        return base(repos=[{"name": "app", "git_project": "acme/app", "board_project": "App"},
                           {"name": "site", "git_project": "acme/site", "board_project": "Site"}])

    def test_a_new_host_needs_a_token_for_every_repo(self):
        form = {"git_api_url": "https://git2.example.test/api/v4"}
        for given in ({}, {"token_app": "fake-token-app-2"}):
            said = refusal(self, rules.set_git_api_url, self.two(), dict(form, **given))
            self.assertIn("typed again", said)
        change = rules.set_git_api_url(self.two(), dict(form, token_app="fake-token-app-2", token_site="fake-token-site-2"))
        self.assertEqual(change.secrets["repo_tokens"], {"app": "fake-token-app-2", "site": "fake-token-site-2"})
        self.assertEqual(change.tries, (rules.Try("git", "app"), rules.Try("git", "site")))
        self.assertEqual(change.records, (("git host address", None), ("git token of app", "git token of app"),
                                          ("git token of site", "git token of site")))

    def test_the_same_host_needs_none_and_a_changed_git_project_keeps_the_stored_token(self):
        change = rules.set_git_api_url(self.two(), {"git_api_url": "https://git.example.test/api/v5"})
        self.assertEqual((change.secrets, change.tries), (None, ()))
        change = rules.edit_app(base(), dict(APP_FORM, git_project="acme/other"))
        self.assertIsNone(change.secrets)


class AppTokenFollowsStatusAddressesTest(unittest.TestCase):
    def test_an_address_on_an_origin_the_project_does_not_use_needs_the_token_typed_again(self):
        form = dict(APP_FORM, dev_status_url="https://elsewhere.example.test/status")
        said = refusal(self, rules.edit_app, base(), form)
        self.assertIn("typed again", said)
        self.assertIn("app token", said)
        change = rules.edit_app(base(), dict(form, app_token="fake-entered-app-token"))
        self.assertEqual(change.secrets["app_token"], "fake-entered-app-token")
        self.assertEqual(change.tries, (rules.Try("status", "app", "dev"),))
        self.assertIn(("app token", "app token"), change.records)

    def test_an_address_on_an_origin_already_in_use_by_any_app_or_environment_uses_the_stored_token(self):
        two = base(repos=[{"name": "app", "git_project": "a/a", "board_project": "A", "dev_status_url": "https://dev.alpha.example.test/qa/status"},
                          {"name": "site", "git_project": "a/s", "board_project": "S"}])
        change = rules.edit_app(two, {"name": "site", "git_project": "a/s", "board_project": "S",
                                      "prod_status_url": "https://dev.alpha.example.test/site/status"})
        self.assertIsNone(change.secrets)
        self.assertEqual(change.tries, (rules.Try("status", "site", "production"),))

    def test_a_new_app_with_an_address_on_a_new_host_needs_the_token_too(self):
        form = {"name": "site", "git_project": "acme/site", "board_project": "Site", "git_token": "fake-site-token-1",
                "dev_status_url": "https://site.example.test/status", "prod_status_url": ""}
        self.assertIn("typed again", refusal(self, rules.add_app, base(), form))
        change = rules.add_app(base(), dict(form, app_token="fake-entered-app-token"))
        self.assertEqual(change.secrets["app_token"], "fake-entered-app-token")

    def test_an_invalid_address_is_refused_for_what_it_is_before_a_token_is_asked_for(self):
        said = refusal(self, rules.edit_app, base(), dict(APP_FORM, dev_status_url="http://elsewhere.example.test/s"))
        self.assertIn("dev_status_url", said)
        self.assertNotIn("typed again", said)


class OtherRulesTest(unittest.TestCase):
    def test_a_password_must_be_typed_twice_the_same(self):
        for form in ({"username": "dana", "password": PW}, {"username": "dana", "password": PW, "confirm": PW + "x"}):
            self.assertIn("two passwords", refusal(self, rules.add_user, base(), form))
        self.assertIn("two passwords", refusal(self, rules.set_password, base(), {"username": "alice", "password": PW, "confirm": ""}))

    def test_removing_an_app_says_whose_kept_state_to_forget(self):
        two = base(repos=[{"name": "app", "git_project": "a/a", "board_project": "A"}, {"name": "site", "git_project": "a/s", "board_project": "S"}])
        self.assertEqual(rules.remove_app(two, {"name": "site"}).forgets, ("site",))

    def test_look_and_releases_nested_too_deeply_are_a_sentence_and_the_next_change_still_works(self):
        import json
        deepest = json.dumps({"a": nested(6)})
        change = rules.set_look(base(), {"look": deepest})
        after = rules.Base(change.registration, base().secrets, "alice", helpers.TEST_MIN_N, helpers.FAST["n"], b"0" * 16, "fake-token-x")
        self.assertIsNotNone(rules.make_project_token(after, {}).secrets)
        self.assertIn("8 levels", refusal(self, rules.set_look, base(), {"look": json.dumps({"a": nested(8)})}))
        self.assertIn("8 levels", refusal(self, rules.set_releases, base(), {"releases": json.dumps([{"a": nested(8)}])}))
        self.assertIn("not valid JSON", refusal(self, rules.set_look, base(), {"look": '{"a": NaN}'}))

    def test_a_file_that_already_holds_a_value_too_deep_to_copy_is_refused_with_a_sentence(self):
        b = base()
        b.registration["look"] = nested(700)
        with self.assertRaises(rules.Refused) as caught:
            rules.make_project_token(b, {})
        self.assertIn("8 levels", str(caught.exception))
