"""W-H13 fix 1: what the first QA passes found the try harness lacked. The other outside sources (git host, app sites, webhook) with
their real readers over stand-in transports and raw answers; a write the board refuses with a chosen status and body; a board that is
down or too slow, as the page says it; reads that make new data visible at once; named scenarios (a planning ticket, a held Accept
whose ticket the board closed); a layer from a file; a failed start that leaves nothing; the browser helper's profiles; the page's
section watches shortened; a streamed answer passed through the front piece by piece.

Like test_try_harness.py, these start real local processes on free loopback ports and stop them; no browser, no network."""
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import test_try_harness as h
from test_try_harness import Run, TRY, free_port, refused_start, tryrun
import helpers

sys.path.insert(0, TRY)


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


class Shared(unittest.TestCase):
    options = ()

    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls, *cls.options)

    def signed_in(self, project="north", user="presser"):
        page = self.try_run.browser(project)
        self.assertEqual(page.sign_in(user, self.try_run.users[project][user]), 303)
        return page


class StartTest(Shared):
    def test_the_first_page_after_start_shows_the_standard_pull_request(self):
        self.assertIn("The change for NTH-1", self.signed_in().request("/")[1])

    def test_the_standard_data_has_a_webhook_and_an_app_whose_status_is_only_posted(self):
        state = self.try_run.ctl("state")[1]
        self.assertEqual(state["tokens"]["north"]["harness_token"],
                         json.load(open(os.path.join(self.try_run.dir, "secrets", "north.json")))["harness_token"])
        registration = json.load(open(os.path.join(self.try_run.dir, "projects", "north.json")))
        self.assertTrue(registration["harness_webhook"].startswith("https://hook.north.example.test/"))
        south = json.load(open(os.path.join(self.try_run.dir, "projects", "south.json")))
        posted = [repo for repo in south["repos"] if "dev_status_url" not in repo]
        self.assertEqual([repo["name"] for repo in posted], ["worker"])

    def test_a_ticket_added_is_on_the_next_page_without_a_read_and_one_need_not_be_read(self):
        self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-80", "round": "1", "set": {"title": "Seen at once"}})
        self.assertIn("Seen at once", self.signed_in().request("/")[1])
        self.try_run.ctl("read", {"project": "north"})          # every read behind that page has ended: none is left to find the next ticket
        self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-81", "round": "1", "set": {"title": "Not read yet"}, "read": False})
        self.assertNotIn("Not read yet", self.signed_in().request("/")[1])

    def test_the_archive_is_no_switch_the_control_refuses_the_name_in_a_sentence(self):
        status, body = self.try_run.ctl("switch", {"project": "south", "name": "archive", "on": True})
        self.assertEqual(status, 400)
        self.assertIn("'archive' is not a declared switch", body["error"])

    def test_read_of_the_archive_shows_a_ticket_closed_after_the_list_was_read(self):
        page = self.signed_in("south")
        page.request("/?tab=p-p1&sub=archive")
        self.try_run.ctl("read", {"project": "south", "kinds": ["archive"]})
        self.try_run.ctl("ticket", {"project": "south", "identifier": "STH-140", "round": "closed", "set": {"title": "Closed just now"},
                                    "read": False})
        self.assertEqual(self.try_run.ctl("read", {"project": "south", "kinds": ["archive"]})[0], 200)
        self.assertIn("Closed just now", page.request("/?tab=p-p1&sub=archive")[1])
        self.assertEqual(self.try_run.ctl("read", {"project": "south", "kinds": ["nonsense"]})[0], 400)


