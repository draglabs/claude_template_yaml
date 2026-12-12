"""W-J20: the poll remembers its version (qa/version_memo.py). `/view/version` built the whole view to digest it at every poll; now the
answer is remembered per project and per what it depends on, and built again only when one of those moved. The rule: a remembered answer
is the one the build gives at that request, always. Proved here over generated boards and sequences of events, for every viewer, sub-tab,
phase and frame after each event, with the suites' check on (tests/helpers.py: every remembered answer is built again and compared, and
a difference is a 500); and the memo is shown to be used. Through the WSGI app against the fake board, on a fake clock; every value is
made up; the random boards are seeded."""
import json
import os
import random
import shutil
import sqlite3
from unittest import mock

import helpers

import test_lanes_refresh as tl
import test_notes_presses as tn
import test_start_press_fix1 as tf
from qa import pressed, presses, version_memo, view
from qa.fakes.board import BOTH
from qa.handlers import fresh as fresh_handlers
from qa.store import Store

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


class PagesVersionTest(Case):
    """The poll's answer is the version the page at that address was drawn at: a page asks, hears its own version, and draws nothing.
    (W-J21 drew a narrowed Archive's tab row by the tab its address names; the poll built its view with no tab, so such a page heard
    another version at every poll and drew itself again every 20 seconds, for nothing.)"""

    def test_a_page_hears_the_version_it_was_drawn_at_at_every_address(self):
        import itertools
        import re
        tabs = ("", "tab=planning", "tab=p-p1", "tab=p-p2", "tab=p-nothing")
        for parts in itertools.product(tabs, ("", "sub=archive"), ("", "phase=goal-1", "phase=goal-2"), ("", "frame=1")):
            address = "?" + "&".join(part for part in parts if part)
            with self.subTest(address):
                drawn = re.search(r'data-qa-version="([0-9a-f]+)"', self.page(path="/" + address)).group(1)
                self.assertEqual(self.poll(self.client, address)["version"], drawn)
                self.assertEqual(self.poll(self.client, address)["version"], drawn)         # and the remembered one


class FramedTest(tf.Case):
    """The bubble's window and the page do not share a remembered version: where a line of the head links into the page (a Start that
    could not be confirmed, to his note of it) the two are drawn with different addresses, and each hears its own."""

    def test_the_window_and_the_page_each_hear_their_own_version(self):
        self.lose_the_comment(31, note="a note zzq")
        self.board.issues["id-31"]["status"] = "in_review"           # W-J22: moved by another hand: W-H15's case, said at the head
        self.page()
        self.fake.run_behind()
        found = {}
        for address in ("", "?frame=1", "", "?frame=1"):
            answer = self.client.get("/view/version" + address, HOST)
            self.assertEqual(answer.status, 200, answer.text[:300])        # the check: a remembered answer is the build's
            found.setdefault(address, set()).add(json.loads(answer.text)["version"])
        self.assertEqual([len(one) for one in found.values()], [1, 1])
        self.assertNotEqual(found[""], found["?frame=1"])
        self.assertGreater(self.app.version_memo.used, 0)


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

    def stepped(self, until, sizes):
        """The clock forward to `until` in random steps of these sizes, a poll by someone after each (the check on): how many
        different versions alice's whole board went through on the way."""
        seen = {self.poll(self.client)["version"]}
        while self.clock() < until:
            self.clock.forward(min(self.rng.choice(sizes) * self.rng.uniform(0.5, 1.5), until - self.clock()))
            self.poll(self.rng.choice((self.client, self.viewer)), self.rng.choice(("", "?phase=goal-1")))
            seen.add(self.poll(self.client)["version"])
        return len(seen)

    def pressed(self, number, round_, label, kind):
        return self.store().record_press(ticket="id-%d" % number, round=round_, since=self.stay_of(number, label), kind=kind,
                                         username="alice", now=self.clock(), commit="", identifier="ACM-%d" % number, title="T",
                                         project="App", summary="", project_id="p1")

    def test_the_clock_in_steps_of_every_size_across_each_kind_of_turn(self):
        # Not at the turns the code lists (the test above proves those, and only those: a turn left out of view.clock_turns is one it
        # never visits). Here each kind of turn is crossed by a clock moved in steps that know nothing of it, with nothing written
        # meanwhile: the built version moves at it, and a remembered answer that did not is found wrong by the check (a 500).
        store, used, day = self.store(), self.memo().used, pressed.PRESSED_KEPT_S
        small, large = (0.001, 0.3, 7.0, 45.0), (0.3, 45.0, 400.0, 3600.0)
        self.save(note="a draft")
        # Finish this press: its comment seen with the label still on, offered ten minutes on; a finish sent and held, offered again two on.
        first = self.pressed(1, "1", "fdr_qa_1", "complete")
        store.finish_press(first, "200", presses.ENDED_LANDED)
        store.mark_comment_seen(first, self.clock())
        self.assertEqual(self.stepped(self.clock() + presses.FINISH_AFTER_S + 60, small), 2)
        store.add_finish(first, self.clock(), "alice", "no answer after 30 s", held=True)
        self.assertEqual(self.stepped(self.clock() + presses.GIVE_BACK_AFTER_S + 60, small), 2)
        # A press that landed and left its list stands for a day from when it was pressed.
        landed = self.clock()
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        self.refresh()
        # A held press said not to have reached its ticket three hours on: that sentence's day is its own, not the press's.
        third = self.pressed(20, "planning", "fdr_question", "write")
        store.mark_unconfirmed(third, self.clock(), "no answer after 30 s")
        self.stepped(landed + 3 * 3600, large)
        self.assertTrue(store.unsent_press(third, self.clock(), "the label is gone", presses.ENDED_DID_NOT_REACH))
        unsent = self.clock()
        self.assertEqual(self.stepped(landed + day - 1800, large), 1)
        self.assertEqual(self.stepped(landed + day + 1800, large), 2)          # the landed press's day ends: its section goes
        self.assertEqual(self.stepped(unsent + day - 1800, large), 1)
        self.assertEqual(self.stepped(unsent + day + 1800, large), 2)          # the sentence's day ends
        self.assertGreater(self.memo().used - used, 100)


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


