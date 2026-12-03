"""One project's credentials, ids and cookies used against the other: each is refused and nothing changes in either."""
import json
import re

from qa.answer import Answer
from test_two_projects_flows import Flows, dev_body, run_body
from twin_case import ALPHA, BETA, COOKIE, other_of


class AttackTest(Flows):
    def setUp(self):
        super().setUp()
        # state on each side to attack: pages read, drafts, a harness run, a release approval
        for spec in (ALPHA, BETA):
            self.client.get("/", spec.qa)
        self.drain()
        for n in range(2 if True else 1):
            self.post(ALPHA, "/note", ticket=ALPHA.tid(1), round="1", note="alpha draft %d" % n, do="save")
        self.post(BETA, "/note", ticket=BETA.tid(1), round="1", note="beta draft", do="save")
        self.api(ALPHA, "/api/harness", run_body(ALPHA, "web", ALPHA.apps[0]["dev"], 1))
        self.api(ALPHA, "/api/harness", run_body(ALPHA, "web", ALPHA.apps[0]["dev"], 2))
        self.api(ALPHA, "/api/harness", run_body(ALPHA, "web", ALPHA.apps[0]["dev"], 3))
        self.api(BETA, "/api/harness", run_body(BETA, "api", BETA.apps[0]["dev"], 1))
        self.release_press(ALPHA, "Web", "0.1.1")
        self.drain()
        self.csrfs = {host: self.csrf(host) for spec in (ALPHA, BETA) for host in (spec.qa, spec.release)}

    def test_a_bearer_token_of_one_project_is_refused_by_the_other_on_both_api_paths(self):
        with self.nothing_changes():
            for spec in (ALPHA, BETA):
                other = other_of(spec)
                token = spec.secrets["harness_token"]
                status = self.api(other, "/api/status", dev_body(other, other.apps[0]["name"], other.apps[0]["dev"]), token=token)
                run = self.api(other, "/api/harness", run_body(other, other.apps[0]["name"], other.apps[0]["dev"], 9), token=token)
                for answer in (status, run):
                    self.assertEqual((answer.status, answer.header("WWW-Authenticate")), (401, "Bearer"))
                    self.assertNotIn(token.encode(), answer.body)
                # nor on the other's release host, which serves no API
                self.assertEqual(self.api(other, "/api/status", {}, token=token, host=other.release).status, 404)

    def test_a_form_post_with_one_projects_session_and_token_is_refused_on_the_others_host(self):
        forms = {"/note": {"ticket": "%s", "round": "1", "note": "x", "do": "save"}, "/notify": {"ticket": "%s", "round": "1"},
                 "/press": {"ticket": "%s", "kind": "complete", "stay": "0"}, "/settings/secret": {"kind": "app_token", "value": "MK-stolen-value-0001"},
                 "/settings/presser": {"username": "sam"}, "/harness/again": {"app": "%s", "back": "view"}}
        with self.nothing_changes():
            for spec in (ALPHA, BETA):
                other = other_of(spec)
                for target_host, given_host in ((other.qa, spec.qa), (spec.release, spec.qa), (other.release, spec.release), (spec.qa, spec.release)):
                    self.client.jars[target_host] = {COOKIE: self.client.jars[given_host][COOKIE]}      # the cookie of one on the Host of another
                    token = self.csrfs[given_host]
                    paths = ("/release/press", "/release/recheck", "/signout") if target_host in (other.release, spec.release) else tuple(forms)
                    for path in paths:
                        fields = {k: (v % spec.tid(1) if "%s" in v else v) for k, v in forms.get(path, {"tab": "Web", "version": "0.1.2", "comment": "x", "commit": "a" * 40}).items()}
                        answer = self.client.post(path, target_host, dict(fields, csrf_token=token))
                        self.assertIn(answer.status, (403, 404), "%s on %s took the session of %s" % (path, target_host, given_host))
                    self.client.jars[target_host] = {COOKIE: self.cookie_of(target_host)}

    def cookie_of(self, host):
        self.sign_in(next(s for s in (ALPHA, BETA) if host in (s.qa, s.release)), host=host)
        return self.client.jars[host][COOKIE]

    def test_a_form_token_of_the_other_project_does_not_pass_with_a_valid_session(self):
        with self.nothing_changes():
            for spec in (ALPHA, BETA):
                other = other_of(spec)
                answer = self.client.post("/note", spec.qa, {"ticket": spec.tid(1), "round": "1", "note": "x", "do": "save", "csrf_token": self.csrfs[other.qa]})
                self.assertEqual(answer.status, 403)
                answer = self.client.post("/release/press", spec.release, {"tab": spec.registration()["releases"][0]["name"], "version": "9.9.9",
                                                                           "comment": "x", "commit": "a" * 40, "csrf_token": self.csrfs[other.release]})
                self.assertEqual(answer.status, 403)

    def test_an_id_of_one_project_used_on_the_other_does_nothing(self):
        alpha_drafts = [d.id for d in self.store(ALPHA).drafts_of("sam")]
        self.assertEqual(len(alpha_drafts), 2)
        beta_drafts = [d.body for d in self.store(BETA).drafts_of("sam")]
        only_alpha = max(alpha_drafts)                                   # an id beta has no draft under
        self.assertNotIn(only_alpha, [d.id for d in self.store(BETA).drafts_of("sam")])
        token = lambda spec, host: self.csrfs[host]     # noqa: E731  (a page is not opened: opening one reads the board)
        with self.nothing_changes():
            # a ticket id of alpha, on beta, with beta's own session and token
            for path, form in (("/press", {"ticket": ALPHA.tid(1), "kind": "complete", "stay": "0"}),
                               ("/notify", {"ticket": ALPHA.tid(1), "round": "1"}),
                               ("/press", {"ticket": ALPHA.tid(20), "kind": "write", "stay": "0"})):
                self.post(BETA, path, inplace=True, csrf_token=self.csrfs[BETA.qa], **form)
            # a draft id of alpha, on beta
            for do in ("delete", "update"):
                self.post(BETA, "/note", ticket=BETA.tid(1), round="1", note="hijack", do=do, note_id=str(only_alpha), csrf_token=self.csrfs[BETA.qa])
            # a tab name of alpha, on beta's release host, and the reverse
            for spec, name in ((BETA, "Web"), (ALPHA, "Api"), (ALPHA, "Api SDK")):
                answer = self.post(spec, "/release/press", host=spec.release, tab=name, version="0.9.9", comment="x", commit="a" * 40,
                                   csrf_token=self.csrfs[spec.release])
                self.assertEqual(answer.status, 303)
            # an approval id of alpha's in a post on beta
            approval = self.rows(ALPHA, "Web")[0].id
            self.post(BETA, "/release/recheck", host=BETA.release, tab="Api", approval_id=str(approval), id=str(approval), csrf_token=self.csrfs[BETA.release])
            self.post(BETA, "/release/recheck", host=BETA.release, tab="Web", approval_id=str(approval), csrf_token=self.csrfs[BETA.release])
        self.assertEqual([d.id for d in self.store(ALPHA).drafts_of("sam")], alpha_drafts)
        self.assertEqual([d.body for d in self.store(BETA).drafts_of("sam")], beta_drafts)
        self.assertEqual((self.fake.board("alpha").writes, self.fake.board("beta").writes), ([], []))
        self.assertEqual(self.fake.githost("beta").created, [])
        self.assertEqual([r.state for r in self.rows(ALPHA, "Web")], ["tagged"])
        self.assertEqual(self.rows(BETA, "Api"), [])
        # a run id of alpha, in an address on beta: beta has one run, alpha three
        self.assertIn("Suite of beta", self.client.get("/harness/?run=1", BETA.qa).text)
        missing = self.client.get("/harness/?run=3", BETA.qa).text
        self.assertNotIn("Suite of alpha", missing)
        self.assertNotIn("alpha", missing.lower())

    def test_the_other_projects_hosts_and_cookies_show_nothing_of_the_first(self):
        self.drain()
        for spec in (ALPHA, BETA):
            self.assert_other_shows_nothing_of(spec)
        self.assert_no_marker_leaks()