class BoardDownTest(Shared):
    def test_a_dead_board_is_said_on_the_page_and_the_clock_does_not_move(self):
        before = self.try_run.ctl("clock")[1]["clock_offset"]
        self.try_run.ctl("board", {"project": "south", "dead": True})
        try:
            self.try_run.ctl("read", {"project": "south"})
            text = plain(self.signed_in("south").request("/")[1])
            self.assertIn("The board could not be read", text)                 # with a list kept: the last list, and why
            self.assertIn("did not answer within 5 seconds", text)
            self.assertEqual(self.try_run.ctl("clock")[1]["clock_offset"], before)
        finally:
            self.try_run.ctl("board", {"project": "south", "dead": False})

    def test_the_control_sets_a_refusal_and_refuses_a_bad_one(self):
        run = self.try_run
        status, board = run.ctl("board", {"project": "north", "refuse": {"update_issue": {"status": 422, "body": {"message": "locked"}}}})
        self.assertEqual((status, board["refuse"]), (200, {"update_issue": {"status": 422, "body": {"message": "locked"}}}))
        self.assertEqual(run.ctl("board", {"project": "north", "refuse": {"update_issue": {"status": 200}}})[0], 400)
        self.assertEqual(run.ctl("board", {"project": "north", "refuse": {"labels": {"status": 422}}})[0], 400)
        self.assertEqual(run.ctl("board", {"project": "north", "refuse": {}})[1]["refuse"], {})


class SlowBoardTest(unittest.TestCase):
    def test_a_board_slower_than_the_reader_waits_is_not_answered_and_is_waited_for_no_longer_than_the_reader_would(self):
        import tryboard
        from qa.answer import Deadline
        board = tryboard.TryBoard("co-north", "NTH")
        board.deadline = Deadline(0.3, time.monotonic)          # what is left of the reader's wait: under its 5 s
        board.sleep = {"who_am_i": 30}
        began = time.time()
        answer = board.who_am_i()
        self.assertLess(time.time() - began, 5)                   # it waited what the reader would, not the 30
        self.assertFalse(answer.ok)
        self.assertIn("the board did not answer within 0.3 seconds", answer.problem)
        self.assertEqual(board.counts(), {"who_am_i": 1})


class ReopenTest(unittest.TestCase):
    """Paperclip v2026.1207.0: a comment reopens a closed ticket only when it has an assigned agent (status todo); one nobody holds stays
    closed, the comment posted."""
    def board(self):
        import tryboard
        import trydata
        board = tryboard.TryBoard("co-north", "NTH")
        board.comments_land = board.reopens_on_comment = True
        for identifier in ("NTH-101", "NTH-102"):
            trydata.closed(board, 0.0, identifier)
        trydata.put_ticket(board, 0.0, "NTH-102", fields={"assigneeAgentId": None})
        return board

    def test_a_comment_reopens_a_held_closed_ticket_and_not_one_nobody_holds(self):
        import trydata
        board = self.board()
        for identifier in ("NTH-101", "NTH-102"):
            self.assertTrue(board.add_comment(trydata.ticket_id(identifier), "QA notes\n> look").ok)
        closed = [one["identifier"] for one in board.rows_by_status["done"]]
        self.assertEqual(closed, ["NTH-102"])
        self.assertEqual(board.issues[trydata.ticket_id("NTH-101")]["status"], "todo")
        self.assertEqual(board.issues[trydata.ticket_id("NTH-102")]["status"], "done")
        self.assertEqual(len(board.comments_by_issue[trydata.ticket_id("NTH-102")]), 2)      # its rundown, and the comment posted


class RefusedWriteTest(unittest.TestCase):
    def test_the_in_memory_board_refuses_a_write_with_the_status_and_words_the_real_reader_would_say(self):
        import tryboard
        board = tryboard.TryBoard("co-north", "NTH")
        board.refuse = {"update_issue": {"status": 422, "body": {"message": "ticket is locked"}}}
        answer = board.update_issue("id-1", comment="x", label_ids=[], assignee_agent_id="a-ref", status="in_progress")
        self.assertEqual(answer.status, 422)
        self.assertIn("the board answered HTTP 422: ticket is locked", answer.problem)
        self.assertFalse(answer.unknown)
        self.assertEqual(board.writes, [])

    def test_the_http_board_is_answered_the_same_status_and_body(self):
        import tryboard
        from qa.answer import Deadline
        from qa.board_http import HttpBoard
        board = tryboard.TryBoard("co-north", "NTH")
        board.refuse = {"add_comment": {"status": 409, "body": {"error": "closed for comments"}}}
        transport = tryboard.StandInTransport(board, "co-north")
        reader = HttpBoard("https://board.example.test", "co-north", "k" * 20, transport, Deadline(30, time.monotonic), 5, [])
        answer = reader.add_comment("id-1", "a note")
        self.assertEqual(answer.status, 409)
        self.assertIn("HTTP 409: closed for comments", answer.problem)


