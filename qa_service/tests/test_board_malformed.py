"""W-H12 fix-1: every text the board sends is made well-formed where it is read (`board_http`): a lone surrogate, in any string of any
answer and in the words of a refused write, becomes U+FFFD, so no page fails to encode. A ticket row whose id or identifier cannot be used (empty, not text, changed by that
replacement, or with a control character) is dropped and counted, and the page says so once; the rest of the list stays and presses.
Every value is made up; nothing opens a connection."""
import dataclasses
import json
import re
import unittest

import helpers
import test_archive as ta
import test_notes_presses as n
from qa import archive
from qa.answer import Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.transport import Reply
from qa.wsgi import App

KEY = helpers.SECRET_VALUES["board_key"]
API = "https://board.example.test/api/"
LONE, LOW = "\ud800", "\udfff"          # a lone surrogate of each half
FFFD = "�"
# Rows that cannot be used: each is dropped from a list, and refused as the single-ticket read.
BAD = {"lone surrogate in the id": {"id": "id-9" + LONE}, "control character in the id": {"id": "id-9\x01"},
       "empty id": {"id": "  "}, "id not text": {"id": 9},
       "lone surrogate in the identifier": {"identifier": "ACM-9" + LONE}, "control character in the identifier": {"identifier": "ACM-9\x07"},
       # W-J11: refused by its length before a character is read (wellformed.ID_LONGEST): with a control character at its end, as before.
       "a 3 MB id": {"id": "i" * 3_000_000 + "\x01"}, "a 3 MB identifier": {"identifier": "ACM-9" * 600_000 + "\x07"}}
GOOD = {"id": "id-1", "identifier": "ACM-1", "title": "two lines\nan emoji \U0001F600 and a bell \x07"}


def ok(value):
    return Reply(200, json.dumps(value))       # json.dumps writes a lone surrogate as the escape "\ud800", as a board would send it


class TextTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.board = HttpBoard(API, "acme", KEY, self.transport, Deadline(10, self.clock), 5, [KEY])

    def answer(self, path, value):
        self.transport.replies[API + path] = ok(value)

    def lists(self):
        return (("companies/acme/issues?labelId=l1", lambda: self.board.issues_with_label("l1")),
                ("companies/acme/issues?status=done", lambda: self.board.issues_with_status("done")),
                ("companies/acme/issues?status=done&limit=50", lambda: self.board.closed_tickets(50)))

    def test_a_lone_surrogate_anywhere_in_any_answer_becomes_the_replacement_character(self):
        self.answer("cli-auth/me", {"companyIds": ["acme" + LONE], "isInstanceAdmin": False})
        self.assertEqual(self.board.who_am_i().value.company_ids, ("acme" + FFFD,))
        self.answer("companies/acme/labels", [{"id": "l9", "name": "other" + LONE}])
        self.assertEqual(self.board.labels().value, {"other" + FFFD: "l9"})
        self.answer("companies/acme/projects", [{"id": "p1", "name": "App" + LONE}])
        self.assertEqual(self.board.projects().value, {"p1": "App" + FFFD})
        self.answer("companies/acme/agents", [{"id": "a1", "name": "Agent" + LONE, "metadata": {LONE: [LONE]}}])
        self.assertEqual(self.board.agents().value, [{"id": "a1", "name": "Agent" + FFFD, "metadata": {FFFD: [FFFD]}}])
        self.answer("issues/id-1/comments?limit=20", [{"id": "c1", "body": "said " + LOW + LONE, "authorName": LOW}])      # the wrong way round: no pair
        self.assertEqual(self.board.comments("id-1", 20).value, [{"id": "c1", "body": "said " + FFFD + FFFD, "authorName": FFFD}])
        row = dict(GOOD, title="T" + LONE, labels=[{"id": "l1", "name": "fdr_qa_1" + LONE}])
        cleaned = dict(GOOD, title="T" + FFFD, labels=[{"id": "l1", "name": "fdr_qa_1" + FFFD}])
        self.answer("issues/id-1", row)
        self.assertEqual(self.board.issue("id-1").value, cleaned)
        for path, read in self.lists():
            self.answer(path, [row])
            self.assertEqual(read().value, [cleaned], path)

    def test_an_answer_nested_too_deep_to_walk_is_refused_as_not_json(self):
        # Python 3.12's json reads thousands of levels; walking them here does not, and that is a sentence, never an exception.
        for nested in ("[" * 5000 + "]" * 5000, '{"a":' * 5000 + "1" + "}" * 5000):
            self.transport.replies[API + "companies/acme/agents"] = Reply(200, '[{"id": "a1", "metadata": %s}]' % nested)
            self.assertIn("not JSON", self.board.agents().problem)

    def test_a_row_whose_id_or_identifier_cannot_be_used_is_dropped_and_counted_and_the_rest_kept(self):
        for path, read in self.lists():
            for why, bad in BAD.items():
                self.answer(path, [GOOD, dict(GOOD, **bad), dict(GOOD, id="id-2", identifier="ACM-2")])
                got = read()
                self.assertTrue(got.ok, (path, why))
                self.assertEqual([one["id"] for one in got.value], ["id-1", "id-2"], (path, why))
                self.assertEqual(len(got.dropped), 1, (path, why))

    def test_a_single_ticket_read_whose_id_or_identifier_cannot_be_used_is_refused(self):
        for why, bad in BAD.items():
            self.answer("issues/id-1", dict(GOOD, **bad))
            got = self.board.issue("id-1")
            self.assertFalse(got.ok, why)
            self.assertEqual(got.problem, "reading the ticket could not be done: the board's answer named the ticket in text that cannot be read")


