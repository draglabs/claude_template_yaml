import unittest

import helpers  # noqa: F401
from qa import planning, presses, waiting
from qa.answer import Answer

SHA = "0123456789abcdef0123456789abcdef01234567"
ONE = [("app", SHA)]
BOARD_LABELS = {"fdr_qa_1": "l1", "fdr_qa_2": "l2", "lead_review": "l3", "fdr_question": "l4", "other": "l9"}
AGENTS = {"FW_Refactor_Developer": "a-ref", "FW_Paperclip_Lead": "a-lead", "FW_Strategist": "a-strat"}


def row(*names, assignee="a-builder", **extra):
    ids = {"fdr_qa_1": "l1", "fdr_qa_2": "l2", "fdr_question": "l4", "other": "l9", "lead_review": "l3"}
    data = {"id": "id-1", "identifier": "ACM-1", "title": "T", "labels": [{"id": ids[n], "name": n} for n in names],
            "labelIds": [ids[n] for n in names], "assigneeAgentId": assignee, "updatedAt": "2026-12-01T10:00:00Z"}
    data.update(extra)
    return data


def decide(kind, ticket, drafts=(), labels=BOARD_LABELS, agents=AGENTS, commits=ONE):
    return presses.decide(kind, ticket, labels, agents, list(drafts), "alice", commits)


class PressTest(unittest.TestCase):
    def test_qa_complete_clears_the_first_label_keeps_the_others_and_hands_the_ticket_on_in_progress(self):
        got = decide("complete", row("fdr_qa_1", "other"), ["a note"]).value
        self.assertEqual((got.label_ids, got.assignee, got.status, got.round), (("l9",), "a-ref", "in_progress", "1"))
        self.assertEqual(got.comment.split("\n")[0], "QA complete")
        self.assertIn("> a note", got.comment)
        self.assertTrue(got.comment.rstrip("\n").endswith("By: alice\nDeployed commit: " + SHA))

    def test_accept_swaps_the_second_label_for_lead_review_and_goes_to_the_lead(self):
        got = decide("accept", row("fdr_qa_2", "other")).value
        self.assertEqual((sorted(got.label_ids), got.assignee, got.status, got.round), (["l3", "l9"], "a-lead", "in_progress", "2"))
        self.assertEqual(got.comment.split("\n")[0], "Accept")
        self.assertEqual(decide("accept_keep", row("fdr_qa_2")).value.comment.split("\n")[0], "Accept, keep the flag")

    def test_a_planning_press_clears_the_question_and_names_the_same_holder_again(self):
        for kind, first in (("write", "Write the ticket"), ("cut", "Cut the ticket")):
            got = decide(kind, row("fdr_question", "other", assignee="a-strat")).value
            self.assertEqual((got.label_ids, got.assignee, got.status, got.round), (("l9",), "a-strat", "in_progress", "planning"))
            self.assertEqual(got.comment.split("\n")[0], first)

    def test_a_planning_ticket_with_no_assignee_is_refused_in_one_sentence(self):
        for blank in ("", None):
            got = decide("write", row("fdr_question", assignee=blank))
            self.assertFalse(got.ok)
            self.assertIn("no agent", got.problem)
            self.assertIn("Nothing was sent", got.problem)

    def test_a_ticket_that_no_longer_carries_the_label_is_refused(self):
        for kind, ticket in (("complete", row("fdr_qa_2")), ("accept", row("fdr_qa_1")), ("write", row("other")), ("complete", row())):
            got = decide(kind, ticket)
            self.assertFalse(got.ok, kind)
            self.assertIn("any more", got.problem)

    def test_a_ticket_in_its_final_round_cannot_be_qa_completed(self):
        self.assertFalse(decide("complete", row("fdr_qa_1", "fdr_qa_2")).ok)

    def test_a_missing_agent_or_label_refuses_whole_and_names_what_is_missing(self):
        got = decide("complete", row("fdr_qa_1"), agents={"FW_Paperclip_Lead": "x"})
        self.assertFalse(got.ok)
        self.assertIn("FW_Refactor_Developer", got.problem)
        self.assertIn("behind the framework", got.problem)
        got = decide("accept", row("fdr_qa_2"), labels={"fdr_qa_2": "l2"})
        self.assertIn("lead_review", got.problem)
        both = decide("accept", row("fdr_qa_2"), labels={}, agents={})
        self.assertIn("lead_review", both.problem)
        self.assertIn("FW_Paperclip_Lead", both.problem)

    def test_an_unknown_kind_is_refused(self):
        self.assertFalse(decide("approve", row("fdr_qa_1")).ok)

    def test_the_round_s_identity_is_the_time_the_ticket_began_waiting(self):
        one = decide("complete", row("fdr_qa_1", blockedTransitionAt="2026-12-01T08:00:00Z")).value
        self.assertEqual(one.since, waiting.since_of({"blockedTransitionAt": "2026-12-01T08:00:00Z", "updatedAt": "2026-12-02T08:00:00Z"}))
        self.assertEqual(waiting.since_of({"updatedAt": "2026-12-02T08:00:00Z"}), waiting.parse_time("2026-12-02T08:00:00Z"))
        self.assertEqual(waiting.since_of({}), 0.0)

    def test_the_commit_that_is_not_known_ends_the_comment(self):
        got = decide("complete", row("fdr_qa_1"), commits=[("app", None)]).value
        self.assertTrue(got.comment.rstrip("\n").endswith("By: alice\ndeployed commit not known"))


