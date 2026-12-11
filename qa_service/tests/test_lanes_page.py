"""W-J5: the six-lane board's cards (qa/lanes_page.py), decided from the lanes' kept read (W-J4) and today's sections. Pure: no request,
no file, no clock. Every value is made up."""
import unittest

import helpers  # noqa: F401  (puts the service on the path)

from qa import lanes, lanes_page
from qa.lanes import ACCEPTANCE, BLOCKED, IN_PROGRESS, IN_REVIEW, NOT_STARTED, QA
from qa.pressed import RunsRead
from qa.planning import PlanningTicket
from qa.waiting import Ticket

NOW = 1_800_000_000.0
HOUR = 3600.0
TAB = "p-p1"


def kept(identifier, lane, *, labels=(), status="in_progress", holder="FW_Parallel_Developer", blockers=0, blocker="", run_active=False,
         run_seen_at=None, waited_from=NOW - 2 * HOUR, at_least=True, tab=TAB, started=None, title=None, child=None):
    n = identifier.split("-")[1]
    return lanes.OpenTicket(id="id-" + identifier, identifier=identifier, title=title or "Ticket " + n, project_id="p1", status=status,
                            assignee_id="a-" + holder if holder else "", holder=holder, labels=tuple(labels), blockers=blockers,
                            blocker=blocker, goal="", run_active=run_active, run_seen_at=run_seen_at, lane=lane,
                            lane_since=waited_from, lane_updated=None, waited_from=waited_from, at_least=at_least, tab=tab,
                            started=started, child=child)


def acts(identifier, kind="waiting", button=None, press=None, may_press=True, drafts=(), carried=(), tab=TAB):
    return {"key": "t-" + identifier, "kind": kind, "tab": tab, "identifier": identifier, "ticket_id": "id-" + identifier,
            "button": button, "press": press, "may_press": may_press, "drafts": list(drafts), "carried": list(carried), "held": [],
            "said": ""}


def waiting(identifier, round_, since=NOW - 3 * HOUR, pressed_only=False, press=None, may_press=True, drafts=(), **ticket):
    button = None if pressed_only else {"1": {"kind": "complete", "label": "QA complete"}, "2": {"kind": "accept", "label": "Accept"},
                                         "start": {"kind": "start", "label": "Start"}}[round_]
    return {"ticket": Ticket(id="id-" + identifier, identifier=identifier, title="Waiting " + identifier, round=round_,
                             project_id="p1", **ticket),
            "acts": acts(identifier, button=button, press=press, may_press=may_press, drafts=drafts), "tab": TAB, "waited": "3 hours",
            "since": since, "pressed_only": pressed_only}


def planning(identifier, since=NOW - 4 * HOUR):
    return {"ticket": PlanningTicket(id="id-" + identifier, identifier=identifier, title="Plan " + identifier, since=since,
                                     strategist_last="Which one?\n\nMore."),
            "acts": acts(identifier, kind="planning", button={"kind": "write", "label": "Write the ticket"}, tab="planning"),
            "tab": "planning", "waited": "4 hours", "pressed_only": False}


def kept_read(*tickets, full=False, came=None, unreadable=0):
    return lanes.Kept(company="acme", tickets=tuple(tickets), came=len(tickets) if came is None else came, full=full, unreadable=unreadable)


def board_of(entries=(), read=None, runs=None, presses=None, tab=TAB):
    found = lanes_page.boards(entries, read, read_at=NOW, runs=runs, now=NOW, presses=presses or {})
    return found.get(tab) or lanes_page.empty_board(read)          # a tab with no card: every lane, empty


def card(board, identifier):
    found = [one for lane in board["lanes"] for one in lane["cards"] if one["identifier"] == identifier]
    assert len(found) == 1, (identifier, found)
    return found[0]


def lane_of_card(board, identifier):
    return [lane["lane"] for lane in board["lanes"] if any(one["identifier"] == identifier for one in lane["cards"])]


