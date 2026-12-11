"""W-J18: the page opens where something waits, and the head follows the one count. Through the WSGI app against the fake board; every
value is made up.

The tabs count what waits for him on each board (lanes_page.boards: a ticket he must answer, fdr_blocked or fdr_question, counts). The
tab the page opens on (no `tab=` in the address) is chosen by that count, and the head's "nothing is waiting" sentence is not drawn
above a count that says something is. The default tab, as a table:

  round tickets only        the tab of the round ticket that has waited longest (as before this item)
  answer tickets only       the tab of the ticket he must answer whose card has waited longest (its kept time in its lane)
  both                      the round ticket's: a ticket he must answer ranks after every round ticket
  a held round ticket       not counted: it decides only among the tabs whose number is not 0 (or when every number is 0, as before)
  none                      Planning (as before)
  narrowed (phase=)         the same, among the phase's tickets"""
import random
import re

import test_lanes_refresh as tl
import test_notes_presses as tn
import test_phase as tp
import test_team_round_http as tt
from qa import view

BLOCKED_LABEL = tt.BLOCKED_LABEL


def current(text):
    return re.findall(r'data-qa-tab="([^"]+)" aria-current="page"', text)


def head(text):
    return tp.head_of(text)


def panel(text, tab):
    return re.search(r'data-qa-panel="%s".*?(?=data-qa-panel=|<h2>What was tested</h2>)' % re.escape(tab), text, re.S).group(0)


class OneCountCase(tl.LanesCase):
    """No round ticket and no planning ticket waits; ACM-46 carries fdr_blocked in App (p1), with no section but its team round."""

    def setUp(self):
        super().setUp()
        self.board.label_ids["fdr_blocked"] = "label-5"
        self.board.rows_by_label = {"label-1": [], "label-2": [], "label-4": []}
        self.board.open_rows = [one for one in self.board.open_rows if one["identifier"] not in ("ACM-1", "ACM-2", "ACM-20")]
        self.board.open_rows.append(tl.open_row(46, "blocked", "a-par", (BLOCKED_LABEL,), updatedAt="2026-11-20T10:00:00Z"))
        self.board.issues["id-46"] = dict(self.board.open_rows[-1])
        self.board.comments_by_issue["id-46"] = [tn.agent_comment("Which one?", "2026-12-01T09:00:00Z")]
        self.again()

    def again(self):
        self.refresh()
        self.refresh()
        self.board.calls.clear()

    def round_ticket(self, n=3, project="p2", when="2026-12-01T10:00:00Z"):
        row = tn.fresh(n, tn.L1, projectId=project, updatedAt=when, blockedTransitionAt=when)
        self.board.rows_by_label["label-1"].append(row)
        self.board.issues[row["id"]] = dict(row, labelIds=[tn.L1["id"]], status="blocked", assigneeAgentId="a-builder")
        self.board.open_rows.append(tl.open_row(n, "blocked", "a-builder", (tn.L1,), project=project))


class AnswerOnlyTest(OneCountCase):
    def test_the_page_opens_on_the_tab_that_counts_the_ticket_he_must_answer(self):
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertEqual(tt.tab_counts(text), {"p-p1": "1", "p-p2": "0", "planning": "0"}, path)
            self.assertEqual(current(text), ["p-p1"], path)

    def test_the_head_does_not_say_nothing_is_waiting_above_a_count_that_says_one_is(self):
        for path in ("/", "/?frame=1", "/?tab=p-p1", "/?tab=planning", "/?tab=planning&frame=1"):
            text = self.page(path=path)
            self.assertNotIn("Nothing is waiting for you", text, path)
            self.assertIn('<p class="qa-empty">No ticket carries fdr_qa_1 or fdr_qa_2.</p>', head(text), path)

    def test_the_tabs_own_sentence_is_not_drawn_beside_its_needs_your_answer_line(self):
        for path in ("/", "/?frame=1"):
            mine = panel(self.page(path=path), "p-p1")
            self.assertIn("qa-team-line", mine, path)
            self.assertNotIn("Nothing of this board project", mine, path)

    def test_of_two_tabs_with_a_ticket_he_must_answer_the_one_whose_card_has_waited_longer_opens(self):
        self.board.open_rows.append(tl.open_row(48, "blocked", "a-par", (BLOCKED_LABEL,), project="p2", updatedAt="2026-11-01T10:00:00Z"))
        self.board.issues["id-48"] = dict(self.board.open_rows[-1])
        self.again()
        text = self.page()
        self.assertEqual(tt.tab_counts(text)["p-p2"], "1")
        self.assertEqual(current(text), ["p-p2"])


