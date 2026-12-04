"""The try run's control address: named actions over HTTP with JSON, on 127.0.0.1 only, each refused without the run's token (the
`X-Try-Token` header; the token is in the run's run.json). Every answer carries `clock_offset`, the seconds the run's clock is ahead.

GET  /state                      the run: board kind, options, ports, projects, the seeded presses, the clock
GET  /clock   POST /clock        {"forward": seconds}: moves the run's clock (the service's and the board's) forward
GET  /board?project=P            what the stand-in board is set to
POST /board                      {"project", and any of: "slow": [comment s, rest s] | null, "dead": bool, "fail": {call: sentence},
                                  "answer_lost": [write call], "write_lost": [write call], "sleep": {call: seconds},
                                  "comments_land": bool, "reopens_on_comment": bool, "blocked_at": time | null}
GET  /ticket?project=P&identifier=I   a ticket as the board holds it, with its comments
POST /ticket                     {"project", "identifier", "round": 1|2|planning|closed|none (to add or move it), "set": {field: value},
                                  "comment": {"body", "authorType", ...}}: adds or changes a ticket (trydata.put_ticket)
POST /read                       {"project"}: the service reads the board now, as an open of the view does, and answers when every
                                  read behind a page has ended (so the next page shows what the board holds)
POST /switch                     {"project", "name", "on"}: a feature switch of one project, as the settings page sets it
GET  /counts  POST /counts       the board's calls by name per project; POST {"reset": true} sets them to nothing
POST /raw                        {"project", "path", "status", "body"}: with --board http, the board answers that path with that body,
                                  exactly (e.g. malformed JSON); {"project", "clear": true} takes every one away
POST /pull                       {"project", "repo", "number", "identifier", "state"}: a pull request on the stand-in git host
POST /restart                    {}: the service is built again from its files and store, as after a restart; the board, the clock
                                  and the options are kept

There is no action that runs code: what a pass needs that is not here is added here, or as data in trydata.py."""
from __future__ import annotations

import hmac
import http.server
import json
import socketserver
import threading
import traceback
from typing import Any, Callable, Dict, Mapping, Tuple
from urllib.parse import parse_qs, urlsplit

import trydata

WRITE_CALLS = ("add_comment", "update_issue", "create_issue")


class Refused(Exception):
    """A control request that cannot be done: answered 400 with these words."""


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise Refused("%s is a number of seconds, 0 or more" % what)
    return float(value)


