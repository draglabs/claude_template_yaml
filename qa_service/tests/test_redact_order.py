"""A host's text is redacted before it is cut, quoted, joined into a sentence, logged or stored: no piece of a secret survives a cut."""
import dataclasses
import json
import logging
import re
import sqlite3
import os
import unittest

import helpers
from qa import appsite, redact, services
from qa.answer import Deadline
from qa.fakes.transport import FakeTransport
from qa.registry import Repo
from qa.transport import Reply
from qa.wsgi import App

# 94 characters, longer than every cut the real sides make (60, 200 and 300), made of no repeated run so a piece is the secret's own.
LONG = "tk-" + "".join("%02x%s" % (n * 37 % 256, chr(97 + n % 26)) for n in range(30))
LONG = LONG[:94]
KEY = 8


def pieces(secret, size=KEY):
    return [secret[at:at + size] for at in range(len(secret) - size + 1)]


class NoPiece(unittest.TestCase):
    def assert_no_piece(self, text, secret=LONG, where=""):
        for piece in pieces(secret):
            self.assertNotIn(piece, text, "a piece of the secret survives%s: %r" % (where, piece))


class ShortenTest(NoPiece):
    def test_redact_then_cut_leaves_no_piece_of_a_secret_that_straddles_or_exceeds_the_cut(self):
        for before in (0, 10, 45, 55, 59, 150, 190, 199):
            said = redact.shorten("w" * before + LONG + " tail", [LONG], 60 if before < 100 else 200)
            self.assert_no_piece(said, where=" (secret after %d characters)" % before)
        self.assertTrue(redact.shorten("x" * 500, [], 60).endswith("..."))
        self.assertEqual(redact.shorten("short", [], 60), "short")

    def test_a_secret_shorter_than_the_minimum_is_not_used_so_text_is_not_turned_into_noise(self):
        self.assertEqual(redact.MIN_SECRET, 8)
        self.assertEqual(redact.redact("a banana and a cat", ["a"]), "a banana and a cat")
        self.assertEqual(redact.redact("x abcdefg y", ["abcdefg"]), "x abcdefg y")
        self.assertEqual(redact.redact("x abcdefgh y", ["abcdefgh"]), "x [removed] y")


class AppSiteEchoTest(NoPiece):
    def host(self, secrets=(LONG,)):
        self.transport = FakeTransport()
        return appsite_http.HttpAppSite([Repo("app", "acme/app", "App", "https://dev.example.test/qa/status")], "unrelated-app-token-1", self.transport,
                                        Deadline(10, helpers.Clock()), 5, list(secrets))

    def ask(self, body):
        site = self.host()
        self.transport.replies["https://dev.example.test/qa/status"] = Reply(200, json.dumps(body))
        return site.status("app", "dev").problem

    def test_a_secret_longer_than_the_cut_or_straddling_it_in_what_an_app_echoes_leaves_no_piece(self):
        for echoed in (LONG, "p" * 40 + LONG, "q" * 55 + LONG + "r" * 40):
            self.assert_no_piece(self.ask({"app": "app", "environment": echoed}), where=" (environment)")
            self.assert_no_piece(self.ask({"app": echoed, "environment": "dev"}), where=" (app)")
        self.assertIn("it said", self.ask({"app": "app", "environment": "p" * 40 + LONG}))

    def test_the_parser_itself_redacts_before_it_cuts(self):
        text = json.dumps({"app": "x" * 50 + LONG, "environment": "dev"})
        self.assert_no_piece(appsite.parse_status(text, "app", "dev", secrets=[LONG]).problem)
        self.assert_no_piece(appsite.parse_status(text, None, None, subject="the posted status", secrets=[LONG]).problem)


class BoardWordsTest(NoPiece):
    def test_a_key_longer_than_the_cut_or_straddling_it_in_the_boards_words_leaves_no_piece(self):
        from qa.board_http import HttpBoard
        for echoed in (LONG, "m" * 190 + LONG, "m" * 150 + LONG + "n" * 90):
            transport = FakeTransport()
            board = HttpBoard("https://board.example.test", "acme", "unrelated-board-key-1", transport, Deadline(10, helpers.Clock()), 5, [LONG])
            transport.write_replies[("POST", "https://board.example.test/api/issues/i1/comments")] = Reply(422, json.dumps({"error": echoed}))
            answer = board.add_comment("i1", "b")
            self.assert_no_piece(answer.problem)
            self.assertIn("HTTP 422", answer.problem)


