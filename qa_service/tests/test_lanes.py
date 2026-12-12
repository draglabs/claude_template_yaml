"""W-J4: what the service keeps of a project's open tickets for the lanes (qa/lanes.py), decided from the company's one list of open
tickets and its goals. Pure: no request, no file, no clock. Every value is made up."""
import json
import unittest

import helpers  # noqa: F401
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
        # an open child is no blocker; its lane is its status (W-J22)
        self.assertEqual((one(kept, 5).blockers, one(kept, 5).blocker, one(kept, 5).lane), (0, "", lanes.BLOCKED))
        self.assertEqual((one(kept, 6).blockers, one(kept, 6).blocker), (2, ""))
        self.assertEqual(one(kept, 7).blockers, 0)
        self.assertEqual(one(kept, 8).blockers, 0)

    def test_a_goal_id_that_cannot_be_used_is_no_goal(self):
        kept = read([row(9, goalId=" goal-1"), row(10, goalId=7), row(11, goalId="")])
        self.assertEqual([one(kept, n).goal for n in (9, 10, 11)], ["", "", ""])

    def test_a_title_missing_is_the_identifier(self):
        self.assertEqual(one(read([row(12, title=None)]), 12).title, "ACM-12")


class WhichRowsAreKeptTest(unittest.TestCase):
    def test_every_open_ticket_of_this_board_and_company_in_the_tab_todays_view_gives_it(self):
        kept = read([row(1), row(2, projectId="pp"), row(3, projectId="p2"), row(4, projectId="px"), row(5, projectId=None),
                     row(6, identifier="OTH-6"), row(7, companyId="other-company"), row(8, projectId="p-unknown"), row(9, projectId=7),
                     row(10, identifier="ACMX-10")])                 # a prefix that only begins like this one is another board's
        tabs = {ticket.identifier: ticket.tab for ticket in kept.tickets}
        # tabs.tab_of, as today's view places a labelled ticket: the Planning tab, a named project's own, else the unknown tab
        self.assertEqual(tabs, {"ACM-1": "p-p1", "ACM-2": "planning", "ACM-3": "p-p2", "ACM-4": "p-px", "ACM-5": "unknown",
                                "ACM-8": "unknown", "ACM-9": "unknown"})
        self.assertEqual(kept.unreadable, 0)

    def test_a_row_whose_status_is_not_an_open_one_is_not_kept(self):
        kept = read([row(1, status="done"), row(2, status="cancelled"), row(3)])
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-3"])

    def test_a_malformed_row_is_dropped_and_counted(self):
        kept = read([row(1), row(2, identifier=None), row(3, status=None), row(4, status=["todo"]), "junk"],
                    dropped=(("id-�", "ACM-9"), ("id-10", "OTH-10"), ("", "")))
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-1"])
        # the identifier missing, the status not text twice, a row that is no object, and two the reader left out (one of another
        # prefix is not counted)
        self.assertEqual(kept.unreadable, 6)

    def test_every_row_the_reader_left_out_counts_and_how_many_came_is_how_many_were_sent(self):
        # five sent: two kept, one with no identifier, and two the reader left out that name nothing (a bad id with no identifier, a bare row)
        kept = read([row(1), row(2), row(3, identifier=None)], dropped=(("", ""), ("", "")))
        self.assertEqual((len(kept.tickets), kept.came, kept.unreadable), (2, 5, 3))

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

    def test_a_ticket_a_full_list_did_not_hold_has_not_left_and_its_stay_goes_on_when_it_is_back(self):
        first = read([row(1, updatedAt="2027-01-15T05:00:00Z", activeRun={}), row(2), row(3)], began=NOW)
        cut = read([row(2), row(3)], previous=first, began=NOW + 60, limit=2)                 # full: ACM-1 fell off the cut
        self.assertIsNone(one(cut, 1))                                                        # not drawn: the board may have closed it
        self.assertEqual([ticket.identifier for ticket in cut.absent], ["ACM-1"])
        still = read([row(3), row(2)], previous=cut, began=NOW + 120, limit=2)
        self.assertEqual([ticket.identifier for ticket in still.absent], ["ACM-1"])
        back = read([row(1, updatedAt="2027-01-15T09:00:00Z"), row(2), row(3)], previous=lanes.Kept.from_json(still.to_json()), began=NOW + 180)
        self.assertEqual((one(back, 1).lane_since, one(back, 1).waited_from, one(back, 1).run_seen_at),
                         (NOW, one(first, 1).waited_from, NOW))
        self.assertEqual(back.absent, ())

    def test_a_ticket_a_list_that_was_not_full_did_not_hold_has_left(self):
        first = read([row(1), row(2)], began=NOW)
        cut = read([row(2)], previous=first, began=NOW + 60, limit=1)
        gone = read([], previous=cut, began=NOW + 120)
        self.assertEqual((cut.absent[0].identifier, gone.absent), ("ACM-1", ()))
        self.assertEqual(one(read([row(1)], previous=gone, began=NOW + 180), 1).lane_since, NOW + 180)

    def test_what_is_remembered_of_a_full_list_is_no_more_than_a_list(self):
        first = read([row(n) for n in range(1, 7)], began=NOW)
        cut = read([row(7), row(8)], previous=first, began=NOW + 60, limit=2)
        self.assertEqual([ticket.identifier for ticket in cut.absent], ["ACM-1", "ACM-2"])
        again = read([row(9), row(10)], previous=cut, began=NOW + 120, limit=2)
        self.assertEqual([ticket.identifier for ticket in again.absent], ["ACM-7", "ACM-8"])          # the latest seen first
        # what is remembered is not drawn, so it does not move the version
        self.assertEqual(lanes.version_part(cut), lanes.version_part(lanes.Kept(COMPANY, cut.tickets, cut.came, cut.full, projects=cut.projects)))


