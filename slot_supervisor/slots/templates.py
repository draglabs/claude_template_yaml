"""A project's slot template: <templates_dir>/<project>/slot.yaml and an optional seed/ directory.

A template is written by a project and runs docker on a server every project
shares, so every value in it is treated as hostile. Nothing here trusts a
type, a shape or a character: the file is read with a safe loader after a
scan of its events, every key at every level is on a list, and every value
has a pattern. Everything wrong is collected, so a caller sees all refusals.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import yaml

from .errors import NotFound, TemplateInvalid
from .runtime import SEED_DIR_NAME

TEMPLATE_FILE_NAME = "slot.yaml"
ROUTED_PORT = "app"  # the port name the proxy sends the slot's host name to
FORMAT_VERSION = 1

MAX_FILE_BYTES = 64 * 1024   # a slot.yaml over this is refused before it is parsed
MAX_DEPTH = 8                # nesting of mappings and lists; the real format needs 5
MAX_SLOTS = 1000
MAX_SERVICES = 16
MAX_DATA_PATHS = 16
MAX_ENV = 64
MAX_ENVIRONMENT = 128
MAX_VALUE = 4096
MAX_PATH = 255
MAX_ARGV = 64

# A plain image reference: [registry[:port]/]path[/path][:tag][@sha256:<64 hex>], and it
# must carry a tag or a digest. No whitespace, no "$", no leading "-", at most 255 characters.
_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_DOMAIN = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*(?::[0-9]{1,5})?"
IMAGE_RE = re.compile(r"(?:%s/)?%s(?:/%s)*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[a-f0-9]{64})?"
                      % (_DOMAIN, _COMPONENT, _COMPONENT))
MAX_IMAGE = 255

SERVICE_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")   # also the suffix of SLOT_PORT_<NAME>
ENV_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
ENVIRONMENT_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
RESERVED_ENV_PREFIXES = ("SLOT_", "COMPOSE_", "DOCKER_", "LD_")   # the supervisor's, docker's, the loader's
RESERVED_ENV_NAMES = ("PATH", "HOME", "SHELL", "USER", "IFS", "PWD")
# A value of `env` lands in an env file that compose reads (see _env_value_ok).
CONTAINER_PATH_RE = re.compile(r"/[A-Za-z0-9._@+-]+(?:/[A-Za-z0-9._@+-]+)*")
FORBIDDEN_MOUNTS = ("/proc", "/sys", "/dev")
DURATION_RE = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:ms|s|m|h)")
HEALTH_PATH_RE = re.compile(r"/[A-Za-z0-9._~%/-]{0,199}")
HEALTH_TEST_KINDS = ("CMD", "CMD-SHELL", "NONE")
DATABASE_RE = re.compile(r"[^\s]{1,500}")
PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")
STR_TAG = "tag:yaml.org,2002:str"
INT_TAG = "tag:yaml.org,2002:int"
PLAIN_INT_RE = re.compile(r"[-+]?(?:0|[1-9][0-9]{0,17})")

TOP_KEYS = ("version", "slots", "app", "env", "services", "database")
APP_KEYS = ("internal_port", "health_path")
SERVICE_KEYS = ("image", "environment", "port", "healthcheck", "data", "seed")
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
    environment: Dict[str, str]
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
    services: Tuple[Service, ...]
    database: Optional[str]

    @property
    def ports(self) -> List[str]:
        """Port names: app, then every service that publishes one."""
        return [ROUTED_PORT] + [s.name for s in self.services if s.port is not None]

    @property
    def seed_service(self) -> Optional[Service]:
        return next((s for s in self.services if s.seed is not None), None)


# -- loading ---------------------------------------------------------------------


def load_template(templates_dir: str, project: str) -> Template:
    directory = os.path.join(templates_dir, project)
    path = os.path.join(directory, TEMPLATE_FILE_NAME)
    if not os.path.lexists(path):
        raise NotFound("project %r has no slot template (%s is missing)" % (project, path))
    seed_dir = os.path.join(directory, SEED_DIR_NAME)
    return parse_template(_read_file(path), project, directory, os.path.lexists(seed_dir) and seed_dir, path)


def _read_file(path: str) -> bytes:
    """The file's bytes, refusing a link, a non-file and a file over the size limit before parsing."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise TemplateInvalid(path, ["%s cannot be read as a plain file (%s)" % (TEMPLATE_FILE_NAME, exc.strerror)])
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise TemplateInvalid(path, ["%s must be a regular file" % TEMPLATE_FILE_NAME])
        data = handle.read(MAX_FILE_BYTES + 1)
    return data


