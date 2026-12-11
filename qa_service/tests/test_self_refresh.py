"""W-H7: the open view keeps itself current, behind the `self-refresh` switch. Through the WSGI app against the fake board on the
fake clock: the page's poll (`/view/version`), the fragment it draws from (`/view/board`), and the board reads the polls drive.
Every value is made up; nothing opens a connection and nothing sleeps."""
import dataclasses
import json
import re

import helpers
import switch_help
import test_notes_presses as n
import test_view_page as tv
from qa import fresh, presses, refresh, switches
from qa.githost import OPEN, PullRequest
from qa.handlers import fresh as fresh_handlers

HOST = n.HOST
ON = fresh.SWITCH


def version_of(response):
    return json.loads(response.text)


class RefreshCase(n.Case):
    def setUp(self):
        super().setUp()
        # Blocked rows (W-H10): how long a ticket has waited is the board's blocked time, so the ages drawn do not run with the clock.
        self.board.blocked_at = "2026-12-01T10:00:00Z"
        self.page()                     # the first open reads the board in its request
        self.fake.run_behind()
        self.board.calls.clear()

    def project(self):
        return self.app.registry._projects["alpha"]

    def on(self, state=True):
        self.project().store.set_switch(ON, state)

    def poll(self, client=None):
        return (client or self.client).get("/view/version", HOST)

    def fragment(self, client=None, tab=""):
        return (client or self.client).get("/view/board" + ("?tab=" + tab if tab else ""), HOST)

    def reads(self):
        """How many refreshes of the board were made: each begins by asking who the key is."""
        return self.board.count("who_am_i")


class TheSwitchTest(RefreshCase):
    def test_the_switch_is_on_the_list_and_ships_off(self):
        found = switches.find(ON)
        self.assertIsNotNone(found)
        self.assertEqual((found.item, found.added), ("W-H7", "2026-12-04"))
        self.assertFalse(switches.is_on(self.project(), ON))

    def test_off_the_new_addresses_answer_exactly_as_an_unknown_one_and_signed_out_too(self):
        unknown = self.client.get("/no-such-address", HOST)
        for client in (self.client, helpers.Client(self.app)):
            for path in ("/view/version", "/view/board", "/view/board?tab=planning"):
                got = client.get(path, HOST)
                self.assertEqual((got.status, got.body, sorted(got.headers)), (unknown.status, unknown.body, sorted(unknown.headers)), path)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.fake.tasks, [])

    def test_off_nothing_of_it_is_drawn_and_on_only_its_own_additions_differ(self):
        self.save(note="kept as a draft")                  # a section with a draft, a draft box and a Notify button
        def check(on):
            for path in ("/", "/?frame=1", "/?tab=planning"):
                text = self.page(path=path)
                for marker in ("data-qa-unit", "data-qa-fp", "data-qa-board-head", "data-qa-refresh", 'id="qa-refresh"'):
                    self.assertEqual(marker in text, on, (path, marker))
            section = self.client.get("/section?key=t-ACM-1", HOST).text
            self.assertEqual("data-qa-fp" in section, on)
        switch_help.each_state(self, self.project(), ON, check)

    def test_on_the_page_is_the_off_page_plus_its_own_additions_and_nothing_else(self):
        self.save(note="kept as a draft")
        self.page()                                         # the no-script sentence of the save is said once, here
        for path in ("/", "/?frame=1", "/?tab=planning"):
            self.on(False)
            off = self.page(path=path)
            self.on(True)
            on = strip_additions(self.page(path=path))
            self.assertEqual(on, off, path)
            self.on(False)
        for key in ("t-ACM-1", "t-ACM-20", "new"):
            self.on(False)
            off = self.client.get("/section?key=" + key, HOST).text
            self.on(True)
            self.assertEqual(strip_additions(self.client.get("/section?key=" + key, HOST).text), off, key)
        self.on(False)

    def test_off_the_page_starts_no_timer_of_its_own(self):
        # The script starts the refresh only from the element the page draws with the switch on (tests/js/refresh.test.js).
        self.assertNotIn('id="qa-refresh"', self.page())


def strip_additions(text):
    """The page with the switch on, less everything the switch adds: what is left must be the page with it off, byte for byte."""
    text = re.sub(r' data-qa-(unit|fp)="[^"]*"', "", text)
    text = text.replace("<div data-qa-board-head>", "").replace("</div><!-- board head -->", "")
    text = re.sub(r'<span data-qa-read>(.*?)</span>', r"\1", text)
    return re.sub(r"<!-- refresh -->.*?<!-- /refresh -->", "", text, flags=re.S)


