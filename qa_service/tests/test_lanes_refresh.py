"""W-J4: the service reads a project's open tickets, labelled or not, and its company's goals, behind the `lanes` switch, as a step of its
refresh (`lanes`, last, floored as the lists are). Through the WSGI app against the fake board; every value is made up.

Off (never switched on, switched off, switched off after use, a step queued before it went off): no new call to the board, and the page,
the kept list, its version and the store's tables are as on main. On: one list call and one goals call a refresh, nothing else of
today's reads changed; W-J5 draws the lanes from it (tests/test_lanes_board.py)."""
import json
import os
import re
import shutil
import sqlite3
import tempfile
from unittest import mock

import helpers
import test_notes_presses as tn
import test_view_page as tv
from qa import fresh, lanes, refresh, waiting
from qa.answer import Answer
from qa.board import Identity
from qa.fakes.services import FakeServices
from qa.wsgi import App

HOST = tn.HOST
SWITCH = lanes.SWITCH
AGENTS = tn.AGENTS + [{"id": "a-par", "name": "FW_Parallel_Developer"}, {"id": "a-orch", "name": "FW_Orchestrator"}]
NO_LINK = {"unresolvedBlockerCount": 0, "reason": None, "sampleBlockerIdentifier": None, "state": "none"}


def open_row(n, status="in_progress", assignee="a-par", labels=(), project="p1", **extra):
    """A row of the company's open list (the keys of the live board's list row, 2026-12-10)."""
    data = tv.row(n, labels, labelIds=[one["id"] for one in labels], status=status, assigneeAgentId=assignee, projectId=project,
                  goalId=None, blockerAttention=dict(NO_LINK), activeRun=None, descriptionTruncated=False, companyId="acme",
                  description="**What:** ticket %d." % n)
    data.update(extra)
    return data


def lane_board(board):
    """The open list of tn.Case's board (its two waiting tickets and its planning ticket, as the open list has them) and tickets with no
    label: a builder's in progress with a run, the refactor developer's, one blocked by an open ticket, one of another board project
    the registration does not name; and two goals."""
    board.agent_rows = list(AGENTS)
    board.open_rows = [
        open_row(1, "blocked", "a-builder", (tv.L1,)), open_row(2, "blocked", "a-builder", (tv.L2,)),
        open_row(20, "blocked", "a-strat", (tn.L4,), project="pp"),
        open_row(41, "in_progress", "a-par", goalId="goal-1", activeRun={"id": "run-1"}),
        open_row(42, "in_review", "a-ref"),
        open_row(43, "blocked", "a-orch", blockerAttention={"unresolvedBlockerCount": 1, "reason": "active_dependency",
                                                            "sampleBlockerIdentifier": "ACM-41", "state": "blocked"}),
        open_row(44, "todo", None, project="p2"),
    ]
    board.goal_rows = [{"id": "goal-1", "companyId": "acme", "title": "exec-first"}, {"id": "goal-2", "companyId": "acme", "title": "exec-second"}]


class LanesCase(tn.Case):
    switch_on = True

    def setUp(self):
        super().setUp()
        lane_board(self.board)
        self.board.project_names = {"p1": "App", "pp": "Planning", "p2": "Website"}
        if self.switch_on is not None:
            self.store().set_switch(SWITCH, self.switch_on)

    def project(self):
        return self.app.registry._projects["alpha"]

    def store(self):
        return self.project().store

    def refresh(self):
        """An open of the view and the reads behind it, then a minute on: past every floor."""
        text = self.page()
        self.fake.run_behind()
        self.clock.forward(61)
        return text

    def kept(self):
        return lanes.kept_of(self.project())

    def ticket(self, n):
        found = [one for one in self.kept().tickets if one.identifier == "ACM-%d" % n]
        return found[0] if found else None

    def counted(self):
        return {name: self.board.count(name) for name in ("open_tickets", "goals")}


