"""W-J12: the "team" round, its rules (qa/team.py) and the cards it gives (qa/lanes_page.py). Pure: no request, no file, no clock. Every
value is made up.

A ticket of the kept open list that waits in no round of his gets a team round when it is one of two kinds: a slow In progress ticket
(Ask the team) or one carrying fdr_blocked or fdr_question that has no section of its own (Open to answer; the Strategist's planning
ticket has its own, in Planning). Nothing else does."""
import unittest

import helpers  # noqa: F401  (puts the service on the path)

import test_lanes_page as tp
from qa import lanes, lanes_page, team
from qa.lanes import BLOCKED, IN_PROGRESS, IN_REVIEW, NOT_STARTED, QA
from qa.waiting import Snapshot, Ticket

NOW, HOUR = tp.NOW, tp.HOUR
BLOCKED_LABEL, QUESTION = ("fdr_blocked",), ("fdr_question",)
SLOW = dict(run_seen_at=NOW - 8 * HOUR, waited_from=NOW - 9 * HOUR, started=True)


class KindTest(unittest.TestCase):
    """The locator's round as a table: which open ticket gets a team round, and of which kind."""

    def test_the_table(self):
        rows = [
            # (ticket, kind)
            (tp.kept("ACM-1", IN_PROGRESS, **SLOW), team.ASK),
            (tp.kept("ACM-2", IN_PROGRESS, holder="", **SLOW), team.ASK),                              # held by nobody, slow
            (tp.kept("ACM-3", IN_PROGRESS, run_active=True, **dict(SLOW, run_seen_at=NOW)), None),      # a run on it now
            (tp.kept("ACM-4", IN_PROGRESS, run_seen_at=NOW - HOUR, waited_from=NOW - 9 * HOUR), None),   # a run an hour ago
            (tp.kept("ACM-5", IN_PROGRESS, waited_from=NOW - 9 * HOUR), None),                          # no run known: nothing is said
            (tp.kept("ACM-6", IN_PROGRESS, run_seen_at=NOW - 8 * HOUR, waited_from=NOW - HOUR), None),   # in the lane an hour only
            (tp.kept("ACM-7", BLOCKED, labels=BLOCKED_LABEL, status="blocked"), team.ANSWER),
            (tp.kept("ACM-8", BLOCKED, labels=QUESTION, status="blocked"), team.ANSWER),
            # Planning's tab (ruled 2026-12-11): only the Strategist's fdr_question ticket is a planning ticket, with its own section
            (tp.kept("ACM-9", BLOCKED, labels=QUESTION, status="blocked", tab="planning", holder="FW_Strategist"), None),
            (tp.kept("ACM-17", BLOCKED, labels=("fdr_blocked", "fdr_question"), status="blocked", tab="planning", holder="FW_Strategist"), None),
            (tp.kept("ACM-18", BLOCKED, labels=QUESTION, status="blocked", tab="planning"), team.ANSWER),      # a builder's question there
            (tp.kept("ACM-10", BLOCKED, labels=BLOCKED_LABEL, status="blocked", tab="planning"), team.ANSWER),
            (tp.kept("ACM-19", BLOCKED, labels=BLOCKED_LABEL, status="blocked", tab="planning", holder="FW_Strategist"), team.ANSWER),
            (tp.kept("ACM-20", BLOCKED, labels=QUESTION, status="blocked", holder="FW_Strategist"), team.ANSWER),   # the Strategist's, elsewhere
            (tp.kept("ACM-11", BLOCKED, status="blocked", blockers=1, blocker="ACM-2"), None),           # waits on a link: not his
            (tp.kept("ACM-12", QA, labels=("fdr_qa_1",)), None),
            (tp.kept("ACM-13", NOT_STARTED, labels=("fdr_start",)), None),
            (tp.kept("ACM-14", IN_REVIEW, holder="FW_Refactor_Developer", status="in_review", **SLOW), None),   # slow, but in review
            (tp.kept("ACM-15", BLOCKED, labels=("fdr_blocked", "fdr_qa_1"), status="blocked"), team.ANSWER),   # the label that wins
            (tp.kept("ACM-16", IN_PROGRESS, status="blocked", **SLOW), team.ASK),                        # stopped, In progress, slow
        ]
        for ticket, kind in rows:
            with self.subTest(ticket.identifier):
                self.assertEqual(team.kind_of(ticket, None, NOW), kind)

    def test_a_ticket_with_a_section_of_its_own_gets_no_team_round(self):
        read = tp.kept_read(tp.kept("ACM-1", IN_PROGRESS, **SLOW), tp.kept("ACM-7", BLOCKED, labels=BLOCKED_LABEL, status="blocked"),
                            tp.kept("ACM-8", BLOCKED, labels=QUESTION, status="blocked"))
        found = team.candidates(read, None, NOW, sectioned={"id-ACM-8"})
        self.assertEqual([(one.identifier, one.kind, one.round) for one in found],
                         [("ACM-1", team.ASK, team.ROUND), ("ACM-7", team.ANSWER, team.ROUND)])
        self.assertEqual(team.candidates(None, None, NOW, sectioned=set()), ())

    def test_the_runs_read_counts_as_a_run_known(self):
        ticket = tp.kept("ACM-1", IN_PROGRESS, waited_from=NOW - 9 * HOUR)
        runs = tp.RunsRead(runs=({"issueId": "id-ACM-1", "status": "succeeded", "finishedAt": "2027-01-15T00:00:00Z"},))
        self.assertIsNone(team.kind_of(ticket, None, NOW))
        self.assertEqual(team.kind_of(ticket, runs, NOW), team.ASK)        # its last run ended long before (2027-01-15 is < NOW - 6 h)


