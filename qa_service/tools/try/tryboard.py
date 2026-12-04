"""The try harness's stand-in board: the fake board of the tests (qa/fakes/board.py) with what a live try run needs besides, and a
stand-in transport that lets the real board reader (qa/board_http.py) read the same board over its own HTTP code.

TryBoard adds, each one switchable from the control address:
- `sleep`: call name -> seconds the board really waits before it answers that call (the fake's own `slow` moves the clock instead);
- `comments_land`: a comment the board took (a comment post, or an update carrying one) is added to the ticket's comments, as the real
  board does; off, it is only recorded as a write, as the fake does;
- `reopens_on_comment`: a comment on a closed ticket reopens it (status `todo`, out of the closed list), as the board's rule says.

StandInTransport answers the addresses HttpBoard asks, under https://board.example.test/api/ and nothing else, by asking the TryBoard
and writing its answer as the board's JSON; `raw` (path -> (status, body)) answers a path with exactly that body instead, to serve what
the board might send (malformed JSON, a lone surrogate as `\\ud800`)."""
from __future__ import annotations

import datetime
import json
import threading
import time
from collections import Counter
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from qa.answer import Answer
from qa.board import Identity
from qa.fakes.board import FakeBoard
from qa.transport import Reply, Transport, TransportError

from trydata import BOARD_URL

API = BOARD_URL + "/api/"


