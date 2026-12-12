"""The try harness's data: the two made-up projects, their registrations, and the tickets on their stand-in boards.

Everything here is made up. Every address is under `example.test`; `refuse_unless_stand_in` holds the run to that. There is no secret:
the tokens and the users' passwords are made at each start and written in the run's own directory.

A QA pass that needs data of its own writes a file outside the checkout with one function `def layer(world)` (it may `import trydata`
and use the builders) and starts the run with `--with /path/to/that.py`; its data is refused if it names an address outside
example.test. To add data for a new item, write one function `def w_xx(world)` below that puts what the item needs on the boards with the builders
(`waiting`, `planning`, `closed`, `put_ticket`, `pull_request`), add it to LAYERS, and say in the item's "What to try" that QA starts
the run with `--with w_xx`. Use identifiers no other layer uses (each layer below names its range). The standard data is always there.
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import secrets as random_words
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional
from urllib.parse import urlsplit

# Every host the run names ends with this. A registration, address or host outside it is refused at start.
STAND_IN_DOMAIN = "example.test"
BOARD_URL = "https://board.example.test"
GIT_API_URL = "https://git.example.test/api/v4"

# The tags (labels) of a board, by name, and the ids the stand-in board gives them (W-J22: the stops inside a status; paperclip-mode.md
# "Statuses and tags"). Every board has them all; the control's `board {"remove_label": name}` takes one away, `{"label": name}` puts it
# back, for the presses' refusals.
LABELS = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3", "fdr_question": "label-4", "dev_build": "label-7",
          "dev_refactor": "label-8", "fdr_blocked": "label-6", "str_question": "label-9"}
LAYER_LABELS = dict(LABELS)
ROUND_LABEL = {"1": "fdr_qa_1", "2": "fdr_qa_2", "planning": "fdr_question"}
AGENTS = [{"id": "a-builder", "name": "FW_Developer"}, {"id": "a-ref", "name": "FW_Refactor_Developer"},
          {"id": "a-lead", "name": "FW_Paperclip_Lead"}, {"id": "a-strat", "name": "FW_Strategist"}]
# W-J22: the person a ticket In Review is assigned to (the board's user id: the stand-in has no user names, nor does the service read any).
FOUNDER = "u-founder"
# The two users of every project: one may press, one may only look.
PRESSER, VIEWER = "presser", "viewer"
# The commit every app says is deployed on dev, the one live, and how many commits dev is ahead of live.
DEPLOYED = "0123456789abcdef0123456789abcdef01234567"
LIVE = "fedcba9876543210fedcba9876543210fedcba98"
AHEAD = 3

# The two projects. `tabs`: the board projects (id -> name) the view draws a tab for; `repos`: (repo, board project).
PROJECTS: Dict[str, Dict[str, Any]] = {
    "north": {"company": "co-north", "prefix": "NTH", "tabs": {"p1": "App", "p2": "Website", "pp": "Planning"},
              "repos": [("app", "App"), ("site", "Website")], "reopens_on_comment": True},
    "south": {"company": "co-south", "prefix": "STH", "tabs": {"p1": "App", "pp": "Planning"},
              "repos": [("app", "App"), ("worker", "App")], "reopens_on_comment": False},
}
# Apps with no status address: their builds post what is running (POST /api/status, with the project's app token).
POSTED_ONLY = {("south", "worker")}
# The project whose harness webhook is registered (Run it again on the harness page posts to it).
WEBHOOK = {"north": "https://hook.north.example.test/run"}


class NotAStandIn(Exception):
    """A registration names an address or host that is not a made-up one: the run does not start."""


class BadLayer(Exception):
    """A data layer asked for is not there, or is no layer: the run does not start."""


def registration(name: str) -> Dict[str, Any]:
    project = PROJECTS[name]
    found = {
        "project": name,
        "qa_host": "qa.%s.%s" % (name, STAND_IN_DOMAIN),
        "dev_origins": ["https://dev.%s.%s" % (name, STAND_IN_DOMAIN)],
        "board": {"base_url": BOARD_URL, "company": project["company"], "ticket_prefix": project["prefix"], "planning_project": "Planning"},
        "git_api_url": GIT_API_URL,
        "repos": [dict({"name": repo, "git_project": "%s/%s" % (name, repo), "board_project": board_project},
                       **({} if (name, repo) in POSTED_ONLY else status_addresses(name, repo)))
                  for repo, board_project in project["repos"]],
        "pressers": [PRESSER],
        "releases": [],
    }
    if name in WEBHOOK:
        found["harness_webhook"] = WEBHOOK[name]
    return found


def status_addresses(name: str, repo: str) -> Dict[str, str]:
    return {"dev_status_url": "https://dev.%s.%s/qa/status/%s" % (name, STAND_IN_DOMAIN, repo),
            "prod_status_url": "https://%s.%s/qa/status/%s" % (name, STAND_IN_DOMAIN, repo)}


def made_up_secrets(name: str, users: Mapping[str, str]) -> Dict[str, Any]:
    """The secrets file of a project: every token made now, at random, for this run only; `users` are the password hashes."""
    def word():
        return "try-" + random_words.token_hex(12)
    return {"board_key": word(), "repo_tokens": {repo: word() for repo, _ in PROJECTS[name]["repos"]}, "app_token": word(),
            "harness_token": word(), "webhook_secrets": {"harness": word()} if name in WEBHOOK else {},
            "qa_chatbot_api_key_anthropic": word(), "users": dict(users)}


def _host_of(address: str) -> str:
    return (urlsplit(address).hostname or "") if "//" in address else address


def _stand_in(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host == STAND_IN_DOMAIN or host.endswith("." + STAND_IN_DOMAIN)


def refuse_unless_stand_in(registrations: Iterable[Mapping[str, Any]]) -> None:
    """Raises NotAStandIn, naming the key, when any host or address a registration names is not under example.test."""
    for one in registrations:
        named = [("qa_host", one.get("qa_host", "")), ("board.base_url", one.get("board", {}).get("base_url", "")),
                 ("git_api_url", one.get("git_api_url", ""))]
        named += [("dev_origins", origin) for origin in one.get("dev_origins", [])]
        named += [("links", link.get("url", "")) for link in one.get("links", [])]
        for repo in one.get("repos", []):
            named += [("repos." + key, repo[key]) for key in ("dev_status_url", "prod_status_url") if key in repo]
        named += [("harness_webhook", one["harness_webhook"])] if "harness_webhook" in one else []
        for key, address in named:
            if not _stand_in(_host_of(address)):
                raise NotAStandIn("%s of %s is %r, which is not a made-up address under %s: the try harness runs only against stand-ins"
                                  % (key, one.get("project"), address, STAND_IN_DOMAIN))


_ADDRESS = re.compile(r"https?://([^/\s\"'<>]+)")


def refuse_data_unless_stand_in(world: "World") -> None:
    """Raises NotAStandIn when any text on a stand-in board or git host names an address outside example.test (a layer's data)."""
    def walk(value, where):
        if isinstance(value, str):
            for host in _ADDRESS.findall(value):
                if not _stand_in(host.split(":")[0]):
                    raise NotAStandIn("%s names %s, which is not a made-up address under %s: the try harness runs only on stand-in data"
                                      % (where, host, STAND_IN_DOMAIN))
        elif isinstance(value, dict):
            for key, one in value.items():
                walk(key, where)
                walk(one, where)
        elif isinstance(value, (list, tuple)):
            for one in value:
                walk(one, where)
    for name, board in world.boards.items():
        walk([board.rows_by_label, board.rows_by_status, board.issues, board.comments_by_issue, getattr(board, "goal_rows", []),
              board.run_rows], "the board data of %s" % name)
    for name, githost in world.githosts.items():
        walk([[one.diff_url, one.title, one.branch] for answer in githost.pulls.values() if answer.ok for one in answer.value],
             "the pull requests of %s" % name)


# --- the builders: each puts one ticket on a stand-in board, as the real board would answer it ---

def at(now: float, hours_ago: float = 0.0) -> str:
    """A board timestamp `hours_ago` before `now`."""
    moment = datetime.datetime.fromtimestamp(now - hours_ago * 3600, datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (moment.microsecond // 1000)


def ticket_id(identifier: str) -> str:
    return "id-" + identifier


def _label(name: str) -> Dict[str, str]:
    return {"id": LABELS.get(name) or LAYER_LABELS[name], "name": name}


def _label_ids(board) -> Dict[str, str]:
    """The labels a ticket's list rows go by, by name: LABELS, the layers' (LAYER_LABELS), and any a layer added to the board itself."""
    known = dict(LABELS)
    known.update(LAYER_LABELS)
    known.update(getattr(board, "label_ids", None) or {})
    return known


def _off_every_list(board, tid: str) -> None:
    for label_id in list(board.rows_by_label):
        board.rows_by_label[label_id] = [one for one in board.rows_by_label[label_id] if one.get("id") != tid]
    for status in list(board.rows_by_status):
        board.rows_by_status[status] = [one for one in board.rows_by_status[status] if one.get("id") != tid]


def put_ticket(board, now: float, identifier: str, round_: Optional[str] = None, fields: Optional[Mapping[str, Any]] = None,
               comment: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Adds a ticket, or changes one. `round_`: "1" or "2" (In Review, tagged fdr_qa_1 or fdr_qa_2, assigned to the founder: W-J22),
    "planning" (Blocked, tagged fdr_question, the Strategist's), "backlog" (in the Backlog, untagged, its builder's: it waits for Start),
    "closed" (status done, in the Archive's list; an open ticket closed so is stamped `completedAt` and `updatedAt` now), "none" (open with
    no tag: its tags are taken off, and a closed ticket is `todo` again) or None (where it is). `fields` are set on the ticket and its list row as they are (any
    field the board sends: title, status, updatedAt, blockedTransitionAt, projectId, description, ...; None removes one). `comment` is
    added to its comments: `body`, and `authorType` ("agent" or "user"), `createdAt`, `authorAgentId` when given. The ticket, as kept."""
    tid = ticket_id(identifier)
    known = board.issues.get(tid)
    if known is None and round_ is None:
        raise KeyError("%s is not on the board: say where it goes (round 1, 2, planning, backlog, closed or none) to add it" % identifier)
    ticket = dict(known) if known is not None else {
        "id": tid, "identifier": identifier, "title": "Ticket %s" % identifier, "projectId": "p1", "status": "blocked",
        "assigneeAgentId": "a-builder", "updatedAt": at(now), "labels": [], "labelIds": [],
        "description": "**What:** a made-up ticket of the try harness."}
    if round_ is not None:
        _off_every_list(board, tid)
        if round_ in ROUND_LABEL:
            label = _label(ROUND_LABEL[round_])
            ticket.update(labels=[label], labelIds=[label["id"]])
            if round_ == "planning":
                ticket.update(projectId="pp", assigneeAgentId="a-strat", assigneeUserId=None, status="blocked")
            else:           # W-J22: a ticket waiting for him is In Review and assigned to him: one assignee, so no agent holds it
                ticket.update(status="in_review", assigneeAgentId=None, assigneeUserId=FOUNDER)
        elif round_ == "backlog":
            ticket.update(labels=[], labelIds=[], status="backlog", assigneeUserId=None,
                          assigneeAgentId=ticket.get("assigneeAgentId") or "a-builder")
        elif round_ == "closed":
            if ticket["status"] != "done":          # closed now: the board stamps the time (W-J19: it heads the Archive and Complete)
                ticket.update(completedAt=at(now), updatedAt=at(now))
            ticket.update(labels=[], labelIds=[], status="done")
            ticket.setdefault("completedAt", ticket["updatedAt"])
        elif round_ == "none":
            ticket.update(labels=[], labelIds=[], status="todo" if ticket["status"] == "done" else ticket["status"])
        else:
            raise ValueError("%r is not a place for a ticket: say 1, 2, planning, backlog, closed or none" % round_)
    for key, value in (fields or {}).items():
        if value is None:
            ticket.pop(key, None)
        else:
            ticket[key] = value
    board.issues[tid] = ticket
    _off_every_list(board, tid)
    names, known = [one.get("name") for one in ticket.get("labels") or []], _label_ids(board)
    for name in names:
        if name in known:
            board.rows_by_label.setdefault(known[name], []).append(dict(ticket))
    if round_ == "backlog" and hasattr(board, "blocked_by"):
        board.blocked_by.setdefault(tid, [])          # its single read says it waits on nothing until a blocker is set
    if ticket.get("status") == "done" and not names:
        board.rows_by_status.setdefault("done", []).insert(0, dict(ticket))
    if comment is not None:
        if not isinstance(comment.get("body"), str):
            raise ValueError("a comment has a body, as text")
        listed = board.comments_by_issue.setdefault(tid, [])
        listed.append(dict({"id": "c-%s-%d" % (identifier, len(listed) + 1), "createdAt": at(now), "authorType": "user"}, **comment))
    return ticket


def waiting(board, now: float, identifier: str, round_: str, tab: str = "p1", blocked: bool = False, hours: float = 3.0,
            title: str = "") -> Dict[str, Any]:
    """A ticket waiting in round 1 or 2 (In Review, tagged, the founder's: W-J22) with its "What to try", written by its builder;
    `blocked`: the row also carries a `blockedTransitionAt` (the time a stay is shown from, as the board's blocked rows do)."""
    fields: Dict[str, Any] = {"projectId": tab, "title": title or "Waiting in round %s: %s" % (round_, identifier), "updatedAt": at(now, hours)}
    if blocked:
        fields["blockedTransitionAt"] = at(now, hours)
    found = put_ticket(board, now, identifier, round_, fields,
                       {"body": "## What to try\nOpen %s and try what its title says." % identifier, "authorType": "agent",
                        "authorAgentId": "a-builder", "createdAt": at(now, hours)})
    if round_ == "2":
        put_ticket(board, now, identifier, comment={"body": "## Review\nThe refactor pass found nothing to change.", "authorType": "agent",
                                                    "authorAgentId": "a-ref", "createdAt": at(now, hours - 0.5)})
    return found


def planning(board, now: float, identifier: str, blocked: bool = False, hours: float = 5.0) -> Dict[str, Any]:
    """A planning ticket: the Strategist's question, waiting for an answer."""
    fields: Dict[str, Any] = {"title": "A question from planning: %s" % identifier, "updatedAt": at(now, hours)}
    if blocked:
        fields["blockedTransitionAt"] = at(now, hours)
    return put_ticket(board, now, identifier, "planning", fields,
                      {"body": "Which of the two shall it be?", "authorType": "agent", "authorAgentId": "a-strat", "createdAt": at(now, hours)})


def closed(board, now: float, identifier: str, tab: str = "p1", days: float = 1.0, rundown: bool = True) -> Dict[str, Any]:
    """A closed ticket for the Archive, with the Lead's rundown as its newest comment when `rundown`."""
    when = at(now, days * 24)
    return put_ticket(board, now, identifier, "closed", {"projectId": tab, "title": "Closed: %s" % identifier, "completedAt": when,
                                                         "updatedAt": when},
                      {"body": "## Rundown\n**All met** on %s." % identifier, "authorType": "agent", "authorAgentId": "a-lead",
                       "createdAt": when} if rundown else None)


def pull_request(githost, project: str, repo: str, number: int, identifier: str, state: str = "open") -> None:
    """A pull request on the stand-in git host whose branch starts with the ticket's identifier (the prefix rule). `state`: open, merged
    or closed (qa.githost)."""
    from qa.githost import CLOSED, MERGED, OPEN, PullRequest
    if state not in (OPEN, MERGED, CLOSED):
        raise ValueError("a pull request is %s, %s or %s, not %r" % (OPEN, MERGED, CLOSED, state))
    listed = tuple(githost.pulls[repo].value) if repo in githost.pulls and githost.pulls[repo].ok else ()
    diff = "%s/%s/%s/-/merge_requests/%d/diffs" % (GIT_API_URL.split("/api/")[0], project, repo, number)
    githost.set_pulls(repo, *(listed + (PullRequest(repo, number, state, "%s-the-change" % identifier, "The change for %s" % identifier, diff),)))


def start_ticket(board, now: float, identifier: str, blocked_by: Iterable[str] = (), tab: str = "p1", hours: float = 2.0) -> Dict[str, Any]:
    """W-J22: a ticket in the Backlog, its builder's as the board cuts one (no run until it is Todo), waiting on the tickets `blocked_by`
    names (by identifier). The stand-in board says its blockers as the live one does: the list row's `blockerAttention`, the single
    read's `blockedBy`, both from where those tickets stand when it is read."""
    found = put_ticket(board, now, identifier, "backlog", {"projectId": tab, "title": "In the Backlog: %s" % identifier,
                                                           "updatedAt": at(now, hours),
                                                           "description": "**What:** a made-up ticket waiting for Start."})
    board.blocked_by[ticket_id(identifier)] = [ticket_id(one) for one in blocked_by]
    return found


def w_j1(world: "World") -> None:
    """The Start press (W-J1, W-J22: Backlog to Todo), on north. Identifiers 60-69. NTH-60 is in the Backlog with no blocker; NTH-61 is in
    the Backlog and blocked by NTH-62, which is open (in progress); NTH-63 is in the Backlog on the Website tab. Close the blocker:
    `ticket {"project":"north","identifier":"NTH-62","set":{"status":"done"}}`; give a ticket one:
    `ticket {"project":"north","identifier":"NTH-60","blocked_by":["NTH-62"]}`."""
    now, north = world.now, world.boards["north"]
    put_ticket(north, now, "NTH-62", "none", {"title": "The ticket NTH-61 waits on", "status": "in_progress"})
    start_ticket(north, now, "NTH-60", hours=5)
    start_ticket(north, now, "NTH-61", blocked_by=["NTH-62"], hours=4)
    start_ticket(north, now, "NTH-63", tab="p2", hours=1)


# --- W-J3: the tickets the lanes need: no label, a holder (or nobody), an open status, blocked-by links, a goal, a run ---

OPEN_STATUSES = ("todo", "in_progress", "blocked", "backlog", "in_review")
RUN_STATES = ("active", "finished", "none")
# The builders the framework names, added to the agents by the layer w_j3 (the standard data has only FW_Developer as a builder).
BUILDERS = [{"id": "a-par", "name": "FW_Parallel_Developer"}, {"id": "a-orch", "name": "FW_Orchestrator"}]
# A list row's blockerAttention with no link, as the live board sends it (its most common form; a labelled blocked ticket may carry
# the needs_attention form instead, `needs_attention`). The product decides by unresolvedBlockerCount only.
NO_ATTENTION: Dict[str, Any] = {"attentionBlockerCount": 0, "blockingTreeLive": False, "coveredBlockerCount": 0, "directBlockerIssueId": None,
                                "pendingFinalizeBlockerIssueIds": [], "reason": None, "sampleBlockerIdentifier": None,
                                "sampleStalledBlockerIdentifier": None, "stalledBlockerCount": 0, "state": "none", "terminalBlocker": None,
                                "terminalBlockerIssueId": None, "unresolvedBlockerCount": 0}
# A goal's fields, from the board's code (no live board has a goal yet).
GOAL_KEYS = ("id", "companyId", "title", "description", "level", "status", "parentId", "ownerAgentId", "createdAt", "updatedAt")
# Filler tickets (trydata.filler) take identifiers from here up.
FILLER_FROM = 7001
_UNSET = object()


def no_attention() -> Dict[str, Any]:
    """A fresh copy of NO_ATTENTION."""
    return json.loads(json.dumps(NO_ATTENTION))


def needs_attention(terminal_id: str) -> Dict[str, Any]:
    """The other no-link form the live board sends on a labelled blocked ticket: count 0, state needs_attention."""
    return dict(no_attention(), state="needs_attention", reason="attention_required", terminalBlockerIssueId=terminal_id)


def goal_row(company: str, now: float, given: Mapping[str, Any]) -> Dict[str, Any]:
    """A goal as the board's goal row: `given` holds id and title, and any other of GOAL_KEYS; the rest are made up here."""
    made = {"id": None, "companyId": company, "title": None, "description": "", "level": "team", "status": "active", "parentId": None,
            "ownerAgentId": None, "createdAt": at(now, 48), "updatedAt": at(now, 48)}
    made.update(given)
    return made


def _agent_id(board, name: Optional[str]) -> Optional[str]:
    if name is None:
        return None
    found = [one["id"] for one in board.agent_rows if one.get("name") == name]
    if not found:
        raise ValueError("%r is no agent of this board: the agents are %s, or null for nobody (FW_Parallel_Developer and "
                         "FW_Orchestrator come with --with w_j3)" % (name, ", ".join(one.get("name", "") for one in board.agent_rows)))
    return found[0]


def _run_rows_without(board, tid: str) -> None:
    board.run_rows[:] = [one for one in board.run_rows if one.get("issueId") != tid]


def _set_run(board, now: float, tid: str, state: str, hours: float) -> None:
    """`active`: one run of the ticket, running since `hours` ago; `finished`: one run that ended `hours` ago (half an hour long);
    `none`: no run of the ticket at all. Each replaces the ticket's earlier runs, in the list the heartbeat-runs read answers."""
    if state not in RUN_STATES:
        raise ValueError("run is %s, not %r" % (", ".join(RUN_STATES), state))
    _run_rows_without(board, tid)
    if state == "none":
        return
    agent = (board.issues.get(tid) or {}).get("assigneeAgentId") or "a-builder"
    begun = at(now, hours + (0.5 if state == "finished" else 0))
    board.run_rows.append({"id": "run-%s-%d" % (tid, len(board.run_rows) + 1), "agentId": agent, "issueId": tid,
                           "status": "running" if state == "active" else "succeeded", "createdAt": begun, "startedAt": begun,
                           "finishedAt": at(now, hours) if state == "finished" else None})


def lanes(board, now: float, identifier: str, assignee: Any = _UNSET, status: Any = _UNSET, blocked_by: Any = _UNSET,
          goal: Any = _UNSET, run: Any = _UNSET, run_hours: float = 0.2, children: Any = _UNSET, person: Any = _UNSET,
          tags: Any = _UNSET) -> Dict[str, Any]:
    """Changes what a ticket's card shows (W-J3, W-J22), each only when given: `assignee` an agent's name (None: no agent; a ticket has
    one assignee, so naming an agent takes the person off), `person` a person's board id (None: no person; naming one takes the agent off),
    `tags` the names of its tags ([]: none; each a tag of the board),
    `status` an open status (a ticket closes with round "closed"), `blocked_by` the identifiers it is blocked by ([]: none), `goal` a
    goal id of the board (None: no goal), `run` active, finished or none (`run_hours`: since when, or how long ago it ended), `children` the identifiers of the child
    tickets it waits on ([]: none; a child counts as a blocker in the list row and is not in `blockedBy`). Raises
    ValueError in words, and changes nothing, when one of them cannot be done. The ticket, as kept."""
    tid = ticket_id(identifier)
    if tid not in board.issues:
        raise ValueError("%s is not on the board: add it first (ticket with a round)" % identifier)
    changes: Dict[str, Any] = {}
    if assignee is not _UNSET:
        changes["assigneeAgentId"] = _agent_id(board, assignee)
        if assignee is not None:
            changes["assigneeUserId"] = None
    if person is not _UNSET:
        if person is not None and not (isinstance(person, str) and person):
            raise ValueError("person is a person's board id (e.g. %s), or null" % FOUNDER)
        changes["assigneeUserId"] = person
        if person is not None:
            changes["assigneeAgentId"] = None
    if tags is not _UNSET:
        known = _label_ids(board)
        if not isinstance(tags, list) or not all(isinstance(one, str) and one in known for one in tags):
            raise ValueError("tags is a list of the board's tags (%s)" % ", ".join(sorted(known)))
        changes["labels"] = [{"id": known[one], "name": one} for one in tags]
        changes["labelIds"] = [known[one] for one in tags]
    if status is not _UNSET:
        if status not in OPEN_STATUSES:
            raise ValueError("status is one of %s (a ticket leaves with round closed), not %r" % (", ".join(OPEN_STATUSES), status))
        changes["status"] = status
    if goal is not _UNSET:
        goals = [one.get("id") for one in getattr(board, "goal_rows", [])]
        if goal is not None and goal not in goals:
            raise ValueError("goal is one of the board's goals (%s), or null, not %r" % (", ".join(goals) or "it has none", goal))
        changes["goalId"] = goal
    def tickets(given, what):
        if not isinstance(given, list) or not all(isinstance(one, str) for one in given):
            raise ValueError("%s is a list of identifiers" % what)
        for one in given:
            if one == identifier:
                raise ValueError("%s cannot name itself in %s" % (identifier, what))
            if ticket_id(one) not in board.issues:
                raise ValueError("%s is not on the board: %s names tickets of this board" % (one, what))
        return [ticket_id(one) for one in given]
    blockers = tickets(blocked_by, "blocked_by") if blocked_by is not _UNSET else None
    kids = tickets(children, "children") if children is not _UNSET else None
    if run is not _UNSET and run not in RUN_STATES:
        raise ValueError("run is %s, not %r" % (", ".join(RUN_STATES), run))
    # Nobody and no goal are null on the board, not a missing field (put_ticket takes None as "remove the field"): set first, so the
    # ticket's rows in the label lists, which put_ticket writes again, say null as its row in the open list does.
    board.issues[tid] = dict(board.issues[tid], **{key: None for key, value in changes.items() if value is None})
    put_ticket(board, now, identifier, fields={key: value for key, value in changes.items() if value is not None})
    if blockers is not None:
        board.blocked_by[tid] = blockers
    if kids is not None:
        board.children[tid] = kids
    if run is not _UNSET:
        _set_run(board, now, tid, run, run_hours)
    return board.issues[tid]


def lane_ticket(board, now: float, identifier: str, status: str, assignee: Optional[str], hours: float, title: str,
                tab: str = "p1", goal: Optional[str] = None, description: str = "", tags: Any = _UNSET) -> Dict[str, Any]:
    """An open ticket held by `assignee` (an agent's name, or None), in `status`, last changed `hours` ago, with `tags` (none when not
    given)."""
    fields: Dict[str, Any] = {"projectId": tab, "title": title, "status": status, "updatedAt": at(now, hours),
                              "description": description or "**What:** %s, a made-up ticket of the try harness." % title}
    if status == "blocked":
        fields["blockedTransitionAt"] = at(now, hours)
    put_ticket(board, now, identifier, "none", fields)
    return lanes(board, now, identifier, assignee=assignee, goal=goal, tags=tags)


def filler(board, now: float, count: int) -> None:
    """Keeps `count` filler tickets on the board (open, no label, `todo`, nobody's: <prefix>-7001 up), so the open list comes back
    full at any limit up to what it holds; 0 takes them all away."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("filler is a number of tickets, 0 or more")
    for n in range(count, max(count, board.filler_count)):
        tid = ticket_id("%s-%d" % (board.prefix, FILLER_FROM + n))
        board.issues.pop(tid, None)
    for n in range(board.filler_count, count):
        identifier = "%s-%d" % (board.prefix, FILLER_FROM + n)
        lane_ticket(board, now, identifier, "todo", None, 1.0, "Filler %d of the open list" % (n + 1))
    board.filler_count = count


def w_j3(world: "World") -> None:
    """The tickets of the lanes (W-J3; the new shape of W-J22), on both projects. Identifiers 401-449 and 7001 up (filler) are this layer's.
    The agents gain FW_Parallel_Developer and FW_Orchestrator; the board gains two goals. P is the prefix:
    P-401 Todo, a builder's, no run, goal 1, its description `Cut from P-440`; P-402 In Progress `dev_build`, a builder's, running now,
    goal 1; P-403 In Progress `dev_build` 8 hours, FW_Orchestrator's, its last run ended 8 hours ago (slow: Ask the team), goal 1; P-404
    In Progress, nobody's, no tag (says so); P-405 Backlog, FW_Strategist's, a description longer than the list's cut; P-406 In Progress
    `dev_refactor`, FW_Refactor_Developer's, a run ended an hour ago, goal 2, its description naming the other project's P-401 and P-9999;
    P-407 In Progress `lead_review`, FW_Paperclip_Lead's; P-408 Blocked with no tag and no link (says so); P-409 Blocked by P-401 (open),
    goal 2; P-410 Blocked by P-411, which is closed, with a goal the board no longer lists (W-J6: no phase); P-415 Blocked `fdr_blocked`
    and blocked by P-402 (open), goal 1 (Open to answer); P-416 Blocked, waiting on its child P-417 (Todo); P-420 Blocked `fdr_question`
    outside Planning, a builder's, with no comment (Open to answer); P-421 Blocked `str_question`, the Strategist's (drawn, not counted);
    P-422 In Review `fdr_qa_1` held by an agent, no person (no button, says why); P-423 In Review, the founder's, no tag (no button, says
    why); P-2 (the standard round-1 ticket) carries the needs_attention no-link form and goal 2; on north only, NTH-418 is in the Backlog and
    waits on its open child NTH-419 (counted 1, blockedBy []: Start sets it Todo); P-440 a closed planning ticket whose closing comment
    names P-401, P-409, P-402, the other board's 401 and P-9999."""
    now = world.now
    for name, board in world.boards.items():
        p, other = PROJECTS[name]["prefix"], [PROJECTS[one]["prefix"] for one in PROJECTS if one != name][0]
        known = {one.get("name") for one in board.agent_rows}
        board.agent_rows += [dict(one) for one in BUILDERS if one["name"] not in known]
        board.goal_rows = [goal_row(PROJECTS[name]["company"], now, {"id": "goal-%s-%d" % (name, n), "title": title})
                           for n, title in ((1, "exec-try-first"), (2, "exec-try-second"))]
        first, second = board.goal_rows[0]["id"], board.goal_rows[1]["id"]
        lane_ticket(board, now, "%s-401" % p, "todo", "FW_Parallel_Developer", 2, "Not picked up yet", goal=first,
                    description="**What:** a made-up ticket, cut from planning.\n\nCut from %s-440" % p)
        lane_ticket(board, now, "%s-402" % p, "in_progress", "FW_Parallel_Developer", 1, "Being built now", goal=first, tags=["dev_build"])
        _set_run(board, now, ticket_id("%s-402" % p), "active", 0.5)
        lane_ticket(board, now, "%s-403" % p, "in_progress", "FW_Orchestrator", 8, "In progress eight hours, no run", goal=first,
                    tags=["dev_build"])
        _set_run(board, now, ticket_id("%s-403" % p), "finished", 8)
        lane_ticket(board, now, "%s-404" % p, "in_progress", None, 3, "Held by nobody, no tag")
        lane_ticket(board, now, "%s-405" % p, "backlog", "FW_Strategist", 30, "In the backlog, a long description",
                    description="**What:** a long made-up description. " + "The list row cuts it. " * 80)
        lane_ticket(board, now, "%s-406" % p, "in_progress", "FW_Refactor_Developer", 1.5, "With the refactor pass", goal=second,
                    tags=["dev_refactor"], description="**What:** under review. Not to be confused with %s-401 of the other board, or "
                                                       "%s-9999, which is no ticket." % (other, p))
        _set_run(board, now, ticket_id("%s-406" % p), "finished", 1)
        lane_ticket(board, now, "%s-407" % p, "in_progress", "FW_Paperclip_Lead", 2, "Accepted, with the Lead", tags=["lead_review"])
        lane_ticket(board, now, "%s-408" % p, "blocked", "FW_Parallel_Developer", 5, "Blocked with no tag and no link")
        lane_ticket(board, now, "%s-409" % p, "blocked", "FW_Orchestrator", 4, "Waiting on an open ticket", goal=second)
        put_ticket(board, now, "%s-411" % p, "closed", {"title": "A blocker, closed", "completedAt": at(now, 2), "updatedAt": at(now, 2),
                                                        "assigneeAgentId": "a-par"})
        # W-J6: a goal the board gave P-410 and then took off its list (deleted): the ticket still names it, the goals do not.
        gone = goal_row(PROJECTS[name]["company"], now, {"id": "goal-%s-gone" % name, "title": "exec-try-gone"})
        board.goal_rows.append(gone)
        lane_ticket(board, now, "%s-410" % p, "blocked", "FW_Parallel_Developer", 6, "Blocked by a closed ticket", goal=gone["id"])
        board.goal_rows.remove(gone)
        lanes(board, now, "%s-409" % p, blocked_by=["%s-401" % p])
        lanes(board, now, "%s-410" % p, blocked_by=["%s-411" % p])
        lane_ticket(board, now, "%s-415" % p, "blocked", "FW_Parallel_Developer", 7, "Blocked on the founder, and on an open ticket",
                    tags=["fdr_blocked"])
        put_ticket(board, now, "%s-415" % p, comment={"body": "Which of the two should this use?", "authorType": "agent",
                                                      "authorAgentId": "a-par", "createdAt": at(now, 7)})
        lanes(board, now, "%s-415" % p, blocked_by=["%s-402" % p], goal=first)
        lanes(board, now, "%s-2" % p, goal=second)              # W-J6: a ticket waiting for him in a round, with a phase
        # W-J12: fdr_question outside Planning (Open to answer), held by a builder, with no agent's comment yet.
        lane_ticket(board, now, "%s-420" % p, "blocked", "FW_Parallel_Developer", 3, "A question for the founder, no comment yet",
                    tags=["fdr_question"])
        lane_ticket(board, now, "%s-421" % p, "blocked", "FW_Strategist", 2, "A question for the Strategist", tags=["str_question"])
        lane_ticket(board, now, "%s-422" % p, "in_review", "FW_Developer", 2, "In review, an agent's, no person", tags=["fdr_qa_1"])
        lane_ticket(board, now, "%s-423" % p, "in_review", None, 2, "In review, the founder's, no tag")
        lanes(board, now, "%s-423" % p, person=FOUNDER)
        lane_ticket(board, now, "%s-417" % p, "todo", "FW_Parallel_Developer", 2, "A child ticket, open")
        lane_ticket(board, now, "%s-416" % p, "blocked", "FW_Orchestrator", 3, "Waiting on its child ticket")
        lanes(board, now, "%s-416" % p, children=["%s-417" % p])
        board.attention_set[ticket_id("%s-2" % p)] = needs_attention(ticket_id("%s-2" % p))
        if name == "north":
            # A Backlog ticket waiting on an open child: its row counts 1 (active_child), its single read's blockedBy is [], so Start
            # sets it Todo.
            lane_ticket(board, now, "NTH-419", "todo", "FW_Parallel_Developer", 1, "The open child of NTH-418")
            start_ticket(board, now, "NTH-418", hours=2)
            lanes(board, now, "NTH-418", children=["NTH-419"])
        put_ticket(board, now, "%s-440" % p, "closed",
                   {"title": "Planning: the try phase", "projectId": "pp", "assigneeAgentId": "a-strat", "completedAt": at(now, 3),
                    "updatedAt": at(now, 3)},
                   {"body": "## Cut\nCut as %s-401 and %s-409; added to %s-402. Not ours: %s-401 is the other board's, and %s-9999 was "
                            "never made." % (p, p, p, other, p), "authorType": "agent", "authorAgentId": "a-strat", "createdAt": at(now, 3)})


# --- the layers: the standard data, and what later items add ---

def apps_answering(world: "World", name: str) -> None:
    """Every app of the project answers its dev and live status, and the git host its pull requests (none) and how far dev is ahead,
    so the status page and the view say nothing failed that a layer did not make fail."""
    from qa.answer import Answer
    from qa.appsite import PRODUCTION
    from qa.githost import Ahead
    for repo, _ in PROJECTS[name]["repos"]:
        if (name, repo) in POSTED_ONLY:
            continue
        world.appsites[name].set(repo, DEPLOYED)
        world.appsites[name].set(repo, LIVE, environment=PRODUCTION)
        world.githosts[name].ahead[repo] = Answer(value=Ahead(AHEAD, False))
        if repo not in world.githosts[name].pulls:
            world.githosts[name].set_pulls(repo)


class World:
    """What a layer fills: each project's stand-in board, git host and app sites, the time, and the presses to make once the service
    is up (`seeds`: project -> [(what, identifier, kind)], made through the service's own press route)."""

    def __init__(self, boards: Mapping[str, Any], githosts: Mapping[str, Any], appsites: Mapping[str, Any], now: float):
        self.boards, self.githosts, self.appsites, self.now = boards, githosts, appsites, now
        self.seeds: Dict[str, List[tuple]] = {name: [] for name in boards}


def standard(world: World) -> None:
    """Both projects. Identifiers 1-49 and 101-125 are this layer's.
    north: round 1 (NTH-1 in review, NTH-2 blocked, NTH-5 on the Website tab), round 2 (NTH-3 in review, NTH-4 blocked), planning
    (NTH-20 in review, NTH-21 blocked); NTH-6 pressed (QA complete) and NTH-7 held (Accept, the board's answer lost); 25 closed tickets
    with rundowns (NTH-101..125, the last five on the Website tab); an open pull request on NTH-1; the board reopens a closed ticket on a comment when it has an assignee (each has: `ticket` with `"assignee": null` makes one nobody holds).
    south: round 1 (STH-1, STH-2 blocked), round 2 (STH-3), planning (STH-20); STH-6 pressed and STH-7 held as on north; 12 closed
    tickets (STH-101..112); its board does not reopen; its app `worker` has no status address (its status is only posted).
    north has a harness webhook (https://hook.north.example.test/run).
    Both: every app answers its dev and live status (dev 3 commits ahead), and no other pull request."""
    now = world.now
    north, south = world.boards["north"], world.boards["south"]
    waiting(north, now, "NTH-1", "1")
    waiting(north, now, "NTH-2", "1", blocked=True, hours=26)
    waiting(north, now, "NTH-5", "1", tab="p2", hours=1)
    waiting(north, now, "NTH-3", "2", hours=4)
    waiting(north, now, "NTH-4", "2", blocked=True, hours=50)
    planning(north, now, "NTH-20")
    planning(north, now, "NTH-21", blocked=True, hours=30)
    waiting(north, now, "NTH-6", "1", hours=2)
    waiting(north, now, "NTH-7", "2", hours=2)
    world.seeds["north"] += [("pressed", "NTH-6", "complete"), ("held", "NTH-7", "accept")]
    for n in range(101, 126):
        closed(north, now, "NTH-%d" % n, tab="p2" if n > 120 else "p1", days=(126 - n) * 0.5)
    pull_request(world.githosts["north"], "north", "app", 7, "NTH-1")
    waiting(south, now, "STH-1", "1")
    waiting(south, now, "STH-2", "1", blocked=True, hours=8)
    waiting(south, now, "STH-3", "2")
    planning(south, now, "STH-20")
    waiting(south, now, "STH-6", "1", hours=2)
    waiting(south, now, "STH-7", "2", hours=2)
    world.seeds["south"] += [("pressed", "STH-6", "complete"), ("held", "STH-7", "accept")]
    for n in range(101, 113):
        closed(south, now, "STH-%d" % n, days=(113 - n) * 0.5)
    for name in world.boards:
        apps_answering(world, name)


# A later item adds its layer here: "w_xx": w_xx. QA asks for it with `--with w_xx`.
def w_j7(world: "World") -> None:
    """W-J7: ticket identifiers in the board's text, with `w_j3` (its P-401, P-440). P is the prefix, O the other board's. On each board:
    P-1's newest `## What to try` names an open ticket with a section (P-2: its card), an open one of the team's with none (P-401: the
    board), a closed one the Archive keeps (P-440), one not kept (P-9999: the board), the other board's O-401 and the look-alikes XP-401, P-401a and P-0401 (text), P-401 in code and in a link's words, and
    hostile text around P-401 (a script tag, a javascript: link, an attribute, an identifier of 5,000 characters); P-1's description
    ends `Cut from P-440.` (its section and card link back); and two tickets waiting in round 1 whose identifiers differ only in
    punctuation, P-1.2 and P-1-2: both are refused where the list is read and counted as unreadable."""
    now = world.now
    for name, board in world.boards.items():
        p, other = PROJECTS[name]["prefix"], [PROJECTS[one]["prefix"] for one in PROJECTS if one != name][0]
        body = ("## What to try\nOpen %(p)s-2 (open, with a section: its card), %(p)s-401 (open, the team's, no section: the board), "
                "%(p)s-440 (closed and kept: the Archive) and %(p)s-9999 (not kept: the board). Left as text: the other board's %(o)s-401, X%(p)s-401, %(p)s-401a and %(p)s-0401. In code `%(p)s-401`; in a link "
                "[%(p)s-401](https://docs.example.test/%(p)s-401).\n\nHostile: <script>%(p)s-401</script> [%(p)s-401](javascript:alert(1)) "
                "%(p)s-401\"onmouseover=alert(1) %(p)s-" % {"p": p, "o": other}) + "4" * 5000
        put_ticket(board, now, "%s-1" % p, fields={"description": "**What:** a made-up ticket of the try harness, cut from planning.\n\n"
                                                                  "Cut from %s-440." % p},
                   comment={"body": body, "authorType": "agent", "authorAgentId": "a-builder", "createdAt": at(now, 0.5)})
        for identifier in ("%s-1.2" % p, "%s-1-2" % p):
            put_ticket(board, now, identifier, "1", {"title": "Its identifier is not a ticket name", "status": "in_review"})


LAYERS: Dict[str, Callable[[World], None]] = {"w_j1": w_j1, "w_j3": w_j3, "w_j7": w_j7}


def layer_from_file(path: str) -> Callable[[World], None]:
    """The `layer(world)` function of a Python file a QA pass wrote (outside the checkout): `--with /path/to/mine.py`."""
    spec = importlib.util.spec_from_file_location("try_layer_%d" % abs(hash(path)), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "layer", None)):
        raise BadLayer("%s has no function layer(world)" % path)
    return module.layer


def is_layer_file(name: str) -> bool:
    return name.endswith(".py") or os.sep in name


def fill(world: World, extra: Iterable[str] = ()) -> None:
    standard(world)
    for name in extra:
        if is_layer_file(name):
            layer_from_file(name)(world)
        elif name in LAYERS:
            LAYERS[name](world)
        else:
            raise BadLayer("no data layer %r: the layers are %s, or a file of your own" % (name, ", ".join(sorted(LAYERS)) or "none yet"))
    refuse_data_unless_stand_in(world)


def to_json(value: Any) -> str:
    return json.dumps(value, indent=1, sort_keys=True)
