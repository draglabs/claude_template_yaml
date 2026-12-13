"""The try run's control address: named actions over HTTP with JSON, on 127.0.0.1 only, each refused without the run's token (the
`X-Try-Token` header; the token is in the run's run.json). Every answer carries `clock_offset`, the seconds the run's clock is ahead.

GET  /state                      the run: sources, options, ports, projects, the seeded presses, each project's tokens, the clock
GET  /clock   POST /clock        {"forward": seconds}: moves the run's clock (the service's and the board's) forward
GET  /board?project=P            what the stand-in board is set to
POST /board                      {"project", and any of: "fail": {call: sentence}, "refuse": {write call: {"status", "body"}},
                                  "dead": bool, "sleep": {call: seconds}, "issue_fails": {ticket id: sentence}, "answer_lost": {write
                                  call: what reached the board: "update without its comment" | "comment and label" (an update: the
                                  board writes it first and its comment after), "comment" (a comment post), "ticket" (a new ticket)}, "write_lost": [write call] (nothing reached it), "slow": [comment s,
                                  rest s] | null, "comments_land": bool, "answers_whole": bool (an update answered with the
                                  ticket whole, as the live board does; off: the fake's short answer),
                                  "reopens_on_comment": bool, "blocked_at": time | null, "lands_late": identifier (the last
                                  update sent for that ticket lands now, with its comment; one the board
                                  applied already is not applied again), "goals": [{"id", "title", ...}] (the company's goals),
                                  "filler": n (n open filler tickets, so the open list comes back full at a limit; 0: none),
                                  "label": a tag of trydata.LABELS (it is made on the board again, joining its own labels),
                                  "remove_label": a tag's name (W-J22: the board no longer has that tag), "remove_agent": an agent's
                                  name (the board no longer lists that agent): for the presses' refusals}
GET  /ticket?project=P&identifier=I   a ticket as the board holds it, with its comments
POST /ticket                     {"project", "identifier", "round": 1|2|planning|backlog|closed|none (to add or move it), "set": {field: value},
                                  "comment": {"body", "authorType", ...}, "read": false}: adds or changes a ticket (trydata.put_ticket),
                                  then the service reads (unless "read" is false). W-J3, each only when given: "assignee": an
                                  agent's name | null (no agent; naming one takes a person off), "person": a person's id (u-founder) |
                                  null (W-J22: naming one takes the agent off), "tags": [tag name] ([]: none),
                                  "status": todo | in_progress | blocked | backlog | in_review,
                                  "blocked_by": [identifier] ([]: none), "children": [identifier] (child tickets it waits on), "goal": a goal id | null, "run": active | finished | none,
                                  "run_hours" (trydata.lanes). The answer adds "row" (its row in the open list; null when closed)
                                  and "links" (the blockedBy and blocks of the links made here; `get issues/<id>` is the single read)
POST /get   GET /get?project=P&path=…   {"project", "path" (after /api/, with its query)}: the stand-in board's answer to that GET,
                                  through the transport the service's reader uses: "status" and "body" (its JSON; "text" when it is
                                  not JSON; "no_answer" when the board did not answer). Only GET; not counted in /counts
POST /read                       {"project", "kinds": [view | board | runs | apps | pulls | archive | accepted | git | lanes]}: the
                                  service reads now, in this thread (pulls and the Archive whatever their age; view with the lanes' step,
                                  W-J4), and answers when every read ended
POST /switch                     {"project", "name", "on"}: a feature switch of one project, as the settings page sets it (a name
                                  not declared is refused in a sentence naming those that are: lane-tag-filter since W-J23)
GET  /counts  POST /counts       the board's calls by name per project; POST {"reset": true} sets them to nothing
POST /raw                        {"source": board | git | app | webhook, "project", "status", "body", and for the board "path" and
                                  "method", for the git host "path", for an app "app" and "environment"}: with that source on http, it
                                  answers exactly that; {"source", "project", "clear": true} takes them away
POST /model                      {"project", "pieces": [text, ...], "delay_s", "sdk_encoding"}: the chat model's next answers, piece
                                  by piece; with sdk_encoding (the default) a conversation holding a lone half fails before it is sent
POST /kept                       {"project", "table", "key", "body"}: TEST ONLY, writes body exactly as a kept list of the store, and
                                  answers `read_as_kept`: whether the service reads that body as kept (false: as if nothing were kept)
GET  /kept?project=P&table=T&key=K   the body kept now, as text (null: none), and `read_as_kept`: change it and write it back
POST /forget                     {"project", "tables"}: deletes what the store keeps of what the service read (no list kept)
POST /pull                       {"project", "repo", "number", "identifier", "state"}: a pull request on the stand-in git host
POST /scenario                   {"name": planning | held-closed | held-landed | held-no-comment | claim-unwritten, "project", "identifier",
                                  "blocked" | "note"}: a named state (claim-unwritten, W-J20: a Notify the board took whose outcome the
                                  store could not write; its draft is held at the first draw 46 s on, tryserve.claim_unwritten)
POST /front   GET /front         {"hold": {"path", "seconds", "method": POST | GET, "when": before | after} | null}: the TLS
                                  front holds that request (a press's POST past its 30 s), really waiting; a run with no front refuses.
                                  No "hold" key (or a GET): only reads. "held": requests held since the hold was set (kept after
                                  null, until the next hold); a hold while one is in force is refused
POST /restart                    {}: the service is built again from its files and store, as after a restart; the board, the clock
                                  and the options are kept

There is no action that runs code: what a pass needs that is not here is added here, or as data in trydata.py."""
from __future__ import annotations

