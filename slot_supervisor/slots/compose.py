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
from typing import Dict

from .runtime import SEED_DIR_NAME
from .templates import ROUTED_PORT, Service, Template, expand_braces

# The placeholder app's image (SLOTS_PLACEHOLDER_IMAGE) and the variable it reads its port from
# (SLOTS_PLACEHOLDER_PORT_ENV) are the server's settings. It is configured by environment only, with
# no `command` or `entrypoint`: a deploy's own compose file is merged over this service, and a
# command written here would run in the developer's image.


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


def compose_data(template: Template, ports: Dict[str, int], upstream_host: str, slot_dir: str,
                 placeholder_image: str, placeholder_port_env: str, values: Dict[str, str]) -> dict:
    """The compose file as data. `ports` has one host port for every name in template.ports;
    `values` fills {slot}, {slot_host} and {slot_url} in a service's `environment`."""
    seed_dir = os.path.join(slot_dir, SEED_DIR_NAME)
    services = {ROUTED_PORT: {
        "image": placeholder_image,
        "environment": {placeholder_port_env: str(template.internal_port)},
        "ports": [_published(upstream_host, ports[ROUTED_PORT], template.internal_port)],
    }}
    volumes: Dict[str, dict] = {}
    for service in template.services:
        services[service.name] = _service(service, ports, upstream_host, seed_dir, volumes, values)
    data = {"services": services}
    if volumes:
        data["volumes"] = volumes
    return _escape(data)


def _service(service: Service, ports: Dict[str, int], upstream_host: str, seed_dir: str, volumes: dict,
             values: Dict[str, str]) -> dict:
    out: Dict[str, object] = {"image": service.image}
    if service.command is not None:
        out["command"] = list(service.command)
    if service.environment:
        out["environment"] = {k: expand_braces(v, values) for k, v in service.environment.items()}
    if service.needs:
        out["depends_on"] = {name: {"condition": "service_healthy"} for name in service.needs}
    if service.shm_size is not None:
        out["shm_size"] = service.shm_size
    if service.tmpfs:
        out["tmpfs"] = list(service.tmpfs)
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
    return "# Written by the slot supervisor from the project's slot.yaml. Do not edit.\n" + json.dumps(data, indent=2, ensure_ascii=False) + "\n"