class OutsideSourcesTest(Shared):
    options = ("--githost", "http", "--apps", "http", "--webhook", "http")

    def test_an_app_s_raw_status_answer_goes_through_the_real_reader(self):
        body = json.dumps({"app": "app", "environment": "dev", "commit": "0123456789abcdef0123456789abcdef01234567",
                           "committed_at": "2026-12-02T21:14:00Z", "deployed_at": "2026-12-03T06:40:00Z", "version": None,
                           "flags": [{"name": "fl\ud800ag", "ticket": "NTH-1", "added": "2026-12-01"}]})
        status, _ = self.try_run.ctl("raw", {"source": "app", "project": "north", "app": "app", "environment": "dev", "status": 200, "body": body})
        self.assertEqual(status, 200)
        self.try_run.ctl("read", {"project": "north", "kinds": ["apps"]})
        self.assertIn("fl�ag", self.signed_in().request("/")[1])          # the view's "Still behind a flag"

    def test_a_git_host_raw_answer_goes_through_the_real_reader(self):
        body = json.dumps([{"iid": 4, "state": "opened", "source_branch": "STH-1-raw", "title": "Raw \ud800 title",
                            "web_url": "https://git.example.test/south/app/-/merge_requests/4"}])
        status, _ = self.try_run.ctl("raw", {"source": "git", "project": "south", "path": "projects/south%2Fapp/merge_requests", "status": 200,
                                             "body": body})
        self.assertEqual(status, 200)
        self.try_run.ctl("read", {"project": "south", "kinds": ["pulls"]})
        self.assertIn("Raw \ufffd title", self.signed_in("south").request("/")[1])

    def test_the_webhook_raw_answer_is_set(self):
        self.assertEqual(self.try_run.ctl("raw", {"source": "webhook", "project": "north", "status": 503, "body": ""})[0], 200)
        self.assertEqual(self.try_run.ctl("raw", {"source": "webhook", "project": "south", "status": 503, "body": ""})[0], 400)  # it has none

    def test_the_model_s_next_answer_is_set_as_pieces(self):
        status, answer = self.try_run.ctl("model", {"project": "north", "pieces": ["A split ", "\ud83d", "\ude00", " pair."]})
        self.assertEqual((status, answer["pieces"]), (200, ["A split ", "\ud83d", "\ude00", " pair."]))
        self.assertEqual(self.try_run.ctl("model", {"project": "north", "pieces": "not a list"})[0], 400)

    def test_raw_for_a_source_read_in_memory_is_refused(self):
        status, answer = self.try_run.ctl("raw", {"source": "board", "project": "north", "path": "x", "status": 200, "body": ""})      # this run's board is the in-memory one
        self.assertEqual(status, 400)
        self.assertIn("--board http", answer["error"])


class WebhookTransportTest(unittest.TestCase):
    def test_the_real_webhook_client_is_answered_what_raw_says(self):
        import trysources
        from qa.webhook import Ask
        from qa.webhook_http import HttpWebhook
        transport = trysources.WebhookTransport("https://hook.north.example.test/run")
        client = HttpWebhook("https://hook.north.example.test/run", "s" * 24, transport, 5, [])
        ask = Ask("north", "app", None, "presser", "2026-12-04T10:00:00Z")
        self.assertTrue(client.ask(ask, 1_800_000_000).ok)
        transport.raw = (503, "")
        self.assertEqual(client.ask(ask, 1_800_000_000).problem, "The harness webhook answered HTTP 503.")
        with self.assertRaises(Exception):
            transport.post("https://hooks.real-company.com/run", {}, "", 5)