def real_board(case, transport):
    """The case's app, rebuilt with the real side of the board over a transport that answers from a table."""
    services = dataclasses.replace(case.fake.services, board_for=lambda project, deadline: HttpBoard(
        project.registration.board.base_url, project.registration.board.company, project.secrets.board_key, transport,
        deadline, 5, project.secrets.all_values()))
    case.app = App(case.load_registry(), case.clock, services)
    case.client = case.sign_in("alice")


class PageTest(n.Case):
    def setUp(self):
        super().setUp()
        self.transport = FakeTransport()
        replies = {"cli-auth/me": {"companyIds": ["acme"], "isInstanceAdmin": False},
                   "companies/acme/labels": [{"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-2", "name": "fdr_qa_2"},
                                             {"id": "label-8", "name": "other" + LONE}, {"id": "label-11", "name": "dev_refactor"}],
                   "companies/acme/projects": [{"id": "p1", "name": "App"}],
                   "companies/acme/agents": [{"id": "a-builder", "name": "Builder" + LONE}] + n.AGENTS,
                   "companies/acme/issues?labelId=label-2": [], "companies/acme/heartbeat-runs?limit=200": [],
                   "issues/id-1/comments?limit=20": [{"id": "c1", "body": "## What to try\ntry " + LONE, "createdAt": "2026-12-01T09:00:00Z",
                                                      "authorName": "Someone" + LONE}],
                   "issues/id-2/comments?limit=20": [],
                   "companies/acme/issues?status=done&limit=200": [],       # W-J19: a board shown reads the closed list (Complete)
                   "companies/acme/issues?status=backlog": []}              # W-J22: the Backlog's list, for Start
        for path, value in replies.items():
            self.transport.replies[API + path] = ok(value)
        self.listed([self.row(1, title="Title " + LONE), self.row(2)])
        real_board(self, self.transport)

    @staticmethod
    def row(number, **extra):
        return n.tv.row(number, labels=[{"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-8", "name": "other" + LONE}], **extra)

    def listed(self, rows):
        self.transport.replies[API + "companies/acme/issues?labelId=label-1"] = ok(rows)

    def drawn(self):
        self.clock.forward(600)
        self.page()
        self.fake.run_behind()
        return self.page()

    def test_a_lone_surrogate_in_a_title_a_comment_an_author_and_a_label_draws_the_page(self):
        # A control character and a whole pair in a title are drawn as they are.
        self.listed([self.row(1, title="Title " + LONE), self.row(2, title="A bell \x07 rings \U0001F600")])
        text = self.drawn()
        self.assertIn("A bell \x07 rings \U0001F600", text)
        self.assertIn("Title " + FFFD, text)
        self.assertIn("try " + FFFD, text)
        self.assertNotIn("could not be read", text)

    def test_a_row_with_an_id_that_cannot_be_used_is_left_out_said_once_and_the_rest_press(self):
        for why, bad in BAD.items():
            self.listed([self.row(1), dict(self.row(9), **bad), self.row(2)])
            text = self.drawn()
            self.assertEqual(text.count("1 ticket from the board could not be read."), 1, why)
            self.assertIn("ACM-1", text)
            self.assertIn("ACM-2", text)
            self.assertIn('name="kind" value="complete"', n.section(text, "t-ACM-2"), why)
            fragment = self.client.get("/view/board?tab=p-p1", n.HOST).text
            self.assertEqual(fragment.count("1 ticket from the board could not be read."), 1, why)
        # Two of this project's, and one of another ticket prefix, which is not this page's to count.
        self.listed([self.row(1), dict(self.row(8), id=LONE), dict(self.row(9), id=""), dict(self.row(7), id=LONE, identifier="OTH-7"), self.row(2)])
        self.assertIn("2 tickets from the board could not be read.", self.drawn())
        fresh_row = dict(self.row(2), labelIds=["label-1", "label-8"])
        self.transport.replies[API + "issues/id-2"] = ok(fresh_row)
        self.transport.write_replies[("PATCH", API + "issues/id-2")] = ok(dict(fresh_row, labels=[], labelIds=["label-8", "label-11"]))
        self.assertIn("QA complete posted on ACM-2.", self.post("/press", ticket="id-2", kind="complete", inplace=True).text)
        self.listed([self.row(1), self.row(2)])
        self.assertNotIn("from the board could not be read", self.drawn())

    def test_rows_whose_id_has_outer_whitespace_or_is_a_dot_name_are_left_out_and_said(self):      # W-H14
        self.listed([self.row(1), dict(self.row(7), id=" id-7 "), dict(self.row(8), id="."), dict(self.row(9), id=".."), self.row(2)])
        text = self.drawn()
        self.assertIn("3 tickets from the board could not be read.", text)
        self.assertIn("ACM-2", text)
        self.assertNotIn("ACM-7", text)

    def test_a_row_left_out_of_two_lists_is_counted_once(self):
        bad = dict(self.row(9), id="id-9" + LONE)
        self.listed([self.row(1), bad])
        self.transport.replies[API + "companies/acme/issues?labelId=label-2"] = ok([bad])
        self.assertEqual(self.drawn().count("1 ticket from the board could not be read."), 1)

    def test_a_refused_write_whose_words_hold_a_lone_surrogate_is_said_and_the_page_drawn(self):
        self.drawn()
        self.transport.replies[API + "issues/id-2"] = ok(dict(self.row(2), labelIds=["label-1", "label-8"]))
        self.transport.write_replies[("PATCH", API + "issues/id-2")] = Reply(422, json.dumps({"error": "no such " + LONE + " label"}))
        said = self.post("/press", ticket="id-2", kind="complete", inplace=True)
        self.assertEqual(said.status, 200)
        self.assertIn("the board answered HTTP 422: no such " + FFFD + " label", said.text)
        self.page()

    def test_a_ticket_whose_fresh_read_cannot_be_used_is_not_pressed(self):
        self.drawn()
        self.transport.replies[API + "issues/id-2"] = ok(dict(self.row(2), id="id-2" + LONE))
        said = self.post("/press", ticket="id-2", kind="complete", inplace=True).text
        self.assertIn("Nothing was sent: reading the ticket could not be done: the board&#39;s answer named the ticket in text that cannot be read",
                      said)
        self.assertEqual(self.transport.writes, [])


class ArchiveTest(ta.Case):
    def test_a_closed_row_that_cannot_be_used_is_left_out_and_said_on_the_archive(self):
        transport = FakeTransport()
        for path, value in {"cli-auth/me": {"companyIds": ["acme"], "isInstanceAdmin": False},
                            "companies/acme/labels": [{"id": "label-1", "name": "fdr_qa_1"}], "companies/acme/projects": [{"id": "p1", "name": "App"}],
                            "companies/acme/agents": [], "companies/acme/issues?labelId=label-1": [],
                            "companies/acme/issues?status=done&limit=%d" % archive.LIST_BOUND:
                                [ta.closed(101, title="Closed " + LONE), ta.closed(102, id="id-102" + LONE), ta.closed(103)]}.items():
            transport.replies[API + path] = ok(value)
        real_board(self, transport)
        text = self.opened()
        self.assertEqual(re.findall(r'data-qa-archived="a-(ACM-\d+)"', text), ["ACM-103", "ACM-101"])
        self.assertIn("Closed " + FFFD, text)
        self.assertEqual(text.count("1 ticket from the board could not be read."), 1)


if __name__ == "__main__":
    unittest.main()
