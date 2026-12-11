import dataclasses
import unittest

import helpers  # noqa: F401  (puts the service on the path)

from qa import pressed, presses
from qa.store import PressRow
from qa.waiting import Snapshot, Ticket

NOW = 1_800_000_000.0
PRESSED = NOW - 600           # ten minutes ago
AGENTS = {"a-ref": "FW_Refactor_Developer", "a-lead": "FW_Paperclip_Lead"}


def iso(at):
    import datetime
    return datetime.datetime.utcfromtimestamp(at).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(n, issue="id-1", agent="a-ref", status="queued", created=NOW - 100, started=None, finished=None):
    return {"id": "run-%d" % n, "issueId": issue, "agentId": agent, "status": status, "createdAt": iso(created),
            "startedAt": iso(started) if started else None, "finishedAt": iso(finished) if finished else None}


# What the read of the runs covered. A short list is the whole history: fewer runs came back than were asked for.
SHORT = pressed.Window(count=3, oldest=NOW - 86400)


def where(runs, pressed_at=PRESSED, now=NOW, ticket="id-1", window=SHORT):
    return pressed.where_is(runs, ticket, pressed_at, AGENTS, now, window)


class WhereIsTest(unittest.TestCase):
    def test_queued_says_how_many_of_that_agents_runs_are_ahead(self):
        runs = [run(1, "id-9", status="running", started=NOW - 900, created=NOW - 900),       # running: ahead
                run(2, "id-8", created=NOW - 300),                                           # queued earlier: ahead
                run(3, "id-1", created=NOW - 200),                                           # this ticket's
                run(4, "id-7", created=NOW - 100),                                           # queued later: not ahead
                run(5, "id-6", agent="a-lead", status="running", started=NOW - 50, created=NOW - 50)]   # another agent: not ahead
        place = where(runs)
        self.assertEqual(place.state, pressed.QUEUED)
        self.assertEqual(place.sentence, "Waiting for FW_Refactor_Developer, 2 runs ahead.")

    def test_one_ahead_and_none_ahead_are_said_in_words(self):
        self.assertEqual(where([run(1, "id-9", status="running", started=NOW - 90, created=NOW - 90), run(2)]).sentence,
                         "Waiting for FW_Refactor_Developer, 1 run ahead.")
        self.assertEqual(where([run(2)]).sentence, "Waiting for FW_Refactor_Developer, next in line.")

    def test_running_says_for_how_many_minutes_and_by_whom(self):
        place = where([run(1, status="running", started=NOW - 12 * 60, created=NOW - 13 * 60)])
        self.assertEqual((place.state, place.sentence), (pressed.RUNNING, "Being worked on by FW_Refactor_Developer for 12 minutes."))

    def test_running_wins_over_queued(self):
        place = where([run(1, status="queued"), run(2, status="running", started=NOW - 60, created=NOW - 120)])
        self.assertEqual(place.state, pressed.RUNNING)

    def test_no_run_within_the_first_minutes_is_handed_on(self):
        place = where([], pressed_at=NOW - (pressed.NOBODY_AFTER_S - 1))
        self.assertEqual(place.state, pressed.HANDED_ON)
        self.assertIn("waiting to be picked up", place.sentence)

    def test_no_run_for_longer_is_nobody_on_it_in_plain_words(self):
        place = where([run(1, "id-other", status="running", started=NOW - 60, created=NOW - 60)], pressed_at=NOW - pressed.NOBODY_AFTER_S)
        self.assertEqual(place.state, pressed.NOBODY)
        self.assertIn("Nobody is working on this ticket", place.sentence)
        self.assertIn("something has gone wrong", place.sentence)

    def test_a_run_that_finished_since_the_press_starts_the_few_minutes_again(self):
        ended = [run(1, status="succeeded", created=NOW - 500, started=NOW - 480, finished=NOW - 60)]
        self.assertEqual(where(ended).state, pressed.HANDED_ON)
        ended = [run(1, status="failed", created=NOW - 900, started=NOW - 880, finished=NOW - pressed.NOBODY_AFTER_S - 10)]
        self.assertEqual(where(ended).state, pressed.NOBODY)

    def test_an_unknown_agent_is_an_agent_and_a_run_that_cannot_be_read_is_ignored(self):
        self.assertEqual(where([run(1, agent="zzz")]).sentence, "Waiting for an agent, next in line.")
        self.assertEqual(where([dict(run(1), createdAt="garbage"), "not a run", {}], pressed_at=NOW - 10).state, pressed.HANDED_ON)


def press(ticket="id-1", round_="1", state="done", pressed_at=PRESSED, since=1.0, identifier="ACM-1"):
    return PressRow(1, ticket, round_, since, "complete", "alice", pressed_at, "", "", state, [], identifier, "Title", "App", "A summary.")


def snapshot(*tickets):
    return Snapshot(labels={}, projects={}, tickets=tuple(tickets))


