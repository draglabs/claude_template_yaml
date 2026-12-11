"""W-J19: a seventh lane, Complete, ends each tab's board: the tab's ten most recently closed tickets from the Archive's kept closed
list, newest first, each a link to its place in the Archive, and under them a link to the whole Archive. Not counted, no press, no
panel. Drawn from the SAME kept list by the SAME step and floor as the Archive: showing a board makes that read due as showing an
Archive does. Through the WSGI app against the fake board, on a fake clock; every value is made up."""
import json
import re
from contextlib import closing

from markupsafe import escape

import test_archive as ta
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_phase as tp
from qa import archive
from qa.answer import Answer

HOST = ta.HOST


def complete_of(text, tab):
    """The Complete lane of a tab's board."""
    found = re.search(r'<section class="qa-lane qa-lane-complete"[^>]*>.*?</section><!-- /complete -->', tb.board_of(text, tab), re.S)
    assert found, tab
    return found.group(0)


def listed(lane):
    return re.findall(r'<li class="qa-card qa-card-closed" data-qa-closed="a-([^"]+)"', lane)


def counts(text):
    return dict(re.findall(r'data-qa-tab="([^"]+)"[^>]*>[^<]*<span class="qa-count">(\d+)<', text))


class Case(ta.Case):
    def setUp(self):
        super().setUp()
        self.page()                     # ta.Case begins with the list not read: a board shown reads it
        self.fake.run_behind()
        self.board.calls.clear()

    def board_page(self, path="/?tab=p-p1"):
        return self.page(path=path)


class LaneTest(Case):
    def test_each_board_ends_with_complete_the_tabs_ten_newest_closed_newest_first(self):
        text = self.board_page()
        lane = complete_of(text, "p-p1")
        self.assertEqual(listed(lane), ["ACM-%d" % number for number in range(125, 115, -1)])
        self.assertIn('<span class="qa-lane-n">7</span> Complete</h3>', lane)
        # It is the last lane of the row, after the six.
        app = tb.board_of(text, "p-p1")
        self.assertLess(app.rindex("Acceptance</h3>"), app.index("Complete</h3>"))
        # Planning has none closed here: its lane says what the Archive says of an empty list.
        self.assertIn(str(escape(archive.EMPTY)), complete_of(text, "planning"))
        self.assertEqual(listed(complete_of(text, "planning")), [])

    def test_a_card_is_drawn_as_the_others_are_and_links_to_its_place_in_the_archive(self):
        lane = complete_of(self.board_page(), "p-p1")
        card = re.search(r'<li class="qa-card qa-card-closed" data-qa-closed="a-ACM-125">.*?</li>', lane, re.S).group(0)
        self.assertIn('<a class="qa-card-id" href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-125#a-ACM-125">ACM-125</a>', card)
        self.assertIn('<p class="qa-card-title"><bdi>Closed ticket 125</bdi></p>', card)
        self.assertIn("Accepted 2026-11-25 10:00 UTC,", card)                 # the Archive's own words for when it closed
        self.assertNotIn("<button", card)
        self.assertNotIn("data-qa-card=", card)                                # never one of the cards the page counts or opens
        self.assertIn('<a href="/?tab=p-p1&amp;sub=archive">The whole Archive</a>', lane)

    def test_fewer_than_ten_shows_those(self):
        self.board.rows_by_status["done"] = [ta.closed(301, day=31), ta.closed(302, day=32)]
        self.clock.forward(archive.LIST_EVERY_S)
        self.board_page()
        self.fake.run_behind()
        self.assertEqual(listed(complete_of(self.board_page(), "p-p1")), ["ACM-302", "ACM-301"])

    def test_a_long_title_is_cut_on_the_card_and_board_text_is_escaped(self):
        self.board.rows_by_status["done"] = [ta.closed(301, day=31, title='"><script>x</script>' + "y" * 1000)]
        self.clock.forward(archive.LIST_EVERY_S)
        self.board_page()
        self.fake.run_behind()
        lane = complete_of(self.board_page(), "p-p1")
        self.assertNotIn("<script>x", lane)
        title = re.search(r'<p class="qa-card-title"><bdi>(.*?)</bdi></p>', lane).group(1)
        self.assertLess(len(title), 400)

    def test_the_stacked_list_and_the_window_draw_nothing_of_it_outside_the_board(self):
        for path in ("/?tab=p-p1", "/?frame=1&tab=p-p1"):
            text = self.page(path=path)
            outside = re.sub(r'<div class="qa-board" data-qa-board=.*?<!-- /board -->', "", text, flags=re.S)
            self.assertNotIn("qa-lane-complete", outside, path)
            self.assertNotIn("The whole Archive", outside, path)


