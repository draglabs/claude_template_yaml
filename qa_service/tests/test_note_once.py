"""W-J17: a typed note is sent once. A note typed in Notify the team's box whose text equals one this service posted, or holds as may
have been sent, on that ticket in the last minute (fresh.NOTE_ONCE_S) is refused: nothing is posted, nothing new is saved, and the answer
says so with when. Decided inside the claim on the send (one transaction), so ten posts at once make one comment. Through the WSGI app
against the fake board; every value is made up. The ten-at-once tests hold the first comment's write open on an Event (bounded waits)
while the other nine are answered."""
import sqlite3
import threading

import test_archive as ta
import test_notes_presses as tn
import test_team_round_http as tt
from qa import fresh, presses
from qa.handlers import notes

WAIT_S = 10
TEXT = "Please look at the login page again."


def comments_made(board):
    return [one for one in board.writes if one["call"] == "add_comment"]


class Burst:
    """`count` posts from `post` (a function of no argument). The first comment's write is held on the board until every other post has
    been answered, then let go. `staggered`: the other posts are made once the first is inside that write (its drafts claimed), as a
    second tab or a replay at that moment would be; else all start together. Returns the answers in the order they came."""

    def __init__(self, board, write="add_comment"):
        self.board, self.gate, self.inside, self.lock, self.first = board, threading.Event(), threading.Event(), threading.Lock(), []
        self.write = write

    def _hold(self, call):
        with self.lock:
            mine = call == self.write and not self.first
            if mine:
                self.first.append(call)
        if mine:
            self.inside.set()
            self.gate.wait(WAIT_S)

    def run(self, post, count, staggered=True):
        self.board.on_write = self._hold
        answers, errors, done = [], [], threading.Semaphore(0)

        def one():
            try:
                answers.append(post())
            except BaseException as error:          # said by the test, never lost in a thread
                errors.append(error)
            finally:
                done.release()
        threads = [threading.Thread(target=one) for _ in range(count)]
        threads[0].start()
        if staggered:
            self.inside.wait(WAIT_S)
        for thread in threads[1:]:
            thread.start()
        for _ in range(count - 1):
            if not done.acquire(timeout=WAIT_S):
                break
        self.gate.set()
        for thread in threads:
            thread.join(WAIT_S)
        self.board.on_write = None
        if errors:
            raise errors[0]
        return answers


class Case(tn.Case):
    def setUp(self):
        super().setUp()
        self.page()
        self.board.calls.clear()

    def notify(self, note=TEXT, client=None, token=None, **kw):
        return self.post("/notify", client=client, token=token, ticket="id-1", round="1", note=note, inplace=True, **kw).text


class TenAtOnceTest(Case):
    def test_ten_posts_of_one_typed_note_make_one_comment_and_nine_say_it_is_on_its_way(self):
        token = self.token()
        answers = Burst(self.board).run(lambda: self.notify(token=token), 10)
        self.assertEqual(len(answers), 10)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(sum("Sent 1 note on ACM-1" in one for one in answers), 1)
        refused = [one for one in answers if "This note is on its way to ACM-1" in one]
        self.assertEqual(len(refused), 9, answers)
        self.assertIn("so it was not sent again and nothing new was saved.", refused[0])
        self.assertEqual(self.drafts(), [])               # no copy left behind to go later

    def test_started_together_every_refusal_says_the_same(self):
        token = self.token()
        answers = Burst(self.board).run(lambda: self.notify(token=token), 10, staggered=False)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(sum("This note is on its way to ACM-1" in one for one in answers), 9, answers)
        self.assertEqual(self.drafts(), [])


