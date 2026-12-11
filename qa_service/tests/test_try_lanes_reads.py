"""W-J4 in the try harness: one real run with the lanes' data (`--with w_j3`) and the board read through the real reader (`--board http`).
The control's `read` reads the lanes' step with the view while the switch is on (and alone, kind `lanes`), `counts` shows its two calls,
and `kept` shows what the service keeps of them (table `open_tickets`), which `forget` forgets."""
import json
import unittest

from test_try_harness import Run


class LanesReadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls, "--with", "w_j3", "--board", "http")

    def ctl(self, action, body=None, method=None):
        status, answer = self.try_run.ctl(action, body, method=method)
        self.assertEqual(status, 200, answer)
        return answer

    def counted(self):
        north = self.ctl("counts")["counts"]["north"]
        return north.get("open_tickets", 0), north.get("goals", 0)

    def kept(self):
        return self.ctl("kept?project=north&table=open_tickets")

    def test_off_nothing_then_on_the_two_reads_and_what_is_kept(self):
        self.ctl("switch", {"project": "north", "name": "lanes", "on": False})
        self.ctl("counts", {"reset": True})
        self.ctl("read", {"project": "north"})
        self.assertEqual(self.counted(), (0, 0))
        self.assertIsNone(self.kept()["body"])
        self.ctl("switch", {"project": "north", "name": "lanes", "on": True})
        self.ctl("read", {"project": "north"})
        self.assertEqual(self.counted(), (1, 1))
        found = self.kept()
        self.assertTrue(found["read_as_kept"])
        body = json.loads(found["body"])
        by_name = {one["identifier"]: one for one in body["tickets"]}
        self.assertEqual(by_name["NTH-403"]["holder"], "FW_Orchestrator")
        self.assertEqual(by_name["NTH-409"]["blocker"], "NTH-401")
        self.assertEqual(by_name["NTH-402"]["run_active"], True)
        self.assertEqual([goal[1] for goal in body["goals"]], ["exec-try-first", "exec-try-second"])
        self.ctl("read", {"project": "north", "kinds": ["lanes"]})
        self.assertEqual(self.counted(), (2, 2))
        found = self.kept()
        self.assertEqual((found["problem"], found["tried_at"]), ("", found["read_at"]))
        # the list fails: `kept` says why and when it was tried, beside the tickets last read
        self.ctl("board", {"project": "north", "fail": {"open_tickets": "the open list failed"}})
        self.ctl("read", {"project": "north", "kinds": ["lanes"]})
        failed = self.kept()
        self.assertIn("HTTP 500", failed["problem"])          # over HTTP the stand-in fails the call; the reader says what it got
        self.assertEqual(failed["read_at"], found["read_at"])
        self.assertIsNotNone(failed["tried_at"])
        self.assertEqual(sorted(one["identifier"] for one in json.loads(failed["body"])["tickets"]), sorted(by_name))
        self.ctl("board", {"project": "north", "fail": {}})
        self.ctl("forget", {"project": "north", "tables": ["open_tickets"]})
        self.assertIsNone(self.kept()["body"])
        self.ctl("switch", {"project": "north", "name": "lanes", "on": False})


if __name__ == "__main__":
    unittest.main()
