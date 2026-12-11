"""The settings page as plain data: what to show, built from what a project holds.

Decides only. A secret leaves here as "set or not set", when it last changed and who changed it, and never
as a value: nothing in what this module returns holds a secret. The caller passes the clock's reading.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import releases as release_rules, settings_rules as rules
from . import chat, signin
from .registry import Registration, Secrets
from .store import ChangeRow

RECORD_ROWS = 50
BLANK_LINK_ROWS = 1


def when_text(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


@dataclass(frozen=True)
class SecretRow:
    key: str                # the kind, as a form names it
    label: str
    subject: str            # the app or webhook secret it belongs to; "" for one per project
    heading: str            # label and subject as shown
    is_set: bool
    changed: str            # when it last changed on this page, "" when never
    who: str
    tried: str
    generated: bool


def _row(kind: rules.SecretKind, subject: str, value: Optional[str], last: Mapping[str, Tuple[float, str]]) -> SecretRow:
    at_who = last.get(rules.mark_name(kind, subject))
    return SecretRow(kind.key, kind.label, subject, kind.label + (" for " + subject if subject else ""), bool(value),
                     when_text(at_who[0]) if at_who else "", at_who[1] if at_who else "", kind.tried, kind.generated)


def secret_rows(registration: Registration, secrets: Secrets, last: Mapping[str, Tuple[float, str]]) -> Dict[str, List[SecretRow]]:
    """One row per secret, grouped by where the page lists them; each is a flag and two words, never the value."""
    return {
        "project": [_row(rules.kind_of("board_key"), "", secrets.board_key, last),
                    _row(rules.kind_of("app_token"), "", secrets.app_token, last),
                    _row(rules.kind_of("harness_token"), "", secrets.harness_token, last)],
        "repos": [_row(rules.kind_of("repo_token"), repo.name, secrets.repo_tokens.get(repo.name), last) for repo in registration.repos],
        "release": [_row(rules.kind_of("release_token"), repo.name, secrets.release_tokens.get(repo.name), last) for repo in registration.repos],
        "webhooks": [_row(rules.kind_of("webhook_secret"), name, value, last) for name, value in sorted(secrets.webhook_secrets.items())],
    }


def _release_rows(registration: Registration) -> List[Dict[str, Any]]:
    """A row for each release, and one blank row to add another: the form the page draws."""
    rows = [{"index": i, "name": one.name, "repo": one.repo, "tag_form": one.tag_form, "recipe": one.recipe, "flags": one.flags,
             "unsettled": {name: name in one.unsettled for name in release_rules.UNSETTLED}, "removable": True}
            for i, one in enumerate(release_rules.parse(registration.releases, [repo.name for repo in registration.repos], "the registration"))]
    rows.append({"index": len(rows), "name": "", "repo": "", "tag_form": "", "recipe": release_rules.RECIPE_TAG, "flags": True,
                 "unsettled": {name: False for name in release_rules.UNSETTLED}, "removable": False})
    return rows


def follows_words(seconds: float) -> str:
    """How soon the view follows a switch: the lists' floor (fresh.lists_floor_s), which a switch changed lifts once a floor (W-J8)."""
    number = "%d" % seconds if float(seconds).is_integer() else "%g" % round(seconds, 1)
    span = number + (" second" if number == "1" else " seconds")
    return ("The view follows a switch within %s: reload it to see the change. A switch turned off and on again inside that time "
            "can take up to %s more to show." % (span, span))


def build(registration: Registration, secrets: Secrets, users: Sequence[str], last: Mapping[str, Tuple[float, str]],
          changes: Sequence[ChangeRow]) -> Dict[str, Any]:
    can_sign_in = set(users)
    rows = secret_rows(registration, secrets, last)
    links = [{"index": i, "label": link.label, "url": link.url, "removable": True} for i, link in enumerate(registration.links)]
    links += [{"index": len(links) + n, "label": "", "url": "", "removable": False} for n in range(BLANK_LINK_ROWS)]
    return {
        "min_password": signin.MIN_PASSWORD_LENGTH,
        "hosts": {"qa": registration.qa_host, "release": registration.qa_host + "/release"},
        "company": registration.board.company,
        "dev_origins": list(registration.dev_origins),
        "secrets": rows,
        "kinds": [{"label": kind.label, "tried": kind.tried} for kind in rules.KINDS],
        "apps": [{"name": repo.name, "git_project": repo.git_project, "board_project": repo.board_project,
                  "dev_status_url": repo.dev_status_url or "", "prod_status_url": repo.prod_status_url or "",
                  "token": next(row for row in rows["repos"] if row.subject == repo.name)}
                 for repo in registration.repos],
        "board": {"base_url": registration.board.base_url, "ticket_prefix": registration.board.ticket_prefix,
                  "planning_project": registration.board.planning_project},
        "git_api_url": registration.git_api_url,
        "harness_webhook": registration.harness_webhook or "",
        "links": links,
        "releases": _release_rows(registration),
        "release_apps": [repo.name for repo in registration.repos],
        "unsettled_names": [{"name": name, "words": words} for name, words in release_rules.UNSETTLED.items()],
        "release_tokens_set": sorted(name for name in secrets.release_tokens),
        "look": json.dumps(registration.look, indent=2) if registration.look is not None else "",
        "users": [{"name": name, "presser": name in registration.pressers} for name in sorted(users)],
        "pressers": [{"name": name, "can_sign_in": name in can_sign_in} for name in registration.pressers],
        "record": [{"when": when_text(row.at), "who": row.username, "what": row.what} for row in changes[:RECORD_ROWS]],
    }


def chat_part(secrets: Secrets, last: Mapping[str, Tuple[float, str]], ceiling: int, used: int, rows: Sequence[Any]) -> Dict[str, Any]:
    """The board chat's part of the page (W-H5): the key as set or not (never its value), the
    daily ceiling, today's count, and the latest messages as counts (who, when, how it ended, tokens): no text is kept to show."""
    return {"key": _row(rules.kind_of("chat_key"), "", secrets.chat_key, last), "ceiling": ceiling, "used": used,
            "max": chat.DAILY_CEILING_MAX,
            "rows": [{"when": when_text(row.at), "who": row.username, "ending": row.ending, "tokens_in": row.input_tokens,
                      "tokens_out": row.output_tokens, "cache_read": row.cache_read, "cache_write": row.cache_write} for row in rows]}