class LanesAndCardsTest(unittest.TestCase):
    """Each kind of ticket of the try harness's layer (W-J3) and today's sections: its lane, what its card says, and its button."""

    def setUp(self):
        self.read = kept_read(
            kept("ACM-401", IN_PROGRESS, status="todo", started=False),                                     # not picked up
            kept("ACM-402", IN_PROGRESS, run_active=True, run_seen_at=NOW, started=True),                   # a run on it now
            kept("ACM-403", IN_PROGRESS, holder="FW_Orchestrator", run_seen_at=NOW - 8 * HOUR, started=True,
                 waited_from=NOW - 9 * HOUR),                                                               # slow
            kept("ACM-404", IN_PROGRESS, holder="", started=True),                                          # nobody
            kept("ACM-405", IN_PROGRESS, status="backlog", holder="FW_Strategist"),                          # another agent
            kept("ACM-406", IN_REVIEW, status="in_review", holder="FW_Refactor_Developer"),
            kept("ACM-407", ACCEPTANCE, status="in_review", holder="FW_Paperclip_Lead"),                    # the Lead's, no label
            kept("ACM-408", IN_PROGRESS, status="blocked"),                                                 # stopped
            kept("ACM-409", BLOCKED, status="blocked", holder="FW_Orchestrator", blockers=1, blocker="ACM-401"),
            kept("ACM-415", BLOCKED, status="blocked", labels=("fdr_blocked",), blockers=1, blocker="ACM-402"),
            kept("ACM-420", ACCEPTANCE, status="in_review", labels=("lead_review",), holder="FW_Paperclip_Lead"),
            kept("ACM-421", ACCEPTANCE, status="blocked", labels=("fdr_qa_1", "fdr_qa_2"), holder="FW_Developer"),
            kept("ACM-1", QA, status="blocked", labels=("fdr_qa_1",), holder="FW_Developer"),
        )
        self.entries = [waiting("ACM-1", "1", what_to_try="## What to try\n\nOpen the **film** page.\nThen more.")]
        self.board = board_of(self.entries, self.read)

    def test_every_ticket_is_in_exactly_one_lane_as_lane_of_gives(self):
        for ticket in self.read.tickets:
            with self.subTest(ticket.identifier):
                self.assertEqual(lane_of_card(self.board, ticket.identifier), [ticket.lane])
        self.assertEqual([lane["lane"] for lane in self.board["lanes"]], list(lanes.LANES))

    def test_not_picked_up_only_when_the_board_and_the_service_agree(self):
        self.assertIn("Not picked up", card(self.board, "ACM-401")["chips"])
        for name in ("ACM-402", "ACM-403", "ACM-404", "ACM-405"):
            self.assertNotIn("Not picked up", card(self.board, name)["chips"], name)    # started, or not known (no startedAt)
        other = board_of((), kept_read(kept("ACM-409", BLOCKED, status="blocked", started=False, blockers=1, blocker="ACM-1"),
                                       kept("ACM-407", ACCEPTANCE, holder="FW_Paperclip_Lead", started=False)))
        for name in ("ACM-409", "ACM-407"):
            self.assertNotIn("Not picked up", card(other, name)["chips"], name)          # said of an In progress card only
        seen = board_of((), kept_read(kept("ACM-401", IN_PROGRESS, status="todo", started=False, run_seen_at=NOW - HOUR)))
        self.assertNotIn("Not picked up", card(seen, "ACM-401")["chips"])               # this service saw a run on it
        runs = RunsRead(({"id": "r1", "issueId": "id-ACM-401", "status": "running", "startedAt": "2027-01-15T07:00:00Z"},))
        ran = board_of((), kept_read(kept("ACM-401", IN_PROGRESS, status="todo", started=False)), runs=runs)
        self.assertNotIn("Not picked up", card(ran, "ACM-401")["chips"])                # the runs read names it

    def test_slow_only_from_a_run_known_and_no_run_now(self):
        slow = card(self.board, "ACM-403")
        self.assertIn("Slow", slow["chips"])
        self.assertIn("No run seen on it for 8 hours.", slow["lines"])
        for name in ("ACM-401", "ACM-402", "ACM-404", "ACM-405"):
            self.assertNotIn("Slow", card(self.board, name)["chips"], name)              # no run known, or one active: nothing said
        five = board_of((), kept_read(kept("ACM-403", IN_PROGRESS, run_seen_at=NOW - 5 * HOUR)))
        self.assertNotIn("Slow", card(five, "ACM-403")["chips"])
        runs = RunsRead(({"id": "r1", "issueId": "id-ACM-404", "status": "succeeded", "startedAt": "2027-01-14T20:00:00Z",
                          "finishedAt": "2027-01-14T21:00:00Z", "createdAt": "2027-01-14T20:00:00Z"},))
        by_runs = board_of((), kept_read(kept("ACM-404", IN_PROGRESS, holder="", waited_from=NOW - 9 * HOUR)), runs=runs)
        self.assertEqual(lanes_page.SLOW_AFTER_S, 6 * HOUR)
        ended = NOW - (lanes_page.parse_time("2027-01-14T21:00:00Z") or 0)
        self.assertEqual("Slow" in card(by_runs, "ACM-404")["chips"], ended > 6 * HOUR)
        # the spec: "In progress six hours with no run". A ticket that came to this lane an hour ago (back from QA) is not slow yet,
        # however long ago its last run was; once it has been here six hours it is.
        back = board_of((), kept_read(kept("ACM-403", IN_PROGRESS, run_seen_at=NOW - 2 * 24 * HOUR, waited_from=NOW - HOUR)))
        self.assertNotIn("Slow", card(back, "ACM-403")["chips"])
        self.assertEqual(card(back, "ACM-403")["board_link"], "")
        stayed = board_of((), kept_read(kept("ACM-403", IN_PROGRESS, run_seen_at=NOW - 2 * 24 * HOUR, waited_from=NOW - 6 * HOUR)))
        self.assertIn("No run seen on it for 2 days.", card(stayed, "ACM-403")["lines"])
        in_review = board_of((), kept_read(kept("ACM-406", IN_REVIEW, holder="FW_Refactor_Developer", run_seen_at=NOW - 9 * HOUR,
                                                waited_from=NOW - 9 * HOUR)))
        self.assertNotIn("Slow", card(in_review, "ACM-406")["chips"])                    # slow is an In progress card's
        # a run the runs read has as running (since long ago) is a run now, though no read of the list saw one active
        running = RunsRead(({"id": "r2", "issueId": "id-ACM-403", "status": "running", "startedAt": "2027-01-14T20:00:00Z"},))
        on_it = board_of((), kept_read(kept("ACM-403", IN_PROGRESS, waited_from=NOW - 9 * HOUR)), runs=running)
        self.assertNotIn("Slow", card(on_it, "ACM-403")["chips"])
        self.assertEqual(card(on_it, "ACM-403")["holder"]["doing"], "a run is on it now")

    def test_a_card_with_no_section_says_where_its_link_leads(self):
        # The spec's owner, 2026-12-10: no panel is promised; Ask the team and Open to answer proper are W-J12's.
        self.assertEqual(card(self.board, "ACM-415")["board_link"], "Answer on the board")      # fdr_blocked, not a planning ticket
        self.assertEqual(card(self.board, "ACM-403")["board_link"], "Open on the board")        # slow, where Ask the team would be
        for name in ("ACM-401", "ACM-402", "ACM-409", "ACM-406", "ACM-1"):
            self.assertEqual(card(self.board, name)["board_link"], "", name)
        planned = board_of([planning("ACM-20")], kept_read(), tab="planning")
        self.assertEqual(card(planned, "ACM-20")["board_link"], "")                              # a planning ticket opens its section

    def test_stopped_is_said_plainly(self):
        stopped = card(self.board, "ACM-408")
        self.assertIn("Stopped", stopped["chips"])
        self.assertIn("Blocked, with no label and no ticket it waits on: nothing will start it by itself.", stopped["lines"])

    def test_a_card_waiting_on_a_link_names_it_where_it_stands_and_that_it_starts_by_itself(self):
        waits = card(self.board, "ACM-409")["waits"]
        self.assertEqual(waits["on"], "ACM-401")
        self.assertEqual(waits["stands"], "In progress, held by Parallel Developer.")
        self.assertEqual(waits["starts"], "It starts by itself when that one closes.")
        self.assertIsNone(card(self.board, "ACM-415")["waits"])               # a label wins: it waits for him, not for the link
        unknown = board_of((), kept_read(kept("ACM-409", BLOCKED, status="blocked", blockers=2, blocker="ACM-999")))
        self.assertEqual(card(unknown, "ACM-409")["waits"]["stands"], "Where it stands is not in the open tickets read.")
        self.assertEqual(card(unknown, "ACM-409")["waits"]["more"], 1)
        nameless = board_of((), kept_read(kept("ACM-409", BLOCKED, status="blocked", blockers=1, blocker="")))
        self.assertEqual(card(nameless, "ACM-409")["waits"]["on"], "another ticket")

    def test_holders_are_named_on_the_team_lanes(self):
        self.assertEqual(card(self.board, "ACM-404")["holder"]["name"], "Held by nobody")
        self.assertEqual(card(self.board, "ACM-405")["holder"]["name"], "Strategist")
        self.assertEqual(card(self.board, "ACM-402")["holder"], {"name": "Parallel Developer", "mono": "PD", "doing": "a run is on it now",
                                                                 "since": "in this lane at least 2 hours"})
        self.assertEqual(card(self.board, "ACM-406")["holder"]["mono"], "RD")
        self.assertEqual(card(self.board, "ACM-420")["holder"]["name"], "Paperclip Lead")       # an accepted one names who closes it
        self.assertIsNone(card(self.board, "ACM-1")["holder"])               # his lanes name no holder

    def test_two_lane_labels_are_said_in_words(self):
        self.assertIn("It carries two lane labels, fdr_qa_2 and fdr_qa_1, which it should not; it is shown in Acceptance.",
                      card(self.board, "ACM-421")["lines"])

    def test_accepted_and_the_leads_are_shown_and_not_counted(self):
        for name in ("ACM-420", "ACM-407"):
            self.assertIn("Accepted", card(self.board, name)["chips"])
            self.assertIn("Not counted", card(self.board, name)["chips"])
            self.assertFalse(card(self.board, name)["counted"])
        self.assertTrue(card(self.board, "ACM-421")["counted"])               # fdr_qa_2 first: it waits for his Accept
        self.assertTrue(card(self.board, "ACM-415")["counted"])
        self.assertIn("Needs your answer", card(self.board, "ACM-415")["chips"])
        self.assertFalse(card(self.board, "ACM-409")["counted"])               # waits on a ticket, not on him

    def test_the_head_counts_what_waits_for_him_by_lane(self):
        self.assertEqual(self.board["count"], 3)                               # ACM-415, ACM-1, ACM-421
        self.assertEqual(self.board["parts"], ["1 to answer", "1 to try", "1 to accept"])
        self.assertEqual([lane["count"] for lane in self.board["lanes"]], [0, 2, 6, 1, 1, 3])

    def test_a_section_gives_its_card_the_section_and_what_to_try(self):
        found = card(self.board, "ACM-1")
        self.assertTrue(found["section"])
        self.assertEqual(found["lines"], ["Open the film page."])
        self.assertIs(found["acts"], self.entries[0]["acts"])
        self.assertEqual(found["waited"], "waiting 3 hours")
        self.assertFalse(card(self.board, "ACM-401")["section"])
        self.assertIsNone(card(self.board, "ACM-401")["acts"])

    def test_a_section_the_open_list_does_not_hold_is_drawn_in_its_rounds_lane(self):
        entries = [waiting("ACM-2", "2"), waiting("ACM-3", "start", blockers=1, blocker="ACM-9"), planning("ACM-20")]
        board = board_of(entries, kept_read())
        self.assertEqual(lane_of_card(board, "ACM-2"), [ACCEPTANCE])
        self.assertEqual(lane_of_card(board, "ACM-3"), [NOT_STARTED])
        self.assertEqual(card(board, "ACM-3")["waits"]["starts"], "Once started, it begins by itself when that one closes.")
        planned = board_of(entries, kept_read(), tab="planning")
        self.assertEqual(lane_of_card(planned, "ACM-20"), [BLOCKED])
        self.assertEqual(card(planned, "ACM-20")["lines"], ["The Strategist asks: Which one?"])
        self.assertEqual(board_of(entries, None)["count"], 2)                 # the open list not read: today's sections still are cards

    def test_a_waiting_section_is_in_its_rounds_lane_whatever_the_open_list_says(self):
        board = board_of([waiting("ACM-1", "1")], kept_read(kept("ACM-1", IN_PROGRESS)))
        self.assertEqual(lane_of_card(board, "ACM-1"), [QA])

    def test_a_held_press_is_not_counted_and_is_said(self):
        held = {"first_line": "Accept", "unconfirmed": True, "by": "alice", "when": "2027-01-15 07:00 UTC", "mine": True, "notes": 0,
                "known": ""}
        board = board_of([waiting("ACM-2", "2", press=held), waiting("ACM-1", "1"), waiting("ACM-3", "1")], kept_read())
        self.assertEqual(board["count"], 2)
        self.assertEqual(board["settling"], 1)
        self.assertIn("Not counted", card(board, "ACM-2")["chips"])

    def test_a_cards_mark_moves_with_what_it_says_of_the_ticket_and_never_with_the_clock_or_another_tickets_rank(self):
        # What the page goes by to say "1 ticket changed." where the lanes are shown: the card's own content, whatever its lane.
        def mark(read, identifier, at=NOW, entries=()):
            found = lanes_page.boards(entries, read, read_at=at, runs=None, now=at, presses={})[TAB]
            return card(found, identifier)["mark"]
        slow = dict(holder="FW_Orchestrator", run_seen_at=NOW - 8 * HOUR, waited_from=NOW - 9 * HOUR)
        base = mark(kept_read(kept("ACM-403", IN_PROGRESS, **slow)), "ACM-403")
        self.assertRegex(base, r"^[0-9a-f]{8,}$")
        self.assertNotEqual(mark(kept_read(kept("ACM-403", IN_PROGRESS, title="Another title", **slow)), "ACM-403"), base)
        self.assertNotEqual(mark(kept_read(kept("ACM-403", IN_PROGRESS, **dict(slow, holder="FW_Developer"))), "ACM-403"), base)
        self.assertEqual(mark(kept_read(kept("ACM-403", IN_PROGRESS, **slow)), "ACM-403", at=NOW + 3 * HOUR), base)       # "for 11 hours", "waiting 12 hours"
        one = mark(None, "ACM-1", entries=[waiting("ACM-1", "1")])
        self.assertEqual(mark(None, "ACM-1", entries=[waiting("ACM-1", "1"), waiting("ACM-3", "1", since=NOW - 9 * HOUR)]), one)   # "Longest wait" went to another
        held = {"first_line": "QA complete", "unconfirmed": True, "by": "alice", "when": "2027-01-15 07:00 UTC", "mine": True, "notes": 0, "known": ""}
        self.assertNotEqual(mark(None, "ACM-1", entries=[waiting("ACM-1", "1", press=held)]), one)

    def test_a_not_started_card_waiting_on_a_link_says_once_started_only_until_its_start_stands(self):
        # W-J14 refactor pass: Start pressed with the blocker open, the lists not read again yet: the card is still in Not started.
        press = {"first_line": "Start", "unconfirmed": False, "by": "alice", "when": "2027-01-15 07:00 UTC", "mine": True, "notes": 0, "known": ""}

        def starts(press):
            board = board_of([waiting("ACM-3", "start", blockers=1, blocker="ACM-9", press=press)], kept_read())
            self.assertEqual(lane_of_card(board, "ACM-3"), [NOT_STARTED])
            return card(board, "ACM-3")["waits"]["starts"]
        self.assertEqual(starts(None), "Once started, it begins by itself when that one closes.")
        self.assertEqual(starts(dict(press, unconfirmed=True)), "Once started, it begins by itself when that one closes.")    # not known to have landed
        self.assertEqual(starts(press), "It starts by itself when that one closes.")

    def test_a_pressed_ticket_that_left_the_lists_is_in_its_new_lane(self):
        done = {"first_line": "QA complete", "unconfirmed": False, "by": "alice", "when": "2027-01-15 07:00 UTC", "mine": True, "notes": 0,
                "known": ""}
        board = board_of([waiting("ACM-6", "1", pressed_only=True, press=done)],
                         kept_read(kept("ACM-6", IN_REVIEW, holder="FW_Refactor_Developer")))
        self.assertEqual(lane_of_card(board, "ACM-6"), [IN_REVIEW])
        self.assertTrue(card(board, "ACM-6")["section"])
        self.assertFalse(card(board, "ACM-6")["counted"])
        # its section's block says the press; the card does not say it a second time in its lines
        record = {"id-ACM-6": {"first_line": "QA complete", "by": "alice", "when": "2027-01-15 07:00 UTC"}}
        again = board_of([waiting("ACM-6", "1", pressed_only=True, press=done)], kept_read(kept("ACM-6", IN_REVIEW)), presses=record)
        self.assertEqual([line for line in card(again, "ACM-6")["lines"] if "pressed by" in line], [])
        alone = board_of([], kept_read(kept("ACM-6", IN_REVIEW)), presses=record)
        self.assertIn("QA complete was pressed by alice on 2027-01-15 07:00 UTC.", card(alone, "ACM-6")["lines"])
        gone = board_of([waiting("ACM-6", "1", pressed_only=True, press=done)], kept_read())
        self.assertEqual(lane_of_card(gone, "ACM-6"), [QA])
        self.assertFalse(card(gone, "ACM-6")["counted"])

    def test_the_longest_wait_and_the_order(self):
        board = board_of([waiting("ACM-1", "1", since=NOW - HOUR), waiting("ACM-5", "1", since=NOW - 5 * HOUR)], kept_read())
        qa = [lane for lane in board["lanes"] if lane["lane"] == QA][0]
        self.assertEqual([one["identifier"] for one in qa["cards"]], ["ACM-5", "ACM-1"])
        self.assertIn("Longest wait", card(board, "ACM-5")["chips"])
        self.assertNotIn("Longest wait", card(board, "ACM-1")["chips"])
        alone = board_of([waiting("ACM-1", "1")], kept_read())
        self.assertNotIn("Longest wait", card(alone, "ACM-1")["chips"])

    def test_an_empty_lane_keeps_its_place(self):
        board = board_of([], kept_read())
        self.assertEqual([lane["lane"] for lane in board["lanes"]], list(lanes.LANES))
        self.assertEqual(board["count"], 0)

    def test_a_list_that_came_back_full_and_rows_dropped_are_said(self):
        board = board_of([], kept_read(kept("ACM-401", IN_PROGRESS), full=True, came=500, unreadable=2))
        self.assertIn("The board's list of open tickets came back full (500 tickets): it may hold more than the lanes show.",
                      board["notes"])
        self.assertIn("2 tickets from the board could not be read.", board["notes"])
        self.assertIn(lanes_page.NOT_READ, board_of([], None)["notes"])

    def test_tabs_and_their_counts(self):
        read = kept_read(kept("ACM-401", IN_PROGRESS), kept("ACM-430", IN_PROGRESS, tab="p-p2"), kept("ACM-1", QA, labels=("fdr_qa_1",)))
        found = lanes_page.boards([waiting("ACM-1", "1")], read, read_at=NOW, runs=None, now=NOW, presses={})
        self.assertEqual({tab: board["count"] for tab, board in found.items()}, {TAB: 1, "p-p2": 0})


