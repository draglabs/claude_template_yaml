"""An address the git host supplied, kept only when it is https on the origin of the host's own API address."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit


def own_link(url: Any, api_url: str) -> str:
    """`url` when it is https, on the same origin as `api_url`, with no space or control character; else "" (no link is shown)."""
    try:
        mine = urlsplit(api_url)
        theirs = urlsplit(url) if isinstance(url, str) else None
        if (theirs is not None and theirs.scheme == "https" and url.isascii() and not any(c.isspace() or ord(c) < 32 for c in url)
                and (theirs.scheme, (theirs.netloc or "").lower()) == (mine.scheme, mine.netloc.lower())):
            return url
    except ValueError:
        pass
    return ""


DIFF_SUFFIX = "/diffs"


def plain_link(url: Any, api_url: str) -> str:
    """`own_link`, and with no query and no fragment, not even an empty one."""
    found = own_link(url, api_url)
    return "" if "?" in found or "#" in found else found


def diff_link(url: Any, api_url: str) -> str:
    """A pull request's diff address as drawn: a plain link on the host's own origin whose path ends where the real side puts the diff."""
    found = plain_link(url, api_url)
    return found if found.endswith(DIFF_SUFFIX) and not found.endswith("//" + DIFF_SUFFIX[1:]) else ""
