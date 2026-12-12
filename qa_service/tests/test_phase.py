"""W-J6: a card names its phase (the ticket's goal, whose title is the planning folder's name), and the board can be narrowed to one.
Through the WSGI app against the fake board; every value is made up.

The phase is a goal the service already keeps (W-J4: `lanes.Kept.goals`, each kept ticket's `goal`): no read is added. The filter is
the goal's id in the address (`phase=<id>`), looked up among the kept goals and never drawn unless it is one; with no goal on any
ticket the page is as it was before this item."""
import json
import re

import test_lanes_board as tb
import test_lanes_refresh as tl
import test_refresh_fixtures as sf
import test_team_round_http as tt
from qa import fresh, lanes

HOST = tb.HOST
HOSTILE = '"><script>alert(1)</script>'


def head_of(text):
    found = re.search(r"<div data-qa-board-head>.*?</div><!-- board head -->", text, re.S)
    assert found
    return found.group(0)


def tabs_of(text):
    return dict(re.findall(r'data-qa-tab="([^"]+)"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)<', text))


def unversioned(text):
    return re.sub(r'data-qa-version="[^"]+"', 'data-qa-version="V"', sf.normal(text))


def hrefs(text):
    return re.findall(r'href="([^"]*)"', text) + re.findall(r'data-qa-card-close="([^"]*)"', text)


class PhaseCase(tb.BoardCase):
    def goals(self, given):
        """Gives open-list rows a goal (by ticket number) and reads the board again."""
        for row in self.board.open_rows:
            number = int(row["identifier"].split("-")[1])
            if number in given:
                row["goalId"] = given[number]
        self.refresh()


class CardTest(PhaseCase):
    def test_a_card_shows_its_goals_title_and_one_with_no_goal_or_a_goal_not_kept_shows_none(self):
        self.goals({42: "goal-gone"})
        text = self.page(path="/?tab=p-p1")
        app = tb.board_of(text, "p-p1")
        card = tb.card_of(app, "ACM-41")
        self.assertIn('class="qa-chip qa-phase"', card)
        self.assertIn("<bdi>exec-first</bdi>", card)
        for identifier in ("ACM-42", "ACM-43", "ACM-1", "ACM-2"):
            self.assertNotIn("qa-phase", tb.card_of(app, identifier), identifier)
        self.assertNotIn("goal-gone", text)

    def test_a_section_of_the_stacked_list_names_its_phase_by_the_same_code(self):
        self.goals({2: "goal-2", 20: "goal-1"})
        text = self.page(path="/?tab=p-p1")
        article = re.search(r'<article [^>]*data-qa-unit="t-ACM-2".*?</h3>', text, re.S).group(0)
        self.assertIn('<span class="qa-chip qa-phase">', article)
        self.assertIn("<bdi>exec-second</bdi>", article)
        self.assertIn("<bdi>exec-second</bdi>", tb.card_of(tb.board_of(text, "p-p1"), "ACM-2"))
        planning = re.search(r'<article [^>]*data-qa-unit="t-ACM-20".*?</h3>', text, re.S).group(0)
        self.assertIn("<bdi>exec-first</bdi>", planning)
        unit = re.search(r'<article [^>]*data-qa-unit="t-ACM-1".*?</h3>', text, re.S).group(0)
        self.assertNotIn("qa-phase", unit)

    def test_a_long_or_hostile_goal_title_is_drawn_as_board_text(self):
        self.board.goal_rows[0]["title"] = "<b>x</b>‮" + "y" * 400
        self.refresh()
        card = tb.card_of(tb.board_of(self.page(path="/?tab=p-p1"), "p-p1"), "ACM-41")
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", card)
        self.assertNotIn("<b>x", card)
        self.assertNotIn("y" * 301, card)
        self.assertIn("<bdi>&lt;b&gt;", card)


