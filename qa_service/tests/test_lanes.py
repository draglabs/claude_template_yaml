"""W-J4: what the service keeps of a project's open tickets for the lanes (qa/lanes.py), decided from the company's one list of open
tickets and its goals. Pure: no request, no file, no clock. Every value is made up."""
import json
import unittest

from qa import lanes

NOW = 1_800_000_000.0
COMPANY, PREFIX = "acme", "ACM"
AGENTS = {"a-par": "FW_Parallel_Developer", "a-orch": "FW_Orchestrator", "a-ref": "FW_Refactor_Developer", "a-lead": "FW_Paperclip_Lead",
          "a-strat": "FW_Strategist"}
NAMES = {"p1": "App", "p2": "Website", "pp": "Planning", "px": "Elsewhere"}
NO_LINK = {"attentionBlockerCount": 0, "blockingTreeLive": False, "coveredBlockerCount": 0, "directBlockerIssueId": None,
           "pendingFinalizeBlockerIssueIds": [], "reason": None, "sampleBlockerIdentifier": None, "sampleStalledBlockerIdentifier": None,
           "stalledBlockerCount": 0, "state": "none", "terminalBlocker": None, "terminalBlockerIssueId": None, "unresolvedBlockerCount": 0}


def attention(count, reason, sample):
    return dict(NO_LINK, unresolvedBlockerCount=count, reason=reason, sampleBlockerIdentifier=sample, state="blocked")


def row(n, status="todo", assignee="a-par", labels=(), **extra):
    """A row of the open list as the live board sends one (the keys read on 2026-12-10)."""
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "status": status, "assigneeAgentId": assignee,
            "goalId": None, "labels": [{"id": "l-" + name, "name": name} for name in labels], "labelIds": ["l-" + name for name in labels],
            "projectId": "p1", "companyId": COMPANY, "blockerAttention": dict(NO_LINK), "activeRun": None,
            "description": "**What:** ticket %d." % n, "descriptionTruncated": False, "updatedAt": "2027-01-15T06:00:00Z"}
    data.update(extra)
    return data


def read(rows, previous=None, began=NOW, dropped=(), waiting=None, goals=(), goals_problem="", limit=lanes.OPEN_LIMIT):
    return lanes.read(rows, dropped, company=COMPANY, prefix=PREFIX, planning_project_id="pp", agents=AGENTS, previous=previous, began=began,
                      waiting=waiting or {}, goals=goals, goals_problem=goals_problem, projects=NAMES, limit=limit)


def one(kept, n):
    found = [ticket for ticket in kept.tickets if ticket.identifier == "ACM-%d" % n]
    return found[0] if found else None


