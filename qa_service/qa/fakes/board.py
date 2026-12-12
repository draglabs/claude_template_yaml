"""A board that answers from what a test sets and records every call. Opens nothing."""
from __future__ import annotations

import datetime
import threading
from typing import Any, Dict, List, Optional, Tuple

from ..answer import Answer, Deadline
from ..board import SETTABLE_STATUSES, Board, Identity
from ..times import parse_time


# W-H15: what a lost answer left on the board, by write call. A press is ONE request (board_http.update_issue: one PATCH carrying the
# comment, the labels, the assignee and the status), and the board does it, for a caller with a board user's key as the service is, as
# two writes: the update first (status, assignee, labels), its comment after (the board's own PATCH handler, v2026.1202.0, as the item's
# owner read it). So a lost answer to an update left the update without its comment, or both. Nothing at all is `write_lost`. The
# comment without the update is no state one press can leave on the real board, so it cannot be set.
UPDATE_ONLY, BOTH = "update without its comment", "comment and label"
LANDED = {"update_issue": (UPDATE_ONLY, BOTH), "add_comment": ("comment",), "create_issue": ("ticket",)}
LANDED_WORDS = ('answer_lost names what reached the board for each write call: update_issue "update without its comment" or "comment and '
                'label", add_comment "comment", create_issue "ticket"; when nothing reached it, use write_lost. The board writes the '
                'update first, then the comment; so a comment without its update cannot happen.')


# The open statuses (W-J22): a ticket's row is in the status list of the one it has, and leaves another open one's when it moves.
OPEN = ("backlog", "todo", "in_progress", "in_review", "blocked")


def _changes(write) -> bool:
    """Whether an update changes the ticket beyond its comment: its labels, its assignee or its status (a finish sends no comment)."""
    return write.get("labels") is not None or bool(write.get("assignee")) or bool(write.get("status")) or bool(write.get("clear_user"))


class LostAnswers(dict):
    """The calls whose answer is lost, each with what reached the board. There is no shorthand: a call is never added without that."""

    def __init__(self, given=None):
        super().__init__()
        if given is None:
            return
        if not isinstance(given, dict):
            raise TypeError(LANDED_WORDS)
        for call, landed in given.items():
            self[call] = landed

    def __setitem__(self, call, landed):
        if landed not in LANDED.get(call, ()):
            raise ValueError("%r for %r: %s" % (landed, call, LANDED_WORDS))
        super().__setitem__(call, landed)

    def add(self, call):
        raise TypeError("answer_lost.add(%r) does not say what reached the board. %s" % (call, LANDED_WORDS))

    def update(self, *args, **kwargs):
        for call, landed in dict(*args, **kwargs).items():
            self[call] = landed

    def setdefault(self, call, landed=None):
        if call not in self:
            self[call] = landed
        return self[call]

    def discard(self, call):
        self.pop(call, None)