class ReadTest(LanesCase):
    def test_a_refresh_reads_the_open_list_and_the_goals_once_and_keeps_each_ticket(self):
        self.refresh()
        self.assertEqual(self.counted(), {"open_tickets": 1, "goals": 1})
        asked = [args for name, args in self.board.calls if name == "open_tickets"][0]
        self.assertEqual(asked, (lanes.OPEN_STATUSES, lanes.OPEN_LIMIT))
        built = self.ticket(41)
        self.assertEqual((built.project_id, built.status, built.assignee_id, built.holder), ("p1", "in_progress", "a-par", "FW_Parallel_Developer"))
        self.assertEqual((built.goal, built.run_active, built.run_seen_at, built.lane), ("goal-1", True, built.lane_since, lanes.IN_PROGRESS))
        self.assertEqual(self.ticket(42).lane, lanes.IN_REVIEW)
        self.assertEqual((self.ticket(43).blockers, self.ticket(43).blocker, self.ticket(43).lane), (1, "ACM-41", lanes.BLOCKED))
        self.assertEqual(self.ticket(1).labels, ("fdr_qa_1",))
        self.assertEqual(self.ticket(1).lane, lanes.QA)
        self.assertEqual(self.ticket(20).lane, lanes.BLOCKED)
        self.assertEqual(self.ticket(44).tab, "p-p2")   # Website, named by no repo of this registration: its own tab, as today's view
        self.assertEqual(self.ticket(41).tab, "p-p1")
        self.assertEqual(self.ticket(20).tab, "planning")
        self.assertEqual(self.kept().goals, (("goal-1", "exec-first"), ("goal-2", "exec-second")))
        self.assertFalse(self.kept().full)
        self.assertEqual(self.kept().came, 7)
        self.assertEqual(self.store().load_open().read_at, built.lane_since)          # when the read began

    def test_the_waiting_tickets_show_the_wait_todays_page_shows(self):
        # the rows say when each was blocked: today's page knows the wait exactly, the lane's own sighting would say "at least"
        self.board.blocked_at = "2026-11-30T08:00:00Z"
        self.refresh()
        snapshot = waiting.snapshot_of(self.store().load_list().body)
        mine = [one for one in snapshot.tickets if one.id == "id-1"][0]
        self.assertFalse(mine.waited_at_least)
        self.assertEqual((self.ticket(1).lane, self.ticket(1).waited_from, self.ticket(1).at_least), (lanes.QA, mine.waiting_since, False))
        planned = snapshot.planning[0]
        self.assertEqual((self.ticket(20).waited_from, self.ticket(20).at_least), (planned.since, False))
        self.assertTrue(self.ticket(41).at_least)             # no label: the lane's own sighting

    def test_a_refresh_costs_todays_calls_and_two_more(self):
        self.store().set_switch(SWITCH, False)
        self.refresh()
        self.board.calls.clear()
        self.refresh()
        today = dict(self.board_counts())
        self.store().set_switch(SWITCH, True)
        self.refresh()
        self.board.calls.clear()
        self.refresh()
        on = dict(self.board_counts())
        added = {name: on.get(name, 0) - today.get(name, 0) for name in set(on) | set(today)}
        self.assertEqual({name: n for name, n in added.items() if n}, {"open_tickets": 1, "goals": 1})

    def board_counts(self):
        counts = {}
        for name, _ in self.board.calls:
            counts[name] = counts.get(name, 0) + 1
        return counts

    def test_project_names_that_cannot_be_read_place_the_ticket_as_todays_view_does_and_are_asked_again(self):
        self.refresh()
        self.board.open_rows.append(open_row(45, project="p9"))
        self.board.problems["projects"] = "the projects could not be read"
        self.board.calls.clear()
        self.refresh()
        self.assertEqual(self.board.count("projects"), 1)
        self.assertEqual(self.store().load_open().problem, "")
        self.assertEqual(self.ticket(45).tab, "unknown")       # its project has no name the board has given
        del self.board.problems["projects"]
        self.board.project_names["p9"] = "Marketing"
        self.refresh()
        self.assertEqual(self.board.count("projects"), 2)
        self.assertEqual(self.ticket(45).tab, "p-p9")

    def test_a_project_the_board_does_not_name_is_asked_about_once_an_hour_and_a_new_one_at_once(self):
        self.refresh()
        self.board.open_rows.append(open_row(45, project="p-archived"))
        self.board.calls.clear()
        for _ in range(3):
            self.refresh()
        self.assertEqual(self.board.count("projects"), 1)
        self.assertEqual(self.ticket(45).tab, "unknown")
        self.board.open_rows.append(open_row(47, project="p-new"))
        self.board.project_names["p-new"] = "Docs"
        self.refresh()
        self.assertEqual(self.board.count("projects"), 2)
        self.assertEqual(self.ticket(47).tab, "p-p-new")
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.refresh()
        self.assertEqual(self.board.count("projects"), 3)

    def test_a_list_as_long_as_its_limit_is_kept_full_with_how_many_came(self):
        with mock.patch.object(lanes, "OPEN_LIMIT", 5):
            self.refresh()
        self.assertTrue(self.kept().full)
        self.assertEqual(self.kept().came, 5)

    def test_kept_through_a_restart(self):
        self.refresh()
        before = self.kept()
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        self.assertEqual(lanes.kept_of(self.app.registry._projects["alpha"]), before)

    def test_a_lane_stay_lasts_across_reads_and_begins_again_in_another_lane(self):
        self.refresh()
        first = self.ticket(41).lane_since
        self.refresh()
        self.assertEqual(self.ticket(41).lane_since, first)
        seen = self.ticket(41).run_seen_at
        self.assertGreater(seen, first)
        self.board.open_rows[3] = open_row(41, "in_review", "a-ref", goalId="goal-1")
        self.refresh()
        self.assertEqual(self.ticket(41).lane, lanes.IN_REVIEW)
        self.assertGreater(self.ticket(41).lane_since, first)
        self.assertEqual(self.ticket(41).run_seen_at, seen)          # the latest read that saw its run