class NotCountedTest(Case):
    def test_not_in_the_head_the_tabs_number_or_the_default_tab(self):
        text = self.page(path="/")
        before = (counts(text), re.search(r'<span class="qa-board-number">(\d+)</span>', tb.board_of(text, "p-p1")).group(1),
                  re.search(r'data-qa-tab="([^"]+)" aria-current="page"', text).group(1))
        self.board.rows_by_status["done"] = []
        self.clock.forward(archive.LIST_EVERY_S)
        self.page(path="/")
        self.fake.run_behind()
        text = self.page(path="/")
        self.assertEqual(listed(complete_of(text, "p-p1")), [])
        after = (counts(text), re.search(r'<span class="qa-board-number">(\d+)</span>', tb.board_of(text, "p-p1")).group(1),
                 re.search(r'data-qa-tab="([^"]+)" aria-current="page"', text).group(1))
        self.assertEqual(before, after)

    def test_a_viewer_sees_it_as_a_presser_does(self):
        presser = complete_of(self.board_page(), "p-p1")
        viewer = self.sign_in("bob")
        self.assertEqual(complete_of(self.page(client=viewer, path="/?tab=p-p1"), "p-p1"), presser)

    def test_card_naming_a_closed_ticket_opens_nothing_on_the_board(self):
        text = self.page(path="/?tab=p-p1&card=ACM-125")
        self.assertNotRegex(text, r"<article [^>]*data-qa-open-card")
        self.assertNotIn("card=ACM-125", text)


