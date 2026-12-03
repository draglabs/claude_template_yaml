import json
import re
import threading

import helpers  # noqa: F401
from qa.answer import Answer
from qa.githost import Pipeline, Tag, TagRead
from release_case import DEV, HEAD, OLD, OLD_RELEASE_HOST, QA, READ_TOKEN, RELEASE, RELEASE_TOKEN, TAB, PW_BOB, ReleaseCase


class PressTest(ReleaseCase):
    def test_a_press_runs_the_reads_then_the_one_write_in_order_and_tags(self):
        seen = []
        self.git.before_create = lambda: seen.append([(r.state, r.username, r.commit, r.version, r.tag_name) for r in self.rows()])
        self.quiet()
        response = self.press()
        self.assertEqual(response.status, 303)
        self.assertEqual([call[0] for call in self.git.release_calls], ["head", "on_branch", "tags", "tag", "create_tag"])
        # the approval was on the record, marked as being sent, before the write went
        self.assertEqual(seen, [[("sending", "alice", DEV, "0.1.1", "v0.1.1")]])
        (repo, name, commit, message, token), = self.git.created
        self.assertEqual((repo, name, commit, token), ("app", "v0.1.1", DEV, RELEASE_TOKEN))
        self.assertEqual(message, "Fixes.\n\nApproved by alice in the QA service.")
        self.assertEqual([r.state for r in self.rows()], ["tagged"])
        self.assertIn("Tagged v0.1.1", self.say())

    def test_the_status_of_dev_and_production_is_asked_fresh_at_a_press(self):
        token = self.csrf()
        self.site.calls.clear()
        self.press(csrf_token=token)
        self.assertEqual(sorted(self.site.calls), [("app", "dev"), ("app", "production")])

    def test_each_failed_check_refuses_in_one_sentence_sends_nothing_and_keeps_the_approval_as_refused(self):
        cases = {
            "Dev has moved since this page was drawn": dict(commit="f" * 40),
            "is not the next release": dict(version="0.3.0"),
            "not a version": dict(version="one"),
            "already exists": dict(version="0.1.0"),
            "comment": dict(comment="  "),
        }
        for words, over in cases.items():
            self.git.created.clear()
            self.press(**over)
            self.assertEqual(self.git.created, [], words)
            row = self.rows()[0]
            self.assertEqual(row.state, "refused", words)
            self.assertIn(words, row.reason)
        self.git.on_main[("app", DEV)] = Answer(value=False)
        self.press()
        self.assertEqual(self.git.created, [])
        self.assertIn("not on main", self.rows()[0].reason)
        self.assertEqual(len(self.rows()), len(cases) + 1)

    def test_a_commit_that_main_does_not_hold_is_refused_even_when_it_is_the_head(self):
        self.git.on_main[("app", DEV)] = Answer(value=False)
        self.press()
        self.assertEqual(self.git.created, [])

    def test_a_commit_dev_does_not_run_is_refused_and_dev_not_answering_is_not_a_commit(self):
        self.site.fail("app", "down", environment="dev")
        self.press()
        self.assertEqual(self.git.created, [])
        self.assertIn("not known", self.rows()[0].reason)

    def test_unsettled_things_ask_first_and_only_a_second_post_with_the_confirmation_goes_on(self):
        self.reregister({"unsettled": ["no_harness_result"]})
        first = self.press()
        self.assertEqual(first.status, 200)
        self.assertIn("harness result for this commit", first.text)
        self.assertEqual(self.git.created, [])
        self.assertEqual(self.rows()[0].state, "asked")
        self.assertIn('name="confirmed" value="no_harness_result"', first.text)
        second = self.press(confirm="yes", confirmed="no_harness_result")
        self.assertEqual(second.status, 303)
        self.assertEqual(len(self.git.created), 1)
        row = self.rows()[0]
        self.assertEqual((row.state, row.overridden, row.unsettled), ("tagged", ["no_harness_result"], ["no_harness_result"]))

    def test_what_became_unsettled_after_the_confirmation_was_drawn_is_asked_about_again_and_nothing_is_sent(self):
        self.reregister({"unsettled": ["no_harness_result", "dev_behind_main"]})
        first = self.press()
        self.assertIn('name="confirmed" value="no_harness_result"', first.text)
        self.git.heads["app"] = Answer(value="e" * 40)              # main has moved on: dev is now behind
        again = self.press(confirm="yes", confirmed="no_harness_result")
        self.assertEqual(again.status, 200)
        self.assertIn("What dev runs is not main", again.text)
        self.assertEqual(self.git.created, [])
        self.assertIn('name="confirmed" value="no_harness_result,dev_behind_main"', again.text)
        done = self.press(confirm="yes", confirmed="no_harness_result,dev_behind_main")
        self.assertEqual(done.status, 303)
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(self.rows()[0].overridden, ["no_harness_result", "dev_behind_main"])

    def reregister(self, change):
        """Re-registers the one release with a different tab."""
        from qa.registry import parse_registration  # noqa: F401
        registration, secrets = self.registry.read_files("alpha")
        registration["releases"] = [dict(TAB, **change)]
        self.registry.commit("alpha", registration, None)

    def test_a_non_presser_is_403_with_no_call_and_nothing_recorded(self):
        self.sign_in("bob", PW_BOB)
        token = self.csrf()
        self.quiet()
        self.site.calls.clear()
        response = self.press(csrf_token=token)
        self.assertEqual(response.status, 403)
        self.assertEqual((self.git.release_calls, self.git.created, self.site.calls, self.rows()), ([], [], [], []))

    def test_a_signed_out_post_is_refused_and_makes_no_call(self):
        token = self.csrf()
        self.client.post("/signout", RELEASE, {"csrf_token": token})
        self.quiet()
        response = self.client.post("/release/press", RELEASE, {"tab": "App", "version": "0.1.1", "comment": "x", "commit": DEV, "csrf_token": token})
        self.assertEqual(response.status, 403)
        self.assertEqual((self.git.release_calls, self.rows()), ([], []))

    def test_a_post_with_a_wrong_form_token_or_origin_is_refused(self):
        self.quiet()
        self.assertEqual(self.press(csrf_token="wrong").status, 403)
        response = self.client.post("/release/press", RELEASE, {"tab": "App", "csrf_token": self.csrf()}, origin="https://evil.example.test")
        self.assertEqual(response.status, 403)
        self.assertEqual(self.git.release_calls, [])

    def test_the_press_is_a_post_of_the_release_path_and_the_old_release_name_is_not_served(self):
        self.quiet()
        for path in ("/release/press", "/release/recheck"):
            self.assertEqual(self.client.get(path, QA).status, 405, path)      # a post only
        self.assertEqual(self.client.get("/release/other", QA).status, 404)
        self.assertEqual(self.client.get("/releases", QA).status, 404)
        for path in ("/", "/release", "/healthz", "/signin"):
            self.assertEqual(self.client.get(path, OLD_RELEASE_HOST).status, 404, path)
            self.assertEqual(self.client.get(path, OLD_RELEASE_HOST).body, b"", path)
        self.assertEqual(self.client.post("/release/press", OLD_RELEASE_HOST, {"tab": "App", "csrf_token": "x"}).status, 404)
        self.assertEqual((self.git.release_calls, self.rows()), ([], []))

    def test_one_sign_in_on_the_qa_host_serves_the_view_and_the_release_manager(self):
        jar_before = dict(self.client.jars.get(QA, {}))
        self.assertEqual(self.client.get("/release", QA).status, 200)
        self.assertEqual(self.client.get("/", QA).status, 200)
        self.assertEqual(dict(self.client.jars.get(QA, {})), jar_before)     # no second cookie was set on the way
        self.assertEqual(len(jar_before), 1)
        token = self.csrf()
        self.assertEqual(self.client.post("/release/press", QA, {"tab": "App", "version": "0.1.1", "comment": "x", "commit": DEV, "csrf_token": token}).status, 303)
        self.assertEqual(len(self.rows()), 1)
        self.client.jars.pop(QA)
        self.assertEqual(self.client.get("/release", QA).status, 303)      # signed out: to the sign-in
        self.assertEqual(self.client.get("/release", QA).header("Location"), "/signin")

    def test_a_press_redirects_back_to_the_release_page(self):
        response = self.press()
        self.assertEqual(response.status, 303)
        self.assertTrue(response.header("Location").startswith("/release#"), response.header("Location"))

    def test_a_second_press_while_one_is_in_flight_is_refused_and_kept_as_refused(self):
        self.press()
        self.git.created.clear()
        self.press(version="0.1.2")
        self.assertEqual(self.git.created, [])
        states = [r.state for r in self.rows()]
        self.assertEqual(states, ["refused", "tagged"])
        self.assertIn("on its way", self.rows()[0].reason)

    def test_two_presses_at_once_create_one_tag(self):
        gate = threading.Event()
        self.git.before_create = lambda: gate.wait(0.3)
        tokens = [self.csrf(), self.csrf()]
        results = []
        threads = [threading.Thread(target=lambda t=t: results.append(self.client_for().post("/release/press", RELEASE, {
            "tab": "App", "version": "0.1.1", "comment": "c", "commit": DEV, "csrf_token": t}).status)) for t in tokens]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(sorted(r.state for r in self.rows()), ["refused", "tagged"])

    def client_for(self):
        return self.client


