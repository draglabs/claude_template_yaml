"""What a change on the settings page would make of a project's files, and whether it may be made.

Decides only: it opens no file, takes no request and reads no clock. It is given the two files' contents as
plain data, who is acting, and what it cannot make itself (a salt, a new token). Every function answers a
`Change` or raises `Refused` with one sentence, and none of them alters what it was given. A sentence quotes
no secret and no password.

A change is checked by the loader's own functions (`parse_registration`, `parse_secrets`), so a file made
from a `Change` is one the service can load, and a fact is refused with the loader's sentence.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from . import releases as release_rules, signin
from .errors import ConfigError
from .wellformed import whole_number
from .webhook import HARNESS_WEBHOOK_SECRET, SECRET_MIN
from .registry import (CHAT_KEY, JSON_MAX_DEPTH, REGISTRATION_WHERE, SECRETS_WHERE, https_url, parse_registration,
                       parse_secrets)

SECRET_MAX = 512
PASSWORD_MAX = 1024
LINK_ROWS_MAX = 50
_APP_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_SUBJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")


class Refused(Exception):
    """The change is not made. The text is the sentence the page shows."""


@dataclass(frozen=True)
class SecretKind:
    key: str            # what a form names
    label: str
    scope: str          # "project" (one), "repo" (one per app) or "webhook" (any number, each named)
    tried: str          # how a new value is tried before it is kept, in words for the page
    mark: str           # the name the record and "last changed" know it by; %s is the repo or webhook name
    generated: bool = False


# One row a kind. A later item adds a row (a release token per repo, a store key) and nothing else here changes.
KINDS = (
    SecretKind("board_key", "Board key", "project",
               "Tried first: it must reach this project's company and no other.", "board key"),
    SecretKind("repo_token", "Git token (read only)", "repo",
               "Tried first: it must read the repo.", "git token of %s"),
    SecretKind("release_token", "Release token", "repo",
               "Kept when it is well formed. It cannot be tried without making a tag. It may only be used to create a release tag.",
               "release token of %s"),
    SecretKind("app_token", "App token", "project",
               "Kept when it is well formed. It cannot be tried against anything certain; it is used the next time an app is asked.",
               "app token"),
    SecretKind("harness_token", "Project token", "project",
               "Made by the service and shown once. The old one stops working at once.", "project token", generated=True),
    SecretKind("webhook_secret", "Webhook secret", "webhook",
               "Kept when it is well formed.", "webhook secret %s"),
    # The board chat's key (W-H5).
    SecretKind("chat_key", "QA chatbot API key (Anthropic)", "project",
               "Tried first: one free call to Anthropic's API (counting the tokens of one word) must accept it. It is sent to Anthropic's "
               "API and to no other address.", "chat key"),
)
NOT_A_KIND = "That is not a kind of secret this page sets."


def kind_of(key: str) -> SecretKind:
    for kind in KINDS:
        if kind.key == key:
            return kind
    raise Refused(NOT_A_KIND)


def mark_name(kind: SecretKind, subject: str = "") -> str:
    return kind.mark % subject if "%s" in kind.mark else kind.mark


@dataclass(frozen=True)
class Base:
    """What a change starts from: the two files' contents now, who is acting, and what a rule cannot make itself."""
    registration: Dict[str, Any]
    secrets: Dict[str, Any]
    actor: str
    min_n: int              # the weakest password hash the loader accepts
    hash_n: int             # the cost of a new password hash
    salt: bytes
    token: str              # a fresh project token, used only if one is asked for
    releases_in_flight: Mapping[str, str] = field(default_factory=dict)    # tab name -> its state, for each tab with a release in flight


@dataclass(frozen=True)
class Try:
    """A new value to try before it is kept: the board key, a repo's git token, or an app's status address."""
    kind: str               # "board", "git", "status" or "chat"
    subject: str = ""       # the app
    environment: str = ""   # "dev" or "production", for a status address


