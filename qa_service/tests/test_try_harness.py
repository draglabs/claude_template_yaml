"""W-H13: the try harness (qa_service/tools/try/). It starts the service with the stand-in board, model and git host and the standard
data, in a working directory and on loopback ports the caller names; its control address moves the clock, makes the board slow or
failing, adds or changes a ticket, switches a feature and counts the board's calls; it stops only its own process.

These tests start real local processes on free loopback ports and stop them. They need no browser, no network and no `openssl`: the
TLS front is left out (`--no-front`), except in the one test that needs it, which is skipped in words when `openssl` is missing."""
import http.cookies
import json
import os
import re
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(SERVICE)
TRY = os.path.join(SERVICE, "tools", "try")
TRYRUN = os.path.join(TRY, "tryrun.py")
sys.path.insert(0, TRY)
sys.path.insert(0, SERVICE)


def free_port():
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def tryrun(*args, check=True):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, TRYRUN] + list(args), capture_output=True, text=True, env=env, timeout=120)
    if check and done.returncode != 0:
        raise AssertionError("tryrun %s failed (%d): %s %s" % (" ".join(args), done.returncode, done.stdout, done.stderr))
    return done


def refused_start(case, directory, *options, command="start", run=None):
    """A start that the test expects to be refused. Should it start all the same, its run (in `run`, by default the directory) is
    stopped at cleanup, so a failing test leaves no process."""
    case.addCleanup(tryrun, "stop", "--dir", run or directory, check=False)
    return tryrun(command, "--dir", directory, *options, check=False)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


NONE = "is not a declared switch: the switches are lane-tag-filter"       # W-J23: the one switch declared