class NoGoalsTest(PhaseCase):
    def test_no_ticket_with_a_kept_goal_draws_no_phase_and_no_control_and_the_page_is_as_with_no_goals(self):
        self.board.open_rows[3]["goalId"] = None
        self.refresh()
        # The version digests the kept goals (W-J4), so it differs; nothing drawn does.
        with_goals = unversioned(self.page(path="/?tab=p-p1"))
        self.assertNotIn("qa-phase", with_goals)
        self.assertNotIn("phase=", with_goals)
        self.assertNotIn("data-qa-phase", with_goals)
        self.board.goal_rows = []
        self.refresh()
        self.assertEqual(lanes.kept_of(self.project()).goals, ())
        self.assertEqual(unversioned(self.page(path="/?tab=p-p1")), with_goals)

    def test_a_project_with_goals_carried_shows_the_control_with_each_carried_phase(self):
        self.goals({2: "goal-2"})
        head = head_of(self.page(path="/?tab=p-p1"))
        self.assertIn('<nav class="qa-phases"', head)
        self.assertIn("/?tab=p-p1&amp;phase=goal-1", head)
        self.assertIn("/?tab=p-p1&amp;phase=goal-2", head)
        self.assertIn("<bdi>exec-first</bdi>", head)


class StyleTest(PhaseCase):
    def test_the_phase_style_comes_with_the_heads_phases_so_a_fragment_drawn_after_a_first_goal_has_it(self):
        self.goals({41: "goal-1"})
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertIn(".qa-chip.qa-phase {", head_of(fragment))
        self.assertEqual(self.page(path="/?tab=p-p1").count("/* W-J6: drawn with the head"), 1)


class ArchiveItemsTest(PhaseCase):
    def test_the_archives_own_asks_take_the_phase_into_their_links_and_a_forged_one_nowhere(self):
        import test_archive as ta
        rows = [ta.closed(number) for number in range(101, 126)]
        self.board.rows_by_status = {"done": rows}
        for row in rows:
            self.board.issues[row["id"]] = dict(row)
        self.clock.forward(ta.archive.LIST_EVERY_S)             # W-J19: the boards shown in setUp read the list (then empty)
        self.page(path="/?tab=p-p1&sub=archive")
        self.fake.run_behind()
        self.goals({2: "goal-2"})
        for phase, carried in (("goal-2", True), (HOSTILE, False)):
            answer = self.client.get("/archive/items?tab=p-p1&phase=" + phase, HOST)
            self.assertEqual(answer.status, 200)
            self.assertEqual("phase=" in answer.text, carried)          # the asked value in no address, quoted or not
            self.assertEqual("phase=goal-2" in answer.text, carried)
            self.assertNotIn("script", answer.text)


