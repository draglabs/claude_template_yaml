"""W-J7: what a ticket identifier in the board's text links to, decided by one function from what the service already keeps, and drawn
by the one Markdown path. Every value is made up."""
import time
import unittest

import helpers  # noqa: F401
from qa import archive, lanes, markdown, ticket_links
from qa.waiting import Snapshot

BOARD = "https://board.example.test"
A = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>'


def open_ticket(identifier, tab="p-p1", goal=""):
    return lanes.OpenTicket(id="id-" + identifier, identifier=identifier, title="t", project_id="p1", status="todo", assignee_id="",
                            holder="", labels=(), blockers=0, blocker="", goal=goal, run_active=False, run_seen_at=None,
                            lane=lanes.IN_PROGRESS, lane_since=0.0, lane_updated=None, waited_from=0.0, at_least=True, tab=tab)


def closed_entry(identifier, project="p1"):
    return archive.Entry(id="id-" + identifier, identifier=identifier, title="t", project_id=project, completed_at="2026-12-01T10:00:00Z")


def kept_open(*tickets, goals=()):
    return lanes.Kept(company="acme", tickets=tuple(tickets), goals=tuple(goals))


SNAPSHOT = Snapshot(labels={}, projects={"p1": "App", "pp": "Planning"}, planning_project_id="pp")


def index(framed=False, phase="", closed=(), opened=(open_ticket("ACM-5"),), goals=(), sectioned=None):
    """`sectioned`: the open tickets that have a section on the page (view.sections_of); by default every one."""
    sections = {one.id: (one.identifier, one.tab) for one in opened if sectioned is None or one.identifier in sectioned}
    return ticket_links.index_of(kept_open(*opened, goals=goals), archive.Kept(tuple(closed), (("p1", "App"), ("pp", "Planning"))),
                                 sections, SNAPSHOT.projects, SNAPSHOT.planning_project_id, framed=framed, phase=phase)


def R(text, index=None, **options):
    return str(markdown.render(text, board=BOARD, prefix="ACM", ticket_links=index, **options))


