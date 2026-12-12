"""W-J1: the Start press, on today's page.

A ticket carrying `fdr_start` waits in a stage "Not started" in its project's tab until a presser presses Start: the press posts a
comment whose first line is `Start` with his notes, clears `fdr_start`, and sets `in_progress` when the fresh read of the ticket shows no
open blocker; with one open it leaves the status alone. Through the WSGI app against the fake board; every value is made up."""
import os
import re
import shutil
import sqlite3
import tempfile

import helpers
import test_notes_presses as tn
import test_view_page as tv
from qa import presses, switches, waiting
from qa.answer import Answer
from qa.fakes.board import BOTH
from qa.fakes.services import FakeServices
from qa.wsgi import App

HOST = tn.HOST
L5 = {"id": "label-5", "name": "fdr_start"}
AGENTS = tn.AGENTS + [{"id": "a-builder", "name": "FW_Parallel_Developer"}]
SAID_OPEN = "It waits on ACM-40, which is still open. Once started, it begins by itself when that one closes."


def start_row(n, blockers=0, blocker="", **extra):
    """A list row of a ticket in the Backlog (W-J22), as the live board sends it: its builder's, untagged, with blockerAttention."""
    attention = {"unresolvedBlockerCount": blockers, "sampleBlockerIdentifier": blocker or None,
                 "directBlockerIssueId": ("id-" + blocker.split("-")[1]) if blocker else None}
    data = tv.row(n, (), labelIds=[], assigneeAgentId="a-builder", status="backlog", blockerAttention=attention,
                  description="**What:** build thing %d." % n)
    data.update(extra)
    return data


def start_issue(n, blocked_by=(), **extra):
    """The single read of the same ticket: it alone carries `blockedBy`."""
    data = start_row(n, **extra)
    data["blockedBy"] = [dict(one) for one in blocked_by]
    return data


EVIL = '<img src=x onerror=alert(1)> https://evil.example.test/a [x](javascript:alert(1))'
OPEN_40 = {"id": "id-40", "identifier": "ACM-40", "title": "The ticket it waits on", "status": "in_progress"}
DONE_40 = dict(OPEN_40, status="done")


class Case(tn.Case):
    """The board of test_notes_presses, with fdr_start on it and two tickets carrying it: ACM-30 with no blocker, ACM-31 waiting on
    ACM-40, which is open."""

    def setUp(self):
        super().setUp()
        self.board.agent_rows = list(AGENTS)
        self.board.rows_by_status["backlog"] = [start_row(30), start_row(31, blockers=1, blocker="ACM-40")]
        self.board.issues.update({"id-30": start_issue(30), "id-31": start_issue(31, blocked_by=[OPEN_40], blockers=1, blocker="ACM-40")})
        self.board.calls.clear()

    def press(self, n=30, note="", inplace=True, **kw):
        fields = dict(ticket="id-%d" % n, kind="start", stay=helpers.drawn_stay(self.registry_store(), "id-%d" % n, "start"))
        if note:
            fields["note"] = note
        fields.update(kw)
        return self.post("/press", inplace=inplace, drawn=fields.pop("stay"), **fields)

    def last_update(self):
        return [one for one in self.board.writes if one["call"] == "update_issue"][-1]


