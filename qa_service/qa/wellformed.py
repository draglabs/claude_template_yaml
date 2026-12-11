"""Text from outside made well-formed where it enters: the one rule for every outside source (W-H12, W-H14).

JSON's escapes can carry half of a character (a lone surrogate, "\\ud800"), which no UTF-8 page, store or log line can hold. Every
reader of an outside source passes the whole decoded answer or body through `well_formed` before anything else sees it: the board
(board_http), the git host (githost_http), an app's status, asked or posted (appsite.parse_status), and the chat model's answer
(chat_flow, piece by piece), and the conversation the chat page sends, which is JSON too (chat.read_conversation). A harness post is
refused instead when the cleaning would change it (harness.parse_run, by `changed_at`), and so is a post, of a run or a status, whose
bytes are not UTF-8 (`undecodable_at`): a post is kept only as it was sent. A JSON body the store kept before this rule is not used
when the cleaning would change it (`as_kept`, in every kept reader). The harness webhook's answer is never read. And every number a
form, an address or a cookie sends is read by `whole_number`.
Decides only: no request, no file, no clock.

A value nested deeper than the walk goes raises RecursionError, and each reader refuses that answer as "not JSON".
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, List, Optional

# The names a path segment may not be: an address built from one would point elsewhere.
_DOT_NAMES = (".", "..")
# Half of a character with no other half beside it, and a whole pair as two code units (only joined strings hold one: json.loads
# already makes an escaped pair one character). A regular expression, not a codec's error handler: about three times faster on many short
# texts (README "Text from outside").
_LONE = re.compile("[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]")
_PAIR = re.compile("[\ud800-\udbff][\udc00-\udfff]")
# The longest key name a path repeats.
KEY_SHOWN = 40


def text(value: str) -> str:
    """`value` with each half of a character UTF-8 cannot encode replaced by U+FFFD, and a pair split between two strings that were
    joined made one character again. A text that already encodes is returned as it is, unread past the encode."""
    try:
        value.encode("utf-8")
        return value
    except UnicodeEncodeError:
        value = _LONE.sub("\ufffd", value)
        return _PAIR.sub(_joined, value) if _PAIR.search(value) else value


def _joined(pair: "re.Match[str]") -> str:
    return pair.group().encode("utf-16-le", "surrogatepass").decode("utf-16-le")


def well_formed(value: Any) -> Any:
    """A decoded answer with every string in it, keys included, made well-formed by `text`."""
    if isinstance(value, str):
        return text(value)
    if isinstance(value, list):
        return [well_formed(one) for one in value]
    if isinstance(value, dict):
        return {well_formed(key): well_formed(one) for key, one in value.items()}
    return value


def changed_at(value: Any) -> Optional[str]:
    """Where `well_formed` would change `value`, as a path (`suites[1].cases[0].title`, indexes from 0, a key as it reads once
    cleaned and cut to KEY_SHOWN), or None when it would change nothing. The path never holds what was sent, beyond a key's name."""
    found = _changed(value)
    if found is None:
        return None
    return "".join(reversed(found)).lstrip(".") or "the body"


def as_kept(body: Any) -> Any:
    """A JSON body the store keeps, decoded. ValueError when the cleaning would change it: this code keeps none such (one kept
    before the cleaning may be), so it is not what is kept. Every kept reader refuses a body that does not decode, and so this one:
    it is not shown, and its source is read again."""
    data = json.loads(body)
    if changed_at(data) is not None:
        raise ValueError("a kept body the cleaning would change")
    return data


def undecodable_at(raw: bytes) -> Optional[str]:
    """Where a posted body holds bytes that are not UTF-8, as the words of a refusal ("the text at suites[0].title", or "the body"
    when it is not JSON either); None when it decodes as it was sent. A post is kept only as it was sent, so it is never decoded
    with a replacement character."""
    try:
        raw.decode("utf-8")
        return None
    except UnicodeDecodeError:
        pass
    try:
        where = changed_at(json.loads(raw.decode("utf-8", "surrogateescape")))        # each bad byte a half: `changed_at` finds it
    except (ValueError, RecursionError):
        where = None
    return "the text at %s" % where if where else "the body"


