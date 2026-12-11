"""W-H11: accepted tickets in an Archive sub-tab, reopened by a note. Through the WSGI app against the fake board, on a fake clock.

Every value is made up; nothing opens a connection.
"""
import json
import re

import dataclasses

from markupsafe import escape

import helpers
import test_notes_presses as n
import test_view_page as tv
from qa import archive
from qa.answer import Answer, Deadline
from qa.board_http import HttpBoard
from qa.fakes.transport import FakeTransport
from qa.transport import Reply

HOST = n.HOST


def closed(number, project="p1", day=None, **extra):
    """A closed ticket: accepted on 1 November plus `day` days (by default number - 100), at ten."""
    day = (number - 100) if day is None else day
    when = "2026-11-%02dT10:00:00Z" % day if day <= 30 else "2026-12-%02dT10:00:00Z" % (day - 30)
    row = {"id": "id-%d" % number, "identifier": "ACM-%d" % number, "title": "Closed ticket %d" % number, "status": "done",
           "projectId": project, "completedAt": when, "updatedAt": when, "labels": [], "labelIds": [], "companyId": "acme",
           "assigneeAgentId": "a-lead"}
    row.update(extra)
    return row


def rundown(body, at="2026-11-30T09:00:00Z"):
    return {"id": "c-%s" % abs(hash(body)), "body": body, "createdAt": at, "authorType": "agent", "authorAgentId": "a-lead"}


class Case(n.Case):
    def setUp(self):
        super().setUp()
        self.rows = [closed(number) for number in range(101, 126)]          # 25 closed tickets in App, ACM-125 accepted last
        self.board.rows_by_status = {"done": self.rows}
        for row in self.rows:
            self.board.issues[row["id"]] = dict(row)
        self.page()
        self.fake.run_behind()
        self.never_read()
        self.board.calls.clear()

    def never_read(self):
        """W-J19: a board shown reads the closed list as an Archive shown does (the board's Complete lane). These tests begin where the
        list has not been read yet, as before any page was shown."""
        from contextlib import closing
        with closing(self.store()._connect()) as conn:
            conn.execute("delete from archive_list")

    def store(self):
        return self.registry_store()

    def names(self, method):
        return [name for name, _ in self.board.calls if name == method]

    def archive(self, path="/?tab=p-p1&sub=archive"):
        return self.page(path=path)

    def opened(self):
        """The Archive of App opened, its list read behind the open, and the page drawn again."""
        self.archive()
        self.fake.run_behind()
        text = self.archive()
        self.fake.run_behind()
        return text

    def shown(self, text):
        return re.findall(r'data-qa-archived="a-(ACM-\d+)"', text)


class SubTabsTest(Case):
    def calls_of_an_open(self):
        self.clock.forward(60)
        self.board.calls.clear()
        text = self.page(path="/?tab=p-p1")
        self.fake.run_behind()
        return text, list(self.board.calls)

    def test_not_open_each_tab_has_two_sub_tabs_and_nothing_archived_is_drawn_and_the_list_is_read_for_the_board(self):
        text, _ = self.calls_of_an_open()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])         # W-J19: the board's Complete lane is drawn from it
        # W-J16, ruled 2026-12-11: the sub-tabs are "Board" and "Archive", the Archive with no count (the address keeps `waiting`).
        self.assertIn('aria-label="The board or the Archive"', text)
        self.assertRegex(text, r'<a href="/\?tab=p-p1" data-qa-sub="waiting" aria-current="page">Board</a>')
        self.assertRegex(text, r'<a href="/\?tab=p-p1&amp;sub=archive" data-qa-sub="archive">Archive</a>')
        self.assertEqual(self.shown(text), [])
        self.assertIn('<span class="qa-count">1<span class="qa-sr"> waiting</span>', text)      # the tab still counts what waits

    def test_the_sub_tab_is_in_the_address_and_in_every_link_field_and_redirect_that_carries_the_tab(self):
        text = self.opened()
        self.assertRegex(text, r'<a href="/\?tab=p-p1&amp;sub=archive" data-qa-sub="archive" aria-current="page">')
        self.assertIn('href="/?tab=planning&amp;sub=archive" data-qa-tab="planning"', text)
        self.assertIn('<input type="hidden" name="sub" value="archive" data-qa-sub-field>', text)
        answer = self.post("/note", ticket="id-125", round=archive.ROUND, note="kept", do="save", tab="p-p1", sub="archive")
        self.assertEqual(answer.status, 303)
        self.assertEqual(answer.header("Location"), "/?tab=p-p1&sub=archive#acts-a-ACM-125")
        framed = self.page(path="/?frame=1&tab=p-p1&sub=archive")
        self.assertIn('href="/?frame=1&amp;tab=p-p1&amp;sub=archive" data-qa-sub="archive" aria-current="page"', framed)

    def test_a_sub_value_that_is_not_one_of_the_two_is_the_waiting_tickets(self):
        for asked in ("ARCHIVE", "archive%00", "x", "<b>"):
            text = self.page(path="/?tab=p-p1&sub=" + asked)
            self.assertRegex(text, r'data-qa-sub="waiting" aria-current="page"', asked)
            self.assertNotIn("<b>", text.split("qa-subtabs", 1)[1][:400])