class NarrowTest(PhaseCase):
    def setUp(self):
        super().setUp()
        self.goals({2: "goal-2", 43: "goal-2", 44: "goal-2"})

    def test_the_board_narrowed_to_a_phase_shows_its_tickets_only_and_says_so(self):
        text = self.page(path="/?tab=p-p1&phase=goal-2")
        app = tb.board_of(text, "p-p1")
        self.assertIsNotNone(tb.card_of(app, "ACM-2"))
        self.assertIsNotNone(tb.card_of(app, "ACM-43"))
        for identifier in ("ACM-1", "ACM-41", "ACM-42"):
            self.assertIsNone(tb.card_of(app, identifier), identifier)
        self.assertNotIn('data-qa-unit="t-ACM-1"', text)         # the stacked list is narrowed too
        self.assertNotIn('data-qa-unit="t-ACM-20"', text)
        self.assertIn('data-qa-unit="t-ACM-2"', text)
        head = head_of(text)
        # Three of the seven open tickets are in the phase. Only the phase's own number is said: the page's version is the phase's.
        self.assertIn("Showing phase <bdi>exec-second</bdi>: 3 tickets. The numbers on the tabs count this phase only.", head)
        self.assertIn('<a href="/?tab=p-p1">Show all</a>', head)
        self.assertIn('aria-current="page"', re.search(r'<a [^>]*phase=goal-2[^>]*>', head).group(0))

    def test_a_card_waiting_on_a_ticket_outside_the_phase_still_says_where_that_one_stands(self):
        # ACM-43 (in the phase) is blocked by ACM-41 (open, outside it): narrowed, its box names where ACM-41 stands, not "not read".
        card = tb.card_of(tb.board_of(self.page(path="/?tab=p-p1&phase=goal-2"), "p-p1"), "ACM-43")
        self.assertIn("Waits for ACM-41", card)
        self.assertIn("In Progress, held by FW_Parallel_Developer.", card)
        self.assertNotIn("not in the open tickets read", card)

    def test_counts_follow_the_filter_tab_numbers_included(self):
        whole, narrowed = self.page(path="/?tab=p-p1"), self.page(path="/?tab=p-p1&phase=goal-2")
        self.assertEqual(tabs_of(whole), {"p-p1": "2", "p-p2": "0", "planning": "1"})
        self.assertEqual(tabs_of(narrowed), {"p-p1": "1", "p-p2": "0", "planning": "0"})       # Planning: its tab and New Ticket box stay
        self.assertIn('<span class="qa-board-number">1</span> waiting for you', tb.board_of(narrowed, "p-p1"))
        self.assertIn("in this phase", tb.board_of(narrowed, "p-p1"))
        self.assertIn("planning", re.findall(r'data-qa-tab="([^"]+)"', narrowed))

    def test_every_link_and_form_the_board_builds_carries_the_filter(self):
        text = self.page(path="/?tab=p-p1&phase=goal-2")
        tab_links = re.findall(r'<a href="([^"]+)" data-qa-tab=', text)
        self.assertTrue(tab_links and all("phase=goal-2" in one for one in tab_links), tab_links)
        self.assertIn("card=ACM-2", tb.card_of(tb.board_of(text, "p-p1"), "ACM-2"))
        self.assertIn("phase=goal-2", re.search(r'href="([^"]*card=ACM-2[^"]*)"', text).group(1))
        self.assertIn('data-qa-card-close="/?tab=p-p1&amp;phase=goal-2"', text)
        forms = re.findall(r"<form [^>]*>.*?</form>", text, re.S)
        posted = [one for one in forms if 'method="post"' in one and "csrf_token" in one and "/signout" not in one]
        self.assertTrue(posted)
        for form in posted + [one for one in forms if "qa-card-close" in one]:
            self.assertIn('<input type="hidden" name="phase" value="goal-2">', form)
        self.assertIn('data-qa-phase="goal-2"', text)

    def test_a_press_without_script_lands_on_the_narrowed_board(self):
        answer = self.post("/note", ticket="id-2", round="2", note="a note", do="save", tab="p-p1", phase="goal-2")
        self.assertEqual(answer.status, 303)
        self.assertIn("phase=goal-2", answer.header("Location"))
        forged = self.post("/note", ticket="id-2", round="2", note="a note", do="save", tab="p-p1", phase=HOSTILE)
        self.assertNotIn("phase", forged.header("Location"))
        self.assertNotIn("script", forged.header("Location"))

    def test_run_it_again_lands_on_the_narrowed_board_and_a_forged_phase_is_in_no_address(self):
        answer = self.post("/harness/again", app="app", back="view", tab="p-p1", phase="goal-2")
        self.assertEqual(answer.header("Location"), "/?tab=p-p1&phase=goal-2#harness-app")
        for asked in (HOSTILE, "goal-2\r\nSet-Cookie: x=1", "goal-other-company"):
            forged = self.post("/harness/again", app="app", back="view", tab="p-p1", phase=asked)
            self.assertEqual(forged.header("Location"), "/?tab=p-p1#harness-app")

    def test_an_in_place_answer_and_a_section_drawn_again_keep_the_filter_in_their_forms(self):
        answer = self.post("/note", ticket="id-2", round="2", note="a note", do="save", tab="p-p1", phase="goal-2", inplace=True)
        self.assertIn('<input type="hidden" name="phase" value="goal-2">', answer.text)
        again = self.client.get("/section?key=t-ACM-2&phase=goal-2", HOST)
        self.assertIn('<input type="hidden" name="phase" value="goal-2">', again.text)
        plain = self.client.get("/section?key=t-ACM-2&phase=" + HOSTILE, HOST)
        self.assertNotIn('name="phase"', plain.text)

    def test_the_poll_and_the_fragment_are_of_the_narrowed_view(self):
        text = self.page(path="/?tab=p-p1&phase=goal-2")
        drawn = re.search(r'id="qa-refresh"[^>]*data-qa-version="([^"]+)"', text).group(1)
        polled = json.loads(self.client.get("/view/version?phase=goal-2", HOST).text)["version"]
        self.assertEqual(polled, drawn)
        fragment = self.client.get("/view/board?tab=p-p1&phase=goal-2", HOST).text
        self.assertIn('data-qa-version="%s"' % drawn, fragment)
        self.assertIsNone(tb.card_of(fragment, "ACM-41"))
        self.assertIn("Showing phase", fragment)

    def test_a_change_outside_the_phase_does_not_move_the_narrowed_version_and_one_inside_does(self):
        def version(path):
            return json.loads(self.client.get(path, HOST).text)["version"]
        narrowed, whole = version("/view/version?phase=goal-2"), version("/view/version")
        self.board.open_rows[4] = tl.open_row(42, "in_progress", "a-par")                       # outside: ACM-42 moves lane
        self.refresh()
        self.assertEqual(version("/view/version?phase=goal-2"), narrowed)
        self.assertNotEqual(version("/view/version"), whole)
        self.board.open_rows.append(tl.open_row(46, "in_progress", "a-par"))                    # outside: a ticket arrives
        self.refresh()
        self.assertEqual(version("/view/version?phase=goal-2"), narrowed)
        # Outside, but the ticket ACM-43 waits on: its card says where that one stands, so it moves (drawn, said once).
        self.board.open_rows[3] = tl.open_row(41, "in_review", "a-ref", goalId="goal-1")
        self.refresh()
        self.assertNotEqual(version("/view/version?phase=goal-2"), narrowed)
        narrowed = version("/view/version?phase=goal-2")
        self.board.open_rows[5] = tl.open_row(43, "in_review", "a-ref", goalId="goal-2")          # inside: ACM-43 moves lane
        self.refresh()
        self.assertNotEqual(version("/view/version?phase=goal-2"), narrowed)

    def test_nothing_the_narrowed_head_says_is_made_untrue_by_a_change_outside_the_phase(self):
        # The narrowed version does not move for a ticket outside the phase (above), so the page is not drawn again: what it says must
        # hold all the same. No number of the whole board or of another phase is drawn there.
        def head():
            return re.sub(r"<span data-qa-read>.*?</span>", "", head_of(self.client.get("/view/board?tab=p-p1&phase=goal-2", HOST).text))
        before = head()
        self.assertEqual(re.findall(r"\d+", re.sub(r"<style>.*?</style>|<a [^>]*>", "", before, flags=re.S)), ["3"])
        self.board.open_rows.append(tl.open_row(46, "in_progress", "a-par"))                    # outside: one arrives with no goal,
        self.board.open_rows.append(tl.open_row(47, "in_progress", "a-par", goalId="goal-1"))   # one in another phase,
        self.board.open_rows[4] = tl.open_row(42, "in_progress", "a-par")                       # and one moves lane
        self.refresh()
        self.assertEqual(head(), before)
        whole = head_of(self.page(path="/?tab=p-p1"))                                           # the whole board counts every phase
        self.assertIn('All phases</a> <span class="qa-phase-n">9<', whole)
        self.assertRegex(whole, r'<bdi>exec-first</bdi></a> <span class="qa-phase-n">2<')

    def test_the_window_is_narrowed_by_the_same_code(self):
        text = self.page(path="/?frame=1&tab=p-p1&phase=goal-2")
        self.assertNotIn('data-qa-unit="t-ACM-1"', text)
        self.assertIn("Showing phase <bdi>exec-second</bdi>", text)
        tab_links = re.findall(r'<a href="([^"]+)" data-qa-tab=', text)
        self.assertTrue(all(one.startswith("/?frame=1&amp;") and "phase=goal-2" in one for one in tab_links), tab_links)

    def test_the_archive_shows_all_and_its_links_back_to_the_board_keep_the_filter(self):
        text = self.page(path="/?tab=p-p1&sub=archive&phase=goal-2")
        board_link = re.search(r'<a href="([^"]+)" data-qa-sub="waiting"', text).group(1)
        self.assertEqual(board_link, "/?tab=p-p1&amp;phase=goal-2")
        archive_link = re.search(r'<a href="([^"]+)" data-qa-sub="archive"', text).group(1)
        self.assertIn("phase=goal-2", archive_link)

    def test_a_phase_whose_one_waiting_ticket_is_a_planning_ticket_says_so_of_the_phase(self):
        self.goals({20: "goal-1"})
        head = head_of(self.page(path="/?tab=planning&phase=goal-1"))
        self.assertIn("No ticket in this phase carries fdr_qa_1 or fdr_qa_2. A planning ticket in it is waiting for you", head)

    def test_a_kept_goal_no_open_ticket_carries_narrows_to_an_empty_board_and_says_so(self):
        self.goals({41: None})
        text = self.page(path="/?tab=p-p1&phase=goal-1")
        self.assertIn("Showing phase <bdi>exec-first</bdi>: 0 tickets.", head_of(text))


