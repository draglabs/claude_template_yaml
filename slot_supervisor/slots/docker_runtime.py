"""The real runtime: `docker compose`, files under the work dir, one Caddy site block per slot."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import signal
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Dict, List, Optional

from .config import Settings
from .errors import RuntimeFailed
from .plainfile import NotAPlainFile, read_plain_file
from .compose import render_compose
from .dotenv import dotenv_text

from .runtime import (COMPOSE_FILE_NAME, ENV_FILE_NAME, ENV_JSON_NAME, OVERRIDE_FILE_NAME, PROJECT_ENV_FILE_NAME,
                      SEED_DIR_NAME, Runtime)
from .seed import copy_seed

SLOT_LABEL = "slots.slot"
COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
HEALTH_TIMEOUT_SECONDS = 5
# Of a slot's env, only these reach a command's own environment. The rest (a template's `env`
# among it) is for the env file and the deploy, never for PATH, LD_PRELOAD or DOCKER_HOST here.
PROCESS_ENV_PREFIXES = ("SLOT_", "COMPOSE_")


def render_route(name: str, host: str, upstream: str) -> str:
    """The Caddy site block for one slot. Imported at the top level of the Caddyfile."""
    return ("# Slot %s. Written by the slot supervisor; removed when the slot stops.\n"
            "%s {\n"
            "\treverse_proxy %s\n"
            "}\n" % (name, host, upstream))


MAX_STDOUT = 8 * 1024 * 1024   # of a command whose output is used (a list of containers)
STDERR_TAIL = 4096             # all that is kept of a command's stderr
MAX_ENV_JSON = 256 * 1024      # what read_env will read of a slot's env.json
JOIN_SECONDS = 5


class OutputTooLarge(Exception):
    """A command's used output went past MAX_STDOUT: what was kept is cut short and must not be read."""


def _drain(stream, keep: int, sink: bytearray, tail: bool, over: Optional[list] = None) -> None:
    """Read a pipe to its end without ever holding more than ~2x `keep` bytes of it.

    `tail` keeps the last bytes (stderr); otherwise the first `keep` bytes, and `over` is
    set when there was more.
    """
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return
            if tail:
                sink += chunk
                if len(sink) > 2 * keep:
                    del sink[:-keep]
            else:
                if len(sink) + len(chunk) > keep and over is not None:
                    over.append(True)
                if len(sink) < keep:
                    sink += chunk[:keep - len(sink)]
    finally:
        stream.close()