class Run:
    """One try run in a fresh temporary directory (or in `directory`, beside another run's): started, then stopped at cleanup. The
    stop is asked for before the start, so a start that fails half way leaves no process either."""

    def __init__(self, case, *options, directory=None):
        cleanup = case.addClassCleanup if isinstance(case, type) else case.addCleanup
        self.dir = directory or os.path.join(tempfile.mkdtemp(prefix="try-test-"), "run")
        cleanup(shutil.rmtree, os.path.dirname(self.dir), True)
        self.ports = {"service": free_port(), "control": free_port()}
        cleanup(self.stop)
        tryrun("start", "--dir", self.dir, "--service-port", str(self.ports["service"]), "--control-port", str(self.ports["control"]),
               "--no-front", *options)
        with open(os.path.join(self.dir, "run.json")) as handle:
            self.info = json.load(handle)
        with open(os.path.join(self.dir, "users.json")) as handle:
            self.users = json.load(handle)

    def stop(self):
        if os.path.exists(os.path.join(self.dir, "run.json")):
            tryrun("stop", "--dir", self.dir, check=False)

    def ctl(self, action, body=None, token=None, method=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request("http://127.0.0.1:%d/%s" % (self.ports["control"], action), data=data,
                                         method=method or ("POST" if data is not None else "GET"),
                                         headers={"X-Try-Token": token if token is not None else self.info["token"],
                                                  "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read().decode())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read().decode() or "{}")

    def browser(self, project):
        return Page(self.ports["service"], self.info["projects"][project]["qa_host"])


class Page:
    """Plain HTTP to the service's own port, as a browser behind the front would send it: the Host header names the project, the
    session cookie (sent Secure, so a client over plain HTTP keeps it by hand) is sent back, and a form post carries its Origin."""

    def __init__(self, port, host):
        self.port, self.host, self.cookies = port, host, {}

    def request(self, path, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        headers = {"Host": self.host}
        if self.cookies:
            headers["Cookie"] = "; ".join("%s=%s" % pair for pair in self.cookies.items())
        if form is not None:
            headers["Origin"] = "https://" + self.host
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        opener = urllib.request.build_opener(NoRedirect)
        try:
            response = opener.open(urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, headers=headers), timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            for raw in response.headers.get_all("Set-Cookie") or ():
                cookie = http.cookies.SimpleCookie()
                cookie.load(raw)
                for name, morsel in cookie.items():
                    self.cookies[name] = morsel.value
            return response.status, response.read().decode("utf-8")

    def sign_in(self, user, password):
        _, page = self.request("/signin")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        status, _ = self.request("/signin", {"username": user, "password": password, "csrf_token": token})
        return status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class StartAndStopTest(unittest.TestCase):
    def test_start_writes_its_pid_in_the_directory_serves_two_projects_and_stop_ends_only_that_process(self):
        run = Run(self)
        pid = run.info["pid"]
        self.assertTrue(alive(pid))
        with open(os.path.join(run.dir, "pids", "run.pid")) as handle:
            self.assertEqual(handle.read().strip(), str(pid))
        self.assertEqual(sorted(run.info["projects"]), ["north", "south"])
        self.assertEqual(stat.S_IMODE(os.stat(run.dir).st_mode), 0o700)          # only the user reads the run's files
        for name in ("run.json", "users.json", os.path.join("secrets", "north.json")):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(run.dir, name)).st_mode), 0o600, name)
        for project in ("north", "south"):
            self.assertEqual(run.browser(project).request("/healthz"), (200, '{"ok": true}'))
        tryrun("stop", "--dir", run.dir)
        deadline = time.time() + 10
        while alive(pid) and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(alive(pid))
        self.assertFalse(os.path.exists(os.path.join(run.dir, "pids", "run.pid")))

    def test_stop_ends_no_process_that_is_not_this_run_s_whatever_its_pid_file_says(self):
        one = Run(self)
        other = Run(self, directory=one.dir + "2")          # another run, whose directory begins with this one's
        for run in (one, other):          # the pid file is forged below: these two are ended by the ids this test started
            self.addCleanup(lambda pid=run.info["pid"]: alive(pid) and os.kill(pid, signal.SIGTERM))
        pid_file = os.path.join(one.dir, "pids", "run.pid")
        with open(pid_file, "w") as handle:
            handle.write("%d\n" % other.info["pid"])
        said = tryrun("stop", "--dir", one.dir).stdout
        self.assertIn("nothing was stopped", said)
        self.assertIn("is running, but it is not this run's", said)          # what is true: it had not ended
        self.assertNotIn("ended", said)
        self.assertTrue(alive(other.info["pid"]))
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        with open(pid_file, "w") as handle:
            handle.write("%d\n" % gone.pid)
        said = tryrun("stop", "--dir", one.dir).stdout
        self.assertIn("has ended", said)
        self.assertIn("nothing was stopped", said)
        self.assertEqual(other.ctl("state")[0], 200)
        for written in ("not a number", "-1", "0"):
            with open(pid_file, "w") as handle:
                handle.write(written + "\n")
            refused = tryrun("stop", "--dir", one.dir, check=False)
            self.assertEqual(refused.returncode, 2, written)
            self.assertIn("does not hold a process id", refused.stderr)
            self.assertNotIn("Traceback", refused.stderr)
        self.assertTrue(alive(one.info["pid"]))
        with open(pid_file, "w") as handle:
            handle.write("%d\n" % one.info["pid"])
        self.assertIn("stopped the try run", tryrun("stop", "--dir", one.dir).stdout)
        self.assertTrue(alive(other.info["pid"]))

    def test_two_runs_side_by_side_do_not_touch_each_other(self):
        one, two = Run(self), Run(self)
        self.assertNotEqual(one.info["token"], two.info["token"])
        self.assertEqual(one.ctl("ticket", {"project": "north", "identifier": "NTH-77", "round": "1", "set": {"title": "Only in one"}})[0], 200)
        self.assertEqual(one.ctl("clock", {"forward": 600})[1]["clock_offset"], 600)
        self.assertEqual(two.ctl("clock")[1]["clock_offset"], 0)
        self.assertEqual(two.ctl("ticket?project=north&identifier=NTH-77")[0], 404)
        self.assertEqual(one.ctl("state", token=two.info["token"])[0], 403)      # one run's token does not drive the other
        tryrun("stop", "--dir", one.dir)
        self.assertEqual(two.browser("north").request("/healthz")[0], 200)
        self.assertEqual(two.ctl("state")[0], 200)

    def test_start_refuses_a_directory_in_the_repo_checkout_and_one_already_used(self):
        self.addCleanup(shutil.rmtree, os.path.join(SERVICE, "try-run-here"), True)
        inside = refused_start(self, os.path.join(SERVICE, "try-run-here"), "--no-front")
        self.assertNotEqual(inside.returncode, 0)
        self.assertIn("inside the repo checkout", inside.stderr)
        self.assertFalse(os.path.exists(os.path.join(SERVICE, "try-run-here")))
        used = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, used, True)
        open(os.path.join(used, "left-over"), "w").close()
        again = refused_start(self, used, "--no-front")
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("not empty", again.stderr)


