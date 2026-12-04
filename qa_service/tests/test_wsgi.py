import io
import json
import logging
import os
import re
import sqlite3
import unittest
from unittest import mock

import helpers
from qa import signin
from qa.registry import Registry
from qa.fakes.services import FakeServices
from qa.wsgi import App
from test_csp import EXPECTED as POLICY  # the one policy, spelled out in test_csp.py (tightened by W-H6)

ALPHA, ALPHA_RELEASE, BETA = "qa.alpha.example.test", "release.alpha.example.test", "qa.beta.example.test"
COOKIE = "__Host-qa_session"
FORM_COOKIE = "__Host-qa_signin"
PW_A, PW_B = "alpha password one", "beta password two!"


class AppCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW_A), "bob": helpers.hash_for(PW_B)})
        self.add_project("beta", users={"alice": helpers.hash_for(PW_B)})
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.client = helpers.Client(App(self.registry, self.clock, self.fake.services))

    def token_from(self, response):
        return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)

    def sign_in(self, host=ALPHA, username="alice", password=PW_A):
        self.client.jars.pop(host, None)   # a fresh browser each time
        page = self.client.get("/signin", host)
        return self.client.post("/signin", host, {"username": username, "password": password,
                                                  "csrf_token": self.token_from(page)})


class HealthTest(AppCase):
    def test_healthz_answers_without_a_sign_in_on_each_projects_host_and_not_on_a_retired_name(self):
        self.assertEqual(self.client.get("/healthz", ALPHA_RELEASE).status, 404)
        self.assertEqual(self.client.get("/healthz", ALPHA_RELEASE).body, b"")
        for host in (ALPHA, BETA):
            response = self.client.get("/healthz", host)
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.text), {"ok": True})
            self.assertIn("json", response.header("Content-Type"))


class HostRoutingTest(AppCase):
    def assertEmpty404(self, response):
        self.assertEqual(response.status, 404)
        self.assertEqual(response.body, b"")
        self.assertEqual(response.header("Content-Length"), "0")
        self.assertIsNone(response.header("Set-Cookie"))

    def test_an_unregistered_name_is_404_with_no_body_even_for_healthz(self):
        for path in ("/", "/healthz", "/signin"):
            self.assertEmpty404(self.client.get(path, "qa.gamma.example.test"))
        self.assertEmpty404(self.client.get("/", None))
        self.assertEmpty404(self.client.post("/signin", "qa.gamma.example.test", {"username": "x"}))

    def test_no_header_path_cookie_or_query_changes_the_project(self):
        self.sign_in(ALPHA)
        for extra in ({"X-Forwarded-Host": BETA}, {"Forwarded": "host=" + BETA}, {"X-Host": BETA},
                      {"X-Original-Host": BETA}, {"X-Project": "beta"}, {"X-Forwarded-Server": BETA}):
            body = self.client.get("/", ALPHA, headers=extra).text
            self.assertIn("alpha", body)
            self.assertNotIn("beta", body)
        for path in ("/?project=beta", "/?host=" + BETA, "/beta/", "/projects/beta"):
            self.assertNotIn("beta", self.client.get(path, ALPHA).text)
        self.client.jars[ALPHA]["project"] = "beta"
        self.assertNotIn("beta", self.client.get("/", ALPHA).text)

    def test_a_forwarded_header_does_not_make_an_unregistered_host_registered(self):
        self.assertEmpty404(self.client.get("/", "qa.gamma.example.test", headers={"X-Forwarded-Host": ALPHA}))

    def test_the_server_name_is_never_the_project(self):
        # the test client's SERVER_NAME is internal.example.test; a registered one must not rescue a missing Host
        self.assertEmpty404(self.client.get("/", None, headers={}))

    def test_a_path_that_is_not_origin_form_is_refused(self):
        self.assertEmpty404(self.client.get("http://%s/signin" % BETA, ALPHA))

    def test_the_port_in_the_host_header_is_ignored(self):
        self.assertEqual(self.client.get("/healthz", ALPHA + ":443").status, 200)


