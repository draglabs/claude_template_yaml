"""W-J5: each tab drawn as a board of six lanes (no switch since W-J16), through the WSGI app against the fake board. Every value is made up.

The page is server-drawn and works without script: the lanes are named regions of cards; today's sections are drawn once, as they are,
laid out as the stacked list when narrow (CSS) and in the bubble's window, and as the panel of the open card when wide. The open card is
part of the address (`card=<identifier>`), looked up among the page's own sections and never echoed."""
import re

import helpers
from markupsafe import escape
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv
from qa import lanes, lanes_page

HOST = tn.HOST


def board_of(text, tab):
    found = re.search(r'<div class="qa-board" data-qa-board="%s".*?<!-- /board -->' % re.escape(tab), text, re.S)
    assert found, tab
    return found.group(0)


def card_of(text, identifier):
    found = re.search(r'<li class="qa-card" data-qa-card="t-%s"[^>]*>.*?</li><!-- /card -->' % re.escape(identifier), text, re.S)
    return found.group(0) if found else None


def article_of(text, identifier):
    found = re.search(r'<article [^>]*data-qa-card-of="t-%s"[^>]*>' % re.escape(identifier), text)
    return found.group(0) if found else None


class BoardCase(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.refresh()          # the open list read behind a first open
        self.refresh()


class ReadOnlyBoardTest(BoardCase):
    def test_each_tab_has_six_named_lanes_with_their_cards(self):
        text = self.page(path="/?tab=p-p1")
        app = board_of(text, "p-p1")
        lanes_found = re.findall(r'<section class="qa-lane" aria-labelledby="(qa-lane-[^"]+)">', app)
        self.assertEqual(len(lanes_found), 5)                                     # W-J22: the five open statuses; Done ends the row
        for ident in lanes_found:
            self.assertEqual(text.count('id="%s"' % ident), 1)                  # each lane's heading id once on the page
        names = re.findall(r'<h3 id="qa-lane-[^"]+"><span class="qa-lane-n">\d</span> <button class="qa-lane-name"[^>]*>([^<]+)</button></h3>', app)
        self.assertEqual(names, ["Backlog", "Todo", "In Progress", "In Review", "Blocked"])
        for identifier in ("ACM-1", "ACM-2", "ACM-41", "ACM-42", "ACM-43"):
            self.assertIsNotNone(card_of(app, identifier), identifier)
        self.assertIsNone(card_of(app, "ACM-44"))                                 # Website's, on its own tab
        self.assertIsNotNone(card_of(board_of(text, "p-p2"), "ACM-44"))
        self.assertIsNotNone(card_of(board_of(text, "planning"), "ACM-20"))

    def test_the_head_counts_what_waits_for_him_and_the_tabs_say_the_same(self):
        text = self.page(path="/?tab=p-p1")
        app = board_of(text, "p-p1")
        self.assertIn('<span class="qa-board-number">2</span> waiting for you', app)
        self.assertIn("on <bdi>App</bdi>: 1 to try, 1 to accept.", app)
        counts = dict(re.findall(r'data-qa-tab="([^"]+)"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)<', text))
        self.assertEqual(counts, {"p-p1": "2", "p-p2": "0", "planning": "1"})     # Website has only a ticket of the team's: a tab, counting 0
        self.assertIn('data-qa-tab="p-p2"><bdi>Website</bdi> <span class="qa-count">0<', text)                 # named as the board names the project

    def test_the_tags_meant_for_each_lane_are_said_by_name_in_its_tooltip_only(self):
        # W-J24: the policy is the tooltip on the lane's name (test_lane_policy), never drawn in the lane's head or body.
        app = board_of(self.page(path="/?tab=p-p1"), "p-p1")
        tips = "".join(re.findall(r'<div class="qa-lane-policy" role="tooltip"[^>]*>.*?</div>', app, re.S))
        for drawn in ('<code>dev_build</code> <code>dev_refactor</code> <code>lead_review</code>', '<code>fdr_qa_1</code> <code>fdr_qa_2</code>',
                      '<code>fdr_blocked</code> <code>fdr_question</code> <code>str_question</code>'):
            self.assertIn(drawn, tips)
            self.assertEqual(app.count(drawn), 1)
        self.assertIn(str(escape(lanes_page.UNDER)), app)

    def test_a_card_with_a_section_opens_it_and_one_without_links_the_board(self):
        text = self.page(path="/?tab=p-p1")
        qa = card_of(text, "ACM-1")
        self.assertIn('href="/?tab=p-p1&amp;card=ACM-1" data-qa-card-open="t-ACM-1">ACM-1</a>', qa)
        self.assertIn('data-qa-card-open="t-ACM-1">Open to try</a>', qa)
        self.assertIn("try one", qa)                                               # what to try, from what the section reads
        team = card_of(text, "ACM-41")
        self.assertNotIn("data-qa-card-open", team)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-41" target="_blank" rel="noopener noreferrer">ACM-41</a>', team)
        self.assertIn("FW_Parallel_Developer", team)
        waits = card_of(text, "ACM-43")
        self.assertIn("Waits for ACM-41", waits)
        self.assertIn("In Progress, held by FW_Parallel_Developer.", waits)

    def test_a_card_that_leads_to_the_board_says_so_and_opens_a_new_tab(self):
        # W-J12: a ticket he must answer opens its team round; only the Strategist's planning ticket does not, and one of those with no
        # planning section (the open list has it and the fdr_question list did not, read at another moment) still leads to the board.
        self.board.open_rows.append(tl.open_row(46, "blocked", "a-strat", (tn.L4,), project="pp"))
        self.refresh()
        self.refresh()
        blocked = card_of(self.page(path="/?tab=planning"), "ACM-46")
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-46" target="_blank" rel="noopener noreferrer">Answer on the board</a>',
                      blocked)
        self.assertNotIn("data-qa-card-open", blocked)

    def test_accept_is_pressed_from_the_card_with_the_sections_own_form(self):
        text = self.page(path="/?tab=p-p1")
        accept = card_of(text, "ACM-2")
        self.assertIn('form="qa-form-t-ACM-2" formaction="/press" name="kind" value="accept"', accept)
        self.assertEqual(text.count('id="qa-form-t-ACM-2"'), 1)
        self.assertEqual(len(re.findall(r'<textarea id="note-t-ACM-2"', text)), 1)   # one notes box for the ticket
        self.assertNotIn("<form", accept)

    def test_the_sections_are_todays_marked_as_carded(self):
        text = self.page(path="/?tab=p-p1")
        self.assertIsNotNone(article_of(text, "ACM-1"))
        self.assertNotIn("data-qa-open-card>", text)
        # Close is a button of a GET form back to the tab, so it works without script too (fix-1)
        self.assertIn('<form class="qa-card-close" method="get" action="/"><input type="hidden" name="tab" value="p-p1">'
                      '<button class="qa-btn" type="submit" data-qa-card-close="/?tab=p-p1">Close ACM-1</button></form>', text)

    def test_text_from_the_board_is_drawn_escaped(self):
        self.board.open_rows[3]["title"] = tv.MARKUP
        self.board.agent_rows.append({"id": "a-odd", "name": "<b>agent</b>"})
        self.board.open_rows[4]["assigneeAgentId"] = "a-odd"
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertNotIn(tv.MARKUP, text)
        self.assertIn(str(escape(tv.MARKUP)), card_of(text, "ACM-41"))
        self.assertNotIn("<b>agent</b>", text)

    def test_an_identifier_that_is_no_ticket_name_is_refused_and_no_link_is_made_to_it(self):
        # W-J7 (ruled 2026-12-10): a row whose identifier is not a ticket name is refused where the list is read and counted, so none of
        # these reaches a link. The board's link still quotes an identifier as one segment of the path (board.issue_url), as the second guard.
        odd = ["ACM-71/../../../evil?x=1#frag", "ACM-72@evil.example.test/x", "ACM-73 javascript:alert(1)", "ACM-74\\..\\x", 'ACM-75"><b>']
        for n, identifier in enumerate(odd):
            row = tl.open_row(70 + n, "blocked", "a-strat", (tn.L4,), project="pp")     # W-J12: the Strategist's, with no section
            row["identifier"] = identifier
            self.board.open_rows.append(row)
        self.refresh()
        self.refresh()
        app = board_of(self.page(path="/?tab=planning"), "planning")
        links = re.findall(r'<a class="qa-(?:card-id|btn)" href="(https://[^"]*)" target="_blank" rel="noopener noreferrer">', app)
        self.assertEqual([one for one in links if "ACM-7" in one], [])
        self.assertIn("%d tickets from the board could not be read." % len(odd), app)
        self.assertNotIn("<b>", app)
        from qa.board import issue_url
        self.assertEqual(issue_url("https://board.example.test", "ACM", odd[0]),
                         "https://board.example.test/ACM/issues/ACM-71%2F..%2F..%2F..%2Fevil%3Fx%3D1%23frag")

    def test_the_boards_words_are_isolated_from_the_services_around_them(self):
        # A right-to-left override in a title, a holder's or a project's name turns only that name about, never the count or the
        # sentence beside it: each is drawn in a <bdi>.
        self.board.open_rows[3]["title"] = "\u202eevil"
        self.board.agent_rows.append({"id": "a-odd", "name": "\u202eagent"})
        self.board.open_rows[4]["assigneeAgentId"] = "a-odd"
        self.refresh()
        self.refresh()
        app = board_of(self.page(path="/?tab=p-p1"), "p-p1")
        for said in ("<bdi>\u202eevil</bdi>", "<bdi>\u202eagent</bdi>", "on <bdi>App</bdi>:"):
            self.assertIn(said, app)
        self.assertIn('<span class="qa-mono" aria-hidden="true">A</span>', app)        # a monogram is letters and digits only

    def test_a_list_that_came_back_full_is_said(self):
        self.store().save_open(self.clock(), self.kept().__class__(**dict(self.kept().__dict__, full=True, came=500)).to_json())
        self.assertIn("came back full (500 tickets)", board_of(self.page(path="/?tab=p-p1"), "p-p1"))

    def test_a_viewer_sees_the_board_and_no_press(self):
        text = self.page(self.sign_in("bob"), path="/?tab=p-p1")
        self.assertIsNotNone(card_of(text, "ACM-2"))
        self.assertNotIn("form=\"qa-form-", text)
        self.assertNotIn("data-qa-card-press", text)


