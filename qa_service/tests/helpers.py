"""Shared test setup: temporary directories, fake registrations, a clock we move, a WSGI client.

Every value here is made up. No test opens a connection.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from http.cookies import SimpleCookie
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from qa import signin  # noqa: E402
from qa import version_memo  # noqa: E402

# W-J20: every poll the suites make that the memo answers is built again and compared (a difference is an error, a 500).
os.environ[version_memo.CHECK_ENV] = "1"

# Cheap scrypt parameters so the tests are fast; one test checks the real defaults.
FAST = {"n": 16, "r": 8, "p": 1}
# The floor for stored hashes, lowered here so the cheap fixtures above load. The service itself
# defaults to signin.MIN_SCRYPT_N; a test that checks the floor uses that.
TEST_MIN_N = 2

PASSWORD = "correct horse battery staple"
SECRET_VALUES = {
    "board_key": "fake-board-key-4f9a1c",
    "app_token": "fake-app-token-77b2d0",
    "harness_token": "fake-harness-token-0c3e8a",
    "repo_token": "fake-repo-token-91d4f6",
    "webhook_secret": "fake-webhook-secret-5a6b7c",
}


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now

    def forward(self, seconds):
        self.now += seconds


# W-J22: a ticket waiting for him in round 1 or 2 is In Review and assigned to a person (one assignee: no agent). The rows the tests make
# for those rounds have that shape unless a test says otherwise.
PERSON = "u-founder"
QA_TAGS = ("fdr_qa_1", "fdr_qa_2")


def in_review(data, extra):
    """`data` (a ticket row a test makes) in the new shape when it carries fdr_qa_1 or fdr_qa_2: In Review, the person's, no agent; each
    only where `extra` does not give it."""
    names = {one.get("name") for one in data.get("labels") or [] if isinstance(one, dict)}
    if names & set(QA_TAGS):
        for key, value in (("status", "in_review"), ("assigneeUserId", PERSON), ("assigneeAgentId", None)):
            if key not in extra:
                data[key] = value
    return data


def registration(name, **changes):
    data = {
        "project": name,
        "qa_host": "qa.%s.example.test" % name,
        "dev_origins": ["https://dev.%s.example.test" % name],
        "board": {"base_url": "https://board.example.test", "company": "acme",
                  "ticket_prefix": "ACM", "planning_project": "Planning"},
        "git_api_url": "https://git.example.test/api/v4",
        "repos": [{"name": "app", "git_project": "acme/app", "board_project": "App",
                   "dev_status_url": "https://dev.%s.example.test/qa/status" % name,
                   "prod_status_url": "https://%s.example.test/qa/status" % name}],
        "pressers": ["alice"],
        "releases": [],
    }
    data.update(changes)
    return data


def secrets_for(users=None, **changes):
    data = {
        "board_key": SECRET_VALUES["board_key"],
        "repo_tokens": {"app": SECRET_VALUES["repo_token"]},
        "app_token": SECRET_VALUES["app_token"],
        "harness_token": SECRET_VALUES["harness_token"],
        "webhook_secrets": {"release": SECRET_VALUES["webhook_secret"]},
        "users": users if users is not None else {},
    }
    data.update(changes)
    return data


def hash_for(password, salt=b"0123456789abcdef"):
    return signin.hash_password(password, salt, **FAST)


def write_json(path, data, mode=0o600):
    with open(path, "w") as handle:
        json.dump(data, handle)
    os.chmod(path, mode)


class Workspace(unittest.TestCase):
    """Three private directories (projects, secrets, data) under one temporary root."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.projects = os.path.join(self.tmp, "projects")
        self.secrets = os.path.join(self.tmp, "secrets")
        self.data = os.path.join(self.tmp, "data")
        for path in (self.projects, self.secrets, self.data):
            os.mkdir(path)
            os.chmod(path, 0o700)

    def add_project(self, name, users=None, secret_changes=None, **changes):
        write_json(os.path.join(self.projects, name + ".json"), registration(name, **changes), 0o644)
        repos = changes.get("repos")
        tokens = {repo["name"]: SECRET_VALUES["repo_token"] for repo in repos} if repos else None
        write_json(os.path.join(self.secrets, name + ".json"),
                   secrets_for(users, **dict({"repo_tokens": tokens} if tokens else {}, **(secret_changes or {}))))

    def load_registry(self):
        from qa.registry import Registry
        return Registry.load(self.projects, self.secrets, self.data, min_n=TEST_MIN_N, hash_n=FAST["n"])

    def env(self, **changes):
        env = {"QA_LISTEN": "127.0.0.1:3077", "QA_PROJECTS_DIR": self.projects,
               "QA_SECRETS_DIR": self.secrets, "QA_DATA_DIR": self.data}
        env.update(changes)
        return env


