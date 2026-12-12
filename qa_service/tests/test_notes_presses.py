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
from qa.fresh import REFUSED_FLOOR_S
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
    # W-J22: a ticket in round 1 or 2 is In Review and the person's (tv.row); any other a builder's, blocked.
    qa = any(one.get("name") in helpers.QA_TAGS for one in labels)
    data = tv.row(n, labels, labelIds=[one["id"] for one in labels], **({} if qa else {"assigneeAgentId": "a-builder", "status": "blocked"}))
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


# The other kind of waiting row (W-H10): a blocked ticket, whose row carries the time it was blocked. The rows above carry none, as a
# ticket in review has none. A stay test runs on both: its twin, made by `on_a_blocked_row`, runs every test on blocked rows.
BLOCKED_AT = "2026-11-30T10:00:00Z"


def on_a_blocked_row(*classes):
    """For each test class, its twin whose board answers blocked rows: {name: class}, for the module's globals()."""
    return {cls.__name__ + "OnABlockedRow": type(cls.__name__ + "OnABlockedRow", (cls,), {"blocked_at": BLOCKED_AT, "__module__": cls.__module__})
            for cls in classes}


class Case(helpers.Workspace):
    pressers = ["alice", "carol"]
    blocked_at = None          # None: the board's rows carry no blockedTransitionAt; a time: every waiting row carries it

    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={name: helpers.hash_for(PW[name]) for name in PW}, pressers=self.pressers)
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.board, self.site = self.fake.board("alpha"), self.fake.appsite("alpha")
        self.board.blocked_at = self.blocked_at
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
        if "drawn" in fields:
            fields["stay"] = fields.pop("drawn")          # what a page drawn earlier carries, as it was (helpers.drawn_stay)
        elif path == "/press" and "ticket" in fields and fields.get("kind") in ROUNDS:
            # What the page's form carries, as the page is now; `stay="1"`: a page drawn when one press of the round had stood.
            fields["stay"] = helpers.drawn_stay(self.registry_store(), fields["ticket"], ROUNDS[fields["kind"]], fields.get("stay"))
        fields["csrf_token"] = token or self.token(client)
        return client.post(path + suffix, HOST, fields, headers={"X-Qa-Block": "1"} if inplace else None)

    def save(self, ticket="id-1", round_="1", note="a note", **kw):
        return self.post("/note", ticket=ticket, round=round_, note=note, do="save", **kw)

    def writes(self):
        return self.board.writes

    def drafts(self, user="alice"):
        return self.registry_store().drafts_of(user)

    def registry_store(self):
        return self.app.registry._projects["alpha"].store

    def stay_of(self, n, label="fdr_qa_1"):
        """Which stay of ticket n under the label the service has seen it in (qa/stays.py): what a press of it is recorded under."""
        return self.registry_store().latest_stay("id-%d" % n, label).began_at


