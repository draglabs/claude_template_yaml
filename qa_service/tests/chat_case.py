"""Shared set-up for the board chat's tests: the settings case's project (alice a presser, bob a user), a board with tickets, the
fake model, and a way to post a message and read the answer's lines as they come from the WSGI iterable."""
import io
import json
import logging
from urllib.parse import urlencode

import helpers
from qa import chat, switches
from settings_case import ALPHA, COOKIE, PW_BOB, SettingsCase

L1 = {"id": "label-1", "name": "fdr_qa_1"}
L2 = {"id": "label-2", "name": "fdr_qa_2"}
CHAT_KEY = "fake-anthropic-chat-key-5e8b1d"
MARKER = "MARKER-7731-text"


def row(n, labels=(L1,), **extra):
    data = {"id": "id-%d" % n, "identifier": "ACM-%d" % n, "title": "Ticket %d" % n, "labels": list(labels),
            "updatedAt": "2026-12-01T10:00:00Z", "projectId": "p1", "description": "**What:** ticket %d does a thing." % n}
    data.update(extra)
    return data


def comment(body, at="2026-12-01T09:00:00Z", **extra):
    return dict({"body": body, "createdAt": at}, **extra)


class ListLog(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class ChatCase(SettingsCase):
    def setUp(self):
        super().setUp()
        self.board = self.fake.board("alpha")
        self.model = self.fake.model("alpha")
        self.board.project_names = {"p1": "App"}
        rows = [row(1), row(2, (L2,))]
        self.board.rows_by_label = {"label-1": [rows[0]], "label-2": [rows[1]]}
        self.board.issues = {one["id"]: dict(one) for one in rows}
        self.board.issues["id-40"] = row(40, labels=(), title="Not waiting")
        self.board.comments_by_issue = {"id-1": [comment("## What to try\nopen the page"), comment("the newest word on one", "2026-12-01T11:00:00Z",
                                                                                                    authorType="agent", authorAgentId="agent-builder-77")],
                                        "id-2": [comment("## What to try\ntwo")]}
        self.log = ListLog()
        logger = logging.getLogger("qa")
        self._level = logger.level
        logger.addHandler(self.log)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(self._unlog)
        self.sign_in()
        self.client.get("/", ALPHA)          # the first open reads the board and keeps the list

    def _unlog(self):
        logger = logging.getLogger("qa")
        logger.removeHandler(self.log)
        logger.setLevel(self._level)

    def project(self):
        return self.registry.by_host(ALPHA)

    def switch_on(self, on=True):
        self.project().store.set_switch(chat.SWITCH, on)
        self.assertEqual(switches.is_on(self.project(), chat.SWITCH), on)

    def set_key(self, key=CHAT_KEY):
        return self.act("secret", {"kind": "chat_key", "value": key})

    def ready(self):
        """Switch on and a key set through the settings page (its try goes to the fake model)."""
        self.switch_on()
        response = self.set_key()
        self.assertEqual(response.status, 200, response.text)

    # --- posting a message and reading the stream ---
    def call(self, conversation, csrf=None, host=ALPHA, origin="same", user_cookie=True):
        """Posts to /chat; returns (status, headers, the WSGI iterable) without reading the body."""
        form = {"csrf_token": csrf if csrf is not None else self.csrf(host),
                "conversation": conversation if isinstance(conversation, str) else json.dumps(conversation)}
        body = urlencode(form).encode()
        environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/chat", "QUERY_STRING": "", "SERVER_NAME": "internal.example.test",
                   "SERVER_PORT": "3077", "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body)),
                   "wsgi.errors": io.StringIO(), "HTTP_HOST": host, "CONTENT_TYPE": "application/x-www-form-urlencoded"}
        if origin:
            environ["HTTP_ORIGIN"] = "https://%s" % host if origin == "same" else origin
        jar = self.client.jars.get(host, {})
        if user_cookie and jar:
            environ["HTTP_COOKIE"] = "; ".join("%s=%s" % pair for pair in jar.items())
        seen = {}

        def start_response(status, headers, exc_info=None):
            seen["status"], seen["headers"] = int(status.split()[0]), headers
        body_iter = self.app(environ, start_response)
        return seen["status"], seen["headers"], body_iter

    def ask(self, *texts, **kw):
        """A whole exchange: the lines of the answer, read to the end, as dicts; and the status."""
        status, headers, body = self.call([{"role": "user" if i % 2 == 0 else "assistant", "content": t} for i, t in enumerate(texts)], **kw)
        try:
            raw = b"".join(body)
        finally:
            if hasattr(body, "close"):
                body.close()
        lines = [json.loads(one) for one in raw.decode("utf-8").splitlines() if one.strip()] if raw.startswith(b"{") else []
        return status, lines, raw, headers

    def sign_in_bob(self):
        return self.sign_in("bob", PW_BOB)

    def header(self, headers, name):
        found = [v for k, v in headers if k.lower() == name.lower()]
        return found[0] if found else None


__all__ = ["ChatCase", "ALPHA", "COOKIE", "CHAT_KEY", "MARKER", "row", "comment", "helpers"]
