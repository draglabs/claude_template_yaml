"""W-H9: "Rundowns to read", through the WSGI app against the fake board, with the `rundowns` switch off and on. Every value is made
up; nothing opens a connection."""
import json
import re
from dataclasses import replace

import helpers
import switch_help
import test_notes_presses as n
import test_view_page as tv
from qa import fresh, presses, refresh, rundowns
from qa.answer import Answer
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.githost import MERGED, PullRequest
from qa.handlers import section as section_handlers
from qa.transport import Reply

HOST = n.HOST
RV = {"id": "label-7", "name": "fdr_review_pending"}
LEAD_SAYS = "## Rundown\n**All met.** Cost 3 dollars; confidence 90%."


def closed(num, project="p1", at="2026-12-02T10:00:00Z", labels=(RV, n.OTHER), **extra):
    data = tv.row(num, labels, labelIds=[one["id"] for one in labels], status="done", projectId=project, updatedAt=at,
                  completedAt=at, assigneeAgentId="a-lead", companyId="acme")
    data.update(extra)
    return data


class Case(n.Case):
    def setUp(self):
        super().setUp()
        self.board.label_ids["fdr_review_pending"] = "label-7"
        self.board.project_names["p2"] = "Website"
        self.board.rows_by_label["label-7"] = [closed(30), closed(31, project="p2", at="2026-12-03T10:00:00Z"),
                                               closed(32, at="2026-12-03T12:00:00Z")]
        for num in (30, 31, 32):
            self.board.issues["id-%d" % num] = closed(num, project="p2" if num == 31 else "p1")
            self.board.comments_by_issue["id-%d" % num] = [
                n.user_comment("Accept\n\nBy: alice\nDeployed commit: x", "2026-12-02T08:00:00Z"),
                n.agent_comment("an earlier agent note", "2026-12-02T08:30:00Z"),
                n.agent_comment(LEAD_SAYS + " (ACM-%d)" % num, "2026-12-02T09:00:00Z")]
        self.project = self.app.registry._projects["alpha"]

    def on(self, state=True):
        self.project.store.set_switch(rundowns.SWITCH, state)

    def refresh(self):
        """One read of the board behind an open of the view, and the calls it made."""
        self.board.calls.clear()
        self.page()
        self.fake.run_behind()
        return [name for name, _ in self.board.calls]

    def warm(self):
        self.on()
        self.refresh()
        self.refresh()


class OffTest(Case):
    def test_off_the_page_and_the_board_calls_are_what_they_were_without_the_feature(self):
        self.refresh()
        with_them = self.refresh()
        page = self.page()
        self.assertNotIn("Rundowns to read", page)
        self.assertNotIn("ACM-30", page)
        self.assertNotIn("closed_with_label", with_them)
        self.fake.run_behind()
        # The same board with no ticket carrying the label and no such label: the same calls and the same page.
        del self.board.label_ids["fdr_review_pending"]
        self.board.rows_by_label["label-7"] = []
        without = self.refresh()
        self.assertEqual(with_them, without)
        self.assertEqual(n.re.sub(r"Read .*? ago", "", page), n.re.sub(r"Read .*? ago", "", self.page()))

    def test_off_the_label_is_not_wanted_and_a_forged_press_is_not_a_press(self):
        self.refresh()
        self.assertNotIn("fdr_review_pending", self.project.store.load_list().body)
        response = self.post("/press", ticket="id-30", kind="rundown", stay="0", inplace=True)
        self.assertIn("That is not a press this page makes", response.text)
        self.assertEqual(self.writes(), [])

    def test_off_a_note_posted_for_the_new_round_is_as_any_post_for_a_ticket_no_list_holds(self):
        self.refresh()
        response = self.post("/note", ticket="id-30", round=rundowns.ROUND, note="typed", do="save", inplace=True)
        self.assertIn(section_handlers.LEFT_THE_LIST, response.text)
        self.assertEqual(self.drafts(), [])


