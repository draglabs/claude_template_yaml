"""W-J8: a floor under the board reads a request can cause. Through the WSGI app against the fake board on the fake clock: many opens
and many section asks by signed-in users cost the board one read a floor per project and per kind (the lists; one ticket), what is
kept is drawn with its age, a press and what a person waits on lift the floor once, the watches keep their timing, the W-H7 poll is
not slowed, and two projects do not share a floor. Every value is made up; nothing opens a connection and nothing sleeps."""
import dataclasses
import itertools
import os
import re
import threading
import unittest

import helpers
import test_notes_presses as n
import test_slow_press as sp
from test_pressed_page import PressedCase
from test_two_projects_flows import Flows
from twin_case import ALPHA, BETA
from release_case import PAGE, RELEASE, ReleaseCase
import settings_case
import switch_help
from qa import fresh, presses, switches
from qa.services import PagePeriods

HOST = n.HOST
# A switch turned on and off is an event that lifts the floor: one declared for these tests alone (switch_help.declared).
SWITCH = "a-floor-test"
VIEW_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa", "static", "view.js")
TRY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "try")


def watch_delays():
    """The two watches of view.js, as the page's script has them: (pending, held), in milliseconds."""
    with open(VIEW_JS, encoding="utf-8") as handle:
        script = handle.read()
    pending = [int(one) for one in re.search(r"var PENDING_DELAYS_MS = \[([\d, ]+)\];", script).group(1).split(",")]
    held = re.search(r"var HELD_DELAYS_MS = \[(\d+)\]\.concat\(new Array\((\d+)\)\.fill\((\d+)\)\);", script)
    return pending, [int(held.group(1))] + [int(held.group(3))] * int(held.group(2))


def gaps_between_asks(pending, held):
    """The waits between two asks of one watch (the first delay follows a press or a load, not an ask)."""
    return pending[1:] + held[1:]


class FloorCase(PressedCase):
    def setUp(self):
        super().setUp()
        if switches.find(SWITCH) is None:           # (a test that sets up again inside itself declares it once)
            declared = switch_help.declared(SWITCH)
            declared.__enter__()
            self.addCleanup(declared.__exit__, None, None, None)
        self.page()                     # the first open reads the board in its request
        self.fake.run_behind()
        self.clock.forward(fresh.LISTS_FLOOR_S)
        self.board.calls.clear()

    def project(self):
        return self.app.registry._projects["alpha"]

    def reads(self):
        """How many reads of the lists were made: each begins by asking who the key is."""
        return self.board.count("who_am_i")

    def opened(self, client=None, path="/"):
        text = self.page(client, path)
        self.fake.run_behind()
        return text

    def ask(self, key="t-ACM-1", held=False):
        response = self.client.get("/section?key=%s%s" % (key, "&held=1" if held else ""), HOST)
        self.assertEqual(response.status, 200)
        self.fake.run_behind()
        return response.text


