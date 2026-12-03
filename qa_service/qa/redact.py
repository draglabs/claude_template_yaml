"""The one redaction: what a host said, with every secret of the project taken out before it is shown, logged or stored.

Used by the board's, the git host's, the app site's and the webhook's real sides and by the Release Manager. A host's own words can
repeat what it was sent, or what any other secret of the project is; so every secret of the project is taken out (the longest first,
so a secret that begins another leaves no piece of it), and so is any value after `Bearer` or `PRIVATE-TOKEN`, known or not.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

REMOVED = "[removed]"
# A secret shorter than this is not used: it would turn ordinary words into noise. It is not protected by redaction; the loader still
# accepts one (a registration made before this was written must keep loading).
MIN_SECRET = 8
_BEARER = re.compile(r"(Bearer\s+)\S+", re.IGNORECASE)
_PRIVATE = re.compile(r"(PRIVATE-TOKEN\W{0,3})[^\s\"',;]+", re.IGNORECASE)


def redact(text: str, secrets: Iterable[Optional[str]]) -> str:
    for secret in sorted({one for one in secrets if one and len(one) >= MIN_SECRET}, key=len, reverse=True):
        text = text.replace(secret, REMOVED)
    text = _BEARER.sub(lambda found: found.group(1) + REMOVED, text)
    return _PRIVATE.sub(lambda found: found.group(1) + REMOVED, text)


def shorten(text: str, secrets: Iterable[Optional[str]], limit: int) -> str:
    """A host's text as one short line: redacted FIRST, then its white space made single spaces, then cut at `limit` characters with
    "...". Redacting after a cut would leave a piece of a secret the cut went through. Every place the real sides quote a host's text
    shortens it here, and nowhere else."""
    one = " ".join(redact(text, secrets).split())
    return one if len(one) <= limit else one[:limit] + "..."
