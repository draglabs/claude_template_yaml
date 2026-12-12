"""The try harness's stand-in board: the fake board of the tests (qa/fakes/board.py) with what a live try run needs besides, and a
stand-in transport that lets the real board reader (qa/board_http.py) read the same board over its own HTTP code.

TryBoard adds, each one switchable from the control address:
- `sleep`: call name -> seconds the board really waits before it answers that call (the fake's own `slow` moves the clock instead).
  A wait as long as the reader would wait (5 s for a read, what is left of a press's 30 s for its update) is not answered at all: the
  call fails as the real reader says a board that did not answer;
- `down`: every call fails at once as one the board did not answer (no clock is moved; the fake's own `dead` is never used here);
- `issue_fails`: ticket id -> sentence: reading that one ticket fails (502), every other ticket reads as before;
- `refuse`: write call -> {"status", "body"}: the board refuses that write with that HTTP status and JSON body, as the real reader
  would say it (in both board modes); nothing is written;
- `comments_land`: a comment the board took and answered (a comment post, or an update carrying one) is added to the ticket's comments,
  as the real board does; off, it is only recorded as a write, as the fake does. A write whose answer was lost lands what `answer_lost`
  names for it (W-H15: for an update "update without its comment" or "comment and label"), whatever this says;
- `reopens_on_comment`: a comment on a closed ticket that has an assigned agent reopens it (status `todo`, out of the closed list), as the
  board's rule says (Paperclip v2026.1207.0); one nobody holds stays closed;
- `answers_whole` (W-J2 fix 1): an update the board took is answered with the ticket as it stands after it, every field, as the live
  board answers; off (the default), with the fake's short answer. A ticket with a long description then gives an answer longer than
  the 2000 characters the service keeps of it.

W-J3: the company's list of open tickets (`open_tickets`, GET issues?status=<open statuses>&limit=n) and its goals (`goals`, GET
goals), read through `_note` like every other read (so `fail`, `dead`, `sleep` and the counts apply to them, by those names). Its rows
are the tickets as kept, with what the live board's list row carries besides: `blockerAttention` (from `blocked_by` and `children`, the
links, decided at each read so a blocker closing frees the ticket; `attention_set` a form a layer gives a ticket with no link), `activeRun` (from `run_rows`, the runs the heartbeat-runs read answers),
`goalId`, and the description cut at LIST_DESCRIPTION_CHARS with `descriptionTruncated`. The single ticket read carries the whole
`blockedBy` and `blocks` lists (`links`; a child is in neither). The per-label lists' rows carry the same keys as the open list's.

`looking()`: the control's `get` reads through the transport inside it, so the board answers as it would the service (a read with a
whole budget of its own: `fail`, `dead`, `sleep` apply) while nothing of the look is counted (`calls`) or remembered (the comments seen,
which move a row's `updatedAt`).

StandInTransport answers the addresses HttpBoard asks, under https://board.example.test/api/ and nothing else, by asking the TryBoard
and writing its answer as the board's JSON; `raw` (path -> (status, body)) answers a path with exactly that body instead, to serve what
the board might send (malformed JSON, a lone surrogate as `\\ud800`)."""
from __future__ import annotations

import contextlib
import datetime
import json
import threading
import time
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from qa.answer import Answer
from qa.board import Identity
from qa.board_http import GATEWAY_ERRORS, _board_words
from qa.services import BOARD_TIMEOUT_S
from qa.fakes.board import FakeBoard
from qa.pressed import RUN_FIELDS
from qa.transport import Reply, Transport, TransportError

from trydata import BOARD_URL, OPEN_STATUSES, no_attention

API = BOARD_URL + "/api/"
# The three writes and what the real reader calls each in its sentences (qa/board_http.py).
WRITES = {"add_comment": "posting the comment", "update_issue": "updating the ticket", "create_issue": "creating the ticket"}
NO_ANSWER = "no answer after"
# W-J3: the statuses that resolve a blocker, the runs that are active, and where the live board cuts a description in a list row (1,200
# characters, read on the real board). The statuses of an open ticket are trydata.OPEN_STATUSES.
RESOLVED = ("done", "cancelled")
ACTIVE_RUN = ("queued", "running")
LIST_DESCRIPTION_CHARS = 1200


