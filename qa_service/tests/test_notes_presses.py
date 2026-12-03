"""Drafts, Notify the team, QA complete, Accept, the New Ticket box and the planning tickets, through the WSGI app
against the fake board. Every value is made up; nothing opens a connection."""
import json
import logging
import re
import sqlite3

import helpers
import test_view_page as tv
from qa.answer import Answer
from qa.fakes.services import FakeServices
from qa.wsgi import App

HOST = tv.HOST
PW = {"alice": "alice password one", "carol": "carol password two", "bob": "bob password three"}
SHA = tv.SHA
L1, L2, L4 = tv.L1, tv.L2, {"id": "label-4", "name": "fdr_question"}
OTHER = {"id": "label-9", "name": "other"}
LEAD = {"id": "label-3", "name": "lead_review"}
SECRET = "zzquokka-the-words-he-typed"
AGENTS = [{"id": "a-ref", "name": "FW_Refactor_Developer"}, {"id": "a-lead", "name": "FW_Paperclip_Lead"},
          {"id": "a-strat", "name": "FW_Strategist"}]


def fresh(n, *labels, **extra):
    data = tv.row(n, labels, labelIds=[one["id"] for one in labels], assigneeAgentId="a-builder", status="blocked")
    data.update(extra)
    return data


def prow(n=20, **extra):
    data = tv.row(n, (L4,), labelIds=["label-4"], projectId="pp", assigneeAgentId="a-strat", status="blocked")
    data.update(extra)
    return data


def agent_comment(body, at):
    return {"body": body, "createdAt": at, "authorType": "agent"}


def user_comment(body, at):
    return {"body": body, "createdAt": at, "authorType": "user"}


class Case(helpers.Workspace):
    pressers = ["alice", "carol"]

    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={name: helpers.hash_for(PW[name]) for name in PW}, pressers=self.pressers)
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.board, self.site = self.fake.board("alpha"), self.fake.appsite("alpha")
        self.board.label_ids["fdr_question"] = "label-4"
        self.board.project_names = {"p1": "App", "pp": "Planning"}
        self.board.agent_rows = list(AGENTS)
        self.site.set("app", SHA)
        self.board.rows_by_label = {"label-1": [tv.row(1, (L1,))], "label-2": [tv.row(2, (L2,))], "label-4": [prow(20)]}
        self.board.issues = {"id-1": fresh(1, L1, OTHER), "id-2": fresh(2, L2, OTHER), "id-20": prow(20)}
        self.board.comments_by_issue = {
            "id-1": [tv.comment("## What to try\ntry one")], "id-2": [tv.comment("## What to try\ntry two")],
            "id-20": [agent_comment("first thought", "2026-12-01T09:00:00Z"), agent_comment("the LAST thing the Strategist said", "2026-12-01T10:00:00Z"),
                      agent_comment("Cut the ticket", "2026-12-01T11:00:00Z")]}
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        self.client = self.sign_in("alice")
        self.board.calls.clear()

    def sign_in(self, name):
        client = helpers.Client(self.app)
        page = client.get("/signin", HOST)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        client.post("/signin", HOST, {"username": name, "password": PW[name], "csrf_token": token})
        return client

    def page(self, client=None, path="/"):
        response = (client or self.client).get(path, HOST)
        self.assertEqual(response.status, 200)
        return response.text

    def token(self, client=None):
        return re.search(r'name="csrf_token" value="([^"]+)"', self.page(client)).group(1)

    def post(self, path, client=None, token=None, inplace=False, suffix="", **fields):
        client = client or self.client
        fields["csrf_token"] = token or self.token(client)
        return client.post(path + suffix, HOST, fields, headers={"X-Qa-Block": "1"} if inplace else None)

    def save(self, ticket="id-1", round_="1", note="a note", **kw):
        return self.post("/note", ticket=ticket, round=round_, note=note, action="save", **kw)

    def writes(self):
        return self.board.writes

    def drafts(self, user="alice"):
        return self.registry_store().drafts_of(user)

    def registry_store(self):
        return self.app.registry._projects["alpha"].store


def section(text, key):
    found = re.search(r'<div class="qa-acts" id="acts-%s".*?\n</div>' % re.escape(key), text, re.S)
    assert found, key
    return found.group(0)


