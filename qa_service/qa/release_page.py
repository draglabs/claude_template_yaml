"""The Release Manager's page as plain data: a tab for each release, drawn from what the service keeps.

Decides only: no request, no file, no clock. It never waits for a read: the refresh behind the page keeps the facts up to date.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from . import accepted, release_decision as decision, release_follow as follow, releases, statuses, statuspage
from .appsite import DEV, PRODUCTION
from .board import issue_url
from .hostlink import own_link
from .release_read import Facts
from .view import when_words
from .waiting import how_long, parse_time, snapshot_of

if TYPE_CHECKING:
    from .registry import Registration
    from .store import KeptList, ReleaseRow, StatusRow

RECORD_ROWS = 10
SHIPS_OFF, SHIPS_LIVE = "ships switched off", "ships live"
NO_FLAGS = ("This target has no feature flags: work that is not accepted yet goes live with this release, "
            "and everything waiting below ships live.")
WITH_FLAGS = "Work behind a flag still on dev ships switched off; waiting work with no flag ships live."
NO_TOKEN = "No release token is set for this app, so this service cannot create its release tag. There is no button."
NO_DEV = "What dev runs is not known now, so there is nothing to release. There is no button."
WAITING_NEVER_BLOCKS = "Tickets still waiting for you never block a release."
UNPROTECTED = ("The tags of this form are not protected on the git host: the git host is not restricting who can create a release tag. "
               "This changes nothing here; it is the project's to set up.")
PROTECTED = "The git host protects this tab's release tags."
LIVE_STATES = (follow.LIVE, follow.FAILED, follow.NOT_KNOWN)
# The key a sentence is kept under when it belongs to no tab (a press naming a tab that is not there): drawn at the top of the page.
TOP_KEY = "release-top"
# The comment a tab arrives with when no ticket gives it lines.
DEFAULT_COMMENT = "Release %s."


def follow_version(comment: str, offered_tag: str, asked_tag: str) -> str:
    """The comment on the confirmation page: the default comment names the tag the page offered, so when the version he asked for is
    another it names that one, unless he edited the comment. Done where the page is drawn again; the default is not rebuilt by script."""
    if offered_tag and asked_tag and comment.strip() == DEFAULT_COMMENT % offered_tag:
        return DEFAULT_COMMENT % asked_tag
    return comment


def key_of(name: str) -> str:
    return "r-" + re.sub(r"[^A-Za-z0-9_-]", "-", name)


def _short(sha: Optional[str]) -> str:
    return sha[:7] if sha else ""


def _meaning(release: releases.Release, identifier: str, flag_tickets: Optional[set]) -> str:
    if not release.flags:
        return SHIPS_LIVE
    if flag_tickets is None:
        return SHIPS_OFF        # dev's flag list is not known now: the boolean decides
    return SHIPS_OFF if identifier in flag_tickets else SHIPS_LIVE


def _row(row: "ReleaseRow", now: float, api_url: str = "") -> Dict[str, Any]:
    return {"id": row.id, "at": row.approved_at, "recheck": row.state in (follow.UNCONFIRMED, follow.SENDING), "who": row.username, "version": row.version, "tag": row.tag_name, "commit": _short(row.commit),
            "when": when_words(row.approved_at), "state": row.state.replace("_", " "), "reason": row.reason, "url": own_link(row.pipeline_url, api_url),
            "overrode": row.overridden, "unsettled": row.unsettled}


def _tab(registration: "Registration", release: releases.Release, has_token: bool, kept: Optional["KeptList"], rows: Mapping[Any, "StatusRow"],
         snapshot, kept_accepted: Optional["KeptList"], run: Optional[Mapping[str, int]], approvals: List["ReleaseRow"], now: float,
         said: str, may_press: bool) -> Dict[str, Any]:
    repo = next(one for one in registration.repos if one.name == release.repo)
    dev, live = statuses.for_repo(repo, DEV, rows), statuses.for_repo(repo, PRODUCTION, rows)
    dev_commit = dev.status.commit if dev.current and dev.status is not None else ""
    facts = Facts.from_json(kept.body) if kept and kept.body else None
    read_for_dev = facts is not None and facts.dev == dev_commit
    last = facts.last(release.tag_form) if facts and facts.tags is not None else None
    highest = releases.highest(release.tag_form, [t.name for t in facts.tags]) if facts and facts.tags is not None else None
    version = releases.version_text(releases.next_versions(highest)[0]) if facts and facts.tags is not None else ""
    tag = release.tag_name(releases.parse_version(version)) if version else ""
    # the tickets: accepted since the last release (the status page's rule) and the ones still waiting for the stakeholder
    board = registration.board
    found = statuspage._kept_accepted(kept_accepted)
    deployed = parse_time(live.status.deployed_at) if live.status is not None else None
    since = accepted.waiting_for_release(found, repo.board_project, deployed)[0] if found is not None else None
    flag_tickets = {flag.ticket for flag in dev.status.flags} if dev.current and dev.status is not None else None
    shipped = [{"identifier": one.identifier, "title": one.title, "url": issue_url(board.base_url, board.ticket_prefix, one.identifier)}
               for one in (since or [])]
    waiting = []
    for ticket in (snapshot.tickets if snapshot is not None and not snapshot.refusal else ()):
        if ticket.project == repo.board_project and not ticket.is_start:       # W-J1: a ticket in the Backlog has nothing to ship
            waiting.append({"identifier": ticket.identifier, "title": ticket.title, "meaning": _meaning(release, ticket.identifier, flag_tickets),
                            "url": issue_url(board.base_url, board.ticket_prefix, ticket.identifier)})
    comment = "\n".join(["- %s: %s" % (one["identifier"], one["title"]) for one in shipped] +
                        ["- %s: %s (%s)" % (one["identifier"], one["title"], SHIPS_OFF) for one in waiting if one["meaning"] == SHIPS_OFF]) \
        or DEFAULT_COMMENT % (tag or "of %s" % release.name)
    flying = next((one for one in approvals if one.state in follow.IN_FLIGHT), None)
    finished = next((one for one in approvals if one.state in LIVE_STATES), None)
    by_post = dev.state == statuses.POSTED and not repo.dev_status_url
    unsettled = decision.unsettled_now(release, run, dev_commit or None, facts.head if read_for_dev and facts else None,
                                       now - dev.at if by_post and dev.at is not None else None)
    api = registration.git_api_url
    released = None
    if finished is not None and flying is None and finished.state in (follow.FAILED, follow.NOT_KNOWN, follow.LIVE) and dev_commit and finished.commit == dev_commit:
        # The same commit cannot be released twice, so a button here could only be refused: it says what to do instead.
        released = {"tag": finished.tag_name, "state": finished.state.replace("_", " ")}
    if not may_press:
        button = "no press"
    elif flying is not None:
        button = "in flight"
    elif not has_token:
        button = "no token"
    elif not dev_commit:
        button = "no dev"
    elif released:
        button = "released"
    else:
        button = "ready"
    problems = list(facts.problems) if facts else []
    if kept and kept.problem:
        problems.append("The latest read failed %s ago: %s" % (how_long(now - kept.tried_at), kept.problem) if kept.tried_at is not None else kept.problem)
    protected = ""
    if last is not None and last.protected is not None:
        protected = PROTECTED if last.protected else UNPROTECTED
    return {
        "name": release.name, "key": key_of(release.name), "repo": repo.name, "tag_form": release.tag_form, "flags": release.flags,
        "flags_words": WITH_FLAGS if release.flags else NO_FLAGS,
        "live": statuspage._env(PRODUCTION, live, repo.name, now), "dev": statuspage._env(DEV, dev, repo.name, now),
        "commit": dev_commit, "short": _short(dev_commit),
        "read": ("Read %s ago." % how_long(now - kept.read_at)) if kept and kept.read_at is not None else "Not read yet: the git host is asked behind this page.",
        "problems": problems,
        "on_main": (None if not read_for_dev or facts is None else facts.on_main),
        "behind": (facts.behind if read_for_dev and facts else None), "since": (facts.since if read_for_dev and facts else None),
        "head": _short(facts.head) if read_for_dev and facts and facts.head else "", "capped": bool(facts and facts.capped),
        "last": {"name": last.name, "commit": _short(last.commit)} if last else None, "protected": protected,
        "version": version, "tag": tag, "comment": comment,
        "tickets_known": found is not None, "shipped": shipped, "waiting": waiting, "waiting_note": WAITING_NEVER_BLOCKS,
        "unsettled": [{"name": n, "sentence": s} for n, s in unsettled],
        "button": button, "released": released, "no_token": NO_TOKEN, "no_dev": NO_DEV,
        "flying": _row(flying, now, api) if flying else None, "finished": _row(finished, now, api) if finished else None,
        "record": [_row(one, now, api) for one in approvals[:RECORD_ROWS]], "said": said, "confirm": None,
        "may_press": may_press, "by_post": by_post,
        "recheck": ("ready" if flying is not None and flying.state in (follow.UNCONFIRMED, follow.SENDING) and may_press
                    and now - flying.approved_at >= follow.RECHECK_AFTER_S else
                    "wait" if flying is not None and flying.state in (follow.UNCONFIRMED, follow.SENDING) and may_press else ""),
    }


def build(registration: "Registration", release_tokens: Mapping[str, str], kept: Mapping[str, "KeptList"], rows: Mapping[Any, "StatusRow"],
          kept_list: Optional["KeptList"], kept_accepted: Optional["KeptList"], runs: Mapping[str, Optional[Mapping[str, int]]],
          approvals: Mapping[str, List["ReleaseRow"]], said: Mapping[str, str], now: float, may_press: bool = True) -> Dict[str, Any]:
    """`runs` is each app's latest harness run for the commit dev runs ({"failed": n, "skipped": n}) or None; `approvals` each tab's
    approvals, newest first; `said` the sentence a press came back with, by tab key."""
    from .registry import releases_of
    snapshot = snapshot_of(kept_list.body if kept_list else None)
    tabs = []
    for release in releases_of(registration):
        tab = _tab(registration, release, bool(release_tokens.get(release.repo)), kept.get(release.name), rows, snapshot, kept_accepted,
                   runs.get(release.repo), approvals.get(release.name, []), now, said.get(key_of(release.name), ""), may_press)
        tabs.append(tab)
    return {"tabs": tabs, "top": said.get(TOP_KEY, ""), "qa_url": "https://%s/" % registration.qa_host,
            "following": any(tab["flying"] for tab in tabs)}