class ListTest(Case):
    def test_the_first_open_says_it_is_being_read_reads_once_behind_and_shows_the_newest_ten(self):
        first = self.archive()
        self.assertIn(archive.BEING_READ, first)
        self.assertEqual(self.shown(first), [])
        self.fake.run_behind()
        self.assertEqual([args for name, args in self.board.calls if name == "closed_tickets"], [(archive.LIST_BOUND,)])
        text = self.archive()
        self.assertEqual(self.shown(text), ["ACM-%d" % number for number in range(125, 115, -1)])
        self.assertIn('href="/?tab=p-p1&amp;sub=archive&amp;shown=20#a-ACM-115"', text)        # Show 10 more, without script
        self.assertIn("Show 10 more", text)

    def test_reaching_the_end_loads_the_next_ten_then_five_and_the_end_from_what_is_kept(self):
        self.opened()
        self.board.calls.clear()
        more = self.client.get("/archive/items?tab=p-p1&after=a-ACM-116", HOST)
        self.assertEqual(more.status, 200)
        self.assertEqual(self.shown(more.text), ["ACM-%d" % number for number in range(115, 105, -1)])
        last = self.client.get("/archive/items?tab=p-p1&after=a-ACM-106", HOST)
        self.assertEqual(self.shown(last.text), ["ACM-%d" % number for number in range(105, 100, -1)])
        self.assertIn(archive.END % 25, last.text)
        self.assertNotIn("Show 10 more", last.text)
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [])                          # paging is from the kept list: no board call

    def test_without_script_show_10_more_is_a_page_with_ten_more(self):
        self.opened()
        self.assertEqual(len(self.shown(self.archive("/?tab=p-p1&sub=archive&shown=20"))), 20)
        self.assertEqual(len(self.shown(self.archive("/?tab=p-p1&sub=archive&shown=15"))), 20)       # a `shown` that is no number: test_whole_number

    def test_newest_accepted_first_by_completed_at_falling_back_to_updated_at(self):
        self.board.rows_by_status["done"] = [closed(201, day=3), closed(202, day=9, completedAt=None, updatedAt="2026-11-09T10:00:00Z"),
                                             closed(203, day=5), closed(204, completedAt="never", updatedAt="never")]
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.shown(self.archive()), ["ACM-202", "ACM-203", "ACM-201", "ACM-204"])

    def test_a_row_that_is_not_closed_not_this_boards_or_another_companys_is_not_listed(self):
        self.board.rows_by_status["done"] = [closed(201), closed(202, status="in_progress"), closed(203, identifier="OTH-203"),
                                             closed(204, companyId="other"), "not a row", closed(201)]
        self.archive()
        self.fake.run_behind()
        text = self.archive()
        self.assertEqual(self.shown(text), ["ACM-201"])
        self.assertNotIn("OTH-203", text)

    def test_a_list_cut_at_the_bound_says_so_on_the_page(self):
        self.board.rows_by_status["done"] = [closed(1000 + number, day=1) for number in range(archive.LIST_BOUND + 5)]
        self.archive()
        self.fake.run_behind()
        text = self.archive("/?tab=p-p1&sub=archive&shown=%d" % archive.LIST_BOUND)
        self.assertEqual(len(self.shown(text)), archive.LIST_BOUND)
        self.assertIn(escape(archive.CUT % archive.LIST_BOUND), text)

    def test_a_board_that_ignores_the_limit_is_cut_at_the_bound_after_sorting(self):
        """260 closed tickets sent whatever was asked, the oldest first: the newest 200 are kept, paged and counted, and no more."""
        rows = [closed(1000 + number, day=1, completedAt="2026-11-01T10:%02d:%02dZ" % divmod(number, 60)) for number in range(260)]
        self.board.rows_by_status["done"] = rows
        self.board.closed_tickets = lambda limit: Answer(value=[dict(one) for one in rows])
        self.archive()
        self.fake.run_behind()
        kept = archive.Kept.from_json(self.store().load_archive().body)
        self.assertEqual([one.identifier for one in kept.entries], ["ACM-%d" % number for number in range(1259, 1059, -1)])
        text = self.archive("/?tab=p-p1&sub=archive&shown=%d" % archive.LIST_BOUND)
        self.assertEqual(len(self.shown(text)), archive.LIST_BOUND)
        self.assertIn(escape(archive.END % archive.LIST_BOUND), text)
        self.assertIn(escape(archive.CUT % archive.LIST_BOUND), text)
        self.assertNotIn("Show 10 more", text)
        last = self.client.get("/archive/items?tab=p-p1&after=a-ACM-1060&count=%d" % archive.LIST_BOUND, HOST)
        self.assertEqual((last.status, self.shown(last.text)), (200, []))               # the 201st is never served
        self.assertNotIn("ACM-1059", last.text)
        self.assertIn(escape(archive.END % archive.LIST_BOUND), last.text)

    def test_a_read_that_fails_keeps_the_last_list_and_says_so(self):
        self.opened()
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.clock.forward(archive.LIST_EVERY_S)
        self.archive()
        self.fake.run_behind()
        text = self.archive()
        self.assertEqual(len(self.shown(text)), 10)
        self.assertIn("HTTP 502", text)

    def test_the_list_is_read_again_only_when_it_is_older_than_its_period(self):
        self.opened()
        self.board.calls.clear()
        self.clock.forward(archive.LIST_EVERY_S - 1)
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), [])
        self.clock.forward(1)
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])


class TabsTest(Case):
    def test_the_archive_of_a_project_with_nothing_waiting_opens_on_its_own_tab_before_its_list_is_read(self):
        self.board.rows_by_label = {"label-1": [], "label-2": [], "label-4": [n.prow(20)]}
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        self.never_read()                       # W-J19: the board shown just now read the list
        first = self.archive("/?tab=p-p1&sub=archive")
        self.assertIn('data-qa-archive="p-p1"', first)
        self.assertIn('data-qa-tab="p-p1" aria-current="page"', first)
        self.assertIn(archive.BEING_READ, first)
        self.fake.run_behind()
        self.assertEqual(self.shown(self.archive("/?tab=p-p1&sub=archive"))[:1], ["ACM-125"])
        # Only a board project the board named: anything else is the default tab, as before, and no part of the Archive.
        self.assertNotIn('data-qa-tab="p-nope"', self.archive("/?tab=p-nope&sub=archive"))
        self.assertEqual(self.client.get("/archive/items?tab=p-nope", HOST).status, 404)

    def test_planning_has_an_archive_and_a_ticket_with_no_project_is_in_project_not_known(self):
        self.board.rows_by_status["done"] = [closed(201, project="pp"), closed(202, project=""), closed(203, project="p9")]
        self.board.project_names["p9"] = "Quiet project"
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.shown(self.archive("/?tab=planning&sub=archive")), ["ACM-201"])
        self.assertEqual(self.shown(self.archive("/?tab=unknown&sub=archive")), ["ACM-202"])
        self.assertEqual(self.shown(self.archive("/?tab=p-p9&sub=archive")), ["ACM-203"])
        text = self.archive("/?tab=planning&sub=archive")
        # A project with nothing waiting has a tab once its closed tickets are known: it counts nothing waiting.
        self.assertIn('data-qa-tab="p-p9"><bdi>Quiet project</bdi> <span class="qa-count">0<', text)
        self.assertIn('data-qa-tab="unknown"><bdi>Project not known</bdi> <span class="qa-count">0<', text)
        quiet = self.page(path="/?tab=p-p9")
        self.assertIn("Nothing of this board project is waiting for you. Its closed tickets are under Archive.", quiet)
        app_panel = self.page(path="/?tab=p-p1").split('data-qa-panel="p-p1"', 1)[1].split("data-qa-panel=", 1)[0]
        self.assertNotIn("Nothing of this board project", app_panel)                # App has a ticket waiting


