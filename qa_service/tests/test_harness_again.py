"""Run it again: the webhook call, who sees the button, the signature, the one sentence, the double submit."""
import dataclasses
import hashlib
import hmac
import html
import json
import re

import helpers
from qa import services
from qa.fresh import LISTS_FLOOR_S
from qa.answer import Answer
from qa.fakes.services import FakeServices
from qa.fakes.transport import FakeTransport
from qa.transport import Reply, TransportError
from qa.webhook import HARNESS_WEBHOOK_SECRET
from qa.wsgi import App
from test_appsite import SHA

HOST = "qa.alpha.example.test"
HOOK = "https://hook.example.test/run"
SECRET = "fake-harness-hook-secret-31"
PW_ALICE, PW_BOB = "alice has a long password", "bob has a long password"
COOKIE = "__Host-qa_session"


class AgainCase(helpers.Workspace):
    webhook = HOOK
    secret = SECRET

    def setUp(self):
        super().setUp()
        changes = {"harness_webhook": self.webhook} if self.webhook else {}
        webhook_secrets = {"release": helpers.SECRET_VALUES["webhook_secret"]}
        if self.secret:
            webhook_secrets[HARNESS_WEBHOOK_SECRET] = self.secret
        self.add_project("alpha", users={"alice": helpers.hash_for(PW_ALICE), "bob": helpers.hash_for(PW_BOB)}, pressers=["alice"],
                         secret_changes={"webhook_secrets": webhook_secrets}, **changes)
        self.clock = helpers.Clock()
        self.registry = self.load_registry()
        self.fake = FakeServices(self.clock)
        self.fake.appsite("alpha").set("app", SHA)
        self.client = helpers.Client(App(self.registry, self.clock, self.fake.services))
        self.hook = self.fake.webhook("alpha")

    def sign_in(self, username="alice", password=PW_ALICE):
        self.client.jars.pop(HOST, None)
        page = self.client.get("/signin", HOST)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.client.post("/signin", HOST, {"username": username, "password": password, "csrf_token": token})

    def csrf(self):
        store = self.registry.by_host(HOST).store
        return store.find_session(self.client.jars[HOST][COOKIE], HOST, self.clock()).csrf

    def press(self, back="view", app="app", suffix="", **kw):
        return self.client.post("/harness/again" + suffix, HOST, {"csrf_token": self.csrf(), "app": app, "back": back}, **kw)

    def view_text(self):
        return html.unescape(self.client.get("/", HOST).text)

    def harness_text(self):
        return html.unescape(self.client.get("/harness/", HOST).text)

    def said(self, response):
        """The sentence a press came back with, read where it is shown."""
        self.assertEqual(response.status, 303)
        text = html.unescape(self.client.get(response.header("Location").split("#")[0], HOST).text)
        return re.search(r'<p class="qa-result">([^<]*)</p>', text).group(1)


