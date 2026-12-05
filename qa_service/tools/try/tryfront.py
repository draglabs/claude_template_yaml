"""The try harness's TLS front: a self-signed certificate made at start in the run's directory, and a reverse proxy on a loopback port
that hands every request to the service with its Host header, so a browser that maps `*.example.test` to this port (Chromium's
`--host-resolver-rules`) sees an https origin with no port, as the session cookie and the Origin check need.

A request for `dev.<project>.example.test` is not the service's: the front answers it with a page that includes the project's bubble,
as a project's dev page does, so the view can be tried framed from a second made-up origin of the same site.

The certificate is made with `openssl` (the standard library cannot make one); without it on PATH the run does not start, and says so.
An answer with a length is read whole and passed on; one sent as it is made (the board chat's, with no length) is passed on piece by
piece as it arrives."""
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

# Headers that belong to one connection and are not passed on.
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "proxy-connection", "upgrade", "te", "trailer"}
DEV_HOST = re.compile(r"^dev\.([a-z0-9-]+)\.example\.test$")

FRAMING_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>A made-up dev page of %(project)s</title>
<script src="https://qa.%(project)s.example.test/bubble.js" defer></script></head>
<body><main><h1>A made-up dev page of %(project)s</h1><p>The try harness serves this page so the QA view can be opened framed, from the
bubble, as on a project's dev site.</p></main></body></html>
"""


class NoOpenssl(Exception):
    pass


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


def front(port: int, service_port: int, certificate: str, key: str) -> http.server.HTTPServer:
    """Starts the front on 127.0.0.1:`port` in a thread of its own; the server, to be shut down."""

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
            headers = {name: value for name, value in self.headers.items() if name.lower() not in ("connection", "content-length")}
            connection = http.client.HTTPConnection("127.0.0.1", service_port, timeout=120)
            try:
                connection.request(self.command, self.path, body=body, headers=headers)
                answer = connection.getresponse()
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

    server = Server(("127.0.0.1", port), Proxy)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True, name="try-front").start()
    return server
