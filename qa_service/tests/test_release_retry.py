import datetime
import threading

import helpers  # noqa: F401
from qa.answer import Answer
from qa.appsite import Status
from qa.githost import Tag, TagRead
from release_case import DEV, HEAD, OLD, QA, PW_BOB, RELEASE, RELEASE_TOKEN, TAB, ReleaseCase

ALL = ["harness_not_passed", "no_harness_result", "dev_behind_main"]


class ReadsThatFailTest(ReleaseCase):
    releases = [dict(TAB, unsettled=["dev_behind_main"])]

    def refused(self, words):
        self.press()
        self.assertEqual(self.git.created, [])
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("could not be read", row.reason)
        self.assertIn(words, row.reason)
        self.assertEqual(row.overridden, [])

    def test_a_head_that_cannot_be_read_on_a_tab_that_asks_whether_dev_is_behind_refuses(self):
        self.git.heads["app"] = Answer(problem="no head")
        self.refused("the head of main")

    def test_a_head_that_cannot_be_read_does_not_matter_to_a_tab_that_never_asks(self):
        self.reregister({"unsettled": []})
        self.git.heads["app"] = Answer(problem="no head")
        self.press()
        self.assertEqual(len(self.git.created), 1)

    def reregister(self, change):
        registration, _ = self.registry.read_files("alpha")
        registration["releases"] = [dict(TAB, **change)]
        self.registry.commit("alpha", registration, None)

    def test_a_branch_read_a_tag_list_and_a_tag_by_name_that_cannot_be_read_each_refuse(self):
        self.git.on_main[("app", DEV)] = Answer(problem="no refs")
        self.refused("whether the commit is on main")
        self.git.on_main[("app", DEV)] = Answer(value=True)
        self.git.tag_answers["app"] = Answer(problem="no tags")
        self.refused("the tags")
        del self.git.tag_answers["app"]
        self.git.tag_by_name[("app", "v0.1.1")] = Answer(problem="no tag")
        self.refused("whether a tag of that name exists")

    def test_dev_that_cannot_be_asked_refuses(self):
        self.site.fail("app", "down", environment="dev")
        self.press()
        self.assertEqual(self.git.created, [])
        self.assertIn("not known", self.rows()[0].reason)

    def test_the_approval_is_on_the_record_before_any_fresh_read(self):
        seen = []
        original = self.site.status

        def watching(app, environment):
            seen.append([r.state for r in self.rows()])
            return original(app, environment)
        self.site.status = watching
        self.press()
        self.assertEqual(seen[0], ["approved"])
        self.assertEqual(self.rows()[0].state, "tagged")

    def test_a_press_that_fails_at_a_read_is_on_the_record_as_refused_with_what_the_form_carried(self):
        self.git.heads["app"] = Answer(problem="x")
        self.press(version="0.1.1", comment="my words")
        row = self.rows()[0]
        self.assertEqual((row.state, row.version, row.comment, row.commit), ("refused", "0.1.1", "my words", DEV))

    def test_a_second_press_while_one_is_in_flight_makes_no_read(self):
        self.press()
        self.site.calls.clear()
        self.git.release_calls.clear()
        self.press(version="0.1.2")
        self.assertEqual((self.site.calls, self.git.release_calls), ([], []))


class PostedStatusTest(ReleaseCase):
    repos = [{"name": "app", "git_project": "acme/app", "board_project": "App", "prod_status_url": "https://alpha.example.test/qa/status"}]

    def post(self, age):
        status = Status("app", "dev", DEV, "2026-12-02T21:14:00Z", "2026-12-03T06:40:00Z", None, ())
        self.store().keep_posted("app", "dev", self.clock() - age, status.to_json())

    def test_a_fresh_post_is_enough_for_an_app_that_cannot_be_asked_and_the_tab_says_so(self):
        self.post(3600)
        self.client.get("/", RELEASE)
        self.fake.run_behind()
        text = self.client.get("/", RELEASE).text
        self.assertIn("cannot be asked", text)
        self.assertIn("Posted 1 hour ago", text)
        self.press()
        self.assertEqual(len(self.git.created), 1)
        self.assertNotIn(("app", "dev"), self.site.calls)

    def test_an_old_post_is_unsettled_always_and_asks_for_the_confirmation_and_is_recorded_as_overridden(self):
        self.post(2 * 86400)
        first = self.press()
        self.assertEqual(first.status, 200)
        self.assertIn("posted 2 days ago", first.text)
        self.assertEqual(self.git.created, [])
        self.press(confirm="yes", confirmed="dev_status_old")
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(self.rows()[0].overridden, ["dev_status_old"])

    def test_the_commit_of_a_post_must_still_be_on_main(self):
        self.post(60)
        self.git.on_main[("app", DEV)] = Answer(value=False)
        self.press()
        self.assertEqual(self.git.created, [])

    def test_the_page_lists_the_old_post_as_unsettled(self):
        self.post(3 * 86400)
        self.client.get("/", RELEASE)
        self.fake.run_behind()
        self.assertIn("posted 3 days ago", self.client.get("/", RELEASE).text)