class LaneTableTest(unittest.TestCase):
    """The spec's table (qa-service.md, "Each tab is a board of six lanes"), one row a line: labels, status, open blockers, holder."""

    def test_the_table(self):
        L = lanes
        table = [
            # labels                      status         blockers holder                     lane
            (("fdr_start",),               "blocked",     0, "FW_Parallel_Developer",  L.NOT_STARTED),
            (("fdr_start",),               "blocked",     1, "FW_Parallel_Developer",  L.NOT_STARTED),   # a label wins over a link
            (("fdr_blocked",),             "blocked",     0, "FW_Orchestrator",        L.BLOCKED),
            (("fdr_question",),            "blocked",     0, "FW_Strategist",          L.BLOCKED),
            (("fdr_blocked",),             "blocked",     1, "FW_Parallel_Developer",  L.BLOCKED),
            ((),                           "blocked",     1, "FW_Orchestrator",        L.BLOCKED),       # waits on an open ticket
            ((),                           "in_progress", 0, "FW_Parallel_Developer",  L.IN_PROGRESS),
            ((),                           "todo",        0, "FW_Orchestrator",        L.IN_PROGRESS),
            ((),                           "backlog",     0, "FW_Strategist",          L.IN_PROGRESS),   # anyone else
            ((),                           "in_progress", 0, "",                       L.IN_PROGRESS),   # nobody
            ((),                           "in_review",   0, "FW_Parallel_Developer",  L.IN_PROGRESS),   # the status decides nothing
            (("fdr_qa_1",),                "in_review",   0, "FW_Developer",           L.QA),
            ((),                           "in_review",   0, "FW_Refactor_Developer",  L.IN_REVIEW),
            ((),                           "todo",        0, "FW_Refactor_Developer",  L.IN_REVIEW),
            (("fdr_qa_2",),                "blocked",     0, "FW_Developer",           L.ACCEPTANCE),
            (("lead_review",),             "in_review",   0, "FW_Paperclip_Lead",      L.ACCEPTANCE),
            ((),                           "in_review",   0, "FW_Paperclip_Lead",      L.ACCEPTANCE),
            # a blocked ticket with no label and no link: its assignee's lane (stopped)
            ((),                           "blocked",     0, "FW_Parallel_Developer",  L.IN_PROGRESS),
            ((),                           "blocked",     0, "FW_Refactor_Developer",  L.IN_REVIEW),
            ((),                           "blocked",     0, "FW_Paperclip_Lead",      L.ACCEPTANCE),
            # a label that names no lane is no label
            (("other",),                   "in_progress", 0, "FW_Parallel_Developer",  L.IN_PROGRESS),
            # two lane labels: where today's page has a rule, it holds (round 2 over round 1, a QA round over fdr_start, any over
            # lead_review); two that name the same lane are that lane
            (("fdr_qa_1", "fdr_qa_2"),     "blocked",     0, "FW_Developer",           L.ACCEPTANCE),
            (("fdr_start", "fdr_qa_1"),    "blocked",     0, "FW_Developer",           L.QA),
            (("fdr_qa_1", "lead_review"),  "blocked",     0, "FW_Developer",           L.QA),
            (("fdr_start", "lead_review"), "blocked",     0, "FW_Developer",           L.NOT_STARTED),
            (("fdr_blocked", "fdr_question"), "blocked",  0, "FW_Developer",           L.BLOCKED),
            # what stops the work wins (the spec's owner, 2026-12-10): fdr_blocked, fdr_question, then today's page's order
            (("fdr_blocked", "fdr_qa_1"),  "blocked",     0, "FW_Developer",           L.BLOCKED),
            (("fdr_question", "fdr_start"), "blocked",    0, "FW_Developer",           L.BLOCKED),
            (("fdr_qa_2", "fdr_question"), "blocked",     0, "FW_Developer",           L.BLOCKED),
            (("lead_review", "fdr_blocked", "fdr_qa_2"), "blocked", 0, "FW_Developer", L.BLOCKED),
        ]
        for labels, status, blockers, holder, lane in table:
            with self.subTest(labels=labels, status=status, blockers=blockers, holder=holder):
                self.assertEqual(lanes.lane_of(labels, status, blockers, holder), lane)

    def test_every_pair_of_lane_labels_follows_the_one_order(self):
        order = ("fdr_blocked", "fdr_question", "fdr_qa_2", "fdr_qa_1", "fdr_start", "lead_review")
        self.assertEqual(lanes.LABEL_ORDER, order)
        for i, first in enumerate(order):
            for second in order[i + 1:]:
                with self.subTest(first=first, second=second):
                    self.assertEqual(lanes.lane_of((second, first), "blocked", 1, "FW_Paperclip_Lead"), lanes.LANE_OF_LABEL[first])

    def test_the_order_agrees_with_todays_page_where_it_has_one(self):
        # waiting.tickets_from: round 2 over round 1; start_tickets_from: a QA round over fdr_start; today's page draws any label over lead_review
        for first, second in (("fdr_qa_2", "fdr_qa_1"), ("fdr_qa_1", "fdr_start"), ("fdr_qa_2", "fdr_start"), ("fdr_qa_1", "lead_review"),
                              ("fdr_qa_2", "lead_review"), ("fdr_start", "lead_review"), ("fdr_question", "lead_review")):
            with self.subTest(first=first, second=second):
                self.assertLess(lanes.LABEL_ORDER.index(first), lanes.LABEL_ORDER.index(second))

    def test_stopped_is_blocked_with_no_lane_label_and_no_open_link(self):
        self.assertTrue(lanes.stopped((), "blocked", 0))
        self.assertTrue(lanes.stopped(("other",), "blocked", 0))
        self.assertFalse(lanes.stopped((), "blocked", 1))
        self.assertFalse(lanes.stopped(("fdr_qa_1",), "blocked", 0))
        self.assertFalse(lanes.stopped((), "in_progress", 0))


