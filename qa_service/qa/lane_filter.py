"""W-J23: a lane's tags are its filter (the spec, §"The board"), behind the switch `lane-tag-filter`. Decides only: no request, no file,
no clock.

- **The buttons.** The head of each lane lists the tags its cards carry (a card's drawn tags, `lanes_page` card["tags"]), each with how
  many cards there carry it, and `no tag` where a card there carries none; each is a button, on or off. A lane with no card lists none.
- **What a choice shows.** None on: every card. One or more on: the cards carrying any of them (`no tag`: a card with none). The others
  are drawn `hidden`, in their place: no card moves, and the page's script sees the same cards it saw (what it says arrived or left).
  The lane's head then says how many of how many. A lane's filter narrows that lane only: the board's head, the tabs and every other
  lane are as they were.
- **The choice is the page's, by lane.** It is kept in the address (`tags=`, PARAM), one entry per lane, and holds for that lane on
  every tab; a tab whose lane carries none of the chosen tags shows that lane whole. What the address asks for is only compared with the
  tags the lanes carry now (`chosen`): an unknown lane or tag is ignored, never an error, and a tag that left every tab's lane drops out
  of the choice, and out of the address at the next change (each button's address is written from the choice as it is now).
- **Written short and readable:** `in_review:fdr_qa_1,fdr_qa_2;blocked:~`, lanes by their status, `~` for `no tag`. A tag is written as
  it is when it is letters, digits, `_`, `.` and `-`, else each other character as %XX of its UTF-8 (so `~`, `,`, `:`, `;` and `%` in a
  tag never read as the address's own marks); the address quotes the whole once more (tabs.address).
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Set
from urllib.parse import unquote

from .lanes import LANES

SWITCH = "lane-tag-filter"
PARAM = "tags"
NO_TAG = ""                  # a card with no tag: never a tag's name (a tag with no name is not kept, lanes._labels)
NO_TAG_TOKEN = "~"
NO_TAG_WORDS = "no tag"
# The most characters of the address's value read: past it, nothing is chosen (a real choice is far shorter).
MAX_ASKED = 8192
_PLAIN = re.compile(r"[A-Za-z0-9_.-]")

Choice = Dict[str, FrozenSet[str]]


def _token(tag: str) -> str:
    if tag == NO_TAG:
        return NO_TAG_TOKEN
    return "".join(one if _PLAIN.fullmatch(one) else "".join("%%%02X" % byte for byte in one.encode("utf-8")) for one in tag)


def _tag(token: str) -> str:
    return NO_TAG if token == NO_TAG_TOKEN else unquote(token, errors="strict") if "%" in token else token


def _order(tags: Iterable[str]) -> List[str]:
    """Tags by name, `no tag` last."""
    return sorted(tags, key=lambda one: (one == NO_TAG, one.casefold(), one))


def encode(choice: Mapping[str, Iterable[str]]) -> str:
    """The address's value for a choice: its lanes in the board's order, each lane's tags by name; "" for none."""
    return ";".join("%s:%s" % (lane, ",".join(_token(one) for one in _order(choice[lane]))) for lane in LANES if choice.get(lane))


def parse(raw: Any) -> Choice:
    """What an address asks for: lane -> its tags, of the lanes the board has; anything else in it is left out."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_ASKED:
        return {}
    found: Dict[str, Set[str]] = {}
    for part in raw.split(";"):
        lane, colon, rest = part.partition(":")
        if not colon or lane not in LANES:
            continue
        for token in rest.split(","):
            if not token:
                continue
            try:
                found.setdefault(lane, set()).add(_tag(token))
            except UnicodeDecodeError:
                continue            # no tag is named so: it is compared with none
    return {lane: frozenset(tags) for lane, tags in found.items() if tags}


def _of(card: Mapping[str, Any]) -> List[str]:
    return list(card["tags"]) or [NO_TAG]


def carried(boards: Iterable[Mapping[str, Any]]) -> Dict[str, Set[str]]:
    """Lane -> every tag a card carries in it, on any of the boards (`no tag` for a card with none)."""
    found: Dict[str, Set[str]] = {}
    for board in boards:
        for lane in board["lanes"]:
            for card in lane["cards"]:
                found.setdefault(lane["lane"], set()).update(_of(card))
    return found


def chosen(asked: Mapping[str, FrozenSet[str]], present: Mapping[str, Set[str]]) -> Choice:
    """The choice that holds: of what was asked, the tags the lanes carry now."""
    found = {lane: frozenset(tags & present.get(lane, set())) for lane, tags in asked.items()}
    return {lane: tags for lane, tags in found.items() if tags}


def _switched(choice: Choice, lane: str, tag: str) -> Choice:
    found = dict(choice)
    found[lane] = frozenset(choice.get(lane, frozenset()) ^ {tag})
    return found


def narrow(board: Mapping[str, Any], choice: Choice) -> Dict[str, Any]:
    """The board drawn with the choice: each lane with cards has its buttons (`filter`), and the cards it does not show are marked
    `hidden`; `tag_filter` is the choice as the address writes it (part of the board's print, so the page's version moves with it).
    The board handed in is not changed."""
    drawn = []
    for lane in board["lanes"]:
        cards = lane["cards"]
        if not cards:
            drawn.append(lane)
            continue
        counts = Counter(tag for card in cards for tag in _of(card))
        on = choice.get(lane["lane"], frozenset()) & set(counts)
        shown = [card if not on or on & set(_of(card)) else dict(card, hidden=True) for card in cards]
        buttons = [{"tag": tag, "token": _token(tag), "words": tag or NO_TAG_WORDS, "count": counts[tag], "on": tag in on,
                    "value": encode(_switched(choice, lane["lane"], tag))} for tag in _order(counts)]
        drawn.append(dict(lane, cards=shown, filter={"buttons": buttons, "on": bool(on),
                                                     "shown": sum(1 for card in shown if not card.get("hidden"))}))
    return dict(board, lanes=drawn, tag_filter=encode(choice))
