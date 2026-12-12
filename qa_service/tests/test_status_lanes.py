"""W-J22: the lanes are the board's own statuses, tags say the stop inside one, and the presses hand the ticket on. Pure rules (qa/lanes.py,
qa/lanes_page.py, qa/presses.py, qa/settle.py): no request, no file, no clock. Every value is made up."""
import unittest

import helpers  # noqa: F401
from qa import lanes, lanes_page, presses, settle, waiting
from qa.store import PressRow

NOW = 1_800_000_000.0
AGENTS = {"a-dev": "FW_Developer", "a-ref": "FW_Refactor_Developer", "a-lead": "FW_Paperclip_Lead", "a-strat": "FW_Strategist"}
BY_NAME = {name: agent for agent, name in AGENTS.items()}
TAG_IDS = {"fdr_qa_1": "l1", "fdr_qa_2": "l2", "lead_review": "l3", "fdr_question": "l4", "dev_build": "l7", "dev_refactor": "l8",
           "fdr_blocked": "l6", "str_question": "l9"}
COMMITS = [("app", "0123456789abcdef0123456789abcdef01234567")]


def row(n, status, tags=(), agent=None, person=None, **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "status": status, "assigneeAgentId": agent,
            "assigneeUserId": person, "labels": [{"id": TAG_IDS[one], "name": one} for one in tags],
            "labelIds": [TAG_IDS[one] for one in tags], "projectId": "p1", "companyId": "acme", "goalId": None, "activeRun": None,
            "updatedAt": "2027-01-15T06:00:00Z", "blockedBy": []}
    data.update(extra)
    return data


def kept_of(rows):
    return lanes.read(rows, (), company="acme", prefix="ACM", planning_project_id="pp", agents=AGENTS, previous=None, began=NOW, waiting={},
                      goals=(), goals_problem="", projects={"p1": "App"})


def board_of(rows):
    kept = kept_of(rows)
    return lanes_page.boards([], kept, read_at=NOW, runs=None, now=NOW, presses={})["p-p1"], kept


def card(board, identifier):
    return next(one for lane in board["lanes"] for one in lane["cards"] if one["identifier"] == identifier)


class LaneIsStatusTest(unittest.TestCase):
    def test_every_open_status_is_its_own_lane_whoever_holds_it_and_whatever_it_carries(self):
        rows = [row(1, "backlog", agent="a-dev"), row(2, "todo", agent="a-dev"), row(3, "in_progress", ("dev_build",), agent="a-dev"),
                row(4, "in_review", ("fdr_qa_1",), person="u-1"), row(5, "blocked", ("fdr_blocked",), agent="a-dev"),
                row(6, "in_progress", ("fdr_qa_2",), agent="a-lead"), row(7, "in_review", (), agent="a-ref")]
        board, kept = board_of(rows)
        self.assertEqual([one["name"] for one in board["lanes"]], ["Backlog", "Todo", "In Progress", "In Review", "Blocked"])
        self.assertEqual({one.identifier: one.lane for one in kept.tickets},
                         {"ACM-1": "backlog", "ACM-2": "todo", "ACM-3": "in_progress", "ACM-4": "in_review", "ACM-5": "blocked",
                          "ACM-6": "in_progress", "ACM-7": "in_review"})

    def test_a_status_not_known_is_said_with_its_count_and_cancelled_is_in_no_lane(self):
        board, kept = board_of([row(1, "review_later"), row(2, "review_later"), row(3, "cancelled"), row(4, "todo")])
        self.assertEqual([one.identifier for one in kept.tickets], ["ACM-4"])
        self.assertEqual(kept.strange, (("review_later", 2),))
        self.assertIn("2 tickets are in a status this page does not know (review_later: 2), so in no lane.", board["notes"])
        self.assertEqual(kept.unreadable, 0)