class BoundedTest(unittest.TestCase):
    """What the board sends is kept as data and never trusted for its size."""

    def test_no_more_rows_than_were_asked_for_are_read(self):
        kept = read([row(n) for n in range(1, 9)] + ["junk", row(10, identifier=None)], limit=5)
        self.assertEqual(([ticket.identifier for ticket in kept.tickets], kept.came, kept.full, kept.unreadable),
                         (["ACM-%d" % n for n in range(1, 6)], 10, True, 0))
        self.assertEqual(lanes.unknown_projects([row(1), row(2, projectId="p9")], COMPANY, PREFIX, NAMES, 1), set())
        self.assertEqual(lanes.unknown_projects([row(1), row(2, projectId="p9")], COMPANY, PREFIX, NAMES, 2), {"p9"})
        # a row of another board or company asks nothing of this one's
        self.assertEqual(lanes.unknown_projects([row(1, identifier="OTH-1", projectId="p9"), row(2, companyId="other", projectId="p8")],
                                                COMPANY, PREFIX, NAMES), set())

    def test_a_title_and_a_name_are_cut_and_marked(self):
        long = "<b>" + "T" * 1_000_000
        kept = lanes.read([row(1, title=long, assigneeAgentId="a-long")], (), company=COMPANY, prefix=PREFIX, planning_project_id="pp",
                          agents={"a-long": "N" * 5000}, previous=None, began=NOW, waiting={}, goals=(), goals_problem="",
                          projects={"p1": "P" * 5000})
        ticket = one(kept, 1)
        self.assertEqual(ticket.title, long[:lanes.TITLE_MAX] + "…")           # as data: nothing of it is made markup here
        self.assertEqual(ticket.holder, "N" * lanes.TITLE_MAX + "…")
        self.assertEqual(kept.projects, (("p1", "P" * lanes.TITLE_MAX + "…"),))
        self.assertEqual(one(read([row(2, title="T" * lanes.TITLE_MAX)]), 2).title, "T" * lanes.TITLE_MAX)
        self.assertEqual(lanes.goals_from([{"id": "g", "title": "G" * 5000}], COMPANY), (("g", "G" * lanes.TITLE_MAX + "…"),))

    def test_an_id_too_long_is_not_used(self):
        long = "x" * (lanes.ID_MAX + 1)
        kept = read([row(1, id=long), row(2, identifier="ACM-" + long), row(3, projectId=long, assigneeAgentId=long, goalId=long),
                     row(4, id="x" * lanes.ID_MAX)])
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-3", "ACM-4"])
        self.assertEqual(kept.unreadable, 2)
        self.assertEqual((one(kept, 3).project_id, one(kept, 3).assignee_id, one(kept, 3).goal, one(kept, 3).tab), ("", "", "", "unknown"))
        self.assertEqual(lanes.unknown_projects([row(3, projectId=long)], COMPANY, PREFIX, NAMES), set())
        self.assertEqual(lanes.goals_from([{"id": long, "title": "x"}], COMPANY), ())

    def test_a_ticket_keeps_its_lane_labels_and_a_few_others(self):
        names = ["z%03d" % n for n in range(100)] + ["fdr_qa_1", "lead_review", "L" * 500, " "]
        ticket = one(read([row(1, labels=names)]), 1)
        self.assertEqual([one for one in ticket.labels if one in lanes.TAGS], ["fdr_qa_1", "lead_review"])
        self.assertEqual(len(ticket.labels), lanes.LABELS_MAX + 2)
        self.assertIn("L" * lanes.LABEL_MAX + "…", ticket.labels)
        self.assertNotIn("", ticket.labels)
        self.assertEqual(ticket.labels, tuple(sorted(ticket.labels)))

    def test_goals_are_kept_up_to_their_most(self):
        rows = [{"id": "g%d" % n, "title": "t"} for n in range(lanes.GOALS_MAX + 50)]
        self.assertEqual(len(lanes.goals_from(rows, COMPANY)), lanes.GOALS_MAX)

    def test_only_the_names_of_projects_a_kept_ticket_is_in_are_kept(self):
        names = dict(NAMES, **{"p%d" % n: "Other %d" % n for n in range(100, 5000)})
        kept = lanes.read([row(1), row(2, projectId="pp"), row(3, identifier="OTH-3", projectId="p2")], (), company=COMPANY, prefix=PREFIX,
                          planning_project_id="pp", agents=AGENTS, previous=None, began=NOW, waiting={}, goals=(), goals_problem="",
                          projects=names)
        self.assertEqual(kept.projects, (("p1", "App"), ("pp", "Planning")))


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

    def test_a_ticket_seen_in_another_lane_and_back_is_a_new_stay(self):
        first = read([row(1, "in_progress", "a-par")], began=NOW)
        away = read([row(1, "in_review", "a-ref")], previous=first, began=NOW + 60)
        back = read([row(1, "in_progress", "a-par", updatedAt="2027-01-15T07:30:00Z")], previous=away, began=NOW + 120)
        self.assertEqual((one(back, 1).lane_since, one(back, 1).waited_from),
                         (NOW + 120, min(lanes.parse_time("2027-01-15T07:30:00Z"), NOW + 120)))

    def test_a_sighting_later_than_the_read_is_that_reads_start(self):
        # the clock was set back an hour between two reads: the wait shown is never less than nothing
        first = read([row(1, updatedAt=None, activeRun={})], began=NOW)
        later = read([row(1, updatedAt=None)], previous=first, began=NOW - 3600)
        ticket = one(later, 1)
        self.assertEqual((ticket.lane_since, ticket.waited_from, ticket.run_seen_at), (NOW - 3600, NOW - 3600, NOW - 3600))
        self.assertEqual(one(read([row(1, updatedAt=None)], previous=later, began=NOW), 1).lane_since, NOW - 3600)

    def test_a_ticket_that_left_the_list_and_came_back_is_a_new_sighting(self):
        first = read([row(1)], began=NOW)
        gone = read([row(2)], previous=first, began=NOW + 60)
        back = read([row(1), row(2)], previous=gone, began=NOW + 120)
        self.assertEqual(one(back, 1).lane_since, NOW + 120)

    def test_a_ticket_waiting_under_a_label_shows_the_wait_todays_page_shows(self):
        waiting = {"id-1": (lanes.IN_REVIEW, NOW - 7200, False), "id-2": (lanes.IN_REVIEW, NOW - 3600, True)}
        kept = read([row(1, "in_review", labels=("fdr_qa_1",)), row(2, "blocked", labels=("fdr_qa_2",))], waiting=waiting)
        self.assertEqual((one(kept, 1).waited_from, one(kept, 1).at_least), (NOW - 7200, False))
        # its lane is not the one today's page has it waiting in: the lane's own sighting
        self.assertEqual((one(kept, 2).waited_from, one(kept, 2).at_least), (min(lanes.parse_time("2027-01-15T06:00:00Z"), NOW), True))
        # today's page has no time for it (a planning ticket with no blocked time): the lane's own sighting
        unknown = one(read([row(3, "blocked", labels=("fdr_question",))], waiting={"id-3": (lanes.BLOCKED, None, False)}), 3)
        self.assertEqual((unknown.waited_from, unknown.at_least), (min(lanes.parse_time("2027-01-15T06:00:00Z"), NOW), True))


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