def _kill_group(proc) -> None:
    """Kill the command and everything it started: it leads its own process group."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _subprocess_run(argv, env, cwd, timeout, keep_stdout=True):
    """(code, stdout, stderr tail). Stdout is dropped unless `keep_stdout`; then it is returned whole
    or the call raises OutputTooLarge. A timeout kills the whole process group and raises TimeoutExpired."""
    proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True,
                            stdout=subprocess.PIPE if keep_stdout else subprocess.DEVNULL, stderr=subprocess.PIPE)
    out, err, over = bytearray(), bytearray(), []
    threads = [threading.Thread(target=_drain, args=(proc.stderr, STDERR_TAIL, err, True), daemon=True)]
    if keep_stdout:
        threads.append(threading.Thread(target=_drain, args=(proc.stdout, MAX_STDOUT, out, False, over),
                                        daemon=True))
    for thread in threads:
        thread.start()
    try:
        code = proc.wait(timeout)
    except BaseException:
        _kill_group(proc)
        proc.wait()
        raise
    finally:
        for thread in threads:
            thread.join(JOIN_SECONDS)
        if any(thread.is_alive() for thread in threads):   # something else still holds a pipe open
            _kill_group(proc)
            for thread in threads:
                thread.join(JOIN_SECONDS)
    if over:
        raise OutputTooLarge("more than %d bytes" % MAX_STDOUT)
    return code, out.decode("utf-8", "replace"), bytes(err[-STDERR_TAIL:]).decode("utf-8", "replace")


def _http_status(url):
    try:
        with urllib.request.urlopen(url, timeout=HEALTH_TIMEOUT_SECONDS) as response:
            return response.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, OSError) as exc:
        return None, str(exc)


class DockerRuntime(Runtime):
    def __init__(self, settings: Settings, run=_subprocess_run, http_status=_http_status):
        self.settings = settings
        self._run_command = run          # replaced in tests; never the real one there
        self._http_status = http_status

    # -- helpers ---------------------------------------------------------------

    def _run(self, argv: List[str], env: Optional[Dict[str, str]] = None, cwd: Optional[str] = None,
             keep_stdout: bool = False) -> str:
        """Run a command; its stdout is returned only when `keep_stdout`, else it is thrown away."""
        full_env = dict(os.environ)
        full_env.update({k: v for k, v in (env or {}).items() if k.startswith(PROCESS_ENV_PREFIXES)})
        try:
            code, out, err = self._run_command(argv, full_env, cwd, self.settings.command_timeout, keep_stdout)
        except subprocess.TimeoutExpired:
            raise RuntimeFailed("timed out after %ss: %s" % (self.settings.command_timeout, " ".join(argv)))
        except OutputTooLarge:
            raise RuntimeFailed("the output of %s was more than %d bytes and is not used: a truncated answer is "
                                "never read" % (" ".join(argv[:3]), MAX_STDOUT))
        except OSError as exc:
            raise RuntimeFailed("cannot run %s: %s" % (argv[0], exc))
        if code != 0:
            raise RuntimeFailed("command failed (%s): %s\n%s" % (code, " ".join(argv), err.strip()[-2000:]))
        return out

    def _route_path(self, name: str) -> str:
        return os.path.join(self.settings.routes_dir, name + ".caddy")

    def _reload_proxy(self) -> None:
        self._run(self.settings.proxy_reload_command)

    # -- the interface ---------------------------------------------------------

    @contextlib.contextmanager
    def lock(self):
        path = os.path.join(self.settings.work_dir, ".lock")
        try:
            handle = open(path, "w")
        except OSError as exc:
            raise RuntimeFailed("cannot open lock file %s: %s" % (path, exc.strerror))
        with handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def _base(self, name: str, slot_dir: str) -> List[str]:
        return ["docker", "compose", "--env-file", os.path.join(slot_dir, ENV_FILE_NAME), "-p", name,
                "-f", os.path.join(slot_dir, COMPOSE_FILE_NAME)]

    def start(self, name, slot_dir, compose, env, project_env, labels, seed_from=None):
        # A directory left by a crash belongs to no running slot, so it is rubbish.
        if os.path.exists(slot_dir):
            shutil.rmtree(slot_dir)
        os.makedirs(slot_dir)
        # Two env files: the supervisor's commands are given only the first; the second is the
        # project's `env`, there for a builder's deploy and passed to no command of ours.
        with open(os.path.join(slot_dir, ENV_FILE_NAME), "w", encoding="utf-8") as handle:
            handle.write(dotenv_text(env))
        with open(os.path.join(slot_dir, PROJECT_ENV_FILE_NAME), "w", encoding="utf-8") as handle:
            handle.write(dotenv_text(project_env))
        with open(os.path.join(slot_dir, ENV_JSON_NAME), "w", encoding="utf-8") as handle:
            json.dump(env, handle, sort_keys=True)
        with open(os.path.join(slot_dir, COMPOSE_FILE_NAME), "w", encoding="utf-8") as handle:
            handle.write(render_compose(compose))
        if seed_from is not None:
            # A copy, so replacing the template never changes what a running slot has mounted: plain
            # files and directories only, fixed modes, bounded (seed.py).
            copy_seed(seed_from, os.path.join(slot_dir, SEED_DIR_NAME))
        base = self._base(name, slot_dir)
        services = self._run(base + ["config", "--services"], env, keep_stdout=True).split()
        if not services:
            raise RuntimeFailed("the compose file written for %s defines no services" % name)
        # Compose reads "$" in a file as a variable, so "$$" keeps a literal one.
        escaped = {key: value.replace("$", "$$") for key, value in labels.items()}
        override = os.path.join(slot_dir, OVERRIDE_FILE_NAME)
        with open(override, "w", encoding="utf-8") as handle:
            json.dump({"services": {service: {"labels": escaped} for service in services}}, handle, indent=2)
        self._run(base + ["-f", override, "up", "-d", "--wait"], env)

    def read_env(self, name, slot_dir):
        path = os.path.join(slot_dir, ENV_JSON_NAME)
        try:
            raw = read_plain_file(path, MAX_ENV_JSON)
            if len(raw) > MAX_ENV_JSON:
                raise ValueError("over %d bytes" % MAX_ENV_JSON)
            env = json.loads(raw.decode("utf-8"))
            if not (isinstance(env, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
                raise ValueError("not a map of string to string")
        except (NotAPlainFile, ValueError) as exc:
            raise RuntimeFailed("the env of slot %s cannot be read from %s (%s)" % (name, path, exc))
        return env

    def stop(self, name, slot_dir):
        # By project name, not by file: the developer may have deployed other files.
        self._run(["docker", "compose", "-p", name, "down", "--volumes", "--remove-orphans"])
        volumes = self._run(["docker", "volume", "ls", "-q", "--filter",
                             "label=%s=%s" % (COMPOSE_PROJECT_LABEL, name)], keep_stdout=True).split()
        if volumes:
            self._run(["docker", "volume", "rm"] + volumes)
        if os.path.exists(slot_dir):
            shutil.rmtree(slot_dir)

    def list_running(self):
        """One dict of `slots.*` labels per slot. Each slot is inspected on its own (its first container),
        so one that cannot be read comes back as {"slots.slot": name, "slots.broken": reason} and the
        others are still listed."""
        rows = self._run(["docker", "ps", "-a", "--filter", "label=" + SLOT_LABEL, "--format",
                          '{{.ID}} {{.Label "%s"}}' % SLOT_LABEL], keep_stdout=True).splitlines()
        first: Dict[str, str] = {}
        for row in rows:
            container, _, slot = row.partition(" ")
            if container and slot:
                first.setdefault(slot[:100], container)
        found = []
        for slot, container in first.items():
            try:
                labels = json.loads(self._run(["docker", "inspect", "--format", "{{json .Config.Labels}}", container],
                                              keep_stdout=True))
                found.append({k: v for k, v in labels.items() if k.startswith("slots.")})
            except (RuntimeFailed, ValueError, AttributeError) as exc:
                found.append({SLOT_LABEL: slot, "slots.broken": str(exc)[:300]})
        return found

    def seed(self, name, slot_dir, service, command, env):
        # An argument list for docker, run inside the service: no shell here. The service name is a
        # name this module has validated and comes first, and a command may not begin with "-".
        self._run(self._base(name, slot_dir) + ["-f", os.path.join(slot_dir, OVERRIDE_FILE_NAME),
                                                "exec", "-T", service] + list(command), env, cwd=slot_dir)

    def health(self, name, url):
        states = self._run(["docker", "ps", "-a", "--filter", "label=%s=%s" % (COMPOSE_PROJECT_LABEL, name),
                            "--format", "{{.State}}"], keep_stdout=True).split()
        running = states.count("running")
        status, error = self._http_status(url)
        answer = "HTTP %s" % status if status is not None else "no answer (%s)" % error
        ok = bool(states) and running == len(states) and status is not None and status < 400
        return {"ok": ok, "detail": "%d of %d containers running; %s: %s" % (running, len(states), url, answer)}

    def write_route(self, name, host, port):
        path = self._route_path(name)
        upstream = "%s:%d" % (self.settings.upstream_host, port)
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            handle.write(render_route(name, host, upstream))
        os.replace(path + ".tmp", path)
        self._reload_proxy()

    def remove_route(self, name):
        path = self._route_path(name)
        if os.path.exists(path):
            os.remove(path)
            self._reload_proxy()
