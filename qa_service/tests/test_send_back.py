"""W-J22 refactor pass: Send back to the team and the hand-over presses through the WSGI app against the fake board. What a press writes
(assignee, status, tags) is decided by the ticket's own fresh read and the board's data, never by the request. Every value is made up;
nothing opens a connection."""
import re
import unittest

import helpers  # noqa: F401
import test_view_page as tv
from test_notes_presses import AGENTS, OTHER, fresh, section
from test_pressed_page import PressedCase

DEV = {"id": "a-dev", "name": "FW_Parallel_Developer"}
TRY = "## What to try\n"


def by_agent(body, at, agent="a-dev", **extra):
    return dict({"id": "c-%s" % at, "body": body, "createdAt": at, "authorAgentId": agent, "authorType": "agent"}, **extra)


def by_person(body, at):
    return {"id": "c-%s" % at, "body": body, "createdAt": at, "authorUserId": "u-other", "authorType": "user"}


class BackCase(PressedCase):
    def setUp(self):
        super().setUp()
        self.board.agent_rows = list(AGENTS) + [DEV]
        self.board.comments_by_issue["id-1"] = [by_agent(TRY + "try one", "2026-12-01T09:00:00Z")]
        self.board.comments_by_issue["id-2"] = [by_agent(TRY + "try two", "2026-12-01T09:00:00Z")]
        self.board_before_the_first_read()
        self.refresh()
        self.board.calls.clear()

    def board_before_the_first_read(self):
        pass

    def back(self, ticket="id-1", kind="back_1", round_="1", note="it breaks on save", **fields):
        self.page()
        stay = helpers.drawn_stay(self.registry_store(), ticket, round_)
        return self.post("/press", ticket=ticket, kind=kind, drawn=stay, inplace=True, **({"note": note} if note else {}), **fields)

    def updates(self):
        return [one for one in self.writes() if one["call"] == "update_issue"]


class SendBackTest(BackCase):
    def test_round_1_is_one_update_to_the_agent_that_wrote_what_to_try_with_the_note(self):
        answer = self.back()
        self.assertEqual([one["call"] for one in self.writes()], ["update_issue"])
        sent = self.writes()[0]
        self.assertEqual((sent["ticket"], sent["assignee"], sent["status"], sent["clear_user"]), ("id-1", "a-dev", "in_progress", True))
        self.assertEqual(sorted(sent["labels"]), ["label-10", "label-9"])          # fdr_qa_1 off, dev_build on, the other tag kept
        self.assertTrue(sent["body"].startswith("Back to the team\n"))
        self.assertIn("> it breaks on save", sent["body"])
        self.assertIn("handed to FW_Parallel_Developer", answer.text)
        self.assertEqual(self.drafts(), [])

    def test_round_2_is_one_update_to_the_refactor_developer(self):
        self.back("id-2", "back_2", "2")
        sent = self.updates()
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual((sent[0]["assignee"], sent[0]["status"], sent[0]["clear_user"]), ("a-ref", "in_progress", True))
        self.assertEqual(sorted(sent[0]["labels"]), ["label-11", "label-9"])

    def test_nothing_the_request_names_chooses_the_agent_the_status_or_the_tags(self):
        self.back(assignee="a-lead", agent="a-lead", assigneeAgentId="a-lead", maker="a-lead", status="todo", labels="label-3",
                  label_ids="label-3", clear_user="")
        sent = self.writes()[0]
        self.assertEqual((sent["assignee"], sent["status"], sent["clear_user"]), ("a-dev", "in_progress", True))
        self.assertEqual(sorted(sent["labels"]), ["label-10", "label-9"])

    def test_pressed_twice_it_is_sent_once(self):
        self.page()
        stay = helpers.drawn_stay(self.registry_store(), "id-1", "1")
        token = self.token()
        for _ in range(2):
            self.post("/press", token=token, ticket="id-1", kind="back_1", drawn=stay, note="it breaks on save", inplace=True)
        self.assertEqual(len(self.updates()), 1)
        again = self.post("/press", token=token, ticket="id-1", kind="complete", drawn=stay, inplace=True)       # the round is pressed
        self.assertIn("already been pressed", again.text)
        self.assertEqual(len(self.writes()), 1)

    def test_with_no_note_nothing_is_sent_and_the_board_is_not_asked(self):
        answer = self.back(note="")
        self.assertIn("with your note saying why", answer.text)
        self.assertEqual(self.board.calls, [])


