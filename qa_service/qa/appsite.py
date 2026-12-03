"""An app's dev site: what is deployed and what is behind a flag, as one status.

One read per app and environment. The real side, appsite_http.py, is a stand-in that W-B4 replaces
with a single status address; the view only ever asks `status`. The parsers here decide and touch nothing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, List, Optional, Tuple

from .answer import Answer

_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


@dataclass(frozen=True)
class Flag:
    name: str
    ticket: str
    added: date


@dataclass(frozen=True)
class Status:
    app: str
    environment: str
    commit: str                        # the full sha
    committed_at: Optional[str] = None
    deployed_at: Optional[str] = None
    version: Optional[str] = None      # null on dev
    flags: Tuple[Flag, ...] = ()       # dev only


class AppSite:
    def status(self, app: str, environment: str) -> Answer[Status]:
        raise NotImplementedError


def parse_version(text: str) -> Answer[str]:
    """`{"commit": "<full sha>"}`."""
    try:
        data = json.loads(text)
    except ValueError:
        return Answer(problem="its version answer was not JSON")
    commit = data.get("commit") if isinstance(data, dict) else None
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return Answer(problem="its version answer did not carry a full commit")
    return Answer(value=commit)


def parse_flags(text: str) -> Answer[Tuple[Flag, ...]]:
    """`{"flags": [{"name", "ticket", "added"}]}`. One entry that is not whole fails the list: a
    list with a flag missing would say nothing is behind it."""
    try:
        data = json.loads(text)
    except ValueError:
        return Answer(problem="its flags answer was not JSON")
    entries = data.get("flags") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return Answer(problem="its flags answer did not carry a list of flags")
    found: List[Flag] = []
    for entry in entries:
        try:
            name, ticket, added = entry["name"], entry["ticket"], entry["added"]
            if not (isinstance(name, str) and name.strip() and isinstance(ticket, str) and isinstance(added, str)):
                raise ValueError
            found.append(Flag(name.strip(), ticket.strip(), date.fromisoformat(added)))
        except (KeyError, TypeError, ValueError):
            return Answer(problem="its flags answer has an entry without a name, a ticket and a date")
    return Answer(value=tuple(found))
