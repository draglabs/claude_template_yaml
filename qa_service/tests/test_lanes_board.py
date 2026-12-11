"""W-J5: each tab drawn as a board of six lanes, behind `lanes`, through the WSGI app against the fake board. Every value is made up.

The page is server-drawn and works without script: the lanes are named regions of cards; today's sections are drawn once, as they are,
laid out as the stacked list when narrow (CSS) and in the bubble's window, and as the panel of the open card when wide. The open card is
part of the address (`card=<identifier>`), looked up among the page's own sections and never echoed."""
import re

import helpers
from markupsafe import escape
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv
from qa import fresh, lanes, lanes_page, presses

HOST = tn.HOST


def board_of(text, tab):
    found = re.search(r'<div class="qa-board" data-qa-board="%s".*?<!-- /board -->' % re.escape(tab), text, re.S)
    assert found, tab
    return found.group(0)


def card_of(text, identifier):
    found = re.search(r'<li class="qa-card" data-qa-card="t-%s">.*?</li><!-- /card -->' % re.escape(identifier), text, re.S)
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
        self.assertEqual(len(lanes_found), 6)
        for ident in lanes_found:
            self.assertEqual(text.count('id="%s"' % ident), 1)                  # each lane's heading id once on the page
        names = re.findall(r'<h3 id="qa-lane-[^"]+"><span class="qa-lane-n">\d</span> ([^<]+)</h3>', app)
        self.assertEqual(names, ["Not started", "Blocked", "In progress", "QA", "In review", "Acceptance"])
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
        counts = dict(re.findall(r'data-qa-tab="([^"]+)"[^>]*>[^<]*<span class="qa-count">(\d+)<', text))
        self.assertEqual(counts, {"p-p1": "2", "p-p2": "0", "planning": "1"})     # Website has only a ticket of the team's: a tab, counting 0
        self.assertIn('data-qa-tab="p-p2">Website <span class="qa-count">0<', text)                 # named as the board names the project

    def test_what_fills_each_lane_is_said_with_the_labels_by_name(self):
        app = board_of(self.page(path="/?tab=p-p1"), "p-p1")
        self.assertIn('<code>fdr_start</code> until it is started', app)        # start-press off here: no Start is promised (fix-1)
        self.assertIn('<code>fdr_qa_2</code> then <code>lead_review</code> once accepted', app)
        self.assertIn("No label: the Refactor Developer is working on it", app)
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
        self.assertIn("Parallel Developer", team)
        waits = card_of(text, "ACM-43")
        self.assertIn("Waits for ACM-41", waits)
        self.assertIn("In progress, held by Parallel Developer.", waits)

    def test_a_card_that_leads_to_the_board_says_so_and_opens_a_new_tab(self):
        self.board.open_rows.append(tl.open_row(46, "blocked", "a-par", ({"id": "label-5", "name": "fdr_blocked"},)))
        self.refresh()
        self.refresh()
        blocked = card_of(self.page(path="/?tab=p-p1"), "ACM-46")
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

    def test_a_board_link_is_to_that_ticket_on_the_registered_board_whatever_its_identifier_holds(self):
        # The identifier is the board's word. In the link it is one quoted segment of the path under the registration's board address:
        # no `/`, `..`, `?`, `#` or `@` in it can make "Open on the board" lead anywhere else on the board, or off it.
        odd = ["ACM-71/../../../evil?x=1#frag", "ACM-72@evil.example.test/x", "ACM-73 javascript:alert(1)", "ACM-74\\..\\x", 'ACM-75"><b>']
        for n, identifier in enumerate(odd):
            row = tl.open_row(70 + n, "blocked", "a-par", ({"id": "label-5", "name": "fdr_blocked"},))
            row["identifier"] = identifier
            self.board.open_rows.append(row)
        self.refresh()
        self.refresh()
        app = board_of(self.page(path="/?tab=p-p1"), "p-p1")
        links = re.findall(r'<a class="qa-(?:card-id|btn)" href="(https://[^"]*)" target="_blank" rel="noopener noreferrer">', app)
        self.assertEqual(len([one for one in links if "ACM-7" in one]), 2 * len(odd))       # the identifier and "Answer on the board"
        for link in links:
            self.assertRegex(link, r"^https://board\.example\.test/ACM/issues/[A-Za-z0-9%._~-]+$")
        self.assertIn("https://board.example.test/ACM/issues/ACM-71%2F..%2F..%2F..%2Fevil%3Fx%3D1%23frag", links)
        self.assertNotIn("<b>", app)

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
        self.store().set_switch(fresh.SWITCH, True)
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


