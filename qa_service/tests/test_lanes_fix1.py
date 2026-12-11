"""W-J5 fix-1: what QA found on the six-lane board, on the service's side. Every value is made up.

- The page and the fragment say that the `lanes` switch is on (`data-qa-lanes`, only then), so an open page whose switch is turned
  under it knows: off, it becomes today's stack in place; on, it says to reload (view.js, tests/js/lanes.test.js).
- `start-press` off: a Not started card says it waits to be started and that starting is not switched on here; nothing promises Start.
- A lane's closing line is said only when it is true of the cards in it, with counts in words.
- The open card's Close is a button (a GET form, so it works without script).
- A row of the open list whose status is no status the board has is counted as a row that could not be read.
- A card's lines are clamped to a few lines on screen; the whole text stays in the page (and in the panel)."""
import re
import unittest

import helpers
import test_lanes as tlr
import test_lanes_board as tb
import test_lanes_page as tp
import test_lanes_refresh as tl
from qa import fresh, lanes, lanes_page, presses
from qa.lanes import BLOCKED, IN_REVIEW, NOT_STARTED

HOST = tl.HOST


def lane(board, which):
    return [one for one in board["lanes"] if one["lane"] == which][0]


class MarkerTest(tb.BoardCase):
    def test_the_page_and_the_fragment_say_the_switch_is_on(self):
        self.store().set_switch(fresh.SWITCH, True)
        page = self.page(path="/?tab=p-p1")
        self.assertIn('<main class="qa qa-has-lanes" data-qa-lanes="%s">' % lanes_page.WIDE_QUERY, page)
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertRegex(fragment, r'^<div data-qa-fragment data-qa-version="[^"]+" data-qa-ages="\d+" data-qa-lanes>')

    def test_off_neither_says_it(self):
        self.store().set_switch(fresh.SWITCH, True)
        self.store().set_switch(lanes.SWITCH, False)
        self.refresh()
        page = self.page(path="/?tab=p-p1")
        self.assertIn('<main class="qa">', page)
        self.assertNotIn("data-qa-lanes", page)
        self.assertNotIn("data-qa-lanes", self.client.get("/view/board?tab=p-p1", HOST).text)

    def test_the_lanes_style_hides_a_section_only_under_the_marker(self):
        page = self.page(path="/?tab=p-p1")
        style = re.search(r"<style>\n/\* W-J5: the six-lane board.*?</style>", page, re.S).group(0)
        for rule in re.findall(r"[^{}]*\{[^{}]*display: none[^{}]*\}", style):
            selectors = rule.split("{")[0]
            if "data-qa-card-of" in selectors or "qa-stack-only" in selectors:
                for one in selectors.split(","):
                    self.assertIn(".qa-has-lanes", one, rule)


class MarkerWithTheBoardDownTest(tl.LanesCase):
    def test_a_board_that_cannot_be_read_still_carries_the_marker_and_the_style(self):
        self.board.problems["issues_with_label"] = "reading the tickets waiting for you could not be done: HTTP 502"
        page = self.page(path="/?tab=p-p1")
        self.assertNotIn('class="qa-board"', page)
        self.assertIn('data-qa-lanes="%s"' % lanes_page.WIDE_QUERY, page)
        self.assertIn("/* W-J5: the six-lane board", page)


class CloseIsAButtonTest(tb.BoardCase):
    def test_close_is_a_button_of_a_get_form_back_to_the_tab(self):
        page = self.page(path="/?tab=p-p1&card=ACM-1")
        article = re.search(r'<article [^>]*data-qa-card-of="t-ACM-1".*?</article>', page, re.S).group(0)
        self.assertIn('<form class="qa-card-close" method="get" action="/"><input type="hidden" name="tab" value="p-p1">'
                      '<button class="qa-btn" type="submit" data-qa-card-close="/?tab=p-p1">Close ACM-1</button></form>', article)
        self.assertNotIn("<a href=\"/?tab=p-p1\" data-qa-card-close", page)


class StartOffTest(unittest.TestCase):
    def test_a_not_started_card_says_starting_is_not_switched_on_and_nothing_promises_start(self):
        read = tp.kept_read(tp.kept("ACM-60", NOT_STARTED, labels=("fdr_start",), status="todo"))
        off = lanes_page.boards([], read, read_at=tp.NOW, runs=None, now=tp.NOW, framed=False, presses={}, start=False)[tp.TAB]
        card = tp.card(off, "ACM-60")
        self.assertIn(lanes_page.START_OFF, card["lines"])
        self.assertIsNone(card["acts"])
        fill = " ".join(words for _, words in lane(off, NOT_STARTED)["fills"])
        self.assertNotIn("press Start", fill)
        self.assertEqual(lane(off, NOT_STARTED)["closing"], "")
        on = lanes_page.boards([tp.waiting("ACM-60", "start")], read, read_at=tp.NOW, runs=None, now=tp.NOW, framed=False, presses={})[tp.TAB]
        self.assertNotIn(lanes_page.START_OFF, tp.card(on, "ACM-60")["lines"])
        self.assertIn("press Start", " ".join(words for _, words in lane(on, NOT_STARTED)["fills"]))
        self.assertEqual(lane(on, NOT_STARTED)["closing"], "Nothing here is built until you press Start.")