class ReadTest(Case):
    def test_a_board_shown_reads_the_closed_list_once_behind_it_and_never_in_its_request(self):
        self.clock.forward(archive.LIST_EVERY_S)
        self.board.calls.clear()
        self.board_page()
        self.assertEqual(self.names("closed_tickets"), [])                    # the page does not wait for it
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_the_poll_of_a_board_reads_it_once_a_period_the_same_floor_as_the_archive(self):
        self.board.calls.clear()
        for _ in range(3):
            self.clock.forward(60)
            self.client.get("/view/version", HOST)
            self.client.get("/view/version?tab=p-p1&sub=archive", HOST)        # an Archive shown too: no second read
            self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), [])
        self.clock.forward(archive.LIST_EVERY_S - 180)
        self.client.get("/view/version", HOST)
        self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])
        self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_an_archive_read_counts_for_the_board_and_the_board_read_for_the_archive(self):
        self.clock.forward(archive.LIST_EVERY_S)
        self.board.calls.clear()
        self.archive()
        self.fake.run_behind()
        self.board_page()
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_a_viewer_s_board_causes_the_same_one_read(self):
        self.clock.forward(archive.LIST_EVERY_S)
        self.board.calls.clear()
        viewer = self.sign_in("bob")
        self.page(client=viewer, path="/?tab=p-p1")
        viewer.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_with_no_waiting_list_kept_no_board_is_drawn_and_nothing_is_read_for_its_lane(self):
        # The board has never answered: the page draws no board. An open then reads the board in its request, under the project's
        # read lock; a closed read behind a page that shows no lane would hold that lock against it (measured: 12 s on the next open).
        with closing(self.store()._connect()) as conn:
            conn.execute("delete from board_list")
            conn.execute("delete from archive_list")
        self.board.problems.update({name: "the board is down in this test" for name in ("labels", "issues_with_label", "who_am_i")})
        self.clock.forward(60)
        self.board.calls.clear()
        text = self.page(path="/")
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertNotIn("qa-lane-complete", text)
        self.assertEqual(self.names("closed_tickets"), [])
        # an Archive opened is a person asking for the list: read, as before
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_a_failed_read_is_tried_again_after_the_boards_own_wait_as_the_archives_is(self):
        # W-J20: failing since the last good read for a whole period (LIST_EVERY_S), it waits as long again: the board's own back-off.
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.clock.forward(archive.LIST_EVERY_S)
        self.board.calls.clear()
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.clock.forward(archive.LIST_EVERY_S - 1)
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])
        self.clock.forward(1)
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets", "closed_tickets"])

    def poll_for(self, seconds, every=20):
        """A board open and polling every `every` seconds for `seconds`, on the fake clock: how many closed reads were tried."""
        self.board.calls.clear()
        for _ in range(int(seconds // every)):
            self.client.get("/view/version", HOST)
            self.fake.run_behind()
            self.clock.forward(every)
        return len(self.names("closed_tickets"))

    def test_an_hour_of_the_board_failing_the_closed_read_is_tried_about_twelve_times_not_sixty(self):
        # W-J20: before, a failing closed read was tried once a minute, flat: 60 tries an hour per project with any board open. Now it
        # backs off by the board's own rule (fresh.backed_off_wait): as long as it has been failing, at least a minute, at most five.
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.clock.forward(archive.LIST_EVERY_S - 20)
        tries = self.poll_for(3600)
        self.assertLessEqual(tries, 13)
        self.assertGreaterEqual(tries, 11)
        # The board back: the next try succeeds, and it is read again only once a period from there.
        del self.board.problems["closed_tickets"]
        self.assertLessEqual(self.poll_for(archive.LIST_EVERY_S), 2)
        self.assertEqual(self.poll_for(3600), 12)

    def test_a_failure_right_after_a_good_read_waits_a_minute_then_longer_then_five_minutes(self):
        # A read asked early (a note sent from the Archive) that fails: a minute first, then as long as it has been failing, to five.
        tries, at, read_at = [], 1000.0 + 10, 1000.0
        while at < read_at + 3600:
            tries.append(at)
            at = next(t for t in (at + step for step in range(1, 400)) if archive.list_due(read_at, at, "down", None, t))
        waits = [round(b - a) for a, b in zip(tries, tries[1:])]
        self.assertEqual(waits[:4], [60, 70, 140, 280])
        self.assertEqual(set(waits[4:]), {300})


    def test_a_list_never_read_is_tried_again_a_minute_after_each_failure(self):
        # Nothing is kept to show meanwhile, so its first show is never put off by the back-off (the board's own read: the same).
        for failing_for in (0, 600, 7200):
            tried = 1000.0 + failing_for
            self.assertFalse(archive.list_due(None, tried, "down", None, tried + archive.LIST_RETRY_S - 1))
            self.assertTrue(archive.list_due(None, tried, "down", None, tried + archive.LIST_RETRY_S))

class StatesTest(Case):
    def never_read(self):
        """The store as before any read of the closed list."""
        with closing(self.store()._connect()) as conn:
            conn.execute("delete from archive_list")

    def test_a_first_open_draws_at_once_and_the_lane_fills_after_its_read(self):
        # A project whose closed list was never read: the page is drawn with the lane saying so; the read is behind it.
        head = re.sub(r'data-qa-fp="[^"]*"', "", tb.board_of(self.page(path="/?tab=p-p1"), "p-p1")).split('<div class="qa-lanes">')[0]
        self.never_read()
        self.board.calls.clear()
        text = self.page(path="/?tab=p-p1")
        lane = complete_of(text, "p-p1")
        self.assertIn(str(escape(archive.BEING_READ)), lane)
        self.assertEqual(listed(lane), [])
        self.assertEqual(re.sub(r'data-qa-fp="[^"]*"', "", tb.board_of(text, "p-p1")).split('<div class="qa-lanes">')[0], head)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])
        self.assertEqual(listed(complete_of(self.page(path="/?tab=p-p1"), "p-p1"))[:1], ["ACM-125"])

    def test_a_failed_read_says_so_and_keeps_the_last_list(self):
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.clock.forward(archive.LIST_EVERY_S)
        self.board_page()
        self.fake.run_behind()
        lane = complete_of(self.board_page(), "p-p1")
        self.assertIn("The Archive could not be read just now, so this is the last list read: ", lane)
        self.assertIn("HTTP 502", lane)
        self.assertEqual(len(listed(lane)), 10)

    def test_a_failed_first_read_says_so_and_shows_none(self):
        self.never_read()
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.board_page()
        self.fake.run_behind()
        lane = complete_of(self.board_page(), "p-p1")
        self.assertIn("The Archive could not be read just now: ", lane)
        self.assertIn("HTTP 502", lane)
        self.assertEqual(listed(lane), [])