class TargetTest(unittest.TestCase):
    def test_an_open_kept_ticket_leads_to_its_card_on_its_tab(self):
        found = ticket_links.target("ACM-5", index(), BOARD, "ACM")
        self.assertEqual((found.href, found.view, found.top), ("/?tab=p-p1&card=ACM-5", True, False))

    def test_a_closed_kept_ticket_leads_to_the_archive_at_it_with_enough_shown(self):
        closed = [closed_entry("ACM-%d" % n) for n in range(100, 125)]
        built = index(closed=closed)
        first = ticket_links.target("ACM-100", built, BOARD, "ACM")
        self.assertEqual(first.href, "/?tab=p-p1&sub=archive&shown=10&open=ACM-100#a-ACM-100")
        late = ticket_links.target("ACM-121", built, BOARD, "ACM")          # the 22nd of its tab: three pages
        self.assertEqual(late.href, "/?tab=p-p1&sub=archive&shown=30&open=ACM-121#a-ACM-121")
        self.assertTrue(late.view)

    def test_a_closed_ticket_is_placed_in_the_tab_of_its_project_and_counted_there(self):
        built = index(closed=[closed_entry("ACM-1"), closed_entry("ACM-2", "pp")])
        self.assertEqual(ticket_links.target("ACM-2", built, BOARD, "ACM").href,
                         "/?tab=planning&sub=archive&shown=10&open=ACM-2#a-ACM-2")

    def test_otherwise_the_ticket_on_the_registered_board_in_a_new_tab(self):
        found = ticket_links.target("ACM-77", index(), BOARD, "ACM")
        self.assertEqual((found.href, found.view), (BOARD + "/ACM/issues/ACM-77", False))
        self.assertEqual(ticket_links.target("ACM-77", None, BOARD, "ACM").href, BOARD + "/ACM/issues/ACM-77")

    def test_open_wins_over_closed_for_a_ticket_in_both(self):
        built = index(closed=[closed_entry("ACM-5")])
        self.assertIn("card=ACM-5", ticket_links.target("ACM-5", built, BOARD, "ACM").href)

    def test_in_the_window_a_view_link_goes_to_the_full_page_at_the_top(self):
        found = ticket_links.target("ACM-5", index(framed=True), BOARD, "ACM")
        self.assertEqual((found.href, found.top), ("/?tab=p-p1&card=ACM-5", True))
        self.assertFalse(ticket_links.target("ACM-77", index(framed=True), BOARD, "ACM").top)

    def test_a_link_keeps_the_pages_phase_only_when_its_ticket_is_in_that_phase(self):
        goals = (("goal-1", "exec-one"), ("goal-2", "exec-two"))
        opened = (open_ticket("ACM-5", goal="goal-1"), open_ticket("ACM-6", goal="goal-2"), open_ticket("ACM-7"))
        built = index(phase="goal-1", goals=goals, opened=opened, closed=[closed_entry("ACM-100")])
        self.assertEqual(ticket_links.target("ACM-5", built, BOARD, "ACM").href, "/?tab=p-p1&phase=goal-1&card=ACM-5")
        # a ticket of another phase, or of none: the link leaves the narrowing, so the page it leads to shows the ticket
        self.assertEqual(ticket_links.target("ACM-6", built, BOARD, "ACM").href, "/?tab=p-p1&card=ACM-6")
        self.assertEqual(ticket_links.target("ACM-7", built, BOARD, "ACM").href, "/?tab=p-p1&card=ACM-7")
        # the Archive shows every closed ticket whatever the phase, and keeps the filter for the way back (W-J6)
        self.assertEqual(ticket_links.target("ACM-100", built, BOARD, "ACM").href,
                         "/?tab=p-p1&sub=archive&phase=goal-1&shown=10&open=ACM-100#a-ACM-100")
        # a phase the address asked for that is no kept goal's id is put in no address (W-J6)
        forged = index(phase="goal-9", goals=goals, opened=opened, closed=[closed_entry("ACM-100")])
        self.assertEqual(ticket_links.target("ACM-5", forged, BOARD, "ACM").href, "/?tab=p-p1&card=ACM-5")
        self.assertEqual(ticket_links.target("ACM-100", forged, BOARD, "ACM").href, "/?tab=p-p1&sub=archive&shown=10&open=ACM-100#a-ACM-100")

    def test_an_open_ticket_with_no_section_leads_to_the_board_as_one_not_kept_does(self):
        opened = (open_ticket("ACM-5"), open_ticket("ACM-6"))
        built = index(opened=opened, sectioned={"ACM-5"}, closed=[closed_entry("ACM-6")], framed=True)
        self.assertIn("card=ACM-5", ticket_links.target("ACM-5", built, BOARD, "ACM").href)
        found = ticket_links.target("ACM-6", built, BOARD, "ACM")          # open by the list read last: never the Archive's older word
        self.assertEqual((found.href, found.view, found.top), (BOARD + "/ACM/issues/ACM-6", False, False))
        self.assertEqual(R("ACM-6", built), "<p>" + A % (BOARD + "/ACM/issues/ACM-6", "ACM-6") + "</p>")

    def test_only_an_identifier_of_the_boards_shape_and_prefix_has_a_target(self):
        for text in ("ACM-0", "ACM-012", "acm-5", "XACM-5", "ACM-5a", "ACM-1234567890", "OTH-5", "ACM-5 ", "ACM-1.2", "ACM-1-2", ""):
            self.assertIsNone(ticket_links.target(text, index(), BOARD, "ACM"), text)
        self.assertEqual(ticket_links.target("ACM-123456789", index(), BOARD, "ACM").href, BOARD + "/ACM/issues/ACM-123456789")
        # the prefix is the registered text, character for character: never a pattern
        self.assertIsNone(ticket_links.target("AxM-5", None, BOARD, "A.M"))
        self.assertEqual(ticket_links.target("A.M-5", None, BOARD, "A.M").href, BOARD + "/A.M/issues/A.M-5")

    def test_a_board_address_the_link_rule_refuses_is_no_link(self):
        # the board's link is passed by text.link_target as every address the Markdown path draws is: a prefix that makes it no plain
        # address (the registry takes any text) leaves the identifier as text
        for prefix in ('A"M', "A M", "A<M", "A\\M"):
            self.assertIsNone(ticket_links.target(prefix + "-5", None, BOARD, prefix), prefix)
            self.assertNotIn("<a ", str(markdown.render(prefix + "-5", board=BOARD, prefix=prefix)))
        self.assertIsNone(ticket_links.target("ACM-5", None, "", "ACM"))

    def test_a_section_of_a_ticket_the_open_list_does_not_hold_leads_to_it(self):
        built = ticket_links.index_of(None, None, {"id-9": ("ACM-9", "p-p2")})
        self.assertEqual(ticket_links.target("ACM-9", built, BOARD, "ACM").href, "/?tab=p-p2&card=ACM-9")


