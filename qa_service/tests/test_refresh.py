import threading
import unittest

import helpers
from qa import refresh, waiting
from qa.answer import Answer
from qa.board import Identity
from qa.fakes.services import FakeServices
from qa.refresh import Refresher
from qa.waiting import Snapshot

L1, L2 = {"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-2", "name": "fdr_qa_2"}


def ticket_row(n, labels=(L1,), **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "labels": list(labels),
            "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1"}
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
    def test_a_cold_read_of_three_tickets_is_nine_calls_and_a_warm_one_is_seven(self):
        self.refresher.read_first(self.project)
        self.assertEqual({m: self.board.count(m) for m in ("who_am_i", "labels", "issues_with_label", "comments", "projects", "agents")},
                         {"who_am_i": 1, "labels": 1, "issues_with_label": 2, "comments": 3, "projects": 1, "agents": 1})
        self.assertEqual(len(self.board.calls), 9)
        self.assertEqual(sorted(t.identifier for t in self.kept().tickets), ["ACM-1", "ACM-2", "ACM-3"])
        self.board.calls.clear()
        self.assertTrue(self.refresher.read_behind(self.project))
        self.assertEqual(self.fake.run_behind(), 1)
        self.assertEqual(len(self.board.calls), 7)       # the label ids and the project names come from the store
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
        self.refresher.read_behind(self.project)
        self.fake.run_behind()
        self.assertEqual([t.identifier for t in self.kept().tickets], ["ACM-1"])
        self.assertEqual(self.kept().labels["fdr_qa_1"], "label-9")


class TicketsTest(RefreshCase):
    def test_tickets_outside_the_registered_prefix_are_not_kept_and_cost_no_comment_read(self):
        self.board.rows_by_label["label-1"].append(ticket_row(7, identifier="OTH-7"))
        self.refresher.read_first(self.project)
        self.assertEqual(self.board.count("comments"), 3)
        self.assertNotIn("OTH-7", [t.identifier for t in self.kept().tickets])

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


if __name__ == "__main__":
    unittest.main()
