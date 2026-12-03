import unittest

import helpers  # noqa: F401
from qa import accepted, waiting
from qa.waiting import Accepted, parse_time

DEPLOYED = parse_time("2026-12-01T12:00:00Z")


def row(n, updated="2026-12-02T10:00:00Z", project="p1", **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "projectId": project, "updatedAt": updated,
            "status": "done", "labels": []}
    data.update(extra)
    return data


NAMES = {"p1": "App", "p2": "Plugin"}


LEAD = [{"id": "l3", "name": "lead_review"}]


class CandidatesTest(unittest.TestCase):
    def test_a_row_is_kept_only_if_its_own_status_is_done_or_its_own_labels_include_lead_review(self):
        # The board may ignore a filter that was asked for: every row is checked, whichever answer it came in.
        rows = [row(1, status="in_progress"), row(2, status="todo", labels=LEAD), row(3, status="done"), row(4, status="blocked", labels=[{"name": "fdr_qa_1"}]),
                row(5, status=None), {k: v for k, v in row(6).items() if k not in ("status", "labels")}]
        found = accepted.candidates(rows[:3], rows[3:], "ACM", NAMES)
        self.assertEqual(sorted(one.identifier for one in found), ["ACM-2", "ACM-3"])

    def test_only_tickets_of_a_wanted_board_project_are_kept(self):
        found = accepted.candidates([row(1), row(2, project="p2"), row(3, project="p9")], [], "ACM", NAMES, wanted_projects={"Plugin"})
        self.assertEqual([one.identifier for one in found], ["ACM-2"])

    def test_what_is_kept_is_only_what_the_page_lists(self):
        one, = accepted.candidates([row(1)], [], "ACM", NAMES)
        self.assertEqual(sorted(one.__dict__), ["identifier", "project", "title", "updated_at"])

    def test_a_ticket_with_the_label_or_the_status_is_a_candidate_once(self):
        found = accepted.candidates([row(1, labels=LEAD), row(2)], [row(2), row(3)], "ACM", NAMES)
        self.assertEqual(sorted(one.identifier for one in found), ["ACM-1", "ACM-2", "ACM-3"])

    def test_a_ticket_outside_the_registered_prefix_or_without_an_id_is_not_one(self):
        found = accepted.candidates([row(1, identifier="OTH-1"), row(2, id=""), row(3, identifier="")], [], "ACM", NAMES)
        self.assertEqual(found, ())

    def test_the_project_name_and_the_time_are_kept_as_read(self):
        one, = accepted.candidates([row(1, project="p2")], [], "ACM", NAMES)
        self.assertEqual((one.project, one.updated_at, one.title), ("Plugin", parse_time("2026-12-02T10:00:00Z"), "Ticket 1"))
        unknown, = accepted.candidates([row(1, project="p9", updatedAt="soon")], [], "ACM", NAMES)
        self.assertEqual((unknown.project, unknown.updated_at), ("", None))


class WaitingForReleaseTest(unittest.TestCase):
    """The rule: in the app's board project, with `lead_review` or status `done`, last changed after the live
    build's deployed_at. With no live status, every such ticket counts."""

    def candidates(self):
        return accepted.candidates(
            [row(1, updated="2026-12-02T10:00:00Z"), row(2, updated="2026-11-30T10:00:00Z"), row(3, project="p2", updated="2026-12-02T10:00:00Z"),
             row(4, updated="soon")], [], "ACM", NAMES)

    def test_only_tickets_of_the_apps_board_project_changed_after_the_live_deploy(self):
        waiting_, undated = accepted.waiting_for_release(self.candidates(), "App", DEPLOYED)
        self.assertEqual([one.identifier for one in waiting_], ["ACM-1"])
        self.assertEqual([one.identifier for one in undated], ["ACM-4"])      # said, not guessed at

    def test_with_no_live_status_every_such_ticket_counts(self):
        waiting_, undated = accepted.waiting_for_release(self.candidates(), "App", None)
        self.assertEqual(sorted(one.identifier for one in waiting_), ["ACM-1", "ACM-2", "ACM-4"])
        self.assertEqual(undated, [])

    def test_another_apps_board_project_gets_its_own_tickets(self):
        self.assertEqual([one.identifier for one in accepted.waiting_for_release(self.candidates(), "Plugin", DEPLOYED)[0]], ["ACM-3"])
        self.assertEqual(accepted.waiting_for_release(self.candidates(), "Nothing", DEPLOYED), ([], []))

    def test_a_ticket_changed_at_the_moment_of_the_deploy_is_not_after_it(self):
        one = Accepted("ACM-1", "t", "App", DEPLOYED)
        self.assertEqual(accepted.waiting_for_release([one], "App", DEPLOYED), ([], []))

    def test_the_longest_waiting_come_first(self):
        found = [Accepted("ACM-2", "t", "App", DEPLOYED + 20), Accepted("ACM-1", "t", "App", DEPLOYED + 10)]
        self.assertEqual([one.identifier for one in accepted.waiting_for_release(found, "App", DEPLOYED)[0]], ["ACM-1", "ACM-2"])


class SnapshotTest(unittest.TestCase):
    def test_what_is_kept_comes_back_whole_and_an_older_kept_list_still_reads(self):
        snap = waiting.Snapshot(labels={}, projects={}, labels_at=7.0)
        self.assertEqual(waiting.Snapshot.from_json(snap.to_json()), snap)
        older = '{"labels": {}, "projects": {}, "tickets": [], "unreadable": 0, "framework_commit": "", "framework_problem": "", "refusal": ""}'
        self.assertEqual(waiting.Snapshot.from_json(older).labels_at, 0.0)

    def test_a_kept_list_in_a_format_this_code_does_not_know_is_no_list(self):
        for body in ("{", "[]", "null", '{"labels": {}}', '{"labels": {}, "projects": {}, "tickets": [{"nope": 1}]}',
                     '{"labels": {}, "projects": {}, "tickets": [], "surprise": 1}'):
            self.assertIsNone(waiting.snapshot_of(body), body)
        self.assertIsNone(waiting.snapshot_of(None))
        self.assertIsNotNone(waiting.snapshot_of(waiting.Snapshot(labels={}, projects={}).to_json()))


if __name__ == "__main__":
    unittest.main()