class GoalsTest(LanesCase):
    def test_a_board_with_no_goals_or_refusing_them_is_no_error(self):
        self.board.goal_rows = []
        self.refresh()
        self.assertEqual(self.kept().goals, ())
        self.assertEqual(self.kept().goals_problem, "")
        self.board.goal_rows = [{"id": "goal-1", "title": "exec-first"}]
        self.refresh()
        self.board.problems["goals"] = "reading the goals could not be done: the board refused this project's key (HTTP 403)"
        text = self.refresh()
        self.assertEqual(self.kept().goals, (("goal-1", "exec-first"),))         # the goals last read stand
        self.assertIn("HTTP 403", self.kept().goals_problem)
        self.assertEqual(self.store().load_open().problem, "")
        self.assertNotIn("goals", text)
        self.assertNotIn("HTTP 403", text)

    def test_goals_refused_are_none_for_this_key_and_a_silent_board_keeps_the_last(self):
        self.refresh()
        self.board.goals = lambda: Answer(problem="reading the goals could not be done: the board did not answer within 5 seconds")
        self.refresh()
        self.assertEqual(len(self.kept().goals), 2)
        self.board.goals = lambda: Answer(problem="reading the goals could not be done: the board refused this project's key (HTTP 403)",
                                          status=403)
        self.refresh()
        self.assertEqual(self.kept().goals, ())
        self.assertIn("HTTP 403", self.kept().goals_problem)


