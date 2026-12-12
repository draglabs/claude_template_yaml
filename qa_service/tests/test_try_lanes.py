"""W-J3: the try harness for the board rebuild. The stand-in board answers the company's list of open tickets and its goals, as the live
board does; the layer `w_j3` puts on both boards the tickets the lanes need (no label, every holder and open status, blocked-by links to
an open and to a closed ticket, runs, goals, a closed planning ticket and the links around it); the control sets a ticket's holder,
status, blockers, goal and run, the board's goals and a list that comes back full; `"round": "none"` takes the labels off; and the TLS
front can hold a request (a press's POST) past the press's own 30 s.

Most of these read the stand-in board in this process, through the same transport the real board reader uses (no process, no network).
Two classes start real try runs on loopback ports and stop them, as test_try_harness.py does."""
import http.client
import http.server
import json
import re
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import types
import unittest

from test_try_harness import Run, TRY, free_port

sys.path.insert(0, TRY)

import trydata  # noqa: E402
from tryboard import StandInTransport, TryBoard  # noqa: E402
import helpers

OPEN = "todo,in_progress,blocked,backlog,in_review"
# Read on the live board: the keys a list row carries in blockerAttention, those of a blocked-by entry on the single read, and a goal's.
# Where a test below holds the stand-in to something no live board showed, it says "the stand-in's own" (the README lists them all).
ATTENTION_KEYS = {"attentionBlockerCount", "blockingTreeLive", "coveredBlockerCount", "directBlockerIssueId", "pendingFinalizeBlockerIssueIds",
                  "reason", "sampleBlockerIdentifier", "sampleStalledBlockerIdentifier", "stalledBlockerCount", "state", "terminalBlocker",
                  "terminalBlockerIssueId", "unresolvedBlockerCount"}
LINK_KEYS = {"id", "identifier", "title", "status", "displayStatus", "priority", "assigneeAgentId", "assigneeUserId", "scheduledRetry",
             "activeRecoveryAction"}
GOAL_KEYS = {"id", "companyId", "title", "description", "level", "status", "parentId", "ownerAgentId", "createdAt", "updatedAt"}
NOW = 1_800_000_000.0


def world(*layers):
    """Both stand-in boards, as a try run builds them, filled with the standard data and `layers`."""
    from qa.fakes.services import FakeServices
    fake = FakeServices(lambda: NOW)
    boards = {}
    for name, spec in trydata.PROJECTS.items():
        board = boards[name] = TryBoard(spec["company"], spec["prefix"])
        board.label_ids = dict(trydata.LABELS)
        board.project_names = dict(spec["tabs"])
        board.agent_rows = [dict(one) for one in trydata.AGENTS]
    made = trydata.World(boards, {name: fake.githost(name) for name in boards}, {name: fake.appsite(name) for name in boards}, NOW)
    trydata.fill(made, layers)
    return made


def get(board, name, path):
    """The board's answer to GET /api/<path>, as the real reader would get it: (status, JSON)."""
    reply = StandInTransport(board, trydata.PROJECTS[name]["company"]).get(trydata.BOARD_URL + "/api/" + path, {}, 5)
    return reply.status, (json.loads(reply.text) if reply.text else None)


def open_rows(board, name="north", limit=500, statuses=OPEN):
    status, rows = get(board, name, "companies/%s/issues?status=%s&limit=%d" % (trydata.PROJECTS[name]["company"], statuses, limit))
    assert status == 200, rows
    return {row["identifier"]: row for row in rows}


def label_lists(board):
    return {label: sorted(row["identifier"] for row in board.issues_with_label(label).value) for label in sorted(board.label_ids.values())}


def names(board):
    return {one["id"]: one["name"] for one in board.agent_rows}