class SettlingChipTest(BoardCase):
    def test_a_held_cards_not_counted_chip_is_marked_as_the_settling_one_and_goes_when_the_press_is_given_back(self):
        # QA of W-J16: the chip a held press adds is the one the page takes off with the card's part, when the button comes back.
        self.board.clock = self.clock
        self.board.slow = (10 ** 6, 10 ** 6)                     # the board never answers the update
        self.post("/press", ticket="id-2", round="2", kind="accept", identifier="ACM-2", inplace=True)
        held = card_of(self.page(path="/?tab=p-p1"), "ACM-2")
        self.assertIn('<span class="qa-chip" data-qa-chip-settling>Not counted</span>', held)
        self.assertIn("settling. The board has not answered yet.", held)
        self.assertNotIn("data-qa-chip-settling", card_of(self.page(path="/?tab=p-p1"), "ACM-1"))
        self.clock.forward(200)
        self.refresh()                                             # no sign of it two minutes on: the button is back
        back = card_of(self.page(path="/?tab=p-p1"), "ACM-2")
        self.assertNotIn("Not counted", back)
        self.assertIn("data-qa-card-press>Accept</button>", back)


class CardMarkTest(BoardCase):
    def test_a_card_carries_its_mark_and_a_changed_title_moves_it(self):
        mark = lambda text, identifier: re.search(r'data-qa-card="t-%s" data-qa-card-mark="([0-9a-f]+)"' % identifier, text).group(1)
        before = self.client.get("/view/board?tab=p-p1", HOST).text
        self.board.open_rows[3]["title"] = "Zeta title one"
        self.refresh()
        after = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertNotEqual(mark(after, "ACM-41"), mark(before, "ACM-41"))
        self.assertEqual(mark(after, "ACM-42"), mark(before, "ACM-42"))


