"""A project's registration and its secrets file; host name -> project.

Refuses to load when the secrets or data directory, or a secrets file, can be read by
another user. An error names the file and the key and never quotes a value: a secrets
file holds secrets.
"""
from __future__ import annotations

import dataclasses
import ipaddress
import json
import logging
import os
import re
import secrets as randomness
import stat
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from . import releases as release_rules, signin
from .errors import ConfigError
from .store import Store

log = logging.getLogger("qa")

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_HOST = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?")
# An origin as it goes into a Content-Security-Policy header: nothing in it may change the policy.
_ORIGIN = re.compile(r"https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?")

REGISTRATION_REQUIRED = ("project", "qa_host", "dev_origins", "board", "git_api_url", "repos", "pressers", "releases")
# A key an earlier version required. A file that still has it loads, the key ignored; it is the one key that may be present and unknown.
LEGACY_KEYS = ("release_host",)
REGISTRATION_OPTIONAL = ("harness_webhook", "look", "links")
BOARD_KEYS = ("base_url", "company", "ticket_prefix", "planning_project")
REPO_KEYS = ("name", "git_project", "board_project")
REPO_OPTIONAL = ("dev_status_url", "prod_status_url")
LINK_KEYS = ("label", "url")
LINK_LABEL_MAX = 60
LINK_URL_MAX = 2000
# What look and releases may hold: plain JSON, shallow and small. A value past this cannot be copied safely.
JSON_MAX_DEPTH, JSON_MAX_CHARS = 8, 16_000
# A temporary file older than this belongs to a writer that died.
STALE_TEMP_SECONDS = 300
SECRETS_KEYS = ("board_key", "repo_tokens", "app_token", "harness_token", "webhook_secrets", "users")
SECRETS_OPTIONAL = ("release_tokens", "qa_chatbot_api_key_anthropic")
# The board chat's key (W-H5): Anthropic's, the project's own. A project without one is valid and has no chat.
CHAT_KEY = "qa_chatbot_api_key_anthropic"


def normalise_host(raw: Optional[str]) -> Optional[str]:
    """A Host header's name, lower-cased and without its port; None when it cannot be a name."""
    if not isinstance(raw, str):
        return None
    host = raw.strip().lower()
    name, sep, port = host.rpartition(":")
    if sep and port.isascii() and port.isdigit():
        host = name
    host = host.rstrip(".")
    return host if _HOST.fullmatch(host) else None


@dataclass(frozen=True)
class Board:
    base_url: str
    company: str
    ticket_prefix: str
    planning_project: str


@dataclass(frozen=True)
class Repo:
    name: str
    git_project: str
    board_project: str                   # the board project this app's tickets are in
    dev_status_url: Optional[str] = None     # left out for a thing with no running dev site: its build posts instead
    prod_status_url: Optional[str] = None


@dataclass(frozen=True)
class Link:
    label: str
    url: str


@dataclass(frozen=True)
class Registration:
    project: str
    qa_host: str
    dev_origins: List[str]
    board: Board
    git_api_url: str                    # the git host's API root; every repo's compare read goes under it
    repos: List[Repo]
    pressers: List[str]
    releases: List[Dict[str, Any]]      # one tab each, checked by releases.parse; releases.of() gives them as values
    harness_webhook: Optional[str] = None
    look: Optional[Dict[str, Any]] = None
    links: List[Link] = field(default_factory=list)   # the bubble's slots, in the order written


@dataclass(frozen=True)
class Secrets:
    board_key: str
    repo_tokens: Dict[str, str]
    app_token: str
    harness_token: str
    webhook_secrets: Dict[str, str]
    users: Dict[str, str]
    release_tokens: Dict[str, str] = field(default_factory=dict)    # repo name -> the token that may create its release tag
    chat_key: str = ""          # the board chat's Anthropic key; "" when the project has none (then there is no chat)

    def all_values(self) -> Tuple[str, ...]:
        """Every token and key of the project (not the users' password hashes): what a host's words are redacted of."""
        found = [self.board_key, self.app_token, self.harness_token, self.chat_key]
        for table in (self.repo_tokens, self.webhook_secrets, self.release_tokens):
            found += list(table.values())
        return tuple(one for one in found if one)

    def __repr__(self) -> str:
        return "<Secrets: not shown>"

    __str__ = __repr__


