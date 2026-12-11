"""W-J17: the team round's panel on an open ticket whose kept row SAYS nobody holds it (assigneeAgentId null or blank, and no person
assigned) says, before he sends, that the note is posted and nobody is woken; a row that does not say (no key) is taken as held, as the
Archive takes it (archive.holder_of). After the send the answer follows the send's own fresh read. Every value is made up."""
import json
import sqlite3
from contextlib import closing

from markupsafe import escape

import test_team_round_http as tt
from qa import lanes, team


class UnheldCase(tt.TeamCase):
    def kept_row(self, n, **row):
        """ACM-<n>'s row in the open list, changed, and the lists read again."""
        found = next(one for one in self.board.open_rows if one["identifier"] == "ACM-%d" % n)
        for key, value in row.items():
            if value is KeyError:
                found.pop(key, None)
            else:
                found[key] = value
        self.refresh()
        self.board.calls.clear()

    def panel(self, n=46):
        return tt.article(self.page(path="/?tab=p-p1"), "ACM-%d" % n)


class BeforeTest(UnheldCase):
    def test_a_row_that_says_nobody_holds_it_says_so_above_the_box(self):
        self.kept_row(46, assigneeAgentId=None)
        panel = self.panel()
        self.assertIn(escape(team.UNHELD_SAYS[team.ANSWER]), panel)
        self.assertNotIn(escape(team.SAYS[team.ANSWER]), panel)
        self.assertIn("Nobody holds this ticket, so Notify the team posts your note as one comment on it and nobody is woken", panel)

    def test_blank_text_is_nobody_too(self):
        self.kept_row(46, assigneeAgentId="  ")
        self.assertIn(escape(team.UNHELD_SAYS[team.ANSWER]), self.panel())

    def test_ask_the_team_says_it_too(self):
        self.kept_row(47, assigneeAgentId=None)
        self.assertIn(escape(team.UNHELD_SAYS[team.ASK]), self.panel(47))

    def test_a_row_that_does_not_say_is_taken_as_held(self):
        self.kept_row(46, assigneeAgentId=KeyError)
        panel = self.panel()
        self.assertIn(escape(team.SAYS[team.ANSWER]), panel)
        self.assertNotIn("Nobody holds", panel)

    def test_a_person_assigned_holds_it(self):
        self.kept_row(46, assigneeAgentId=None, assigneeUserId="user-7")
        self.assertIn(escape(team.SAYS[team.ANSWER]), self.panel())

    def test_a_held_ticket_is_as_today(self):
        self.assertIn(escape(team.SAYS[team.ANSWER]), self.panel())

    def test_a_list_kept_by_an_earlier_version_is_taken_as_held(self):
        self.kept_row(46, assigneeAgentId=None)
        store = self.app.registry._projects["alpha"].store
        self.assertIn("id-46", store.load_unheld())
        self.assertNotIn("id-47", store.load_unheld())
        kept = store.load_open()
        with closing(sqlite3.connect(store.path)) as conn, conn:        # as 622e64e keeps a read: the list alone
            conn.execute("insert or replace into open_tickets values (1, ?, ?, '', ?)", (kept.read_at + 1, kept.body, kept.read_at + 1))
        self.assertEqual(store.load_unheld(), frozenset())
        self.assertNotIn("Nobody holds", self.panel())

    def test_a_list_that_failed_leaves_what_the_last_read_said(self):
        self.kept_row(46, assigneeAgentId=None)
        self.board.problems["open_tickets"] = "reading the open tickets could not be done: made up"
        self.refresh()
        self.assertIn(escape(team.UNHELD_SAYS[team.ANSWER]), self.panel())


class KeptBesideTest(UnheldCase):
    def test_no_more_ids_are_kept_than_rows_are_read(self):
        rows = [{"id": "id-%d" % n, "assigneeAgentId": None} for n in range(5)] + ["not a row", {"id": 7, "assigneeAgentId": None}]
        self.assertEqual(lanes.unheld(rows, 3), ("id-0", "id-1", "id-2"))
        self.assertEqual(lanes.unheld(rows, 9), ("id-0", "id-1", "id-2", "id-3", "id-4"))


class RollbackTest(UnheldCase):
    """What this version keeps of the open list is read by the version before it (622e64e), whose reader refuses a ticket or a list with
    a field it does not know and then starts every lane stay afresh and forgets every run seen. A field added to the kept body costs
    that on a rollback: keep it beside the body (store.save_open), as nobody holds is."""
    TICKET = {"id", "identifier", "title", "project_id", "status", "assignee_id", "holder", "labels", "blockers", "blocker", "goal",
              "run_active", "run_seen_at", "lane", "lane_since", "lane_updated", "waited_from", "at_least", "tab", "started", "child"}
    LIST = {"company", "tickets", "came", "full", "unreadable", "goals", "goals_problem", "projects", "projects_asked_at", "unplaced",
            "absent"}

    def test_the_kept_body_holds_only_what_the_version_before_reads(self):
        self.kept_row(46, assigneeAgentId=None)
        body = json.loads(self.app.registry._projects["alpha"].store.load_open().body)
        self.assertLessEqual(set(body), self.LIST)
        for one in body["tickets"] + body["absent"]:
            self.assertLessEqual(set(one), self.TICKET)


class AfterTest(UnheldCase):
    def test_sent_on_a_ticket_the_fresh_read_says_nobody_holds_says_nobody_was_woken(self):
        self.board.issues["id-46"]["assigneeAgentId"] = None
        answer = self.notify(note="Use the first.").text
        self.assertIn("Sent 1 note on ACM-46 as one comment.", answer)
        self.assertIn("Nobody holds ACM-46, so nobody was woken.", answer)

    def test_the_fresh_read_decides_not_the_kept_row(self):
        self.kept_row(46, assigneeAgentId=None)
        self.board.issues["id-46"]["assigneeAgentId"] = "a-par"
        answer = self.notify(note="Use the first.").text
        self.assertIn("Sent 1 note on ACM-46 as one comment.", answer)
        self.assertNotIn("Nobody holds", answer)

    def test_a_fresh_read_that_does_not_say_is_taken_as_held(self):
        self.board.issues["id-46"].pop("assigneeAgentId")
        self.assertNotIn("Nobody holds", self.notify(note="Use the first.").text)