ROUNDS = {"complete": "1", "accept": "2", "accept_keep": "2", "write": "planning", "cut": "planning"}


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
        self.assertIn("Send back to the team (1)", self.page(carol))         # W-J22: Notify the team on a ticket In Review sends it back
        self.assertNotIn("Send back to the team (", section(mine, "t-ACM-1"))
        response = self.post("/notify", ticket="id-1", round="1")
        self.assertEqual(self.writes(), [])           # alice has nothing to send; carol's draft stays
        self.assertEqual(len(self.drafts("carol")), 1)

    def test_a_note_can_be_changed_and_deleted_only_by_its_writer(self):
        self.page()
        self.save(note="first")
        draft = self.drafts()[0]
        carol = self.sign_in("carol")
        self.post("/note", client=carol, ticket="id-1", round="1", note="hijack", do="update", note_id=str(draft.id))
        self.post("/note", client=carol, ticket="id-1", round="1", do="delete", note_id=str(draft.id))
        self.assertEqual([d.body for d in self.drafts()], ["first"])
        self.post("/note", ticket="id-1", round="1", note="changed", do="update", note_id=str(draft.id))
        self.assertEqual([d.body for d in self.drafts()], ["changed"])
        self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(draft.id))
        self.assertEqual(self.drafts(), [])

    def test_an_empty_or_over_long_note_and_a_ticket_not_in_the_list_are_not_saved(self):
        self.page()
        self.assertEqual(self.save(note="   ", inplace=True).status, 200)
        self.save(note="x" * 20000)
        self.assertEqual(self.drafts(), [])
        self.save(ticket="id-nope")          # not in the list: nothing is sent, but what he typed is kept, and shown to him
        self.assertEqual([(d.ticket, d.body) for d in self.drafts()], [("id-nope", "a note")])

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
        self.assertEqual((write["call"], write["ticket"], write["assignee"], write["status"], write["clear_user"]),
                         ("update_issue", "id-1", "a-ref", "in_progress", True))           # W-J22: the person cleared in the same update
        self.assertEqual(write["labels"], ["label-9", "label-11"])            # fdr_qa_1 swapped for dev_refactor, the other label kept
        self.assertEqual(write["body"].split("\n")[0], "QA complete")
        self.assertIn("> the header is off", write["body"])
        self.assertEqual(self.board.count("add_comment"), 0)                  # no separate comment, so no second wake
        self.assertEqual(self.drafts(), [])

    def test_accept_swaps_the_label_and_goes_to_the_lead_and_the_tick_keeps_the_flag(self):
        self.board.applies_updates = False          # the same ticket is pressed twice, to compare what each press sends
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
        self.assertEqual(self.registry_store().live_press("id-1", "1").commit, "")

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
        found = self.registry_store().live_press("id-1", "1")
        self.assertEqual((found.username, found.commit, found.kind, found.pressed_at, found.state), ("alice", SHA, "complete", self.clock.now, "done"))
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
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        del self.board.problems["update_issue"]
        self.clock.forward(REFUSED_FLOOR_S)          # W-J11: inside the floor the same press is answered from the refusal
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
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))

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

    def test_a_hand_over_is_four_board_calls_a_fresh_read_its_tag_confirmed_the_comments_that_were_there_and_the_update(self):
        # The comments are read so that the press's own comment can be told from one already there (W-H4); the tag it adds is confirmed
        # to be the board's still, before the write (W-J22: a kept id of a tag removed since never goes in an update).
        self.page()
        self.board.calls.clear()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual([name for name, _ in self.board.calls], ["issue", "labels", "comments", "update_issue"])

    def test_a_ticket_that_comes_back_into_the_round_later_can_be_pressed_again(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        self.clock.forward(3600)
        self.board.issues["id-1"] = fresh(1, L1, OTHER, blockedTransitionAt="2027-01-16T10:00:00Z")
        self.board.rows_by_label["label-1"] = [tv.row(1, (L1,), blockedTransitionAt="2027-01-16T10:00:00Z")]
        self.page()
        self.fake.run_behind()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 2)