class OpenListTest(unittest.TestCase):
    def setUp(self):
        self.world = world("w_j3")
        self.north = self.world.boards["north"]

    def test_the_open_list_holds_every_open_ticket_labelled_or_not_and_no_closed_one(self):
        rows = open_rows(self.north)
        self.assertIn("NTH-1", rows)                     # a waiting ticket, labelled
        self.assertIn("NTH-20", rows)                    # a planning question
        self.assertIn("NTH-401", rows)                   # no label
        self.assertNotIn("NTH-101", rows)                # closed
        self.assertNotIn("NTH-411", rows)                # a closed blocker
        self.assertTrue(all(row["status"] in OPEN.split(",") for row in rows.values()))

    def test_the_statuses_are_a_set_in_any_order_and_however_the_comma_is_written(self):
        mixed = open_rows(self.north, statuses="in_review%2Cbacklog,blocked,in_progress,todo")
        self.assertEqual(sorted(mixed), sorted(open_rows(self.north)))
        only = open_rows(self.north, statuses="backlog")
        self.assertEqual({row["status"] for row in only.values()}, {"backlog"})

    def test_the_list_is_cut_at_the_limit(self):
        self.assertEqual(len(open_rows(self.north, limit=3)), 3)

    def test_every_row_carries_the_live_boards_fields(self):
        for identifier, row in open_rows(self.north).items():
            for key in ("id", "identifier", "title", "status", "assigneeAgentId", "goalId", "labels", "labelIds", "projectId",
                        "blockerAttention", "activeRun", "description", "descriptionTruncated", "updatedAt"):
                self.assertIn(key, row, "%s has no %s" % (identifier, key))
            self.assertEqual(set(row["blockerAttention"]), ATTENTION_KEYS, identifier)

    def test_every_row_carries_the_run_keys_seen_on_a_live_row(self):
        # W-J5: keys seen on a live row, their meaning not read on a live ticket; the stand-in's values are made up (README).
        rows = open_rows(self.north)
        for identifier, row in rows.items():
            for key in ("startedAt", "lastActivityAt", "executionRunId", "checkoutRunId"):
                self.assertIn(key, row, "%s has no %s" % (identifier, key))
        self.assertIsNone(rows["NTH-401"]["startedAt"])                 # no run of it ever
        self.assertIsNotNone(rows["NTH-402"]["startedAt"])              # one running
        self.assertIsNotNone(rows["NTH-403"]["startedAt"])              # one ended
        self.assertEqual(rows["NTH-402"]["executionRunId"], rows["NTH-402"]["activeRun"]["id"])
        self.assertIsNone(rows["NTH-403"]["executionRunId"])
        self.assertEqual(rows["NTH-401"]["lastActivityAt"], rows["NTH-401"]["updatedAt"])

    def test_a_label_row_has_exactly_the_open_rows_keys(self):
        rows = open_rows(self.north)
        for label_id in self.north.label_ids.values():
            for row in self.north.issues_with_label(label_id).value:
                self.assertEqual(set(row), set(rows[row["identifier"]]), row["identifier"])
                self.assertEqual(set(row["blockerAttention"]), ATTENTION_KEYS)

    def test_the_single_read_carries_blocked_by_on_every_ticket_and_no_active_run(self):
        for tid in ("id-NTH-1", "id-NTH-401", "id-NTH-402"):
            ticket = get(self.north, "north", "issues/" + tid)[1]
            self.assertIsInstance(ticket["blockedBy"], list)
            self.assertNotIn("activeRun", ticket)

    def test_a_labelled_tickets_row_reads_as_its_row_in_the_labels_list(self):
        rows = open_rows(self.north)
        for label_id in self.north.label_ids.values():
            for row in self.north.issues_with_label(label_id).value:
                mine = rows[row["identifier"]]
                for key in ("id", "title", "status", "updatedAt", "labels", "labelIds", "projectId", "assigneeAgentId"):
                    self.assertEqual(mine.get(key), row.get(key), "%s %s" % (row["identifier"], key))

    def test_a_comment_moves_a_tickets_time_in_the_open_list_as_in_its_labels_list(self):
        before = open_rows(self.north)["NTH-1"]["updatedAt"]
        self.north.comments_by_issue["id-NTH-1"].append({"id": "c-late", "body": "one more", "createdAt": trydata.at(NOW)})
        labelled = [row for row in self.north.issues_with_label(trydata.LABELS["fdr_qa_1"]).value if row["identifier"] == "NTH-1"][0]
        moved = open_rows(self.north)["NTH-1"]["updatedAt"]
        self.assertNotEqual(moved, before)
        self.assertEqual(moved, labelled["updatedAt"])

    def test_a_long_description_is_cut_in_the_list_and_whole_on_the_ticket(self):
        row = open_rows(self.north)["NTH-405"]
        self.assertTrue(row["descriptionTruncated"])
        self.assertEqual(len(row["description"]), 1200)
        whole = get(self.north, "north", "issues/id-NTH-405")[1]["description"]
        self.assertTrue(whole.startswith(row["description"]) and len(whole) > len(row["description"]))
        self.assertFalse(open_rows(self.north)["NTH-401"]["descriptionTruncated"])

    def test_a_failing_slow_or_counted_open_list_and_goals_go_as_every_other_read(self):
        self.north.problems = {"open_tickets": "the list failed", "goals": "the goals failed"}
        company = trydata.PROJECTS["north"]["company"]
        self.assertEqual(get(self.north, "north", "companies/%s/issues?status=%s&limit=5" % (company, OPEN))[0], 500)
        self.assertEqual(get(self.north, "north", "companies/%s/goals" % company)[0], 500)
        self.assertGreaterEqual(self.north.counts().get("open_tickets", 0), 1)
        self.assertGreaterEqual(self.north.counts().get("goals", 0), 1)

    def test_the_other_status_reads_are_as_before(self):
        company = trydata.PROJECTS["north"]["company"]
        status, rows = get(self.north, "north", "companies/%s/issues?status=done&limit=200" % company)
        self.assertEqual(status, 200)
        self.assertTrue(all(row["status"] == "done" for row in rows))