class ForgedTest(PhaseCase):
    def setUp(self):
        super().setUp()
        self.goals({2: "goal-2"})

    def test_an_id_that_is_no_kept_goal_shows_the_whole_board_with_a_sentence_and_is_never_drawn(self):
        whole = self.page(path="/?tab=p-p1")
        for asked in (HOSTILE, "goal-other-company", "goal-gone", "%2Fevil", "x" * 5000):
            text = self.page(path="/?tab=p-p1&phase=" + asked)
            self.assertIn("The phase this address asks for is not one this board knows, so the whole board is shown.", head_of(text))
            self.assertNotIn(asked, text)
            self.assertNotIn("script>alert", text)
            self.assertNotIn("&lt;script", text)
            self.assertNotIn("%3Cscript", text)
            self.assertNotIn("data-qa-phase", text)
            for href in hrefs(text):
                self.assertNotIn("phase=goal-other", href)
                self.assertNotIn("phase=%", href)
            self.assertEqual(tb.board_of(text, "p-p1"), tb.board_of(whole, "p-p1"))
            self.assertEqual(tabs_of(text), tabs_of(whole))

    def test_an_empty_phase_is_no_filter(self):
        self.assertNotIn("not one this board knows", self.page(path="/?tab=p-p1&phase="))

    def test_a_goal_of_another_company_is_not_kept_so_not_a_phase(self):
        self.board.goal_rows.append({"id": "goal-x", "companyId": "other", "title": "exec-theirs"})
        self.board.open_rows[4]["goalId"] = "goal-x"
        self.refresh()
        text = self.page(path="/?tab=p-p1&phase=goal-x")
        self.assertIn("not one this board knows", text)
        self.assertNotIn("exec-theirs", text)