def _changed(value: Any) -> Optional[List[str]]:
    """The path to the first change, its segments last first (built only once one is found), or None."""
    if isinstance(value, str):
        return [] if text(value) != value else None
    if isinstance(value, list):
        for index, one in enumerate(value):
            found = _changed(one)
            if found is not None:
                return found + ["[%d]" % index]
    elif isinstance(value, dict):
        for key, one in value.items():
            found = [] if text(key) != key else _changed(one)
            if found is not None:
                return found + ["." + (text(key) if len(key) <= KEY_SHOWN else text(key[:KEY_SHOWN]) + "...")]
    return None


# W-J11: the longest identifier `usable_id` takes, checked before any character is read (a 3 MB one cost about 1.6 s of CPU in the
# scan). The board's ids are UUIDs (36 characters) and its identifiers a prefix and a number; a git host's branch name is a ref, each
# of whose parts a host keeps as a file name (255 bytes on common file systems). 1000 refuses none of these.
ID_LONGEST = 1000


def usable_id(value: Any) -> bool:
    """Whether an identifier an address is built from (a ticket id or identifier, a branch) may be used as it was sent: non-empty
    text of at most ID_LONGEST characters that the cleaning would not change, with no outer whitespace and no control character, and
    not `.` or `..`. The length is checked first: a longer one is refused without a character of it being read."""
    return (isinstance(value, str) and value != "" and len(value) <= ID_LONGEST and value.strip() == value and value not in _DOT_NAMES
            and text(value) == value and not any(unicodedata.category(one) == "Cc" for one in value))


# Another ticket's identifier as a board writes one (a prefix, a dash, a number), and nothing else: no markup, no address, no length.
_TICKET_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]{0,15}-[0-9]{1,9}")


# The number of a ticket's own identifier, after its board's prefix and a dash: ASCII digits.
_TICKET_NUMBER = re.compile(r"[0-9]{1,9}")


def is_ticket_name(value: Any, prefix: Any) -> bool:
    """W-J7 (ruled 2026-12-10): whether a ticket's own identifier, as a list row sends it, is a ticket name of the board registered with
    `prefix`: exactly that prefix, a dash and 1 to 9 digits (no outer whitespace). Every list refuses a row whose identifier is not, and
    counts it as unreadable. Within the shape two identifiers never share a section key (view.key_of), as `<PREFIX>-1.2` and
    `<PREFIX>-1-2` would. The prefix is the registered one whatever it holds (the registry takes any non-empty text), so no project's
    own tickets are refused by a shape its prefix does not have."""
    return (isinstance(value, str) and isinstance(prefix, str) and prefix != "" and value.startswith(prefix + "-")
            and _TICKET_NUMBER.fullmatch(value[len(prefix) + 1:]) is not None)


def ticket_name(value: Any) -> str:
    """The identifier the board gives for ANOTHER ticket than the one a row is of (a blocker), to be said in a sentence and kept on a
    record: as it was sent when it reads as a ticket's identifier, else "" and the caller says "a ticket". A sentence of the service's
    has its bare addresses made pressable (text.addresses), so nothing else from the board is put in one."""
    return value.strip() if isinstance(value, str) and _TICKET_NAME.fullmatch(value.strip()) else ""


# A number as this service writes it: ASCII digits, no sign, no leading zero. Not str.isdigit, which takes "²" and "٠".
_WHOLE = re.compile(r"0|[1-9][0-9]*")
# SQLite's largest row id: the most a row's number from a form or an address may be.
MAX_ID = 2 ** 63 - 1


def whole_number(raw: Any, low: int, high: int) -> Optional[int]:
    """The one reader of a number from a form or an address (README "Text from outside"): `raw` read when it is
    ASCII digits with no sign and no leading zero, no longer than `high` is written, and from `low` to `high`; None for anything
    else, which each caller refuses in words."""
    if not isinstance(raw, str) or len(raw) > len(str(high)) or not _WHOLE.fullmatch(raw):
        return None
    number = int(raw)
    return number if low <= number <= high else None
