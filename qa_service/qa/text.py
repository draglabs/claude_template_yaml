"""The rule for which addresses may become links in text from the board: pure strings, no markup.

A link is made only to an `https` address, or, root-relative, to the board (the address `board` is given). Nothing else is an
address: not another scheme, not `//host`, not an address with userinfo, a backslash, a space or control character, an
address that is not plain ASCII, or one that carries a quote or an angle bracket. The Markdown renderer (markdown.py) is the one place
that draws a link, and it asks this module first. Entity- and percent-encoded schemes are never decoded, so they never match.
"""
from __future__ import annotations

import re
from typing import Any

# Ends at whitespace, a quote, an angle bracket or a Markdown mark, so a run of text is scanned once whatever follows.
_ADDRESS = re.compile(r"https://\w[^\s<>\"'`\[\]*~]*", re.IGNORECASE)
_SENTENCE_END = ".,;:!?—–"
_BRACKETS = {")": "(", "]": "[", "}": "{"}
# Anything that is not a visible ASCII character, and the characters that end an attribute or start a tag.
_FORBIDDEN = re.compile(r"[\x00-\x20\x7f-\U0010ffff\\<>\"'`]")
_END_OF_HOST = re.compile(r"[/?#]")
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}(?::[0-9]{1,5})?")
MAX_ADDRESS = 2000


def _without_the_punctuation(found: str):
    """The address and the sentence punctuation after it. Brackets are counted once, then kept as
    a running count, so a long run of them is not counted again for each one."""
    open_count = {opening: found.count(opening) for opening in _BRACKETS.values()}
    close_count = {closing: found.count(closing) for closing in _BRACKETS}
    end = len(found)
    while end:
        last = found[end - 1]
        if last in _SENTENCE_END or (last in _BRACKETS and open_count[_BRACKETS[last]] < close_count[last]):
            if last in close_count:
                close_count[last] -= 1
            end -= 1
            continue
        break
    return found[:end], found[end:]


def link_target(target: Any, base: Any = "") -> str:
    """The address a link may go to, or "" when it may not go anywhere. An `https` address with a plain host (no userinfo), or a
    root-relative address (one `/`, not `//`) resolved against `base`, the board's address. Every character is visible ASCII."""
    if not isinstance(target, str) or not target or len(target) > MAX_ADDRESS or _FORBIDDEN.search(target):
        return ""
    if target[:8].lower() == "https://":
        rest = target[8:]
        end = _END_OF_HOST.search(rest)
        host = rest[:end.start()] if end else rest
        if not _HOST.fullmatch(host) or ":" in host and int(host.rsplit(":", 1)[1]) > 65535:
            return ""
        return target
    if target.startswith("/") and not target.startswith("//") and isinstance(base, str) and base:
        return base.rstrip("/") + target
    return ""


def addresses(value: Any):
    """Shown text with its bare https addresses made pressable and nothing else drawn: for a sentence the service wrote.
    The one place text becomes markup is markdown.render."""
    from . import markdown   # imported here: markdown asks this module for the rule
    return markdown.render(value, inline=True, marks=False)