def lane_named(board, which):
    return [one for one in board["lanes"] if one["lane"] == which][0]


class ClosingLinesTest(unittest.TestCase):
    """A lane's closing line is said only when it is true of the cards in it, with counts in words (fix-1)."""
    def board(self, entries=(), *tickets):
        return board_of(entries, kept_read(*tickets))

    def test_an_empty_lane_has_no_closing_line(self):
        board = self.board()
        self.assertEqual([one["closing"] for one in board["lanes"]], [""] * 6)

    def test_blocked_counts_what_waits_for_him_and_what_waits_on_another_ticket(self):
        answer = kept("ACM-415", BLOCKED, labels=("fdr_blocked",), status="blocked", blockers=1, blocker="ACM-402")
        link = kept("ACM-409", BLOCKED, status="blocked", blockers=1, blocker="ACM-401")
        link2 = kept("ACM-410", BLOCKED, status="blocked", blockers=1, blocker="ACM-401")
        stopped = kept("ACM-408", BLOCKED, status="blocked")
        self.assertEqual(lane_named(self.board((), answer, link, link2), BLOCKED)["closing"],
                         "One waits for your answer. The others wait for another ticket and start by themselves.")
        self.assertEqual(lane_named(self.board((), answer, link), BLOCKED)["closing"],
                         "One waits for your answer. The other waits for another ticket and starts by itself.")
        self.assertEqual(lane_named(self.board((), answer), BLOCKED)["closing"], "One waits for your answer.")
        self.assertEqual(lane_named(self.board((), link, link2), BLOCKED)["closing"], "Two wait for another ticket and start by themselves.")
        # one stopped beside them: "the others" would not be true of it, so each part is counted on its own
        self.assertEqual(lane_named(self.board((), answer, link, stopped), BLOCKED)["closing"],
                         "One waits for your answer. One waits for another ticket and starts by itself.")
        self.assertEqual(lane_named(self.board((), stopped), BLOCKED)["closing"], "")

    def test_in_review_and_not_started_only_with_a_card(self):
        board = self.board((), kept("ACM-406", IN_REVIEW, holder="FW_Refactor_Developer"))
        self.assertEqual(lane_named(board, IN_REVIEW)["closing"], "Code review and clean-up after your QA. Each comes to Acceptance next.")
        self.assertEqual(lane_named(board, NOT_STARTED)["closing"], "")
        started = board_of([waiting("ACM-60", "start")], kept_read())
        self.assertEqual(lane_named(started, NOT_STARTED)["closing"], "Nothing here is built until you press Start.")

    def test_counts_in_words(self):
        self.assertEqual([lanes_page.in_words(n) for n in (1, 2, 12, 13)], ["One", "Two", "Twelve", "13"])


