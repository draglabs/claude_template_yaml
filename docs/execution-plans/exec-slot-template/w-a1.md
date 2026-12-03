---
parallel-safe: false
touches:
  - slot_supervisor/
references:
  - path: docs/dev_framework/slot-supervisor.md
    purpose: §"Who owns what"
  - path: slot_supervisor/README.md
    purpose: the contract as built; "A project template" and "How a developer uses a slot" are rewritten by this item
---

# W-A1

## High level

**What:** A template is `<SLOTS_TEMPLATES_DIR>/<project>/slot.yaml` plus `seed/`. The supervisor reads it, checks every key, and writes the slot's compose file itself. `slot.json`, a project-written `compose.yaml` and the seed command run on the server are removed.

**The format (version 1).** Every key not listed is refused, at every level.

```yaml
version: 1
slots: 2                      # most of this project's slots running at once
app:
  internal_port: 3110         # where the branch's app listens inside its container
  health_path: /healthz
env:                          # optional; added to the slot's env file for the deploy
  QA_VIEW: "off"
services:                     # everything but the app
  db:
    image: postgres:18-alpine
    environment: {POSTGRES_USER: app, POSTGRES_PASSWORD: app, POSTGRES_DB: app}
    port: 5432                # optional; published as SLOT_PORT_DB
    healthcheck: {test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U app -d app"], interval: 2s, retries: 30}
    data: [/var/lib/postgresql/data]      # optional; dies with the slot
    seed:                                 # optional, on at most one service
      mount: /seed                        # the template's seed/ directory, read-only
      command: ["sh", "-c", "psql -U app -d app -f /seed/app.sql"]   # run inside this service
database: "postgres://app:app@{host}:{port_db}/app"   # optional
```

**Acceptance criteria:**
- [ ] `slot.yaml` is read with a safe YAML loader (PyYAML's `safe_load`; the README's install section names the one dependency). Anchors that expand, tags, and a file over a stated size are refused
- [ ] Every rule has its own refusal sentence naming the key: unknown key; `version` not 1; `slots` not a whole number above zero; a service named `app`; a service name that is not a lower-case name; `image` missing or not a plain image reference; `environment` and `env` not maps of string to string; an `env` name beginning `SLOT_` or `COMPOSE_`; `port` not 1 to 65535; `healthcheck` with keys outside `test`, `interval`, `timeout`, `retries`, `start_period`; `data` and `seed.mount` not absolute container paths; `seed` on two services; `seed` with no `seed/` directory in the template; `database` with a placeholder that does not exist
- [ ] The supervisor writes the compose file from the template: one service per entry, each `port` published on `SLOTS_UPSTREAM_HOST` at the slot's port for that service, each `data` path a volume of the slot, `seed/` mounted read-only, and an `app` placeholder service of its own that answers on the app port. Port names are `app` plus every service with a `port`
- [ ] No value from a template reaches the compose file as a host path, a network, a privilege, a capability, a device, or a `$` that compose would expand: tests plant each and show the written file
- [ ] The seed runs inside the named service (`docker compose exec -T <service> …`), built by the supervisor as an argument list; no template text is ever run on the server or passed through a shell there
- [ ] The slot's full shape, its env names and the deploy answer (`compose_files`, `env_file`, `compose_project`) keep their meaning, so a builder's deploy command is unchanged: the first compose file is the one the supervisor wrote. The README says where it is
- [ ] `deploy_user` is a server setting (`SLOTS_DEPLOY_USER`, required), not a template key
- [ ] `examples/demo/` is one `slot.yaml` and its `seed/`; a test loads it
- [ ] The README's "A project template", "How it is built" and "Not built" say what is true after this item; nothing in `slot_supervisor/` mentions `slot.json`

## Contingencies

- Seen on the slot server (2026-12-03): Python 3.12.3 with PyYAML 6.0.1 already installed.
- Whether the compose file is written once when a template is installed or at each start is the Executor's choice; either way a running slot's files must not change under it when a template is replaced.
- A slot started from one template and reset after the template changed uses the new template; say so in the README.
- If a real template needs something the format cannot say, stop and tell the Template Developer; do not add a pass-through key.