class NarrowedTest(OneCountCase):
    def setUp(self):
        super().setUp()
        for row in self.board.open_rows:
            if row["identifier"] in ("ACM-46", "ACM-41"):
                row["goalId"] = "goal-1"
        self.again()

    def test_narrowed_to_its_phase_the_page_opens_on_its_tab_and_the_head_does_not_say_nothing_is_waiting(self):
        for path in ("/?phase=goal-1", "/?phase=goal-1&frame=1"):
            text = self.page(path=path)
            self.assertEqual(current(text), ["p-p1"], path)
            self.assertNotIn("Nothing in this phase is waiting for you", text, path)
            self.assertIn('<p class="qa-empty">No ticket in this phase carries fdr_qa_1 or fdr_qa_2.</p>', head(text), path)
            self.assertNotIn("Nothing of this board project in this phase", panel(text, "p-p1"), path)

    def test_narrowed_to_a_phase_with_nothing_waiting_the_sentence_is_todays(self):
        for row in self.board.open_rows:
            if row["identifier"] == "ACM-46":
                row["goalId"] = "goal-2"
        self.again()
        text = self.page(path="/?phase=goal-1")
        self.assertEqual(current(text), ["planning"])
        self.assertIn('<p class="qa-empty">%s</p>' % view.NOTHING_WAITING_PHASE, head(text))


class BothTest(OneCountCase):
    def test_a_round_ticket_decides_before_an_older_ticket_he_must_answer(self):
        self.round_ticket()
        self.again()
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertEqual(tt.tab_counts(text), {"p-p1": "1", "p-p2": "1", "planning": "0"}, path)
            self.assertEqual(current(text), ["p-p2"], path)
            self.assertNotIn("No ticket carries", head(text), path)


class NoneTest(OneCountCase):
    def test_with_nothing_waiting_anywhere_it_opens_on_planning_and_says_todays_sentence(self):
        self.board.open_rows = [one for one in self.board.open_rows if one["identifier"] != "ACM-46"]
        self.again()
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertEqual(current(text), ["planning"], path)
            self.assertIn('<p class="qa-empty">Nothing is waiting for you. No ticket carries fdr_qa_1 or fdr_qa_2.</p>', head(text), path)


class PlanningAnswerTest(OneCountCase):
    """A ticket he must answer in the Planning project, with no planning ticket of the Strategist's: the Planning tab counts it."""

    def test_it_opens_planning_and_the_head_says_only_the_labels_sentence(self):
        for row in self.board.open_rows:
            if row["identifier"] == "ACM-46":
                row["projectId"] = "pp"
        self.board.issues["id-46"]["projectId"] = "pp"
        self.again()
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertEqual(tt.tab_counts(text)["planning"], "1", path)
            self.assertEqual(current(text), ["planning"], path)
            self.assertIn('<p class="qa-empty">No ticket carries fdr_qa_1 or fdr_qa_2.</p>', head(text), path)
            self.assertNotIn("Nothing is waiting for you", text, path)
            # True as worded, and kept: the ticket is a builder's question, not a planning ticket (view.NOTHING_PLANNING).
            self.assertIn(view.NOTHING_PLANNING, panel(text, "planning"), path)