class NoTokenTest(ReleaseCase):
    tokens = None

    def test_there_is_no_button_and_the_sentence_says_so_and_a_forged_post_makes_no_call(self):
        text = self.client.get("/release", RELEASE).text
        self.assertIn("No release token is set", text)
        self.assertNotIn("Create the release tag", text)
        self.quiet()
        self.site.calls.clear()
        self.press()
        self.assertEqual((self.git.release_calls, self.git.created, self.site.calls), ([], [], []))
        self.assertEqual([r.state for r in self.rows()], ["refused"])
        self.assertIn("No release token", self.rows()[0].reason)


class LostAnswerTest(ReleaseCase):
    def lose(self, makes_tag):
        self.git.create_answer = Answer(problem="the git host did not answer in time", unknown=True)
        self.git.create_makes_tag = makes_tag

    def test_a_timeout_with_the_tag_found_afterwards_is_tagged_and_one_create(self):
        self.lose(True)
        self.press()
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(self.rows()[0].state, "tagged")

    def test_a_timeout_with_no_tag_is_unconfirmed_and_never_sent_again(self):
        self.lose(False)
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "unconfirmed")
        self.assertIn("not known whether v0.1.1 was created", row.reason)
        self.assertIn("not known", self.say())
        self.git.create_answer = None
        for _ in range(3):
            self.press(version="0.1.1")
            self.press(version="0.1.2")
            self.fake.run_behind()
            self.fake.run_later()
            self.say()
        self.assertEqual(len(self.git.created), 1)
        self.assertEqual(self.rows()[-1].state, "unconfirmed")
        self.assertNotIn("Create the release tag", self.say())

    def test_it_settles_at_the_next_read_when_the_tag_shows(self):
        self.lose(False)
        self.press()
        self.git.tag_table["app"]["v0.1.1"] = Tag("v0.1.1", DEV)
        self.fake.run_behind()
        self.fake.run_later()
        self.assertEqual(self.rows()[-1].state, "tagged")
        self.assertEqual(len(self.git.created), 1)

    def test_a_tag_that_shows_on_another_commit_is_refused_loudly(self):
        self.lose(False)
        self.press()
        self.git.tag_table["app"]["v0.1.1"] = Tag("v0.1.1", OLD)
        self.fake.run_behind()
        self.fake.run_later()
        self.assertEqual(self.rows()[-1].state, "refused")
        self.assertIn("another commit", self.rows()[-1].reason)

    def test_a_refusal_by_the_host_is_a_refusal_with_its_words_and_no_token(self):
        self.git.create_answer = Answer(problem="Tag exists; %s and %s" % (RELEASE_TOKEN, READ_TOKEN), status=400)
        self.git.create_makes_tag = False
        self.press()
        row = self.rows()[0]
        self.assertEqual(row.state, "refused")
        self.assertIn("Tag exists", row.reason)
        for token in (RELEASE_TOKEN, READ_TOKEN):
            self.assertNotIn(token, row.reason)
            self.assertNotIn(token, self.say())

    def test_a_crash_after_the_mark_is_settled_by_reading_the_tag_and_an_approved_one_is_refused(self):
        store = self.store()
        approved = store.record_approval(tab="App", username="alice", now=1.0, commit=DEV, version="0.1.1", tag_name="v0.1.1",
                                         comment="c", unsettled=[], overridden=[])
        self.press(version="0.1.1")
        self.assertEqual(store.release_approval(approved.id).state, "refused")
        self.assertIn("before anything was sent", store.release_approval(approved.id).reason)
        self.assertEqual(self.git.created[0][1], "v0.1.1")


