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

# The labels the service reads, by name, and the ids the stand-in board gives them.
LABELS = {"fdr_qa_1": "label-1", "fdr_qa_2": "label-2", "lead_review": "label-3", "fdr_question": "label-4"}
# W-J1: fdr_start is on a stand-in board only where the w_j1 layer puts it (north), so south is a board without it.
START_LABEL, START_LABEL_ID = "fdr_start", "label-5"
LAYER_LABELS = {START_LABEL: START_LABEL_ID}
ROUND_LABEL = {"1": "fdr_qa_1", "2": "fdr_qa_2", "planning": "fdr_question", "start": START_LABEL}
AGENTS = [{"id": "a-builder", "name": "FW_Developer"}, {"id": "a-ref", "name": "FW_Refactor_Developer"},
          {"id": "a-lead", "name": "FW_Paperclip_Lead"}, {"id": "a-strat", "name": "FW_Strategist"}]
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
        walk([board.rows_by_label, board.rows_by_status, board.issues, board.comments_by_issue], "the board data of %s" % name)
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


def _off_every_list(board, tid: str) -> None:
    for label_id in list(board.rows_by_label):
        board.rows_by_label[label_id] = [one for one in board.rows_by_label[label_id] if one.get("id") != tid]
    for status in list(board.rows_by_status):
        board.rows_by_status[status] = [one for one in board.rows_by_status[status] if one.get("id") != tid]


def put_ticket(board, now: float, identifier: str, round_: Optional[str] = None, fields: Optional[Mapping[str, Any]] = None,
               comment: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Adds a ticket, or changes one. `round_`: "1", "2", "planning" or "start" (it waits there, under that label), "closed" (status done, in
    the Archive's list), "none" (in no list) or None (where it is). `fields` are set on the ticket and its list row as they are (any
    field the board sends: title, status, updatedAt, blockedTransitionAt, projectId, description, ...; None removes one). `comment` is
    added to its comments: `body`, and `authorType` ("agent" or "user"), `createdAt`, `authorAgentId` when given. The ticket, as kept."""
    tid = ticket_id(identifier)
    known = board.issues.get(tid)
    if known is None and round_ is None:
        raise KeyError("%s is not on the board: say where it goes (round 1, 2, planning, closed or none) to add it" % identifier)
    ticket = dict(known) if known is not None else {
        "id": tid, "identifier": identifier, "title": "Ticket %s" % identifier, "projectId": "p1", "status": "blocked",
        "assigneeAgentId": "a-builder", "updatedAt": at(now), "labels": [], "labelIds": [],
        "description": "**What:** a made-up ticket of the try harness."}
    if round_ is not None:
        _off_every_list(board, tid)
        if round_ in ROUND_LABEL:
            label = _label(ROUND_LABEL[round_])
            ticket.update(labels=[label], labelIds=[label["id"]], status=ticket["status"] if ticket["status"] != "done" else "blocked")
            if round_ == "planning":
                ticket.update(projectId="pp", assigneeAgentId="a-strat")
        elif round_ == "closed":
            ticket.update(labels=[], labelIds=[], status="done")
            ticket.setdefault("completedAt", ticket["updatedAt"])
        elif round_ == "none":
            ticket.update(labels=[], labelIds=[])          # in no list: it carries none of the labels the lists are read by
        else:
            raise ValueError("%r is not a place for a ticket: say 1, 2, planning, closed or none" % round_)
    for key, value in (fields or {}).items():
        if value is None:
            ticket.pop(key, None)
        else:
            ticket[key] = value
    board.issues[tid] = ticket
    _off_every_list(board, tid)
    names = [one.get("name") for one in ticket.get("labels") or []]
    for name in names:
        if name in LABELS or name in LAYER_LABELS:
            board.rows_by_label.setdefault(LABELS.get(name) or LAYER_LABELS[name], []).append(dict(ticket))
    if round_ == "start" and hasattr(board, "blocked_by"):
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
    """A ticket waiting in round 1 or 2 with its "What to try"; `blocked`: the row carries the time it was blocked, as a blocked
    ticket's does (a ticket in review carries none)."""
    fields: Dict[str, Any] = {"projectId": tab, "title": title or "Waiting in round %s: %s" % (round_, identifier), "updatedAt": at(now, hours)}
    if blocked:
        fields["blockedTransitionAt"] = at(now, hours)
    else:
        fields["status"] = "in_review"
    found = put_ticket(board, now, identifier, round_, fields,
                       {"body": "## What to try\nOpen %s and try what its title says." % identifier, "authorType": "agent",
                        "authorAgentId": "a-builder", "createdAt": at(now, hours)})
    if round_ == "2":
        put_ticket(board, now, identifier, comment={"body": "## Review\nThe refactor pass found nothing to change.", "authorType": "agent",
                                                    "authorAgentId": "a-ref", "createdAt": at(now, hours - 0.5)})
    return found


def planning(board, now: float, identifier: str, blocked: bool = False, hours: float = 5.0) -> Dict[str, Any]:
    """A planning ticket: the Strategist's question, waiting for an answer."""
    fields: Dict[str, Any] = {"title": "A question from planning: %s" % identifier, "updatedAt": at(now, hours),
                              "status": "blocked" if blocked else "in_review"}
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
    """W-J1: a ticket carrying fdr_start, blocked and its builder's as the board cuts one, waiting on the tickets `blocked_by` names (by
    identifier). The stand-in board says its blockers as the live one does: the list row's `blockerAttention`, the single read's
    `blockedBy`, both from where those tickets stand when it is read."""
    found = put_ticket(board, now, identifier, "start", {"projectId": tab, "title": "Not started yet: %s" % identifier,
                                                         "updatedAt": at(now, hours), "blockedTransitionAt": at(now, hours),
                                                         "description": "**What:** a made-up ticket waiting for Start."})
    board.blocked_by[ticket_id(identifier)] = [ticket_id(one) for one in blocked_by]
    return found


def w_j1(world: "World") -> None:
    """W-J1, the Start press: fdr_start on north's board (south's has none: nothing of it is drawn there). Identifiers 60-69.
    NTH-60 waits for Start with no blocker; NTH-61 waits for Start and on NTH-62, which is open (in progress, in no list); NTH-63 waits for
    Start on the Website tab. Close the blocker: `ticket {"project":"north","identifier":"NTH-62","set":{"status":"done"}}`; give a ticket
    one: `ticket {"project":"north","identifier":"NTH-60","blocked_by":["NTH-62"]}`."""
    now, north = world.now, world.boards["north"]
    north.label_ids[START_LABEL] = START_LABEL_ID
    put_ticket(north, now, "NTH-62", "none", {"title": "The ticket NTH-61 waits on", "status": "in_progress"})
    start_ticket(north, now, "NTH-60", hours=5)
    start_ticket(north, now, "NTH-61", blocked_by=["NTH-62"], hours=4)
    start_ticket(north, now, "NTH-63", tab="p2", hours=1)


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
    with rundowns (NTH-101..125, the last five on the Website tab); an open pull request on NTH-1; the board reopens a closed ticket on a comment.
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
LAYERS: Dict[str, Callable[[World], None]] = {"w_j1": w_j1}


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
