"""The try run's one process, started by `tryrun.py start` (not by hand): the service with the stand-in board, model, git host and app
sites and the standard data, served on a loopback port; the control address; and the TLS front. Everything it writes is under the run's
directory. It reads its options from <dir>/run.json, which `tryrun.py start` wrote."""
from __future__ import annotations

import argparse
import dataclasses
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
from http.cookies import SimpleCookie
from urllib.parse import urlencode

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, SERVICE)
sys.path.insert(0, HERE)

import trycontrol  # noqa: E402
import trydata  # noqa: E402
import trysources  # noqa: E402
from trymodel import TryModel  # noqa: E402
from tryboard import StandInTransport, TryBoard  # noqa: E402
from qa.fakes.board import UPDATE_ONLY  # noqa: E402

# The page's periods in a run started with --short-periods: the poll every 2 s, its backoff at most 8 s, a said sentence kept 10 s, and
# the Archive's retries from 0.3 s. The service's own are in qa/fresh.py and qa/archive.py.
SHORT_PERIODS = dict(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300, 600, 1200, 2400, 4800),
                     pending_ms=(500, 1500, 4000), held_ms=(1000,) + (2000,) * 29,
                     # W-J8's floors, in step with the shorter watches: no longer than the shortest wait between two asks, or the first held one.
                     lists_floor_ms=1000, ticket_floor_ms=1000,
                     # W-J11's refused-press floor, shortened with them.
                     refused_floor_ms=1000)
# What each press kind presses, by round.
ROUND_OF = {"complete": "1", "accept": "2", "accept_keep": "2", "write": "planning", "cut": "planning"}
# What `read` may be asked to read: "view" is what an open of the view reads; the rest are the refresher's steps by name.
READ_KINDS = ("view", "board", "runs", "apps", "pulls", "archive", "accepted", "git", "lanes")
# Password hashes of the stand-in users are cheap (scrypt N=16), so a sign-in is fast; the floor is lowered to match, for this run only.
HASH_N, MIN_N = 16, 2


class Clock:
    """The run's clock: the wall clock, moved forward by the control (`offset`). The service, its budgets and the board read it."""

    def __init__(self, offset: float = 0.0):
        self.offset = offset
        self._lock = threading.Lock()

    @property
    def now(self) -> float:
        return time.time() + self.offset

    def __call__(self) -> float:
        return self.now

    def monotonic(self) -> float:
        return time.monotonic() + self.offset

    def forward(self, seconds: float) -> None:
        with self._lock:
            self.offset += seconds


class Switchable:
    """The WSGI app the server calls: the current App, replaced whole by a restart."""

    def __init__(self):
        self.app = None

    def __call__(self, environ, start_response):
        return self.app(environ, start_response)


def _write_json(path: str, value, mode: int) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=1, sort_keys=True)
    os.chmod(path, mode)