class PullsTest(Case):
    def test_an_archived_ticket_links_its_pull_requests_by_the_prefix_rule(self):
        from qa.githost import PullRequest
        self.fake.githost("alpha").set_pulls("app", PullRequest("app", 7, "merged", "ACM-125-fix", "The fix",
                                                                "https://git.example.test/acme/app/-/merge_requests/7/diffs"))
        self.opened()
        self.clock.forward(3600)
        self.archive()
        self.fake.run_behind()
        item = self.archive().split('id="a-ACM-125"', 1)[1].split("</li>", 1)[0]
        self.assertIn('href="https://git.example.test/acme/app/-/merge_requests/7/diffs"', item)
        self.assertIn("Pull request 7, merged: the diff", item)


class RundownTest(Case):
    def setUp(self):
        super().setUp()
        self.board.comments_by_issue["id-125"] = [rundown("## Rundown\n**All met.** <script>x</script>"),
                                                  {"body": "QA notes\n> later", "createdAt": "2026-11-30T10:00:00Z", "authorType": "user"}]
        self.opened()
        self.board.calls.clear()

    def ask(self, ticket="id-125"):
        return self.client.get("/archive/rundown?ticket=" + ticket, HOST)

    def test_it_is_read_once_when_opened_drawn_as_markdown_and_kept_until_updated_at_moves(self):
        first = self.ask()
        self.assertEqual(first.status, 200)
        self.assertIn('data-qa-rundown-state="reading"', first.text)
        self.assertEqual(self.board.calls, [])                          # never in the request
        self.ask()
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [("comments", ("id-125", archive.RUNDOWN_COMMENTS))])
        drawn = self.ask().text
        self.assertIn('data-qa-rundown-state="read"', drawn)
        self.assertIn("<strong>All met.</strong>", drawn)
        self.assertIn("&lt;script&gt;", drawn)
        self.assertNotIn("<script>x", drawn)
        self.fake.run_behind()
        self.assertEqual(len(self.names("comments")), 1)                 # opened again: kept
        self.board.rows_by_status["done"][-1] = closed(125, updatedAt="2026-12-02T10:00:00Z")
        self.clock.forward(archive.LIST_EVERY_S)
        self.archive()
        self.fake.run_behind()
        self.assertIn('data-qa-rundown-state="reading"', self.ask().text)
        self.fake.run_behind()
        self.assertEqual(len(self.names("comments")), 2)

    def test_a_ticket_the_kept_list_of_this_project_does_not_hold_is_not_read(self):
        for ticket in ("id-1", "id-999", "", "id-125%00", "<x>"):
            self.assertEqual(self.ask(ticket).status, 404, ticket)
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [])

    def test_without_script_a_link_opens_the_ticket_and_the_next_load_shows_it(self):
        text = self.archive()
        self.assertIn('href="/?tab=p-p1&amp;sub=archive&amp;shown=10&amp;open=ACM-125#a-ACM-125"', text)
        opened = self.archive("/?tab=p-p1&sub=archive&open=ACM-125")
        self.assertIn(archive.RUNDOWN_BEING_READ, opened)
        self.fake.run_behind()
        self.assertIn("<strong>All met.</strong>", self.archive("/?tab=p-p1&sub=archive&open=ACM-125"))
        self.assertEqual(len(self.names("comments")), 1)

    def test_a_read_that_failed_is_not_tried_again_for_a_minute_however_often_the_ticket_is_opened(self):
        self.board.problems["comments"] = "reading the comments on a ticket could not be done: HTTP 502"
        for _ in range(5):
            self.clock.forward(1)
            self.ask()
            self.fake.run_behind()
            self.archive("/?tab=p-p1&sub=archive&open=ACM-125")
            self.fake.run_behind()
        self.assertEqual(len(self.names("comments")), 1)
        self.assertIn("It could not be read: reading the comments on a ticket could not be done: HTTP 502", self.ask().text)
        self.clock.forward(archive.RUNDOWN_RETRY_S)
        self.assertIn('data-qa-rundown-state="reading"', self.ask().text)
        self.fake.run_behind()
        self.assertEqual(len(self.names("comments")), 2)

    def test_a_secret_of_the_project_is_taken_out_and_a_long_rundown_is_cut(self):
        key = helpers.SECRET_VALUES["board_key"]
        self.board.comments_by_issue["id-124"] = [rundown("The key is %s. " % key + "word " * 5000)]
        self.ask("id-124")
        self.fake.run_behind()
        kept = self.store().archive_rundowns()["id-124"].text
        self.assertNotIn(key, kept + self.ask("id-124").text)
        self.assertEqual(len(kept), archive.TEXT_MAX + len(archive.CUT_MARK))

    def test_no_agent_comment_is_said(self):
        self.board.comments_by_issue["id-124"] = [{"body": "QA notes\n> hi", "createdAt": "2026-11-30T10:00:00Z", "authorType": "user"},
                                                  dict(rundown("taken back", at="2026-11-30T11:00:00Z"), deletedAt="2026-11-30T12:00:00Z")]
        self.ask("id-124")
        self.fake.run_behind()
        self.assertIn(escape(archive.NO_RUNDOWN), self.ask("id-124").text)


