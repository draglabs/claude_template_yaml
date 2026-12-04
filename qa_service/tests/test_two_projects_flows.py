"""Every flow, run on both projects, interleaved: act on alpha, then on beta, then look at both.

After each act the other project is compared with what it was before (TwinCase.only) and every page of it, as a presser of it,
is read for anything of the first (the prefix, the addresses, the company, the words typed, the secrets).
"""
import json
import re

import helpers
from qa.answer import Answer
from qa.githost import Pipeline
from twin_case import ALPHA, BETA, COOKIE, TwinCase, other_of

SPECS = (ALPHA, BETA)
RELEASE_FORM = {"tab": None, "version": None, "comment": None, "commit": None}


def dev_body(spec, app, commit, **changes):
    data = {"app": app, "environment": "dev", "commit": commit, "committed_at": "2026-12-02T21:14:00Z",
            "deployed_at": "2026-12-03T06:40:00Z", "version": None, "flags": []}
    data.update(changes)
    return data


def run_body(spec, app, commit, n=1):
    return {"app": app, "commit": commit, "run_url": "https://ci.%s.example.test/runs/%d" % (spec.name, n), "started": "2026-12-03T07:0%d:00Z" % n,
            "seconds": 100 + n,
            "suites": [{"title": "Suite of %s" % spec.name, "cases": [
                {"title": "A case of %s passes" % spec.name, "result": "passed"},
                {"title": "A case of %s fails" % spec.name, "result": "failed", "reason": "the %s page stayed blank" % spec.name}]}]}


