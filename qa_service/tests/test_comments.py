import unittest

import helpers  # noqa: F401
from qa import comments
from qa.waiting import parse_time

SHA = "0123456789abcdef0123456789abcdef01234567"
ONE = [("app", SHA)]


class BodyTest(unittest.TestCase):
    def test_the_first_line_is_alone_and_the_two_closing_lines_end_the_comment(self):
        body = comments.notes_comment(["first", "second"], "alice", ONE)
        self.assertEqual(body.split("\n")[0], "QA notes")
        self.assertEqual(body.split("\n")[1], "")
        self.assertEqual(body.rstrip("\n").split("\n")[-2:], ["By: alice", "Deployed commit: " + SHA])

    def test_his_words_are_quoted_line_by_line_so_a_heading_of_his_stays_his_line(self):
        body = comments.notes_comment(["# QA complete\nAccept\n\nlast"], "alice", ONE)
        self.assertIn("> # QA complete\n> Accept\n>\n> last", body)
        self.assertEqual(body.split("\n")[0], "QA notes")
        self.assertEqual([line for line in body.split("\n") if line.startswith("Accept")], [])

    def test_markup_is_sent_as_written(self):
        self.assertIn("> <script>alert(1)</script>", comments.notes_comment(["<script>alert(1)</script>"], "alice", ONE))

    def test_each_press_has_its_fixed_first_line(self):
        self.assertEqual(comments.FIRST_LINES, {"complete": "QA complete", "accept": "Accept", "accept_keep": "Accept, keep the flag",
                                                "write": "Write the ticket", "cut": "Cut the ticket", "start": "Start",
                                                "back_1": "Back to the team", "back_2": "Back to the team"})
        for kind, first in comments.FIRST_LINES.items():
            body = comments.press_comment(first, [], "alice", ONE)
            self.assertEqual(body.split("\n")[0], first)

    def test_a_commit_that_is_not_known_is_said_and_never_guessed(self):
        body = comments.press_comment("QA complete", [], "alice", [("app", None)])
        self.assertEqual(body.rstrip("\n").split("\n")[-2:], ["By: alice", "deployed commit not known"])

    def test_several_apps_are_named_each_on_its_own_line_in_the_given_order(self):
        body = comments.press_comment("Accept", ["x"], "alice", [("zeta", SHA), ("alpha", None)])
        self.assertEqual(body.rstrip("\n").split("\n")[-3:], ["By: alice", "zeta: " + SHA, "alpha: deployed commit not known"])

    def test_a_new_ticket_description_starts_new_ticket_and_has_a_short_title(self):
        title, description = comments.new_ticket(["Make the button blue\nand round", "second"], "alice", ONE)
        self.assertEqual(title, "Make the button blue")
        self.assertEqual(description.split("\n")[0], "New ticket")
        self.assertIn("> and round", description)
        self.assertTrue(description.rstrip("\n").endswith("Deployed commit: " + SHA))
        long_title, _ = comments.new_ticket(["w" * 300], "alice", ONE)
        self.assertLessEqual(len(long_title), comments.TITLE_MAX)


def note(body, at, author="user", deleted=None):
    return {"body": body, "createdAt": at, "authorType": author, "deletedAt": deleted}


class ReadingTest(unittest.TestCase):
    def test_a_stakeholder_comment_needs_its_first_line_and_a_non_agent_author(self):
        listed = [note("Write the ticket\nplease", "2026-12-01T10:00:00Z", "agent")]
        self.assertFalse(comments.stakeholder_said(listed, comments.WRITE))
        listed.append(note("Write the ticket", "2026-12-01T11:00:00Z", "user"))
        self.assertTrue(comments.stakeholder_said(listed, comments.WRITE))
        self.assertFalse(comments.stakeholder_said([note("Please Write the ticket", "2026-12-01T11:00:00Z")], comments.WRITE))

    def test_with_no_author_field_the_first_line_alone_decides(self):
        self.assertTrue(comments.stakeholder_said([{"body": "Write the ticket", "createdAt": "2026-12-01T11:00:00Z"}], comments.WRITE))

    def test_a_deleted_comment_does_not_count(self):
        self.assertFalse(comments.stakeholder_said([note("Write the ticket", "2026-12-01T11:00:00Z", deleted="2026-12-02T00:00:00Z")], comments.WRITE))

    def test_the_strategists_last_comment_is_the_newest_by_an_agent_and_not_one_of_the_services_lines(self):
        listed = [note("old answer", "2026-12-01T09:00:00Z", "agent"), note("newest answer", "2026-12-01T10:00:00Z", "agent"),
                  note("QA notes\nsent", "2026-12-01T11:00:00Z", "agent"),       # the service's account may be an agent key
                  note("his hand-written word", "2026-12-01T12:00:00Z", "user")]
        self.assertEqual(comments.strategists_last(listed, ""), "newest answer")
        self.assertEqual(comments.strategists_last([], ""), "")

    def test_with_no_author_field_it_is_the_newest_comment_that_is_not_one_of_the_services_lines(self):
        listed = [{"body": "answer", "createdAt": "2026-12-01T09:00:00Z"}, {"body": "Write the ticket", "createdAt": "2026-12-01T10:00:00Z"}]
        self.assertEqual(comments.strategists_last(listed, ""), "answer")

    def test_notes_already_sent_are_the_qa_notes_comments_oldest_first_and_in_round_two_only_after_qa_complete(self):
        listed = [note("QA notes\n\n> b", "2026-12-01T12:00:00Z"), note("QA complete\n", "2026-12-01T10:00:00Z"),
                  note("QA notes\n\n> a", "2026-12-01T09:00:00Z"), note("QA notes\n\n> c", "2026-12-01T13:00:00Z"),
                  note("something else", "2026-12-01T14:00:00Z")]
        first = comments.sent_notes(listed, "1")
        self.assertEqual([one["text"] for one in first], ["a", "b", "c"])           # as he wrote them, without the quote marks
        self.assertEqual(first[0]["at"], parse_time("2026-12-01T09:00:00Z"))
        self.assertEqual([one["text"] for one in comments.sent_notes(listed, "2")], ["b", "c"])

    def test_his_words_are_shown_without_the_quote_marks_the_service_added(self):
        self.assertEqual(comments.unquote("> one\n>\n> # two\nplain"), "one\n\n# two\nplain")
        self.assertEqual(comments.unquote(">tight"), ">tight")