class SendTest(Case):
    def setUp(self):
        super().setUp()
        self.opened()
        self.board.calls.clear()

    def send(self, note="please look again", client=None, ticket="id-125", **kw):
        return self.post("/notify", client=client, ticket=ticket, round=archive.ROUND, note=note, tab="p-p1", sub="archive", **kw)

    def test_send_to_team_posts_one_comment_with_the_by_line_and_changes_nothing_else(self):
        text = self.archive()
        self.assertIn("Send to team", text)
        self.assertIn(escape(archive.SENDING_SAYS), text)
        self.send()
        writes = self.board.writes
        self.assertEqual([one["call"] for one in writes], ["add_comment"])
        self.assertEqual(writes[0]["ticket"], "id-125")
        body = writes[0]["body"]
        self.assertTrue(body.startswith("QA notes\n"))
        self.assertIn("\n> please look again\n", body)
        self.assertIn("By: alice", body)
        # The fresh read that confirms it is this project's; W-J21: and, an agent holding it, the one after that says if it reopened
        self.assertEqual(self.names("issue"), ["issue", "issue"])
        after = self.archive()
        self.assertIn("<strong>Sent to the team</strong> by alice on ", after)
        self.assertEqual(self.store().drafts_of("alice"), [])
        # Reopened and accepted again: the mark was of the earlier closing, and is not shown on this one.
        self.board.rows_by_status["done"][-1] = closed(125, completedAt="2026-12-03T10:00:00Z", updatedAt="2026-12-03T10:00:00Z")
        self.fake.run_behind()
        self.assertNotIn("<strong>Sent to the team</strong>", self.archive())

    def test_a_team_rounds_draft_on_a_ticket_since_closed_is_an_archive_note_sent_by_send_to_team(self):
        # W-J12 (QA of the build): a note written to the team on a ticket that then closed is under it in the Archive, as a note of any
        # other round is. Its button says what it does there, Send to team, and its press is the Archive's own: the fresh read, one
        # comment, the Archive's answer. Never a button whose press is refused, and never under the notes no longer waiting too.
        self.store().save_draft("alice", "id-125", "team", "my answer, never sent", self.clock(), "ACM-125", True)
        text = self.archive()
        block = n.section(text, "a-ACM-125")
        self.assertIn("written in the team round of ACM-125", block)
        self.assertIn(">Send to team (1)</button>", block)
        self.assertNotIn("Notify the team", block)
        self.assertIn(escape(archive.SENDING_SAYS), block)
        self.assertNotIn("my answer, never sent", n.section(self.page(path="/?tab=planning"), "orphans"))
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, draft_round="team", tab="p-p1", sub="archive", inplace=True)
        self.assertIn("Sent to the team: 1 note on ACM-125 as one comment.", answer.text)
        self.assertEqual([name for name, _ in self.board.calls if name in ("issue", "add_comment")], ["issue", "add_comment", "issue"])
        self.assertEqual(self.store().drafts_of("alice"), [])

    def test_a_send_asks_for_one_read_of_the_list_and_a_failing_board_is_not_asked_again_at_once(self):
        self.send()
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])
        self.archive()
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])      # the ask was answered by that read
        self.board.problems["closed_tickets"] = "reading the closed tickets could not be done: HTTP 502"
        self.send(note="a second note")
        self.fake.run_behind()
        self.archive()
        self.fake.run_behind()
        self.assertEqual(len(self.names("closed_tickets")), 2)                  # failed: not tried again within the minute
        self.clock.forward(archive.LIST_RETRY_S)
        self.archive()
        self.fake.run_behind()
        self.assertEqual(len(self.names("closed_tickets")), 3)

    def reopening_board_read_at_once(self):
        """As the real service runs it: the read a send queues runs on a thread at once, and this board reopens a closed ticket on a
        comment (its rule), so the list that read keeps no longer holds the ticket when the answer is drawn."""
        self.fake.run_behind()
        self.app.refresher._services = dataclasses.replace(self.app.refresher._services, behind=lambda task: task())
        add = self.board.add_comment

        def add_comment(issue_id, body):
            answer = add(issue_id, body)
            if answer.ok:
                self.board.rows_by_status["done"] = [one for one in self.board.rows_by_status["done"] if one["id"] != issue_id]
            return answer
        self.board.add_comment = add_comment

    def test_send_again_on_a_held_archive_note_answers_in_its_own_block_even_when_the_ticket_has_just_left(self):
        self.board.answer_lost["add_comment"] = "comment"
        self.send()
        self.board.answer_lost.clear()
        self.reopening_board_read_at_once()
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, resend="yes", tab="p-p1", sub="archive", inplace=True)
        self.assertIn('id="acts-a-ACM-125"', answer.text)
        self.assertIn("<strong>Sent to the team</strong> by alice on ", answer.text)
        self.assertNotIn("may already have been sent", answer.text)
        self.assertEqual(len(self.board.writes), 2)

    def test_send_again_without_script_comes_back_to_the_archive_and_says_it_where_it_is_drawn(self):
        self.board.answer_lost["add_comment"] = "comment"
        self.send()
        self.board.answer_lost.clear()
        self.reopening_board_read_at_once()
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, resend="yes", tab="p-p1", sub="archive")
        self.assertEqual(answer.status, 303)
        self.assertTrue(answer.header("Location").startswith("/?tab=p-p1&sub=archive"), answer.header("Location"))
        self.assertIn("Sent to the team: 1 note on ACM-125", self.client.get(answer.header("Location").split("#")[0], HOST).text)

    def test_discard_on_a_held_archive_note_answers_in_its_own_block_with_its_box(self):
        self.board.answer_lost["add_comment"] = "comment"
        self.send()
        answer = self.post("/note", ticket="id-125", round=archive.ROUND, do="discard_held", tab="p-p1", sub="archive", inplace=True)
        self.assertIn('id="acts-a-ACM-125"', answer.text)
        self.assertIn('id="note-a-ACM-125"', answer.text)
        self.assertIn("Discarded 1 note", answer.text)
        plain = self.post("/note", ticket="id-125", round=archive.ROUND, do="discard_held", tab="p-p1", sub="archive")
        self.assertEqual(plain.header("Location"), "/?tab=p-p1&sub=archive#acts-a-ACM-125")

    def test_only_a_presser_and_only_through_the_gate(self):
        bob = self.sign_in("bob")
        self.assertEqual(self.send(client=bob).status, 403)
        bad = self.client.post("/notify", HOST, {"ticket": "id-125", "round": archive.ROUND, "note": "x", "csrf_token": "wrong"})
        self.assertEqual(bad.status, 403)
        self.assertEqual(self.board.writes, [])

    def test_signed_out_the_archives_addresses_give_nothing_of_it(self):
        import helpers as h
        anyone = h.Client(self.app)
        for path in ("/archive/items?tab=p-p1", "/archive/items?tab=p-p1&after=a-ACM-116&count=10", "/archive/rundown?ticket=id-125"):
            answer = anyone.get(path, HOST)
            self.assertEqual(answer.status, 401, path)
            self.assertNotIn("ACM-", answer.text, path)
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [])

    def test_a_post_for_the_archive_naming_a_ticket_its_kept_list_does_not_hold_sends_nothing(self):
        # W-J15, always on: an open ticket of this project, an id no list holds, markup: none is the Archive's to send on.
        for ticket in ("id-1", "id-999", '"><script>alert(1)</script>'):
            answer = self.post("/notify", ticket=ticket, round=archive.ROUND, note="forged", tab="p-p1", sub="archive", inplace=True)
            self.assertNotIn("Sent to the team", answer.text, ticket)
            self.assertNotIn("<script>alert(1)", answer.text)
        self.assertEqual(self.board.writes, [])
        self.assertEqual(self.names("add_comment"), [])

    def test_once_reopened_on_the_board_it_leaves_the_archive_and_comes_back_waiting_with_its_note(self):
        self.send()
        self.board.comments_by_issue["id-125"] = [{"id": "c-1", "body": self.board.writes[0]["body"], "createdAt": "2026-12-02T10:00:00Z",
                                                   "authorType": "user"}]
        self.board.rows_by_status["done"] = self.rows[:-1]                # the board reopened it
        self.fake.run_behind()                                           # the send asked for the list to be read again
        text = self.archive()
        self.assertNotIn("ACM-125", "".join(self.shown(text)))
        self.board.rows_by_label["label-1"].append(tv.row(125, (n.L1,)))
        self.page()
        self.fake.run_behind()
        waiting = self.page(path="/?tab=p-p1")
        self.assertIn('id="acts-t-ACM-125"', waiting)
        self.assertIn("please look again", waiting.split('<a href="https://board.example.test/ACM/issues/ACM-125"', 1)[1])
        # The board's comments hold it now: it is among the notes already sent, once, no longer also as sent from the Archive.
        self.assertEqual(waiting.split('id="acts-t-ACM-125"', 1)[1].split('id="acts-', 1)[0].count("please look again"), 1)

    def waiting_block(self):
        self.board.rows_by_status["done"] = self.rows[:-1]
        self.board.rows_by_label["label-1"].append(tv.row(125, (n.L1,)))
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()
        return self.page(path="/?tab=p-p1").split('id="acts-t-ACM-125"', 1)[1].split('id="acts-', 1)[0]

    def test_the_note_sent_from_the_archive_is_shown_on_the_ticket_when_it_waits_again_said_as_sent_from_the_archive(self):
        self.send()
        block = self.waiting_block()                                     # before the board's comments show it
        self.assertIn("Sent from the Archive", block)
        self.assertIn("please look again", block)

    def test_a_board_that_does_not_answer_holds_the_note_and_nothing_is_sent_twice(self):
        self.board.answer_lost["add_comment"] = "comment"
        answer = self.send()
        self.assertEqual(answer.status, 303)
        self.assertIn("may have been sent", self.archive())
        self.send(note="")                                                # a second Send with nothing new: nothing goes
        self.assertEqual(len(self.board.writes), 1)
        held = [one for one in self.store().drafts_of("alice") if one.held]
        self.assertEqual([one.body for one in held], ["please look again"])

    def test_a_note_that_rode_a_press_the_board_has_not_answered_is_not_sent_a_second_way_from_the_archive(self):
        """Accept with a note; the answer is lost and the re-read fails, so the press is held with its note. The board did close the
        ticket and the Archive lists it: its block there shows the round 2 note, and does not send it."""
        from qa.handlers import notes
        self.post("/note", ticket="id-2", round="2", note="rode with the accept", do="save")
        self.board.write_lost.add("update_issue")                       # nothing of the update reached the board (W-H15: named)
        self.board.on_write = lambda call: self.board.problems.__setitem__("issue", "reading the ticket could not be done: HTTP 502")
        self.post("/press", ticket="id-2", kind="accept")
        self.board.write_lost.clear()
        self.board.on_write = None
        self.board.rows_by_status["done"] = self.rows + [closed(126, id="id-2", identifier="ACM-2")]
        self.store().ask_archive(self.clock())                           # the list is read again now, the press still held
        self.archive()
        self.fake.run_behind()
        del self.board.problems["issue"]
        self.board.issues["id-2"] = closed(126, id="id-2", identifier="ACM-2")
        self.assertEqual([one.state for one in self.store().all_presses()], ["unconfirmed"])
        self.assertIn("rode with the accept", self.archive().split('id="a-ACM-2"', 1)[1].split("</li>", 1)[0])
        before = len(self.board.writes)
        answer = self.post("/notify", ticket="id-2", round=archive.ROUND, draft_round="2", tab="p-p1", sub="archive", inplace=True)
        self.assertIn(escape(notes.HELD_PRESS), answer.text)
        self.assertEqual(len(self.board.writes), before)
        self.send(ticket="id-2", note="a new note from the Archive")      # a note written here is not the press's: it goes
        self.assertEqual(len(self.board.writes), before + 1)
        self.assertNotIn("rode with the accept", self.board.writes[-1]["body"])

    def test_a_ticket_reopened_before_the_send_still_gets_the_note_and_the_page_says_so(self):
        self.board.issues["id-125"]["status"] = "in_progress"
        answer = self.send(inplace=True)
        self.assertEqual(len(self.board.writes), 1)
        self.assertIn(archive.NO_LONGER_CLOSED % "ACM-125", answer.text)

    def test_a_ticket_the_fresh_read_shows_is_not_this_projects_is_not_written_to(self):
        for change in ({"identifier": "OTH-125"}, {"companyId": "other"}):
            self.board.issues["id-125"] = dict(closed(125), **change)
            self.send(note="kept %s" % sorted(change))
        self.assertEqual(self.board.writes, [])
        self.assertEqual(sorted(one.body for one in self.store().drafts_of("alice")), ["kept ['companyId']", "kept ['identifier']"])

    def test_a_draft_saved_in_the_archive_follows_the_ticket_back_to_the_waiting_list(self):
        self.post("/note", ticket="id-125", round=archive.ROUND, note="draft in the archive", do="save", tab="p-p1", sub="archive")
        self.assertEqual([(one.round, one.body) for one in self.store().drafts_of("alice")], [(archive.ROUND, "draft in the archive")])
        self.assertNotIn("Notes on tickets that are no longer waiting", self.page(path="/?tab=planning"))
        self.board.rows_by_status["done"] = self.rows[:-1]
        self.board.rows_by_label["label-1"].append(tv.row(125, (n.L1,)))
        self.clock.forward(archive.LIST_EVERY_S)
        self.archive()
        self.fake.run_behind()
        waiting = self.page(path="/?tab=p-p1").split('id="acts-t-ACM-125"', 1)[1]
        self.assertIn("written in the Archive of ACM-125", waiting)
        self.assertIn("draft in the archive", waiting)
        self.post("/notify", ticket="id-125", round="1", draft_round=archive.ROUND)
        self.assertEqual([one["call"] for one in self.board.writes], ["add_comment"])

    def test_the_real_board_is_sent_one_comment_and_nothing_else_between_two_reads(self):
        transport = FakeTransport()
        base = "https://board.example.test/api/"
        transport.replies[base + "issues/id-125"] = Reply(200, json.dumps(closed(125)))
        transport.write_replies[("POST", base + "issues/id-125/comments")] = Reply(201, json.dumps({"id": "c-9"}))
        self.app.services = dataclasses.replace(self.app.services, board_for=lambda project, deadline: HttpBoard(
            base, "acme", "k" * 20, transport, Deadline(30, self.clock), 5, []))
        self.send()
        self.assertEqual([one[0] for one in transport.calls], [base + "issues/id-125"] * 2)        # W-J21: before, and after (held)
        self.assertEqual([(one[0], one[1]) for one in transport.writes], [("POST", base + "issues/id-125/comments")])
        self.assertEqual(sorted(json.loads(transport.writes[0][3])), ["body"])