class BoardFailsForTheNewCallsTest(LanesCase):
    """The board slow, dead or refusing for the two new calls: today's reads and pages are as they would be without them."""

    def todays(self):
        snapshot = json.loads(self.store().load_list().body)
        return snapshot, self.store().load_statuses(), re.sub(r'name="csrf_token" value="[^"]+"', "", self.page())

    def test_refusing_failing_or_silent_for_both_leaves_todays_reads_and_page_alone(self):
        self.refresh()
        kept_before, read_at = self.kept(), self.store().load_open().read_at
        statuses = {key: row.problem for key, row in self.store().load_statuses().items()}
        silent = Answer(problem="reading the open tickets could not be done: the board did not answer within 5 seconds",
                        cause="no answer after 5 s")

        def slow(*_):
            self.clock.forward(5)          # as long as a read is let wait: what a dead board costs
            return silent

        for how in ("refused", "silent"):
            with self.subTest(how=how):
                if how == "refused":
                    self.board.problems.update(open_tickets="the board refused this project's key (HTTP 403)",
                                               goals="the board refused this project's key (HTTP 403)")
                else:
                    self.board.problems.clear()
                    self.board.open_tickets, self.board.goals = slow, slow
                self.refresh()
                self.assertEqual((self.kept().tickets, self.kept().goals), (kept_before.tickets, kept_before.goals))
                self.assertNotEqual(self.kept().goals_problem, "")
                self.assertNotEqual(self.store().load_open().problem, "")
                self.assertEqual(self.store().load_open().read_at, read_at)
                self.assertEqual(self.store().load_list().problem, "")
                self.assertEqual({key: row.problem for key, row in self.store().load_statuses().items()}, statuses)
                text = self.page()
                self.assertIn("ACM-1", text)
                self.assertNotIn("open tickets", text)

    def test_each_of_the_two_keeps_its_own_last_good_value_and_its_own_reason(self):
        self.refresh()
        tickets = self.kept().tickets
        # the list fails and the goals are read: the goals of that read are kept, beside the tickets last read
        self.board.problems["open_tickets"] = "the open list failed"
        self.board.goal_rows = [{"id": "goal-7", "companyId": "acme", "title": "exec-new"}]
        self.refresh()
        self.assertEqual((self.kept().tickets, self.kept().goals, self.kept().goals_problem), (tickets, (("goal-7", "exec-new"),), ""))
        self.assertEqual(self.store().load_open().problem, "the open list failed")
        # both fail: each says its own reason, and each keeps what it last read
        self.board.problems["goals"] = "the goals failed"
        self.refresh()
        self.assertEqual((self.kept().goals, self.kept().goals_problem), ((("goal-7", "exec-new"),), "the goals failed"))
        # the goals recover while the list still fails: their reason is gone, the list's stays
        del self.board.problems["goals"]
        self.refresh()
        self.assertEqual((self.kept().tickets, self.kept().goals_problem), (tickets, ""))
        self.assertEqual(self.store().load_open().problem, "the open list failed")
        # the list recovers while the goals fail: the list's reason is gone, the goals' is there
        del self.board.problems["open_tickets"]
        self.board.problems["goals"] = "the goals failed again"
        self.board.open_rows.append(open_row(48))
        self.refresh()
        self.assertEqual((self.store().load_open().problem, self.kept().goals_problem), ("", "the goals failed again"))
        self.assertIsNotNone(self.ticket(48))
        self.assertEqual(self.kept().goals, (("goal-7", "exec-new"),))

    def test_a_list_that_fails_with_nothing_kept_keeps_only_its_failure(self):
        self.board.problems["open_tickets"] = "the open list failed"
        self.refresh()
        self.assertEqual((self.store().load_open().body, self.store().load_open().problem), (None, "the open list failed"))
        self.assertIsNone(self.kept())

    def test_one_that_raises_is_that_steps_failure_alone(self):
        def boom(*_):
            raise RuntimeError("the reader broke")
        self.board.open_tickets = boom
        self.refresh()
        self.assertEqual(self.store().load_list().problem, "")
        self.assertIn("ACM-1", self.page())


