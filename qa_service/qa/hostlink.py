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