class SignInTest(AppCase):
    def test_the_sign_in_page_is_a_form_with_a_token_and_a_cookie_for_this_host_only(self):
        response = self.client.get("/signin", ALPHA)
        self.assertEqual(response.status, 200)
        self.assertIn('name="username"', response.text)
        self.assertIn('type="password"', response.text)
        self.assertIn("alpha", response.text)
        cookie = response.header("Set-Cookie")
        self.assertTrue(cookie.startswith(FORM_COOKIE + "="))
        for attribute in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain", cookie)

    def test_signing_in_shows_a_page_that_names_the_project_and_the_user(self):
        response = self.sign_in()
        self.assertEqual((response.status, response.header("Location")), (303, "/"))
        cookie = response.header("Set-Cookie")
        for attribute in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain", cookie)
        home = self.client.get("/", ALPHA)
        self.assertEqual(home.status, 200)
        self.assertIn("alpha", home.text)
        self.assertIn("alice", home.text)

    def test_the_page_before_signing_in_sends_you_to_sign_in(self):
        response = self.client.get("/", ALPHA)
        self.assertEqual((response.status, response.header("Location")), (303, "/signin"))

    def test_there_is_no_session_before_sign_in_and_one_after(self):
        before = self.client.get("/signin", ALPHA)
        self.assertNotIn(COOKIE, self.client.jars[ALPHA])
        self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A, "csrf_token": self.token_from(before)})
        self.assertIn(COOKIE, self.client.jars[ALPHA])
        self.assertNotIn(FORM_COOKIE, self.client.jars[ALPHA])

    def test_a_visit_to_the_sign_in_page_writes_nothing(self):
        for _ in range(3):
            helpers.Client(self.client.app).get("/signin", ALPHA)
        conn = sqlite3.connect(os.path.join(self.data, "alpha.sqlite3"))
        self.assertEqual(conn.execute("select count(*) from sessions").fetchone()[0], 0)
        conn.close()

    def test_a_port_in_the_host_header_does_not_break_sign_in(self):
        host = ALPHA + ":443"
        page = self.client.get("/signin", host)
        form = {"username": "alice", "password": PW_A, "csrf_token": self.token_from(page)}
        response = self.client.post("/signin", host, form, origin="https://" + ALPHA)   # what a browser sends
        self.assertEqual(response.status, 303)
        self.assertEqual(self.client.get("/", host).status, 200)

    def test_a_form_that_has_waited_too_long_is_refused(self):
        page = self.client.get("/signin", ALPHA)
        self.clock.forward(signin.SIGNIN_FORM_SECONDS + 1)
        form = {"username": "alice", "password": PW_A, "csrf_token": self.token_from(page)}
        self.assertEqual(self.client.post("/signin", ALPHA, form).status, 403)

    def test_a_removed_user_loses_the_session(self):
        self.sign_in()
        self.assertEqual(self.client.get("/", ALPHA).status, 200)
        helpers.write_json(os.path.join(self.secrets, "alpha.json"),
                           helpers.secrets_for(users={"bob": helpers.hash_for(PW_B)}))
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_changed_password_ends_that_users_sessions_only(self):
        self.sign_in(ALPHA, "alice", PW_A)
        alice = dict(self.client.jars[ALPHA])
        self.sign_in(ALPHA, "bob", PW_B)
        bob = dict(self.client.jars[ALPHA])
        helpers.write_json(os.path.join(self.secrets, "alpha.json"), helpers.secrets_for(users={
            "alice": helpers.hash_for("a brand new passphrase"), "bob": helpers.hash_for(PW_B)}))
        self.client.jars[ALPHA] = alice
        self.assertEqual(self.client.get("/", ALPHA).status, 303)
        self.client.jars[ALPHA] = bob
        self.assertEqual(self.client.get("/", ALPHA).status, 200)

    def test_loosening_the_secrets_directory_after_start_stops_sign_in(self):
        self.sign_in()
        os.chmod(self.secrets, 0o755)
        self.addCleanup(os.chmod, self.secrets, 0o700)
        self.assertEqual(self.client.get("/", ALPHA).status, 500)

    def test_a_wrong_password_and_an_unknown_user_get_the_same_answer(self):
        wrong = self.sign_in(password="not the password")
        unknown = self.sign_in(username="nobody", password="not the password")
        self.assertEqual(wrong.status, 401)
        self.assertEqual((wrong.status, re.sub(r'value="[^"]+"', "", wrong.text)),
                         (unknown.status, re.sub(r'value="[^"]+"', "", unknown.text)))
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_bad_username_shape_is_refused_like_a_wrong_password(self):
        self.assertEqual(self.sign_in(username="<script>", password="x").status, 401)

    def test_the_same_username_on_two_projects_is_two_users(self):
        self.assertEqual(self.sign_in(ALPHA, "alice", PW_A).status, 303)
        self.assertEqual(self.sign_in(BETA, "alice", PW_A).status, 401)
        self.assertEqual(self.sign_in(BETA, "alice", PW_B).status, 303)
        self.assertEqual(self.sign_in(ALPHA, "alice", PW_B).status, 401)

    def test_a_user_of_one_project_is_not_a_user_of_another(self):
        self.assertEqual(self.sign_in(BETA, "bob", PW_B).status, 401)

    def test_a_session_works_on_its_own_host_only(self):
        self.sign_in(ALPHA)
        token = self.client.jars[ALPHA][COOKIE]
        self.client.jars[BETA] = {COOKIE: token}
        self.assertEqual(self.client.get("/", BETA).status, 303)

    def test_the_release_manager_is_a_page_of_the_same_session(self):
        self.assertEqual(self.sign_in(ALPHA).status, 303)
        self.assertEqual(len(self.client.jars[ALPHA]), 1)
        self.assertEqual(self.client.get("/release", ALPHA).status, 200)
        self.assertEqual(len(self.client.jars[ALPHA]), 1)
        self.assertEqual(self.client.get("/release", BETA).status, 303)

    def old_release_session(self):
        """A session row as the code before this change made it on a release host: the host column holds that name."""
        store = self.registry.by_host(ALPHA).store
        stored = self.registry.users("alpha")["alice"]
        token, _ = store.create_session(ALPHA_RELEASE, "alice", self.clock(), signin.SESSION_SECONDS, signin.fingerprint(stored))
        return store, token

    def test_a_session_made_on_a_release_host_before_this_change_signs_no_one_in_on_the_qa_host(self):
        store, token = self.old_release_session()
        self.assertIsNotNone(store.find_session(token, ALPHA_RELEASE, self.clock()))     # the row is as the old code kept it
        for path in ("/", "/release", "/status"):
            self.client.jars[ALPHA] = {COOKIE: token}
            response = self.client.get(path, ALPHA)
            self.assertEqual((response.status, response.header("Location")), (303, "/signin"), path)
        self.client.jars[ALPHA] = {COOKIE: token}
        self.assertEqual(self.client.get("/release", ALPHA_RELEASE).status, 404)
        self.assertIsNone(store.find_session(token, ALPHA, self.clock()))

    def test_loading_the_registry_removes_a_session_made_on_any_other_host_name_and_keeps_the_rest(self):
        store, old = self.old_release_session()
        self.sign_in(ALPHA)
        kept = self.client.jars[ALPHA][COOKIE]
        reloaded = self.load_registry()
        self.assertIsNone(reloaded.by_host(ALPHA).store.find_session(old, ALPHA_RELEASE, self.clock()))
        with sqlite3.connect(os.path.join(self.data, "alpha.sqlite3")) as conn:
            self.assertEqual([row[0] for row in conn.execute("select host from sessions")], [ALPHA])
        self.assertIsNotNone(reloaded.by_host(ALPHA).store.find_session(kept, ALPHA, self.clock()))

    def test_a_session_expires(self):
        self.sign_in()
        self.clock.forward(signin.SESSION_SECONDS + 1)
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_session_lasts_thirty_days_from_sign_in(self):
        self.sign_in()
        day = 24 * 60 * 60
        self.clock.forward(29 * day)
        self.assertEqual(self.client.get("/", ALPHA).status, 200)
        self.clock.forward(day + 1)
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_the_session_cookie_lives_as_long_as_the_session(self):
        response = self.sign_in()
        cookie = [c for c in response.all_headers("Set-Cookie") if c.startswith(COOKIE + "=")][0]
        self.assertIn("Max-Age=%d;" % signin.SESSION_SECONDS, cookie)
        self.assertEqual(signin.SESSION_SECONDS, 30 * 24 * 60 * 60)

    def test_signing_out_ends_the_session(self):
        self.sign_in()
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/", ALPHA).text).group(1)
        response = self.client.post("/signout", ALPHA, {"csrf_token": token})
        self.assertEqual((response.status, response.header("Location")), (303, "/signin"))
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_signed_in_user_asking_for_sign_in_goes_home(self):
        self.sign_in()
        self.assertEqual(self.client.get("/signin", ALPHA).header("Location"), "/")

    def test_other_methods_are_refused(self):
        self.assertEqual(self.client.request("PUT", "/", ALPHA).status, 405)
        self.assertEqual(self.client.get("/signout", ALPHA).status, 405)
        self.assertEqual(self.client.get("/nothing-here", ALPHA).status, 404)