class RefusalsTest(unittest.TestCase):
    def test_the_harness_names_no_real_project_and_no_address_outside_example_test(self):
        import test_no_project_knowledge as knowledge
        checked = 0
        for name in sorted(os.listdir(TRY)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(TRY, name), encoding="utf-8") as handle:
                text = handle.read()
            checked += 1
            self.assertEqual([one for one in knowledge.REAL if one in text.lower()], [], name)
            # A host built from a pattern ("https://dev.%s.%s") is left out: its parts are the made-up domain, checked at start.
            hosts = {host.lower().rstrip(".") for host, pattern in re.findall(r"https?://([A-Za-z0-9.-]+)([%{]?)", text) if not pattern}
            self.assertEqual(sorted(host for host in hosts if host not in ("example.test", "127.0.0.1") and not host.endswith(".example.test")), [], name)
        self.assertGreaterEqual(checked, 7)

    def test_an_address_that_is_not_a_stand_in_is_refused(self):
        import trydata
        good = trydata.registration("north")
        trydata.refuse_unless_stand_in([good])
        for path, value in ((("board", "base_url"), "https://board.real-company.com"), (("git_api_url",), "https://gitlab.com/api/v4"),
                            (("qa_host",), "qa.north.com"), (("dev_origins",), ["https://dev.north.com"]),
                            (("repos",), [dict(good["repos"][0], dev_status_url="https://dev.north.com/qa/status")])):
            bad = json.loads(json.dumps(good))
            holder = bad
            for key in path[:-1]:
                holder = holder[key]
            holder[path[-1]] = value
            with self.assertRaises(trydata.NotAStandIn, msg=path):
                trydata.refuse_unless_stand_in([bad])

    def test_the_stand_in_transport_answers_no_other_address(self):
        import tryboard
        from qa.transport import TransportError
        transport = tryboard.StandInTransport(tryboard.TryBoard("co-north", "NTH"), "co-north")
        with self.assertRaises(TransportError):
            transport.get("https://board.real-company.com/api/cli-auth/me", {}, 5)


class ControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.try_run = Run(cls, "--short-periods")

    def signed_in(self, project="north", user="presser"):
        page = self.try_run.browser(project)
        self.assertEqual(page.sign_in(user, self.try_run.users[project][user]), 303)
        return page

    def test_the_control_answers_only_with_the_run_s_token(self):
        self.assertEqual(self.try_run.ctl("state", token="")[0], 403)
        self.assertEqual(self.try_run.ctl("state", token="not-the-token")[0], 403)
        self.assertEqual(self.try_run.ctl("state", token="\xff\xfe")[0], 403)          # not ASCII: refused, as any wrong token
        self.assertEqual(self.try_run.ctl("state?token=" + self.try_run.info["token"], token="")[0], 403)      # the header only
        status, state = self.try_run.ctl("state")
        self.assertEqual(status, 200)
        self.assertEqual(state["board"], "fake")
        self.assertIn("clock_offset", state)

    def test_the_standard_data_is_on_the_page(self):
        status, page = self.signed_in().request("/")
        self.assertEqual(status, 200)
        for identifier in ("NTH-1", "NTH-2", "NTH-3", "NTH-4", "NTH-20", "NTH-21"):
            self.assertIn(identifier, page)
        status, page = self.signed_in("south").request("/")
        self.assertIn("STH-1", page)

    def test_the_standard_pull_request_is_drawn_and_the_status_page_says_nothing_failed(self):
        page = self.signed_in()
        page.request("/")
        self.try_run.ctl("read", {"project": "north"})
        self.assertIn("The change for NTH-1", page.request("/")[1])
        page.request("/status")
        self.try_run.ctl("read", {"project": "north"})
        status = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.request("/status")[1]))
        for words in ("not answering", "the fake has no", "Not known"):
            self.assertNotIn(words, status)

    def test_a_pull_request_is_added_and_drawn_and_a_wrong_state_is_refused(self):
        status, answer = self.try_run.ctl("pull", {"project": "north", "repo": "site", "number": 12, "identifier": "NTH-5", "state": "merged"})
        self.assertEqual((status, answer["pulls"]), (200, [12]))
        self.assertEqual(self.try_run.ctl("pull", {"project": "north", "repo": "site", "number": 13, "identifier": "NTH-5", "state": "opened"})[0], 400)
        self.try_run.ctl("clock", {"forward": 700})          # the kept pull requests are read again after ten minutes
        page = self.signed_in()
        page.request("/")
        self.try_run.ctl("read", {"project": "north"})
        self.assertIn("The change for NTH-5", page.request("/")[1])

    def test_a_board_call_made_to_wait_waits_for_real(self):
        self.try_run.ctl("board", {"project": "south", "sleep": {"who_am_i": 0.5}})
        try:
            began = time.time()
            self.assertEqual(self.try_run.ctl("read", {"project": "south"})[0], 200)
            self.assertGreaterEqual(time.time() - began, 0.5)
        finally:
            self.try_run.ctl("board", {"project": "south", "sleep": {}})

    def test_the_clock_moves_forward_and_says_where_it_is(self):
        before = self.try_run.ctl("clock")[1]["clock_offset"]
        status, moved = self.try_run.ctl("clock", {"forward": 120})
        self.assertEqual(status, 200)
        self.assertEqual(moved["clock_offset"], before + 120)
        self.assertEqual(self.try_run.ctl("state")[1]["clock_offset"], before + 120)
        for never in (float("nan"), float("inf"), -1, "120", True):          # a clock moved by these would be wrong for good
            self.assertEqual(self.try_run.ctl("clock", {"forward": never})[0], 400, never)
        self.assertEqual(self.try_run.ctl("clock")[1]["clock_offset"], before + 120)

    def test_a_ticket_is_added_and_changed_and_the_page_shows_it(self):
        status, row = self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-60", "round": "2",
                                              "set": {"title": "A ticket added by the control"}})
        self.assertEqual(status, 200)
        self.assertEqual(row["ticket"]["identifier"], "NTH-60")
        self.assertEqual(self.try_run.ctl("read", {"project": "north"})[0], 200)      # the service reads the board now
        self.assertIn("A ticket added by the control", self.signed_in().request("/")[1])
        status, row = self.try_run.ctl("ticket", {"project": "north", "identifier": "NTH-60", "set": {"title": "Renamed"},
                                              "comment": {"body": "## What to try\nthe renamed one", "authorType": "agent"}})
        self.assertEqual(row["ticket"]["title"], "Renamed")
        self.assertEqual(self.try_run.ctl("ticket?project=north&identifier=NTH-60")[1]["comments"][-1]["body"], "## What to try\nthe renamed one")

    def test_the_view_keeps_itself_current_with_no_switch_and_the_removed_switch_is_no_name_it_knows(self):
        self.assertEqual(self.signed_in().request("/view/version")[0], 200)
        status, answer = self.try_run.ctl("switch", {"project": "north", "name": "self-refresh", "on": True})
        self.assertEqual(status, 400)
        self.assertIn("'self-refresh' %s" % NONE, answer.get("error", ""))

    def test_the_lanes_are_no_switch_the_control_knows_and_every_page_draws_them(self):
        # W-J16: `lanes` is gone; the control's `switch` refuses a name not declared in one sentence, naming those that are.
        status, answer = self.try_run.ctl("switch", {"project": "north", "name": "lanes", "on": True})
        self.assertEqual(status, 400)
        self.assertIn("'lanes' %s" % NONE, answer.get("error", ""))
        for project in ("north", "south"):
            self.assertIn('data-qa-wide="(min-width: 1100px)"', self.signed_in(project).request("/")[1])

    def test_the_lane_filter_is_switched_on_and_off_from_the_control(self):
        # W-J23: one project's switch; the other's page is as it was.
        try:
            status, answer = self.try_run.ctl("switch", {"project": "south", "name": "lane-tag-filter", "on": True})
            self.assertEqual((status, answer["switches"]), (200, {"lane-tag-filter": True}))
            self.assertIn('class="qa-lane-tag"', self.signed_in("south").request("/")[1])
            self.assertNotIn('class="qa-lane-tag"', self.signed_in("north").request("/")[1])
        finally:
            self.try_run.ctl("switch", {"project": "south", "name": "lane-tag-filter", "on": False})
        self.assertNotIn('class="qa-lane-tag"', self.signed_in("south").request("/")[1])

    def test_the_short_periods_are_on_the_page(self):
        page = self.signed_in("south").request("/")[1]
        self.assertIn("&#34;poll_ms&#34;: 2000", page)

    def test_the_board_s_calls_are_counted_and_the_count_is_reset(self):
        status, reset = self.try_run.ctl("counts", {"reset": True})
        self.assertEqual((status, reset["counts"]["north"]), (200, {}))         # counted under the control's lock, right after the reset
        self.signed_in().request("/")
        self.try_run.ctl("read", {"project": "north"})
        counts = self.try_run.ctl("counts")[1]["counts"]
        self.assertGreater(counts["north"].get("who_am_i", 0), 0)
        # Each project's board is counted by itself. What south's count holds is not asserted: a read behind an earlier page of
        # south may end after the reset (seen once in twenty runs of two copies at once).
        self.assertEqual(sorted(counts), ["north", "south"])

    def test_the_board_is_made_failing_then_answering(self):
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "fail": {"who_am_i": "the stand-in board is down"}})[0], 200)
        self.try_run.ctl("read", {"project": "south"})
        page = self.signed_in("south")
        self.assertIn("the stand-in board is down", page.request("/")[1])
        self.try_run.ctl("board", {"project": "south", "fail": {}})
        self.try_run.ctl("clock", {"forward": 60})          # a read that failed is not tried again for a few seconds
        self.try_run.ctl("read", {"project": "south"})
        self.assertNotIn("the stand-in board is down", page.request("/")[1])

    def test_the_board_is_made_slow_and_lose_answers_and_says_so(self):
        status, board = self.try_run.ctl("board", {"project": "south", "slow": [1, 50], "answer_lost": {"update_issue": "comment and label"}, "sleep": {"labels": 0.2}})
        self.assertEqual(status, 200)
        self.assertEqual((board["slow"], board["answer_lost"], board["sleep"]), ([1, 50], {"update_issue": "comment and label"}, {"labels": 0.2}))
        status, board = self.try_run.ctl("board", {"project": "south", "slow": None, "answer_lost": {}, "sleep": {}, "dead": False})
        self.assertEqual((board["slow"], board["answer_lost"], board["sleep"], board["dead"]), (None, {}, {}, False))
        self.assertEqual(self.try_run.ctl("board", {"project": "south", "slow": "fast"})[0], 400)

    def test_the_standard_data_has_a_pressed_and_a_held_ticket(self):
        page = self.signed_in().request("/")[1]
        state = self.try_run.ctl("state")[1]
        for project in ("north", "south"):
            self.assertEqual(sorted(state["seeded"][project]), ["held", "pressed"])
        self.assertIn(state["seeded"]["north"]["held"], page)
        self.assertIn(state["seeded"]["north"]["pressed"], page)

    def test_a_non_presser_signs_in_and_is_offered_no_press(self):
        page = self.signed_in(user="viewer").request("/")[1]
        self.assertIn("NTH-1", page)
        self.assertNotIn('name="kind" value="complete"', page)


