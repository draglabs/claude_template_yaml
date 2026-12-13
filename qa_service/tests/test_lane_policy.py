"""W-J24: a lane's head shows fact; the policy is a tooltip. Through the WSGI app against the fake board, the switch `lane-tag-filter` off
and on. Every value is made up.

Every tag drawn in a lane (its head and its body, outside the tooltip) is one a card in that lane carries now, so a lane with no cards
draws no tags. The spec's table for the status (the tags it is meant to hold, and who acts) is the tooltip on the lane's name: a button
that names the tooltip as its description (a screen reader reads it), the tooltip itself drawn from lanes_page.POLICY, which is made of
lanes.LANE_TAGS and lanes_page.WHOSE. Not behind a switch.

The board of tn.Case and lane_board, on App's tab: Backlog and Todo hold no card; In Review holds ACM-1 (fdr_qa_1), ACM-2 (fdr_qa_2) and
ACM-42 (no tag); In Progress ACM-41 (no tag); Blocked ACM-43 (no tag, it waits on ACM-41)."""
import re

from markupsafe import escape

import helpers  # noqa: F401  (the service on the path)
import test_lanes_board as tb
from qa import lane_filter, lanes, lanes_page

LANE = re.compile(r'<section class="qa-lane[^"]*"[^>]*>.*?</section>', re.S)
TIP = re.compile(r'<div class="qa-lane-policy" role="tooltip" id="([^"]+)">(.*?)</div>', re.S)
NAME = re.compile(r'<h3 id="([^"]+)"><span class="qa-lane-n">(\d)</span> <button class="qa-lane-name" type="button" '
                  r'aria-describedby="([^"]+)" data-qa-lane-name="([^"]+)">([^<]+)</button></h3>')
ORDER = lanes.LANES + (lanes_page.DONE,)


def lanes_drawn(board):
    return LANE.findall(board)


def outside_tip(lane):
    return TIP.sub("", lane)


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


class Case(tb.BoardCase):
    def drawn(self, on):
        self.store().set_switch(lane_filter.SWITCH, on)
        return tb.board_of(self.page(path="/?tab=p-p1"), "p-p1")


class FactTest(Case):
    def test_a_lane_draws_only_the_tags_its_cards_carry_and_an_empty_lane_none_switch_off_and_on(self):
        for on in (False, True):
            with self.subTest(on=on):
                found = lanes_drawn(self.drawn(on))
                self.assertEqual(len(found), 6)
                for lane in found[:5]:
                    shown = outside_tip(lane)
                    cards = re.findall(r'<li class="qa-card" data-qa-card=.*?</li><!-- /card -->', shown, re.S)
                    carried = {tag for card in cards for tag in re.findall(r"<code><bdi>([^<]+)</bdi></code>", card)}
                    head = shown[:shown.index('<div class="qa-lane-body">')]
                    body = re.sub(r'<ol class="qa-cards">.*</ol>', "", shown[shown.index('<div class="qa-lane-body">'):], flags=re.S)
                    self.assertNotIn("<code>", body)                                  # nothing in the body but the cards names a tag
                    self.assertNotIn("No tags", shown)
                    self.assertNotIn("qa-lane-fill", shown)
                    in_head = set(re.findall(r"<code>(?:<bdi>)?([^<]+)", head))
                    in_head |= {words for words in re.findall(r'data-qa-lane-tag="[^"]+"><bdi>([^<]+)</bdi>', head) if words != "no tag"}
                    self.assertLessEqual(in_head, carried)
                    if not cards:
                        self.assertEqual(in_head, set())
                        self.assertNotIn("qa-lane-tag", head)