class DrawnTest(unittest.TestCase):
    def test_each_target_through_the_markdown_path(self):
        built = index(closed=[closed_entry("ACM-100")])
        out = R("open ACM-5, closed ACM-100 and gone ACM-77.", built)
        self.assertEqual(out, '<p>open <a href="/?tab=p-p1&amp;card=ACM-5">ACM-5</a>, closed '
                              '<a href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-100#a-ACM-100">ACM-100</a> and gone '
                              + A % (BOARD + "/ACM/issues/ACM-77", "ACM-77") + ".</p>")

    def test_in_the_window_a_view_link_has_target_top(self):
        self.assertEqual(R("ACM-5", index(framed=True)), '<p><a href="/?tab=p-p1&amp;card=ACM-5" target="_top">ACM-5</a></p>')

    def test_what_is_left_as_it_is(self):
        built = index()
        cases = {
            "`ACM-5`": "<p><code>ACM-5</code></p>",
            "```\nACM-5\n```": "<pre><code>ACM-5</code></pre>",
            "<b>ACM-5</b>": "<p>&lt;b&gt;ACM-5&lt;/b&gt;</p>",
            "<script>ACM-5</script>": "<p>&lt;script&gt;ACM-5&lt;/script&gt;</p>",
            "OTH-5": "<p>OTH-5</p>",
            "XACM-5 ACM-5a ACM-5-3 ACM-05 acm-5": "<p>XACM-5 ACM-5a ACM-5-3 ACM-05 acm-5</p>",
            "[ACM-5](javascript:alert(1))": "<p>[ACM-5](javascript:alert(1))</p>",
            'ACM-5"onmouseover=': "<p>ACM-5&#34;onmouseover=</p>",
        }
        for text, wanted in cases.items():
            self.assertEqual(R(text, built), wanted, text)

    def test_inside_a_links_words_or_address_it_is_not_made_a_second_link(self):
        out = R("[see ACM-5](https://a.example.test/ACM-5)", index())
        self.assertEqual(out, "<p>" + A % ("https://a.example.test/ACM-5", "see ACM-5") + "</p>")
        self.assertEqual(R("https://a.example.test/ACM-5", index()).count("<a "), 1)

    def test_an_identifier_of_five_thousand_characters_is_text(self):
        long_one = "ACM-" + "1" * 5000
        self.assertEqual(R(long_one, index()), "<p>%s</p>" % long_one)

    def test_at_most_max_links_per_text_and_the_rest_as_text(self):
        text = " ".join(["ACM-5"] * (ticket_links.MAX_LINKS + 3))
        out = R(text, index())
        self.assertEqual((out.count("<a "), ticket_links.MAX_LINKS), (100, 100))
        self.assertTrue(out.endswith(" ACM-5 ACM-5 ACM-5</p>"))

    def test_without_an_index_the_board_link_of_before(self):
        self.assertEqual(R("ACM-5"), "<p>" + A % (BOARD + "/ACM/issues/ACM-5", "ACM-5") + "</p>")

    def test_links_off_draws_no_identifier_as_a_link(self):
        self.assertEqual(R("ACM-5", index(), links=False), "<p>ACM-5</p>")

    def test_a_hundred_kilobytes_with_ten_thousand_identifiers_is_drawn_in_linear_time(self):
        built = index(opened=tuple(open_ticket("ACM-%d" % n) for n in range(1, 500)))
        small = " ".join("ACM-%d" % (n % 900 + 1) for n in range(1000))
        large = " ".join("ACM-%d" % (n % 900 + 1) for n in range(10000))
        self.assertGreater(len(large), 50000)
        start = time.monotonic()
        R(small, built)
        one = time.monotonic() - start
        start = time.monotonic()
        out = R(large, built)
        ten = time.monotonic() - start
        self.assertEqual(out.count("<a "), ticket_links.MAX_LINKS)
        self.assertLess(ten, max(0.5, one * 30))

    def test_hostile_marks_between_identifiers_stay_linear(self):
        text = ("ACM-5 " + "*_" * 50 + " ") * 500
        start = time.monotonic()
        R(text[:markdown.MAX_CHARS], index())
        self.assertLess(time.monotonic() - start, 3.0)

    def test_the_index_is_built_only_when_a_text_holds_an_identifier(self):
        built = []

        def build():
            built.append(1)
            return index()
        lazy = ticket_links.Lazy(build)
        R("no identifier here, ACM- and acm-5", lazy)
        self.assertEqual(built, [])
        R("ACM-5 and ACM-6", lazy)
        R("ACM-7", lazy)
        self.assertEqual(built, [1])


if __name__ == "__main__":
    unittest.main()
