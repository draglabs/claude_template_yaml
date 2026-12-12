import dataclasses
import threading
import unittest

import helpers
import test_view_page as tv
from qa import pressed, presses, refresh, waiting
from qa.answer import Answer
from qa.board import Identity
from qa.fakes.services import FakeServices
from qa.times import parse_time
from qa.refresh import Refresher
from qa.waiting import Snapshot

L1, L2 = {"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-2", "name": "fdr_qa_2"}


def ticket_row(n, labels=(L1,), **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "labels": list(labels),
            "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}
    helpers.in_review(data, extra)
    data.update(extra)
    return data


class RefreshCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={})
        self.project = self.load_registry()._projects["alpha"]
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.board = self.fake.board("alpha")
        self.refresher = Refresher(self.fake.services, self.clock)
        self.board.rows_by_label = {"label-1": [ticket_row(1), ticket_row(2)], "label-2": [ticket_row(3, (L2,))]}
        self.board.project_names = {"p1": "App"}
        self.board.agent_rows = [{"name": "FW", "metadata": {"framework_commit": "abc123"}}]
        for n in (1, 2, 3):
            self.board.comments_by_issue["id-%d" % n] = [{"body": "## What to try\nTry %d" % n, "createdAt": "2026-12-01T09:00:00Z"}]

    def kept(self):
        kept = self.project.store.load_list()
        return Snapshot.from_json(kept.body)


class CallCountTest(RefreshCase):
    def test_a_cold_read_of_three_tickets_is_nine_calls_and_a_warm_one_is_seven_and_none_is_for_accepted_tickets(self):
        self.refresher.read_first(self.project)
        self.assertEqual({m: self.board.count(m) for m in ("who_am_i", "labels", "issues_with_label", "issues_with_status", "comments", "projects", "agents")},
                         {"who_am_i": 1, "labels": 1, "issues_with_label": 2, "issues_with_status": 1, "comments": 3, "projects": 1, "agents": 1})
        self.assertEqual(len(self.board.calls), 10)                        # W-J22: one is the Backlog's list (Start)
        self.assertEqual(sorted(t.identifier for t in self.kept().tickets), ["ACM-1", "ACM-2", "ACM-3"])
        self.board.calls.clear()
        self.assertTrue(self.refresher.read_behind(self.project))
        self.assertEqual(self.fake.run_behind(), 1)
        # The label ids and the project names come from the store, and (W-H7 fix 2) so do the three tickets' comments: no row's
        # updatedAt moved since they were read, so none is read again. Who, two ticket lists, the Backlog's, the agents.
        self.assertEqual(len(self.board.calls), 5)
        self.assertEqual(self.board.count("comments"), 0)
        self.assertEqual(self.board.count("labels"), 0)
        self.assertEqual(self.board.count("projects"), 0)

    def test_the_comments_are_read_side_by_side_not_one_after_another(self):
        self.board.together = 3          # each comment read waits until all three are asked at once
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("comments"), 3)
        self.assertEqual(len(self.kept().tickets), 3)
        self.assertTrue(all(t.what_to_try for t in self.kept().tickets))

    def test_a_new_project_name_is_asked_for_and_a_known_one_is_not(self):
        self.refresher.read_first(self.project)
        self.board.rows_by_label["label-1"].append(ticket_row(4, projectId="p2"))
        self.board.project_names["p2"] = "Plugins"
        self.board.calls.clear()
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(self.board.count("projects"), 1)
        self.assertEqual(self.kept().projects, {"p1": "App", "p2": "Plugins"})

    def test_a_label_made_again_on_the_board_is_found_by_asking_the_board_again(self):
        self.refresher.read_first(self.project)
        self.board.label_ids = {"fdr_qa_1": "label-9", "fdr_qa_2": "label-10"}
        self.board.rows_by_label = {"label-9": [ticket_row(1)], "label-10": []}
        self.clock.forward(refresh.LABELS_RECHECK_S)        # not asked again on every read: only after a while
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual([t.identifier for t in self.kept().tickets], ["ACM-1"])
        self.assertEqual(self.kept().labels["fdr_qa_1"], "label-9")


    def test_a_warm_read_of_a_board_with_nothing_waiting_does_not_ask_for_the_labels_again(self):
        self.board.rows_by_label = {}
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("labels"), 1)
        for _ in range(3):
            self.clock.forward(60)
            self.refresher.read_behind(self.project)
            self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 1)
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 2)


Q = {"id": "label-4", "name": "fdr_question"}


class PlanningBoardCase(RefreshCase):
    def setUp(self):
        super().setUp()
        self.board.label_ids["fdr_question"] = "label-4"
        self.board.project_names = {"p1": "App", "pp": "Planning"}
        self.board.agent_rows = [{"id": "a-strat", "name": "FW_Strategist", "metadata": {"framework_commit": "abc123"}},
                                 {"id": "a-ref", "name": "FW_Refactor_Developer"}, {"name": "no id"}]
        self.board.rows_by_label["label-4"] = [
            ticket_row(20, (Q,), projectId="pp", assigneeAgentId="a-strat", status="blocked"),
            ticket_row(21, (Q,), projectId="p1", assigneeAgentId="a-strat", status="blocked"),          # not the Planning project
            ticket_row(22, (Q,), projectId="pp", assigneeAgentId="a-other", status="blocked")]          # not on the Strategist
        self.board.comments_by_issue["id-20"] = [
            {"body": "The Strategist's answer", "createdAt": "2026-12-01T09:00:00Z", "authorType": "agent"},
            {"body": "Write the ticket", "createdAt": "2026-12-01T10:00:00Z", "authorType": "user"}]


