"""W-J12: the team round through the WSGI app against the fake board. Every value is made up.

Ask the team (a slow In progress card) and Open to answer (fdr_blocked or fdr_question, with no section of its own) open a section of their own: the
notes box, Save note and Notify the team, no press. Open to answer shows the last comment an agent wrote, read when the panel is opened
(one ticket's comments, under the one-ticket floor). The note goes by Notify the team's path: one comment, no label, no status."""
import re

import helpers
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_notes_presses as tn
from qa import archive, team
from qa.wsgi import App

BLOCKED_LABEL = {"id": "label-5", "name": "fdr_blocked"}
HOUR = 3600


def article(text, identifier):
    found = re.search(r'<article [^>]*data-qa-card-of="t-%s"[^>]*>.*?</article>' % re.escape(identifier), text, re.S)
    return found.group(0) if found else None


def tab_counts(text):
    return dict(re.findall(r'data-qa-tab="([^"]+)"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)<', text))


class TeamCase(tl.LanesCase):
    """ACM-46 carries fdr_blocked (Open to answer); ACM-47 is In progress and slow (Ask the team): a run seen on it, then none for seven
    hours."""

    def setUp(self):
        super().setUp()
        self.board.label_ids["fdr_blocked"] = "label-5"
        self.board.open_rows.append(tl.open_row(46, "blocked", "a-par", (BLOCKED_LABEL,)))
        self.board.open_rows.append(tl.open_row(47, "in_progress", "a-orch", activeRun={"id": "run-47"}))
        self.board.issues["id-46"] = dict(self.board.open_rows[-2])
        self.board.issues["id-47"] = dict(self.board.open_rows[-1], activeRun=None)
        self.board.comments_by_issue["id-46"] = [
            tn.agent_comment("An older question", "2026-12-01T08:00:00Z"),
            dict(tn.agent_comment("Which of the **two** should this use? <b>x</b>", "2026-12-01T09:00:00Z"), authorAgentId="a-par"),
            tn.user_comment("A person's reply, not an agent's", "2026-12-01T10:00:00Z")]
        self.refresh()
        self.refresh()                       # the run seen active on ACM-47
        self.board.open_rows[-1]["activeRun"] = None
        self.clock.forward(7 * HOUR)
        self.refresh()
        self.refresh()
        self.board.calls.clear()

    def notify(self, ticket="id-46", note="", inplace=True, client=None, **kw):
        return self.post("/notify", client=client, ticket=ticket, round="team", note=note, inplace=inplace, **kw)

    def comments_reads(self, ticket="id-46"):
        return len([args for name, args in self.board.calls if name == "comments" and args[0] == ticket])