class FollowTest(ReleaseCase):
    def test_tagged_then_deploying_then_live_only_on_a_current_answer_with_the_commit(self):
        self.press()
        self.git.set_pipelines("app", "v0.1.1", Pipeline(1, DEV, "running", "https://git.example.test/p/1"))
        self.fake.run_behind()
        self.assertEqual(self.rows()[0].state, "deploying")
        self.site.set("app", OLD, environment="production", version="v0.1.1")          # right version, another commit
        self.fake.run_later()
        self.assertEqual(self.rows()[0].state, "deploying")
        self.site.fail("app", "down", environment="production")
        self.fake.run_later()
        self.assertEqual(self.rows()[0].state, "deploying")
        self.site.set("app", DEV, environment="production", version="v0.1.1")
        self.fake.run_later()
        self.assertEqual(self.rows()[0].state, "live")
        self.assertIn("This commit is live as", self.say())             # dev still runs it: no button that could only be refused

    def test_a_failed_pipeline_is_failed_with_the_link_and_frees_the_tab(self):
        self.press()
        self.git.set_pipelines("app", "v0.1.1", Pipeline(1, DEV, "failed", "https://git.example.test/p/1"))
        self.fake.run_behind()
        row = self.rows()[0]
        self.assertEqual((row.state, row.pipeline_url), ("failed", "https://git.example.test/p/1"))
        self.assertIn("https://git.example.test/p/1", self.say())

    def test_following_is_bounded(self):
        self.press()
        self.fake.run_behind()
        self.clock.forward(3 * 3600)
        self.fake.run_later()
        self.assertEqual(self.rows()[0].state, "not_known")
        self.assertIn("look at the pipeline", self.rows()[0].reason)

    def test_a_follow_is_asked_for_again_only_while_a_release_is_in_flight(self):
        self.press()
        self.fake.run_behind()
        self.assertEqual(len(self.fake.delayed), 1)
        self.git.set_pipelines("app", "v0.1.1", Pipeline(1, DEV, "failed", ""))
        self.fake.run_later()
        self.assertEqual(self.fake.delayed, [])


class HeldTooLongTest(ReleaseCase):
    def test_a_release_held_as_unconfirmed_is_no_longer_asked_about_off_a_page_after_the_bound_but_the_hold_stays(self):
        self.git.create_answer = Answer(problem="did not answer in time", unknown=True)
        self.git.create_makes_tag = False
        self.press()
        self.fake.run_behind()
        self.assertEqual(len(self.fake.delayed), 1)
        self.clock.forward(3 * 3600)
        self.fake.run_later()
        self.assertEqual(self.fake.delayed, [])
        self.assertEqual(self.rows()[0].state, "unconfirmed")
        self.client.get("/release", RELEASE)                       # opening the page still settles it
        self.git.tag_table["app"]["v0.1.1"] = Tag("v0.1.1", DEV)
        self.fake.run_behind()
        self.assertEqual(self.rows()[0].state, "tagged")