@dataclass(frozen=True)
class Change:
    registration: Optional[Dict[str, Any]]      # the whole new file; None when this change leaves it alone
    secrets: Optional[Dict[str, Any]]
    records: Tuple[Tuple[str, Optional[str]], ...]   # (name of what changed, the secret's name if it set one)
    tries: Tuple[Try, ...] = ()
    ends_sessions_of: Tuple[str, ...] = ()
    shown_once: Optional[str] = None            # the one value that is shown to the person who asked, once
    done: str = "Saved."
    forgets: Tuple[str, ...] = ()               # apps removed: what is kept for them is dropped
    drops_drafts_of: Tuple[str, ...] = ()       # users removed: their drafts, unsent and held, go with them
    forgets_pulls: Tuple[str, ...] = ()         # repos whose git project or git host changed: the pull requests kept for them go


def _field(form: Mapping[str, str], key: str) -> str:
    value = form.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def check_secret_text(value: str, what: str) -> str:
    """A secret as typed: printable ASCII with no space, up to SECRET_MAX. The sentence never quotes it."""
    value = value.strip()
    if not value:
        raise Refused("The %s is empty. Type or paste the new value and send it again." % what)
    if len(value) > SECRET_MAX:
        raise Refused("The %s is longer than %d characters, so it is not kept." % (what, SECRET_MAX))
    if not all(33 <= ord(c) <= 126 for c in value):
        raise Refused("The %s has a space, a control character or a character that is not plain ASCII, so it is not kept." % what)
    return value


def check_webhook_secret(value: str, what: str) -> str:
    """A webhook secret as typed: a secret (check_secret_text) of at least SECRET_MIN characters, as a shorter one is never used."""
    value = check_secret_text(value, what)
    if len(value) < SECRET_MIN:
        raise Refused("The %s must be at least %d characters, so it is not kept." % (what, SECRET_MIN))
    return value


def _password(form: Mapping[str, str]) -> str:
    password = form.get("password", "")
    if not isinstance(password, str) or len(password) < signin.MIN_PASSWORD_LENGTH:
        raise Refused("The password must be at least %d characters." % signin.MIN_PASSWORD_LENGTH)
    if len(password) > PASSWORD_MAX:
        raise Refused("The password is longer than %d characters." % PASSWORD_MAX)
    if form.get("confirm") != password:
        raise Refused("The two passwords differ. Type the same password in both fields. Nothing was changed.")
    return password


def _username(form: Mapping[str, str]) -> str:
    name = signin.normalise_username(_field(form, "username"))
    if name is None:
        raise Refused("A username is up to 64 letters, digits and . _ @ + - and starts with a letter or digit.")
    return name


def _validate(base: Base, registration: Dict[str, Any], secrets: Dict[str, Any]) -> None:
    """The loader's own checks of the whole result; its sentence, with what to expect."""
    try:
        parsed = parse_registration(registration, base.registration["project"], REGISTRATION_WHERE)
        parse_secrets(secrets, parsed, SECRETS_WHERE, base.min_n)
    except ConfigError as error:
        raise Refused("%s. Nothing was changed." % str(error).rstrip(".")) from None


def _finish(base: Base, registration: Dict[str, Any], secrets: Dict[str, Any], records, *, tries=(), ends=(),
            shown=None, done="Saved.", force=False, forgets=(), drafts=(), pulls=()) -> Change:
    """Checks the whole result as the loader would, then the presser rule, and returns the change."""
    reg_changed, sec_changed = registration != base.registration, secrets != base.secrets
    if not (reg_changed or sec_changed or force):
        raise Refused("Nothing was changed: the values sent are the ones already kept.")
    _validate(base, registration, secrets)
    _presser_rule(base, registration, secrets)
    return Change(registration=registration if reg_changed else None, secrets=secrets if sec_changed else None,
                  records=tuple(records), tries=tuple(tries), ends_sessions_of=tuple(ends), shown_once=shown, done=done,
                  forgets=tuple(forgets), drops_drafts_of=tuple(drafts), forgets_pulls=tuple(pulls))