class ScenarioTest(Shared):
    def test_a_planning_ticket_with_and_without_a_blocked_time(self):
        for identifier, blocked in (("NTH-90", False), ("NTH-91", True)):
            status, answer = self.try_run.ctl("scenario", {"name": "planning", "project": "north", "identifier": identifier, "blocked": blocked})
            self.assertEqual(status, 200)
            self.assertEqual(answer["ticket"]["labels"], [{"id": "label-4", "name": "fdr_question"}])
            self.assertEqual(answer["ticket"]["assigneeAgentId"], "a-strat")
            self.assertEqual("blockedTransitionAt" in answer["ticket"], blocked)
        text = self.signed_in().request("/")[1]
        self.assertIn("NTH-90", text)
        self.assertIn("NTH-91", text)

    def test_a_held_accept_whose_ticket_the_board_closed(self):
        status, answer = self.try_run.ctl("scenario", {"name": "held-closed", "project": "north", "identifier": "NTH-95",
                                                       "note": "rode with the accept"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["press"], "unconfirmed")
        self.assertEqual(answer["ticket"]["status"], "done")
        text = plain(self.signed_in().request("/?tab=p-p1&sub=archive")[1])
        self.assertIn("NTH-95", text)
        self.assertEqual(self.try_run.ctl("scenario", {"name": "no-such", "project": "north"})[0], 400)

    def test_a_notify_whose_outcome_could_not_be_written(self):
        # W-J20: the claim-unwritten scenario: the note is on the ticket, its draft claimed and drawn nowhere; 46 s on the next draw holds
        # it, with Send again and Discard these notes.
        note = "sent, and its outcome could not be written"
        status, answer = self.try_run.ctl("scenario", {"name": "claim-unwritten", "project": "north", "identifier": "NTH-89", "note": note})
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["notify"], answer["on_the_ticket"], answer["claimed"]), (500, 1, True))
        page = self.signed_in()
        self.assertNotIn(note, plain(page.request("/?tab=p-p1")[1]))
        self.try_run.ctl("clock", {"forward": 46})
        text = plain(page.request("/?tab=p-p1")[1])
        self.assertIn(note, text)
        self.assertIn("Send again", text)
        self.assertIn("Discard these notes", text)
        self.assertEqual(self.try_run.ctl("scenario", {"name": "claim-unwritten", "project": "north", "identifier": "NTH-88"})[0], 200)
        self.assertEqual(self.try_run.ctl("scenario", {"name": "claim-unwritten", "project": "north", "identifier": "NTH-87",
                                                       "note": ""})[0], 400)

    def test_a_lost_answer_names_what_reached_the_board(self):
        # W-H15: no lost answer without what landed; an update's comment without the update is no state one press leaves on the real board.
        for wrong in (["update_issue"], {"update_issue": "comment"}, {"update_issue": ""}, {"add_comment": "comment and label"}):
            status, answer = self.try_run.ctl("board", {"project": "south", "answer_lost": wrong})
            self.assertEqual(status, 400, wrong)
            self.assertIn("comment and label", answer["error"])
        status, answer = self.try_run.ctl("board", {"project": "south", "answer_lost": {"update_issue": "update without its comment"}})
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.try_run.ctl("board?project=south")[1]["answer_lost"], {"update_issue": "update without its comment"})
        self.try_run.ctl("board", {"project": "south", "answer_lost": {}})

    def held(self, name, identifier):
        status, answer = self.try_run.ctl("scenario", {"name": name, "project": "north", "identifier": identifier, "note": "rode with the accept"})
        self.assertEqual((status, answer["press"]), (200, "done" if name == "held-landed" else "unconfirmed"), answer)
        self.assertEqual(self.try_run.ctl("board", {"project": "north", "issue_fails": {}})[0], 200)     # the ticket can be read again
        self.try_run.ctl("clock", {"forward": 130})                                                      # two minutes after the give-up
        self.try_run.ctl("read", {"project": "north", "kinds": ["view"]})
        text = plain(self.signed_in().request("/?tab=p-p1&sub=archive")[1])
        comments = self.try_run.ctl("ticket?project=north&identifier=" + identifier)[1]["comments"]
        return text, [one["body"] for one in comments]

    def test_held_closed_once_readable_is_not_sent_and_its_note_comes_back(self):
        # W-H15: the label went by another hand and the press's comment is not on the ticket.
        text, comments = self.held("held-closed", "NTH-96")
        self.assertIn("The comment of Accept did not reach NTH-96, which has left the round (by this press or by another hand", text)
        self.assertIn("Send to team (1)", text)
        self.assertFalse([one for one in comments if "rode with the accept" in one])

    def test_held_landed_once_readable_is_done_with_its_note_on_the_ticket(self):
        text, comments = self.held("held-landed", "NTH-97")
        self.assertNotIn("did not reach NTH-97", text)
        self.assertEqual(len([one for one in comments if one.startswith("Accept") and "rode with the accept" in one]), 1)

    def test_held_no_comment_is_the_press_applied_without_its_comment_and_the_open_says_the_press_itself_landed(self):
        status, answer = self.try_run.ctl("scenario", {"name": "held-no-comment", "project": "north", "identifier": "NTH-98", "note": "rode with the accept"})
        self.assertEqual((status, answer["press"]), (200, "unconfirmed"), answer)
        self.assertEqual((answer["ticket"]["status"], [one["name"] for one in answer["ticket"]["labels"]]), ("in_progress", ["lead_review"]))
        self.assertEqual(self.try_run.ctl("board", {"project": "north", "issue_fails": {}})[0], 200)
        self.try_run.ctl("clock", {"forward": 130})
        text = plain(self.signed_in().request("/")[1])                 # the open reads the ticket itself: it stands as the press sets it
        self.assertIn("Accept itself landed on NTH-98", text)
        self.assertIn("Notify the team (1)", text)
        comments = self.try_run.ctl("ticket?project=north&identifier=NTH-98")[1]["comments"]
        self.assertFalse([one for one in comments if one["body"].startswith("Accept")])
        # W-H16: it landed, so it stands as done: its pressed section, with the remark, and the note given back all the same.
        self.assertIn("pressed by presser on", text)
        self.assertIn("This round cannot be pressed again.", text)
        # Its comment turns up late (`lands_late`): the note's words are in it, so the note goes, and "did not reach" is taken back.
        status, answer = self.try_run.ctl("board", {"project": "north", "lands_late": "NTH-98"})
        self.assertEqual(status, 200, answer)
        self.try_run.ctl("clock", {"forward": 30})
        self.try_run.ctl("read", {"project": "north", "kinds": ["board"]})
        text = plain(self.signed_in().request("/")[1])
        self.assertIn("The comment of Accept reached NTH-98 after all", text)
        self.assertNotIn("Accept itself landed on NTH-98", text)
        comments = self.try_run.ctl("ticket?project=north&identifier=NTH-98")[1]["comments"]
        self.assertEqual(len([one for one in comments if one["body"].startswith("Accept") and "rode with the accept" in one["body"]]), 1)

    def test_held_no_comment_settled_by_the_board_step_first_is_upgraded_by_the_accepted_tickets_read(self):
        status, answer = self.try_run.ctl("scenario", {"name": "held-no-comment", "project": "north", "identifier": "NTH-99", "note": ""})
        self.assertEqual((status, answer["press"]), (200, "unconfirmed"), answer)
        self.try_run.ctl("clock", {"forward": 130})
        self.try_run.ctl("read", {"project": "north", "kinds": ["board"]})          # the board step: its lists alone, the W-H15 form
        text = plain(helpers.stack(self.signed_in().request("/")[1]))              # reading the ticket still fails: the open cannot help
        self.assertNotIn("NTH-99", text)                                           # no pressed section, and no note to show it by
        self.try_run.ctl("board", {"project": "north", "issue_fails": {}})
        self.try_run.ctl("read", {"project": "north", "kinds": ["accepted"]})       # lead_review's list holds it, as the press set it
        text = plain(self.signed_in().request("/")[1])
        self.assertIn("Accept itself landed on NTH-99", text)
        self.assertNotIn("The comment of Accept did not reach NTH-99", text)

    def test_lands_late_is_refused_for_a_ticket_no_update_reached(self):
        status, answer = self.try_run.ctl("board", {"project": "north", "lands_late": "NTH-2"})
        self.assertEqual(status, 400, answer)