class WhoseTest(LanesCase):
    def test_two_projects_of_one_company_each_keep_every_open_ticket_of_the_company_as_todays_view_shows_them(self):
        self.add_project("beta", users={name: helpers.hash_for(tn.PW[name]) for name in tn.PW}, pressers=self.pressers,
                         repos=[{"name": "site", "git_project": "acme/site", "board_project": "Website"}],
                         qa_host="qa.beta.example.test")
        beta_board = self.fake.board("beta")
        beta_board.project_names = dict(self.board.project_names)
        lane_board(beta_board)
        beta_board.label_ids["fdr_question"] = "label-4"
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        beta = self.app.registry._projects["beta"]
        beta.store.set_switch(SWITCH, True)
        self.store().set_switch(SWITCH, True)
        for project in (self.project(), beta):
            self.app.refresher.read_behind(project, refresh.view_steps(project))
            self.fake.run_behind()
        alpha_ids = {one.identifier for one in lanes.kept_of(self.project()).tickets}
        beta_ids = {one.identifier for one in lanes.kept_of(beta).tickets}
        # One prefix, one company: what one keeps the other keeps, so no ticket is lost between them, and each shows in both.
        self.assertEqual(alpha_ids, beta_ids)
        self.assertTrue({"ACM-20", "ACM-41", "ACM-44"} <= alpha_ids)

    def test_a_row_of_another_company_is_never_kept_and_a_kept_read_of_another_company_is_not_used(self):
        self.board.open_rows.append(open_row(46, companyId="another-company"))
        self.board.goal_rows.append({"id": "goal-9", "companyId": "another-company", "title": "theirs"})
        self.refresh()
        self.assertIsNone(self.ticket(46))
        self.assertNotIn("goal-9", dict(self.kept().goals))
        body = json.loads(self.store().load_open().body)
        body["company"] = "another-company"
        self.store().save_open(self.clock(), json.dumps(body))
        self.assertIsNone(self.kept())

    def test_what_another_company_kept_here_is_never_carried_into_a_read(self):
        # the registration's company was changed: the read kept is another company's, and a goals call that fails must not keep its goals
        self.refresh()
        body = json.loads(self.store().load_open().body)
        body.update(company="another-company", goals=[["goal-theirs", "their secret goal"]])
        self.store().save_open(self.clock(), json.dumps(body))
        self.board.problems["goals"] = "the goals failed"
        self.refresh()
        self.assertEqual(self.kept().goals, ())
        self.assertNotIn("their secret goal", self.store().load_open().body)
        body.update(tickets=[dict(body["tickets"][0], title="their secret ticket")])
        self.store().save_open(self.clock(), json.dumps(body))
        self.board.problems["open_tickets"] = "the open list failed"
        self.refresh()
        self.assertIsNone(self.kept())
        self.assertEqual(self.store().load_open().problem, "the open list failed")

    def test_a_ticket_kept_under_another_ticket_prefix_is_not_this_boards(self):
        # the registration's prefix was changed after a read: what is kept of the old one is not shown, before any new read
        self.refresh()
        body = json.loads(self.store().load_open().body)
        body["tickets"][0]["identifier"] = "OTH-1"
        body["tickets"][1]["identifier"] = "ACMX-2"
        self.store().save_open(self.clock(), json.dumps(body))
        shown = {one.identifier for one in self.kept().tickets}
        self.assertEqual(len(shown), len(body["tickets"]) - 2)
        self.assertFalse({"OTH-1", "ACMX-2"} & shown)
        before = self.version_now()
        body["tickets"][0]["title"] = "another board's ticket, renamed"
        self.store().save_open(self.clock(), json.dumps(body))
        self.assertEqual(self.version_now(), before)          # and it does not move this project's version

    def version_now(self):
        self.store().set_switch(fresh.SWITCH, True)
        return json.loads(self.client.get("/view/version", HOST).text)["version"]

    def test_a_key_that_is_refused_reads_nothing_new_and_shows_nothing_kept(self):
        self.refresh()
        self.board.identity = Answer(value=Identity(("another-company",), False))
        self.board.calls.clear()
        self.refresh()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})
        self.assertIsNone(self.kept())


class StepsTest(LanesCase):
    def test_the_first_open_reads_the_new_lists_behind_the_page_never_in_its_request(self):
        self.page()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 1, "goals": 1})

    def test_switched_on_from_the_settings_page_the_next_open_reads_it_inside_the_lists_floor(self):
        self.store().set_switch(SWITCH, False)
        self.refresh()
        self.page()                                     # the lists' floor is claimed now
        self.fake.run_behind()
        self.board.calls.clear()
        self.post("/settings/switch", name=SWITCH, state="on")
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 1, "goals": 1})

    def test_requests_inside_the_floor_read_it_once(self):
        self.refresh()
        self.board.calls.clear()
        for _ in range(20):
            self.page()
            self.fake.run_behind()
            self.clock.forward(0.2)
        self.assertEqual(self.counted(), {"open_tickets": 1, "goals": 1})
        self.clock.forward(fresh.LISTS_FLOOR_S)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 2, "goals": 2})

    def test_the_status_page_reads_nothing_of_it(self):
        self.client.get("/status", HOST)               # a first open, with no list kept
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})
        self.refresh()
        self.board.calls.clear()
        self.client.get("/status", HOST)
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})

    def test_the_poll_reads_it_with_the_view(self):
        self.store().set_switch(fresh.SWITCH, True)
        self.refresh()
        self.board.calls.clear()
        self.clock.forward(fresh.BOARD_EVERY_S)
        self.client.get("/view/version", HOST)
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 1, "goals": 1})