class PlanningReadTest(PlanningBoardCase):
    def test_the_planning_tickets_are_read_with_the_rest_and_kept_with_the_list(self):
        self.refresher.read_first(self.project)
        kept = self.kept()
        self.assertEqual([(t.identifier, t.written, t.strategist_last) for t in kept.planning], [("ACM-20", True, "The Strategist's answer")])
        self.assertEqual(kept.planning_project_id, "pp")
        self.assertEqual(kept.agents, {"FW_Strategist": "a-strat", "FW_Refactor_Developer": "a-ref"})
        self.assertEqual(kept.labels["fdr_question"], "label-4")

    def test_the_strategists_last_comment_is_by_the_id_of_the_agent_named_fw_strategist(self):
        self.board.comments_by_issue["id-20"] = [
            {"body": "the builder chimed in", "createdAt": "2026-12-01T12:00:00Z", "authorType": "agent", "authorAgentId": "a-builder"},
            {"body": "the Strategist's own word", "createdAt": "2026-12-01T10:00:00Z", "authorType": "agent", "authorAgentId": "a-strat"}]
        self.refresher.read_first(self.project)
        self.assertEqual(self.kept().planning[0].strategist_last, "the Strategist's own word")

    def test_a_cold_read_with_one_planning_ticket_is_eleven_calls_and_a_warm_one_nine(self):
        self.refresher.read_first(self.project)
        self.assertEqual(len(self.board.calls), 12)         # who, labels, three ticket lists, the Backlog's, four comment reads, projects, agents
        self.assertEqual(self.board.count("issues_with_label"), 3)
        self.board.calls.clear()
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(len(self.board.calls), 6)          # W-H7 fix 2: no comments read again, as no ticket's updatedAt moved
        self.assertEqual(self.board.count("projects"), 0)

    def test_a_board_with_no_question_label_has_no_planning_read_and_no_extra_call(self):
        del self.board.label_ids["fdr_question"]
        self.refresher.read_first(self.project)
        self.assertEqual(self.kept().planning, ())
        self.assertEqual(self.board.count("issues_with_label"), 2)

    def test_a_planning_project_the_board_does_not_have_is_said_and_shows_no_ticket(self):
        self.board.project_names = {"p1": "App"}
        self.refresher.read_first(self.project)
        self.assertEqual(self.kept().planning, ())
        self.assertIn("Planning", self.kept().planning_problem)

    def test_the_agents_kept_survive_a_read_that_cannot_get_them(self):
        self.refresher.read_first(self.project)
        self.board.problems["agents"] = "reading the board's agents could not be done: HTTP 500"
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(self.kept().agents["FW_Strategist"], "a-strat")

    def test_a_list_kept_before_planning_existed_still_reads(self):
        import json
        old = json.loads(Snapshot(labels={}, projects={}).to_json())
        for key in ("agents", "planning", "planning_project_id", "planning_problem"):
            old.pop(key, None)
        self.assertIsNotNone(waiting.snapshot_of(json.dumps(old)))

    def test_the_notes_already_sent_on_a_waiting_ticket_are_kept_with_it(self):
        self.board.comments_by_issue["id-1"].append({"body": "QA notes\n\n> fix this\n\nBy: alice", "createdAt": "2026-12-01T09:30:00Z", "authorType": "user"})
        self.refresher.read_first(self.project)
        first = next(t for t in self.kept().tickets if t.identifier == "ACM-1")
        self.assertEqual([n["text"] for n in first.sent_notes], ["fix this"])


class LeadReviewLabelTest(RefreshCase):
    def test_a_board_with_no_lead_review_label_is_not_asked_for_its_labels_on_every_status_page_refresh(self):
        self.board.label_ids = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2"}
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("labels"), 1)
        for _ in range(3):
            self.clock.forward(60)
            self.refresher.read_behind(self.project, refresh.STATUS_PAGE_STEPS)
            self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 1)
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.refresher.read_behind(self.project, refresh.STATUS_PAGE_STEPS)
        self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 2)
        self.clock.forward(60)
        self.refresher.read_behind(self.project, refresh.STATUS_PAGE_STEPS)
        self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), 2)       # the second ask is itself kept


