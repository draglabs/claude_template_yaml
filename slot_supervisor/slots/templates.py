"""A project's slot template: <templates_dir>/<project>/slot.yaml and an optional seed/ directory.

A template is written by a project and runs docker on a server every project
shares, so every value in it is treated as hostile. Nothing here trusts a
type, a shape or a character: the file is read with a safe loader after a
scan of its events, every key at every level is on a list, and every value
has a pattern. Refusals are collected so a caller sees them together, but
bounded: a hostile file cannot make the sentences larger than MAX_PROBLEMS
of MAX_SENTENCE characters.
"""
from __future__ import annotations

import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import yaml

from .errors import ConfigError, NotFound, TemplateInvalid
from .runtime import SEED_DIR_NAME
from .seed import check_seed

TEMPLATE_FILE_NAME = "slot.yaml"
ROUTED_PORT = "app"  # the port name the proxy sends the slot's host name to
FORMAT_VERSION = 1

MAX_FILE_BYTES = 64 * 1024   # a slot.yaml over this is refused before it is parsed
MAX_DEPTH = 8                # nesting of mappings and lists; the real format needs 5
MAX_SLOTS = 1000
MAX_SERVICES = 16
MAX_DATA_PATHS = 16
MAX_TMPFS = 16
MAX_ENV = 64
MAX_ENVIRONMENT = 128
MAX_VALUE = 4096
MAX_PATH = 255
MAX_ARGV = 64
MAX_ENV_TOTAL = 16 * 1024    # names and values of `env` together, worst case once placeholders are filled in
MAX_ENVIRONMENT_TOTAL = 64 * 1024   # the same, for the `environment` of all the services together
WORST_SLOT, WORST_HOST, WORST_URL = 63, 253, 262    # longest {slot}, {slot_host}, {slot_url} (DNS limits)
MAX_PROBLEMS = 50            # sentences kept; checking stops at the next one
MAX_SENTENCE = 400
MAX_SHOWN = 40               # characters of a name or a value quoted in a sentence

# A plain image reference: [registry[:port]/]path[/path][:tag][@sha256:<64 hex>], with a tag or a
# digest. A first part is a registry only if it has a '.' or a port, or is "localhost" (as docker
# reads it); paths are lower-case. No whitespace, no "$", no leading "-", at most 255 characters.
_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_REGISTRY = r"(?P<registry>(?:localhost|%s(?:\.%s)+)(?::(?P<port>[0-9]{1,5}))?|%s:(?P<port2>[0-9]{1,5}))" % (
    _LABEL, _LABEL, _LABEL)
IMAGE_RE = re.compile(r"(?:%s/)?%s(?:/%s)*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[a-f0-9]{64})?"
                      % (_REGISTRY, _COMPONENT, _COMPONENT))
MAX_IMAGE = 255

