"""Concerns carried from the Release Manager's review: an answer that proves nothing, a tag that shows after a release was given up,
a press that raises, a settings change under a release in flight, and what the page says."""
import re
import unittest

import helpers  # noqa: F401
from qa import release_follow as follow
from qa.answer import Answer
from qa.githost import Pipeline, Tag
from release_case import DEV, HEAD, OLD, QA, RELEASE, ReleaseCase

TAG = "v0.1.1"


class RefusalThenFailedReadTest(ReleaseCase):
    def refuse(self, read_fails_after):
        self.git.create_answer = Answer(problem="Validation failed", status=422)
        self.git.create_makes_tag = False
        if read_fails_after:
            self.git.before_create = lambda: self.git.tag_by_name.__setitem__(("app", TAG), Answer(problem="no tag"))

    def test_a_4xx_then_a_failed_read_of_the_tag_is_unconfirmed_not_nothing_was_made(self):
        self.refuse(True)
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "unconfirmed")
        self.assertNotIn("nothing was made", row.reason.lower())
        self.assertIn("could not be read", row.reason)
        self.assertEqual(len(self.git.created), 1)
        self.assertIsNotNone(self.store().release_in_flight("App"))          # the tab is held

    def test_the_held_tab_is_settled_by_the_recheck(self):
        self.refuse(True)
        self.press()
        self.git.tag_by_name.clear()
        self.git.tag_table["app"][TAG] = Tag(TAG, DEV)
        self.clock.forward(11 * 60)
        self.client.post("/release/recheck", RELEASE, {"tab": "App", "csrf_token": self.csrf()})
        self.assertEqual(self.rows()[0].state, "tagged")
        self.assertEqual(len(self.git.created), 1)

    def test_a_4xx_then_a_successful_read_stays_as_it_was(self):
        self.refuse(False)
        self.press()
        self.assertEqual(self.rows()[0].state, "refused")                                         # absent: refused
        self.git.tag_table["app"][TAG] = Tag(TAG, DEV)
        self.press(version="0.1.1")
        self.assertIn(self.rows()[0].state, ("refused",))                                        # a tag of that name exists: the check refuses it


class RefusedAfterReadFoundTheTagTest(ReleaseCase):
    def test_a_4xx_with_the_tag_found_at_the_commit_is_tagged_and_at_another_commit_refused(self):
        self.git.create_answer = Answer(problem="exists", status=409)
        self.git.create_makes_tag = True
        self.press()
        self.assertEqual(self.rows()[0].state, "tagged")


class GivenUpThenTheTagShowsTest(ReleaseCase):
    def give_up(self):
        self.git.create_answer = Answer(problem="no answer", unknown=True)
        self.git.create_makes_tag = False
        self.press()
        self.git.create_answer = None
        self.clock.forward(11 * 60)
        self.client.post("/release/recheck", RELEASE, {"tab": "App", "csrf_token": self.csrf()})
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertTrue(row.reason.startswith(follow.GIVEN_UP), row.reason)
        self.fake.run_behind()                # what the opens above queued is run before the tag shows
        return row

    def open_release(self):
        self.client.get("/", RELEASE)
        self.fake.run_behind()

    def test_a_tag_at_the_approved_commit_moves_the_row_to_tagged_and_it_is_followed_to_live(self):
        row = self.give_up()
        self.git.tag_table["app"][TAG] = Tag(TAG, DEV)
        self.open_release()
        found = self.store().release_approval(row.id)
        self.assertEqual(found.state, "tagged")
        self.assertFalse(found.reason.startswith(follow.GIVEN_UP))
        self.assertEqual(len(self.git.created), 1)                    # nothing was sent for it
        self.git.set_pipelines("app", TAG, Pipeline(1, DEV, "success", "https://git.example.test/p/1"))
        self.site.set("app", DEV, environment="production", version=TAG)
        self.open_release()
        self.assertEqual(self.store().release_approval(row.id).state, "live")

    def test_a_tag_at_another_commit_never_moves_it(self):
        row = self.give_up()
        self.git.tag_table["app"][TAG] = Tag(TAG, OLD)
        self.open_release()
        self.assertEqual(self.store().release_approval(row.id).state, "refused")

    def test_a_row_refused_for_another_reason_is_never_moved(self):
        self.press(comment="  ")
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.git.tag_table["app"][TAG] = Tag(TAG, DEV)
        self.open_release()
        self.assertEqual(self.store().release_approval(row.id).state, "refused")

    def test_never_while_another_release_of_the_tab_is_in_flight(self):
        row = self.give_up()
        self.press()                                                    # the tag is absent: a new press makes it
        self.assertEqual(self.rows()[0].state, "tagged")
        self.open_release()
        self.assertEqual(self.store().release_approval(row.id).state, "refused")
        self.assertEqual([one.state for one in self.rows() if one.state in follow.IN_FLIGHT], ["tagged"])

    def test_a_non_presser_opening_the_page_moves_nothing(self):
        row = self.give_up()
        self.git.tag_table["app"][TAG] = Tag(TAG, DEV)
        self.sign_in("bob", "bob has a long password")
        self.open_release()
        self.assertEqual(self.store().release_approval(row.id).state, "refused")