class DraftsTest(Case):
    def test_a_saved_note_is_a_draft_under_the_signed_in_person_and_reaches_nobody(self):
        self.page()
        response = self.save(note="remember the footer")
        self.assertEqual(response.status, 303)
        self.assertEqual([d.body for d in self.drafts()], ["remember the footer"])
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.board.count("add_comment"), 0)

    def test_another_persons_drafts_are_neither_shown_nor_sent(self):
        carol = self.sign_in("carol")
        self.page(carol)
        self.save(note="carol's private draft", client=carol)
        mine = self.page()
        self.assertNotIn("carol's private draft", mine)
        self.assertIn("Notify the team (1)", self.page(carol))
        self.assertNotIn("Notify the team", section(mine, "t-ACM-1"))
        response = self.post("/notify", ticket="id-1", round="1")
        self.assertEqual(self.writes(), [])           # alice has nothing to send; carol's draft stays
        self.assertEqual(len(self.drafts("carol")), 1)

    def test_a_note_can_be_changed_and_deleted_only_by_its_writer(self):
        self.page()
        self.save(note="first")
        draft = self.drafts()[0]
        carol = self.sign_in("carol")
        self.post("/note", client=carol, ticket="id-1", round="1", note="hijack", action="update", note_id=str(draft.id))
        self.post("/note", client=carol, ticket="id-1", round="1", action="delete", note_id=str(draft.id))
        self.assertEqual([d.body for d in self.drafts()], ["first"])
        self.post("/note", ticket="id-1", round="1", note="changed", action="update", note_id=str(draft.id))
        self.assertEqual([d.body for d in self.drafts()], ["changed"])
        self.post("/note", ticket="id-1", round="1", action="delete", note_id=str(draft.id))
        self.assertEqual(self.drafts(), [])

    def test_an_empty_or_over_long_note_and_a_ticket_not_in_the_list_are_not_saved(self):
        self.page()
        self.assertEqual(self.save(note="   ", inplace=True).status, 200)
        self.save(note="x" * 20000)
        self.save(ticket="id-nope")
        self.assertEqual(self.drafts(), [])

    def test_markup_in_a_note_is_escaped_when_shown_and_sent_as_written(self):
        self.page()
        markup = '<script>alert("x")</script> & <b>bold</b>'
        self.save(note=markup)
        shown = section(self.page(), "t-ACM-1")
        self.assertNotIn("<script>alert", shown)
        self.assertIn("&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt; &amp; &lt;b&gt;bold&lt;/b&gt;", shown)
        self.post("/notify", ticket="id-1", round="1")
        self.assertIn("> " + markup, self.writes()[0]["body"])


class NotifyTest(Case):
    def test_notify_posts_one_comment_starting_qa_notes_and_removes_exactly_the_drafts_it_sent(self):
        self.page()
        self.save(note="one")
        self.save(note="two\nlines")
        self.save(ticket="id-2", round_="2", note="for the other ticket")
        self.post("/notify", ticket="id-1", round="1")
        write, = self.writes()
        self.assertEqual((write["call"], write["ticket"]), ("add_comment", "id-1"))
        lines = write["body"].split("\n")
        self.assertEqual(lines[0], "QA notes")
        self.assertIn("> one", write["body"])
        self.assertIn("> two\n> lines", write["body"])
        self.assertNotIn("other ticket", write["body"])
        self.assertEqual([d.body for d in self.drafts()], ["for the other ticket"])

    def test_a_refused_post_keeps_the_drafts_and_says_what_the_board_answered(self):
        self.page()
        self.save(note="keep me")
        self.board.problems["add_comment"] = "posting the comment could not be done: the board answered HTTP 500"
        response = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertIn("HTTP 500", response.text)
        self.assertEqual([d.body for d in self.drafts()], ["keep me"])
        del self.board.problems["add_comment"]
        self.post("/notify", ticket="id-1", round="1")
        self.assertEqual(self.drafts(), [])

    def test_the_button_is_absent_with_no_draft_and_a_forged_post_does_nothing(self):
        text = self.page()
        self.assertNotIn("Notify the team", text)
        response = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertIn("no draft", response.text.lower())
        self.assertEqual(self.writes(), [])

    def test_the_notes_already_sent_on_a_ticket_are_shown_oldest_first(self):
        self.board.comments_by_issue["id-1"] += [
            user_comment("QA notes\n\n> second note\n\nBy: alice", "2026-12-01T12:00:00Z"),
            user_comment("QA notes\n\n> first note\n\nBy: alice", "2026-12-01T11:00:00Z")]
        self.page()
        self.fake.run_behind()
        text = section(self.page(), "t-ACM-1")
        self.assertLess(text.index("first note"), text.index("second note"))