class GitWordsTest(NoPiece):
    def test_the_same_for_the_git_hosts_words(self):
        from qa.githost_http import HttpGitHost
        for echoed in (LONG, "m" * 280 + LONG, "m" * 100 + LONG + "n" * 300):
            transport = FakeTransport()
            host = HttpGitHost("https://git.example.test/api/v4", [Repo("app", "acme/app", "App")], {"app": "unrelated-read-token-1"}, transport,
                               Deadline(10, helpers.Clock()), 5, [LONG])
            transport.write_replies[("POST", "https://git.example.test/api/v4/projects/acme%2Fapp/repository/tags")] = Reply(400, json.dumps({"message": echoed}))
            self.assert_no_piece(host.create_tag("app", "v1.0.0", "c" * 40, "m", "unrelated-release-token-1").problem)


class OnlyOneWayToShortenTest(unittest.TestCase):
    def test_nothing_in_the_real_sides_slices_a_hosts_text_but_through_the_one_function(self):
        import ast
        import inspect
        from qa import appsite_http, board_http, githost_http, webhook_http
        for module in (appsite, appsite_http, board_http, githost_http, webhook_http):
            for node in ast.walk(ast.parse(inspect.getsource(module))):
                if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and node.slice.lower is None and node.slice.upper is not None:
                    self.fail("%s slices a string at line %d: a host's text is cut only by redact.shorten" % (module.__name__, node.lineno))


class ThroughThePagesTest(helpers.Workspace, NoPiece):
    """The real sides behind the whole app: an app echoing a long secret shows no piece of it on a page, in a log line or in a stored row."""

    def test_nothing_of_it_is_shown_logged_or_stored(self):
        self.add_project("alpha", users={"alice": helpers.hash_for("alice has a long password")}, pressers=["alice"], secret_changes={"app_token": LONG})
        transport = FakeTransport()
        for environment in ("dev", "production"):
            url = {"dev": "https://dev.alpha.example.test/qa/status", "production": "https://alpha.example.test/qa/status"}[environment]
            transport.replies[url] = Reply(200, json.dumps({"app": "app", "environment": "w" * 30 + LONG, "echo": LONG}))
        tasks = []
        clock = helpers.Clock()
        real = dataclasses.replace(services.real(transport), behind=tasks.append, later=lambda seconds, task: None, monotonic=clock)
        app = App(self.load_registry(), clock, real)
        client = helpers.Client(app)
        lines = []

        class Keep(logging.Handler):
            def emit(self, record):
                lines.append(record.getMessage())
        logger = logging.getLogger("qa")
        handler, level = Keep(), logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(logger.setLevel, level)
        host = "qa.alpha.example.test"
        page = client.get("/signin", host)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        client.post("/signin", host, {"username": "alice", "password": "alice has a long password", "csrf_token": token})
        texts = []

        def get(path):
            texts.append(client.get(path, host).text)
            while tasks:                                  # what the page queued behind it, run before the next request waits for it
                tasks.pop(0)()
        for path in ("/status", "/", "/status", "/", "/status"):
            get(path)
        self.assertTrue(any("it said" in text for text in texts), "the app's echo was not reached")
        conn = sqlite3.connect(os.path.join(self.data, "alpha.sqlite3"))
        stored = repr([conn.execute('select * from "%s"' % row[0]).fetchall()
                       for row in conn.execute("select name from sqlite_master where type = 'table'").fetchall()])
        conn.close()
        for what, text in (("a page", "\n".join(texts)), ("a log line", "\n".join(lines)), ("a stored row", stored)):
            self.assert_no_piece(text, where=" in " + what)


from qa import appsite_http  # noqa: E402  (used by the tests above)

if __name__ == "__main__":
    unittest.main()
