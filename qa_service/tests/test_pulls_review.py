"""The Reviewer's findings on W-H2, each pinned by a test that failed before its fix."""
import json
import unittest

import helpers
from qa import pulls
from qa.answer import Answer, Deadline
from qa.fakes.transport import FakeTransport
from qa.githost import MERGED, OPEN, PullRequest
from qa.githost_http import HttpGitHost
from qa.registry import Repo
from qa.transport import Reply
from settings_case import ALPHA, GOOD, SettingsCase
from test_githost_pulls import BASE, OTHER, TOKEN, mr
from test_view_pulls import DIFF, PullsCase, pr

API = "https://git.example.test/api/v4"


def row_json(**changes):
    data = {"repo": "app", "number": 2, "state": "open", "branch": "ACM-1-x", "title": "t", "diff_url": DIFF % 2, "branch_cut": False}
    data.update(changes)
    return data


class StoredBodyTest(PullsCase):
    BAD = [row_json(branch=5), row_json(number="2"), row_json(number=True), row_json(title=None), row_json(repo=1), row_json(state=3),
           row_json(diff_url=[]), row_json(branch_cut="yes"), "text", 5, None, [1], {"a": 1}]

    def test_from_json_returns_none_for_every_wrong_type(self):
        for bad in self.BAD:
            self.assertIsNone(pulls.from_json(json.dumps([bad])), bad)
        self.assertIsNone(pulls.from_json(json.dumps([row_json(), {"nope": 1}])))
        self.assertIsNone(pulls.from_json(json.dumps([dict(row_json(), extra=1)])))
        self.assertEqual(len(pulls.from_json(json.dumps([row_json()]))), 1)

    def test_a_kept_row_of_the_wrong_type_never_makes_the_page_a_500_and_is_read_again_at_the_next_open(self):
        for bad in self.BAD:
            self.page()
            store = self.registry_project().store
            store.keep_pulls("app", self.clock(), json.dumps([bad]), "")
            self.git.pull_calls.clear()
            self.assertEqual(self.client.get("/", self.client_host()).status, 200, bad)
            self.fake.run_behind()
            self.assertEqual(self.git.pull_calls, ["app"], bad)              # fresh by the clock, but unreadable: read again at once
            self.git.set_pulls("app")

    def client_host(self):
        from test_view_page import HOST
        return HOST


class ChangedBranchTest(PullsCase):
    def test_a_branch_redaction_changed_is_marked_where_it_is_read(self):
        from qa.githost_http import PULL_TEXT_MAX
        transport = FakeTransport()
        host = HttpGitHost(API, [Repo("app", "acme/app", "App")], {"app": TOKEN}, transport, Deadline(30, helpers.Clock()), 5, [TOKEN, OTHER])
        long = "w/" + "a" * 300
        transport.replies[BASE + "1"] = Reply(200, json.dumps([mr(1, source_branch="feature/private-token-rotation"),
                                                               mr(2, source_branch="feature/private-token-cleanup"),
                                                               mr(3, source_branch=long + "1"), mr(4, source_branch=long + "2"),
                                                               mr(5, source_branch="plain/one")]))
        found = host.pull_requests("app").value
        self.assertEqual([one.branch_cut for one in found], [True, True, True, True, False])
        self.assertEqual(found[0].branch, found[1].branch)                   # the shortened texts are equal: the mark is what tells them apart
        self.assertEqual(found[2].branch, found[3].branch)
        self.assertEqual(len(found[2].branch), PULL_TEXT_MAX + 3)

    def test_a_changed_branch_never_matches_by_equality_on_either_side_but_the_prefix_rule_still_counts(self):
        self.assertFalse(pulls.belongs("MOS-6", "w/x", "w/x", source_cut=True))
        self.assertTrue(pulls.belongs("MOS-6", "w/x", "w/x"))
        self.assertTrue(pulls.belongs("MOS-6", "", "MOS-6-x", source_cut=True))

    def test_the_board_branch_redaction_changed_does_not_equal_a_pull_request_branch(self):
        self.board.issues["id-1"] = {"id": "id-1", "currentExecutionWorkspace": {"branchName": "w-1/private-token-rotation"}}
        self.settle(pr(1, "w-1/private-token-[removed]"), pr(2, "w-1/private-token-cleanup"))
        self.assertEqual(self.links(self.page()), [])
        row = self.registry_project().store.load_branches()["id-1"]
        self.assertEqual(row.branch, "w-1/private-token-[removed]")
        self.assertTrue(row.branch_cut)

    def test_a_pull_request_branch_redaction_changed_does_not_equal_the_boards_branch(self):
        self.board.issues["id-1"] = {"id": "id-1", "currentExecutionWorkspace": {"branchName": "w-1/private-token-[removed]"}}
        changed = PullRequest("app", 1, OPEN, "w-1/private-token-[removed]", "t", DIFF % 1, True)
        self.settle(changed)
        self.assertEqual(self.links(self.page()), [])

    def test_an_unchanged_branch_still_matches(self):
        self.settle(pr(1, "w-1/the-work"))
        self.assertEqual(len(self.links(self.page())), 1)