class CountAndTagsTest(unittest.TestCase):
    def test_what_waits_for_him_is_the_backlog_in_review_tagged_for_him_and_blocked_tagged_for_him(self):
        rows = [row(1, "backlog", agent="a-dev"), row(2, "in_review", ("fdr_qa_1",), person="u-1"),
                row(3, "in_review", ("fdr_qa_2",), person="u-1"), row(4, "blocked", ("fdr_blocked",), agent="a-dev"),
                row(5, "blocked", ("fdr_question",), agent="a-dev"), row(6, "blocked", ("str_question",), agent="a-strat"),
                row(7, "todo", agent="a-dev"), row(8, "in_progress", ("lead_review",), agent="a-lead"),
                row(9, "in_review", (), person="u-1"), row(10, "blocked", agent="a-dev")]
        board, _ = board_of(rows)
        self.assertEqual(board["count"], 5)
        self.assertEqual(board["parts"], ["1 to start", "1 to try", "1 to accept", "2 to answer"])
        self.assertEqual({one for one in ("ACM-%d" % n for n in range(1, 11)) if card(board, one)["counted"]},
                         {"ACM-1", "ACM-2", "ACM-3", "ACM-4", "ACM-5"})

    def test_every_card_shows_its_tags_and_the_head_counts_each_tag_on_the_tab(self):
        board, _ = board_of([row(1, "in_progress", ("dev_build",), agent="a-dev"), row(2, "in_progress", ("dev_build",), agent="a-dev"),
                             row(3, "blocked", ("str_question",), agent="a-strat")])
        self.assertEqual(card(board, "ACM-1")["tags"], ["dev_build"])
        self.assertEqual(board["tags"], [("dev_build", 2), ("str_question", 1)])

    def test_a_card_with_no_tag_where_its_status_has_tags_says_so(self):
        board, _ = board_of([row(1, "in_progress", agent="a-dev"), row(2, "in_review", person="u-1"), row(3, "blocked", agent="a-dev"),
                             row(4, "todo", agent="a-dev"), row(5, "in_progress", ("dev_build",), agent="a-dev")])
        for identifier in ("ACM-1", "ACM-2", "ACM-3"):
            self.assertIn(lanes_page.NO_TAG, card(board, identifier)["lines"], identifier)
        for identifier in ("ACM-4", "ACM-5"):
            self.assertNotIn(lanes_page.NO_TAG, card(board, identifier)["lines"], identifier)

    def test_a_card_names_its_holder_as_the_board_names_them(self):
        board, _ = board_of([row(1, "in_progress", ("dev_refactor",), agent="a-ref"), row(2, "in_review", ("fdr_qa_1",), person="u-1"),
                             row(3, "todo")])
        self.assertEqual(card(board, "ACM-1")["holder"]["name"], "FW_Refactor_Developer")
        self.assertEqual(card(board, "ACM-2")["holder"]["name"], lanes_page.A_PERSON)
        self.assertEqual(card(board, "ACM-3")["holder"]["name"], lanes_page.NOBODY)

    def test_in_review_with_no_person_says_why_it_has_no_button(self):
        board, _ = board_of([row(1, "in_review", ("fdr_qa_1",), agent="a-dev")])
        self.assertIn(lanes_page.NO_PERSON, card(board, "ACM-1")["lines"])


class BlockedOnAnotherTest(unittest.TestCase):
    def test_a_blocked_card_waiting_on_an_open_ticket_names_it_where_it_stands_and_that_it_starts_by_itself(self):
        waits = {"unresolvedBlockerCount": 1, "reason": "active_dependency", "sampleBlockerIdentifier": "ACM-2"}
        board, _ = board_of([row(1, "blocked", agent="a-dev", blockerAttention=waits), row(2, "in_progress", ("dev_build",), agent="a-dev")])
        found = card(board, "ACM-1")
        self.assertEqual(found["waits"]["on"], "ACM-2")
        self.assertEqual(found["waits"]["stands"], "In Progress, held by FW_Developer.")
        self.assertEqual(found["waits"]["starts"], lanes_page.STARTS)
        self.assertNotIn(lanes_page.NO_TAG, found["lines"])
        self.assertFalse(found["counted"])

    def test_an_open_child_is_not_a_blocker(self):
        child = {"unresolvedBlockerCount": 1, "reason": "active_child", "sampleBlockerIdentifier": "ACM-2"}
        board, _ = board_of([row(1, "blocked", agent="a-dev", blockerAttention=child)])
        found = card(board, "ACM-1")
        self.assertIsNone(found["waits"])
        self.assertIn(lanes_page.CHILD % "ACM-2", found["lines"])


class WaitsForHimOnlyInReviewTest(unittest.TestCase):
    def test_a_ticket_tagged_for_a_round_in_another_status_is_the_teams_and_has_no_section(self):
        rows = [row(1, "in_review", ("fdr_qa_1",), person="u-1"), row(2, "in_progress", ("fdr_qa_1",), agent="a-dev"),
                row(3, "blocked", ("fdr_qa_2",), agent="a-dev"), row(4, "in_review", ("fdr_qa_2",), person="u-1")]
        self.assertEqual([one["identifier"] for one in waiting.wanted_rows(rows, "ACM")], ["ACM-1", "ACM-4"])
        found, unreadable = waiting.tickets_from(rows, {}, {"p1": "App"}, "ACM")
        self.assertEqual((sorted(one.identifier for one in found), unreadable), (["ACM-1", "ACM-4"], 0))


