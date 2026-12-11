"""W-J7, with it (ruled 2026-12-10, from W-J5's security pass): an identifier outside a ticket name's shape (wellformed.ticket_name) is
refused where each list is read and counted as unreadable, in every list: two identifiers that differ only in punctuation (`ACM-1.2`,
`ACM-1-2`) would share one section key (view.key_of), so one's card button could submit the other's form. Every value is made up."""
import re

import test_archive as ta
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv
from qa import archive, lanes, view
from qa.wellformed import ticket_name

TWINS = ("ACM-1.2", "ACM-1-2")


class EveryListTest(tb.BoardCase):
    def drawn(self, path="/?tab=p-p1"):
        self.refresh()
        self.refresh()
        return self.page(path=path)

    def test_twins_in_a_waiting_list_are_refused_and_counted_and_share_no_key(self):
        self.assertEqual(view.key_of(TWINS[0]), view.key_of(TWINS[1]))      # why: one key for two tickets
        self.board.rows_by_label["label-1"] += [tv.row(91, (tv.L1,), identifier=TWINS[0]), tv.row(92, (tv.L1,), identifier=TWINS[1])]
        text = self.drawn()
        self.assertNotIn("t-ACM-1-2", text)
        self.assertIn("2 tickets from the board could not be read.", text)

    def test_in_the_open_list(self):
        self.board.open_rows += [tl.open_row(91, identifier=TWINS[0]), tl.open_row(92, identifier=TWINS[1])]
        text = self.drawn()
        self.assertNotIn("t-ACM-1-2", text)
        self.assertEqual(self.kept().unreadable, 2)
        self.assertIn("2 tickets from the board could not be read.", tb.board_of(text, "p-p1"))

    def test_in_the_planning_list(self):
        self.board.rows_by_label["label-4"] += [tn.prow(91, identifier=TWINS[0]), tn.prow(92, identifier=TWINS[1])]
        text = self.drawn("/?tab=planning")
        self.assertNotIn("t-ACM-1-2", text)
        self.assertIn("2 tickets from the board could not be read.", text)

    def test_in_the_closed_list(self):
        rows = [ta.closed(101), ta.closed(102, identifier=TWINS[0]), ta.closed(103, identifier=TWINS[1])]
        self.board.rows_by_status = {"done": rows}
        self.page(path="/?tab=p-p1&sub=archive")
        self.fake.run_behind()
        text = self.page(path="/?tab=p-p1&sub=archive")
        self.assertNotIn("a-ACM-1-2", text)
        self.assertIn("a-ACM-101", text)
        listed = archive.Kept.from_json(self.store().load_archive().body)
        self.assertEqual(listed.unreadable, 2)

    def test_every_kept_identifier_is_a_ticket_name_so_no_two_share_a_key(self):
        odd = ["ACM-7", "ACM-7.0", "ACM-7_0", "ACM-7 ", "ACM-7/x", "ACM-7#", "ACM-٧"]
        self.board.rows_by_label["label-1"] += [tv.row(80 + n, (tv.L1,), identifier=one) for n, one in enumerate(odd)]
        self.board.open_rows += [tl.open_row(90 + n, identifier=one) for n, one in enumerate(odd[1:])]
        text = self.drawn()
        keys = re.findall(r'data-qa-card="(t-[^"]+)"', text)
        self.assertEqual(len(keys), len(set(keys)))
        for one in self.kept().tickets:
            self.assertEqual(ticket_name(one.identifier), one.identifier)
        self.assertEqual(keys.count("t-ACM-7"), 1)

    def test_a_list_row_in_the_shape_is_kept_as_before(self):
        self.board.open_rows.append(tl.open_row(93, identifier="ACM-93"))
        self.drawn()
        self.assertIsNotNone(self.ticket(93))
        self.assertEqual(self.kept().unreadable, 0)


def test_the_shape():
    # the rule the readers share, for the record
    assert ticket_name("ACM-12") == "ACM-12"
    assert all(ticket_name(one) != one for one in TWINS)
    assert lanes.OPEN_LIMIT