class NewTicketTest(Case):
    def test_the_box_creates_one_ticket_in_the_planning_project_for_the_strategist(self):
        self.page()
        self.post("/note", ticket="", round="new", note="Make the header sticky\nplease", do="save")
        self.post("/note", ticket="", round="new", note="and the footer", do="save")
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
        self.post("/note", ticket="", round="new", note="keep", do="save")
        self.board.problems["create_issue"] = "creating the ticket could not be done: the board answered HTTP 403"
        response = self.post("/notify", ticket="", round="new", inplace=True)
        self.assertIn("HTTP 403", response.text)
        self.assertEqual(len(self.drafts()), 1)

    def test_a_board_without_the_planning_project_or_the_strategist_refuses_in_one_sentence(self):
        self.board.agent_rows = [one for one in AGENTS if one["name"] != "FW_Strategist"]
        self.page()
        self.post("/note", ticket="", round="new", note="keep", do="save")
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
        response = self.post("/note", ticket="id-1", round="1", note="hello", do="save", inplace=True, suffix="?frame=1")
        self.assertEqual(response.status, 200)
        self.assertTrue(response.text.lstrip().startswith('<div class="qa-acts" id="acts-t-ACM-1"'), response.text[:120])
        for needle in ("<html", "<body", "ACM-2", "Waiting for you"):
            self.assertNotIn(needle, response.text)
        self.assertIn("hello", response.text)
        self.assertIn("Note saved", response.text)
        self.assertIn('name="csrf_token"', response.text)         # so the next press from the swapped section works

    def test_without_script_the_answer_is_a_redirect_to_that_sections_anchor_and_the_result_shows_once(self):
        self.page()
        response = self.post("/note", ticket="id-1", round="1", note="hello", do="save", suffix="?frame=1")
        self.assertEqual(response.status, 303)
        self.assertEqual(response.header("Location"), "/?frame=1&tab=p-p1#acts-t-ACM-1")      # the redirect now names the tab the section is in
        shown = section(self.page(path="/?frame=1"), "t-ACM-1")
        self.assertIn("Note saved", shown)
        self.assertNotIn("Note saved", section(self.page(path="/?frame=1"), "t-ACM-1"))
        plain = self.post("/note", ticket="id-1", round="1", note="again", do="save")
        self.assertEqual(plain.header("Location"), "/?tab=p-p1#acts-t-ACM-1")

    def test_the_forms_work_with_no_script_and_name_the_framed_address_when_framed(self):
        text = self.page(path="/?frame=1")
        self.assertIn('action="/note?frame=1"', text)
        self.assertIn('formaction="/press?frame=1"', text)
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
    def test_only_the_sign_in_form_takes_focus_when_the_view_opens(self):
        text = self.client.get("/view.js", HOST).text
        self.assertIn("form[action^='/signin'] input:not([type=hidden])", text)
        self.assertNotIn('querySelector("input:not([type=hidden])")', text)

    def test_the_signed_in_page_loads_the_script_framed_or_not(self):
        for path in ("/", "/?frame=1"):
            self.assertIn('<script src="/view.js" defer></script>', self.page(path=path))

    def test_no_form_has_a_control_named_after_a_property_of_the_form_that_the_script_reads(self):
        # An input named `action` is what the form's own `action` property then is: the script reads the attribute, and
        # the markup keeps those names off its controls too.
        self.page()
        self.save()
        text = self.page()
        names = set(re.findall(r'<(?:input|button|textarea|select)\b[^>]*\bname="([^"]+)"', text))
        self.assertFalse(names & {"action", "method", "id", "name", "target", "submit", "elements", "length"}, names)

    def test_a_press_button_names_the_kind_and_its_form_names_where_it_goes(self):
        text = section(self.page(), "t-ACM-1")
        self.assertIn('name="kind" value="complete"', text)
        self.assertIn('formaction="/press"', text)