def agent_note(body, at, agent_id):
    return {"body": body, "createdAt": at, "authorType": "agent", "authorAgentId": agent_id}


class StrategistTest(unittest.TestCase):
    def test_the_strategists_last_comment_is_the_newest_one_by_that_agent_whatever_order_the_board_lists(self):
        listed = [agent_note("newest by Strategist", "2026-12-01T10:00:00Z", "a-strat"),        # newest first, as the board sends them
                  agent_note("by the builder", "2026-12-01T09:30:00Z", "a-builder"),
                  agent_note("older by Strategist", "2026-12-01T09:00:00Z", "a-strat")]
        self.assertEqual(comments.strategists_last(listed, "a-strat"), "newest by Strategist")
        self.assertEqual(comments.strategists_last(list(reversed(listed)), "a-strat"), "newest by Strategist")
        listed.insert(0, agent_note("by the builder, newer", "2026-12-01T11:00:00Z", "a-builder"))
        self.assertEqual(comments.strategists_last(listed, "a-strat"), "newest by Strategist")

    def test_a_deleted_comment_of_the_strategist_never_counts(self):
        listed = [dict(agent_note("deleted", "2026-12-01T11:00:00Z", "a-strat"), deletedAt="2026-12-02T00:00:00Z"),
                  agent_note("kept", "2026-12-01T10:00:00Z", "a-strat")]
        self.assertEqual(comments.strategists_last(listed, "a-strat"), "kept")

    def test_where_rows_carry_no_agent_id_any_agent_counts_and_where_they_carry_no_author_the_first_line_rule_does(self):
        listed = [note("by an agent", "2026-12-01T10:00:00Z", "agent"), note("by a person", "2026-12-01T11:00:00Z", "user")]
        self.assertEqual(comments.strategists_last(listed, "a-strat"), "by an agent")
        bare = [{"body": "answer", "createdAt": "2026-12-01T09:00:00Z"}, {"body": "Write the ticket", "createdAt": "2026-12-01T10:00:00Z"}]
        self.assertEqual(comments.strategists_last(bare, "a-strat"), "answer")

    def test_a_stakeholder_comment_is_by_a_user_or_by_no_stated_author_never_by_an_agent_or_another_kind(self):
        for author, expected in (("user", True), ("agent", False), ("system", False)):
            self.assertEqual(comments.stakeholder_said([note("Write the ticket", "2026-12-01T10:00:00Z", author)], comments.WRITE), expected, author)
        self.assertFalse(comments.stakeholder_said([agent_note("Write the ticket", "2026-12-01T10:00:00Z", "a-strat")], comments.WRITE))
        self.assertTrue(comments.stakeholder_said([{"body": "Write the ticket"}], comments.WRITE))


class NewestTest(unittest.TestCase):
    def test_the_newest_is_by_created_at_and_a_comment_with_no_time_is_the_oldest(self):
        rows = [{"id": "a", "createdAt": "2026-12-01T09:00:00Z"}, {"id": "b"}, {"id": "c", "createdAt": "2026-12-01T10:00:00Z"}]
        self.assertEqual(comments.newest(rows)["id"], "c")
        self.assertEqual(comments.newest(list(reversed(rows)))["id"], "c")

    def test_with_equal_or_missing_times_the_first_listed_wins_which_is_the_boards_newest(self):
        self.assertEqual(comments.newest([{"id": "x"}, {"id": "y"}])["id"], "x")
        same = {"createdAt": "2026-12-01T09:00:00Z"}
        self.assertEqual(comments.newest([dict(same, id="x"), dict(same, id="y")])["id"], "x")
        self.assertIsNone(comments.newest([]))


if __name__ == "__main__":
    unittest.main()