@dataclass(frozen=True)
class Project:
    registration: Registration
    secrets: Secrets
    store: Store = field(repr=False)


def _read_json(path: str, what: str) -> Mapping[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise ConfigError("cannot read %s %s: %s" % (what, path, exc.strerror)) from None
    except (ValueError, RecursionError):
        # No quote, and `from None`: the original error is dropped so it cannot reach a log.
        raise ConfigError("%s %s is not valid JSON" % (what, path)) from None
    if not isinstance(data, dict):
        raise ConfigError("%s %s must hold a JSON object" % (what, path))
    return data


def _check_keys(data: Mapping[str, Any], required, optional, where: str) -> None:
    unknown = sorted(set(data) - set(required) - set(optional))
    if unknown:
        raise ConfigError("%s has an unknown key: %s" % (where, ", ".join(unknown)))
    missing = [key for key in required if key not in data]
    if missing:
        raise ConfigError("%s is missing: %s" % (where, ", ".join(missing)))


def _string(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("%s must be a non-empty string" % where)
    return value


def _string_list(value: Any, where: str) -> List[str]:
    if not isinstance(value, list):
        raise ConfigError("%s must be a list" % where)
    return [_string(item, "%s entry" % where) for item in value]


_PLAIN_HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")


def _is_plain_name(host: str) -> bool:
    """Letters, digits, dots and hyphens in labels of 1 to 63 characters, the whole at most 253, one trailing dot allowed."""
    host = host[:-1] if host.endswith(".") else host
    return len(host) <= 253 and _PLAIN_HOST.fullmatch(host) is not None


def _is_internal(host: str) -> bool:
    """An IP literal, localhost, or a name with no dot: somewhere a key must not be sent on a typed address."""
    host = host.rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    last = host.rsplit(".", 1)[-1]
    return "." not in host or host == "localhost" or host.endswith(".localhost") or last.isdigit() or last.startswith("0x")


def https_url(value: Any, where: str) -> str:
    """An address a key is sent to: https, with a host that is a public-style name, and no credential in it
    (a registration is not a secrets file)."""
    text = _string(value, where)
    try:
        parts = urlsplit(text)
        parts.port       # raises ValueError for a port that is not a number
    except ValueError:
        parts = None
    if (parts is None or parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or not text.isascii() or any(c.isspace() or ord(c) < 32 for c in text)):
        raise ConfigError("%s must be an https address with a host and no user name or password" % where)
    if "%" in parts.netloc or "[" in parts.netloc or "]" in parts.netloc or not _is_plain_name(parts.hostname) or _is_internal(parts.hostname):
        raise ConfigError("%s must name a host with a dot in its name, made of letters, digits, dots and hyphens only: "
                          "not an IP address, localhost or a single-word name" % where)
    if parts.port == 0:
        raise ConfigError("%s must not use port 0" % where)
    return text


def check_plain_json(value: Any, where: str) -> None:
    """look and releases: plain JSON no deeper than JSON_MAX_DEPTH and no longer than JSON_MAX_CHARS, with no
    NaN or Infinity. Walks without recursion, so a deep value is a sentence and not a crash."""
    sentence = "%s must be plain JSON nested at most %d levels deep and under %d characters, with no NaN or Infinity" % (
        where, JSON_MAX_DEPTH, JSON_MAX_CHARS)
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (list, dict)):
            if depth > JSON_MAX_DEPTH:
                raise ConfigError(sentence)
            stack.extend((child, depth + 1) for child in (item.values() if isinstance(item, dict) else item))
    try:
        text = json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise ConfigError(sentence) from None
    if len(text) > JSON_MAX_CHARS:
        raise ConfigError(sentence)


def _origins(value: Any, where: str) -> List[str]:
    origins = _string_list(value, where)
    for origin in origins:
        if not (origin.isascii() and _ORIGIN.fullmatch(origin)):
            raise ConfigError("%s entries must look like https://host or https://host:port, got %r" % (where, origin))
    return origins


def _host(value: Any, where: str) -> str:
    host = normalise_host(value) if isinstance(value, str) else None
    if host is None or host != value:
        raise ConfigError("%s must be a lower-case host name without a port" % where)
    return host


def _links(value: Any, dev_origins: List[str], where: str) -> List[Link]:
    """The bubble's slots. An error names the file and the key and quotes no value."""
    if not isinstance(value, list):
        raise ConfigError("%s: links must be a list" % where)
    links = []
    for index, item in enumerate(value):
        at = "%s: links[%d]" % (where, index)
        if not isinstance(item, dict):
            raise ConfigError("%s must be an object" % at)
        _check_keys(item, LINK_KEYS, (), at)
        label, url = item["label"], item["url"]
        if not isinstance(label, str) or not label.strip() or len(label) > LINK_LABEL_MAX:
            raise ConfigError("%s label must be text of 1 to %d characters" % (at, LINK_LABEL_MAX))
        parts = urlsplit(url) if isinstance(url, str) and url.isascii() and len(url) <= LINK_URL_MAX \
            and not any(c.isspace() or ord(c) < 32 for c in url) else None
        if parts is None or parts.scheme != "https" or "https://" + parts.netloc not in dev_origins:
            raise ConfigError("%s url must be an https address on one of dev_origins" % at)
        links.append(Link(label=label, url=url))
    return links


def parse_registration(data: Mapping[str, Any], name: str, where: str) -> Registration:
    data = {key: value for key, value in data.items() if key not in LEGACY_KEYS}
    _check_keys(data, REGISTRATION_REQUIRED, REGISTRATION_OPTIONAL, where)
    if data["project"] != name or not _NAME.fullmatch(name):
        raise ConfigError('%s: "project" must be the lower-case file name %r' % (where, name))
    board = data["board"]
    if not isinstance(board, dict):
        raise ConfigError("%s: board must be an object" % where)
    _check_keys(board, BOARD_KEYS, (), where + " board")
    repos = data["repos"]
    if not isinstance(repos, list) or not repos:
        raise ConfigError("%s: repos must be a list of at least one repo" % where)
    parsed_repos = []
    for repo in repos:
        if not isinstance(repo, dict):
            raise ConfigError("%s: each repo must be an object" % where)
        _check_keys(repo, REPO_KEYS, REPO_OPTIONAL, where + " repo")
        fields = {key: _string(repo[key], "%s repo %s" % (where, key)) for key in REPO_KEYS}
        for key in REPO_OPTIONAL:
            if key in repo:
                fields[key] = https_url(repo[key], "%s repo %s %s" % (where, repo["name"], key))
        parsed_repos.append(Repo(**fields))
    if len({repo.name for repo in parsed_repos}) != len(parsed_repos):
        raise ConfigError("%s: two repos share a name" % where)
    if not isinstance(data["releases"], list) or not all(isinstance(item, dict) for item in data["releases"]):
        raise ConfigError("%s: releases must be a list of objects" % where)
    check_plain_json(data["releases"], where + ": releases")
    release_rules.parse(data["releases"], [repo.name for repo in parsed_repos], where)
    look = data.get("look")
    if look is not None and not isinstance(look, dict):
        raise ConfigError("%s: look must be an object" % where)
    check_plain_json(look, where + ": look")
    webhook = data.get("harness_webhook")
    qa_host = _host(data["qa_host"], where + " qa_host")
    origins = _origins(data["dev_origins"], where + " dev_origins")
    return Registration(
        project=name, qa_host=qa_host,
        dev_origins=origins,
        board=Board(**dict({key: _string(board[key], "%s board %s" % (where, key)) for key in BOARD_KEYS},
                       base_url=https_url(board["base_url"], where + " board base_url"))),
        git_api_url=https_url(data["git_api_url"], where + " git_api_url"),
        repos=parsed_repos, pressers=_string_list(data["pressers"], where + " pressers"),
        releases=list(data["releases"]),
        harness_webhook=https_url(webhook, where + " harness_webhook") if webhook is not None else None,
        look=look,
        links=_links(data["links"], origins, where) if "links" in data else [],
    )


def releases_of(registration: "Registration") -> List[release_rules.Release]:
    """The registration's releases as values; they were checked when it was loaded."""
    return release_rules.parse(registration.releases, [repo.name for repo in registration.repos], "the registration")


def _string_map(value: Any, where: str) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise ConfigError("%s must be an object" % where)
    return {_string(k, where + " key"): _string(v, "%s %s" % (where, k)) for k, v in value.items()}


def parse_secrets(data: Mapping[str, Any], registration: Registration, where: str, min_n: int) -> Secrets:
    _check_keys(data, SECRETS_KEYS, SECRETS_OPTIONAL, where)
    release_tokens = _string_map(data.get("release_tokens", {}), where + " release_tokens")
    if not set(release_tokens) <= {repo.name for repo in registration.repos}:
        raise ConfigError("%s: release_tokens names an app that is not registered" % where)
    repo_tokens = _string_map(data["repo_tokens"], where + " repo_tokens")
    if set(repo_tokens) != {repo.name for repo in registration.repos}:
        raise ConfigError("%s: repo_tokens must have one token for each registered repo" % where)
    users = _string_map(data["users"], where + " users")
    for username, stored in users.items():
        if signin.normalise_username(username) != username:
            raise ConfigError("%s: user %r is not a lower-case username" % (where, username))
        try:
            signin.parse_hash(stored, min_n)
        except ValueError as exc:
            # Say which user and what kind of fault; never the hash, and `from None` so nothing chains.
            raise ConfigError("%s: the password hash of user %r is refused: %s" % (where, username, exc)) from None
    return Secrets(
        board_key=_string(data["board_key"], where + " board_key"), repo_tokens=repo_tokens,
        app_token=_string(data["app_token"], where + " app_token"),
        harness_token=_string(data["harness_token"], where + " harness_token"),
        webhook_secrets=_string_map(data["webhook_secrets"], where + " webhook_secrets"), users=users,
        release_tokens=release_tokens,
        chat_key=_string(data[CHAT_KEY], where + " " + CHAT_KEY) if CHAT_KEY in data else "",
    )


def check_private(path: str, what: str, directory: bool) -> None:
    try:
        info = os.stat(path)
    except OSError as exc:
        raise ConfigError("cannot read %s %s: %s" % (what, path, exc.strerror))
    if directory != stat.S_ISDIR(info.st_mode):
        raise ConfigError("%s %s is not a %s" % (what, path, "directory" if directory else "file"))
    if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError("%s %s can be read by another user (chmod %s)" % (what, path, "700" if directory else "600"))
    if info.st_uid != os.getuid():
        raise ConfigError("%s %s is not owned by the service's user" % (what, path))


def _write_temp(temp: str, data: Any, mode: int) -> None:
    """Writes `data` as JSON to a new file `temp` (never an existing one), fsynced, with exactly `mode`."""
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), mode)
        json.dump(data, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


class PartialWrite(ConfigError):
    """One file of a two-file change was replaced and the other was not. Its text says so and quotes no value."""


def remove_stale_temps(directory: str, project: str) -> None:
    """Removes a project's `<project>.json.<id>.new` files older than STALE_TEMP_SECONDS: a writer that died left
    them. A fresh one may be another process's and is left. The user command's own `<project>.json.new` is not touched."""
    prefix, suffix = project + ".json.", ".new"
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        if name.startswith(prefix) and name.endswith(suffix) and len(name) > len(prefix) + len(suffix):
            path = os.path.join(directory, name)
            try:
                if time.time() - os.stat(path).st_mtime > STALE_TEMP_SECONDS:
                    os.remove(path)
            except OSError:
                pass


# What a page that edits a project's files calls a file in a sentence.
REGISTRATION_WHERE, SECRETS_WHERE = "the registration", "the secrets"


class Registry:
    def __init__(self, projects: Dict[str, Project], secrets_dir: str, min_n: int,
                 projects_dir: Optional[str] = None, hash_n: int = signin.SCRYPT_N):
        self._projects = projects
        self._secrets_dir = secrets_dir
        self._min_n = min_n
        self._projects_dir = projects_dir     # None when not loaded from files: nothing can be written back
        self.hash_n = hash_n                  # the cost of a password hash the service makes
        self._locks = {name: threading.RLock() for name in projects}
        self._by_host: Dict[str, Project] = {}
        for project in projects.values():
            host = project.registration.qa_host
            if host in self._by_host:
                raise ConfigError("host name %s is claimed by two projects: %s and %s" % (
                    host, self._by_host[host].registration.project, project.registration.project))
            self._by_host[host] = project
            # A session is kept for the host it was made on. One made on any other name (a release host of an earlier version) is gone.
            project.store.delete_sessions_not_on(host)

    @classmethod
    def load(cls, projects_dir: str, secrets_dir: str, data_dir: str,
             min_n: int = signin.MIN_SCRYPT_N, hash_n: int = signin.SCRYPT_N) -> "Registry":
        check_private(secrets_dir, "secrets directory", True)
        check_private(data_dir, "data directory", True)
        try:
            names = sorted(f[:-5] for f in os.listdir(projects_dir) if f.endswith(".json"))
        except OSError as exc:
            raise ConfigError("cannot read projects directory %s: %s" % (projects_dir, exc.strerror))
        if not names:
            raise ConfigError("no registration files in %s" % projects_dir)
        projects = {}
        for name in names:
            remove_stale_temps(projects_dir, name)
            remove_stale_temps(secrets_dir, name)
            path = os.path.join(projects_dir, name + ".json")
            raw = _read_json(path, "registration")
            ignored = [key for key in LEGACY_KEYS if key in raw]
            if ignored:
                log.warning("registration %s: the key %s is no longer used and is ignored", name, ", ".join(ignored))
            registration = parse_registration(raw, name, path)
            secrets_path = os.path.join(secrets_dir, name + ".json")
            check_private(secrets_path, "secrets file", False)
            secrets = parse_secrets(_read_json(secrets_path, "secrets file"), registration, secrets_path, min_n)
            projects[name] = Project(registration, secrets, Store(os.path.join(data_dir, name + ".sqlite3")))
        return cls(projects, secrets_dir, min_n, projects_dir, hash_n)

    def names(self) -> List[str]:
        return list(self._projects)

    def current(self, project: str) -> Project:
        """The project as the registry holds it now: a change on the settings page replaces it."""
        return self._projects[project]

    def by_host(self, host: Optional[str]) -> Optional[Project]:
        name = normalise_host(host)
        return self._by_host.get(name) if name else None

    def users(self, project: str) -> Dict[str, str]:
        """The project's users, read from its secrets file each time, so a change by the
        user command applies without a restart. Waits while a change to the project's files is under way."""
        path = os.path.join(self._secrets_dir, project + ".json")
        with self._locks[project]:
            check_private(self._secrets_dir, "secrets directory", True)
            check_private(path, "secrets file", False)
            registration = self._projects[project].registration
            return parse_secrets(_read_json(path, "secrets file"), registration, path, self._min_n).users

    @property
    def min_n(self) -> int:
        """The weakest password hash a project's file may hold."""
        return self._min_n

    def lock(self, project: str) -> "threading.RLock":
        """The one lock of a project's files: a change reads, decides and writes while holding it."""
        return self._locks[project]

    def _paths(self, project: str) -> Tuple[str, str]:
        if self._projects_dir is None:
            raise ConfigError("this registry was not loaded from files, so a project's files cannot be changed")
        return os.path.join(self._projects_dir, project + ".json"), os.path.join(self._secrets_dir, project + ".json")

    def read_files(self, project: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """What the project's two files hold now, as plain data: a change starts from the files and not from
        what the process holds, so a user the command added since the start is not lost."""
        reg_path, sec_path = self._paths(project)
        with self._locks[project]:
            check_private(self._secrets_dir, "secrets directory", True)
            check_private(sec_path, "secrets file", False)
            return dict(_read_json(reg_path, "registration")), dict(_read_json(sec_path, "secrets file"))

    def commit(self, project: str, registration: Optional[Dict[str, Any]], secrets: Optional[Dict[str, Any]]) -> Project:
        """Writes a changed registration and/or secrets file whole, then makes the running project use them.

        Both are checked by the loader's own functions first, so a file written is one that loads. A file given
        as None is left as it is. The host names and the project's name cannot change here. The caller takes
        `lock(project)` around its read and this call, so a change never starts from files another has replaced.
        """
        reg_path, sec_path = self._paths(project)
        with self._locks[project]:
            check_private(self._secrets_dir, "secrets directory", True)
            check_private(sec_path, "secrets file", False)
            current = self._projects[project]
            if registration is not None:
                registration = {key: value for key, value in registration.items() if key not in LEGACY_KEYS}     # a file written is a clean one
            reg_data = registration if registration is not None else _read_json(reg_path, "registration")
            sec_data = secrets if secrets is not None else _read_json(sec_path, "secrets file")
            new_registration = parse_registration(reg_data, project, REGISTRATION_WHERE)
            if new_registration.qa_host != current.registration.qa_host:
                raise ConfigError("%s: qa_host is not changed here: it is also a front-door entry" % REGISTRATION_WHERE)
            new_secrets = parse_secrets(sec_data, new_registration, SECRETS_WHERE, self._min_n)
            remove_stale_temps(os.path.dirname(reg_path), project)
            remove_stale_temps(self._secrets_dir, project)
            writes = []         # (temp, final, data, mode, what) in the order they are put in place
            try:
                if registration is not None:
                    writes.append((self._temp(reg_path), reg_path, registration, stat.S_IMODE(os.stat(reg_path).st_mode), "registration"))
                if secrets is not None:
                    writes.append((self._temp(sec_path), sec_path, secrets, 0o600, "secrets"))
                for temp, _, data, mode, _ in writes:
                    _write_temp(temp, data, mode)
                replaced = []
                for temp, final, _, _, what in writes:
                    try:
                        os.replace(temp, final)
                    except BaseException:
                        if replaced:
                            raise PartialWrite("The %s file was replaced but the %s file was not. The two files do not agree until "
                                               "an administrator checks them." % (replaced[0], what)) from None
                        raise
                    replaced.append(what)
            finally:
                for temp, _, _, _, _ in writes:
                    if os.path.exists(temp):
                        os.remove(temp)
            updated = dataclasses.replace(current, registration=new_registration, secrets=new_secrets)
            self._projects[project] = updated
            self._by_host[new_registration.qa_host] = updated
            return updated

    @staticmethod
    def _temp(path: str) -> str:
        return "%s.%s.new" % (path, randomness.token_hex(4))


def write_user(settings_projects_dir: str, secrets_dir: str, project: str, username: str, stored_hash: str,
               min_n: int = signin.MIN_SCRYPT_N) -> None:
    """Adds or changes one user in a project's secrets file. The file is replaced whole, still private.

    Two runs at once can lose one of the two changes; run it one at a time. A user taken out of the file
    by hand is gone at the next request, and so are that user's sessions.
    """
    if not _NAME.fullmatch(project):          # before any path is built from it
        raise ConfigError("%r is not a project name: use lower-case letters, digits and -" % project)
    reg_path = os.path.join(settings_projects_dir, project + ".json")
    if not os.path.exists(reg_path):
        raise ConfigError("%s is not a registered project: no %s" % (project, reg_path))
    registration = parse_registration(_read_json(reg_path, "registration"), project, reg_path)
    check_private(secrets_dir, "secrets directory", True)
    path = os.path.join(secrets_dir, project + ".json")
    check_private(path, "secrets file", False)
    data = dict(_read_json(path, "secrets file"))
    parse_secrets(data, registration, path, min_n)          # refuse to rewrite a file that is already wrong
    data["users"] = dict(data["users"], **{username: stored_hash})
    temp = path + ".new"
    try:
        _write_temp(temp, data, 0o600)
    except FileExistsError:
        raise ConfigError("%s is left from an earlier run; check that no other run is going, then remove it" % temp) from None
    except BaseException:
        if os.path.exists(temp):
            os.remove(temp)
        raise
    try:
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.remove(temp)
        raise