def comment(body, at, author="agent"):
    return {"body": body, "createdAt": at, "authorType": author}


PROJECT, STRAT = "p-plan", "a-strat"


def prow(n, **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Plan %d" % n, "projectId": PROJECT, "assigneeAgentId": STRAT,
            "status": "blocked", "labels": [{"id": "l4", "name": "fdr_question"}], "updatedAt": "2026-12-01T10:00:00Z"}
    data.update(extra)
    return data


class PlanningTest(unittest.TestCase):
    def test_only_open_tickets_of_the_planning_project_on_the_strategist_carrying_the_question_are_planning_tickets(self):
        rows = [prow(1), prow(2, projectId="other"), prow(3, assigneeAgentId="a-other"), prow(4, status="done"), prow(5, status="cancelled"),
                prow(6, labels=[]), prow(7, identifier="OTH-7"), prow(1)]
        self.assertEqual([r["identifier"] for r in planning.select(rows, PROJECT, STRAT, "ACM")], ["ACM-1"])

    def test_a_ticket_shows_the_strategists_last_comment_and_the_stage_from_the_stakeholders_comments(self):
        listed = [comment("first answer", "2026-12-01T09:00:00Z"), comment("last answer", "2026-12-01T10:00:00Z"),
                  comment("QA notes\n> x", "2026-12-01T11:00:00Z", "user")]
        one, = planning.tickets_from([prow(1)], {"id-1": Answer(value=listed)}, "")
        self.assertEqual((one.strategist_last, one.written), ("last answer", False))
        self.assertEqual(one.stage_words, "Planning")
        listed.append(comment("Write the ticket", "2026-12-01T12:00:00Z", "user"))
        one, = planning.tickets_from([prow(1)], {"id-1": Answer(value=listed)}, "")
        self.assertTrue(one.written)
        self.assertEqual(one.stage_words, "Written, ready to cut")

    def test_the_longest_waiting_is_first_and_a_comment_that_could_not_be_read_is_said(self):
        rows = [prow(1, updatedAt="2026-12-03T10:00:00Z"), prow(2, updatedAt="2026-12-01T10:00:00Z")]
        found = planning.tickets_from(rows, {"id-1": Answer(problem="reading the comments could not be done: HTTP 500")}, "")
        self.assertEqual([t.identifier for t in found], ["ACM-2", "ACM-1"])
        self.assertIn("HTTP 500", found[1].comments_problem)
        self.assertTrue(found[0].comments_problem)

    def test_a_ticket_survives_being_kept_and_read_back(self):
        one, = planning.tickets_from([prow(1)], {"id-1": Answer(value=[comment("a", "2026-12-01T09:00:00Z")])}, "")
        self.assertEqual(planning.PlanningTicket.from_dict(one.to_dict()), one)


if __name__ == "__main__":
    unittest.main()
