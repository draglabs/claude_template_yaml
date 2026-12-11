"""W-J17: the team round's panel on an open ticket whose kept row SAYS nobody holds it (assigneeAgentId null or blank, and no person
assigned) says, before he sends, that the note is posted and nobody is woken; a row that does not say (no key) is taken as held, as the
Archive takes it (archive.holder_of). After the send the answer follows the send's own fresh read. Every value is made up."""
from markupsafe import escape

import test_team_round_http as tt
from qa import archive, lanes, team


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

    def test_the_kept_row_carries_the_three_values(self):
        self.kept_row(46, assigneeAgentId=None)
        kept = {one.identifier: one for one in lanes.kept_of(self.app.registry._projects["alpha"]).tickets}
        self.assertIs(kept["ACM-46"].nobody_holds, True)
        self.assertIs(kept["ACM-47"].nobody_holds, False)
        self.kept_row(46, assigneeAgentId=KeyError)
        kept = {one.identifier: one for one in lanes.kept_of(self.app.registry._projects["alpha"]).tickets}
        self.assertIsNone(kept["ACM-46"].nobody_holds)

    def test_a_list_kept_before_reads_as_not_saying(self):
        self.assertIsNone(lanes.OpenTicket.from_dict(_old_row()).nobody_holds)


def _old_row():
    return {"id": "id-9", "identifier": "ACM-9", "title": "t", "project_id": "p1", "status": "blocked", "assignee_id": "", "holder": "",
            "labels": [], "blockers": 0, "blocker": "", "goal": "", "run_active": False, "run_seen_at": None, "lane": "in_progress",
            "lane_since": 0.0, "lane_updated": None, "waited_from": 0.0, "at_least": True}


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

    def test_the_archives_words_are_unchanged(self):
        self.assertEqual(archive.UNHELD_SENT,
                         "Nobody holds %s, so nobody was woken and it stays closed: it will not come back to the waiting list by itself.")
