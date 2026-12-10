"""The try harness: start the QA service with stand-ins and test data, drive it, stop it. Run it with the service's own Python (the one
its pinned packages are installed in). Every file it writes is under the directory it is given; it writes nothing in the checkout.

  tryrun.py start   --dir D [--port P] [--service-port S] [--control-port C] [--board fake|http] [--githost fake|http]
                    [--apps fake|http] [--webhook fake|http] [--short-periods] [--no-front] [--with LAYER-or-FILE ...]
  tryrun.py ctl     --dir D ACTION [JSON]       one control action (trycontrol.py lists them); with JSON it is a POST
  tryrun.py restart --dir D                     the service built again from its files and store; board, clock and options kept
  tryrun.py stop    --dir D                     ends this run's process, and nothing else
  tryrun.py old     --dir D --commit C [--no-front] [--board ...] [--short-periods]
                                                the try harness of an earlier commit (git archive C qa_service into D/code) on D/run
  tryrun.py upgrade --dir D [--draft project:identifier:round:text ...] [start options]
                                                drafts saved through the old run, then the current code started on D/run's data

`start` refuses a directory that is not empty or is inside the repo checkout, and returns once the service, the control and the front
answer. It prints the run (ports, hosts, where the users' passwords are) as JSON; the same is in D/run.json."""
from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, HERE)

import trydata  # noqa: E402  (imports nothing of the service)

START_WITHIN_S = 60


class Refused(Exception):
    pass


def free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def _write_json(path: str, value, mode: int) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=1, sort_keys=True)
    os.chmod(path, mode)


def _read_run(directory: str) -> dict:
    path = os.path.join(directory, "run.json")
    if not os.path.exists(path):
        raise Refused("%s holds no try run (no run.json)" % directory)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _healthy(info: dict) -> bool:
    host = next(iter(info["projects"].values()))["qa_host"]
    try:
        request = urllib.request.Request("http://127.0.0.1:%d/healthz" % info["ports"]["service"], headers={"Host": host})
        with urllib.request.urlopen(request, timeout=2) as answer:
            if answer.status != 200:
                return False
        request = urllib.request.Request("http://127.0.0.1:%d/state" % info["ports"]["control"], headers={"X-Try-Token": info["token"]})
        with urllib.request.urlopen(request, timeout=2) as answer:
            if answer.status != 200:
                return False
        if info["front"]:
            context = ssl.create_default_context()
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
            import http.client
            connection = http.client.HTTPSConnection("127.0.0.1", info["ports"]["front"], context=context, timeout=2)
            connection.request("GET", "/healthz", headers={"Host": host})
            ok = connection.getresponse().status == 200
            connection.close()
            return ok
        return True
    except (OSError, urllib.error.URLError, ssl.SSLError):
        return False


def _tail(directory: str) -> str:
    try:
        with open(os.path.join(directory, "logs", "run.log"), encoding="utf-8", errors="replace") as handle:
            return handle.read()[-3000:]
    except OSError:
        return "(no log)"


def _outside_checkout(directory: str) -> None:
    if directory == REPO or directory.startswith(REPO + os.sep):
        raise Refused("%s is inside the repo checkout (%s): give a working directory outside it, e.g. under your scratch directory"
                      % (directory, REPO))


def start(args, reuse: str = "") -> dict:
    """`reuse`: the directory of a stopped run whose registrations, users and store the current code starts on (upgrade)."""
    directory = os.path.realpath(reuse or args.dir)
    _outside_checkout(directory)
    if not reuse and os.path.exists(directory) and os.listdir(directory):
        raise Refused("%s is not empty: every run starts in a fresh directory, so no ticket, store or pid of an earlier run is reused"
                      % directory)
    front = not args.no_front
    if front and not shutil.which("openssl"):
        raise Refused("the TLS front needs `openssl` on PATH to make its self-signed certificate, and none was found: install it, "
                      "or start with --no-front and call the service port with a Host header")
    layers = []
    for name in args.with_:
        if trydata.is_layer_file(name):
            path = os.path.realpath(name)
            if not os.path.isfile(path):
                raise Refused("the layer file %s is not there" % path)
            layers.append(path)
        elif name in trydata.LAYERS:
            layers.append(name)
        else:
            raise Refused("no data layer %r: the layers are %s, or a file of your own (--with /path/to/mine.py)"
                          % (name, ", ".join(sorted(trydata.LAYERS)) or "none yet"))
    ports = {"service": args.service_port or free_port(), "control": args.control_port or free_port()}
    if front:
        ports["front"] = args.port or free_port()
    elif args.port:
        raise Refused("--port is the TLS front's, and --no-front leaves it out")
    if len(set(ports.values())) != len(ports):
        raise Refused("the run's ports must differ: %s" % ports)
    for kind, port in sorted(ports.items()):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                raise Refused("the %s port %d is in use on 127.0.0.1: name another one, or leave it out for a free one" % (kind, port)) from None
    if reuse:                                   # a failed start on kept data leaves the data as it was
        return _start(args, directory, ports, front, layers, reuse=True)
    made = not os.path.exists(directory)
    try:
        return _start(args, directory, ports, front, layers)
    except BaseException:
        _unmake(directory, made)
        raise