class CutTest(PhaseCase):
    def test_a_goals_list_kept_at_its_bound_says_so_where_the_phases_are_chosen(self):
        self.board.goal_rows = [{"id": "goal-%d" % n, "companyId": "acme", "title": "exec-%03d" % n} for n in range(1, 260)]
        self.goals({41: "goal-1", 42: "goal-250"})
        kept = lanes.kept_of(self.project())
        self.assertEqual(len(kept.goals), lanes.GOALS_MAX)
        head = head_of(self.page(path="/?tab=p-p1"))
        control = re.search(r'<nav class="qa-phases".*?</nav>', head, re.S).group(0)
        self.assertIn("The board has %d goals or more, and only %d are kept" % (lanes.GOALS_MAX, lanes.GOALS_MAX), control)
        self.assertIn("1 phase is listed here", control)
        self.assertNotIn("goal-250", head)

    def test_fewer_goals_than_the_bound_say_nothing_of_it(self):
        self.goals({41: "goal-1"})
        self.assertNotIn("only %d are kept" % lanes.GOALS_MAX, self.page(path="/?tab=p-p1"))


class VersionPartTest(PhaseCase):
    def test_the_narrowed_part_holds_the_phases_tickets_only(self):
        self.goals({2: "goal-2"})
        kept = lanes.kept_of(self.project())
        part = lanes.version_part(kept, "goal-2")
        self.assertEqual([one[1] for one in part[0]], ["ACM-2"])
        self.assertEqual(lanes.version_part(kept), lanes.version_part(kept, ""))
        self.assertNotEqual(fresh.version({"waiting": {}, "planning": {}, "tabs": []}, part),
                            fresh.version({"waiting": {}, "planning": {}, "tabs": []}, lanes.version_part(kept)))


