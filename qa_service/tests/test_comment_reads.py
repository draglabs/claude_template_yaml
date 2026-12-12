"""W-H7 fix 2: a board refresh reads a ticket's comments only when they may have changed (comment_reads.may_have_changed: its
`updatedAt` moved since they were read), always for a ticket with a held press, a ticket new to the lists, and one whose last read
failed, and at least once every comment_reads.SAFETY_S whatever (spread over the tickets). Through the WSGI app against the fake board
on the fake clock, the page asking every 20 seconds. Every value is made up; nothing opens a connection."""
import json
from collections import Counter

import helpers  # noqa: F401  (puts the service on the path)
import test_notes_presses as n
import test_view_page as tv
from qa import archive, comment_reads, fresh

HOST = n.HOST


class ReadsCase(n.Case):
    extra = 0          # waiting tickets beyond the two of the case (and its one planning ticket)

    def setUp(self):
        super().setUp()
        for i in range(self.extra):
            row = tv.row(100 + i, (n.L1,), updatedAt="2026-12-01T10:%02d:00Z" % i)
            self.board.rows_by_label["label-1"].append(row)
            self.board.comments_by_issue["id-%d" % (100 + i)] = [tv.comment("## What to try\ntry %d" % i)]
        self.page()
        self.fake.run_behind()
        self.board.calls.clear()

    def ask(self, seconds):
        """The page asks every POLL_EVERY_S for `seconds`; what each poll queued runs behind it."""
        for _ in range(int(seconds // fresh.POLL_EVERY_S)):
            self.clock.forward(fresh.POLL_EVERY_S)
            self.client.get("/view/version", HOST)
            self.fake.run_behind()

    def kinds(self):
        return Counter(name for name, _ in self.board.calls)

    def read_comments_of(self):
        return [args[0] for name, args in self.board.calls if name == "comments"]

    def version(self):
        return json.loads(self.client.get("/view/version", HOST).text)["version"]


class IdleTest(ReadsCase):
    def test_an_idle_hour_costs_the_fixed_calls_and_the_safety_nets_reads_only(self):
        version = self.version()
        self.ask(3600)
        kinds = self.kinds()
        self.assertEqual(kinds["who_am_i"], 60)
        self.assertEqual(kinds["issues_with_label"], 180)
        self.assertEqual(kinds["agents"], 60)
        # Three tickets, each read again by the safety net at least once in SAFETY_S and at most once in half of it.
        self.assertGreaterEqual(kinds["comments"], 3 * 3600 // comment_reads.SAFETY_S)
        self.assertLessEqual(kinds["comments"], 3 * 3600 // (comment_reads.SAFETY_S // 2))
        self.assertEqual(kinds.get("labels", 0), 0)            # W-J22: every wanted label is on this board: none is asked again
        self.assertEqual(kinds["issues_with_status"], 60)     # W-J22: the Backlog's list (Start), at every refresh, where fdr_start's was
        self.assertEqual((kinds["open_tickets"], kinds["goals"]), (60, 60))         # the lanes' read, at every refresh (W-J16)
        self.assertEqual(kinds["closed_tickets"], 3600 // archive.LIST_EVERY_S)     # W-J19: the board's Complete lane, one read a period
        self.assertEqual(set(kinds), {"who_am_i", "issues_with_label", "agents", "comments", "issues_with_status", "open_tickets", "goals",
                                      "closed_tickets"})
        self.assertEqual(self.version(), version)             # nothing new was found, so nothing is drawn again

    def test_the_safety_nets_reads_are_spread_over_the_refreshes(self):
        self.ask(3600)
        per_refresh = Counter()
        refresh = 0
        for name, _ in self.board.calls:
            refresh += name == "who_am_i"
            per_refresh[refresh] += name == "comments"
        self.assertLessEqual(max(per_refresh.values()), 2)


class ThirteenIdleTest(ReadsCase):
    extra = 11

    def test_thirteen_tickets_idle_cost_the_same_fixed_calls_and_a_bounded_share_of_safety_reads(self):
        self.ask(3600)
        kinds = self.kinds()
        self.assertEqual(kinds["who_am_i"] + kinds["issues_with_label"] + kinds["agents"], 300)
        self.assertGreaterEqual(kinds["comments"], 13 * 3600 // comment_reads.SAFETY_S)
        self.assertLessEqual(kinds["comments"], 13 * 3600 // (comment_reads.SAFETY_S // 2))


class MovedTest(ReadsCase):
    def test_a_comment_added_to_one_ticket_is_read_for_that_ticket_alone_and_shown(self):
        self.ask(60)
        self.board.calls.clear()
        before = self.version()
        self.board.comments_by_issue["id-2"].append(tv.comment("## What to try\nsomething new", "2026-12-01T11:00:00Z"))
        self.ask(fresh.BOARD_EVERY_S)
        self.assertEqual(self.read_comments_of(), ["id-2"])
        self.assertNotEqual(self.version(), before)
        self.assertIn("something new", self.client.get("/view/board", HOST).text)

    def test_a_new_ticket_is_read_and_one_that_leaves_and_returns_is_read_again(self):
        self.ask(60)
        self.board.rows_by_label["label-1"].append(tv.row(3, (n.L1,)))
        self.board.comments_by_issue["id-3"] = [tv.comment("## What to try\ntry three")]
        self.board.calls.clear()
        self.ask(60)
        self.assertEqual(self.read_comments_of(), ["id-3"])
        gone = self.board.rows_by_label["label-1"].pop()
        self.ask(60)
        self.board.rows_by_label["label-1"].append(gone)
        self.board.calls.clear()
        self.ask(60)
        self.assertEqual(self.read_comments_of(), ["id-3"])

    def test_a_failed_read_is_read_again_at_the_next_refresh(self):
        self.board.comments_by_issue["id-2"].append(tv.comment("## What to try\nnewer", "2026-12-01T11:00:00Z"))
        self.board.problems["comments"] = "the board did not answer within 5 seconds"
        self.ask(60)
        del self.board.problems["comments"]
        self.board.calls.clear()
        self.ask(60)
        self.assertEqual(self.read_comments_of(), ["id-2"])
        self.board.calls.clear()
        self.ask(60)
        self.assertEqual(self.read_comments_of(), [])

    def test_a_store_with_no_kept_reads_reads_every_ticket_once_and_is_then_quiet(self):
        store = self.app.registry._projects["alpha"].store
        store.keep_comment_reads({}, set())
        self.ask(60)
        self.assertEqual(sorted(self.read_comments_of()), ["id-1", "id-2", "id-20"])
        self.board.calls.clear()
        self.ask(120)
        self.assertEqual(self.read_comments_of(), [])

    def test_the_safety_net_finds_a_change_that_did_not_move_updatedAt_within_its_period(self):
        self.board.comments_move_updated = False                    # as an edited comment might not
        self.ask(60)
        self.board.comments_by_issue["id-2"][0] = tv.comment("## What to try\nedited in place")
        found_at = None
        for minute in range(1, 61):
            self.ask(60)
            if "edited in place" in self.client.get("/view/board", HOST).text:
                found_at = minute
                break
        self.assertIsNotNone(found_at)
        self.assertLessEqual(found_at, comment_reads.SAFETY_S // 60)


class HeldPressTest(ReadsCase):
    def test_a_ticket_with_a_held_press_has_its_comments_read_at_every_refresh(self):
        self.board.clock = self.clock
        self.board.slow = (10 ** 9, 10 ** 9)             # nothing of it ever lands: it stays held
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(self.registry_store().latest_press("id-1", "1").state, "unconfirmed")
        self.board.comments_move_updated = False             # nothing moves: it is read for the hold alone
        self.board.calls.clear()
        self.ask(100)                                            # inside the two minutes before its button comes back
        listed = [args[0] for name, args in self.board.calls if name == "comments" and args[1] == 20]       # the list read's, not the settle's
        self.assertGreaterEqual(self.kinds()["who_am_i"], 2)
        self.assertEqual(listed, ["id-1"] * self.kinds()["who_am_i"])            # every refresh, though nothing moved
        self.assertEqual(self.registry_store().latest_press("id-1", "1").state, "unconfirmed")


class TwoProjectsTest(ReadsCase):
    def test_a_projects_kept_reads_are_its_own(self):
        store = self.app.registry._projects["alpha"].store
        self.ask(60)
        kept = store.load_comment_reads()
        self.assertEqual(sorted(kept), ["id-1", "id-2", "id-20"])
