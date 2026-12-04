# A project's own slot template: one `slot.yaml`, uploaded with its token

## Executive summary

**Closed, 2026-12-04.** The slot server is not part of the process ([FWADR-044](../../dev_framework/adrs/fwadr-044-slot-supervisor.md)): work is checked on dev after it merges. W-A1 merged; W-A2 and W-A3 are not built.

**Mode:** orchestrator

**Goal:** Make the slot template a single file in a format the framework defines, installed by the project itself through the supervisor's API, as [FWADR-044](../../dev_framework/adrs/fwadr-044-slot-supervisor.md) decision 8 and [`slot-supervisor.md`](../../dev_framework/slot-supervisor.md) §"Who owns what" say.

**Scope:**
- `slot.yaml`: reading, checking, and writing the compose file from it
- Upload and read-back of a template with the project's token; a ceiling per project
- The README's "A project template" as the setup guide a project follows; the example

**Out of scope:**
- Installing or changing anything on the slot server (the Template Developer)
- Any project's own template (each project's own ticket)
- How a builder deploys a branch into a slot: unchanged
- The laptop slots of FWADR-019

**Success criteria:**
- Both W-items `done`: merged to `main` with `python3 -m unittest discover -s slot_supervisor/tests` green
- Nothing in `slot_supervisor/` reads `slot.json` or a project-written `compose.yaml`

## How this plan runs in the template repo

- **Done means merged with tests green.** The live check on the slot server is the Template Developer's step.
- **No backward compatibility.** The user (2026-12-03): "focus on code cleanness not backward compatibility." The old template shape, the old tokens file shape and `deploy_user` in a template are removed, not kept beside the new.
- **The Orchestrator merges** its PRs on GitHub once the Reviewer ships. Status changes ride in the W-item's own PR.
- **Not the Orchestrator's:** `docs/dev_framework/`, `.claude/hooks/`, `scripts/`, the ADR and the specification. A W-item that finds the specification wrong stops and says so to the Template Developer.
- **No secret, token or server address** in the repo, a fixture or a log. `paperclip-feedback/` is never committed.
- **No feature flags here.** The supervisor is infrastructure with one running instance and no switchable surface: its items are `flag: none`, merged and then tested.
- **Tests never call docker** (the README's rule): the fake runtime, or the real one with its command runner replaced.

| W-id | Title | Effort | Markers | Status | Branch | Blocked by |
|------|-------|--------|---------|--------|--------|------------|
| W-A1 | [`slot.yaml` and the compose file written from it](w-a1.md) | M | ⚠️ | done | Orchestrator (template orchestrator) | — |
| W-A2 | [Upload and read-back, the ceiling, the guide](w-a2.md) | M | ⚠️ | pending | — | W-A1 |
| W-A3 | [One project's slow start does not hold up another's request](w-a3.md) | S | ⚠️ | pending | — | W-A2 |

## Notes

### W-A1 — 2026-12-04
Ran the earlier cycle (a Reviewer before the merge). Executor: sonnet. Reviewer: `fix` three times, then `ship` (retries 3 of 3). QA: two passes, the second against the real `docker compose config` (5.5.1, parse and print only).
The format grew during the item on the Template Developer's word: `command`, `needs`, `shm_size`, `tmpfs`, a seed on any service, placeholders in env values, values carried exactly; the placeholder image and its port variable are server settings; two env files (the supervisor's commands never see a template's env); no template env in a label; IPv4-only upstream.
Not proven on a real server: `exec -T <service> …`, the placeholder image reading its port variable, `needs` waiting for a healthy service. Slots started before this change must be reset, released or left to expire.
Forward to W-A2: labels are the supervisor's record and a builder's own deploy can set them, a lying `slots.project` included (a known limit); a container whose `slots.slot` is not a slot name counts toward the server limit and cannot be released through the API; the upload must refuse hard links and keep the seed bounds (`seed.py` enforces both at check and copy); a template env name such as `LD_PRELOAD` reaches the builder's own deploy through `project.env`; the whole seed is re-read at every template load.
Forward to W-A3: a broken slot's published ports should count as used (today a new slot may be handed them and its start fails loudly until the broken slot is released); the lock is held across `up` and each seed; `reap` catches only `SlotError`; a child that starts its own session escapes the group kill.

