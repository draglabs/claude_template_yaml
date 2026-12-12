"""Two projects in one process: the set-up the second-project tests share.

`alpha` has one app and one release tab. `beta` has two apps (one asked at dev and production status addresses, one with
none) and three release tabs, two of them on one repo with different tag forms. They differ in every address, company,
ticket prefix, board, git host and secret. One username, `sam`, is a user of both, with a different password on each.
Every secret is a marker string, so a search can tell whose it was. Every value is made up; nothing opens a connection.
"""
import io
import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Dict, List

import helpers
from qa.answer import Answer
from qa.fakes.board import FakeBoard
from qa.fakes.services import FakeServices
from qa.githost import Tag
from qa.wsgi import App

COOKIE = "__Host-qa_session"
DEV_TIME = "2026-12-02T21:14:00Z"


@dataclass
class Spec:
    name: str                  # the project's name
    key: str                   # a short word that starts its ids
    prefix: str                # its ticket prefix
    company: str
    apps: List[dict]           # each: name, board_project, dev_status, prod_status (bool: has an address), dev, old, version
    releases: List[dict]
    users: Dict[str, str]      # username -> password
    pressers: List[str]
    secrets: dict = field(default_factory=dict)

    @property
    def qa(self):
        return "qa.%s.example.test" % self.name

    @property
    def retired(self):
        """The release name an earlier registration held. It is registered to no one now."""
        return "release.%s.example.test" % self.name

    @property
    def release(self):
        return self.qa      # the Release Manager is the path /release of the project's one host

    @property
    def origin(self):
        return "https://dev.%s.example.test" % self.name

    @property
    def board_url(self):
        return "https://board.%s.example.test" % self.name

    @property
    def git_url(self):
        return "https://git.%s.example.test/api/v4" % self.name

    @property
    def hook_url(self):
        return "https://hook.%s.example.test/run" % self.name

    def ticket(self, n):
        return "%s-%d" % (self.prefix, n)

    def tid(self, n):
        return "%s-t%d" % (self.key, n)

    @property
    def planning(self):
        return "Planning of %s" % self.name

    def registration(self):
        repos = []
        for app in self.apps:
            repo = {"name": app["name"], "git_project": "%s-group/%s" % (self.name, app["name"]), "board_project": app["board_project"]}
            if app["dev_status"]:
                repo["dev_status_url"] = "https://dev.%s.example.test/%s/qa/status" % (self.name, app["name"])
            if app["prod_status"]:
                repo["prod_status_url"] = "https://%s.example.test/%s/qa/status" % (self.name, app["name"])
            repos.append(repo)
        return {"project": self.name, "qa_host": self.qa, "dev_origins": [self.origin],
                "board": {"base_url": self.board_url, "company": self.company, "ticket_prefix": self.prefix, "planning_project": self.planning},
                "git_api_url": self.git_url, "repos": repos, "pressers": list(self.pressers), "releases": [dict(one) for one in self.releases],
                "harness_webhook": self.hook_url}

    def secrets_file(self):
        return dict(self.secrets, users={name: helpers.hash_for(pw) for name, pw in self.users.items()})

    def all_markers(self):
        out = []

        def walk(value):
            if isinstance(value, dict):
                for one in value.values():
                    walk(one)
            elif isinstance(value, str):
                out.append(value)
        walk({k: v for k, v in self.secrets.items() if k != "users"})
        return out


def make_secrets(name, apps):
    word = "MK-" + name
    return {"board_key": word + "-board-key-7f3a1c",
            "repo_tokens": {app["name"]: "%s-git-read-%s-91c4d2" % (word, app["name"]) for app in apps},
            "app_token": word + "-app-token-b20e55",
            "harness_token": word + "-harness-token-3d8a09",
            "webhook_secrets": {"harness": word + "-hook-harness-secret-6e41f7", "release": word + "-hook-release-secret-a9c3e8"},
            "release_tokens": {app["name"]: "%s-release-%s-c5e712" % (word, app["name"]) for app in apps},
            "qa_chatbot_api_key_anthropic": word + "-chat-key-anthropic-4b19e0"}


def app_of(name, board_project, dev, old, dev_status=True, prod_status=True, version=None):
    return {"name": name, "board_project": board_project, "dev_status": dev_status, "prod_status": prod_status, "dev": dev, "old": old,
            "version": version}


def tab(name, repo, form):
    return {"name": name, "repo": repo, "tag_form": form, "recipe": "tag", "unsettled": []}


