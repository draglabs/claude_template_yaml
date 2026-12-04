"""The contract: request, check, reset, release, list, reap.

The supervisor keeps no record of its own. Every call rebuilds the picture
from the labels on what is actually running.
"""
from __future__ import annotations

import itertools
import json
import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

from .config import ADMIN, Settings
from .compose import compose_data
from .errors import (ConfigError, Forbidden, Invalid, NotFound, ProjectCapReached, RuntimeFailed,
                     ServerLimitReached, SlotError)
from .runtime import (COMPOSE_FILE_NAME, ENV_FILE_NAME, OVERRIDE_FILE_NAME, PROJECT_ENV_FILE_NAME,
                      SEED_DIR_NAME, Runtime)
from .templates import ROUTED_PORT, Template, expand_braces, format_database, load_template

PROJECT_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
NUMBER_RE = re.compile(r"^[1-9][0-9]*$")
MAX_DNS_LABEL = 63  # a slot name is the first label of the slot's host name
TEXT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:#/@-]{0,99}$")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
LABEL_PREFIX = "slots."


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def _parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


def parse_slot_name(name: str) -> Tuple[str, int]:
    project, _, number = name.rpartition("-") if isinstance(name, str) else ("", "", "")
    if not PROJECT_RE.match(project) or not NUMBER_RE.match(number):
        raise Invalid("a slot name is <project>-<number>, got %r" % (name,))
    # PROJECT_RE and NUMBER_RE leave only lower-case letters, digits and inner hyphens.
    if len(name) > MAX_DNS_LABEL:
        raise Invalid("a slot name is part of a host name, so at most %d characters; %r has %d"
                      % (MAX_DNS_LABEL, name, len(name)))
    return project, int(number)


