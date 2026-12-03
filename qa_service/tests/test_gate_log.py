"""The gate's 403 says in the log which refusal it was, and never a token, a cookie or a session value."""
import logging

import helpers
from settings_case import ALPHA, SettingsCase


class Lines(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class GateLogTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.lines = Lines()
        logger = logging.getLogger("qa")
        logger.addHandler(self.lines)
        self._level = logger.level
        logger.setLevel(logging.DEBUG)
        self.addCleanup(lambda: (logger.removeHandler(self.lines), logger.setLevel(self._level)))

    def refused(self):
        return [line for line in self.lines.lines if "refused (403)" in line]

    def test_a_wrong_origin_and_a_token_that_does_not_match_are_logged_differently_without_any_secret(self):
        token = self.csrf()
        cookie = self.client.jars[ALPHA]["__Host-qa_session"]
        self.assertEqual(self.client.post("/note", ALPHA, {"csrf_token": token}, origin="other").status, 403)
        self.assertEqual(self.client.post("/note", ALPHA, {"csrf_token": "not-the-token"}).status, 403)
        origin_line, token_line = self.refused()
        self.assertNotEqual(origin_line, token_line)
        self.assertIn("wrong origin", origin_line)
        self.assertIn("does not match", token_line)
        for line in self.lines.lines:
            self.assertNotIn(token, line)
            self.assertNotIn(cookie, line)
            self.assertNotIn("not-the-token", line)

    def test_a_post_with_no_session_is_logged_as_that(self):
        self.client.jars.pop(ALPHA, None)
        self.assertEqual(self.client.post("/note", ALPHA, {"csrf_token": "x"}).status, 403)
        (line,) = self.refused()
        self.assertIn("no session", line)
        self.assertNotIn("does not match", line)
