import unittest

import helpers  # noqa: F401
from qa import statuses
from qa.answer import Answer
from qa.appsite import Status
from qa.githost import Pipeline, Tag, TagRead
from qa.release_follow import FOLLOW_MAX_S, Approval, next_move

SHA = "a" * 40
OTHER = "b" * 40
URL = "https://git.example.test/p/9"


def approval(state="tagged", **changes):
    base = dict(state=state, commit=SHA, tag_name="v1.0.1", version="1.0.1", tagged_at=1000.0)
    base.update(changes)
    return Approval(**base)


def prod(commit=SHA, version="v1.0.1", current=True):
    status = Status("app", "production", commit, "2026-12-03T06:40:00Z", "2026-12-03T06:40:00Z", version)
    return statuses.Seen(statuses.ANSWERING if current else statuses.NOT_ANSWERING, status, 1.0)


def pipes(*items):
    return Answer(value=tuple(Pipeline(i, sha, status, URL + str(i)) for i, sha, status in items))


def move(a=None, pipelines=None, seen=None, tag=None, now=1100.0):
    return next_move(a or approval(), tag, pipelines if pipelines is not None else pipes(), seen or prod(current=False), now)


class FollowTest(unittest.TestCase):
    def test_tagged_with_no_pipeline_yet_stays_tagged(self):
        self.assertEqual(move().state, "tagged")

    def test_a_running_or_pending_pipeline_is_deploying(self):
        for status in ("running", "pending", "created", "waiting_for_resource", "preparing"):
            self.assertEqual(move(pipelines=pipes((3, SHA, status))).state, "deploying", status)

    def test_live_only_when_production_answers_now_with_the_commit(self):
        self.assertEqual(move(seen=prod()).state, "live")
        self.assertEqual(move(approval("deploying"), seen=prod()).state, "live")
        self.assertEqual(move(seen=prod(version="1.0.1")).state, "live")
        for seen in (prod(commit=OTHER), prod(current=False), prod(version="v0.9.0")):
            self.assertNotEqual(move(pipelines=pipes((3, SHA, "success")), seen=seen).state, "live")

    def test_a_pipeline_that_succeeded_is_still_deploying_until_production_says_so(self):
        got = move(pipelines=pipes((3, SHA, "success")))
        self.assertEqual(got.state, "deploying")
        self.assertIn("production has not answered", got.reason)

    def test_a_failed_or_cancelled_pipeline_is_failed_with_its_link(self):
        for status in ("failed", "canceled", "skipped"):
            got = move(pipelines=pipes((3, SHA, status)))
            self.assertEqual((got.state, got.url), ("failed", URL + "3"), status)

    def test_the_newest_pipeline_by_id_decides_and_one_for_another_commit_is_ignored(self):
        self.assertEqual(move(pipelines=pipes((2, SHA, "failed"), (5, SHA, "running"))).state, "deploying")
        self.assertEqual(move(pipelines=pipes((9, OTHER, "failed"), (2, SHA, "running"))).state, "deploying")
        self.assertEqual(move(pipelines=pipes((9, OTHER, "failed"))).state, "tagged")

    def test_a_pipeline_that_cannot_be_read_changes_nothing(self):
        got = move(approval("deploying"), pipelines=Answer(problem="no"))
        self.assertEqual(got.state, "deploying")
        self.assertIn("could not be read", got.reason)

    def test_following_stops_at_the_bound_and_says_to_look_at_the_pipeline(self):
        got = move(pipelines=pipes((3, SHA, "running")), now=1000.0 + FOLLOW_MAX_S + 1)
        self.assertEqual(got.state, "not_known")
        self.assertIn("look at the pipeline", got.reason)
        self.assertEqual(got.url, URL + "3")

    def test_a_press_whose_answer_was_lost_is_settled_by_reading_the_tag(self):
        there = Answer(value=TagRead(Tag("v1.0.1", SHA)))
        self.assertEqual(move(approval("unconfirmed"), tag=there).state, "tagged")
        self.assertEqual(move(approval("sending"), tag=there).state, "tagged")
        absent = Answer(value=TagRead(None))
        self.assertEqual(move(approval("sending"), tag=absent).state, "unconfirmed")
        self.assertEqual(move(approval("unconfirmed"), tag=absent).state, "unconfirmed")
        other = Answer(value=TagRead(Tag("v1.0.1", OTHER)))
        got = move(approval("unconfirmed"), tag=other)
        self.assertEqual(got.state, "refused")
        self.assertIn("another commit", got.reason)
        self.assertEqual(move(approval("unconfirmed"), tag=Answer(problem="x")).state, "unconfirmed")

    def test_an_approval_that_was_never_sent_is_refused_not_held(self):
        got = move(approval("approved"))
        self.assertEqual(got.state, "refused")
        self.assertIn("before anything was sent", got.reason)

    def test_final_states_do_not_move(self):
        for state in ("live", "failed", "refused", "not_known"):
            self.assertEqual(move(approval(state), seen=prod()).state, state)


if __name__ == "__main__":
    unittest.main()