class WhatIsKeptTest(unittest.TestCase):
    def test_per_ticket_the_fields_the_lanes_need(self):
        kept = read([row(1, "in_progress", "a-orch", labels=("other",), goalId="goal-1", activeRun={"id": "run-1", "status": "running"},
                         title="Being built")])
        ticket = one(kept, 1)
        self.assertEqual((ticket.id, ticket.identifier, ticket.title, ticket.project_id, ticket.status), ("id-1", "ACM-1", "Being built", "p1", "in_progress"))
        self.assertEqual((ticket.assignee_id, ticket.holder), ("a-orch", "FW_Orchestrator"))
        self.assertEqual(ticket.labels, ("other",))
        self.assertEqual((ticket.blockers, ticket.blocker), (0, ""))
        self.assertEqual(ticket.goal, "goal-1")
        self.assertTrue(ticket.run_active)
        self.assertEqual(ticket.run_seen_at, NOW)
        self.assertEqual(ticket.lane, lanes.IN_PROGRESS)
        self.assertEqual(ticket.lane_since, NOW)
        self.assertEqual(kept.company, COMPANY)

    def test_nobody_no_goal_and_no_run_are_said_as_none(self):
        ticket = one(read([row(2, assignee=None)]), 2)
        self.assertEqual((ticket.assignee_id, ticket.holder, ticket.goal, ticket.run_active, ticket.run_seen_at), ("", "", "", False, None))

    def test_an_agent_not_among_those_read_is_held_by_its_id_with_no_name(self):
        ticket = one(read([row(3, assignee="a-unknown")]), 3)
        self.assertEqual((ticket.assignee_id, ticket.holder), ("a-unknown", ""))

    def test_an_open_blocker_is_a_blocked_by_link_and_named_only_in_a_ticket_names_shape(self):
        kept = read([row(4, "blocked", "a-orch", blockerAttention=attention(1, "active_dependency", "ACM-9")),
                     row(5, "blocked", "a-orch", blockerAttention=attention(1, "active_child", "ACM-8")),
                     row(6, "blocked", "a-orch", blockerAttention=attention(2, "active_dependency", "<b>ACM-7</b>")),
                     row(7, "blocked", "a-orch", blockerAttention=dict(NO_LINK, state="needs_attention", reason="attention_required")),
                     row(8, "blocked", "a-orch", blockerAttention="junk")])
        self.assertEqual((one(kept, 4).blockers, one(kept, 4).blocker, one(kept, 4).lane), (1, "ACM-9", lanes.BLOCKED))
        # an open child is no blocker: that ticket, blocked with no label and no link, is stopped, in its holder's lane
        self.assertEqual((one(kept, 5).blockers, one(kept, 5).blocker, one(kept, 5).lane), (0, "", lanes.IN_PROGRESS))
        self.assertEqual((one(kept, 6).blockers, one(kept, 6).blocker), (2, ""))
        self.assertEqual(one(kept, 7).blockers, 0)
        self.assertEqual(one(kept, 8).blockers, 0)

    def test_a_goal_id_that_cannot_be_used_is_no_goal(self):
        kept = read([row(9, goalId=" goal-1"), row(10, goalId=7), row(11, goalId="")])
        self.assertEqual([one(kept, n).goal for n in (9, 10, 11)], ["", "", ""])

    def test_a_ticket_with_two_lane_labels_names_them_all_in_the_order(self):
        ticket = one(read([row(1, "blocked", labels=("fdr_qa_1", "other", "fdr_blocked"))]), 1)
        self.assertEqual(ticket.lane, lanes.BLOCKED)
        self.assertEqual(ticket.lane_labels, ("fdr_blocked", "fdr_qa_1"))
        self.assertTrue(ticket.several_lane_labels)
        single = one(read([row(2, "blocked", labels=("fdr_qa_1", "other"))]), 2)
        self.assertEqual((single.lane_labels, single.several_lane_labels), (("fdr_qa_1",), False))

    def test_a_title_missing_is_the_identifier(self):
        self.assertEqual(one(read([row(12, title=None)]), 12).title, "ACM-12")


