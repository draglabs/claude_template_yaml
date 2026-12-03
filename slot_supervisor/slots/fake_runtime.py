"""An in-memory runtime for tests. Starts nothing."""
from __future__ import annotations

import threading
from typing import Dict, List

from .errors import RuntimeFailed
from .runtime import Runtime


class FakeRuntime(Runtime):
    def __init__(self):
        self.projects: Dict[str, dict] = {}   # name -> {"labels", "env", "compose", "seed_from", "slot_dir"}
        self.seeds: List[dict] = []           # {"name", "service", "command"} for each seed run
        self.routes: Dict[str, dict] = {}     # name -> {"host", "port"}
        self.events: List[tuple] = []         # ("start"|"seed"|"stop"|"route"|"unroute", name)
        self.unhealthy = set()                # names whose health check fails
        self.fail_seed = False
        self._lock = threading.RLock()

    def lock(self):
        return self._lock

    def read_env(self, name, slot_dir):
        if name not in self.projects:
            raise RuntimeFailed("fake: project %s is not running" % name)
        return dict(self.projects[name]["env"])

    def start(self, name, slot_dir, compose, env, project_env, labels, seed_from=None):
        if name in self.projects:
            raise RuntimeFailed("fake: project %s is already running" % name)
        self.projects[name] = {"labels": dict(labels), "env": dict(env), "project_env": dict(project_env),
                               "compose": compose,
                               "seed_from": seed_from, "slot_dir": slot_dir}
        self.events.append(("start", name))

    def stop(self, name, slot_dir):
        if name not in self.projects:
            raise RuntimeFailed("fake: project %s is not running" % name)
        del self.projects[name]
        self.events.append(("stop", name))

    def list_running(self):
        return [dict(p["labels"]) for p in self.projects.values()]

    def seed(self, name, slot_dir, service, command, env):
        if self.fail_seed:
            raise RuntimeFailed("fake: seed failed")
        self.seeds.append({"name": name, "service": service, "command": list(command)})
        self.events.append(("seed", name))

    def health(self, name, url):
        ok = name in self.projects and name not in self.unhealthy
        return {"ok": ok, "detail": "fake: %s" % url}

    def write_route(self, name, host, port):
        self.routes[name] = {"host": host, "port": port}
        self.events.append(("route", name))

    def remove_route(self, name):
        self.routes.pop(name, None)
        self.events.append(("unroute", name))
