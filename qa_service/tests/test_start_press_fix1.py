"""W-J1 fix-forward 1: what real-browser QA found of the Start press, and the spec owner's two rulings after it.

1. A Start whose update landed and whose comment never did: by W-H16 it stands done (the ticket stands as the press sets it: fdr_start
   gone and, where the press wrote it, in_progress), its section kept with the remark, its notes back as unsent drafts (W-H15). With an
   open blocker the press writes no status, so "stands as the press sets it" is the label gone alone, which is W-H15's own case: recorded as
   not having reached the ticket, the notes back and shown under the notes on tickets no longer waiting.
2. The pressed section of a Start says which outcome the press had, from the press record (its `waits_on`), on every draw.
3. A Start pressed from a page drawn while the switch was on, after it went off, says so in its section.
4. Start refuses when the fresh read finds fdr_start gone: the ticket was started or moved by another hand.
5. "It waits on ..." is said only of a blocked-by link (blockerAttention.reason "active_dependency", or no reason given).
Through the WSGI app against the fake board; every value is made up."""
import os
import re
import shutil
import sqlite3
import tempfile

import helpers
import test_notes_presses as tn
import test_pressed_page as tp
import test_start_press as ts
from qa import presses, waiting
from qa.store import Store

STARTED_SAID = "Started: fdr_start was cleared and the ticket set in progress with its builder."
WAITS_SAID = ("fdr_start was cleared and the ticket left as it was: when Start was pressed it waited on ACM-40, which was still open, "
              "and it begins by itself when that one closes.")
GONE = "it has already been started or moved by another hand"


def article(text, identifier):
    found = re.search(r'<article[^>]*>\s*<h3>\s*<a[^>]*>%s</a>.*?</article>' % re.escape(identifier), text, re.S)
    assert found, identifier
    return found.group(0)


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&mdash;", "-").replace("&#39;", "'")


class Case(ts.Case):
    refresh_on = False

    def setUp(self):
        super().setUp()
        self.registry_store().set_switch("self-refresh", self.refresh_on)

    def lose_the_comment(self, n, note="riding zzq"):
        self.page()
        self.board.answer_lost["update_issue"] = "update without its comment"     # the board's first write only
        said = self.press(n, note=note).text
        self.assertIn("Start has not landed yet.", said)
        self.board.answer_lost.discard("update_issue")
        self.clock.forward(131)

    def press_record(self, n):
        return self.registry_store().latest_press("id-%d" % n, "start")

    def board_step(self):
        """The read of the board behind an open page's poll (W-H7): the board step, with no open of the page before it."""
        self.registry_store().set_switch("self-refresh", True)
        self.assertEqual(self.client.get("/view/version", tn.HOST).status, 200)
        self.assertGreater(self.fake.run_behind(), 0)


class LostCommentTest(Case):
    """Finding 1."""

    def check_landed_unsent(self, step_first):
        self.lose_the_comment(30)
        if step_first:                                          # QA's order: the board step's read settles it before the page opens
            self.board_step()
        else:
            self.page()
            self.fake.run_behind()
        record = self.press_record(30)
        self.assertEqual(record.state, "done")
        self.assertTrue(presses.landed_unsent(record))
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("riding zzq", False)])
        text = self.page()
        section = plain(tn.section(text, "t-ACM-30"))
        self.assertIn("Start - pressed by alice", section)
        self.assertIn("Start itself landed on ACM-30 (fdr_start was off it and it was in progress when it was read, as the press sets it), "
                      "but its comment did not reach the ticket, so the notes that went with it are your unsent drafts again", section)
        self.assertIn("riding zzq", section)                    # his draft again, shown in the ticket's own section
        self.assertIn("ACM-30", plain(article(text, "ACM-30")))
        self.assertNotIn("handed on and in progress", section)

    def test_open_first_it_stands_done_with_its_section_and_the_note_comes_back(self):
        self.check_landed_unsent(False)

    def test_board_step_first_it_stands_done_with_its_section_and_the_note_comes_back(self):
        self.check_landed_unsent(True)

    def test_with_an_open_blocker_the_label_gone_alone_is_w_h15s_case_and_the_note_comes_back_shown(self):
        for step_first in (False, True):
            with self.subTest(step_first=step_first):
                self.setUp()
                self.lose_the_comment(31, note="blocked zzq")
                self.board.issues["id-31"]["status"] = "in_progress"     # even so: this press wrote no status, so it is not its doing
                if step_first:
                    self.board_step()
                else:
                    self.page()
                    self.fake.run_behind()
                record = self.press_record(31)
                self.assertEqual((record.state, record.unsent_at is not None), ("superseded", True))
                self.assertEqual([d.body for d in self.drafts()], ["blocked zzq"])
                planning = plain(self.page(path="/?tab=planning"))
                self.assertIn("The comment of Start did not reach ACM-31", planning)
                self.assertIn("blocked zzq", planning)

    def test_another_hand_moving_the_ticket_instead_is_not_said_to_be_the_press(self):
        self.lose_the_comment(30)
        self.board.issues["id-30"]["status"] = "todo"                    # not as the press sets it
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.press_record(30).state, "superseded")
        self.assertEqual([d.body for d in self.drafts()], ["riding zzq"])


