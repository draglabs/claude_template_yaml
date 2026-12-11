"""The try harness's TLS front: a self-signed certificate made at start in the run's directory, and a reverse proxy on a loopback port
that hands every request to the service with its Host header, so a browser that maps `*.example.test` to this port (Chromium's
`--host-resolver-rules`) sees an https origin with no port, as the session cookie and the Origin check need.

A request for `dev.<project>.example.test` is not the service's: the front answers it with a page that includes the project's bubble,
as a project's dev page does, so the view can be tried framed from a second made-up origin of the same site.

The certificate is made with `openssl` (the standard library cannot make one); without it on PATH the run does not start, and says so.
An answer with a length is read whole and passed on; one sent as it is made (the board chat's, with no length) is passed on piece by
piece as it arrives.

A `Hold` (the control's `front` action, W-J3) holds one kind of request for a number of seconds, really waiting, before the front sends
it on to the service ("before": the service gets it late) or after the service answered ("after": the browser gets the answer late): a
press's POST held past the press's own 30 s, as the earlier QA passes did with a proxy of their own."""
from __future__ import annotations

import http.client
import http.server
import os
import re
import shutil
import socketserver
import ssl
import subprocess
import threading
import time

# Headers that belong to one connection and are not passed on.
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "proxy-connection", "upgrade", "te", "trailer"}
DEV_HOST = re.compile(r"^dev\.([a-z0-9-]+)\.example\.test$")
# How long the front waits for the service's answer, and for a new connection's TLS handshake.
SERVICE_WAIT_S = 120
HANDSHAKE_S = 10

FRAMING_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>A made-up dev page of %(project)s</title>
<script src="https://qa.%(project)s.example.test/bubble.js" defer></script></head>
<body><main><h1>A made-up dev page of %(project)s</h1><p>The try harness serves this page so the QA view can be opened framed, from the
bubble, as on a project's dev site.</p></main></body></html>
"""


class NoOpenssl(Exception):
    pass


class Hold:
    """The request the front holds, and for how long: `value` is {"method", "path", "seconds", "when"} or None; `held` counts the
    requests held since it was set, and is kept after a clear until the next hold is set. The path is matched without its query. A hold
    while one is in force is refused (clear it first)."""
    MAX_S = 110         # under the front's own wait for the service (SERVICE_WAIT_S)
    KEYS = {"method", "path", "seconds", "when"}

    def __init__(self):
        self.value = None
        self.held = 0
        self._lock = threading.Lock()

    def set(self, given) -> None:
        """Raises ValueError in words, and changes nothing, when `given` is not a hold (None: hold nothing)."""
        if given is not None:
            if not isinstance(given, dict) or not set(given) <= self.KEYS:
                raise ValueError("hold is {\"path\": \"/press\", \"seconds\": 40, \"method\": \"POST\" (or GET), \"when\": "
                                 "\"before\" (or after)}, or null")
            method, path, seconds, when = (given.get("method", "POST"), given.get("path"), given.get("seconds"),
                                           given.get("when", "before"))
            if method not in ("GET", "POST") or when not in ("before", "after"):
                raise ValueError("hold's method is GET or POST, and its when before or after")
            if not isinstance(path, str) or not path.startswith("/"):
                raise ValueError("hold's path is the service's path, from its / (e.g. /press), without the query")
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= self.MAX_S:
                raise ValueError("hold's seconds are more than 0 and at most %d" % self.MAX_S)
            given = {"method": method, "path": path, "seconds": seconds, "when": when}
        with self._lock:
            if given is None:
                self.value = None
                return
            if self.value is not None:
                raise ValueError("a hold is in force (%s %s, %g s, %s): clear it first with {\"hold\": null}, then set the new one"
                                 % (self.value["method"], self.value["path"], self.value["seconds"], self.value["when"]))
            self.value, self.held = given, 0

    def wait(self, method: str, path: str, when: str) -> None:
        with self._lock:
            hold = self.value
            if hold is None or (hold["method"], hold["path"], hold["when"]) != (method, path.split("?")[0], when):
                return
            self.held += 1
        time.sleep(hold["seconds"])


def make_certificate(directory: str) -> tuple:
    """A self-signed certificate for *.example.test, made in `directory`: (certificate, key) paths."""
    openssl = shutil.which("openssl")
    if not openssl:
        raise NoOpenssl("the TLS front needs `openssl` on PATH to make its self-signed certificate, and none was found: install it, or "
                        "start with --no-front and send requests to the service port with a Host header")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    certificate, key = os.path.join(directory, "cert.pem"), os.path.join(directory, "key.pem")
    made = subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=*.example.test",
                           "-keyout", key, "-out", certificate], capture_output=True, text=True)
    if made.returncode != 0:
        raise NoOpenssl("openssl could not make the try run's certificate: %s" % made.stderr.strip()[-300:])
    return certificate, key


def front(port: int, service_port: int, certificate: str, key: str, hold: "Hold" = None) -> http.server.HTTPServer:
    """Starts the front on 127.0.0.1:`port` in a thread of its own; the server, to be shut down. `hold`: what it holds (the run's)."""
    hold = hold if hold is not None else Hold()

    class Proxy(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def handle_one(self):
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            dev = DEV_HOST.match(host)
            if dev and self.command == "GET":
                body = (FRAMING_PAGE % {"project": dev.group(1)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            hold.wait(self.command, self.path, "before")
            headers = {name: value for name, value in self.headers.items() if name.lower() not in ("connection", "content-length")}
            connection = http.client.HTTPConnection("127.0.0.1", service_port, timeout=SERVICE_WAIT_S)
            try:
                connection.request(self.command, self.path, body=body, headers=headers)
                answer = connection.getresponse()
                hold.wait(self.command, self.path, "after")
                streamed = answer.getheader("Content-Length") is None
                self.send_response(answer.status)
                for name, value in answer.getheaders():
                    if name.lower() not in HOP:
                        self.send_header(name, value)
                if streamed:
                    # An answer sent as it is made (the board chat's): each piece is passed on as it arrives, and the end of the
                    # connection ends it (this side speaks HTTP/1.0).
                    self.end_headers()
                    while True:
                        piece = answer.read1(65536)
                        if not piece:
                            break
                        self.wfile.write(piece)
                        self.wfile.flush()
                    return
                data = answer.read()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            finally:
                connection.close()

        do_GET = do_POST = do_HEAD = handle_one

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True

        def process_request_thread(self, request, client_address):
            # The TLS handshake is made here, in the connection's own thread and within HANDSHAKE_S. Made as the connection is taken,
            # one connection that says nothing (any process on this machine can open one) kept every later request waiting.
            try:
                request.settimeout(HANDSHAKE_S)
                request.do_handshake()
                request.settimeout(None)
            except OSError:          # no handshake, or not TLS at all: the connection is dropped, as before
                self.shutdown_request(request)
                return
            super().process_request_thread(request, client_address)

    server = Server(("127.0.0.1", port), Proxy)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True, name="try-front").start()
    return server