class ShownTest(Case):
    def test_each_tab_ends_with_its_rundowns_newest_closed_first_with_the_rundown_drawn_as_markdown(self):
        self.warm()
        page = self.page()
        app = page.split('data-qa-panel="p-p1"', 1)[1].split('data-qa-panel=', 1)[0]
        website = page.split('data-qa-panel="p-p2"', 1)[1].split('data-qa-panel=', 1)[0]
        self.assertIn("Rundowns to read", app)
        self.assertLess(app.index("ACM-1"), app.index("Rundowns to read"))           # it ends the tab
        self.assertLess(app.index("ACM-32"), app.index("ACM-30"))                      # newest closed first
        self.assertNotIn("ACM-31", app)
        self.assertIn("ACM-31", website)
        self.assertIn('href="https://board.example.test/ACM/issues/ACM-30"', app)
        self.assertIn("<strong>All met.</strong>", app)
        self.assertNotIn("an earlier agent note", app)
        self.assertIn("a note reopens the ticket for the Lead", app)
        self.assertIn('value="rundown"', app)
        self.assertIn(">Rundown read<", app)

    def test_the_tab_counts_say_what_waits_and_what_is_to_read_and_the_default_tab_is_not_taken_by_a_rundown(self):
        self.warm()
        page = self.page()
        self.assertRegex(page, r'data-qa-tab="p-p1"[^>]*>App <span class="qa-count">2<span class="qa-sr"> waiting</span></span> '
                               r'<span class="qa-count qa-count-read">2 to read</span>')
        self.assertRegex(page, r'data-qa-tab="p-p2"[^>]*>Website <span class="qa-count">0<span class="qa-sr"> waiting</span></span> '
                               r'<span class="qa-count qa-count-read">1 to read</span>')
        # Website holds only a rundown, closed today: the page still opens on the tab whose ticket has waited longest.
        self.assertRegex(page, r'data-qa-tab="p-p1"[^>]*aria-current="page"')

    def test_with_none_the_section_is_not_drawn(self):
        self.board.rows_by_label["label-7"] = []
        self.warm()
        self.assertNotIn("Rundowns to read", self.page())
        self.assertNotIn("to read", self.page())

    def test_a_ticket_with_no_project_known_goes_to_the_project_not_known_tab(self):
        self.board.rows_by_label["label-7"] = [closed(30, project="")]
        self.warm()
        page = self.page()
        self.assertIn('data-qa-tab="unknown"', page)
        self.assertIn("ACM-30", page.split('data-qa-panel="unknown"', 1)[1])

    def test_a_secret_of_the_project_in_a_rundown_is_never_kept_or_drawn(self):
        secret = helpers.SECRET_VALUES["board_key"]
        self.board.comments_by_issue["id-30"].append(n.agent_comment("the key is " + secret, "2026-12-02T09:59:00Z"))
        self.warm()
        self.assertNotIn(secret, self.page())
        self.assertNotIn(secret, self.project.store.load_rundowns().body)

    def test_html_in_a_rundown_is_shown_as_text(self):
        self.board.comments_by_issue["id-30"].append(n.agent_comment(tv.MARKUP, "2026-12-02T09:59:00Z"))
        self.warm()
        self.assertNotIn(tv.MARKUP, self.page())

    def test_its_pull_requests_are_linked_by_the_prefix_rule(self):
        self.fake.githost("alpha").pulls["app"] = Answer(value=(PullRequest(
            "app", 77, MERGED, "ACM-30-fix", "the fix", "https://git.example.test/acme/app/-/merge_requests/77/diffs"),))
        self.warm()
        self.clock.forward(refresh.PULLS_KEPT_S)
        self.warm()
        app = self.page().split("Rundowns to read", 1)[1]
        self.assertIn("Pull request 77, merged: the diff", app)
        self.assertNotIn("issue", [name for name, args in self.board.calls if args and args[0] == "id-30"])