SERVICE_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")   # also the suffix of SLOT_PORT_<NAME>
ENV_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
ENVIRONMENT_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
# A template's `env` name is one pattern and three reserved prefixes. Anything else (PATH, HTTP_PROXY)
# is just a value in the slot's env file: the runtime lets only SLOT_* and COMPOSE_* names into the
# environment of a command it runs, which is the real guard.
RESERVED_ENV_PREFIXES = ("slot_", "compose_", "docker_")
CONTAINER_PATH_RE = re.compile(r"/[A-Za-z0-9._@+-]+(?:/[A-Za-z0-9._@+-]+)*")
FORBIDDEN_MOUNTS = ("/proc", "/sys", "/dev")
DURATION_RE = re.compile(r"(0|[1-9][0-9]{0,5})(ms|s|m|h)")
DURATION_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
MAX_INTERVAL = 60            # seconds, for interval and timeout
MAX_START_PERIOD = 300
MAX_HEALTH_WAIT = 1200       # start_period + retries * (interval + timeout), the defaults for what is left out
DEFAULT_INTERVAL, DEFAULT_TIMEOUT, DEFAULT_RETRIES = 30, 30, 3   # what docker uses for a left-out or zero value
SHM_RE = re.compile(r"([1-9][0-9]{0,9})([bkmg])")
SHM_UNITS = {"b": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
MAX_SHM = 2 * 1024 ** 3
HEALTH_PATH_RE = re.compile(r"/[A-Za-z0-9._~%/-]{0,199}")
HEALTH_TEST_KINDS = ("CMD", "CMD-SHELL", "NONE")
DATABASE_RE = re.compile(r"[^\s]{1,500}")
PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")
VALUE_PLACEHOLDERS = ("slot", "slot_host", "slot_url")  # inside `env` and `environment` values
BRACE_RE = re.compile(r"\{\{|\}\}|\{[^{}]*\}|[{}]")
STR_TAG = "tag:yaml.org,2002:str"
INT_TAG = "tag:yaml.org,2002:int"
PLAIN_INT_RE = re.compile(r"[-+]?(?:0|[1-9][0-9]{0,17})")
BAD_CATEGORIES = ("Cc", "Cs", "Zl", "Zp")   # controls (a line break), lone surrogates, line separators

TOP_KEYS = ("version", "slots", "app", "env", "services", "database")
APP_KEYS = ("internal_port", "health_path")
SERVICE_KEYS = ("image", "command", "environment", "needs", "shm_size", "tmpfs", "port", "healthcheck", "data",
                "seed")
HEALTHCHECK_KEYS = ("test", "interval", "timeout", "retries", "start_period")
SEED_KEYS = ("mount", "command")


@dataclass(frozen=True)
class Seed:
    mount: str
    command: Tuple[str, ...]


@dataclass(frozen=True)
class Service:
    name: str
    image: str
    command: Optional[Tuple[str, ...]]
    environment: Dict[str, str]
    needs: Tuple[str, ...]
    shm_size: Optional[str]
    tmpfs: Tuple[str, ...]
    port: Optional[int]
    healthcheck: Optional[Dict[str, object]]
    data: Tuple[str, ...]
    seed: Optional[Seed]


@dataclass(frozen=True)
class Template:
    project: str
    directory: str
    slots: int
    internal_port: int
    health_path: str
    env: Dict[str, str]
    services: Tuple[Service, ...]   # in the order written in slot.yaml
    database: Optional[str]

    @property
    def ports(self) -> List[str]:
        """Port names: app, then every service that publishes one."""
        return [ROUTED_PORT] + [s.name for s in self.services if s.port is not None]

    @property
    def seeded(self) -> List[Service]:
        """The services with a seed, in the order written in slot.yaml (which is the order they run)."""
        return [s for s in self.services if s.seed is not None]


# -- loading ---------------------------------------------------------------------


def load_template(templates_dir: str, project: str) -> Template:
    directory = os.path.join(templates_dir, project)
    path = os.path.join(directory, TEMPLATE_FILE_NAME)
    if not os.path.lexists(path):
        raise NotFound("project %r has no slot template (%s is missing)" % (project, path))
    seed_dir = os.path.join(directory, SEED_DIR_NAME)
    return parse_template(_read_file(path), project, directory, os.path.lexists(seed_dir) and seed_dir, path)


def _read_file(path: str) -> bytes:
    """The file's bytes, refusing a link, anything but a regular file, and a file over the size limit.

    Never blocks: opened non-blocking (a FIFO would otherwise wait for a writer, with the
    supervisor's lock held), judged by the open descriptor, and always closed.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise TemplateInvalid(path, ["%s cannot be opened as a plain file (%s)" % (TEMPLATE_FILE_NAME, exc.strerror)])
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise TemplateInvalid(path, ["%s must be a regular file, not a directory, a pipe or a link"
                                         % TEMPLATE_FILE_NAME])
        return os.read(fd, MAX_FILE_BYTES + 1)
    finally:
        os.close(fd)


class _Refused(Exception):
    pass


class _Enough(Exception):
    """Raised when MAX_PROBLEMS sentences are in: the rest is not looked at."""


def parse_template(data: bytes, project: str, directory: str, seed_dir, source: str) -> Template:
    """Check a slot.yaml whole. `seed_dir` is the template's seed/ path, or falsy when it has none.

    Raises TemplateInvalid carrying the refusal sentences (at most MAX_PROBLEMS, each bounded).
    """
    problems: List[str] = []
    top = _read_yaml(data, problems)
    if not problems:
        try:
            _Checker(problems, seed_dir).top(top)
        except _Enough:
            pass
    if problems:
        raise TemplateInvalid(source, problems)
    return _Checker(problems, seed_dir).build(top, project, directory)


def _read_yaml(data: bytes, problems: List[str]):
    """The parsed document, or None with the reason in `problems`."""
    try:
        if len(data) > MAX_FILE_BYTES:
            raise _Refused("%s is over %d bytes; a template is small" % (TEMPLATE_FILE_NAME, MAX_FILE_BYTES))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise _Refused("%s is not UTF-8 text" % TEMPLATE_FILE_NAME)
        for number, line in enumerate(text.split("\n"), 1):
            if line[:len(line) - len(line.lstrip(" \t"))].find("\t") >= 0:
                raise _Refused("%s line %d is indented with a tab; indent with spaces" % (TEMPLATE_FILE_NAME, number))
        if not any(line.strip() and not line.lstrip().startswith("#") and line.strip() != "---"
                   for line in text.split("\n")):
            raise _Refused("%s is empty; it needs version, slots and app" % TEMPLATE_FILE_NAME)
        _scan_events(text)
        _scan_nodes(yaml.compose(text, Loader=yaml.SafeLoader))
        return yaml.safe_load(text)
    except _Refused as exc:
        problems.append(str(exc))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = " at line %d" % (mark.line + 1) if mark is not None else ""
        problem = str(getattr(exc, "problem", None) or "syntax error")[:100]
        problems.append("%s is not valid YAML%s: %s" % (TEMPLATE_FILE_NAME, where, problem))
    return None


def _scan_events(text: str) -> None:
    """Before anything is built: no anchor, alias or tag (so nothing expands), bounded nesting."""
    depth = 0
    for event in yaml.parse(text, Loader=yaml.SafeLoader):
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise _Refused("%s uses a YAML anchor or alias (line %d); write the value out"
                           % (TEMPLATE_FILE_NAME, event.start_mark.line + 1))
        if getattr(event, "tag", None) is not None:
            raise _Refused("%s uses a YAML tag (line %d); tags are not allowed"
                           % (TEMPLATE_FILE_NAME, event.start_mark.line + 1))
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
            if depth > MAX_DEPTH:
                raise _Refused("%s nests deeper than %d levels" % (TEMPLATE_FILE_NAME, MAX_DEPTH))
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1


def _scan_nodes(node) -> None:
    """Keys must be strings and appear once; a whole number must be plain decimal digits."""
    if node is None:
        return
    if isinstance(node, yaml.MappingNode):
        seen = set()
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != STR_TAG:
                raise _Refused("%s has a key that is not a plain string (line %d); the merge key '<<' is refused too"
                               % (TEMPLATE_FILE_NAME, key.start_mark.line + 1))
            if key.value in seen:
                raise _Refused("%s has the key %s twice (line %d)"
                               % (TEMPLATE_FILE_NAME, _show(key.value), key.start_mark.line + 1))
            seen.add(key.value)
            _scan_nodes(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _scan_nodes(item)
    elif node.tag == INT_TAG and not PLAIN_INT_RE.fullmatch(node.value):
        raise _Refused("%s has the number %s (line %d); write a whole number in plain decimal digits"
                       % (TEMPLATE_FILE_NAME, _show(node.value), node.start_mark.line + 1))


# -- small checks, shared with the settings and the compose writer -----------------


def _show(value) -> str:
    """A value or a name as it appears in a sentence: bounded, whatever its size."""
    text = repr(value if not isinstance(value, str) else value[:MAX_SHOWN + 1])
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN - 3] + "..."


def _name(name) -> str:
    text = str(name)
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN - 3] + "..."


def _got(value) -> str:
    text = "got %s" % _show(value)
    if isinstance(value, str) and value.isdigit():
        text += "; a number is written without quotes"
    return text


def _whole(value, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _is_str(value) -> bool:
    return isinstance(value, str)


def _has_bad_character(value: str) -> bool:
    return any(unicodedata.category(c) in BAD_CATEGORIES for c in value)


def _one_line(value) -> bool:
    """One line of text: a tab is fine; a line break or any other control character is not."""
    return _is_str(value) and len(value) <= MAX_VALUE and not _has_bad_character(value.replace("\t", ""))


def worst_length(text: str) -> int:
    """The longest `text` can be once its placeholders are filled in, for any slot and host name."""
    widths = {"{slot}": WORST_SLOT, "{slot_host}": WORST_HOST, "{slot_url}": WORST_URL}
    return len(BRACE_RE.sub(lambda m: "x" * widths.get(m.group(0), 1), text))


def _text_ok(value) -> bool:
    """A string of a command or a check: any text but NUL, lone surrogates and the like (a newline is fine)."""
    return (_is_str(value) and len(value) <= MAX_VALUE and "\x00" not in value
            and not any(unicodedata.category(c) == "Cs" for c in value))


def is_image_reference(value) -> bool:
    """A plain image reference with a tag or a digest (see IMAGE_RE)."""
    if not (_is_str(value) and len(value) <= MAX_IMAGE):
        return False
    match = IMAGE_RE.fullmatch(value)
    if not match or not ("@sha256:" in value or ":" in value.rsplit("/", 1)[-1]):
        return False
    port = match.group("port") or match.group("port2")
    return port is None or _whole(int(port), 1, 65535)


def env_name_problem(name) -> Optional[str]:
    """Why a template's `env` may not use this name, or None."""
    if not _is_str(name):
        return "must be a string"
    if name.lower().startswith(RESERVED_ENV_PREFIXES):
        return "must not begin with SLOT_, COMPOSE_ or DOCKER_; the supervisor and docker own those names"
    if not ENV_NAME_RE.fullmatch(name):
        return "must be capital letters, digits and _, starting with a letter, at most 64 characters"
    return None


def brace_problems(text: str, allowed) -> List[str]:
    """What is wrong with the braces of a value: a placeholder that does not exist, a single brace."""
    out = []
    for match in BRACE_RE.finditer(text):
        token = match.group(0)
        if token in ("{{", "}}"):
            continue
        if len(token) == 1:
            out.append("a single %s, written %s to be literal" % (token, token * 2))
        elif token[1:-1] not in allowed:
            out.append("the placeholder %s, which does not exist" % _name(token))
    return out


def expand_braces(text: str, values: Dict[str, str]) -> str:
    """Fill {slot}, {slot_host}, {slot_url}; {{ and }} are literal braces. Not str.format.

    The template check has refused every other brace already; a value that gets here anyway is a
    loud ConfigError, never a KeyError in the middle of a start.
    """
    def one(match):
        token = match.group(0)
        if token in ("{{", "}}"):
            return token[0]
        if len(token) > 2 and token[1:-1] in values:
            return values[token[1:-1]]
        raise ConfigError("the value %s cannot be filled in: %s is not a placeholder here"
                          % (_show(text), _show(token)))
    return BRACE_RE.sub(one, text)


def _container_path_problem(value) -> Optional[str]:
    """Why `value` is not a container path a template may mount, or None."""
    if not _is_str(value) or len(value) > MAX_PATH or not CONTAINER_PATH_RE.fullmatch(value):
        return "an absolute path of letters, digits and . _ @ + - with no ':' or '$', no trailing '/'"
    if any(part in (".", "..") for part in value.split("/")):
        return "a normalised path with no '.' or '..' part"
    if any(value == m or value.startswith(m + "/") for m in FORBIDDEN_MOUNTS):
        return "outside %s" % ", ".join(FORBIDDEN_MOUNTS)
    return None


def _overlap(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _seconds(text: str) -> float:
    number, unit = DURATION_RE.fullmatch(text).groups()
    return int(number) * DURATION_UNITS[unit]


class _Checker:
    def __init__(self, problems: List[str], seed_dir):
        self.problems = problems
        self.seed_dir = seed_dir

    def bad(self, sentence: str) -> None:
        if len(self.problems) >= MAX_PROBLEMS:
            self.problems.append("more refusals were not shown")
            raise _Enough()
        self.problems.append(sentence if len(sentence) <= MAX_SENTENCE else sentence[:MAX_SENTENCE - 3] + "...")

    def mapping(self, where: str, value, allowed, required=()) -> bool:
        if not isinstance(value, dict):
            self.bad("%s must be a mapping" % where)
            return False
        for key in sorted(value):
            if key not in allowed:
                self.bad("%s has an unknown key %s; the keys are %s" % (where, _show(key), ", ".join(allowed)))
        for key in required:
            if key not in value:
                self.bad("%s is missing the key %s" % (where, key))
        return True

    def string_map(self, where: str, value, name_problem, value_problem, limit: int, braces: bool) -> int:
        """A map of string to string. `name_problem(name)` and `value_problem(value)` give a reason or None.
        Returns the most characters it can be once placeholders are filled in (names and values)."""
        if not isinstance(value, dict):
            self.bad("%s must be a map of string to string" % where)
            return 0
        if len(value) > limit:
            self.bad("%s has more than %d entries" % (where, limit))
        total = 0
        for name, item in value.items():
            here = "%s.%s" % (where, _name(name))
            problem = name_problem(name)
            if problem:
                self.bad("%s name %s" % (here, problem))
            if not _is_str(item):
                self.bad('%s must be a string, got %s (quote it, for example "off")' % (here, _show(item)))
                continue
            total += len(str(name)) + (worst_length(item) if len(item) <= MAX_VALUE else len(item))
            problem = value_problem(item)
            if problem:
                self.bad("%s value %s" % (here, problem))
            elif braces:
                for brace in brace_problems(item, VALUE_PLACEHOLDERS):
                    self.bad("%s has %s; the placeholders here are {slot}, {slot_host} and {slot_url}; "
                             "write {{ and }} for literal braces" % (here, brace))
        return total

    # -- top ---------------------------------------------------------------------

    def top(self, data) -> None:
        if not self.mapping(TEMPLATE_FILE_NAME, data, TOP_KEYS, ("version", "slots", "app")):
            return
        if "version" in data and not (type(data["version"]) is int and data["version"] == FORMAT_VERSION):
            self.bad("version must be %d, the only format this server reads, %s"
                     % (FORMAT_VERSION, _got(data["version"])))
        if "slots" in data and not _whole(data["slots"], 1, MAX_SLOTS):
            self.bad("slots must be a whole number above zero and at most %d, %s" % (MAX_SLOTS, _got(data["slots"])))
        if "app" in data:
            self.app(data["app"])
        if "env" in data:
            self.env(data["env"])
        services = data.get("services", {})
        if self.mapping("services", services, tuple(services) if isinstance(services, dict) else ()):
            self.services(services)
        if "database" in data:
            self.database(data["database"], services if isinstance(services, dict) else {})

    def app(self, app) -> None:
        if not self.mapping("app", app, APP_KEYS, APP_KEYS):
            return
        if "internal_port" in app and not _whole(app["internal_port"], 1, 65535):
            self.bad("app.internal_port must be a whole number from 1 to 65535, %s" % _got(app["internal_port"]))
        path = app.get("health_path")
        if "health_path" in app and not (_is_str(path) and HEALTH_PATH_RE.fullmatch(path)):
            self.bad("app.health_path must start with '/' and hold only letters, digits and . _ ~ %% / -, "
                     "at most 200 characters, got %s" % _show(path))

    def env(self, env) -> None:
        def value_problem(value):
            if not _one_line(value):
                return ("must be one line of text with no control character (a tab is fine), at most %d characters"
                        % MAX_VALUE)
            if worst_length(value) > MAX_VALUE:
                return ("is up to %d characters after the placeholders are filled in; at most %d"
                        % (worst_length(value), MAX_VALUE))
            return None
        total = self.string_map("env", env, env_name_problem, value_problem, MAX_ENV, True)
        if total > MAX_ENV_TOTAL:
            self.bad("env is up to %d characters (names and values) after the placeholders are filled in; "
                     "at most %d" % (total, MAX_ENV_TOTAL))

    def services(self, services: dict) -> None:
        if len(services) > MAX_SERVICES:
            self.bad("services has more than %d entries" % MAX_SERVICES)
        valid = {n for n in services if n != ROUTED_PORT and SERVICE_RE.fullmatch(n)}
        seeded = False
        self.environment_total = 0
        for name, service in services.items():
            if name == ROUTED_PORT:
                self.bad("a service named %s is refused: the supervisor writes the app service itself" % ROUTED_PORT)
                continue
            if name not in valid:
                self.bad("service name %s must be a lower-case name: letters, digits and _, starting with a letter, "
                         "at most 32 characters" % _show(name))
            self.service(name, service, services, valid)
            seeded = seeded or (isinstance(service, dict) and "seed" in service)
        if self.environment_total > MAX_ENVIRONMENT_TOTAL:
            self.bad("the environment of all the services is up to %d characters after the placeholders are "
                     "filled in; at most %d" % (self.environment_total, MAX_ENVIRONMENT_TOTAL))
        self.cycles(services, valid)
        if seeded:
            problem = ("the template has no seed/ directory" if not self.seed_dir
                       else check_seed(self.seed_dir))
            if problem:
                self.bad("seed names the template's seed/ directory, but %s" % problem)

    def service(self, name: str, service, services: dict, valid) -> None:
        where = "services.%s" % _name(name)
        if not self.mapping(where, service, SERVICE_KEYS, ("image",)):
            return
        if "image" in service and not is_image_reference(service["image"]):
            self.bad("%s.image must be a plain image reference with a lower-case path and a tag or an @sha256 "
                     "digest, such as postgres:18-alpine, with no spaces or '$', got %s"
                     % (where, _show(service["image"])))
        if "command" in service:
            self.argv(where + ".command", service["command"], False)
        if "environment" in service:
            def value_problem(value):
                if not _one_line(value):
                    return ("must be one line of text with no control character (a tab is fine), at most %d "
                            "characters" % MAX_VALUE)
                if worst_length(value) > MAX_VALUE:
                    return ("is up to %d characters after the placeholders are filled in; at most %d"
                            % (worst_length(value), MAX_VALUE))
                return None
            self.environment_total += self.string_map(
                where + ".environment", service["environment"],
                lambda n: None if _is_str(n) and ENVIRONMENT_NAME_RE.fullmatch(n)
                else "must be letters, digits and _, not starting with a digit", value_problem, MAX_ENVIRONMENT, True)
        if "needs" in service:
            self.needs(where + ".needs", name, service["needs"], services)
        if "shm_size" in service:
            self.shm_size(where + ".shm_size", service["shm_size"])
        if "port" in service and not _whole(service["port"], 1, 65535):
            self.bad("%s.port must be a whole number from 1 to 65535, %s" % (where, _got(service["port"])))
        if "healthcheck" in service:
            self.healthcheck(where + ".healthcheck", service["healthcheck"])
        claimed: List[Tuple[str, str]] = []
        if "data" in service:
            self.paths(where + ".data", service["data"], MAX_DATA_PATHS, claimed)
        if "tmpfs" in service:
            self.paths(where + ".tmpfs", service["tmpfs"], MAX_TMPFS, claimed)
        if "seed" in service:
            self.seed(where + ".seed", service["seed"], claimed)

    def argv(self, where: str, value, program: bool) -> None:
        ok = (isinstance(value, list) and 1 <= len(value) <= MAX_ARGV and all(_text_ok(a) for a in value)
              and (not program or all(a for a in value)) and not (program and value[0].startswith("-")))
        if not ok:
            self.bad("%s must be a list of 1 to %d strings%s" % (
                where, MAX_ARGV, ", non-empty, a program and its arguments, and the program must not begin with '-'"
                if program else ", a program and its arguments"))

    def needs(self, where: str, own: str, needs, services: dict) -> None:
        if not isinstance(needs, list) or len(needs) > MAX_SERVICES or not all(_is_str(n) for n in needs):
            self.bad("%s must be a list of the names of other services" % where)
            return
        for need in needs:
            target = services.get(need)
            if need == own:
                self.bad("%s names the service itself" % where)
            elif need == ROUTED_PORT:
                self.bad("%s names 'app'; the app is written by the supervisor and cannot be needed" % where)
            elif not isinstance(target, dict):
                self.bad("%s names %s, which is not a service of this template" % (where, _show(need)))
            elif not _has_healthcheck(target):
                self.bad("%s names %s, which has no healthcheck (or one that is NONE); a service can wait only "
                         "for a service that reports healthy, so give %s a healthcheck"
                         % (where, _show(need), _show(need)))
        if len(set(needs)) != len(needs):
            self.bad("%s names a service twice" % where)

    def cycles(self, services: dict, valid) -> None:
        graph = {n: [m for m in s.get("needs", []) if _is_str(m) and m in valid and m != n]
                 for n, s in services.items()
                 if n in valid and isinstance(s, dict) and isinstance(s.get("needs"), list)}
        state: Dict[str, int] = {}

        def visit(node: str, trail: List[str]) -> Optional[List[str]]:
            state[node] = 1
            for nxt in graph.get(node, []):
                if state.get(nxt) == 1:
                    return trail[trail.index(nxt):] + [nxt] if nxt in trail else [node, nxt]
                if nxt not in state:
                    found = visit(nxt, trail + [nxt])
                    if found:
                        return found
            state[node] = 2
            return None
        for node in graph:
            if node not in state:
                found = visit(node, [node])
                if found:
                    self.bad("needs form a circle: %s" % " -> ".join(_name(n) for n in found[:8]))
                    return

    def shm_size(self, where: str, value) -> None:
        match = SHM_RE.fullmatch(value) if _is_str(value) else None
        if not match or int(match.group(1)) * SHM_UNITS[match.group(2)] > MAX_SHM:
            self.bad("%s must be a size such as 256m or 1g (a whole number and b, k, m or g), at most 2g, got %s"
                     % (where, _show(value)))

    def healthcheck(self, where: str, check) -> None:
        if not self.mapping(where, check, HEALTHCHECK_KEYS, ("test",)):
            return
        test = check.get("test")
        if "test" in check:
            ok = (isinstance(test, list) and 1 <= len(test) <= MAX_ARGV and all(_text_ok(t) for t in test)
                  and test[0] in HEALTH_TEST_KINDS
                  and (test[0] != "NONE" or len(test) == 1) and (test[0] != "CMD-SHELL" or len(test) == 2)
                  and (test[0] not in ("CMD", "CMD-SHELL") or len(test) >= 2))
            if not ok:
                self.bad("%s.test must be a list of strings that starts with CMD, CMD-SHELL or NONE: "
                         "CMD with its argument list, CMD-SHELL with one shell line, or NONE alone" % where)
        seconds = {}
        for key, limit in (("interval", MAX_INTERVAL), ("timeout", MAX_INTERVAL), ("start_period", MAX_START_PERIOD)):
            if key not in check:
                continue
            value = check[key]
            if not (_is_str(value) and DURATION_RE.fullmatch(value)):
                self.bad("%s.%s must be a duration such as 2s, 500ms or 1m, %s" % (where, key, _got(value)))
            elif _seconds(value) > limit:
                self.bad("%s.%s must be at most %d seconds, got %s" % (where, key, limit, value))
            elif _seconds(value) == 0 and key != "start_period":
                self.bad("%s.%s must not be zero: docker reads a zero as its default of 30 seconds, so write the "
                         "number you mean (only start_period may be 0s)" % (where, key))
            else:
                seconds[key] = _seconds(value)
        retries = check.get("retries", DEFAULT_RETRIES)
        if "retries" in check and not _whole(retries, 1, 1000):
            self.bad("%s.retries must be a whole number from 1 to 1000, %s" % (where, _got(retries)))
        elif _whole(retries, 1, 1000):
            each = seconds.get("interval", DEFAULT_INTERVAL) + seconds.get("timeout", DEFAULT_TIMEOUT)
            wait = seconds.get("start_period", 0) + retries * each
            if wait > MAX_HEALTH_WAIT:
                self.bad("%s would wait up to %d seconds before calling the service unhealthy (start_period + "
                         "retries x (interval + timeout), %d s each where left out); at most %d"
                         % (where, wait, DEFAULT_INTERVAL, MAX_HEALTH_WAIT))

    def paths(self, where: str, paths, limit: int, claimed: List[Tuple[str, str]]) -> None:
        if not isinstance(paths, list) or len(paths) > limit:
            self.bad("%s must be a list of at most %d absolute container paths" % (where, limit))
            return
        key = where.rsplit(".", 1)[1]
        for path in paths:
            problem = _container_path_problem(path)
            if problem:
                self.bad("%s has %s, which is not an absolute container path: %s" % (where, _show(path), problem))
                continue
            clash = next((k for k, other in claimed if _overlap(path, other)), None)
            if clash is not None:
                self.bad("%s has %s, which is the same as or inside (or holds) another path of this service "
                         "(%s)" % (where, path, clash))
            else:
                claimed.append((key, path))

    def seed(self, where: str, seed, claimed: List[Tuple[str, str]]) -> None:
        if not self.mapping(where, seed, SEED_KEYS, SEED_KEYS):
            return
        if "mount" in seed:
            problem = _container_path_problem(seed["mount"])
            if problem:
                self.bad("%s.mount must be an absolute container path: %s, got %s" % (where, problem, _show(seed["mount"])))
            elif any(_overlap(seed["mount"], path) for _, path in claimed):
                self.bad("%s.mount %s overlaps a data or tmpfs path of the same service" % (where, seed["mount"]))
        if "command" in seed:
            self.argv(where + ".command", seed["command"], True)

    def database(self, pattern, services: dict) -> None:
        if not (_is_str(pattern) and DATABASE_RE.fullmatch(pattern) and not _has_bad_character(pattern)):
            self.bad("database must be one string of at most 500 characters with no spaces, got %s" % _show(pattern))
            return
        valid = {n: s for n, s in services.items()
                 if n != ROUTED_PORT and SERVICE_RE.fullmatch(n) and isinstance(s, dict)}
        with_port = {n for n, s in valid.items() if "port" in s}
        known = {"host", "slot", "port_" + ROUTED_PORT} | {"port_" + n for n in with_port}
        for token in PLACEHOLDER_RE.findall(pattern):
            inner = token[1:-1]
            if inner in known:
                continue
            if inner.startswith("port_") and inner[5:] in valid:
                self.bad("database uses %s, but the service %s has no port; add `port:` to that service"
                         % (token, inner[5:]))
            else:
                self.bad("database uses the placeholder %s, which does not exist; the placeholders are %s"
                         % (_name(token), ", ".join("{%s}" % k for k in sorted(known))))
        if re.search(r"[{}]", PLACEHOLDER_RE.sub("", pattern)):
            self.bad("database has a '{' or '}' that is not a placeholder")

    # -- the result --------------------------------------------------------------

    def build(self, data: dict, project: str, directory: str) -> Template:
        services = []
        for name, raw in data.get("services", {}).items():   # a dict keeps the order of the file
            seed = raw.get("seed")
            services.append(Service(
                name=name, image=raw["image"],
                command=tuple(raw["command"]) if "command" in raw else None,
                environment=dict(raw.get("environment", {})), needs=tuple(raw.get("needs", [])),
                shm_size=raw.get("shm_size"), tmpfs=tuple(raw.get("tmpfs", [])), port=raw.get("port"),
                healthcheck=dict(raw["healthcheck"]) if "healthcheck" in raw else None,
                data=tuple(raw.get("data", [])),
                seed=Seed(seed["mount"], tuple(seed["command"])) if seed else None))
        return Template(project=project, directory=directory, slots=data["slots"],
                        internal_port=data["app"]["internal_port"], health_path=data["app"]["health_path"],
                        env=dict(data.get("env", {})), services=tuple(services), database=data.get("database"))


def _has_healthcheck(service: dict) -> bool:
    check = service.get("healthcheck")
    test = check.get("test") if isinstance(check, dict) else None
    return isinstance(test, list) and bool(test) and test[0] != "NONE"


def format_database(pattern: str, host: str, slot: str, ports: dict) -> str:
    """Fill {host}, {slot} and {port_<name>} in a template's database string, and nothing else."""
    values = {"host": host, "slot": slot}
    values.update({"port_" + name: port for name, port in ports.items()})
    return PLACEHOLDER_RE.sub(lambda match: str(values[match.group(0)[1:-1]]), pattern)