class StackedTest(tl.LanesCase):
    """In the bubble's window the page is today's stacked list, whatever the switch."""

    def test_framed_with_lanes_on_is_the_page_with_lanes_off(self):
        def framed(on):
            self.store().set_switch(lanes.SWITCH, on)
            text = self.page(path="/?frame=1&tab=p-p1") + self.client.get("/section?key=t-ACM-2&frame=1", HOST).text     # and a section's answer
            return re.sub(r'name="csrf_token" value="[^"]+"', "", text)
        self.refresh()
        self.refresh()
        self.assertEqual(framed(True), framed(False))
        self.assertNotIn('class="qa-board"', framed(True))
        self.assertNotIn("data-qa-card-act", framed(True))
        self.assertIn("data-qa-card-act-of", self.client.get("/section?key=t-ACM-2", HOST).text)      # outside the window it carries its card's part


class VersionTest(BoardCase):
    def test_the_page_the_poll_and_the_fragment_have_one_version(self):
        self.store().set_switch(fresh.SWITCH, True)
        for path in ("/?tab=p-p1", "/?tab=p-p2", "/?tab=p-p1&card=ACM-1", "/?tab=planning&card=ACM-20"):
            with self.subTest(path):
                page = self.page(path=path)
                drawn = re.search(r'id="qa-refresh"[^>]*data-qa-version="([^"]+)"', page).group(1)
                polled = __import__("json").loads(self.client.get("/view/version", HOST).text)["version"]
                tab = re.search(r"tab=([^&]+)", path).group(1)
                fragment = re.search(r'data-qa-version="([^"]+)"', self.client.get("/view/board?tab=" + tab, HOST).text).group(1)
                self.assertEqual((drawn, polled), (fragment, fragment))

    def test_the_version_moves_for_what_only_the_board_says(self):
        # Start switched on changes no ticket and no section here (none carries fdr_start): only the Not started lane's own words.
        self.store().set_switch(fresh.SWITCH, True)
        polled = lambda: __import__("json").loads(self.client.get("/view/version", HOST).text)["version"]
        before = polled()
        self.assertEqual(polled(), before)
        self.store().set_switch(presses.START_SWITCH, True)
        self.assertNotEqual(polled(), before)

    def test_a_tab_with_no_card_has_its_six_lanes_empty_and_says_what_every_board_says(self):
        self.board.rows_by_label["label-4"] = []
        del self.board.open_rows[2]                                              # the planning ticket leaves: the Planning tab has no card
        self.refresh()
        self.store().save_open(self.clock(), self.kept().__class__(**dict(self.kept().__dict__, full=True, came=500)).to_json())
        planning = board_of(self.page(path="/?tab=planning"), "planning")
        self.assertEqual(planning.count("Empty: no ticket is in this lane."), 6)
        self.assertIn("came back full (500 tickets)", planning)
        self.assertNotIn(str(escape(lanes_page.NOT_READ)), planning)
        self.assertIn("<code>fdr_start</code> until it is started", planning)   # start-press off here, on this board too

    def test_the_fragment_draws_the_boards_as_units(self):
        self.store().set_switch(fresh.SWITCH, True)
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