class PanelTest(TeamCase):
    def test_both_cards_open_a_section_of_their_own_and_lead_nowhere_else(self):
        text = self.page(path="/?tab=p-p1")
        answer, ask = tb.card_of(text, "ACM-46"), tb.card_of(text, "ACM-47")
        self.assertIn('href="/?tab=p-p1&amp;card=ACM-46" data-qa-card-open="t-ACM-46">Open to answer</a>', answer)
        self.assertIn('href="/?tab=p-p1&amp;card=ACM-47" data-qa-card-open="t-ACM-47">Ask the team</a>', ask)
        self.assertNotIn("on the board</a>", answer + ask)
        for identifier in ("ACM-46", "ACM-47"):
            section = article(text, identifier)
            self.assertIn('<textarea id="note-t-%s" name="note"' % identifier, section)
            self.assertIn('name="round" value="team"', section)
            self.assertIn(">Save note</button>", section)
            self.assertIn('formaction="/notify">Notify the team</button>', section)
            self.assertNotIn('formaction="/press', section)                              # no press
        self.assertEqual(self.board.calls, [])                                           # drawing the board reads no ticket

    def test_the_head_counts_open_to_answer_and_not_ask_the_team(self):
        text = self.page(path="/?tab=p-p1")
        self.assertIn('<span class="qa-board-number">3</span> waiting for you', tb.board_of(text, "p-p1"))
        self.assertEqual(tab_counts(text)["p-p1"], "3")

    def test_other_team_cards_stay_as_they_were(self):
        text = self.page(path="/?tab=p-p1")
        for identifier in ("ACM-41", "ACM-42", "ACM-43"):
            self.assertNotIn("data-qa-card-open", tb.card_of(text, identifier))
            self.assertIsNone(article(text, identifier))

    def test_the_card_address_reads_what_he_is_asked_once_under_the_floor(self):
        text = self.page(path="/?tab=p-p1&card=ACM-46")
        section = article(text, "ACM-46")
        self.assertIn("data-qa-open-card", section)
        self.assertIn("Which of the <strong>two</strong> should this use? &lt;b&gt;x&lt;/b&gt;", section)
        self.assertIn("Parallel Developer", section)
        self.assertIn("2026-12-01 09:00 UTC", section)
        self.assertNotIn("A person&#39;s reply", section)
        self.assertEqual(self.comments_reads(), 1)
        self.page(path="/?tab=p-p1&card=ACM-46")
        self.assertEqual(self.comments_reads(), 1)                                      # within the floor: what is kept
        self.clock.forward(6)
        self.page(path="/?tab=p-p1&card=ACM-46")
        self.assertEqual(self.comments_reads(), 2)

    def test_what_is_kept_is_drawn_only_in_the_open_panel(self):
        # A page holds at most one ticket's kept comment (20,000 characters each): the open card's. Every other panel says it is being
        # read, and its own fetch, when it is opened, answers from what is kept inside the floor.
        self.page(path="/?tab=p-p1&card=ACM-46")
        for path in ("/?tab=p-p1", "/?tab=p-p1&card=ACM-47", "/?tab=p-p1&frame=1", "/view/board?tab=p-p1"):
            section = article(self.client.get(path, tn.HOST).text, "ACM-46")
            self.assertNotIn("Which of the", section, path)
            self.assertIn(team.ASKED_BEING_READ, section, path)
        self.assertIn("Which of the <strong>two</strong>", self.client.get("/view/asked?key=t-ACM-46", tn.HOST).text)
        self.assertEqual(self.comments_reads(), 1)

    def test_a_ticket_that_no_longer_asks_him_has_its_kept_comment_dropped(self):
        # The kept comments are those of the tickets asking him now: never a table that grows with every ticket that ever asked.
        self.page(path="/?tab=p-p1&card=ACM-46")
        self.assertEqual(sorted(self.store().team_reads()), ["id-46"])
        self.board.open_rows[-2] = tl.open_row(46, "in_progress", "a-par", activeRun={"id": "run-46"})       # answered on the board
        self.board.open_rows.append(tl.open_row(50, "blocked", "a-par", (BLOCKED_LABEL,)))
        self.refresh()
        self.refresh()
        self.assertEqual(sorted(self.store().team_reads()), ["id-46"])                # nothing asked, nothing read, nothing dropped yet
        self.page(path="/?tab=p-p1&card=ACM-50")
        self.assertEqual(sorted(self.store().team_reads()), ["id-50"])

    def test_what_is_kept_is_the_rundowns_bound_redacted_and_never_a_deleted_comment(self):
        key = helpers.SECRET_VALUES["board_key"]
        self.board.comments_by_issue["id-46"] = [
            dict(tn.agent_comment("The key is %s. " % key + "word " * 5000, "2026-12-01T09:00:00Z"), authorAgentId="a-par"),
            dict(tn.agent_comment("taken back", "2026-12-01T11:00:00Z"), authorAgentId="a-par", deletedAt="2026-12-01T12:00:00Z")]
        section = article(self.page(path="/?tab=p-p1&card=ACM-46"), "ACM-46")
        kept = self.store().team_reads()["id-46"].text
        self.assertNotIn(key, kept + section)
        self.assertEqual(len(kept), archive.TEXT_MAX + len(archive.CUT_MARK))
        self.assertNotIn("taken back", kept + section)
        self.assertEqual([args for name, args in self.board.calls if name == "comments"], [("id-46", archive.RUNDOWN_COMMENTS)])

    def test_ask_the_team_reads_nothing_when_opened(self):
        self.page(path="/?tab=p-p1&card=ACM-47")
        self.assertEqual(self.board.calls, [])

    def test_a_read_that_fails_says_so_and_keeps_the_notes_box(self):
        self.board.problems["comments"] = "the comments could not be read (HTTP 502)"
        section = article(self.page(path="/?tab=p-p1&card=ACM-46"), "ACM-46")
        self.assertIn("What the team asks could not be read just now: the comments could not be read (HTTP 502).", section)
        self.assertIn('<textarea id="note-t-ACM-46"', section)

    def test_no_agent_comment_says_so(self):
        self.board.comments_by_issue["id-46"] = [tn.user_comment("only a person", "2026-12-01T10:00:00Z")]
        self.assertIn(team.ASKED_NONE, article(self.page(path="/?tab=p-p1&card=ACM-46"), "ACM-46"))

    def test_the_panels_fetch_reads_once_under_the_floor_and_only_for_open_to_answer(self):
        answer = self.client.get("/view/asked?key=t-ACM-46", tn.HOST)
        self.assertEqual(answer.status, 200)
        self.assertIn('data-qa-asked="t-ACM-46"', answer.text)
        self.assertIn("Which of the <strong>two</strong>", answer.text)
        self.assertEqual(self.client.get("/view/asked?key=t-ACM-46", tn.HOST).status, 200)
        self.assertEqual(self.comments_reads(), 1)
        for key in ("t-ACM-47", "t-ACM-41", "t-ACM-1", "nothing", "t-ACM-46x"):
            self.assertEqual(self.client.get("/view/asked?key=" + key, tn.HOST).status, 404, key)
        self.assertEqual(len(self.board.calls), 1)

    def test_a_viewer_sees_the_panel_and_what_is_asked_and_no_notes_box(self):
        viewer = self.sign_in("bob")
        text = self.page(client=viewer, path="/?tab=p-p1&card=ACM-46")
        section = article(text, "ACM-46")
        self.assertIn("Which of the <strong>two</strong>", section)
        self.assertNotIn("<textarea", section)
        self.assertNotIn("<form method=\"post\"", section)
        self.assertIn('data-qa-card-open="t-ACM-46">Open</a>', tb.card_of(text, "ACM-46"))
        self.assertEqual(self.notify(client=viewer, note="from a viewer").status, 403)
        self.assertEqual(self.board.writes, [])

    def test_signed_out_and_another_projects_session_get_nothing(self):
        out = helpers.Client(self.app)
        self.assertEqual(out.get("/view/asked?key=t-ACM-46", tn.HOST).status, 401)
        self.add_project("beta", users={"alice": helpers.hash_for(tn.PW["alice"])}, pressers=["alice"])
        self.app = App(self.load_registry(), self.clock, self.fake.services)
        client = self.sign_in("alice")
        client.jars["qa.beta.example.test"] = dict(client.jars[tn.HOST])          # alpha's session, sent to beta
        self.assertEqual(client.get("/view/asked?key=t-ACM-46", "qa.beta.example.test").status, 401)
        self.assertEqual(self.board.calls, [])


