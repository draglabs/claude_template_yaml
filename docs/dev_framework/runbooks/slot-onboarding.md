# Runbook: putting a project on the slot server

For a project's Strategist. It takes a project from "no slots" to "a builder tried a
branch on a slot". What a slot is and what the supervisor does are in
[`slot-supervisor.md`](../slot-supervisor.md); the template's format is in
[`slot_supervisor/README.md`](../../../slot_supervisor/README.md) §"A project template".

Written from the Moss Films Strategist's first run of it (2026-12-03), at the user's
request. **Steps 1 to 3 have been run on two projects. The upload of step 5 is specified
and not yet built; until it is, no template can be installed.**

## Who owns what

- **The Template Developer owns the supervisor, the template's format and who has
  access.** It issues a project's token and sets its ceiling: the most slots the
  project may run at once.
- **The project owns its template:** `deploy/slot/` in its code repo, written, changed
  and installed by its builder through tickets like any other code.
- **The Strategist owns the order** and every step below that names it.

## The steps

Run them in this order. **Steps 1 to 3 come first, so the token is waiting when the
builder needs it.**

| # | Step | Who | Done when |
|---|---|---|---|
| 1 | Ask the Template Developer for a project token and a ceiling | Template Developer, on the Strategist's ask | `GET $SLOTS_URL/api/slots` with the token answers 200 |
| 2 | Record `SLOTS_URL` (plain) and `SLOTS_TOKEN` (secret) in `env.yaml`, places `operator` and `paperclip` | Strategist | `./scripts/env_yaml.py check` passes |
| 3 | Deliver both to the board, bound into the env of every board project whose agents build or test code | Strategist (`./scripts/env_yaml.py deliver`) | Each such project's env lists both names |
| 4 | A ticket for the template: `deploy/slot/` in the code repo, a deploy script that can target a slot, an app that accepts the slot's host name (allowed hosts, CORS, sign-in redirects) | Strategist writes, builder builds | The template's pull request is merged |
| 5 | Upload the template with the project's token | Builder, in the same ticket | The upload answers that it is installed; a test request answers 201 and the slot is healthy; then it is released |
| 6 | Add the slot line to the project's Paperclip section in the exceptions file: the server's address, "try a branch on a slot", "never start an app or a database by hand on the agent host" | Strategist | The line is on `main` |
| 7 | Proof: the builder requests a slot for its ticket, deploys its branch, shows the address, releases it | Builder | The ticket carries the run end to end |
| 8 | Sync the board so every agent has the line | Strategist | `paperclip_company.py status` reads aligned |

**One ticket carries steps 4, 5 and 7.** The builder uploads from its branch to try
the template, and again from `main` once its pull request is merged, so what is
installed is what is on `main`.

## Installing the template

The project installs its own, with its own token: it uploads `deploy/slot/` (the
`slot.yaml` and the `seed/` directory) to the supervisor, which checks it whole and
installs it or refuses it with the reason. The exact call is in
[`slot_supervisor/README.md`](../../../slot_supervisor/README.md) §"A project
template". **Every later change to `deploy/slot/` is uploaded again;** make it a step of
the ticket that changes it. Running slots are not affected; the next slot started uses
the new template.

Nobody writes to the supervisor's directories by hand, with or without root on that
server. A project that needs more slots than its ceiling asks the Template Developer.

## What a slot does not have

- **No QA bubble.** The QA service draws only on a project's registered dev address
  ([`qa-service.md`](../qa-service.md) §"The bubble"): a slot runs a branch, and the
  view speaks for the commit on dev.
- **Nothing kept.** A slot lives 8 hours and every start seeds from the prepared dump.

## Checking where a project stands

Nothing reports this in one place yet. Ask each in turn:

1. Does the token answer? (step 1's check)
2. Are both values in the board projects' env?
3. Is `deploy/slot/` on the code repo's `main`?
4. Does `POST /api/slots` for a test ticket answer 201, or `not_found` for a project
   with no template installed?
5. Is the slot line in the exceptions file?
