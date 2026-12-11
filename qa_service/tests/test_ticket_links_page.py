"""W-J7: a board identifier in the ticket text the view draws is a link, to its card, the Archive at it or the ticket on the board, on
every surface of the view, through the WSGI app against the fake board. Every value is made up."""
import re

import test_archive as ta
import test_lanes_board as tb
import test_notes_presses as tn
import test_view_page as tv

HOST = tn.HOST
CARD = '<a href="/?tab=p-p1&amp;card=ACM-41">ACM-41</a>'
SHUT = '<a href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-112#a-ACM-112">ACM-112</a>'
OUT = '<a href="https://board.example.test/ACM/issues/ACM-999" target="_blank" rel="noopener noreferrer">ACM-999</a>'
SAID = "see ACM-41, ACM-112 and ACM-999."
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
        self.board.comments_by_issue["id-20"] = [tn.agent_comment("Cut as ACM-41; " + SAID, "2026-12-01T10:00:00Z")]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertEqual(text.count(DRAWN), 3)
        self.assertIn("Cut as " + CARD + "; ", text)

    def test_a_note_as_shown(self):
        self.save(note=SAID)
        self.assertIn('<div class="qa-body"><p>%s</p></div>' % DRAWN, self.page(path="/?tab=p-p1"))

    def test_the_archives_rundown_names_its_tickets_as_links(self):
        self.board.comments_by_issue["id-112"] = [ta.rundown("Cut as ACM-41 and ACM-101; added to ACM-999.")]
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
        self.assertIn('<a href="/?tab=p-p1&amp;card=ACM-41" target="_top">ACM-41</a>', text)
        self.assertIn(OUT, text)

    def test_narrowed_by_a_phase_a_link_keeps_it(self):
        self.board.open_rows[0]["goalId"] = "goal-1"        # ACM-1, whose what-to-try names them, in the phase too
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1&phase=goal-1")
        self.assertIn('<a href="/?tab=p-p1&amp;phase=goal-1&amp;card=ACM-41">ACM-41</a>', text)
        self.assertIn('<a href="/?tab=p-p1&amp;sub=archive&amp;phase=goal-1&amp;shown=10&amp;open=ACM-112#a-ACM-112">', text)

    def test_hostile_text_around_an_identifier_is_text_or_a_safe_link(self):
        hostile = '<script>ACM-41</script> [ACM-41](javascript:alert(1)) ACM-41"onmouseover=alert(1) ACM-' + "4" * 5000
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + hostile)]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        body = re.search(r'<div class="qa-try">(.*?)</div>', text, re.S).group(1)
        self.assertNotIn("<script>", body)
        self.assertNotIn("<a ", body)
        self.assertNotIn("javascript:alert(1)\"", body)
