"""A release in the registration, and the plain rules about its tag names and versions.

A release is one tab of the Release Manager: what it releases (a registered repo), the form of its tag, the one recipe
there is, what counts as unsettled for it and whether the thing has feature flags. Decides only: no request, no file, no clock.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .errors import ConfigError

# The framework's trunk. A registration that needs another name is a later item: there is no key for it.
MAIN = "main"
RECIPE_TAG = "tag"
RECIPES = (RECIPE_TAG,)

# What can count as unsettled for a tab. A fixed set: a name outside it is refused at registration.
HARNESS_NOT_PASSED, NO_HARNESS_RESULT, DEV_BEHIND_MAIN = "harness_not_passed", "no_harness_result", "dev_behind_main"
# Always unsettled for an app that cannot be asked (no dev status address) when what its build posted is older than this.
DEV_STATUS_OLD = "dev_status_old"
STALE_POST_S = 24 * 3600
UNSETTLED = {
    HARNESS_NOT_PASSED: "a harness suite failed or was skipped",
    NO_HARNESS_RESULT: "there is no harness result for the commit",
    DEV_BEHIND_MAIN: "dev is behind main",
}

KEYS = ("name", "repo", "tag_form", "recipe", "unsettled")
OPTIONAL_KEYS = ("flags",)
VERSION_SLOT = "{version}"
NAME_MAX, RELEASES_MAX = 60, 20
TAG_NAME_MAX = 200
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]*")
_NUMBER = r"(0|[1-9][0-9]{0,8})"
_VERSION = re.compile(r"%s\.%s\.%s" % (_NUMBER, _NUMBER, _NUMBER))
# What git itself refuses in a tag name, and a little more: a name that is shown, sent in a path and put in a message.
_BAD_TAG = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|@\{|//")

Version = Tuple[int, int, int]


@dataclass(frozen=True)
class Release:
    name: str
    repo: str
    tag_form: str
    recipe: str
    unsettled: Tuple[str, ...]
    flags: bool = True

    def tag_name(self, version: Version) -> str:
        return tag_name(self.tag_form, version)

    def version_of(self, tag: str) -> Optional[Version]:
        return version_of(self.tag_form, tag)


def version_text(version: Version) -> str:
    return "%d.%d.%d" % version


def parse_version(text: Any) -> Optional[Version]:
    """MAJOR.MINOR.PATCH as digits, no leading zeros, so two spellings never mean one version."""
    if not isinstance(text, str):
        return None
    found = _VERSION.fullmatch(text.strip() if text == text.strip() else "\0")
    return (int(found.group(1)), int(found.group(2)), int(found.group(3))) if found else None


def tag_name(form: str, version: Version) -> str:
    return form.replace(VERSION_SLOT, version_text(version))


def version_of(form: str, tag: str) -> Optional[Version]:
    """The version a tag of this form names; None for a tag that is not of the form or has a version this does not read."""
    prefix, _, suffix = form.partition(VERSION_SLOT)
    if not (tag.startswith(prefix) and tag.endswith(suffix)) or len(tag) < len(prefix) + len(suffix):
        return None
    return parse_version(tag[len(prefix):len(tag) - len(suffix)])


def tag_name_problem(name: str) -> str:
    """Why this cannot be a git tag name; "" when it can. Git's ref-name rules, for the name and for every path component."""
    if not name or len(name) > TAG_NAME_MAX:
        return "is empty or too long"
    if not name.isascii() or _BAD_TAG.search(name):
        return "has a space, a control or non-ASCII character, or one of ~ ^ : ? * [ \\ .. @{ //"
    if name[0] in "-/" or name.endswith(("/", ".")):
        return "starts with - or / or ends with / or ."
    for part in name.split("/"):
        if part.startswith(".") or part.endswith(".lock"):
            return "has a part that starts with . or ends with .lock"
    return ""


def form_problem(form: Any) -> str:
    if not isinstance(form, str) or form.count(VERSION_SLOT) != 1:
        return "must be text with exactly one %s" % VERSION_SLOT
    bad = tag_name_problem(tag_name(form, (1, 2, 3)))
    return "does not make a valid tag name: the name %s" % bad if bad else ""


def next_versions(last: Optional[Version]) -> Tuple[Version, ...]:
    """The versions a release after `last` may have: the next patch, the next minor, the next major. With none, 0.0.1."""
    if last is None:
        return ((0, 0, 1),)
    major, minor, patch = last
    return ((major, minor, patch + 1), (major, minor + 1, 0), (major + 1, 0, 0))


def ambiguous(first: str, second: str) -> bool:
    """Whether a tag made by one form would be read as a release by the other: then two tabs of one repo could confuse each other."""
    return version_of(second, tag_name(first, (1, 2, 3))) is not None or version_of(first, tag_name(second, (1, 2, 3))) is not None


def highest(form: str, tag_names: Sequence[str]) -> Optional[Version]:
    found = [version for version in (version_of(form, name) for name in tag_names) if version is not None]
    return max(found) if found else None


def parse(value: Any, repo_names: Sequence[str], where: str) -> List[Release]:
    """The validated releases. An error names the key and quotes no value of a secret (there is none here)."""
    if not isinstance(value, list) or len(value) > RELEASES_MAX:
        raise ConfigError("%s: releases must be a list of at most %d objects" % (where, RELEASES_MAX))
    found: List[Release] = []
    for index, item in enumerate(value):
        at = "%s: releases[%d]" % (where, index)
        if not isinstance(item, dict):
            raise ConfigError("%s must be an object" % at)
        unknown = sorted(set(item) - set(KEYS) - set(OPTIONAL_KEYS))
        if unknown:
            raise ConfigError("%s has an unknown key: %s" % (at, ", ".join(unknown)))
        missing = [key for key in KEYS if key not in item]
        if missing:
            raise ConfigError("%s is missing: %s" % (at, ", ".join(missing)))
        name = item["name"]
        if not isinstance(name, str) or not _NAME.fullmatch(name) or len(name) > NAME_MAX or name != name.strip():
            raise ConfigError("%s name must be 1 to %d letters, digits, spaces, . _ or -" % (at, NAME_MAX))
        if any(one.name == name for one in found):
            raise ConfigError("%s: two releases are named %s" % (where, name))
        if item["repo"] not in repo_names:
            raise ConfigError("%s repo must be the name of a registered app" % at)
        problem = form_problem(item["tag_form"])
        if problem:
            raise ConfigError("%s tag_form %s" % (at, problem))
        if item["recipe"] not in RECIPES:
            raise ConfigError("%s recipe must be one of: %s. Another recipe is not built." % (at, ", ".join(RECIPES)))
        unsettled = item["unsettled"]
        if not isinstance(unsettled, list) or not all(isinstance(one, str) and one in UNSETTLED for one in unsettled) \
                or len(set(unsettled)) != len(unsettled):
            raise ConfigError("%s unsettled must be a list drawn from: %s" % (at, ", ".join(UNSETTLED)))
        for other in found:
            if other.repo == item["repo"] and ambiguous(other.tag_form, item["tag_form"]):
                raise ConfigError("%s: %s and %s release the same app with tag forms that could be the same tags (tag_form)" % (where, other.name, name))
        flags = item.get("flags", True)
        if not isinstance(flags, bool):
            raise ConfigError("%s flags must be true or false" % at)
        found.append(Release(name, item["repo"], item["tag_form"], item["recipe"], tuple(unsettled), flags))
    return found


def named(releases: Sequence[Release], name: str) -> Optional[Release]:
    return next((one for one in releases if one.name == name), None)