class PlanningTabTest(TeamCase):
    """Ruled 2026-12-11: a ticket he must answer that has no section of its own gets the team round in the Planning tab too, so the tab's
    count and its sections agree. ACM-48 carries fdr_blocked there; ACM-49 is a builder's fdr_question there (not a planning ticket)."""

    def setUp(self):
        super().setUp()
        self.board.open_rows.append(tl.open_row(48, "blocked", "a-par", (BLOCKED_LABEL,), project="pp"))
        self.board.open_rows.append(tl.open_row(49, "blocked", "a-par", (tn.L4,), project="pp"))
        for row in self.board.open_rows[-2:]:
            self.board.issues[row["id"]] = dict(row)
        self.refresh()
        self.refresh()
        self.board.calls.clear()

    def test_each_opens_its_panel_and_the_strategists_planning_ticket_keeps_its_own_section(self):
        text = self.page(path="/?tab=planning")
        for identifier in ("ACM-48", "ACM-49"):
            card = tb.card_of(text, identifier)
            self.assertIn('href="/?tab=planning&amp;card=%s" data-qa-card-open="t-%s">Open to answer</a>' % (identifier, identifier), card)
            self.assertNotIn("on the board</a>", card)
            self.assertIn('data-qa-team="answer"', article(text, identifier))
            self.assertIn('name="round" value="team"', article(text, identifier))
        planned = article(text, "ACM-20")
        self.assertIn("qa-ticket-planning", planned)
        self.assertNotIn("data-qa-team", planned)
        self.assertEqual(self.board.calls, [])

    def test_the_tabs_number_in_the_stack_is_the_sections_it_shows(self):
        text = self.page(path="/?tab=planning&frame=1")
        panel = re.search(r'data-qa-panel="planning".*?(?=data-qa-panel=|$)', text, re.S).group(0)
        shown = re.findall(r'<article class="qa-ticket (?!qa-ticket-new)[^"]*" data-qa-unit="([^"]+)"', panel)
        self.assertEqual(sorted(shown), ["t-ACM-20", "t-ACM-48", "t-ACM-49"])
        self.assertEqual(int(tab_counts(text)["planning"]), len(shown))
        self.assertIn('<a href="/?tab=planning&amp;card=ACM-48" target="_top">ACM-48</a>', article(text, "ACM-48"))

    def test_the_note_is_posted_and_the_planning_ticket_is_never_posted_to_as_a_team_round(self):
        self.assertIn("Sent 1 note on ACM-49 as one comment.", self.notify(ticket="id-49", note="Use the first.").text)
        self.assertEqual([(one["call"], one["ticket"]) for one in self.board.writes], [("add_comment", "id-49")])
        self.board.calls.clear()
        self.notify(ticket="id-20", note="forged")
        self.assertEqual(self.board.calls, [])

    def test_a_question_the_strategist_took_since_the_page_is_not_posted_here(self):
        self.board.issues["id-49"]["assigneeAgentId"] = "a-strat"
        answer = self.notify(ticket="id-49", note="kept please")
        self.assertIn(team.WAITS_NOW % ("ACM-49", "Planning"), answer.text)
        self.assertEqual(self.board.writes, [])


