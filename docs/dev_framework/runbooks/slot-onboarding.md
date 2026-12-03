# Runbook: putting a project on the slot server

For a project's Strategist. It takes a project from "no slots" to "a builder tried a
branch on a slot". What a slot is and what the supervisor does are in
[`slot-supervisor.md`](../slot-supervisor.md); the template's format is in
[`slot_supervisor/README.md`](../../../slot_supervisor/README.md) §"A project template".

Written from the Moss Films Strategist's first run of it (2026-12-03), at the user's
request. **Steps 1 to 3 have been run on a second project; steps 4 to 8 have been run
only on the first (ThankMu), before this page existed.**

## Who owns what

- **The Template Developer owns the supervisor, the template's format and who has
  access.** It issues a project's token and says how many slots the project may run.
- **The project owns its template:** the source in its code repo under `deploy/slot/`,
  written and changed by its builder through tickets like any other code.
- **The Strategist owns the order** and every step below that names it.

## The steps

Run them in this order. **Steps 1 to 3 come first, so the token is waiting when the
builder needs it.**

| # | Step | Who | Done when |
|---|---|---|---|
| 1 | Ask the Template Developer for a project token and the most slots the project may run | Template Developer, on the Strategist's ask | `GET $SLOTS_URL/api/slots` with the token answers 200 |
| 2 | Record `SLOTS_URL` (plain) and `SLOTS_TOKEN` (secret) in `env.yaml`, places `operator` and `paperclip` | Strategist | `./scripts/env_yaml.py check` passes |
| 3 | Deliver both to the board, bound into the env of every board project whose agents build or test code | Strategist (`./scripts/env_yaml.py deliver`) | Each such project's env lists both names |
| 4 | A ticket for the template: `deploy/slot/` in the code repo, a deploy script that can target a slot, an app that accepts the slot's host name (allowed hosts, CORS, sign-in redirects) | Strategist writes, builder builds | The template's pull request is merged |
| 5 | Install the template on the slot server | See "Installing the template" | A test request answers 201 and the slot is healthy; then it is released |
| 6 | Add the slot line to the project's Paperclip section in the exceptions file: the server's address, "try a branch on a slot", "never start an app or a database by hand on the agent host" | Strategist | The line is on `main` |
| 7 | Proof: the builder requests a slot for its ticket, deploys its branch, shows the address, releases it | Builder | The ticket carries the run end to end |
| 8 | Sync the board so every agent has the line | Strategist | `paperclip_company.py status` reads aligned |

**The ticket of step 4 stops in the middle.** It cannot prove a slot run until its own
template is installed. Write it to stop after its pull request merges, ask for step 5
on the ticket with `fdr_question`, and resume at step 7.

## Installing the template

Today, by hand: the Template Developer copies `deploy/slot/` from the code repo's
`main` to `<SLOTS_TEMPLATES_DIR>/<project>/` on the slot server, requests one slot as
the check and releases it. Send it the merge commit. **Every later change to
`deploy/slot/` needs the same copy again;** nothing does it by itself. Running slots are
not affected; the next slot started uses the new template.

A Strategist does not write to the supervisor's directories, with or without root on
that server.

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