class VersionTest(Case):
    def version(self):
        return json.loads(self.client.get("/view/version", HOST).text)["version"]

    def test_the_version_moves_for_the_lane_only_when_the_kept_list_is_read_again_and_differs(self):
        first = self.version()
        self.clock.forward(archive.LIST_EVERY_S)
        self.version()
        self.fake.run_behind()                                                # read again: the same list
        self.assertEqual(self.version(), first)
        self.board.rows_by_status["done"] = self.rows + [ta.closed(126)]
        self.board.issues["id-126"] = ta.closed(126)
        self.clock.forward(60)
        self.version()
        self.fake.run_behind()
        self.assertEqual(self.version(), first)                               # not re-read yet: nothing moves
        self.clock.forward(archive.LIST_EVERY_S)
        self.version()
        self.fake.run_behind()
        self.assertNotEqual(self.version(), first)
        self.assertEqual(listed(complete_of(self.board_page(), "p-p1"))[:1], ["ACM-126"])

    def test_a_closed_ticket_the_lane_does_not_show_moves_nothing(self):
        # The list is read again every five minutes: a change below a tab's first ten is no reason to draw an open page again.
        first = self.version()
        self.rows[115 - 101]["title"] = "the eleventh, renamed"              # ACM-115, the eleventh newest of App
        self.rows[0]["title"] = "the oldest, renamed"
        self.clock.forward(archive.LIST_EVERY_S)
        self.version()
        self.fake.run_behind()
        self.assertIn("the eleventh, renamed", self.store().load_archive().body)
        self.assertEqual(self.version(), first)

    def test_the_page_the_poll_and_the_fragment_agree(self):
        text = self.board_page()
        drawn = re.search(r'data-qa-version="([^"]+)"', text).group(1)
        self.assertEqual(self.version(), drawn)
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertEqual(re.search(r'data-qa-version="([^"]+)"', fragment).group(1), drawn)
        self.assertEqual(complete_of(fragment, "p-p1"), complete_of(text, "p-p1"))


class NarrowedTest(tp.PhaseCase):
    def setUp(self):
        super().setUp()
        self.board.rows_by_status = {"done": [ta.closed(301, day=31, goalId="goal-1"), ta.closed(302, day=32, goalId="goal-2"),
                                              ta.closed(303, day=33), ta.closed(304, day=34, goalId="goal-1")]}
        self.goals({41: "goal-1", 2: "goal-2"})
        self.clock.forward(archive.LIST_EVERY_S)
        self.refresh()
        self.refresh()

    def test_narrowed_it_shows_the_phases_closed_tickets_and_its_links_keep_the_phase(self):
        lane = complete_of(self.page(path="/?tab=p-p1&phase=goal-1"), "p-p1")
        self.assertEqual(listed(lane), ["ACM-304", "ACM-301"])
        self.assertIn('href="/?tab=p-p1&amp;sub=archive&amp;phase=goal-1&amp;shown=10&amp;open=ACM-304#a-ACM-304"', lane)
        self.assertIn('<a href="/?tab=p-p1&amp;sub=archive&amp;phase=goal-1">The whole Archive</a>', lane)
        self.assertIn("<bdi>exec-first</bdi>", lane)                          # its phase's chip, as the open cards carry it
        whole = complete_of(self.page(path="/?tab=p-p1"), "p-p1")
        self.assertEqual(listed(whole), ["ACM-304", "ACM-303", "ACM-302", "ACM-301"])

    def test_a_list_kept_before_goals_were_kept_is_shown_whole_and_says_so(self):
        kept = self.store().load_archive()
        body = json.loads(kept.body)
        body.pop("goals")
        self.store().save_archive(kept.read_at, json.dumps(body))
        lane = complete_of(self.page(path="/?tab=p-p1&phase=goal-1"), "p-p1")
        self.assertEqual(listed(lane), ["ACM-304", "ACM-303", "ACM-302", "ACM-301"])
        self.assertIn(str(escape(archive.EVERY_PHASE)), lane)

    def test_the_archive_s_own_print_is_untouched_by_the_goals(self):
        kept = archive.Kept.from_json(self.store().load_archive().body)
        self.assertEqual(dict(kept.goals), {"id-301": "goal-1", "id-302": "goal-2", "id-304": "goal-1"})
        self.assertNotIn("goal", repr(kept.entries))


