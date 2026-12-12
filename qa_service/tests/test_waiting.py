import unittest

import helpers  # noqa: F401
from qa import stays, waiting
from qa.answer import Answer

L1, L2 = {"id": "l1", "name": "fdr_qa_1"}, {"id": "l2", "name": "fdr_qa_2"}


def row(identifier="ACM-1", labels=(L1,), **extra):
    data = {"id": "id-" + identifier, "identifier": identifier, "title": "Title " + identifier,
            "labels": list(labels), "updatedAt": "2026-12-01T10:00:00.000Z"}
    helpers.in_review(data, extra)
    data.update(extra)
    return data


def comment(body, at="2026-12-01T09:00:00Z", **extra):
    return dict({"body": body, "createdAt": at}, **extra)


def build(rows, comments=None, projects=None, prefix="ACM"):
    answers = {r["id"]: Answer(value=(comments or {}).get(r["id"], [])) for r in rows}
    return waiting.tickets_from(rows, answers, projects or {}, prefix)


class TimeTest(unittest.TestCase):
    def test_the_boards_timestamps_read_on_python_3_9(self):
        base = waiting.parse_time("2026-12-01T10:00:00Z")
        self.assertIsNotNone(base)
        for text in ("2026-12-01T10:00:00.1Z", "2026-12-01T10:00:00.123456789Z", "2026-12-01T10:00:00.123Z",
                     "2026-12-01T10:00:00+00:00", "2026-12-01 10:00:00Z"):
            self.assertAlmostEqual(waiting.parse_time(text), base, delta=1, msg=text)
        self.assertAlmostEqual(waiting.parse_time("2026-12-01T12:00:00+02:00"), base)

    def test_what_is_not_a_time_is_none(self):
        for bad in (None, "", "yesterday", "2026-13-45T00:00:00Z", 5):
            self.assertIsNone(waiting.parse_time(bad), bad)

    def test_how_long_in_words(self):
        for seconds, words in ((5, "less than a minute"), (60, "1 minute"), (20 * 60, "20 minutes"),
                               (3 * 3600, "3 hours"), (3600, "60 minutes"), (3 * 86400, "3 days"),
                               (-5, "less than a minute")):
            self.assertEqual(waiting.how_long(seconds), words, seconds)


class SummaryTest(unittest.TestCase):
    def test_the_what_paragraph_without_the_builders_sentence(self):
        text = "Intro\n\n**What:** Adds the thing\nover two lines. Confidence 80%, difficulty 3.\n\n**Why:** x"
        self.assertEqual(waiting.summary_of(text), "Adds the thing over two lines.")

    def test_no_what_paragraph_is_no_summary(self):
        self.assertEqual(waiting.summary_of("First paragraph, an instruction to an agent."), "")
        self.assertEqual(waiting.summary_of(None), "")

    def test_a_paragraph_cut_mid_sentence_ends_at_its_last_whole_sentence(self):
        self.assertEqual(waiting.summary_of("**What:** One thing. Another thing is half wri"), "One thing. …")


