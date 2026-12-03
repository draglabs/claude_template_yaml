"""Which pull requests belong to a ticket, and what the ticket's block draws of them: pure rules, no store, no host."""
import unittest

from qa import pulls
from qa.githost import CLOSED, MERGED, OPEN, PullRequest

API = "https://git.example.test/api/v4"
GOOD = "https://git.example.test/acme/app/-/merge_requests/%d/diffs"


def pr(number, branch, state=OPEN, repo="app", title="A title", url=None):
    return PullRequest(repo, number, state, branch, title, GOOD % number if url is None else url)


def block(identifier, held, board_branch="", repos=("app",), ticket="t1", now=1000.0):
    return pulls.for_ticket(ticket, identifier, pulls.Held(held, {ticket: board_branch} if board_branch else {}), list(repos), API, now)


class BelongsTest(unittest.TestCase):
    def test_a_branch_equal_to_the_boards_branch_belongs(self):
        self.assertTrue(pulls.belongs("MOS-6", "w-6/the-work", "w-6/the-work"))

    def test_a_branch_that_begins_with_the_identifier_and_a_hyphen_belongs(self):
        self.assertTrue(pulls.belongs("MOS-66", "", "MOS-66-refactor"))
        self.assertTrue(pulls.belongs("MOS-66", "w-66/x", "MOS-66-refactor"))

    def test_MOS_6_never_matches_a_MOS_66_branch(self):
        self.assertFalse(pulls.belongs("MOS-6", "", "MOS-66-refactor"))
        self.assertFalse(pulls.belongs("MOS-6", "w-6/x", "MOS-66-refactor"))
        self.assertFalse(pulls.belongs("MOS-6", "", "MOS-6"))             # no hyphen after it: not the prefix rule
        self.assertFalse(pulls.belongs("MOS-6", "", "MOS-60"))
        self.assertTrue(pulls.belongs("MOS-6", "", "MOS-6-x"))

    def test_the_identifier_is_matched_without_regard_to_case_and_the_boards_branch_exactly(self):
        self.assertTrue(pulls.belongs("MOS-66", "", "mos-66-x"))
        self.assertTrue(pulls.belongs("mos-66", "", "MOS-66-x"))
        self.assertFalse(pulls.belongs("MOS-66", "W-66/Work", "w-66/work"))   # a git host's branch names are case-sensitive

    def test_the_prefix_must_be_at_the_start_of_the_branch(self):
        self.assertFalse(pulls.belongs("MOS-6", "", "feature/MOS-6-x"))
        self.assertFalse(pulls.belongs("MOS-6", "", "xMOS-6-x"))

    def test_nothing_empty_matches_anything_empty(self):
        self.assertFalse(pulls.belongs("MOS-6", "", ""))
        self.assertFalse(pulls.belongs("", "", "-x"))
        self.assertFalse(pulls.belongs("", "", ""))


class ForTicketTest(unittest.TestCase):
    def test_a_ticket_gets_its_pull_requests_with_number_state_and_diff_address(self):
        held = {"app": ((pr(7, "MOS-6-a", OPEN), pr(8, "MOS-6-b", MERGED), pr(9, "MOS-66-c", CLOSED)), 700.0)}
        found = block("MOS-6", held)
        self.assertEqual([(one["number"], one["state"], one["url"]) for one in found["links"]],
                         [(8, MERGED, GOOD % 8), (7, OPEN, GOOD % 7)])
        self.assertEqual(found["age"], "Read 5 minutes ago.")

    def test_the_boards_branch_brings_a_pull_request_whose_branch_has_no_identifier(self):
        held = {"app": ((pr(1, "w-6/the-work"), pr(2, "w-7/other")), 900.0)}
        self.assertEqual([one["number"] for one in block("MOS-6", held, board_branch="w-6/the-work")["links"]], [1])
        self.assertEqual(block("MOS-6", held)["links"], [])

    def test_no_pull_request_draws_nothing_at_all(self):
        self.assertEqual(block("MOS-6", {"app": ((), 900.0)}), {"links": [], "age": "", "several": False})
        self.assertEqual(block("MOS-6", {}), {"links": [], "age": "", "several": False})

    def test_a_list_of_a_repo_that_is_not_registered_is_not_used(self):
        held = {"app": ((pr(1, "MOS-6-a"),), 900.0), "planning": ((pr(2, "MOS-6-b", repo="planning"),), 900.0)}
        self.assertEqual([one["number"] for one in block("MOS-6", held)["links"]], [1])

    def test_a_pull_request_that_says_it_is_in_another_repo_than_its_list_is_not_drawn(self):
        self.assertEqual(block("MOS-6", {"app": ((pr(1, "MOS-6-a", repo="other"),), 900.0)})["links"], [])

    def test_an_address_that_is_not_https_on_the_registered_git_host_draws_no_link(self):
        bad = ["javascript:alert(1)", "http://git.example.test/acme/app/-/merge_requests/1/diffs",
               "https://evil.test/acme/app/-/merge_requests/1/diffs",
               "https://git.example.test@evil.test/acme/app/-/merge_requests/1/diffs",
               "https://git.example.test.evil.test/acme/app/-/merge_requests/1/diffs",
               "https://evil-git.example.test/acme/app/-/merge_requests/1/diffs",
               "https://git.example.test:8443/acme/app/-/merge_requests/1/diffs",
               "//git.example.test/x", "", "https://git.example.test/a b"]
        for address in bad:
            self.assertEqual(block("MOS-6", {"app": ((pr(1, "MOS-6-a", url=address),), 900.0)})["links"], [], address)

    def test_a_state_this_code_does_not_know_is_not_drawn(self):
        self.assertEqual(block("MOS-6", {"app": ((pr(1, "MOS-6-a", state="weird"),), 900.0)})["links"], [])

    def test_with_two_repos_each_link_says_which_repo_it_is_in(self):
        held = {"app": ((pr(1, "MOS-6-a"),), 900.0), "site": ((pr(1, "MOS-6-a", repo="site"),), 800.0)}
        found = block("MOS-6", held, repos=("app", "site"))
        self.assertEqual([one["repo"] for one in found["links"]], ["app", "site"])
        self.assertTrue(found["several"])
        self.assertEqual(found["age"], "Read 3 minutes ago.")          # the oldest of the lists drawn from

    def test_a_kept_body_that_is_not_a_list_this_code_reads_is_none(self):
        self.assertIsNone(pulls.from_json(None))
        self.assertIsNone(pulls.from_json("not json"))
        self.assertIsNone(pulls.from_json('{"a": 1}'))
        self.assertIsNone(pulls.from_json('[{"nope": 1}]'))
        one = pr(3, "x")
        self.assertEqual(pulls.from_json(pulls.to_json([one])), (one,))


if __name__ == "__main__":
    unittest.main()
