"""W-J21: looks the rebuild's QA passes recorded, as far as the page's markup and stylesheet carry them. What they look like is proved
in a real browser (the item's self-test: lane heads of one height at 1100, 1279, 1280 and 1440; every card and panel button reached
by Tab not under the chat button; a card's button label on one line from 1100 to 1279). Through the WSGI app against the fake board;
every value is made up."""
import re

import test_complete_lane as tc
import test_lanes_board as tb
import test_team_round_http as tt
from chat_case import ALPHA, ChatCase


def rules(text, selector):
    """The declarations of every rule of the page's stylesheets whose selector list holds `selector` exactly."""
    found = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", text, flags=re.S)):
        if selector in [one.strip() for one in selectors.split(",")]:
            found.append(body.strip())
    return found


def media(text, query):
    found = re.search(r"@media %s \{(.*?)\n\}" % re.escape(query), text, re.S)
    assert found, query
    return found.group(1)


class LaneHeadsTest(tc.Case):
    """Point 1: the heads of a row are one height. A lane is its head and its body, the lanes' grid has the two as its rows (each lane a
    subgrid of them), so every head is as tall as the row's tallest, whatever its words or count; a word is never broken in a head."""

    def test_every_lane_is_its_head_then_its_body_the_complete_lane_too(self):
        board = tb.board_of(self.board_page(), "p-p1")
        lanes = re.findall(r'<section class="qa-lane[^"]*"[^>]*>(.*?)</section>', board, re.S)
        self.assertEqual(len(lanes), 7)
        for lane in lanes:
            self.assertRegex(lane, re.compile(r'^\s*<div class="qa-lane-head[^"]*">.*?</div>\s*<div class="qa-lane-body">.*</div>\s*$', re.S))
            body = re.search(r'<div class="qa-lane-body">(.*)</div>\s*$', lane, re.S).group(1)
            self.assertIn('class="qa-lane-fill"', body)

    def test_the_lanes_grid_aligns_the_heads_as_one_row(self):
        text = self.board_page()
        self.assertIn("grid-template-rows: subgrid", " ".join(rules(text, ".qa-lane")))
        self.assertIn("grid-row: span 2", " ".join(rules(text, ".qa-lane")))
        # Who the lane is for has the head's whole width; the name and its count share the line under it, at the head's foot.
        self.assertIn("grid-column: 1 / -1", " ".join(rules(text, ".qa-lane-whose")))
        self.assertIn("grid-row: 2", " ".join(rules(text, ".qa-lane-count")))
        for selector in (".qa-lane-whose", ".qa-lane-head h3"):
            self.assertNotIn("anywhere", " ".join(rules(text, selector)), selector)       # a word is never broken inside


class ChatClearanceTest(ChatCase):
    """Point 2: what Tab moves to is scrolled clear of the chat button (it sits 1 rem above the foot bar, 3 rem tall), on every page that
    draws it, and inside the open card's panel, which scrolls by itself."""

    def test_with_the_chat_drawn_the_scroll_padding_clears_its_button(self):
        self.set_key()
        for path in ("/", "/?frame=1", "/?tab=planning"):
            text = self.client.get(path, ALPHA).text
            self.assertEqual(rules(text, "html:has(#qa-chat:not([hidden]))"),
                             ["scroll-padding-bottom: calc(var(--qa-bar, 0px) + 4.75rem);"], path)

    def test_without_the_chat_the_page_is_as_before(self):
        text = self.client.get("/", ALPHA).text
        self.assertNotIn("#qa-chat", text)

    def test_the_open_cards_panel_clears_it_in_its_own_scroll(self):
        from qa import lanes_page
        wide = media(self.client.get("/", ALPHA).text, lanes_page.WIDE_QUERY)
        panel = rules(wide, "body:not(.qa-framed) main.qa article[data-qa-open-card]")
        self.assertIn("scroll-padding-bottom: 4.75rem;", " ".join(panel))


class TightButtonTest(tc.Case):
    """Point 6: from 1100 to 1279 a card's button keeps its label on one line, in the tightened row's type."""

    def test_the_tightened_row_keeps_a_cards_button_label_on_one_line(self):
        from qa import lanes_page
        tight = media(self.board_page(), lanes_page.TIGHT_QUERY)
        button = " ".join(rules(tight, "body:not(.qa-framed) main.qa .qa-card-act .qa-btn"))
        self.assertIn("white-space: nowrap;", button)
        self.assertIn("font-size:", button)


class WritingToTheTeamTest(tt.TeamCase):
    """Point 3: a team round's section he is writing in (view.js marks it `data-qa-writing`) stays shown in the stack and in the window,
    as its panel's content, with the one line saying why it is there; unmarked, the stack is as before. One stylesheet, no window branch."""

    def test_each_team_section_carries_the_line_drawn_only_while_marked(self):
        text = self.page(path="/?tab=p-p1")
        for identifier in ("ACM-46", "ACM-47"):
            # `hidden`: a page opened before this line existed has no rule for it, and gets it with the next section drawn (the page's
            # own rule for a marked section shows it over the attribute).
            self.assertIn('<p class="qa-sub qa-team-writing" hidden>You were writing to the team about %s.</p>' % identifier,
                          tt.article(text, identifier))
        self.assertEqual(rules(text, ".qa-team-writing"), ["display: none;"])
        self.assertEqual(rules(text, "main.qa article[data-qa-writing] > .qa-team-writing"), ["display: block;"])

    def test_the_stack_and_the_window_hide_a_team_section_only_while_it_is_not_marked(self):
        from qa import lanes_page
        text = self.page(path="/?tab=p-p1")
        narrow = media(text, "not all and " + lanes_page.WIDE_QUERY)
        for where in (narrow, text):
            prefix = "main.qa" if where is narrow else "body.qa-framed main.qa"
            self.assertEqual(rules(where, prefix + " article.qa-team-ask:not([data-qa-writing])"), ["display: none;"])
            self.assertEqual(rules(where, prefix + " article.qa-team-answer:not([data-qa-writing]) > :not(.qa-team-line)"),
                             ["display: none;"])
            self.assertEqual(rules(where, prefix + " article.qa-team-ask"), [])