def ticket(round_="1", since=1.0, id_="id-1"):
    """A listed ticket whose stay (qa/stays.py) began at `since`."""
    return Ticket(id=id_, identifier="ACM-1", title="T", round=round_, waiting_since=since, stay_began=since)


class StandingTest(unittest.TestCase):
    def stand(self, presses, snap, now=NOW, closed=None):
        return [one.id for one in pressed.standing(presses, snap, now, closed or {})]

    def test_a_press_that_stands_and_whose_ticket_left_the_list_keeps_its_section(self):
        self.assertEqual(self.stand([press()], snapshot()), [1])
        self.assertEqual(self.stand([press(state="unconfirmed")], snapshot()), [1])

    def test_it_ends_when_the_ticket_carries_a_waiting_label_again(self):
        self.assertEqual(self.stand([press()], snapshot(ticket("1", since=5.0))), [])
        self.assertEqual(self.stand([press()], snapshot(ticket("2", since=1.0))), [])

    def test_a_list_read_before_the_press_still_shows_the_ticket_pressed(self):
        self.assertEqual(self.stand([press(since=1.0)], snapshot(ticket("1", since=1.0))), [1])

    def test_it_ends_after_the_bound_when_closed_and_when_not_a_standing_state(self):
        self.assertEqual(self.stand([press(pressed_at=NOW - pressed.PRESSED_KEPT_S)], snapshot()), [])
        self.assertEqual(self.stand([press()], snapshot(), closed={"id-1": NOW - 10}), [])
        self.assertEqual(self.stand([press(state="superseded")], snapshot()), [])
        self.assertEqual(self.stand([press(state="inflight")], snapshot()), [])

    def test_a_closing_found_before_a_later_press_of_the_same_ticket_does_not_end_that_press(self):
        self.assertEqual(self.stand([press(pressed_at=NOW - 100)], snapshot(), closed={"id-1": NOW - 500}), [1])
        self.assertEqual(self.stand([press(pressed_at=NOW - 100)], snapshot(), closed={"id-1": NOW - 50}), [])

    def test_a_press_with_no_kept_head_cannot_be_drawn(self):
        self.assertEqual(self.stand([press(identifier="")], snapshot()), [])


class DefensiveTest(unittest.TestCase):
    def test_a_run_row_with_odd_fields_is_skipped_and_never_raises(self):
        odd = [{"id": "r", "issueId": ["id-1"], "agentId": {"a": 1}, "status": "queued", "createdAt": iso(NOW - 10)},
               {"id": "r2", "issueId": "id-1", "agentId": ["x"], "status": ["running"], "createdAt": 5, "startedAt": {"x": 1}},
               {"id": "r3", "issueId": "id-1", "agentId": None, "status": 7, "createdAt": "garbage", "finishedAt": [1]},
               {"issueId": {}, "agentId": 3}, None, 5, "text"]
        for rows in (odd, odd + [run(9)]):
            place = where(rows, pressed_at=NOW - 10)
            self.assertIn(place.state, (pressed.HANDED_ON, pressed.QUEUED))
        self.assertEqual(where(odd, pressed_at=NOW - 10).state, pressed.HANDED_ON)

    def test_slim_keeps_strings_only(self):
        self.assertEqual(pressed.slim({"id": "r", "agentId": {"a": 1}, "issueId": "i", "status": 3})["agentId"], None)
        self.assertEqual(pressed.slim({"issueId": "i"})["issueId"], "i")


class LimitTest(unittest.TestCase):
    def test_the_read_is_the_newest_200_runs(self):
        self.assertEqual(pressed.RUNS_LIMIT, 200)


class RunsReadTest(unittest.TestCase):
    def test_it_survives_the_store(self):
        kept = pressed.RunsRead(runs=(run(1),), closed=(("id-3", NOW),), window=pressed.Window(200, NOW - 50))
        self.assertEqual(pressed.RunsRead.from_json(kept.to_json()), kept)
        self.assertIsNone(pressed.RunsRead.from_json("not json"))

    def test_a_kept_body_from_before_the_window_was_kept_still_reads_and_says_nothing_of_how_far_back_it_reached(self):
        old = '{"runs": [], "closed": []}'
        self.assertEqual(pressed.RunsRead.from_json(old), pressed.RunsRead(runs=(), closed=(), window=pressed.Window()))
        self.assertFalse(pressed.Window().reaches(PRESSED))


FULL = pressed.RUNS_LIMIT