class PressTest(Case):
    def test_qa_complete_is_one_write_with_the_comment_the_labels_the_assignee_and_the_status_together(self):
        self.page()
        self.save(note="the header is off")
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(response.status, 200)
        write, = self.writes()
        self.assertEqual((write["call"], write["ticket"], write["assignee"], write["status"]), ("update_issue", "id-1", "a-ref", "in_progress"))
        self.assertEqual(write["labels"], ["label-9"])                        # fdr_qa_1 cleared, the ticket's other label kept
        self.assertEqual(write["body"].split("\n")[0], "QA complete")
        self.assertIn("> the header is off", write["body"])
        self.assertEqual(self.board.count("add_comment"), 0)                  # no separate comment, so no second wake
        self.assertEqual(self.drafts(), [])

    def test_accept_swaps_the_label_and_goes_to_the_lead_and_the_tick_keeps_the_flag(self):
        self.page()
        self.post("/press", ticket="id-2", kind="accept")
        write, = self.writes()
        self.assertEqual((sorted(write["labels"]), write["assignee"], write["status"]), (["label-3", "label-9"], "a-lead", "in_progress"))
        self.assertEqual(write["body"].split("\n")[0], "Accept")
        self.board.writes.clear()
        self.registry_store().take_back_press(1)
        self.post("/press", ticket="id-2", kind="accept", keep_flag="yes")
        self.assertEqual(self.writes()[0]["body"].split("\n")[0], "Accept, keep the flag")

    def test_every_comment_ends_with_who_pressed_and_the_deployed_commit(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertTrue(self.writes()[0]["body"].rstrip("\n").endswith("By: alice\nDeployed commit: " + SHA))

    def test_with_no_dev_status_the_press_works_and_the_comment_says_the_commit_is_not_known(self):
        self.site.fail("app", "no status yet")
        self.page()
        self.fake.run_behind()
        self.post("/press", ticket="id-1", kind="complete")
        write, = self.writes()
        self.assertTrue(write["body"].rstrip("\n").endswith("By: alice\ndeployed commit not known"))
        self.assertEqual(self.registry_store().press_for("id-1", "1", tv_since(1)).commit, "")

    def test_a_status_that_is_not_current_never_gives_an_old_commit(self):
        self.page()
        self.fake.run_behind()
        self.site.fail("app", "not answering now")
        self.clock.forward(5)
        self.page()
        self.fake.run_behind()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertNotIn(SHA, self.writes()[0]["body"])
        self.assertTrue(self.writes()[0]["body"].rstrip("\n").endswith("deployed commit not known"))

    def test_a_press_is_recorded_with_who_when_the_commit_and_what_the_board_answered(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        found = self.registry_store().press_for("id-1", "1", tv_since(1))
        self.assertEqual((found.username, found.commit, found.kind, found.pressed_at), ("alice", SHA, "complete", self.clock.now))
        self.assertIn("ACM-", found.answer)

    def test_a_second_press_of_the_same_round_is_refused_in_one_sentence_with_no_board_call(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        self.board.calls.clear()
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("already", response.text)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(len(self.writes()), 1)

    def test_after_a_press_the_section_shows_it_was_pressed_and_offers_no_button_until_the_next_read(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        text = section(self.page(), "t-ACM-1")
        self.assertIn("pressed by alice", text)
        self.assertNotIn('value="complete"', text)
        self.assertNotIn('name="note"', text)

    def test_a_refused_update_keeps_the_drafts_and_takes_the_press_back_so_it_can_be_made_again(self):
        self.page()
        self.save(note="still here")
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 500"
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("HTTP 500", response.text)
        self.assertEqual([d.body for d in self.drafts()], ["still here"])
        self.assertIsNone(self.registry_store().press_for("id-1", "1", tv_since(1)))
        del self.board.problems["update_issue"]
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.drafts(), [])

    def test_a_ticket_that_no_longer_carries_the_label_is_refused_and_nothing_is_posted(self):
        self.page()
        self.board.issues["id-1"] = fresh(1, OTHER)
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("any more", response.text)
        self.assertEqual(self.writes(), [])

    def test_a_missing_agent_or_label_refuses_the_press_whole_with_one_sentence_and_nothing_posted(self):
        self.board.agent_rows = [one for one in AGENTS if one["name"] != "FW_Refactor_Developer"]
        self.board.label_ids.pop("lead_review")
        self.page()
        for ticket, kind, missing in (("id-1", "complete", "FW_Refactor_Developer"), ("id-2", "accept", "lead_review")):
            response = self.post("/press", ticket=ticket, kind=kind, inplace=True)
            self.assertIn("behind the framework", response.text)
            self.assertIn(missing, response.text)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.registry_store().press_for("id-1", "1", tv_since(1)), None)

    def test_a_name_missing_from_the_kept_list_is_asked_of_the_board_before_refusing(self):
        self.page()
        store = self.registry_store()
        self.board.agent_rows = list(AGENTS)
        kept = store.load_list()
        snapshot = json.loads(kept.body)
        snapshot["agents"] = {}
        store.save_list(kept.read_at, json.dumps(snapshot))
        self.board.calls.clear()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.board.count("agents"), 1)

    def test_a_press_is_two_board_calls_a_fresh_read_and_the_update(self):
        self.page()
        self.board.calls.clear()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual([name for name, _ in self.board.calls], ["issue", "update_issue"])

    def test_a_ticket_that_comes_back_into_the_round_later_can_be_pressed_again(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        self.board.issues["id-1"] = fresh(1, L1, OTHER, blockedTransitionAt="2026-12-02T10:00:00Z")
        self.board.rows_by_label["label-1"] = [tv.row(1, (L1,), blockedTransitionAt="2026-12-02T10:00:00Z")]
        self.page()
        self.fake.run_behind()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 2)


def tv_since(n):
    from qa import waiting
    return waiting.since_of(tv.row(n))


class NewTicketTest(Case):
    def test_the_box_creates_one_ticket_in_the_planning_project_for_the_strategist(self):
        self.page()
        self.post("/note", ticket="", round="new", note="Make the header sticky\nplease", action="save")
        self.post("/note", ticket="", round="new", note="and the footer", action="save")
        text = self.page()
        self.assertIn("Notify the team (2)", section(text, "new"))
        self.post("/notify", ticket="", round="new")
        write, = self.writes()
        self.assertEqual((write["call"], write["project"], write["assignee"]), ("create_issue", "pp", "a-strat"))
        self.assertEqual(write["title"], "Make the header sticky")
        self.assertEqual(write["body"].split("\n")[0], "New ticket")
        self.assertIn("> and the footer", write["body"])
        self.assertTrue(write["body"].rstrip("\n").endswith("Deployed commit: " + SHA))
        self.assertEqual(self.drafts(), [])

    def test_a_refused_creation_keeps_the_drafts(self):
        self.page()
        self.post("/note", ticket="", round="new", note="keep", action="save")
        self.board.problems["create_issue"] = "creating the ticket could not be done: the board answered HTTP 403"
        response = self.post("/notify", ticket="", round="new", inplace=True)
        self.assertIn("HTTP 403", response.text)
        self.assertEqual(len(self.drafts()), 1)

    def test_a_board_without_the_planning_project_or_the_strategist_refuses_in_one_sentence(self):
        self.board.agent_rows = [one for one in AGENTS if one["name"] != "FW_Strategist"]
        self.page()
        self.post("/note", ticket="", round="new", note="keep", action="save")
        response = self.post("/notify", ticket="", round="new", inplace=True)
        self.assertIn("FW_Strategist", response.text)
        self.assertIn("behind the framework", response.text)
        self.assertEqual(self.writes(), [])
        self.assertEqual(len(self.drafts()), 1)


class PlanningTest(Case):
    def test_a_planning_ticket_shows_only_the_strategists_last_comment_and_one_button(self):
        self.board.comments_by_issue["id-20"][-1] = agent_comment("the LAST thing the Strategist said", "2026-12-01T12:00:00Z")
        self.page()
        self.fake.run_behind()
        text = self.page()
        planning = section(text, "t-ACM-20")
        self.assertIn("the LAST thing the Strategist said", text)
        self.assertNotIn("first thought", text)
        self.assertIn("Planning", text)
        self.assertEqual(planning.count('name="kind"'), 1)
        self.assertIn("Write the ticket</button>", planning)
        self.assertNotIn("Cut the ticket</button>", planning)

    def test_the_button_becomes_cut_the_ticket_once_a_comment_of_the_stakeholder_starts_write_the_ticket(self):
        self.board.comments_by_issue["id-20"].append(user_comment("Write the ticket", "2026-12-01T13:00:00Z"))
        self.page()
        self.fake.run_behind()
        text = self.page()
        planning = section(text, "t-ACM-20")
        self.assertIn("Cut the ticket</button>", planning)
        self.assertNotIn("Write the ticket</button>", planning)
        self.assertIn("Written, ready to cut", text)

    def test_an_agents_comment_with_that_first_line_does_not_count_as_his(self):
        self.board.comments_by_issue["id-20"].append(agent_comment("Write the ticket", "2026-12-01T13:00:00Z"))
        self.page()
        self.fake.run_behind()
        self.assertIn("Write the ticket</button>", section(self.page(), "t-ACM-20"))

    def test_a_press_posts_the_comment_clears_the_question_sets_in_progress_and_names_the_same_holder(self):
        self.page()
        self.save(ticket="id-20", round_="planning", note="yes, that one")
        self.post("/press", ticket="id-20", kind="write")
        write, = self.writes()
        self.assertEqual((write["call"], write["labels"], write["assignee"], write["status"]), ("update_issue", [], "a-strat", "in_progress"))
        self.assertEqual(write["body"].split("\n")[0], "Write the ticket")
        self.assertIn("> yes, that one", write["body"])
        self.assertTrue(write["body"].rstrip("\n").endswith("Deployed commit: " + SHA))

    def test_the_second_press_is_cut_the_ticket(self):
        self.board.comments_by_issue["id-20"].append(user_comment("Write the ticket", "2026-12-01T13:00:00Z"))
        self.page()
        self.fake.run_behind()
        self.post("/press", ticket="id-20", kind="cut")
        self.assertEqual(self.writes()[0]["body"].split("\n")[0], "Cut the ticket")

    def test_a_press_that_does_not_match_the_stage_is_refused(self):
        self.page()
        response = self.post("/press", ticket="id-20", kind="cut", inplace=True)
        self.assertEqual(self.writes(), [])
        self.assertIn("Write the ticket", response.text)

    def test_a_planning_ticket_with_no_assignee_is_refused_and_nothing_is_written(self):
        self.page()
        self.board.issues["id-20"] = prow(20, assigneeAgentId=None)
        response = self.post("/press", ticket="id-20", kind="write", inplace=True)
        self.assertIn("no agent", response.text)
        self.assertEqual(self.writes(), [])

    def test_the_board_s_rule_is_enforced_by_the_fake_too(self):
        answer = self.board.update_issue("id-1", comment="c", label_ids=[], status="in_progress")
        self.assertEqual(answer.status, 422)


class WhoMayPressTest(Case):
    def test_someone_who_is_not_a_presser_sees_the_sections_but_no_note_box_and_no_buttons(self):
        bob = self.sign_in("bob")
        text = self.page(bob)
        self.assertIn("ACM-1", text)
        self.assertIn("try one", text)
        for needle in ('name="note"', "QA complete</button>", "Accept</button>", "Write the ticket</button>", "Notify the team", "Save note"):
            self.assertNotIn(needle, text)

    def test_a_forged_post_from_someone_who_is_not_a_presser_is_refused_and_reaches_no_board(self):
        bob = self.sign_in("bob")
        token = self.token(bob)
        self.board.calls.clear()
        for path, fields in (("/note", {"ticket": "id-1", "round": "1", "note": "x", "action": "save"}),
                             ("/notify", {"ticket": "id-1", "round": "1"}), ("/press", {"ticket": "id-1", "kind": "complete"})):
            response = self.post(path, client=bob, token=token, **fields)
            self.assertEqual(response.status, 403, path)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.drafts("bob"), [])

    def test_a_post_with_no_token_or_from_another_origin_is_refused_for_a_presser_too(self):
        self.page()
        form = {"ticket": "id-1", "kind": "complete"}
        self.assertEqual(self.client.post("/press", HOST, form).status, 403)
        self.assertEqual(self.client.post("/press", HOST, dict(form, csrf_token=self.token()), origin="https://evil.example.test").status, 403)
        self.assertEqual(self.board.count("issue"), 0)

    def test_the_new_routes_are_not_in_the_bearer_token_set(self):
        from qa import wsgi
        self.assertFalse({"/note", "/notify", "/press"} & set(wsgi.API_ROUTES))
        self.assertEqual(self.client.get("/press", HOST).status, 405)


