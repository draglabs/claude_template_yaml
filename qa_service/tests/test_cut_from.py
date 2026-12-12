"""W-J7: a line `Cut from <identifier>` in a ticket's description gives its card, and its section, a link back to the planning ticket.
Kept beside the kept open list (as nobody-holds is), never in it: the version before reads the list and refuses a field it does not know.
Every value is made up."""
import json
import unittest

import helpers  # noqa: F401
import test_lanes_board as tb
import test_ticket_links_page as tp
from qa import lanes

LINK_ARCHIVE = '<a href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-112#a-ACM-112">ACM-112</a>'
LINK_CARD = '<a href="/?tab=planning&amp;card=ACM-20">ACM-20</a>'


def row(n, description, **extra):
    found = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "description": description, "companyId": "acme"}
    found.update(extra)
    return found


class ReadTest(unittest.TestCase):
    def cut(self, *rows, limit=lanes.OPEN_LIMIT):
        return dict(lanes.cut_from(list(rows), limit, "acme", "ACM"))

    def test_the_line_as_the_board_cycle_writes_it_with_whitespace_and_a_full_stop_tolerated(self):
        for description in ("Cut from ACM-440", "**What:** x\n\nCut from ACM-440", "  Cut from ACM-440.  ", "Cut from  ACM-440 \r\nmore",
                            "a\n\tCut from ACM-440.\n\nCut from ACM-441"):
            self.assertEqual(self.cut(row(1, description)), {"id-1": "ACM-440"}, description)

    def test_nothing_else_is_a_cut_from_line(self):
        for description in ("cut from ACM-440", "Cut from: ACM-440", "We Cut from ACM-440", "Cut from ACM-440 and ACM-441", "Cut from OTH-4",
                            "Cut from ACM-044", "Cut from ACM-4x", "Cut from `ACM-440`", "Cut from [ACM-440](https://a.example.test/)",
                            "Cut from ACM-440..", "", None, 12, ["Cut from ACM-440"]):
            self.assertEqual(self.cut(row(1, description)), {}, repr(description))

    def test_only_this_boards_rows_and_no_more_than_are_read(self):
        found = self.cut(row(1, "Cut from ACM-9"), row(2, "Cut from ACM-9", identifier="OTH-2"), row(3, "Cut from ACM-9", companyId="other"),
                         "no row", row(4, "Cut from ACM-9"), limit=4)
        self.assertEqual(found, {"id-1": "ACM-9"})

    def test_a_huge_description_is_looked_at_only_so_far(self):
        far = "x" * lanes.CUT_FROM_SCAN + "\nCut from ACM-9"
        self.assertEqual(self.cut(row(1, far)), {})


class StoreTest(tb.BoardCase):
    def test_kept_beside_the_list_and_read_only_with_the_list_it_was_read_with(self):
        store = self.store()
        listed = store.load_open()
        store.save_open(listed.read_at, listed.body, (), {"id-41": "ACM-112", "id-42": "ACM-1.2", "id-43": "<b>", "id-44": 7})
        self.assertEqual(store.load_cut_from(), {"id-41": "ACM-112"})           # refused at the read: not in a ticket name's shape
        store.save_open(listed.read_at + 1, listed.body)                         # a read with none
        self.assertEqual(store.load_cut_from(), {})

    def test_a_list_kept_by_an_earlier_version_has_none(self):
        store = self.store()
        listed = store.load_open()
        store.save_open(listed.read_at, listed.body, (), {"id-41": "ACM-112"})
        with store._connect() as conn:
            conn.execute("update open_lanes set read_at = read_at + 5")         # the earlier version wrote the list alone
        self.assertEqual(store.load_cut_from(), {})

    def test_bounded_at_the_read(self):
        store = self.store()
        listed = store.load_open()
        store.save_open(listed.read_at, listed.body, (), {"id-%d" % n: "ACM-%d" % (n + 1) for n in range(lanes.OPEN_LIMIT + 50)})
        self.assertEqual(len(store.load_cut_from()), lanes.OPEN_LIMIT)

    def test_the_kept_body_holds_no_new_field(self):
        self.board.open_rows[3]["description"] = "Cut from ACM-112"
        self.refresh()
        body = json.loads(self.store().load_open().body)
        self.assertNotIn("cut_from", json.dumps(body))
        self.assertEqual(self.store().load_cut_from(), {"id-41": "ACM-112"})


class DrawnTest(tp.Case):
    def test_a_card_links_back_to_its_planning_ticket(self):
        self.board.open_rows[3]["description"] = "**What:** built.\n\nCut from ACM-112."           # ACM-41, a card with no section
        self.board.open_rows[0]["description"] = "Cut from ACM-20"                               # ACM-1, a card with a section
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertIn('<p class="qa-card-line">Cut from %s</p>' % LINK_ARCHIVE, tb.card_of(text, "ACM-41"))
        self.assertIn('<p class="qa-card-line">Cut from %s</p>' % LINK_CARD, tb.card_of(text, "ACM-1"))
        self.assertIn('<p class="qa-sub qa-cut-from">Cut from %s</p>' % LINK_CARD, text)        # the section, in the stacked list
        fragment = self.client.get("/view/board?tab=p-p1", tp.HOST).text
        self.assertIn('<p class="qa-card-line">Cut from %s</p>' % LINK_ARCHIVE, fragment)

    def test_absent_no_line_and_no_error(self):
        text = self.page(path="/?tab=p-p1")
        self.assertNotIn("Cut from", text)

    def test_a_line_added_moves_the_version_so_an_open_page_draws_it(self):
        before = self.client.get("/view/version", tp.HOST).text
        self.board.open_rows[3]["description"] = "Cut from ACM-112"
        self.refresh()
        self.refresh()
        self.assertNotEqual(json.loads(before)["version"], json.loads(self.client.get("/view/version", tp.HOST).text)["version"])

    def test_a_pair_kept_under_another_prefix_is_not_drawn(self):
        store = self.store()                # kept before the registration's prefix was changed: not this board's planning ticket
        listed = store.load_open()
        store.save_open(listed.read_at, listed.body, (), {"id-41": "OTH-12", "id-1": "ACM-20"})
        text = self.page(path="/?tab=p-p1")
        self.assertNotIn("OTH-12", text)
        self.assertIn("Cut from " + LINK_CARD, text)

    def test_another_boards_planning_ticket_is_no_link(self):
        self.board.open_rows[3]["description"] = "Cut from OTH-12"
        self.refresh()
        self.refresh()
        self.assertNotIn("Cut from", self.page(path="/?tab=p-p1"))


if __name__ == "__main__":
    unittest.main()