NOT_CONFIRMED = "Start on ACM-31 could not be confirmed: its label is off the ticket but its comment did not reach it."


class NotConfirmedTest(Case):
    """Ruling 6: a Start with a blocker open and no note, its label gone and its comment not on the ticket (W-H15's case), is said once at
    the top of the notes on tickets no longer waiting, for a day, as W-H15's taken-back sentence is."""

    def settle_unsent(self, n, note=""):
        self.lose_the_comment(n, note=note)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.press_record(n).state, "superseded")

    def test_it_is_said_to_the_presser_at_the_top_of_the_notes_block_for_a_day(self):
        self.settle_unsent(31)
        self.assertEqual(self.drafts(), [])
        self.assertEqual(plain(tn.section(self.page(path="/?tab=planning"), "orphans")).count(NOT_CONFIRMED), 1)
        self.assertNotIn(NOT_CONFIRMED, plain(self.page(self.sign_in("carol"), path="/?tab=planning")))   # as W-H15's: to the presser
        self.clock.forward(86400)
        self.assertNotIn(NOT_CONFIRMED, plain(self.page(path="/?tab=planning")))

    def test_with_a_note_it_is_w_h15s_sentence_with_the_note_and_not_this_one(self):
        self.settle_unsent(31, note="a note zzq")
        planning = plain(tn.section(self.page(path="/?tab=planning"), "orphans"))
        self.assertIn("The comment of Start did not reach ACM-31", planning)
        self.assertNotIn("could not be confirmed", planning)

    def test_a_start_with_no_blocker_and_no_note_moved_by_another_hand_says_nothing(self):
        self.lose_the_comment(30, note="")
        self.board.issues["id-30"]["status"] = "todo"                    # not as the press sets it: another hand's
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.press_record(30).state, "superseded")
        for path in ("/", "/?tab=planning"):
            self.assertNotIn("could not be confirmed", plain(self.page(path=path)))


