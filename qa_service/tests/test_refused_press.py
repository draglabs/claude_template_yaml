"""W-J11: a press that left no record (the board refused its update, or its read of the ticket failed), repeated on the same ticket and
of the same kind inside the refused-press floor, is answered from the last refusal, with how old it is, and makes no board call. Through
the WSGI app against the fake board on the fake clock. Every value is made up; nothing opens a connection and nothing sleeps."""
import dataclasses
import os
import sys
import unittest

from test_pressed_page import PressedCase
from qa import fresh, refusals
from qa.answer import Answer
from qa.fakes.board import UPDATE_ONLY
from qa.services import PagePeriods

TRY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "try")
LOCKED = "updating the ticket could not be done: the board answered HTTP 422: ticket is locked"
UNREAD = "reading the ticket could not be done: the board did not answer in time"


class RefusedCase(PressedCase):
    def setUp(self):
        super().setUp()
        self.page()
        self.fake.run_behind()
        self.board.calls.clear()
        self.accepting = self.board.update_issue

    def refuse(self, status=422):
        """The board refuses every update with `status`; each refusal is a call it counts."""
        def refused(issue_id, **fields):
            self.board.calls.append(("update_issue", (issue_id,)))
            return Answer(problem=LOCKED, status=status)
        self.board.update_issue = refused

    def accept(self):
        self.board.update_issue = self.accepting

    def updates(self):
        return self.board.count("update_issue")

    def press_now(self, ticket="id-1", kind="complete", client=None, **fields):
        """A post of the press as the page drawn now carries it, without opening the page again (an open reads the board)."""
        return self.post("/press", client=client, ticket=ticket, kind=kind, inplace=True, **fields).text

    def floored_words(self, text):
        return "so it was not asked again now" in text


class BurstTest(RefusedCase):
    def test_twenty_refused_presses_in_a_burst_cost_the_board_two_presses_not_twenty(self):
        self.refuse()
        answers = []
        for _ in range(20):
            answers.append(self.press_now())
            self.clock.forward(0.05)
        # The first press's ids are the ones kept from the board: refused over an id, they are dropped and the second press looks them up
        # (so it may be another request); refused again with the ids just looked up, it is remembered. The 18 after cost nothing.
        self.assertEqual(self.updates(), 2)
        self.assertLessEqual(len(self.board.calls), 9)
        self.assertFalse(any(self.floored_words(one) for one in answers[:2]))
        self.assertTrue(all(self.floored_words(one) for one in answers[2:]))
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))          # no record, as before

    def test_a_refusal_with_no_id_in_doubt_is_remembered_at_once(self):
        self.board.problems["update_issue"] = LOCKED                # no status: not a refusal about an id
        self.assertFalse(self.floored_words(self.press_now()))
        calls = len(self.board.calls)
        for _ in range(19):
            self.assertTrue(self.floored_words(self.press_now()))
        self.assertEqual(len(self.board.calls), calls)
        self.assertEqual(self.board.count("update_issue"), 1)


