"""The two scripts the service serves, and the answer for bubble.js.

view.js is one file, the same for every project. bubble.js is that project's preamble, made
here from json.dumps and nothing else, around the one static body (static/bubble.js), so a page
that includes it needs `script-src` and `frame-src` for the QA address and nothing more.
"""
import hashlib
import json
import os
from typing import List, Optional

from ..web import Request, Response

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
CACHE_SECONDS = 300      # minutes, so a redeploy or a changed registration reaches pages soon
JS_TYPE = "text/javascript; charset=utf-8"
# Not allowed to appear raw in JSON inside a script: they could end it or the line.
_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", " ": "\\u2028", " ": "\\u2029"}


def _read(name: str) -> str:
    with open(os.path.join(STATIC, name), encoding="utf-8") as handle:
        return handle.read()


def embeddable_json(value) -> str:
    text = json.dumps(value)        # ensure_ascii already escapes U+2028 and U+2029
    for char, escape in _ESCAPES.items():
        text = text.replace(char, escape)
    return text


def bubble_script(dev_origins: List[str], release_url: Optional[str]) -> str:
    """`(` the static body `)(` the config `);`: the body is a function that takes the config."""
    config = {"dev_origins": list(dev_origins), "release_url": release_url}
    return "(" + _read("bubble.js") + ")(" + embeddable_json(config) + ");"


def _answer(request: Request, body: bytes) -> Response:
    etag = '"%s"' % hashlib.sha256(body).hexdigest()[:32]
    headers = [("ETag", etag), ("Cache-Control", "public, max-age=%d" % CACHE_SECONDS)]
    # A cache may hand a validator back as weak (W/"..."); the bytes are what is compared.
    sent = [t.strip()[2:] if t.strip().startswith("W/") else t.strip()
            for t in request.environ.get("HTTP_IF_NONE_MATCH", "").split(",")]
    if etag in sent or "*" in sent:
        return Response(304, b"", headers)
    return Response(200, body, [("Content-Type", JS_TYPE)] + headers)


def release_url(registration) -> Optional[str]:
    """The Release Manager's address for the bubble's second button: /release on the project's host, when it has a release registered."""
    return "https://%s/release" % registration.qa_host if registration.releases else None


def bubble_js(request: Request) -> Response:
    registration = request.project.registration
    return _answer(request, bubble_script(registration.dev_origins, release_url(registration)).encode("utf-8"))


def view_js(request: Request) -> Response:
    return _answer(request, _read("view.js").encode("utf-8"))


def chat_js(request: Request) -> Response:
    """The board chat's script (W-H5): served only while the project's switch is on (wsgi), the same bytes for every project."""
    return _answer(request, _read("chat.js").encode("utf-8"))
