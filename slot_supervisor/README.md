# Slot supervisor

A small service that hands out **dev slots** on a shared dev server.

A slot is a blank, seeded runtime for one project: its database and other
services are up and seeded. An agent working a ticket asks for a slot, deploys
its own branch onto it with the project's own deploy script, tries its work
there, and can reset it.

This is a first version. An earlier shape of it ran on one server with the
example template (start, reuse, reset, release, reap); the `slot.yaml` format
below has been tested only against the fake runtime, and no project's app has
run on it yet. See [Not yet proven](#not-yet-proven).

## The rules it keeps

- A slot is a project plus a number: `<project>-<n>`, for example `thankmu-2`.
- A slot is started on request and lives a **fixed 8 hours from start**. A
  ticket that outlasts its slot asks again and gets a fresh one. Nothing on a
  slot is precious.
- One template per project, `slot.yaml`, and the most slots it may run at once
  (its `slots`). One limit on running slots for the whole server.
- A slot that is off reserves nothing: no port, no proxy route, no container,
  no directory.
- The supervisor keeps **no record of its own**. Who holds a slot is written as
  labels on the slot's containers, and every call reads them again. Restart the
  supervisor, or delete it and install it again, and it sees the same slots.
- The supervisor knows nothing about how a project builds. It gives a blank
  seeded slot and a way in.
- A running slot has its own host name: `https://<slot>.<SLOTS_HOST>/`, for
  example `https://thankmu-1.slots.example.com/`. The app is at the root path.
- A token per project reaches only that project's slots. One admin token
  reaches everything.

## The contract

Six verbs. The CLI and the HTTP API call the same functions.

| Verb | CLI (on the slot server) | HTTP | Does |
|---|---|---|---|
| request | `slot request --project P --ticket T --agent A` | `POST /api/slots` | Returns the ticket's running slot if it has one. Otherwise starts a free one from the project's template, seeds it and routes it. Refuses when the project is at its `slots` or the server at its limit |
| check | `slot check <slot>` | `GET /api/slots/<slot>` | Reports one slot: running or stopped, holder, expiry, health |
| reset | `slot reset <slot>` | `POST /api/slots/<slot>/reset` | Drops the data, reseeds, restarts. Does **not** move the expiry |
| release | `slot release <slot>` | `DELETE /api/slots/<slot>` | Stops the slot and frees its ports, route and directory |
| list | `slot list [--project P]` | `GET /api/slots[?project=P]` | Every running slot the token can see |
| reap | `slot reap` | `POST /api/reap` (admin only) | Stops every slot past its expiry |

Also: `slot serve` runs the HTTP API, and `GET /api/healthz` answers
`{"ok": true}` without a token.

### CLI

The CLI runs on the slot server and needs no token: whoever can run it there
can already run docker there. It sees every project.

- Output is JSON on standard output. `release` prints nothing.
- Exit code 0 on success. Exit code 1 on a refusal, with
  `{"error": {"code": ..., "message": ...}}` on standard error.
- `slot reap` also exits 1 when it could not stop a slot, so the timer's unit
  shows as failed.

### HTTP

Every call except `/api/healthz` needs `Authorization: Bearer <token>`.
Bodies are JSON both ways.

```
curl -X POST https://$SLOTS_HOST/api/slots \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"project": "thankmu", "ticket": "THA-49", "agent": "fw-parallel-developer"}'
```

| Call | Request body | Success | Body |
|---|---|---|---|
| `POST /api/slots` | `{"project", "ticket", "agent"}`, all three required | `201` when it started a slot, `200` when the ticket already had one | slot, full shape, plus `"created"` |
| `GET /api/slots/<slot>` | none | `200` | slot, full shape; or the stopped shape |
| `POST /api/slots/<slot>/reset` | none | `200` | slot, full shape |
| `DELETE /api/slots/<slot>` | none | `204` | empty. Also `204` when the slot was not running |
| `GET /api/slots` | none | `200` | the list shape |
| `POST /api/reap` | none | `200` | `{"stopped": ["thankmu-1"], "failed": [{"slot": ..., "error": ...}]}` |
| `GET /api/healthz` | none | `200` | `{"ok": true}` |

`project` is a lower-case name (`thankmu`, `my-app`). `ticket` and `agent` are
1 to 100 letters, digits, spaces or `. _ : # / @ -`.

### A slot, full shape

What `request`, `check` (running) and `reset` answer with:

```json
{
  "slot": "thankmu-1",
  "project": "thankmu",
  "number": 1,
  "state": "running",
  "ticket": "THA-49",
  "agent": "fw-parallel-developer",
  "started_at": "2026-11-23T09:00:00Z",
  "expires_at": "2026-11-23T17:00:00Z",
  "expired": false,
  "url": "https://thankmu-1.slots.example.com/",
  "ports": {"app": 20000, "db": 20001},
  "health": {"ok": true, "detail": "2 of 2 containers running; http://127.0.0.1:20000/healthz: HTTP 200"},
  "deploy": {
    "host": "slots.example.com",
    "user": "deploy",
    "directory": "/srv/slots/work/thankmu-1",
    "compose_project": "thankmu-1",
    "env_file": "/srv/slots/work/thankmu-1/.env",
    "project_env_file": "/srv/slots/work/thankmu-1/project.env",
    "compose_files": [
      "/srv/slots/work/thankmu-1/compose.yaml",
      "/srv/slots/work/thankmu-1/compose.labels.json"
    ],
    "env": {
      "COMPOSE_PROJECT_NAME": "thankmu-1",
      "COMPOSE_FILE": "/srv/slots/work/thankmu-1/compose.yaml:/srv/slots/work/thankmu-1/compose.labels.json",
      "SLOT_NAME": "thankmu-1",
      "SLOT_PROJECT": "thankmu",
      "SLOT_NUMBER": "1",
      "SLOT_HOST": "thankmu-1.slots.example.com",
      "SLOT_URL": "https://thankmu-1.slots.example.com/",
      "SLOT_INTERNAL_PORT": "3000",
      "SLOT_UPSTREAM_HOST": "127.0.0.1",
      "SLOT_DIR": "/srv/slots/work/thankmu-1",
      "SLOT_PORT_APP": "20000",
      "SLOT_PORT_DB": "20001"
    }
  },
  "database": "postgres://app:app@slots.example.com:20001/app",
  "logs": "docker compose -p thankmu-1 logs",
  "created": true
}
```

- `created` is only in the answer to `request`.
- `expired` is true for a slot past its expiry that the reaper has not stopped
  yet. `request` never returns such a slot; it stops it and starts a fresh one.
- `health.ok` is true when every container of the slot is running and the
  template's `health_path` answers below HTTP 400 on the slot's `app` port.
- `database` is `null` when the template names none.
- `logs` is a command to run on `deploy.host`.

### A stopped slot

`check` on a slot that is not running (its number is within the template's `slots`):

```json
{"slot": "thankmu-2", "project": "thankmu", "number": 2, "state": "stopped",
 "ticket": null, "agent": null, "started_at": null, "expires_at": null}
```

### The list

Only running slots are listed; a stopped slot is nothing. Each item is the
full shape without `health`, `deploy`, `database` and `logs`.

```json
{
  "now": "2026-11-23T10:30:00Z",
  "max_running": 8,
  "slots": [
    {"slot": "thankmu-1", "project": "thankmu", "number": 1, "state": "running",
     "ticket": "THA-49", "agent": "fw-parallel-developer",
     "started_at": "2026-11-23T09:00:00Z", "expires_at": "2026-11-23T17:00:00Z",
     "expired": false, "url": "https://thankmu-1.slots.example.com/",
     "ports": {"app": 20000, "db": 20001}}
  ]
}
```

### Refusals

Every refusal is `{"error": {"code": "...", "message": "..."}}`.

| Code | HTTP | When |
|---|---|---|
| `invalid_request` | 400 | A bad slot name, project, ticket, agent or body |
| `unauthorized` | 401 | No token, or a token nobody has |
| `forbidden` | 403 | A project token used on another project, or to reap |
| `not_found` | 404 | No template for the project; a slot number above the template's `slots`; reset of a slot that is not running; an unknown route |
| `project_cap_reached` | 409 | The project already runs its template's `slots` slots |
| `server_limit_reached` | 409 | The server already runs its limit, or the port range is used up |
| `config_error` | 500 | A missing setting, a broken template (the message lists every rule it breaks) or a broken tokens file |
| `runtime_failed` | 500 | Docker, the seed command or the proxy reload failed |
| `internal_error` | 500 | A bug |

On 409 the ticket waits and asks again later; nothing was started.

## How a developer uses a slot

1. `request`. Keep `slot`, `url`, `expires_at` and `deploy`.
2. Get onto `deploy.host` as a user that can run docker. A builder that
   already runs on the slot server (an agent in the docker group) needs no
   login and is not `deploy.user`: it only reads the slot's files, which are
   readable by every user on the host, and keeps its own compose file in its
   own checkout. Nothing has to be written into `deploy.directory`.
3. Deploy the branch into the slot's compose project, keeping the supervisor's
   files in the command so the containers keep their labels:

   ```
   docker compose --env-file <env_file> --env-file <project_env_file> -p <compose_project> \
     -f <compose_files[0]> -f <compose_files[1]> -f my-branch.compose.yaml up -d --build
   ```

   `env_file` holds the supervisor's own names (`SLOT_*`, `COMPOSE_*`);
   `project_env_file` holds the template's `env`, filled in for this slot. It
   is there, empty if the template has no `env`, for every project, so the
   command is the same for all. Pass the supervisor's first, then the
   project's. The answer's `env` is the supervisor's names only; the project's
   values are in its file and nowhere else (not in a label, not in the answer).

   `compose_files[0]` is the compose file the supervisor wrote from the
   project's `slot.yaml`: the services the template names, plus a service
   called `app`, a placeholder (the server's `SLOTS_PLACEHOLDER_IMAGE`) that
   answers on the app port until the deploy replaces it. Your file overrides
   `app`. Two rules for the override:

   - **If it builds the app, name the image yourself**, for example
     `image: ${SLOT_NAME}-app` next to `build:`. Without an `image:` the built
     image takes the placeholder's name, on a server where every slot shares
     one image store: it would replace the placeholder image for every other
     slot.
   - **Keep the app's port line exactly as the template writes it, or leave
     `ports` out.** The line to use is literally
     `"${SLOT_UPSTREAM_HOST}:${SLOT_PORT_APP}:${SLOT_INTERNAL_PORT}"`. Compose
     adds the lists of `ports` together, so a port written without the host
     address, or a bare container port, is published a second time on every
     interface of the server, not only on `SLOT_UPSTREAM_HOST`.
   - The placeholder's port variable (the one named by
     `SLOTS_PLACEHOLDER_PORT_ENV`) stays in the merged `app` environment. It is
     harmless.

   The app must be reachable on `SLOT_PORT_APP`. Every other service the
   template names is in the file already; the app reaches them by service name.
   An image name is looked up in the server's own image store first, so a
   template can name an image another project built there; projects on the
   server are separated by convention, not by the system.
4. Open `url`. Use `database` and `logs` to look inside.
5. `reset` when the data is in a bad state. Reset gives back the blank seeded
   slot, so deploy again after it. It uses the template **as it is now**: a
   slot started from one template and reset after the project replaced it
   comes back from the new one (its ports stay, by name; a port the new
   template adds is allocated; `reset` is refused when the new template has
   fewer `slots` than this slot's number: release it instead).
6. `release` when the ticket is done. If nobody does, the reaper stops the
   slot at `expires_at`.

The labels are the supervisor's only record. A deploy that recreates **every**
container without `compose.labels.json` removes them, and the supervisor no
longer sees the slot. Containers the deploy does not touch (usually the
database) keep theirs, and one labelled container is enough.

A running slot's files (`compose.yaml`, `.env`, `compose.labels.json`, its copy
of `seed/`) are written when the slot starts or is reset and are never
touched again, so replacing the template changes no running slot.

The names a deploy uses keep their meaning (`COMPOSE_*`, `SLOT_*`). One name
is gone: `SLOT_TEMPLATE_DIR`. Nothing the supervisor writes uses it, and a
builder has no business in the template directory.

## Settings

All settings are environment variables. A missing required one stops the
command with an error that names it.

| Variable | Required | Meaning |
|---|---|---|
| `SLOTS_HOST` | yes | Public host name of the slot server. The API is at `https://<SLOTS_HOST>/api/`; a slot is at `https://<slot>.<SLOTS_HOST>/` |
| `SLOTS_UPSTREAM_HOST` | yes | Where the proxy and the health check reach a slot's ports, an IPv4 address (checked: IPv6, a name and `0.0.0.0` are refused), for example `127.0.0.1`. Every port a slot publishes is published on this address only |
| `SLOTS_PLACEHOLDER_IMAGE` | yes | The image of every slot's `app` placeholder: a plain image reference with a tag or a digest (`traefik/whoami:v1.10.1`). It must answer 200 on the port it is given through the variable named by `SLOTS_PLACEHOLDER_PORT_ENV`; the supervisor passes the port that way and in no other way. The format has no say in it |
| `SLOTS_PLACEHOLDER_PORT_ENV` | yes | The name of the environment variable that image reads its port from (for `traefik/whoami`, `WHOAMI_PORT_NUMBER`). The supervisor sets it on the `app` placeholder to `app.internal_port`; the image must answer 200 on that port |
| `SLOTS_DEPLOY_USER` | yes | The user a developer logs in as to deploy. Reported as `deploy.user`; the supervisor does not create it. Not a template key |
| `SLOTS_TEMPLATES_DIR` | yes | Root of the project templates: `<project>/slot.yaml` and `<project>/seed/` |
| `SLOTS_WORK_DIR` | yes | Root of the per-slot directories. Must exist. Holds only running slots and a lock file |
| `SLOTS_ROUTES_DIR` | yes | Where the per-slot Caddy site blocks go. Must exist |
| `SLOTS_PORT_RANGE` | yes | Ports to hand out, as `low-high`, for example `20000-20999` |
| `SLOTS_MAX_RUNNING` | yes | Limit on running slots for this server |
| `SLOTS_PROXY_RELOAD_COMMAND` | yes | Command that makes the proxy read its routes again |
| `SLOTS_LISTEN` | for `serve` | `<host>:<port>` the HTTP API binds to |
| `SLOTS_TOKENS_FILE` | for `serve` | Path of the tokens file |
| `SLOTS_SSH_HOST` | no | Host a developer logs in to. Default: `SLOTS_HOST` |
| `SLOTS_TTL_HOURS` | no | Life of a slot in hours. Default: 8 |
| `SLOTS_COMMAND_TIMEOUT_SECONDS` | no | Longest one docker command (a seed included) may run. Default: 600 |

### The tokens file

JSON, readable by its owner only (`chmod 600`; the server refuses to start
otherwise). Tokens are never taken from the command line and never logged.

```json
{
  "admin": "<token>",
  "projects": {
    "thankmu": "<token>",
    "other-project": "<token>"
  }
}
```

Every token must be at least 16 characters and different from the others.
The file is read once, when `slot serve` starts; restart it after a change.

## A project template

A template is **one file and one directory**, written by the project and read
by the supervisor, which checks every key and writes the slot's compose file
itself. A project never writes a compose file for its slot, names a path on the
server, or runs a command on the server.

```
<SLOTS_TEMPLATES_DIR>/
  thankmu/
    slot.yaml    what a blank slot is (format version 1)
    seed/…       optional: files the seed command reads, mounted read-only
```

`slot.yaml` (the complete format; every other key, at every level, is refused):

```yaml
version: 1
slots: 2                      # most of this project's slots running at once
app:
  internal_port: 3110         # where the branch's app listens inside its container
  health_path: /healthz
env:                          # optional; added to the slot's env file for the deploy
  QA_VIEW: "off"
  PUBLIC_URL: "{slot_url}"
services:                     # everything but the app; optional; the order here is kept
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

| Key | Rule |
|---|---|
| `version` | `1`. The only format this server reads |
| `slots` | A whole number from 1 to 1000. Slots are numbered 1 to `slots`. Enforced by the supervisor on `request`, `check` and `reset` |
| `app.internal_port` | 1 to 65535. Passed on as `SLOT_INTERNAL_PORT`, and the port the `app` placeholder answers on |
| `app.health_path` | Starts with `/`; letters, digits and `. _ ~ % / -` only; at most 200 characters. Asked for on the `app` port; below HTTP 400 is healthy |
| `env` | Names and values are strings; at most 64. A name is capital letters, digits and `_`, starting with a letter, at most 64, and does not begin `SLOT_`, `COMPOSE_` or `DOCKER_`. Any other name (`PATH`, `HTTP_PROXY`) is only a value in the slot's env file: no command the supervisor runs sees it. See "Values" below |
| `services` | Maps a name to a service; at most 16. A name is lower-case letters, digits and `_`, starting with a letter, at most 32. It is not `app` (the supervisor writes that one). The order written is kept |
| `services.<n>.image` | A plain image reference with a tag or a digest: `[registry[:port]/]path[/path]:tag`, or `...@sha256:<64 hex>`. The path is lower-case; a first part is a registry only if it has a `.` or a port, or is `localhost`; a registry port is 1 to 65535. At most 255 characters, no space, no `$`, no leading `-` |
| `services.<n>.command` | Optional. A list of 1 to 64 strings, written into the compose file with `$` doubled; it runs in the container |
| `services.<n>.environment` | Strings to strings, at most 128. A name is letters, digits and `_`, not starting with a digit. See "Values" below |
| `services.<n>.needs` | Optional. A list of other services of this template that must be healthy before this one starts. Written as `depends_on` with `condition: service_healthy`. Refused: a name that is not a service, the service itself, a name twice, a circle, and **a service with no healthcheck (or `NONE`)**, because compose cannot wait for it |
| `services.<n>.shm_size` | Optional. A whole number and `b`, `k`, `m` or `g`, such as `256m`; at most `2g` |
| `services.<n>.tmpfs` | Optional. At most 16 container paths (the rules of `data`, no options text). They may not overlap each other, a `data` path or `seed.mount` of the service |
| `services.<n>.port` | 1 to 65535. The port inside the container. It is published on `SLOTS_UPSTREAM_HOST` at the slot's port for this service, and the service's name becomes a port name |
| `services.<n>.healthcheck` | Only `test`, `interval`, `timeout`, `retries`, `start_period`. `test` is required: a list of strings, `["CMD", program, args...]`, `["CMD-SHELL", "one shell line"]` or `["NONE"]`. Durations are a whole number and one unit, `ms`, `s`, `m` or `h`: `interval` and `timeout` at most 60 s, `start_period` at most 300 s; `interval` and `timeout` may not be `0s` (docker reads a zero as its default of 30 s; `start_period` may be `0s`); `retries` is 1 to 1000; and `start_period + retries x (interval + timeout)` (30 s each and 3 retries where left out) is at most 600 s, the default command timeout: the worst wait a template can ask for is the cut-off every docker command has anyway. It runs inside the service's container. Every docker command the supervisor runs is also cut off at `SLOTS_COMMAND_TIMEOUT_SECONDS` |
| `services.<n>.data` | At most 16 absolute container paths. Each is a volume of the slot, removed with it |
| `services.<n>.seed` | `mount` and `command`. On any number of services, one command each, and only when the template has a `seed/` directory |
| `seed.mount` | An absolute container path where the template's `seed/` is mounted read-only. Does not overlap a `data` or `tmpfs` path of the service |
| `seed.command` | A program and its arguments, 1 to 64 non-empty strings; the program does not begin `-` |
| `database` | How to reach the slot's database, one string with no spaces. `{host}`, `{slot}` and `{port_<name>}` are filled in, for `app` and every service with a `port`; any other `{...}` is refused, and `{port_x}` for a service without a `port` says to add one |

A **container path** is absolute and normalised: letters, digits and `. _ @ + -`
in each part, no `..`, no `.`, no `//`, no trailing `/`, no `:` and no `$`, at
most 255 characters, not `/` itself, and nothing at or under `/proc`, `/sys` or
`/dev`.

**Port names** are `app` plus every service with a `port`. Each gets a host port
from the supervisor's range and becomes `SLOT_PORT_<NAME>` in the slot's env.

**Placeholders in values.** Inside any value of `env` and of a service's
`environment`, three names are filled in when the slot starts:

| Placeholder | Becomes | Example |
|---|---|---|
| `{slot}` | the slot's name | `thankmu-1` |
| `{slot_host}` | the slot's host name, `<slot>.<SLOTS_HOST>` | `thankmu-1.slots.example.com` |
| `{slot_url}` | the slot's address, `https://<slot_host>/` | `https://thankmu-1.slots.example.com/` |

`{{` and `}}` are literal braces. Any other `{name}`, and a single `{` or `}`, is
refused with a sentence. The substitution is a fixed one, never `str.format`. The
`database` string has its own three placeholders (the table above), and there
`{host}` is `SLOTS_SSH_HOST` (the host a developer logs in to, `SLOTS_HOST` when
that is not set), not the slot's host name.

**Values.** A value of `env` or `environment` is carried exactly: `#`, `$`,
single and double quotes, a backslash (at the end too), a backtick, a space, a
tab and any non-ASCII character (including characters outside the first plane)
reach the container and the project's env file as written. A line break (LF, CR,
U+2028, U+2029) and every other control character is refused (NUL cannot be
carried in an environment at all); a tab is carried. At most 4096 characters
each, **after the placeholders are filled in** at their longest (`{slot}` 63,
`{slot_host}` 253, `{slot_url}` 262 characters); all of `env` at most 16 KiB
that way, and the `environment` of all the services together at most 64 KiB; a
template over a bound is refused when it is loaded. In the compose file every
`$` is written `$$`, so compose does not expand it, and the file is dumped with
the characters as they are, never as surrogate pairs.

**Two env files.** `<work>/<slot>/.env` has the supervisor's own names and is
the only env file any command of the supervisor is given.
`<work>/<slot>/project.env` has the template's `env` and is for a builder's
deploy: no command the supervisor runs is passed it or its names. Neither goes
into a container label. Both are read by compose through `--env-file`, and each
value is written in the first form that fits:

1. bare (`NAME=value`), when the value is non-empty and holds only letters,
   digits and `_ . / : @ % + , -`;
2. single quotes (`NAME='value'`), when it holds no `'` and does not end in a
   backslash. Compose reads single quotes literally, so `$`, `#`, `"`, a tab and
   a backslash stay as they are;
3. double quotes, otherwise, with `\\` for a backslash, `\"` for a `"` and `\$`
   for a `$` (compose would interpolate a bare or double-quoted `$`). This
   carries a value that ends in a backslash or a quote.

`tests/test_dotenv.py` checks this against a model of compose's reader for every
string of up to four characters from an awkward alphabet. QA read the forms back
with real `docker compose config` 5.5.1 on a development machine, every string of
up to three characters from a 14-character awkward alphabet, with no mismatch.

**The file is read as plain YAML and nothing more.** At most 64 KiB, UTF-8, one
document, a mapping at the top, nesting at most 8 deep, indented with spaces.
Refused: anchors and aliases, tags, the merge key `<<`, a key twice, a key that
is not a string, and numbers written other than in plain decimal digits. YAML
reads `off`, `yes`, `1`, `1.5`, `null` and dates as other things than text, so a
value that must be text is refused when it is not, and the refusal says to quote
it (`"off"`); and a number that is quoted (`version: "1"`) is refused with a
sentence saying a number is written without quotes. `slot.yaml` must be a regular
file: a link, a directory and a pipe are refused, and reading never waits. A
`seed/` that is a link, or that holds a link or anything but files and
directories, is refused.

**Every refusal is a sentence that names its key** (an entry of `env` as `env.<NAME>`), and a refused template lists
them, for example `services.db.healthcheck has an unknown key 'network'`. At most
50 sentences of 400 characters are kept; a name or value quoted in one is cut
short; after the 50th, checking stops and the last sentence says more were not
shown. The error is `config_error`.

**What the supervisor writes** is `<work>/<slot>/compose.yaml`, from the checked
data and never by pasting text: one service per entry, each `port` published on
`SLOTS_UPSTREAM_HOST` at the slot's port, each `data` path a volume of the slot,
the slot's own read-only copy of `seed/` at each `seed.mount`, `needs` as
`depends_on`, and the `app` placeholder. It writes no host path, bind mount
(but the seed), network, privilege, capability, device, `pid`, `ipc`,
`network_mode`, `extra_hosts` or `volumes_from`, because the format has no key
for them.

**The seed runs inside each service, never on the server.** After the services
are up and healthy, the supervisor runs, for each service that has a seed, in
the order the services are written in `slot.yaml`,
`docker compose ... exec -T <service> <command...>` as an argument list, with no
shell on the server. `$` and quotes in the command are the container's to read.
Every start and every reset seeds, so seed from a prepared dump, not from a
script that builds the data from zero. The copy of `seed/` in the slot directory
is plain files (mode 0644) and directories (0755), whatever the modes of the
source, made while checking each entry: nothing but plain files and
directories, at most 2000 of them, 8 levels deep, 256 MiB in all.

**Not in the format, by decision.** `needs` plus healthchecks replace
`depends_on`; there is no `depends_on` key. There is no health check for the
deployed app (the builder's own compose file carries it). A service has one
seed command: to join several steps, use one `sh -c` with the steps in it.

**When it is written.** `compose.yaml`, the env file and the copy of `seed/` are
written when a slot starts or resets and never again, so a running slot's files
do not change when the template is replaced. A slot reset after the template
changed uses the new template.

A started slot's services must come up healthy: the supervisor starts them with
`docker compose up -d --wait`. An example is in
[`examples/demo/`](examples/demo/): a `slot.yaml` and its `seed/`.

### A host name per slot

A running slot is served at `https://<slot>.<SLOTS_HOST>/`, at the root path,
so an app needs no base path. `SLOT_HOST` and `SLOT_URL` in the slot's env
carry the name.

- **DNS.** One wildcard record, `*.<SLOTS_HOST>`, pointing at the server.
- **Certificates.** Caddy gets one certificate per slot name by itself, on the
  first start of that name, and keeps it. Slot names are a fixed set
  (`<project>-1` to `<project>-<slots>`), so the certificates are a fixed set too.
- **First start of a new name.** The first request may wait a few seconds
  while the certificate is issued.
- **Cookies and origin.** Each slot is its own origin with its own cookies.
  Two slots open in one browser do not see each other's session.
- **Slot names are DNS labels.** Lower-case letters, digits and hyphens, no
  hyphen first or last, at most 63 characters for the whole `<project>-<n>`.
  A longer name is refused with `invalid_request`.

## Installing on a server

Needs Python 3.9 or newer, [PyYAML](https://pyyaml.org/) (the one dependency:
`apt install python3-yaml`, or `pip install pyyaml`), Docker with the compose
plugin, and Caddy.

1. Copy this directory to `/opt/slot_supervisor` and link the command:
   `ln -s /opt/slot_supervisor/bin/slot /usr/local/bin/slot`.
2. Pick the user it runs as. In this version that is the same user developers
   deploy as (`deploy` in the unit files): it must be able to run docker and
   to write the work and routes directories.
3. Create the directories from the settings: templates, work, routes.
4. Copy [`systemd/env.example`](systemd/env.example) to
   `/etc/slot-supervisor/env` and fill it in. Write
   `/etc/slot-supervisor/tokens.json`, owned by that user, mode 600.
5. Point Caddy at the API and the routes. In the Caddyfile:

   ```
   slots.example.com {
   	handle /api/* {
   		reverse_proxy localhost:8700
   	}
   	handle {
   		respond "slot server" 200
   	}
   }
   import /etc/caddy/slots/*.caddy
   ```

   The `import` is at the top level, outside the site block. The supervisor
   writes one `<slot>.caddy` file per running slot into the routes directory
   and runs `SLOTS_PROXY_RELOAD_COMMAND` after each change. Each file is a
   whole site block:

   ```
   # Slot thankmu-1. Written by the slot supervisor; removed when the slot stops.
   thankmu-1.slots.example.com {
   	reverse_proxy 127.0.0.1:20000
   }
   ```

   Add the wildcard DNS record `*.slots.example.com` for the server.
6. Install the units from [`systemd/`](systemd/) into `/etc/systemd/system/`:
   - `slot-supervisor.service` runs `slot serve` and restarts it if it dies.
   - `slot-reaper.timer` runs `slot-reaper.service` (`slot reap`) every five
     minutes.

   Then `systemctl daemon-reload` and
   `systemctl enable --now slot-supervisor.service slot-reaper.timer`.
7. Add a template per project (`<templates>/<project>/slot.yaml` and `seed/`),
   then try `slot request` on the server before giving out tokens.

**Upgrading.** A slot started before this change has no `env.json`: `list`,
`release`, `reset` and `reap` work, but `check` and a same-ticket `request` fail
until the slot is reset, released or expires.

The reaper and the CLI work without the HTTP service. That is the first step
of the build order: the timer and the `slot` command, then the API.

To use the CLI by hand, load the same settings first:
`set -a; . /etc/slot-supervisor/env; set +a`.

## How it is built

```
slots/supervisor.py      the six verbs; no side effects of its own
slots/runtime.py         the one interface every side effect goes through
slots/docker_runtime.py  the real one: docker compose, files, Caddy site blocks
slots/fake_runtime.py    the in-memory one the tests use
slots/templates.py       reads and checks slot.yaml; every rule and its refusal sentence
slots/compose.py         builds the slot's compose file from a checked template
slots/dotenv.py          writes the slot's env file so compose reads each value back exactly
slots/seed.py            checks and copies seed/ (plain files, fixed modes, bounded)
slots/config.py          settings and tokens
slots/cli.py             the slot command
slots/httpapi.py         the HTTP API
```

What the real runtime does for a start: makes `<work>/<slot>/`, writes the
slot's `.env`, the `compose.yaml` the supervisor built (as JSON, which is YAML)
and a copy of the template's `seed/`, asks compose for the service names, writes
`compose.labels.json` that puts the `slots.*` labels on every service, runs
`docker compose up -d --wait`, runs the seed inside its service, writes the
slot's Caddy site block and reloads Caddy. If any step fails, the slot is taken
down again and the call fails. A stop runs `docker compose down --volumes` by
project name, removes any volume still labelled with the project, deletes the
directory and the site block, and reloads Caddy.

A command's output is bounded: its stdout is thrown away unless the supervisor
needs it (one slot's labels, capped at 8 MiB: an answer that reached the cap is
a `runtime_failed` that says so and is never read), and only the last 4 KiB of
its stderr is kept. A command runs in its own process group: when it times out,
the whole group is killed, its pipes are closed and its readers joined.

The supervisor reads each slot from its first container's labels, one `docker
inspect` per slot. A slot whose labels cannot be read (missing, malformed, too
large) does not stop `list`, `release` or `reap` for the others:
`list` names it under `broken` (a project token sees only its own project's),
`check` on it is a `runtime_failed`, `reap` reports it in `failed` (its expiry
is unknown), and `slot release <name>` stops it. A broken slot still exists: its
number is taken, and it counts toward the project's `slots` and the server's
limit, so `request` never hands out its number. Its ports are not known without
the labels, so a new slot may be handed a broken slot's ports and its start then
fails loudly until the broken slot is released.

`env.json` is read as strictly as `slot.yaml`: not through a link, not a pipe or
a directory, at most 256 KiB, a map of string to string; otherwise `check` and a
same-ticket `request` on that slot fail in words.

**The slot's labels are the supervisor's record, and a builder's own deploy can
set labels on its containers.** The supervisor trusts what it reads; projects on
a server are separated by convention.

Of a slot's env, only the `SLOT_*` and `COMPOSE_*` names reach the environment
of a command the supervisor runs. A template's `env` is in `project.env`, for the
deploy, and nowhere else.

Starts and stops run one at a time on a server (a lock file in the work
directory), so two requests never get the same slot or port. A request waits
while another slot starts.

Tests use only the fake runtime, or the real one with its command runner
replaced. They never call docker.

```
python3 -m unittest discover -s slot_supervisor/tests
```

## Not yet proven

- **The compose file the supervisor writes has not run on a real server yet.**
  The earlier, project-written shape has (Ubuntu 24.04, Docker 29, Caddy 2.6);
  that first start found two things. A Postgres health check must go over
  TCP, or the seed runs while the database is still restarting after its first
  start: that is in the example. `SLOTS_UPSTREAM_HOST` must be an IP address,
  because compose rejects `localhost` in a port mapping: the supervisor now
  refuses a name there, and `systemd/env.example` says so.
- **Host-name routing has run once,** with the example template: under a
  wildcard DNS record, Caddy 2.6 issued the slot's certificate on reload and
  the slot answered within about five seconds. Many slots starting at once,
  and the certificate authority's weekly limit per domain, are untried.
- **An app's allowed-hosts, CORS and OAuth redirect settings must accept the
  slot's host name.** Each stack needs its own recipe; `SLOT_HOST` and
  `SLOT_URL` are there to feed it.
- **Apps that pick a site by host name** (ThankMu's partner portal). A slot
  has one host name, so several sites behind one slot still need their own
  answer. Not handled.
- **Labels after a deploy.** See "How a developer uses a slot". Whether real
  deploy scripts keep at least one labelled container is untested.
- **Known now:** the env-file forms and the compose file the supervisor writes
  were read back exactly by real `docker compose config` 5.5.1 on a development
  machine, and on the server's compose (5.7.0) `\$` inside double quotes was read
  as a literal dollar by `docker compose config`.
- **Still unproven on the server:** `exec -T <service> <command...>` (the
  service name is a validated name and comes first, and a program beginning
  with `-` is refused); the placeholder image reading its port from the variable
  `SLOTS_PLACEHOLDER_PORT_ENV` names; `needs` actually waiting for a healthy
  service (`depends_on` with `service_healthy`, up to the `--wait`).
- **Who owns the slot directory.** The supervisor and the developers are
  assumed to be one user. `SLOTS_DEPLOY_USER` is reported, not enforced.
- **Removing volumes by project name** when the developer deployed other
  compose files, and `import` of an empty routes directory in Caddy, are
  believed to work and are untested.
- **The database address** uses a port published on the server. Whether a
  developer reaches it directly or through an SSH tunnel depends on the
  firewall.
- **A request holds the lock while a slot starts.** Fine for a few starts a
  day; slow if many projects ask at once.

## Not built

- No way to extend a slot (`touch`). Fixed 8 hours, by decision.
- No client for the HTTP API; `curl` is enough for a launch script.
- No way for a template to say anything `slot.yaml` has no key for: no
  network, host path, privilege, command on the server, or pass-through to
  compose. A need the format cannot express goes to the framework's Template
  Developer, not into the template.
- No upload of a template through the API yet: a template is placed in
  `<SLOTS_TEMPLATES_DIR>/<project>/` on the server, and the per-project ceiling
  on `slots` is not enforced yet.
- No metrics, no web page.
- The supervisor does not create users, SSH keys or DNS records.