class RevivedTest(unittest.TestCase):
    """The pure decision."""

    class Row:
        def __init__(self, id, state, reason="", commit="a" * 40, tag="v1.0.0"):
            self.id, self.state, self.reason, self.commit, self.tag_name = id, state, reason, commit, tag

    def test_the_newest_given_up_row_whose_tag_shows_at_its_commit(self):
        gave = follow.GIVEN_UP + "alice: the tag was absent at noon."
        rows = [self.Row(3, "refused", gave), self.Row(2, "refused", gave), self.Row(1, "live", tag="v0.9.0")]
        self.assertEqual(follow.revived(rows, [Tag("v1.0.0", "a" * 40)]).id, 3)
        self.assertIsNone(follow.revived(rows, [Tag("v1.0.0", "b" * 40)]))
        self.assertIsNone(follow.revived(rows, []))
        self.assertIsNone(follow.revived([self.Row(2, "refused", "A tag named v1.0.0 already exists.")], [Tag("v1.0.0", "a" * 40)]))
        self.assertIsNone(follow.revived([self.Row(4, "tagged", tag="v1.0.1")] + rows, [Tag("v1.0.0", "a" * 40)]))        # one in flight
        self.assertIsNone(follow.revived([self.Row(4, "live")] + rows, [Tag("v1.0.0", "a" * 40)]))            # the service made that tag since


class ARaiseLeavesNoApprovedRowTest(ReleaseCase):
    def boom(self, *args, **kw):
        raise RuntimeError("boom with a secret inside")

    def test_a_raise_in_any_read_marks_the_row_refused_at_once_with_a_plain_reason(self):
        for target, name in ((self.git, "branch_head"), (self.git, "tags"), (self.git, "on_branch"), (self.git, "tag"), (self.site, "status")):
            original = getattr(target, name)
            setattr(target, name, self.boom)
            response = self.press()
            setattr(target, name, original)
            self.assertEqual(response.status, 500, name)
            row = self.rows()[0]
            self.assertEqual(row.state, "refused", name)
            self.assertNotIn("boom", row.reason)
            self.assertNotIn("secret", row.reason)
            self.assertIn("Nothing was sent", row.reason)
            self.assertIsNone(self.store().release_in_flight("App"), name)
            self.assertEqual(self.git.created, [], name)
        self.assertEqual(self.press().status, 303)                                  # and the tab is free for the next press

    def test_a_raise_after_the_tag_was_sent_for_leaves_it_sending_to_be_settled_by_a_read(self):
        def raising():
            raise RuntimeError("lost")
        self.git.before_create = raising
        self.press()
        self.assertEqual(self.rows()[0].state, "sending")


class SettingsUnderAReleaseInFlightTest(ReleaseCase):
    def setUp(self):
        super().setUp()
        self.sign_in(host=QA)

    def settings(self, action, form):
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/settings", QA).text).group(1)
        return self.client.post("/settings/" + action, QA, dict(form, csrf_token=token))

    def edit(self, **over):
        form = {"name": "app", "git_project": "acme/app", "board_project": "App",
                "dev_status_url": "https://dev.alpha.example.test/qa/status", "prod_status_url": "https://alpha.example.test/qa/status"}
        form.update(over)
        return self.settings("app/edit", form)

    def files(self):
        return self.registry.read_files("alpha")

    def test_the_git_project_of_a_repo_and_the_git_api_url_cannot_change_while_a_release_is_in_flight(self):
        self.press()
        self.assertEqual(self.rows()[0].state, "tagged")
        before = self.files()
        answer = self.edit(git_project="acme/moved")
        self.assertEqual(answer.status, 400)
        self.assertIn("App", answer.text)
        self.assertIn("in flight", answer.text)
        answer = self.settings("git-api", {"git_api_url": "https://git2.example.test/api/v4", "token_app": "a-new-read-token-value-1",
                                          "release_token_app": "a-new-release-token-value-1"})
        self.assertEqual(answer.status, 400)
        self.assertIn("in flight", answer.text)
        self.assertEqual(self.files(), before)

    def test_what_does_not_move_a_release_may_still_change_and_once_it_is_final_the_git_project_may(self):
        self.press()
        self.assertEqual(self.edit(board_project="Application").status, 200)
        same = self.settings("git-api", {"git_api_url": "https://git.example.test/api/v4"})          # the same address: nothing to refuse
        self.assertNotIn("in flight", same.text)
        self.assertIn("already kept", same.text)
        row = self.store().release_in_flight("App")
        self.store().set_release_state(row.id, "failed", "x", 2.0)
        self.assertEqual(self.edit(board_project="Application", git_project="acme/moved").status, 200)

    def test_a_press_that_began_before_the_change_does_not_go_on_with_the_old_repo(self):
        from qa import release_flow
        original = release_flow._settle_left_behind
        changed = []

        def settle_then_change(request, release, host):
            original(request, release, host)
            changed.append(self.edit(git_project="acme/moved").status)          # nothing is in flight yet: it is made, between the press's start and its record
        release_flow._settle_left_behind = settle_then_change
        self.addCleanup(setattr, release_flow, "_settle_left_behind", original)
        self.press()
        self.assertEqual(changed, [200])
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("settings", row.reason.lower())
        self.assertEqual(self.git.created, [])
        self.assertIsNone(self.store().release_in_flight("App"))

    def test_the_approval_is_recorded_under_the_projects_one_lock(self):
        held = []
        store = self.store()
        original = store.record_approval

        def watching(**kw):
            held.append(self.registry.lock("alpha")._is_owned())
            return original(**kw)
        store.record_approval = watching
        self.press()
        self.assertEqual(held, [True])