class UnheldTest(Case):
    """Paperclip v2026.1207.0: a person's comment reopens a closed ticket only when it has an assigned agent. A closed ticket nobody holds
    stays closed, and the Archive says so before Send to team and after it; a held one's words are unchanged."""
    def setUp(self):
        super().setUp()
        for row in (self.rows[-1], self.board.issues["id-125"]):
            row["assigneeAgentId"] = None
        self.opened()
        self.board.calls.clear()

    def block(self, text, identifier):
        return text.split('id="acts-a-%s"' % identifier, 1)[1].split('id="acts-', 1)[0]

    def send(self, ticket):
        return self.post("/notify", ticket=ticket, round=archive.ROUND, note="please look", tab="p-p1", sub="archive", inplace=True)

    def test_before_the_press_an_unheld_ticket_says_nobody_is_woken_and_a_held_one_is_as_before(self):
        text = self.archive()
        self.assertIn(str(escape(archive.UNHELD_SAYS)), self.block(text, "ACM-125"))
        self.assertNotIn(str(escape(archive.SENDING_SAYS)), self.block(text, "ACM-125"))
        self.assertIn(str(escape(archive.SENDING_SAYS)), self.block(text, "ACM-124"))
        self.assertNotIn(str(escape(archive.UNHELD_SAYS)), self.block(text, "ACM-124"))

    def test_after_the_press_the_note_is_posted_and_the_answer_never_says_it_returns(self):
        answer = self.send("id-125")
        self.assertEqual([one["call"] for one in self.board.writes], ["add_comment"])
        self.assertIn(str(escape(archive.UNHELD_SENT % "ACM-125")), answer.text)
        for word in ("reopen", "return", "come back to the waiting list."):
            self.assertNotIn(word, answer.text.split("Sent to the team:", 1)[1].split("</", 1)[0], word)
        held = self.send("id-124")
        self.assertIn("Sent to the team: 1 note on ACM-124 as one comment. Nothing else on the ticket was changed.", held.text)
        self.assertNotIn("Nobody holds", held.text)

    def test_only_a_row_that_says_nobody_holds_it_is_unheld_and_one_that_does_not_say_is_as_held(self):
        bare = closed(103)
        del bare["assigneeAgentId"]
        rows = [closed(101), closed(102, assigneeAgentId=None), bare, closed(104, assigneeAgentId="  "), closed(105, assigneeAgentId=0),
                closed(106, assigneeAgentId="a" * 5000)]
        entries = archive.select(rows, "ACM", "acme")
        self.assertEqual({one.identifier: one.unheld for one in entries},
                         {"ACM-101": False, "ACM-102": True, "ACM-103": False, "ACM-104": True, "ACM-105": False, "ACM-106": False})
        self.assertEqual([archive.unheld_row(row) for row in rows], [False, True, False, True, False, False])
        self.assertLessEqual(max(len(one.assignee or "") for one in entries), archive.HOLDER_MAX)     # an id, kept bounded and never drawn
        kept = archive.Kept.from_json(archive.Kept(tuple(entries)).to_json())
        self.assertEqual([one.unheld for one in kept.entries], [one.unheld for one in entries])
        old = archive.Kept.from_json('{"entries": [{"id": "id-1", "identifier": "ACM-1", "title": "t"}]}')
        self.assertFalse(old.entries[0].unheld)          # kept before the holder was: today's words until the next read

    def test_a_list_kept_before_the_holder_was_kept_draws_todays_words(self):
        kept = self.store().load_archive()
        body = json.loads(kept.body)
        for one in body["entries"]:
            del one["assignee"]
        self.store().save_archive(kept.read_at, json.dumps(body))
        text = self.archive()
        self.assertIn(str(escape(archive.SENDING_SAYS)), self.block(text, "ACM-125"))
        self.assertNotIn("Nobody holds", text)

    def test_a_fresh_read_that_does_not_say_who_holds_it_claims_nothing(self):
        del self.board.issues["id-125"]["assigneeAgentId"]
        answer = self.send("id-125")
        self.assertIn("Sent to the team: 1 note on ACM-125", answer.text)
        self.assertNotIn("Nobody holds ACM-125", answer.text)

    def test_a_fresh_read_that_fails_sends_nothing_and_claims_nothing(self):
        self.board.issues.pop("id-125")           # the board does not return it
        answer = self.send("id-125")
        self.assertEqual(self.board.writes, [])
        for word in ("Sent to the team", "Nobody holds ACM-125", "reopen"):
            self.assertNotIn(word, answer.text, word)

    def test_the_answer_follows_the_fresh_read_not_the_page(self):
        # Held when the list was read, nobody holds it at the send: the sentence and the block both say so.
        self.board.issues["id-124"]["assigneeAgentId"] = None
        answer = self.send("id-124")
        self.assertIn(str(escape(archive.UNHELD_SENT % "ACM-124")), answer.text)
        self.assertIn(str(escape(archive.UNHELD_SAYS)), answer.text)
        self.assertNotIn(str(escape(archive.SENDING_SAYS)), answer.text)
        # Nobody held it when the list was read, an agent holds it at the send: nothing says nobody does.
        self.board.issues["id-125"]["assigneeAgentId"] = "a-lead"
        answer = self.send("id-125")
        self.assertIn("Sent to the team: 1 note on ACM-125", answer.text)
        self.assertNotIn("Nobody holds", answer.text)
        self.assertIn(str(escape(archive.SENDING_SAYS)), answer.text)


