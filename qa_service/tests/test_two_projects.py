"""A second project needs no code: two projects, served by one process, with every flow run on both side by side.

How invisibility is asserted (see TwinCase.only): before and after each act on one project, the other project's SQLite rows (every
row of every table, dumped before anything of it is opened), its two files (bytes), the calls its fakes received and the project
object the registry holds are compared, and none may differ. That is stronger than comparing the file's bytes, which a WAL file
and a page visit blur. At the end every secret marker of each project is searched for in everything the other one was served,
stored, called with or logged.
"""
import json
import os
import re
import unittest

import helpers
from qa.registry import Registry
from qa.errors import ConfigError
from twin_case import ALPHA, BETA, COOKIE, TwinCase, other_of


class RegistrationTest(TwinCase):
    def test_two_registrations_are_served_by_one_process_one_with_two_repos_and_three_release_tabs(self):
        names = self.registry.names()
        self.assertEqual(sorted(names), ["alpha", "beta"])
        alpha, beta = (self.registry.current(name).registration for name in ("alpha", "beta"))
        self.assertEqual((len(alpha.repos), len(beta.repos)), (1, 2))
        from qa.registry import releases_of
        self.assertEqual((len(releases_of(alpha)), [r.name for r in releases_of(beta)]), (1, ["Api", "Api SDK", "Docs"]))
        self.assertEqual([r.repo for r in releases_of(beta)], ["api", "api", "docs"])
        self.assertEqual(len({r.tag_form for r in releases_of(beta)}), 3)
        # one app has both status addresses, the other none
        self.assertEqual([(r.dev_status_url is not None, r.prod_status_url is not None) for r in beta.repos], [(True, True), (False, False)])
        # different boards, companies, prefixes, git hosts and hosts
        self.assertNotEqual((alpha.board.base_url, alpha.board.company, alpha.board.ticket_prefix, alpha.git_api_url),
                            (beta.board.base_url, beta.board.company, beta.board.ticket_prefix, beta.git_api_url))
        for host, spec in ((ALPHA.qa, "alpha"), (ALPHA.release, "alpha"), (BETA.qa, "beta"), (BETA.release, "beta")):
            self.assertEqual(self.registry.by_host(host).registration.project, spec)
        # one App object answers both
        self.assertEqual(self.client.get("/healthz", ALPHA.qa).status, 200)
        self.assertEqual(self.client.get("/healthz", BETA.release).status, 200)

    def test_a_registration_that_names_a_host_the_other_already_has_is_refused_at_load(self):
        for key in ("qa_host", "release_host"):
            data = BETA.registration()
            data.update(project="gamma", qa_host="qa.gamma.example.test", release_host="release.gamma.example.test")
            data[key] = ALPHA.qa if key == "qa_host" else ALPHA.release
            helpers.write_json(os.path.join(self.projects, "gamma.json"), data, 0o644)
            helpers.write_json(os.path.join(self.secrets, "gamma.json"), dict(BETA.secrets_file()))
            with self.assertRaises(ConfigError) as raised:
                self.load_registry()
            self.assertIn("claimed by two projects", str(raised.exception))
            self.assertIn("alpha", str(raised.exception))
            self.assertIn("gamma", str(raised.exception))


class SignInTest(TwinCase):
    def test_the_shared_username_signs_in_to_each_project_with_its_own_password_only(self):
        for spec in (ALPHA, BETA):
            other = other_of(spec)
            refused = self.sign_in(spec, "sam", password=other.users["sam"])
            self.assertEqual(refused.status, 401, "the other project's password was taken on " + spec.name)
            self.assertNotIn(COOKIE, self.client.jars.get(spec.qa, {}))
            self.assertEqual(self.sign_in(spec).status, 303)
            self.assertIn(COOKIE, self.client.jars[spec.qa])
        self.assertIn("alpha", self.client.get("/", ALPHA.qa).text.lower())
        self.assertNotEqual(self.client.jars[ALPHA.qa][COOKIE], self.client.jars[BETA.qa][COOKIE])

    def test_a_user_of_one_project_is_nobody_on_the_other(self):
        self.assertEqual(self.sign_in(ALPHA, "lena").status, 303)
        self.assertEqual(self.sign_in(BETA, "lena", password=ALPHA.users["lena"]).status, 401)
        self.assertNotIn(COOKIE, self.client.jars.get(BETA.qa, {}))

    def test_a_session_cookie_is_refused_on_every_host_but_the_one_it_was_given_on(self):
        hosts = [ALPHA.qa, ALPHA.release, BETA.qa, BETA.release]
        for spec in (ALPHA, BETA):
            self.sign_in(spec)
            self.sign_in(spec, host=spec.release)
        cookies = {host: self.client.jars[host][COOKIE] for host in hosts}
        self.assertEqual(len(set(cookies.values())), 4)
        for given, cookie in cookies.items():
            for target in hosts:
                if target == given:
                    continue
                self.client.jars[target] = {COOKIE: cookie}          # the Host header of one with the cookie of another
                response = self.client.get("/", target)
                self.assertEqual((response.status, response.header("Location")), (303, "/signin"), "%s took the cookie given on %s" % (target, given))
                self.assertNotIn("sam", response.text)
            self.client.jars[given] = {COOKIE: cookie}
            for target in hosts:
                if target != given:
                    self.client.jars[target] = {COOKIE: cookies[target]}
        for host in hosts:
            self.assertEqual(self.client.get("/", host).status, 200, host)