class TypedNoteTest(Case):
    def test_a_press_sends_what_is_typed_in_the_note_box_as_well_as_the_saved_drafts(self):
        self.page()
        self.save(note="saved one")
        self.post("/press", ticket="id-1", kind="complete", note="typed, never saved")
        write, = self.writes()
        self.assertIn("> saved one", write["body"])
        self.assertIn("> typed, never saved", write["body"])
        self.assertEqual(self.drafts(), [])

    def test_a_press_that_is_refused_keeps_what_was_typed_as_a_draft(self):
        self.page()
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 500"
        self.post("/press", ticket="id-1", kind="complete", note="typed, never saved")
        self.assertEqual([d.body for d in self.drafts()], ["typed, never saved"])

    def test_notify_sends_what_is_typed_too(self):
        self.page()
        self.save(note="saved one")
        self.post("/notify", ticket="id-1", round="1", note="typed too")
        self.assertIn("> typed too", self.writes()[0]["body"])
        self.assertEqual(self.drafts(), [])

    def test_a_note_too_long_to_save_is_refused_and_nothing_is_sent(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete", note="x" * 20000)
        self.assertEqual(self.writes(), [])


class StayTest(Case):
    def test_a_press_from_a_page_drawn_before_an_earlier_press_is_refused_with_no_write(self):
        self.page()
        old = str(self.registry_store().stay_count("id-1", "1"))
        self.post("/press", ticket="id-1", kind="complete", stay=old)
        self.board.writes.clear()
        self.clock.forward(3600)
        self.board.issues["id-1"] = fresh(1, L1, OTHER, blockedTransitionAt="2027-01-16T10:00:00Z")
        self.board.rows_by_label["label-1"] = [tv.row(1, (L1,), blockedTransitionAt="2027-01-16T10:00:00Z")]
        self.page()
        self.fake.run_behind()
        self.page()
        response = self.post("/press", ticket="id-1", kind="complete", stay=old, inplace=True)
        self.assertIn("out of date", response.text)
        self.assertEqual(self.writes(), [])
        self.post("/press", ticket="id-1", kind="complete")                   # the current page's stay works
        self.assertEqual(len(self.writes()), 1)

    def test_only_the_page_s_own_stay_presses_and_any_other_value_is_refused_in_words_with_no_write(self):
        text = section(self.page(), "t-ACM-1")
        own = re.search(r'name="stay" value="([^"]*)"', text).group(1)
        token = self.token()
        # Forged, mistyped and odd values: digits int() refuses or reads as another number, values too long to parse, a missing field.
        for odd in (None, "", "-1", "abc", "0", "00", "0.0", "1e0", "nan", "inf", " 0", "\u00b2", "\u0660", "\uff10", "\u2460", "9" * 5000,
                    "0\x00", own + "0", " " + own, "0:", "0:nan", "\u0660" + own[1:]):
            fields = {"ticket": "id-1", "kind": "complete", "csrf_token": token}
            fields.update({"stay": odd} if odd is not None else {})
            response = self.client.post("/press", HOST, fields, headers={"X-Qa-Block": "1"})
            self.assertEqual(response.status, 200, ascii(odd))
            self.assertIn("out of date", response.text, ascii(odd))
        self.assertEqual(self.writes(), [])
        self.assertIsNone(self.registry_store().latest_press("id-1", "1"))
        self.assertIn("posted on", self.post("/press", ticket="id-1", kind="complete", drawn=own, inplace=True).text)
        self.assertEqual(len(self.writes()), 1)

    def test_a_ticket_the_kept_list_shows_with_no_stay_is_refused_as_out_of_date(self):
        self.page()
        store = self.registry_store()
        body = json.loads(store.load_list().body)
        body["tickets"][0]["stay_began"] = None
        store.save_list(self.clock.now, json.dumps(body))
        for drawn in ("0", "0:None", helpers.drawn_stay(store, "id-1", "1")):
            self.assertIn("out of date", self.post("/press", ticket="id-1", kind="complete", drawn=drawn, inplace=True).text)
        self.assertEqual(self.writes(), [])


class SentNotesTest(Case):
    def test_a_sent_note_is_shown_as_he_wrote_it_and_escaped(self):
        self.board.comments_by_issue["id-1"] += [user_comment("QA notes\n\n> <b>first</b> note\n>\n> more\n\nBy: alice", "2026-12-01T11:00:00Z")]
        self.page()
        self.fake.run_behind()
        text = section(self.page(), "t-ACM-1")
        self.assertIn("&lt;b&gt;first&lt;/b&gt; note", text)
        self.assertNotIn("&gt; &lt;b&gt;", text)

    def test_after_notify_the_note_just_sent_is_in_the_section_at_once_and_only_once_after_the_next_read(self):
        self.page()
        self.save(note="sent just now")
        response = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertEqual(response.text.count("sent just now"), 1)
        self.assertIn("Sent", response.text)
        self.assertEqual(section(self.page(), "t-ACM-1").count("sent just now"), 1)
        self.clock.forward(30)
        self.board.comments_by_issue["id-1"].append(user_comment("QA notes\n\n> sent just now\n\nBy: alice", "2027-01-15T08:00:10Z"))
        self.page()
        self.fake.run_behind()
        self.assertEqual(section(self.page(), "t-ACM-1").count("sent just now"), 1)


class OnlyOnceTest(Case):
    """Two requests at once send once."""

    def race(self, first, second, call):
        import threading
        entered, proceed = threading.Event(), threading.Event()
        started = []

        def hold(name):
            if name == call and not started:
                started.append(True)
                entered.set()
                proceed.wait(5)
        self.board.on_write = hold
        a = threading.Thread(target=first)
        a.start()
        self.assertTrue(entered.wait(5))
        b = threading.Thread(target=second)
        b.start()
        b.join(0.3)             # the second may be waiting for the first: that is the point
        proceed.set()
        a.join(5)
        b.join(5)

    def test_two_notifies_at_once_post_one_comment(self):
        carol = self.sign_in("carol")
        self.page()
        self.save(note="once")
        token = self.token()
        self.race(lambda: self.post("/notify", token=token, ticket="id-1", round="1"),
                  lambda: self.post("/notify", token=token, ticket="id-1", round="1"), "add_comment")
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.drafts(), [])

    def test_two_new_tickets_at_once_create_one_ticket(self):
        self.page()
        self.post("/note", ticket="", round="new", note="once", do="save")
        token = self.token()
        self.race(lambda: self.post("/notify", token=token, ticket="", round="new"),
                  lambda: self.post("/notify", token=token, ticket="", round="new"), "create_issue")
        self.assertEqual(len(self.writes()), 1)

    def test_two_presses_at_once_write_once_and_record_once_even_when_the_time_the_ticket_began_waiting_moves_between_reads(self):
        self.page()
        reads = []
        real = self.board.issue

        def moving(issue_id):
            reads.append(1)
            answer = real(issue_id)
            row = dict(answer.value, blockedTransitionAt="2026-12-0%dT10:00:00Z" % (1 + len(reads)))
            return Answer(value=row)
        self.board.issue = moving
        carol = self.sign_in("carol")
        token_a, token_c = self.token(), self.token(carol)
        self.race(lambda: self.post("/press", token=token_a, ticket="id-1", kind="complete", stay="0"),
                  lambda: self.post("/press", client=carol, token=token_c, ticket="id-1", kind="complete", stay="0"), "update_issue")
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(len([p for p in self.registry_store().all_presses() if p.ticket == "id-1"]), 1)


