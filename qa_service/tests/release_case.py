"""Shared set-up for the Release Manager tests: a project with one release, a presser, a user who is not one, and the fakes."""
import re

import helpers
from qa.answer import Answer
from qa.fakes.services import FakeServices
from qa.githost import Tag
from qa.wsgi import App

QA = "qa.alpha.example.test"
RELEASE = QA      # the Release Manager has no host of its own: it is a path (PAGE) of the QA host
PAGE = "/release"
OLD_RELEASE_HOST = "release.alpha.example.test"      # what a registration of an earlier version named; it is not registered now
DEV, HEAD, OLD = "d" * 40, "d" * 40, "a" * 40
PW_ALICE, PW_BOB = "alice has a long password", "bob has a long password"
RELEASE_TOKEN = "fake-release-token-zzz999"
READ_TOKEN = helpers.SECRET_VALUES["repo_token"]
TAB = {"name": "App", "repo": "app", "tag_form": "v{version}", "recipe": "tag", "unsettled": []}


class ReleaseCase(helpers.Workspace):
    releases = [TAB]
    tokens = {"app": RELEASE_TOKEN}
    repos = None            # a different list of repos, for a test of an app with no dev status address

    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW_ALICE), "bob": helpers.hash_for(PW_BOB)}, pressers=["alice"],
                         releases=self.releases, **({"repos": self.repos} if self.repos else {}), secret_changes={"release_tokens": self.tokens} if self.tokens else None)
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.app = App(self.registry, self.clock, self.fake.services)
        self.client = helpers.Client(self.app)
        self.git, self.site, self.board = self.fake.githost("alpha"), self.fake.appsite("alpha"), self.fake.board("alpha")
        self.site.set("app", DEV, environment="dev")
        self.site.set("app", OLD, environment="production", version="v0.1.0")
        self.git.heads["app"] = Answer(value=HEAD)
        self.git.on_main[("app", DEV)] = Answer(value=True)
        self.git.tag_table["app"] = {"v0.1.0": Tag("v0.1.0", OLD, True)}
        self.sign_in()

    def store(self):
        return self.registry.by_host(QA).store

    def sign_in(self, username="alice", password=PW_ALICE, host=RELEASE):
        self.client.jars.pop(host, None)
        page = self.client.get("/signin", host)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.client.post("/signin", host, {"username": username, "password": password, "csrf_token": token})

    def csrf(self, host=RELEASE):
        return re.search(r'name="csrf_token" value="([^"]+)"', self.client.get(PAGE, host).text).group(1)

    def press(self, host=RELEASE, **over):
        form = {"tab": "App", "version": "0.1.1", "comment": "Fixes.", "commit": DEV}
        form.update(over)
        if "csrf_token" not in form:
            form["csrf_token"] = self.csrf(host)
        return self.client.post("/release/press", host, form)

    def rows(self, tab="App"):
        return self.store().release_approvals(tab, 20)

    def say(self):
        """The page a press without script goes back to."""
        return self.client.get(PAGE, RELEASE).text

    def quiet(self):
        self.git.release_calls.clear()
        self.git.created.clear()
        self.git.calls.clear()