class CallsTest(Case):
    def test_one_list_call_a_refresh_and_a_rundown_read_once_and_kept_until_the_ticket_leaves(self):
        self.on()
        first = self.refresh()
        self.assertEqual(first.count("closed_with_label"), 1)
        rundown_reads = [args[0] for name, args in self.board.calls if name == "comments" and args[0] in ("id-30", "id-31", "id-32")]
        self.assertEqual(sorted(rundown_reads), ["id-30", "id-31", "id-32"])
        again = self.refresh()
        self.assertEqual(again.count("closed_with_label"), 1)
        self.assertEqual([args[0] for name, args in self.board.calls if name == "comments" and args[0].startswith("id-3")], [])
        # A person's comment on a closed ticket reopens it: it leaves the list, and what was kept of it goes.
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-30"]
        self.refresh()
        self.assertNotIn("id-30", self.project.store.load_rundowns().body)
        self.board.rows_by_label["label-7"].append(closed(30, at="2026-12-04T10:00:00Z"))
        self.refresh()
        self.assertEqual([args[0] for name, args in self.board.calls if name == "comments" and args[0] == "id-30"], ["id-30"])

    def test_the_list_call_asks_for_the_newest_hundred_and_the_rows_are_checked_on_their_own_word(self):
        self.board.list_filters = False                 # a board that ignores the filters: the rows are checked here
        self.board.rows_by_label["label-7"].append(closed(33, status="in_progress"))
        self.warm()
        self.assertIn(("closed_with_label", ("label-7", rundowns.LIST_LIMIT)), self.board.calls)
        self.assertEqual(rundowns.LIST_LIMIT, 100)
        self.assertNotIn("ACM-33", self.page())

    def test_switched_on_with_a_warm_list_the_labels_are_asked_at_once(self):
        self.refresh()
        self.refresh()
        self.on()
        calls = self.refresh()
        self.assertEqual(calls.count("labels"), 1)
        self.assertIn("closed_with_label", calls)
        self.assertNotIn("labels", self.refresh())

    def test_a_board_without_the_label_is_asked_once_when_switched_on_then_only_by_the_hourly_recheck(self):
        del self.board.label_ids["fdr_review_pending"]
        self.refresh()
        self.refresh()
        self.on()
        calls = self.refresh()
        self.assertEqual(calls.count("labels"), 1)
        self.assertNotIn("closed_with_label", calls)
        for _ in range(3):
            self.clock.forward(60)
            self.assertNotIn("labels", self.refresh())
        self.clock.forward(refresh.LABELS_RECHECK_S)
        self.assertEqual(self.refresh().count("labels"), 1)
        self.assertNotIn("Rundowns to read", self.page())

    def test_a_board_step_keeps_the_kept_rundowns(self):
        self.warm()
        self.on(False)
        self.refresh()
        self.on()
        self.assertIn("All met.", self.project.store.load_rundowns().body)
        self.assertIn("<strong>All met.</strong>", self.page())

    def test_a_failed_list_read_keeps_the_last_list_and_fails_alone(self):
        self.warm()
        self.board.problems["closed_with_label"] = "reading could not be done: the board answered HTTP 500"
        self.refresh()
        page = self.page()
        self.assertIn("ACM-30", page)
        self.assertIn("ACM-1", page)
        self.assertIn("could not be read just now", page)


class FailuresTest(Case):
    def test_a_list_read_that_fails_with_nothing_kept_says_so(self):
        self.board.problems["closed_with_label"] = "reading could not be done: the board answered HTTP 400"
        self.warm()
        page = self.page()
        self.assertIn("The rundowns to read could not be read just now", page)
        self.assertIn("HTTP 400", page)
        del self.board.problems["closed_with_label"]
        self.refresh()
        self.assertNotIn("could not be read just now", self.page())

    def test_while_the_board_is_down_the_step_makes_no_call(self):
        self.warm()
        self.board.problems["who_am_i"] = "the board did not answer within 5 seconds"
        self.assertEqual(self.refresh(), ["who_am_i"])


class PressCase(Case):
    def setUp(self):
        super().setUp()
        self.warm()
        self.board.calls.clear()

    def press(self, ticket="id-30", client=None, **extra):
        fields = dict(ticket=ticket, kind="rundown", inplace=True, tab="p-p1")
        fields.update(extra)
        if "stay" not in fields:
            fields["stay"] = str(self.registry_store().stay_count(ticket, rundowns.ROUND))
        return self.post("/press", client=client, **fields)