class NeverHiddenTest(PhaseCase):
    """The filter never takes away what he must see of a press: its answer, and a press the board has not answered yet."""

    def setUp(self):
        super().setUp()
        self.goals({2: "goal-2"})

    def test_an_answer_without_script_for_a_ticket_outside_the_phase_is_drawn_once_on_the_narrowed_page(self):
        # ACM-1 is not in exec-first: a form of it posted from that narrowed board (a page drawn before its goal changed, or forged).
        answer = self.post("/note", ticket="id-1", round="1", note="a note", do="save", tab="p-p1", phase="goal-1")
        self.assertEqual(answer.header("Location"), "/?tab=p-p1&phase=goal-1#acts-t-ACM-1")
        text = self.page(path="/?tab=p-p1&phase=goal-1")
        section = re.search(r'<article [^>]*data-qa-unit="t-ACM-1".*?</article>', text, re.S)
        self.assertIsNotNone(section)
        self.assertIn("Note saved. It is a draft", section.group(0))
        self.assertNotIn('data-qa-unit="t-ACM-1"', self.page(path="/?tab=p-p1&phase=goal-1"))        # said once: then the phase's own again

    def test_a_press_still_settling_keeps_its_section_when_its_ticket_is_no_longer_in_the_phase(self):
        self.board.clock = self.clock
        self.board.slow = (10 ** 6, 10 ** 6)                     # the board never answers the update
        self.post("/press", ticket="id-2", round="2", kind="accept", identifier="ACM-2", inplace=True, phase="goal-2")
        for row in self.board.open_rows:
            if row["identifier"] == "ACM-2":
                row["goalId"] = None                             # another hand took it out of the phase meanwhile
        self.page()
        self.fake.run_behind()
        self.assertFalse(self.ticket(2).goal)
        text = self.page(path="/?tab=p-p1&phase=goal-2")
        section = re.search(r'<article [^>]*data-qa-unit="t-ACM-2".*?</article>', text, re.S)
        self.assertIsNotNone(section)
        self.assertIn("Do not press again", section.group(0))
        self.assertIn("settling. The board has not answered yet.", tb.card_of(text, "ACM-2"))


class BoardsOwnIdTest(PhaseCase):
    """A goal's id is the board's word: it may hold anything an id may (no control character). In an address it is one quoted value;
    on the page it is escaped; it narrows by its quoted address and by no other reading of it."""
    ODD = 'g&card=ACM-1#x"><b>é %2F'

    def setUp(self):
        super().setUp()
        self.board.goal_rows.append({"id": self.ODD, "companyId": "acme", "title": "exec-odd"})
        self.goals({2: self.ODD})
        self.quoted = "g%26card%3DACM-1%23x%22%3E%3Cb%3E%C3%A9%20%252F"

    def test_an_odd_goal_id_is_one_quoted_value_in_every_address_and_escaped_on_the_page(self):
        whole = self.page(path="/?tab=p-p1")
        self.assertIn('href="/?tab=p-p1&amp;phase=%s"' % self.quoted, head_of(whole))
        text = self.page(path="/?tab=p-p1&phase=" + self.quoted)
        self.assertIn("Showing phase <bdi>exec-odd</bdi>: 1 ticket.", head_of(text))
        self.assertNotIn("data-qa-open-card>", text)                 # its `&card=` opened nothing
        self.assertNotIn("<b>é", text)
        self.assertNotIn('x"><b>', text)
        self.assertIn('data-qa-phase="g&amp;card=ACM-1#x&#34;&gt;&lt;b&gt;é %2F"', text)
        self.assertIn('<input type="hidden" name="phase" value="g&amp;card=ACM-1#x&#34;&gt;&lt;b&gt;é %2F">', text)
        carried = [href for href in hrefs(re.sub(r'<nav class="qa-phases".*?</nav>', "", text, flags=re.S)) if "phase=" in href]
        self.assertTrue(carried)
        for href in carried:                                         # every address but the control's other choices
            self.assertIn("phase=" + self.quoted, href)
        answer = self.post("/note", ticket="id-2", round="2", note="a note", do="save", tab="p-p1", phase=self.ODD)
        self.assertEqual(answer.header("Location"), "/?tab=p-p1&phase=%s#acts-t-ACM-2" % self.quoted)

    def test_a_part_of_an_id_or_another_spelling_of_it_is_no_phase(self):
        for asked in ("g", "g%26card", self.quoted.lower(), self.quoted + "%20", "%20" + self.quoted, self.quoted.replace("g", "G", 1),
                      "goal-1%00", "GOAL-1", "goal-1%0A", "goal%2D1%20", "exec-first", "exec-odd"):       # a title is no id
            text = self.page(path="/?tab=p-p1&phase=" + asked)
            self.assertIn("not one this board knows", head_of(text), asked)
            self.assertNotIn("Showing phase", text, asked)
            self.assertNotIn("data-qa-phase", text, asked)


