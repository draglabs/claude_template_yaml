"""The real board: GET requests to `<base>/api/...` with the project's key in a header.

The key travels only in the Authorization header. It is in no URL, no answer and no sentence, and an
exception is reported by its class and never its text.
"""
from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

from .answer import Answer, Deadline
from . import redact
from .board import NEW_ISSUE_STATUS, SETTABLE_STATUSES, Board, Identity, api_base
from .transport import MAX_BODY_BYTES, Transport, TransportError, over_cap
from .wellformed import text as _text_of, usable_id, well_formed


def _problem(what: str, detail: str) -> str:
    return "%s could not be done: %s" % (what, detail)


# A write answered with one of these may have been done. They come from a gateway or proxy in front of the board's
# application (bad gateway, unavailable, gateway timeout, and the origin-unreachable and timed-out answers of a CDN), which
# says the application did not answer in time, not that it did not act. The board's own refusals (400, 401, 403, 404, 409,
# 422, 500) are answers of the application itself, and are refusals. Reads keep treating all of them as failures.
GATEWAY_ERRORS = (502, 503, 504, 520, 521, 522, 523, 524)

# The most of the board's own words a refused write repeats.
BOARD_WORDS_MAX = 200


def _board_words(text: str, secrets: Sequence[str]) -> str:
    """What a refused write's answer says for itself (`error` or `message`), redacted and then cut short; "" when it says nothing usable."""
    try:
        decoded = well_formed(json.loads(text))        # a refusal's words reach a page like any other text of the board
    except (ValueError, RecursionError):
        return ""
    for key in ("error", "message"):
        found = decoded.get(key) if isinstance(decoded, dict) else None
        if isinstance(found, str) and found.strip():
            return redact.shorten(found, secrets, BOARD_WORDS_MAX)
    return ""


def _usable(row: Mapping[str, Any]) -> bool:
    """Whether a ticket row, as the board sent it, can be used: its id passes wellformed.usable_id (it goes into addresses and the store
    as it is), and its identifier, when it is text, the same. A row with no identifier is the caller's to count (waiting.tickets_from)."""
    ticket, identifier = row.get("id"), row.get("identifier")
    return usable_id(ticket) and (not isinstance(identifier, str) or usable_id(identifier))


def _dropped(row: Mapping[str, Any]) -> Tuple[str, str]:
    return tuple(_text_of(row[key]) if isinstance(row.get(key), str) else "" for key in ("id", "identifier"))


