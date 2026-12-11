"""W-J3 fix-forward 1: what QA found working from the README alone.

1. The control's `get` reads a path from the stand-in board through the same transport the service's reader uses, and answers its
   status and JSON body as the board gives them: read-only (GET), and not counted in `counts`, so a look changes nothing it measures.
2. The front's `held` counts the requests held since the hold was set, and a `front` call with no `hold` key only reads; a second hold
   while one is in force is refused in a sentence.

Everything here runs in this process (no try run, no port), except the TLS front's own class, which needs `openssl`."""
import sys
import types
import unittest
from urllib.parse import quote

from test_try_harness import TRY
from test_try_lanes import NOW, OPEN, world

sys.path.insert(0, TRY)

import trycontrol  # noqa: E402
import trydata  # noqa: E402
import tryfront  # noqa: E402
from tryboard import StandInTransport  # noqa: E402


def control(boards, mode="fake"):
    """A control over `boards`, as a run with `--board <mode>` builds it (http: a stand-in transport per project, as the service's)."""
    transports = {name: StandInTransport(board, trydata.PROJECTS[name]["company"]) for name, board in boards.items()} \
        if mode == "http" else {}
    run = types.SimpleNamespace(boards=boards, transports=transports, info={"board": mode, "front": True}, hold=tryfront.Hold(),
                                clock=types.SimpleNamespace(offset=0.0, now=NOW))
    return trycontrol.Control(run), run


class GetTest(unittest.TestCase):
    def setUp(self):
        self.boards = world("w_j3").boards
        self.north = self.boards["north"]

    def get(self, path, mode="fake", **more):
        made, _ = control(self.boards, mode)
        return made.handle("POST", "/get", dict({"project": "north", "path": path}, **more))

    def test_the_four_reads_answer_as_the_board_gives_them_in_both_board_modes(self):
        for mode in ("fake", "http"):
            status, answer = self.get("companies/co-north/issues?status=%s&limit=500" % OPEN, mode)
            self.assertEqual((status, answer["status"]), (200, 200), answer)
            rows = {row["identifier"]: row for row in answer["body"]}
            self.assertIn("NTH-401", rows)
            self.assertEqual(rows["NTH-409"]["blockerAttention"]["sampleBlockerIdentifier"], "NTH-401")
            self.assertIn("activeRun", rows["NTH-402"])
            status, answer = self.get("companies/co-north/issues?labelId=%s" % trydata.LABELS["fdr_qa_1"], mode)
            self.assertEqual(answer["status"], 200, answer)
            self.assertTrue(answer["body"] and all("blockerAttention" in row for row in answer["body"]))
            status, answer = self.get("issues/id-NTH-409", mode)
            self.assertEqual([one["identifier"] for one in answer["body"]["blockedBy"]], ["NTH-401"])
            status, answer = self.get("companies/co-north/goals", mode)
            self.assertEqual([one["id"] for one in answer["body"]], ["goal-north-1", "goal-north-2"])
            status, answer = self.get("issues/id-NTH-415/comments", mode)
            self.assertEqual(answer["status"], 200)
            self.assertEqual(answer["body"][0]["body"], "Which of the two should this use?")
            self.assertEqual((answer["project"], answer["path"]), ("north", "issues/id-NTH-415/comments"))

    def test_it_is_read_by_get_too_with_the_path_quoted(self):
        made, _ = control(self.boards)
        status, answer = made.handle("GET", "/get?project=north&path=" + quote("companies/co-north/issues?status=todo&limit=2", safe=""),
                                     None)
        self.assertEqual((status, answer["status"], len(answer["body"])), (200, 200, 2), answer)

    def test_a_look_is_not_counted_and_moves_nothing_the_service_reads(self):
        before, seen = self.north.counts(), dict(self.north._comments_seen)
        self.north.comments_by_issue.setdefault("id-NTH-1", []).append({"id": "c-new", "body": "x", "createdAt": trydata.at(NOW)})
        for path in ("companies/co-north/issues?status=%s&limit=500" % OPEN, "companies/co-north/issues?labelId=label-1",
                     "issues/id-NTH-1", "companies/co-north/goals", "issues/id-NTH-1/comments"):
            self.assertEqual(self.get(path)[0], 200, path)
        self.assertEqual(self.north.counts(), before)
        self.assertEqual(self.north._comments_seen, seen)
        self.north.labels()                                  # the service's own calls are counted as before
        self.assertEqual(self.north.counts().get("labels", 0), before.get("labels", 0) + 1)

    def test_only_get_is_done_and_the_rest_is_refused_in_words(self):
        status, answer = self.get("issues/id-NTH-1", method="PATCH")
        self.assertEqual(status, 400)
        self.assertIn("GET", answer["error"])
        self.assertEqual(self.get("issues/id-NTH-1", method="GET")[0], 200)
        for path in ("/issues/id-NTH-1", "https://board.example.test/api/issues/id-NTH-1", "", None):
            status, answer = self.get(path)
            self.assertEqual(status, 400, path)
            self.assertIn("after /api/", answer["error"])
        status, answer = self.get("companies/co-north/issues?status=todo&limit=many")     # said in a sentence, not a traceback
        self.assertEqual(status, 400, answer)
        self.assertIn("whole number", answer["error"])
        made, _ = control(self.boards)
        self.assertEqual(made.handle("POST", "/get", {"project": "east", "path": "issues/id-NTH-1"})[0], 400)
        self.assertEqual(made.handle("POST", "/get", {"project": "north", "path": "issues/id-NTH-1", "body": "{}"})[0], 400)

    def test_what_the_board_answers_when_it_fails_or_does_not_answer(self):
        self.north.issue_fails["id-NTH-1"] = "reading it fails"
        status, answer = self.get("issues/id-NTH-1")
        self.assertEqual((status, answer["status"], answer["body"]), (200, 502, {"error": "reading it fails"}))
        status, answer = self.get("issues/id-NTH-9999")
        self.assertEqual((status, answer["status"]), (200, 404))
        status, answer = self.get("companies/co-south/goals")              # another company's address
        self.assertEqual((answer["status"], answer["body"]), (404, None))
        self.north.down = True
        status, answer = self.get("issues/id-NTH-2")
        self.assertEqual(status, 200, answer)
        self.assertIsNone(answer["status"])
        self.assertIn("did not answer", answer["no_answer"])

    def test_a_sleep_waits_as_a_fresh_read_would_whatever_the_services_last_deadline(self):
        self.north.deadline = types.SimpleNamespace(remaining=lambda: 0.0)   # the service's last press, long spent
        self.north.sleep = {"issue": 0.05}
        status, answer = self.get("issues/id-NTH-1")
        self.assertEqual(answer["status"], 200, answer)

    def test_a_raw_answer_shows_with_board_http_and_text_that_is_not_json_is_given_as_text(self):
        made, run = control(self.boards, "http")
        run.transports["north"].raw["issues/id-NTH-1"] = (200, "[{")
        status, answer = made.handle("POST", "/get", {"project": "north", "path": "issues/id-NTH-1"})
        self.assertEqual((answer["status"], answer["body"], answer["text"]), (200, None, "[{"), answer)
        self.assertEqual(self.north.counts().get("raw", 0), 0)


