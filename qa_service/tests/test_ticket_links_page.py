"""W-J7: a board identifier in the ticket text the view draws is a link, to its card, the Archive at it or the ticket on the board, on
every surface of the view, through the WSGI app against the fake board. Every value is made up."""
import re

import test_archive as ta
import test_lanes_board as tb
import test_notes_presses as tn
import test_view_page as tv

HOST = tn.HOST
CARD = '<a href="/?tab=p-p1&amp;card=ACM-2">ACM-2</a>'
SHUT = '<a href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-112#a-ACM-112">ACM-112</a>'
OUT = '<a href="https://board.example.test/ACM/issues/ACM-999" target="_blank" rel="noopener noreferrer">ACM-999</a>'
SAID = "see ACM-2, ACM-112 and ACM-999."
DRAWN = "see %s, %s and %s." % (CARD, SHUT, OUT)


class Case(tb.BoardCase):
    def setUp(self):
        super().setUp()
        closed = [ta.closed(number) for number in range(101, 113)]          # ACM-112 accepted last: first in App's Archive
        self.board.rows_by_status = {"done": closed}
        for row in closed:
            self.board.issues[row["id"]] = dict(row)
        self.page(path="/?tab=p-p1&sub=archive")          # the Archive is read behind its first open
        self.fake.run_behind()
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + SAID)]
        self.refresh()
        self.refresh()


class SurfacesTest(Case):
    def test_what_to_try_links_each_target(self):
        text = self.page(path="/?tab=p-p1")
        self.assertIn('<div class="qa-try"><h5>What to try</h5><p>%s</p></div>' % DRAWN, text)

    def test_the_review_and_the_strategists_last_comment(self):
        self.board.comments_by_issue["id-2"] = [tv.comment("## What to try\ntwo"), tv.comment("## Review — ACM-2\n" + SAID)]
        self.board.comments_by_issue["id-20"] = [tn.agent_comment("Cut as ACM-2; " + SAID, "2026-12-01T10:00:00Z")]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertEqual(text.count(DRAWN), 3)
        self.assertIn("Cut as " + CARD + "; ", text)

    def test_a_note_as_shown(self):
        self.save(note=SAID)
        self.assertIn('<div class="qa-body"><p>%s</p></div>' % DRAWN, self.page(path="/?tab=p-p1"))

    def test_the_archives_rundown_names_its_tickets_as_links(self):
        self.board.comments_by_issue["id-112"] = [ta.rundown("Cut as ACM-2 and ACM-101; added to ACM-999.")]
        self.client.get("/archive/rundown?ticket=id-112", HOST)
        self.fake.run_behind()
        drawn = self.client.get("/archive/rundown?ticket=id-112", HOST).text
        self.assertIn("Cut as " + CARD + " and ", drawn)
        self.assertIn('<a href="/?tab=p-p1&amp;sub=archive&amp;shown=20&amp;open=ACM-101#a-ACM-101">ACM-101</a>', drawn)
        self.assertIn(OUT, drawn)
        without_script = self.page(path="/?tab=p-p1&sub=archive&open=ACM-112")
        self.assertIn("Cut as " + CARD + " and ", without_script)

    def test_the_fragment_and_the_full_page_draw_the_same(self):
        page = self.page(path="/?tab=p-p1")
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertIn(DRAWN, fragment)
        self.assertEqual(re.findall(r'<div class="qa-try">.*?</div>', page), re.findall(r'<div class="qa-try">.*?</div>', fragment))

    def test_a_viewer_sees_the_links(self):
        self.assertIn(DRAWN, self.page(self.sign_in("bob"), path="/?tab=p-p1"))

    def test_in_the_window_a_link_into_the_view_goes_to_the_full_page(self):
        text = self.page(path="/?tab=p-p1&frame=1")
        self.assertIn('<a href="/?tab=p-p1&amp;card=ACM-2" target="_top">ACM-2</a>', text)
        self.assertIn(OUT, text)

    def test_narrowed_by_a_phase_a_link_keeps_it_only_to_a_ticket_in_the_phase(self):
        self.board.open_rows[0]["goalId"] = "goal-1"        # ACM-1, whose what-to-try names them, in the phase; ACM-2 is in none
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + SAID + " And ACM-1.")]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1&phase=goal-1")
        self.assertIn('<a href="/?tab=p-p1&amp;phase=goal-1&amp;card=ACM-1">ACM-1</a>', text)
        self.assertIn(CARD, text)                            # outside the phase: the link leaves the narrowing
        self.assertIn('<a href="/?tab=p-p1&amp;sub=archive&amp;phase=goal-1&amp;shown=10&amp;open=ACM-112#a-ACM-112">', text)
        landed = self.page(path="/?tab=p-p1&card=ACM-2")
        self.assertIn('data-qa-card-of="t-ACM-2" data-qa-open-card', landed)          # where the link leads shows the ticket

    def test_an_open_ticket_the_team_holds_with_no_section_leads_to_the_board(self):
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\nwaits on ACM-41.")]     # ACM-41: a builder's, in progress
        self.refresh()
        self.refresh()
        on_board = '<a href="https://board.example.test/ACM/issues/ACM-41" target="_blank" rel="noopener noreferrer">ACM-41</a>.'
        for path in ("/?tab=p-p1", "/?tab=p-p1&frame=1"):
            self.assertIn("waits on " + on_board, self.page(path=path), path)
        self.assertIn("waits on " + on_board, self.client.get("/view/board?tab=p-p1", HOST).text)

    def test_every_section_the_page_draws_is_a_links_card_and_nothing_else_is(self):
        """The one rule: a ticket has a card to link to exactly when the page draws a section for it (view.sections_of)."""
        from qa import view
        from qa.handlers import section
        named = " ".join(one.identifier for one in self.kept().tickets)
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + named)]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        body = re.search(r'<div class="qa-try">(.*?)</div>', text, re.S).group(1)
        linked = set(re.findall(r'card=(ACM-\d+)">', body))
        drawn = set(re.findall(r'<article [^>]*data-qa-card-of="t-(ACM-\d+)"', text))
        self.assertEqual(linked, drawn)
        self.assertTrue({"ACM-1", "ACM-2", "ACM-20"} <= linked and "ACM-41" not in linked, linked)

    def test_hostile_text_around_an_identifier_is_text_or_a_safe_link(self):
        hostile = '<script>ACM-2</script> [ACM-2](javascript:alert(1)) ACM-2"onmouseover=alert(1) ACM-' + "4" * 5000
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + hostile)]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        body = re.search(r'<div class="qa-try">(.*?)</div>', text, re.S).group(1)
        self.assertNotIn("<script>", body)
        self.assertNotIn("<a ", body)
        self.assertNotIn("javascript:alert(1)\"", body)


import test_team_round_http as tt  # noqa: E402


class TeamRoundTest(tt.TeamCase):
    def test_a_ticket_with_a_team_round_has_a_section_so_its_link_is_its_card(self):
        # ACM-46 he must answer, ACM-47 is slow In progress (Ask the team): each has a section; ACM-41 (in progress, not slow) has none
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\nACM-46 ACM-47 ACM-41")]
        self.refresh()
        self.refresh()
        body = re.search(r'<div class="qa-try">(.*?)</div>', self.page(path="/?tab=p-p1"), re.S).group(1)
        self.assertIn('<a href="/?tab=p-p1&amp;card=ACM-46">ACM-46</a> <a href="/?tab=p-p1&amp;card=ACM-47">ACM-47</a> '
                      '<a href="https://board.example.test/ACM/issues/ACM-41" target="_blank" rel="noopener noreferrer">ACM-41</a>', body)