class TicketsTest(unittest.TestCase):
    def test_the_round_comes_from_the_label_and_both_labels_is_round_two(self):
        tickets, _ = build([row("ACM-1", (L1,)), row("ACM-2", (L2,)), row("ACM-3", (L1, L2))])
        self.assertEqual({t.identifier: t.round for t in tickets},
                         {"ACM-1": "1", "ACM-2": "2", "ACM-3": "2"})
        self.assertTrue(next(t for t in tickets if t.identifier == "ACM-3").both_labels)

    def test_longest_waiting_first_by_the_stay_and_a_ticket_with_no_stay_known_last(self):
        # Waited from: the stay's blocked time where it has one, else the updatedAt kept with it (none here, so its first sighting); never the row's own.
        rows = [row("ACM-1", updatedAt="2026-09-01T10:00:00Z"), row("ACM-2"), row("ACM-3"), row("ACM-4")]
        tickets, _ = build(rows)
        found = {("id-ACM-1", "fdr_qa_1"): stays.Stay(300.0, None, None), ("id-ACM-2", "fdr_qa_1"): stays.Stay(100.0, None, None),
                 ("id-ACM-4", "fdr_qa_1"): stays.Stay(400.0, 50.0, None)}
        stamped = stays.stamped(waiting.Snapshot(labels={}, projects={}, tickets=tuple(tickets)), found).tickets
        self.assertEqual([(t.identifier, t.stay_began, t.waiting_since) for t in stamped],
                         [("ACM-4", 400.0, 50.0), ("ACM-2", 100.0, 100.0), ("ACM-1", 300.0, 300.0), ("ACM-3", None, None)])

    def test_a_ticket_listed_twice_is_shown_once(self):
        tickets, _ = build([row("ACM-1"), row("ACM-1")])
        self.assertEqual(len(tickets), 1)

    def test_a_ticket_outside_the_registered_prefix_is_not_shown(self):
        tickets, dropped = build([row("ACM-1"), row("OTH-2"), row("ACMX-3")])
        self.assertEqual([t.identifier for t in tickets], ["ACM-1"])
        self.assertEqual(dropped, 0)

    def test_a_row_that_cannot_be_a_section_is_counted_not_guessed_at(self):
        bad = row("ACM-9")
        del bad["identifier"]
        tickets, dropped = build([row("ACM-1"), bad, row("ACM-2", labels=())])
        self.assertEqual(([t.identifier for t in tickets], dropped), (["ACM-1"], 1))

    def test_what_to_try_is_the_latest_comment_by_its_first_line_alone(self):
        comments = {"id-ACM-1": [
            comment("## What to try\nold", "2026-12-01T08:00:00Z"),
            comment("## What to try\nnew", "2026-12-01T09:30:00Z"),
            comment("## What to try\ndeleted", "2026-12-01T09:59:00Z", deletedAt="2026-12-01T10:00:00Z"),
            comment("see ## What to try\nnot at the start", "2026-12-01T09:58:00Z"),
            comment("QA notes\n## What to try", "2026-12-01T09:57:00Z"),
        ]}
        tickets, _ = build([row("ACM-1")], comments)
        self.assertEqual(tickets[0].what_to_try, "## What to try\nnew")

    def test_the_review_is_read_in_round_two_only_and_matches_its_dashed_first_line(self):
        comments = {"id-ACM-1": [comment("## Review — ACM-1\nfound nothing", "2026-12-01T09:00:00Z"),
                                 comment("## Reviewed elsewhere", "2026-12-01T09:30:00Z")],
                    "id-ACM-2": [comment("## Review — ACM-2\nfound a thing")]}
        tickets, _ = build([row("ACM-1", (L2,)), row("ACM-2", (L1,))], comments)
        by = {t.identifier: t for t in tickets}
        self.assertEqual(by["ACM-1"].review, "## Review — ACM-1\nfound nothing")
        self.assertEqual(by["ACM-2"].review, "")

    def test_a_comment_read_that_failed_is_that_tickets_own_sentence(self):
        rows = [row("ACM-1"), row("ACM-2")]
        answers = {"id-ACM-1": Answer(problem="reading the comments on id-ACM-1 could not be done: HTTP 500"),
                   "id-ACM-2": Answer(value=[comment("## What to try\nok")])}
        tickets, _ = waiting.tickets_from(rows, answers, {}, "ACM")
        by = {t.identifier: t for t in tickets}
        self.assertIn("HTTP 500", by["ACM-1"].comments_problem)
        self.assertEqual(by["ACM-2"].comments_problem, "")

    def test_a_full_page_of_comments_with_no_match_says_there_may_be_an_older_one(self):
        comments = {"id-ACM-1": [comment("chatter") for _ in range(waiting.COMMENTS_READ)]}
        tickets, _ = build([row("ACM-1")], comments)
        self.assertTrue(tickets[0].older_unread)

    def test_the_project_is_named_from_the_boards_names_and_a_gap_is_said(self):
        tickets, _ = build([row("ACM-1", projectId="p1"), row("ACM-2", projectId="p9"), row("ACM-3")], projects={"p1": "App"})
        words = {t.identifier: t.project_words for t in tickets}
        self.assertEqual(words, {"ACM-1": "App", "ACM-2": "project unknown", "ACM-3": "no project"})

    def test_a_ticket_survives_being_kept(self):
        tickets, _ = build([row("ACM-1", (L2,), projectId="p1", description="**What:** x.")],
                           {"id-ACM-1": [comment("## What to try\na")]}, {"p1": "App"})
        self.assertEqual(waiting.Ticket.from_dict(tickets[0].to_dict()), tickets[0])