class Run:
    READ_KINDS = READ_KINDS
    def __init__(self, directory: str):
        from qa import signin
        from qa.fakes.services import FakeServices
        from qa.services import PagePeriods
        self.dir = directory
        with open(os.path.join(directory, "run.json"), encoding="utf-8") as handle:
            self.info = json.load(handle)
        self.clock = Clock()
        names = sorted(trydata.PROJECTS)
        registrations = [trydata.registration(name) for name in names]
        trydata.refuse_unless_stand_in(registrations)
        self.paths = {kind: os.path.join(directory, kind) for kind in ("projects", "secrets", "data")}
        # A reused run (upgrade): its store, users and presses are an earlier version's; the registrations and secrets are written
        # again as this version has them (the users' passwords are the same), and nothing is pressed at start.
        self.reused = bool(self.info.get("reused"))
        for path in self.paths.values():
            os.makedirs(path, mode=0o700, exist_ok=self.reused)
        with open(os.path.join(directory, "users.json"), encoding="utf-8") as handle:
            users = json.load(handle)
        for one in registrations:
            name = one["project"]
            hashes = {user: signin.hash_password(password, signin.new_salt(), n=HASH_N, r=8, p=1) for user, password in users[name].items()}
            _write_json(os.path.join(self.paths["projects"], name + ".json"), one, 0o644)
            _write_json(os.path.join(self.paths["secrets"], name + ".json"), trydata.made_up_secrets(name, hashes), 0o600)

        self.fake = FakeServices(self.clock.monotonic)
        self.boards = {}
        for name in names:
            spec = trydata.PROJECTS[name]
            board = self.fake.boards[name] = TryBoard(spec["company"], spec["prefix"])
            board.label_ids = dict(trydata.LABELS)
            board.project_names = dict(spec["tabs"])
            board.agent_rows = [dict(one) for one in trydata.AGENTS]
            board.clock = self.clock
            board.reopens_on_comment = spec["reopens_on_comment"]
            self.boards[name] = board
        for name in names:
            self.fake.models[name] = TryModel()
        import tryfront
        self.hold = tryfront.Hold()          # what the TLS front holds (the control's `front`)
        self.githosts = {name: self.fake.githost(name) for name in names}
        self.appsites = {name: self.fake.appsite(name) for name in names}
        self.transports = {name: StandInTransport(self.boards[name], trydata.PROJECTS[name]["company"]) for name in names} \
            if self.info["board"] == "http" else {}
        self.sources = {key: self.info.get(key, "fake") for key in ("githost", "apps", "webhook")}
        self.git_transports = {name: trysources.GitTransport(self.githosts[name], trydata.GIT_API_URL) for name in names} \
            if self.sources["githost"] == "http" else {}
        self.app_transports = {name: trysources.AppTransport(self.appsites[name], {
            address: (repo["name"], environment) for repo in trydata.registration(name)["repos"]
            for key, environment in (("dev_status_url", "dev"), ("prod_status_url", "production")) if key in repo
            for address in (repo[key],)}) for name in names} if self.sources["apps"] == "http" else {}
        self.webhook_transports = {name: trysources.WebhookTransport(address) for name, address in trydata.WEBHOOK.items()} \
            if self.sources["webhook"] == "http" else {}
        world = trydata.World(self.boards, self.githosts, self.appsites, self.clock.now)
        trydata.fill(world, self.info["with"])
        self.planned_seeds = {name: [] for name in world.seeds} if self.reused else world.seeds
        self.seeded = {name: {} for name in names}

        periods = PagePeriods(**SHORT_PERIODS) if self.info["short_periods"] else None
        replaced = dict(board_for=self._board_for, behind=self._behind, later=self._later, page_periods=periods)
        if self.git_transports:
            replaced["githost_for"] = self._githost_for
        if self.app_transports:
            replaced["appsite_for"] = self._appsite_for
        if self.webhook_transports:
            replaced["webhook_for"] = self._webhook_for
        self.services = dataclasses.replace(self.fake.services, **replaced)
        self.wsgi = Switchable()
        self._running, self._running_lock = set(), threading.Lock()
        self.generation = 0          # how many times the app was built again (restart): a timer of an older app does nothing

    # --- what the service is given ---

    def _board_for(self, project, deadline):
        name = project.registration.project
        board = self.boards[name]
        board.deadline = deadline
        if not self.transports:
            return board
        from qa.board_http import HttpBoard
        from qa.services import BOARD_TIMEOUT_S
        registration = project.registration.board
        return HttpBoard(registration.base_url, registration.company, project.secrets.board_key, self.transports[name], deadline,
                         BOARD_TIMEOUT_S, project.secrets.all_values())

    def _githost_for(self, project, deadline):
        from qa.githost_http import HttpGitHost
        from qa.services import GIT_TIMEOUT_S
        registration = project.registration
        return HttpGitHost(registration.git_api_url, registration.repos, project.secrets.repo_tokens,
                           self.git_transports[registration.project], deadline, GIT_TIMEOUT_S, project.secrets.all_values())

    def _appsite_for(self, project, deadline):
        from qa.appsite_http import HttpAppSite
        from qa.services import APP_TIMEOUT_S
        return HttpAppSite(project.registration.repos, project.secrets.app_token, self.app_transports[project.registration.project],
                           deadline, APP_TIMEOUT_S, project.secrets.all_values())

    def _webhook_for(self, project):
        from qa.webhook import HARNESS_WEBHOOK_SECRET
        from qa.webhook_http import HttpWebhook
        from qa.services import WEBHOOK_TIMEOUT_S
        return HttpWebhook(project.registration.harness_webhook, project.secrets.webhook_secrets[HARNESS_WEBHOOK_SECRET],
                           self.webhook_transports[project.registration.project], WEBHOOK_TIMEOUT_S, project.secrets.all_values())

    def _behind(self, task):
        def run():
            try:
                task()
            finally:
                with self._running_lock:
                    self._running.discard(thread)
        thread = threading.Thread(target=run, daemon=True, name="try-behind")
        with self._running_lock:
            self._running.add(thread)
        thread.start()

    def read_now(self, name: str, kinds=("view",), within_s: float = 30.0) -> bool:
        """The service reads now, in this thread, what `kinds` names (READ_KINDS; "view" is what an open of the view reads), then waits
        for every read behind a page to end. Pull requests and the Archive's list are read whatever their age (what is kept of them is
        dropped or asked for first). Everything the stand-ins hold when this begins is read. False when it could not end in `within_s`."""
        from qa import refresh
        project, refresher = self.project(name), self.wsgi.app.refresher
        steps = set()
        for kind in kinds:
            steps.update(refresh.view_steps(project) if kind == "view" else (kind,))       # the view's, the lanes' among them
        if "pulls" in kinds:
            project.store.forget_pulls([repo.name for repo in project.registration.repos])
        if "archive" in steps:
            project.store.ask_archive(self.clock.now)
        lock = refresher._lock(project)
        if not lock.acquire(timeout=within_s):
            return False
        try:
            refresher._read_and_keep(project, refresh.BEHIND_BUDGET_S, tuple(step for step in refresh.ALL_STEPS if step in steps))
        finally:
            lock.release()
            refresher._after(project)
        deadline = time.time() + within_s
        while time.time() < deadline:
            with self._running_lock:
                running = list(self._running)
            if not running:
                return True
            for thread in running:
                thread.join(max(0.0, deadline - time.time()))
        return False

    def _later(self, seconds, task):
        """A task the app asks for after a wait. One asked for by the app before a restart is dropped, as a real restart drops it."""
        built = self.generation

        def run():
            if self.generation == built:
                task()
        timer = threading.Timer(seconds, run)
        timer.daemon = True
        timer.start()

    def project(self, name: str):
        return self.wsgi.app.registry.current(name)

    # --- the app, built through the service's own start (qa.cli.main) ---

    def _build(self, serve_fn) -> None:
        from qa import cli
        env = {"QA_LISTEN": "127.0.0.1:%d" % self.info["ports"]["service"], "QA_PROJECTS_DIR": self.paths["projects"],
               "QA_SECRETS_DIR": self.paths["secrets"], "QA_DATA_DIR": self.paths["data"]}
        code = cli.main(["serve"], env, io.StringIO(), sys.stdout, sys.stderr, serve_fn=serve_fn, clock=self.clock, min_n=MIN_N,
                        services_factory=lambda: self.services)
        if code != 0:
            raise SystemExit("the service did not start (qa-service said so above)")

    def restart(self) -> None:
        def swap(app, host, port):
            self.generation += 1
            self.wsgi.app = app
        self._build(swap)

    def start(self) -> None:
        def serve(app, host, port):
            if host != "127.0.0.1":
                raise SystemExit("the try run serves on 127.0.0.1 only, not %s" % host)
            self.wsgi.app = app
            self._seed()
            for name in self.boards:                # so the first page of a pass shows the standard data whole
                if not self.read_now(name):
                    raise SystemExit("the first read of %s did not end within 30 s" % name)
            for board in self.boards.values():      # the counts a pass reads begin at its first look
                with board._lock:
                    board.calls.clear()
            trycontrol.serve(trycontrol.Control(self), self.info["ports"]["control"], self.info["token"])
            if self.info["front"]:
                import tryfront
                certificate, key = tryfront.make_certificate(os.path.join(self.dir, "tls"))
                tryfront.front(self.info["ports"]["front"], port, certificate, key, hold=self.hold)
            from waitress import serve as waitress_serve
            print("try run serving: service 127.0.0.1:%d, control 127.0.0.1:%d%s" % (
                port, self.info["ports"]["control"], ", front 127.0.0.1:%d" % self.info["ports"]["front"] if self.info["front"] else ""),
                flush=True)
            waitress_serve(self.wsgi, host=host, port=port, threads=cli_threads())
        self._build(serve)

    # --- the pressed and held tickets, made through the service's own press route ---

    def _users(self):
        with open(os.path.join(self.dir, "users.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def client(self, name: str, user: str = trydata.PRESSER) -> "WsgiClient":
        client = WsgiClient(self.wsgi, trydata.registration(name)["qa_host"])
        client.sign_in(user, self._users()[name][user])
        return client

    def press(self, client: "WsgiClient", name: str, identifier: str, kind: str):
        """Presses `kind` on the ticket through the service's own route, with the form a page drawn now carries; the press as kept."""
        from qa import view, waiting
        round_, tid, store = ROUND_OF[kind], trydata.ticket_id(identifier), self.project(name).store
        page = client.call("GET", "/")[1]
        snapshot = waiting.snapshot_of(store.load_list().body)
        began = [one.stay_began for one in list(snapshot.tickets) + list(snapshot.planning) if one.id == tid]
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        client.call("POST", "/press", {"ticket": tid, "kind": kind, "csrf_token": token,
                                       "stay": view.stay_token(store.stay_count(tid, round_), began[0] if began else None)})
        return store.latest_press(tid, round_)

    def _seed(self) -> None:
        for name, seeds in self.planned_seeds.items():
            if not seeds:
                continue
            client = self.client(name)
            client.call("GET", "/")
            board = self.boards[name]
            for what, identifier, kind in seeds:
                if what == "held":
                    board.write_lost.add("update_issue")
                try:
                    row = self.press(client, name, identifier, kind)
                finally:
                    board.write_lost.discard("update_issue")
                expected = {"pressed": "done", "held": "unconfirmed"}[what]
                if row is None or row.state != expected:
                    raise SystemExit("seeding the %s ticket %s of %s did not leave it %s (%s)" % (
                        what, identifier, name, expected, row.state if row else "no press"))
                self.seeded[name][what] = identifier

    def held_closed(self, name: str, identifier: str, note: str, reached: str = ""):
        """A round-2 Accept, with a note saved first, whose answer was lost while the re-read failed (so the press is held, the note
        riding with it); reading that one ticket goes on failing. The Archive's list is read. `reached` names what of
        the update reached the board (W-H15; the board writes the update first and its comment after):
        - "" (held-closed): nothing (`write_lost`), and then another hand closed the ticket: it is in the closed list and in no label's
          list. A read begun two minutes after the service stopped waiting (`clock {"forward": 130}`, then `read` or an open) finds no
          comment of the press, and the note comes back as an unsent draft;
        - "comment and label" (held-landed): all of it, and then another hand closed the ticket: the scenario's own read settles it done,
          the note with it;
        - "update without its comment" (held-no-comment): the label change and the hand-over, and never the comment; nobody else touches
          the ticket. Two minutes on, an open of the view (which reads the ticket itself) says the press itself landed and gives the
          note back."""
        board, store = self.boards[name], self.project(name).store
        tid, now = trydata.ticket_id(identifier), self.clock.now
        trydata.waiting(board, now, identifier, "2")
        self.read_now(name)
        client = self.client(name)
        if note:
            token = re.search(r'name="csrf_token" value="([^"]+)"', client.call("GET", "/")[1]).group(1)
            client.call("POST", "/note", {"ticket": tid, "round": "2", "note": note, "do": "save", "csrf_token": token})
        reread = "reading the ticket could not be done: the board answered HTTP 502"
        # The update's answer is lost, and what reached the board is named (W-H15). Reading the ticket fails from the write on: so the
        # press is held.
        if reached:
            board.answer_lost["update_issue"] = reached
        else:
            board.write_lost.add("update_issue")
        board.on_write = lambda call: board.issue_fails.__setitem__(tid, reread)
        try:
            row = self.press(client, name, identifier, "accept")
        finally:
            board.answer_lost.discard("update_issue")
            board.write_lost.discard("update_issue")
            board.on_write = None
        when = trydata.at(self.clock.now)
        if reached == UPDATE_ONLY:                              # the press's own update stands; nobody closed the ticket
            closed = board.issues[tid]
        else:
            closed = dict(board.issues[tid], status="done", completedAt=when, updatedAt=when, labels=[], labelIds=[])
            board.issues[tid] = closed
            board.rows_by_status.setdefault("done", []).insert(0, dict(closed))
            for label_id in list(board.rows_by_label):            # closed without the label, it is in no label's list (W-H15)
                board.rows_by_label[label_id] = [one for one in board.rows_by_label[label_id] if one.get("id") != tid]
        board.issue_fails[tid] = reread
        self.read_now(name, ("view", "archive"))
        row = store.latest_press(tid, "2")
        return {"press": row.state if row else None, "ticket": closed, "note": note}

    def claim_unwritten(self, name: str, identifier: str, note: str):
        """W-J20: Notify the team whose comment the board took while the store write that records it failed (the disk full, the file
        locked): the note is on the ticket, and its draft is still claimed by a request that is gone, from now. For presses.STALE_INFLIGHT_S
        (45 s) the draft is drawn nowhere, as a send on its way; after it (`clock {"forward": 46}`) the next draw, or poll, holds it: "may
        already have been sent", with Send again and Discard these notes. The ticket waits in round 1; the note is saved and sent through
        the service's own routes, with only those two store writes failing."""
        board, store = self.boards[name], self.project(name).store
        tid = trydata.ticket_id(identifier)
        trydata.waiting(board, self.clock.now, identifier, "1")
        self.read_now(name)
        client = self.client(name)
        token = re.search(r'name="csrf_token" value="([^"]+)"', client.call("GET", "/")[1]).group(1)
        client.call("POST", "/note", {"ticket": tid, "round": "1", "note": note, "do": "save", "csrf_token": token})

        def unwritten(*args, **kwargs):
            raise sqlite3.OperationalError("the try harness's claim-unwritten scenario: this store write fails")
        store.delete_claimed = store.hold_claim = unwritten
        try:
            status, _ = client.call("POST", "/notify", {"ticket": tid, "round": "1", "csrf_token": token})
        finally:
            del store.delete_claimed, store.hold_claim
        comments = [one.get("body", "") for one in board.comments_by_issue.get(tid, [])]
        return {"notify": status, "on_the_ticket": sum(note in one for one in comments),
                "claimed": [one.body for one in store.drafts_of(trydata.PRESSER)].count(note) == 0}

    def state(self):
        tokens = {}
        for name in self.boards:
            with open(os.path.join(self.paths["secrets"], name + ".json"), encoding="utf-8") as handle:
                secrets = json.load(handle)
            tokens[name] = {"harness_token": secrets["harness_token"], "app_token": secrets["app_token"]}
        return {"board": self.info["board"], "sources": self.sources, "short_periods": self.info["short_periods"], "front": self.info["front"],
                "with": self.info["with"], "ports": self.info["ports"], "projects": self.info["projects"], "seeded": self.seeded,
                "tokens": tokens, "reused": self.reused, "now": self.clock.now}


def cli_threads() -> int:
    from qa import cli
    return cli.THREADS


class WsgiClient:
    """Calls the app in this process, as a browser on the project's https host would: its cookies, its Origin on a post."""

    def __init__(self, app, host: str):
        self.app, self.host, self.cookies = app, host, {}

    def call(self, method: str, path: str, form=None):
        body = urlencode(form).encode() if form is not None else b""
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "", "SERVER_NAME": "127.0.0.1", "SERVER_PORT": "0",
                   "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body)),
                   "wsgi.errors": sys.stderr, "HTTP_HOST": self.host}
        if form is not None:
            environ["CONTENT_TYPE"] = "application/x-www-form-urlencoded"
            environ["HTTP_ORIGIN"] = "https://" + self.host
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join("%s=%s" % pair for pair in self.cookies.items())
        got = {}

        def start_response(status, headers, exc_info=None):
            got["status"], got["headers"] = int(status.split()[0]), headers

        text = b"".join(self.app(environ, start_response)).decode("utf-8")
        for name, value in got["headers"]:
            if name.lower() == "set-cookie":
                cookie = SimpleCookie()
                cookie.load(value)
                for key, morsel in cookie.items():
                    self.cookies[key] = morsel.value
        return got["status"], text

    def sign_in(self, user: str, password: str) -> None:
        page = self.call("GET", "/signin")[1]
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        status, _ = self.call("POST", "/signin", {"username": user, "password": password, "csrf_token": token})
        if status != 303:
            raise SystemExit("the try run could not sign %s in to seed its presses (HTTP %d)" % (user, status))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", required=True)
    try:
        Run(os.path.realpath(parser.parse_args().dir)).start()
    except (trydata.NotAStandIn, trydata.BadLayer, OSError) as refused:      # said in one sentence: the start command shows it
        print("tryserve: %s" % (refused.args[0] if refused.args else refused), flush=True)
        sys.exit(2)


if __name__ == "__main__":
    main()
