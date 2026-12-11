"""W-J2 fix 1 in the try harness: the stand-in board can answer an update with the ticket whole (`answers_whole`, as the live board
does), so a press against a ticket with a long description keeps the board's answer cut at its 2000 characters, and is `landed`; a
row the carry-over left `unknown` is carried again at the next open (a restart); a store written by 12d858d (main before W-J2) whose
press kept such an answer is `landed` after `upgrade`.

Like test_try_harness.py, these start real local processes on free loopback ports and stop them; no browser, no network."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import test_try_harness as h
from test_try_harness import REPO_ROOT, Run, TRY, tryrun

sys.path.insert(0, TRY)

LONG = "## What\n\n" + "A made-up line of the ticket's description, long enough to matter.\n" * 60
BEFORE_W_J2 = "12d858d"


def press_form(page, ticket):
    """The fields the page's form for that ticket carries (its stay among them), and the page's token."""
    fields = dict(re.findall(r'name="(tab|round|stay)" value="([^"]*)"',
                             page[page.index('name="ticket" value="%s"' % ticket):][:600]))
    return dict(fields, ticket=ticket, csrf_token=re.search(r'name="csrf_token" value="([^"]+)"', page).group(1))


def press(page, ticket, kind):
    _, drawn = page.request("/")
    return page.request("/press", dict(press_form(drawn, ticket), kind=kind))


def kept(directory, project, ticket):
    with sqlite3.connect(os.path.join(directory, "data", project + ".sqlite3")) as conn:
        return conn.execute("select state, length(answer), substr(answer, 1, 1), outcome from presses where ticket = ? order by id desc "
                            "limit 1", (ticket,)).fetchone()


def words(page):
    """The page's text, with what changes at every draw (the token, the version a page polls against) taken out."""
    text = re.sub(r'name="csrf_token" value="[^"]+"', "", page)
    return re.sub(r'data-qa-version="[^"]*"', "", text)


class AnswersWholeTest(unittest.TestCase):
    def test_off_by_default_and_set_by_the_control(self):
        run = Run(self)
        status, knobs = run.ctl("board", {"project": "north"})
        self.assertEqual((status, knobs["answers_whole"]), (200, False))
        self.assertEqual(run.ctl("board", {"project": "north", "answers_whole": True})[1]["answers_whole"], True)
        self.assertEqual(run.ctl("board", {"project": "north", "answers_whole": "yes"})[0], 400)

    def test_the_board_answers_an_update_with_the_ticket_as_it_stands_after_it(self):
        import tryboard
        board = tryboard.TryBoard("company-north", "NTH")
        board.issues["id-NTH-3"] = {"id": "id-NTH-3", "identifier": "NTH-3", "description": LONG, "labels": [], "status": "todo"}
        self.assertNotIn("description", board.update_issue("id-NTH-3", comment="x", label_ids=[]).value)
        board.answers_whole = True
        answer = board.update_issue("id-NTH-3", comment="x", label_ids=[])
        self.assertEqual((answer.value["identifier"], answer.value["description"]), ("NTH-3", LONG))
        self.assertGreater(len(json.dumps(answer.value)), 2000)

    def test_a_press_answered_whole_is_kept_cut_and_landed_and_carried_again_from_unknown_at_a_restart(self):
        for mode in ("fake", "http"):
            with self.subTest(mode):
                run = Run(self, "--board", mode)
                run.ctl("board", {"project": "north", "answers_whole": True})
                run.ctl("ticket", {"project": "north", "identifier": "NTH-3", "set": {"description": LONG}})
                page = run.browser("north")
                page.sign_in("presser", run.users["north"]["presser"])
                self.assertIn(press(page, "id-NTH-3", "accept")[0], (200, 303))
                self.assertEqual(kept(run.dir, "north", "id-NTH-3"), ("done", 2000, "{", "landed"))
                run.ctl("read", {"project": "north"})          # the page after the press, from a list read since
                page.request("/")                              # the press's own result sentence, said once
                before = words(page.request("/")[1])
                with sqlite3.connect(os.path.join(run.dir, "data", "north.sqlite3")) as conn:
                    conn.execute("update presses set outcome = 'unknown' where ticket = 'id-NTH-3'")
                self.assertEqual(run.ctl("restart", {})[0], 200)
                self.assertEqual(kept(run.dir, "north", "id-NTH-3"), ("done", 2000, "{", "landed"))
                run.ctl("read", {"project": "north"})
                self.assertEqual(words(page.request("/")[1]), before)


def has_commit(which):
    try:
        return subprocess.run(["git", "cat-file", "-e", which + "^{commit}"], cwd=REPO_ROOT, capture_output=True).returncode == 0
    except OSError:
        return False


@unittest.skipUnless(has_commit(BEFORE_W_J2), "`old` starts a commit of the checkout it runs from: %s is not in this one" % BEFORE_W_J2)
class UpgradeTest(unittest.TestCase):
    def test_a_press_12d858d_kept_with_the_board_s_answer_cut_is_landed_after_upgrade(self):
        base = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, base, True)
        directory = os.path.join(base, "old")
        tryrun("old", "--dir", directory, "--commit", BEFORE_W_J2, "--no-front", "--board", "http")
        run = os.path.join(directory, "run")
        self.addCleanup(tryrun, "stop", "--dir", run, check=False)
        with open(os.path.join(run, "run.json")) as handle:
            info = json.load(handle)
        with open(os.path.join(run, "users.json")) as handle:
            password = json.load(handle)["north"]["presser"]
        ticket = {"id": "id-NTH-3", "identifier": "NTH-3", "description": LONG, "status": "in_progress", "labels": []}
        tryrun("ctl", "--dir", run, "raw", json.dumps({"source": "board", "project": "north", "path": "issues/id-NTH-3", "method": "PATCH",
                                                      "status": 200, "body": json.dumps(ticket)}))
        page = h.Page(info["ports"]["service"], info["projects"]["north"]["qa_host"])
        self.assertEqual(page.sign_in("presser", password), 303)
        press(page, "id-NTH-3", "accept")
        with sqlite3.connect(os.path.join(run, "data", "north.sqlite3")) as conn:
            self.assertEqual(conn.execute("select state, length(answer) from presses where ticket = 'id-NTH-3'").fetchall(), [("done", 2000)])
            self.assertNotIn("outcome", {one[1] for one in conn.execute("pragma table_info(presses)")})        # 12d858d's store
        tryrun("upgrade", "--dir", directory, "--no-front", "--board", "http")
        self.assertEqual(kept(run, "north", "id-NTH-3"), ("done", 2000, "{", "landed"))


if __name__ == "__main__":
    unittest.main()