class BoardPrintTest(unittest.TestCase):
    """A board's print (fresh.board_print), which the version holds: it moves for what a card or the head says, never for a card's
    block of notes and buttons (the unit's own: a sentence said once in it must not move the version, or the page draws without end),
    and an age alone moves only its second half."""

    def prints(self, **changed):
        from qa import fresh
        entry = waiting("ACM-1", "1")
        entry["acts"] = dict(entry["acts"], said=changed.pop("said", ""))
        entry["waited"] = changed.pop("waited", "3 hours")
        read = kept_read(kept("ACM-401", IN_PROGRESS, status="todo", started=changed.pop("started", None)),
                         unreadable=changed.pop("unreadable", 0))
        extra = [waiting("ACM-2", "2")] if changed.pop("more", False) else []
        return fresh.board_print(board_of([entry] + extra, read)).split(".")

    def test_what_moves_it(self):
        base = self.prints()
        self.assertEqual(self.prints(said="QA complete posted on ACM-1."), base)             # the block's sentence: not the board's
        self.assertNotEqual(self.prints(started=False)[0], base[0])                           # a chip and a line (Not picked up)
        self.assertNotEqual(self.prints(unreadable=2)[0], base[0])                            # what is said of the open list
        self.assertNotEqual(self.prints(more=True)[0], base[0])                               # the head's number and sentence
        aged = self.prints(waited="4 hours")
        self.assertEqual(aged[0], base[0])                                                    # an age alone: the first half stays
        self.assertNotEqual(aged[1], base[1])