class RestartTest(unittest.TestCase):
    def test_a_restart_keeps_the_data_the_clock_and_the_options(self):
        run = Run(self, "--short-periods")
        run.ctl("clock", {"forward": 300})
        run.ctl("ticket", {"project": "north", "identifier": "NTH-61", "round": "1", "set": {"title": "Kept across the restart"}})
        old = run.info["pid"]
        status, answer = run.ctl("restart", {})
        self.assertEqual(status, 200)
        self.assertEqual(answer["clock_offset"], 300)
        self.assertEqual(run.ctl("state")[1]["short_periods"], True)
        self.assertEqual(run.ctl("ticket?project=north&identifier=NTH-61")[1]["ticket"]["title"], "Kept across the restart")
        page = run.browser("north")
        page.sign_in("presser", run.users["north"]["presser"])
        self.assertIn("Kept across the restart", page.request("/")[1])
        with open(os.path.join(run.dir, "run.json")) as handle:
            self.assertEqual(json.load(handle)["pid"], old)


class HttpBoardTest(unittest.TestCase):
    def test_the_real_board_reader_reads_the_same_data_and_a_raw_answer(self):
        run = Run(self, "--board", "http")
        page = run.browser("north")
        page.sign_in("presser", run.users["north"]["presser"])
        self.assertIn("NTH-1", page.request("/")[1])
        # A title with a lone surrogate, sent as the board would (`\ud800` in its JSON): the real reader makes it U+FFFD.
        run.ctl("ticket", {"project": "north", "identifier": "NTH-62", "round": "1", "set": {"title": "Lone \ud800 surrogate"}})
        run.ctl("read", {"project": "north"})
        self.assertIn("Lone � surrogate", page.request("/")[1])
        status, _ = run.ctl("raw", {"project": "north", "path": "companies/co-north/issues?labelId=label-1", "status": 200, "body": "[{"})
        self.assertEqual(status, 200)
        run.ctl("read", {"project": "north"})
        self.assertIn("was not JSON", page.request("/")[1])
        run.ctl("raw", {"project": "north", "clear": True})