class CostTest(Case):
    def test_the_poll_reads_the_list_once_a_period_whether_a_board_or_an_archive_is_shown(self):
        # W-J19: a board's poll makes the read due as an open Archive's does: one floor, one read a period for the two.
        self.opened()
        self.fake.run_behind()
        self.board.calls.clear()
        self.client.get("/view/version", HOST)
        self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), [])
        self.clock.forward(archive.LIST_EVERY_S)
        self.client.get("/view/version", HOST)                           # no Archive open on this page: a board
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])
        answer = self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.assertIn("archive", answer.text)
        self.fake.run_behind()
        self.assertEqual(self.names("closed_tickets"), ["closed_tickets"])

    def test_the_poll_answer_says_when_the_first_ten_moved(self):
        self.opened()
        before = json.loads(self.client.get("/view/version?tab=p-p1&sub=archive", HOST).text)["archive"]
        self.board.rows_by_status["done"] = self.rows + [closed(126)]
        self.clock.forward(archive.LIST_EVERY_S)
        self.client.get("/view/version?tab=p-p1&sub=archive", HOST)
        self.fake.run_behind()
        after = json.loads(self.client.get("/view/version?tab=p-p1&sub=archive", HOST).text)["archive"]
        self.assertNotEqual(before, after)
        plain = json.loads(self.client.get("/view/version", HOST).text)
        self.assertNotIn("archive", plain)


