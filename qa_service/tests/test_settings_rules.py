"""What a settings change would make of a project's files. Pure: no file, no request, no clock."""
import copy
import unittest

import helpers
from qa import settings_rules as rules
from qa import signin

PW = "a long enough password"


def base(actor="alice", users=("alice",), pressers=("alice",), **reg_changes):
    registration = helpers.registration("alpha", pressers=list(pressers), **reg_changes)
    secrets = helpers.secrets_for(users={name: helpers.hash_for(PW) for name in users})
    if "repos" in reg_changes:
        secrets["repo_tokens"] = {repo["name"]: "fake-token-%s-1" % repo["name"] for repo in reg_changes["repos"]}
    return rules.Base(registration=registration, secrets=secrets, actor=actor, min_n=helpers.TEST_MIN_N,
                      hash_n=helpers.FAST["n"], salt=b"0123456789abcdef", token="fake-generated-token-1")


def refusal(test, fn, b, form):
    before = copy.deepcopy((b.registration, b.secrets))
    with test.assertRaises(rules.Refused) as caught:
        fn(b, form)
    test.assertEqual((b.registration, b.secrets), before, "a refused change does not touch what it was given")
    return str(caught.exception)


class SecretsTest(unittest.TestCase):
    def test_the_kinds_are_one_table_each_with_how_it_is_tried(self):
        self.assertEqual([k.key for k in rules.KINDS], ["board_key", "repo_token", "app_token", "harness_token", "webhook_secret"])
        self.assertEqual({k.key: k.scope for k in rules.KINDS},
                         {"board_key": "project", "repo_token": "repo", "app_token": "project",
                          "harness_token": "project", "webhook_secret": "webhook"})
        for kind in rules.KINDS:
            self.assertTrue(kind.label and kind.tried)

    def test_a_board_key_is_set_marked_tried_and_recorded_by_name(self):
        change = rules.set_secret(base(), {"kind": "board_key", "value": " fake-new-board-key-1\n"})
        self.assertEqual(change.secrets["board_key"], "fake-new-board-key-1")
        self.assertIsNone(change.registration)
        self.assertEqual(change.tries, (rules.Try("board"),))
        self.assertEqual(change.records, (("board key", "board key"),))

    def test_a_git_token_belongs_to_a_registered_repo_and_is_tried_for_it(self):
        change = rules.set_secret(base(), {"kind": "repo_token", "subject": "app", "value": "fake-new-git-token-1"})
        self.assertEqual(change.secrets["repo_tokens"], {"app": "fake-new-git-token-1"})
        self.assertEqual(change.tries, (rules.Try("git", "app"),))
        self.assertEqual(change.records, (("git token of app", "git token of app"),))
        self.assertIn("app", refusal(self, rules.set_secret, base(), {"kind": "repo_token", "subject": "nope", "value": "fake-new-git-token-1"}))

    def test_an_app_token_and_a_webhook_secret_are_kept_when_well_formed_and_tried_against_nothing(self):
        change = rules.set_secret(base(), {"kind": "app_token", "value": "fake-new-app-token-1"})
        self.assertEqual((change.secrets["app_token"], change.tries), ("fake-new-app-token-1", ()))
        change = rules.set_secret(base(), {"kind": "webhook_secret", "subject": "deploy", "value": "fake-hook-secret-1"})
        self.assertEqual(change.secrets["webhook_secrets"], {"release": helpers.SECRET_VALUES["webhook_secret"], "deploy": "fake-hook-secret-1"})
        self.assertEqual(change.records, (("webhook secret deploy", "webhook secret deploy"),))

    def test_a_value_that_is_empty_has_a_space_inside_is_not_ascii_or_is_too_long_is_refused_without_quoting_it(self):
        for value in ("", "   ", "fake secret 123", "café-token-1", "x" * 513, "tab\tinside"):
            said = refusal(self, rules.set_secret, base(), {"kind": "app_token", "value": value})
            self.assertTrue(said)
            if value.strip():
                self.assertNotIn(value, said)

    def test_the_project_token_is_not_set_by_hand_it_is_made_and_shown_once(self):
        self.assertIn("made by the service", refusal(self, rules.set_secret, base(), {"kind": "harness_token", "value": "fake-mine-token-1"}))
        change = rules.make_project_token(base(), {})
        self.assertEqual(change.secrets["harness_token"], "fake-generated-token-1")
        self.assertEqual(change.shown_once, "fake-generated-token-1")
        self.assertEqual(change.records, (("project token", "project token"),))
        for what, _ in change.records:
            self.assertNotIn("fake-generated-token-1", what)

    def test_an_unknown_kind_and_a_missing_webhook_secret_are_refused(self):
        refusal(self, rules.set_secret, base(), {"kind": "nope", "value": "fake-new-app-token-1"})
        refusal(self, rules.remove_webhook_secret, base(), {"subject": "nope"})
        change = rules.remove_webhook_secret(base(), {"subject": "release"})
        self.assertEqual(change.secrets["webhook_secrets"], {})

    def test_a_secret_set_to_what_is_already_kept_is_still_a_change_so_it_does_not_tell_a_guess_was_right(self):
        b = base()
        change = rules.set_secret(b, {"kind": "app_token", "value": b.secrets["app_token"]})
        self.assertEqual(change.records, (("app token", "app token"),))