class PressTest(PressCase):
    def test_rundown_read_sends_one_update_that_only_removes_the_label_and_is_recorded(self):
        response = self.press()
        self.assertIn("fdr_review_pending is removed from ACM-30", response.text)
        self.assertEqual(self.writes(), [{"call": "update_issue", "ticket": "id-30", "body": "", "labels": ["label-9"],
                                          "assignee": "", "status": ""}])
        self.assertEqual(self.board.count("add_comment"), 0)
        self.assertEqual(self.board.count("comments"), 0)          # no comment sign for a press that writes none
        row = self.registry_store().latest_press("id-30", rundowns.ROUND)
        self.assertEqual((row.kind, row.username, row.state, row.pressed_at), ("rundown", "alice", "done", self.clock.now))
        self.assertEqual((row.closing, row.seen_ids, row.draft_ids), ("", "", []))
        self.assertIn("This round cannot be pressed again", n.section(self.page(), "r-ACM-30"))

    def test_the_ticket_leaves_the_section_at_the_next_read_and_is_no_pressed_section(self):
        self.press()
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-30"]
        calls = self.refresh()
        page = self.page()
        self.assertNotIn("ACM-30", page)
        self.assertNotIn("runs", calls)

    def test_a_second_press_sends_nothing(self):
        self.press()
        response = self.press(stay="1")
        self.assertIn("already been pressed", response.text)
        self.assertEqual(len(self.writes()), 1)

    def test_reopened_closed_again_and_labelled_again_is_a_new_stay_that_can_be_pressed(self):
        # Before the press: the board takes the label off the ticket and the row out of the list (W-H10's honest fake).
        listed, row = list(self.board.rows_by_label["label-7"]), dict(self.board.issues["id-30"])
        self.press()
        stay = self.registry_store().latest_press("id-30", rundowns.ROUND).since
        self.board.rows_by_label["label-7"] = [one for one in listed if one["id"] != "id-30"]
        self.refresh()                                       # it left the list (reopened): what was kept of it, its stay too, goes
        self.clock.forward(3600)
        self.board.rows_by_label["label-7"], self.board.issues["id-30"] = listed, row
        self.refresh()                                       # closed again with the label: seen again, a new stay
        self.assertGreater(rundowns.from_json(self.project.store.load_rundowns().body)[-1].first_seen, stay)
        response = self.press(stay="1")
        self.assertIn("fdr_review_pending is removed from ACM-30", response.text)
        self.assertEqual(len(self.writes()), 2)
        rows = [one for one in self.registry_store().all_presses() if one.ticket == "id-30"]
        self.assertEqual(sorted(one.state for one in rows), ["done", "superseded"])

    def test_a_non_presser_is_refused_and_nothing_is_read_or_written(self):
        bob = self.sign_in("bob")
        response = self.press(client=bob, stay="0")
        self.assertEqual(response.status, 403)
        self.assertEqual(self.writes(), [])
        self.assertNotIn("issue", [name for name, _ in self.board.calls])

    def test_a_ticket_reopened_or_without_the_label_is_refused_whole_and_leaves_at_the_next_read(self):
        self.board.issues["id-30"] = closed(30, status="in_progress")
        response = self.press()
        self.assertIn("no longer closed", response.text)
        self.board.issues["id-32"] = closed(32, labels=(n.OTHER,))
        self.assertIn("does not carry fdr_review_pending", self.press("id-32").text)
        self.assertEqual(self.writes(), [])
        self.assertIsNone(self.registry_store().latest_press("id-30", rundowns.ROUND))
        self.board.rows_by_label["label-7"] = [closed(31, project="p2")]
        self.refresh()
        self.assertNotIn("ACM-30", self.page())

    def test_a_ticket_that_is_not_this_projects_is_refused(self):
        self.board.issues["id-30"] = closed(30, companyId="another")
        self.assertIn("could not confirm", self.press().text)
        self.board.issues["id-30"] = closed(30, identifier="ZZZ-30")
        self.assertIn("could not confirm", self.press().text)
        self.assertEqual(self.writes(), [])

    def test_a_typed_note_does_not_go_with_the_press_and_is_kept_as_a_draft(self):
        self.post("/note", ticket="id-30", round=rundowns.ROUND, note="an earlier draft", do="save")
        response = self.press(note="typed as I pressed")
        self.assertIn("not sent with it", response.text)
        self.assertEqual(sorted(d.body for d in self.drafts()), ["an earlier draft", "typed as I pressed"])
        self.assertEqual(self.writes()[0]["body"], "")

    def test_finish_this_press_never_applies(self):
        self.press()
        response = self.post("/finish", ticket="id-30", round=rundowns.ROUND, inplace=True)
        self.assertIn("nothing to finish", response.text)
        self.assertEqual(len(self.writes()), 1)

    def test_an_accept_section_still_standing_and_the_rundown_of_the_same_ticket_have_their_own_keys(self):
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.post("/press", ticket="id-2", kind="accept")
        # Closed later with its rundown waiting (W-H10: the fake applies the accept's labels to every list, so the row joins after it).
        self.board.rows_by_label["label-7"].append(closed(2, at="2026-12-04T10:00:00Z"))
        self.board.rows_by_label["label-2"] = []
        self.refresh()
        page = self.page()
        self.assertIn('id="acts-t-ACM-2"', page)
        self.assertIn('id="acts-r-ACM-2"', page)


