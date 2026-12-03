import unittest

import helpers  # noqa: F401
from qa import releases
from qa.answer import Answer
from qa.fakes.githost import FakeGitHost
from qa.githost import Ahead, Tag
from qa.release_read import Facts, read

DEV, HEAD, OLD = "d" * 40, "e" * 40, "a" * 40
REL = releases.Release("App", "app", "v{version}", "tag", ())


def host():
    fake = FakeGitHost()
    fake.heads["app"] = Answer(value=HEAD)
    fake.on_main[("app", DEV)] = Answer(value=True)
    fake.tag_table["app"] = {"v0.1.0": Tag("v0.1.0", OLD, True), "other": Tag("other", OLD)}
    fake.ahead["app"] = Answer(value=Ahead(3))
    return fake


class ReadTest(unittest.TestCase):
    def test_a_full_read_is_the_head_the_branch_the_tags_and_two_counts(self):
        fake = host()
        got = read(fake, REL, DEV)
        self.assertEqual((got.dev, got.head, got.on_main, got.behind, got.since, got.problems), (DEV, HEAD, True, 3, 3, ()))
        self.assertEqual([tag.name for tag in got.tags], ["v0.1.0", "other"])
        self.assertEqual([call[0] for call in fake.release_calls], ["head", "tags", "on_branch"])
        self.assertEqual(fake.calls, [("app", DEV, HEAD), ("app", OLD, DEV)])

    def test_with_dev_on_the_head_and_no_release_yet_no_count_is_asked(self):
        fake = host()
        fake.heads["app"] = Answer(value=DEV)
        fake.tag_table["app"] = {}
        got = read(fake, REL, DEV)
        self.assertEqual((got.behind, got.since), (0, None))
        self.assertEqual(fake.calls, [])

    def test_with_no_dev_commit_only_the_head_and_tags_are_read(self):
        fake = host()
        got = read(fake, REL, None)
        self.assertEqual((got.dev, got.on_main, got.behind, got.since), ("", None, None, None))
        self.assertEqual([call[0] for call in fake.release_calls], ["head", "tags"])

    def test_a_failed_read_is_none_and_a_sentence_and_the_others_still_read(self):
        fake = host()
        fake.heads["app"] = Answer(problem="no head")
        fake.tag_answers["app"] = Answer(problem="no tags")
        got = read(fake, REL, DEV)
        self.assertEqual((got.head, got.tags, got.on_main), (None, None, True))
        self.assertEqual(sorted(got.problems), ["no head", "no tags"])

    def test_it_round_trips_as_json(self):
        got = read(host(), REL, DEV)
        self.assertEqual(Facts.from_json(got.to_json()), got)
        self.assertIsNone(Facts.from_json("not json"))
        self.assertIsNone(Facts.from_json('{"dev": 1}'))

    def test_the_last_release_is_the_highest_version_of_the_tabs_form(self):
        fake = host()
        fake.tag_table["app"].update({"v0.10.0": Tag("v0.10.0", HEAD), "v0.9.0": Tag("v0.9.0", OLD)})
        got = read(fake, REL, DEV)
        self.assertEqual(got.last(REL.tag_form).name, "v0.10.0")
        self.assertEqual(fake.calls[-1], ("app", HEAD, DEV))


if __name__ == "__main__":
    unittest.main()