def _can_sign_in(registration: Mapping[str, Any], secrets: Mapping[str, Any]) -> set:
    return set(registration["pressers"]) & set(secrets["users"])


def _presser_rule(base: Base, registration, secrets) -> None:
    before, after = _can_sign_in(base.registration, base.secrets), _can_sign_in(registration, secrets)
    if before and not after:
        if base.actor in before:
            raise Refused("You are the last presser who can sign in, so you cannot remove yourself. "
                          "Give another presser a password first.")
        raise Refused("That would leave the project with no presser who can sign in. Nothing was changed.")


def _copy(base: Base) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    try:
        return copy.deepcopy(base.registration), copy.deepcopy(base.secrets)
    except RecursionError:
        raise Refused("A value in the project's files is nested more than %d levels deep, so it cannot be changed here. "
                      "An administrator must simplify it in the file. Nothing was changed." % JSON_MAX_DEPTH) from None


def origin_of(url: str) -> str:
    """scheme://host:port of an address already checked to be https, with the default port made plain."""
    parts = urlsplit(url)
    return "%s://%s:%d" % (parts.scheme, (parts.hostname or "").lower(), parts.port if parts.port is not None else 443)


def _again(secret: str, why: str) -> Refused:
    return Refused("%s must be typed again, because %s. Nothing was sent and nothing was changed." % (secret, why))


# --- secrets ---

def set_secret(base: Base, form: Mapping[str, str]) -> Change:
    kind = kind_of(_field(form, "kind"))
    if kind.generated:
        raise Refused("The %s is made by the service: use its own button." % kind.label.lower())
    reg, sec = _copy(base)
    subject = _field(form, "subject")
    check = check_webhook_secret if kind.key == "webhook_secret" else check_secret_text
    value = check(form.get("value", "") if isinstance(form.get("value", ""), str) else "", "new " + kind.label.lower())
    tries: Tuple[Try, ...] = ()
    if kind.key == "board_key":
        sec["board_key"], tries = value, (Try("board"),)
    elif kind.key == "app_token":
        sec["app_token"] = value
    elif kind.key == "chat_key":
        sec[CHAT_KEY], tries = value, (Try("chat"),)
    elif kind.key == "release_token":
        if subject not in sec["repo_tokens"]:
            raise Refused("There is no app called %s here." % subject if _APP_NAME.fullmatch(subject) else "There is no such app here.")
        sec.setdefault("release_tokens", {})[subject] = value
    elif kind.key == "repo_token":
        if subject not in sec["repo_tokens"]:
            raise Refused("There is no app called %s here." % subject if _APP_NAME.fullmatch(subject) else "There is no such app here.")
        sec["repo_tokens"][subject], tries = value, (Try("git", subject),)
    else:
        if not _SUBJECT.fullmatch(subject):
            raise Refused("A webhook secret's name is lower-case letters, digits, - and _, up to 63.")
        sec["webhook_secrets"][subject] = value
    name = mark_name(kind, subject)
    return _finish(base, reg, sec, [(name, name)], tries=tries, force=True,
                   done="The %s was %s and kept." % (kind.label.lower(), "tried" if tries else "checked"))


def remove_webhook_secret(base: Base, form: Mapping[str, str]) -> Change:
    subject = _field(form, "subject")
    reg, sec = _copy(base)
    if subject not in sec["webhook_secrets"]:
        raise Refused("There is no webhook secret by that name.")
    del sec["webhook_secrets"][subject]
    return _finish(base, reg, sec, [("webhook secret removed: %s" % subject, None)], done="The webhook secret was removed.")


def remove_release_token(base: Base, form: Mapping[str, str]) -> Change:
    subject = _field(form, "subject")
    reg, sec = _copy(base)
    if subject not in sec.get("release_tokens", {}):
        raise Refused("There is no release token for that app.")
    del sec["release_tokens"][subject]
    return _finish(base, reg, sec, [("release token removed: %s" % subject, None)], done="The release token of %s is removed." % subject)