class LostAnswerTest(Case):
    """A write that got no answer is not known: it is neither refused nor done."""

    def press_with_lost_answer(self, landed):
        self.page()
        self.save(note="carried")
        if landed:
            self.board.answer_lost["update_issue"] = "comment and label"     # the board did it, comment first, and the answer was lost
        else:
            self.board.write_lost.add("update_issue")                       # nothing of it reached the board
        return self.post("/press", ticket="id-1", kind="complete", inplace=True)

    def test_when_the_press_landed_the_record_stays_and_the_drafts_go(self):
        response = self.press_with_lost_answer(landed=True)
        self.assertIn("recorded", response.text)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")
        self.assertEqual(self.drafts(), [])
        again = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("already", again.text)
        self.assertEqual(self.board.count("update_issue"), 1)

    def test_when_the_re_read_still_shows_the_label_the_press_is_held_for_a_short_while_and_then_it_can_be_pressed_again(self):
        response = self.press_with_lost_answer(landed=False)
        self.assertIn("has not landed yet", response.text)
        self.assertIn("Do not press again", response.text)               # the held section under the sentence
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "unconfirmed")
        self.assertEqual([d.body for d in self.drafts()], ["carried"])
        self.assertNotIn('name="kind"', section(self.page(), "t-ACM-1"))            # held: no button yet
        self.board.write_lost.clear()
        again = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("Nothing was sent", again.text)                               # still held, and nothing is sent
        self.assertEqual(self.board.count("update_issue"), 1)
        self.clock.forward(31)                                                      # the old 30 seconds are not enough any more
        self.assertNotIn('name="kind"', section(self.page(), "t-ACM-1"))
        self.clock.forward(100)                                                     # two minutes after the service stopped waiting
        self.page()
        self.fake.run_behind()                                                      # the read behind the page gives the button back
        self.assertIn('name="kind" value="complete"', section(self.page(), "t-ACM-1"))
        self.post("/press", ticket="id-1", kind="complete")                           # the label is still there: it did not land, so it is pressed
        self.assertEqual(self.board.count("update_issue"), 2)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")

    def test_when_the_ticket_cannot_be_read_again_the_record_is_kept_unconfirmed_and_it_says_so_with_a_link(self):
        self.page()
        self.save(note="carried")
        self.board.write_lost.add("update_issue")               # nothing reached the board, and the re-read fails
        real = self.board.issue
        calls = []

        def issue(issue_id):
            calls.append(1)
            return real(issue_id) if len(calls) == 1 else Answer(problem="reading the ticket could not be done: the board did not answer")
        self.board.issue = issue
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn("not known whether", response.text)
        self.assertIn("https://board.example.test/ACM/issues/ACM-1", response.text)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "unconfirmed")
        self.assertEqual([d.body for d in self.drafts()], ["carried"])
        self.assertIn("You can look at", response.text)
        self.assertNotIn("Nothing was sent", response.text)

    def test_the_page_offers_the_press_again_on_an_unconfirmed_ticket_and_pressing_from_it_settles_first(self):
        self.page()
        self.save(note="carried")
        self.board.write_lost.add("update_issue")               # nothing reached the board, and the re-read fails
        real, reads = self.board.issue, []

        def issue(issue_id):
            reads.append(1)
            return real(issue_id) if len(reads) == 1 else Answer(problem="reading the ticket could not be done: the board did not answer")
        self.board.issue = issue
        self.post("/press", ticket="id-1", kind="complete")
        self.board.issue, self.board.write_lost = real, set()
        text = section(self.page(), "t-ACM-1")
        self.assertIn("not known whether", text)
        self.assertIn("https://board.example.test/ACM/issues/ACM-1", text)
        self.assertNotIn('name="kind"', text)                                        # held first
        self.clock.forward(125)
        self.page()
        self.fake.run_behind()
        text = section(self.page(), "t-ACM-1")
        self.assertIn('name="kind" value="complete"', text)
        self.post("/press", ticket="id-1", kind="complete")                           # the page's own form
        self.assertEqual(self.board.count("update_issue"), 2)
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")

    def test_the_next_successful_read_settles_an_unconfirmed_press_when_it_landed(self):
        self.page()
        self.save(note="carried")
        store = self.registry_store()
        drafts = [d.id for d in self.drafts()]
        # A row with no closing lines (made before they were kept): its comment cannot be looked for, so the label gone settles it, and its
        # notes are kept as may have been sent, never said sent and never lost (W-H15).
        press = store.record_press(ticket="id-1", round="1", since=self.stay_of(1), kind="complete", username="alice", now=1.0, commit="", draft_ids=drafts)
        store.mark_unconfirmed(press)
        self.board.issues["id-1"] = fresh(1, OTHER)
        response = self.post("/press", ticket="id-1", kind="complete", stay="1", inplace=True)
        self.assertIn("already", response.text)
        self.assertEqual(store.live_press("id-1", "1").state, "done")
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("carried", True)])
        self.assertEqual(self.writes(), [])

    def test_the_next_successful_read_settles_an_unconfirmed_press_when_it_did_not_land(self):
        self.page()
        store = self.registry_store()
        press = store.record_press(ticket="id-1", round="1", since=self.stay_of(1), kind="complete", username="alice", now=1.0, commit="", draft_ids=[])
        store.mark_unconfirmed(press)
        self.clock.forward(125)
        self.post("/press", ticket="id-1", kind="complete", stay="1")           # the label is still there: the old record is taken back
        self.assertEqual(len(self.writes()), 1)

    def test_a_notify_whose_answer_was_lost_holds_the_drafts_and_never_resends_by_itself(self):
        self.page()
        self.save(note="maybe sent")
        self.board.answer_lost["add_comment"] = "comment"
        response = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertIn("may have been sent", response.text)
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("maybe sent", True)])
        self.board.answer_lost.clear()
        again = self.post("/notify", ticket="id-1", round="1", inplace=True)
        self.assertEqual(len(self.writes()), 1)                 # a plain Notify does not resend held notes
        self.assertIn("no draft", again.text.lower())

    def test_he_can_choose_to_send_again_or_to_discard_what_may_have_been_sent(self):
        self.page()
        self.save(note="maybe sent")
        self.board.write_lost.add("add_comment")
        self.post("/notify", ticket="id-1", round="1")
        self.assertEqual(self.writes(), [])
        text = section(self.page(), "t-ACM-1")
        self.assertIn("may already have been sent", text)
        self.assertIn("Send again", text)
        self.assertIn("Discard", text)
        self.board.write_lost.clear()
        self.post("/notify", ticket="id-1", round="1", resend="yes")
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.drafts(), [])
        self.save(note="two")
        self.board.answer_lost["add_comment"] = "comment"
        self.post("/notify", ticket="id-1", round="1")
        self.post("/note", ticket="id-1", round="1", do="discard_held")
        self.assertEqual(self.drafts(), [])

    def test_a_new_ticket_whose_answer_was_lost_is_held_the_same_way(self):
        self.page()
        self.post("/note", ticket="", round="new", note="maybe", do="save")
        self.board.answer_lost["create_issue"] = "ticket"
        response = self.post("/notify", ticket="", round="new", inplace=True)
        self.assertIn("may have been sent", response.text)
        self.assertEqual([d.held for d in self.drafts()], [True])
        self.assertEqual(len(self.writes()), 1)


