"""W-J7: the try harness's layer `w_j7` (with `w_j3`): on each board a what-to-try naming every kind of identifier, hostile text around
one, a `Cut from` line on a waiting ticket, and two rows whose identifiers differ only in punctuation. Every value is made up."""
import unittest

from test_try_lanes import get, open_rows, world
import trydata  # noqa: F401


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.world = world("w_j3", "w_j7")

    def test_what_to_try_names_each_kind(self):
        for name, prefix, other in (("north", "NTH", "STH"), ("south", "STH", "NTH")):
            board = self.world.boards[name]
            body = board.comments_by_issue["id-%s-1" % prefix][-1]["body"]
            self.assertTrue(body.startswith("## What to try\n"))
            for named in ("%s-2 (open, with a section" % prefix, "%s-401 (open, the team's" % prefix, "%s-440" % prefix, "%s-9999" % prefix, "%s-401" % other, "X%s-401" % prefix, "`%s-401`" % prefix,
                          "[%s-401](https://docs.example.test/" % prefix, "<script>%s-401</script>" % prefix, "%s-" % prefix + "4" * 5000):
                self.assertIn(named, body, (name, named))

    def test_a_waiting_ticket_says_it_was_cut_from_the_closed_planning_ticket(self):
        rows = open_rows(self.world.boards["north"])
        self.assertTrue(rows["NTH-1"]["description"].endswith("\n\nCut from NTH-440."))

    def test_two_rows_differ_only_in_punctuation(self):
        status, rows = get(self.world.boards["north"], "north", "companies/co-north/issues?labelId=label-1")
        found = {row["identifier"] for row in rows}
        self.assertLessEqual({"NTH-1.2", "NTH-1-2"}, found)


if __name__ == "__main__":
    unittest.main()