def _unmake(directory: str, made: bool) -> None:
    """A start that failed leaves nothing: the directory it made is removed, one that was given empty is emptied again."""
    if made:
        shutil.rmtree(directory, ignore_errors=True)
        return
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)


def _start(args, directory: str, ports: dict, front: bool, layers: list, reuse: bool = False) -> dict:
    for dirname in ("", "logs", "pids"):
        os.makedirs(os.path.join(directory, dirname), mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    if not reuse:
        users = {name: {trydata.PRESSER: secrets.token_urlsafe(12), trydata.VIEWER: secrets.token_urlsafe(12)} for name in trydata.PROJECTS}
        _write_json(os.path.join(directory, "users.json"), users, 0o600)
    projects = {name: {"qa_host": trydata.registration(name)["qa_host"], "dev_host": "dev.%s.%s" % (name, trydata.STAND_IN_DOMAIN),
                       "prefix": trydata.PROJECTS[name]["prefix"]} for name in sorted(trydata.PROJECTS)}
    info = {"dir": directory, "ports": ports, "token": secrets.token_urlsafe(24), "board": args.board, "short_periods": args.short_periods,
            "front": front, "with": layers, "githost": args.githost, "apps": args.apps, "webhook": args.webhook, "projects": projects, "users": os.path.join(directory, "users.json"),
            "presser": trydata.PRESSER, "viewer": trydata.VIEWER, "pid": None, "reused": reuse}
    _write_json(os.path.join(directory, "run.json"), info, 0o600)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with open(os.path.join(directory, "logs", "run.log"), "ab") as log:
        process = subprocess.Popen([sys.executable, os.path.join(HERE, "tryserve.py"), "--dir", directory], stdout=log,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=directory, env=env, start_new_session=True)
    info["pid"] = process.pid
    with open(os.path.join(directory, "pids", "run.pid"), "w") as handle:
        handle.write("%d\n" % process.pid)
    _write_json(os.path.join(directory, "run.json"), info, 0o600)
    deadline = time.time() + START_WITHIN_S
    while time.time() < deadline:
        if process.poll() is not None:
            said = [line for line in _tail(directory).splitlines() if line.startswith("tryserve: ")]
            raise Refused(said[-1][len("tryserve: "):] if said else
                          "the try run stopped as it started (exit %s). Its log:\n%s" % (process.returncode, _tail(directory)))
        if _healthy(info):
            return info
        time.sleep(0.2)
    tail = _tail(directory)
    stop_pid(directory)
    raise Refused("the try run did not answer within %d s, and was stopped. Its log:\n%s" % (START_WITHIN_S, tail))


# --- a store written by an earlier commit's code, reopened by the current code ---

def old(args) -> dict:
    """Starts the try harness of `args.commit`, from `git archive <commit> qa_service` unpacked in <dir>/code (never a checkout or a
    worktree), on <dir>/run. The caller drives it with `ctl --dir <dir>/run`, then `upgrade --dir <dir>`."""
    directory = os.path.realpath(args.dir)
    _outside_checkout(directory)
    if os.path.exists(directory) and os.listdir(directory):
        raise Refused("%s is not empty: an old run starts in a fresh directory" % directory)
    found = subprocess.run(["git", "-C", REPO, "rev-parse", "--verify", "--quiet", args.commit + "^{commit}"], capture_output=True, text=True)
    if found.returncode != 0:
        raise Refused("%r is not a commit of this repo" % args.commit)
    commit = found.stdout.strip()
    made = not os.path.exists(directory)
    try:
        code = os.path.join(directory, "code")
        os.makedirs(code, mode=0o700)
        archive = subprocess.run(["git", "-C", REPO, "archive", "--format=tar", commit, "qa_service"], capture_output=True)
        if archive.returncode != 0:
            raise Refused("git archive of %s did not work: %s" % (commit[:12], archive.stderr.decode(errors="replace").strip()))
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as unpacked:
            unpacked.extractall(code, filter="data")
        old_tryrun = os.path.join(code, "qa_service", "tools", "try", "tryrun.py")
        if not os.path.isfile(old_tryrun):
            raise Refused("commit %s has no try harness (it came later): drive that commit's code through its own qa.cli.main with the "
                          "fakes (services_factory and serve_fn), writing a data directory of its own, as a script of yours can; "
                          "upgrade works only on a run of a commit that has the harness" % commit[:12])
        command = [sys.executable, old_tryrun, "start", "--dir", os.path.join(directory, "run"), "--board", args.board]
        command += ["--no-front"] if args.no_front else []
        command += ["--short-periods"] if args.short_periods else []
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        started = subprocess.run(command, capture_output=True, text=True, env=env, timeout=START_WITHIN_S + 30)
        if started.returncode != 0:
            raise Refused("the try harness of %s did not start: %s" % (commit[:12], (started.stderr or started.stdout).strip()[-600:]))
        _write_json(os.path.join(directory, "old.json"), {"commit": commit, "run": os.path.join(directory, "run")}, 0o600)
        return dict(json.loads(started.stdout), commit=commit)
    except BaseException:
        stop_pid(os.path.join(directory, "run")) if os.path.isdir(os.path.join(directory, "run", "pids")) else None
        _unmake(directory, made)
        raise


def _http(info: dict, project: str):
    """A plain-HTTP client of a run's service port for one project, signed in as its presser (cookies kept by hand)."""
    import http.client
    import re
    from http.cookies import SimpleCookie
    from urllib.parse import urlencode
    host, cookies = info["projects"][project]["qa_host"], {}

    def call(method, path, form=None):
        headers = {"Host": host}
        if cookies:
            headers["Cookie"] = "; ".join("%s=%s" % pair for pair in cookies.items())
        body = urlencode(form).encode() if form is not None else None
        if form is not None:
            headers.update({"Origin": "https://" + host, "Content-Type": "application/x-www-form-urlencoded"})
        connection = http.client.HTTPConnection("127.0.0.1", info["ports"]["service"], timeout=60)
        connection.request(method, path, body=body, headers=headers)
        answer = connection.getresponse()
        text = answer.read().decode("utf-8", "replace")
        for name, value in answer.getheaders():
            if name.lower() == "set-cookie":
                cookie = SimpleCookie()
                cookie.load(value)
                cookies.update({key: morsel.value for key, morsel in cookie.items()})
        connection.close()
        return answer.status, text

    def token(page):
        return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    with open(info["users"], encoding="utf-8") as handle:
        password = json.load(handle)[project][info["presser"]]
    status, _ = call("POST", "/signin", {"username": info["presser"], "password": password, "csrf_token": token(call("GET", "/signin")[1])})
    if status != 303:
        raise Refused("could not sign %s in to the old run's %s (HTTP %d)" % (info["presser"], project, status))
    return call, token


def upgrade(args) -> dict:
    """Writes the drafts asked for through the old run's own routes, stops it, and starts the current code on its data directory."""
    directory = os.path.realpath(args.dir)
    run = os.path.join(directory, "run")
    info = _read_run(run)
    for spec in args.draft:
        parts = spec.split(":", 3)
        if len(parts) != 4 or parts[0] not in info["projects"] or not parts[3]:
            raise Refused("a draft is project:identifier:round:text, e.g. north:NTH-3:2:a note, not %r" % spec)
        project, identifier, round_, text = parts
        call, token = _http(info, project)
        page = call("GET", "/")[1]
        status, _ = call("POST", "/note", {"ticket": "id-" + identifier, "round": round_, "note": text, "do": "save", "csrf_token": token(page)})
        if status not in (200, 303):
            raise Refused("the old run did not keep the draft on %s (HTTP %d)" % (identifier, status))
    stop_pid(run)
    args.dir = run
    return start(args, reuse=run)


def _ours(pid: int, directory: str) -> bool:
    """Whether the process is this run's: a tryserve.py started with exactly this directory, the last word of its command line (a pid
    can be reused by another process, and another run's directory can begin with this one's)."""
    command = _command(pid)
    return command is not None and command.endswith("tryserve.py --dir " + directory)


def _command(pid: int):
    """The command line of a running process, or None when there is no such process."""
    found = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return found.stdout.strip() if found.returncode == 0 else None


def stop_pid(directory: str) -> str:
    pid_file = os.path.join(directory, "pids", "run.pid")
    if not os.path.exists(pid_file):
        return "nothing to stop: %s has no running try run" % directory
    with open(pid_file) as handle:
        written = handle.read().strip()
    if not (written.isascii() and written.isdigit()) or int(written) < 1:
        raise Refused("%s does not hold a process id (%r): nothing was stopped" % (pid_file, written[:40]))
    pid = int(written)
    if not _ours(pid, directory):
        running = _command(pid) is not None
        os.remove(pid_file)
        if running:
            return ("process %d is running, but it is not this run's (no tryserve.py started with this directory: the id was written "
                    "by something else, or is in use again): nothing was stopped" % pid)
        return "process %d has ended: nothing was stopped" % pid
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + 10
    while time.time() < deadline and _ours(pid, directory):
        time.sleep(0.1)
    if _ours(pid, directory):
        os.kill(pid, signal.SIGKILL)
    os.remove(pid_file)
    return "stopped the try run in %s (process %d)" % (directory, pid)


def ctl(directory: str, action: str, body=None):
    info = _read_run(directory)
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request("http://127.0.0.1:%d/%s" % (info["ports"]["control"], action.lstrip("/")), data=data,
                                     method="POST" if data is not None else "GET",
                                     headers={"X-Try-Token": info["token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            return answer.status, json.loads(answer.read().decode())
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.loads(error.read().decode() or "{}")
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        raise Refused("the try run in %s does not answer on its control port %d: it is stopped, or not started yet"
                      % (directory, info["ports"]["control"])) from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tryrun.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("start", help="start a try run in a fresh directory")
    begin.add_argument("--dir", required=True, help="the run's working directory: new or empty, outside the checkout")
    begin.add_argument("--port", type=int, help="the TLS front's port (the browser's host-resolver rule maps to it); free one if not given")
    begin.add_argument("--service-port", type=int, help="the service's own plain-HTTP port; a free one if not given")
    begin.add_argument("--control-port", type=int, help="the control address's port; a free one if not given")
    begin.add_argument("--board", choices=("fake", "http"), default="fake",
                       help="fake: the board in memory; http: the real board reader over a stand-in transport, on the same data")
    for name, what in (("--githost", "git host"), ("--apps", "app sites"), ("--webhook", "harness webhook")):
        begin.add_argument(name, choices=("fake", "http"), default="fake",
                           help="fake: the %s in memory; http: its real reader over a stand-in transport, on the same data" % what)
    begin.add_argument("--short-periods", action="store_true", help="the page polls every 2 s and retries sooner (tryserve.SHORT_PERIODS)")
    begin.add_argument("--no-front", action="store_true", help="no TLS front (and no openssl needed): call the service port with a Host header")
    begin.add_argument("--with", dest="with_", action="append", default=[], help="a data layer of trydata.LAYERS, or a file of your own with layer(world), besides the standard data")
    for name, text in (("upgrade", "draft through the old run, stop it, start the current code on its data"),):
        late = sub.add_parser(name, help=text)
        late.add_argument("--dir", required=True, help="the directory `old` was given")
        late.add_argument("--draft", action="append", default=[], help="project:identifier:round:text, saved through the old run first")
        for argument in begin._actions[2:]:
            if argument.dest not in ("dir", "help"):
                late._add_action(argument)
    early = sub.add_parser("old", help="start the try harness of an earlier commit (git archive into the directory), for upgrade")
    early.add_argument("--dir", required=True, help="a new or empty directory outside the checkout: code/ and run/ go in it")
    early.add_argument("--commit", required=True)
    early.add_argument("--board", choices=("fake", "http"), default="fake")
    early.add_argument("--no-front", action="store_true")
    early.add_argument("--short-periods", action="store_true")
    for name, text in (("stop", "end this run's process"), ("restart", "build the service again; keep the board, clock and options")):
        one = sub.add_parser(name, help=text)
        one.add_argument("--dir", required=True)
    drive = sub.add_parser("ctl", help="one control action")
    drive.add_argument("--dir", required=True)
    drive.add_argument("action", help="state, clock, board, ticket, get, front, switch, counts, raw, pull (with a query for GET, e.g. 'board?project=north')")
    drive.add_argument("body", nargs="?", help="a JSON object: the action is then a POST")
    args = parser.parse_args(argv)
    try:
        if args.command == "start":
            print(json.dumps(start(args), indent=1, sort_keys=True))
        elif args.command == "old":
            print(json.dumps(old(args), indent=1, sort_keys=True))
        elif args.command == "upgrade":
            print(json.dumps(upgrade(args), indent=1, sort_keys=True))
        elif args.command == "stop":
            print(stop_pid(os.path.realpath(args.dir)))
        elif args.command == "restart":
            status, answer = ctl(os.path.realpath(args.dir), "restart", {})
            print(json.dumps(answer, indent=1, sort_keys=True))
            return 0 if status == 200 else 1
        else:
            status, answer = ctl(os.path.realpath(args.dir), args.action, json.loads(args.body) if args.body else None)
            print(json.dumps(answer, indent=1, sort_keys=True))
            return 0 if status == 200 else 1
    except Refused as refused:
        sys.stderr.write("tryrun: %s\n" % refused)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