class OurFailureTest(Case):
    def test_an_exception_on_our_side_between_the_record_and_the_answer_leaves_no_record_and_keeps_the_drafts(self):
        self.page()
        self.save(note="kept")
        self.board.raises["update_issue"] = RuntimeError("boom")
        response = self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(response.status, 500)
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.assertEqual([d.body for d in self.drafts()], ["kept"])
        del self.board.raises["update_issue"]
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 1)

    def test_an_exception_while_notifying_releases_the_drafts(self):
        self.page()
        self.save(note="kept")
        self.board.raises["add_comment"] = RuntimeError("boom")
        self.assertEqual(self.post("/notify", ticket="id-1", round="1").status, 500)
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("kept", False)])
        del self.board.raises["add_comment"]
        self.post("/notify", ticket="id-1", round="1")
        self.assertEqual(len(self.writes()), 1)


class SettledByTheRefreshTest(Case):
    def unconfirmed(self, state="unconfirmed", pressed_at=None, ticket="id-1", round_="1", drafts=()):
        store = self.registry_store()
        press = store.record_press(ticket=ticket, round=round_, since=self.stay_of(1), kind="complete", username="alice",
                                   now=self.clock.now - 100 if pressed_at is None else pressed_at, commit="", draft_ids=list(drafts))
        if state == "unconfirmed":
            store.mark_unconfirmed(press)
        return press

    def refresh(self):
        self.clock.forward(60)
        self.page()
        self.fake.run_behind()

    def test_a_press_that_landed_is_settled_by_the_next_read_and_its_drafts_go(self):
        self.page()
        self.save(note="carried")
        press = self.unconfirmed(drafts=[d.id for d in self.drafts()])
        self.board.rows_by_label["label-1"] = []                 # the ticket no longer carries fdr_qa_1
        self.board.issues["id-1"] = fresh(1, OTHER)              # and the page's own read of the ticket says the same
        self.refresh()
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")
        # A row with no closing lines: its comment cannot be looked for, so its notes are kept as may have been sent (W-H15).
        self.assertEqual([(d.body, d.held) for d in self.drafts()], [("carried", True)])
        self.assertEqual(self.writes(), [])

    def test_a_press_that_did_not_land_is_taken_back_by_the_next_read_and_the_drafts_stay(self):
        self.page()
        self.save(note="carried")
        self.unconfirmed(drafts=[d.id for d in self.drafts()])
        self.refresh()                                           # the ticket still carries the label, and the hold has passed
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.assertEqual([d.body for d in self.drafts()], ["carried"])

    def test_inside_the_hold_a_press_that_still_shows_the_label_is_left_alone(self):
        self.page()
        self.unconfirmed(pressed_at=self.clock.now + 50)          # recorded about when the read will be made
        self.refresh()
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "unconfirmed")

    def test_a_press_left_in_flight_by_a_killed_process_is_settled_the_same_way(self):
        self.page()
        self.unconfirmed(state="inflight", pressed_at=self.clock.now - 1000)
        self.board.rows_by_label["label-1"] = []
        self.board.issues["id-1"] = fresh(1, OTHER)
        self.refresh()
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "done")

    def test_a_press_in_flight_right_now_is_not_touched(self):
        self.page()
        self.unconfirmed(state="inflight", pressed_at=self.clock.now + 55)
        self.refresh()
        self.assertEqual(self.registry_store().live_press("id-1", "1").state, "inflight")