class StoreFileTest(helpers.Workspace):
    """The connection the store keeps open for its revision (store.revision) changes nothing an installer does with the file: a copy
    of the `.sqlite3` file alone holds every finished write, as it did when each call's close was the file's last; and a file put in
    the store's place under the running service is another revision, followed from then on."""

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.data, "alpha.sqlite3")
        self.store = Store(self.path)

    def drafts_in(self, path):
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            return [row[0] for row in conn.execute("select body from drafts order by id")]
        finally:
            conn.close()

    def test_a_copy_of_the_file_alone_holds_every_finished_write_while_the_revision_is_watched(self):
        self.store.revision()
        for number in range(3):
            self.store.save_draft("alice", "id-1", "1", "note %d" % number, 1000.0 + number)
            self.store.revision()
        copy = os.path.join(self.tmp, "copy.sqlite3")
        shutil.copyfile(self.path, copy)                    # the file alone: no -wal, no -shm
        self.assertEqual(self.drafts_in(copy), ["note 0", "note 1", "note 2"])
        self.assertEqual(os.path.getsize(self.path + "-wal"), 0)       # nothing an older file put beside it could have replayed

    def test_a_write_moves_the_revision_and_a_read_or_a_rollback_does_not(self):
        first = self.store.revision()
        self.store.drafts_of("alice")
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.execute("begin immediate")
        conn.execute("delete from drafts")
        conn.execute("rollback")
        conn.close()
        self.assertEqual(self.store.revision(), first)
        self.store.save_draft("alice", "id-1", "1", "a note", 1000.0)
        second = self.store.revision()
        self.assertNotEqual(second, first)
        self.assertEqual(self.store.revision(), second)
        other = sqlite3.connect(self.path)                  # another process's connection is any connection but the watched one
        other.execute("delete from drafts")
        other.commit()
        other.close()
        self.assertNotEqual(self.store.revision(), second)
        self.assertNotEqual(Store(self.path).revision()[0], second[0])          # two Stores never share a number

    def test_a_file_put_in_the_stores_place_is_another_revision_and_is_followed(self):
        self.store.save_draft("alice", "id-1", "1", "before", 1000.0)
        before = self.store.revision()
        restored = os.path.join(self.tmp, "restored.sqlite3")
        shutil.copyfile(self.path, restored)
        with sqlite3.connect(restored) as conn:
            conn.execute("update drafts set body = 'restored'")
        conn.close()
        for suffix in ("-wal", "-shm"):
            if os.path.exists(self.path + suffix):
                os.remove(self.path + suffix)
        os.replace(restored, self.path)
        self.assertEqual([one.body for one in self.store.drafts_of("alice")], ["restored"])
        replaced = self.store.revision()
        self.assertNotEqual(replaced, before)
        self.assertEqual(self.store.revision(), replaced)
        self.store.save_draft("alice", "id-1", "1", "after", 1001.0)
        self.assertNotEqual(self.store.revision(), replaced)