class OwnFieldsTest(unittest.TestCase):
    def test_a_tickets_own_blocked_by_and_blocker_attention_are_kept_when_it_has_no_link_here(self):
        north = world().boards["north"]
        own = dict(trydata.NO_ATTENTION, unresolvedBlockerCount=1, sampleBlockerIdentifier="NTH-2", directBlockerIssueId="id-NTH-2")
        trydata.put_ticket(north, NOW, "NTH-1", fields={"blockedBy": [{"id": "id-NTH-2", "identifier": "NTH-2", "status": "blocked"}],
                                                        "blockerAttention": own})
        self.assertEqual(get(north, "north", "issues/id-NTH-1")[1]["blockedBy"][0]["identifier"], "NTH-2")
        self.assertEqual(open_rows(north)["NTH-1"]["blockerAttention"], own)


class LayerDataTest(unittest.TestCase):
    def setUp(self):
        self.world = world("w_j3")

    def test_both_projects_carry_the_unlabelled_tickets_of_every_holder_and_open_status(self):
        for name in ("north", "south"):
            board = self.world.boards[name]
            agents = names(board)
            rows = list(open_rows(board, name).values())
            held = {agents.get(row["assigneeAgentId"]) if row["assigneeAgentId"] else None for row in rows}
            self.assertLessEqual({"FW_Parallel_Developer", "FW_Orchestrator", "FW_Refactor_Developer", "FW_Paperclip_Lead",
                                  "FW_Strategist", None}, held, name)
            self.assertEqual({row["status"] for row in rows}, set(OPEN.split(",")), name)
            # W-J22: one assignee each, an agent or a person, never both
            self.assertEqual([row["identifier"] for row in rows if row.get("assigneeAgentId") and row.get("assigneeUserId")], [], name)

    def test_nobody_holds_a_ticket_as_null(self):
        row = open_rows(self.world.boards["north"])["NTH-404"]
        self.assertIsNone(row["assigneeAgentId"])

    def test_blocked_with_no_link_with_an_open_link_and_with_a_closed_link(self):
        rows = open_rows(self.world.boards["north"])
        stopped, waits, freed = rows["NTH-408"], rows["NTH-409"], rows["NTH-410"]
        for row in (stopped, waits, freed):
            self.assertEqual((row["status"], row["labels"]), ("blocked", []))
        self.assertEqual(stopped["blockerAttention"], trydata.NO_ATTENTION)
        attention = waits["blockerAttention"]
        self.assertEqual((attention["unresolvedBlockerCount"], attention["reason"]), (1, "active_dependency"))
        self.assertEqual(set(attention["terminalBlocker"]), {"id", "identifier", "title"})
        # The stand-in's own: which ticket the sample, the direct and the terminal blocker name (here the first open link).
        self.assertEqual((attention["sampleBlockerIdentifier"], attention["directBlockerIssueId"], attention["terminalBlocker"]["id"]),
                         ("NTH-401", "id-NTH-401", "id-NTH-401"))
        self.assertEqual(freed["blockerAttention"]["unresolvedBlockerCount"], 0)

    def test_the_single_read_carries_the_whole_blocked_by_and_blocks_lists(self):
        north = self.world.boards["north"]
        blocked = get(north, "north", "issues/id-NTH-410")[1]
        self.assertEqual([(one["identifier"], one["status"]) for one in blocked["blockedBy"]], [("NTH-411", "done")])
        self.assertEqual(set(blocked["blockedBy"][0]), LINK_KEYS)
        blocker = get(north, "north", "issues/id-NTH-401")[1]
        self.assertIn("NTH-409", [one["identifier"] for one in blocker["blocks"]])
        self.assertEqual(get(north, "north", "issues/id-NTH-408")[1]["blockedBy"], [])

    def test_a_ticket_waiting_on_a_child_counts_it_and_the_child_is_not_a_blocked_by_link(self):
        north = self.world.boards["north"]
        attention = open_rows(north)["NTH-416"]["blockerAttention"]
        self.assertEqual((attention["state"], attention["reason"], attention["unresolvedBlockerCount"], attention["sampleBlockerIdentifier"]),
                         ("covered", "active_child", 1, "NTH-417"))
        self.assertEqual(get(north, "north", "issues/id-NTH-416")[1]["blockedBy"], [])
        trydata.put_ticket(north, NOW, "NTH-417", "closed")
        self.assertEqual(open_rows(north)["NTH-416"]["blockerAttention"]["unresolvedBlockerCount"], 0)

    def test_a_labelled_blocked_ticket_carries_the_needs_attention_form_with_no_link(self):
        north = self.world.boards["north"]
        row = [one for one in north.issues_with_label(north.label_ids["fdr_qa_1"]).value if one["identifier"] == "NTH-2"][0]
        attention = row["blockerAttention"]
        self.assertEqual((attention["state"], attention["reason"], attention["unresolvedBlockerCount"]),
                         ("needs_attention", "attention_required", 0))
        self.assertTrue(attention["terminalBlockerIssueId"])
        self.assertEqual(open_rows(north)["NTH-2"]["blockerAttention"], attention)

    def test_closing_a_blocker_frees_the_ticket_it_blocked(self):
        north = self.world.boards["north"]
        trydata.put_ticket(north, NOW, "NTH-401", "closed")
        self.assertEqual(open_rows(north)["NTH-409"]["blockerAttention"]["unresolvedBlockerCount"], 0)
        self.assertEqual(get(north, "north", "issues/id-NTH-409")[1]["blockedBy"][0]["status"], "done")

    def test_a_ticket_closed_now_is_the_newest_closed_as_a_board_stamps_it(self):
        # W-J19: closing an open ticket stamps completedAt (and updatedAt) with the run's clock, so it heads the Archive and Complete;
        # a ticket already closed keeps its time, and a time given with the close stands.
        north = self.world.boards["north"]
        closed = trydata.put_ticket(north, NOW + 60, "NTH-401", "closed")
        self.assertEqual((closed["completedAt"], closed["updatedAt"]), (trydata.at(NOW + 60), trydata.at(NOW + 60)))
        again = trydata.put_ticket(north, NOW + 120, "NTH-401", "closed")
        self.assertEqual(again["completedAt"], trydata.at(NOW + 60))
        given = trydata.put_ticket(north, NOW + 180, "NTH-402", "closed", {"completedAt": "2026-12-01T10:00:00Z"})
        self.assertEqual(given["completedAt"], "2026-12-01T10:00:00Z")

    def test_a_cancelled_blocker_frees_it_too(self):
        # The stand-in's own: which statuses end a blocker (done and cancelled, as the Start press takes them).
        north = self.world.boards["north"]
        trydata.put_ticket(north, NOW, "NTH-402", fields={"status": "cancelled"})
        self.assertEqual(open_rows(north)["NTH-415"]["blockerAttention"]["unresolvedBlockerCount"], 0)

    def test_a_ticket_with_a_run_one_without_and_one_in_progress_six_hours_with_no_run(self):
        north = self.world.boards["north"]
        rows = open_rows(north)
        running = rows["NTH-402"]["activeRun"]
        self.assertEqual((running["issueId"], running["status"]), ("id-NTH-402", "running"))
        self.assertIsNone(rows["NTH-401"]["activeRun"])
        self.assertFalse([one for one in north.run_rows if one["issueId"] == "id-NTH-401"])
        slow = rows["NTH-403"]
        self.assertEqual((slow["status"], slow["activeRun"]), ("in_progress", None))
        finished = [one for one in north.run_rows if one["issueId"] == "id-NTH-403"]
        self.assertTrue(finished and all(one["status"] == "succeeded" for one in finished))
        from qa.times import parse_time
        self.assertGreater(NOW - max(parse_time(one["finishedAt"]) for one in finished), 6 * 3600)
        self.assertGreater(NOW - parse_time(slow["updatedAt"]), 6 * 3600)

    def test_the_runs_read_answers_the_layers_runs(self):
        north = self.world.boards["north"]
        status, runs = get(north, "north", "companies/%s/heartbeat-runs?limit=50" % trydata.PROJECTS["north"]["company"])
        self.assertEqual(status, 200)
        self.assertIn("id-NTH-402", [one["issueId"] for one in runs])

    def test_two_goals_and_tickets_with_and_without_one(self):
        for name in ("north", "south"):
            board = self.world.boards[name]
            status, goals = get(board, name, "companies/%s/goals" % trydata.PROJECTS[name]["company"])
            self.assertEqual(status, 200)
            self.assertEqual(len(goals), 2)
            self.assertTrue(all(set(one) == GOAL_KEYS for one in goals))
            self.assertTrue(all(one["companyId"] == trydata.PROJECTS[name]["company"] for one in goals))
            rows = open_rows(board, name)
            used = {row["goalId"] for row in rows.values()}
            self.assertIn(None, used)
            self.assertLessEqual({one["id"] for one in goals}, used)

    def test_the_planning_links_a_closed_planning_ticket_a_cut_from_line_another_board_and_no_ticket(self):
        north = self.world.boards["north"]
        planned = north.issues["id-NTH-440"]
        self.assertEqual((planned["status"], planned["projectId"]), ("done", "pp"))
        self.assertIn("NTH-440", [row["identifier"] for row in north.closed_tickets(200).value])
        closing = north.comments("id-NTH-440", 1).value[0]["body"]
        for named in ("NTH-401", "NTH-409", "NTH-402", "STH-401", "NTH-9999"):
            self.assertIn(named, closing)
        self.assertNotIn("id-NTH-9999", north.issues)
        self.assertIn("\nCut from NTH-440", "\n" + north.issues["id-NTH-401"]["description"])
        self.assertIn("STH-401", north.issues["id-NTH-406"]["description"])

    def test_a_ticket_waiting_by_the_blocked_label_with_an_open_blocker(self):
        north = self.world.boards["north"]
        label = north.label_ids["fdr_blocked"]
        self.assertEqual([row["identifier"] for row in north.issues_with_label(label).value], ["NTH-415"])
        self.assertEqual(open_rows(north)["NTH-415"]["blockerAttention"]["unresolvedBlockerCount"], 1)