class InPlaceTest(Case):
    def test_the_in_place_answer_is_one_sections_html_and_nothing_else(self):
        self.page()
        response = self.post("/note", ticket="id-1", round="1", note="hello", action="save", inplace=True, suffix="?frame=1")
        self.assertEqual(response.status, 200)
        self.assertTrue(response.text.lstrip().startswith('<div class="qa-acts" id="acts-t-ACM-1"'), response.text[:120])
        for needle in ("<html", "<body", "ACM-2", "Waiting for you"):
            self.assertNotIn(needle, response.text)
        self.assertIn("hello", response.text)
        self.assertIn("Note saved", response.text)
        self.assertIn('name="csrf_token"', response.text)         # so the next press from the swapped section works

    def test_without_script_the_answer_is_a_redirect_to_that_sections_anchor_and_the_result_shows_once(self):
        self.page()
        response = self.post("/note", ticket="id-1", round="1", note="hello", action="save", suffix="?frame=1")
        self.assertEqual(response.status, 303)
        self.assertEqual(response.header("Location"), "/?frame=1#acts-t-ACM-1")
        shown = section(self.page(path="/?frame=1"), "t-ACM-1")
        self.assertIn("Note saved", shown)
        self.assertNotIn("Note saved", section(self.page(path="/?frame=1"), "t-ACM-1"))
        plain = self.post("/note", ticket="id-1", round="1", note="again", action="save")
        self.assertEqual(plain.header("Location"), "/#acts-t-ACM-1")

    def test_the_forms_work_with_no_script_and_name_the_framed_address_when_framed(self):
        text = self.page(path="/?frame=1")
        self.assertIn('action="/note?frame=1"', text)
        self.assertIn('action="/press?frame=1"', text)
        self.assertNotIn("<script", text.replace('<script src="/view.js" defer></script>', ""))

    def test_a_ticket_that_left_the_list_is_said_at_the_top_in_place(self):
        self.page()
        response = self.post("/press", ticket="id-nope", kind="complete", inplace=True)
        self.assertTrue(response.text.lstrip().startswith('<div class="qa-acts" id="acts-top"'))
        self.assertEqual(self.writes(), [])


