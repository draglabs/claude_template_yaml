"""The slot's compose file, written by the supervisor from a checked template.

Nothing is templated as text: this builds a data structure from validated
values and dumps it as JSON (which is YAML), so no template value can add a
key, and every string is quoted. The format has no way to say a host path, a
network, a privilege, a capability, a device or a command to run on the
server, so none can appear. Ports are published on the upstream host only,
and the only bind mount is the slot's own copy of the template's seed/.
"""
from __future__ import annotations

import json
import os
import shlex
from typing import Dict

from .runtime import SEED_DIR_NAME
from .templates import ROUTED_PORT, Service, Template

# The placeholder that stands in for the branch's app until a deploy replaces it.
PLACEHOLDER_IMAGE = "nginx:alpine"
PLACEHOLDER_CONF = "server { listen %d; default_type text/plain; location / { return 200 placeholder; } }"
PLACEHOLDER_SHELL = "printf '%%s\\n' %s > /etc/nginx/conf.d/default.conf && exec nginx -g 'daemon off;'"


def _published(host: str, published: int, target: int) -> dict:
    return {"target": target, "published": str(published), "host_ip": host, "protocol": "tcp"}


def _escape(value):
    """Compose reads "$" in a file as a variable, so every string is written with "$$"."""
    if isinstance(value, str):
        return value.replace("$", "$$")
    if isinstance(value, dict):
        return {key: _escape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_escape(item) for item in value]
    return value


def compose_data(template: Template, ports: Dict[str, int], upstream_host: str, slot_dir: str) -> dict:
    """The compose file as data. `ports` has one host port for every name in template.ports."""
    seed_dir = os.path.join(slot_dir, SEED_DIR_NAME)
    services = {ROUTED_PORT: {
        "image": PLACEHOLDER_IMAGE,
        "command": ["sh", "-c", PLACEHOLDER_SHELL % shlex.quote(PLACEHOLDER_CONF % template.internal_port)],
        "ports": [_published(upstream_host, ports[ROUTED_PORT], template.internal_port)],
    }}
    volumes: Dict[str, dict] = {}
    for service in template.services:
        services[service.name] = _service(service, ports, upstream_host, seed_dir, volumes)
    data = {"services": services}
    if volumes:
        data["volumes"] = volumes
    return _escape(data)


def _service(service: Service, ports: Dict[str, int], upstream_host: str, seed_dir: str, volumes: dict) -> dict:
    out: Dict[str, object] = {"image": service.image}
    if service.environment:
        out["environment"] = dict(service.environment)
    if service.port is not None:
        out["ports"] = [_published(upstream_host, ports[service.name], service.port)]
    if service.healthcheck:
        out["healthcheck"] = dict(service.healthcheck)
    mounts = []
    for index, target in enumerate(service.data):
        volume = "%s_data%d" % (service.name, index + 1)
        volumes[volume] = {}
        mounts.append({"type": "volume", "source": volume, "target": target})
    if service.seed is not None:
        mounts.append({"type": "bind", "source": seed_dir, "target": service.seed.mount, "read_only": True})
    if mounts:
        out["volumes"] = mounts
    return out


def render_compose(data: dict) -> str:
    return "# Written by the slot supervisor from the project's slot.yaml. Do not edit.\n" + json.dumps(data, indent=2) + "\n"
