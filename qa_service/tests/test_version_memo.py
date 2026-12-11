"""W-J20: the poll remembers its version (qa/version_memo.py). `/view/version` built the whole view to digest it at every poll; now the
answer is remembered per project and per what it depends on, and built again only when one of those moved. The rule: a remembered answer
is the one the build gives at that request, always. Proved here over generated boards and sequences of events, for every viewer, sub-tab,
phase and frame after each event, with the suites' check on (tests/helpers.py: every remembered answer is built again and compared, and
a difference is a 500); and the memo is shown to be used. Through the WSGI app against the fake board, on a fake clock; every value is
made up; the random boards are seeded."""
import dataclasses
import json
import random
from unittest import mock

import test_lanes_refresh as tl
import test_notes_presses as tn
from qa import pressed, presses, version_memo, view
from qa.fakes.board import BOTH
from qa.handlers import fresh as fresh_handlers

HOST = tn.HOST
STATUSES = ("in_progress", "in_review", "blocked", "todo")
ADDRESSES = [""] + ["?" + "&".join(part for part in (frame, sub, phase) if part)
                    for frame in ("", "frame=1") for sub in ("", "tab=p-p1&sub=archive") for phase in ("", "phase=goal-1")][1:]


class Case(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.viewer = self.sign_in("bob")
        self.refresh()
        self.refresh()

    def memo(self):
        return self.app.version_memo

    def poll(self, client, address=""):
        answer = client.get("/view/version" + address, HOST)
        self.assertEqual(answer.status, 200, answer.text[:300])
        return json.loads(answer.text)

    def everyone_everywhere(self):
        """Every person and address polled twice (the second is the memo's when nothing moved): each answer the memo gives is built
        again by the check and compared. What each answered, by (person, address)."""
        found = {}
        for name, client in (("alice", self.client), ("bob", self.viewer)):
            for address in ADDRESSES:
                first = self.poll(client, address)
                again = self.poll(client, address)
                self.assertEqual(first, again)
                found[(name, address)] = first
        return found


class UsedTest(Case):
    def test_a_poll_with_nothing_moved_does_not_build_the_view(self):
        self.poll(self.viewer)
        with mock.patch.object(view, "build", side_effect=AssertionError("built")) as build, \
                mock.patch.dict("os.environ", {version_memo.CHECK_ENV: "0"}):
            for _ in range(50):
                self.poll(self.viewer)
            self.clock.forward(20)
            self.poll(self.viewer)
        self.assertEqual(build.call_count, 0)

    def test_anything_drawn_written_builds_it_again(self):
        before = self.poll(self.client)
        self.save(note="a draft moves alice's version, not bob's")
        self.assertNotEqual(self.poll(self.client)["version"], before["version"])

    def test_the_check_catches_a_wrong_remembered_answer(self):
        self.poll(self.viewer)
        self.poll(self.viewer)
        memo = self.memo()
        (key, kept), = [(key, kept) for key, kept in memo._projects["alpha"].items() if key[0] == "bob"]
        memo._projects["alpha"][key] = kept.__class__(kept.registration, kept.revision, kept.after, kept.before,
                                                       version_memo.Answer("not-the-version", kept.result.listed, kept.result.boards))
        self.assertEqual(self.viewer.get("/view/version", HOST).status, 500)        # checked: a difference is an error
        with mock.patch.dict("os.environ", {version_memo.CHECK_ENV: "0"}):
            self.assertEqual(self.poll(self.viewer)["version"], "not-the-version")  # unchecked: that it is what answers

    def test_the_memo_is_bounded_per_project(self):
        for number in range(version_memo.PER_PROJECT + 10):
            self.poll(self.viewer, "?phase=p%d" % number)
        self.assertEqual(self.memo().size("alpha"), version_memo.PER_PROJECT)

    def test_a_turn_of_the_clock_is_never_crossed_with_a_remembered_answer(self):
        self.assertIsNone(version_memo.window([100.0], 100.0005))
        after, before = version_memo.window([10.0, 100.0, 500.0], 200.0)
        self.assertEqual((after, before), (100.0 + version_memo.TURN_EPS, 500.0 - version_memo.TURN_EPS))
        self.assertEqual(version_memo.window([], 5.0), (float("-inf"), float("inf")))


class EventsTest(Case):
    """After each event, every person, sub-tab, phase and frame: the memo's answer is the build's (the check), and the memo is used."""

    def setUp(self):
        super().setUp()
        self.rng = random.Random(20)

    def generated(self, count):
        rows = list(self.board.open_rows)
        for number in range(count):
            n = 300 + number
            rows.append(tl.open_row(n, self.rng.choice(STATUSES), self.rng.choice(("a-par", "a-ref", "a-orch", None)),
                                    project=self.rng.choice(("p1", "p2")), goalId=self.rng.choice((None, "goal-1", "goal-2")),
                                    activeRun={"id": "r%d" % n} if self.rng.random() < 0.3 else None))
        self.board.open_rows = rows

    def step(self, what):
        used = self.memo().used
        found = self.everyone_everywhere()
        self.assertGreater(self.memo().used, used, what)
        return found

    def test_a_sequence_of_events(self):
        self.generated(20)
        self.refresh()
        self.step("generated board")
        self.refresh()
        self.step("the list read again, the same")
        self.board.open_rows[-1]["status"] = "in_review"
        self.board.open_rows.append(tl.open_row(399, "todo", None))
        self.refresh()
        changed = self.step("the list read again, different")
        self.save(note="a draft")
        after_draft = self.step("a draft saved")
        self.assertNotEqual(after_draft[("alice", "")]["version"], changed[("alice", "")]["version"])
        self.assertEqual(after_draft[("bob", "")]["version"], changed[("bob", "")]["version"])     # his is not the viewer's
        self.post("/notify", ticket="id-1", round="1", note="a note sent", inplace=True)
        self.step("a note sent")
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        self.step("a press")
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-1", kind="complete", note="riding", inplace=True)
        self.board.write_lost.clear()
        self.step("a held press")
        self.clock.forward(presses.GIVE_BACK_AFTER_S + 1)
        self.step("the clock past the held press's give-back, before any read")
        self.page()
        self.step("a page open settles it")
        self.clock.forward(6 * 3600)
        self.step("six hours on, before a read")
        self.refresh()
        self.step("read again six hours on: slow cards")
        self.board.problems["open_tickets"] = "reading the open tickets could not be done: HTTP 502"
        self.board.problems["issues_with_label"] = "reading the labelled tickets could not be done: HTTP 502"
        self.clock.forward(61)
        self.refresh()
        self.step("a failing read")
        self.board.problems.clear()
        self.clock.forward(301)
        self.refresh()
        self.step("the board back")

    def test_the_clock_across_every_turn_of_the_kept_presses(self):
        # A press stands (a day), one whose comment is seen with its label still on (Finish this press after ten minutes, a finish held
        # two minutes), and a runs read growing stale: the clock is put just before and just after each turn the store holds.
        self.board.answer_lost["update_issue"] = BOTH
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.board.answer_lost.clear()
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        self.refresh()
        store = self.store()
        runs = store.load_board_runs()
        turns = sorted(set(view.clock_turns(store.all_presses(), runs)))
        self.assertIn(runs.read_at + pressed.RUNS_STALE_S, turns)          # the runs read growing stale
        for turn in turns:
            if turn <= self.clock():
                continue
            self.clock.forward(turn - self.clock() - 0.5)
            self.step("half a second before a turn")
            self.clock.forward(1.0)
            self.step("half a second after it")

class StaleClaimTest(Case):
    """Point 4's rule moves what is drawn with the clock and a write: a claim no request can still be sending is held at the next draw.
    The poll's memo must not hide it: the poll applies the rule before it reads the store's revision."""

    def stale_after_a_kept_version(self):
        import sqlite3
        from qa.store import Store
        self.poll(self.client)
        real = {name: getattr(Store, name) for name in ("delete_claimed", "hold_claim")}

        def boom(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")
        for name in real:
            setattr(Store, name, boom)
        try:
            self.assertEqual(self.post("/notify", ticket="id-1", round="1", note="sent, outcome unwritten", inplace=True).status, 500)
        finally:
            for name, was in real.items():
                setattr(Store, name, was)
        before = self.poll(self.client)
        self.assertEqual(self.poll(self.client), before)                        # kept, and used
        self.clock.forward(presses.STALE_INFLIGHT_S)
        return before

    def test_the_poll_holds_a_stale_claim_and_its_version_moves(self):
        before = self.stale_after_a_kept_version()
        with mock.patch.dict("os.environ", {version_memo.CHECK_ENV: "0"}):
            after = self.poll(self.client)
        self.assertNotEqual(after["version"], before["version"])
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [("sent, outcome unwritten", True)])

    def test_checked_the_same(self):
        before = self.stale_after_a_kept_version()
        self.assertNotEqual(self.poll(self.client)["version"], before["version"])


class NotKeptTest(Case):
    def test_a_build_during_which_the_store_moved_is_not_kept(self):
        real = fresh_handlers.built_answer

        def moving(request):
            answer = real(request)
            self.store().save_draft("alice", "id-1", "1", "written during the build", self.clock())
            return answer
        with mock.patch.object(fresh_handlers, "built_answer", side_effect=moving):
            self.poll(self.viewer)
        self.assertEqual(self.memo().size("alpha"), 0)

    def test_a_settings_change_is_a_new_registration(self):
        # A settings change makes the project a new registration (registry.current): a version kept under the one before is not used.
        memo, answer = version_memo.Memo(), version_memo.Answer("v", True, True)
        before, after = object(), object()
        memo.keep("alpha", "key", before, ("n", 1), (0.0, 10.0), answer)
        self.assertEqual(memo.find("alpha", "key", before, ("n", 1), 5.0), answer)
        self.assertIsNone(memo.find("alpha", "key", after, ("n", 1), 5.0))
        self.assertIsNone(memo.find("alpha", "key", before, ("n", 2), 5.0))         # the store moved
        self.assertIsNone(memo.find("alpha", "key", before, ("m", 1), 5.0))         # another file
        self.assertIsNone(memo.find("alpha", "key", before, ("n", 1), 10.0))        # the clock at a turn
        self.assertIsNone(memo.find("beta", "key", before, ("n", 1), 5.0))          # another project
