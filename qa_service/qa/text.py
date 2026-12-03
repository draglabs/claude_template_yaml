"""Addresses and Markdown links in shown text, made pressable. Everything else is escaped.

Two filters, registered on the one Jinja2 environment. Only an explicit http or https address is a
link, and a Markdown link only to http(s) or, root-relative, to the board. Every link opens in a new
tab, so the page under review is not left. This is not a Markdown renderer.
"""
from __future__ import annotations

import re
from typing import Any, List

from markupsafe import Markup, escape

_ADDRESS = re.compile(r"https?://\w[^\s<>\"'`]*", re.IGNORECASE)
_SENTENCE_END = ".,;:!?—–"
_BRACKETS = {")": "(", "]": "[", "}": "{"}
_MARKDOWN_LINK = re.compile(r"\[([^\]\[]{1,200})\]\(([^\s()<>\"'`]{1,2000})\)")
_LINK = '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>'


def _without_the_punctuation(found: str):
    address, punctuation = found, ""
    while address:
        last = address[-1]
        if last in _SENTENCE_END or (last in _BRACKETS and address.count(_BRACKETS[last]) < address.count(last)):
            address, punctuation = address[:-1], last + punctuation
            continue
        break
    return address, punctuation


def addresses(value: Any) -> Markup:
    written = str(value)
    pieces: List[Markup] = []
    after = 0
    for found in _ADDRESS.finditer(written):
        address, punctuation = _without_the_punctuation(found.group(0))
        pieces.append(escape(written[after:found.start()]))
        pieces.append(Markup(_LINK).format(address, address))
        pieces.append(escape(punctuation))
        after = found.end()
    pieces.append(escape(written[after:]))
    return Markup("").join(pieces)


def _safe_target(target: str, base: str) -> str:
    if target.lower().startswith(("http://", "https://")):
        return target
    if target.startswith("//"):
        return ""
    if target.startswith("/") and base:
        return base.rstrip("/") + target
    return ""


def comment_links(value: Any, base: Any = "") -> Markup:
    written, board = str(value), str(base or "")
    pieces: List[Markup] = []
    after = 0
    for found in _MARKDOWN_LINK.finditer(written):
        address = _safe_target(found.group(2), board)
        if not address:
            continue
        pieces.append(addresses(written[after:found.start()]))
        pieces.append(Markup(_LINK).format(address, found.group(1)))
        after = found.end()
    pieces.append(addresses(written[after:]))
    return Markup("").join(pieces)