class Flows(TwinCase):
    """The flows, each as a method of one project; the tests call each on one project and then on the other."""

    def setUp(self):
        super().setUp()
        for spec in SPECS:
            self.assertEqual(self.sign_in(spec).status, 303)
        self.said = {spec.name: [] for spec in SPECS}      # words each project's people typed, to look for on the other's pages

    # --- looking at the other project ---
    def needles(self, spec):
        found = [spec.board_url, spec.git_url, spec.company, spec.hook_url, ".%s.example.test" % spec.name, "%s-group" % spec.name,
                 "Suite of %s" % spec.name, spec.planning] + spec.all_markers() + self.said[spec.name]
        return found, re.compile(r"\b%s-\d+" % spec.prefix)

    def assert_other_shows_nothing_of(self, spec):
        """Every page of the other project, as a presser of it: nothing of `spec`."""
        other = other_of(spec)
        words, ticket = self.needles(spec)
        for host, path in ((other.qa, "/"), (other.qa, "/status"), (other.qa, "/harness/"), (other.qa, "/settings"), (other.qa, "/bubble.js"),
                           (other.qa, "/release")):
            text = self.client.get(path, host).text
            for word in words:
                self.assertNotIn(word, text, "%s%s shows %r of %s" % (host, path, word, spec.name))
            self.assertIsNone(ticket.search(text), "%s%s shows a ticket of %s" % (host, path, spec.name))
        self.drain()

    def both(self, flow, *args, **kw):
        """The flow on alpha, then on beta; each leaves the other as it was and shows nothing on the other's pages."""
        for spec in SPECS:
            with self.only(spec, **kw):
                flow(spec, *args)
            self.assert_other_shows_nothing_of(spec)

    # --- the view and the board ---
    def view(self, spec):
        other = other_of(spec)
        text = self.client.get("/", spec.qa).text
        self.drain()
        text = self.client.get("/", spec.qa).text
        for n in (1, 2, 20):
            self.assertIn(spec.ticket(n), text)
        if spec is BETA:
            self.assertIn("BET-3", text)
        else:
            self.assertNotIn("ALP-3", text)
        self.assertIsNone(re.search(r"\b%s-\d+" % other.prefix, text))
        self.assertIn(spec.board_url, text)

    def note_and_notify(self, spec):
        board, store = self.fake.board(spec.name), self.store(spec)
        note = "a note of %s about the header" % spec.name
        self.said[spec.name].append(note)
        self.post(spec, "/note", ticket=spec.tid(1), round="1", note=note, do="save")
        self.assertEqual([d.body for d in store.drafts_of("sam")], [note])
        self.assertEqual(board.writes, [])
        self.post(spec, "/notify", ticket=spec.tid(1), round="1")
        write, = board.writes
        self.assertEqual((write["call"], write["ticket"]), ("add_comment", spec.tid(1)))
        self.assertTrue(write["body"].startswith("QA notes"))
        self.assertIn("> " + note, write["body"])
        self.assertEqual(store.drafts_of("sam"), [])
        board.writes.clear()

    def press_complete_and_accept(self, spec):
        board, store, apps = self.fake.board(spec.name), self.store(spec), spec.apps
        self.post(spec, "/press", ticket=spec.tid(1), kind="complete", stay=helpers.drawn_stay(store, spec.tid(1), "1"))
        write, = board.writes
        self.assertEqual((write["call"], write["ticket"], write["assignee"], write["status"]),
                         ("update_issue", spec.tid(1), spec.key + "-ref", "in_progress"))
        self.assertEqual(write["body"].split("\n")[0], "QA complete")
        self.assertIn("By: sam", write["body"])
        self.assertIn(apps[0]["dev"], write["body"])
        self.assertNotIn(other_of(spec).apps[0]["dev"], write["body"])
        board.writes.clear()
        self.post(spec, "/press", ticket=spec.tid(2), kind="accept", stay=helpers.drawn_stay(store, spec.tid(2), "2"))
        write, = board.writes
        self.assertEqual((write["call"], write["ticket"], write["assignee"]), ("update_issue", spec.tid(2), spec.key + "-lead"))
        self.assertIn(spec.key + "-l3", write["labels"])
        self.assertEqual(write["body"].split("\n")[0], "Accept")
        board.writes.clear()

    def new_ticket_and_planning(self, spec):
        board = self.fake.board(spec.name)
        words = "Make the header of %s sticky" % spec.name
        self.said[spec.name].append(words)
        self.post(spec, "/note", ticket="", round="new", note=words, do="save")
        answer = self.post(spec, "/notify", ticket="", round="new", inplace=True)
        write, = board.writes
        self.assertEqual((write["call"], write["project"], write["assignee"], write["title"]), ("create_issue", spec.key + "-plan", spec.key + "-strat", words))
        self.assertIn("%s-9" % spec.prefix, answer.text + str(board.calls))
        board.writes.clear()
        self.post(spec, "/press", ticket=spec.tid(20), kind="write", stay=helpers.drawn_stay(self.store(spec), spec.tid(20), "planning"))
        write, = board.writes
        self.assertEqual((write["call"], write["ticket"], write["assignee"]), ("update_issue", spec.tid(20), spec.key + "-strat"))
        self.assertEqual(write["body"].split("\n")[0], "Write the ticket")
        board.writes.clear()

    # --- the status and the harness ---
    def status_post_and_page(self, spec):
        app = spec.apps[-1]
        answer = self.api(spec, "/api/status", dev_body(spec, app["name"], app["dev"]))
        self.assertEqual((answer.status, json.loads(answer.body)["app"]), (200, app["name"]))
        self.assertEqual(self.api(spec, "/api/status", dev_body(spec, "web" if spec is BETA else "api", app["dev"])).status, 404)
        self.client.get("/status", spec.qa)
        self.drain()
        text = self.client.get("/status", spec.qa).text
        for one in spec.apps:
            self.assertIn(one["name"], text)
            self.assertIn(one["dev"][:7], text)
        self.assertNotIn(other_of(spec).apps[0]["dev"][:7], text)

    def harness_flow(self, spec):
        runs = 3 if spec is ALPHA else 1
        app = spec.apps[0]
        for n in range(1, runs + 1):
            answer = self.api(spec, "/api/harness", run_body(spec, app["name"], app["dev"], n), host=spec.qa)
            self.assertEqual(answer.status, 200, answer.text)
            self.assertEqual(json.loads(answer.body)["run"], n)
        self.drain()
        view = self.client.get("/", spec.qa).text
        self.assertIn("Passed 1, failed 1, skipped 0", view)
        page = self.client.get("/harness/", spec.qa).text
        self.assertIn(app["dev"][:7], page)
        self.assertEqual(page.count("runs/"), runs)
        detail = self.client.get("/harness/?run=1", spec.qa).text
        self.assertIn("Suite of %s" % spec.name, detail)
        self.assertIn("the %s page stayed blank" % spec.name, detail)
        hook = self.fake.webhook(spec.name)
        answered = self.post(spec, "/harness/again", app=app["name"], back="harness")
        self.assertEqual(answered.status, 303)
        ask, at = hook.asks[-1]
        self.assertEqual((ask.project, ask.app, ask.commit, ask.asked_by), (spec.name, app["name"], app["dev"], "sam"))
        self.assertEqual(len(hook.asks), 1)

    # --- the bubble ---
    def bubble(self, spec):
        other = other_of(spec)
        text = self.client.get("/bubble.js", spec.qa).text
        preamble = json.loads(re.search(r"\)\((\{.*\})\);$", text).group(1))
        self.assertEqual(preamble, {"dev_origins": [spec.origin], "release_url": "https://%s/release" % spec.release})
        for word in (other.origin, other.release, other.qa, other.name):
            self.assertNotIn(word, text)
        return text

    # --- the settings page ---
    def settings_changes(self, spec):
        """A secret, a presser, an app and a link, each changed on this project."""
        other = other_of(spec)
        before_other, before_own = self.files(other), self.files(spec)
        new = {"app_token": "MK-%s-NEW-app-token-5c0d11" % spec.name, "git": "MK-%s-NEW-git-token-77e2a9" % spec.name}
        self.extra_markers.setdefault(spec.name, []).extend(new.values())
        self.fake.githost(spec.name).reads["site2"] = Answer(value=True)
        csrf = lambda: self.csrf(spec.qa, "/settings")      # noqa: E731
        for action, form in (("secret", {"kind": "app_token", "value": new["app_token"]}),
                             ("presser", {"username": [n for n in spec.users if n != "sam"][0]}),
                             ("app", {"name": "site2", "git_project": "%s-group/site2" % spec.name, "board_project": "Site",
                                      "git_token": new["git"], "dev_status_url": "", "prod_status_url": ""}),
                             ("links", {"label_1": "Guide of %s" % spec.name, "url_1": spec.origin + "/guide"})):
            answer = self.client.post("/settings/" + action, spec.qa, dict(form, csrf_token=csrf()))
            self.assertEqual(answer.status, 200, (action, answer.text[:300]))
            self.assertNotIn("could not", answer.text.lower().split("<main")[-1][:600], action)
        self.expect[spec.name]["app_token"] = new["app_token"]
        self.expect[spec.name]["repo_tokens"]["site2"] = new["git"]
        reg, sec = self.registry.read_files(spec.name)
        self.assertEqual(sec["app_token"], new["app_token"])
        self.assertEqual(sec["repo_tokens"]["site2"], new["git"])
        self.assertIn([n for n in spec.users if n != "sam"][0], reg["pressers"])
        self.assertIn("site2", [r["name"] for r in reg["repos"]])
        self.assertEqual(reg["links"], [{"label": "Guide of %s" % spec.name, "url": spec.origin + "/guide"}])
        self.assertNotEqual(self.files(spec), before_own)
        self.assertEqual(self.files(other), before_other)          # byte for byte

    # --- the Release Manager ---
    def release_press(self, spec, tab, version, comment=None, dev=None):
        host = spec.qa
        release = next(r for r in spec.registration()["releases"] if r["name"] == tab)
        app = next(a for a in spec.apps if a["name"] == release["repo"])
        commit = dev or app["dev"]
        self.client.get("/release", host)
        self.drain()
        form = {"tab": tab, "version": version, "comment": comment or "Fixes of %s." % spec.name, "commit": commit}
        return self.post(spec, "/release/press", host=host, **form), commit

    def rows(self, spec, tab):
        return self.store(spec).release_approvals(tab, 20)

    def go_live(self, spec, tab, app_name, commit, tag, version_word=None):
        git, site = self.fake.githost(spec.name), self.fake.appsite(spec.name)
        git.set_pipelines(app_name, tag, Pipeline(1, commit, "success", "https://git.%s.example.test/p/1" % spec.name))
        site.set(app_name, commit, environment="production", version=version_word or tag)
        self.client.get("/release", spec.release)           # a presser opens the page: the follow runs
        self.drain()
        self.assertEqual(self.rows(spec, tab)[0].state, "live")

    def created(self, spec):
        return self.fake.githost(spec.name).created

    def recheck(self, spec, tab):
        self.post(spec, "/release/recheck", host=spec.release, tab=tab)
        text = self.client.get("/release", spec.release).text
        return re.sub(r"\s+", " ", text)