class TwoProjectsTest(helpers.Workspace):
    """One project's Archive, kept list, rundowns, notes and drafts never show on or act for another."""

    def setUp(self):
        super().setUp()
        from qa.board import Identity
        from qa.fakes.services import FakeServices
        from qa.wsgi import App
        users = {"alice": helpers.hash_for(n.PW["alice"])}
        self.add_project("alpha", users=users)
        self.add_project("beta", users=users, board={"base_url": "https://board.beta.example.test", "company": "beta-co",
                                                     "ticket_prefix": "BET", "planning_project": "Planning"})
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.alpha, self.beta = self.fake.board("alpha"), self.fake.board("beta")
        self.beta.identity = Answer(value=Identity(("beta-co",), False))
        for board in (self.alpha, self.beta):
            board.project_names = {"p1": "App"}
        self.alpha.rows_by_status = {"done": [closed(n_) for n_ in range(101, 104)]}
        self.beta.rows_by_status = {"done": [closed(n_, identifier="BET-%d" % n_, id="b-%d" % n_, companyId="beta-co") for n_ in range(201, 203)]}
        for board in (self.alpha, self.beta):
            board.issues = {row["id"]: dict(row) for row in board.rows_by_status["done"]}
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        self.client = helpers.Client(self.app)
        for host in ("qa.alpha.example.test", "qa.beta.example.test"):
            page = self.client.get("/signin", host)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            self.client.post("/signin", host, {"username": "alice", "password": n.PW["alice"], "csrf_token": token})
            self.client.get("/", host)
        self.fake.run_behind()

    def store(self, name):
        return self.app.registry._projects[name].store

    def get(self, host, path):
        return self.client.get(path, "qa.%s.example.test" % host)

    def test_each_project_has_its_own_archive_and_acts_only_for_itself(self):
        self.get("alpha", "/?tab=p-p1&sub=archive")
        self.get("beta", "/?tab=p-p1&sub=archive")
        self.fake.run_behind()
        alpha = self.get("alpha", "/?tab=p-p1&sub=archive").text
        beta = self.get("beta", "/?tab=p-p1&sub=archive").text
        self.assertIn("ACM-103", alpha)
        self.assertNotIn("BET-201", alpha)
        self.assertIn("BET-201", beta)
        self.assertNotIn("ACM-10", beta)
        self.assertEqual(self.get("beta", "/archive/rundown?ticket=id-103").status, 404)
        self.assertEqual(self.get("alpha", "/archive/rundown?ticket=b-201").status, 404)
        token = re.search(r'name="csrf_token" value="([^"]+)"', beta).group(1)
        sent = self.client.post("/notify", "qa.beta.example.test", {"ticket": "id-103", "round": archive.ROUND, "note": "wrong project",
                                                                    "csrf_token": token})
        self.assertEqual(sent.status, 303)
        self.assertEqual(self.alpha.writes + self.beta.writes, [])
        self.client.post("/notify", "qa.beta.example.test", {"ticket": "b-201", "round": archive.ROUND, "note": "right project",
                                                            "csrf_token": token})
        self.assertEqual([(one["call"], one["ticket"]) for one in self.beta.writes], [("add_comment", "b-201")])
        self.assertEqual(self.alpha.writes, [])
        self.assertEqual(self.store("alpha").archive_sent(), {})
        self.assertEqual(self.store("alpha").drafts_of("alice"), [])