class OpensTest(FloorCase):
    def test_a_hundred_opens_inside_the_floor_cost_one_read(self):
        for _ in range(100):
            self.opened()
        self.assertEqual(self.reads(), 1)

    def test_the_floor_is_per_project_not_per_person_or_session(self):
        others = [self.sign_in("bob"), self.sign_in("carol"), self.sign_in("alice")]
        self.board.calls.clear()
        for _ in range(10):
            for client in [self.client] + others:
                self.opened(client)
        self.assertEqual(self.reads(), 1)

    def test_an_open_past_the_floor_reads_again(self):
        self.opened()
        self.clock.forward(fresh.LISTS_FLOOR_S - 1)
        self.opened()
        self.assertEqual(self.reads(), 1)
        self.clock.forward(1)
        self.opened()
        self.assertEqual(self.reads(), 2)

    def test_what_is_kept_is_drawn_with_its_age_in_the_words_of_a_kept_list(self):
        self.opened()
        self.clock.forward(fresh.LISTS_FLOOR_S - 1)
        self.board.calls.clear()
        text = self.opened()
        self.assertEqual(self.board.calls, [])
        self.assertIn("Read less than a minute ago.", text)

    def test_signed_out_nothing_is_read(self):
        stranger = helpers.Client(self.app)
        for path in ("/", "/section?key=t-ACM-1", "/status"):
            stranger.get(path, HOST)
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [])

    def test_the_status_page_and_the_harness_page_are_under_the_same_floor(self):
        self.opened(path="/status")
        self.assertEqual((self.reads(), sum(1 for name, args in self.board.calls if name == "issues_with_status" and args == ("done",))), (1, 1))
        self.board.calls.clear()
        for path in ("/status", "/harness", "/", "/status"):
            self.opened(path=path)
        # The view's own step, the lanes' read (never the status page's), is under its own floor: its first read is made here.
        self.assertEqual([name for name, _ in self.board.calls if name not in ("open_tickets", "goals")], [])

    def test_a_clock_set_back_does_not_hold_the_floor_until_it_catches_up(self):
        self.opened()
        self.clock.now -= 3600
        self.opened()
        self.assertEqual(self.reads(), 2)
        self.opened()
        self.assertEqual(self.reads(), 2)

    def test_a_clock_set_back_does_not_hold_back_the_lift_of_a_switch_changed(self):
        self.post("/settings/switch", name=SWITCH, state="on")
        self.opened()
        self.clock.now -= 3600
        self.opened()
        self.board.calls.clear()
        self.post("/settings/switch", name=SWITCH, state="off")
        self.opened()
        self.assertEqual(self.reads(), 1)

    def test_two_opens_at_the_same_instant_on_many_threads_cause_one_read(self):
        project, refresher = self.project(), self.app.refresher
        refresher.changed(project)          # a change marked and read for earlier: the claim holds after one as before any
        self.opened()
        self.clock.forward(fresh.LISTS_FLOOR_S)
        self.board.calls.clear()
        barrier = threading.Barrier(8)

        def one():
            barrier.wait()
            refresher.on_open(project, with_git=False, with_pulls=True)

        threads = [threading.Thread(target=one) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)


class SectionAsksTest(FloorCase):
    """W-H7's security review: 100 asks for one section caused 194 board calls (the runs read and the read of the pressed ticket)."""

    def setUp(self):
        super().setUp()
        self.press()
        self.applied()
        self.clock.forward(30)
        self.opened()                       # the list no longer holds it: its section stays, as a pressed ticket's
        self.assertIn("pressed by alice", self.place(self.page()))
        self.clock.forward(fresh.LISTS_FLOOR_S)
        self.board.calls.clear()

    def test_a_hundred_section_asks_cost_one_runs_read(self):
        for _ in range(100):
            self.ask()
        self.assertEqual(self.board.count("runs"), 1)
        self.assertLessEqual(len(self.board.calls), 2)

    def test_asks_and_opens_together_share_the_floor(self):
        for _ in range(20):
            self.ask()
            self.opened()
        self.assertEqual((self.board.count("runs"), self.reads()), (1, 1))

    def test_the_section_s_age_is_the_kept_read_s(self):
        self.board.run_rows = [self.run_row(1)]
        self.ask()
        self.clock.forward(fresh.LISTS_FLOOR_S - 1)
        self.board.run_rows = []
        words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", self.ask()))
        self.assertIn("as of less than a minute ago", words)
        self.assertEqual(self.board.count("runs"), 1)


class WatchTimingTest(FloorCase):
    def test_the_pending_watch_reads_at_each_of_its_asks_after_a_press(self):
        pending, _ = watch_delays()
        self.opened()
        self.clock.forward(5)
        self.press()                        # inside the floor of that open: the press still reads and writes at once
        self.assertEqual(self.board.count("update_issue"), 1)
        self.fake.run_behind()
        self.board.calls.clear()
        for delay in pending:
            self.clock.forward(delay / 1000)
            self.ask()
        self.assertEqual(self.board.count("runs"), len(pending))

    def test_the_floors_are_no_longer_than_the_watch_s_shortest_wait(self):
        pending, held = watch_delays()
        self.assertLessEqual(fresh.LISTS_FLOOR_S * 1000, min(gaps_between_asks(pending, held)))
        self.assertLessEqual(fresh.TICKET_FLOOR_S * 1000, min([held[0]] + gaps_between_asks(pending, held)))


