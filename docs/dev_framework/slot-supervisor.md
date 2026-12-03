# Dev slots and the slot supervisor

A **dev slot** is a blank, seeded runtime for one project on a shared slot server: its
database and other services already up and seeded, nothing of the ticket in it yet. A
builder working a ticket asks for one, deploys its own branch onto it, tries the work
there, and can reset it. Decided in [FWADR-044](adrs/fwadr-044-slot-supervisor.md).

The user's model: the agent brings its branch up on a slot where "services like Postgres
would already be running and seeded… If there was a problem, it could restart the dev
slot, no big deal."

## The rules

- **A slot is started on request and lives a fixed 8 hours from its start.** A ticket
  that outlasts its slot asks again and gets a fresh one. A reset does not extend it.
- **Nothing on a slot is precious.** The code is in git and the data is the seed.
- **The record of who holds a slot is on the slot server,** read from what is actually
  running. It is not in the planning repo and not on the board.
- **The supervisor knows nothing about how a project builds.** It hands over a blank
  seeded slot and a way in; the builder deploys its branch with the project's own deploy
  script.
- **A running slot has its own host name:** `https://<slot name>.<slot server>/`, served
  at the root, with its own cookies. The slot server's address is the project variable
  `SLOTS_URL`.
- **A slot that is off reserves nothing:** no port, no route, no container.

## The contract

One piece of software, the **slot supervisor**, owned by the framework and kept in the
template repo under `slot_supervisor/`. The same five verbs are a command on the server
(`slot …`) and a web interface under `/api/slots`; the exact shapes are in
[`slot_supervisor/README.md`](../../slot_supervisor/README.md).

| Verb | What it does | Answers with |
|---|---|---|
| **request** (project, ticket, agent) | Returns the ticket's slot if it has one running; otherwise starts a free one from the project's template and seeds it. Refuses when the project is at its cap or the server at its limit | The slot's name and address, when it expires, the way in to deploy, how to reach its database and logs |
| **check** (slot) | Reports one slot | Running or stopped, who holds it, expiry, health |
| **reset** (slot) | Drops the data, reseeds, restarts | State |
| **release** (slot) | Stops it and frees what it reserved | Nothing |
| **list** | Every slot the caller may see | What the board meter reads |

A **reaper** on a timer stops every slot past its expiry.

## What a project provides

- **Its slot template, one file in the framework's format:** `deploy/slot/slot.yaml` in
  its code repo, with the dump its slots are seeded from beside it in `deploy/slot/seed/`.
  The project writes it, changes it by its own tickets, and installs it itself.
- **A deploy script that can target a slot,** and an app whose allowed hosts, CORS and
  sign-in redirects accept the slot's host name.
- A line in the project's Paperclip section naming the slot server.

The steps in order, who does each and how each is checked:
[`runbooks/slot-onboarding.md`](runbooks/slot-onboarding.md).

## Who owns what

The user (2026-12-03): "you are the code manager, and [the project's Strategist] is the
consumer... he should be given a key to access slots, and with that key he should
manage his own template... but you should dictate the structure and convention of that
in YAML... each project owns its own template and you own the contract and access to
the service."

- **The Template Developer owns access.** It gives a project its token and its
  ceiling: the most slots that project may ever run at once. Both are in the
  supervisor's projects file on the server, an `env.yaml` entry on the project's side
  routed to the `paperclip` place ([FWADR-041](adrs/fwadr-041-env-yaml.md)).
- **The Template Developer owns the format.** `slot.yaml` says what a blank slot is and
  nothing about the server: how many slots (at most the ceiling), the app's port and
  health path, and each service with its image, environment, the port it publishes,
  its health check, the paths whose data dies with the slot, and how it is seeded. The
  exact keys are in [`slot_supervisor/README.md`](../../slot_supervisor/README.md)
  §"A project template". An unknown key is refused.
- **The project owns its template.** It uploads `deploy/slot/` with its own token;
  the supervisor checks it whole and either installs it or refuses it and says why,
  keeping the one installed before. Running slots are not touched; the next slot
  started uses the new template. The project can read back what is installed and when.

**The supervisor writes the compose file, never the project.** A template cannot name a
path on the server, a network, a privilege or a command run on the server: the format
has no key for them. The seed runs inside the slot's own service. There is one format;
a template in any other shape is not read.

**What this does not wall off.** A builder still deploys its branch into a slot with
docker on the slot server, so projects there are separated by convention and not by
the system. The format prevents accidents and keeps every template the same shape.

## Scale

Dozens of slots across many projects, most of them off at any moment. A slot is a
project plus a number. The server has a limit on running slots that leaves room for
whatever else it hosts.

## Laptop slots

The slots of [FWADR-019](adrs/fwadr-019-dev-slots-and-deploy-stubs.md)
(`launch_local.sh <slot>`) are the same idea on one machine with a person in the chair.
They keep their scripts for now; one contract for both is the direction, not yet built.