def parse_template(data: bytes, project: str, directory: str, seed_dir, source: str) -> Template:
    """Check a slot.yaml whole. `seed_dir` is the template's seed/ path, or falsy when it has none.

    Raises TemplateInvalid carrying every refusal sentence.
    """
    problems: List[str] = []
    top = _read_yaml(data, problems)
    if top is not None:
        _Checker(problems, seed_dir).top(top)
    if problems:
        raise TemplateInvalid(source, problems)
    return _Checker(problems, seed_dir).build(top, project, directory)


class _Refused(Exception):
    pass


def _read_yaml(data: bytes, problems: List[str]):
    """The parsed document, or None with the reason in `problems`."""
    try:
        if len(data) > MAX_FILE_BYTES:
            raise _Refused("%s is over %d bytes; a template is small" % (TEMPLATE_FILE_NAME, MAX_FILE_BYTES))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise _Refused("%s is not UTF-8 text" % TEMPLATE_FILE_NAME)
        _scan_events(text)
        _scan_nodes(yaml.compose(text, Loader=yaml.SafeLoader))
        return yaml.safe_load(text)
    except _Refused as exc:
        problems.append(str(exc))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = " at line %d" % (mark.line + 1) if mark is not None else ""
        problems.append("%s is not valid YAML%s: %s" % (TEMPLATE_FILE_NAME, where,
                                                       getattr(exc, "problem", None) or "syntax error"))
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


# -- checking --------------------------------------------------------------------