def make_project_token(base: Base, form: Mapping[str, str]) -> Change:
    reg, sec = _copy(base)
    sec["harness_token"] = base.token
    name = mark_name(kind_of("harness_token"))
    return _finish(base, reg, sec, [(name, name)], shown=base.token, force=True,
                   done="A new project token is made. It is shown once, below. The old one no longer works.")


# --- the apps ---

_REPO_FIELDS = (("git_project", "git project"), ("board_project", "board project"),
                ("dev_status_url", "dev status address"), ("prod_status_url", "production status address"))
_ENVIRONMENT = {"dev_status_url": "dev", "prod_status_url": "production"}


def _repo_from(name: str, form: Mapping[str, str]) -> Dict[str, str]:
    repo = {"name": name, "git_project": _field(form, "git_project"), "board_project": _field(form, "board_project")}
    for key in ("dev_status_url", "prod_status_url"):
        if _field(form, key):
            repo[key] = _field(form, key)
    return repo


def _status_tries(repo: Mapping[str, str], keys) -> List[Try]:
    return [Try("status", repo["name"], _ENVIRONMENT[key]) for key in keys if repo.get(key)]


def _status_origins(registration: Mapping[str, Any]) -> set:
    return {origin_of(repo[key]) for repo in registration["repos"] for key in _ENVIRONMENT if repo.get(key)}


def _app_token(base: Base, form: Mapping[str, str], sec: Dict[str, Any], reg: Dict[str, Any], addresses, records) -> bool:
    """An address on a host this project does not already use needs the app token typed again, and the typed one
    is the one tried there. Returns whether a token was set."""
    entered = _field(form, "app_token")
    used = _status_origins(base.registration)
    if not entered and any(origin_of(address) not in used for address in addresses):
        raise _again("The app token", "a status address now points to a host this project does not use yet")
    if entered:
        sec["app_token"] = check_secret_text(entered, "app token")
        records.append(("app token", "app token"))
    return bool(entered)


def add_app(base: Base, form: Mapping[str, str]) -> Change:
    name = _field(form, "name")
    if not _APP_NAME.fullmatch(name):
        raise Refused("An app's name is lower-case letters, digits and -, up to 63, and starts with a letter or digit.")
    reg, sec = _copy(base)
    if any(repo.get("name") == name for repo in reg["repos"]):
        raise Refused("There is already an app called %s." % name)
    token = check_secret_text(form.get("git_token", ""), "git token for the new app")
    repo = _repo_from(name, form)
    reg["repos"].append(repo)
    sec["repo_tokens"][name] = token
    _validate(base, reg, sec)
    secret = mark_name(kind_of("repo_token"), name)
    records = [("app added: %s" % name, None), (secret, secret)]
    _app_token(base, form, sec, reg, [repo[k] for k in _ENVIRONMENT if repo.get(k)], records)
    return _finish(base, reg, sec, records,
                   tries=[Try("git", name)] + _status_tries(repo, ("dev_status_url", "prod_status_url")), force=True,
                   done="The app %s is added, its git token read the repo and its status addresses answered." % name)


def _not_under_a_release(base: Base, what: str) -> None:
    """A repo's git project and the git host's address are what a release in flight is being made and followed on: they do not change
    under it. The check is made again under the lock a change is committed under (handlers/settings.py), and a press records its
    approval under the same lock, so a press cannot start between the check and the change."""
    if base.releases_in_flight:
        tab, state = sorted(base.releases_in_flight.items())[0]
        raise Refused("The release %s has a release in flight (%s), so %s cannot be changed until that is live, failed or no longer followed. "
                      "Nothing was changed." % (tab, state.replace("_", " "), what))