class EventsLiftTest(FloorCase):
    """Nothing a person waits for is lost: the first open after a press, a note sent, a switch changed or a settle reads the lists,
    inside the floor or not; the floor holds again after it."""

    def setUp(self):
        super().setUp()
        self.opened()
        self.board.calls.clear()

    def lifted_once(self):
        self.board.calls.clear()
        self.opened()
        self.assertEqual(self.reads(), 1)
        self.opened()
        self.assertEqual(self.reads(), 1)

    def test_nothing_happened_nothing_is_read(self):
        self.opened()
        self.assertEqual(self.reads(), 0)

    def test_a_press(self):
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.lifted_once()

    def test_a_press_the_board_refused(self):
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 422: ticket is locked"
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.lifted_once()

    def test_a_note_sent(self):
        self.save(note="a note to send")
        self.opened()
        self.assertEqual(self.reads(), 0)                 # a draft saved is not on the board: no event
        self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertEqual(len(self.writes()), 1)
        self.lifted_once()

    def test_a_note_that_may_have_been_sent(self):
        self.save(note="maybe sent")
        self.board.answer_lost["add_comment"] = "comment"
        self.assertIn("may have been sent", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.lifted_once()

    def test_a_note_the_board_refused_is_no_event(self):
        self.save(note="not sent")
        self.board.problems["add_comment"] = "adding the comment could not be done: the board answered HTTP 422: ticket is locked"
        self.assertIn("Nothing was sent", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.opened()
        self.assertEqual(self.reads(), 0)

    def test_a_switch_changed(self):
        self.post("/settings/switch", name=SWITCH, state="on")
        self.lifted_once()

    def test_a_switch_set_as_it_was_is_no_event(self):
        self.post("/settings/switch", name=SWITCH, state="off")
        self.opened()
        self.assertEqual(self.reads(), 0)

    def test_each_event_that_reached_the_board_lifts_it_however_close_together(self):
        self.post("/settings/switch", name=SWITCH, state="on")
        self.lifted_once()
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.lifted_once()
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        self.lifted_once()

    def hammered(self, post, seconds=30):
        """`post` and then an open, every half second: how many reads of the lists that came to."""
        self.board.calls.clear()
        for _ in range(seconds * 2):
            post()
            self.opened()
            self.clock.forward(0.5)
        return self.reads()

    def test_an_event_that_costs_nothing_to_repeat_lifts_the_floor_once_a_floor(self):
        """The lever: a post a presser can repeat for nothing, each followed by an open, is the floor turned off unless its lift is
        itself under the floor. One read a floor for the opens, and at most one more for the lifts."""
        refused = "updating the ticket could not be done: the board answered HTTP 422: ticket is locked"
        states = itertools.cycle(("on", "off"))
        press = lambda: self.post("/press", ticket="id-1", kind="complete", inplace=True)      # noqa: E731
        cases = (("a press the board refuses", {"update_issue": refused}, press),
                 ("a press whose ticket cannot be read", {"issue": "the board did not answer"}, press),
                 ("a switch turned on and off", {}, lambda: self.post("/settings/switch", name=SWITCH, state=next(states))))
        floors = 30 // fresh.LISTS_FLOOR_S
        for name, problems, post in cases:
            with self.subTest(name):
                self.setUp()
                self.board.problems.update(problems)
                reads = self.hammered(post)
                self.assertLessEqual(reads, 2 * floors + 1)
                self.assertGreaterEqual(reads, floors)
                self.assertEqual(self.writes(), [])

    def test_the_lift_is_per_kind_so_the_open_s_read_does_not_use_up_the_watch_s(self):
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.applied()
        self.board.calls.clear()
        self.page()                                       # the open's read, behind it: the lists and the runs
        self.fake.run_behind()
        self.assertEqual((self.reads(), self.board.count("runs")), (1, 1))
        self.ask()                                        # the same instant: that read began after the press
        self.assertEqual(self.board.count("runs"), 1)


class HeldWatchTest(sp.Slow):
    """The one-ticket floor is per ticket: two held presses of one project both settle on time, and a press's own read counts."""

    def held(self, *pairs):
        self.page()
        self.fake.run_behind()
        self.slow(sp.NEVER, sp.NEVER)
        for ticket, kind in pairs:
            self.press(ticket, kind)
        for ticket, kind in pairs:
            self.assertEqual(self.row(ticket, presses.KINDS[kind].round).state, "unconfirmed")
        self.fake.run_behind()
        self.board.calls.clear()

    def ticket_reads(self, ticket):
        return len([one for one in self.board.calls if one[0] == "issue" and one[1][0] == ticket])

    def test_two_held_presses_on_different_tickets_each_get_a_read_at_every_ask_and_settle_on_time(self):
        self.held(("id-1", "complete"), ("id-2", "accept"))
        _, held = watch_delays()
        rows = {("id-1", "1"): self.row("id-1", "1"), ("id-2", "2"): self.row("id-2", "2")}
        expected = {ticket: 0 for ticket, _ in rows}
        for delay in held:
            self.clock.forward(delay / 1000)
            for ticket, round_ in rows:
                if self.row(ticket, round_).state == "unconfirmed":
                    expected[ticket] += 1                  # a held press's ask reads its ticket, whatever the other ticket's did
                self.section_now(key="t-ACM-" + ticket[3:])
            for (ticket, round_), first in rows.items():
                self.assertEqual(self.ticket_reads(ticket), expected[ticket], ticket)
                if self.clock.now - first.gave_up_at >= presses.GIVE_BACK_AFTER_S:
                    self.assertEqual(self.row(ticket, round_).state, "superseded", (ticket, self.clock.now - first.gave_up_at))
            if all(self.row(t, r).state == "superseded" for t, r in rows):
                break
        self.assertTrue(all(self.row(t, r).state == "superseded" for t, r in rows))

    def test_the_press_s_own_read_counts_for_the_ticket_floor(self):
        self.held(("id-1", "complete"))
        self.section_now()
        self.assertEqual(self.ticket_reads("id-1"), 0)
        self.clock.forward(fresh.TICKET_FLOOR_S - 1)
        self.section_now()
        self.assertEqual(self.ticket_reads("id-1"), 0)
        self.clock.forward(1)
        self.section_now()
        self.assertEqual(self.ticket_reads("id-1"), 1)

    def opens_read(self, post, times=10):
        """`post` and then an open, `times` times in half a lists' floor: how many reads of the lists the opens caused."""
        self.page()
        self.fake.run_behind()
        self.board.calls.clear()
        for _ in range(times):
            post()
            self.page()
            self.fake.run_behind()
            self.clock.forward(fresh.LISTS_FLOOR_S / 2 / times)
        return self.board.count("who_am_i")

    def test_a_held_press_pressed_again_and_again_lifts_the_lists_floor_once_and_its_reads_count_for_the_ticket_s(self):
        self.held(("id-1", "complete"))
        self.clock.now = self.row().gave_up_at + 10
        self.assertEqual(self.opens_read(lambda: self.assertIn("has not", self.press().text)), 1)
        self.assertEqual(self.row().state, "unconfirmed")
        reads = self.ticket_reads("id-1")
        self.section_now()                                 # half a second after the last press read the ticket
        self.assertEqual(self.ticket_reads("id-1"), reads)

    def test_a_finish_the_board_keeps_refusing_lifts_it_once_and_the_finish_that_lands_lifts_it_again(self):
        self.page()
        self.slow(5, sp.NEVER)                                     # the comment is written, the label never goes
        self.press()
        self.clock.now = self.row().comment_seen_at + 600
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 422: ticket is locked"
        finish = lambda: self.post("/finish", ticket="id-1", round="1", inplace=True).text      # noqa: E731
        self.assertEqual(self.opens_read(lambda: self.assertIn("The board refused the finish", finish())), 1)
        del self.board.problems["update_issue"]
        self.board.slow = None
        self.assertEqual(self.opens_read(lambda: self.assertIn("Finished", finish()), times=1), 1)

    def lands_after_the_give_back(self):
        """A press given back whose comment reaches the ticket after the lists were last read, inside their floor."""
        self.page()
        self.save(note="carried")
        self.slow(160, 300)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.clock.now = self.row().pressed_at + 160 - fresh.LISTS_FLOOR_S / 2
        self.page()                                                # a read of the lists, the comment not yet on the ticket
        self.fake.run_behind()
        self.assertEqual(self.row().state, "superseded")
        self.clock.forward(fresh.LISTS_FLOOR_S / 2)                # the comment is on the ticket, the label not yet gone
        self.board._tick()
        self.board.calls.clear()

    def test_a_notify_that_finds_a_given_back_press_landed_lifts_the_lists_floor(self):
        self.lands_after_the_give_back()
        self.assertIn("did land after all", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.assertEqual(self.row().state, "done")
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 1)

    def test_a_section_s_ask_that_finds_a_given_back_press_landed_lifts_the_lists_floor(self):
        self.lands_after_the_give_back()
        self.section_now(held=False)
        self.assertEqual(self.row().state, "done")
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 1)

    def test_with_short_periods_one_ticket_s_floor_is_the_run_s_own_not_the_lists(self):
        periods = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300,), lists_floor_ms=4000, ticket_floor_ms=2000)
        services = dataclasses.replace(self.fake.services, page_periods=periods)
        self.app.services = services
        self.app.refresher._services = services
        self.held(("id-1", "complete"))
        self.clock.forward(1.9)
        self.section_now()
        self.assertEqual(self.ticket_reads("id-1"), 0)
        self.clock.forward(0.1)
        self.section_now()
        self.assertEqual(self.ticket_reads("id-1"), 1)

    def too_soon_then_due(self):
        """The lists and the held ticket read a second before the press may be given back; then the ticket's floor passes, the lists'
        does not."""
        self.clock.now = self.row().gave_up_at + presses.GIVE_BACK_AFTER_S - 1
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.row().state, "unconfirmed")
        self.clock.forward(fresh.TICKET_FLOOR_S)
        self.assertLess(fresh.TICKET_FLOOR_S, fresh.LISTS_FLOOR_S)
        self.board.calls.clear()

    def test_a_settle_by_the_section_s_ask_lifts_the_lists_floor(self):
        self.held(("id-1", "complete"))
        self.too_soon_then_due()
        self.section_now()                                 # the label is on and no comment of it: given back
        self.assertEqual(self.row().state, "superseded")
        self.board.calls.clear()
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 1)

    def test_a_settle_made_by_an_open_lifts_the_floor_for_that_same_open(self):
        self.held(("id-1", "complete"))
        self.too_soon_then_due()
        self.page()                                        # settles the held press in the request: given back
        self.assertEqual(self.row().state, "superseded")
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 1)

    def test_without_a_settle_the_same_two_opens_read_the_lists_once(self):
        self.held(("id-1", "complete"))
        self.clock.now = self.row().gave_up_at + 10
        self.page()
        self.fake.run_behind()
        self.clock.forward(fresh.TICKET_FLOOR_S)
        self.board.calls.clear()
        self.page()
        self.assertEqual(self.row().state, "unconfirmed")
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 0)