class StartChildTest(unittest.TestCase):
    """The Backlog ticket the w_j3 layer puts on north: counted 1 on its row because of an open child, while its single read's
    blockedBy is [], so the real Start press (presses.decide, from that read) sets it Todo."""

    def setUp(self):
        self.made = world("w_j1", "w_j3")
        self.north = self.made.boards["north"]

    def test_its_row_counts_the_child_and_its_single_read_names_no_blocker(self):
        rows = {row["identifier"]: row for row in self.north.issues_with_status("backlog").value}
        self.assertLessEqual({"NTH-60", "NTH-61", "NTH-63", "NTH-418"}, set(rows))
        attention = rows["NTH-418"]["blockerAttention"]
        self.assertEqual((attention["unresolvedBlockerCount"], attention["reason"], attention["sampleBlockerIdentifier"]),
                         (1, "active_child", "NTH-419"))
        self.assertEqual(set(attention), ATTENTION_KEYS)
        self.assertEqual(get(self.north, "north", "issues/id-NTH-418")[1]["blockedBy"], [])
        self.assertNotIn("fdr_start", self.north.labels().value)

    def test_the_real_start_press_sets_it_in_progress(self):
        from qa import presses
        planned = presses.decide("start", get(self.north, "north", "issues/id-NTH-418")[1], self.north.label_ids, {}, [], "presser",
                                 [("app", None)])
        self.assertTrue(planned.ok, planned.problem)
        self.assertEqual((planned.value.status, planned.value.waits_on), ("todo", ()))
        blocked = presses.decide("start", get(self.north, "north", "issues/id-NTH-61")[1], self.north.label_ids, {}, [], "presser",
                                 [("app", None)])
        self.assertEqual((blocked.value.status, blocked.value.waits_on), ("blocked", ("NTH-62",)))

    def test_the_two_layers_together_keep_w_j1s_tickets_with_the_full_shapes(self):
        rows = {row["identifier"]: row for row in self.north.issues_with_status("backlog").value}
        self.assertEqual(rows["NTH-61"]["blockerAttention"]["reason"], "active_dependency")
        self.assertEqual(set(get(self.north, "north", "issues/id-NTH-61")[1]["blockedBy"][0]), LINK_KEYS)
        self.assertEqual(set(rows["NTH-60"]["blockerAttention"]), ATTENTION_KEYS)