class ThePollTest(RefreshCase):
    def setUp(self):
        super().setUp()
        self.on()

    def test_the_poll_is_small_json_from_the_store_and_makes_no_board_call_in_the_request(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        response = self.poll()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.header("Content-Type"), "application/json")
        found = version_of(response)
        self.assertEqual(set(found), {"version", "ages", "heard", "read", "board_ok", "signed_in"})
        self.assertEqual(found["read"], "Read 1 minute ago.")             # W-H7 fix 3: the head's age, re-worded at every answer
        self.assertTrue(found["signed_in"])
        self.assertTrue(found["board_ok"])
        self.assertEqual(found["heard"], "Heard from the board 1 minute ago.")
        self.assertLess(len(response.body), 300)
        self.assertEqual(self.board.calls, [])              # nothing in the request: the read is queued behind it
        self.assertEqual(len(self.fake.tasks), 1)

    def test_a_poll_soon_after_a_read_queues_nothing_and_a_poll_a_period_later_queues_one_read(self):
        self.poll()
        self.assertEqual(self.fake.tasks, [])                # the list was read just now, by the open
        self.clock.forward(fresh.BOARD_EVERY_S - 1)
        self.poll()
        self.assertEqual(self.fake.tasks, [])
        self.clock.forward(1)
        self.poll()
        self.poll()
        self.assertEqual(len(self.fake.tasks), 1)
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)

    def test_a_read_that_failed_is_not_tried_again_by_every_poll(self):
        self.board.problems["who_am_i"] = "the board did not answer within 5 seconds"
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)
        found = version_of(self.poll())
        self.assertFalse(found["board_ok"])
        self.assertIn("The board has not answered", found["heard"])
        for _ in range(5):
            self.clock.forward(10)
            self.poll()
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)                    # the latest try counts, not the latest good read

    def test_while_the_board_does_not_answer_the_services_reads_back_off_to_their_ceiling_and_a_good_read_ends_it(self):
        self.board.problems["who_am_i"] = "the board did not answer within 5 seconds"
        tried = []
        for _ in range(40 * 60 // fresh.POLL_EVERY_S):         # forty minutes of one page asking at its period
            self.clock.forward(fresh.POLL_EVERY_S)
            before = self.reads()
            self.poll()
            self.fake.run_behind()
            if self.reads() > before:
                tried.append(self.clock.now)
        gaps = [round(b - a) for a, b in zip(tried, tried[1:])]
        self.assertEqual(gaps[:3], [60, 120, 240])             # each wait as long as the board has been failing, from the period
        self.assertEqual(set(gaps[3:]), {fresh.BOARD_BACKOFF_CEILING_S})
        del self.board.problems["who_am_i"]
        self.clock.forward(fresh.BOARD_BACKOFF_CEILING_S)
        self.poll()
        self.fake.run_behind()
        self.assertTrue(version_of(self.poll())["board_ok"])
        self.clock.forward(fresh.BOARD_EVERY_S)
        before = self.reads()
        self.poll()
        self.fake.run_behind()
        self.assertEqual(self.reads(), before + 1)             # back to the period at once

    def test_signed_out_the_poll_and_the_fragment_answer_401_json_never_a_redirect(self):
        stranger = helpers.Client(self.app)
        for path in ("/view/version", "/view/board"):
            response = stranger.get(path, HOST)
            self.assertEqual(response.status, 401, path)
            self.assertIsNone(response.header("Location"))
            self.assertEqual(json.loads(response.text), {"signed_in": False})
        self.assertEqual(self.fake.tasks, [])

    def test_a_poll_that_is_not_signed_in_never_has_the_board_read_even_when_a_read_is_due(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        stranger, forged = helpers.Client(self.app), helpers.Client(self.app)
        forged.jars[HOST] = {name: "A" * len(value) for name, value in self.client.jars[HOST].items()}      # a session that never was
        for client in (stranger, forged):
            for path in ("/view/version", "/view/board"):
                self.assertEqual(client.get(path, HOST).status, 401, path)
        self.assertEqual(self.fake.tasks, [])                # nobody signed in is asking: the board is left alone
        self.poll()
        self.assertEqual(len(self.fake.tasks), 1)            # and a read was due all along

    def test_a_read_that_broke_before_it_kept_anything_is_not_queued_again_by_every_poll_of_the_period(self):
        def broken(project, deadline):
            raise RuntimeError("a made-up fault in the board step")
        self.app.refresher._keep_board = broken
        self.clock.forward(fresh.BOARD_EVERY_S)
        queued = 0
        for _ in range(fresh.BOARD_EVERY_S // fresh.POLL_EVERY_S):
            self.poll()
            queued += self.fake.run_behind()
            self.clock.forward(fresh.POLL_EVERY_S - 1)
        self.assertEqual(queued, 1)
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.assertEqual(len(self.fake.tasks), 1)            # tried again a period later

    def test_a_read_still_running_a_period_later_is_not_followed_by_a_second_one(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.clock.forward(fresh.BOARD_EVERY_S)              # the read has been running that long
        self.poll()
        self.assertEqual(len(self.fake.tasks), 1)
        self.assertEqual(self.fake.run_behind(), 1)          # nothing was queued to follow it
        self.assertEqual(self.reads(), 1)

    def test_a_poll_is_a_get_and_changes_nothing_a_page_draws(self):
        before = version_of(self.poll())["version"]
        for _ in range(3):
            self.poll()
        self.assertEqual(version_of(self.poll())["version"], before)
        self.assertEqual(self.client.request("POST", "/view/version", HOST).status, 405)


class TheServicesTimerTest(RefreshCase):
    def setUp(self):
        super().setUp()
        self.on()

    def test_an_hour_with_no_page_asking_makes_no_board_read(self):
        for _ in range(60):
            self.clock.forward(60)
            self.fake.run_later()
        self.assertEqual(self.board.calls, [])

    def test_reads_stop_once_the_pages_stop_asking(self):
        for _ in range(3):
            self.clock.forward(fresh.BOARD_EVERY_S)
            self.poll()
            self.fake.run_behind()
        self.assertEqual(self.reads(), 3)
        for _ in range(60):
            self.clock.forward(60)
            self.fake.run_later()
        self.assertEqual(self.reads(), 3)

    def test_two_pages_asking_cost_one_read_per_period(self):
        carol = self.sign_in("carol")
        for _ in range(10):                                   # ten minutes of both pages asking every 20 seconds
            for _ in range(fresh.BOARD_EVERY_S // fresh.POLL_EVERY_S):
                self.clock.forward(fresh.POLL_EVERY_S)
                self.poll()
                self.poll(carol)
                self.fake.run_behind()
        self.assertEqual(self.reads(), 10)

    def test_two_pages_asking_at_once_before_the_read_has_run_queue_one_read(self):
        carol = self.sign_in("carol")
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.poll(carol)
        self.clock.forward(5)
        self.poll()
        self.assertEqual(len(self.fake.tasks), 1)
        self.fake.run_behind()
        self.assertEqual(self.reads(), 1)


def unit_prints(text):
    """{unit key: the fingerprint of its head} of a page or a fragment."""
    return dict(re.findall(r'data-qa-unit="([^"]+)" data-qa-fp="([^"]+)"', text))


def acts_prints(text):
    return dict(re.findall(r'<div class="qa-acts" id="acts-([^"]+)"[^>]*? data-qa-fp="([^"]+)"', text))


class TheVersionTest(RefreshCase):
    def setUp(self):
        super().setUp()
        self.on()

    def version(self, client=None):
        return version_of(self.poll(client))["version"]

    def read(self):
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.fake.run_behind()

    def test_a_read_that_found_nothing_new_does_not_change_it(self):
        before = self.version()
        self.read()
        self.read()
        self.assertEqual(self.reads(), 2)
        self.assertEqual(self.version(), before)

    def test_a_ticket_arriving_changes_it(self):
        before = self.version()
        self.board.rows_by_label["label-1"].append(tv.row(3, (n.L1,)))
        self.read()
        self.assertNotEqual(self.version(), before)

    def test_his_own_draft_changes_his_version(self):
        before = self.version()
        self.save(note="a new draft")
        self.assertNotEqual(self.version(), before)

    def test_ages_alone_do_not_change_it_but_the_ages_bucket_moves_on_its_own_period(self):
        first = version_of(self.poll())
        self.clock.forward(fresh.AGES_EVERY_S)
        self.read()
        later = version_of(self.poll())
        self.assertEqual(later["version"], first["version"])
        self.assertNotEqual(later["ages"], first["ages"])

    def test_a_change_the_clock_makes_with_no_write_changes_it(self):
        # A press whose comment is on the ticket and whose rest was not applied: ten minutes later Finish this press is offered,
        # with no write at all. The version is of what would be drawn, so it moves.
        self.board.clock = self.clock
        self.board.slow = (1, 10 ** 9)
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        before = self.version()
        self.clock.forward(11 * 60)
        self.assertNotEqual(self.version(), before)

    def test_the_version_is_one_value_for_a_fragment_and_a_poll_of_the_same_state(self):
        polled = self.version()
        drawn = re.search(r'data-qa-version="([^"]+)"', self.fragment().text).group(1)
        self.assertEqual(drawn, polled)


class TheFragmentTest(RefreshCase):
    def setUp(self):
        super().setUp()
        self.on()

    def test_it_holds_the_head_the_tab_row_and_every_panel_with_a_print_for_each_unit_and_reads_nothing(self):
        response = self.fragment()
        self.assertEqual(response.status, 200)
        text = response.text
        self.assertIn("<div data-qa-board-head>", text)
        self.assertIn('<nav class="qa-tabs"', text)
        self.assertEqual(set(re.findall(r'data-qa-panel="([^"]+)"', text)), {"p-p1", "planning"})
        self.assertEqual(set(unit_prints(text)), {"t-ACM-1", "t-ACM-2", "t-ACM-20", "new", "orphans"})
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.fake.tasks, [])
        self.assertNotIn("<html", text)

    def test_the_prints_are_the_same_on_the_page_and_in_the_fragment_and_across_draws_with_nothing_changed(self):
        page, one, two = self.page(), self.fragment().text, self.fragment().text
        self.assertEqual(unit_prints(one), unit_prints(two))
        self.assertEqual(acts_prints(one), acts_prints(two))
        self.assertEqual(unit_prints(page), unit_prints(one))
        self.assertEqual({key: value for key, value in acts_prints(page).items() if key != "top"}, acts_prints(one))

    def test_a_change_to_one_ticket_changes_only_its_prints(self):
        before = self.fragment().text
        self.board.comments_by_issue["id-2"].append(tv.comment("## What to try\nsomething new", "2026-12-01T11:00:00Z"))
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.fake.run_behind()
        after = self.fragment().text
        changed = {key for key, value in unit_prints(after).items() if unit_prints(before)[key] != value}
        self.assertEqual(changed, {"t-ACM-2"})

    def test_an_age_changes_only_the_second_half_of_a_print(self):
        before = unit_prints(self.fragment().text)["t-ACM-1"]
        self.clock.forward(3 * 3600)
        self.fake.run_behind()
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.fake.run_behind()
        after = unit_prints(self.fragment().text)["t-ACM-1"]
        self.assertEqual(before.split(".")[0], after.split(".")[0])
        self.assertNotEqual(before.split(".")[1], after.split(".")[1])

    def test_a_list_drawn_late_as_of_its_read_and_drawn_fresh_has_the_same_first_halves(self):
        self.clock.forward(5 * 60)                            # "Waiting 44 days as of 5 minutes ago": an age, not a change
        late = unit_prints(self.page())
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.poll()
        self.fake.run_behind()
        drawn = unit_prints(self.fragment().text)
        self.assertEqual({key: value.split(".")[0] for key, value in late.items()}, {key: value.split(".")[0] for key, value in drawn.items()})
        self.assertNotEqual(late["t-ACM-1"], drawn["t-ACM-1"])

    def test_a_tab_it_does_not_have_draws_the_default_and_echoes_nothing(self):
        text = self.fragment(tab="p-zz%22%3E%3Cb%3E").text
        self.assertNotIn("<b>", text)
        self.assertIn('data-qa-tab="p-p1" aria-current="page"', text)

    def test_a_held_press_that_settled_is_not_told_by_the_fragment(self):
        self.board.clock = self.clock
        self.board.slow = (55, 60)
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        press = self.registry_store().latest_press("id-1", "1")
        self.assertEqual(press.state, "unconfirmed")
        self.clock.forward(60)
        self.registry_store().finish_held(press.id, "settled by a read", presses.ENDED_COMMENT_SEEN)      # as the board step would
        self.fragment()
        self.assertEqual(self.registry_store().latest_press("id-1", "1").told, 0)


class TheWholeFlowTest(RefreshCase):
    """A ticket finishes and a new one arrives while the page is open; then the first comes back for its second round."""

    def setUp(self):
        super().setUp()
        self.on()

    def tick(self, seconds):
        """The page's asks for `seconds`, every POLL_EVERY_S, each followed by what the service queued behind it."""
        changed = []
        for _ in range(seconds // fresh.POLL_EVERY_S):
            self.clock.forward(fresh.POLL_EVERY_S)
            changed.append(version_of(self.poll())["version"])
            self.fake.run_behind()
        return changed

    def test_the_page_learns_of_each_change_within_the_periods_and_draws_it_from_the_fragment(self):
        start = version_of(self.poll())["version"]
        self.board.rows_by_label["label-1"] = []                                   # ACM-1 finished its first round
        self.board.rows_by_label["label-1"].append(tv.row(3, (n.L1,)))              # ACM-3 arrived
        self.board.comments_by_issue["id-3"] = [tv.comment("## What to try\ntry three")]
        seen = self.tick(fresh.BOARD_EVERY_S + fresh.POLL_EVERY_S)
        self.assertNotEqual(seen[-1], start)
        text = self.fragment().text
        self.assertIn("ACM-3", text)
        self.assertNotIn("acts-t-ACM-1", text)
        self.assertIn('data-qa-tab="p-p1"', text)
        self.assertRegex(text, r'data-qa-tab="p-p1"[^>]*>App <span class="qa-count">2<')
        self.board.rows_by_label["label-2"].append(tv.row(1, (n.L2,)))              # ACM-1 is back, for its final accept
        before = seen[-1]
        seen = self.tick(fresh.BOARD_EVERY_S + fresh.POLL_EVERY_S)
        self.assertNotEqual(seen[-1], before)
        text = self.fragment().text
        self.assertIn('<article class="qa-ticket qa-ticket-2" data-qa-unit="t-ACM-1"', text)
        self.assertRegex(text, r'data-qa-tab="p-p1"[^>]*>App <span class="qa-count">3<')


def unordered(value, path="page"):
    """Where in the page's value a print could differ from one process to the next: a set, or a value whose repr is its address."""
    if isinstance(value, (set, frozenset)):
        return [path]
    if " at 0x" in object.__repr__(value) and not isinstance(value, (str, int, float, bool, type(None), dict, list, tuple)) \
            and not dataclasses.is_dataclass(value) and not hasattr(value, "_fields"):
        return [path + " (%s)" % type(value).__name__]
    if isinstance(value, dict):
        return [one for key, item in value.items() for one in unordered(item, "%s.%s" % (path, key))]
    if dataclasses.is_dataclass(value):
        return [one for item in dataclasses.fields(value) for one in unordered(getattr(value, item.name), "%s.%s" % (path, item.name))]
    if isinstance(value, (list, tuple)):
        return [one for index, item in enumerate(value) for one in unordered(item, "%s[%d]" % (path, index))]
    return []


class ThePrintsAreStableTest(RefreshCase):
    """With pull requests kept, a pressed ticket whose runs were read, a carried draft, a held note and Finish this press offered, the
    version is the same from one poll to the next with nothing changed, and nothing it is made of is ordered by chance."""

    def setUp(self):
        super().setUp()
        self.on()

    def test_every_kind_of_section_prints_the_same_twice_and_holds_nothing_unordered(self):
        self.fake.githost("alpha").set_pulls("app", PullRequest("app", 7, OPEN, "ACM-2-work", "A change",
                                                                "https://git.example.test/acme/app/-/merge_requests/7/diffs"))
        self.save(ticket="id-2", round_="1", note="written in the first round")            # carried into round two's section
        self.board.clock = self.clock
        self.board.slow = (1, 10 ** 9)
        self.post("/press", ticket="id-1", kind="complete", inplace=True)                   # its comment lands, the rest never does
        self.board.run_rows = [{"issueId": "id-1", "agentId": "a-ref", "status": "running", "createdAt": "2027-01-15T08:00:00Z",
                                "startedAt": "2027-01-15T08:00:00Z", "finishedAt": None}]
        self.clock.forward(11 * 60)                                                         # Finish this press is offered
        self.page()
        self.fake.run_behind()
        self.page()
        self.fake.run_behind()
        request_page = self.client.get("/view/board", HOST).text
        self.assertIn("Pull request 7", request_page)
        self.assertIn("Finish this press", request_page)
        self.assertIn("written in the first round", request_page)
        first = version_of(self.poll())["version"]
        self.fake.run_behind()
        self.clock.forward(fresh.POLL_EVERY_S)
        self.assertEqual(version_of(self.poll())["version"], first)
        captured = {}
        real = fresh.version
        fresh_handlers.fresh.version = lambda page: captured.setdefault("page", page) and real(page)
        try:
            self.poll()
        finally:
            fresh_handlers.fresh.version = real
        self.assertEqual(unordered(captured["page"]), [])