ALPHA_APPS = [app_of("web", "Web", "a1" * 20, "a0" * 20, version="v0.1.0")]
BETA_APPS = [app_of("api", "Api", "b1" * 20, "b0" * 20, version="v0.1.0"),
             app_of("docs", "Docs", "b2" * 20, "b3" * 20, dev_status=False, prod_status=False, version="docs-0.5.0")]

ALPHA = Spec("alpha", "alp", "ALP", "co-alpha-1", ALPHA_APPS, [tab("Web", "web", "v{version}")],
             {"sam": "alpha sam long password", "lena": "alpha lena long password"}, ["sam"], make_secrets("alpha", ALPHA_APPS))
BETA = Spec("beta", "bet", "BET", "co-beta-2", BETA_APPS,
            [tab("Api", "api", "v{version}"), tab("Api SDK", "api", "sdk-v{version}"), tab("Docs", "docs", "docs-{version}")],
            {"sam": "beta sam long password", "omar": "beta omar long password"}, ["sam"], make_secrets("beta", BETA_APPS))
SPECS = {"alpha": ALPHA, "beta": BETA}


def other_of(spec):
    return BETA if spec is ALPHA else ALPHA


def label_ids(spec):
    return {"fdr_qa_1": spec.key + "-l1", "fdr_qa_2": spec.key + "-l2", "lead_review": spec.key + "-l3", "fdr_question": spec.key + "-l4",
            "dev_build": spec.key + "-l10", "dev_refactor": spec.key + "-l11"}


def ticket_row(spec, n, label, project_id, **extra):
    name = {"1": "fdr_qa_1", "2": "fdr_qa_2", "4": "fdr_question"}[label]
    labels = [{"id": label_ids(spec)[name], "name": name}]
    data = {"id": spec.tid(n), "identifier": spec.ticket(n), "title": "%s ticket %d" % (spec.key, n), "labels": labels,
            "labelIds": [one["id"] for one in labels], "updatedAt": "2026-12-01T10:00:00Z", "projectId": project_id,
            "assigneeAgentId": spec.key + "-builder", "status": "blocked"}
    helpers.in_review(data, extra)
    data.update(extra)
    return data


def text_comment(body, at="2026-12-01T09:00:00Z", author=None):
    data = {"body": body, "createdAt": at}
    if author:
        data["authorType"] = author
    return data


class Corpus:
    """Every page a client was served, by the host that served it."""

    def __init__(self):
        self.pages = []            # (host, method, path, status, text)