class AsBeforeTest(unittest.TestCase):
    """With the layer or without, today's page reads the same label lists; without it the board is as it was."""

    def test_the_label_lists_are_the_same_with_the_layer(self):
        plain, layered = world(), world("w_j3")
        for name in ("north", "south"):
            before, after = label_lists(plain.boards[name]), label_lists(layered.boards[name])
            # W-J12: but P-420, fdr_question outside Planning (not a planning ticket: today's page draws it in no section); W-J22: and
            # P-422, In Review tagged fdr_qa_1 with no person (its section says why it has no button)
            p = {"north": "NTH", "south": "STH"}[name]
            for label, extra in ((trydata.LABELS["fdr_question"], p + "-420"), (trydata.LABELS["fdr_qa_1"], p + "-422")):
                self.assertEqual(sorted(set(after[label]) - set(before[label])), [extra])
                after[label] = [one for one in after[label] if one != extra]
            waiting = [trydata.LABELS[one] for one in ("fdr_qa_1", "fdr_qa_2", "fdr_question")]      # the lists the page reads by tag
            self.assertEqual({label: before.get(label) for label in waiting}, {label: after.get(label) for label in waiting}, name)

    def test_without_the_layer_there_are_no_goals_no_runs_and_only_the_standard_tickets(self):
        plain = world()
        north = plain.boards["north"]
        self.assertEqual(get(north, "north", "companies/co-north/goals"), (200, []))
        self.assertEqual(north.run_rows, [])
        self.assertTrue(all(row["labels"] for row in open_rows(north).values()))
        self.assertEqual([one["name"] for one in north.agent_rows], [one["name"] for one in trydata.AGENTS])