class WhoMadeTheRoundTest(BackCase):
    """The agent a Send back names is the author of the latest comment that an agent wrote under the heading, as the board says it."""

    def sent_to(self):
        self.back()
        return [one["assignee"] for one in self.updates()]

    def test_a_persons_comment_under_the_heading_does_not_take_the_agents_place(self):
        self.board.comments_by_issue["id-1"].append(by_person(TRY + "send it to me", "2026-12-02T09:00:00Z"))
        self.assertEqual(self.sent_to(), ["a-dev"])

    def test_a_comment_with_no_author_said_does_not_take_the_agents_place(self):
        self.board.comments_by_issue["id-1"].append({"id": "c-x", "body": TRY + "anyone", "createdAt": "2026-12-02T09:00:00Z"})
        self.assertEqual(self.sent_to(), ["a-dev"])

    def test_the_heading_quoted_or_below_the_first_line_of_another_agents_comment_is_not_its_heading(self):
        self.board.comments_by_issue["id-1"] += [
            by_agent("> " + TRY + "as the builder wrote", "2026-12-02T09:00:00Z", "a-lead"),
            by_agent("Review\n\n" + TRY + "look again", "2026-12-02T10:00:00Z", "a-strat"),
            by_agent("## What to try next\nmore", "2026-12-02T11:00:00Z", "a-lead"),
            by_agent(TRY + "deleted since", "2026-12-02T12:00:00Z", "a-lead", deletedAt="2026-12-02T12:30:00Z")]
        self.assertEqual(self.sent_to(), ["a-dev"])

    def test_the_latest_of_two_agents_is_the_one(self):
        self.board.comments_by_issue["id-1"].append(by_agent(TRY + "the second build", "2026-12-02T09:00:00Z", "a-ref"))
        self.assertEqual(self.sent_to(), ["a-ref"])

    def test_an_author_the_board_does_not_list_as_an_agent_is_refused_and_the_note_kept(self):
        self.board.comments_by_issue["id-1"] = [by_agent(TRY + "try one", "2026-12-01T09:00:00Z", "a-of-another-company")]
        answer = self.back()
        self.assertEqual(self.writes(), [])
        self.assertIn("the agent to send ACM-1 back to cannot be found", answer.text)
        self.assertNotIn("a-of-another-company", answer.text)
        self.assertEqual([one.body for one in self.drafts()], ["it breaks on save"])
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))

    def test_comments_that_cannot_be_read_send_nothing(self):
        self.board.problems["comments"] = "reading the comments could not be done: the board answered HTTP 500"
        answer = self.back()
        self.assertEqual(self.writes(), [])
        self.assertIn("cannot be found (its comments could not be read", answer.text)
        self.assertEqual([one.body for one in self.drafts()], ["it breaks on save"])


