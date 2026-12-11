"""W-J9: a settle made by the service's own read (the refresher's board step settling a held press, giving one back, finding a given-back
one landed after all, or the accepted read upgrading one) marks a change, as a settle made by a request does (W-J8): the next request
inside the lists' floor reads the lists once, so it is not answered from lists older than the settle. One read, not a loop: the read
after the settle settles nothing more, and the request after it is floored again. Fake board, fake clock; nothing sleeps."""
import test_archive as ta
import test_landed_stands_done as ls
import test_slow_press as sp
from qa import archive, fresh, presses


def lists_reads(case):
    """Reads of the lists made since the calls were cleared: each begins by asking who the key is."""
    return case.board.count("who_am_i")


class Opens:
    def project(self):
        return self.app.registry._projects["alpha"]

    def own_read(self, *steps):
        """A read the service makes by itself (as the poll or the follow has it made), no request settling anything."""
        self.app.refresher.read_behind(self.project(), steps or fresh.FLOORED_STEPS)
        self.fake.run_behind()

    def opens_read(self):
        """The lists read by two opens inside the floor, after the calls are cleared: 1 when the floor was lifted once, 0 when it held."""
        self.board.calls.clear()
        self.page()
        self.fake.run_behind()
        first = lists_reads(self)
        self.page()
        self.fake.run_behind()
        self.assertEqual(lists_reads(self), first, "the second open is floored: no loop")
        return first


class OwnReadSettlesTest(Opens, sp.Slow):
    def held_past_the_give_back(self):
        self.page()
        self.fake.run_behind()
        self.slow(sp.NEVER, sp.NEVER)
        self.press()
        self.assertEqual(self.row().state, "unconfirmed")
        self.fake.run_behind()
        self.clock.now = self.row().gave_up_at + presses.GIVE_BACK_AFTER_S + 1

    def test_a_press_given_back_by_the_service_s_own_read_lifts_the_lists_floor_once(self):
        self.held_past_the_give_back()
        self.own_read()
        self.assertEqual(self.row().state, "superseded")             # given back by the read itself, not by a request
        self.assertEqual(self.opens_read(), 1)

    def test_a_held_press_settled_as_landed_by_the_service_s_own_read_lifts_it_once(self):
        self.held_past_the_give_back()
        self.board.comments_by_issue["id-1"] = [{"id": "c-late", "body": self.writes()[0]["body"], "createdAt": "2027-01-15T08:00:00Z",
                                                  "authorType": "user"}]
        self.own_read()
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.opens_read(), 1)

    def test_a_read_that_settles_nothing_lifts_nothing(self):
        self.page()
        self.fake.run_behind()
        self.slow(sp.NEVER, sp.NEVER)
        self.press()
        self.fake.run_behind()
        self.clock.now = self.row().gave_up_at + 10                  # too soon to give it back: the read waits
        self.own_read()
        self.assertEqual(self.row().state, "unconfirmed")
        self.assertEqual(self.opens_read(), 0)

    def test_a_settle_lifts_the_floor_even_right_after_something_that_lifts_it_once_a_floor(self):
        """A settle is not one of the events that can be made again at once for nothing: a switch changed (or a refused press) a
        moment before it does not use up its lift."""
        self.held_past_the_give_back()
        self.app.refresher.changed(self.project(), free=True)
        self.own_read()
        self.assertEqual(self.row().state, "superseded")
        self.assertEqual(self.opens_read(), 1)

    def test_the_lift_is_one_read_whatever_number_of_reads_follow(self):
        self.held_past_the_give_back()
        self.own_read()
        self.own_read()                                              # the read the lift allows: nothing left to settle
        self.assertEqual(self.opens_read(), 0)


class OwnReadLandedLateTest(Opens, sp.Slow):
    def test_a_given_back_press_found_landed_by_the_service_s_own_read_lifts_it_once(self):
        self.page()
        self.slow(160, 300)
        self.press()
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        self.clock.now = self.row().pressed_at + 170                 # the comment is on the ticket now
        self.board._tick()
        self.own_read("board")
        self.assertEqual(self.row().state, "done")
        self.assertEqual(self.opens_read(), 1)


    def test_a_late_landing_that_leaves_a_note_he_changed_since_lifts_it_too(self):
        self.page()
        self.slow(160, 300)
        self.press(note="the first words")
        self.clock.now = self.row().gave_up_at + 121
        self.section_now()
        self.assertEqual(self.row().state, "superseded")
        draft = self.drafts()[0]
        self.post("/note", ticket="id-1", round="1", do="update", note_id=str(draft.id), note="other words", inplace=True)
        self.clock.now = self.row().pressed_at + 170
        self.board._tick()
        self.own_read("board")
        self.assertEqual(self.row().state, "done")
        self.assertEqual([one.body for one in self.drafts()], ["other words"])      # not in the press's comment: still his
        self.assertEqual(self.opens_read(), 1)


class OwnReadUpgradesTest(Opens, ls.Applied):
    def test_the_accepted_read_upgrading_a_press_lifts_it_once(self):
        held = self.applied()
        self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.fake.run_behind()
        del self.board.problems["issue"]
        self.page()                                                  # the lift of the board step's own settle is used up by this open,
        self.fake.run_behind()                                       # so what is counted below is the upgrade's
        self.assertEqual(self.opens_read(), 0)
        self.board.rows_by_label["label-3"] = [dict(self.board.issues["id-2"])]
        self.own_read("accepted")
        self.stands()
        self.assertEqual(self.opens_read(), 1)

    def test_notify_s_confirming_read_upgrading_a_press_lifts_it_once_even_when_the_note_is_refused(self):
        held = self.applied()
        self.board.problems["issue"] = "reading the ticket could not be done: the board answered HTTP 502"
        self.clock.now = held.gave_up_at + 130
        self.page()
        self.fake.run_behind()
        del self.board.problems["issue"]
        self.page()
        self.fake.run_behind()
        self.board.problems["add_comment"] = "adding a comment could not be done: the board answered HTTP 422: locked"
        self.assertIn("Nothing was sent", self.post("/notify", ticket="id-2", round="2", draft_round="2", inplace=True).text)
        self.stands()
        self.assertEqual(self.opens_read(), 1)


class NotifyLiftsNothingTest(Opens, ta.Case):
    def test_a_confirming_read_that_upgrades_nothing_with_a_note_the_board_refuses_lifts_nothing(self):
        """Send to team posted over and over with a note the board refuses reads one ticket each time, and never the lists."""
        self.opened()
        self.fake.run_behind()
        self.board.problems["add_comment"] = "adding a comment could not be done: the board answered HTTP 422: locked"
        answer = self.post("/notify", ticket="id-125", round=archive.ROUND, note="please look", tab="p-p1", sub="archive", inplace=True)
        self.assertIn("Nothing was sent", answer.text)
        self.assertEqual(self.opens_read(), 0)