class CardPartTest(unittest.TestCase):
    """The card's press or opener (_card_act.html), from the section's block: a press from the card only when it would send nothing he
    has not seen (no kept draft, no note carried over, none held), only Start and Accept, and never for one who may not press."""

    def part(self, kind="accept", **changed):
        from qa import pages
        block = dict(acts("ACM-2", button={"kind": kind, "label": kind.capitalize()}), **changed)
        return pages.render("_card_act.html", acts=block, qa={"suffix": "", "framed": False})

    def test_which_control(self):
        note = [{"id": 1, "body": "a note"}]
        for changed, button, words in (
                ({}, True, "Accept"), ({"may_press": False}, False, ">Open<"), ({"drafts": note}, False, "Open to accept"),
                ({"carried": note}, False, "Open to accept"), ({"held": note}, False, "Open to accept")):
            with self.subTest(changed):
                drawn = self.part(**changed)
                self.assertEqual("<button" in drawn, button)
                self.assertEqual('form="qa-form-t-ACM-2" formaction="/press" name="kind" value="accept"' in drawn, button)
                self.assertIn(words, drawn)
        self.assertIn('value="start"', self.part("start"))
        self.assertIn("Open to start", self.part("start", drafts=note))
        for kind, words in (("complete", "Open to try"), ("write", "Open to answer"), ("cut", "Open to answer")):
            self.assertNotIn("<button", self.part(kind))                      # never pressed from a card
            self.assertIn(words, self.part(kind))