class NotifyTest(TeamCase):
    def test_save_note_keeps_a_draft_shown_in_the_panel(self):
        answer = self.post("/note", ticket="id-46", round="team", note="my answer", do="save", inplace=True)
        self.assertIn("Note saved.", answer.text)
        self.assertIn('id="acts-t-ACM-46"', answer.text)
        self.assertIn("my answer", article(self.page(path="/?tab=p-p1"), "ACM-46"))
        self.assertEqual(self.board.calls, [])

    def test_notify_posts_one_comment_and_writes_no_label_or_status(self):
        answer = self.notify(note="Use the first.")
        self.assertIn("Sent 1 note on ACM-46 as one comment.", answer.text)
        self.assertEqual([one["call"] for one in self.board.writes], ["add_comment"])
        self.assertTrue(self.board.writes[0]["body"].startswith("QA notes\n\n> Use the first.\n"))
        self.assertEqual([name for name, _ in self.board.calls], ["issue", "add_comment"])         # read before written
        self.assertEqual(self.drafts(), [])
        self.assertIn("Use the first.", article(self.page(path="/?tab=p-p1"), "ACM-46"))         # recorded, shown as sent

    def test_ask_the_team_posts_the_same_way(self):
        self.notify(ticket="id-47", note="Is this stuck?")
        self.assertEqual([one["call"] for one in self.board.writes], ["add_comment"])
        self.assertEqual(self.board.writes[0]["ticket"], "id-47")

    def test_a_send_the_board_does_not_answer_is_held_and_settled_as_today(self):
        self.board.write_lost.add("add_comment")
        answer = self.notify(note="Maybe sent")
        self.assertIn("may have been sent", answer.text)
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [("Maybe sent", True)])
        self.board.write_lost.clear()
        again = self.post("/notify", ticket="id-46", round="team", resend="yes", inplace=True)
        self.assertIn("Sent 1 note on ACM-46", again.text)
        self.assertEqual(self.drafts(), [])

    def test_nothing_to_send_costs_the_board_nothing(self):
        self.assertIn("There is no draft here to send", self.notify(note="").text)
        self.assertEqual(self.board.calls, [])

    def moved(self, ticket, said, **row):
        self.board.issues[ticket].update(row)
        answer = self.notify(ticket=ticket, note="kept please")
        self.assertIn(said, answer.text)
        self.assertEqual(self.board.writes, [])
        self.assertEqual([one.body for one in self.drafts()], ["kept please"])
        self.assertEqual([name for name, _ in self.board.calls], ["issue"])

    def test_closed_since_the_page(self):
        self.moved("id-46", team.CLOSED_NOW % ("ACM-46", "done"), status="done")

    def test_gained_a_waiting_round_since_the_page(self):
        self.moved("id-46", team.WAITS_NOW % ("ACM-46", "In Review (fdr_qa_1)"), labels=[tn.L1], status="in_review",
                   assigneeAgentId=None, assigneeUserId="u-founder")

    def test_lost_its_label_since_the_page(self):
        self.moved("id-46", team.NO_LONGER_ASKS % "ACM-46", labels=[], status="in_progress")

    def test_changed_lane_since_the_page(self):
        self.moved("id-47", team.LANE_NOW % ("ACM-47", "In Review"), status="in_review", assigneeAgentId="a-ref")

    def test_changed_status_since_the_page_with_the_same_holder(self):
        self.moved("id-47", team.LANE_NOW % ("ACM-47", "In Review"), status="in_review")         # W-J22: the lane is the status

    def test_a_team_draft_of_an_open_ticket_with_no_team_round_now_is_with_the_notes_no_longer_waiting(self):
        # Lost its label, or stopped being slow: the ticket is open, with a card and no section. Its draft is never without a place:
        # under "Notes on tickets that are no longer waiting" (the Planning tab), where it can be deleted and is not sent.
        self.post("/note", ticket="id-46", round="team", note="answer never sent", do="save", inplace=True)
        self.post("/note", ticket="id-47", round="team", note="question never sent", do="save", inplace=True)
        self.board.open_rows[-2] = tl.open_row(46, "blocked", "a-par")                               # the label off: a stopped card
        self.board.open_rows[-1]["activeRun"] = {"id": "run-47b"}                                    # a run picked it up: not slow
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=planning")
        self.assertIsNone(article(text, "ACM-46"))
        self.assertIsNone(article(text, "ACM-47"))
        block = tn.section(text, "orphans")
        for identifier, words in (("ACM-46", "answer never sent"), ("ACM-47", "question never sent")):
            self.assertIn(">%s</a>" % identifier, block)
            self.assertIn(words, block)
        self.assertEqual(block.count("Written in the team round."), 2)
        self.assertEqual(block.count(">Delete this note</button>"), 2)
        self.assertNotIn('action="/notify"', block)
        self.assertIn("A note to the team is sent only from the ticket&#39;s own section, while it asks; here it can be deleted.", block)
        self.board.calls.clear()
        answer = self.notify(note="typed in the stale panel", identifier="ACM-46")
        self.assertIn(team.NOT_ASKING_NOW % ("ACM-46", "Blocked") + team.DRAFT_KEPT, answer.text)
        self.assertIn("Notes on tickets that are no longer waiting", team.DRAFT_KEPT)
        self.assertEqual(self.board.calls, [])
        self.assertIn("typed in the stale panel", tn.section(self.page(path="/?tab=planning"), "orphans"))

    def test_another_projects_ticket_is_never_written(self):
        self.board.issues["id-46"]["companyId"] = "other-company"
        answer = self.notify(note="kept please")
        self.assertIn("it is in another company", answer.text)
        self.assertEqual(self.board.writes, [])

    def test_a_ticket_the_kept_lists_moved_is_answered_from_them_with_no_board_call(self):
        self.board.open_rows = [one for one in self.board.open_rows if one["id"] != "id-46"]
        self.refresh()
        self.board.calls.clear()
        answer = self.notify(note="kept please", identifier="ACM-46")              # what the panel's form carries
        self.assertIn(team.NOT_OPEN_NOW % "ACM-46" + team.DRAFT_CLOSED, answer.text)
        self.assertEqual(self.board.calls, [])
        self.assertEqual([(one.body, one.round) for one in self.drafts()], [("kept please", "team")])

    def test_a_saved_draft_of_a_ticket_that_left_is_not_sent_from_the_stale_panel(self):
        self.post("/note", ticket="id-46", round="team", note="saved before", do="save", inplace=True)
        self.board.open_rows = [one for one in self.board.open_rows if one["id"] != "id-46"]
        self.board.issues["id-46"]["status"] = "done"
        self.refresh()
        self.board.calls.clear()
        self.notify(note="")
        self.assertEqual(self.board.writes, [])
        self.assertEqual(self.board.calls, [])
        self.assertEqual([one.body for one in self.drafts()], ["saved before"])

    def test_a_ticket_now_waiting_in_a_round_shows_the_team_draft_there(self):
        self.post("/note", ticket="id-46", round="team", note="carried over", do="save", inplace=True)
        self.board.rows_by_label["label-1"].append(tl.open_row(46, "in_review", None, (tn.L1,), assigneeUserId="u-founder"))
        self.board.open_rows[-2] = tl.open_row(46, "in_review", None, (tn.L1,), assigneeUserId="u-founder")
        self.board.issues["id-46"] = dict(self.board.open_rows[-2])
        self.board.comments_by_issue["id-46"] = []
        self.refresh()
        self.board.calls.clear()
        answer = self.notify(note="")
        self.assertIn("ACM-46 now waits for you in", answer.text)
        self.assertEqual(self.board.calls, [])
        section = tn.section(self.page(path="/?tab=p-p1"), "t-ACM-46")
        self.assertIn("written in the team round of ACM-46", section)

    def test_a_forged_post_for_a_ticket_that_is_not_one_of_the_two_kinds_makes_no_board_call(self):
        for ticket in ("id-41", "id-42", "id-43", "id-44", "id-1", "id-20", "id-nothing", "id-46‮"):
            for do in ("notify", "save"):
                path = "/notify" if do == "notify" else "/note"
                self.post(path, ticket=ticket, round="team", note="forged", do="save", inplace=True)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.board.writes, [])