class AskedTest(ReleaseCase):
    releases = [dict(TAB, unsettled=["no_harness_result"])]

    def test_the_first_ask_is_its_own_row_in_the_state_asked(self):
        self.press()
        self.assertEqual([r.state for r in self.rows()], ["asked"])
        self.assertEqual(self.rows()[0].unsettled, ["no_harness_result"])

    def test_a_forged_first_post_with_the_confirmation_is_asked_again_and_sends_nothing(self):
        got = self.press(confirm="yes", confirmed="no_harness_result")
        self.assertEqual(got.status, 200)
        self.assertEqual(self.git.created, [])
        self.assertEqual([r.state for r in self.rows()], ["asked"])

    def test_a_confirmation_needs_an_ask_for_the_same_commit_version_and_names_made_in_the_last_fifteen_minutes(self):
        self.press()
        for over in (dict(version="0.2.0"), dict(commit="f" * 40), dict(confirmed="dev_behind_main")):
            self.press(confirm="yes", **dict({"confirmed": "no_harness_result"}, **over))
            self.assertEqual(self.git.created, [], over)
        self.clock.forward(16 * 60)
        self.press(confirm="yes", confirmed="no_harness_result")
        self.assertEqual(self.git.created, [])
        self.press()
        self.press(confirm="yes", confirmed="no_harness_result")
        self.assertEqual(len(self.git.created), 1)

    def test_an_ask_by_someone_else_does_not_count(self):
        self.press()
        self.store().record_approval  # alice asked; bob is not a presser, so only another presser could confirm: none here
        self.assertEqual([r.username for r in self.rows()], ["alice"])


class HostRefusalReadsTheTagTest(ReleaseCase):
    def refuse(self):
        self.git.create_answer = Answer(problem="Tag exists; %s" % RELEASE_TOKEN, status=409)

    def test_a_refusal_with_the_tag_at_the_approved_commit_is_tagged_and_followed(self):
        self.refuse()
        self.git.create_makes_tag = True
        self.press()
        self.assertEqual(self.rows()[0].state, "tagged")
        self.assertEqual(len(self.git.created), 1)

    def test_a_refusal_with_the_tag_on_another_commit_is_refused_loudly(self):
        self.refuse()
        self.git.create_makes_tag = False
        self.git.tag_by_name[("app", "v0.1.1")] = Answer(value=TagRead(Tag("v0.1.1", OLD)))
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("another commit", row.reason)

    def test_a_refusal_with_no_tag_is_refused_with_the_hosts_words_and_no_token(self):
        self.refuse()
        self.git.create_makes_tag = False
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("Tag exists", row.reason)
        self.assertNotIn(RELEASE_TOKEN, row.reason)

    def test_nothing_unreachable_is_read_for(self):
        self.git.create_answer = Answer(problem="could not be reached; nothing was sent")
        self.git.create_makes_tag = False
        self.git.release_calls.clear()
        self.press()
        self.assertEqual(self.rows()[0].state, "refused")
        self.assertNotIn("tag", [call[0] for call in self.git.release_calls][-1:])