class NotStartedTest(unittest.TestCase):
    """W-J14: a Not started ticket waits for his Start and is counted "to start". One whose section (and so its Start button) has not been
    read yet (a fresh ticket the open list has before the lists) says so in one line, and is counted with the others."""

    def test_they_wait_for_his_start_and_are_counted(self):
        read = kept_read(kept("ACM-60", NOT_STARTED, labels=("fdr_start",), status="todo"),
                         kept("ACM-61", NOT_STARTED, labels=("fdr_start",), status="blocked", blockers=1, blocker="ACM-1"),
                         kept("ACM-1", QA, labels=("fdr_qa_1",), status="blocked"))
        entries = [waiting("ACM-1", "1"), waiting("ACM-60", "start"), waiting("ACM-61", "start", blockers=1, blocker="ACM-1")]
        on = lanes_page.boards(entries, read, read_at=NOW, runs=None, now=NOW, presses={})[TAB]
        self.assertEqual((on["count"], on["parts"]), (3, ["2 to start", "1 to try"]))
        not_started = [one for one in on["lanes"] if one["lane"] == NOT_STARTED][0]
        self.assertEqual(not_started["fills"], (("label", "fdr_start"), ("text", "until you press Start")))
        self.assertEqual(not_started["closing"], "Nothing here is built until you press Start.")

    def test_a_card_whose_start_is_not_read_yet_says_so_and_is_counted_to_start(self):
        read = kept_read(kept("ACM-60", NOT_STARTED, labels=("fdr_start",), status="todo"),
                         kept("ACM-61", NOT_STARTED, labels=("fdr_start",), status="todo"))
        unread = lanes_page.boards([waiting("ACM-61", "start")], read, read_at=NOW, runs=None, now=NOW, presses={})[TAB]
        self.assertEqual((unread["count"], unread["parts"]), (2, ["2 to start"]))
        self.assertEqual(card(unread, "ACM-60")["lines"], [lanes_page.START_NOT_READ])
        self.assertTrue(card(unread, "ACM-60")["counted"])
        self.assertIsNone(card(unread, "ACM-60")["acts"])
        self.assertTrue(card(unread, "ACM-61")["counted"])
        self.assertEqual(card(unread, "ACM-61")["lines"], [])
        only = lanes_page.boards([], kept_read(kept("ACM-60", NOT_STARTED, labels=("fdr_start",), status="todo")), read_at=NOW,
                                 runs=None, now=NOW, presses={})[TAB]
        self.assertEqual((only["count"], only["parts"]), (1, ["1 to start"]))



