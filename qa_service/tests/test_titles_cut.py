"""W-J20: a title is cut where it is read, in the kept closed, waiting and planning lists, as the kept open list cuts it (lanes.TITLE_MAX,
with the same mark): a kept body is never megabytes of titles. A title within the bound is kept as it was. Pure: no request, no file,
no clock. Every value is made up."""
import unittest

import helpers  # noqa: F401  (the service on the path, run alone)

from qa import archive, lanes, planning, waiting
from qa.answer import Answer

PREFIX, COMPANY = "ACM", "acme"
LONG = "T" * 5000


def closed(number, title):
    return {"id": "id-%d" % number, "identifier": "ACM-%d" % number, "title": title, "status": "done", "projectId": "p1",
            "completedAt": "2026-11-01T10:00:00Z", "updatedAt": "2026-11-01T10:00:00Z", "companyId": COMPANY, "assigneeAgentId": "a"}


def labelled(number, title, label="fdr_qa_1"):
    return {"id": "id-%d" % number, "identifier": "ACM-%d" % number, "title": title, "status": "in_review", "projectId": "p1",
            "labels": [{"id": "l-" + label, "name": label}], "assigneeAgentId": "a-strat"}


def cut(text):
    """What the open list keeps of a long title (lanes, W-J4)."""
    return text[:lanes.TITLE_MAX].rstrip() + waiting.MORE


class TitlesTest(unittest.TestCase):
    cases = {"a long title": (LONG, cut(LONG)), "exactly the bound": ("x" * 300, "x" * 300), "one over": ("y" * 301, "y" * 300 + "…"),
             "padded": ("  a title  ", "a title"), "none": ("", "ACM-1"), "not text": (None, "ACM-1"),
             "cut before spaces": ("z" * 299 + "  more", "z" * 299 + "…")}

    def test_the_bound_is_the_open_lists(self):
        self.assertEqual(lanes.TITLE_MAX, 300)
        self.assertIs(lanes.TITLE_MAX, waiting.TITLE_MAX)

    def test_the_closed_list(self):
        for name, (title, kept) in self.cases.items():
            with self.subTest(name):
                self.assertEqual(archive.select([closed(1, title)], PREFIX, COMPANY)[0].title, kept)

    def test_the_waiting_list(self):
        for name, (title, kept) in self.cases.items():
            with self.subTest(name):
                found, _ = waiting.tickets_from([labelled(1, title)], {"id-1": Answer(value=[])}, {}, PREFIX)
                self.assertEqual(found[0].title, kept)

    def test_the_start_list(self):
        for name, (title, kept) in self.cases.items():
            with self.subTest(name):
                found, _ = waiting.start_tickets_from([dict(labelled(1, title, "other"), status="backlog")], {}, PREFIX, ())
                self.assertEqual(found[0].title, kept)

    def test_the_planning_list(self):
        for name, (title, kept) in self.cases.items():
            with self.subTest(name):
                found = planning.tickets_from([labelled(1, title, planning.LABEL)], {"id-1": Answer(value=[])}, "a-strat")
                self.assertEqual(found[0].title, kept)

    def test_the_kept_closed_body_of_200_long_titles_is_small(self):
        # Measured before: 1.2 MB for 200 closed tickets of 5,000-character titles.
        rows = [closed(number, LONG) for number in range(1, 201)]
        body = archive.Kept(tuple(archive.select(rows, PREFIX, COMPANY))).to_json()
        self.assertLess(len(body.encode("utf-8")), 120_000)


if __name__ == "__main__":
    unittest.main()