import hmac
import http.server
import json
import math
import socketserver
import sqlite3
import threading
import time
import traceback
from typing import Any, Callable, Dict, Mapping, Tuple
from urllib.parse import parse_qs, urlsplit

import trydata
from qa.fakes.board import BOTH, LANDED_WORDS, UPDATE_ONLY, LostAnswers
from qa.services import BOARD_TIMEOUT_S
from qa.transport import TransportError
from tryboard import API, WRITES, StandInTransport

# The held scenarios, by what of the press's update reached the board (qa/fakes/board.py LANDED; "": nothing).
HELD = {"held-closed": "", "held-landed": BOTH, "held-no-comment": UPDATE_ONLY}

WRITE_CALLS = tuple(WRITES)


class Refused(Exception):
    """A control request that cannot be done: answered 400 with these words."""


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise Refused("%s is a number of seconds, 0 or more (not NaN, not Infinity)" % what)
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
            board.down = _flag(body["dead"], "dead")
        if "refuse" in body:
            refuse = body["refuse"]
            if not isinstance(refuse, dict) or not set(refuse) <= set(WRITE_CALLS) or not all(
                    isinstance(one, dict) and set(one) <= {"status", "body"} and isinstance(one.get("status"), int)
                    and not isinstance(one.get("status"), bool) and 400 <= one["status"] <= 599 for one in refuse.values()):
                raise Refused("refuse is {write call (%s): {\"status\": 400 to 599, \"body\": the JSON the board answers}}"
                              % ", ".join(WRITE_CALLS))
            board.refuse = {call: dict(one) for call, one in refuse.items()}
        if "fail" in body:
            fail = body["fail"]
            if not isinstance(fail, dict) or not all(isinstance(one, str) and one for one in fail.values()):
                raise Refused("fail is {call name: the sentence the failing call answers}")
            board.problems = dict(fail)
        if "answer_lost" in body:
            # W-H15: a lost answer says what reached the board (qa/fakes/board.py LANDED); there is no list form.
            try:
                board.answer_lost = LostAnswers(body["answer_lost"])
            except (TypeError, ValueError):
                raise Refused(LANDED_WORDS)
        if "write_lost" in body:
            calls = body["write_lost"]
            if not isinstance(calls, list) or not set(calls) <= set(WRITE_CALLS):
                raise Refused("write_lost is a list of write calls: %s" % ", ".join(WRITE_CALLS))
            board.write_lost = set(calls)
        if "sleep" in body:
            sleep = body["sleep"]
            if not isinstance(sleep, dict):
                raise Refused("sleep is {call name: seconds}")
            board.sleep = {call: _number(seconds, "sleep of " + call) for call, seconds in sleep.items()}
        for key in ("comments_land", "reopens_on_comment", "applies_updates", "answers_whole"):
            if key in body:
                setattr(board, key, _flag(body[key], key))
        if "issue_fails" in body:
            fails = body["issue_fails"]
            if not isinstance(fails, dict) or not all(isinstance(key, str) and isinstance(one, str) and one for key, one in fails.items()):
                raise Refused("issue_fails is {ticket id (id-<identifier>): the sentence reading it fails with}")
            board.issue_fails = dict(fails)
        if "blocked_at" in body:
            if body["blocked_at"] is not None and not isinstance(body["blocked_at"], str):
                raise Refused("blocked_at is a board time, or null")
            board.blocked_at = body["blocked_at"]
        if "goals" in body:
            goals = body["goals"]
            if not isinstance(goals, list) or not all(isinstance(one, dict) and {"id", "title"} <= set(one) <= set(trydata.GOAL_KEYS)
                                                      and isinstance(one["id"], str) and one["id"] and isinstance(one["title"], str)
                                                      for one in goals):
                raise Refused("goals is a list of goals, each with id and title (text) and any other of %s; the rest are made up"
                              % ", ".join(trydata.GOAL_KEYS[2:]))
            board.goal_rows = [trydata.goal_row(trydata.PROJECTS[name]["company"], self.run.clock.now, one) for one in goals]
        if "label" in body:
            # W-J14: a label made on the board while the service runs (one a layer would put there): it joins the board's own labels.
            if not isinstance(body["label"], str) or body["label"] not in trydata.LAYER_LABELS:
                raise Refused("label is one of %s: it is added to the board's labels" % ", ".join(sorted(trydata.LAYER_LABELS)))
            board.label_ids[body["label"]] = trydata.LAYER_LABELS[body["label"]]
        if "remove_label" in body:
            # W-J22: the board no longer has that tag (a press that needs it is refused before any write, naming it).
            if body["remove_label"] not in board.label_ids:
                raise Refused("remove_label is one of the board's tags: %s" % ", ".join(sorted(board.label_ids)))
            board.label_ids.pop(body["remove_label"])
        if "remove_agent" in body:
            names = [one.get("name") for one in board.agent_rows]
            if body["remove_agent"] not in names:
                raise Refused("remove_agent is one of the board's agents: %s" % ", ".join(sorted(str(one) for one in names)))
            board.agent_rows[:] = [one for one in board.agent_rows if one.get("name") != body["remove_agent"]]
        if "filler" in body:
            try:
                trydata.filler(board, self.run.clock.now, body["filler"])
            except ValueError as why:
                raise Refused(str(why))
        if "lands_late" in body:
            # W-H16: the last update the board was sent for that ticket lands now, its comment with it (never written twice; an update
            # already applied is not applied again: the comment is the board's second write).
            identifier = body["lands_late"]
            if not isinstance(identifier, str) or not identifier:
                raise Refused("lands_late is a ticket's identifier, e.g. %s-97" % trydata.PROJECTS[name]["prefix"])
            try:
                board.lands_late(trydata.ticket_id(identifier), BOTH)
            except ValueError as why:
                raise Refused(str(why))
        return dict(board.knobs(), project=name)

    def ticket(self, body):
        name = self._project(body)
        identifier = body.get("identifier")
        if not isinstance(identifier, str) or not identifier:
            raise Refused("identifier is the ticket's identifier, e.g. %s-12" % trydata.PROJECTS[name]["prefix"])
        board = self.run.boards[name]
        lanes = {key: body[key] for key in self.LANES if key in body}
        if set(body) - {"project", "identifier", "round", "set", "comment", "read"} - set(self.LANES):
            raise Refused("a ticket takes project, identifier, round, set, comment and read, and %s" % ", ".join(self.LANES))
        if "run_hours" in lanes:
            lanes["run_hours"] = _number(lanes["run_hours"], "run_hours")
        if "round" in body or "set" in body or "comment" in body or lanes:
            round_ = body.get("round")
            try:
                if "round" in body or "set" in body or "comment" in body:
                    trydata.put_ticket(board, self.run.clock.now, identifier, None if round_ is None else str(round_), body.get("set"),
                                       body.get("comment"))
                if lanes:
                    trydata.lanes(board, self.run.clock.now, identifier, **lanes)
            except (KeyError, ValueError) as error:
                raise Refused(str(error.args[0]))
            if body.get("read", True) is not False and not self.run.read_now(name):
                raise Refused("the ticket was changed, and the read after it had not ended within 30 s")
        tid = trydata.ticket_id(identifier)
        if tid not in board.issues:
            raise LookupError("%s is not on the board of %s" % (identifier, name))
        ticket = board.issues[tid]
        row = board.list_row(ticket) if ticket.get("status") in trydata.OPEN_STATUSES else None
        return {"ticket": ticket, "comments": board.comments_by_issue.get(tid, []), "row": row, "links": board.links(tid)}

    LANES = ("assignee", "person", "tags", "status", "blocked_by", "children", "goal", "run", "run_hours")

    def get(self, body):
        """A GET of the stand-in board at `path` (after /api/), through the transport the service's reader uses (with --board fake, one
        made on the same board): its status and its JSON body (`text` when the body is not JSON), as the board gives them. Not counted."""
        name = self._project(body)
        if set(body) - {"project", "path", "method"}:
            raise Refused("get takes project, path and method (GET: it only reads)")
        if body.get("method", "GET") != "GET":
            raise Refused("get only reads: its method is GET; the board's writes are made by the service's presses")
        path = body.get("path")
        if not isinstance(path, str) or not path or path.startswith("/") or "://" in path:
            raise Refused("path is the board's address after /api/, with its query, e.g. issues/id-%s-1 or companies/%s/goals"
                          % (trydata.PROJECTS[name]["prefix"], trydata.PROJECTS[name]["company"]))
        board = self.run.boards[name]
        transport = self.run.transports.get(name) or StandInTransport(board, trydata.PROJECTS[name]["company"])
        answer = {"project": name, "path": path}
        with board.looking():
            try:
                reply = transport.get(API + path, {}, BOARD_TIMEOUT_S)
            except ValueError:
                raise Refused("the stand-in board cannot read %s: a limit in a query is a whole number" % path)
            except TransportError:
                return dict(answer, status=None, body=None, no_answer="the board did not answer (as the service's reader says it, "
                                                                      "\"the board did not answer within %g seconds\")" % BOARD_TIMEOUT_S)
        try:
            return dict(answer, status=reply.status, body=json.loads(reply.text) if reply.text else None)
        except ValueError:
            return dict(answer, status=reply.status, body=None, text=reply.text)

    def front(self, body):
        """With "hold": sets it ({...}) or clears it (null); without, only reads. `held` counts the requests held since the hold was set
        (kept after a clear, until the next hold). A hold while one is in force is refused."""
        if not self.run.info.get("front"):
            raise Refused("this run was started with --no-front: there is no front to hold a request")
        if body is not None:
            if set(body) - {"hold"}:
                raise Refused("front takes only hold: {...} to set it, null to clear it; with no hold it only reads")
            if "hold" in body:
                try:
                    self.run.hold.set(body["hold"])
                except ValueError as why:
                    raise Refused(str(why))
        return {"hold": self.run.hold.value, "held": self.run.hold.held}

    def read(self, body):
        name = self._project(body)
        kinds = body.get("kinds", ["view"])
        if not isinstance(kinds, list) or not kinds or not set(kinds) <= set(self.run.READ_KINDS):
            raise Refused("kinds is a list of %s" % ", ".join(self.run.READ_KINDS))
        if not self.run.read_now(name, tuple(kinds)):
            raise Refused("the reads behind the pages had not ended within 30 s (a slow or dead board?)")
        kept = self.run.project(name).store.load_list()          # None: no waiting list is kept (after `forget`, a read of other kinds)
        return {"project": name, "kept": kept.read_at if kept is not None else None}

    def switch(self, body):
        name = self._project(body)
        from qa import switches
        switch, on = body.get("name"), body.get("on")
        if switches.find(switch) is None:
            declared = switches.names()
            raise Refused("%r is not a declared switch: %s" % (switch, "the switches are " + ", ".join(declared) if declared else
                                                                "this version of the service declares none"))
        if self.run.project(name).store.set_switch(switch, _flag(on, "on")):
            self.run.wsgi.app.refresher.changed(self.run.project(name), free=True)      # as the settings page does (W-J8)
        return {"project": name, "switches": self.run.project(name).store.switch_states()}

    def counts(self, body):
        if body is not None and body.get("reset"):
            for board in self.run.boards.values():
                with board._lock:
                    board.calls.clear()
        return {"counts": {name: board.counts() for name, board in self.run.boards.items()}}

    def raw(self, body):
        name = self._project(body)
        source = body.get("source", "board")
        holders = {"board": self.run.transports, "git": self.run.git_transports, "app": self.run.app_transports,
                   "webhook": self.run.webhook_transports}
        if source not in holders:
            raise Refused("source is board, git, app or webhook")
        transport = holders[source].get(name)
        if transport is None:
            option = {"board": "--board", "git": "--githost", "app": "--apps", "webhook": "--webhook"}[source]
            raise Refused("raw answers of the %s are for a run started with %s http (and, for the webhook, a project that has one): "
                          "this one reads it in memory" % (source, option))
        if body.get("clear"):
            for table in ("raw", "raw_writes"):
                if isinstance(getattr(transport, table, None), dict):
                    getattr(transport, table).clear()
            if source == "webhook":
                transport.raw = None
            return {"project": name, "source": source, "cleared": True}
        status, text = body.get("status", 200), body.get("body")
        if not isinstance(status, int) or isinstance(status, bool) or not 100 <= status <= 599 or not isinstance(text, str):
            raise Refused("raw takes a status (100 to 599) and a body, as text")
        if source == "board":
            path, method = body.get("path"), body.get("method", "GET")
            if not isinstance(path, str) or not path or method not in ("GET", "POST", "PATCH"):
                raise Refused("a board raw answer takes path (after /api/) and method GET, POST or PATCH")
            if method == "GET":
                transport.raw[path] = (status, text)
            else:
                transport.raw_writes[(method, path)] = (status, text)
        elif source == "git":
            path = body.get("path")
            if not isinstance(path, str) or not path.startswith("projects/"):
                raise Refused("a git raw answer takes path, after the API root and without its query: projects/<group%2Frepo>/...")
            transport.raw[path.split("?")[0]] = (status, text)
        elif source == "app":
            key = (body.get("app"), body.get("environment"))
            if key not in transport.addresses.values():
                raise Refused("an app raw answer takes app and environment (dev or production) of an app with a status address: %s"
                              % sorted(set(transport.addresses.values())))
            transport.raw[key] = (status, text)
        else:
            transport.raw = (status, text)
        return {"project": name, "source": source, "status": status}

    def model(self, body):
        name = self._project(body)
        pieces = body.get("pieces")
        if pieces is None and "sdk_encoding" not in body:
            raise Refused("model takes pieces, sdk_encoding, or both")
        if pieces is not None and (not isinstance(pieces, list) or not pieces or not all(isinstance(one, str) for one in pieces)):
            raise Refused("pieces is a list of texts, each streamed as one piece of the model's answer")
        model = self.run.fake.model(name)
        if pieces is not None:
            model.chunks = list(pieces)
        delay = _number(body.get("delay_s", 0), "delay_s")
        model.before_each = (lambda index: time.sleep(delay)) if delay else None
        if "sdk_encoding" in body:
            model.sdk_encoding = _flag(body["sdk_encoding"], "sdk_encoding")
        return {"project": name, "pieces": model.chunks, "delay_s": delay, "sdk_encoding": model.sdk_encoding}

    # --- the store itself: test only, for "a list kept by an earlier version" and "no list kept" ---

    KEPT = {"board_list": None, "accepted_list": None, "archive_list": None, "repo_pulls": "repo", "release_facts": "tab", "open_lanes": None}
    FORGETTABLE = ("board_list", "accepted_list", "archive_list", "repo_pulls", "release_facts", "git_ahead", "ticket_branches",
                   "app_status", "open_lanes")

    def kept(self, body):
        """Writes `body`, exactly as given (any text: JSON or not), as a kept list of the store, read now and with no problem. Test only:
        it bypasses every rule of the service, so the service then reads what an earlier version might have left. With no `body`: what
        is kept now, when it was read, why its latest try failed and when that was."""
        name = self._project(body)
        table, text, key = body.get("table"), body.get("body"), body.get("key")
        if table not in self.KEPT:
            raise Refused("table is one of %s" % ", ".join(self.KEPT))
        if "body" in body and not isinstance(text, str):
            raise Refused("body is the text to keep, as a string (a JSON value written out, or anything)")
        column = self.KEPT[table]
        if column is not None and not (isinstance(key, str) and key):
            raise Refused("%s is kept per %s: give it as key" % (table, column))
        now = self.run.clock.now
        if "body" not in body:
            return self._kept_now(name, table, column, key)
        with sqlite3.connect(self.run.project(name).store.path, timeout=10) as conn:
            if column is None:
                conn.execute("insert or replace into %s (id, read_at, body, problem, tried_at) values (1, ?, ?, '', ?)" % table,
                             (now, text, now))
            else:
                conn.execute("insert or replace into %s (%s, read_at, body, problem, tried_at) values (?, ?, ?, '', ?)" % (table, column),
                             (key, now, text, now))
        return {"project": name, "table": table, "key": key, "read_as_kept": self._read_as_kept(table, text)}

    def _kept_now(self, name, table, column, key):
        """The body kept now, as the store holds it, with when it was read, why the latest try failed ("" when it did not) and when
        that try was made (the run's clock; null: never)."""
        wanted = "select body, read_at, problem, tried_at from %s where " % table
        with sqlite3.connect(self.run.project(name).store.path, timeout=10) as conn:
            row = conn.execute(wanted + ("id = 1" if column is None else "%s = ?" % column), () if column is None else (key,)).fetchone()
        text, read_at, problem, tried_at = row if row else (None, None, "", None)
        return {"project": name, "table": table, "key": key, "body": text, "read_as_kept": text is not None and self._read_as_kept(table, text),
                "read_at": read_at, "problem": problem, "tried_at": tried_at}

    @staticmethod
    def _read_as_kept(table: str, text: str) -> bool:
        """Whether the service's own reader of that table takes `text` as what is kept. A body it does not read (not its shape, or one
        the cleaning would change) is to the service as if nothing were kept: the page says so and the source is read again."""
        from qa import archive, lanes, pulls, release_read, statuspage, waiting
        from qa.store import KeptList
        readers = {"board_list": waiting.snapshot_of, "archive_list": archive.Kept.from_json, "repo_pulls": pulls.from_json,
                   "release_facts": release_read.Facts.from_json, "open_lanes": lanes.Kept.from_json,
                   "accepted_list": lambda body: statuspage._kept_accepted(KeptList(0.0, body, "", 0.0))}
        return readers[table](text) is not None

    def forget(self, body):
        """Deletes what the store keeps of what the service read (the lists, the counts, the branches, the asked statuses): the next
        open finds no list kept, as on a first start. Posted statuses, presses, drafts, notes and sessions stay."""
        name = self._project(body)
        tables = body.get("tables", list(self.FORGETTABLE))
        if not isinstance(tables, list) or not tables or not set(tables) <= set(self.FORGETTABLE):
            raise Refused("tables is a list of %s" % ", ".join(self.FORGETTABLE))
        with sqlite3.connect(self.run.project(name).store.path, timeout=10) as conn:
            for table in tables:
                conn.execute("delete from app_status where source = 'asked'" if table == "app_status" else "delete from %s" % table)
        return {"project": name, "forgotten": tables}

    def scenario(self, body):
        name = self._project(body)
        kind, identifier = body.get("name"), body.get("identifier")
        if kind not in ("planning", "claim-unwritten") + tuple(HELD):
            raise Refused("name is planning, held-closed, held-landed, held-no-comment or claim-unwritten")
        if not isinstance(identifier, str) or not identifier:
            raise Refused("identifier is the ticket's identifier, e.g. %s-90" % trydata.PROJECTS[name]["prefix"])
        if kind == "planning":
            ticket = trydata.planning(self.run.boards[name], self.run.clock.now, identifier, blocked=_flag(body.get("blocked", False), "blocked"))
            self.run.read_now(name)
            return {"project": name, "ticket": ticket}
        note = body.get("note", "A note that rode with the Accept.")
        if not isinstance(note, str):
            raise Refused("note is text (empty: no note)")
        if kind == "claim-unwritten":
            if not note:
                raise Refused("claim-unwritten needs a note: it is what was sent")
            return dict(self.run.claim_unwritten(name, identifier, note), project=name)
        return dict(self.run.held_closed(name, identifier, note, reached=HELD[kind]), project=name)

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

    GETS = ("state", "clock", "board", "ticket", "counts", "kept", "get", "front")
    POSTS = ("clock", "board", "ticket", "read", "switch", "counts", "raw", "pull", "model", "scenario", "kept", "forget", "restart",
             "front", "get")

    def handle(self, method: str, path: str, body: Any) -> Tuple[int, Dict[str, Any]]:
        split = urlsplit(path)
        action = split.path.strip("/")
        if method == "GET":
            if action not in self.GETS:
                return 404, {"error": "no such action: GET %s answers %s" % (action, ", ".join(self.GETS))}
            query = {key: values[0] for key, values in parse_qs(split.query).items()}
            body = query if action in ("board", "ticket", "kept", "get") else None
            if action == "kept":
                body.pop("body", None)          # a GET reads what is kept: only a POST writes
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
            # Compared as bytes: a header holding a character outside ASCII is refused like any other wrong token.
            sent = self.headers.get("X-Try-Token", "").encode("utf-8", "replace")
            if self.client_address[0] != "127.0.0.1" or not hmac.compare_digest(sent, token.encode()):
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
