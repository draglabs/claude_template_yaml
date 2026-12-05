"""W-H13 fix 2: a store written by an earlier commit's code and reopened by the current code; a kept list written as given (test
only) and the kept lists forgotten; a stand-in model that fails as the real SDK does on text it cannot encode.

Like test_try_harness.py, these start real local processes on free loopback ports and stop them; no browser, no network."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import test_try_harness as h
from test_try_harness import REPO_ROOT, Run, TRY, refused_start, tryrun

sys.path.insert(0, TRY)


def harness_history():
    """The commit that added the harness, when the tests run in a git checkout that holds it and its parent; else None (an export of
    the tree, a clone without history): `old` reads commits of the checkout it runs from."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=REPO_ROOT, capture_output=True, text=True)
        if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(REPO_ROOT):
            return None
        added = subprocess.run(["git", "log", "--diff-filter=A", "--format=%H", "--", "qa_service/tools/try/tryrun.py"], cwd=REPO_ROOT,
                               capture_output=True, text=True).stdout.split()
        if not added or subprocess.run(["git", "rev-parse", "--verify", "--quiet", added[-1] + "^^{commit}"], cwd=REPO_ROOT,
                                       capture_output=True).returncode != 0:
            return None
        return added[-1]
    except OSError:
        return None


ADDED = harness_history()


def kept(run, project, sql, *args):
    with sqlite3.connect(os.path.join(run.dir, "data", project + ".sqlite3")) as conn:
        return conn.execute(sql, args).fetchall()


class StandInModelTest(unittest.TestCase):
    def request(self, words):
        from qa import model as m
        return m.Request("fixed", "board", ({"role": "user", "content": words},))

    def test_a_lone_half_fails_before_anything_is_sent_as_the_sdk_does(self):
        import trymodel
        from qa import model as m
        model = trymodel.TryModel()
        pieces = list(model.stream(self.request("hello \ud800"), 30))
        self.assertEqual([(one.kind, one.ending) for one in pieces], [(m.END, m.FAILED)])
        self.assertEqual(model.requests, [])                     # nothing reached "the API"
        whole = list(model.stream(self.request("hello 😀"), 30))
        self.assertEqual(whole[-1].ending, m.ENDED)
        self.assertEqual(len(model.requests), 1)

    def test_the_sdk_s_check_can_be_turned_off_to_send_the_half(self):
        import trymodel
        from qa import model as m
        model = trymodel.TryModel()
        model.sdk_encoding = False
        self.assertEqual(list(model.stream(self.request("hello \ud800"), 30))[-1].ending, m.ENDED)


class StoreActionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls)

    def test_a_kept_list_is_written_exactly_as_given_and_a_bad_table_is_refused(self):
        status, answer = self.try_run.ctl("kept", {"project": "south", "table": "board_list", "body": "{\"from\": \"before\"}"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(kept(self.try_run, "south", "select body, problem from board_list"), [('{"from": "before"}', "")])
        status, _ = self.try_run.ctl("kept", {"project": "south", "table": "repo_pulls", "key": "app", "body": "[]"})
        self.assertEqual(status, 200)
        self.assertEqual(kept(self.try_run, "south", "select body from repo_pulls where repo = 'app'"), [("[]",)])
        self.assertEqual(self.try_run.ctl("kept", {"project": "south", "table": "sessions", "body": "x"})[0], 400)
        self.assertEqual(self.try_run.ctl("kept", {"project": "south", "table": "repo_pulls", "body": "[]"})[0], 400)      # no key

    def test_the_readme_s_kept_examples_are_read_back_as_kept_and_a_body_the_service_does_not_read_is_said(self):
        import re
        with open(os.path.join(h.SERVICE, "README.md"), encoding="utf-8") as handle:
            recipes = [json.loads(one) for one in re.findall(r"`c kept '([^`]+)'`", handle.read())]
        self.assertEqual(sorted(one["table"] for one in recipes), sorted(["board_list", "accepted_list", "archive_list", "repo_pulls",
                                                                          "release_facts"]))
        for recipe in recipes:
            status, answer = self.try_run.ctl("kept", dict(recipe, project="north"))
            self.assertEqual((status, answer.get("read_as_kept")), (200, True), recipe["table"])
            query = "kept?project=north&table=%s%s" % (recipe["table"], "&key=" + recipe["key"] if "key" in recipe else "")
            status, back = self.try_run.ctl(query)          # what is kept, as text, to change and write again
            self.assertEqual((status, back["body"], back["read_as_kept"]), (200, recipe["body"], True), recipe["table"])
        for table, body in (("board_list", "{\"tickets\": []}"), ("board_list", "[]"), ("accepted_list", "[{}]"), ("archive_list", "[]"),
                            ("board_list", "{\"labels\": {}, \"projects\": {}, \"tickets\": [], \"refusal\": \"half \\ud800\"}")):
            self.assertEqual(self.try_run.ctl("kept", {"project": "north", "table": table, "body": body})[1]["read_as_kept"], False, body)
        self.assertEqual(self.try_run.ctl("kept?project=north&table=sessions")[0], 400)

    def test_a_kept_list_of_the_readme_is_what_the_page_shows_when_the_board_cannot_be_read(self):
        import re
        with open(os.path.join(h.SERVICE, "README.md"), encoding="utf-8") as handle:
            recipe = next(one for one in map(json.loads, re.findall(r"`c kept '([^`]+)'`", handle.read())) if one["table"] == "board_list")
        run = Run(self)
        run.ctl("forget", {"project": "south"})
        run.ctl("board", {"project": "south", "dead": True})
        page = run.browser("south")
        page.sign_in("presser", run.users["south"]["presser"])
        self.assertIn("The board cannot be reached", page.request("/")[1])          # nothing kept
        run.ctl("clock", {"forward": 60})
        self.assertEqual(run.ctl("kept", dict(recipe, project="south"))[1]["read_as_kept"], True)
        run.ctl("clock", {"forward": 600})          # the kept list is old: the page asks the board, which does not answer
        run.ctl("read", {"project": "south"})
        text = " ".join(re.sub(r"<[^>]+>", " ", page.request("/")[1]).split())
        self.assertNotIn("The board cannot be reached", text)
        self.assertIn("so this is the last list it gave", text)

    def test_forget_leaves_no_list_kept(self):
        self.assertTrue(kept(self.try_run, "north", "select body from board_list where body is not null"))
        status, answer = self.try_run.ctl("forget", {"project": "north"})
        self.assertEqual(status, 200, answer)
        for table in ("board_list", "repo_pulls", "archive_list", "accepted_list"):
            self.assertEqual(kept(self.try_run, "north", "select * from %s" % table), [], table)
        self.assertEqual(self.try_run.ctl("forget", {"project": "north", "tables": ["sessions"]})[0], 400)


@unittest.skipUnless(ADDED, "`old` starts a commit of the checkout it runs from: these tests are not run in a git checkout holding "
                            "the commit that added the harness and the one before it")
class OldStoreTest(unittest.TestCase):
    def commit(self, which):
        return subprocess.run(["git", "rev-parse", which], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()

    def test_a_store_written_by_a_commit_s_code_is_reopened_by_the_current_code(self):
        base = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, base, True)
        directory = os.path.join(base, "old")
        done = tryrun("old", "--dir", directory, "--commit", self.commit("HEAD"), "--no-front")
        self.addCleanup(tryrun, "stop", "--dir", os.path.join(directory, "run"), check=False)
        self.assertIn('"pid"', done.stdout)
        self.assertTrue(os.path.isfile(os.path.join(directory, "code", "qa_service", "qa", "store.py")))
        tryrun("upgrade", "--dir", directory, "--no-front", "--draft", "north:NTH-3:2:a draft written by the old code")
        with open(os.path.join(directory, "run", "run.json")) as handle:
            info = json.load(handle)
        self.assertEqual(info["reused"], True)
        self.assertNotIn(os.path.join(directory, "code"), subprocess.run(["ps", "-p", str(info["pid"]), "-o", "command="],
                                                                        capture_output=True, text=True).stdout)
        with sqlite3.connect(os.path.join(directory, "run", "data", "north.sqlite3")) as conn:
            self.assertEqual(conn.execute("select body from drafts where ticket = 'id-NTH-3'").fetchall(), [("a draft written by the old code",)])
            self.assertEqual(sorted(state for (state,) in conn.execute("select state from presses")), ["done", "unconfirmed"])
        page = h.Page(info["ports"]["service"], "qa.north.example.test")
        with open(os.path.join(directory, "run", "users.json")) as handle:
            self.assertEqual(page.sign_in("presser", json.load(handle)["north"]["presser"]), 303)
        text = page.request("/")[1]
        self.assertIn("a draft written by the old code", text)
        self.assertIn("NTH-1", text)

    def test_a_commit_from_before_the_harness_is_refused_in_words(self):
        directory = os.path.join(tempfile.mkdtemp(prefix="try-test-"), "old")
        self.addCleanup(shutil.rmtree, os.path.dirname(directory), True)
        done = refused_start(self, directory, "--commit", ADDED + "^", "--no-front", command="old", run=os.path.join(directory, "run"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("has no try harness", done.stderr)
        self.assertIn("cli.main", done.stderr)
        self.assertFalse(os.path.exists(directory))


if __name__ == "__main__":
    unittest.main()