def edit_app(base: Base, form: Mapping[str, str]) -> Change:
    name = _field(form, "name")
    reg, sec = _copy(base)
    index = next((i for i, repo in enumerate(reg["repos"]) if repo.get("name") == name), None)
    if index is None:
        raise Refused("There is no app called %s here." % name if _APP_NAME.fullmatch(name) else "There is no such app here.")
    old = reg["repos"][index]
    new = _repo_from(name, form)
    if old.get("git_project") != new.get("git_project"):
        _not_under_a_release(base, "the git project of an app")
    reg["repos"][index] = new
    records, tries, changed_addresses = [], [], []
    for key, label in _REPO_FIELDS:
        if old.get(key) != new.get(key):
            records.append(("app %s: %s" % (name, label), None))
            if key in _ENVIRONMENT:
                changed_addresses.append(key)
    _validate(base, reg, sec)             # an address is refused for what it is before a token is asked for
    new_token = _field(form, "git_token")
    secret = mark_name(kind_of("repo_token"), name)
    if new_token:
        sec["repo_tokens"][name] = check_secret_text(new_token, "new git token")
        records.append((secret, secret))
        tries.append(Try("git", name))
    typed = _app_token(base, form, sec, reg, [new[k] for k in changed_addresses if new.get(k)], records)
    tries += _status_tries(new, changed_addresses)
    return _finish(base, reg, sec, records, tries=tries, force=bool(new_token) or typed, done="The app %s is saved." % name,
                   pulls=(name,) if old.get("git_project") != new.get("git_project") else ())


def remove_app(base: Base, form: Mapping[str, str]) -> Change:
    name = _field(form, "name")
    reg, sec = _copy(base)
    if not any(repo.get("name") == name for repo in reg["repos"]):
        raise Refused("There is no app called %s here." % name if _APP_NAME.fullmatch(name) else "There is no such app here.")
    using = [one.get("name") for one in reg["releases"] if isinstance(one, dict) and one.get("repo") == name]
    if using:
        raise Refused("The release %s is for the app %s. Remove that release first. Nothing was changed." % (using[0], name))
    reg["repos"] = [repo for repo in reg["repos"] if repo.get("name") != name]
    sec["repo_tokens"].pop(name, None)
    sec.get("release_tokens", {}).pop(name, None)
    return _finish(base, reg, sec, [("app removed: %s" % name, None)], forgets=(name,),
                   done="The app %s and its tokens are removed." % name)


# --- the other facts ---

def set_board(base: Base, form: Mapping[str, str]) -> Change:
    reg, sec = _copy(base)
    records, old_url = [], reg["board"]["base_url"]
    for key, label in (("base_url", "base address"), ("ticket_prefix", "ticket prefix"), ("planning_project", "planning project")):
        new = _field(form, key)
        if reg["board"].get(key) != new:
            records.append(("board: %s" % label, None))
        reg["board"][key] = new            # the company is not in this form and is not changed
    _validate(base, reg, sec)
    entered = _field(form, "board_key")
    if not entered and origin_of(reg["board"]["base_url"]) != origin_of(old_url):
        raise _again("The board key", "the board's address now points to a different host")
    tries: Tuple[Try, ...] = ()
    if entered:
        sec["board_key"], tries = check_secret_text(entered, "board key"), (Try("board"),)
        records.append(("board key", "board key"))
    return _finish(base, reg, sec, records, tries=tries, force=bool(entered), done="The board's details are saved.")


def set_git_api_url(base: Base, form: Mapping[str, str]) -> Change:
    reg, sec = _copy(base)
    old_url = reg["git_api_url"]
    reg["git_api_url"] = _field(form, "git_api_url")
    if reg["git_api_url"] != old_url:
        _not_under_a_release(base, "the git host's address")
    _validate(base, reg, sec)
    records = [("git host address", None)] if reg["git_api_url"] != old_url else []
    tries, missing = [], []
    for repo in reg["repos"]:
        name, entered = repo["name"], _field(form, "token_" + repo["name"])
        if entered:
            sec["repo_tokens"][name] = check_secret_text(entered, "git token for " + name)
            records.append((mark_name(kind_of("repo_token"), name),) * 2)
            tries.append(Try("git", name))
        else:
            missing.append(name)
    moved = origin_of(reg["git_api_url"]) != origin_of(old_url)
    typed_release = False
    unanswered = []
    for name in list(sec.get("release_tokens", {})):
        entered = _field(form, "release_token_" + name)
        if entered:
            sec["release_tokens"][name] = check_secret_text(entered, "release token for " + name)
            records.append((mark_name(kind_of("release_token"), name),) * 2)
            typed_release = True
        elif form.get("clear_release_" + name):
            del sec["release_tokens"][name]
            records.append(("release token removed: %s" % name, None))
        else:
            unanswered.append(name)
    if missing and moved:
        raise _again("A git token for every app (still missing: %s)" % ", ".join(missing),
                     "the git host's address now points to a different host")
    if unanswered and moved:
        raise _again("A release token for every app that has one, or cleared (still missing: %s)" % ", ".join(unanswered),
                     "the git host's address now points to a different host")
    return _finish(base, reg, sec, records, tries=tries, force=bool(tries) or typed_release, done="The git host's address is saved.",
                   pulls=tuple(repo["name"] for repo in reg["repos"]) if reg["git_api_url"] != old_url else ())