class DecideTest(helpers.unittest.TestCase):
    """presses.decide for Start: the fresh read alone decides; the status before the press decides nothing."""
    LABELS = {"fdr_start": "label-5", "fdr_qa_1": "label-1"}

    def decide(self, row, drafts=()):
        return presses.decide("start", row, self.LABELS, {}, list(drafts), "alice", [("app", tn.SHA)])

    def test_with_no_open_blocker_it_clears_the_label_and_sets_in_progress_naming_the_present_holder_again(self):
        for status in ("backlog",):
            got = self.decide(start_issue(30, status=status), ["a note"]).value
            self.assertEqual((got.label_ids, got.assignee, got.status, got.round), (None, "", "todo", "start"), status)
            self.assertEqual(got.comment.split("\n")[0], "Start")
            self.assertIn("> a note", got.comment)
            self.assertTrue(got.comment.rstrip("\n").endswith("By: alice\nDeployed commit: " + tn.SHA))

    def test_with_an_open_blocker_it_clears_the_label_and_writes_no_status_and_no_assignee(self):
        for status in ("backlog",):
            got = self.decide(start_issue(31, blocked_by=[OPEN_40], status=status)).value
            self.assertEqual((got.label_ids, got.assignee, got.status), (None, "", "blocked"), status)
            self.assertEqual(got.waits_on, ("ACM-40",))
            self.assertEqual(got.comment.split("\n")[0], "Start")

    def test_a_blocker_the_board_has_resolved_is_not_open(self):
        for resolved in ("done", "cancelled"):
            got = self.decide(start_issue(31, blocked_by=[dict(OPEN_40, status=resolved)])).value
            self.assertEqual((got.status, got.waits_on), ("todo", ()), resolved)

    def test_a_blocker_whose_status_is_not_said_counts_as_open(self):
        got = self.decide(start_issue(31, blocked_by=[{"id": "id-40", "identifier": "ACM-40"}])).value
        self.assertEqual((got.status, got.waits_on), ("blocked", ("ACM-40",)))

    def test_the_list_rows_count_is_not_what_the_press_decides_by(self):
        got = self.decide(start_issue(31, blocked_by=[], blockers=3, blocker="ACM-40")).value
        self.assertEqual(got.status, "todo")

    def test_a_single_read_that_does_not_say_its_blockers_refuses_the_press(self):
        row = start_issue(30)
        del row["blockedBy"]
        got = self.decide(row)
        self.assertFalse(got.ok)
        self.assertIn("Nothing was sent", got.problem)

    def test_an_entry_of_blocked_by_that_is_not_a_tickets_row_refuses_the_press(self):
        # Refactor pass: such an entry was passed over, and the press then wrote in_progress under what may be a live blocker.
        for entry in ("id-40", None, 7, [OPEN_40]):
            got = self.decide(start_issue(31, blocked_by=()) | {"blockedBy": [OPEN_40, entry]})
            self.assertFalse(got.ok, entry)
            self.assertIn("Nothing was sent", got.problem)

    def test_a_blocker_is_named_only_by_what_reads_as_a_tickets_identifier(self):
        for name in (EVIL, "ACM-40 https://evil.example.test/x", "A" * 5000 + "-1", "", None, 40):
            got = self.decide(start_issue(31, blocked_by=[dict(OPEN_40, identifier=name)])).value
            self.assertEqual((got.status, got.waits_on), ("blocked", ("a ticket",)), name)

    def test_a_ticket_no_longer_carrying_fdr_start_is_refused(self):
        for status in ("todo", "in_progress", "blocked", "in_review"):      # W-J22: out of the Backlog, by any hand
            got = self.decide(start_issue(30, status=status))
            self.assertFalse(got.ok)
            self.assertIn("is no longer in the Backlog", got.problem)


class StartTicketsTest(helpers.unittest.TestCase):
    def test_a_row_carrying_fdr_start_is_a_not_started_ticket_with_the_rows_blocker(self):
        found, unreadable = waiting.start_tickets_from([start_row(30), start_row(31, blockers=1, blocker="ACM-40"),
                                                        start_row(32, identifier="OTH-32")], {"p1": "App"}, "ACM", set())
        self.assertEqual(unreadable, 0)
        self.assertEqual([(one.identifier, one.round, one.round_words, one.blockers, one.blocker) for one in found],
                         [("ACM-30", "start", "Backlog", 0, ""), ("ACM-31", "start", "Backlog", 1, "ACM-40")])
        self.assertEqual(found[0].summary, "build thing 30.")
        self.assertEqual(found[0].project, "App")

    def test_a_ticket_already_waiting_in_a_qa_round_is_not_drawn_twice(self):
        found, _ = waiting.start_tickets_from([start_row(30)], {}, "ACM", {"id-30"})
        self.assertEqual(found, [])

    def test_a_blocker_count_that_is_not_a_whole_number_is_none(self):
        for bad in ("2", None, True, -1, 0, 1.5):
            row = start_row(30, blockerAttention={"unresolvedBlockerCount": bad, "sampleBlockerIdentifier": "ACM-40"})
            one, = waiting.start_tickets_from([row], {}, "ACM", set())[0]
            self.assertEqual((one.blockers, one.blocker), (0, ""), bad)

    def test_the_blocker_the_row_names_is_shown_only_when_it_reads_as_a_tickets_identifier(self):
        row = start_row(30, blockerAttention={"unresolvedBlockerCount": 1, "sampleBlockerIdentifier": EVIL})
        one, = waiting.start_tickets_from([row], {}, "ACM", set())[0]
        self.assertEqual((one.blockers, one.blocker), (1, ""))            # drawn as "another ticket"

    def test_a_ticket_with_the_new_fields_at_their_defaults_is_kept_as_before(self):
        plain = waiting.Ticket(id="id-1", identifier="ACM-1", title="T", round="1")
        self.assertNotIn("blockers", plain.to_dict())
        self.assertNotIn("blocker", plain.to_dict())
        self.assertNotIn("blocker", repr(plain))                 # the open view's prints of it are as before (fresh.print_of)
        started = waiting.Ticket(id="id-31", identifier="ACM-31", title="T", round="start", blockers=1, blocker="ACM-40")
        self.assertEqual(waiting.Ticket.from_dict(started.to_dict()), started)