class VersionTest(LanesCase):
    def setUp(self):
        super().setUp()
        self.store().set_switch(fresh.SWITCH, True)

    def version(self):
        return json.loads(self.client.get("/view/version", HOST).text)["version"]

    def board_part(self):
        text = self.client.get("/view/board", HOST).text
        return re.sub(r'data-qa-version="[^"]*"|name="csrf_token" value="[^"]+"', "", text)

    def test_it_moves_when_a_lane_would_and_the_board_part_draws_the_move(self):
        # W-J5 draws the lanes: the move is on the board part (W-J4 had it move the version alone).
        self.refresh()
        before, drawn = self.version(), self.board_part()
        self.refresh()
        self.assertEqual(self.version(), before)             # a read that found nothing new
        self.assertEqual(self.board_part(), drawn)
        self.board.open_rows[3] = open_row(41, "in_review", "a-ref")
        self.refresh()
        self.assertNotEqual(self.version(), before)
        self.assertNotEqual(self.board_part(), drawn)
        page = self.page()
        self.assertIn('data-qa-version="%s"' % self.version(), page)
        self.assertIn('data-qa-version="%s"' % self.version(), self.client.get("/view/board", HOST).text)

    def test_it_is_a_digest_and_says_nothing_of_what_is_kept(self):
        self.board.open_rows[3] = open_row(41, title="SECRET-TITLE")
        self.board.goal_rows = [{"id": "goal-1", "title": "SECRET-GOAL"}]
        self.refresh()
        self.assertEqual(self.ticket(41).title, "SECRET-TITLE")
        answer = self.client.get("/view/version", HOST).text
        self.assertNotIn("SECRET", answer)
        self.assertRegex(self.version(), r"\A[0-9a-f]{16,64}\Z")
        # W-J5 draws the lanes: the card's title is on the page and the fragment (the version still says nothing of it).
        self.assertIn("SECRET-TITLE", self.page())
        self.assertIn("SECRET-TITLE", self.client.get("/view/board", HOST).text)
        self.assertNotIn("SECRET-GOAL", self.page())                 # the phase is W-J6's to draw

    def test_off_it_does_not_move_for_the_same_change(self):
        self.store().set_switch(SWITCH, False)
        self.refresh()
        before = self.version()
        self.board.open_rows[3] = open_row(41, "in_review", "a-ref")
        self.refresh()
        self.assertEqual(self.version(), before)


class OffAfterUseTest(LanesCase):
    def test_switched_off_after_a_read_no_new_call_and_nothing_of_it_is_used(self):
        self.refresh()
        self.store().set_switch(SWITCH, False)
        self.board.calls.clear()
        self.refresh()
        self.refresh()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})
        self.assertIsNone(self.kept())

    def test_switched_off_after_use_the_version_and_what_is_drawn_are_those_of_before_it_was_on(self):
        def seen():
            self.refresh()
            return (json.loads(self.client.get("/view/version", HOST).text)["version"],
                    re.sub(r'name="csrf_token" value="[^"]+"', "", self.client.get("/view/board", HOST).text))
        self.store().set_switch(fresh.SWITCH, True)
        self.store().set_switch(SWITCH, False)
        before = seen()
        self.store().set_switch(SWITCH, True)
        self.assertNotEqual(seen()[0], before[0])
        self.store().set_switch(SWITCH, False)
        self.assertEqual(seen(), before)          # what was kept while it was on is still in the store, and counts for nothing

    def test_a_step_queued_while_on_and_run_after_it_went_off_calls_nothing(self):
        self.refresh()
        self.board.calls.clear()
        project = self.project()
        self.assertTrue(self.app.refresher.read_behind(project, refresh.PAGE_STEPS))           # holds the lock, not run yet
        self.app.refresher.read_behind(project, refresh.view_steps(project))                   # queued behind it, lanes among them
        self.store().set_switch(SWITCH, False)
        self.fake.run_behind()
        self.assertEqual(self.counted(), {"open_tickets": 0, "goals": 0})

    def test_the_harness_read_of_the_view_is_todays_with_it_off(self):
        self.store().set_switch(SWITCH, False)
        self.assertEqual(refresh.view_steps(self.project()), refresh.VIEW_STEPS)
        self.store().set_switch(SWITCH, True)
        self.assertEqual(refresh.view_steps(self.project()), refresh.VIEW_STEPS + ("lanes",))