class LooksTest(BoardCase):
    """W-J16 (d), from W-J5's QA: two one-line fixes."""

    def test_a_holders_age_is_a_word_of_its_own_so_covering_it_keeps_the_words_apart(self):
        # view.js covers every .qa-age with "Read earlier; may be old." while the page does not ask: the space is outside it.
        holder = re.search(r'<p class="qa-card-holder">.*?</p>', card_of(self.page(path="/?tab=p-p1"), "ACM-41"), re.S).group(0)
        self.assertRegex(holder, r'</bdi>(, [^<]+)? <span class="qa-age">in this lane')

    def test_the_board_leaves_room_under_its_last_cards_for_the_chat_button(self):
        style = re.search(r"<style>\n/\* W-J5, W-J22: the board of lanes.*?</style>", self.page(path="/?tab=p-p1"), re.S).group(0)
        self.assertRegex(style, r"\.qa-board \{[^}]*padding: 1rem 1rem 5rem;")


class OpenCardTest(BoardCase):
    def test_the_address_opens_a_card_and_nothing_else_is_echoed(self):
        text = self.page(path="/?tab=p-p1&card=ACM-1")
        self.assertIn("data-qa-open-card", article_of(text, "ACM-1"))
        self.assertEqual(text.count("data-qa-open-card>"), 1)
        for asked in ("ACM-41", "<script>", "acm-1", "ACM-1x", "ACM-999"):
            with self.subTest(asked):
                page = self.page(path="/?tab=p-p1&card=" + asked)
                self.assertNotIn("data-qa-open-card>", page)
                self.assertNotIn("<script>", page.replace('<script src="/view.js" defer></script>', ""))

    def test_the_fragment_never_opens_a_card(self):
        self.assertNotIn("data-qa-open-card", self.client.get("/view/board?tab=p-p1&card=ACM-1", HOST).text)

    def test_a_card_of_another_tab_opens_on_its_own_tab(self):
        text = self.page(path="/?tab=p-p2&card=ACM-20")
        self.assertIn("data-qa-open-card", article_of(text, "ACM-20"))
        self.assertIn('data-qa-tab="planning" aria-current="page"', text)

    def test_a_press_without_script_comes_back_with_its_section_open(self):
        response = self.post("/press", ticket="id-1", round="1", kind="complete", identifier="ACM-1")
        self.assertEqual(response.status, 303)
        location = dict(response.headers)["Location"]
        self.assertIn("#acts-t-ACM-1", location)
        text = self.page(path=location.split("#")[0])
        self.assertIn("data-qa-open-card", article_of(text, "ACM-1"))


