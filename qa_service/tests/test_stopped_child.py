"""Ruled 2026-12-11 (with W-J12): a stopped card whose reason is an open child ticket says so. The open list's row says it
(`blockerAttention.reason` "active_child", its `sampleBlockerIdentifier`); the ticket keeps that child's identifier (`OpenTicket.child`)
and the card says "It has an open child ticket, <identifier>. Nothing will start it by itself." Any other reason, or none: today's
sentence, word for word. Pure; every value made up."""
import unittest

import helpers  # noqa: F401  (puts the service on the path)

import test_lanes as tlanes
import test_lanes_page as tp
from qa import lanes, lanes_page
from qa.lanes import BLOCKED


class KeptTest(unittest.TestCase):
    def test_the_open_child_is_kept_from_the_row(self):
        kept = tlanes.read([
            tlanes.row(16, "blocked", blockerAttention=tlanes.attention(1, "active_child", "ACM-17")),
            tlanes.row(18, "blocked", blockerAttention=tlanes.attention(1, "active_child", "not a ticket <b>")),
            tlanes.row(19, "blocked", blockerAttention=tlanes.attention(1, "active_dependency", "ACM-17")),
            tlanes.row(20, "blocked"),
            tlanes.row(21, "blocked", blockerAttention=tlanes.attention(0, "active_child", "ACM-17")),
        ])
        self.assertEqual(tlanes.one(kept, 16).child, "ACM-17")
        self.assertEqual(tlanes.one(kept, 16).lane, lanes.BLOCKED)                  # W-J22: its status
        self.assertEqual(tlanes.one(kept, 18).child, "")                 # an open child whose name is not in a ticket's shape: not said
        self.assertIsNone(tlanes.one(kept, 19).child)                    # a blocked-by link: not a child
        self.assertIsNone(tlanes.one(kept, 20).child)
        self.assertIsNone(tlanes.one(kept, 21).child)                    # counted 0: no open child

    def test_a_body_kept_before_the_field_reads_with_none(self):
        kept = tlanes.read([tlanes.row(16, "blocked", blockerAttention=tlanes.attention(1, "active_child", "ACM-17"))])
        body = kept.to_json().replace(', "child": "ACM-17"', "")
        self.assertNotIn('"child"', body)
        self.assertIsNone(lanes.Kept.from_json(body).tickets[0].child)

    def test_the_child_moves_the_version(self):
        a = tlanes.read([tlanes.row(16, "blocked", blockerAttention=tlanes.attention(1, "active_child", "ACM-17"))])
        b = tlanes.read([tlanes.row(16, "blocked", blockerAttention=tlanes.attention(1, "active_child", "ACM-18"))])
        self.assertNotEqual(lanes.version_part(a), lanes.version_part(b))


class CardTest(unittest.TestCase):
    def line_of(self, **ticket):
        found = tp.kept("ACM-16", BLOCKED, **ticket)
        return tp.card(tp.board_of([], tp.kept_read(found)), "ACM-16")["lines"]

    def test_an_open_child_is_said(self):
        lines = self.line_of(child="ACM-17")
        self.assertIn("It has an open child ticket, ACM-17. Nothing will start it by itself.", lines)
        self.assertIn(lanes_page.NO_TAG, lines)                              # W-J22: Blocked with no tag and no blocker says so

    def test_an_open_child_with_no_name_is_said_without_one(self):
        self.assertIn("It has an open child ticket. Nothing will start it by itself.", self.line_of(child=""))

    def test_with_none_it_says_it_has_no_tag(self):
        self.assertEqual([one for one in self.line_of() if "child" in one or one == lanes_page.NO_TAG], [lanes_page.NO_TAG])


if __name__ == "__main__":
    unittest.main()


class TryDataTest(unittest.TestCase):
    def test_the_try_boards_child_ticket_is_read_as_one(self):
        import test_try_lanes as tt
        for name, prefix in (("north", "NTH"), ("south", "STH")):
            rows = tt.open_rows(tt.world("w_j3").boards[name], name)
            self.assertEqual(lanes.child_of(rows["%s-416" % prefix]), "%s-417" % prefix)
            self.assertIsNone(lanes.child_of(rows["%s-409" % prefix]))            # a blocked-by link
            self.assertIsNone(lanes.child_of(rows["%s-408" % prefix]))            # stopped, no link and no child
