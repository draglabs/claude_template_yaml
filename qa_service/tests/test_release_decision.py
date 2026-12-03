import unittest

import helpers  # noqa: F401
from qa import releases
from qa.release_decision import Facts, TAG, REFUSE, CONFIRM, decide, unsettled_now

DEV = "d" * 40
HEAD = "e" * 40
REL = releases.Release("App", "app", "v{version}", "tag", ("harness_not_passed", "no_harness_result", "dev_behind_main"))


def facts(**changes):
    base = dict(release=REL, has_token=True, dev_commit=DEV, page_commit=DEV, on_main=True, tags=(("v0.1.0", "a" * 40),),
                named_tag=None, asked_version="0.1.1", in_flight="", unsettled=(), confirmed=False, comment="Fixes.", approver="alice", confirmed_names=())
    base.update(changes)
    return Facts(**base)


class DecisionTest(unittest.TestCase):
    def test_every_check_passing_answers_the_exact_tag(self):
        got = decide(facts())
        self.assertEqual(got.verdict, TAG)
        self.assertEqual((got.tag.name, got.tag.commit), ("v0.1.1", DEV))
        self.assertEqual(got.tag.message, "Fixes.\n\nApproved by alice in the QA service.")

    def test_the_tag_name_is_the_tab_form(self):
        got = decide(facts(release=releases.Release("P", "app", "V{version}", "tag", ()), tags=(), asked_version="0.0.1"))
        self.assertEqual(got.tag.name, "V0.0.1")

    def test_each_failed_check_alone_is_one_refusal_and_no_tag(self):
        cases = {
            "in_flight": ("on its way", dict(in_flight="v0.1.1 is tagged")),
            "no token": ("No release token", dict(has_token=False)),
            "no dev": ("dev's present commit is not known", dict(dev_commit=None)),
            "moved": ("Dev has moved since this page was drawn", dict(page_commit="f" * 40)),
            "off main": ("not on main", dict(on_main=False)),
            "main unknown": ("could not be read", dict(on_main=None)),
            "tags unknown": ("could not be read", dict(tags=None)),
            "not a version": ("not a version", dict(asked_version="one")),
            "leading zero": ("not a version", dict(asked_version="0.01.1")),
            "same": ("already exists", dict(asked_version="0.1.0")),
            "lower": ("next release", dict(asked_version="0.0.9")),
            "skipped": ("next release", dict(asked_version="0.3.0")),
            "skip major": ("next release", dict(asked_version="3.0.0")),
            "exists": ("already exists", dict(named_tag=("v0.1.1", "b" * 40), tags=(("v0.1.0", "a" * 40), ("v0.1.1", "b" * 40)))),
            "carries": ("already released as v0.1.0", dict(tags=(("v0.1.0", DEV),))),
            "no comment": ("comment", dict(comment="  ")),
        }
        for label, (words, change) in cases.items():
            got = decide(facts(**change))
            self.assertEqual(got.verdict, REFUSE, label)
            self.assertIn(words, got.sentence, label)
            self.assertIsNone(got.tag, label)

    def test_checks_in_combination_say_the_first(self):
        got = decide(facts(in_flight="x", has_token=False, on_main=False))
        self.assertIn("on its way", got.sentence)
        got = decide(facts(has_token=False, on_main=False))
        self.assertIn("No release token", got.sentence)

    def test_next_patch_minor_major_and_the_first_release(self):
        for version in ("0.1.1", "0.2.0", "1.0.0"):
            self.assertEqual(decide(facts(asked_version=version)).verdict, TAG, version)
        first = decide(facts(tags=(("other", "a" * 40),), asked_version="0.0.1"))
        self.assertEqual(first.verdict, TAG)
        self.assertEqual(decide(facts(tags=(), asked_version="0.1.0")).verdict, REFUSE)

    def test_unsettled_things_ask_for_confirmation_then_go_on_and_are_recorded_as_overridden(self):
        said = (("dev_behind_main", "dev is behind main"),)
        asked = decide(facts(unsettled=said))
        self.assertEqual(asked.verdict, CONFIRM)
        self.assertIn("dev is behind main", asked.sentence)
        again = decide(facts(unsettled=said, confirmed=True, confirmed_names=("dev_behind_main",)))
        self.assertEqual((again.verdict, again.overridden), (TAG, ("dev_behind_main",)))

    def test_a_thing_that_became_unsettled_after_he_confirmed_asks_again(self):
        said = (("dev_behind_main", "dev is behind main"), ("harness_not_passed", "a harness suite failed"))
        got = decide(facts(unsettled=said, confirmed=True, confirmed_names=("dev_behind_main",)))
        self.assertEqual(got.verdict, CONFIRM)
        self.assertIsNone(got.tag)
        self.assertEqual(decide(facts(unsettled=said, confirmed=True, confirmed_names=("dev_behind_main", "harness_not_passed"))).verdict, TAG)
        self.assertEqual(decide(facts(unsettled=(), confirmed=True, confirmed_names=("dev_behind_main",))).verdict, TAG)

    def test_a_refusal_comes_before_a_confirmation(self):
        got = decide(facts(unsettled=(("dev_behind_main", "x"),), on_main=False))
        self.assertEqual(got.verdict, REFUSE)

    def test_the_unsettled_set_is_the_tabs_own(self):
        run = {"failed": 1, "skipped": 0}
        self.assertEqual([n for n, _ in unsettled_now(REL, run, DEV, HEAD)], ["harness_not_passed", "dev_behind_main"])
        self.assertEqual([n for n, _ in unsettled_now(REL, None, DEV, DEV)], ["no_harness_result"])
        self.assertEqual([n for n, _ in unsettled_now(REL, {"failed": 0, "skipped": 2}, DEV, DEV)], ["harness_not_passed"])
        self.assertEqual(unsettled_now(REL, {"failed": 0, "skipped": 0}, DEV, DEV), ())
        bare = releases.Release("W", "app", "v{version}", "tag", ())
        self.assertEqual(unsettled_now(bare, None, DEV, HEAD), ())

    def test_a_head_that_is_not_known_is_not_called_behind_by_the_page_but_a_press_refuses_without_it(self):
        self.assertEqual(unsettled_now(REL, {"failed": 0, "skipped": 0}, DEV, None), ())
        got = decide(facts(failed_reads=("the head of main",)))
        self.assertEqual(got.verdict, REFUSE)
        self.assertIn("could not be read", got.sentence)
        self.assertIn("the head of main", got.sentence)
        self.assertIsNone(got.tag)

    def test_an_old_post_of_dev_is_unsettled_whatever_the_tabs_set_says(self):
        bare = releases.Release("W", "app", "v{version}", "tag", ())
        self.assertEqual(unsettled_now(bare, None, DEV, HEAD, posted_age=2 * 86400)[0][0], "dev_status_old")
        self.assertIn("posted 2 days ago", unsettled_now(bare, None, DEV, HEAD, posted_age=2 * 86400)[0][1])
        self.assertEqual(unsettled_now(bare, None, DEV, HEAD, posted_age=3600), ())
        self.assertEqual(unsettled_now(bare, None, DEV, HEAD, posted_age=None), ())


if __name__ == "__main__":
    unittest.main()