class PressedBeforeTest(tl.LanesCase):
    """Point 8 (ruled 2026-12-10): a ticket carrying fdr_blocked counts and has its Open to answer whatever he pressed on it before."""

    def test_a_pressed_ticket_now_asking_him_counts_and_opens_its_team_round(self):
        self.refresh()
        self.post("/press", ticket="id-1", kind="complete")
        self.board.rows_by_label["label-1"] = []
        self.board.open_rows[0] = tl.open_row(1, "blocked", "a-par", (BLOCKED_LABEL,))
        self.board.issues["id-1"] = dict(self.board.open_rows[0])
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        card = tb.card_of(text, "ACM-1")
        self.assertIn("Needs your answer", card)
        self.assertIn('data-qa-card-open="t-ACM-1">Open to answer</a>', card)
        self.assertIn("QA complete was pressed by alice", card)
        self.assertIn('name="round" value="team"', article(text, "ACM-1"))
        self.assertIn("on <bdi>App</bdi>: 1 to accept, 1 to answer.", tb.board_of(text, "p-p1"))
        self.assertEqual(tab_counts(text)["p-p1"], "2")


class PressedSectionKeptTest(tl.LanesCase):
    """A pressed section is replaced only by an Open to answer round, and not while its press is held."""

    def test_a_held_press_keeps_its_section_while_it_settles(self):
        self.refresh()
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-1", kind="complete")
        self.board.rows_by_label["label-1"] = []
        self.board.open_rows[0] = tl.open_row(1, "blocked", "a-par", (BLOCKED_LABEL,))
        self.page(path="/?tab=p-p1")
        self.fake.run_behind()
        self.clock.forward(11)
        section = article(self.page(path="/?tab=p-p1"), "ACM-1")
        self.assertEqual(self.ticket(1).labels, ("fdr_blocked",))
        self.assertNotIn("data-qa-team", section)
        self.assertIn("The board has not said whether it landed.", section)

    def test_a_slow_ticket_he_pressed_keeps_its_pressed_section(self):
        self.refresh()
        self.post("/press", ticket="id-1", kind="complete")
        self.board.rows_by_label["label-1"] = []
        self.board.open_rows[0] = tl.open_row(1, "in_progress", "a-par", activeRun={"id": "run-1b"})
        self.refresh()
        self.refresh()
        self.board.open_rows[0]["activeRun"] = None
        self.clock.forward(7 * HOUR)
        self.refresh()
        self.refresh()
        text = self.page(path="/?tab=p-p1")
        self.assertIn("Slow", tb.card_of(text, "ACM-1"))
        self.assertNotIn("data-qa-team", article(text, "ACM-1"))
        self.assertNotIn('name="round" value="team"', article(text, "ACM-1"))