def row(labels=(), status="blocked", assignee="a-par", project="p1", blocked_by=None):
    data = {"id": "id-7", "identifier": "ACM-7", "status": status, "assigneeAgentId": assignee, "projectId": project,
            "labels": [{"id": "l-" + one, "name": one} for one in labels]}
    if blocked_by is not None:
        data["blockedBy"] = blocked_by
    return data


AGENTS = {"a-par": "FW_Parallel_Developer", "a-ref": "FW_Refactor_Developer", "a-lead": "FW_Paperclip_Lead", "a-strat": "FW_Strategist"}


class StillTest(unittest.TestCase):
    """The post's fresh read: what each case of a ticket that moved since the page answers ("" when it still asks the same)."""

    def moved(self, kind, data, was=""):
        return team.moved_on_board(kind, data, "ACM-7", planning_project_id="pp", agents=AGENTS, was=was)

    def test_ask_the_team_is_refused_once_the_status_left_what_the_page_had_whoever_holds_it(self):
        # QA of the build: set to in_review with its builder still on it, the lane rule alone (the status decides nothing but blocked)
        # still read In progress and the note was posted.
        in_review = row((), status="in_review")
        self.assertEqual(self.moved(team.ASK, in_review, was="in_progress"), team.STATUS_NOW % ("ACM-7", "in progress", "in review"))
        self.assertEqual(self.moved(team.ASK, row((), status="blocked"), was="in_progress"), team.STATUS_NOW % ("ACM-7", "in progress", "blocked"))
        self.assertEqual(self.moved(team.ASK, row((), status="in_progress"), was="blocked"), team.STATUS_NOW % ("ACM-7", "blocked", "in progress"))
        self.assertEqual(self.moved(team.ASK, row((), status="blocked"), was="blocked"), "")           # a stopped one, slow, as the page had it
        self.assertEqual(self.moved(team.ASK, row((), status="in_review", assignee="a-ref"), was="in_progress"),
                         team.LANE_NOW % ("ACM-7", "In review"))                                       # the lane, where it left it
        self.assertEqual(self.moved(team.ANSWER, row(BLOCKED_LABEL, status="in_progress"), was="blocked"), "")   # the label asks, not the status
        self.assertIn("nothing was sent", team.STATUS_NOW)

    def test_still_the_same(self):
        self.assertEqual(self.moved(team.ANSWER, row(BLOCKED_LABEL)), "")
        self.assertEqual(self.moved(team.ANSWER, row(QUESTION, status="in_progress")), "")
        self.assertEqual(self.moved(team.ASK, row((), status="in_progress")), "")
        self.assertEqual(self.moved(team.ASK, row((), status="todo", assignee=None)), "")
        # In the Planning project only the Strategist's fdr_question ticket waits in Planning's own section (ruled 2026-12-11)
        self.assertEqual(self.moved(team.ANSWER, row(QUESTION, project="pp")), "")
        self.assertEqual(self.moved(team.ANSWER, row(BLOCKED_LABEL, project="pp", assignee="a-strat")), "")

    def test_each_case_that_moved(self):
        cases = [
            (team.ANSWER, row(BLOCKED_LABEL, status="done"), team.CLOSED_NOW % ("ACM-7", "done")),
            (team.ASK, row((), status="cancelled"), team.CLOSED_NOW % ("ACM-7", "cancelled")),
            (team.ANSWER, row(("fdr_blocked", "fdr_qa_1")), team.WAITS_NOW % ("ACM-7", "QA (round 1)")),
            (team.ASK, row(("fdr_qa_2",), status="in_progress"), team.WAITS_NOW % ("ACM-7", "Acceptance (round 2)")),
            (team.ASK, row(("fdr_start",), status="todo"), team.WAITS_NOW % ("ACM-7", "Not started")),
            (team.ANSWER, row(QUESTION, project="pp", assignee="a-strat"), team.WAITS_NOW % ("ACM-7", "Planning")),
            (team.ANSWER, row(("fdr_blocked", "fdr_question"), project="pp", assignee="a-strat"), team.WAITS_NOW % ("ACM-7", "Planning")),
            (team.ANSWER, row((), status="in_progress"), team.NO_LONGER_ASKS % "ACM-7"),
            (team.ASK, row(BLOCKED_LABEL), team.LANE_NOW % ("ACM-7", "Blocked")),
            (team.ASK, row((), status="in_review", assignee="a-ref"), team.LANE_NOW % ("ACM-7", "In review")),
            (team.ASK, row((), status="blocked", blocked_by=[{"identifier": "ACM-2", "status": "todo"}]), team.LANE_NOW % ("ACM-7", "Blocked")),
        ]
        for kind, data, said in cases:
            with self.subTest(said):
                self.assertEqual(self.moved(kind, data), said)
                self.assertIn("nothing was sent", said.lower())

    def test_a_status_that_is_not_text_is_not_open(self):
        self.assertEqual(self.moved(team.ANSWER, row(BLOCKED_LABEL, status=None)), team.CLOSED_NOW % ("ACM-7", "not known"))