class ClaimsAfterAFailureTest(Case):
    def test_a_claim_left_by_a_killed_process_is_shown_as_held_with_the_two_choices_after_a_restart(self):
        self.page()
        self.save(note="in flight when it died")
        self.registry_store().claim_drafts("alice", "id-1", "1", "token-of-a-dead-process")
        self.assertEqual(self.drafts(), [])                       # hidden while the request that claimed it lives
        self.app = App(self.load_registry(), self.clock, self.fake.services)        # the service starts again
        self.client = self.sign_in("alice")
        text = section(self.page(), "t-ACM-1")
        self.assertIn("in flight when it died", text)
        self.assertIn("may already have been sent", text)
        self.assertIn("Send again", text)
        self.assertIn("Discard", text)
        self.assertEqual([d.held for d in self.drafts()], [True])
        self.assertEqual(self.writes(), [])

    def test_an_exception_while_the_drafts_are_claimed_does_not_hide_them(self):
        from qa.store import Store
        self.page()
        self.save(note="kept")
        real, real_notes = Store.claim_drafts, Store.claim_notes          # a press's claim; Notify's (W-J17)

        def claim_then_fail(store, *args, **kwargs):
            real(store, *args, **kwargs)
            raise RuntimeError("boom")

        def claim_notes_then_fail(store, *args, **kwargs):
            real_notes(store, *args, **kwargs)
            raise RuntimeError("boom")
        Store.claim_drafts, Store.claim_notes = claim_then_fail, claim_notes_then_fail
        try:
            self.assertEqual(self.post("/notify", ticket="id-1", round="1").status, 500)
            self.assertEqual(self.post("/press", ticket="id-1", kind="complete").status, 500)
        finally:
            Store.claim_drafts, Store.claim_notes = real, real_notes
        self.assertEqual([d.body for d in self.drafts()], ["kept"])
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))