class HttpBodyTest(PressCase):
    def test_the_real_boards_request_holds_only_the_label_change(self):
        transport = FakeTransport()
        base = "https://board.example.test"
        transport.replies[base + "/api/issues/id-30"] = Reply(200, json.dumps(closed(30)))
        transport.write_replies[("PATCH", base + "/api/issues/id-30")] = Reply(200, json.dumps({"id": "id-30"}))
        project = self.project
        self.app.services = replace(self.fake.services, board_for=lambda p, deadline: HttpBoard(
            base + "/api/", "acme", "k" * 20, transport, deadline, 5, ["k" * 20]))
        response = self.press()
        self.assertIn("fdr_review_pending is removed", response.text)
        patches = [one for one in transport.writes if one[0] == "PATCH"]
        self.assertEqual(len(patches), 1)
        self.assertEqual(json.loads(patches[0][3]), {"labelIds": ["label-9"]})
        self.assertEqual([one[0] for one in transport.writes], ["PATCH"])
        self.assertIsNotNone(project)


class ListCallTest(helpers.unittest.TestCase):
    def test_the_real_list_call_is_one_read_of_the_closed_tickets_with_the_label_bounded_to_the_newest_hundred(self):
        from qa.answer import Deadline
        transport = FakeTransport()
        base = "https://board.example.test"
        url = base + "/api/companies/acme/issues?labelId=l%2F7&status=done&limit=100"
        transport.replies[url] = Reply(200, json.dumps([{"id": "i1"}, "junk"]))
        board = HttpBoard(base + "/api/", "acme", "k" * 20, transport, Deadline(10, helpers.Clock()), 5, ["k" * 20])
        self.assertEqual(board.closed_with_label("l/7", rundowns.LIST_LIMIT).value, [{"id": "i1"}])
        self.assertEqual([one[0] for one in transport.calls], [url])


class SlowTest(PressCase):
    def test_no_answer_is_held_settled_by_the_label_gone_and_never_sent_twice(self):
        self.board.answer_lost.add("update_issue")
        response = self.press()
        self.assertIn("has not landed yet", response.text)
        row = self.registry_store().latest_press("id-30", rundowns.ROUND)
        self.assertEqual(row.state, "unconfirmed")
        self.assertIn('data-qa-pending="held"', n.section(self.page(), "r-ACM-30"))
        again = self.press().text
        self.assertIn("may still land. Nothing was sent.", again)                 # held: nothing is sent again
        self.assertNotIn("comment", again.split("qa-result", 1)[1].split("</p>", 1)[0])
        self.assertEqual(len(self.writes()), 1)
        self.board.issues["id-30"] = closed(30, labels=(n.OTHER,))         # the board applied it after all
        self.clock.forward(10)
        held = self.client.get("/section?key=r-ACM-30&held=1", HOST)
        self.assertIn("fdr_review_pending is removed from ACM-30", held.text)
        self.assertEqual(self.registry_store().latest_press("id-30", rundowns.ROUND).state, "done")
        self.assertEqual(len(self.writes()), 1)

    def test_the_button_comes_back_only_after_a_read_two_minutes_on_still_shows_the_label(self):
        self.board.answer_lost.add("update_issue")
        self.press()
        self.clock.forward(60)
        self.page()
        self.assertEqual(self.registry_store().latest_press("id-30", rundowns.ROUND).state, "unconfirmed")
        self.clock.forward(presses.GIVE_BACK_AFTER_S)
        self.page()
        latest = self.registry_store().latest_press("id-30", rundowns.ROUND)
        self.assertEqual((latest.state, latest.given_back_at is not None), ("superseded", True))
        self.assertIn(">Rundown read<", n.section(self.page(), "r-ACM-30"))
        self.assertEqual(self.board.count("comments"), 0)          # no comment-based rule runs for a press that writes no comment

    def test_a_board_step_does_not_settle_a_held_press_without_reading_its_label(self):
        self.board.answer_lost.add("update_issue")
        self.press()
        self.fake.run_behind()
        self.clock.forward(presses.GIVE_BACK_AFTER_S + 30)
        self.board.calls.clear()
        self.app.refresher.read_behind(self.project, ("board",))
        self.fake.run_behind()
        self.assertEqual(self.registry_store().latest_press("id-30", rundowns.ROUND).state, "unconfirmed")

    def test_the_rundown_step_settles_a_held_press_by_reading_its_ticket(self):
        self.board.answer_lost.add("update_issue")
        self.press()
        self.board.issues["id-30"] = closed(30, labels=(n.OTHER,))
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-30"]
        self.clock.forward(10)
        self.app.refresher.read_behind(self.project, refresh.VIEW_STEPS)
        self.fake.run_behind()
        self.assertEqual(self.registry_store().latest_press("id-30", rundowns.ROUND).state, "done")


