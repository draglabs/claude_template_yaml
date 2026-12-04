"""W-H12: a board answer whose ticket id or identifier is not well-formed text (a lone surrogate, a control character) is refused by the
real side of the board as an unreadable answer: the list kept is not half-updated, the page says it in the sentence it has for a read
that failed, and the next read is tried as usual. Every value is made up; nothing opens a connection."""
import dataclasses
import json
import unittest

import helpers
import test_notes_presses as n
from qa.answer import Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.transport import Reply
from qa.wsgi import App

KEY = helpers.SECRET_VALUES["board_key"]
BASE = "https://board.example.test"
API = BASE + "/api/"
BAD = {"lone surrogate": {"id": "id-\ud800"}, "control character in the id": {"id": "id-\x01"},
       "control character in the identifier": {"id": "id-9", "identifier": "ACM-9\x07"}}
GOOD = {"id": "id-1", "identifier": "ACM-1", "title": "two lines\nand an emoji \U0001F600"}


def ok(value):
    return Reply(200, json.dumps(value))       # json.dumps writes a lone surrogate as the escape "\ud800", as a board would send it


class RefusedTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.clock = helpers.Clock()
        self.board = HttpBoard(API, "acme", KEY, self.transport, Deadline(10, self.clock), 5, [KEY])

    def reads(self):
        """Every read of ticket rows, with the address its answer is canned at."""
        return (("companies/acme/issues?labelId=l1", lambda: self.board.issues_with_label("l1"), list),
                ("companies/acme/issues?status=done", lambda: self.board.issues_with_status("done"), list),
                ("companies/acme/issues?status=done&limit=50", lambda: self.board.closed_tickets(50), list),
                ("issues/id-1", lambda: self.board.issue("id-1"), dict))

    def test_every_read_of_ticket_rows_refuses_one_that_is_not_well_formed_text(self):
        for path, read, kind in self.reads():
            for why, row in BAD.items():
                self.transport.replies[API + path] = ok([GOOD, dict(GOOD, **row)] if kind is list else dict(GOOD, **row))
                answer = read()
                self.assertFalse(answer.ok, (path, why))
                self.assertIn("could not be done: the board's answer named a ticket in text that cannot be read", answer.problem)
                self.assertEqual(answer.what_is_known, "HTTP 200, answer not readable text")

    def test_well_formed_text_is_read_as_before(self):
        for path, read, kind in self.reads():
            self.transport.replies[API + path] = ok([GOOD] if kind is list else GOOD)
            self.assertEqual(read().value, [GOOD] if kind is list else GOOD, path)

    def test_other_reads_are_not_checked(self):
        self.transport.replies[API + "issues/id-1/comments?limit=20"] = ok([{"id": "c\x01", "body": "b"}])
        self.assertTrue(self.board.comments("id-1", 20).ok)


class PageTest(n.Case):
    """The view, with the real side of the board over a transport that answers from a table."""

    def setUp(self):
        super().setUp()
        self.transport = FakeTransport()
        replies = {"cli-auth/me": {"companyIds": ["acme"], "isInstanceAdmin": False},
                   "companies/acme/labels": [{"id": "label-1", "name": "fdr_qa_1"}, {"id": "label-2", "name": "fdr_qa_2"}],
                   "companies/acme/projects": [{"id": "p1", "name": "App"}], "companies/acme/agents": [],
                   "companies/acme/issues?labelId=label-2": [], "issues/id-1/comments?limit=20": [], "issues/id-2/comments?limit=20": []}
        for path, value in replies.items():
            self.transport.replies[API + path] = ok(value)
        self.listed([n.tv.row(1)])
        services = dataclasses.replace(self.fake.services, board_for=lambda project, deadline: HttpBoard(
            project.registration.board.base_url, project.registration.board.company, project.secrets.board_key, self.transport,
            deadline, 5, project.secrets.all_values()))
        self.app = App(self.load_registry(), self.clock, services)
        self.client = self.sign_in("alice")
        self.page()
        self.fake.run_behind()

    def listed(self, rows):
        self.transport.replies[API + "companies/acme/issues?labelId=label-1"] = ok(rows)

    def read(self, seconds=600):
        self.clock.forward(seconds)
        self.page()
        self.fake.run_behind()

    def test_the_list_kept_is_unchanged_and_the_next_good_read_lands(self):
        store = self.registry_store()
        before = store.load_list().body
        for why, row in BAD.items():
            self.listed([n.tv.row(1), n.tv.row(2), dict(n.tv.row(3), **row)])
            self.read()
            self.assertEqual(store.load_list().body, before, why)
            self.assertIsNone(store.latest_stay("id-2", "fdr_qa_1"), why)        # the good new row opened no stay
            text = self.page()
            self.assertIn("The board could not be read", text)
            self.assertIn("so this is the last list it gave: reading the tickets waiting for you could not be done: the board&#39;s answer "
                          "named a ticket in text that cannot be read", text)
            self.assertNotIn("ACM-2", text)
        self.listed([n.tv.row(1), n.tv.row(2)])
        self.read()
        text = self.page()
        self.assertIn("ACM-2", text)
        self.assertNotIn("The board could not be read", text)


if __name__ == "__main__":
    unittest.main()