class RoundNoneTest(unittest.TestCase):
    def test_none_takes_the_labels_off_and_the_ticket_stays_open(self):
        north = world().boards["north"]
        trydata.put_ticket(north, NOW, "NTH-1", "none")
        ticket = north.issues["id-NTH-1"]
        self.assertEqual((ticket["labels"], ticket["labelIds"]), ([], []))
        self.assertNotIn("NTH-1", sum(label_lists(north).values(), []))
        self.assertIn("NTH-1", open_rows(north))

    def test_none_brings_a_closed_ticket_back_open(self):
        north = world().boards["north"]
        trydata.put_ticket(north, NOW, "NTH-101", "none")
        self.assertEqual(north.issues["id-NTH-101"]["status"], "todo")
        self.assertNotIn("NTH-101", [row["identifier"] for row in north.closed_tickets(200).value])


    def test_closed_takes_a_labelled_ticket_out_of_its_labels_list_and_the_open_list(self):
        north = world().boards["north"]
        trydata.put_ticket(north, NOW, "NTH-1", "closed")
        self.assertNotIn("NTH-1", sum(label_lists(north).values(), []))
        self.assertNotIn("NTH-1", open_rows(north))
        self.assertIn("NTH-1", [row["identifier"] for row in north.closed_tickets(200).value])


class LanesBuilderTest(unittest.TestCase):
    """trydata.lanes: what the control's ticket action sets."""

    def setUp(self):
        self.north = world("w_j3").boards["north"]

    def test_holder_by_name_or_nobody_status_goal_and_blockers(self):
        trydata.lanes(self.north, NOW, "NTH-401", assignee="FW_Orchestrator", status="in_review", goal=None, blocked_by=["NTH-402"])
        row = open_rows(self.north)["NTH-401"]
        self.assertEqual((names(self.north)[row["assigneeAgentId"]], row["status"], row["goalId"]), ("FW_Orchestrator", "in_review", None))
        self.assertEqual(row["blockerAttention"]["sampleBlockerIdentifier"], "NTH-402")
        trydata.lanes(self.north, NOW, "NTH-401", assignee=None, blocked_by=[])
        row = open_rows(self.north)["NTH-401"]
        self.assertIsNone(row["assigneeAgentId"])
        self.assertEqual(row["blockerAttention"]["unresolvedBlockerCount"], 0)

    def test_nobody_and_no_goal_are_null_in_a_labelled_tickets_row_of_both_lists(self):
        # NTH-415 carries fdr_blocked: its row in that label's list says what its row in the open list says.
        goal = self.north.goal_rows[0]["id"]
        trydata.lanes(self.north, NOW, "NTH-415", assignee="FW_Orchestrator", goal=goal)
        trydata.lanes(self.north, NOW, "NTH-415", assignee=None, goal=None)
        labelled, = self.north.issues_with_label(self.north.label_ids["fdr_blocked"]).value
        row = open_rows(self.north)["NTH-415"]
        self.assertEqual((labelled["assigneeAgentId"], labelled["goalId"]), (None, None))
        self.assertEqual((row["assigneeAgentId"], row["goalId"]), (None, None))
        single = get(self.north, "north", "issues/id-NTH-415")[1]
        self.assertEqual((single["assigneeAgentId"], single["goalId"]), (None, None))

    def test_a_run_active_finished_or_none(self):
        trydata.lanes(self.north, NOW, "NTH-401", run="active")
        self.assertEqual(open_rows(self.north)["NTH-401"]["activeRun"]["status"], "running")
        trydata.lanes(self.north, NOW, "NTH-401", run="finished", run_hours=7)
        self.assertIsNone(open_rows(self.north)["NTH-401"]["activeRun"])
        self.assertEqual({one["status"] for one in self.north.run_rows if one["issueId"] == "id-NTH-401"}, {"succeeded"})
        trydata.lanes(self.north, NOW, "NTH-401", run="none")
        self.assertFalse([one for one in self.north.run_rows if one["issueId"] == "id-NTH-401"])

    def test_a_child_made_and_taken_away(self):
        trydata.lanes(self.north, NOW, "NTH-404", children=["NTH-401"])
        attention = open_rows(self.north)["NTH-404"]["blockerAttention"]
        self.assertEqual((attention["reason"], attention["sampleBlockerIdentifier"]), ("active_child", "NTH-401"))
        trydata.lanes(self.north, NOW, "NTH-404", children=[])
        self.assertEqual(open_rows(self.north)["NTH-404"]["blockerAttention"], trydata.NO_ATTENTION)

    def test_it_refuses_in_words(self):
        for given, words in (({"assignee": "FW_Nobody"}, "FW_Parallel_Developer"), ({"status": "done"}, "closed"),
                             ({"goal": "no-such-goal"}, "goal"), ({"blocked_by": ["NTH-9999"]}, "NTH-9999"),
                             ({"blocked_by": ["NTH-401"]}, "itself"), ({"run": "maybe"}, "active"),
                             ({"children": ["NTH-9999"]}, "NTH-9999"), ({"children": ["NTH-401"]}, "itself")):
            with self.assertRaisesRegex(ValueError, words):
                trydata.lanes(self.north, NOW, "NTH-401", **given)

    def test_the_filler_makes_the_open_list_come_back_full_and_goes_again(self):
        before = len(open_rows(self.north))
        trydata.filler(self.north, NOW, 40)
        self.assertEqual(len(open_rows(self.north)), before + 40)
        self.assertEqual(len(open_rows(self.north, limit=before + 10)), before + 10)
        trydata.filler(self.north, NOW, 0)
        self.assertEqual(len(open_rows(self.north)), before)