class PageWordsTest(ReleaseCase):
    def open(self):
        self.client.get("/", RELEASE)
        self.fake.run_behind()
        return self.client.get("/", RELEASE).text

    def fail_release(self, state="failed"):
        self.press()
        row = self.rows()[0]
        self.store().set_release_state(row.id, state, "The tag's pipeline ended failed.", self.clock(), "https://git.example.test/p/1")

    def test_after_a_failed_release_on_a_commit_dev_still_runs_there_is_no_button_only_what_to_do(self):
        self.fail_release()
        text = re.sub(r"\s+", " ", self.open())
        self.assertNotIn("Create the release tag", text)
        self.assertIn("already released as <strong>v0.1.1</strong>", text)
        self.assertIn("retried on the git host", text)
        self.assertIn("needs a new commit on dev", text)

    def test_the_same_after_a_release_that_is_no_longer_followed(self):
        self.fail_release("not_known")
        text = re.sub(r"\s+", " ", self.open())
        self.assertNotIn("Create the release tag", text)
        self.assertIn("retried on the git host", text)

    def test_a_new_commit_on_dev_brings_the_button_back(self):
        self.fail_release()
        new = "e" * 40
        self.site.set("app", new, environment="dev")
        self.git.heads["app"] = Answer(value=new)
        self.git.on_main[("app", new)] = Answer(value=True)
        self.assertIn("Create the release tag", self.open())

    def test_a_live_release_is_not_changed_by_this(self):
        self.fail_release("live")
        self.assertIn("Create the release tag", self.open())

    def test_the_held_tab_says_both_ways_it_ends_from_the_start(self):
        self.git.create_answer = Answer(problem="no answer", unknown=True)
        self.git.create_makes_tag = False
        self.press()
        for words in (self.rows()[0].reason, re.sub(r"\s+", " ", self.open())):
            self.assertIn("shows", words)
            self.assertIn("minutes", words)
            self.assertIn("check", words.lower())
        self.fake.run_behind()
        again = self.rows()[0].reason
        self.assertIn("shows", again)
        self.assertIn("check", again.lower())

    def test_the_confirm_button_names_the_tag_as_the_sentence_does(self):
        registration, _ = self.registry.read_files("alpha")
        registration["releases"] = [dict(registration["releases"][0], unsettled=["no_harness_result"])]
        self.registry.commit("alpha", registration, None)
        first = self.press(version="0.1.1")
        self.assertIn("Release v0.1.1 anyway", first.text)
        self.assertIn("release v0.1.1 anyway", first.text.lower())

    def test_a_default_comment_follows_the_version_on_the_confirm_page_unless_he_edited_it(self):
        registration, _ = self.registry.read_files("alpha")
        registration["releases"] = [dict(registration["releases"][0], unsettled=["no_harness_result"])]
        self.registry.commit("alpha", registration, None)
        page = self.open()
        default = re.search(r"<textarea[^>]*>([^<]*)</textarea>", page).group(1)
        self.assertEqual(default, "Release v0.1.1.")
        first = self.press(version="0.2.0", comment=default)
        self.assertIn('name="comment" value="Release v0.2.0."', first.text)
        edited = self.press(version="0.2.0", comment="Mine: it fixes the login.")
        self.assertIn('name="comment" value="Mine: it fixes the login."', edited.text)


if __name__ == "__main__":
    unittest.main()