class AppsTest(unittest.TestCase):
    NEW = {"name": "site", "git_project": "acme/site", "board_project": "Site", "git_token": "fake-site-token-1",
           "dev_status_url": "https://dev.alpha.example.test/site/status", "prod_status_url": ""}

    def test_an_app_and_its_token_are_added_in_one_step_and_both_are_tried(self):
        change = rules.add_app(base(), self.NEW)
        self.assertEqual([r["name"] for r in change.registration["repos"]], ["app", "site"])
        self.assertEqual(change.registration["repos"][1], {"name": "site", "git_project": "acme/site", "board_project": "Site",
                                                          "dev_status_url": "https://dev.alpha.example.test/site/status"})
        self.assertEqual(change.secrets["repo_tokens"]["site"], "fake-site-token-1")
        self.assertEqual(change.tries, (rules.Try("git", "site"), rules.Try("status", "site", "dev")))
        self.assertEqual(change.records, (("app added: site", None), ("git token of site", "git token of site")))

    def test_an_app_without_a_token_a_second_of_the_same_name_or_a_bad_name_is_refused(self):
        self.assertIn("git token", refusal(self, rules.add_app, base(), dict(self.NEW, git_token="")))
        self.assertIn("already", refusal(self, rules.add_app, base(), dict(self.NEW, name="app")))
        self.assertIn("name", refusal(self, rules.add_app, base(), dict(self.NEW, name="Bad Name")))

    def test_a_field_the_loader_refuses_is_refused_with_the_loaders_sentence_naming_it(self):
        said = refusal(self, rules.add_app, base(), dict(self.NEW, git_project=""))
        self.assertIn("git_project", said)
        said = refusal(self, rules.add_app, base(), dict(self.NEW, dev_status_url="http://dev.alpha.example.test/s"))
        self.assertIn("dev_status_url", said)
        self.assertIn("https", said)

    def test_an_app_is_edited_in_place_only_what_changed_is_recorded_and_tried(self):
        change = rules.edit_app(base(), {"name": "app", "git_project": "acme/app", "board_project": "Renamed",
                                         "dev_status_url": "https://dev.alpha.example.test/other/status",
                                         "prod_status_url": "https://alpha.example.test/qa/status", "git_token": ""})
        repo = change.registration["repos"][0]
        self.assertEqual((repo["board_project"], repo["dev_status_url"]), ("Renamed", "https://dev.alpha.example.test/other/status"))
        self.assertEqual(change.tries, (rules.Try("status", "app", "dev"),))
        self.assertEqual(change.records, (("app app: board project", None), ("app app: dev status address", None)))
        self.assertIsNone(change.secrets)

    def test_a_status_address_may_be_emptied_and_is_then_not_tried(self):
        change = rules.edit_app(base(), {"name": "app", "git_project": "acme/app", "board_project": "App",
                                         "dev_status_url": "", "prod_status_url": "https://alpha.example.test/qa/status"})
        self.assertNotIn("dev_status_url", change.registration["repos"][0])
        self.assertEqual(change.tries, ())

    def test_a_new_git_token_with_an_edit_is_set_and_tried(self):
        b = base()
        change = rules.edit_app(b, {"name": "app", "git_project": "acme/other", "board_project": "App",
                                    "dev_status_url": b.registration["repos"][0]["dev_status_url"],
                                    "prod_status_url": b.registration["repos"][0]["prod_status_url"], "git_token": "fake-newer-git-token"})
        self.assertEqual(change.tries, (rules.Try("git", "app"),))
        self.assertEqual(change.secrets["repo_tokens"]["app"], "fake-newer-git-token")

    def test_an_edit_that_changes_nothing_and_an_unknown_app_are_refused(self):
        b = base()
        repo = b.registration["repos"][0]
        same = {k: repo[k] for k in repo}
        self.assertIn("Nothing was changed", refusal(self, rules.edit_app, b, same))
        refusal(self, rules.edit_app, b, dict(same, name="nope"))

    def test_removing_an_app_removes_its_token_and_the_last_app_cannot_be_removed(self):
        two = base(repos=[{"name": "app", "git_project": "acme/app", "board_project": "App"},
                          {"name": "site", "git_project": "acme/site", "board_project": "Site"}])
        change = rules.remove_app(two, {"name": "site"})
        self.assertEqual([r["name"] for r in change.registration["repos"]], ["app"])
        self.assertEqual(list(change.secrets["repo_tokens"]), ["app"])
        self.assertEqual(change.records, (("app removed: site", None),))
        self.assertIn("at least one", refusal(self, rules.remove_app, base(), {"name": "app"}))
        refusal(self, rules.remove_app, two, {"name": "nope"})