class PollTest(FloorCase):
    """The service's own timer (W-H7) is not slowed, and its read counts for the floor."""

    def setUp(self):
        super().setUp()
        self.opened()
        self.board.calls.clear()

    def poll(self):
        self.assertEqual(self.client.get("/view/version", HOST).status, 200)
        self.fake.run_behind()

    def test_the_poll_reads_every_period_and_an_open_after_it_reads_nothing(self):
        for number in range(1, 4):
            self.clock.forward(fresh.BOARD_EVERY_S)
            self.poll()
            self.assertEqual(self.reads(), number)
            self.opened()
            self.assertEqual(self.reads(), number)

    def test_a_poll_while_a_request_s_read_without_the_board_is_in_hand_still_has_the_board_read(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.app.refresher.read_behind(self.project(), ("pulls",))       # in hand, not yet run: a read that does not read the board
        self.assertEqual(self.client.get("/view/version", HOST).status, 200)
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)

    def test_a_poll_while_a_read_of_the_board_is_in_hand_queues_no_second_one(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.app.refresher.read_behind(self.project(), ("board",))       # in hand, not yet run
        self.assertEqual(self.client.get("/view/version", HOST).status, 200)
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)

    def test_opens_inside_the_floor_do_not_hold_the_poll_back(self):
        self.clock.forward(fresh.BOARD_EVERY_S - 1)
        self.opened()
        self.assertEqual(self.reads(), 1)
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.assertEqual(self.reads(), 2)