def decide(kind, fresh, drafts=("it breaks",), maker=""):
    return presses.decide(kind, fresh, TAG_IDS, BY_NAME, list(drafts), "alice", COMMITS, maker)


class EachPressTest(unittest.TestCase):
    """Each press's one update, exactly (W-J22)."""

    def test_start_is_todo_with_its_comment_and_nothing_else(self):
        plan = decide("start", row(1, "backlog", agent="a-dev")).value
        self.assertEqual((plan.status, plan.label_ids, plan.assignee, plan.clear_user, plan.waits_on), ("todo", None, "", False, ()))
        self.assertTrue(plan.comment.startswith("Start\n"))

    def test_start_with_an_open_blocker_is_blocked(self):
        fresh = row(1, "backlog", agent="a-dev", blockedBy=[{"identifier": "ACM-9", "status": "in_progress"}])
        plan = decide("start", fresh).value
        self.assertEqual((plan.status, plan.waits_on), ("blocked", ("ACM-9",)))

    def test_start_on_a_ticket_no_longer_in_the_backlog_sends_nothing(self):
        self.assertEqual(decide("start", row(1, "todo", agent="a-dev")).problem, presses.START_GONE % "ACM-1")

    def test_qa_complete_hands_it_to_the_refactor_developer_and_swaps_the_tag(self):
        plan = decide("complete", row(1, "in_review", ("fdr_qa_1",), person="u-1")).value
        self.assertEqual((plan.status, plan.assignee, plan.clear_user, plan.label_ids), ("in_progress", "a-ref", True, ("l8",)))

    def test_accept_hands_it_to_the_lead_and_swaps_the_tag(self):
        for kind in ("accept", "accept_keep"):
            plan = decide(kind, row(1, "in_review", ("fdr_qa_2",), person="u-1")).value
            self.assertEqual((plan.status, plan.assignee, plan.clear_user, plan.label_ids), ("in_progress", "a-lead", True, ("l3",)))

    def test_send_back_on_round_1_goes_to_the_maker_tagged_dev_build(self):
        plan = decide("back_1", row(1, "in_review", ("fdr_qa_1",), person="u-1"), maker="a-dev").value
        self.assertEqual((plan.status, plan.assignee, plan.clear_user, plan.label_ids), ("in_progress", "a-dev", True, ("l7",)))
        self.assertTrue(plan.comment.startswith("Back to the team\n"))
        self.assertIn("> it breaks", plan.comment)

    def test_send_back_on_round_2_goes_to_the_refactor_developer_tagged_dev_refactor(self):
        plan = decide("back_2", row(1, "in_review", ("fdr_qa_2",), person="u-1")).value
        self.assertEqual((plan.status, plan.assignee, plan.clear_user, plan.label_ids), ("in_progress", "a-ref", True, ("l8",)))