class _Looking(threading.local):
    on = False


class _Calls(list):
    """The board's calls: a call made while the control looks (`TryBoard.looking`) is not one, so `counts` stays what the service did."""

    def __init__(self, looking: _Looking):
        super().__init__()
        self._looking = looking

    def append(self, call) -> None:
        if not self._looking.on:
            super().append(call)


class _Seen(dict):
    """What the board has seen of each ticket's comments (FakeBoard._moved): a look does not record it, so it moves no `updatedAt`."""

    def __init__(self, looking: _Looking):
        super().__init__()
        self._looking = looking

    def __setitem__(self, key, value) -> None:
        if not self._looking.on:
            super().__setitem__(key, value)


class TryBoard(FakeBoard):
    def __init__(self, company: str, prefix: str):
        super().__init__(company, prefix)
        self._looking = _Looking()
        self.calls = _Calls(self._looking)
        self._comments_seen = _Seen(self._looking)
        self.sleep: Dict[str, float] = {}
        self.comments_land = True
        self.reopens_on_comment = False
        self.answers_whole = False
        self.down = False
        self.refuse: Dict[str, Dict[str, Any]] = {}
        self.issue_fails: Dict[str, str] = {}       # ticket id -> the sentence a read of that one ticket fails with
        self.blocked_by: Dict[str, List[str]] = {}  # ticket id -> the ids of the tickets it is blocked by (W-J1, W-J3)
        self.children: Dict[str, List[str]] = {}    # ticket id -> the ids of its child tickets it waits on (W-J3)
        self.attention_set: Dict[str, Dict[str, Any]] = {}     # ticket id -> a blockerAttention a layer gives it, when it has no link
        self.goal_rows: List[Dict[str, Any]] = []   # the company's goals, as the board's goal rows (W-J3)
        self.filler_count = 0                       # how many filler tickets trydata.filler keeps on the board (W-J3)
        self._land_lock = threading.Lock()

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return dict(Counter(name for name, _ in self.calls))

    def _no_answer(self, method: str, waited: float) -> Answer:
        what = WRITES.get(method, "reading the board")
        return Answer(problem="%s could not be done: the board did not answer within %g seconds" % (what, round(waited, 1)),
                      unknown=method in WRITES, cause="%s %g s" % (NO_ANSWER, round(waited, 1)))

    @contextlib.contextmanager
    def looking(self):
        """The control's look (its `get`), in this thread: the board answers as to the service, a read with a whole budget of its own,
        and nothing of it is counted or remembered."""
        self._looking.on = True
        try:
            yield
        finally:
            self._looking.on = False

    def _limit(self, method: str) -> float:
        """How long the real reader would wait for this call: a read 5 s at most, a press's update all that is left of its budget."""
        fresh = self.deadline is None or self._looking.on
        left = float(BOARD_TIMEOUT_S) if fresh else self.deadline.remaining()
        return max(0.0, left if method == "update_issue" else min(float(BOARD_TIMEOUT_S), left))

    def _note(self, method: str, *args) -> Optional[Answer]:
        if self.down:
            with self._lock:
                self.calls.append((method, args))
            return self._no_answer(method, self._limit(method))
        wait = self.sleep.get(method, 0)
        if wait > 0:
            limit = self._limit(method)
            if wait >= limit:
                time.sleep(limit)
                with self._lock:
                    self.calls.append((method, args))
                return self._no_answer(method, limit)
            time.sleep(wait)
        return super()._note(method, *args)

    def refused(self, method: str) -> Optional[Answer]:
        """The refusal set for this write, as the real reader says it; None when it is not refused. A `sleep` set for the same call is
        waited first (a slow refusal), and one as long as the reader waits is no answer at all, as for any call."""
        refusal = self.refuse.get(method)
        if refusal is None:
            return None
        wait, limit = self.sleep.get(method, 0), self._limit(method)
        if wait > 0:
            time.sleep(min(wait, limit))
        with self._lock:
            self.calls.append((method, ("refused",)))
        if wait > 0 and wait >= limit:
            return self._no_answer(method, limit)
        status, body = refusal["status"], json.dumps(refusal.get("body", ""))
        words = _board_words(body, ())
        return Answer(problem="%s could not be done: the board answered HTTP %d%s" % (WRITES[method], status, ": " + words if words else ""),
                      status=status, unknown=status in GATEWAY_ERRORS)

    def comments(self, issue_id, newest=None):
        if self.down:
            return self._note("comments", issue_id, newest)
        return super().comments(issue_id, newest)

    def issue(self, issue_id):
        if self.down:
            return self._note("issue", issue_id)
        if issue_id in self.issue_fails:
            with self._lock:
                self.calls.append(("issue", (issue_id,)))
            return Answer(problem=self.issue_fails[issue_id], status=502)
        answer = super().issue(issue_id)
        if not answer.ok:
            return answer
        if self._linked_here(issue_id):
            return Answer(value=dict(answer.value, **self.links(issue_id)))
        return Answer(value=dict(self.links(issue_id), **answer.value))     # a ticket's own lists, put there by a layer, are kept

    def _linked_here(self, tid: str) -> bool:
        return tid in self.blocked_by or any(tid in blockers for blockers in self.blocked_by.values())

    # --- W-J3: the open list, the goals, and what a row carries of links and runs ---

    def _linked(self, tid: str) -> Dict[str, Any]:
        """An entry of the single read's `blockedBy` / `blocks`, with the fields the live board's has."""
        row = self.issues.get(tid) or {}
        return {"id": tid, "identifier": row.get("identifier"), "title": row.get("title"), "status": row.get("status"),
                "displayStatus": row.get("status"), "priority": row.get("priority", "medium"), "assigneeAgentId": row.get("assigneeAgentId"),
                "assigneeUserId": row.get("assigneeUserId"), "scheduledRetry": None, "activeRecoveryAction": None}

    def _open(self, ids) -> List[str]:
        return [one for one in ids if (self.issues.get(one) or {}).get("status") not in RESOLVED]

    def _terminal(self, tid: str) -> Dict[str, Any]:
        row = self.issues.get(tid) or {}
        return {"id": tid, "identifier": row.get("identifier"), "title": row.get("title")}

    def links(self, tid: str) -> Dict[str, List[Dict[str, Any]]]:
        """The single read's `blockedBy` and `blocks`: every link, resolved or not, each with where that ticket stands."""
        return {"blockedBy": [self._linked(one) for one in self.blocked_by.get(tid, [])],
                "blocks": [self._linked(one) for one, blockers in self.blocked_by.items() if tid in blockers]}

    def attention(self, tid: str) -> Dict[str, Any]:
        """The list row's `blockerAttention`, decided from the links made here: an open blocked-by link is `active_dependency`, an open
        child `covered` / `active_child`; both count in `unresolvedBlockerCount`, the first names the sample. With none open, the
        no-link form (trydata.NO_ATTENTION)."""
        links, children = self._open(self.blocked_by.get(tid, [])), self._open(self.children.get(tid, []))
        if not links and not children:
            return no_attention()
        first = (links or children)[0]
        found = dict(no_attention(), unresolvedBlockerCount=len(links) + len(children), coveredBlockerCount=len(children),
                     blockingTreeLive=True, sampleBlockerIdentifier=(self.issues.get(first) or {}).get("identifier"),
                     terminalBlocker=self._terminal(first), terminalBlockerIssueId=first)
        if links:
            return dict(found, state="blocked", reason="active_dependency", directBlockerIssueId=first)
        return dict(found, state="covered", reason="active_child")

    def _row_attention(self, tid: str, row: Dict[str, Any]) -> Dict[str, Any]:
        """A link made here decides; else a form a layer gave the ticket; else the ticket's own (a layer's field); else no link."""
        if tid in self.blocked_by or tid in self.children:
            return self.attention(tid)
        if tid in self.attention_set:
            return json.loads(json.dumps(self.attention_set[tid]))
        return row["blockerAttention"] if "blockerAttention" in row else self.attention(tid)

    def active_run(self, tid: str) -> Optional[Dict[str, Any]]:
        """The list row's `activeRun`: the newest queued or running run of the ticket, as the heartbeat-runs read has it; else None."""
        mine = [one for one in self.run_rows if one.get("issueId") == tid and one.get("status") in ACTIVE_RUN]
        if not mine:
            return None
        newest = max(mine, key=lambda one: str(one.get("createdAt") or ""))
        return {key: newest.get(key) for key in RUN_FIELDS}

    def run_keys(self, tid: str, row: Dict[str, Any]) -> Dict[str, Any]:
        """W-J5: four keys seen on a live list row whose meaning was not read on a live ticket, made up here (README): `startedAt` the
        earliest start of any run of the ticket (null with none), `lastActivityAt` its `updatedAt`, `executionRunId` the active run's id
        (null with none), `checkoutRunId` always null."""
        begun = sorted(str(one.get("startedAt") or one.get("createdAt")) for one in self.run_rows
                       if one.get("issueId") == tid and (one.get("startedAt") or one.get("createdAt")))
        active = self.active_run(tid)
        return {"startedAt": begun[0] if begun else None, "lastActivityAt": row.get("updatedAt"),
                "executionRunId": active.get("id") if active else None, "checkoutRunId": None}

    def list_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        tid = row.get("id")
        description = row.get("description") or ""
        return dict(row, goalId=row.get("goalId"), blockerAttention=self._row_attention(tid, row), activeRun=self.active_run(tid),
                    description=description[:LIST_DESCRIPTION_CHARS], descriptionTruncated=len(description) > LIST_DESCRIPTION_CHARS,
                    **self.run_keys(tid, row))

    def open_tickets(self, statuses, limit: int):
        """The company's open tickets in `statuses`, labelled or not, in the order they were put on the board, cut at `limit`."""
        wanted = set(statuses)
        return self._note("open_tickets", tuple(sorted(wanted)), limit) or Answer(
            value=[self.list_row(self._moved(row)) for row in list(self.issues.values()) if row.get("status") in wanted][:max(0, limit)])

    def issues_with_status(self, status):
        """W-J22: an open status's list (the Backlog's, for Start) is the board's tickets in that status now, as list rows; a closed one
        (`done`) is the fake's own list."""
        if status not in OPEN_STATUSES:
            return super().issues_with_status(status)
        return self._note("issues_with_status", status) or Answer(
            value=[self.list_row(self._moved(row)) for row in list(self.issues.values()) if row.get("status") == status])

    def issues_with_label(self, label_id):
        """As the fake's, each row with what the live board's list row carries: the same keys as an open-list row."""
        answer = super().issues_with_label(label_id)
        return Answer(value=[self.list_row(one) for one in answer.value]) if answer.ok else answer

    def goals(self):
        return self._note("goals") or Answer(value=[dict(one) for one in self.goal_rows])

    def create_issue(self, *, title, description, assignee_agent_id, project_id):
        return self.refused("create_issue") or super().create_issue(title=title, description=description,
                                                                     assignee_agent_id=assignee_agent_id, project_id=project_id)

    def _taken(self, call: str, answer: Answer) -> bool:
        """Whether the board did the write and answered. A write whose answer was lost lands what `answer_lost` names (the fake's own
        rule, `_lost_comment`), whatever `comments_land` says."""
        return answer.ok

    def _lost_comment(self, ticket: str, body: str) -> None:
        self._land(ticket, body, named=True)

    def _land(self, issue_id: str, body: str, named: bool = False) -> None:
        if not (self.comments_land or named) or not body:
            return
        when = datetime.datetime.fromtimestamp(self.clock.now if self.clock else time.time(), datetime.timezone.utc)
        with self._land_lock:
            listed = self.comments_by_issue.setdefault(issue_id, [])
            listed.append({"id": "posted-%s-%d" % (issue_id, len(listed) + 1), "body": body, "authorType": "user",
                           "createdAt": when.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (when.microsecond // 1000)})
            if self.reopens_on_comment:
                closed = self.rows_by_status.get("done", [])
                if any(one.get("id") == issue_id for one in closed) and self.issues.get(issue_id, {}).get("assigneeAgentId"):
                    self.rows_by_status["done"] = [one for one in closed if one.get("id") != issue_id]
                    if issue_id in self.issues:
                        self.issues[issue_id] = dict(self.issues[issue_id], status="todo")

    def add_comment(self, issue_id, body):
        refused = self.refused("add_comment")
        if refused:
            return refused
        answer = super().add_comment(issue_id, body)
        if self._taken("add_comment", answer):
            self._land(issue_id, body)
        return answer

    def update_issue(self, issue_id, *, comment="", label_ids=None, assignee_agent_id="", status="", clear_user=False):
        refused = self.refused("update_issue")
        if refused:
            return refused
        if self.down or self.sleep.get("update_issue", 0) >= self._limit("update_issue") > 0:
            return self._note("update_issue", issue_id)
        slow = self.slow is not None and self.clock is not None and "update_issue" not in self.problems
        answer = super().update_issue(issue_id, comment=comment, label_ids=label_ids, assignee_agent_id=assignee_agent_id, status=status,
                                      clear_user=clear_user)
        if not slow and comment and self._taken("update_issue", answer) and answer.status != 422:     # a slow board lands its own comment
            self._land(issue_id, comment)
        if answer.ok and self.answers_whole and issue_id in self.issues:
            return Answer(value=dict(self.issues[issue_id]))
        return answer

    def _apply_rest(self, ticket: str, labels, assignee: str, status: str, clear_user: bool = False) -> None:
        """As the fake applies an update, and the ticket joins the list of each known label it gains, as the board's lists are by label
        (W-H16: an Accept's ticket is in lead_review's list, which the accepted tickets read reads). W-J22, the runs as seen on a live
        board: a ticket handed to an agent and set in progress gets a run at once; one set `todo` with an agent gets a run within seconds
        and the board moves it to `in_progress` (here at once); a ticket reassigned away from an agent has that agent's run under way
        cancelled; a ticket left in the Backlog, or In Review with a person, gets none."""
        before = dict(self.issues.get(ticket) or {})
        super()._apply_rest(ticket, labels, assignee, status, clear_user)
        row = self.issues[ticket]
        now = self.clock.now if self.clock is not None else time.time()
        stamp = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        agent, was = row.get("assigneeAgentId"), before.get("assigneeAgentId")
        if was and agent != was:
            for run in self.run_rows:
                if run.get("issueId") == ticket and run.get("status") in ACTIVE_RUN:
                    run.update(status="cancelled", finishedAt=stamp)
        if agent and (status == "todo" or (assignee and status == "in_progress")):
            if status == "todo":
                row = self.issues[ticket] = dict(row, status="in_progress")
            self.run_rows.append({"id": "run-%s-%d" % (ticket, len(self.run_rows) + 1), "agentId": agent, "issueId": ticket,
                                  "status": "running", "createdAt": stamp, "startedAt": stamp, "finishedAt": None})
        for label_id in labels or ():
            if label_id in self.label_ids.values():
                listed = self.rows_by_label.setdefault(label_id, [])
                listed[:] = [one for one in listed if one.get("id") != ticket] + [dict(row)]

    def knobs(self) -> Dict[str, Any]:
        """What the control can set, as it is now."""
        return {"slow": list(self.slow) if self.slow is not None else None, "dead": self.down, "refuse": dict(self.refuse), "fail": dict(self.problems),
                "answer_lost": dict(self.answer_lost), "write_lost": sorted(self.write_lost), "sleep": dict(self.sleep),
                "comments_land": self.comments_land, "answers_whole": self.answers_whole, "issue_fails": dict(self.issue_fails), "reopens_on_comment": self.reopens_on_comment, "blocked_at": self.blocked_at,
                "applies_updates": self.applies_updates, "goals": [dict(one) for one in self.goal_rows], "filler": self.filler_count,
                "blocked_by": {key: list(one) for key, one in self.blocked_by.items()}, "labels": dict(self.label_ids),
                "children": {key: list(one) for key, one in self.children.items()}}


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
        self.raw: Dict[str, Tuple[int, str]] = {}           # path (after /api/) -> its GET's answer
        self.raw_writes: Dict[Tuple[str, str], Tuple[int, str]] = {}      # (POST or PATCH, path) -> its answer

    def _path(self, url: str) -> str:
        if not url.startswith(API):
            raise TransportError(False, "NotTheStandInBoard")
        return url[len(API):]

    def _reply(self, method: str, answer: Answer) -> Reply:
        if answer.ok:
            return Reply(200, json.dumps(_as_board_json(method, answer.value)))
        if answer.unknown or (answer.cause or "").startswith(NO_ANSWER):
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
            if parts[2] == "issues" and "status" in query and "limit" in query:
                statuses = {one for one in query["status"].split(",") if one}
                if statuses and statuses <= set(OPEN_STATUSES):
                    return self._reply("open_tickets", board.open_tickets(statuses, int(query["limit"])))
            if parts[2] == "goals":
                return self._reply("goals", board.goals())
            if parts[2] == "issues" and "status" in query:
                return self._reply("issues_with_status", board.issues_with_status(query["status"]))
        if len(parts) == 2 and parts[0] == "issues":
            return self._reply("issue", board.issue(parts[1]))
        if len(parts) == 3 and parts[0] == "issues" and parts[2] == "comments":
            return self._reply("comments", board.comments(parts[1], int(query["limit"]) if "limit" in query else None))
        return Reply(404, "")

    def _write(self, method: str, url: str, body: str) -> Reply:
        path = self._path(url)
        if (method, path) in self.raw_writes:
            self.board._note("raw", method, path)
            status, text = self.raw_writes[(method, path)]
            return Reply(status, text)
        sent = json.loads(body or "{}")
        parts = [unquote(one) for one in urlsplit(path).path.split("/")]
        board = self.board
        call = ("add_comment" if method == "POST" and parts[:1] == ["issues"] else "update_issue" if method == "PATCH"
                else "create_issue")
        if call in board.refuse:
            refusal = board.refuse[call]
            if (board.refused(call).cause or "").startswith(NO_ANSWER):       # counted, and slept, as on the in-memory board
                raise TransportError(True, "timeout")
            return Reply(refusal["status"], json.dumps(refusal.get("body", "")))
        if method == "POST" and len(parts) == 3 and parts[0] == "issues" and parts[2] == "comments":
            return self._reply("add_comment", board.add_comment(parts[1], sent.get("body", "")))
        if method == "PATCH" and len(parts) == 2 and parts[0] == "issues":
            return self._reply("update_issue", board.update_issue(parts[1], comment=sent.get("comment", ""), label_ids=sent.get("labelIds"),
                                                                  assignee_agent_id=sent.get("assigneeAgentId", ""), status=sent.get("status", ""),
                                                                  clear_user="assigneeUserId" in sent and sent["assigneeUserId"] is None))
        if method == "POST" and parts == ["companies", self.company, "issues"]:
            return self._reply("create_issue", board.create_issue(title=sent.get("title", ""), description=sent.get("description", ""),
                                                                  assignee_agent_id=sent.get("assigneeAgentId", ""),
                                                                  project_id=sent.get("projectId", "")))
        return Reply(404, "")

    def post(self, url, headers, body, timeout):
        return self._write("POST", url, body)

    def patch(self, url, headers, body, timeout):
        return self._write("PATCH", url, body)