def team_entry(ticket, kind, may_press=True, tab=tp.TAB):
    shown = team.TeamTicket(id=ticket.id, identifier=ticket.identifier, title=ticket.title, tab=tab, kind=kind)
    return {"ticket": shown, "acts": dict(tp.acts(ticket.identifier, kind="team", may_press=may_press, tab=tab), team=kind),
            "tab": tab, "waited": "", "since": None, "pressed_only": False, "team": kind}


class CardTest(unittest.TestCase):
    """A team round's card: in the lane the open list gives it, counted as before, opening its section; no link to the board."""

    def test_open_to_answer_is_counted_in_blocked_and_opens_the_panel(self):
        ticket = tp.kept("ACM-7", BLOCKED, labels=BLOCKED_LABEL, status="blocked")
        board = tp.board_of([team_entry(ticket, team.ANSWER)], tp.kept_read(ticket))
        card = tp.card(board, "ACM-7")
        self.assertEqual(tp.lane_of_card(board, "ACM-7"), [BLOCKED])
        self.assertTrue(card["counted"])
        self.assertTrue(card["section"])
        self.assertEqual(card["board_link"], "")
        self.assertIn("Needs your answer", card["chips"])
        self.assertEqual(board["count"], 1)

    def test_ask_the_team_stays_in_progress_and_is_not_counted(self):
        ticket = tp.kept("ACM-1", IN_PROGRESS, **SLOW)
        board = tp.board_of([team_entry(ticket, team.ASK)], tp.kept_read(ticket))
        card = tp.card(board, "ACM-1")
        self.assertEqual(tp.lane_of_card(board, "ACM-1"), [IN_PROGRESS])          # never the fdr_question default of a section
        self.assertFalse(card["counted"])
        self.assertIn("Slow", card["chips"])
        self.assertEqual(card["board_link"], "")
        self.assertEqual(board["count"], 0)

    def test_a_card_with_a_press_on_record_says_it_beside_its_team_round(self):
        ticket = tp.kept("ACM-7", BLOCKED, labels=BLOCKED_LABEL, status="blocked")
        presses = {"id-ACM-7": {"first_line": "QA complete", "by": "alice", "when": "2027-01-15 08:00 UTC"}}
        card = tp.card(tp.board_of([team_entry(ticket, team.ANSWER)], tp.kept_read(ticket), presses=presses), "ACM-7")
        self.assertIn("QA complete was pressed by alice on 2027-01-15 08:00 UTC.", card["lines"])


if __name__ == "__main__":
    unittest.main()