class NoWordsTest(PullsCase):
    def test_a_null_answer_from_the_real_side_is_a_sentence(self):
        transport = FakeTransport()
        host = HttpGitHost(API, [Repo("app", "acme/app", "App")], {"app": TOKEN}, transport, Deadline(30, helpers.Clock()), 5, [TOKEN])
        for body in ("null", "5", '"x"', "{}"):
            transport.replies[BASE + "1"] = Reply(200, body)
            answer = host.pull_requests("app")
            self.assertFalse(answer.ok)
            self.assertTrue(answer.problem, body)

    def test_an_answer_with_no_words_is_backed_off_by_when_it_was_tried(self):
        self.page()
        self.git.pulls["app"] = Answer()                                     # no value and no sentence
        self.page()
        self.fake.run_behind()
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app"])
        self.clock.forward(31)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.git.pull_calls, ["app", "app"])
        self.assertTrue(self.registry_project().store.load_pulls()["app"].problem)

    def test_a_branch_read_with_no_words_is_backed_off_too(self):
        self.settle(pr(1, "ACM-1-x"))
        calls = []
        self.board.issue = lambda ticket: calls.append(ticket) or Answer()
        self.clock.forward(10 * 60 + 1)
        for step in (0, 30, 31):
            self.clock.forward(step)
            self.page()
            self.fake.run_behind()
        self.assertEqual(calls, ["id-1", "id-1"])


class NeverRaisesTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.host = HttpGitHost(API, [Repo("app", "acme/app", "App")], {"app": TOKEN}, self.transport, Deadline(30, helpers.Clock()), 5, [TOKEN, OTHER])

    def read(self, rows):
        self.transport.replies[BASE + "1"] = Reply(200, json.dumps(rows))
        return self.host.pull_requests("app")

    def test_an_unhashable_or_odd_state_is_not_whole_not_an_exception(self):
        for state in (["opened"], {"a": 1}, None, 5, True):
            answer = self.read([mr(1, state=state)])
            self.assertFalse(answer.ok)
            self.assertIn("not whole", answer.problem)

    def test_an_address_urlsplit_refuses_is_no_diff_address_not_an_exception(self):
        for address in ("https://[bad/a", "https://[::1/a", "https://git.example.test:99999999/a"):
            answer = self.read([mr(1, web_url=address)])
            self.assertTrue(answer.ok, address)
            self.assertEqual(answer.value[0].diff_url, "")

    def test_an_empty_query_or_fragment_gets_no_diff_address(self):
        for address in ("https://git.example.test/acme/app/-/merge_requests/1?", "https://git.example.test/acme/app/-/merge_requests/1#"):
            self.assertEqual(self.read([mr(1, web_url=address)]).value[0].diff_url, "", address)

    def test_a_secret_in_the_path_of_an_address_gets_no_diff_address(self):
        address = "https://git.example.test/acme/app/-/merge_requests/1/%s" % TOKEN
        self.assertEqual(self.read([mr(1, web_url=address)]).value[0].diff_url, "")

    def test_a_plain_query_with_no_secret_gets_no_diff_address(self):
        self.assertEqual(self.read([mr(1, web_url="https://git.example.test/acme/app/-/merge_requests/1?x=1")]).value[0].diff_url, "")

    def test_the_cut_text_has_no_piece_of_a_secret_that_straddled_the_cut(self):
        title = "x" * 197 + OTHER                       # the cut falls inside the secret
        found = self.read([mr(1, title=title)]).value[0].title
        self.assertNotIn(OTHER[:3], found)
        self.assertTrue(found.startswith("x" * 197))
        self.assertTrue(found.endswith("..."))


