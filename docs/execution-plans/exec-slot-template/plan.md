# A project's own slot template: one `slot.yaml`, uploaded with its token

## Executive summary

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
| W-A1 | [`slot.yaml` and the compose file written from it](w-a1.md) | M | ⚠️ | in_progress | Orchestrator (template orchestrator) | — |
| W-A2 | [Upload and read-back, the ceiling, the guide](w-a2.md) | M | ⚠️ | pending | — | W-A1 |
| W-A3 | [One project's slow start does not hold up another's request](w-a3.md) | S | ⚠️ | pending | — | W-A2 |

## Notes