class PageTest(Case):
    def test_a_ticket_carrying_fdr_start_is_drawn_not_started_in_its_projects_tab_before_the_qa_stage_and_counted(self):
        text = self.page()
        panel = re.search(r'data-qa-panel="p-p1".*?</div>\n  </div>', text, re.S) or re.search(r'data-qa-panel="p-p1".*', text, re.S)
        body = panel.group(0)
        self.assertLess(body.index("ACM-30"), body.index("ACM-1<"))
        self.assertLess(body.index("ACM-31"), body.index("ACM-1<"))
        self.assertIn("In the Backlog.", tn.section(text, "t-ACM-30") and body)
        tab = re.search(r'data-qa-tab="p-p1"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)', text).group(1)
        self.assertEqual(tab, "4")                                   # ACM-1, ACM-2 and the two not started
        self.assertIn('name="kind" value="start">Start</button>', tn.section(text, "t-ACM-30"))
        self.assertIn('name="kind" value="start">Start</button>', tn.section(text, "t-ACM-31"))
        self.assertIn("A note on ACM-30", tn.section(text, "t-ACM-30"))

    def test_the_section_says_the_open_blocker_from_the_list_row_and_that_it_begins_by_itself(self):
        text = self.page()
        self.assertIn(SAID_OPEN, text)
        self.assertEqual(text.count("which is still open"), 1)          # ACM-30 has none

    def test_no_what_to_try_is_offered_for_a_ticket_not_started_and_its_comments_are_not_read(self):
        article = re.search(r'<article[^>]*>\s*(?:<form class="qa-card-close"(?:(?!</article>).)*?</form>)?\s*<h3>\s*<a[^>]*>ACM-30</a>.*?</article>',
                            self.page(), re.S).group(0)
        self.assertNotIn("What to try", article)
        self.assertEqual([args for name, args in self.board.calls if name == "comments" and args[0] in ("id-30", "id-31")], [])

    def test_a_viewer_sees_the_stage_and_no_button(self):
        viewer = self.sign_in("bob")
        text = self.page(viewer)
        self.assertIn("ACM-30", text)
        self.assertNotIn('value="start"', text)

    def test_the_post_of_one_who_is_not_a_presser_is_refused_and_nothing_is_read_or_written(self):
        viewer = self.sign_in("bob")
        response = self.post("/press", client=viewer, ticket="id-30", kind="start", stay="x")
        self.assertEqual(response.status, 403)
        self.assertEqual(self.board.writes, [])


