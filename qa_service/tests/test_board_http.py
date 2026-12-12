import json
import unittest

import helpers
from qa.answer import Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.transport import Reply, TransportError

KEY = helpers.SECRET_VALUES["board_key"]
BASE = "https://board.example.test"


def ok(value):
    return Reply(200, json.dumps(value))


class BoardHttpTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.deadline = Deadline(10, self.clock)
        self.board = HttpBoard(BASE + "/api/", "acme", KEY, self.transport, self.deadline, 5, [KEY])

    def url(self, path):
        return BASE + "/api/" + path

    def test_the_paths_are_the_boards_and_the_key_is_only_in_a_header(self):
        t = self.transport
        t.replies[self.url("cli-auth/me")] = ok({"companyIds": ["acme"], "isInstanceAdmin": False})
        t.replies[self.url("companies/acme/labels")] = ok([{"id": "l1", "name": "fdr_qa_1"}, {"id": "l2", "name": " fdr_qa_2 "}, "junk"])
        t.replies[self.url("companies/acme/projects")] = ok([{"id": "p1", "name": "App"}])
        t.replies[self.url("companies/acme/agents")] = ok([{"name": "a", "metadata": {"framework_commit": "x"}}])
        t.replies[self.url("companies/acme/issues?labelId=l%2F1")] = ok([{"id": "i1"}])
        t.replies[self.url("companies/acme/issues?status=done")] = ok([{"id": "i2"}, "junk"])
        t.replies[self.url("issues/i1/comments?limit=20")] = ok([{"body": "b"}])
        self.assertEqual(self.board.who_am_i().value.company_ids, ("acme",))
        self.assertEqual(self.board.labels().value, {"fdr_qa_1": "l1", "fdr_qa_2": "l2"})
        self.assertEqual(self.board.projects().value, {"p1": "App"})
        self.assertEqual(self.board.agents().value[0]["name"], "a")
        self.assertEqual(self.board.issues_with_label("l/1").value, [{"id": "i1"}])
        self.assertEqual(self.board.issues_with_status("done").value, [{"id": "i2"}])
        self.assertEqual(self.board.comments("i1", newest=20).value, [{"body": "b"}])
        for url, headers, _ in t.calls:
            self.assertEqual(headers["Authorization"], "Bearer " + KEY)
            self.assertNotIn(KEY, url)

    def test_the_runs_are_one_read_scoped_to_the_company_with_a_limit(self):
        self.transport.replies[self.url("companies/acme/heartbeat-runs?limit=200")] = ok([{"id": "r1", "status": "queued"}, "junk"])
        self.assertEqual(self.board.runs(200).value, [{"id": "r1", "status": "queued"}])
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual(self.transport.calls[0][1]["Authorization"], "Bearer " + KEY)

    def test_a_runs_read_that_fails_is_one_sentence(self):
        self.transport.replies[self.url("companies/acme/heartbeat-runs?limit=5")] = Reply(500, "boom")
        answer = self.board.runs(5)
        self.assertFalse(answer.ok)
        self.assertNotIn(KEY, answer.problem)

    def test_a_status_is_quoted_into_the_query(self):
        self.transport.replies[self.url("companies/acme/issues?status=in%26x")] = ok([])
        self.assertTrue(self.board.issues_with_status("in&x").ok)

    def test_an_answer_that_does_not_say_what_the_key_is_is_a_sentence_not_a_guess(self):
        for body in ({"companyIds": ["acme"]}, {"isInstanceAdmin": False}, {"companyIds": "acme", "isInstanceAdmin": False}):
            self.transport.replies[self.url("cli-auth/me")] = ok(body)
            answer = self.board.who_am_i()
            self.assertFalse(answer.ok, body)
            self.assertIn("did not say", answer.problem)

    def test_every_way_to_fail_is_one_sentence_with_no_key_in_it(self):
        path = self.url("companies/acme/projects")
        cases = {"HTTP 403": Reply(403, "denied " + KEY), "HTTP 404": Reply(404, ""), "HTTP 502": Reply(502, ""),
                 "empty": Reply(200, "  "), "not JSON": Reply(200, "<html>"), "not a list": ok({"a": 1}),
                 "larger": Reply(200, "[" + " " * 4_100_000 + "]"),
                 "within 5 seconds": TransportError(True, "timeout"), "ConnectionRefusedError": TransportError(False, "ConnectionRefusedError")}
        for expected, canned in cases.items():
            self.transport.replies[path] = canned
            answer = self.board.projects()
            self.assertFalse(answer.ok, expected)
            self.assertIn(expected, answer.problem)
            self.assertNotIn(KEY, answer.problem)
            self.assertNotIn(BASE, answer.problem)

    def test_a_deeply_nested_answer_is_not_json_and_not_an_exception(self):
        self.transport.replies[self.url("companies/acme/projects")] = Reply(200, "[" * 100000)
        self.assertIn("not JSON", self.board.projects().problem)

    def test_a_spent_budget_sends_nothing(self):
        self.clock.forward(11)
        answer = self.board.labels()
        self.assertFalse(answer.ok)
        self.assertEqual(self.transport.calls, [])

    def test_a_read_is_given_no_more_than_what_the_budget_has_left(self):
        self.transport.replies[self.url("companies/acme/labels")] = ok([])
        self.clock.forward(8)
        self.board.labels()
        self.assertEqual(self.transport.calls[0][2], 2)


