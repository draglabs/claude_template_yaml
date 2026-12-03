"""The one narrow door to the outside world. The supervisor touches nothing else."""
from __future__ import annotations

from typing import ContextManager, Dict, List, Optional

# Files the runtime writes into a slot's directory while the slot runs.
ENV_FILE_NAME = ".env"                       # the supervisor's own names (SLOT_*, COMPOSE_*): what its commands read
PROJECT_ENV_FILE_NAME = "project.env"        # the template's `env`, for the builder's deploy only
ENV_JSON_NAME = "env.json"                   # the supervisor's names again, for the supervisor to read back
COMPOSE_FILE_NAME = "compose.yaml"           # written by the supervisor from the template
OVERRIDE_FILE_NAME = "compose.labels.json"   # puts the slots.* labels on every service
SEED_DIR_NAME = "seed"                       # the template's seed/, copied into the slot directory


class Runtime:
    def lock(self) -> ContextManager:
        """One start/stop at a time on this server, across processes."""
        raise NotImplementedError

    def start(self, name: str, slot_dir: str, compose: dict, env: Dict[str, str], project_env: Dict[str, str],
              labels: Dict[str, str], seed_from: Optional[str] = None) -> None:
        """Create slot_dir, write `compose`, the supervisor's env file (`env`) and the project's
        (`project_env`, never passed to a command) there, copy `seed_from` (the template's seed/) to
        slot_dir/seed, and bring up compose project `name`, labelled."""
        raise NotImplementedError

    def read_env(self, name: str, slot_dir: str) -> Dict[str, str]:
        """The supervisor's own env (SLOT_*, COMPOSE_*) of a started slot, read from its files, not a label."""
        raise NotImplementedError

    def stop(self, name: str, slot_dir: str) -> None:
        """Remove the project's containers, networks and volumes, and slot_dir."""
        raise NotImplementedError

    def list_running(self) -> List[Dict[str, str]]:
        """One dict of `slots.*` labels per compose project that has containers."""
        raise NotImplementedError

    def seed(self, name: str, slot_dir: str, service: str, command: List[str], env: Dict[str, str]) -> None:
        """Run `command` (an argument list, never a shell line) inside `service` of the started project."""
        raise NotImplementedError

    def health(self, name: str, url: str) -> Dict[str, object]:
        """{"ok": bool, "detail": str}: all containers running and `url` answers."""
        raise NotImplementedError

    def write_route(self, name: str, host: str, port: int) -> None:
        """Send the slot's own host name to `port`, and reload the proxy."""
        raise NotImplementedError

    def remove_route(self, name: str) -> None:
        raise NotImplementedError