class HeadPointerTest(NotConfirmedTest):
    """Refactor pass, QA's observation: the ticket's section leaves the tab he pressed in, and what became of the press and its note was
    said only in the Planning tab. The head of the board, drawn on every tab, says it and links to where his note is."""
    test_it_is_said_to_the_presser_at_the_top_of_the_notes_block_for_a_day = None
    test_with_a_note_it_is_w_h15s_sentence_with_the_note_and_not_this_one = None
    test_another_press_in_the_same_case_says_nothing_new = None
    test_a_start_with_no_blocker_and_no_note_moved_by_another_hand_says_nothing = None

    def head(self, client=None, path="/?tab=p-p1"):
        text = self.page(client, path=path)
        return text[text.index("<h2>Waiting for you</h2>"):text.index('<nav class="qa-tabs"')]

    def test_with_a_note_the_head_says_it_on_his_tab_and_links_to_the_note(self):
        self.settle_unsent(31, note="a note zzq")
        head = self.head()
        self.assertIn(NOT_CONFIRMED + " What you wrote for it is your unsent draft again, under Notes on tickets that are no longer "
                      "waiting in the Planning tab.", plain(head))
        link = re.search(r'<a href="([^"]+)">Notes on tickets that are no longer waiting</a>', head).group(1)
        self.assertEqual(link, "/?tab=planning#acts-orphans")
        self.assertIn('id="acts-orphans"', self.page(path=link.split("#")[0]))
        self.assertNotIn("could not be confirmed", self.head(self.sign_in("carol")))          # to the presser only
        self.post("/note", ticket="id-31", round="start", note_id=str(self.drafts()[0].id), do="delete")
        self.assertNotIn("could not be confirmed", self.head())                              # the note gone, there is nothing to point at

    def test_without_a_note_the_head_says_the_sentence_for_a_day_and_links_nowhere(self):
        self.settle_unsent(31)
        self.assertIn(NOT_CONFIRMED, plain(self.head()))
        self.assertNotIn("Notes on tickets", self.head())
        self.clock.forward(86400)
        self.assertNotIn("could not be confirmed", self.head())

    def test_the_page_that_keeps_itself_current_draws_it_and_knows_it_changed(self):
        self.registry_store().set_switch("self-refresh", True)
        self.page()
        before = self.client.get("/view/version", tn.HOST).text
        self.settle_unsent(31)
        self.assertIn(NOT_CONFIRMED, plain(self.client.get("/view/board", tn.HOST).text))
        self.assertNotEqual(re.search(r'"version": "(\w+)"', self.client.get("/view/version", tn.HOST).text).group(1),
                            re.search(r'"version": "(\w+)"', before).group(1))

    def test_another_press_in_the_same_case_says_nothing_new(self):
        self.page()
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-2", kind="accept", inplace=True)              # Accept on ACM-2, nothing of it reached the board
        self.board.write_lost.clear()
        self.board.rows_by_label["label-2"] = []
        self.board.issues["id-2"] = dict(self.board.issues["id-2"], labels=[], labelIds=[])   # another hand took the label
        self.clock.forward(131)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.registry_store().latest_press("id-2", "2").state, "superseded")
        self.assertNotIn("could not be confirmed", plain(self.page(path="/?tab=planning")))