class WindowTest(BoardCase):
    """W-J16: the bubble's window (frame=1) is the stacked list as the narrow page draws it, by the same code: the same markup (the board
    with it, laid out as the narrow page lays it out, by the stylesheet's frame hook), the same tabs and counts, the same section answers.
    What differs is the frame's own: its address suffix, the body's frame class, links out of the frame."""

    @staticmethod
    def plain(text):
        text = re.sub(r'name="csrf_token" value="[^"]+"', "", text)
        text = re.sub(r"\?frame=1(&amp;|&)", "?", text)
        text = re.sub(r"(&amp;|&|\?)frame=1(?=[\"#&])", "", text)
        text = re.sub(r'<body class="qa-framed" data-qa-framed="1"', "<body", text)
        return text.replace(' target="_top" rel="noopener"', "").replace(' target="_top"', "")

    def test_the_window_is_the_page_drawn_by_the_same_code(self):
        for path in ("/?tab=p-p1", "/?tab=planning", "/section?key=t-ACM-2", "/section?key=t-ACM-20", "/view/board?tab=p-p1"):
            with self.subTest(path):
                page = self.client.get(path, HOST).text
                framed = self.client.get(path + "&frame=1", HOST).text
                self.assertNotEqual(page, framed)
                self.assertEqual(self.plain(framed), self.plain(page))

    def test_a_tab_counts_the_same_in_the_window_and_on_the_page(self):
        tabs = r'data-qa-tab="([^"]+)"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)<'
        page, framed = self.page(path="/?tab=p-p1"), self.page(path="/?tab=p-p1&frame=1")
        self.assertEqual(re.findall(tabs, framed), re.findall(tabs, page))
        self.assertIn(("p-p1", "2"), re.findall(tabs, framed))                  # the board's count: what its head says
        self.assertIn('<span class="qa-board-number">2</span> waiting for you', board_of(framed, "p-p1"))

    def test_the_layout_is_the_stack_in_the_window_at_any_width(self):
        # Every rule that lays the page out wide (the board shown, sections hidden, the open card's panel) is the media query's AND not
        # the frame's: the stylesheet's one hook, the class the frame's body carries.
        style = re.search(r"<style>\n/\* W-J5, W-J22: the board of lanes.*?</style>", self.page(path="/?tab=p-p1&frame=1"), re.S).group(0)
        wide = re.search(r"@media \(min-width: %dpx\) \{(.*)\n\}" % lanes_page.WIDE_PX, style, re.S).group(1)
        for rule in re.findall(r"[^{}]+\{[^{}]*\}", wide):
            for one in re.split(r",(?![^()]*\))", rule.split("{")[0]):        # the selectors, not the commas inside :not(...)
                self.assertIn("body:not(.qa-framed)", one, rule)
        outside = style.replace(wide, "")
        self.assertRegex(outside, r"\.qa-board, \.qa-card-close \{ display: none; \}")