class PressTest(Case):
    def test_with_no_open_blocker_the_press_posts_start_with_his_note_clears_the_label_and_sets_in_progress(self):
        self.page()
        response = self.press(30, note="go ahead")
        self.assertIn("Start posted on ACM-30. Sent, with your note. It is in Todo now, and its builder picks it up.", response.text)
        sent = self.last_update()
        self.assertEqual((sent["ticket"], sent["labels"], sent["assignee"], sent["status"], sent["clear_user"]),
                         ("id-30", None, "", "todo", False))              # W-J22: Backlog to Todo, its builder kept, its tags as they are
        self.assertEqual(sent["body"].split("\n")[0], "Start")
        self.assertIn("> go ahead", sent["body"])
        self.assertEqual(self.drafts(), [])
        self.assertEqual(self.registry_store().live_press("id-30", "start").state, "done")

    def test_with_an_open_blocker_the_press_clears_the_label_and_writes_no_status(self):
        self.page()
        response = self.press(31)
        self.assertIn("Start posted on ACM-31. It is Blocked now: ACM-40 is still open, and it begins by itself when that one closes.",
                      response.text)
        sent = self.last_update()
        self.assertEqual((sent["labels"], sent["assignee"], sent["status"]), (None, "", "blocked"))
        self.assertEqual(self.board.issues["id-31"]["status"], "blocked")
        self.assertEqual(self.board.issues["id-31"]["assigneeAgentId"], "a-builder")

    def test_the_answer_redraws_the_cards_waits_for_line_at_once(self):
        # W-J16 (b), from W-J14's QA: the card's "Once started, ..." becomes "It starts by itself ..." with the press's answer, not at the
        # next read of the lists: the answer (the block) carries that line of the card, as it carries the card's press.
        once, starts = "Once started, it begins by itself when that one closes.", "It starts by itself when that one closes."
        line = '<p data-qa-card-starts="t-ACM-31">%s</p>'
        page = self.page()
        self.assertIn(line % once, page)
        self.assertIn('<template data-qa-card-starts-of="t-ACM-31">%s</template>' % (line % once), page)
        answer = self.press(31).text
        self.assertIn('<template data-qa-card-starts-of="t-ACM-31">%s</template>' % (line % starts), answer)
        self.assertIn(line % starts, self.page())               # and the page drawn afresh says the same
        self.assertNotIn("data-qa-card-starts-of", tn.section(self.page(), "t-ACM-1"))      # only a Start ticket's block carries it

    def test_the_blocker_closing_between_the_page_and_the_press_starts_the_ticket(self):
        self.page()                                                    # drawn with ACM-40 open
        self.board.issues["id-31"]["blockedBy"] = [DONE_40]
        self.press(31)
        self.assertEqual(self.last_update()["status"], "todo")

    def test_a_blocker_opened_between_the_page_and_the_press_holds_the_status(self):
        self.page()                                                    # drawn with no blocker
        self.board.issues["id-30"]["blockedBy"] = [OPEN_40]
        self.press(30)
        self.assertEqual(self.last_update()["status"], "blocked")

    def test_the_press_reads_the_ticket_fresh_before_it_writes(self):
        self.page()
        self.board.calls.clear()
        self.press(30)
        names = [name for name, _ in self.board.calls]
        self.assertLess(names.index("issue"), names.index("update_issue"))

    def test_once_pressed_the_round_cannot_be_pressed_again_and_its_section_stays_pressed(self):
        self.page()
        self.press(30)
        again = self.press(30)
        self.assertIn("already", again.text)
        self.assertEqual(self.board.count("update_issue"), 1)
        self.fake.run_behind()
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        section = tn.section(self.page(), "t-ACM-30")
        self.assertIn("<strong>Start</strong> &mdash; pressed by alice", section)
        self.assertNotIn('value="start"', section)

    def test_a_second_tab_drawn_before_the_press_is_refused_with_nothing_sent(self):
        self.page()
        drawn = helpers.drawn_stay(self.registry_store(), "id-30", "start")
        self.press(30)
        other = self.post("/press", inplace=True, drawn=drawn, ticket="id-30", kind="start")
        self.assertIn("nothing was sent", other.text.lower())
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_a_page_drawn_before_the_ticket_left_not_started_and_came_back_is_refused(self):
        self.page()
        drawn = helpers.drawn_stay(self.registry_store(), "id-30", "start")
        rows = self.board.rows_by_status["backlog"]
        self.board.rows_by_status["backlog"] = rows[1:]                # another hand takes ACM-30 out of the Backlog ...
        for _ in range(2):
            self.clock.forward(61)
            self.page()
            self.fake.run_behind()
        self.assertNotIn("ACM-30", self.page())
        self.board.rows_by_status["backlog"] = rows                    # ... and it is put back: another stay (W-H10)
        for _ in range(2):
            self.clock.forward(61)
            self.page()
            self.fake.run_behind()
        other = self.post("/press", inplace=True, drawn=drawn, ticket="id-30", kind="start")
        self.assertIn("came back into this round after the page was drawn", other.text)
        self.assertEqual(self.board.count("update_issue"), 0)
        self.assertIn("Start posted on ACM-30.", self.press(30).text)   # a page drawn now presses it

    def test_a_board_that_refuses_takes_the_record_back_and_keeps_the_note(self):
        self.page()
        def refused(issue_id, **kw):
            return Answer(problem="updating the ticket could not be done: the board answered HTTP 409: locked", status=409)
        self.board.update_issue = refused
        response = self.press(30, note="keep me")
        self.assertIn("Nothing was sent", response.text)
        self.assertIsNone(self.registry_store().live_press("id-30", "start"))
        self.assertEqual([d.body for d in self.drafts()], ["keep me"])