class ToldOnceTest(PressCase):
    def test_a_held_press_settled_by_a_read_is_told_once_in_its_own_section_or_at_the_top_never_in_another(self):
        self.board.issues["id-2"] = n.fresh(2, n.L2, n.OTHER)
        self.post("/press", ticket="id-2", kind="accept")
        # Closed later with its rundown waiting (W-H10: the fake applies the accept's labels to every list, so the row joins after it).
        self.board.rows_by_label["label-7"].append(closed(2, at="2026-12-04T10:00:00Z"))              # ACM-2's Accept section stands while its rundown is listed
        self.board.rows_by_label["label-2"] = []
        self.refresh()
        self.board.issues["id-2"] = closed(2)
        self.board.answer_lost.add("update_issue")
        self.press("id-2")
        self.board.answer_lost.discard("update_issue")
        self.board.issues["id-2"] = closed(2, labels=(n.OTHER,))
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-2"]
        self.clock.forward(10)
        self.app.refresher.read_behind(self.project, refresh.VIEW_STEPS)
        self.fake.run_behind()
        self.assertEqual(self.registry_store().latest_press("id-2", rundowns.ROUND).state, "done")
        page = self.page()
        told = "fdr_review_pending is removed from ACM-2"
        self.assertEqual(page.count(told), 1)
        self.assertIn(told, n.section(page, "top"))

    def test_a_post_for_a_rundown_that_left_is_never_answered_in_another_section_of_the_ticket(self):
        self.press()
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-30"]
        self.refresh()
        response = self.post("/press", ticket="id-30", kind="rundown", stay="1", inplace=True)
        self.assertIn('id="acts-top"', response.text)


class NotesTest(PressCase):
    def test_a_note_sent_from_the_section_is_a_comment_on_the_closed_ticket_and_the_label_is_left(self):
        self.post("/note", ticket="id-30", round=rundowns.ROUND, note="one more thing", do="save")
        response = self.post("/notify", ticket="id-30", round=rundowns.ROUND, inplace=True)
        self.assertIn("reopens it for the Lead", response.text)
        self.assertEqual([w["call"] for w in self.writes()], ["add_comment"])
        self.assertEqual(self.writes()[0]["ticket"], "id-30")
        self.assertIn("> one more thing", self.writes()[0]["body"])
        self.assertEqual(self.drafts(), [])

    def test_a_draft_of_a_rundown_that_left_has_a_place(self):
        self.post("/note", ticket="id-30", round=rundowns.ROUND, note="kept for later", do="save")
        self.board.rows_by_label["label-7"] = []
        self.refresh()
        page = self.page()
        self.assertIn("Notes on tickets that are no longer waiting", page)
        self.assertIn("kept for later", page)


class SelfRefreshTest(Case):
    def test_a_rundown_that_arrives_or_leaves_moves_the_version_and_is_in_the_fragment(self):
        self.warm()
        self.project.store.set_switch(fresh.SWITCH, True)
        before = json.loads(self.client.get("/view/version", HOST).text)["version"]
        page = self.page()
        self.assertIn('data-qa-unit="r-ACM-30"', page)
        self.board.rows_by_label["label-7"] = [one for one in self.board.rows_by_label["label-7"] if one["id"] != "id-30"]
        self.refresh()
        after = json.loads(self.client.get("/view/version", HOST).text)["version"]
        self.assertNotEqual(before, after)
        fragment = self.client.get("/view/board?tab=p-p1", HOST).text
        self.assertNotIn("r-ACM-30", fragment)
        self.assertIn('data-qa-unit="r-ACM-32"', fragment)

    def test_off_the_version_is_what_it_was(self):
        self.project.store.set_switch(fresh.SWITCH, True)
        self.refresh()
        off = json.loads(self.client.get("/view/version", HOST).text)["version"]
        self.board.rows_by_label["label-7"] = []
        del self.board.label_ids["fdr_review_pending"]
        self.refresh()
        self.assertEqual(off, json.loads(self.client.get("/view/version", HOST).text)["version"])


class BothStatesTest(Case):
    def test_each_state(self):
        def check(on):
            self.refresh()
            calls = self.refresh()
            self.assertEqual("closed_with_label" in calls, on)
            self.assertEqual("Rundowns to read" in self.page(), on)
        switch_help.each_state(self, self.project, rundowns.SWITCH, check)