class TwinClient(helpers.Client):
    def __init__(self, app, corpus):
        super().__init__(app)
        self.corpus = corpus

    def request(self, method, path, host, **kw):
        response = super().request(method, path, host, **kw)
        self.corpus.pages.append((host, method, path, response.status, response.text + repr(response.headers)))
        return response


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class TwinCase(helpers.Workspace):
    """One App built from two registration files and two secrets files; a fake board, git host, app site and webhook for each."""

    def setUp(self):
        super().setUp()
        self.specs = dict(SPECS)
        for spec in self.specs.values():
            helpers.write_json(os.path.join(self.projects, spec.name + ".json"), spec.registration(), 0o644)
            helpers.write_json(os.path.join(self.secrets, spec.name + ".json"), spec.secrets_file())
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        for spec in self.specs.values():
            self.fake.boards[spec.name] = FakeBoard(spec.company, spec.prefix)
        self.app = App(self.registry, self.clock, self.fake.services)
        self.corpus = Corpus()
        self.client = TwinClient(self.app, self.corpus)
        self.log = ListHandler()
        logger = logging.getLogger("qa")
        self._level = logger.level
        logger.addHandler(self.log)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(self._unlog)
        for spec in self.specs.values():
            self.seed(spec)
        # the secrets each project should be using now: a test that changes one on the settings page changes it here too
        self.expect = {spec.name: json.loads(json.dumps(spec.secrets)) for spec in self.specs.values()}

    def _unlog(self):
        logger = logging.getLogger("qa")
        logger.removeHandler(self.log)
        logger.setLevel(self._level)

    # --- what each project's outside world holds ---
    def seed(self, spec):
        board, git, site = self.fake.board(spec.name), self.fake.githost(spec.name), self.fake.appsite(spec.name)
        board.label_ids = label_ids(spec)
        board.project_names = {"%s-p-%s" % (spec.key, app["name"]): app["board_project"] for app in spec.apps}
        board.project_names["%s-plan" % spec.key] = spec.planning
        board.agent_rows = [{"id": spec.key + "-ref", "name": "FW_Refactor_Developer"}, {"id": spec.key + "-lead", "name": "FW_Paperclip_Lead"},
                            {"id": spec.key + "-strat", "name": "FW_Strategist"}]
        first = "%s-p-%s" % (spec.key, spec.apps[0]["name"])
        rows1 = [ticket_row(spec, 1, "1", first)]
        rows2 = [ticket_row(spec, 2, "2", first)]
        if len(spec.apps) > 1:
            rows1.append(ticket_row(spec, 3, "1", "%s-p-%s" % (spec.key, spec.apps[1]["name"])))
        plan = ticket_row(spec, 20, "4", spec.key + "-plan", assigneeAgentId=spec.key + "-strat")
        board.rows_by_label = {spec.key + "-l1": rows1, spec.key + "-l2": rows2, spec.key + "-l4": [plan]}
        board.issues = {one["id"]: dict(one) for one in rows1 + rows2 + [plan]}
        board.comments_by_issue = {one["id"]: [text_comment("## What to try\ntry %s" % one["identifier"])] for one in rows1 + rows2}
        board.comments_by_issue[plan["id"]] = [text_comment("the last thing the Strategist of %s said" % spec.name, "2026-12-01T10:00:00Z", "agent")]
        for app in spec.apps:
            name = app["name"]
            git.reads[name] = Answer(value=True)
            git.heads[name] = Answer(value=app["dev"])
            git.on_main[(name, app["dev"])] = Answer(value=True)
            git.tag_table.setdefault(name, {})
            if app["dev_status"]:
                site.set(name, app["dev"], environment="dev")
            if app["prod_status"]:
                site.set(name, app["old"], environment="production", version=app["version"])
        for repo, forms in self.old_tags(spec).items():
            for tag, commit in forms:
                git.tag_table[repo][tag] = Tag(tag, commit, True)

    def old_tags(self, spec):
        if spec is ALPHA:
            return {"web": [("v0.1.0", ALPHA_APPS[0]["old"])]}
        return {"api": [("v0.1.0", BETA_APPS[0]["old"]), ("sdk-v0.2.0", BETA_APPS[0]["old"])], "docs": [("docs-0.5.0", BETA_APPS[1]["old"])]}

    # --- the browser ---
    def sign_in(self, spec, username="sam", host=None, password=None):
        host = host or spec.qa
        self.client.jars.pop(host, None)
        page = self.client.get("/signin", host)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.client.post("/signin", host, {"username": username, "password": password or spec.users[username], "csrf_token": token})

    def csrf(self, host, path="/"):
        found = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get(path, host).text)
        assert found, "no form token on %s%s" % (host, path)
        return found.group(1)

    def post(self, spec, path, host=None, inplace=False, **fields):
        host = host or spec.qa
        fields["csrf_token"] = fields.get("csrf_token") or self.csrf(host)
        return self.client.post(path, host, fields, headers={"X-Qa-Block": "1"} if inplace else None)

    def api(self, spec, path, body, token=None, host=None):
        token = token if token is not None else spec.secrets["harness_token"]
        return self.client.request("POST", path, host or spec.qa, headers={"Authorization": "Bearer " + token}, origin=None,
                                   raw=body if isinstance(body, bytes) else json.dumps(body).encode())

    def store(self, spec):
        return self.registry.current(spec.name).store

    def drain(self):
        """Runs what pages scheduled to run behind them. What waits for a later time (a release's follow) waits for a test to say."""
        self.fake.run_behind()

    # --- what one project holds, as a thing to compare ---
    def dump(self, spec):
        """Every row of every table of the project's SQLite file, as text. Taken before and after an act on the other project, and
        before anything of this project is opened: a page of it would write a session or a kept read."""
        path = os.path.join(self.data, spec.name + ".sqlite3")
        conn = sqlite3.connect(path)
        try:
            tables = [row[0] for row in conn.execute("select name from sqlite_master where type = 'table' order by name")]
            return {table: repr(conn.execute('select * from "%s" order by rowid' % table).fetchall()) for table in tables}
        finally:
            conn.close()

    def files(self, spec):
        out = []
        for folder in (self.projects, self.secrets):
            with open(os.path.join(folder, spec.name + ".json"), "rb") as handle:
                out.append(handle.read())
        return out

    def calls(self, spec):
        board, git, site, hook = (self.fake.board(spec.name), self.fake.githost(spec.name), self.fake.appsite(spec.name), self.fake.webhook(spec.name))
        model = self.fake.model(spec.name)
        return repr((board.calls, board.writes, git.calls, git.read_calls, git.release_calls, git.pull_calls, git.created, site.calls, hook.asks,
                     model.requests, model.key_tries))

    def snapshot(self, spec):
        return {"store": self.dump(spec), "files": self.files(spec), "calls": self.calls(spec), "project": id(self.registry.current(spec.name))}

    @contextmanager
    def nothing_changes(self):
        """Neither project changes: an attack that is refused has no effect on either."""
        self.drain()
        before = {spec.name: self.snapshot(spec) for spec in self.specs.values()}
        yield
        self.drain()
        for spec in self.specs.values():
            after = self.snapshot(spec)
            for key in after:
                if key == "store":
                    # a refused request may write a failure count or a session; the work tables stay as they were
                    for table in after[key]:
                        if table not in ("sessions", "failures", "results"):
                            self.assertEqual(after[key][table], before[spec.name][key][table], "%s: %s changed" % (spec.name, table))
                else:
                    self.assertEqual(after[key], before[spec.name][key], "%s: %s changed" % (spec.name, key))

    @contextmanager
    def only(self, spec, wiring=True):
        """What the body does to `spec` leaves the other project exactly as it was: its SQLite rows, its two files, its fakes' calls and
        the project object the registry holds. Everything the body scheduled is run before the second look. Every interface the
        service built meanwhile was built for `spec`, with its address, company and credential."""
        self.drain()
        other = other_of(spec)
        before, built = self.snapshot(other), len(self.fake.built)
        yield
        self.drain()
        after = self.snapshot(other)
        for key in before:
            self.assertEqual(after[key], before[key], "%s changed in %s while only %s was acted on" % (key, other.name, spec.name))
        for kind, project in self.fake.built[built:]:
            self.assertEqual(project.registration.project, spec.name, kind)
            if wiring:
                self.check_wiring(kind, project, spec)

    def check_wiring(self, kind, project, spec):
        registration, secrets, expect = project.registration, project.secrets, self.expect[spec.name]
        if kind == "board":
            self.assertEqual((registration.board.base_url, registration.board.company, secrets.board_key),
                             (spec.board_url, spec.company, expect["board_key"]))
        elif kind == "appsite":
            self.assertEqual((secrets.app_token, [r.dev_status_url for r in registration.repos if r.dev_status_url]),
                             (expect["app_token"], [r["dev_status_url"] for r in spec.registration()["repos"] if "dev_status_url" in r]))
        elif kind == "githost":
            self.assertEqual((registration.git_api_url, secrets.repo_tokens), (spec.git_url, expect["repo_tokens"]))
        elif kind == "model":
            self.assertEqual(secrets.chat_key, expect["qa_chatbot_api_key_anthropic"])
        elif kind == "webhook":
            self.assertEqual((registration.harness_webhook, secrets.webhook_secrets["harness"]),
                             (spec.hook_url, expect["webhook_secrets"]["harness"]))

    # --- the marker search ---
    def corpus_of(self, spec, extra_markers=()):
        """Everything that could carry a marker of `spec`'s secrets, kept apart by whose it is."""
        pages = "\n".join(text for host, _, _, _, text in self.corpus.pages if host in (spec.qa, spec.release))
        calls = self.calls(spec)
        # the one place a project's own release token belongs: the call that makes its tag
        created = repr(self.fake.githost(spec.name).created)
        return {"pages": pages, "store": repr(self.dump(spec)), "calls": calls.replace(created, ""), "created": created}

    def assert_no_marker_leaks(self, extra=None):
        extra = extra or {}
        logs = "\n".join(self.log.lines)
        for spec in self.specs.values():
            other = other_of(spec)
            markers = spec.all_markers() + list(extra.get(spec.name, ()))
            for marker in markers:
                for place, text in self.corpus_of(other).items():
                    self.assertNotIn(marker, text, "%s's secret is in %s's %s" % (spec.name, other.name, place))
                for place, text in self.corpus_of(spec).items():
                    if place != "created":
                        self.assertNotIn(marker, text, "%s's secret is in its own %s" % (spec.name, place))
                self.assertNotIn(marker, logs, "%s's secret is in a log line" % spec.name)