class TeamRoundTest(tt.TeamCase):
    """W-J12's sections are narrowed as the others: ACM-46 (Open to answer) is in exec-second, ACM-47 (Ask the team) in no phase."""

    def setUp(self):
        super().setUp()
        self.board.open_rows[-2]["goalId"] = "goal-2"
        self.refresh()

    def test_a_team_rounds_section_follows_the_filter_and_its_line_keeps_it(self):
        whole = self.page(path="/?tab=p-p1")
        self.assertIsNotNone(tt.article(whole, "ACM-47"))
        text = self.page(path="/?tab=p-p1&phase=goal-2")
        self.assertIsNone(tt.article(text, "ACM-47"))
        self.assertIsNone(tb.card_of(text, "ACM-47"))
        section = tt.article(text, "ACM-46")
        line = re.search(r'<p class="qa-team-line">.*?</p>', section, re.S).group(0)
        self.assertIn('<a href="/?tab=p-p1&amp;phase=goal-2&amp;card=ACM-46">ACM-46</a>', line)
        self.assertIn("<bdi>exec-second</bdi>", line)
        self.assertEqual(tt.tab_counts(text)["p-p1"], "1")             # Open to answer is counted, of the phase


class SentOnceTest(PhaseCase):
    """W-J17 on a narrowed board, without script: the refusal of a note already sent, and the New Ticket box's answer, land on the
    narrowed board and are drawn there, whatever phase the ticket is in."""

    def setUp(self):
        super().setUp()
        self.goals({2: "goal-2"})

    def twice(self, ticket, round_, phase):
        first = self.post("/notify", ticket=ticket, round=round_, note="the same words", tab="p-p1", phase=phase)
        self.page(path=first.header("Location").split("#")[0])              # its answer is read
        self.clock.forward(5)
        return first, self.post("/notify", ticket=ticket, round=round_, note="the same words", tab="p-p1", phase=phase)

    def test_a_refused_duplicate_is_said_on_the_narrowed_board_for_a_ticket_in_the_phase_and_for_one_outside_it(self):
        for ticket, round_, identifier in (("id-2", "2", "ACM-2"), ("id-1", "1", "ACM-1")):          # ACM-1 is outside exec-second
            first, again = self.twice(ticket, round_, "goal-2")
            for answer in (first, again):
                self.assertEqual(answer.header("Location"), "/?tab=p-p1&phase=goal-2#acts-t-" + identifier)
            text = self.page(path="/?tab=p-p1&phase=goal-2")
            section = re.search(r'<article [^>]*data-qa-unit="t-%s".*?</article>' % identifier, text, re.S)
            self.assertIsNotNone(section, identifier)
            self.assertIn("This note was already sent to %s" % identifier, section.group(0))
            self.assertIn("Showing phase <bdi>exec-second</bdi>", head_of(text))

    def test_a_new_tickets_answer_and_its_refused_duplicate_land_on_the_narrowed_planning_tab(self):
        for expected in ("", "already"):
            answer = self.post("/notify", ticket="", round="new", note="a new ticket's words", tab="planning", phase="goal-2")
            self.assertEqual(answer.header("Location"), "/?tab=planning&phase=goal-2#acts-new")
            text = self.page(path="/?tab=planning&phase=goal-2")
            said = re.search(r'id="acts-new".*?<p class="qa-result"[^>]*>(.*?)</p>', text, re.S)
            self.assertIsNotNone(said)
            self.assertIn(expected, said.group(1))
            self.assertIn("Showing phase", head_of(text))
            self.clock.forward(5)