class NotKnownTest(unittest.TestCase):
    """The board's recent runs may not reach back to the press: then where the ticket is is not known, never "nobody"."""

    def newer(self, seconds_after_press=60):
        return pressed.Window(count=FULL, oldest=PRESSED + seconds_after_press)

    def test_a_full_window_newer_than_the_press_with_no_run_for_the_ticket_is_not_known_with_the_words(self):
        place = where([run(1, "id-other", status="running", started=NOW - 60, created=NOW - 60)], window=self.newer())
        self.assertEqual(place.state, pressed.NOT_KNOWN)
        self.assertEqual(place.sentence, "The board's recent runs do not reach back to when this was pressed, so where it is cannot be told.")
        self.assertNotIn("Nobody", place.sentence)

    def test_a_full_window_that_reaches_back_to_the_press_says_nobody(self):
        for oldest in (PRESSED, PRESSED - 1, PRESSED - 86400):
            place = where([run(1, "id-other", status="running", started=NOW - 60, created=NOW - 60)], window=pressed.Window(FULL, oldest))
            self.assertEqual(place.state, pressed.NOBODY, oldest)

    def test_a_short_list_is_the_whole_history_and_says_nobody_however_new_its_oldest_run(self):
        place = where([], window=pressed.Window(count=FULL - 1, oldest=PRESSED + 60))
        self.assertEqual(place.state, pressed.NOBODY)
        self.assertEqual(where([], window=pressed.Window(count=0, oldest=None)).state, pressed.NOBODY)

    def test_the_first_minutes_are_handed_on_in_both_cases(self):
        for window in (self.newer(), pressed.Window(FULL, PRESSED - 10), SHORT):
            self.assertEqual(where([], pressed_at=NOW - (pressed.NOBODY_AFTER_S - 1), window=dataclasses.replace(window, oldest=NOW)).state,
                             pressed.HANDED_ON)

    def test_a_run_for_the_ticket_is_read_as_before_whatever_the_window(self):
        for window in (self.newer(), SHORT, pressed.Window()):
            self.assertEqual(where([run(1)], window=window).state, pressed.QUEUED)
            self.assertEqual(where([run(1, status="running", started=NOW - 30, created=NOW - 60)], window=window).state, pressed.RUNNING)
            ended = [run(1, status="failed", created=NOW - 900, started=NOW - 880, finished=NOW - pressed.NOBODY_AFTER_S - 10)]
            self.assertEqual(where(ended, window=window).state, pressed.NOBODY)

    def test_a_full_window_with_no_readable_time_does_not_reach_back(self):
        self.assertEqual(where([], window=pressed.Window(FULL, None)).state, pressed.NOT_KNOWN)

    def test_the_window_is_judged_by_its_oldest_run_against_the_press_not_the_clock(self):
        self.assertEqual(where([], now=NOW + 5000, window=pressed.Window(FULL, PRESSED + 1)).state, pressed.NOT_KNOWN)


if __name__ == "__main__":
    unittest.main()


class StoreKeepsTheHeadTest(unittest.TestCase):
    def setUp(self):
        import os, tempfile, shutil
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "p.sqlite3")

    def test_a_press_keeps_the_head_its_section_is_drawn_from(self):
        from qa.store import Store
        store = Store(self.path)
        pid = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=NOW, commit="",
                                 identifier="ACM-1", title="Title", project="App", summary="Sum.")
        store.finish_press(pid, "ok", presses.ENDED_LANDED)
        found = store.live_press("id-1", "1")
        self.assertEqual((found.identifier, found.title, found.project, found.summary), ("ACM-1", "Title", "App", "Sum."))

    def test_a_file_made_before_the_head_was_kept_gets_the_columns(self):
        import sqlite3
        from qa.store import Store
        conn = sqlite3.connect(self.path)
        conn.execute("create table presses (id integer primary key autoincrement, ticket text not null, round text not null, "
                     "since real not null, kind text not null, username text not null, pressed_at real not null, "
                     "commit_sha text not null, answer text not null default '', state text not null default 'inflight', "
                     "draft_ids text not null default '[]')")
        conn.execute("insert into presses (ticket, round, since, kind, username, pressed_at, commit_sha) values ('id-1','1',1,'complete','alice',5,'')")
        conn.commit()
        conn.close()
        found = Store(self.path).all_presses()
        self.assertEqual([(one.ticket, one.identifier) for one in found], [("id-1", "")])
        Store(self.path)       # opening it again changes nothing


class KeptRunsTest(StoreKeepsTheHeadTest):
    def test_the_runs_are_kept_and_a_failed_read_leaves_them_as_they_were(self):
        from qa.store import Store
        store = Store(self.path)
        self.assertIsNone(store.load_board_runs())
        store.save_board_runs(NOW, pressed.RunsRead(runs=(run(1),)).to_json())
        store.save_board_runs_problem(NOW + 5, "the board did not answer")
        kept = store.load_board_runs()
        self.assertEqual((kept.read_at, kept.problem, kept.tried_at), (NOW, "the board did not answer", NOW + 5))
        self.assertEqual(len(pressed.RunsRead.from_json(kept.body).runs), 1)


class FakeBoardRunsTest(unittest.TestCase):
    def test_the_fake_answers_the_newest_runs_first_and_cuts_at_the_limit(self):
        from qa.fakes.board import FakeBoard
        board = FakeBoard()
        board.run_rows = [run(1, created=NOW - 300), run(2, created=NOW - 100), run(3, created=NOW - 200)]
        self.assertEqual([r["id"] for r in board.runs(10).value], ["run-2", "run-3", "run-1"])
        self.assertEqual([r["id"] for r in board.runs(2).value], ["run-2", "run-3"])
