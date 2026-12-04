"""W-H9: the rules of "Rundowns to read", alone: which rows are a closed ticket's rundown to read, which comment is the rundown,
the order, what a stay is, and what the one press sends. No request, no file, no clock."""
import unittest

from qa import presses, rundowns

RV = {"id": "label-7", "name": "fdr_review_pending"}
OTHER = {"id": "label-9", "name": "other"}


def closed(n, labels=(RV, OTHER), **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "labels": list(labels),
            "labelIds": [one["id"] for one in labels], "status": "done", "projectId": "p1", "updatedAt": "2026-12-02T10:00:00Z"}
    data.update(extra)
    return data


class SelectTest(unittest.TestCase):
    def test_a_row_is_one_when_it_is_closed_carries_the_label_and_is_this_boards(self):
        rows = [closed(1), closed(2, status="in_progress"), closed(3, labels=(OTHER,)), closed(4, identifier="ZZZ-4"),
                closed(1), closed(5, id=""), closed(6, status="cancelled")]
        self.assertEqual([row["id"] for row in rundowns.select(rows, "ACM", "label-7")], ["id-1"])

    def test_the_label_is_known_by_its_id_when_the_row_names_none(self):
        row = closed(1, labels=())
        row["labelIds"] = ["label-7"]
        self.assertEqual(len(rundowns.select([row], "ACM", "label-7")), 1)
        self.assertEqual(rundowns.select([row], "ACM", "label-other"), [])


class TextTest(unittest.TestCase):
    def test_the_rundown_is_the_newest_live_comment_an_agent_wrote(self):
        listed = [{"body": "an older agent note", "createdAt": "2026-12-02T08:00:00Z", "authorType": "agent"},
                  {"body": "## Rundown\nthe one", "createdAt": "2026-12-02T09:00:00Z", "authorAgentId": "a-lead"},
                  {"body": "QA notes\n> a person's", "createdAt": "2026-12-02T09:30:00Z", "authorType": "user"},
                  {"body": "deleted later", "createdAt": "2026-12-02T09:45:00Z", "authorType": "agent", "deletedAt": "2026-12-02T09:50:00Z"}]
        self.assertEqual(rundowns.rundown_text(listed), "## Rundown\nthe one")
        self.assertEqual(rundowns.rundown_text([listed[2]]), "")

    def test_a_secret_is_taken_out_before_the_text_is_cut_and_the_lines_are_kept(self):
        secret = "s3cret-value-of-the-project"
        text = rundowns.kept_text("line one\n\n" + secret + "\n- a list", [secret])
        self.assertNotIn(secret, text)
        self.assertIn("line one\n\n[removed]\n- a list", text)
        long = rundowns.kept_text("x" * (rundowns.TEXT_MAX + 50), [])
        self.assertEqual(len(long), rundowns.TEXT_MAX + len(rundowns.CUT_MARK))
        self.assertTrue(long.endswith(rundowns.CUT_MARK))


class OrderAndStayTest(unittest.TestCase):
    def test_newest_closed_first_by_completed_at_else_updated_at(self):
        self.assertEqual(rundowns.closed_at(closed(1, completedAt="2026-12-03T10:00:00Z")), rundowns.parse_time("2026-12-03T10:00:00Z"))
        self.assertEqual(rundowns.closed_at(closed(1)), rundowns.parse_time("2026-12-02T10:00:00Z"))
        found = [rundowns.Rundown(id="a", identifier="ACM-1", title="", closed_at=1.0, first_seen=5.0),
                 rundowns.Rundown(id="b", identifier="ACM-2", title="", closed_at=3.0, first_seen=5.0),
                 rundowns.Rundown(id="c", identifier="ACM-3", title="", closed_at=None, first_seen=5.0)]
        self.assertEqual([one.id for one in rundowns.ordered(found)], ["b", "a", "c"])

    def test_a_stay_is_the_services_first_sighting_and_a_press_of_an_earlier_one_does_not_stand_for_a_later(self):
        kept = rundowns.Rundown(id="a", identifier="ACM-1", title="", first_seen=100.0)
        self.assertEqual(rundowns.first_seen(kept, 500.0), 100.0)
        self.assertEqual(rundowns.first_seen(None, 500.0), 500.0)
        press = type("P", (), {"since": 100.0})()
        self.assertFalse(rundowns.new_stay(press, 100.0))
        self.assertTrue(rundowns.new_stay(press, 500.0))

    def test_the_kept_list_reads_back_and_a_list_it_cannot_read_is_none(self):
        found = (rundowns.Rundown(id="a", identifier="ACM-1", title="T", project_id="p1", project="App", closed_at=1.0, first_seen=2.0,
                                  text="t", problem=""),)
        self.assertEqual(rundowns.from_json(rundowns.to_json(found)), found)
        self.assertIsNone(rundowns.from_json("not json"))
        self.assertEqual(rundowns.key_of("ACM-1"), "r-ACM-1")


class PressTest(unittest.TestCase):
    def test_rundown_read_removes_the_one_label_and_sends_nothing_else(self):
        plan = presses.decide("rundown", closed(1), {}, {}, ["a draft"], "alice", [("app", "abc")])
        self.assertTrue(plan.ok, plan.problem)
        self.assertEqual(plan.value.label_ids, ("label-9",))
        self.assertEqual((plan.value.comment, plan.value.assignee, plan.value.status), ("", "", ""))

    def test_the_labels_are_those_of_the_fresh_row_so_one_added_meanwhile_is_kept(self):
        row = closed(1, labels=(RV, OTHER, {"id": "label-new", "name": "added meanwhile"}))
        self.assertEqual(presses.decide("rundown", row, {}, {}, [], "alice", []).value.label_ids, ("label-9", "label-new"))

    def test_a_ticket_without_the_label_or_no_longer_closed_is_refused_in_one_sentence(self):
        lost = presses.decide("rundown", closed(1, labels=(OTHER,)), {}, {}, [], "alice", [])
        self.assertIn("does not carry fdr_review_pending", lost.problem)
        reopened = presses.decide("rundown", closed(1, status="in_progress"), {}, {}, [], "alice", [])
        self.assertIn("no longer closed", reopened.problem)
        self.assertIn("Nothing was sent", reopened.problem)

    def test_the_existing_kinds_still_send_their_comment_status_and_assignee(self):
        row = dict(closed(1, labels=({"id": "label-1", "name": "fdr_qa_1"},)), status="blocked")
        plan = presses.decide("complete", row, {}, {"FW_Refactor_Developer": "a-ref"}, [], "alice", [("app", "abc")]).value
        self.assertEqual((plan.assignee, plan.status), ("a-ref", "in_progress"))
        self.assertTrue(plan.comment.startswith("QA complete"))


if __name__ == "__main__":
    unittest.main()