class GoalsKeptTest(tp.PhaseCase):
    def test_only_a_row_the_list_keeps_gives_its_ticket_a_goal(self):
        # The goals are bounded and checked with the list: a row the list refuses (another company's, another board's, not closed, not a
        # ticket name) writes nothing, even under the id of a ticket that is kept; of two rows of one ticket the first counts, as for
        # the entry; a goal id is kept only as the open list keeps one (no longer than archive.GOAL_MAX, usable as sent).
        ours = ta.closed(301, day=31, goalId="goal-1")
        self.board.rows_by_status = {"done": [
            dict(ours, companyId="another", goalId="goal-2"), dict(ours, identifier="XYZ-301", goalId="goal-2"),
            dict(ours, status="todo", goalId="goal-2"), dict(ours, identifier="ACM-<b>", goalId="goal-2"),
            ours, dict(ours, goalId="goal-2"),
            ta.closed(302, day=30, goalId="g" * (archive.GOAL_MAX + 1)), ta.closed(303, day=29, goalId=" goal-1"),
            ta.closed(304, day=28, goalId={"id": "goal-1"}), ta.closed(305, day=27),
            ta.closed(306, day=26, companyId="another", goalId="goal-1")]}
        self.clock.forward(archive.LIST_EVERY_S)
        self.refresh()
        self.refresh()
        kept = archive.Kept.from_json(self.store().load_archive().body)
        self.assertEqual([one.identifier for one in kept.entries], ["ACM-301", "ACM-302", "ACM-303", "ACM-304", "ACM-305"])
        self.assertEqual(dict(kept.goals), {"id-301": "goal-1"})

    def test_the_goals_are_bounded_with_the_list(self):
        # A board that sends more closed tickets than it was asked for: the list keeps its newest LIST_BOUND, and goals only for those.
        self.board.rows_by_status = {"done": [ta.closed(1000 + number, day=1 + number % 28, goalId="goal-1")
                                              for number in range(archive.LIST_BOUND + 25)]}
        self.board.closed_tickets = lambda limit: Answer(value=list(self.board.rows_by_status["done"]))
        self.clock.forward(archive.LIST_EVERY_S)
        self.refresh()
        self.refresh()
        kept = archive.Kept.from_json(self.store().load_archive().body)
        self.assertEqual(len(kept.entries), archive.LIST_BOUND)
        self.assertEqual({ticket for ticket, _ in kept.goals}, {one.id for one in kept.entries})


class LayoutTest(Case):
    def test_seven_lanes_share_the_row_and_below_1280_the_row_is_tightened_not_the_breakpoint_moved(self):
        from qa import lanes_page
        text = self.board_page()
        self.assertIn("grid-template-columns: repeat(7, minmax(0, 1fr))", text)
        self.assertEqual((lanes_page.WIDE_PX, lanes_page.TIGHT_QUERY), (1100, "(max-width: 1279px)"))
        tight = re.search(r"@media \(max-width: 1279px\) \{(.*?)\n\}", text, re.S).group(1)
        for rule in re.findall(r"[^{}]+\{[^{}]*\}", tight):
            self.assertIn("body:not(.qa-framed) main.qa", rule)              # the board's own, never the stack's or the window's
        self.assertIn(".qa-lane-head h3 { font-size: .9rem; }", tight)


class LongCountTest(tp.PhaseCase):
    def test_a_lane_counting_a_hundred_or_more_gives_its_name_the_whole_head(self):
        # Measured in Chromium: beside a three-digit count "Acceptance" broke inside the word (on six lanes at 1100 and 1120 px; on
        # seven also at 1280 and 1300). Such a head puts its count beside the line above the name; no other head changes.
        heads = lambda text: re.findall(r'<div class="(qa-lane-head[^"]*)">\s*<p class="qa-lane-whose">[^<]*</p>\s*<h3[^>]*>'      # noqa: E731
                                        r'<span class="qa-lane-n">\d</span> ([^<]+)</h3>\s*<p class="qa-lane-count">(\d+)', text)
        self.board.open_rows += [tl.open_row(number) for number in range(500, 598)]
        self.refresh()
        before = heads(tb.board_of(self.page(path="/?tab=p-p1"), "p-p1"))
        self.assertEqual({(cls, count) for cls, name, count in before if name == "In progress"}, {("qa-lane-head", "99")})
        self.board.open_rows.append(tl.open_row(598))
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertEqual([(cls, count) for cls, name, count in heads(tb.board_of(text, "p-p1")) if name == "In progress"],
                         [("qa-lane-head qa-lane-head-long", "100")])
        self.assertEqual({cls for cls, name, _ in heads(tb.board_of(text, "p-p1")) if name != "In progress"}, {"qa-lane-head"})
        self.assertIn(".qa-lane-head-long h3 { grid-column: 1 / -1; }", text)
        self.assertIn(".qa-lane-head-long .qa-lane-count { grid-row: 1; }", text)