class FreshReadDecidesTest(BackCase):
    """A stale page, a forged kind, a ticket that changed since the page was drawn: the press's own read of the ticket decides."""

    def refused(self, kind="back_1", ticket="id-1", round_="1", **fields):
        answer = self.back(ticket, kind, round_, **fields)
        self.assertEqual(self.writes(), [], answer.text)
        return answer.text

    def test_a_ticket_no_longer_in_review_is_not_handed_on(self):
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], status="in_progress")
        for kind in ("back_1", "complete"):
            self.assertIn("is not In Review any more", self.refused(kind))

    def test_a_ticket_no_person_holds_is_not_handed_on(self):
        self.board.issues["id-1"] = dict(self.board.issues["id-1"], assigneeUserId=None, assigneeAgentId="a-lead")
        for kind in ("back_1", "complete"):
            self.assertIn("is not assigned to a person", self.refused(kind))

    def test_a_ticket_whose_tag_went_is_not_handed_on(self):
        self.board.issues["id-1"] = fresh(1, OTHER, status="in_review", assigneeUserId=helpers.PERSON, assigneeAgentId=None)
        for kind in ("back_1", "complete"):
            self.assertIn("does not carry fdr_qa_1 any more", self.refused(kind))

    def test_a_press_of_the_other_round_is_not_this_tickets(self):
        self.refused("back_2", "id-1", "2")                 # a round 1 ticket, a round 2 press
        self.refused("accept", "id-1", "2")
        self.refused("back_1", "id-2", "1")                 # a round 2 ticket, a round 1 press
        self.assertEqual(self.board.count("issue"), 0)

    def test_a_ticket_now_in_round_2_refuses_a_round_1_press_from_a_page_drawn_before(self):
        self.page()
        stay = helpers.drawn_stay(self.registry_store(), "id-1", "1")
        self.board.issues["id-1"] = fresh(1, tv.L1, tv.L2, OTHER)
        answer = self.post("/press", ticket="id-1", kind="back_1", drawn=stay, note="late", inplace=True)
        self.assertEqual(self.writes(), [])
        self.assertIn("does not carry fdr_qa_1 any more", answer.text)

    def test_a_ticket_this_project_does_not_list_is_never_read_or_written(self):
        self.board.issues["id-other"] = dict(fresh(7, tv.L1), id="id-other", identifier="ZZZ-7")
        answer = self.back("id-other")
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.board.count("issue") + self.board.count("comments"), 0)
        self.assertNotIn("ZZZ-7", answer.text)



class BoardBehindTest(BackCase):
    def board_before_the_first_read(self):
        del self.board.label_ids["dev_build"]
        self.board.agent_rows = [one for one in self.board.agent_rows if one["name"] != "FW_Refactor_Developer"]

    def test_a_tag_or_an_agent_the_board_lacks_is_named_before_any_write_and_no_id_is_said(self):
        for kind, ticket, round_, missing in (("back_1", "id-1", "1", "no tag named dev_build"),
                                              ("complete", "id-1", "1", "no agent named FW_Refactor_Developer"),
                                              ("back_2", "id-2", "2", "no agent named FW_Refactor_Developer")):
            answer = self.back(ticket, kind, round_)
            self.assertEqual(self.writes(), [], kind)
            self.assertIn(missing, answer.text)
            self.assertNotRegex(answer.text.split("<template")[0].split("qa-result")[1].split("</p>")[0], r"label-\d|a-dev|a-lead|id-\d")
            self.assertIsNone(self.registry_store().live_press(ticket, round_))
        self.assertEqual([(one.round, one.body) for one in self.drafts()], [("1", "it breaks on save"), ("2", "it breaks on save")])