def _flag(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise Refused("%s is true or false" % what)
    return value


class Control:
    def __init__(self, run):
        self.run = run
        self.lock = threading.Lock()

    # --- helpers ---

    def _project(self, body: Mapping[str, Any]) -> str:
        name = body.get("project")
        if name not in self.run.boards:
            raise Refused("project is one of %s" % ", ".join(sorted(self.run.boards)))
        return name

    def answer(self, value: Dict[str, Any]) -> Dict[str, Any]:
        return dict(value, clock_offset=self.run.clock.offset)

    # --- the actions ---

    def state(self, body):
        return self.run.state()

    def clock(self, body):
        if body is not None:
            self.run.clock.forward(_number(body.get("forward"), "forward"))
        return {"now": self.run.clock.now}

    def board(self, body):
        name = self._project(body)
        board = self.run.boards[name]
        if "slow" in body:
            slow = body["slow"]
            if slow is not None and not (isinstance(slow, list) and len(slow) == 2):
                raise Refused("slow is [seconds until the comment lands, seconds until the rest is applied], or null")
            board.slow = None if slow is None else (_number(slow[0], "slow"), _number(slow[1], "slow"))
        if "dead" in body:
            board.dead = _flag(body["dead"], "dead")
        if "fail" in body:
            fail = body["fail"]
            if not isinstance(fail, dict) or not all(isinstance(one, str) and one for one in fail.values()):
                raise Refused("fail is {call name: the sentence the failing call answers}")
            board.problems = dict(fail)
        for key in ("answer_lost", "write_lost"):
            if key in body:
                calls = body[key]
                if not isinstance(calls, list) or not set(calls) <= set(WRITE_CALLS):
                    raise Refused("%s is a list of write calls: %s" % (key, ", ".join(WRITE_CALLS)))
                setattr(board, key, set(calls))
        if "sleep" in body:
            sleep = body["sleep"]
            if not isinstance(sleep, dict):
                raise Refused("sleep is {call name: seconds}")
            board.sleep = {call: _number(seconds, "sleep of " + call) for call, seconds in sleep.items()}
        for key in ("comments_land", "reopens_on_comment", "applies_updates"):
            if key in body:
                setattr(board, key, _flag(body[key], key))
        if "blocked_at" in body:
            if body["blocked_at"] is not None and not isinstance(body["blocked_at"], str):
                raise Refused("blocked_at is a board time, or null")
            board.blocked_at = body["blocked_at"]
        return dict(board.knobs(), project=name)

    def ticket(self, body):
        name = self._project(body)
        identifier = body.get("identifier")
        if not isinstance(identifier, str) or not identifier:
            raise Refused("identifier is the ticket's identifier, e.g. %s-12" % trydata.PROJECTS[name]["prefix"])
        board = self.run.boards[name]
        if set(body) - {"project", "identifier", "round", "set", "comment"}:
            raise Refused("a ticket takes project, identifier, round, set and comment")
        if "round" in body or "set" in body or "comment" in body:
            round_ = body.get("round")
            try:
                trydata.put_ticket(board, self.run.clock.now, identifier, None if round_ is None else str(round_), body.get("set"),
                                   body.get("comment"))
            except (KeyError, ValueError) as error:
                raise Refused(str(error.args[0]))
        tid = trydata.ticket_id(identifier)
        if tid not in board.issues:
            raise LookupError("%s is not on the board of %s" % (identifier, name))
        return {"ticket": board.issues[tid], "comments": board.comments_by_issue.get(tid, [])}

    def read(self, body):
        name = self._project(body)
        if not self.run.read_now(name):
            raise Refused("the reads behind the pages had not ended within 30 s (a slow or dead board?)")
        return {"project": name, "kept": self.run.project(name).store.load_list().read_at}

    def switch(self, body):
        name = self._project(body)
        from qa import switches
        switch, on = body.get("name"), body.get("on")
        if switches.find(switch) is None:
            raise Refused("%r is not a declared switch: the switches are %s" % (switch, ", ".join(switches.names())))
        self.run.project(name).store.set_switch(switch, _flag(on, "on"))
        return {"project": name, "switches": self.run.project(name).store.switch_states()}

    def counts(self, body):
        if body is not None and body.get("reset"):
            for board in self.run.boards.values():
                with board._lock:
                    board.calls.clear()
        return {"counts": {name: board.counts() for name, board in self.run.boards.items()}}

    def raw(self, body):
        name = self._project(body)
        transport = self.run.transports.get(name)
        if transport is None:
            raise Refused("raw answers are for a run started with --board http: this one reads the board in memory")
        if body.get("clear"):
            transport.raw.clear()
        else:
            path, status, text = body.get("path"), body.get("status", 200), body.get("body")
            if not isinstance(path, str) or not path or not isinstance(status, int) or not isinstance(text, str):
                raise Refused("raw is {project, path (after /api/), status, body}")
            transport.raw[path] = (status, text)
        return {"project": name, "raw": sorted(transport.raw)}

    def pull(self, body):
        name = self._project(body)
        repo, number, identifier = body.get("repo"), body.get("number"), body.get("identifier")
        if repo not in [one for one, _ in trydata.PROJECTS[name]["repos"]] or not isinstance(number, int) or not isinstance(identifier, str):
            raise Refused("pull is {project, repo (a registered repo), number, identifier, state}")
        try:
            trydata.pull_request(self.run.githosts[name], name, repo, number, identifier, body.get("state", "open"))
        except ValueError as error:
            raise Refused(str(error))
        return {"project": name, "repo": repo, "pulls": [one.number for one in self.run.githosts[name].pulls[repo].value]}

    def restart(self, body):
        self.run.restart()
        return self.run.state()

    GETS = ("state", "clock", "board", "ticket", "counts")
    POSTS = ("clock", "board", "ticket", "read", "switch", "counts", "raw", "pull", "restart")

    def handle(self, method: str, path: str, body: Any) -> Tuple[int, Dict[str, Any]]:
        split = urlsplit(path)
        action = split.path.strip("/")
        if method == "GET":
            if action not in self.GETS:
                return 404, {"error": "no such action: GET %s answers %s" % (action, ", ".join(self.GETS))}
            query = {key: values[0] for key, values in parse_qs(split.query).items()}
            body = query if action in ("board", "ticket") else None
        elif action not in self.POSTS:
            return 404, {"error": "no such action: POST answers %s" % ", ".join(self.POSTS)}
        elif not isinstance(body, dict):
            return 400, {"error": "a POST to the control carries a JSON object"}
        try:
            with self.lock:
                return 200, self.answer(getattr(self, action)(body))
        except Refused as refused:
            return 400, self.answer({"error": str(refused)})
        except LookupError as missing:
            return 404, self.answer({"error": str(missing.args[0]) if missing.args else "not found"})


def serve(control: Control, port: int, token: str) -> http.server.HTTPServer:
    """The control address, on 127.0.0.1 only, in a thread of its own."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status: int, value: Dict[str, Any]) -> None:
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def go(self, method: str) -> None:
            if self.client_address[0] != "127.0.0.1" or not hmac.compare_digest(self.headers.get("X-Try-Token", ""), token):
                return self.reply(403, {"error": "the control answers only this run's token (X-Try-Token), from this machine"})
            body = None
            if method == "POST":
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
                except ValueError:
                    return self.reply(400, {"error": "the body is not JSON"})
            try:
                status, value = control.handle(method, self.path, body)
            except Exception:          # a fault of the harness itself: said in full, never swallowed
                status, value = 500, {"error": traceback.format_exc()}
            self.reply(status, value)

        def do_GET(self):
            self.go("GET")

        def do_POST(self):
            self.go("POST")

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True

    server = Server(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="try-control").start()
    return server
