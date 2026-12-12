"""W-J20: a send whose outcome could not be written does not hide its drafts until a restart. The board took the comment (or did not
answer) and the store write that records it failed: the drafts are still claimed by a request that is gone. A claim older than the longest
a request can hold one (presses.STALE_INFLIGHT_S: the press's board budget, the re-read's, and a margin) is held by the rule the store's
open applies, at the next draw: "may have been sent", Send again and Discard. An outcome written late, after that, is still kept. Through
the WSGI app against the fake board, on a fake clock; every value is made up."""
import sqlite3

import test_note_once as no
from qa import presses
from qa.store import Store

TEXT = no.TEXT


class Case(no.Case):
    def failing(self, names, post):
        """`post` with these store writes failing (the disk full, the file locked): what the request answered."""
        real = {name: getattr(Store, name) for name in names}

        def boom(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")
        for name in names:
            setattr(Store, name, boom)
        try:
            return post()
        finally:
            for name, was in real.items():
                setattr(Store, name, was)


class NotifyTest(Case):
    def sent_but_unrecorded(self):
        answer = self.failing(("delete_claimed", "hold_claim"), lambda: self.post("/notify", ticket="id-1", round="1", note=TEXT, inplace=True))
        self.assertEqual(answer.status, 500)
        self.assertEqual(len(no.comments_made(self.board)), 1)          # the board took it

    def test_the_drafts_are_drawn_held_with_send_again_and_discard_at_the_next_draw_after_the_wait(self):
        self.sent_but_unrecorded()
        self.clock.forward(presses.STALE_INFLIGHT_S - 1)
        self.assertNotIn("Send again", self.page())                     # a request could still be sending it
        self.assertEqual(self.drafts(), [])
        self.clock.forward(1)
        page = self.page()
        self.assertIn(">Send again</button>", page)
        self.assertIn(">Discard these notes</button>", page)
        self.assertIn(TEXT, page)
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])

    def test_send_again_sends_it_once(self):
        self.sent_but_unrecorded()
        self.clock.forward(presses.STALE_INFLIGHT_S)
        self.page()
        token = self.token()
        answers = no.Burst(self.board).run(
            lambda: self.post("/notify", token=token, ticket="id-1", round="1", resend="yes", inplace=True).text, 6)
        self.assertEqual(len(no.comments_made(self.board)), 2)          # the first, and Send again's one
        self.assertEqual(sum("Sent 1 note on ACM-1" in one for one in answers), 1, answers)
        self.assertEqual(self.drafts(), [])

    def test_discard_takes_them_away(self):
        self.sent_but_unrecorded()
        self.clock.forward(presses.STALE_INFLIGHT_S)
        self.page()
        self.assertIn("Discarded 1 note", self.post("/note", ticket="id-1", round="1", do="discard_held", inplace=True).text)
        self.assertEqual(self.drafts(), [])

    def test_a_send_using_all_its_time_is_not_overtaken(self):
        # The board takes 40 s over the comment; a draw meanwhile (another tab) leaves the claim as it is, and the send ends as sent.
        seen = []

        def slow(call):
            self.clock.forward(40)
            seen.append(self.page(client=self.sign_in("alice")))
        self.board.on_write = slow
        self.assertIn("Sent 1 note on ACM-1", self.post("/notify", ticket="id-1", round="1", note=TEXT, inplace=True).text)
        self.board.on_write = None
        self.assertNotIn("Send again", seen[0])
        self.assertEqual(self.drafts(), [])

    def test_an_outcome_written_after_the_wait_is_kept(self):
        # Past the wait the drafts were drawn held; the request's own outcome, written late, still counts: sent, they go.
        def slow(call):
            self.clock.forward(presses.STALE_INFLIGHT_S + 5)
            self.page(client=self.sign_in("alice"))
        self.board.on_write = slow
        self.post("/notify", ticket="id-1", round="1", note=TEXT, inplace=True)
        self.board.on_write = None
        self.assertEqual(self.drafts(), [])
        self.assertIn("This note was already sent to ACM-1", self.notify())

    def test_refused_late_they_are_drafts_again_and_held_late_they_stay_held(self):
        store = self.registry_store()
        for outcome, held in ((store.release_claim, False), (store.hold_claim, True)):
            self.save(note=TEXT)
            now = self.clock()
            drafts, _ = store.claim_notes("alice", "id-1", "1", "tok", typed="", typed_draft=None, now=now, within=60)
            self.assertEqual(len(drafts), 1)
            store.hold_stale_claims(now + presses.STALE_INFLIGHT_S, presses.STALE_INFLIGHT_S)
            self.assertEqual([one.held for one in self.drafts()], [True])
            outcome("tok")
            self.assertEqual([one.held for one in self.drafts()], [held])
            store.discard_held("alice", "id-1", "1")
            for one in self.drafts():
                store.drop_draft("alice", one.id)


class PressTest(Case):
    def test_a_press_that_landed_and_could_not_record_it_shows_its_notes_held(self):
        self.save(note=TEXT)
        answer = self.failing(("finish_press", "take_back_press", "release_claim", "delete_claimed"),
                              lambda: self.post("/press", ticket="id-1", kind="complete", inplace=True))
        self.assertEqual(answer.status, 500)
        self.clock.forward(presses.STALE_INFLIGHT_S)
        self.page()
        self.assertEqual([(one.body, one.held) for one in self.drafts()], [(TEXT, True)])