class LockoutTest(AppCase):
    def test_five_wrong_tries_lock_the_username_even_for_the_right_password(self):
        for _ in range(5):
            self.assertEqual(self.sign_in(password="wrong password!").status, 401)
        locked = self.sign_in(password=PW_A)
        self.assertEqual(locked.status, 429)
        self.assertIn("15 minutes", locked.text)
        self.clock.forward(15 * 60 - 1)
        self.assertEqual(self.sign_in(password=PW_A).status, 429)
        self.clock.forward(1)
        self.assertEqual(self.sign_in(password=PW_A).status, 303)

    def test_a_lock_on_one_project_does_not_lock_the_same_name_on_another(self):
        for _ in range(5):
            self.sign_in(ALPHA, "alice", "wrong password!")
        self.assertEqual(self.sign_in(ALPHA, "alice", PW_A).status, 429)
        self.assertEqual(self.sign_in(BETA, "alice", PW_B).status, 303)

    def test_an_unknown_name_locks_too_so_the_answer_does_not_say_which_exist(self):
        for _ in range(5):
            self.sign_in(username="nobody", password="wrong password!")
        self.assertEqual(self.sign_in(username="nobody", password="wrong password!").status, 429)

    def test_a_good_sign_in_clears_the_count(self):
        for _ in range(4):
            self.sign_in(password="wrong password!")
        self.assertEqual(self.sign_in(password=PW_A).status, 303)
        self.client.jars.clear()
        for _ in range(4):
            self.assertEqual(self.sign_in(password="wrong password!").status, 401)

    def test_locking_does_not_touch_the_other_users_of_the_project(self):
        for _ in range(5):
            self.sign_in(password="wrong password!")
        self.assertEqual(self.sign_in(username="bob", password=PW_B).status, 303)


