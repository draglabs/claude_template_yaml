"""An app's status: what is deployed in one environment, as one fixed shape.

The shape is the specification's, in qa-service.md "What is running where". One status per app and
environment, from a GET of the app's status address or from the app's build posting it. The parsers
here decide and touch nothing; appsite_http.py asks.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import redact
from .answer import Answer
from .waiting import parse_time        # the one reader of board and app timestamps
from .wellformed import well_formed

DEV, PRODUCTION = "dev", "production"
ENVIRONMENTS = (DEV, PRODUCTION)
_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
# The longest piece of an outside answer repeated in a sentence.
_SHOWN = 60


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
    version: Optional[str] = None      # the release tag on production, null on dev
    flags: Tuple[Flag, ...] = ()       # dev only

    def to_json(self) -> str:
        data: Dict[str, Any] = dict(self.__dict__)
        data["flags"] = [{"name": f.name, "ticket": f.ticket, "added": f.added.isoformat()} for f in self.flags]
        return json.dumps(data)

    @classmethod
    def from_json(cls, text: Any) -> Optional["Status"]:
        """A kept status, or None when what is kept is not one: a kept body is never trusted to be whole, nor well-formed (a status
        kept before W-H14 may hold half of a character)."""
        try:
            data = well_formed(json.loads(text))
            return cls(app=data["app"], environment=data["environment"], commit=data["commit"],
                       committed_at=data["committed_at"], deployed_at=data["deployed_at"], version=data["version"],
                       flags=tuple(Flag(f["name"], f["ticket"], date.fromisoformat(f["added"])) for f in data["flags"]))
        except (ValueError, RecursionError, TypeError, KeyError):
            return None


class AppSite:
    def status(self, app: str, environment: str) -> Answer[Status]:
        """Asks the app at its status address for `environment`. One sentence when it cannot."""
        raise NotImplementedError


def _shown(value: Any, secrets: Sequence[str]) -> str:
    return redact.shorten(value if isinstance(value, str) else repr(value), secrets, _SHOWN)


def _flags(entries: Any, subject: str) -> Answer[Tuple[Flag, ...]]:
    """One entry that is not whole fails the list: a list with a flag missing would say nothing is behind it."""
    if not isinstance(entries, list):
        return Answer(problem="the flags in %s are not a list" % subject)
    found: List[Flag] = []
    for entry in entries:
        try:
            name, ticket, added = entry["name"], entry["ticket"], entry["added"]
            if not (isinstance(name, str) and name.strip() and isinstance(ticket, str) and isinstance(added, str)):
                raise ValueError
            found.append(Flag(name.strip(), ticket.strip(), date.fromisoformat(added)))
        except (KeyError, TypeError, ValueError):
            return Answer(problem="a flag in %s is without a name, a ticket and a date" % subject)
    return Answer(value=tuple(found))


def parse_status(text: str, app: Optional[str], environment: Optional[str], subject: str = "its answer", *, secrets: Sequence[str]) -> Answer[Status]:
    """The status, checked against the fixed shape. `subject` names what is read in a fault ("its answer", "the post").

    `app` and `environment`, when given, are what was asked: an answer that names another is a fault, not a
    status. A posted status gives neither: the caller checks the names against the registration. `secrets` are every secret of the
    project: what an answer repeats is redacted before it is cut and quoted. The whole body is made well-formed first (wellformed.py)."""
    try:
        data = well_formed(json.loads(text))
    except (ValueError, RecursionError):
        return Answer(problem="%s was not JSON" % subject)
    if not isinstance(data, dict):
        return Answer(problem="%s was not a JSON object" % subject)
    named_app, named_env = data.get("app"), data.get("environment")
    if not isinstance(named_app, str) or not named_app.strip():
        return Answer(problem="%s did not name the app" % subject)
    if named_env not in ENVIRONMENTS:
        return Answer(problem="%s did not name an environment (dev or production), it said %s" % (subject, _shown(named_env, secrets)))
    if app is not None and named_app != app:
        return Answer(problem="%s is for another app: it said %s, not %s" % (subject, _shown(named_app, secrets), app))
    if environment is not None and named_env != environment:
        return Answer(problem="%s is for another environment: it said %s, not %s" % (subject, named_env, environment))
    commit = data.get("commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return Answer(problem="%s did not carry a full commit" % subject)
    for key in ("committed_at", "deployed_at"):
        if parse_time(data.get(key)) is None:
            return Answer(problem="%s did not carry %s as a time" % (subject, key))
    version, flags = data.get("version"), data.get("flags")
    if named_env == DEV:
        if version is not None:
            return Answer(problem="%s carried a version for dev, where it is null" % subject)
        found = _flags(flags, subject)
        if not found.ok:
            return Answer(problem=found.problem)
        kept_flags = found.value
    else:
        if not isinstance(version, str) or not version.strip():
            return Answer(problem="%s did not carry the release version for production" % subject)
        if flags is not None:
            return Answer(problem="%s carried flags for production, where they are on dev only" % subject)
        kept_flags = ()
    return Answer(value=Status(app=named_app, environment=named_env, commit=commit,
                               committed_at=data["committed_at"], deployed_at=data["deployed_at"],
                               version=version.strip() if isinstance(version, str) else None, flags=kept_flags))