class FrontCountTest(unittest.TestCase):
    def setUp(self):
        self.control, self.run = control({})

    def front(self, body):
        return self.control.handle("POST", "/front", body)

    def test_the_count_survives_a_front_call_that_only_asks(self):
        self.assertEqual(self.front({"hold": {"path": "/press", "seconds": 0.01}})[1]["held"], 0)
        self.run.hold.wait("POST", "/press?x=1", "before")
        self.run.hold.wait("GET", "/press", "before")                   # not the hold's: not held, not counted
        status, answer = self.front({})
        self.assertEqual((status, answer["held"], answer["hold"]["path"]), (200, 1, "/press"), answer)
        self.assertEqual(self.front({})[1]["held"], 1)
        self.assertEqual(self.control.handle("GET", "/front", None)[1]["held"], 1)

    def test_null_clears_and_keeps_the_count_until_the_next_hold(self):
        self.front({"hold": {"path": "/press", "seconds": 0.01}})
        self.run.hold.wait("POST", "/press", "before")
        status, answer = self.front({"hold": None})
        self.assertEqual((answer["hold"], answer["held"]), (None, 1))
        self.assertEqual(self.front({})[1]["held"], 1)
        self.run.hold.wait("POST", "/press", "before")                  # nothing held now
        self.assertEqual(self.front({})[1]["held"], 1)
        self.assertEqual(self.front({"hold": {"path": "/press", "seconds": 1}})[1]["held"], 0)

    def test_a_second_hold_is_refused_and_the_first_stands(self):
        self.front({"hold": {"path": "/press", "seconds": 40}})
        status, answer = self.front({"hold": {"path": "/note", "seconds": 5}})
        self.assertEqual(status, 400)
        self.assertIn('{"hold": null}', answer["error"])
        self.assertEqual(self.front({})[1]["hold"]["path"], "/press")
        self.assertEqual(self.front({"hold": {"path": "/press", "seconds": 400}})[0], 400)

    def test_nothing_held_reads_null_and_other_keys_are_refused(self):
        self.assertEqual(self.front({})[1], dict(self.front({})[1], hold=None, held=0))
        self.assertEqual(self.front({"hold": None, "seconds": 3})[0], 400)


if __name__ == "__main__":
    unittest.main()
