---
parallel-safe: false
touches:
  - slot_supervisor/
references:
  - path: docs/dev_framework/slot-supervisor.md
    purpose: '§"Who owns what"'
  - path: slot_supervisor/README.md
    purpose: 'the contract as built; "A project template" and "How a developer uses a slot" are rewritten by this item'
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
    image: postgres:18-alpine           # a tag or an @sha256 digest is required
    command: ["postgres", "-c", "fsync=off"]   # optional; a list of strings
    environment: {POSTGRES_USER: app, POSTGRES_PASSWORD: app, POSTGRES_DB: app}
    needs: []                 # optional; services that must be healthy before this one starts
    shm_size: 256m            # optional
    tmpfs: [/tmp]             # optional; container paths
    port: 5432                # optional; published as SLOT_PORT_DB
    healthcheck: {test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U app -d app"], interval: 2s, retries: 30}
    data: [/var/lib/postgresql/data]      # optional; dies with the slot
    seed:                                 # optional; one command per service, run in the order written
      mount: /seed                        # the template's seed/ directory, read-only
      command: ["sh", "-c", "psql -U app -d app -f /seed/app.sql"]   # run inside this service
database: "postgres://app:app@{host}:{port_db}/app"   # optional
```

**Placeholders.** `{slot}`, `{slot_host}` and `{slot_url}` are filled in inside any value of `env` and of a service's `environment`; `{{` and `}}` are literal braces; any other placeholder there is refused. `database` keeps its own three.

**Values are carried exactly.** A value of `env` or `environment` containing `#`, `$`, a quote, a backslash or a space reaches the container and the slot's env file as written. One that cannot be carried exactly (a line break) is refused.

**The placeholder app** is the server's choice, not the format's: `SLOTS_PLACEHOLDER_IMAGE` (required setting, a pinned image that answers 200 on the port given to it). The README tells a builder that an override which builds its app must name its own image (`image: ${SLOT_NAME}-app`), and why: without it the built image takes the placeholder's name on a server every slot shares.

**Not in the format, by decision:** a health check for the deployed app (the builder's own compose file carries it), `depends_on` by name (`needs` is its one form), more than one seed command on a service (one `sh -c` joins them).

**Acceptance criteria:**
- [ ] `slot.yaml` is read with a safe YAML loader (PyYAML's `safe_load`; the README's install section names the one dependency). Anchors that expand, tags, and a file over a stated size are refused
- [ ] Every rule has its own refusal sentence naming the key: unknown key; `version` not 1; `slots` not a whole number above zero; a service named `app`; a service name that is not a lower-case name; `image` missing or not a plain image reference; `environment` and `env` not maps of string to string; an `env` name beginning `SLOT_` or `COMPOSE_`; `port` not 1 to 65535; `healthcheck` with keys outside `test`, `interval`, `timeout`, `retries`, `start_period`; `data` and `seed.mount` not absolute container paths; `needs` naming a service that does not exist, itself or a circle; `command` and `tmpfs` not lists of strings; `shm_size` not a size; `seed` with no `seed/` directory in the template; `database` with a placeholder that does not exist
- [ ] The supervisor writes the compose file from the template: one service per entry, each `port` published on `SLOTS_UPSTREAM_HOST` at the slot's port for that service, each `data` path a volume of the slot, `seed/` mounted read-only, and an `app` placeholder service of its own that answers on the app port, `needs` as a wait for the named services to be healthy. Port names are `app` plus every service with a `port`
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