class ShortPeriodsTest(FloorCase):
    def short(self):
        import sys
        sys.path.insert(0, TRY_DIR)
        try:
            import tryserve
        finally:
            sys.path.remove(TRY_DIR)
        return tryserve.SHORT_PERIODS

    def test_the_try_harness_s_floors_are_no_longer_than_its_watch_s(self):
        short = self.short()
        gaps = gaps_between_asks(list(short["pending_ms"]), list(short["held_ms"]))
        self.assertLessEqual(short["lists_floor_ms"], min(gaps))
        self.assertLessEqual(short["ticket_floor_ms"], min([short["held_ms"][0]] + gaps))
        self.assertLess(short["lists_floor_ms"], fresh.LISTS_FLOOR_S * 1000)

    def test_with_short_periods_the_floor_shortens(self):
        periods = PagePeriods(**self.short())
        services = dataclasses.replace(self.fake.services, page_periods=periods)
        self.app.services = services
        self.app.refresher._services = services
        self.opened()
        self.assertEqual(self.reads(), 1)
        self.clock.forward(periods.lists_floor_ms / 1000)
        self.opened()
        self.assertEqual(self.reads(), 2)

    def test_with_short_periods_an_event_that_costs_nothing_lifts_the_floor_once_a_short_floor(self):
        periods = PagePeriods(**self.short())
        services = dataclasses.replace(self.fake.services, page_periods=periods)
        self.app.services = services
        self.app.refresher._services = services
        floor = periods.lists_floor_ms / 1000
        self.post("/settings/switch", name=SWITCH, state="on")
        self.clock.forward(floor * 0.9)
        self.opened()                                     # the read the first change lifted the floor for
        self.clock.forward(floor * 0.1)
        self.board.calls.clear()
        self.post("/settings/switch", name=SWITCH, state="off")
        self.opened()
        self.assertEqual(self.reads(), 1)

    def test_a_floor_under_the_shortest_page_period_is_refused(self):
        for name in ("lists_floor_ms", "ticket_floor_ms"):
            with self.assertRaises(ValueError):
                PagePeriods(**dict(self.short(), **{name: 99}))


