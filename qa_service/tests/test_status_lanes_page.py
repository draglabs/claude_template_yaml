"""W-J22 refactor pass: what the lanes draw of the board's own words (tags, holders, statuses), through the WSGI app against the fake
board: drawn as text, and each one part of what the poll's version is made of (the memo's answers are built again and compared:
helpers sets QA_VERSION_MEMO_CHECK). Every value is made up."""
import json
import unittest

import helpers  # noqa: F401
import test_lanes_refresh as tl
import test_notes_presses as tn
import test_view_page as tv
from test_lanes_board import board_of, card_of

HOST = tn.HOST
MARK = '<img src=x onerror="alert(1)">'
HOSTILE_TAG = {"id": "label-x", "name": "tag" + MARK}


class Case(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.refresh()
        self.refresh()

    def version(self):
        """The version a poll hears, asked twice: the second is the memo's, built again by the check and compared."""
        first, again = (self.client.get("/view/version", HOST) for _ in range(2))
        self.assertEqual((first.status, again.status), (200, 200), again.text[:300])
        self.assertEqual(json.loads(first.text), json.loads(again.text))
        return json.loads(first.text)["version"]

    def answers_every_row(self):
        """A board that answers a row in a status that was not asked for (the open list is asked by status, so a status this service
        does not know reaches it only so)."""
        from qa.answer import Answer
        self.board.open_tickets = lambda statuses, limit: (self.board.calls.append(("open_tickets", (tuple(statuses), limit)))
                                                           or Answer(value=[dict(one) for one in self.board.open_rows][:limit]))

    def change(self, n, **fields):
        self.board.open_rows = [dict(one, **fields) if one["id"] == "id-%d" % n else one for one in self.board.open_rows]


class BoardsWordsAreTextTest(Case):
    def test_a_tag_an_agent_and_a_status_named_in_markup_are_drawn_as_text(self):
        self.board.agent_rows = self.board.agent_rows + [{"id": "a-x", "name": "FW_" + MARK}]
        self.board.open_rows += [tl.open_row(50, "in_progress", "a-x", (HOSTILE_TAG,)), tl.open_row(51, "st" + MARK, "a-x"),
                                 tl.open_row(52, "blocked", "a-par", blockerAttention={
                                     "unresolvedBlockerCount": 1, "reason": "active_dependency", "sampleBlockerIdentifier": "ACM-50"})]
        self.answers_every_row()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        board = board_of(text, "p-p1")
        self.assertNotIn("<img", text)
        self.assertNotIn("onerror=\"", text)
        card = card_of(board, "ACM-50")
        self.assertIn("tag&lt;img src=x onerror=&#34;alert(1)&#34;&gt;", card)                      # its tag, on the card
        self.assertIn("FW_&lt;img", card)                                                            # its holder, as the board names it
        self.assertIn("tag&lt;img src=x onerror=&#34;alert(1)&#34;&gt;</bdi></code> 1", board)      # and in the head's list of tags
        self.assertIn("st&lt;img", board)                                                            # a status this page does not know
        self.assertIn("held by FW_&lt;img", card_of(board, "ACM-52"))                                # where the ticket waited on stands
        self.assertIsNone(card_of(board, "ACM-51"))


class EveryDrawnFactMovesTheVersionTest(Case):
    def moved(self, before):
        self.refresh()
        now = self.version()
        self.assertNotEqual(now, before)
        return now

    def test_a_tag_a_holder_the_person_a_status_a_blocker_and_a_status_not_known(self):
        self.answers_every_row()
        at = self.version()
        self.assertEqual(self.version(), at)
        self.change(41, labels=[{"id": "label-10", "name": "dev_build"}], labelIds=["label-10"])       # a tag on a card of the team's
        at = self.moved(at)
        self.change(41, assigneeAgentId="a-orch")                                                        # its holder
        at = self.moved(at)
        self.change(42, assigneeAgentId=None, assigneeUserId="u-founder")                               # a person takes one In Review
        at = self.moved(at)
        self.change(41, status="todo")                                                                   # where a blocker stands
        at = self.moved(at)
        self.change(44, status="review_later")                                                           # a status this page does not know
        at = self.moved(at)
        self.assertIn("One ticket is in a status this page does not know (review_later: 1)", self.page(path="/?tab=p-p1"))
        self.change(1, assigneeUserId=None, assigneeAgentId="a-par")                                     # nobody to hand it on: no button
        self.moved(at)
        block = tn.section(self.page(path="/?tab=p-p1"), "t-ACM-1")
        self.assertIn("No person is assigned to this ticket on the board", block)
        self.assertNotIn('name="kind"', block)


class WhatAPressCostsTest(Case):
    """The board calls of one press that hands a ticket on: the ticket read, the tags (the one it adds is confirmed to be the board's
    still), the comments read, the update. No list, no agents."""

    def calls_of(self, **fields):
        self.page()
        self.board.calls.clear()
        self.post("/press", inplace=True, **fields)
        return sorted(name for name, _ in self.board.calls)

    def test_each_hand_over_is_four_calls(self):
        self.board.comments_by_issue["id-1"] = [{"id": "c1", "body": "## What to try\nx", "createdAt": "2026-12-01T09:00:00Z",
                                                 "authorAgentId": "a-par"}]
        stay = helpers.drawn_stay(self.store(), "id-1", "1")
        self.assertEqual(self.calls_of(ticket="id-1", kind="back_1", drawn=stay, note="again please"), ["comments", "issue", "labels", "update_issue"])
        self.assertEqual(self.calls_of(ticket="id-2", kind="accept"), ["comments", "issue", "labels", "update_issue"])

    def test_a_refresh_is_eight_calls_and_the_labels_are_not_asked_again(self):
        self.board.calls.clear()
        self.refresh()
        kinds = sorted(name for name, _ in self.board.calls if name != "comments")
        self.assertEqual(kinds, ["agents", "goals", "issues_with_label", "issues_with_label", "issues_with_label", "issues_with_status",
                                 "open_tickets", "who_am_i"])


class LabelsAskedOnceAnHourTest(tl.LanesCase):
    def test_a_board_missing_a_press_s_tag_is_asked_its_labels_once_an_hour_not_at_every_refresh(self):
        del self.board.label_ids["dev_build"]
        for _ in range(12):
            self.refresh()                       # twelve minutes of refreshes
        self.assertEqual(self.board.count("labels"), 1)
        self.clock.forward(3600)
        self.refresh()
        self.assertEqual(self.board.count("labels"), 2)


if __name__ == "__main__":
    unittest.main()
