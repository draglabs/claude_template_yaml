import io
import socket
import unittest
import urllib.request
import urllib.response
from email.message import Message
from unittest import mock

import helpers  # noqa: F401
from qa import transport
from qa.transport import Reply, TransportError, UrllibTransport, _NoRedirect, over_cap


class Stub(urllib.request.HTTPSHandler):
    """Stands in for the network: answers what it was given and records every request it saw."""

    def __init__(self, status=200, body=b"{}", location=None, error=None):
        super().__init__()
        self.status, self.body, self.location, self.error = status, body, location, error
        self.seen = []
        self.requests = []

    def https_open(self, req):
        self.seen.append(req.full_url)
        self.requests.append((req.get_method(), req.data, dict(req.header_items())))
        if self.error:
            raise self.error
        headers = Message()
        if self.location:
            headers["Location"] = self.location
        response = urllib.response.addinfourl(io.BytesIO(self.body), headers, req.full_url, self.status)
        response.msg = "stub"
        return response


def transport_with(stub):
    return UrllibTransport(handlers=(stub,))


class UrllibTransportTest(unittest.TestCase):
    def test_only_http_and_https_are_opened(self):
        for url in ("file:///etc/passwd", "ftp://example.test/x", "javascript:1"):
            with self.assertRaises(TransportError) as caught:
                UrllibTransport().get(url, {}, 1)
            self.assertEqual(caught.exception.kind, "UnsupportedScheme")

    def test_a_redirect_is_never_followed(self):
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example.test/"))

    def test_a_3xx_comes_back_as_a_reply_and_the_location_is_not_requested(self):
        stub = Stub(status=302, location="https://elsewhere.example.test/x")
        reply = transport_with(stub).get("https://a.example.test/x", {"Authorization": "Bearer k"}, 1)
        self.assertEqual(reply.status, 302)
        self.assertEqual(stub.seen, ["https://a.example.test/x"])

    def test_an_http_error_is_a_reply(self):
        reply = transport_with(Stub(status=500, body=b"boom")).get("https://a.example.test/x", {}, 1)
        self.assertEqual((reply.status, reply.text), (500, "boom"))

    def test_a_body_over_the_cap_is_marked_and_read_no_further_than_one_byte_past_it(self):
        with mock.patch.object(transport, "MAX_BODY_BYTES", 10):
            reply = transport_with(Stub(body=b"x" * 50)).get("https://a.example.test/x", {}, 1)
            self.assertTrue(reply.too_large)
            self.assertEqual(len(reply.text), 11)
            self.assertTrue(over_cap(reply))
            small = transport_with(Stub(body=b"x" * 10)).get("https://a.example.test/x", {}, 1)
            self.assertFalse(over_cap(small))

    def test_the_cap_counts_bytes_read_not_the_bytes_of_replacement_characters(self):
        with mock.patch.object(transport, "MAX_BODY_BYTES", 10):
            reply = transport_with(Stub(body=b"\xff" * 10)).get("https://a.example.test/x", {}, 1)
            self.assertFalse(over_cap(reply))          # 10 bytes read; each replaced character would re-encode as 3

    def test_a_timeout_is_said_as_one(self):
        with self.assertRaises(TransportError) as caught:
            transport_with(Stub(error=socket.timeout())).get("https://a.example.test/x", {}, 1)
        self.assertTrue(caught.exception.timed_out)

    def test_a_malformed_host_is_a_transport_error_not_an_exception_in_a_page(self):
        with self.assertRaises(TransportError):
            UrllibTransport().get("https://[bad/x", {}, 1)         # refused before any connection is made

    def test_a_key_the_http_layer_cannot_encode_is_a_transport_error(self):
        for error in (UnicodeEncodeError("latin-1", "\u4e2d", 0, 1, "no"), ValueError("Invalid header value")):
            with self.assertRaises(TransportError) as caught:
                transport_with(Stub(error=error)).get("https://a.example.test/x", {"Authorization": "Bearer k"}, 1)
            self.assertFalse(caught.exception.timed_out)

    def test_a_value_error_from_the_opener_is_a_transport_error(self):
        stub = Stub(error=ValueError("x"))
        with self.assertRaises(TransportError) as caught:
            transport_with(stub).get("https://a.example.test/x", {}, 1)
        self.assertEqual(caught.exception.kind, "ValueError")


class WritesTest(unittest.TestCase):
    def test_post_and_patch_send_the_body_as_utf8_with_the_method_asked_for(self):
        for method in ("post", "patch"):
            stub = Stub(status=201, body=b'{"ok": 1}')
            reply = getattr(transport_with(stub), method)("https://a.example.test/x", {"Content-Type": "application/json"},
                                                          '{"b": "\u00e9"}', 1)
            self.assertEqual(reply.status, 201)
            sent_method, data, headers = stub.requests[0]
            self.assertEqual(sent_method, method.upper())
            self.assertEqual(data, '{"b": "\u00e9"}'.encode("utf-8"))
            self.assertEqual(headers["Content-type"], "application/json")

    def test_a_write_is_never_redirected_and_a_3xx_is_a_reply(self):
        stub = Stub(status=307, location="https://elsewhere.example.test/x")
        reply = transport_with(stub).post("https://a.example.test/x", {}, "{}", 1)
        self.assertEqual(reply.status, 307)
        self.assertEqual(stub.seen, ["https://a.example.test/x"])

    def test_a_write_has_the_same_scheme_timeout_and_error_handling_as_a_read(self):
        with self.assertRaises(TransportError) as caught:
            UrllibTransport().patch("file:///etc/passwd", {}, "{}", 1)
        self.assertEqual(caught.exception.kind, "UnsupportedScheme")
        with self.assertRaises(TransportError) as caught:
            transport_with(Stub(error=socket.timeout())).post("https://a.example.test/x", {}, "{}", 1)
        self.assertTrue(caught.exception.timed_out)
        with self.assertRaises(TransportError):
            transport_with(Stub(error=ValueError("x"))).patch("https://a.example.test/x", {}, "{}", 1)

    def test_a_write_reply_over_the_cap_is_marked(self):
        with mock.patch.object(transport, "MAX_BODY_BYTES", 10):
            reply = transport_with(Stub(body=b"x" * 50)).post("https://a.example.test/x", {}, "{}", 1)
            self.assertTrue(over_cap(reply))


if __name__ == "__main__":
    unittest.main()