class HeldTest(Case):
    """Start is held like the other presses: W-H4's settle, W-H15's landed rule."""

    def test_an_update_that_got_no_answer_is_held_and_the_button_does_not_come_back_inside_two_minutes(self):
        self.page()
        self.board.write_lost.add("update_issue")
        response = self.press(30, note="riding")
        self.assertIn("Start has not landed yet.", response.text)
        self.assertIn("Do not press again", response.text)
        self.assertEqual(self.registry_store().live_press("id-30", "start").state, "unconfirmed")
        self.assertIn("Sent with this press, kept here until it settles", tn.section(self.page(), "t-ACM-30"))
        self.assertNotIn('name="kind"', tn.section(self.page(), "t-ACM-30"))
        self.board.write_lost.clear()
        again = self.press(30)
        self.assertIn("Nothing was sent", again.text)
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_never_landed_the_button_comes_back_after_two_minutes_with_the_notes_as_drafts(self):
        self.page()
        self.board.write_lost.add("update_issue")
        self.press(30, note="riding")
        self.board.write_lost.clear()
        self.clock.forward(131)
        self.page()
        self.fake.run_behind()
        section = tn.section(self.page(), "t-ACM-30")
        self.assertIn('name="kind" value="start"', section)
        self.assertEqual([d.body for d in self.drafts()], ["riding"])

    def test_landed_late_with_its_comment_it_settles_done_and_the_note_goes(self):
        self.page()
        self.board.answer_lost["update_issue"] = "comment and label"        # all of it reached the board, the answer was lost
        response = self.press(30, note="riding")
        self.assertIn("recorded", response.text)
        self.assertEqual(self.registry_store().live_press("id-30", "start").state, "done")
        self.assertEqual(self.drafts(), [])

    def test_its_comment_landing_after_the_hold_settles_it_done_and_the_note_goes(self):
        self.page()
        self.board.answer_lost["update_issue"] = "update without its comment"   # the label went, the comment was not yet written
        self.press(30, note="riding late")
        self.board.answer_lost.discard("update_issue")
        self.clock.forward(131)
        self.page()
        self.fake.run_behind()                                               # "did not reach": the note is his draft again
        self.assertEqual([d.body for d in self.drafts()], ["riding late"])
        self.board.lands_late("id-30", BOTH)                                 # the board's second write arrives after all
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        press = self.registry_store().latest_press("id-30", "start")
        self.assertEqual(press.state, "done")
        self.assertEqual(self.drafts(), [])
        self.assertIn("The comment of Start reached ACM-30 after all", self.page())


class CarriedTest(Case):
    def test_a_note_from_the_stage_carried_elsewhere_names_the_stage(self):
        self.save(ticket="id-30", round_="start", note="carried")
        self.board.rows_by_status["backlog"] = [start_row(31, blockers=1, blocker="ACM-40")]
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        self.assertIn("Written in the Backlog stage.", self.page(path="/?tab=planning"))


class NoSwitchTest(helpers.unittest.TestCase):
    def test_start_is_no_feature_switch(self):
        self.assertNotIn("start-press", switches.names())
        self.assertFalse(hasattr(presses, "START_SWITCH"))


def _reads_and_writes(board):
    return [name for name, _ in board.calls if name in ("issue", "comments", "update_issue", "add_comment")] + list(board.writes)