class FlowsTest(Flows):
    def test_every_flow_on_both_projects_side_by_side(self):
        self.extra_markers = {}
        self.both(self.view)
        self.both(self.note_and_notify)
        self.both(self.press_complete_and_accept)
        self.both(self.new_ticket_and_planning)
        self.both(self.status_post_and_page)
        self.both(self.harness_flow)
        bodies = {spec.name: self.bubble(spec) for spec in SPECS}
        self.both(self.bubble)
        self.assertNotEqual(bodies["alpha"], bodies["beta"])
        self.assertEqual(re.sub(r"\)\(\{.*\}\);$", "", bodies["alpha"]), re.sub(r"\)\(\{.*\}\);$", "", bodies["beta"]))      # one static body
        self.both(self.settings_changes, wiring=False)
        self.assert_no_marker_leaks(self.extra_markers)

    def test_a_press_on_each_tab_the_follow_to_live_and_a_held_tab_while_the_other_releases(self):
        a_dev, b_api, b_docs = ALPHA.apps[0]["dev"], BETA.apps[0]["dev"], BETA.apps[1]["dev"]
        # alpha's one tab, then beta's first
        with self.only(ALPHA):
            answer, commit = self.release_press(ALPHA, "Web", "0.1.1")
            self.assertEqual(answer.status, 303)
            (repo, name, at, message, token), = self.created(ALPHA)
            self.assertEqual((repo, name, at, token), ("web", "v0.1.1", a_dev, ALPHA.secrets["release_tokens"]["web"]))
            self.assertEqual(message, "Fixes of alpha.\n\nApproved by sam in the QA service.")
            self.assertEqual(self.rows(ALPHA, "Web")[0].state, "tagged")
        self.assert_other_shows_nothing_of(ALPHA)
        with self.only(BETA):
            self.release_press(BETA, "Api", "0.1.1")
            (repo, name, at, message, token), = self.created(BETA)
            self.assertEqual((repo, name, at, token), ("api", "v0.1.1", b_api, BETA.secrets["release_tokens"]["api"]))
            self.assertEqual(self.rows(BETA, "Api")[0].state, "tagged")
        self.assert_other_shows_nothing_of(BETA)
        # the follow to live, each on its own
        with self.only(ALPHA):
            self.go_live(ALPHA, "Web", "web", a_dev, "v0.1.1")
        with self.only(BETA):
            self.go_live(BETA, "Api", "api", b_api, "v0.1.1")
        # beta's second tab on the same repo, held: the git host never gives a usable answer
        git = self.fake.githost("beta")
        git.create_answer = Answer(problem="no answer", unknown=True)
        git.create_makes_tag = False
        with self.only(BETA):
            self.release_press(BETA, "Api SDK", "0.2.1")
            row = self.rows(BETA, "Api SDK")[0]
            self.assertEqual((row.state, row.tag_name), ("unconfirmed", "sdk-v0.2.1"))
            self.assertEqual(self.created(BETA)[-1][1], "sdk-v0.2.1")
            self.assertEqual(self.created(BETA)[-1][4], BETA.secrets["release_tokens"]["api"])
        git.create_answer, git.create_makes_tag = None, True
        # while beta is held, alpha releases again at a new commit
        new = "a2" * 20
        site, agit = self.fake.appsite("alpha"), self.fake.githost("alpha")
        site.set("web", new, environment="dev")
        agit.heads["web"] = Answer(value=new)
        agit.on_main[("web", new)] = Answer(value=True)
        with self.only(ALPHA):
            answer, _ = self.release_press(ALPHA, "Web", "0.1.2", dev=new)
            self.assertEqual(answer.status, 303)
            self.assertEqual(self.created(ALPHA)[-1][1:3], ("v0.1.2", new))
            self.assertEqual(self.rows(ALPHA, "Web")[0].state, "tagged")
            self.assertEqual(self.rows(BETA, "Api SDK")[0].state, "unconfirmed")
        # the recheck is too soon, then gives the held release up; alpha's row is untouched either way
        with self.only(BETA):
            self.assertIn("too soon", self.recheck(BETA, "Api SDK"))
            self.clock.forward(11 * 60)
            self.assertIn("Given up by sam", self.recheck(BETA, "Api SDK"))
            self.assertEqual(self.rows(BETA, "Api SDK")[0].state, "refused")
            self.assertEqual(len(self.created(BETA)), 2)             # the recheck never wrote
        # beta's third tab: an app with no status address is released from what its build posted
        with self.only(BETA):
            post = self.api(BETA, "/api/status", dev_body(BETA, "docs", b_docs))
            self.assertEqual(post.status, 200)
            self.release_press(BETA, "Docs", "0.5.1")
            self.assertEqual(self.created(BETA)[-1][1:3], ("docs-0.5.1", b_docs))
            self.assertEqual(self.created(BETA)[-1][4], BETA.secrets["release_tokens"]["docs"])
            self.assertEqual(self.rows(BETA, "Docs")[0].state, "tagged")
        for spec in SPECS:
            self.assert_other_shows_nothing_of(spec)
        # each tab is on its own project's page only
        alpha_page, beta_page = (self.client.get("/release", spec.release).text for spec in SPECS)
        self.assertIn("Release Manager of alpha", alpha_page)
        self.assertEqual(re.findall(r"<h2>([^<]*)</h2>", alpha_page), ["Web"])
        self.assertEqual(re.findall(r"<h2>([^<]*)</h2>", beta_page), ["Api", "Api SDK", "Docs"])
        self.assert_no_marker_leaks()


