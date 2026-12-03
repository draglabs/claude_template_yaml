import unittest

import helpers  # noqa: F401
from qa import statuses
from qa.appsite import Status
from qa.store import StatusRow

SHA, SHA2 = "0123456789abcdef0123456789abcdef01234567", "fedcba9876543210fedcba9876543210fedcba98"


def row(sha=SHA, at=100.0, problem="", tried=None, env="dev"):
    status = Status("app", env, sha, "2026-12-02T21:14:00Z", "2026-12-03T06:40:00Z", None if env == "dev" else "v1")
    return StatusRow(status.to_json() if sha else None, at if sha else None, problem, tried if tried is not None else at)


class SeenTest(unittest.TestCase):
    def test_an_app_with_an_address_that_answered_shows_its_answer(self):
        seen = statuses.seen(True, row(), None)
        self.assertEqual((seen.state, seen.status.commit, seen.at), (statuses.ANSWERING, SHA, 100.0))
        self.assertTrue(seen.current)

    def test_what_the_app_answers_wins_over_what_was_posted(self):
        seen = statuses.seen(True, row(SHA), row(SHA2, at=500.0))
        self.assertEqual(seen.status.commit, SHA)
        self.assertEqual(seen.state, statuses.ANSWERING)

    def test_an_app_that_does_not_answer_is_not_answering_with_when_it_last_did_and_what_it_said_then(self):
        seen = statuses.seen(True, row(SHA, at=100.0, problem="it did not answer in time", tried=900.0), None)
        self.assertEqual(seen.state, statuses.NOT_ANSWERING)
        self.assertFalse(seen.current)
        self.assertEqual((seen.status.commit, seen.at, seen.problem, seen.tried_at), (SHA, 100.0, "it did not answer in time", 900.0))

    def test_a_post_is_never_shown_as_current_for_an_app_that_has_an_address_and_does_not_answer(self):
        seen = statuses.seen(True, row(SHA, at=100.0, problem="down", tried=900.0), row(SHA2, at=800.0))
        self.assertEqual(seen.state, statuses.NOT_ANSWERING)
        self.assertEqual(seen.status.commit, SHA)           # the last answer, not the post

    def test_an_app_that_never_answered_has_no_status_at_all(self):
        seen = statuses.seen(True, row(None, problem="down", tried=900.0), row(SHA2))
        self.assertEqual((seen.state, seen.status), (statuses.NOT_ANSWERING, None))

    def test_an_app_with_an_address_that_has_not_been_asked_yet_says_so(self):
        seen = statuses.seen(True, None, None)
        self.assertEqual((seen.state, seen.status), (statuses.NOT_ASKED, None))

    def test_an_app_with_no_address_shows_what_was_posted_and_when(self):
        seen = statuses.seen(False, None, row(SHA2, at=700.0))
        self.assertEqual((seen.state, seen.status.commit, seen.at), (statuses.POSTED, SHA2, 700.0))
        self.assertTrue(seen.current)

    def test_an_app_with_no_address_and_nothing_posted_says_so(self):
        self.assertEqual(statuses.seen(False, None, None).state, statuses.NOTHING_POSTED)

    def test_a_kept_status_that_cannot_be_read_is_not_shown_and_is_said(self):
        bad = StatusRow("{not json", 100.0, "", 100.0)
        seen = statuses.seen(True, bad, None)
        self.assertEqual((seen.state, seen.status), (statuses.NOT_ANSWERING, None))
        self.assertIn("could not be read", seen.problem)
        self.assertEqual(statuses.seen(False, None, bad).state, statuses.NOTHING_POSTED)


if __name__ == "__main__":
    unittest.main()