class OffIsAsTodayTest(helpers.unittest.TestCase):
    """`lanes` off is the page of main, with `start-press` off or on and `self-refresh` off or on: never set, set off, and switched off
    after use give the page a board without the open list gives (W-J4's world, its pages drawn with lanes never set)."""

    def test_off_whatever_the_other_switches(self):
        import os
        import shutil
        import tempfile
        for start in (False, True):
            for refresh in (False, True):
                with self.subTest(start=start, refresh=refresh):
                    roots = [tempfile.mkdtemp() for _ in range(3)]
                    for root in roots:
                        self.addCleanup(shutil.rmtree, root)
                    plain = tl._world(roots[0], False, None, start=start, refresh=refresh)[0]
                    for root, switch in zip(roots[1:], (False, "after")):
                        pages = tl._world(root, True, switch, start=start, refresh=refresh)[0]
                        drawn = pages if refresh else pages[0::2]
                        self.assertEqual(drawn, plain if refresh else plain[0::2], switch)
                        self.assertTrue(all('class="qa-board"' not in one and "data-qa-card" not in one and "qa-form-" not in one
                                            for one in pages))


class MarkerTest(BoardCase):
    """Fix-1: the page and the fragment say that the switch is on (`data-qa-lanes`, only then), so a page whose switch is turned under
    it knows; every rule of the lanes' style that hides a section hangs on that mark."""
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


class StartOffPageTest(tl.LanesCase):
    def test_the_page_says_it_with_start_press_off(self):
        self.board.open_rows.append(tl.open_row(60, "todo", "a-par", ({"id": "label-s", "name": "fdr_start"},)))
        self.store().set_switch(presses.START_SWITCH, False)
        self.refresh()
        self.refresh()
        page = self.page(path="/?tab=p-p1")
        card = card_of(page, "ACM-60")
        self.assertIsNotNone(card)
        self.assertIn(lanes_page.START_OFF, card)
        self.assertNotIn("<button", card)
        # Ruled 2026-12-10: it is said as waiting to be started and is in neither the head's number nor the tab's count.
        app = board_of(page, "p-p1")
        self.assertIn('<span class="qa-board-number">2</span> waiting for you', app)
        self.assertIn("on <bdi>App</bdi>: 1 waiting to be started, 1 to try, 1 to accept.", app)
        self.assertIn('data-qa-tab="p-p1" aria-current="page">App <span class="qa-count">2<', page)


class ClampTest(BoardCase):
    def test_a_cards_lines_are_clamped_on_screen_and_whole_in_the_page(self):
        long = "word " * 240
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + long)]
        self.refresh()
        page = self.page(path="/?tab=p-p1")
        self.assertRegex(page, r"\.qa-card-line \{[^}]*-webkit-line-clamp: 4;")
        self.assertIn(long.strip()[:180], card_of(page, "ACM-1"))


class FourSwitchesTest(tl.LanesCase):
    switch_on = None

    def test_start_press_with_lanes_off_and_on(self):
        for start in (False, True):
            for on in (False, True):
                with self.subTest(start=start, lanes=on):
                    self.store().set_switch(presses.START_SWITCH, start)
                    self.store().set_switch(lanes.SWITCH, on)
                    self.refresh()
                    text = self.page(path="/?tab=p-p1")
                    self.assertEqual('class="qa-board"' in text, on)

    def test_lanes_on_with_self_refresh_off_and_on(self):
        self.store().set_switch(lanes.SWITCH, True)
        for refresh in (False, True):
            with self.subTest(refresh=refresh):
                self.store().set_switch(fresh.SWITCH, refresh)
                self.refresh()
                text = self.page(path="/?tab=p-p1")
                self.assertIn('class="qa-board"', text)
                self.assertEqual('data-qa-unit="board-p-p1"' in text, refresh)     # off: drawn at each open, nothing kept current
                self.assertEqual("id=\"qa-refresh\"" in text or 'id="qa-refresh"' in text, refresh)
                self.assertIn('form="qa-form-t-ACM-2"', text)


if __name__ == "__main__":
    helpers.unittest.main()
