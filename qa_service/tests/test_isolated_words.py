"""W-J7, with it (ruled 2026-12-10): the tab labels and today's section titles are the board's words, isolated from the service's around
them (`<bdi>`), as the cards' are: a right-to-left override in a project's name or a ticket's title turns only that name about, never the
count beside it. Every value is made up."""
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv

RLO = "‮"


class IsolatedTest(tb.BoardCase):
    def test_a_tab_label_is_isolated_from_its_count(self):
        self.board.project_names["p3"] = RLO + "Third"            # a board project not known yet: its name is asked
        self.board.open_rows.append(tl.open_row(60, "todo", None, project="p3"))
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertIn('data-qa-tab="p-p3"><bdi>%sThird</bdi> <span class="qa-count">0<' % RLO, text)
        self.assertIn('data-qa-tab="p-p1" aria-current="page"><bdi>App</bdi> <span class="qa-count">', text)

    def test_the_section_titles_are_isolated(self):
        self.board.rows_by_label["label-1"] = [tv.row(1, (tv.L1,), title=RLO + "one")]
        self.board.rows_by_label["label-4"] = [tn.prow(20, title=RLO + "plan")]
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertIn("<bdi>%sone</bdi>\n        </h3>" % RLO, text)
        self.assertIn("<bdi>%splan</bdi></h3>" % RLO, text)
