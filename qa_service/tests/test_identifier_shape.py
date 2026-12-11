"""W-J7, with it (ruled 2026-12-10, from W-J5's security pass): an identifier outside a ticket name's shape (wellformed.is_ticket_name) is
refused where each list is read and counted as unreadable, in every list: two identifiers that differ only in punctuation (`ACM-1.2`,
`ACM-1-2`) would share one section key (view.key_of), so one's card button could submit the other's form. Every value is made up."""
import re
import unittest

import test_archive as ta
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv
from qa import archive, lanes, view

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
        self.clock.forward(archive.LIST_EVERY_S)              # W-J19: a board shown earlier read the list (then empty)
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
        self.assertEqual(keys.count("t-ACM-7"), 1)

    def test_the_fresh_read_at_a_post_confirms_only_a_ticket_name(self):
        # a note for a ticket no list holds is sent only after the board's own row is read and found to be this board's: by the same shape
        for n, identifier in ((94, "ACM-٧"), (95, "ACM-9.5"), (96, "ACM-96")):
            self.board.issues["id-%d" % n] = dict(tv.row(n, (), identifier=identifier), status="in_progress")
        self.page()
        for n in (94, 95, 96):
            self.post("/notify", ticket="id-%d" % n, round="1", note="a note", inplace=True)         # kept as a draft, not confirmed
            self.post("/notify", ticket="id-%d" % n, round="1", inplace=True)                         # sent from the notes no longer waiting
        self.assertEqual([one.get("ticket") or one.get("id") or one for one in self.board.writes], ["id-96"])

    def test_a_list_row_in_the_shape_is_kept_as_before(self):
        self.board.open_rows.append(tl.open_row(93, identifier="ACM-93"))
        self.drawn()
        self.assertIsNotNone(self.ticket(93))
        self.assertEqual(self.kept().unreadable, 0)


# Prefixes the registry's own rule takes (registry.parse_registration: any non-empty text) that are not a ticket name's letters and digits.
ODD_PREFIXES = ("ACM", "A1", "acm", "MY_APP", "MY-APP", "A.B", "9LIVES", "ÅCM", "A" * 30, "ACM 2")


class RegisteredPrefixTest(unittest.TestCase):
    """No project loses its tickets to the shape: whatever prefix the registry accepts, `<prefix>-<number>` is a ticket name of that board
    in every list, and the twins are still refused (within one prefix no two share a section key)."""

    def test_every_prefix_the_registry_takes_keeps_its_tickets_in_every_list(self):
        import helpers
        from qa import planning, waiting
        from qa.registry import parse_registration
        from qa.wellformed import is_ticket_name
        for prefix in ODD_PREFIXES:
            board = dict(helpers.registration("alpha")["board"], ticket_prefix=prefix)
            self.assertEqual(parse_registration(helpers.registration("alpha", board=board), "alpha", "f").board.ticket_prefix, prefix)
            good, twins = prefix + "-7", (prefix + "-7.0", prefix + "-7-0", prefix + "-٧", prefix + "-7 ", prefix + "-")
            self.assertTrue(is_ticket_name(good, prefix), prefix)
            for one in twins:
                self.assertFalse(is_ticket_name(one, prefix), one)
            rows = [tv.row(n, (tv.L1,), identifier=one) for n, one in enumerate((good,) + twins)]
            self.assertEqual([row["identifier"] for row in waiting.wanted_rows(rows, prefix)], [good], prefix)
            tickets, unreadable = waiting.tickets_from(rows, {}, {}, prefix)
            self.assertEqual(([one.identifier for one in tickets], unreadable), ([good], len(twins)), prefix)
            starts = [tv.row(n, ({"id": "label-s", "name": waiting.START_LABEL},), identifier=one) for n, one in enumerate((good,) + twins)]
            tickets, unreadable = waiting.start_tickets_from(starts, {}, prefix, ())
            self.assertEqual(([one.identifier for one in tickets], unreadable), ([good], len(twins)), prefix)
            plans = [tn.prow(n, identifier=one) for n, one in enumerate((good,) + twins)]
            self.assertEqual([row["identifier"] for row in planning.select(plans, "pp", "a-strat", prefix)], [good], prefix)
            self.assertEqual(planning.refused(plans, prefix), len(twins), prefix)
            shut = [ta.closed(100 + n, identifier=one) for n, one in enumerate((good,) + twins)]
            self.assertEqual([one.identifier for one in archive.select(shut, prefix, "acme")], [good], prefix)
            self.assertEqual(archive.refused(shut, prefix, "acme"), len(twins), prefix)
            opened = [tl.open_row(n, identifier=one) for n, one in enumerate((good,) + twins)]
            kept = lanes.read(opened, (), company="acme", prefix=prefix, planning_project_id="pp", agents={}, previous=None, began=0.0,
                              waiting={}, goals=(), goals_problem="", projects={"p1": "App"})
            self.assertEqual([one.identifier for one in kept.tickets], [good], prefix)

    def test_another_prefix_is_never_a_ticket_name_of_this_board(self):
        from qa.wellformed import is_ticket_name
        for value in ("OTH-7", "XACM-7", "acm-7", "ACM7", "-7", "ACM-", None, 7, ["ACM-7"]):
            self.assertFalse(is_ticket_name(value, "ACM"), repr(value))
        self.assertFalse(is_ticket_name("-7", ""))