class TwoProjectsTest(Flows):
    def setUp(self):
        super().setUp()
        for spec in (ALPHA, BETA):
            self.client.get("/", spec.qa)
        self.drain()
        self.clock.forward(fresh.LISTS_FLOOR_S)
        for spec in (ALPHA, BETA):
            self.fake.board(spec.name).calls.clear()

    def reads(self, spec):
        return self.fake.board(spec.name).count("who_am_i")

    def test_two_projects_do_not_share_a_floor(self):
        for _ in range(5):
            self.client.get("/", ALPHA.qa)
            self.drain()
        self.assertEqual((self.reads(ALPHA), self.reads(BETA)), (1, 0))
        for _ in range(5):
            self.client.get("/", BETA.qa)
            self.drain()
        self.assertEqual((self.reads(ALPHA), self.reads(BETA)), (1, 1))


class SettingsChangeTest(settings_case.SettingsCase):
    def opened(self):
        self.client.get("/", settings_case.ALPHA)
        self.fake.run_behind()
        return self.fake.board("alpha").count("who_am_i")

    def test_a_setting_changed_lifts_the_floor_as_a_switch_does(self):
        self.sign_in()
        before = self.opened()              # the first open reads in its request: the floor is in force from here
        self.assertEqual(self.opened(), before)
        self.assertEqual(self.act("presser", {"username": "bob"}).status, 200)
        self.assertEqual(self.opened(), before + 1)
        self.assertEqual(self.act("presser/remove", {"username": "bob"}).status, 200)       # again at once: once a floor
        self.assertEqual(self.opened(), before + 1)


class ReleasePageTest(ReleaseCase):
    def test_the_release_manager_s_open_is_under_the_floor(self):
        for _ in range(5):
            self.client.get(PAGE, RELEASE)
            self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 1)
        self.assertEqual(sum(1 for name, args in self.board.calls if name == "issues_with_status" and args == ("done",)), 1)

    def test_the_apps_and_the_git_host_are_asked_at_every_open_of_it_as_a_release_followed_needs(self):
        """Not floored, by ruling: a floor on them broke following a release."""
        asked = []
        for _ in range(3):
            self.client.get(PAGE, RELEASE)
            self.fake.run_behind()
            asked.append((len(self.site.calls), len(self.git.release_calls)))
        self.assertEqual(len({apps for apps, _ in asked}), 3)
        self.assertEqual(len({git for _, git in asked}), 3)
        self.clock.forward(fresh.LISTS_FLOOR_S)
        self.client.get(PAGE, RELEASE)
        self.fake.run_behind()
        self.assertEqual(self.board.count("who_am_i"), 2)


if __name__ == "__main__":
    unittest.main()