class WhichRowsAreKeptTest(unittest.TestCase):
    def test_every_open_ticket_of_this_board_and_company_in_the_tab_todays_view_gives_it(self):
        kept = read([row(1), row(2, projectId="pp"), row(3, projectId="p2"), row(4, projectId="px"), row(5, projectId=None),
                     row(6, identifier="OTH-6"), row(7, companyId="other-company"), row(8, projectId="p-unknown"), row(9, projectId=7)])
        tabs = {ticket.identifier: ticket.tab for ticket in kept.tickets}
        # tabs.tab_of, as today's view places a labelled ticket: the Planning tab, a named project's own, else the unknown tab
        self.assertEqual(tabs, {"ACM-1": "p-p1", "ACM-2": "planning", "ACM-3": "p-p2", "ACM-4": "p-px", "ACM-5": "unknown",
                                "ACM-8": "unknown", "ACM-9": "unknown"})
        self.assertFalse(hasattr(kept, "elsewhere"))
        self.assertEqual(kept.unreadable, 0)

    def test_a_row_whose_status_is_not_an_open_one_is_not_kept(self):
        kept = read([row(1, status="done"), row(2, status="cancelled"), row(3)])
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-3"])

    def test_a_malformed_row_is_dropped_and_counted(self):
        kept = read([row(1), row(2, identifier=None), row(3, status=None), row(4, status=["todo"]), "junk"],
                    dropped=(("id-�", "ACM-9"), ("id-10", "OTH-10"), ("", "")))
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-1"])
        # the identifier missing, the status not text, and two the reader left out (one of another prefix is not counted)
        self.assertEqual(kept.unreadable, 5)

    def test_a_ticket_twice_is_kept_once(self):
        self.assertEqual(len(read([row(1), row(1)]).tickets), 1)


class FullListTest(unittest.TestCase):
    def test_a_list_that_comes_back_as_long_as_its_limit_is_kept_as_full_with_how_many_came(self):
        rows = [row(n) for n in range(1, 6)]
        kept = read(rows, limit=5)
        self.assertTrue(kept.full)
        self.assertEqual(kept.came, 5)
        shorter = read(rows[:4], limit=5)
        self.assertFalse(shorter.full)
        self.assertEqual(shorter.came, 4)

    def test_rows_left_out_count_for_how_many_came(self):
        kept = read([row(1), row(2, identifier="OTH-2")], dropped=(("x", "ACM-3"),), limit=3)
        self.assertEqual((kept.came, kept.full), (3, True))


class TimeInLaneTest(unittest.TestCase):
    def test_first_seen_it_counts_at_least_from_its_updated_at(self):
        ticket = one(read([row(1, "in_progress", updatedAt="2027-01-15T05:00:00Z")], began=NOW), 1)
        self.assertEqual(ticket.lane_since, NOW)
        updated = lanes.parse_time("2027-01-15T05:00:00Z")
        self.assertEqual(ticket.waited_from, min(updated, NOW))
        self.assertTrue(ticket.at_least)

    def test_an_updated_at_after_the_sighting_or_none_counts_from_the_sighting(self):
        for value in ("2099-01-01T00:00:00Z", None, "not a time"):
            with self.subTest(value=value):
                ticket = one(read([row(1, updatedAt=value)]), 1)
                self.assertEqual(ticket.waited_from, NOW)
                self.assertTrue(ticket.at_least)

    def test_the_same_lane_keeps_its_first_sighting_and_a_new_lane_begins_again(self):
        first = read([row(1, "in_progress", "a-par", updatedAt="2027-01-15T05:00:00Z")], began=NOW)
        handed = read([row(1, "in_progress", "a-orch", updatedAt="2027-01-15T07:00:00Z")], previous=first, began=NOW + 60)
        self.assertEqual(one(handed, 1).lane_since, NOW)                      # a builder handed to a builder: the same lane
        self.assertEqual(one(handed, 1).waited_from, one(first, 1).waited_from)
        moved = read([row(1, "in_review", "a-ref", updatedAt="2027-01-15T08:00:00Z")], previous=handed, began=NOW + 120)
        self.assertEqual(one(moved, 1).lane, lanes.IN_REVIEW)
        self.assertEqual(one(moved, 1).lane_since, NOW + 120)
        self.assertEqual(one(moved, 1).waited_from, min(lanes.parse_time("2027-01-15T08:00:00Z"), NOW + 120))

    def test_a_ticket_that_left_the_list_and_came_back_is_a_new_sighting(self):
        first = read([row(1)], began=NOW)
        gone = read([row(2)], previous=first, began=NOW + 60)
        back = read([row(1), row(2)], previous=gone, began=NOW + 120)
        self.assertEqual(one(back, 1).lane_since, NOW + 120)

    def test_a_ticket_waiting_under_a_label_shows_the_wait_todays_page_shows(self):
        waiting = {"id-1": (lanes.QA, NOW - 7200, False), "id-2": (lanes.QA, NOW - 3600, True)}
        kept = read([row(1, "blocked", labels=("fdr_qa_1",)), row(2, "in_review", labels=("fdr_qa_2",))], waiting=waiting)
        self.assertEqual((one(kept, 1).waited_from, one(kept, 1).at_least), (NOW - 7200, False))
        # its lane is not the one today's page has it waiting in: the lane's own sighting
        self.assertEqual((one(kept, 2).waited_from, one(kept, 2).at_least), (min(lanes.parse_time("2027-01-15T06:00:00Z"), NOW), True))