@dataclass(frozen=True)
class Slot:
    """One running slot, exactly as its container labels describe it."""
    project: str
    number: int
    ticket: str
    agent: str
    started_at: datetime
    expires_at: datetime
    ports: Dict[str, int]
    deploy_user: str
    health_path: str
    database: str  # "" when the template names none
    # Not in the labels (a label is visible to everyone who can run docker ps): the supervisor's own env
    # and the project's env are in the slot's files. Filled in at start; empty when read from labels.
    env: Dict[str, str] = field(default_factory=dict)
    project_env: Dict[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return "%s-%d" % (self.project, self.number)

    def to_labels(self) -> Dict[str, str]:
        values = {
            "slot": self.name, "project": self.project, "number": str(self.number),
            "ticket": self.ticket, "agent": self.agent,
            "started_at": _format_time(self.started_at), "expires_at": _format_time(self.expires_at),
            "ports": json.dumps(self.ports, sort_keys=True),
            "deploy_user": self.deploy_user, "health_path": self.health_path, "database": self.database,
        }
        return {LABEL_PREFIX + key: value for key, value in values.items()}

    @classmethod
    def from_labels(cls, labels: Dict[str, str]) -> "Slot":
        name = labels.get(LABEL_PREFIX + "slot")
        if LABEL_PREFIX + "broken" in labels:
            raise RuntimeFailed("slot %r cannot be read: %s" % (name, labels[LABEL_PREFIX + "broken"]))

        def get(key, convert=str):
            try:
                return convert(labels[LABEL_PREFIX + key])
            except (KeyError, ValueError, TypeError) as exc:
                raise RuntimeFailed("slot %r has a broken label %s%s (%s)" % (name, LABEL_PREFIX, key, exc))
        return cls(
            project=get("project"), number=get("number", int), ticket=get("ticket"), agent=get("agent"),
            started_at=get("started_at", _parse_time), expires_at=get("expires_at", _parse_time),
            ports=get("ports", _ports), deploy_user=get("deploy_user"), health_path=get("health_path"),
            database=get("database"))


def _ports(text: str) -> Dict[str, int]:
    ports = json.loads(text)
    if not (isinstance(ports, dict) and all(isinstance(k, str) and isinstance(v, int) for k, v in ports.items())):
        raise ValueError("not a map of name to port")
    return ports


class Supervisor:
    def __init__(self, settings: Settings, runtime: Runtime, clock: Callable[[], datetime] = utc_now):
        self.settings = settings
        self.runtime = runtime
        self.clock = clock

    # -- the six verbs ---------------------------------------------------------

    def request(self, project: str, ticket: str, agent: str, scope: str = ADMIN) -> dict:
        if not isinstance(project, str) or not PROJECT_RE.match(project):
            raise Invalid("project must be a lower-case name such as 'thankmu', got %r" % (project,))
        _check_text("ticket", ticket)
        _check_text("agent", agent)
        _authorize(scope, project)
        with self.runtime.lock():
            self._reap()
            slots, broken = self._scan()
            for slot in slots:
                if slot.project == project and slot.ticket == ticket:
                    return dict(self._describe(slot, detail=True), created=False)
            template = load_template(self.settings.templates_dir, project)
            parse_slot_name("%s-%d" % (project, template.slots))  # every name this project can get
            # A slot that cannot be read still exists: its number is taken and it counts toward both limits.
            taken = {slot.number for slot in slots if slot.project == project}
            taken |= {number for owner, number in map(_owner, broken) if owner == project}
            if len(taken) >= template.slots:
                raise ProjectCapReached("project %s already runs its %d slots (the template's `slots`)"
                                        % (project, template.slots))
            if len(slots) + len(broken) >= self.settings.max_running:
                raise ServerLimitReached("this server already runs its limit of %d slots"
                                         % self.settings.max_running)
            number = next(n for n in itertools.count(1) if n not in taken)
            slot = self._new_slot(template, number, ticket, agent, slots)
            self._start(slot, template)
            return dict(self._describe(slot, detail=True), created=True)

    def check(self, name: str, scope: str = ADMIN) -> dict:
        project, number = parse_slot_name(name)
        _authorize(scope, project)
        running, broken = self._scan()
        if name in broken:
            raise RuntimeFailed(broken[name])
        slot = next((candidate for candidate in running if candidate.name == name), None)
        if slot is not None:
            return self._describe(slot, detail=True)
        template = load_template(self.settings.templates_dir, project)
        if number > template.slots:
            raise NotFound("project %s has slots 1 to %d; %s does not exist" % (project, template.slots, name))
        return {"slot": name, "project": project, "number": number, "state": "stopped",
                "ticket": None, "agent": None, "started_at": None, "expires_at": None}

    def reset(self, name: str, scope: str = ADMIN) -> dict:
        project, _ = parse_slot_name(name)
        _authorize(scope, project)
        with self.runtime.lock():
            slot = self._find(name)
            if slot is None:
                raise NotFound("slot %s is not running; request one instead" % name)
            # The template as it is now, which may differ from the one the slot started with.
            template = load_template(self.settings.templates_dir, project)
            if slot.number > template.slots:
                raise ConfigError("the template of project %s now has %d slots, so %s cannot be reset; release it"
                                  % (project, template.slots, name))
            others = [other for other in self._running() if other.name != name]
            # The start time and the expiry do not move; the ports stay where the template still has them.
            fresh = replace(self._new_slot(template, slot.number, slot.ticket, slot.agent, others, keep=slot.ports),
                            started_at=slot.started_at, expires_at=slot.expires_at)
            self.runtime.stop(name, self._slot_dir(name))
            self._start(fresh, template)
            return self._describe(fresh, detail=True)

    def release(self, name: str, scope: str = ADMIN) -> None:
        project, _ = parse_slot_name(name)
        _authorize(scope, project)
        with self.runtime.lock():
            slots, broken = self._scan()
            if name in broken or any(slot.name == name for slot in slots):
                self._stop(name)

    def list(self, scope: str = ADMIN, project: Optional[str] = None) -> dict:
        if project is not None:
            _authorize(scope, project)
        running, broken = self._scan()
        slots = [slot for slot in running
                 if (scope == ADMIN or slot.project == scope) and (project is None or slot.project == project)]
        out = {"now": _format_time(self.clock()), "max_running": self.settings.max_running,
               "slots": [self._describe(slot, detail=False) for slot in slots]}
        mine = [{"slot": name, "error": error} for name, error in sorted(broken.items())
                if scope == ADMIN or _owner(name)[0] == scope]
        if mine:   # slots that exist but cannot be read; release one by name to clear it
            out["broken"] = mine
        return out

    def reap(self, scope: str = ADMIN) -> dict:
        if scope != ADMIN:
            raise Forbidden("only the admin token may reap")
        with self.runtime.lock():
            return self._reap()

    # -- internals -------------------------------------------------------------

    def _scan(self) -> Tuple[List[Slot], Dict[str, str]]:
        """The slots that can be read, and by name the ones that cannot (with why). One slot with
        broken labels never stops anything for the others."""
        slots, broken = [], {}
        for labels in self.runtime.list_running():
            try:
                slots.append(Slot.from_labels(labels))
            except RuntimeFailed as exc:
                broken[str(labels.get(LABEL_PREFIX + "slot", "?"))[:100]] = str(exc)
        return sorted(slots, key=lambda slot: (slot.project, slot.number)), broken

    def _running(self) -> List[Slot]:
        return self._scan()[0]

    def _find(self, name: str) -> Optional[Slot]:
        for slot in self._running():
            if slot.name == name:
                return slot
        return None

    def _slot_dir(self, name: str) -> str:
        return os.path.join(self.settings.work_dir, name)

    def _reap(self) -> dict:
        now, stopped, failed = self.clock(), [], []
        running, broken = self._scan()
        for slot in running:
            if slot.expires_at <= now:
                try:
                    self._stop(slot.name)
                    stopped.append(slot.name)
                except SlotError as exc:
                    failed.append({"slot": slot.name, "error": str(exc)})
        for name, error in sorted(broken.items()):   # its expiry is unknown, so it is named, not guessed at
            failed.append({"slot": name, "error": "%s; `slot release %s` stops it" % (error, name)})
        return {"stopped": stopped, "failed": failed}

    def _stop(self, name: str) -> None:
        self.runtime.stop(name, self._slot_dir(name))
        self.runtime.remove_route(name)

    def _new_slot(self, template: Template, number: int, ticket: str, agent: str, running: List[Slot],
                  keep: Optional[Dict[str, int]] = None) -> Slot:
        """A slot from the template. `running` is every other slot; `keep` is ports to reuse by name."""
        keep = {name: port for name, port in (keep or {}).items() if name in template.ports}
        used = {port for slot in running for port in slot.ports.values()}
        free = (p for p in range(self.settings.port_low, self.settings.port_high + 1)
                if p not in used and p not in keep.values())
        ports = {}
        for port_name in template.ports:
            port = keep[port_name] if port_name in keep else next(free, None)
            if port is None:
                raise ServerLimitReached("no free port left in %d-%d"
                                         % (self.settings.port_low, self.settings.port_high))
            ports[port_name] = port
        name = "%s-%d" % (template.project, number)
        slot_dir = self._slot_dir(name)
        compose_files = [os.path.join(slot_dir, COMPOSE_FILE_NAME), os.path.join(slot_dir, OVERRIDE_FILE_NAME)]
        values = {"slot": name, "slot_host": self._host(name), "slot_url": self._url(name)}
        # The project's env is its own: a file for the builder's deploy, never a label and never the
        # supervisor's. The supervisor's env has only its own names.
        project_env = {key: expand_braces(value, values) for key, value in template.env.items()}
        env = {
            "COMPOSE_PROJECT_NAME": name,
            "COMPOSE_FILE": os.pathsep.join(compose_files),
            "SLOT_NAME": name,
            "SLOT_PROJECT": template.project,
            "SLOT_NUMBER": str(number),
            "SLOT_HOST": self._host(name),
            "SLOT_URL": self._url(name),
            "SLOT_INTERNAL_PORT": str(template.internal_port),
            "SLOT_UPSTREAM_HOST": self.settings.upstream_host,
            "SLOT_DIR": slot_dir,
        }
        env.update({"SLOT_PORT_" + key.upper(): str(port) for key, port in ports.items()})
        database = ""
        if template.database is not None:
            database = format_database(template.database, self.settings.ssh_host, name, ports)
        started = self.clock().replace(microsecond=0)
        return Slot(project=template.project, number=number, ticket=ticket, agent=agent,
                    started_at=started, expires_at=started + self.settings.ttl, ports=ports, env=env, project_env=project_env,
                    deploy_user=self.settings.deploy_user, health_path=template.health_path, database=database)

    def _start(self, slot: Slot, template: Template) -> None:
        """Start, seed, route. A slot that fails half way is taken down again."""
        slot_dir = self._slot_dir(slot.name)
        seeded = template.seeded
        values = {"slot": slot.name, "slot_host": self._host(slot.name), "slot_url": self._url(slot.name)}
        try:
            compose = compose_data(template, slot.ports, self.settings.upstream_host, slot_dir,
                                   self.settings.placeholder_image, self.settings.placeholder_port_env, values)
            seed_from = os.path.join(template.directory, SEED_DIR_NAME) if seeded else None
            self.runtime.start(slot.name, slot_dir, compose, slot.env, slot.project_env, slot.to_labels(), seed_from)
            for service in seeded:  # in the order the services are written in slot.yaml
                self.runtime.seed(slot.name, slot_dir, service.name, list(service.seed.command), slot.env)
            self.runtime.write_route(slot.name, self._host(slot.name), slot.ports[ROUTED_PORT])
        except Exception as failure:
            try:
                if any(labels.get(LABEL_PREFIX + "slot") == slot.name for labels in self.runtime.list_running()):
                    self.runtime.stop(slot.name, self._slot_dir(slot.name))
                self.runtime.remove_route(slot.name)
            except Exception as second:
                raise RuntimeFailed("starting %s failed (%s) and so did cleaning up after it (%s)"
                                    % (slot.name, failure, second)) from failure
            raise

    def _host(self, name: str) -> str:
        return "%s.%s" % (name, self.settings.host)

    def _url(self, name: str) -> str:
        return "https://%s/" % self._host(name)

    def _describe(self, slot: Slot, detail: bool) -> dict:
        out = {
            "slot": slot.name, "project": slot.project, "number": slot.number, "state": "running",
            "ticket": slot.ticket, "agent": slot.agent,
            "started_at": _format_time(slot.started_at), "expires_at": _format_time(slot.expires_at),
            "expired": slot.expires_at <= self.clock(),
            "url": self._url(slot.name), "ports": slot.ports,
        }
        if not detail:
            return out
        slot_dir = self._slot_dir(slot.name)
        health_url = "http://%s:%d%s" % (self.settings.upstream_host, slot.ports[ROUTED_PORT], slot.health_path)
        out["health"] = self.runtime.health(slot.name, health_url)
        out["deploy"] = {
            "host": self.settings.ssh_host, "user": slot.deploy_user, "directory": slot_dir,
            "compose_project": slot.name,
            "env_file": os.path.join(slot_dir, ENV_FILE_NAME),
            "project_env_file": os.path.join(slot_dir, PROJECT_ENV_FILE_NAME),
            "compose_files": [os.path.join(slot_dir, COMPOSE_FILE_NAME), os.path.join(slot_dir, OVERRIDE_FILE_NAME)],
            "env": self.runtime.read_env(slot.name, slot_dir),
        }
        out["database"] = slot.database or None
        out["logs"] = "docker compose -p %s logs" % slot.name
        return out


def _owner(name: str) -> Tuple[Optional[str], Optional[int]]:
    """(project, number) of a slot name, or (None, None) when it is not one."""
    try:
        return parse_slot_name(name)
    except Invalid:
        return None, None


def _check_text(field: str, value) -> None:
    if not isinstance(value, str) or not TEXT_RE.match(value):
        raise Invalid("%s must be 1 to 100 letters, digits, spaces or . _ : # / @ -, got %r" % (field, value))


def _authorize(scope: str, project: str) -> None:
    if scope != ADMIN and scope != project:
        raise Forbidden("this token reaches project %s only, not %s" % (scope, project))