class StackTest(TeamCase):
    """Ruled 2026-12-11: in the stacked list and the bubble's window an Open to answer ticket is a one-line section linking to the full
    page's panel; Ask the team draws nothing there."""

    def test_the_window_draws_the_one_line_with_a_link_to_the_full_page(self):
        text = self.page(path="/?tab=p-p1&frame=1")
        section = article(text, "ACM-46")
        self.assertIn('data-qa-team="answer"', section)
        line = re.search(r'<p class="qa-team-line">.*?</p>', section, re.S).group(0)
        self.assertIn("Needs your answer", line)
        self.assertIn('<a href="/?tab=p-p1&amp;card=ACM-46" target="_top">ACM-46</a>', line)
        self.assertIn('data-qa-team="ask"', article(text, "ACM-47"))
        self.assertNotIn("qa-team-line", article(text, "ACM-47"))

    def test_on_the_page_the_line_links_the_same_page_with_the_card(self):
        line = re.search(r'<p class="qa-team-line">.*?</p>', article(self.page(path="/?tab=p-p1"), "ACM-46"), re.S).group(0)
        self.assertIn('<a href="/?tab=p-p1&amp;card=ACM-46">ACM-46</a>', line)

    def test_the_tabs_number_in_the_stack_is_the_sections_it_shows(self):
        text = self.page(path="/?tab=p-p1&frame=1")
        panel = re.search(r'data-qa-panel="p-p1".*?(?=data-qa-panel=|$)', text, re.S).group(0)
        shown = re.findall(r'<article class="qa-ticket (?!qa-ticket-team qa-team-ask)[^"]*" data-qa-unit="([^"]+)"', panel)
        self.assertEqual(shown, ["t-ACM-1", "t-ACM-2", "t-ACM-46"])
        self.assertEqual(int(tab_counts(text)["p-p1"]), len(shown))

    def test_the_stylesheet_shows_the_line_in_the_stack_and_the_panel_at_wide_width(self):
        text = self.page(path="/?tab=p-p1")
        # W-J21: unless he is writing in it (view.js marks it), test_looks.WritingToTheTeamTest
        self.assertIn("body.qa-framed main.qa article.qa-team-ask:not([data-qa-writing]) { display: none; }", text)
        self.assertIn("body.qa-framed main.qa article.qa-team-answer:not([data-qa-writing]) > :not(.qa-team-line) { display: none; }", text)
        self.assertIn("@media not all and (min-width: 1100px) {", text)
        self.assertIn("body:not(.qa-framed) main.qa .qa-team-line { display: none; }", text)