class FakeBoard(Board):
    def __init__(self, company: str = "acme", prefix: str = "ACM"):
        self.prefix = prefix                                          # the ticket prefix of the identifiers a created ticket gets
        self.identity = Answer(value=Identity((company,), False))
        self.label_ids: Dict[str, str] = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3", "dev_build": "label-10",
                                          "dev_refactor": "label-11"}
        self.project_names: Dict[str, str] = {}
        self.agent_rows: List[Dict[str, Any]] = []
        self.rows_by_label: Dict[str, List[Dict[str, Any]]] = {}      # label id -> ticket rows
        self.rows_by_status: Dict[str, List[Dict[str, Any]]] = {}     # status -> ticket rows
        self.comments_by_issue: Dict[str, List[Dict[str, Any]]] = {}  # ticket id -> comments
        self.problems: Dict[str, str] = {}                            # method name -> sentence: that read fails
        self.run_rows: List[Dict[str, Any]] = []                      # the heartbeat runs `runs` answers with
        self.open_rows: List[Dict[str, Any]] = []                     # W-J4: the company's open list, in the board's order
        self.goal_rows: List[Dict[str, Any]] = []                     # W-J4: the company's goals
        self.issues: Dict[str, Dict[str, Any]] = {}                   # ticket id -> the row `issue` answers with
        self.writes: List[Dict[str, Any]] = []                        # every write, as it would be sent
        self.calls: List[Tuple[str, Tuple]] = []
        # Ways a write can go wrong, by call name (add_comment, update_issue, create_issue):
        self.answer_lost = LostAnswers()     # call -> what reached the board (LANDED) when the answer never arrives
        self.write_lost: set = set()         # the answer never arrives and nothing reached the board
        self.raises: Dict[str, Exception] = {}      # the call raises before anything is done
        self.on_write = None                 # called with the call name just before a write is recorded
        # A slow board: its update is applied after a delay, in two parts (the comment; the labels, the hand-over and the status),
        # each at the time a test gives. The real board, for the service's key, writes the rest first and the comment after (see
        # LANDED): a test that has the comment come first stands for a state one press does not leave there. Never sleeps: it moves
        # the clock it is given. `slow` is (seconds until the comment is written, seconds until the rest is applied) from the moment
        # the update is sent; None: applied at once.
        self.clock = None                    # something with .now and .forward(seconds), the test's fake clock
        self.slow: Optional[Tuple[float, float]] = None
        self.deadline: Optional[Deadline] = None      # the budget the press gave the board it was last handed
        self.update_timeouts: List[float] = []        # what each update was given to answer in, as the real side would give it
        self._pending: List[Tuple[float, str, str, Dict[str, Any]]] = []      # (at, "comment" or "rest", ticket, what)
        self._applied: List[Dict[str, Any]] = []      # the updates (the records in `writes`) whose first write the board has made
        # A dead board: a ticket or comments read waits as long as the real side would let it (its 5 s, or what is left of the
        # budget it was handed, whichever is less), moving the test's clock, and fails; with nothing left it is not sent at all.
        self.dead = False
        self.dead_reads: List[Tuple[float, str]] = []      # (when it began, which ticket) of each read a dead board was sent
        self.together: Optional[int] = None    # when set, `comments` waits until this many are asked at once
        # As the real board is believed to (qa/comment_reads.py): a change to a ticket's comments moves its `updatedAt`. The rows the
        # label lists answer carry it moved by a millisecond for each change seen to that ticket's comments (whatever a test did to
        # `comments_by_issue`), so the time read from it is as good as unchanged. Off: it never moves.
        self.comments_move_updated = True
        self._comments_seen: Dict[str, Tuple[str, int]] = {}
        # The two kinds of waiting row the real board has (W-H10): None, rows as a test wrote them (the tests' rows carry no
        # blockedTransitionAt, as a ticket in review has none); a time, every ticket row answered that has no blockedTransitionAt of its
        # own carries this one, as a blocked ticket does.
        self.blocked_at: Optional[str] = None
        # An update the board answered is applied to the ticket and the lists, as the real board does it (one whose answer was lost is
        # left to the test, which says what a read finds).
        self.applies_updates = True
        self._barrier: Optional[threading.Barrier] = None
        self._lock = threading.Lock()

    @property
    def answer_lost(self) -> LostAnswers:
        return self._answer_lost

    @answer_lost.setter
    def answer_lost(self, given) -> None:
        self._answer_lost = given if isinstance(given, LostAnswers) else LostAnswers(given)

    def _lost_comment(self, ticket: str, body: str) -> None:
        """A comment that reached the board though its answer was lost: on the ticket, as a board user's (the service's key is a person's)."""
        if not body:
            return
        listed = self.comments_by_issue.setdefault(ticket, [])
        at = self.clock.now if self.clock is not None else 1_800_000_000.0
        listed.append({"id": "lost-%s-%d" % (ticket, len(listed) + 1), "body": body, "authorType": "user",
                       "createdAt": datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})

    def lands_late(self, ticket: str, landed: str) -> None:
        """The last update this board was sent for the ticket reaches it now, as far as `landed` names (the update without its comment, or
        both): what a slow board does late. Only an update the board was sent can land (one `write_lost` never reached it), and the
        comment is never written twice. An update the board has applied already is not applied a second time: its comment is the second
        write of the same request and changes nothing else, so a ticket another hand moved since stays as that hand left it."""
        if landed not in LANDED["update_issue"]:
            raise ValueError("%r: %s" % (landed, LANDED_WORDS))
        sent = [one for one in self.writes if one.get("call") == "update_issue" and one.get("ticket") == ticket]
        if not sent:
            raise ValueError("no update for %s reached this board, so nothing of one can land" % ticket)
        last = sent[-1]
        if _changes(last) and not any(one is last for one in self._applied):
            self._applied.append(last)
            self._apply_rest(ticket, last["labels"], last["assignee"], last["status"], last.get("clear_user", False))
        if landed == BOTH and last.get("body") and not any(one.get("body") == last["body"] for one in self.comments_by_issue.get(ticket, [])):
            self._lost_comment(ticket, last["body"])

    def count(self, method: str) -> int:
        return sum(1 for name, _ in self.calls if name == method)

    def _tick(self) -> None:
        """Applies what a slow update has got to by the clock's time."""
        if self.clock is None:
            return
        due = sorted((one for one in self._pending if one[0] <= self.clock.now), key=lambda one: (one[0], one[1] != "comment"))
        self._pending = [one for one in self._pending if one[0] > self.clock.now]
        for at, part, ticket, what in due:
            if part == "comment":
                self.comments_by_issue.setdefault(ticket, []).append(
                    {"id": "slow-%d" % len(self.comments_by_issue.get(ticket, [])), "body": what["body"], "createdAt": datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "authorType": "user"})
                continue
            self._applied.append(what["write"])
            self._apply_rest(ticket, what["labels"], what["assignee"], what["status"], what.get("clear_user", False))

    def _apply_rest(self, ticket: str, labels, assignee: str, status: str, clear_user: bool = False) -> None:
        """The label change, the hand-over and the status of an update, applied: the ticket row carries them, and it leaves the lists of
        the labels it no longer carries (None: the labels are left as they were, as Start sends none, W-J22)."""
        row = dict(self.issues.get(ticket) or {"id": ticket})
        names = {one: name for name, one in self.label_ids.items()}
        names.update({one.get("id"): one.get("name") for one in row.get("labels") or [] if isinstance(one, dict)})
        if labels is not None:
            row["labelIds"] = list(labels)
            row["labels"] = [{"id": one, "name": names.get(one, one)} for one in labels]
        # Only what the update sent: Start sends no assignee (W-J22), and the board leaves the one it has.
        row.update({key: value for key, value in (("assigneeAgentId", assignee), ("status", status)) if value})
        if clear_user:
            row["assigneeUserId"] = None
        self.issues[ticket] = row
        if row.get("status") is not None:
            for rows in self.rows_by_status.values():
                rows[:] = [dict(row) if one.get("id") == ticket else one for one in rows]
            for state, rows in list(self.rows_by_status.items()):
                if state != row.get("status") and state in OPEN and any(one.get("id") == ticket for one in rows):
                    self.rows_by_status[state] = [one for one in rows if one.get("id") != ticket]
        for label_id, rows in self.rows_by_label.items():
            if labels is not None and label_id not in labels:
                self.rows_by_label[label_id] = [one for one in rows if one.get("id") != ticket]
            else:
                rows[:] = [dict(row) if one.get("id") == ticket else one for one in rows]

    def _slow_update(self, ticket: str, body: str, labels, assignee: str, status: str, clear_user: bool = False) -> Answer:
        """An update to a slow board: sent at once, applied later. The call waits as long as the real side would let it, which is
        all that is left of the press's budget, and gives the answer if the board is done by then, else "no answer"."""
        left = self.deadline.remaining() if self.deadline is not None else float("inf")
        self.update_timeouts.append(left)
        comment_after, rest_after = self.slow
        sent = self.clock.now
        with self._lock:
            self.writes.append(dict(call="update_issue", ticket=ticket, body=body, labels=list(labels) if labels is not None else None,
                                    assignee=assignee, status=status, clear_user=clear_user))
            written = self.writes[-1]
        if body:
            self._pending.append((sent + comment_after, "comment", ticket, {"body": body}))
        self._pending.append((sent + rest_after, "rest", ticket, {"labels": list(labels) if labels is not None else None, "assignee": assignee,
                                                                    "status": status, "clear_user": clear_user, "write": written}))
        if rest_after <= left:
            self.clock.forward(rest_after)
            self._tick()
            return Answer(value={"id": ticket})
        self.clock.forward(max(left, 0))
        self._tick()
        return Answer(problem="updating the ticket could not be done: the board did not answer within %g seconds" % round(left, 1),
                      unknown=True, cause="no answer after %g s" % round(left, 1))

    def _dead(self, method: str, issue_id: str) -> Answer:
        left = self.deadline.remaining() if self.deadline is not None else 5.0
        if left <= 0:
            return Answer(problem="reading could not be done: the budget was already spent, so this was not sent")
        with self._lock:
            self.calls.append((method, (issue_id,)))
            self.dead_reads.append((self.clock.now, issue_id))
        waited = min(5.0, left)
        self.clock.forward(waited)
        return Answer(problem="reading could not be done: the board did not answer within %g seconds" % waited, cause="no answer after %g s" % waited)

    def _note(self, method: str, *args) -> Optional[Answer]:
        self._tick()
        with self._lock:
            self.calls.append((method, args))
        if method in self.problems:
            return Answer(problem=self.problems[method])
        return None

    def who_am_i(self):
        return self._note("who_am_i") or self.identity

    def labels(self):
        return self._note("labels") or Answer(value=dict(self.label_ids))

    def projects(self):
        return self._note("projects") or Answer(value=dict(self.project_names))

    def agents(self):
        return self._note("agents") or Answer(value=list(self.agent_rows))

    def _moved(self, row):
        """The row as the board would answer it now: its `updatedAt` moved once for each change to the ticket's comments."""
        row = self._blocked(row)
        issue = row.get("id") if isinstance(row, dict) else None
        if not self.comments_move_updated or not isinstance(issue, str) or not isinstance(row.get("updatedAt"), str):
            return row
        # Every change counts, the comment a press writes itself included, as on the real board (W-H10).
        now = repr(self.comments_by_issue.get(issue, []))
        seen, moves = self._comments_seen.get(issue, (now, 0))
        if seen != now:
            moves += 1
        self._comments_seen[issue] = (now, moves)
        at = parse_time(row["updatedAt"])
        if not moves or at is None:
            return row
        moved = datetime.datetime.fromtimestamp(at + moves / 1000.0, datetime.timezone.utc)
        return dict(row, updatedAt=moved.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (moved.microsecond // 1000))

    def _blocked(self, row):
        """The row with the board's blocked time, when this board's rows are the blocked kind and the row has none of its own."""
        if self.blocked_at is None or not isinstance(row, dict) or "blockedTransitionAt" in row:
            return row
        return dict(row, blockedTransitionAt=self.blocked_at)

    def issues_with_label(self, label_id):
        return self._note("issues_with_label", label_id) or Answer(value=[self._moved(one) for one in self.rows_by_label.get(label_id, [])])

    def issues_with_status(self, status):
        if status == "backlog":
            # W-J22: the Backlog's list (Start's), read at every board step: a test fails it by its own name, "issues_with_status:backlog",
            # so one that fails the accepted tickets' read ("issues_with_status", the done list) fails that read alone, as before.
            self._tick()
            with self._lock:
                self.calls.append(("issues_with_status", (status,)))
            if "issues_with_status:backlog" in self.problems:
                return Answer(problem=self.problems["issues_with_status:backlog"])
            return Answer(value=list(self.rows_by_status.get(status, [])))
        return self._note("issues_with_status", status) or Answer(value=list(self.rows_by_status.get(status, [])))

    def closed_tickets(self, limit):
        # As the board is believed to: the closed tickets in its own order (here, as a test wrote them), cut at the limit.
        return self._note("closed_tickets", limit) or Answer(value=[self._moved(one) for one in self.rows_by_status.get("done", [])][:limit])

    def open_tickets(self, statuses, limit):
        # As the board is believed to: the open rows in the statuses asked, in its own order (as a test wrote them), cut at the limit.
        wanted = set(statuses)
        return self._note("open_tickets", tuple(statuses), limit) or Answer(
            value=[self._moved(one) for one in self.open_rows if one.get("status") in wanted][:limit])

    def goals(self):
        return self._note("goals") or Answer(value=[dict(one) for one in self.goal_rows])

    def runs(self, limit):
        # The board answers the newest runs first, cut at the limit; so does the fake, whatever order a test wrote them in.
        newest = sorted((dict(one) for one in self.run_rows), key=lambda one: -(parse_time(one.get("createdAt")) or float("-inf")))
        return self._note("runs", limit) or Answer(value=newest[:limit])

    def comments(self, issue_id, newest=None):
        if self.dead:
            return self._dead("comments", issue_id)
        failed = self._note("comments", issue_id, newest)
        if self.together:
            with self._lock:
                if self._barrier is None:
                    self._barrier = threading.Barrier(self.together, timeout=5)
            self._barrier.wait()      # a read that is not side by side with the others never gets past this
        listed = self.comments_by_issue.get(issue_id, [])
        # The board sends a ticket's comments newest first; so does the fake, whatever order a test wrote them in.
        newest_first = sorted(listed, key=lambda one: -(parse_time(one.get("createdAt")) or float("-inf")))
        return failed or Answer(value=newest_first[:newest] if newest else newest_first)       # "the newest N", as the board does

    def issue(self, issue_id):
        if self.dead:
            return self._dead("issue", issue_id)
        failed = self._note("issue", issue_id)
        if failed:
            return failed
        row = self.issues.get(issue_id)
        return Answer(value=dict(self._blocked(row))) if row is not None else Answer(problem="reading the ticket could not be done: the board has no such thing (HTTP 404)", status=404)

    def _write(self, call: str, **fields) -> Answer:
        failed = self._note(call, fields.get("ticket"))
        if failed:
            return failed
        if call in self.raises:
            raise self.raises[call]
        if self.on_write:
            self.on_write(call)
        lost = "the board did not answer within 5 seconds"
        if call in self.write_lost:
            return Answer(problem="the call could not be done: " + lost, unknown=True, cause="no answer after 5 s")
        with self._lock:
            self.writes.append(dict(call=call, **fields))
            written, number = self.writes[-1], len(self.writes)
        landed = self.answer_lost.get(call)
        if landed:
            if call == "update_issue" and _changes(fields):
                self._applied.append(written)
                self._apply_rest(fields["ticket"], fields["labels"], fields["assignee"], fields["status"], fields.get("clear_user", False))
            if call == "add_comment" or landed == BOTH:
                self._lost_comment(fields["ticket"], fields.get("body", ""))
            return Answer(problem="the call could not be done: " + lost, unknown=True, cause="no answer after 5 s")
        if call == "update_issue" and _changes(fields) and self.applies_updates:
            self._applied.append(written)
            self._apply_rest(fields["ticket"], fields["labels"], fields["assignee"], fields["status"], fields.get("clear_user", False))
        return Answer(value={"id": "new-%d" % number, "identifier": "%s-%d" % (self.prefix, 900 + number)})

    def add_comment(self, issue_id, body):
        return self._write("add_comment", ticket=issue_id, body=body)

    def update_issue(self, issue_id, *, comment="", label_ids=None, assignee_agent_id="", status="", clear_user=False):
        if status and status not in SETTABLE_STATUSES:
            return Answer(problem="updating the ticket could not be done: %r is not a status this service sets" % status)
        if status == "in_progress" and not assignee_agent_id:
            # The real board answers 422 to an in_progress update that names no assignee; so does the fake.
            self._note("update_issue", issue_id)
            return Answer(problem="updating the ticket could not be done: the board answered HTTP 422: in_progress needs an assignee", status=422)
        person = (self.issues.get(issue_id) or {}).get("assigneeUserId")
        if assignee_agent_id and person and not clear_user:
            # W-J22, seen on a live board: a ticket has ONE assignee, an agent or a person. Naming an agent while a person holds it, and
            # not clearing the person, is refused.
            self._note("update_issue", issue_id)
            return Answer(problem="updating the ticket could not be done: the board answered HTTP 422: a ticket has one assignee", status=422)
        if self.slow is not None and self.clock is not None and "update_issue" not in self.problems:
            self._note("update_issue", issue_id)
            return self._slow_update(issue_id, comment, label_ids, assignee_agent_id, status, clear_user)
        return self._write("update_issue", ticket=issue_id, body=comment, labels=list(label_ids) if label_ids is not None else None,
                           assignee=assignee_agent_id, status=status, clear_user=clear_user)

    def create_issue(self, *, title, description, assignee_agent_id, project_id):
        return self._write("create_issue", ticket=None, title=title, body=description, assignee=assignee_agent_id, project=project_id)