class TryBoard(FakeBoard):
    def __init__(self, company: str, prefix: str):
        super().__init__(company, prefix)
        self.sleep: Dict[str, float] = {}
        self.comments_land = True
        self.reopens_on_comment = False
        self._land_lock = threading.Lock()

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return dict(Counter(name for name, _ in self.calls))

    def _note(self, method: str, *args) -> Optional[Answer]:
        wait = self.sleep.get(method, 0)
        if wait > 0:
            time.sleep(wait)
        return super()._note(method, *args)

    def _taken(self, call: str, answer: Answer) -> bool:
        """Whether the board did the write: it answered, or it did it and the answer was lost."""
        return answer.ok or (call in self.answer_lost and call not in self.write_lost and call not in self.problems)

    def _land(self, issue_id: str, body: str) -> None:
        if not self.comments_land or not body:
            return
        when = datetime.datetime.fromtimestamp(self.clock.now if self.clock else time.time(), datetime.timezone.utc)
        with self._land_lock:
            listed = self.comments_by_issue.setdefault(issue_id, [])
            listed.append({"id": "posted-%s-%d" % (issue_id, len(listed) + 1), "body": body, "authorType": "user",
                           "createdAt": when.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (when.microsecond // 1000)})
            if self.reopens_on_comment:
                closed = self.rows_by_status.get("done", [])
                if any(one.get("id") == issue_id for one in closed):
                    self.rows_by_status["done"] = [one for one in closed if one.get("id") != issue_id]
                    if issue_id in self.issues:
                        self.issues[issue_id] = dict(self.issues[issue_id], status="todo")

    def add_comment(self, issue_id, body):
        answer = super().add_comment(issue_id, body)
        if self._taken("add_comment", answer):
            self._land(issue_id, body)
        return answer

    def update_issue(self, issue_id, *, comment="", label_ids=None, assignee_agent_id="", status=""):
        slow = self.slow is not None and self.clock is not None and "update_issue" not in self.problems
        answer = super().update_issue(issue_id, comment=comment, label_ids=label_ids, assignee_agent_id=assignee_agent_id, status=status)
        if not slow and comment and self._taken("update_issue", answer) and answer.status != 422:     # a slow board lands its own comment
            self._land(issue_id, comment)
        return answer

    def knobs(self) -> Dict[str, Any]:
        """What the control can set, as it is now."""
        return {"slow": list(self.slow) if self.slow is not None else None, "dead": self.dead, "fail": dict(self.problems),
                "answer_lost": sorted(self.answer_lost), "write_lost": sorted(self.write_lost), "sleep": dict(self.sleep),
                "comments_land": self.comments_land, "reopens_on_comment": self.reopens_on_comment, "blocked_at": self.blocked_at,
                "applies_updates": self.applies_updates}


def _as_board_json(method: str, value: Any) -> Any:
    if method == "who_am_i":
        identity: Identity = value
        return {"companyIds": list(identity.company_ids), "isInstanceAdmin": identity.instance_admin}
    if method == "labels":
        return [{"id": label_id, "name": name} for name, label_id in value.items()]
    if method == "projects":
        return [{"id": project_id, "name": name} for project_id, name in value.items()]
    return value


class StandInTransport(Transport):
    """HttpBoard's transport in a try run: the board's addresses answered from a TryBoard, and no other address at all."""

    def __init__(self, board: TryBoard, company: str):
        self.board, self.company = board, company
        self.raw: Dict[str, Tuple[int, str]] = {}

    def _path(self, url: str) -> str:
        if not url.startswith(API):
            raise TransportError(False, "NotTheStandInBoard")
        return url[len(API):]

    def _reply(self, method: str, answer: Answer) -> Reply:
        if answer.ok:
            return Reply(200, json.dumps(_as_board_json(method, answer.value)))
        if answer.unknown:
            raise TransportError(True, "timeout")
        return Reply(answer.status or 500, json.dumps({"error": answer.problem}))

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        path = self._path(url)
        if path in self.raw:
            self.board._note("raw", path)
            status, body = self.raw[path]
            return Reply(status, body)
        split = urlsplit(path)
        parts, query = [unquote(one) for one in split.path.split("/")], {key: values[0] for key, values in parse_qs(split.query).items()}
        board = self.board
        if parts == ["cli-auth", "me"]:
            return self._reply("who_am_i", board.who_am_i())
        if len(parts) == 3 and parts[0] == "companies":
            if parts[1] != self.company:
                return Reply(404, "")
            if parts[2] in ("labels", "projects", "agents"):
                return self._reply(parts[2], getattr(board, parts[2])())
            if parts[2] == "heartbeat-runs":
                return self._reply("runs", board.runs(int(query.get("limit", "50"))))
            if parts[2] == "issues" and "labelId" in query:
                return self._reply("issues_with_label", board.issues_with_label(query["labelId"]))
            if parts[2] == "issues" and query.get("status") == "done" and "limit" in query:
                return self._reply("closed_tickets", board.closed_tickets(int(query["limit"])))
            if parts[2] == "issues" and "status" in query:
                return self._reply("issues_with_status", board.issues_with_status(query["status"]))
        if len(parts) == 2 and parts[0] == "issues":
            return self._reply("issue", board.issue(parts[1]))
        if len(parts) == 3 and parts[0] == "issues" and parts[2] == "comments":
            return self._reply("comments", board.comments(parts[1], int(query["limit"]) if "limit" in query else None))
        return Reply(404, "")

    def _write(self, method: str, url: str, body: str) -> Reply:
        path = self._path(url)
        sent = json.loads(body or "{}")
        parts = [unquote(one) for one in urlsplit(path).path.split("/")]
        board = self.board
        if method == "POST" and len(parts) == 3 and parts[0] == "issues" and parts[2] == "comments":
            return self._reply("add_comment", board.add_comment(parts[1], sent.get("body", "")))
        if method == "PATCH" and len(parts) == 2 and parts[0] == "issues":
            return self._reply("update_issue", board.update_issue(parts[1], comment=sent.get("comment", ""), label_ids=sent.get("labelIds"),
                                                                  assignee_agent_id=sent.get("assigneeAgentId", ""), status=sent.get("status", "")))
        if method == "POST" and parts == ["companies", self.company, "issues"]:
            return self._reply("create_issue", board.create_issue(title=sent.get("title", ""), description=sent.get("description", ""),
                                                                  assignee_agent_id=sent.get("assigneeAgentId", ""),
                                                                  project_id=sent.get("projectId", "")))
        return Reply(404, "")

    def post(self, url, headers, body, timeout):
        return self._write("POST", url, body)

    def patch(self, url, headers, body, timeout):
        return self._write("PATCH", url, body)