class ForgedStartTest(Case):
    """W-J14 refactor pass: with no switch to refuse it, a Start is refused by what refuses any forged press: the round's own list
    (section.locate), the page's stay token, and the fresh read (presses.decide). None of these reaches the board."""

    def forged(self, **fields):
        self.board.calls.clear()
        response = self.post("/press", inplace=True, kind="start", **fields)
        self.assertEqual(_reads_and_writes(self.board), [], fields)
        self.assertEqual(self.registry_store().all_presses(), [], fields)
        return response.text

    def test_for_a_ticket_that_does_not_carry_fdr_start_or_is_not_this_projects_nothing_is_read_or_sent(self):
        self.page()
        own = helpers.drawn_stay(self.registry_store(), "id-1", "1")              # ACM-1 waits in round 1: its own page's token
        for ticket, stay in (("id-1", own), ("id-1", "0:1"), ("id-20", "0:1"), ("id-999", "0:1"), ("", "0:1")):
            self.assertIn("Nothing was", self.forged(ticket=ticket, drawn=stay))

    def test_with_a_token_that_is_not_the_pages_nothing_is_read_or_sent(self):
        self.page()
        real = helpers.drawn_stay(self.registry_store(), "id-30", "start")
        for stay in ("", "0:", "0:0", "1:" + real.split(":", 1)[1], real + "0", "x" * 5000):
            self.assertIn("Nothing was sent", self.forged(ticket="id-30", drawn=stay))

    def test_a_ticket_whose_label_went_since_the_list_was_read_is_refused_at_the_fresh_read_with_nothing_written(self):
        self.page()
        self.board.issues["id-30"] = start_issue(30, status="todo")       # W-J22: moved out of the Backlog by another hand
        self.assertIn("Nothing was sent", self.press(30).text)
        self.assertEqual(self.board.writes, [])


class OthersNotesTest(Case):
    """W-J14 refactor pass: a note written in the Not started stage is its writer's alone, as in every other stage."""

    def test_a_pressers_draft_on_a_start_ticket_is_shown_to_him_and_to_no_other_presser_or_viewer(self):
        self.page()
        self.save(ticket="id-30", round_="start", note=tn.SECRET)
        self.assertIn(tn.SECRET, self.page())
        for other in ("carol", "bob"):
            for path in ("/", "/?tab=planning"):
                self.assertNotIn(tn.SECRET, self.page(self.sign_in(other), path), (other, path))

    def test_a_viewer_cannot_save_a_note_or_notify_for_a_start_ticket(self):
        viewer = self.sign_in("bob")
        for do in ("save", "send"):
            response = self.post("/note", client=viewer, ticket="id-30", round="start", note=tn.SECRET, do=do)
            self.assertEqual(response.status, 403)
        self.assertEqual((self.drafts("bob"), self.board.writes), ([], []))


class OldStoreInstallTest(Case):
    """W-J14 refactor pass: a store that kept the removed switch's row (on or off), a draft of the stage and a Start held while the
    switch was off. Started on it, the service opens, drops the row, writes nothing to the board, and settles the held Start by the
    reads any held press gets."""

    def restart(self, state):
        with sqlite3.connect(self.registry_store().path) as conn:
            conn.execute("insert into feature_switches (name, state) values ('start-press', ?)", (state,))
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        self.client = self.sign_in("alice")
        with sqlite3.connect(self.registry_store().path) as conn:
            self.assertEqual(conn.execute("select name from feature_switches where name = 'start-press'").fetchall(), [])

    def held(self, n, kind):
        self.board.write_lost.add("update_issue")
        said = (self.press(n) if kind == "start" else self.post("/press", inplace=True, ticket="id-%d" % n, kind=kind)).text
        self.assertIn("has not landed yet", said)
        self.board.write_lost.clear()

    def test_the_removed_switchs_row_is_dropped_and_the_install_writes_nothing(self):
        for state in (0, 1):
            self.page()
            self.save(ticket="id-30", round_="start", note="written before")
            self.restart(state)
            self.clock.forward(61)
            self.assertIn("written before", tn.section(self.page(), "t-ACM-30"))
            self.fake.run_behind()
            self.assertEqual((self.board.writes, self.registry_store().all_presses()), ([], []))

    def test_a_start_held_before_the_install_settles_on_open_by_the_reads_a_held_qa_complete_gets(self):
        def reads_on_open(n, kind):
            self.page()
            self.held(n, kind)
            self.restart(0)
            self.clock.forward(131)
            self.board.calls.clear()
            wrote = len(self.board.writes)
            text = self.page()                        # the open alone: nothing is run behind it
            self.assertEqual(len(self.board.writes), wrote)
            return text, sorted(name for name, args in self.board.calls if args and args[0] == "id-%d" % n)
        start, start_reads = reads_on_open(30, "start")
        _, complete_reads = reads_on_open(1, "complete")
        self.assertEqual(start_reads, complete_reads)
        self.assertEqual(start_reads, ["comments", "issue"])
        self.assertIn('name="kind" value="start"', tn.section(start, "t-ACM-30"))       # never landed: the button is back