class WordsTest(RefusedCase):
    def test_the_second_press_says_the_last_refusal_how_old_it_is_and_that_pressing_again_soon_asks_again(self):
        self.board.problems["update_issue"] = LOCKED
        first = self.press_now()
        self.clock.forward(2)
        second = self.place(self.press_now())
        self.assertIn("ticket is locked", second)
        self.assertIn("Nothing was sent", second)
        self.assertIn("The board refused this press 2 seconds ago, so it was not asked again now; pressing again in a moment asks it again.",
                      second)
        self.assertIn("ticket is locked", first)

    def test_an_age_under_a_second_and_of_one_second(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.assertIn("refused this press less than a second ago", self.place(self.press_now()))
        self.clock.forward(1)
        self.assertIn("refused this press 1 second ago", self.place(self.press_now()))

    def test_the_replay_does_not_promise_a_lookup_it_did_not_make(self):
        self.refuse()
        self.press_now()
        self.press_now()                                           # the ids just looked up: remembered
        third = self.place(self.press_now())
        self.assertTrue(self.floored_words(third))
        self.assertNotIn("looked up again at the next press", third)

    def test_a_read_that_failed_is_remembered_too(self):
        self.board.problems["issue"] = UNREAD
        self.assertIn("Nothing was sent", self.press_now())
        reads = self.board.count("issue")
        second = self.place(self.press_now())
        self.assertIn("The board could not be read for this press less than a second ago, so it was not asked again now", second)
        self.assertIn("did not answer in time", second)
        self.assertEqual(self.board.count("issue"), reads)


class FloorTest(RefusedCase):
    def test_after_the_floor_the_press_reads_and_writes_as_today_and_lands(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(fresh.REFUSED_FLOOR_S - 0.1)
        self.assertTrue(self.floored_words(self.press_now()))
        del self.board.problems["update_issue"]
        self.clock.forward(0.1)
        landed = self.press_now()
        self.assertIn("posted on ACM-1", landed)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")

    def test_a_different_kind_on_the_same_ticket_inside_the_floor_goes_to_the_board(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now("id-2", "accept")
        before = self.board.count("update_issue")
        self.assertFalse(self.floored_words(self.press_now("id-2", "accept_keep", keep_flag="yes")))
        self.assertEqual(self.board.count("update_issue"), before + 1)
        self.assertTrue(self.floored_words(self.press_now("id-2", "accept")))

    def test_another_ticket_inside_the_floor_goes_to_the_board(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now("id-1", "complete")
        self.assertFalse(self.floored_words(self.press_now("id-2", "accept")))
        self.assertEqual(self.board.count("update_issue"), 2)

    def test_two_pressers_share_it(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        carol = self.sign_in("carol")
        self.assertTrue(self.floored_words(self.press_now(client=carol)))
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_viewer_s_post_is_refused_before_it_and_uses_nothing(self):
        self.board.problems["update_issue"] = LOCKED
        bob = self.sign_in("bob")
        self.post("/press", client=bob, ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(self.board.calls, [])
        self.assertFalse(self.floored_words(self.press_now()))     # alice's first press still goes to the board

    def test_a_refusal_then_a_press_that_lands_then_another_press_is_never_answered_from_the_refusal(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(fresh.REFUSED_FLOOR_S)
        del self.board.problems["update_issue"]
        carol = self.sign_in("carol")
        self.assertIn("posted on ACM-1", self.press_now(client=carol))
        self.assertEqual(self.app.refusals.size(), 0)               # dropped when the press left its record
        third = self.press_now()
        self.assertFalse(self.floored_words(third))
        self.assertIn("has already been pressed", third)

    def test_a_press_that_was_answered_held_drops_the_memory_too(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(fresh.REFUSED_FLOOR_S)
        del self.board.problems["update_issue"]
        self.board.answer_lost["update_issue"] = UPDATE_ONLY
        self.press_now()
        self.assertIsNotNone(self.registry_store().live_press("id-1", "1"))
        self.assertEqual(self.app.refusals.size(), 0)

    def test_a_floored_press_marks_no_change(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        changes = dict(self.app.refresher._changes)
        self.press_now()
        self.assertEqual(self.app.refresher._changes, changes)

    def test_the_typed_note_of_a_floored_press_is_kept_as_a_draft(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.press_now(note="kept all the same")
        self.assertEqual([one.body for one in self.registry_store().drafts_of("alice")], ["kept all the same"])

    def test_with_short_periods_the_floor_shortens(self):
        periods = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300,), refused_floor_ms=1000)
        services = dataclasses.replace(self.fake.services, page_periods=periods)
        self.app.services = services
        self.app.refresher._services = services
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(0.9)
        self.assertTrue(self.floored_words(self.press_now()))
        self.clock.forward(0.1)
        self.assertFalse(self.floored_words(self.press_now()))

    def test_the_try_harness_shortens_it(self):
        sys.path.insert(0, TRY_DIR)
        try:
            import tryserve
        finally:
            sys.path.remove(TRY_DIR)
        self.assertLess(tryserve.SHORT_PERIODS["refused_floor_ms"], fresh.REFUSED_FLOOR_S * 1000)
        self.assertEqual(fresh.refused_floor_s(PagePeriods(**tryserve.SHORT_PERIODS)), tryserve.SHORT_PERIODS["refused_floor_ms"] / 1000)


class MemoryTest(unittest.TestCase):
    def test_an_entry_is_answered_only_inside_its_floor(self):
        kept = refusals.Refusals()
        kept.remember(("alpha", "id-1", "complete"), "refused", "Nothing was sent: no.", 100.0)
        self.assertIsNotNone(kept.answer(("alpha", "id-1", "complete"), 104.9, 5))
        self.assertIsNone(kept.answer(("alpha", "id-1", "complete"), 105.0, 5))
        self.assertIsNone(kept.answer(("alpha", "id-1", "complete"), 99.0, 5))           # a clock gone back: not answered from it
        self.assertIsNone(kept.answer(("beta", "id-1", "complete"), 101.0, 5))

    def test_the_map_is_capped_and_expired_entries_go_first(self):
        kept = refusals.Refusals(cap=3)
        for n in range(10):
            kept.remember(("alpha", "id-%d" % n, "complete"), "refused", "no", float(n))
        self.assertEqual(kept.size(), 3)
        self.assertIsNotNone(kept.answer(("alpha", "id-9", "complete"), 9.5, 5))
        self.assertIsNone(kept.answer(("alpha", "id-0", "complete"), 9.5, 5))

    def test_forget(self):
        kept = refusals.Refusals()
        kept.remember(("alpha", "id-1", "complete"), "refused", "no", 1.0)
        kept.forget(("alpha", "id-1", "complete"))
        self.assertEqual(kept.size(), 0)


if __name__ == "__main__":
    unittest.main()