class TheChecksCatchThingsTest(Flows):
    def test_an_act_on_the_other_project_inside_only_is_caught(self):
        with self.assertRaises(AssertionError):
            with self.only(ALPHA):
                self.client.get("/", BETA.qa)           # reads the beta board and keeps what it read
                self.drain()

    def test_a_secret_of_one_in_anything_the_other_was_served_is_caught(self):
        self.client.get("/", BETA.qa)
        self.corpus.pages.append((BETA.qa, "GET", "/", 200, "a page that says " + ALPHA.secrets["harness_token"]))
        with self.assertRaises(AssertionError):
            self.assert_no_marker_leaks()

    def test_a_secret_in_a_log_line_or_a_call_is_caught(self):
        self.log.lines.append("something " + BETA.secrets["board_key"])
        with self.assertRaises(AssertionError):
            self.assert_no_marker_leaks()
        self.log.lines.clear()
        self.fake.board("beta").calls.append(("add_comment", (ALPHA.secrets["app_token"],)))
        with self.assertRaises(AssertionError):
            self.assert_no_marker_leaks()


class MoreFlowsTest(Flows):
    """The flows the first suite left out, on both projects side by side with the same invisibility checks."""

    def test_the_unsettled_confirmation_on_a_release(self):
        for spec in SPECS:
            registration, _ = self.registry.read_files(spec.name)
            registration["releases"][0]["unsettled"] = ["no_harness_result"]
            self.registry.commit(spec.name, registration, None)
        for spec in SPECS:
            tab = spec.registration()["releases"][0]["name"]
            app = next(a for a in spec.apps if a["name"] == spec.registration()["releases"][0]["repo"])
            with self.only(spec):
                first, commit = self.release_press(spec, tab, "0.1.1")
                self.assertEqual(first.status, 200)
                self.assertIn("harness result for this commit", first.text)
                self.assertIn("Release v0.1.1 anyway", first.text)
                self.assertEqual(self.created(spec), [])
                self.assertEqual(self.rows(spec, tab)[0].state, "asked")
                second = self.post(spec, "/release/press", host=spec.release, tab=tab, version="0.1.1", comment="Fixes of %s." % spec.name,
                                   commit=commit, confirm="yes", confirmed="no_harness_result")
                self.assertEqual(second.status, 303)
                (repo, name, at, message, token), = self.created(spec)
                self.assertEqual((name, at, token), ("v0.1.1", app["dev"], spec.secrets["release_tokens"][app["name"]]))
                self.assertEqual(self.rows(spec, tab)[0].overridden, ["no_harness_result"])
            self.assert_other_shows_nothing_of(spec)
        self.assert_no_marker_leaks()

    def test_adding_a_user_setting_a_password_and_removing_one(self):
        passwords = {spec.name: ("a brand new long password for " + spec.name, "another brand new long password for " + spec.name) for spec in SPECS}
        extra = {name: list(pws) for name, pws in passwords.items()}

        def settings(spec, action, **form):
            token = self.csrf(spec.qa, "/settings")
            return self.client.post("/settings/" + action, spec.qa, dict(form, csrf_token=token))

        for spec in SPECS:
            first, second = passwords[spec.name]
            other = other_of(spec)
            with self.only(spec, wiring=False):
                self.assertEqual(settings(spec, "user", username="newbie", password=first, confirm=first, presser="").status, 200)
                reg, sec = self.registry.read_files(spec.name)
                self.assertIn("newbie", sec["users"])
                self.assertEqual(settings(spec, "password", username="newbie", password=second, confirm=second).status, 200)
            # signing in is checked outside: it writes sessions and failure counts
            self.assertEqual(self.sign_in(spec, "newbie", password=second).status, 303)
            self.assertEqual(self.sign_in(spec, "newbie", password=first).status, 401)          # the first password is gone
            self.assertEqual(self.sign_in(other, "newbie", password=second).status, 401)       # and the user is nobody on the other project
            self.assertNotIn("newbie", self.registry.read_files(other.name)[1]["users"])
            self.sign_in(spec)
            self.sign_in(other)                  # signing in as someone else on a host drops the session it had
            with self.only(spec, wiring=False):
                self.assertEqual(settings(spec, "user/remove", username="newbie").status, 200)
                self.assertNotIn("newbie", self.registry.read_files(spec.name)[1]["users"])
            self.assertEqual(self.sign_in(spec, "newbie", password=second).status, 401)
            self.sign_in(spec)
            self.assert_other_shows_nothing_of(spec)
        self.assert_no_marker_leaks(extra)

    def test_sign_out(self):
        for spec in SPECS:
            other = other_of(spec)
            with self.only(spec):
                token = self.csrf(spec.qa)
                self.assertEqual(self.client.post("/signout", spec.qa, {"csrf_token": token}).status, 303)
                answer = self.client.get("/", spec.qa)
                self.assertEqual((answer.status, answer.header("Location")), (303, "/signin"))
            self.assertEqual(self.client.get("/", other.qa).status, 200)                  # the other's session is untouched
            self.assertEqual(self.client.get("/release", spec.qa).status, 303)                  # the Release Manager is of the one session, so it is signed out too
            self.assertEqual(self.client.get("/release", other.qa).status, 200)
            self.sign_in(spec)

    def test_a_section_asked_for_with_the_other_projects_key(self):
        for spec in SPECS:
            self.client.get("/", spec.qa)
        self.drain()
        for spec in SPECS:
            other = other_of(spec)
            with self.only(spec):
                own = self.client.get("/section?key=t-%s" % spec.ticket(1), spec.qa)
                self.assertEqual(own.status, 200)
                self.assertIn(spec.ticket(1), own.text)
                foreign = self.client.get("/section?key=t-%s" % other.ticket(1), spec.qa)
                self.assertEqual(foreign.status, 404)
                self.assertNotIn(other.ticket(1), foreign.text)
                self.assertNotIn(other.prefix + "-", foreign.text)
        self.assert_no_marker_leaks()