class DrawTimeTest(unittest.TestCase):
    def draw(self, address):
        held = pulls.Held({"app": ((PullRequest("app", 1, OPEN, "ACM-1-x", "t", address),), 900.0)})
        return pulls.for_ticket("t1", "ACM-1", held, ["app"], API, 1000.0)["links"]

    def test_a_stored_address_must_be_the_plain_diff_address_of_the_hosts_origin(self):
        good = "https://git.example.test/acme/app/-/merge_requests/1/diffs"
        self.assertEqual(len(self.draw(good)), 1)
        for bad in (good + "?x=1", good + "#f", good + "?", good + "#", "https://git.example.test/acme/app/settings",
                    "https://git.example.test/admin/delete", "https://git.example.test/diffs/x", "https://git.example.test/"):
            self.assertEqual(self.draw(bad), [], bad)

    def test_the_same_pull_request_twice_is_drawn_once(self):
        one = PullRequest("app", 1, OPEN, "ACM-1-x", "t", DIFF % 1)
        held = pulls.Held({"app": ((one, one, PullRequest("app", 1, MERGED, "ACM-1-x", "t", DIFF % 1)), 900.0)})
        self.assertEqual(len(pulls.for_ticket("t1", "ACM-1", held, ["app"], API, 1000.0)["links"]), 1)

    def test_the_identifier_is_matched_as_written_case_sensitively(self):
        self.assertFalse(pulls.belongs("MOS-66", "", "mos-66-x"))
        self.assertFalse(pulls.belongs("K-6", "", "K-6-x"))             # the Kelvin sign lower-cases to k
        self.assertTrue(pulls.belongs("MOS-66", "", "MOS-66-x"))


class DedupeTest(PullsCase):
    def test_a_pull_request_that_moved_between_pages_is_drawn_once(self):
        self.settle(pr(7, "ACM-1-a"), pr(7, "ACM-1-a"))
        self.assertEqual(len(self.links(self.page())), 1)


class DropBranchesTest(PullsCase):
    def test_the_branch_of_a_ticket_that_left_the_lists_is_dropped(self):
        self.board.rows_by_label = {"label-1": [row_of(1), row_of(2)]}
        self.board.issues["id-2"] = {"id": "id-2", "currentExecutionWorkspace": {"branchName": "w-2/x"}}
        self.settle(pr(7, "ACM-1-a"))
        self.assertEqual(sorted(self.registry_project().store.load_branches()), ["id-1", "id-2"])
        self.board.rows_by_label = {"label-1": [row_of(1)]}
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()                                              # the list is read again
        self.page()
        self.fake.run_behind()                                              # and the pull-request step sees it
        self.assertEqual(sorted(self.registry_project().store.load_branches()), ["id-1"])


def row_of(n):
    from test_view_page import row
    return row(n)


class SettingsDropsPullsTest(SettingsCase):
    APP = {"name": "app", "git_project": "acme/app", "board_project": "App",
           "dev_status_url": "https://dev.alpha.example.test/qa/status", "prod_status_url": "https://alpha.example.test/qa/status"}

    def setUp(self):
        super().setUp()
        self.sign_in()
        self.store().keep_pulls("app", self.clock(), "[]", "")

    def test_a_changed_git_project_drops_that_repos_kept_pull_requests(self):
        self.assertEqual(self.act("app/edit", dict(self.APP, git_project="acme/moved")).status, 200)
        self.assertNotIn("app", self.store().load_pulls())

    def test_a_change_that_leaves_the_git_project_keeps_them(self):
        self.assertEqual(self.act("app/edit", dict(self.APP, board_project="Application")).status, 200)
        self.assertIn("app", self.store().load_pulls())

    def test_a_changed_git_api_address_drops_every_kept_list(self):
        self.assertEqual(self.act("git-api", {"git_api_url": "https://git2.example.test/api/v4", "token_app": GOOD}).status, 200)
        self.assertEqual(self.store().load_pulls(), {})


if __name__ == "__main__":
    unittest.main()
