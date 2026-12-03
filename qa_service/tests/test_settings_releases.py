import unittest

import helpers
from qa.errors import ConfigError
from qa.registry import parse_secrets, parse_registration
from settings_case import ALPHA, GOOD, SettingsCase

ROW = {"name_0": "Web", "repo_0": "app", "tag_form_0": "plugin-v{version}", "recipe_0": "tag",
       "unsettled_0_no_harness_result": "1", "unsettled_0_dev_behind_main": "1"}
TOKEN = "fake-release-token-for-settings-55"


class ReleaseFormTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_a_release_row_is_saved_through_the_loaders_own_checks(self):
        self.assertEqual(self.act("releases", ROW).status, 200)
        reg, _ = self.files()
        self.assertEqual(reg["releases"], [{"name": "Web", "repo": "app", "tag_form": "plugin-v{version}", "recipe": "tag",
                                            "unsettled": ["no_harness_result", "dev_behind_main"], "flags": False}])
        self.assertIn('value="plugin-v{version}"', self.client.get("/settings", ALPHA).text.replace("&#123;", "{").replace("&#125;", "}"))

    def test_the_flags_checkbox_is_kept(self):
        self.act("releases", dict(ROW, flags_0="1"))
        self.assertTrue(self.files()[0]["releases"][0]["flags"])

    def test_what_the_loader_refuses_is_refused_with_its_sentence_and_nothing_changes(self):
        before = self.files()
        for form, words in ((dict(ROW, recipe_0="store"), "recipe must be one of: tag"), (dict(ROW, tag_form_0="v"), "tag_form"),
                            (dict(ROW, tag_form_0="v {version}"), "tag_form"), (dict(ROW, repo_0="ghost"), "registered app"),
                            (dict(ROW, name_0="Web", name_1="Web", repo_1="app", tag_form_1="x{version}"), "named Web")):
            response = self.act("releases", form)
            self.assertEqual(response.status, 400, words)
            self.assertIn(words, response.text)
        self.assertEqual(self.files(), before)

    def test_a_row_marked_for_removal_or_left_empty_is_left_out(self):
        self.act("releases", ROW)
        self.act("releases", dict(ROW, remove_0="yes"))
        self.assertEqual(self.files()[0]["releases"], [])
        self.act("releases", {"name_0": "", "repo_0": "app", "tag_form_0": "", "recipe_0": "tag"})
        self.assertEqual(self.files()[0]["releases"], [])


class ReleaseTokenTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_a_release_token_is_kept_when_well_formed_without_asking_the_git_host_and_is_write_only(self):
        self.git.read_calls.clear()
        response = self.act("secret", {"kind": "release_token", "subject": "app", "value": TOKEN})
        self.assertEqual(response.status, 200)
        self.assertEqual(self.files()[1]["release_tokens"], {"app": TOKEN})
        self.assertEqual((self.git.read_calls, self.git.release_calls, self.git.created), ([], [], []))
        text = self.client.get("/settings", ALPHA).text
        self.assertNotIn(TOKEN, text + response.text)
        self.assertIn("Release token for app", text)
        record = self.store().load_changes(5)[0]
        self.assertEqual(record.what, "release token of app")
        self.assertNotIn(TOKEN, record.what)

    def test_a_token_for_an_app_that_is_not_registered_or_with_a_space_is_refused(self):
        self.assertEqual(self.act("secret", {"kind": "release_token", "subject": "ghost", "value": TOKEN}).status, 400)
        self.assertEqual(self.act("secret", {"kind": "release_token", "subject": "app", "value": "has space"}).status, 400)

    def test_removing_it(self):
        self.act("secret", {"kind": "release_token", "subject": "app", "value": TOKEN})
        self.assertEqual(self.act("release-token/remove", {"subject": "app"}).status, 200)
        self.assertEqual(self.files()[1]["release_tokens"], {})
        self.assertEqual(self.act("release-token/remove", {"subject": "app"}).status, 400)

    def test_the_secrets_file_refuses_a_release_token_for_an_app_that_is_not_there(self):
        reg, sec = self.files()
        with self.assertRaises(ConfigError):
            parse_secrets(dict(sec, release_tokens={"ghost": TOKEN}), parse_registration(reg, "alpha", "f"), "f", helpers.TEST_MIN_N)

    def test_a_new_git_host_needs_every_release_token_typed_again_or_cleared(self):
        self.act("secret", {"kind": "release_token", "subject": "app", "value": TOKEN})
        before = self.files()
        moved = {"git_api_url": "https://git2.example.test/api/v4", "token_app": GOOD}
        response = self.act("git-api", moved)
        self.assertEqual(response.status, 400)
        self.assertIn("A release token for every app", response.text)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.act("git-api", dict(moved, release_token_app="fake-other-release-token-9")).status, 200)
        self.assertEqual(self.files()[1]["release_tokens"], {"app": "fake-other-release-token-9"})
        self.assertEqual(self.act("git-api", {"git_api_url": "https://git3.example.test/api/v4", "token_app": GOOD, "clear_release_app": "yes"}).status, 200)
        self.assertEqual(self.files()[1]["release_tokens"], {})

    def test_a_token_typed_in_a_refused_form_is_not_drawn_again(self):
        self.act("secret", {"kind": "release_token", "subject": "app", "value": TOKEN})
        response = self.act("git-api", {"git_api_url": "https://git2.example.test/api/v4", "token_app": GOOD, "release_token_app": "fake-typed-secret-77 x"})
        self.assertNotIn("fake-typed-secret-77", response.text)

    def test_removing_an_app_a_release_names_is_refused_and_removing_another_drops_its_release_token(self):
        self.act("releases", ROW)
        response = self.act("app/remove", {"name": "app"})
        self.assertEqual(response.status, 400)
        self.assertIn("Remove that release first", response.text)
        self.act("app", self.good_app())
        self.act("secret", {"kind": "release_token", "subject": "site", "value": TOKEN})
        self.act("app/remove", {"name": "site"})
        self.assertEqual(self.files()[1].get("release_tokens", {}), {})


if __name__ == "__main__":
    unittest.main()


class InFlightTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.act("releases", dict(ROW, flags_0="1"))
        self.store().record_approval(tab="Web", username="alice", now=1.0, commit="a" * 40, version="0.0.1", tag_name="plugin-v0.0.1",
                                     comment="c", unsettled=[], overridden=[])

    def refused(self, form, words="in flight"):
        before = self.files()
        response = self.act("releases", form)
        self.assertEqual(response.status, 400)
        self.assertIn("Web", response.text)
        self.assertIn(words, response.text)
        self.assertEqual(self.files(), before)

    def test_a_release_with_one_in_flight_cannot_be_renamed_changed_or_removed(self):
        base = dict(ROW, flags_0="1")
        self.refused(dict(base, name_0="Site"))
        self.refused(dict(base, tag_form_0="v{version}"))
        self.refused(dict(base, remove_0="yes"))
        self.refused({})

    def test_what_does_not_name_the_tab_may_still_change(self):
        form = dict(ROW, flags_0="", unsettled_0_harness_not_passed="1")
        self.assertEqual(self.act("releases", form).status, 200)
        release = self.files()[0]["releases"][0]
        self.assertEqual((release["flags"], "harness_not_passed" in release["unsettled"]), (False, True))

    def test_an_app_a_release_in_flight_names_cannot_be_removed(self):
        response = self.act("app/remove", {"name": "app"})
        self.assertEqual(response.status, 400)

    def test_once_it_is_final_it_may_change_again(self):
        row = self.store().release_in_flight("Web")
        self.store().set_release_state(row.id, "refused", "x", 2.0)
        self.assertEqual(self.act("releases", dict(ROW, name_0="Site")).status, 200)
