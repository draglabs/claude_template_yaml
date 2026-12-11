"""W-J11: a press that left no record (the board refused its update, or its read of the ticket failed), repeated on the same ticket and
of the same kind inside the refused-press floor, is answered from the last refusal, with how old it is, and makes no board call. Through
the WSGI app against the fake board on the fake clock. Every value is made up; nothing opens a connection, and only the try harness's
slow refusal sleeps (0.4 s)."""
import dataclasses
import os
import sys
import time
import types
import unittest

import helpers
import test_view_page as tv
from test_notes_presses import HOST, L1, OTHER, fresh as ticket_read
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
        return "so this press did not ask it again" in text

    def browser(self):
        """What a browser does after a press's answer: the page is read again, and the reads it asks for are made."""
        self.page()
        self.fake.run_behind()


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

    def test_with_the_page_read_between_three_reach_the_board_and_the_floor_is_counted_from_the_third(self):
        # What QA saw in a browser: the page's own read after the first refusal brings the dropped ids back, so the second press sends
        # ids it did not look up itself and is not remembered either; the third looks them up and is. A press 5 s after the FIRST
        # refusal is then still inside the floor of the third: no board call, and it says so with the third's age.
        self.refuse(400)
        for _ in range(3):
            self.assertFalse(self.floored_words(self.press_now()))
            self.browser()
            self.clock.forward(1)
        self.assertEqual(self.updates(), 3)
        self.clock.forward(fresh.REFUSED_FLOOR_S - 3)               # 5 s after the first refusal, 3 s after the third
        self.board.calls.clear()
        said = self.place(self.press_now())
        self.assertEqual(self.board.calls, [])
        self.assertIn("The board refused QA complete on ACM-1 3 seconds ago, so this press did not ask it again; pressing again in "
                      "2 seconds or more asks it.", said)
        self.clock.forward(2)
        self.assertFalse(self.floored_words(self.press_now()))
        self.assertEqual(self.updates(), 1)

    def test_a_refusal_with_no_id_in_doubt_is_remembered_at_once(self):
        self.board.problems["update_issue"] = LOCKED                # no status: not a refusal about an id
        self.assertFalse(self.floored_words(self.press_now()))
        calls = len(self.board.calls)
        for _ in range(3):
            self.assertTrue(self.floored_words(self.press_now()))
        self.assertEqual(len(self.board.calls), calls)