class FrontHoldTest(unittest.TestCase):
    """The front holds a request it is told to (a press's POST past the press's own 30 s), before or after the service answers."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("openssl"):
            raise unittest.SkipTest("the TLS front makes its certificate with `openssl`, which is not on PATH here")
        import tryfront

        class Upstream(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self):
                cls.reached.append(time.monotonic())
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            do_GET = do_POST = answer

        cls.reached = []
        cls.upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        cls.directory = tempfile.mkdtemp(prefix="try-test-")
        certificate, key = tryfront.make_certificate(cls.directory)
        cls.port = free_port()
        cls.hold = tryfront.Hold()
        cls.server = tryfront.front(cls.port, cls.upstream.server_address[1], certificate, key, hold=cls.hold)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.upstream.shutdown()
        shutil.rmtree(cls.directory, True)

    def tearDown(self):
        self.hold.set(None)

    def send(self, method, path):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=context, timeout=30)
        began = time.monotonic()
        connection.request(method, path, body=b"a=1" if method == "POST" else None, headers={"Host": "qa.north.example.test"})
        body = connection.getresponse().read()
        connection.close()
        return time.monotonic() - began, began, body

    def test_a_held_post_is_sent_on_late_and_other_requests_are_not_held(self):
        self.hold.set({"method": "POST", "path": "/press", "seconds": 1.5, "when": "before"})
        took, _, body = self.send("GET", "/press")
        self.assertLess(took, 1.0)
        self.reached.clear()
        took, began, body = self.send("POST", "/press?x=1")
        self.assertEqual(body, b"ok")
        self.assertGreaterEqual(took, 1.5)
        self.assertGreaterEqual(self.reached[-1] - began, 1.5)          # the service got it late
        self.assertEqual(self.hold.held, 1)

    def test_held_after_the_service_answered(self):
        self.hold.set({"method": "POST", "path": "/press", "seconds": 1.5, "when": "after"})
        self.reached.clear()
        took, began, _ = self.send("POST", "/press")
        self.assertGreaterEqual(took, 1.5)
        self.assertLess(self.reached[-1] - began, 1.0)                   # the service got it at once

    def test_the_hold_is_refused_in_words(self):
        for given in ({"path": "/press", "seconds": 0}, {"path": "/press", "seconds": 111}, {"path": "press", "seconds": 1},
                      {"path": "/press", "seconds": 1, "when": "later"}, {"path": "/press", "seconds": 1, "method": "PUT"}, "x"):
            with self.assertRaises(ValueError):
                self.hold.set(given)

    def test_past_thirty_seconds_is_allowed(self):
        self.hold.set({"method": "POST", "path": "/press", "seconds": 40})
        self.assertEqual(self.hold.value["seconds"], 40)

    def test_a_connection_that_says_nothing_keeps_no_other_request_waiting(self):
        # Security: any process on the machine can open a connection to the front's port and send nothing.
        quiet = socket.create_connection(("127.0.0.1", self.port))
        self.addCleanup(quiet.close)
        took, _, body = self.send("GET", "/healthz")
        self.assertEqual(body, b"ok")
        self.assertLess(took, 5.0)


class BrowserChannelTest(unittest.TestCase):
    """The browser helper launches the full Chromium build (headless as the caller says), not the headless shell, which on some
    machines draws no animation frames, so no click ever finds its element stable. Shown without a browser: the launch is recorded."""

    def test_open_launches_the_chromium_channel(self):
        import trybrowser

        class Launched(Exception):
            pass

        seen = {}

        def launch(profile, **given):
            seen.update(given)
            raise Launched()

        helper = object.__new__(trybrowser.TryBrowser)
        directory = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, directory, True)
        helper.dir, helper.headless, helper._opened = directory, True, []
        helper.info, helper.users = {"front": True, "ports": {"front": 1}, "projects": {}}, {}
        helper._driver = types.SimpleNamespace(chromium=types.SimpleNamespace(launch_persistent_context=launch))
        with self.assertRaises(Launched):
            helper.open("north")
        self.assertEqual((seen.get("channel"), seen.get("headless")), ("chromium", True))


def page_identifiers(page):
    return sorted(set(re.findall(r"\b(?:NTH|STH)-\d+\b", page)))


class LayerRunTest(unittest.TestCase):
    """A run with the layer: today's page as without it (but its one fdr_start ticket), and the control's new actions over HTTP."""

    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls, "--board", "http", "--with", "w_j3")
        cls.plain = Run(cls, "--board", "http")

    def page(self, run, project):
        page = run.browser(project)
        page.sign_in("presser", run.users[project]["presser"])
        return page.request("/")[1]

    def test_the_stacked_list_shows_the_same_tickets_with_the_layer(self):
        # W-J14: but the layer's one ticket carrying fdr_start (NTH-418, north), drawn Not started. The board's cards (W-J5) show the
        # layer's other open tickets; the sections, the stacked list, are as without it, but (W-J12, ruled 2026-12-11) the one line of
        # each ticket asking his answer outside Planning (P-415 fdr_blocked, P-420 fdr_question).
        for project, more in (("north", ["NTH-405", "NTH-415", "NTH-418", "NTH-420", "NTH-422"]),
                              ("south", ["STH-405", "STH-415", "STH-420", "STH-422"])):          # W-J22: the Backlog's and P-422 too
            self.assertEqual(page_identifiers(helpers.stack(self.page(self.try_run, project))),
                             sorted(page_identifiers(helpers.stack(self.page(self.plain, project))) + more), project)

    def ticket(self, **given):
        return self.try_run.ctl("ticket", dict({"project": "north", "identifier": "NTH-401"}, **given))

    def test_the_ticket_action_sets_holder_status_blockers_goal_and_run(self):
        goal = self.try_run.ctl("board?project=north")[1]["goals"][0]["id"]
        status, answer = self.ticket(assignee="FW_Paperclip_Lead", status="in_review", blocked_by=["NTH-408"], goal=goal, run="active")
        self.assertEqual(status, 200, answer)
        ticket, row = answer["ticket"], answer["row"]
        self.assertEqual((ticket["status"], ticket["goalId"]), ("in_review", goal))
        self.assertEqual([one["identifier"] for one in answer["links"]["blockedBy"]], ["NTH-408"])
        self.assertEqual(row["activeRun"]["status"], "running")
        self.assertEqual(row["blockerAttention"]["sampleBlockerIdentifier"], "NTH-408")
        status, answer = self.ticket(assignee=None, blocked_by=[], goal=None, run="none")
        self.assertEqual(status, 200, answer)
        self.assertIsNone(answer["ticket"]["assigneeAgentId"])
        self.assertIsNone(answer["row"]["activeRun"])
        closed = self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-101"})[1]
        self.assertIsNone(closed["row"])                                  # a closed ticket is in no open list
        self.assertEqual(self.ticket(assignee="FW_Nobody")[0], 400)
        self.assertEqual(self.ticket(status="done")[0], 400)
        self.assertEqual(self.ticket(asignee="FW_Orchestrator")[0], 400)   # a key it does not know is refused, not passed over
        status, answer = self.ticket(children=["NTH-402"])
        self.assertEqual(answer["row"]["blockerAttention"]["reason"], "active_child")
        self.assertEqual(answer["links"]["blockedBy"], [])
        self.ticket(children=[])

    def test_the_board_action_sets_the_goals_and_the_filler(self):
        status, answer = self.try_run.ctl("board", {"project": "south", "goals": [{"id": "g-x", "title": "exec-x"}], "filler": 3})
        self.assertEqual(status, 200, answer)
        self.assertEqual(([(one["id"], one["title"], one["companyId"]) for one in answer["goals"]], answer["filler"]),
                         ([("g-x", "exec-x", "co-south")], 3))
        self.assertEqual(set(answer["goals"][0]), GOAL_KEYS)
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "goals": [{"id": "g-x"}]})[0], 400)
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "goals": [{"id": "g-x", "title": "t", "colour": "red"}]})[0], 400)
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "filler": -1})[0], 400)
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "filler": 0})[1]["filler"], 0)

    def test_get_reads_the_stand_in_board_as_the_service_would_and_is_not_counted(self):
        before = self.try_run.ctl("counts")[1]["counts"]["north"]
        status, answer = self.try_run.ctl("get", {"project": "north", "path": "issues/id-NTH-409"})
        self.assertEqual((status, answer["status"]), (200, 200), answer)
        self.assertEqual([one["identifier"] for one in answer["body"]["blockedBy"]], ["NTH-401"])
        self.assertEqual(self.try_run.ctl("counts")[1]["counts"]["north"], before)

    def test_the_front_action_says_the_run_has_no_front(self):
        status, answer = self.try_run.ctl("front", {"hold": {"path": "/press", "seconds": 40}})
        self.assertEqual(status, 400)
        self.assertIn("--no-front", answer["error"])


if __name__ == "__main__":
    unittest.main()


class CardHelperTest(unittest.TestCase):
    """W-J5: the browser helper finds a card by its whole identifier: NTH-4 is never NTH-418 (an earlier pass was bitten by a substring)."""

    def test_the_whole_identifier(self):

        import trybrowser
        pattern = trybrowser.whole_identifier("NTH-4")
        self.assertTrue(pattern.search("NTH-4"))
        self.assertTrue(pattern.search(" NTH-4 "))
        for other in ("NTH-418", "NTH-41", "XNTH-4", "NTH-4x"):
            self.assertFalse(pattern.search(other), other)