class FactsTest(unittest.TestCase):
    def test_the_board_fields_are_edited_and_the_company_is_not(self):
        change = rules.set_board(base(), {"base_url": "https://board2.example.test", "ticket_prefix": "ACM", "planning_project": "Plan",
                                          "company": "other", "board_key": "fake-entered-board-key"})
        self.assertEqual(change.registration["board"], {"base_url": "https://board2.example.test", "company": "acme",
                                                        "ticket_prefix": "ACM", "planning_project": "Plan"})
        self.assertEqual(change.records, (("board: base address", None), ("board: planning project", None), ("board key", "board key")))
        self.assertIn("base_url", refusal(self, rules.set_board, base(), {"base_url": "http://board.example.test",
                                                                          "ticket_prefix": "ACM", "planning_project": "Planning"}))

    def test_the_git_host_address_and_the_harness_webhook(self):
        change = rules.set_git_api_url(base(), {"git_api_url": "https://git2.example.test/api/v4", "token_app": "fake-entered-git-token"})
        self.assertEqual(change.records, (("git host address", None), ("git token of app", "git token of app")))
        self.assertIn("git_api_url", refusal(self, rules.set_git_api_url, base(), {"git_api_url": "ftp://x"}))
        change = rules.set_harness_webhook(base(), {"harness_webhook": "https://hook.example.test/run"})
        self.assertEqual(change.registration["harness_webhook"], "https://hook.example.test/run")
        b = base(harness_webhook="https://hook.example.test/run")
        self.assertNotIn("harness_webhook", rules.set_harness_webhook(b, {"harness_webhook": " "}).registration)
        self.assertIn("harness_webhook", refusal(self, rules.set_harness_webhook, base(), {"harness_webhook": "http://hook.example.test"}))

    def test_links_are_rows_the_loader_checks_and_blank_rows_are_dropped(self):
        form = {"label_0": "Harness", "url_0": "https://dev.alpha.example.test/qa", "label_1": "", "url_1": "",
                "label_2": "Deploys", "url_2": "https://dev.alpha.example.test/deploys"}
        change = rules.set_links(base(), form)
        self.assertEqual(change.registration["links"], [{"label": "Harness", "url": "https://dev.alpha.example.test/qa"},
                                                        {"label": "Deploys", "url": "https://dev.alpha.example.test/deploys"}])
        self.assertEqual(change.records, (("links", None),))
        said = refusal(self, rules.set_links, base(), {"label_0": "Elsewhere", "url_0": "https://evil.example.test/"})
        self.assertIn("dev_origins", said)
        self.assertIn("label", refusal(self, rules.set_links, base(), {"label_0": "", "url_0": "https://dev.alpha.example.test/x"}))

    def test_releases_and_look_are_json_text_with_a_sentence_when_it_does_not_parse(self):
        change = rules.set_releases(base(), {"releases": '[{"tab": "web"}]'})
        self.assertEqual(change.registration["releases"], [{"tab": "web"}])
        self.assertIn("not valid JSON", refusal(self, rules.set_releases, base(), {"releases": "[{"}))
        self.assertIn("list of objects", refusal(self, rules.set_releases, base(), {"releases": '["x"]'}))
        self.assertIn("not valid JSON", refusal(self, rules.set_releases, base(), {"releases": "[" * 100000}))
        change = rules.set_look(base(), {"look": '{"accent": "#336699"}'})
        self.assertEqual(change.registration["look"], {"accent": "#336699"})
        self.assertIn("object", refusal(self, rules.set_look, base(), {"look": "[1]"}))
        self.assertNotIn("look", rules.set_look(base(look={"accent": "#fff"}), {"look": ""}).registration)


