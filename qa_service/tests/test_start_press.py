"""W-J1: the Start press, on today's page, behind the `start-press` switch.

A ticket carrying `fdr_start` waits in a stage "Not started" in its project's tab until a presser presses Start: the press posts a
comment whose first line is `Start` with his notes, clears `fdr_start`, and sets `in_progress` when the fresh read of the ticket shows no
open blocker; with one open it leaves the status alone. Through the WSGI app against the fake board; every value is made up."""
import os
import re
import shutil
import tempfile

import helpers
import test_notes_presses as tn
import test_view_page as tv
from qa import presses, waiting
from qa.answer import Answer
from qa.fakes.board import BOTH
from qa.fakes.services import FakeServices
from qa.wsgi import App

SWITCH = "start-press"
HOST = tn.HOST
L5 = {"id": "label-5", "name": "fdr_start"}
AGENTS = tn.AGENTS + [{"id": "a-builder", "name": "FW_Parallel_Developer"}]
SAID_OPEN = "It waits on ACM-40, which is still open. Once started, it begins by itself when that one closes."


def start_row(n, blockers=0, blocker="", **extra):
    """A list row of a ticket carrying fdr_start, as the live board sends it: blocked, its builder's, with blockerAttention."""
    attention = {"unresolvedBlockerCount": blockers, "sampleBlockerIdentifier": blocker or None,
                 "directBlockerIssueId": ("id-" + blocker.split("-")[1]) if blocker else None}
    data = tv.row(n, (L5,), labelIds=["label-5"], assigneeAgentId="a-builder", status="blocked", blockerAttention=attention,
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
    ACM-40, which is open. The switch is on unless a test says otherwise."""
    switch_on = True

    def setUp(self):
        super().setUp()
        self.board.label_ids["fdr_start"] = "label-5"
        self.board.agent_rows = list(AGENTS)
        self.board.rows_by_label["label-5"] = [start_row(30), start_row(31, blockers=1, blocker="ACM-40")]
        self.board.issues.update({"id-30": start_issue(30), "id-31": start_issue(31, blocked_by=[OPEN_40], blockers=1, blocker="ACM-40")})
        self.registry_store().set_switch(SWITCH, self.switch_on)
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
        for status in ("blocked", "todo", "in_progress", "in_review", "backlog"):
            got = self.decide(start_issue(30, status=status), ["a note"]).value
            self.assertEqual((got.label_ids, got.assignee, got.status, got.round), ((), "a-builder", "in_progress", "start"), status)
            self.assertEqual(got.comment.split("\n")[0], "Start")
            self.assertIn("> a note", got.comment)
            self.assertTrue(got.comment.rstrip("\n").endswith("By: alice\nDeployed commit: " + tn.SHA))

    def test_with_an_open_blocker_it_clears_the_label_and_writes_no_status_and_no_assignee(self):
        for status in ("blocked", "todo", "in_progress"):
            got = self.decide(start_issue(31, blocked_by=[OPEN_40], status=status)).value
            self.assertEqual((got.label_ids, got.assignee, got.status), ((), "", ""), status)
            self.assertEqual(got.waits_on, ("ACM-40",))
            self.assertEqual(got.comment.split("\n")[0], "Start")

    def test_a_blocker_the_board_has_resolved_is_not_open(self):
        for resolved in ("done", "cancelled"):
            got = self.decide(start_issue(31, blocked_by=[dict(OPEN_40, status=resolved)])).value
            self.assertEqual((got.status, got.waits_on), ("in_progress", ()), resolved)

    def test_a_blocker_whose_status_is_not_said_counts_as_open(self):
        got = self.decide(start_issue(31, blocked_by=[{"id": "id-40", "identifier": "ACM-40"}])).value
        self.assertEqual((got.status, got.waits_on), ("", ("ACM-40",)))

    def test_the_list_rows_count_is_not_what_the_press_decides_by(self):
        got = self.decide(start_issue(31, blocked_by=[], blockers=3, blocker="ACM-40")).value
        self.assertEqual(got.status, "in_progress")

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
            self.assertEqual((got.status, got.waits_on), ("", ("a ticket",)), name)

    def test_with_no_open_blocker_and_no_holder_it_is_refused_in_one_sentence(self):
        got = self.decide(start_issue(30, assigneeAgentId=None))
        self.assertFalse(got.ok)
        self.assertIn("no agent assigned", got.problem)
        self.assertTrue(self.decide(start_issue(31, blocked_by=[OPEN_40], assigneeAgentId=None)).ok)      # no status written: none needed

    def test_a_ticket_no_longer_carrying_fdr_start_is_refused(self):
        got = self.decide(start_issue(30, labels=[], labelIds=[]))
        self.assertFalse(got.ok)
        self.assertIn("fdr_start", got.problem)


class StartTicketsTest(helpers.unittest.TestCase):
    def test_a_row_carrying_fdr_start_is_a_not_started_ticket_with_the_rows_blocker(self):
        found, unreadable = waiting.start_tickets_from([start_row(30), start_row(31, blockers=1, blocker="ACM-40"),
                                                        start_row(32, identifier="OTH-32")], {"p1": "App"}, "ACM", set())
        self.assertEqual(unreadable, 0)
        self.assertEqual([(one.identifier, one.round, one.round_words, one.blockers, one.blocker) for one in found],
                         [("ACM-30", "start", "Not started", 0, ""), ("ACM-31", "start", "Not started", 1, "ACM-40")])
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
        self.assertNotIn("blocker", repr(plain))                 # the self-refresh page's prints of it are as before (fresh.print_of)
        started = waiting.Ticket(id="id-31", identifier="ACM-31", title="T", round="start", blockers=1, blocker="ACM-40")
        self.assertEqual(waiting.Ticket.from_dict(started.to_dict()), started)


class PageTest(Case):
    def test_a_ticket_carrying_fdr_start_is_drawn_not_started_in_its_projects_tab_before_the_qa_stage_and_counted(self):
        text = self.page()
        panel = re.search(r'data-qa-panel="p-p1".*?</div>\n  </div>', text, re.S) or re.search(r'data-qa-panel="p-p1".*', text, re.S)
        body = panel.group(0)
        self.assertLess(body.index("ACM-30"), body.index("ACM-1<"))
        self.assertLess(body.index("ACM-31"), body.index("ACM-1<"))
        self.assertIn("Not started.", tn.section(text, "t-ACM-30") and body)
        tab = re.search(r'data-qa-tab="p-p1"[^>]*>[^<]*<span class="qa-count">(\d+)', text).group(1)
        self.assertEqual(tab, "4")                                   # ACM-1, ACM-2 and the two not started
        self.assertIn('name="kind" value="start">Start</button>', tn.section(text, "t-ACM-30"))
        self.assertIn('name="kind" value="start">Start</button>', tn.section(text, "t-ACM-31"))
        self.assertIn("A note on ACM-30", tn.section(text, "t-ACM-30"))

    def test_the_section_says_the_open_blocker_from_the_list_row_and_that_it_begins_by_itself(self):
        text = self.page()
        self.assertIn(SAID_OPEN, text)
        self.assertEqual(text.count("which is still open"), 1)          # ACM-30 has none

    def test_no_what_to_try_is_offered_for_a_ticket_not_started_and_its_comments_are_not_read(self):
        article = re.search(r'<article[^>]*>\s*<h3>\s*<a[^>]*>ACM-30</a>.*?</article>', self.page(), re.S).group(0)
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
        self.assertIn("Start posted on ACM-30. Sent, with your note. fdr_start is cleared and the ticket is in progress with its "
                      "builder.", response.text)
        sent = self.last_update()
        self.assertEqual((sent["ticket"], sent["labels"], sent["assignee"], sent["status"]), ("id-30", [], "a-builder", "in_progress"))
        self.assertEqual(sent["body"].split("\n")[0], "Start")
        self.assertIn("> go ahead", sent["body"])
        self.assertEqual(self.drafts(), [])
        self.assertEqual(self.registry_store().live_press("id-30", "start").state, "done")

    def test_with_an_open_blocker_the_press_clears_the_label_and_writes_no_status(self):
        self.page()
        response = self.press(31)
        self.assertIn("Start posted on ACM-31. fdr_start is cleared. ACM-40 is still open, so the ticket stays as it is and begins by "
                      "itself when that one closes.", response.text)
        sent = self.last_update()
        self.assertEqual((sent["labels"], sent["assignee"], sent["status"]), ([], "", ""))
        self.assertEqual(self.board.issues["id-31"]["status"], "blocked")         # the board left it as it was
        self.assertEqual(self.board.issues["id-31"]["assigneeAgentId"], "a-builder")

    def test_the_blocker_closing_between_the_page_and_the_press_starts_the_ticket(self):
        self.page()                                                    # drawn with ACM-40 open
        self.board.issues["id-31"]["blockedBy"] = [DONE_40]
        self.press(31)
        self.assertEqual(self.last_update()["status"], "in_progress")

    def test_a_blocker_opened_between_the_page_and_the_press_holds_the_status(self):
        self.page()                                                    # drawn with no blocker
        self.board.issues["id-30"]["blockedBy"] = [OPEN_40]
        self.press(30)
        self.assertEqual(self.last_update()["status"], "")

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
        rows = self.board.rows_by_label["label-5"]
        self.board.rows_by_label["label-5"] = rows[1:]                 # another hand takes fdr_start off ACM-30 ...
        for _ in range(2):
            self.clock.forward(61)
            self.page()
            self.fake.run_behind()
        self.assertNotIn("ACM-30", self.page())
        self.board.rows_by_label["label-5"] = rows                     # ... and it is put back: another stay (W-H10)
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


class SwitchedOffAfterUseTest(Case):
    def test_a_held_start_is_left_held_and_nothing_of_it_is_drawn_while_the_switch_is_off(self):
        self.page()
        self.board.write_lost.add("update_issue")
        self.press(30, note="riding")
        self.registry_store().set_switch(SWITCH, False)
        self.board.write_lost.clear()
        self.clock.forward(131)
        self.page()
        self.fake.run_behind()
        self.clock.forward(61)
        text = self.page()
        self.fake.run_behind()
        self.assertEqual(self.registry_store().live_press("id-30", "start").state, "unconfirmed")
        self.assertNotIn("ACM-30", self.page())
        self.assertNotIn("Start</strong>", text)
        self.registry_store().set_switch(SWITCH, True)                       # on again, it is settled as the rules say
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        self.assertIn('name="kind" value="start"', tn.section(self.page(), "t-ACM-30"))
        self.assertEqual([d.body for d in self.drafts()], ["riding"])

    def test_off_the_stage_is_no_round_of_the_page_nothing_is_saved_sent_or_finished_for_it(self):
        # Refactor pass (security): with the list kept while it was on still in the store, a note saved, Notify the team and Finish this
        # press named for the stage each reached the board or the store with the switch off.
        self.save(ticket="id-30", round_="start", note="written while on")
        self.page()
        self.registry_store().set_switch(SWITCH, False)
        self.board.calls.clear()
        for path, fields in (("/notify", {}), ("/note", {"do": "save", "note": "typed while off"}), ("/finish", {})):
            response = self.post(path, inplace=True, ticket="id-30", round="start", **fields)
            self.assertIn("That ticket is not in the list this page was drawn from.", response.text, path)
        self.assertEqual((self.board.writes, self.board.calls), ([], []))
        self.assertEqual([one.body for one in self.drafts()], ["written while on"])       # kept, and his again when it is on

    def test_off_a_finish_of_a_start_whose_comment_is_on_the_ticket_sends_nothing(self):
        self.page()
        self.board.write_lost.add("update_issue")
        self.press(30)
        self.board.write_lost.clear()
        mine = "Start\n\nBy: alice\nDeployed commit: %s\n" % tn.SHA          # its comment arrives, the label still on
        self.board.comments_by_issue.setdefault("id-30", []).insert(0, dict(tn.user_comment(mine, "2026-12-01T12:00:00Z"), id="late-1"))
        self.clock.forward(20)
        self.page()
        self.fake.run_behind()
        self.clock.forward(presses.FINISH_AFTER_S + 61)
        self.page()
        self.fake.run_behind()
        self.assertIn("Finish this press", tn.section(self.page(), "t-ACM-30"))
        self.registry_store().set_switch(SWITCH, False)
        self.board.calls.clear()
        self.post("/finish", inplace=True, ticket="id-30", round="start")
        self.assertEqual(self.board.calls, [])
        self.registry_store().set_switch(SWITCH, True)
        self.assertIn("Finished:", self.post("/finish", inplace=True, ticket="id-30", round="start").text)

    def test_off_a_note_sent_in_a_qa_round_does_not_look_for_a_start_given_back(self):
        self.page()
        self.board.write_lost.add("update_issue")
        self.press(30)
        self.board.write_lost.clear()
        self.clock.forward(131)
        self.page()
        self.fake.run_behind()                                            # given back: watched for its comment for an hour
        both = start_row(30, labels=[tv.L1, L5], labelIds=["label-1", "label-5"])
        self.board.rows_by_label["label-1"].append(both)                  # the same ticket now waits in round one
        self.board.issues["id-30"] = dict(both, blockedBy=[])
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        for on, reads in ((False, 0), (True, 1)):
            self.registry_store().set_switch(SWITCH, on)
            self.board.calls.clear()
            said = self.post("/notify", inplace=True, ticket="id-30", round="1", note="a note, switch %s" % on).text
            self.assertIn("Sent 1 note on ACM-30", said)
            self.assertEqual(self.board.count("comments"), reads, on)

    def test_off_after_use_the_boards_reads_are_as_before_it(self):
        self.page()
        self.press(30)                                                    # a Start that stands, its section kept for a day
        self.fake.run_behind()
        self.registry_store().set_switch(SWITCH, False)
        self.board.calls.clear()
        for _ in range(2):
            self.clock.forward(61)
            self.page()
            self.fake.run_behind()
        self.assertNotIn(("issues_with_label", ("label-5",)), self.board.calls)       # the label's id is still kept: its list is not read
        self.assertEqual([args for name, args in self.board.calls if name == "issue"], [])    # nor the started ticket, for its section
        self.assertNotIn("fdr_start", self.registry_store().load_list().body.replace('"fdr_start": "label-5"', ""))

    def test_a_note_from_the_stage_carried_elsewhere_names_the_stage(self):
        self.save(ticket="id-30", round_="start", note="carried")
        self.board.rows_by_label["label-5"] = [start_row(31, blockers=1, blocker="ACM-40")]
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        self.assertIn("Written in the Not started stage.", self.page(path="/?tab=planning"))


class LabelMissingTest(Case):
    def setUp(self):
        super().setUp()
        del self.board.label_ids["fdr_start"]

    def test_no_fdr_start_label_draws_nothing_says_nothing_and_asks_for_it_again_after_the_hour(self):
        text = self.page()
        self.assertNotIn("ACM-30", text)
        self.assertNotIn("Not started", text)
        self.assertNotIn('class="qa-problem"', re.search(r'<h2>Waiting for you</h2>.*?</nav>', text, re.S).group(0))
        asked = self.board.count("labels")
        self.clock.forward(600)
        self.page()
        self.fake.run_behind()
        self.assertEqual(self.board.count("labels"), asked)                 # not before the hour
        self.board.label_ids["fdr_start"] = "label-5"
        self.clock.forward(3600)
        self.page()
        self.fake.run_behind()
        self.assertGreater(self.board.count("labels"), asked)
        self.assertIn("ACM-30", self.page())


class SwitchOffTest(Case):
    switch_on = False

    def test_switched_on_the_labels_are_asked_at_once_and_the_tickets_drawn_on_the_next_read(self):
        self.page()
        self.fake.run_behind()
        self.registry_store().set_switch(SWITCH, True)
        self.clock.forward(61)
        self.page()
        self.fake.run_behind()
        self.assertIn("ACM-30", self.page())


def _world(root, start_on_board, switch_on):
    """One whole service on its own directories, its board with or without fdr_start and its tickets; the page, the list kept and the
    board's calls, after a first open, a read behind it, and a second open a minute later."""
    work = tn.Case("run")
    work.tmp = root
    for name in ("projects", "secrets", "data"):
        os.mkdir(os.path.join(root, name))
        os.chmod(os.path.join(root, name), 0o700)
    work.projects, work.secrets, work.data = (os.path.join(root, name) for name in ("projects", "secrets", "data"))
    work.add_project("alpha", users={name: helpers.hash_for(tn.PW[name]) for name in tn.PW}, pressers=work.pressers)
    clock = helpers.Clock()
    fake = FakeServices(clock)
    board = fake.board("alpha")
    board.label_ids["fdr_question"] = "label-4"
    board.project_names = {"p1": "App", "pp": "Planning"}
    board.agent_rows = list(AGENTS)
    fake.appsite("alpha").set("app", tn.SHA)
    board.rows_by_label = {"label-1": [tv.row(1, (tv.L1,))], "label-2": [tv.row(2, (tv.L2,))], "label-4": [tn.prow(20)]}
    board.issues = {"id-1": tn.fresh(1, tv.L1), "id-2": tn.fresh(2, tv.L2), "id-20": tn.prow(20)}
    if start_on_board:
        board.label_ids["fdr_start"] = "label-5"
        board.rows_by_label["label-5"] = [start_row(30), start_row(31, blockers=1, blocker="ACM-40")]
        board.issues.update({"id-30": start_issue(30), "id-31": start_issue(31, blocked_by=[OPEN_40])})
    app = App(work.load_registry(), clock, fake.services)
    store = app.registry._projects["alpha"].store
    if switch_on is not None:
        store.set_switch(SWITCH, switch_on)
    work.app, work.clock = app, clock
    client = work.sign_in("alice")
    pages = []
    for _ in range(2):
        pages.append(re.sub(r'name="csrf_token" value="[^"]+"', "", client.get("/", HOST).text))
        fake.run_behind()
        clock.forward(61)
    kept = store.load_list()
    return pages, kept.body, [name for name, _ in board.calls], [row for row in store.all_presses()]


class OffIsAsTodayTest(helpers.unittest.TestCase):
    """With the switch off, a board carrying fdr_start and its tickets gives the page, the board reads and the kept list of a board that
    has none, which is what main gives."""

    def test_off_the_page_the_reads_and_the_store_are_as_on_a_board_without_the_label(self):
        roots = [tempfile.mkdtemp() for _ in range(3)]
        for root in roots:
            self.addCleanup(shutil.rmtree, root)
        plain = _world(roots[0], False, None)
        for root, switch in ((roots[1], None), (roots[2], False)):
            with self.subTest(switch=switch):
                self.assertEqual(_world(root, True, switch), plain)

    def test_on_the_same_board_draws_them(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        pages, body, calls, _ = _world(root, True, True)
        self.assertIn("ACM-30", pages[-1])
        self.assertIn("fdr_start", body)


if __name__ == "__main__":
    helpers.unittest.main()
