"""W-H15: the stand-in board's lost answer says what reached the board. A press is ONE request (qa/board_http.py: one PATCH carrying the
comment, the labels, the assignee and the status), and for a caller with a board user's key, as the service is, the board does it as two
writes: the update first (status, assignee, labels), its comment after (read from the board's own PATCH handler, v2026.1202.0, by the
item's owner). So a lost answer to an update leaves the update without its comment, or both; nothing at all is `write_lost`; the
comment without the update is no state one press can leave, and is refused. No default: a lost answer that does not name what landed is
refused. Nothing here opens a connection."""
import unittest

import helpers  # noqa: F401 (puts the service on the path)

from qa.fakes.board import FakeBoard


def board_with_a_ticket():
    board = FakeBoard()
    board.issues["id-1"] = {"id": "id-1", "identifier": "ACM-1", "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "labelIds": ["label-1"]}
    board.rows_by_label["label-1"] = [dict(board.issues["id-1"])]
    return board


def press(board):
    return board.update_issue("id-1", comment="QA complete\n\nBy: alice\nDeployed commit: abc\n", label_ids=[], assignee_agent_id="a-ref",
                              status="in_progress")


def labels(board):
    return [one["name"] for one in board.issues["id-1"]["labels"]]


class NamedOrRefusedTest(unittest.TestCase):
    def test_a_lost_answer_that_does_not_name_what_landed_is_refused(self):
        board = FakeBoard()
        with self.assertRaises(TypeError):
            board.answer_lost.add("update_issue")             # the old shorthand: which of the comment and the label? not said
        with self.assertRaises(TypeError):
            board.answer_lost = {"update_issue"}
        with self.assertRaises(ValueError):
            board.answer_lost["update_issue"] = ""

    def test_the_comment_without_the_update_is_refused_the_real_board_writes_the_update_first(self):
        for wrong in ("comment", "label"):
            with self.assertRaises(ValueError):
                FakeBoard().answer_lost["update_issue"] = wrong

    def test_nothing_landed_is_write_lost(self):
        with self.assertRaises(ValueError):
            FakeBoard().answer_lost["update_issue"] = "neither"


class WhatLandedTest(unittest.TestCase):
    def test_the_update_without_its_comment(self):
        board = board_with_a_ticket()
        board.answer_lost["update_issue"] = "update without its comment"
        answer = press(board)
        self.assertTrue(answer.unknown)
        self.assertEqual(board.comments_by_issue.get("id-1", []), [])
        self.assertEqual(labels(board), [])
        self.assertEqual(board.rows_by_label["label-1"], [])
        self.assertEqual((board.issues["id-1"]["assigneeAgentId"], board.issues["id-1"]["status"]), ("a-ref", "in_progress"))

    def test_the_comment_and_the_label(self):
        board = board_with_a_ticket()
        board.answer_lost = {"update_issue": "comment and label"}
        answer = press(board)
        self.assertTrue(answer.unknown)
        self.assertEqual(len(board.comments_by_issue["id-1"]), 1)
        self.assertEqual(labels(board), [])
        self.assertEqual(board.rows_by_label["label-1"], [])
        self.assertEqual(board.issues["id-1"]["assigneeAgentId"], "a-ref")

    def test_nothing(self):
        board = board_with_a_ticket()
        board.write_lost = {"update_issue"}
        self.assertTrue(press(board).unknown)
        self.assertEqual((board.comments_by_issue.get("id-1", []), labels(board), board.writes), ([], ["fdr_qa_1"], []))

    def test_a_comment_post_whose_answer_was_lost_is_on_the_ticket(self):
        board = board_with_a_ticket()
        board.answer_lost["add_comment"] = "comment"
        self.assertTrue(board.add_comment("id-1", "QA notes\n\n> x\n").unknown)
        self.assertEqual(len(board.comments_by_issue["id-1"]), 1)

    def test_a_lost_update_landing_later_is_named_too(self):
        board = board_with_a_ticket()
        board.write_lost = {"update_issue"}
        press(board)
        board.write_lost = set()
        with self.assertRaises(ValueError):
            board.lands_late("id-1", "comment")               # the comment without the update: not a state one press leaves
        with self.assertRaises(ValueError):
            board.lands_late("id-1", "comment and label")     # nothing was sent that could land: the board never had it
        board = board_with_a_ticket()
        board.answer_lost["update_issue"] = "update without its comment"
        press(board)
        board.lands_late("id-1", "comment and label")         # the second write of the same request, made later
        self.assertEqual((len(board.comments_by_issue["id-1"]), labels(board)), (1, []))