class VersionTest(BoardCase):
    def test_the_page_the_poll_and_the_fragment_have_one_version(self):
        for path in ("/?tab=p-p1", "/?tab=p-p2", "/?tab=p-p1&card=ACM-1", "/?tab=planning&card=ACM-20", "/?tab=p-p1&sub=archive"):
            with self.subTest(path):
                page = self.page(path=path)
                drawn = re.search(r'id="qa-refresh"[^>]*data-qa-version="([^"]+)"', page).group(1)
                polled = __import__("json").loads(self.client.get("/view/version", HOST).text)["version"]
                tab = re.search(r"tab=([^&]+)", path).group(1)
                fragment = re.search(r'data-qa-version="([^"]+)"', self.client.get("/view/board?tab=" + tab, HOST).text).group(1)
                self.assertEqual((drawn, polled), (fragment, fragment))

    def test_a_tab_with_no_card_has_its_six_lanes_empty_and_says_what_every_board_says(self):
        self.board.rows_by_label["label-4"] = []
        del self.board.open_rows[2]                                              # the planning ticket leaves: the Planning tab has no card
        self.refresh()
        self.store().save_open(self.clock(), self.kept().__class__(**dict(self.kept().__dict__, full=True, came=500)).to_json())
        planning = board_of(self.page(path="/?tab=planning"), "planning")
        self.assertEqual(planning.count("Empty: no ticket is in this lane."), 5)
        self.assertIn("came back full (500 tickets)", planning)
        self.assertNotIn(str(escape(lanes_page.NOT_READ)), planning)
        self.assertIn("<code>fdr_qa_1</code> <code>fdr_qa_2</code>", planning)

    def test_the_fragment_draws_the_boards_as_units(self):
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertIn('data-qa-unit="board-p-p1"', fragment)
        self.assertIn('form="qa-form-t-ACM-2"', fragment)


class CostTest(tl.LanesCase):
    """Drawing the board and opening a card make the calls today's page makes for an open: nothing of the board is read for them."""

    def test_an_open_and_an_open_card_cost_what_an_open_costs(self):
        self.refresh()
        self.refresh()
        self.board.calls.clear()
        self.page(path="/?tab=p-p1")
        self.fake.run_behind()
        plain = [name for name, _ in self.board.calls]
        self.clock.forward(61)
        self.board.calls.clear()
        self.page(path="/?tab=p-p1&card=ACM-1")
        self.fake.run_behind()
        self.assertEqual(sorted(name for name, _ in self.board.calls), sorted(plain))
        self.assertEqual(plain.count("open_tickets"), 1)


class MarkerTest(BoardCase):
    """The page names the wide layout's media query on its main element (view.js asks matchMedia for it). The fragment carries
    `data-qa-lanes`, always: a page drawn before W-J16 with the lanes off (no lanes' style, no card script) stops at it and says to
    reload instead of drawing a board it cannot lay out, and a page of this code stops at an answer without it (an earlier version's)."""
    def test_the_page_names_the_width_and_the_fragment_carries_the_old_pages_mark(self):
        page = self.page(path="/?tab=p-p1")
        self.assertIn('<main class="qa" data-qa-wide="%s">' % lanes_page.WIDE_QUERY, page)
        for path in ("/view/board?tab=p-p1", "/view/board?tab=p-p1&frame=1"):
            fragment = self.client.get(path, HOST).text
            self.assertRegex(fragment, r'^<div data-qa-fragment data-qa-version="[^"]+" data-qa-ages="\d+" data-qa-lanes>')


class MarkerWithTheBoardDownTest(tl.LanesCase):
    def test_a_board_that_cannot_be_read_still_carries_the_width_and_the_style(self):
        self.board.problems["issues_with_label"] = "reading the tickets waiting for you could not be done: HTTP 502"
        page = self.page(path="/?tab=p-p1")
        self.assertNotIn('class="qa-board"', page)
        self.assertIn('data-qa-wide="%s"' % lanes_page.WIDE_QUERY, page)
        self.assertIn("/* W-J5, W-J22: the board of lanes", page)
        # and its fragment the mark: a page of this code takes an answer without it for an earlier version's and stops (view.js)
        self.assertRegex(self.client.get("/view/board?tab=p-p1", HOST).text, r'^<div data-qa-fragment [^>]*data-qa-lanes>')


class ClampTest(BoardCase):
    def test_a_cards_lines_are_clamped_on_screen_and_whole_in_the_page(self):
        long = "word " * 240
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + long)]
        self.refresh()
        page = self.page(path="/?tab=p-p1")
        self.assertRegex(page, r"\.qa-card-line \{[^}]*-webkit-line-clamp: 4;")
        self.assertIn(long.strip()[:180], card_of(page, "ACM-1"))


if __name__ == "__main__":
    helpers.unittest.main()