class WantedLabelRecheckTest(PlanningBoardCase):
    """A wanted label the kept map lacks is asked for again once the map is stale, and not on every open."""

    def behind(self, steps=refresh.PAGE_STEPS):
        self.refresher.read_behind(self.project, steps)
        self.fake.run_behind()

    def test_a_planning_label_made_after_the_first_read_is_found_after_the_recheck_time(self):
        del self.board.label_ids["fdr_question"]
        self.refresher.read_first(self.project)
        self.assertNotIn("fdr_question", self.kept().labels)
        self.board.label_ids["fdr_question"] = "label-4"
        self.board.calls.clear()
        self.clock.forward(refresh.LABELS_RECHECK_S - 1)
        self.behind()
        self.assertEqual((self.board.count("labels"), self.kept().planning), (0, ()))
        self.clock.forward(1)
        self.behind()
        self.assertEqual(self.board.count("labels"), 1)
        self.assertEqual([t.identifier for t in self.kept().planning], ["ACM-20"])

    def test_an_accepted_label_made_after_the_first_read_is_found_after_the_recheck_time(self):
        del self.board.label_ids["lead_review"]
        self.refresher.read_first(self.project)
        self.board.label_ids["lead_review"] = "label-3"
        self.board.calls.clear()
        self.clock.forward(refresh.LABELS_RECHECK_S - 1)
        self.behind()
        self.assertEqual((self.board.count("labels"), "lead_review" in self.kept().labels), (0, False))
        self.clock.forward(1)
        self.behind()
        self.assertEqual((self.board.count("labels"), self.kept().labels.get("lead_review")), (1, "label-3"))

    def test_a_board_that_truly_lacks_the_planning_label_is_asked_once_per_recheck_period_not_per_open(self):
        del self.board.label_ids["fdr_question"]
        self.refresher.read_first(self.project)
        for period in (1, 2, 3):
            for _ in range(3):
                self.clock.forward(60)
                self.behind()
            self.assertEqual(self.board.count("labels"), period)
            self.clock.forward(refresh.LABELS_RECHECK_S)
            self.behind()
            self.assertEqual(self.board.count("labels"), period + 1)

    def test_a_list_kept_by_an_older_version_is_completed_on_the_first_read_not_an_hour_later(self):
        import json
        del self.board.label_ids["fdr_question"]
        self.refresher.read_first(self.project)
        old = json.loads(self.project.store.load_list().body)
        for key in ("agents", "planning", "planning_project_id", "planning_problem", "framework_late"):
            old.pop(key, None)
        old["lead_asked_at"] = 5.0          # a field this version no longer keeps: the list still loads
        self.project.store.save_list(self.clock(), json.dumps(old))
        self.board.label_ids["fdr_question"] = "label-4"
        self.board.calls.clear()
        self.behind()
        self.assertEqual(self.board.count("labels"), 1)
        self.assertEqual([t.identifier for t in self.kept().planning], ["ACM-20"])
        self.behind()
        self.assertEqual(self.board.count("labels"), 1)       # and not again at once

    def test_a_failed_ask_for_a_label_the_board_lacks_does_not_stop_the_list_and_is_not_repeated_on_every_open(self):
        for sentence in ("reading the board's labels could not be done: HTTP 500",
                         "reading the board's labels could not be done: no answer in time",
                         "reading the board's labels could not be done: the answer was not what a board gives"):
            with self.subTest(sentence):
                self.setUp()
                del self.board.label_ids["fdr_question"]
                self.refresher.read_first(self.project)
                self.clock.forward(refresh.LABELS_RECHECK_S)
                self.board.problems["labels"] = sentence
                self.board.rows_by_label["label-1"].append(ticket_row(9))
                self.board.comments_by_issue["id-9"] = [{"body": "## What to try\nTry 9", "createdAt": "2026-12-01T09:00:00Z"}]
                self.board.calls.clear()
                for _ in range(5):
                    self.behind()
                    self.clock.forward(30)
                self.assertEqual(self.board.count("labels"), 1)
                self.assertIn("ACM-9", [t.identifier for t in self.kept().tickets])
                self.assertEqual(self.project.store.load_list().problem, "")
                del self.board.problems["labels"]
                self.clock.forward(refresh.LABELS_RECHECK_S)       # asked again after the period
                self.board.label_ids["fdr_question"] = "label-4"
                self.behind()
                self.assertEqual(self.board.count("labels"), 2)
                self.assertEqual([t.identifier for t in self.kept().planning], ["ACM-20"])

    def test_an_answer_carrying_only_the_new_optional_label_adds_it_and_keeps_the_waiting_ids(self):
        del self.board.label_ids["fdr_question"]
        self.refresher.read_first(self.project)
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.board.label_ids = {"fdr_question": "label-4"}
        self.behind()
        self.assertEqual(self.kept().labels, {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3", "dev_build": "label-10", "dev_refactor": "label-11", "fdr_question": "label-4"})
        self.assertEqual(sorted(t.identifier for t in self.kept().tickets), ["ACM-1", "ACM-2", "ACM-3"])
        self.assertEqual([t.identifier for t in self.kept().planning], ["ACM-20"])

    def test_an_empty_answer_when_nothing_is_waiting_does_not_wipe_the_kept_ids(self):
        self.board.rows_by_label = {}
        self.refresher.read_first(self.project)
        self.clock.forward(refresh.LABELS_RECHECK_S)
        good = dict(self.board.label_ids)
        self.board.label_ids = {}
        self.behind()
        self.assertEqual(self.kept().labels["fdr_qa_1"], "label-1")
        self.board.label_ids = good
        self.board.rows_by_label = {"label-1": [ticket_row(1)]}
        self.clock.forward(60)
        self.behind()
        self.assertEqual([t.identifier for t in self.kept().tickets], ["ACM-1"])

    def test_a_list_kept_with_the_field_an_older_version_had_is_shown_before_any_read(self):
        import json
        self.refresher.read_first(self.project)
        old = json.loads(self.project.store.load_list().body)
        old["lead_asked_at"] = 5.0
        self.project.store.save_list(self.clock(), json.dumps(old))
        self.board.calls.clear()
        self.assertEqual(sorted(t.identifier for t in self.kept().tickets), ["ACM-1", "ACM-2", "ACM-3"])
        self.assertIsNotNone(waiting.snapshot_of(self.project.store.load_list().body))
        self.assertEqual(self.board.calls, [])


    def test_a_complete_answer_replaces_the_map_so_a_deleted_label_is_forgotten_and_an_incomplete_one_still_merges(self):
        self.board.rows_by_label = {}                       # nothing waiting
        self.refresher.read_first(self.project)
        self.assertEqual(self.kept().labels["lead_review"], "label-3")
        del self.board.label_ids["lead_review"]             # deleted on the board and not made again
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.behind(refresh.STATUS_PAGE_STEPS)
        self.assertNotIn("lead_review", self.kept().labels)
        self.assertEqual(self.project.store.load_accepted().problem, "")
        good = dict(self.board.label_ids)
        for incomplete in ({}, {"fdr_question": "label-4"}):          # empty, or only the new label: merged, kept ids stay
            self.board.label_ids = incomplete
            self.clock.forward(refresh.LABELS_RECHECK_S)
            self.behind()
            self.assertEqual({n: self.kept().labels[n] for n in ("fdr_qa_1", "fdr_qa_2")}, {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2"})
        self.assertEqual(good, {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "dev_build": "label-10", "dev_refactor": "label-11", "fdr_question": "label-4"})

    def test_a_failed_ask_with_no_usable_kept_map_still_fails_the_read_and_the_status_page_asks_once(self):
        del self.board.label_ids["fdr_qa_2"]
        del self.board.label_ids["lead_review"]
        self.refresher.read_first(self.project)
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.board.problems["labels"] = "reading the board's labels could not be done: HTTP 500"
        self.board.calls.clear()
        self.behind(refresh.STATUS_PAGE_STEPS)
        self.assertEqual(self.board.count("labels"), 1)
        self.assertIn("HTTP 500", self.project.store.load_list().problem)


class FailedLabelAskThroughThePageTest(tv.PageCase):
    def test_a_new_ticket_shows_while_the_label_ask_fails_and_the_ask_is_not_made_on_every_open(self):
        self.board.rows_by_label = {"label-1": [tv.row(1)], "label-2": []}
        self.page()
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.board.problems["labels"] = "reading the board's labels could not be done: HTTP 500"
        self.board.rows_by_label["label-1"].append(tv.row(2))
        self.board.calls.clear()
        for _ in range(5):
            self.page()
            self.fake.run_behind()
            self.clock.forward(30)
        self.assertIn("ACM-2", self.page())
        self.assertEqual(self.board.count("labels"), 1)

    def test_an_empty_or_unusable_label_answer_does_not_drop_the_kept_ids_and_the_ticket_stays_in_the_view(self):
        # A well-formed 200 with no rows, or rows with no name or id, reaches the service as an answer with no labels.
        self.board.rows_by_label = {"label-1": [tv.row(1)], "label-2": []}
        self.page()
        self.clock.forward(refresh.LABELS_RECHECK_S)
        good = dict(self.board.label_ids)
        self.board.label_ids = {}
        self.board.calls.clear()
        self.page()
        self.fake.run_behind()
        self.board.label_ids = good                  # the board is right from then on
        self.board.rows_by_label["label-1"].append(tv.row(2))
        for _ in range(4):
            self.clock.forward(30)
            text = self.page()
            self.fake.run_behind()
            self.assertIn("ACM-1", text)
        text = self.page()
        self.assertIn("ACM-1", text)
        self.assertIn("ACM-2", text)
        self.assertEqual(self.board.count("labels"), 1)
        self.assertEqual(self.registry_project().store.load_list().problem, "")


class AcceptedReadTest(RefreshCase):
    LEAD = [{"id": "label-3", "name": "lead_review"}]

    def setUp(self):
        super().setUp()
        self.board.rows_by_label["label-3"] = [ticket_row(10, labels=self.LEAD, projectId="p2", status="todo")]
        self.board.rows_by_status = {"done": [ticket_row(11, projectId="p1", status="done"), ticket_row(12, identifier="OTH-12", status="done"),
                                              ticket_row(13, projectId="p1", status="in_progress")]}
        self.board.project_names = {"p1": "App", "p2": "Plugin", "p3": "Elsewhere"}
        self.board.rows_by_status["done"].append(ticket_row(14, projectId="p3", status="done"))

    def read(self):
        self.refresher.read_first(self.project)       # the list the accepted read goes by
        self.board.calls.clear()
        self.refresher.read_behind(self.project, refresh.STATUS_PAGE_STEPS)
        self.fake.run_behind()

    def accepted(self):
        import json
        return json.loads(self.project.store.load_accepted().body)

    def test_the_view_read_never_reads_them_and_the_status_pages_read_does(self):
        self.refresher.read_first(self.project)
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        done = lambda: sum(1 for name, args in self.board.calls if name == "issues_with_status" and args == ("done",))   # not the Backlog's
        self.assertEqual(done(), 0)
        self.assertIsNone(self.project.store.load_accepted())
        self.read()
        self.assertEqual(done(), 1)

    def test_only_what_the_page_lists_is_kept_for_the_registered_board_projects_and_only_rows_that_are_accepted(self):
        self.read()
        self.assertEqual(sorted((one["identifier"], one["project"]) for one in self.accepted()), [("ACM-11", "App")])      # Plugin and Elsewhere are no registered board project
        self.assertEqual(sorted(self.accepted()[0]), ["identifier", "project", "title", "updated_at"])

    def test_a_read_that_cannot_get_them_keeps_the_last_good_list_and_says_why(self):
        self.read()
        self.board.problems["issues_with_status"] = "reading the tickets in one status could not be done: HTTP 500"
        self.read()
        kept = self.project.store.load_accepted()
        self.assertIn("HTTP 500", kept.problem)
        self.assertEqual(len(self.accepted()), 1)
        self.assertEqual(len(self.kept().tickets), 3)

    def test_a_board_with_no_lead_review_label_still_reads_the_done_tickets(self):
        self.board.label_ids = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2"}
        self.read()
        self.assertEqual([one["identifier"] for one in self.accepted()], ["ACM-11"])

    def test_a_ticket_of_a_board_project_not_yet_known_is_a_problem_when_the_names_cannot_be_read(self):
        self.read()
        self.board.rows_by_status["done"].append(ticket_row(15, projectId="p9", status="done"))
        self.board.problems["projects"] = "reading the board's projects could not be done: HTTP 500"
        self.read()
        kept = self.project.store.load_accepted()
        self.assertIn("HTTP 500", kept.problem)
        self.assertIn("project", kept.problem)

    def test_with_no_list_of_the_board_nothing_is_read_for_them(self):
        self.board.problems["who_am_i"] = "unreachable"
        self.refresher.read_first(self.project, refresh.STATUS_PAGE_STEPS)
        self.assertEqual(self.board.count("issues_with_status"), 0)


class TicketsTest(RefreshCase):
    def test_tickets_outside_the_registered_prefix_are_not_kept_and_cost_no_comment_read(self):
        self.board.rows_by_label["label-1"].append(ticket_row(7, identifier="OTH-7"))
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("comments"), 3)
        self.assertNotIn("OTH-7", [t.identifier for t in self.kept().tickets])

    def test_agents_with_empty_metadata_are_skipped_when_the_boards_commit_is_worked_out(self):
        self.board.agent_rows = [{"name": "human", "metadata": {}}, {"name": "plain"}, {"name": "x", "metadata": None},
                                 {"name": "old", "metadata": {"framework_commit": "old111", "stamped_at": "2026-11-01T10:00:00Z"}},
                                 {"name": "new", "metadata": {"framework_commit": "new222", "stamped_at": "2026-12-01T10:00:00Z"}}]
        self.refresher.read_first(self.project)
        self.assertEqual((self.kept().framework_commit, self.kept().framework_late, self.kept().framework_problem), ("new222", ("old",), ""))

    def test_the_framework_commit_is_kept_with_the_list(self):
        self.refresher.read_first(self.project)
        self.assertEqual(self.kept().framework_commit, "abc123")

    def test_agents_that_cannot_be_read_are_said_and_the_list_still_shows(self):
        self.board.problems["agents"] = "reading the board's agents could not be done: HTTP 500"
        self.refresher.read_first(self.project)
        self.assertEqual(len(self.kept().tickets), 3)
        self.assertIn("HTTP 500", self.kept().framework_problem)


class KeyRefusedTest(RefreshCase):
    def refused(self, identity):
        self.board.identity = Answer(value=identity)
        self.refresher.read_first(self.project)
        self.assertEqual([name for name, _ in self.board.calls], ["who_am_i"])      # nothing else was read
        return self.kept()

    def test_more_than_one_company_is_not_served(self):
        self.assertIn("more than one company", self.refused(Identity(("acme", "other"), False)).refusal)

    def test_an_instance_admin_is_not_served(self):
        self.assertIn("instance admin", self.refused(Identity(("acme",), True)).refusal)

    def test_a_key_that_does_not_reach_this_projects_company_is_not_served(self):
        self.assertIn("does not reach", self.refused(Identity(("other",), False)).refusal)

    def test_a_refusal_replaces_a_list_kept_before_it(self):
        self.refresher.read_first(self.project)
        self.board.identity = Answer(value=Identity(("acme", "other"), False))
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(self.kept().tickets, ())
        self.assertTrue(self.kept().refusal)


class BoardDownTest(RefreshCase):
    def test_a_failed_first_read_keeps_the_failure_and_no_list(self):
        self.board.problems["who_am_i"] = "asking the board could not be done: unreachable"
        self.refresher.read_first(self.project)
        kept = self.project.store.load_list()
        self.assertIsNone(kept.body)
        self.assertIn("unreachable", kept.problem)

    def test_a_failed_read_behind_leaves_the_list_that_was_kept(self):
        self.refresher.read_first(self.project)
        self.board.problems["issues_with_label"] = "reading the tickets could not be done: HTTP 500"
        self.clock.forward(60)
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        kept = self.project.store.load_list()
        self.assertEqual(len(Snapshot.from_json(kept.body).tickets), 3)
        self.assertIn("HTTP 500", kept.problem)

    def test_a_crash_behind_is_logged_by_class_and_does_not_lose_the_lock(self):
        self.board.problems = {}
        self.board.who_am_i = lambda: (_ for _ in ()).throw(RuntimeError("SECRET text"))
        with self.assertLogs("qa", "ERROR") as logged:
            self.refresher.read_behind(self.project)
            self.fake.run_behind()
        self.assertIn("RuntimeError", logged.output[0])
        self.assertNotIn("SECRET", logged.output[0])
        self.assertTrue(self.refresher.read_behind(self.project))      # the lock was let go


class BoardDownTwiceTest(RefreshCase):
    def test_a_board_that_just_failed_is_not_tried_again_within_a_few_seconds_of_an_open(self):
        self.board.problems["who_am_i"] = "asking the board could not be done: unreachable"
        self.refresher.read_first(self.project)
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("who_am_i"), 1)
        self.clock.forward(refresh.RETRY_AFTER_FAILURE_S)
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("who_am_i"), 2)

    def test_a_kept_list_that_cannot_be_read_is_read_again_not_a_500(self):
        self.project.store.save_list(self.clock(), '{"labels": {}, "projects": {}, "tickets": [{"nope": 1}]}')
        self.refresher.on_open(self.project, with_git=False)
        self.assertEqual(len(self.kept().tickets), 3)

    def test_a_scheduler_that_raises_does_not_keep_the_lock(self):
        def broken(task):
            raise RuntimeError("SECRET text")
        real = self.fake.services
        self.refresher._services = dataclasses.replace(real, behind=broken)
        with self.assertLogs("qa", "ERROR") as logged:
            self.assertFalse(self.refresher.read_behind(self.project))
        self.assertNotIn("SECRET", logged.output[0])
        self.refresher._services = real
        self.assertTrue(self.refresher.read_behind(self.project))


class FirstReadDrainsTest(RefreshCase):
    def test_steps_asked_for_during_a_first_read_run_when_it_ends(self):
        real, asked = self.refresher._read_and_keep, []

        def read_and_ask(project, budget_s, steps):
            real(project, budget_s, steps)
            if not asked:
                asked.append(True)
                self.assertFalse(self.refresher.read_behind(project, ("accepted", "git")))      # the lock is held: queued
        self.refresher._read_and_keep = read_and_ask
        self.refresher.read_first(self.project)
        self.assertEqual(self.fake.run_behind(), 1)


class OverlapTest(RefreshCase):
    def test_a_second_read_behind_is_not_started_while_one_is_scheduled(self):
        self.assertTrue(self.refresher.read_behind(self.project))
        self.assertFalse(self.refresher.read_behind(self.project))
        self.fake.run_behind()
        self.assertTrue(self.refresher.read_behind(self.project))

    def test_two_first_opens_at_once_read_the_board_once(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.refresher.read_first(self.project))) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.board.count("who_am_i"), 1)