class WordsTest(RefusedCase):
    def test_the_repeat_says_the_last_refusal_how_old_it_is_and_from_when_a_press_asks_again(self):
        self.board.problems["update_issue"] = LOCKED
        self.assertIn("ticket is locked", self.press_now())
        self.clock.forward(0.5)
        self.assertIn("refused QA complete on ACM-1 less than a second ago, so this press did not ask it again; pressing again in "
                      "5 seconds or more asks it.", self.place(self.press_now()))
        self.clock.forward(0.5)
        self.assertIn("refused QA complete on ACM-1 1 second ago", self.place(self.press_now()))
        self.clock.forward(3.5)
        second = self.place(self.press_now())
        self.assertIn("Nothing was sent: %s" % LOCKED, second)
        self.assertIn("The board refused QA complete on ACM-1 4 seconds ago, so this press did not ask it again; pressing again in "
                      "1 second or more asks it.", second)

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
        self.assertIn("The board could not be read for QA complete on ACM-1 less than a second ago, so this press did not ask it again",
                      second)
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

    def test_the_machine_s_clock_set_back_makes_no_floor_longer(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        wall = self.app.clock
        self.app.clock = lambda: wall() - 3                        # set back 3 s; the 5 s are counted on the monotonic clock
        self.clock.forward(fresh.REFUSED_FLOOR_S)
        self.assertFalse(self.floored_words(self.press_now()))

    def test_a_different_kind_on_the_same_ticket_inside_the_floor_goes_to_the_board(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now("id-2", "accept")
        before = self.board.count("update_issue")
        self.assertFalse(self.floored_words(self.press_now("id-2", "accept_keep", keep_flag="yes")))
        self.assertEqual(self.board.count("update_issue"), before + 1)
        self.assertTrue(self.floored_words(self.press_now("id-2", "accept")))

    def test_another_ticket_inside_the_floor_goes_to_the_board(self):
        self.board.rows_by_label["label-1"].append(tv.row(3, (L1,)))          # a second ticket waiting in round 1
        self.board.issues["id-3"] = ticket_read(3, L1, OTHER)
        self.refresh()
        self.board.calls.clear()
        self.board.problems["update_issue"] = LOCKED
        self.press_now("id-1", "complete")
        self.assertFalse(self.floored_words(self.press_now("id-3", "complete")))
        self.assertEqual(self.board.count("update_issue"), 2)

    def test_two_pressers_share_it(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        carol = self.sign_in("carol")
        self.assertTrue(self.floored_words(self.press_now(client=carol)))
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_only_a_presser_s_press_of_a_listed_ticket_makes_an_entry(self):
        self.board.problems["update_issue"] = LOCKED
        self.board.problems["issue"] = UNREAD
        bob = self.sign_in("bob")
        self.post("/press", client=bob, ticket="id-1", kind="complete", inplace=True)          # a viewer
        helpers.Client(self.app).post("/press", HOST, {"ticket": "id-1", "kind": "complete"})   # signed out
        self.post("/press", ticket="id-1", kind="complete", inplace=True, token="forged")      # not the page's token
        self.post("/press", ticket="id-" + "9" * 500, kind="complete", inplace=True)           # a ticket no list holds
        self.post("/press", ticket="id-1", kind="accept", inplace=True)                        # a kind that is not this ticket's
        self.post("/press", ticket="id-1", kind="x" * 500, inplace=True)                       # not a kind
        self.assertEqual(self.board.calls, [])
        del self.board.problems["issue"]
        self.assertEqual(self.app.refusals.size(), 0)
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

    def test_a_press_held_drops_what_is_remembered_for_every_kind_of_its_round(self):
        # Accept is refused and remembered; Accept, keep the flag (another kind: sent at once) gets no answer and is held. Accept
        # again inside the floor is answered by that record, as without the memory, and never by "it can be pressed again".
        self.board.problems["update_issue"] = LOCKED
        self.press_now("id-2", "accept")
        del self.board.problems["update_issue"]
        self.board.answer_lost["update_issue"] = UPDATE_ONLY
        self.press_now("id-2", "accept_keep", keep_flag="yes")
        self.assertIsNotNone(self.registry_store().live_press("id-2", "2"))
        self.assertEqual(self.app.refusals.size(), 0)
        again = self.press_now("id-2", "accept")
        self.assertFalse(self.floored_words(again))
        self.assertNotIn("so it can be pressed again", again)

    def test_what_a_press_says_without_the_board_is_said_before_the_memory_is_asked(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        stale = self.post("/press", ticket="id-1", kind="complete", inplace=True, drawn="a page drawn before").text
        self.assertIn("This page is out of date for ACM-1", stale)
        self.assertFalse(self.floored_words(stale))
        del self.board.problems["update_issue"]
        self.clock.forward(fresh.REFUSED_FLOOR_S)
        self.assertIn("posted on ACM-1", self.press_now())
        self.app.refusals.remember(("alpha", "id-1", "complete"), refusals.REFUSED, "Nothing was sent: no.", self.clock())
        pressed = self.press_now()
        self.assertIn("has already been pressed", pressed)
        self.assertFalse(self.floored_words(pressed))

    def test_the_typed_note_of_twenty_floored_presses_is_kept_as_one_draft(self):
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        for _ in range(20):
            self.assertTrue(self.floored_words(self.press_now(note="kept all the same")))
        self.assertEqual([one.body for one in self.registry_store().drafts_of("alice")], ["kept all the same"])

    def with_floor(self, refused_floor_ms):
        periods = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300,), refused_floor_ms=refused_floor_ms)
        services = dataclasses.replace(self.fake.services, page_periods=periods)
        self.app.services = services
        self.app.refresher._services = services

    def test_with_short_periods_the_floor_shortens(self):
        self.with_floor(1000)
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(0.9)
        self.assertTrue(self.floored_words(self.press_now()))
        self.clock.forward(0.1)
        self.assertFalse(self.floored_words(self.press_now()))

    def test_no_period_makes_the_floor_longer_than_the_service_s_own(self):
        self.with_floor(60000)
        self.board.problems["update_issue"] = LOCKED
        self.press_now()
        self.clock.forward(fresh.REFUSED_FLOOR_S)
        self.assertFalse(self.floored_words(self.press_now()))


class MemoryTest(unittest.TestCase):
    def test_an_entry_is_answered_only_inside_its_floor(self):
        kept = refusals.Refusals()
        kept.remember(("alpha", "id-1", "complete"), "refused", "Nothing was sent: no.", 100.0)
        self.assertIsNotNone(kept.answer(("alpha", "id-1", "complete"), 104.9, 5))
        self.assertIsNone(kept.answer(("beta", "id-1", "complete"), 101.0, 5))            # the same ticket id under another project
        self.assertIsNone(kept.answer(("alpha", "id-1", "complete"), 105.0, 5))
        kept.remember(("alpha", "id-1", "complete"), "refused", "Nothing was sent: no.", 100.0)
        self.assertIsNone(kept.answer(("alpha", "id-1", "complete"), 99.0, 5))           # a clock gone back: not answered from it
        self.assertEqual(kept.size(), 0)                                                   # and not kept to be answered from later

    def test_the_map_is_capped_the_oldest_goes_and_each_entry_answers_only_for_its_own_key(self):
        kept = refusals.Refusals(cap=3)
        for n in range(10):
            kept.remember(("alpha", "id-%d" % n, "complete"), "refused", "no %d" % n, float(n))
        self.assertEqual(kept.size(), 3)
        self.assertEqual([kept.answer(("alpha", "id-%d" % n, "complete"), 9.5, 5).sentence for n in (7, 8, 9)], ["no 7", "no 8", "no 9"])
        self.assertIsNone(kept.answer(("alpha", "id-6", "complete"), 9.5, 5))
        self.assertEqual(refusals.Refusals()._cap, refusals.CAP)


class TryHarnessTest(unittest.TestCase):
    """The try harness (tools/try), in this process: no run, no port."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, TRY_DIR)
        cls.addClassCleanup(sys.path.remove, TRY_DIR)

    def test_its_short_periods_shorten_the_floor(self):
        import tryserve
        self.assertLess(tryserve.SHORT_PERIODS["refused_floor_ms"], fresh.REFUSED_FLOOR_S * 1000)
        self.assertEqual(fresh.refused_floor_s(PagePeriods(**tryserve.SHORT_PERIODS)), tryserve.SHORT_PERIODS["refused_floor_ms"] / 1000)

    def test_a_refused_write_with_a_sleep_is_refused_after_the_sleep_in_both_board_modes(self):
        import tryboard
        board = tryboard.TryBoard("co-north", "NTH")
        board.refuse = {"update_issue": {"status": 422, "body": {"message": "ticket is locked"}}}
        board.sleep = {"update_issue": 0.2}
        began = time.monotonic()
        answer = board.update_issue("id-NTH-1", comment="x")
        self.assertGreaterEqual(time.monotonic() - began, 0.2)
        self.assertEqual((answer.status, answer.unknown), (422, False))
        began = time.monotonic()
        reply = tryboard.StandInTransport(board, "co-north").patch(tryboard.API + "issues/id-NTH-1", {}, "{}", 5)
        self.assertGreaterEqual(time.monotonic() - began, 0.2)
        self.assertEqual(reply.status, 422)
        self.assertEqual(board.counts(), {"update_issue": 2})

    def test_a_read_of_other_kinds_with_no_waiting_list_kept_answers_that_none_is_kept(self):
        import trycontrol
        store = types.SimpleNamespace(load_list=lambda: None)          # as after `forget`
        run = types.SimpleNamespace(READ_KINDS=("view", "lanes"), boards={"north": None}, read_now=lambda name, kinds: True,
                                    project=lambda name: types.SimpleNamespace(store=store), clock=types.SimpleNamespace(offset=0.0))
        self.assertEqual(trycontrol.Control(run).read({"project": "north", "kinds": ["lanes"]}), {"project": "north", "kept": None})


if __name__ == "__main__":
    unittest.main()