def set_harness_webhook(base: Base, form: Mapping[str, str]) -> Change:
    """The address "Run it again" calls. The secret that signs the call goes where the address goes: an address on a new
    origin needs the harness webhook secret typed again in the same form, and what is typed is the one kept."""
    reg, sec = _copy(base)
    old, address = reg.get("harness_webhook"), _field(form, "harness_webhook")
    if address:
        try:
            reg["harness_webhook"] = https_url(address, REGISTRATION_WHERE + " harness_webhook")
        except ConfigError as error:
            raise Refused("%s. Nothing was changed." % str(error).rstrip(".")) from None
    else:
        reg.pop("harness_webhook", None)
    records = [("harness webhook address", None)] if reg.get("harness_webhook") != old else []
    entered = _field(form, "webhook_secret")
    if entered:
        sec["webhook_secrets"][HARNESS_WEBHOOK_SECRET] = check_webhook_secret(entered, "harness webhook secret")
        name = mark_name(kind_of("webhook_secret"), HARNESS_WEBHOOK_SECRET)
        records.append((name, name))
    elif address and HARNESS_WEBHOOK_SECRET in sec["webhook_secrets"] and (old is None or origin_of(address) != origin_of(old)):
        raise _again("The harness webhook secret", "the address now points to a different host")
    return _finish(base, reg, sec, records, force=bool(entered), done="The harness webhook address is saved.")


# The highest row number a settings form's field names carry.
ROW_MAX = 999


def _rows(form: Mapping[str, str], pattern: str) -> List[int]:
    """The row numbers the form's field names carry, each read by wellformed.whole_number (0 to ROW_MAX); a name with any other
    number names no row."""
    found = (whole_number(m.group(1), 0, ROW_MAX) for key in form for m in [re.fullmatch(pattern, key)] if m)
    return sorted({row for row in found if row is not None})


def set_links(base: Base, form: Mapping[str, str]) -> Change:
    reg, sec = _copy(base)
    rows = _rows(form, r"(?:label|url)_([0-9]+)")
    links = []
    for row in rows[:LINK_ROWS_MAX]:
        label, url = _field(form, "label_%d" % row), _field(form, "url_%d" % row)
        if form.get("remove_%d" % row):
            continue                      # marked for removal: left out, so it is gone from the file
        if label or url:
            links.append({"label": label, "url": url})
    reg["links"] = links
    return _finish(base, reg, sec, [("links", None)], done="The bubble's links are saved.")


def _no_constant(name: str):
    raise ValueError(name)