class HttpBoard(Board):
    def __init__(self, base_url: str, company: str, key: str, transport: Transport, deadline: Deadline, timeout_s: float,
                 secrets: Sequence[str]):
        """`secrets` is every secret of the project: none of them is left in a sentence this side makes."""
        self._secrets = tuple(secrets)
        self._base = api_base(base_url)
        self._company = quote(company, safe="")
        self._key, self._transport, self._deadline, self._timeout_s = key, transport, deadline, timeout_s

    def _get(self, path: str, what: str, expect: type, tickets: bool = False) -> Answer[Any]:
        """`tickets`: the answer is ticket rows (a list: a row that cannot be used is left out and named in `dropped`) or one ticket (one
        that cannot be used is a refusal)."""
        return self._call("GET", path, what, expect, tickets=tickets)

    def _redact(self, words: str) -> str:
        """The board's own words with every secret of the project, and any bearer token it repeats, taken out."""
        return redact.redact(words.replace(self._key, "[key removed]") if self._key else words, self._secrets)

    def _call(self, method: str, path: str, what: str, expect: type, body: Optional[Mapping[str, Any]] = None,
              whole: bool = False, tickets: bool = False) -> Answer[Any]:
        answer = self._call_raw(method, path, what, expect, body, whole, tickets)
        return replace(answer, problem=self._redact(answer.problem)) if answer.problem else answer

    def _call_raw(self, method: str, path: str, what: str, expect: type, body: Optional[Mapping[str, Any]] = None,
                  whole: bool = False, tickets: bool = False) -> Answer[Any]:
        """`whole`: the call is given all that is left of the budget, not the shorter timeout a read has. Only a press's update is."""
        write = method != "GET"
        left = self._deadline.remaining()
        if left <= 0:
            return Answer(problem=_problem(what, "the budget of %s was already spent, so this was not sent" % self._deadline.spent_text))
        timeout = left if whole else min(self._timeout_s, left)
        headers = {"Authorization": "Bearer " + self._key, "Accept": "application/json"}
        url = "%s/api/%s" % (self._base, path)
        try:
            if method == "GET":
                reply = self._transport.get(url, headers, timeout)
            else:
                headers["Content-Type"] = "application/json"
                send = self._transport.post if method == "POST" else self._transport.patch
                reply = send(url, headers, json.dumps(body or {}), timeout)
        except TransportError as error:
            if error.timed_out:
                return Answer(problem=_problem(what, "the board did not answer within %g seconds" % round(timeout, 1)), unknown=write,
                              cause="no answer after %g s" % round(timeout, 1))
            return Answer(problem=_problem(what, "the board could not be reached (%s)" % error.kind), unknown=write, cause="connection lost")
        if reply.status in (401, 403):
            return Answer(problem=_problem(what, "the board refused this project's key (HTTP %d)" % reply.status), status=reply.status)
        if reply.status == 404:
            return Answer(problem=_problem(what, "the board has no such thing (HTTP 404)"), status=404)
        if reply.status >= 300:
            words = _board_words(reply.text, self._secrets + (self._key,)) if write else ""
            return Answer(problem=_problem(what, "the board answered HTTP %d%s" % (reply.status, ": " + words if words else "")),
                          status=reply.status, unknown=write and reply.status in GATEWAY_ERRORS)
        # From here the board said 2xx: a write it answered badly was done, as far as anyone can tell, so it is "not known".
        if over_cap(reply):
            return Answer(problem=_problem(what, "its answer is larger than the %d kB this page reads" % (MAX_BODY_BYTES // 1000)),
                          unknown=write, http=reply.status, cause="answer too large")
        if not reply.text.strip():
            return Answer(problem=_problem(what, "the board's answer was empty"), unknown=write, http=reply.status, cause="answer empty")
        try:
            decoded = json.loads(reply.text)
        except (ValueError, RecursionError):
            return Answer(problem=_problem(what, "the board's answer was not JSON"), unknown=write, http=reply.status, cause="answer not JSON")
        if not isinstance(decoded, expect):
            return Answer(problem=_problem(what, "the board's answer was not %s" % ("a list" if expect is list else "an object")),
                          unknown=write, http=reply.status, cause="answer of the wrong kind")
        dropped: List[Tuple[str, str]] = []
        if tickets and isinstance(decoded, dict) and not _usable(decoded):
            return Answer(problem=_problem(what, "the board's answer named the ticket in text that cannot be read"),
                          unknown=write, http=reply.status, cause="answer not readable text")
        if tickets and isinstance(decoded, list):
            dropped = [_dropped(row) for row in decoded if isinstance(row, dict) and not _usable(row)]
            decoded = [row for row in decoded if not isinstance(row, dict) or _usable(row)]
        try:
            return Answer(value=well_formed(decoded), dropped=tuple(dropped))
        except RecursionError:
            return Answer(problem=_problem(what, "the board's answer was not JSON"), unknown=write, http=reply.status, cause="answer not JSON")

    def who_am_i(self) -> Answer[Identity]:
        answered = self._get("cli-auth/me", "asking the board whose key this is", dict)
        if not answered.ok:
            return replace(answered, value=None)
        companies, admin = answered.value.get("companyIds"), answered.value.get("isInstanceAdmin")
        if not isinstance(companies, list) or not all(isinstance(one, str) for one in companies) or not isinstance(admin, bool):
            return Answer(problem=_problem("asking the board whose key this is",
                                           "its answer did not say which companies the key reaches and whether it is an instance admin"))
        return Answer(value=Identity(tuple(companies), admin))

    def _rows(self, path: str, what: str, tickets: bool = False) -> Answer[List[Dict[str, Any]]]:
        """`tickets`: the rows are tickets, and one whose id or identifier cannot be used is left out and named in `dropped`."""
        answered = self._get(path, what, list, tickets)
        if not answered.ok:
            return replace(answered, value=None)
        return Answer(value=[row for row in answered.value if isinstance(row, dict)], dropped=answered.dropped)

    def labels(self) -> Answer[Dict[str, str]]:
        answered = self._rows("companies/%s/labels" % self._company, "reading the board's labels")
        if not answered.ok:
            return replace(answered, value=None)
        found: Dict[str, str] = {}
        for row in answered.value:
            name, label_id = row.get("name"), row.get("id")
            if isinstance(name, str) and isinstance(label_id, str) and name.strip() and label_id.strip():
                found.setdefault(name.strip(), label_id.strip())
        return Answer(value=found)

    def projects(self) -> Answer[Dict[str, str]]:
        answered = self._rows("companies/%s/projects" % self._company, "reading the board's projects")
        if not answered.ok:
            return replace(answered, value=None)
        found: Dict[str, str] = {}
        for row in answered.value:
            project_id, name = row.get("id"), row.get("name")
            if isinstance(project_id, str) and isinstance(name, str) and project_id.strip() and name.strip():
                found.setdefault(project_id.strip(), name.strip())
        return Answer(value=found)

    def agents(self) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/agents" % self._company, "reading the board's agents")

    def issues_with_label(self, label_id: str) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/issues?labelId=%s" % (self._company, quote(label_id, safe="")),
                          "reading the tickets waiting for you", tickets=True)

    def issues_with_status(self, status: str) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/issues?status=%s" % (self._company, quote(status, safe="")),
                          "reading the tickets in one status", tickets=True)

    def closed_tickets(self, limit: int) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/issues?status=done&limit=%d" % (self._company, int(limit)), "reading the closed tickets", tickets=True)

    def open_tickets(self, statuses: Sequence[str], limit: int) -> Answer[List[Dict[str, Any]]]:
        # The statuses joined by plain commas, as the live board was read (2026-12-10); each is quoted on its own.
        # A row that is no object is left out and counted with the dropped (("", ""): it names nothing), so "how many came" is how many
        # the board sent. Only here: the other lists leave such a row out uncounted, as they always did.
        answered = self._get("companies/%s/issues?status=%s&limit=%d" % (self._company, ",".join(quote(one, safe="") for one in statuses),
                                                                        int(limit)), "reading the open tickets", list, tickets=True)
        if not answered.ok:
            return replace(answered, value=None)
        rows = [row for row in answered.value if isinstance(row, dict)]
        return Answer(value=rows, dropped=answered.dropped + (("", ""),) * (len(answered.value) - len(rows)))

    def goals(self) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/goals" % self._company, "reading the goals")

    def runs(self, limit: int) -> Answer[List[Dict[str, Any]]]:
        return self._rows("companies/%s/heartbeat-runs?limit=%d" % (self._company, int(limit)), "reading the board's runs")

    def comments(self, issue_id: str, newest: Optional[int] = None) -> Answer[List[Dict[str, Any]]]:
        page = "?limit=%d" % int(newest) if newest else ""
        return self._rows("issues/%s/comments%s" % (quote(issue_id, safe=""), page),
                          "reading the comments on a ticket")

    # --- the one ticket read and the three writes ---

    def issue(self, issue_id: str) -> Answer[Dict[str, Any]]:
        return self._get("issues/%s" % quote(issue_id, safe=""), "reading the ticket", dict, tickets=True)

    def add_comment(self, issue_id: str, body: str) -> Answer[Dict[str, Any]]:
        return self._call("POST", "issues/%s/comments" % quote(issue_id, safe=""), "posting the comment", dict, {"body": body})

    def update_issue(self, issue_id: str, *, comment: str = "", label_ids: Optional[Sequence[str]] = None,
                     assignee_agent_id: str = "", status: str = "", clear_user: bool = False) -> Answer[Dict[str, Any]]:
        what = "updating the ticket"
        if status and status not in SETTABLE_STATUSES:
            return Answer(problem=_problem(what, "%r is not a status this service sets" % status))
        if status == "in_progress" and not assignee_agent_id:
            return Answer(problem=_problem(what, "the board refuses in_progress with no assignee in the same update, so nothing was sent"))
        body: Dict[str, Any] = {"comment": comment} if comment else {}        # built one field at a time: a caller cannot reach a fifth
        if label_ids is not None:
            body["labelIds"] = list(label_ids)
        if assignee_agent_id:
            body["assigneeAgentId"] = assignee_agent_id
        if clear_user:
            body["assigneeUserId"] = None            # one assignee: the person is cleared as the agent is named (W-J22)
        if status:
            body["status"] = status
        return self._call("PATCH", "issues/%s" % quote(issue_id, safe=""), what, dict, body, whole=True)

    def create_issue(self, *, title: str, description: str, assignee_agent_id: str, project_id: str) -> Answer[Dict[str, Any]]:
        # parentId is null on purpose: top-level work, never a child of whatever the key was last working on.
        return self._call("POST", "companies/%s/issues" % self._company, "creating the ticket", dict,
                          {"title": title, "description": description, "assigneeAgentId": assignee_agent_id,
                           "projectId": project_id, "parentId": None, "status": NEW_ISSUE_STATUS})