class StartOffPageTest(tl.LanesCase):
    def test_the_page_says_it_with_start_press_off(self):
        self.board.open_rows.append(tl.open_row(60, "todo", "a-par", ({"id": "label-s", "name": "fdr_start"},)))
        self.store().set_switch(presses.START_SWITCH, False)
        self.refresh()
        self.refresh()
        card = tb.card_of(self.page(path="/?tab=p-p1"), "ACM-60")
        self.assertIsNotNone(card)
        self.assertIn(lanes_page.START_OFF, card)
        self.assertNotIn("<button", card)


class ClosingLinesTest(unittest.TestCase):
    def board(self, entries=(), *tickets):
        return tp.board_of(entries, tp.kept_read(*tickets))

    def test_an_empty_lane_has_no_closing_line(self):
        board = self.board()
        self.assertEqual([one["closing"] for one in board["lanes"]], [""] * 6)

    def test_blocked_counts_what_waits_for_him_and_what_waits_on_another_ticket(self):
        answer = tp.kept("ACM-415", BLOCKED, labels=("fdr_blocked",), status="blocked", blockers=1, blocker="ACM-402")
        link = tp.kept("ACM-409", BLOCKED, status="blocked", blockers=1, blocker="ACM-401")
        link2 = tp.kept("ACM-410", BLOCKED, status="blocked", blockers=1, blocker="ACM-401")
        stopped = tp.kept("ACM-408", BLOCKED, status="blocked")
        self.assertEqual(lane(self.board((), answer, link, link2), BLOCKED)["closing"],
                         "One waits for your answer. The others wait for another ticket and start by themselves.")
        self.assertEqual(lane(self.board((), answer, link), BLOCKED)["closing"],
                         "One waits for your answer. The other waits for another ticket and starts by itself.")
        self.assertEqual(lane(self.board((), answer), BLOCKED)["closing"], "One waits for your answer.")
        self.assertEqual(lane(self.board((), link, link2), BLOCKED)["closing"], "Two wait for another ticket and start by themselves.")
        # one stopped beside them: "the others" would not be true of it, so each part is counted on its own
        self.assertEqual(lane(self.board((), answer, link, stopped), BLOCKED)["closing"],
                         "One waits for your answer. One waits for another ticket and starts by itself.")
        self.assertEqual(lane(self.board((), stopped), BLOCKED)["closing"], "")

    def test_in_review_and_not_started_only_with_a_card(self):
        board = self.board((), tp.kept("ACM-406", IN_REVIEW, holder="FW_Refactor_Developer"))
        self.assertEqual(lane(board, IN_REVIEW)["closing"], "Code review and clean-up after your QA. Each comes to Acceptance next.")
        self.assertEqual(lane(board, NOT_STARTED)["closing"], "")
        started = tp.board_of([tp.waiting("ACM-60", "start")], tp.kept_read())
        self.assertEqual(lane(started, NOT_STARTED)["closing"], "Nothing here is built until you press Start.")

    def test_counts_in_words(self):
        self.assertEqual([lanes_page.in_words(n) for n in (1, 2, 12, 13)], ["One", "Two", "Twelve", "13"])


class UnknownStatusTest(unittest.TestCase):
    def test_a_status_the_board_has_not_is_counted_and_a_closed_one_is_not(self):
        kept = tlr.read([tlr.row(1), tlr.row(2, status="weird"), tlr.row(3, status="done"), tlr.row(4, status="cancelled")])
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-1"])
        self.assertEqual(kept.unreadable, 1)


class ClampTest(tb.BoardCase):
    def test_a_cards_lines_are_clamped_on_screen_and_whole_in_the_page(self):
        long = "word " * 240
        self.board.comments_by_issue["id-1"] = [tl.tv.comment("## What to try\n" + long)]
        self.refresh()
        page = self.page(path="/?tab=p-p1")
        self.assertRegex(page, r"\.qa-card-line \{[^}]*-webkit-line-clamp: 4;")
        self.assertIn(long.strip()[:180], tb.card_of(page, "ACM-1"))


if __name__ == "__main__":
    helpers.unittest.main()
