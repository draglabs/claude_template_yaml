"""The release decision: given the facts already read, the one tag to create, or the one sentence that says why not.

Decides only: no request, no file, no clock. Every check is here and nowhere else, so the page and the press cannot
disagree. A fact the reads could not give is None, and is a refusal: nothing is guessed on the way to a production deploy.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence, Tuple

from . import releases
from .releases import Release

TAG, REFUSE, CONFIRM = "tag", "refuse", "confirm"
COMMENT_MAX = 2000
NOTHING_SENT = " Nothing was sent."


@dataclass(frozen=True)
class Facts:
    release: Release
    has_token: bool
    dev_commit: Optional[str]                         # what dev runs now, from a CURRENT status; None when not known
    page_commit: str                                  # the commit the page the press came from was drawn for
    on_main: Optional[bool]                           # whether dev_commit is reachable from main; None when not read
    tags: Optional[Sequence[Tuple[str, str]]]         # (name, commit) of every tag of the repo; None when not read
    named_tag: Optional[Tuple[str, str]]              # the tag of the asked name if there is one; read by name
    asked_version: str
    in_flight: str                                    # words about a release of this tab in flight; "" when none
    unsettled: Sequence[Tuple[str, str]]              # (name, sentence) of what is unsettled now (unsettled_now)
    confirmed: bool
    comment: str
    approver: str
    failed_reads: Sequence[str] = ()                  # reads the press made that did not give a value: each refuses, by name
    confirmed_names: Sequence[str] = ()               # the unsettled things he was shown and confirmed: a thing not among them asks again


@dataclass(frozen=True)
class TagPlan:
    name: str
    commit: str
    message: str


@dataclass(frozen=True)
class Decision:
    verdict: str
    sentence: str = ""
    tag: Optional[TagPlan] = None
    version: Optional[releases.Version] = None
    overridden: Tuple[str, ...] = ()
    unsettled: Tuple[Tuple[str, str], ...] = ()


def message_of(comment: str, approver: str) -> str:
    """The tag's message: the release comment, then who approved it and where."""
    return "%s\n\nApproved by %s in the QA service." % (comment.strip(), approver)


def clean_comment(raw: Any) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip() if isinstance(raw, str) else ""


def _refuse(sentence: str, version=None) -> Decision:
    return Decision(REFUSE, sentence + "." + NOTHING_SENT, version=version)


def unsettled_now(release: Release, run: Optional[Mapping[str, int]], dev_commit: Optional[str],
                  head: Optional[str], posted_age: Optional[float] = None) -> Tuple[Tuple[str, str], ...]:
    """What is unsettled about this build, drawn from the tab's own set. `run` is the latest harness run for the commit
    ({"failed": n, "skipped": n}) or None when there is none. A head that was not read says nothing about dev being behind."""
    found = []
    if releases.NO_HARNESS_RESULT in release.unsettled and run is None:
        found.append((releases.NO_HARNESS_RESULT, "There is no harness result for this commit, so nothing is known to have been tested on it."))
    if releases.HARNESS_NOT_PASSED in release.unsettled and run is not None and (run["failed"] or run["skipped"]):
        found.append((releases.HARNESS_NOT_PASSED, "The harness result for this commit has %d failed and %d skipped." % (run["failed"], run["skipped"])))
    if releases.DEV_BEHIND_MAIN in release.unsettled and head and dev_commit and head != dev_commit:
        found.append((releases.DEV_BEHIND_MAIN, "What dev runs is not main's head."))
    if posted_age is not None and posted_age > releases.STALE_POST_S:
        days = int(posted_age // 86400)
        found.append((releases.DEV_STATUS_OLD, "The dev status was posted %d day%s ago and this app cannot be asked." % (days, "" if days == 1 else "s")))
    return tuple(found)


def decide(facts: Facts) -> Decision:
    release = facts.release
    if facts.in_flight:
        return _refuse("A release of this tab is still on its way (%s), so another cannot be started" % facts.in_flight)
    if not facts.has_token:
        return _refuse("No release token is set for this app, so this service cannot create its release tag")
    if facts.dev_commit is None:
        return _refuse("What dev runs now is not known (dev's present commit is not known), so there is no commit to release")
    if facts.page_commit != facts.dev_commit:
        return _refuse("Dev has moved since this page was drawn. Reload to see what a press would ship now")
    failures = list(facts.failed_reads) + (["whether the commit is on main"] if facts.on_main is None else []) + \
        (["the tags"] if facts.tags is None else [])
    if failures:
        return _refuse("The git host could not be read just now (%s), so nothing can be checked" % ", ".join(failures))
    if not facts.on_main:
        return _refuse("The commit dev runs is not on main, so it is not a thing this repo releases")
    version = releases.parse_version(facts.asked_version)
    if version is None:
        return _refuse("%s is not a version: it is three numbers, like 1.4.2, with no leading zeros" % (facts.asked_version.strip() or "An empty version"))
    name = releases.tag_name(release.tag_form, version)
    if facts.named_tag is not None or any(tag == name for tag, _ in facts.tags):
        return _refuse("A tag named %s already exists, so it is not made again" % name, version)
    last = releases.highest(release.tag_form, [name for name, _ in facts.tags])
    allowed = releases.next_versions(last)
    if version not in allowed:
        words = " or ".join(releases.version_text(one) for one in allowed)
        after = "After %s the next release is %s" % (releases.tag_name(release.tag_form, last), words) if last else \
            "The first release is %s" % words
        return _refuse("%s is not the next release of this tab. %s" % (releases.version_text(version), after))
    for tag, commit in facts.tags:
        if commit == facts.dev_commit and release.version_of(tag) is not None:
            return _refuse("This commit is already released as %s, so %s would be a second release of one build" % (tag, name), version)
    comment = clean_comment(facts.comment)
    if not comment or len(comment) > COMMENT_MAX:
        return _refuse("The release comment must be text of 1 to %d characters, because it is the tag's message" % COMMENT_MAX, version)
    plan = TagPlan(name, facts.dev_commit, message_of(comment, facts.approver))
    found = tuple(facts.unsettled)
    if found and not (facts.confirmed and all(one in facts.confirmed_names for one, _ in found)):
        listed = "; ".join(sentence.rstrip(".") for _, sentence in found)
        return Decision(CONFIRM, "Something is unsettled: %s. Confirm to release %s anyway." % (listed, name), version=version, unsettled=found)
    return Decision(TAG, tag=plan, version=version, overridden=tuple(one for one, _ in found), unsettled=found)