class BoardWritesTest(unittest.TestCase):
    setUp = BoardHttpTest.setUp
    url = BoardHttpTest.url

    def sent(self):
        method, url, headers, body, _ = self.transport.writes[-1]
        return method, url, headers, json.loads(body)

    def test_a_comment_is_a_post_of_its_body_to_the_ticket_s_comments(self):
        self.transport.write_replies[("POST", self.url("issues/i%201/comments"))] = Reply(201, json.dumps({"id": "c1"}))
        answer = self.board.add_comment("i 1", "hello")
        self.assertTrue(answer.ok)
        method, url, headers, body = self.sent()
        self.assertEqual((method, url, body), ("POST", self.url("issues/i%201/comments"), {"body": "hello"}))
        self.assertEqual(headers["Authorization"], "Bearer " + KEY)
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_an_update_is_one_patch_with_the_comment_and_only_the_fields_given(self):
        self.transport.write_replies[("PATCH", self.url("issues/i1"))] = ok({"id": "i1"})
        self.board.update_issue("i1", comment="c", label_ids=["a", "b"], assignee_agent_id="ag", status="in_progress")
        self.assertEqual(self.sent()[3], {"comment": "c", "labelIds": ["a", "b"], "assigneeAgentId": "ag", "status": "in_progress"})
        self.board.update_issue("i1", comment="c", label_ids=[], assignee_agent_id="ag", status="in_progress")
        self.assertEqual(self.sent()[3], {"comment": "c", "labelIds": [], "assigneeAgentId": "ag", "status": "in_progress"})
        self.assertEqual(len(self.transport.writes), 2)

    def test_a_hand_over_clears_the_person_with_a_null_in_the_same_patch(self):
        # W-J22: a ticket has one assignee; a press that hands an In Review ticket to an agent clears the person in the same update.
        self.transport.write_replies[("PATCH", self.url("issues/i1"))] = ok({"id": "i1"})
        self.board.update_issue("i1", comment="c", label_ids=["a"], assignee_agent_id="ag", status="in_progress", clear_user=True)
        self.assertEqual(self.sent()[3], {"comment": "c", "labelIds": ["a"], "assigneeAgentId": "ag", "assigneeUserId": None,
                                          "status": "in_progress"})
        self.assertIn('"assigneeUserId": null', json.dumps(self.sent()[3]))

    def test_start_sets_todo_or_blocked_with_no_assignee_and_no_labels(self):
        # W-J22: Start is Backlog to Todo (or Blocked with an open blocker); the builder assigned stays as it is.
        self.transport.write_replies[("PATCH", self.url("issues/i1"))] = ok({"id": "i1"})
        for status in ("todo", "blocked"):
            self.board.update_issue("i1", comment="Start", status=status)
            self.assertEqual(self.sent()[3], {"comment": "Start", "status": status})

    def test_an_update_to_a_status_the_service_does_not_set_is_refused_before_anything_is_sent(self):
        for status in ("done", "in_review", "backlog", "cancelled"):
            answer = self.board.update_issue("i1", comment="c", status=status)
            self.assertFalse(answer.ok)
        self.assertEqual(self.transport.writes, [])

    def test_a_new_ticket_is_a_post_to_the_company_with_its_project_and_assignee(self):
        self.transport.write_replies[("POST", self.url("companies/acme/issues"))] = Reply(201, json.dumps({"identifier": "ACM-9"}))
        answer = self.board.create_issue(title="t", description="d", assignee_agent_id="ag", project_id="p1")
        self.assertEqual(answer.value["identifier"], "ACM-9")
        self.assertEqual(self.sent()[3], {"title": "t", "description": "d", "assigneeAgentId": "ag", "projectId": "p1",
                                          "parentId": None, "status": "todo"})

    def test_one_ticket_is_read_by_its_id(self):
        self.transport.replies[self.url("issues/i1")] = ok({"id": "i1"})
        self.assertEqual(self.board.issue("i1").value, {"id": "i1"})

    def test_a_refused_write_says_what_the_board_answered_and_not_the_key(self):
        path = ("PATCH", self.url("issues/i1"))
        cases = {"HTTP 422": Reply(422, json.dumps({"error": "blocked needs a reason"})), "blocked needs a reason": Reply(422, json.dumps({"error": "blocked needs a reason"})),
                 "refused this project's key": Reply(403, "denied " + KEY), "empty": Reply(200, " "), "not JSON": Reply(200, "<html>"),
                 "within 10 seconds": TransportError(True, "timeout"), "ConnectionRefusedError": TransportError(False, "ConnectionRefusedError")}
        for expected, canned in cases.items():
            self.transport.write_replies[path] = canned
            answer = self.board.update_issue("i1", comment="c", assignee_agent_id="ag", status="in_progress")
            self.assertFalse(answer.ok, expected)
            self.assertIn(expected, answer.problem)
            self.assertNotIn(KEY, answer.problem)

    def test_a_gateway_error_on_a_write_is_not_known_and_the_boards_own_errors_are_refusals(self):
        for method, call, path in (("POST", lambda: self.board.add_comment("i1", "b"), "issues/i1/comments"),
                                   ("PATCH", lambda: self.board.update_issue("i1", comment="c", assignee_agent_id="a", status="in_progress"), "issues/i1"),
                                   ("POST", lambda: self.board.create_issue(title="t", description="d", assignee_agent_id="a", project_id="p"), "companies/acme/issues")):
            for status in (502, 503, 504, 520, 522, 524):
                self.transport.write_replies[(method, self.url(path))] = Reply(status, "<html>bad gateway</html>")
                self.assertTrue(call().unknown, (method, status))
            for status in (400, 401, 403, 404, 409, 422, 500):
                self.transport.write_replies[(method, self.url(path))] = Reply(status, "")
                self.assertFalse(call().unknown, (method, status))

    def test_a_gateway_error_on_a_read_is_a_failure_and_never_unknown(self):
        self.transport.replies[self.url("companies/acme/labels")] = Reply(503, "")
        answer = self.board.labels()
        self.assertFalse(answer.ok)
        self.assertFalse(answer.unknown)

    def test_the_key_and_any_bearer_token_are_removed_from_the_boards_repeated_words(self):
        path = ("PATCH", self.url("issues/i1"))
        self.transport.write_replies[path] = Reply(422, json.dumps({"error": "bad token %s and Authorization: Bearer abc.def-123 here" % KEY}))
        problem = self.board.update_issue("i1", comment="c", status="in_progress", assignee_agent_id="a").problem
        self.assertNotIn(KEY, problem)
        self.assertNotIn("abc.def-123", problem)
        self.assertIn("HTTP 422", problem)

    def test_an_in_progress_update_with_no_assignee_is_refused_with_no_request(self):
        answer = self.board.update_issue("i1", comment="c", label_ids=[], status="in_progress")
        self.assertFalse(answer.ok)
        self.assertIn("assignee", answer.problem)
        self.assertFalse(answer.unknown)
        self.assertEqual(self.transport.writes, [])

    def test_a_write_that_got_no_answer_is_not_known_and_a_refused_one_is_not(self):
        path = ("POST", self.url("issues/i1/comments"))
        for canned in (TransportError(True, "timeout"), TransportError(False, "ConnectionResetError"), Reply(201, ""),
                       Reply(201, "<html>"), Reply(200, json.dumps([1]))):
            self.transport.write_replies[path] = canned
            answer = self.board.add_comment("i1", "b")
            self.assertFalse(answer.ok)
            self.assertTrue(answer.unknown, canned)
        for canned in (Reply(422, json.dumps({"error": "no"})), Reply(403, ""), Reply(404, ""), Reply(500, "")):
            self.transport.write_replies[path] = canned
            self.assertFalse(self.board.add_comment("i1", "b").unknown, canned)
        self.clock.forward(11)
        spent = self.board.add_comment("i1", "b")
        self.assertFalse(spent.unknown)             # nothing was sent, so nothing can have landed

    def test_a_long_board_message_is_cut_and_a_spent_budget_sends_nothing(self):
        self.transport.write_replies[("POST", self.url("issues/i1/comments"))] = Reply(400, json.dumps({"error": "x" * 5000}))
        self.assertLess(len(self.board.add_comment("i1", "b").problem), 600)
        self.clock.forward(11)
        before = len(self.transport.writes)
        self.assertFalse(self.board.add_comment("i1", "b").ok)
        self.assertEqual(len(self.transport.writes), before)


if __name__ == "__main__":
    unittest.main()
