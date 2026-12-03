"""The two properties that matter most: no secret ever leaves, and two changes at once lose neither."""
import io
import json
import logging
import os
import re
import sqlite3
import threading
import unittest
from unittest import mock

import helpers
from qa import pages
from qa.answer import Answer
from qa.board import Identity
from qa.registry import Project, Secrets
from settings_case import ALPHA, GOOD, PW_ALICE, PW_BOB, SettingsCase

OLD = dict(helpers.SECRET_VALUES)


def strings(value, seen=None):
    """Every string in a template context, however deep; a Project or a Secrets in it is itself a failure."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, (Project, Secrets)):
        raise AssertionError("a %s is in a template context" % type(value).__name__)
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(k, seen)
            yield from strings(v, seen)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from strings(item, seen)
    elif hasattr(value, "__dict__"):
        yield from strings(vars(value), seen)


class NoSecretTest(SettingsCase):
    def test_no_secret_value_is_in_any_response_template_context_log_or_stored_record(self):
        contexts, logs = [], io.StringIO()
        real_render = pages.render

        def capture(name, **values):
            contexts.append((name, values))
            return real_render(name, **values)

        handler = logging.StreamHandler(logs)
        logger = logging.getLogger("qa")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.removeHandler, handler)
        self.git.reads["site"] = Answer(value=True)
        submitted = {"board": GOOD + "-board", "repo": GOOD + "-repo", "app": GOOD + "-app", "hook": GOOD + "-hook",
                     "refused": GOOD + "-refused", "newapp": GOOD + "-newapp"}
        passwords = ["a password for dana!", "a different password for bob", "tiny-pw"]
        responses = []
        with mock.patch.object(pages, "render", capture):
            self.sign_in()
            responses.append(self.client.get("/settings", ALPHA))
            for form_action in (
                    ("secret", {"kind": "board_key", "value": submitted["board"]}),
                    ("secret", {"kind": "repo_token", "subject": "app", "value": submitted["repo"]}),
                    ("secret", {"kind": "app_token", "value": submitted["app"]}),
                    ("secret", {"kind": "webhook_secret", "subject": "deploy", "value": submitted["hook"]}),
                    ("app", self.good_app(git_token=submitted["newapp"])),
                    ("user", {"username": "dana", "password": passwords[0], "confirm": passwords[0], "presser": "1"}),
                    ("password", {"username": "bob", "password": passwords[1], "confirm": passwords[1]}),
                    ("user", {"username": "erin", "password": passwords[2], "confirm": passwords[2]}),
                    ("secret", {"kind": "app_token", "value": "bad value " + submitted["refused"]}),
                    ("links", {"label_0": "X", "url_0": "https://evil.example.test/" + submitted["refused"]})):
                responses.append(self.act(*form_action))
            self.fake.board("alpha").identity = Answer(value=Identity(("other",), False))
            responses.append(self.act("secret", {"kind": "board_key", "value": submitted["refused"]}))
            self.fake.board("alpha").identity = Answer(value=Identity(("acme",), False))
            token_response = self.act("token", {})
            responses.append(token_response)
            new_token = re.search(r'<code id="new-token">([^<]+)</code>', token_response.text).group(1)
            responses.append(self.client.get("/settings", ALPHA))
            responses.append(self.client.get("/", ALPHA))
            responses.append(self.client.get("/status", ALPHA))
            responses.append(self.client.get("/settings?frame=1", ALPHA))
        reg, sec = self.files()
        stored = [sec["board_key"], sec["app_token"], *sec["repo_tokens"].values(), *sec["webhook_secrets"].values(),
                  *sec["users"].values(), *OLD.values(), *submitted.values(), *passwords]
        self.assertIn(submitted["board"], stored)
        self.assertEqual(sec["harness_token"], new_token)
        sqlite_dump = b""
        for path in (self.store().path, self.store().path + "-wal"):
            if os.path.exists(path):
                with open(path, "rb") as handle:
                    sqlite_dump += handle.read()
        record_text = " ".join(row.what for row in self.store().load_changes(100))
        for value in stored:
            for index, response in enumerate(responses):
                self.assertNotIn(value, response.text, "response %d" % index)
            for name, context in contexts:
                for text in strings(context):
                    self.assertNotIn(value, text, "context of " + name)
            self.assertNotIn(value, logs.getvalue())
            self.assertNotIn(value, record_text)
            self.assertNotIn(value.encode(), sqlite_dump)
        # The one exception: the new project token is in the response to the press that made it and nowhere else.
        self.assertIn(new_token, token_response.text)
        for response in responses:
            if response is not token_response:
                self.assertNotIn(new_token, response.text)
        self.assertNotIn(new_token, logs.getvalue())
        self.assertNotIn(new_token, record_text)
        self.assertNotIn(new_token.encode(), sqlite_dump)
        in_contexts = [name for name, context in contexts if new_token in "\n".join(strings(context))]
        self.assertEqual(in_contexts, ["settings.html"])
        self.assertEqual(len([1 for n, c in contexts if new_token in "\n".join(strings(c))]), 1)
        self.assertTrue(logs.getvalue(), "the log was captured")

    def test_the_access_log_line_has_host_method_path_and_status_only(self):
        logs = io.StringIO()
        handler = logging.StreamHandler(logs)
        logger = logging.getLogger("qa")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        self.addCleanup(logger.removeHandler, handler)
        self.sign_in()
        self.act("secret", {"kind": "app_token", "value": GOOD})
        line = [l for l in logs.getvalue().splitlines() if "/settings/secret" in l][0]
        self.assertEqual(line, "%s POST '/settings/secret' 200" % ALPHA)


class TwoAtOnceTest(SettingsCase):
    def test_two_changes_at_once_both_land(self):
        self.sign_in()
        second = helpers.Client(self.app)
        page = second.get("/signin", ALPHA)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.act("presser", {"username": "carol"})
        second.post("/signin", ALPHA, {"username": "alice", "password": PW_ALICE, "csrf_token": token})
        session = second.jars[ALPHA]["__Host-qa_session"]
        second_csrf = self.store().find_session(session, ALPHA, self.clock()).csrf
        self.git.reads["app"] = Answer(value=True)
        # Both reach the try at the same moment, so both decided from the same files; the lock and the re-read
        # under it are what keep the second from writing over the first.
        gate = threading.Barrier(2, timeout=5)
        real_try = self.git.reads_repo

        def meet(repo):
            gate.wait()
            return real_try(repo)

        self.git.reads_repo = meet
        self.fake.board("alpha").problems.clear()
        results = {}

        def first():
            results["first"] = self.act("secret", {"kind": "repo_token", "subject": "app", "value": GOOD + "-git"})

        def other():
            gate.wait()
            results["second"] = second.post("/settings/secret", ALPHA, {"kind": "webhook_secret", "subject": "deploy",
                                                                       "value": GOOD + "-hook", "csrf_token": second_csrf})

        threads = [threading.Thread(target=first), threading.Thread(target=other)]
        # A change with no try would not wait at the gate: make the second one meet the first inside its own commit.
        real_commit = self.registry.commit
        inside = threading.Barrier(2, timeout=1)

        def slow_commit(*args, **kw):
            try:
                inside.wait()           # only both at once get past; under a lock only one can be here
            except threading.BrokenBarrierError:
                pass
            return real_commit(*args, **kw)

        self.registry.commit = slow_commit
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        reg, sec = self.files()
        self.assertEqual((results["first"].status, results["second"].status), (200, 200))
        self.assertEqual(sec["repo_tokens"]["app"], GOOD + "-git")
        self.assertEqual(sec["webhook_secrets"]["deploy"], GOOD + "-hook")
        self.assertEqual(reg["pressers"], ["alice", "carol"])
        fresh = self.load_registry().by_host(ALPHA)
        self.assertEqual((fresh.secrets.repo_tokens["app"], fresh.secrets.webhook_secrets["deploy"]), (GOOD + "-git", GOOD + "-hook"))
        self.assertEqual(self.registry.by_host(ALPHA).secrets.webhook_secrets["deploy"], GOOD + "-hook")
        self.assertEqual(self.registry.by_host(ALPHA).secrets.repo_tokens["app"], GOOD + "-git")
        self.assertEqual(sorted(r.what for r in self.store().load_changes(10)),
                         ["git token of app", "presser added: carol", "webhook secret deploy"])


if __name__ == "__main__":
    unittest.main()