class ReturnedToTheRoundTest(Case):
    """A done press is superseded only when the ticket is in a later stay (qa/stays.py): seen without the label and with it again, or
    blocked anew by the board. Nothing is inferred from `updatedAt` or from a comment."""

    def pressed(self):
        self.page()
        self.post("/press", ticket="id-1", kind="complete")
        self.board.writes.clear()
        self.clock.forward(3600)

    def back(self, **extra):
        self.board.issues["id-1"] = fresh(1, L1, OTHER, **extra)
        self.board.rows_by_label["label-1"] = [tv.row(1, (L1,), **extra)]
        self.page()
        self.fake.run_behind()

    def test_a_ticket_seen_without_the_label_and_then_with_it_again_can_be_pressed(self):
        self.pressed()
        self.page()
        self.fake.run_behind()                         # the read sees it without fdr_qa_1
        self.clock.forward(3600)
        self.back()
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 1)

    def test_a_ticket_blocked_again_after_the_press_can_be_pressed(self):
        self.pressed()
        self.back(blockedTransitionAt="2027-01-15T09:00:00Z")     # no read saw it without the label: the board's blocked time says it
        self.post("/press", ticket="id-1", kind="complete")
        self.assertEqual(len(self.writes()), 1)


class TypedTwiceTest(Case):
    def test_text_typed_that_is_already_saved_is_not_saved_again_or_sent_twice(self):
        self.page()
        self.save(note="same words")
        self.post("/press", ticket="id-1", kind="complete", note="  same words ")
        self.assertEqual(self.writes()[0]["body"].count("same words"), 1)


class PostedNotesTest(Case):
    def test_a_posted_note_stays_until_the_boards_comments_show_it_and_never_shows_twice(self):
        self.page()
        self.save(note="remember me")
        self.post("/notify", ticket="id-1", round="1")
        for _ in range(2):
            self.clock.forward(600)
            self.page()
            self.fake.run_behind()
            self.assertEqual(section(self.page(), "t-ACM-1").count("remember me"), 1)      # a later read that lacks it does not hide it
        self.board.comments_by_issue["id-1"].append(user_comment("QA notes\n\n> remember me\n\nBy: alice", "2027-01-15T08:00:05Z"))
        self.clock.forward(600)
        self.page()
        self.fake.run_behind()
        self.assertEqual(section(self.page(), "t-ACM-1").count("remember me"), 1)


class TheLockIsBoundedTest(Case):
    def test_a_press_that_cannot_get_the_ticket_in_a_few_seconds_says_so_and_sends_nothing(self):
        from qa.handlers import section as handler_section
        self.page()
        project = self.app.registry._projects["alpha"]
        import types
        request = types.SimpleNamespace(project=project)
        lock = handler_section.ticket_lock(request, "id-1")
        lock.acquire()
        handler_section.LOCK_WAIT_S = 0.05
        try:
            response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        finally:
            handler_section.LOCK_WAIT_S = 5
            lock.release()
        self.assertIn("in progress", response.text)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.board.count("issue"), 0)


# Every stay test again on blocked rows (W-H10).
globals().update(on_a_blocked_row(PressTest, PlanningTest, StayTest, OnlyOnceTest, LostAnswerTest, SettledByTheRefreshTest,
                                  ReturnedToTheRoundTest))