class HeldRoundTest(OneCountCase):
    """A round ticket whose press the board has not answered is not counted (its tab says 0): it does not decide where the page opens
    while a ticket he must answer is counted elsewhere, however long it has waited."""

    def test_a_held_round_ticket_does_not_open_its_tab_over_a_counted_ticket_he_must_answer(self):
        self.round_ticket(when="2026-10-01T10:00:00Z")
        self.again()
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-3", kind="complete", tab="p-p2", inplace=True)
        self.fake.run_behind()
        self.clock.forward(11)
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertIn("settling", panel(text, "p-p2"), path)
            self.assertEqual(tt.tab_counts(text), {"p-p1": "1", "p-p2": "0", "planning": "0"}, path)
            self.assertEqual(current(text), ["p-p1"], path)

    def test_a_held_round_ticket_does_not_open_its_0_tab_over_a_counted_round_ticket_either(self):
        self.board.open_rows = [one for one in self.board.open_rows if one["identifier"] != "ACM-46"]
        self.round_ticket(when="2026-10-01T10:00:00Z")
        self.round_ticket(n=4, project="p1")
        self.again()
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-3", kind="complete", tab="p-p2", inplace=True)
        self.fake.run_behind()
        self.clock.forward(11)
        for path in ("/", "/?frame=1"):
            text = self.page(path=path)
            self.assertEqual(tt.tab_counts(text), {"p-p1": "1", "p-p2": "0", "planning": "0"}, path)
            self.assertEqual(current(text), ["p-p1"], path)

    def test_with_only_a_held_round_ticket_and_nothing_counted_it_opens_as_before(self):
        self.board.open_rows = [one for one in self.board.open_rows if one["identifier"] != "ACM-46"]
        self.round_ticket(when="2026-10-01T10:00:00Z")
        self.again()
        self.board.write_lost.add("update_issue")
        self.post("/press", ticket="id-3", kind="complete", tab="p-p2", inplace=True)
        self.fake.run_behind()
        self.clock.forward(11)
        self.assertEqual(current(self.page()), ["p-p2"])          # main's rule: the held ticket's tab, as before this item


class GeneratedBoardsTest(OneCountCase):
    """The item's two rules in its own words, on generated boards (round tickets, held or not; tickets he must answer; a planning ticket;
    across App, Website and Planning; whole and narrowed): the page never opens on a tab showing 0 while another shows more, and the head
    never says nothing is waiting above a count that says something is."""

    def test_the_default_tab_and_the_heads_sentence_follow_the_numbers_the_tabs_show(self):
        seen = set()
        for seed in range(10):
            chance = random.Random(seed)
            when = lambda: "2026-11-%02dT10:00:00Z" % chance.randint(1, 28)          # noqa: E731
            self.board.rows_by_label = {"label-1": [], "label-2": [], "label-4": [tn.prow(20)] if chance.random() < 0.3 else []}
            self.board.open_rows = [tl.open_row(41, goalId="goal-1"), tl.open_row(44, "todo", None, project="p2")]
            rounds = [100 + 10 * seed + i for i in range(chance.choice([0, 1, 1, 2]))]
            for n in rounds:
                self.round_ticket(n, chance.choice(["p1", "p2"]), when())
            for i in range(chance.choice([0, 1, 1, 2])):
                self.board.open_rows.append(tl.open_row(105 + 10 * seed + i, "blocked", "a-par", (BLOCKED_LABEL,),
                                                        project=chance.choice(["p1", "p2", "pp"]), updatedAt=when()))
            for row in self.board.open_rows:
                row["goalId"] = chance.choice([None, "goal-1"])
            self.again()
            if rounds and chance.random() < 0.6:
                self.board.write_lost.add("update_issue")
                self.post("/press", ticket="id-%d" % rounds[0], kind="complete", inplace=True)
                self.fake.run_behind()
                self.board.write_lost.discard("update_issue")
                self.clock.forward(11)
            for path in ("/", "/?frame=1", "/?phase=goal-1", "/view/board"):
                text = self.client.get(path, tl.HOST).text
                counts = {tab: int(n) for tab, n in tt.tab_counts(text).items()}
                opened = current(text)
                self.assertEqual(len(opened), 1, (seed, path))
                if any(counts.values()):
                    self.assertGreater(counts[opened[0]], 0, (seed, path, counts))
                    self.assertNotRegex(text, r"Nothing (in this phase )?is waiting for you", (seed, path, counts))
                seen.add((any(counts.values()), "settling" in text, counts[opened[0]] < max(counts.values())))
        # the generator reaches what it is for: something counted and nothing, a held press, and a tab that shows more than the one opened
        self.assertEqual({one[0] for one in seen}, {True, False})
        self.assertTrue(any(one[1] for one in seen) and any(one[2] for one in seen))