class FrameworkCommitTest(unittest.TestCase):
    def agent(self, commit, stamped=None, name="a"):
        meta = {"framework_commit": commit}
        if stamped:
            meta["stamped_at"] = stamped
        return {"name": name, "metadata": meta}

    def test_agreeing_agents_give_their_commit_and_none_is_late(self):
        self.assertEqual(waiting.framework_of([self.agent("abc"), self.agent("abc")]), ("abc", ()))

    def test_it_is_the_commit_of_the_agents_stamped_last_and_an_earlier_one_is_named_and_not_counted(self):
        agents = [self.agent("new", "2026-12-02T10:00Z", "alpha"), self.agent("old", "2026-11-20T10:00Z", "retired")]
        self.assertEqual(waiting.framework_of(agents), ("new", ("retired",)))

    def test_agents_stamped_within_the_window_are_one_sync(self):
        agents = [self.agent("c1", "2026-12-02T10:00:00Z", "a"), self.agent("c1", "2026-12-02T10:00:30Z", "b"),
                  self.agent("c0", "2026-12-02T09:59:45Z", "c")]
        self.assertEqual(waiting.framework_of(agents), ("c1", ()))      # 45 seconds before the latest: inside the window
        agents = [self.agent("c1", "2026-12-02T10:00:00Z", "a"), self.agent("c0", "2026-12-02T09:57:00Z", "c")]
        self.assertEqual(waiting.framework_of(agents), ("c1", ("c",)))

    def test_an_agent_with_no_stamp_is_late_when_another_has_one_and_all_count_when_none_has(self):
        self.assertEqual(waiting.framework_of([self.agent("new", "2026-12-02T10:00Z", "a"), self.agent("x", None, "u")]), ("new", ("u",)))
        self.assertEqual(waiting.framework_of([self.agent("one", None, "a"), self.agent("one", None, "b")]), ("one", ()))

    def test_none_carrying_a_commit_is_empty(self):
        self.assertEqual(waiting.framework_of([{"name": "a"}, {"metadata": None}, "x", {"name": "b", "metadata": {}}]), ("", ()))


if __name__ == "__main__":
    unittest.main()


class SnapshotTest(unittest.TestCase):
    def test_a_snapshot_survives_the_store(self):
        tickets, _ = build([row("ACM-1", (L2,), projectId="p1")], {"id-ACM-1": [comment("## What to try\na")]}, {"p1": "App"})
        snap = waiting.Snapshot({"fdr_qa_1": "l1"}, {"p1": "App"}, tuple(tickets), 2, "abc", "", "")
        self.assertEqual(waiting.Snapshot.from_json(snap.to_json()), snap)

    def test_rows_are_wanted_once_and_only_inside_the_prefix(self):
        rows = [row("ACM-1"), row("ACM-1"), row("OTH-2"), row("ACM-3", labels=())]
        self.assertEqual([r["identifier"] for r in waiting.wanted_rows(rows, "ACM")], ["ACM-1"])