def _json_text(text: str, what: str) -> Any:
    try:
        return json.loads(text, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise Refused("The %s is not valid JSON. Check the commas, quotes and brackets and send it again. Nothing was changed." % what) from None


def reg_old_releases(base: Base) -> List[Dict[str, Any]]:
    return [one for one in base.registration.get("releases", []) if isinstance(one, dict) and isinstance(one.get("name"), str)]


def set_releases(base: Base, form: Mapping[str, str]) -> Change:
    """The release tabs, from a row for each: its name, app, tag form, recipe, the things that count as unsettled (a checkbox each)
    and whether the target has feature flags. A row marked for removal, or left empty, is left out of the file."""
    reg, sec = _copy(base)
    rows = _rows(form, r"(?:name|repo|tag_form|recipe)_([0-9]+)")
    found = []
    for row in rows[:release_rules.RELEASES_MAX + 1]:
        entry = {"name": _field(form, "name_%d" % row), "repo": _field(form, "repo_%d" % row), "tag_form": _field(form, "tag_form_%d" % row),
                 "recipe": _field(form, "recipe_%d" % row) or release_rules.RECIPE_TAG,
                 "unsettled": [one for one in release_rules.UNSETTLED if form.get("unsettled_%d_%s" % (row, one))],
                 "flags": bool(form.get("flags_%d" % row))}
        if form.get("remove_%d" % row) or not (entry["name"] or entry["tag_form"]):
            continue
        found.append(entry)
    by_name = {one["name"]: one for one in found}
    for old in reg_old_releases(base):
        state = base.releases_in_flight.get(old["name"])
        if state is None:
            continue
        new = by_name.get(old["name"])
        if new is None or any(new[key] != old[key] for key in ("repo", "tag_form", "recipe")):
            raise Refused("The release %s has a release in flight (%s): its name, app, tag form and recipe cannot be changed and it cannot be removed "
                          "until that is live, failed or no longer followed. Nothing was changed." % (old["name"], state.replace("_", " ")))
    reg["releases"] = found
    return _finish(base, reg, sec, [("release buttons", None)], done="The release buttons are saved.")


def set_look(base: Base, form: Mapping[str, str]) -> Change:
    reg, sec = _copy(base)
    text = _field(form, "look")
    if text:
        reg["look"] = _json_text(text, "look")
    else:
        reg.pop("look", None)
    return _finish(base, reg, sec, [("look", None)], done="The look is saved.")


# --- users and pressers ---

def add_user(base: Base, form: Mapping[str, str]) -> Change:
    name = _username(form)
    reg, sec = _copy(base)
    if name in sec["users"]:
        raise Refused("%s already has a password. Use \"Set a password\" to change it." % name)
    sec["users"][name] = signin.hash_password(_password(form), base.salt, n=base.hash_n)
    records = [("user added: %s" % name, None)]
    if _field(form, "presser") == "1" and name not in reg["pressers"]:
        reg["pressers"].append(name)
        records.append(("presser added: %s" % name, None))
    return _finish(base, reg, sec, records, done="%s can sign in now." % name)


def set_password(base: Base, form: Mapping[str, str]) -> Change:
    name = _username(form)
    reg, sec = _copy(base)
    if name not in sec["users"]:
        raise Refused("There is no user called %s." % name)
    sec["users"][name] = signin.hash_password(_password(form), base.salt, n=base.hash_n)
    return _finish(base, reg, sec, [("password set: %s" % name, None)], ends=(name,), force=True,
                   done="The password of %s is changed and their sessions have ended." % name)


def remove_user(base: Base, form: Mapping[str, str]) -> Change:
    name = _username(form)
    reg, sec = _copy(base)
    if name not in sec["users"]:
        raise Refused("There is no user called %s." % name)
    del sec["users"][name]
    return _finish(base, reg, sec, [("user removed: %s" % name, None)], ends=(name,), drafts=(name,),
                   done="%s is removed and their sessions have ended." % name)


def add_presser(base: Base, form: Mapping[str, str]) -> Change:
    name = _username(form)
    reg, sec = _copy(base)
    if name in reg["pressers"]:
        raise Refused("%s is already a presser." % name)
    reg["pressers"].append(name)
    return _finish(base, reg, sec, [("presser added: %s" % name, None)], done="%s may press now." % name)


def remove_presser(base: Base, form: Mapping[str, str]) -> Change:
    name = _username(form)
    reg, sec = _copy(base)
    if name not in reg["pressers"]:
        raise Refused("%s is not a presser." % name)
    reg["pressers"].remove(name)
    return _finish(base, reg, sec, [("presser removed: %s" % name, None)], done="%s may no longer press." % name)