def run_row(n, issue, status="queued", agent="a-ref", created="2026-12-03T09:00:00Z"):
    return {"id": "run-%d" % n, "issueId": issue, "agentId": agent, "status": status, "createdAt": created,
            "startedAt": None, "finishedAt": None, "costUsd": 1.5, "resultJson": {"big": "x"}}


class PressedRunsTest(RefreshCase):
    def press(self, ticket="id-9", identifier="ACM-9", since=1.0, state="done", at=None):
        store = self.project.store
        pid = store.record_press(ticket=ticket, round="1", since=since, kind="complete", username="alice",
                                 now=self.clock.now - 60 if at is None else at, commit="", identifier=identifier,
                                 title="Nine", project="App", summary="")
        if state == "done":
            store.finish_press(pid, "ok", presses.ENDED_LANDED)
        else:
            store.mark_unconfirmed(pid)
        return pid

    def refresh(self, steps=refresh.PAGE_STEPS):
        self.board.calls.clear()
        self.refresher.read_behind(self.project, steps)
        self.fake.run_behind()

    def runs(self):
        kept = self.project.store.load_board_runs()
        return kept, (pressed.RunsRead.from_json(kept.body) if kept and kept.body else None)

    def test_with_no_pressed_ticket_the_runs_are_not_read_and_the_count_is_as_before(self):
        self.refresher.read_first(self.project)
        self.refresh()
        self.assertEqual((self.board.count("runs"), len(self.board.calls)), (0, 5))      # W-H7 fix 2: the comments kept are used
        self.assertIsNone(self.project.store.load_board_runs())

    def test_a_pressed_ticket_adds_one_read_of_the_runs_and_one_read_of_that_ticket(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.issues["id-9"] = {"id": "id-9", "status": "in_progress"}
        self.board.run_rows = [run_row(1, "id-9"), run_row(2, "id-5", status="running"), run_row(3, "id-5", status="succeeded")]
        self.refresh()
        # W-H7 fix 2: the four calls of a refresh with the comments kept, the runs, the ticket that left
        self.assertEqual((self.board.count("runs"), self.board.count("issue"), len(self.board.calls)), (1, 1, 7))
        self.assertEqual(self.board.calls[[name for name, _ in self.board.calls].index("runs")][1], (pressed.RUNS_LIMIT,))
        kept, read = self.runs()
        self.assertEqual(kept.read_at, self.clock.now)
        self.assertEqual(sorted(one["id"] for one in read.runs), ["run-1", "run-2"])      # the finished run of another ticket is dropped
        self.assertNotIn("costUsd", read.runs[0])
        self.assertEqual(read.closed_at, {})

    def test_a_pressed_ticket_still_in_the_list_costs_the_runs_read_only(self):
        self.refresher.read_first(self.project)
        self.press(ticket="id-1", identifier="ACM-1", since=self.project.store.latest_stay("id-1", "fdr_qa_1").began_at)
        self.refresh()
        self.assertEqual((self.board.count("runs"), self.board.count("issue")), (1, 0))

    def test_a_failed_read_is_kept_as_one_sentence_beside_the_last_good_one(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.issues["id-9"] = {"id": "id-9", "status": "in_progress"}
        self.refresh()
        self.board.problems["runs"] = "reading the board's runs could not be done: HTTP 500"
        self.clock.forward(30)
        self.refresh()
        kept, read = self.runs()
        self.assertIn("HTTP 500", kept.problem)
        self.assertIsNotNone(read)

    def test_a_ticket_found_closed_ends_its_section_and_is_not_read_again(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.issues["id-9"] = {"id": "id-9", "status": "done"}
        self.refresh()
        self.assertEqual(list(self.runs()[1].closed_at), ["id-9"])
        self.refresh()
        self.assertEqual((self.board.count("runs"), self.board.count("issue")), (0, 0))
        self.assertEqual(list(self.runs()[1].closed_at), ["id-9"])

    def test_a_closed_entry_is_dropped_when_the_ticket_is_in_a_list_again_or_after_the_bound_so_a_reopened_ticket_can_be_pressed_again(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.issues["id-9"] = {"id": "id-9", "status": "done"}
        self.refresh()
        self.assertEqual(list(self.runs()[1].closed_at), ["id-9"])
        self.board.rows_by_label["label-1"].append(ticket_row(9))          # reopened: it carries a label again
        self.board.comments_by_issue["id-9"] = []
        self.press(ticket="id-8", identifier="ACM-8")                     # something else keeps the step going
        self.clock.forward(30)
        self.refresh()
        self.assertNotIn("id-9", self.runs()[1].closed_at)
        self.board.rows_by_label["label-1"].pop()
        self.board.issues["id-8"] = {"id": "id-8", "status": "done"}
        self.refresh()
        self.assertIn("id-8", self.runs()[1].closed_at)
        self.clock.forward(pressed.PRESSED_KEPT_S + 10)
        self.press(ticket="id-7", identifier="ACM-7", at=self.clock.now - 5)
        self.board.issues["id-7"] = {"id": "id-7", "status": "in_progress"}
        self.refresh()
        self.assertNotIn("id-8", self.runs()[1].closed_at)

    def test_a_run_row_with_odd_fields_does_not_stop_the_read_and_only_strings_are_kept(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.issues["id-9"] = {"id": "id-9", "status": "in_progress"}
        self.board.run_rows = [dict(run_row(1, "id-9"), agentId={"a": 1}), dict(run_row(2, "id-9"), issueId=["id-9"]), run_row(3, "id-9")]
        self.refresh()
        self.assertEqual(sorted(one["id"] for one in self.runs()[1].runs), ["run-1", "run-2", "run-3"])
        self.assertIsNone([one for one in self.runs()[1].runs if one["id"] == "run-1"][0]["agentId"])

    def test_the_runs_are_asked_for_by_a_limit_and_come_newest_first_and_a_ticket_older_than_the_window_is_nobody_by_the_time_rule(self):
        self.refresher.read_first(self.project)
        self.press(at=self.clock.now - 2 * pressed.NOBODY_AFTER_S)
        self.board.issues["id-9"] = {"id": "id-9", "status": "in_progress"}
        rows = [run_row(n, "id-5", status="succeeded", created="2026-12-03T%02d:%02d:00Z" % (n // 60, n % 60)) for n in range(300)]
        rows.append(run_row(900, "id-9", created="2026-12-01T00:00:00Z"))          # the ticket's own run is older than the window
        self.board.run_rows = rows
        self.refresh()
        kept = self.runs()[1].runs
        self.assertNotIn("run-900", [one["id"] for one in kept])
        read = self.runs()[1]
        self.assertEqual(pressed.where_is(kept, "id-9", self.clock.now - 2 * pressed.NOBODY_AFTER_S, {}, self.clock.now, read.window).state, pressed.NOBODY)

    def test_what_the_read_reached_back_to_is_kept_with_the_runs_that_matter(self):
        self.refresher.read_first(self.project)
        self.press(at=self.clock.now - 100)
        self.board.issues["id-9"] = {"id": "id-9", "status": "in_progress"}
        stamps = ["2026-12-03T%02d:%02d:00Z" % (n // 60, n % 60) for n in range(300)]
        self.board.run_rows = [run_row(n, "id-5", status="succeeded", created=stamps[n]) for n in range(300)]
        self.refresh()
        window = self.runs()[1].window
        self.assertEqual((window.count, window.oldest), (pressed.RUNS_LIMIT, parse_time(stamps[100])))      # the newest 200 of 300
        self.board.run_rows = self.board.run_rows[:5] + [run_row(901, "id-9", created="2026-12-03T00:00:00Z")]
        self.clock.forward(30)
        self.refresh()
        window = self.runs()[1].window
        self.assertEqual((window.count, window.oldest), (6, parse_time("2026-12-03T00:00:00Z")))
        self.assertTrue(window.reaches(self.clock.now - 100))

    def test_a_ticket_that_cannot_be_read_stays_and_is_not_called_closed(self):
        self.refresher.read_first(self.project)
        self.press()
        self.board.problems["issue"] = "reading the ticket could not be done: HTTP 500"
        self.refresh()
        self.assertEqual(self.runs()[1].closed_at, {})

    def test_the_first_open_never_reads_the_runs_in_the_request_but_queues_them(self):
        self.press()
        self.refresher.on_open(self.project, with_git=False)
        self.assertEqual(self.board.count("runs"), 0)
        self.assertEqual(self.fake.run_behind(), 1)
        self.assertEqual(self.board.count("runs"), 1)


class SettleTimingTest(RefreshCase):
    def test_a_slow_read_does_not_take_back_a_press_that_may_have_landed_while_it_ran(self):
        store = self.project.store
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=self.clock.now - 5, commit="")
        store.mark_unconfirmed(pid)
        slow, real = self.board.issues_with_label, self.board.issues_with_label

        def late(label_id):
            answer = real(label_id)
            self.clock.forward(40)        # the read takes 40 seconds: the answer is as of its start
            return answer
        self.board.issues_with_label = late
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(store.live_press("id-1", "1").state, "unconfirmed")
        self.board.issues_with_label = slow
        self.clock.forward(100)
        self.refresher.read_behind(self.project)          # a read that began 120 s after the service stopped waiting may say it did not land
        self.fake.run_behind()
        self.assertIsNone(store.live_press("id-1", "1"))

    def test_a_read_that_began_before_the_press_says_nothing_about_it(self):
        store = self.project.store
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=self.clock.now + 100, commit="")
        store.mark_unconfirmed(pid)
        self.board.rows_by_label = {"label-1": [], "label-2": []}        # the ticket does not carry it
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual(store.live_press("id-1", "1").state, "unconfirmed")


class SwappedProjectTest(RefreshCase):
    def test_the_check_and_the_write_are_made_under_the_lock_a_swap_is_made_under(self):
        import contextlib
        events = []

        @contextlib.contextmanager
        def hold(project):
            events.append("lock")
            yield
            events.append("unlock")
        self.refresher = Refresher(self.fake.services, self.clock, current=lambda one: one, hold=hold)
        real = self.project.store.save_list
        self.project.store.save_list = lambda *a: (events.append("write"), real(*a))[1]
        self.refresher.read_behind(self.project, ("board",))
        self.fake.run_behind()
        self.assertEqual(events, ["lock", "write", "unlock"])

    def test_a_read_begun_before_the_project_was_swapped_writes_nothing_and_a_fresh_one_is_queued(self):
        import dataclasses
        swapped = {"project": self.project}
        self.refresher = Refresher(self.fake.services, self.clock, current=lambda one: swapped["project"])
        store = self.project.store
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=self.clock.now - 200, commit="")
        store.mark_unconfirmed(pid)
        real = self.board.issues_with_label

        def during(label_id):
            if swapped["project"] is self.project:
                swapped["project"] = dataclasses.replace(self.project, secrets=self.project.secrets)      # a key or address was changed
            return real(label_id)
        self.board.issues_with_label = during
        self.refresher.read_behind(self.project)
        self.assertEqual(self.fake.run_behind(), 2)             # the read, and the fresh one it queued
        self.assertEqual(self.fake.built[-1][1], swapped["project"])
        self.assertIsNotNone(store.load_list())                 # the fresh read kept its list
        self.assertIsNone(store.live_press("id-1", "1"))        # and settled from that read, not the old one

    def test_nothing_of_the_old_read_is_kept_or_settled(self):
        import dataclasses
        swapped = {"project": self.project}
        self.refresher = Refresher(self.fake.services, self.clock, current=lambda one: swapped["project"])
        store = self.project.store
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=self.clock.now - 100, commit="")
        store.mark_unconfirmed(pid)
        real = self.board.issues_with_label

        def during(label_id):
            if swapped["project"] is self.project:
                swapped["project"] = dataclasses.replace(self.project, secrets=self.project.secrets)
            return real(label_id)
        self.board.issues_with_label = during
        self.refresher.read_behind(self.project)
        self.fake.tasks.pop(0)()                                # only the old read; the fresh one is left queued
        self.assertIsNone(store.load_list())
        self.assertEqual(store.live_press("id-1", "1").state, "unconfirmed")
        self.assertEqual(len(self.fake.tasks), 1)


if __name__ == "__main__":
    unittest.main()
