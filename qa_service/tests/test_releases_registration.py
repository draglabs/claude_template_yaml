import unittest

import helpers  # noqa: F401
from qa import releases
from qa.errors import ConfigError
from qa.registry import parse_registration

GOOD = {"name": "App", "repo": "app", "tag_form": "v{version}", "recipe": "tag", "unsettled": ["dev_behind_main"]}


def parse(*items):
    return releases.parse(list(items), ["app"], "x")


class RegistrationTest(unittest.TestCase):
    def test_a_good_release_loads_with_flags_on_unless_said(self):
        got = parse(GOOD, dict(GOOD, name="Plugin", flags=False, tag_form="plugin-v{version}"))
        self.assertEqual([(one.name, one.flags) for one in got], [("App", True), ("Plugin", False)])
        self.assertEqual(got[0].unsettled, ("dev_behind_main",))

    def test_every_key_is_checked_with_a_sentence(self):
        bad = [dict(GOOD, recipe="store"), dict(GOOD, unsettled=["nope"]), dict(GOOD, unsettled="dev_behind_main"),
               dict(GOOD, repo="ghost"), dict(GOOD, tag_form="v"), dict(GOOD, tag_form="{version}-{version}"),
               dict(GOOD, name=""), dict(GOOD, name=" x"), dict(GOOD, flags="yes"), dict(GOOD, extra=1),
               {key: GOOD[key] for key in GOOD if key != "recipe"}, "text", dict(GOOD, unsettled=["dev_behind_main"] * 2)]
        for item in bad:
            with self.assertRaises(ConfigError, msg=str(item)):
                parse(item)

    def test_an_unknown_recipe_says_what_is_built(self):
        with self.assertRaises(ConfigError) as caught:
            parse(dict(GOOD, recipe="store"))
        self.assertIn("recipe must be one of: tag", str(caught.exception))

    def test_two_releases_may_not_share_a_name(self):
        with self.assertRaises(ConfigError):
            parse(GOOD, GOOD)

    def test_the_tag_form_must_make_a_valid_git_tag_name(self):
        for form in ("v {version}", "-v{version}", "/v{version}", "v{version}.lock", "v{version}/", "v~{version}", "v^{version}",
                     "v:{version}", "v?{version}", "v*{version}", "v[{version}", "v..{version}", "v\n{version}", "v{version}\t"):
            self.assertTrue(releases.form_problem(form), form)
        for form in ("v{version}", "V{version}", "plugin-v{version}", "release/{version}"):
            self.assertEqual(releases.form_problem(form), "", form)

    def test_names_and_versions_round_trip_and_refuse_other_spellings(self):
        self.assertEqual(releases.tag_name("V{version}", (1, 2, 3)), "V1.2.3")
        self.assertEqual(releases.version_of("plugin-v{version}", "plugin-v10.0.1"), (10, 0, 1))
        for tag in ("v1.2.3", "plugin-v1.02.3", "plugin-v1.2", "plugin-v1.2.3-rc1", "plugin-vx.y.z", "plugin-v"):
            self.assertIsNone(releases.version_of("plugin-v{version}", tag), tag)

    def test_the_registration_loader_uses_it(self):
        reg = helpers.registration("alpha", releases=[GOOD])
        self.assertEqual(parse_registration(reg, "alpha", "f").releases, [GOOD])
        with self.assertRaises(ConfigError):
            parse_registration(helpers.registration("alpha", releases=[dict(GOOD, repo="ghost")]), "alpha", "f")


class NextVersionTest(unittest.TestCase):
    def test_the_first_release_is_0_0_1(self):
        self.assertEqual(releases.next_versions(None), ((0, 0, 1),))

    def test_the_next_patch_minor_or_major_only(self):
        self.assertEqual(releases.next_versions((1, 4, 9)), ((1, 4, 10), (1, 5, 0), (2, 0, 0)))

    def test_the_highest_is_by_number_not_by_text(self):
        self.assertEqual(releases.highest("v{version}", ["v0.9.0", "v0.10.0", "other", "v0.2.0"]), (0, 10, 0))
        self.assertIsNone(releases.highest("v{version}", ["x"]))


if __name__ == "__main__":
    unittest.main()


class StricterRulesTest(unittest.TestCase):
    def test_every_path_component_follows_gits_ref_rules(self):
        for form in ("a/.b{version}", "a.lock/{version}", ".v{version}", "a//{version}", "v{version}‮", "vé{version}",
                     "v{version}.", "a/{version}.lock", "v@{{version}", "v\\{version}"):
            self.assertTrue(releases.form_problem(form), form)
        for form in ("release/v{version}", "a.b/c-d_{version}", "v{version}"):
            self.assertEqual(releases.form_problem(form), "", form)

    def test_two_releases_may_not_share_a_repo_and_a_tag_form(self):
        with self.assertRaises(ConfigError) as caught:
            parse(GOOD, dict(GOOD, name="Other"))
        self.assertIn("tag_form", str(caught.exception))
        parse(GOOD, dict(GOOD, name="Other", tag_form="plugin-v{version}"))

    def test_forms_on_one_repo_whose_tags_could_match_each_other_are_refused_and_the_ordinary_ones_are_not(self):
        for first, second in (("v{version}", "pv{version}"), ("v{version}", "{version}"), ("a-{version}", "b-{version}")):
            parse(dict(GOOD, tag_form=first), dict(GOOD, name="Other", tag_form=second))
        for first, second in (("v{version}", "v{version}"),):
            with self.assertRaises(ConfigError):
                parse(dict(GOOD, tag_form=first), dict(GOOD, name="Other", tag_form=second))
        # a tag of one form that the other form would read as a version
        self.assertIsNone(releases.version_of("v{version}", "pv1.2.3"))
        self.assertIsNone(releases.version_of("{version}", "v1.2.3"))
        self.assertTrue(releases.ambiguous("v{version}", "v{version}"))
        self.assertTrue(releases.ambiguous("{version}", "{version}"))
        self.assertFalse(releases.ambiguous("v{version}", "pv{version}"))