class LayerFileTest(unittest.TestCase):
    def layer(self, text):
        directory = tempfile.mkdtemp(prefix="try-test-layer-")
        self.addCleanup(shutil.rmtree, directory, True)
        path = os.path.join(directory, "mine.py")
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def test_a_layer_from_a_file_outside_the_checkout_is_used(self):
        path = self.layer("import trydata\ndef layer(world):\n    trydata.waiting(world.boards['north'], world.now, 'NTH-300', '1', title='From my layer')\n")
        run = Run(self, "--with", path)
        page = run.browser("north")
        page.sign_in("presser", run.users["north"]["presser"])
        self.assertIn("From my layer", page.request("/")[1])

    def test_a_layer_naming_a_real_address_is_refused_and_leaves_nothing(self):
        path = self.layer("import trydata\ndef layer(world):\n    trydata.waiting(world.boards['north'], world.now, 'NTH-301', '1',"
                          " title='see https://board.real-company.com/x')\n")
        directory = os.path.join(tempfile.mkdtemp(prefix="try-test-"), "run")
        self.addCleanup(shutil.rmtree, os.path.dirname(directory), True)
        done = refused_start(self, directory, "--no-front", "--with", path)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("board.real-company.com", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse(os.path.exists(directory))


class FailedStartTest(unittest.TestCase):
    def test_a_port_in_use_is_said_in_a_sentence_and_the_directory_is_left_unmade(self):
        holder = socket.socket()
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        self.addCleanup(holder.close)
        directory = os.path.join(tempfile.mkdtemp(prefix="try-test-"), "run")
        self.addCleanup(shutil.rmtree, os.path.dirname(directory), True)
        done = refused_start(self, directory, "--no-front", "--service-port", str(holder.getsockname()[1]))
        self.assertEqual(done.returncode, 2)
        self.assertIn("is in use", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse(os.path.exists(directory))

    def test_ctl_against_a_stopped_run_says_so_in_a_sentence(self):
        run = Run(self)
        tryrun("stop", "--dir", run.dir)
        done = tryrun("ctl", "--dir", run.dir, "state", check=False)
        self.assertEqual(done.returncode, 2)
        self.assertIn("does not answer", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class BrowserProfileTest(unittest.TestCase):
    def test_every_open_gets_a_profile_directory_no_earlier_open_of_the_run_used(self):
        import trybrowser
        directory = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, directory, True)
        first = trybrowser.fresh_profile(directory, "north-presser-script")
        os.makedirs(first)
        second = trybrowser.fresh_profile(directory, "north-presser-script")
        self.assertNotEqual(first, second)
        self.assertFalse(os.path.exists(second))


class WatchPeriodsTest(unittest.TestCase):
    def test_the_section_watches_are_on_the_page_only_with_the_harness_s_periods(self):
        import test_notes_presses as n
        from qa.services import PagePeriods
        import dataclasses
        case = n.Case("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.assertNotIn("data-qa-watch", case.page())
        short = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300,), pending_ms=(500, 1000), held_ms=(500, 1000))
        case.app = n.App(case.load_registry(), case.clock, dataclasses.replace(case.fake.services, page_periods=short))
        case.client = case.sign_in("alice")
        found = re.search(r'data-qa-watch="([^"]+)"', case.page())
        self.assertEqual(json.loads(found.group(1).replace("&#34;", '"')), {"held_ms": [500, 1000], "pending_ms": [500, 1000]})


@unittest.skipUnless(shutil.which("openssl"), "the TLS front makes its certificate with `openssl`, which is not on PATH here")
class FrontStreamTest(unittest.TestCase):
    def test_an_answer_with_no_length_is_passed_on_piece_by_piece(self):
        import http.server
        import tryfront

        second = threading.Event()          # set once the first piece has arrived: no clock decides this test
        self.addCleanup(second.set)

        class Slow(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for piece in (b"first ", b"second"):
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                    self.wfile.flush()
                    second.wait(10)
                self.wfile.write(b"0\r\n\r\n")

        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        self.addCleanup(upstream.shutdown)
        directory = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, directory, True)
        certificate, key = tryfront.make_certificate(directory)
        port = free_port()
        server = tryfront.front(port, upstream.server_address[1], certificate, key)
        self.addCleanup(server.shutdown)
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        connection = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=10)
        connection.request("GET", "/chat", headers={"Host": "qa.north.example.test"})
        answer = connection.getresponse()
        first = answer.read1(100)
        self.assertEqual(first, b"first ")                      # it came while the second piece was not yet made
        second.set()
        self.assertEqual(first + answer.read(), b"first second")
        connection.close()


if __name__ == "__main__":
    unittest.main()
