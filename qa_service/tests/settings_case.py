"""Shared set-up for the settings page tests: a project with a presser, a user who is not one, and the fakes."""
import json
import os
import re

import helpers
from qa.answer import Answer
from qa.board import Identity
from qa.fakes.services import FakeServices
from qa.wsgi import App

ALPHA, RELEASE = "qa.alpha.example.test", "release.alpha.example.test"
COOKIE = "__Host-qa_session"
PW_ALICE, PW_BOB = "alice has a long password", "bob has a long password"
SHA = "0123456789abcdef0123456789abcdef01234567"
GOOD = "fake-new-secret-value-77"
ACTIONS = ("secret", "token", "webhook-secret/remove", "app", "app/edit", "app/remove", "board", "git-api", "harness-webhook",
           "links", "releases", "look", "user", "user/remove", "password", "presser", "presser/remove", "release-token/remove",
           "switch")


class SettingsCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW_ALICE), "bob": helpers.hash_for(PW_BOB)},
                         pressers=["alice"])
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.app = App(self.registry, self.clock, self.fake.services)
        self.client = helpers.Client(self.app)
        self.git = self.fake.githost("alpha")
        self.git.reads["app"] = Answer(value=True)
        self.site = self.fake.appsite("alpha")
        self.site.set("app", SHA, environment="dev")
        self.site.set("app", SHA, environment="production")

    # --- the files ---
    def files(self):
        with open(os.path.join(self.projects, "alpha.json")) as handle:
            reg = json.load(handle)
        with open(os.path.join(self.secrets, "alpha.json")) as handle:
            sec = json.load(handle)
        return reg, sec

    def store(self):
        return self.registry.by_host(ALPHA).store

    # --- the browser ---
    def sign_in(self, username="alice", password=PW_ALICE, host=ALPHA):
        self.client.jars.pop(host, None)
        page = self.client.get("/signin", host)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.client.post("/signin", host, {"username": username, "password": password, "csrf_token": token})

    def csrf(self, host=ALPHA):
        session = self.store().find_session(self.client.jars[host][COOKIE], host, self.clock())
        return session.csrf

    def act(self, action, form, host=ALPHA, **kw):
        return self.client.post("/settings/" + action, host, dict(form, csrf_token=self.csrf(host)), **kw)

    def calls(self):
        return (self.fake.board("alpha").calls, self.git.read_calls, self.site.calls, self.git.calls)

    def good_app(self, **changes):
        form = {"name": "site", "git_project": "acme/site", "board_project": "Site", "git_token": GOOD,
                "dev_status_url": "", "prod_status_url": ""}
        form.update(changes)
        return form