class FormPostTest(AppCase):
    def test_a_post_without_the_token_is_refused(self):
        self.client.get("/signin", ALPHA)
        response = self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_post_with_another_token_is_refused(self):
        self.client.get("/signin", ALPHA)
        response = self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A, "csrf_token": "x" * 43})
        self.assertEqual(response.status, 403)

    def test_a_token_from_another_session_is_refused(self):
        other = helpers.Client(self.client.app)
        stolen = self.token_from(other.get("/signin", ALPHA))
        self.client.get("/signin", ALPHA)
        response = self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A, "csrf_token": stolen})
        self.assertEqual(response.status, 403)

    def test_a_post_with_no_session_is_refused(self):
        response = self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A, "csrf_token": "x"})
        self.assertEqual(response.status, 403)

    def test_a_post_from_another_origin_is_refused_even_with_the_token(self):
        token = self.token_from(self.client.get("/signin", ALPHA))
        form = {"username": "alice", "password": PW_A, "csrf_token": token}
        for origin in ("https://evil.example.test", "http://%s" % ALPHA, "null", "https://%s.evil.test" % ALPHA,
                       "https://" + BETA, None):
            response = self.client.post("/signin", ALPHA, form, origin=origin)
            self.assertEqual(response.status, 403, origin)
        self.assertEqual(self.client.get("/", ALPHA).status, 303)

    def test_a_same_origin_post_with_the_token_is_accepted(self):
        token = self.token_from(self.client.get("/signin", ALPHA))
        form = {"username": "alice", "password": PW_A, "csrf_token": token}
        self.assertEqual(self.client.post("/signin", ALPHA, form).status, 303)

    def test_signing_out_needs_the_token_too(self):
        self.sign_in()
        self.assertEqual(self.client.post("/signout", ALPHA, {}).status, 403)
        self.assertEqual(self.client.get("/", ALPHA).status, 200)

    def test_an_oversize_body_is_refused(self):
        self.client.get("/signin", ALPHA)
        response = self.client.post("/signin", ALPHA, {"username": "a" * 100_000})
        self.assertEqual(response.status, 413)


