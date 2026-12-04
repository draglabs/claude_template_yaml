"""Shared test setup: temp templates on disk, the fake runtime, a clock we can move."""
import copy
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slots.config import Settings  # noqa: E402
from slots.fake_runtime import FakeRuntime  # noqa: E402
from slots.supervisor import Supervisor  # noqa: E402

TEMPLATE = {
    "version": 1,
    "slots": 2,
    "app": {"internal_port": 3000, "health_path": "/healthz"},
    "env": {"QA_VIEW": "off"},
    "services": {
        "db": {
            "image": "postgres:18-alpine",
            "environment": {"POSTGRES_USER": "app", "POSTGRES_PASSWORD": "app", "POSTGRES_DB": "app"},
            "port": 5432,
            "healthcheck": {"test": ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U app -d app"], "interval": "2s",
                            "timeout": "3s", "retries": 30},
            "data": ["/var/lib/postgresql/data"],
            "seed": {"mount": "/seed", "command": ["sh", "-c", "psql -U app -d app -f /seed/app.sql"]},
        },
    },
    "database": "postgres://app:app@{host}:{port_db}/app",
}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 23, 9, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def forward(self, **kwargs):
        self.now += timedelta(**kwargs)


GONE = object()  # in write_template: remove this top-level key


def write_template(root, project, seed=True, **changes):
    """A template on disk: TEMPLATE with `changes` laid over the top level (GONE removes a key)."""
    data = {k: v for k, v in dict(TEMPLATE, **changes).items() if v is not GONE}
    return write_raw(root, project, yaml.safe_dump(copy.deepcopy(data), sort_keys=False), seed)


def write_raw(root, project, text, seed=True):
    directory = os.path.join(root, project)
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "slot.yaml"), "w") as handle:
        handle.write(text)
    if seed:
        os.makedirs(os.path.join(directory, "seed"), exist_ok=True)
        with open(os.path.join(directory, "seed", "app.sql"), "w") as handle:
            handle.write("select 1;\n")
    return directory


class SupervisorCase(unittest.TestCase):
    max_running = 3

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.templates = os.path.join(self.tmp, "templates")
        write_template(self.templates, "alpha")
        write_template(self.templates, "beta")
        self.settings = Settings(
            host="slots.test", ssh_host="ssh.slots.test", upstream_host="upstream.test", deploy_user="deploy",
            placeholder_image="placeholder.test/app:1", placeholder_port_env="PLACEHOLDER_PORT",
            templates_dir=self.templates, work_dir=os.path.join(self.tmp, "work"),
            routes_dir=os.path.join(self.tmp, "routes"), port_low=20000, port_high=20009,
            max_running=self.max_running, proxy_reload_command=["reload-proxy"],
            ttl=timedelta(hours=8), command_timeout=5,
        )
        self.runtime = FakeRuntime()
        self.clock = Clock()
        self.supervisor = Supervisor(self.settings, self.runtime, self.clock)