class LogsTest(Case):
    def test_nothing_typed_in_a_note_appears_in_a_log_line(self):
        with self.assertLogs(level=logging.DEBUG) as logged:
            logging.getLogger("qa").info("start")
            self.page()
            self.save(note=SECRET)
            self.post("/notify", ticket="id-1", round="1")
            self.board.problems["update_issue"] = "refused"
            self.save(note=SECRET)
            self.post("/press", ticket="id-1", kind="complete")
        self.assertNotIn(SECRET, "\n".join(logged.output))

    def test_the_press_record_does_not_hold_the_note_either_except_in_what_the_board_answered(self):
        self.page()
        self.save(note=SECRET)
        self.post("/press", ticket="id-1", kind="complete")
        with sqlite3.connect(self.registry_store().path) as conn:
            kept = conn.execute("select username, kind, commit_sha from presses").fetchall()
        self.assertNotIn(SECRET, repr(kept))


class ScriptTest(Case):
    def test_the_script_posts_the_form_with_the_header_that_asks_for_the_block_and_swaps_one_section_only(self):
        text = self.client.get("/view.js", HOST).text
        for needle in ("X-Qa-Block", "form[data-qa-inplace]", "replaceWith", "application/x-www-form-urlencoded"):
            self.assertIn(needle, text)
        self.assertNotIn("location.href", text)
        self.assertNotIn(".submit()", text)          # a form is never posted a second time behind a press

    def test_only_the_sign_in_form_takes_focus_when_the_view_opens(self):
        text = self.client.get("/view.js", HOST).text
        self.assertIn("form[action^='/signin'] input:not([type=hidden])", text)
        self.assertNotIn('querySelector("input:not([type=hidden])")', text)

    def test_the_signed_in_page_loads_the_script_framed_or_not(self):
        for path in ("/", "/?frame=1"):
            self.assertIn('<script src="/view.js" defer></script>', self.page(path=path))