class ReplayTest(Case):
    def test_a_replayed_form_is_refused_and_says_when(self):
        token = self.token()
        self.assertIn("Sent 1 note on ACM-1", self.notify(token=token))
        self.clock.forward(12)
        again = self.notify(token=token)
        self.assertIn("This note was already sent to ACM-1 12 seconds ago, so it was not sent again and nothing new was saved.", again)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(self.drafts(), [])

    def test_the_minute_counts_from_the_boards_answer(self):
        self.board.on_write = lambda call: self.clock.forward(4)           # the board took four seconds over it
        self.notify()
        self.board.on_write = None
        self.assertIn("This note was already sent to ACM-1 0 seconds ago", self.notify())

    def test_the_text_is_compared_as_it_would_be_posted(self):
        self.notify(note="  " + TEXT + "\r\n")
        self.assertIn("was already sent to ACM-1", self.notify(note=TEXT))
        self.assertEqual(len(comments_made(self.board)), 1)

    def test_the_minutes_edge_by_the_clock(self):
        self.notify()
        self.clock.forward(fresh.NOTE_ONCE_S - 0.5)
        self.assertIn("was already sent to ACM-1 59 seconds ago", self.notify())
        self.clock.forward(0.5)
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual(len(comments_made(self.board)), 2)

    def test_a_different_text_is_sent_as_today(self):
        self.notify()
        self.assertIn("Sent 1 note on ACM-1", self.notify(note=TEXT + " Thanks."))
        self.assertEqual(len(comments_made(self.board)), 2)

    def test_the_same_text_on_another_ticket_is_sent(self):
        self.notify()
        answer = self.post("/notify", ticket="id-2", round="2", note=TEXT, inplace=True).text
        self.assertIn("Sent 1 note on ACM-2", answer)

    def test_another_presser_typing_the_same_text_is_refused_too(self):
        self.notify()
        carol = self.sign_in("carol")
        self.assertIn("was already sent to ACM-1", self.notify(client=carol))
        self.assertEqual(len(comments_made(self.board)), 1)

    # Ruled from the browser QA of the build: his other saved drafts go, and the one answer says both what was sent and that what he typed
    # was not sent again.
    def test_with_another_saved_draft_that_draft_is_sent_and_the_answer_says_both(self):
        self.notify()
        self.save(note="something else")
        self.clock.forward(12)
        answer = self.notify()
        self.assertIn("Sent 1 note on ACM-1 as one comment. Neither a press nor a decision was made. What you typed in the box was not one "
                      "of them. This note was already sent to ACM-1 12 seconds ago, so it was not sent again and nothing new was saved.",
                      answer)
        self.assertEqual(len(comments_made(self.board)), 2)
        self.assertIn("something else", comments_made(self.board)[1]["body"])
        self.assertNotIn(TEXT, comments_made(self.board)[1]["body"])
        self.assertEqual(self.drafts(), [])

    def test_the_same_words_he_had_saved_stay_his_draft_and_are_not_sent_with_the_others(self):
        self.notify()
        self.save(note=TEXT)
        self.save(note="something else")
        answer = self.notify()
        self.assertIn("Sent 1 note on ACM-1", answer)
        self.assertIn("This note was already sent to ACM-1", answer)
        self.assertNotIn(TEXT, comments_made(self.board)[1]["body"])
        self.assertEqual([one.body for one in self.drafts()], [TEXT])

    def test_the_board_refusing_the_other_draft_says_both_too(self):
        self.notify()
        self.save(note="something else")
        self.board.problems["add_comment"] = "adding the comment could not be done: the board answered HTTP 422: locked"
        answer = self.notify()
        self.assertIn("Nothing was sent", answer)
        self.assertIn("This note was already sent to ACM-1", answer)
        self.assertEqual([one.body for one in self.drafts()], ["something else"])