class TagRemovedSinceTest(BackCase):
    """The kept list still holds the id of a tag the board has since removed: no update ever names it."""

    def test_each_hand_over_is_refused_naming_the_tag_with_nothing_written_and_nothing_recorded(self):
        for kind, ticket, round_, tag in (("back_1", "id-1", "1", "dev_build"), ("complete", "id-1", "1", "dev_refactor"),
                                          ("accept", "id-2", "2", "lead_review"), ("back_2", "id-2", "2", "dev_refactor")):
            self.board.label_ids.pop(tag, None)
            answer = self.back(ticket, kind, round_)
            self.assertEqual(self.writes(), [], kind)
            self.assertIn("no tag named %s" % tag, answer.text)
            self.assertIsNone(self.registry_store().live_press(ticket, round_))
        self.assertEqual(sorted((one.round, one.body) for one in self.drafts()), [("1", "it breaks on save"), ("2", "it breaks on save")])

    def test_a_tag_made_again_on_the_board_goes_with_its_new_id(self):
        self.board.label_ids["dev_build"] = "label-10-made-again"
        self.back()
        self.assertEqual(sorted(self.writes()[0]["labels"]), ["label-10-made-again", "label-9"])

    def test_tags_that_cannot_be_read_send_nothing(self):
        self.board.problems["labels"] = "reading the labels could not be done: the board answered HTTP 500"
        answer = self.back()
        self.assertEqual(self.writes(), [])
        self.assertIn("the board&#39;s tags could not be read", answer.text)
        self.assertEqual([one.body for one in self.drafts()], ["it breaks on save"])

    def test_finish_this_press_does_not_name_a_removed_tag_either(self):
        self.page()
        self.board.clock = self.clock
        self.board.slow = (5, 10 ** 9)                          # the comment is written, the rest never applied
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.board.slow = None
        self.page()
        self.clock.now = self.registry_store().live_press("id-1", "1").comment_seen_at + 600
        self.assertIn("Finish this press</button>", self.page())
        self.board.label_ids.pop("dev_refactor")
        before = len(self.writes())
        answer = self.post("/finish", ticket="id-1", round="1", inplace=True)
        self.assertEqual(len(self.writes()), before)
        self.assertIn("no tag named dev_refactor", answer.text)


class LostAnswerTest(BackCase):
    def test_a_send_back_whose_answer_was_lost_is_never_sent_again_and_lands_by_the_tickets_own_read(self):
        self.board.answer_lost["update_issue"] = "update without its comment"
        self.back()
        self.assertEqual(len(self.updates()), 1)
        held = self.registry_store().live_press("id-1", "1")
        self.assertEqual((held.state, held.agent), ("unconfirmed", "a-dev"))
        self.board.answer_lost.discard("update_issue")
        self.clock.forward(200)                              # past the two minutes: the ticket itself is read
        self.refresh()
        self.refresh()
        self.assertEqual(len(self.updates()), 1)
        row = self.board.issues["id-1"]
        self.assertEqual((row["assigneeAgentId"], row["status"], row["assigneeUserId"]), ("a-dev", "in_progress", None))
        self.assertEqual([one.body for one in self.drafts()], ["it breaks on save"])         # its comment never came: the note is his again

    def test_a_held_send_back_keeps_a_note_of_another_round_riding_it_and_not_to_be_sent_another_way(self):
        self.registry_store().save_draft("alice", "id-2", "1", "a round one thought", self.clock.now, "ACM-2", True)
        self.board.write_lost.add("update_issue")
        self.back("id-2", "back_2", "2", note="")
        block = section(self.page(), "t-ACM-2")
        self.assertIn("Sent with this press, kept here until it settles", block)
        self.assertIn("a round one thought", block)
        self.assertNotIn("have not been sent", block)
        self.assertNotIn('name="draft_round"', block)
        draft = self.drafts()[0]
        self.post("/note", ticket="id-2", round="2", do="delete", note_id=str(draft.id))
        self.assertEqual([one.body for one in self.drafts()], ["a round one thought"])

    def test_a_refused_update_leaves_no_record_and_names_no_id(self):
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 422: no such agent"
        answer = self.back()
        self.assertIsNone(self.registry_store().live_press("id-1", "1"))
        self.assertEqual([one.body for one in self.drafts()], ["it breaks on save"])
        self.assertNotIn("a-dev", answer.text)