class WireTest(TwinCase):
    """The real clients (qa.services.real) behind a transport that records what it was asked: each call carries its own
    project's address and credential and none of the other's."""

    def test_every_outside_call_carries_only_its_own_projects_address_company_and_credential(self):
        from qa import services, webhook
        from qa.answer import Deadline
        from qa.fakes.transport import FakeTransport
        transport = FakeTransport()
        real = services.real(transport)
        for spec in (ALPHA, BETA):
            project = self.registry.current(spec.name)
            deadline = Deadline(30, self.clock)
            real.board_for(project, deadline).who_am_i()
            real.board_for(project, deadline).issue("some-id")
            app = spec.apps[0]["name"]
            real.appsite_for(project, deadline).status(app, "dev")
            real.appsite_for(project, deadline).status(app, "production")
            real.githost_for(project, deadline).reads_repo(app)
            real.githost_for(project, deadline).branch_head(app, "main")
            real.githost_for(project, deadline).create_tag(app, "v9.9.9", "c" * 40, "a message", spec.secrets["release_tokens"][app])
            real.webhook_for(project).ask(webhook.Ask(spec.name, app, "c" * 40, "sam", "2026-12-03T07:00:00Z"), 1_800_000_000.0)
        def owner(url):
            return ALPHA if ".alpha.example.test" in url or "//alpha." in url else BETA

        reads, writes = {"alpha": [], "beta": []}, {"alpha": [], "beta": []}
        for url, headers, _ in transport.calls:
            reads[owner(url).name].append((url, headers))
        for method, url, headers, body, _ in transport.writes:
            writes[owner(url).name].append((method, url, headers, body))
        for spec in (ALPHA, BETA):
            other, app = other_of(spec), spec.apps[0]["name"]
            self.assertEqual((len(reads[spec.name]), len(writes[spec.name])), (6, 2))
            text = repr((reads[spec.name], writes[spec.name]))
            for marker in other.all_markers():
                self.assertNotIn(marker, text)
            for word in (other.company, other.name):
                self.assertNotIn(word, text)
            for url, headers in reads[spec.name]:
                self.assertTrue(url.startswith((spec.board_url, spec.git_url, "https://dev.%s.example.test/" % spec.name,
                                                "https://%s.example.test/" % spec.name)), url)
            board = [headers for url, headers in reads[spec.name] if url.startswith(spec.board_url + "/api/")]
            self.assertEqual([h["Authorization"] for h in board], ["Bearer " + spec.secrets["board_key"]] * 2)
            self.assertTrue(all("/companies/" not in u or spec.company in u for u, _ in reads[spec.name] if u.startswith(spec.board_url)))
            site = [headers for url, headers in reads[spec.name] if url.endswith("/qa/status")]
            self.assertEqual([h["Authorization"] for h in site], ["Bearer " + spec.secrets["app_token"]] * 2)
            git = [headers for url, headers in reads[spec.name] if url.startswith(spec.git_url)]
            self.assertEqual([h["PRIVATE-TOKEN"] for h in git], [spec.secrets["repo_tokens"][app]] * 2)       # reads: the read-only token
            (tag_call,) = [one for one in writes[spec.name] if one[1].startswith(spec.git_url)]
            self.assertEqual((tag_call[0], tag_call[1].endswith("/repository/tags"), tag_call[2]["PRIVATE-TOKEN"]),
                             ("POST", True, spec.secrets["release_tokens"][app]))                              # the write: the release token
            (hook_call,) = [one for one in writes[spec.name] if one[1] == spec.hook_url]
            headers, body = hook_call[2], hook_call[3]
            self.assertEqual(headers[webhook.SIGNATURE_HEADER],
                             webhook.signature(spec.secrets["webhook_secrets"]["harness"], headers[webhook.TIMESTAMP_HEADER], body))
            self.assertEqual(json.loads(body)["project"], spec.name)


if __name__ == "__main__":
    unittest.main()