class KeptTest(unittest.TestCase):
    def test_it_is_kept_as_json_and_read_back_the_same(self):
        kept = read([row(1, activeRun={}), row(2, "blocked", blockerAttention=attention(1, "active_dependency", "ACM-1"))],
                    goals=(("goal-1", "exec"),), goals_problem="")
        self.assertEqual(lanes.Kept.from_json(kept.to_json()), kept)

    def test_a_body_kept_before_a_field_with_a_default_was_added_is_read_with_that_default(self):
        kept = read([row(1)], goals=(("goal-1", "exec"),))
        data = json.loads(kept.to_json())
        del data["unplaced"], data["absent"]
        data["tickets"][0].pop("tab")
        found = lanes.Kept.from_json(json.dumps(data))
        self.assertEqual(found.tickets[0].lane_since, kept.tickets[0].lane_since)
        self.assertEqual((found.unplaced, found.absent, found.tickets[0].tab), ((), (), ""))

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
        renamed = read([row(1, activeRun={}, title="Another title")], previous=first, began=NOW + 60)
        self.assertNotEqual(lanes.version_part(first), lanes.version_part(renamed))


class UnknownStatusTest(unittest.TestCase):
    """W-J5 fix-1: a status the board has not is a row that could not be read, and is said; a closed one has only left."""
    def test_a_status_the_board_has_not_is_counted_and_a_closed_one_is_not(self):
        # W-J22: a status not known is counted by status and said, in no lane; never a row that could not be read
        kept = read([row(1), row(2, status="weird"), row(3, status="done"), row(4, status="cancelled")])
        self.assertEqual([ticket.identifier for ticket in kept.tickets], ["ACM-1"])
        self.assertEqual((kept.unreadable, kept.strange), (0, (("weird", 1),)))


if __name__ == "__main__":
    unittest.main()