class OutcomeTest(Case):
    """Finding 2: the pressed section says the outcome on its first draw, on a redraw and on a reload, from the record."""

    def draws(self, n):
        """The section as the press answers it, as the page's watch asks for it, and as a reload draws it, before and after a read."""
        self.page()
        first = self.press(n).text
        found = [("answer", first), ("redraw", self.client.get("/section?key=t-ACM-%d" % n, tn.HOST).text), ("reload", self.page())]
        self.fake.run_behind()
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        found += [("redraw after a read", self.client.get("/section?key=t-ACM-%d" % n, tn.HOST).text), ("reload after a read", self.page())]
        return found

    def draws_with_and_without_refresh(self, n):
        for refresh in (False, True):                  # the page that keeps itself current draws the same block with its prints
            self.setUp()
            self.registry_store().set_switch("self-refresh", refresh)
            for name, text in self.draws(n):
                yield "%s, self-refresh %s" % (name, refresh), text

    def test_no_blocker_it_says_started_on_every_draw(self):
        for name, text in self.draws_with_and_without_refresh(30):
            with self.subTest(name):
                self.assertIn(STARTED_SAID, plain(text))
                self.assertNotIn(WAITS_SAID, plain(text))
                head = plain(article(text, "ACM-30") if name.startswith("reload") else text)    # the answer and a redraw: the block alone
                self.assertNotIn("Not started.", head)
                self.assertIn("Started.", head)
                self.assertNotIn("Waiting", head)

    def test_open_blocker_it_says_it_waits_on_the_blocker_on_every_draw(self):
        for name, text in self.draws_with_and_without_refresh(31):
            with self.subTest(name):
                self.assertIn(WAITS_SAID, plain(text))
                self.assertNotIn(STARTED_SAID, plain(text))
                head = plain(article(text, "ACM-31") if name.startswith("reload") else text)
                self.assertNotIn("Not started.", head)
                self.assertNotIn("Started.", head)
                self.assertNotIn("which is still open. Once started", head)
                self.assertIn("Start pressed while it waited on ACM-40.", head)      # as of the press: true when ACM-40 has closed

    def test_the_outcome_is_kept_on_the_record_as_data(self):
        self.page()
        self.press(30)
        self.press(31)
        self.assertEqual(presses.start_waits(self.press_record(30)), ())
        self.assertEqual(presses.start_waits(self.press_record(31)), ("ACM-40",))
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIsNone(self.registry_store().latest_press("id-1", "1").waits_on)      # null for every other press, as before W-J1

    def where_is_after_five_minutes(self, n):
        self.page()
        self.press(n)
        self.clock.forward(400)
        self.page()
        self.fake.run_behind()
        self.clock.forward(5)
        return plain(tn.section(self.page(), "t-ACM-%d" % n))

    def test_no_run_with_a_blocker_open_says_only_that_it_is_as_it_should_be(self):
        said = self.where_is_after_five_minutes(31)
        self.assertIn("No run is working on this ticket or waiting for it, as it should be: when Start was pressed it waited on ACM-40", said)
        self.assertNotIn("something has gone wrong", said)

    def test_no_run_with_no_blocker_says_only_that_something_has_gone_wrong(self):
        said = self.where_is_after_five_minutes(30)
        self.assertIn("something has gone wrong", said)
        self.assertNotIn("as it should be", said)

    def test_when_the_blocker_closes_and_the_board_starts_it_the_where_it_is_line_follows_the_board(self):
        self.where_is_after_five_minutes(31)
        self.board.issues["id-31"]["status"] = "in_progress"                 # the board started it once ACM-40 closed
        at = tp.iso(self.clock.now - 30)
        self.board.run_rows = [{"id": "run-1", "issueId": "id-31", "agentId": "a-builder", "status": "running", "createdAt": at,
                                "startedAt": at, "finishedAt": None}]
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        said = plain(tn.section(self.page(), "t-ACM-31"))
        self.assertIn("Being worked on by FW_Parallel_Developer", said)
        self.assertIn(WAITS_SAID, said)                                      # what the press did, said as of the press
        self.assertIn("Start pressed while it waited on ACM-40.", said)
        self.assertNotIn("No run is working", said)

    def test_right_after_the_press_a_blocked_start_is_not_said_handed_on(self):
        self.page()
        self.press(31)
        self.fake.run_behind()
        self.clock.forward(5)
        said = plain(tn.section(self.page(), "t-ACM-31"))
        self.assertNotIn("Handed on", said)