class TooltipTest(Case):
    def test_each_lane_name_is_a_button_described_by_its_tooltip_switch_off_and_on(self):
        for on in (False, True):
            with self.subTest(on=on):
                found = lanes_drawn(self.drawn(on))
                self.assertEqual([NAME.search(lane).group(4) for lane in found], list(ORDER))
                for lane in found:
                    heading, _, described, key, name = NAME.search(lane).groups()
                    tip = TIP.search(lane)
                    self.assertIsNotNone(tip, key)
                    self.assertEqual(tip.group(1), described)
                    self.assertEqual(described, heading + "-policy")
                    self.assertEqual(lane.count('id="%s"' % described), 1)
                    # A tooltip is the name's description, not a disclosure: nothing here is said to be collapsed.
                    self.assertNotIn("aria-expanded", lane)
                    # The tooltip is in the head, not in the heading: the lane's name (aria-labelledby the heading) stays its name.
                    self.assertNotIn("qa-lane-policy", lane[lane.index("<h3"):lane.index("</h3>")])
                    self.assertLess(lane.index('class="qa-lane-policy"'), lane.index('<div class="qa-lane-body">'))

    def test_the_tooltips_words_are_the_spec_table_from_the_one_place(self):
        found = {NAME.search(lane).group(4): TIP.search(lane).group(2) for lane in lanes_drawn(self.drawn(False))}
        self.assertEqual({key: plain(words) for key, words in found.items()}, {
            "backlog": "Tags meant for this lane: none. Who acts: Nobody, until you start it.",
            "todo": "Tags meant for this lane: none. Who acts: Its builder picks it up.",
            "in_progress": "Tags meant for this lane: dev_build dev_refactor lead_review. Who acts: The builder, refactor developer or Lead.",
            "in_review": "Tags meant for this lane: fdr_qa_1 fdr_qa_2. Who acts: You.",
            "blocked": "Tags meant for this lane: fdr_blocked fdr_question str_question, or none when it waits on another ticket. "
                       "Who acts: You, the Strategist, or another ticket.",
            "done": "Tags meant for this lane: none. Who acts: Nobody.",
        })
        self.assertIn("<code>dev_build</code> <code>dev_refactor</code> <code>lead_review</code>", found["in_progress"])
        for lane in ORDER:
            self.assertIn(str(escape(lanes_page.WHOSE[lane])), found[lane])
            for tag in lanes.LANE_TAGS.get(lane, ()):
                self.assertIn("<code>%s</code>" % tag, found[lane])

    def test_the_done_lanes_whose_line_is_the_one_word(self):
        done = lanes_drawn(self.drawn(False))[5]
        self.assertIn('<p class="qa-lane-whose">%s</p>' % lanes_page.WHOSE[lanes_page.DONE], done)

    def test_the_tooltips_rules_come_with_the_board_head_so_a_page_drawn_before_gets_them_with_the_first_fragment(self):
        # Not behind a switch: a page open across the deploy gets the new heads by the poll's fragment, and their rules with them.
        for on in (False, True):
            with self.subTest(on=on):
                self.store().set_switch(lane_filter.SWITCH, on)
                fragment = self.client.get("/view/board?tab=p-p1", tb.HOST).text
                head = fragment[fragment.index("data-qa-board-head"):fragment.index("<!-- board head -->")]
                self.assertIn(".qa-lane-policy { position: absolute;", head)
                self.assertIn(".qa-lane-head { position: relative; }", head)
                # Right under the name in both switch states (the head's second row), not under the filter's buttons: a short move.
                self.assertRegex(head, r"\.qa-lane-policy \{ position: absolute; grid-row: 2 / 3; grid-column: 1 / -1; top: 100%;")
                self.assertEqual(self.page(path="/?tab=p-p1").count(".qa-lane-policy { position: absolute;"), 1)

    def test_the_page_is_the_same_switch_off_and_on_but_for_the_filter(self):
        off, on = self.drawn(False), self.drawn(True)
        def strip(text):
            text = re.sub(r'<form class="qa-lane-tags".*?</form>', "", re.sub(r' data-qa-fp="[^"]*"', "", text), flags=re.S)
            return re.sub(r"\s+", " ", text)
        self.assertEqual(strip(off), strip(on))