def _world(root, lanes_on_board, switch_on, start=None, refresh=True):
    """One whole service on its own directories, its board with or without open rows and goals; the pages, the version answers, the list
    kept, the board's calls and the store's table of the open list, after a first open, a read behind it, and more opens a minute apart."""
    work = tn.Case("run")
    work.tmp = root
    for name in ("projects", "secrets", "data"):
        os.mkdir(os.path.join(root, name))
        os.chmod(os.path.join(root, name), 0o700)
    work.projects, work.secrets, work.data = (os.path.join(root, name) for name in ("projects", "secrets", "data"))
    work.add_project("alpha", users={name: helpers.hash_for(tn.PW[name]) for name in tn.PW}, pressers=work.pressers)
    clock = helpers.Clock()
    fake = FakeServices(clock)
    board = fake.board("alpha")
    board.label_ids["fdr_question"] = "label-4"
    board.project_names = {"p1": "App", "pp": "Planning", "p2": "Website"}
    board.agent_rows = list(AGENTS)
    board.blocked_at = "2026-12-01T10:00:00Z"
    fake.appsite("alpha").set("app", tn.SHA)
    board.rows_by_label = {"label-1": [tv.row(1, (tv.L1,))], "label-2": [tv.row(2, (tv.L2,))], "label-4": [tn.prow(20)]}
    board.issues = {"id-1": tn.fresh(1, tv.L1), "id-2": tn.fresh(2, tv.L2), "id-20": tn.prow(20)}
    if lanes_on_board:
        lane_board(board)
    app = App(work.load_registry(), clock, fake.services)
    store = app.registry._projects["alpha"].store
    store.set_switch(fresh.SWITCH, refresh)
    if start is not None:
        store.set_switch("start-press", start)
    if switch_on == "after":          # W-J5: on for a first open and the reads behind it, then off: what is left drawn must be nothing
        store.set_switch(SWITCH, True)
        work.app, work.clock = app, clock
        warm = work.sign_in("alice")
        warm.get("/", HOST)
        fake.run_behind()
        clock.forward(61)
        warm.get("/", HOST)
        fake.run_behind()
        store.set_switch(SWITCH, False)
        board.calls.clear()
    elif switch_on is not None:
        store.set_switch(SWITCH, switch_on)
    work.app, work.clock = app, clock
    client = work.sign_in("alice")
    pages, versions = [], []
    for _ in range(3):
        pages.append(re.sub(r'name="csrf_token" value="[^"]+"', "", client.get("/", HOST).text))
        fake.run_behind()
        clock.forward(61)
        versions.append(client.get("/view/version", HOST).text)
        fake.run_behind()
        pages.append(re.sub(r'name="csrf_token" value="[^"]+"', "", client.get("/view/board", HOST).text))
    # One section as the page's own watch asks for it (W-J5: with the switch off it carries nothing of a card), in the window and framed.
    for path in ("/section?key=t-ACM-2", "/section?key=t-ACM-2&frame=1"):
        pages.append(re.sub(r'name="csrf_token" value="[^"]+"', "", client.get(path, HOST).text))
    with sqlite3.connect(store.path) as conn:
        open_rows = conn.execute("select * from open_tickets").fetchall()
    return pages, versions, store.load_list().body, [name for name, _ in board.calls], open_rows


class OffIsAsTodayTest(helpers.unittest.TestCase):
    """With the switch off, a board answering open rows and goals gives the pages, the version, the board reads, the kept list and the
    store of a board that has none, with the switch never set: what main gives."""

    def test_off_everything_is_as_on_a_board_without_them(self):
        roots = [tempfile.mkdtemp() for _ in range(3)]
        for root in roots:
            self.addCleanup(shutil.rmtree, root)
        plain = _world(roots[0], False, None)
        self.assertEqual(plain[4], [])
        for root, switch in ((roots[1], None), (roots[2], False)):
            with self.subTest(switch=switch):
                self.assertEqual(_world(root, True, switch), plain)

    def test_on_the_reads_add_the_two_and_the_page_draws_the_lanes(self):
        roots = [tempfile.mkdtemp() for _ in range(2)]
        for root in roots:
            self.addCleanup(shutil.rmtree, root)
        off, on = _world(roots[0], True, False), _world(roots[1], True, True)
        # W-J5 draws the lanes from what this reads (W-J4 had the pages the same): the board is on the page and the fragment.
        self.assertTrue(all('class="qa-board"' not in page for page in off[0]))
        self.assertTrue(all('class="qa-board"' in page for page in on[0][:6]))            # the pages and the fragments
        self.assertIn("data-qa-card-act-of", on[0][6])                                    # a section's answer carries its card's part
        self.assertNotIn("data-qa-card-act-of", on[0][7])                                 # never in the bubble's window
        self.assertEqual(on[2], off[2])
        self.assertEqual([name for name in on[3] if name not in ("open_tickets", "goals")], off[3])
        self.assertGreater(on[3].count("open_tickets"), 0)
        self.assertEqual(on[3].count("open_tickets"), on[3].count("goals"))
        self.assertEqual(len(on[4]), 1)


if __name__ == "__main__":
    helpers.unittest.main()