class BrowserHelperTest(unittest.TestCase):
    """The helper's refusals, in words, without a browser: the service's own tests never need Playwright."""

    def run_dir(self, front):
        directory = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, directory, True)
        with open(os.path.join(directory, "users.json"), "w") as handle:
            json.dump({}, handle)
        with open(os.path.join(directory, "run.json"), "w") as handle:
            json.dump({"front": front, "users": os.path.join(directory, "users.json"), "ports": {}, "projects": {}}, handle)
        return directory

    def test_it_refuses_a_run_with_no_front_and_a_missing_browsers_directory_and_says_how_to_get_playwright(self):
        import trybrowser
        with self.assertRaisesRegex(trybrowser.NoBrowser, "--no-front"):
            trybrowser.TryBrowser(self.run_dir(False), browsers=tempfile.gettempdir())
        with self.assertRaisesRegex(trybrowser.NoBrowser, "PLAYWRIGHT_BROWSERS_PATH"):
            trybrowser.TryBrowser(self.run_dir(True), browsers=os.path.join(tempfile.gettempdir(), "no-such-browsers-dir"))
        try:
            import playwright  # noqa: F401
        except ImportError:
            with self.assertRaisesRegex(trybrowser.NoBrowser, "pip install playwright"):
                trybrowser.TryBrowser(self.run_dir(True), browsers=tempfile.gettempdir())
        else:
            self.skipTest("Playwright is installed in this Python, so its absence cannot be shown here")


@unittest.skipUnless(shutil.which("openssl"), "the TLS front makes its certificate with `openssl`, which is not on PATH here")
class FrontTest(unittest.TestCase):
    def test_the_front_serves_the_project_over_https_on_its_made_up_host_and_a_framing_page_on_the_dev_host(self):
        base = tempfile.mkdtemp(prefix="try-test-")
        self.addCleanup(shutil.rmtree, base, True)
        directory, port = os.path.join(base, "run"), free_port()
        tryrun("start", "--dir", directory, "--port", str(port))
        self.addCleanup(tryrun, "stop", "--dir", directory)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        for host, path, expect in (("qa.north.example.test", "/healthz", '{"ok": true}'),
                                   ("dev.north.example.test", "/", "qa.north.example.test/bubble.js")):
            connection = __import__("http.client").client.HTTPSConnection("127.0.0.1", port, context=context, timeout=30)
            connection.request("GET", path, headers={"Host": host})
            answer = connection.getresponse()
            self.assertEqual(answer.status, 200, host)
            self.assertIn(expect, answer.read().decode())
            connection.close()


if __name__ == "__main__":
    unittest.main()