class RefusalTest(unittest.TestCase):
    """Each refusal is made before any write, and says why."""

    def test_no_person_not_in_review_no_tag(self):
        self.assertEqual(decide("complete", row(1, "in_review", ("fdr_qa_1",), agent="a-dev")).problem, presses.NO_PERSON % "ACM-1")
        self.assertEqual(decide("complete", row(1, "in_progress", ("fdr_qa_1",), person="u-1")).problem, presses.NOT_IN_REVIEW % "ACM-1")
        self.assertIn("does not carry fdr_qa_1", decide("complete", row(1, "in_review", (), person="u-1")).problem)

    def test_a_tag_or_an_agent_the_board_lacks_is_named(self):
        fresh = row(1, "in_review", ("fdr_qa_1",), person="u-1")
        lacking = presses.decide("complete", fresh, {k: v for k, v in TAG_IDS.items() if k != "dev_refactor"}, BY_NAME, [], "alice", COMMITS)
        self.assertIn("no tag named dev_refactor", lacking.problem)
        no_agent = presses.decide("complete", fresh, TAG_IDS, {k: v for k, v in BY_NAME.items() if k != "FW_Refactor_Developer"}, [],
                                  "alice", COMMITS)
        self.assertIn("no agent named FW_Refactor_Developer", no_agent.problem)

    def test_send_back_with_no_maker_or_no_note_sends_nothing(self):
        fresh = row(1, "in_review", ("fdr_qa_1",), person="u-1")
        self.assertEqual(decide("back_1", fresh).problem, presses.NO_MAKER % ("ACM-1", presses.NO_MAKER_COMMENT))
        self.assertEqual(decide("back_1", fresh, drafts=(), maker="a-dev").problem, presses.NO_NOTE)

    def test_the_maker_is_the_agent_of_the_latest_what_to_try_when_the_board_lists_it(self):
        listed = [{"body": "## What to try\nold", "createdAt": "2027-01-15T01:00:00Z", "authorAgentId": "a-lead"},
                  {"body": "## What to try\nnew", "createdAt": "2027-01-15T02:00:00Z", "authorAgentId": "a-dev"},
                  {"body": "a later note", "createdAt": "2027-01-15T03:00:00Z", "authorAgentId": "a-ref"}]
        self.assertEqual(presses.tried_by(listed, list(AGENTS)), "a-dev")
        self.assertEqual(presses.tried_by(listed, ["a-lead"]), "")
        self.assertEqual(presses.tried_by([dict(listed[1], authorAgentId=None)], list(AGENTS)), "")


def press_row(kind, agent="", waits_on=None):
    return PressRow(1, "id-1", presses.KINDS[kind].round, NOW, kind, "alice", NOW, "", "", "unconfirmed", [], waits_on=waits_on,
                    agent=agent)


class LandedTest(unittest.TestCase):
    """Landed = the status, the assignee and the tag the press set, by the ticket's own fresh read. No rule reads fdr_start."""

    def test_each_hand_over_is_landed_only_as_it_set_the_ticket(self):
        cases = [("complete", "", row(1, "in_progress", ("dev_refactor",), agent="a-ref")),
                 ("accept", "", row(1, "in_progress", ("lead_review",), agent="a-lead")),
                 ("back_1", "a-dev", row(1, "in_progress", ("dev_build",), agent="a-dev")),
                 ("back_2", "", row(1, "in_progress", ("dev_refactor",), agent="a-ref"))]
        for kind, agent, landed in cases:
            press = press_row(kind, agent)
            self.assertTrue(settle.applied_by(landed, press, BY_NAME), kind)
            self.assertFalse(settle.applied_by(dict(landed, assigneeUserId="u-1"), press, BY_NAME), kind)     # the person left on it
            self.assertFalse(settle.applied_by(dict(landed, status="in_review"), press, BY_NAME), kind)
            self.assertFalse(settle.applied_by(dict(landed, labels=[]), press, BY_NAME), kind)
            both = landed["labels"] + [{"id": TAG_IDS[presses.KINDS[kind].remove], "name": presses.KINDS[kind].remove}]
            self.assertFalse(settle.applied_by(dict(landed, labels=both), press, BY_NAME), kind)                # the tag it takes off still on
            self.assertFalse(settle.applied_by(dict(landed, assigneeAgentId="a-strat"), press, BY_NAME), kind)

    def test_start_is_landed_out_of_the_backlog_as_it_set_it(self):
        self.assertTrue(settle.applied_by(row(1, "todo"), press_row("start", waits_on="[]"), BY_NAME))
        self.assertTrue(settle.applied_by(row(1, "in_progress"), press_row("start", waits_on="[]"), BY_NAME))
        self.assertFalse(settle.applied_by(row(1, "backlog"), press_row("start", waits_on="[]"), BY_NAME))
        self.assertFalse(settle.applied_by(row(1, "blocked"), press_row("start", waits_on="[]"), BY_NAME))
        self.assertTrue(settle.applied_by(row(1, "blocked"), press_row("start", waits_on='["ACM-9"]'), BY_NAME))

    def test_where_a_press_waits_is_the_tag_or_the_backlog(self):
        self.assertTrue(presses.waits_here(row(1, "backlog"), presses.KINDS["start"]))
        self.assertFalse(presses.waits_here(row(1, "todo"), presses.KINDS["start"]))
        self.assertTrue(presses.waits_here(row(1, "in_review", ("fdr_qa_1",)), presses.KINDS["back_1"]))
        self.assertFalse(presses.waits_here(row(1, "in_progress", ("dev_build",)), presses.KINDS["back_1"]))


if __name__ == "__main__":
    unittest.main()
