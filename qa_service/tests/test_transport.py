import unittest

import helpers  # noqa: F401
from qa.transport import TransportError, UrllibTransport, _NoRedirect


class UrllibTransportTest(unittest.TestCase):
    def test_only_http_and_https_are_opened(self):
        for url in ("file:///etc/passwd", "ftp://example.test/x", "javascript:1"):
            with self.assertRaises(TransportError) as caught:
                UrllibTransport().get(url, {}, 1)
            self.assertEqual(caught.exception.kind, "UnsupportedScheme")

    def test_a_redirect_is_never_followed(self):
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example.test/"))


if __name__ == "__main__":
    unittest.main()