class VisibilityTest(AgainCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_a_presser_sees_the_button_on_the_view_and_the_harness_page_as_an_ordinary_form(self):
        for text in (self.view_text(), self.harness_text()):
            self.assertIn('<form method="post" action="/harness/again">', text)
            self.assertIn('name="csrf_token"', text)
            self.assertIn("Run it again", text)
            self.assertNotIn("disabled", text.split("Run it again")[0][-200:])

    def test_the_form_keeps_the_frame_marker(self):
        self.assertIn('action="/harness/again?frame=1"', html.unescape(self.client.get("/?frame=1", HOST).text))


class NoWebhookTest(AgainCase):
    webhook = None

    def test_the_button_is_absent_and_a_post_calls_nothing(self):
        self.sign_in()
        self.assertNotIn("Run it again", self.view_text())
        self.assertNotIn("Run it again", self.harness_text())
        response = self.press()
        self.assertIn("no harness webhook", self.said(response))
        self.assertEqual(self.hook.asks, [])


class NoSecretTest(AgainCase):
    secret = None

    def test_the_button_is_shown_disabled_with_a_sentence_and_nothing_is_ever_called_unsigned(self):
        self.sign_in()
        text = self.view_text()
        self.assertIn("Run it again", text)
        self.assertIn("disabled", text)
        self.assertIn("A webhook secret named harness of at least 16 characters must be set on the settings page", text)
        self.assertNotIn('action="/harness/again"', text)
        self.assertIn("A webhook secret named harness of at least 16 characters must be set", self.said(self.press()))
        self.assertEqual(self.hook.asks, [])


class ShortSecretTest(AgainCase):
    secret = "too-short-1234"          # 14 characters

    def test_a_stored_secret_that_is_too_short_is_never_used_to_sign_a_call(self):
        self.sign_in()
        text = self.view_text()
        self.assertIn("disabled", text)
        self.assertIn("of at least 16 characters must be set on the settings page", text)
        self.assertIn("at least 16 characters", self.said(self.press()))
        self.assertEqual(self.hook.asks, [])


class NotAPresserTest(AgainCase):
    def test_the_button_is_absent_and_a_forged_post_is_403_with_no_call(self):
        self.sign_in("bob", PW_BOB)
        self.assertNotIn("Run it again", self.view_text())
        self.assertNotIn("Run it again", self.harness_text())
        response = self.press()
        self.assertEqual(response.status, 403)
        self.assertEqual(self.hook.asks, [])

    def test_a_post_with_no_session_or_no_form_token_or_another_origin_is_refused_and_calls_nothing(self):
        self.sign_in()
        token = self.csrf()
        for form, kw in (({"app": "app", "back": "view"}, {}), ({"csrf_token": "wrong", "app": "app"}, {}),
                         ({"csrf_token": token, "app": "app"}, {"origin": "https://evil.example.test"}), ({"csrf_token": token, "app": "app"}, {"origin": None})):
            self.assertEqual(self.client.post("/harness/again", HOST, form, **kw).status, 403, form)
        self.client.jars.clear()
        self.assertEqual(self.client.post("/harness/again", HOST, {"csrf_token": token, "app": "app"}).status, 403)
        self.assertEqual(self.hook.asks, [])

    def test_it_is_not_in_the_bearer_api_set(self):
        from qa.wsgi import API_ROUTES
        self.assertNotIn("/harness/again", API_ROUTES)


class CallTest(AgainCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.view_text()          # the page the press is made from has read what is deployed

    def test_one_call_carries_the_project_app_commit_asker_and_time_and_the_page_says_it_asked(self):
        response = self.press()
        self.assertEqual(response.header("Location"), "/#harness-app")
        [(ask, at)] = self.hook.asks
        self.assertEqual((ask.project, ask.app, ask.commit, ask.asked_by, ask.asked_at), ("alpha", "app", SHA, "alice", "2027-01-15T08:00:00Z"))
        self.assertEqual(at, self.clock.now)
        self.assertIn("Asked: the harness webhook took the request.", self.said(response))

    def test_the_sentence_is_shown_once_where_the_button_was(self):
        response = self.press()
        text = self.view_text()
        self.assertIn("Asked:", text)
        self.assertNotIn("Asked:", self.view_text())

    def test_pressed_on_the_harness_page_it_goes_back_there(self):
        response = self.press(back="harness")
        self.assertEqual(response.header("Location"), "/harness/")
        self.assertIn("Asked:", html.unescape(self.client.get("/harness/", HOST).text))

    def test_framed_it_comes_back_framed(self):
        self.assertEqual(self.press(suffix="?frame=1").header("Location"), "/?frame=1#harness-app")
        self.assertEqual(self.press(back="harness", suffix="?frame=1").header("Location"), "/harness/?frame=1")

    def test_the_button_on_the_view_carries_the_tab_and_the_redirect_goes_back_to_it_a_hostile_tab_is_not_followed(self):
        self.assertIn('name="tab" value="planning"', self.view_text())
        post = lambda tab, suffix="": self.client.post("/harness/again" + suffix, HOST, {"csrf_token": self.csrf(), "app": "app", "back": "view", "tab": tab})   # noqa: E731
        self.assertEqual(post("planning").header("Location"), "/?tab=planning#harness-app")
        self.assertEqual(post("planning", "?frame=1").header("Location"), "/?frame=1&tab=planning#harness-app")
        for hostile in ("//evil.example.test", "planning\r\nSet-Cookie: a=b", "p-unknown-to-the-page"):
            self.assertEqual(post(hostile).header("Location"), "/#harness-app")

    def test_the_run_it_again_form_itself_carries_the_tab_showing_and_the_script_may_move_it(self):
        board = self.fake.board("alpha")
        board.project_names = {"p1": "App"}
        board.rows_by_label = {"label-1": [{"id": "id-1", "identifier": "ACM-1", "title": "T", "projectId": "p1", "updatedAt": "2026-12-01T10:00:00Z",
                                            "labels": [{"id": "label-1", "name": "fdr_qa_1"}], "status": "in_review"}]}
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under an open's read (W-J8)
        self.client.get("/", HOST)
        self.fake.run_behind()
        for asked, shown in (("/?tab=p-p1", "p-p1"), ("/?tab=planning", "planning")):
            text = self.client.get(asked, HOST).text
            form = re.search(r'<form method="post" action="/harness/again".*?</form>', text, re.S).group(0)
            self.assertIn('name="tab" value="%s" data-qa-tab-field' % shown, form)
        self.assertNotIn("data-qa-tab-field", text.split("</nav>")[0])

    def test_a_commit_that_is_not_known_is_sent_as_null(self):
        self.fake.appsite("alpha").fail("app", "the dev status of app answered HTTP 500")
        self.client.get("/", HOST)
        self.fake.run_behind()
        self.press()
        self.assertIsNone(self.hook.asks[0][0].commit)

    def test_an_app_that_is_not_registered_is_not_called_for(self):
        self.assertIn("not an app of this project", self.said(self.press(app="elsewhere")))
        self.assertEqual(self.hook.asks, [])

    def test_a_failed_call_is_one_sentence_and_the_press_can_be_made_again_at_once(self):
        self.hook.answer = Answer(problem="The harness webhook answered HTTP 500.")
        said = self.said(self.press())
        self.assertEqual(said, "The harness webhook answered HTTP 500. Nothing was run.")
        self.hook.answer = Answer(value=True)
        self.assertIn("Asked:", self.said(self.press()))
        self.assertEqual(len(self.hook.asks), 2)

    def test_a_double_submit_calls_once_and_says_when(self):
        self.assertIn("Asked:", self.said(self.press()))
        self.clock.forward(7)
        self.assertEqual(self.said(self.press()), "Already asked 7 seconds ago. Nothing was sent again.")
        self.assertEqual(len(self.hook.asks), 1)
        self.clock.forward(30)
        self.assertIn("Asked:", self.said(self.press()))
        self.assertEqual(len(self.hook.asks), 2)

    def test_the_secret_is_in_no_response_log_line_or_call(self):
        with self.assertLogs("qa", level="DEBUG") as logged:
            texts = [self.press().text, self.view_text(), self.harness_text(), self.press(back="harness").text]
        self.assertNotIn(SECRET, "\n".join(texts + logged.output))
        for ask, _ in self.hook.asks:
            self.assertNotIn(SECRET, repr(ask))

    def test_the_webhook_is_built_with_the_registered_address_and_the_harness_secret_and_no_other(self):
        self.press()
        [project] = [built for kind, built in self.fake.built if kind == "webhook"]
        self.assertEqual((project.registration.harness_webhook, project.secrets.webhook_secrets[HARNESS_WEBHOOK_SECRET]), (HOOK, SECRET))


class RealSideTest(AgainCase):
    """The real side on the fake transport: the exact bytes, the headers and the signature a project verifies."""

    def setUp(self):
        super().setUp()
        self.transport = FakeTransport()
        self.transport.write_replies[("POST", HOOK)] = Reply(202, "queued")
        real = services.real(self.transport)
        self.client = helpers.Client(App(self.registry, self.clock, dataclasses.replace(self.fake.services, webhook_for=real.webhook_for)))
        self.sign_in()
        self.view_text()

    def test_the_call_is_one_signed_post_a_project_can_verify(self):
        self.assertIn("Asked:", self.said(self.press()))
        [(method, url, headers, body, timeout)] = self.transport.writes
        self.assertEqual((method, url), ("POST", HOOK))
        self.assertEqual(json.loads(body), {"project": "alpha", "app": "app", "commit": SHA, "asked_by": "alice", "asked_at": "2027-01-15T08:00:00Z"})
        self.assertEqual(list(json.loads(body)), ["project", "app", "commit", "asked_by", "asked_at"])
        stamp = headers["X-QA-Timestamp"]
        self.assertEqual(stamp, "%d" % self.clock.now)
        expected = hmac.new(SECRET.encode(), (stamp + "." + body).encode(), hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-QA-Signature"], "sha256=" + expected)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertLessEqual(timeout, 10)
        self.assertNotIn(SECRET, body + url + json.dumps(headers))

    def test_a_later_timestamp_gives_another_signature_so_a_captured_call_cannot_be_replayed_with_a_new_time(self):
        self.press()
        self.clock.forward(100)
        self.press()
        first, second = self.transport.writes
        self.assertNotEqual(first[2]["X-QA-Signature"], second[2]["X-QA-Signature"])
        forged = hmac.new(SECRET.encode(), (second[2]["X-QA-Timestamp"] + "." + first[3]).encode(), hashlib.sha256).hexdigest()
        self.assertNotEqual("sha256=" + forged, first[2]["X-QA-Signature"])

    def test_a_failed_call_is_one_sentence_with_no_part_of_the_response(self):
        for reply, words in ((Reply(500, "<html>SECRET-LEAK internal error</html>"), "answered HTTP 500"),
                             (Reply(403, "SECRET-LEAK denied"), "refused the call (HTTP 403)"),
                             (Reply(302, "SECRET-LEAK", {"Location": "https://elsewhere.example.test/"}), "redirect (HTTP 302), which is not followed"),
                             (TransportError(True, "timeout"), "did not answer in time"),
                             (TransportError(False, "gaierror"), "could not be reached (gaierror)")):
            self.clock.forward(100)
            self.transport.write_replies[("POST", HOOK)] = reply
            said = self.said(self.press())
            self.assertIn(words, said)
            self.assertIn("Nothing was run.", said)
            self.assertNotIn("SECRET-LEAK", said)
            self.assertNotIn(HOOK, said)
            self.assertNotIn(SECRET, said)
            self.assertNotIn("elsewhere.example.test", said)
        self.assertEqual(len(self.transport.writes), 5)