class NarrowedTabRowTest(PhaseCase):
    """W-J21: narrowed by a phase, the tab row is W-J6's: a tab for each board with an open ticket of the phase, and Planning; a project's
    CLOSED tickets bring no tab into it (W-J19 had every board read the Archive's list, whose tabs then came back drawn with 0). So the
    row, and where an address lands, are the same with closed tickets and without. An address that names a tab with nothing of the
    phase lands as W-J6 had it: on the tab the service would open; with `sub=archive`, on that tab's Archive when the open list names
    its project (as before). Un-narrowed, every tab as before. App (p1) has ACM-2 and ACM-43 in exec-second; Website (p2) has ACM-44,
    the team's, in no phase; Docs (p3) has no open ticket."""

    def setUp(self):
        super().setUp()
        self.board.project_names = dict(self.board.project_names, p3="Docs")
        self.goals({2: "goal-2", 43: "goal-2"})

    def closed(self, *more):
        import test_archive as ta
        self.board.rows_by_status = {"done": [ta.closed(301, day=31), ta.closed(302, project="p2", day=32),
                                              ta.closed(303, project="p3", day=33), *more]}
        self.clock.forward(3600)
        self.refresh()
        self.refresh()

    def row(self, path):
        text = self.client.get(path, HOST).text
        current = re.search(r'data-qa-tab="([^"]+)" aria-current="page"', text)
        sub = re.search(r'data-qa-sub="([^"]+)" aria-current="page"', text)
        return sorted(tabs_of(text)), current.group(1) if current else None, sub.group(1) if sub else None

    NARROWED = [
        # address                                    tabs drawn                       on view     its sub-tab
        ("/?tab=p-p1&phase=goal-2",                  ["p-p1", "planning"],            "p-p1",     "waiting"),
        ("/?tab=planning&phase=goal-2",              ["p-p1", "planning"],            "planning", "waiting"),
        ("/?phase=goal-2",                           ["p-p1", "planning"],            "p-p1",     "waiting"),
        ("/?tab=p-p2&phase=goal-2",                  ["p-p1", "planning"],            "p-p1",     "waiting"),      # nothing of the phase
        ("/?tab=p-p3&phase=goal-2",                  ["p-p1", "planning"],            "p-p1",     "waiting"),
        ("/?tab=p-p9&phase=goal-2",                  ["p-p1", "planning"],            "p-p1",     "waiting"),
        ("/?tab=p-p2&sub=archive&phase=goal-2",      ["p-p1", "p-p2", "planning"],    "p-p2",     "archive"),      # named by the open list
        ("/?tab=p-p3&sub=archive&phase=goal-2",      ["p-p1", "planning"],            "p-p1",     "archive"),
        ("/view/board?tab=p-p2&phase=goal-2",        ["p-p1", "planning"],            "p-p1",     None),           # a page already open
        ("/view/board?tab=p-p3&phase=goal-2",        ["p-p1", "planning"],            "p-p1",     None),
    ]

    def test_narrowed_the_row_and_the_tab_on_view_are_the_same_with_closed_tickets_and_without(self):
        for closed in (False, True):
            if closed:
                self.closed()
            for path, tabs_drawn, current, sub in self.NARROWED:
                self.assertEqual(self.row(path), (tabs_drawn, current, sub), (path, closed))

    def test_not_narrowed_a_project_with_only_closed_tickets_has_its_tab(self):
        self.closed()
        everything = ["p-p1", "p-p2", "p-p3", "planning"]
        self.assertEqual(self.row("/?tab=p-p2"), (everything, "p-p2", "waiting"))
        self.assertEqual(self.row("/?tab=p-p3&sub=archive"), (everything, "p-p3", "archive"))
        self.assertEqual(self.row("/?tab=p-p3&phase=goal-forged"), (everything, "p-p3", "waiting"))       # no such phase: the whole board

    def test_a_tab_whose_board_has_only_an_uncounted_ticket_of_the_phase_stays(self):
        self.goals({2: "goal-2", 43: "goal-2", 44: "goal-2"})
        self.assertEqual(self.row("/?tab=p-p1&phase=goal-2"), (["p-p1", "p-p2", "planning"], "p-p1", "waiting"))
        self.assertEqual(tabs_of(self.page(path="/?tab=p-p1&phase=goal-2"))["p-p2"], "0")

    def test_a_tab_with_only_a_closed_ticket_of_the_phase_is_dropped(self):
        import test_archive as ta
        self.closed(ta.closed(304, project="p3", day=34, goalId="goal-2"))
        self.assertEqual(self.row("/?tab=p-p1&phase=goal-2"), (["p-p1", "planning"], "p-p1", "waiting"))