class PolicyTest(AppCase):
    def test_framing_is_allowed_for_the_projects_dev_origins_only(self):
        csp = self.client.get("/signin", ALPHA).header("Content-Security-Policy")
        self.assertEqual(csp, POLICY % "https://dev.alpha.example.test")
        self.assertEqual(self.client.get("/signin", BETA).header("Content-Security-Policy"),
                         POLICY % "https://dev.beta.example.test")
        self.assertIsNone(self.client.get("/signin", ALPHA).header("X-Frame-Options"))

    def test_nothing_is_cached_or_sniffed(self):
        response = self.client.get("/signin", ALPHA)
        self.assertEqual(response.header("Cache-Control"), "no-store")
        self.assertEqual(response.header("X-Content-Type-Options"), "nosniff")

    def test_text_in_a_page_is_escaped(self):
        from qa import pages
        self.assertEqual(pages.render("signin.html", project="<b>x</b>", csrf="t", message="<i>", host="h").count("<b>x</b>"), 0)


class IsolationTest(AppCase):
    def run_recording(self, action):
        opened = []
        real = sqlite3.connect

        def recorder(path, *args, **kwargs):
            opened.append(os.path.basename(path))
            return real(path, *args, **kwargs)

        with mock.patch("qa.store.sqlite3.connect", recorder):
            action()
        return set(opened)

    def test_a_request_on_one_host_opens_only_that_projects_file(self):
        alpha_file, beta_file = "alpha.sqlite3", "beta.sqlite3"
        self.assertEqual(self.run_recording(lambda: self.sign_in(ALPHA)), {alpha_file})
        self.assertEqual(self.run_recording(lambda: self.client.get("/", ALPHA)), {alpha_file})
        self.assertEqual(self.run_recording(lambda: [self.sign_in(ALPHA, "alice", "wrong password!") for _ in range(6)]),
                         {alpha_file})
        self.assertEqual(self.run_recording(lambda: self.sign_in(ALPHA, "bob", PW_B)), {alpha_file})
        self.assertEqual(self.run_recording(lambda: self.sign_in(BETA, "alice", PW_B)), {beta_file})
        self.assertEqual(self.run_recording(lambda: self.client.get("/", "qa.gamma.example.test")), set())

    def test_what_one_project_writes_is_not_in_the_other_file(self):
        self.sign_in(ALPHA)
        for _ in range(5):
            self.sign_in(ALPHA, "bob", "wrong password!")

        def rows(name, table):
            conn = sqlite3.connect(os.path.join(self.data, name + ".sqlite3"))
            try:
                return conn.execute("select count(*) from " + table).fetchone()[0]
            finally:
                conn.close()

        self.assertEqual((rows("beta", "sessions"), rows("beta", "failures")), (0, 0))
        self.assertGreater(rows("alpha", "sessions"), 0)
        self.assertEqual(rows("alpha", "failures"), 1)