class SavedDraftTest(Case):
    def test_a_saved_draft_and_the_same_text_typed_are_one_note_in_one_comment(self):
        self.save(note=TEXT)
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(comments_made(self.board)[0]["body"].count(TEXT), 1)

    def test_the_same_words_kept_twice_are_one_note(self):
        store = self.registry_store()            # saved again while a send of them was on its way, which the board then refused
        store.save_draft("alice", "id-1", "1", TEXT, self.clock.now)
        store.claim_drafts("alice", "id-1", "1", "tok")
        store.save_draft("alice", "id-1", "1", TEXT, self.clock.now)
        store.release_claim("tok")
        self.assertEqual(len(self.drafts()), 2)
        self.assertIn("Sent 1 note on ACM-1", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.assertEqual(comments_made(self.board)[0]["body"].count(TEXT), 1)
        self.assertEqual(self.drafts(), [])

    def test_a_saved_draft_sent_once_is_unaffected(self):
        self.save(note=TEXT)
        self.assertIn("Sent 1 note on ACM-1", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.assertEqual(self.drafts(), [])
        self.assertIn("was already sent to ACM-1", self.notify())          # and what it sent counts as sent
        self.assertEqual(len(comments_made(self.board)), 1)


class HeldTest(Case):
    def held(self):
        self.board.write_lost.add("add_comment")
        self.assertIn("may have been sent", self.notify())
        self.board.write_lost.clear()

    def test_typed_again_while_held_is_refused_and_says_send_again_or_discard(self):
        self.held()
        self.clock.forward(5)
        again = self.notify()
        self.assertIn("The same note is held: it was sent to ACM-1 5 seconds ago and the board did not answer, so it was not sent again; "
                      "look at the ticket, then use Send again or Discard these notes.", again)
        self.assertEqual(comments_made(self.board), [])
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])

    def test_send_again_six_at_once_sends_once(self):
        self.held()
        token = self.token()
        answers = Burst(self.board).run(
            lambda: self.post("/notify", token=token, ticket="id-1", round="1", resend="yes", inplace=True).text, 6)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(sum("Sent 1 note on ACM-1" in one for one in answers), 1)
        self.assertEqual(self.drafts(), [])
        self.assertIn("was already sent to ACM-1", self.notify())

    def test_send_again_the_board_refuses_leaves_it_a_draft_that_typed_again_is_sent(self):
        self.held()
        self.board.problems["add_comment"] = "adding the comment could not be done: the board answered HTTP 422: locked"
        self.assertIn("Nothing was sent", self.post("/notify", ticket="id-1", round="1", resend="yes", inplace=True).text)
        del self.board.problems["add_comment"]
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(comments_made(self.board)[0]["body"].count(TEXT), 1)

    def test_discarded_it_can_be_typed_and_sent_again(self):
        self.held()
        self.post("/note", ticket="id-1", round="1", do="discard_held", inplace=True)
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual(len(comments_made(self.board)), 1)

    def test_after_the_minute_a_held_note_typed_again_is_sent_as_today(self):
        self.held()
        self.clock.forward(fresh.NOTE_ONCE_S)
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])        # the held one stays his to choose

    def test_another_pressers_held_note_is_said_without_his_buttons(self):
        self.held()
        carol = self.sign_in("carol")
        said = self.notify(client=carol)
        self.assertIn("This note was sent to ACM-1 0 seconds ago by another presser and the board did not answer, so it may be there; it "
                      "was not sent again and nothing new was saved.", said)
        self.assertEqual(self.drafts("carol"), [])


class NothingSendsAHeldNoteTest(HeldTest):
    """Between a lost answer and Send again nothing posts the held note: not the page's polls or the refresher over three minutes, not
    the same text typed again inside the minute, not a Notify with an empty box, not a restart of the service."""

    def looked_at(self, minutes):
        for _ in range(minutes * 6):
            self.clock.forward(10)
            self.page()
            for path in ("/view/version", "/view/board"):
                self.client.get(path, tn.HOST)
            self.fake.run_behind()

    def of_it(self):
        return [one for one in self.board.writes if TEXT in repr(one)]

    def test_only_send_again_posts_it_and_once(self):
        self.held()
        self.assertIn("The same note is held", self.notify())
        self.looked_at(3)
        self.assertNotIn("Sent", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.app = tn.App(self.load_registry(), self.clock, self.fake.services)          # the service stops and starts
        self.client = self.sign_in("alice")
        self.looked_at(3)
        self.assertNotIn("Sent", self.post("/notify", ticket="id-1", round="1", inplace=True).text)
        self.assertEqual(self.of_it(), [])
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])
        self.assertIn("Sent 1 note on ACM-1", self.post("/notify", ticket="id-1", round="1", resend="yes", inplace=True).text)
        self.assertEqual([one["call"] for one in self.of_it()], ["add_comment"])

    def test_a_press_of_the_ticket_does_not_carry_it(self):
        self.held()
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(self.of_it(), [])


