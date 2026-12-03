"""Settings from QA_* environment variables. A missing one stops the service by name."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

from .errors import ConfigError

PREFIX = "QA_"


def _required(env: Mapping[str, str], key: str) -> str:
    value = env.get(PREFIX + key, "").strip()
    if not value:
        raise ConfigError("missing required setting %s%s" % (PREFIX, key))
    return value


@dataclass(frozen=True)
class Settings:
    listen_host: str
    listen_port: int
    projects_dir: str      # <projects_dir>/<project>.json, the registrations
    secrets_dir: str       # <secrets_dir>/<project>.json, mode 600
    data_dir: str          # <data_dir>/<project>.sqlite3
    framework_commit: Optional[str]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        listen = _required(env, "LISTEN")
        host, sep, port = listen.rpartition(":")
        if not sep or not host or not (port.isascii() and port.isdigit()) or int(port) <= 0:
            raise ConfigError("%sLISTEN must look like <host>:<port>, got %r" % (PREFIX, listen))
        return cls(
            listen_host=host,
            listen_port=int(port),
            projects_dir=_required(env, "PROJECTS_DIR"),
            secrets_dir=_required(env, "SECRETS_DIR"),
            data_dir=_required(env, "DATA_DIR"),
            framework_commit=env.get(PREFIX + "FRAMEWORK_COMMIT", "").strip() or None,
        )