class SecretsNeverShowTest(AppCase):
    def needles(self):
        found = list(helpers.SECRET_VALUES.values()) + [PW_A, PW_B, "wrong password!"]
        for project in ("alpha", "beta"):
            for stored in self.registry.users(project).values():
                found.append(stored)
                found.append(stored.split("$")[4])   # the salt
                found.append(stored.split("$")[5])   # the digest
        return found

    def test_nothing_from_a_secrets_file_is_in_a_log_line_an_error_page_or_a_response(self):
        needles = self.needles()    # before the test breaks the file
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        root.addHandler(handler)
        previous = root.level
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.removeHandler, handler)
        self.addCleanup(root.setLevel, previous)
        seen = []
        client = self.client
        original = client.request

        def spy(*args, **kwargs):
            response = original(*args, **kwargs)
            seen.append(response.text + repr(response.headers))
            return response

        client.request = spy
        self.sign_in()
        client.get("/", ALPHA)
        for _ in range(6):
            self.sign_in(username="bob", password="wrong password!")
        client.get("/", "qa.gamma.example.test")
        client.get("/nothing", ALPHA)
        client.post("/signin", ALPHA, {})
        with mock.patch.object(self.registry, "users", side_effect=RuntimeError("boom")):
            crashed = self.sign_in(ALPHA)
        self.assertEqual(crashed.status, 500)
        self.assertNotIn("boom", crashed.text)
        path = os.path.join(self.secrets, "alpha.json")
        for broken in (helpers.secrets_for(users={"alice": "scrypt$SUPERSECRETPIECE$8$1$AAAA$AAAA"}),
                       '{"board_key": "SUPERSECRETPIECE" oops'):
            if isinstance(broken, dict):
                helpers.write_json(path, broken)
            else:
                with open(path, "w") as handle:
                    handle.write(broken)
            self.assertEqual(self.sign_in(ALPHA).status, 500)
            seen.append(client.get("/", ALPHA).text)
        everything = "\n".join(seen) + stream.getvalue()
        self.assertTrue(stream.getvalue())  # the access log did write something
        for needle in needles + ["SUPERSECRETPIECE"]:
            self.assertNotIn(needle, everything)

    def test_a_config_error_at_request_time_is_logged_by_its_message_and_nothing_else(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("qa")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        self.sign_in()
        path = os.path.join(self.secrets, "alpha.json")
        with open(path, "w") as handle:
            handle.write('{"board_key": "SUPERSECRETPIECE" oops')
        self.assertEqual(self.client.get("/", ALPHA).status, 500)
        logged = stream.getvalue()
        self.assertIn("is not valid JSON", logged)
        self.assertIn("alpha.json", logged)
        self.assertNotIn("SUPERSECRETPIECE", logged)

    def test_a_post_other_than_sign_out_needs_a_user_not_only_a_session(self):
        from qa.wsgi import ROUTES
        from qa.web import Response
        self.sign_in()
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/", ALPHA).text).group(1)
        with mock.patch.dict(ROUTES, {"/act": {"POST": lambda request: Response.html("done")}}):
            self.assertEqual(self.client.post("/act", ALPHA, {"csrf_token": token}).status, 200)
            helpers.write_json(os.path.join(self.secrets, "alpha.json"),
                               helpers.secrets_for(users={"bob": helpers.hash_for(PW_B)}))   # alice is gone
            self.assertEqual(self.client.post("/act", ALPHA, {"csrf_token": token}).status, 403)
            self.assertEqual(self.client.post("/signout", ALPHA, {"csrf_token": token}).status, 303)

    def test_signing_in_again_ends_the_session_the_cookie_names(self):
        self.sign_in()
        first = self.client.jars[ALPHA][COOKIE]
        session = self.client.jars[ALPHA].pop(COOKIE)     # a signed-in user is sent home: ask for the form without it
        form_page = self.client.get("/signin", ALPHA)
        self.client.jars[ALPHA][COOKIE] = session
        self.client.post("/signin", ALPHA, {"username": "alice", "password": PW_A, "csrf_token": self.token_from(form_page)})
        self.assertNotEqual(self.client.jars[ALPHA][COOKIE], first)
        conn = sqlite3.connect(os.path.join(self.data, "alpha.sqlite3"))
        self.assertEqual(conn.execute("select count(*) from sessions").fetchone()[0], 1)
        conn.close()

    def test_an_unknown_name_is_charged_what_the_dearest_user_costs(self):
        dear = signin.hash_password(PW_B, b"d" * 16, n=64, r=8, p=1)
        helpers.write_json(os.path.join(self.secrets, "alpha.json"),
                           helpers.secrets_for(users={"alice": helpers.hash_for(PW_A), "bob": dear}))
        page = self.client.get("/signin", ALPHA)
        with mock.patch.object(signin, "_scrypt", wraps=signin._scrypt) as spy:
            self.client.post("/signin", ALPHA, {"username": "nobody", "password": "x", "csrf_token": self.token_from(page)})
        self.assertEqual([call.args[2] for call in spy.call_args_list], [64])

    def test_the_access_log_has_no_query_string_and_no_cookie(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("qa")
        logger.addHandler(handler)
        previous = logger.level
        logger.setLevel(logging.INFO)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(logger.setLevel, previous)
        self.sign_in()
        self.client.get("/?token=query-secret-1", ALPHA)
        self.assertNotIn("query-secret-1", stream.getvalue())
        self.assertNotIn(self.client.jars[ALPHA][COOKIE], stream.getvalue())


if __name__ == "__main__":
    unittest.main()