class RefusedByTheBoardTest(Case):
    def test_a_refusal_frees_the_text_at_once(self):
        self.board.problems["add_comment"] = "adding the comment could not be done: the board answered HTTP 422: locked"
        self.assertIn("Nothing was sent", self.notify())
        del self.board.problems["add_comment"]
        self.assertIn("Sent 1 note on ACM-1", self.notify())
        self.assertEqual(len(comments_made(self.board)), 1)

    def test_a_failure_of_ours_before_the_board_answered_frees_it(self):
        self.board.raises["add_comment"] = RuntimeError("made up")
        self.assertEqual(self.post("/notify", ticket="id-1", round="1", note=TEXT, inplace=True).status, 500)
        del self.board.raises["add_comment"]
        self.assertIn("Sent 1 note on ACM-1", self.notify())


class OursFailedAfterTheBoardTest(Case):
    """This service failed after the board had taken the comment: the text is recorded as what happened to it, never as on its way for
    good, and never as held when no held draft is left to send again or discard."""

    def failing(self, *names):
        from qa.store import Store
        real = {name: getattr(Store, name) for name in names}

        def boom(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")
        for name in names:
            setattr(Store, name, boom)
        self.addCleanup(lambda: [setattr(Store, name, was) for name, was in real.items()])
        self.assertEqual(self.post("/notify", ticket="id-1", round="1", note=TEXT, inplace=True).status, 500)
        for name, was in real.items():
            setattr(Store, name, was)
        self.assertEqual(len(comments_made(self.board)), 1)

    def test_recorded_sent_and_then_failing_it_is_said_as_sent(self):
        self.failing("add_posted")
        self.assertEqual(self.drafts(), [])
        self.assertIn("This note was already sent to ACM-1 0 seconds ago", self.notify())

    def test_with_no_outcome_recorded_it_is_on_its_way_then_held_for_the_minute_and_no_longer(self):
        # W-J20: on its way while a request could still be sending it (presses.STALE_INFLIGHT_S); then held, as the open holds it,
        # with its draft drawn held (tests/test_outcome_unwritten.py); after the minute the same words typed again are sent.
        self.failing("delete_claimed", "hold_claim")
        self.clock.forward(presses.STALE_INFLIGHT_S - 1)
        self.assertIn("This note is on its way to ACM-1 (sent 44 seconds ago", self.notify())
        self.clock.forward(fresh.NOTE_ONCE_S - presses.STALE_INFLIGHT_S)
        self.assertIn("The same note is held: it was sent to ACM-1 59 seconds ago", self.notify())
        self.clock.forward(1)
        self.assertIn("Sent 1 note on ACM-1", self.notify())


class PressTest(Case):
    def test_a_press_with_the_same_text_goes_without_it(self):
        # W-J20 (was: the press carried it again): the press goes, its note does not; tests/test_press_note_once.py has the rest.
        self.notify()
        answer = self.post("/press", ticket="id-1", kind="complete", note=TEXT, inplace=True).text
        self.assertNotIn("Sent, with your note.", answer)
        self.assertIn("This note was already sent to ACM-1", answer)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertNotIn(TEXT, self.board.writes[-1]["body"])


class NewTicketTest(Case):
    """The New Ticket box is under the rule, per person: the same words typed there twice within the minute open one ticket."""

    def new(self, note=TEXT, client=None, token=None):
        return self.post("/notify", client=client, token=token, ticket="", round="new", note=note, inplace=True).text

    def tickets_made(self):
        return [one for one in self.board.writes if one["call"] == "create_issue"]

    def test_ten_posts_of_one_new_ticket_open_one(self):
        token = self.token()
        answers = Burst(self.board, "create_issue").run(lambda: self.new(token=token), 10)
        self.assertEqual(len(self.tickets_made()), 1)
        self.assertEqual(sum("Opened" in one for one in answers), 1)
        self.assertEqual(sum("This note is on its way to the team as a new ticket" in one for one in answers), 9, answers)
        self.assertEqual(self.drafts(), [])

    def test_a_replay_is_refused_and_says_when_and_after_the_minute_it_opens_another(self):
        token = self.token()
        self.assertIn("Opened", self.new(token=token))
        self.clock.forward(12)
        self.assertIn("This note was already sent to the team as a new ticket 12 seconds ago, so it was not sent again and nothing new "
                      "was saved.", self.new(token=token))
        self.assertEqual(len(self.tickets_made()), 1)
        self.assertEqual(self.drafts(), [])
        self.clock.forward(fresh.NOTE_ONCE_S - 12)
        self.assertIn("Opened", self.new(token=token))
        self.assertEqual(len(self.tickets_made()), 2)

    def test_a_different_text_and_another_pressers_same_text_each_open_one(self):
        self.new()
        self.assertIn("Opened", self.new(note=TEXT + " Thanks."))
        self.assertIn("Opened", self.new(client=self.sign_in("carol")))
        self.assertEqual(len(self.tickets_made()), 3)

    def test_the_same_words_as_a_note_on_a_ticket_are_another_matter(self):
        self.new()
        self.assertIn("Sent 1 note on ACM-1", self.notify())

    def test_a_post_naming_another_persons_box_as_its_ticket_is_told_nothing_of_it(self):
        from qa.store import once_ticket
        self.new(client=self.sign_in("carol"))
        said = self.post("/notify", ticket=once_ticket("", "carol"), round="1", note=TEXT, inplace=True).text
        self.assertNotIn("already sent", said)
        self.assertEqual(len(self.tickets_made()), 1)

    def test_a_refusal_frees_the_text_at_once(self):
        self.board.problems["create_issue"] = "creating the ticket could not be done: the board answered HTTP 422: locked"
        self.assertIn("Nothing was sent", self.new())
        del self.board.problems["create_issue"]
        self.assertIn("Opened", self.new())
        self.assertEqual(len(self.tickets_made()), 1)

    def test_held_it_is_refused_until_discarded(self):
        self.board.write_lost.add("create_issue")
        self.assertIn("may have been sent", self.new())
        self.board.write_lost.clear()
        self.assertIn("The same note is held: it was sent to the team as a new ticket 0 seconds ago", self.new())
        self.post("/note", ticket="", round="new", do="discard_held", inplace=True)
        self.assertIn("Opened", self.new())
        self.assertEqual(len(self.tickets_made()), 1)


class StoreTest(Case):
    def test_the_ledger_keeps_a_digest_never_the_text_and_is_pruned_after_the_minute(self):
        self.notify()
        store = self.registry_store()
        with sqlite3.connect(store.path) as conn:
            rows = conn.execute("select * from note_sends").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertNotIn(TEXT, repr(rows))
        self.clock.forward(fresh.NOTE_ONCE_S)
        self.notify(note="another")
        with sqlite3.connect(store.path) as conn:
            self.assertEqual(len(conn.execute("select * from note_sends").fetchall()), 1)

    def test_a_send_left_on_its_way_by_a_process_is_held_at_the_next_open(self):
        store = self.registry_store()
        store.save_draft("alice", "id-1", "1", TEXT, self.clock.now)
        _, refused = store.claim_notes("alice", "id-1", "1", "tok", typed=TEXT, typed_draft=None, now=self.clock.now,
                                       within=fresh.NOTE_ONCE_S)
        self.assertIsNone(refused)
        again = type(store)(store.path)
        _, said = again.claim_notes("alice", "id-1", "1", "tok2", typed=TEXT, typed_draft=None, now=self.clock.now + 1,
                                    within=fresh.NOTE_ONCE_S)
        self.assertEqual((said.state, said.mine), ("held", True))


class TeamRoundTest(tt.TeamCase):
    def test_a_replayed_team_note_is_refused(self):
        token = self.token()
        self.assertIn("Sent 1 note on ACM-46", self.notify(note=TEXT, token=token).text)
        again = self.notify(note=TEXT, token=token).text
        self.assertIn("This note was already sent to ACM-46 0 seconds ago", again)
        self.assertEqual(len(comments_made(self.board)), 1)

    def test_ten_at_once_on_a_team_round(self):
        token = self.token()
        answers = Burst(self.board).run(lambda: self.notify(note=TEXT, token=token).text, 10)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(sum("This note is on its way to ACM-46" in one for one in answers), 9)


class ArchiveTest(ta.Case):
    def setUp(self):
        super().setUp()
        self.opened()
        self.board.calls.clear()

    def send(self, note, **kw):
        return self.post("/notify", ticket="id-125", round=ta.archive.ROUND, note=note, tab="p-p1", sub="archive", **kw)

    def test_a_replayed_send_to_team_is_refused(self):
        token = self.token()
        self.assertIn("Sent to the team", self.send(note=TEXT, token=token, inplace=True).text)
        again = self.send(note=TEXT, token=token, inplace=True).text
        self.assertIn("This note was already sent to ACM-125", again)
        self.assertEqual(len(comments_made(self.board)), 1)

    # The send moved the ticket out of the section it was sent from (a held closed ticket reopens on the comment and leaves the
    # Archive): a replay names a section no list holds now, and is refused there too, with no draft kept.
    def test_a_replayed_send_to_team_on_a_ticket_the_comment_reopened(self):
        ta.SendTest.reopening_board_read_at_once(self)
        token = self.token()
        self.assertIn("Sent to the team", self.send(note=TEXT, token=token, identifier="ACM-125", inplace=True).text)
        again = self.send(note=TEXT, token=token, identifier="ACM-125", inplace=True).text
        self.assertIn("This note was already sent to ACM-125 0 seconds ago, so it was not sent again and nothing new was saved.", again)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(self.drafts(), [])


class TeamLeftTest(tt.TeamCase):
    def test_a_replayed_team_note_on_a_ticket_that_left_its_round(self):
        token = self.token()
        self.notify(note=TEXT, token=token, identifier="ACM-46")
        self.board.open_rows[-2]["labels"] = []
        self.board.open_rows[-2]["labelIds"] = []
        self.clock.forward(fresh.LISTS_FLOOR_S + 1)        # past the lists' floor, inside the minute (tl's refresh moves a minute)
        self.page()
        self.fake.run_behind()
        again = self.notify(note=TEXT, token=token, identifier="ACM-46").text
        self.assertIn("This note was already sent to ACM-46 11 seconds ago", again)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.assertEqual(self.drafts(), [])


class NoLongerWaitingTest(Case):
    def test_a_note_on_a_ticket_that_left_the_lists_is_sent_once(self):
        self.board.issues["id-30"] = {"id": "id-30", "identifier": "ACM-30", "companyId": "acme", "title": "Gone from the lists"}
        self.post("/press", ticket="id-30", kind="complete", stay="0", note="kept first", identifier="ACM-30", inplace=True)
        self.post("/notify", ticket="id-30", round="1", inplace=True)
        self.assertEqual(len(comments_made(self.board)), 1)
        self.post("/press", ticket="id-30", kind="complete", stay="0", note="kept first", identifier="ACM-30", inplace=True)
        said = self.post("/notify", ticket="id-30", round="1", note="kept first", inplace=True).text
        self.assertIn("This note was already sent to ACM-30", said)
        self.assertEqual(len(comments_made(self.board)), 1)