class UsersTest(unittest.TestCase):
    def test_a_user_is_added_with_a_hash_and_may_be_made_a_presser(self):
        change = rules.add_user(base(), {"username": " Dana ", "password": PW, "confirm": PW, "presser": "1"})
        self.assertEqual(sorted(change.secrets["users"]), ["alice", "dana"])
        signin.parse_hash(change.secrets["users"]["dana"], helpers.TEST_MIN_N)
        self.assertTrue(signin.verify_password(change.secrets["users"]["dana"], PW))
        self.assertEqual(change.registration["pressers"], ["alice", "dana"])
        self.assertEqual(change.records, (("user added: dana", None), ("presser added: dana", None)))
        self.assertNotIn(PW, repr(change.records))
        self.assertIsNone(rules.add_user(base(), {"username": "dana", "password": PW, "confirm": PW}).registration)

    def test_a_bad_username_a_short_password_and_an_existing_user_are_refused_without_quoting_the_password(self):
        for form in ({"username": "Bad Name!", "password": PW, "confirm": PW}, {"username": "dana", "password": "short", "confirm": "short"},
                     {"username": "alice", "password": PW, "confirm": PW}, {"username": "dana", "password": "x" * 1025, "confirm": "x" * 1025}):
            said = refusal(self, rules.add_user, base(), form)
            self.assertNotIn(form["password"], said)

    def test_a_password_is_set_and_that_users_sessions_end(self):
        b = base(users=("alice", "bob"))
        change = rules.set_password(b, {"username": "bob", "password": "another long password", "confirm": "another long password"})
        self.assertTrue(signin.verify_password(change.secrets["users"]["bob"], "another long password"))
        self.assertNotEqual(change.secrets["users"]["bob"], b.secrets["users"]["bob"])
        self.assertEqual(change.ends_sessions_of, ("bob",))
        self.assertEqual(change.records, (("password set: bob", None),))
        self.assertEqual(rules.set_password(b, {"username": "alice", "password": "another long password", "confirm": "another long password"}).ends_sessions_of, ("alice",))
        refusal(self, rules.set_password, b, {"username": "nobody", "password": "another long password", "confirm": "another long password"})

    def test_a_user_is_removed_and_the_sessions_end(self):
        b = base(users=("alice", "bob"))
        change = rules.remove_user(b, {"username": "bob"})
        self.assertEqual(list(change.secrets["users"]), ["alice"])
        self.assertEqual((change.ends_sessions_of, change.records), (("bob",), (("user removed: bob", None),)))
        refusal(self, rules.remove_user, b, {"username": "nobody"})

    def test_pressers_are_added_and_removed_and_one_not_a_user_is_listed_but_noted(self):
        b = base(users=("alice", "bob"))
        self.assertEqual(rules.add_presser(b, {"username": "bob"}).registration["pressers"], ["alice", "bob"])
        self.assertEqual(rules.add_presser(b, {"username": "carol"}).registration["pressers"], ["alice", "carol"])
        refusal(self, rules.add_presser, b, {"username": "alice"})
        two = base(users=("alice", "bob"), pressers=("alice", "bob"))
        change = rules.remove_presser(two, {"username": "bob"})
        self.assertEqual((change.registration["pressers"], change.records), (["alice"], (("presser removed: bob", None),)))
        refusal(self, rules.remove_presser, two, {"username": "carol"})


class LastPresserTest(unittest.TestCase):
    def test_the_last_presser_cannot_remove_themself_from_the_pressers_or_delete_their_user(self):
        b = base(users=("alice", "bob"))
        said = refusal(self, rules.remove_presser, b, {"username": "alice"})
        self.assertIn("last presser", said)
        said = refusal(self, rules.remove_user, b, {"username": "alice"})
        self.assertIn("last presser", said)

    def test_no_change_leaves_a_project_without_a_presser_who_can_sign_in(self):
        # another actor removes the last presser who can sign in
        b = base(actor="bob", users=("alice", "bob"), pressers=("alice", "carol"))
        self.assertIn("no presser who can sign in", refusal(self, rules.remove_user, b, {"username": "alice"}))
        self.assertIn("no presser who can sign in", refusal(self, rules.remove_presser, b, {"username": "alice"}))

    def test_a_presser_may_remove_themself_when_another_presser_can_sign_in(self):
        b = base(users=("alice", "bob"), pressers=("alice", "bob"))
        self.assertEqual(rules.remove_presser(b, {"username": "alice"}).registration["pressers"], ["bob"])
        self.assertEqual(list(rules.remove_user(b, {"username": "alice"}).secrets["users"]), ["bob"])


if __name__ == "__main__":
    unittest.main()