def _show(value) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _whole(value, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _is_str(value) -> bool:
    return isinstance(value, str)


def _printable(value: str) -> bool:
    return value.isprintable()


def _env_value_ok(value) -> bool:
    return (_is_str(value) and len(value) <= MAX_VALUE and value == value.strip()
            and value.isprintable() and value.isascii() and not any(c in value for c in "$\"'\\`#"))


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


class _Checker:
    def __init__(self, problems: List[str], seed_dir):
        self.problems = problems
        self.seed_dir = seed_dir

    def bad(self, sentence: str) -> None:
        self.problems.append(sentence)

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

    def string_map(self, where: str, value, name_ok, name_rule: str, value_ok, value_rule: str, limit: int):
        if not isinstance(value, dict):
            self.bad("%s must be a map of string to string" % where)
            return
        if len(value) > limit:
            self.bad("%s has more than %d entries" % (where, limit))
        for name, item in value.items():
            if not name_ok(name):
                self.bad("%s name %s must be %s" % (where, _show(name), name_rule))
            if not _is_str(item):
                self.bad('%s value of %s must be a string, got %s (quote it, for example "off")'
                         % (where, name, _show(item)))
            elif not value_ok(item):
                self.bad("%s value of %s must be %s" % (where, name, value_rule))

    # -- top ---------------------------------------------------------------------

    def top(self, data) -> None:
        if not self.mapping(TEMPLATE_FILE_NAME, data, TOP_KEYS, ("version", "slots", "app")):
            return
        if "version" in data and not (type(data["version"]) is int and data["version"] == FORMAT_VERSION):
            self.bad("version must be %d, the only format this server reads, got %s"
                     % (FORMAT_VERSION, _show(data["version"])))
        if "slots" in data and not _whole(data["slots"], 1, MAX_SLOTS):
            self.bad("slots must be a whole number above zero and at most %d, got %s"
                     % (MAX_SLOTS, _show(data["slots"])))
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
            self.bad("app.internal_port must be a whole number from 1 to 65535, got %s" % _show(app["internal_port"]))
        path = app.get("health_path")
        if "health_path" in app and not (_is_str(path) and HEALTH_PATH_RE.fullmatch(path)):
            self.bad("app.health_path must start with '/' and hold only letters, digits and . _ ~ %% / -, "
                     "at most 200 characters, got %s" % _show(path))

    def env(self, env) -> None:
        self.string_map("env", env, lambda n: _is_str(n) and bool(ENV_NAME_RE.fullmatch(n)),
                        "a name of capital letters, digits and _, starting with a letter", _env_value_ok,
                        "printable ASCII of at most %d characters with no '$', quote, backslash, backtick or '#' "
                        "and no space at either end" % MAX_VALUE, MAX_ENV)
        if not isinstance(env, dict):
            return
        for name in sorted(n for n in env if _is_str(n)):
            if name.startswith(RESERVED_ENV_PREFIXES):
                self.bad("env name %s must not begin with SLOT_, COMPOSE_, DOCKER_ or LD_; "
                         "the supervisor and docker own those names" % name)
            elif name in RESERVED_ENV_NAMES:
                self.bad("env name %s is reserved (%s)" % (name, ", ".join(RESERVED_ENV_NAMES)))

    def services(self, services: dict) -> None:
        if len(services) > MAX_SERVICES:
            self.bad("services has more than %d entries" % MAX_SERVICES)
        seeded = []
        for name, service in services.items():
            if name == ROUTED_PORT:
                self.bad("a service named %s is refused: the supervisor writes the app service itself" % ROUTED_PORT)
            elif not SERVICE_RE.fullmatch(name):
                self.bad("service name %s must be a lower-case name: letters, digits and _, starting with a letter, "
                         "at most 32 characters" % _show(name))
            self.service(name, service)
            if isinstance(service, dict) and "seed" in service:
                seeded.append(name)
        if len(seeded) > 1:
            self.bad("seed is on %s; at most one service may have one" % " and ".join(seeded))
        if seeded and not (self.seed_dir and _seed_dir_ok(self.seed_dir)):
            self.bad("seed names the template's seed/ directory, but the template has no seed/ directory "
                     "of plain files (links are refused)")

    def service(self, name: str, service) -> None:
        where = "services.%s" % name
        if not self.mapping(where, service, SERVICE_KEYS, ("image",)):
            return
        image = service.get("image")
        if "image" in service and not (_is_str(image) and len(image) <= MAX_IMAGE and IMAGE_RE.fullmatch(image)
                                       and ("@sha256:" in image or _has_tag(image))):
            self.bad("%s.image must be a plain image reference with a tag or an @sha256 digest, such as "
                     "postgres:18-alpine, with no spaces or '$', got %s" % (where, _show(image)))
        if "environment" in service:
            self.string_map(where + ".environment", service["environment"],
                            lambda n: _is_str(n) and bool(ENVIRONMENT_NAME_RE.fullmatch(n)),
                            "letters, digits and _, not starting with a digit", lambda v: len(v) <= MAX_VALUE and _printable(v),
                            "printable text of at most %d characters on one line" % MAX_VALUE, MAX_ENVIRONMENT)
        if "port" in service and not _whole(service["port"], 1, 65535):
            self.bad("%s.port must be a whole number from 1 to 65535, got %s" % (where, _show(service["port"])))
        if "healthcheck" in service:
            self.healthcheck(where + ".healthcheck", service["healthcheck"])
        paths = []
        if "data" in service:
            paths = self.data(where + ".data", service["data"])
        if "seed" in service:
            self.seed(where + ".seed", service["seed"], paths)

    def healthcheck(self, where: str, check) -> None:
        if not self.mapping(where, check, HEALTHCHECK_KEYS, ("test",)):
            return
        test = check.get("test")
        if "test" in check:
            ok = (isinstance(test, list) and 1 <= len(test) <= MAX_ARGV and all(_is_str(t) for t in test)
                  and test[0] in HEALTH_TEST_KINDS and all(len(t) <= MAX_VALUE and "\x00" not in t for t in test)
                  and (test[0] != "NONE" or len(test) == 1) and (test[0] != "CMD-SHELL" or len(test) == 2)
                  and (test[0] not in ("CMD", "CMD-SHELL") or len(test) >= 2))
            if not ok:
                self.bad("%s.test must be a list of strings that starts with CMD, CMD-SHELL or NONE: "
                         "CMD with its argument list, CMD-SHELL with one shell line, or NONE alone" % where)
        for key in ("interval", "timeout", "start_period"):
            if key in check and not (_is_str(check[key]) and DURATION_RE.fullmatch(check[key])):
                self.bad("%s.%s must be a duration such as 2s, 500ms, 1m or 1h, got %s" % (where, key, _show(check[key])))
        if "retries" in check and not _whole(check["retries"], 1, 1000):
            self.bad("%s.retries must be a whole number from 1 to 1000, got %s" % (where, _show(check["retries"])))

    def data(self, where: str, data) -> List[str]:
        if not isinstance(data, list) or len(data) > MAX_DATA_PATHS:
            self.bad("%s must be a list of at most %d absolute container paths" % (where, MAX_DATA_PATHS))
            return []
        good = []
        for path in data:
            problem = _container_path_problem(path)
            if problem:
                self.bad("%s has %s, which is not an absolute container path: %s" % (where, _show(path), problem))
            elif any(_overlap(path, other) for other in good):
                self.bad("%s has %s, which is the same as or inside another data path" % (where, path))
            else:
                good.append(path)
        return good

    def seed(self, where: str, seed, data_paths: List[str]) -> None:
        if not self.mapping(where, seed, SEED_KEYS, SEED_KEYS):
            return
        if "mount" in seed:
            problem = _container_path_problem(seed["mount"])
            if problem:
                self.bad("%s.mount must be an absolute container path: %s, got %s" % (where, problem, _show(seed["mount"])))
            elif any(_overlap(seed["mount"], path) for path in data_paths):
                self.bad("%s.mount %s overlaps a data path of the same service" % (where, seed["mount"]))
        command = seed.get("command")
        if "command" in seed:
            ok = (isinstance(command, list) and 1 <= len(command) <= MAX_ARGV
                  and all(_is_str(a) and a and len(a) <= MAX_VALUE and "\x00" not in a for a in command)
                  and not command[0].startswith("-"))
            if not ok:
                self.bad("%s.command must be a list of 1 to %d non-empty strings, a program and its arguments, "
                         "and the program must not begin with '-'" % (where, MAX_ARGV))

    def database(self, pattern, services: dict) -> None:
        if not (_is_str(pattern) and DATABASE_RE.fullmatch(pattern) and _printable(pattern)):
            self.bad("database must be one string of at most 500 characters with no spaces, got %s" % _show(pattern))
            return
        known = {"host", "slot", "port_" + ROUTED_PORT}
        known |= {"port_" + n for n, s in services.items() if isinstance(s, dict) and "port" in s}
        for token in PLACEHOLDER_RE.findall(pattern):
            if token[1:-1] not in known:
                self.bad("database uses the placeholder %s, which does not exist; the placeholders are %s"
                         % (token, ", ".join("{%s}" % k for k in sorted(known))))
        if re.search(r"[{}]", PLACEHOLDER_RE.sub("", pattern)):
            self.bad("database has a '{' or '}' that is not a placeholder")

    # -- the result --------------------------------------------------------------

    def build(self, data: dict, project: str, directory: str) -> Template:
        services = []
        for name, raw in data.get("services", {}).items():
            seed = raw.get("seed")
            services.append(Service(
                name=name, image=raw["image"], environment=dict(raw.get("environment", {})), port=raw.get("port"),
                healthcheck=dict(raw["healthcheck"]) if "healthcheck" in raw else None,
                data=tuple(raw.get("data", [])),
                seed=Seed(seed["mount"], tuple(seed["command"])) if seed else None))
        return Template(project=project, directory=directory, slots=data["slots"],
                        internal_port=data["app"]["internal_port"], health_path=data["app"]["health_path"],
                        env=dict(data.get("env", {})), services=tuple(services), database=data.get("database"))


def _has_tag(image: str) -> bool:
    """A tag is a ':' after the last '/' (before it, ':' is a registry port)."""
    return ":" in image.rsplit("/", 1)[-1]


def _seed_dir_ok(seed_dir: str) -> bool:
    """A real directory holding only directories and regular files: no link, no device, no socket."""
    try:
        if not stat.S_ISDIR(os.lstat(seed_dir).st_mode):
            return False
        for root, dirs, files in os.walk(seed_dir):
            for entry in dirs + files:
                mode = os.lstat(os.path.join(root, entry)).st_mode
                if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                    return False
    except OSError:
        return False
    return True


def format_database(pattern: str, host: str, slot: str, ports: dict) -> str:
    """Fill {host}, {slot} and {port_<name>} in a template's database string, and nothing else."""
    values = {"host": host, "slot": slot}
    values.update({"port_" + name: port for name, port in ports.items()})
    return PLACEHOLDER_RE.sub(lambda match: str(values[match.group(0)[1:-1]]), pattern)