class ReopenedAnswerTest(Case):
    """W-J21: the answer to Send to team says what became of a held closed ticket. A person's comment reopens a closed ticket an agent
    holds (the board's rule), so after a note went on one the ticket is read once more: reopened, the answer says so in place of
    "Nothing else on the ticket was changed."; still closed, or that read failed, today's sentence. A ticket nobody holds is not read
    again (the comment does not reopen it): today's unheld sentence. A first read that fails sends nothing, as today."""
    REOPENED = ("Sent to the team: 1 note on ACM-124 as one comment. The board reopened it for the team: it leaves the Archive and comes "
                "back to the board.")
    TODAY = "Sent to the team: 1 note on ACM-124 as one comment. Nothing else on the ticket was changed."

    def setUp(self):
        super().setUp()
        self.board.issues["id-125"]["assigneeAgentId"] = None
        self.board.rows_by_status["done"][-1]["assigneeAgentId"] = None
        self.opened()
        self.board.calls.clear()

    def send(self, ticket="id-124"):
        return self.post("/notify", ticket=ticket, round=archive.ROUND, note="please look", tab="p-p1", sub="archive", inplace=True).text

    def board_reopens(self, after=None):
        add = self.board.add_comment

        def add_comment(issue_id, body):
            answer = add(issue_id, body)
            if answer.ok and self.board.issues.get(issue_id, {}).get("assigneeAgentId"):
                self.board.issues[issue_id] = dict(self.board.issues[issue_id], status="todo")
            if after:
                after(issue_id)
            return answer
        self.board.add_comment = add_comment

    def said(self, text):
        return str(escape(text))

    def test_a_held_ticket_the_board_reopened_says_so(self):
        self.board_reopens()
        text = self.send()
        self.assertIn(self.said(self.REOPENED), text)
        self.assertNotIn("Nothing else on the ticket was changed", text)
        self.assertEqual([name for name, _ in self.board.calls if name in ("issue", "add_comment")], ["issue", "add_comment", "issue"])

    def test_a_held_ticket_still_closed_after_the_send_says_todays_sentence(self):
        text = self.send()
        self.assertIn(self.said(self.TODAY), text)
        self.assertNotIn("reopened it", text)

    def test_a_held_ticket_whose_read_after_the_send_fails_says_todays_sentence(self):
        self.board_reopens(after=lambda issue_id: self.board.issues.pop(issue_id))
        text = self.send()
        self.assertIn(self.said(self.TODAY), text)
        self.assertNotIn("reopened it", text)
        self.assertEqual([one["call"] for one in self.board.writes], ["add_comment"])

    def test_an_unheld_ticket_says_todays_unheld_sentence_and_is_not_read_again(self):
        self.board_reopens()
        text = self.send("id-125")
        self.assertIn(self.said(archive.UNHELD_SENT % "ACM-125"), text)
        self.assertNotIn("reopened it", text)
        self.assertEqual([name for name, _ in self.board.calls if name in ("issue", "add_comment")], ["issue", "add_comment"])

    def test_a_first_read_that_fails_sends_nothing_and_says_todays_not_confirmed(self):
        self.board.issues.pop("id-124")
        text = self.send()
        self.assertEqual(self.board.writes, [])
        self.assertIn("the board did not return it", text)
        self.assertNotIn("Sent to the team", text)

    def test_a_ticket_someone_had_reopened_before_the_send_says_todays_sentence_for_it(self):
        self.board.issues["id-124"]["status"] = "todo"
        text = self.send()
        self.assertIn(self.said(self.TODAY + " " + archive.NO_LONGER_CLOSED % "ACM-124"), text)
        self.assertNotIn("The board reopened it", text)

    def test_the_read_after_is_believed_only_of_this_ticket_of_this_board(self):
        # What the read after answers is held to what every single read is (section.confirm_ticket_row) and to the ticket the note
        # went on: a row of another company, of another board's numbers, or of another ticket says nothing about this one.
        wrongs = ({"companyId": "other"}, {"identifier": "OTH-120"}, {"identifier": "ACM-125"}, {"status": 7}, {"status": ""})
        self.board_reopens(after=lambda issue_id: self.board.issues[issue_id].update(wrongs[int(issue_id[-1])]))
        for number in range(len(wrongs)):
            text = self.send("id-12%d" % number)
            self.assertIn(self.said(self.TODAY.replace("ACM-124", "ACM-12%d" % number)), text, wrongs[number])
            self.assertNotIn("reopened it", text)

    def test_the_read_after_has_a_reads_own_time_not_a_presss(self):
        from qa import presses
        from qa.services import BOARD_TIMEOUT_S
        board_for, budgets = self.app.services.board_for, []
        self.app.services = dataclasses.replace(self.app.services, board_for=lambda project, deadline: (
            budgets.append(deadline.total_s), board_for(project, deadline))[1])
        self.board_reopens()
        self.assertIn(self.said(self.REOPENED), self.send())
        self.assertEqual(budgets[-1], BOARD_TIMEOUT_S)              # the note has gone: its answer waits on that read no longer
        self.assertLess(BOARD_TIMEOUT_S, presses.PRESS_BUDGET_S)

    def test_no_read_after_without_a_comment_posted(self):
        # A user who may only look, a post with nothing to send, a replay of the note that went, and a comment the board refused or
        # did not answer: none makes the read after (it is made only when the board took the comment).
        def calls():
            found = [name for name, _ in self.board.calls if name in ("issue", "add_comment")]
            self.board.calls.clear()
            return found
        self.board_reopens()
        self.assertEqual(self.post("/notify", client=self.sign_in("bob"), ticket="id-124", round=archive.ROUND, note="please look",
                                   tab="p-p1", sub="archive").status, 403)                # signed in, and no presser
        self.assertEqual(calls(), [])
        self.post("/notify", ticket="id-124", round=archive.ROUND, tab="p-p1", sub="archive", inplace=True)      # nothing typed, no draft
        self.assertEqual(calls(), [])
        self.board.problems["add_comment"] = "the board refused it"
        self.assertIn("Nothing was sent", self.send())
        self.assertEqual(calls(), ["issue", "add_comment"])
        del self.board.problems["add_comment"]
        self.assertIn(self.said(self.REOPENED), self.post("/notify", ticket="id-124", round=archive.ROUND, tab="p-p1", sub="archive",
                                                           inplace=True).text)
        self.assertEqual(calls(), ["issue", "add_comment", "issue"])
        self.assertIn("was not sent again", self.send())                                # the same note again: sent once (W-J17)
        self.assertNotIn("add_comment", calls())