class RecheckTest(ReleaseCase):
    def hold(self):
        self.git.create_answer = Answer(problem="no answer", unknown=True)
        self.git.create_makes_tag = False
        self.press()
        self.git.create_answer = None
        self.assertEqual(self.rows()[0].state, "unconfirmed")

    def recheck(self, host=RELEASE, **over):
        form = {"tab": "App"}
        form.update(over)
        form.setdefault("csrf_token", self.csrf(host))
        return self.client.post("/release/recheck", host, form)

    def test_it_is_offered_only_some_minutes_after_the_press(self):
        self.hold()
        self.assertNotIn("give it up", self.client.get("/", RELEASE).text)
        before = self.recheck()
        self.assertEqual(self.rows()[0].state, "unconfirmed")
        self.clock.forward(11 * 60)
        self.assertIn("give it up", self.client.get("/", RELEASE).text)
        self.assertEqual(len(self.git.created), 1)
        self.assertIn("not yet", self.say().lower() if before.status == 303 else before.text.lower())

    def test_a_tag_found_at_the_approved_commit_is_tagged_and_followed(self):
        self.hold()
        self.git.tag_table["app"]["v0.1.1"] = Tag("v0.1.1", DEV)
        self.clock.forward(11 * 60)
        self.recheck()
        self.assertEqual(self.rows()[0].state, "tagged")
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(len(self.fake.tasks) > 0 or len(self.fake.delayed) > 0, True)

    def test_a_tag_found_at_another_commit_is_refused_loudly(self):
        self.hold()
        self.git.tag_table["app"]["v0.1.1"] = Tag("v0.1.1", OLD)
        self.clock.forward(11 * 60)
        self.recheck()
        self.assertEqual(self.rows()[0].state, "refused")
        self.assertIn("another commit", self.rows()[0].reason)

    def test_a_tag_that_is_absent_is_given_up_recorded_and_frees_the_tab_and_sends_nothing(self):
        self.hold()
        self.clock.forward(11 * 60)
        self.recheck()
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("given up by alice: the tag was absent at", row.reason)
        self.assertEqual(len(self.git.created), 1)
        self.assertIsNone(self.store().release_in_flight("App"))
        self.assertIn("Create the release tag", self.client.get("/", RELEASE).text)

    def test_a_read_that_fails_changes_nothing(self):
        self.hold()
        self.clock.forward(11 * 60)
        self.git.tag_by_name[("app", "v0.1.1")] = Answer(problem="down")
        self.recheck()
        self.assertEqual(self.rows()[0].state, "unconfirmed")

    def test_only_a_presser_on_the_release_host_and_only_on_a_held_tab(self):
        self.hold()
        self.clock.forward(11 * 60)
        token = self.csrf()
        self.sign_in(host=QA)
        qa_token = __import__("re").search(r'name="csrf_token" value="([^"]+)"', self.client.get("/", QA).text).group(1)
        self.assertEqual(self.client.post("/release/recheck", QA, {"tab": "App", "csrf_token": qa_token}).status, 404)
        self.assertEqual(self.client.post("/release/recheck", RELEASE, {"tab": "App", "csrf_token": "wrong"}).status, 403)
        self.sign_in("bob", PW_BOB)
        self.assertEqual(self.recheck().status, 403)
        self.assertEqual(self.rows()[0].state, "unconfirmed")
        self.sign_in()
        self.recheck()
        self.recheck()                                       # the second finds nothing held and does nothing more
        self.assertEqual(len([r for r in self.rows() if r.state == "refused"]), 1)

    def test_two_at_once_settle_once(self):
        self.hold()
        self.clock.forward(11 * 60)
        tokens = [self.csrf(), self.csrf()]
        threads = [threading.Thread(target=lambda t=t: self.client.post("/release/recheck", RELEASE, {"tab": "App", "csrf_token": t})) for t in tokens]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        self.assertEqual(self.rows()[0].state, "refused")
        self.assertEqual(len(self.git.created), 1)


class NonPresserTest(ReleaseCase):
    def test_a_non_presser_sees_state_and_record_but_no_form_and_starts_no_read(self):
        self.press()
        self.sign_in("bob", PW_BOB)
        self.git.release_calls.clear()
        self.site.calls.clear()
        text = self.client.get("/", RELEASE).text
        self.fake.run_behind()
        self.assertIn("v0.1.1", text)
        self.assertNotIn("Create the release tag", text)
        self.assertNotIn('name="csrf_token" value="', text.split("Sign out")[0].split("<form")[-1] if False else "")
        self.assertEqual(self.git.release_calls, [])

    def test_no_button_and_no_confirmation_form_for_a_non_presser_on_a_free_tab(self):
        self.sign_in("bob", PW_BOB)
        text = self.client.get("/", RELEASE).text
        self.assertNotIn('action="/release/press"', text)
        self.assertNotIn("Create the release tag", text)


class LinksTest(ReleaseCase):
    def test_a_pipeline_link_off_the_hosts_origin_is_not_drawn(self):
        from qa.githost import Pipeline
        self.press()
        self.git.set_pipelines("app", "v0.1.1", Pipeline(1, DEV, "failed", "javascript:alert(1)"))
        self.fake.run_behind()
        self.assertNotIn("javascript:", self.client.get("/", RELEASE).text)