def drawn_stay(store, ticket, round_, count=None):
    """The `stay` a press form of this ticket's round carries when the page is drawn now, from the list the store keeps
    (view.stay_token). `count`: the page was drawn when that many presses of the round had stood."""
    from qa import view, waiting
    kept = store.load_list()
    snapshot = waiting.snapshot_of(kept.body if kept else None)
    listed = [one.stay_began for one in (snapshot.tickets if snapshot else ()) if one.id == ticket and one.round == round_]
    listed += [one.stay_began for one in (snapshot.planning if snapshot else ()) if one.id == ticket and round_ == "planning"]
    return view.stay_token(store.stay_count(ticket, round_) if count is None else int(count), listed[0] if listed else None)


class Response:
    def __init__(self, status, headers, body):
        self.status = int(status.split()[0])
        self.headers = headers
        self.body = body
        self.text = body.decode("utf-8")

    def header(self, name):
        found = [v for k, v in self.headers if k.lower() == name.lower()]
        return found[0] if found else None

    def all_headers(self, name):
        return [v for k, v in self.headers if k.lower() == name.lower()]


class Client:
    """Calls the WSGI app directly. Keeps cookies per host, as a browser does."""

    def __init__(self, app):
        self.app = app
        self.jars = {}

    def request(self, method, path, host, form=None, headers=None, cookies=True, origin="same", raw=None):
        body = urlencode(form).encode() if form is not None else (raw if raw is not None else b"")
        environ = {
            "REQUEST_METHOD": method, "PATH_INFO": path.split("?")[0],
            "QUERY_STRING": path.partition("?")[2], "SERVER_NAME": "internal.example.test",
            "SERVER_PORT": "3077", "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body),
            "CONTENT_LENGTH": str(len(body)), "wsgi.errors": io.StringIO(),
        }
        if host is not None:
            environ["HTTP_HOST"] = host
        if form is not None:
            environ["CONTENT_TYPE"] = "application/x-www-form-urlencoded"
        elif raw is not None:
            environ["CONTENT_TYPE"] = "application/json"
        if method == "POST" and origin == "same":
            environ["HTTP_ORIGIN"] = "https://%s" % host
        elif method == "POST" and origin:
            environ["HTTP_ORIGIN"] = origin
        jar = self.jars.setdefault(host, {})
        if cookies and jar:
            environ["HTTP_COOKIE"] = "; ".join("%s=%s" % pair for pair in jar.items())
        for key, value in (headers or {}).items():
            environ["HTTP_" + key.upper().replace("-", "_")] = value
        captured = {}

        def start_response(status, response_headers, exc_info=None):
            captured["status"], captured["headers"] = status, response_headers

        body_out = b"".join(self.app(environ, start_response))
        response = Response(captured["status"], captured["headers"], body_out)
        for raw in response.all_headers("Set-Cookie"):
            cookie = SimpleCookie()
            cookie.load(raw)
            for name, morsel in cookie.items():
                if morsel.value:
                    jar[name] = morsel.value
                else:
                    jar.pop(name, None)
        return response

    def get(self, path, host, **kw):
        return self.request("GET", path, host, **kw)

    def post(self, path, host, form, **kw):
        return self.request("POST", path, host, form=form, **kw)


def no_card_copy(text):
    """A section's markup without the copy of its card's part it carries for the board (W-J5: an inert <template>, drawn again on the
    card by view.js): what the section itself says, as the stacked list reads it."""
    import re
    return re.sub(r"<template data-qa-card-[^>]*>.*?</template>", "", text, flags=re.S)


def stack(text):
    """A page or fragment without its boards of lanes (W-J5: drawn first in each tab, shown only wide): the stacked list a narrow
    window, and the bubble's, shows, in its own order."""
    import re
    # W-J12: nor an Ask the team section (only ever the open card's panel); an Open to answer one is its one line there.
    text = re.sub(r'<article class="qa-ticket qa-ticket-team qa-team-ask".*?</article>', "", text, flags=re.S)
    text = re.sub(r'(<article class="qa-ticket qa-ticket-team qa-team-answer"[^>]*>\s*<p class="qa-team-line">.*?</p>).*?</article>', r"\1</article>",
                  text, flags=re.S)
    return re.sub(r'<div class="qa-board" data-qa-board=.*?<!-- /board -->', "", text, flags=re.S)