class StartedFromTheRowTest(unittest.TestCase):
    """The row's `startedAt`, kept as whether it is set (None: the row does not carry the key). A body kept before the field reads it as None."""

    def test_kept_from_the_row(self):
        rows = [{"id": "id-1", "identifier": "ACM-1", "title": "T", "status": "todo", "startedAt": None, "projectId": "p1"},
                {"id": "id-2", "identifier": "ACM-2", "title": "T", "status": "todo", "startedAt": "2027-01-15T06:00:00Z", "projectId": "p1"},
                {"id": "id-3", "identifier": "ACM-3", "title": "T", "status": "todo", "projectId": "p1"}]
        found = lanes.read(rows, (), company="acme", prefix="ACM", planning_project_id="pp", agents={}, previous=None, began=NOW,
                           waiting={}, goals=(), goals_problem="", projects={"p1": "App"})
        self.assertEqual([one.started for one in found.tickets], [False, True, None])
        again = lanes.Kept.from_json(found.to_json())
        self.assertEqual([one.started for one in again.tickets], [False, True, None])
        body = found.to_json().replace(', "started": false', "").replace(', "started": true', "").replace(', "started": null', "")
        self.assertNotIn("started", body)
        self.assertEqual([one.started for one in lanes.Kept.from_json(body).tickets], [None, None, None])

    def test_a_ticket_that_fell_off_a_full_list_keeps_it_and_is_never_drawn(self):
        rows = [{"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "T", "status": "todo", "startedAt": None, "projectId": "p1"}
                for n in (1, 2)]
        first = lanes.read(rows, (), company="acme", prefix="ACM", planning_project_id="pp", agents={}, previous=None, began=NOW,
                           waiting={}, goals=(), goals_problem="", projects={"p1": "App"})
        full = lanes.read(rows[:1], (), company="acme", prefix="ACM", planning_project_id="pp", agents={}, previous=first, began=NOW + 60,
                          waiting={}, goals=(), goals_problem="", projects={"p1": "App"}, limit=1)
        self.assertEqual([(one.identifier, one.started) for one in full.absent], [("ACM-2", False)])
        again = lanes.Kept.from_json(full.to_json())
        self.assertEqual([(one.identifier, one.started) for one in again.absent], [("ACM-2", False)])
        old = full.to_json().replace(', "started": false', "")
        self.assertEqual([one.started for one in lanes.Kept.from_json(old).absent], [None])
        drawn = lanes_page.boards((), again, read_at=NOW, runs=None, now=NOW, presses={})
        identifiers = [card["identifier"] for board in drawn.values() for lane in board["lanes"] for card in lane["cards"]]
        self.assertEqual(identifiers, ["ACM-1"])                     # what fell off the list is remembered, never drawn or counted


if __name__ == "__main__":
    unittest.main()