class RunsTest(unittest.TestCase):
    def test_a_run_seen_is_kept_as_the_latest_read_that_saw_one(self):
        first = read([row(1, activeRun={"id": "r"})], began=NOW)
        later = read([row(1)], previous=first, began=NOW + 600)
        self.assertFalse(one(later, 1).run_active)
        self.assertEqual(one(later, 1).run_seen_at, NOW)
        again = read([row(1, activeRun={})], previous=later, began=NOW + 900)
        self.assertTrue(one(again, 1).run_active)
        self.assertEqual(one(again, 1).run_seen_at, NOW + 900)

    def test_only_null_is_no_run(self):
        self.assertTrue(one(read([row(1, activeRun="anything")]), 1).run_active)
        self.assertFalse(one(read([row(1, activeRun=None)]), 1).run_active)
        self.assertFalse(one(read([{k: v for k, v in row(1).items() if k != "activeRun"}]), 1).run_active)


class GoalsTest(unittest.TestCase):
    def test_a_goal_is_its_id_and_title_and_one_of_another_company_or_with_no_usable_id_is_not_kept(self):
        rows = [{"id": "goal-1", "companyId": COMPANY, "title": " exec-first ", "level": "team"},
                {"id": "goal-2", "companyId": "other", "title": "theirs"},
                {"id": " bad", "companyId": COMPANY, "title": "x"},
                {"id": "goal-3", "title": None},
                {"id": "goal-1", "companyId": COMPANY, "title": "twice"},
                "junk"]
        self.assertEqual(lanes.goals_from(rows, COMPANY), (("goal-1", "exec-first"), ("goal-3", "goal-3")))

    def test_none_is_no_goal(self):
        self.assertEqual(lanes.goals_from([], COMPANY), ())


class KeptTest(unittest.TestCase):
    def test_it_is_kept_as_json_and_read_back_the_same(self):
        kept = read([row(1, activeRun={}), row(2, "blocked", blockerAttention=attention(1, "active_dependency", "ACM-1"))],
                    goals=(("goal-1", "exec"),), goals_problem="")
        self.assertEqual(lanes.Kept.from_json(kept.to_json()), kept)

    def test_a_body_kept_before_a_field_with_a_default_was_added_is_read_with_that_default(self):
        kept = read([row(1)], goals=(("goal-1", "exec"),))
        data = json.loads(kept.to_json())
        del data["unplaced"]
        data["tickets"][0].pop("tab")
        found = lanes.Kept.from_json(json.dumps(data))
        self.assertEqual(found.tickets[0].lane_since, kept.tickets[0].lane_since)
        self.assertEqual((found.unplaced, found.tickets[0].tab), ((), ""))

    def test_a_body_it_cannot_read_is_nothing_kept(self):
        kept = json.loads(read([row(1)]).to_json())
        extra = dict(kept, more=1)
        no_tickets = {key: value for key, value in kept.items() if key != "tickets"}
        for body in (None, "", "[", "[]", '{"company": "acme"}', json.dumps({"x": "\ud800"}), json.dumps(extra), json.dumps(no_tickets)):
            with self.subTest(body=body):
                self.assertIsNone(lanes.Kept.from_json(body))

    def test_the_version_part_moves_with_a_lane_and_not_with_a_run_seen_again(self):
        first = read([row(1, activeRun={})], began=NOW)
        again = read([row(1, activeRun={})], previous=first, began=NOW + 60)
        self.assertEqual(lanes.version_part(first), lanes.version_part(again))
        moved = read([row(1, "in_review", "a-ref", activeRun={})], previous=again, began=NOW + 120)
        self.assertNotEqual(lanes.version_part(again), lanes.version_part(moved))
        goal = read([row(1, activeRun={})], previous=first, began=NOW + 60, goals=(("goal-1", "exec"),))
        self.assertNotEqual(lanes.version_part(first), lanes.version_part(goal))


if __name__ == "__main__":
    unittest.main()
