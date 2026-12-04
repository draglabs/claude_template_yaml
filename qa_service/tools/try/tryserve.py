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
from tryboard import StandInTransport, TryBoard  # noqa: E402

# The page's periods in a run started with --short-periods: the poll every 2 s, its backoff at most 8 s, a said sentence kept 10 s, and
# the Archive's retries from 0.3 s. The service's own are in qa/fresh.py and qa/archive.py.
SHORT_PERIODS = dict(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300, 600, 1200, 2400, 4800))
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
        for path in self.paths.values():
            os.makedirs(path, mode=0o700)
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
        self.githosts = {name: self.fake.githost(name) for name in names}
        self.appsites = {name: self.fake.appsite(name) for name in names}
        self.transports = {name: StandInTransport(self.boards[name], trydata.PROJECTS[name]["company"]) for name in names} \
            if self.info["board"] == "http" else {}
        world = trydata.World(self.boards, self.githosts, self.appsites, self.clock.now)
        trydata.fill(world, self.info["with"])
        self.planned_seeds = world.seeds
        self.seeded = {name: {} for name in names}

        periods = PagePeriods(**SHORT_PERIODS) if self.info["short_periods"] else None
        self.services = dataclasses.replace(self.fake.services, board_for=self._board_for, behind=self._behind, later=self._later,
                                            page_periods=periods)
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

    def read_now(self, name: str, within_s: float = 30.0) -> bool:
        """Has the service read the project's board as an open of the view does, and waits for every read behind a page to end. False
        when they had not ended within `within_s`."""
        self.wsgi.app.refresher.on_open(self.project(name), with_git=False, with_pulls=True)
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
            trycontrol.serve(trycontrol.Control(self), self.info["ports"]["control"], self.info["token"])
            if self.info["front"]:
                import tryfront
                certificate, key = tryfront.make_certificate(os.path.join(self.dir, "tls"))
                tryfront.front(self.info["ports"]["front"], port, certificate, key)
            from waitress import serve as waitress_serve
            print("try run serving: service 127.0.0.1:%d, control 127.0.0.1:%d%s" % (
                port, self.info["ports"]["control"], ", front 127.0.0.1:%d" % self.info["ports"]["front"] if self.info["front"] else ""),
                flush=True)
            waitress_serve(self.wsgi, host=host, port=port, threads=cli_threads())
        self._build(serve)

    # --- the pressed and held tickets, made through the service's own press route ---

    def _seed(self) -> None:
        from qa import view, waiting
        with open(os.path.join(self.dir, "users.json"), encoding="utf-8") as handle:
            users = json.load(handle)
        for name, seeds in self.planned_seeds.items():
            if not seeds:
                continue
            host = trydata.registration(name)["qa_host"]
            client = WsgiClient(self.wsgi, host)
            client.sign_in(trydata.PRESSER, users[name][trydata.PRESSER])
            page = client.call("GET", "/")[1]
            store = self.project(name).store
            for what, identifier, kind in seeds:
                round_ = {"complete": "1", "accept": "2", "accept_keep": "2", "write": "planning", "cut": "planning"}[kind]
                tid = trydata.ticket_id(identifier)
                snapshot = waiting.snapshot_of(store.load_list().body)
                began = [one.stay_began for one in list(snapshot.tickets) + list(snapshot.planning) if one.id == tid]
                token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
                board = self.boards[name]
                if what == "held":
                    board.write_lost.add("update_issue")
                try:
                    client.call("POST", "/press", {"ticket": tid, "kind": kind, "csrf_token": token,
                                                   "stay": view.stay_token(store.stay_count(tid, round_), began[0] if began else None)})
                finally:
                    board.write_lost.discard("update_issue")
                row = store.latest_press(tid, round_)
                expected = {"pressed": "done", "held": "unconfirmed"}[what]
                if row is None or row.state != expected:
                    raise SystemExit("seeding the %s ticket %s of %s did not leave it %s (%s)" % (
                        what, identifier, name, expected, row.state if row else "no press"))
                self.seeded[name][what] = identifier
        for board in self.boards.values():          # the counts a pass reads begin at its first look
            with board._lock:
                board.calls.clear()

    def state(self):
        return {"board": self.info["board"], "short_periods": self.info["short_periods"], "front": self.info["front"],
                "with": self.info["with"], "ports": self.info["ports"], "projects": self.info["projects"], "seeded": self.seeded,
                "now": self.clock.now}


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
    Run(os.path.realpath(parser.parse_args().dir)).start()


if __name__ == "__main__":
    main()