class EveryNoteGoesBackTest(BackCase):
    """Ruled 2026-12-11: on an In Review section a note written in another round has no Notify the team of its own (a comment there wakes
    nobody: a person holds the ticket). Every unsent note of the ticket goes with Send back to the team."""

    def carried(self):
        """ACM-2 waits In Review (round 2) with a note of his written in round 1."""
        self.registry_store().save_draft("alice", "id-2", "1", "a round one thought", self.clock.now, "ACM-2", True)
        return section(self.page(), "t-ACM-2")

    def test_the_section_has_one_button_for_all_of_them(self):
        block = self.carried()
        self.assertIn("a round one thought", block)
        self.assertNotIn("Notify the team", block)
        self.assertNotIn('name="draft_round"', block)
        self.assertIn("Send back to the team (1)", block)
        self.save(ticket="id-2", round_="2", note="and one of this round")
        self.assertIn("Send back to the team (2)", section(self.page(), "t-ACM-2"))

    def test_send_back_takes_the_notes_of_every_round_in_its_one_comment(self):
        self.carried()
        self.back("id-2", "back_2", "2", note="and one of this round")
        self.assertEqual([one["call"] for one in self.writes()], ["update_issue"])
        body = self.writes()[0]["body"]
        self.assertIn("> a round one thought", body)
        self.assertIn("> and one of this round", body)
        self.assertEqual(self.drafts(), [])

    def test_a_note_of_another_round_alone_is_reason_enough(self):
        self.carried()
        self.back("id-2", "back_2", "2", note="")
        self.assertEqual(len(self.updates()), 1)
        self.assertIn("> a round one thought", self.writes()[0]["body"])

    def test_a_refused_send_back_gives_every_note_back(self):
        self.carried()
        self.board.problems["update_issue"] = "updating the ticket could not be done: the board answered HTTP 422: no"
        self.back("id-2", "back_2", "2", note="and one of this round")
        self.assertEqual(sorted((one.round, one.body) for one in self.drafts()),
                         [("1", "a round one thought"), ("2", "and one of this round")])

    def test_another_persons_note_of_another_round_does_not_go(self):
        self.registry_store().save_draft("carol", "id-2", "1", "carol's own", self.clock.now, "ACM-2", True)
        self.back("id-2", "back_2", "2")
        self.assertNotIn("carol's own", self.writes()[0]["body"])
        self.assertEqual([one.body for one in self.drafts("carol")], ["carol's own"])

    def test_a_note_riding_another_rounds_unanswered_press_or_held_as_maybe_sent_is_not_taken(self):
        store = self.registry_store()
        riding = store.save_draft("alice", "id-2", "1", "rides the round one press", self.clock.now, "ACM-2", True)
        maybe = store.save_draft("alice", "id-2", "1", "may have been sent", self.clock.now, "ACM-2", True)
        press = store.record_press(ticket="id-2", round="1", since=1.0, kind="complete", username="alice", now=self.clock.now, commit="",
                                   draft_ids=[riding], identifier="ACM-2", comment_end="By: alice\nDeployed commit: 0123", seen_ids="[]")
        store.mark_unconfirmed(press, self.clock.now, "the update: no answer after 30 s")
        store.hold_drafts("alice", [maybe])
        block = section(self.page(), "t-ACM-2")
        self.assertNotIn("Send back to the team (", block)                  # neither is counted
        self.back("id-2", "back_2", "2", note="only this one")
        body = self.writes()[0]["body"]
        self.assertIn("> only this one", body)
        self.assertNotIn("rides the round one press", body)
        self.assertNotIn("may have been sent", body)
        self.assertEqual(sorted(one.body for one in self.drafts()), ["may have been sent", "rides the round one press"])
        self.assertEqual(store.live_press("id-2", "1").state, "unconfirmed")          # still riding it when Send back was pressed

    def test_qa_complete_and_accept_take_only_their_rounds_notes_as_before(self):
        self.carried()
        self.page()
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        self.assertNotIn("a round one thought", self.writes()[0]["body"])
        self.assertEqual([one.body for one in self.drafts()], ["a round one thought"])

    def test_once_handed_on_a_note_left_over_has_its_notify_again(self):
        self.carried()
        self.page()
        self.post("/press", ticket="id-2", kind="accept", inplace=True)
        block = section(self.page(), "t-ACM-2")
        self.assertIn("Notify the team (1)", re.sub(r"\s+", " ", block))


if __name__ == "__main__":
    unittest.main()