class OldRecordTest(helpers.unittest.TestCase):
    def test_a_store_made_before_gets_the_column_and_other_presses_keep_none(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        path = os.path.join(root, "old.sqlite3")
        Store(path)
        with sqlite3.connect(path) as conn:
            conn.execute("alter table presses drop column waits_on")
        store = Store(path)
        recorded = store.record_press(ticket="id-1", round="1", since=1.0, kind="complete", username="alice", now=2.0, commit="")
        self.assertIsNone(presses.start_waits(store.all_presses()[0]))
        self.assertTrue(recorded)


class SwitchedOffPressTest(Case):
    """Finding 3."""

    def test_a_start_pressed_from_a_page_drawn_with_the_switch_on_says_start_is_switched_off(self):
        self.page()
        drawn = helpers.drawn_stay(self.registry_store(), "id-30", "start")
        self.registry_store().set_switch(ts.SWITCH, False)
        response = self.post("/press", inplace=True, drawn=drawn, ticket="id-30", kind="start")
        self.assertIn("Start is switched off", response.text)
        self.assertIn('id="acts-top"', response.text)              # at the top: the page no longer draws the stage
        self.assertEqual(self.board.writes, [])

    def test_switched_off_the_stage_is_not_drawn_from_the_list_kept_while_it_was_on(self):
        self.page()
        self.fake.run_behind()
        self.registry_store().set_switch(ts.SWITCH, False)
        self.board.calls.clear()
        text = self.page()                                          # no read since: the kept list still holds the tickets
        self.assertNotIn("ACM-30", text)
        self.assertNotIn("Not started", text)
        tab = re.search(r'data-qa-tab="p-p1"[^>]*>[^<]*<span class="qa-count">(\d+)', text).group(1)
        self.assertEqual(tab, "2")                                  # ACM-1 and ACM-2, as before W-J1
        self.assertNotIn("ACM-30", self.client.get("/section?key=t-ACM-30", tn.HOST).text)


class LabelGoneTest(Case):
    """Ruling 4: the fresh read finds fdr_start gone."""

    def check(self, note, listed):
        self.page()
        drawn = helpers.drawn_stay(self.registry_store(), "id-30", "start")
        gone = dict(self.board.issues["id-30"], labels=[], labelIds=[], status="in_progress")
        self.board.issues["id-30"] = gone
        if not listed:                                           # a read made since: the kept list no longer holds it
            self.board.rows_by_label["label-5"] = [ts.start_row(31, blockers=1, blocker="ACM-40")]
            self.clock.forward(61)
            self.page()
            self.fake.run_behind()
        fields = {"note": note} if note else {}
        response = self.post("/press", inplace=True, drawn=drawn, ticket="id-30", kind="start", **fields)
        self.assertIn(GONE, response.text)
        self.assertIn("Nothing was sent", response.text)
        self.assertEqual([one for one in self.board.writes if one["call"] in ("update_issue", "add_comment")], [])
        self.assertIsNone(self.registry_store().latest_press("id-30", "start"))
        self.assertEqual([d.body for d in self.drafts() if d.ticket == "id-30"], [note] if note else [])

    def test_still_in_the_kept_list_with_a_note(self):
        self.check("keep this zzq", True)

    def test_still_in_the_kept_list_without_a_note(self):
        self.check("", True)

    def test_gone_from_the_kept_list_with_a_note(self):
        self.check("keep this zzq", False)

    def test_gone_from_the_kept_list_without_a_note(self):
        self.check("", False)


class BlockerReasonTest(helpers.unittest.TestCase):
    """Ruling 5: only a blocked-by link is said as waiting; an open child is not."""

    def blockers(self, **attention):
        row = ts.start_row(30)
        row["blockerAttention"] = attention
        one, = waiting.start_tickets_from([row], {}, "ACM", set())[0]
        return one.blockers, one.blocker

    def test_an_active_dependency_is_said(self):
        self.assertEqual(self.blockers(unresolvedBlockerCount=1, sampleBlockerIdentifier="ACM-40", reason="active_dependency",
                                       state="blocked"), (1, "ACM-40"))

    def test_an_open_child_is_not_said(self):
        self.assertEqual(self.blockers(unresolvedBlockerCount=1, sampleBlockerIdentifier="ACM-41", reason="active_child",
                                       state="covered"), (0, ""))

    def test_a_reason_this_page_does_not_know_is_not_said(self):
        self.assertEqual(self.blockers(unresolvedBlockerCount=1, sampleBlockerIdentifier="ACM-41", reason="something_new"), (0, ""))

    def test_a_row_with_no_reason_is_taken_as_a_dependency(self):
        self.assertEqual(self.blockers(unresolvedBlockerCount=1, sampleBlockerIdentifier="ACM-40"), (1, "ACM-40"))

    def test_on_the_page_an_open_child_says_nothing_of_waiting(self):
        case = ts.PageTest("test_the_section_says_the_open_blocker_from_the_list_row_and_that_it_begins_by_itself")
        case.setUp()
        try:
            case.board.rows_by_label["label-5"] = [ts.start_row(31, blockerAttention={
                "unresolvedBlockerCount": 1, "sampleBlockerIdentifier": "ACM-41", "reason": "active_child", "state": "covered"})]
            case.clock.forward(61)
            case.page()
            case.fake.run_behind()
            text = case.page()
            self.assertIn("ACM-31", text)
            self.assertNotIn("It waits on", text)
        finally:
            case.tearDown()


if __name__ == "__main__":
    helpers.unittest.main()
