"""The one redaction: what a host said, with every secret of the project taken out before it is shown, logged or stored.

Used by the board's, the git host's, the app site's and the webhook's real sides and by the Release Manager. A host's own words can
repeat what it was sent, or what any other secret of the project is; so every secret of the project is taken out (the longest first,
so a secret that begins another leaves no piece of it), and so is any value after `Bearer` or `PRIVATE-TOKEN`, known or not.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

REMOVED = "[removed]"
_BEARER = re.compile(r"(Bearer\s+)\S+", re.IGNORECASE)
_PRIVATE = re.compile(r"(PRIVATE-TOKEN\W{0,3})[^\s\"',;]+", re.IGNORECASE)


def redact(text: str, secrets: Iterable[Optional[str]]) -> str:
    for secret in sorted({one for one in secrets if one}, key=len, reverse=True):
        text = text.replace(secret, REMOVED)
    text = _BEARER.sub(lambda found: found.group(1) + REMOVED, text)
    return _PRIVATE.sub(lambda found: found.group(1) + REMOVED, text)
